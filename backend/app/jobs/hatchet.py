"""Hatchet engine adapter.

Every registered job becomes one Hatchet task with the same name. The API
triggers tasks with ``run_no_wait``; ``app.worker`` runs them. Credentials come
from the environment (``HATCHET_CLIENT_TOKEN``, read by the SDK).
"""

from __future__ import annotations

from datetime import timedelta
from functools import lru_cache
from typing import Any

from hatchet_sdk import Context, Hatchet
from pydantic import BaseModel

from app.jobs.runner import JobSpec, registered_jobs, run_job


class JobInput(BaseModel):
    payload: dict[str, Any] = {}


@lru_cache
def get_hatchet() -> Hatchet:
    return Hatchet()


def _build_task(spec: JobSpec):
    hatchet = get_hatchet()

    def run(input: JobInput, ctx: Context) -> dict[str, Any]:
        result = run_job(spec, dict(input.payload))
        return result if isinstance(result, dict) else {}

    return hatchet.task(
        name=spec.name,
        input_validator=JobInput,
        execution_timeout=timedelta(seconds=spec.timeout_seconds),
        retries=spec.retries,
    )(run)


_tasks: dict[str, Any] = {}


def hatchet_tasks() -> dict[str, Any]:
    """One Hatchet task per registered job, built once per process."""
    for name, spec in registered_jobs().items():
        if name not in _tasks:
            _tasks[name] = _build_task(spec)
    return dict(_tasks)


class HatchetJobRunner:
    def enqueue(self, name: str, payload: dict[str, Any]) -> str:
        task = hatchet_tasks()[name]
        ref = task.run_no_wait(JobInput(payload=payload))
        return str(getattr(ref, "workflow_run_id", None) or getattr(ref, "id", ""))
