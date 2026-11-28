"""Workspace subscriptions through Stripe, and the usage summary.

Each workspace has at most one Stripe customer and subscription. Stripe is the
source of truth for subscription state; the ``customer.subscription.*``,
``checkout.session.completed`` and ``invoice.*`` webhooks copy it into
``subscriptions``. Owners and admins manage billing; any member may read it.
"""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any

import stripe
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import utcnow
from app.core.errors import AppError, Conflict
from app.features.billing import repository as repo
from app.features.billing.models import ACTIVE_STATUSES, ENDED_STATUSES, LlmUsage, Subscription
from app.features.billing.quota import QuotaKind, current_period, get_limits, get_usage
from app.features.billing.schemas import (
    CheckoutSessionOut,
    PortalSessionOut,
    QuotaUsage,
    SubscriptionOut,
    UsageSummary,
)
from app.features.billing.stripe_client import BillingNotConfigured, call_stripe, get_stripe
from app.features.workspaces import WorkspaceContext

logger = logging.getLogger(__name__)


class InvalidSignature(AppError):
    status_code, code, default_message = 400, "invalid_signature", "Invalid Stripe signature"


class WebhookFailed(AppError):
    status_code, code, default_message = 500, "webhook_failed", "The Stripe event could not be processed"


# --- Reading ----------------------------------------------------------------------


def usage_summary(session: Session, workspace_id: uuid.UUID) -> UsageSummary:
    used = get_usage(session, workspace_id)
    limits = get_limits(session, workspace_id)

    def quota(kind: QuotaKind) -> QuotaUsage:
        return QuotaUsage(used=used[kind], limit=limits[kind])

    return UsageSummary(
        period=current_period(),
        analysis=quota(QuotaKind.ANALYSIS),
        work_item_generation=quota(QuotaKind.WORK_ITEM_GENERATION),
        llm_tokens=quota(QuotaKind.LLM_TOKENS),
    )


def run_usage(session: Session, run_id: str) -> dict[str, Any]:
    """LLM calls, tokens and cost of one background run (``llm_usage.run_id``), in total and per
    task type."""
    rows = session.execute(
        select(
            LlmUsage.task_type,
            func.count(),
            func.sum(case((LlmUsage.success.is_(False), 1), else_=0)),
            func.sum(LlmUsage.input_tokens),
            func.sum(LlmUsage.output_tokens),
            func.sum(LlmUsage.reasoning_tokens),
            func.sum(LlmUsage.total_cost),
        )
        .where(LlmUsage.run_id == str(run_id))
        .group_by(LlmUsage.task_type)
    ).all()
    by_task = {
        task: {"calls": calls, "failed": int(failed or 0), "input_tokens": int(inp or 0),
               "output_tokens": int(out or 0), "reasoning_tokens": int(reason or 0), "cost_usd": float(cost or 0)}
        for task, calls, failed, inp, out, reason, cost in rows
    }
    total = {key: sum(t[key] for t in by_task.values())
             for key in ("calls", "failed", "input_tokens", "output_tokens", "reasoning_tokens", "cost_usd")}
    total["cost_usd"] = round(total["cost_usd"], 6)
    return {**total, "by_task": by_task}


def _subscription_out(row: Subscription | None) -> SubscriptionOut:
    status = row.status if row else "inactive"
    return SubscriptionOut(
        has_subscription=bool(row and row.stripe_subscription_id),
        status=status,
        is_active=status in ACTIVE_STATUSES,
        price_id=row.stripe_price_id if row else None,
        current_period_end=row.current_period_end if row else None,
        cancel_at_period_end=row.cancel_at_period_end if row else False,
    )


def get_subscription_status(session: Session, workspace_id: uuid.UUID) -> SubscriptionOut:
    return _subscription_out(repo.get_subscription(session, workspace_id))


# --- Checkout, portal, cancel, resume --------------------------------------------------


def _frontend_url(path: str) -> str:
    return get_settings().frontend_base_url.rstrip("/") + path


def _ensure_customer(session: Session, client: stripe.StripeClient, ctx: WorkspaceContext) -> str:
    row = repo.ensure_subscription(session, ctx.id)
    if not row.stripe_customer_id:
        customer = call_stripe(lambda: client.customers.create(params={
            "email": ctx.user.email,
            "name": ctx.name,
            "metadata": {"workspace_id": str(ctx.id)},
        }))
        row.stripe_customer_id = customer.id
        session.commit()
    return row.stripe_customer_id


def create_checkout_session(session: Session, ctx: WorkspaceContext) -> CheckoutSessionOut:
    client = get_stripe()
    price_id = get_settings().stripe_default_price_id
    if not price_id:
        raise BillingNotConfigured("Billing is not configured: STRIPE_DEFAULT_PRICE_ID is missing")
    customer_id = _ensure_customer(session, client, ctx)
    metadata = {"workspace_id": str(ctx.id), "user_id": str(ctx.user.id)}
    checkout = call_stripe(lambda: client.checkout.sessions.create(params={
        "mode": "subscription",
        "customer": customer_id,
        "line_items": [{"price": price_id, "quantity": 1}],
        "allow_promotion_codes": True,
        "billing_address_collection": "auto",
        "success_url": _frontend_url("/settings?tab=integrations&billing=success&session_id={CHECKOUT_SESSION_ID}"),
        "cancel_url": _frontend_url("/settings?tab=integrations&billing=cancel"),
        "client_reference_id": str(ctx.id),
        "metadata": metadata,
        "subscription_data": {"metadata": metadata},
    }))
    return CheckoutSessionOut(session_id=checkout.id, checkout_url=checkout.url)


def create_portal_session(session: Session, ctx: WorkspaceContext) -> PortalSessionOut:
    client = get_stripe()
    customer_id = _ensure_customer(session, client, ctx)
    portal = call_stripe(lambda: client.billing_portal.sessions.create(params={
        "customer": customer_id,
        "return_url": _frontend_url("/settings?tab=integrations"),
    }))
    return PortalSessionOut(portal_url=portal.url)


def _set_cancel_at_period_end(session: Session, ctx: WorkspaceContext, cancel: bool) -> SubscriptionOut:
    client = get_stripe()
    row = repo.get_subscription(session, ctx.id, for_update=True)
    if row is None or not row.stripe_subscription_id or row.status in ENDED_STATUSES:
        raise Conflict("This workspace has no active subscription")
    subscription_id = row.stripe_subscription_id
    updated = call_stripe(lambda: client.subscriptions.update(
        subscription_id, params={"cancel_at_period_end": cancel}
    ))
    _apply_subscription(row, updated)
    session.commit()
    return _subscription_out(row)


def cancel_subscription(session: Session, ctx: WorkspaceContext) -> SubscriptionOut:
    """Cancel at the end of the current billing period (Stripe keeps it active until then)."""
    return _set_cancel_at_period_end(session, ctx, True)


def resume_subscription(session: Session, ctx: WorkspaceContext) -> SubscriptionOut:
    return _set_cancel_at_period_end(session, ctx, False)


def cancel_for_deleted_workspace(session: Session, workspace_id: uuid.UUID) -> None:
    """Workspace-delete hook: end a live Stripe subscription immediately so a deleted
    workspace is never billed again. A Stripe failure aborts the delete."""
    row = repo.get_subscription(session, workspace_id)
    if row is None or not row.stripe_subscription_id or row.status in ENDED_STATUSES:
        return
    client = get_stripe()
    subscription_id = row.stripe_subscription_id

    def cancel() -> None:
        try:
            client.subscriptions.cancel(subscription_id)
        except stripe.InvalidRequestError as exc:
            if exc.code != "resource_missing":  # already gone at Stripe
                raise

    call_stripe(cancel)
    logger.info("Cancelled Stripe subscription of deleted workspace", extra={"workspace_id": str(workspace_id)})


# --- Webhook ----------------------------------------------------------------------


def _timestamp(value: Any) -> datetime | None:
    return datetime.fromtimestamp(int(value), tz=timezone.utc) if value else None


def _first_item(subscription: Mapping) -> Mapping:
    items = (subscription.get("items") or {}).get("data") or []
    return items[0] if items else {}


def _apply_subscription(row: Subscription, subscription: Mapping) -> None:
    item = _first_item(subscription)
    # Newer Stripe API versions moved the billing period from the subscription to its items.
    period_start = subscription.get("current_period_start") or item.get("current_period_start")
    period_end = subscription.get("current_period_end") or item.get("current_period_end")
    if subscription.get("customer"):
        row.stripe_customer_id = str(subscription["customer"])
    row.stripe_subscription_id = str(subscription["id"])
    row.stripe_price_id = str((item.get("price") or {}).get("id") or "") or row.stripe_price_id
    row.status = str(subscription.get("status") or "inactive").lower()
    row.current_period_start = _timestamp(period_start)
    row.current_period_end = _timestamp(period_end)
    row.cancel_at_period_end = bool(subscription.get("cancel_at_period_end"))
    row.canceled_at = _timestamp(subscription.get("canceled_at"))
    row.livemode = bool(subscription.get("livemode"))


def _uuid(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value)) if value else None
    except ValueError:
        return None


def _sync_subscription(session: Session, subscription: Mapping, workspace_hint: Any = None) -> None:
    """Copy a Stripe subscription onto its workspace's row (found by metadata, then by Stripe ids)."""
    workspace_id = _uuid((subscription.get("metadata") or {}).get("workspace_id")) or _uuid(workspace_hint)
    row = repo.ensure_subscription(session, workspace_id) if workspace_id else None
    if row is None:
        row = repo.find_subscription_by_stripe_ids(
            session, subscription_id=subscription.get("id"), customer_id=subscription.get("customer")
        )
    if row is None:
        logger.warning("Stripe subscription matches no workspace", extra={"stripe_subscription_id": subscription.get("id")})
        return
    _apply_subscription(row, subscription)


def _retrieve_and_sync(session: Session, subscription_id: str, workspace_hint: Any = None) -> None:
    client = get_stripe()
    subscription = call_stripe(lambda: client.subscriptions.retrieve(subscription_id))
    _sync_subscription(session, subscription, workspace_hint)


def _invoice_subscription_id(invoice: Mapping) -> str | None:
    if invoice.get("subscription"):
        return str(invoice["subscription"])
    details = ((invoice.get("parent") or {}).get("subscription_details") or {})
    return str(details["subscription"]) if details.get("subscription") else None


def _apply_event(session: Session, event: Mapping) -> None:
    event_type = event.get("type")
    obj = (event.get("data") or {}).get("object") or {}
    if event_type == "checkout.session.completed":
        if obj.get("mode") == "subscription" and obj.get("subscription"):
            hint = obj.get("client_reference_id") or (obj.get("metadata") or {}).get("workspace_id")
            _retrieve_and_sync(session, str(obj["subscription"]), hint)
    elif event_type in ("customer.subscription.created", "customer.subscription.updated", "customer.subscription.deleted"):
        _sync_subscription(session, obj)
    elif event_type in ("invoice.paid", "invoice.payment_failed"):
        subscription_id = _invoice_subscription_id(obj)
        if subscription_id:
            _retrieve_and_sync(session, subscription_id)


def handle_webhook(session: Session, payload: bytes, signature: str | None) -> None:
    """Verify a Stripe webhook and apply it once per event id.

    A replayed event that was already applied is acknowledged without effect. If
    applying fails the error is stored and ``WebhookFailed`` (500) makes Stripe retry.
    """
    secret = get_settings().stripe_webhook_secret
    if not secret:
        raise BillingNotConfigured("Billing is not configured: STRIPE_WEBHOOK_SECRET is missing")
    try:
        stripe.Webhook.construct_event(payload, signature or "", secret)
    except (stripe.SignatureVerificationError, ValueError) as exc:
        logger.warning("Rejected Stripe webhook: %s", exc)
        raise InvalidSignature() from exc

    event = json.loads(payload)
    event_id, event_type, livemode = str(event["id"]), str(event.get("type") or ""), bool(event.get("livemode"))
    row = repo.lock_webhook_event(session, event_id, event_type, livemode, event)
    if row.processed_at is not None:
        session.commit()
        return
    try:
        _apply_event(session, event)
        row.processed_at = utcnow()
        row.error_message = ""
        session.commit()
    except Exception as exc:
        session.rollback()
        logger.exception("Failed to process Stripe webhook", extra={"event_type": event_type})
        row = repo.lock_webhook_event(session, event_id, event_type, livemode, event)
        row.error_message = str(exc)[:2000]
        session.commit()
        raise WebhookFailed() from exc
