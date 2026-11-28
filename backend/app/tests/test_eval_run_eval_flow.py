"""eval/run_eval.py drives the API the way the app does: a finished run queues its own user stories,
so the benchmark polls that generation instead of POSTing a second one (which the API refuses
with 409, leaving the benchmark with no work items). Scripted API, no network."""

from __future__ import annotations

import json

import httpx

from app.tests.eval_modules import EVAL_DIR, load

run_eval = load("run_eval")

PID, DS, RUN, STORY = "p-1", "d-1", "r-1", "s-1"


def _api(handler) -> "run_eval.Api":
    api = object.__new__(run_eval.Api)
    api.base, api.email, api.password = "http://api.test", "e", "p"
    api.http = httpx.Client(base_url=api.base, transport=httpx.MockTransport(handler))
    return api


def _results() -> dict:
    return {"totals": {"items": 1, "classified": 1, "failed": 0, "mapped": 1, "unmapped": 0,
                       "positive": 1, "negative": 0, "neutral": 0, "notFeedback": 0},
            "overall": {}, "features": [{"key": "k", "name": "Video Player"}]}


def _handler(calls: list[str], *, queued: bool):
    def handle(request: httpx.Request) -> httpx.Response:
        path, method = request.url.path, request.method
        calls.append(f"{method} {path}")
        if method == "POST" and path == "/api/v1/projects":
            return httpx.Response(201, json={"id": PID})
        if path.endswith("/feedback-uploads"):
            return httpx.Response(201, json={"id": DS, "itemCount": 1})
        if method == "POST" and path.endswith("/analysis-runs"):
            return httpx.Response(202, json={"id": RUN, "status": "queued"})
        if path.endswith(f"/analysis-runs/{RUN}"):
            generation = {"status": "queued", "userStoryId": STORY} if queued else None
            return httpx.Response(200, json={"id": RUN, "status": "completed", "results": _results(),
                                             "progress": {"itemsFailed": 0}, "userStoryGeneration": generation})
        if path.endswith("/extractions"):
            return httpx.Response(200, json={"items": [], "total": 0})
        if method == "POST" and path.endswith("/user-stories"):
            if queued:
                return httpx.Response(409, json={"error": {"code": "user_stories_already_generated"}})
            return httpx.Response(202, json={"id": STORY, "status": "queued"})
        if path.endswith(f"/user-stories/{STORY}"):
            return httpx.Response(200, json={"id": STORY, "status": "completed"})
        if path.endswith("/work-items"):
            return httpx.Response(200, json={"items": [{"title": "Fix the player", "featureKey": "k"}], "total": 1})
        if method == "DELETE":
            return httpx.Response(204)
        raise AssertionError(f"unexpected {method} {path}")

    return handle


def _labels() -> dict:
    return json.loads((EVAL_DIR / "datasets" / "survey_xlsx" / "labels.json").read_text(encoding="utf-8"))


def test_the_benchmark_polls_the_generation_the_run_queued_itself():
    calls: list[str] = []
    out = run_eval.run_dataset(_api(_handler(calls, queued=True)), EVAL_DIR / "datasets" / "survey_xlsx", _labels(), None)

    assert not any(c == f"POST /api/v1/projects/{PID}/user-stories" for c in calls)
    assert f"GET /api/v1/projects/{PID}/user-stories/{STORY}" in calls
    assert out["work_items_status"] == "completed" and len(out["work_items"]) == 1


def test_the_benchmark_asks_for_user_stories_when_the_run_did_not_queue_them():
    calls: list[str] = []
    out = run_eval.run_dataset(_api(_handler(calls, queued=False)), EVAL_DIR / "datasets" / "survey_xlsx", _labels(), None)

    assert f"POST /api/v1/projects/{PID}/user-stories" in calls
    assert out["work_items_status"] == "completed" and len(out["work_items"]) == 1
