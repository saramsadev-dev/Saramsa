"""Rewriting a work item with AI: a proposal grounded in the item's evidence, never saved."""

from __future__ import annotations

from app.core.db import session_scope
from app.features.billing import QuotaKind, get_usage


def _first_item(wi) -> dict:
    wi.generated()
    return wi.items()["items"][0]


def test_rewrite_returns_a_proposal_and_saves_nothing(wi, llm):
    item = _first_item(wi)
    with session_scope() as s:
        tokens_before = get_usage(s, wi.setup.workspace.id)[QuotaKind.LLM_TOKENS]
    llm.rewrite_answer = {
        "title": "Shorter title",
        "description": "Shorter description.",
        "acceptance_criteria": ["First check", "  ", "Second check"],
    }

    resp = wi.post(f"work-items/{item['id']}/rewrite", json={"instruction": "Make it shorter"})

    assert resp.status_code == 200, resp.text
    assert resp.json() == {
        "title": "Shorter title",
        "description": "Shorter description.",
        "acceptanceCriteria": "First check\nSecond check",
    }
    prompt = llm.rewrite_prompts[0]
    assert "Make it shorter" in prompt and item["title"] in prompt
    assert all(e["quote"] in prompt for e in item["evidence"])
    assert wi.item(item["id"]).json()["title"] == item["title"]
    with session_scope() as s:
        assert get_usage(s, wi.setup.workspace.id)[QuotaKind.LLM_TOKENS] == tokens_before + 850


def test_rewrite_keeps_fields_the_model_left_out(wi, llm):
    item = _first_item(wi)
    llm.rewrite_answer = {"title": "New title"}

    resp = wi.post(f"work-items/{item['id']}/rewrite", json={"instruction": "Sharper title"})

    assert resp.json() == {
        "title": "New title",
        "description": item["description"],
        "acceptanceCriteria": item["acceptanceCriteria"],
    }


def test_rewrite_validates_the_instruction(wi, llm):
    item = _first_item(wi)
    assert wi.post(f"work-items/{item['id']}/rewrite", json={"instruction": ""}).status_code == 422
    assert wi.post(f"work-items/{item['id']}/rewrite", json={"instruction": "x" * 501}).status_code == 422
    assert llm.rewrite_prompts == []


def test_rewrite_of_another_projects_item_is_not_found(wi, llm, make_project):
    item = _first_item(wi)
    other = make_project(wi.setup.workspace.id, wi.setup.owner, name="Other")

    resp = wi.client.post(
        f"/api/v1/projects/{other.id}/work-items/{item['id']}/rewrite", headers=wi.headers(), json={"instruction": "Shorter"}
    )

    assert resp.status_code == 404
    assert llm.rewrite_prompts == []


def test_viewers_cannot_rewrite(wi, llm, make_user, add_member, add_project_member):
    item = _first_item(wi)
    viewer = make_user()
    add_member(wi.setup.workspace.id, viewer, "member")
    add_project_member(wi.setup.project.id, viewer, "viewer")

    resp = wi.post(f"work-items/{item['id']}/rewrite", user=viewer, json={"instruction": "Shorter"})

    assert resp.status_code == 403
    assert llm.rewrite_prompts == []


def test_rewrite_is_refused_when_the_token_quota_is_used_up(wi, llm, settings):
    item = _first_item(wi)
    settings(quota_llm_tokens_per_month=0)

    resp = wi.post(f"work-items/{item['id']}/rewrite", json={"instruction": "Shorter"})

    assert resp.status_code == 429
    assert resp.json()["error"]["code"] == "quota_exceeded"
    assert llm.rewrite_prompts == []
