"""Narration: one model call that writes the run's insights and a description plus themes per
feature, from the aggregates and a few sample comments.

The ``narration`` template (admins may override it) gets the JSON input in place of
``{narration_input}``. The answer is validated against the input: features the input didn't
have are dropped. gpt-5-mini sometimes returns empty or incomplete JSON, so a bad answer is
retried with a larger token budget (``NARRATION_MAX_ATTEMPTS``, ``NARRATION_RETRY_TOKEN_STEP``).
Work-item candidates are the work-items slice's business; analysis sends none.
"""

from __future__ import annotations

import json
import logging
from typing import Any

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


class NarrationFailed(AppError):
    status_code, code, default_message = 502, "narration_failed", "Could not write the analysis summary"


def build_input(results: dict[str, Any], evidence: list[dict[str, Any]]) -> dict[str, Any]:
    """The narration input: overall shares, per-feature metrics and keywords, the most confident
    evidence and up to three sample comments per feature (negative first)."""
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
        for sentiment in ("negative", "positive", "neutral"):
            for sample in feature["sample_comments"][sentiment]:
                if len(picked) < MAX_SAMPLES_PER_FEATURE:
                    picked.append(sample["text"][:SAMPLE_CHARS])
        if picked:
            samples[feature["key"]] = picked
    ranked = sorted(evidence, key=lambda e: _CONFIDENCE_SCORE.get(e.get("confidence", ""), 0.0), reverse=True)
    return {
        "overall": results["overall"],
        "features": features,
        "evidence": [
            {**e, "text": e["text"][:SAMPLE_CHARS], "confidence": _CONFIDENCE_SCORE.get(e.get("confidence", ""), 0.0)}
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


def validate(content: str, allowed_keys: set[str]) -> tuple[dict[str, Any] | None, str]:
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
    }, ""


def narrate(template: str, results: dict[str, Any], evidence: list[dict[str, Any]], *, context: UsageContext) -> dict[str, Any]:
    """Call the model (retrying bad answers) and return the validated narration.
    Raises ``NarrationFailed`` after the last attempt."""
    settings = get_settings()
    narration_input = build_input(results, evidence)
    prompt = template.replace("{narration_input}", json.dumps(narration_input, ensure_ascii=True))
    allowed = {f["key"] for f in results["features"]}
    problem = "no attempt made"
    for attempt in range(settings.narration_max_attempts):
        max_tokens = settings.narration_max_tokens + attempt * settings.narration_retry_token_step
        try:
            result = complete(prompt, context=context, max_tokens=max_tokens, json_mode=True)
        except LlmError as exc:
            problem = exc.message
            logger.warning("Narration attempt %d failed: %s", attempt + 1, problem)
            continue
        narration, problem = validate(result.text, allowed)
        if narration is not None:
            return narration
        logger.warning("Narration attempt %d returned an unusable answer: %s", attempt + 1, problem)
    raise NarrationFailed(f"Narration failed after {settings.narration_max_attempts} attempts: {problem}")


def apply(results: dict[str, Any], narration: dict[str, Any]) -> None:
    """Put the narration into the results: insights, and each feature's description and themes
    (the statistical keywords stay where the model gave no themes)."""
    results["insights"] = narration["insights"]
    for feature in results["features"]:
        narrated = narration["features"].get(feature["key"])
        if not narrated:
            continue
        if narrated["description"]:
            feature["description"] = narrated["description"]
        if narrated["keywords"]:
            feature["keywords"] = narrated["keywords"]
