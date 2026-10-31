"""Shared handling of Azure OpenAI rate limiting (HTTP 429).

A 429 means "slow down", not "the service is down". Before this module each
caller treated it like an outage: the per-comment classifier counted every 429
toward the circuit breaker, so a burst of 20 concurrent calls opened the
breaker within milliseconds and aborted a whole analysis, and the other callers
retried blindly (or once) without honouring ``Retry-After``.

``call_with_rate_limit_retry(fn)`` wraps ONE API call:

* every thread waits at a process-wide gate while a cool-down is active, so
  after a 429 the whole fan-out pauses together instead of stampeding;
* the wait honours Azure's ``retry-after-ms`` / ``retry-after`` headers, else
  exponential backoff with jitter (capped);
* only after ``LLM_RATE_LIMIT_MAX_RETRIES`` consecutive 429s (default 8) is the
  error re-raised, so callers' outage handling (circuit breaker, error
  messages) sees genuine, persistent failures only.
"""

from __future__ import annotations

import logging
import os
import random
import threading
import time
from typing import Callable, Optional, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")

MAX_RETRIES = int(os.getenv("LLM_RATE_LIMIT_MAX_RETRIES", "8"))
MAX_WAIT_S = float(os.getenv("LLM_RATE_LIMIT_MAX_WAIT_S", "60"))


def is_rate_limited(exc: BaseException) -> bool:
    try:
        from openai import RateLimitError

        if isinstance(exc, RateLimitError):
            return True
    except Exception:  # pragma: no cover - openai always installed
        pass
    if getattr(exc, "status_code", None) == 429:
        return True
    msg = str(exc).lower()
    return "429" in msg or "rate limit" in msg or "too many requests" in msg


def retry_after_seconds(exc: BaseException, attempt: int) -> float:
    headers = getattr(getattr(exc, "response", None), "headers", None) or {}
    try:
        if headers.get("retry-after-ms"):
            return min(MAX_WAIT_S, float(headers["retry-after-ms"]) / 1000.0)
        if headers.get("retry-after"):
            return min(MAX_WAIT_S, float(headers["retry-after"]))
    except (TypeError, ValueError):
        pass
    return min(MAX_WAIT_S, 2.0 ** min(attempt, 5))


class RateLimitGate:
    """Process-wide cool-down shared by every thread calling Azure OpenAI."""

    def __init__(self, clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep):
        self._lock = threading.Lock()
        self._until = 0.0
        self._clock = clock
        self._sleep = sleep

    def wait(self) -> None:
        while True:
            with self._lock:
                remaining = self._until - self._clock()
            if remaining <= 0:
                return
            # Jitter so released threads don't all fire on the same tick.
            self._sleep(remaining + random.uniform(0, 0.5))

    def cool_down(self, seconds: float) -> None:
        with self._lock:
            self._until = max(self._until, self._clock() + max(0.0, seconds))

    def reset(self) -> None:
        with self._lock:
            self._until = 0.0


gate = RateLimitGate()


def call_with_rate_limit_retry(fn: Callable[[], T], *, max_retries: Optional[int] = None,
                               gate_: Optional[RateLimitGate] = None) -> T:
    g = gate_ or gate
    limit = MAX_RETRIES if max_retries is None else max_retries
    attempt = 0
    while True:
        g.wait()
        try:
            return fn()
        except Exception as exc:
            if not is_rate_limited(exc) or attempt >= limit:
                raise
            wait = retry_after_seconds(exc, attempt)
            attempt += 1
            logger.info("Azure OpenAI rate limited; backing off",
                        extra={"wait_s": round(wait, 2), "attempt": attempt, "max_retries": limit})
            g.cool_down(wait)
