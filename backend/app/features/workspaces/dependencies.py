from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from app.core import log_context
from app.core.db import get_session
from app.core.errors import Forbidden, ValidationFailed
from app.features.identity import CurrentUser
from app.features.workspaces import service
from app.features.workspaces.models import ROLES
from app.features.workspaces.service import WorkspaceContext


def get_current_workspace(
    user: CurrentUser,
    session: Annotated[Session, Depends(get_session)],
    x_workspace_id: Annotated[str | None, Header()] = None,
) -> WorkspaceContext:
    """The workspace named by the ``X-Workspace-Id`` header; the user must be a member."""
    if not x_workspace_id:
        raise ValidationFailed("The X-Workspace-Id header is required")
    try:
        workspace_id = uuid.UUID(x_workspace_id)
    except ValueError as exc:
        raise ValidationFailed("X-Workspace-Id must be a workspace id") from exc
    ctx = service.resolve_workspace(session, user, workspace_id)
    log_context.bind(workspace_id=ctx.id)
    return ctx


CurrentWorkspace = Annotated[WorkspaceContext, Depends(get_current_workspace)]


def require_workspace_role(*roles: str):
    """Dependency factory: the current workspace, or 403 unless the user's role is one of ``roles``.

        ctx: Annotated[WorkspaceContext, Depends(require_workspace_role("owner", "admin"))]
    """
    unknown = set(roles) - set(ROLES)
    if not roles or unknown:
        raise ValueError(f"require_workspace_role needs roles from {ROLES}, got {roles}")

    def dependency(ctx: CurrentWorkspace) -> WorkspaceContext:
        if ctx.role not in roles:
            raise Forbidden(f"This needs one of these workspace roles: {', '.join(roles)}")
        return ctx

    return dependency


def get_path_workspace(
    workspace_id: uuid.UUID, user: CurrentUser, session: Annotated[Session, Depends(get_session)]
) -> WorkspaceContext:
    """The workspace named by the ``{workspace_id}`` path parameter; the user must be a member."""
    ctx = service.resolve_workspace(session, user, workspace_id)
    log_context.bind(workspace_id=ctx.id)
    return ctx


PathWorkspace = Annotated[WorkspaceContext, Depends(get_path_workspace)]
