"""Weekly digests over HTTP and as the weekly job: subscriptions per user and workspace, the
preview, sending one now, and the Monday sweep that sends the due ones."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import text

from app.core.db import utcnow
from app.features.analysis.tests.fixtures import FEEDBACK
from app.features.workspaces.tests.fixtures import workspace_headers
from app.infrastructure.email import outbox
from app.jobs import enqueue

INSIGHT = "Late deliveries drive most complaints."


def subscribe(client, user, workspace_id, enabled=True):
    resp = client.put(
        "/api/v1/digests/subscription", headers=workspace_headers(user, workspace_id), json={"weeklyEnabled": enabled}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def finish(setup) -> dict:
    setup.add_features()
    run = setup.start(setup.paste(FEEDBACK)).json()
    assert run["status"] == "completed", run
    return run


# --- Subscription -------------------------------------------------------------------------------


def test_subscription_is_off_until_the_user_turns_it_on_per_workspace(
    client, make_user, make_workspace, add_member
):
    user, colleague = make_user(), make_user()
    ws = make_workspace(user)
    other_ws = make_workspace(user, name="Other")
    add_member(ws.id, colleague, "viewer")
    url = "/api/v1/digests/subscription"

    resp = client.get(url, headers=workspace_headers(user, ws.id))
    assert resp.status_code == 200
    assert resp.json() == {"workspaceId": str(ws.id), "weeklyEnabled": False, "lastSentAt": None}

    assert subscribe(client, user, ws.id)["weeklyEnabled"] is True
    assert client.get(url, headers=workspace_headers(user, ws.id)).json()["weeklyEnabled"] is True
    # Per user and per workspace.
    assert client.get(url, headers=workspace_headers(colleague, ws.id)).json()["weeklyEnabled"] is False
    assert client.get(url, headers=workspace_headers(user, other_ws.id)).json()["weeklyEnabled"] is False
    # Viewers may subscribe too; turning it off sticks.
    assert subscribe(client, colleague, ws.id)["weeklyEnabled"] is True
    assert subscribe(client, user, ws.id, enabled=False)["weeklyEnabled"] is False

    assert client.get(url, headers=workspace_headers(make_user(), ws.id)).status_code == 403
    assert client.put(url, headers=workspace_headers(user, ws.id), json={}).status_code == 422


# --- Preview ------------------------------------------------------------------------------------


def test_preview_renders_the_weeks_finished_runs_of_projects_the_user_can_see(
    setup, azure, make_user, add_member
):
    run = finish(setup)

    resp = setup.client.get("/api/v1/digests/preview", headers=workspace_headers(setup.owner, setup.workspace.id))

    assert resp.status_code == 200, resp.text
    digest = resp.json()
    assert digest["workspaceId"] == str(setup.workspace.id)
    assert digest["totals"] == {"projects": 1, "runsCompleted": 1, "commentsAnalysed": 6}
    (project,) = digest["projects"]
    assert project["projectId"] == str(setup.project.id) and project["projectName"] == setup.project.name
    assert project["runsCompleted"] == 1
    latest = project["latestRun"]
    assert latest["runId"] == run["id"]
    assert latest["insights"] == [INSIGHT]
    assert latest["sentiment"]["negative"] > 0
    assert latest["topIssues"][0] == {"key": "delivery_time", "name": "Delivery Time", "negativeCount": 2}
    assert latest["negativeChange"] is None  # no earlier run to compare with
    assert setup.workspace.name in digest["subject"]
    assert setup.project.name in digest["html"] and INSIGHT in digest["html"]
    assert setup.project.name in digest["text"] and INSIGHT in digest["text"]

    # A workspace member with no role in the project sees nothing of it.
    outsider = make_user()
    add_member(setup.workspace.id, outsider, "member")
    empty = setup.client.get("/api/v1/digests/preview", headers=workspace_headers(outsider, setup.workspace.id)).json()
    assert empty["projects"] == [] and empty["totals"]["runsCompleted"] == 0


def test_preview_escapes_html_from_the_analysis(setup, azure):
    azure.narration_insights = ["<script>alert(1)</script> late orders"]
    finish(setup)
    html = setup.client.get(
        "/api/v1/digests/preview", headers=workspace_headers(setup.owner, setup.workspace.id)
    ).json()["html"]
    assert "<script>" not in html and "&lt;script&gt;" in html


# --- Send now -----------------------------------------------------------------------------------


def test_send_now_emails_a_subscribed_user_their_digest(setup, azure):
    finish(setup)
    headers = workspace_headers(setup.owner, setup.workspace.id)

    unsubscribed = setup.client.post("/api/v1/digests/send-now", headers=headers)
    assert unsubscribed.status_code == 409
    assert outbox == []

    subscribe(setup.client, setup.owner, setup.workspace.id)
    resp = setup.client.post("/api/v1/digests/send-now", headers=headers)

    assert resp.status_code == 200, resp.text
    assert resp.json() == {"sent": True, "reason": None}
    (message,) = outbox
    assert message.to == [setup.owner.email]
    assert setup.workspace.name in message.subject
    assert INSIGHT in message.text and INSIGHT in message.html


def test_send_now_without_activity_sends_nothing(client, make_user, make_workspace):
    user = make_user()
    ws = make_workspace(user)
    subscribe(client, user, ws.id)

    resp = client.post("/api/v1/digests/send-now", headers=workspace_headers(user, ws.id))

    assert resp.json() == {"sent": False, "reason": "No analysis finished in the last 7 days."}
    assert outbox == []


# --- The weekly job -----------------------------------------------------------------------------


def test_the_weekly_job_sends_only_due_digests_of_subscribed_users(
    setup, azure, db, make_user, add_member, add_project_member, make_workspace
):
    finish(setup)

    def project_member():
        user = make_user()
        add_member(setup.workspace.id, user, "member")
        add_project_member(setup.project.id, user, "viewer")
        return user

    never_sent, sent_long_ago, sent_this_week, unsubscribed, quiet = (
        setup.owner, project_member(), project_member(), project_member(), make_user()
    )
    for user in (never_sent, sent_long_ago, sent_this_week):
        subscribe(setup.client, user, setup.workspace.id)
    quiet_ws = make_workspace(quiet, name="Quiet")
    subscribe(setup.client, quiet, quiet_ws.id)  # subscribed, but nothing happened there
    subscribe(setup.client, unsubscribed, setup.workspace.id, enabled=False)
    now = utcnow()
    for user, sent_at in ((sent_long_ago, now - timedelta(days=8)), (sent_this_week, now - timedelta(days=2))):
        db.execute(
            text("UPDATE digest_subscriptions SET last_sent_at = :at WHERE user_id = :u"), {"at": sent_at, "u": user.id}
        )
    db.commit()

    enqueue("digests.send_due", {})

    assert sorted(m.to[0] for m in outbox) == sorted([never_sent.email, sent_long_ago.email])
    sent = setup.client.get(
        "/api/v1/digests/subscription", headers=workspace_headers(never_sent, setup.workspace.id)
    ).json()
    assert sent["lastSentAt"] is not None

    # Running it again sends nothing new: those digests are no longer due.
    enqueue("digests.send_due", {})
    assert len(outbox) == 2


def test_the_weekly_job_skips_users_who_left_the_workspace(setup, azure, db, make_user, add_member):
    finish(setup)
    leaver = make_user()
    add_member(setup.workspace.id, leaver, "admin")
    subscribe(setup.client, leaver, setup.workspace.id)
    db.execute(
        text("DELETE FROM workspace_members WHERE user_id = :u AND workspace_id = :w"),
        {"u": leaver.id, "w": setup.workspace.id},
    )
    db.commit()

    enqueue("digests.send_due", {})

    assert outbox == []
