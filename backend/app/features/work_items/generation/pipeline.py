"""Generating work items from a finished analysis run.

The model decides *what* and *how bad* (reading real comments); code decides *how urgent*
(explainable math); guardrails make sure it is *real* (cited comments only).

1. Themes: the run's product features, each with the comments classified into it (and one for the
   comments about no feature). Context attributes (plan, rating, platform...) ride along as metadata.
2. Analyst (``work_items`` prompt): one call per feature with 2+ comments or a non-positive one,
   in parallel. The model cites comments by short id (``C12``) and never quotes them itself.
3. Semantic merge: one call groups same-root-cause drafts; code merges them.
4. Guardrails: drop uncited items, fix vocabulary, merge near-duplicates, collapse each item's
   near-identical evidence (``dedupe``), score each item, cap at 25, then prioritize the kept
   items against each other (Critical and High are rationed per generation).
"""

from __future__ import annotations

import json
import logging
import re
import threading
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor

from app.core import log_context
from app.features.analysis import ExtractionInfo
from app.features.work_items.generation import analyst
from app.features.work_items.generation.analyst import JsonLlm
from app.features.work_items.generation.evidence_review import review_evidence
from app.features.work_items.generation.guardrails import compute_segments, validate_and_merge
from app.features.work_items.generation.merge import semantic_merge
from app.features.work_items.generation.schemas import UNMAPPED_KEY, EvidenceRecord, PipelineResult, ProposedItem, Theme
from app.infrastructure.llm import CircuitOpenError, UsageContext, complete

logger = logging.getLogger(__name__)

ANALYST_CONCURRENCY = 8
UNMAPPED_BATCH_SIZE = 5
_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)


class GenerationFailed(Exception):
    pass


class JsonModel:
    """Model calls answering a JSON object, counted across threads. A reply that isn't JSON is
    asked for once more."""

    def __init__(self) -> None:
        self.calls = 0
        self._lock = threading.Lock()

    def bind(self, context: UsageContext) -> JsonLlm:
        def call(prompt: str) -> dict:
            for attempt in range(2):
                with self._lock:
                    self.calls += 1
                text = complete(
                    prompt if attempt == 0 else prompt + "\n\nReturn ONLY valid JSON, no prose.",
                    context=context, json_mode=True,
                ).text
                try:
                    parsed = json.loads(_FENCE.sub("", text.strip()))
                except json.JSONDecodeError:
                    logger.warning("Work-item generation got a reply that is not JSON (attempt %d)", attempt + 1)
                    continue
                return parsed if isinstance(parsed, dict) else {}
            raise GenerationFailed("The language model did not return JSON")

        return call


def build_themes(extractions: Iterable[ExtractionInfo], features: Sequence[dict]) -> tuple[dict[str, EvidenceRecord], list[Theme]]:
    themes = {f["key"]: Theme(key=f["key"], label=f.get("name") or f["key"], description=f.get("description") or "") for f in features}
    unmapped = Theme(key=UNMAPPED_KEY, label="Not about a known feature", description="Comments the analysis matched to no product feature.")
    records: dict[str, EvidenceRecord] = {}
    unmapped_sentiments: dict[str, str] = {}
    for index, extraction in enumerate(extractions, start=1):
        if not (extraction.text or "").strip():
            continue  # the feedback item was deleted
        if not extraction.is_feedback:
            continue  # a bot line or auto-reply is no evidence for a work item
        ref = f"C{index}"
        metadata = {str(k): str(v) for k, v in (extraction.attributes or {}).items() if v is not None and str(v).strip()}
        records[ref] = EvidenceRecord(
            ref=ref, feedback_item_id=extraction.feedback_item_id, text=extraction.text, metadata=metadata,
            author=(extraction.author or "").strip() or None,
        )
        targets = [(f.key, f.sentiment) for f in extraction.features] or [(UNMAPPED_KEY, extraction.sentiment)]
        for key, sentiment in targets:
            if key == UNMAPPED_KEY:
                theme = unmapped
                unmapped_sentiments[ref] = sentiment
            else:
                theme = themes.setdefault(key, Theme(key=key, label=key, description=""))
            theme.refs.append(ref)
            theme.sentiment_counts[sentiment] = theme.sentiment_counts.get(sentiment, 0) + 1
    ordered = [t for t in themes.values() if t.refs]
    # Unmatched feedback can contain many unrelated issues. Give each small batch its
    # own analyst call instead of limiting the entire group to two proposed items.
    # Keep the same sentinel key so saved items remain explicitly unassigned.
    for start in range(0, len(unmapped.refs), UNMAPPED_BATCH_SIZE):
        refs = unmapped.refs[start:start + UNMAPPED_BATCH_SIZE]
        counts: dict[str, int] = {}
        for ref in refs:
            sentiment = unmapped_sentiments[ref]
            counts[sentiment] = counts.get(sentiment, 0) + 1
        ordered.append(Theme(key=UNMAPPED_KEY, label=unmapped.label, description=unmapped.description,
                             refs=refs, sentiment_counts=counts))
    return records, ordered


def generate(
    extractions: Iterable[ExtractionInfo],
    features: Sequence[dict],
    *,
    template: str,
    analyst_llm: JsonLlm,
    merge_llm: JsonLlm,
    evidence_llm: JsonLlm | None = None,
) -> PipelineResult:
    records, themes = build_themes(extractions, features)
    # A final one-comment batch may include a positively worded request; let the
    # analyst see it rather than silently dropping it because of batching.
    jobs = [(t, [records[r] for r in t.refs]) for t in themes if t.key == UNMAPPED_KEY or analyst.qualifies(t)]

    def run(job: tuple[Theme, list[EvidenceRecord]]) -> list[ProposedItem] | Exception:
        theme, theme_records = job
        facts = {**compute_segments(theme_records), "comment_count": len(theme_records), "sentiment_counts": dict(theme.sentiment_counts)}
        try:
            return analyst.propose(template, theme, theme_records, facts, analyst_llm)
        except Exception as exc:  # one feature failing must not lose the others
            logger.warning("Work-item analyst failed for feature %s", theme.key, exc_info=True)
            return exc

    outcomes = []
    if jobs:
        with ThreadPoolExecutor(max_workers=min(ANALYST_CONCURRENCY, len(jobs))) as pool:
            outcomes = list(pool.map(log_context.in_context(run), jobs))
    failures = [o for o in outcomes if isinstance(o, Exception)]
    if any(isinstance(f, CircuitOpenError) for f in failures):
        raise GenerationFailed("Azure OpenAI is unavailable; try again later")
    if jobs and len(failures) == len(jobs):
        raise GenerationFailed("Work items could not be generated: every model call failed")

    proposed = [p for o in outcomes if not isinstance(o, Exception) for p in o]
    proposed, semantic_merges = semantic_merge(proposed, merge_llm, records)
    evidence_review = review_evidence(proposed, records, evidence_llm or merge_llm)
    items, report = validate_and_merge(proposed, records)
    report.update(
        comments=len(records),
        features_considered=len(jobs),
        analyst_failures=len(failures),
        proposed=len(proposed),
        semantic_merges=semantic_merges,
        evidence_review=evidence_review,
    )
    return PipelineResult(items=items, report=report)
