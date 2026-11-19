"""One guarded Azure OpenAI request: circuit breaker + 429 gate + error mapping."""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

from openai import APIError, APIStatusError

from app.infrastructure.llm.circuit_breaker import get_azure_openai_breaker
from app.infrastructure.llm.errors import CircuitOpenError, LlmError
from app.infrastructure.llm.rate_limit import call_with_rate_limit_retry

T = TypeVar("T")


def _service_answered(status: int) -> bool:
    """A 4xx other than timeout / rate limit is our request's fault, not an outage."""
    return 400 <= status < 500 and status not in (408, 429)


def call_azure(fn: Callable[[], T]) -> T:
    """Run one SDK call. Raises ``CircuitOpenError`` without calling Azure while the
    breaker is open, and ``LlmError`` (with ``upstream_status``) when the call fails."""
    breaker = get_azure_openai_breaker()
    if not breaker.allow():
        raise CircuitOpenError()
    try:
        result = call_with_rate_limit_retry(fn)
    except APIStatusError as exc:
        if _service_answered(exc.status_code):
            breaker.record_success()
        else:
            breaker.record_failure()
        raise LlmError(f"Azure OpenAI request failed: {exc}", upstream_status=exc.status_code) from exc
    except APIError as exc:
        breaker.record_failure()
        raise LlmError(f"Azure OpenAI request failed: {exc}") from exc
    except Exception:
        breaker.record_failure()
        raise
    breaker.record_success()
    return result
