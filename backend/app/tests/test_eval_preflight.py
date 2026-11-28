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
