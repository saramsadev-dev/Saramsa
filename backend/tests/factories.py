"""Tiny helpers for creating rows in tests (replacement for
``Model.objects.create`` / ``.get`` / ``.filter``)."""

from __future__ import annotations

from typing import Any, List, Optional, Type, TypeVar

from sqlalchemy import func, select

from apis.db import session_scope

T = TypeVar("T")


def create(model: Type[T], **values: Any) -> T:
    with session_scope() as s:
        obj = model(**values)
        s.add(obj)
        s.flush()
        s.refresh(obj)
        return obj


def get(model: Type[T], **filters: Any) -> Optional[T]:
    with session_scope() as s:
        return s.scalars(select(model).filter_by(**filters)).first()


def filter_(model: Type[T], **filters: Any) -> List[T]:
    with session_scope() as s:
        return list(s.scalars(select(model).filter_by(**filters)))


def count(model: Type[Any], **filters: Any) -> int:
    with session_scope() as s:
        return s.scalar(select(func.count()).select_from(model).filter_by(**filters))


def update(obj: T, **values: Any) -> T:
    with session_scope() as s:
        merged = s.merge(obj)
        for key, value in values.items():
            setattr(merged, key, value)
        s.flush()
        return merged
