"""Finding a project's product features in its feedback with the model.

Two methods, chosen by ``DISCOVERY_METHOD``:

- ``sample`` (default): one call over a deterministic, de-duplicated, evenly spread sample of up
  to 300 comments (each cut to 300 characters). An empty or unreadable answer is retried once
  with a larger token budget (gpt-5-mini can spend a small budget entirely on reasoning).
- ``cluster``: every comment is embedded, reduced with UMAP and clustered with HDBSCAN; the
  model names each cluster, mines the outliers for rare topics, then merges near-duplicates and
  names the domain. Below ``DISCOVERY_MIN_FOR_CLUSTER`` comments it asks the model directly
  (``direct``). Embeddings and the model are API calls; UMAP/HDBSCAN are local math.

Both return features named in the customers' own words, exactly as the model wrote them (only
odd Unicode hyphens are normalised), never comment-type buckets such as "Feature Requests".
"""

from __future__ import annotations

import json
import logging
import random
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from app.core.config import get_settings
from app.core.errors import AppError
from app.infrastructure.llm import LlmEmptyResponse, UsageContext, complete, embed

logger = logging.getLogger(__name__)

TASK_TYPE = "taxonomy_discovery"

SAMPLE_SIZE = 300
SAMPLE_CHARS = 300
TOKEN_BUDGETS = (12000, 20000)
MAX_FEATURES = 15
LABEL_SAMPLE = 15
OUTLIER_MIN = 8
CLUSTER_MAX_TOKENS = 2000

#: Comment types and vague catch-alls: never product areas.
GENERIC_TERMS = {
    "experience", "overall", "overall experience", "user experience", "service quality", "quality",
    "service", "general", "general feedback", "other", "others", "miscellaneous", "feature requests",
    "feature request", "bugs", "bug reports", "bugs & issues", "bugs & stability", "issues", "complaints",
    "suggestions", "praise", "questions", "feedback",
}
_HYPHENS = re.compile("[‐-―−]")


class DiscoveryFailed(AppError):
    status_code, code, default_message = 502, "discovery_failed", "Could not discover features from this feedback"


@dataclass(frozen=True)
class FeatureDraft:
    name: str
    description: str = ""
    keywords: tuple[str, ...] = ()


@dataclass
class DiscoveryResult:
    domain: str | None
    features: list[FeatureDraft]
    method: str
    stats: dict[str, int] = field(default_factory=dict)


# --- Parsing the model's answers -----------------------------------------------------------------


def parse_json_object(content: str) -> dict[str, Any] | None:
    """The first JSON object in a reply, tolerating code fences and surrounding prose."""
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


def clean_keywords(raw: Any) -> tuple[str, ...]:
    if not isinstance(raw, list):
        return ()
    seen: set[str] = set()
    out: list[str] = []
    for value in raw:
        if not isinstance(value, str):
            continue
        word = " ".join(value.split())
        if word and word.lower() not in seen:
            seen.add(word.lower())
            out.append(word)
    return tuple(out)


def clean_features(raw: Any, *, limit: int = MAX_FEATURES) -> list[FeatureDraft]:
    """Usable features from ``[{"name", "description", "keywords"}]`` or plain names: generic and
    case-duplicate names dropped, at most ``limit``."""
    if not isinstance(raw, list):
        return []
    out: list[FeatureDraft] = []
    seen: set[str] = set()
    for item in raw:
        if isinstance(item, dict):
            name = str(item.get("name") or "")
            description = " ".join(str(item.get("description") or item.get("definition") or "").split())
            keywords = clean_keywords(item.get("keywords"))
        elif isinstance(item, str):
            name, description, keywords = item, "", ()
        else:
            continue
        name = " ".join(_HYPHENS.sub("-", name).split())
        folded = name.lower()
        if not name or folded in GENERIC_TERMS or folded in seen:
            continue
        seen.add(folded)
        out.append(FeatureDraft(name=name, description=description, keywords=keywords))
    if len(out) > limit:
        logger.warning("Discovery returned %d features; keeping the first %d", len(out), limit)
    return out[:limit]


def _answer_features(answer: dict[str, Any], *, limit: int = MAX_FEATURES) -> list[FeatureDraft]:
    raw = answer.get("aspects")
    if raw is None:
        raw = answer.get("suggested_aspects")
    return clean_features(raw, limit=limit)


def _domain(answer: dict[str, Any]) -> str | None:
    value = answer.get("identified_domain")
    return " ".join(value.split())[:255] or None if isinstance(value, str) else None


# --- Sample method -------------------------------------------------------------------------------


def sample_comments(comments: list[str]) -> list[str]:
    """Deterministic, de-duplicated, evenly spread (exports are often grouped by date or channel),
    each cut to ``SAMPLE_CHARS``."""
    seen: set[str] = set()
    unique: list[str] = []
    for comment in comments:
        text = " ".join(str(comment or "").split())
        key = text.lower()
        if len(key) < 3 or key in seen:
            continue
        seen.add(key)
        unique.append(text)
    if len(unique) > SAMPLE_SIZE:
        step = len(unique) / SAMPLE_SIZE
        unique = [unique[int(i * step)] for i in range(SAMPLE_SIZE)]
    return [c if len(c) <= SAMPLE_CHARS else c[:SAMPLE_CHARS].rsplit(" ", 1)[0] + "..." for c in unique]


def _sample_prompt(sample: list[str]) -> str:
    comments = "\n".join(f"{i}. {c}" for i, c in enumerate(sample, start=1))
    return f"""You are an expert product analyst and domain specialist.

Your task is to analyze the following customer comments and do TWO things:
1) Identify the industry or service domain the feedback belongs to.
2) Define the set of PRODUCT / SERVICE AREAS customers talk about, so that every
   comment can later be filed under one or more of them.

CRITICAL: Derive areas from the actual comments, don't invent generic categories.

WHAT AN AREA IS:
- A concrete part of the product or service experience: a feature, a workflow,
  a touchpoint or an operational aspect (e.g. "Receipt Scanning", "Delivery Time",
  "Refunds", "Mobile App", "Customer Support", "Pricing & Fees").
- NOT a type of comment. Never create areas like "Feature Requests", "Bugs",
  "Bugs & Stability", "Complaints", "Suggestions", "Praise", "Questions",
  "General Feedback", "Other", "User Experience" or "Overall Experience" - a bug
  report or feature request belongs to the area it is about.

INSTRUCTIONS:
Step 1: Read all comments and note what each one is about.
Step 2: Group recurring topics; use the words customers use (e.g. "the screener",
        "screener tool", "stock screener" -> "Stock Screener").
Step 3: Make the areas mutually exclusive - two areas must not cover the same thing.
Step 4: Together the areas should cover at least 90% of the comments; keep a
        smaller area if it is clearly distinct and recurring (even ~3% of comments).
Step 5: Write a one-line description of what each area covers, so a reviewer could
        file an ambiguous comment correctly.
Step 6: List up to 5 keywords per area: words or short phrases customers use for it.

NAMING RULES:
- 1-4 words, noun phrases, specific to this product/domain
- Use the terminology that appears IN the comments
- Merge synonyms; don't split one area into near-duplicates

Generate 8-14 areas depending on the variety of topics.

Customer comments:
{comments}

Return ONLY valid JSON in the following format:

{{
  "identified_domain": "industry_or_service_domain",
  "aspects": [
    {{"name": "Area name", "description": "what comments about this area discuss", "keywords": ["word", "phrase"]}}
  ]
}}
"""


def _discover_by_sample(comments: list[str], context: UsageContext) -> DiscoveryResult:
    sample = sample_comments(comments)
    prompt = _sample_prompt(sample)
    problem = ""
    for attempt, budget in enumerate(TOKEN_BUDGETS, start=1):
        try:
            result = complete(prompt, context=context, max_tokens=budget, json_mode=True)
        except LlmEmptyResponse:
            logger.warning("Discovery attempt %d returned no text (max_tokens=%d)", attempt, budget)
            problem = "the model returned no text"
            continue
        answer = parse_json_object(result.text)
        if answer is None:
            logger.warning("Discovery attempt %d returned unreadable JSON", attempt)
            problem = "the model's answer was not valid JSON"
            continue
        features = _answer_features(answer)
        if features:
            if len(features) < 6:
                logger.info("Discovery found only %d features", len(features))
            return DiscoveryResult(
                domain=_domain(answer), features=features, method="sample",
                stats={"sample_size": len(sample), "total_comments": len(comments)},
            )
        logger.warning("Discovery attempt %d returned no usable features", attempt)
        problem = "the model returned no usable features"
    raise DiscoveryFailed(f"Could not discover features: {problem}")


# --- Cluster method ------------------------------------------------------------------------------


def _llm_json(system: str, user: str, context: UsageContext) -> dict[str, Any]:
    result = complete(
        [{"role": "system", "content": system}, {"role": "user", "content": user}],
        context=context,
        max_tokens=CLUSTER_MAX_TOKENS,
        json_mode=True,
        reasoning_effort="low",
    )
    answer = parse_json_object(result.text)
    if answer is None:
        raise DiscoveryFailed("Could not discover features: the model's answer was not valid JSON")
    return answer


def _pick(items: list[str], k: int, rng: random.Random) -> list[str]:
    return items if len(items) <= k else rng.sample(items, k)


def _reduce(vectors: list[list[float]]):
    import numpy as np
    import umap

    settings = get_settings()
    matrix = np.asarray(vectors, dtype="float32")
    n = len(matrix)
    reducer = umap.UMAP(
        n_neighbors=max(2, min(settings.discovery_umap_neighbors, n - 1)),
        n_components=max(2, min(settings.discovery_umap_components, n - 2)),
        min_dist=0.0,
        metric="cosine",
        random_state=42,
    )
    return reducer.fit_transform(matrix)


def _cluster(reduced) -> list[int]:
    import hdbscan

    clusterer = hdbscan.HDBSCAN(
        min_cluster_size=max(2, get_settings().discovery_min_cluster_size), min_samples=1, metric="euclidean"
    )
    return [int(label) for label in clusterer.fit_predict(reduced)]


def _label_cluster(sample: list[str], context: UsageContext) -> FeatureDraft | None:
    system = (
        "You label a cluster of similar customer-feedback comments with ONE aspect category "
        "(the feature/area/topic they share).\n"
        "Rules: use the customers' own terminology; 2-4 word noun phrase; specific, not generic "
        "(avoid 'Experience', 'Quality', 'Service', 'Feature Requests', 'Bugs'). "
        'Respond as JSON: {"name": "<aspect>", "description": "<one line>", "keywords": ["<up to 5 customer words>"]}.'
    )
    user = "Comments in this cluster:\n" + "\n".join(f"- {c}" for c in sample)
    try:
        features = clean_features([_llm_json(system, user, context)], limit=1)
    except AppError:
        logger.exception("Failed to label a cluster; skipping it")
        return None
    return features[0] if features else None


def _mine_outliers(outliers: list[str], context: UsageContext) -> list[FeatureDraft]:
    system = (
        "These customer comments did not fit the main themes. Identify any additional distinct "
        "aspect categories they describe (the rare/niche topics). Use customer terminology; 2-4 word "
        "noun phrases; skip generic categories. "
        'Respond as JSON: {"aspects": [{"name": "...", "description": "...", "keywords": ["..."]}]}.'
    )
    user = "Unmatched comments:\n" + "\n".join(f"- {c}" for c in outliers)
    try:
        return _answer_features(_llm_json(system, user, context))
    except AppError:
        logger.exception("Failed to mine outlier comments")
        return []


def _refine(candidates: list[FeatureDraft], context: UsageContext) -> tuple[str | None, list[FeatureDraft]]:
    """Merge near-duplicate candidates, drop generic ones, cap, and name the domain. The merged
    names keep the description and keywords of the candidate they came from."""
    max_features = get_settings().discovery_max_features
    system = (
        "You finalize an aspect taxonomy for customer feedback. Given candidate aspects (some "
        "overlapping or redundant), merge near-duplicates into one, drop overly generic ones, and "
        f"return the {max_features} most useful distinct aspects, most important first. Also "
        "identify the overall domain. Keep customer terminology, 2-4 word names. "
        'Respond as JSON: {"identified_domain": "...", "aspects": ["...", ...]}.'
    )
    listing = "\n".join(f"- {c.name}: {c.description}" for c in candidates)
    answer = _llm_json(system, "Candidate aspects:\n" + listing, context)
    by_name = {c.name.lower(): c for c in candidates}
    names = _answer_features(answer, limit=max_features) or clean_features(
        [c.name for c in candidates], limit=max_features
    )
    features = []
    for f in names:
        source = by_name.get(f.name.lower())
        features.append(
            FeatureDraft(
                name=f.name,
                description=f.description or (source.description if source else ""),
                keywords=f.keywords or (source.keywords if source else ()),
            )
        )
    return _domain(answer), features


def _induce_directly(comments: list[str], context: UsageContext) -> tuple[str | None, list[FeatureDraft]]:
    max_features = get_settings().discovery_max_features
    system = (
        "Identify the domain and the recurring aspect categories in these customer comments. "
        "Extract aspects from what users actually discuss (their terminology), 2-4 word noun phrases, "
        f"specific not generic, at most {max_features}. "
        'Respond as JSON: {"identified_domain": "...", "aspects": '
        '[{"name": "...", "description": "<one line>", "keywords": ["..."]}]}.'
    )
    answer = _llm_json(system, "Comments:\n" + "\n".join(f"- {c}" for c in comments), context)
    features = _answer_features(answer, limit=max_features)
    if not features:
        raise DiscoveryFailed("Could not discover features: the model returned no usable features")
    return _domain(answer), features


def _discover_by_clusters(comments: list[str], context: UsageContext) -> DiscoveryResult:
    work = [c for c in comments if c and c.strip()]
    stats = {"total_comments": len(comments)}
    if len(work) < get_settings().discovery_min_for_cluster:
        domain, features = _induce_directly(work, context)
        return DiscoveryResult(domain, features, "direct", {**stats, "clusters": 0, "outliers": 0})

    labels = _cluster(_reduce(embed(work, context=context)))
    groups: dict[int, list[int]] = defaultdict(list)
    for index, label in enumerate(labels):
        groups[label].append(index)

    rng = random.Random(42)
    candidates: list[FeatureDraft] = []
    for label, members in sorted(groups.items()):
        if label == -1:
            continue
        feature = _label_cluster(_pick([work[i] for i in members], LABEL_SAMPLE, rng), context)
        if feature:
            candidates.append(feature)
    outliers = groups.get(-1, [])
    if len(outliers) >= OUTLIER_MIN:
        candidates.extend(_mine_outliers(_pick([work[i] for i in outliers], LABEL_SAMPLE * 2, rng), context))
    stats.update({"clusters": len([k for k in groups if k != -1]), "outliers": len(outliers)})

    if not candidates:
        logger.warning("Clustering produced no named features; asking the model directly")
        domain, features = _induce_directly(work, context)
        return DiscoveryResult(domain, features, "direct", stats)

    domain, features = _refine(candidates, context)
    logger.info("Cluster discovery found %d features", len(features), extra=stats)
    return DiscoveryResult(domain, features, "cluster", stats)


def discover_features(comments: list[str], *, context: UsageContext) -> DiscoveryResult:
    """Features in ``comments`` by the configured ``DISCOVERY_METHOD``; ``DiscoveryFailed`` (502)
    when the model gives nothing usable, ``LlmError`` when Azure fails."""
    if not any(c and c.strip() for c in comments):
        raise DiscoveryFailed("Could not discover features: the dataset has no feedback text")
    if get_settings().discovery_method == "cluster":
        return _discover_by_clusters(comments, context)
    return _discover_by_sample(comments, context)
