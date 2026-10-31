"""API exceptions and the handlers that turn them into RFC 7807 responses.

The exception classes mirror the DRF ones the views used to raise
(``ValidationError``, ``NotAuthenticated``, ``PermissionDenied`` ...), and the
handlers produce byte-for-byte the same Problem Details bodies the old
``custom_exception_handler`` returned.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette import status
from starlette.exceptions import HTTPException as StarletteHTTPException

from apis.config import settings

from .response import StandardResponse

logger = logging.getLogger(__name__)


class APIException(Exception):
    status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
    default_detail = "A server error occurred."

    def __init__(self, detail: Any = None, code: Optional[str] = None):
        self.detail = detail if detail is not None else self.default_detail
        self.code = code
        super().__init__(str(self.detail))


class ValidationError(APIException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = "Invalid input."


class ParseError(APIException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = "Malformed request."


class AuthenticationFailed(APIException):
    status_code = status.HTTP_401_UNAUTHORIZED
    default_detail = "Incorrect authentication credentials."


class NotAuthenticated(APIException):
    status_code = status.HTTP_401_UNAUTHORIZED
    default_detail = "Authentication credentials were not provided."


class PermissionDenied(APIException):
    status_code = status.HTTP_403_FORBIDDEN
    default_detail = "You do not have permission to perform this action."


class NotFound(APIException):
    status_code = status.HTTP_404_NOT_FOUND
    default_detail = "Not found."


class MethodNotAllowed(APIException):
    status_code = status.HTTP_405_METHOD_NOT_ALLOWED
    default_detail = "Method not allowed."


class Throttled(APIException):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    default_detail = "Request was throttled."

    def __init__(self, wait: Optional[float] = None, detail: Any = None):
        self.wait = wait
        if detail is None:
            detail = "Request was throttled."
            if wait is not None:
                secs = int(wait) if wait == int(wait) else int(wait) + 1
                detail = f"Request was throttled. Expected available in {secs} second{'s' if secs != 1 else ''}."
        super().__init__(detail)


def validation_errors_list(detail: Any) -> list[dict]:
    errors: list[dict] = []
    if isinstance(detail, dict):
        for field, messages in detail.items():
            if isinstance(messages, (list, tuple)):
                errors.extend({"field": str(field), "message": str(m)} for m in messages)
            else:
                errors.append({"field": str(field), "message": str(messages)})
    elif isinstance(detail, (list, tuple)):
        errors.extend({"message": str(m)} for m in detail)
    elif detail is not None:
        errors.append({"message": str(detail)})
    return errors


def api_exception_response(exc: APIException, instance: Optional[str] = None):
    if isinstance(exc, ValidationError):
        errors = validation_errors_list(exc.detail)
        return StandardResponse.validation_error(
            detail="One or more fields are invalid.", errors=errors or None, instance=instance
        )
    if isinstance(exc, (AuthenticationFailed, NotAuthenticated)):
        # No WWW-Authenticate header: the old custom DRF handler built a fresh
        # Response and so never sent one; the frontend doesn't rely on it.
        return StandardResponse.unauthorized(
            detail="Authentication credentials were not provided or are invalid.", instance=instance
        )
    if isinstance(exc, PermissionDenied):
        return StandardResponse.forbidden(
            detail="You do not have permission to perform this action.", instance=instance
        )
    if isinstance(exc, NotFound):
        return StandardResponse.not_found(detail="The requested resource was not found.", instance=instance)
    response = StandardResponse.error(
        title=exc.__class__.__name__.replace("_", " ").title(),
        detail=str(exc.detail),
        status_code=exc.status_code,
        instance=instance,
    )
    if isinstance(exc, Throttled) and exc.wait is not None:
        response.headers["Retry-After"] = str(int(exc.wait) + (0 if exc.wait == int(exc.wait) else 1))
    return response


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(APIException)
    async def _api_exception(request: Request, exc: APIException):
        return api_exception_response(exc, instance=request.url.path)

    @app.exception_handler(RequestValidationError)
    async def _request_validation(request: Request, exc: RequestValidationError):
        errors = []
        for err in exc.errors():
            loc = [str(p) for p in err.get("loc", ()) if p not in ("body", "query", "path")]
            entry = {"message": err.get("msg", "Invalid value")}
            if loc:
                entry = {"field": ".".join(loc), **entry}
            errors.append(entry)
        return StandardResponse.validation_error(
            detail="One or more fields are invalid.", errors=errors or None, instance=request.url.path
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_exception(request: Request, exc: StarletteHTTPException):
        mapped = {
            401: NotAuthenticated(),
            403: PermissionDenied(),
            404: NotFound(),
            405: MethodNotAllowed(f'Method "{request.method}" not allowed.'),
        }.get(exc.status_code)
        if mapped is None:
            mapped = APIException(exc.detail)
            mapped.status_code = exc.status_code
        return api_exception_response(mapped, instance=request.url.path)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception):
        logger.exception("Unhandled exception")
        detail = (
            f"{exc.__class__.__name__}: {exc}"
            if settings.DEBUG
            else "An unexpected error occurred. Please try again later."
        )
        return StandardResponse.internal_server_error(detail=detail, instance=request.url.path)
