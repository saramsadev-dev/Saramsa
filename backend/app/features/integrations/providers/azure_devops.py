"""Azure DevOps Services with a personal access token (Basic auth, empty user name)."""

from __future__ import annotations

import base64
import html
from urllib.parse import quote

from app.features.integrations.providers._http import ProviderRejected, raise_for, send
from app.features.integrations.providers.base import (
    Connection,
    ExternalProject,
    ExternalRef,
    WorkItemPayload,
    clean_tags,
)

LABEL = "Azure DevOps"
API_VERSION = "7.1"
# Work item types of the Agile process template.
_TYPES = {"task": "Task", "bug": "Bug", "story": "User Story", "feature": "Feature"}
_PRIORITIES = {"critical": 1, "high": 2, "medium": 3, "low": 4}


def _html(text: str) -> str:
    """Plain text for an HTML field (Description, Acceptance Criteria): Azure DevOps renders these
    as HTML, so generated text is escaped (a comment quoted as "<img onerror=...>" stays text) and
    line breaks are kept as <br>."""
    return html.escape(text, quote=False).replace("\r\n", "\n").replace("\n", "<br>")


class AzureDevOpsClient:
    provider = "azure"

    def __init__(self, organization: str, token: str) -> None:
        self.organization = organization.strip()
        basic = base64.b64encode(f":{token}".encode()).decode()
        self._headers = {"Authorization": f"Basic {basic}", "Accept": "application/json"}
        self._base = f"https://dev.azure.com/{quote(self.organization, safe='')}"

    def _get_projects(self, **params):
        response = send(
            LABEL,
            "GET",
            f"{self._base}/_apis/projects",
            headers=self._headers,
            params={"api-version": API_VERSION, **params},
        )
        if response.status_code == 404:
            raise ProviderRejected(f'Azure DevOps organization "{self.organization}" was not found')
        # A bad PAT can get 203 with an HTML sign-in page instead of a 401.
        if response.status_code == 203 or (
            response.status_code < 300 and "json" not in response.headers.get("content-type", "")
        ):
            raise ProviderRejected(f"{LABEL} rejected the credentials: check the token and try again")
        raise_for(LABEL, response)
        return response

    def test_connection(self) -> Connection:
        self._get_projects(**{"$top": 1})
        return Connection(display_name=f"{self.organization} (Azure DevOps)", config={"organization": self.organization})

    def list_projects(self) -> list[ExternalProject]:
        projects: list[ExternalProject] = []
        token: str | None = None
        while True:
            params = {"$top": 100, **({"continuationToken": token} if token else {})}
            response = self._get_projects(**params)
            projects += [
                ExternalProject(
                    id=str(p["id"]),
                    name=p.get("name", ""),
                    description=p.get("description") or "",
                    url=f"{self._base}/{quote(p.get('name', ''))}",
                )
                for p in response.json().get("value") or []
            ]
            token = response.headers.get("x-ms-continuationtoken")
            if not token:
                return projects

    def create_work_item(self, project_ref: str, payload: WorkItemPayload) -> ExternalRef:
        def field(name: str, value) -> dict:
            return {"op": "add", "path": f"/fields/{name}", "value": value}

        document = [field("System.Title", payload.title)]
        if payload.description.strip():
            document.append(field("System.Description", _html(payload.description.strip())))
        if payload.acceptance_criteria.strip():
            document.append(field("Microsoft.VSTS.Common.AcceptanceCriteria", _html(payload.acceptance_criteria.strip())))
        tags = clean_tags(payload.tags)
        if tags:
            document.append(field("System.Tags", "; ".join(tags)))
        document.append(field("Microsoft.VSTS.Common.Priority", _PRIORITIES[payload.priority]))

        url = f"{self._base}/{quote(project_ref, safe='')}/_apis/wit/workitems/${quote(_TYPES[payload.type])}"
        response = send(
            LABEL,
            "POST",
            url,
            headers={**self._headers, "Content-Type": "application/json-patch+json"},
            params={"api-version": API_VERSION},
            json=document,
        )
        raise_for(LABEL, response)
        item = response.json()
        html = ((item.get("_links") or {}).get("html") or {}).get("href")
        return ExternalRef(id=str(item["id"]), key=None, url=html or item.get("url", ""))
