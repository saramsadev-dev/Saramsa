"""Connecting, listing, testing and removing tracker accounts over the HTTP API."""

from __future__ import annotations

import base64

from sqlalchemy import text

from app.features.integrations.tests.fakes import (
    ASANA,
    AZURE_PROJECTS,
    JIRA_MYSELF,
    LINEAR,
    asana_ok,
    azure_ok,
    jira_ok,
    linear_ok,
)
from app.features.workspaces.tests.fixtures import workspace_headers

URL = "/api/v1/integrations"
JIRA_BODY = {"provider": "jira", "domain": "acme", "email": "jo@acme.com", "token": "jira-secret-token"}


def _raw_credentials(db) -> list[str]:
    return list(db.execute(text("select credentials from integration_accounts")).scalars())


def test_admin_connects_jira_and_token_is_encrypted_and_never_returned(client, db, fake_http, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)
    jira_ok(fake_http)

    resp = client.post(URL, headers=workspace_headers(owner, ws.id), json=JIRA_BODY)

    assert resp.status_code == 201, resp.text
    account = resp.json()
    assert account["provider"] == "jira"
    assert account["workspaceId"] == str(ws.id)
    assert account["displayName"] == "acme.atlassian.net (Jira)"
    assert account["config"] == {"domain": "acme.atlassian.net", "email": "jo@acme.com", "userName": "Jo Jira"}
    assert "jira-secret-token" not in resp.text
    assert "credentials" not in account

    # The connection was checked with the submitted credentials (Basic email:token).
    [check] = fake_http.sent("GET", JIRA_MYSELF)
    assert check.headers["Authorization"] == "Basic " + base64.b64encode(b"jo@acme.com:jira-secret-token").decode()

    [stored] = _raw_credentials(db)
    assert stored and "jira-secret-token" not in stored
    assert base64.b64encode(b"jira-secret-token").decode() not in stored

    listed = client.get(URL, headers=workspace_headers(owner, ws.id))
    assert listed.status_code == 200
    assert [a["id"] for a in listed.json()["items"]] == [account["id"]]
    assert "jira-secret-token" not in listed.text


def test_each_tracker_provider_can_be_connected(client, fake_http, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)
    headers = workspace_headers(owner, ws.id)
    azure_ok(fake_http)
    asana_ok(fake_http, "ws1", "Acme Asana")
    linear_ok(fake_http)

    azure = client.post(URL, headers=headers, json={"provider": "azure", "organization": "contoso", "token": "az-pat"})
    asana = client.post(URL, headers=headers, json={"provider": "asana", "token": "asana-pat", "workspaceGid": "ws1"})
    linear = client.post(URL, headers=headers, json={"provider": "linear", "token": "lin_api_key"})

    assert azure.status_code == 201, azure.text
    assert azure.json()["config"] == {"organization": "contoso"}
    assert azure.json()["displayName"] == "contoso (Azure DevOps)"
    [check] = fake_http.sent("GET", AZURE_PROJECTS)
    assert check.headers["Authorization"] == "Basic " + base64.b64encode(b":az-pat").decode()

    assert asana.status_code == 201, asana.text
    assert asana.json()["config"] == {"workspaceGid": "ws1", "workspaceName": "Acme Asana", "userName": "Ann Asana"}
    assert fake_http.sent("GET", f"{ASANA}/users/me")[0].headers["Authorization"] == "Bearer asana-pat"

    assert linear.status_code == 201, linear.text
    assert linear.json()["config"] == {"workspaceName": "Acme Linear", "urlKey": "acme", "userName": "Lin Ear"}
    assert fake_http.sent("POST", LINEAR)[0].headers["Authorization"] == "lin_api_key"

    providers = {a["provider"] for a in client.get(URL, headers=headers).json()["items"]}
    assert providers == {"azure", "asana", "linear"}


def test_rejected_credentials_give_a_clear_422_and_store_nothing(client, db, fake_http, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)
    fake_http.reply("GET", JIRA_MYSELF, {"errorMessages": ["Unauthorized"]}, status=401)

    resp = client.post(URL, headers=workspace_headers(owner, ws.id), json=JIRA_BODY)

    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "provider_rejected"
    assert "Jira rejected the credentials" in resp.json()["error"]["message"]
    assert _raw_credentials(db) == []


def test_unknown_azure_organization_is_a_422(client, fake_http, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)
    fake_http.reply("GET", AZURE_PROJECTS, {"message": "not found"}, status=404)

    resp = client.post(
        URL, headers=workspace_headers(owner, ws.id), json={"provider": "azure", "organization": "contoso", "token": "x"}
    )

    assert resp.status_code == 422
    assert 'organization "contoso" was not found' in resp.json()["error"]["message"]


def test_asana_token_without_the_chosen_workspace_is_rejected(client, fake_http, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)
    asana_ok(fake_http, workspace_gid="other")

    resp = client.post(
        URL, headers=workspace_headers(owner, ws.id), json={"provider": "asana", "token": "pat", "workspaceGid": "ws1"}
    )

    assert resp.status_code == 422
    assert "ws1" in resp.json()["error"]["message"]


def test_linear_graphql_authentication_error_is_rejected(client, fake_http, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)
    fake_http.reply(
        "POST",
        LINEAR,
        {"errors": [{"message": "Authentication required", "extensions": {"code": "AUTHENTICATION_ERROR"}}]},
        status=400,
    )

    resp = client.post(URL, headers=workspace_headers(owner, ws.id), json={"provider": "linear", "token": "bad"})

    assert resp.status_code == 422
    assert "Linear rejected the credentials" in resp.json()["error"]["message"]


def test_provider_outage_is_a_502(client, fake_http, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)
    fake_http.reply("GET", JIRA_MYSELF, {"message": "boom"}, status=503)

    resp = client.post(URL, headers=workspace_headers(owner, ws.id), json=JIRA_BODY)

    assert resp.status_code == 502
    assert resp.json()["error"]["code"] == "upstream_error"


def test_connecting_the_same_provider_again_replaces_the_credentials(client, db, fake_http, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)
    headers = workspace_headers(owner, ws.id)
    jira_ok(fake_http)

    first = client.post(URL, headers=headers, json=JIRA_BODY)
    stored_before = _raw_credentials(db)
    second = client.post(URL, headers=headers, json={**JIRA_BODY, "token": "rotated-token"})

    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]
    assert len(_raw_credentials(db)) == 1
    assert _raw_credentials(db) != stored_before
    assert fake_http.sent("GET", JIRA_MYSELF)[-1].headers["Authorization"] == (
        "Basic " + base64.b64encode(b"jo@acme.com:rotated-token").decode()
    )


def test_invalid_body_is_422_before_any_provider_call(client, fake_http, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)

    missing_email = client.post(URL, headers=workspace_headers(owner, ws.id), json={"provider": "jira", "domain": "a", "token": "t"})
    slack = client.post(URL, headers=workspace_headers(owner, ws.id), json={"provider": "slack", "token": "t"})

    assert missing_email.status_code == 422
    assert slack.status_code == 422
    assert fake_http.requests == []


def test_members_and_viewers_cannot_connect_or_delete(client, fake_http, make_user, make_workspace, add_member):
    owner = make_user()
    ws = make_workspace(owner)
    member, viewer = make_user(), make_user()
    add_member(ws.id, member, "member")
    add_member(ws.id, viewer, "viewer")
    jira_ok(fake_http)
    account_id = client.post(URL, headers=workspace_headers(owner, ws.id), json=JIRA_BODY).json()["id"]
    fake_http.requests.clear()

    for user in (member, viewer):
        assert client.post(URL, headers=workspace_headers(user, ws.id), json=JIRA_BODY).status_code == 403
        assert client.delete(f"{URL}/{account_id}", headers=workspace_headers(user, ws.id)).status_code == 403
        assert client.post(f"{URL}/{account_id}/test", headers=workspace_headers(user, ws.id)).status_code == 403
        # Any member may see which integrations exist.
        assert client.get(URL, headers=workspace_headers(user, ws.id)).status_code == 200
    assert fake_http.requests == []


def test_admin_can_connect(client, fake_http, make_user, make_workspace, add_member):
    ws = make_workspace(make_user())
    admin = make_user()
    add_member(ws.id, admin, "admin")
    jira_ok(fake_http)

    assert client.post(URL, headers=workspace_headers(admin, ws.id), json=JIRA_BODY).status_code == 201


def test_outsiders_get_403(client, make_user, make_workspace):
    ws = make_workspace(make_user())
    stranger = make_user()

    assert client.get(URL, headers=workspace_headers(stranger, ws.id)).status_code == 403


def test_account_from_another_workspace_is_404(client, fake_http, make_user, make_workspace):
    owner = make_user()
    ws, other_ws = make_workspace(owner), make_workspace(owner, name="Other")
    jira_ok(fake_http)
    account_id = client.post(URL, headers=workspace_headers(owner, ws.id), json=JIRA_BODY).json()["id"]
    other = workspace_headers(owner, other_ws.id)

    assert client.delete(f"{URL}/{account_id}", headers=other).status_code == 404
    assert client.post(f"{URL}/{account_id}/test", headers=other).status_code == 404
    assert client.get(f"{URL}/{account_id}/projects", headers=other).status_code == 404
    assert client.get(URL, headers=other).json()["items"] == []
    assert client.get(URL, headers=workspace_headers(owner, ws.id)).json()["total"] == 1


def test_delete_removes_the_account(client, db, fake_http, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)
    headers = workspace_headers(owner, ws.id)
    jira_ok(fake_http)
    account_id = client.post(URL, headers=headers, json=JIRA_BODY).json()["id"]

    resp = client.delete(f"{URL}/{account_id}", headers=headers)

    assert resp.status_code == 204
    assert client.get(URL, headers=headers).json()["items"] == []
    assert _raw_credentials(db) == []
    assert client.delete(f"{URL}/{account_id}", headers=headers).status_code == 404


def test_connection_test_reports_ok_and_failure(client, fake_http, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)
    headers = workspace_headers(owner, ws.id)
    jira_ok(fake_http)
    account_id = client.post(URL, headers=headers, json=JIRA_BODY).json()["id"]

    ok = client.post(f"{URL}/{account_id}/test", headers=headers)
    assert ok.status_code == 200
    assert ok.json()["ok"] is True
    # The stored (decrypted) token is what gets sent.
    assert fake_http.sent("GET", JIRA_MYSELF)[-1].headers["Authorization"] == (
        "Basic " + base64.b64encode(b"jo@acme.com:jira-secret-token").decode()
    )

    fake_http.routes.clear()
    fake_http.reply("GET", JIRA_MYSELF, {}, status=401)
    failed = client.post(f"{URL}/{account_id}/test", headers=headers)
    assert failed.status_code == 200
    assert failed.json()["ok"] is False
    assert "Jira rejected the credentials" in failed.json()["message"]


def test_deleting_the_workspace_removes_its_accounts(client, db, fake_http, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)
    jira_ok(fake_http)
    client.post(URL, headers=workspace_headers(owner, ws.id), json=JIRA_BODY)

    assert client.delete(f"/api/v1/workspaces/{ws.id}", headers=workspace_headers(owner, ws.id)).status_code == 204
    assert _raw_credentials(db) == []

