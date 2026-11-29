"""The analyst call: one per product feature, proposing work items that cite comment ids only."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from string import Template

from app.features.work_items.generation.schemas import CATEGORIES, EvidenceRecord, ProposedItem, Theme

logger = logging.getLogger(__name__)

#: ``llm(prompt) -> parsed JSON object``.
JsonLlm = Callable[[str], dict]

#: Two items per feature; a third only for a distinct critical issue, and only where the
#: classification found negative comments (the analyst's own labels can't earn the slot).
BASE_ITEMS = 2
MAX_ITEMS = 3
STRENGTH_MIN_POSITIVE_SHARE = 0.6
STRENGTH_MIN_COMMENTS = 3
#: Comments shown per feature (evenly spread over the feature's comments) and their length.
MAX_COMMENTS = 150
COMMENT_MAX_CHARS = 600


def qualifies(theme: Theme) -> bool:
    """Two or more comments, or a single one that is not praise (a lone crash report counts)."""
    if len(theme.refs) >= 2:
        return True
    return any(theme.sentiment_counts.get(s, 0) for s in ("negative", "neutral", "mixed", "none"))


def critical_slot(theme: Theme) -> bool:
    return theme.sentiment_counts.get("negative", 0) + theme.sentiment_counts.get("mixed", 0) > 0


def sample(records: list[EvidenceRecord], limit: int = MAX_COMMENTS) -> list[EvidenceRecord]:
    if len(records) <= limit:
        return records
    step = len(records) / limit
    return [records[int(i * step)] for i in range(limit)]


def _line(record: EvidenceRecord) -> str:
    prefix = " | ".join(f"{k}: {v}" for k, v in record.metadata.items() if str(v).strip())
    text = record.text[:COMMENT_MAX_CHARS]
    return f"[{record.ref}] " + (f"[{prefix}] {text}" if prefix else text)


def propose(template: str, theme: Theme, records: list[EvidenceRecord], segment_facts: dict, llm: JsonLlm) -> list[ProposedItem]:
    shown = sample(records)
    total = sum(theme.sentiment_counts.values()) or len(records)
    positive_share = theme.sentiment_counts.get("positive", 0) / total if total else 0.0
    strengths_allowed = positive_share >= STRENGTH_MIN_POSITIVE_SHARE and len(records) >= STRENGTH_MIN_COMMENTS
    prompt = Template(template).safe_substitute(
        feature_name=theme.label,
        feature_key=theme.key,
        feature_description=theme.description or "-",
        segment_facts=json.dumps(segment_facts, indent=2),
        comments="\n".join(_line(r) for r in shown),
        base_items=BASE_ITEMS,
        categories=json.dumps(list(CATEGORIES)),
        valid_ids=json.dumps([r.ref for r in shown]),
        strength_rule=(
            'You MAY include at most ONE item of type "strength" (something users love), since this feedback is predominantly positive.'
            if strengths_allowed
            else 'Do NOT output any item of type "strength" for this feature.'
        ),
    )
    parsed = llm(prompt)
    raw_items = parsed.get("work_items") if isinstance(parsed, dict) else None

    extra_slot = critical_slot(theme)
    proposals: list[ProposedItem] = []
    strengths = 0
    for raw in (raw_items if isinstance(raw_items, list) else [])[:MAX_ITEMS]:
        if not isinstance(raw, dict):
            continue
        if len(proposals) >= BASE_ITEMS and (not extra_slot or str(raw.get("severity")) != "critical"):
            continue
        item_type = str(raw.get("type") or "")
        if item_type == "strength":
            if not strengths_allowed or strengths >= 1:
                continue
            strengths += 1
        proposals.append(
            ProposedItem(
                title=str(raw.get("title") or "").strip()[:500] or "Untitled work item",
                type=item_type,
                category=str(raw.get("category") or ""),
                severity=str(raw.get("severity") or ""),
                evidence_refs=[str(e) for e in (raw.get("evidence_ids") or []) if isinstance(e, (str, int))],
                description=str(raw.get("description") or ""),
                acceptance_criteria=_text(raw.get("acceptance_criteria")),
                business_value=str(raw.get("business_value") or ""),
                theme=theme.key,
            )
        )
    return proposals


def _text(value) -> str:
    """Acceptance criteria sometimes come back as a list of bullet points."""
    if isinstance(value, list):
        return "\n".join(f"- {str(v).strip()}" for v in value if str(v).strip())
    return str(value or "")
