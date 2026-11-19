"""Provider clients. Each tracker client implements ``TrackerClient``; Slack has its own client.

``build_client(provider, config, credentials)`` makes the client for a stored account
(``config`` is the account's non-secret settings, ``credentials`` the decrypted secrets).
"""

from __future__ import annotations

from app.features.integrations.providers.asana import AsanaClient
from app.features.integrations.providers.azure_devops import AzureDevOpsClient
from app.features.integrations.providers.jira import JiraClient
from app.features.integrations.providers.linear import LinearClient
from app.features.integrations.providers.slack import SlackClient


def build_client(provider: str, config: dict, credentials: dict):
    token = credentials["token"]
    if provider == "azure":
        return AzureDevOpsClient(config["organization"], token)
    if provider == "jira":
        return JiraClient(config["domain"], config["email"], token)
    if provider == "asana":
        return AsanaClient(token, config["workspaceGid"])
    if provider == "linear":
        return LinearClient(token)
    if provider == "slack":
        return SlackClient(token)
    raise ValueError(f"Unknown provider {provider!r}")
