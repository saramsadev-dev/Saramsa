from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.core.db import get_session
from app.core.schemas import Page
from app.features.identity import PlatformAdmin
from app.features.prompts import service
from app.features.prompts.schemas import PromptKey, PromptOut, PromptOverrideOut, PromptOverrideSet

router = APIRouter(tags=["prompts"])
SessionDep = Annotated[Session, Depends(get_session)]
WorkspaceScope = Annotated[uuid.UUID | None, Query(alias="workspaceId")]


def _page(items: list) -> dict:
    return {"items": items, "total": len(items), "limit": len(items), "offset": 0}


@router.get("/admin/prompts", response_model=Page[PromptOut])
def list_prompts(admin: PlatformAdmin, session: SessionDep, workspace_id: WorkspaceScope = None):
    return _page(service.list_prompts(session, workspace_id))


@router.put("/admin/prompts/{key}", response_model=PromptOverrideOut)
def set_override(key: PromptKey, body: PromptOverrideSet, admin: PlatformAdmin, session: SessionDep):
    return service.set_override(session, admin, key, body.content, body.workspace_id)


@router.delete("/admin/prompts/{key}", status_code=status.HTTP_204_NO_CONTENT)
def delete_override(key: PromptKey, admin: PlatformAdmin, session: SessionDep, workspace_id: WorkspaceScope = None):
    service.delete_override(session, key, workspace_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
