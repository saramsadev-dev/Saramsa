"""Condensing the final drafts: near-duplicate work items become one, before priorities are set.

A generation reads each feature in batches, then sweeps for missed requests, so the same problem
is often drafted several times in different words ("Stop search input from freezing the app",
"Prevent rapid search typing from freezing the app"). The earlier merges compare items inside a
model batch or with identical titles; this pass looks at the whole final set.

1. Candidates, by code (``candidate_groups``): every pair of drafts is compared on
   - its words: TF-IDF cosine of the stemmed content words of the titles, and of title +
     description + acceptance criteria (generic action verbs such as "improve" or "fix" carry no
     meaning here and are ignored);
   - its evidence: the share of cited comments the two have in common, and the TF-IDF cosine of
     the cited comments' text (two drafts of one problem quote customers saying the same thing).
   A pair is *similar* when the weighted sum of the four (``WEIGHTS``) reaches a threshold, higher
   across features than within one, and the words agree at least a little whatever the evidence
   says (one comment often raises several problems). ``CANDIDATE`` thresholds pick what the model
   is asked about; the stricter ``STRICT`` ones are clear duplicates (the offline replay). Drafts join a group only when similar to every draft already
   in it (complete linkage, so A~B~C chains cannot grow a group), the most similar pairs first, and
   a group holds at most ``MAX_GROUP_SIZE`` drafts. Praise (``strength``) never merges with a
   problem, and comments about different known products or locations never merge.
2. Confirmation, by the model (``confirm_groups``): the candidate groups are sent in batches of
   ``GROUPS_PER_CALL``, at most ``max_calls`` calls per generation; the model answers which drafts
   of each group need one single fix (index groups only, never content), and code merges them.
   Groups past the call budget, or in a call that fails, stay separate: when unsure, keep apart.
3. The merge (``guardrails.merge_proposals``): the clearest draft's title and description (the
   one the model lists first; else the one with the most evidence), the union of the evidence
   (each comment once) and of the acceptance criteria (no repeated line), the highest severity.
   Priority is computed afterwards, on the merged set.
"""

from __future__ import annotations

import logging
import math
import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from app.features.work_items.generation.analyst import JsonLlm
from app.features.work_items.generation.guardrails import conflicting_entities, merge_proposals
from app.features.work_items.generation.schemas import EvidenceRecord, ProposedItem

logger = logging.getLogger(__name__)

#: Drafts in one group at most (a bigger cluster is likelier to be an area than one fix).
MAX_GROUP_SIZE = 6
#: Candidate groups sent to the model in one confirmation call.
GROUPS_PER_CALL = 8

#: How alike two drafts are: a weighted sum of the four signals (see ``PairSignals``).
WEIGHTS = {"title": 0.35, "text": 0.35, "shared": 0.15, "evidence_text": 0.15}


@dataclass(frozen=True)
class Thresholds:
    #: Pairs at least this alike are similar: within one feature, and across features.
    same_feature: float
    cross_feature: float
    #: Whatever the evidence, the words must agree this much (title or full text): one comment
    #: often raises several problems, so two drafts citing it are not one problem by that alone.
    min_words: float


#: Candidates sent to the model: recall first, the model decides.
CANDIDATE = Thresholds(same_feature=0.30, cross_feature=0.38, min_words=0.20)
#: Clear duplicates: what the offline replay merges without a model (no confirmation).
STRICT = Thresholds(same_feature=0.38, cross_feature=0.42, min_words=0.25)

_WORD = re.compile(r"[a-z0-9]+")
#: English function words and the generic verbs and nouns of any work item.
_STOP = frozenset("""
a about above after again against all also am an and any are as at be because been before being below
between both but by can could did do does doing down during each few for from further had has have
having he her here hers him his how i if in into is it its itself just me more most my no nor not now
of off on once only or other our out over own same she should so some such than that the their them
then there these they this those through to too under until up very was we were what when where which
while who whom why will with would you your yours via per vs versus etc
improve improves improved improvement ensure ensures prevent prevents fix fixes fixed make makes keep
keeps add adds provide provides reduce reduces resolve resolves stop stops restore restores show shows
explain explains clarify clarifies support supports allow allows let lets offer offers give gives
better clear clearer clearly properly correctly reliably consistently consistent issue issues problem
problems customer customers user users app application when after being get gets unable able
""".split())
_SUFFIXES = ("ization", "ations", "ation", "ments", "ment", "ness", "ings", "ing", "ies", "ied", "ers",
             "age", "ed", "es", "er", "ly", "s")


def stem(word: str) -> str:
    """A light suffix stripper: "freezing" / "freezes" / "freeze" -> "freez"; "leakage" -> "leak"."""
    for suffix in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            word = word[: -len(suffix)] + ("y" if suffix in ("ies", "ied") else "")
            break
    return word[:-1] if word.endswith("e") and len(word) > 4 else word


#: Words customers and analysts use for one concept, mapped to one (applied before stemming).
#: Generic product-feedback vocabulary only: abbreviations, and near-synonyms for the failures
#: every product reports (freezing, leaking, slowness, sign-in, replies).
_CONCEPTS = {
    "eta": "estimate", "etas": "estimate", "arrival": "estimate", "arrivals": "estimate",
    "otp": "code", "2fa": "code",
    "hang": "freeze", "hangs": "freeze", "hanging": "freeze", "frozen": "freeze", "freezes": "freeze",
    "freezing": "freeze", "stall": "freeze", "stalls": "freeze", "unresponsive": "freeze",
    "spill": "leak", "spills": "leak", "spilled": "leak", "spilling": "leak", "leaking": "leak",
    "leaks": "leak", "leakage": "leak", "leaked": "leak",
    "lag": "slow", "laggy": "slow", "sluggish": "slow",
    "login": "signin", "log": "signin", "logged": "signin", "logout": "signout", "logouts": "signout",
    "unanswered": "reply", "response": "reply", "responses": "reply", "respond": "reply", "replies": "reply",
    "change": "edit", "changes": "edit", "changing": "edit",
}


def content_words(text: str) -> list[str]:
    words = (_CONCEPTS.get(w, w) for w in _WORD.findall((text or "").casefold()))
    return [stem(w) for w in words if w not in _STOP and len(w) > 1]


def tfidf_vectors(docs: Sequence[list[str]]) -> list[dict[str, float]]:
    """Unit TF-IDF vectors of the documents (smoothed idf, so a word in every draft still counts a little)."""
    frequency = Counter(word for doc in docs for word in set(doc))
    n = len(docs)
    vectors = []
    for doc in docs:
        counts = Counter(doc)
        vector = {w: (1 + math.log(c)) * math.log((1 + n) / (1 + frequency[w]) + 1) for w, c in counts.items()}
        norm = math.sqrt(sum(v * v for v in vector.values())) or 1.0
        vectors.append({w: v / norm for w, v in vector.items()})
    return vectors


def cosine(a: dict[str, float], b: dict[str, float]) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(v * b.get(w, 0.0) for w, v in a.items())


@dataclass(frozen=True)
class PairSignals:
    title: float
    text: float
    shared: float
    evidence_text: float


def similarity(signals: PairSignals) -> float:
    return sum(weight * getattr(signals, name) for name, weight in WEIGHTS.items())


def is_similar(signals: PairSignals, same_feature: bool, thresholds: Thresholds = CANDIDATE) -> bool:
    if max(signals.title, signals.text) < thresholds.min_words:
        return False
    return similarity(signals) >= (thresholds.same_feature if same_feature else thresholds.cross_feature)


class _Signals:
    """Pairwise similarity of a set of drafts."""

    def __init__(self, items: Sequence[ProposedItem], records: dict[str, EvidenceRecord]) -> None:
        self.items = items
        self.titles = tfidf_vectors([content_words(i.title) for i in items])
        self.texts = tfidf_vectors([
            content_words(i.title) * 2 + content_words(i.description) + content_words(i.acceptance_criteria)
            for i in items
        ])
        self.evidence = tfidf_vectors([
            [w for ref in i.evidence_refs if ref in records for w in content_words(records[ref].text)] for i in items
        ])
        self.refs = [set(i.evidence_refs) for i in items]

    def pair(self, i: int, j: int) -> PairSignals:
        smaller = min(len(self.refs[i]), len(self.refs[j])) or 1
        return PairSignals(
            title=cosine(self.titles[i], self.titles[j]),
            text=cosine(self.texts[i], self.texts[j]),
            shared=len(self.refs[i] & self.refs[j]) / smaller,
            evidence_text=cosine(self.evidence[i], self.evidence[j]),
        )


def _mergeable(a: ProposedItem, b: ProposedItem) -> bool:
    return (a.type == "strength") == (b.type == "strength")


def candidate_groups(
    items: Sequence[ProposedItem], records: dict[str, EvidenceRecord], *,
    thresholds: Thresholds = CANDIDATE, max_group_size: int = MAX_GROUP_SIZE,
    signals: _Signals | None = None, among: Sequence[int] | None = None,
) -> list[list[int]]:
    """Groups (indexes into ``items``, two or more each) of drafts that look like one fix.
    ``among`` restricts the grouping to those drafts; ``signals`` reuses the word weights of
    the whole set (a word common in the generation says little, however few drafts are compared)."""
    signals = signals or _Signals(items, records)
    indexes = sorted(among) if among is not None else list(range(len(items)))
    pairs: list[tuple[float, int, int]] = []
    similar: set[tuple[int, int]] = set()
    for x, i in enumerate(indexes):
        for j in indexes[x + 1:]:
            if not _mergeable(items[i], items[j]):
                continue
            s = signals.pair(i, j)
            if is_similar(s, items[i].theme == items[j].theme, thresholds):
                similar.add((i, j))
                pairs.append((similarity(s), i, j))
    pairs.sort(key=lambda p: (-p[0], p[1], p[2]))

    group_of: dict[int, int] = {}
    groups: dict[int, list[int]] = {}

    def linked(a: list[int], b: list[int]) -> bool:
        return all((min(x, y), max(x, y)) in similar for x in a for y in b)

    for _, i, j in pairs:
        a = groups.get(group_of.get(i, -1), [i])
        b = groups.get(group_of.get(j, -1), [j])
        if a is b or len(a) + len(b) > max_group_size or not linked(a, b):
            continue
        members = sorted(a + b)
        if conflicting_entities([r for m in members for r in items[m].evidence_refs], records):
            continue
        key = members[0]
        for old in {group_of.get(i), group_of.get(j)} - {None}:
            groups.pop(old, None)
        groups[key] = members
        for m in members:
            group_of[m] = key
    return sorted(groups.values())


CONFIRM_PROMPT = """These are groups of draft work items generated from customer feedback. Within each group the
drafts look alike. Decide, for each group, which drafts describe the SAME problem, so that one
engineering fix (one ticket) would resolve all of them.

{groups}

Rules:
- Merge only clear duplicates: the same behaviour, the same affected part of the product and the
  same expected resolution. Similar wording or the same product area is not enough.
- Keep different payment methods, platforms, workflows, failure modes and distinct changes apart
  (for example a PayPal failure and a declined card are two problems).
- A group may split: answer the subsets that are one problem; leave the rest out.
- In each subset, list FIRST the draft whose title states the problem most clearly and completely.

Return ONLY JSON: {{"merge_groups": [[i, j, ...], ...]}} using the [bracket] numbers. Drafts not in any
returned subset stay separate. An empty list is a valid answer."""


def _describe(index: int, item: ProposedItem, records: dict[str, EvidenceRecord]) -> str:
    quotes = [records[ref].text[:140] for ref in item.evidence_refs[:2] if ref in records]
    return (f"  [{index}] ({item.type}, feature={item.theme}) {item.title} | {item.description[:200]}"
            + (f" | customers say: {quotes!r}" if quotes else ""))


#: ``decide(items, group) -> subsets of the group`` (lists of indexes into ``items``; the first of
#: each is kept). Used by the offline replay instead of the model.
Decider = Callable[[Sequence[ProposedItem], list[int]], list[list[int]]]


def strict_decision(records: dict[str, EvidenceRecord]) -> Decider:
    """The deterministic decision (no model): the parts of a candidate group that are clear
    duplicates under the ``STRICT`` thresholds, the draft with the most evidence first."""
    cache: dict[int, _Signals] = {}

    def decide(items: Sequence[ProposedItem], group: list[int]) -> list[list[int]]:
        signals = cache.setdefault(id(items), _Signals(items, records))
        subsets = candidate_groups(items, records, thresholds=STRICT, signals=signals, among=group)
        return [sorted(subset, key=lambda i: -len(items[i].evidence_refs)) for subset in subsets]

    return decide


def confirm_groups(
    items: Sequence[ProposedItem], groups: Sequence[list[int]], records: dict[str, EvidenceRecord],
    llm: JsonLlm, *, max_calls: int,
) -> tuple[list[list[int]], int]:
    """The subsets of the candidate groups the model confirms as one problem, and the calls made.
    At most ``max_calls`` calls; groups past that budget are not merged."""
    confirmed: list[list[int]] = []
    calls = 0
    for start in range(0, len(groups), GROUPS_PER_CALL):
        if calls >= max_calls:
            logger.info("Draft consolidation call budget (%d) reached; %d candidate group(s) left separate",
                        max_calls, len(groups) - start)
            break
        batch = groups[start:start + GROUPS_PER_CALL]
        allowed = {i: n for n, group in enumerate(batch) for i in group}
        text = "\n\n".join(
            f"Group {n + 1}:\n" + "\n".join(_describe(i, items[i], records) for i in group)
            for n, group in enumerate(batch)
        )
        calls += 1
        try:
            parsed = llm(CONFIRM_PROMPT.format(groups=text))
        except Exception:
            logger.warning("Draft consolidation call failed; keeping those drafts separate", exc_info=True)
            continue
        for subset in (parsed.get("merge_groups") if isinstance(parsed, dict) else None) or []:
            if not isinstance(subset, list) or not all(type(i) is int for i in subset):
                continue
            ordered = list(dict.fromkeys(subset))
            # Only drafts of one candidate group, two or more of them.
            if len(ordered) < 2 or any(i not in allowed for i in ordered) or len({allowed[i] for i in ordered}) != 1:
                continue
            confirmed.append(ordered)
    return confirmed, calls


def apply_merges(
    items: Sequence[ProposedItem], subsets: Sequence[list[int]], records: dict[str, EvidenceRecord],
) -> tuple[list[ProposedItem], list[dict]]:
    """Merge each subset into one draft (its first member's title and description); a draft is in at
    most one subset. Returns the drafts in their original order and a log of the merges."""
    result: list[ProposedItem | None] = list(items)
    used: set[int] = set()
    log = []
    for subset in subsets:
        if len(subset) < 2 or any(i in used or not 0 <= i < len(items) for i in subset):
            continue
        members = [items[i] for i in subset]
        if conflicting_entities([r for m in members for r in m.evidence_refs], records):
            continue
        base = members[0]
        merged = merge_proposals(members, base, preserve_criteria=True)
        result[min(subset)] = merged
        for i in subset:
            if i != min(subset):
                result[i] = None
        used.update(subset)
        log.append({"kept": base.title, "merged": [m.title for m in members[1:]], "stage": "condense"})
    return [item for item in result if item is not None], log


def condense(
    items: list[ProposedItem], records: dict[str, EvidenceRecord], *,
    llm: JsonLlm | None = None, max_calls: int = 0, decide: Decider | None = None,
) -> tuple[list[ProposedItem], dict]:
    """Merge the near-duplicate drafts of a generation. With ``llm`` the candidate groups are
    confirmed by the model (at most ``max_calls`` calls); with ``decide`` (and no model) by that
    function. Neither: candidates are only reported, nothing merges."""
    cited = [i for i, item in enumerate(items) if item.evidence_refs]
    pool = [items[i] for i in cited]
    groups = candidate_groups(pool, records)
    calls = 0
    if llm is not None and max_calls > 0:
        subsets, calls = confirm_groups(pool, groups, records, llm, max_calls=max_calls)
    elif decide is not None:
        subsets = [s for g in groups for s in decide(pool, g)]
        subsets = [s for s in subsets if len(s) > 1]
    else:
        subsets = []
    # Back to indexes of ``items``; drafts without evidence pass through (later guardrails drop them).
    mapped = [[cited[i] for i in s] for s in subsets]
    condensed, log = apply_merges(items, mapped, records)
    report = {
        "candidate_groups": len(groups),
        "candidate_drafts": sum(len(g) for g in groups),
        "confirm_calls": calls,
        "merged_groups": len(log),
        "drafts_before": len(items),
        "drafts_after": len(condensed),
        "merges": log,
    }
    return condensed, report
