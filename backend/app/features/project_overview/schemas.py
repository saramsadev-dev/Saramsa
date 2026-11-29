from __future__ import annotations

import uuid
from datetime import datetime

from app.core.schemas import ApiModel


class SentimentCounts(ApiModel):
    """Classified comments of the run by overall sentiment (a comment about nothing is neutral)."""

    positive: int
    neutral: int
    negative: int
    mixed: int = 0
    none: int = 0


class ProjectSummaryOut(ApiModel):
    project_id: uuid.UUID
    #: When the newest completed/partial analysis run finished; null if there is none.
    last_analysed_at: datetime | None
    #: Of that run; null without one.
    sentiment: SentimentCounts | None
    #: Comments that run classified (the denominator of ``sentiment``); 0 without a run.
    comment_count: int
    #: Work items not dismissed or merged into another.
    work_item_count: int


class RunActivityOut(ApiModel):
    run_id: uuid.UUID
    project_id: uuid.UUID
    project_name: str
    #: 1, 2, 3... per project.
    display_number: int
    name: str
    #: queued / running, or completed / partial / failed / cancelled.
    status: str
    #: Comments in the run's dataset.
    comment_count: int
    started_at: datetime
    #: When it ended; null while queued or running.
    completed_at: datetime | None


class AnalysisActivityOut(ApiModel):
    #: Every queued or running run, oldest first.
    running: list[RunActivityOut]
    #: The last 3 runs that ended, newest first.
    recent: list[RunActivityOut]
