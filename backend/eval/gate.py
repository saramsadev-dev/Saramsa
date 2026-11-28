"""Quality gate for the labelled benchmark: a run's scores against the committed baseline.

    python eval/gate.py check eval/results/<tag>/scores.json            # exit 1 on regression
    python eval/gate.py check eval/results/<tag>/scores.json --require-all
    python eval/gate.py build --run <results dir> [--override app_reviews_csv=<results dir>] \
        [--variance <results dir>/variance.json] --out eval/baseline.json

``check`` compares every dataset in the run that the baseline knows (a nightly subset is fine)
metric by metric, and the mean of those datasets against the mean of the same datasets in the
baseline. A metric regresses when it is worse than the baseline by more than its tolerance:

    allowed = max(abs, rel * |baseline|)        (from ``tolerances`` in baseline.json)

Tolerances come from run-to-run variance we observed on the same code and model (see
``eval/README.md``): per-comment aspect F1 moved by up to ~0.08 on one dataset between two
runs, so a single dataset may move 0.10 before the gate fails, while the mean over datasets,
which averages that noise out, may only move 0.04.

When the baseline (or ``--bands``) holds a variance band for a dataset (``run_eval.py --repeat``),
the band widens the allowance: a value inside [band min, band max] never regresses, and the
tolerance applies beyond the band's worse edge at half width.

Independent of tolerances, ``catastrophic`` rules catch collapses such as aspect F1 0.85 -> 0.02
(a wrong taxonomy column), a dataset that did not finish, or work items flooding Critical.

Pure standard library, so CI can run it without the app's dependencies.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from statistics import mean
from typing import Any

EVAL = Path(__file__).resolve().parent
DEFAULT_BASELINE = EVAL / "baseline.json"

#: The metrics the gate watches. ``higher``: bigger is better.
METRICS: dict[str, dict[str, Any]] = {
    "comment_aspect_f1": {"higher": True, "label": "Comment aspect F1"},
    "comment_sentiment_accuracy": {"higher": True, "label": "Comment sentiment acc."},
    "noise_units_processed": {"higher": False, "label": "Noise lines analysed"},
    "overall_abs_error_pp": {"higher": False, "label": "Overall % error (pp)"},
    "wi_top3_pain_recall": {"higher": True, "label": "WI cover top-3 pains"},
    "failed_units": {"higher": False, "label": "Failed comments"},
    "wi_critical_share": {"higher": False, "label": "WI Critical share"},
    "llm_cost_per_1k_comments": {"higher": False, "label": "LLM $ / 1k comments"},
}

#: Default tolerances, written into a newly built baseline (the baseline's own copy wins).
DEFAULT_TOLERANCES: dict[str, dict[str, dict[str, float]]] = {
    "comment_aspect_f1": {"dataset": {"abs": 0.10}, "mean": {"abs": 0.04}},
    "comment_sentiment_accuracy": {"dataset": {"abs": 0.05}, "mean": {"abs": 0.02}},
    "noise_units_processed": {"dataset": {"abs": 8, "rel": 1.0}, "mean": {"abs": 4, "rel": 0.75}},
    "overall_abs_error_pp": {"dataset": {"abs": 6.0}, "mean": {"abs": 3.0}},
    "wi_top3_pain_recall": {"dataset": {"abs": 0.34}, "mean": {"abs": 0.10}},
    "failed_units": {"dataset": {"abs": 3}, "mean": {"abs": 1}},
    "wi_critical_share": {"dataset": {"abs": 0.10}, "mean": {"abs": 0.05}},
    "llm_cost_per_1k_comments": {"dataset": {"rel": 0.25}, "mean": {"rel": 0.20}},
}

DEFAULT_CATASTROPHIC: dict[str, Any] = {
    # metric: [value below which it collapsed, baseline at or above which the rule applies]
    "floors": {
        "comment_aspect_f1": [0.5, 0.75],
        "comment_sentiment_accuracy": [0.8, 0.9],
        "wi_top3_pain_recall": [0.34, 0.99],
    },
    # metric: value above which it collapsed, whatever the baseline
    "ceilings": {"wi_critical_share": 0.4},
    "finished_statuses": ["completed", "partial"],
}


# ============================================================ derived metrics

def derive(score: dict, raw: dict | None = None) -> dict:
    """Fill the metrics older scorers didn't write: Critical share (from the raw work items) and
    LLM cost per 1,000 processed comments (from the run's ``llm_usage``, when it was recorded)."""
    s = dict(score)
    if s.get("wi_critical_share") is None and raw and raw.get("work_items"):
        wis = raw["work_items"]
        crit = sum(1 for w in wis if str(w.get("priority") or "").lower() == "critical")
        s["wi_critical_share"] = round(crit / len(wis), 3)
    if s.get("llm_cost_per_1k_comments") is None:
        usage = s.get("llm_usage") or (raw or {}).get("llm_usage") or {}
        cost, units = usage.get("llm_cost"), s.get("processed_units") or s.get("reference_feedback")
        if cost is not None and units:
            s["llm_cost_per_1k_comments"] = round(float(cost) / units * 1000, 4)
    return s


def load_scores(path: Path) -> list[dict]:
    """A run's scores.json, with derived metrics filled from the ``<dataset>.raw.json`` beside it."""
    scores = json.loads(Path(path).read_text(encoding="utf-8"))
    out = []
    for s in scores:
        raw_path = Path(path).parent / f"{s['dataset']}.raw.json"
        raw = json.loads(raw_path.read_text(encoding="utf-8")) if raw_path.exists() else None
        out.append(derive(s, raw))
    return out


def _metrics_of(score: dict) -> dict:
    return {m: score.get(m) for m in METRICS if isinstance(score.get(m), (int, float))}


def _mean_of(rows: list[dict]) -> dict:
    out = {}
    for m in METRICS:
        vals = [r[m] for r in rows if isinstance(r.get(m), (int, float))]
        if vals:
            out[m] = round(mean(vals), 4)
    return out


# ============================================================ baseline

def build_baseline(scores: list[dict], *, source: dict, bands: dict | None = None,
                   tolerances: dict | None = None, catastrophic: dict | None = None) -> dict:
    datasets = {}
    for s in scores:
        entry: dict[str, Any] = _metrics_of(s)
        entry["final_status"] = s.get("final_status")
        entry["work_items"] = s.get("work_items")
        if bands and s["dataset"] in bands:
            entry["bands"] = {m: b for m, b in bands[s["dataset"]].items() if m in METRICS}
        datasets[s["dataset"]] = entry
    return {
        "source": source,
        "tolerances": tolerances or DEFAULT_TOLERANCES,
        "catastrophic": catastrophic or DEFAULT_CATASTROPHIC,
        "datasets": datasets,
        "mean": _mean_of(list(datasets.values())),
    }


# ============================================================ checking

def allowed_delta(tol: dict, baseline: float) -> float:
    return max(float(tol.get("abs", 0)), float(tol.get("rel", 0)) * abs(baseline))


def judge(metric: str, value: float, base: float, tol: dict, band: dict | None = None) -> tuple[bool, float]:
    """``(regressed, limit)``: the worst value still accepted, and whether ``value`` is past it."""
    higher = METRICS[metric]["higher"]
    delta = allowed_delta(tol, base)
    if band and band.get("min") is not None and band.get("max") is not None:
        edge = band["min"] if higher else band["max"]
        worse_edge = min(edge, base) if higher else max(edge, base)
        limit = worse_edge - delta / 2 if higher else worse_edge + delta / 2
        limit = min(limit, base - delta) if higher else max(limit, base + delta)
    else:
        limit = base - delta if higher else base + delta
    regressed = value < limit if higher else value > limit
    return regressed, round(limit, 4)


def check(scores: list[dict], baseline: dict, *, bands: dict | None = None, require_all: bool = False) -> dict:
    """Compare run scores with the baseline. Returns ``{"rows", "failures", "warnings"}``; each row
    is ``(scope, metric, baseline, value, limit, status)``."""
    tols = baseline.get("tolerances") or DEFAULT_TOLERANCES
    cat = baseline.get("catastrophic") or DEFAULT_CATASTROPHIC
    base_ds = baseline["datasets"]
    rows: list[tuple] = []
    failures: list[str] = []
    warnings: list[str] = []
    by_name = {s["dataset"]: s for s in scores}

    for name in base_ds:
        if name not in by_name:
            (failures if require_all else warnings).append(f"{name}: not in this run")

    compared_run, compared_base = [], []
    for name, s in by_name.items():
        b = base_ds.get(name)
        if b is None:
            warnings.append(f"{name}: not in the baseline (not gated)")
            continue
        # -- catastrophic: the run itself
        if s.get("ok") is False or (s.get("final_status") not in cat["finished_statuses"]):
            failures.append(f"{name}: CATASTROPHIC run did not finish (status {s.get('final_status')}, "
                            f"error {str(s.get('error'))[:200]})")
            rows.append((name, "final_status", b.get("final_status"), s.get("final_status"), "-", "COLLAPSE"))
            continue
        if b.get("work_items") and not s.get("work_items"):
            failures.append(f"{name}: CATASTROPHIC no work items (baseline {b['work_items']})")
        compared_run.append(s)
        compared_base.append(b)
        ds_bands = ((bands or {}).get(name)) or b.get("bands") or {}
        for metric in METRICS:
            base, value = b.get(metric), s.get(metric)
            if not isinstance(base, (int, float)):
                continue
            if not isinstance(value, (int, float)):
                if metric != "llm_cost_per_1k_comments":  # cost is only there when --db was given
                    warnings.append(f"{name}: {metric} missing from the run")
                continue
            regressed, limit = judge(metric, value, base, tols[metric]["dataset"], ds_bands.get(metric))
            status = "REGRESSED" if regressed else "ok"
            floor = cat.get("floors", {}).get(metric)
            if floor and base >= floor[1] and value < floor[0]:
                status = "COLLAPSE"
                failures.append(f"{name}: CATASTROPHIC {metric} {value} < {floor[0]} (baseline {base})")
            ceiling = cat.get("ceilings", {}).get(metric)
            if ceiling is not None and value > ceiling:
                status = "COLLAPSE"
                failures.append(f"{name}: CATASTROPHIC {metric} {value} > {ceiling}")
            if status == "REGRESSED":
                failures.append(f"{name}: {metric} {value} worse than limit {limit} (baseline {base})")
            rows.append((name, metric, base, value, limit, status))

    # -- mean over the datasets both sides have
    run_mean, base_mean = _mean_of(compared_run), _mean_of(compared_base)
    for metric, base in base_mean.items():
        value = run_mean.get(metric)
        if value is None:
            continue
        # A mean is only comparable over the same datasets: skip when some lacked the metric.
        if sum(1 for r in compared_run if isinstance(r.get(metric), (int, float))) != \
                sum(1 for r in compared_base if isinstance(r.get(metric), (int, float))):
            continue
        regressed, limit = judge(metric, value, base, tols[metric]["mean"])
        if regressed:
            failures.append(f"MEAN: {metric} {value} worse than limit {limit} (baseline {base})")
        rows.append(("MEAN", metric, base, value, limit, "REGRESSED" if regressed else "ok"))
    return {"rows": rows, "failures": failures, "warnings": warnings, "datasets": len(compared_run)}


def table(result: dict) -> str:
    head = ("Scope", "Metric", "Baseline", "Run", "Limit", "Status")
    rows = [head] + [tuple("" if v is None else str(v) for v in r) for r in result["rows"]]
    widths = [max(len(r[i]) for r in rows) for i in range(len(head))]
    fmt = "  ".join(f"{{:<{w}}}" for w in widths)
    lines = [fmt.format(*rows[0]), fmt.format(*("-" * w for w in widths))]
    lines += [fmt.format(*r) for r in rows[1:]]
    return "\n".join(lines)


def markdown_table(result: dict) -> str:
    lines = ["| Scope | Metric | Baseline | Run | Limit | Status |", "|---|---|---|---|---|---|"]
    lines += ["| " + " | ".join("" if v is None else str(v) for v in r) + " |" for r in result["rows"]
              if r[-1] != "ok" or r[0] == "MEAN"]
    return "\n".join(lines)


# ============================================================ CLI

def _parse_overrides(values: list[str]) -> dict[str, Path]:
    out = {}
    for v in values or []:
        name, _, path = v.partition("=")
        out[name] = Path(path)
    return out


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="gate a run against the baseline")
    c.add_argument("scores", type=Path, help="eval/results/<tag>/scores.json")
    c.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE)
    c.add_argument("--bands", type=Path, help="variance.json from run_eval.py --repeat (overrides baseline bands)")
    c.add_argument("--require-all", action="store_true", help="fail when a baseline dataset is missing")
    c.add_argument("--markdown", type=Path, help="also write the non-ok rows as a markdown table here")
    b = sub.add_parser("build", help="build a baseline from a results directory")
    b.add_argument("--run", type=Path, required=True, help="results dir holding scores.json (+ raw.json files)")
    b.add_argument("--override", action="append", default=[],
                   help="dataset=<results dir>: take this dataset's score from another run")
    b.add_argument("--variance", type=Path, help="variance.json to store as per-dataset bands")
    b.add_argument("--out", type=Path, default=DEFAULT_BASELINE)
    args = ap.parse_args(argv)

    if args.cmd == "build":
        scores = {s["dataset"]: s for s in load_scores(args.run / "scores.json")}
        overrides = _parse_overrides(args.override)
        for name, run_dir in overrides.items():
            replacement = {s["dataset"]: s for s in load_scores(run_dir / "scores.json")}
            scores[name] = replacement[name]
        bands = None
        if args.variance:
            bands = {d: v["metrics"] for d, v in json.loads(args.variance.read_text(encoding="utf-8"))["datasets"].items()}
        source = {"run": args.run.name, "overrides": {k: v.name for k, v in overrides.items()}}
        baseline = build_baseline(sorted(scores.values(), key=lambda s: s["dataset"]), source=source, bands=bands)
        args.out.write_text(json.dumps(baseline, indent=1) + "\n", encoding="utf-8")
        print(f"wrote {args.out} ({len(baseline['datasets'])} datasets)")
        return 0

    baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
    bands = None
    if args.bands:
        bands = {d: v["metrics"] for d, v in json.loads(args.bands.read_text(encoding="utf-8"))["datasets"].items()}
    result = check(load_scores(args.scores), baseline, bands=bands, require_all=args.require_all)
    print(table(result))
    for w in result["warnings"]:
        print(f"warning: {w}")
    if args.markdown:
        args.markdown.write_text(markdown_table(result) + "\n", encoding="utf-8")
    if result["failures"]:
        print(f"\nQUALITY GATE FAILED ({len(result['failures'])}):")
        for f in result["failures"]:
            print(f"  - {f}")
        return 1
    print(f"\nquality gate passed ({result['datasets']} datasets)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
