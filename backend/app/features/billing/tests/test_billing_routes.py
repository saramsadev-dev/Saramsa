"""Usage summary, subscription status, checkout, portal, cancel and resume."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import session_scope
from app.features.billing import QuotaKind, consume_quota, current_period
from app.features.billing.models import Subscription
from app.features.workspaces.tests.fixtures import workspace_headers

from .conftest import PRICE_ID, subscription_obj

BASE = "/api/v1/billing"


def _subscription(workspace_id) -> Subscription | None:
    with session_scope() as s:
        return s.scalars(select(Subscription).where(Subscription.workspace_id == workspace_id)).one_or_none()


def _set_subscription(workspace_id, **fields) -> None:
    with session_scope() as s:
        s.add(Subscription(workspace_id=workspace_id, **fields))


@pytest.fixture
def team(make_user, make_workspace, add_member):
    owner, admin, member = make_user(), make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, admin, "admin")
    add_member(ws.id, member, "member")
    return ws, owner, admin, member


# --- Usage and status --------------------------------------------------------------


def test_usage_summary_shows_this_periods_counters_and_limits(client, make_user, make_workspace, add_member, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "quota_analysis_per_month", 7)
    owner, viewer = make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, viewer, "viewer")
    with session_scope() as s:
        consume_quota(s, ws.id, QuotaKind.ANALYSIS, 2)
        consume_quota(s, ws.id, QuotaKind.WORK_ITEM_GENERATION)

    resp = client.get(f"{BASE}/usage", headers=workspace_headers(viewer, ws.id))

    assert resp.status_code == 200
    assert resp.json() == {
        "period": current_period(),
        "analysis": {"used": 2, "limit": 7},
        "workItemGeneration": {"used": 1, "limit": settings.quota_work_items_per_month},
        "llmTokens": {"used": 0, "limit": settings.quota_llm_tokens_per_month},
    }


def test_usage_needs_membership_of_the_workspace(client, make_user, make_workspace):
    ws = make_workspace(make_user())
    assert client.get(f"{BASE}/usage", headers=workspace_headers(make_user(), ws.id)).status_code == 403
    assert client.get(f"{BASE}/usage").status_code == 401


def test_subscription_status_without_a_subscription_is_inactive(client, team):
    ws, _, _, member = team

    resp = client.get(f"{BASE}/subscription", headers=workspace_headers(member, ws.id))

    assert resp.status_code == 200
    assert resp.json() == {
        "hasSubscription": False,
        "status": "inactive",
        "isActive": False,
        "priceId": None,
        "currentPeriodEnd": None,
        "cancelAtPeriodEnd": False,
    }


# --- Checkout and portal -------------------------------------------------------------


def test_owner_starts_checkout_creating_the_stripe_customer_once(client, team, fake_stripe):
    ws, owner, admin, _ = team
    fake_stripe.reply("POST", "/v1/customers", {"id": "cus_new", "object": "customer"})
    fake_stripe.reply(
        "POST", "/v1/checkout/sessions",
        {"id": "cs_1", "object": "checkout.session", "url": "https://checkout.stripe.test/cs_1"},
    )

    resp = client.post(f"{BASE}/checkout-sessions", headers=workspace_headers(owner, ws.id))
    again = client.post(f"{BASE}/checkout-sessions", headers=workspace_headers(admin, ws.id))

    assert resp.status_code == 201, resp.text
    assert resp.json() == {"sessionId": "cs_1", "checkoutUrl": "https://checkout.stripe.test/cs_1"}
    assert again.status_code == 201
    [customer] = fake_stripe.calls("POST", "/v1/customers")
    assert customer["email"] == owner.email
    assert customer["metadata[workspace_id]"] == str(ws.id)
    sessions = fake_stripe.calls("POST", "/v1/checkout/sessions")
    assert len(sessions) == 2
    params = sessions[0]
    assert params["mode"] == "subscription"
    assert params["customer"] == "cus_new"
    assert params["line_items[0][price]"] == PRICE_ID
    assert params["client_reference_id"] == str(ws.id)
    assert params["subscription_data[metadata][workspace_id]"] == str(ws.id)
    assert params["success_url"].startswith(get_settings().frontend_base_url)
    assert _subscription(ws.id).stripe_customer_id == "cus_new"


def test_members_cannot_start_checkout_or_open_the_portal(client, team, fake_stripe):
    ws, _, _, member = team
    headers = workspace_headers(member, ws.id)

    assert client.post(f"{BASE}/checkout-sessions", headers=headers).status_code == 403
    assert client.post(f"{BASE}/portal-sessions", headers=headers).status_code == 403
    assert fake_stripe.requests == []


def test_admin_opens_the_billing_portal_for_the_existing_customer(client, team, fake_stripe):
    ws, _, admin, _ = team
    _set_subscription(ws.id, stripe_customer_id="cus_existing")
    fake_stripe.reply(
        "POST", "/v1/billing_portal/sessions",
        {"id": "bps_1", "object": "billing_portal.session", "url": "https://billing.stripe.test/p"},
    )

    resp = client.post(f"{BASE}/portal-sessions", headers=workspace_headers(admin, ws.id))

    assert resp.status_code == 201
    assert resp.json() == {"portalUrl": "https://billing.stripe.test/p"}
    [params] = fake_stripe.calls("POST", "/v1/billing_portal/sessions")
    assert params["customer"] == "cus_existing"


def test_stripe_endpoints_without_stripe_keys_are_503(client, team):
    ws, owner, _, _ = team

    resp = client.post(f"{BASE}/checkout-sessions", headers=workspace_headers(owner, ws.id))

    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "billing_not_configured"


# --- Cancel and resume ---------------------------------------------------------------


def test_owner_cancels_at_period_end_and_resumes(client, team, fake_stripe):
    ws, owner, _, _ = team
    _set_subscription(ws.id, stripe_customer_id="cus_123", stripe_subscription_id="sub_123", status="active")
    headers = workspace_headers(owner, ws.id)

    fake_stripe.reply("POST", "/v1/subscriptions/sub_123", subscription_obj(ws.id, cancel_at_period_end=True))
    resp = client.post(f"{BASE}/subscription/cancel", headers=headers)

    assert resp.status_code == 200, resp.text
    assert resp.json()["cancelAtPeriodEnd"] is True
    assert resp.json()["status"] == "active"
    assert resp.json()["currentPeriodEnd"] is not None
    assert fake_stripe.calls("POST", "/v1/subscriptions/sub_123")[-1]["cancel_at_period_end"] == "True"
    assert _subscription(ws.id).cancel_at_period_end is True

    fake_stripe.reply("POST", "/v1/subscriptions/sub_123", subscription_obj(ws.id, cancel_at_period_end=False))
    resp = client.post(f"{BASE}/subscription/resume", headers=headers)

    assert resp.status_code == 200
    assert resp.json()["cancelAtPeriodEnd"] is False
    assert fake_stripe.calls("POST", "/v1/subscriptions/sub_123")[-1]["cancel_at_period_end"] == "False"
    assert _subscription(ws.id).cancel_at_period_end is False


def test_members_cannot_cancel_or_resume(client, team, fake_stripe):
    ws, _, _, member = team
    _set_subscription(ws.id, stripe_subscription_id="sub_123", status="active")
    headers = workspace_headers(member, ws.id)

    assert client.post(f"{BASE}/subscription/cancel", headers=headers).status_code == 403
    assert client.post(f"{BASE}/subscription/resume", headers=headers).status_code == 403
    assert fake_stripe.requests == []


def test_cancelling_without_a_subscription_is_409(client, team, fake_stripe):
    ws, owner, _, _ = team

    resp = client.post(f"{BASE}/subscription/cancel", headers=workspace_headers(owner, ws.id))

    assert resp.status_code == 409
    assert fake_stripe.requests == []


# --- Workspace deletion --------------------------------------------------------------


def test_deleting_a_workspace_cancels_its_live_stripe_subscription(client, team, fake_stripe):
    ws, owner, _, _ = team
    _set_subscription(ws.id, stripe_customer_id="cus_123", stripe_subscription_id="sub_123", status="active")
    fake_stripe.reply("DELETE", "/v1/subscriptions/sub_123", subscription_obj(ws.id, status="canceled"))

    resp = client.delete(f"/api/v1/workspaces/{ws.id}", headers=workspace_headers(owner, ws.id))

    assert resp.status_code == 204
    assert len(fake_stripe.calls("DELETE", "/v1/subscriptions/sub_123")) == 1
    assert _subscription(ws.id) is None


def test_deleting_a_workspace_without_a_live_subscription_makes_no_stripe_call(client, team, fake_stripe):
    ws, owner, _, _ = team
    _set_subscription(ws.id, stripe_customer_id="cus_123", stripe_subscription_id="sub_old", status="canceled")

    resp = client.delete(f"/api/v1/workspaces/{ws.id}", headers=workspace_headers(owner, ws.id))

    assert resp.status_code == 204
    assert fake_stripe.requests == []


def test_workspace_is_kept_when_stripe_refuses_the_cancellation(client, team, fake_stripe):
    ws, owner, _, _ = team
    _set_subscription(ws.id, stripe_customer_id="cus_123", stripe_subscription_id="sub_123", status="active")
    fake_stripe.reply(
        "DELETE", "/v1/subscriptions/sub_123",
        {"error": {"type": "invalid_request_error", "message": "No such subscription"}}, status=400,
    )

    resp = client.delete(f"/api/v1/workspaces/{ws.id}", headers=workspace_headers(owner, ws.id))

    assert resp.status_code == 502
    assert _subscription(ws.id) is not None
