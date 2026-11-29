"""The project's feature taxonomy over HTTP: discovery, edits and versions, access."""

from __future__ import annotations

import json

from app.features.identity.tests.fixtures import auth_headers
from app.features.product_features import get_active_taxonomy
from app.features.product_features.tests.conftest import DELIVERY_AREAS, FEEDBACK


def test_discovery_from_a_dataset_creates_the_first_active_version(setup, discovery_reply, fake_azure, usage_records):
    dataset_id = setup.paste(FEEDBACK)
    discovery_reply(
        "food delivery",
        [
            *DELIVERY_AREAS,
            {"name": "Feature Requests", "description": "asks for new features"},
            {"name": "delivery time", "description": "duplicate in another case"},
            {"name": "Wi‑Fi Ordering", "description": "ordering over in-store wifi", "keywords": ["wifi"]},
        ],
    )

    resp = setup.discover(dataset_id)

    assert resp.status_code == 202, resp.text
    discovery = resp.json()
    assert discovery["status"] == "succeeded"
    assert discovery["datasetId"] == dataset_id
    assert discovery["error"] is None

    taxonomy = setup.active().json()
    assert taxonomy["id"] == discovery["taxonomyId"]
    assert taxonomy["version"] == 1
    assert taxonomy["isActive"] is True
    assert taxonomy["source"] == "discovered"
    assert taxonomy["method"] == "sample"
    assert taxonomy["domain"] == "food delivery"
    assert taxonomy["datasetId"] == dataset_id
    assert taxonomy["createdById"] == str(setup.owner.id)
    names = [f["name"] for f in taxonomy["features"]]
    # Intent buckets and case-duplicates are dropped; names stay exactly as discovered
    # ("iOS App", not "Ios App"), with odd Unicode hyphens normalised.
    assert names == [a["name"] for a in DELIVERY_AREAS] + ["Wi-Fi Ordering"]
    ios = taxonomy["features"][3]
    assert ios == {
        "key": "ios_app",
        "name": "iOS App",
        "description": "the iPhone app: crashes and updates",
        "keywords": ["crash"],
    }
    assert taxonomy["features"][-1]["key"] == "wi_fi_ordering"

    # The model saw the dataset's feedback.
    prompt = json.dumps(fake_azure.request_json(0)["messages"])
    assert "forty minutes late" in prompt and "schedule orders" in prompt
    # The call is billed to the project.
    assert [r.task_type for r in usage_records] == ["taxonomy_discovery"]
    assert usage_records[0].context.project_id == setup.project.id
    assert usage_records[0].context.user_id == setup.owner.id


def test_discovery_keeps_every_feature_the_model_finds(setup, discovery_reply, fake_azure):
    dataset_id = setup.paste(FEEDBACK)
    many = [{"name": f"Area {i}", "description": f"topic {i}"} for i in range(1, 41)]
    discovery_reply(aspects=many)

    assert setup.discover(dataset_id).json()["status"] == "succeeded"

    assert [f["name"] for f in setup.active().json()["features"]] == [a["name"] for a in many]
    assert "8-14" not in json.dumps(fake_azure.request_json(0)["messages"])


def test_discovery_status_can_be_read_back(setup, discovery_reply):
    dataset_id = setup.paste(FEEDBACK)
    discovery_reply(aspects=DELIVERY_AREAS)
    discovery = setup.discover(dataset_id).json()

    resp = setup.client.get(
        f"{setup.url}/feature-taxonomy/discoveries/{discovery['id']}", headers=auth_headers(setup.owner)
    )

    assert resp.status_code == 200
    assert resp.json()["status"] == "succeeded"
    assert resp.json()["taxonomyId"] == discovery["taxonomyId"]
    assert resp.json()["finishedAt"] is not None


def test_a_reply_wrapped_in_a_code_fence_is_still_read(setup, discovery_reply):
    dataset_id = setup.paste(FEEDBACK)
    answer = json.dumps({"identified_domain": "food delivery", "aspects": DELIVERY_AREAS})
    discovery_reply(raw=f"Here is the taxonomy:\n```json\n{answer}\n```")

    assert setup.discover(dataset_id).json()["status"] == "succeeded"
    assert len(setup.active().json()["features"]) == len(DELIVERY_AREAS)


def test_an_unreadable_reply_is_retried_once(setup, discovery_reply, fake_azure):
    dataset_id = setup.paste(FEEDBACK)
    discovery_reply(raw="Sorry, I cannot produce JSON for this")
    discovery_reply(aspects=DELIVERY_AREAS)

    assert setup.discover(dataset_id).json()["status"] == "succeeded"
    assert len(fake_azure.requests) == 2


def test_an_empty_reply_is_retried_once(setup, discovery_reply, fake_azure):
    dataset_id = setup.paste(FEEDBACK)
    discovery_reply(raw="")
    discovery_reply(aspects=DELIVERY_AREAS)

    assert setup.discover(dataset_id).json()["status"] == "succeeded"
    assert len(fake_azure.requests) == 2


def test_discovery_fails_cleanly_when_the_model_never_answers_usable_json(setup, discovery_reply, fake_azure):
    dataset_id = setup.paste(FEEDBACK)
    discovery_reply(raw="{not json")
    discovery_reply(raw=json.dumps({"identified_domain": "x", "aspects": [{"name": "Feature Requests"}]}))

    discovery = setup.discover(dataset_id).json()

    assert discovery["status"] == "failed"
    assert "no usable features" in discovery["error"].lower()
    assert discovery["taxonomyId"] is None
    assert len(fake_azure.requests) == 2
    assert setup.active().status_code == 404


def test_discovery_of_a_failing_azure_call_is_recorded_as_failed(setup, fake_azure):
    dataset_id = setup.paste(FEEDBACK)
    fake_azure.reply(400, {"error": {"code": "BadRequest", "message": "content filter"}})

    discovery = setup.discover(dataset_id).json()

    assert discovery["status"] == "failed"
    assert discovery["error"]
    assert setup.active().status_code == 404


def test_a_project_without_a_taxonomy_reads_as_not_found(setup):
    resp = setup.active()
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "not_found"
    assert setup.versions().json() == {"items": [], "total": 0, "limit": 50, "offset": 0}


def test_editing_creates_a_new_version_and_keeps_history(setup, discovery_reply, db):
    dataset_id = setup.paste(FEEDBACK)
    discovery_reply(aspects=DELIVERY_AREAS)
    setup.discover(dataset_id)
    v1 = setup.active().json()

    edited = [dict(f) for f in v1["features"]]
    edited[0]["keywords"] = ["late", "cold food", "  late  ", ""]
    edited[1]["name"] = "Couriers"  # renamed: keeps its key
    edited.append({"name": "Scheduled Orders", "description": "ordering ahead", "keywords": ["schedule"]})
    resp = setup.edit(edited)

    assert resp.status_code == 200, resp.text
    v2 = resp.json()
    assert v2["version"] == 2
    assert v2["source"] == "edited"
    assert v2["method"] is None
    assert v2["domain"] == "food delivery"  # kept from the version it replaces
    assert v2["features"][0]["keywords"] == ["late", "cold food"]
    assert v2["features"][1] == {**v1["features"][1], "name": "Couriers"}
    assert v2["features"][-1]["key"] == "scheduled_orders"
    assert setup.active().json()["id"] == v2["id"]

    versions = setup.versions().json()
    assert [v["version"] for v in versions["items"]] == [2, 1]
    assert [v["isActive"] for v in versions["items"]] == [True, False]
    assert versions["items"][1]["features"] == v1["features"]

    info = get_active_taxonomy(db, setup.project.id)
    assert info.version == 2
    assert [f.name for f in info.features][:2] == ["Delivery Time", "Couriers"]
    assert info.features[0].keywords == ("late", "cold food")


def test_editing_a_project_without_a_taxonomy_creates_version_one(setup):
    resp = setup.edit([{"name": "Checkout", "keywords": ["pay"]}, {"name": "Search"}], domain="retail")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["version"] == 1
    assert body["domain"] == "retail"
    assert body["features"] == [
        {"key": "checkout", "name": "Checkout", "description": "", "keywords": ["pay"]},
        {"key": "search", "name": "Search", "description": "", "keywords": []},
    ]


def test_edits_must_name_distinct_features(setup):
    assert setup.edit([]).status_code == 422
    assert setup.edit([{"name": "   "}]).status_code == 422
    dup = setup.edit([{"name": "Checkout"}, {"name": "checkout "}])
    assert dup.status_code == 422
    assert dup.json()["error"]["code"] == "validation_failed"
    same_key = setup.edit([{"name": "Log in"}, {"name": "Log-in"}])
    assert same_key.status_code == 422
    assert setup.versions().json()["total"] == 0


def test_viewer_reads_but_cannot_edit_or_discover(setup, discovery_reply, make_user, add_member, add_project_member):
    dataset_id = setup.paste(FEEDBACK)
    discovery_reply(aspects=DELIVERY_AREAS)
    setup.discover(dataset_id)
    viewer = make_user()
    add_member(setup.workspace.id, viewer, "member")
    add_project_member(setup.project.id, viewer, "viewer")

    assert setup.active(user=viewer).status_code == 200
    assert setup.versions(user=viewer).status_code == 200
    assert setup.edit([{"name": "Checkout"}], user=viewer).status_code == 403
    assert setup.discover(dataset_id, user=viewer).status_code == 403
    assert setup.active().json()["version"] == 1


def test_editor_can_edit(setup, make_user, add_member, add_project_member):
    editor = make_user()
    add_member(setup.workspace.id, editor, "member")
    add_project_member(setup.project.id, editor, "editor")

    resp = setup.edit([{"name": "Checkout"}], user=editor)

    assert resp.status_code == 200
    assert resp.json()["createdById"] == str(editor.id)


def test_another_projects_taxonomy_is_invisible(setup, discovery_reply, make_user, make_workspace, make_project, db):
    dataset_id = setup.paste(FEEDBACK)
    discovery_reply(aspects=DELIVERY_AREAS)
    discovery = setup.discover(dataset_id).json()

    stranger = make_user()
    other_ws = make_workspace(stranger)
    other = make_project(other_ws.id, stranger)
    other_url = f"/api/v1/projects/{other.id}"
    headers = auth_headers(stranger)

    # Outsiders get nothing from the first project.
    assert setup.active(user=stranger).status_code == 403
    assert setup.versions(user=stranger).status_code == 403
    # Their own project has no taxonomy, and can't reach the first project's data.
    assert setup.client.get(f"{other_url}/feature-taxonomy", headers=headers).status_code == 404
    assert setup.client.get(f"{other_url}/feature-taxonomy/versions", headers=headers).json()["total"] == 0
    assert (
        setup.client.get(f"{other_url}/feature-taxonomy/discoveries/{discovery['id']}", headers=headers).status_code
        == 404
    )
    resp = setup.client.post(f"{other_url}/feature-taxonomy/discover", headers=headers, json={"datasetId": dataset_id})
    assert resp.status_code == 404
    assert get_active_taxonomy(db, other.id) is None


def test_discovery_of_an_unknown_dataset_is_not_found(setup):
    resp = setup.discover("00000000-0000-0000-0000-000000000000")
    assert resp.status_code == 404


def test_discovery_is_refused_when_the_llm_token_quota_is_used_up(setup, fake_azure, monkeypatch):
    from app.core.config import get_settings

    dataset_id = setup.paste(FEEDBACK)
    monkeypatch.setattr(get_settings(), "quota_llm_tokens_per_month", 0)

    resp = setup.discover(dataset_id)

    assert resp.status_code == 429
    assert resp.json()["error"]["code"] == "quota_exceeded"
    assert fake_azure.requests == []


def test_discovery_job_is_idempotent(setup, discovery_reply, fake_azure):
    from app.jobs import enqueue

    dataset_id = setup.paste(FEEDBACK)
    discovery_reply(aspects=DELIVERY_AREAS)
    discovery = setup.discover(dataset_id).json()

    enqueue("product_features.discover", {"discovery_id": discovery["id"]})

    assert setup.versions().json()["total"] == 1
    assert len(fake_azure.requests) == 1

def test_analysis_extension_keeps_a_concurrent_edit_active_and_both_histories(setup, db):
    from app.features.product_features import ProductFeature, extend_analysis_taxonomy

    setup.edit([{"name": "Billing"}])
    pinned = get_active_taxonomy(db, setup.project.id)
    setup.edit([{"name": "Payments"}])
    dataset = setup.paste(FEEDBACK)
    from uuid import UUID
    saved = extend_analysis_taxonomy(db, pinned, [ProductFeature("renewals", "Renewals", "", ())], UUID(dataset), None)
    db.commit()
    assert [f.key for f in saved.features] == ["billing", "renewals"]
    assert [f["name"] for f in setup.active().json()["features"]] == ["Payments"]
    assert setup.versions().json()["items"][0]["isActive"] is False


def test_large_discovered_taxonomy_can_be_edited_without_raising_the_manual_creation_limit(setup, db):
    from app.features.product_features import ProductFeature, extend_analysis_taxonomy
    from uuid import UUID

    features = [{"name": f"Topic {i}"} for i in range(50)]
    assert setup.edit(features + [{"name": "Extra"}]).status_code == 422
    setup.edit(features)
    pinned = get_active_taxonomy(db, setup.project.id)
    dataset = setup.paste(FEEDBACK)
    extend_analysis_taxonomy(db, pinned, [ProductFeature("renewals", "Renewals", "", ())], UUID(dataset), None)
    db.commit()
    large = setup.active().json()["features"]
    assert len(large) == 51
    assert setup.edit(large).status_code == 200
