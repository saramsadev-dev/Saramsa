"""Collapsing near-duplicate evidence on a work item (``generation.dedupe``), without a model."""

from __future__ import annotations

import random
import sys
import time
import uuid

from app.features.work_items.generation.dedupe import dedupe_evidence, normalise
from app.features.work_items.generation.guardrails import validate_and_merge
from app.features.work_items.generation.schemas import EvidenceRecord, ProposedItem
from app.features.work_items.service import merge_evidence


def _time_limit(seconds: float) -> float:
    """The wall-clock budget for a speed test. Coverage (and debuggers) trace every line and make
    pure-Python loops several times slower, so allow 4x under a tracer; the budgets still catch the
    original quadratic blow-up (110 s for 100 records)."""
    traced = sys.gettrace() is not None or "coverage" in sys.modules
    return seconds * 4 if traced else seconds

# One ticket, re-sent with edits: an opening line plus a typo plus a cut-off ending; a greeting
# plus a typo.
SCOPE = "Installing the GitHub app asks for full read/write access to every repo in our org. Our security team won't approve that. Can it be scoped to selected repos like every other tool does? I can reproduce"
SCOPE_PREFIXED = "We're evaluating you against a couple of other tools right now. Installing the GitHub app asks for full read/write acess to every repo in our org. Our security team won't approve that. Can it be scope"
SCOPE_GREETED = "Good morning, Installing teh GitHub app asks for full read/write access to every repo in our org. Our security team won't approve that. Can it be scoped to selected repos like every other tool does?"

# Different complaints about the same feature (two open with the very same sentence).
INSTALL_FAILS = "Installing the GitHub app fails with a 500 error right after I approve the permissions. Tried three times, it never finishes."
PICK_REPOS = "The GitHub app permissions screen asks for read/write access to all repositories. We only want it on two repos. Please let us pick which ones."
GITLAB = "Installing the GitHub app asks for full read/write access to every repo in our org. Could you also add GitLab support? Half of our teams are on GitLab."
TIMEOUT = "Installing the GitHub app asks for full read/write access to every repo in our org. That is fine for us, but the install keeps timing out on large orgs."

# Templated tickets from different customers: same wording, different facts.
PAYMENT_A = "Payment failed for order 1234 on 3 Nov using card ending 4242, the checkout page just shows an error and nothing happens."
PAYMENT_B = "Payment failed for order 5678 on 5 Nov using card ending 1111, the checkout page just shows an error and nothing happens."
REPORT_A = "When I try to export the monthly report to PDF on Android the app freezes and I have to force close it."
REPORT_B = "When I try to export the weekly report to PDF on iOS the app freezes and I have to force close it."


def _records(*texts: str, authors: tuple[str | None, ...] | None = None) -> list[EvidenceRecord]:
    authors = authors or (None,) * len(texts)
    return [
        EvidenceRecord(ref=f"C{i}", feedback_item_id=uuid.uuid4(), text=t, metadata={}, author=a)
        for i, (t, a) in enumerate(zip(texts, authors, strict=True), start=1)
    ]


def _absorbed_counts(duplicates: dict) -> dict[str, int]:
    return {ref: len(cluster.absorbed) for ref, cluster in duplicates.items()}


def test_copies_of_one_ticket_collapse_to_the_most_complete_quote():
    records = _records(SCOPE_PREFIXED, SCOPE, SCOPE_GREETED)

    kept, duplicates = dedupe_evidence(records)

    longest = max(records, key=lambda r: len(r.text))
    assert kept == [longest]
    assert _absorbed_counts(duplicates) == {longest.ref: 2}
    others = {r.feedback_item_id for r in records} - {longest.feedback_item_id}
    assert set(duplicates[longest.ref].duplicate_ids) == others


def test_different_complaints_about_the_same_feature_are_kept_apart():
    records = _records(SCOPE, INSTALL_FAILS, PICK_REPOS, GITLAB, TIMEOUT)

    kept, duplicates = dedupe_evidence(records)

    assert kept == records  # all distinct, in the order they were cited
    assert duplicates == {}


def test_templated_tickets_from_different_customers_stay_apart():
    """Differing numbers, IDs, dates or content words in otherwise shared text are distinct evidence."""
    for pair in ((PAYMENT_A, PAYMENT_B), (REPORT_A, REPORT_B)):
        kept, duplicates = dedupe_evidence(_records(*pair))
        assert len(kept) == 2 and duplicates == {}, pair

    one_digit = PAYMENT_A.replace("4242", "4243")
    assert len(dedupe_evidence(_records(PAYMENT_A, one_digit))[0]) == 2
    one_word = REPORT_A.replace("monthly", "weekly")
    assert len(dedupe_evidence(_records(REPORT_A, one_word))[0]) == 2
    other_format = REPORT_A.replace("PDF", "CSV")
    assert len(dedupe_evidence(_records(REPORT_A, other_format))[0]) == 2


def test_typos_greetings_sign_offs_and_truncation_still_collapse():
    typo = PAYMENT_A.replace("checkout", "chekout").replace("nothing", "notihng")
    greeted = "Hi team, " + PAYMENT_A + " Thanks, Ana"
    truncated = PAYMENT_A[:80]
    records = _records(PAYMENT_A, typo, greeted, truncated)

    kept, duplicates = dedupe_evidence(records)

    assert kept == [records[2]]  # the longest copy represents them
    [cluster] = duplicates.values()
    assert len(cluster.absorbed) == 3
    assert set(cluster.duplicate_ids) == {r.feedback_item_id for r in records[:2] + records[3:]}


def test_each_text_with_its_own_ending_or_opening_stays_apart():
    ending_a = "Installing the GitHub app asks for full read/write access to every repo in our org and we cannot approve it"
    ending_b = "Installing the GitHub app asks for full read/write access to every repo in our org and the install timed out"
    assert len(dedupe_evidence(_records(ending_a, ending_b))[0]) == 2

    opening_a = "Customer Ana reports: the GitHub app asks for full read/write access to every repo in our org"
    opening_b = "Customer Ben reports: the GitHub app asks for full read/write access to every repo in our org"
    assert len(dedupe_evidence(_records(opening_a, opening_b))[0]) == 2


def test_clusters_grow_from_their_representative_only():
    """A cut-off copy joins the original; another comment sharing that opening does not."""
    base = "The weekly digest email arrives twice every Monday morning and both copies link to an empty dashboard"
    run_on = base + " which is confusing our whole sales team"
    other_end = base + " so we stopped reading it"
    records = _records(run_on, base, other_end)

    kept, duplicates = dedupe_evidence(records)

    assert kept == [records[0], records[2]]
    assert _absorbed_counts(duplicates) == {records[0].ref: 1}


def test_short_comments_are_not_collapsed_on_text_alone():
    """Different people plausibly write the same few words; each is real evidence."""
    records = _records("The app is slow.", "the app is SLOW!!", "App crashes on launch")

    kept, _ = dedupe_evidence(records)

    assert kept == records


def test_known_authors_decide_whether_two_comments_are_one():
    same_author = _records(SCOPE, SCOPE_GREETED, authors=("ana@x.io", "Ana@x.io "))
    assert len(dedupe_evidence(same_author)[0]) == 1

    two_people = _records(SCOPE, SCOPE, authors=("ana", "ben"))
    assert len(dedupe_evidence(two_people)[0]) == 2


def test_the_same_author_gets_the_same_near_identity_test_as_strangers():
    """A known author only allows a collapse; it does not loosen what counts as a copy."""
    contained = _records("Export is broken", "Login is slow and export is broken again", authors=("ana", "ana"))
    assert len(dedupe_evidence(contained)[0]) == 2

    restated = _records(
        "Export to CSV drops the last column every time I run it.",
        "Export to CSV keeps dropping the last column, every single time.",
        authors=("ana@x.io", "Ana@x.io "),
    )
    assert len(dedupe_evidence(restated)[0]) == 2

    short_repeat = _records("The app is slow.", "The app is slow.", authors=("ana", "ana"))
    assert len(dedupe_evidence(short_repeat)[0]) == 2


def test_the_same_feedback_item_cited_twice_is_one_piece_of_evidence():
    record = _records("The app is slow.")[0]
    again = EvidenceRecord(ref="C9", feedback_item_id=record.feedback_item_id, text=record.text, metadata={})

    kept, duplicates = dedupe_evidence([record, again])

    assert kept == [record] and _absorbed_counts(duplicates) == {record.ref: 1}
    assert duplicates[record.ref].duplicate_ids == []  # an item is not its own duplicate


def test_normalise_drops_greetings_sign_offs_case_and_punctuation():
    assert normalise("Hi team, The export is BROKEN!!  Thanks, Ana") == "the export is broken"
    assert normalise("Hello button doesn't work") == "hello button doesn t work"


def test_many_long_similar_comments_are_compared_quickly():
    rng = random.Random(7)
    vocabulary = [f"word{i}" for i in range(60)]
    sentences = [" ".join(rng.choices(vocabulary, k=10)) for _ in range(40)]
    # ~150 words each, drawn from a small pool of shared sentences, plus a few real copies.
    texts = [" ".join(rng.choices(sentences, k=15)) + f" ticket {i}" for i in range(300)]
    texts += [texts[0]] * 5 + [f"Hello, {texts[1]}"]

    started = time.perf_counter()
    kept, _ = dedupe_evidence(_records(*texts))
    elapsed = time.perf_counter() - started

    assert elapsed < _time_limit(2.0), f"took {elapsed:.2f}s"
    assert len(kept) <= 300


def test_many_copies_of_one_long_template_are_compared_quickly():
    """The worst case for the alignment: every pair passes the cheap checks (looser bound)."""
    template = " ".join(f"step{i % 37} went wrong" for i in range(50))
    records = _records(*(f"{template} order {1000 + i}" for i in range(300)))

    started = time.perf_counter()
    kept, _ = dedupe_evidence(records)
    elapsed = time.perf_counter() - started

    assert elapsed < _time_limit(3.0), f"took {elapsed:.2f}s"
    assert len(kept) == 300  # different order numbers: different customers


def test_priority_volume_and_rendered_evidence_count_distinct_evidence():
    records = {r.ref: r for r in _records(SCOPE, SCOPE_PREFIXED, SCOPE_GREETED, INSTALL_FAILS)}
    proposed = ProposedItem(
        title="Scope GitHub app permissions", type="improvement", category="security", severity="major",
        evidence_refs=list(records), description="", acceptance_criteria="", business_value="", theme="github",
    )

    [item], _ = validate_and_merge([proposed], records)

    assert item.priority_breakdown.n_evidence == 2
    most_complete = max((SCOPE, SCOPE_PREFIXED, SCOPE_GREETED), key=len)
    assert [(e["quote"], e["duplicates"]) for e in item.evidence] == [(most_complete[:200], 2), (INSTALL_FAILS, 0)]
    copies = {str(r.feedback_item_id) for r in records.values() if r.text in (SCOPE, SCOPE_PREFIXED, SCOPE_GREETED) and r.text != most_complete}
    assert set(item.evidence[0]["duplicate_ids"]) == copies and item.evidence[1]["duplicate_ids"] == []
    assert all(e["author"] is None for e in item.evidence)


def _stored(text: str, duplicate_ids: tuple[uuid.UUID, ...] = ()) -> dict:
    """Evidence as saved on a work item (rows saved before ``duplicate_ids`` existed lack it)."""
    entry = {"feedback_item_id": str(uuid.uuid4()), "quote": text, "attributes": {}, "author": None, "duplicates": len(duplicate_ids)}
    if duplicate_ids:
        entry["duplicate_ids"] = [str(i) for i in duplicate_ids]
    return entry


def test_manual_merge_collapses_near_identical_quotes_across_the_two_items():
    copy_id = uuid.uuid4()
    target = [_stored(PAYMENT_A, (copy_id,)), _stored(REPORT_A)]
    already_folded = {**_stored(PAYMENT_A), "feedback_item_id": str(copy_id)}
    source = [_stored("Hi team, " + PAYMENT_A), _stored(REPORT_B), {**target[1]}, already_folded]

    merged = merge_evidence(target, source)

    # The greeted copy and the target's quote are one ticket (the longer copy represents it);
    # REPORT_B is its own comment; feedback items the target already held are not added again.
    assert [e["quote"] for e in merged] == ["Hi team, " + PAYMENT_A, REPORT_A, REPORT_B]
    payment = merged[0]
    assert payment["duplicates"] == 2
    assert set(payment["duplicate_ids"]) == {target[0]["feedback_item_id"], str(copy_id)}
    assert merged[1]["duplicates"] == 0 and merged[1]["duplicate_ids"] == []
