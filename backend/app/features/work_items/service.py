"""Work items: generating them from a finished analysis run, reviewing them, and pushing them to the
project's linked tracker.

Generation is a job (``work_items.generate`` ``{user_story_id}``): ``POST .../user-stories`` checks
the ``WORK_ITEM_GENERATION`` quota, creates a queued user story, charges one unit and enqueues.
A finished analysis run that asked for user stories does the same through the
``work_items.generate_for_run`` job (enqueued by the analysis job, by name); its outcome, including
a quota refusal, is recorded on the run (``analysis.record_user_story_generation``). The
job reads the run's classified comments through the analysis exports and runs
``generation.pipeline``; the items and the ``completed`` status are written in one commit, so a
crashed job leaves no partial set and a re-run starts clean. The quota is not refunded when a
generation fails.

Review: ``pending`` → ``approved`` / ``dismissed`` / ``snoozed`` (until a date; it reads as
``pending`` again once that passes, decided when reading) / ``merged`` (absorbed by another item).
Reopen puts a dismissed, snoozed or approved item back to ``pending``; merged and pushed items stay.
An item has exactly one review status, so snoozing an approved item withdraws the approval: it
counts as ``snoozed`` (not ``approved``) in the stats and reads as ``pending`` when the snooze ends.
The UI's undo re-approves it.

Push: the project's tracker external link (``projects.external_links``) names the tracker project;
the workspace's account for that provider (or the link's ``integrationAccountId``) pushes it through
``integrations.push_work_item``. The created item's id, key and URL are written back on the work
item in the same request; a failure stores ``push_status = failed`` and the provider's message,
and pushing again retries it. An item is pushed at most once (409 afterwards).
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import asdict
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import utcnow
from app.core.errors import AppError, Conflict, NotFound, QuotaExceeded, UpstreamError, ValidationFailed
from app.features.analysis import RunInfo, get_run, iter_extractions, record_user_story_generation
from app.features.billing import QuotaKind, check_quota, consume_quota
from app.features.integrations import WorkItemPayload, find_account, push_work_item
from app.features.projects import ProjectContext, get_project
from app.features.prompts import resolve_prompt
from app.features.work_items import repository as repo
from app.features.work_items import rewrite as rewriting
from app.features.work_items.generation.dedupe import cluster_evidence
from app.features.work_items.generation.pipeline import GenerationFailed, JsonModel, generate
from app.features.work_items.generation.priority import PriorityPolicy
from app.features.work_items.generation.schemas import UNMAPPED_KEY, EvidenceRecord, GeneratedItem
from app.features.work_items.models import ACTIVE_STORY_STATUSES, UserStory, WorkItem, WorkItemQualityRule
from app.features.work_items.schemas import (
    BulkApproveOut,
    BulkDeleteOut,
    BulkPushIn,
    BulkPushOut,
    DismissIn,
    ExternalRefOut,
    IdsIn,
    ItemQuality,
    MergeIn,
    PushIn,
    QualityCheckOut,
    QualityIssue,
    QualityRules,
    RewriteIn,
    RewriteOut,
    SnoozeIn,
    StatsOut,
    UserStoryIn,
    UserStoryOut,
    UserStoryUpdate,
    WorkItemOut,
    WorkItemUpdate,
)
from app.infrastructure.llm import UsageContext
from app.jobs import enqueue

logger = logging.getLogger(__name__)

GENERATE_JOB = "work_items.generate"
#: Enqueued by the analysis job when a run that asked for user stories finishes.
GENERATE_FOR_RUN_JOB = "work_items.generate_for_run"
ANALYST_TASK = "work_item_generation"
MERGE_TASK = "work_item_merge"
EVIDENCE_REVIEW_TASK = "work_item_evidence_review"
REWRITE_TASK = "work_item_rewrite"
TRACKERS = ("azure", "jira", "asana", "linear")
FINISHED_RUN_STATUSES = ("completed", "partial")

#: The analyst's item kinds as tracker types.
_TRACKER_TYPE = {"bug": "bug", "improvement": "story", "feature_request": "feature", "strength": "task"}


class TrackerNotLinked(AppError):
    status_code, code, default_message = 422, "tracker_not_linked", "This project is not linked to a work tracker"


class AlreadyGenerated(Conflict):
    code = "user_stories_already_generated"
    default_message = 'User stories were already generated for this analysis. Send {"regenerate": true} to generate them again.'


class GenerationInProgress(Conflict):
    code = "user_stories_generation_in_progress"
    default_message = "User stories are already being generated for this analysis."


# --- Output -------------------------------------------------------------------------------------


def _status(item: WorkItem, now: datetime) -> str:
    if item.status == "snoozed" and item.snoozed_until is not None and item.snoozed_until <= now:
        return "pending"
    return item.status


def customer_count(evidence: list[dict]) -> int:
    """Distinct customer comments in stored evidence: each quote's feedback item and the copies
    folded into it (evidence stored before ``duplicate_ids`` existed counts its ``duplicates``)."""
    ids: set[str] = set()
    uncounted = 0
    for entry in evidence or []:
        ids.add(str(entry.get("feedback_item_id")))
        copies = [str(i) for i in entry.get("duplicate_ids") or []]
        ids.update(copies)
        if not copies:
            uncounted += int(entry.get("duplicates") or 0)
    return len(ids) + uncounted


def _impact_score(item: WorkItem) -> float:
    try:
        return float((item.priority_breakdown or {}).get("score") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _item_out(item: WorkItem, now: datetime | None = None, ranks: dict[uuid.UUID, int] | None = None) -> WorkItemOut:
    external = None
    if item.external_id:
        external = ExternalRefOut(provider=item.external_provider or "", id=item.external_id, key=item.external_key, url=item.external_url)
    return WorkItemOut(
        id=item.id, project_id=item.project_id, user_story_id=item.user_story_id, title=item.title,
        description=item.description, acceptance_criteria=item.acceptance_criteria,
        business_value=item.business_value, effort=item.effort, type=item.type, priority=item.priority,
        severity=item.severity, category=item.category, feature_key=item.feature_key, tags=list(item.tags or []),
        evidence=item.evidence or [], affected_segments=item.affected_segments or {},
        priority_breakdown=item.priority_breakdown or None, customer_count=customer_count(item.evidence or []),
        impact_score=_impact_score(item), impact_rank=(ranks or {}).get(item.id),
        status=_status(item, now or utcnow()),
        snoozed_until=item.snoozed_until, dismiss_reason=item.dismiss_reason, merged_into_id=item.merged_into_id,
        status_changed_at=item.status_changed_at, status_changed_by_id=item.status_changed_by_id,
        push_status=item.push_status, push_error=item.push_error, pushed_at=item.pushed_at, external=external,
        created_at=item.created_at, updated_at=item.updated_at,
    )


def _story_out(story: UserStory, count: int) -> UserStoryOut:
    return UserStoryOut(
        id=story.id, project_id=story.project_id, analysis_run_id=story.analysis_run_id, title=story.title,
        status=story.status, error=story.error, requested_by_id=story.requested_by_id, work_item_count=count,
        report=story.report or {}, created_at=story.created_at, completed_at=story.completed_at,
    )


def _story_or_404(session: Session, ctx: ProjectContext, story_id: uuid.UUID) -> UserStory:
    story = repo.get_story(session, ctx.id, story_id)
    if story is None:
        raise NotFound("User story not found")
    return story


def _item_or_404(session: Session, ctx: ProjectContext, item_id: uuid.UUID) -> WorkItem:
    item = repo.get_item(session, ctx.id, item_id, for_update=True)
    if item is None:
        raise NotFound("Work item not found")
    return item


# --- User stories (generation) ------------------------------------------------------------------


def start_generation(session: Session, ctx: ProjectContext, body: UserStoryIn) -> UserStoryOut:
    """Create a user story from a finished run, charge the quota and queue the generation.
    Refused (429) when the generation count or the month's LLM tokens are used up.

    Refused (409) when the run already has a generation queued or running (even with
    ``regenerate``: two concurrent generations would write duplicate items), or a completed one
    and the body does not say ``regenerate: true``. Failed generations do not count."""
    run = get_run(session, body.analysis_run_id, project_id=ctx.id)
    if run.status not in FINISHED_RUN_STATUSES:
        raise ValidationFailed("Work items can only be generated from a finished analysis run")
    statuses = repo.story_statuses_for_run(session, ctx.id, run.id)
    if statuses & set(ACTIVE_STORY_STATUSES):
        raise GenerationInProgress()
    if "completed" in statuses and not body.regenerate:
        raise AlreadyGenerated()
    story = _charge_and_create_story(session, ctx.workspace_id, run, requested_by_id=ctx.user.id, title=body.title)
    session.commit()
    enqueue(GENERATE_JOB, {"user_story_id": str(story.id)})
    session.refresh(story)  # an inline runner has already run it
    return _story_out(story, repo.item_counts(session, [story.id]).get(story.id, 0))


def _charge_and_create_story(
    session: Session, workspace_id: uuid.UUID, run: RunInfo, *, requested_by_id: uuid.UUID | None, title: str | None
) -> UserStory:
    """Check the quotas (``QuotaExceeded`` when used up), add a queued story and charge one
    generation. Does not commit."""
    check_quota(session, workspace_id, QuotaKind.WORK_ITEM_GENERATION)
    check_quota(session, workspace_id, QuotaKind.LLM_TOKENS)
    story = UserStory(
        project_id=run.project_id,
        analysis_run_id=run.id,
        title=title or f"Work items from {run.name}",
        status="queued",
        requested_by_id=requested_by_id,
    )
    repo.add(session, story)
    consume_quota(session, workspace_id, QuotaKind.WORK_ITEM_GENERATION)
    return story


def generate_for_finished_run(session: Session, run_id: uuid.UUID, project_id: uuid.UUID) -> str:
    """The ``work_items.generate_for_run`` job: charge and queue a user story for a run that just
    finished, recording the outcome on the run. Idempotent: a story created since the run last
    finished counts as done. Returns ``queued`` / ``refused`` / ``exists`` / ``skipped``."""
    try:
        run = get_run(session, run_id, project_id=project_id)
    except NotFound:
        session.rollback()
        return "skipped"
    project = get_project(session, project_id)
    if project is None or run.status not in FINISHED_RUN_STATUSES:
        session.rollback()
        return "skipped"
    latest, _ = repo.list_stories(session, project_id, analysis_run_id=run.id, limit=1, offset=0)
    if latest and run.completed_at is not None and latest[0].created_at >= run.completed_at:
        record_user_story_generation(session, run.id, {"status": "queued", "user_story_id": str(latest[0].id)})
        session.commit()
        return "exists"
    try:
        story = _charge_and_create_story(session, project.workspace_id, run, requested_by_id=run.requested_by_id, title=None)
    except QuotaExceeded as exc:
        session.rollback()
        record_user_story_generation(session, run.id, {
            "status": "refused", "code": exc.code, "message": exc.message, "quota_kind": exc.details.get("kind"),
        })
        session.commit()
        logger.info("User-story generation refused: %s", exc.message, extra={"analysis_run_id": str(run_id)})
        return "refused"
    record_user_story_generation(session, run.id, {"status": "queued", "user_story_id": str(story.id)})
    session.commit()
    enqueue(GENERATE_JOB, {"user_story_id": str(story.id)})
    return "queued"


def list_stories(session: Session, ctx: ProjectContext, *, analysis_run_id: uuid.UUID | None, limit: int, offset: int) -> dict:
    rows, total = repo.list_stories(session, ctx.id, analysis_run_id=analysis_run_id, limit=limit, offset=offset)
    counts = repo.item_counts(session, [s.id for s in rows])
    return {"items": [_story_out(s, counts.get(s.id, 0)) for s in rows], "total": total, "limit": limit, "offset": offset}


def get_story(session: Session, ctx: ProjectContext, story_id: uuid.UUID) -> UserStoryOut:
    story = _story_or_404(session, ctx, story_id)
    return _story_out(story, repo.item_counts(session, [story.id]).get(story.id, 0))


def rename_story(session: Session, ctx: ProjectContext, story_id: uuid.UUID, body: UserStoryUpdate) -> UserStoryOut:
    story = _story_or_404(session, ctx, story_id)
    title = body.title.strip()
    if not title:
        raise ValidationFailed("The title cannot be empty")
    story.title = title
    session.commit()
    return get_story(session, ctx, story_id)


def delete_story(session: Session, ctx: ProjectContext, story_id: uuid.UUID) -> None:
    """Delete the story and its work items."""
    repo.delete_obj(session, _story_or_404(session, ctx, story_id))
    session.commit()


def bulk_delete_stories(session: Session, ctx: ProjectContext, body: IdsIn) -> BulkDeleteOut:
    stories = repo.stories_in(session, ctx.id, body.ids)
    for story in stories:
        session.delete(story)
    session.commit()
    deleted = {s.id for s in stories}
    return BulkDeleteOut(deleted=[i for i in body.ids if i in deleted], not_found=[i for i in body.ids if i not in deleted])


# --- The job ------------------------------------------------------------------------------------


#: Key in ``UserStory.report`` naming the attempt that owns a running generation.
ATTEMPT_KEY = "attempt"


def _owns(story: UserStory | None, attempt: str) -> bool:
    return story is not None and story.status == "running" and (story.report or {}).get(ATTEMPT_KEY) == attempt


def execute_generation(session: Session, story_id: uuid.UUID) -> str | None:
    """Generate the story's work items unless it already finished; returns its final status
    (None if it no longer exists).

    Every attempt claims the story with a fresh token and writes its result only while it still
    owns it. A job runner can start a second attempt while the first is still running (a timeout
    does not stop a sync thread, then the job is retried); the newer attempt takes over, and the
    older one discards its result instead of replacing the newer one's work items or failing a
    story that has completed."""
    story = repo.lock_story(session, story_id)
    if story is None or story.status not in ACTIVE_STORY_STATUSES:
        session.rollback()
        return story.status if story else None
    attempt = uuid.uuid4().hex
    story.status, story.error = "running", None
    story.report = {ATTEMPT_KEY: attempt}
    session.commit()

    try:
        items, report, names = _generate(session, story)
    except Exception as exc:
        session.rollback()
        if isinstance(exc, AppError):
            message = exc.message
        elif isinstance(exc, GenerationFailed):
            message = str(exc)
        else:
            message = "Unexpected error while generating work items"
            logger.exception("Work-item generation crashed", extra={"user_story_id": str(story_id)})
        logger.warning("Work-item generation failed: %s", message, extra={"user_story_id": str(story_id)})
        story = repo.lock_story(session, story_id)
        if not _owns(story, attempt):
            return _superseded(session, story, story_id)
        return _finish(session, story_id, "failed", error=message[:2000])

    story = repo.lock_story(session, story_id)
    if not _owns(story, attempt):
        return _superseded(session, story, story_id)
    repo.delete_story_items(session, story_id)
    repo.add_all(session, [_work_item(story, item, names) for item in items])
    return _finish(session, story_id, "completed", report=report)


def _superseded(session: Session, story: UserStory | None, story_id: uuid.UUID) -> str | None:
    """This attempt no longer owns the story (deleted, finished or taken over): keep what is there."""
    session.rollback()
    if story is not None:
        logger.warning("Work-item generation attempt superseded; its result is discarded",
                       extra={"user_story_id": str(story_id), "status": story.status})
    return story.status if story is not None else None


def _finish(session: Session, story_id: uuid.UUID, status: str, **values) -> str | None:
    story = repo.lock_story(session, story_id)
    if story is None:
        session.rollback()
        return None
    story.status = status
    story.completed_at = utcnow()
    for name, value in values.items():
        setattr(story, name, value)
    session.commit()
    return status


def _generate(session: Session, story: UserStory) -> tuple[list[GeneratedItem], dict, dict[str, str]]:
    project = get_project(session, story.project_id)
    if project is None:
        raise NotFound("The project no longer exists")
    if story.analysis_run_id is None:
        raise GenerationFailed("The analysis run was deleted")
    run = get_run(session, story.analysis_run_id, project_id=story.project_id)
    features = (run.results or {}).get("features") or []
    extractions = list(iter_extractions(session, run.id))
    template = resolve_prompt(session, "work_items", workspace_id=project.workspace_id)
    user_id = story.requested_by_id
    session.commit()  # no transaction held open across the model calls

    def context(task_type: str) -> UsageContext:
        return UsageContext(task_type=task_type, workspace_id=project.workspace_id, project_id=project.id, user_id=user_id)

    settings = get_settings()
    model = JsonModel(
        reasoning_effort=settings.work_item_reasoning_effort,
        max_output_tokens=settings.work_item_max_output_tokens,
    )
    result = generate(
        extractions, features, template=template,
        analyst_llm=model.bind(context(ANALYST_TASK)), merge_llm=model.bind(context(MERGE_TASK)),
        evidence_llm=model.bind(context(EVIDENCE_REVIEW_TASK)),
        max_records_per_feature=settings.work_item_max_records_per_feature,
        max_unmapped_records=settings.work_item_max_unmapped_records,
        max_coverage_records=settings.work_item_max_coverage_records,
        condense_max_calls=settings.work_item_condense_max_calls,
        attribution_max_calls=settings.work_item_attribution_max_calls,
        attribution_batch_size=settings.work_item_attribution_batch_size,
        priority_policy=priority_policy(settings),
    )
    names = {f["key"]: f.get("name") or f["key"] for f in features}
    return result.items, {**result.report, "llm_calls": model.calls}, names


def priority_policy(settings) -> PriorityPolicy:
    return PriorityPolicy(
        critical_min_customers=settings.work_item_critical_min_customers,
        critical_min_reach=settings.work_item_critical_min_reach,
        high_min_customers=settings.work_item_high_min_customers,
        high_min_reach=settings.work_item_high_min_reach,
        critical_max_share=settings.work_item_critical_max_share,
        high_max_share=settings.work_item_high_max_share,
        safety_min_customers=settings.work_item_safety_min_customers,
    )


def _work_item(story: UserStory, item: GeneratedItem, feature_names: dict[str, str]) -> WorkItem:
    feature_key = None if item.theme == UNMAPPED_KEY else item.theme
    tags = [t for t in (feature_names.get(feature_key) if feature_key else None, item.category) if t]
    return WorkItem(
        project_id=story.project_id,
        user_story_id=story.id,
        title=item.title,
        description=item.description,
        acceptance_criteria=item.acceptance_criteria,
        business_value=item.business_value,
        type=_TRACKER_TYPE.get(item.type, "task"),
        priority=item.priority,
        severity=item.severity,
        category=item.category,
        feature_key=feature_key,
        tags=tags,
        evidence=item.evidence,
        affected_segments=item.affected_segments,
        priority_breakdown=asdict(item.priority_breakdown),
    )


def count_open_work_items(session: Session, project_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    """Per project, its work items that are not dismissed or merged into another (one query; no
    access check, projects without any are missing)."""
    return repo.count_open_by_project(session, project_ids)


# --- Reading and editing work items -------------------------------------------------------------


def list_items(
    session: Session,
    ctx: ProjectContext,
    *,
    status: str | None,
    feature_key: str | None,
    user_story_id: uuid.UUID | None,
    priority: str | None,
    limit: int,
    offset: int,
    analysis_run_id: uuid.UUID | None = None,
) -> dict:
    now = utcnow()
    rows, total = repo.list_items(
        session, ctx.id, now=now, status=status, feature_key=feature_key, user_story_id=user_story_id,
        priority=priority, limit=limit, offset=offset, analysis_run_id=analysis_run_id,
    )
    ranks = repo.impact_ranks(session, {i.user_story_id for i in rows})
    return {"items": [_item_out(i, now, ranks) for i in rows], "total": total, "limit": limit, "offset": offset}


def get_item(session: Session, ctx: ProjectContext, item_id: uuid.UUID) -> WorkItemOut:
    item = repo.get_item(session, ctx.id, item_id)
    if item is None:
        raise NotFound("Work item not found")
    return _item_out(item, ranks=repo.impact_ranks(session, [item.user_story_id]))


def update_item(session: Session, ctx: ProjectContext, item_id: uuid.UUID, body: WorkItemUpdate) -> WorkItemOut:
    item = _item_or_404(session, ctx, item_id)
    changes = body.model_dump(exclude_unset=True)
    for name in ("title", "type", "priority", "tags"):
        if name in changes and changes[name] is None:
            raise ValidationFailed(f"{name} cannot be null")
    if "title" in changes:
        changes["title"] = changes["title"].strip()
        if not changes["title"]:
            raise ValidationFailed("The title cannot be empty")
    if "tags" in changes:
        changes["tags"] = list(dict.fromkeys(t.strip() for t in changes["tags"] if t.strip()))
    for name in ("description", "acceptance_criteria", "business_value", "effort"):
        if name in changes and changes[name] is None:
            changes[name] = ""
    for name, value in changes.items():
        setattr(item, name, value)
    session.commit()
    return _item_out(item)


def rewrite_item(session: Session, ctx: ProjectContext, item_id: uuid.UUID, body: RewriteIn) -> RewriteOut:
    """Propose a rewrite of the item's title, description and acceptance criteria; saves nothing.
    Refused (429) once the workspace's LLM tokens are used up; the call's tokens are counted."""
    item = _item_or_404(session, ctx, item_id)
    check_quota(session, ctx.workspace_id, QuotaKind.LLM_TOKENS)
    prompt = rewriting.build_prompt(item, body.instruction)
    context = UsageContext(task_type=REWRITE_TASK, workspace_id=ctx.workspace_id, project_id=ctx.id, user_id=ctx.user.id)
    session.commit()  # no transaction held open across the model call
    try:
        answer = JsonModel().bind(context)(prompt)
    except GenerationFailed as exc:
        raise UpstreamError("The language model did not return a rewrite") from exc
    return rewriting.parse_answer(answer, item)


def delete_item(session: Session, ctx: ProjectContext, item_id: uuid.UUID) -> None:
    repo.delete_obj(session, _item_or_404(session, ctx, item_id))
    session.commit()


def bulk_delete_items(session: Session, ctx: ProjectContext, body: IdsIn) -> BulkDeleteOut:
    """Delete exactly the selected items of this project; nothing else is touched."""
    deleted = set(repo.delete_items(session, ctx.id, body.ids))
    session.commit()
    return BulkDeleteOut(deleted=[i for i in body.ids if i in deleted], not_found=[i for i in body.ids if i not in deleted])


def stats(session: Session, ctx: ProjectContext) -> StatsOut:
    now = utcnow()
    week_start = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return StatsOut(**repo.status_counts(session, ctx.id, now=now, week_start=week_start))


# --- Review -------------------------------------------------------------------------------------


def _set_status(item: WorkItem, ctx: ProjectContext, status: str) -> None:
    if item.status == "merged":
        raise Conflict("This work item was merged into another one")
    item.status = status
    item.status_changed_at = utcnow()
    item.status_changed_by_id = ctx.user.id
    item.snoozed_until = None
    item.dismiss_reason = None


def approve(session: Session, ctx: ProjectContext, item_id: uuid.UUID) -> WorkItemOut:
    item = _item_or_404(session, ctx, item_id)
    _set_status(item, ctx, "approved")
    session.commit()
    return _item_out(item)


def dismiss(session: Session, ctx: ProjectContext, item_id: uuid.UUID, body: DismissIn) -> WorkItemOut:
    item = _item_or_404(session, ctx, item_id)
    _set_status(item, ctx, "dismissed")
    item.dismiss_reason = body.reason
    session.commit()
    return _item_out(item)


def snooze(session: Session, ctx: ProjectContext, item_id: uuid.UUID, body: SnoozeIn) -> WorkItemOut:
    item = _item_or_404(session, ctx, item_id)
    _set_status(item, ctx, "snoozed")
    item.snoozed_until = utcnow() + timedelta(days=body.days)
    session.commit()
    return _item_out(item)


def reopen(session: Session, ctx: ProjectContext, item_id: uuid.UUID) -> WorkItemOut:
    item = _item_or_404(session, ctx, item_id)
    if item.push_status == "pushed":
        raise Conflict("A pushed work item cannot be reopened")
    _set_status(item, ctx, "pending")
    session.commit()
    return _item_out(item)


def bulk_approve(session: Session, ctx: ProjectContext, body: IdsIn) -> BulkApproveOut:
    """Approve the selected items (merged ones are left as they are)."""
    items = {i.id: i for i in repo.items_in(session, ctx.id, body.ids)}
    for item in items.values():
        if item.status != "merged":
            _set_status(item, ctx, "approved")
    session.commit()
    now = utcnow()
    return BulkApproveOut(
        items=[_item_out(items[i], now) for i in dict.fromkeys(body.ids) if i in items],
        not_found=[i for i in body.ids if i not in items],
    )


def merge_evidence(target: list[dict], source: list[dict]) -> list[dict]:
    """The target's stored evidence plus the source's, near-identical quotes collapsed by the rule
    used at generation (``dedupe``), so a ticket both items cited is not counted twice.

    Feedback items the target already holds, as a quote or as a folded-in copy, are not added
    again; a quote folded into another brings its own folded-in copies along."""
    known = {str(e.get("feedback_item_id")) for e in target}
    known |= {str(i) for e in target for i in e.get("duplicate_ids") or []}
    combined = [*target, *(e for e in source if str(e.get("feedback_item_id")) not in known)]
    records = [
        EvidenceRecord(
            ref=str(index),
            feedback_item_id=uuid.UUID(str(e["feedback_item_id"])),
            text=e.get("quote") or "",
            metadata=dict(e.get("attributes") or {}),
            author=e.get("author"),
        )
        for index, e in enumerate(combined)
    ]
    merged = []
    for cluster in cluster_evidence(records):
        kept = dict(combined[int(cluster.record.ref)])
        own = str(kept["feedback_item_id"])
        duplicates = int(kept.get("duplicates") or 0)
        ids = [str(i) for i in kept.get("duplicate_ids") or []]
        for record in cluster.absorbed:
            folded = combined[int(record.ref)]
            # A quote of the very same feedback item adds its copies, not itself.
            duplicates += int(folded.get("duplicates") or 0) + (str(record.feedback_item_id) != own)
            ids += [str(record.feedback_item_id), *(str(i) for i in folded.get("duplicate_ids") or [])]
        kept["duplicates"] = duplicates
        kept["duplicate_ids"] = [i for i in dict.fromkeys(ids) if i != own]
        merged.append(kept)
    return merged


def merge(session: Session, ctx: ProjectContext, body: MergeIn) -> WorkItemOut:
    """The source is absorbed by the target: its evidence is added to the target's and it is
    marked ``merged``. Both are checked before anything changes."""
    if body.source_id == body.target_id:
        raise ValidationFailed("A work item cannot be merged into itself")
    source = _item_or_404(session, ctx, body.source_id)
    target = _item_or_404(session, ctx, body.target_id)
    if "merged" in (source.status, target.status):
        raise Conflict("A merged work item cannot be merged again")
    target.evidence = merge_evidence(target.evidence or [], source.evidence or [])
    if target.priority_breakdown:
        # The list orders by the stored count: keep it in step with the merged evidence.
        target.priority_breakdown = {**target.priority_breakdown, "customer_count": customer_count(target.evidence)}
    _set_status(source, ctx, "merged")
    source.merged_into_id = target.id
    session.commit()
    return _item_out(target)


# --- Quality rules ------------------------------------------------------------------------------


def _rules(session: Session, project_id: uuid.UUID) -> QualityRules:
    row = repo.get_rule(session, project_id)
    return QualityRules.model_validate(row) if row else QualityRules()


def get_rules(session: Session, ctx: ProjectContext) -> QualityRules:
    return _rules(session, ctx.id)


def save_rules(session: Session, ctx: ProjectContext, body: QualityRules) -> QualityRules:
    row = repo.get_rule(session, ctx.id)
    if row is None:
        row = WorkItemQualityRule(project_id=ctx.id)
        repo.add(session, row)
    for name, value in body.model_dump().items():
        setattr(row, name, value)
    row.updated_by_id = ctx.user.id
    session.commit()
    return _rules(session, ctx.id)


def _issues(item: WorkItem, rules: QualityRules) -> list[QualityIssue]:
    issues = []
    if rules.require_acceptance_criteria and len(item.acceptance_criteria.strip()) < max(rules.min_acceptance_criteria_length, 1):
        issues.append(QualityIssue(code="missing_acceptance_criteria", message="Acceptance criteria is missing or too short."))
    if rules.require_priority and not item.priority:
        issues.append(QualityIssue(code="missing_priority", message="Priority is required."))
    if rules.require_tags and not item.tags:
        issues.append(QualityIssue(code="missing_tags", message="Tags/labels are required."))
    if len(item.description.strip()) < rules.min_description_length:
        issues.append(QualityIssue(code="description_too_short", message="Description is too short."))
    return issues


def _evaluate(items: list[WorkItem], rules: QualityRules) -> QualityCheckOut:
    reports = [ItemQuality(id=i.id, title=i.title, issues=issues) for i in items if (issues := _issues(i, rules))]
    return QualityCheckOut(
        total_items=len(items), items_with_issues=len(reports), issues=reports,
        allow_push_with_warnings=rules.allow_push_with_warnings,
    )


def quality_check(session: Session, ctx: ProjectContext, body: IdsIn) -> QualityCheckOut:
    items = repo.items_in(session, ctx.id, body.ids)
    missing = set(body.ids) - {i.id for i in items}
    if missing:
        raise NotFound("Work item not found", details={"ids": sorted(str(i) for i in missing)})
    return _evaluate(items, _rules(session, ctx.id))


def _gate(session: Session, ctx: ProjectContext, items: list[WorkItem]) -> None:
    report = _evaluate(items, _rules(session, ctx.id))
    if report.items_with_issues and not report.allow_push_with_warnings:
        raise ValidationFailed(
            "Work items failed the project's quality rules",
            details={"issues": [r.model_dump(mode="json", by_alias=True) for r in report.issues]},
        )


# --- Pushing ------------------------------------------------------------------------------------


def _push_target(session: Session, ctx: ProjectContext, provider: str | None) -> tuple[uuid.UUID, str, str]:
    """``(account id, provider, tracker project id)`` of the project's linked tracker."""
    project = get_project(session, ctx.id)
    links = [
        link for link in (project.external_links if project else [])
        if link.get("provider") in TRACKERS and (provider is None or link.get("provider") == provider)
    ]
    if not links:
        target = f"a {provider} project" if provider else "a work tracker project"
        raise TrackerNotLinked(f"Link this project to {target} before pushing work items")
    if len(links) > 1:
        raise ValidationFailed("This project is linked to several trackers; choose one with provider")
    link = links[0]
    account_id = link.get("integrationAccountId")
    if not account_id:
        account = find_account(session, ctx.workspace_id, link["provider"])
        if account is None:
            raise TrackerNotLinked(f"Connect the {link['provider']} integration before pushing work items")
        account_id = account.id
    return uuid.UUID(str(account_id)), link["provider"], link["externalId"]


def _pushable(item: WorkItem) -> bool:
    return item.push_status != "pushed" and item.status not in ("merged", "dismissed")


def _push(session: Session, ctx: ProjectContext, item: WorkItem, target: tuple[uuid.UUID, str, str]) -> AppError | None:
    """Push one item and record the outcome on it (not committed). Returns the provider error."""
    account_id, provider, project_ref = target
    payload = WorkItemPayload(
        title=item.title, description=item.description, acceptance_criteria=item.acceptance_criteria,
        type=item.type, priority=item.priority, tags=tuple(item.tags or ()),
    )
    item.external_provider = provider
    try:
        ref = push_work_item(session, account_id, project_ref, payload, workspace_id=ctx.workspace_id)
    except AppError as exc:
        item.push_status, item.push_error = "failed", exc.message[:2000]
        logger.info("Work-item push failed", extra={"work_item_id": str(item.id), "provider": provider})
        return exc
    item.push_status, item.push_error, item.pushed_at = "pushed", None, utcnow()
    item.external_id, item.external_key, item.external_url = ref.id, ref.key, ref.url
    if item.status in ("pending", "snoozed"):
        _set_status(item, ctx, "approved")
    return None


def push_item(session: Session, ctx: ProjectContext, item_id: uuid.UUID, body: PushIn) -> WorkItemOut:
    """Push one item (or push a failed one again). A provider failure is stored on the item and
    then returned as the error response."""
    item = _item_or_404(session, ctx, item_id)
    if item.push_status == "pushed":
        raise Conflict("This work item was already pushed")
    if item.status in ("merged", "dismissed"):
        raise Conflict(f"A {item.status} work item cannot be pushed")
    target = _push_target(session, ctx, body.provider)
    _gate(session, ctx, [item])
    error = _push(session, ctx, item, target)
    session.commit()
    if error is not None:
        raise error
    return _item_out(item)


def push_items(session: Session, ctx: ProjectContext, body: BulkPushIn) -> BulkPushOut:
    """Push the selected items; each outcome is committed as soon as it is known, so a ticket that
    was created is never left unrecorded by a later failure."""
    items = {i.id: i for i in repo.items_in(session, ctx.id, body.ids)}
    missing = [i for i in body.ids if i not in items]
    if missing:
        raise NotFound("Work item not found", details={"ids": [str(i) for i in missing]})
    ordered = [items[i] for i in dict.fromkeys(body.ids)]
    todo = [i for i in ordered if _pushable(i)]
    pushed = failed = 0
    if todo:
        target = _push_target(session, ctx, body.provider)
        _gate(session, ctx, todo)
        for item in todo:
            # Lock and re-read the row, as push_item does: a push of the same item running in
            # another request (a double click, a single push) holds it until it commits, and is
            # then seen as pushed instead of creating a second issue.
            session.refresh(item, with_for_update=True)
            if not _pushable(item):
                session.commit()
                continue
            if _push(session, ctx, item, target) is None:
                pushed += 1
            else:
                failed += 1
            session.commit()
    now = utcnow()
    return BulkPushOut(
        items=[_item_out(i, now) for i in ordered], pushed=pushed, failed=failed, skipped=len(ordered) - pushed - failed
    )
