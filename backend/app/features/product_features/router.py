from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.db import get_session
from app.core.schemas import Page
from app.features.product_features import service
from app.features.product_features.schemas import DiscoveryIn, DiscoveryOut, TaxonomyIn, TaxonomyOut
from app.features.projects import ProjectAccess, ProjectContext, require_project_role

router = APIRouter(prefix="/projects/{project_id}/feature-taxonomy", tags=["product features"])
SessionDep = Annotated[Session, Depends(get_session)]
ProjectEditor = Annotated[ProjectContext, Depends(require_project_role("editor"))]


@router.get("", response_model=TaxonomyOut)
def get_active_taxonomy(ctx: ProjectAccess, session: SessionDep):
    return service.get_active_out(session, ctx)


@router.put("", response_model=TaxonomyOut)
def edit_taxonomy(body: TaxonomyIn, ctx: ProjectEditor, session: SessionDep):
    return service.edit_taxonomy(session, ctx, body)


@router.get("/versions", response_model=Page[TaxonomyOut])
def list_versions(
    ctx: ProjectAccess,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    return service.list_versions(session, ctx, limit=limit, offset=offset)


@router.post("/discover", response_model=DiscoveryOut, status_code=status.HTTP_202_ACCEPTED)
def discover(body: DiscoveryIn, ctx: ProjectEditor, session: SessionDep):
    return service.request_discovery(session, ctx, body)


@router.get("/discoveries/{discovery_id}", response_model=DiscoveryOut)
def get_discovery(discovery_id: uuid.UUID, ctx: ProjectAccess, session: SessionDep):
    return service.get_discovery(session, ctx, discovery_id)
