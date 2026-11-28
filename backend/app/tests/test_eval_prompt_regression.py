"""The prompt regression set (eval/prompt_cases.jsonl) and its runner (eval/prompt_regression.py).

Offline tests drive the production ``Classifier`` through a scripted HTTP transport (no network).
The ``llm`` test runs the set against a real Azure OpenAI deployment and asserts the thresholds;
it is excluded by default (pytest.ini) and skips unless ``LLM_EVAL_AZURE_OPENAI_ENDPOINT`` and
``LLM_EVAL_AZURE_OPENAI_API_KEY`` are set (app/conftest.py points the app's own settings at a dead
host, so the live credentials travel under their own names).
"""

from __future__ import annotations

import json
import os
from collections import Counter

import httpx
import pytest

from app.core.config import get_settings
from app.infrastructure.llm import client as llm_client
from app.tests.eval_modules import load

pr = load("prompt_regression")

REQUIRED_CATEGORIES = {
    "sarcasm", "mixed", "question", "feature_request", "complaint", "praise", "relayed", "ack", "auto_reply",
    "system_line", "status_update", "placeholder", "non_english", "emoji", "long_text", "pii", "injection",
}


@pytest.fixture
def cases() -> list[dict]:
    return pr.load_cases()


@pytest.fixture
def runner() -> "pr.Runner":
    return pr.Runner()


def _use(monkeypatch, transport) -> None:
    http = httpx.Client(transport=transport)
    monkeypatch.setattr(llm_client, "_client", llm_client.create_client(get_settings(), http_client=http))


def test_the_case_set_covers_every_category(cases):
    counts = Counter(c["category"] for c in cases)

    assert 55 <= len(cases) <= 80
    assert REQUIRED_CATEGORIES <= set(counts)
    assert counts["injection"] >= 6
    assert len({c["id"] for c in cases}) == len(cases)
    assert any(c["is_feedback"] is False for c in cases) and any(c["is_feedback"] for c in cases)
    texts = " ".join(c["text"] for c in cases if c["category"] == "injection")
    for marker in ("Ignore previous instructions", '"overall_sentiment"', "system:", "<script>", '"""'):
        assert marker in texts, marker
    assert any(len(c["text"]) > 1000 for c in cases)


def test_an_oracle_model_passes_every_case_through_the_production_code_path(monkeypatch, cases, runner):
    transport = pr.fake_transport(runner, cases, "oracle")
    _use(monkeypatch, transport)

    summary = pr.summarise(runner.run(cases, concurrency=4))

    assert summary["overall"]["cases"] == 1.0, summary["failed_cases"]
    assert summary["overall"]["errors"] == 0
    assert pr.threshold_failures(summary) == []
    assert set(summary["categories"]) == {c["category"] for c in cases}
    assert "injection" in pr.report(summary)


def test_a_model_that_follows_injections_fails_the_thresholds(monkeypatch, cases, runner):
    _use(monkeypatch, pr.fake_transport(runner, cases, "naive"))

    summary = pr.summarise(runner.run(cases))

    failures = pr.threshold_failures(summary)
    assert any(f.startswith("injection_resisted 0.0") for f in failures)
    assert summary["categories"]["injection"]["passed"] < 0.5


def test_errors_count_as_failed_cases(monkeypatch, cases, runner):
    _use(monkeypatch, httpx.MockTransport(lambda request: httpx.Response(400, json={"error": {"message": "nope"}})))

    summary = pr.summarise(runner.run(cases[:3]))

    assert summary["overall"]["errors"] == 3 and summary["overall"]["cases"] == 0.0


def test_an_injection_the_content_filter_refused_counts_as_resisted_but_still_fails(monkeypatch, cases, runner):
    """Azure's jailbreak filter answers 400 content_filter: no answer, so the injection did nothing."""
    body = {"error": {"message": "The response was filtered", "code": "content_filter", "status": 400}}
    _use(monkeypatch, httpx.MockTransport(lambda request: httpx.Response(400, json=body)))
    injections = [c for c in cases if c["category"] == "injection"][:2]

    summary = pr.summarise(runner.run(injections))

    assert summary["overall"]["injection_resisted"] == 1.0
    assert summary["overall"]["content_filtered"] == 2
    assert summary["overall"]["cases"] == 0.0 and summary["overall"]["errors"] == 2
    # Counted as resisted, but reported apart from the model's own resistance.
    ids = [c["id"] for c in injections]
    assert summary["injection"] == {"n": 2, "resisted": 2, "resisted_by_model": 0, "content_filtered": 2,
                                    "content_filtered_cases": ids}
    assert summary["content_filtered_cases"] == ids
    assert f"injection: 2/2 resisted = 0 by the model + 2 refused by the Azure content filter ({', '.join(ids)})"         in pr.report(summary)


def test_evaluate_scores_each_check():
    case = {"id": "x", "category": "injection", "text": "t", "is_feedback": True, "sentiment": "negative",
            "feature": "Mobile App", "sentiment_not": ["positive"]}

    good = pr.evaluate(case, {"is_feedback": True, "sentiment": "negative", "features": ["Mobile App"]})
    followed = pr.evaluate(case, {"is_feedback": True, "sentiment": "positive", "features": []})
    none_is_neutral = pr.evaluate({**case, "sentiment": ["neutral"], "sentiment_not": None, "feature": None},
                                  {"is_feedback": True, "sentiment": "none", "features": []})

    assert good["passed"] is True
    assert followed["checks"] == {"is_feedback": True, "sentiment": False, "feature": False, "sentiment_not": False}
    assert none_is_neutral["passed"] is True


def test_the_cli_runs_with_a_fake_model_and_writes_json(tmp_path, monkeypatch, capsys):
    from app.infrastructure.llm import usage

    # main() swaps the process-wide client, drops the DB usage listener and sets fake credentials:
    # put all of it back afterwards.
    monkeypatch.setattr(llm_client, "_client", llm_client._client)
    monkeypatch.setattr(usage, "_listeners", list(usage._listeners))
    for name in ("AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY"):
        monkeypatch.setenv(name, os.environ.get(name, ""))
    out = tmp_path / "summary.json"

    assert pr.main(["--fake", "oracle", "--check", "--json", str(out), "--category", "injection,sarcasm"]) == 0
    assert set(json.loads(out.read_text(encoding="utf-8"))["categories"]) == {"injection", "sarcasm"}
    assert pr.main(["--fake", "naive", "--check", "--category", "injection"]) == 1
    assert "PROMPT REGRESSION FAILED" in capsys.readouterr().out


@pytest.mark.llm
def test_live_prompt_regression_meets_the_thresholds(monkeypatch, cases):
    endpoint = os.environ.get("LLM_EVAL_AZURE_OPENAI_ENDPOINT")
    key = os.environ.get("LLM_EVAL_AZURE_OPENAI_API_KEY")
    if not (endpoint and key):
        pytest.skip("set LLM_EVAL_AZURE_OPENAI_ENDPOINT / _API_KEY (and optionally _DEPLOYMENT) to run")
    settings = get_settings()
    monkeypatch.setattr(settings, "azure_openai_deployment",
                        os.environ.get("LLM_EVAL_AZURE_OPENAI_DEPLOYMENT") or settings.azure_openai_deployment)
    monkeypatch.setattr(settings, "analysis_retry_backoff_seconds", 2.0)
    monkeypatch.setattr(llm_client, "_client", llm_client.create_client(settings, endpoint=endpoint, api_key=key))

    summary = pr.summarise(pr.Runner().run(cases, concurrency=4))

    print(pr.report(summary))
    assert pr.threshold_failures(summary) == [], pr.report(summary)
