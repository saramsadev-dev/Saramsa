from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.core.db import get_session
from app.core.schemas import Page
from app.features.projects import ProjectAccess, ProjectContext, require_project_role
from app.features.work_items import service
from app.features.work_items.schemas import (
    BulkApproveOut,
    BulkDeleteOut,
    BulkPushIn,
    BulkPushOut,
    DismissIn,
    IdsIn,
    MergeIn,
    Priority,
    PushIn,
    QualityCheckOut,
    QualityRules,
    ReviewStatus,
    RewriteIn,
    RewriteOut,
    SnoozeIn,
    StatsOut,
    UserStoryIn,
    UserStoryOut,
    UserStoryUpdate,
    WorkItemOut,
    WorkItemUpdate,
)

router = APIRouter(prefix="/projects/{project_id}", tags=["work-items"])
SessionDep = Annotated[Session, Depends(get_session)]
ProjectEditor = Annotated[ProjectContext, Depends(require_project_role("editor"))]
ProjectAdmin = Annotated[ProjectContext, Depends(require_project_role("admin"))]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]


# --- User stories -------------------------------------------------------------------------------


@router.post("/user-stories", response_model=UserStoryOut, status_code=status.HTTP_202_ACCEPTED)
def generate(body: UserStoryIn, ctx: ProjectEditor, session: SessionDep):
    return service.start_generation(session, ctx, body)


@router.get("/user-stories", response_model=Page[UserStoryOut])
def list_stories(
    ctx: ProjectAccess,
    session: SessionDep,
    analysis_run_id: Annotated[uuid.UUID | None, Query(alias="analysisRunId")] = None,
    limit: Limit = 50,
    offset: Offset = 0,
):
    return service.list_stories(session, ctx, analysis_run_id=analysis_run_id, limit=limit, offset=offset)


@router.post("/user-stories/bulk-delete", response_model=BulkDeleteOut)
def bulk_delete_stories(body: IdsIn, ctx: ProjectEditor, session: SessionDep):
    return service.bulk_delete_stories(session, ctx, body)


@router.get("/user-stories/{story_id}", response_model=UserStoryOut)
def get_story(story_id: uuid.UUID, ctx: ProjectAccess, session: SessionDep):
    return service.get_story(session, ctx, story_id)


@router.patch("/user-stories/{story_id}", response_model=UserStoryOut)
def rename_story(story_id: uuid.UUID, body: UserStoryUpdate, ctx: ProjectEditor, session: SessionDep):
    return service.rename_story(session, ctx, story_id, body)


@router.delete("/user-stories/{story_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_story(story_id: uuid.UUID, ctx: ProjectEditor, session: SessionDep):
    service.delete_story(session, ctx, story_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Work items (collection routes before /{work_item_id}) --------------------------------------


@router.get("/work-items", response_model=Page[WorkItemOut])
def list_items(
    ctx: ProjectAccess,
    session: SessionDep,
    status_: Annotated[ReviewStatus | None, Query(alias="status")] = None,
    feature_key: Annotated[str | None, Query(alias="featureKey", max_length=100)] = None,
    user_story_id: Annotated[uuid.UUID | None, Query(alias="userStoryId")] = None,
    analysis_run_id: Annotated[uuid.UUID | None, Query(alias="analysisRunId")] = None,
    priority: Priority | None = None,
    limit: Limit = 50,
    offset: Offset = 0,
):
    return service.list_items(
        session, ctx, status=status_, feature_key=feature_key, user_story_id=user_story_id,
        priority=priority, limit=limit, offset=offset, analysis_run_id=analysis_run_id,
    )


@router.get("/work-items/stats", response_model=StatsOut)
def stats(ctx: ProjectAccess, session: SessionDep):
    return service.stats(session, ctx)


@router.post("/work-items/bulk-delete", response_model=BulkDeleteOut)
def bulk_delete_items(body: IdsIn, ctx: ProjectEditor, session: SessionDep):
    return service.bulk_delete_items(session, ctx, body)


@router.post("/work-items/bulk-approve", response_model=BulkApproveOut)
def bulk_approve(body: IdsIn, ctx: ProjectEditor, session: SessionDep):
    return service.bulk_approve(session, ctx, body)


@router.post("/work-items/merge", response_model=WorkItemOut)
def merge(body: MergeIn, ctx: ProjectEditor, session: SessionDep):
    return service.merge(session, ctx, body)


@router.post("/work-items/push", response_model=BulkPushOut)
def push_items(body: BulkPushIn, ctx: ProjectEditor, session: SessionDep):
    return service.push_items(session, ctx, body)


@router.post("/work-items/quality-check", response_model=QualityCheckOut)
def quality_check(body: IdsIn, ctx: ProjectAccess, session: SessionDep):
    return service.quality_check(session, ctx, body)


@router.get("/work-items/{work_item_id}", response_model=WorkItemOut)
def get_item(work_item_id: uuid.UUID, ctx: ProjectAccess, session: SessionDep):
    return service.get_item(session, ctx, work_item_id)


@router.patch("/work-items/{work_item_id}", response_model=WorkItemOut)
def update_item(work_item_id: uuid.UUID, body: WorkItemUpdate, ctx: ProjectEditor, session: SessionDep):
    return service.update_item(session, ctx, work_item_id, body)


@router.post("/work-items/{work_item_id}/rewrite", response_model=RewriteOut)
def rewrite(work_item_id: uuid.UUID, body: RewriteIn, ctx: ProjectEditor, session: SessionDep):
    return service.rewrite_item(session, ctx, work_item_id, body)


@router.delete("/work-items/{work_item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_item(work_item_id: uuid.UUID, ctx: ProjectEditor, session: SessionDep):
    service.delete_item(session, ctx, work_item_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/work-items/{work_item_id}/approve", response_model=WorkItemOut)
def approve(work_item_id: uuid.UUID, ctx: ProjectEditor, session: SessionDep):
    return service.approve(session, ctx, work_item_id)


@router.post("/work-items/{work_item_id}/dismiss", response_model=WorkItemOut)
def dismiss(work_item_id: uuid.UUID, body: DismissIn, ctx: ProjectEditor, session: SessionDep):
    return service.dismiss(session, ctx, work_item_id, body)


@router.post("/work-items/{work_item_id}/snooze", response_model=WorkItemOut)
def snooze(work_item_id: uuid.UUID, body: SnoozeIn, ctx: ProjectEditor, session: SessionDep):
    return service.snooze(session, ctx, work_item_id, body)


@router.post("/work-items/{work_item_id}/reopen", response_model=WorkItemOut)
def reopen(work_item_id: uuid.UUID, ctx: ProjectEditor, session: SessionDep):
    return service.reopen(session, ctx, work_item_id)


@router.post("/work-items/{work_item_id}/push", response_model=WorkItemOut)
def push_item(work_item_id: uuid.UUID, ctx: ProjectEditor, session: SessionDep, body: PushIn | None = None):
    return service.push_item(session, ctx, work_item_id, body or PushIn())


# --- Quality rules ------------------------------------------------------------------------------


@router.get("/work-item-quality-rules", response_model=QualityRules)
def get_rules(ctx: ProjectAccess, session: SessionDep):
    return service.get_rules(session, ctx)


@router.put("/work-item-quality-rules", response_model=QualityRules)
def save_rules(body: QualityRules, ctx: ProjectAdmin, session: SessionDep):
    return service.save_rules(session, ctx, body)
