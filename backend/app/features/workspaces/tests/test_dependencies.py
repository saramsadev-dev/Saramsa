"""``CurrentWorkspace`` and ``require_workspace_role``: the dependencies other slices use."""

from __future__ import annotations

import uuid
from typing import Annotated

import pytest
from fastapi import APIRouter, Depends
from fastapi.testclient import TestClient

from app.features.identity.tests.fixtures import auth_headers
from app.features.workspaces import CurrentWorkspace, WorkspaceContext, require_workspace_role
from app.features.workspaces.tests.fixtures import workspace_headers


@pytest.fixture
def probe_client() -> TestClient:
    from app.main import create_app

    router = APIRouter()

    @router.get("/probe/workspace")
    def read(ctx: CurrentWorkspace):
        return {"id": str(ctx.id), "name": ctx.name, "role": ctx.role, "userId": str(ctx.user.id)}

    @router.post("/probe/admin-only")
    def admin_only(ctx: Annotated[WorkspaceContext, Depends(require_workspace_role("owner", "admin"))]):
        return {"role": ctx.role}

    app = create_app()
    app.include_router(router)
    return TestClient(app)


def test_current_workspace_comes_from_the_header_for_a_member(probe_client, make_user, make_workspace, add_member):
    owner, viewer = make_user(), make_user()
    ws = make_workspace(owner, "Acme")
    add_member(ws.id, viewer, "viewer")

    resp = probe_client.get("/probe/workspace", headers=workspace_headers(viewer, ws.id))

    assert resp.status_code == 200
    assert resp.json() == {"id": str(ws.id), "name": "Acme", "role": "viewer", "userId": str(viewer.id)}


def test_current_workspace_rejects_missing_bad_or_foreign_workspaces(probe_client, make_user, make_workspace):
    owner, outsider = make_user(), make_user()
    ws = make_workspace(owner)

    assert probe_client.get("/probe/workspace").status_code == 401
    missing = probe_client.get("/probe/workspace", headers=auth_headers(owner))
    assert missing.status_code == 422
    malformed = probe_client.get("/probe/workspace", headers={**auth_headers(owner), "X-Workspace-Id": "nope"})
    assert malformed.status_code == 422
    foreign = probe_client.get("/probe/workspace", headers=workspace_headers(outsider, ws.id))
    assert foreign.status_code == 403
    unknown = probe_client.get("/probe/workspace", headers=workspace_headers(owner, uuid.uuid4()))
    assert unknown.status_code == 403


def test_require_workspace_role_allows_only_the_listed_roles(probe_client, make_user, make_workspace, add_member):
    owner, admin, member = make_user(), make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, admin, "admin")
    add_member(ws.id, member, "member")

    assert probe_client.post("/probe/admin-only", headers=workspace_headers(owner, ws.id)).json() == {"role": "owner"}
    assert probe_client.post("/probe/admin-only", headers=workspace_headers(admin, ws.id)).status_code == 200
    resp = probe_client.post("/probe/admin-only", headers=workspace_headers(member, ws.id))
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "forbidden"
