"""The opt-in deep LLM probe (GET /health/llm) and the guarantee that default readiness never
calls the model. Azure is scripted (``fake_azure``): a real SDK client over a mock transport."""

from __future__ import annotations

import pytest

from app.core.config import get_settings
from app.core.health import reset_llm_probe_cache
from app.infrastructure.llm.circuit_breaker import get_azure_openai_breaker
from app.infrastructure.llm.probe import PROBE_TASK_TYPE, probe
from app.infrastructure.tests.conftest import _reset_llm_state, chat_body, fake_azure, usage_records  # noqa: F401

TOKEN = "ops-probe-token"


@pytest.fixture(autouse=True)
def _probe_enabled(monkeypatch):
    monkeypatch.setattr(get_settings(), "health_llm_token", TOKEN)
    monkeypatch.setattr(get_settings(), "health_llm_cache_seconds", 60.0)
    reset_llm_probe_cache()
    yield
    reset_llm_probe_cache()


def _get(client, path="/health/llm", token: str | None = TOKEN):
    return client.get(path, headers={"X-Health-Token": token} if token is not None else {})


def test_default_readiness_never_calls_the_llm(client, fake_azure, usage_records):
    for path in ("/health/ready", "/api/v1/health/ready", "/health/live"):
        assert client.get(path).status_code == 200
    assert fake_azure.requests == []  # an unscripted request would have failed the test
    assert usage_records == []


def test_the_probe_does_not_exist_until_a_token_is_configured(client, fake_azure, monkeypatch):
    monkeypatch.setattr(get_settings(), "health_llm_token", "")
    assert _get(client).status_code == 404
    assert _get(client, "/api/v1/health/llm").status_code == 404
    assert fake_azure.requests == []


@pytest.mark.parametrize("token", [None, "", "wrong-token"])
def test_the_probe_needs_the_ops_token(client, fake_azure, token):
    assert _get(client, token=token).status_code == 401
    assert fake_azure.requests == []


def test_a_healthy_deployment_answers_once_and_the_answer_is_reused(client, fake_azure, usage_records):
    fake_azure.reply(200, chat_body("ok", prompt_tokens=20, completion_tokens=2, model="gpt-5-mini"))

    resp = _get(client)
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok" and body["llm"] == "up" and body["code"] == "ok"
    assert body["deployment"] == "gpt-5-mini"
    assert body["endpointHost"] == "azure-openai.invalid"
    assert body["tokens"] == 22 and body["cached"] is False
    assert "test-key" not in resp.text  # the key never leaves the process

    sent = fake_azure.request_json()
    assert sent["max_completion_tokens"] <= 256 and len(sent["messages"]) == 2
    assert [(r.task_type, r.success) for r in usage_records] == [(PROBE_TASK_TYPE, True)]

    again = _get(client, "/api/v1/health/llm")
    assert again.status_code == 200 and again.json()["cached"] is True
    assert len(fake_azure.requests) == 1  # no second model call inside the cache window


@pytest.mark.parametrize(
    ("status", "body", "code"),
    [
        (401, {"error": {"code": "401", "message": "Access denied due to invalid subscription key"}}, "unauthorized"),
        (404, {"error": {"code": "DeploymentNotFound", "message": "The API deployment for this resource does not exist."}}, "deployment_not_found"),
        (429, {"error": {"code": "429", "message": "Rate limit is exceeded."}}, "rate_limited"),
        (500, {"error": {"code": "InternalServerError", "message": "boom"}}, "upstream_error"),
    ],
)
def test_a_broken_deployment_is_reported_with_a_reason(client, fake_azure, usage_records, status, body, code):
    fake_azure.reply(status, body)

    resp = _get(client)
    assert resp.status_code == 503
    out = resp.json()
    assert out["llm"] == "down" and out["code"] == code and out["upstreamStatus"] == status
    assert len(fake_azure.requests) == 1  # no retries: a probe fails fast
    assert [(r.task_type, r.success) for r in usage_records] == [(PROBE_TASK_TYPE, False)]


def test_a_failing_probe_never_trips_the_shared_circuit_breaker(fake_azure):
    breaker = get_azure_openai_breaker()
    for _ in range(get_settings().llm_circuit_failure_threshold + 2):
        fake_azure.reply(500, {"error": {"message": "down"}})
        assert probe().ok is False
    assert breaker.allow()


def test_an_empty_answer_still_proves_the_deployment_works(fake_azure):
    fake_azure.reply(200, chat_body("", prompt_tokens=20, completion_tokens=256, reasoning_tokens=256))
    result = probe()
    assert result.ok and result.answered_text is False and "empty content" in result.message


def test_the_probe_reports_missing_configuration_without_calling_out(monkeypatch):
    from app.infrastructure.llm import client as llm_client

    monkeypatch.setattr(llm_client, "_client", None)
    monkeypatch.setattr(get_settings(), "azure_openai_api_key", "")
    result = probe()
    assert result.ok is False and result.code == "not_configured" and "AZURE_OPENAI_API_KEY" in result.message
