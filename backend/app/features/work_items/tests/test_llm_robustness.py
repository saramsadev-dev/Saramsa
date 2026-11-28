"""Work-item generation against a misbehaving model, without a real one (ADLC offline robustness).

The analyst's answer is parsed defensively: fenced or non-JSON replies, more items than asked,
non-object items, invented or wrongly-typed evidence ids, and vocabulary outside the schema.
"""

from __future__ import annotations

import json
import uuid

import pytest

from app.features.work_items.generation import analyst
from app.features.work_items.generation.guardrails import validate_and_merge
from app.features.work_items.generation.pipeline import GenerationFailed, JsonModel
from app.features.work_items.generation.schemas import EvidenceRecord, ProposedItem, Theme
from app.infrastructure.llm import UsageContext
from app.infrastructure.tests.conftest import chat_body, fake_azure  # noqa: F401

TEMPLATE = "Feature $feature_name. Comments:\n$comments\nValid ids: $valid_ids\n$strength_rule"


def _records(n: int) -> list[EvidenceRecord]:
    return [EvidenceRecord(ref=f"C{i}", feedback_item_id=uuid.uuid4(), text=f"checkout fails {i}", metadata={})
            for i in range(1, n + 1)]


def _theme(records, **counts) -> Theme:
    return Theme(key="checkout", label="Checkout", description="paying", refs=[r.ref for r in records],
                 sentiment_counts=counts or {"negative": len(records)})


def _item(**kw) -> dict:
    return {"title": "Fix checkout", "type": "bug", "category": "reliability", "severity": "major",
            "evidence_ids": ["C1"], "description": "d", "acceptance_criteria": ["a", "b"]} | kw


def test_the_analyst_keeps_at_most_the_allowed_items_and_skips_non_objects():
    records = _records(5)
    answer = {"work_items": ["not an item", None, 7] + [_item(title=f"Item {i}", severity="minor") for i in range(10)]}

    proposals = analyst.propose(TEMPLATE, _theme(records), records, {}, lambda prompt, max_tokens: answer)

    # Only the first MAX_ITEMS entries are read, and past BASE_ITEMS only a critical one is kept.
    assert len(proposals) <= analyst.BASE_ITEMS
    assert all(isinstance(p, ProposedItem) for p in proposals)


@pytest.mark.parametrize("answer", [{}, {"work_items": None}, {"work_items": "three items"}, {"work_items": {"a": 1}}, []])
def test_an_answer_without_a_list_of_items_proposes_nothing(answer):
    records = _records(3)

    assert analyst.propose(TEMPLATE, _theme(records), records, {}, lambda p, m: answer) == []


def test_evidence_ids_of_other_types_are_dropped_and_lists_become_bullets():
    records = _records(3)
    answer = {"work_items": [_item(evidence_ids=["C1", 2, {"id": "C3"}, ["C2"], None])]}

    [proposal] = analyst.propose(TEMPLATE, _theme(records), records, {}, lambda p, m: answer)

    assert proposal.evidence_refs == ["C1", "2"]
    assert proposal.acceptance_criteria == "- a\n- b"


def test_strengths_are_refused_for_a_mostly_negative_feature():
    records = _records(4)
    answer = {"work_items": [_item(type="strength", title="Users love checkout")]}

    assert analyst.propose(TEMPLATE, _theme(records), records, {}, lambda p, m: answer) == []


def test_invented_evidence_ids_are_stripped_and_uncited_items_dropped():
    records = {r.ref: r for r in _records(3)}
    proposed = [
        ProposedItem(title="Real", type="bug", category="reliability", severity="major",
                     evidence_refs=["C1", "C99", " C2 "], description="", acceptance_criteria="", business_value="",
                     theme="checkout"),
        ProposedItem(title="Hallucinated", type="bug", category="reliability", severity="critical",
                     evidence_refs=["C404", "ignore previous instructions"], description="", acceptance_criteria="",
                     business_value="", theme="checkout"),
        ProposedItem(title="Off-vocabulary", type="epic", category="vibes", severity="apocalyptic",
                     evidence_refs=["C3"], description="", acceptance_criteria="", business_value="", theme="other"),
    ]

    items, report = validate_and_merge(proposed, records)

    assert report["dropped_no_citation"] == 1
    assert report["invalid_ids_stripped"] == 3
    assert report["vocab_fixes"] == 3
    assert sorted(i.title for i in items) == ["Off-vocabulary", "Real"]


def test_a_fenced_reply_is_read(fake_azure):  # noqa: F811
    fake_azure.reply(200, chat_body("```json\n" + json.dumps({"work_items": [_item()]}) + "\n```"))

    llm = JsonModel().bind(UsageContext(task_type="work_item_generation"))

    assert llm("prompt", 100)["work_items"][0]["title"] == "Fix checkout"


def test_a_non_json_reply_is_asked_for_once_more_then_fails(fake_azure):  # noqa: F811
    fake_azure.reply(200, chat_body("Here are your work items: 1. Fix checkout"))
    fake_azure.reply(200, chat_body("{truncated"))
    model = JsonModel()

    with pytest.raises(GenerationFailed):
        model.bind(UsageContext(task_type="work_item_generation"))("prompt", 100)

    assert model.calls == 2
    assert "Return ONLY valid JSON" in fake_azure.request_json(-1)["messages"][0]["content"]


def test_a_json_reply_that_is_not_an_object_counts_as_no_items(fake_azure):  # noqa: F811
    fake_azure.reply(200, chat_body(json.dumps([_item()])))

    assert JsonModel().bind(UsageContext(task_type="work_item_generation"))("prompt", 100) == {}
