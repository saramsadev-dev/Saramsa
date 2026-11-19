"""Application errors and the single JSON error format.

Every error response looks like::

    {"error": {"code": "not_found", "message": "Project not found", "details": {}}}
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)


class AppError(Exception):
    status_code = 400
    code = "bad_request"
    default_message = "Bad request"

    def __init__(self, message: str | None = None, *, details: dict[str, Any] | None = None):
        self.message = message or self.default_message
        self.details = details or {}
        super().__init__(self.message)


class Unauthorized(AppError):
    status_code, code, default_message = 401, "unauthorized", "Authentication required"


class Forbidden(AppError):
    status_code, code, default_message = 403, "forbidden", "You do not have access to this resource"


class NotFound(AppError):
    status_code, code, default_message = 404, "not_found", "Not found"


class Conflict(AppError):
    status_code, code, default_message = 409, "conflict", "Conflict"


class ValidationFailed(AppError):
    status_code, code, default_message = 422, "validation_failed", "Invalid input"


class QuotaExceeded(AppError):
    status_code, code, default_message = 429, "quota_exceeded", "Usage limit reached for this period"


class RateLimited(AppError):
    status_code, code, default_message = 429, "rate_limited", "Too many requests"


class UpstreamError(AppError):
    status_code, code, default_message = 502, "upstream_error", "An external service failed"


def _body(code: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"error": {"code": code, "message": message, "details": details or {}}}


_HTTP_CODES = {401: "unauthorized", 403: "forbidden", 404: "not_found", 405: "method_not_allowed"}


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(_body(exc.code, exc.message, exc.details), status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        fields = [
            {"field": ".".join(str(p) for p in err["loc"] if p != "body"), "message": err["msg"]}
            for err in exc.errors()
        ]
        return JSONResponse(_body("validation_failed", "Invalid input", {"fields": fields}), status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _HTTP_CODES.get(exc.status_code, "http_error")
        return JSONResponse(_body(code, str(exc.detail)), status_code=exc.status_code)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(_body("internal_error", "Something went wrong"), status_code=500)
