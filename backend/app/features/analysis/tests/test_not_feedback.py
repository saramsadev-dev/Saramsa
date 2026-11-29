"""The "not feedback" flag: how the classifier's answer is read, and that flagged comments stay out
of every number a run reports."""

from __future__ import annotations

import json
import uuid

import pytest

from app.features.analysis.aggregation import Record, aggregate, mapping_rate
from app.features.analysis.classification import Classifier, parse_is_feedback
from app.features.analysis.schemas import RunResults, Totals
from app.features.product_features import ProductFeature
from app.infrastructure.llm import UsageContext

FEATURES = [
    ProductFeature(key="delivery_time", name="Delivery Time", description="", keywords=()),
    ProductFeature(key="refunds", name="Refunds", description="", keywords=()),
]


def _classifier() -> Classifier:
    return Classifier("system", FEATURES, UsageContext(task_type="test"))


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (True, True), (False, False), ("false", False), (" No ", False), ("true", True),
        (None, True), (0, True), ("maybe", True), ([], True),
    ],
)
def test_only_an_explicit_no_marks_a_comment_not_feedback(value, expected):
    assert parse_is_feedback(value) is expected


def test_the_classifier_reads_the_flag_and_defaults_to_feedback():
    classifier = _classifier()
    noise = classifier.parse(json.dumps({"matched": [], "overall_sentiment": "none", "is_feedback": False}))
    assert noise.is_feedback is False
    missing = classifier.parse(json.dumps({"matched": [], "overall_sentiment": "none"}))
    assert missing.is_feedback is True
    assert classifier.parse("not json").is_feedback is True


def test_the_classification_request_asks_for_the_flag():
    user = _classifier().messages("thanks!")[1]["content"]
    assert '"is_feedback": true|false' in user


def test_the_default_prompt_keeps_relayed_reports_and_leans_to_feedback():
    # Both guard against hiding real comments: support often forwards what a customer said, and a
    # wrong "not feedback" removes a comment from every number while a wrong "feedback" only adds one.
    from app.features.prompts import default_prompt

    prompt = default_prompt("classification")
    assert "staff member relaying what a customer said" in prompt
    assert "When unsure, answer true." in prompt


def _record(text: str, sentiment: str, keys: tuple[str, ...] = (), *, is_feedback: bool = True) -> Record:
    return Record(
        item_id=uuid.uuid4(), text=text, attributes={"channel": "slack"}, sentiment=sentiment,
        feature_keys=keys, feature_sentiments={k: sentiment for k in keys}, is_feedback=is_feedback,
    )


def test_aggregation_leaves_non_feedback_out_of_every_count():
    records = [
        _record("The courier was late again", "negative", ("delivery_time",)),
        _record("Refund came quickly, thanks", "positive", ("refunds",)),
        _record("Can you add scheduled orders?", "none"),  # opinion-free, but real feedback
        _record("alice joined the channel", "none", is_feedback=False),
        _record("We've received your ticket", "none", is_feedback=False),
        # Even a (wrong) feature match doesn't let flagged text in.
        _record("Agent: I've escalated your late delivery", "negative", ("delivery_time",), is_feedback=False),
    ]

    results = aggregate(FEATURES, records, items_total=7, failed=1)

    assert results["totals"] == {
        "items": 4, "classified": 3, "failed": 1, "mapped": 2, "unmapped": 1,
        "positive": 1, "negative": 1, "neutral": 0, "mixed": 0, "none": 1, "not_feedback": 3,
    }
    assert results["overall"]["negative"] == pytest.approx(100 / 3)
    delivery = next(f for f in results["features"] if f["key"] == "delivery_time")
    assert delivery["comment_count"] == 1
    assert delivery["sentiment_counts"] == {"positive": 0, "negative": 1, "neutral": 0, "mixed": 0, "none": 0}
    assert [s["text"] for s in delivery["sample_comments"]["negative"]] == ["The courier was late again"]
    assert results["dimensions"] == {"channel": {"slack": 3}}


def test_the_mapping_rate_ignores_non_feedback():
    records = [
        _record("The courier was late again", "negative", ("delivery_time",)),
        _record("+1", "none", is_feedback=False),
        _record("thanks!", "none", is_feedback=False),
    ]
    assert mapping_rate(records) == 1.0
    assert mapping_rate([_record("hi", "none", is_feedback=False)]) is None


def test_results_stored_before_the_flag_read_as_zero_skipped():
    old = {"items": 2, "classified": 2, "failed": 0, "mapped": 1, "unmapped": 1, "positive": 1, "negative": 0, "neutral": 1}
    assert Totals.model_validate(old).not_feedback == 0
    results = RunResults.model_validate({
        "totals": {**old, "not_feedback": 5}, "overall": {}, "features": [], "positive_keywords": [],
        "negative_keywords": [], "insights": [], "dimensions": {},
    })
    assert results.model_dump(by_alias=True)["totals"]["notFeedback"] == 5



@pytest.mark.parametrize('text', [
    'The SIP calculator is simple and effective for planning my retirement.',
    'The portfolio overlap analysis is a killer feature.',
    'The fund comparison is well-designed and makes the choice clear.',
    'Good entertainment',
    'A good atmosphere and a welcoming team.',
    'One of the best service centres I have visited for years.',
])
def test_substantive_feedback_is_rechecked_when_first_answer_says_no(monkeypatch, text):
    from types import SimpleNamespace
    from app.features.analysis import classification
    answers = iter([
        SimpleNamespace(text=json.dumps({'is_feedback': False, 'overall_sentiment': 'neutral', 'matched': []})),
        SimpleNamespace(text=json.dumps({'is_feedback': True, 'overall_sentiment': 'positive', 'matched': []})),
    ])
    calls = []
    def complete(messages, **kwargs):
        calls.append(messages)
        return next(answers)
    monkeypatch.setattr(classification, 'complete', complete)
    result = _classifier().classify(text)
    assert result.is_feedback is True
    assert result.sentiment == 'positive'
    assert len(calls) == 2


@pytest.mark.parametrize('text', ['Thanks!', '+1', 'alice joined the channel', "We've received your ticket and will reply soon."])
def test_obvious_noise_does_not_require_an_extra_model_call(monkeypatch, text):
    from types import SimpleNamespace
    from app.features.analysis import classification
    calls = []
    def complete(messages, **kwargs):
        calls.append(messages)
        return SimpleNamespace(text=json.dumps({'is_feedback': False, 'overall_sentiment': 'none', 'matched': []}))
    monkeypatch.setattr(classification, 'complete', complete)
    assert _classifier().classify(text).is_feedback is False
    assert len(calls) == 1


def test_failed_recheck_keeps_ambiguous_comment(monkeypatch):
    from types import SimpleNamespace
    from app.features.analysis import classification
    from app.infrastructure.llm import LlmError
    calls = 0
    def complete(messages, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return SimpleNamespace(text=json.dumps({'is_feedback': False, 'overall_sentiment': 'neutral', 'matched': []}))
        raise LlmError('temporary failure')
    monkeypatch.setattr(classification, 'complete', complete)
    assert _classifier().classify('The service centre treated me well.').is_feedback is True
    assert calls == 2


def test_consistent_non_feedback_decision_is_preserved(monkeypatch):
    from types import SimpleNamespace
    from app.features.analysis import classification
    monkeypatch.setattr(classification, 'complete', lambda *args, **kwargs: SimpleNamespace(
        text=json.dumps({'is_feedback': False, 'overall_sentiment': 'none', 'matched': []})))
    assert _classifier().classify('The release is scheduled for Monday.').is_feedback is False


def test_conflicting_explicit_opinion_is_retained(monkeypatch):
    from types import SimpleNamespace
    from app.features.analysis import classification
    answers = iter([
        SimpleNamespace(text=json.dumps({'is_feedback': False, 'overall_sentiment': 'positive', 'matched': []})),
        SimpleNamespace(text=json.dumps({'is_feedback': False, 'overall_sentiment': 'none', 'matched': []})),
    ])
    monkeypatch.setattr(classification, 'complete', lambda *args, **kwargs: next(answers))
    assert _classifier().classify('Good entertainment').is_feedback is True


def test_opinion_in_recheck_is_retained_even_when_flag_conflicts(monkeypatch):
    from types import SimpleNamespace
    from app.features.analysis import classification
    answers = iter([
        SimpleNamespace(text=json.dumps({'is_feedback': False, 'overall_sentiment': 'neutral', 'matched': []})),
        SimpleNamespace(text=json.dumps({'is_feedback': False, 'overall_sentiment': 'positive', 'matched': []})),
    ])
    monkeypatch.setattr(classification, 'complete', lambda *args, **kwargs: next(answers))
    result = _classifier().classify('The service was excellent.')
    assert result.is_feedback is True and result.sentiment == 'positive'
