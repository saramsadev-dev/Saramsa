"""Projects: what feedback is analysed for, inside a workspace; project roles and recent views.

Public interface for other slices:

- ``ProjectAccess``: route dependency for routes with a ``{project_id}`` path parameter;
  the ``ProjectContext`` of that project (404 if it doesn't exist, 403 without a role).
- ``require_project_role(minimum="viewer")``: dependency factory, like ``ProjectAccess``
  but 403 unless the effective role is at least ``minimum``.
- ``ProjectContext``: ``id``, ``workspace_id``, ``name``, ``role``, ``user`` and ``has_role(minimum)``.
- ``ROLES`` (owner > admin > editor > viewer). Workspace owners/admins are project admins.
- ``get_project(session, project_id) -> ProjectInfo | None``.
- ``get_project_role(session, project_id, user_id) -> str | None``,
  ``user_can_view(...)`` (viewer+) and ``user_can_edit(...)`` (editor+) for non-HTTP callers.
- ``viewable_project_ids(session, project_ids, user_id) -> set``: the given projects the user may
  view, checked in a few queries (for batch reads across projects).
- ``viewable_project_names(session, ctx: WorkspaceContext) -> dict``: name per project of the
  workspace the user may view (the projects list's rule).
"""

from app.features.projects.dependencies import ProjectAccess, require_project_role
from app.features.projects.models import ROLES
from app.features.projects.service import (
    ProjectContext,
    ProjectInfo,
    get_project,
    get_project_role,
    user_can_edit,
    user_can_view,
    viewable_project_ids,
    viewable_project_names,
)

__all__ = [
    "ROLES",
    "ProjectAccess",
    "ProjectContext",
    "ProjectInfo",
    "get_project",
    "get_project_role",
    "require_project_role",
    "user_can_edit",
    "user_can_view",
    "viewable_project_ids",
    "viewable_project_names",
]
