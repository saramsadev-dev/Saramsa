"""Feedback tables: datasets of feedback items, the uploads and Slack channels they come from,
and each project's import schedule."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin

#: How a dataset's items arrived: a file upload, pasted in the API, or synced from a source.
DATASET_KINDS = ("upload", "manual", "source")
UPLOAD_FORMATS = ("csv", "xlsx", "json", "txt", "pdf", "docx")
SOURCE_PROVIDERS = ("slack",)
CADENCES = ("hourly", "daily", "weekly")


class FeedbackDataset(TimestampMixin, Base):
    """A named set of feedback for a project: one upload, one paste, or everything a source synced."""

    __tablename__ = "feedback_datasets"
    __table_args__ = (Index("ix_feedback_datasets_project_created", "project_id", "created_at"),)

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(16))
    #: The source this dataset collects; null for uploads and pastes, and once the source is removed.
    source_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("feedback_sources.id", ondelete="SET NULL"), unique=True
    )
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class FeedbackUpload(TimestampMixin, Base):
    """The file a dataset was parsed from, and what parsing found."""

    __tablename__ = "feedback_uploads"

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    dataset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("feedback_datasets.id", ondelete="CASCADE"), unique=True)
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(255))
    format: Mapped[str] = mapped_column(String(8))
    size_bytes: Mapped[int] = mapped_column(Integer)
    #: Columns joined into each item's text (tables only).
    text_columns: Mapped[list] = mapped_column(JSONB, default=list)
    #: Columns kept as item attributes (tables only).
    context_columns: Mapped[list] = mapped_column(JSONB, default=list)
    #: The column that labels each row's feature/category, if the classifier found one.
    category_column: Mapped[str | None] = mapped_column(String(255))
    #: Non-fatal parsing notes shown to the user (e.g. rows skipped for having no text).
    warnings: Mapped[list] = mapped_column(JSONB, default=list)
    uploaded_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class FeedbackItem(TimestampMixin, Base):
    """One piece of feedback: a comment, review, row or message."""

    __tablename__ = "feedback_items"
    __table_args__ = (
        # Re-syncing a source never stores the same message twice.
        UniqueConstraint("dataset_id", "external_id"),
        Index("ix_feedback_items_dataset_position", "dataset_id", "position"),
        Index("ix_feedback_items_project", "project_id"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    dataset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("feedback_datasets.id", ondelete="CASCADE"))
    #: Order within the dataset (file order for uploads, arrival order for sources).
    position: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    author: Mapped[str | None] = mapped_column(String(255))
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: Context about the feedback (plan, rating, platform, channel...): JSON scalars by key.
    attributes: Mapped[dict] = mapped_column(JSONB, default=dict)
    #: The source system's id for the item (Slack message ts); null for uploads and pastes.
    external_id: Mapped[str | None] = mapped_column(String(64))
    #: True when the PII service redacted this text before it was stored.
    pii_masked: Mapped[bool] = mapped_column(Boolean, default=False)


class FeedbackSource(TimestampMixin, Base):
    """A channel feedback is imported from, linked to a project through a workspace integration."""

    __tablename__ = "feedback_sources"
    __table_args__ = (UniqueConstraint("project_id", "provider", "channel_id"),)

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(16))
    integration_account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("integration_accounts.id", ondelete="CASCADE"), index=True
    )
    channel_id: Mapped[str] = mapped_column(String(64))
    channel_name: Mapped[str] = mapped_column(String(255))
    #: Posting time of the newest message synced; the next sync asks for messages after it.
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_sync_error: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class ImportSchedule(TimestampMixin, Base):
    """When a project's sources are synced automatically (UTC)."""

    __tablename__ = "import_schedules"
    __table_args__ = (Index("ix_import_schedules_due", "enabled", "next_run_at"),)

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), unique=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    cadence: Mapped[str] = mapped_column(String(8))
    #: Hour of day (UTC) for daily and weekly runs.
    hour_utc: Mapped[int] = mapped_column(Integer)
    #: Monday = 0 ... Sunday = 6; weekly runs only.
    day_of_week: Mapped[int | None] = mapped_column(Integer)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
