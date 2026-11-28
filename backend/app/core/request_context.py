"""Gives every HTTP request a request id and a fresh log context.

The id comes from an ``X-Request-ID`` header when the caller sends a sane one (letters, digits,
``-``, ``_``, ``.``, up to 64 characters), otherwise a new one is made; it is echoed back in the
response's ``X-Request-ID`` header so a user-reported problem can be found in the logs.
"""

from __future__ import annotations

import re
import uuid

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core import log_context

_VALID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        sent = dict(scope.get("headers") or []).get(b"x-request-id", b"").decode("latin-1")
        request_id = sent if _VALID.match(sent) else uuid.uuid4().hex

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                message["headers"] = [*message.get("headers", []), (b"x-request-id", request_id.encode())]
            await send(message)

        with log_context.scope(request_id=request_id):
            await self.app(scope, receive, send_with_id)
