"""The signed-in user's own profile."""

from __future__ import annotations

from app.features.identity.models import User
from app.features.identity.tests.fixtures import auth_headers


def test_me_returns_the_profile(client, make_user):
    user = make_user("alice@example.com", first_name="Alice", last_name="Smith")

    resp = client.get("/api/v1/me", headers=auth_headers(user))

    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == str(user.id)
    assert body["email"] == "alice@example.com"
    assert body["firstName"] == "Alice"
    assert body["lastName"] == "Smith"
    assert body["isPlatformAdmin"] is False
    assert {"companyName", "companyUrl", "avatarUrl", "createdAt"} <= body.keys()


def test_patch_me_updates_only_the_sent_fields(client, make_user, db):
    user = make_user("alice@example.com", first_name="Alice", last_name="Smith")

    resp = client.patch(
        "/api/v1/me",
        headers=auth_headers(user),
        json={"firstName": "Alicia", "companyName": "Acme", "companyUrl": "https://acme.test"},
    )

    assert resp.status_code == 200
    assert resp.json()["firstName"] == "Alicia"
    assert resp.json()["lastName"] == "Smith"
    stored = db.get(User, user.id)
    assert (stored.first_name, stored.last_name, stored.company_name, stored.company_url) == (
        "Alicia", "Smith", "Acme", "https://acme.test"
    )


def test_patch_me_cannot_change_email_or_grant_platform_admin(client, make_user, db):
    user = make_user("alice@example.com")

    resp = client.patch(
        "/api/v1/me", headers=auth_headers(user), json={"email": "evil@example.com", "isPlatformAdmin": True}
    )

    assert resp.status_code == 422
    stored = db.get(User, user.id)
    assert stored.email == "alice@example.com"
    assert stored.is_platform_admin is False
