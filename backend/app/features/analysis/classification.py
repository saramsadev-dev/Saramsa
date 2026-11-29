"""Classifying one comment: which product features it is about and the sentiment about each.

One model call per comment (the chat deployment, JSON mode). The system prompt is the ``classification``
template (admins may override it); the user message lists the features and carries the comment
text only: context attributes (plan, platform...) are left out, as in legacy, where they were
noise for classification and only helped narration. Names the model returns that are not in the
list are dropped, so a comment can only ever carry known features.

The same call says whether the text is customer feedback at all (``is_feedback``): uploads carry
bot lines, auto-replies and bare "thanks" that would otherwise inflate every count. Sentiment
``none`` can't tell them apart, as real questions and feature requests have no opinion either.
"""

from __future__ import annotations

import json
import logging
import re
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from app.core.config import get_settings
from app.features.product_features import ProductFeature
from app.infrastructure.llm import CircuitOpenError, LlmError, UsageContext, complete

logger = logging.getLogger(__name__)

TASK_TYPE = "analysis_classification"
CONFIDENCES = ("high", "medium", "low")
#: Three or more double quotes in a row (straight or curly): the comment block's delimiter.
_DELIMITER = re.compile(r'["“”]{3,}')
#: A Markdown code fence around the JSON answer (JSON mode rarely adds one; when it does, the
#: answer is still the model's).
_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)

# Only exclude unmistakable, short system or acknowledgement messages without
# further review. In particular, an unfamiliar product feature is not noise.
_BARE_NOISE = re.compile(
    r"^(?:hi|hello|hey|thanks|thank you|thx|ty|ok|okay|lol|\+1|n/?a|none|no comment|test|[-_=*]+)[.!?\s]*$",
    re.IGNORECASE,
)
_SYSTEM_NOISE = re.compile(
    r"^(?:.{1,80}\s+(?:joined|left) the (?:channel|conversation)|"
    r"(?:we(?:'ve| have) received your (?:ticket|request|message))(?:\s+and\s+.{1,160})?|"
    r"(?:automatic reply|out of office)(?:\s*[:.\-].{0,160})?)[.!?\s]*$",
    re.IGNORECASE,
)


def clearly_not_feedback(text: str) -> bool:
    """Recognize a narrow set of unambiguous noise; default to retaining text."""
    value = ' '.join(text.split())
    return bool(_BARE_NOISE.fullmatch(value) or _SYSTEM_NOISE.fullmatch(value))

def _norm(value: Any) -> str:
    return " ".join(str(value).lower().split())


def normalize_sentiment(value: Any) -> str:
    """Normalize positive, negative, neutral, or mixed; unreadable values become none."""
    v = str(value or "").lower().strip()
    for sentiment in ("positive", "negative", "neutral", "mixed"):
        if v.startswith(sentiment[:3]):
            return sentiment
    return "none"


def parse_is_feedback(value: Any) -> bool:
    """Only an explicit "no" marks a comment as not feedback. Anything missing or unreadable counts
    as feedback, so a malformed answer can never hide a real comment from the results."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() not in ("false", "no")
    return True


@dataclass(frozen=True)
class Classification:
    sentiment: str
    feature_keys: tuple[str, ...]
    feature_sentiments: dict[str, str]
    feature_confidences: dict[str, str]
    rationale: str | None = None
    #: False for text that isn't customer feedback at all (bot/system lines, auto-replies, agent
    #: text, bare thanks or "+1"). Kept as data, left out of every count.
    is_feedback: bool = True


@dataclass(frozen=True)
class WorkItem:
    """One comment to classify: its place in the dataset, its id and the text the model sees."""

    index: int
    item_id: uuid.UUID
    text: str


@dataclass
class Outcome:
    item: WorkItem
    classification: Classification | None = None
    error: str | None = None


@dataclass
class BatchOutcome:
    batch_index: int
    outcomes: list[Outcome] = field(default_factory=list)
    #: Azure OpenAI's circuit breaker is open: the batch stopped and the run should too.
    circuit_open: bool = False

    @property
    def failed(self) -> list[Outcome]:
        return [o for o in self.outcomes if o.classification is None]


def _transient(exc: LlmError) -> bool:
    status = exc.upstream_status
    return status is None or status == 408 or status >= 500


class Classifier:
    """Classifies comments against one taxonomy version. Thread-safe: holds no mutable state."""

    def __init__(self, system_prompt: str, features: Sequence[ProductFeature], context: UsageContext):
        settings = get_settings()
        self.max_features = settings.analysis_max_features_per_comment
        self.system = system_prompt.replace("{max_features}", str(self.max_features)) + (
            '\nOutput policy: use mixed for a comment or category containing both praise and criticism; '
            'use none only when no opinion is expressed. Assess each category independently. '
            'Do not force a match to an unrelated category.'
        )
        self.features = tuple(features)
        self.context = context
        self._lookup: dict[str, str] = {}
        for feature in self.features:
            self._lookup.setdefault(_norm(feature.name), feature.key)
            self._lookup.setdefault(_norm(feature.key), feature.key)
        # Names with their scope, as JSON so a description can't be mistaken for part of a name.
        self._feature_list = json.dumps(
            [{"name": f.name, "covers": f.description} if f.description else {"name": f.name} for f in self.features],
            ensure_ascii=False,
            indent=1,
        )

    def messages(self, text: str) -> list[dict[str, str]]:
        # The comment is data between triple quotes: one that contains a triple quote could close
        # the block early and pass the rest off as instructions, so those become single quotes.
        text = _DELIMITER.sub("'''", text)
        user = (
            f'Feature categories (answer with their "name" values):\n{self._feature_list}\n\n'
            f'Feedback comment:\n"""\n{text}\n"""\n\n'
            "Return JSON exactly in this shape:\n"
            '{"matched": [{"aspect": "<exact category name>", "confidence": "high|medium|low", '
            '"sentiment": "positive|negative|neutral|mixed|none"}], '
            '"overall_sentiment": "positive|negative|neutral|mixed|none", "is_feedback": true|false}\n'
            'Use mixed when the same subject has both praise and criticism; use none when no opinion is expressed. '
            'Judge each category only from the words about that category. Do not force an unrelated category.'
        )
        return [{"role": "system", "content": self.system}, {"role": "user", "content": user}]

    def parse(self, content: str) -> Classification:
        """Read the model's answer. Unreadable JSON counts as "about no feature, no opinion"."""
        try:
            data = json.loads(_FENCE.sub("", content.strip()))
        except ValueError:
            data = None
        if not isinstance(data, dict):
            logger.warning("Classification answer was not a JSON object; treating the comment as unmapped")
            data = {}
        overall = normalize_sentiment(data.get("overall_sentiment"))
        keys: list[str] = []
        sentiments: dict[str, str] = {}
        confidences: dict[str, str] = {}
        matched = data.get("matched")
        for entry in matched if isinstance(matched, list) else []:
            if not isinstance(entry, dict):
                continue
            key = self._lookup.get(_norm(entry.get("aspect", "")))
            if key is None or key in keys:
                continue
            keys.append(key)
            sentiments[key] = normalize_sentiment(entry.get("sentiment", overall))
            confidence = str(entry.get("confidence") or "").lower().strip()
            confidences[key] = confidence if confidence in CONFIDENCES else "medium"
            if len(keys) >= self.max_features:
                break
        rationale = str(data.get("rationale") or "").strip()[:500] or None
        return Classification(
            sentiment=overall,
            feature_keys=tuple(keys),
            feature_sentiments=sentiments,
            feature_confidences=confidences,
            rationale=rationale,
            is_feedback=parse_is_feedback(data.get("is_feedback")),
        )

    def classify(self, text: str) -> Classification:
        """One comment. Retries transient failures (timeouts, 5xx) with backoff; raises
        ``CircuitOpenError`` at once and ``LlmError`` when the comment can't be classified."""
        if not text.strip():
            return Classification("none", (), {}, {})
        settings = get_settings()
        attempts = settings.analysis_item_max_retries + 1
        for attempt in range(attempts):
            try:
                result = complete(
                    self.messages(text),
                    context=self.context,
                    json_mode=True,
                    reasoning_effort=settings.analysis_reasoning_effort or None,
                    timeout=settings.analysis_classify_timeout_seconds,
                )
            except CircuitOpenError:
                raise
            except LlmError as exc:
                if attempt + 1 < attempts and _transient(exc):
                    time.sleep(settings.analysis_retry_backoff_seconds * 2**attempt)
                    continue
                raise
            classified = self.parse(result.text)
            if classified.is_feedback or clearly_not_feedback(text):
                return classified
            # A false skip hides the text from every result and User story. Ask once
            # more for a classification in the context of customer feedback. When
            # the recheck fails, retain the original as feedback rather than hiding it.
            messages = self.messages(text)
            messages[0]['content'] += (
                '\nThis text may be customer feedback even if it does not match the available feature categories. '
                'Classify its actual sentiment and any genuinely relevant categories. When unsure, retain it as feedback.'
            )
            try:
                retry = complete(messages, context=self.context, json_mode=True,
                                 reasoning_effort=settings.analysis_reasoning_effort or None,
                                 timeout=settings.analysis_classify_timeout_seconds)
                rechecked = self.parse(retry.text)
                # An explicit opinion conflicts with a non-feedback verdict; keep it.
                if not rechecked.is_feedback and (classified.sentiment in ('positive', 'negative', 'mixed') or
                                                 rechecked.sentiment in ('positive', 'negative', 'mixed')):
                    return replace(rechecked if rechecked.sentiment in ('positive', 'negative', 'mixed') else classified,
                                   is_feedback=True)
                return rechecked
            except LlmError:
                logger.warning('Could not recheck a possible false non-feedback classification')
            return replace(classified, is_feedback=True)
        raise AssertionError("unreachable")

    def classify_batch(self, batch_index: int, items: Sequence[WorkItem]) -> BatchOutcome:
        """Classify a batch one comment at a time. A failed comment is recorded and the batch goes
        on; an open circuit breaker stops it (the remaining comments are left unclassified)."""
        outcome = BatchOutcome(batch_index)
        for item in items:
            try:
                outcome.outcomes.append(Outcome(item, classification=self.classify(item.text)))
            except CircuitOpenError as exc:
                outcome.circuit_open = True
                outcome.outcomes.append(Outcome(item, error=exc.message))
                break
            except LlmError as exc:
                logger.warning("Could not classify a comment: %s", exc.message, extra={"item_id": str(item.item_id)})
                outcome.outcomes.append(Outcome(item, error=exc.message))
        return outcome
