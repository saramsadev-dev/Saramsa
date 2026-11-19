"""Listing the projects (Jira projects, Azure DevOps projects, Asana projects, Linear teams)
a connected account can see, and the Asana workspace picker."""

from __future__ import annotations

from app.features.integrations.tests.fakes import (
    ASANA,
    AZURE_PROJECTS,
    JIRA_PROJECT_SEARCH,
    LINEAR,
    body,
    connect,
    params,
)
from app.features.workspaces.tests.fixtures import workspace_headers

URL = "/api/v1/integrations"


def test_azure_projects_are_listed_with_browser_urls(client, fake_http, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)
    account_id = connect(client, fake_http, owner, ws, "azure")
    fake_http.reply(
        "GET",
        AZURE_PROJECTS,
        {
            "count": 2,
            "value": [
                {"id": "p1", "name": "Web App", "description": "Main site", "url": "https://dev.azure.com/contoso/_apis/projects/p1"},
                {"id": "p2", "name": "Mobile", "url": "https://dev.azure.com/contoso/_apis/projects/p2"},
            ],
        },
    )

    resp = client.get(f"{URL}/{account_id}/projects", headers=workspace_headers(owner, ws.id))

    assert resp.status_code == 200, resp.text
    assert resp.json()["items"] == [
        {"id": "p1", "name": "Web App", "key": None, "description": "Main site", "url": "https://dev.azure.com/contoso/Web%20App"},
        {"id": "p2", "name": "Mobile", "key": None, "description": "", "url": "https://dev.azure.com/contoso/Mobile"},
    ]
    assert resp.json()["total"] == 2


def test_jira_projects_are_paged_through_and_mapped(client, fake_http, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)
    account_id = connect(client, fake_http, owner, ws, "jira")
    fake_http.reply(
        "GET",
        JIRA_PROJECT_SEARCH,
        {"startAt": 0, "isLast": False, "values": [{"id": "10000", "key": "WEB", "name": "Website", "description": "d"}]},
    )
    fake_http.reply(
        "GET", JIRA_PROJECT_SEARCH, {"startAt": 1, "isLast": True, "values": [{"id": "10001", "key": "APP", "name": "App"}]}
    )

    resp = client.get(f"{URL}/{account_id}/projects", headers=workspace_headers(owner, ws.id))

    assert resp.status_code == 200, resp.text
    assert resp.json()["items"] == [
        {"id": "10000", "key": "WEB", "name": "Website", "description": "d", "url": "https://acme.atlassian.net/browse/WEB"},
        {"id": "10001", "key": "APP", "name": "App", "description": "", "url": "https://acme.atlassian.net/browse/APP"},
    ]
    starts = [params(r).get("startAt") for r in fake_http.sent("GET", JIRA_PROJECT_SEARCH)]
    assert starts == ["0", "1"]


def test_asana_projects_of_the_connected_workspace(client, fake_http, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)
    account_id = connect(client, fake_http, owner, ws, "asana")
    fake_http.reply(
        "GET",
        f"{ASANA}/projects",
        {"data": [{"gid": "a1", "name": "Roadmap", "notes": "Q3"}], "next_page": {"offset": "tok"}},
    )
    fake_http.reply("GET", f"{ASANA}/projects", {"data": [{"gid": "a2", "name": "Bugs"}], "next_page": None})

    resp = client.get(f"{URL}/{account_id}/projects", headers=workspace_headers(owner, ws.id))

    assert resp.status_code == 200, resp.text
    assert resp.json()["items"] == [
        {"id": "a1", "key": None, "name": "Roadmap", "description": "Q3", "url": "https://app.asana.com/0/a1/list"},
        {"id": "a2", "key": None, "name": "Bugs", "description": "", "url": "https://app.asana.com/0/a2/list"},
    ]
    first, second = fake_http.sent("GET", f"{ASANA}/projects")
    assert params(first)["workspace"] == "ws1"
    assert params(first)["archived"] == "false"
    assert "offset" not in params(first)
    assert params(second)["offset"] == "tok"
    assert first.headers["Authorization"] == "Bearer asana-pat"


def test_linear_teams_are_listed_as_projects(client, fake_http, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)
    account_id = connect(client, fake_http, owner, ws, "linear")
    fake_http.reply(
        "POST",
        LINEAR,
        {
            "data": {
                "organization": {"urlKey": "acme"},
                "teams": {"nodes": [{"id": "t1", "key": "ENG", "name": "Engineering", "description": None}]},
            }
        },
    )

    resp = client.get(f"{URL}/{account_id}/projects", headers=workspace_headers(owner, ws.id))

    assert resp.status_code == 200, resp.text
    assert resp.json()["items"] == [
        {"id": "t1", "key": "ENG", "name": "Engineering", "description": "", "url": "https://linear.app/acme/team/ENG"}
    ]
    [request] = fake_http.sent("POST", LINEAR)
    assert "teams" in body(request)["query"]


def test_members_can_list_projects_but_viewers_cannot(client, fake_http, make_user, make_workspace, add_member):
    owner = make_user()
    ws = make_workspace(owner)
    member, viewer = make_user(), make_user()
    add_member(ws.id, member, "member")
    add_member(ws.id, viewer, "viewer")
    account_id = connect(client, fake_http, owner, ws, "azure")
    fake_http.reply("GET", AZURE_PROJECTS, {"count": 0, "value": []})

    assert client.get(f"{URL}/{account_id}/projects", headers=workspace_headers(member, ws.id)).status_code == 200
    assert client.get(f"{URL}/{account_id}/projects", headers=workspace_headers(viewer, ws.id)).status_code == 403


def test_revoked_token_when_listing_is_a_422(client, fake_http, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)
    account_id = connect(client, fake_http, owner, ws, "azure")
    fake_http.reply("GET", AZURE_PROJECTS, {}, status=401)

    resp = client.get(f"{URL}/{account_id}/projects", headers=workspace_headers(owner, ws.id))

    assert resp.status_code == 422
    assert "Azure DevOps rejected the credentials" in resp.json()["error"]["message"]


def test_slack_account_has_no_projects(client, fake_http, make_user, make_workspace, slack_account):
    owner = make_user()
    ws = make_workspace(owner)
    account_id = slack_account(ws.id, owner)

    resp = client.get(f"{URL}/{account_id}/projects", headers=workspace_headers(owner, ws.id))

    assert resp.status_code == 422
    assert fake_http.requests == []


def test_asana_workspaces_for_a_token(client, fake_http, make_user, make_workspace, add_member):
    owner = make_user()
    ws = make_workspace(owner)
    member = make_user()
    add_member(ws.id, member)
    fake_http.reply(
        "GET",
        f"{ASANA}/workspaces",
        {"data": [{"gid": "ws1", "name": "Acme"}, {"gid": "ws2", "name": "Side"}], "next_page": None},
    )

    resp = client.post(f"{URL}/asana-workspaces", headers=workspace_headers(owner, ws.id), json={"token": "asana-pat"})
    denied = client.post(f"{URL}/asana-workspaces", headers=workspace_headers(member, ws.id), json={"token": "asana-pat"})

    assert resp.status_code == 200, resp.text
    assert resp.json()["items"] == [{"id": "ws1", "name": "Acme"}, {"id": "ws2", "name": "Side"}]
    assert fake_http.sent("GET", f"{ASANA}/workspaces")[0].headers["Authorization"] == "Bearer asana-pat"
    assert denied.status_code == 403
