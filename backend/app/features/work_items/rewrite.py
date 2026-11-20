"""The prompt and answer parsing for rewriting one work item on request ("Make it shorter")."""

from __future__ import annotations

import json

from app.features.work_items.models import WorkItem
from app.features.work_items.schemas import RewriteOut

MAX_TOKENS = 4000
MAX_QUOTES = 20
MAX_QUOTE_CHARS = 500

PROMPT = """You rewrite one work item for a product team, following the editor's instruction.

Instruction: {instruction}

Rules:
- Keep every fact grounded in the current work item and the customer comments below. Do not invent
  numbers, customers, features or causes that they do not state.
- Change only what the instruction asks for; keep the rest close to the current wording.
- Plain, specific language. No marketing tone.
- "acceptance_criteria" is a list of short, testable statements, one per entry.

Current work item (JSON):
{item}

Customer comments behind it:
{quotes}

Answer with a JSON object: {{"title": str, "description": str, "acceptance_criteria": [str]}}"""


def build_prompt(item: WorkItem, instruction: str) -> str:
    current = {
        "type": item.type,
        "title": item.title,
        "description": item.description,
        "acceptance_criteria": [line for line in (item.acceptance_criteria or "").splitlines() if line.strip()],
    }
    quotes = [str(e.get("quote") or "").strip()[:MAX_QUOTE_CHARS] for e in (item.evidence or [])[:MAX_QUOTES]]
    return PROMPT.format(
        instruction=instruction.strip(),
        item=json.dumps(current, indent=2, ensure_ascii=False),
        quotes="\n".join(f"- {q}" for q in quotes if q) or "(none)",
    )


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def parse_answer(answer: dict, item: WorkItem) -> RewriteOut:
    """The model's answer as a proposal; a missing or empty field keeps the item's current value."""
    criteria = answer.get("acceptance_criteria")
    if isinstance(criteria, list):
        criteria = "\n".join(c.strip() for c in criteria if isinstance(c, str) and c.strip())
    return RewriteOut(
        title=_text(answer.get("title"))[:500] or item.title,
        description=_text(answer.get("description")) or item.description,
        acceptance_criteria=_text(criteria) or item.acceptance_criteria,
    )
