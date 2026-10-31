"""HTTP smoke tests for the ported work-items routes (FastAPI port).

Exercises the review queue, quality rules, list/update/remove and the V2
preview validation paths end-to-end against Postgres.
"""

import io
import uuid
from datetime import timedelta
from unittest import mock

from apis.db import utcnow
from authentication.models import UserAccount
from integrations.models import Organization, Project
from tests.base import DBTestCase
from tests.factories import create, get
from work_items.models import UserStory, WorkItemCandidate


class WorkItemRoutesSmokeTest(DBTestCase):
    def setUp(self):
        super().setUp()
        self.user = create(UserAccount, id="u-wi", email="wi@example.com", password="",
                           is_active=True, profile={"role": "admin"})
        org = create(Organization, id="org-wi", name="WI Co")
        self.project = create(Project, id="proj-wi", name="WI", user_id=self.user.id,
                              organization_id=org.id, status="active")
        self.story = create(UserStory, id="story-wi", project_id=self.project.id, user_id=self.user.id)
        self.client.force_authenticate(self.user)

    def _cand(self, **kw):
        values = dict(id=uuid.uuid4(), project_id=self.project.id, user_story_id=self.story.id,
                      title="A candidate", priority="medium")
        values.update(kw)
        return create(WorkItemCandidate, **values)

    def test_review_list_and_stats(self):
        self._cand(priority="low")
        self._cand(priority="high")
        self._cand(status="snoozed", snooze_until=utcnow() - timedelta(hours=1))
        self._cand(status="approved", status_changed_at=utcnow())

        resp = self.client.get("/api/work-items/review/", {"project_id": self.project.id})
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["data"]["count"], 3)
        self.assertEqual(resp.data["data"]["candidates"][0]["priority"], "high")

        resp = self.client.get("/api/work-items/review/", {"project_id": self.project.id, "status": "approved"})
        self.assertEqual(resp.data["data"]["count"], 1)

        resp = self.client.get("/api/work-items/review/stats/", {"project_id": self.project.id})
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["data"]["pending"], 3)

        resp = self.client.get("/api/work-items/review/")
        self.assertEqual(resp.status_code, 400)

    def test_dismiss_snooze_update(self):
        c = self._cand()
        resp = self.client.post("/api/work-items/review/dismiss/", {
            "candidate_id": str(c.id), "project_id": self.project.id, "reason": "duplicate"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(get(WorkItemCandidate, id=c.id).status, "dismissed")

        c2 = self._cand()
        resp = self.client.post("/api/work-items/review/snooze/", {
            "candidate_id": str(c2.id), "project_id": self.project.id, "snooze_days": 3}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        row = get(WorkItemCandidate, id=c2.id)
        self.assertEqual(row.status, "snoozed")
        self.assertIsNotNone(row.snooze_until)

        resp = self.client.put("/api/work-items/review/update/", {
            "candidate_id": str(c2.id), "project_id": self.project.id,
            "updates": {"title": "x" * 600}}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(len(get(WorkItemCandidate, id=c2.id).title), 500)

    def test_approve_without_project_config_skips_push(self):
        c = self._cand()
        with mock.patch("integrations.services.get_project_service") as gps:
            gps.return_value.get_project.return_value = None
            resp = self.client.post("/api/work-items/review/approve/", {
                "candidate_id": str(c.id), "project_id": self.project.id}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertIsNone(resp.data["data"]["push_result"])
        self.assertEqual(get(WorkItemCandidate, id=c.id).status, "approved")

    def test_unknown_candidate_and_bad_uuid(self):
        resp = self.client.post("/api/work-items/review/snooze/", {
            "candidate_id": str(uuid.uuid4()), "project_id": self.project.id, "snooze_days": 1}, format="json")
        self.assertEqual(resp.status_code, 404, resp.data)
        resp = self.client.post("/api/work-items/review/snooze/", {
            "candidate_id": "not-a-uuid", "project_id": self.project.id, "snooze_days": 1}, format="json")
        self.assertEqual(resp.status_code, 400, resp.data)

    def test_quality_rules_roundtrip_and_check(self):
        resp = self.client.post("/api/work-items/quality-rules/", {
            "project_id": self.project.id, "rules": {"require_tags": True}}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(resp.data["data"]["rules"]["require_tags"])
        resp = self.client.get("/api/work-items/quality-rules/", {"project_id": self.project.id})
        self.assertTrue(resp.data["data"]["rules"]["require_tags"])
        resp = self.client.post("/api/work-items/quality-check/", {
            "project_id": self.project.id, "work_items": [{"title": "t"}]}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["data"]["items_with_issues"], 1)

    def test_list_update_remove(self):
        c = self._cand(title="Old")
        for prefix in ("/api/work-items/", "/api/insights/work-items/"):
            resp = self.client.get(prefix, {"project_id": self.project.id})
            self.assertEqual(resp.status_code, 200, resp.data)
            self.assertEqual(len(resp.data["data"]["work_items"]), 1)

        resp = self.client.put(f"/api/work-items/{c.id}/update/", {
            "project_id": self.project.id, "title": "New", "status": "todo"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        row = get(WorkItemCandidate, id=c.id)
        self.assertEqual(row.title, "New")
        self.assertEqual(row.status, "pending")  # invalid status ignored

        resp = self.client.put("/api/insights/user-stories/remove-work-items/", {
            "project_id": self.project.id, "ids": [str(c.id), "bogus"]}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["data"]["result"]["removed_count"], 1)
        self.assertEqual(resp.data["data"]["result"]["failed_ids"], ["bogus"])
        self.assertIsNone(get(WorkItemCandidate, id=c.id))

    def test_repository_story_create_and_update(self):
        from work_items.repositories import WorkItemRepository

        repo = WorkItemRepository()
        wid = str(uuid.uuid4())
        doc = repo.create({"id": "story-2", "projectId": self.project.id, "userId": self.user.id,
                           "analysis_id": "an-1",
                           "work_items": [{"id": wid, "title": "T1", "foo": "bar"}, {"id": "wi_x", "title": "T2"}]})
        self.assertEqual(len(doc["work_items"]), 2)
        self.assertEqual(doc["projectId"], self.project.id)
        by_id = {w["title"]: w for w in doc["work_items"]}
        self.assertEqual(by_id["T1"]["id"], wid)
        self.assertEqual(by_id["T1"]["foo"], "bar")
        self.assertEqual(by_id["T2"]["analysis_id"], "an-1")

        doc = repo.upsert_by_id("story-2", self.project.id, {"title": "S", "work_items": [{"title": "T3"}]})
        self.assertEqual([w["title"] for w in doc["work_items"]], ["T3"])
        self.assertEqual(doc["title"], "S")
        self.assertEqual(repo.get_work_items_by_analysis_id("an-1")[0]["id"], "story-2")

    def test_generation_validation(self):
        with mock.patch("apis.core.throttling.WorkItemGenerationThrottle.allow_request", return_value=True):
            resp = self.client.post("/api/work-items/generate/", {"project_id": "p"}, format="json")
            self.assertEqual(resp.status_code, 400)
            resp = self.client.post("/api/insights/user-story-creation/", {"analysis_data": {"x": 1}}, format="json")
            self.assertEqual(resp.status_code, 400)

    def test_v2_preview_validation(self):
        resp = self.client.post("/api/work-items/v2/generate-preview/", {"rows": []}, format="json")
        self.assertEqual(resp.status_code, 400)
        txt = io.BytesIO(b"a,b\n1,2\n")
        txt.name = "x.txt"
        resp = self.client.post("/api/work-items/v2/generate-preview/", {"file": txt}, format="multipart")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.data["detail"], "Only .csv files are supported.")

        csv_file = io.BytesIO("﻿feedback_text,score\nslow app,1\n".encode("utf-8"))
        csv_file.name = "rows.csv"
        fake = mock.Mock()
        fake.to_dict.return_value = {"items": []}
        with mock.patch("work_items.v2.pipeline.run_v2_pipeline", return_value=fake) as run:
            resp = self.client.post("/api/work-items/v2/generate-preview/",
                                    {"file": csv_file, "company_name": "Acme"}, format="multipart")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(run.call_args[0][0], [{"feedback_text": "slow app", "score": "1"}])
        self.assertEqual(run.call_args[1]["company_name"], "Acme")

    def test_requires_auth_and_method(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get("/api/work-items/review/", {"project_id": "x"}).status_code, 401)
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get("/api/work-items/remove/").status_code, 405)
