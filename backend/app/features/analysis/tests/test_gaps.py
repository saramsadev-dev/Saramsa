import json
import uuid
from types import SimpleNamespace

from app.features.analysis import gaps
from app.features.analysis.aggregation import Record
from app.features.product_features import ProductFeature


def row(text):
    return Record(uuid.uuid4(), text, {}, "negative", (), {})


def stub(monkeypatch, replies):
    responses = iter(replies)
    monkeypatch.setattr(gaps, "complete", lambda *args, **kwargs: SimpleNamespace(text=next(responses)))


def test_validated_assignments_reuse_known_topics_and_preserve_sentiment(monkeypatch):
    records = [row("My account logged out"), row("Notify me before billing"), row("Notify me before billing")]
    known = ProductFeature("sign_in", "Account access", "Authentication", ())
    entries = [{"id": str(r.item_id), "feature": name, "quote": r.text, "sentiment": "neutral"}
               for r, name in zip(records, ["Account access", "Trial reminders", "Trial reminders"])]
    stub(monkeypatch, [json.dumps({"assignments": entries})])
    result = gaps.resolve_gaps(records, [known], None)
    assert [f.key for f in result.additions] == ["trial_reminders"]
    assert [r.feature_keys for r in result.records] == [("sign_in",), ("trial_reminders",), ("trial_reminders",)]
    assert result.records[0].feature_sentiments == {"sign_in": "neutral"}
    assert result.records[0].sentiment == "negative"
    assert result.report["mapped"] == result.report["reviewed"] == 3


def test_invalid_output_and_uncited_mappings_leave_records_available(monkeypatch):
    record = row("Checkout crashes")
    entry = {"id": str(record.item_id), "feature": "Crash", "quote": record.text, "sentiment": "negative"}
    for response in ["invalid", "[]", json.dumps({"assignments": [
        None, {}, {**entry, "id": "invented"}, {**entry, "quote": "not present"},
        {**entry, "feature": ""}, {**entry, "sentiment": {}}, {**entry, "feature": None} ]})]:
        stub(monkeypatch, [response, response])
        result = gaps.resolve_gaps([record], [], None)
        assert result.records == [record]
        assert result.report["total"] == 1
        assert not result.additions and not result.assignments


def test_gap_assignment_persists_to_version_extractions_and_counts(setup, azure):
    original = setup.add_features()
    azure.gap_name = "Trial reminders"
    run = setup.start(setup.paste(["Delivery was late", "Warn me about trial renewal"])).json()
    assert run["status"] == "completed"
    assert run["taxonomyId"] != original["id"]
    results = run["results"]
    assert results["totals"]["mapped"] == 2 and results["totals"]["unmapped"] == 0
    assert results["gapReview"]["mapped"] == 1
    found = setup.extractions(run["id"], feature="trial_reminders").json()["items"]
    assert [r["text"] for r in found] == ["Warn me about trial renewal"]
    assert found[0]["features"][0]["name"] == "Trial reminders"

def test_retry_only_unanswered_ids_and_continue_after_bad_batch(monkeypatch):
    rows = [row("Cannot log in"), row("I need receipts"), row("Billing is slow")]
    monkeypatch.setattr(gaps, "BATCH_SIZE", 2)
    calls = []
    def complete(messages, **kwargs):
        comments = json.loads(messages[1]["content"])["comments"]
        calls.append(set(comments))
        if len(calls) == 2:
            raise ValueError("Invalid response")
        ref = next(iter(comments))
        entry = {"id": ref, "feature": "Billing" if len(calls) == 3 else "Sign in",
                 "quote": comments[ref], "sentiment": "negative"}
        return SimpleNamespace(text=json.dumps({"assignments": [entry]}))
    monkeypatch.setattr(gaps, "complete", complete)
    result = gaps.resolve_gaps(rows, [], None)
    ids = [str(r.item_id) for r in rows]
    assert calls == [set(ids[:2]), {ids[1]}, {ids[2]}]
    assert result.report["mapped"] == result.report["reviewed"] == 2

def test_null_is_rechecked_as_a_business_experience_and_uses_original_quote(monkeypatch):
    record = row("The shop\u2019s bike repairs have been reliable for years.")
    ref = str(record.item_id)
    stub(monkeypatch, [json.dumps({"assignments": [{"id": ref, "feature": None}]}),
                       json.dumps({"assignments": [{"id": ref, "feature": "Bike repair service",
                                                   "sentiment": "positive",
                                                   "quote": "shop's bike repairs"}]})])
    result = gaps.resolve_gaps([record], [], None)
    assert result.report["mapped"] == result.report["reviewed"] == 1
    assert result.report["topics"][0]["evidence"][ref] == "shop\u2019s bike repairs"
