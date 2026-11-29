"""Analysis tables: one row per analysis run, and one per feedback item a run classified."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, false, true
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin

#: queued → running → completed / partial / failed; queued or running → cancelled.
#: ``partial``: some comments could not be classified; the rest are in the results.
STATUSES = ("queued", "running", "completed", "partial", "failed", "cancelled")
ACTIVE_STATUSES = ("queued", "running")
FINISHED_STATUSES = ("completed", "partial")
RETRYABLE_STATUSES = ("partial", "failed", "cancelled")
#: Sentiment of a comment, or of a comment about one feature. ``none``: no opinion expressed.
SENTIMENTS = ("positive", "negative", "neutral", "mixed", "none")


class AnalysisRun(TimestampMixin, Base):
    """One analysis of a feedback dataset against the project's product features.

    Progress lives here (the job's state is never read back from the job engine). Batch
    counters describe the latest pass over the dataset: a retry or a resumed job only works
    through the items that have no ``comment_extractions`` row yet.
    """

    __tablename__ = "analysis_runs"
    __table_args__ = (
        UniqueConstraint("project_id", "display_number"),
        Index("ix_analysis_runs_project_created", "project_id", "created_at"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    #: Null once the dataset is deleted (its extractions go with it; the results stay).
    dataset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("feedback_datasets.id", ondelete="SET NULL"))
    #: Every dataset of a combined run (e.g. several Slack channels analysed as one), as id strings
    #: in the order given; ``dataset_id`` is the first. Null for a single-dataset run. Datasets
    #: deleted since are skipped.
    dataset_ids: Mapped[list | None] = mapped_column(JSONB)
    #: The feature-taxonomy version the comments were classified against; set when the run starts.
    taxonomy_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("feature_taxonomies.id", ondelete="SET NULL"))
    #: 1, 2, 3... per project ("Analysis #3").
    display_number: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    error: Mapped[str | None] = mapped_column(Text)
    #: Discover the features again (replacing them) before classifying: the legacy force_regenerate.
    rediscover_features: Mapped[bool] = mapped_column(Boolean, default=False)
    #: The run already changed the taxonomy once (discovered it, or replaced it after a poor
    #: mapping rate); it never does so twice.
    taxonomy_refreshed: Mapped[bool] = mapped_column(Boolean, default=False)

    items_total: Mapped[int] = mapped_column(Integer, default=0)
    items_classified: Mapped[int] = mapped_column(Integer, default=0)
    items_failed: Mapped[int] = mapped_column(Integer, default=0)
    batches_total: Mapped[int] = mapped_column(Integer, default=0)
    batches_done: Mapped[int] = mapped_column(Integer, default=0)
    batches_failed: Mapped[int] = mapped_column(Integer, default=0)

    #: Queue a user-story generation (``work_items``) each time the run completes or partially
    #: completes. Off for runs from before the flag existed.
    generate_user_stories: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    #: What became of that generation request (``schemas.UserStoryGenerationOut``, snake_case):
    #: ``queued`` with the user story id, or ``refused`` (quota) / ``failed`` with a message.
    #: Reset when the run is retried; null until requested.
    user_story_generation: Mapped[dict | None] = mapped_column(JSONB)

    #: Aggregates, narration and dimensions (see ``schemas.RunResults``); null until finished.
    results: Mapped[dict | None] = mapped_column(JSONB)
    requested_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CommentExtraction(TimestampMixin, Base):
    """What a run found in one feedback item: its features and the sentiment about each.

    This table is the run's checkpoint: a resumed or retried run skips items that have a row.
    ``feature_keys`` empty means classified but about none of the features (unmapped).
    """

    __tablename__ = "comment_extractions"
    __table_args__ = (UniqueConstraint("run_id", "feedback_item_id"),)

    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("analysis_runs.id", ondelete="CASCADE"))
    feedback_item_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("feedback_items.id", ondelete="CASCADE"))
    #: Overall sentiment of the comment (``SENTIMENTS``).
    sentiment: Mapped[str] = mapped_column(String(16))
    #: Feature keys of the taxonomy version, most relevant first.
    feature_keys: Mapped[list] = mapped_column(JSONB, default=list)
    #: ``{feature_key: sentiment}``: what the comment says about each feature.
    feature_sentiments: Mapped[dict] = mapped_column(JSONB, default=dict)
    #: ``{feature_key: "high" | "medium" | "low"}``: the model's confidence in each match.
    feature_confidences: Mapped[dict] = mapped_column(JSONB, default=dict)
    #: The model's short reason for its choice, when it gave one.
    rationale: Mapped[str | None] = mapped_column(Text)
    #: False when the model judged the text not customer feedback (bot/system lines, auto-replies,
    #: agent text, a bare "thanks" or "+1"). Such rows stay as the run's checkpoint but are left out
    #: of the results and of work-item evidence. Not the same as ``sentiment == "none"``, which
    #: also covers real, opinion-free feedback such as questions and feature requests.
    #: The server default lets code that predates the column (old workers mid-deploy) still insert.
    is_feedback: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    #: The item's place in its dataset (0-based), for listing in dataset order.
    item_index: Mapped[int] = mapped_column(Integer)
    #: Batch of the pass that classified the item (diagnostics).
    batch_index: Mapped[int] = mapped_column(Integer)
