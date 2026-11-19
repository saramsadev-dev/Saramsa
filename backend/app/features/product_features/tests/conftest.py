"""Product-features test fixtures.

- ``fake_azure`` (scripted Azure OpenAI, one queued reply per request) and ``discovery_reply`` to
  queue the model's answer for a sample-based discovery.
- ``routed_azure``: Azure OpenAI that answers by looking at each request (embeddings by text,
  chat by prompt), for the multi-call cluster pipeline.
- ``setup``: a workspace, a project, its owner, and ``paste(texts)`` to add a dataset.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx
import pytest

from app.core.config import get_settings
from app.features.identity.tests.fixtures import auth_headers
from app.infrastructure.llm import client as llm_client
from app.infrastructure.tests.conftest import (  # noqa: F401
    _reset_llm_state,
    chat_body,
    embedding_body,
    fake_azure,
    usage_records,
)

FEEDBACK = [
    "My order arrived forty minutes late and the food was cold when it got here.",
    "The courier was rude and left the bag at the wrong door again.",
    "I was charged twice for one order and the refund still has not arrived.",
    "The app crashes every time I open the iOS App on my phone after the update.",
    "Promo codes never apply at checkout even though they are valid.",
    "The packaging leaked soup all over the bag, please use better containers.",
    "Delivery was quick tonight and the driver was friendly, great job.",
    "Please add a way to schedule orders for later in the week.",
]


@pytest.fixture
def discovery_reply(fake_azure):
    """``discovery_reply(domain, [{"name", "description", "keywords"}, ...])`` queues one answer;
    ``raw=`` queues a reply text as is."""

    def _reply(domain: str = "food delivery", aspects: list | None = None, *, raw: str | None = None):
        text = raw if raw is not None else json.dumps({"identified_domain": domain, "aspects": aspects or []})
        fake_azure.reply(200, chat_body(text, prompt_tokens=2000, completion_tokens=300))

    return _reply


DELIVERY_AREAS = [
    {"name": "Delivery Time", "description": "how long orders take to arrive", "keywords": ["late", "quick"]},
    {"name": "Courier Behaviour", "description": "how couriers treat customers", "keywords": ["rude", "driver"]},
    {"name": "Refunds", "description": "money back for bad or double-charged orders", "keywords": ["refund"]},
    {"name": "iOS App", "description": "the iPhone app: crashes and updates", "keywords": ["crash"]},
    {"name": "Promo Codes", "description": "discount codes at checkout", "keywords": ["promo"]},
    {"name": "Packaging", "description": "containers and spills", "keywords": ["leak", "containers"]},
]


@dataclass
class RoutedAzure:
    """Answers embeddings with ``embed_fn(text) -> vector`` and chat with ``chat_fn(system, user) -> dict``."""

    embed_fn: Callable[[str], list[float]] | None = None
    chat_fn: Callable[[str, str], dict] | None = None
    chats: list[tuple[str, str]] = field(default_factory=list)
    embedded: list[str] = field(default_factory=list)

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if request.url.path.endswith("/embeddings"):
            texts = body["input"]
            self.embedded.extend(texts)
            payload = embedding_body([self.embed_fn(t) for t in texts])
        else:
            messages = body["messages"]
            system = messages[0]["content"]
            user = messages[1]["content"] if len(messages) > 1 else ""
            self.chats.append((system, user))
            payload = chat_body(json.dumps(self.chat_fn(system, user)))
        return httpx.Response(200, json=payload)


@pytest.fixture
def routed_azure(monkeypatch) -> RoutedAzure:
    fake = RoutedAzure()
    http = httpx.Client(transport=httpx.MockTransport(fake.handler))
    monkeypatch.setattr(llm_client, "_client", llm_client.create_client(get_settings(), http_client=http))
    return fake


@dataclass
class Setup:
    client: object
    owner: object
    workspace: object
    project: object

    @property
    def url(self) -> str:
        return f"/api/v1/projects/{self.project.id}"

    def paste(self, texts: list[str], *, name: str = "Pasted feedback") -> str:
        resp = self.client.post(
            f"{self.url}/feedback-datasets",
            headers=auth_headers(self.owner),
            json={"name": name, "items": [{"text": t} for t in texts]},
        )
        assert resp.status_code == 201, resp.text
        return resp.json()["id"]

    def discover(self, dataset_id: str, *, user=None, force: bool | None = None):
        body: dict = {"datasetId": dataset_id}
        if force is not None:
            body["force"] = force
        return self.client.post(
            f"{self.url}/feature-taxonomy/discover", headers=auth_headers(user or self.owner), json=body
        )

    def active(self, *, user=None):
        return self.client.get(f"{self.url}/feature-taxonomy", headers=auth_headers(user or self.owner))

    def edit(self, features: list[dict], *, user=None, domain: str | None = None):
        body: dict = {"features": features}
        if domain is not None:
            body["domain"] = domain
        return self.client.put(f"{self.url}/feature-taxonomy", headers=auth_headers(user or self.owner), json=body)

    def versions(self, *, user=None):
        return self.client.get(f"{self.url}/feature-taxonomy/versions", headers=auth_headers(user or self.owner))


@pytest.fixture
def setup(client, make_user, make_workspace, make_project) -> Setup:
    owner = make_user()
    ws = make_workspace(owner)
    return Setup(client=client, owner=owner, workspace=ws, project=make_project(ws.id, owner))
