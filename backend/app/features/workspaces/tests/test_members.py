"""Workspace members: list, change role, remove, leave."""

from __future__ import annotations

from sqlalchemy import select

from app.features.identity.tests.fixtures import auth_headers
from app.features.workspaces.models import WorkspaceMember


def _roles(db, workspace_id) -> dict:
    rows = db.scalars(select(WorkspaceMember).where(WorkspaceMember.workspace_id == workspace_id))
    return {m.user_id: m.role for m in rows}


def test_any_member_lists_members_with_their_profile(client, make_user, make_workspace, add_member):
    owner = make_user("owner@example.com", first_name="Olive")
    viewer = make_user("viewer@example.com")
    ws = make_workspace(owner)
    add_member(ws.id, viewer, "viewer")

    resp = client.get(f"/api/v1/workspaces/{ws.id}/members", headers=auth_headers(viewer))

    assert resp.status_code == 200
    page = resp.json()
    assert page["total"] == 2
    first = page["items"][0]
    assert first["userId"] == str(owner.id)
    assert first["email"] == "owner@example.com"
    assert first["firstName"] == "Olive"
    assert first["role"] == "owner"
    assert [m["role"] for m in page["items"]] == ["owner", "viewer"]


def test_admin_changes_a_members_role(client, make_user, make_workspace, add_member, db):
    owner, admin, member = make_user(), make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, admin, "admin")
    add_member(ws.id, member, "member")

    resp = client.patch(
        f"/api/v1/workspaces/{ws.id}/members/{member.id}", headers=auth_headers(admin), json={"role": "admin"}
    )

    assert resp.status_code == 200
    assert resp.json()["role"] == "admin"
    assert _roles(db, ws.id)[member.id] == "admin"


def test_role_changes_cannot_touch_ownership(client, make_user, make_workspace, add_member, db):
    owner, admin, member = make_user(), make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, admin, "admin")
    add_member(ws.id, member, "member")
    base = f"/api/v1/workspaces/{ws.id}/members"

    resp = client.patch(f"{base}/{member.id}", headers=auth_headers(admin), json={"role": "owner"})
    assert resp.status_code == 422
    resp = client.patch(f"{base}/{owner.id}", headers=auth_headers(admin), json={"role": "member"})
    assert resp.status_code == 409
    resp = client.patch(f"{base}/{admin.id}", headers=auth_headers(member), json={"role": "viewer"})
    assert resp.status_code == 403
    assert _roles(db, ws.id) == {owner.id: "owner", admin.id: "admin", member.id: "member"}


def test_admin_removes_a_member(client, make_user, make_workspace, add_member, db):
    owner, admin, member = make_user(), make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, admin, "admin")
    add_member(ws.id, member, "member")

    resp = client.delete(f"/api/v1/workspaces/{ws.id}/members/{member.id}", headers=auth_headers(admin))

    assert resp.status_code == 204
    assert member.id not in _roles(db, ws.id)
    assert client.get(f"/api/v1/workspaces/{ws.id}", headers=auth_headers(member)).status_code == 403


def test_members_and_viewers_cannot_remove_others(client, make_user, make_workspace, add_member, db):
    owner, member, viewer = make_user(), make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, member, "member")
    add_member(ws.id, viewer, "viewer")

    resp = client.delete(f"/api/v1/workspaces/{ws.id}/members/{viewer.id}", headers=auth_headers(member))

    assert resp.status_code == 403
    assert viewer.id in _roles(db, ws.id)


def test_the_owner_cannot_be_removed_or_leave(client, make_user, make_workspace, add_member, db):
    owner, admin = make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, admin, "admin")
    url = f"/api/v1/workspaces/{ws.id}/members/{owner.id}"

    by_admin = client.delete(url, headers=auth_headers(admin))
    by_self = client.delete(url, headers=auth_headers(owner))

    assert by_admin.status_code == 409
    assert by_self.status_code == 409
    assert "transfer ownership" in by_self.json()["error"]["message"].lower()
    assert _roles(db, ws.id)[owner.id] == "owner"


def test_a_member_can_leave_a_workspace(client, make_user, make_workspace, add_member, db):
    owner, member = make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, member, "member")

    resp = client.delete(f"/api/v1/workspaces/{ws.id}/members/{member.id}", headers=auth_headers(member))

    assert resp.status_code == 204
    assert member.id not in _roles(db, ws.id)


def test_removing_someone_who_is_not_a_member_is_404(client, make_user, make_workspace):
    owner, stranger = make_user(), make_user()
    ws = make_workspace(owner)

    resp = client.delete(f"/api/v1/workspaces/{ws.id}/members/{stranger.id}", headers=auth_headers(owner))

    assert resp.status_code == 404
