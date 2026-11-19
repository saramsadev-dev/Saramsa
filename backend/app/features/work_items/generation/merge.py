"""Semantic merge: one model call groups draft items that share a root cause; code merges them.

String similarity misses duplicates phrased differently. The model returns index groups only,
never item content, so it can't alter, invent or drop items; code checks every group (valid
indexes, one type) and performs the merge."""

from __future__ import annotations

import logging

from app.features.work_items.generation.analyst import JsonLlm
from app.features.work_items.generation.guardrails import merge_proposals
from app.features.work_items.generation.schemas import ProposedItem

logger = logging.getLogger(__name__)

MAX_TOKENS = 4000

PROMPT = """These are draft work items generated from customer feedback.

{lines}

Identify groups of items that describe the SAME underlying root cause, i.e. a single engineering
fix would resolve all items in the group. Do NOT group items that merely belong to the same product
area but need different fixes.

Return ONLY JSON: {{"merge_groups": [[i, j, ...], ...]}} using the [bracket] indexes. Items not in
any group are left as they are. An empty list is a valid answer."""


def semantic_merge(proposed: list[ProposedItem], llm: JsonLlm) -> tuple[list[ProposedItem], list[dict]]:
    if len(proposed) < 2:
        return proposed, []
    lines = "\n".join(
        f"[{i}] ({p.type}) {p.title} | feature={p.theme} | evidence={','.join(p.evidence_refs)}"
        for i, p in enumerate(proposed)
    )
    try:
        parsed = llm(PROMPT.format(lines=lines), MAX_TOKENS)
    except Exception:
        logger.warning("Work-item merge call failed; keeping the items unmerged", exc_info=True)
        return proposed, []

    result: list[ProposedItem | None] = list(proposed)
    consumed: set[int] = set()
    log: list[dict] = []
    groups = (parsed.get("merge_groups") if isinstance(parsed, dict) else None) or []
    for group in groups:
        if not isinstance(group, list) or len(group) < 2:
            continue
        try:
            indexes = sorted({int(i) for i in group})
        except (TypeError, ValueError):
            continue
        if len(indexes) < 2 or any(i < 0 or i >= len(proposed) or i in consumed for i in indexes):
            continue
        members = [proposed[i] for i in indexes]
        if len({m.type for m in members}) != 1:
            continue  # a bug and a feature request are never one root cause
        base = max(members, key=lambda m: (len(m.evidence_refs), len(m.description or "")))
        result[indexes[0]] = merge_proposals(members, base)
        for i in indexes[1:]:
            result[i] = None
        consumed.update(indexes)
        log.append({"kept": base.title, "merged": [m.title for m in members if m is not base]})
    return [p for p in result if p is not None], log
