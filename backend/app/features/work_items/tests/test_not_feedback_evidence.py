"""Work-item evidence leaves out comments the analysis flagged as not customer feedback."""

from __future__ import annotations

import uuid

from app.features.analysis import ExtractionInfo, FeatureSentiment
from app.features.work_items.generation.pipeline import build_themes


def test_work_item_evidence_skips_non_feedback():
    def extraction(text: str, *, is_feedback: bool) -> ExtractionInfo:
        return ExtractionInfo(
            feedback_item_id=uuid.uuid4(), text=text, attributes={}, sentiment="negative",
            features=(FeatureSentiment("delivery_time", "negative", "high"),), is_feedback=is_feedback,
        )

    records, themes = build_themes(
        [extraction("Late again", is_feedback=True), extraction("Agent: escalated your late order", is_feedback=False)],
        [{"key": "delivery_time", "name": "Delivery Time"}],
    )

    assert [r.text for r in records.values()] == ["Late again"]
    assert [(t.key, len(t.refs)) for t in themes] == [("delivery_time", 1)]
