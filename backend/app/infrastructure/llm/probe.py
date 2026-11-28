"""One tiny chat completion that proves the Azure OpenAI endpoint, key and deployment answer.

Used by the opt-in ``GET /health/llm`` probe and by ``eval/preflight.py`` (the first step of every
real-AI test run). It deliberately bypasses the shared circuit breaker and 429 gate: a probe must
report the deployment's state *now*, fail fast (no 60-second rate-limit waits) and never trip the
breaker that guards production traffic. Its usage is still reported (``task_type="health_check"``)
so the few tokens it spends show up in ``llm_usage``.

A failure carries a ``code`` and a message saying which setting is most likely wrong; the API key
never appears in either.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from typing import Any

from openai import APIConnectionError, APIStatusError, APITimeoutError

from app.core.config import get_settings
from app.infrastructure.llm.client import get_client
from app.infrastructure.llm.errors import LlmNotConfigured
from app.infrastructure.llm.usage import UsageContext, build_record, emit

PROBE_TASK_TYPE = "health_check"
#: Enough for a reasoning deployment to think briefly and still answer; ~$0.0005 at most.
PROBE_MAX_TOKENS = 256
PROBE_MESSAGES = [
    {"role": "system", "content": "You are a health check. Answer with the single word: ok"},
    {"role": "user", "content": "ping"},
]


@dataclass(frozen=True)
class ProbeResult:
    ok: bool
    deployment: str
    api_version: str
    #: The endpoint's host only (no path, no key).
    endpoint_host: str
    code: str  # "ok" or what went wrong (see ``_diagnose``)
    message: str
    latency_ms: float | None = None
    model: str | None = None
    upstream_status: int | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    #: False when the deployment answered with empty content (a reasoning model that spent the
    #: budget thinking): endpoint, key and deployment still work.
    answered_text: bool = False

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _host(endpoint: str) -> str:
    from urllib.parse import urlparse

    return urlparse(endpoint).netloc or endpoint


def _diagnose(exc: Exception, deployment: str, api_version: str) -> tuple[str, str, int | None]:
    """(code, human message, upstream status) for a failed probe."""
    if isinstance(exc, APITimeoutError):
        return "timeout", "Azure OpenAI did not answer in time; check AZURE_OPENAI_ENDPOINT and the network", None
    if isinstance(exc, APIConnectionError):
        return ("unreachable", "Could not connect to AZURE_OPENAI_ENDPOINT; check the URL "
                "(https://<resource>.openai.azure.com/) and the network", None)
    if isinstance(exc, APIStatusError):
        status = exc.status_code
        body = str(exc)
        if status in (401, 403):
            return "unauthorized", f"Azure OpenAI refused the key ({status}); check AZURE_OPENAI_API_KEY belongs to this endpoint", status
        if status == 404:
            if "DeploymentNotFound" in body or "deployment" in body.lower():
                return ("deployment_not_found", f"Deployment {deployment!r} does not exist on this resource; "
                        "check AZURE_OPENAI_DEPLOYMENT", status)
            return "not_found", f"404 from Azure OpenAI; check AZURE_OPENAI_ENDPOINT and AZURE_OPENAI_API_VERSION ({api_version})", status
        if status == 429:
            return "rate_limited", "Azure OpenAI is rate limiting (429): the deployment answers but its quota is used up", status
        if status == 400:
            return "bad_request", f"Azure OpenAI rejected the request (400); check AZURE_OPENAI_API_VERSION ({api_version}): {body[:300]}", status
        return "upstream_error", f"Azure OpenAI answered {status}: {body[:300]}", status
    return "error", f"{type(exc).__name__}: {str(exc)[:300]}", None


def probe(*, timeout: float = 20.0) -> ProbeResult:
    """Send ``PROBE_MESSAGES`` to the configured deployment once. Never raises."""
    settings = get_settings()
    deployment, api_version = settings.azure_openai_deployment, settings.azure_openai_api_version
    base = {"deployment": deployment, "api_version": api_version, "endpoint_host": _host(settings.azure_openai_endpoint)}
    if settings.llm_provider == "fake":
        return ProbeResult(ok=False, code="fake_provider", message="LLM_PROVIDER=fake: no real model is configured", **base)
    try:
        client = get_client().with_options(timeout=timeout, max_retries=0)
    except LlmNotConfigured as exc:
        return ProbeResult(ok=False, code="not_configured", message=str(exc), **base)

    context = UsageContext(task_type=PROBE_TASK_TYPE)
    started = time.perf_counter()
    try:
        response = client.chat.completions.create(
            model=deployment, messages=PROBE_MESSAGES, max_completion_tokens=PROBE_MAX_TOKENS,
        )
    except Exception as exc:  # noqa: BLE001 - every failure becomes a diagnosis
        latency = (time.perf_counter() - started) * 1000
        code, message, status = _diagnose(exc, deployment, api_version)
        emit(build_record(context=context, model=deployment, operation="chat", latency_ms=latency, error=f"{code}: {message}"[:2000]))
        return ProbeResult(ok=False, code=code, message=message, latency_ms=round(latency, 1), upstream_status=status, **base)

    latency = (time.perf_counter() - started) * 1000
    usage = response.usage
    record = build_record(
        context=context, model=response.model or deployment, operation="chat", latency_ms=latency,
        input_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
        output_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
        total_tokens=getattr(usage, "total_tokens", None),
    )
    emit(record)
    text = (response.choices[0].message.content or "").strip() if response.choices else ""
    return ProbeResult(
        ok=True, code="ok",
        message="The deployment answered" + ("" if text else " (with empty content: raise the token budget for reasoning models)"),
        latency_ms=round(latency, 1), model=response.model, input_tokens=record.input_tokens,
        output_tokens=record.output_tokens, cost_usd=float(record.total_cost), answered_text=bool(text), **base,
    )
