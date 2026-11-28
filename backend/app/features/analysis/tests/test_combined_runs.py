"""Combined runs: several datasets of the project (e.g. Slack channels) analysed as one run."""

from __future__ import annotations

from app.features.analysis.tests.fixtures import FEEDBACK
from app.features.workspaces.tests.fixtures import workspace_headers


def _usage(setup) -> dict:
    return setup.client.get(
        "/api/v1/billing/usage", headers=workspace_headers(setup.owner, setup.workspace.id)
    ).json()


def test_a_combined_run_classifies_the_items_of_every_dataset_as_one_run(setup, azure):
    setup.add_features()
    first = setup.paste(FEEDBACK[:3], name="#support")
    second = setup.paste(FEEDBACK[3:], name="#feedback")

    resp = setup.start(None, datasetIds=[first, second])

    assert resp.status_code == 202, resp.text
    run = resp.json()
    assert run["status"] == "completed", run
    assert run["datasetId"] == first
    assert run["datasetIds"] == [first, second]
    assert run["progress"]["itemsTotal"] == 6 and run["progress"]["itemsClassified"] == 6
    assert sorted(azure.classified) == sorted(FEEDBACK)
    results = setup.get(run["id"]).json()["results"]
    assert results["totals"]["items"] == 6
    assert setup.extractions(run["id"], limit=100).json()["total"] == 6
    # One analysis charged, not one per dataset.
    assert _usage(setup)["analysis"]["used"] == 1
    # The runs list carries the datasets too.
    listed = setup.client.get(f"{setup.url}/analysis-runs", headers=setup.headers()).json()["items"][0]
    assert listed["datasetIds"] == [first, second]


def test_a_single_dataset_run_lists_its_one_dataset(setup, azure):
    setup.add_features()
    dataset = setup.paste()

    run = setup.start(dataset).json()

    assert run["datasetIds"] == [dataset]
    assert run["generateUserStories"] is False and run["userStoryGeneration"] is None


def test_duplicate_dataset_ids_are_read_once(setup, azure):
    setup.add_features()
    dataset = setup.paste()

    run = setup.start(None, datasetIds=[dataset, dataset]).json()

    assert run["datasetIds"] == [dataset]
    assert run["progress"]["itemsTotal"] == len(FEEDBACK)


def test_dataset_id_and_dataset_ids_are_mutually_exclusive(setup, azure):
    setup.add_features()
    dataset = setup.paste()

    both = setup.start(dataset, datasetIds=[dataset])
    neither = setup.start(None)
    empty = setup.start(None, datasetIds=[])

    assert both.status_code == 422, both.text
    assert neither.status_code == 422, neither.text
    assert empty.status_code == 422, empty.text
    assert setup.client.get(f"{setup.url}/analysis-runs", headers=setup.headers()).json()["total"] == 0


def test_every_dataset_must_belong_to_the_project(setup, azure, make_project):
    setup.add_features()
    mine = setup.paste()
    other_project = make_project(setup.workspace.id, setup.owner)
    other = setup.client.post(
        f"/api/v1/projects/{other_project.id}/feedback-datasets",
        headers=setup.headers(),
        json={"name": "Elsewhere", "items": [{"text": "Hello"}]},
    ).json()["id"]

    resp = setup.start(None, datasetIds=[mine, other])

    assert resp.status_code == 404, resp.text
    assert setup.client.get(f"{setup.url}/analysis-runs", headers=setup.headers()).json()["total"] == 0
    assert _usage(setup)["analysis"]["used"] == 0


def test_retrying_a_partial_combined_run_classifies_only_what_failed(setup, azure):
    setup.add_features()
    first = setup.paste(FEEDBACK[:3], name="a")
    second = setup.paste(FEEDBACK[3:], name="b")
    azure.fail_when = lambda comment: comment == FEEDBACK[4]
    run = setup.start(None, datasetIds=[first, second]).json()
    assert run["status"] == "partial", run
    assert run["progress"]["itemsFailed"] == 1

    azure.fail_when = lambda comment: False
    azure.classified.clear()
    retried = setup.client.post(f"{setup.url}/analysis-runs/{run['id']}/retry", headers=setup.headers())

    assert retried.status_code == 202, retried.text
    assert retried.json()["status"] == "completed"
    assert azure.classified == [FEEDBACK[4]]
    assert retried.json()["datasetIds"] == [first, second]
