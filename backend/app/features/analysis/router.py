from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.core.db import get_session
from app.core.schemas import Page
from app.features.analysis import service
from app.features.analysis.schemas import ExtractionOut, RunIn, RunOut, RunRename, RunSummaryOut, Sentiment
from app.features.projects import ProjectAccess, ProjectContext, require_project_role

router = APIRouter(prefix="/projects/{project_id}/analysis-runs", tags=["analysis"])
SessionDep = Annotated[Session, Depends(get_session)]
ProjectEditor = Annotated[ProjectContext, Depends(require_project_role("editor"))]


@router.post("", response_model=RunOut, status_code=status.HTTP_202_ACCEPTED)
def start_run(body: RunIn, ctx: ProjectEditor, session: SessionDep):
    return service.start_run(session, ctx, body)


@router.get("", response_model=Page[RunSummaryOut])
def list_runs(
    ctx: ProjectAccess,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    return service.list_runs(session, ctx, limit=limit, offset=offset)


@router.get("/{run_id}", response_model=RunOut)
def get_run(run_id: uuid.UUID, ctx: ProjectAccess, session: SessionDep):
    return service.get_run_out(session, ctx, run_id)


@router.patch("/{run_id}", response_model=RunOut)
def rename_run(run_id: uuid.UUID, body: RunRename, ctx: ProjectEditor, session: SessionDep):
    return service.rename_run(session, ctx, run_id, body)


@router.delete("/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_run(run_id: uuid.UUID, ctx: ProjectEditor, session: SessionDep):
    service.delete_run(session, ctx, run_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{run_id}/cancel", response_model=RunOut)
def cancel_run(run_id: uuid.UUID, ctx: ProjectEditor, session: SessionDep):
    return service.cancel_run(session, ctx, run_id)


@router.post("/{run_id}/retry", response_model=RunOut, status_code=status.HTTP_202_ACCEPTED)
def retry_run(run_id: uuid.UUID, ctx: ProjectEditor, session: SessionDep):
    return service.retry_run(session, ctx, run_id)


@router.get("/{run_id}/extractions", response_model=Page[ExtractionOut])
def list_extractions(
    run_id: uuid.UUID,
    ctx: ProjectAccess,
    session: SessionDep,
    feature: Annotated[str | None, Query(max_length=128, description='A feature key, or "none" for unmapped comments')] = None,
    sentiment: Sentiment | None = None,
    is_feedback: Annotated[
        bool | None, Query(alias="isFeedback", description="Only feedback (true) or only non-feedback (false); omit for both")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    return service.list_extractions(
        session, ctx, run_id, feature=feature, sentiment=sentiment, is_feedback=is_feedback, limit=limit, offset=offset
    )
