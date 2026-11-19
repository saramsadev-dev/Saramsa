"""Default prompt templates, one per overridable prompt key. Templates are code; overrides live in the database."""

from app.features.prompts.templates.classification import CLASSIFICATION
from app.features.prompts.templates.narration import NARRATION
from app.features.prompts.templates.sentiment import SENTIMENT, SENTIMENT_CONFIDENCE
from app.features.prompts.templates.work_items import CLARIFICATION, WORK_ITEMS

DEFAULT_PROMPTS: dict[str, str] = {
    "sentiment": SENTIMENT,
    "sentiment_confidence": SENTIMENT_CONFIDENCE,
    "work_items": WORK_ITEMS,
    "narration": NARRATION,
    "clarification": CLARIFICATION,
    "classification": CLASSIFICATION,
}
