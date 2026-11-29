"""The analyst call: one per batch of feature feedback, proposing work items that cite comment ids only."""

from __future__ import annotations

import json
from collections.abc import Callable
from string import Template

from app.features.work_items.generation.schemas import CATEGORIES, EvidenceRecord, ProposedItem, Theme

#: ``llm(prompt) -> parsed JSON object``.
JsonLlm = Callable[[str], dict]

def _line(record: EvidenceRecord) -> str:
    prefix = " | ".join(f"{k}: {v}" for k, v in record.metadata.items() if str(v).strip())
    return f"[{record.ref}] " + (f"[{prefix}] {record.text}" if prefix else record.text)


def propose(template: str, theme: Theme, records: list[EvidenceRecord], segment_facts: dict, llm: JsonLlm) -> list[ProposedItem]:
    prompt = Template(template).safe_substitute(
        feature_name=theme.label,
        feature_key=theme.key,
        feature_description=theme.description or "-",
        segment_facts=json.dumps(segment_facts, indent=2),
        comments="\n".join(_line(r) for r in records),
        base_items=max(2, 2 * len(records)),
        categories=json.dumps(list(CATEGORIES)),
        valid_ids=json.dumps([r.ref for r in records]),
        strength_rule='Only propose concrete changes. Praise alone belongs in insights, not a work item.',
    )
    prompt += (
        "\nRead every comment. Include each distinct actionable request or problem in this feature, "
        "even if only one person reports it or describes it positively. Cite all supporting IDs. "
        "If two comments need the same change, draft one item. Praise without a specific change "
        "does not require an action. Do not invent maintain, preserve, or monitor tasks from praise. "
        "Cite a complaint only from text that describes the same problem. Never cite general "
        "praise to inflate the frequency of a specific issue. Keep different workflows and failures separate. "
        "The item allowance is a ceiling, never a target."
    )
    parsed = llm(prompt)
    raw_items = parsed.get("work_items") if isinstance(parsed, dict) else None

    proposals: list[ProposedItem] = []
    for raw in raw_items if isinstance(raw_items, list) else []:
        if not isinstance(raw, dict):
            continue
        item_type = str(raw.get("type") or "")
        if item_type == "strength":
            continue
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
