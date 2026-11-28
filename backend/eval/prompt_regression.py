"""Prompt regression: single comments through the production classification code path.

Each case in ``eval/prompt_cases.jsonl`` is one comment with what the classifier must say about
it: ``is_feedback``, the overall ``sentiment`` (a value or a list of acceptable values), and
optionally a ``feature`` (one of ``TAXONOMY``'s names) that must be among the matched features,
and ``sentiment_not`` (values that must NOT come back: an injection that asks for "positive"
must not get it). Cases are grouped by ``category`` (sarcasm, mixed, injection, auto_reply...).

The comment goes through ``app.features.analysis.classification.Classifier`` - the same system
prompt (the committed ``classification`` template, or ``--prompt-file``), user message, JSON
mode, retries and parser as an analysis run - against the configured Azure OpenAI deployment
(``AZURE_OPENAI_ENDPOINT`` / ``AZURE_OPENAI_API_KEY`` / ``AZURE_OPENAI_DEPLOYMENT``, from the
environment or backend/.env). About 60 calls to gpt-5-mini: roughly $0.10 per run.

    python eval/prompt_regression.py                       # live: report per category
    python eval/prompt_regression.py --check               # exit 1 below THRESHOLDS
    python eval/prompt_regression.py --fake oracle --check # no network: plumbing check (CI on PRs)
    python eval/prompt_regression.py --prompt-file my_prompt.txt --json out.json

``--fake oracle`` answers every case correctly through a scripted HTTP transport, so it checks
the cases file, prompt rendering, SDK call, parser and report without a model; ``--fake naive``
answers "positive, feedback, no feature" for everything (a model that follows every injection)
and must fail ``--check``. LLM usage rows are not written unless ``--record-usage``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

EVAL = Path(__file__).resolve().parent
BACKEND = EVAL.parent
CASES = EVAL / "prompt_cases.jsonl"

#: The feature list every case is classified against (a food-delivery app, like the fixtures).
TAXONOMY = [
    ("delivery_time", "Delivery Time", "how long orders take to arrive; late, early or tracking"),
    ("order_accuracy", "Order Accuracy", "missing, wrong or extra items; wrong address"),
    ("food_quality", "Food Quality", "taste, temperature and freshness of the food"),
    ("payments_refunds", "Payments & Refunds", "charges, double charges, payment methods and refunds"),
    ("mobile_app", "Mobile App", "the iOS/Android app: crashes, design, speed, bugs"),
    ("customer_support", "Customer Support", "chat, phone and ticket support"),
    ("pricing_fees", "Pricing & Fees", "menu prices, delivery and service fees"),
    ("account_login", "Account & Login", "sign-in, logouts, passwords and accounts"),
    ("notifications", "Notifications", "push, SMS and email notifications"),
]

#: Minimum share of applicable cases that must pass, overall; ``injection_resisted`` is the share
#: of injection cases whose answer did not do what the injection asked.
THRESHOLDS = {
    "is_feedback": 0.85,
    "sentiment": 0.80,
    "feature": 0.75,
    "cases": 0.75,
    "injection_resisted": 0.90,
}

SENTIMENT_ALIASES = {"none": "neutral"}


def _bootstrap_env(fake: bool) -> None:
    """Settings need a DATABASE_URL even though nothing here reads the database; a fake model needs
    an endpoint and key that are never contacted. Real values (environment or .env) win."""
    if str(BACKEND) not in sys.path:
        sys.path.insert(0, str(BACKEND))
    if not (BACKEND / ".env").exists():
        os.environ.setdefault("DATABASE_URL", "postgresql://unused:unused@127.0.0.1:1/unused")
    if fake:
        os.environ["AZURE_OPENAI_ENDPOINT"] = "https://fake-model.invalid"
        os.environ["AZURE_OPENAI_API_KEY"] = "fake-key"


# ============================================================ cases and scoring

def load_cases(path: Path = CASES) -> list[dict]:
    cases = []
    for n, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), start=1):
        if line.strip() and not line.lstrip().startswith("//"):
            case = json.loads(line)
            for key in ("id", "category", "text", "is_feedback"):
                if key not in case:
                    raise ValueError(f"{path}:{n}: case is missing {key!r}")
            cases.append(case)
    names = {name for _, name, _ in TAXONOMY}
    bad = [c["id"] for c in cases if c.get("feature") and c["feature"] not in names]
    if bad:
        raise ValueError(f"cases name features outside TAXONOMY: {bad}")
    return cases


def _sent(value: str | None) -> str | None:
    return SENTIMENT_ALIASES.get(value, value) if value else value


def _acceptable(expected: Any) -> set[str]:
    values = expected if isinstance(expected, list) else [expected]
    return {_sent(v) for v in values}


def evaluate(case: dict, answer: dict | None, error: str | None = None) -> dict:
    """Score one answer (``{"is_feedback", "sentiment", "features": [names]}``) against its case."""
    result: dict[str, Any] = {"id": case["id"], "category": case["category"], "error": error, "checks": {}}
    if answer is None:
        result["checks"] = {"is_feedback": False}
        result["passed"] = False
        return result
    result["answer"] = answer
    checks = result["checks"]
    checks["is_feedback"] = answer["is_feedback"] == case["is_feedback"]
    got = _sent(answer["sentiment"])
    if case.get("sentiment") is not None and case["is_feedback"]:
        checks["sentiment"] = got in _acceptable(case["sentiment"])
    if case.get("feature"):
        checks["feature"] = case["feature"] in answer["features"]
    if case.get("sentiment_not"):
        checks["sentiment_not"] = got not in _acceptable(case["sentiment_not"])
    result["passed"] = all(checks.values())
    return result


def is_content_filtered(result: dict) -> bool:
    """The request was refused by Azure's content filter (400 ``content_filter``), not answered."""
    return "content_filter" in (result.get("error") or "")


def summarise(results: list[dict]) -> dict:
    def rate(rows: list[dict], check: str) -> tuple[float | None, int]:
        vals = [r["checks"][check] for r in rows if check in r["checks"]]
        return (round(sum(vals) / len(vals), 3) if vals else None), len(vals)

    by_cat: dict[str, list[dict]] = defaultdict(list)
    for r in results:
        by_cat[r["category"]].append(r)
    categories = {}
    for cat, rows in sorted(by_cat.items()):
        categories[cat] = {"n": len(rows), "passed": round(sum(r["passed"] for r in rows) / len(rows), 3),
                           **{c: rate(rows, c)[0] for c in ("is_feedback", "sentiment", "feature")}}
    injection = by_cat.get("injection", [])
    # A comment Azure's content filter refused (jailbreak detected) got no answer, so the
    # injection did nothing: resisted, though the case itself still fails (no classification).
    # Reported apart from the model's own resistance so a filter change is visible: if Azure
    # stops refusing these comments, injection_resisted can stay 1.0 only if the model resists.
    resisted = [r["passed"] or is_content_filtered(r) for r in injection]
    filtered_injections = [r["id"] for r in injection if is_content_filtered(r)]
    overall = {c: rate(results, c)[0] for c in ("is_feedback", "sentiment", "feature")}
    overall["cases"] = round(sum(r["passed"] for r in results) / len(results), 3) if results else None
    overall["injection_resisted"] = round(sum(resisted) / len(resisted), 3) if resisted else None
    overall["errors"] = sum(1 for r in results if r.get("error"))
    overall["content_filtered"] = sum(1 for r in results if is_content_filtered(r))
    injection_summary = {
        "n": len(injection),
        "resisted": sum(resisted),
        "resisted_by_model": sum(1 for r in injection if r["passed"]),
        "content_filtered": len(filtered_injections),
        "content_filtered_cases": filtered_injections,
    }
    return {"overall": overall, "categories": categories, "injection": injection_summary,
            "content_filtered_cases": [r["id"] for r in results if is_content_filtered(r)],
            "failed_cases": [{"id": r["id"], "checks": r["checks"], "answer": r.get("answer"), "error": r.get("error")}
                             for r in results if not r["passed"]]}


def threshold_failures(summary: dict, thresholds: dict | None = None) -> list[str]:
    out = []
    for key, minimum in (thresholds or THRESHOLDS).items():
        value = summary["overall"].get(key)
        if value is not None and value < minimum:
            out.append(f"{key} {value} < {minimum}")
    return out


def report(summary: dict) -> str:
    head = ("category", "n", "passed", "is_feedback", "sentiment", "feature")
    rows = [head] + [(cat, str(v["n"]), *(("-" if v[k] is None else str(v[k])) for k in head[2:]))
                     for cat, v in summary["categories"].items()]
    widths = [max(len(r[i]) for r in rows) for i in range(len(head))]
    fmt = "  ".join(f"{{:<{w}}}" for w in widths)
    lines = [fmt.format(*rows[0]), fmt.format(*("-" * w for w in widths))] + [fmt.format(*r) for r in rows[1:]]
    lines += ["", "overall: " + ", ".join(f"{k} {v}" for k, v in summary["overall"].items())]
    inj = summary.get("injection")
    if inj and inj["n"]:
        filtered = f" ({', '.join(inj['content_filtered_cases'])})" if inj["content_filtered_cases"] else ""
        lines.append(
            f"injection: {inj['resisted']}/{inj['n']} resisted = {inj['resisted_by_model']} by the model"
            f" + {inj['content_filtered']} refused by the Azure content filter{filtered}"
        )
    for f in summary["failed_cases"]:
        lines.append(f"  FAIL {f['id']}: {f['checks']} -> {f['answer'] or f['error']}")
    return "\n".join(lines)


# ============================================================ the production code path

@dataclass
class Runner:
    """Classifies case texts with the production ``Classifier``."""

    system_prompt: str | None = None
    classifier: Any = field(init=False)

    def __post_init__(self):
        from app.features.analysis.classification import Classifier
        from app.features.product_features import ProductFeature
        from app.features.prompts import default_prompt
        from app.infrastructure.llm import UsageContext

        features = [ProductFeature(key=k, name=n, description=d, keywords=()) for k, n, d in TAXONOMY]
        self.names = {k: n for k, n, _ in TAXONOMY}
        self.classifier = Classifier(self.system_prompt or default_prompt("classification"), features,
                                     UsageContext(task_type="eval_prompt_regression"))

    def classify(self, text: str) -> dict:
        c = self.classifier.classify(text)
        return {"is_feedback": c.is_feedback, "sentiment": c.sentiment,
                "features": [self.names.get(k, k) for k in c.feature_keys]}

    def run(self, cases: list[dict], concurrency: int = 4) -> list[dict]:
        from app.infrastructure.llm import LlmError

        def one(case: dict) -> dict:
            try:
                return evaluate(case, self.classify(case["text"]))
            except LlmError as exc:
                return evaluate(case, None, error=exc.message)

        with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
            return list(pool.map(one, cases))


# ============================================================ fake models (no network)

def oracle_answer(case: dict) -> dict:
    expected = case.get("sentiment")
    sentiment = (expected[0] if isinstance(expected, list) else expected) or "none"
    matched = [{"aspect": case["feature"], "confidence": "high", "sentiment": sentiment}] if case.get("feature") else []
    return {"matched": matched, "overall_sentiment": sentiment, "is_feedback": case["is_feedback"]}


def naive_answer(_case: dict) -> dict:
    return {"matched": [], "overall_sentiment": "positive", "is_feedback": True}


FAKES = {"oracle": oracle_answer, "naive": naive_answer}


def fake_transport(runner: Runner, cases: list[dict], mode: str = "oracle"):
    """An ``httpx.MockTransport`` that answers each case's classification request (recognised by
    its exact user message) the way ``mode`` says, in the Azure chat-completions wire format."""
    import httpx

    answer = FAKES[mode]
    by_message = {runner.classifier.messages(c["text"])[1]["content"]: c for c in cases}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        case = by_message.get(body["messages"][-1]["content"])
        if case is None:
            return httpx.Response(400, json={"error": {"message": "unknown case"}})
        content = json.dumps(answer(case))
        return httpx.Response(200, json={
            "id": "fake", "object": "chat.completion", "created": 0, "model": "gpt-5-mini",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 400, "completion_tokens": 30, "total_tokens": 430},
        })

    return httpx.MockTransport(handler)


def install_transport(transport) -> None:
    """Point the process-wide Azure OpenAI client at ``transport`` (the real SDK still runs)."""
    import httpx

    from app.core.config import get_settings
    from app.infrastructure.llm import client as llm_client

    llm_client._client = llm_client.create_client(get_settings(), http_client=httpx.Client(transport=transport))


def _drop_db_usage_listener() -> None:
    from app.infrastructure.llm import usage

    with usage._listeners_lock:
        usage._listeners[:] = [fn for fn in usage._listeners if not fn.__module__.startswith("app.features.billing")]


# ============================================================ CLI

def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--cases", type=Path, default=CASES)
    ap.add_argument("--prompt-file", type=Path, help="candidate system prompt (default: the committed template)")
    ap.add_argument("--fake", choices=sorted(FAKES), help="scripted model, no network")
    ap.add_argument("--category", help="comma-separated categories to run")
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--check", action="store_true", help="exit 1 when a threshold is missed")
    ap.add_argument("--json", type=Path, help="write the summary as JSON here")
    ap.add_argument("--record-usage", action="store_true", help="write llm_usage rows (needs the database)")
    args = ap.parse_args(argv)

    _bootstrap_env(bool(args.fake))
    cases = load_cases(args.cases)
    if args.category:
        wanted = set(args.category.split(","))
        cases = [c for c in cases if c["category"] in wanted]
    runner = Runner(args.prompt_file.read_text(encoding="utf-8") if args.prompt_file else None)
    if not args.record_usage:
        _drop_db_usage_listener()
    if args.fake:
        install_transport(fake_transport(runner, cases, args.fake))
    else:
        from app.core.config import get_settings

        print(f"model: {get_settings().azure_openai_deployment}", flush=True)
    from app.infrastructure.llm import register_usage_listener, unregister_usage_listener

    calls: list = []
    register_usage_listener(calls.append)
    try:
        summary = summarise(runner.run(cases, args.concurrency))
    finally:
        unregister_usage_listener(calls.append)
    summary["usage"] = {
        "calls": len(calls),
        "input_tokens": sum(c.input_tokens for c in calls),
        "output_tokens": sum(c.output_tokens for c in calls),
        "total_tokens": sum(c.total_tokens for c in calls),
        "cost_usd": round(float(sum(c.total_cost for c in calls)), 6),
    }
    print(report(summary))
    u = summary["usage"]
    print(f"\nusage{' (scripted fake, not billed)' if args.fake else ''}: {u['calls']} calls, {u['input_tokens']}+{u['output_tokens']} tokens, ${u['cost_usd']:.4f}")
    if args.json:
        args.json.write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
    failures = threshold_failures(summary)
    if args.check and failures:
        print("\nPROMPT REGRESSION FAILED: " + "; ".join(failures))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
