"""The navbar's analyses menu: the workspace's running runs and the last 3 that ended."""

from __future__ import annotations

from app.features.analysis.tests.fixtures import Setup
from app.features.workspaces.tests.fixtures import workspace_headers

URL = "/api/v1/analysis-runs/recent"


def _queue(setup: Setup, name: str) -> str:
    resp = setup.start(setup.paste(["Checkout is slow", "Love the app"], name=name), name=name)
    assert resp.status_code == 202, resp.text
    return resp.json()["id"]


def _cancel(setup: Setup, run_id: str) -> None:
    resp = setup.client.post(f"{setup.url}/analysis-runs/{run_id}/cancel", headers=setup.headers())
    assert resp.status_code == 200, resp.text


def _activity(setup: Setup, user=None) -> dict:
    resp = setup.client.get(URL, headers=workspace_headers(user or setup.owner, setup.workspace.id))
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_running_runs_are_split_from_the_last_three_that_ended(setup, deferred_jobs):
    ended = [_queue(setup, f"Ended {i}") for i in range(4)]
    for run_id in ended:
        _cancel(setup, run_id)
    running = [_queue(setup, "Running A"), _queue(setup, "Running B")]

    activity = _activity(setup)

    assert [r["runId"] for r in activity["running"]] == running
    assert [r["runId"] for r in activity["recent"]] == list(reversed(ended))[:3]
    first = activity["running"][0]
    assert first["projectId"] == str(setup.project.id)
    assert first["projectName"] == setup.project.name
    assert first["status"] == "queued"
    assert first["commentCount"] == 2
    assert first["displayNumber"] == 5
    assert first["name"] == "Running A"
    assert first["completedAt"] is None
    assert activity["recent"][0]["status"] == "cancelled"
    assert activity["recent"][0]["completedAt"] is not None


def test_other_workspaces_and_projects_the_caller_cannot_view_are_left_out(
    setup, deferred_jobs, make_user, make_workspace, make_project, add_member, add_project_member
):
    member = make_user()
    add_member(setup.workspace.id, member, "member")
    _queue(setup, "Private run")

    shared = Setup(setup.client, setup.owner, setup.workspace, make_project(setup.workspace.id, setup.owner, "Shared"))
    add_project_member(shared.project.id, member, "viewer")
    shared_run = _queue(shared, "Shared run")

    other_owner = make_user()
    other_ws = make_workspace(other_owner, "Other")
    foreign = Setup(setup.client, other_owner, other_ws, make_project(other_ws.id, other_owner, "Foreign"))
    _queue(foreign, "Foreign run")

    assert [r["runId"] for r in _activity(setup, member)["running"]] == [shared_run]
    assert len(_activity(setup)["running"]) == 2


def test_an_empty_workspace_has_no_activity(setup):
    assert _activity(setup) == {"running": [], "recent": []}
