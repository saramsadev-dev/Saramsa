"""Narration: one model call that writes the run's insights and a description plus themes per
feature, from the aggregates and a few sample comments.

The ``narration`` template (admins may override it) gets the JSON input in place of
``{narration_input}``. The answer is validated against the input: features the input didn't
have are dropped. The model sometimes returns empty or incomplete JSON, so a bad answer is
retried with a larger token budget (``NARRATION_MAX_ATTEMPTS``, ``NARRATION_RETRY_TOKEN_STEP``).
Sample comments and evidence carry each comment's context attributes as a bracket prefix
(``[Plan: Pro | Platform: iOS]``), as legacy's enriched comments did, so the summary can say who
is complaining. Work-item candidates are the work-items slice's business; analysis sends none.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from app.features.analysis.patterns import INSTRUCTIONS, sources_for_patterns, validate_support, verified_patterns
from app.core.config import get_settings
from app.core.errors import AppError
from app.infrastructure.llm import LlmError, UsageContext, complete

logger = logging.getLogger(__name__)

TASK_TYPE = "analysis_narration"
MAX_INSIGHTS = 5
MAX_FEATURE_KEYWORDS = 5
MAX_SAMPLES_PER_FEATURE = 3
MAX_EVIDENCE = 30
SAMPLE_CHARS = 200
_CONFIDENCE_SCORE = {"high": 0.9, "medium": 0.6, "low": 0.3}


#: Display labels for common context columns (attribute keys are lower_snake column names).
_LABELS = {
    "feature area": "Feature",
    "subscription type": "Plan",
    "subscription": "Plan",
    "user type": "Persona",
    "customer type": "Persona",
    "user sentiment": "User-labeled sentiment",
    "sentiment": "User-labeled sentiment",
    "stars": "Rating",
}


def _label(key: str) -> str:
    words = " ".join(key.replace("_", " ").replace("-", " ").split())
    return _LABELS.get(words.lower(), words[:1].upper() + words[1:])


def compose_text(text: str, attributes: dict[str, Any] | None) -> str:
    """The comment as the model sees it: context attributes in a bracket line, then the text."""
    parts = [
        f"{_label(key)}: {' '.join(str(value).split())}"
        for key, value in (attributes or {}).items()
        if value is not None and str(value).strip()
    ]
    return f"[{' | '.join(parts)}]\n{text}" if parts else text


class NarrationFailed(AppError):
    status_code, code, default_message = 502, "narration_failed", "Could not write the analysis summary"


def build_input(
    results: dict[str, Any], evidence: list[dict[str, Any]], attributes: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    """The narration input: overall shares, per-feature metrics and keywords, the most confident
    evidence and up to three sample comments per feature (negative first). ``attributes`` maps a
    feedback item id (str) to its context attributes; evidence entries carry theirs."""
    features = []
    samples: dict[str, list[str]] = {}
    for feature in results["features"]:
        shares = feature["sentiment"]
        features.append({
            "aspect_key": feature["key"],
            "name": feature["name"],
            "metrics": {
                "comment_count": feature["comment_count"],
                "neg_pct": shares["negative"] / 100,
                "pos_pct": shares["positive"] / 100,
            },
            "keywords": feature["keywords"][:MAX_FEATURE_KEYWORDS],
        })
        picked: list[str] = []
        for sentiment in ("negative", "mixed", "positive", "neutral", "none"):
            for sample in feature["sample_comments"].get(sentiment, []):
                if len(picked) < MAX_SAMPLES_PER_FEATURE:
                    picked.append(
                        compose_text(sample["text"][:SAMPLE_CHARS], attributes.get(str(sample["feedback_item_id"])))
                    )
        if picked:
            samples[feature["key"]] = picked
    ranked = sorted(evidence, key=lambda e: _CONFIDENCE_SCORE.get(e.get("confidence", ""), 0.0), reverse=True)
    return {
        "overall": results["overall"],
        "features": features,
        "evidence": [
            {
                "aspect_key": e["aspect_key"],
                "sentiment": e["sentiment"],
                "text": compose_text(e["text"][:SAMPLE_CHARS], e.get("attributes")),
                "confidence": _CONFIDENCE_SCORE.get(e.get("confidence", ""), 0.0),
            }
            for e in ranked[:MAX_EVIDENCE]
        ],
        "work_item_candidates": [],
        "comment_samples": samples,
    }


def _clean_keywords(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for value in raw:
        if isinstance(value, str) and value.strip() and value.strip().lower() not in seen:
            seen.add(value.strip().lower())
            out.append(value.strip())
    return out[:MAX_FEATURE_KEYWORDS]


def validate(content: str, allowed_keys: set[str], *, sources=None, names=None) -> tuple[dict[str, Any] | None, str]:
    """``({"insights": [...], "features": {key: {"description", "keywords"}}}, "")`` or ``(None, reason)``."""
    try:
        data = json.loads(content)
    except ValueError as exc:
        return None, f"invalid JSON ({exc})"
    if not isinstance(data, dict):
        return None, "the answer is not a JSON object"
    insights, features = data.get("insights"), data.get("features")
    if not isinstance(insights, list) or not isinstance(features, list):
        return None, "insights and features must be lists"
    narrated: dict[str, dict[str, Any]] = {}
    unknown = []
    for entry in features:
        if not isinstance(entry, dict):
            continue
        key = str(entry.get("aspect_key") or "").strip().lower()
        if key in allowed_keys:
            narrated[key] = {
                "description": str(entry.get("description") or "").strip(),
                "keywords": _clean_keywords(entry.get("keywords")),
            }
        elif key:
            unknown.append(key)
    if unknown and not narrated:
        return None, f"only unknown features {unknown}"
    return {
        "insights": [str(i).strip() for i in insights if str(i).strip()][:MAX_INSIGHTS],
        "features": narrated,
        "recurring_patterns": verified_patterns(data.get("recurring_patterns"), sources or {}, names or {}),
    }, ""


def narrate(
    template: str,
    results: dict[str, Any],
    evidence: list[dict[str, Any]],
    attributes: dict[str, dict[str, Any]],
    *,
    context: UsageContext,
) -> dict[str, Any]:
    """Call the model (retrying bad answers) and return the validated narration.
    Raises ``NarrationFailed`` after the last attempt."""
    settings = get_settings()
    narration_input = build_input(results, evidence, attributes)
    prompt = template.replace("{narration_input}", json.dumps(narration_input, ensure_ascii=True))
    sources = sources_for_patterns(results["features"])
    names = {f["key"]: f["name"] for f in results["features"]}
    messages = [{"role": "system", "content": prompt}]
    if sources:
        public_sources = {ref: {k: source[k] for k in ("feature", "sentiment", "text")}
                          for ref, source in sources.items()}
        messages[0]["content"] += INSTRUCTIONS
        messages.append({"role": "user", "content": json.dumps(public_sources, ensure_ascii=False)})
    allowed = set(names)
    problem = "no attempt made"
    for attempt in range(settings.narration_max_attempts):
        try:
            result = complete(messages, context=context, json_mode=True)
        except LlmError as exc:
            problem = exc.message
            logger.warning("Narration attempt %d failed: %s", attempt + 1, problem)
            continue
        narration, problem = validate(result.text, allowed, sources=sources, names=names)
        if narration is not None:
            texts = {source["id"]: source["text"] for source in sources.values()}
            narration["recurring_patterns"] = validate_support(narration["recurring_patterns"], texts, context=context)
            return narration
        logger.warning("Narration attempt %d returned an unusable answer: %s", attempt + 1, problem)
    raise NarrationFailed(f"Narration failed after {settings.narration_max_attempts} attempts: {problem}")


def apply(results: dict[str, Any], narration: dict[str, Any]) -> None:
    """Put the narration into the results: insights, and each feature's description and themes
    (the statistical keywords stay where the model gave no themes)."""
    results["insights"] = narration["insights"]
    results["recurring_patterns"] = narration.get("recurring_patterns", [])
    for feature in results["features"]:
        narrated = narration["features"].get(feature["key"])
        if not narrated:
            continue
        if narrated["description"]:
            feature["description"] = narrated["description"]
        if narrated["keywords"]:
            feature["keywords"] = narrated["keywords"]
