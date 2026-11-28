"""Scripted third-party HTTP for integrations tests.

``FakeHttp`` sits under every provider client as an ``httpx.MockTransport``: our
code and httpx run for real, only the exchange with Jira / Azure DevOps / Asana /
Linear / Slack is scripted. The ``*_ok`` helpers script a successful connection
check for each provider.
"""

from __future__ import annotations

import json
from urllib.parse import parse_qsl

import httpx

SLACK_CLIENT_ID = "111.222"
SLACK_CLIENT_SECRET = "slack-secret"
SLACK_REDIRECT_URI = "https://api.example.test/api/v1/integrations/slack/oauth/callback"

AZURE_PROJECTS = "https://dev.azure.com/contoso/_apis/projects"
JIRA_MYSELF = "https://acme.atlassian.net/rest/api/3/myself"
JIRA_PROJECT_SEARCH = "https://acme.atlassian.net/rest/api/3/project/search"
JIRA_ISSUE = "https://acme.atlassian.net/rest/api/3/issue"
ASANA = "https://app.asana.com/api/1.0"
LINEAR = "https://api.linear.app/graphql"
SLACK = "https://slack.com/api"


class FakeHttp:
    """``reply(method, url, json=..., status=...)`` queues a response for that method and
    URL (query string ignored). Replies are consumed in order; the last one repeats.
    Every request is recorded; ``sent(method, url)`` returns the matching ones.
    ``on_request(request)``, when set, runs first (e.g. to make the provider slow).
    """

    def __init__(self) -> None:
        self.routes: dict[tuple[str, str], list[httpx.Response]] = {}
        self.requests: list[httpx.Request] = []
        self.on_request = None

    def reply(self, method: str, url: str, json: object = None, status: int = 200, headers: dict | None = None):
        response = httpx.Response(status, json=json if json is not None else {}, headers=headers)
        self.routes.setdefault((method.upper(), url), []).append(response)

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.on_request is not None:
            self.on_request(request)
        self.requests.append(request)
        key = (request.method, str(request.url.copy_with(query=None)))
        queue = self.routes.get(key)
        if not queue:
            raise AssertionError(f"Unexpected request {key[0]} {key[1]}")
        return queue.pop(0) if len(queue) > 1 else queue[0]

    def sent(self, method: str, url: str) -> list[httpx.Request]:
        return [r for r in self.requests if (r.method, str(r.url.copy_with(query=None))) == (method.upper(), url)]


def body(request: httpx.Request) -> object:
    return json.loads(request.content)


def form(request: httpx.Request) -> dict[str, str]:
    return dict(parse_qsl(request.content.decode()))


def params(request: httpx.Request) -> dict[str, str]:
    return dict(request.url.params)


# --- Successful connection checks ---------------------------------------------------


def azure_ok(fake: FakeHttp) -> None:
    fake.reply("GET", AZURE_PROJECTS, {"count": 1, "value": [{"id": "p1", "name": "Web"}]})


def jira_ok(fake: FakeHttp) -> None:
    fake.reply("GET", JIRA_MYSELF, {"accountId": "abc", "displayName": "Jo Jira"})


def asana_ok(fake: FakeHttp, workspace_gid: str = "ws1", workspace_name: str = "Acme Asana") -> None:
    fake.reply(
        "GET",
        f"{ASANA}/users/me",
        {"data": {"gid": "u1", "name": "Ann Asana", "workspaces": [{"gid": workspace_gid, "name": workspace_name}]}},
    )


def linear_ok(fake: FakeHttp) -> None:
    fake.reply(
        "POST",
        LINEAR,
        {
            "data": {
                "viewer": {"id": "v1", "name": "Lin Ear", "email": "lin@example.com"},
                "organization": {"id": "o1", "name": "Acme Linear", "urlKey": "acme"},
            }
        },
    )


# --- Connecting accounts through the API ----------------------------------------------

CONNECT = {
    "azure": ({"provider": "azure", "organization": "contoso", "token": "az-pat"}, azure_ok),
    "jira": ({"provider": "jira", "domain": "acme", "email": "jo@acme.com", "token": "jt"}, jira_ok),
    "asana": ({"provider": "asana", "token": "asana-pat", "workspaceGid": "ws1"}, asana_ok),
    "linear": ({"provider": "linear", "token": "lin_key"}, linear_ok),
}


def connect(client, fake: FakeHttp, owner, ws, provider: str) -> str:
    """Connect ``provider`` in ``ws`` as ``owner`` over the API; returns the account id.
    Clears the fake's routes and recorded requests afterwards."""
    from app.features.workspaces.tests.fixtures import workspace_headers

    payload, script_ok = CONNECT[provider]
    script_ok(fake)
    resp = client.post("/api/v1/integrations", headers=workspace_headers(owner, ws.id), json=payload)
    assert resp.status_code == 201, resp.text
    fake.routes.clear()
    fake.requests.clear()
    return resp.json()["id"]
