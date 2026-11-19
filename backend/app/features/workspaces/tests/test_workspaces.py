"""Workspace lifecycle: create, list, default, update, delete, transfer ownership."""

from __future__ import annotations

import uuid

from sqlalchemy import select

from app.features.identity.tests.fixtures import auth_headers
from app.features.workspaces.models import Workspace, WorkspaceMember


def _members(db, workspace_id) -> dict[uuid.UUID, str]:
    rows = db.scalars(select(WorkspaceMember).where(WorkspaceMember.workspace_id == workspace_id))
    return {m.user_id: m.role for m in rows}


def test_creating_a_workspace_makes_the_creator_its_owner_and_default(client, make_user, db):
    user = make_user()

    resp = client.post("/api/v1/workspaces", headers=auth_headers(user), json={"name": "  Acme  ", "description": "Team"})

    assert resp.status_code == 201
    body = resp.json()
    assert body["name"] == "Acme"
    assert body["description"] == "Team"
    assert body["role"] == "owner"
    assert body["isDefault"] is True
    workspace_id = uuid.UUID(body["id"])
    assert _members(db, workspace_id) == {user.id: "owner"}
    assert db.get(Workspace, workspace_id).created_by_id == user.id


def test_workspace_name_is_required(client, make_user):
    resp = client.post("/api/v1/workspaces", headers=auth_headers(make_user()), json={"name": "   "})
    assert resp.status_code == 422


def test_list_shows_only_my_workspaces_with_my_role_and_the_default(client, make_user, make_workspace, add_member):
    me, other = make_user(), make_user()
    mine = make_workspace(me, "Mine")
    joined = make_workspace(other, "Joined")
    add_member(joined.id, me, "viewer")
    make_workspace(other, "Not mine")

    resp = client.get("/api/v1/workspaces", headers=auth_headers(me))

    assert resp.status_code == 200
    page = resp.json()
    assert page["total"] == 2
    by_name = {w["name"]: w for w in page["items"]}
    assert by_name.keys() == {"Mine", "Joined"}
    assert by_name["Mine"]["role"] == "owner"
    assert by_name["Joined"]["role"] == "viewer"
    assert [w["name"] for w in page["items"] if w["isDefault"]] == ["Mine"]
    assert by_name["Mine"]["id"] == str(mine.id)


def test_user_without_workspaces_gets_an_empty_list(client, make_user):
    resp = client.get("/api/v1/workspaces", headers=auth_headers(make_user()))
    assert resp.json() == {"items": [], "total": 0, "limit": 0, "offset": 0}


def test_switching_the_default_workspace(client, make_user, make_workspace, add_member):
    me, other = make_user(), make_user()
    make_workspace(me, "Mine")
    joined = make_workspace(other, "Joined")
    add_member(joined.id, me, "member")

    resp = client.put(f"/api/v1/workspaces/{joined.id}/default", headers=auth_headers(me))

    assert resp.status_code == 200
    assert resp.json()["isDefault"] is True
    items = client.get("/api/v1/workspaces", headers=auth_headers(me)).json()["items"]
    assert [w["name"] for w in items if w["isDefault"]] == ["Joined"]


def test_non_member_gets_403_on_every_workspace_route(client, make_user, make_workspace):
    owner, outsider = make_user(), make_user()
    ws = make_workspace(owner)
    headers = auth_headers(outsider)
    base = f"/api/v1/workspaces/{ws.id}"

    responses = [
        client.get(base, headers=headers),
        client.patch(base, headers=headers, json={"name": "Hijacked"}),
        client.delete(base, headers=headers),
        client.put(f"{base}/default", headers=headers),
        client.get(f"{base}/members", headers=headers),
        client.get(f"{base}/invites", headers=headers),
        client.post(f"{base}/invites", headers=headers, json={"email": "x@example.com"}),
        client.get(f"/api/v1/workspaces/{uuid.uuid4()}", headers=headers),
    ]

    assert [r.status_code for r in responses] == [403] * len(responses)
    assert responses[0].json()["error"]["code"] == "forbidden"


def test_member_reads_but_only_admins_update(client, make_user, make_workspace, add_member, db):
    owner, admin, member = make_user(), make_user(), make_user()
    ws = make_workspace(owner, "Acme")
    add_member(ws.id, admin, "admin")
    add_member(ws.id, member, "member")
    url = f"/api/v1/workspaces/{ws.id}"

    assert client.get(url, headers=auth_headers(member)).json()["role"] == "member"
    resp = client.patch(url, headers=auth_headers(member), json={"name": "Nope"})
    assert resp.status_code == 403

    resp = client.patch(url, headers=auth_headers(admin), json={"name": "Acme Corp", "description": "New"})
    assert resp.status_code == 200
    assert resp.json()["name"] == "Acme Corp"
    stored = db.get(Workspace, ws.id)
    assert (stored.name, stored.description) == ("Acme Corp", "New")


def test_only_the_owner_deletes_a_workspace(client, make_user, make_workspace, add_member, db):
    owner, admin = make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, admin, "admin")
    url = f"/api/v1/workspaces/{ws.id}"

    assert client.delete(url, headers=auth_headers(admin)).status_code == 403
    assert client.delete(url, headers=auth_headers(owner)).status_code == 204

    assert db.get(Workspace, ws.id) is None
    assert _members(db, ws.id) == {}


def test_owner_transfers_ownership_to_a_member_and_becomes_admin(client, make_user, make_workspace, add_member, db):
    owner, member = make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, member, "member")
    url = f"/api/v1/workspaces/{ws.id}/transfer-ownership"

    resp = client.post(url, headers=auth_headers(owner), json={"userId": str(member.id)})

    assert resp.status_code == 200
    roles = {m["userId"]: m["role"] for m in resp.json()["items"]}
    assert roles == {str(owner.id): "admin", str(member.id): "owner"}
    assert _members(db, ws.id) == {owner.id: "admin", member.id: "owner"}


def test_transfer_ownership_rules(client, make_user, make_workspace, add_member):
    owner, admin, outsider = make_user(), make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, admin, "admin")
    url = f"/api/v1/workspaces/{ws.id}/transfer-ownership"

    resp = client.post(url, headers=auth_headers(admin), json={"userId": str(admin.id)})
    assert resp.status_code == 403
    resp = client.post(url, headers=auth_headers(owner), json={"userId": str(outsider.id)})
    assert resp.status_code == 422
    resp = client.post(url, headers=auth_headers(owner), json={"userId": str(owner.id)})
    assert resp.status_code == 422
