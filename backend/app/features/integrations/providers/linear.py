"""Linear (GraphQL) with a personal API key. Linear teams play the role of projects."""

from __future__ import annotations

from app.core.errors import UpstreamError
from app.features.integrations.providers._http import ProviderRejected, raise_for, send
from app.features.integrations.providers.base import (
    Connection,
    ExternalProject,
    ExternalRef,
    WorkItemPayload,
    description_with_acceptance,
)

LABEL = "Linear"
API = "https://api.linear.app/graphql"
# Linear priorities: 0 none, 1 urgent, 2 high, 3 medium, 4 low.
_PRIORITIES = {"critical": 1, "high": 2, "medium": 3, "low": 4}

_VIEWER = "query { viewer { id name email } organization { id name urlKey } }"
_TEAMS = "query { organization { urlKey } teams(first: 250) { nodes { id key name description } } }"
_ISSUE_CREATE = (
    "mutation IssueCreate($input: IssueCreateInput!) {"
    " issueCreate(input: $input) { success issue { id identifier url } } }"
)


def _is_auth_error(error: dict) -> bool:
    extensions = error.get("extensions") or {}
    kind = f"{extensions.get('code', '')} {extensions.get('type', '')}".lower()
    return "authentication" in kind


class LinearClient:
    provider = "linear"

    def __init__(self, token: str) -> None:
        self._headers = {"Authorization": token, "Content-Type": "application/json", "Accept": "application/json"}

    def _graphql(self, query: str, variables: dict | None = None) -> dict:
        response = send(LABEL, "POST", API, headers=self._headers, json={"query": query, "variables": variables or {}})
        try:
            errors = response.json().get("errors") or []
        except ValueError:
            errors = []
        if errors:
            if any(_is_auth_error(e) for e in errors) or response.status_code == 401:
                raise ProviderRejected(f"{LABEL} rejected the credentials: check the API key and try again")
            message = "; ".join(str(e.get("message", "")) for e in errors)
            if response.status_code >= 500:
                raise UpstreamError(f"{LABEL} failed: {message}")
            raise ProviderRejected(f"{LABEL} rejected the request: {message}")
        raise_for(LABEL, response)
        return response.json().get("data") or {}

    def test_connection(self) -> Connection:
        data = self._graphql(_VIEWER)
        organization = data.get("organization") or {}
        name = organization.get("name", "")
        return Connection(
            display_name=f"{name or 'Linear'} (Linear)",
            config={
                "workspaceName": name,
                "urlKey": organization.get("urlKey", ""),
                "userName": (data.get("viewer") or {}).get("name", ""),
            },
        )

    def list_projects(self) -> list[ExternalProject]:
        data = self._graphql(_TEAMS)
        url_key = (data.get("organization") or {}).get("urlKey") or ""
        return [
            ExternalProject(
                id=team["id"],
                key=team.get("key"),
                name=team.get("name", ""),
                description=team.get("description") or "",
                # The short https://linear.app/team/<key> form 404s; team URLs need the workspace urlKey.
                url=f"https://linear.app/{url_key}/team/{team.get('key')}" if url_key else "https://linear.app/",
            )
            for team in ((data.get("teams") or {}).get("nodes") or [])
        ]

    def create_work_item(self, project_ref: str, payload: WorkItemPayload) -> ExternalRef:
        variables = {
            "input": {
                "teamId": project_ref,
                "title": payload.title,
                "description": description_with_acceptance(payload),
                "priority": _PRIORITIES[payload.priority],
            }
        }
        result = self._graphql(_ISSUE_CREATE, variables).get("issueCreate") or {}
        issue = result.get("issue")
        if not result.get("success") or not issue:
            raise ProviderRejected(f"{LABEL} did not create the issue")
        return ExternalRef(id=issue["id"], key=issue.get("identifier"), url=issue.get("url", ""))
