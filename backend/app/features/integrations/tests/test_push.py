"""Pushing a work item to each tracker through the public ``push_work_item`` service."""

from __future__ import annotations

import uuid

import pytest

from app.core.errors import NotFound, ValidationFailed
from app.features.integrations import ExternalRef, ProviderRejected, WorkItemPayload, get_tracker_client, push_work_item
from app.features.integrations.tests.fakes import ASANA, JIRA_ISSUE, LINEAR, body, connect

ITEM = WorkItemPayload(
    title="Checkout button unresponsive",
    description="Users tap Pay and nothing happens.\n\nSeen on Android.",
    acceptance_criteria="Pay submits the order",
    type="bug",
    priority="high",
    tags=("Checkout flow", "mobile"),
)


def test_push_to_azure_devops_sends_a_patch_document(client, db, fake_http, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)
    account_id = connect(client, fake_http, owner, ws, "azure")
    url = "https://dev.azure.com/contoso/p1/_apis/wit/workitems/$Bug"
    fake_http.reply(
        "POST",
        url,
        {
            "id": 42,
            "url": "https://dev.azure.com/contoso/_apis/wit/workItems/42",
            "_links": {"html": {"href": "https://dev.azure.com/contoso/p1/_workitems/edit/42"}},
        },
    )

    ref = push_work_item(db, uuid.UUID(account_id), "p1", ITEM, workspace_id=ws.id)

    assert ref == ExternalRef(id="42", key=None, url="https://dev.azure.com/contoso/p1/_workitems/edit/42")
    [request] = fake_http.sent("POST", url)
    assert request.headers["Content-Type"] == "application/json-patch+json"
    assert body(request) == [
        {"op": "add", "path": "/fields/System.Title", "value": "Checkout button unresponsive"},
        {"op": "add", "path": "/fields/System.Description", "value": "Users tap Pay and nothing happens.<br><br>Seen on Android."},
        {"op": "add", "path": "/fields/Microsoft.VSTS.Common.AcceptanceCriteria", "value": "Pay submits the order"},
        {"op": "add", "path": "/fields/System.Tags", "value": "Checkout flow; mobile"},
        {"op": "add", "path": "/fields/Microsoft.VSTS.Common.Priority", "value": 2},
    ]


def test_push_to_jira_creates_an_issue_with_an_adf_description(client, db, fake_http, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)
    account_id = connect(client, fake_http, owner, ws, "jira")
    fake_http.reply("POST", JIRA_ISSUE, {"id": "10050", "key": "WEB-7", "self": "https://acme.atlassian.net/rest/api/3/issue/10050"}, status=201)

    ref = push_work_item(db, uuid.UUID(account_id), "10000", ITEM, workspace_id=ws.id)

    assert ref == ExternalRef(id="10050", key="WEB-7", url="https://acme.atlassian.net/browse/WEB-7")
    [request] = fake_http.sent("POST", JIRA_ISSUE)
    assert body(request) == {
        "fields": {
            "project": {"id": "10000"},
            "summary": "Checkout button unresponsive",
            "issuetype": {"name": "Bug"},
            "priority": {"name": "High"},
            # Jira labels cannot contain spaces.
            "labels": ["Checkout-flow", "mobile"],
            "description": {
                "type": "doc",
                "version": 1,
                "content": [
                    {"type": "paragraph", "content": [{"type": "text", "text": "Users tap Pay and nothing happens."}]},
                    {"type": "paragraph", "content": [{"type": "text", "text": "Seen on Android."}]},
                    {"type": "paragraph", "content": [{"type": "text", "text": "Acceptance criteria:\nPay submits the order"}]},
                ],
            },
        }
    }


def test_push_to_asana_creates_a_task_in_the_project(client, db, fake_http, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)
    account_id = connect(client, fake_http, owner, ws, "asana")
    fake_http.reply("POST", f"{ASANA}/tasks", {"data": {"gid": "t9", "permalink_url": "https://app.asana.com/0/a1/t9"}}, status=201)

    ref = push_work_item(db, uuid.UUID(account_id), "a1", ITEM, workspace_id=ws.id)

    assert ref == ExternalRef(id="t9", key=None, url="https://app.asana.com/0/a1/t9")
    [request] = fake_http.sent("POST", f"{ASANA}/tasks")
    assert request.headers["Authorization"] == "Bearer asana-pat"
    assert body(request) == {
        "data": {
            "name": "Checkout button unresponsive",
            "projects": ["a1"],
            "notes": (
                "Users tap Pay and nothing happens.\n\nSeen on Android.\n\n"
                "Acceptance criteria:\nPay submits the order\n\n"
                "Type: Bug\nPriority: High\nTags: Checkout flow, mobile"
            ),
        }
    }


def test_push_to_linear_runs_the_issue_create_mutation(client, db, fake_http, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)
    account_id = connect(client, fake_http, owner, ws, "linear")
    fake_http.reply(
        "POST",
        LINEAR,
        {
            "data": {
                "issueCreate": {
                    "success": True,
                    "issue": {"id": "iss-uuid", "identifier": "ENG-12", "url": "https://linear.app/acme/issue/ENG-12"},
                }
            }
        },
    )

    ref = push_work_item(db, uuid.UUID(account_id), "t1", ITEM, workspace_id=ws.id)

    assert ref == ExternalRef(id="iss-uuid", key="ENG-12", url="https://linear.app/acme/issue/ENG-12")
    [request] = fake_http.sent("POST", LINEAR)
    sent = body(request)
    assert "issueCreate" in sent["query"]
    assert sent["variables"] == {
        "input": {
            "teamId": "t1",
            "title": "Checkout button unresponsive",
            "description": "Users tap Pay and nothing happens.\n\nSeen on Android.\n\nAcceptance criteria:\nPay submits the order",
            "priority": 2,
        }
    }


def test_tracker_refusal_is_a_provider_rejected_error(client, db, fake_http, make_user, make_workspace):
    owner = make_user()
    ws = make_workspace(owner)
    account_id = connect(client, fake_http, owner, ws, "jira")
    fake_http.reply("POST", JIRA_ISSUE, {"errorMessages": [], "errors": {"issuetype": "Specify a valid issue type"}}, status=400)

    with pytest.raises(ProviderRejected, match="Specify a valid issue type"):
        push_work_item(db, uuid.UUID(account_id), "10000", ITEM, workspace_id=ws.id)


def test_account_must_belong_to_the_workspace(client, db, fake_http, make_user, make_workspace):
    owner = make_user()
    ws, other_ws = make_workspace(owner), make_workspace(owner, name="Other")
    account_id = connect(client, fake_http, owner, ws, "jira")

    with pytest.raises(NotFound):
        get_tracker_client(db, uuid.UUID(account_id), workspace_id=other_ws.id)
    with pytest.raises(NotFound):
        push_work_item(db, uuid.uuid4(), "10000", ITEM, workspace_id=ws.id)
    assert fake_http.requests == []


def test_slack_is_not_a_tracker(db, fake_http, make_user, make_workspace, slack_account):
    owner = make_user()
    ws = make_workspace(owner)
    account_id = slack_account(ws.id, owner)

    with pytest.raises(ValidationFailed):
        get_tracker_client(db, uuid.UUID(account_id), workspace_id=ws.id)
