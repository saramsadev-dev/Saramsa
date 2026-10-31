"""429 handling: back off and retry instead of tripping the circuit breaker."""

import pytest

from aiCore.services import rate_limit
from aiCore.services.rate_limit import RateLimitGate, call_with_rate_limit_retry, is_rate_limited, retry_after_seconds


class _Resp:
    def __init__(self, headers):
        self.headers = headers


class _RateLimited(Exception):
    status_code = 429

    def __init__(self, headers=None):
        super().__init__("Error code: 429 - Too Many Requests")
        self.response = _Resp(headers or {})


class _FakeClock:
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
    fc = _FakeClock()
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
    fc = _FakeClock()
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


def test_classifier_does_not_open_breaker_on_429_burst(monkeypatch):
    """A burst of 429s used to count as breaker failures and abort the analysis."""
    from aiCore.services.circuit_breaker import azure_openai_breaker
    from aiCore.services.llm_aspect_service import LLMAspectService

    azure_openai_breaker.reset()
    rate_limit.gate.reset()
    monkeypatch.setattr(rate_limit.time, "sleep", lambda s: None)
    monkeypatch.setattr(rate_limit, "retry_after_seconds", lambda exc, attempt: 0.0)
    state = {"n": 0}

    class _Msg:
        content = '{"matched": [{"aspect": "Billing", "confidence": "high", "sentiment": "negative"}], "overall_sentiment": "negative"}'

    class _Choice:
        message = _Msg()

    class _Completion:
        choices = [_Choice()]
        usage = None

    class _Completions:
        def create(self, **kwargs):
            state["n"] += 1
            if state["n"] <= 7:  # more than the breaker's 5-failure threshold
                raise _RateLimited()
            return _Completion()

    class _Chat:
        completions = _Completions()

    class _Client:
        chat = _Chat()

        def with_options(self, **kwargs):
            return self

    svc = LLMAspectService.__new__(LLMAspectService)
    svc.max_aspects, svc.max_retries, svc.request_timeout = 3, 2, 10
    svc.reasoning_effort, svc.deployment, svc.max_tokens = "", "gpt", 100
    result = svc._classify_one(_Client(), 0, "billing is broken", ["Billing"], {"billing": "Billing"})
    assert result["matched_aspects"] == ["Billing"]
    assert azure_openai_breaker.state == "closed"
