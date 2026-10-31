"""Rate limiting, ported from DRF's SimpleRateThrottle (same keys, rates and
sliding-window algorithm), backed by the shared cache (Redis).

Routes get the global defaults (``UserRateThrottle`` + ``AnonRateThrottle``)
unless they pass their own list to ``api_request(throttles=[...])``.
"""

from __future__ import annotations

import time
from typing import Optional, Sequence

from apis.config import settings

from .exceptions import Throttled

_DURATIONS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def _parse_rate(rate: Optional[str]):
    if rate is None:
        return None, None
    num, period = rate.split("/")
    return int(num), _DURATIONS[period[0]]


def _client_ident(request) -> str:
    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    remote_addr = request.META.get("REMOTE_ADDR")
    return "".join(xff.split()) if xff else (remote_addr or "")


class SimpleRateThrottle:
    scope: Optional[str] = None
    cache_format = "throttle_%(scope)s_%(ident)s"

    def __init__(self):
        self.rate = settings.DEFAULT_THROTTLE_RATES.get(self.scope) if self.scope else None
        self.num_requests, self.duration = _parse_rate(self.rate)
        self.history: list[float] = []
        self.now = 0.0

    def get_cache_key(self, request, view) -> Optional[str]:
        raise NotImplementedError

    def allow_request(self, request, view) -> bool:
        if self.rate is None:
            return True
        self.key = self.get_cache_key(request, view)
        if self.key is None:
            return True
        from apis.infrastructure.cache_service import get_cache_service

        cache = get_cache_service()
        self.history = cache.get(self.key, []) or []
        self.now = time.time()
        while self.history and self.history[-1] <= self.now - self.duration:
            self.history.pop()
        if len(self.history) >= self.num_requests:
            return False
        self.history.insert(0, self.now)
        cache.set(self.key, self.history, ttl=self.duration)
        return True

    def wait(self) -> Optional[float]:
        if self.history:
            remaining = self.duration - (self.now - self.history[-1])
        else:
            remaining = self.duration
        available = self.num_requests - len(self.history) + 1
        if available <= 0:
            return None
        return remaining / float(available)


class AnonRateThrottle(SimpleRateThrottle):
    scope = "anon"

    def get_cache_key(self, request, view):
        if request.user and request.user.is_authenticated:
            return None
        return self.cache_format % {"scope": self.scope, "ident": _client_ident(request)}


class UserRateThrottle(SimpleRateThrottle):
    scope = "user"

    def get_cache_key(self, request, view):
        if request.user and request.user.is_authenticated:
            ident = request.user.pk
        else:
            ident = _client_ident(request)
        return self.cache_format % {"scope": self.scope, "ident": ident}


class AnalysisRateThrottle(UserRateThrottle):
    """Tight limit on feedback analysis (LLM-heavy)."""
    scope = "analysis"


class UploadRateThrottle(UserRateThrottle):
    """Limit on file uploads."""
    scope = "upload"


class WorkItemGenerationThrottle(UserRateThrottle):
    """Limit on AI work-item generation."""
    scope = "work_items"


class LoginRateThrottle(AnonRateThrottle):
    """Per-IP throttle on the login endpoint (THROTTLE_RATE_LOGIN, default
    10/min), scoped separately from the global anon budget so credential
    stuffing can't share it with legitimate anonymous traffic."""
    scope = "login"


DEFAULT_THROTTLES = (UserRateThrottle, AnonRateThrottle)


def check_throttles(request, view, throttle_classes: Sequence[type]) -> None:
    if not settings.THROTTLING_ENABLED:
        return
    waits = []
    for throttle_class in throttle_classes:
        throttle = throttle_class()
        if not throttle.allow_request(request, view):
            waits.append(throttle.wait())
    if waits:
        valid = [w for w in waits if w is not None]
        raise Throttled(wait=max(valid) if valid else None)
