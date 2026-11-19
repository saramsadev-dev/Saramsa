"""Integrations: a workspace's connections to work trackers (Jira, Azure DevOps, Asana, Linear,
by API token) and Slack (OAuth), and the provider clients other slices call through them.

Public interface for other slices. Every call names the workspace that must own the
account (404 otherwise), so a link copied across workspaces can't reach another tenant:

- ``find_account(session, workspace_id, provider) -> IntegrationAccountInfo | None``: the
  workspace's account for ``"azure" | "jira" | "asana" | "linear" | "slack"``.
- ``get_tracker_client(session, account_id, *, workspace_id) -> TrackerClient`` with
  ``test_connection()``, ``list_projects() -> list[ExternalProject]`` and
  ``create_work_item(project_ref, WorkItemPayload) -> ExternalRef``. A Slack account is 422.
- ``push_work_item(session, account_id, project_ref, payload, *, workspace_id) -> ExternalRef``:
  create a work item. ``project_ref`` is the tracker project's id, i.e. the ``externalId`` of a
  project's external link (Linear: the team id).
- ``fetch_channel_messages(session, account_id, channel_id, since=None, *, workspace_id)
  -> list[SlackMessage]``: people's messages in a Slack channel after ``since``, newest first.
- Provider failures: ``ProviderRejected`` (422 ``provider_rejected``: bad credentials, missing
  permission, invalid input) and ``UpstreamError`` (502: provider down, rate limited).
"""

from app.features.integrations.providers._http import ProviderRejected
from app.features.integrations.providers.base import (
    ExternalProject,
    ExternalRef,
    TrackerClient,
    WorkItemPayload,
)
from app.features.integrations.providers.slack import SlackMessage
from app.features.integrations.service import (
    IntegrationAccountInfo,
    fetch_channel_messages,
    find_account,
    get_tracker_client,
    push_work_item,
)

__all__ = [
    "ExternalProject",
    "ExternalRef",
    "IntegrationAccountInfo",
    "ProviderRejected",
    "SlackMessage",
    "TrackerClient",
    "WorkItemPayload",
    "fetch_channel_messages",
    "find_account",
    "get_tracker_client",
    "push_work_item",
]
