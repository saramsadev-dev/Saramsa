"""Trends over HTTP: per-run time series of the project's sentiment and features, one feature's
series, and the comparison of two runs."""

from __future__ import annotations

import pytest

from app.features.analysis.tests.fixtures import FEEDBACK
from app.features.identity.tests.fixtures import auth_headers

#: Delivery Time 3 (1 positive, 2 negative), Refunds 1 negative, one unmapped comment.
FIRST = [t for t in FEEDBACK if "crash" not in t]
#: Delivery Time 3 (2 positive, 1 negative), Refunds 2 negative, iOS App 1 negative (new).
SECOND = [
    "Delivery was quick tonight.",
    "Quick again, thanks.",
    "The courier was late once.",
    "Where is my refund?",
    "The refund is slow.",
    "The app crashes on start.",
]


def finish(setup, texts) -> dict:
    run = setup.start(setup.paste(texts)).json()
    assert run["status"] == "completed", run
    return run


@pytest.fixture
def two_runs(setup, azure):
    setup.add_features()
    return finish(setup, FIRST), finish(setup, SECOND)


def feature(body: dict, key: str) -> dict:
    return next(f for f in body["features"] if f["key"] == key)


def test_trends_show_each_run_and_the_change_per_feature(setup, two_runs):
    first, second = two_runs

    resp = setup.client.get(f"{setup.url}/trends", headers=setup.headers())

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [r["runId"] for r in body["runs"]] == [first["id"], second["id"]]
    assert body["runs"][0]["items"] == 5 and body["runs"][0]["unmappedShare"] == 20.0
    assert body["runs"][1]["items"] == 6 and body["runs"][1]["unmappedShare"] == 0.0
    assert body["runs"][1]["displayNumber"] == 2

    delivery = feature(body, "delivery_time")
    assert delivery["name"] == "Delivery Time"
    assert delivery["coverage"] == {"present": 2, "total": 2}
    assert delivery["status"] == "stable"
    assert [p["commentCount"] for p in delivery["series"]] == [3, 3]
    assert [p["sentiment"]["negative"] for p in delivery["series"]] == pytest.approx([66.7, 33.3], abs=0.1)
    assert delivery["change"]["commentCount"] == 0
    assert delivery["change"]["negative"] == pytest.approx(-33.3, abs=0.1)
    assert delivery["change"]["positive"] == pytest.approx(33.3, abs=0.1)

    refunds = feature(body, "refunds")
    assert refunds["change"]["commentCount"] == 1 and refunds["change"]["negative"] == 0

    ios = feature(body, "ios_app")
    assert ios["coverage"] == {"present": 1, "total": 2} and ios["status"] == "partial"
    assert ios["change"] is None
    assert [p["runId"] for p in ios["series"]] == [second["id"]]

    # Most mentioned in the latest run first.
    assert [f["key"] for f in body["features"]] == ["delivery_time", "refunds", "ios_app"]
    assert body["alerts"] == [{"type": "emerging", "featureKey": "ios_app", "runId": second["id"], "delta": None}]


def test_trends_alert_on_a_negative_spike_and_an_unmapped_surge(setup, azure):
    setup.add_features()
    finish(setup, ["Delivery was quick.", "Quick as always.", "Refund done fast? no, refund missing."])
    latest = finish(setup, ["Late again.", "So late.", "Schedule orders please.", "Add dark mode."])

    body = setup.client.get(f"{setup.url}/trends", headers=setup.headers()).json()

    alerts = {(a["type"], a["featureKey"]): a for a in body["alerts"]}
    spike = alerts[("negative_spike", "delivery_time")]
    assert spike["runId"] == latest["id"] and spike["delta"] == 100.0
    assert alerts[("unmapped_surge", None)]["delta"] == 50.0


def test_trends_limit_to_the_latest_runs(setup, two_runs):
    _, second = two_runs
    body = setup.client.get(f"{setup.url}/trends", headers=setup.headers(), params={"limit": 1}).json()
    assert [r["runId"] for r in body["runs"]] == [second["id"]]
    assert feature(body, "delivery_time")["change"] is None


def test_one_features_trend(setup, two_runs):
    first, second = two_runs

    resp = setup.client.get(f"{setup.url}/trends/features/refunds", headers=setup.headers())

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["key"] == "refunds" and body["name"] == "Refunds"
    assert [(p["runId"], p["commentCount"]) for p in body["series"]] == [(first["id"], 1), (second["id"], 2)]
    assert body["coverage"] == {"present": 2, "total": 2}
    assert setup.client.get(f"{setup.url}/trends/features/nope", headers=setup.headers()).status_code == 404


def test_comparing_two_runs(setup, two_runs):
    first, second = two_runs

    resp = setup.client.get(
        f"{setup.url}/trends/compare", headers=setup.headers(), params={"baseRunId": first["id"], "runId": second["id"]}
    )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["base"]["runId"] == first["id"] and body["current"]["runId"] == second["id"]
    assert body["change"]["items"] == 1
    by_key = {f["key"]: f for f in body["features"]}
    assert by_key["delivery_time"]["status"] == "present"
    assert by_key["delivery_time"]["change"]["negative"] == pytest.approx(-33.3, abs=0.1)
    assert by_key["refunds"]["base"]["commentCount"] == 1 and by_key["refunds"]["current"]["commentCount"] == 2
    assert by_key["refunds"]["change"]["commentCount"] == 1
    assert by_key["ios_app"]["status"] == "new"
    assert by_key["ios_app"]["base"] is None and by_key["ios_app"]["change"] is None

    reverse = setup.client.get(
        f"{setup.url}/trends/compare", headers=setup.headers(), params={"baseRunId": second["id"], "runId": first["id"]}
    ).json()
    assert {f["key"]: f["status"] for f in reverse["features"]}["ios_app"] == "gone"


def test_comparing_needs_finished_runs_of_the_project(
    setup, azure, two_runs, make_user, make_workspace, make_project
):
    first, _ = two_runs
    azure.narration_status = 500
    failed = setup.start(setup.paste(["Late again."])).json()
    assert failed["status"] == "failed"

    url = f"{setup.url}/trends/compare"
    resp = setup.client.get(url, headers=setup.headers(), params={"baseRunId": first["id"], "runId": failed["id"]})
    assert resp.status_code == 409

    owner = make_user()
    other = make_project(make_workspace(owner).id, owner)
    resp = setup.client.get(
        f"/api/v1/projects/{other.id}/trends/compare", headers=auth_headers(owner),
        params={"baseRunId": first["id"], "runId": first["id"]},
    )
    assert resp.status_code == 404


def test_viewers_read_trends_and_outsiders_cannot(setup, two_runs, make_user, add_member, add_project_member):
    viewer = make_user()
    add_member(setup.workspace.id, viewer, "member")
    add_project_member(setup.project.id, viewer, "viewer")
    assert setup.client.get(f"{setup.url}/trends", headers=auth_headers(viewer)).status_code == 200
    assert setup.client.get(f"{setup.url}/trends", headers=auth_headers(make_user())).status_code == 403


def test_trends_of_a_project_without_runs_are_empty(setup):
    body = setup.client.get(f"{setup.url}/trends", headers=setup.headers()).json()
    assert body == {"runs": [], "features": [], "alerts": []}
