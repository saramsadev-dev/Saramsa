"""SQLAlchemy engine, declarative base and session handling.

Session model
-------------
The old Django code ran in autocommit mode: every ORM call was its own
transaction and was immediately visible to other processes (the frontend polls
analysis status while a Celery task writes it). To keep exactly those
semantics for the API, the Celery workers and the worker thread pools alike,
work is done in short-lived sessions:

    with session_scope() as s:          # opens, commits on success, closes
        s.add(obj)

Group several writes into one transaction with ``atomic()`` (the replacement
for ``django.db.transaction.atomic``). Inside an ``atomic()`` block every
``session_scope()`` reuses the same session and only the outermost block
commits; nested ``atomic()`` blocks become SAVEPOINTs.

``expire_on_commit=False`` so objects returned from a scope stay readable after
it closes. Load any relationship you need inside the scope.
"""

from __future__ import annotations

import contextlib
import contextvars
from datetime import datetime, timezone
from typing import Iterator, Optional

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from apis.config import settings


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


def _build_engine(url: Optional[str] = None) -> Engine:
    raw = url or settings.DATABASE_URL
    sa_url = make_url(raw)
    if sa_url.drivername in ("postgres", "postgresql"):
        sa_url = sa_url.set(drivername="postgresql+psycopg2")
    connect_args = {"connect_timeout": 10, "application_name": "saramsa-api"}
    if settings.DB_SSL_REQUIRE and "sslmode" not in sa_url.query:
        connect_args["sslmode"] = "require"
    return create_engine(
        sa_url,
        pool_size=settings.DB_POOL_SIZE,
        max_overflow=settings.DB_MAX_OVERFLOW,
        pool_pre_ping=True,  # Neon closes idle connections; equivalent of CONN_HEALTH_CHECKS
        pool_recycle=settings.DB_POOL_RECYCLE,
        connect_args=connect_args,
        future=True,
    )


engine: Engine = _build_engine()
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, autoflush=True, future=True)

# Query counter used by the performance middleware (replacement for
# django.db.connection.queries). The contextvar holds a mutable cell so counts
# made in worker threads (sync route handlers run in a thread pool with a copy
# of the context) are visible to the middleware that reset it.
_query_count: contextvars.ContextVar[Optional[list]] = contextvars.ContextVar("db_query_count", default=None)


@event.listens_for(Engine, "before_cursor_execute")
def _count_query(conn, cursor, statement, parameters, context, executemany):  # pragma: no cover - trivial
    cell = _query_count.get()
    if cell is not None:
        cell[0] += 1


def query_count() -> int:
    cell = _query_count.get()
    return cell[0] if cell is not None else 0


def reset_query_count() -> None:
    _query_count.set([0])


_atomic_session: contextvars.ContextVar[Optional[Session]] = contextvars.ContextVar("atomic_session", default=None)


@contextlib.contextmanager
def session_scope() -> Iterator[Session]:
    """One unit of work. Reuses the enclosing ``atomic()`` session if any."""
    outer = _atomic_session.get()
    if outer is not None:
        yield outer
        outer.flush()
        return
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()


@contextlib.contextmanager
def atomic() -> Iterator[Session]:
    """Run the block in one transaction (SAVEPOINT when nested)."""
    outer = _atomic_session.get()
    if outer is not None:
        with outer.begin_nested():
            yield outer
        return
    session = SessionLocal()
    token = _atomic_session.set(session)
    try:
        yield session
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        _atomic_session.reset(token)
        session.close()


def in_atomic_block() -> bool:
    return _atomic_session.get() is not None


def rebind_engine(url: str) -> Engine:
    """Point the shared engine/sessionmaker at another database (tests)."""
    global engine
    engine.dispose()
    engine = _build_engine(url)
    SessionLocal.configure(bind=engine)
    return engine


def import_all_models() -> None:
    """Import every model module so ``Base.metadata`` is complete."""
    import authentication.models  # noqa: F401
    import billing.models  # noqa: F401
    import feedback_analysis.models  # noqa: F401
    import integrations.models  # noqa: F401
    import work_items.models  # noqa: F401
