"""Digest jobs: the Monday sweep and sending one subscription's weekly digest."""

from __future__ import annotations

import uuid

from app.core.db import session_scope, utcnow
from app.features.digests import service
from app.jobs import enqueue, job


@job(service.SEND_JOB, timeout_seconds=300)
def send_weekly(payload: dict) -> dict:
    """``{"subscription_id": ...}``: email that weekly digest if it is still due."""
    with session_scope() as session:
        outcome = service.send_weekly(session, uuid.UUID(payload["subscription_id"]), now=utcnow())
    return {"outcome": outcome}


@job("digests.send_due", cron="0 9 * * 1", retries=0)
def send_due(payload: dict) -> dict:
    """Mondays 09:00 UTC: queue the weekly digest of every subscription that is due."""
    with session_scope() as session:
        ids = service.due_subscription_ids(session, now=utcnow())
    for subscription_id in ids:
        enqueue(service.SEND_JOB, {"subscription_id": str(subscription_id)})
    return {"queued": len(ids)}
