"""Feedback jobs: syncing one source, and the periodic sweep that starts due scheduled imports."""

from __future__ import annotations

import uuid

from app.core.db import session_scope
from app.features.feedback import service
from app.jobs import job


@job(service.SYNC_JOB, timeout_seconds=600)
def sync_source(payload: dict) -> dict:
    """``{"source_id": ...}``: fetch the source's new messages into its dataset."""
    with session_scope() as session:
        added = service.sync_source(session, uuid.UUID(payload["source_id"]))
    return {"new_items": added}


@job("feedback.run_due_imports", cron="0 * * * *", retries=0)
def run_due_imports(payload: dict) -> dict:
    """Hourly at :00 (every schedule slot is on the hour): queue the syncs of each project whose
    import schedule is due. Running more often only wakes the database for nothing."""
    with session_scope() as session:
        source_ids = service.run_due_imports(session)
    return {"sources_queued": len(source_ids)}
