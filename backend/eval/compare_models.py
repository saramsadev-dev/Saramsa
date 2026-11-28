"""Model-swap harness: the benchmark once per Azure OpenAI deployment, then one comparison table.

    # 1. run: starts the API once per deployment (AZURE_OPENAI_DEPLOYMENT=<name>, inline jobs),
    #    runs eval/run_eval.py against it as results/<prefix>_<deployment>/, stops it.
    python eval/compare_models.py run --deployments gpt-5-mini,gpt-4.1-mini --prefix swap1 \
        --email owner@example.com --password ... [--datasets hotel_json_strings,nps_txt] \
        [--db postgresql://...] [--repeat 3] [--port 8010]

    #    or against APIs you already started, one per deployment:
    python eval/compare_models.py run --api gpt-5-mini=http://127.0.0.1:8002 --api gpt-4.1-mini=http://127.0.0.1:8003 ...

    # 2. compare (any tags, also older runs):
    python eval/compare_models.py table --tags swap1_gpt-5-mini,swap1_gpt-4.1-mini [--out comparison.md]

The table has the mean of each gate metric over the datasets every run has, aspect F1 and
sentiment accuracy per dataset, each run's quality-gate verdict against eval/baseline.json, and
then each run's full scorecard (``scoring.markdown``). Pass ``--db`` on ``run`` to get cost per
1k comments; a deployment with no price in app.infrastructure.llm.pricing is recorded at $0
(set LLM_PRICING_JSON for it).

Cost: each deployment costs about one full benchmark (~$3 on gpt-5-mini for all 10 datasets).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

EVAL = Path(__file__).resolve().parent
BACKEND = EVAL.parent
sys.path.insert(0, str(EVAL))
import gate  # noqa: E402
import scoring  # noqa: E402


def _safe(name: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in name)


def comparison_markdown(runs: dict[str, list[dict]], baseline: dict | None = None) -> str:
    """``runs``: label -> scores (scores.json rows). Pure function."""
    labels = list(runs)
    common = set.intersection(*(set(s["dataset"] for s in scores) for scores in runs.values())) if runs else set()
    lines = ["# Model comparison", "", f"Datasets in every run: {', '.join(sorted(common)) or '-'}", "",
             "## Mean over those datasets", "", "| Metric | " + " | ".join(labels) + " |",
             "|---|" + "---|" * len(labels)]
    means = {}
    for label, scores in runs.items():
        rows = [s for s in scores if s["dataset"] in common]
        means[label] = gate._mean_of(rows)
    for metric, meta in gate.METRICS.items():
        cells = [means[label].get(metric) for label in labels]
        if all(c is None for c in cells):
            continue
        present = [c for c in cells if c is not None]
        best = (max if meta["higher"] else min)(present) if present else None
        lines.append(f"| {meta['label']} | " + " | ".join(
            "-" if c is None else (f"**{c}**" if c == best and len(present) > 1 else str(c)) for c in cells) + " |")
    for metric, title in (("comment_aspect_f1", "Comment aspect F1"), ("comment_sentiment_accuracy", "Sentiment accuracy")):
        lines += ["", f"## {title} per dataset", "", "| Dataset | " + " | ".join(labels) + " |",
                  "|---|" + "---|" * len(labels)]
        names = sorted(set().union(*(set(s["dataset"] for s in scores) for scores in runs.values())))
        for name in names:
            cells = []
            for label in labels:
                s = next((s for s in runs[label] if s["dataset"] == name), None)
                cells.append("-" if s is None or s.get(metric) is None else str(s[metric]))
            lines.append(f"| {name} | " + " | ".join(cells) + " |")
    if baseline:
        lines += ["", "## Quality gate vs eval/baseline.json", ""]
        for label, scores in runs.items():
            result = gate.check(scores, baseline)
            verdict = "PASS" if not result["failures"] else f"FAIL ({len(result['failures'])})"
            lines.append(f"- **{label}**: {verdict}" + "".join(f"\n  - {f}" for f in result["failures"][:10]))
    for label, scores in runs.items():
        lines += ["", scoring.markdown(scores, label).replace("# Saramsa output quality", "## Scorecard", 1)]
    return "\n".join(lines) + "\n"


def _wait_healthy(base: str, proc: subprocess.Popen, timeout: float = 120) -> None:
    t0 = time.time()
    while time.time() - t0 < timeout:
        if proc.poll() is not None:
            raise RuntimeError(f"API exited with code {proc.returncode}")
        try:
            if httpx.get(f"{base}/health/live", timeout=2).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(1)
    raise RuntimeError(f"API at {base} did not become healthy in {timeout}s")


def _run_eval(tag: str, base: str, args) -> int:
    cmd = [sys.executable, str(EVAL / "run_eval.py"), "--tag", tag, "--base", base,
           "--email", args.email, "--password", args.password, "--repeat", str(args.repeat)]
    if args.datasets:
        cmd += ["--datasets", args.datasets]
    if args.db:
        cmd += ["--db", args.db]
    print(f"== {tag}: {' '.join(c if c != args.password else '***' for c in cmd)}", flush=True)
    return subprocess.call(cmd, cwd=BACKEND)


def run(args) -> int:
    tags = []
    if args.api:
        for spec in args.api:
            deployment, _, base = spec.partition("=")
            tag = f"{args.prefix}_{_safe(deployment)}"
            _run_eval(tag, base, args)
            tags.append(tag)
    else:
        for deployment in [d.strip() for d in args.deployments.split(",") if d.strip()]:
            tag = f"{args.prefix}_{_safe(deployment)}"
            base = f"http://127.0.0.1:{args.port}"
            env = {**os.environ, "AZURE_OPENAI_DEPLOYMENT": deployment, "JOB_RUNNER": "inline",
                   "RATE_LIMIT_ENABLED": "false"}
            proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(args.port)],
                                    cwd=BACKEND, env=env)
            try:
                _wait_healthy(base, proc)
                _run_eval(tag, base, args)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    proc.kill()
            tags.append(tag)
    return table(argparse.Namespace(tags=",".join(tags), out=args.out, baseline=args.baseline))


def table(args) -> int:
    runs = {}
    for tag in [t.strip() for t in args.tags.split(",") if t.strip()]:
        path = EVAL / "results" / tag / "scores.json"
        if not path.exists():
            print(f"missing {path}", file=sys.stderr)
            continue
        runs[tag] = gate.load_scores(path)
    if not runs:
        return 1
    baseline = json.loads(Path(args.baseline).read_text(encoding="utf-8")) if args.baseline else None
    md = comparison_markdown(runs, baseline)
    out = Path(args.out) if args.out else EVAL / "results" / f"comparison_{'_vs_'.join(runs)[:120]}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")
    print(md)
    print(f"wrote {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="benchmark each deployment, then compare")
    r.add_argument("--deployments", help="comma-separated Azure OpenAI deployment names (starts the API for each)")
    r.add_argument("--api", action="append", help="deployment=base_url of an API already running that deployment")
    r.add_argument("--prefix", required=True, help="results tag prefix: results/<prefix>_<deployment>/")
    r.add_argument("--email", required=True)
    r.add_argument("--password", required=True)
    r.add_argument("--datasets")
    r.add_argument("--db")
    r.add_argument("--repeat", type=int, default=1)
    r.add_argument("--port", type=int, default=8010)
    r.add_argument("--out")
    r.add_argument("--baseline", default=str(gate.DEFAULT_BASELINE))
    t = sub.add_parser("table", help="compare finished runs")
    t.add_argument("--tags", required=True, help="comma-separated results tags")
    t.add_argument("--out")
    t.add_argument("--baseline", default=str(gate.DEFAULT_BASELINE), help="'' to skip the gate verdicts")
    args = ap.parse_args(argv)
    if args.cmd == "run":
        if not (args.deployments or args.api):
            ap.error("give --deployments or --api")
        return run(args)
    return table(args)


if __name__ == "__main__":
    raise SystemExit(main())
