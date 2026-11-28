"""Collapsing near-duplicate evidence on one work item, by code (no model calls).

The same ticket often reaches us several times with tiny edits: re-sent with a greeting, a typo
fixed, or cut short by an export. Counted separately, those copies inflate the "N comments say
this" line and the evidence volume behind priority. Each item's cited comments are clustered
greedily, longest first; the most complete copy (the longest) represents a cluster, and every
other comment is compared with each cluster's representative only (never with its members, so
A~B~C chains cannot grow a cluster). The representative records which copies it absorbed.

Two comments are the same piece of evidence when
- they are the same feedback item, or
- their authors are not two different known people, both have at least ``MIN_FUZZY_TOKENS``
  words, and the texts are *near-identical*: after normalisation (case, punctuation, greeting,
  sign-off) they share one stretch of words, in order, spanning most of the shorter text, and
  - inside that stretch they differ only by typo-level edits (a swapped, missing, extra or wrong
    letter in one word; a word split in two or joined; a filler word such as "the" dropped or
    added), at most one per ``WORDS_PER_EDIT`` words, and
  - outside it, only one of them has text at each end: an opening line the other lacks, or the
    rest of a comment the other was cut from (possibly mid-word), or both when one contains
    the other.

Anything else is distinct evidence: a different number, ID or date ("order 1234" / "order
5678"), a different content word ("monthly" / "weekly", "Android" / "iOS", "csv" / "tsv"), or
each text having its own opening or its own ending. A known author never loosens the test; two
different known authors are never collapsed, however alike their words.

Short comments ("app is slow") are never collapsed on text alone: different people plausibly
write the same few words, and each of them is real evidence.

Cost: a cheap word-pair overlap rules out nearly every pair; the rest are aligned by a linear
walk over at most ``MAX_COMPARED_WORDS`` words, comparing equal runs as whole slices.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

from app.features.work_items.generation.schemas import EvidenceRecord

#: Below this many words, texts alone never make two comments duplicates.
MIN_FUZZY_TOKENS = 8
#: The stretch the two texts share must span this much of the shorter one.
MIN_COVERAGE = 0.6
#: The shorter text must be at least this share of the longer one; a sentence inside a long,
#: broader comment is a different comment that happens to repeat a point.
CONTAINMENT_MIN_SHARE = 0.5
#: One typo-level edit is allowed per this many shared words (at least one).
WORDS_PER_EDIT = 8
#: Word-pair (bigram) overlap below which two texts cannot be near-identical: a set check that
#: skips the alignment for pairs that plainly differ. Safe: the shared stretch spans >= 0.6 of the
#: shorter text and each edit (one per 8 words) breaks at most three pairs.
BIGRAM_PREFILTER = 0.3
#: Only this many words of each text are compared (quotes are shown cut to 200 characters
#: anyway); bounds the cost of a pair on very long comments.
MAX_COMPARED_WORDS = 200
#: Where the shared stretch may start: within this many words of a text's beginning (an opening
#: typo), and at most this many places in the other text (repeated phrases).
_MAX_HEAD_SKIP = 2
_MAX_START_CANDIDATES = 4
#: Filler words whose presence or absence is a typo-level edit.
_FILLER = frozenset(
    "a an the to of and or is are was it its in on at for that this i we so just really very please also".split()
)
#: Edits tried at a mismatch, as (words skipped in one text, words skipped in the other).
_EDIT_SHAPES = ((1, 1), (1, 2), (2, 1), (2, 2), (1, 0), (0, 1))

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
_DIGIT = re.compile(r"\d")

Words = tuple[str, ...]


@dataclass(frozen=True)
class _Prepared:
    record: EvidenceRecord
    words: Words
    #: The same words last to first, for following a shared stretch back to where it begins.
    backwards: Words
    #: Adjacent word pairs: unlike single words, they keep word order, so two comments drawn from
    #: the same small vocabulary rarely share many by chance.
    bigrams: frozenset[tuple[str, str]]
    #: Where each run of three words occurs: candidate anchors of a shared stretch.
    trigrams: dict[Words, list[int]]
    author: str | None


def normalise(text: str) -> str:
    """Lowercase words only, without the greeting and sign-off that vary between copies."""
    body = _SIGN_OFF.sub("", _GREETING.sub("", text or ""))
    return _NON_WORD.sub(" ", body.lower()).strip()


def _prepare(record: EvidenceRecord) -> _Prepared:
    """Everything the comparisons need, computed once per record rather than once per pair."""
    words = tuple(normalise(record.text).split()[:MAX_COMPARED_WORDS])
    trigrams: dict[Words, list[int]] = {}
    for i in range(len(words) - 2):
        trigrams.setdefault(words[i : i + 3], []).append(i)
    return _Prepared(
        record=record,
        words=words,
        backwards=words[::-1],
        bigrams=frozenset(zip(words, words[1:])),
        trigrams=trigrams,
        author=(record.author or "").strip().casefold() or None,
    )


def _one_letter_apart(a: str, b: str) -> bool:
    """One substitution, insertion, deletion or swap of adjacent letters."""
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [i for i, (x, y) in enumerate(zip(a, b, strict=True)) if x != y]
        if len(diff) == 1:
            return True
        return _is_adjacent_swap(a, b, diff)
    short, long = sorted((a, b), key=len)
    i = next((k for k, (x, y) in enumerate(zip(short, long)) if x != y), len(short))
    return short[i:] == long[i + 1 :]


def _is_adjacent_swap(a: str, b: str, diff: list[int]) -> bool:
    return len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]]


def _typo_edit(a: Words, b: Words) -> bool:
    """Whether word runs ``a`` and ``b``, standing where the other has its run, are one typo apart.

    Numbers never are: "1234" and "1243" are different orders, not a typo. Words under four
    letters only by a swap ("teh"): "csv" / "tsv" are different formats."""
    if not a or not b:  # a word dropped or added
        return len(a) + len(b) == 1 and (a or b)[0] in _FILLER
    x, y = "".join(a), "".join(b)
    if _DIGIT.search(x) or _DIGIT.search(y):
        return x == y  # only a split or joined word ("v2 app" / "v2app")
    if min(len(x), len(y)) >= 4:
        return _one_letter_apart(x, y)
    if x == y or len(x) != len(y):
        return x == y
    return _is_adjacent_swap(x, y, [i for i, (p, q) in enumerate(zip(x, y, strict=True)) if p != q])


def _cut_word(a: Words, b: Words) -> bool:
    """Leftovers of a text cut mid-word: one side is a single word that begins the other's
    leftover ("scope" / "scoped to selected repos")."""
    if len(a) == 1 and b:
        word, other = a[0], b[0]
    elif len(b) == 1 and a:
        word, other = b[0], a[0]
    else:
        return False
    return not _DIGIT.search(word) and len(word) < len(other) and other.startswith(word)


def _run_length(x: Words, i: int, y: Words, j: int) -> int:
    """How many words ``x[i:]`` and ``y[j:]`` have in common at their start (slices compare in C)."""
    hi = min(len(x) - i, len(y) - j)
    if x[i : i + hi] == y[j : j + hi]:
        return hi
    lo = 0  # x[i:i+lo] == y[j:j+lo] holds; x[i:i+hi] == y[j:j+hi] does not
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if x[i : i + mid] == y[j : j + mid]:
            lo = mid
        else:
            hi = mid
    return lo


def _walk(x: Words, i: int, y: Words, j: int, *, allow_cut: bool) -> tuple[int, int, int] | None:
    """From aligned positions, follow the shared stretch forward across typo-level edits.

    Returns where it ends in ``x`` and ``y`` and how many edits it crossed, or None when each
    text goes on with text of its own (``allow_cut``: unless that is just a word cut off)."""
    edits = 0
    while True:
        step = _run_length(x, i, y, j)
        i, j = i + step, j + step
        if i == len(x) or j == len(y):
            return i, j, edits
        for di, dj in _EDIT_SHAPES:
            if not _typo_edit(x[i : i + di], y[j : j + dj]):
                continue
            ni, nj = i + di, j + dj
            # The edit must bring them back in step: the next two words agree (or as many as
            # remain), or both texts end right there.
            k = min(2, len(x) - ni, len(y) - nj)
            if (ni == len(x) and nj == len(y)) or (k and x[ni : ni + k] == y[nj : nj + k]):
                edits += 1
                i, j = ni, nj
                break
        else:
            return (i, j, edits) if allow_cut and _cut_word(x[i:], y[j:]) else None
        if i == len(x) and j == len(y):
            return i, j, edits


def _anchors(short: _Prepared, long: _Prepared) -> list[tuple[int, int]]:
    """Aligned positions ``(in short, in long)`` to grow a shared stretch from: a run of three
    words near the start of either text found in the other, one per alignment (diagonal).

    Alignments whose overlap is too short to span ``MIN_COVERAGE`` of the shorter text, even with
    every allowed edit shifting it, are skipped (a phrase repeated later in the other text)."""
    ls, ll = len(short.words), len(long.words)
    needed = MIN_COVERAGE * ls - (ls // WORDS_PER_EDIT + 1)
    seen: dict[int, tuple[int, int]] = {}
    for x, y in ((short, long), (long, short)):
        for skip in range(_MAX_HEAD_SKIP + 1):
            for p in y.trigrams.get(x.words[skip : skip + 3], ())[:_MAX_START_CANDIDATES]:
                i, j = (skip, p) if x is short else (p, skip)
                shift = j - i
                if shift not in seen and min(ls, ll - shift) - max(0, -shift) >= needed:
                    seen[shift] = (i, j)
    return list(seen.values())


def _near_identical(a: _Prepared, b: _Prepared) -> bool:
    """Whether two comments' texts are one comment with small edits (see the module docstring)."""
    short, long = sorted((a, b), key=lambda p: len(p.words))
    ls, ll = len(short.words), len(long.words)
    if ls < MIN_FUZZY_TOKENS:
        return False
    if short.words == long.words:
        return True
    if ls < CONTAINMENT_MIN_SHARE * ll:
        return False
    smaller = min(len(short.bigrams), len(long.bigrams))
    if not smaller or len(short.bigrams & long.bigrams) < BIGRAM_PREFILTER * smaller:
        return False
    for i, j in _anchors(short, long):
        # Backwards to where the stretch begins (one text may have an opening of its own), then
        # forwards to where it ends (one may run on, maybe from a word cut off mid-way).
        back = _walk(short.backwards, ls - i, long.backwards, ll - j, allow_cut=False)
        if back is None:
            continue
        ahead = _walk(short.words, i, long.words, j, allow_cut=True)
        if ahead is None:
            continue
        core = ahead[0] - (ls - back[0])
        edits = back[2] + ahead[2]
        if core >= max(MIN_FUZZY_TOKENS, MIN_COVERAGE * ls) and edits <= max(1, core // WORDS_PER_EDIT):
            return True
    return False


def _same_evidence(rep: _Prepared, other: _Prepared) -> bool:
    if rep.author and other.author and rep.author != other.author:
        return False  # two known people are two pieces of evidence, however alike
    return _near_identical(rep, other)


@dataclass(frozen=True)
class Cluster:
    """A distinct piece of evidence: its most complete copy and the copies folded into it."""

    record: EvidenceRecord
    absorbed: tuple[EvidenceRecord, ...] = ()

    @property
    def duplicate_ids(self) -> list[uuid.UUID]:
        """The other feedback items folded in (a re-cited same item is not listed again)."""
        own = self.record.feedback_item_id
        return list(dict.fromkeys(r.feedback_item_id for r in self.absorbed if r.feedback_item_id != own))


def cluster_evidence(records: list[EvidenceRecord]) -> list[Cluster]:
    """The distinct pieces of evidence among ``records``, in first-cited order."""
    # The same feedback item cited twice is one piece of evidence, whatever else it resembles.
    by_item: dict[uuid.UUID, list[int]] = {}
    for index, record in enumerate(records):
        by_item.setdefault(record.feedback_item_id, []).append(index)
    groups = {g[0]: g for g in by_item.values()}
    prepared = {head: _prepare(records[head]) for head in groups}

    # Longest first, so a cluster's representative is its most complete copy.
    clusters: list[list[int]] = []  # group heads, representative first
    for head in sorted(groups, key=lambda h: (-len(records[h].text), h)):
        home = next((c for c in clusters if _same_evidence(prepared[c[0]], prepared[head])), None)
        if home is None:
            clusters.append([head])
        else:
            home.append(head)

    out = []
    for cluster in sorted(clusters, key=min):  # back to the order the evidence was cited in
        rep = cluster[0]
        indexes = [i for head in cluster for i in groups[head]]
        out.append(Cluster(record=records[rep], absorbed=tuple(records[i] for i in indexes if i != rep)))
    return out


def dedupe_evidence(records: list[EvidenceRecord]) -> tuple[list[EvidenceRecord], dict[str, Cluster]]:
    """The distinct pieces of evidence among ``records`` (in first-cited order, each represented by
    its most complete copy) and, by representative ``ref``, the clusters that absorbed copies."""
    clusters = cluster_evidence(records)
    return [c.record for c in clusters], {c.record.ref: c for c in clusters if c.absorbed}
