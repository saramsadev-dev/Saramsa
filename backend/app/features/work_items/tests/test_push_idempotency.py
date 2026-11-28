"""Pushing to a tracker never creates the same issue twice: not on a retried request, not when a
single and a bulk push overlap, and not when two pushes of one item race (a double click, two
tabs). Only the tracker's HTTP is scripted (``fake_http``).

Known gap (not covered, needs a design decision): if the process dies after the tracker created
the issue but before the write-back commits, the item still reads ``not_pushed`` and a later push
creates a second issue. Closing it needs a committed "pushing" claim plus a way to resolve claims
whose outcome is unknown (e.g. searching the tracker for the item's id).
"""

from __future__ import annotations

import threading
import time

import httpx
import pytest

from app.features.work_items.tests.test_push import JIRA_ISSUE, jira  # noqa: F401


def _ids(wi, n: int) -> list[str]:
    return [i["id"] for i in wi.items()["items"]][:n]


def test_a_retried_bulk_push_creates_no_second_issue(wi, jira):
    ids = _ids(wi, 3)
    jira.reply("POST", JIRA_ISSUE, {"id": "1", "key": "WEB-1"}, status=201)

    first = wi.post("work-items/push", json={"ids": ids}).json()
    again = wi.post("work-items/push", json={"ids": ids}).json()  # e.g. the client timed out and resent

    assert (first["pushed"], first["skipped"]) == (3, 0)
    assert (again["pushed"], again["failed"], again["skipped"]) == (0, 0, 3)
    assert len(jira.sent("POST", JIRA_ISSUE)) == 3


def test_a_bulk_push_skips_items_already_pushed_one_by_one(wi, jira):
    ids = _ids(wi, 2)
    jira.reply("POST", JIRA_ISSUE, {"id": "1", "key": "WEB-1"}, status=201)
    assert wi.post(f"work-items/{ids[0]}/push", json={}).status_code == 200

    bulk = wi.post("work-items/push", json={"ids": ids}).json()

    assert (bulk["pushed"], bulk["skipped"]) == (1, 1)
    assert len(jira.sent("POST", JIRA_ISSUE)) == 2


def test_only_the_failed_items_are_sent_again_on_retry(wi, jira):
    ids = _ids(wi, 3)
    jira.reply("POST", JIRA_ISSUE, {"id": "1", "key": "WEB-1"}, status=201)
    jira.reply("POST", JIRA_ISSUE, {"message": "Jira is down"}, status=503)
    jira.reply("POST", JIRA_ISSUE, {"id": "3", "key": "WEB-3"}, status=201)
    first = wi.post("work-items/push", json={"ids": ids}).json()
    assert [i["pushStatus"] for i in first["items"]] == ["pushed", "failed", "pushed"]

    jira.routes.clear()
    jira.reply("POST", JIRA_ISSUE, {"id": "2", "key": "WEB-2"}, status=201)
    retry = wi.post("work-items/push", json={"ids": ids}).json()

    assert (retry["pushed"], retry["skipped"]) == (1, 2)
    summaries = [r.content for r in jira.sent("POST", JIRA_ISSUE)]
    assert len(summaries) == 4 and summaries[1] == summaries[3]  # the failed item, sent again
    assert [i["external"]["key"] for i in retry["items"]] == ["WEB-1", "WEB-2", "WEB-3"]


@pytest.mark.parametrize(
    ("first", "second", "statuses"),
    [
        ("single", "bulk", [200, 200]),  # the bulk push waits, then reports the item skipped
        ("bulk", "single", [200, 409]),  # the single push waits, then finds it already pushed
        ("bulk", "bulk", [200, 200]),
    ],
)
def test_two_concurrent_pushes_of_one_item_create_one_issue(wi, jira, monkeypatch, first, second, statuses):
    item_id = _ids(wi, 1)[0]
    from app.features.integrations.providers import _http

    created = []
    lock = threading.Lock()

    def slow_tracker(request: httpx.Request) -> httpx.Response:
        with lock:
            created.append(request)
            n = len(created)
        time.sleep(0.5)  # the tracker takes a while: the other request arrives meanwhile
        return httpx.Response(201, json={"id": str(n), "key": f"WEB-{n}"})

    monkeypatch.setattr(_http, "transport", httpx.MockTransport(slow_tracker))
    results: list[int] = []

    def push(path: str, body: dict):
        results.append(wi.post(path, json=body).status_code)

    calls = {"single": (f"work-items/{item_id}/push", {}), "bulk": ("work-items/push", {"ids": [item_id]})}
    threads = [threading.Thread(target=push, args=calls[kind]) for kind in (first, second)]
    for t in threads:
        t.start()
        time.sleep(0.1)
    for t in threads:
        t.join(timeout=10)

    assert len(created) == 1, f"{len(created)} issues created for one work item"
    assert sorted(results) == statuses
    stored = wi.item(item_id).json()
    assert stored["pushStatus"] == "pushed" and stored["external"]["key"] == "WEB-1"
