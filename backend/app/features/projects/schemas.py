from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator

from app.core.schemas import ApiModel

Role = Literal["owner", "admin", "editor", "viewer"]
AssignableRole = Literal["admin", "editor", "viewer"]
Provider = Literal["azure", "jira", "asana", "linear"]
Status = Literal["active", "archived"]


def _clean_name(value: str | None) -> str | None:
    if value is not None:
        value = value.strip()
        if not value:
            raise ValueError("Project name cannot be empty")
    return value


class ExternalLink(ApiModel):
    """A tracker project this project is linked to."""

    provider: Provider
    external_id: str = Field(min_length=1, max_length=255)
    external_key: str | None = Field(None, max_length=255)
    url: str = Field("", max_length=2048)
    integration_account_id: uuid.UUID | None = None


class ProjectOut(ApiModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    description: str
    status: Status
    external_links: list[ExternalLink]
    #: The caller's effective role in this project.
    role: Role
    #: When the caller last opened this project (null if never).
    last_viewed_at: datetime | None
    #: Whether the caller may delete this project (workspace owner/admin, or its creator).
    can_delete: bool
    created_at: datetime
    updated_at: datetime


class ProjectCreate(ApiModel):
    name: str = Field(max_length=255)
    description: str = Field("", max_length=5000)
    external_links: list[ExternalLink] = Field(default_factory=list)

    _name = field_validator("name")(_clean_name)


class ProjectUpdate(ApiModel):
    name: str | None = Field(None, max_length=255)
    description: str | None = Field(None, max_length=5000)
    status: Status | None = None
    external_links: list[ExternalLink] | None = None

    _name = field_validator("name")(_clean_name)


class ProjectMemberOut(ApiModel):
    user_id: uuid.UUID
    email: str
    first_name: str
    last_name: str
    role: Role
    added_at: datetime


class ProjectMemberRole(ApiModel):
    role: AssignableRole
