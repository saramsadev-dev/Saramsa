"""Values passed between the generation stages, and the model-facing vocabularies."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

#: What the analyst model may call an item (mapped to tracker types when saved).
ITEM_TYPES = ("bug", "improvement", "feature_request", "strength")
CATEGORIES = (
    "data_integrity", "money_movement", "billing", "crash", "security", "performance",
    "reliability", "ux", "pricing", "support", "feature_gap", "other",
)
SEVERITIES = ("critical", "major", "moderate", "minor")

TYPE_FALLBACK = "improvement"
CATEGORY_FALLBACK = "other"
SEVERITY_FALLBACK = "moderate"

#: Theme of the comments the run matched to no feature (they are considered too, not lost).
UNMAPPED_KEY = "__unmapped__"


@dataclass(frozen=True)
class EvidenceRecord:
    """One classified comment. ``ref`` is the short id the model cites (``C12``); the work item
    stores ``feedback_item_id``. ``author`` is who wrote it, when the source said."""

    ref: str
    feedback_item_id: uuid.UUID
    text: str
    metadata: dict[str, str]
    author: str | None = None


@dataclass
class Theme:
    """A product feature of the run (or the unmapped comments) and the comments about it."""

    key: str
    label: str
    description: str
    refs: list[str] = field(default_factory=list)
    #: Sentiment about this feature: positive / negative / neutral / mixed / none.
    sentiment_counts: dict[str, int] = field(default_factory=dict)
    sentiments_by_ref: dict[str, str] = field(default_factory=dict)


@dataclass
class ProposedItem:
    """A work item as the analyst proposed it, before the guardrails."""

    title: str
    type: str
    category: str
    severity: str
    evidence_refs: list[str]
    description: str
    acceptance_criteria: str
    business_value: str
    theme: str
    citation_only: bool = False


@dataclass(frozen=True)
class PriorityBreakdown:
    severity: str
    severity_weight: float
    n_evidence: int
    volume_factor: float
    paid_share: float
    low_rating_share: float
    segment_multiplier: float
    score: float
    floors_caps_applied: list[str]
    explanation: str
    #: Reach: distinct feedback comments citing the item (copies included), its share of the
    #: generation's feedback comments, and that total.
    customer_count: int = 0
    reach: float = 0.0
    total_comments: int = 0


@dataclass(frozen=True)
class GeneratedItem:
    title: str
    type: str
    category: str
    severity: str
    priority: str
    priority_breakdown: PriorityBreakdown
    theme: str
    evidence: list[dict]
    affected_segments: dict
    description: str
    acceptance_criteria: str
    business_value: str


@dataclass
class PipelineResult:
    items: list[GeneratedItem]
    report: dict
