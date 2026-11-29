"""The Alembic history builds exactly the schema the models describe."""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import MetaData, Table, create_engine, inspect, text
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


def test_migrate_runs_ddl_under_a_lock_timeout_and_resets_it(empty_engine, monkeypatch):
    """DDL must give up instead of queueing behind a long transaction (and blocking the release
    that is still serving); the session setting must not leak to the connection's next user."""
    seen = {}

    def fake_upgrade(cfg, target):
        seen["during"] = cfg.attributes["connection"].execute(text("SHOW lock_timeout")).scalar()

    monkeypatch.setattr("app.cli.command.upgrade", fake_upgrade)
    monkeypatch.setenv("MIGRATION_DDL_LOCK_TIMEOUT", "7s")

    migrate(engine=empty_engine, poll_interval=0.1)

    assert seen["during"] == "7s"
    with empty_engine.connect() as conn:  # the pooled connection migrate() just returned
        assert conn.execute(text("SHOW lock_timeout")).scalar() == "0"


# --- round trips with data -----------------------------------------------------------------------


def _run(engine, fn, target: str) -> None:
    with engine.connect() as conn:
        fn(_alembic_config(conn), target)
        conn.commit()


def _upgrade(engine, target: str = "head") -> None:
    _run(engine, command.upgrade, target)


def _downgrade(engine, target: str) -> None:
    _run(engine, command.downgrade, target)


def _current(engine) -> str | None:
    with engine.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


def _revisions_newest_first() -> list:
    return list(ScriptDirectory.from_config(_alembic_config(None)).walk_revisions())


def _dummy(column):
    """A value of the column's type, for a NOT NULL column the test doesn't care about."""
    kind = type(column["type"]).__name__.upper()
    if "UUID" in kind:
        return uuid.uuid4()
    if "BOOL" in kind:
        return False
    if "INT" in kind or "NUMERIC" in kind:
        return 0
    if "TIMESTAMP" in kind or "DATETIME" in kind:
        return datetime.now(timezone.utc)
    if "JSON" in kind:
        return {}
    return "x"


def _insert(engine, table: str, **values) -> uuid.UUID:
    """Insert one row, filling every other NOT NULL column without a default with a dummy value.
    Works at any revision because it reflects the table as it is at that moment."""
    reflected = Table(table, MetaData(), autoload_with=engine)
    row = {"id": uuid.uuid4(), **values}
    for column in inspect(engine).get_columns(table):
        if column["name"] not in row and not column["nullable"] and column.get("default") is None:
            row[column["name"]] = _dummy(column)
    with engine.begin() as conn:
        conn.execute(reflected.insert().values(**row))
    return row["id"]


def _one(engine, sql: str):
    with engine.connect() as conn:
        return conn.scalar(text(sql))


def _count(engine, table: str) -> int:
    return _one(engine, f'SELECT count(*) FROM "{table}"')


def _column_names(engine, table: str) -> set[str]:
    return {c["name"] for c in inspect(engine).get_columns(table)}


@pytest.fixture
def seeded(empty_engine):
    """A database at head with one row in each table the later migrations touch or sit next to."""
    migrate(engine=empty_engine, poll_interval=0.1)
    user = _insert(empty_engine, "users", email="a@example.com")
    workspace = _insert(empty_engine, "workspaces", name="Acme")
    project = _insert(empty_engine, "projects", workspace_id=workspace, name="App", external_links=[])
    dataset = _insert(empty_engine, "feedback_datasets", project_id=project, kind="upload")
    item = _insert(empty_engine, "feedback_items", project_id=project, dataset_id=dataset, text="slow login")
    run = _insert(empty_engine, "analysis_runs", project_id=project, status="completed")
    _insert(empty_engine, "comment_extractions", run_id=run, feedback_item_id=item, sentiment="negative",
            feature_keys=[], feature_sentiments={}, feature_confidences={}, is_feedback=False)
    return {"engine": empty_engine, "user": user, "workspace": workspace, "project": project,
            "dataset": dataset, "run": run}


KEPT_TABLES = ("users", "workspaces", "projects", "feedback_datasets", "feedback_items", "analysis_runs",
               "comment_extractions")


def test_full_upgrade_downgrade_upgrade_on_an_empty_database(empty_engine):
    migrate(engine=empty_engine, poll_interval=0.1)
    head = _current(empty_engine)

    _downgrade(empty_engine, "base")
    assert inspect(empty_engine).get_table_names() == ["alembic_version"]
    assert _current(empty_engine) is None

    migrate(engine=empty_engine, poll_interval=0.1)
    assert _current(empty_engine) == head
    assert _diff_against_models(empty_engine) == []


def test_every_migration_downgrades_and_upgrades_again_with_rows_present(seeded):
    engine = seeded["engine"]
    revisions = _revisions_newest_first()
    assert revisions[-1].down_revision is None  # one linear history down to the baseline
    one_each = {t: 1 for t in KEPT_TABLES}

    for revision in revisions[:-1]:  # step down to the baseline, one migration at a time
        _downgrade(engine, revision.down_revision)
        assert _current(engine) == revision.down_revision
        assert {t: _count(engine, t) for t in KEPT_TABLES} == one_each, revision.revision

    for revision in reversed(revisions[:-1]):  # and back up
        _upgrade(engine, revision.revision)
        assert _current(engine) == revision.revision
        assert {t: _count(engine, t) for t in KEPT_TABLES} == one_each, revision.revision

    assert _diff_against_models(engine) == []
    _downgrade(engine, "base")  # the baseline drops every table, rows and all
    assert inspect(engine).get_table_names() == ["alembic_version"]


def test_is_feedback_survives_a_downgrade_and_backfills_as_feedback(seeded):
    engine = seeded["engine"]

    _downgrade(engine, "drop_schedules_digests")  # undo extraction_is_feedback
    assert "is_feedback" not in _column_names(engine, "comment_extractions")
    assert _count(engine, "comment_extractions") == 1

    _upgrade(engine, "extraction_is_feedback")
    # Rows that predate the column count as feedback, as they did before it existed.
    assert _one(engine, "SELECT is_feedback FROM comment_extractions") is True

    # Old code inserting without the column (a rolling deploy) still works: the default stays.
    other = _insert(engine, "feedback_items", project_id=seeded["project"], dataset_id=seeded["dataset"], text="ok")
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO comment_extractions (id, run_id, feedback_item_id, sentiment, feature_keys, "
                "feature_sentiments, feature_confidences, item_index, batch_index, created_at, updated_at) "
                "VALUES (:id, :run, :item, 'neutral', '[]', '{}', '{}', 1, 0, now(), now())"
            ),
            {"id": uuid.uuid4(), "run": seeded["run"], "item": other},
        )
    assert _one(engine, "SELECT bool_and(is_feedback) FROM comment_extractions") is True


@pytest.mark.parametrize(
    ("revision", "tables"),
    [
        ("drop_insight_reviews_rules", ("insight_reviews", "insight_rules")),
        ("drop_schedules_digests", ("import_schedules", "digest_subscriptions")),
    ],
)
def test_dropped_tables_come_back_on_downgrade_and_go_again_with_their_rows(seeded, revision, tables):
    engine = seeded["engine"]
    down = next(r.down_revision for r in _revisions_newest_first() if r.revision == revision)

    _downgrade(engine, down)
    assert set(tables) <= set(inspect(engine).get_table_names())
    for table in tables:
        columns = _column_names(engine, table)
        owners = {"project_id": seeded["project"], "user_id": seeded["user"], "workspace_id": seeded["workspace"]}
        _insert(engine, table, **{k: v for k, v in owners.items() if k in columns})
        assert _count(engine, table) == 1

    _upgrade(engine)
    assert not set(tables) & set(inspect(engine).get_table_names())
    assert _diff_against_models(engine) == []
    with engine.begin() as conn:  # nothing left references the project: it still deletes in one statement
        conn.execute(text("DELETE FROM projects WHERE id = :id"), {"id": seeded["project"]})
    assert _count(engine, "comment_extractions") == 0
