"""Circuit breaker state machine: closed → open → half-open → closed/open."""

from __future__ import annotations

from app.infrastructure.llm.circuit_breaker import CLOSED, HALF_OPEN, OPEN, CircuitBreaker


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def advance(self, dt):
        self.t += dt


def test_starts_closed_and_allows():
    cb = CircuitBreaker("t", failure_threshold=3)
    assert cb.state == CLOSED
    assert cb.allow()


def test_opens_after_threshold_consecutive_failures():
    cb = CircuitBreaker("t", failure_threshold=3, reset_timeout=30)
    cb.record_failure()
    cb.record_failure()
    assert cb.state == CLOSED
    cb.record_failure()
    assert cb.state == OPEN


def test_open_rejects_calls_before_timeout():
    clock = FakeClock()
    cb = CircuitBreaker("t", failure_threshold=1, reset_timeout=30, clock=clock)
    cb.record_failure()
    assert not cb.allow()
    clock.advance(29)
    assert not cb.allow()


def test_half_open_after_reset_timeout_allows_one_trial():
    clock = FakeClock()
    cb = CircuitBreaker("t", failure_threshold=1, reset_timeout=30, clock=clock)
    cb.record_failure()
    clock.advance(30)
    assert cb.allow()
    assert cb.state == HALF_OPEN
    assert not cb.allow()


def test_half_open_success_closes():
    clock = FakeClock()
    cb = CircuitBreaker("t", failure_threshold=1, reset_timeout=30, clock=clock)
    cb.record_failure()
    clock.advance(30)
    cb.allow()
    cb.record_success()
    assert cb.state == CLOSED
    assert cb.allow()


def test_half_open_failure_reopens_and_restarts_cooldown():
    clock = FakeClock()
    cb = CircuitBreaker("t", failure_threshold=1, reset_timeout=30, clock=clock)
    cb.record_failure()
    clock.advance(30)
    cb.allow()
    cb.record_failure()
    assert cb.state == OPEN
    assert not cb.allow()


def test_success_resets_failure_count():
    cb = CircuitBreaker("t", failure_threshold=3)
    cb.record_failure()
    cb.record_failure()
    cb.record_success()
    cb.record_failure()
    cb.record_failure()
    assert cb.state == CLOSED


def test_reset_forces_closed():
    cb = CircuitBreaker("t", failure_threshold=1)
    cb.record_failure()
    cb.reset()
    assert cb.state == CLOSED
    assert cb.allow()
