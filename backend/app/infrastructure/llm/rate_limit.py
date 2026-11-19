"""Shared handling of Azure OpenAI rate limiting (HTTP 429).

A 429 means "slow down", not "the service is down", so it must not count
toward the circuit breaker. ``call_with_rate_limit_retry(fn)`` wraps one API
call:

* every thread waits at a process-wide gate while a cool-down is active, so
  after a 429 the whole fan-out pauses together instead of stampeding;
* the wait honours Azure's ``retry-after-ms`` / ``retry-after`` headers, else
  exponential backoff (capped at ``llm_rate_limit_max_wait_s``);
* only after ``llm_rate_limit_max_retries`` consecutive 429s is the error
  re-raised, so the breaker only ever sees genuine, persistent failures.
"""

from __future__ import annotations

import logging
import random
import threading
import time
from collections.abc import Callable
from typing import TypeVar

from openai import RateLimitError

from app.core.config import get_settings

logger = logging.getLogger(__name__)

T = TypeVar("T")


def is_rate_limited(exc: BaseException) -> bool:
    if isinstance(exc, RateLimitError) or getattr(exc, "status_code", None) == 429:
        return True
    msg = str(exc).lower()
    return "429" in msg or "rate limit" in msg or "too many requests" in msg


def retry_after_seconds(exc: BaseException, attempt: int) -> float:
    max_wait = get_settings().llm_rate_limit_max_wait_s
    headers = getattr(getattr(exc, "response", None), "headers", None) or {}
    try:
        if headers.get("retry-after-ms"):
            return min(max_wait, float(headers["retry-after-ms"]) / 1000.0)
        if headers.get("retry-after"):
            return min(max_wait, float(headers["retry-after"]))
    except (TypeError, ValueError):
        pass
    return min(max_wait, 2.0 ** min(attempt, 5))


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


def call_with_rate_limit_retry(
    fn: Callable[[], T], *, max_retries: int | None = None, gate_: RateLimitGate | None = None
) -> T:
    g = gate_ or gate
    limit = get_settings().llm_rate_limit_max_retries if max_retries is None else max_retries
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
            logger.info(
                "Azure OpenAI rate limited; backing off",
                extra={"wait_s": round(wait, 2), "attempt": attempt, "max_retries": limit},
            )
            g.cool_down(wait)
