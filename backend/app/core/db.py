"""Database engine, declarative base and session handling.

API handlers receive one session per request through ``get_session``; the
service layer commits. Background jobs and scripts use ``session_scope()``,
which commits on success and rolls back on error.
"""

from __future__ import annotations

import contextlib
import uuid
from datetime import datetime, timezone
from typing import Iterator

from sqlalchemy import DateTime, create_engine
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from app.core.config import get_settings


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    """UUID primary key plus created/updated timestamps for every table."""

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


def _build_engine(url: str) -> Engine:
    settings = get_settings()
    sa_url = make_url(url)
    if sa_url.drivername in ("postgres", "postgresql"):
        sa_url = sa_url.set(drivername="postgresql+psycopg2")
    return create_engine(
        sa_url,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_pre_ping=True,
        pool_recycle=settings.db_pool_recycle_seconds,
        connect_args={"connect_timeout": 10, "application_name": "saramsa", "options": "-c timezone=UTC"},
    )


engine: Engine = _build_engine(get_settings().database_url)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, autoflush=True)


def direct_database_url(url: str) -> str:
    """The direct (non-pooled) endpoint for a Neon pooled URL; other URLs unchanged.

    Use it for work that needs one real session across transactions, such as the
    migration advisory lock: Neon's pooler runs PgBouncer in transaction mode.
    """
    sa_url = make_url(url)
    host = sa_url.host or ""
    endpoint, _, rest = host.partition(".")
    if not (endpoint.endswith("-pooler") and rest.endswith("neon.tech")):
        return url
    return url.replace(f"@{host}", f"@{endpoint.removesuffix('-pooler')}.{rest}", 1)


def rebind_engine(url: str) -> Engine:
    """Point the shared engine at another database (used by the test suite)."""
    global engine
    engine.dispose()
    engine = _build_engine(url)
    SessionLocal.configure(bind=engine)
    return engine


@contextlib.contextmanager
def session_scope() -> Iterator[Session]:
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()


def get_session() -> Iterator[Session]:
    """FastAPI dependency: one session per request.

    Services call ``session.commit()`` themselves, so a failed commit surfaces
    as an error response instead of happening after the response was sent.
    Anything left uncommitted is rolled back when the request ends.
    """
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


def import_all_models() -> None:
    """Import every slice's models so ``Base.metadata`` is complete."""
    from app.features import MODEL_MODULES

    for module in MODEL_MODULES:
        __import__(module)
