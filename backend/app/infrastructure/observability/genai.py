"""GenAI telemetry: a span and metrics per LLM call, fed by the LLM usage listener.

Attributes follow the OpenTelemetry GenAI semantic conventions where they
exist, plus ``saramsa.*`` dimensions for workspace / project / task.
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
    for key, value in (("workspace_id", ctx.workspace_id), ("project_id", ctx.project_id), ("user_id", ctx.user_id)):
        if value is not None:
            dims[key] = str(value)
    return dims


def record_call(record: LlmCallRecord) -> None:
    dims = _dimensions(record)
    tracer = trace.get_tracer("saramsa.genai", "1.0.0")
    with tracer.start_as_current_span(f"genai.{record.operation}") as span:
        span.set_attributes(
            {
                "gen_ai.system": record.provider,
                "gen_ai.operation.name": record.operation,
                "gen_ai.request.model": record.model,
                "gen_ai.usage.input_tokens": record.input_tokens,
                "gen_ai.usage.output_tokens": record.output_tokens,
                "gen_ai.usage.cost_usd": float(record.total_cost),
                "gen_ai.latency_ms": record.latency_ms,
                **{f"saramsa.{k}": v for k, v in dims.items() if k not in ("model", "provider", "operation")},
            }
        )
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
