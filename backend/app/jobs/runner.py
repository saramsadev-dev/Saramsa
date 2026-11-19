"""Background job interface.

Features register handlers with ``@job("slice.action")`` and start work with
``enqueue("slice.action", {"analysis_run_id": ...})``. Handlers take a dict of
IDs and must be idempotent. Which engine runs them is configuration
(``JOB_RUNNER=inline|hatchet``); features never import an engine.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Protocol

from app.core.config import get_settings

logger = logging.getLogger(__name__)

JobHandler = Callable[[dict[str, Any]], Any]


@dataclass(frozen=True)
class JobSpec:
    name: str
    handler: JobHandler
    timeout_seconds: int
    retries: int


_REGISTRY: dict[str, JobSpec] = {}


def job(name: str, *, timeout_seconds: int = 300, retries: int = 2) -> Callable[[JobHandler], JobHandler]:
    """Register ``fn`` as the handler for job ``name``."""

    def decorator(fn: JobHandler) -> JobHandler:
        existing = _REGISTRY.get(name)
        if existing is not None and existing.handler is not fn:
            raise ValueError(f"Job '{name}' is already registered")
        _REGISTRY[name] = JobSpec(name, fn, timeout_seconds, retries)
        return fn

    return decorator


def registered_jobs() -> dict[str, JobSpec]:
    return dict(_REGISTRY)


def get_job(name: str) -> JobSpec:
    try:
        return _REGISTRY[name]
    except KeyError as exc:
        raise LookupError(f"No job registered as '{name}'") from exc


class JobRunner(Protocol):
    def enqueue(self, name: str, payload: dict[str, Any]) -> str:
        """Start job ``name`` and return its run id."""


class InlineJobRunner:
    """Runs the handler immediately in this process (tests, local runs without Hatchet)."""

    def enqueue(self, name: str, payload: dict[str, Any]) -> str:
        spec = get_job(name)
        run_id = f"inline-{uuid.uuid4().hex}"
        spec.handler(dict(payload))
        return run_id


_runner: JobRunner | None = None


def get_job_runner() -> JobRunner:
    global _runner
    if _runner is None:
        if get_settings().job_runner == "hatchet":
            from app.jobs.hatchet import HatchetJobRunner

            _runner = HatchetJobRunner()
        else:
            _runner = InlineJobRunner()
    return _runner


def set_job_runner(runner: JobRunner | None) -> None:
    global _runner
    _runner = runner


def enqueue(name: str, payload: dict[str, Any]) -> str:
    get_job(name)  # fail fast on unknown job names, whatever the engine
    return get_job_runner().enqueue(name, payload)
