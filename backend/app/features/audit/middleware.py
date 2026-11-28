"""Records every POST / PUT / PATCH / DELETE request in ``audit_events`` after it finishes.

The actor, workspace and project come from the log context, which the auth dependencies fill
(``app.core.log_context``); the action is the method plus the matched route pattern, so events
group by endpoint. A failure to write the event is logged and never fails the request.
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any

import anyio
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core import log_context
from app.core.db import session_scope
from app.features.audit.models import AuditEvent

logger = logging.getLogger("saramsa.audit")

AUDITED_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def outcome(status: int) -> str:
    if status < 400:
        return "success"
    if status in (401, 403):
        return "denied"
    return "rejected" if status < 500 else "failed"


def _uuid(value: str | None) -> uuid.UUID | None:
    try:
        return uuid.UUID(value) if value else None
    except ValueError:
        return None


class AuditMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in AUDITED_METHODS:
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        status = {"code": 500}

        async def send_status(message: Message) -> None:
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_status)
        finally:
            duration_ms = int((time.perf_counter() - started) * 1000)
            await anyio.to_thread.run_sync(_record, scope, status["code"], duration_ms)


def _record(scope: Scope, status: int, duration_ms: int) -> None:
    route = scope.get("route")
    pattern = getattr(route, "path", None) or "unmatched"
    path_params: dict[str, Any] = scope.get("path_params") or {}
    fields = log_context.current()
    action = f"{scope['method']} {pattern}"
    event = {
        "action": action,
        "status_code": status,
        "outcome": outcome(status),
        "duration_ms": duration_ms,
    }
    logger.info("audit %s -> %s", action, status, extra={"audit": True, **event})
    try:
        with session_scope() as session:
            session.add(AuditEvent(
                actor_user_id=_uuid(fields.get("user_id")),
                workspace_id=_uuid(fields.get("workspace_id")),
                project_id=_uuid(fields.get("project_id")) or _uuid(str(path_params.get("project_id") or "")),
                target_ids={k: str(v) for k, v in path_params.items()},
                request_id=fields.get("request_id"),
                **event,
            ))
    except Exception:
        logger.exception("Could not write the audit event", extra={"action": action})
