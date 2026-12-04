"""Condensing near-duplicate drafts: candidate groups by code, confirmation by a bounded number of
model calls, and the merge (evidence and acceptance criteria unioned, priority recomputed)."""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path

import pytest

from app.features.analysis import ExtractionInfo
from app.features.prompts import default_prompt
from app.features.work_items.generation import condense
from app.features.work_items.generation.guardrails import validate_and_merge
from app.features.work_items.generation.pipeline import generate
from app.features.work_items.generation.schemas import EvidenceRecord, ProposedItem

_DATA = Path(__file__).parent / "data" / "condense_drafts.json"


def _real() -> tuple[list[ProposedItem], dict[str, EvidenceRecord]]:
    """Drafts of eight features of a real staging generation (synthetic app reviews)."""
    records: dict[str, EvidenceRecord] = {}
    items = []
    for row in json.loads(_DATA.read_text(encoding="utf-8"))["drafts"]:
        refs = []
        for e in row["evidence"]:
            for fid in [e["id"], *e["copies"]]:
                records.setdefault(fid, EvidenceRecord(ref=fid, feedback_item_id=uuid.UUID(fid), text=e["quote"], metadata={}))
                refs.append(fid)
        items.append(ProposedItem(
            title=row["title"], type=row["type"], category=row["category"], severity=row["severity"],
            evidence_refs=list(dict.fromkeys(refs)), description=row["description"],
            acceptance_criteria=row["acceptance_criteria"], business_value="", theme=row["feature"],
        ))
    return items, records


def _titles(items, group) -> set[str]:
    return {items[i].title for i in group}


def _group_of(items, groups, title) -> set[str]:
    index = next(i for i, item in enumerate(items) if item.title == title)
    return next((_titles(items, g) for g in groups if index in g), {title})


SEARCH_FREEZE = {
    "Prevent the app from freezing while typing in search",
    "Prevent rapid search typing from freezing the app",
    "Stop search input from freezing the app",
}
PAYPAL = {"Make PayPal payment failures recoverable", "Fix PayPal payment failures"}
ETA = {
    "Keep delivery ETAs consistent with delivery progress",
    "Improve delivery-time estimates and live tracking",
    "Improve Plus delivery arrival estimates",
}
DRINKS = {"Improve drink-container leak protection", "Secure drink containers against leakage"}
EDIT_ADDRESS = {"Restore the ability to edit a delivery address", "Restore the ability to edit delivery addresses"}
CARD_DECLINED = "Explain and resolve card-decline versus bank-charge discrepancies"


def test_the_real_duplicates_are_candidates_and_different_problems_are_not():
    items, records = _real()
    groups = condense.candidate_groups(items, records)

    for duplicates in (SEARCH_FREEZE, PAYPAL, ETA, DRINKS, EDIT_ADDRESS):
        title = next(iter(duplicates))
        assert duplicates <= _group_of(items, groups, title), (duplicates, _group_of(items, groups, title))
    # A PayPal failure and a declined card are two problems: never grouped.
    assert _group_of(items, groups, "Fix PayPal payment failures") == PAYPAL
    assert _group_of(items, groups, CARD_DECLINED) & PAYPAL == set()
    # Groups stay small and never mix praise with problems.
    assert all(2 <= len(g) <= condense.MAX_GROUP_SIZE for g in groups)


def test_the_strict_decision_merges_clear_duplicates_only():
    items, records = _real()
    merged, report = condense.condense(items, records, decide=condense.strict_decision(records))

    titles = [i.title for i in merged]
    assert len(merged) == report["drafts_after"] < len(items)
    assert sum(t in PAYPAL for t in titles) == 1
    assert sum(t in SEARCH_FREEZE for t in titles) == 1
    assert sum(t in ETA for t in titles) == 1
    assert CARD_DECLINED in titles
    assert report["confirm_calls"] == 0


def _item(title: str, refs: list[str], criteria: str = "", severity: str = "moderate", theme: str = "search") -> ProposedItem:
    return ProposedItem(title=title, type="bug", category="performance", severity=severity, evidence_refs=refs,
                        description=f"{title}. Customers report it while searching.", acceptance_criteria=criteria,
                        business_value="", theme=theme)


def _records(*refs: str) -> dict[str, EvidenceRecord]:
    return {ref: EvidenceRecord(ref=ref, feedback_item_id=uuid.uuid4(), text=f"search typing freezes the app {ref}", metadata={})
            for ref in refs}


def test_a_merge_unions_evidence_and_criteria_without_repeats_and_keeps_the_first_title():
    records = _records("C1", "C2", "C3", "C4")
    a = _item("Stop search input from freezing the app", ["C1", "C2"], "- Typing stays responsive.\n- No freeze on fast typing.")
    b = _item("Prevent the app from freezing while typing in search", ["C2", "C3", "C4"],
              "- typing stays responsive\n- Results appear within a second.", severity="major")

    merged, log = condense.apply_merges([a, b], [[1, 0]], records)

    assert len(merged) == 1
    item = merged[0]
    assert item.title == b.title  # the draft listed first (the clearest) gives title and description
    assert item.evidence_refs == ["C2", "C3", "C4", "C1"]  # each comment once
    assert item.acceptance_criteria.splitlines() == [
        "- typing stays responsive", "- Results appear within a second.", "- No freeze on fast typing."]
    assert item.severity == "major"
    assert log == [{"kept": b.title, "merged": [a.title], "stage": "condense"}]


def test_priority_is_recomputed_on_the_merged_draft():
    records = _records(*(f"C{i}" for i in range(1, 9)))
    a = _item("Stop search input from freezing the app", ["C1", "C2", "C3"])
    b = _item("Prevent the app from freezing while typing in search", ["C3", "C4", "C5", "C6"])

    merged, _ = condense.apply_merges([a, b], [[0, 1]], records)
    [item], _ = validate_and_merge(merged, records, total_comments=100)

    assert item.priority_breakdown.customer_count == 6
    assert "6 customers cited this (6.0% of the 100 feedback comments" in item.priority_breakdown.explanation


class _Model:
    def __init__(self, answer=None, fail: bool = False) -> None:
        self.prompts: list[str] = []
        self.answer = answer
        self.fail = fail

    def __call__(self, prompt: str) -> dict:
        self.prompts.append(prompt)
        if self.fail:
            raise RuntimeError("model down")
        return self.answer(prompt) if callable(self.answer) else (self.answer or {"merge_groups": []})


def _pairs(n: int) -> tuple[list[ProposedItem], dict[str, EvidenceRecord]]:
    """``n`` pairs of drafts, each pair an obvious duplicate about its own subject."""
    subjects = ["search", "checkout", "login", "map", "refund", "coupon", "basket", "receipt", "rating", "photo",
                "invoice", "profile", "wishlist", "voucher", "badge", "banner", "tracking", "filter", "widget", "avatar"]
    items, records = [], {}
    for k, subject in enumerate(subjects[:n]):
        refs = [f"C{k}a", f"C{k}b"]
        for ref in refs:
            records[ref] = EvidenceRecord(ref=ref, feedback_item_id=uuid.uuid4(), text=f"the {subject} is broken", metadata={})
        for title, cited in ((f"Fix the {subject}", refs[:1]), (f"Resolve {subject} problems", refs)):
            items.append(ProposedItem(title=title, type="bug", category="reliability", severity="major", evidence_refs=cited,
                                      description=f"The {subject} fails.", acceptance_criteria="", business_value="",
                                      theme=subject))
    return items, records


def test_confirmation_calls_are_bounded_and_groups_past_the_budget_stay_separate():
    items, records = _pairs(20)
    groups = condense.candidate_groups(items, records)
    assert len(groups) == 20

    model = _Model(answer=lambda prompt: {"merge_groups": [[int(i) for i in pair] for pair in _bracketed_pairs(prompt)]})
    merged, report = condense.condense(items, records, llm=model, max_calls=2)

    assert len(model.prompts) == report["confirm_calls"] == 2
    assert report["merged_groups"] == 2 * condense.GROUPS_PER_CALL
    assert len(merged) == len(items) - 2 * condense.GROUPS_PER_CALL
    assert "a PayPal failure and a declined card are two problems" in model.prompts[0]


def _bracketed_pairs(prompt: str) -> list[list[int]]:
    """Every group of a confirmation prompt, as its draft indexes (the model confirming all)."""
    blocks = re.split(r"^Group \d+:$", prompt, flags=re.MULTILINE)[1:]
    return [[int(i) for i in re.findall(r"^\s+\[(\d+)\]", block, re.MULTILINE)] for block in blocks]


def test_no_merge_without_confirmation_or_with_invalid_answers():
    items, records = _pairs(3)

    for answer, fail in [({"merge_groups": []}, False), (None, True), ({"merge_groups": [[0, 2], [0], [99, 1], "x"]}, False)]:
        merged, report = condense.condense(items, records, llm=_Model(answer, fail), max_calls=10)
        assert len(merged) == len(items), answer  # rejected: across two groups, too small, unknown index
        assert report["candidate_groups"] == 3 and report["confirm_calls"] == 1

    merged, report = condense.condense(items, records, llm=_Model(), max_calls=0)
    assert report["confirm_calls"] == 0 and len(merged) == len(items)


@pytest.mark.parametrize("max_calls", [0, 3])
def test_generation_condenses_within_its_call_budget(max_calls):
    rows = [
        ExtractionInfo(feedback_item_id=uuid.uuid4(), text=f"Typing in search freezes the app, case {i}",
                       attributes={}, sentiment="negative", features=())
        for i in range(4)
    ]
    calls = {"confirm": 0}

    def llm(prompt: str) -> dict:
        if "Decide, for each group" in prompt:
            calls["confirm"] += 1
            return {"merge_groups": [[0, 1]]}
        if "Turn the customer feedback below into concrete work items" in prompt:
            if "Any product issue" in prompt:
                return {"work_items": []}
            return {"work_items": [
                {"title": "Stop search input from freezing the app", "type": "bug", "category": "performance",
                 "severity": "major", "evidence_ids": ["C1", "C2"], "description": "Search typing freezes the app.",
                 "acceptance_criteria": "- Typing stays responsive.", "business_value": ""},
                {"title": "Prevent the app from freezing while typing in search", "type": "bug", "category": "performance",
                 "severity": "major", "evidence_ids": ["C3", "C4"], "description": "The app freezes while typing a search.",
                 "acceptance_criteria": "- Typing stays responsive.\n- No freeze on fast typing.", "business_value": ""},
            ]}
        return {}

    result = generate(rows, [], template=default_prompt("work_items"), analyst_llm=llm, merge_llm=llm,
                      condense_max_calls=max_calls)

    assert calls["confirm"] == min(max_calls, 1)
    assert result.report["condense"]["candidate_groups"] == 1
    assert len(result.items) == (1 if max_calls else 2)
    if max_calls:
        assert result.items[0].priority_breakdown.customer_count == 4
