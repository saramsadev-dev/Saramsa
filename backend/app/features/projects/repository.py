from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import and_, case, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.features.projects.models import ROLES, Project, ProjectMember, ProjectView

_ROLE_ORDER = case({role: rank for rank, role in enumerate(ROLES)}, value=ProjectMember.role, else_=len(ROLES))


def add(session: Session, obj) -> None:
    session.add(obj)
    session.flush()


def get_project(session: Session, project_id: uuid.UUID) -> Project | None:
    return session.get(Project, project_id)


def get_membership(
    session: Session, project_id: uuid.UUID, user_id: uuid.UUID, *, for_update: bool = False
) -> ProjectMember | None:
    query = select(ProjectMember).where(ProjectMember.project_id == project_id, ProjectMember.user_id == user_id)
    if for_update:
        query = query.with_for_update()
    return session.scalars(query).first()


def get_last_viewed(session: Session, project_id: uuid.UUID, user_id: uuid.UUID) -> datetime | None:
    return session.scalar(
        select(ProjectView.viewed_at).where(ProjectView.project_id == project_id, ProjectView.user_id == user_id)
    )


def list_projects_for_user(
    session: Session,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    all_projects: bool,
    q: str | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> tuple[list[tuple[Project, str | None, datetime | None]], int]:
    """(project, the user's project role, when they last viewed it) for the workspace's
    projects: every project when ``all_projects``, else only those the user has a role in;
    ``q`` keeps names containing it (case-insensitive). Most recently viewed first;
    never-viewed projects after, newest first. Returns one page and the filtered total."""
    conditions = [Project.workspace_id == workspace_id]
    if not all_projects:
        conditions.append(ProjectMember.id.is_not(None))
    if q:
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        conditions.append(Project.name.ilike(f"%{escaped}%", escape="\\"))
    base = (
        select(Project, ProjectMember.role, ProjectView.viewed_at)
        .outerjoin(ProjectMember, and_(ProjectMember.project_id == Project.id, ProjectMember.user_id == user_id))
        .outerjoin(ProjectView, and_(ProjectView.project_id == Project.id, ProjectView.user_id == user_id))
        .where(*conditions)
    )
    total = session.scalar(select(func.count()).select_from(base.subquery())) or 0
    query = base.order_by(ProjectView.viewed_at.desc().nulls_last(), Project.created_at.desc(), Project.id)
    if limit is not None:
        query = query.limit(limit)
    rows = session.execute(query.offset(offset))
    return [(p, role, viewed_at) for p, role, viewed_at in rows], total


def get_projects(session: Session, project_ids: list[uuid.UUID]) -> list[Project]:
    if not project_ids:
        return []
    return list(session.scalars(select(Project).where(Project.id.in_(project_ids))))


def member_roles(session: Session, project_ids: list[uuid.UUID], user_id: uuid.UUID) -> dict[uuid.UUID, str]:
    """The user's project role per project, for those of ``project_ids`` they have a row in."""
    if not project_ids:
        return {}
    rows = session.execute(
        select(ProjectMember.project_id, ProjectMember.role).where(
            ProjectMember.project_id.in_(project_ids), ProjectMember.user_id == user_id
        )
    )
    return {key: value for key, value in rows}


def find_linked_project(
    session: Session, workspace_id: uuid.UUID, provider: str, external_id: str
) -> Project | None:
    """A project in the workspace already linked to this external tracker project."""
    return session.scalars(
        select(Project).where(
            Project.workspace_id == workspace_id,
            Project.external_links.contains([{"provider": provider, "externalId": external_id}]),
        )
    ).first()


def list_members(session: Session, project_id: uuid.UUID) -> list[ProjectMember]:
    return list(
        session.scalars(
            select(ProjectMember)
            .where(ProjectMember.project_id == project_id)
            .order_by(_ROLE_ORDER, ProjectMember.created_at)
        )
    )


def upsert_view(session: Session, project_id: uuid.UUID, user_id: uuid.UUID, viewed_at: datetime) -> None:
    stmt = insert(ProjectView).values(
        id=uuid.uuid4(), project_id=project_id, user_id=user_id, viewed_at=viewed_at, created_at=viewed_at,
        updated_at=viewed_at,
    )
    session.execute(
        stmt.on_conflict_do_update(
            index_elements=[ProjectView.project_id, ProjectView.user_id],
            set_={"viewed_at": stmt.excluded.viewed_at, "updated_at": stmt.excluded.updated_at},
        )
    )
