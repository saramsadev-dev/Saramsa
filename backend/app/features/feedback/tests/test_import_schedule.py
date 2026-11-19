"""A project's import schedule: when its feedback sources are synced automatically, and run-now."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from app.features.feedback.schedule import next_run_after
from app.features.identity.tests.fixtures import auth_headers
from app.jobs import enqueue, registered_jobs

HISTORY = "https://slack.com/api/conversations.history"
MESSAGE = {"ts": "1767225600.000100", "user": "U1", "text": "The export button keeps failing on Safari for our whole team."}
HISTORY_REPLY = {"ok": True, "messages": [MESSAGE], "response_metadata": {"next_cursor": ""}}


def schedule_url(setup) -> str:
    return f"{setup.url}/import-schedule"


def put_schedule(client, setup, body, user=None):
    return client.put(schedule_url(setup), headers=auth_headers(user or setup.owner), json=body)


def add_source(client, setup, account_id, channel_id="C1") -> dict:
    resp = client.post(
        f"{setup.url}/feedback-sources",
        headers=auth_headers(setup.owner),
        json={"provider": "slack", "integrationAccountId": account_id, "channelId": channel_id, "channelName": channel_id},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def item_count(db) -> int:
    return db.execute(text("select count(*) from feedback_items")).scalar()


# --- Next run times ------------------------------------------------------------------------

NOW = datetime(2026, 11, 18, 10, 20, tzinfo=timezone.utc)  # a Wednesday


@pytest.mark.parametrize(
    ("cadence", "hour", "day", "expected"),
    [
        ("hourly", 2, None, datetime(2026, 11, 18, 11, 0, tzinfo=timezone.utc)),
        ("daily", 2, None, datetime(2026, 11, 19, 2, 0, tzinfo=timezone.utc)),
        ("daily", 14, None, datetime(2026, 11, 18, 14, 0, tzinfo=timezone.utc)),
        ("weekly", 2, 0, datetime(2026, 11, 23, 2, 0, tzinfo=timezone.utc)),
        ("weekly", 14, 2, datetime(2026, 11, 18, 14, 0, tzinfo=timezone.utc)),
        ("weekly", 9, 2, datetime(2026, 11, 25, 9, 0, tzinfo=timezone.utc)),
    ],
)
def test_next_run_is_the_next_slot_strictly_after_now(cadence, hour, day, expected):
    assert next_run_after(NOW, cadence, hour, day) == expected


def test_a_run_exactly_on_the_slot_moves_to_the_following_one():
    at_slot = datetime(2026, 11, 18, 2, 0, tzinfo=timezone.utc)
    assert next_run_after(at_slot, "daily", 2, None) == at_slot + timedelta(days=1)


# --- API --------------------------------------------------------------------------------------


def test_a_project_without_a_schedule_reads_as_disabled(client, project_setup):
    resp = client.get(schedule_url(project_setup), headers=auth_headers(project_setup.owner))

    assert resp.status_code == 200
    assert resp.json() == {
        "enabled": False,
        "cadence": "daily",
        "hourUtc": 2,
        "dayOfWeek": None,
        "nextRunAt": None,
        "lastRunAt": None,
    }


def test_editors_set_the_schedule_and_viewers_read_it(client, project_setup, make_user, add_member, add_project_member):
    viewer, editor = make_user(), make_user()
    for user, role in ((viewer, "viewer"), (editor, "editor")):
        add_member(project_setup.workspace.id, user)
        add_project_member(project_setup.project.id, user, role)
    body = {"enabled": True, "cadence": "weekly", "hourUtc": 6, "dayOfWeek": 4}

    assert put_schedule(client, project_setup, body, user=viewer).status_code == 403
    resp = put_schedule(client, project_setup, body, user=editor)

    assert resp.status_code == 200, resp.text
    saved = resp.json()
    assert (saved["enabled"], saved["cadence"], saved["hourUtc"], saved["dayOfWeek"]) == (True, "weekly", 6, 4)
    next_run = datetime.fromisoformat(saved["nextRunAt"])
    now = datetime.now(timezone.utc)
    assert now < next_run <= now + timedelta(days=7)
    assert (next_run.weekday(), next_run.hour, next_run.minute) == (4, 6, 0)
    read = client.get(schedule_url(project_setup), headers=auth_headers(viewer)).json()
    assert datetime.fromisoformat(read.pop("nextRunAt")) == next_run
    assert read == {k: v for k, v in saved.items() if k != "nextRunAt"}


def test_a_disabled_schedule_has_no_next_run(client, project_setup):
    put_schedule(client, project_setup, {"enabled": True, "cadence": "daily", "hourUtc": 3})

    resp = put_schedule(client, project_setup, {"enabled": False, "cadence": "daily", "hourUtc": 3})

    assert resp.json()["enabled"] is False
    assert resp.json()["nextRunAt"] is None


@pytest.mark.parametrize(
    "body",
    [
        {"enabled": True, "cadence": "weekly", "hourUtc": 2},
        {"enabled": True, "cadence": "daily", "hourUtc": 24},
        {"enabled": True, "cadence": "daily", "hourUtc": 2, "dayOfWeek": 7},
        {"enabled": True, "cadence": "monthly", "hourUtc": 2},
    ],
)
def test_invalid_schedules_are_rejected(client, project_setup, body):
    assert put_schedule(client, project_setup, body).status_code == 422


def test_run_now_syncs_every_source_of_the_project(client, db, project_setup, slack_account, fake_http):
    account_id = slack_account(project_setup.workspace.id, project_setup.owner)
    sources = [add_source(client, project_setup, account_id, c) for c in ("C1", "C2")]
    fake_http.reply("GET", HISTORY, HISTORY_REPLY)

    resp = client.post(f"{schedule_url(project_setup)}/run-now", headers=auth_headers(project_setup.owner))

    assert resp.status_code == 202, resp.text
    assert sorted(resp.json()["sourceIds"]) == sorted(s["id"] for s in sources)
    assert sorted(r.url.params["channel"] for r in fake_http.sent("GET", HISTORY)) == ["C1", "C2"]
    assert item_count(db) == 2


def test_run_now_without_sources_is_rejected(client, project_setup):
    resp = client.post(f"{schedule_url(project_setup)}/run-now", headers=auth_headers(project_setup.owner))

    assert resp.status_code == 422


def test_viewers_cannot_run_now(client, project_setup, make_user, add_member, add_project_member):
    viewer = make_user()
    add_member(project_setup.workspace.id, viewer)
    add_project_member(project_setup.project.id, viewer, "viewer")

    assert client.post(f"{schedule_url(project_setup)}/run-now", headers=auth_headers(viewer)).status_code == 403


# --- The periodic job -----------------------------------------------------------------------


def test_the_due_imports_job_runs_every_15_minutes():
    assert registered_jobs()["feedback.run_due_imports"].cron == "*/15 * * * *"


def test_due_schedules_sync_their_sources_and_move_to_the_next_slot(
    client, db, project_setup, make_project, slack_account, fake_http
):
    account_id = slack_account(project_setup.workspace.id, project_setup.owner)
    due_source = add_source(client, project_setup, account_id, "C1")
    put_schedule(client, project_setup, {"enabled": True, "cadence": "daily", "hourUtc": 2})

    not_due = make_project(project_setup.workspace.id, project_setup.owner, name="Not due")
    disabled = make_project(project_setup.workspace.id, project_setup.owner, name="Disabled")
    for project, channel, enabled in ((not_due, "C2", True), (disabled, "C3", False)):
        url = f"/api/v1/projects/{project.id}"
        headers = auth_headers(project_setup.owner)
        client.post(
            f"{url}/feedback-sources",
            headers=headers,
            json={"provider": "slack", "integrationAccountId": account_id, "channelId": channel, "channelName": channel},
        )
        client.put(f"{url}/import-schedule", headers=headers, json={"enabled": enabled, "cadence": "daily", "hourUtc": 2})

    past = datetime.now(timezone.utc) - timedelta(minutes=5)
    db.execute(text("update import_schedules set next_run_at = :t where project_id = :p"), {"t": past, "p": project_setup.project.id})
    db.execute(text("update import_schedules set next_run_at = :t where project_id = :p"), {"t": past, "p": disabled.id})
    db.commit()
    fake_http.reply("GET", HISTORY, HISTORY_REPLY)

    enqueue("feedback.run_due_imports", {})

    assert [r.url.params["channel"] for r in fake_http.sent("GET", HISTORY)] == ["C1"]
    schedule = client.get(schedule_url(project_setup), headers=auth_headers(project_setup.owner)).json()
    assert schedule["lastRunAt"] is not None
    assert datetime.fromisoformat(schedule["nextRunAt"]) > datetime.now(timezone.utc)
    source = client.get(
        f"{project_setup.url}/feedback-sources/{due_source['id']}", headers=auth_headers(project_setup.owner)
    ).json()
    assert source["lastSyncedAt"] is not None

    # Not due any more: running the job again syncs nothing.
    enqueue("feedback.run_due_imports", {})
    assert len(fake_http.sent("GET", HISTORY)) == 1
