"""Background job interface.

Features register handlers with ``@job("slice.action")`` and start work with
``enqueue("slice.action", {"analysis_run_id": ...})``. Handlers take a dict of
IDs and must be idempotent. Which engine runs them is configuration
(``JOB_RUNNER=inline|hatchet``); features never import an engine.
"""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Protocol

from app.core import log_context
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


#: Payload keys naming the record a job works on, in order of preference.
_RUN_KEYS = ("analysis_run_id", "discovery_id", "user_story_id", "source_id")


JobFinishedHook = Callable[[str, str | None], None]
_finished_hooks: list[JobFinishedHook] = []


def on_job_finished(hook: JobFinishedHook) -> JobFinishedHook:
    """Call ``hook(job_name, run_id)`` after every job that ends without raising, inside its log
    context. A failing hook is logged and ignored. Returns it, so it works as a decorator."""
    if hook not in _finished_hooks:
        _finished_hooks.append(hook)
    return hook


def run_job(spec: JobSpec, payload: dict[str, Any]) -> Any:
    """Run a job's handler in its own log context (``job`` and ``run_id``), logging its start,
    end and duration. Both runners call this."""
    run_id = next((payload[k] for k in _RUN_KEYS if payload.get(k)), None)
    with log_context.scope(job=spec.name, run_id=run_id):
        started = time.perf_counter()
        logger.info("Job %s started", spec.name)
        try:
            result = spec.handler(dict(payload))
        except Exception:
            logger.exception("Job %s failed after %.1fs", spec.name, time.perf_counter() - started)
            raise
        logger.info("Job %s finished in %.1fs", spec.name, time.perf_counter() - started,
                    extra={"result": result if isinstance(result, dict) else None})
        for hook in list(_finished_hooks):
            try:
                hook(spec.name, str(run_id) if run_id else None)
            except Exception:
                logger.exception("Job-finished hook failed", extra={"hook": getattr(hook, "__qualname__", hook)})
        return result


class JobRunner(Protocol):
    def enqueue(self, name: str, payload: dict[str, Any]) -> str:
        """Start job ``name`` and return its run id."""


class InlineJobRunner:
    """Runs the handler immediately in this process (tests, local runs without Hatchet)."""

    def enqueue(self, name: str, payload: dict[str, Any]) -> str:
        spec = get_job(name)
        run_id = f"inline-{uuid.uuid4().hex}"
        run_job(spec, payload)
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
