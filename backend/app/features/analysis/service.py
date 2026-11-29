"""Analysis runs: classifying a feedback dataset against the project's product features,
aggregating the results and narrating them.

A run is started over HTTP (editor+, one ``ANALYSIS`` quota unit) and executed by the
``analysis.run`` job:

1. Load the dataset's items (``feedback.iter_items``).
2. Make sure there are features: the active taxonomy, or a discovery when the project has none or
   the run asks to rediscover. The version used is pinned on the run.
3. Classify every item that has no ``comment_extractions`` row yet, in batches of
   ``ANALYSIS_BATCH_SIZE``; up to ``ANALYSIS_CONCURRENCY`` batches run in parallel (one model call
   per comment). Each finished batch is committed with its counters: that is the checkpoint a
   resumed job or a retry continues from. Cancellation is checked between batches.
4. If under 30% of comments matched a feature, ``product_features.should_regenerate`` decides
   whether to extend or replace the features; the run then classifies everything again with the
   new version (once per run).
5. Aggregate, narrate, and finish as ``completed``, or ``partial`` when some comments could not be
   classified (they are retried by ``POST .../retry``). More than ``ANALYSIS_MAX_FAILURE_RATE``
   failed, nothing classified, an open circuit breaker or a failed narration fail the run; its
   extractions are kept, so a retry only does what is missing. There is no dead-letter queue.

The quota is charged when a run starts and never refunded; retries continue the same run and are
not charged again (their model calls still count as LLM tokens).

A run reads one dataset, or several analysed as one (``datasetIds``: e.g. Slack channels synced
together); the largest one seeds feature discovery. When the run asked for it
(``generateUserStories``, the default), finishing as ``completed`` or ``partial`` enqueues
``work_items.generate_for_run``, which charges and queues the user-story generation like
``POST /user-stories`` and records the outcome on the run (``user_story_generation``); a quota
refusal never changes the run's status.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from app.core import log_context
from app.core.config import get_settings
from app.features.analysis.gaps import resolve_gaps
from app.core.db import utcnow
from app.core.errors import AppError, Conflict, NotFound, ValidationFailed
from app.features.analysis import narration
from app.features.analysis import repository as repo
from app.features.analysis.aggregation import (
    Record,
    aggregate,
    feedback_only,
    finish_keywords,
    mapping_rate,
)
from app.features.analysis.classification import TASK_TYPE as CLASSIFY_TASK
from app.features.analysis.classification import BatchOutcome, Classifier, WorkItem
from app.features.analysis.models import ACTIVE_STATUSES, FINISHED_STATUSES, RETRYABLE_STATUSES, AnalysisRun
from app.features.analysis.schemas import (
    ExtractionFeature,
    ExtractionOut,
    ProgressOut,
    RunIn,
    RunOut,
    RunRename,
    RunResults,
    RunSummaryOut,
    UserStoryGenerationOut,
)
from app.features.billing import QuotaKind, check_quota, check_token_budget, consume_quota
from app.features.feedback import DatasetInfo, FeedbackItemInfo, get_dataset, get_items, iter_items
from app.features.product_features import (
    Regeneration,
    TaxonomyInfo,
    discover_taxonomy,
    extend_analysis_taxonomy,
    get_active_taxonomy,
    get_taxonomy,
    record_analysis,
    should_regenerate,
)
from app.features.projects import ProjectContext, get_project
from app.features.prompts import resolve_prompt
from app.infrastructure.llm import UsageContext
from app.jobs import enqueue

logger = logging.getLogger(__name__)

RUN_JOB = "analysis.run"
#: Registered by the work_items slice: ``{"analysis_run_id", "project_id"}`` -> charge and queue a
#: user-story generation for the finished run (named, not imported: work_items depends on analysis).
GENERATE_USER_STORIES_JOB = "work_items.generate_for_run"
#: Below this share of mapped comments the run asks ``should_regenerate`` what to do.
AUTO_REGENERATE_BELOW = 0.30
#: LLM tokens a run is expected to spend per comment, checked against the month's budget
#: before it starts. Measured: a 517-comment run spent ~690k tokens, ~672k of it on
#: classification (about 1.3k per comment); narration and discovery (~40k) barely move it.
#: This is the typical run, not the worst case: when too few comments map and the run refreshes
#: its taxonomy automatically it classifies every comment again, roughly doubling its tokens.
#: Refusing on the doubled figure would turn away most runs that never refresh, so the pre-check
#: stays advisory. It is not a reservation either: two runs started together are each checked
#: against the same remaining budget, and either may then spend past the limit.
ESTIMATED_TOKENS_PER_COMMENT = 1_300


class AnalysisFailed(AppError):
    status_code, code, default_message = 422, "analysis_failed", "The analysis failed"


# --- Public views for other slices ---------------------------------------------------------------


@dataclass(frozen=True)
class RunInfo:
    """A run as other slices see it. ``results`` is the stored results JSON (snake_case keys, the
    shape of ``schemas.RunResults``), None until the run finished."""

    id: uuid.UUID
    project_id: uuid.UUID
    dataset_id: uuid.UUID | None
    taxonomy_id: uuid.UUID | None
    display_number: int
    name: str
    status: str
    items_total: int
    items_classified: int
    items_failed: int
    results: dict | None
    created_at: datetime
    completed_at: datetime | None
    requested_by_id: uuid.UUID | None = None


@dataclass(frozen=True)
class FeatureSentiment:
    key: str
    sentiment: str
    confidence: str | None


@dataclass(frozen=True)
class ExtractionInfo:
    """One classified comment. ``text`` / ``attributes`` come from the feedback item (None / {} if
    it was deleted). ``features`` is empty for a comment about none of the features.
    ``is_feedback`` is False for text that isn't customer feedback (bot lines, auto-replies,
    agent text); consumers that count or cite comments should skip those."""

    feedback_item_id: uuid.UUID
    text: str | None
    attributes: dict
    sentiment: str
    features: tuple[FeatureSentiment, ...]
    is_feedback: bool = True
    #: Who wrote the comment, when the source said (None if unknown or deleted).
    author: str | None = None


def _info(run: AnalysisRun) -> RunInfo:
    return RunInfo(
        id=run.id, project_id=run.project_id, dataset_id=run.dataset_id, taxonomy_id=run.taxonomy_id,
        display_number=run.display_number, name=run.name, status=run.status, items_total=run.items_total,
        items_classified=run.items_classified, items_failed=run.items_failed, results=run.results,
        created_at=run.created_at, completed_at=run.completed_at, requested_by_id=run.requested_by_id,
    )


def get_run(session: Session, run_id: uuid.UUID, *, project_id: uuid.UUID) -> RunInfo:
    """The run, if it belongs to ``project_id`` (``NotFound`` otherwise)."""
    run = repo.get_project_run(session, project_id, run_id)
    if run is None:
        raise NotFound("Analysis run not found")
    return _info(run)


@dataclass(frozen=True)
class LatestRunSummary:
    """The headline numbers of a project's newest finished run: classified comments and their
    overall sentiment counts, including mixed and no-opinion feedback."""

    project_id: uuid.UUID
    run_id: uuid.UUID
    status: str
    finished_at: datetime
    comment_count: int
    positive: int
    neutral: int
    negative: int
    mixed: int = 0
    none: int = 0


def record_user_story_generation(session: Session, run_id: uuid.UUID, outcome: dict) -> None:
    """Store what became of the run's user-story generation request (snake_case keys of
    ``schemas.UserStoryGenerationOut``). Does not commit; a deleted run is ignored."""
    run = repo.get_run(session, run_id)
    if run is not None:
        run.user_story_generation = dict(outcome)


def latest_run_summaries(session: Session, project_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, LatestRunSummary]:
    """``LatestRunSummary`` of the newest ``completed`` / ``partial`` run per project, in one query.
    Projects without a finished run are missing from the result. No access check."""
    summaries = {}
    for row in repo.latest_finished_for_projects(session, list(project_ids)):
        totals = row.totals or {}
        summaries[row.project_id] = LatestRunSummary(
            project_id=row.project_id, run_id=row.id, status=row.status,
            finished_at=row.completed_at or row.created_at,
            comment_count=totals.get("classified", row.items_classified),
            positive=totals.get("positive", 0), neutral=totals.get("neutral", 0), negative=totals.get("negative", 0),
            mixed=totals.get("mixed", 0), none=totals.get("none", 0),
        )
    return summaries


ENDED_STATUSES = ("completed", "partial", "failed", "cancelled")


@dataclass(frozen=True)
class RunActivity:
    """A run as the analyses menu shows it: ``comment_count`` is the dataset's item count and
    ``ended_at`` when it finished (``completed_at``, else its last update); None while active."""

    id: uuid.UUID
    project_id: uuid.UUID
    display_number: int
    name: str
    status: str
    comment_count: int
    started_at: datetime
    ended_at: datetime | None


def run_activity(
    session: Session, project_ids: Sequence[uuid.UUID], *, recent_limit: int = 3
) -> tuple[list[RunActivity], list[RunActivity]]:
    """``(active, recent)`` across the projects in two queries: every ``queued`` / ``running`` run
    (oldest first) and the ``recent_limit`` runs that ended last (``completed`` / ``partial`` /
    ``failed`` / ``cancelled``, newest first). No access check: callers filter the project ids."""
    ids = list(project_ids)

    def to_activity(row, ended: bool) -> RunActivity:
        return RunActivity(
            id=row.id, project_id=row.project_id, display_number=row.display_number, name=row.name, status=row.status, comment_count=row.items_total,
            started_at=row.started_at or row.created_at,
            ended_at=(row.completed_at or row.updated_at) if ended else None,
        )

    active = [to_activity(r, False) for r in repo.active_runs_for_projects(session, ids)]
    recent = [
        to_activity(r, True)
        for r in repo.recently_ended_runs_for_projects(session, ids, ENDED_STATUSES, limit=recent_limit)
    ]
    return active, recent


def list_finished_runs(session: Session, project_id: uuid.UUID, *, limit: int = 20) -> list[RunInfo]:
    """The project's ``completed`` / ``partial`` runs, newest first (at most ``limit``)."""
    return [_info(r) for r in repo.list_finished(session, project_id, limit=limit)]


def iter_extractions(session: Session, run_id: uuid.UUID, *, batch_size: int = 1000) -> Iterator[ExtractionInfo]:
    """Every comment the run classified, with its text, read ``batch_size`` rows at a time."""
    chunk: list = []
    for row in repo.iter_extractions(session, run_id, batch_size=batch_size):
        chunk.append(row)
        if len(chunk) >= batch_size:
            yield from _extraction_infos(session, chunk)
            chunk = []
    if chunk:
        yield from _extraction_infos(session, chunk)


def _extraction_infos(session: Session, rows: list) -> Iterator[ExtractionInfo]:
    items = get_items(session, [r.feedback_item_id for r in rows])
    for row in rows:
        item = items.get(row.feedback_item_id)
        yield ExtractionInfo(
            feedback_item_id=row.feedback_item_id,
            text=item.text if item else None,
            attributes=item.attributes if item else {},
            author=item.author if item else None,
            sentiment=row.sentiment,
            features=tuple(
                FeatureSentiment(key, row.feature_sentiments.get(key, row.sentiment), row.feature_confidences.get(key))
                for key in row.feature_keys
            ),
            is_feedback=row.is_feedback,
        )


# --- HTTP-facing operations ----------------------------------------------------------------------


def _progress(run: AnalysisRun) -> ProgressOut:
    return ProgressOut(
        items_total=run.items_total, items_classified=run.items_classified, items_failed=run.items_failed,
        batches_total=run.batches_total, batches_done=run.batches_done, batches_failed=run.batches_failed,
    )


def _dataset_ids(run: AnalysisRun) -> list[uuid.UUID]:
    """Every dataset the run reads (some may have been deleted since)."""
    if run.dataset_ids:
        return [uuid.UUID(str(i)) for i in run.dataset_ids]
    return [run.dataset_id] if run.dataset_id is not None else []


def _existing_datasets(session: Session, run: AnalysisRun) -> list[DatasetInfo]:
    datasets = []
    for dataset_id in _dataset_ids(run):
        try:
            datasets.append(get_dataset(session, dataset_id, project_id=run.project_id))
        except NotFound:
            continue
    return datasets


def _summary_fields(run: AnalysisRun) -> dict:
    generation = run.user_story_generation
    return dict(
        id=run.id, project_id=run.project_id, dataset_id=run.dataset_id, dataset_ids=_dataset_ids(run),
        taxonomy_id=run.taxonomy_id, display_number=run.display_number, name=run.name, status=run.status,
        error=run.error, rediscover_features=run.rediscover_features,
        generate_user_stories=run.generate_user_stories,
        user_story_generation=UserStoryGenerationOut.model_validate(generation) if generation else None,
        progress=_progress(run), requested_by_id=run.requested_by_id,
        started_at=run.started_at, completed_at=run.completed_at, created_at=run.created_at, updated_at=run.updated_at,
    )


def _out(run: AnalysisRun) -> RunOut:
    results = RunResults.model_validate(run.results) if run.results else None
    return RunOut(**_summary_fields(run), results=results)


def _run_or_404(session: Session, ctx: ProjectContext, run_id: uuid.UUID) -> AnalysisRun:
    run = repo.get_project_run(session, ctx.id, run_id)
    if run is None:
        raise NotFound("Analysis run not found")
    return run


def start_run(session: Session, ctx: ProjectContext, body: RunIn) -> RunOut:
    """Create a run of one dataset or several (analysed as one), charge one analysis quota unit
    and queue the job. Every dataset must belong to the project (404 otherwise).

    Refused (429) when the analysis count is used up, or when the run's estimated
    tokens exceed what is left this month: once started, its spending is never refused.
    """
    datasets = [get_dataset(session, dataset_id, project_id=ctx.id) for dataset_id in body.all_dataset_ids()]
    item_count = sum(d.item_count for d in datasets)
    if item_count == 0:
        raise ValidationFailed(
            "This dataset has no feedback yet" if len(datasets) == 1 else "These datasets have no feedback yet"
        )
    check_quota(session, ctx.workspace_id, QuotaKind.ANALYSIS)
    check_token_budget(
        session, ctx.workspace_id, item_count * ESTIMATED_TOKENS_PER_COMMENT, work="This analysis"
    )
    display_number = repo.next_display_number(session, ctx.id)
    run = AnalysisRun(
        project_id=ctx.id,
        dataset_id=datasets[0].id,
        dataset_ids=[str(d.id) for d in datasets] if len(datasets) > 1 else None,
        display_number=display_number,
        name=body.name or f"Analysis #{display_number}",
        status="queued",
        rediscover_features=body.rediscover_features,
        generate_user_stories=body.generate_user_stories,
        items_total=item_count,
        requested_by_id=ctx.user.id,
    )
    repo.add(session, run)
    consume_quota(session, ctx.workspace_id, QuotaKind.ANALYSIS)
    session.commit()
    enqueue(RUN_JOB, {"analysis_run_id": str(run.id)})
    session.refresh(run)  # an inline runner has already run it
    return _out(run)


def list_runs(session: Session, ctx: ProjectContext, *, limit: int, offset: int) -> dict:
    rows, total = repo.list_runs(session, ctx.id, limit=limit, offset=offset)
    return {
        "items": [RunSummaryOut(**_summary_fields(r)) for r in rows], "total": total, "limit": limit, "offset": offset,
    }


def get_run_out(session: Session, ctx: ProjectContext, run_id: uuid.UUID) -> RunOut:
    return _out(_run_or_404(session, ctx, run_id))


def rename_run(session: Session, ctx: ProjectContext, run_id: uuid.UUID, body: RunRename) -> RunOut:
    run = _run_or_404(session, ctx, run_id)
    run.name = body.name
    session.commit()
    return _out(run)


def delete_run(session: Session, ctx: ProjectContext, run_id: uuid.UUID) -> None:
    run = _run_or_404(session, ctx, run_id)
    if run.status in ACTIVE_STATUSES:
        raise Conflict("The run is still in progress; cancel it first", details={"status": run.status})
    repo.delete_run(session, run)
    session.commit()


def cancel_run(session: Session, ctx: ProjectContext, run_id: uuid.UUID) -> RunOut:
    """Stop a queued or running run. The job finishes the batches in flight and starts no more."""
    _run_or_404(session, ctx, run_id)
    run = repo.get_run(session, run_id, for_update=True)
    session.refresh(run)
    if run.status not in ACTIVE_STATUSES:
        raise Conflict(f"The run is already {run.status}", details={"status": run.status})
    run.status = "cancelled"
    run.completed_at = utcnow()
    session.commit()
    return _out(run)


def retry_run(session: Session, ctx: ProjectContext, run_id: uuid.UUID) -> RunOut:
    """Continue a partial, failed or cancelled run: classify what has no result yet, then
    aggregate and narrate again."""
    run = _run_or_404(session, ctx, run_id)
    if run.status not in RETRYABLE_STATUSES:
        raise Conflict(f"A {run.status} run can't be retried", details={"status": run.status})
    if not _existing_datasets(session, run):
        raise ValidationFailed("The run's dataset was deleted")
    check_quota(session, ctx.workspace_id, QuotaKind.LLM_TOKENS)
    run.status = "queued"
    run.error = None
    run.completed_at = None
    run.user_story_generation = None  # the retried run asks for a fresh generation when it finishes
    session.commit()
    enqueue(RUN_JOB, {"analysis_run_id": str(run.id)})
    session.refresh(run)
    return _out(run)


def list_extractions(
    session: Session,
    ctx: ProjectContext,
    run_id: uuid.UUID,
    *,
    feature: str | None,
    sentiment: str | None,
    is_feedback: bool | None = None,
    limit: int,
    offset: int,
) -> dict:
    run = _run_or_404(session, ctx, run_id)
    rows, total = repo.list_extractions(
        session, run.id, feature=feature, sentiment=sentiment, is_feedback=is_feedback, limit=limit, offset=offset
    )
    taxonomy = get_taxonomy(session, run.taxonomy_id) if run.taxonomy_id else None
    names = {f.key: f.name for f in taxonomy.features} if taxonomy else {}
    items = get_items(session, [r.feedback_item_id for r in rows])
    out = []
    for row in rows:
        item = items.get(row.feedback_item_id)
        out.append(ExtractionOut(
            feedback_item_id=row.feedback_item_id,
            text=item.text if item else None,
            attributes=item.attributes if item else {},
            sentiment=row.sentiment,
            features=[
                ExtractionFeature(
                    key=key, name=names.get(key, key),
                    sentiment=row.feature_sentiments.get(key, row.sentiment),
                    confidence=row.feature_confidences.get(key),
                )
                for key in row.feature_keys
            ],
            rationale=row.rationale,
            is_feedback=row.is_feedback,
            batch_index=row.batch_index,
        ))
    return {"items": out, "total": total, "limit": limit, "offset": offset}


# --- The job -------------------------------------------------------------------------------------


def execute_run(session: Session, run_id: uuid.UUID) -> str | None:
    """Run (or continue) a queued or running run; anything else is left alone. Returns the
    status it ends in (None for an unknown run). Failures are recorded on the run."""
    run = repo.get_run(session, run_id, for_update=True)
    if run is None or run.status not in ACTIVE_STATUSES:
        session.rollback()
        return run.status if run else None
    run.status = "running"
    run.started_at = run.started_at or utcnow()
    run.error = None
    session.commit()
    try:
        _pipeline(session, run)
    except Exception as exc:
        session.rollback()
        if isinstance(exc, AppError):
            message = exc.message
            logger.warning("Analysis run failed: %s", message, extra={"analysis_run_id": str(run_id)})
        else:
            message = "Unexpected error while analysing the feedback"
            logger.exception("Analysis run crashed", extra={"analysis_run_id": str(run_id)})
        _finish(session, run_id, "failed", error=message[:2000])
    status = repo.current_status(session, run_id)
    session.commit()
    if status in FINISHED_STATUSES:
        _request_user_stories(session, run_id)
    return status


def _request_user_stories(session: Session, run_id: uuid.UUID) -> None:
    """Queue the user-story generation of a run that just finished, if it asked for one and has
    none recorded yet. Never raises: the run's own outcome stands whatever happens here."""
    run = repo.get_run(session, run_id)
    wanted = run is not None and run.generate_user_stories and not run.user_story_generation
    project_id = run.project_id if run is not None else None
    session.commit()
    if not wanted:
        return
    try:
        enqueue(GENERATE_USER_STORIES_JOB, {"analysis_run_id": str(run_id), "project_id": str(project_id)})
    except Exception:
        session.rollback()
        logger.exception("Could not queue the user-story generation", extra={"analysis_run_id": str(run_id)})
        record_user_story_generation(
            session, run_id, {"status": "failed", "message": "The user-story generation could not be queued"}
        )
        session.commit()


def _finish(session: Session, run_id: uuid.UUID, status: str, **values) -> bool:
    """Set the final status unless the run was cancelled or deleted meanwhile."""
    run = repo.get_run(session, run_id, for_update=True)
    if run is None:
        session.rollback()
        return False
    session.refresh(run)
    if run.status != "running":
        session.rollback()
        return False
    run.status = status
    run.completed_at = utcnow()
    for name, value in values.items():
        setattr(run, name, value)
    session.commit()
    return True


def _pipeline(session: Session, run: AnalysisRun) -> None:
    project = get_project(session, run.project_id)
    if project is None:
        raise NotFound("The project no longer exists")
    datasets = _existing_datasets(session, run)
    if not datasets:
        raise AnalysisFailed("The run's dataset was deleted")
    # Feature discovery samples one dataset: the largest of a combined run.
    dataset = max(datasets, key=lambda d: d.item_count)

    def context(task_type: str) -> UsageContext:
        return UsageContext(
            task_type=task_type, workspace_id=project.workspace_id, project_id=project.id, user_id=run.requested_by_id
        )

    items = [item for d in datasets for item in iter_items(session, d.id)]
    if not items:
        raise AnalysisFailed("The dataset has no feedback")
    run.items_total = len(items)
    taxonomy = _ensure_taxonomy(session, run, dataset.id, context)
    if not taxonomy.features:
        raise AnalysisFailed("The project has no features to classify feedback into")

    while True:
        stopped = _classify_pending(session, run, items, taxonomy, project.workspace_id, context(CLASSIFY_TASK))
        if stopped == "cancelled":
            return
        if stopped == "circuit_open":
            raise AnalysisFailed("Azure OpenAI is unavailable; retry the run later")
        records = _records(session, run.id, items)
        refreshed = _maybe_refresh_taxonomy(session, run, dataset.id, taxonomy, records, context)
        if refreshed is None:
            break
        taxonomy = refreshed

    failed = len(items) - len(records)
    run.items_classified, run.items_failed = len(records), failed
    session.commit()
    if not records:
        raise AnalysisFailed("No comment could be classified")
    if failed / len(items) > get_settings().analysis_max_failure_rate:
        raise AnalysisFailed(f"{failed} of {len(items)} comments could not be classified")

    resolution = resolve_gaps(records, taxonomy.features, context("analysis_gap_review"))
    records = resolution.records
    features = (*taxonomy.features, *resolution.additions)
    results = aggregate(features, records, items_total=len(items), failed=failed)
    feedback = feedback_only(records)  # the narration sees only what the results count
    evidence = [
        {"aspect_key": key, "sentiment": r.feature_sentiments.get(key, r.sentiment), "text": r.text,
         "attributes": r.attributes, "confidence": r.feature_confidences.get(key, "")}
        for r in feedback for key in r.feature_keys
    ]
    template = resolve_prompt(session, "narration", workspace_id=project.workspace_id)
    attributes = {str(r.item_id): r.attributes for r in feedback if r.attributes}
    narration.apply(
        results, narration.narrate(template, results, evidence, attributes, context=context(narration.TASK_TYPE))
    )
    results["gap_review"] = resolution.report
    finish_keywords(results)
    results["domain"] = taxonomy.domain
    # Publish the extraction updates, version and results in one transaction. _finish
    # rolls everything back if this run was cancelled during the model calls.
    taxonomy = extend_analysis_taxonomy(session, taxonomy, resolution.additions, dataset.id, run.requested_by_id)
    if resolution.assignments:
        for row in repo.iter_extractions(session, run.id):
            match = resolution.assignments.get(str(row.feedback_item_id))
            if match:
                key, sentiment = match
                row.feature_keys = [key]
                row.feature_sentiments = {key: sentiment}
                row.feature_confidences = {key: "medium"}
    _finish(session, run.id, "partial" if failed else "completed", results=results, taxonomy_id=taxonomy.id)


def _ensure_taxonomy(
    session: Session, run: AnalysisRun, dataset_id: uuid.UUID, context: Callable[[str], UsageContext]
) -> TaxonomyInfo:
    """The taxonomy version the run uses: pinned on its first execution (discovering one when the
    project has none, or when the run asks to rediscover) and counted towards the cooldown."""
    if run.taxonomy_id is not None:
        pinned = get_taxonomy(session, run.taxonomy_id)
        if pinned is not None:
            return pinned
    taxonomy = get_active_taxonomy(session, run.project_id)
    if taxonomy is None or (run.rediscover_features and not run.taxonomy_refreshed):
        taxonomy = discover_taxonomy(session, run.project_id, dataset_id, context=context("taxonomy_discovery"))
        run.taxonomy_refreshed = True
    run.taxonomy_id = taxonomy.id
    taxonomy = record_analysis(session, taxonomy.id)
    session.commit()
    return taxonomy


def _maybe_refresh_taxonomy(
    session: Session,
    run: AnalysisRun,
    dataset_id: uuid.UUID,
    taxonomy: TaxonomyInfo,
    records: Sequence[Record],
    context: Callable[[str], UsageContext],
) -> TaxonomyInfo | None:
    """After a poorly mapped pass (under 30%), extend or replace the features as
    ``should_regenerate`` decides, and start the classification over. Once per run; a failed
    discovery keeps the current features. Returns the new version, or None to go on."""
    rate = mapping_rate(records)
    if run.taxonomy_refreshed or rate is None or rate >= AUTO_REGENERATE_BELOW:
        return None
    decision = should_regenerate(taxonomy, rate)
    run.taxonomy_refreshed = True
    session.commit()
    if decision == Regeneration.KEEP:
        return None
    logger.info(
        "Few comments matched the features; %s them", decision.value,
        extra={"analysis_run_id": str(run.id), "mapping_rate": round(rate, 3)},
    )
    try:
        refreshed = discover_taxonomy(
            session, run.project_id, dataset_id, context=context("taxonomy_discovery"),
            extend=decision == Regeneration.EXTEND,
        )
    except AppError as exc:
        session.rollback()
        logger.warning("Feature rediscovery failed; keeping the current features: %s", exc.message)
        return None
    run.taxonomy_id = refreshed.id
    refreshed = record_analysis(session, refreshed.id)
    repo.delete_extractions(session, run.id)
    run.items_classified = 0
    session.commit()
    return refreshed


def _classify_pending(
    session: Session,
    run: AnalysisRun,
    items: Sequence[FeedbackItemInfo],
    taxonomy: TaxonomyInfo,
    workspace_id: uuid.UUID,
    context: UsageContext,
) -> str | None:
    """Classify the items without an extraction, committing batch by batch. Returns None when
    done, ``"cancelled"`` when the run was cancelled (or deleted) meanwhile, ``"circuit_open"``
    when Azure OpenAI is down."""
    settings = get_settings()
    done = repo.extracted_item_ids(session, run.id)
    pending = [
        WorkItem(index, item.id, item.text)
        for index, item in enumerate(items)
        if item.id not in done
    ]
    size = settings.analysis_batch_size
    batches = [pending[i:i + size] for i in range(0, len(pending), size)]
    run.batches_total, run.batches_done, run.batches_failed = len(batches), 0, 0
    run.items_classified, run.items_failed = len(done), 0
    session.commit()
    if not batches:
        return None

    classifier = Classifier(resolve_prompt(session, "classification", workspace_id=workspace_id), taxonomy.features, context)
    queue = iter(enumerate(batches))
    stopped: str | None = None
    with ThreadPoolExecutor(max_workers=min(settings.analysis_concurrency, len(batches))) as pool:
        in_flight: set[Future] = set()

        def submit_next() -> None:
            nxt = next(queue, None)
            if nxt is not None:
                in_flight.add(pool.submit(log_context.in_context(classifier.classify_batch), *nxt))

        for _ in range(settings.analysis_concurrency):
            submit_next()
        while in_flight:
            finished, _ = wait(in_flight, return_when=FIRST_COMPLETED)
            for future in finished:
                in_flight.discard(future)
                outcome = future.result()
                _save_batch(session, run, outcome)
                if outcome.circuit_open:
                    stopped = "circuit_open"
            if stopped is None and repo.current_status(session, run.id) != "running":
                stopped = "cancelled"
            session.commit()
            if stopped is None:
                for _ in finished:
                    submit_next()
    return stopped


def _save_batch(session: Session, run: AnalysisRun, outcome: BatchOutcome) -> None:
    now = utcnow()
    rows = [
        {
            "id": uuid.uuid4(),
            "created_at": now,
            "updated_at": now,
            "run_id": run.id,
            "feedback_item_id": o.item.item_id,
            "item_index": o.item.index,
            "batch_index": outcome.batch_index,
            "sentiment": o.classification.sentiment,
            "feature_keys": list(o.classification.feature_keys),
            "feature_sentiments": o.classification.feature_sentiments,
            "feature_confidences": o.classification.feature_confidences,
            "rationale": o.classification.rationale,
            "is_feedback": o.classification.is_feedback,
        }
        for o in outcome.outcomes
        if o.classification is not None
    ]
    repo.add_extractions(session, rows)
    failed = len(outcome.failed)
    run.batches_done += 1
    run.batches_failed += 1 if failed else 0
    run.items_classified += len(rows)
    run.items_failed += failed
    session.commit()


def _records(session: Session, run_id: uuid.UUID, items: Sequence[FeedbackItemInfo]) -> list[Record]:
    by_id = {item.id: item for item in items}
    position = {item.id: index for index, item in enumerate(items)}
    records = []
    for row in repo.iter_extractions(session, run_id):
        item = by_id.get(row.feedback_item_id)
        if item is None:
            continue
        records.append(Record(
            item_id=item.id, text=item.text, attributes=item.attributes, sentiment=row.sentiment,
            feature_keys=tuple(row.feature_keys), feature_sentiments=dict(row.feature_sentiments),
            feature_confidences=dict(row.feature_confidences), is_feedback=row.is_feedback,
        ))
    records.sort(key=lambda r: position[r.item_id])
    return records
