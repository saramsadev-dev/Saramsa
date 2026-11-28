"""Recovering analysis runs: cancel, retry and crashes leave a state the user can continue from,
and a continued run classifies only the comments that have no result yet (the
``comment_extractions`` checkpoint), charging the analysis once.

Jobs run through ``deferred_jobs`` (so a test can crash the "worker" between batches) or inline;
Azure OpenAI is the scripted ``azure`` fake.
"""

from __future__ import annotations

from collections import Counter

import pytest
from sqlalchemy import text

from app.features.analysis.tests.fixtures import FEEDBACK
from app.features.workspaces.tests.fixtures import workspace_headers


class WorkerDied(BaseException):
    """Stands in for the worker process dying (not an Exception: nothing may catch it)."""


def _post(setup, run_id: str, action: str):
    return setup.client.post(f"{setup.url}/analysis-runs/{run_id}/{action}", headers=setup.headers())


def _analyses_charged(setup) -> int:
    usage = setup.client.get("/api/v1/billing/usage", headers=workspace_headers(setup.owner, setup.workspace.id))
    return usage.json()["analysis"]["used"]


def _extraction_rows(db, run_id: str) -> Counter:
    rows = db.execute(text("select feedback_item_id from comment_extractions where run_id = :r"), {"r": run_id})
    return Counter(r[0] for r in rows)


def test_a_cancelled_run_can_be_retried_and_classifies_only_what_is_left(setup, azure, settings, deferred_jobs, db):
    settings(analysis_batch_size=1, analysis_concurrency=1)
    setup.add_features()
    run = setup.start(setup.paste()).json()

    def cancel_after_two(comment):
        if len(azure.classified) == 1:
            assert _post(setup, run["id"], "cancel").status_code == 200

    azure.on_classify = cancel_after_two
    deferred_jobs.run_next()
    assert setup.get(run["id"]).json()["status"] == "cancelled"
    first_pass = list(azure.classified)
    assert len(first_pass) == 2

    azure.on_classify = None
    azure.classified.clear()
    retry = _post(setup, run["id"], "retry")
    assert retry.status_code == 202, retry.text
    assert retry.json()["status"] == "queued"
    deferred_jobs.run_next()

    finished = setup.get(run["id"]).json()
    assert finished["status"] == "completed"
    assert sorted(azure.classified) == sorted(set(FEEDBACK) - set(first_pass))
    assert finished["results"]["totals"]["classified"] == 6
    assert set(_extraction_rows(db, run["id"]).values()) == {1}  # one result per comment, no duplicates
    assert _analyses_charged(setup) == 1


def test_a_failed_run_retries_only_the_comments_that_failed(setup, azure, db):
    setup.add_features()
    azure.fail_when = lambda comment: "great" not in comment
    run = setup.start(setup.paste()).json()
    assert run["status"] == "failed"
    [kept] = [c for c in FEEDBACK if "great" in c]

    azure.fail_when = lambda comment: False
    azure.classified.clear()
    retried = _post(setup, run["id"], "retry")  # inline runner: the job runs in the request

    assert retried.status_code == 202, retried.text
    assert retried.json()["status"] == "completed"
    assert kept not in azure.classified and sorted(azure.classified) == sorted(set(FEEDBACK) - {kept})
    assert set(_extraction_rows(db, run["id"]).values()) == {1}
    assert _analyses_charged(setup) == 1


def test_a_crash_mid_batch_keeps_finished_batches_and_the_rerun_redoes_only_the_lost_batch(
    setup, azure, settings, deferred_jobs, db
):
    settings(analysis_batch_size=3, analysis_concurrency=1)
    setup.add_features()
    run = setup.start(setup.paste()).json()

    def die_inside_second_batch(comment):
        if len(azure.classified) == 4:  # batch 1 (3 comments) committed, batch 2 one comment in
            raise WorkerDied()

    azure.on_classify = die_inside_second_batch
    with pytest.raises(WorkerDied):
        deferred_jobs.run_next()

    crashed = setup.get(run["id"]).json()
    assert crashed["status"] == "running"  # nothing marked it finished: the engine's retry continues it
    assert setup.extractions(run["id"]).json()["total"] == 3
    done_before = set(azure.classified[:3])

    azure.on_classify = None
    azure.classified.clear()
    deferred_jobs.queued.append(("analysis.run", {"analysis_run_id": run["id"]}))  # Hatchet's retry
    deferred_jobs.run_next()

    finished = setup.get(run["id"]).json()
    assert finished["status"] == "completed"
    assert sorted(azure.classified) == sorted(set(FEEDBACK) - done_before)
    assert set(_extraction_rows(db, run["id"]).values()) == {1}
    assert _analyses_charged(setup) == 1


def test_a_run_left_running_by_a_dead_worker_can_be_cancelled_and_retried(setup, azure, settings, deferred_jobs):
    """When the engine's retries are spent too, the run stays 'running'; the user can still recover it."""
    settings(analysis_batch_size=2, analysis_concurrency=1)
    setup.add_features()
    run = setup.start(setup.paste()).json()

    def die_on_third(comment):
        if len(azure.classified) == 2:
            raise WorkerDied()

    azure.on_classify = die_on_third
    with pytest.raises(WorkerDied):
        deferred_jobs.run_next()
    assert _post(setup, run["id"], "retry").status_code == 409  # still "running": not retryable yet

    assert _post(setup, run["id"], "cancel").json()["status"] == "cancelled"
    azure.on_classify = None
    azure.classified.clear()
    assert _post(setup, run["id"], "retry").status_code == 202
    deferred_jobs.run_next()

    finished = setup.get(run["id"]).json()
    assert finished["status"] == "completed"
    assert len(azure.classified) == 4
    assert finished["results"]["totals"]["classified"] == 6


def test_a_stale_job_for_a_cancelled_run_does_nothing(setup, azure, settings, deferred_jobs):
    """A retry the engine had already queued must not resurrect a run the user cancelled."""
    settings(analysis_batch_size=1, analysis_concurrency=1)
    setup.add_features()
    run = setup.start(setup.paste()).json()
    deferred_jobs.queued.append(("analysis.run", {"analysis_run_id": run["id"]}))  # a duplicate delivery
    assert _post(setup, run["id"], "cancel").status_code == 200

    deferred_jobs.run_next()
    deferred_jobs.run_next()

    assert azure.classified == []
    assert setup.get(run["id"]).json()["status"] == "cancelled"
