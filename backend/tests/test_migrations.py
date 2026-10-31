"""Alembic migrations: a fresh database and a Django-created database must both
end up exactly at the schema the SQLAlchemy models describe."""

from __future__ import annotations

import os

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


@pytest.fixture
def scratch_db(monkeypatch):
    """A throwaway database, with the shared engine pointed at it."""
    from apis import db

    base = make_url(os.environ["DATABASE_URL"])
    name = f"{base.database}_migrations"
    admin = create_engine(base.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = base.set(database=name).render_as_string(hide_password=False)
    original = db.engine.url.render_as_string(hide_password=False)
    db.rebind_engine(url)
    import apis.db_migrate as db_migrate

    monkeypatch.setattr(db_migrate, "engine", db.engine)
    try:
        yield db.engine
    finally:
        db.rebind_engine(original)
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


def _diff_against_models(engine):
    from apis.db import Base, import_all_models

    import_all_models()
    with engine.connect() as conn:
        return compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)


def _fk_actions(engine):
    with engine.connect() as conn:
        rows = conn.execute(text(
            "select conname, pg_get_constraintdef(oid) from pg_constraint where contype = 'f'"
        )).all()
    return dict(rows)


def test_fresh_database_upgrades_to_model_schema(scratch_db):
    from apis.db_migrate import run_migrations

    assert run_migrations(use_lock=True) == "upgraded"
    assert _diff_against_models(scratch_db) == []
    with scratch_db.connect() as conn:
        assert conn.scalar(text("select version_num from alembic_version")) == "0002"


def test_django_created_database_is_stamped_then_upgraded(scratch_db):
    """Simulate the production database: Django's tables, no alembic_version,
    and foreign keys without ON DELETE actions (Django emulated them)."""
    from apis.db_migrate import _config, run_migrations

    with scratch_db.connect() as conn:
        command.upgrade(_config(conn), "0001")
        conn.commit()
        for name, definition in _fk_actions(scratch_db).items():
            table = conn.scalar(text("select conrelid::regclass::text from pg_constraint where conname = :n"), {"n": name})
            plain = definition.replace(" ON DELETE CASCADE", "").replace(" ON DELETE SET NULL", "")
            conn.execute(text(f'ALTER TABLE {table} DROP CONSTRAINT "{name}"'))
            conn.execute(text(f'ALTER TABLE {table} ADD CONSTRAINT "{name}" {plain} DEFERRABLE INITIALLY DEFERRED'))
        conn.execute(text("DROP TABLE alembic_version"))
        conn.commit()
    assert not any("ON DELETE" in d for d in _fk_actions(scratch_db).values())

    assert run_migrations() == "stamped+upgraded"

    actions = _fk_actions(scratch_db)
    assert actions, "expected foreign keys"
    assert all("ON DELETE" in d for d in actions.values())
    assert _diff_against_models(scratch_db) == []


def test_lock_timeout_when_another_instance_holds_the_lock(scratch_db, monkeypatch):
    from apis import db_migrate

    monkeypatch.setenv("MIGRATION_LOCK_TIMEOUT", "0")
    monkeypatch.setenv("MIGRATION_POLL_INTERVAL", "0")
    lock_id = int(os.getenv("MIGRATION_LOCK_ID", "2147000001"))
    holder = create_engine(scratch_db.url)
    with holder.connect() as conn:
        conn.execute(text("select pg_advisory_lock(:k)"), {"k": lock_id})
        with pytest.raises(db_migrate.MigrationLockTimeout):
            db_migrate.run_migrations()
        conn.execute(text("select pg_advisory_unlock(:k)"), {"k": lock_id})
    holder.dispose()
