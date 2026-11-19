from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.core.db import get_session
from app.core.schemas import Page
from app.features.projects import service
from app.features.projects.dependencies import ProjectAccess
from app.features.projects.schemas import (
    ProjectCreate,
    ProjectMemberOut,
    ProjectMemberRole,
    ProjectOut,
    ProjectUpdate,
)
from app.features.workspaces import CurrentWorkspace

router = APIRouter(tags=["projects"])
SessionDep = Annotated[Session, Depends(get_session)]


def _page(items: list) -> dict:
    return {"items": items, "total": len(items), "limit": len(items), "offset": 0}


# --- Projects --------------------------------------------------------------------


@router.get("/projects", response_model=Page[ProjectOut])
def list_projects(
    ctx: CurrentWorkspace,
    session: SessionDep,
    q: Annotated[str | None, Query(max_length=200, description="Case-insensitive name search")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    items, total = service.list_projects(session, ctx, q=q, limit=limit, offset=offset)
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@router.post("/projects", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
def create_project(body: ProjectCreate, ctx: CurrentWorkspace, session: SessionDep):
    return service.create_project(session, ctx, body)


@router.get("/projects/{project_id}", response_model=ProjectOut)
def get_project(ctx: ProjectAccess, session: SessionDep):
    return service.get_project_detail(session, ctx)


@router.patch("/projects/{project_id}", response_model=ProjectOut)
def update_project(body: ProjectUpdate, ctx: ProjectAccess, session: SessionDep):
    return service.update_project(session, ctx, body)


@router.delete("/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(ctx: ProjectAccess, session: SessionDep):
    service.delete_project(session, ctx)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/projects/{project_id}/last-viewed", status_code=status.HTTP_204_NO_CONTENT)
def mark_viewed(ctx: ProjectAccess, session: SessionDep):
    service.mark_viewed(session, ctx)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Members ---------------------------------------------------------------------


@router.get("/projects/{project_id}/members", response_model=Page[ProjectMemberOut])
def list_members(ctx: ProjectAccess, session: SessionDep):
    return _page(service.list_members(session, ctx))


@router.put("/projects/{project_id}/members/{user_id}", response_model=ProjectMemberOut)
def set_member_role(user_id: uuid.UUID, body: ProjectMemberRole, ctx: ProjectAccess, session: SessionDep):
    return service.set_member_role(session, ctx, user_id, body.role)


@router.delete("/projects/{project_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(user_id: uuid.UUID, ctx: ProjectAccess, session: SessionDep):
    service.remove_member(session, ctx, user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
