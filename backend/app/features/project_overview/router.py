from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.db import get_session
from app.core.schemas import Page
from app.features.identity import CurrentUser
from app.features.project_overview import service
from app.features.project_overview.schemas import AnalysisActivityOut, ProjectSummaryOut
from app.features.workspaces import CurrentWorkspace

router = APIRouter(tags=["projects"])
SessionDep = Annotated[Session, Depends(get_session)]


@router.get("/project-summaries", response_model=Page[ProjectSummaryOut])
def list_project_summaries(
    user: CurrentUser,
    session: SessionDep,
    project_ids: Annotated[list[uuid.UUID], Query(alias="projectIds", min_length=1, max_length=100)],
):
    items = service.project_summaries(session, user, project_ids)
    return {"items": items, "total": len(items), "limit": len(items), "offset": 0}


@router.get("/analysis-runs/recent", response_model=AnalysisActivityOut, tags=["analysis"])
def recent_analysis_runs(ctx: CurrentWorkspace, session: SessionDep):
    return service.analysis_activity(session, ctx)
