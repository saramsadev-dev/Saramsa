from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.core.db import get_session
from app.core.schemas import Page
from app.features.feedback import service
from app.features.feedback.schemas import (
    DatasetCreate,
    DatasetOut,
    FeedbackItemOut,
    ImportQueuedOut,
    ImportScheduleIn,
    ImportScheduleOut,
    SourceCreate,
    SourceOut,
)
from app.features.projects import ProjectAccess, ProjectContext, require_project_role

router = APIRouter(prefix="/projects/{project_id}", tags=["feedback"])
SessionDep = Annotated[Session, Depends(get_session)]
ProjectEditor = Annotated[ProjectContext, Depends(require_project_role("editor"))]


def _page(items: list) -> dict:
    return {"items": items, "total": len(items), "limit": len(items), "offset": 0}


# --- Uploads and datasets ------------------------------------------------------------------------


@router.post("/feedback-uploads", response_model=DatasetOut, status_code=status.HTTP_201_CREATED)
def upload_feedback(
    ctx: ProjectEditor,
    session: SessionDep,
    file: Annotated[UploadFile, File(description="CSV, XLSX, JSON, TXT, PDF or DOCX")],
    name: Annotated[str | None, Form(max_length=255)] = None,
):
    return service.upload_file(
        session,
        ctx,
        filename=file.filename or "",
        content_type=file.content_type,
        stream=file.file,
        name=(name or "").strip() or None,
    )


@router.post("/feedback-datasets", response_model=DatasetOut, status_code=status.HTTP_201_CREATED)
def create_dataset(body: DatasetCreate, ctx: ProjectEditor, session: SessionDep):
    return service.create_dataset(session, ctx, body)


@router.get("/feedback-datasets", response_model=Page[DatasetOut])
def list_datasets(ctx: ProjectAccess, session: SessionDep):
    return _page(service.list_datasets(session, ctx))


@router.get("/feedback-datasets/{dataset_id}", response_model=DatasetOut)
def get_dataset(dataset_id: uuid.UUID, ctx: ProjectAccess, session: SessionDep):
    return service.get_dataset_detail(session, ctx, dataset_id)


@router.get("/feedback-items", response_model=Page[FeedbackItemOut])
def list_items(
    ctx: ProjectAccess,
    session: SessionDep,
    dataset_id: Annotated[uuid.UUID | None, Query(alias="datasetId")] = None,
    q: Annotated[str | None, Query(max_length=200, description="Case-insensitive text search")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    return service.list_items(session, ctx, dataset_id=dataset_id, q=q, limit=limit, offset=offset)


# --- Sources -------------------------------------------------------------------------------------


@router.get("/feedback-sources", response_model=Page[SourceOut])
def list_sources(ctx: ProjectAccess, session: SessionDep):
    return _page(service.list_sources(session, ctx))


@router.post("/feedback-sources", response_model=SourceOut, status_code=status.HTTP_201_CREATED)
def create_source(body: SourceCreate, ctx: ProjectEditor, session: SessionDep):
    return service.create_source(session, ctx, body)


@router.get("/feedback-sources/{source_id}", response_model=SourceOut)
def get_source(source_id: uuid.UUID, ctx: ProjectAccess, session: SessionDep):
    return service.get_source(session, ctx, source_id)


@router.delete("/feedback-sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_source(source_id: uuid.UUID, ctx: ProjectEditor, session: SessionDep):
    service.delete_source(session, ctx, source_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/feedback-sources/{source_id}/sync", response_model=ImportQueuedOut, status_code=status.HTTP_202_ACCEPTED)
def sync_source(source_id: uuid.UUID, ctx: ProjectEditor, session: SessionDep):
    return service.request_sync(session, ctx, source_id)


# --- Import schedule -------------------------------------------------------------------------------


@router.get("/import-schedule", response_model=ImportScheduleOut)
def get_import_schedule(ctx: ProjectAccess, session: SessionDep):
    return service.get_schedule(session, ctx)


@router.put("/import-schedule", response_model=ImportScheduleOut)
def set_import_schedule(body: ImportScheduleIn, ctx: ProjectEditor, session: SessionDep):
    return service.set_schedule(session, ctx, body)


@router.post("/import-schedule/run-now", response_model=ImportQueuedOut, status_code=status.HTTP_202_ACCEPTED)
def run_imports_now(ctx: ProjectEditor, session: SessionDep):
    return service.run_now(session, ctx)
