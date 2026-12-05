"""Reviewing and editing work items over HTTP: approve / dismiss / snooze (expiry derived when
reading), merge, bulk approve, bulk delete, edits, stats, quality rules and access."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import text

from app.core.db import utcnow


def _ids(page: dict) -> list[str]:
    return [i["id"] for i in page["items"]]


def test_approve_dismiss_and_snooze_change_the_status_and_stats(wi):
    wi.generated()
    a, b, c, d = _ids(wi.items())

    approved = wi.post(f"work-items/{a}/approve")
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"
    assert approved.json()["statusChangedById"] == str(wi.setup.owner.id)

    dismissed = wi.post(f"work-items/{b}/dismiss", json={"reason": "already_known"}).json()
    assert dismissed["status"] == "dismissed" and dismissed["dismissReason"] == "already_known"
    assert wi.post(f"work-items/{c}/dismiss", json={"reason": "bored"}).status_code == 422

    snoozed = wi.post(f"work-items/{c}/snooze", json={"days": 3}).json()
    assert snoozed["status"] == "snoozed"
    assert snoozed["snoozedUntil"] is not None

    assert wi.items(status="pending")["total"] == 1
    assert _ids(wi.items(status="snoozed")) == [c]
    stats = wi.client.get(f"{wi.url}/work-items/stats", headers=wi.headers()).json()
    assert stats == {"pending": 1, "snoozed": 1, "approved": 1, "dismissed": 1, "approvedThisWeek": 1, "dismissedThisWeek": 1}

    # Approving a dismissed item clears the dismissal.
    again = wi.post(f"work-items/{b}/approve").json()
    assert again["status"] == "approved" and again["dismissReason"] is None
    assert wi.item(d).json()["status"] == "pending"


def test_reopen_puts_a_removed_item_back_to_pending(wi, db):
    wi.generated()
    a, b, c, d = _ids(wi.items())
    wi.post(f"work-items/{a}/dismiss", json={"reason": "duplicate"})
    wi.post(f"work-items/{b}/snooze", json={"days": 3})
    wi.post(f"work-items/{c}/approve")

    reopened = wi.post(f"work-items/{a}/reopen")
    assert reopened.status_code == 200, reopened.text
    body = reopened.json()
    assert body["status"] == "pending" and body["dismissReason"] is None
    assert body["statusChangedById"] == str(wi.setup.owner.id) and body["statusChangedAt"] is not None
    snoozed = wi.post(f"work-items/{b}/reopen").json()
    assert snoozed["status"] == "pending" and snoozed["snoozedUntil"] is None
    assert wi.post(f"work-items/{c}/reopen").json()["status"] == "pending"
    assert wi.items(status="pending")["total"] == 4

    db.execute(text("UPDATE work_items SET status = 'approved', push_status = 'pushed' WHERE id = :id"), {"id": c})
    db.commit()
    assert wi.post(f"work-items/{c}/reopen").status_code == 409
    assert wi.item(c).json()["status"] == "approved"

    wi.post("work-items/merge", json={"sourceId": d, "targetId": a})
    assert wi.post(f"work-items/{d}/reopen").status_code == 409


def test_an_elapsed_snooze_reads_as_pending_without_any_sweep(wi, db):
    wi.generated()
    item_id = _ids(wi.items())[0]
    wi.post(f"work-items/{item_id}/snooze", json={"days": 1})
    assert wi.item(item_id).json()["status"] == "snoozed"

    db.execute(text("UPDATE work_items SET snoozed_until = :t WHERE id = :id"), {"t": utcnow() - timedelta(minutes=1), "id": item_id})
    db.commit()

    assert wi.item(item_id).json()["status"] == "pending"
    assert item_id in _ids(wi.items(status="pending"))
    assert wi.items(status="snoozed")["total"] == 0
    stats = wi.client.get(f"{wi.url}/work-items/stats", headers=wi.headers()).json()
    assert stats["pending"] == 4 and stats["snoozed"] == 0
    # Nothing rewrote the row: "pending" is how it reads.
    assert db.scalar(text("SELECT status FROM work_items WHERE id = :id"), {"id": item_id}) == "snoozed"


def test_merging_moves_the_evidence_and_hides_the_source(wi):
    wi.generated()
    items = {i["featureKey"]: i for i in wi.items()["items"]}
    source, target = items["refunds"], items["delivery_time"]

    resp = wi.post("work-items/merge", json={"sourceId": source["id"], "targetId": target["id"]})

    assert resp.status_code == 200, resp.text
    merged = resp.json()
    assert merged["id"] == target["id"]
    assert {e["feedbackItemId"] for e in merged["evidence"]} == {
        e["feedbackItemId"] for e in [*source["evidence"], *target["evidence"]]
    }
    absorbed = wi.item(source["id"]).json()
    assert absorbed["status"] == "merged" and absorbed["mergedIntoId"] == target["id"]
    assert source["id"] not in _ids(wi.items())
    assert _ids(wi.items(status="merged")) == [source["id"]]

    assert wi.post("work-items/merge", json={"sourceId": source["id"], "targetId": target["id"]}).status_code == 409
    assert wi.post("work-items/merge", json={"sourceId": target["id"], "targetId": target["id"]}).status_code == 422
    assert wi.post(f"work-items/{source['id']}/approve").status_code == 409


def test_bulk_approve_approves_the_selection(wi):
    wi.generated()
    a, b, c, _ = _ids(wi.items())
    missing = "00000000-0000-0000-0000-000000000000"

    resp = wi.post("work-items/bulk-approve", json={"ids": [a, c, missing]})

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [i["id"] for i in body["items"]] == [a, c]
    assert {i["status"] for i in body["items"]} == {"approved"}
    assert body["notFound"] == [missing]
    assert wi.item(b).json()["status"] == "pending"


def test_bulk_delete_removes_only_the_selected_items(wi, make_user, make_workspace, make_project):
    first = wi.generated()
    second = wi.generated(regenerate=True)
    first_ids = _ids(wi.items(userStoryId=first["id"]))
    second_ids = _ids(wi.items(userStoryId=second["id"]))
    selected = first_ids[:2]

    resp = wi.post("work-items/bulk-delete", json={"ids": selected})

    assert resp.status_code == 200, resp.text
    assert resp.json() == {"deleted": selected, "notFound": []}
    assert sorted(_ids(wi.items())) == sorted(first_ids[2:] + second_ids)
    assert wi.client.get(f"{wi.url}/user-stories/{first['id']}", headers=wi.headers()).json()["workItemCount"] == 2

    # An id of another project's item is reported, never deleted.
    other_owner = make_user()
    other = make_project(make_workspace(other_owner).id, other_owner)
    resp = wi.client.post(f"/api/v1/projects/{other.id}/work-items/bulk-delete", headers=wi.headers(other_owner), json={"ids": [second_ids[0]]})
    assert resp.json() == {"deleted": [], "notFound": [second_ids[0]]}
    assert wi.item(second_ids[0]).status_code == 200

    assert wi.post("work-items/bulk-delete", json={"ids": []}).status_code == 422


def test_an_edit_persists_every_edited_field(wi):
    wi.generated()
    item_id = _ids(wi.items())[0]
    edits = {
        "title": "Couriers get lost on the way",
        "description": "Orders reach customers late because couriers get lost.",
        "acceptanceCriteria": "- Couriers get turn-by-turn directions\n- Late deliveries drop",
        "businessValue": "Late deliveries are the top complaint.",
        "effort": "5",
        "type": "story",
        "priority": "critical",
        "featureKey": "refunds",
        "tags": ["logistics", " couriers ", "logistics"],
    }

    resp = wi.client.patch(f"{wi.url}/work-items/{item_id}", headers=wi.headers(), json=edits)

    assert resp.status_code == 200, resp.text
    stored = wi.item(item_id).json()
    expected = {**edits, "tags": ["logistics", "couriers"]}
    assert {k: stored[k] for k in edits} == expected
    assert stored["status"] == "pending"

    # A partial edit leaves the rest alone; nonsense is refused.
    wi.client.patch(f"{wi.url}/work-items/{item_id}", headers=wi.headers(), json={"effort": "8"})
    assert wi.item(item_id).json()["title"] == edits["title"]
    assert wi.client.patch(f"{wi.url}/work-items/{item_id}", headers=wi.headers(), json={"type": "epic"}).status_code == 422
    assert wi.client.patch(f"{wi.url}/work-items/{item_id}", headers=wi.headers(), json={"title": "  "}).status_code == 422
    assert wi.client.patch(f"{wi.url}/work-items/{item_id}", headers=wi.headers(), json={"priority": None}).status_code == 422
    # An unknown field fails loudly instead of "saving" nothing (prod #124: `acceptance`).
    assert wi.client.patch(f"{wi.url}/work-items/{item_id}", headers=wi.headers(), json={"acceptance": "x"}).status_code == 422
    assert wi.item(item_id).json()["acceptanceCriteria"] == edits["acceptanceCriteria"]


def test_delete_one_item(wi):
    wi.generated()
    item_id = _ids(wi.items())[0]
    assert wi.client.delete(f"{wi.url}/work-items/{item_id}", headers=wi.headers()).status_code == 204
    assert wi.item(item_id).status_code == 404
    assert wi.items()["total"] == 3


def test_filters_by_feature_and_priority_order(wi):
    wi.generated()
    page = wi.items(featureKey="refunds")
    assert [i["featureKey"] for i in page["items"]] == ["refunds"]
    ranks = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    priorities = [i["priority"] for i in wi.items()["items"]]
    assert priorities == sorted(priorities, key=ranks.__getitem__)


def test_the_list_is_in_impact_order_and_items_carry_reach_and_rank(wi, db):
    wi.generated()
    a, b, c, d = _ids(wi.items())
    # Same priority for all, different impact scores and evidence; one item from before reach
    # existed (no score, evidence with a duplicates count but no duplicate ids).
    scores = {a: 3.0, b: 40.0, c: 12.5}
    for item_id, score in scores.items():
        db.execute(text("UPDATE work_items SET priority = 'high', priority_breakdown = jsonb_set(jsonb_set(priority_breakdown, '{score}', to_jsonb(CAST(:s AS float))), '{customer_count}', '3') WHERE id = :id"),
                   {"s": score, "id": item_id})
    db.execute(text("UPDATE work_items SET priority = 'high', priority_breakdown = '{}'::jsonb, evidence = CAST(:e AS jsonb) WHERE id = :id"),
               {"id": d, "e": '[{"feedback_item_id": "00000000-0000-0000-0000-000000000001", "quote": "q", "duplicates": 2},'
                              ' {"feedback_item_id": "00000000-0000-0000-0000-000000000002", "quote": "r",'
                              ' "duplicate_ids": ["00000000-0000-0000-0000-000000000003"]}]'})
    db.commit()

    page = wi.items()
    assert _ids(page) == [b, c, a, d]  # priority, then impact score (highest first); none last
    assert [i["impactRank"] for i in page["items"]] == [1, 2, 3, 4]
    assert [i["impactScore"] for i in page["items"]] == [40.0, 12.5, 3.0, 0.0]
    assert page["items"][3]["customerCount"] == 5  # 2 quotes + 1 listed copy + 2 counted copies
    assert all(i["customerCount"] >= 1 for i in page["items"])

    # The detail carries the same rank; a priority edit moves an item in the order.
    assert wi.item(c).json()["impactRank"] == 2
    assert wi.client.patch(f"{wi.url}/work-items/{a}", headers=wi.headers(), json={"priority": "critical"}).status_code == 200
    assert _ids(wi.items()) == [a, b, c, d]
    assert wi.item(a).json()["impactRank"] == 1
    # The second page continues the order and the ranks.
    second = wi.items(limit=2, offset=2)
    assert _ids(second) == [c, d] and [i["impactRank"] for i in second["items"]] == [3, 4]


def test_within_a_priority_more_customers_come_first(wi, db):
    wi.generated()
    a, b, c, _ = _ids(wi.items())
    # A severe issue few report scores higher than a moderate one many report; at the same
    # priority, the one more customers report comes first.
    for item_id, score, customers in ((a, 30.0, 4), (b, 19.5, 13), (c, 30.0, 13)):
        db.execute(text("UPDATE work_items SET priority = 'critical', priority_breakdown = jsonb_set(jsonb_set(priority_breakdown, '{score}', to_jsonb(CAST(:s AS float))), '{customer_count}', to_jsonb(CAST(:n AS int))) WHERE id = :id"),
                   {"s": score, "n": customers, "id": item_id})
    db.commit()

    assert _ids(wi.items())[:3] == [c, b, a]  # customers, then impact score on a tie


def test_a_manual_merge_updates_the_customer_count_the_order_uses(wi, db):
    wi.generated()
    a, b, *_ = _ids(wi.items())
    before = wi.item(a).json()["customerCount"]
    resp = wi.client.post(f"{wi.url}/work-items/merge", headers=wi.headers(), json={"sourceId": b, "targetId": a})
    assert resp.status_code == 200, resp.text
    merged = wi.item(a).json()
    assert merged["customerCount"] >= before
    assert merged["priorityBreakdown"]["customerCount"] == merged["customerCount"]


def test_filters_by_analysis_run_across_its_generations(wi):
    first = wi.generated()
    run_items = wi.items(analysisRunId=wi.run["id"])
    assert run_items["total"] == wi.items()["total"] > 0
    assert {i["userStoryId"] for i in run_items["items"]} == {first["id"]}

    # A second analysis run and its own generation: each run's filter sees only its items.
    resp = wi.setup.start(wi.setup.paste(items=[{"text": t} for t in ("Refunds take weeks", "Search is broken")]))
    assert resp.status_code == 202, resp.text
    other_run = resp.json()
    other = wi.generate(run_id=other_run["id"])
    assert other.status_code == 202, other.text
    other_items = wi.items(analysisRunId=other_run["id"])
    assert {i["userStoryId"] for i in other_items["items"]} <= {other.json()["id"]}
    assert set(_ids(other_items)).isdisjoint(_ids(wi.items(analysisRunId=wi.run["id"])))
    assert wi.items(analysisRunId=wi.run["id"])["total"] == run_items["total"]

    # An unknown run has no items; a malformed id is a validation error.
    assert wi.items(analysisRunId="00000000-0000-0000-0000-000000000000")["total"] == 0
    bad = wi.client.get(f"{wi.url}/work-items", headers=wi.headers(), params={"analysisRunId": "nope"})
    assert bad.status_code == 422


def test_quality_rules_and_quality_check(wi):
    wi.generated()
    item_id = _ids(wi.items())[0]
    url = f"{wi.url}/work-item-quality-rules"

    assert wi.client.get(url, headers=wi.headers()).json() == {
        "requireAcceptanceCriteria": True, "minAcceptanceCriteriaLength": 20, "requirePriority": True,
        "requireTags": False, "minDescriptionLength": 30, "allowPushWithWarnings": False,
    }
    check = wi.post("work-items/quality-check", json={"ids": [item_id]}).json()
    assert check == {"totalItems": 1, "itemsWithIssues": 0, "issues": [], "allowPushWithWarnings": False}

    saved = wi.client.put(url, headers=wi.headers(), json={"minDescriptionLength": 500, "allowPushWithWarnings": True})
    assert saved.status_code == 200, saved.text
    assert saved.json()["minDescriptionLength"] == 500
    assert wi.client.get(url, headers=wi.headers()).json()["allowPushWithWarnings"] is True

    check = wi.post("work-items/quality-check", json={"ids": [item_id]}).json()
    assert check["itemsWithIssues"] == 1
    assert [i["code"] for i in check["issues"][0]["issues"]] == ["description_too_short"]
    assert wi.post("work-items/quality-check", json={"ids": ["00000000-0000-0000-0000-000000000000"]}).status_code == 404


def test_viewers_read_but_cannot_change_anything(wi, make_user, add_member, add_project_member):
    story = wi.generated()
    item_id = _ids(wi.items())[0]
    viewer = make_user()
    add_member(wi.setup.workspace.id, viewer, "member")
    add_project_member(wi.setup.project.id, viewer, "viewer")

    assert wi.items(user=viewer)["total"] == 4
    assert wi.item(item_id, user=viewer).status_code == 200
    for path in ("work-items/stats", "work-item-quality-rules", f"user-stories/{story['id']}", "user-stories"):
        assert wi.client.get(f"{wi.url}/{path}", headers=wi.headers(viewer)).status_code == 200, path
    assert wi.post("work-items/quality-check", user=viewer, json={"ids": [item_id]}).status_code == 200

    forbidden = [
        ("post", "user-stories", {"analysisRunId": wi.run["id"]}),
        ("patch", f"user-stories/{story['id']}", {"title": "x"}),
        ("delete", f"user-stories/{story['id']}", None),
        ("post", "user-stories/bulk-delete", {"ids": [story["id"]]}),
        ("patch", f"work-items/{item_id}", {"title": "x"}),
        ("delete", f"work-items/{item_id}", None),
        ("post", f"work-items/{item_id}/approve", None),
        ("post", f"work-items/{item_id}/dismiss", {"reason": "duplicate"}),
        ("post", f"work-items/{item_id}/snooze", {"days": 1}),
        ("post", f"work-items/{item_id}/reopen", None),
        ("post", "work-items/bulk-approve", {"ids": [item_id]}),
        ("post", "work-items/bulk-delete", {"ids": [item_id]}),
        ("post", "work-items/merge", {"sourceId": item_id, "targetId": item_id}),
        ("post", f"work-items/{item_id}/push", {}),
        ("post", "work-items/push", {"ids": [item_id]}),
        ("put", "work-item-quality-rules", {}),
    ]
    for method, path, body in forbidden:
        kwargs = {"json": body} if body is not None else {}
        resp = wi.client.request(method.upper(), f"{wi.url}/{path}", headers=wi.headers(viewer), **kwargs)
        assert resp.status_code == 403, (method, path, resp.status_code)
    assert wi.item(item_id).json()["status"] == "pending"


def test_work_items_of_another_project_are_not_found(wi, make_project):
    story = wi.generated()
    item_id = _ids(wi.items())[0]
    # A second project the same owner can edit: the first project's ids don't exist there.
    other = make_project(wi.setup.workspace.id, wi.setup.owner, name="Other")
    base = f"/api/v1/projects/{other.id}"
    headers = wi.headers()

    assert wi.client.get(f"{base}/work-items/{item_id}", headers=headers).status_code == 404
    assert wi.client.patch(f"{base}/work-items/{item_id}", headers=headers, json={"title": "x"}).status_code == 404
    assert wi.client.post(f"{base}/work-items/{item_id}/approve", headers=headers).status_code == 404
    assert wi.client.post(f"{base}/work-items/{item_id}/reopen", headers=headers).status_code == 404
    assert wi.client.post(f"{base}/work-items/{item_id}/push", headers=headers, json={}).status_code == 404
    assert wi.client.get(f"{base}/user-stories/{story['id']}", headers=headers).status_code == 404
    assert wi.client.get(f"{base}/work-items", headers=headers).json()["total"] == 0
    # Nor can another project's run be used to generate.
    resp = wi.client.post(f"{base}/user-stories", headers=headers, json={"analysisRunId": wi.run["id"]})
    assert resp.status_code == 404
    assert wi.item(item_id).json()["status"] == "pending"
