"""Pasted feedback, reading datasets and items, and what the analysis slice reads through the exports."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest

from app.core.errors import NotFound
from app.features.feedback import count_items, get_dataset, iter_items
from app.features.identity.tests.fixtures import auth_headers

FEEDBACK = [
    "The new dashboard layout is wonderful and feels much faster on my laptop.",
    "However the export button keeps failing on Safari with a generic error message.",
    "I would love to see better keyboard shortcuts for the comment review queue.",
]


def paste(client, setup, items, *, user=None, name="Pasted feedback"):
    return client.post(
        f"{setup.url}/feedback-datasets",
        headers=auth_headers(user or setup.owner),
        json={"name": name, "items": items},
    )


def test_pasted_feedback_becomes_a_dataset(client, project_setup):
    resp = paste(
        client,
        project_setup,
        [
            {"text": f"  {FEEDBACK[0]}  ", "author": "Ana", "postedAt": "2026-03-01T10:00:00Z", "attributes": {"plan": "Pro"}},
            {"text": FEEDBACK[1]},
        ],
    )

    assert resp.status_code == 201, resp.text
    dataset = resp.json()
    assert dataset["kind"] == "manual"
    assert dataset["name"] == "Pasted feedback"
    assert dataset["itemCount"] == 2
    assert dataset["upload"] is None
    assert dataset["sourceId"] is None
    assert dataset["projectId"] == str(project_setup.project.id)

    items = client.get(
        f"{project_setup.url}/feedback-items", headers=auth_headers(project_setup.owner), params={"datasetId": dataset["id"]}
    ).json()["items"]
    assert items[0]["text"] == FEEDBACK[0]
    assert items[0]["author"] == "Ana"
    assert datetime.fromisoformat(items[0]["postedAt"]) == datetime(2026, 3, 1, 10, 0, tzinfo=timezone.utc)
    assert items[0]["attributes"] == {"plan": "Pro"}
    assert items[1]["author"] is None


@pytest.mark.parametrize("items", [[], [{"text": "   "}], [{"text": ""}]])
def test_paste_needs_at_least_one_non_blank_comment(client, project_setup, items):
    assert paste(client, project_setup, items).status_code == 422


def test_pasted_non_english_feedback_is_rejected(client, project_setup):
    resp = paste(
        client,
        project_setup,
        [{"text": "Le nouveau tableau de bord est magnifique et beaucoup plus rapide sur mon ordinateur portable."}],
    )

    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "unsupported_language"


def test_pasted_feedback_is_pii_masked_when_enabled(client, project_setup, fake_pii):
    fake_pii.redact = {"555-0100": "********"}

    resp = paste(client, project_setup, [{"text": f"{FEEDBACK[0]} Call me on 555-0100."}])

    items = client.get(
        f"{project_setup.url}/feedback-items",
        headers=auth_headers(project_setup.owner),
        params={"datasetId": resp.json()["id"]},
    ).json()["items"]
    assert items[0]["text"] == f"{FEEDBACK[0]} Call me on ********."
    assert items[0]["piiMasked"] is True


def test_viewers_read_datasets_but_cannot_paste(client, project_setup, make_user, add_member, add_project_member):
    viewer = make_user()
    add_member(project_setup.workspace.id, viewer)
    add_project_member(project_setup.project.id, viewer, "viewer")
    dataset = paste(client, project_setup, [{"text": FEEDBACK[0]}]).json()

    assert paste(client, project_setup, [{"text": FEEDBACK[1]}], user=viewer).status_code == 403
    listed = client.get(f"{project_setup.url}/feedback-datasets", headers=auth_headers(viewer))
    assert listed.status_code == 200
    assert [d["id"] for d in listed.json()["items"]] == [dataset["id"]]
    got = client.get(f"{project_setup.url}/feedback-datasets/{dataset['id']}", headers=auth_headers(viewer))
    assert got.status_code == 200
    assert got.json()["itemCount"] == 1


def test_datasets_are_listed_newest_first_with_their_counts(client, project_setup):
    first = paste(client, project_setup, [{"text": FEEDBACK[0]}], name="First").json()
    second = paste(client, project_setup, [{"text": FEEDBACK[1]}, {"text": FEEDBACK[2]}], name="Second").json()

    page = client.get(f"{project_setup.url}/feedback-datasets", headers=auth_headers(project_setup.owner)).json()

    assert [(d["id"], d["itemCount"]) for d in page["items"]] == [(second["id"], 2), (first["id"], 1)]
    assert page["total"] == 2


def test_a_dataset_is_only_reachable_through_its_own_project(client, project_setup, make_project):
    other = make_project(project_setup.workspace.id, project_setup.owner, name="Other")
    dataset = paste(client, project_setup, [{"text": FEEDBACK[0]}]).json()
    headers = auth_headers(project_setup.owner)

    assert client.get(f"/api/v1/projects/{other.id}/feedback-datasets/{dataset['id']}", headers=headers).status_code == 404
    items = client.get(f"/api/v1/projects/{other.id}/feedback-items", headers=headers, params={"datasetId": dataset["id"]})
    assert items.status_code == 404
    assert client.get(f"/api/v1/projects/{other.id}/feedback-datasets", headers=headers).json()["items"] == []
    assert client.get(f"{project_setup.url}/feedback-datasets/{uuid.uuid4()}", headers=headers).status_code == 404


def test_items_page_across_datasets_and_filter_by_text(client, project_setup):
    a = paste(client, project_setup, [{"text": FEEDBACK[0]}, {"text": FEEDBACK[1]}], name="A").json()
    paste(client, project_setup, [{"text": FEEDBACK[2]}], name="B")
    headers = auth_headers(project_setup.owner)
    url = f"{project_setup.url}/feedback-items"

    everything = client.get(url, headers=headers).json()
    assert everything["total"] == 3

    page = client.get(url, headers=headers, params={"limit": 1, "offset": 1, "datasetId": a["id"]}).json()
    assert (page["total"], page["limit"], page["offset"]) == (2, 1, 1)
    assert [i["text"] for i in page["items"]] == [FEEDBACK[1]]

    found = client.get(url, headers=headers, params={"q": "SAFARI"}).json()
    assert [i["text"] for i in found["items"]] == [FEEDBACK[1]]

    assert client.get(url, headers=headers, params={"limit": 0}).status_code == 422
    assert client.get(url, headers=headers, params={"limit": 501}).status_code == 422


def test_analysis_reads_a_dataset_through_the_exports(client, db, project_setup, make_project):
    dataset = paste(
        client, project_setup, [{"text": t, "attributes": {"n": i}} for i, t in enumerate(FEEDBACK)], name="Survey"
    ).json()
    dataset_id = uuid.UUID(dataset["id"])

    info = get_dataset(db, dataset_id, project_id=project_setup.project.id)
    assert (info.id, info.name, info.kind, info.item_count) == (dataset_id, "Survey", "manual", 3)
    assert count_items(db, dataset_id) == 3
    items = list(iter_items(db, dataset_id, batch_size=2))
    assert [(i.text, i.attributes) for i in items] == [(t, {"n": n}) for n, t in enumerate(FEEDBACK)]
    assert len({i.id for i in items}) == 3

    other = make_project(project_setup.workspace.id, project_setup.owner, name="Other")
    with pytest.raises(NotFound):
        get_dataset(db, dataset_id, project_id=other.id)
