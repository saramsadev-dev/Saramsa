from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator

from app.core.schemas import ApiModel, EmailAddress

Role = Literal["owner", "admin", "member", "viewer"]
AssignableRole = Literal["admin", "member", "viewer"]
InviteStatus = Literal["pending", "expired", "accepted", "revoked"]


class WorkspaceOut(ApiModel):
    id: uuid.UUID
    name: str
    description: str
    role: Role
    is_default: bool
    created_at: datetime


class WorkspaceCreate(ApiModel):
    name: str = Field(max_length=255)
    description: str = Field("", max_length=5000)

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Workspace name cannot be empty")
        return value


class WorkspaceUpdate(ApiModel):
    name: str | None = Field(None, max_length=255)
    description: str | None = Field(None, max_length=5000)

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, value: str | None) -> str | None:
        if value is not None:
            value = value.strip()
            if not value:
                raise ValueError("Workspace name cannot be empty")
        return value


class MemberOut(ApiModel):
    user_id: uuid.UUID
    email: str
    first_name: str
    last_name: str
    role: Role
    joined_at: datetime


class MemberRoleUpdate(ApiModel):
    role: AssignableRole


class OwnershipTransfer(ApiModel):
    user_id: uuid.UUID


class InviteCreate(ApiModel):
    email: EmailAddress
    role: AssignableRole = "member"


class InviteOut(ApiModel):
    id: uuid.UUID
    email: str
    role: Role
    status: InviteStatus
    expires_at: datetime
    invited_by_id: uuid.UUID | None
    created_at: datetime


class InviteCreated(InviteOut):
    """Returned once, to the inviter: the link is also emailed, but can be copied if delivery fails."""

    invite_url: str
    email_sent: bool


class InviteWorkspace(ApiModel):
    id: uuid.UUID
    name: str


class InvitePreview(ApiModel):
    email: str
    role: Role
    workspace: InviteWorkspace
    expires_at: datetime
