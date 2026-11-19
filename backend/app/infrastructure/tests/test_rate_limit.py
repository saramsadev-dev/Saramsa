"""429 handling: back off and retry instead of tripping the circuit breaker."""

from __future__ import annotations

import pytest

from app.infrastructure.llm import CircuitOpenError, LlmError, UsageContext, complete
from app.infrastructure.llm.circuit_breaker import CLOSED, OPEN, get_azure_openai_breaker
from app.infrastructure.llm.rate_limit import (
    RateLimitGate,
    call_with_rate_limit_retry,
    is_rate_limited,
    retry_after_seconds,
)

from .conftest import chat_body

CTX = UsageContext(task_type="test")


class _Resp:
    def __init__(self, headers):
        self.headers = headers


class _RateLimited(Exception):
    status_code = 429

    def __init__(self, headers=None):
        super().__init__("Error code: 429 - Too Many Requests")
        self.response = _Resp(headers or {})


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.slept = []

    def clock(self):
        return self.now

    def sleep(self, s):
        self.slept.append(s)
        self.now += s


def test_detects_rate_limit_errors():
    assert is_rate_limited(_RateLimited())
    assert is_rate_limited(Exception("Rate limit reached for requests"))
    assert not is_rate_limited(Exception("500 internal server error"))


def test_honours_retry_after_headers():
    assert retry_after_seconds(_RateLimited({"retry-after-ms": "1500"}), 0) == 1.5
    assert retry_after_seconds(_RateLimited({"retry-after": "7"}), 0) == 7.0
    assert retry_after_seconds(_RateLimited(), 3) == 8.0


def test_retries_through_429s_then_succeeds():
    fc = FakeClock()
    gate = RateLimitGate(clock=fc.clock, sleep=fc.sleep)
    calls = {"n": 0}

    def fn():
        calls["n"] += 1
        if calls["n"] < 4:
            raise _RateLimited({"retry-after": "2"})
        return "ok"

    assert call_with_rate_limit_retry(fn, gate_=gate) == "ok"
    assert calls["n"] == 4
    assert len(fc.slept) == 3 and all(s >= 2 for s in fc.slept)


def test_gives_up_after_max_retries():
    fc = FakeClock()
    gate = RateLimitGate(clock=fc.clock, sleep=fc.sleep)
    with pytest.raises(_RateLimited):
        call_with_rate_limit_retry(lambda: (_ for _ in ()).throw(_RateLimited()), max_retries=2, gate_=gate)


def test_other_errors_are_not_retried():
    calls = {"n": 0}

    def fn():
        calls["n"] += 1
        raise ValueError("bad request")

    with pytest.raises(ValueError):
        call_with_rate_limit_retry(fn, gate_=RateLimitGate(sleep=lambda s: None))
    assert calls["n"] == 1


def test_completion_waits_out_a_429_and_then_succeeds(fake_azure):
    fake_azure.reply(429, {"error": {"code": "429", "message": "Too Many Requests"}}, {"retry-after-ms": "20"})
    fake_azure.reply(200, chat_body("after the pause"))

    result = complete("hi", context=CTX)

    assert result.text == "after the pause"
    assert len(fake_azure.requests) == 2


def test_burst_of_429s_does_not_open_the_breaker(fake_azure):
    threshold = get_azure_openai_breaker().failure_threshold
    for _ in range(threshold + 1):
        fake_azure.reply(429, {"error": {"code": "429", "message": "Too Many Requests"}}, {"retry-after-ms": "1"})
    fake_azure.reply(200, chat_body("ok"))

    assert complete("hi", context=CTX).text == "ok"
    assert get_azure_openai_breaker().state == CLOSED


def test_persistent_server_errors_open_the_breaker_and_then_fail_fast(fake_azure):
    threshold = get_azure_openai_breaker().failure_threshold
    for _ in range(threshold):
        fake_azure.reply(500, {"error": {"code": "500", "message": "internal error"}})

    for _ in range(threshold):
        with pytest.raises(LlmError):
            complete("hi", context=CTX)

    assert get_azure_openai_breaker().state == OPEN
    with pytest.raises(CircuitOpenError):
        complete("hi", context=CTX)
    assert len(fake_azure.requests) == threshold
