"""Projects, their members and per-user last views.

A project belongs to one workspace. Project roles: owner > admin > editor > viewer.
The creator is the owner. Workspace owners and admins act as project admins on
every project in their workspace without a member row; everyone else needs a
row. Nobody outside the workspace has access, whatever rows exist.

viewer: read the project and its data. editor: change its data (work items,
pushes, syncs: enforced by those slices). admin: update the project and manage its
members. Only workspace members other than viewers create projects. Deleting a project
is for workspace owners/admins and the user who created it (``created_by_id``), whatever
their project role; projects without a recorded creator are deletable by workspace
owners/admins only.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from app.features.identity import User, get_users_by_ids
from app.features.projects import repository as repo
from app.features.projects.models import ROLES, Project, ProjectMember
from app.features.projects.schemas import (
    ExternalLink,
    ProjectCreate,
    ProjectMemberOut,
    ProjectOut,
    ProjectUpdate,
)
from app.features.workspaces import WorkspaceContext, get_member_role

_RANK = {role: len(ROLES) - i for i, role in enumerate(ROLES)}


@dataclass(frozen=True)
class ProjectContext:
    """The project a request acts on, and the signed-in user's effective role in it."""

    id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    role: str
    user: User

    def has_role(self, minimum: str) -> bool:
        return _RANK[self.role] >= _RANK[minimum]


@dataclass(frozen=True)
class ProjectInfo:
    """A project as other slices see it (no caller-specific fields)."""

    id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    description: str
    status: str
    external_links: list[dict]


def _effective_role(workspace_role: str | None, member_role: str | None) -> str | None:
    if workspace_role is None:
        return None
    candidates = [member_role, "admin" if workspace_role in ("owner", "admin") else None]
    return max((r for r in candidates if r), key=_RANK.__getitem__, default=None)


def _require(ctx: ProjectContext, minimum: str, action: str) -> None:
    if not ctx.has_role(minimum):
        raise Forbidden(f"Only project {minimum}s can {action}")


def _can_delete(project: Project, workspace_role: str | None, user_id: uuid.UUID) -> bool:
    return workspace_role in ("owner", "admin") or (
        workspace_role is not None and project.created_by_id is not None and project.created_by_id == user_id
    )


def _project_out(project: Project, role: str, last_viewed_at: datetime | None, can_delete: bool) -> ProjectOut:
    return ProjectOut(
        id=project.id,
        workspace_id=project.workspace_id,
        name=project.name,
        description=project.description,
        status=project.status,
        external_links=project.external_links,
        role=role,
        last_viewed_at=last_viewed_at,
        can_delete=can_delete,
        created_at=project.created_at,
        updated_at=project.updated_at,
    )


def _dump_links(links: list[ExternalLink]) -> list[dict]:
    return [link.model_dump(by_alias=True, mode="json") for link in links]


def _check_links_unused(
    session: Session, workspace_id: uuid.UUID, links: list[ExternalLink], *, project_id: uuid.UUID | None = None
) -> None:
    """An external tracker project is linked to at most one project per workspace."""
    for link in links:
        existing = repo.find_linked_project(session, workspace_id, link.provider, link.external_id)
        if existing is not None and existing.id != project_id:
            raise Conflict(f'Project "{existing.name}" is already linked to this {link.provider} project')


# --- Access (also used by other slices) ------------------------------------------


def get_project(session: Session, project_id: uuid.UUID) -> ProjectInfo | None:
    project = repo.get_project(session, project_id)
    if project is None:
        return None
    return ProjectInfo(
        id=project.id,
        workspace_id=project.workspace_id,
        name=project.name,
        description=project.description,
        status=project.status,
        external_links=list(project.external_links),
    )


def _role_in(session: Session, project: Project, user_id: uuid.UUID) -> str | None:
    workspace_role = get_member_role(session, project.workspace_id, user_id)
    member = repo.get_membership(session, project.id, user_id) if workspace_role else None
    return _effective_role(workspace_role, member.role if member else None)


def get_project_role(session: Session, project_id: uuid.UUID, user_id: uuid.UUID) -> str | None:
    """The user's effective role in the project, or None if they have no access (or it doesn't exist)."""
    project = repo.get_project(session, project_id)
    return _role_in(session, project, user_id) if project else None


def user_can_view(session: Session, project_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    return get_project_role(session, project_id, user_id) is not None


def user_can_edit(session: Session, project_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    role = get_project_role(session, project_id, user_id)
    return role is not None and _RANK[role] >= _RANK["editor"]


def viewable_project_ids(session: Session, project_ids: list[uuid.UUID], user_id: uuid.UUID) -> set[uuid.UUID]:
    """The ones of ``project_ids`` that exist and the user may view (a few queries, not one per project)."""
    projects = repo.get_projects(session, list(set(project_ids)))
    workspace_roles = {ws_id: get_member_role(session, ws_id, user_id) for ws_id in {p.workspace_id for p in projects}}
    member_roles = repo.member_roles(session, [p.id for p in projects], user_id)
    return {
        p.id for p in projects if _effective_role(workspace_roles[p.workspace_id], member_roles.get(p.id)) is not None
    }


def viewable_project_names(session: Session, ctx: WorkspaceContext) -> dict[uuid.UUID, str]:
    """Name per project of the workspace the user may view (the projects list's rule)."""
    rows, _ = repo.list_projects_for_user(session, ctx.id, ctx.user.id, all_projects=ctx.has_role("admin"))
    return {p.id: p.name for p, _, _ in rows}


def resolve_project(session: Session, user: User, project_id: uuid.UUID, minimum: str = "viewer") -> ProjectContext:
    """The user's view of a project: 404 if it doesn't exist, 403 without at least ``minimum``."""
    project = repo.get_project(session, project_id)
    if project is None:
        raise NotFound("Project not found")
    role = _role_in(session, project, user.id)
    if role is None:
        raise Forbidden("You do not have access to this project")
    ctx = ProjectContext(id=project.id, workspace_id=project.workspace_id, name=project.name, role=role, user=user)
    if not ctx.has_role(minimum):
        raise Forbidden(f"This needs the project {minimum} role or higher")
    return ctx


# --- Projects --------------------------------------------------------------------


def list_projects(
    session: Session, ctx: WorkspaceContext, *, q: str | None = None, limit: int = 50, offset: int = 0
) -> tuple[list[ProjectOut], int]:
    """A page of the projects in the workspace the user can see, most recently viewed (by them)
    first; ``q`` filters by name (case-insensitive). Returns the page and the filtered total."""
    rows, total = repo.list_projects_for_user(
        session, ctx.id, ctx.user.id, all_projects=ctx.has_role("admin"), q=(q or "").strip() or None,
        limit=limit, offset=offset,
    )
    items = [
        _project_out(p, _effective_role(ctx.role, member_role), viewed_at, _can_delete(p, ctx.role, ctx.user.id))
        for p, member_role, viewed_at in rows
    ]
    return items, total


def get_project_detail(session: Session, ctx: ProjectContext) -> ProjectOut:
    project = repo.get_project(session, ctx.id)
    workspace_role = get_member_role(session, ctx.workspace_id, ctx.user.id)
    return _project_out(
        project, ctx.role, repo.get_last_viewed(session, ctx.id, ctx.user.id),
        _can_delete(project, workspace_role, ctx.user.id),
    )


def create_project(session: Session, ctx: WorkspaceContext, body: ProjectCreate) -> ProjectOut:
    """Create a project in the workspace; the creator becomes its owner."""
    if not ctx.has_role("member"):
        raise Forbidden("Workspace viewers cannot create projects")
    _check_links_unused(session, ctx.id, body.external_links)
    project = Project(
        workspace_id=ctx.id,
        name=body.name,
        description=body.description.strip(),
        status="active",
        external_links=_dump_links(body.external_links),
        created_by_id=ctx.user.id,
    )
    repo.add(session, project)
    repo.add(session, ProjectMember(project_id=project.id, workspace_id=ctx.id, user_id=ctx.user.id, role="owner"))
    session.commit()
    return _project_out(project, "owner", None, True)


def update_project(session: Session, ctx: ProjectContext, changes: ProjectUpdate) -> ProjectOut:
    _require(ctx, "admin", "update the project")
    project = repo.get_project(session, ctx.id)
    if changes.name is not None:
        project.name = changes.name
    if changes.description is not None:
        project.description = changes.description.strip()
    if changes.status is not None:
        project.status = changes.status
    if changes.external_links is not None:
        _check_links_unused(session, ctx.workspace_id, changes.external_links, project_id=ctx.id)
        project.external_links = _dump_links(changes.external_links)
    session.commit()
    return get_project_detail(session, ctx)


def delete_project(session: Session, ctx: ProjectContext) -> None:
    """Hard-delete the project; database cascades remove everything that belongs to it."""
    project = repo.get_project(session, ctx.id)
    if not _can_delete(project, get_member_role(session, ctx.workspace_id, ctx.user.id), ctx.user.id):
        raise Forbidden("Only workspace admins and the project's creator can delete the project")
    session.delete(project)
    session.commit()


def mark_viewed(session: Session, ctx: ProjectContext) -> None:
    """Record that the user just opened the project (orders their project list)."""
    repo.upsert_view(session, ctx.id, ctx.user.id, utcnow())
    session.commit()


# --- Members ---------------------------------------------------------------------


def _members_out(session: Session, members: list[ProjectMember]) -> list[ProjectMemberOut]:
    users = get_users_by_ids(session, (m.user_id for m in members))
    return [
        ProjectMemberOut(
            user_id=m.user_id,
            email=users[m.user_id].email,
            first_name=users[m.user_id].first_name,
            last_name=users[m.user_id].last_name,
            role=m.role,
            added_at=m.created_at,
        )
        for m in members
        if m.user_id in users
    ]


def list_members(session: Session, ctx: ProjectContext) -> list[ProjectMemberOut]:
    """Users with a project role, owner first. Workspace admins' implicit access is not listed."""
    return _members_out(session, repo.list_members(session, ctx.id))


def set_member_role(session: Session, ctx: ProjectContext, user_id: uuid.UUID, role: str) -> ProjectMemberOut:
    """Grant a workspace member a project role, or change it. The owner's role never changes."""
    _require(ctx, "admin", "manage members")
    member = repo.get_membership(session, ctx.id, user_id, for_update=True)
    if member is not None and member.role == "owner":
        raise Conflict("The project owner's role cannot be changed")
    if member is None:
        if get_member_role(session, ctx.workspace_id, user_id) is None:
            raise ValidationFailed("Project roles can only be granted to members of this workspace")
        member = ProjectMember(project_id=ctx.id, workspace_id=ctx.workspace_id, user_id=user_id, role=role)
        repo.add(session, member)
    else:
        member.role = role
    session.commit()
    return _members_out(session, [member])[0]


def remove_member(session: Session, ctx: ProjectContext, user_id: uuid.UUID) -> None:
    _require(ctx, "admin", "manage members")
    member = repo.get_membership(session, ctx.id, user_id, for_update=True)
    if member is None:
        raise NotFound("Project member not found")
    if member.role == "owner":
        raise Conflict("The project owner cannot be removed")
    session.delete(member)
    session.commit()
