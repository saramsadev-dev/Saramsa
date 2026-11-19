"""PII masking through Azure AI Language (``PiiEntityRecognition`` on ``:analyze-text``).

Feedback text is redacted before it is stored, so names, emails and phone numbers never reach
the database or the analysis prompts. Only the feedback text is masked; attributes (plan,
platform...) are left as they are.

Off unless ``PII_MASKING_ENABLED``. The service takes at most 5 documents per request and
5,120 characters per document, so longer texts are sent in pieces and put back together.

Fail-open, as before the rebuild: when the service is unconfigured or a request fails, the
affected texts are stored unmasked (logged as a warning) so imports keep working. Each item
records whether its text was masked (``feedback_items.pii_masked``).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)

#: HTTP transport for the Language service; None uses the network. Tests put a scripted one here.
transport: httpx.BaseTransport | None = None

DOCUMENTS_PER_REQUEST = 5
MAX_DOCUMENT_CHARS = 5120


@dataclass(frozen=True)
class MaskedText:
    text: str
    masked: bool


def _pieces(text: str) -> list[str]:
    return [text[i : i + MAX_DOCUMENT_CHARS] for i in range(0, len(text), MAX_DOCUMENT_CHARS)] or [""]


def mask_texts(texts: list[str]) -> list[MaskedText]:
    """``texts`` redacted, in order. Unmasked (``masked=False``) when masking is off or fails."""
    settings = get_settings()
    unmasked = [MaskedText(t, False) for t in texts]
    if not texts or not settings.pii_masking_enabled:
        return unmasked
    endpoint = settings.pii_language_endpoint.strip().rstrip("/")
    key = settings.pii_language_key.strip()
    if not endpoint or not key:
        logger.warning("PII masking is enabled but PII_LANGUAGE_ENDPOINT/PII_LANGUAGE_KEY are not set; storing text unmasked")
        return unmasked

    # (text index, piece) for every piece of every text, sent 5 at a time.
    documents = [(i, piece) for i, text in enumerate(texts) for piece in _pieces(text)]
    redacted: list[str | None] = [None] * len(documents)
    url = f"{endpoint}/language/:analyze-text"
    with httpx.Client(transport=transport, timeout=settings.pii_masking_timeout_seconds) as client:
        for start in range(0, len(documents), DOCUMENTS_PER_REQUEST):
            batch = documents[start : start + DOCUMENTS_PER_REQUEST]
            body = {
                "kind": "PiiEntityRecognition",
                "parameters": {"modelVersion": "latest"},
                "analysisInput": {
                    "documents": [
                        {"id": str(start + j), "language": settings.pii_masking_language, "text": piece}
                        for j, (_, piece) in enumerate(batch)
                    ]
                },
            }
            try:
                response = client.post(
                    url,
                    params={"api-version": settings.pii_language_api_version},
                    headers={"Ocp-Apim-Subscription-Key": key},
                    json=body,
                )
                response.raise_for_status()
                results = (response.json().get("results") or {}).get("documents") or []
            except (httpx.HTTPError, ValueError) as exc:
                logger.warning("PII masking failed for %d piece(s); storing them unmasked: %s", len(batch), exc)
                continue
            for doc in results:
                try:
                    position = int(doc.get("id"))
                except (TypeError, ValueError):
                    continue
                if start <= position < start + len(batch) and isinstance(doc.get("redactedText"), str):
                    redacted[position] = doc["redactedText"]

    out: list[MaskedText] = []
    cursor = 0
    for i, text in enumerate(texts):
        count = len(_pieces(text))
        parts = redacted[cursor : cursor + count]
        cursor += count
        out.append(MaskedText("".join(parts), True) if all(p is not None for p in parts) else MaskedText(text, False))
    return out
