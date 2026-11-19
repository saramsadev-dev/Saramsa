from __future__ import annotations

import uuid

from sqlalchemy import case, select, update
from sqlalchemy.orm import Session

from app.features.workspaces.models import ROLES, Workspace, WorkspaceInvite, WorkspaceMember

_ROLE_ORDER = case({role: rank for rank, role in enumerate(ROLES)}, value=WorkspaceMember.role, else_=len(ROLES))


def add(session: Session, obj) -> None:
    session.add(obj)
    session.flush()


def get_workspace(session: Session, workspace_id: uuid.UUID) -> Workspace | None:
    return session.get(Workspace, workspace_id)


def get_membership(
    session: Session, workspace_id: uuid.UUID, user_id: uuid.UUID, *, for_update: bool = False
) -> WorkspaceMember | None:
    query = select(WorkspaceMember).where(
        WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == user_id
    )
    if for_update:
        query = query.with_for_update()
    return session.scalars(query).first()


def get_workspace_with_membership(
    session: Session, workspace_id: uuid.UUID, user_id: uuid.UUID
) -> tuple[Workspace, WorkspaceMember] | None:
    row = session.execute(
        select(Workspace, WorkspaceMember)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
        .where(Workspace.id == workspace_id, WorkspaceMember.user_id == user_id)
    ).first()
    return (row[0], row[1]) if row else None


def list_workspaces_for_user(session: Session, user_id: uuid.UUID) -> list[tuple[Workspace, WorkspaceMember]]:
    """The user's workspaces in the order they joined them."""
    rows = session.execute(
        select(Workspace, WorkspaceMember)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
        .where(WorkspaceMember.user_id == user_id)
        .order_by(WorkspaceMember.created_at, Workspace.name)
    )
    return [(w, m) for w, m in rows]


def list_members(session: Session, workspace_id: uuid.UUID) -> list[WorkspaceMember]:
    return list(
        session.scalars(
            select(WorkspaceMember)
            .where(WorkspaceMember.workspace_id == workspace_id)
            .order_by(_ROLE_ORDER, WorkspaceMember.created_at)
        )
    )


def clear_default(session: Session, user_id: uuid.UUID) -> None:
    session.execute(
        update(WorkspaceMember)
        .where(WorkspaceMember.user_id == user_id, WorkspaceMember.is_default.is_(True))
        .values(is_default=False)
    )
    session.flush()


def get_invite(session: Session, invite_id: uuid.UUID) -> WorkspaceInvite | None:
    return session.get(WorkspaceInvite, invite_id)


def get_invite_by_token_hash(session: Session, token_hash: str, *, for_update: bool = False) -> WorkspaceInvite | None:
    query = select(WorkspaceInvite).where(WorkspaceInvite.token_hash == token_hash)
    if for_update:
        query = query.with_for_update()
    return session.scalars(query).first()


def get_open_invite(session: Session, workspace_id: uuid.UUID, email: str) -> WorkspaceInvite | None:
    return session.scalars(
        select(WorkspaceInvite).where(
            WorkspaceInvite.workspace_id == workspace_id,
            WorkspaceInvite.email == email,
            WorkspaceInvite.accepted_at.is_(None),
            WorkspaceInvite.revoked_at.is_(None),
        )
    ).first()


def list_open_invites(session: Session, workspace_id: uuid.UUID) -> list[WorkspaceInvite]:
    return list(
        session.scalars(
            select(WorkspaceInvite)
            .where(
                WorkspaceInvite.workspace_id == workspace_id,
                WorkspaceInvite.accepted_at.is_(None),
                WorkspaceInvite.revoked_at.is_(None),
            )
            .order_by(WorkspaceInvite.created_at.desc())
        )
    )
