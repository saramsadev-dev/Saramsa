"""Work-items jobs: generating a user story's work items."""

from __future__ import annotations

import uuid

from app.core.db import session_scope
from app.features.work_items import service
from app.jobs import job


@job(service.GENERATE_JOB, timeout_seconds=30 * 60, retries=1)
def generate_work_items(payload: dict) -> dict:
    """``{"user_story_id": ...}``: generate the story's work items. Idempotent: a finished story is
    left alone, and a re-run replaces whatever an interrupted one left."""
    with session_scope() as session:
        status = service.execute_generation(session, uuid.UUID(payload["user_story_id"]))
    return {"status": status}
