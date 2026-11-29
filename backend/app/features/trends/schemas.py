from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from app.core.schemas import ApiModel

# --- Trends -------------------------------------------------------------------------------------


class SentimentCounts(ApiModel):
    positive: int = 0
    negative: int = 0
    neutral: int = 0
    mixed: int = 0
    none: int = 0


class SentimentShares(ApiModel):
    """Percentages, 0-100, one decimal."""

    positive: float
    negative: float
    neutral: float
    mixed: float = 0
    none: float = 0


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
    mixed: float = 0
    none: float = 0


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
    mixed: float = 0
    none: float = 0


class ComparisonOut(ApiModel):
    base: RunPoint
    current: RunPoint
    change: RunChange
    features: list[FeatureComparison]


# --- Breakdown ----------------------------------------------------------------------------------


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
