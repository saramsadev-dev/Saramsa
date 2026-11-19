"""Password reset by emailed link."""

from __future__ import annotations

import re
from datetime import timedelta

from sqlalchemy import select

from app.core.db import utcnow
from app.features.identity.models import PasswordResetToken
from app.features.identity.tests.fixtures import DEFAULT_PASSWORD
from app.infrastructure.email import outbox

GENERIC = "If an account exists for this email, a password reset link has been sent."


def _request_reset(client, email: str):
    return client.post("/api/v1/auth/password-reset/request", json={"email": email})


def _token_from_last_email() -> str:
    match = re.search(r"/reset-password\?token=([A-Za-z0-9_\-]+)", outbox[-1].text)
    assert match, outbox[-1].text
    return match.group(1)


def _login(client, email: str, password: str):
    return client.post("/api/v1/auth/login", json={"email": email, "password": password})


def test_password_reset_end_to_end_through_the_emailed_link(client, make_user, db):
    make_user("alice@example.com")

    resp = _request_reset(client, "Alice@Example.com")
    assert resp.status_code == 202
    assert resp.json() == {"message": GENERIC}
    assert len(outbox) == 1
    assert outbox[0].to == ["alice@example.com"]
    assert outbox[0].text.count("http://localhost:3000/reset-password?token=") == 1
    token = _token_from_last_email()

    stored = db.scalars(select(PasswordResetToken)).one()
    assert stored.token_hash != token
    assert token not in stored.token_hash

    resp = client.post(
        "/api/v1/auth/password-reset/confirm", json={"token": token, "newPassword": "brand-new-secret"}
    )
    assert resp.status_code == 204

    assert _login(client, "alice@example.com", DEFAULT_PASSWORD).status_code == 401
    assert _login(client, "alice@example.com", "brand-new-secret").status_code == 200


def test_reset_link_works_only_once(client, make_user):
    make_user("alice@example.com")
    _request_reset(client, "alice@example.com")
    token = _token_from_last_email()
    body = {"token": token, "newPassword": "brand-new-secret"}

    assert client.post("/api/v1/auth/password-reset/confirm", json=body).status_code == 204
    resp = client.post("/api/v1/auth/password-reset/confirm", json={**body, "newPassword": "another-one"})

    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "invalid_reset_token"
    assert _login(client, "alice@example.com", "brand-new-secret").status_code == 200


def test_expired_reset_link_is_rejected(client, make_user, db):
    make_user("alice@example.com")
    _request_reset(client, "alice@example.com")
    token = _token_from_last_email()
    stored = db.scalars(select(PasswordResetToken)).one()
    stored.expires_at = utcnow() - timedelta(seconds=1)
    db.commit()

    resp = client.post("/api/v1/auth/password-reset/confirm", json={"token": token, "newPassword": "brand-new-secret"})

    assert resp.status_code == 400
    assert resp.json()["error"]["message"] == "This reset link has expired"
    assert _login(client, "alice@example.com", DEFAULT_PASSWORD).status_code == 200


def test_a_new_reset_request_invalidates_the_previous_link(client, make_user):
    make_user("alice@example.com")
    _request_reset(client, "alice@example.com")
    first = _token_from_last_email()
    _request_reset(client, "alice@example.com")
    second = _token_from_last_email()

    resp = client.post("/api/v1/auth/password-reset/confirm", json={"token": first, "newPassword": "brand-new-secret"})
    assert resp.status_code == 400
    resp = client.post("/api/v1/auth/password-reset/confirm", json={"token": second, "newPassword": "brand-new-secret"})
    assert resp.status_code == 204


def test_unknown_email_gets_the_same_answer_and_no_email(client, make_user):
    resp = _request_reset(client, "nobody@example.com")

    assert resp.status_code == 202
    assert resp.json() == {"message": GENERIC}
    assert outbox == []


def test_garbage_token_and_short_password_are_rejected(client):
    resp = client.post("/api/v1/auth/password-reset/confirm", json={"token": "nope", "newPassword": "long-enough"})
    assert resp.status_code == 400
    assert resp.json()["error"]["message"] == "Invalid or expired reset link"

    resp = client.post("/api/v1/auth/password-reset/confirm", json={"token": "nope", "newPassword": "123"})
    assert resp.status_code == 422


def test_password_reset_ends_every_existing_session(client, make_user):
    make_user("alice@example.com")
    old = _login(client, "alice@example.com", DEFAULT_PASSWORD).json()
    old_access = {"Authorization": f"Bearer {old['accessToken']}"}
    assert client.get("/api/v1/me", headers=old_access).status_code == 200

    _request_reset(client, "alice@example.com")
    resp = client.post(
        "/api/v1/auth/password-reset/confirm",
        json={"token": _token_from_last_email(), "newPassword": "brand-new-secret"},
    )
    assert resp.status_code == 204

    assert client.post("/api/v1/auth/refresh", json={"refreshToken": old["refreshToken"]}).status_code == 401
    assert client.get("/api/v1/me", headers=old_access).status_code == 401

    new = _login(client, "alice@example.com", "brand-new-secret")
    assert new.status_code == 200
    new_access = {"Authorization": f"Bearer {new.json()['accessToken']}"}
    assert client.get("/api/v1/me", headers=new_access).status_code == 200
    resp = client.post("/api/v1/auth/refresh", json={"refreshToken": new.json()["refreshToken"]})
    assert resp.status_code == 200
