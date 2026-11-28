"""LLM errors. They are ``AppError``s, so one escaping a request becomes a 502/503 JSON error."""

from __future__ import annotations

from app.core.errors import UpstreamError


class LlmError(UpstreamError):
    """An Azure OpenAI call failed. ``upstream_status`` is Azure's HTTP status, if it answered."""

    code, default_message = "llm_error", "The language model request failed"

    def __init__(self, message: str | None = None, *, upstream_status: int | None = None):
        super().__init__(message, details={"upstream_status": upstream_status} if upstream_status else None)
        self.upstream_status = upstream_status


class CircuitOpenError(LlmError):
    """Rejected without calling Azure because recent calls kept failing."""

    status_code, code, default_message = 503, "llm_unavailable", "The language model is temporarily unavailable"


class LlmEmptyResponse(LlmError):
    """The model returned no content (usually all tokens spent on reasoning)."""

    code, default_message = "llm_empty_response", "The language model returned an empty response"


class LlmNotConfigured(LlmError):
    status_code, code, default_message = 503, "llm_not_configured", "The language model is not configured"


def error_type(exc: BaseException) -> str:
    """A short, fixed category for a failed call, safe to store and group by (the provider's
    message can echo the prompt, so dashboards should use this instead)."""
    if isinstance(exc, CircuitOpenError):
        return "circuit_open"
    if isinstance(exc, LlmNotConfigured):
        return "not_configured"
    if isinstance(exc, LlmEmptyResponse):
        return "empty_response"
    status = getattr(exc, "upstream_status", None)
    if status is None:
        return "timeout_or_network"
    if status == 429:
        return "rate_limited"
    if status in (401, 403):
        return "auth"
    if status == 400 and "content_filter" in str(exc).lower():
        return "content_filter"
    if status >= 500:
        return "server_error"
    return f"http_{status}"
