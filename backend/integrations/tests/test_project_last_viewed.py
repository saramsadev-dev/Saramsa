from datetime import timedelta

from apis.db import utcnow
from authentication.models import UserAccount
from integrations.models import (
    Organization,
    OrganizationMembership,
    Project,
    ProjectLastViewed,
)
from integrations.services.project_service import ProjectService
from tests.base import DBTestCase
from tests.factories import count, create


class ProjectLastViewedOrderingTest(DBTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = create(
            UserAccount,
            id="u-owner",
            email="owner@example.com",
            password="x",
            profile={"role": "user", "active_organization_id": "org-1"},
        )
        create(Organization, id="org-1", name="Acme", slug="acme")
        create(
            OrganizationMembership,
            id="mem-owner", organization_id="org-1", user_id=self.user.id, role="owner", status="active",
        )

        now = utcnow()
        self.old = create(
            Project,
            id="proj-old", user_id=self.user.id, organization_id="org-1",
            name="Old", description="", status="active", external_links=[],
            created_at=now - timedelta(days=2),
        )
        self.new = create(
            Project,
            id="proj-new", user_id=self.user.id, organization_id="org-1",
            name="New", description="", status="active", external_links=[],
            created_at=now - timedelta(days=1),
        )
        self.service = ProjectService()

    def test_default_order_is_newest_created_first(self) -> None:
        projects = self.service.get_projects_by_user(self.user.id, organization_id="org-1")
        self.assertEqual([p["id"] for p in projects], ["proj-new", "proj-old"])
        self.assertIsNone(projects[0]["lastViewedAt"])

    def test_viewed_project_floats_to_top(self) -> None:
        self.assertTrue(self.service.mark_project_viewed("proj-old", self.user.id))
        projects = self.service.get_projects_by_user(self.user.id, organization_id="org-1")
        self.assertEqual([p["id"] for p in projects], ["proj-old", "proj-new"])
        self.assertIsNotNone(projects[0]["lastViewedAt"])

    def test_most_recently_viewed_wins(self) -> None:
        create(
            ProjectLastViewed,
            project_id=self.old.id, user_id=self.user.id, viewed_at=utcnow() - timedelta(hours=1),
        )
        create(
            ProjectLastViewed,
            project_id=self.new.id, user_id=self.user.id, viewed_at=utcnow(),
        )
        projects = self.service.get_projects_by_user(self.user.id, organization_id="org-1")
        self.assertEqual([p["id"] for p in projects], ["proj-new", "proj-old"])

    def test_mark_viewed_is_idempotent_upsert(self) -> None:
        self.assertTrue(self.service.mark_project_viewed("proj-old", self.user.id))
        self.assertTrue(self.service.mark_project_viewed("proj-old", self.user.id))
        self.assertEqual(
            count(ProjectLastViewed, user_id=self.user.id, project_id="proj-old"), 1
        )

    def test_mark_viewed_denies_inaccessible_project(self) -> None:
        stranger = create(
            UserAccount,
            id="u-stranger", email="s@example.com", password="x",
            profile={"role": "user", "active_organization_id": "org-2"},
        )
        self.assertFalse(self.service.mark_project_viewed("proj-old", stranger.id))
        self.assertEqual(
            count(ProjectLastViewed, user_id=stranger.id, project_id="proj-old"), 0
        )
