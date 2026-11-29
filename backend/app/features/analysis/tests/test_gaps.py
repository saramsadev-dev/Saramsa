import json
from types import SimpleNamespace

from app.features.analysis import gaps


def test_malformed_reviews_leave_comments_available(monkeypatch):
    row = SimpleNamespace(item_id="1", text="Checkout crashes", is_feedback=True, feature_keys=[])
    for response in ["invalid", "[]", json.dumps({"topics": [None, {}, {"name": "Crash", "evidence": [None]}]})]:
        monkeypatch.setattr(gaps, "complete", lambda *args, **kwargs: SimpleNamespace(text=response))
        review = gaps.review_gaps([row], [], None)
        assert review["total"] == 1
        assert review["topics"] == []
        assert review["reviewed"] == int(response.startswith("{"))
