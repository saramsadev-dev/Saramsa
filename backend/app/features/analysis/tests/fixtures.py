"""Analysis test fixtures (other slices import them into their own conftest).

- ``azure``: Azure OpenAI scripted per prompt type. Discovery, classification (one request per
  comment) and narration requests are told apart by their prompts; classification answers come
  from ``classify(comment) -> dict`` (default: keyword rules over ``FEATURES``), and
  ``fail_when(comment)`` makes a comment's request fail with an HTTP 400.
- ``setup``: a workspace, project and owner, with helpers to add features, paste feedback and
  drive the analysis-run endpoints.
- ``deferred_jobs``: queued jobs are recorded instead of run, so a test can run them itself.
"""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest

from app.core.config import get_settings
from app.features.identity.tests.fixtures import auth_headers
from app.infrastructure.llm import client as llm_client
from app.infrastructure.tests.conftest import _reset_llm_state, chat_body  # noqa: F401
from app.jobs.runner import get_job, set_job_runner

FEATURES = [
    {"name": "Delivery Time", "description": "how long orders take to arrive", "keywords": ["late", "quick"]},
    {"name": "Refunds", "description": "money back for bad or double-charged orders", "keywords": ["refund"]},
    {"name": "iOS App", "description": "the iPhone app: crashes and updates", "keywords": ["crash"]},
]

FEEDBACK = [
    "My order arrived forty minutes late and the food was cold.",
    "The refund for my double charge still has not arrived.",
    "The app crashes every time I open it after the update.",
    "Delivery was quick tonight, great job.",
    "Please add a way to schedule orders for next week.",
    "Another late delivery, the courier got lost again.",
]

#: (word in the comment, feature name, sentiment); the first matching rules win.
RULES = [
    ("late", "Delivery Time", "negative"),
    ("quick", "Delivery Time", "positive"),
    ("refund", "Refunds", "negative"),
    ("crash", "iOS App", "negative"),
]


def rule_answer(comment: str) -> dict[str, Any]:
    matched = [
        {"aspect": name, "confidence": "high", "sentiment": sentiment}
        for word, name, sentiment in RULES
        if word in comment.lower()
    ]
    overall = matched[0]["sentiment"] if matched else "none"
    return {"matched": matched, "overall_sentiment": overall}


_COMMENT = re.compile(r'Feedback comment:\n"""\n(.*)\n"""', re.DOTALL)


@dataclass
class ScriptedAzure:
    classify: Callable[[str], dict] = rule_answer
    fail_when: Callable[[str], bool] = lambda comment: False
    #: Called with each comment before answering (e.g. to cancel a run or kill the "worker").
    on_classify: Callable[[str], None] | None = None
    #: HTTP status narration requests get (anything but 200 fails them).
    narration_status: int = 200
    #: The insights narration answers with.
    narration_insights: list[str] = field(default_factory=lambda: ["Late deliveries drive most complaints."])
    discovery_features: list[dict] = field(default_factory=lambda: list(FEATURES))
    gap_name: str | None = None
    classified: list[str] = field(default_factory=list)
    #: The full user message of every classification request.
    classify_messages: list[str] = field(default_factory=list)
    discoveries: int = 0
    narrations: list[dict] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        messages = body["messages"]
        system = messages[0]["content"]
        user = messages[1]["content"] if len(messages) > 1 else ""
        match = _COMMENT.search(user)
        if match:
            comment = match.group(1)
            if self.on_classify:
                self.on_classify(comment)
            with self._lock:
                self.classified.append(comment)
                self.classify_messages.append(user)
            if self.fail_when(comment):
                return httpx.Response(400, json={"error": {"message": "content filtered", "code": "content_filter"}})
            return httpx.Response(200, json=chat_body(json.dumps(self.classify(comment)), prompt_tokens=300, completion_tokens=40))
        if system.startswith("Audit tentative customer-feedback"):
            payload = json.loads(user)
            answer = {"assignments": [{"id": ref, "decision": "keep", "feature": payload["candidates"][ref],
                                       "quote": text, "sentiment": "neutral"}
                                      for ref, text in payload["comments"].items()]}
            return httpx.Response(200, json=chat_body(json.dumps(answer), prompt_tokens=50, completion_tokens=20))
        if system.startswith("Review unmatched customer feedback"):
            comments = json.loads(user)["comments"]
            answer = {"assignments": [{"id": ref, "feature": self.gap_name, "quote": quote, "sentiment": "none"}
                                      for ref, quote in comments.items()]}
            return httpx.Response(200, json=chat_body(json.dumps(answer), prompt_tokens=50, completion_tokens=20))
        if "work_item_candidates" in system:
            with self._lock:
                self.narrations.append({"system": system})
            if self.narration_status != 200:
                return httpx.Response(self.narration_status, json={"error": {"message": "narration broke"}})
            answer = {
                "insights": list(self.narration_insights),
                "features": [
                    {"aspect_key": "delivery_time", "description": "Orders arrive late and cold.",
                     "keywords": ["late cold food", "courier got lost"]},
                    {"aspect_key": "refunds", "description": "Refunds are slow.", "keywords": []},
                ],
                "work_items": [],
            }
            return httpx.Response(200, json=chat_body(json.dumps(answer), prompt_tokens=3000, completion_tokens=500))
        with self._lock:
            self.discoveries += 1
        answer = {"identified_domain": "food delivery", "aspects": self.discovery_features}
        return httpx.Response(200, json=chat_body(json.dumps(answer), prompt_tokens=2000, completion_tokens=300))


@pytest.fixture
def azure(monkeypatch) -> ScriptedAzure:
    fake = ScriptedAzure()
    http = httpx.Client(transport=httpx.MockTransport(fake.handler))
    monkeypatch.setattr(llm_client, "_client", llm_client.create_client(get_settings(), http_client=http))
    return fake


@pytest.fixture(autouse=True)
def _fast_retries(monkeypatch):
    monkeypatch.setattr(get_settings(), "analysis_retry_backoff_seconds", 0.0)


@pytest.fixture
def settings(monkeypatch):
    """Override analysis settings for one test: ``settings(analysis_batch_size=1, ...)``."""

    def _set(**values):
        for name, value in values.items():
            monkeypatch.setattr(get_settings(), name, value)

    return _set


class DeferredJobs:
    def __init__(self):
        self.queued: list[tuple[str, dict]] = []

    def enqueue(self, name: str, payload: dict) -> str:
        self.queued.append((name, dict(payload)))
        return f"deferred-{len(self.queued)}"

    def run_next(self):
        name, payload = self.queued.pop(0)
        return get_job(name).handler(payload)


@pytest.fixture
def deferred_jobs():
    jobs = DeferredJobs()
    set_job_runner(jobs)
    yield jobs
    set_job_runner(None)


@dataclass
class Setup:
    client: Any
    owner: Any
    workspace: Any
    project: Any

    @property
    def url(self) -> str:
        return f"/api/v1/projects/{self.project.id}"

    def headers(self, user=None) -> dict:
        return auth_headers(user or self.owner)

    def add_features(self, features: list[dict] | None = None) -> dict:
        resp = self.client.put(
            f"{self.url}/feature-taxonomy", headers=self.headers(), json={"features": features or FEATURES}
        )
        assert resp.status_code == 200, resp.text
        return resp.json()

    def paste(self, texts: list[str] | None = None, *, items: list[dict] | None = None, name: str = "Pasted") -> str:
        body = {"name": name, "items": items if items is not None else [{"text": t} for t in (texts or FEEDBACK)]}
        resp = self.client.post(f"{self.url}/feedback-datasets", headers=self.headers(), json=body)
        assert resp.status_code == 201, resp.text
        return resp.json()["id"]

    def start(self, dataset_id: str | None, *, user=None, **body):
        """Start a run. Unlike the API default, no user stories are generated unless the test
        passes ``generateUserStories=True`` (the analysis fakes don't answer work-item prompts).
        ``dataset_id=None`` with ``datasetIds=[...]`` starts a combined run."""
        payload = {"generateUserStories": False, **body}
        if dataset_id is not None:
            payload["datasetId"] = dataset_id
        return self.client.post(f"{self.url}/analysis-runs", headers=self.headers(user), json=payload)

    def get(self, run_id: str, *, user=None):
        return self.client.get(f"{self.url}/analysis-runs/{run_id}", headers=self.headers(user))

    def extractions(self, run_id: str, *, user=None, **params):
        return self.client.get(
            f"{self.url}/analysis-runs/{run_id}/extractions", headers=self.headers(user), params=params
        )


@pytest.fixture
def setup(client, make_user, make_workspace, make_project) -> Setup:
    owner = make_user()
    ws = make_workspace(owner)
    return Setup(client=client, owner=owner, workspace=ws, project=make_project(ws.id, owner))
