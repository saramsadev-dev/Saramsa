"""Regeneration: the cooldown, the mapping-rate decision the analysis asks for, extending, seeding."""

from __future__ import annotations

import io
import json
from datetime import timedelta

import pytest

from app.features.identity.tests.fixtures import auth_headers
from app.features.product_features import (
    COOLDOWN_ANALYSES,
    COOLDOWN_HOURS,
    Regeneration,
    discover_taxonomy,
    get_active_taxonomy,
    is_cooldown_active,
    record_analysis,
    should_regenerate,
)
from app.features.product_features.tests.conftest import DELIVERY_AREAS, FEEDBACK
from app.infrastructure.llm import UsageContext
from app.infrastructure.tests.conftest import chat_body


def _context(setup) -> UsageContext:
    return UsageContext(
        task_type="analysis", workspace_id=setup.workspace.id, project_id=setup.project.id, user_id=setup.owner.id
    )


def test_first_discovery_is_not_in_cooldown_but_a_regeneration_is(setup, discovery_reply):
    dataset_id = setup.paste(FEEDBACK)
    discovery_reply(aspects=DELIVERY_AREAS)
    first = setup.discover(dataset_id).json()
    assert first["status"] == "succeeded"
    v1 = setup.active().json()
    assert v1["lastRegeneratedAt"] is None
    assert v1["cooldownActive"] is False

    # Re-discovering replaces the taxonomy: that is a regeneration and arms the cooldown.
    discovery_reply(aspects=DELIVERY_AREAS[:3])
    assert setup.discover(dataset_id).json()["status"] == "succeeded"
    v2 = setup.active().json()
    assert v2["version"] == 2
    assert v2["lastRegeneratedAt"] is not None
    assert v2["analysesSinceRegeneration"] == 0
    assert v2["cooldownActive"] is True

    # Within the cooldown a third discovery is refused...
    refused = setup.discover(dataset_id)
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "cooldown_active"
    assert refused.json()["error"]["details"]["analysesNeeded"] == COOLDOWN_ANALYSES

    # ...unless the user forces it.
    discovery_reply(aspects=DELIVERY_AREAS[:4])
    forced = setup.discover(dataset_id, force=True)
    assert forced.status_code == 202
    assert forced.json()["force"] is True
    assert setup.active().json()["version"] == 3


def test_cooldown_needs_both_the_time_window_and_enough_analyses(setup, discovery_reply, db):
    dataset_id = setup.paste(FEEDBACK)
    discovery_reply(aspects=DELIVERY_AREAS)
    setup.discover(dataset_id)
    discovery_reply(aspects=DELIVERY_AREAS)
    setup.discover(dataset_id)  # regeneration: cooldown armed now

    taxonomy = get_active_taxonomy(db, setup.project.id)
    later = taxonomy.last_regenerated_at + timedelta(hours=COOLDOWN_HOURS + 1)
    # Time window passed, but no analysis has used it yet.
    assert is_cooldown_active(taxonomy, now=later) is True

    for _ in range(COOLDOWN_ANALYSES):
        taxonomy = record_analysis(db, taxonomy.id)
    db.commit()
    assert taxonomy.analyses_since_regeneration == COOLDOWN_ANALYSES
    assert get_active_taxonomy(db, setup.project.id).analyses_since_regeneration == COOLDOWN_ANALYSES
    # Enough analyses, still inside the time window.
    assert is_cooldown_active(taxonomy, now=taxonomy.last_regenerated_at + timedelta(hours=1)) is True
    # Both gates cleared.
    assert is_cooldown_active(taxonomy, now=later) is False


@pytest.mark.parametrize(
    ("mapping_rate", "cooldown", "force", "expected"),
    [
        (0.80, False, False, Regeneration.KEEP),
        (0.71, True, False, Regeneration.KEEP),
        (0.50, False, False, Regeneration.EXTEND),
        (0.30, True, False, Regeneration.EXTEND),
        (0.20, True, False, Regeneration.EXTEND),  # drift during cooldown: extend, don't replace
        (0.20, False, False, Regeneration.REPLACE),  # drift, cooldown over
        (0.061, True, False, Regeneration.REPLACE),  # catastrophic mismatch ignores the cooldown
        (0.0, True, False, Regeneration.REPLACE),
        (0.90, True, True, Regeneration.REPLACE),  # forced
    ],
)
def test_mapping_rate_decides_what_the_analysis_does(setup, discovery_reply, db, mapping_rate, cooldown, force, expected):
    dataset_id = setup.paste(FEEDBACK)
    discovery_reply(aspects=DELIVERY_AREAS)
    setup.discover(dataset_id)
    if cooldown:
        discovery_reply(aspects=DELIVERY_AREAS)
        setup.discover(dataset_id)
    taxonomy = get_active_taxonomy(db, setup.project.id)
    assert is_cooldown_active(taxonomy) is cooldown

    assert should_regenerate(taxonomy, mapping_rate, force=force) is expected


def test_analysis_can_replace_or_extend_the_taxonomy(setup, discovery_reply, db, fake_azure):
    dataset_id = setup.paste(FEEDBACK)
    discovery_reply(aspects=DELIVERY_AREAS[:2])
    first = discover_taxonomy(db, setup.project.id, dataset_id, context=_context(setup))
    db.commit()
    assert first.version == 1 and first.source == "discovered"
    assert first.last_regenerated_at is None

    # The user tunes a keyword; extending must keep it.
    edited = [{"key": f.key, "name": f.name, "description": f.description, "keywords": list(f.keywords)} for f in first.features]
    edited[0]["keywords"] = ["cold food"]
    setup.edit(edited)

    discovery_reply(aspects=[DELIVERY_AREAS[0], DELIVERY_AREAS[2], {"name": "delivery TIME"}])
    extended = discover_taxonomy(db, setup.project.id, dataset_id, context=_context(setup), extend=True)
    db.commit()
    assert extended.version == 3
    assert extended.source == "extended"
    assert [f.name for f in extended.features] == ["Delivery Time", "Courier Behaviour", "Refunds"]
    assert extended.features[0].keywords == ("cold food",)
    assert extended.last_regenerated_at is None  # extending is not a regeneration

    discovery_reply(aspects=DELIVERY_AREAS[3:])
    replaced = discover_taxonomy(db, setup.project.id, dataset_id, context=_context(setup))
    db.commit()
    assert replaced.version == 4
    assert replaced.source == "discovered"
    assert [f.name for f in replaced.features] == [a["name"] for a in DELIVERY_AREAS[3:]]
    assert replaced.last_regenerated_at is not None
    assert is_cooldown_active(replaced)
    assert len(fake_azure.requests) == 3


def test_record_analysis_counts_against_the_cooldown_on_the_row(setup, db):
    setup.edit([{"name": "Checkout"}])
    taxonomy = get_active_taxonomy(db, setup.project.id)

    record_analysis(db, taxonomy.id)
    record_analysis(db, taxonomy.id)
    db.commit()

    assert get_active_taxonomy(db, setup.project.id).analyses_since_regeneration == 2
    # An edit carries the cooldown bookkeeping over: it is not a regeneration.
    setup.edit([{"name": "Checkout"}, {"name": "Search"}])
    assert get_active_taxonomy(db, setup.project.id).analyses_since_regeneration == 2


CSV = (
    "Feedback,Feature Area,Plan\n"
    "The checkout page froze when I tried to pay with my card,Checkout,Pro\n"
    "Search results never show the item I typed in exactly,Search,Free\n"
    "Paying with Apple Pay fails at the last step every time,Checkout,Pro\n"
    "Notifications arrive hours after the order status changed,Notifications,Free\n"
)


def test_a_category_column_seeds_the_first_taxonomy_without_a_model_call(setup, fake_azure):
    fake_azure.reply(
        200,
        chat_body(json.dumps({"primary_text": ["Feedback"], "context": ["Plan"], "noise": [],
                              "taxonomy_seed_column": "Feature Area"})),
    )
    upload = setup.client.post(
        f"{setup.url}/feedback-uploads",
        headers=auth_headers(setup.owner),
        files={"file": ("feedback.csv", io.BytesIO(CSV.encode()), "text/csv")},
    )
    assert upload.status_code == 201, upload.text

    discovery = setup.discover(upload.json()["id"]).json()

    assert discovery["status"] == "succeeded"
    taxonomy = setup.active().json()
    assert taxonomy["source"] == "seeded"
    assert taxonomy["method"] is None
    assert [f["name"] for f in taxonomy["features"]] == ["Checkout", "Search", "Notifications"]
    assert len(fake_azure.requests) == 1  # only the upload's column classification

