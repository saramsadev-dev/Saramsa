"""LLM calls are written to llm_usage and their tokens charged to the paying workspace."""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.db import session_scope
from app.features.billing import current_period
from app.features.billing.models import LlmUsage, MonthlyUsage
from app.features.billing.listeners import record_llm_call
from app.infrastructure.llm import LlmError, UsageContext, complete
from app.infrastructure.llm.usage import build_record
from app.infrastructure.tests.conftest import chat_body


def _rows() -> list[LlmUsage]:
    with session_scope() as s:
        return list(s.scalars(select(LlmUsage).order_by(LlmUsage.created_at)))


def _tokens_used(workspace_id) -> int | None:
    with session_scope() as s:
        return s.scalar(
            select(MonthlyUsage.llm_tokens_used).where(
                MonthlyUsage.workspace_id == workspace_id, MonthlyUsage.period == current_period()
            )
        )


def test_a_completion_is_recorded_with_its_cost_and_charged_to_the_workspace(
    fake_azure, make_user, make_workspace, make_project
):
    user = make_user()
    ws = make_workspace(user)
    project = make_project(ws.id, user)
    fake_azure.reply(
        200,
        chat_body("ok", prompt_tokens=1000, completion_tokens=500, reasoning_tokens=300, cached_tokens=200),
    )

    complete(
        "Summarise", context=UsageContext(task_type="narration", workspace_id=ws.id, project_id=project.id, user_id=user.id)
    )

    [row] = _rows()
    assert (row.workspace_id, row.project_id, row.user_id) == (ws.id, project.id, user.id)
    assert (row.task_type, row.operation, row.model, row.provider) == ("narration", "chat", "gpt-5-mini", "azure_openai")
    assert (row.input_tokens, row.output_tokens, row.total_tokens) == (1000, 500, 1500)
    assert (row.reasoning_tokens, row.cached_input_tokens) == (300, 200)
    assert row.priced is True
    assert row.input_cost == Decimal("0.000205")
    assert row.output_cost == Decimal("0.001")
    assert row.total_cost == Decimal("0.001205")
    assert row.currency == "USD" and row.pricing_version
    assert row.success is True and row.error is None
    assert _tokens_used(ws.id) == 1500


def test_tokens_accumulate_on_the_workspace_month(fake_azure, make_user, make_workspace):
    ws = make_workspace(make_user())
    for _ in range(2):
        fake_azure.reply(200, chat_body("ok", prompt_tokens=100, completion_tokens=20))
        complete("x", context=UsageContext(task_type="analysis", workspace_id=ws.id))

    assert len(_rows()) == 2
    assert _tokens_used(ws.id) == 240


def test_a_call_naming_only_a_project_is_charged_to_the_projects_workspace(
    make_user, make_workspace, make_project
):
    user = make_user()
    project_ws = make_workspace(user, "Project's")
    make_workspace(user, "Users default")  # the user's default is now this one: it must not pay
    project = make_project(project_ws.id, user)

    record_llm_call(
        build_record(
            context=UsageContext(task_type="analysis", project_id=project.id, user_id=user.id),
            model="gpt-5-mini", operation="chat", latency_ms=5, input_tokens=10, output_tokens=5,
        )
    )

    [row] = _rows()
    assert row.workspace_id == project_ws.id
    assert _tokens_used(project_ws.id) == 15


def test_an_unknown_model_is_stored_unpriced_with_zero_cost(make_user, make_workspace):
    ws = make_workspace(make_user())

    record_llm_call(
        build_record(
            context=UsageContext(task_type="analysis", workspace_id=ws.id),
            model="mystery-model-9", operation="chat", latency_ms=5, input_tokens=10, output_tokens=5,
        )
    )

    [row] = _rows()
    assert row.priced is False
    assert (row.input_cost, row.output_cost, row.total_cost) == (Decimal(0), Decimal(0), Decimal(0))
    assert row.total_tokens == 15
    assert _tokens_used(ws.id) == 15


def test_a_call_without_a_workspace_is_stored_but_charged_to_nobody():
    record_llm_call(
        build_record(
            context=UsageContext(task_type="admin"), model="gpt-5-mini", operation="chat",
            latency_ms=5, input_tokens=10, output_tokens=5,
        )
    )

    [row] = _rows()
    assert row.workspace_id is None and row.project_id is None
    with session_scope() as s:
        assert s.scalars(select(MonthlyUsage)).all() == []


def test_an_unknown_workspace_id_still_stores_the_call():
    ghost = uuid.uuid4()

    record_llm_call(
        build_record(
            context=UsageContext(task_type="analysis", workspace_id=ghost), model="gpt-5-mini",
            operation="chat", latency_ms=5, input_tokens=10, output_tokens=5,
        )
    )

    [row] = _rows()
    assert row.workspace_id == ghost
    assert _tokens_used(ghost) is None


def test_a_failed_call_is_recorded_with_its_error(fake_azure, make_user, make_workspace):
    ws = make_workspace(make_user())
    fake_azure.reply(400, {"error": {"message": "bad request", "code": "invalid"}})

    with pytest.raises(LlmError):
        complete("x", context=UsageContext(task_type="analysis", workspace_id=ws.id))

    [row] = _rows()
    assert row.success is False
    assert row.error
    assert row.total_tokens == 0


def test_a_successful_call_with_no_tokens_is_not_stored(make_user, make_workspace):
    ws = make_workspace(make_user())

    record_llm_call(
        build_record(
            context=UsageContext(task_type="analysis", workspace_id=ws.id), model="gpt-5-mini",
            operation="chat", latency_ms=1,
        )
    )

    assert _rows() == []


def test_calls_inside_a_run_are_attributed_to_it_and_summed(fake_azure, make_user, make_workspace):
    from app.core import log_context
    from app.features.billing.service import run_usage

    ws = make_workspace(make_user())
    fake_azure.reply(200, chat_body("ok", prompt_tokens=1000, completion_tokens=100))
    fake_azure.reply(401, {"error": {"code": "401", "message": "Access denied"}})
    with log_context.scope(request_id="req-1", job="analysis.run", run_id="run-42"):
        complete("a", context=UsageContext(task_type="analysis", workspace_id=ws.id))
        with pytest.raises(LlmError):
            complete("b", context=UsageContext(task_type="analysis", workspace_id=ws.id))

    ok, failed = _rows()
    assert (ok.run_id, ok.request_id, ok.error_type) == ("run-42", "req-1", None)
    assert (failed.run_id, failed.success, failed.error_type) == ("run-42", False, "auth")
    with session_scope() as s:
        usage = run_usage(s, "run-42")
    assert (usage["calls"], usage["failed"], usage["input_tokens"], usage["output_tokens"]) == (2, 1, 1000, 100)
    assert usage["cost_usd"] == float(ok.total_cost)
    assert set(usage["by_task"]) == {"analysis"}
