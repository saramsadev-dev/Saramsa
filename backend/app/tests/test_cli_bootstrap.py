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


def test_set_quota_overrides_and_restores_a_limit_on_the_owners_workspaces(client):
    assert main(["create-admin", "--email", "q@example.com", "--password", "first-pass", "--workspace", "Q"]) == 0
    headers = {"Authorization": f"Bearer {_login(client, 'q@example.com', 'first-pass').json()['accessToken']}"}
    workspace_id = client.get("/api/v1/workspaces", headers=headers).json()["items"][0]["id"]

    def limit() -> int:
        resp = client.get("/api/v1/billing/usage", headers={**headers, "X-Workspace-Id": workspace_id})
        assert resp.status_code == 200, resp.text
        return resp.json()["workItemGeneration"]["limit"]

    default = limit()
    assert main(["set-quota", "--owner-email", "Q@example.com", "--kind", "work_item_generation", "--limit", "0"]) == 0
    assert limit() == 0
    assert main(["set-quota", "--owner-email", "q@example.com", "--kind", "work_item_generation", "--default"]) == 0
    assert limit() == default > 0

    assert main(["set-quota", "--owner-email", "nobody@example.com", "--kind", "analysis", "--limit", "1"]) == 1
