"""Feedback sources: a Slack channel linked to a project, synced into the source's dataset."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from app.features.identity.tests.fixtures import auth_headers
from app.features.workspaces.tests.fixtures import workspace_headers

HISTORY = "https://slack.com/api/conversations.history"

FIRST = {"ts": "1767225600.000100", "user": "U1", "text": "The export button keeps failing on Safari for our whole team."}
SECOND = {"ts": "1767225700.000200", "user": "U2", "text": "Love the new dashboard, it loads much faster than before."}
THIRD = {"ts": "1767225800.000300", "user": "U1", "text": "Could you add keyboard shortcuts to the review queue please?"}
JOIN = {"ts": "1767225650.000000", "user": "U3", "subtype": "channel_join", "text": "<@U3> has joined the channel"}
BOT = {"ts": "1767225660.000000", "bot_id": "B1", "text": "Daily standup reminder"}


def history(*messages) -> dict:
    """Slack returns newest first."""
    return {"ok": True, "messages": list(reversed(messages)), "response_metadata": {"next_cursor": ""}}


@pytest.fixture
def slack_setup(project_setup, slack_account):
    project_setup.account_id = slack_account(project_setup.workspace.id, project_setup.owner)
    return project_setup


def create_source(client, setup, *, user=None, account_id=None, channel_id="C1", channel_name="feedback"):
    return client.post(
        f"{setup.url}/feedback-sources",
        headers=auth_headers(user or setup.owner),
        json={
            "provider": "slack",
            "integrationAccountId": str(account_id or setup.account_id),
            "channelId": channel_id,
            "channelName": channel_name,
        },
    )


def sync(client, setup, source_id, user=None):
    return client.post(f"{setup.url}/feedback-sources/{source_id}/sync", headers=auth_headers(user or setup.owner))


def item_texts(client, setup, dataset_id) -> list[str]:
    resp = client.get(
        f"{setup.url}/feedback-items", headers=auth_headers(setup.owner), params={"datasetId": dataset_id, "limit": 500}
    )
    return sorted(i["text"] for i in resp.json()["items"])


def test_editor_links_a_slack_channel_and_gets_a_dataset_for_it(
    client, slack_setup, make_user, add_member, add_project_member
):
    editor = make_user()
    add_member(slack_setup.workspace.id, editor)
    add_project_member(slack_setup.project.id, editor, "editor")

    resp = create_source(client, slack_setup, user=editor)

    assert resp.status_code == 201, resp.text
    source = resp.json()
    assert source["provider"] == "slack"
    assert source["integrationAccountId"] == slack_setup.account_id
    assert (source["channelId"], source["channelName"]) == ("C1", "feedback")
    assert source["lastSyncedAt"] is None
    assert source["lastSyncError"] is None
    assert source["createdById"] == str(editor.id)
    dataset = client.get(
        f"{slack_setup.url}/feedback-datasets/{source['datasetId']}", headers=auth_headers(slack_setup.owner)
    ).json()
    assert (dataset["kind"], dataset["name"], dataset["sourceId"], dataset["itemCount"]) == (
        "source", "#feedback (Slack)", source["id"], 0
    )


def test_viewers_list_and_read_sources_but_cannot_change_or_sync_them(
    client, slack_setup, make_user, add_member, add_project_member
):
    viewer = make_user()
    add_member(slack_setup.workspace.id, viewer)
    add_project_member(slack_setup.project.id, viewer, "viewer")
    source = create_source(client, slack_setup).json()
    headers = auth_headers(viewer)

    assert create_source(client, slack_setup, user=viewer, channel_id="C2").status_code == 403
    assert [s["id"] for s in client.get(f"{slack_setup.url}/feedback-sources", headers=headers).json()["items"]] == [
        source["id"]
    ]
    assert client.get(f"{slack_setup.url}/feedback-sources/{source['id']}", headers=headers).status_code == 200
    assert sync(client, slack_setup, source["id"], user=viewer).status_code == 403
    assert client.delete(f"{slack_setup.url}/feedback-sources/{source['id']}", headers=headers).status_code == 403


def test_the_same_channel_can_be_linked_to_a_project_once(client, slack_setup):
    assert create_source(client, slack_setup).status_code == 201

    resp = create_source(client, slack_setup)

    assert resp.status_code == 409


def test_the_account_must_be_the_workspaces_slack_account(client, slack_setup, make_user, make_workspace, slack_account):
    other_owner = make_user()
    other_ws = make_workspace(other_owner, name="Other")
    foreign_account = slack_account(other_ws.id, other_owner)

    assert create_source(client, slack_setup, account_id=foreign_account).status_code == 422
    assert create_source(client, slack_setup, account_id=uuid.uuid4()).status_code == 422


def test_sync_stores_peoples_messages_and_resyncing_adds_only_new_ones(client, db, slack_setup, fake_http):
    source = create_source(client, slack_setup).json()
    fake_http.reply("GET", HISTORY, history(FIRST, JOIN, BOT, SECOND))

    resp = sync(client, slack_setup, source["id"])

    assert resp.status_code == 202, resp.text
    assert resp.json()["sourceIds"] == [source["id"]]
    assert item_texts(client, slack_setup, source["datasetId"]) == sorted([FIRST["text"], SECOND["text"]])
    synced = client.get(f"{slack_setup.url}/feedback-sources/{source['id']}", headers=auth_headers(slack_setup.owner)).json()
    assert synced["lastSyncedAt"] is not None
    assert synced["lastSyncError"] is None
    [first_call] = fake_http.sent("GET", HISTORY)
    assert first_call.url.params["channel"] == "C1"
    assert "oldest" not in first_call.url.params

    # Slack may hand back the newest known message again; it must not be stored twice.
    fake_http.routes.clear()
    fake_http.reply("GET", HISTORY, history(SECOND, THIRD))
    assert sync(client, slack_setup, source["id"]).status_code == 202
    assert sync(client, slack_setup, source["id"]).status_code == 202

    assert item_texts(client, slack_setup, source["datasetId"]) == sorted([FIRST["text"], SECOND["text"], THIRD["text"]])
    second_call = fake_http.sent("GET", HISTORY)[1]
    assert float(second_call.url.params["oldest"]) == pytest.approx(float(SECOND["ts"]), abs=1e-3)
    rows = db.execute(
        text("select external_id, author, posted_at from feedback_items order by external_id")
    ).all()
    assert [(r.external_id, r.author) for r in rows] == [
        (FIRST["ts"], "U1"), (SECOND["ts"], "U2"), (THIRD["ts"], "U1")
    ]
    assert rows[0].posted_at.timestamp() == pytest.approx(float(FIRST["ts"]))


def test_synced_messages_are_pii_masked_when_enabled(client, slack_setup, fake_http, fake_pii):
    fake_pii.redact = {"Safari": "******"}
    source = create_source(client, slack_setup).json()
    fake_http.reply("GET", HISTORY, history(FIRST))

    sync(client, slack_setup, source["id"])

    assert item_texts(client, slack_setup, source["datasetId"]) == [
        "The export button keeps failing on ****** for our whole team."
    ]


def test_a_failed_sync_is_recorded_on_the_source(client, slack_setup, fake_http):
    source = create_source(client, slack_setup).json()
    fake_http.reply("GET", HISTORY, {"ok": False, "error": "not_in_channel"})

    resp = sync(client, slack_setup, source["id"])

    assert resp.status_code == 202
    synced = client.get(f"{slack_setup.url}/feedback-sources/{source['id']}", headers=auth_headers(slack_setup.owner)).json()
    assert "not_in_channel" in synced["lastSyncError"]
    assert synced["lastSyncedAt"] is None

    fake_http.routes.clear()
    fake_http.reply("GET", HISTORY, history(FIRST))
    sync(client, slack_setup, source["id"])
    recovered = client.get(f"{slack_setup.url}/feedback-sources/{source['id']}", headers=auth_headers(slack_setup.owner)).json()
    assert recovered["lastSyncError"] is None
    assert recovered["lastSyncedAt"] is not None


def test_deleting_a_source_keeps_the_feedback_it_collected(client, slack_setup, fake_http):
    source = create_source(client, slack_setup).json()
    fake_http.reply("GET", HISTORY, history(FIRST))
    sync(client, slack_setup, source["id"])
    headers = auth_headers(slack_setup.owner)

    assert client.delete(f"{slack_setup.url}/feedback-sources/{source['id']}", headers=headers).status_code == 204

    assert client.get(f"{slack_setup.url}/feedback-sources/{source['id']}", headers=headers).status_code == 404
    dataset = client.get(f"{slack_setup.url}/feedback-datasets/{source['datasetId']}", headers=headers).json()
    assert (dataset["sourceId"], dataset["itemCount"]) == (None, 1)


def test_disconnecting_slack_removes_its_sources(client, slack_setup):
    source = create_source(client, slack_setup).json()

    resp = client.delete(
        f"/api/v1/integrations/{slack_setup.account_id}",
        headers=workspace_headers(slack_setup.owner, slack_setup.workspace.id),
    )

    assert resp.status_code == 204
    assert client.get(f"{slack_setup.url}/feedback-sources", headers=auth_headers(slack_setup.owner)).json()["items"] == []
    assert client.get(
        f"{slack_setup.url}/feedback-datasets/{source['datasetId']}", headers=auth_headers(slack_setup.owner)
    ).status_code == 200


def test_a_source_is_only_reachable_through_its_own_project(client, slack_setup, make_project):
    other = make_project(slack_setup.workspace.id, slack_setup.owner, name="Other")
    source = create_source(client, slack_setup).json()
    headers = auth_headers(slack_setup.owner)
    other_url = f"/api/v1/projects/{other.id}/feedback-sources/{source['id']}"

    assert client.get(other_url, headers=headers).status_code == 404
    assert client.post(f"{other_url}/sync", headers=headers).status_code == 404
    assert client.delete(other_url, headers=headers).status_code == 404
