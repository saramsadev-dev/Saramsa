"""The audit trail: one row per API request that changes something."""

from __future__ import annotations

import uuid

from sqlalchemy import Index, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin


class AuditEvent(TimestampMixin, Base):
    """Who did what, where, and how it ended. Append-only; the ids are plain columns, not foreign
    keys, so events outlive deleted users, workspaces and projects. Request bodies are never
    stored: ``target_ids`` holds only the ids in the URL."""

    __tablename__ = "audit_events"
    __table_args__ = (
        Index("ix_audit_events_workspace_created", "workspace_id", "created_at"),
        Index("ix_audit_events_actor_created", "actor_user_id", "created_at"),
    )

    actor_user_id: Mapped[uuid.UUID | None] = mapped_column()
    workspace_id: Mapped[uuid.UUID | None] = mapped_column()
    project_id: Mapped[uuid.UUID | None] = mapped_column()
    #: ``"POST /api/v1/projects/{project_id}/analysis-runs"``: the method and the route pattern.
    action: Mapped[str] = mapped_column(String(300))
    target_ids: Mapped[dict] = mapped_column(JSONB, default=dict)
    status_code: Mapped[int] = mapped_column(Integer)
    #: ``success`` (2xx/3xx), ``denied`` (401/403), ``rejected`` (other 4xx) or ``failed`` (5xx).
    outcome: Mapped[str] = mapped_column(String(16))
    request_id: Mapped[str | None] = mapped_column(String(64))
    duration_ms: Mapped[int] = mapped_column(Integer)
