"""Apply Alembic migrations safely at deploy time (replacement for Django's
``migrate`` and the ``migrate_safe`` command).

* A PostgreSQL advisory lock serialises concurrent starters (several App Service
  instances booting at once): ``pg_try_advisory_lock`` is polled every
  MIGRATION_POLL_INTERVAL seconds for up to MIGRATION_LOCK_TIMEOUT seconds, with
  the same lock id (MIGRATION_LOCK_ID, default 2147000001) the Django command
  used, so old and new code exclude each other during a rolling deploy.
* A database that Django created has the tables but no ``alembic_version``; it
  is stamped at revision 0001 (the baseline that mirrors the Django schema)
  before upgrading, so the baseline is never re-applied over existing tables.
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text

from apis.db import engine

logger = logging.getLogger(__name__)

BASELINE_REVISION = "0001"
_ALEMBIC_INI = Path(__file__).resolve().parent.parent / "alembic.ini"


class MigrationLockTimeout(RuntimeError):
    pass


def _config(connection) -> Config:
    cfg = Config(str(_ALEMBIC_INI))
    cfg.set_main_option("script_location", str(_ALEMBIC_INI.parent / "alembic"))
    cfg.attributes["connection"] = connection
    cfg.attributes["configure_logger"] = False
    return cfg


def _acquire_lock(conn, lock_id: int, timeout: float, poll_interval: float) -> bool:
    start = time.time()
    attempt = 0
    while True:
        attempt += 1
        if conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": lock_id}).scalar():
            conn.commit()
            logger.info("Migration lock acquired", extra={"waited_s": round(time.time() - start, 1), "attempt": attempt})
            return True
        conn.commit()
        if time.time() - start >= timeout:
            return False
        if attempt == 1:
            logger.info("Migration lock held by another instance, waiting...")
        time.sleep(poll_interval)


def _upgrade(conn, target: str) -> str:
    tables = set(inspect(conn).get_table_names())
    cfg = _config(conn)
    action = "upgraded"
    if "alembic_version" not in tables and "users" in tables:
        logger.info("Existing Django-created schema detected; stamping baseline %s", BASELINE_REVISION)
        command.stamp(cfg, BASELINE_REVISION)
        conn.commit()
        action = "stamped+upgraded"
    command.upgrade(cfg, target)
    conn.commit()
    return action


def run_migrations(target: str = "head", *, use_lock: bool = True) -> str:
    """Upgrade the database to ``target``. Returns "upgraded" or
    "stamped+upgraded". Raises MigrationLockTimeout if the lock can't be taken."""
    lock_id = int(os.getenv("MIGRATION_LOCK_ID", "2147000001"))
    timeout = float(os.getenv("MIGRATION_LOCK_TIMEOUT", "300"))
    poll_interval = float(os.getenv("MIGRATION_POLL_INTERVAL", "5"))
    with engine.connect() as conn:
        if not use_lock:
            return _upgrade(conn, target)
        if not _acquire_lock(conn, lock_id, timeout, poll_interval):
            raise MigrationLockTimeout(
                f"Failed to acquire migration lock {lock_id} after {timeout:.0f}s. Another instance may be "
                "running migrations or the lock is stuck (release with: SELECT pg_advisory_unlock_all();)"
            )
        try:
            action = _upgrade(conn, target)
            logger.info("Database migrations applied", extra={"target": target, "action": action})
            return action
        finally:
            conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": lock_id})
            conn.commit()
