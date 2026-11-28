"""Test bootstrap for the whole ``app`` package.

Tests run against a real local Postgres. Point ``TEST_DATABASE_URL`` at a
server where the user may create databases; the default matches the local
setup (Postgres 16 on port 5432, user ``saramsa``). The schema is built from
the models once per session and every table is truncated after each test.
Jobs run inline, in-process.
"""

from __future__ import annotations

import os

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://saramsa:saramsa@localhost:5432/saramsa_test"
)
os.environ.update(
    {
        "ENVIRONMENT": "test",
        "DATABASE_URL": TEST_DATABASE_URL,
        "SECRET_KEY": "test-secret-key",
        "PASSWORD_HASH_ROUNDS": "4",
        "JOB_RUNNER": "inline",
        "RATE_LIMIT_ENABLED": "false",
        "EMAIL_BACKEND": "memory",
        "FRONTEND_BASE_URL": "http://localhost:3000",
        "AZURE_EMAIL_CONNECTION_STRING": "",
        "APPLICATIONINSIGHTS_CONNECTION_STRING": "",
        "OTEL_CONSOLE_EXPORTER": "false",
        # Azure OpenAI never gets a real request from tests: point at a dead
        # host; tests that call the LLM script the HTTP exchange (fake_azure).
        "AZURE_OPENAI_ENDPOINT": "https://azure-openai.invalid",
        "AZURE_OPENAI_API_KEY": "test-key",
        "AZURE_OPENAI_DEPLOYMENT": "gpt-5-mini",
        "AZURE_OPENAI_EMBEDDING_ENDPOINT": "",
        "AZURE_OPENAI_EMBEDDING_DEPLOYMENT": "text-embedding-3-small",
        # Most tests script one discovery reply (the sample method); cluster tests switch it on.
        "DISCOVERY_METHOD": "sample",
        # PII masking is off unless a test turns it on and scripts the Language service.
        "PII_MASKING_ENABLED": "false",
        "PII_LANGUAGE_ENDPOINT": "",
        "PII_LANGUAGE_KEY": "",
        "LLM_PROVIDER": "azure",
        "LLM_PRICING_JSON": "",
        "LLM_PRICING_VERSION": "",
    }
)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402


def _ensure_database(url: str) -> None:
    sa_url = make_url(url)
    admin = create_engine(sa_url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        exists = conn.scalar(text("select 1 from pg_database where datname = :n"), {"n": sa_url.database})
        if not exists:
            conn.execute(text(f'CREATE DATABASE "{sa_url.database}"'))
    admin.dispose()


@pytest.fixture(scope="session", autouse=True)
def _schema():
    from app.core.db import Base, engine, import_all_models

    _ensure_database(TEST_DATABASE_URL)
    import_all_models()
    # A fresh schema, not drop_all: tables whose models were removed would otherwise linger and
    # block dropping the tables they reference.
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    Base.metadata.create_all(engine)
    yield
    engine.dispose()


@pytest.fixture(autouse=True)
def _clean_state():
    yield
    from app.core.db import Base, engine
    from app.core.rate_limit import limiter
    from app.infrastructure.email import outbox

    # One round trip of DELETEs, children first. On the handful of rows a test
    # leaves behind this is several times faster than TRUNCATE, which pays a
    # fixed per-table cost even for empty tables. Keys are UUIDs, so there are
    # no sequences to restart.
    tables = reversed(Base.metadata.sorted_tables)
    statements = "; ".join(f'DELETE FROM "{t.name}"' for t in tables)
    if statements:
        with engine.begin() as conn:
            conn.exec_driver_sql(statements)
    limiter.reset()
    outbox.clear()
    from app.core.health import reset_db_probe_cache

    reset_db_probe_cache()


@pytest.fixture(scope="session")
def _app():
    from app.main import create_app

    return create_app()


@pytest.fixture
def client(_app) -> TestClient:
    return TestClient(_app)


@pytest.fixture
def db():
    from app.core.db import session_scope

    with session_scope() as session:
        yield session


# Shared test helpers (make_user, make_workspace, add_member, ...): see docs/architecture.md.
from app.features.identity.tests.fixtures import *  # noqa: E402,F401,F403
from app.features.workspaces.tests.fixtures import *  # noqa: E402,F401,F403
from app.features.projects.tests.fixtures import *  # noqa: E402,F401,F403
