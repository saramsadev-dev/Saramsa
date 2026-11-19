"""Prompt templates, overrides (workspace > platform > default) and the platform-admin endpoints."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.features.identity.tests.fixtures import auth_headers
from app.features.prompts import PROMPT_KEYS, default_prompt, resolve_prompt
from app.features.prompts.models import PromptOverride


def _admin(make_user):
    return make_user(is_platform_admin=True)


def _set(client, admin, key, content, workspace_id=None):
    body = {"content": content, "workspaceId": str(workspace_id) if workspace_id else None}
    return client.put(f"/api/v1/admin/prompts/{key}", headers=auth_headers(admin), json=body)


# --- Templates --------------------------------------------------------------------


def test_every_key_has_a_default_template():
    assert set(PROMPT_KEYS) == {"classification", "sentiment", "sentiment_confidence", "work_items", "narration", "clarification"}
    for key in PROMPT_KEYS:
        assert default_prompt(key).strip()
    assert "{aspects}" in default_prompt("sentiment") and "{comments}" in default_prompt("sentiment")
    assert "{narration_input}" in default_prompt("narration")
    assert "{max_features}" in default_prompt("classification")
    # The locked output schema is embedded in the confidence-aware prompt.
    assert '"comment_id": number (required, 0-based index)' in default_prompt("sentiment_confidence")


# --- Resolution -------------------------------------------------------------------


def test_resolve_falls_back_to_the_default(db):
    assert resolve_prompt(db, "sentiment") == default_prompt("sentiment")
    assert resolve_prompt(db, "sentiment", workspace_id=uuid.uuid4()) == default_prompt("sentiment")


def test_workspace_override_beats_platform_override_beats_default(client, make_user, make_workspace, db):
    admin = _admin(make_user)
    ws, other_ws = make_workspace(make_user(), "A"), make_workspace(make_user(), "B")

    assert _set(client, admin, "narration", "PLATFORM {narration_input}").status_code == 200
    assert resolve_prompt(db, "narration", workspace_id=ws.id) == "PLATFORM {narration_input}"

    assert _set(client, admin, "narration", "WORKSPACE {narration_input}", ws.id).status_code == 200
    assert resolve_prompt(db, "narration", workspace_id=ws.id) == "WORKSPACE {narration_input}"
    assert resolve_prompt(db, "narration", workspace_id=other_ws.id) == "PLATFORM {narration_input}"
    assert resolve_prompt(db, "narration") == "PLATFORM {narration_input}"
    assert resolve_prompt(db, "sentiment", workspace_id=ws.id) == default_prompt("sentiment")


def test_project_id_resolves_through_the_projects_workspace(client, make_user, make_workspace, make_project, db):
    admin, owner = _admin(make_user), make_user()
    ws = make_workspace(owner)
    project = make_project(ws.id, owner)
    _set(client, admin, "work_items", "TENANT", ws.id)

    assert resolve_prompt(db, "work_items", project_id=project.id) == "TENANT"
    assert resolve_prompt(db, "work_items", project_id=uuid.uuid4()) == default_prompt("work_items")


def test_resolve_rejects_unknown_keys(db):
    with pytest.raises(ValueError):
        resolve_prompt(db, "deep_analysis")


# --- Admin endpoints --------------------------------------------------------------


def test_admin_lists_every_key_with_defaults_and_overrides(client, make_user, make_workspace):
    admin = _admin(make_user)
    ws = make_workspace(make_user())
    _set(client, admin, "sentiment", "PLATFORM")
    _set(client, admin, "sentiment", "TENANT", ws.id)

    platform_view = client.get("/api/v1/admin/prompts", headers=auth_headers(admin)).json()
    tenant_view = client.get(f"/api/v1/admin/prompts?workspaceId={ws.id}", headers=auth_headers(admin)).json()

    assert [p["key"] for p in platform_view["items"]] == list(PROMPT_KEYS)
    sentiment = platform_view["items"][0]
    assert sentiment["defaultContent"] == default_prompt("sentiment")
    assert sentiment["platformOverride"]["content"] == "PLATFORM"
    assert sentiment["platformOverride"]["updatedById"] == str(admin.id)
    assert sentiment["workspaceOverride"] is None
    assert tenant_view["items"][0]["workspaceOverride"]["content"] == "TENANT"
    assert tenant_view["items"][0]["workspaceOverride"]["workspaceId"] == str(ws.id)
    assert tenant_view["items"][1]["workspaceOverride"] is None


def test_saving_again_replaces_the_override(client, make_user, db):
    admin = _admin(make_user)

    _set(client, admin, "clarification", "  first  ")
    resp = _set(client, admin, "clarification", "second")

    assert resp.status_code == 200
    assert resp.json()["content"] == "second"
    rows = db.scalars(select(PromptOverride).where(PromptOverride.key == "clarification")).all()
    assert [(r.content, r.workspace_id) for r in rows] == [("second", None)]


def test_override_content_must_not_be_blank_and_key_must_exist(client, make_user):
    admin = _admin(make_user)

    assert _set(client, admin, "sentiment", "   ").status_code == 422
    assert _set(client, admin, "deep_analysis", "x").status_code == 422


def test_override_for_an_unknown_workspace_is_404(client, make_user, db):
    resp = _set(client, _admin(make_user), "sentiment", "x", uuid.uuid4())

    assert resp.status_code == 404
    assert db.scalars(select(PromptOverride)).first() is None


def test_deleting_an_override_restores_the_next_level(client, make_user, make_workspace, db):
    admin = _admin(make_user)
    ws = make_workspace(make_user())
    _set(client, admin, "sentiment", "PLATFORM")
    _set(client, admin, "sentiment", "TENANT", ws.id)

    resp = client.delete(f"/api/v1/admin/prompts/sentiment?workspaceId={ws.id}", headers=auth_headers(admin))
    assert resp.status_code == 204
    assert resolve_prompt(db, "sentiment", workspace_id=ws.id) == "PLATFORM"

    resp = client.delete("/api/v1/admin/prompts/sentiment", headers=auth_headers(admin))
    assert resp.status_code == 204
    assert resolve_prompt(db, "sentiment", workspace_id=ws.id) == default_prompt("sentiment")

    resp = client.delete("/api/v1/admin/prompts/sentiment", headers=auth_headers(admin))
    assert resp.status_code == 404


def test_deleting_a_workspace_deletes_its_overrides(client, make_user, make_workspace, db):
    admin, owner = _admin(make_user), make_user()
    ws = make_workspace(owner)
    _set(client, admin, "sentiment", "TENANT", ws.id)

    client.delete(f"/api/v1/workspaces/{ws.id}", headers=auth_headers(owner))

    assert db.scalars(select(PromptOverride)).first() is None


def test_admin_endpoints_reject_non_admins(client, make_user, make_workspace, db):
    owner = make_user()
    ws = make_workspace(owner)
    headers = auth_headers(owner)

    assert client.get("/api/v1/admin/prompts").status_code == 401
    assert client.get("/api/v1/admin/prompts", headers=headers).status_code == 403
    resp = client.put("/api/v1/admin/prompts/sentiment", headers=headers, json={"content": "x", "workspaceId": str(ws.id)})
    assert resp.status_code == 403
    assert client.delete("/api/v1/admin/prompts/sentiment", headers=headers).status_code == 403
    assert db.scalars(select(PromptOverride)).first() is None
