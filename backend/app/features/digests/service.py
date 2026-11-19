"""Weekly digests: an email per user and workspace summarising the analyses that finished in the
last 7 days in the projects the user can see (latest results, narrated insights, top issues and
the change since the previous run).

Users opt in per workspace (``digest_subscriptions``). ``digests.send_due`` runs every Monday at
09:00 UTC and queues ``digests.send_weekly`` for each enabled subscription not sent in the last 6
days; a digest with no finished analysis is not sent. Content comes from the runs' stored
results: no model calls.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import utcnow
from app.core.errors import Conflict, Forbidden, UpstreamError
from app.features.analysis import RunInfo, list_finished_runs
from app.features.digests import repository as repo
from app.features.digests.models import DigestSubscription
from app.features.digests.render import render
from app.features.digests.schemas import (
    DigestOut,
    DigestTotals,
    LatestRun,
    ProjectDigest,
    SendOut,
    SentimentShares,
    SubscriptionIn,
    SubscriptionOut,
    TopIssue,
)
from app.features.identity import get_user
from app.features.projects import list_visible_projects
from app.features.workspaces import WorkspaceContext, resolve_workspace
from app.infrastructure.email import send_email

logger = logging.getLogger(__name__)

SEND_JOB = "digests.send_weekly"
WINDOW = timedelta(days=7)
#: A weekly digest is due again this long after the last one (so a late sweep still sends it).
RESEND_AFTER = timedelta(days=6)
NO_ACTIVITY = "No analysis finished in the last 7 days."
#: Finished runs read per project for one digest.
MAX_RUNS = 50


# --- Subscription --------------------------------------------------------------------------------


def _subscription_out(ctx: WorkspaceContext, sub: DigestSubscription | None) -> SubscriptionOut:
    return SubscriptionOut(
        workspace_id=ctx.id,
        weekly_enabled=bool(sub and sub.weekly_enabled),
        last_sent_at=sub.last_sent_at if sub else None,
    )


def get_subscription(session: Session, ctx: WorkspaceContext) -> SubscriptionOut:
    return _subscription_out(ctx, repo.get_subscription(session, ctx.user.id, ctx.id))


def set_subscription(session: Session, ctx: WorkspaceContext, body: SubscriptionIn) -> SubscriptionOut:
    sub = repo.get_subscription(session, ctx.user.id, ctx.id)
    if sub is None:
        sub = DigestSubscription(user_id=ctx.user.id, workspace_id=ctx.id)
        repo.add(session, sub)
    sub.weekly_enabled = body.weekly_enabled
    session.commit()
    return _subscription_out(ctx, sub)


# --- Content -------------------------------------------------------------------------------------


def _shares(raw: dict) -> SentimentShares:
    return SentimentShares(**{s: round(float(raw.get(s, 0.0)), 1) for s in ("positive", "negative", "neutral")})


def _latest_run(latest: RunInfo, previous: RunInfo | None) -> LatestRun:
    results = latest.results
    issues = sorted(
        (f for f in results["features"] if f["sentiment_counts"].get("negative", 0) > 0),
        key=lambda f: f["sentiment_counts"]["negative"],
        reverse=True,
    )[:3]
    change = None
    if previous is not None and previous.results:
        change = round(results["overall"]["negative"] - previous.results["overall"]["negative"], 1)
    return LatestRun(
        run_id=latest.id, name=latest.name, completed_at=latest.completed_at,
        comments=results["totals"]["classified"], sentiment=_shares(results["overall"]),
        insights=[str(i) for i in results.get("insights", [])][:3],
        top_issues=[
            TopIssue(key=f["key"], name=f["name"], negative_count=f["sentiment_counts"]["negative"]) for f in issues
        ],
        negative_change=change,
    )


def build_digest(session: Session, ctx: WorkspaceContext, *, now: datetime) -> DigestOut:
    since = now - WINDOW
    base_url = get_settings().frontend_base_url.rstrip("/")
    projects: list[ProjectDigest] = []
    comments = 0
    for project in list_visible_projects(session, ctx.id, ctx.user.id):
        if project.status != "active":
            continue
        runs = [r for r in list_finished_runs(session, project.id, limit=MAX_RUNS, completed_after=since) if r.results]
        if not runs:
            continue
        recent = [r for r in list_finished_runs(session, project.id, limit=2) if r.results]
        latest = recent[0]
        previous = recent[1] if len(recent) > 1 else None
        comments += sum(r.results["totals"]["classified"] for r in runs)
        projects.append(ProjectDigest(
            project_id=project.id, project_name=project.name, url=f"{base_url}/projects/{project.id}",
            runs_completed=len(runs), latest_run=_latest_run(latest, previous),
        ))
    totals = DigestTotals(
        projects=len(projects), runs_completed=sum(p.runs_completed for p in projects), comments_analysed=comments
    )
    subject, text, html = render(
        workspace_name=ctx.name, first_name=ctx.user.first_name or ctx.user.email.split("@", 1)[0],
        since=since, until=now, totals=totals, projects=projects, app_url=base_url,
    )
    return DigestOut(
        workspace_id=ctx.id, workspace_name=ctx.name, period_start=since, period_end=now, totals=totals,
        projects=projects, subject=subject, text=text, html=html,
    )


def preview(session: Session, ctx: WorkspaceContext) -> DigestOut:
    return build_digest(session, ctx, now=utcnow())


def _send(digest: DigestOut, email: str) -> None:
    send_email(email, digest.subject, digest.text, digest.html)


def send_now(session: Session, ctx: WorkspaceContext) -> SendOut:
    """Email the caller's digest of this workspace now (they must be subscribed)."""
    sub = repo.get_subscription(session, ctx.user.id, ctx.id)
    if sub is None or not sub.weekly_enabled:
        raise Conflict("Turn on the weekly digest for this workspace first")
    digest = build_digest(session, ctx, now=utcnow())
    if not digest.projects:
        return SendOut(sent=False, reason=NO_ACTIVITY)
    try:
        _send(digest, ctx.user.email)
    except Exception as exc:
        logger.exception("Digest email failed", extra={"user_id": str(ctx.user.id)})
        raise UpstreamError("The digest email could not be sent") from exc
    return SendOut(sent=True, reason=None)


# --- Weekly job ----------------------------------------------------------------------------------


def due_subscription_ids(session: Session, *, now: datetime) -> list[uuid.UUID]:
    return repo.due_subscription_ids(session, now - RESEND_AFTER)


def send_weekly(session: Session, subscription_id: uuid.UUID, *, now: datetime) -> str:
    """Send one subscription's weekly digest if it is still due. Returns what happened:
    ``sent``, ``not_due``, ``no_activity`` or ``no_access``. A failed send raises (the job retries)."""
    sub = repo.lock_subscription(session, subscription_id)
    if sub is None or not sub.weekly_enabled or (sub.last_sent_at and sub.last_sent_at > now - RESEND_AFTER):
        return "not_due"
    user = get_user(session, sub.user_id)
    if user is None or not user.is_active:
        return "no_access"
    try:
        ctx = resolve_workspace(session, user, sub.workspace_id)
    except Forbidden:
        return "no_access"
    digest = build_digest(session, ctx, now=now)
    if not digest.projects:
        return "no_activity"
    sub.last_sent_at = now
    session.flush()
    _send(digest, user.email)
    session.commit()
    return "sent"
