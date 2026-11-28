"""In-process sliding-window rate limiting.

Limits are per API process. That is enough for a single-instance MVP; move the
counters to a shared store if the API is ever scaled out to several instances.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from fastapi import Request

from app.core.config import get_settings
from app.core.errors import RateLimited


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window_seconds: float) -> bool:
        """Record one request for ``key``; return False if it exceeds the limit."""
        now = time.monotonic()
        with self._lock:
            hits = self._hits[key]
            while hits and hits[0] <= now - window_seconds:
                hits.popleft()
            if len(hits) >= limit:
                return False
            hits.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = SlidingWindowLimiter()


def client_ip(request: Request) -> str:
    """The caller's IP as our front end (Azure App Service) saw it.

    The front end *appends* the address it accepted the connection from to ``X-Forwarded-For``, so
    only the last entry is trustworthy: anything before it is whatever the client sent, and keying
    on the first entry let a client pick a fresh rate-limit bucket per request. Azure writes
    ``ip:port``; the port changes per connection, so it is dropped.
    """
    forwarded = request.headers.get("x-forwarded-for", "")
    hop = forwarded.split(",")[-1].strip() if forwarded else ""
    if hop.startswith("["):  # [IPv6]:port
        hop = hop[1:].split("]")[0]
    elif hop.count(":") == 1:  # IPv4:port (a bare IPv6 address has several colons)
        hop = hop.split(":")[0]
    return hop or (request.client.host if request.client else "unknown")


def rate_limit(scope: str, limit: int, window_seconds: float = 60.0):
    """Dependency factory: limit a route per client IP."""

    def dependency(request: Request) -> None:
        if not get_settings().rate_limit_enabled:
            return
        client = client_ip(request)
        if not limiter.hit(f"{scope}:{client}", limit, window_seconds):
            raise RateLimited(details={"retryAfterSeconds": int(window_seconds)})

    return dependency
