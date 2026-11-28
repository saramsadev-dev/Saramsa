"""Operational commands.

    python -m app.cli migrate          upgrade the database to the latest revision
    python -m app.cli create-admin --email E --password P --workspace NAME
                                       first account on a fresh database (registration is invite-only)
    python -m app.cli set-quota --owner-email E --kind KIND (--limit N | --default)
                                       override a monthly limit on the workspaces E owns
    python -m app.cli seed-demo [--email E] [--password P]
                                       staging/local only: a demo user, workspace and project
                                       with a few synthetic feedback items (no real data)

``migrate`` runs ``alembic upgrade head`` while holding a PostgreSQL advisory lock,
so instances that start together (several App Service instances, API + worker)
apply migrations one at a time; the others wait, then find nothing left to do.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import Engine

logger = logging.getLogger("app.cli")

ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"
# Same lock id the previous backend used, so old and new code exclude each other.
DEFAULT_LOCK_ID = 2147000001


class MigrationLockTimeout(RuntimeError):
    pass


def _alembic_config(connection) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(ALEMBIC_INI.parent / "alembic"))
    cfg.attributes["connection"] = connection
    cfg.attributes["configure_logger"] = False
    return cfg


def _acquire_lock(conn, lock_id: int, timeout: float, poll_interval: float) -> None:
    start = time.monotonic()
    while True:
        acquired = conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": lock_id}).scalar()
        conn.commit()
        if acquired:
            return
        waited = time.monotonic() - start
        if waited >= timeout:
            raise MigrationLockTimeout(
                f"Could not take migration lock {lock_id} within {timeout:.0f}s; another instance is migrating "
                "or holds a stale lock (SELECT pg_advisory_unlock_all() from that session releases it)."
            )
        logger.info("Migration lock %s is held by another instance; waited %.0fs", lock_id, waited)
        time.sleep(poll_interval)


def migrate(target: str = "head", *, engine: Engine | None = None, lock_id: int | None = None,
            timeout: float | None = None, poll_interval: float | None = None) -> None:
    """Upgrade the database (the app's, unless ``engine`` is given) to ``target`` under the
    migration advisory lock. The app's database is reached through its direct endpoint, not
    Neon's transaction-mode pooler, so the session-level lock really holds."""
    dispose = False
    if engine is None:
        from app.core.config import get_settings
        from app.core.db import _build_engine, direct_database_url

        engine = _build_engine(direct_database_url(get_settings().database_url))
        dispose = True
    try:
        _migrate_locked(engine, target, lock_id, timeout, poll_interval)
    finally:
        if dispose:
            engine.dispose()


def _migrate_locked(engine: Engine, target: str, lock_id: int | None, timeout: float | None,
                    poll_interval: float | None) -> None:
    lock_id = lock_id if lock_id is not None else int(os.getenv("MIGRATION_LOCK_ID", DEFAULT_LOCK_ID))
    timeout = timeout if timeout is not None else float(os.getenv("MIGRATION_LOCK_TIMEOUT", "300"))
    poll_interval = poll_interval if poll_interval is not None else float(os.getenv("MIGRATION_POLL_INTERVAL", "5"))

    # The previous release keeps serving while this runs. Without a lock_timeout a DDL statement
    # that waits behind a long transaction makes every later query on that table wait behind it
    # (an outage until the migration job times out). With it the migration fails fast instead:
    # nothing is applied (one transaction), nothing is rolled out, and the deploy can be re-run.
    ddl_lock_timeout = os.getenv("MIGRATION_DDL_LOCK_TIMEOUT", "10s")

    with engine.connect() as conn:
        _acquire_lock(conn, lock_id, timeout, poll_interval)
        try:
            conn.execute(text("SELECT set_config('lock_timeout', :v, false)"), {"v": ddl_lock_timeout})
            conn.commit()
            command.upgrade(_alembic_config(conn), target)
            conn.commit()
            logger.info("Database is at %s", target)
        finally:
            conn.rollback()
            # Session settings outlive the transaction: reset before the connection is reused.
            conn.execute(text("SELECT set_config('lock_timeout', '0', false)"))
            conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": lock_id})
            conn.commit()


def create_admin(*, email: str, password: str, workspace: str, first_name: str = "", last_name: str = "") -> None:
    """Create a platform admin who owns a new workspace (registration is invite-only,
    so the first account on a fresh database comes from here)."""
    from app.core.db import session_scope
    from app.features.identity import create_user
    from app.features.workspaces import create_workspace

    with session_scope() as session:
        user = create_user(session, email=email, password=password, first_name=first_name, last_name=last_name)
        user.is_platform_admin = True
        create_workspace(session, user, name=workspace)
    logger.info("Created platform admin %s owning workspace %r", user.email, workspace)


def set_quota(*, owner_email: str, kind: str, limit: int | None) -> int:
    """Override a monthly limit on every workspace ``owner_email`` owns (``limit=None`` restores
    the default). Returns how many workspaces changed."""
    from sqlalchemy import select

    from app.core.db import session_scope
    from app.features.billing import set_quota_override
    from app.features.identity import get_user_by_email
    from app.features.workspaces.models import WorkspaceMember

    with session_scope() as session:
        user = get_user_by_email(session, owner_email.strip().lower())
        if user is None:
            raise LookupError(f"No user with email {owner_email}")
        workspace_ids = session.scalars(
            select(WorkspaceMember.workspace_id).where(WorkspaceMember.user_id == user.id, WorkspaceMember.role == "owner")
        ).all()
        for workspace_id in workspace_ids:
            set_quota_override(session, workspace_id, kind, limit)
    logger.info("Set %s quota to %s on %d workspace(s) of %s", kind, limit, len(workspace_ids), owner_email)
    return len(workspace_ids)


DEMO_EMAIL = "demo@saramsa.example"
DEMO_WORKSPACE = "Demo workspace"
DEMO_PROJECT = "Demo project"
DEMO_DATASET = "Demo feedback (synthetic)"
# Invented comments about an invented product: no customer data, no personal data.
DEMO_FEEDBACK: tuple[tuple[str, dict], ...] = (
    ("The new dashboard loads much faster than before, great job.", {"plan": "pro", "rating": 5}),
    ("Exporting a report to CSV fails every time with more than 1,000 rows.", {"plan": "team", "rating": 2}),
    ("I cannot find where to change my notification settings.", {"plan": "free", "rating": 3}),
    ("Dark mode would be really nice for late-night work.", {"plan": "pro", "rating": 4}),
    ("Search does not find items when I type part of a word.", {"plan": "team", "rating": 2}),
    ("Onboarding checklist was clear and helpful.", {"plan": "free", "rating": 5}),
    ("The mobile app logs me out every day, very annoying.", {"plan": "pro", "rating": 1}),
    ("Please add a way to share a board with read-only access.", {"plan": "team", "rating": 4}),
    ("Billing page shows the wrong currency for my region.", {"plan": "pro", "rating": 2}),
    ("Love the keyboard shortcuts, they save me a lot of time.", {"plan": "team", "rating": 5}),
    ("Sync with the calendar integration is delayed by several hours.", {"plan": "pro", "rating": 2}),
    ("Thanks for the quick reply from support yesterday!", {"plan": "free", "rating": 5}),
)


class SeedRefused(RuntimeError):
    pass


def seed_demo(*, email: str = DEMO_EMAIL, password: str) -> bool:
    """Anonymised demo data for an empty staging (or local) database: a demo user who owns a
    demo workspace with one project and a dataset of synthetic feedback. Refused in production.
    Idempotent: returns False (and changes nothing) when the demo user exists already."""
    from app.core.config import get_settings
    from app.core.db import session_scope
    from app.features.feedback.schemas import DatasetCreate, FeedbackItemIn
    from app.features.feedback.service import create_dataset
    from app.features.identity import create_user, get_user_by_email
    from app.features.projects.schemas import ProjectCreate
    from app.features.projects.service import create_project, resolve_project
    from app.features.workspaces import create_workspace
    from app.features.workspaces.service import resolve_workspace

    if get_settings().is_production:
        raise SeedRefused("seed-demo is for staging and local databases; refusing in production")
    with session_scope() as session:
        if get_user_by_email(session, email) is not None:
            logger.info("Demo user %s exists already; nothing seeded", email)
            return False
        user = create_user(session, email=email, password=password, first_name="Demo", last_name="User")
        workspace = create_workspace(session, user, name=DEMO_WORKSPACE, description="Synthetic demo data")
        project = create_project(
            session,
            resolve_workspace(session, user, workspace.id),
            ProjectCreate(name=DEMO_PROJECT, description="Synthetic feedback for trying the app"),
        )
        items = [
            FeedbackItemIn(text=text, author=f"demo-customer-{n}", attributes=attributes)
            for n, (text, attributes) in enumerate(DEMO_FEEDBACK, start=1)
        ]
        create_dataset(
            session, resolve_project(session, user, project.id), DatasetCreate(name=DEMO_DATASET, items=items)
        )
    logger.info("Seeded %s: workspace %r, project %r, %d synthetic feedback items",
                email, DEMO_WORKSPACE, DEMO_PROJECT, len(DEMO_FEEDBACK))
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    p_migrate = sub.add_parser("migrate", help="apply Alembic migrations under an advisory lock")
    p_migrate.add_argument("target", nargs="?", default="head", help="revision to upgrade to (default: head)")
    p_admin = sub.add_parser("create-admin", help="create a platform admin who owns a new workspace")
    p_admin.add_argument("--email", required=True)
    p_admin.add_argument("--password", required=True)
    p_admin.add_argument("--workspace", required=True, help="name of the workspace the admin will own")
    p_admin.add_argument("--first-name", default="")
    p_admin.add_argument("--last-name", default="")
    p_quota = sub.add_parser("set-quota", help="override a monthly limit on the workspaces a user owns")
    p_quota.add_argument("--owner-email", required=True)
    p_quota.add_argument("--kind", required=True, choices=["analysis", "work_item_generation", "llm_tokens"])
    limit = p_quota.add_mutually_exclusive_group(required=True)
    limit.add_argument("--limit", type=int, help="the new monthly limit (0 refuses all such work)")
    limit.add_argument("--default", action="store_true", help="remove the override")
    p_seed = sub.add_parser("seed-demo", help="staging/local: demo user, workspace, project and synthetic feedback")
    p_seed.add_argument("--email", default=DEMO_EMAIL)
    p_seed.add_argument("--password", default=None, help="default: $DEMO_PASSWORD")
    args = parser.parse_args(argv)

    from app.core.logging_setup import configure_logging

    configure_logging()
    if args.command == "migrate":
        try:
            migrate(args.target)
        except MigrationLockTimeout as exc:
            logger.error("%s", exc)
            return 1
    elif args.command == "create-admin":
        from app.core.errors import AppError

        try:
            create_admin(email=args.email, password=args.password, workspace=args.workspace,
                         first_name=args.first_name, last_name=args.last_name)
        except AppError as exc:
            logger.error("%s", exc.message)
            return 1
    elif args.command == "set-quota":
        try:
            changed = set_quota(owner_email=args.owner_email, kind=args.kind, limit=None if args.default else args.limit)
        except (LookupError, ValueError) as exc:
            logger.error("%s", exc)
            return 1
        if not changed:
            logger.error("%s owns no workspace", args.owner_email)
            return 1
    elif args.command == "seed-demo":
        from app.core.errors import AppError

        password = args.password or os.getenv("DEMO_PASSWORD", "")
        if not password:
            logger.error("seed-demo needs --password or DEMO_PASSWORD")
            return 1
        try:
            seed_demo(email=args.email, password=password)
        except SeedRefused as exc:
            logger.error("%s", exc)
            return 1
        except AppError as exc:
            logger.error("%s", exc.message)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
