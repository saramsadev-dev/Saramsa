from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.features.billing.models import MonthlyUsage, StripeWebhookEvent, Subscription


# --- Subscriptions -------------------------------------------------------------------


def get_subscription(session: Session, workspace_id: uuid.UUID, *, for_update: bool = False) -> Subscription | None:
    query = select(Subscription).where(Subscription.workspace_id == workspace_id)
    if for_update:
        query = query.with_for_update()
    return session.scalars(query).one_or_none()


def ensure_subscription(session: Session, workspace_id: uuid.UUID) -> Subscription | None:
    """The workspace's subscription row, created empty if missing and locked for update.
    None when the workspace does not exist."""
    try:
        with session.begin_nested():
            session.execute(
                pg_insert(Subscription)
                .values(id=uuid.uuid4(), workspace_id=workspace_id, created_at=utcnow(), updated_at=utcnow())
                .on_conflict_do_nothing(index_elements=["workspace_id"])
            )
    except IntegrityError:  # unknown workspace (foreign key)
        return None
    return get_subscription(session, workspace_id, for_update=True)


def find_subscription_by_stripe_ids(
    session: Session, *, subscription_id: str | None, customer_id: str | None
) -> Subscription | None:
    for column, value in ((Subscription.stripe_subscription_id, subscription_id),
                          (Subscription.stripe_customer_id, customer_id)):
        if value:
            row = session.scalars(select(Subscription).where(column == value).with_for_update()).first()
            if row is not None:
                return row
    return None


# --- Monthly usage -------------------------------------------------------------------


def get_usage(session: Session, workspace_id: uuid.UUID, period: str) -> MonthlyUsage | None:
    return session.scalars(
        select(MonthlyUsage).where(MonthlyUsage.workspace_id == workspace_id, MonthlyUsage.period == period)
    ).one_or_none()


def increment_usage(
    session: Session, workspace_id: uuid.UUID, period: str, column: str, amount: int, *, limit: int | None = None
) -> int | None:
    """Add ``amount`` to one counter in one statement (creating the month's row if needed).

    With ``limit``, the increment only happens if the new value stays within it.
    Returns the new value, or None when the limit refused it.
    """
    now = utcnow()
    counter = MonthlyUsage.__table__.c[column]
    stmt = (
        pg_insert(MonthlyUsage)
        .values(id=uuid.uuid4(), workspace_id=workspace_id, period=period, created_at=now, updated_at=now,
                **{column: amount})
        .on_conflict_do_update(
            index_elements=["workspace_id", "period"],
            set_={column: counter + amount, "updated_at": now},
            where=(counter + amount <= limit) if limit is not None else None,
        )
        .returning(counter)
    )
    return session.execute(stmt).scalar_one_or_none()


def try_increment_usage(session: Session, workspace_id: uuid.UUID, period: str, column: str, amount: int) -> bool:
    """``increment_usage`` without a limit; False (and nothing written) if the workspace does not exist."""
    try:
        with session.begin_nested():
            increment_usage(session, workspace_id, period, column, amount)
    except IntegrityError:
        return False
    return True


# --- Webhook events ------------------------------------------------------------------


def lock_webhook_event(session: Session, event_id: str, event_type: str, livemode: bool, payload: dict) -> StripeWebhookEvent:
    """Insert the event if it is new, then return its row locked, so duplicate deliveries queue behind each other."""
    now = utcnow()
    session.execute(
        pg_insert(StripeWebhookEvent)
        .values(id=uuid.uuid4(), stripe_event_id=event_id, event_type=event_type, livemode=livemode,
                payload=payload, error_message="", created_at=now, updated_at=now)
        .on_conflict_do_nothing(index_elements=["stripe_event_id"])
    )
    return session.scalars(
        select(StripeWebhookEvent).where(StripeWebhookEvent.stripe_event_id == event_id).with_for_update()
    ).one()
