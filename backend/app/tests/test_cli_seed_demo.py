"""``python -m app.cli seed-demo``: anonymised demo data for an empty staging database."""

from __future__ import annotations

from sqlalchemy import func, select

from app.cli import DEMO_EMAIL, DEMO_FEEDBACK, main
from app.core.config import get_settings


def _login(client, email: str, password: str):
    return client.post("/api/v1/auth/login", json={"email": email, "password": password})


def test_seed_demo_creates_a_demo_user_workspace_project_and_synthetic_feedback(client):
    assert main(["seed-demo", "--password", "demo-pass-123"]) == 0

    body = _login(client, DEMO_EMAIL, "demo-pass-123").json()
    assert body["user"]["isPlatformAdmin"] is False
    headers = {"Authorization": f"Bearer {body['accessToken']}"}
    [workspace] = client.get("/api/v1/workspaces", headers=headers).json()["items"]
    assert workspace["name"] == "Demo workspace"
    headers["X-Workspace-Id"] = workspace["id"]
    projects = client.get("/api/v1/projects", headers=headers).json()["items"]
    assert [p["name"] for p in projects] == ["Demo project"]
    datasets = client.get(f"/api/v1/projects/{projects[0]['id']}/feedback-datasets", headers=headers).json()["items"]
    assert [(d["name"], d["itemCount"]) for d in datasets] == [("Demo feedback (synthetic)", len(DEMO_FEEDBACK))]


def test_seed_demo_is_idempotent(client, db):
    from app.features.feedback.models import FeedbackItem
    from app.features.workspaces.models import Workspace

    assert main(["seed-demo", "--password", "demo-pass-123"]) == 0
    assert main(["seed-demo", "--password", "other-pass-456"]) == 0
    assert db.scalar(select(func.count()).select_from(Workspace)) == 1
    assert db.scalar(select(func.count()).select_from(FeedbackItem)) == len(DEMO_FEEDBACK)
    assert _login(client, DEMO_EMAIL, "demo-pass-123").status_code == 200


def test_seed_demo_needs_a_password(monkeypatch, db):
    from app.features.workspaces.models import Workspace

    monkeypatch.delenv("DEMO_PASSWORD", raising=False)
    assert main(["seed-demo"]) == 1
    assert db.scalar(select(func.count()).select_from(Workspace)) == 0


def test_seed_demo_reads_the_password_from_the_environment(client, monkeypatch):
    monkeypatch.setenv("DEMO_PASSWORD", "env-pass-789")
    assert main(["seed-demo", "--email", "Staging-Demo@Saramsa.example"]) == 0
    assert _login(client, "staging-demo@saramsa.example", "env-pass-789").status_code == 200


def test_seed_demo_is_refused_in_production(monkeypatch, db):
    from app.features.workspaces.models import Workspace

    monkeypatch.setattr(get_settings(), "environment", "production")
    assert main(["seed-demo", "--password", "demo-pass-123"]) == 1
    assert db.scalar(select(func.count()).select_from(Workspace)) == 0


def test_seed_demo_is_allowed_in_staging(monkeypatch, client):
    monkeypatch.setattr(get_settings(), "environment", "staging")
    assert main(["seed-demo", "--password", "demo-pass-123"]) == 0
