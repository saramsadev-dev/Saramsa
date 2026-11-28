"""Health probes must not keep a scale-to-zero database awake.

/health/live never touches the database; /health/ready reuses a successful database check for
HEALTH_DB_CACHE_SECONDS; /health/ready?deep=1 always queries (startup probe, post-deploy check).
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.db import get_session


class _Session:
    """Stands in for the request session; counts queries and can fail them."""

    def __init__(self) -> None:
        self.queries = 0
        self.fail = False

    def execute(self, *_args, **_kwargs):
        self.queries += 1
        if self.fail:
            raise RuntimeError("database unreachable")

    def rollback(self) -> None: ...

    def close(self) -> None: ...


@pytest.fixture
def db(_app):
    fake = _Session()
    _app.dependency_overrides[get_session] = lambda: fake
    yield fake
    _app.dependency_overrides.pop(get_session, None)


@pytest.fixture
def probe(_app, db) -> TestClient:
    return TestClient(_app, raise_server_exceptions=False)


def test_liveness_never_queries_the_database(probe, db):
    for _ in range(5):
        assert probe.get("/health/live").status_code == 200
    assert db.queries == 0


def test_readiness_reuses_a_successful_check(probe, db, monkeypatch):
    monkeypatch.setattr(get_settings(), "health_db_cache_seconds", 300.0)
    first = probe.get("/health/ready")
    assert first.status_code == 200
    assert first.json() == {"status": "ok", "database": "up", "cached": False}
    for _ in range(10):
        resp = probe.get("/api/v1/health/ready")
        assert resp.status_code == 200
        assert resp.json()["cached"] is True
    assert db.queries == 1


def test_deep_readiness_always_queries(probe, db, monkeypatch):
    monkeypatch.setattr(get_settings(), "health_db_cache_seconds", 300.0)
    probe.get("/health/ready")
    db.fail = True
    # The cached answer would say "up"; the deep check sees the outage.
    assert probe.get("/health/ready").status_code == 200
    deep = probe.get("/health/ready?deep=1")
    assert deep.status_code == 503
    assert deep.json()["database"] == "down"
    assert db.queries == 2


def test_failures_are_not_cached(probe, db, monkeypatch):
    monkeypatch.setattr(get_settings(), "health_db_cache_seconds", 300.0)
    db.fail = True
    assert probe.get("/health/ready").status_code == 503
    db.fail = False
    resp = probe.get("/health/ready")
    assert resp.status_code == 200 and resp.json()["cached"] is False
    assert db.queries == 2


def test_a_failed_deep_check_drops_the_cached_success(probe, db, monkeypatch):
    monkeypatch.setattr(get_settings(), "health_db_cache_seconds", 300.0)
    probe.get("/health/ready")
    db.fail = True
    assert probe.get("/health/ready?deep=true").status_code == 503
    assert probe.get("/health/ready").status_code == 503


def test_cache_can_be_disabled(probe, db, monkeypatch):
    monkeypatch.setattr(get_settings(), "health_db_cache_seconds", 0.0)
    for _ in range(3):
        assert probe.get("/health/ready").json()["cached"] is False
    assert db.queries == 3


def test_readiness_against_the_real_database(client):
    resp = client.get("/health/ready?deep=1")
    assert resp.status_code == 200
    assert resp.json()["database"] == "up"


def test_engine_does_not_poll_an_idle_database():
    """pool_pre_ping and pool_recycle act on checkout only; nothing runs while the pool is idle."""
    from app.core.db import engine

    assert engine.pool._pre_ping is True
    assert engine.pool._recycle == get_settings().db_pool_recycle_seconds


def test_null_pool_keeps_no_idle_connection(monkeypatch):
    """DB_NULL_POOL=true: a connection is closed as soon as its session returns it."""
    from sqlalchemy import text
    from sqlalchemy.pool import NullPool

    from app.core import db
    from app.conftest import TEST_DATABASE_URL

    monkeypatch.setattr(get_settings(), "db_null_pool", True)
    eng = db._build_engine(TEST_DATABASE_URL)
    try:
        assert isinstance(eng.pool, NullPool)
        with eng.connect() as conn:
            assert conn.execute(text("select 1")).scalar() == 1
    finally:
        eng.dispose()
