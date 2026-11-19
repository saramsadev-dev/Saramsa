"""Workspaces, their members and invitations.

Every member has one role: owner > admin > member > viewer. Exactly one owner per
workspace; ownership moves only by transfer. Admins manage the workspace, its
members and invites; only the owner deletes the workspace or transfers it.
Joining a workspace is by invitation only, and so is creating an account.
"""

from __future__ import annotations

import hashlib
import logging
import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import utcnow
from app.core.errors import AppError, Conflict, Forbidden, NotFound, ValidationFailed
from app.features.identity import (
    AuthTokens,
    NewUser,
    User,
    create_user,
    get_user_by_email,
    get_users_by_ids,
    issue_auth_tokens,
)
from app.features.workspaces import repository as repo
from app.features.workspaces.models import ROLES, Workspace, WorkspaceInvite, WorkspaceMember
from app.features.workspaces.schemas import (
    InviteCreated,
    InviteOut,
    InvitePreview,
    InviteWorkspace,
    MemberOut,
    WorkspaceOut,
    WorkspaceUpdate,
)
from app.infrastructure.email import send_email

logger = logging.getLogger(__name__)

INVITE_LIFETIME = timedelta(days=7)
INVALID_INVITE_MESSAGE = "Invalid invitation. Please request a new invite from your workspace admin."
_RANK = {role: len(ROLES) - i for i, role in enumerate(ROLES)}


class InvalidInvite(AppError):
    status_code, code, default_message = 400, "invalid_invite", INVALID_INVITE_MESSAGE


@dataclass(frozen=True)
class WorkspaceContext:
    """The workspace a request acts on, and the signed-in user's role in it."""

    id: uuid.UUID
    name: str
    role: str
    user: User

    def has_role(self, minimum: str) -> bool:
        return _RANK[self.role] >= _RANK[minimum]


#: ``hook(session, workspace_id)``, run inside the delete transaction before the workspace row goes.
WorkspaceDeleteHook = Callable[[Session, uuid.UUID], None]
_delete_hooks: list[WorkspaceDeleteHook] = []


def on_workspace_delete(hook: WorkspaceDeleteHook) -> WorkspaceDeleteHook:
    """Register cleanup that slices depending on workspaces need before a workspace is deleted
    (e.g. billing cancels the Stripe subscription). Raising aborts the delete."""
    if hook not in _delete_hooks:
        _delete_hooks.append(hook)
    return hook


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _require(ctx: WorkspaceContext, minimum: str, action: str) -> None:
    if not ctx.has_role(minimum):
        raise Forbidden(f"Only workspace {minimum}s can {action}")


def _workspace_out(workspace: Workspace, member: WorkspaceMember, is_default: bool) -> WorkspaceOut:
    return WorkspaceOut(
        id=workspace.id,
        name=workspace.name,
        description=workspace.description,
        role=member.role,
        is_default=is_default,
        created_at=workspace.created_at,
    )


def _make_default(session: Session, member: WorkspaceMember) -> None:
    repo.clear_default(session, member.user_id)
    member.is_default = True


# --- Membership lookups (also used by other slices) ------------------------------


def get_member_role(session: Session, workspace_id: uuid.UUID, user_id: uuid.UUID) -> str | None:
    member = repo.get_membership(session, workspace_id, user_id)
    return member.role if member else None


def is_member(session: Session, workspace_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    return get_member_role(session, workspace_id, user_id) is not None


def resolve_workspace(session: Session, user: User, workspace_id: uuid.UUID) -> WorkspaceContext:
    """The user's view of a workspace. Unknown workspaces and non-members get the same 403."""
    found = repo.get_workspace_with_membership(session, workspace_id, user.id)
    if found is None:
        raise Forbidden("You are not a member of this workspace")
    workspace, member = found
    return WorkspaceContext(id=workspace.id, name=workspace.name, role=member.role, user=user)


# --- Workspaces ------------------------------------------------------------------


def list_workspaces(session: Session, user: User) -> list[WorkspaceOut]:
    """The user's workspaces; ``is_default`` marks the one to open (the earliest joined if none is chosen)."""
    rows = repo.list_workspaces_for_user(session, user.id)
    default_id = next((w.id for w, m in rows if m.is_default), rows[0][0].id if rows else None)
    return [_workspace_out(w, m, w.id == default_id) for w, m in rows]


def get_workspace(session: Session, ctx: WorkspaceContext) -> WorkspaceOut:
    return next(w for w in list_workspaces(session, ctx.user) if w.id == ctx.id)


def create_workspace(session: Session, user: User, *, name: str, description: str = "") -> WorkspaceOut:
    """Create a workspace owned by ``user``; it becomes their default."""
    workspace = Workspace(name=name.strip(), description=description.strip(), created_by_id=user.id)
    repo.add(session, workspace)
    member = WorkspaceMember(workspace_id=workspace.id, user_id=user.id, role="owner")
    _make_default(session, member)
    repo.add(session, member)
    session.commit()
    return _workspace_out(workspace, member, True)


def update_workspace(session: Session, ctx: WorkspaceContext, changes: WorkspaceUpdate) -> WorkspaceOut:
    _require(ctx, "admin", "update the workspace")
    workspace = repo.get_workspace(session, ctx.id)
    if changes.name is not None:
        workspace.name = changes.name
    if changes.description is not None:
        workspace.description = changes.description.strip()
    session.commit()
    return get_workspace(session, ctx)


def delete_workspace(session: Session, ctx: WorkspaceContext) -> None:
    """Hard-delete the workspace; database cascades remove everything that belongs to it."""
    _require(ctx, "owner", "delete the workspace")
    for hook in _delete_hooks:
        hook(session, ctx.id)
    session.delete(repo.get_workspace(session, ctx.id))
    session.commit()


def set_default_workspace(session: Session, ctx: WorkspaceContext) -> WorkspaceOut:
    member = repo.get_membership(session, ctx.id, ctx.user.id)
    _make_default(session, member)
    session.commit()
    return get_workspace(session, ctx)


def transfer_ownership(session: Session, ctx: WorkspaceContext, new_owner_id: uuid.UUID) -> list[MemberOut]:
    """Hand the owner role to another member; the previous owner becomes an admin."""
    _require(ctx, "owner", "transfer ownership")
    if new_owner_id == ctx.user.id:
        raise ValidationFailed("You already own this workspace")
    target = repo.get_membership(session, ctx.id, new_owner_id, for_update=True)
    if target is None:
        raise ValidationFailed("The new owner must already be a member of this workspace")
    current = repo.get_membership(session, ctx.id, ctx.user.id, for_update=True)
    current.role = "admin"
    target.role = "owner"
    session.commit()
    return list_members(session, ctx)


# --- Members ---------------------------------------------------------------------


def list_members(session: Session, ctx: WorkspaceContext) -> list[MemberOut]:
    members = repo.list_members(session, ctx.id)
    users = get_users_by_ids(session, (m.user_id for m in members))
    return [
        MemberOut(
            user_id=m.user_id,
            email=users[m.user_id].email,
            first_name=users[m.user_id].first_name,
            last_name=users[m.user_id].last_name,
            role=m.role,
            joined_at=m.created_at,
        )
        for m in members
        if m.user_id in users
    ]


def change_member_role(session: Session, ctx: WorkspaceContext, user_id: uuid.UUID, role: str) -> MemberOut:
    _require(ctx, "admin", "manage members")
    member = repo.get_membership(session, ctx.id, user_id, for_update=True)
    if member is None:
        raise NotFound("Member not found")
    if member.role == "owner":
        raise Conflict("The owner's role cannot be changed; transfer ownership instead")
    member.role = role
    session.commit()
    return next(m for m in list_members(session, ctx) if m.user_id == user_id)


def remove_member(session: Session, ctx: WorkspaceContext, user_id: uuid.UUID) -> None:
    """Admins remove others; any non-owner may remove themselves (leave)."""
    if user_id != ctx.user.id:
        _require(ctx, "admin", "manage members")
    member = repo.get_membership(session, ctx.id, user_id, for_update=True)
    if member is None:
        raise NotFound("Member not found")
    if member.role == "owner":
        raise Conflict("The owner cannot be removed; transfer ownership first")
    session.delete(member)
    session.commit()


# --- Invites ---------------------------------------------------------------------


def _invite_status(invite: WorkspaceInvite) -> str:
    if invite.accepted_at is not None:
        return "accepted"
    if invite.revoked_at is not None:
        return "revoked"
    if invite.expires_at <= utcnow():
        return "expired"
    return "pending"


def _invite_out(invite: WorkspaceInvite) -> InviteOut:
    return InviteOut(
        id=invite.id,
        email=invite.email,
        role=invite.role,
        status=_invite_status(invite),
        expires_at=invite.expires_at,
        invited_by_id=invite.invited_by_id,
        created_at=invite.created_at,
    )


def list_invites(session: Session, ctx: WorkspaceContext) -> list[InviteOut]:
    """Invites not yet accepted or revoked (expired ones included, so they can be re-sent)."""
    _require(ctx, "admin", "view invites")
    return [_invite_out(i) for i in repo.list_open_invites(session, ctx.id)]


def create_invite(session: Session, ctx: WorkspaceContext, email: str, role: str) -> InviteCreated:
    """Invite ``email`` with ``role`` and email them the link. Re-inviting refreshes the open invite."""
    _require(ctx, "admin", "invite members")
    existing_user = get_user_by_email(session, email)
    if existing_user and repo.get_membership(session, ctx.id, existing_user.id):
        raise Conflict("That user is already a member of this workspace")

    token = secrets.token_urlsafe(32)
    invite = repo.get_open_invite(session, ctx.id, email)
    if invite is None:
        invite = WorkspaceInvite(workspace_id=ctx.id, email=email)
        session.add(invite)
    invite.role = role
    invite.token_hash = _hash_token(token)
    invite.invited_by_id = ctx.user.id
    invite.expires_at = utcnow() + INVITE_LIFETIME
    session.commit()

    url = f"{get_settings().frontend_base_url.rstrip('/')}/invites/{token}"
    email_sent = _send_invite_email(invite, ctx, url)
    return InviteCreated(**_invite_out(invite).model_dump(), invite_url=url, email_sent=email_sent)


def _send_invite_email(invite: WorkspaceInvite, ctx: WorkspaceContext, url: str) -> bool:
    inviter = f"{ctx.user.first_name} {ctx.user.last_name}".strip() or ctx.user.email
    days = INVITE_LIFETIME.days
    try:
        send_email(
            invite.email,
            f"{inviter} invited you to {ctx.name} on Saramsa",
            f"{inviter} invited you to join {ctx.name} on Saramsa as {invite.role}.\n\n"
            f"Open this link to accept:\n{url}\n\nThis invite expires in {days} days.",
            f"<p>{inviter} invited you to join <strong>{ctx.name}</strong> on Saramsa as "
            f"<strong>{invite.role}</strong>.</p>"
            f'<p><a href="{url}">Accept invitation</a></p><p>This invite expires in {days} days.</p>',
        )
        return True
    except Exception:
        logger.exception("Invite email failed for invite %s", invite.id)
        return False


def revoke_invite(session: Session, ctx: WorkspaceContext, invite_id: uuid.UUID) -> None:
    _require(ctx, "admin", "revoke invites")
    invite = repo.get_invite(session, invite_id)
    if invite is None or invite.workspace_id != ctx.id:
        raise NotFound("Invite not found")
    if invite.accepted_at is not None or invite.revoked_at is not None:
        raise Conflict("Only pending invites can be revoked")
    invite.revoked_at = utcnow()
    session.commit()


def _usable_invite(session: Session, token: str, *, for_update: bool = False) -> WorkspaceInvite:
    invite = repo.get_invite_by_token_hash(session, _hash_token(token), for_update=for_update)
    if invite is None:
        raise NotFound("This invite link is invalid.")
    status = _invite_status(invite)
    if status == "accepted":
        raise InvalidInvite("This invite has already been used.")
    if status == "revoked":
        raise InvalidInvite("This invite has been revoked.")
    if status == "expired":
        raise InvalidInvite("This invite has expired.")
    return invite


def preview_invite(session: Session, token: str) -> InvitePreview:
    """Public: what the invite link is for, so the signup page can show it. Never lists members."""
    invite = _usable_invite(session, token)
    workspace = repo.get_workspace(session, invite.workspace_id)
    return InvitePreview(
        email=invite.email,
        role=invite.role,
        workspace=InviteWorkspace(id=workspace.id, name=workspace.name),
        expires_at=invite.expires_at,
    )


def _join(session: Session, invite: WorkspaceInvite, user: User) -> WorkspaceMember:
    if repo.get_membership(session, invite.workspace_id, user.id):
        raise Conflict("You are already a member of this workspace")
    member = WorkspaceMember(workspace_id=invite.workspace_id, user_id=user.id, role=invite.role)
    _make_default(session, member)
    repo.add(session, member)
    invite.accepted_at = utcnow()
    invite.accepted_by_id = user.id
    return member


def accept_invite(session: Session, user: User, token: str) -> WorkspaceOut:
    """The signed-in user joins with the invited role; the workspace becomes their default."""
    invite = _usable_invite(session, token, for_update=True)
    if invite.email != user.email:
        raise Forbidden("This invite was sent to a different email. Sign in with the invited account.")
    member = _join(session, invite, user)
    session.commit()
    return _workspace_out(repo.get_workspace(session, invite.workspace_id), member, True)


def register_with_invite(session: Session, token: str, new_user: NewUser) -> AuthTokens:
    """Create an account from an invite and join its workspace, in one transaction.

    Every failure (bad, used, revoked or expired token, other email, email already
    registered) gets the same message so the endpoint can't be used to probe for
    accounts or live invites.
    """
    try:
        invite = _usable_invite(session, token, for_update=True)
    except (NotFound, InvalidInvite) as exc:
        logger.info("Registration refused: %s", exc.message)
        raise InvalidInvite() from exc
    if invite.email != new_user.email:
        logger.info("Registration refused: email does not match the invite")
        raise InvalidInvite()
    try:
        user = create_user(
            session,
            email=new_user.email,
            password=new_user.password,
            first_name=new_user.first_name,
            last_name=new_user.last_name,
        )
    except Conflict as exc:
        logger.info("Registration refused: email already registered")
        raise InvalidInvite() from exc
    _join(session, invite, user)
    session.commit()
    return issue_auth_tokens(user)
