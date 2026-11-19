"""Connected accounts (Jira, Azure DevOps, Asana, Linear by API token; Slack by OAuth) and the
provider calls other slices make through them.

A workspace has at most one account per provider; connecting a provider again replaces
the credentials. Credentials are checked against the provider before they are stored,
stored encrypted (``crypto.py``) and never returned. Owners and admins connect, test and
remove accounts; members (not viewers) may browse an account's projects and channels.
"""

from __future__ import annotations

import logging
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import urlencode

from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import utcnow
from app.core.errors import AppError, Conflict, Forbidden, NotFound, UpstreamError, ValidationFailed
from app.features.integrations import repository as repo
from app.features.integrations.crypto import CredentialsUnreadable, decrypt_credentials, encrypt_credentials
from app.features.integrations.models import TRACKERS, IntegrationAccount, OAuthState
from app.features.integrations.providers import build_client, slack
from app.features.integrations.providers._http import ProviderRejected
from app.features.integrations.providers.asana import AsanaClient
from app.features.integrations.providers.azure_devops import AzureDevOpsClient
from app.features.integrations.providers.base import Connection, ExternalRef, TrackerClient, WorkItemPayload
from app.features.integrations.providers.jira import JiraClient
from app.features.integrations.providers.linear import LinearClient
from app.features.integrations.providers.slack import SlackClient, SlackMessage
from app.features.integrations.schemas import (
    AccountCreate,
    AsanaAccountCreate,
    AsanaWorkspaceOut,
    AzureAccountCreate,
    ConnectionTestOut,
    ExternalProjectOut,
    IntegrationAccountOut,
    JiraAccountCreate,
    SlackChannelOut,
    SlackOAuthStartOut,
)
from app.features.workspaces import WorkspaceContext, get_member_role

logger = logging.getLogger(__name__)

OAUTH_STATE_TTL = timedelta(minutes=15)


class IntegrationNotConfigured(AppError):
    status_code, code, default_message = 503, "integration_not_configured", "This integration is not configured"


@dataclass(frozen=True)
class IntegrationAccountInfo:
    """An account as other slices see it (no credentials)."""

    id: uuid.UUID
    workspace_id: uuid.UUID
    provider: str
    display_name: str
    config: dict


def _out(account: IntegrationAccount) -> IntegrationAccountOut:
    return IntegrationAccountOut.model_validate(account)


def _info(account: IntegrationAccount) -> IntegrationAccountInfo:
    return IntegrationAccountInfo(
        id=account.id,
        workspace_id=account.workspace_id,
        provider=account.provider,
        display_name=account.display_name,
        config=dict(account.config),
    )


def _account_or_404(session: Session, workspace_id: uuid.UUID, account_id: uuid.UUID) -> IntegrationAccount:
    account = repo.get_account(session, workspace_id, account_id)
    if account is None:
        raise NotFound("Integration not found")
    return account


def _client(account: IntegrationAccount):
    return build_client(account.provider, account.config, decrypt_credentials(account.credentials))


def _require_member(ctx: WorkspaceContext) -> None:
    if not ctx.has_role("member"):
        raise Forbidden("Workspace viewers cannot use integrations")


def _store(
    session: Session, workspace_id: uuid.UUID, user_id: uuid.UUID, provider: str, connection: Connection, token: str
) -> tuple[IntegrationAccount, bool]:
    """Create the workspace's account for ``provider``, or replace its credentials and settings."""
    account = repo.get_account_by_provider(session, workspace_id, provider, for_update=True)
    created = account is None
    if created:
        account = IntegrationAccount(workspace_id=workspace_id, provider=provider, created_by_id=user_id)
    account.display_name = connection.display_name[:255]
    account.config = connection.config
    account.credentials = encrypt_credentials({"token": token})
    try:
        repo.add(session, account)
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise Conflict(f"Another {provider} connection was saved at the same time; try again") from exc
    return account, created


# --- Accounts ----------------------------------------------------------------------


def list_accounts(session: Session, ctx: WorkspaceContext) -> list[IntegrationAccountOut]:
    return [_out(a) for a in repo.list_accounts(session, ctx.id)]


def _client_for_new_account(body: AccountCreate) -> TrackerClient:
    if isinstance(body, AzureAccountCreate):
        return AzureDevOpsClient(body.organization, body.token)
    if isinstance(body, JiraAccountCreate):
        return JiraClient(body.domain, body.email, body.token)
    if isinstance(body, AsanaAccountCreate):
        return AsanaClient(body.token, body.workspace_gid)
    return LinearClient(body.token)


def connect_account(session: Session, ctx: WorkspaceContext, body: AccountCreate) -> tuple[IntegrationAccountOut, bool]:
    """Check the credentials with the provider, then store them. Returns (account, created)."""
    connection = _client_for_new_account(body).test_connection()
    account, created = _store(session, ctx.id, ctx.user.id, body.provider, connection, body.token)
    return _out(account), created


def delete_account(session: Session, ctx: WorkspaceContext, account_id: uuid.UUID) -> None:
    session.delete(_account_or_404(session, ctx.id, account_id))
    session.commit()


def test_account(session: Session, ctx: WorkspaceContext, account_id: uuid.UUID) -> ConnectionTestOut:
    """Check the stored credentials still work. A failure is a result (``ok: false``), not an error."""
    account = _account_or_404(session, ctx.id, account_id)
    try:
        connection = _client(account).test_connection()
    except (ProviderRejected, UpstreamError, CredentialsUnreadable) as exc:
        return ConnectionTestOut(ok=False, message=exc.message)
    return ConnectionTestOut(ok=True, message=f"Connected to {connection.display_name}")


def list_external_projects(session: Session, ctx: WorkspaceContext, account_id: uuid.UUID) -> list[ExternalProjectOut]:
    """The projects (Linear: teams) the account can see; their ``id`` goes into a project's external link."""
    _require_member(ctx)
    account = _account_or_404(session, ctx.id, account_id)
    if account.provider not in TRACKERS:
        raise ValidationFailed("Only work tracker integrations have projects")
    projects = _client(account).list_projects()
    return [
        ExternalProjectOut(id=p.id, name=p.name, key=p.key, url=p.url, description=p.description) for p in projects
    ]


def list_asana_workspaces(token: str) -> list[AsanaWorkspaceOut]:
    """Asana workspaces a token can see, to pick one before connecting Asana."""
    return [AsanaWorkspaceOut(id=gid, name=name) for gid, name in AsanaClient(token).list_workspaces()]


# --- Slack ------------------------------------------------------------------------


def start_slack_install(session: Session, ctx: WorkspaceContext) -> SlackOAuthStartOut:
    """Record a single-use OAuth state and return Slack's install URL."""
    settings = get_settings()
    if not (settings.slack_client_id and settings.slack_client_secret and settings.slack_redirect_uri):
        raise IntegrationNotConfigured(
            "Slack is not configured: set SLACK_CLIENT_ID, SLACK_CLIENT_SECRET and SLACK_REDIRECT_URI"
        )
    now = utcnow()
    session.execute(delete(OAuthState).where(OAuthState.expires_at <= now))
    state = secrets.token_urlsafe(32)
    repo.add(
        session,
        OAuthState(state=state, provider="slack", workspace_id=ctx.id, user_id=ctx.user.id, expires_at=now + OAUTH_STATE_TTL),
    )
    session.commit()
    url = slack.authorize_url(settings.slack_client_id, settings.slack_redirect_uri, state, settings.slack_team_id)
    return SlackOAuthStartOut(authorize_url=url)


def finish_slack_install(session: Session, *, state: str, code: str, error: str) -> str:
    """Handle Slack's redirect back; returns the frontend URL to send the browser to.

    The state must be one we issued, unexpired and unused, and the user who started the
    install must still be an owner or admin of the workspace.
    """
    settings = get_settings()

    def frontend(**query: str) -> str:
        return f"{settings.frontend_base_url.rstrip('/')}/settings?{urlencode(query)}"

    pending = repo.take_oauth_state(session, state, "slack") if state else None
    session.commit()
    if pending is None or pending.expires_at <= utcnow():
        return frontend(slack_error="invalid_state")
    if error or not code:
        return frontend(slack_error="access_denied" if error == "access_denied" else "oauth_failed")
    if get_member_role(session, pending.workspace_id, pending.user_id) not in ("owner", "admin"):
        return frontend(slack_error="forbidden")
    if not (settings.slack_client_id and settings.slack_client_secret and settings.slack_redirect_uri):
        return frontend(slack_error="not_configured")
    try:
        install = slack.exchange_code(
            settings.slack_client_id, settings.slack_client_secret, code, settings.slack_redirect_uri
        )
    except (ProviderRejected, UpstreamError) as exc:
        logger.warning("Slack OAuth code exchange failed: %s", exc.message)
        return frontend(slack_error="oauth_failed")
    connection = Connection(
        display_name=f"{install.team_name or 'Slack'} (Slack)",
        config={"teamId": install.team_id, "teamName": install.team_name},
    )
    _store(session, pending.workspace_id, pending.user_id, "slack", connection, install.bot_token)
    return frontend(slack_connected="true")


def _slack_client(account: IntegrationAccount) -> SlackClient:
    if account.provider != "slack":
        raise ValidationFailed("This is not a Slack integration")
    return _client(account)


def list_slack_channels(session: Session, ctx: WorkspaceContext, account_id: uuid.UUID) -> list[SlackChannelOut]:
    _require_member(ctx)
    client = _slack_client(_account_or_404(session, ctx.id, account_id))
    return [
        SlackChannelOut(id=c.id, name=c.name, is_private=c.is_private, member_count=c.member_count)
        for c in client.list_channels()
    ]


# --- Used by other slices -------------------------------------------------------------


def find_account(session: Session, workspace_id: uuid.UUID, provider: str) -> IntegrationAccountInfo | None:
    """The workspace's account for ``provider``, if connected."""
    account = repo.get_account_by_provider(session, workspace_id, provider)
    return _info(account) if account else None


def get_tracker_client(session: Session, account_id: uuid.UUID, *, workspace_id: uuid.UUID) -> TrackerClient:
    """A ready client for the workspace's tracker account. 404 if the account is not in
    ``workspace_id``; 422 if it is not a tracker (Slack)."""
    account = _account_or_404(session, workspace_id, account_id)
    if account.provider not in TRACKERS:
        raise ValidationFailed("This integration is not a work tracker")
    return _client(account)


def push_work_item(
    session: Session, account_id: uuid.UUID, project_ref: str, payload: WorkItemPayload, *, workspace_id: uuid.UUID
) -> ExternalRef:
    """Create ``payload`` in the tracker project ``project_ref`` (an external link's ``externalId``)."""
    return get_tracker_client(session, account_id, workspace_id=workspace_id).create_work_item(project_ref, payload)


def fetch_channel_messages(
    session: Session,
    account_id: uuid.UUID,
    channel_id: str,
    since: datetime | None = None,
    *,
    workspace_id: uuid.UUID,
) -> list[SlackMessage]:
    """People's messages in a Slack channel posted after ``since`` (all when None), newest first."""
    client = _slack_client(_account_or_404(session, workspace_id, account_id))
    return client.fetch_channel_messages(channel_id, since)
