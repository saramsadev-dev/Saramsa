"""Token expiry, forgery, the refresh/logout lifecycle and the login rate limit's client key.

Design (docs/architecture.md, frontend ``refreshAccessToken``): access tokens are stateless JWTs
for 1 hour; refresh tokens last 7 days and are not rotated, so one stays usable until it expires or
logout revokes it (by ``jti``). Logout revokes only the token it is given: other sessions continue.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest

from app.core.config import get_settings
from app.features.identity.tests.fixtures import DEFAULT_PASSWORD


def _token(user_id, token_type: str, *, expires_in: timedelta, key: str | None = None, **extra) -> str:
    now = datetime.now(timezone.utc)
    payload = {"sub": str(user_id), "jti": uuid.uuid4().hex, "type": token_type, "iat": now.timestamp(),
               "exp": now + expires_in, **extra}
    return jwt.encode(payload, key or get_settings().secret_key, algorithm="HS256")


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _login(client, email: str, **kwargs):
    return client.post("/api/v1/auth/login", json={"email": email, "password": DEFAULT_PASSWORD}, **kwargs)


def _refresh(client, token: str):
    return client.post("/api/v1/auth/refresh", json={"refreshToken": token})


def test_an_expired_access_token_gets_401(client, make_user):
    user = make_user()

    resp = client.get("/api/v1/me", headers=_bearer(_token(user.id, "access", expires_in=timedelta(seconds=-1))))

    assert resp.status_code == 401
    assert resp.json()["error"]["message"] == "Token expired"


def test_an_expired_refresh_token_cannot_refresh(client, make_user):
    user = make_user()

    resp = _refresh(client, _token(user.id, "refresh", expires_in=timedelta(seconds=-1)))

    assert resp.status_code == 401
    assert resp.json()["error"]["message"] == "Token expired"


@pytest.mark.parametrize(
    "forge",
    [
        pytest.param(lambda uid: _token(uid, "access", expires_in=timedelta(hours=1), key="not-our-secret"), id="other-key"),
        pytest.param(
            lambda uid: jwt.encode({"sub": str(uid), "type": "access", "jti": "x", "iat": 0,
                                    "exp": datetime.now(timezone.utc) + timedelta(hours=1)}, None, algorithm="none"),
            id="alg-none",
        ),
        pytest.param(lambda uid: _token(uid, "access", expires_in=timedelta(hours=1))[:-4] + "AAAA", id="bad-signature"),
        pytest.param(lambda uid: _token("not-a-uuid", "access", expires_in=timedelta(hours=1)), id="bad-subject"),
    ],
)
def test_forged_access_tokens_get_401(client, make_user, forge):
    user = make_user()

    resp = client.get("/api/v1/me", headers=_bearer(forge(user.id)))

    assert resp.status_code == 401


def test_refresh_gives_a_working_access_token_and_the_refresh_token_stays_usable(client, make_user):
    user = make_user()
    refresh = _login(client, user.email).json()["refreshToken"]

    first, second = _refresh(client, refresh), _refresh(client, refresh)  # not rotated: reusable

    assert first.status_code == second.status_code == 200
    assert first.json()["accessToken"] != second.json()["accessToken"]
    for body in (first.json(), second.json()):
        me = client.get("/api/v1/me", headers=_bearer(body["accessToken"]))
        assert me.status_code == 200 and me.json()["id"] == str(user.id)


def test_logout_ends_that_session_only(client, make_user):
    user = make_user()
    laptop = _login(client, user.email).json()["refreshToken"]
    phone = _login(client, user.email).json()["refreshToken"]

    assert client.post("/api/v1/auth/logout", json={"refreshToken": laptop}).status_code == 204

    reused = _refresh(client, laptop)
    assert reused.status_code == 401 and reused.json()["error"]["message"] == "Token revoked"
    assert _refresh(client, laptop).status_code == 401  # and every later reuse
    assert _refresh(client, phone).status_code == 200


def test_a_refresh_token_for_a_deleted_user_gets_401(client):
    assert _refresh(client, _token(uuid.uuid4(), "refresh", expires_in=timedelta(days=1))).status_code == 401


# --- login rate limit ---------------------------------------------------------------------------


@pytest.fixture
def rate_limited(monkeypatch):
    monkeypatch.setattr(get_settings(), "rate_limit_enabled", True)


def _wrong_login(client, email: str, forwarded_for: str):
    return client.post("/api/v1/auth/login", json={"email": email, "password": "wrong-password"},
                       headers={"X-Forwarded-For": forwarded_for})


def test_a_spoofed_forwarded_for_cannot_dodge_the_login_limit(client, make_user, rate_limited):
    """In production Azure's front end appends the real client address to whatever X-Forwarded-For
    the client sent. A fresh fake first entry per attempt must not reset the limit."""
    user = make_user()

    statuses = [_wrong_login(client, user.email, f"10.0.0.{i}, 203.0.113.7:5{i:04d}").status_code for i in range(11)]

    assert statuses == [401] * 10 + [429]


def test_the_login_limit_is_per_client(client, make_user, rate_limited):
    user = make_user()
    for i in range(10):
        _wrong_login(client, user.email, f"198.51.100.1:4{i:04d}")
    assert _wrong_login(client, user.email, "198.51.100.1:50000").status_code == 429

    other = _login(client, user.email, headers={"X-Forwarded-For": "198.51.100.2:50000"})

    assert other.status_code == 200


def test_the_login_limit_keys_ipv6_clients_without_their_port(client, make_user, rate_limited):
    user = make_user()

    statuses = [_wrong_login(client, user.email, f"[2001:db8::1]:6{i:04d}").status_code for i in range(11)]

    assert statuses[-1] == 429
