"""Stripe webhook: signature check, idempotency on the event id, subscription sync."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select

from app.core.db import session_scope
from app.features.billing.models import StripeWebhookEvent, Subscription

from .conftest import sign, subscription_obj, webhook_event

URL = "/api/v1/billing/stripe-webhook"


def _post(client, payload: bytes, signature: str | None = None):
    return client.post(
        URL, content=payload,
        headers={"Stripe-Signature": sign(payload) if signature is None else signature, "Content-Type": "application/json"},
    )


def _subscription(workspace_id) -> Subscription | None:
    with session_scope() as s:
        return s.scalars(select(Subscription).where(Subscription.workspace_id == workspace_id)).one_or_none()


def _events() -> list[StripeWebhookEvent]:
    with session_scope() as s:
        return list(s.scalars(select(StripeWebhookEvent)))


def test_a_signed_subscription_event_updates_the_workspace_subscription(client, make_user, make_workspace, stripe_configured):
    ws = make_workspace(make_user())
    payload = webhook_event("evt_1", "customer.subscription.updated", subscription_obj(ws.id, status="active"))

    resp = _post(client, payload)

    assert resp.status_code == 200, resp.text
    sub = _subscription(ws.id)
    assert sub.status == "active"
    assert (sub.stripe_subscription_id, sub.stripe_customer_id, sub.stripe_price_id) == ("sub_123", "cus_123", "price_test_default")
    assert sub.current_period_end == datetime.fromtimestamp(1_769_904_000, tz=timezone.utc)
    assert sub.cancel_at_period_end is False
    [event] = _events()
    assert (event.stripe_event_id, event.event_type) == ("evt_1", "customer.subscription.updated")
    assert event.processed_at is not None and event.error_message == ""


def test_a_replayed_event_id_is_acknowledged_but_not_applied_again(client, make_user, make_workspace, stripe_configured):
    ws = make_workspace(make_user())
    assert _post(client, webhook_event("evt_1", "customer.subscription.updated", subscription_obj(ws.id, status="active"))).status_code == 200

    replay = webhook_event("evt_1", "customer.subscription.updated", subscription_obj(ws.id, status="past_due"))
    resp = _post(client, replay)

    assert resp.status_code == 200
    assert _subscription(ws.id).status == "active"
    assert len(_events()) == 1


def test_a_bad_signature_is_400_and_changes_nothing(client, make_user, make_workspace, stripe_configured):
    ws = make_workspace(make_user())
    payload = webhook_event("evt_1", "customer.subscription.updated", subscription_obj(ws.id))

    resp = _post(client, payload, signature=sign(payload, secret="whsec_wrong"))
    missing = client.post(URL, content=payload)

    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "invalid_signature"
    assert missing.status_code == 400
    assert _subscription(ws.id) is None
    assert _events() == []


def test_a_deleted_subscription_marks_it_canceled(client, make_user, make_workspace, stripe_configured):
    ws = make_workspace(make_user())
    _post(client, webhook_event("evt_1", "customer.subscription.created", subscription_obj(ws.id, status="active")))

    _post(client, webhook_event("evt_2", "customer.subscription.deleted", subscription_obj(ws.id, status="canceled")))

    assert _subscription(ws.id).status == "canceled"


def test_completed_checkout_fetches_the_subscription_from_stripe(client, make_user, make_workspace, fake_stripe):
    ws = make_workspace(make_user())
    fake_stripe.reply("GET", "/v1/subscriptions/sub_123", subscription_obj(ws.id, status="trialing"))
    session = {
        "id": "cs_1", "object": "checkout.session", "mode": "subscription",
        "subscription": "sub_123", "customer": "cus_123", "client_reference_id": str(ws.id),
    }

    resp = _post(client, webhook_event("evt_9", "checkout.session.completed", session))

    assert resp.status_code == 200
    assert _subscription(ws.id).status == "trialing"


def test_an_event_without_workspace_metadata_matches_by_stripe_customer(client, make_user, make_workspace, stripe_configured):
    ws = make_workspace(make_user())
    with session_scope() as s:
        s.add(Subscription(workspace_id=ws.id, stripe_customer_id="cus_123"))

    _post(client, webhook_event("evt_1", "customer.subscription.updated", subscription_obj(None, status="active")))

    assert _subscription(ws.id).status == "active"


def test_events_we_do_not_handle_are_acknowledged(client, stripe_configured):
    resp = _post(client, webhook_event("evt_x", "customer.created", {"id": "cus_1", "object": "customer"}))

    assert resp.status_code == 200
    [event] = _events()
    assert event.processed_at is not None


def test_a_failed_event_is_500_and_retried_successfully(client, make_user, make_workspace, fake_stripe):
    ws = make_workspace(make_user())
    session = {"id": "cs_1", "object": "checkout.session", "mode": "subscription",
               "subscription": "sub_123", "customer": "cus_123", "client_reference_id": str(ws.id)}
    payload = webhook_event("evt_9", "checkout.session.completed", session)
    fake_stripe.reply("GET", "/v1/subscriptions/sub_123",
                      {"error": {"type": "invalid_request_error", "message": "temporarily broken"}}, status=400)

    assert _post(client, payload).status_code == 500
    [event] = _events()
    assert event.processed_at is None and "temporarily broken" in event.error_message

    fake_stripe.reply("GET", "/v1/subscriptions/sub_123", subscription_obj(ws.id, status="active"))
    assert _post(client, payload).status_code == 200
    assert _subscription(ws.id).status == "active"


def test_webhook_without_a_configured_secret_is_503(client):
    payload = webhook_event("evt_1", "customer.created", {})
    assert _post(client, payload).status_code == 503
