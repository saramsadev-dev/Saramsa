from unittest import TestCase

from authentication.models import UserAccount
from billing.models import BillingProfile, UsageRecord
from billing.quota import (
    QuotaExceeded,
    _current_period as current_period,
    check_quota,
    record_usage,
)
from billing.services import StripeBillingService
from integrations.models import Organization, OrganizationMembership
from tests.factories import count, create, get


def _make_user(user_id: str, email: str, active_org_id: str) -> UserAccount:
    return create(UserAccount, id=user_id,
        email=email,
        password="x",
        first_name="Billing",
        last_name="User",
        profile={"role": "user", "active_organization_id": active_org_id},
    )


class WorkspaceScopedBillingTest(TestCase):
    def test_subscription_status_is_shared_by_active_workspace(self) -> None:
        org = create(Organization, id="org-bill", name="Acme", slug="acme")
        admin_one = _make_user("u1", "one@example.com", org.id)
        admin_two = _make_user("u2", "two@example.com", org.id)
        create(OrganizationMembership, id="m1", organization_id=org.id, user_id=admin_one.id, role="owner", status="active")
        create(OrganizationMembership, id="m2", organization_id=org.id, user_id=admin_two.id, role="admin", status="active")

        create(BillingProfile, user_id=admin_one.id,
            organization_id=org.id,
            stripe_subscription_id="sub_123",
            subscription_status="active",
        )

        status = StripeBillingService().get_subscription_status(admin_two.id)
        self.assertTrue(status["has_subscription"])
        self.assertEqual(status["status"], "active")

    def test_profile_creation_is_per_workspace_not_per_user(self) -> None:
        org = create(Organization, id="org-scope", name="Scope", slug="scope")
        admin_one = _make_user("u1", "one@example.com", org.id)
        admin_two = _make_user("u2", "two@example.com", org.id)
        create(OrganizationMembership, id="m1", organization_id=org.id, user_id=admin_one.id, role="owner", status="active")
        create(OrganizationMembership, id="m2", organization_id=org.id, user_id=admin_two.id, role="admin", status="active")

        service = StripeBillingService()
        profile_one = service._get_or_create_profile(admin_one.id)
        profile_two = service._get_or_create_profile(admin_two.id)

        self.assertEqual(profile_one.id, profile_two.id)
        self.assertEqual(count(BillingProfile, organization_id=org.id), 1)


class QuotaChargesProjectOrgTest(TestCase):
    """Verify that explicit organization_id wins over the user's active org.

    This is the central guarantee of the org-scoped quota refactor: when a
    user runs analysis on a project owned by org A while their active
    workspace is org B, the charge must land on org A. Otherwise quota
    enforcement is decoupled from the project being acted on.
    """

    def setUp(self) -> None:
        self.org_a = create(Organization, id="org-a", name="OrgA", slug="org-a")
        self.org_b = create(Organization, id="org-b", name="OrgB", slug="org-b")
        # User's active workspace is B but the project belongs to A.
        self.user = _make_user("u-cross", "cross@example.com", self.org_b.id)
        create(OrganizationMembership, id="m-cross-a", organization_id=self.org_a.id, user_id=self.user.id, role="member", status="active",
        )
        create(OrganizationMembership, id="m-cross-b", organization_id=self.org_b.id, user_id=self.user.id, role="member", status="active",
        )

    def test_record_usage_with_organization_id_charges_that_org(self) -> None:
        record_usage(self.user.id, "analysis", organization_id=self.org_a.id)

        self.assertTrue(
            count(UsageRecord, organization_id=self.org_a.id, period=current_period()) > 0
        )
        self.assertFalse(
            count(UsageRecord, organization_id=self.org_b.id, period=current_period()) > 0
        )

    def test_record_usage_without_organization_id_falls_back_to_active_org(self) -> None:
        record_usage(self.user.id, "analysis")

        self.assertTrue(
            count(UsageRecord, organization_id=self.org_b.id, period=current_period()) > 0
        )
        self.assertFalse(
            count(UsageRecord, organization_id=self.org_a.id, period=current_period()) > 0
        )

    def test_check_quota_enforces_against_explicit_org_limit(self) -> None:
        # OrgA has its limit override at 1; OrgB has no override and uses the env default.
        create(BillingProfile, user_id=self.user.id,
            organization_id=self.org_a.id,
            metadata_={"quota_overrides": {"analysis_limit": 1}},
        )
        create(UsageRecord, organization_id=self.org_a.id, period=current_period(), analysis_count=1,
        )

        # Charging org A should hit the override and raise.
        with self.assertRaises(QuotaExceeded) as ctx:
            check_quota(self.user.id, "analysis", organization_id=self.org_a.id)
        self.assertEqual(ctx.exception.limit, 1)

        # Charging org B should not raise — its quota is independent.
        check_quota(self.user.id, "analysis", organization_id=self.org_b.id)
