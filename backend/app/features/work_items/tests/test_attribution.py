"""Reach attribution: the comments the analyst's sample left out are credited to the draft they
report (candidates by code, one confirmed draft per comment by a bounded number of model calls),
so a draft's customers and priority count them."""

from __future__ import annotations

import re
import uuid

import pytest

from app.features.analysis import ExtractionInfo, FeatureSentiment
from app.features.prompts import default_prompt
from app.features.work_items import service
from app.features.work_items.generation import attribution
from app.features.work_items.generation.attribution import PoolComment, attribute
from app.features.work_items.generation.pipeline import attribution_pool, collect_themes, generate
from app.features.work_items.generation.schemas import UNMAPPED_KEY, EvidenceRecord, ProposedItem

PAY = "Fix the pay button crash at checkout"
TRACKING = "Keep live delivery tracking up to date"
_COMMENT = re.compile(r'^\[(C\d+)\] "(.*)" -> drafts: (.*)$', re.MULTILINE)
_DRAFT = re.compile(r"^\[(D\d+)\] (.*?) \|", re.MULTILINE)


def _is_attribution(prompt: str) -> bool:
    return "no\ndraft cites yet" in prompt


def _offered(prompt: str) -> tuple[dict[str, str], list[tuple[str, str, list[str]]]]:
    """The batch's drafts (``D1 -> title``) and comments (ref, text, offered draft ids)."""
    drafts = dict(_DRAFT.findall(prompt))
    comments = [(ref, text, ids.split(", ")) for ref, text, ids in _COMMENT.findall(prompt)]
    return drafts, comments


def keyword_judge(prompt: str) -> dict:
    """A strict fake model: the offered draft whose topic the comment names, else none."""
    drafts, comments = _offered(prompt)
    answers = []
    for ref, text, ids in comments:
        topic = PAY if "pay button" in text else TRACKING if "tracking" in text else None
        answers.append({"comment": ref, "draft": next((d for d in ids if drafts.get(d) == topic), None)})
    return {"answers": answers}


def _record(ref: str, text: str, **metadata: str) -> EvidenceRecord:
    return EvidenceRecord(ref=ref, feedback_item_id=uuid.uuid4(), text=text, metadata=metadata)


def _draft(title: str, refs: list[str], theme: str = "checkout", description: str = "") -> ProposedItem:
    return ProposedItem(title=title, type="bug", category="reliability", severity="major", evidence_refs=list(refs),
                        description=description or title + ".", acceptance_criteria="", business_value="", theme=theme)


def _fixture(n_pool: int = 6) -> tuple[list[ProposedItem], dict[str, EvidenceRecord], list[PoolComment]]:
    records = {
        "C1": _record("C1", "The pay button crashes the app at checkout"),
        "C2": _record("C2", "Live delivery tracking is stuck and never updates"),
    }
    pool = []
    for i in range(n_pool):
        ref = f"C{10 + i}"
        records[ref] = _record(ref, f"Tapping the pay button at checkout crashed again, attempt {i}")
        pool.append(PoolComment(ref, frozenset({"checkout"})))
    items = [_draft(PAY, ["C1"], description="The pay button crashes the app at checkout."),
             _draft(TRACKING, ["C2"], description="Delivery tracking does not update.")]
    return items, records, pool


# --- the stage on its own ------------------------------------------------------------------------


def test_a_confirmed_comment_is_credited_to_the_draft_it_reports():
    items, records, pool = _fixture(3)

    items, report = attribute(items, records, pool, llm=keyword_judge, max_calls=5, batch_size=10)

    assert items[0].evidence_refs == ["C1", "C10", "C11", "C12"]  # after the analyst's own citation
    assert items[1].evidence_refs == ["C2"]
    assert report == {"pool": 3, "with_candidates": 3, "candidates_sent": 3, "confirmed": 3, "calls": 1, "failures": 0}


def test_invented_comment_and_draft_ids_are_ignored():
    items, records, pool = _fixture(2)

    def inventive(prompt: str) -> dict:
        return {"answers": [
            {"comment": "C999", "draft": "D1"},  # a comment that was not sent
            {"comment": "C10", "draft": "D42"},  # a draft that was not offered
            {"comment": "C11", "draft": "D1"},
            {"comment": "C11", "draft": "D2"},  # contradicts itself: ignored
            "nonsense",
        ]}

    items, report = attribute(items, records, pool, llm=inventive, max_calls=5, batch_size=10)

    assert items[0].evidence_refs == ["C1"] and items[1].evidence_refs == ["C2"]
    assert report["confirmed"] == 0 and "C999" not in records


def test_a_draft_not_offered_for_that_comment_is_not_credited():
    items, records, _ = _fixture(0)
    records["C10"] = _record("C10", "The pay button at checkout crashed")
    records["C11"] = _record("C11", "Live delivery tracking froze on the map")
    pool = [PoolComment("C10", frozenset({"checkout"})), PoolComment("C11", frozenset({"delivery"}))]
    items[1].theme = "delivery"
    offered = attribution.candidates(pool, items, records)
    assert offered == {"C10": [0], "C11": [1]}  # each comment sees its own feature's drafts only

    def crossed(prompt: str) -> dict:
        drafts, comments = _offered(prompt)
        ids = {title: d for d, title in drafts.items()}
        return {"answers": [{"comment": "C10", "draft": ids[TRACKING]}, {"comment": "C11", "draft": ids[PAY]}]}

    items, report = attribute(items, records, pool, llm=crossed, max_calls=5, batch_size=10)
    assert report["confirmed"] == 0


def test_a_comment_judged_none_adds_nothing():
    items, records, pool = _fixture(3)

    items, report = attribute(items, records, pool, llm=lambda p: {"answers": [
        {"comment": ref, "draft": None} for ref, *_ in _offered(p)[1]]}, max_calls=5, batch_size=10)

    assert [i.evidence_refs for i in items] == [["C1"], ["C2"]]
    assert report["candidates_sent"] == 3 and report["confirmed"] == 0


def test_the_call_budget_is_respected_and_zero_turns_the_stage_off():
    items, records, pool = _fixture(12)
    calls = []

    def counting(prompt: str) -> dict:
        calls.append(prompt)
        return keyword_judge(prompt)

    _, report = attribute(items, records, pool, llm=counting, max_calls=2, batch_size=5)
    assert len(calls) == 2 and report["calls"] == 2
    assert report["candidates_sent"] == 10 and report["confirmed"] == 10  # the last two are not checked

    calls.clear()
    items, records, pool = _fixture(12)
    items, report = attribute(items, records, pool, llm=counting, max_calls=0, batch_size=5)
    assert calls == [] and report["calls"] == 0 and items[0].evidence_refs == ["C1"]


def test_a_failing_batch_credits_nothing_and_the_others_still_count():
    items, records, pool = _fixture(10)
    calls = []

    def flaky(prompt: str) -> dict:
        calls.append(prompt)
        if "attempt 0" in prompt:  # the batch holding C10
            raise RuntimeError("model unavailable")
        return keyword_judge(prompt)

    items, report = attribute(items, records, pool, llm=flaky, max_calls=5, batch_size=5)

    assert report["calls"] == 2 and report["failures"] == 1 and report["confirmed"] == 5
    assert "C10" not in items[0].evidence_refs and len(items[0].evidence_refs) == 6


def test_unmapped_comments_are_matched_against_every_draft():
    items, records, _ = _fixture(0)
    items[1].theme = "delivery"
    records["C20"] = _record("C20", "Live delivery tracking never moves past 'preparing'")
    pool = [PoolComment("C20", frozenset({UNMAPPED_KEY}))]

    assert attribution.candidates(pool, items, records)["C20"][0] == 1
    items, report = attribute(items, records, pool, llm=keyword_judge, max_calls=1, batch_size=5)
    assert items[1].evidence_refs == ["C2", "C20"] and report["confirmed"] == 1


def test_a_comment_about_another_product_is_never_a_candidate():
    items, records, _ = _fixture(0)
    records["C1"] = _record("C1", "The pay button crashes the app at checkout", store_name="Downtown")
    records["C30"] = _record("C30", "The pay button crashes at checkout here too", store_name="Airport")
    assert attribution.candidates([PoolComment("C30", frozenset({"checkout"}))], items, records) == {}


def test_the_pool_holds_every_uncited_comment_complaints_first():
    def row(text, sentiment, feature=None):
        features = (FeatureSentiment(key=feature, sentiment=sentiment, confidence=None),) if feature else ()
        return ExtractionInfo(uuid.uuid4(), text, {}, sentiment, features)

    rows = [row("Love the checkout", "positive", "checkout"), row("Pay button crashed at checkout", "negative", "checkout"),
            row("The app is fine I guess", "neutral"), row("cited already", "negative", "checkout"),
            ExtractionInfo(uuid.uuid4(), "Thanks for contacting us", {}, "none", (), is_feedback=False)]
    records, themes = collect_themes(rows, [{"key": "checkout", "name": "Checkout"}])

    pool = attribution_pool(themes, [_draft(PAY, ["C4"])], records)

    assert [(c.ref, set(c.features)) for c in pool] == [
        ("C2", {"checkout"}), ("C3", {UNMAPPED_KEY}), ("C1", {"checkout"})]  # no C4 (cited), no C5 (not feedback)


# --- in a generation -----------------------------------------------------------------------------


def _rows() -> list[ExtractionInfo]:
    feature = (FeatureSentiment(key="checkout", sentiment="negative", confidence=None),)
    rows = []
    for i in range(30):
        text = (f"The pay button crashes the app at checkout, order {i:02d}" if i % 3
                else f"Live delivery tracking is stuck and never updates, order {i:02d}")
        # One length, so the sample is the first six comments (four about the pay button).
        rows.append(ExtractionInfo(uuid.uuid4(), text.ljust(70), {}, "negative", feature))
    return rows


def _model(attribution_calls: list[str], judge=keyword_judge):
    def llm(prompt: str) -> dict:
        if _is_attribution(prompt):
            attribution_calls.append(prompt)
            return judge(prompt)
        if "Turn the customer feedback below into concrete work items" in prompt:
            if "Any product issue" in prompt:
                return {"work_items": []}
            lines = re.findall(r"^\[(C\d+)\] (.*)$", prompt, re.MULTILINE)
            pay = [ref for ref, text in lines if "pay button" in text]
            tracking = [ref for ref, text in lines if "tracking" in text]
            return {"work_items": [
                {"title": PAY, "type": "bug", "category": "reliability", "severity": "major", "evidence_ids": pay,
                 "description": "The pay button crashes the app at checkout.", "acceptance_criteria": "", "business_value": ""},
                {"title": TRACKING, "type": "bug", "category": "reliability", "severity": "major", "evidence_ids": tracking,
                 "description": "Delivery tracking does not update.", "acceptance_criteria": "", "business_value": ""},
            ]}
        return {}
    return llm


def _generate(max_calls: int, judge=keyword_judge):
    calls: list[str] = []
    llm = _model(calls, judge)
    result = generate(_rows(), [{"key": "checkout", "name": "Checkout"}], template=default_prompt("work_items"),
                      analyst_llm=llm, merge_llm=llm, max_records_per_feature=6, max_coverage_records=0,
                      attribution_max_calls=max_calls, attribution_batch_size=10)
    return {item.title: item for item in result.items}, result.report, calls


def test_unsampled_comments_raise_a_drafts_customers_and_priority():
    before, report_off, calls_off = _generate(0)
    after, report, calls = _generate(5)

    assert calls_off == [] and report_off["attribution"]["calls"] == 0
    assert before[PAY].priority_breakdown.customer_count == 4  # only the sampled comments
    assert after[PAY].priority_breakdown.customer_count == 20  # every comment reporting it
    assert after[TRACKING].priority_breakdown.customer_count == 10
    assert after[PAY].priority_breakdown.score > before[PAY].priority_breakdown.score
    assert ["low", "medium", "high", "critical"].index(after[PAY].priority) > ["low", "medium", "high", "critical"].index(before[PAY].priority)
    assert report["attribution"] == {"pool": 24, "with_candidates": 24, "candidates_sent": 24, "confirmed": 24,
                                     "calls": 3, "failures": 0}


def test_stored_customer_count_equals_the_priority_breakdowns_for_an_attributed_draft():
    items, _, _ = _generate(5)

    for item in items.values():
        # What the API (and impact ordering) counts from the stored evidence is what priority used.
        assert service.customer_count(item.evidence) == item.priority_breakdown.customer_count


def test_a_generation_survives_every_attribution_call_failing():
    def broken(prompt: str) -> dict:
        raise RuntimeError("model unavailable")

    items, report, calls = _generate(5, judge=broken)

    assert len(calls) == 3 and report["attribution"]["failures"] == 3 and report["attribution"]["confirmed"] == 0
    assert items[PAY].priority_breakdown.customer_count == 4


@pytest.mark.parametrize("max_calls", [1, 2])
def test_a_generation_stays_within_its_attribution_budget(max_calls):
    _, report, calls = _generate(max_calls)
    assert len(calls) == max_calls == report["attribution"]["calls"]
    assert report["attribution"]["candidates_sent"] == 10 * max_calls
