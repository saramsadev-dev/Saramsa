"""Operational commands.

    python -m app.cli migrate          upgrade the database to the latest revision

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
    migration advisory lock."""
    if engine is None:
        from app.core.db import engine

    lock_id = lock_id if lock_id is not None else int(os.getenv("MIGRATION_LOCK_ID", DEFAULT_LOCK_ID))
    timeout = timeout if timeout is not None else float(os.getenv("MIGRATION_LOCK_TIMEOUT", "300"))
    poll_interval = poll_interval if poll_interval is not None else float(os.getenv("MIGRATION_POLL_INTERVAL", "5"))

    with engine.connect() as conn:
        _acquire_lock(conn, lock_id, timeout, poll_interval)
        try:
            command.upgrade(_alembic_config(conn), target)
            conn.commit()
            logger.info("Database is at %s", target)
        finally:
            conn.rollback()
            conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": lock_id})
            conn.commit()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    p_migrate = sub.add_parser("migrate", help="apply Alembic migrations under an advisory lock")
    p_migrate.add_argument("target", nargs="?", default="head", help="revision to upgrade to (default: head)")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s [%(name)s] %(message)s")
    if args.command == "migrate":
        try:
            migrate(args.target)
        except MigrationLockTimeout as exc:
            logger.error("%s", exc)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
