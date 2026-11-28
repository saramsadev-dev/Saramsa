"""GenAI telemetry: a span and metrics per LLM call, fed by the LLM usage listener.

Span attributes follow the OpenTelemetry GenAI semantic conventions (still "Development"
status; names as of the semantic-conventions-genai repo, 2026-11), plus ``saramsa.*`` attributes
for cost, task and tenant. Metric dimensions stay low-cardinality: no user ids.
"""

from __future__ import annotations

from typing import Any

from opentelemetry import metrics, trace

from app.infrastructure.llm import LlmCallRecord, register_usage_listener

_instruments: dict[str, Any] = {}


def enable(*, with_metrics: bool) -> None:
    if with_metrics and not _instruments:
        meter = metrics.get_meter("saramsa.genai", "1.0.0")
        _instruments.update(
            tokens=meter.create_counter("genai.token.usage", unit="token", description="Tokens used by LLM calls"),
            calls=meter.create_counter("genai.calls", unit="call", description="LLM calls"),
            cost=meter.create_counter("genai.cost", unit="USD", description="Estimated LLM cost"),
            latency=meter.create_histogram("genai.latency", unit="ms", description="LLM call duration"),
        )
    register_usage_listener(record_call)


def _dimensions(record: LlmCallRecord) -> dict[str, str]:
    dims = {"model": record.model, "provider": record.provider, "task_type": record.task_type,
            "operation": record.operation, "success": str(record.success).lower()}
    ctx = record.context
    if ctx.workspace_id is not None:
        dims["workspace_id"] = str(ctx.workspace_id)
    if record.error_type:
        dims["error_type"] = record.error_type
    return dims


_OPERATIONS = {"chat": "chat", "embedding": "embeddings"}


def record_call(record: LlmCallRecord) -> None:
    dims = _dimensions(record)
    tracer = trace.get_tracer("saramsa.genai", "1.0.0")
    operation = _OPERATIONS.get(record.operation, record.operation)
    ctx = record.context
    with tracer.start_as_current_span(f"{operation} {record.model}") as span:
        attributes = {
            "gen_ai.operation.name": operation,
            "gen_ai.provider.name": "azure.ai.openai",
            "gen_ai.request.model": record.model,
            "gen_ai.usage.input_tokens": record.input_tokens,
            "gen_ai.usage.output_tokens": record.output_tokens,
            "gen_ai.usage.reasoning.output_tokens": record.reasoning_tokens,
            "gen_ai.usage.cache_read.input_tokens": record.cached_input_tokens,
            "saramsa.cost_usd": float(record.total_cost),
            "saramsa.latency_ms": record.latency_ms,
            "saramsa.task_type": record.task_type,
        }
        for key, value in (("workspace_id", ctx.workspace_id), ("project_id", ctx.project_id), ("user_id", ctx.user_id)):
            if value is not None:
                attributes[f"saramsa.{key}"] = str(value)
        if record.error_type:
            attributes["error.type"] = record.error_type
            span.set_status(trace.StatusCode.ERROR)
        span.set_attributes(attributes)
    if not _instruments:
        return
    if record.input_tokens:
        _instruments["tokens"].add(record.input_tokens, {**dims, "token_type": "input"})
    if record.output_tokens:
        _instruments["tokens"].add(record.output_tokens, {**dims, "token_type": "output"})
    _instruments["calls"].add(1, dims)
    if record.total_cost > 0:
        _instruments["cost"].add(float(record.total_cost), dims)
    _instruments["latency"].record(record.latency_ms, dims)
