"""Project summaries: the latest finished run's sentiment and comment count, and the open
work items, for a page of projects in one request."""

from __future__ import annotations

from app.features.analysis.tests.fixtures import DeferredJobs
from app.features.identity.tests.fixtures import auth_headers
from app.jobs.runner import set_job_runner

URL = "/api/v1/project-summaries"


def _summaries(client, user, *project_ids) -> dict[str, dict]:
    resp = client.get(URL, headers=auth_headers(user), params={"projectIds": [str(p) for p in project_ids]})
    assert resp.status_code == 200, resp.text
    page = resp.json()
    assert page["total"] == len(page["items"])
    return {s["projectId"]: s for s in page["items"]}


def test_summary_reflects_the_latest_finished_run_and_open_work_items(wi):
    wi.generated()
    items = wi.items(limit=100)["items"]
    assert len(items) >= 2
    wi.post(f"work-items/{items[0]['id']}/dismiss", json={"reason": "already_known"})
    project_id = str(wi.setup.project.id)

    summary = _summaries(wi.client, wi.setup.owner, project_id)[project_id]

    run = wi.setup.get(wi.run["id"]).json()
    assert summary["lastAnalysedAt"] == run["completedAt"]
    # FEEDBACK: 4 negative (late x2, refund, crash), 1 positive (quick), 1 about nothing (neutral).
    assert summary["sentiment"] == {"positive": 1, "neutral": 0, "negative": 4, "mixed": 0, "none": 1}
    assert summary["commentCount"] == 6
    assert summary["workItemCount"] == len(items) - 1


def test_projects_without_runs_or_work_items_have_empty_summaries(client, make_user, make_workspace, make_project):
    owner = make_user()
    ws = make_workspace(owner)
    project = make_project(ws.id, owner)

    summary = _summaries(client, owner, project.id)[str(project.id)]

    assert summary == {
        "projectId": str(project.id),
        "lastAnalysedAt": None,
        "sentiment": None,
        "commentCount": 0,
        "workItemCount": 0,
    }


def test_a_newer_unfinished_run_does_not_replace_the_finished_one(wi):
    project_id = str(wi.setup.project.id)
    before = _summaries(wi.client, wi.setup.owner, project_id)[project_id]
    set_job_runner(DeferredJobs())
    try:
        queued = wi.setup.start(wi.setup.paste(["Only one comment"], name="Second"))
    finally:
        set_job_runner(None)
    assert queued.status_code == 202 and queued.json()["status"] == "queued"

    after = _summaries(wi.client, wi.setup.owner, project_id)[project_id]

    assert after == before
    assert after["commentCount"] == 6


def test_projects_the_caller_cannot_view_are_left_out(
    client, make_user, make_workspace, add_member, make_project, add_project_member
):
    owner, member, outsider_owner = make_user(), make_user(), make_user()
    ws = make_workspace(owner)
    add_member(ws.id, member, "member")
    shared = make_project(ws.id, owner, "Shared")
    private = make_project(ws.id, owner, "Private")
    add_project_member(shared.id, member, "viewer")
    other_ws = make_workspace(outsider_owner, "Other")
    foreign = make_project(other_ws.id, outsider_owner, "Foreign")

    seen = _summaries(client, member, shared.id, private.id, foreign.id, "00000000-0000-0000-0000-000000000000")
    assert set(seen) == {str(shared.id)}

    # A workspace owner sees every project of their workspace, but not another workspace's.
    assert set(_summaries(client, owner, shared.id, private.id, foreign.id)) == {str(shared.id), str(private.id)}


def test_project_ids_are_required_and_capped(client, make_user):
    user = make_user()
    assert client.get(URL, headers=auth_headers(user)).status_code == 422
    too_many = {"projectIds": ["00000000-0000-0000-0000-000000000000"] * 101}
    assert client.get(URL, headers=auth_headers(user), params=too_many).status_code == 422
    assert client.get(URL, params={"projectIds": ["00000000-0000-0000-0000-000000000000"]}).status_code == 401
