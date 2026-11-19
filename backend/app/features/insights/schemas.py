from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import Field

from app.core.schemas import ApiModel

ReviewStatus = Literal["pending", "approved", "ignored"]
Confidence = Literal["low", "medium", "high"]


# --- Insights -----------------------------------------------------------------------------------


class FeatureRef(ApiModel):
    key: str
    name: str


class InsightOut(ApiModel):
    """One finding narrated by an analysis run, with its review state."""

    key: str
    text: str
    run_id: uuid.UUID
    status: ReviewStatus
    review_source: Literal["manual", "rule"] | None
    reviewed_by_id: uuid.UUID | None
    reviewed_at: datetime | None
    #: The run's features named in the text.
    features: list[FeatureRef]


class ReviewIn(ApiModel):
    status: ReviewStatus
    #: The run the insight comes from; the latest finished run when omitted.
    run_id: uuid.UUID | None = None


# --- Rules --------------------------------------------------------------------------------------


class AutoApprove(ApiModel):
    min_confidence: Confidence = "medium"
    min_evidence_count: int = Field(20, ge=0)
    require_feature_match: bool = False


class AutoIgnore(ApiModel):
    max_confidence: Confidence = "low"


class RulesIn(ApiModel):
    auto_approve: AutoApprove
    auto_ignore: AutoIgnore


class RulesOut(RulesIn):
    updated_at: datetime | None
    updated_by_id: uuid.UUID | None


class ApplyIn(ApiModel):
    run_id: uuid.UUID | None = None


class ApplyOut(ApiModel):
    run_id: uuid.UUID
    approved: int
    ignored: int
    skipped: int


# --- Breakdown ----------------------------------------------------------------------------------


class SentimentCounts(ApiModel):
    positive: int = 0
    negative: int = 0
    neutral: int = 0


class SegmentFeature(ApiModel):
    key: str
    name: str
    comment_count: int
    sentiment_counts: SentimentCounts


class Segment(ApiModel):
    value: str
    comment_count: int
    sentiment_counts: SentimentCounts
    features: list[SegmentFeature]


class BreakdownOut(ApiModel):
    run_id: uuid.UUID
    group_by: str
    segments: list[Segment]
    #: Classified comments without a value for ``group_by``.
    without_value: int


# --- Trends -------------------------------------------------------------------------------------


class SentimentShares(ApiModel):
    """Percentages, 0-100, one decimal."""

    positive: float
    negative: float
    neutral: float


class RunPoint(ApiModel):
    run_id: uuid.UUID
    display_number: int
    name: str
    completed_at: datetime | None
    taxonomy_id: uuid.UUID | None
    items: int
    classified: int
    mapped: int
    #: Share of classified comments about none of the features (0-100).
    unmapped_share: float
    sentiment: SentimentShares


class FeaturePoint(ApiModel):
    run_id: uuid.UUID
    completed_at: datetime | None
    comment_count: int
    sentiment_counts: SentimentCounts
    sentiment: SentimentShares


class Coverage(ApiModel):
    present: int
    total: int


class FeatureChange(ApiModel):
    """Newer minus older: comment count, and sentiment shares in percentage points."""

    comment_count: int
    positive: float
    negative: float
    neutral: float


class FeatureTrend(ApiModel):
    key: str
    name: str
    coverage: Coverage
    #: ``stable``: in every run of the window; ``partial``: missing from some.
    status: Literal["stable", "partial"]
    series: list[FeaturePoint]


class FeatureTrendSummary(FeatureTrend):
    #: Between the two newest runs; null unless the feature is in both.
    change: FeatureChange | None


class TrendAlert(ApiModel):
    #: ``unmapped_surge``: the unmapped share rose 10+ points; ``negative_spike``: a feature's
    #: negative share rose 10+ points; ``emerging``: a feature only the newest run has.
    type: Literal["unmapped_surge", "negative_spike", "emerging"]
    feature_key: str | None
    run_id: uuid.UUID
    delta: float | None


class TrendsOut(ApiModel):
    runs: list[RunPoint]
    features: list[FeatureTrendSummary]
    alerts: list[TrendAlert]


class FeatureSnapshot(ApiModel):
    comment_count: int
    sentiment: SentimentShares


class FeatureComparison(ApiModel):
    key: str
    name: str
    #: ``present`` in both runs, ``new`` in the compared run only, ``gone`` from it.
    status: Literal["present", "new", "gone"]
    base: FeatureSnapshot | None
    current: FeatureSnapshot | None
    change: FeatureChange | None


class RunChange(ApiModel):
    items: int
    positive: float
    negative: float
    neutral: float


class ComparisonOut(ApiModel):
    base: RunPoint
    current: RunPoint
    change: RunChange
    features: list[FeatureComparison]
