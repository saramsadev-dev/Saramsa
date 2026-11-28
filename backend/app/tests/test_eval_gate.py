"""The benchmark quality gate (eval/gate.py) and variance mode (eval/run_eval.py --repeat), on
synthetic scores: no API, no model."""

from __future__ import annotations

import json

import pytest

from app.tests.eval_modules import EVAL_DIR, load

gate = load("gate")
run_eval = load("run_eval")
scoring = load("scoring")


def _score(name: str, **metrics) -> dict:
    base = {
        "dataset": name, "ok": True, "final_status": "completed", "work_items": 20,
        "comment_aspect_f1": 0.85, "comment_sentiment_accuracy": 0.97, "noise_units_processed": 2,
        "overall_abs_error_pp": 6.0, "wi_top3_pain_recall": 1.0, "failed_units": 0,
        "wi_critical_share": 0.12, "llm_cost_per_1k_comments": 0.60,
    }
    return base | metrics


NAMES = ["alpha", "beta", "gamma", "delta"]


@pytest.fixture
def baseline() -> dict:
    return gate.build_baseline([_score(n) for n in NAMES], source={"run": "synthetic"})


def _failures(scores, baseline, **kw) -> list[str]:
    return gate.check(scores, baseline, **kw)["failures"]


def test_the_baseline_run_itself_passes(baseline):
    result = gate.check([_score(n) for n in NAMES], baseline)

    assert result["failures"] == []
    assert result["datasets"] == 4
    assert {r[0] for r in result["rows"]} == set(NAMES) | {"MEAN"}


def test_run_to_run_noise_within_tolerance_passes(baseline):
    # F1 moved 0.08 on one dataset between two runs of the same code: not a regression.
    scores = [_score("alpha", comment_aspect_f1=0.77, overall_abs_error_pp=10.0, noise_units_processed=9)] + \
             [_score(n) for n in NAMES[1:]]

    assert _failures(scores, baseline) == []


def test_a_real_drop_on_one_dataset_fails_with_a_readable_row(baseline):
    scores = [_score("alpha", comment_aspect_f1=0.70)] + [_score(n) for n in NAMES[1:]]

    result = gate.check(scores, baseline)

    assert any(f.startswith("alpha: comment_aspect_f1 0.7 worse than limit 0.75") for f in result["failures"])
    table = gate.table(result)
    assert "REGRESSED" in table and "alpha" in table and "Baseline" in table.splitlines()[0]


def test_a_small_drop_everywhere_fails_on_the_mean(baseline):
    scores = [_score(n, comment_aspect_f1=0.80) for n in NAMES]  # -0.05 each: inside per-dataset 0.10

    failures = _failures(scores, baseline)

    assert failures == ["MEAN: comment_aspect_f1 0.8 worse than limit 0.81 (baseline 0.85)"]


def test_a_collapse_is_catastrophic(baseline):
    # The app_reviews incident: a wrong taxonomy column took aspect F1 from 0.85 to 0.02.
    scores = [_score("alpha", comment_aspect_f1=0.02)] + [_score(n) for n in NAMES[1:]]

    failures = _failures(scores, baseline)

    assert any("CATASTROPHIC comment_aspect_f1 0.02 < 0.5" in f for f in failures)


@pytest.mark.parametrize("metric, value, fails", [
    ("noise_units_processed", 9, False),       # +7: inside abs 8
    ("noise_units_processed", 20, True),
    ("failed_units", 3, False),
    ("failed_units", 4, True),
    ("comment_sentiment_accuracy", 0.93, False),
    ("comment_sentiment_accuracy", 0.91, True),
    ("wi_top3_pain_recall", 0.667, False),     # one pain missed: tolerated on one dataset
    ("wi_critical_share", 0.20, False),
    ("wi_critical_share", 0.25, True),
    ("llm_cost_per_1k_comments", 0.72, False),  # +20%
    ("llm_cost_per_1k_comments", 0.80, True),   # +33%
    ("overall_abs_error_pp", 13.0, True),
])
def test_per_metric_tolerances(baseline, metric, value, fails):
    scores = [_score("alpha", **{metric: value})] + [_score(n) for n in NAMES[1:]]

    failures = [f for f in _failures(scores, baseline) if f.startswith("alpha")]

    assert bool(failures) is fails, failures


def test_lower_is_better_metrics_may_improve_freely(baseline):
    scores = [_score(n, noise_units_processed=0, overall_abs_error_pp=1.0, llm_cost_per_1k_comments=0.1,
                     comment_aspect_f1=0.99) for n in NAMES]

    assert _failures(scores, baseline) == []


def test_critical_flood_and_unfinished_runs_are_catastrophic(baseline):
    scores = [_score("alpha", wi_critical_share=0.6), _score("beta", final_status="failed", ok=False, error="boom"),
              _score("gamma", work_items=0), _score("delta")]

    failures = _failures(scores, baseline)

    assert any("alpha: CATASTROPHIC wi_critical_share 0.6 > 0.4" in f for f in failures)
    assert any("beta: CATASTROPHIC run did not finish" in f for f in failures)
    assert any("gamma: CATASTROPHIC no work items" in f for f in failures)


def test_a_subset_run_is_gated_on_its_datasets_only(baseline):
    scores = [_score("alpha"), _score("beta")]

    result = gate.check(scores, baseline)

    assert result["failures"] == []
    assert sorted(result["warnings"]) == ["delta: not in this run", "gamma: not in this run"]
    assert gate.check(scores, baseline, require_all=True)["failures"] == ["gamma: not in this run", "delta: not in this run"]


def test_metrics_missing_from_the_run_warn_and_cost_is_optional(baseline):
    run = _score("alpha")
    del run["llm_cost_per_1k_comments"], run["wi_critical_share"]

    result = gate.check([run] + [_score(n) for n in NAMES[1:]], baseline)

    assert result["failures"] == []
    assert result["warnings"] == ["alpha: wi_critical_share missing from the run"]


def test_a_variance_band_widens_the_allowance():
    bands = {"alpha": {"comment_aspect_f1": {"min": 0.65, "max": 0.88, "mean": 0.80, "sd": 0.08}}}
    with_bands = gate.build_baseline([_score(n, comment_aspect_f1=0.80) for n in NAMES], source={}, bands=bands)
    plain = gate.build_baseline([_score(n, comment_aspect_f1=0.80) for n in NAMES], source={})
    scores = [_score("alpha", comment_aspect_f1=0.66)] + [_score(n, comment_aspect_f1=0.80) for n in NAMES[1:]]

    assert any(f.startswith("alpha") for f in _failures(scores, plain))  # limit 0.70
    assert not any(f.startswith("alpha") for f in _failures(scores, with_bands))  # limit 0.65 - 0.05
    # A band given on the command line wins over the baseline's own.
    assert not any(f.startswith("alpha") for f in _failures(scores, plain, bands=bands))


def test_derive_fills_critical_share_and_cost_from_raw_output():
    score = {"dataset": "x", "processed_units": 200, "llm_usage": {"llm_cost": 0.13}}
    raw = {"work_items": [{"priority": "critical"}, {"priority": "High"}, {"priority": "medium"}, {"priority": "low"}]}

    derived = gate.derive(score, raw)

    assert derived["wi_critical_share"] == 0.25
    assert derived["llm_cost_per_1k_comments"] == 0.65


def test_the_cli_exits_non_zero_on_regression(tmp_path, baseline, capsys):
    (tmp_path / "baseline.json").write_text(json.dumps(baseline), encoding="utf-8")
    good, bad = tmp_path / "good", tmp_path / "bad"
    good.mkdir(), bad.mkdir()
    (good / "scores.json").write_text(json.dumps([_score(n) for n in NAMES]), encoding="utf-8")
    (bad / "scores.json").write_text(json.dumps([_score("alpha", comment_aspect_f1=0.3)]), encoding="utf-8")

    assert gate.main(["check", str(good / "scores.json"), "--baseline", str(tmp_path / "baseline.json")]) == 0
    md = tmp_path / "gate.md"
    assert gate.main(["check", str(bad / "scores.json"), "--baseline", str(tmp_path / "baseline.json"),
                      "--markdown", str(md)]) == 1
    out = capsys.readouterr().out
    assert "QUALITY GATE FAILED" in out and "COLLAPSE" in out
    assert "| alpha | comment_aspect_f1 | 0.85 | 0.3 |" in md.read_text(encoding="utf-8")


def test_the_cli_builds_a_baseline_with_overrides_and_raw_derived_metrics(tmp_path):
    main_run, rerun = tmp_path / "v1", tmp_path / "v1_rerun"
    main_run.mkdir(), rerun.mkdir()
    (main_run / "scores.json").write_text(json.dumps([_score("alpha", comment_aspect_f1=0.02), _score("beta")]))
    (rerun / "scores.json").write_text(json.dumps([{**_score("alpha"), "wi_critical_share": None}]))
    (rerun / "alpha.raw.json").write_text(json.dumps({"work_items": [{"priority": "critical"}, {"priority": "low"}]}))
    out = tmp_path / "baseline.json"

    assert gate.main(["build", "--run", str(main_run), "--override", f"alpha={rerun}", "--out", str(out)]) == 0

    built = json.loads(out.read_text())
    assert built["datasets"]["alpha"]["comment_aspect_f1"] == 0.85
    assert built["datasets"]["alpha"]["wi_critical_share"] == 0.5
    assert built["source"] == {"run": "v1", "overrides": {"alpha": "v1_rerun"}}


# ============================================================ the committed baseline


def test_the_committed_baseline_covers_every_dataset_and_metric():
    committed = json.loads((EVAL_DIR / "baseline.json").read_text(encoding="utf-8"))
    datasets = sorted(p.name for p in (EVAL_DIR / "datasets").iterdir() if (p / "labels.json").exists())

    assert sorted(committed["datasets"]) == datasets
    assert set(committed["tolerances"]) == set(gate.METRICS)
    for name, entry in committed["datasets"].items():
        assert entry["final_status"] == "completed", name
        assert entry["comment_aspect_f1"] >= 0.7, name  # app_reviews comes from the re-run, not the collapse
    # The baseline passes against itself.
    as_run = [{"dataset": n, "ok": True, **e} for n, e in committed["datasets"].items()]
    assert gate.check(as_run, committed)["failures"] == []


def test_the_committed_baseline_catches_the_app_reviews_collapse():
    committed = json.loads((EVAL_DIR / "baseline.json").read_text(encoding="utf-8"))
    run = [{"dataset": n, "ok": True, **e} for n, e in committed["datasets"].items()]
    for s in run:
        if s["dataset"] == "app_reviews_csv":
            s["comment_aspect_f1"] = 0.019

    failures = gate.check(run, committed)["failures"]

    assert any(f.startswith("app_reviews_csv: CATASTROPHIC comment_aspect_f1") for f in failures)


# ============================================================ variance mode and scoring


def test_repeats_aggregate_to_mean_scores_and_a_spread():
    rounds = [
        [_score("alpha", comment_aspect_f1=0.80, duration_s=10), _score("beta", final_status="completed")],
        [_score("alpha", comment_aspect_f1=0.90, duration_s=20), _score("beta", final_status="partial")],
        [_score("alpha", comment_aspect_f1=0.85, duration_s=30), _score("beta")],
    ]

    means, variance = run_eval.aggregate_repeats(rounds)

    alpha = next(m for m in means if m["dataset"] == "alpha")
    beta = next(m for m in means if m["dataset"] == "beta")
    assert alpha["comment_aspect_f1"] == 0.85 and alpha["repeats"] == 3
    assert beta["final_status"] == "partial"  # the worst repeat
    band = variance["datasets"]["alpha"]["metrics"]["comment_aspect_f1"]
    assert (band["min"], band["max"], band["sd"]) == (0.8, 0.9, 0.05)
    assert variance["repeats"] == 3
    # The mean scores feed the gate directly, and the spread can be stored as bands.
    assert gate.check(means, gate.build_baseline(means, source={}))["failures"] == []
    assert "0.85 ± 0.05 [0.8-0.9]" in run_eval.variance_markdown(variance, "t")


def test_cost_per_1k_comments():
    assert run_eval.cost_per_1k({"processed_units": 500, "llm_usage": {"llm_cost": 0.3}}) == 0.6
    assert run_eval.cost_per_1k({"processed_units": 500, "llm_usage": None}) is None


def test_the_scorer_reports_the_critical_share_of_work_items():
    labels = {"taxonomy": [{"aspect": "Refunds", "description": "money back"}], "items": [
        {"text": "refund never came", "is_feedback": True, "aspects": [{"aspect": "Refunds", "sentiment": "negative"}],
         "overall": "negative"}]}
    run = {"dataset": "x", "final_status": "completed",
           "analysis": {"analysisData": {"overall": {"negative": 100}, "features": []}},
           "matches": {"matches": [{"text": "refund never came", "aspects": ["Refunds"], "sentiment": "negative"}]},
           "work_items": [{"title": "Fix refunds", "priority": "critical"}, {"title": "Refund status", "priority": "low"},
                          {"title": "Refund email", "priority": "low"}, {"title": "Refund FAQ", "priority": "medium"}]}

    s = scoring.score(run, labels)

    assert s["wi_critical_share"] == 0.25
    assert s["wi_priority_counts"] == {"critical": 1, "low": 2, "medium": 1}


# ============================================================ model-swap comparison


def test_the_model_comparison_table_lines_up_runs_and_gates_each(baseline):
    compare = load("compare_models")
    runs = {
        "swap_gpt-5-mini": [_score(n) for n in NAMES],
        "swap_gpt-4.1-mini": [_score(n, comment_aspect_f1=0.6, llm_cost_per_1k_comments=0.4) for n in NAMES[:3]],
    }

    md = compare.comparison_markdown(runs, baseline)

    assert "Datasets in every run: alpha, beta, gamma" in md
    assert "| Comment aspect F1 | **0.85** | 0.6 |" in md
    assert "| LLM $ / 1k comments | 0.6 | **0.4** |" in md
    assert "| delta | 0.85 | - |" in md
    assert "- **swap_gpt-5-mini**: PASS" in md and "- **swap_gpt-4.1-mini**: FAIL" in md
    assert md.count("## Scorecard") == 2
