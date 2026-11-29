"""Semantic merge: one model call groups draft items that share a root cause; code merges them.

String similarity misses duplicates phrased differently. The model returns index groups only,
never item content, so it can't alter, invent or drop items; code checks every group (valid
indexes and compatible scopes) and performs the merge."""

from __future__ import annotations

import logging
import unicodedata
from collections import defaultdict

from app.features.work_items.generation.analyst import JsonLlm
from app.features.work_items.generation.guardrails import conflicting_entities, merge_proposals
from app.features.work_items.generation.schemas import EvidenceRecord, ProposedItem

logger = logging.getLogger(__name__)


MAX_MERGE_BATCH = 64


PROMPT = """These are draft work items generated from customer feedback.

{lines}

Identify groups of items that describe the SAME underlying root cause, i.e. a single engineering
fix would resolve all items in the group. Do NOT group items that merely belong to the same product
area but need different fixes. Different feature or type labels can describe the same action.
Check for paraphrases of a fix across features.
Only group items whose scope, affected entity, and expected resolution are compatible.

Return ONLY JSON: {{"merge_groups": [[i, j, ...], ...]}} using the [bracket] indexes. Items not in
any group are left as they are. An empty list is a valid answer."""


def _shared_evidence_sets(items: list[ProposedItem]) -> list[list[int]]:
    """Find connected groups of drafts citing the same comments, across merge batches."""
    parents = list(range(len(items)))

    def root(index: int) -> int:
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    owner: dict[str, int] = {}
    for index, item in enumerate(items):
        for ref in item.evidence_refs:
            previous = owner.setdefault(ref, index)
            parents[root(index)] = root(previous)

    groups: dict[int, list[int]] = {}
    for index in range(len(items)):
        groups.setdefault(root(index), []).append(index)
    return [group for group in groups.values() if len(group) > 1]


def semantic_merge(
    proposed: list[ProposedItem], llm: JsonLlm, records: dict[str, EvidenceRecord] | None = None,
    *, matching_titles: bool = False,
) -> tuple[list[ProposedItem], list[dict]]:
    # Proposals arrive in feature order. Bound the number compared in one model call.
    if len(proposed) > MAX_MERGE_BATCH:
        kept, history, windows = [], [], []
        for start in range(0, len(proposed), MAX_MERGE_BATCH):
            batch, merges = semantic_merge(proposed[start:start + MAX_MERGE_BATCH], llm, records, matching_titles=matching_titles)
            kept.extend(batch)
            history.extend(merges)
            windows.extend([start] * len(batch))
        # Different features frequently cite the same comment. Shared evidence selects
        # candidates only. The existing two model judgments must still agree on a fix.
        comparisons: list[list[int]] = []
        pending: list[int] = []
        for indexes in _shared_evidence_sets(kept):
            if len({windows[i] for i in indexes}) == 1:
                continue
            for start in range(0, len(indexes), MAX_MERGE_BATCH):
                section = indexes[start:start + MAX_MERGE_BATCH]
                if pending and len(pending) + len(section) > MAX_MERGE_BATCH:
                    comparisons.append(pending)
                    pending = []
                pending.extend(section)
        if pending:
            comparisons.append(pending)
        removed: set[int] = set()
        for section in comparisons:
            batch, merges = semantic_merge([kept[i] for i in section], llm, records, matching_titles=matching_titles)
            if merges:
                for index, item in zip(section, batch):
                    kept[index] = item
                removed.update(section[len(batch):])
                history.extend(merges)
        return [item for i, item in enumerate(kept) if i not in removed], history
    if len(proposed) < 2:
        return proposed, []
    def context(item: ProposedItem) -> str:
        if records is None:
            return ""
        sources = " | sources=" + repr([records[ref].text[:160] for ref in item.evidence_refs[:2] if ref in records])
        return sources + (" | outcome=" + item.acceptance_criteria[:160] if matching_titles else "")

    lines = "\n".join(
        f"[{i}] ({p.type}) {p.title} | feature={p.theme} | evidence={','.join(p.evidence_refs[:12])} | {p.description[:220]}{context(p)}"
        for i, p in enumerate(proposed)
    )
    prompt = PROMPT.format(lines=lines)
    if matching_titles:
        prompt += ("\nMatching titles alone do not establish equivalence. Compare behavior, sources, "
                   "and intended outcome. Keep independent workflows, platforms and distinct changes "
                   "separate even if their titles match.")
    try:
        parsed = llm(prompt)
    except Exception:
        logger.warning("Work-item merge call failed; keeping the items unmerged", exc_info=True)
        return proposed, []

    result: list[ProposedItem | None] = list(proposed)
    consumed: set[int] = set()
    log: list[dict] = []
    groups = (parsed.get("merge_groups") if isinstance(parsed, dict) else None) or []
    if groups:
        try:
            verified = llm(prompt + "\nReview these proposed groups independently: " + str(groups) +
                           "\nReturn only groups that are the same concrete problem and same resolution. When uncertain, leave items separate.")
            confirmed = (verified.get("merge_groups") if isinstance(verified, dict) else None) or []
            confirmed_sets = {tuple(sorted(g)) for g in confirmed if isinstance(g, list) and all(type(i) is int for i in g)}
        except Exception:
            logger.warning("Work-item merge review failed; keeping items separate", exc_info=True)
            confirmed_sets = set()
    else:
        confirmed_sets = set()
    for group in groups:
        if not isinstance(group, list) or len(group) < 2:
            continue
        try:
            indexes = sorted({int(i) for i in group})
        except (TypeError, ValueError):
            continue
        if len(indexes) < 2 or any(i < 0 or i >= len(proposed) or i in consumed for i in indexes):
            continue
        if tuple(indexes) not in confirmed_sets:
            continue
        members = [proposed[i] for i in indexes]
        if records is not None and conflicting_entities([r for m in members for r in m.evidence_refs], records):
            continue
        base = max(members, key=lambda m: (len(m.evidence_refs), len(m.description or "")))
        result[indexes[0]] = merge_proposals(members, base, preserve_criteria=matching_titles)
        for i in indexes[1:]:
            result[i] = None
        consumed.update(indexes)
        log.append({"kept": base.title, "merged": [m.title for m in members if m is not base]})
    return [p for p in result if p is not None], log

def consolidate_matching_titles(
    proposed: list[ProposedItem], llm: JsonLlm, records: dict[str, EvidenceRecord],
) -> tuple[list[ProposedItem], list[dict]]:
    """Compare competing final drafts by title across feature batches and recovery.

    The normalized title selects candidates. Two scope judgments and the existing
    entity guard decide whether the evidence can be combined.
    """
    by_title: dict[str, list[int]] = defaultdict(list)
    for index, item in enumerate(proposed):
        if not item.evidence_refs:
            continue
        title = unicodedata.normalize("NFC", item.title).casefold()
        title = " ".join(title.split()).rstrip(".!?")
        if title:
            by_title[title].append(index)

    kept = list(proposed)
    removed = set()
    history = []
    for indexes in by_title.values():
        if len(indexes) < 2:
            continue
        candidates = [proposed[i] for i in indexes]
        consolidated, merges = semantic_merge(candidates, llm, records, matching_titles=True)
        if merges:
            for index, item in zip(indexes, consolidated):
                kept[index] = item
            removed.update(indexes[len(consolidated):])
            history.extend(merges)
    return [item for i, item in enumerate(kept) if i not in removed], history
