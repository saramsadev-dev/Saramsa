"""Trends across a project's finished analysis runs, and the breakdown of one run by a context
attribute, read through the analysis slice's exports."""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict

from sqlalchemy.orm import Session

from app.core.errors import Conflict, NotFound
from app.features.analysis import RunInfo, get_run, iter_extractions, list_finished_runs
from app.features.projects import ProjectContext
from app.features.trends import series
from app.features.trends.schemas import (
    BreakdownOut,
    ComparisonOut,
    FeatureTrend,
    Segment,
    SegmentFeature,
    SentimentCounts,
    TrendsOut,
)

_FINISHED = ("completed", "partial")


def _finished_run(session: Session, ctx: ProjectContext, run_id: uuid.UUID | None) -> RunInfo:
    """The given run of the project (404 outside it), else its latest finished one (404 without
    one); the run must be finished (409 otherwise)."""
    if run_id is not None:
        run = get_run(session, run_id, project_id=ctx.id)
    else:
        latest = list_finished_runs(session, ctx.id, limit=1)
        if not latest:
            raise NotFound("This project has no finished analysis yet")
        run = latest[0]
    if run.status not in _FINISHED or not run.results:
        raise Conflict(f"The analysis run is {run.status}, not finished", details={"status": run.status})
    return run


def _window(session: Session, ctx: ProjectContext, limit: int) -> list[RunInfo]:
    return [r for r in reversed(list_finished_runs(session, ctx.id, limit=limit)) if r.results]


def project_trends(session: Session, ctx: ProjectContext, *, limit: int) -> TrendsOut:
    return series.project_trends(_window(session, ctx, limit))


def feature_trend(session: Session, ctx: ProjectContext, key: str, *, limit: int) -> FeatureTrend:
    trend = series.feature_trend(_window(session, ctx, limit), key)
    if trend is None:
        raise NotFound("No analysis run of this project mentions that feature")
    return trend


def compare(session: Session, ctx: ProjectContext, *, base_run_id: uuid.UUID, run_id: uuid.UUID) -> ComparisonOut:
    base = _finished_run(session, ctx, base_run_id)
    current = _finished_run(session, ctx, run_id)
    a, b, change, features = series.compare_runs(base, current)
    return ComparisonOut(base=a, current=b, change=change, features=features)


# --- Breakdown -----------------------------------------------------------------------------------


def _three_way(sentiment: str) -> str:
    return sentiment if sentiment in ("positive", "negative", "neutral", "mixed", "none") else "none"


def breakdown(session: Session, ctx: ProjectContext, *, group_by: str, run_id: uuid.UUID | None) -> BreakdownOut:
    """The run's classified comments grouped by one context attribute (plan, platform...), with
    sentiment and feature counts per value."""
    run = _finished_run(session, ctx, run_id)
    names = {f["key"]: f["name"] for f in run.results.get("features", [])}
    overall: dict[str, Counter] = defaultdict(Counter)
    features: dict[str, dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))
    without = 0
    for extraction in iter_extractions(session, run.id):
        if not extraction.is_feedback:
            continue  # as in the run's results
        raw = (extraction.attributes or {}).get(group_by)
        value = " ".join(str(raw).split()) if raw is not None else ""
        if not value:
            without += 1
            continue
        overall[value][_three_way(extraction.sentiment)] += 1
        for feature in extraction.features:
            features[value][feature.key][_three_way(feature.sentiment)] += 1
    segments = [
        Segment(
            value=value,
            comment_count=sum(counts.values()),
            sentiment_counts=SentimentCounts(**counts),
            features=sorted(
                (
                    SegmentFeature(
                        key=key, name=names.get(key, key), comment_count=sum(fc.values()),
                        sentiment_counts=SentimentCounts(**fc),
                    )
                    for key, fc in features[value].items()
                ),
                key=lambda f: (-f.comment_count, f.name),
            ),
        )
        for value, counts in overall.items()
    ]
    segments.sort(key=lambda s: (-s.comment_count, s.value))
    return BreakdownOut(run_id=run.id, group_by=group_by, segments=segments, without_value=without)
