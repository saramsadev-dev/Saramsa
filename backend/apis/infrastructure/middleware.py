"""ASGI middleware: Azure host fix-up, request correlation and security logging.

Pure ASGI (not BaseHTTPMiddleware) so contextvars set here are visible to the
route handlers and streaming responses are not buffered.
"""

import ipaddress
import logging
import os
import time
import uuid

from opentelemetry import trace

from ..observability.context import request_id_var, token_usage_var

logger = logging.getLogger(__name__)


def _header(scope, name: bytes) -> str:
    for key, value in scope.get("headers", []):
        if key == name:
            return value.decode("latin-1")
    return ""


def _set_header(scope, name: bytes, value: str) -> None:
    headers = [(k, v) for k, v in scope.get("headers", []) if k != name]
    headers.append((name, value.encode("latin-1")))
    scope["headers"] = headers


class AzureHostValidationMiddleware:
    """Azure App Service health checks arrive from internal IPs (169.254.x.x),
    which aren't in ALLOWED_HOSTS. Rewrite the Host header for those requests
    from X-Forwarded-Host or WEBSITE_HOSTNAME."""

    def __init__(self, app):
        self.app = app
        self.is_azure = bool(os.environ.get("WEBSITE_INSTANCE_ID"))
        self.website_hostname = os.environ.get("WEBSITE_HOSTNAME", "")

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and self.is_azure:
            raw_host = _header(scope, b"host")
            host = raw_host.split(":")[0]
            try:
                ip = ipaddress.ip_address(host)
                if ip.is_private and str(ip).startswith("169.254."):
                    forwarded = _header(scope, b"x-forwarded-host")
                    if forwarded:
                        new_host = forwarded.split(":")[0].split(",")[0].strip()
                    elif self.website_hostname:
                        new_host = self.website_hostname
                    else:
                        new_host = ".azurewebsites.net"
                    _set_header(scope, b"host", new_host)
                    logger.debug(f"Fixed Azure health check host: {host} -> {new_host}")
            except (ValueError, ipaddress.AddressValueError):
                pass
        await self.app(scope, receive, send)


class RequestResponseLoggingMiddleware:
    """Request correlation: X-Request-ID in/out, GenAI token usage on the
    active OTel span, and contextvars cleared after each request."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = _header(scope, b"x-request-id") or _header(scope, b"x-correlation-id") or str(uuid.uuid4())
        scope.setdefault("state", {})["request_id"] = request_id
        request_id_var.set(request_id)

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"x-request-id"]
                headers.append((b"x-request-id", request_id.encode("latin-1")))
                message["headers"] = headers
                self._enrich_span()
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            try:
                request_id_var.set(None)
                token_usage_var.set(None)
                from ..observability.context import organization_id_var, user_id_var
                user_id_var.set(None)
                organization_id_var.set(None)
            except Exception:
                pass

    @staticmethod
    def _enrich_span():
        try:
            token_usage = token_usage_var.get()
            if token_usage:
                span = trace.get_current_span()
                if span and span.is_recording():
                    for key in ("user_id", "project_id", "task_type", "model", "input_tokens", "output_tokens",
                                "total_tokens", "cost_usd", "latency_ms"):
                        val = token_usage.get(key)
                        if val is not None:
                            span.set_attribute(f"saramsa.genai.{key}", val)
        except Exception:
            pass


class SecurityLoggingMiddleware:
    """Log authentication attempts (login/register) with the client IP."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            path = scope.get("path", "")
            if path.endswith("/login/") or path.endswith("/register/"):
                logger.info(
                    "Authentication attempt",
                    extra={"method": scope.get("method"), "path": path, "client_ip": _client_ip(scope)},
                )
        await self.app(scope, receive, send)


def _client_ip(scope) -> str:
    forwarded = _header(scope, b"x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    client = scope.get("client")
    return client[0] if client else "unknown"


class PerformanceMonitoringMiddleware:
    """Log requests slower than 5 seconds."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        start = time.time()
        try:
            await self.app(scope, receive, send)
        finally:
            duration = time.time() - start
            if duration > 5.0:
                logger.warning(
                    "Slow request",
                    extra={"method": scope.get("method"), "path": scope.get("path"),
                           "duration_ms": round(duration * 1000, 1)},
                )


class SecurityHeadersMiddleware:
    """What Django's SecurityMiddleware + XFrameOptionsMiddleware did: HTTPS
    redirect (behind the Azure proxy, via X-Forwarded-Proto), HSTS, nosniff,
    referrer policy and X-Frame-Options."""

    def __init__(self, app, *, ssl_redirect: bool, hsts_seconds: int, production: bool):
        self.app = app
        self.ssl_redirect = ssl_redirect
        self.hsts_seconds = hsts_seconds
        self.production = production

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        proto = _header(scope, b"x-forwarded-proto") or scope.get("scheme", "http")
        secure = proto == "https"
        if self.ssl_redirect and not secure:
            host = _header(scope, b"host")
            query = scope.get("query_string", b"").decode("latin-1")
            location = f"https://{host}{scope.get('path', '/')}" + (f"?{query}" if query else "")
            await send({"type": "http.response.start", "status": 301,
                        "headers": [(b"location", location.encode("latin-1")), (b"content-length", b"0")]})
            await send({"type": "http.response.body", "body": b""})
            return

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {k.lower() for k, _ in headers}
                extra = [(b"x-frame-options", b"DENY")]
                if self.production:
                    extra += [(b"x-content-type-options", b"nosniff"),
                              (b"referrer-policy", b"strict-origin-when-cross-origin")]
                    if secure and self.hsts_seconds:
                        extra.append((b"strict-transport-security",
                                      f"max-age={self.hsts_seconds}; includeSubDomains; preload".encode()))
                headers += [(k, v) for k, v in extra if k not in present]
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_wrapper)
