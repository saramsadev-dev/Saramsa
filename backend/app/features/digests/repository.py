from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.features.digests.models import DigestSubscription


def add(session: Session, obj) -> None:
    session.add(obj)
    session.flush()


def get_subscription(session: Session, user_id: uuid.UUID, workspace_id: uuid.UUID) -> DigestSubscription | None:
    return session.scalars(
        select(DigestSubscription).where(
            DigestSubscription.user_id == user_id, DigestSubscription.workspace_id == workspace_id
        )
    ).first()


def lock_subscription(session: Session, subscription_id: uuid.UUID) -> DigestSubscription | None:
    return session.scalars(
        select(DigestSubscription).where(DigestSubscription.id == subscription_id).with_for_update()
    ).first()


def due_subscription_ids(session: Session, sent_before: datetime) -> list[uuid.UUID]:
    """Enabled subscriptions never sent, or last sent before ``sent_before``."""
    return list(session.scalars(
        select(DigestSubscription.id).where(
            DigestSubscription.weekly_enabled.is_(True),
            or_(DigestSubscription.last_sent_at.is_(None), DigestSubscription.last_sent_at <= sent_before),
        )
    ))
