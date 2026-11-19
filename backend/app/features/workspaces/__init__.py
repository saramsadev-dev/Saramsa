"""Workspaces: the tenant every project and integration belongs to, its members and invites.

Public interface for other slices:

- ``CurrentWorkspace``: route dependency, the ``WorkspaceContext`` named by the
  ``X-Workspace-Id`` header (422 if missing or malformed, 403 unless the user is a member).
- ``require_workspace_role(*roles)``: dependency factory, like ``CurrentWorkspace`` but
  403 unless the user's role is one of ``roles``.
- ``WorkspaceContext``: ``id``, ``name``, ``role``, ``user`` and ``has_role(minimum)``.
- ``ROLES`` (owner > admin > member > viewer), ``is_member``, ``get_member_role``.
- ``resolve_workspace(session, user, workspace_id) -> WorkspaceContext``: outside a request (jobs);
  ``Forbidden`` unless the user is a member.
- ``on_workspace_delete(hook)``: ``hook(session, workspace_id)`` runs before a workspace is
  deleted, for slices that must clean up outside the database (raising aborts the delete).
"""

from app.features.workspaces.dependencies import CurrentWorkspace, get_current_workspace, require_workspace_role
from app.features.workspaces.models import ROLES
from app.features.workspaces.service import (
    WorkspaceContext,
    create_workspace,
    get_member_role,
    is_member,
    on_workspace_delete,
    resolve_workspace,
)

__all__ = [
    "ROLES",
    "CurrentWorkspace",
    "WorkspaceContext",
    "create_workspace",
    "get_current_workspace",
    "get_member_role",
    "is_member",
    "on_workspace_delete",
    "require_workspace_role",
    "resolve_workspace",
]
