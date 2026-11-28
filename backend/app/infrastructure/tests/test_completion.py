"""Completions and embeddings through a scripted Azure OpenAI HTTP exchange."""

from __future__ import annotations

import asyncio
import uuid
from decimal import Decimal

import pytest

from app.core.config import get_settings
from app.infrastructure.llm import (
    LlmEmptyResponse,
    LlmError,
    UsageContext,
    acomplete,
    complete,
    embed,
    register_usage_listener,
    unregister_usage_listener,
)

from .conftest import chat_body, embedding_body


def _ctx(task_type: str = "analysis") -> UsageContext:
    return UsageContext(
        workspace_id=uuid.uuid4(), project_id=uuid.uuid4(), user_id=uuid.uuid4(), task_type=task_type
    )


def test_completion_returns_text_and_reports_one_priced_usage_record(fake_azure, usage_records):
    fake_azure.reply(
        200,
        chat_body("the answer", prompt_tokens=1000, completion_tokens=500, reasoning_tokens=300, cached_tokens=200),
    )
    ctx = _ctx()

    result = complete("Summarise this", context=ctx)

    assert result.text == "the answer"
    assert len(usage_records) == 1
    record = usage_records[0]
    assert record is result.usage
    assert record.context == ctx
    assert record.task_type == "analysis"
    assert record.provider == "azure_openai"
    assert record.model == "gpt-5-mini"
    assert record.success is True
    assert (record.input_tokens, record.output_tokens, record.total_tokens) == (1000, 500, 1500)
    assert (record.reasoning_tokens, record.cached_input_tokens) == (300, 200)
    # gpt-5-mini: 800 uncached * 0.00025/1k + 200 cached * 0.000025/1k; 500 out * 0.002/1k
    assert record.input_cost == Decimal("0.00020500")
    assert record.output_cost == Decimal("0.00100000")
    assert record.total_cost == Decimal("0.00120500")
    assert record.currency == "USD"


def test_completion_sends_the_prompt_to_the_configured_deployment(fake_azure):
    fake_azure.reply(200, chat_body("{}"))

    complete(
        [{"role": "system", "content": "be terse"}, {"role": "user", "content": "hi"}],
        context=_ctx(),
        json_mode=True,
    )

    request = fake_azure.requests[0]
    assert f"/openai/deployments/{get_settings().azure_openai_deployment}/chat/completions" in str(request.url)
    body = fake_azure.request_json()
    assert body["messages"][1] == {"role": "user", "content": "hi"}
    assert "max_completion_tokens" not in body  # no output cap: the request timeout bounds a call
    assert body["response_format"] == {"type": "json_object"}


def test_a_string_prompt_is_sent_as_the_system_message(fake_azure):
    fake_azure.reply(200, chat_body())
    complete("instructions", context=_ctx())
    assert fake_azure.request_json()["messages"] == [{"role": "system", "content": "instructions"}]


def test_unsupported_reasoning_effort_is_dropped_and_retried(fake_azure):
    fake_azure.reply(400, {"error": {"code": "unsupported_parameter", "message": "Unsupported parameter: 'reasoning_effort'"}})
    fake_azure.reply(200, chat_body("ok"))

    assert complete("hi", context=_ctx(), reasoning_effort="low").text == "ok"
    assert fake_azure.request_json(0)["reasoning_effort"] == "low"
    assert "reasoning_effort" not in fake_azure.request_json(1)


def test_async_completion_returns_the_same_result(fake_azure, usage_records):
    fake_azure.reply(200, chat_body("async answer"))

    result = asyncio.run(acomplete("hi", context=_ctx("narration")))

    assert result.text == "async answer"
    assert [r.task_type for r in usage_records] == ["narration"]


def test_empty_content_raises_but_still_reports_the_spent_tokens(fake_azure, usage_records):
    fake_azure.reply(200, chat_body("", prompt_tokens=50, completion_tokens=4000))

    with pytest.raises(LlmEmptyResponse):
        complete("hi", context=_ctx())

    assert len(usage_records) == 1
    assert usage_records[0].output_tokens == 4000


def test_failed_call_reports_an_unsuccessful_zero_token_record(fake_azure, usage_records):
    fake_azure.reply(401, {"error": {"code": "401", "message": "Access denied due to invalid subscription key"}})

    with pytest.raises(LlmError) as exc_info:
        complete("hi", context=_ctx())

    assert exc_info.value.upstream_status == 401
    assert len(usage_records) == 1
    record = usage_records[0]
    assert record.success is False
    assert record.total_tokens == 0
    assert record.total_cost == Decimal("0")
    assert "invalid subscription key" in record.error


def test_a_failing_listener_does_not_break_the_call(fake_azure, usage_records):
    def broken(_record):
        raise RuntimeError("listener bug")

    register_usage_listener(broken)
    try:
        fake_azure.reply(200, chat_body("still fine"))
        assert complete("hi", context=_ctx()).text == "still fine"
    finally:
        unregister_usage_listener(broken)
    assert len(usage_records) == 1


def test_embed_returns_vectors_in_input_order_and_reports_usage(fake_azure, usage_records):
    fake_azure.reply(200, embedding_body([[0.1, 0.2], [0.3, 0.4], [0.5, 0.6]], prompt_tokens=3000))

    vectors = embed(["a", "", "c"], context=_ctx("taxonomy_discovery"))

    assert vectors == [[0.1, 0.2], [0.3, 0.4], [0.5, 0.6]]
    assert fake_azure.request_json()["input"] == ["a", " ", "c"]
    record = usage_records[0]
    assert record.model == "text-embedding-3-small"
    assert record.input_tokens == 3000 and record.output_tokens == 0
    # text-embedding-3-small: 0.00002 per 1k input tokens
    assert record.total_cost == Decimal("0.00006000")


def test_embed_splits_requests_by_count_and_by_size(fake_azure, monkeypatch):
    monkeypatch.setattr(get_settings(), "embedding_batch_size", 3)
    long_text = "x" * 600_000  # ~150k tokens: two of these exceed one request's token budget
    texts = ["a", "b", "c", "d", long_text, long_text]
    for size in (3, 2, 1):
        fake_azure.reply(200, embedding_body([[float(i)] for i in range(size)]))

    vectors = embed(texts, context=_ctx())

    assert len(vectors) == 6
    assert [len(fake_azure.request_json(i)["input"]) for i in range(3)] == [3, 2, 1]


def test_embed_of_nothing_makes_no_call(fake_azure, usage_records):
    assert embed([], context=_ctx()) == []
    assert fake_azure.requests == [] and usage_records == []
