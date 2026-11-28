"""Text embeddings through the Azure OpenAI embeddings deployment."""

from __future__ import annotations

import time
from typing import Any

from app.core.config import get_settings
from app.infrastructure.llm import fake
from app.infrastructure.llm.client import get_embedding_client
from app.infrastructure.llm.errors import CircuitOpenError, LlmError, error_type
from app.infrastructure.llm.guard import call_azure
from app.infrastructure.llm.usage import UsageContext, build_record, emit


def embed(texts: list[str], *, context: UsageContext) -> list[list[float]]:
    """One vector per input text, in input order.

    Inputs are sent in batches of at most ``embedding_batch_size`` texts and about
    ``EMBEDDING_BATCH_TOKENS`` tokens (the API caps the tokens of one request); each
    batch reports one usage record. Empty strings are sent as a single space (the
    API rejects them) so the output stays aligned with the input.
    ``embedding_dimensions`` truncates vectors where the deployment supports it.
    """
    if not texts:
        return []
    settings = get_settings()
    if settings.llm_provider == "fake":
        return _fake_embed(texts, context)
    client = get_embedding_client().with_options(timeout=settings.llm_request_timeout_seconds)
    vectors: list[list[float]] = []
    for batch in _batches([t if t and t.strip() else " " for t in texts], settings.embedding_batch_size):
        vectors.extend(_embed_batch(client, batch, context))
    return vectors


#: Token budget of one embeddings request, kept well under the API's ~300k cap.
EMBEDDING_BATCH_TOKENS = 200_000


def _batches(texts: list[str], max_items: int) -> list[list[str]]:
    """Consecutive batches of at most ``max_items`` texts and about ``EMBEDDING_BATCH_TOKENS``
    tokens, estimated at 4 characters per token."""
    batches: list[list[str]] = []
    current: list[str] = []
    tokens = 0
    for text in texts:
        estimate = len(text) // 4 + 1
        if current and (len(current) >= max_items or tokens + estimate > EMBEDDING_BATCH_TOKENS):
            batches.append(current)
            current, tokens = [], 0
        current.append(text)
        tokens += estimate
    if current:
        batches.append(current)
    return batches


def _embed_batch(client: Any, batch: list[str], context: UsageContext) -> list[list[float]]:
    settings = get_settings()
    deployment = settings.azure_openai_embedding_deployment
    kwargs: dict[str, Any] = {"model": deployment, "input": batch}
    if settings.embedding_dimensions:
        kwargs["dimensions"] = settings.embedding_dimensions

    started = time.perf_counter()
    try:
        try:
            response = call_azure(lambda: client.embeddings.create(**kwargs))
        except LlmError as exc:
            # Some deployments reject the dimensions parameter.
            if not ("dimensions" in kwargs and exc.upstream_status == 400 and "dimension" in str(exc).lower()):
                raise
            kwargs.pop("dimensions")
            response = call_azure(lambda: client.embeddings.create(**kwargs))
    except LlmError as exc:
        if not isinstance(exc, CircuitOpenError):
            emit(build_record(
                context=context, model=deployment, operation="embedding",
                latency_ms=(time.perf_counter() - started) * 1000, error=str(exc)[:2000], error_type=error_type(exc),
            ))
        raise

    input_tokens = int(getattr(response.usage, "prompt_tokens", 0) or 0)
    emit(build_record(
        context=context,
        model=response.model or deployment,
        operation="embedding",
        latency_ms=(time.perf_counter() - started) * 1000,
        input_tokens=input_tokens,
        total_tokens=int(getattr(response.usage, "total_tokens", 0) or input_tokens),
    ))
    return [item.embedding for item in sorted(response.data, key=lambda d: d.index)]


def _fake_embed(texts: list[str], context: UsageContext) -> list[list[float]]:
    """``LLM_PROVIDER=fake``: deterministic vectors, one usage record for the whole call."""
    started = time.perf_counter()
    vectors = [fake.embed_text(t) for t in texts]
    tokens = sum(fake.estimate_tokens(t) for t in texts)
    emit(build_record(
        context=context, model=fake.FAKE_EMBEDDING_MODEL, operation="embedding", provider=fake.FAKE_PROVIDER,
        latency_ms=(time.perf_counter() - started) * 1000, input_tokens=tokens, total_tokens=tokens,
    ))
    return vectors
