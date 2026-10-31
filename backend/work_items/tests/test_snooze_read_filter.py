"""Snooze expiry is derived at read time, not swept by a nightly job.

The old design wrote ``status='snoozed'`` plus a ``snooze_until`` date and
relied on a celery-beat task at 09:00 UTC to flip elapsed rows back to
'pending'. Production telemetry showed that task reporting "Unsnoozed 0
candidates" every day for 30 days, and the design had a real defect: a snooze
expiring at 09:01 stayed invisible for 23 hours.

``WorkItemRepository.effective_status_q`` replaces it — an elapsed snooze *is*
pending, computed per query. These tests pin the three cases that matter and,
critically, that the queue and the status counts agree.
"""

import uuid
from datetime import timedelta

from sqlalchemy import select

from apis.db import session_scope, utcnow
from authentication.models import UserAccount
from integrations.models import Organization, Project
from tests.base import DBTestCase
from tests.factories import create, get
from work_items.models import WorkItemCandidate
from work_items.repositories import WorkItemRepository


class SnoozeReadFilterTest(DBTestCase):
    def setUp(self):
        super().setUp()
        self.user = create(UserAccount, id="u-snooze-1", email="snooze@example.com", is_active=True)
        self.org = create(Organization, id="org-snooze-1", name="Snooze Co")
        self.project = create(
            Project, id="proj-snooze-1", name="Snooze Project",
            user_id=self.user.id, organization_id=self.org.id, status="active",
        )
        self.repo = WorkItemRepository()
        self.now = utcnow()

    def _candidate(self, cid, status, snooze_until=None):
        return create(
            WorkItemCandidate,
            id=uuid.UUID(cid), project_id=self.project.id, title=f"candidate {cid}",
            status=status, snooze_until=snooze_until,
        )

    # -- the three states -------------------------------------------------

    def test_elapsed_snooze_appears_in_the_pending_queue(self):
        self._candidate("11111111-1111-1111-1111-111111111111", "snoozed",
                        self.now - timedelta(hours=1))

        pending = self.repo.get_candidates_by_status(str(self.project.id), "pending")

        self.assertEqual(len(pending), 1)
        # No sweep ran. The row is still status='snoozed' in the column —
        # "pending" is a property of the query, not of the stored value.
        self.assertEqual(
            get(WorkItemCandidate, id=uuid.UUID("11111111-1111-1111-1111-111111111111")).status,
            "snoozed",
        )

    def test_future_snooze_stays_out_of_the_pending_queue(self):
        self._candidate("22222222-2222-2222-2222-222222222222", "snoozed",
                        self.now + timedelta(days=3))

        pending = self.repo.get_candidates_by_status(str(self.project.id), "pending")
        snoozed = self.repo.get_candidates_by_status(str(self.project.id), "snoozed")

        self.assertEqual(pending, [])
        self.assertEqual(len(snoozed), 1)

    def test_snoozed_with_no_wake_date_never_wakes_on_its_own(self):
        # Nothing would ever make this row due, so treating it as pending
        # would resurface an item the reviewer deliberately parked.
        self._candidate("33333333-3333-3333-3333-333333333333", "snoozed", None)

        pending = self.repo.get_candidates_by_status(str(self.project.id), "pending")
        snoozed = self.repo.get_candidates_by_status(str(self.project.id), "snoozed")

        self.assertEqual(pending, [])
        self.assertEqual(len(snoozed), 1)

    def test_plain_pending_is_unaffected(self):
        self._candidate("44444444-4444-4444-4444-444444444444", "pending")

        pending = self.repo.get_candidates_by_status(str(self.project.id), "pending")

        self.assertEqual(len(pending), 1)

    def test_other_statuses_are_matched_exactly(self):
        self._candidate("55555555-5555-5555-5555-555555555555", "approved")

        approved = self.repo.get_candidates_by_status(str(self.project.id), "approved")
        pending = self.repo.get_candidates_by_status(str(self.project.id), "pending")

        self.assertEqual(len(approved), 1)
        self.assertEqual(pending, [])

    # -- the invariant that made this worth centralising ------------------

    def test_queue_and_status_counts_agree(self):
        # One of each: due, not yet due, plainly pending.
        self._candidate("66666666-6666-6666-6666-666666666666", "snoozed",
                        self.now - timedelta(minutes=1))   # due
        self._candidate("77777777-7777-7777-7777-777777777777", "snoozed",
                        self.now + timedelta(days=1))      # sleeping
        self._candidate("88888888-8888-8888-8888-888888888888", "pending")

        counts = self.repo.get_status_counts(
            str(self.project.id), week_start=self.now - timedelta(days=7))
        queue = self.repo.get_candidates_by_status(str(self.project.id), "pending")

        # The count on the card and the length of the list are the same
        # number because both route through effective_status_q. Counting on
        # the raw column would say 1 here while the list showed 2.
        self.assertEqual(counts["pending"], 2)
        self.assertEqual(len(queue), 2)
        self.assertEqual(counts["snoozed"], 1)

    def test_boundary_exactly_now_counts_as_due(self):
        # snooze_until <= now. An item due this instant should surface rather
        # than wait for the next query.
        moment = utcnow()
        self._candidate("99999999-9999-9999-9999-999999999999", "snoozed", moment)

        q = WorkItemRepository.effective_status_q("pending", now=moment)

        with session_scope() as s:
            exists = s.scalar(select(select(WorkItemCandidate.id).where(q).exists()))
        self.assertTrue(exists)
