"""Analysis jobs: executing a run."""

from __future__ import annotations

import uuid

from app.core.db import session_scope
from app.features.analysis import service
from app.jobs import job


@job(service.RUN_JOB, timeout_seconds=2 * 60 * 60, retries=1)
def run_analysis(payload: dict) -> dict:
    """``{"analysis_run_id": ...}``: run or continue the analysis. Idempotent: a finished run is
    left alone, and items already classified (``comment_extractions``) are never sent again."""
    with session_scope() as session:
        status = service.execute_run(session, uuid.UUID(payload["analysis_run_id"]))
    return {"status": status}
