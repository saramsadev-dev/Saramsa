"""Collapsing near-duplicate evidence on one work item, by code (no model calls).

The same ticket often reaches us several times with tiny edits: re-sent with a greeting, a typo
fixed, a sentence added, or cut short by an export. Counted separately, those copies inflate the
"N comments say this" line and the evidence volume behind priority. Each item's cited comments
are clustered greedily, longest first; the most complete copy (the longest) represents a cluster
and records how many copies it absorbed.

Two comments are the same piece of evidence when
- they are the same feedback item, or
- the same known author posted roughly the same thing, or
- no differing authors are known and their texts are near-identical after normalisation (case,
  punctuation, whitespace, greetings and sign-offs), allowing typos and one being a truncated or
  prefixed copy of the other.

Short comments ("app is slow") are never collapsed on text alone: different people plausibly
write the same few words, and each of them is real evidence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from app.features.work_items.generation.schemas import EvidenceRecord

#: Within the stretch two texts share, the share of characters that match (character level, so a
#: typo costs a character, not a word). See ``shared_core``. Copies of one ticket with typos, a
#: new opening line or a cut-off ending score 0.97+; different complaints about the same feature,
#: even ones opening with the same sentence, score under 0.75.
NEAR_DUPLICATE_THRESHOLD = 0.9
#: How much of the shorter text that shared stretch must span. A copy that is both cut short and
#: given an opening line still spans ~0.7 of it; a single sentence in common spans much less.
MIN_COVERAGE = 0.6
#: Common runs shorter than this are coincidence ("the ", "s a"), not shared text.
MIN_COMMON_RUN = 4
#: The shorter text must be at least this share of the longer one; a sentence inside a long,
#: broader comment is a different comment that happens to repeat a point.
CONTAINMENT_MIN_SHARE = 0.5
#: Cheap word-pair check (overlap coefficient) that skips the slow character comparison for pairs
#: that plainly differ, which is nearly all of them. Loose on purpose: a typo breaks two pairs and
#: an opening line or cut-off ending leaves pairs unshared, so real copies can score ~0.6.
BIGRAM_PREFILTER = 0.4
#: Below this many words, texts alone never make two comments duplicates.
MIN_FUZZY_TOKENS = 8
#: The same author restating a point in other words: looser than for strangers' comments.
SAME_AUTHOR_OVERLAP = 0.6

_GREETING = re.compile(
    r"^\s*(?:hi|hello|hey|dear|greetings|good\s+(?:morning|afternoon|evening|day))\b(?:\s+\w+){0,2}\s*[,!.:\-]+\s*",
    re.IGNORECASE,
)
_SIGN_OFF = re.compile(
    r"(?:^|[.!?,\n])\s*(?:thanks|thank\s+you|thx|cheers|regards|best\s+regards|kind\s+regards|all\s+the\s+best|sincerely)"
    r"\b[\s,.!]*(?:\w+[\s,.!]*){0,3}$",
    re.IGNORECASE,
)
_NON_WORD = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True)
class _Prepared:
    record: EvidenceRecord
    norm: str
    word_count: int
    tokens: frozenset[str]
    #: Adjacent word pairs: unlike single words, they keep word order, so two comments drawn from
    #: the same small vocabulary rarely share many by chance.
    bigrams: frozenset[tuple[str, str]]
    author: str | None


def normalise(text: str) -> str:
    """Lowercase words only, without the greeting and sign-off that vary between copies."""
    body = _SIGN_OFF.sub("", _GREETING.sub("", text or ""))
    return _NON_WORD.sub(" ", body.lower()).strip()


def _prepare(record: EvidenceRecord) -> _Prepared:
    """Everything the comparisons need, computed once per record rather than once per pair."""
    norm = normalise(record.text)
    words = norm.split()
    return _Prepared(
        record=record,
        norm=norm,
        word_count=len(words),
        tokens=frozenset(words),
        bigrams=frozenset(zip(words, words[1:])),
        author=(record.author or "").strip().casefold() or None,
    )


def _overlap(a: frozenset, b: frozenset) -> float:
    """Overlap coefficient: 1.0 when one set contains the other (a truncated copy)."""
    smaller = min(len(a), len(b))
    return len(a & b) / smaller if smaller else 0.0


def shared_core(short: str, long: str) -> tuple[float, float]:
    """``(similarity, coverage)`` of the stretch the two texts have in common.

    The aligned stretch runs from the first to the last common run of characters. Inside it,
    ``similarity`` is the share that matches (a typo costs a character); ``coverage`` is how much
    of ``short`` the stretch spans. Text outside it, at either end, is what truncation or an added
    opening line leaves behind, so it does not count against similarity."""
    matcher = SequenceMatcher(None, short, long, autojunk=False)
    blocks = [b for b in matcher.get_matching_blocks() if b.size >= MIN_COMMON_RUN]
    if not blocks:
        return 0.0, 0.0
    span_short = blocks[-1].a + blocks[-1].size - blocks[0].a
    span_long = blocks[-1].b + blocks[-1].size - blocks[0].b
    matched = sum(b.size for b in blocks)
    return matched / max(span_short, span_long), span_short / len(short)


def _near_identical(a: _Prepared, b: _Prepared) -> bool:
    """Whether two comments' texts are one comment with small edits (typos, truncation, a prefix)."""
    short, long = sorted((a, b), key=lambda p: len(p.norm))
    if not short.norm or short.word_count < MIN_FUZZY_TOKENS:
        return False
    if short.norm == long.norm:
        return True
    if len(short.norm) < CONTAINMENT_MIN_SHARE * len(long.norm) or _overlap(short.bigrams, long.bigrams) < BIGRAM_PREFILTER:
        return False
    similarity, coverage = shared_core(short.norm, long.norm)
    return similarity >= NEAR_DUPLICATE_THRESHOLD and coverage >= MIN_COVERAGE


def _same_evidence(a: _Prepared, b: _Prepared) -> bool:
    if a.record.feedback_item_id == b.record.feedback_item_id:
        return True
    if a.author and b.author:
        if a.author != b.author:
            return False  # two known people are two pieces of evidence, however alike
        return a.norm == b.norm or _overlap(a.tokens, b.tokens) >= SAME_AUTHOR_OVERLAP
    return _near_identical(a, b)


def dedupe_evidence(records: list[EvidenceRecord]) -> tuple[list[EvidenceRecord], dict[str, int]]:
    """The distinct pieces of evidence among ``records`` (in first-seen order, each represented by
    its most complete copy) and, by representative ``ref``, how many copies each absorbed."""
    prepared = [_prepare(r) for r in records]
    # Longest first, so a cluster's representative is its most complete copy.
    by_completeness = sorted(range(len(prepared)), key=lambda i: (-len(prepared[i].record.text), i))
    clusters: list[list[int]] = []
    for index in by_completeness:
        # Any member, not just the representative: a cut-off copy and a prefixed copy may each
        # match the original but not each other.
        home = next((c for c in clusters if any(_same_evidence(prepared[m], prepared[index]) for m in c)), None)
        if home is None:
            clusters.append([index])
        else:
            home.append(index)
    clusters.sort(key=min)  # back to the order the evidence was cited in
    kept = [prepared[c[0]].record for c in clusters]
    absorbed = {prepared[c[0]].record.ref: len(c) - 1 for c in clusters if len(c) > 1}
    return kept, absorbed
