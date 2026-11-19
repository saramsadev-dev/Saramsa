from __future__ import annotations

import uuid
from datetime import datetime

from app.core.schemas import ApiModel


class SubscriptionIn(ApiModel):
    weekly_enabled: bool


class SubscriptionOut(ApiModel):
    workspace_id: uuid.UUID
    weekly_enabled: bool
    last_sent_at: datetime | None


class SentimentShares(ApiModel):
    """Percentages, 0-100, one decimal."""

    positive: float
    negative: float
    neutral: float


class TopIssue(ApiModel):
    key: str
    name: str
    negative_count: int


class LatestRun(ApiModel):
    run_id: uuid.UUID
    name: str
    completed_at: datetime | None
    comments: int
    sentiment: SentimentShares
    insights: list[str]
    #: The features with the most negative comments (at most three).
    top_issues: list[TopIssue]
    #: The negative share minus the previous finished run's, in points; null without one.
    negative_change: float | None


class ProjectDigest(ApiModel):
    project_id: uuid.UUID
    project_name: str
    url: str
    runs_completed: int
    latest_run: LatestRun


class DigestTotals(ApiModel):
    projects: int
    runs_completed: int
    comments_analysed: int


class DigestOut(ApiModel):
    workspace_id: uuid.UUID
    workspace_name: str
    period_start: datetime
    period_end: datetime
    totals: DigestTotals
    projects: list[ProjectDigest]
    subject: str
    text: str
    html: str


class SendOut(ApiModel):
    sent: bool
    reason: str | None
