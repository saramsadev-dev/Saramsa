"""AI telemetry: every LLM call of an analysis run lands in llm_usage with what we need to watch
quality and cost in production, and eval/usage_report.py reads it back (read-only)."""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError

from app.core.db import engine, session_scope
from app.features.analysis.tests.fixtures import (  # noqa: F401
    FEEDBACK,
    _fast_retries,
    azure,
    rule_answer,
    settings,
    setup,
)
from app.features.billing.models import LlmUsage
from app.tests.eval_modules import load

usage_report = load("usage_report")


def _rows() -> list[LlmUsage]:
    with session_scope() as s:
        return list(s.scalars(select(LlmUsage)))


def test_each_call_of_a_run_is_recorded_with_model_tokens_cost_latency_and_outcome(setup, azure):
    setup.add_features()
    azure.fail_when = lambda comment: "refund" in comment  # one comment's request fails (HTTP 400)

    run = setup.start(setup.paste()).json()
    assert run["status"] == "partial"

    rows = _rows()
    by_task: dict[str, list[LlmUsage]] = {}
    for r in rows:
        by_task.setdefault(r.task_type, []).append(r)
    classify = by_task["analysis_classification"]
    assert len(classify) == len(FEEDBACK)  # one row per request, failures included
    assert "analysis_narration" in by_task
    for r in rows:
        assert r.model and r.provider == "azure_openai" and r.operation == "chat"
        assert r.project_id == setup.project.id and r.workspace_id == setup.workspace.id
        assert r.latency_ms is not None and r.latency_ms >= 0
    ok = [r for r in classify if r.success]
    failed = [r for r in classify if not r.success]
    assert len(failed) == 1 and failed[0].error and "content filtered" in failed[0].error
    assert all(r.input_tokens == 300 and r.output_tokens == 40 and r.total_cost > 0 and r.priced for r in ok)


def test_the_report_summarises_tasks_and_runs(setup, azure):
    setup.add_features()
    azure.fail_when = lambda comment: "refund" in comment
    noise = "priya joined the channel"
    azure.classify = lambda comment: (
        {"matched": [], "overall_sentiment": "none", "is_feedback": False} if comment == noise
        else rule_answer(comment)
    )
    run = setup.start(setup.paste(FEEDBACK + [noise])).json()

    with engine.connect() as conn:
        data = usage_report.report(conn, project=str(setup.project.id))

    tasks = {t["task_type"]: t for t in data["tasks"]}
    c = tasks["analysis_classification"]
    assert c["calls"] == len(FEEDBACK) + 1 and c["failed"] == 1
    assert c["failure_rate"] == round(1 / (len(FEEDBACK) + 1), 4)
    assert c["input_tokens"] == 300 * len(FEEDBACK) and c["cost"] > 0
    assert c["models"] == "gpt-5-mini" and c["latency_p95_ms"] is not None
    [r] = data["runs"]
    assert r["run_id"] == run["id"] and r["status"] == "partial" and r["items_failed"] == 1
    # 6 extractions (one comment failed): 1 not feedback; of the 5 feedback rows, the
    # "schedule orders" request matches no feature.
    assert r["extractions"] == len(FEEDBACK)
    assert r["not_feedback_share"] == round(1 / len(FEEDBACK), 4)
    assert r["unmapped_share"] == round(1 / (len(FEEDBACK) - 1), 4)
    text = usage_report.render(data)
    assert "analysis_classification" in text and "not_feedback_share" in text


def test_the_report_filters_by_date_and_project(setup, azure):
    setup.add_features()
    setup.start(setup.paste())

    with engine.connect() as conn:
        assert usage_report.report(conn, since="2999-01-01T00:00:00+00:00") == {"tasks": [], "runs": []}
    with engine.connect() as conn:
        other = usage_report.report(conn, project="00000000-0000-0000-0000-000000000000")
    assert other == {"tasks": [], "runs": []}


def test_the_report_runs_in_a_read_only_transaction():
    from sqlalchemy import text

    with engine.connect() as conn:
        with conn.begin():
            conn.execute(text("SET TRANSACTION READ ONLY"))
            with pytest.raises(DBAPIError, match="read-only"):
                conn.execute(text("DELETE FROM llm_usage"))
    with engine.connect() as conn:  # and report() itself sets it
        assert usage_report.report(conn) == {"tasks": [], "runs": []}
