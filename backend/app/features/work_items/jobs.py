"""Work-items jobs: generating a user story's work items, and starting one for a finished run."""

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


@job(service.GENERATE_FOR_RUN_JOB, timeout_seconds=5 * 60, retries=2)
def generate_for_finished_run(payload: dict) -> dict:
    """``{"analysis_run_id": ..., "project_id": ...}``: charge and queue the user-story generation a
    finished run asked for, recording the outcome (or a quota refusal) on the run. Idempotent: a
    story created since the run last finished counts as done."""
    with session_scope() as session:
        outcome = service.generate_for_finished_run(
            session, uuid.UUID(payload["analysis_run_id"]), uuid.UUID(payload["project_id"])
        )
    return {"outcome": outcome}
