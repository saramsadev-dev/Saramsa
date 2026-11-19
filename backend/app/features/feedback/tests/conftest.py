"""Feedback test fixtures.

- ``fake_azure`` (scripted Azure OpenAI) for the column classifier; ``classifier_reply``
  scripts one classification answer.
- ``fake_pii``: scripted Azure AI Language PII endpoint, with masking switched on.
- ``fake_http`` / ``slack_account`` / ``slack_configured``: scripted Slack (integrations).
- ``project_setup``: a workspace, a project and its owner.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

import httpx
import pytest

from app.core.config import get_settings
from app.features.feedback import pii
from app.features.integrations.tests.fixtures import fake_http, slack_account, slack_configured  # noqa: F401
from app.infrastructure.tests.conftest import _reset_llm_state, chat_body, fake_azure  # noqa: F401

PII_ENDPOINT = "https://language.example.test"
PII_URL = f"{PII_ENDPOINT}/language/:analyze-text"


@pytest.fixture
def classifier_reply(fake_azure):
    """``classifier_reply(primary_text=[...], context=[...], noise=[...], taxonomy_seed_column=None)``
    queues the model's JSON answer for the next column classification."""

    def _reply(primary_text, context=(), noise=(), taxonomy_seed_column=None, *, raw: str | None = None):
        answer = raw if raw is not None else json.dumps(
            {
                "primary_text": list(primary_text),
                "context": list(context),
                "noise": list(noise),
                "taxonomy_seed_column": taxonomy_seed_column,
            }
        )
        fake_azure.reply(200, chat_body(answer, prompt_tokens=300, completion_tokens=40))

    return _reply


@dataclass
class FakePii:
    """Redacts every ``secret``-looking token the test names; ``fail`` makes the next calls 500."""

    redact: dict[str, str] = field(default_factory=dict)
    fail: bool = False
    requests: list[httpx.Request] = field(default_factory=list)

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if str(request.url.copy_with(query=None)) != PII_URL:
            raise AssertionError(f"Unexpected request {request.method} {request.url}")
        if self.fail:
            return httpx.Response(500, json={"error": {"message": "boom"}})
        documents = json.loads(request.content)["analysisInput"]["documents"]
        results = []
        for doc in documents:
            text = doc["text"]
            for secret, mask in self.redact.items():
                text = text.replace(secret, mask)
            results.append({"id": doc["id"], "redactedText": text, "entities": []})
        return httpx.Response(200, json={"kind": "PiiEntityRecognitionResults", "results": {"documents": results}})


@pytest.fixture
def fake_pii(monkeypatch) -> FakePii:
    settings = get_settings()
    monkeypatch.setattr(settings, "pii_masking_enabled", True)
    monkeypatch.setattr(settings, "pii_language_endpoint", PII_ENDPOINT)
    monkeypatch.setattr(settings, "pii_language_key", "pii-key")
    fake = FakePii()
    monkeypatch.setattr(pii, "transport", httpx.MockTransport(fake.handler))
    return fake


@dataclass
class ProjectSetup:
    owner: object
    workspace: object
    project: object

    @property
    def url(self) -> str:
        return f"/api/v1/projects/{self.project.id}"


@pytest.fixture
def project_setup(make_user, make_workspace, make_project) -> ProjectSetup:
    owner = make_user()
    ws = make_workspace(owner)
    return ProjectSetup(owner=owner, workspace=ws, project=make_project(ws.id, owner))
