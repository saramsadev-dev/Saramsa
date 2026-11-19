"""Invites: create (email), list, revoke, public lookup, accept, and invite-only registration."""

from __future__ import annotations

import re
from datetime import timedelta

from sqlalchemy import func, select

from app.core.db import utcnow
from app.features.identity import get_user_by_email
from app.features.identity.tests.fixtures import auth_headers
from app.features.workspaces.models import Workspace, WorkspaceInvite, WorkspaceMember
from app.infrastructure.email import outbox

INVALID_INVITE = "Invalid invitation. Please request a new invite from your workspace admin."


def _invite(client, inviter, workspace_id, email="new@example.com", role="member"):
    return client.post(
        f"/api/v1/workspaces/{workspace_id}/invites", headers=auth_headers(inviter), json={"email": email, "role": role}
    )


def _token_from_last_email() -> str:
    match = re.search(r"/invites/([A-Za-z0-9_\-]+)", outbox[-1].text)
    assert match, outbox[-1].text
    return match.group(1)


def _role_of(db, workspace_id, user_id):
    return db.scalar(
        select(WorkspaceMember.role).where(
            WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == user_id
        )
    )


def test_admin_invites_by_email_and_the_invited_user_accepts_with_that_role(
    client, make_user, make_workspace, db
):
    owner = make_user("owner@example.com", first_name="Olive", last_name="Owner")
    ws = make_workspace(owner, "Acme")

    resp = _invite(client, owner, ws.id, email="  Bob@Example.com ", role="admin")

    assert resp.status_code == 201
    invite = resp.json()
    assert invite["email"] == "bob@example.com"
    assert invite["role"] == "admin"
    assert invite["status"] == "pending"
    assert invite["emailSent"] is True
    assert len(outbox) == 1
    assert outbox[0].to == ["bob@example.com"]
    assert "Olive Owner invited you to Acme" in outbox[0].subject
    token = _token_from_last_email()
    assert invite["inviteUrl"] == f"http://localhost:3000/invites/{token}"
    stored = db.scalars(select(WorkspaceInvite)).one()
    assert stored.token_hash != token

    bob = make_user("bob@example.com")
    resp = client.post(f"/api/v1/invites/{token}/accept", headers=auth_headers(bob))

    assert resp.status_code == 200
    assert resp.json()["id"] == str(ws.id)
    assert resp.json()["role"] == "admin"
    assert resp.json()["isDefault"] is True
    assert _role_of(db, ws.id, bob.id) == "admin"
    db.refresh(stored)
    assert stored.accepted_at is not None
    assert stored.accepted_by_id == bob.id


def test_invite_can_only_be_accepted_by_the_invited_email_and_only_once(client, make_user, make_workspace, db):
    owner = make_user()
    ws = make_workspace(owner)
    _invite(client, owner, ws.id, email="bob@example.com")
    token = _token_from_last_email()
    mallory, bob = make_user("mallory@example.com"), make_user("bob@example.com")

    resp = client.post(f"/api/v1/invites/{token}/accept", headers=auth_headers(mallory))
    assert resp.status_code == 403
    assert _role_of(db, ws.id, mallory.id) is None

    assert client.post(f"/api/v1/invites/{token}/accept", headers=auth_headers(bob)).status_code == 200
    resp = client.post(f"/api/v1/invites/{token}/accept", headers=auth_headers(bob))
    assert resp.status_code == 400
    assert resp.json()["error"]["message"] == "This invite has already been used."


def test_accepting_needs_a_signed_in_user(client, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)
    _invite(client, owner, ws.id)

    assert client.post(f"/api/v1/invites/{_token_from_last_email()}/accept").status_code == 401


def test_expired_invite_is_rejected(client, make_user, make_workspace, db):
    owner = make_user()
    ws = make_workspace(owner)
    _invite(client, owner, ws.id, email="bob@example.com")
    token = _token_from_last_email()
    stored = db.scalars(select(WorkspaceInvite)).one()
    stored.expires_at = utcnow() - timedelta(seconds=1)
    db.commit()
    bob = make_user("bob@example.com")

    accept = client.post(f"/api/v1/invites/{token}/accept", headers=auth_headers(bob))
    lookup = client.get(f"/api/v1/invites/{token}")

    for resp in (accept, lookup):
        assert resp.status_code == 400
        assert resp.json()["error"]["message"] == "This invite has expired."
    assert _role_of(db, ws.id, bob.id) is None


def test_revoked_invite_is_rejected(client, make_user, make_workspace, db):
    owner = make_user()
    ws = make_workspace(owner)
    invite_id = _invite(client, owner, ws.id, email="bob@example.com").json()["id"]
    token = _token_from_last_email()

    resp = client.delete(f"/api/v1/workspaces/{ws.id}/invites/{invite_id}", headers=auth_headers(owner))
    assert resp.status_code == 204
    assert db.get(WorkspaceInvite, invite_id).revoked_at is not None

    bob = make_user("bob@example.com")
    resp = client.post(f"/api/v1/invites/{token}/accept", headers=auth_headers(bob))
    assert resp.status_code == 400
    assert resp.json()["error"]["message"] == "This invite has been revoked."
    assert _role_of(db, ws.id, bob.id) is None

    resp = client.delete(f"/api/v1/workspaces/{ws.id}/invites/{invite_id}", headers=auth_headers(owner))
    assert resp.status_code == 409


def test_only_admins_create_list_and_revoke_invites(client, make_user, make_workspace, add_member):
    owner, admin, member = make_user(), make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, admin, "admin")
    add_member(ws.id, member, "member")
    base = f"/api/v1/workspaces/{ws.id}/invites"

    assert _invite(client, member, ws.id).status_code == 403
    assert client.get(base, headers=auth_headers(member)).status_code == 403
    created = _invite(client, admin, ws.id, email="carol@example.com")
    assert created.status_code == 201
    invite_id = created.json()["id"]
    assert client.delete(f"{base}/{invite_id}", headers=auth_headers(member)).status_code == 403

    page = client.get(base, headers=auth_headers(admin)).json()
    assert page["total"] == 1
    assert page["items"][0]["email"] == "carol@example.com"
    assert "token" not in page["items"][0]
    assert "inviteUrl" not in page["items"][0]


def test_invite_role_must_be_admin_member_or_viewer(client, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)

    assert _invite(client, owner, ws.id, role="owner").status_code == 422
    assert _invite(client, owner, ws.id, role="viewer").status_code == 201
    assert _invite(client, owner, ws.id, email="not-an-email").status_code == 422


def test_inviting_an_existing_member_is_a_conflict(client, make_user, make_workspace, add_member):
    owner, member = make_user(), make_user("member@example.com")
    ws = make_workspace(owner)
    add_member(ws.id, member, "member")

    resp = _invite(client, owner, ws.id, email="MEMBER@example.com")

    assert resp.status_code == 409


def test_reinviting_refreshes_the_pending_invite_instead_of_duplicating_it(client, make_user, make_workspace, db):
    owner = make_user()
    ws = make_workspace(owner)
    first = _invite(client, owner, ws.id, email="bob@example.com", role="viewer").json()
    old_token = _token_from_last_email()
    second = _invite(client, owner, ws.id, email="bob@example.com", role="admin").json()
    new_token = _token_from_last_email()

    assert second["id"] == first["id"]
    assert second["role"] == "admin"
    assert db.scalar(select(func.count()).select_from(WorkspaceInvite)) == 1
    assert client.get(f"/api/v1/invites/{old_token}").status_code == 404
    assert client.get(f"/api/v1/invites/{new_token}").json()["role"] == "admin"


def test_public_lookup_shows_the_workspace_but_not_its_members(client, make_user, make_workspace):
    owner = make_user("owner@example.com")
    ws = make_workspace(owner, "Acme")
    _invite(client, owner, ws.id, email="bob@example.com")
    token = _token_from_last_email()

    resp = client.get(f"/api/v1/invites/{token}")

    assert resp.status_code == 200
    body = resp.json()
    assert body["email"] == "bob@example.com"
    assert body["role"] == "member"
    assert body["workspace"] == {"id": str(ws.id), "name": "Acme"}
    assert "owner@example.com" not in resp.text
    assert client.get("/api/v1/invites/not-a-real-token").status_code == 404


# --- Registration is invite-only -------------------------------------------------


def _register(client, token, email="bob@example.com", **extra):
    body = {"email": email, "password": "bob-secret-1", "firstName": "Bob", "lastName": "B", **extra}
    return client.post(f"/api/v1/invites/{token}/register", json=body)


def _user_count(db, email):
    return 0 if get_user_by_email(db, email) is None else 1


def test_registering_through_an_invite_creates_the_account_and_membership(client, make_user, make_workspace, db):
    owner = make_user()
    ws = make_workspace(owner, "Acme")
    _invite(client, owner, ws.id, email="bob@example.com", role="viewer")
    token = _token_from_last_email()
    workspaces_before = db.scalar(select(func.count()).select_from(Workspace))

    resp = _register(client, token, email="Bob@Example.com", isPlatformAdmin=True)

    assert resp.status_code == 201
    body = resp.json()
    assert body["accessToken"] and body["refreshToken"]
    assert body["user"]["email"] == "bob@example.com"
    assert body["user"]["isPlatformAdmin"] is False
    bob = get_user_by_email(db, "bob@example.com")
    assert bob.first_name == "Bob"
    assert bob.is_platform_admin is False
    assert _role_of(db, ws.id, bob.id) == "viewer"
    assert db.scalar(select(func.count()).select_from(Workspace)) == workspaces_before

    listed = client.get("/api/v1/workspaces", headers={"Authorization": f"Bearer {body['accessToken']}"}).json()
    assert [(w["name"], w["isDefault"]) for w in listed["items"]] == [("Acme", True)]
    login = client.post("/api/v1/auth/login", json={"email": "bob@example.com", "password": "bob-secret-1"})
    assert login.status_code == 200


def test_registration_without_a_valid_invite_is_refused_with_one_generic_message(client, make_user, make_workspace, db):
    owner = make_user()
    ws = make_workspace(owner)
    make_user("taken@example.com")
    _invite(client, owner, ws.id, email="bob@example.com")
    token = _token_from_last_email()

    responses = [
        _register(client, "not-a-real-token"),
        _register(client, token, email="someone-else@example.com"),
    ]
    _invite(client, owner, ws.id, email="taken@example.com")
    responses.append(_register(client, _token_from_last_email(), email="taken@example.com"))

    for resp in responses:
        assert resp.status_code == 400
        assert resp.json()["error"] == {"code": "invalid_invite", "message": INVALID_INVITE, "details": {}}
    assert _user_count(db, "bob@example.com") == 0
    assert _user_count(db, "someone-else@example.com") == 0
    assert client.post("/api/v1/auth/register", json={"email": "x@example.com", "password": "x" * 10}).status_code == 404


def test_registration_with_a_revoked_invite_creates_nothing(client, make_user, make_workspace, db):
    owner = make_user()
    ws = make_workspace(owner)
    invite_id = _invite(client, owner, ws.id, email="bob@example.com").json()["id"]
    token = _token_from_last_email()
    client.delete(f"/api/v1/workspaces/{ws.id}/invites/{invite_id}", headers=auth_headers(owner))

    resp = _register(client, token)

    assert resp.status_code == 400
    assert _user_count(db, "bob@example.com") == 0
    members = db.scalar(select(func.count()).select_from(WorkspaceMember).where(WorkspaceMember.workspace_id == ws.id))
    assert members == 1


def test_registration_enforces_the_password_length(client, make_user, make_workspace, db):
    owner = make_user()
    ws = make_workspace(owner)
    _invite(client, owner, ws.id, email="bob@example.com")

    resp = client.post(
        f"/api/v1/invites/{_token_from_last_email()}/register", json={"email": "bob@example.com", "password": "123"}
    )

    assert resp.status_code == 422
    assert _user_count(db, "bob@example.com") == 0
