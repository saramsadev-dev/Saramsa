"""Deterministic priority: the model never sets it.

The analyst model judges each item's severity, category and type from the comments; code adds how
much evidence there is and who it comes from, then ranks the whole generation. Two steps:

1. Score each item (``score_item``), on its own facts:

    severity_weight    critical 8, major 4, moderate 2, minor 1
    volume_factor      1 + log2(1 + n_evidence) / 2
    paid_share         cited comments on a paying plan (plan value pro|paid|premium|plus|enterprise)
    low_rating_share   cited comments rated 2 or lower
    segment_multiplier 1 + 0.5 * paid_share + 0.3 * low_rating_share
    S1 safety boost    x1.25 for critical severity in data_integrity / money_movement / billing /
                       crash / security
    score              severity_weight * volume_factor * segment_multiplier * boost

   Each severity step doubles the weight, so the model's judgement dominates: one step is worth
   going from 1 comment to ~15, so a pile of minor complaints can't drown out an outage. The
   safety boost replaces the old F1 *floor*: a floor lifted low-scoring items over higher-scoring
   ones; a boost only moves the item up the same ordering everyone else is on.

2. Prioritize the generation (``prioritize``). Fixed thresholds alone don't scale (a run over
   1,000 reviews scores every item high, so most were critical), so the top bands are rationed
   within the generation:

    band          score >= 7.5 high, >= 4 medium, else low (no score is critical by itself)
    R1 critical   max(1, round(n_items / 8)) Critical slots, for bugs and improvements of
                  critical or major severity scoring at least 12 (what a single critical-severity
                  comment scores; a major issue needs ~15 comments). The slots are offered first
                  to the *critical*-severity ones, highest score first, and only then to the
                  *major* ones: volume never lets a lesser issue take the place of an emergency.
                  Critical stays rare, a small run with one genuine emergency still gets one, and
                  a run without one gets none.
    E1 emergency  a critical-severity bug or improvement in a safety category (S1) scoring at
                  least 12 always gets Critical: when the slots all went to higher-scoring
                  critical-severity items, the top such emergency takes one extra slot.
    R2 high cap   critical + high together at most max(3, round(0.4 * n_items)), handed out from
                  the highest score down; further high-band items are medium
    C2            a strength (praise) is low: informational
    C3            a feature request is at most high: a missing capability never outranks a live defect
                  (a guard: R1 and E1 already admit only bugs and improvements)

   Among items of the same type and severity, priority never inverts score: every rule above is
   monotonic in score within that group (an item of higher severity may outrank a higher-scoring
   one, by design). Items with equal scores share a rationed slot, so a tie never splits across
   two priorities. (There is no one-comment cap: a single moderate or minor comment scores at
   most 5.4, inside the medium band already.)
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from app.features.work_items.generation.schemas import EvidenceRecord, PriorityBreakdown

SEVERITY_WEIGHTS = {"critical": 8.0, "major": 4.0, "moderate": 2.0, "minor": 1.0}
SAFETY_CATEGORIES = {"data_integrity", "money_movement", "billing", "crash", "security"}
SAFETY_BOOST = 1.25
CRITICAL_SCORE = 12.0
HIGH_SCORE = 7.5
MEDIUM_SCORE = 4.0
CRITICAL_SHARE = 1 / 8
HIGH_SHARE = 0.4
MIN_HIGH_SLOTS = 3
CRITICAL_TYPES = {"bug", "improvement"}
#: Severities that may be Critical, in the order the Critical slots are offered to them.
CRITICAL_SEVERITIES = ("critical", "major")
_ORDER = ["low", "medium", "high", "critical"]

PLAN_COLUMN = re.compile(r"plan|tier|subscription", re.IGNORECASE)
RATING_COLUMN = re.compile(r"^(rating|stars?|score)$|_rating$|rating_", re.IGNORECASE)
_PAID_VALUE = re.compile(r"pro|paid|premium|plus|enterprise", re.IGNORECASE)


@dataclass(frozen=True)
class ItemScore:
    """One item's own facts and score, before it is ranked against the rest of the generation."""

    severity: str
    category: str
    item_type: str
    severity_weight: float
    n_evidence: int
    volume_factor: float
    paid_share: float
    low_rating_share: float
    segment_multiplier: float
    boost: float
    score: float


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
    if score >= HIGH_SCORE:
        return "high"
    if score >= MEDIUM_SCORE:
        return "medium"
    return "low"


def score_item(severity: str, category: str, item_type: str, evidence: list[EvidenceRecord]) -> ItemScore:
    n = len(evidence)
    weight = SEVERITY_WEIGHTS.get(severity, SEVERITY_WEIGHTS["moderate"])
    volume = 1 + math.log2(1 + n) / 2
    paid = sum(1 for r in evidence if (p := _plan(r)) is not None and _PAID_VALUE.search(p)) / n if n else 0.0
    low = sum(1 for r in evidence if (x := rating(r)) is not None and x <= 2) / n if n else 0.0
    multiplier = 1 + 0.5 * paid + 0.3 * low
    boost = SAFETY_BOOST if severity == "critical" and category in SAFETY_CATEGORIES else 1.0
    return ItemScore(
        severity=severity, category=category, item_type=item_type, severity_weight=weight, n_evidence=n,
        volume_factor=volume, paid_share=paid, low_rating_share=low, segment_multiplier=multiplier,
        boost=boost, score=round(weight * volume * multiplier * boost, 4),
    )


def slots(n_items: int) -> tuple[int, int]:
    """How many items of a generation may be critical, and critical or high together."""
    critical = max(1, math.floor(n_items * CRITICAL_SHARE + 0.5))
    high = max(MIN_HIGH_SLOTS, math.floor(n_items * HIGH_SHARE + 0.5))
    return critical, high


def critical_eligible(item: ItemScore) -> bool:
    """Critical is the model's call on impact: a live defect or broken workflow it judged
    critical or major, with the evidence of at least one critical-severity comment."""
    return item.item_type in CRITICAL_TYPES and item.severity in CRITICAL_SEVERITIES and item.score >= CRITICAL_SCORE


def is_emergency(item: ItemScore) -> bool:
    """A genuine emergency (E1): critical severity in a safety category, critical-eligible."""
    return critical_eligible(item) and item.severity == "critical" and item.category in SAFETY_CATEGORIES


class _Ration:
    """A limited number of slots handed out from the highest score down; an item tied with the
    last one admitted gets in too."""

    def __init__(self, size: int) -> None:
        self.size, self.used, self.last_score = size, 0, None

    def available(self, score: float) -> bool:
        return self.used < self.size or score == self.last_score

    def take(self, score: float) -> None:
        self.used, self.last_score = self.used + 1, score


def _critical(items: list[ItemScore], n_slots: int) -> dict[int, str]:
    """Which items are Critical, by index, and the rule that made each one (R1 or E1)."""
    chosen: dict[int, str] = {}
    for severity in CRITICAL_SEVERITIES:
        # Each severity is rationed on its own scores, so a tie only shares a slot within it.
        ration = _Ration(n_slots - len(chosen))
        tier = [i for i, item in enumerate(items) if critical_eligible(item) and item.severity == severity]
        for index in sorted(tier, key=lambda i: items[i].score, reverse=True):
            if not ration.available(items[index].score):
                break
            ration.take(items[index].score)
            chosen[index] = "R1"
    emergencies = [i for i, item in enumerate(items) if is_emergency(item)]
    if emergencies and not any(i in chosen for i in emergencies):
        # Every slot went to a higher-scoring critical-severity item; the top emergency (and any
        # tied with it) takes one more.
        top = max(items[i].score for i in emergencies)
        chosen.update({i: "E1" for i in emergencies if items[i].score == top})
    return chosen


def _caps(item: ItemScore) -> list[tuple[str, str]]:
    """The type caps (C2, C3) as ``(rule, highest allowed priority)``."""
    caps = []
    if item.item_type == "strength":
        caps.append(("C2", "low"))
    if item.item_type == "feature_request":
        caps.append(("C3", "high"))
    return caps


def prioritize(items: list[ItemScore]) -> list[tuple[str, PriorityBreakdown]]:
    """Priorities for one whole generation, in the order given. Must see the final batch (after
    evidence validation and merging): the rationing is relative to it."""
    critical_slots, high_slots = slots(len(items))
    critical = _critical(items, critical_slots)
    high = _Ration(high_slots)
    high.used = len(critical)  # Critical items count against the critical + high cap first.
    order = sorted(range(len(items)), key=lambda i: items[i].score, reverse=True)
    results: dict[int, tuple[str, PriorityBreakdown]] = {}
    for position, index in enumerate(order, start=1):
        item = items[index]
        applied: list[str] = []
        if index in critical:
            priority = "critical"
            applied.append(critical[index])
        else:
            priority = band(item.score)
            if priority == "high" and not high.available(item.score):
                priority = "medium"
                applied.append("R2")
            for rule, ceiling in _caps(item):
                if _rank(priority) > _rank(ceiling):
                    priority = ceiling
                    applied.append(rule)
            if priority == "high":
                high.take(item.score)
        context = _Context(position, len(items), critical_slots, high_slots)
        results[index] = (priority, breakdown(item, priority, applied, context))
    return [results[i] for i in range(len(items))]


# --- Explanation ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Context:
    position: int
    n_items: int
    critical_slots: int
    high_slots: int


_TYPE_LABELS = {"bug": "bug", "improvement": "improvement", "feature_request": "feature request", "strength": "strength"}


def _score_text(item: ItemScore) -> str:
    boost = f" x safety boost {item.boost:g} (critical {item.category.replace('_', ' ')})" if item.boost != 1 else ""
    return (
        f"{item.severity} severity (weight {item.severity_weight:g}) x volume factor {item.volume_factor:.2f} "
        f"from {item.n_evidence} comment(s) x segment multiplier {item.segment_multiplier:.2f} "
        f"(paid share {item.paid_share:.0%}, low-rating share {item.low_rating_share:.0%}){boost} "
        f"= score {item.score:.1f}"
    )


def _band_text(item: ItemScore) -> str:
    if item.score >= HIGH_SCORE:
        return f"at least {HIGH_SCORE:g}, the high band"
    if item.score >= MEDIUM_SCORE:
        return f"at least {MEDIUM_SCORE:g}, the medium band"
    return f"under {MEDIUM_SCORE:g}, the low band"


def _not_critical_reason(item: ItemScore, ctx: _Context) -> str:
    """Why a high-band item is not critical, if it ended high."""
    if item.item_type not in CRITICAL_TYPES:
        return f"Critical is only for bugs and improvements, not a {_TYPE_LABELS.get(item.item_type, item.item_type)}"
    if item.severity not in CRITICAL_SEVERITIES:
        return f"Critical needs critical or major severity, not {item.severity}"
    if item.score < CRITICAL_SCORE:
        return f"Critical needs a score of at least {CRITICAL_SCORE:g}"
    if item.severity == "critical":
        return f"the {ctx.critical_slots} Critical slot(s) of this generation went to higher-scoring critical-severity items"
    return (
        f"the {ctx.critical_slots} Critical slot(s) of this generation went to critical-severity items first, "
        "then to higher-scoring major ones"
    )


_RULE_TEXT = {
    "R1": (
        "Critical goes to the top {critical_slots} bug(s)/improvement(s) of this generation scoring at least "
        "{critical_score:g}, critical-severity ones first, then major ones, and this is one"
    ),
    "E1": (
        "A critical-severity {category} issue scoring at least {critical_score:g} is an emergency and always "
        "gets Critical, so it takes a slot beyond the {critical_slots} of this generation"
    ),
    "R2": "High is limited to the top {high_slots} items of this generation, so it is medium",
    "C2": "Praise is informational, so low",
    "C3": "A feature request is at most high",
}


def breakdown(item: ItemScore, priority: str, applied: list[str], ctx: _Context) -> PriorityBreakdown:
    sentences = [f"{_score_text(item)}: {_band_text(item)}.", f"Ranked {ctx.position} of {ctx.n_items} in this generation."]
    if priority == "high" and band(item.score) == "high":
        sentences.append(f"High, not critical: {_not_critical_reason(item, ctx)}.")
    fields = {
        "high_slots": ctx.high_slots, "critical_slots": ctx.critical_slots, "critical_score": CRITICAL_SCORE,
        "category": item.category.replace("_", " "),
    }
    sentences += [_RULE_TEXT[rule].format(**fields) + "." for rule in applied if rule in _RULE_TEXT]
    rules = (["S1"] if item.boost != 1 else []) + applied
    suffix = f" ({', '.join(rules)} applied)" if rules else ""
    sentences.append(f"-> {priority} priority{suffix}.")
    return PriorityBreakdown(
        severity=item.severity,
        severity_weight=item.severity_weight,
        n_evidence=item.n_evidence,
        volume_factor=round(item.volume_factor, 4),
        paid_share=round(item.paid_share, 4),
        low_rating_share=round(item.low_rating_share, 4),
        segment_multiplier=round(item.segment_multiplier, 4),
        score=item.score,
        floors_caps_applied=rules,
        explanation=" ".join(sentences),
    )
