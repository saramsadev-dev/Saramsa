"""Product-feature jobs: running a discovery a user asked for."""

from __future__ import annotations

import uuid

from app.core.db import session_scope
from app.features.product_features import service
from app.jobs import job


@job(service.DISCOVER_JOB, timeout_seconds=1800, retries=0)
def discover(payload: dict) -> dict:
    """``{"discovery_id": ...}``: discover the features of the request's dataset and record the outcome."""
    with session_scope() as session:
        status = service.run_discovery(session, uuid.UUID(payload["discovery_id"]))
    return {"status": status}
