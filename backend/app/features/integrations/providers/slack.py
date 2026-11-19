"""Slack Web API with a bot token obtained through the OAuth v2 install flow."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import urlencode

import httpx

from app.features.integrations.providers._http import ProviderRejected, raise_for, send
from app.features.integrations.providers.base import Connection

LABEL = "Slack"
API = "https://slack.com/api"
AUTHORIZE_URL = "https://slack.com/oauth/v2/authorize"
BOT_SCOPES = "channels:history,channels:read,groups:history,groups:read,users:read"
_AUTH_ERRORS = {"invalid_auth", "not_authed", "token_revoked", "token_expired", "account_inactive"}


@dataclass(frozen=True)
class SlackChannel:
    id: str
    name: str
    is_private: bool
    member_count: int


@dataclass(frozen=True)
class SlackMessage:
    """A message a person posted (bot posts, joins and other subtypes are left out)."""

    ts: str
    channel_id: str
    user_id: str
    text: str
    posted_at: datetime


@dataclass(frozen=True)
class SlackInstall:
    bot_token: str
    team_id: str
    team_name: str


def _result(response: httpx.Response) -> dict:
    """Slack answers HTTP 200 with ``ok: false`` for most failures."""
    raise_for(LABEL, response)
    data = response.json()
    if not data.get("ok"):
        error = data.get("error", "unknown_error")
        if error in _AUTH_ERRORS:
            raise ProviderRejected(f"{LABEL} rejected the credentials ({error}): reinstall the Slack app")
        raise ProviderRejected(f"{LABEL} rejected the request: {error}")
    return data


def authorize_url(client_id: str, redirect_uri: str, state: str, team_id: str = "") -> str:
    query = {"client_id": client_id, "scope": BOT_SCOPES, "redirect_uri": redirect_uri, "state": state}
    if team_id:
        query["team"] = team_id
    return f"{AUTHORIZE_URL}?{urlencode(query)}"


def exchange_code(client_id: str, client_secret: str, code: str, redirect_uri: str) -> SlackInstall:
    response = send(
        LABEL,
        "POST",
        f"{API}/oauth.v2.access",
        data={"client_id": client_id, "client_secret": client_secret, "code": code, "redirect_uri": redirect_uri},
    )
    data = _result(response)
    team = data.get("team") or {}
    return SlackInstall(bot_token=data["access_token"], team_id=team.get("id", ""), team_name=team.get("name", ""))


class SlackClient:
    provider = "slack"

    def __init__(self, token: str) -> None:
        self._headers = {"Authorization": f"Bearer {token}"}

    def _get(self, method: str, params: dict) -> dict:
        return _result(send(LABEL, "GET", f"{API}/{method}", headers=self._headers, params=params))

    def _paged(self, method: str, params: dict, key: str) -> Iterator[dict]:
        cursor = ""
        while True:
            data = self._get(method, {**params, **({"cursor": cursor} if cursor else {})})
            yield from data.get(key) or []
            cursor = (data.get("response_metadata") or {}).get("next_cursor") or ""
            if not cursor:
                return

    def test_connection(self) -> Connection:
        data = _result(send(LABEL, "POST", f"{API}/auth.test", headers=self._headers))
        team = data.get("team", "")
        return Connection(display_name=f"{team or 'Slack'} (Slack)", config={"teamId": data.get("team_id", ""), "teamName": team})

    def list_channels(self) -> list[SlackChannel]:
        params = {"types": "public_channel,private_channel", "exclude_archived": "true", "limit": 200}
        return [
            SlackChannel(
                id=c["id"],
                name=c.get("name", ""),
                is_private=bool(c.get("is_private")),
                member_count=int(c.get("num_members") or 0),
            )
            for c in self._paged("conversations.list", params, "channels")
        ]

    def fetch_channel_messages(self, channel_id: str, oldest: datetime | None = None) -> list[SlackMessage]:
        """People's messages in the channel, newest first, posted after ``oldest`` (all if None)."""
        params: dict = {"channel": channel_id, "limit": 200}
        if oldest is not None:
            params["oldest"] = f"{oldest.timestamp():.6f}"
        return [
            SlackMessage(
                ts=m["ts"],
                channel_id=channel_id,
                user_id=m.get("user", ""),
                text=m["text"],
                posted_at=datetime.fromtimestamp(float(m["ts"]), tz=timezone.utc),
            )
            for m in self._paged("conversations.history", params, "messages")
            if not m.get("subtype") and not m.get("bot_id") and (m.get("text") or "").strip()
        ]

