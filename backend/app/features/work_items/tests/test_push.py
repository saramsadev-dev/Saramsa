"""Pushing work items to the project's linked tracker. Only the tracker's HTTP is scripted
(``fake_http``); our integrations code builds and sends the real requests."""

from __future__ import annotations

import json

import pytest

from app.features.workspaces.tests.fixtures import workspace_headers

JIRA = "https://acme.atlassian.net"
JIRA_ISSUE = f"{JIRA}/rest/api/3/issue"
ASANA_TASKS = "https://app.asana.com/api/1.0/tasks"


def connect_jira(wi, fake_http) -> str:
    fake_http.reply("GET", f"{JIRA}/rest/api/3/myself", {"accountId": "abc", "displayName": "Jo Jira"})
    resp = wi.client.post(
        "/api/v1/integrations",
        headers=workspace_headers(wi.setup.owner, wi.setup.workspace.id),
        json={"provider": "jira", "domain": "acme", "email": "jo@acme.com", "token": "jt"},
    )
    assert resp.status_code == 201, resp.text
    fake_http.routes.clear()
    fake_http.requests.clear()
    return resp.json()["id"]


def link(wi, *links: dict) -> None:
    resp = wi.client.patch(wi.url, headers=wi.headers(), json={"externalLinks": list(links)})
    assert resp.status_code == 200, resp.text


@pytest.fixture
def jira(wi, fake_http):
    wi.generated()
    connect_jira(wi, fake_http)
    link(wi, {"provider": "jira", "externalId": "10000", "externalKey": "WEB"})
    return fake_http


def _delivery(wi) -> dict:
    return next(i for i in wi.items()["items"] if i["featureKey"] == "delivery_time")


def test_push_sends_the_item_to_the_linked_tracker_and_records_the_created_issue(wi, jira):
    item = _delivery(wi)
    jira.reply("POST", JIRA_ISSUE, {"id": "10050", "key": "WEB-7"}, status=201)

    resp = wi.post(f"work-items/{item['id']}/push", json={})

    assert resp.status_code == 200, resp.text
    [request] = jira.sent("POST", JIRA_ISSUE)
    fields = json.loads(request.content)["fields"]
    assert fields["project"] == {"id": "10000"}
    assert fields["summary"] == item["title"]
    assert fields["issuetype"] == {"name": "Bug"}
    assert fields["priority"] == {"name": "High"}
    assert fields["labels"] == ["Delivery-Time", "reliability"]
    description = json.dumps(fields["description"])
    for line in (item["description"] + "\n" + item["acceptanceCriteria"]).splitlines():
        if line.strip():
            assert json.dumps(line)[1:-1] in description

    # Written back on the work item, and still there when read again.
    for pushed in (resp.json(), wi.item(item["id"]).json()):
        assert pushed["pushStatus"] == "pushed" and pushed["pushError"] is None
        assert pushed["external"] == {"provider": "jira", "id": "10050", "key": "WEB-7", "url": f"{JIRA}/browse/WEB-7"}
        assert pushed["pushedAt"] is not None
        assert pushed["status"] == "approved"

    # Never pushed twice.
    again = wi.post(f"work-items/{item['id']}/push", json={})
    assert again.status_code == 409
    assert len(jira.sent("POST", JIRA_ISSUE)) == 1


def test_a_failed_push_stores_the_error_and_pushing_again_retries_it(wi, jira):
    item = _delivery(wi)
    jira.reply("POST", JIRA_ISSUE, {"errorMessages": ["Field 'priority' cannot be set"]}, status=400)
    jira.reply("POST", JIRA_ISSUE, {"id": "10051", "key": "WEB-8"}, status=201)

    failed = wi.post(f"work-items/{item['id']}/push", json={})

    assert failed.status_code == 422
    assert failed.json()["error"]["code"] == "provider_rejected"
    stored = wi.item(item["id"]).json()
    assert stored["pushStatus"] == "failed"
    assert "Field 'priority' cannot be set" in stored["pushError"]
    assert stored["external"] is None
    assert stored["status"] == "pending"

    retried = wi.post(f"work-items/{item['id']}/push", json={})

    assert retried.status_code == 200, retried.text
    stored = wi.item(item["id"]).json()
    assert stored["pushStatus"] == "pushed" and stored["pushError"] is None
    assert stored["external"]["key"] == "WEB-8"


def test_bulk_push_records_each_outcome_and_skips_what_was_already_pushed(wi, jira):
    ids = [i["id"] for i in wi.items()["items"]][:3]
    jira.reply("POST", JIRA_ISSUE, {"id": "1", "key": "WEB-1"}, status=201)
    jira.reply("POST", JIRA_ISSUE, {"id": "2", "key": "WEB-2"}, status=201)
    jira.reply("POST", JIRA_ISSUE, {"message": "Jira is down"}, status=503)

    resp = wi.post("work-items/push", json={"ids": ids})

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert (body["pushed"], body["failed"], body["skipped"]) == (2, 1, 0)
    assert [i["pushStatus"] for i in body["items"]] == ["pushed", "pushed", "failed"]
    assert [i["external"]["key"] for i in body["items"][:2]] == ["WEB-1", "WEB-2"]
    assert "Jira is down" in wi.item(ids[2]).json()["pushError"]

    jira.routes.clear()
    jira.reply("POST", JIRA_ISSUE, {"id": "3", "key": "WEB-3"}, status=201)
    again = wi.post("work-items/push", json={"ids": ids}).json()
    assert (again["pushed"], again["failed"], again["skipped"]) == (1, 0, 2)
    assert wi.item(ids[2]).json()["external"]["key"] == "WEB-3"
    assert len(jira.sent("POST", JIRA_ISSUE)) == 4


def test_pushing_without_a_linked_tracker_is_refused_clearly(wi, fake_http):
    wi.generated()
    item = _delivery(wi)

    resp = wi.post(f"work-items/{item['id']}/push", json={})

    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "tracker_not_linked"
    assert wi.item(item["id"]).json()["pushStatus"] == "not_pushed"

    # Linked, but the workspace never connected Jira.
    link(wi, {"provider": "jira", "externalId": "10000"})
    resp = wi.post("work-items/push", json={"ids": [item["id"]]})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "tracker_not_linked"
    assert "Connect the jira integration" in resp.json()["error"]["message"]
    assert fake_http.requests == []


def test_the_quality_rules_gate_the_push(wi, jira):
    item = _delivery(wi)
    wi.client.put(f"{wi.url}/work-item-quality-rules", headers=wi.headers(), json={"minDescriptionLength": 500})

    resp = wi.post(f"work-items/{item['id']}/push", json={})

    assert resp.status_code == 422
    error = resp.json()["error"]
    assert error["code"] == "validation_failed"
    assert error["details"]["issues"][0]["issues"][0]["code"] == "description_too_short"
    assert jira.requests == []
    assert wi.item(item["id"]).json()["pushStatus"] == "not_pushed"


def test_with_several_trackers_linked_the_push_names_one(wi, fake_http):
    wi.generated()
    connect_jira(wi, fake_http)
    fake_http.reply("GET", "https://app.asana.com/api/1.0/users/me",
                    {"data": {"gid": "u1", "name": "Ann", "workspaces": [{"gid": "ws1", "name": "Acme Asana"}]}})
    resp = wi.client.post(
        "/api/v1/integrations", headers=workspace_headers(wi.setup.owner, wi.setup.workspace.id),
        json={"provider": "asana", "token": "asana-pat", "workspaceGid": "ws1"},
    )
    assert resp.status_code == 201, resp.text
    link(wi, {"provider": "jira", "externalId": "10000"}, {"provider": "asana", "externalId": "a1"})
    item = _delivery(wi)

    assert wi.post(f"work-items/{item['id']}/push", json={}).status_code == 422

    fake_http.reply("POST", ASANA_TASKS, {"data": {"gid": "t9", "permalink_url": "https://app.asana.com/0/a1/t9"}}, status=201)
    resp = wi.post(f"work-items/{item['id']}/push", json={"provider": "asana"})

    assert resp.status_code == 200, resp.text
    assert resp.json()["external"] == {"provider": "asana", "id": "t9", "key": None, "url": "https://app.asana.com/0/a1/t9"}
    [request] = fake_http.sent("POST", ASANA_TASKS)
    assert json.loads(request.content)["data"]["projects"] == ["a1"]


def test_dismissed_and_merged_items_are_not_pushed(wi, jira):
    items = {i["featureKey"]: i for i in wi.items()["items"]}
    wi.post(f"work-items/{items['refunds']['id']}/dismiss", json={"reason": "will_not_fix"})
    wi.post("work-items/merge", json={"sourceId": items["ios_app"]["id"], "targetId": items["delivery_time"]["id"]})

    assert wi.post(f"work-items/{items['refunds']['id']}/push", json={}).status_code == 409
    assert wi.post(f"work-items/{items['ios_app']['id']}/push", json={}).status_code == 409
    resp = wi.post("work-items/push", json={"ids": [items["refunds"]["id"], items["ios_app"]["id"]]})
    assert resp.json()["skipped"] == 2
    assert jira.requests == []
