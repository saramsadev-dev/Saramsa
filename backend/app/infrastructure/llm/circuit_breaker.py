"""Thread-safe circuit breaker guarding Azure OpenAI.

After ``failure_threshold`` consecutive failures the breaker opens and rejects
calls immediately for ``reset_timeout`` seconds, so a fan-out of callers fails
fast during an outage instead of each waiting out its own timeout. After the
cool-down it goes half-open and lets one trial call through: success closes
it, failure re-opens it.

One breaker is shared by every caller in the process (``get_azure_openai_breaker``)
so a single outage trips it for all concurrent callers.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

from app.core.config import get_settings

logger = logging.getLogger(__name__)

CLOSED = "closed"
OPEN = "open"
HALF_OPEN = "half-open"


class CircuitBreaker:
    def __init__(
        self,
        name: str,
        *,
        failure_threshold: int = 5,
        reset_timeout: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.name = name
        self.failure_threshold = max(1, int(failure_threshold))
        self.reset_timeout = max(0.0, float(reset_timeout))
        self._clock = clock
        self._lock = threading.Lock()
        self._state = CLOSED
        self._consecutive_failures = 0
        self._opened_at = 0.0
        self._trial_in_flight = False

    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    def allow(self) -> bool:
        """Return True if a call may proceed now, advancing state as needed."""
        with self._lock:
            if self._state == CLOSED:
                return True
            if self._state == OPEN:
                if self._clock() - self._opened_at >= self.reset_timeout:
                    self._state = HALF_OPEN
                    self._trial_in_flight = True
                    logger.info("Circuit half-open; allowing trial call", extra={"circuit": self.name})
                    return True
                return False
            if not self._trial_in_flight:
                self._trial_in_flight = True
                return True
            return False

    def record_success(self) -> None:
        with self._lock:
            if self._state != CLOSED:
                logger.info("Circuit closed after success", extra={"circuit": self.name})
            self._state = CLOSED
            self._consecutive_failures = 0
            self._trial_in_flight = False

    def record_failure(self) -> None:
        with self._lock:
            self._consecutive_failures += 1
            self._trial_in_flight = False
            if self._state == HALF_OPEN or self._consecutive_failures >= self.failure_threshold:
                if self._state != OPEN:
                    logger.warning(
                        "Circuit opened after consecutive failures",
                        extra={"circuit": self.name, "consecutive_failures": self._consecutive_failures},
                    )
                self._state = OPEN
                self._opened_at = self._clock()

    def reset(self) -> None:
        """Force the breaker closed (manual recovery, test setup)."""
        with self._lock:
            self._state = CLOSED
            self._consecutive_failures = 0
            self._trial_in_flight = False


_breaker: CircuitBreaker | None = None
_breaker_lock = threading.Lock()


def get_azure_openai_breaker() -> CircuitBreaker:
    """The process-wide breaker shared by every Azure OpenAI call."""
    global _breaker
    if _breaker is None:
        with _breaker_lock:
            if _breaker is None:
                settings = get_settings()
                _breaker = CircuitBreaker(
                    "azure-openai",
                    failure_threshold=settings.llm_circuit_failure_threshold,
                    reset_timeout=settings.llm_circuit_reset_timeout,
                )
    return _breaker
