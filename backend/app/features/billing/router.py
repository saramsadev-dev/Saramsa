from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request, status
from sqlalchemy.orm import Session

from app.core.db import get_session
from app.features.billing import service
from app.features.billing.schemas import (
    CheckoutSessionOut,
    PortalSessionOut,
    SubscriptionOut,
    UsageSummary,
    WebhookReceived,
)
from app.features.workspaces import CurrentWorkspace, WorkspaceContext, require_workspace_role

router = APIRouter(prefix="/billing", tags=["billing"])
SessionDep = Annotated[Session, Depends(get_session)]
BillingAdmin = Annotated[WorkspaceContext, Depends(require_workspace_role("owner", "admin"))]


async def _raw_body(request: Request) -> bytes:
    return await request.body()


@router.get("/usage", response_model=UsageSummary)
def get_usage(ctx: CurrentWorkspace, session: SessionDep):
    return service.usage_summary(session, ctx.id)


@router.get("/subscription", response_model=SubscriptionOut)
def get_subscription(ctx: CurrentWorkspace, session: SessionDep):
    return service.get_subscription_status(session, ctx.id)


@router.post("/checkout-sessions", response_model=CheckoutSessionOut, status_code=status.HTTP_201_CREATED)
def create_checkout_session(ctx: BillingAdmin, session: SessionDep):
    return service.create_checkout_session(session, ctx)


@router.post("/portal-sessions", response_model=PortalSessionOut, status_code=status.HTTP_201_CREATED)
def create_portal_session(ctx: BillingAdmin, session: SessionDep):
    return service.create_portal_session(session, ctx)


@router.post("/subscription/cancel", response_model=SubscriptionOut)
def cancel_subscription(ctx: BillingAdmin, session: SessionDep):
    return service.cancel_subscription(session, ctx)


@router.post("/subscription/resume", response_model=SubscriptionOut)
def resume_subscription(ctx: BillingAdmin, session: SessionDep):
    return service.resume_subscription(session, ctx)


@router.post("/stripe-webhook", response_model=WebhookReceived)
def stripe_webhook(
    payload: Annotated[bytes, Depends(_raw_body)],
    session: SessionDep,
    stripe_signature: Annotated[str | None, Header()] = None,
):
    """Public; authenticated by the ``Stripe-Signature`` header (signed with ``STRIPE_WEBHOOK_SECRET``)."""
    service.handle_webhook(session, payload, stripe_signature)
    return WebhookReceived()
