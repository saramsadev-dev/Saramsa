"""Fixtures of the real-API integration suite (marker ``real_llm``; see test_real_api.py).

Everything comes from the environment, so the suite runs against any live API:

    REAL_API_URL              the API base, e.g. https://staging-api.example.com (required)
    REAL_EMAIL / REAL_PASSWORD  an account dedicated to these tests (required)
    REAL_WORKSPACE_ID         an existing workspace to use; by default the suite creates a
                              temporary workspace (fresh monthly quotas, a token counter nobody
                              else touches) and deletes it at the end
    REAL_FORMATS              comma-separated subset of csv,xlsx,json,pdf,txt,docx (default: all)
    REAL_RUN_TIMEOUT_S        per format: upload -> run -> user stories (default 900)
    REAL_MAX_COST_USD         per-run cost cap, upload + analysis + user stories (default 0.06)
    REAL_USD_PER_1M_TOKENS    blended price used when the cost is estimated from the workspace's
                              token counter (default 0.52, measured on gpt-4.1-mini; see README)
    REAL_DB_URL               optional: the API's database, read-only, for the exact per-run cost
                              from llm_usage instead of the estimate
    REAL_KEEP_PROJECTS        1 keeps the projects it creates (default: deleted after each test)
    REAL_REPORT_DIR           where report.json / report.md go (default eval/results/real_api)

Formats run one after another: the token counter is per workspace, so a run's cost is the
counter's change across that run. With REAL_WORKSPACE_ID, keep that workspace to these tests
while they run; the suite checks up front that its analysis quota has room for every format.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

HERE = Path(__file__).resolve().parent
FIXTURES = HERE / "fixtures"
FORMATS = ["csv", "xlsx", "json", "pdf", "txt", "docx"]


def env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name, "").strip()
    return value or default


class LiveApi:
    """A logged-in client for one workspace; logs in again when the access token expires."""

    def __init__(self, base: str, email: str, password: str, workspace_id: str | None):
        self.base, self.email, self.password = base.rstrip("/"), email, password
        self.http = httpx.Client(base_url=f"{self.base}/api/v1", timeout=httpx.Timeout(300, connect=20))
        self._login()
        self.temporary_workspace = not workspace_id
        if not workspace_id:
            workspace_id = self.json("POST", "/workspaces", json={
                "name": f"Real AI test {time.strftime('%Y-%m-%d %H:%M')}",
                "description": "Temporary workspace of the real-API integration suite; deleted when it ends.",
            })["id"]
        self.workspace_id = workspace_id
        self.http.headers["X-Workspace-Id"] = workspace_id

    def _login(self) -> None:
        r = self.http.post("/auth/login", json={"email": self.email, "password": self.password})
        if r.status_code != 200:
            raise RuntimeError(f"log in to {self.base} as {self.email}: {r.status_code} {r.text[:200]}")
        self.http.headers["Authorization"] = f"Bearer {r.json()['accessToken']}"

    def call(self, method: str, url: str, **kw) -> httpx.Response:
        r = self.http.request(method, url, **kw)
        if r.status_code == 401:
            self._login()
            r = self.http.request(method, url, **kw)
        return r

    def json(self, method: str, url: str, **kw) -> Any:
        r = self.call(method, url, **kw)
        if r.status_code >= 300:
            raise AssertionError(f"{method} {url}: {r.status_code} {r.text[:500]}")
        return r.json() if r.content else None

    def tokens_used(self) -> int:
        return int(self.json("GET", "/billing/usage")["llmTokens"]["used"])

    def poll(self, url: str, done: tuple[str, ...], timeout_s: float, every_s: float = 3.0) -> dict:
        deadline = time.monotonic() + timeout_s
        while True:
            body = self.json("GET", url)
            if body.get("status") in done:
                return body
            if time.monotonic() > deadline:
                raise AssertionError(f"{url} still {body.get('status')!r} after {timeout_s:.0f}s")
            time.sleep(every_s)

    def close(self) -> None:
        if self.temporary_workspace and env("REAL_KEEP_PROJECTS") != "1":
            self.call("DELETE", f"/workspaces/{self.workspace_id}")
        self.http.close()


@pytest.fixture(scope="session")
def live_api(request) -> LiveApi:
    base, email, password = env("REAL_API_URL"), env("REAL_EMAIL"), env("REAL_PASSWORD")
    if not (base and email and password):
        pytest.skip("real-API suite: set REAL_API_URL, REAL_EMAIL and REAL_PASSWORD")
    api = LiveApi(base, email, password, env("REAL_WORKSPACE_ID"))
    try:
        quota = api.json("GET", "/billing/usage")["analysis"]
        needed = len(request.session.items)
        if quota["limit"] - quota["used"] < needed:
            pytest.fail(f"workspace {api.workspace_id}: analysis quota {quota['used']}/{quota['limit']} this month "
                        f"leaves no room for {needed} runs; unset REAL_WORKSPACE_ID to use a temporary workspace")
        yield api
    finally:
        api.close()


@pytest.fixture(scope="session")
def expected() -> dict:
    return json.loads((FIXTURES / "expected.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def report() -> list[dict]:
    rows: list[dict] = []
    yield rows
    out_dir = Path(env("REAL_REPORT_DIR", str(HERE.parent / "results" / "real_api")))
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "report.json").write_text(json.dumps(rows, indent=1, default=str), encoding="utf-8")
    (out_dir / "report.md").write_text(markdown(rows), encoding="utf-8")


def markdown(rows: list[dict]) -> str:
    lines = ["## Real-API integration (per file type)", "",
             "| Format | Result | Rows | Not feedback | +/- | Features | Themes | Stories | 409 | Tokens | Cost $ | Time s |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(
            f"| {r.get('format')} | {'PASS' if r.get('passed') else 'FAIL'} | {r.get('items')} | {r.get('not_feedback')} "
            f"| {r.get('positive')}/{r.get('negative')} | {r.get('features')} | {len(r.get('themes_covered') or [])} "
            f"| {r.get('work_items')} | {r.get('second_post_status')} | {r.get('tokens')} | {r.get('cost_usd')} "
            f"| {r.get('duration_s')} |")
    total_cost = sum(float(r.get("cost_usd") or 0) for r in rows)
    total_tokens = sum(int(r.get("tokens") or 0) for r in rows)
    lines += ["", f"Total: {total_tokens} tokens, ${total_cost:.4f} ({'exact, llm_usage' if any(r.get('cost_exact') for r in rows) else 'estimated from the token counter'})."]
    for r in rows:
        for failure in r.get("failures") or []:
            lines.append(f"- {r['format']}: {failure}")
    return "\n".join(lines) + "\n"


def pytest_collection_modifyitems(config, items):
    wanted = env("REAL_FORMATS")
    if not wanted:
        return
    keep = {f.strip() for f in wanted.split(",") if f.strip()}
    unknown = keep - set(FORMATS)
    if unknown:
        raise pytest.UsageError(f"REAL_FORMATS: unknown formats {sorted(unknown)} (known: {FORMATS})")
    selected = [i for i in items if getattr(i, "callspec", None) is None or i.callspec.params.get("fmt") in keep]
    deselected = [i for i in items if i not in selected]
    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = selected
