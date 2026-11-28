"""Two real generations whose priorities were mostly Critical under fixed score thresholds.

Each row is ``(type, severity, category, n_evidence, n_paid, n_low_rating)``; ``evidence`` turns it
into the comments the scorer sees.

``APP_REVIEWS``: 1,000 app reviews, 22 items. The counts and segment shares reproduce the scores
of the real run (fixed thresholds made it 15 critical / 2 high / 2 medium / 3 low). Categories
were not in the report; the critical-severity bugs are given plausible ones.

``SUPPORT_TICKETS``: 25 support-ticket items with plan data (fixed thresholds made it 7 critical /
7 high / 11 medium), including the inversion that was reported: a 4-comment billing bug at score
10.80 made critical by the F1 floor while a 21-comment bug at 10.84 stayed high.
"""

from __future__ import annotations

import uuid

from app.features.work_items.generation.schemas import EvidenceRecord

APP_REVIEWS = [
    ("bug", "critical", "crash", 84, 0, 71),
    ("bug", "critical", "crash", 72, 0, 59),
    ("bug", "critical", "reliability", 50, 0, 39),
    ("bug", "critical", "data_integrity", 35, 0, 31),
    ("bug", "critical", "reliability", 24, 0, 24),
    ("bug", "critical", "performance", 25, 0, 19),
    ("improvement", "major", "ux", 88, 0, 76),
    ("improvement", "major", "ux", 55, 0, 45),
    ("bug", "critical", "reliability", 10, 0, 10),
    ("improvement", "major", "performance", 45, 0, 36),
    ("bug", "critical", "reliability", 8, 0, 8),
    ("bug", "critical", "performance", 8, 0, 8),
    ("bug", "critical", "reliability", 6, 0, 6),
    ("bug", "major", "reliability", 22, 0, 18),
    ("bug", "critical", "crash", 4, 0, 3),
    ("bug", "critical", "reliability", 4, 0, 4),
    ("bug", "major", "ux", 4, 0, 4),
    ("improvement", "major", "ux", 3, 0, 2),
    ("feature_request", "moderate", "feature_gap", 11, 0, 0),
    ("feature_request", "moderate", "feature_gap", 2, 0, 0),
    ("feature_request", "moderate", "feature_gap", 2, 0, 0),
    ("feature_request", "moderate", "feature_gap", 1, 0, 0),
]

SUPPORT_TICKETS = [
    ("bug", "critical", "billing", 12, 6, 0),
    ("bug", "critical", "money_movement", 8, 4, 0),
    ("bug", "critical", "data_integrity", 6, 2, 0),
    ("bug", "critical", "billing", 4, 2, 0),  # 10.80: F1 made it critical...
    ("bug", "critical", "security", 2, 0, 0),
    ("bug", "major", "reliability", 30, 12, 0),
    ("improvement", "major", "ux", 40, 10, 0),
    ("bug", "major", "reliability", 21, 5, 0),  # ...while this one, at 10.84, stayed high.
    ("bug", "major", "performance", 15, 4, 0),
    ("bug", "critical", "crash", 1, 0, 0),
    ("improvement", "major", "support", 10, 3, 0),
    ("feature_request", "major", "feature_gap", 25, 10, 0),
    ("bug", "major", "performance", 6, 1, 0),
    ("improvement", "moderate", "ux", 30, 6, 0),
    ("improvement", "major", "ux", 3, 0, 0),
    ("bug", "moderate", "reliability", 8, 2, 0),
    ("improvement", "moderate", "support", 12, 2, 0),
    ("feature_request", "moderate", "feature_gap", 9, 3, 0),
    ("feature_request", "moderate", "feature_gap", 5, 0, 0),
    ("improvement", "moderate", "ux", 4, 0, 0),
    ("bug", "major", "reliability", 1, 1, 0),
    ("bug", "moderate", "performance", 3, 0, 0),
    ("improvement", "moderate", "ux", 6, 0, 0),
    ("feature_request", "moderate", "pricing", 3, 1, 0),
    ("improvement", "major", "support", 2, 0, 0),
]


def evidence(n: int, n_paid: int = 0, n_low: int = 0) -> list[EvidenceRecord]:
    """``n`` comments, the first ``n_paid`` on a Pro plan and the first ``n_low`` rated 1 (others 4).
    Ratings are only attached when some are low, so a batch without ratings has none."""
    records = []
    for i in range(n):
        metadata = {"plan": "Pro" if i < n_paid else "Free"}
        if n_low:
            metadata["rating"] = "1" if i < n_low else "4"
        records.append(EvidenceRecord(ref=f"C{i}", feedback_item_id=uuid.uuid4(), text=f"comment {i}", metadata=metadata))
    return records
