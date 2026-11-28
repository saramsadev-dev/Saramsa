from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.db import get_session
from app.features.projects import ProjectAccess
from app.features.trends import service
from app.features.trends.schemas import BreakdownOut, ComparisonOut, FeatureTrend, TrendsOut

router = APIRouter(prefix="/projects/{project_id}", tags=["trends"])
SessionDep = Annotated[Session, Depends(get_session)]
TrendLimit = Annotated[int, Query(ge=1, le=100)]


@router.get("/trends", response_model=TrendsOut)
def project_trends(ctx: ProjectAccess, session: SessionDep, limit: TrendLimit = 20):
    return service.project_trends(session, ctx, limit=limit)


@router.get("/trends/compare", response_model=ComparisonOut)
def compare_runs(
    ctx: ProjectAccess,
    session: SessionDep,
    base_run_id: Annotated[uuid.UUID, Query(alias="baseRunId")],
    run_id: Annotated[uuid.UUID, Query(alias="runId")],
):
    return service.compare(session, ctx, base_run_id=base_run_id, run_id=run_id)


@router.get("/trends/features/{feature_key}", response_model=FeatureTrend)
def feature_trend(feature_key: str, ctx: ProjectAccess, session: SessionDep, limit: TrendLimit = 20):
    return service.feature_trend(session, ctx, feature_key, limit=limit)


@router.get("/insights/breakdown", response_model=BreakdownOut)
def breakdown(
    ctx: ProjectAccess,
    session: SessionDep,
    group_by: Annotated[str, Query(alias="groupBy", min_length=1, max_length=100)],
    run_id: Annotated[uuid.UUID | None, Query(alias="runId")] = None,
):
    return service.breakdown(session, ctx, group_by=group_by, run_id=run_id)
