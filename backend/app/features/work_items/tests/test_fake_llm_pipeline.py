"""The whole pipeline on the deterministic fake LLM (``LLM_PROVIDER=fake``), as the e2e suite and
CI run it: every task's answer must get through that task's real parser."""

from __future__ import annotations

from sqlalchemy import text

from app.features.identity.tests.fixtures import auth_headers

CSV = "\n".join([
    "id,comment,plan",
    "1,The app crashes every time I open it,Pro",
    "2,So slow to load my reports in the morning,Free",
    "3,Too expensive for a small team,Free",
    "4,I love the new dashboard design,Pro",
    "5,Please add a dark mode option,Pro",
    "6,alice joined the channel,Free",
    "7,Thanks!,Free",
]).encode()


def test_upload_analysis_and_generation_all_work_on_the_fake(setup, settings, db):
    settings(llm_provider="fake")
    headers = auth_headers(setup.owner)

    upload = setup.client.post(f"{setup.url}/feedback-uploads", headers=headers, files={"file": ("feedback.csv", CSV)})
    assert upload.status_code == 201, upload.text
    run = setup.start(upload.json()["id"])
    assert run.status_code == 202, run.text
    run = run.json()
    assert run["status"] == "completed", run

    results = setup.get(run["id"]).json()["results"]
    assert (results["totals"]["items"], results["totals"]["notFeedback"]) == (5, 2)
    names = {f["name"] for f in results["features"]}
    assert {"Performance", "Pricing"} <= names
    performance = next(f for f in results["features"] if f["name"] == "Performance")
    assert performance["commentCount"] == 2 and performance["sentiment"]["negative"] == 100
    assert results["insights"]

    story = setup.client.post(f"{setup.url}/user-stories", headers=headers, json={"analysisRunId": run["id"]})
    assert story.status_code == 202, story.text
    assert story.json()["status"] == "completed", story.json()
    items = setup.client.get(f"{setup.url}/work-items", headers=headers).json()["items"]
    assert items and all(i["evidence"] for i in items)
    bug = next(i for i in items if i["type"] == "bug" and i["featureKey"] == performance["key"])
    assert bug["title"].startswith("Performance: fix")

    rewrite = setup.client.post(f"{setup.url}/work-items/{bug['id']}/rewrite", headers=headers,
                                json={"instruction": "Make it shorter"})
    assert rewrite.status_code == 200, rewrite.text
    assert rewrite.json()["title"] == bug["title"]

    # Every call was recorded like a real one, under the fake provider.
    rows = db.execute(text("select distinct task_type, provider from llm_usage")).all()
    assert {provider for _, provider in rows} == {"fake"}
    assert {task for task, _ in rows} >= {
        "column_classification", "taxonomy_discovery", "analysis_classification", "analysis_narration",
        "work_item_generation", "work_item_rewrite",
    }
