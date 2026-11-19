"""English-only gate: the analysis is English-trained and produces nonsense on other languages,
so non-English feedback is refused when it comes in."""

from __future__ import annotations

import logging
from collections.abc import Iterable

from langdetect import DetectorFactory, LangDetectException, detect_langs

from app.core.errors import AppError

logger = logging.getLogger(__name__)

DetectorFactory.seed = 0  # langdetect is random by default; the same text must get the same verdict

ALLOWED = "en"
MIN_SAMPLE_CHARS = 20
MIN_CONFIDENCE = 0.85
ENGLISH_ENOUGH = 0.30
SAMPLE_CHARS = 4000

_NAMES = {
    "ta": "Tamil", "hi": "Hindi", "te": "Telugu", "ml": "Malayalam", "kn": "Kannada", "bn": "Bengali",
    "gu": "Gujarati", "mr": "Marathi", "pa": "Punjabi", "ur": "Urdu", "zh-cn": "Chinese", "zh-tw": "Chinese",
    "ja": "Japanese", "ko": "Korean", "ar": "Arabic", "fa": "Persian", "ru": "Russian", "de": "German",
    "fr": "French", "es": "Spanish", "pt": "Portuguese", "it": "Italian", "nl": "Dutch", "tr": "Turkish",
    "th": "Thai", "vi": "Vietnamese", "id": "Indonesian",
}


class UnsupportedLanguage(AppError):
    status_code, code, default_message = 422, "unsupported_language", "Only English feedback is supported"


def _sample(texts: Iterable[str]) -> str:
    parts: list[str] = []
    total = 0
    for text in texts:
        text = (text or "").strip()
        if not text:
            continue
        parts.append(text)
        total += len(text)
        if total >= SAMPLE_CHARS:
            break
    return " ".join(parts)


def require_english(texts: Iterable[str]) -> None:
    """Raise ``UnsupportedLanguage`` when a sample of ``texts`` is confidently not English.

    Short samples pass unchecked (short English snippets often misdetect), and so does anything
    where English is a plausible reading.
    """
    sample = _sample(texts)
    if len(sample) < MIN_SAMPLE_CHARS:
        return
    try:
        candidates = detect_langs(sample)
    except LangDetectException as exc:
        logger.warning("Language detection failed on a %d-char sample (%s); letting it through", len(sample), exc)
        return
    if not candidates or any(c.lang == ALLOWED and c.prob >= ENGLISH_ENOUGH for c in candidates):
        return
    top = candidates[0]
    if top.prob >= MIN_CONFIDENCE:
        name = _NAMES.get(top.lang, top.lang.upper())
        raise UnsupportedLanguage(
            f"Only English feedback is supported. Detected: {name} ({top.lang})",
            details={"language": top.lang},
        )
