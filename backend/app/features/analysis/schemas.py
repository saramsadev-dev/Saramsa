from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from app.core.schemas import ApiModel

Sentiment = Literal["positive", "negative", "neutral", "mixed", "none"]
RunName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


#: Most datasets one combined run may analyse.
MAX_RUN_DATASETS = 50


class RunIn(ApiModel):
    """Exactly one of ``dataset_id`` (one dataset) or ``dataset_ids`` (1..50 datasets of the
    project analysed together as one run, e.g. several Slack channels)."""

    dataset_id: uuid.UUID | None = None
    dataset_ids: list[uuid.UUID] | None = Field(None, min_length=1, max_length=MAX_RUN_DATASETS)
    name: RunName | None = None
    #: Discover the product features again (replacing the current ones, ignoring the cooldown)
    #: before classifying.
    rediscover_features: bool = False
    #: Queue a user-story generation when the run completes or partially completes (also after a
    #: retry). Charged like ``POST /user-stories``; a refusal is recorded in
    #: ``userStoryGeneration`` and never fails the run.
    generate_user_stories: bool = True

    @model_validator(mode="after")
    def _one_dataset_field(self) -> "RunIn":
        if (self.dataset_id is None) == (self.dataset_ids is None):
            raise ValueError("Give exactly one of datasetId or datasetIds")
        return self

    def all_dataset_ids(self) -> list[uuid.UUID]:
        """The datasets to analyse, duplicates dropped, in the order given."""
        ids = [self.dataset_id] if self.dataset_id is not None else list(self.dataset_ids or [])
        return list(dict.fromkeys(ids))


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
    mixed: int = 0
    none: int = 0


class SentimentShares(ApiModel):
    """Percentages, 0-100."""

    positive: float = 0.0
    negative: float = 0.0
    neutral: float = 0.0
    mixed: float = 0.0
    none: float = 0.0


class SampleComment(ApiModel):
    feedback_item_id: uuid.UUID
    text: str


class SampleComments(ApiModel):
    positive: list[SampleComment] = Field(default_factory=list)
    negative: list[SampleComment] = Field(default_factory=list)
    neutral: list[SampleComment] = Field(default_factory=list)
    mixed: list[SampleComment] = Field(default_factory=list)
    none: list[SampleComment] = Field(default_factory=list)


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
    classified comment, with ``mixed`` and ``none`` counted separately; ``mapped`` comments matched a feature.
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
    mixed: int = 0
    none: int = 0
    not_feedback: int = 0


class WordCount(ApiModel):
    text: str
    count: int


class KeywordCounts(ApiModel):
    positive: list[WordCount] = Field(default_factory=list)
    negative: list[WordCount] = Field(default_factory=list)


class GapTopic(ApiModel):
    name: str
    evidence: dict[str, str]


class GapReview(ApiModel):
    tentative_total: int = 0
    tentative_reviewed: int = 0
    tentative_corrected: int = 0
    corrections: list[GapTopic] = Field(default_factory=list)
    mapped: int | None = None
    reviewed: int
    total: int
    topics: list[GapTopic]


class RecurringPattern(ApiModel):
    label: str
    feature_key: str
    sentiment: Literal["positive", "negative"]
    evidence: dict[str, str]


class RunResults(ApiModel):
    recurring_patterns: list[RecurringPattern] | None = None
    gap_review: GapReview | None = None
    totals: Totals
    overall: SentimentShares
    features: list[FeatureResult]
    positive_keywords: list[str]
    negative_keywords: list[str]
    keyword_counts: KeywordCounts | None = None
    insights: list[str]
    #: Per context attribute (plan, platform...) of the classified items: ``{value: count}``.
    dimensions: dict[str, dict[str, int]]
    domain: str | None = None


class UserStoryGenerationOut(ApiModel):
    """The user-story generation a finished run asked for. ``queued``: ``user_story_id`` was
    created (poll ``GET /user-stories/{id}`` for its progress); ``refused``: a quota was used up
    (``code`` ``quota_exceeded``, ``quota_kind`` which one); ``failed``: it could not be queued."""

    status: Literal["queued", "refused", "failed"]
    user_story_id: uuid.UUID | None = None
    code: str | None = None
    message: str | None = None
    quota_kind: str | None = None


class RunSummaryOut(ApiModel):
    id: uuid.UUID
    project_id: uuid.UUID
    #: The first dataset (null once deleted); ``dataset_ids`` lists all of a combined run.
    dataset_id: uuid.UUID | None
    dataset_ids: list[uuid.UUID]
    taxonomy_id: uuid.UUID | None
    display_number: int
    name: str
    status: str
    error: str | None
    rediscover_features: bool
    generate_user_stories: bool
    user_story_generation: UserStoryGenerationOut | None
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
