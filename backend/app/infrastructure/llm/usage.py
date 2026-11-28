"""Usage reporting for LLM calls, without depending on any feature.

Every completion and embedding call builds one ``LlmCallRecord`` and hands it
to each listener registered with ``register_usage_listener``. Features that
care (billing writes ``llm_usage``; observability emits GenAI metrics) register
a listener at import time. Listeners run synchronously in the calling thread;
an exception in one is logged and never fails the LLM call.

Callers attribute a call by passing a ``UsageContext`` explicitly.
"""

from __future__ import annotations

import logging
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

from app.infrastructure.llm.pricing import compute_cost

logger = logging.getLogger(__name__)

PROVIDER_AZURE_OPENAI = "azure_openai"


@dataclass(frozen=True)
class UsageContext:
    """Who a call is billed to and what it was for (e.g. ``"analysis"``, ``"narration"``)."""

    task_type: str
    workspace_id: uuid.UUID | str | None = None
    project_id: uuid.UUID | str | None = None
    user_id: uuid.UUID | str | None = None


@dataclass(frozen=True)
class LlmCallRecord:
    context: UsageContext
    provider: str
    model: str
    operation: str  # "chat" | "embedding"
    input_tokens: int
    output_tokens: int
    reasoning_tokens: int
    cached_input_tokens: int
    total_tokens: int
    input_cost: Decimal
    output_cost: Decimal
    total_cost: Decimal
    currency: str
    priced: bool
    pricing_version: str
    latency_ms: float
    success: bool = True
    error: str | None = None
    #: Fixed category of a failure (``rate_limited``, ``timeout_or_network``...); see ``error_type``.
    error_type: str | None = None

    @property
    def task_type(self) -> str:
        return self.context.task_type


UsageListener = Callable[[LlmCallRecord], None]

_listeners: list[UsageListener] = []
_listeners_lock = threading.Lock()


def register_usage_listener(listener: UsageListener) -> UsageListener:
    """Call ``listener(record)`` after every LLM call. Returns it, so it works as a decorator."""
    with _listeners_lock:
        if listener not in _listeners:
            _listeners.append(listener)
    return listener


def unregister_usage_listener(listener: UsageListener) -> None:
    with _listeners_lock:
        if listener in _listeners:
            _listeners.remove(listener)


def build_record(
    *,
    context: UsageContext,
    model: str,
    operation: str,
    latency_ms: float,
    input_tokens: int = 0,
    output_tokens: int = 0,
    reasoning_tokens: int = 0,
    cached_input_tokens: int = 0,
    total_tokens: int | None = None,
    error: str | None = None,
    provider: str = PROVIDER_AZURE_OPENAI,
    error_type: str | None = None,
) -> LlmCallRecord:
    cost = compute_cost(
        model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cached_input_tokens=cached_input_tokens,
        reasoning_tokens=reasoning_tokens,
    )
    return LlmCallRecord(
        context=context,
        provider=provider,
        model=model,
        operation=operation,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        reasoning_tokens=reasoning_tokens,
        cached_input_tokens=cached_input_tokens,
        total_tokens=input_tokens + output_tokens if total_tokens is None else total_tokens,
        input_cost=cost.input_cost,
        output_cost=cost.output_cost,
        total_cost=cost.total_cost,
        currency=cost.currency,
        priced=cost.priced,
        pricing_version=cost.pricing_version,
        latency_ms=latency_ms,
        success=error is None,
        error=error,
        error_type=error_type,
    )


def emit(record: LlmCallRecord) -> None:
    with _listeners_lock:
        listeners = list(_listeners)
    for listener in listeners:
        try:
            listener(record)
        except Exception:
            logger.exception("LLM usage listener failed", extra={"listener": getattr(listener, "__qualname__", listener)})
