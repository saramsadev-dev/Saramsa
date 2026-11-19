"""Fixtures for the infrastructure adapters.

``fake_azure`` puts a real ``AzureOpenAI`` SDK client in front of an
``httpx.MockTransport``: our code and the SDK run for real, only the HTTP
exchange with Azure is scripted.
"""

from __future__ import annotations

import json
from collections import deque
from dataclasses import dataclass, field

import httpx
import pytest

from app.core.config import get_settings
from app.infrastructure.llm import client as llm_client
from app.infrastructure.llm import usage
from app.infrastructure.llm.circuit_breaker import get_azure_openai_breaker
from app.infrastructure.llm.rate_limit import gate


def chat_body(text: str = "hello", *, prompt_tokens: int = 1000, completion_tokens: int = 500,
              reasoning_tokens: int = 0, cached_tokens: int = 0, model: str = "gpt-5-mini") -> dict:
    return {
        "id": "chatcmpl-1",
        "object": "chat.completion",
        "created": 0,
        "model": model,
        "choices": [
            {"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}
        ],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
            "completion_tokens_details": {"reasoning_tokens": reasoning_tokens},
            "prompt_tokens_details": {"cached_tokens": cached_tokens},
        },
    }


def embedding_body(vectors: list[list[float]], *, prompt_tokens: int = 10,
                   model: str = "text-embedding-3-small") -> dict:
    return {
        "object": "list",
        "model": model,
        # Deliberately reversed: the adapter must restore input order by index.
        "data": [
            {"object": "embedding", "index": i, "embedding": v} for i, v in reversed(list(enumerate(vectors)))
        ],
        "usage": {"prompt_tokens": prompt_tokens, "total_tokens": prompt_tokens},
    }


@dataclass
class FakeAzure:
    """Scripted Azure OpenAI: each request pops the next (status, body, headers)."""

    responses: deque = field(default_factory=deque)
    requests: list[httpx.Request] = field(default_factory=list)

    def reply(self, status: int, body: dict | None = None, headers: dict | None = None) -> None:
        self.responses.append((status, body or {}, headers or {}))

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if not self.responses:
            raise AssertionError(f"Unexpected request to {request.url}")
        status, body, headers = self.responses.popleft()
        return httpx.Response(status, content=json.dumps(body), headers={"content-type": "application/json", **headers})

    def request_json(self, i: int = -1) -> dict:
        return json.loads(self.requests[i].content)


@pytest.fixture
def fake_azure(monkeypatch) -> FakeAzure:
    fake = FakeAzure()
    http = httpx.Client(transport=httpx.MockTransport(fake.handler))
    monkeypatch.setattr(llm_client, "_client", llm_client.create_client(get_settings(), http_client=http))
    return fake


@pytest.fixture
def usage_records():
    records: list[usage.LlmCallRecord] = []
    usage.register_usage_listener(records.append)
    yield records
    usage.unregister_usage_listener(records.append)


@pytest.fixture(autouse=True)
def _reset_llm_state():
    get_azure_openai_breaker().reset()
    gate.reset()
    yield
    get_azure_openai_breaker().reset()
    gate.reset()
