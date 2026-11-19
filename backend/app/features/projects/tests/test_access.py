"""``ProjectAccess`` / ``require_project_role`` and the access helpers other slices use."""

from __future__ import annotations

import uuid
from typing import Annotated

import pytest
from fastapi import APIRouter, Depends
from fastapi.testclient import TestClient

from app.features.identity.tests.fixtures import auth_headers
from app.features.projects import (
    ProjectAccess,
    ProjectContext,
    get_project,
    get_project_role,
    require_project_role,
    user_can_edit,
    user_can_view,
)


@pytest.fixture
def probe_client() -> TestClient:
    from app.main import create_app

    router = APIRouter()

    @router.get("/probe/projects/{project_id}")
    def read(ctx: ProjectAccess):
        return {"id": str(ctx.id), "workspaceId": str(ctx.workspace_id), "role": ctx.role, "userId": str(ctx.user.id)}

    @router.post("/probe/projects/{project_id}/edit")
    def edit(ctx: Annotated[ProjectContext, Depends(require_project_role("editor"))]):
        return {"role": ctx.role}

    app = create_app()
    app.include_router(router)
    return TestClient(app)


@pytest.fixture
def team(make_user, make_workspace, add_member, make_project, add_project_member):
    """A workspace with one project and a user per role."""
    users = {name: make_user() for name in ("owner", "ws_admin", "editor", "viewer", "ws_member", "outsider")}
    ws = make_workspace(users["owner"])
    add_member(ws.id, users["ws_admin"], "admin")
    add_member(ws.id, users["editor"], "viewer")  # a workspace viewer can still be a project editor
    add_member(ws.id, users["viewer"], "member")
    add_member(ws.id, users["ws_member"], "member")
    project = make_project(ws.id, users["owner"])
    add_project_member(project.id, users["editor"], "editor")
    add_project_member(project.id, users["viewer"], "viewer")
    return ws, project, users


def test_project_access_resolves_the_path_project_and_effective_role(probe_client, team):
    ws, project, users = team
    expected = {"owner": "owner", "ws_admin": "admin", "editor": "editor", "viewer": "viewer"}

    for name, role in expected.items():
        resp = probe_client.get(f"/probe/projects/{project.id}", headers=auth_headers(users[name]))
        assert resp.status_code == 200, name
        assert resp.json() == {
            "id": str(project.id),
            "workspaceId": str(ws.id),
            "role": role,
            "userId": str(users[name].id),
        }


def test_project_access_refuses_people_without_a_role(probe_client, team):
    _, project, users = team

    for name in ("ws_member", "outsider"):
        assert probe_client.get(f"/probe/projects/{project.id}", headers=auth_headers(users[name])).status_code == 403
    assert probe_client.get(f"/probe/projects/{project.id}").status_code == 401
    assert probe_client.get(f"/probe/projects/{uuid.uuid4()}", headers=auth_headers(users["owner"])).status_code == 404
    assert probe_client.get("/probe/projects/not-a-uuid", headers=auth_headers(users["owner"])).status_code == 422


def test_require_project_role_enforces_the_minimum(probe_client, team):
    _, project, users = team
    url = f"/probe/projects/{project.id}/edit"

    assert probe_client.post(url, headers=auth_headers(users["viewer"])).status_code == 403
    assert probe_client.post(url, headers=auth_headers(users["editor"])).json() == {"role": "editor"}
    assert probe_client.post(url, headers=auth_headers(users["ws_admin"])).json() == {"role": "admin"}


def test_require_project_role_rejects_unknown_roles():
    with pytest.raises(ValueError):
        require_project_role("superuser")


def test_service_helpers_for_other_slices(team, db):
    ws, project, users = team

    assert get_project(db, project.id).workspace_id == ws.id
    assert get_project(db, uuid.uuid4()) is None
    assert get_project_role(db, project.id, users["ws_admin"].id) == "admin"
    assert get_project_role(db, project.id, users["ws_member"].id) is None
    assert get_project_role(db, uuid.uuid4(), users["owner"].id) is None
    assert user_can_view(db, project.id, users["viewer"].id) is True
    assert user_can_view(db, project.id, users["outsider"].id) is False
    assert user_can_edit(db, project.id, users["viewer"].id) is False
    assert user_can_edit(db, project.id, users["editor"].id) is True
    assert user_can_edit(db, project.id, users["ws_admin"].id) is True
