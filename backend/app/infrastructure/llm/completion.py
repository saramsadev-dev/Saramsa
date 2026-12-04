"""Chat completions against the configured Azure OpenAI deployment."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any

from app.core.config import get_settings
from app.infrastructure.llm import fake
from app.infrastructure.llm.client import get_client
from app.infrastructure.llm.errors import CircuitOpenError, LlmEmptyResponse, LlmError, error_type
from app.infrastructure.llm.guard import call_azure
from app.infrastructure.llm.usage import LlmCallRecord, UsageContext, build_record, emit

logger = logging.getLogger(__name__)

Messages = list[dict[str, Any]]


@dataclass(frozen=True)
class CompletionResult:
    text: str
    usage: LlmCallRecord
    finish_reason: str | None


def _as_messages(prompt: str | Messages) -> Messages:
    messages = [{"role": "system", "content": prompt}] if isinstance(prompt, str) else list(prompt)
    if not any(str(m.get("content") or "").strip() for m in messages):
        raise ValueError("Prompt cannot be empty")
    return messages


def _int(value: Any) -> int:
    return int(value or 0)


def complete(
    prompt: str | Messages,
    *,
    context: UsageContext,
    json_mode: bool = False,
    reasoning_effort: str | None = None,
    timeout: float | None = None,
    max_output_tokens: int | None = None,
) -> CompletionResult:
    """Run one chat completion and report its usage.

    ``prompt`` is either a string (sent as the system message) or a full
    ``messages`` list. ``json_mode`` asks for a JSON object response. An
    unsupported ``reasoning_effort`` is dropped and the call retried once.

    Raises ``CircuitOpenError`` while Azure is known to be down, ``LlmError``
    when the call fails and ``LlmEmptyResponse`` when the model returns no text
    (its tokens are still reported).
    """
    settings = get_settings()
    if settings.llm_provider == "fake":
        return _fake_complete(_as_messages(prompt), context)
    deployment = settings.azure_openai_deployment
    kwargs: dict[str, Any] = {
        "model": deployment,
        "messages": _as_messages(prompt),
    }
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    if reasoning_effort:
        kwargs["reasoning_effort"] = reasoning_effort
    if max_output_tokens:
        # Output and reasoning tokens together; a reply cut off at the ceiling is not valid JSON,
        # which callers treat as a failed call.
        kwargs["max_completion_tokens"] = max_output_tokens

    client = get_client().with_options(timeout=timeout or settings.llm_request_timeout_seconds)
    started = time.perf_counter()
    try:
        try:
            response = call_azure(lambda: client.chat.completions.create(**kwargs))
        except LlmError as exc:
            if not (reasoning_effort and exc.upstream_status == 400 and "reasoning_effort" in str(exc)):
                raise
            kwargs.pop("reasoning_effort")
            response = call_azure(lambda: client.chat.completions.create(**kwargs))
    except LlmError as exc:
        if not isinstance(exc, CircuitOpenError):  # an open breaker made no request
            emit(build_record(
                context=context, model=deployment, operation="chat",
                latency_ms=(time.perf_counter() - started) * 1000, error=str(exc)[:2000], error_type=error_type(exc),
            ))
        raise

    usage = response.usage
    record = build_record(
        context=context,
        model=response.model or deployment,
        operation="chat",
        latency_ms=(time.perf_counter() - started) * 1000,
        input_tokens=_int(getattr(usage, "prompt_tokens", 0)),
        output_tokens=_int(getattr(usage, "completion_tokens", 0)),
        reasoning_tokens=_int(getattr(getattr(usage, "completion_tokens_details", None), "reasoning_tokens", 0)),
        cached_input_tokens=_int(getattr(getattr(usage, "prompt_tokens_details", None), "cached_tokens", 0)),
        total_tokens=getattr(usage, "total_tokens", None),
    )
    emit(record)

    choice = response.choices[0]
    text = choice.message.content or ""
    if not text.strip():
        logger.error(
            "Azure OpenAI returned empty content",
            extra={"finish_reason": choice.finish_reason},
        )
        raise LlmEmptyResponse(
            "The language model returned no text"
        )
    return CompletionResult(text=text, usage=record, finish_reason=choice.finish_reason)


def _fake_complete(messages: Messages, context: UsageContext) -> CompletionResult:
    """``LLM_PROVIDER=fake``: a deterministic answer, reported like a real call."""
    started = time.perf_counter()
    text = fake.answer(messages, context.task_type)
    prompt_text = "\n".join(str(m.get("content") or "") for m in messages)
    record = build_record(
        context=context, model=fake.FAKE_MODEL, operation="chat", provider=fake.FAKE_PROVIDER,
        latency_ms=(time.perf_counter() - started) * 1000,
        input_tokens=fake.estimate_tokens(prompt_text), output_tokens=fake.estimate_tokens(text),
    )
    emit(record)
    return CompletionResult(text=text, usage=record, finish_reason="stop")


async def acomplete(
    prompt: str | Messages,
    *,
    context: UsageContext,
    json_mode: bool = False,
    reasoning_effort: str | None = None,
    timeout: float | None = None,
    max_output_tokens: int | None = None,
) -> CompletionResult:
    """``complete`` for async code. Runs the sync client in a worker thread, so the
    call never depends on the caller's event loop lifecycle."""
    return await asyncio.to_thread(
        complete,
        prompt,
        context=context,
        json_mode=json_mode,
        reasoning_effort=reasoning_effort,
        timeout=timeout,
        max_output_tokens=max_output_tokens,
    )
