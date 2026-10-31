"""pytest bootstrap for the backend.

Tests run against a real PostgreSQL database (the same engine as production;
SQLite cannot represent JSONB or partial unique indexes). Point
``TEST_DATABASE_URL`` at a disposable server; the default matches the
docker container used in development:

    docker run -d --name saramsa-fa-pg -e POSTGRES_USER=saramsa \\
        -e POSTGRES_PASSWORD=saramsa -p 55432:5432 postgres:16-alpine

The schema is created from the SQLAlchemy models once per session and every
table is truncated after each test. Redis is replaced by the in-memory cache,
Celery runs tasks eagerly and email goes to ``apis.infrastructure.email.outbox``.
"""

from __future__ import annotations

import os

os.environ.update({
    "DEBUG": "True",
    "SARAMSA_TESTING": "True",
    "SECRET_KEY": os.environ.get("TEST_SECRET_KEY", "test-secret-key"),
    "ALLOWED_HOSTS": "127.0.0.1,localhost,testserver",
    "DB_SSL_REQUIRE": "false",
    "ALLOW_IN_MEMORY_CACHE": "true",
    "CELERY_TASK_ALWAYS_EAGER": "true",
    "EMAIL_BACKEND": "locmem",
})
os.environ.pop("REDIS_URL", None)
os.environ.pop("CELERY_BROKER_URL", None)
os.environ.pop("CELERY_RESULT_BACKEND", None)
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://saramsa:saramsa@localhost:55432/saramsa_test"
)

import pytest  # noqa: E402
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
def _database_schema():
    from apis.db import Base, engine, import_all_models

    _ensure_database(os.environ["DATABASE_URL"])
    import_all_models()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield
    engine.dispose()


@pytest.fixture(autouse=True)
def _isolate_test_state():
    """Truncate every table and reset the cache and outbox after each test."""
    yield
    from apis.db import Base, engine
    from apis.infrastructure import email

    tables = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    email.outbox.clear()
    try:
        from apis.infrastructure.cache_service import get_cache_service

        cache = get_cache_service()
        if getattr(cache, "memory_cache", None) is not None:
            cache.memory_cache.clear()
        else:
            cache.clear_pattern("*")
    except Exception:
        pass


@pytest.fixture
def app():
    from apis.main import create_app

    return create_app()


@pytest.fixture
def api_client(app):
    from tests.client import ApiTestClient

    with ApiTestClient(app) as client:
        yield client
