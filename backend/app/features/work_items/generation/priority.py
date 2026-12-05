"""Deterministic priority: the model never sets it. Priority is reach x severity.

The analyst model judges each item's severity, category and type from the comments; code adds how
many customers report it (reach) and who they are, then ranks the whole generation. A team acts
first on what hurts the most customers, so reach decides the top of the list; severity decides
between items of similar reach, and a few safety issues rank high on little evidence.

1. Score each item (``score_item``), on its own facts:

    customers          distinct feedback comments citing it, near-identical copies included
                       (each is a customer who said it); the citations are the analyst's plus the
                       comments outside its sample that reach attribution credited to the item
    reach              customers / the generation's feedback comments
    severity_weight    critical 4, major 2.5, moderate 1.5, minor 1
    paid_share         cited comments on a paying plan (plan value pro|paid|premium|plus|enterprise)
    low_rating_share   cited comments rated 2 or lower
    segment_multiplier 1 + 0.5 * paid_share + 0.3 * low_rating_share
    S1 safety boost    x1.25 for critical severity in data_integrity / money_movement / billing /
                       crash / security
    score              severity_weight * customers * segment_multiplier * boost  (the impact score)

   The score is linear in customers: an issue 25 customers report outranks a critical-severity one
   with 3, whatever the labels say, while severity still orders items of similar reach.

2. Prioritize the generation (``prioritize``) against reach thresholds (``PriorityPolicy``, from
   settings), each the larger of an absolute count and a share of the generation's comments, so
   they hold for a 30-comment upload and a 10,000-comment one alike:

    R1 critical   a bug or improvement of critical or major severity that at least
                  ``critical_min`` customers report; at most ``critical_max_share`` of the
                  generation's items (at least one), the highest scores first
    H1 high       at least ``high_min`` customers, severity moderate or worse; a Critical
                  candidate past the Critical slots is high
    E1 safety     a critical-severity issue in a safety category that at least
                  ``safety_min_customers`` report is at least high, whatever its reach
    M1 medium     at least two customers, or a single report of critical or major harm
    low           a single report of moderate or minor harm
    R2 high cap   critical + high together at most ``high_max_share`` of the items (at least 3),
                  the highest scores first; further high items are medium (E1 is exempt)
    C2            a strength (praise) is low: informational
    C3            a feature request is at most high

   Items with equal scores share a rationed slot, so a tie never splits across two priorities.
   Among items of the same type, severity and category, an item with at least as many customers
   and at least the score never gets a lower priority.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from app.features.work_items.generation.schemas import EvidenceRecord, PriorityBreakdown

SEVERITY_WEIGHTS = {"critical": 4.0, "major": 2.5, "moderate": 1.5, "minor": 1.0}
SAFETY_CATEGORIES = {"data_integrity", "money_movement", "billing", "crash", "security"}
SAFETY_BOOST = 1.25
CRITICAL_TYPES = {"bug", "improvement"}
#: Severities that may be Critical.
CRITICAL_SEVERITIES = ("critical", "major")
MIN_HIGH_SLOTS = 3
_ORDER = ["low", "medium", "high", "critical"]

PLAN_COLUMN = re.compile(r"plan|tier|subscription", re.IGNORECASE)
RATING_COLUMN = re.compile(r"^(rating|stars?|score)$|_rating$|rating_", re.IGNORECASE)
_PAID_VALUE = re.compile(r"pro|paid|premium|plus|enterprise", re.IGNORECASE)


@dataclass(frozen=True)
class PriorityPolicy:
    """The reach thresholds (settings ``work_item_*``). A threshold is the larger of its absolute
    count and its share of the generation's feedback comments."""

    critical_min_customers: int = 8
    critical_min_reach: float = 0.01
    high_min_customers: int = 3
    high_min_reach: float = 0.004
    critical_max_share: float = 0.10
    high_max_share: float = 0.30
    safety_min_customers: int = 2

    def critical_min(self, total_comments: int) -> int:
        return max(self.critical_min_customers, math.ceil(self.critical_min_reach * total_comments - 1e-9))

    def high_min(self, total_comments: int) -> int:
        return max(self.high_min_customers, math.ceil(self.high_min_reach * total_comments - 1e-9))

    def slots(self, n_items: int) -> tuple[int, int]:
        """How many items of a generation may be critical, and critical or high together."""
        critical = max(1, math.floor(n_items * self.critical_max_share + 1e-9))
        high = max(MIN_HIGH_SLOTS, math.floor(n_items * self.high_max_share + 0.5))
        return critical, high


@dataclass(frozen=True)
class ItemScore:
    """One item's own facts and score, before it is ranked against the rest of the generation."""

    severity: str
    category: str
    item_type: str
    severity_weight: float
    n_evidence: int
    customers: int
    total_comments: int
    reach: float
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


def score_item(
    severity: str, category: str, item_type: str, evidence: list[EvidenceRecord], *,
    customers: int | None = None, total_comments: int | None = None,
) -> ItemScore:
    """``evidence``: the item's distinct comments (near-identical copies collapsed); ``customers``:
    every comment citing it, copies included (default: the distinct ones); ``total_comments``: the
    generation's feedback comments (default: ``customers``, a reach of 100%)."""
    n = len(evidence)
    customers = max(customers if customers is not None else n, n)
    total = max(total_comments if total_comments is not None else customers, customers, 1)
    weight = SEVERITY_WEIGHTS.get(severity, SEVERITY_WEIGHTS["moderate"])
    paid = sum(1 for r in evidence if (p := _plan(r)) is not None and _PAID_VALUE.search(p)) / n if n else 0.0
    low = sum(1 for r in evidence if (x := rating(r)) is not None and x <= 2) / n if n else 0.0
    multiplier = 1 + 0.5 * paid + 0.3 * low
    boost = SAFETY_BOOST if severity == "critical" and category in SAFETY_CATEGORIES else 1.0
    return ItemScore(
        severity=severity, category=category, item_type=item_type, severity_weight=weight, n_evidence=n,
        customers=customers, total_comments=total, reach=customers / total, paid_share=paid,
        low_rating_share=low, segment_multiplier=multiplier, boost=boost,
        score=round(weight * customers * multiplier * boost, 4),
    )


def critical_eligible(item: ItemScore, policy: PriorityPolicy) -> bool:
    """A live defect or broken workflow of critical or major severity that enough customers report."""
    return (item.item_type in CRITICAL_TYPES and item.severity in CRITICAL_SEVERITIES
            and item.customers >= policy.critical_min(item.total_comments))


def is_safety(item: ItemScore, policy: PriorityPolicy) -> bool:
    """E1: a critical-severity safety issue with real evidence (several customers)."""
    return (item.severity == "critical" and item.category in SAFETY_CATEGORIES
            and item.customers >= policy.safety_min_customers and item.item_type != "strength")


def _reach_band(item: ItemScore, policy: PriorityPolicy) -> str:
    """The priority reach alone allows (before rationing and caps)."""
    if item.customers >= policy.high_min(item.total_comments) and item.severity != "minor":
        return "high"
    if item.customers >= 2 or item.severity in CRITICAL_SEVERITIES:
        return "medium"
    return "low"


class _Ration:
    """A limited number of slots handed out from the highest score down; an item tied with the
    last one admitted gets in too."""

    def __init__(self, size: int) -> None:
        self.size, self.used, self.last_score = size, 0, None

    def available(self, score: float) -> bool:
        return self.used < self.size or score == self.last_score

    def take(self, score: float) -> None:
        self.used, self.last_score = self.used + 1, score


def _caps(item: ItemScore) -> list[tuple[str, str]]:
    """The type caps (C2, C3) as ``(rule, highest allowed priority)``."""
    caps = []
    if item.item_type == "strength":
        caps.append(("C2", "low"))
    if item.item_type == "feature_request":
        caps.append(("C3", "high"))
    return caps


def prioritize(items: list[ItemScore], policy: PriorityPolicy | None = None) -> list[tuple[str, PriorityBreakdown]]:
    """Priorities for one whole generation, in the order given. Must see the final batch (after
    evidence validation and merging): the rationing is relative to it."""
    policy = policy or PriorityPolicy()
    critical_slots, high_slots = policy.slots(len(items))
    order = sorted(range(len(items)), key=lambda i: items[i].score, reverse=True)
    critical = _Ration(critical_slots)
    high = _Ration(high_slots)
    results: dict[int, tuple[str, PriorityBreakdown]] = {}
    for position, index in enumerate(order, start=1):
        item = items[index]
        applied: list[str] = []
        priority = _reach_band(item, policy)
        if priority == "high":
            applied.append("H1")
        elif priority == "medium":
            applied.append("M1")
        # The type caps come first, so a capped item never takes a rationed slot.
        for rule, ceiling in _caps(item):
            if _rank(priority) > _rank(ceiling):
                priority = ceiling
                applied.append(rule)
        missed_critical = False
        if critical_eligible(item, policy):
            if critical.available(item.score):
                critical.take(item.score)
                priority = "critical"
                applied = ["R1"]
            else:
                missed_critical = True
                priority, applied = "high", ["H1"]
        if priority in ("critical", "high"):
            if priority == "high" and not high.available(item.score):
                priority = "medium"
                applied.append("R2")
            else:
                high.take(item.score)
        if is_safety(item, policy) and _rank(priority) < _rank("high"):
            priority = "high"
            applied.append("E1")
        context = _Context(position, len(items), critical_slots, high_slots, policy, missed_critical)
        results[index] = (priority, breakdown(item, priority, applied, context))
    return [results[i] for i in range(len(items))]


# --- Explanation ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Context:
    position: int
    n_items: int
    critical_slots: int
    high_slots: int
    policy: PriorityPolicy
    missed_critical: bool


_TYPE_LABELS = {"bug": "bug", "improvement": "improvement", "feature_request": "feature request", "strength": "strength"}


def _article(item_type: str) -> str:
    return "an" if item_type == "improvement" else "a"


def customers_text(n: int) -> str:
    return f"{n} customer" if n == 1 else f"{n} customers"


def _reach_text(item: ItemScore) -> str:
    return (f"{customers_text(item.customers)} cited this ({item.reach:.1%} of the {item.total_comments} "
            f"feedback comments in this generation).")


def _score_text(item: ItemScore) -> str:
    boost = f" x safety boost {item.boost:g} (critical {item.category.replace('_', ' ')})" if item.boost != 1 else ""
    return (
        f"Impact: {item.severity} severity (weight {item.severity_weight:g}) x {customers_text(item.customers)} "
        f"x segment multiplier {item.segment_multiplier:.2f} (paid share {item.paid_share:.0%}, "
        f"low-rating share {item.low_rating_share:.0%}){boost} = score {item.score:.1f}."
    )


def _not_critical_reason(item: ItemScore, ctx: _Context) -> str | None:
    """Why an item that ended high is not critical."""
    if ctx.missed_critical:
        return f"the {ctx.critical_slots} Critical slot(s) of this generation went to higher-impact items"
    if item.item_type not in CRITICAL_TYPES:
        return f"Critical is only for bugs and improvements, not a {_TYPE_LABELS.get(item.item_type, item.item_type)}"
    if item.severity not in CRITICAL_SEVERITIES:
        return f"Critical needs critical or major severity, not {item.severity}"
    critical_min = ctx.policy.critical_min(item.total_comments)
    if item.customers < critical_min:
        return f"Critical needs at least {customers_text(critical_min)}"
    return None


def _rule_text(rule: str, item: ItemScore, ctx: _Context) -> str:
    policy = ctx.policy
    total = item.total_comments
    return {
        "R1": (f"Critical: {_article(item.item_type)} {_TYPE_LABELS.get(item.item_type, item.item_type)} of {item.severity} severity that at "
               f"least {customers_text(policy.critical_min(total))} report, among the top {ctx.critical_slots} "
               "of this generation by impact"),
        "H1": f"High: at least {customers_text(policy.high_min(total))} report it",
        "M1": ("Medium: more than one customer reports it" if item.customers >= 2
               else f"Medium: a single report, but of {item.severity} harm"),
        "E1": (f"A critical {item.category.replace('_', ' ')} issue reported by at least "
               f"{customers_text(policy.safety_min_customers)} is at least high"),
        "R2": f"High is limited to the top {ctx.high_slots} items of this generation, so it is medium",
        "C2": "Praise is informational, so low",
        "C3": "A feature request is at most high",
    }[rule]


def breakdown(item: ItemScore, priority: str, applied: list[str], ctx: _Context) -> PriorityBreakdown:
    sentences = [_reach_text(item), _score_text(item), f"Ranked {ctx.position} of {ctx.n_items} in this generation by impact."]
    sentences += [_rule_text(rule, item, ctx) + "." for rule in applied]
    if not applied and priority == "low":
        sentences.append("Low: a single report of " + item.severity + " harm.")
    if priority == "high" and (reason := _not_critical_reason(item, ctx)):
        sentences.append(f"High, not critical: {reason}.")
    rules = (["S1"] if item.boost != 1 else []) + applied
    suffix = f" ({', '.join(rules)} applied)" if rules else ""
    sentences.append(f"-> {priority} priority{suffix}.")
    return PriorityBreakdown(
        severity=item.severity,
        severity_weight=item.severity_weight,
        n_evidence=item.n_evidence,
        volume_factor=float(item.customers),
        paid_share=round(item.paid_share, 4),
        low_rating_share=round(item.low_rating_share, 4),
        segment_multiplier=round(item.segment_multiplier, 4),
        score=item.score,
        floors_caps_applied=rules,
        explanation=" ".join(sentences),
        customer_count=item.customers,
        reach=round(item.reach, 6),
        total_comments=item.total_comments,
    )
