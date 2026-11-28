"""Billing's hooks into the rest of the app, registered at import (listed in ``JOB_MODULES``
so the API and the worker both load them):

- every LLM call is written to ``llm_usage`` and its tokens counted on the paying
  workspace's ``monthly_usage``;
- deleting a workspace first cancels its live Stripe subscription;
- every finished background job logs its LLM calls, tokens and cost (``run_usage``).
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from app.core import log_context
from app.core.db import session_scope
from app.features.billing.models import LlmUsage
from app.features.billing.service import run_usage
from app.features.billing.quota import add_llm_tokens
from app.features.billing.service import cancel_for_deleted_workspace
from app.features.projects import get_project
from app.features.workspaces import on_workspace_delete
from app.infrastructure.llm import LlmCallRecord, register_usage_listener
from app.jobs import on_job_finished

logger = logging.getLogger(__name__)


def _uuid(value: Any) -> uuid.UUID | None:
    if value is None or isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except ValueError:
        logger.warning("Ignoring malformed id in LLM usage context", extra={"value": str(value)[:64]})
        return None


@register_usage_listener
def record_llm_call(record: LlmCallRecord) -> None:
    """Store one LLM call. A successful call that reported no tokens is not stored (nothing to bill)."""
    if record.success and record.total_tokens == 0:
        return
    ctx = record.context
    fields = log_context.current()
    workspace_id, project_id, user_id = _uuid(ctx.workspace_id), _uuid(ctx.project_id), _uuid(ctx.user_id)
    with session_scope() as session:
        if workspace_id is None and project_id is not None:
            project = get_project(session, project_id)
            workspace_id = project.workspace_id if project else None
        session.add(LlmUsage(
            workspace_id=workspace_id,
            project_id=project_id,
            user_id=user_id,
            task_type=record.task_type[:64],
            provider=record.provider,
            model=record.model[:128],
            operation=record.operation,
            input_tokens=record.input_tokens,
            output_tokens=record.output_tokens,
            reasoning_tokens=record.reasoning_tokens,
            cached_input_tokens=record.cached_input_tokens,
            total_tokens=record.total_tokens,
            input_cost=record.input_cost,
            output_cost=record.output_cost,
            total_cost=record.total_cost,
            currency=record.currency,
            priced=record.priced,
            pricing_version=record.pricing_version,
            latency_ms=round(record.latency_ms),
            success=record.success,
            error=record.error,
            error_type=record.error_type,
            run_id=fields.get("run_id"),
            request_id=fields.get("request_id"),
        ))
        if workspace_id is not None:
            add_llm_tokens(session, workspace_id, record.total_tokens)


on_workspace_delete(cancel_for_deleted_workspace)


@on_job_finished
def log_run_cost(job: str, run_id: str | None) -> None:
    """One log line per finished job with what its LLM calls cost (custom dimensions in App Insights)."""
    if not run_id:
        return
    with session_scope() as session:
        usage = run_usage(session, run_id)
    if usage["calls"]:
        logger.info("Job %s used %d LLM calls costing $%.4f", job, usage["calls"], usage["cost_usd"], extra={"llm_usage": usage})
