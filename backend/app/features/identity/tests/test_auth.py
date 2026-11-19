"""Login, token refresh, logout and bearer-token protection."""

from __future__ import annotations

import uuid

from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import create_token
from app.features.identity.models import RevokedToken
from app.features.identity.tests.fixtures import DEFAULT_PASSWORD, auth_headers


def _login(client, email: str, password: str = DEFAULT_PASSWORD):
    return client.post("/api/v1/auth/login", json={"email": email, "password": password})


def test_login_returns_tokens_and_the_user_without_the_password_hash(client, make_user):
    user = make_user("Alice@Example.com", first_name="Alice")

    resp = _login(client, "alice@example.com")

    assert resp.status_code == 200
    body = resp.json()
    assert body["tokenType"] == "bearer"
    assert body["accessToken"] and body["refreshToken"]
    assert body["user"]["id"] == str(user.id)
    assert body["user"]["email"] == "alice@example.com"
    assert body["user"]["firstName"] == "Alice"
    assert not any("password" in key.lower() for key in body["user"])
    assert "$2b$" not in resp.text

    me = client.get("/api/v1/me", headers={"Authorization": f"Bearer {body['accessToken']}"})
    assert me.status_code == 200
    assert me.json()["id"] == str(user.id)


def test_wrong_password_and_unknown_email_get_the_same_401(client, make_user):
    make_user("alice@example.com")

    wrong = _login(client, "alice@example.com", "not-the-password")
    unknown = _login(client, "nobody@example.com")
    malformed = _login(client, "not-an-email")

    for resp in (wrong, unknown, malformed):
        assert resp.status_code == 401
        assert resp.json()["error"] == wrong.json()["error"]
    assert wrong.json()["error"]["message"] == "Invalid credentials"


def test_inactive_user_cannot_log_in(client, make_user):
    make_user("off@example.com", is_active=False)

    resp = _login(client, "off@example.com")

    assert resp.status_code == 401
    assert resp.json()["error"]["message"] == "User account is disabled"


def test_oversized_credentials_are_rejected_before_any_lookup(client):
    resp = client.post("/api/v1/auth/login", json={"email": "a@example.com", "password": "x" * 5000})
    assert resp.status_code == 422
    resp = client.post("/api/v1/auth/login", json={"email": "a" * 300 + "@example.com", "password": "x"})
    assert resp.status_code == 422


def test_login_is_rate_limited_per_client(client, make_user, monkeypatch):
    monkeypatch.setattr(get_settings(), "rate_limit_enabled", True)
    make_user("alice@example.com")

    statuses = [_login(client, "alice@example.com", f"wrong-{i}").status_code for i in range(10)]
    assert statuses == [401] * 10

    resp = _login(client, "alice@example.com")
    assert resp.status_code == 429
    assert resp.json()["error"]["code"] == "rate_limited"


def test_refresh_issues_a_new_access_token(client, make_user):
    user = make_user("alice@example.com")
    tokens = _login(client, "alice@example.com").json()

    resp = client.post("/api/v1/auth/refresh", json={"refreshToken": tokens["refreshToken"]})

    assert resp.status_code == 200
    body = resp.json()
    assert body["user"]["id"] == str(user.id)
    me = client.get("/api/v1/me", headers={"Authorization": f"Bearer {body['accessToken']}"})
    assert me.status_code == 200


def test_access_token_cannot_be_used_to_refresh(client, make_user):
    tokens = (make_user("alice@example.com"), _login(client, "alice@example.com").json())[1]

    resp = client.post("/api/v1/auth/refresh", json={"refreshToken": tokens["accessToken"]})

    assert resp.status_code == 401


def test_logout_revokes_the_refresh_token(client, make_user, db):
    make_user("alice@example.com")
    tokens = _login(client, "alice@example.com").json()

    resp = client.post("/api/v1/auth/logout", json={"refreshToken": tokens["refreshToken"]})
    assert resp.status_code == 204

    resp = client.post("/api/v1/auth/refresh", json={"refreshToken": tokens["refreshToken"]})
    assert resp.status_code == 401
    assert resp.json()["error"]["message"] == "Token revoked"
    assert len(db.scalars(select(RevokedToken)).all()) == 1


def test_logout_is_idempotent_and_never_fails(client, make_user):
    make_user("alice@example.com")
    refresh = _login(client, "alice@example.com").json()["refreshToken"]

    assert client.post("/api/v1/auth/logout", json={"refreshToken": refresh}).status_code == 204
    assert client.post("/api/v1/auth/logout", json={"refreshToken": refresh}).status_code == 204
    assert client.post("/api/v1/auth/logout", json={}).status_code == 204
    assert client.post("/api/v1/auth/logout", json={"refreshToken": "garbage"}).status_code == 204


def test_refresh_is_refused_for_a_deactivated_user(client, make_user, db):
    user = make_user("alice@example.com")
    refresh = _login(client, "alice@example.com").json()["refreshToken"]
    db_user = db.merge(user)
    db_user.is_active = False
    db.commit()

    resp = client.post("/api/v1/auth/refresh", json={"refreshToken": refresh})

    assert resp.status_code == 401


def test_protected_routes_need_a_valid_access_token(client, make_user):
    user = make_user()

    assert client.get("/api/v1/me").status_code == 401
    assert client.get("/api/v1/me", headers={"Authorization": "Bearer nonsense"}).status_code == 401
    refresh = {"Authorization": f"Bearer {create_token(user.id, 'refresh')}"}
    assert client.get("/api/v1/me", headers=refresh).status_code == 401
    ghost = {"Authorization": f"Bearer {create_token(uuid.uuid4(), 'access')}"}
    assert client.get("/api/v1/me", headers=ghost).status_code == 401
    resp = client.get("/api/v1/me", headers=auth_headers(user))
    assert resp.status_code == 200


def test_inactive_users_access_token_stops_working(client, make_user):
    user = make_user(is_active=False)

    resp = client.get("/api/v1/me", headers=auth_headers(user))

    assert resp.status_code == 401
