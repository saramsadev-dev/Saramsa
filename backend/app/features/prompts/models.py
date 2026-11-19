"""Prompt overrides: an admin-saved replacement for a default prompt template."""

from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin


class PromptOverride(TimestampMixin, Base):
    """Platform-wide when ``workspace_id`` is null, else for that workspace only."""

    __tablename__ = "prompt_overrides"
    __table_args__ = (
        # One override per key per scope.
        Index("uq_prompt_overrides_platform", "key", unique=True, postgresql_where=text("workspace_id IS NULL")),
        Index(
            "uq_prompt_overrides_workspace",
            "key",
            "workspace_id",
            unique=True,
            postgresql_where=text("workspace_id IS NOT NULL"),
        ),
    )

    key: Mapped[str] = mapped_column(String(64))
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    content: Mapped[str] = mapped_column(Text)
    updated_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
