from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.features.insights.models import InsightReview, InsightRule


def add(session: Session, obj) -> None:
    session.add(obj)
    session.flush()


def reviews_by_key(session: Session, project_id: uuid.UUID, keys: list[str]) -> dict[str, InsightReview]:
    if not keys:
        return {}
    rows = session.scalars(
        select(InsightReview).where(InsightReview.project_id == project_id, InsightReview.insight_key.in_(keys))
    )
    return {r.insight_key: r for r in rows}


def get_review(session: Session, project_id: uuid.UUID, key: str) -> InsightReview | None:
    return session.scalars(
        select(InsightReview).where(InsightReview.project_id == project_id, InsightReview.insight_key == key)
    ).first()


def delete(session: Session, obj) -> None:
    session.delete(obj)
    session.flush()


def get_rule(session: Session, project_id: uuid.UUID) -> InsightRule | None:
    return session.scalars(select(InsightRule).where(InsightRule.project_id == project_id)).first()
