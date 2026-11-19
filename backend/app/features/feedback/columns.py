"""Finding the feedback text in a table, and turning its rows into feedback items.

One model call per file labels every column: ``primary_text`` (end-user feedback prose; there
may be several, joined per row), ``context`` (who/what/when: plan, platform, rating...: kept as
item attributes) or ``noise`` (ids, internal notes: dropped). It may also name the column that
already labels each row's feature or category.

There is no fallback guess: a length-based heuristic can't tell customer feedback from agent
notes, and a wrong column would produce a plausible but wrong analysis. A failed call fails the
upload (``LlmError``, 502); an answer naming no existing text column is "no feedback column".
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any

from app.infrastructure.llm import UsageContext, complete

logger = logging.getLogger(__name__)

TASK_TYPE = "column_classification"
SAMPLE_ROWS = 10

_SYSTEM = "You classify spreadsheet columns. You always return a single valid JSON object and nothing else."

_LABELS = {
    "Feature Area": "Feature",
    "Subscription Type": "Plan",
    "Subscription": "Plan",
    "User Type": "Persona",
    "Customer Type": "Persona",
    "User Sentiment": "User-labeled sentiment",
    "Sentiment": "User-labeled sentiment",
    "Stars": "Rating",
}


@dataclass(frozen=True)
class Classification:
    text_columns: list[str] = field(default_factory=list)
    context_columns: list[str] = field(default_factory=list)
    category_column: str | None = None


@dataclass(frozen=True)
class ItemDraft:
    text: str
    attributes: dict[str, Any] = field(default_factory=dict)
    author: str | None = None
    posted_at: Any = None
    external_id: str | None = None


def _prompt(headers: list[str], sample: list[dict[str, Any]]) -> str:
    sample_json = json.dumps(sample, ensure_ascii=False, default=str, indent=2)
    return f"""You are helping classify columns in a customer-feedback table before analysis.

Columns: {headers}

First {len(sample)} rows (JSON):
{sample_json}

Classify every column into exactly ONE of three buckets:

1. "primary_text": the column(s) that hold the free-form, END-USER-FACING customer
   feedback (the actual comment, review, complaint, request, or message - typically
   multi-sentence prose written BY the customer). A file may have MORE THAN ONE such
   column - for example a "Description" and a separate "Additional comments" that are
   both written by the end user. Include EVERY column that holds end-user feedback
   prose; they will be concatenated per row. Do NOT include internal/agent-authored
   text such as "Work notes", "Internal notes", or "Resolution" - those are noise.
   Do NOT include short title/subject/summary columns (for example "Short description")
   when richer description/comment/message columns exist; those short title columns are
   context, not primary text.
   Return a JSON array; use a single-element array when only one column qualifies.

2. "context": columns that describe WHO gave the feedback, on WHAT, WHEN, or
   carry a useful quantitative signal. Examples: persona, plan, subscription,
   platform, device, rating, score, feature area, category, sentiment label.
   These are short, low-cardinality, and meaningful for segmenting analysis.

3. "noise": columns to ignore for analysis. Examples: primary keys / IDs
   ("FB001", uuids), internal flags, timestamps unless asked, and internal/
   agent-authored notes that aren't customer feedback (e.g. "Work notes").

Also identify the single column that best represents a pre-existing feature /
category / topic label (e.g. "feature_area", "category", "topic", "module").
Return its name in "taxonomy_seed_column", or null if no column qualifies.

Respond with a single JSON object, no prose:

{{
  "primary_text": ["<column_name>", ...],
  "context": ["<col>", "<col>", ...],
  "noise": ["<col>", ...],
  "taxonomy_seed_column": "<col>" | null
}}"""


def _parse_answer(content: str) -> dict[str, Any] | None:
    """The first JSON object in the reply, tolerating code fences and surrounding prose."""
    fence = re.search(r"```(?:json)?\s*(.+?)\s*```", content or "", re.DOTALL)
    candidate = fence.group(1) if fence else (content or "")
    braces = re.search(r"\{.*\}", candidate, re.DOTALL)
    for text in (candidate, braces.group(0) if braces else None):
        if not text:
            continue
        try:
            parsed = json.loads(text)
        except ValueError:
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


def _names(value: Any) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return []
    return [str(v) for v in value if v is not None and str(v).strip()]


def classify_columns(headers: list[str], rows: list[dict[str, Any]], *, context: UsageContext) -> Classification:
    """Ask the model which columns hold the feedback. Empty ``text_columns`` = none found."""
    sample = rows[:SAMPLE_ROWS]
    result = complete(
        [{"role": "system", "content": _SYSTEM}, {"role": "user", "content": _prompt(headers, sample)}],
        context=context,
        json_mode=True,
    )
    answer = _parse_answer(result.text) or {}
    valid = set(headers)
    text_columns = [c for c in _names(answer.get("primary_text")) if c in valid]
    if not text_columns:
        logger.info("Column classifier found no feedback text column")
        return Classification()
    taken = set(text_columns)
    context_columns = [c for c in _names(answer.get("context")) if c in valid and c not in taken]
    category = answer.get("taxonomy_seed_column")
    return Classification(
        text_columns=text_columns,
        context_columns=list(dict.fromkeys(context_columns)),
        category_column=category if isinstance(category, str) and category in valid else None,
    )


def _label(column: str) -> str:
    cleaned = column.replace("_", " ").replace("-", " ").strip().title()
    return _LABELS.get(cleaned, cleaned)


def attribute_key(column: str) -> str:
    return column.strip().lower().replace(" ", "_").replace("-", "_")


def build_items(rows: list[dict[str, Any]], classification: Classification) -> tuple[list[ItemDraft], int]:
    """One item per row with feedback text; returns (items, rows skipped for having none).

    One text column gives its value as is; several give ``Label: value`` parts joined by a blank
    line (blank parts left out) so the analysis can tell them apart. Context columns and the
    category column become attributes keyed by the lower_snake column name.
    """
    columns = classification.text_columns
    category = [classification.category_column] if classification.category_column else []
    kept = list(dict.fromkeys([*classification.context_columns, *category]))
    items: list[ItemDraft] = []
    skipped = 0
    for row in rows:
        parts = [(c, str(row[c]).strip()) for c in columns if c in row and str(row[c]).strip()]
        if not parts:
            skipped += 1
            continue
        if len(columns) == 1:
            text = parts[0][1]
        else:
            text = "\n\n".join(f"{_label(c)}: {value}" for c, value in parts)
        attributes = {attribute_key(c): row[c] for c in kept if c in row}
        items.append(ItemDraft(text=text, attributes=attributes))
    return items, skipped
