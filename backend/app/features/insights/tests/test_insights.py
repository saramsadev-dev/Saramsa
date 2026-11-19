"""Insights over HTTP: the narrated insights of a run with their review state, reviews, auto-review
rules, and the per-attribute breakdown of a run."""

from __future__ import annotations

from app.features.analysis.tests.fixtures import FEATURES, FEEDBACK
from app.features.identity.tests.fixtures import auth_headers

INSIGHTS = [
    "Delivery Time complaints dominate: orders arrive late and cold.",
    "Customers want to schedule orders ahead.",
]


def finish(setup, texts=None, *, items=None) -> dict:
    """Paste a dataset and run an analysis of it to completion."""
    resp = setup.start(setup.paste(texts, items=items))
    assert resp.status_code == 202, resp.text
    run = resp.json()
    assert run["status"] in ("completed", "partial"), run
    return run


def insights(setup, user=None, **params):
    return setup.client.get(f"{setup.url}/insights", headers=setup.headers(user), params=params)


def review(setup, key, status, user=None, **body):
    return setup.client.put(
        f"{setup.url}/insights/{key}/review", headers=setup.headers(user), json={"status": status, **body}
    )


def member(make_user, add_member, add_project_member, setup, role):
    user = make_user()
    add_member(setup.workspace.id, user, "member")
    add_project_member(setup.project.id, user, role)
    return user


# --- Listing ------------------------------------------------------------------------------------


def test_insights_are_the_latest_runs_narrated_findings_pending_review(setup, azure):
    setup.add_features()
    azure.narration_insights = ["An old finding."]
    finish(setup)
    azure.narration_insights = INSIGHTS
    latest = finish(setup)

    resp = insights(setup)

    assert resp.status_code == 200, resp.text
    page = resp.json()
    assert page["total"] == 2
    first, second = page["items"]
    assert [first["text"], second["text"]] == INSIGHTS
    assert first["runId"] == latest["id"]
    assert first["status"] == "pending"
    assert first["reviewedAt"] is None and first["reviewedById"] is None and first["reviewSource"] is None
    # Features named in the insight are linked to it.
    assert first["features"] == [{"key": "delivery_time", "name": "Delivery Time"}]
    assert second["features"] == []
    assert len(first["key"]) == 16 and first["key"] != second["key"]


def test_a_given_run_lists_its_own_insights(setup, azure):
    setup.add_features()
    azure.narration_insights = ["An old finding."]
    old = finish(setup)
    azure.narration_insights = INSIGHTS
    finish(setup)

    page = insights(setup, runId=old["id"]).json()

    assert [i["text"] for i in page["items"]] == ["An old finding."]
    assert page["items"][0]["runId"] == old["id"]


def test_without_a_finished_run_there_are_no_insights(setup):
    page = insights(setup).json()
    assert page == {"items": [], "total": 0, "limit": 0, "offset": 0}


def test_one_insight_by_key(setup, azure):
    setup.add_features()
    azure.narration_insights = INSIGHTS
    finish(setup)
    key = insights(setup).json()["items"][0]["key"]

    resp = setup.client.get(f"{setup.url}/insights/{key}", headers=setup.headers())

    assert resp.status_code == 200
    assert resp.json()["text"] == INSIGHTS[0]
    missing = setup.client.get(f"{setup.url}/insights/0123456789abcdef", headers=setup.headers())
    assert missing.status_code == 404


# --- Reviews ------------------------------------------------------------------------------------


def test_editors_review_insights_and_the_review_follows_the_insight_into_later_runs(
    setup, azure, make_user, add_member, add_project_member
):
    setup.add_features()
    azure.narration_insights = INSIGHTS
    finish(setup)
    editor = member(make_user, add_member, add_project_member, setup, "editor")
    first, second = insights(setup).json()["items"]

    resp = review(setup, first["key"], "approved", editor)
    assert resp.status_code == 200, resp.text
    approved = resp.json()
    assert approved["status"] == "approved"
    assert approved["reviewSource"] == "manual"
    assert approved["reviewedById"] == str(editor.id)
    assert approved["reviewedAt"] is not None
    assert review(setup, second["key"], "ignored", editor).json()["status"] == "ignored"

    # A later run that narrates the same finding shows it as already reviewed.
    azure.narration_insights = [INSIGHTS[0], "Something new."]
    finish(setup)
    page = insights(setup).json()
    assert [(i["text"], i["status"]) for i in page["items"]] == [(INSIGHTS[0], "approved"), ("Something new.", "pending")]

    only_pending = insights(setup, status="pending").json()
    assert [i["text"] for i in only_pending["items"]] == ["Something new."]

    # Back to pending forgets the review.
    reset = review(setup, first["key"], "pending", editor).json()
    assert reset["status"] == "pending" and reset["reviewedAt"] is None


def test_reviewing_an_insight_of_an_older_run(setup, azure):
    setup.add_features()
    azure.narration_insights = ["An old finding."]
    old = finish(setup)
    azure.narration_insights = INSIGHTS
    finish(setup)
    key = insights(setup, runId=old["id"]).json()["items"][0]["key"]

    assert review(setup, key, "approved").status_code == 404
    resp = review(setup, key, "approved", runId=old["id"])
    assert resp.status_code == 200
    assert insights(setup, runId=old["id"]).json()["items"][0]["status"] == "approved"


def test_viewers_cannot_review(setup, azure, make_user, add_member, add_project_member):
    setup.add_features()
    azure.narration_insights = INSIGHTS
    finish(setup)
    viewer = member(make_user, add_member, add_project_member, setup, "viewer")
    key = insights(setup, viewer).json()["items"][0]["key"]

    assert review(setup, key, "approved", viewer).status_code == 403
    assert review(setup, key, "maybe").status_code == 422


# --- Rules --------------------------------------------------------------------------------------


def test_rules_default_until_an_admin_saves_them(setup, make_user, add_member, add_project_member):
    editor = member(make_user, add_member, add_project_member, setup, "editor")
    url = f"{setup.url}/insight-rules"

    defaults = setup.client.get(url, headers=auth_headers(editor))
    assert defaults.status_code == 200
    assert defaults.json() == {
        "autoApprove": {"minConfidence": "medium", "minEvidenceCount": 20, "requireFeatureMatch": False},
        "autoIgnore": {"maxConfidence": "low"},
        "updatedAt": None,
        "updatedById": None,
    }

    body = {
        "autoApprove": {"minConfidence": "high", "minEvidenceCount": 5, "requireFeatureMatch": True},
        "autoIgnore": {"maxConfidence": "medium"},
    }
    assert setup.client.put(url, headers=auth_headers(editor), json=body).status_code == 403
    saved = setup.client.put(url, headers=setup.headers(), json=body)
    assert saved.status_code == 200, saved.text
    assert saved.json()["autoApprove"] == body["autoApprove"]
    assert saved.json()["updatedById"] == str(setup.owner.id)
    assert setup.client.get(url, headers=setup.headers()).json()["autoIgnore"] == {"maxConfidence": "medium"}


def test_applying_rules_approves_confident_well_evidenced_insights_and_skips_reviewed_ones(setup, azure):
    setup.add_features()
    azure.narration_insights = [*INSIGHTS, "A third finding."]
    finish(setup)  # six comments, every feature match at "high" confidence
    rules = {
        "autoApprove": {"minConfidence": "high", "minEvidenceCount": 6, "requireFeatureMatch": True},
        "autoIgnore": {"maxConfidence": "low"},
    }
    setup.client.put(f"{setup.url}/insight-rules", headers=setup.headers(), json=rules)
    items = insights(setup).json()["items"]
    review(setup, items[2]["key"], "ignored")

    resp = setup.client.post(f"{setup.url}/insight-rules/apply", headers=setup.headers(), json={})

    assert resp.status_code == 200, resp.text
    assert resp.json() == {"runId": items[0]["runId"], "approved": 1, "ignored": 0, "skipped": 2}
    statuses = {i["text"]: (i["status"], i["reviewSource"]) for i in insights(setup).json()["items"]}
    # Names no feature: fails ``requireFeatureMatch``; confidence is not low enough to ignore it.
    assert statuses == {
        INSIGHTS[0]: ("approved", "rule"),
        INSIGHTS[1]: ("pending", None),
        "A third finding.": ("ignored", "manual"),
    }


def test_applying_rules_ignores_insights_of_a_low_confidence_run(setup, azure):
    setup.add_features()
    azure.narration_insights = INSIGHTS

    def low_confidence(comment: str) -> dict:
        word, name, sentiment = ("late", "Delivery Time", "negative")
        matched = [{"aspect": name, "confidence": "low", "sentiment": sentiment}] if word in comment else []
        return {"matched": matched, "overall_sentiment": sentiment if matched else "none"}

    azure.classify = low_confidence
    finish(setup)

    resp = setup.client.post(f"{setup.url}/insight-rules/apply", headers=setup.headers(), json={})

    assert resp.json()["approved"] == 0 and resp.json()["ignored"] == 2
    assert {i["status"] for i in insights(setup).json()["items"]} == {"ignored"}


def test_applying_rules_needs_an_admin_and_a_finished_run(setup, azure, make_user, add_member, add_project_member):
    editor = member(make_user, add_member, add_project_member, setup, "editor")
    url = f"{setup.url}/insight-rules/apply"
    assert setup.client.post(url, headers=auth_headers(editor), json={}).status_code == 403
    assert setup.client.post(url, headers=setup.headers(), json={}).status_code == 404


# --- Breakdown ----------------------------------------------------------------------------------


def test_breakdown_segments_a_runs_comments_by_an_attribute(setup, azure):
    setup.add_features()
    run = finish(setup, items=[
        {"text": FEEDBACK[0], "attributes": {"platform": "iOS"}},  # Delivery Time, negative
        {"text": FEEDBACK[3], "attributes": {"platform": "iOS"}},  # Delivery Time, positive
        {"text": FEEDBACK[1], "attributes": {"platform": "Android"}},  # Refunds, negative
        {"text": FEEDBACK[4], "attributes": {"platform": "Android"}},  # no feature
        {"text": FEEDBACK[2]},  # iOS App, no platform
    ])

    resp = setup.client.get(
        f"{setup.url}/insights/breakdown", headers=setup.headers(), params={"groupBy": "platform", "runId": run["id"]}
    )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["runId"] == run["id"] and body["groupBy"] == "platform"
    assert body["withoutValue"] == 1
    segments = {s["value"]: s for s in body["segments"]}
    assert list(segments) == ["Android", "iOS"] or list(segments) == ["iOS", "Android"]
    ios = segments["iOS"]
    assert ios["commentCount"] == 2
    assert ios["sentimentCounts"] == {"positive": 1, "negative": 1, "neutral": 0}
    assert ios["features"] == [{
        "key": "delivery_time", "name": "Delivery Time", "commentCount": 2,
        "sentimentCounts": {"positive": 1, "negative": 1, "neutral": 0},
    }]
    android = segments["Android"]
    assert android["commentCount"] == 2
    assert android["sentimentCounts"] == {"positive": 0, "negative": 1, "neutral": 1}
    assert [f["key"] for f in android["features"]] == ["refunds"]

    # Defaults to the latest run; an attribute nobody has gives no segments.
    other = setup.client.get(f"{setup.url}/insights/breakdown", headers=setup.headers(), params={"groupBy": "plan"})
    assert other.json()["segments"] == [] and other.json()["withoutValue"] == 5


# --- Access -------------------------------------------------------------------------------------


def test_access_viewers_read_outsiders_get_403_and_other_projects_runs_are_404(
    setup, azure, make_user, make_workspace, make_project, add_member, add_project_member
):
    setup.add_features(FEATURES)
    run = finish(setup)
    viewer = member(make_user, add_member, add_project_member, setup, "viewer")
    assert insights(setup, viewer).status_code == 200
    assert setup.client.get(f"{setup.url}/insight-rules", headers=auth_headers(viewer)).status_code == 200

    outsider = make_user()
    assert insights(setup, outsider).status_code == 403

    other_owner = make_user()
    other = make_project(make_workspace(other_owner).id, other_owner)
    resp = setup.client.get(
        f"/api/v1/projects/{other.id}/insights", headers=auth_headers(other_owner), params={"runId": run["id"]}
    )
    assert resp.status_code == 404
    breakdown = setup.client.get(
        f"/api/v1/projects/{other.id}/insights/breakdown", headers=auth_headers(other_owner),
        params={"runId": run["id"], "groupBy": "platform"},
    )
    assert breakdown.status_code == 404
