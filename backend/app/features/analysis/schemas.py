from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from app.core.schemas import ApiModel

Sentiment = Literal["positive", "negative", "neutral", "none"]
RunName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class RunIn(ApiModel):
    dataset_id: uuid.UUID
    name: RunName | None = None
    #: Discover the product features again (replacing the current ones, ignoring the cooldown)
    #: before classifying.
    rediscover_features: bool = False


class RunRename(ApiModel):
    name: RunName


class ProgressOut(ApiModel):
    items_total: int
    items_classified: int
    items_failed: int
    batches_total: int
    batches_done: int
    batches_failed: int


# --- Results (stored as JSON on the run) ---------------------------------------------------------


class SentimentCounts(ApiModel):
    positive: int = 0
    negative: int = 0
    neutral: int = 0


class SentimentShares(ApiModel):
    """Percentages, 0-100."""

    positive: float = 0.0
    negative: float = 0.0
    neutral: float = 0.0


class SampleComment(ApiModel):
    feedback_item_id: uuid.UUID
    text: str


class SampleComments(ApiModel):
    positive: list[SampleComment] = Field(default_factory=list)
    negative: list[SampleComment] = Field(default_factory=list)
    neutral: list[SampleComment] = Field(default_factory=list)


class FeatureResult(ApiModel):
    key: str
    name: str
    description: str
    comment_count: int
    sentiment_counts: SentimentCounts
    sentiment: SentimentShares
    keywords: list[str]
    sample_comments: SampleComments


class Totals(ApiModel):
    """``items`` in the dataset; ``classified`` + ``failed`` = ``items``. Sentiment counts are per
    classified comment (``none`` counts as neutral); ``mapped`` comments matched a feature.
    ``not_feedback`` comments (bot lines, auto-replies, bare thanks...) are counted in none of the
    others, ``items`` included; runs from before the flag existed report 0."""

    items: int
    classified: int
    failed: int
    mapped: int
    unmapped: int
    positive: int
    negative: int
    neutral: int
    not_feedback: int = 0


class RunResults(ApiModel):
    totals: Totals
    overall: SentimentShares
    features: list[FeatureResult]
    positive_keywords: list[str]
    negative_keywords: list[str]
    insights: list[str]
    #: Per context attribute (plan, platform...) of the classified items: ``{value: count}``.
    dimensions: dict[str, dict[str, int]]
    domain: str | None = None


class RunSummaryOut(ApiModel):
    id: uuid.UUID
    project_id: uuid.UUID
    dataset_id: uuid.UUID | None
    taxonomy_id: uuid.UUID | None
    display_number: int
    name: str
    status: str
    error: str | None
    rediscover_features: bool
    progress: ProgressOut
    requested_by_id: uuid.UUID | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class RunOut(RunSummaryOut):
    results: RunResults | None


class ExtractionFeature(ApiModel):
    key: str
    name: str
    sentiment: Sentiment
    confidence: str | None


class ExtractionOut(ApiModel):
    feedback_item_id: uuid.UUID
    text: str | None
    attributes: dict
    sentiment: Sentiment
    features: list[ExtractionFeature]
    rationale: str | None
    #: False when the classifier judged the text not customer feedback; such comments are left
    #: out of the run's results.
    is_feedback: bool
    batch_index: int
