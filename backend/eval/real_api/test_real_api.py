"""Real-API integration, one test per upload format: a live API with its real model.

For each of CSV, XLSX, JSON, PDF, TXT and DOCX (``fixtures/feedback.*``, 30 B2B SaaS lines, three
of them not feedback; see make_fixtures.py) the product flow runs over HTTP exactly as the app
drives it:

1. create a project and upload the file (``POST /projects/{id}/feedback-uploads``);
2. start an analysis (``POST .../analysis-runs``) and poll it until it finishes - this works the
   same with ``JOB_RUNNER=inline`` (the POST returns a finished run) and ``hatchet`` (a worker
   picks it up);
3. poll the user stories the finished run queued by itself (``userStoryGeneration``);
4. ask for user stories again: the API must refuse with 409 (no duplicate generation);
5. assert: every row ingested; run ``completed``; features found and about the expected themes
   (keyword overlap); positive and negative comments; ``totals.notFeedback`` at least the
   expected count; one user story with work items; the run's cost under ``REAL_MAX_COST_USD``.

Marked ``real_llm``: excluded from the normal suite (``pytest.ini``), and it lives outside
``testpaths``. It costs money: about 52k tokens / $0.028 per format on gpt-4.1-mini (measured), ~$0.17 for all six. Run it on demand and
before a production release:

    cd backend
    REAL_API_URL=https://staging-api... REAL_EMAIL=... REAL_PASSWORD=... \
        python -m pytest eval/real_api -m real_llm -v -p no:cacheprovider
    # one format:  REAL_FORMATS=pdf ...   exact cost:  REAL_DB_URL=postgresql://...

The projects it creates are deleted afterwards (``REAL_KEEP_PROJECTS=1`` keeps them).
``report.json`` / ``report.md`` (per format: counts, themes, tokens, cost, time) are written to
``eval/results/real_api/``.
"""

from __future__ import annotations

import time
from decimal import Decimal

import pytest

from conftest import FIXTURES, FORMATS, LiveApi, env

pytestmark = pytest.mark.real_llm

MIME = {
    "csv": "text/csv",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "json": "application/json",
    "pdf": "application/pdf",
    "txt": "text/plain",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
TABLE_FORMATS = {"csv", "xlsx", "json"}
RUN_DONE = ("completed", "partial", "failed", "cancelled")
STORY_DONE = ("completed", "failed")


def themes_covered(features: list[dict], themes: dict[str, list[str]]) -> list[str]:
    """The themes at least one feature is about: a theme word in its name, description or keywords."""
    covered = []
    for theme, words in themes.items():
        for f in features:
            hay = " ".join([f.get("name") or "", f.get("description") or "", *(f.get("keywords") or [])]).lower()
            if any(w in hay for w in words):
                covered.append(theme)
                break
    return covered


def exact_cost(db_url: str, project_id: str) -> tuple[int, float]:
    from sqlalchemy import create_engine, text

    engine = create_engine(db_url)
    try:
        with engine.connect() as conn:
            row = conn.execute(text(
                "select coalesce(sum(total_tokens), 0), coalesce(sum(total_cost), 0) from llm_usage where project_id = :p"
            ), {"p": project_id}).one()
    finally:
        engine.dispose()
    return int(row[0]), float(row[1])


@pytest.mark.parametrize("fmt", FORMATS)
def test_upload_analyse_and_generate_user_stories(fmt: str, live_api: LiveApi, expected: dict, report: list[dict]):
    timeout = float(env("REAL_RUN_TIMEOUT_S", "900"))
    max_cost = float(env("REAL_MAX_COST_USD", "0.06"))
    usd_per_1m = float(env("REAL_USD_PER_1M_TOKENS", "0.52"))
    path = FIXTURES / f"feedback.{fmt}"
    row: dict = {"format": fmt, "failures": []}
    report.append(row)
    failures: list[str] = row["failures"]

    def check(ok: bool, message: str) -> None:
        if not ok:
            failures.append(message)

    t0 = time.monotonic()
    tokens_before = live_api.tokens_used()
    project = live_api.json("POST", "/projects", json={"name": f"Real AI {fmt} {int(time.time())}",
                                                       "description": "B2B SaaS feedback (real-AI integration test)"})
    pid = project["id"]
    row["project_id"] = pid
    try:
        # 1. Upload.
        dataset = live_api.json("POST", f"/projects/{pid}/feedback-uploads",
                                files={"file": (path.name, path.read_bytes(), MIME[fmt])})
        row["items_ingested"] = dataset["itemCount"]
        check(dataset["itemCount"] == expected["rows"], f"ingested {dataset['itemCount']} of {expected['rows']} rows")
        if fmt in TABLE_FORMATS:
            text_columns = (dataset.get("upload") or {}).get("textColumns")
            row["text_columns"] = text_columns
            check(text_columns == ["comment"], f"feedback column detected as {text_columns}, expected ['comment']")

        # 2. Analyse and wait (inline: already finished; hatchet: the worker runs it).
        started = live_api.json("POST", f"/projects/{pid}/analysis-runs", json={"datasetId": dataset["id"]})
        run = started if started["status"] in RUN_DONE else live_api.poll(
            f"/projects/{pid}/analysis-runs/{started['id']}", RUN_DONE, timeout)
        row["run_status"] = run["status"]
        assert run["status"] == "completed", f"run ended {run['status']}: {run.get('error')}"
        results = run["results"]
        totals = results["totals"]
        features = results["features"]
        row.update(items=totals["items"], not_feedback=totals["notFeedback"], positive=totals["positive"],
                   negative=totals["negative"], neutral=totals["neutral"], failed=totals["failed"],
                   features=len(features), feature_names=[f["name"] for f in features])
        check(totals["failed"] == 0, f"{totals['failed']} comments failed to classify")
        check(totals["notFeedback"] >= expected["min_not_feedback"],
              f"notFeedback {totals['notFeedback']} < {expected['min_not_feedback']} (3 planted)")
        check(totals["notFeedback"] <= expected["planted_not_feedback"] + 2,
              f"notFeedback {totals['notFeedback']}: real feedback was dropped as not feedback")
        check(totals["positive"] >= expected["min_positive"] and totals["positive"] > 0,
              f"positive {totals['positive']} < {expected['min_positive']}")
        check(totals["negative"] >= expected["min_negative"] and totals["negative"] > 0,
              f"negative {totals['negative']} < {expected['min_negative']}")
        check(len(features) > 0, "no features found")
        covered = themes_covered(features, expected["themes"])
        row["themes_covered"] = covered
        check(len(covered) >= expected["min_themes"],
              f"features cover {len(covered)} themes {covered} < {expected['min_themes']}: {row['feature_names']}")

        # 3. User stories: the finished run queued them itself.
        generation = run.get("userStoryGeneration") or {}
        assert generation.get("status") == "queued" and generation.get("userStoryId"), \
            f"the run did not queue its user stories: {generation}"
        story = live_api.poll(f"/projects/{pid}/user-stories/{generation['userStoryId']}", STORY_DONE, timeout)
        row["story_status"] = story["status"]
        row["work_items"] = story["workItemCount"]
        check(story["status"] == "completed", f"user story generation ended {story['status']}: {story.get('error')}")
        check(story["workItemCount"] > 0, "user story generation produced no work items")

        # 4. No duplicate generation.
        again = live_api.call("POST", f"/projects/{pid}/user-stories", json={"analysisRunId": run["id"]})
        row["second_post_status"] = again.status_code
        check(again.status_code == 409, f"a second POST /user-stories answered {again.status_code}, expected 409")
        if again.status_code == 409:
            check(again.json()["error"]["code"] == "user_stories_already_generated", f"409 code {again.json()['error']}")
        stories = live_api.json("GET", f"/projects/{pid}/user-stories", params={"analysisRunId": run["id"]})
        check(stories["total"] == 1, f"{stories['total']} user stories for one run")

        # 5. Cost of this run (upload's column detection + analysis + user stories).
        db = env("REAL_DB_URL")
        if db:
            tokens, cost = exact_cost(db, pid)
            row["cost_exact"] = True
        else:
            tokens = live_api.tokens_used() - tokens_before
            cost = float(Decimal(tokens) * Decimal(str(usd_per_1m)) / Decimal(1_000_000))
            row["cost_exact"] = False
        row["tokens"], row["cost_usd"] = tokens, round(cost, 5)
        check(tokens > 0, "no LLM tokens were recorded for the run")
        check(cost <= max_cost, f"run cost ${cost:.4f} > cap ${max_cost}")
    except BaseException as exc:
        failures.append(f"{type(exc).__name__}: {str(exc)[:500]}")
        raise
    finally:
        row["passed"] = not failures
        row["duration_s"] = round(time.monotonic() - t0, 1)
        if env("REAL_KEEP_PROJECTS") != "1":
            live_api.call("DELETE", f"/projects/{pid}")

    assert not failures, f"{fmt}: " + "; ".join(failures)
