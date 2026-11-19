"""The Alembic history builds exactly the schema the models describe."""

from __future__ import annotations

import os

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

from app.cli import MigrationLockTimeout, _alembic_config, migrate
from app.core.db import Base, import_all_models


@pytest.fixture
def empty_engine():
    url = make_url(os.environ["DATABASE_URL"])  # the test database (set by app/conftest.py)
    name = f"{url.database}_migrations"
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    engine = create_engine(url.set(database=name))
    yield engine
    engine.dispose()
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    admin.dispose()


def _diff_against_models(engine) -> list:
    import_all_models()
    with engine.connect() as conn:
        context = MigrationContext.configure(conn, opts={"compare_type": True, "compare_server_default": True})
        return compare_metadata(context, Base.metadata)


def test_upgrade_to_head_matches_the_models_and_downgrades_cleanly(empty_engine):
    migrate(engine=empty_engine, poll_interval=0.1)

    assert _diff_against_models(empty_engine) == []

    migrate(engine=empty_engine, poll_interval=0.1)  # already at head: a no-op

    with empty_engine.connect() as conn:
        command.downgrade(_alembic_config(conn), "base")
        conn.commit()
    assert inspect(empty_engine).get_table_names() == ["alembic_version"]


def test_migrate_waits_for_the_advisory_lock(empty_engine):
    lock_id = 2147000099
    with empty_engine.connect() as holder:
        holder.execute(text("SELECT pg_advisory_lock(:k)"), {"k": lock_id})
        with pytest.raises(MigrationLockTimeout):
            migrate(engine=empty_engine, lock_id=lock_id, timeout=0.3, poll_interval=0.1)
        holder.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": lock_id})

    assert "users" not in inspect(empty_engine).get_table_names()
