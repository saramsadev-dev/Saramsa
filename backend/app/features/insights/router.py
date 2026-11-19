from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.db import get_session
from app.core.schemas import Page
from app.features.insights import service
from app.features.insights.schemas import (
    ApplyIn,
    ApplyOut,
    BreakdownOut,
    ComparisonOut,
    FeatureTrend,
    InsightOut,
    ReviewIn,
    ReviewStatus,
    RulesIn,
    RulesOut,
    TrendsOut,
)
from app.features.projects import ProjectAccess, ProjectContext, require_project_role

router = APIRouter(prefix="/projects/{project_id}", tags=["insights"])
SessionDep = Annotated[Session, Depends(get_session)]
ProjectEditor = Annotated[ProjectContext, Depends(require_project_role("editor"))]
ProjectAdmin = Annotated[ProjectContext, Depends(require_project_role("admin"))]
RunId = Annotated[uuid.UUID | None, Query(alias="runId")]
TrendLimit = Annotated[int, Query(ge=1, le=100)]


@router.get("/insights", response_model=Page[InsightOut])
def list_insights(ctx: ProjectAccess, session: SessionDep, run_id: RunId = None, status: ReviewStatus | None = None):
    return service.list_insights(session, ctx, run_id=run_id, status=status)


@router.get("/insights/breakdown", response_model=BreakdownOut)
def breakdown(
    ctx: ProjectAccess,
    session: SessionDep,
    group_by: Annotated[str, Query(alias="groupBy", min_length=1, max_length=100)],
    run_id: RunId = None,
):
    return service.breakdown(session, ctx, group_by=group_by, run_id=run_id)


@router.get("/insights/{insight_key}", response_model=InsightOut)
def get_insight(insight_key: str, ctx: ProjectAccess, session: SessionDep, run_id: RunId = None):
    return service.get_insight(session, ctx, insight_key, run_id=run_id)


@router.put("/insights/{insight_key}/review", response_model=InsightOut)
def review_insight(insight_key: str, body: ReviewIn, ctx: ProjectEditor, session: SessionDep):
    return service.review_insight(session, ctx, insight_key, body)


@router.get("/insight-rules", response_model=RulesOut)
def get_rules(ctx: ProjectAccess, session: SessionDep):
    return service.get_rules(session, ctx)


@router.put("/insight-rules", response_model=RulesOut)
def save_rules(body: RulesIn, ctx: ProjectAdmin, session: SessionDep):
    return service.save_rules(session, ctx, body)


@router.post("/insight-rules/apply", response_model=ApplyOut)
def apply_rules(body: ApplyIn, ctx: ProjectAdmin, session: SessionDep):
    return service.apply_rules(session, ctx, body)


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
