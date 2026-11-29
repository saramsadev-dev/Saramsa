"""Breakdown over HTTP: a run's classified comments segmented by one context attribute."""

from __future__ import annotations

from app.features.analysis.tests.fixtures import FEATURES, FEEDBACK
from app.features.identity.tests.fixtures import auth_headers


def finish(setup, texts=None, *, items=None) -> dict:
    """Paste a dataset and run an analysis of it to completion."""
    resp = setup.start(setup.paste(texts, items=items))
    assert resp.status_code == 202, resp.text
    run = resp.json()
    assert run["status"] in ("completed", "partial"), run
    return run


def breakdown(setup, user=None, **params):
    return setup.client.get(f"{setup.url}/insights/breakdown", headers=setup.headers(user), params=params)


def member(make_user, add_member, add_project_member, setup, role):
    user = make_user()
    add_member(setup.workspace.id, user, "member")
    add_project_member(setup.project.id, user, role)
    return user


def test_breakdown_segments_a_runs_comments_by_an_attribute(setup, azure):
    setup.add_features()
    run = finish(setup, items=[
        {"text": FEEDBACK[0], "attributes": {"platform": "iOS"}},  # Delivery Time, negative
        {"text": FEEDBACK[3], "attributes": {"platform": "iOS"}},  # Delivery Time, positive
        {"text": FEEDBACK[1], "attributes": {"platform": "Android"}},  # Refunds, negative
        {"text": FEEDBACK[4], "attributes": {"platform": "Android"}},  # no feature
        {"text": FEEDBACK[2]},  # iOS App, no platform
    ])

    resp = breakdown(setup, groupBy="platform", runId=run["id"])

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["runId"] == run["id"] and body["groupBy"] == "platform"
    assert body["withoutValue"] == 1
    segments = {s["value"]: s for s in body["segments"]}
    assert list(segments) == ["Android", "iOS"] or list(segments) == ["iOS", "Android"]
    ios = segments["iOS"]
    assert ios["commentCount"] == 2
    assert ios["sentimentCounts"] == {"positive": 1, "negative": 1, "neutral": 0, "mixed": 0, "none": 0}
    assert ios["features"] == [{
        "key": "delivery_time", "name": "Delivery Time", "commentCount": 2,
        "sentimentCounts": {"positive": 1, "negative": 1, "neutral": 0, "mixed": 0, "none": 0},
    }]
    android = segments["Android"]
    assert android["commentCount"] == 2
    assert android["sentimentCounts"] == {"positive": 0, "negative": 1, "neutral": 0, "mixed": 0, "none": 1}
    assert [f["key"] for f in android["features"]] == ["refunds"]

    # Defaults to the latest run; an attribute nobody has gives no segments.
    other = breakdown(setup, groupBy="plan")
    assert other.json()["runId"] == run["id"]
    assert other.json()["segments"] == [] and other.json()["withoutValue"] == 5


def test_breakdown_without_a_finished_run_is_404(setup):
    assert breakdown(setup, groupBy="platform").status_code == 404


def test_access_viewers_read_outsiders_get_403_and_other_projects_runs_are_404(
    setup, azure, make_user, make_workspace, make_project, add_member, add_project_member
):
    setup.add_features(FEATURES)
    run = finish(setup)
    viewer = member(make_user, add_member, add_project_member, setup, "viewer")
    assert breakdown(setup, viewer, groupBy="platform").status_code == 200

    outsider = make_user()
    assert breakdown(setup, outsider, groupBy="platform").status_code == 403

    other_owner = make_user()
    other = make_project(make_workspace(other_owner).id, other_owner)
    resp = setup.client.get(
        f"/api/v1/projects/{other.id}/insights/breakdown", headers=auth_headers(other_owner),
        params={"runId": run["id"], "groupBy": "platform"},
    )
    assert resp.status_code == 404
