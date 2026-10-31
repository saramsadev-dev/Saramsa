"""Side-by-side scorecard across eval rounds.

    python eval/compare.py roundA_ratelimit roundB_fixes1 [roundC_fixes2 ...]

Prints, per metric, the mean over datasets present in every round, then a
per-dataset table for the headline metrics. Uses scores_rescored.json when a
round has one.
"""

import json
import sys
from pathlib import Path
from statistics import mean

from run_eval import SCORECARD

RESULTS = Path(__file__).resolve().parent / "results"
HEADLINE = ["noise_units_processed", "aspect_assignment_precision", "aspect_coverage", "comment_aspect_f1",
            "comment_sentiment_accuracy", "overall_abs_error_pp", "wi_top3_pain_recall",
            "wi_theme_matches_dashboard_pct"]


def load(tag):
    d = RESULTS / tag
    f = d / "scores_rescored.json" if (d / "scores_rescored.json").exists() else d / "scores.json"
    return {s["dataset"]: s for s in json.loads(f.read_text(encoding="utf-8")) if s.get("final_status") == "SUCCESS"}


def main(tags):
    rounds = {t: load(t) for t in tags}
    common = sorted(set.intersection(*(set(r) for r in rounds.values())))
    print(f"Datasets in every round ({len(common)}): {', '.join(common)}\n")
    print("| Metric | " + " | ".join(tags) + " |")
    print("|---|" + "---|" * len(tags))
    for key, label, _ in SCORECARD:
        if key in ("duration_s", "failed_units", "extraction_recall"):
            continue
        vals = []
        for t in tags:
            xs = [rounds[t][d].get(key) for d in common if isinstance(rounds[t][d].get(key), (int, float))]
            vals.append(f"{mean(xs):.3g}" if xs else "—")
        print(f"| {label} (mean) | " + " | ".join(vals) + " |")
    labels = {k: l for k, l, _ in SCORECARD}
    for key in HEADLINE:
        print(f"\n**{labels[key]}**\n")
        print("| Dataset | " + " | ".join(tags) + " |")
        print("|---|" + "---|" * len(tags))
        for d in sorted(set().union(*(set(r) for r in rounds.values()))):
            print(f"| {d} | " + " | ".join(str(rounds[t].get(d, {}).get(key, "—")) for t in tags) + " |")


if __name__ == "__main__":
    main(sys.argv[1:])
