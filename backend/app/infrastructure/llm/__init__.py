"""Azure OpenAI adapter: completions, embeddings, pricing and usage reporting.

    from app.infrastructure.llm import UsageContext, complete

    result = complete(prompt, context=UsageContext(task_type="narration", workspace_id=ws_id,
                                                   project_id=project_id, user_id=user_id))
    result.text, result.usage.total_cost

Every call is guarded by the shared circuit breaker and 429 gate, and reports
one ``LlmCallRecord`` per request to the listeners registered with
``register_usage_listener``.
"""

from app.infrastructure.llm.completion import CompletionResult, acomplete, complete
from app.infrastructure.llm.embeddings import embed
from app.infrastructure.llm.errors import CircuitOpenError, LlmEmptyResponse, LlmError, LlmNotConfigured
from app.infrastructure.llm.pricing import CostBreakdown, compute_cost
from app.infrastructure.llm.usage import (
    LlmCallRecord,
    UsageContext,
    UsageListener,
    register_usage_listener,
    unregister_usage_listener,
)

__all__ = [
    "CircuitOpenError",
    "CompletionResult",
    "CostBreakdown",
    "LlmCallRecord",
    "LlmEmptyResponse",
    "LlmError",
    "LlmNotConfigured",
    "UsageContext",
    "UsageListener",
    "acomplete",
    "complete",
    "compute_cost",
    "embed",
    "register_usage_listener",
    "unregister_usage_listener",
]
