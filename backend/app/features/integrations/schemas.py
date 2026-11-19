from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal, Union

from pydantic import Field, StringConstraints

from app.core.schemas import ApiModel, EmailAddress

Provider = Literal["azure", "jira", "asana", "linear", "slack"]
Token = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4096)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


class AzureAccountCreate(ApiModel):
    provider: Literal["azure"]
    #: The Azure DevOps organization (``contoso`` in dev.azure.com/contoso).
    organization: Name
    token: Token


class JiraAccountCreate(ApiModel):
    provider: Literal["jira"]
    #: ``acme``, ``acme.atlassian.net`` or the site URL.
    domain: Name
    email: EmailAddress
    token: Token


class AsanaAccountCreate(ApiModel):
    provider: Literal["asana"]
    token: Token
    #: The Asana workspace to work in (from ``POST /integrations/asana-workspaces``).
    workspace_gid: Name


class LinearAccountCreate(ApiModel):
    provider: Literal["linear"]
    token: Token


AccountCreate = Annotated[
    Union[AzureAccountCreate, JiraAccountCreate, AsanaAccountCreate, LinearAccountCreate],
    Field(discriminator="provider"),
]


class IntegrationAccountOut(ApiModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    provider: Provider
    display_name: str
    #: Non-secret settings: organization / domain + email / workspace / team. Never credentials.
    config: dict
    created_by_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class ConnectionTestOut(ApiModel):
    ok: bool
    message: str


class ExternalProjectOut(ApiModel):
    #: What a project's external link stores as ``externalId`` and pushes target.
    id: str
    name: str
    #: Jira project key / Linear team key; null elsewhere.
    key: str | None
    url: str
    description: str


class AsanaWorkspacesRequest(ApiModel):
    token: Token


class AsanaWorkspaceOut(ApiModel):
    id: str
    name: str


class SlackOAuthStartOut(ApiModel):
    #: Send the browser here to install the Slack app.
    authorize_url: str


class SlackChannelOut(ApiModel):
    id: str
    name: str
    is_private: bool
    member_count: int
