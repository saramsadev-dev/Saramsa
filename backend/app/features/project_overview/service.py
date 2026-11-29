"""Summaries of many projects at once (no query per project).

Only projects the user may view are summarised; other ids (another workspace's, unknown ones) are
silently left out, so a stale list on the client never errors.
"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.features.analysis import RunActivity, latest_run_summaries, run_activity
from app.features.identity import User
from app.features.project_overview.schemas import (
    AnalysisActivityOut,
    ProjectSummaryOut,
    RunActivityOut,
    SentimentCounts,
)
from app.features.projects import viewable_project_ids, viewable_project_names
from app.features.work_items import count_open_work_items
from app.features.workspaces import WorkspaceContext


def project_summaries(session: Session, user: User, project_ids: list[uuid.UUID]) -> list[ProjectSummaryOut]:
    """One summary per viewable project, in the order asked (duplicates dropped)."""
    visible = viewable_project_ids(session, project_ids, user.id)
    ordered = [pid for pid in dict.fromkeys(project_ids) if pid in visible]
    runs = latest_run_summaries(session, ordered)
    work_items = count_open_work_items(session, ordered)
    out = []
    for pid in ordered:
        run = runs.get(pid)
        out.append(
            ProjectSummaryOut(
                project_id=pid,
                last_analysed_at=run.finished_at if run else None,
                sentiment=SentimentCounts(positive=run.positive, neutral=run.neutral, negative=run.negative, mixed=run.mixed, none=run.none)
                if run
                else None,
                comment_count=run.comment_count if run else 0,
                work_item_count=work_items.get(pid, 0),
            )
        )
    return out


def analysis_activity(session: Session, ctx: WorkspaceContext) -> AnalysisActivityOut:
    """Every queued/running run and the last 3 that ended, across the workspace's projects the
    user may view."""
    names = viewable_project_names(session, ctx)
    running, recent = run_activity(session, list(names), recent_limit=3)

    def out(run: RunActivity) -> RunActivityOut:
        return RunActivityOut(
            run_id=run.id, project_id=run.project_id, project_name=names[run.project_id],
            display_number=run.display_number, name=run.name,
            status=run.status, comment_count=run.comment_count, started_at=run.started_at,
            completed_at=run.ended_at,
        )

    return AnalysisActivityOut(running=[out(r) for r in running], recent=[out(r) for r in recent])
