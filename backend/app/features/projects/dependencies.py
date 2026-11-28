from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from app.core import log_context
from app.core.db import get_session
from app.features.identity import CurrentUser
from app.features.projects import service
from app.features.projects.models import ROLES
from app.features.projects.service import ProjectContext


def require_project_role(minimum: str = "viewer"):
    """Dependency factory: the project named by the ``{project_id}`` path parameter.

    404 if it doesn't exist; 403 unless the user's effective role is at least ``minimum``.

        ctx: Annotated[ProjectContext, Depends(require_project_role("editor"))]
    """
    if minimum not in ROLES:
        raise ValueError(f"require_project_role needs a role from {ROLES}, got {minimum!r}")

    def dependency(
        project_id: uuid.UUID, user: CurrentUser, session: Annotated[Session, Depends(get_session)]
    ) -> ProjectContext:
        ctx = service.resolve_project(session, user, project_id, minimum)
        log_context.bind(workspace_id=ctx.workspace_id, project_id=ctx.id)
        return ctx

    return dependency


ProjectAccess = Annotated[ProjectContext, Depends(require_project_role("viewer"))]
