"""Billing test fixtures.

``fake_stripe`` puts a scripted HTTP client under the real ``stripe`` SDK: our
code and the SDK run for real, only the HTTP exchange with api.stripe.com is
scripted. ``stripe_configured`` sets test Stripe keys. ``signed_webhook`` builds
a webhook body plus a ``Stripe-Signature`` header signed with the test secret.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl, urlparse

import pytest
import stripe

from app.core.config import get_settings
from app.features.billing import stripe_client

# Completions through a scripted Azure OpenAI exchange (fake_azure, chat_body).
from app.infrastructure.tests.conftest import _reset_llm_state, fake_azure  # noqa: F401

WEBHOOK_SECRET = "whsec_test_secret"
PRICE_ID = "price_test_default"


class FakeStripe(stripe.HTTPClient):
    """Scripted api.stripe.com: ``reply(method, path, body)`` answers that request (repeatable)."""

    name = "fake"

    def __init__(self) -> None:
        super().__init__()
        self.routes: dict = {}
        self.requests: list = []

    def reply(self, method: str, path: str, body: dict, status: int = 200) -> None:
        self.routes[(method.upper(), path)] = (status, body)

    def request(self, method, url, headers, post_data=None, *, _usage=None):
        path = urlparse(url).path
        params = dict(parse_qsl(post_data or urlparse(url).query))
        self.requests.append((method.upper(), path, params))
        if (method.upper(), path) not in self.routes:
            raise AssertionError(f"Unexpected Stripe request {method.upper()} {path}")
        status, body = self.routes[(method.upper(), path)]
        return json.dumps(body), status, {}

    def calls(self, method: str, path: str) -> list[dict]:
        return [params for m, p, params in self.requests if (m, p) == (method.upper(), path)]

    def close(self) -> None:
        pass


@pytest.fixture
def stripe_configured(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "stripe_secret_key", "sk_test_123")
    monkeypatch.setattr(settings, "stripe_webhook_secret", WEBHOOK_SECRET)
    monkeypatch.setattr(settings, "stripe_default_price_id", PRICE_ID)
    return settings


@pytest.fixture
def fake_stripe(monkeypatch, stripe_configured) -> FakeStripe:
    fake = FakeStripe()
    monkeypatch.setattr(stripe_client, "_http_client", fake)
    return fake


def sign(payload: bytes, secret: str = WEBHOOK_SECRET, timestamp: int | None = None) -> str:
    timestamp = int(time.time()) if timestamp is None else timestamp
    signature = hmac.new(secret.encode(), f"{timestamp}.".encode() + payload, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={signature}"


def webhook_event(event_id: str, event_type: str, obj: dict) -> bytes:
    return json.dumps(
        {"id": event_id, "object": "event", "type": event_type, "livemode": False, "data": {"object": obj}}
    ).encode()


def subscription_obj(workspace_id, *, sub_id="sub_123", customer="cus_123", status="active",
                     cancel_at_period_end=False, period_start=1_767_225_600, period_end=1_769_904_000) -> dict:
    return {
        "id": sub_id,
        "object": "subscription",
        "customer": customer,
        "status": status,
        "cancel_at_period_end": cancel_at_period_end,
        "canceled_at": None,
        "current_period_start": period_start,
        "current_period_end": period_end,
        "livemode": False,
        "metadata": {"workspace_id": str(workspace_id)} if workspace_id else {},
        "items": {"object": "list", "data": [{"id": "si_1", "price": {"id": PRICE_ID}}]},
    }
