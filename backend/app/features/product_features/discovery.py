"""Finding a project's product features in its feedback with the model.

Two methods, chosen by ``DISCOVERY_METHOD``:

- ``cluster`` (default): every comment is embedded, reduced with UMAP and clustered with
  HDBSCAN; then ONE model call sees every cluster (its size and a few example comments) plus a
  sample of the outliers, and returns the final feature list: clusters about the same feature
  merged, small distinct topics kept. Below ``DISCOVERY_MIN_FOR_CLUSTER`` comments, or when no
  cluster forms, it asks the model directly (``direct``). Embeddings and the model are API calls;
  UMAP/HDBSCAN are local math.
- ``sample``: one call over a deterministic, de-duplicated, evenly spread sample of up to 300
  comments (each cut to 300 characters). An empty or unreadable answer is retried once.

There is no cap on the number of features, so rare topics are kept. Features are named in the
customers' own words, exactly as the model wrote them (only odd Unicode hyphens are normalised),
never comment-type buckets such as "Feature Requests".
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
SAMPLE_ATTEMPTS = 2
#: Cluster method: example comments shown per cluster and outliers shown, each cut to EXAMPLE_CHARS.
GROUP_EXAMPLES = 5
OUTLIER_EXAMPLES = 20
EXAMPLE_CHARS = 200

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


def clean_features(raw: Any) -> list[FeatureDraft]:
    """Usable features from ``[{"name", "description", "keywords"}]`` or plain names: generic and
    case-duplicate names dropped."""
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
    return out


def _answer_features(answer: dict[str, Any]) -> list[FeatureDraft]:
    raw = answer.get("aspects")
    if raw is None:
        raw = answer.get("suggested_aspects")
    return clean_features(raw)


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

Generate one area for every distinct topic customers discuss, however many that is; keep small
topics as their own areas.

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
    for attempt in range(1, SAMPLE_ATTEMPTS + 1):
        try:
            result = complete(prompt, context=context, json_mode=True)
        except LlmEmptyResponse:
            logger.warning("Discovery attempt %d returned no text", attempt)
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
        json_mode=True,
        reasoning_effort="low",
    )
    answer = parse_json_object(result.text)
    if answer is None:
        raise DiscoveryFailed("Could not discover features: the model's answer was not valid JSON")
    return answer


def _pick(items: list[int], k: int, rng: random.Random) -> list[int]:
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


NAMING_SYSTEM = (
    "You build the feature/aspect list for a product-feedback analysis. The customer comments "
    "were grouped by meaning; you get every group with its size and a few example comments, plus "
    "some comments that fitted no group.\n"
    "Return the final list of product features/areas customers talk about:\n"
    "- Merge groups that are about the same feature into one aspect.\n"
    "- Keep a small group as its own aspect when its topic is distinct from the others: rare "
    "topics matter.\n"
    "- Use the outliers only to add topics no group covers.\n"
    "- Skip groups with no product topic (greetings, thanks, gibberish).\n"
    "- No fixed number of aspects: as many as there are distinct features.\n"
    "- Names: 1-4 word noun phrases in the customers' terminology; specific, not generic "
    "(avoid 'Experience', 'Quality', 'Service', 'Feature Requests', 'Bugs').\n"
    'Respond as JSON: {"identified_domain": "...", "aspects": [{"name": "...", '
    '"description": "<one line: what comments about it discuss>", '
    '"keywords": ["<up to 5 customer words>"]}]}'
)


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= EXAMPLE_CHARS else text[:EXAMPLE_CHARS].rsplit(" ", 1)[0] + "..."


def groups_prompt(comments: list[str], labels: list[int]) -> str:
    """Every cluster, largest first, with its size and up to ``GROUP_EXAMPLES`` example comments,
    then up to ``OUTLIER_EXAMPLES`` of the comments that fitted no cluster (label -1)."""
    groups: dict[int, list[int]] = defaultdict(list)
    for index, label in enumerate(labels):
        groups[label].append(index)
    rng = random.Random(42)
    parts = []
    clusters = sorted((members for label, members in groups.items() if label != -1), key=len, reverse=True)
    for number, members in enumerate(clusters, start=1):
        lines = "\n".join(f"  - {_short(comments[i])}" for i in _pick(members, GROUP_EXAMPLES, rng))
        parts.append(f"Group {number} ({len(members)} comments):\n{lines}")
    outliers = groups.get(-1, [])
    if outliers:
        shown = _pick(outliers, OUTLIER_EXAMPLES, rng)
        lines = "\n".join(f"  - {_short(comments[i])}" for i in shown)
        parts.append(f"Outliers ({len(outliers)} comments fitted no group; {len(shown)} shown):\n{lines}")
    return "\n\n".join(parts)


def _induce_directly(comments: list[str], context: UsageContext) -> tuple[str | None, list[FeatureDraft]]:
    system = (
        "Identify the domain and the recurring aspect categories in these customer comments. "
        "Extract aspects from what users actually discuss (their terminology), 2-4 word noun phrases, "
        "specific not generic, one per distinct topic. "
        'Respond as JSON: {"identified_domain": "...", "aspects": '
        '[{"name": "...", "description": "<one line>", "keywords": ["..."]}]}.'
    )
    answer = _llm_json(system, "Comments:\n" + "\n".join(f"- {c}" for c in comments), context)
    features = _answer_features(answer)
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
    clusters = len({label for label in labels if label != -1})
    stats.update({"clusters": clusters, "outliers": labels.count(-1)})
    if not clusters:
        logger.warning("Clustering found no groups; asking the model directly")
        domain, features = _induce_directly(work, context)
        return DiscoveryResult(domain, features, "direct", stats)

    answer = _llm_json(NAMING_SYSTEM, groups_prompt(work, labels), context)
    features = _answer_features(answer)
    if not features:
        raise DiscoveryFailed("Could not discover features: the model returned no usable features")
    logger.info("Cluster discovery found %d features", len(features), extra=stats)
    return DiscoveryResult(_domain(answer), features, "cluster", stats)


def discover_features(comments: list[str], *, context: UsageContext) -> DiscoveryResult:
    """Features in ``comments`` by the configured ``DISCOVERY_METHOD``; ``DiscoveryFailed`` (502)
    when the model gives nothing usable, ``LlmError`` when Azure fails."""
    if not any(c and c.strip() for c in comments):
        raise DiscoveryFailed("Could not discover features: the dataset has no feedback text")
    if get_settings().discovery_method == "cluster":
        return _discover_by_clusters(comments, context)
    return _discover_by_sample(comments, context)
