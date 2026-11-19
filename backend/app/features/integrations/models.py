"""Integration tables: connected accounts (encrypted credentials) and pending OAuth installs."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin

#: Work trackers (token based) and Slack (OAuth). The tracker names match projects' external links.
TRACKERS = ("azure", "jira", "asana", "linear")
PROVIDERS = (*TRACKERS, "slack")


class IntegrationAccount(TimestampMixin, Base):
    """A workspace's connection to one provider; at most one per provider per workspace."""

    __tablename__ = "integration_accounts"
    __table_args__ = (UniqueConstraint("workspace_id", "provider"),)

    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    provider: Mapped[str] = mapped_column(String(16))
    display_name: Mapped[str] = mapped_column(String(255))
    #: Non-secret settings shown to users (organization, domain, email, workspace, team...).
    config: Mapped[dict] = mapped_column(JSONB, default=dict)
    #: Fernet ciphertext of the JSON credentials (``{"token": ...}``); see ``crypto.py``.
    credentials: Mapped[str] = mapped_column(Text)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class OAuthState(TimestampMixin, Base):
    """An OAuth install in progress: the ``state`` sent to the provider, single use, short lived."""

    __tablename__ = "oauth_states"

    state: Mapped[str] = mapped_column(String(64), unique=True)
    provider: Mapped[str] = mapped_column(String(16))
    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
