from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.core.db import get_session
from app.core.schemas import Page
from app.features.identity import AuthTokens, CurrentUser, NewUser
from app.features.workspaces import service
from app.features.workspaces.dependencies import PathWorkspace
from app.features.workspaces.schemas import (
    InviteCreate,
    InviteCreated,
    InviteOut,
    InvitePreview,
    MemberOut,
    MemberRoleUpdate,
    OwnershipTransfer,
    WorkspaceCreate,
    WorkspaceOut,
    WorkspaceUpdate,
)

router = APIRouter(tags=["workspaces"])
SessionDep = Annotated[Session, Depends(get_session)]


def _page(items: list) -> dict:
    return {"items": items, "total": len(items), "limit": len(items), "offset": 0}


# --- Workspaces ------------------------------------------------------------------


@router.get("/workspaces", response_model=Page[WorkspaceOut])
def list_workspaces(user: CurrentUser, session: SessionDep):
    return _page(service.list_workspaces(session, user))


@router.post("/workspaces", response_model=WorkspaceOut, status_code=status.HTTP_201_CREATED)
def create_workspace(body: WorkspaceCreate, user: CurrentUser, session: SessionDep):
    return service.create_workspace(session, user, name=body.name, description=body.description)


@router.get("/workspaces/{workspace_id}", response_model=WorkspaceOut)
def get_workspace(ctx: PathWorkspace, session: SessionDep):
    return service.get_workspace(session, ctx)


@router.patch("/workspaces/{workspace_id}", response_model=WorkspaceOut)
def update_workspace(body: WorkspaceUpdate, ctx: PathWorkspace, session: SessionDep):
    return service.update_workspace(session, ctx, body)


@router.delete("/workspaces/{workspace_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_workspace(ctx: PathWorkspace, session: SessionDep):
    service.delete_workspace(session, ctx)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/workspaces/{workspace_id}/default", response_model=WorkspaceOut)
def set_default_workspace(ctx: PathWorkspace, session: SessionDep):
    return service.set_default_workspace(session, ctx)


@router.post("/workspaces/{workspace_id}/transfer-ownership", response_model=Page[MemberOut])
def transfer_ownership(body: OwnershipTransfer, ctx: PathWorkspace, session: SessionDep):
    return _page(service.transfer_ownership(session, ctx, body.user_id))


# --- Members ---------------------------------------------------------------------


@router.get("/workspaces/{workspace_id}/members", response_model=Page[MemberOut])
def list_members(ctx: PathWorkspace, session: SessionDep):
    return _page(service.list_members(session, ctx))


@router.patch("/workspaces/{workspace_id}/members/{user_id}", response_model=MemberOut)
def change_member_role(user_id: uuid.UUID, body: MemberRoleUpdate, ctx: PathWorkspace, session: SessionDep):
    return service.change_member_role(session, ctx, user_id, body.role)


@router.delete("/workspaces/{workspace_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(user_id: uuid.UUID, ctx: PathWorkspace, session: SessionDep):
    service.remove_member(session, ctx, user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Invites ---------------------------------------------------------------------


@router.get("/workspaces/{workspace_id}/invites", response_model=Page[InviteOut])
def list_invites(ctx: PathWorkspace, session: SessionDep):
    return _page(service.list_invites(session, ctx))


@router.post(
    "/workspaces/{workspace_id}/invites", response_model=InviteCreated, status_code=status.HTTP_201_CREATED
)
def create_invite(body: InviteCreate, ctx: PathWorkspace, session: SessionDep):
    return service.create_invite(session, ctx, body.email, body.role)


@router.delete("/workspaces/{workspace_id}/invites/{invite_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_invite(invite_id: uuid.UUID, ctx: PathWorkspace, session: SessionDep):
    service.revoke_invite(session, ctx, invite_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/invites/{token}", response_model=InvitePreview)
def preview_invite(token: str, session: SessionDep):
    return service.preview_invite(session, token)


@router.post("/invites/{token}/accept", response_model=WorkspaceOut)
def accept_invite(token: str, user: CurrentUser, session: SessionDep):
    return service.accept_invite(session, user, token)


@router.post("/invites/{token}/register", response_model=AuthTokens, status_code=status.HTTP_201_CREATED)
def register_with_invite(token: str, body: NewUser, session: SessionDep):
    return service.register_with_invite(session, token, body)
