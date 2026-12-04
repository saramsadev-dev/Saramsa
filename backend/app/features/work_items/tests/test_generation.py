"""Generating work items from a finished analysis run over HTTP (``POST .../user-stories``)."""

from __future__ import annotations

import re
import uuid

import pytest
from sqlalchemy import text

from app.features.analysis.tests.fixtures import FEEDBACK
from app.features.workspaces.tests.fixtures import workspace_headers
from app.jobs.runner import get_job
from app.features.analysis import ExtractionInfo
from app.features.work_items.generation.pipeline import build_themes, generate


def test_unmapped_feedback_gets_small_separate_analyst_batches():
    rows = [ExtractionInfo(uuid.uuid4(), f'Issue {i}', {}, 'negative' if i % 2 else 'positive', ()) for i in range(12)]
    records, themes = build_themes(rows, [])
    assert [len(theme.refs) for theme in themes] == [5, 5, 2]
    assert all(theme.key == '__unmapped__' for theme in themes)
    assert sorted(ref for theme in themes for ref in theme.refs) == sorted(records)
    assert all(sum(theme.sentiment_counts.values()) == len(theme.refs) for theme in themes)


def test_single_unmapped_positive_comment_is_still_reviewed_for_requests():
    rows = [ExtractionInfo(uuid.uuid4(), 'I love this; please add exports', {}, 'positive', ())]
    calls = []

    def llm(prompt):
        calls.append(prompt)
        return {'work_items': []}

    result = generate(rows, [], template='$comments', analyst_llm=llm, merge_llm=llm)
    assert len(calls) == 2
    assert all('please add exports' in call for call in calls)
    assert result.items == []


def test_generation_keeps_the_full_ranked_backlog_and_rejects_cross_batch_citations():
    rows = [ExtractionInfo(uuid.uuid4(), f'Issue {i}', {}, 'negative', ()) for i in range(32)]

    def analyst(prompt):
        ids = re.findall(r'\[(C\d+)\] Issue', prompt)
        other = 'C32' if 'C32' not in ids else 'C1'
        return {'work_items': [
            {'title': f'Issue for {ref}', 'type': 'bug', 'severity': 'major',
             'category': 'reliability', 'evidence_ids': [ref, other]}
            for ref in ids
        ]}

    result = generate(rows, [], template='$comments', analyst_llm=analyst,
                      merge_llm=lambda _: {}, evidence_llm=lambda _: {})
    assert len(result.items) == len(rows)
    assert result.report['capped_dropped'] == 0
    assert result.report['invalid_ids_stripped'] == len(rows)
    assert all(len(item.evidence) == 1 for item in result.items)


def test_uncovered_comment_gets_its_own_analyst_review():
    rows = [ExtractionInfo(uuid.uuid4(), text, {}, 'negative', ())
            for text in ['Chart hangs', 'Unexpected charge']]
    prompts = []

    def analyst(prompt):
        prompts.append(prompt)
        ref = 'C2' if 'Final coverage check' in prompt else 'C1'
        return {'work_items': [{'title': 'Chart' if ref == 'C1' else 'Billing',
                                'type': 'bug', 'evidence_ids': [ref],
                                'evidence_quotes': {ref: 'Unexpected charge'}}]}

    result = generate(rows, [], template='$comments', analyst_llm=analyst, merge_llm=lambda _: {})
    assert len(prompts) == 2
    assert 'Unexpected charge' in prompts[1] and '"C1": ["Chart"]' in prompts[1]
    assert {item.title for item in result.items} == {'Chart', 'Billing'}


def test_wrong_feature_and_removed_citation_are_reconsidered_after_review():
    from app.features.analysis import FeatureSentiment

    rows = [
        ExtractionInfo(uuid.uuid4(), 'Transfers take five days', {}, 'negative',
                       (FeatureSentiment('orders', 'negative', 'low'),)),
        ExtractionInfo(uuid.uuid4(), 'The chart flickers', {}, 'negative',
                       (FeatureSentiment('charts', 'negative', 'high'),)),
    ]
    features = [{'key': 'orders', 'name': 'Order scheduling'}, {'key': 'charts', 'name': 'Charts'}]

    def propose(prompt):
        if 'Final coverage check' in prompt:
            assert 'Transfers take five days' in prompt
            return {'work_items': [
                {'title': 'Improve remittance speed', 'evidence_ids': ['C1'],
                 'evidence_quotes': {'C1': 'Transfers take five days'}},
                {'title': 'Invented remediation', 'evidence_ids': ['C1'],
                 'evidence_quotes': {'C1': 'Invented evidence'}},
            ]}
        if 'Transfers take five days' in prompt:
            return {'work_items': [{'title': 'Schedule market orders', 'evidence_ids': ['C1']}]}
        return {'work_items': [{'title': 'Fix chart flickering', 'evidence_ids': ['C2']}]}

    def verify(prompt):
        if 'Schedule market orders' in prompt:
            return {'items': [{'id': 0, 'assessment': 'needs_review', 'unrelated': [
                {'ref': 'C1', 'quote': 'Transfers take five days'}]}, {'id': 1, 'assessment': 'supported'}]}
        return {'items': [{'id': 0, 'assessment': 'supported'}]}

    result = generate(rows, features, template='$comments', analyst_llm=propose,
                      merge_llm=lambda _: {}, evidence_llm=verify)
    assert {item.title for item in result.items} == {'Improve remittance speed', 'Fix chart flickering'}
    action = next(item for item in result.items if item.title == 'Improve remittance speed')
    assert action.theme == '__unmapped__'
    assert action.evidence[0]['feedback_item_id'] == str(rows[0].feedback_item_id)


def test_global_recovery_can_add_a_verified_citation_to_an_existing_draft():
    rows = [ExtractionInfo(uuid.uuid4(), text, {}, 'negative', ())
            for text in ['Transfer takes five days', 'Transfer takes six days']]

    def propose(prompt):
        ref = 'C2' if 'Final coverage check' in prompt else 'C1'
        return {'citation_links' if ref == 'C2' else 'work_items': [{'title': 'Reduce transfer delays', 'type': 'improvement',
                                'description': 'Customers report slow transfers', 'evidence_ids': [ref],
                                'evidence_quotes': {ref: 'Transfer takes six days'}}]}

    result = generate(rows, [], template='$comments', analyst_llm=propose, merge_llm=lambda _: {})
    assert [item.title for item in result.items] == ['Reduce transfer delays']
    evidence = result.items[0].evidence
    ids = {ident for e in evidence for ident in [e['feedback_item_id'], *e['duplicate_ids']]}
    assert ids == {str(row.feedback_item_id) for row in rows}


def test_more_than_25_grounded_drafts_are_saved_and_paginated(wi, llm):
    comments = [{'text': f'I am still waiting for the refund for order number {i}. Please check what happened to the payment.'} for i in range(32)]
    run = wi.setup.start(wi.setup.paste(items=comments)).json()
    assert run['status'] == 'completed'

    def one_per_ref(key, rows):
        return [{'title': f'Issue {ref}', 'type': 'bug', 'severity': 'major', 'category': 'billing',
                 'evidence_ids': [ref]} for ref, text in rows]

    llm.analyst = one_per_ref
    story = wi.generated(run_id=run['id'])
    first = wi.items(userStoryId=story['id'], limit=25)
    second = wi.items(userStoryId=story['id'], limit=25, offset=25)
    assert first['total'] == story['workItemCount'] == 32
    assert story['report']['cappedDropped'] == 0
    items = first['items'] + second['items']
    assert len({item['id'] for item in items}) == 32
    assert {item['evidence'][0]['quote'] for item in items} == {row['text'] for row in comments}


def _by_feature(items: list[dict]) -> dict:
    return {i["featureKey"]: i for i in items}


def test_generation_creates_a_user_story_with_work_items_grounded_in_the_runs_comments(wi, llm, db):
    story = wi.generated()

    assert story["analysisRunId"] == wi.run["id"]
    assert story["title"] == f"Work items from {wi.run['name']}"
    assert story["workItemCount"] == 4
    assert story["completedAt"] is not None and story["error"] is None
    # Feature analysts, final coverage, merge and evidence verification are metered.
    assert sorted(k for k, _ in llm.analyst_prompts) == ["__unmapped__", "__unmapped__", "delivery_time", "ios_app", "refunds"]
    assert len(llm.merge_prompts) == 1
    assert story["report"]["llmCalls"] == 7
    assert story["report"]["featuresConsidered"] == 4 and story["report"]["comments"] == 6

    page = wi.items(userStoryId=story["id"])
    assert page["total"] == 4
    items = _by_feature(page["items"])
    assert set(items) == {"delivery_time", "refunds", "ios_app", None}

    # Evidence cites real feedback items of the run; quotes and attributes come from them, not the model.
    extractions = {e["feedbackItemId"]: e for e in wi.extractions()}
    for item in page["items"]:
        assert item["evidence"]
        for evidence in item["evidence"]:
            source = extractions[evidence["feedbackItemId"]]
            assert evidence["quote"] == source["text"][:200]
            assert evidence["attributes"] == source["attributes"]

    delivery = items["delivery_time"]
    assert sorted(e["quote"] for e in delivery["evidence"]) == sorted([FEEDBACK[0], FEEDBACK[3], FEEDBACK[5]])
    assert delivery["title"] == "Fix delivery_time"
    assert delivery["type"] == "bug"
    assert delivery["severity"] == "major"
    assert delivery["category"] == "reliability"
    assert delivery["tags"] == ["Delivery Time", "reliability"]
    assert delivery["status"] == "pending" and delivery["pushStatus"] == "not_pushed"
    assert delivery["external"] is None
    # Segments and priority are computed by code from the cited comments' attributes.
    assert delivery["affectedSegments"] == {"plans": {"Pro": 1}, "personas": {}, "platforms": {}, "avgRating": 1.0}
    breakdown = delivery["priorityBreakdown"]
    assert breakdown["nEvidence"] == 3
    assert breakdown["paidShare"] == round(1 / 3, 4)
    assert breakdown["lowRatingShare"] == round(1 / 3, 4)
    # Reach x severity: major (2.5) x 3 customers x segments 1 + 0.5/3 + 0.3/3 = 9.5 → high: 3 of the
    # run's 6 comments reach the High bar (3), not the 8 customers a Critical needs.
    assert breakdown["score"] == 9.5
    assert breakdown["customerCount"] == 3 and breakdown["totalComments"] == 6 and breakdown["reach"] == 0.5
    assert delivery["priority"] == "high"
    assert "3 customers cited this (50.0% of the 6 feedback comments" in breakdown["explanation"]
    assert "Ranked 1 of 4 in this generation" in breakdown["explanation"]
    # Reach and rank are on the item itself, and the list comes in impact order.
    assert delivery["customerCount"] == 3 and delivery["impactScore"] == 9.5 and delivery["impactRank"] == 1
    assert page["items"][0]["id"] == delivery["id"]
    assert [i["impactRank"] for i in page["items"]] == [1, 2, 3, 4]
    unmapped = items[None]
    assert [e["quote"] for e in unmapped["evidence"]] == [FEEDBACK[4]]
    assert unmapped["tags"] == ["reliability"]

    # The analyst saw each comment's context attributes, and only the comments of its feature.
    delivery_prompt = next(p for k, p in llm.analyst_prompts if k == "delivery_time")
    assert f"[plan: Pro | rating: 1] {FEEDBACK[0]}" in delivery_prompt
    assert FEEDBACK[1] not in delivery_prompt
    assert "Delivery Time (delivery_time)" in delivery_prompt

    rows = db.execute(
        text("SELECT task_type, count(*) FROM llm_usage WHERE project_id = :p AND task_type LIKE 'work_item%' GROUP BY task_type"),
        {"p": wi.setup.project.id},
    ).all()
    assert dict(rows) == {"work_item_generation": 5, "work_item_merge": 1, "work_item_evidence_review": 1}
    usage = wi.client.get("/api/v1/billing/usage", headers=workspace_headers(wi.setup.owner, wi.setup.workspace.id)).json()
    assert usage["workItemGeneration"]["used"] == 1


def test_citations_that_are_not_comments_of_the_feature_are_stripped_and_uncited_items_dropped(wi, llm):
    def analyst(key, comments):
        refs = [ref for ref, _ in comments]
        return [
            {"title": "Invented", "type": "bug", "category": "crash", "severity": "critical", "evidence_ids": ["C999"],
             "description": "Made up.", "acceptance_criteria": "-", "business_value": "-"},
            {"title": f"Real {key}", "type": "laser", "category": "nonsense", "severity": "apocalyptic",
             "evidence_ids": [*refs, "C999"], "description": "Grounded.", "acceptance_criteria": "Works.",
             "business_value": "-"},
        ]

    llm.analyst = analyst
    story = wi.generated()

    items = wi.items(userStoryId=story["id"])["items"]
    assert sorted(i["title"] for i in items) == sorted(f"Real {k}" for k in ("delivery_time", "refunds", "ios_app", "__unmapped__"))
    # Unknown vocabulary falls back: improvement → story, other, moderate.
    assert {(i["type"], i["category"], i["severity"]) for i in items} == {("story", "other", "moderate")}
    report = story["report"]
    assert report["droppedNoCitation"] == 4
    assert report["invalidIdsStripped"] == 8
    assert report["vocabFixes"] == 12


def test_semantic_merge_groups_combine_drafts_into_one_item(wi, llm):
    # Drafts arrive in feature order: delivery_time, refunds, ios_app, unmapped.
    llm.merge_groups = [[0, 1]]

    story = wi.generated()

    items = wi.items(userStoryId=story["id"])["items"]
    assert len(items) == 3
    merged = next(i for i in items if len(i["evidence"]) == 4)
    assert sorted(e["quote"] for e in merged["evidence"]) == sorted([FEEDBACK[0], FEEDBACK[1], FEEDBACK[3], FEEDBACK[5]])
    assert story["report"]["semanticMerges"][0]["kept"] == "Fix delivery_time"


def test_quota_exhausted_refuses_generation_and_creates_nothing(wi, llm, settings):
    settings(quota_work_items_per_month=0)

    resp = wi.generate()

    assert resp.status_code == 429
    assert resp.json()["error"]["code"] == "quota_exceeded"
    assert wi.client.get(f"{wi.url}/user-stories", headers=wi.headers()).json()["total"] == 0
    assert wi.items()["total"] == 0
    assert llm.analyst_prompts == []


def test_generation_is_refused_when_the_token_quota_is_used_up(wi, llm, settings):
    settings(quota_llm_tokens_per_month=0)

    resp = wi.generate()

    assert resp.status_code == 429
    assert resp.json()["error"]["details"]["kind"] == "llm_tokens"
    assert wi.client.get(f"{wi.url}/user-stories", headers=wi.headers()).json()["total"] == 0
    assert llm.analyst_prompts == []
    usage = wi.client.get("/api/v1/billing/usage", headers=workspace_headers(wi.setup.owner, wi.setup.workspace.id)).json()
    assert usage["workItemGeneration"]["used"] == 0


def test_a_run_that_has_not_finished_cannot_be_used(setup, llm, deferred_jobs):
    setup.add_features()
    run = setup.start(setup.paste()).json()
    assert run["status"] == "queued"

    resp = setup.client.post(f"{setup.url}/user-stories", headers=setup.headers(), json={"analysisRunId": run["id"]})

    assert resp.status_code == 422
    assert len(deferred_jobs.queued) == 1  # only the analysis run


def test_when_every_model_call_fails_the_story_fails_without_items(wi, llm):
    llm.analyst_status = 400

    resp = wi.generate()

    assert resp.status_code == 202
    story = resp.json()
    assert story["status"] == "failed"
    assert "every model call failed" in story["error"]
    assert story["workItemCount"] == 0
    assert wi.items()["total"] == 0


def test_the_generation_job_is_idempotent(wi, llm, deferred_jobs):
    resp = wi.generate()
    story = resp.json()
    assert story["status"] == "queued"
    assert deferred_jobs.queued == [("work_items.generate", {"user_story_id": story["id"]})]

    deferred_jobs.run_next()
    assert get_job("work_items.generate").handler({"user_story_id": story["id"]}) == {"status": "completed"}

    again = wi.client.get(f"{wi.url}/user-stories/{story['id']}", headers=wi.headers()).json()
    assert again["status"] == "completed" and again["workItemCount"] == 4
    assert len(llm.analyst_prompts) == 5


def test_user_stories_list_rename_and_delete(wi, llm):
    first = wi.generated()
    second = wi.generated(regenerate=True)
    url = f"{wi.url}/user-stories"

    page = wi.client.get(url, headers=wi.headers(), params={"analysisRunId": wi.run["id"]}).json()
    assert [s["id"] for s in page["items"]] == [second["id"], first["id"]]

    renamed = wi.client.patch(f"{url}/{first['id']}", headers=wi.headers(), json={"title": "  Q3 backlog "})
    assert renamed.status_code == 200 and renamed.json()["title"] == "Q3 backlog"

    assert wi.client.delete(f"{url}/{first['id']}", headers=wi.headers()).status_code == 204
    assert wi.client.get(f"{url}/{first['id']}", headers=wi.headers()).status_code == 404
    assert wi.items()["total"] == 4  # only the second story's items remain

    resp = wi.post("user-stories/bulk-delete", json={"ids": [second["id"], first["id"]]})
    assert resp.json() == {"deleted": [second["id"]], "notFound": [first["id"]]}
    assert wi.items()["total"] == 0


# --- Already generated / regenerate -------------------------------------------------------------


def test_generating_again_without_regenerate_is_refused(wi, llm):
    first = wi.generated()

    resp = wi.generate()

    assert resp.status_code == 409
    error = resp.json()["error"]
    assert error["code"] == "user_stories_already_generated"
    assert error["message"] == (
        'User stories were already generated for this analysis. Send {"regenerate": true} to generate them again.'
    )
    page = wi.client.get(f"{wi.url}/user-stories", headers=wi.headers(), params={"analysisRunId": wi.run["id"]}).json()
    assert [s["id"] for s in page["items"]] == [first["id"]]
    assert wi.items()["total"] == 4


def test_regenerate_true_generates_again(wi, llm):
    first = wi.generated()

    second = wi.generated(regenerate=True)

    assert second["id"] != first["id"] and second["workItemCount"] == 4
    assert wi.items(userStoryId=second["id"])["total"] == 4


def test_a_failed_generation_can_be_retried_without_regenerate(wi, llm):
    llm.analyst_status = 400
    assert wi.generate().json()["status"] == "failed"
    llm.analyst_status = 200

    assert wi.generated()["workItemCount"] == 4


@pytest.mark.parametrize("status", ["queued", "running"])
def test_a_generation_still_running_refuses_another_even_with_regenerate(wi, llm, deferred_jobs, db, status):
    story = wi.generate().json()
    assert story["status"] == "queued"
    db.execute(text("UPDATE user_stories SET status = :s WHERE id = :i"), {"s": status, "i": story["id"]})
    db.commit()

    for body in ({}, {"regenerate": True}):
        resp = wi.generate(**body)
        assert resp.status_code == 409
        assert resp.json()["error"]["code"] == "user_stories_generation_in_progress"
        assert resp.json()["error"]["message"] == "User stories are already being generated for this analysis."
    assert deferred_jobs.queued == [("work_items.generate", {"user_story_id": story["id"]})]

def test_coverage_links_second_issue_in_already_cited_comment():
    texts = ["Search misses attachments and comments.", "Comments never appear in search."]
    rows = [ExtractionInfo(uuid.uuid4(), text, {}, "negative", ()) for text in texts]

    def analyst(prompt):
        if "Final coverage check" in prompt:
            assert '"C1": ["Index attachments"]' in prompt
            return {"citation_links": [{"title": "Index comments", "evidence_ids": ["C1"],
                                        "evidence_quotes": {"C1": "misses attachments and comments"}}]}
        return {"work_items": [{"title": "Index attachments", "evidence_ids": ["C1"]},
                               {"title": "Index comments", "evidence_ids": ["C2"]}]}

    result = generate(rows, [], template="$comments", analyst_llm=analyst, merge_llm=lambda _: {})
    assert len(result.items) == 2
    item = next(item for item in result.items if item.title == "Index comments")
    assert {e["quote"] for e in item.evidence} == set(texts)
def test_conflicting_citation_links_cannot_create_a_draft_with_only_a_title():
    rows = [ExtractionInfo(uuid.uuid4(), text, meta, "negative", ())
            for text, meta in [("Door sticks", {}), ("Door sticks badly", {"store_id": "A"}),
                               ("Door sticks shut", {"store_id": "B"})]]

    def analyst(prompt):
        if "Final coverage check" in prompt:
            return {"citation_links": [{"title": "Repair door", "evidence_ids": [ref],
                                        "evidence_quotes": {ref: "Door sticks"}} for ref in ("C2", "C3")]}
        return {"work_items": [{"title": "Repair door", "description": "Repair the sticking door",
                                "evidence_ids": ["C1"]}]}

    result = generate(rows, [], template="$comments", analyst_llm=analyst, merge_llm=lambda _: {})
    assert len(result.items) == 1
    assert len(result.items[0].evidence) == 2


def test_final_merge_runs_after_a_distinct_recovered_draft_preserves_its_own_scope():
    rows = [ExtractionInfo(uuid.uuid4(), t, {}, "negative", ())
            for t in ("Can't edit a folder name", "Can't edit an export name")]

    def propose(prompt):
        recovery = "Final coverage check" in prompt
        ref = "C2" if recovery else "C1"
        return {"work_items": [{"title": "Allow editing names", "description": rows[int(ref[1:]) - 1].text,
                                "evidence_ids": [ref], "evidence_quotes": {ref: rows[int(ref[1:]) - 1].text}}]}

    comparisons = []

    def judge(prompt):
        comparisons.append(prompt)
        assert "folder name" in prompt and "export name" in prompt
        return {"merge_groups": []}

    result = generate(rows, [], template="$comments", analyst_llm=propose, merge_llm=judge,
                      evidence_llm=lambda _: {"items": [{"id": 0, "assessment": "supported"}]})
    assert len(comparisons) == 1 and len(result.items) == 2
    assert {item.description for item in result.items} == {r.text for r in rows}
