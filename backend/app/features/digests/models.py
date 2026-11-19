"""Digest subscriptions: who gets the weekly digest of which workspace."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin


class DigestSubscription(TimestampMixin, Base):
    """A user's weekly-digest setting for one workspace (no row: not subscribed). One digest per
    workspace keeps each email to the projects of one tenant."""

    __tablename__ = "digest_subscriptions"
    __table_args__ = (UniqueConstraint("user_id", "workspace_id"),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    weekly_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    #: When the weekly job last emailed this digest (send-now does not count).
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
