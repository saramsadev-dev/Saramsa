"""Integrations fixtures: ``fake_http`` (scripted provider HTTP, see ``fakes.py``),
``slack_configured`` (test Slack OAuth settings) and ``slack_account`` (a Slack install).

Other slices that read Slack through ``integrations`` import them into their conftest:

    from app.features.integrations.tests.fixtures import fake_http, slack_account, slack_configured
"""

from __future__ import annotations

import httpx
import pytest

from app.core.config import get_settings
from app.features.integrations.providers import _http
from app.features.integrations.tests.fakes import SLACK_CLIENT_ID, SLACK_CLIENT_SECRET, SLACK_REDIRECT_URI, FakeHttp

__all__ = ["fake_http", "slack_account", "slack_configured"]


@pytest.fixture
def fake_http(monkeypatch) -> FakeHttp:
    fake = FakeHttp()
    monkeypatch.setattr(_http, "transport", httpx.MockTransport(fake.handler))
    return fake


@pytest.fixture
def slack_configured(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "slack_client_id", SLACK_CLIENT_ID)
    monkeypatch.setattr(settings, "slack_client_secret", SLACK_CLIENT_SECRET)
    monkeypatch.setattr(settings, "slack_redirect_uri", SLACK_REDIRECT_URI)
    monkeypatch.setattr(settings, "slack_team_id", "")
    return settings


@pytest.fixture
def slack_account(client, fake_http, slack_configured):
    """``slack_account(workspace_id, admin) -> account id``: installs Slack through the OAuth
    flow (bot token ``xoxb-test-bot``), then clears the fake's routes and requests."""
    from urllib.parse import parse_qs, urlparse

    from app.features.integrations.tests.fakes import SLACK
    from app.features.workspaces.tests.fixtures import workspace_headers

    def _install(workspace_id, admin) -> str:
        headers = workspace_headers(admin, workspace_id)
        start = client.get("/api/v1/integrations/slack/oauth/start", headers=headers)
        state = parse_qs(urlparse(start.json()["authorizeUrl"]).query)["state"][0]
        fake_http.reply(
            "POST",
            f"{SLACK}/oauth.v2.access",
            {"ok": True, "access_token": "xoxb-test-bot", "team": {"id": "T1", "name": "Acme Slack"}},
        )
        done = client.get(
            "/api/v1/integrations/slack/oauth/callback",
            params={"code": "c", "state": state},
            follow_redirects=False,
        )
        assert done.headers["location"].endswith("slack_connected=true"), done.headers["location"]
        fake_http.routes.clear()
        fake_http.requests.clear()
        [account] = [a for a in client.get("/api/v1/integrations", headers=headers).json()["items"] if a["provider"] == "slack"]
        return account["id"]

    return _install
