"""Project members: list, grant or change a role, remove."""

from __future__ import annotations

import uuid

from sqlalchemy import select

from app.features.identity.tests.fixtures import auth_headers
from app.features.projects.models import ProjectMember


def _roles(db, project_id) -> dict[uuid.UUID, str]:
    rows = db.scalars(select(ProjectMember).where(ProjectMember.project_id == project_id))
    return {m.user_id: m.role for m in rows}


def test_any_project_member_lists_members_owner_first(
    client, make_user, make_workspace, add_member, make_project, add_project_member
):
    owner = make_user("owner@example.com", first_name="Olive")
    viewer = make_user("viewer@example.com")
    ws = make_workspace(owner)
    add_member(ws.id, viewer)
    project = make_project(ws.id, owner)
    add_project_member(project.id, viewer, "viewer")

    resp = client.get(f"/api/v1/projects/{project.id}/members", headers=auth_headers(viewer))

    assert resp.status_code == 200
    page = resp.json()
    assert page["total"] == 2
    assert page["items"][0] == {
        "userId": str(owner.id),
        "email": "owner@example.com",
        "firstName": "Olive",
        "lastName": "User",
        "role": "owner",
        "addedAt": page["items"][0]["addedAt"],
    }
    assert [m["role"] for m in page["items"]] == ["owner", "viewer"]


def test_project_admin_grants_and_changes_a_role(client, make_user, make_workspace, add_member, make_project, db):
    owner, member = make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, member, "viewer")
    project = make_project(ws.id, owner)
    url = f"/api/v1/projects/{project.id}/members/{member.id}"

    resp = client.put(url, headers=auth_headers(owner), json={"role": "editor"})
    assert resp.status_code == 200
    assert resp.json()["role"] == "editor"
    assert resp.json()["email"] == member.email
    assert _roles(db, project.id)[member.id] == "editor"

    resp = client.put(url, headers=auth_headers(owner), json={"role": "admin"})
    assert resp.status_code == 200
    db.expire_all()
    assert _roles(db, project.id)[member.id] == "admin"


def test_roles_can_only_go_to_workspace_members(client, make_user, make_workspace, make_project, db):
    owner, outsider = make_user(), make_user()
    ws = make_workspace(owner)
    project = make_project(ws.id, owner)

    resp = client.put(f"/api/v1/projects/{project.id}/members/{outsider.id}", headers=auth_headers(owner), json={"role": "viewer"})

    assert resp.status_code == 422
    assert "workspace" in resp.json()["error"]["message"].lower()
    assert outsider.id not in _roles(db, project.id)


def test_the_owner_role_cannot_be_granted_changed_or_removed(client, make_user, make_workspace, add_member, make_project, db):
    owner, admin = make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, admin, "admin")
    project = make_project(ws.id, owner)
    base = f"/api/v1/projects/{project.id}/members"

    assert client.put(f"{base}/{admin.id}", headers=auth_headers(owner), json={"role": "owner"}).status_code == 422
    assert client.put(f"{base}/{owner.id}", headers=auth_headers(admin), json={"role": "viewer"}).status_code == 409
    assert client.delete(f"{base}/{owner.id}", headers=auth_headers(admin)).status_code == 409
    assert _roles(db, project.id) == {owner.id: "owner"}


def test_editors_cannot_manage_members(client, make_user, make_workspace, add_member, make_project, add_project_member, db):
    owner, editor, other = make_user(), make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, editor)
    add_member(ws.id, other)
    project = make_project(ws.id, owner)
    add_project_member(project.id, editor, "editor")
    add_project_member(project.id, other, "viewer")
    base = f"/api/v1/projects/{project.id}/members"

    assert client.put(f"{base}/{other.id}", headers=auth_headers(editor), json={"role": "admin"}).status_code == 403
    assert client.delete(f"{base}/{other.id}", headers=auth_headers(editor)).status_code == 403
    assert _roles(db, project.id)[other.id] == "viewer"


def test_workspace_admin_manages_members_without_a_project_role(
    client, make_user, make_workspace, add_member, make_project, add_project_member, db
):
    owner, ws_admin, member = make_user(), make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, ws_admin, "admin")
    add_member(ws.id, member)
    project = make_project(ws.id, owner)
    add_project_member(project.id, member, "viewer")

    resp = client.delete(f"/api/v1/projects/{project.id}/members/{member.id}", headers=auth_headers(ws_admin))

    assert resp.status_code == 204
    assert member.id not in _roles(db, project.id)


def test_removing_someone_without_a_role_is_404(client, make_user, make_workspace, add_member, make_project):
    owner, member = make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, member)
    project = make_project(ws.id, owner)

    resp = client.delete(f"/api/v1/projects/{project.id}/members/{member.id}", headers=auth_headers(owner))

    assert resp.status_code == 404
