"""Monthly per-workspace quotas.

Every member of a workspace draws on one pool per calendar month (UTC). Limits
come from settings (``QUOTA_*_PER_MONTH``) unless the workspace's subscription
row carries ``quota_overrides``. Work done for a project is charged to the
project's workspace.

- ``check_quota`` is the cheap pre-check before expensive work (429 at the limit);
  ``check_token_budget`` also refuses work whose estimated tokens exceed what is left.
  Every entry point that starts LLM work checks the token budget, not only its own counter.
- ``consume_quota`` is the authoritative, race-safe charge: one statement that
  only increments while the new total stays within the limit.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from enum import StrEnum

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import QuotaExceeded
from app.features.billing import repository as repo

logger = logging.getLogger(__name__)


class QuotaKind(StrEnum):
    ANALYSIS = "analysis"
    WORK_ITEM_GENERATION = "work_item_generation"
    LLM_TOKENS = "llm_tokens"


_COLUMNS = {
    QuotaKind.ANALYSIS: "analysis_count",
    QuotaKind.WORK_ITEM_GENERATION: "work_item_generation_count",
    QuotaKind.LLM_TOKENS: "llm_tokens_used",
}


def current_period() -> str:
    """The quota period now: ``"YYYY-MM"`` in UTC."""
    return datetime.now(timezone.utc).strftime("%Y-%m")


def get_limits(session: Session, workspace_id: uuid.UUID) -> dict[QuotaKind, int]:
    settings = get_settings()
    limits = {
        QuotaKind.ANALYSIS: settings.quota_analysis_per_month,
        QuotaKind.WORK_ITEM_GENERATION: settings.quota_work_items_per_month,
        QuotaKind.LLM_TOKENS: settings.quota_llm_tokens_per_month,
    }
    subscription = repo.get_subscription(session, workspace_id)
    for key, value in ((subscription.quota_overrides or {}) if subscription else {}).items():
        try:
            limits[QuotaKind(key)] = int(value)
        except (ValueError, TypeError):
            logger.error("Ignoring invalid quota override", extra={"workspace_id": str(workspace_id), "key": key})
    return limits


def get_usage(session: Session, workspace_id: uuid.UUID) -> dict[QuotaKind, int]:
    """This period's counters for the workspace."""
    row = repo.get_usage(session, workspace_id, current_period())
    return {kind: getattr(row, column) if row else 0 for kind, column in _COLUMNS.items()}


#: How each counter reads in a user-facing message: "llm" is jargon to most users.
_LABELS = {
    QuotaKind.ANALYSIS: "analysis",
    QuotaKind.WORK_ITEM_GENERATION: "work item generation",
    QuotaKind.LLM_TOKENS: "AI tokens",
}


def _exceeded(kind: QuotaKind, limit: int, used: int) -> QuotaExceeded:
    # Thousands separators as in ``check_token_budget``: token counts run to millions.
    return QuotaExceeded(
        f"Monthly {_LABELS[kind]} limit reached ({used:,}/{limit:,}). "
        "Upgrade your plan or wait until next month.",
        details={"kind": kind.value, "limit": limit, "used": used, "period": current_period()},
    )


def check_quota(session: Session, workspace_id: uuid.UUID, kind: QuotaKind) -> None:
    """Raise ``QuotaExceeded`` (429) if the workspace has used up ``kind`` this period.

    Advisory: lets callers refuse before doing expensive work. ``consume_quota``
    is what actually enforces the limit.
    """
    kind = QuotaKind(kind)
    used = get_usage(session, workspace_id)[kind]
    limit = get_limits(session, workspace_id)[kind]
    if used >= limit:
        raise _exceeded(kind, limit, used)


def check_token_budget(session: Session, workspace_id: uuid.UUID, needed: int, *, work: str) -> None:
    """Raise ``QuotaExceeded`` (429) unless about ``needed`` LLM tokens are left this period.

    For work whose token cost is predictable up front (an analysis grows with its
    comment count): refusing at the start beats a run that blows far past the
    limit, since tokens spent mid-run are never refused (``add_llm_tokens``).
    ``work`` names it in the message, e.g. ``"This analysis"``.
    """
    check_quota(session, workspace_id, QuotaKind.LLM_TOKENS)
    used = get_usage(session, workspace_id)[QuotaKind.LLM_TOKENS]
    limit = get_limits(session, workspace_id)[QuotaKind.LLM_TOKENS]
    left = limit - used
    if needed > left:
        raise QuotaExceeded(
            f"{work} needs about {needed:,} tokens; {left:,} left this month. "
            "Upgrade your plan, use a smaller dataset or wait until next month.",
            details={
                "kind": QuotaKind.LLM_TOKENS.value, "limit": limit, "used": used, "needed": needed,
                "period": current_period(),
            },
        )


def consume_quota(session: Session, workspace_id: uuid.UUID, kind: QuotaKind, amount: int = 1) -> int:
    """Charge ``amount`` of ``kind`` to the workspace's current period; returns the new total.

    Raises ``QuotaExceeded`` (and charges nothing) if the total would pass the
    limit. Safe under concurrency: the check and the increment are one SQL
    statement. Does not commit: the charge lands with the caller's commit, so it
    is undone if the caller's work rolls back. Commit promptly, since the
    month's usage row stays locked until then.
    """
    kind = QuotaKind(kind)
    if amount < 1:
        raise ValueError("amount must be at least 1")
    limit = get_limits(session, workspace_id)[kind]
    period = current_period()
    total = None
    if amount <= limit:
        total = repo.increment_usage(session, workspace_id, period, _COLUMNS[kind], amount, limit=limit)
    if total is None:
        raise _exceeded(kind, limit, get_usage(session, workspace_id)[kind])
    return total


def add_llm_tokens(session: Session, workspace_id: uuid.UUID, tokens: int) -> None:
    """Count tokens already spent (never refused: the call has happened). No-op for unknown workspaces."""
    if tokens > 0 and not repo.try_increment_usage(session, workspace_id, current_period(), _COLUMNS[QuotaKind.LLM_TOKENS], tokens):
        logger.warning("LLM tokens not counted: workspace does not exist", extra={"workspace_id": str(workspace_id)})


def set_quota_override(session: Session, workspace_id: uuid.UUID, kind: QuotaKind, limit: int | None) -> None:
    """Replace the default monthly ``kind`` limit for one workspace (``None`` restores the default).
    Does not commit. ``LookupError`` for an unknown workspace."""
    kind = QuotaKind(kind)
    if limit is not None and limit < 0:
        raise ValueError("limit must be at least 0")
    subscription = repo.ensure_subscription(session, workspace_id)
    if subscription is None:
        raise LookupError(f"Workspace {workspace_id} does not exist")
    overrides = dict(subscription.quota_overrides or {})
    if limit is None:
        overrides.pop(kind.value, None)
    else:
        overrides[kind.value] = int(limit)
    subscription.quota_overrides = overrides
