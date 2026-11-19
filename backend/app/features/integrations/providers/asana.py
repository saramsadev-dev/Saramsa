"""Asana with a personal access token, scoped to one Asana workspace. Push only: no inbound sync."""

from __future__ import annotations

from collections.abc import Iterator

from app.features.integrations.providers._http import ProviderRejected, raise_for, send
from app.features.integrations.providers.base import (
    Connection,
    ExternalProject,
    ExternalRef,
    WorkItemPayload,
    clean_tags,
    description_with_acceptance,
)

LABEL = "Asana"
API = "https://app.asana.com/api/1.0"


class AsanaClient:
    provider = "asana"

    def __init__(self, token: str, workspace_gid: str = "") -> None:
        self.workspace_gid = workspace_gid
        self._headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}

    def _paged(self, path: str, params: dict) -> Iterator[dict]:
        offset: str | None = None
        while True:
            response = send(
                LABEL,
                "GET",
                f"{API}{path}",
                headers=self._headers,
                params={**params, "limit": 100, **({"offset": offset} if offset else {})},
            )
            raise_for(LABEL, response)
            page = response.json()
            yield from page.get("data") or []
            offset = (page.get("next_page") or {}).get("offset")
            if not offset:
                return

    def test_connection(self) -> Connection:
        response = send(
            LABEL, "GET", f"{API}/users/me", headers=self._headers, params={"opt_fields": "name,email,workspaces.name"}
        )
        raise_for(LABEL, response)
        user = response.json().get("data") or {}
        workspaces = {w.get("gid"): w.get("name", "") for w in user.get("workspaces") or []}
        if self.workspace_gid not in workspaces:
            raise ProviderRejected(f"This Asana token has no access to workspace {self.workspace_gid}")
        name = workspaces[self.workspace_gid]
        return Connection(
            display_name=f"{name or 'Asana'} (Asana)",
            config={"workspaceGid": self.workspace_gid, "workspaceName": name, "userName": user.get("name", "")},
        )

    def list_workspaces(self) -> list[tuple[str, str]]:
        """(gid, name) of every Asana workspace the token can see."""
        return [(w["gid"], w.get("name", "")) for w in self._paged("/workspaces", {"opt_fields": "name"})]

    def list_projects(self) -> list[ExternalProject]:
        params = {"workspace": self.workspace_gid, "archived": "false", "opt_fields": "name,notes"}
        return [
            ExternalProject(
                id=p["gid"],
                name=p.get("name", ""),
                description=p.get("notes") or "",
                url=f"https://app.asana.com/0/{p['gid']}/list",
            )
            for p in self._paged("/projects", params)
        ]

    def create_work_item(self, project_ref: str, payload: WorkItemPayload) -> ExternalRef:
        details = [f"Type: {payload.type.title()}", f"Priority: {payload.priority.title()}"]
        tags = clean_tags(payload.tags)
        if tags:
            details.append("Tags: " + ", ".join(tags))
        notes = "\n\n".join(part for part in (description_with_acceptance(payload), "\n".join(details)) if part)
        response = send(
            LABEL,
            "POST",
            f"{API}/tasks",
            headers=self._headers,
            params={"opt_fields": "gid,permalink_url"},
            json={"data": {"name": payload.title, "notes": notes, "projects": [project_ref]}},
        )
        raise_for(LABEL, response)
        task = response.json().get("data") or {}
        return ExternalRef(
            id=task["gid"], key=None, url=task.get("permalink_url") or f"https://app.asana.com/0/{project_ref}/{task['gid']}"
        )
