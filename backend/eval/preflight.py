"""Preflight: prove the Azure OpenAI endpoint, key and deployment answer before a real-AI run.

The first step of every real-AI job (prompt regression, benchmark, per-format integration,
browser smoke). One tiny completion through the production adapter
(``app.infrastructure.llm.probe``, ~30 tokens, well under $0.001), then exit 0, or exit 1 with a
message naming the setting that is most likely wrong - instead of a 40-minute benchmark that
fails comment by comment.

Settings come from the environment (or backend/.env), under the names the app reads:
``AZURE_OPENAI_ENDPOINT`` / ``AZURE_OPENAI_API_KEY`` / ``AZURE_OPENAI_DEPLOYMENT`` /
``AZURE_OPENAI_API_VERSION`` (the legacy ``AZURE_ENDPOINT_URL`` / ``AZURE_API_KEY`` /
``AZURE_DEPLOYMENT_NAME`` / ``AZURE_API_VERSION`` work too). The key is never printed.

    python eval/preflight.py                                  # direct Azure check
    python eval/preflight.py --json preflight.json            # also write the result
    python eval/preflight.py --api https://staging-api.example.com --health-token "$HEALTH_LLM_TOKEN"
        # additionally ask a deployed API (GET /health/llm) whether *its* model settings work;
        # without --health-token (or when the API has the probe disabled) that part is skipped
        # with a notice. ``--api`` alone also checks /health/ready answers.
    python eval/preflight.py --skip-direct --api ...          # only the deployed API's view

In GitHub Actions the failure is also written as an ``::error::`` annotation.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

EVAL = Path(__file__).resolve().parent
BACKEND = EVAL.parent

REQUIRED = (
    ("AZURE_OPENAI_ENDPOINT", "AZURE_ENDPOINT_URL"),
    ("AZURE_OPENAI_API_KEY", "AZURE_API_KEY"),
    ("AZURE_OPENAI_DEPLOYMENT", "AZURE_DEPLOYMENT_NAME"),
)


def _gh(level: str, message: str) -> None:
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::{level}::{message}")


def _bootstrap_env() -> None:
    """Settings need a DATABASE_URL although nothing here reads the database."""
    if str(BACKEND) not in sys.path:
        sys.path.insert(0, str(BACKEND))
    if not (BACKEND / ".env").exists():
        os.environ.setdefault("DATABASE_URL", "postgresql://unused:unused@127.0.0.1:1/unused")
    os.environ.setdefault("LLM_PROVIDER", "azure")


def missing_settings(env: dict[str, str] | None = None) -> list[str]:
    env = dict(os.environ) if env is None else env
    return [new for new, old in REQUIRED if not (env.get(new) or env.get(old))]


def direct_check() -> dict[str, Any]:
    _bootstrap_env()
    from app.infrastructure.llm import usage
    from app.infrastructure.llm.probe import probe

    # No database here: do not let the billing listener try to write llm_usage.
    with usage._listeners_lock:
        saved = list(usage._listeners)
        usage._listeners[:] = [fn for fn in saved if not fn.__module__.startswith("app.features.billing")]
    try:
        return probe(timeout=30.0).as_dict()
    finally:
        with usage._listeners_lock:
            usage._listeners[:] = saved


def api_check(base: str, token: str | None, timeout: float = 30.0) -> dict[str, Any]:
    import httpx

    base = base.rstrip("/")
    out: dict[str, Any] = {"api": base}
    try:
        ready = httpx.get(f"{base}/health/ready", timeout=timeout)
        out["ready_status"] = ready.status_code
    except httpx.HTTPError as exc:
        return {**out, "ok": False, "code": "api_unreachable", "message": f"{base}/health/ready: {type(exc).__name__}: {exc}"}
    if ready.status_code != 200:
        return {**out, "ok": False, "code": "api_not_ready", "message": f"{base}/health/ready answered {ready.status_code}: {ready.text[:200]}"}
    if not token:
        return {**out, "ok": True, "code": "llm_probe_skipped", "message": "no --health-token: the deployed API's LLM probe was not called"}
    try:
        resp = httpx.get(f"{base}/health/llm", headers={"X-Health-Token": token}, timeout=timeout + 30)
    except httpx.HTTPError as exc:
        return {**out, "ok": False, "code": "api_unreachable", "message": f"{base}/health/llm: {type(exc).__name__}: {exc}"}
    if resp.status_code == 404:
        return {**out, "ok": True, "code": "llm_probe_disabled",
                "message": "the API has no /health/llm (HEALTH_LLM_TOKEN unset, or an older build): skipped"}
    if resp.status_code == 401:
        return {**out, "ok": False, "code": "health_token_rejected", "message": "the API rejected X-Health-Token; check HEALTH_LLM_TOKEN"}
    try:
        body = resp.json()
    except ValueError:
        body = {"message": resp.text[:200]}
    return {**out, "ok": resp.status_code == 200, "code": body.get("code", str(resp.status_code)),
            "message": body.get("message", ""), "deployment": body.get("deployment"), "latency_ms": body.get("latencyMs")}


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--api", help="also check a deployed API (its /health/ready and, with --health-token, /health/llm)")
    ap.add_argument("--health-token", default=os.environ.get("HEALTH_LLM_TOKEN") or None)
    ap.add_argument("--skip-direct", action="store_true", help="do not call Azure from here (only --api)")
    ap.add_argument("--json", help="write the result to this file")
    args = ap.parse_args(argv)

    report: dict[str, Any] = {"ok": True}
    failures: list[str] = []
    if not args.skip_direct:
        missing = missing_settings()
        if missing:
            report["direct"] = {"ok": False, "code": "not_configured", "message": f"not set: {', '.join(missing)}"}
        else:
            report["direct"] = direct_check()
        d = report["direct"]
        if d["ok"]:
            print(f"preflight: Azure OpenAI OK - deployment {d['deployment']!r} (model {d['model']}) "
                  f"answered in {d['latency_ms']} ms ({d['input_tokens']}+{d['output_tokens']} tokens, ${d['cost_usd']:.6f})")
        else:
            failures.append(f"Azure OpenAI preflight failed [{d['code']}]: {d['message']}")
    if args.api:
        report["api"] = a = api_check(args.api, args.health_token)
        print(f"preflight: API {a['api']}: {a['code']} - {a.get('message', '')}")
        if not a["ok"]:
            failures.append(f"API preflight failed [{a['code']}]: {a['message']}")
        elif a["code"] in ("llm_probe_disabled", "llm_probe_skipped"):
            _gh("notice", f"preflight: {a['message']}")

    report["ok"] = not failures
    report["failures"] = failures
    if args.json:
        Path(args.json).write_text(json.dumps(report, indent=1), encoding="utf-8")
    for failure in failures:
        print(f"preflight: {failure}", file=sys.stderr)
        _gh("error", failure)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
