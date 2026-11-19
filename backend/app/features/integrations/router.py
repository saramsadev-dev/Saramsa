from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.core.db import get_session
from app.core.schemas import Page
from app.features.integrations import service
from app.features.integrations.schemas import (
    AccountCreate,
    AsanaWorkspaceOut,
    AsanaWorkspacesRequest,
    ConnectionTestOut,
    ExternalProjectOut,
    IntegrationAccountOut,
    SlackChannelOut,
    SlackOAuthStartOut,
)
from app.features.workspaces import CurrentWorkspace, WorkspaceContext, require_workspace_role

router = APIRouter(prefix="/integrations", tags=["integrations"])
SessionDep = Annotated[Session, Depends(get_session)]
WorkspaceAdmin = Annotated[WorkspaceContext, Depends(require_workspace_role("owner", "admin"))]


def _page(items: list) -> dict:
    return {"items": items, "total": len(items), "limit": len(items), "offset": 0}


# Fixed paths first, so they are never read as an {account_id}.


@router.post("/asana-workspaces", response_model=Page[AsanaWorkspaceOut])
def list_asana_workspaces(body: AsanaWorkspacesRequest, ctx: WorkspaceAdmin):
    return _page(service.list_asana_workspaces(body.token))


@router.get("/slack/oauth/start", response_model=SlackOAuthStartOut)
def start_slack_install(ctx: WorkspaceAdmin, session: SessionDep):
    return service.start_slack_install(session, ctx)


@router.get("/slack/oauth/callback", include_in_schema=False)
def finish_slack_install(session: SessionDep, state: str = "", code: str = "", error: str = ""):
    """Slack redirects the browser here (no auth header); we redirect on to the settings page."""
    return RedirectResponse(
        service.finish_slack_install(session, state=state, code=code, error=error), status_code=status.HTTP_302_FOUND
    )


@router.get("", response_model=Page[IntegrationAccountOut])
def list_accounts(ctx: CurrentWorkspace, session: SessionDep):
    return _page(service.list_accounts(session, ctx))


@router.post(
    "",
    response_model=IntegrationAccountOut,
    status_code=status.HTTP_201_CREATED,
    responses={200: {"description": "The provider was already connected; its credentials were replaced"}},
)
def connect_account(
    body: Annotated[AccountCreate, Body()], ctx: WorkspaceAdmin, session: SessionDep, response: Response
):
    account, created = service.connect_account(session, ctx, body)
    if not created:
        response.status_code = status.HTTP_200_OK
    return account


@router.delete("/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(account_id: uuid.UUID, ctx: WorkspaceAdmin, session: SessionDep):
    service.delete_account(session, ctx, account_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{account_id}/test", response_model=ConnectionTestOut)
def test_account(account_id: uuid.UUID, ctx: WorkspaceAdmin, session: SessionDep):
    return service.test_account(session, ctx, account_id)


@router.get("/{account_id}/projects", response_model=Page[ExternalProjectOut])
def list_external_projects(account_id: uuid.UUID, ctx: CurrentWorkspace, session: SessionDep):
    return _page(service.list_external_projects(session, ctx, account_id))


@router.get("/{account_id}/slack-channels", response_model=Page[SlackChannelOut])
def list_slack_channels(account_id: uuid.UUID, ctx: CurrentWorkspace, session: SessionDep):
    return _page(service.list_slack_channels(session, ctx, account_id))
