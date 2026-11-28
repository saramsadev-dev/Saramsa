"""Collapsing near-duplicate evidence on a work item (``generation.dedupe``), without a model."""

from __future__ import annotations

import uuid

from app.features.work_items.generation.dedupe import dedupe_evidence, normalise
from app.features.work_items.generation.guardrails import validate_and_merge
from app.features.work_items.generation.schemas import EvidenceRecord, ProposedItem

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


def _records(*texts: str, authors: tuple[str | None, ...] | None = None) -> list[EvidenceRecord]:
    authors = authors or (None,) * len(texts)
    return [
        EvidenceRecord(ref=f"C{i}", feedback_item_id=uuid.uuid4(), text=t, metadata={}, author=a)
        for i, (t, a) in enumerate(zip(texts, authors, strict=True), start=1)
    ]


def test_copies_of_one_ticket_collapse_to_the_most_complete_quote():
    records = _records(SCOPE_PREFIXED, SCOPE, SCOPE_GREETED)

    kept, duplicates = dedupe_evidence(records)

    longest = max(records, key=lambda r: len(r.text))
    assert kept == [longest]
    assert duplicates == {longest.ref: 2}


def test_different_complaints_about_the_same_feature_are_kept_apart():
    records = _records(SCOPE, INSTALL_FAILS, PICK_REPOS, GITLAB, TIMEOUT)

    kept, duplicates = dedupe_evidence(records)

    assert kept == records  # all distinct, in the order they were cited
    assert duplicates == {}


def test_short_comments_are_not_collapsed_on_text_alone():
    """Different people plausibly write the same few words; each is real evidence."""
    records = _records("The app is slow.", "the app is SLOW!!", "App crashes on launch")

    kept, _ = dedupe_evidence(records)

    assert kept == records


def test_known_authors_decide_whether_two_comments_are_one():
    same_author = _records(
        "Export to CSV drops the last column every time.", "Export to CSV keeps dropping the last column", authors=("ana@x.io", "Ana@x.io ")
    )
    assert len(dedupe_evidence(same_author)[0]) == 1

    two_people = _records(SCOPE, SCOPE, authors=("ana", "ben"))
    assert len(dedupe_evidence(two_people)[0]) == 2


def test_the_same_feedback_item_cited_twice_is_one_piece_of_evidence():
    record = _records("The app is slow.")[0]
    again = EvidenceRecord(ref="C9", feedback_item_id=record.feedback_item_id, text=record.text, metadata={})

    kept, duplicates = dedupe_evidence([record, again])

    assert kept == [record] and duplicates == {record.ref: 1}


def test_normalise_drops_greetings_sign_offs_case_and_punctuation():
    assert normalise("Hi team, The export is BROKEN!!  Thanks, Ana") == "the export is broken"
    assert normalise("Hello button doesn't work") == "hello button doesn t work"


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
    assert all(e["author"] is None for e in item.evidence)
