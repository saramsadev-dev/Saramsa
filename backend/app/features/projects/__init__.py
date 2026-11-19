"""Projects: what feedback is analysed for, inside a workspace; project roles and recent views.

Public interface for other slices:

- ``ProjectAccess``: route dependency for routes with a ``{project_id}`` path parameter;
  the ``ProjectContext`` of that project (404 if it doesn't exist, 403 without a role).
- ``require_project_role(minimum="viewer")``: dependency factory, like ``ProjectAccess``
  but 403 unless the effective role is at least ``minimum``.
- ``ProjectContext``: ``id``, ``workspace_id``, ``name``, ``role``, ``user`` and ``has_role(minimum)``.
- ``ROLES`` (owner > admin > editor > viewer). Workspace owners/admins are project admins.
- ``get_project(session, project_id) -> ProjectInfo | None``.
- ``list_visible_projects(session, workspace_id, user_id) -> list[ProjectInfo]``: the workspace's
  projects the user can view (most recently viewed by them first).
- ``get_project_role(session, project_id, user_id) -> str | None``,
  ``user_can_view(...)`` (viewer+) and ``user_can_edit(...)`` (editor+) for non-HTTP callers.
"""

from app.features.projects.dependencies import ProjectAccess, require_project_role
from app.features.projects.models import ROLES
from app.features.projects.service import (
    ProjectContext,
    ProjectInfo,
    get_project,
    get_project_role,
    list_visible_projects,
    user_can_edit,
    user_can_view,
)

__all__ = [
    "ROLES",
    "ProjectAccess",
    "ProjectContext",
    "ProjectInfo",
    "get_project",
    "get_project_role",
    "list_visible_projects",
    "require_project_role",
    "user_can_edit",
    "user_can_view",
]
