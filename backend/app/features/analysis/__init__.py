"""Analysis: classifying a feedback dataset against the project's product features, then
aggregating and narrating the results, as analysis runs (``analysis_runs``) with one
``comment_extractions`` row per classified comment.

Public interface for other slices (trends, work_items, project_overview read analysis only through these):

- ``get_run(session, run_id, *, project_id) -> RunInfo``: ``NotFound`` (404) unless the run is in
  that project. ``RunInfo``: ``id``, ``project_id``, ``dataset_id``, ``taxonomy_id``,
  ``display_number``, ``name``, ``status`` (``queued`` / ``running`` / ``completed`` / ``partial`` /
  ``failed`` / ``cancelled``), ``items_total``, ``items_classified``, ``items_failed``, ``results``,
  ``created_at``, ``completed_at``, ``requested_by_id``.
- ``list_finished_runs(session, project_id, *, limit=20) -> list[RunInfo]``: the ``completed`` /
  ``partial`` runs, newest first.
- ``latest_run_summaries(session, project_ids) -> dict[project_id, LatestRunSummary]``: one query
  for many projects; per project with a finished run, its newest one's ``run_id``, ``status``,
  ``finished_at``, ``comment_count`` (classified comments) and ``positive`` / ``neutral`` /
  ``negative`` counts. No access check: callers filter the project ids first.
- ``run_activity(session, project_ids, *, recent_limit=3) -> (active, recent)``: two queries for
  many projects; ``RunActivity`` (``id``, ``project_id``, ``display_number``, ``name``, ``status``, ``comment_count``,
  ``started_at``, ``ended_at``) of every ``queued`` / ``running`` run, oldest first, and of the
  ``recent_limit`` runs that ended last (``completed`` / ``partial`` / ``failed`` / ``cancelled``).
  No access check: callers filter the project ids first.
- ``record_user_story_generation(session, run_id, outcome: dict) -> None``: store what became of
  the user-story generation a finished run asked for (``{"status": "queued", "user_story_id"}`` or
  ``{"status": "refused" | "failed", "code", "message", "quota_kind"}``). Does not commit. The
  ``analysis.run`` job enqueues ``work_items.generate_for_run`` ``{analysis_run_id, project_id}``
  (by name) when a run that asked for user stories finishes as ``completed`` / ``partial``.
- ``RunInfo.results``: the aggregated results (snake_case JSON, shape of ``RunResults``):
  ``totals``, ``overall`` (sentiment shares), ``features`` (per feature: ``key``, ``name``,
  ``description``, ``comment_count``, ``sentiment_counts``, ``sentiment`` shares, ``keywords``,
  ``sample_comments``), ``positive_keywords``, ``negative_keywords``, ``insights``, ``dimensions``,
  ``domain``. None until the run finished.
- ``iter_extractions(session, run_id, *, batch_size=1000) -> Iterator[ExtractionInfo]``: every
  classified comment: ``feedback_item_id``, ``text``, ``attributes``, ``sentiment``
  (``positive`` / ``negative`` / ``neutral`` / ``none``), ``features`` (``FeatureSentiment(key,
  sentiment, confidence)``; feature keys of the run's taxonomy version, empty when unmapped) and
  ``is_feedback`` (False for bot lines, auto-replies, agent text...: the results leave those out,
  and so should anything that counts or cites comments).
"""

from app.features.analysis.schemas import RunResults
from app.features.analysis.service import (
    ExtractionInfo,
    FeatureSentiment,
    LatestRunSummary,
    RunActivity,
    RunInfo,
    get_run,
    iter_extractions,
    latest_run_summaries,
    list_finished_runs,
    record_user_story_generation,
    run_activity,
)

__all__ = [
    "ExtractionInfo",
    "FeatureSentiment",
    "LatestRunSummary",
    "RunActivity",
    "RunInfo",
    "RunResults",
    "get_run",
    "iter_extractions",
    "latest_run_summaries",
    "list_finished_runs",
    "record_user_story_generation",
    "run_activity",
]
