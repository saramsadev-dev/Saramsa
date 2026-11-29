"""Time series over finished analysis runs, computed from their stored results (no model calls).

Runs are ordered oldest first. A feature is identified by its taxonomy key, which stays the same
across taxonomy versions unless the feature is renamed into a new one.
"""

from __future__ import annotations

from collections.abc import Sequence

from app.features.analysis import RunInfo
from app.features.trends.schemas import (
    Coverage,
    FeatureChange,
    FeatureComparison,
    FeaturePoint,
    FeatureSnapshot,
    FeatureTrend,
    FeatureTrendSummary,
    RunChange,
    RunPoint,
    SentimentCounts,
    SentimentShares,
    TrendAlert,
    TrendsOut,
)

#: Rises of at least this many percentage points raise an alert.
ALERT_POINTS = 10.0


def _shares(raw: dict | None) -> SentimentShares:
    raw = raw or {}
    return SentimentShares(**{s: round(float(raw.get(s, 0.0)), 1) for s in ("positive", "negative", "neutral", "mixed", "none")})


def _unmapped(run: RunInfo) -> float:
    totals = run.results["totals"]
    return totals["unmapped"] / totals["classified"] * 100 if totals["classified"] else 0.0


def run_point(run: RunInfo) -> RunPoint:
    totals = run.results["totals"]
    return RunPoint(
        run_id=run.id, display_number=run.display_number, name=run.name, completed_at=run.completed_at,
        taxonomy_id=run.taxonomy_id, items=totals["items"], classified=totals["classified"], mapped=totals["mapped"],
        unmapped_share=round(_unmapped(run), 1),
        sentiment=_shares(run.results["overall"]),
    )


def _features(run: RunInfo) -> dict[str, dict]:
    return {f["key"]: f for f in run.results["features"]}


def _feature_point(run: RunInfo, feature: dict) -> FeaturePoint:
    return FeaturePoint(
        run_id=run.id, completed_at=run.completed_at, comment_count=feature["comment_count"],
        sentiment_counts=SentimentCounts(**feature["sentiment_counts"]), sentiment=_shares(feature["sentiment"]),
    )


def _deltas(older: dict | None, newer: dict | None) -> dict[str, float]:
    """Newer minus older sentiment share, from the unrounded shares."""
    older, newer = older or {}, newer or {}
    return {s: round(float(newer.get(s, 0.0)) - float(older.get(s, 0.0)), 1) for s in ("positive", "negative", "neutral", "mixed", "none")}


def _change(older: dict, newer: dict) -> FeatureChange:
    return FeatureChange(
        comment_count=newer["comment_count"] - older["comment_count"], **_deltas(older["sentiment"], newer["sentiment"])
    )


def feature_trend(runs: Sequence[RunInfo], key: str) -> FeatureTrend | None:
    """One feature's series over ``runs`` (oldest first); None if no run mentions it."""
    series, name = [], None
    for run in runs:
        feature = _features(run).get(key)
        if feature is not None:
            series.append(_feature_point(run, feature))
            name = feature["name"]
    if not series:
        return None
    return FeatureTrend(
        key=key, name=name, coverage=Coverage(present=len(series), total=len(runs)),
        status="stable" if len(series) == len(runs) else "partial", series=series,
    )


def project_trends(runs: Sequence[RunInfo]) -> TrendsOut:
    """Every feature's series over ``runs`` (oldest first), the change between the two newest
    runs, and alerts on what rose sharply or appeared."""
    if not runs:
        return TrendsOut(runs=[], features=[], alerts=[])
    points = [run_point(run) for run in runs]
    keys: list[str] = []
    for run in runs:
        keys.extend(k for k in _features(run) if k not in keys)
    latest = _features(runs[-1])
    previous = _features(runs[-2]) if len(runs) > 1 else {}

    summaries = []
    for key in keys:
        trend = feature_trend(runs, key)
        change = _change(previous[key], latest[key]) if key in latest and key in previous else None
        summaries.append(FeatureTrendSummary(**trend.model_dump(), change=change))
    summaries.sort(key=lambda f: latest[f.key]["comment_count"] if f.key in latest else 0, reverse=True)

    alerts: list[TrendAlert] = []
    newest = runs[-1].id
    if len(points) > 1:
        rise = round(_unmapped(runs[-1]) - _unmapped(runs[-2]), 1)
        if rise >= ALERT_POINTS:
            alerts.append(TrendAlert(type="unmapped_surge", feature_key=None, run_id=newest, delta=rise))
        for summary in summaries:
            if summary.change is not None and summary.change.negative >= ALERT_POINTS:
                alerts.append(TrendAlert(
                    type="negative_spike", feature_key=summary.key, run_id=newest, delta=summary.change.negative
                ))
            elif summary.key in latest and summary.coverage.present == 1:
                alerts.append(TrendAlert(type="emerging", feature_key=summary.key, run_id=newest, delta=None))
    return TrendsOut(runs=points, features=summaries, alerts=alerts)


def compare_runs(base: RunInfo, current: RunInfo) -> tuple[RunPoint, RunPoint, RunChange, list[FeatureComparison]]:
    a, b = run_point(base), run_point(current)
    change = RunChange(items=b.items - a.items, **_deltas(base.results["overall"], current.results["overall"]))
    old, new = _features(base), _features(current)

    def snapshot(feature: dict | None) -> FeatureSnapshot | None:
        if feature is None:
            return None
        return FeatureSnapshot(comment_count=feature["comment_count"], sentiment=_shares(feature["sentiment"]))

    features = []
    for key in [*new, *(k for k in old if k not in new)]:
        before, after = old.get(key), new.get(key)
        status = "present" if before and after else ("new" if after else "gone")
        features.append(FeatureComparison(
            key=key, name=(after or before)["name"], status=status, base=snapshot(before), current=snapshot(after),
            change=_change(before, after) if before and after else None,
        ))
    return a, b, change, features
