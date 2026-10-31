"""Seed identical fixture data into a database for the Django ↔ FastAPI parity run.

    python scripts/parity/seed.py <database_url>

Everything is deterministic (fixed ids, timestamps and password hashes) so the
two servers start from byte-identical state.
"""

from __future__ import annotations

import base64
import hashlib
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

from cryptography.fernet import Fernet
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

T0 = datetime(2026, 10, 1, 9, 0, 0, tzinfo=timezone.utc)
SECRET_KEY = os.environ.get("PARITY_SECRET_KEY", "parity-secret-key")
PASSWORD = "Parity!Pass123"

USERS = {
    "owner": ("user_owner", "owner@parity.test", {"role": "user", "active_organization_id": "org_a"}),
    "admin": ("user_admin", "admin@parity.test", {"role": "user", "active_organization_id": "org_a"}),
    "editor": ("user_editor", "editor@parity.test", {"role": "user", "active_organization_id": "org_a"}),
    "viewer": ("user_viewer", "viewer@parity.test", {"role": "user", "active_organization_id": "org_a"}),
    "member": ("user_member", "member@parity.test", {"role": "user", "active_organization_id": "org_a"}),
    "outsider": ("user_outsider", "outsider@parity.test", {"role": "user", "active_organization_id": "org_b"}),
    "superadmin": ("user_super", "super@parity.test", {"role": "admin", "active_organization_id": "org_a"}),
}

INVITE_TOKEN = "parity-invite-token-0001"
RESET_TOKEN = "parity-reset-token-0001"
WORK_ITEM_IDS = [uuid.UUID(int=i) for i in range(1, 6)]


def _fernet_encrypt(value: str) -> str:
    key = base64.urlsafe_b64encode(hashlib.pbkdf2_hmac("sha256", SECRET_KEY.encode(), b"saramsa_integrations_salt", 100000))
    return base64.b64encode(Fernet(key).encrypt(value.encode())).decode()


def _password_hash() -> str:
    from apis.core.passwords import make_password

    return make_password(PASSWORD, salt="paritysaltparitysalt12", iterations=1000)


def analysis_data(n: int) -> dict:
    return {
        "overall": {"positive": 50.0 + n, "negative": 30.0 - n, "neutral": 20.0},
        "counts": {"total": 10, "positive": 5, "negative": 3, "neutral": 2},
        "features": [
            {
                "name": "Checkout",
                "description": "Paying for orders",
                "sentiment": {"positive": 40.0, "negative": 50.0, "neutral": 10.0},
                "keywords": ["slow", "payment"],
                "comment_count": 6,
                "sample_comments": {"positive": [], "negative": [{"text": "Payment hangs", "rationale": "delay"}], "neutral": []},
            },
            {
                "name": "Search",
                "description": "Finding products",
                "sentiment": {"positive": 70.0, "negative": 20.0, "neutral": 10.0},
                "keywords": ["fast", "relevant"],
                "comment_count": 4,
            },
        ],
        "positive_keywords": ["fast", "relevant"],
        "negative_keywords": ["slow", "payment"],
    }


def seed(url: str) -> None:
    os.environ.setdefault("DATABASE_URL", url)
    from apis.db import import_all_models

    import_all_models()
    from authentication.models import PasswordResetToken, UserAccount
    from billing.models import BillingProfile, UsageRecord
    from feedback_analysis.models import Analysis, IngestionSchedule, Insight, InsightRule, Taxonomy
    from integrations.models import (FeedbackSource, IntegrationAccount, Organization, OrganizationInvite,
                                     OrganizationMembership, Project, ProjectRole, PromptOverride)
    from work_items.models import UserStory, WorkItemCandidate, WorkItemQualityRule

    engine = create_engine(url)
    pw = _password_hash()
    with Session(engine) as s, s.begin():
        for key, (uid, email, profile) in USERS.items():
            s.add(UserAccount(id=uid, email=email, password=pw, first_name=key.title(), last_name="Parity",
                              is_active=True, is_staff=(key == "superadmin"), date_joined=T0, profile=dict(profile),
                              created_at=T0, updated_at=T0, extra={}))
        s.flush()
        s.add_all([
            Organization(id="org_a", name="Org A", slug="org-a", created_by_id="user_owner", created_at=T0, updated_at=T0,
                         settings={}, metadata_={}),
            Organization(id="org_b", name="Org B", slug="org-b", created_by_id="user_outsider", created_at=T0,
                         updated_at=T0, settings={}, metadata_={}),
        ])
        s.flush()
        for uid, org, role in [("user_owner", "org_a", "owner"), ("user_admin", "org_a", "admin"),
                               ("user_editor", "org_a", "member"), ("user_viewer", "org_a", "member"),
                               ("user_member", "org_a", "member"), ("user_super", "org_a", "member"),
                               ("user_outsider", "org_b", "owner")]:
            s.add(OrganizationMembership(id=f"membership:{org}:{uid}", organization_id=org, user_id=uid, role=role,
                                         status="active", actor_id="seed", created_at=T0, updated_at=T0))
        s.add(OrganizationInvite(id="invite_1", organization_id="org_a", email="newbie@parity.test", role="member",
                                 token=None, token_hash=hashlib.sha256(INVITE_TOKEN.encode()).hexdigest(),
                                 invited_by_id="user_owner", status="pending", expires_at=T0 + timedelta(days=3650),
                                 created_at=T0, updated_at=T0))
        for pid, org, owner, name in [("project_a1", "org_a", "user_owner", "Alpha"),
                                      ("project_a2", "org_a", "user_admin", "Beta"),
                                      ("project_b1", "org_b", "user_outsider", "Gamma")]:
            s.add(Project(id=pid, user_id=owner, organization_id=org, name=name, description=f"{name} project",
                          status="active", external_links=[], metadata_={"userId": owner, "organizationId": org,
                                                                         "name": name},
                          last_analysis_id="analysis_a1_2" if pid == "project_a1" else None,
                          last_analyzed_at=T0 + timedelta(days=2) if pid == "project_a1" else None,
                          created_at=T0, updated_at=T0))
        s.flush()
        for pid, uid, role in [("project_a1", "user_owner", "owner"), ("project_a1", "user_editor", "editor"),
                               ("project_a1", "user_viewer", "viewer"), ("project_a2", "user_admin", "owner"),
                               ("project_b1", "user_outsider", "owner")]:
            s.add(ProjectRole(id=f"project_role:{pid}:{uid}", project_id=pid, user_id=uid, role=role, actor_id="seed",
                              created_at=T0, updated_at=T0))
        for i in (1, 2):
            data = analysis_data(i)
            payload = {
                "id": f"analysis_a1_{i}", "type": "insight", "projectId": "project_a1", "userId": "user_owner",
                "analysis_type": "sentiment_analysis", "analysisData": data, "status": "complete",
                "name": f"Run {i}", "original_comments": ["Payment hangs", "Search is fast"],
                "feedback": ["Payment hangs", "Search is fast"], "comments_count": 2, "quarter": "2026-Q4",
                "insights": [{"title": "Checkout is slow"}], "dimensions": [],
                "work_item_candidates": [], "narration": {},
            }
            s.add(Analysis(id=f"analysis_a1_{i}", project_id="project_a1", user_id="user_owner", type="insight",
                           analysis_type="sentiment_analysis", quarter="2026-Q4", display_number=i,
                           status="completed", task_id=f"task_a1_{i}", completed_at=T0 + timedelta(days=i),
                           result=data, comments=["Payment hangs", "Search is fast"], dimensions=[], payload=payload,
                           created_at=T0 + timedelta(days=i), updated_at=T0 + timedelta(days=i)))
            s.add(Insight(id=f"insight_a1_{i}", user_id="user_owner", project_id="project_a1", type="insight",
                          analysis_type="sentiment_analysis", analysis_date=T0 + timedelta(days=i), display_number=i,
                          payload=payload, created_at=T0 + timedelta(days=i), updated_at=T0 + timedelta(days=i)))
        s.add(Taxonomy(id="taxonomy_a1", project_id="project_a1", type="taxonomy", version=1, status="active",
                       is_pinned=False, taxonomy={"aspects": [{"key": "checkout", "name": "Checkout"},
                                                              {"key": "search", "name": "Search"}]},
                       payload={}, created_at=T0, updated_at=T0))
        s.add(InsightRule(id="insight_rule:project_a1", project_id="project_a1", type="insight_rule",
                          payload={"rules": [{"field": "sentiment", "op": "lt", "value": 40}]}, created_at=T0,
                          updated_at=T0))
        s.add(IngestionSchedule(id="ingestion_schedule:project_a1", project_id="project_a1", type="ingestion_schedule",
                                status="disabled", payload={"enabled": False, "cadence": "daily"}, created_at=T0,
                                updated_at=T0))
        s.add(WorkItemQualityRule(id="work_item_quality_rule:project_a1", project_id="project_a1", type="work_item_quality_rule",
                                  payload={"min_title_length": 10}, created_at=T0, updated_at=T0))
        s.add(UserStory(id="user_story_a1", project_id="project_a1", user_id="user_owner", type="user_story",
                        status="generated", title="Stories for run 2", description="", generated_at=T0,
                        work_items=[], payload={"analysis_id": "analysis_a1_2"}, created_at=T0, updated_at=T0))
        s.flush()
        statuses = ["pending", "pending", "approved", "dismissed", "snoozed"]
        for i, wid in enumerate(WORK_ITEM_IDS):
            s.add(WorkItemCandidate(
                id=wid, user_story_id="user_story_a1", project_id="project_a1", title=f"Fix checkout latency {i}",
                description="Payments hang at confirmation", type="bug", priority="high", feature_area="Checkout",
                acceptance_criteria="Payment completes in under 2s", business_value="Revenue", effort_estimate="3",
                tags=["checkout"], evidence=["Payment hangs"], candidate_id=f"cand_{i}", aspect_key="checkout",
                analysis_id="analysis_a1_2", platform="jira", status=statuses[i],
                snooze_until=(T0 + timedelta(days=3650)) if statuses[i] == "snoozed" else None,
                created_at=T0 + timedelta(minutes=i), updated_at=T0 + timedelta(minutes=i), extra={}))
        s.add(IntegrationAccount(id="integration_jira_a", user_id="user_owner", organization_id="org_a",
                                 provider="jira", type="integration", account_name="Org A Jira",
                                 credentials={"domain": "parity.atlassian.net", "email": "jira@parity.test",
                                              "api_token": _fernet_encrypt("not-a-real-token")},
                                 config={}, is_active=True, created_at=T0, updated_at=T0))
        s.flush()
        s.add(FeedbackSource(id="source_a1", user_id="user_owner", organization_id="org_a", project_id="project_a1",
                             type="slack", provider="slack", account_id="integration_jira_a", status="active",
                             config={"channel_id": "C123"}, metadata_={}, created_at=T0, updated_at=T0))
        s.add(PromptOverride(id="prompt_override_1", scope="organization", prompt_type="narration",
                             organization_id="org_a", content="Be concise.", is_active=True,
                             updated_by_id="user_owner", metadata_={}, created_at=T0, updated_at=T0))
        s.add(BillingProfile(user_id="user_owner", organization_id="org_a", stripe_customer_id="",
                             subscription_status="", metadata_={}, created_at=T0, updated_at=T0))
        s.add(UsageRecord(organization_id="org_a", user_id="user_owner", period=datetime.now(timezone.utc).strftime("%Y-%m"),
                          analysis_count=2, work_item_gen_count=1, llm_tokens_used=1234, created_at=T0, updated_at=T0))
        s.add(PasswordResetToken(id=f"reset_token_{RESET_TOKEN}", email="member@parity.test", token=RESET_TOKEN,
                                 expires_at=T0 + timedelta(days=3650), used=False, created_at=T0, updated_at=T0))
    with engine.begin() as conn:
        # Identity sequences must line up too (billing ids are serial).
        for table in ("billing_profiles", "billing_usage_records"):
            conn.execute(text(f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), (SELECT max(id) FROM {table}))"))
    engine.dispose()


if __name__ == "__main__":
    seed(sys.argv[1])
    print("seeded", sys.argv[1])
