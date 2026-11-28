"""Insights: the findings an analysis run narrates, their reviews and auto-review rules, the
breakdown of a run by a context attribute, and trends across runs.

Nothing about an insight is copied out of the analysis: the list is the run's
``results.insights``, read through the analysis slice's exports. Insights are identified by a
hash of their text, so a review carries over to a later run that narrates the same finding. Only
what users decide is stored: reviews (``insight_reviews``) and rules (``insight_rules``).
"""

from __future__ import annotations

import hashlib
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.core.errors import Conflict, NotFound
from app.features.analysis import RunInfo, get_run, iter_extractions, latest_completed_run, list_finished_runs
from app.features.insights import repository as repo
from app.features.insights import trends
from app.features.insights.models import CONFIDENCE_LEVELS, InsightReview, InsightRule
from app.features.insights.schemas import (
    ApplyIn,
    ApplyOut,
    AutoApprove,
    AutoIgnore,
    BreakdownOut,
    ComparisonOut,
    FeatureRef,
    FeatureTrend,
    InsightOut,
    ReviewIn,
    RulesIn,
    RulesOut,
    Segment,
    SegmentFeature,
    SentimentCounts,
    TrendsOut,
)
from app.features.projects import ProjectContext

_RANK = {level: i for i, level in enumerate(CONFIDENCE_LEVELS)}
_FINISHED = ("completed", "partial")


def insight_key(text: str) -> str:
    return hashlib.sha1(text.strip().encode("utf-8")).hexdigest()[:16]


# --- Reading insights from a run -----------------------------------------------------------------


@dataclass(frozen=True)
class _Insight:
    key: str
    text: str
    features: tuple[FeatureRef, ...]


def _run(session: Session, ctx: ProjectContext, run_id: uuid.UUID | None) -> RunInfo | None:
    """The given run of the project (404 outside it), else the latest finished one (or None)."""
    if run_id is not None:
        return get_run(session, run_id, project_id=ctx.id)
    return latest_completed_run(session, ctx.id)


def _finished_run(session: Session, ctx: ProjectContext, run_id: uuid.UUID | None) -> RunInfo:
    run = _run(session, ctx, run_id)
    if run is None:
        raise NotFound("This project has no finished analysis yet")
    if run.status not in _FINISHED or not run.results:
        raise Conflict(f"The analysis run is {run.status}, not finished", details={"status": run.status})
    return run


def _run_insights(run: RunInfo | None) -> list[_Insight]:
    if run is None or not run.results:
        return []
    names = [(f["key"], f["name"]) for f in run.results.get("features", [])]
    seen, out = set(), []
    for raw in run.results.get("insights", []):
        text = str(raw).strip()
        key = insight_key(text)
        if not text or key in seen:
            continue
        seen.add(key)
        lowered = text.lower()
        features = tuple(FeatureRef(key=k, name=n) for k, n in names if n.strip() and n.lower() in lowered)
        out.append(_Insight(key=key, text=text, features=features))
    return out


def _out(insight: _Insight, run_id: uuid.UUID, review: InsightReview | None) -> InsightOut:
    return InsightOut(
        key=insight.key, text=insight.text, run_id=run_id, features=list(insight.features),
        status=review.status if review else "pending",
        review_source=review.source if review else None,
        reviewed_by_id=review.reviewed_by_id if review else None,
        reviewed_at=review.reviewed_at if review else None,
    )


def list_insights(session: Session, ctx: ProjectContext, *, run_id: uuid.UUID | None, status: str | None) -> dict:
    run = _run(session, ctx, run_id)
    found = _run_insights(run)
    reviews = repo.reviews_by_key(session, ctx.id, [i.key for i in found])
    items = [_out(i, run.id, reviews.get(i.key)) for i in found]
    if status is not None:
        items = [i for i in items if i.status == status]
    return {"items": items, "total": len(items), "limit": len(items), "offset": 0}


def _find(session: Session, ctx: ProjectContext, key: str, run_id: uuid.UUID | None) -> tuple[_Insight, RunInfo]:
    run = _run(session, ctx, run_id)
    insight = next((i for i in _run_insights(run) if i.key == key), None)
    if insight is None:
        raise NotFound("Insight not found")
    return insight, run


def get_insight(session: Session, ctx: ProjectContext, key: str, *, run_id: uuid.UUID | None) -> InsightOut:
    insight, run = _find(session, ctx, key, run_id)
    return _out(insight, run.id, repo.get_review(session, ctx.id, key))


def _set_review(session: Session, ctx: ProjectContext, insight: _Insight, status: str, source: str) -> InsightReview | None:
    review = repo.get_review(session, ctx.id, insight.key)
    if status == "pending":
        if review is not None:
            repo.delete(session, review)
        return None
    if review is None:
        review = InsightReview(project_id=ctx.id, insight_key=insight.key)
        session.add(review)
    review.text = insight.text
    review.status = status
    review.source = source
    review.reviewed_by_id = ctx.user.id
    review.reviewed_at = utcnow()
    session.flush()
    return review


def review_insight(session: Session, ctx: ProjectContext, key: str, body: ReviewIn) -> InsightOut:
    insight, run = _find(session, ctx, key, body.run_id)
    review = _set_review(session, ctx, insight, body.status, "manual")
    session.commit()
    return _out(insight, run.id, review)


# --- Rules ---------------------------------------------------------------------------------------


def _rules_out(rule: InsightRule | None) -> RulesOut:
    if rule is None:
        return RulesOut(auto_approve=AutoApprove(), auto_ignore=AutoIgnore(), updated_at=None, updated_by_id=None)
    return RulesOut(
        auto_approve=AutoApprove(
            min_confidence=rule.approve_min_confidence, min_evidence_count=rule.approve_min_evidence,
            require_feature_match=rule.approve_require_feature_match,
        ),
        auto_ignore=AutoIgnore(max_confidence=rule.ignore_max_confidence),
        updated_at=rule.updated_at,
        updated_by_id=rule.updated_by_id,
    )


def get_rules(session: Session, ctx: ProjectContext) -> RulesOut:
    return _rules_out(repo.get_rule(session, ctx.id))


def save_rules(session: Session, ctx: ProjectContext, body: RulesIn) -> RulesOut:
    rule = repo.get_rule(session, ctx.id)
    if rule is None:
        rule = InsightRule(project_id=ctx.id)
        repo.add(session, rule)
    rule.approve_min_confidence = body.auto_approve.min_confidence
    rule.approve_min_evidence = body.auto_approve.min_evidence_count
    rule.approve_require_feature_match = body.auto_approve.require_feature_match
    rule.ignore_max_confidence = body.auto_ignore.max_confidence
    rule.updated_by_id = ctx.user.id
    rule.updated_at = utcnow()
    session.commit()
    return _rules_out(rule)


def _run_confidence(session: Session, run_id: uuid.UUID) -> str:
    """The most common confidence of the run's feature matches (``medium`` without any)."""
    counts: Counter = Counter()
    for extraction in iter_extractions(session, run_id):
        counts.update(f.confidence for f in extraction.features if f.confidence in _RANK)
    return counts.most_common(1)[0][0] if counts else "medium"


def apply_rules(session: Session, ctx: ProjectContext, body: ApplyIn) -> ApplyOut:
    """Review the run's pending insights by the project's rules: approve when the run is confident
    enough, classified enough comments and (if required) the insight names a feature; otherwise
    ignore when its confidence is low enough. Reviewed insights are left alone."""
    run = _finished_run(session, ctx, body.run_id)
    rules = get_rules(session, ctx)
    confidence = _RANK[_run_confidence(session, run.id)]
    evidence = run.results["totals"]["classified"]
    found = _run_insights(run)
    reviews = repo.reviews_by_key(session, ctx.id, [i.key for i in found])
    approve, ignore = rules.auto_approve, rules.auto_ignore
    counts = Counter()
    for insight in found:
        if insight.key in reviews:
            counts["skipped"] += 1
            continue
        if (
            confidence >= _RANK[approve.min_confidence]
            and evidence >= approve.min_evidence_count
            and (insight.features or not approve.require_feature_match)
        ):
            status = "approved"
        elif confidence <= _RANK[ignore.max_confidence]:
            status = "ignored"
        else:
            counts["skipped"] += 1
            continue
        _set_review(session, ctx, insight, status, "rule")
        counts[status] += 1
    session.commit()
    return ApplyOut(run_id=run.id, approved=counts["approved"], ignored=counts["ignored"], skipped=counts["skipped"])


# --- Breakdown -----------------------------------------------------------------------------------


def _three_way(sentiment: str) -> str:
    return sentiment if sentiment in ("positive", "negative") else "neutral"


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


# --- Trends --------------------------------------------------------------------------------------


def _window(session: Session, ctx: ProjectContext, limit: int) -> list[RunInfo]:
    return [r for r in reversed(list_finished_runs(session, ctx.id, limit=limit)) if r.results]


def project_trends(session: Session, ctx: ProjectContext, *, limit: int) -> TrendsOut:
    return trends.project_trends(_window(session, ctx, limit))


def feature_trend(session: Session, ctx: ProjectContext, key: str, *, limit: int) -> FeatureTrend:
    trend = trends.feature_trend(_window(session, ctx, limit), key)
    if trend is None:
        raise NotFound("No analysis run of this project mentions that feature")
    return trend


def compare(session: Session, ctx: ProjectContext, *, base_run_id: uuid.UUID, run_id: uuid.UUID) -> ComparisonOut:
    base = _finished_run(session, ctx, base_run_id)
    current = _finished_run(session, ctx, run_id)
    a, b, change, features = trends.compare_runs(base, current)
    return ComparisonOut(base=a, current=b, change=change, features=features)
