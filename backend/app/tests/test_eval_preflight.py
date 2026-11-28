"""eval/preflight.py: the first step of every real-AI run, on a scripted Azure (no network)."""

from __future__ import annotations

import json

from app.infrastructure.tests.conftest import _reset_llm_state, chat_body, fake_azure  # noqa: F401
from app.tests.eval_modules import load

preflight = load("preflight")


def test_missing_settings_accept_the_legacy_names():
    assert preflight.missing_settings({}) == ["AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY", "AZURE_OPENAI_DEPLOYMENT"]
    legacy = {"AZURE_ENDPOINT_URL": "https://x", "AZURE_API_KEY": "k", "AZURE_DEPLOYMENT_NAME": "d"}
    assert preflight.missing_settings(legacy) == []


def test_fails_fast_naming_the_missing_settings(monkeypatch, tmp_path, capsys):
    for new, old in preflight.REQUIRED:
        monkeypatch.delenv(new, raising=False)
        monkeypatch.delenv(old, raising=False)
    out = tmp_path / "preflight.json"
    assert preflight.main(["--json", str(out)]) == 1
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["ok"] is False and report["direct"]["code"] == "not_configured"
    assert "AZURE_OPENAI_API_KEY" in capsys.readouterr().err


def test_a_working_deployment_passes_and_a_wrong_key_fails(fake_azure, tmp_path, capsys):
    # The test bootstrap sets endpoint, key and deployment (to a dead host the fake replaces).
    fake_azure.reply(200, chat_body("ok", prompt_tokens=25, completion_tokens=1))
    assert preflight.main([]) == 0
    assert "Azure OpenAI OK" in capsys.readouterr().out

    fake_azure.reply(401, {"error": {"code": "401", "message": "Access denied"}})
    out = tmp_path / "p.json"
    assert preflight.main(["--json", str(out)]) == 1
    assert json.loads(out.read_text(encoding="utf-8"))["direct"]["code"] == "unauthorized"
    assert "test-key" not in capsys.readouterr().err


class _Resp:
    def __init__(self, status: int, body=None, text: str = ""):
        self.status_code, self._body, self.text = status, body, text or json.dumps(body or {})

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


def _fake_get(monkeypatch, ready, llm=None):
    import httpx

    def get(url, headers=None, timeout=None):
        if url.endswith("/health/ready"):
            if isinstance(ready, Exception):
                raise ready
            return ready
        if isinstance(llm, Exception):
            raise llm
        return llm

    monkeypatch.setattr(httpx, "get", get)


def test_api_check_reports_each_deployed_api_state(monkeypatch):
    import httpx

    _fake_get(monkeypatch, httpx.ConnectError("refused"))
    assert preflight.api_check("http://api/", "t")["code"] == "api_unreachable"

    _fake_get(monkeypatch, _Resp(503, {"status": "down"}))
    assert preflight.api_check("http://api", "t")["code"] == "api_not_ready"

    _fake_get(monkeypatch, _Resp(200, {}))
    assert preflight.api_check("http://api", None) | {} == {"api": "http://api", "ready_status": 200, "ok": True,
        "code": "llm_probe_skipped", "message": "no --health-token: the deployed API's LLM probe was not called"}

    _fake_get(monkeypatch, _Resp(200, {}), httpx.ReadTimeout("slow"))
    assert preflight.api_check("http://api", "t")["code"] == "api_unreachable"

    _fake_get(monkeypatch, _Resp(200, {}), _Resp(404))
    r = preflight.api_check("http://api", "t")
    assert r["ok"] is True and r["code"] == "llm_probe_disabled"

    _fake_get(monkeypatch, _Resp(200, {}), _Resp(401))
    assert preflight.api_check("http://api", "t")["code"] == "health_token_rejected"

    _fake_get(monkeypatch, _Resp(200, {}), _Resp(200, {"code": "ok", "message": "fine", "deployment": "d", "latencyMs": 9}))
    r = preflight.api_check("http://api", "t")
    assert r["ok"] is True and r["deployment"] == "d" and r["latency_ms"] == 9

    _fake_get(monkeypatch, _Resp(200, {}), _Resp(502, None, "bad gateway"))
    r = preflight.api_check("http://api", "t")
    assert r["ok"] is False and r["code"] == "502" and r["message"] == "bad gateway"


def test_api_only_preflight_passes_with_the_probe_disabled_and_fails_when_not_ready(monkeypatch, tmp_path, capsys):
    _fake_get(monkeypatch, _Resp(200, {}), _Resp(404))
    assert preflight.main(["--skip-direct", "--api", "http://api", "--health-token", "t"]) == 0
    assert "llm_probe_disabled" in capsys.readouterr().out

    _fake_get(monkeypatch, _Resp(503, {}))
    out = tmp_path / "p.json"
    assert preflight.main(["--skip-direct", "--api", "http://api", "--json", str(out)]) == 1
    assert json.loads(out.read_text(encoding="utf-8"))["api"]["code"] == "api_not_ready"
