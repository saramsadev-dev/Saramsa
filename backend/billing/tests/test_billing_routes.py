"""HTTP-level checks for the billing router (added with the FastAPI port)."""

from unittest.mock import patch

from billing.models import BillingWebhookEvent, UsageRecord
from billing.quota import _current_period as current_period
from billing.tests.helpers import make_admin_user
from tests.factories import count, create, get


def test_usage_requires_auth(api_client):
    assert api_client.get("/api/billing/usage/").status_code == 401


def test_usage_returns_period_usage_and_limits(api_client):
    user = make_admin_user("usage-user")
    create(UsageRecord, user_id=user.id, period=current_period(), analysis_count=7)
    api_client.force_authenticate(user)

    resp = api_client.get("/api/billing/usage/")

    assert resp.status_code == 200, resp.data
    assert resp.data["message"] == "Usage fetched."
    data = resp.data["data"]
    assert data["period"] == current_period()
    assert data["usage"] == {"analysis_count": 7, "work_item_gen_count": 0, "llm_tokens_used": 0}
    assert data["limits"] == UsageRecord.default_limits()


def test_subscription_status_without_profile(api_client):
    api_client.force_authenticate(make_admin_user("sub-user"))
    resp = api_client.get("/api/billing/stripe/subscription/")
    assert resp.status_code == 200
    assert resp.data["data"]["has_subscription"] is False
    assert resp.data["data"]["status"] == "inactive"


def test_cancel_without_stripe_config_is_400(api_client):
    api_client.force_authenticate(make_admin_user("cancel-user"))
    resp = api_client.post("/api/billing/cancel-subscription/", {}, format="json")
    assert resp.status_code == 400


def test_webhook_rejects_bad_signature(api_client):
    resp = api_client.post("/api/billing/stripe/webhook/", content=b'{"id": "evt_1"}',
                           headers={"Content-Type": "application/json", "Stripe-Signature": "bad"})
    assert resp.status_code == 400
    assert resp.content == b""


def test_webhook_other_methods_are_empty_405(api_client):
    resp = api_client.get("/api/billing/stripe/webhook/")
    assert resp.status_code == 405
    assert resp.content == b""


def test_webhook_verifies_raw_body_and_is_idempotent(api_client):
    raw = b'{"id": "evt_42", "type": "invoice.paid",  "livemode": false}'
    event = {"id": "evt_42", "type": "invoice.paid", "livemode": False, "data": {"object": {}}}
    seen = []

    def verify(payload, signature):
        seen.append((payload, signature))
        return event

    with patch("billing.services.StripeBillingService.verify_webhook_event", side_effect=verify), \
            patch("billing.services.StripeBillingService.process_event") as process:
        headers = {"Content-Type": "application/json", "Stripe-Signature": "t=1,v1=abc"}
        first = api_client.post("/api/billing/stripe/webhook/", content=raw, headers=headers)
        second = api_client.post("/api/billing/stripe/webhook/", content=raw, headers=headers)

    assert first.status_code == 200 and second.status_code == 200
    # The exact bytes Stripe signed reach the verifier.
    assert seen[0] == (raw, "t=1,v1=abc")
    # Already-processed events are acknowledged without re-processing.
    assert process.call_count == 1
    assert count(BillingWebhookEvent) == 1
    row = get(BillingWebhookEvent, stripe_event_id="evt_42")
    assert row.processed is True and row.processed_at is not None
    assert row.event_type == "invoice.paid"


def test_webhook_processing_failure_is_500_and_recorded(api_client):
    event = {"id": "evt_err", "type": "invoice.paid", "data": {"object": {}}}
    with patch("billing.services.StripeBillingService.verify_webhook_event", return_value=event), \
            patch("billing.services.StripeBillingService.process_event", side_effect=RuntimeError("boom")):
        resp = api_client.post("/api/billing/stripe/webhook/", content=b"{}",
                               headers={"Content-Type": "application/json", "Stripe-Signature": "s"})
    assert resp.status_code == 500
    row = get(BillingWebhookEvent, stripe_event_id="evt_err")
    assert row.processed is False
    assert row.error_message == "boom"
