"""Liveness and readiness probes, and the opt-in deep LLM probe.

``/health/live`` touches nothing (no database, no model). ``/health/ready`` checks the database,
but reuses a successful check for ``HEALTH_DB_CACHE_SECONDS`` (default 5 min) so a probe loop
does not keep a scale-to-zero database (Neon) awake around the clock; ``/health/ready?deep=1``
always runs the query (startup probe, post-deploy checks). Container platforms should point
liveness/readiness at ``/health/live`` and only the startup probe at ``?deep=1``
(``infra/aca/main.bicep``).

Neither probe calls the language model: a model call costs money and can be slow. ``/health/llm`` sends one tiny
completion to the configured Azure OpenAI deployment; it is disabled (404) unless
``HEALTH_LLM_TOKEN`` is set, needs that value in the ``X-Health-Token`` header, and reuses its
answer for ``HEALTH_LLM_CACHE_SECONDS``.
"""

from __future__ import annotations

import hmac
import threading
import time
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_session
from app.core.errors import NotFound, Unauthorized

router = APIRouter(tags=["health"])

_llm_cache_lock = threading.Lock()
_llm_cache: tuple[float, dict] | None = None

_db_cache_lock = threading.Lock()
_db_ok_at: float | None = None  # time.monotonic() of the last successful database check


@router.get("/health/live")
def live() -> dict:
    """The process is up. Never touches dependencies (keep-warm and liveness probes)."""
    return {"status": "ok"}


@router.get("/health/ready")
def ready(
    session: Session = Depends(get_session),  # lazy: no connection unless the query runs
    deep: Annotated[bool, Query(description="Always query the database (skip the cache).")] = False,
) -> JSONResponse:
    """The process can serve traffic: the database answers. Never calls the LLM (see /health/llm).

    A successful check is reused for ``HEALTH_DB_CACHE_SECONDS`` (``"cached": true``); failures
    are never cached. ``?deep=1`` always queries."""
    global _db_ok_at
    ttl = get_settings().health_db_cache_seconds
    if not deep and ttl > 0:
        with _db_cache_lock:
            if _db_ok_at is not None and time.monotonic() - _db_ok_at < ttl:
                return JSONResponse({"status": "ok", "database": "up", "cached": True})
    try:
        session.execute(text("select 1"))
    except Exception:
        with _db_cache_lock:
            _db_ok_at = None
        return JSONResponse({"status": "unavailable", "database": "down", "cached": False}, status_code=503)
    with _db_cache_lock:
        _db_ok_at = time.monotonic()
    return JSONResponse({"status": "ok", "database": "up", "cached": False})


def reset_db_probe_cache() -> None:
    global _db_ok_at
    with _db_cache_lock:
        _db_ok_at = None


def reset_llm_probe_cache() -> None:
    global _llm_cache
    with _llm_cache_lock:
        _llm_cache = None


@router.get("/health/llm", include_in_schema=False)
def llm(x_health_token: Annotated[str | None, Header()] = None) -> JSONResponse:
    """One tiny real completion against the configured deployment (ops / release checks only).

    404 while ``HEALTH_LLM_TOKEN`` is unset (the probe does not exist for the outside world),
    401 without the right ``X-Health-Token``; 200 when the deployment answered, 503 with a
    ``code`` saying what is wrong (``unauthorized``, ``deployment_not_found``, ``unreachable``...)
    otherwise."""
    global _llm_cache
    settings = get_settings()
    if not settings.health_llm_token:
        raise NotFound("Not found")
    if not x_health_token or not hmac.compare_digest(x_health_token.encode(), settings.health_llm_token.encode()):
        raise Unauthorized("A valid X-Health-Token header is required")

    from app.infrastructure.llm.probe import probe  # the LLM stack only loads when probed

    with _llm_cache_lock:
        now = time.monotonic()
        if _llm_cache is not None and now - _llm_cache[0] < settings.health_llm_cache_seconds:
            body = {**_llm_cache[1], "cached": True}
        else:
            result = probe()
            body = {
                "status": "ok" if result.ok else "unavailable",
                "llm": "up" if result.ok else "down",
                "code": result.code,
                "message": result.message,
                "deployment": result.deployment,
                "model": result.model,
                "endpointHost": result.endpoint_host,
                "apiVersion": result.api_version,
                "latencyMs": result.latency_ms,
                "upstreamStatus": result.upstream_status,
                "tokens": result.input_tokens + result.output_tokens,
                "cached": False,
            }
            _llm_cache = (now, body)
    return JSONResponse(body, status_code=200 if body["llm"] == "up" else 503)
