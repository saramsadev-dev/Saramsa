"""Insights tables: only what users own. The insights themselves are the findings each analysis
run narrates (``results.insights``) and are read from the run; a review records what a user (or
a rule) decided about one, and a project's rules decide reviews automatically."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin

CONFIDENCE_LEVELS = ("low", "medium", "high")


class InsightReview(TimestampMixin, Base):
    """The review of one insight of a project. Insights are identified by their text
    (``insight_key``, a hash of it), so a review carries over to later runs that narrate the same
    finding."""

    __tablename__ = "insight_reviews"
    __table_args__ = (UniqueConstraint("project_id", "insight_key"),)

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    insight_key: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(Text)
    #: ``approved`` / ``ignored`` ("pending" is the absence of a row).
    status: Mapped[str] = mapped_column(String(16))
    #: ``manual`` (a person) or ``rule`` (``POST .../insight-rules/apply``).
    source: Mapped[str] = mapped_column(String(16))
    reviewed_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class InsightRule(TimestampMixin, Base):
    """A project's auto-review rules (at most one row; a project without one uses the defaults)."""

    __tablename__ = "insight_rules"

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), unique=True)
    #: Approve when the run's confidence is at least this, it classified at least
    #: ``approve_min_evidence`` comments and (optionally) the insight names a feature.
    approve_min_confidence: Mapped[str] = mapped_column(String(8), default="medium")
    approve_min_evidence: Mapped[int] = mapped_column(Integer, default=20)
    approve_require_feature_match: Mapped[bool] = mapped_column(Boolean, default=False)
    #: Otherwise ignore when the run's confidence is at most this.
    ignore_max_confidence: Mapped[str] = mapped_column(String(8), default="low")
    updated_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
