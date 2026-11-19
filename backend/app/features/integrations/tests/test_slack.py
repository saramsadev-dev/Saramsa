"""Slack: OAuth install, channel listing, connection test and the message fetch other slices use."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import text

from app.core.config import get_settings
from app.features.integrations import SlackMessage, fetch_channel_messages
from app.features.integrations.tests.fakes import (
    SLACK,
    SLACK_CLIENT_ID,
    SLACK_CLIENT_SECRET,
    SLACK_REDIRECT_URI,
    form,
    params,
)
from app.features.workspaces.tests.fixtures import workspace_headers

URL = "/api/v1/integrations"


def _frontend() -> str:
    return get_settings().frontend_base_url.rstrip("/")


def _start(client, user, workspace_id) -> str:
    resp = client.get(f"{URL}/slack/oauth/start", headers=workspace_headers(user, workspace_id))
    assert resp.status_code == 200, resp.text
    return parse_qs(urlparse(resp.json()["authorizeUrl"]).query)["state"][0]


def _callback(client, **query):
    return client.get(f"{URL}/slack/oauth/callback", params=query, follow_redirects=False)


def _slack_accounts(db) -> list:
    return list(db.execute(text("select config, credentials from integration_accounts where provider = 'slack'")))


def test_start_returns_the_slack_authorize_url_and_stores_a_state(client, db, slack_configured, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)

    resp = client.get(f"{URL}/slack/oauth/start", headers=workspace_headers(owner, ws.id))

    assert resp.status_code == 200, resp.text
    url = urlparse(resp.json()["authorizeUrl"])
    query = parse_qs(url.query)
    assert f"{url.scheme}://{url.netloc}{url.path}" == "https://slack.com/oauth/v2/authorize"
    assert query["client_id"] == [SLACK_CLIENT_ID]
    assert query["redirect_uri"] == [SLACK_REDIRECT_URI]
    assert "channels:history" in query["scope"][0]
    [state] = db.execute(text("select state from oauth_states where provider = 'slack'")).scalars()
    assert query["state"] == [state]
    assert len(state) >= 32


def test_only_admins_start_the_install(client, slack_configured, make_user, make_workspace, add_member):
    ws = make_workspace(make_user())
    member = make_user()
    add_member(ws.id, member)

    assert client.get(f"{URL}/slack/oauth/start", headers=workspace_headers(member, ws.id)).status_code == 403


def test_start_without_slack_settings_is_503(client, make_user, make_workspace, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "slack_client_id", "")
    owner = make_user()
    ws = make_workspace(owner)

    resp = client.get(f"{URL}/slack/oauth/start", headers=workspace_headers(owner, ws.id))

    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "integration_not_configured"


def test_callback_with_a_valid_state_stores_the_encrypted_bot_token(client, db, fake_http, slack_configured, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)
    state = _start(client, owner, ws.id)
    fake_http.reply(
        "POST",
        f"{SLACK}/oauth.v2.access",
        {"ok": True, "access_token": "xoxb-secret-bot", "team": {"id": "T1", "name": "Acme Slack"}},
    )

    resp = _callback(client, code="the-code", state=state)

    assert resp.status_code == 302
    assert resp.headers["location"] == f"{_frontend()}/settings?slack_connected=true"
    [exchange] = fake_http.sent("POST", f"{SLACK}/oauth.v2.access")
    assert form(exchange) == {
        "client_id": SLACK_CLIENT_ID,
        "client_secret": SLACK_CLIENT_SECRET,
        "code": "the-code",
        "redirect_uri": SLACK_REDIRECT_URI,
    }
    [(config, credentials)] = _slack_accounts(db)
    assert config == {"teamId": "T1", "teamName": "Acme Slack"}
    assert "xoxb-secret-bot" not in credentials
    # The state is single use.
    assert db.execute(text("select count(*) from oauth_states")).scalar() == 0

    listed = client.get(URL, headers=workspace_headers(owner, ws.id)).json()["items"]
    assert [(a["provider"], a["displayName"]) for a in listed] == [("slack", "Acme Slack (Slack)")]
    assert "xoxb" not in str(listed)


def test_callback_with_an_unknown_state_is_rejected(client, db, fake_http, slack_configured, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)
    _start(client, owner, ws.id)

    resp = _callback(client, code="the-code", state="forged-state")

    assert resp.status_code == 302
    assert resp.headers["location"] == f"{_frontend()}/settings?slack_error=invalid_state"
    assert fake_http.requests == []
    assert _slack_accounts(db) == []


def test_callback_with_an_expired_state_is_rejected(client, db, fake_http, slack_configured, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)
    state = _start(client, owner, ws.id)
    db.execute(text("update oauth_states set expires_at = :t"), {"t": datetime.now(timezone.utc) - timedelta(seconds=1)})
    db.commit()

    resp = _callback(client, code="the-code", state=state)

    assert resp.headers["location"] == f"{_frontend()}/settings?slack_error=invalid_state"
    assert fake_http.requests == []
    assert _slack_accounts(db) == []


def test_callback_when_the_user_cancels_consumes_the_state(client, db, fake_http, slack_configured, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)
    state = _start(client, owner, ws.id)

    resp = _callback(client, error="access_denied", state=state)

    assert resp.headers["location"] == f"{_frontend()}/settings?slack_error=access_denied"
    assert db.execute(text("select count(*) from oauth_states")).scalar() == 0
    assert fake_http.requests == []


def test_callback_when_slack_refuses_the_code(client, db, fake_http, slack_configured, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)
    state = _start(client, owner, ws.id)
    fake_http.reply("POST", f"{SLACK}/oauth.v2.access", {"ok": False, "error": "invalid_code"})

    resp = _callback(client, code="stale", state=state)

    assert resp.headers["location"] == f"{_frontend()}/settings?slack_error=oauth_failed"
    assert _slack_accounts(db) == []


def test_callback_after_losing_admin_rights_is_rejected(client, db, fake_http, slack_configured, make_user, make_workspace, add_member):
    ws = make_workspace(make_user())
    admin = make_user()
    add_member(ws.id, admin, "admin")
    state = _start(client, admin, ws.id)
    db.execute(text("update workspace_members set role = 'member' where user_id = :u"), {"u": admin.id})
    db.commit()

    resp = _callback(client, code="the-code", state=state)

    assert resp.headers["location"] == f"{_frontend()}/settings?slack_error=forbidden"
    assert fake_http.requests == []
    assert _slack_accounts(db) == []


def test_channels_are_listed_across_pages(client, fake_http, make_user, make_workspace, slack_account, add_member):
    owner = make_user()
    ws = make_workspace(owner)
    member, viewer = make_user(), make_user()
    add_member(ws.id, member)
    add_member(ws.id, viewer, "viewer")
    account_id = slack_account(ws.id, owner)
    fake_http.reply(
        "GET",
        f"{SLACK}/conversations.list",
        {"ok": True, "channels": [{"id": "C1", "name": "feedback", "is_private": False, "num_members": 12}],
         "response_metadata": {"next_cursor": "cur2"}},
    )
    fake_http.reply(
        "GET",
        f"{SLACK}/conversations.list",
        {"ok": True, "channels": [{"id": "C2", "name": "vip", "is_private": True, "num_members": 3}],
         "response_metadata": {"next_cursor": ""}},
    )

    resp = client.get(f"{URL}/{account_id}/slack-channels", headers=workspace_headers(member, ws.id))

    assert resp.status_code == 200, resp.text
    assert resp.json()["items"] == [
        {"id": "C1", "name": "feedback", "isPrivate": False, "memberCount": 12},
        {"id": "C2", "name": "vip", "isPrivate": True, "memberCount": 3},
    ]
    first, second = fake_http.sent("GET", f"{SLACK}/conversations.list")
    assert first.headers["Authorization"] == "Bearer xoxb-test-bot"
    assert "cursor" not in params(first)
    assert params(second)["cursor"] == "cur2"
    assert client.get(f"{URL}/{account_id}/slack-channels", headers=workspace_headers(viewer, ws.id)).status_code == 403


def test_channels_of_a_tracker_account_is_422(client, fake_http, make_user, make_workspace):
    from app.features.integrations.tests.fakes import connect

    owner = make_user()
    ws = make_workspace(owner)
    account_id = connect(client, fake_http, owner, ws, "jira")

    assert client.get(f"{URL}/{account_id}/slack-channels", headers=workspace_headers(owner, ws.id)).status_code == 422


def test_slack_connection_test(client, fake_http, make_user, make_workspace, slack_account):
    owner = make_user()
    ws = make_workspace(owner)
    account_id = slack_account(ws.id, owner)
    fake_http.reply("POST", f"{SLACK}/auth.test", {"ok": False, "error": "token_revoked"})

    resp = client.post(f"{URL}/{account_id}/test", headers=workspace_headers(owner, ws.id))

    assert resp.status_code == 200
    assert resp.json()["ok"] is False
    assert "token_revoked" in resp.json()["message"]


def test_fetch_channel_messages_skips_bots_and_pages_from_since(db, fake_http, make_user, make_workspace, slack_account):
    owner = make_user()
    ws = make_workspace(owner)
    account_id = uuid.UUID(slack_account(ws.id, owner))
    history = f"{SLACK}/conversations.history"
    fake_http.reply(
        "GET",
        history,
        {
            "ok": True,
            "messages": [
                {"ts": "1700000100.000200", "user": "U1", "text": "Checkout is broken"},
                {"ts": "1700000090.000100", "bot_id": "B1", "text": "deploy finished"},
                {"ts": "1700000080.000100", "subtype": "channel_join", "user": "U2", "text": "joined"},
                {"ts": "1700000070.000100", "user": "U2", "text": "   "},
            ],
            "response_metadata": {"next_cursor": "next"},
        },
    )
    fake_http.reply(
        "GET", history, {"ok": True, "messages": [{"ts": "1700000050.000000", "user": "U3", "text": "Love the app"}]}
    )
    since = datetime(2023, 11, 14, 22, 0, tzinfo=timezone.utc)

    messages = fetch_channel_messages(db, account_id, "C1", since, workspace_id=ws.id)

    assert messages == [
        SlackMessage(ts="1700000100.000200", channel_id="C1", user_id="U1", text="Checkout is broken",
                     posted_at=datetime.fromtimestamp(1700000100.0002, tz=timezone.utc)),
        SlackMessage(ts="1700000050.000000", channel_id="C1", user_id="U3", text="Love the app",
                     posted_at=datetime.fromtimestamp(1700000050, tz=timezone.utc)),
    ]
    first, second = fake_http.sent("GET", history)
    assert params(first)["channel"] == "C1"
    assert params(first)["oldest"] == f"{since.timestamp():.6f}"
    assert params(second)["cursor"] == "next"


def test_fetch_channel_messages_needs_an_account_in_the_workspace(db, fake_http, make_user, make_workspace, slack_account):
    from app.core.errors import NotFound

    owner = make_user()
    ws, other = make_workspace(owner), make_workspace(owner, name="Other")
    account_id = uuid.UUID(slack_account(ws.id, owner))

    with pytest.raises(NotFound):
        fetch_channel_messages(db, account_id, "C1", None, workspace_id=other.id)
