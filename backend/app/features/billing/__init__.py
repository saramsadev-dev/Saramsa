"""Billing: Stripe subscriptions per workspace, monthly quotas and the LLM cost ledger.

Public interface for other slices (charge work to the workspace that owns it,
e.g. a project's ``workspace_id``):

- ``QuotaKind``: ``ANALYSIS``, ``WORK_ITEM_GENERATION``, ``LLM_TOKENS``.
- ``check_quota(session, workspace_id, kind) -> None``: raises ``QuotaExceeded`` (429,
  ``quota_exceeded``) when this period's limit is used up. Call before expensive work.
- ``check_token_budget(session, workspace_id, needed, *, work) -> None``: also raises
  ``QuotaExceeded`` when an estimated ``needed`` tokens exceed what is left this period.
  Every entry point that starts LLM work checks the token budget before it starts.
- ``consume_quota(session, workspace_id, kind, amount=1) -> int``: atomically charges and
  returns the new total, or raises ``QuotaExceeded`` without charging. Does not commit.
- ``get_limits(session, workspace_id)`` / ``get_usage(session, workspace_id)``:
  ``dict[QuotaKind, int]`` for the current period; ``current_period() -> "YYYY-MM"``.
- ``set_quota_override(session, workspace_id, kind, limit)``: one workspace's limit for ``kind``
  (``None`` restores the default). Does not commit.

LLM token usage needs no call: every ``app.infrastructure.llm`` call that carries a
``UsageContext`` is recorded by ``billing.listeners``.
"""

from app.core.errors import QuotaExceeded
from app.features.billing.quota import (
    QuotaKind,
    check_quota,
    check_token_budget,
    consume_quota,
    current_period,
    get_limits,
    get_usage,
    set_quota_override,
)

__all__ = [
    "QuotaExceeded",
    "QuotaKind",
    "check_quota",
    "check_token_budget",
    "consume_quota",
    "current_period",
    "get_limits",
    "get_usage",
    "set_quota_override",
]
