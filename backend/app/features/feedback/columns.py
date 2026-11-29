"""Finding the feedback text in a table, and turning its rows into feedback items.

One model call per file labels every column: ``primary_text`` (end-user feedback prose; there
may be several, joined per row), ``context`` (who/what/when: plan, platform, rating...: kept as
item attributes) or ``noise`` (ids, internal notes: dropped). It may also name the column that
already labels each row's feature or category; a column that only segments the feedback
(priority, plan, status, rating, channel...) is never accepted as that, whatever the model says.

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
#: Longer sample values are cut in the prompt: the model only needs to see what a column holds, and
#: one huge cell (a pasted log, a 1 MB comment) must not blow the context window or the bill.
SAMPLE_VALUE_CHARS = 500

# A taxonomy seed column names the part of the product each row is about. Columns that segment
# feedback instead (who sent it, how urgent it is, which plan, where it came from) make useless
# "features" such as urgent/normal/high/low, so they are rejected by name and by value.
_NOT_A_TAXONOMY_WORDS = frozenset(
    "priority priorities severity urgency status state stage plan plans tier subscription pricing "
    "rating ratings score nps csat sentiment channel source platform device os browser version "
    "persona role segment region country locale language team assignee agent owner customer "
    "store marketplace market storefront date time id".split()
)
_LEVEL_VALUES = frozenset(
    "low medium med high urgent critical normal minor major blocker trivial none p0 p1 p2 p3 p4 p5 "
    "open closed pending resolved new solved on-hold yes no true false".split()
)
# A product-area column names many areas; one that shows only a couple of distinct values across a
# well-filled sample (App Store / Google Play, Web / Mobile) segments the feedback instead.
_MIN_FILLED_FOR_SPREAD_CHECK = 6
_MAX_SEGMENT_VALUES = 2


def _words(name: str) -> set[str]:
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", name)
    return {w.lower() for w in re.split(r"[^A-Za-z0-9]+", spaced) if w}


def _usable_seed(column: str, rows: list[dict[str, Any]]) -> bool:
    """False for a segmenting column (priority, plan, status, rating, store...), one whose sampled
    values are all levels/statuses/numbers, or one with only a couple of distinct values across a
    well-filled sample, rather than product-area labels."""
    if _words(column) & _NOT_A_TAXONOMY_WORDS:
        return False
    values = {" ".join(str(r.get(column)).split()).lower() for r in rows if r.get(column) not in (None, "")}
    if values and all(v in _LEVEL_VALUES or re.fullmatch(r"[\d.,%/ -]+", v) for v in values):
        return False
    filled = sum(1 for r in rows if r.get(column) not in (None, ""))
    if filled >= _MIN_FILLED_FOR_SPREAD_CHECK and len(values) <= _MAX_SEGMENT_VALUES:
        return False
    return True


_SYSTEM = "You classify spreadsheet columns. You always return a single valid JSON object and nothing else."

# Explicit entity identifiers are useful for separating product or location issues. Do not
# retain arbitrary IDs (which may identify an individual reviewer) on this basis.
_ENTITY_COLUMNS = frozenset({"product_id", "product_name", "clothing_id", "clothing_name", "sku", "business_id", "business_name", "store_id", "store_name", "location_id", "location_name", "branch_id", "branch_name", "hotel_id", "hotel_name"})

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
category / topic label (e.g. "feature_area", "category", "topic", "module"): one that names
the PART OF THE PRODUCT each row is about. Priority, severity, status, plan, tier, rating,
score, channel, platform, region and other segmenting columns are context, never the
taxonomy seed. Return its name in "taxonomy_seed_column", or null if no column qualifies.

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


def _clipped(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    def clip(value: Any) -> Any:
        if isinstance(value, str) and len(value) > SAMPLE_VALUE_CHARS:
            return value[:SAMPLE_VALUE_CHARS] + "..."
        return value

    return [{k: clip(v) for k, v in row.items()} for row in rows]


def classify_columns(headers: list[str], rows: list[dict[str, Any]], *, context: UsageContext) -> Classification:
    """Ask the model which columns hold the feedback. Empty ``text_columns`` = none found."""
    sample = rows[:SAMPLE_ROWS]
    result = complete(
        [{"role": "system", "content": _SYSTEM}, {"role": "user", "content": _prompt(headers, _clipped(sample))}],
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
    context_columns.extend(c for c in headers if attribute_key(c) in _ENTITY_COLUMNS and c not in taken)
    category = answer.get("taxonomy_seed_column")
    if not (isinstance(category, str) and category in valid):
        category = None
    elif not _usable_seed(category, sample):
        logger.info("Ignoring a segmenting column as the taxonomy seed", extra={"column": category})
        if category not in taken:
            context_columns.append(category)
        category = None
    return Classification(
        text_columns=text_columns,
        context_columns=list(dict.fromkeys(context_columns)),
        category_column=category,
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
