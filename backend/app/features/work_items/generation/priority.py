"""Deterministic priority: the model never sets it.

    severity_weight    critical 4, major 3, moderate 2, minor 1
    volume_factor      1 + log2(1 + n_evidence) / 2
    paid_share         cited comments on a paying plan (plan value pro|paid|premium|plus|enterprise)
    low_rating_share   cited comments rated 2 or lower
    segment_multiplier 1 + 0.5 * paid_share + 0.3 * low_rating_share
    score              severity_weight * volume_factor * segment_multiplier

Bands: score >= 12 critical, >= 7.5 high, >= 4 medium, else low. Then:

    F1  critical severity in data_integrity / money_movement / billing / crash / security:
        at least high; critical with 2+ comments or any paying customer
    C1  one comment of moderate/minor severity: at most medium
    C2  a strength (praise) is low: informational
    C3  a feature request is at most high: a missing capability never outranks a live defect
"""

from __future__ import annotations

import math
import re

from app.features.work_items.generation.schemas import EvidenceRecord, PriorityBreakdown

SEVERITY_WEIGHTS = {"critical": 4.0, "major": 3.0, "moderate": 2.0, "minor": 1.0}
F1_CATEGORIES = {"data_integrity", "money_movement", "billing", "crash", "security"}
_ORDER = ["low", "medium", "high", "critical"]

PLAN_COLUMN = re.compile(r"plan|tier|subscription", re.IGNORECASE)
RATING_COLUMN = re.compile(r"^(rating|stars?|score)$|_rating$|rating_", re.IGNORECASE)
_PAID_VALUE = re.compile(r"pro|paid|premium|plus|enterprise", re.IGNORECASE)


def _rank(priority: str) -> int:
    return _ORDER.index(priority)


def _plan(record: EvidenceRecord) -> str | None:
    return next((v for k, v in record.metadata.items() if PLAN_COLUMN.search(k)), None)


def rating(record: EvidenceRecord) -> float | None:
    for key, value in record.metadata.items():
        if RATING_COLUMN.search(key):
            try:
                return float(str(value).strip().split("/")[0])
            except ValueError:
                return None
    return None


def band(score: float) -> str:
    if score >= 12:
        return "critical"
    if score >= 7.5:
        return "high"
    if score >= 4:
        return "medium"
    return "low"


def score_and_prioritize(
    severity: str, category: str, item_type: str, evidence: list[EvidenceRecord]
) -> tuple[str, PriorityBreakdown]:
    n = len(evidence)
    weight = SEVERITY_WEIGHTS.get(severity, SEVERITY_WEIGHTS["moderate"])
    volume = 1 + math.log2(1 + n) / 2
    paid = sum(1 for r in evidence if (p := _plan(r)) is not None and _PAID_VALUE.search(p)) / n if n else 0.0
    low = sum(1 for r in evidence if (x := rating(r)) is not None and x <= 2) / n if n else 0.0
    multiplier = 1 + 0.5 * paid + 0.3 * low
    score = weight * volume * multiplier

    priority = band(score)
    applied: list[str] = []
    if severity == "critical" and category in F1_CATEGORIES:
        floor = "critical" if n >= 2 or paid > 0 else "high"
        if _rank(priority) < _rank(floor):
            priority = floor
            applied.append("F1")
    if n == 1 and severity in {"moderate", "minor"} and _rank(priority) > _rank("medium"):
        priority = "medium"
        applied.append("C1")
    if item_type == "strength" and priority != "low":
        priority = "low"
        applied.append("C2")
    if item_type == "feature_request" and _rank(priority) > _rank("high"):
        priority = "high"
        applied.append("C3")

    suffix = f" ({', '.join(applied)} applied)" if applied else ""
    explanation = (
        f"{severity} severity (weight {weight:g}) x volume factor {volume:.2f} from {n} comment(s) "
        f"x segment multiplier {multiplier:.2f} (paid share {paid:.0%}, low-rating share {low:.0%}) "
        f"= score {score:.1f} -> {priority} priority{suffix}."
    )
    return priority, PriorityBreakdown(
        severity=severity,
        severity_weight=weight,
        n_evidence=n,
        volume_factor=round(volume, 4),
        paid_share=round(paid, 4),
        low_rating_share=round(low, 4),
        segment_multiplier=round(multiplier, 4),
        score=round(score, 4),
        floors_caps_applied=applied,
        explanation=explanation,
    )
