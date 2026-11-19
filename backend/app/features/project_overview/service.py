"""Summaries of many projects at once (no query per project).

Only projects the user may view are summarised; other ids (another workspace's, unknown ones) are
silently left out, so a stale list on the client never errors.
"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.features.analysis import latest_run_summaries
from app.features.identity import User
from app.features.project_overview.schemas import ProjectSummaryOut, SentimentCounts
from app.features.projects import viewable_project_ids
from app.features.work_items import count_open_work_items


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
                sentiment=SentimentCounts(positive=run.positive, neutral=run.neutral, negative=run.negative)
                if run
                else None,
                comment_count=run.comment_count if run else 0,
                work_item_count=work_items.get(pid, 0),
            )
        )
    return out
