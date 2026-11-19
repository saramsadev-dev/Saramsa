"""The Stripe SDK client billing uses, and translation of Stripe failures into ``AppError``s."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TypeVar

import stripe

from app.core.config import get_settings
from app.core.errors import AppError, UpstreamError

logger = logging.getLogger(__name__)

T = TypeVar("T")

#: HTTP transport for the SDK; None uses Stripe's default. Tests put a scripted one here.
_http_client: stripe.HTTPClient | None = None


class BillingNotConfigured(AppError):
    status_code, code, default_message = 503, "billing_not_configured", "Billing is not configured"


def get_stripe() -> stripe.StripeClient:
    settings = get_settings()
    if not settings.stripe_secret_key:
        raise BillingNotConfigured("Billing is not configured: STRIPE_SECRET_KEY is missing")
    return stripe.StripeClient(settings.stripe_secret_key, http_client=_http_client)


def call_stripe(fn: Callable[[], T]) -> T:
    """Run one Stripe API call; a Stripe failure becomes ``UpstreamError`` (502)."""
    try:
        return fn()
    except stripe.StripeError as exc:
        message = exc.user_message or str(exc)
        logger.warning("Stripe request failed: %s", message, extra={"stripe_code": exc.code})
        raise UpstreamError(f"Stripe request failed: {message}") from exc
