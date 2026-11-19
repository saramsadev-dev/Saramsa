"""``python -m app.cli create-admin``: the first account on a fresh database."""

from __future__ import annotations

from sqlalchemy import func, select

from app.cli import main


def _login(client, email: str, password: str):
    return client.post("/api/v1/auth/login", json={"email": email, "password": password})


def test_create_admin_makes_a_platform_admin_who_owns_a_workspace(client):
    code = main([
        "create-admin", "--email", "Founder@Example.com", "--password", "s3cret-pass",
        "--workspace", "Acme", "--first-name", "Ada", "--last-name", "Lovelace",
    ])
    assert code == 0

    resp = _login(client, "founder@example.com", "s3cret-pass")
    assert resp.status_code == 200
    body = resp.json()
    assert body["user"]["isPlatformAdmin"] is True
    assert body["user"]["firstName"] == "Ada"

    headers = {"Authorization": f"Bearer {body['accessToken']}"}
    workspaces = client.get("/api/v1/workspaces", headers=headers).json()["items"]
    assert [(w["name"], w["role"], w["isDefault"]) for w in workspaces] == [("Acme", "owner", True)]


def test_create_admin_refuses_an_existing_email_and_creates_nothing(client, db):
    from app.features.workspaces.models import Workspace

    assert main(["create-admin", "--email", "a@example.com", "--password", "first-pass", "--workspace", "One"]) == 0
    assert main(["create-admin", "--email", "a@example.com", "--password", "other-pass", "--workspace", "Two"]) == 1

    assert db.scalar(select(func.count()).select_from(Workspace)) == 1
    assert _login(client, "a@example.com", "first-pass").status_code == 200
    assert _login(client, "a@example.com", "other-pass").status_code == 401
