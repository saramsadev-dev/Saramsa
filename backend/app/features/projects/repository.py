from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import and_, case, select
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
    session: Session, workspace_id: uuid.UUID, user_id: uuid.UUID, *, all_projects: bool
) -> list[tuple[Project, str | None, datetime | None]]:
    """(project, the user's project role, when they last viewed it) for the workspace's
    projects: every project when ``all_projects``, else only those the user has a role in.
    Most recently viewed first; never-viewed projects after, newest first."""
    query = (
        select(Project, ProjectMember.role, ProjectView.viewed_at)
        .outerjoin(ProjectMember, and_(ProjectMember.project_id == Project.id, ProjectMember.user_id == user_id))
        .outerjoin(ProjectView, and_(ProjectView.project_id == Project.id, ProjectView.user_id == user_id))
        .where(Project.workspace_id == workspace_id)
        .order_by(ProjectView.viewed_at.desc().nulls_last(), Project.created_at.desc())
    )
    if not all_projects:
        query = query.where(ProjectMember.id.is_not(None))
    return [(p, role, viewed_at) for p, role, viewed_at in session.execute(query)]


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
