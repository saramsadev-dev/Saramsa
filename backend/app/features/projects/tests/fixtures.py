"""Reusable project test helpers, loaded for every test by ``app/conftest.py``.

    def test_something(client, make_user, make_workspace, make_project, add_project_member):
        owner = make_user()
        ws = make_workspace(owner)
        project = make_project(ws.id, owner)          # owner gets the "owner" project role
        editor = make_user()
        add_member(ws.id, editor)                     # project roles need workspace membership
        add_project_member(project.id, editor, "editor")
"""

from __future__ import annotations

import uuid

import pytest

from app.core.db import session_scope
from app.features.identity import User
from app.features.projects import service
from app.features.projects.models import ProjectMember
from app.features.projects.schemas import ProjectCreate, ProjectOut
from app.features.workspaces import WorkspaceContext, get_member_role

__all__ = ["add_project_member", "make_project"]


@pytest.fixture
def make_project():
    """Factory: ``make_project(workspace_id, creator, name="Mobile app", description="") -> ProjectOut``.
    ``creator`` must already be a workspace member (owner/admin/member)."""

    def _make(workspace_id: uuid.UUID, creator: User, name: str = "Mobile app", description: str = "") -> ProjectOut:
        with session_scope() as session:
            role = get_member_role(session, workspace_id, creator.id)
            ctx = WorkspaceContext(id=workspace_id, name="", role=role, user=creator)
            return service.create_project(session, ctx, ProjectCreate(name=name, description=description))

    return _make


@pytest.fixture
def add_project_member():
    """Factory: ``add_project_member(project_id, user, role="viewer")`` gives a workspace member a project role."""

    def _add(project_id: uuid.UUID, user: User, role: str = "viewer") -> None:
        with session_scope() as session:
            project = service.get_project(session, project_id)
            session.add(
                ProjectMember(project_id=project_id, workspace_id=project.workspace_id, user_id=user.id, role=role)
            )

    return _add
