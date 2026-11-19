"""Work-items tables: user stories (one generation from an analysis run), the work items each
holds, and a project's quality rules ("definition of ready") checked before a push."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin

#: queued → running → completed / failed.
STORY_STATUSES = ("queued", "running", "completed", "failed")
ACTIVE_STORY_STATUSES = ("queued", "running")

#: Tracker-neutral types, the vocabulary ``integrations.WorkItemPayload`` takes.
TYPES = ("bug", "story", "feature", "task")
PRIORITIES = ("critical", "high", "medium", "low")
SEVERITIES = ("critical", "major", "moderate", "minor")
CATEGORIES = (
    "data_integrity", "money_movement", "billing", "crash", "security", "performance",
    "reliability", "ux", "pricing", "support", "feature_gap", "other",
)
#: Stored review statuses. A ``snoozed`` item whose ``snoozed_until`` has passed reads as
#: ``pending``: expiry is derived when reading, nothing sweeps the table.
REVIEW_STATUSES = ("pending", "approved", "dismissed", "snoozed", "merged")
DISMISS_REASONS = ("not_relevant", "already_known", "will_not_fix", "duplicate")
PUSH_STATUSES = ("not_pushed", "pushed", "failed")


class UserStory(TimestampMixin, Base):
    """One generation of work items from a finished analysis run (``work_items.generate``)."""

    __tablename__ = "user_stories"
    __table_args__ = (Index("ix_user_stories_project_created", "project_id", "created_at"),)

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    #: Null once the run is deleted; the work items stay.
    analysis_run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("analysis_runs.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(16), default="queued")
    error: Mapped[str | None] = mapped_column(Text)
    requested_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: How the generation went: features considered, model calls, guardrail drops and merges.
    report: Mapped[dict] = mapped_column(JSONB, default=dict)


class WorkItem(TimestampMixin, Base):
    """An actionable item for a tracker, grounded in the feedback comments it cites."""

    __tablename__ = "work_items"
    __table_args__ = (
        Index("ix_work_items_project_status", "project_id", "status"),
        Index("ix_work_items_user_story", "user_story_id"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    user_story_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user_stories.id", ondelete="CASCADE"))

    title: Mapped[str] = mapped_column(String(500))
    description: Mapped[str] = mapped_column(Text, default="")
    acceptance_criteria: Mapped[str] = mapped_column(Text, default="")
    business_value: Mapped[str] = mapped_column(Text, default="")
    effort: Mapped[str] = mapped_column(String(64), default="")
    type: Mapped[str] = mapped_column(String(16), default="task")
    #: Set by code from severity, evidence volume and segments (``priority_breakdown``); users may edit it.
    priority: Mapped[str] = mapped_column(String(16), default="medium")
    severity: Mapped[str] = mapped_column(String(16), default="moderate")
    category: Mapped[str] = mapped_column(String(32), default="other")
    #: The product feature (taxonomy key of the run) it is about; null for comments about none.
    feature_key: Mapped[str | None] = mapped_column(String(100))
    tags: Mapped[list] = mapped_column(JSONB, default=list)
    #: ``[{feedback_item_id, quote, attributes}]``: rendered by code from the cited comments.
    evidence: Mapped[list] = mapped_column(JSONB, default=list)
    #: Counts of the cited comments by plan / persona / platform, and their average rating.
    affected_segments: Mapped[dict] = mapped_column(JSONB, default=dict)
    priority_breakdown: Mapped[dict] = mapped_column(JSONB, default=dict)

    status: Mapped[str] = mapped_column(String(16), default="pending")
    snoozed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dismiss_reason: Mapped[str | None] = mapped_column(String(32))
    merged_into_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("work_items.id", ondelete="SET NULL"))
    status_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status_changed_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    push_status: Mapped[str] = mapped_column(String(16), default="not_pushed")
    push_error: Mapped[str | None] = mapped_column(Text)
    pushed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: Where the last push went (also kept on a failed push) and what it created.
    external_provider: Mapped[str | None] = mapped_column(String(16))
    external_id: Mapped[str | None] = mapped_column(String(255))
    external_key: Mapped[str | None] = mapped_column(String(255))
    external_url: Mapped[str | None] = mapped_column(String(2048))


class WorkItemQualityRule(TimestampMixin, Base):
    """A project's definition of ready (at most one row; without one the defaults apply)."""

    __tablename__ = "work_item_quality_rules"

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), unique=True)
    require_acceptance_criteria: Mapped[bool] = mapped_column(Boolean, default=True)
    min_acceptance_criteria_length: Mapped[int] = mapped_column(Integer, default=20)
    require_priority: Mapped[bool] = mapped_column(Boolean, default=True)
    require_tags: Mapped[bool] = mapped_column(Boolean, default=False)
    min_description_length: Mapped[int] = mapped_column(Integer, default=30)
    #: Push items that fail a rule anyway (the problems are reported, not blocking).
    allow_push_with_warnings: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
