"""Work-items test fixtures.

- ``llm``: Azure OpenAI scripted for analysis (the ``azure`` fixture) plus the work-item prompts.
  Analyst requests are answered by ``analyst(feature_key, comments) -> list[dict]`` (default: one
  well-formed bug per feature citing every comment shown); merge requests by ``merge_groups``.
- ``wi``: a project with a finished analysis run of ``FEEDBACK`` (plus plan/rating attributes) and
  helpers for the work-items endpoints.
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
from app.features.analysis.tests.fixtures import FEEDBACK
from app.infrastructure.llm import client as llm_client
from app.infrastructure.tests.conftest import chat_body

ANALYST_MARKER = "Turn the customer feedback below into concrete work items"
REWRITE_MARKER = "You rewrite one work item"
_FEATURE = re.compile(r"^Product feature: (.*) \(([^()]*)\)$", re.MULTILINE)
_LINE = re.compile(r"^\[(C\d+)\] (.*)$", re.MULTILINE)


def default_analyst(feature_key: str, comments: list[tuple[str, str]]) -> list[dict]:
    return [
        {
            "title": f"Fix {feature_key}",
            "type": "bug",
            "category": "reliability",
            "severity": "major",
            "evidence_ids": [ref for ref, _ in comments],
            "description": f"Customers report problems with {feature_key}; see the cited comments for details.",
            "acceptance_criteria": "The reported problem no longer occurs for the cited cases.",
            "business_value": f"{len(comments)} comment(s) mention it.",
        }
    ]


@dataclass
class ScriptedWorkItemsLlm:
    analysis_handler: Callable[[httpx.Request], httpx.Response]
    analyst: Callable[[str, list[tuple[str, str]]], list[dict]] = default_analyst
    merge_groups: list[list[int]] = field(default_factory=list)
    #: ``(feature_key, prompt)`` of every analyst request.
    analyst_prompts: list[tuple[str, str]] = field(default_factory=list)
    merge_prompts: list[str] = field(default_factory=list)
    #: The answer to rewrite requests, and their prompts.
    rewrite_answer: dict = field(default_factory=dict)
    rewrite_prompts: list[str] = field(default_factory=list)
    analyst_status: int = 200
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def handler(self, request: httpx.Request) -> httpx.Response:
        system = json.loads(request.content)["messages"][0]["content"]
        if ANALYST_MARKER in system:
            _, key = _FEATURE.search(system).groups()
            with self._lock:
                self.analyst_prompts.append((key, system))
            if self.analyst_status != 200:
                return httpx.Response(self.analyst_status, json={"error": {"message": "analyst broke"}})
            comments = _LINE.findall(system)
            answer = {"work_items": self.analyst(key, comments)}
            return httpx.Response(200, json=chat_body(json.dumps(answer), prompt_tokens=1200, completion_tokens=300))
        if REWRITE_MARKER in system:
            with self._lock:
                self.rewrite_prompts.append(system)
            return httpx.Response(200, json=chat_body(json.dumps(self.rewrite_answer), prompt_tokens=700, completion_tokens=150))
        if "merge_groups" in system:
            with self._lock:
                self.merge_prompts.append(system)
            answer = {"merge_groups": self.merge_groups}
            return httpx.Response(200, json=chat_body(json.dumps(answer), prompt_tokens=400, completion_tokens=20))
        return self.analysis_handler(request)


@pytest.fixture
def llm(azure, monkeypatch) -> ScriptedWorkItemsLlm:
    fake = ScriptedWorkItemsLlm(analysis_handler=azure.handler)
    http = httpx.Client(transport=httpx.MockTransport(fake.handler))
    monkeypatch.setattr(llm_client, "_client", llm_client.create_client(get_settings(), http_client=http))
    return fake


#: FEEDBACK with context attributes on two comments.
ITEMS = [
    {"text": FEEDBACK[0], "attributes": {"plan": "Pro", "rating": "1"}},
    {"text": FEEDBACK[1], "attributes": {"plan": "Free", "rating": "2"}},
    *({"text": t} for t in FEEDBACK[2:]),
]


@dataclass
class WorkItemsSetup:
    setup: Any
    run: dict

    @property
    def client(self):
        return self.setup.client

    @property
    def url(self) -> str:
        return self.setup.url

    def headers(self, user=None) -> dict:
        return self.setup.headers(user)

    def generate(self, *, user=None, run_id: str | None = None, **body):
        return self.client.post(
            f"{self.url}/user-stories", headers=self.headers(user), json={"analysisRunId": run_id or self.run["id"], **body}
        )

    def generated(self, **body) -> dict:
        resp = self.generate(**body)
        assert resp.status_code == 202, resp.text
        story = resp.json()
        assert story["status"] == "completed", story
        return story

    def items(self, *, user=None, **params) -> dict:
        resp = self.client.get(f"{self.url}/work-items", headers=self.headers(user), params=params)
        assert resp.status_code == 200, resp.text
        return resp.json()

    def item(self, item_id: str, *, user=None):
        return self.client.get(f"{self.url}/work-items/{item_id}", headers=self.headers(user))

    def post(self, path: str, *, user=None, json: dict | None = None):
        return self.client.post(f"{self.url}/{path}", headers=self.headers(user), json=json)

    def extractions(self) -> list[dict]:
        return self.setup.extractions(self.run["id"], limit=100).json()["items"]


@pytest.fixture
def wi(setup, llm) -> WorkItemsSetup:
    setup.add_features()
    resp = setup.start(setup.paste(items=ITEMS))
    assert resp.status_code == 202, resp.text
    run = resp.json()
    assert run["status"] == "completed", run
    return WorkItemsSetup(setup=setup, run=run)
