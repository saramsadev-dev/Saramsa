"""Project tables: projects, their members (project-level roles) and per-user last views."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, ForeignKeyConstraint, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin, utcnow

#: Project roles, most to least privileged. The creator is the owner; ownership never moves.
ROLES = ("owner", "admin", "editor", "viewer")
#: Roles a project admin may grant.
ASSIGNABLE_ROLES = ("admin", "editor", "viewer")
#: External trackers a project can be linked to.
PROVIDERS = ("azure", "jira", "asana", "linear")
STATUSES = ("active", "archived")


class Project(TimestampMixin, Base):
    __tablename__ = "projects"
    __table_args__ = (
        # Target of the composite key on project_members, so a member row always
        # carries the workspace its project belongs to.
        UniqueConstraint("id", "workspace_id", name="uq_projects_id_workspace"),
        Index("ix_projects_workspace_created", "workspace_id", "created_at"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="active")
    # [{provider, externalId, externalKey, url, integrationAccountId}]: the tracker
    # projects this project is linked to (work items are pushed there).
    external_links: Mapped[list] = mapped_column(JSONB, default=list)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class ProjectMember(TimestampMixin, Base):
    """A user's role in one project. Workspace owners and admins get ``admin`` without a row.

    Both composite keys cascade: deleting the project, or removing the user from
    the workspace, deletes the row.
    """

    __tablename__ = "project_members"
    __table_args__ = (
        UniqueConstraint("project_id", "user_id"),
        ForeignKeyConstraint(
            ["project_id", "workspace_id"], ["projects.id", "projects.workspace_id"], ondelete="CASCADE"
        ),
        ForeignKeyConstraint(
            ["workspace_id", "user_id"],
            ["workspace_members.workspace_id", "workspace_members.user_id"],
            ondelete="CASCADE",
        ),
        Index("ix_project_members_user", "user_id"),
    )

    project_id: Mapped[uuid.UUID]
    workspace_id: Mapped[uuid.UUID]
    user_id: Mapped[uuid.UUID]
    role: Mapped[str] = mapped_column(String(16))


class ProjectView(TimestampMixin, Base):
    """When a user last opened a project; drives the "recently viewed" list order."""

    __tablename__ = "project_views"
    __table_args__ = (UniqueConstraint("project_id", "user_id"),)

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    viewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
