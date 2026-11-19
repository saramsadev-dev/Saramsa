"""Azure OpenAI SDK clients, created once per process from settings.

The SDK's own retries are disabled (``max_retries=0``): 429s are handled by
``rate_limit`` and outages by ``circuit_breaker``, and stacking the SDK's
retries on top would multiply waits.
"""

from __future__ import annotations

import threading

import httpx
from openai import AzureOpenAI

from app.core.config import Settings, get_settings
from app.infrastructure.llm.errors import LlmNotConfigured

_DEFAULT_TIMEOUT_S = 60.0

_lock = threading.Lock()
_client: AzureOpenAI | None = None
_embedding_client: AzureOpenAI | None = None


def create_client(
    settings: Settings,
    *,
    endpoint: str | None = None,
    api_key: str | None = None,
    http_client: httpx.Client | None = None,
) -> AzureOpenAI:
    endpoint = endpoint or settings.azure_openai_endpoint
    api_key = api_key or settings.azure_openai_api_key
    missing = [name for name, value in (("AZURE_OPENAI_ENDPOINT", endpoint), ("AZURE_OPENAI_API_KEY", api_key)) if not value]
    if missing:
        raise LlmNotConfigured(f"Azure OpenAI is not configured; set {', '.join(missing)}")
    return AzureOpenAI(
        azure_endpoint=endpoint,
        api_key=api_key,
        api_version=settings.azure_openai_api_version,
        timeout=_DEFAULT_TIMEOUT_S,
        max_retries=0,
        http_client=http_client,
    )


def get_client() -> AzureOpenAI:
    """The process-wide chat client."""
    global _client
    if _client is None:
        with _lock:
            if _client is None:
                _client = create_client(get_settings())
    return _client


def get_embedding_client() -> AzureOpenAI:
    """The embeddings client: a separate resource if one is configured, else the chat client."""
    global _embedding_client
    settings = get_settings()
    if not settings.azure_openai_embedding_endpoint:
        return get_client()
    if _embedding_client is None:
        with _lock:
            if _embedding_client is None:
                _embedding_client = create_client(
                    settings,
                    endpoint=settings.azure_openai_embedding_endpoint,
                    api_key=settings.azure_openai_embedding_api_key or settings.azure_openai_api_key,
                )
    return _embedding_client
