"""Product-feature tables: each project's versioned feature taxonomy, and discovery requests."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin

#: Where a version came from: the model (``discovered``), the upload's category column
#: (``seeded``), new features appended to the previous version (``extended``), or a person.
SOURCES = ("discovered", "seeded", "extended", "edited")
#: How the model found the features: one call over a sample, or the cluster pipeline
#: (``cluster``, or ``direct`` when the dataset was too small to cluster).
METHODS = ("sample", "cluster", "direct")
DISCOVERY_STATUSES = ("queued", "running", "succeeded", "failed")


class FeatureTaxonomy(TimestampMixin, Base):
    """One version of the product features a project's feedback is classified into.

    Versions are never changed after they are written (apart from the cooldown counter):
    every edit or (re)discovery adds a version and makes it the one active version.
    """

    __tablename__ = "feature_taxonomies"
    __table_args__ = (
        UniqueConstraint("project_id", "version"),
        Index(
            "uq_feature_taxonomies_active_project",
            "project_id",
            unique=True,
            postgresql_where=text("is_active"),
        ),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    version: Mapped[int] = mapped_column(Integer)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    source: Mapped[str] = mapped_column(String(16))
    method: Mapped[str | None] = mapped_column(String(16))
    #: The industry or service the model recognised ("food delivery"); free text.
    domain: Mapped[str | None] = mapped_column(String(255))
    #: ``[{"key", "name", "description", "keywords": [...]}, ...]`` in display order.
    features: Mapped[list] = mapped_column(JSONB, default=list)
    #: The dataset the features were discovered from; null for edits and once the dataset is gone.
    dataset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("feedback_datasets.id", ondelete="SET NULL"))
    #: When the model last replaced the taxonomy; null until the first replacement.
    last_regenerated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: Analyses that used this taxonomy since that replacement (the cooldown's second gate).
    analyses_since_regeneration: Mapped[int] = mapped_column(Integer, default=0)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class TaxonomyDiscovery(TimestampMixin, Base):
    """A user's request to (re)discover the features from a dataset, run as a job."""

    __tablename__ = "taxonomy_discoveries"

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    dataset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("feedback_datasets.id", ondelete="SET NULL"))
    force: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(16), default="queued")
    error: Mapped[str | None] = mapped_column(Text)
    #: The version this discovery produced.
    taxonomy_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("feature_taxonomies.id", ondelete="SET NULL"))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    requested_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
