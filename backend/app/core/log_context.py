"""Who and what the current request or background job is about, attached to every log record.

Fields: ``request_id``, ``user_id``, ``workspace_id``, ``project_id``, ``job``, ``run_id``. They
appear on console log lines and as custom dimensions in Application Insights, so one query
finds everything a request or a run did. Never put comment text, emails or names here.

One dict per request or job lives in a context variable and is shared by reference, so a value
bound in a FastAPI dependency (which may run in another thread) is visible to the endpoint and
to everything it calls. Thread pools don't inherit context variables: submit work through
``in_context(fn)`` so log lines from worker threads keep the fields.
"""

from __future__ import annotations

import contextvars
import functools
import logging
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any, TypeVar

FIELDS = ("request_id", "user_id", "workspace_id", "project_id", "job", "run_id")

_fields: contextvars.ContextVar[dict[str, str] | None] = contextvars.ContextVar("saramsa_log_context", default=None)
_SAFE_ID = re.compile(r"[^A-Za-z0-9._:-]")

T = TypeVar("T")


def _clean(values: dict[str, Any]) -> dict[str, str]:
    return {k: _SAFE_ID.sub("", str(v))[:64] for k, v in values.items() if k in FIELDS and v is not None}


def current() -> dict[str, str]:
    """A copy of the current fields."""
    return dict(_fields.get() or {})


def bind(**values: Any) -> None:
    """Add fields to the current request or job. Outside one, starts a context for this thread."""
    fields = _fields.get()
    if fields is None:
        fields = {}
        _fields.set(fields)
    fields.update(_clean(values))


@contextmanager
def scope(**values: Any) -> Iterator[None]:
    """A new context (one request or one job) holding the current fields plus ``values``."""
    token = _fields.set({**current(), **_clean(values)})
    try:
        yield
    finally:
        _fields.reset(token)


def in_context(fn: Callable[..., T]) -> Callable[..., T]:
    """``fn`` run with the caller's fields, for handing work to a thread pool."""
    fields = _fields.get()

    @functools.wraps(fn)
    def run(*args: Any, **kwargs: Any) -> T:
        token = _fields.set(fields)
        try:
            return fn(*args, **kwargs)
        finally:
            _fields.reset(token)

    return run


class ContextFilter(logging.Filter):
    """Copies the current fields onto each log record (values passed in ``extra`` win)."""

    def filter(self, record: logging.LogRecord) -> bool:
        for key, value in (_fields.get() or {}).items():
            if not hasattr(record, key):
                setattr(record, key, value)
        return True
