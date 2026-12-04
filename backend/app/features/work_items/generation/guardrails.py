"""Guardrails between the analyst's proposals and saved work items: only real citations, known
vocabulary, evidence and segments rendered by code, near-duplicate items merged and each item's
near-identical evidence collapsed."""

from __future__ import annotations

import re
from collections.abc import Sequence

from app.features.work_items.generation.dedupe import Cluster, dedupe_evidence
from app.features.work_items.generation.priority import PLAN_COLUMN, PriorityPolicy, prioritize, rating, score_item
from app.features.work_items.generation.schemas import (
    CATEGORIES,
    CATEGORY_FALLBACK,
    ITEM_TYPES,
    SEVERITIES,
    SEVERITY_FALLBACK,
    TYPE_FALLBACK,
    EvidenceRecord,
    GeneratedItem,
    ProposedItem,
)

QUOTE_MAX_CHARS = 200
SEVERITY_RANK = {"minor": 0, "moderate": 1, "major": 2, "critical": 3}

_PERSONA_COLUMN = re.compile(r"persona|role|user_?type|segment", re.IGNORECASE)
_PLATFORM_COLUMN = re.compile(r"platform|device|os\b|channel|source", re.IGNORECASE)
_TOKEN = re.compile(r"[a-z0-9]+")
_ENTITY_KEYS = frozenset({"product_id", "product_name", "clothing_id", "clothing_name", "sku", "business_id", "business_name", "store_id", "store_name", "location_id", "location_name", "branch_id", "branch_name", "hotel_id", "hotel_name"})


def conflicting_entities(refs: Sequence[str], records: dict[str, EvidenceRecord]) -> bool:
    """Known different entity values cannot support one automatically grouped issue."""
    values: dict[str, set[str]] = {}
    for ref in refs:
        record = records.get(ref)
        if not record:
            continue
        for key, value in record.metadata.items():
            name = key.strip().lower().replace(" ", "_").replace("-", "_")
            if name in _ENTITY_KEYS and str(value).strip():
                values.setdefault(name, set()).add(" ".join(str(value).casefold().split()))
    return any(len(v) > 1 for v in values.values())


def render_evidence(
    refs: Sequence[str], records: dict[str, EvidenceRecord], clusters: dict[str, Cluster] | None = None
) -> list[dict]:
    """Quotes and attributes come from the comments themselves, never from model text.
    ``clusters`` holds, by ref, the near-identical copies a quote stands for: their count is
    ``duplicates`` and the feedback items they came from ``duplicate_ids``."""
    clusters = clusters or {}
    rendered = []
    for r in (records[ref] for ref in refs if ref in records):
        cluster = clusters.get(r.ref)
        rendered.append(
            {
                "feedback_item_id": str(r.feedback_item_id),
                "quote": r.text[:QUOTE_MAX_CHARS],
                "attributes": dict(r.metadata),
                "author": r.author,
                "duplicates": len(cluster.absorbed) if cluster else 0,
                "duplicate_ids": [str(i) for i in cluster.duplicate_ids] if cluster else [],
            }
        )
    return rendered


def _count_by(records: list[EvidenceRecord], column: re.Pattern) -> dict[str, int]:
    counts: dict[str, int] = {}
    for record in records:
        value = next((v for k, v in record.metadata.items() if column.search(k)), None)
        if value is not None:
            label = str(value).strip() or "unknown"
            counts[label] = counts.get(label, 0) + 1
    return counts


def compute_segments(records: list[EvidenceRecord]) -> dict:
    ratings = [x for x in (rating(r) for r in records) if x is not None]
    return {
        "plans": _count_by(records, PLAN_COLUMN),
        "personas": _count_by(records, _PERSONA_COLUMN),
        "platforms": _count_by(records, _PLATFORM_COLUMN),
        "avg_rating": round(sum(ratings) / len(ratings), 2) if ratings else None,
    }


def _jaccard(a: set, b: set) -> float:
    union = a | b
    return len(a & b) / len(union) if union else 0.0


def _tokens(title: str) -> set:
    return set(_TOKEN.findall((title or "").lower()))


def _should_merge(a: ProposedItem, b: ProposedItem, records: dict[str, EvidenceRecord]) -> bool:
    same_title = " ".join(a.title.casefold().split()) == " ".join(b.title.casefold().split())
    if same_title:
        a_sources = {records[ref].text.strip() for ref in a.evidence_refs}
        if any(records[ref].text.strip() in a_sources for ref in b.evidence_refs):
            return True
    if a.type != b.type:
        return False
    evidence = _jaccard(set(a.evidence_refs), set(b.evidence_refs))
    title = _jaccard(_tokens(a.title), _tokens(b.title))
    # Shared evidence alone can discuss many separate issues; similar titles alone can
    # describe different products. Require both signals before an automatic merge.
    return evidence >= 0.5 and title >= 0.6


def merge_proposals(members: list[ProposedItem], base: ProposedItem, *, preserve_criteria: bool = False) -> ProposedItem:
    """Union of the evidence, the highest severity; text from ``base`` (gaps filled from others)."""
    criteria = base.acceptance_criteria or next((m.acceptance_criteria for m in members if m.acceptance_criteria), "")
    if preserve_criteria:
        lines = []
        seen = set()
        for member in [base, *(m for m in members if m is not base)]:
            for line in member.acceptance_criteria.splitlines():
                label = re.sub(r"^\s*(?:[-*\u2022]\s+|\d+[.)]\s+)", "", line)
                key = " ".join(label.casefold().split()).rstrip(".")
                if key and key not in seen:
                    lines.append(line.strip())
                    seen.add(key)
        criteria = "\n".join(lines)
    return ProposedItem(
        title=base.title,
        type=base.type,
        category=base.category,
        severity=max((m.severity for m in members), key=lambda s: SEVERITY_RANK.get(s, 1)),
        evidence_refs=list(dict.fromkeys(ref for m in members for ref in m.evidence_refs)),
        description=base.description,
        acceptance_criteria=criteria,
        business_value=base.business_value or next((m.business_value for m in members if m.business_value), ""),
        theme=base.theme,
    )


def customer_count(refs: Sequence[str], records: dict[str, EvidenceRecord]) -> int:
    """Distinct feedback items among the cited comments: each is a customer who reported it."""
    return len({records[ref].feedback_item_id for ref in refs if ref in records})


_PRIORITY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def validate_and_merge(
    proposed: list[ProposedItem], records: dict[str, EvidenceRecord], *,
    policy: PriorityPolicy | None = None, total_comments: int | None = None,
) -> tuple[list[GeneratedItem], dict]:
    """``total_comments``: the generation's feedback comments, the base of each item's reach
    (default: every comment in ``records``). Items come back in impact order."""
    report = {"dropped_no_citation": 0, "flagged_conflicting_entities": 0, "invalid_ids_stripped": 0, "vocab_fixes": 0, "merged_pairs": [], "capped_dropped": 0}

    cited: list[ProposedItem] = []
    for item in proposed:
        valid = list(dict.fromkeys(ref.strip() for ref in item.evidence_refs if ref.strip() in records))
        report["invalid_ids_stripped"] += len([r for r in item.evidence_refs if r.strip() not in records])
        if not valid:
            report["dropped_no_citation"] += 1
            continue
        if conflicting_entities(valid, records):
            report["flagged_conflicting_entities"] += 1
            item.description = "Review scope: evidence refers to different products or locations. Verify whether this issue should be split.\n\n" + item.description
        item.evidence_refs = valid
        cited.append(item)

    for item in cited:
        if item.type not in ITEM_TYPES:
            item.type, report["vocab_fixes"] = TYPE_FALLBACK, report["vocab_fixes"] + 1
        if item.category not in CATEGORIES:
            item.category, report["vocab_fixes"] = CATEGORY_FALLBACK, report["vocab_fixes"] + 1
        if item.severity not in SEVERITIES:
            item.severity, report["vocab_fixes"] = SEVERITY_FALLBACK, report["vocab_fixes"] + 1

    merged: list[ProposedItem] = []
    for item in cited:
        index = next((i for i, existing in enumerate(merged) if _should_merge(existing, item, records) and not conflicting_entities(existing.evidence_refs + item.evidence_refs, records)), None)
        if index is None:
            merged.append(item)
            continue
        existing = merged[index]
        base = item if len(item.description or "") > len(existing.description or "") else existing
        merged[index] = merge_proposals([existing, item], base)
        report["merged_pairs"].append({"kept": existing.title, "merged": item.title})

    # Rank every distinct, cited proposal by reach x severity; priority controls ordering and urgency.
    total = total_comments if total_comments is not None else len(records)
    distinct = [dedupe_evidence([records[ref] for ref in item.evidence_refs]) for item in merged]
    scored = [
        (item, evidence, duplicates, score_item(
            item.severity, item.category, item.type, evidence,
            customers=customer_count(item.evidence_refs, records), total_comments=total,
        ))
        for item, (evidence, duplicates) in zip(merged, distinct)
    ]
    priorities = prioritize([score for *_, score in scored], policy)
    ranked = sorted(zip(scored, priorities), key=lambda pair: (_PRIORITY_RANK[pair[1][0]], -pair[0][3].score))

    items: list[GeneratedItem] = []
    for (item, evidence, duplicates, _), (priority, breakdown) in ranked:
        items.append(
            GeneratedItem(
                title=item.title,
                type=item.type,
                category=item.category,
                severity=item.severity,
                priority=priority,
                priority_breakdown=breakdown,
                theme=item.theme,
                evidence=render_evidence([r.ref for r in evidence], records, duplicates),
                affected_segments=compute_segments(evidence),
                description=item.description,
                acceptance_criteria=item.acceptance_criteria,
                business_value=item.business_value,
            )
        )

    return items, report
