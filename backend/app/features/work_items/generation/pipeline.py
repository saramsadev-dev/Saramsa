"""Generating work items from a finished analysis run.

The model decides *what* and *how bad* (reading real comments); code decides *how urgent*
(explainable math); guardrails make sure it is *real* (cited comments only).

1. Themes: the run's product features, each with the comments classified into it (and one for the
   comments about no feature). Context attributes (plan, rating, platform...) ride along as metadata.
2. Analyst (``work_items`` prompt): one call per batch of feature comments,
   in parallel. The model cites comments by short id (``C12``) and never quotes them itself.
3. Semantic merge: one call groups same-root-cause drafts; code merges them.
4. Condense (``condense``): across the whole final set, code finds groups of near-duplicate drafts
   and the model confirms them (a bounded number of calls); confirmed groups become one draft.
5. Reach attribution (``attribution``): the comments no draft cites (most were never read: the
   analyst reads a sample of each feature) are matched by code to the likeliest drafts of their
   feature, and the model confirms which one draft each reports, or none (a bounded number of
   calls); a confirmed comment becomes one more citation, so reach counts it.
6. Guardrails: drop uncited items, fix vocabulary, merge near-duplicates, collapse each item's
   near-identical evidence (``dedupe``), score each item by reach x severity, then prioritize
   the resulting items against each other (``priority``: reach thresholds; Critical and High are
   rationed per generation).
"""

from __future__ import annotations

import json
import logging
from collections import Counter, defaultdict
from math import log1p
import re
import threading
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor

from app.core import log_context
from app.features.analysis import ExtractionInfo
from app.features.work_items.generation import analyst
from app.features.work_items.generation.analyst import JsonLlm
from app.features.work_items.generation.attribution import PoolComment, attribute
from app.features.work_items.generation.condense import condense
from app.features.work_items.generation.evidence_review import review_evidence
from app.features.work_items.generation.guardrails import conflicting_entities, compute_segments, validate_and_merge
from app.features.work_items.generation.merge import consolidate_matching_titles, semantic_merge
from app.features.work_items.generation.priority import PriorityPolicy
from app.features.work_items.generation.schemas import UNMAPPED_KEY, EvidenceRecord, PipelineResult, ProposedItem, Theme
from app.infrastructure.llm import CircuitOpenError, UsageContext, complete

logger = logging.getLogger(__name__)

ANALYST_CONCURRENCY = 8
FEATURE_BATCH_SIZE = 12
UNMAPPED_BATCH_SIZE = 5
BATCH_TEXT_CHARS = 24_000
_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)


class GenerationFailed(Exception):
    pass


class JsonModel:
    """Model calls answering a JSON object, counted across threads. A reply that isn't JSON is
    asked for once more. ``reasoning_effort`` and ``max_output_tokens`` bound each call."""

    def __init__(self, *, reasoning_effort: str | None = None, max_output_tokens: int | None = None) -> None:
        self.calls = 0
        self._lock = threading.Lock()
        self.reasoning_effort = reasoning_effort or None
        self.max_output_tokens = max_output_tokens

    def bind(self, context: UsageContext) -> JsonLlm:
        def call(prompt: str) -> dict:
            for attempt in range(2):
                with self._lock:
                    self.calls += 1
                text = complete(
                    prompt if attempt == 0 else prompt + "\n\nReturn ONLY valid JSON, no prose.",
                    context=context, json_mode=True,
                    reasoning_effort=self.reasoning_effort, max_output_tokens=self.max_output_tokens,
                ).text
                try:
                    parsed = json.loads(_FENCE.sub("", text.strip()))
                except json.JSONDecodeError:
                    logger.warning("Work-item generation got a reply that is not JSON (attempt %d)", attempt + 1)
                    continue
                return parsed if isinstance(parsed, dict) else {}
            raise GenerationFailed("The language model did not return JSON")

        return call


#: Comments most likely to hold a request come first when a feature is sampled.
_SENTIMENT_ORDER = {"negative": 0, "mixed": 1, "neutral": 2, "none": 3, "positive": 4}
_SPACES = re.compile(r"\s+")


def _normalized(text: str) -> str:
    return _SPACES.sub(" ", text).strip().casefold()


def _usefulness(record: EvidenceRecord, sentiment: str, position: int) -> tuple[int, int, int]:
    """Sort key, most useful first: complaints and mixed comments, then the more specific (longer,
    up to 400 characters), then the earlier."""
    return _SENTIMENT_ORDER.get(sentiment, 2), -min(len(record.text), 400), position


def representative_refs(
    refs: Sequence[str], records: dict[str, EvidenceRecord], sentiments: dict[str, str], limit: int | None,
) -> list[str]:
    """At most ``limit`` of ``refs``: one per distinct text, complaints and mixed comments first,
    then the more specific (longer, up to 400 characters); ``limit=None`` keeps every ref in order."""
    if limit is None or len(refs) <= limit:
        return list(refs)
    seen: set[str] = set()
    distinct = []
    for position, ref in enumerate(refs):
        key = _normalized(records[ref].text)
        if key in seen:
            continue
        seen.add(key)
        distinct.append((*_usefulness(records[ref], sentiments.get(ref, ""), position), ref))
    distinct.sort()
    chosen = {ref for *_, ref in distinct[:limit]}
    return [ref for ref in refs if ref in chosen]  # original order, so batches read naturally


def attribution_pool(
    themes: Sequence[Theme], items: Sequence[ProposedItem], records: dict[str, EvidenceRecord],
) -> list[PoolComment]:
    """The comments no draft cites, from the full (unsampled) themes, with the features each was
    classified into; ordered like ``representative_refs`` orders a sample (complaints and mixed
    comments first, then the more specific), so a capped budget checks the most useful first.
    Exact repeats stay in: each is another customer."""
    cited = {ref for item in items for ref in item.evidence_refs}
    position = {ref: n for n, ref in enumerate(records)}
    features: dict[str, set[str]] = defaultdict(set)
    keys: dict[str, tuple[int, int, int]] = {}
    for theme in themes:
        for ref in theme.refs:
            if ref in cited or ref not in records:
                continue
            features[ref].add(theme.key)
            key = _usefulness(records[ref], theme.sentiments_by_ref.get(ref, ""), position[ref])
            keys[ref] = min(key, keys.get(ref, key))  # its most negative feature sentiment counts
    order = sorted(features, key=keys.__getitem__)
    return [PoolComment(ref, frozenset(features[ref])) for ref in order]


def build_themes(
    extractions: Iterable[ExtractionInfo], features: Sequence[dict], *,
    max_records_per_feature: int | None = None, max_unmapped_records: int | None = None,
) -> tuple[dict[str, EvidenceRecord], list[Theme]]:
    """The comments and the analyst's batches: each feature's sample (see ``representative_refs``)
    cut into batches of at most ``FEATURE_BATCH_SIZE`` comments."""
    records, full = collect_themes(extractions, features)
    return records, batch_themes(full, records, max_records_per_feature=max_records_per_feature,
                                 max_unmapped_records=max_unmapped_records)


def collect_themes(
    extractions: Iterable[ExtractionInfo], features: Sequence[dict],
) -> tuple[dict[str, EvidenceRecord], list[Theme]]:
    """The feedback comments by short id, and one theme per feature (then the unmapped comments)
    holding *every* comment classified into it, unsampled: reach attribution looks at the comments
    the sample left out."""
    themes = {f["key"]: Theme(key=f["key"], label=f.get("name") or f["key"], description=f.get("description") or "") for f in features}
    unmapped = Theme(key=UNMAPPED_KEY, label="Not about a known feature", description="Comments the analysis matched to no product feature.")
    records: dict[str, EvidenceRecord] = {}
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
            else:
                theme = themes.setdefault(key, Theme(key=key, label=key, description=""))
            theme.sentiments_by_ref[ref] = sentiment
            theme.sentiment_counts[sentiment] = theme.sentiment_counts.get(sentiment, 0) + 1
            theme.refs.append(ref)
    return records, [*themes.values(), unmapped]


def batch_themes(
    themes: Sequence[Theme], records: dict[str, EvidenceRecord], *,
    max_records_per_feature: int | None = None, max_unmapped_records: int | None = None,
) -> list[Theme]:
    ordered = []
    for theme in themes:
        is_unmapped = theme.key == UNMAPPED_KEY
        batch_size = UNMAPPED_BATCH_SIZE if is_unmapped else FEATURE_BATCH_SIZE
        limit = max_unmapped_records if is_unmapped else max_records_per_feature
        batch = Theme(theme.key, theme.label, theme.description)
        chars = 0
        for ref in representative_refs(theme.refs, records, theme.sentiments_by_ref, limit):
            length = len(records[ref].text)
            if batch.refs and (len(batch.refs) >= batch_size or chars + length > BATCH_TEXT_CHARS):
                ordered.append(batch)
                batch = Theme(theme.key, theme.label, theme.description)
                chars = 0
            batch.refs.append(ref)
            sentiment = theme.sentiments_by_ref[ref]
            batch.sentiments_by_ref[ref] = sentiment
            batch.sentiment_counts[sentiment] = batch.sentiment_counts.get(sentiment, 0) + 1
            chars += length
        if batch.refs:
            ordered.append(batch)
    return ordered


def _review_coverage(
    remaining: list[EvidenceRecord], existing: list[ProposedItem], names: dict[str, str],
    template: str, llm: JsonLlm,
) -> tuple[list[ProposedItem], int]:
    """Find missing requests even when another request in the same comment was cited."""
    if not remaining:
        return [], 0
    batches = []
    batch = []
    size = 0
    for record in remaining:
        if batch and (len(batch) == FEATURE_BATCH_SIZE or size + len(record.text) > BATCH_TEXT_CHARS):
            batches.append(batch)
            batch, size = [], 0
        batch.append(record)
        size += len(record.text)
    batches.append(batch)

    cited_by: dict[str, list[str]] = defaultdict(list)
    for item in existing:
        for ref in item.evidence_refs:
            cited_by[ref].append(item.title)

    def words(text: str) -> set[str]:
        return set(re.findall(r"\w{3,}", text.casefold()))

    # Weight terms that distinguish this backlog's actions. Rank per comment so one
    # verbose review cannot displace all matches for the other rows in its batch.
    terms = [words(item.title) | words(item.description[:500]) for item in existing]
    frequency = Counter(term for item_terms in terms for term in item_terms)
    weights = {term: log1p(len(existing) / count) for term, count in frequency.items()}

    def review_batch(batch):
        titles = {}
        for record in batch:
            query = words(record.text)
            scores = [sum(weights[t] for t in query & item_terms) for item_terms in terms]
            candidates = sorted(range(len(existing)), key=scores.__getitem__, reverse=True)
            for i in candidates[:8]:
                if scores[i] > 0:
                    titles[existing[i].title] = None
        already_cited = {record.ref: cited_by[record.ref] for record in batch if record.ref in cited_by}
        theme = Theme(UNMAPPED_KEY, "Any product issue or improvement",
                      "Consider each comment on its own, across all product areas.",
                      refs=[r.ref for r in batch])
        facts = {**compute_segments(batch), "comment_count": len(batch)}
        try:
            return analyst.propose(template, theme, batch, facts, llm, existing_titles=list(titles), feature_names=names, already_cited=already_cited)
        except Exception:
            logger.warning("Final feedback coverage review failed", exc_info=True)
            return None

    with ThreadPoolExecutor(max_workers=min(ANALYST_CONCURRENCY, len(batches))) as pool:
        outcomes = list(pool.map(log_context.in_context(review_batch), batches))
    return [p for outcome in outcomes if outcome for p in outcome], sum(outcome is None for outcome in outcomes)


def generate(
    extractions: Iterable[ExtractionInfo],
    features: Sequence[dict],
    *,
    template: str,
    analyst_llm: JsonLlm,
    merge_llm: JsonLlm,
    evidence_llm: JsonLlm | None = None,
    max_records_per_feature: int | None = None,
    max_unmapped_records: int | None = None,
    max_coverage_records: int | None = None,
    condense_max_calls: int = 0,
    attribution_max_calls: int = 0,
    attribution_batch_size: int = 20,
    priority_policy: PriorityPolicy | None = None,
) -> PipelineResult:
    """Draft work items. The ``max_*`` limits bound the model calls on large uploads (``None``:
    every comment is read, which costs one call per batch of comments); ``condense_max_calls``
    bounds the calls confirming near-duplicate drafts (0: none are merged at that stage), and
    ``attribution_max_calls`` the calls crediting drafts with the comments the sample left out
    (``attribution_batch_size`` comments each; 0: drafts keep only the analyst's citations)."""
    extractions = list(extractions)
    records, full_themes = collect_themes(extractions, features)
    themes = batch_themes(
        full_themes, records,
        max_records_per_feature=max_records_per_feature, max_unmapped_records=max_unmapped_records,
    )
    # Positively worded requests also reach the analyst.
    jobs = [(t, [records[r] for r in t.refs]) for t in themes]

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

    proposed = []
    invalid_ids = 0
    uncited = 0

    for (theme, _), outcome in zip(jobs, outcomes):
        if isinstance(outcome, Exception):
            continue
        allowed = set(theme.refs)
        for proposal in outcome:
            refs = [ref.strip() for ref in proposal.evidence_refs if ref.strip() in allowed]
            invalid_ids += len(proposal.evidence_refs) - len(refs)
            if not refs:
                uncited += 1
                continue
            proposal.evidence_refs = list(dict.fromkeys(refs))
            proposed.append(proposal)
    proposed, semantic_merges = semantic_merge(proposed, merge_llm, records)
    verifier = evidence_llm or merge_llm
    evidence_review = review_evidence(proposed, records, verifier)
    surviving = [item for item in proposed if item.evidence_refs]
    names = {f["key"]: f.get("name") or f["key"] for f in features}
    coverage_pool = list(records.values())
    if max_coverage_records is not None and len(coverage_pool) > max_coverage_records:
        # Comments no draft cites yet come first: they are where a request is most likely missed.
        cited = {ref for item in surviving for ref in item.evidence_refs}
        sentiments = {ref: s for theme in themes for ref, s in theme.sentiments_by_ref.items()}
        not_cited = [r.ref for r in coverage_pool if r.ref not in cited]
        chosen = representative_refs(not_cited, records, sentiments, max_coverage_records)
        if len(chosen) < max_coverage_records:
            already = [r.ref for r in coverage_pool if r.ref in cited]
            chosen += representative_refs(already, records, sentiments, max_coverage_records - len(chosen))
        keep = set(chosen)
        coverage_pool = [r for r in coverage_pool if r.ref in keep]
    recovered, recovery_failures = _review_coverage(coverage_pool, surviving, names, template, analyst_llm)
    if recovered:
        # Run the verifier only on the newly recovered evidence. Exact-title proposals
        # cite a pre-existing action, so review against that action's actual scope.
        originals: dict[str, list[ProposedItem]] = defaultdict(list)
        for item in surviving:
            originals[item.title.casefold()].append(item)

        def compatible_original(proposal):
            compatible = [candidate for candidate in originals[proposal.title.casefold()]
                          if not conflicting_entities(candidate.evidence_refs + proposal.evidence_refs, records)]
            return compatible[0] if len(compatible) == 1 else None

        verifiable = []
        for item in recovered:
            original = compatible_original(item) if item.citation_only else None
            if original:
                item.description = original.description
                item.acceptance_criteria = original.acceptance_criteria
            elif item.citation_only:
                continue  # An ambiguous or conflicting link cannot create a draft.
            verifiable.append(item)
        recovered = verifiable
        review = review_evidence(recovered, records, verifier)
        for key, count in review.items():
            evidence_review[key] = count + evidence_review.get(key, 0)
        for item in recovered:
            if not item.evidence_refs:
                uncited += 1
                continue
            original = compatible_original(item) if item.citation_only else None
            if original:
                original.evidence_refs = list(dict.fromkeys(original.evidence_refs + item.evidence_refs))
            elif not item.citation_only:
                proposed.append(item)
                originals[item.title.casefold()].append(item)
    proposed, final_merges = consolidate_matching_titles(proposed, merge_llm, records)
    semantic_merges.extend(final_merges)
    proposed, condensed = condense(proposed, records, llm=merge_llm, max_calls=condense_max_calls)
    semantic_merges.extend(condensed.pop("merges"))
    proposed, attributed = attribute(
        proposed, records, attribution_pool(full_themes, proposed, records) if attribution_max_calls > 0 else [],
        llm=merge_llm, max_calls=attribution_max_calls, batch_size=attribution_batch_size,
    )
    items, report = validate_and_merge(proposed, records, policy=priority_policy)
    report["invalid_ids_stripped"] += invalid_ids
    report["dropped_no_citation"] += uncited
    report.update(
        comments=len(records),
        comments_sampled=len({ref for theme, _ in jobs for ref in theme.refs}),
        coverage_reviewed=len(coverage_pool),
        features_considered=len({theme.key for theme, _ in jobs}),
        analyst_failures=len(failures) + recovery_failures,
        proposed=len(proposed),
        semantic_merges=semantic_merges,
        evidence_review=evidence_review,
        condense=condensed,
        attribution=attributed,
    )
    return PipelineResult(items=items, report=report)
