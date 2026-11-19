from __future__ import annotations

from datetime import datetime

from app.core.schemas import ApiModel


class QuotaUsage(ApiModel):
    used: int
    limit: int


class UsageSummary(ApiModel):
    period: str
    analysis: QuotaUsage
    work_item_generation: QuotaUsage
    llm_tokens: QuotaUsage


class SubscriptionOut(ApiModel):
    has_subscription: bool
    status: str
    is_active: bool
    price_id: str | None
    current_period_end: datetime | None
    cancel_at_period_end: bool


class CheckoutSessionOut(ApiModel):
    session_id: str
    checkout_url: str


class PortalSessionOut(ApiModel):
    portal_url: str


class WebhookReceived(ApiModel):
    received: bool = True
