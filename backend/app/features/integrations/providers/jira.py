"""Jira Cloud (REST API v3) with an Atlassian account email + API token (Basic auth)."""

from __future__ import annotations

import base64
import re

from app.features.integrations.providers._http import ProviderRejected, raise_for, send
from app.features.integrations.providers.base import (
    Connection,
    ExternalProject,
    ExternalRef,
    WorkItemPayload,
    clean_tags,
    description_with_acceptance,
)

LABEL = "Jira"
_ISSUE_TYPES = {"task": "Task", "bug": "Bug", "story": "Story", "feature": "Story"}
_PRIORITIES = {"critical": "Highest", "high": "High", "medium": "Medium", "low": "Low"}


def normalize_domain(domain: str) -> str:
    """``acme``, ``acme.atlassian.net`` or ``https://acme.atlassian.net/`` → ``acme.atlassian.net``."""
    host = re.sub(r"^https?://", "", domain.strip(), flags=re.IGNORECASE).split("/")[0].lower()
    return host if "." in host else f"{host}.atlassian.net"


def _adf(text: str) -> dict | None:
    """Plain text as an Atlassian Document (v3 rejects plain-string descriptions)."""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    if not paragraphs:
        return None
    return {
        "type": "doc",
        "version": 1,
        "content": [{"type": "paragraph", "content": [{"type": "text", "text": p}]} for p in paragraphs],
    }


class JiraClient:
    provider = "jira"

    def __init__(self, domain: str, email: str, token: str) -> None:
        self.domain = normalize_domain(domain)
        self.email = email
        basic = base64.b64encode(f"{email}:{token}".encode()).decode()
        self._headers = {"Authorization": f"Basic {basic}", "Accept": "application/json"}

    def _url(self, path: str) -> str:
        return f"https://{self.domain}{path}"

    def test_connection(self) -> Connection:
        response = send(LABEL, "GET", self._url("/rest/api/3/myself"), headers=self._headers)
        if response.status_code == 404:
            raise ProviderRejected(f'Jira site "{self.domain}" was not found')
        raise_for(LABEL, response)
        user = response.json()
        return Connection(
            display_name=f"{self.domain} (Jira)",
            config={"domain": self.domain, "email": self.email, "userName": user.get("displayName") or self.email},
        )

    def list_projects(self) -> list[ExternalProject]:
        projects: list[ExternalProject] = []
        start = 0
        while True:
            response = send(
                LABEL,
                "GET",
                self._url("/rest/api/3/project/search"),
                headers=self._headers,
                params={"startAt": start, "maxResults": 50},
            )
            raise_for(LABEL, response)
            page = response.json()
            values = page.get("values") or []
            projects += [
                ExternalProject(
                    id=str(p["id"]),
                    key=p.get("key"),
                    name=p.get("name", ""),
                    description=p.get("description") or "",
                    url=self._url(f"/browse/{p.get('key')}"),
                )
                for p in values
            ]
            if page.get("isLast", True) or not values:
                return projects
            start += len(values)

    def create_work_item(self, project_ref: str, payload: WorkItemPayload) -> ExternalRef:
        fields: dict = {
            "project": {"id": project_ref},
            "summary": payload.title,
            "issuetype": {"name": _ISSUE_TYPES[payload.type]},
            "priority": {"name": _PRIORITIES[payload.priority]},
            # Jira labels cannot contain whitespace.
            "labels": [re.sub(r"\s+", "-", tag) for tag in clean_tags(payload.tags)],
        }
        description = _adf(description_with_acceptance(payload))
        if description:
            fields["description"] = description
        response = send(LABEL, "POST", self._url("/rest/api/3/issue"), headers=self._headers, json={"fields": fields})
        raise_for(LABEL, response)
        issue = response.json()
        return ExternalRef(id=str(issue["id"]), key=issue.get("key"), url=self._url(f"/browse/{issue.get('key')}"))
