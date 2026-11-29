"""Analysis runs over HTTP: starting, the pipeline's results, partial runs, retry, resume, cancel."""

from __future__ import annotations

import pytest
from sqlalchemy import text

from app.features.analysis.service import ESTIMATED_TOKENS_PER_COMMENT
from app.features.analysis.tests.fixtures import FEEDBACK
from app.features.identity.tests.fixtures import auth_headers
from app.features.workspaces.tests.fixtures import workspace_headers


def _feature(results: dict, key: str) -> dict:
    return next(f for f in results["features"] if f["key"] == key)


def test_mixed_and_no_opinion_are_preserved_in_api_totals_and_filters(setup, azure):
    setup.add_features()
    azure.classify = lambda comment: {
        "matched": [{"aspect": "Delivery Time", "confidence": "high",
                     "sentiment": "mixed" if "but" in comment else "none"}],
        "overall_sentiment": "mixed" if "but" in comment else "none", "is_feedback": True,
    }
    run = setup.start(setup.paste(["Delivery is quick but sometimes late", "When does delivery arrive?"])).json()
    results = setup.get(run["id"]).json()["results"]
    assert results["totals"]["mixed"] == 1 and results["totals"]["none"] == 1
    assert results["totals"]["neutral"] == 0
    assert _feature(results, "delivery_time")["sentimentCounts"]["mixed"] == 1
    assert setup.extractions(run["id"], feature="delivery_time", sentiment="mixed").json()["total"] == 1
    assert setup.extractions(run["id"], feature="delivery_time", sentiment="none").json()["total"] == 1


def test_a_run_classifies_every_item_aggregates_and_narrates(setup, azure):
    taxonomy = setup.add_features()
    dataset_id = setup.paste(items=[
        *({"text": t} for t in FEEDBACK),
        {"text": "Refund took two weeks.", "attributes": {"plan": "Pro", "platform": "iOS"}},
    ])

    resp = setup.start(dataset_id)

    assert resp.status_code == 202, resp.text
    run = resp.json()
    assert run["status"] == "completed"
    assert run["datasetId"] == dataset_id
    assert run["taxonomyId"] == taxonomy["id"]
    assert run["displayNumber"] == 1
    assert run["name"] == "Analysis #1"
    assert run["error"] is None
    assert run["completedAt"] is not None
    assert run["progress"] == {
        "itemsTotal": 7, "itemsClassified": 7, "itemsFailed": 0,
        "batchesTotal": 1, "batchesDone": 1, "batchesFailed": 0,
    }

    results = setup.get(run["id"]).json()["results"]
    assert results["totals"] == {
        "items": 7, "classified": 7, "failed": 0, "mapped": 6, "unmapped": 1,
        "positive": 1, "negative": 5, "neutral": 0, "mixed": 0, "none": 1, "notFeedback": 0,
    }
    delivery = _feature(results, "delivery_time")
    assert delivery["name"] == "Delivery Time"
    assert delivery["commentCount"] == 3
    assert delivery["sentimentCounts"] == {"positive": 1, "negative": 2, "neutral": 0, "mixed": 0, "none": 0}
    # Narration's description and themes replace the defaults.
    assert delivery["description"] == "Orders arrive late and cold."
    assert delivery["keywords"] == ["late cold food", "courier got lost"]
    assert [s["text"] for s in delivery["sampleComments"]["positive"]] == ["Delivery was quick tonight, great job."]
    refunds = _feature(results, "refunds")
    assert refunds["commentCount"] == 2
    # No narrated themes for refunds: statistical keywords stay.
    assert refunds["keywords"]
    assert _feature(results, "ios_app")["commentCount"] == 1
    assert results["insights"] == ["Late deliveries drive most complaints."]
    assert results["dimensions"]["plan"] == {"Pro": 1}

    # Each comment was classified once, on its text alone: context attributes stay out.
    assert sorted(azure.classified) == sorted([*FEEDBACK, "Refund took two weeks."])
    refund_request = next(m for m in azure.classify_messages if "Refund took two weeks." in m)
    assert "Plan" not in refund_request and "Pro" not in refund_request
    # Narration sees them as a bracket prefix on that comment (the prompt holds the input as JSON).
    assert len(azure.narrations) == 1 and azure.discoveries == 0
    narration_prompt = azure.narrations[0]["system"]
    assert "[Plan: Pro | Platform: iOS]\\nRefund took two weeks." in narration_prompt
    assert "]\\nThe refund for my double charge" not in narration_prompt

    extractions = setup.extractions(run["id"], limit=100).json()
    assert extractions["total"] == 7
    by_text = {e["text"]: e for e in extractions["items"]}
    late = by_text[FEEDBACK[0]]
    assert late["sentiment"] == "negative"
    assert late["features"] == [{"key": "delivery_time", "name": "Delivery Time", "sentiment": "negative", "confidence": "high"}]
    assert by_text[FEEDBACK[4]]["features"] == [] and by_text[FEEDBACK[4]]["sentiment"] == "none"


def test_starting_a_run_charges_the_analysis_quota_and_usage_is_billed_to_the_workspace(setup, azure, db):
    setup.add_features()
    run = setup.start(setup.paste()).json()

    usage = setup.client.get("/api/v1/billing/usage", headers=workspace_headers(setup.owner, setup.workspace.id)).json()
    assert usage["analysis"]["used"] == 1
    assert usage["llmTokens"]["used"] == 6 * 340 + 3500 + 70
    rows = db.execute(
        text("SELECT task_type, count(*) FROM llm_usage WHERE workspace_id = :ws AND project_id = :p GROUP BY task_type"),
        {"ws": setup.workspace.id, "p": setup.project.id},
    ).all()
    assert dict(rows) == {"analysis_classification": 6, "analysis_narration": 1, "analysis_gap_review": 1}
    review = run["results"]["gapReview"]
    assert review["reviewed"] == review["total"] == 1
    assert list(review["topics"][0]["evidence"].values()) == [FEEDBACK[4]]
    assert run["status"] == "completed"


def test_quota_exhausted_refuses_the_run(setup, azure, settings):
    setup.add_features()
    dataset_id = setup.paste()
    settings(quota_analysis_per_month=0)

    resp = setup.start(dataset_id)

    assert resp.status_code == 429
    assert resp.json()["error"]["code"] == "quota_exceeded"
    assert setup.client.get(f"{setup.url}/analysis-runs", headers=setup.headers()).json()["total"] == 0
    assert azure.classified == []


def test_a_run_is_refused_when_the_token_quota_is_used_up(setup, azure, settings):
    setup.add_features()
    dataset_id = setup.paste()
    settings(quota_llm_tokens_per_month=0)

    resp = setup.start(dataset_id)

    assert resp.status_code == 429
    assert resp.json()["error"]["details"]["kind"] == "llm_tokens"
    assert setup.client.get(f"{setup.url}/analysis-runs", headers=setup.headers()).json()["total"] == 0
    usage = setup.client.get("/api/v1/billing/usage", headers=workspace_headers(setup.owner, setup.workspace.id)).json()
    assert usage["analysis"]["used"] == 0
    assert azure.classified == []


def test_a_run_whose_estimated_tokens_exceed_what_is_left_is_refused(setup, azure, settings):
    setup.add_features()
    dataset_id = setup.paste()
    needed = len(FEEDBACK) * ESTIMATED_TOKENS_PER_COMMENT
    settings(quota_llm_tokens_per_month=needed - 1)

    resp = setup.start(dataset_id)

    assert resp.status_code == 429
    error = resp.json()["error"]
    assert error["code"] == "quota_exceeded"
    assert error["message"].startswith(f"This analysis needs about {needed:,} tokens; {needed - 1:,} left this month.")
    assert error["details"]["needed"] == needed
    assert azure.classified == []


def test_a_run_whose_estimated_tokens_fit_starts(setup, azure, settings):
    setup.add_features()
    dataset_id = setup.paste()
    settings(quota_llm_tokens_per_month=len(FEEDBACK) * ESTIMATED_TOKENS_PER_COMMENT)

    resp = setup.start(dataset_id)

    assert resp.status_code == 202, resp.text
    assert resp.json()["status"] == "completed"


def test_features_are_discovered_first_when_the_project_has_none(setup, azure):
    dataset_id = setup.paste()

    run = setup.start(dataset_id).json()

    assert run["status"] == "completed"
    assert azure.discoveries == 1
    taxonomy = setup.client.get(f"{setup.url}/feature-taxonomy", headers=setup.headers()).json()
    assert run["taxonomyId"] == taxonomy["id"]
    assert taxonomy["analysesSinceRegeneration"] == 1
    assert _feature(setup.get(run["id"]).json()["results"], "delivery_time")["commentCount"] == 3


def test_rediscover_option_replaces_the_features_before_classifying(setup, azure):
    old = setup.add_features([{"name": "Pricing"}])
    run = setup.start(setup.paste(), rediscoverFeatures=True).json()

    assert azure.discoveries == 1
    assert run["taxonomyId"] != old["id"]
    assert _feature(setup.get(run["id"]).json()["results"], "refunds")["commentCount"] == 1


def test_a_poorly_mapped_run_replaces_the_features_and_classifies_again(setup, azure):
    setup.add_features([{"name": "Pricing"}, {"name": "Menu"}])
    # With the old features nothing maps; after rediscovery the rules match again.
    run = setup.start(setup.paste()).json()

    assert run["status"] == "completed"
    assert azure.discoveries == 1
    assert len(azure.classified) == 2 * len(FEEDBACK)
    taxonomy = setup.client.get(f"{setup.url}/feature-taxonomy", headers=setup.headers()).json()
    assert run["taxonomyId"] == taxonomy["id"]
    assert [f["key"] for f in taxonomy["features"]] == ["delivery_time", "refunds", "ios_app"]
    assert setup.extractions(run["id"]).json()["total"] == len(FEEDBACK)


def test_failing_comments_make_the_run_partial_and_retry_processes_only_them(setup, azure, settings):
    settings(analysis_batch_size=2)
    setup.add_features()
    dataset_id = setup.paste()
    azure.fail_when = lambda comment: "refund" in comment

    run = setup.start(dataset_id).json()

    assert run["status"] == "partial"
    assert run["progress"]["itemsClassified"] == 5
    assert run["progress"]["itemsFailed"] == 1
    assert run["progress"]["batchesTotal"] == 3 and run["progress"]["batchesFailed"] == 1
    results = setup.get(run["id"]).json()["results"]
    assert results["totals"]["failed"] == 1
    assert all(f["key"] != "refunds" for f in results["features"])
    assert setup.extractions(run["id"]).json()["total"] == 5

    azure.fail_when = lambda comment: False
    azure.classified.clear()
    resp = setup.client.post(f"{setup.url}/analysis-runs/{run['id']}/retry", headers=setup.headers())

    assert resp.status_code == 202, resp.text
    retried = resp.json()
    assert retried["status"] == "completed"
    assert azure.classified == [FEEDBACK[1]]
    assert setup.extractions(run["id"]).json()["total"] == 6
    assert _feature(setup.get(run["id"]).json()["results"], "refunds")["commentCount"] == 1
    # A retry continues the same run: no second analysis is charged.
    usage = setup.client.get("/api/v1/billing/usage", headers=workspace_headers(setup.owner, setup.workspace.id)).json()
    assert usage["analysis"]["used"] == 1


def test_a_run_where_most_comments_fail_is_failed(setup, azure):
    setup.add_features()
    azure.fail_when = lambda comment: "great" not in comment

    run = setup.start(setup.paste()).json()

    assert run["status"] == "failed"
    assert "5 of 6" in run["error"]
    assert setup.extractions(run["id"]).json()["total"] == 1


class WorkerDied(BaseException):
    """Stands in for the worker process dying mid-run."""


def test_rerunning_the_job_after_a_crash_skips_items_already_classified(setup, azure, settings, deferred_jobs):
    settings(analysis_batch_size=1, analysis_concurrency=1)
    setup.add_features()
    run = setup.start(setup.paste()).json()
    assert run["status"] == "queued"

    def die_on_fourth(comment):
        if len(azure.classified) == 3:
            raise WorkerDied()

    azure.on_classify = die_on_fourth
    with pytest.raises(WorkerDied):
        deferred_jobs.run_next()
    assert setup.get(run["id"]).json()["status"] == "running"
    assert setup.extractions(run["id"]).json()["total"] == 3

    azure.on_classify = None
    first_pass = list(azure.classified)
    azure.classified.clear()
    deferred_jobs.queued.append(("analysis.run", {"analysis_run_id": run["id"]}))  # the engine retries the job
    deferred_jobs.run_next()

    finished = setup.get(run["id"]).json()
    assert finished["status"] == "completed"
    assert sorted(first_pass + azure.classified) == sorted(FEEDBACK)
    assert setup.extractions(run["id"]).json()["total"] == 6
    assert finished["results"]["totals"]["classified"] == 6


def test_running_a_finished_run_again_does_nothing(setup, azure, deferred_jobs):
    setup.add_features()
    run = setup.start(setup.paste()).json()
    deferred_jobs.run_next()
    calls = len(azure.classified)

    deferred_jobs.queued.append(("analysis.run", {"analysis_run_id": run["id"]}))
    deferred_jobs.run_next()

    assert len(azure.classified) == calls
    assert setup.get(run["id"]).json()["status"] == "completed"


def test_cancel_stops_further_batches(setup, azure, settings, deferred_jobs):
    settings(analysis_batch_size=1, analysis_concurrency=1)
    setup.add_features()
    run = setup.start(setup.paste()).json()

    def cancel_on_second(comment):
        if len(azure.classified) == 1:
            resp = setup.client.post(f"{setup.url}/analysis-runs/{run['id']}/cancel", headers=setup.headers())
            assert resp.status_code == 200, resp.text
            assert resp.json()["status"] == "cancelled"

    azure.on_classify = cancel_on_second
    deferred_jobs.run_next()

    cancelled = setup.get(run["id"]).json()
    assert cancelled["status"] == "cancelled"
    assert len(azure.classified) == 2  # the batch in flight finishes; no further batch starts
    assert setup.extractions(run["id"]).json()["total"] == 2
    assert azure.narrations == []
    assert cancelled["results"] is None


def test_cancelling_a_queued_run_means_the_job_does_nothing(setup, azure, deferred_jobs):
    setup.add_features()
    run = setup.start(setup.paste()).json()
    assert setup.client.post(f"{setup.url}/analysis-runs/{run['id']}/cancel", headers=setup.headers()).status_code == 200

    deferred_jobs.run_next()

    assert azure.classified == []
    assert setup.get(run["id"]).json()["status"] == "cancelled"


def test_finished_runs_cannot_be_cancelled_and_completed_runs_cannot_be_retried(setup, azure):
    setup.add_features()
    run = setup.start(setup.paste()).json()

    cancel = setup.client.post(f"{setup.url}/analysis-runs/{run['id']}/cancel", headers=setup.headers())
    retry = setup.client.post(f"{setup.url}/analysis-runs/{run['id']}/retry", headers=setup.headers())

    assert cancel.status_code == 409
    assert retry.status_code == 409


def test_a_running_run_cannot_be_deleted(setup, azure, deferred_jobs):
    setup.add_features()
    run = setup.start(setup.paste()).json()

    resp = setup.client.delete(f"{setup.url}/analysis-runs/{run['id']}", headers=setup.headers())

    assert resp.status_code == 409


def test_narration_failure_fails_the_run_and_retry_only_narrates(setup, azure, settings):
    settings(narration_max_attempts=2)
    setup.add_features()
    azure.narration_status = 500

    run = setup.start(setup.paste()).json()

    assert run["status"] == "failed"
    assert "narration" in run["error"].lower()
    assert len(azure.narrations) == 2
    assert setup.extractions(run["id"]).json()["total"] == 6

    azure.narration_status = 200
    azure.classified.clear()
    retried = setup.client.post(f"{setup.url}/analysis-runs/{run['id']}/retry", headers=setup.headers()).json()

    assert retried["status"] == "completed"
    assert azure.classified == []
    assert len(azure.narrations) == 3
    assert retried["error"] is None


# --- Reading, renaming, deleting ----------------------------------------------------------------


def test_list_rename_and_delete(setup, azure):
    setup.add_features()
    dataset_id = setup.paste()
    first = setup.start(dataset_id).json()
    second = setup.start(dataset_id, name="Second look").json()

    listing = setup.client.get(f"{setup.url}/analysis-runs", headers=setup.headers()).json()
    assert [r["id"] for r in listing["items"]] == [second["id"], first["id"]]
    assert listing["total"] == 2
    assert [r["displayNumber"] for r in listing["items"]] == [2, 1]
    assert listing["items"][0]["name"] == "Second look"
    assert "results" not in listing["items"][0]

    renamed = setup.client.patch(
        f"{setup.url}/analysis-runs/{first['id']}", headers=setup.headers(), json={"name": "  Baseline  "}
    )
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Baseline"

    assert setup.client.delete(f"{setup.url}/analysis-runs/{second['id']}", headers=setup.headers()).status_code == 204
    assert setup.get(second["id"]).status_code == 404
    assert [r["id"] for r in setup.client.get(f"{setup.url}/analysis-runs", headers=setup.headers()).json()["items"]] == [
        first["id"]
    ]


def test_extraction_listing_filters_by_feature_and_sentiment(setup, azure):
    setup.add_features()
    run = setup.start(setup.paste()).json()

    delivery = setup.extractions(run["id"], feature="delivery_time").json()
    assert delivery["total"] == 3
    negative_delivery = setup.extractions(run["id"], feature="delivery_time", sentiment="negative").json()
    assert sorted(e["text"] for e in negative_delivery["items"]) == sorted([FEEDBACK[0], FEEDBACK[5]])
    positive = setup.extractions(run["id"], sentiment="positive").json()
    assert [e["text"] for e in positive["items"]] == [FEEDBACK[3]]
    unmapped = setup.extractions(run["id"], feature="none").json()
    assert [e["text"] for e in unmapped["items"]] == [FEEDBACK[4]]
    page = setup.extractions(run["id"], limit=2, offset=2).json()
    assert page["total"] == 6 and len(page["items"]) == 2 and page["limit"] == 2 and page["offset"] == 2
    assert setup.extractions(run["id"], sentiment="angry").status_code == 422


def test_comments_that_are_not_feedback_are_kept_but_left_out_of_the_results(setup, azure):
    from app.features.analysis.tests.fixtures import rule_answer

    noise = ["alice joined the channel", "We've received your ticket and will reply soon.", "+1"]
    azure.classify = lambda comment: {**rule_answer(comment), "is_feedback": comment not in noise}
    setup.add_features()

    run = setup.start(setup.paste([*FEEDBACK, *noise])).json()

    assert run["status"] == "completed"
    assert run["progress"]["itemsClassified"] == 9
    totals = setup.get(run["id"]).json()["results"]["totals"]
    assert totals["items"] == 6 and totals["classified"] == 6 and totals["notFeedback"] == 3
    assert sum(totals[k] for k in ("positive", "negative", "neutral", "mixed", "none")) == 6
    # The question with no opinion is still feedback.
    assert totals["unmapped"] == 1
    extractions = setup.extractions(run["id"], limit=100).json()
    assert extractions["total"] == 9
    flags = {e["text"]: e["isFeedback"] for e in extractions["items"]}
    assert [t for t, is_feedback in flags.items() if not is_feedback] == noise
    assert "joined the channel" not in azure.narrations[0]["system"]
    flagged = setup.extractions(run["id"], isFeedback="false", limit=100).json()
    assert flagged["total"] == 3 and [e["text"] for e in flagged["items"]] == noise
    kept = setup.extractions(run["id"], isFeedback="true", limit=100).json()
    assert kept["total"] == 6 and all(e["isFeedback"] for e in kept["items"])
    # Combines with the other filters.
    assert setup.extractions(run["id"], isFeedback="false", feature="none").json()["total"] == 3


# --- Access -------------------------------------------------------------------------------------


def test_viewers_read_but_cannot_start_or_change_runs(setup, azure, make_user, add_member, add_project_member):
    setup.add_features()
    dataset_id = setup.paste()
    run = setup.start(dataset_id).json()
    viewer = make_user()
    add_member(setup.workspace.id, viewer, "member")
    add_project_member(setup.project.id, viewer, "viewer")

    assert setup.get(run["id"], user=viewer).status_code == 200
    assert setup.client.get(f"{setup.url}/analysis-runs", headers=auth_headers(viewer)).status_code == 200
    assert setup.extractions(run["id"], user=viewer).status_code == 200
    assert setup.start(dataset_id, user=viewer).status_code == 403
    url = f"{setup.url}/analysis-runs/{run['id']}"
    assert setup.client.patch(url, headers=auth_headers(viewer), json={"name": "x"}).status_code == 403
    assert setup.client.delete(url, headers=auth_headers(viewer)).status_code == 403
    assert setup.client.post(f"{url}/retry", headers=auth_headers(viewer)).status_code == 403
    assert setup.client.post(f"{url}/cancel", headers=auth_headers(viewer)).status_code == 403


def test_runs_and_datasets_of_another_project_are_404(setup, azure, make_project):
    setup.add_features()
    run = setup.start(setup.paste()).json()
    other = make_project(setup.workspace.id, setup.owner, name="Other")
    other_url = f"/api/v1/projects/{other.id}/analysis-runs"

    assert setup.client.get(f"{other_url}/{run['id']}", headers=setup.headers()).status_code == 404
    assert setup.client.get(f"{other_url}/{run['id']}/extractions", headers=setup.headers()).status_code == 404
    assert setup.client.post(f"{other_url}/{run['id']}/cancel", headers=setup.headers()).status_code == 404
    assert setup.client.delete(f"{other_url}/{run['id']}", headers=setup.headers()).status_code == 404
    resp = setup.client.post(other_url, headers=setup.headers(), json={"datasetId": run["datasetId"]})
    assert resp.status_code == 404


def test_outsiders_get_403(setup, azure, make_user):
    setup.add_features()
    run = setup.start(setup.paste()).json()
    stranger = make_user()
    assert setup.get(run["id"], user=stranger).status_code == 403


# --- What other slices read ---------------------------------------------------------------------


def test_public_readers_for_other_slices(setup, azure, db, make_project):
    import uuid

    from app.core.errors import NotFound
    from app.features.analysis import get_run, iter_extractions, list_finished_runs

    setup.add_features()
    run = setup.start(setup.paste()).json()
    run_id, project_id = uuid.UUID(run["id"]), setup.project.id

    info = get_run(db, run_id, project_id=project_id)
    assert info.status == "completed" and info.items_classified == 6
    assert info.results["totals"]["classified"] == 6
    assert [r.id for r in list_finished_runs(db, project_id)] == [run_id]
    other = make_project(setup.workspace.id, setup.owner, name="Other")
    assert list_finished_runs(db, other.id) == []
    with pytest.raises(NotFound):
        get_run(db, run_id, project_id=other.id)

    extractions = list(iter_extractions(db, run_id, batch_size=4))
    assert sorted(e.text for e in extractions) == sorted(FEEDBACK)
    late = next(e for e in extractions if e.text == FEEDBACK[0])
    assert [(f.key, f.sentiment, f.confidence) for f in late.features] == [("delivery_time", "negative", "high")]

