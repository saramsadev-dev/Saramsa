from __future__ import annotations

import uuid
from datetime import datetime

from app.core.schemas import ApiModel


class SentimentCounts(ApiModel):
    """Classified comments of the run by overall sentiment (a comment about nothing is neutral)."""

    positive: int
    neutral: int
    negative: int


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
