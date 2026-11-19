"""Reusable workspace test helpers, loaded for every test by ``app/conftest.py``.

    def test_something(client, make_user, make_workspace, add_member):
        owner = make_user()
        ws = make_workspace(owner)                # owner gets the "owner" role
        viewer = make_user()
        add_member(ws.id, viewer, "viewer")
        resp = client.get("/api/v1/projects", headers=workspace_headers(viewer, ws.id))

``workspace_headers`` is a plain function:
``from app.features.workspaces.tests.fixtures import workspace_headers``.
"""

from __future__ import annotations

import uuid

import pytest

from app.core.db import session_scope
from app.features.identity import User
from app.features.identity.tests.fixtures import auth_headers
from app.features.workspaces import service
from app.features.workspaces.models import WorkspaceMember
from app.features.workspaces.schemas import WorkspaceOut


__all__ = ["add_member", "make_workspace"]


def workspace_headers(user: User, workspace_id: uuid.UUID) -> dict[str, str]:
    """Bearer token for ``user`` plus ``X-Workspace-Id``."""
    return {**auth_headers(user), "X-Workspace-Id": str(workspace_id)}


@pytest.fixture
def make_workspace():
    """Factory: ``make_workspace(owner, name="Acme", description="") -> WorkspaceOut``."""

    def _make(owner: User, name: str = "Acme", description: str = "") -> WorkspaceOut:
        with session_scope() as session:
            return service.create_workspace(session, owner, name=name, description=description)

    return _make


@pytest.fixture
def add_member():
    """Factory: ``add_member(workspace_id, user, role="member")`` puts ``user`` straight into the workspace."""

    def _add(workspace_id: uuid.UUID, user: User, role: str = "member") -> None:
        with session_scope() as session:
            session.add(WorkspaceMember(workspace_id=workspace_id, user_id=user.id, role=role))

    return _add
