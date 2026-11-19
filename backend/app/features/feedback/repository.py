from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import func, insert, select, tuple_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.features.feedback.models import FeedbackDataset, FeedbackItem, FeedbackSource, FeedbackUpload, ImportSchedule


def add(session: Session, obj) -> None:
    session.add(obj)
    session.flush()


# --- Datasets and items ------------------------------------------------------------------


def list_datasets(session: Session, project_id: uuid.UUID) -> list[FeedbackDataset]:
    return list(
        session.scalars(
            select(FeedbackDataset)
            .where(FeedbackDataset.project_id == project_id)
            .order_by(FeedbackDataset.created_at.desc(), FeedbackDataset.id)
        )
    )


def get_dataset(session: Session, project_id: uuid.UUID, dataset_id: uuid.UUID) -> FeedbackDataset | None:
    return session.scalars(
        select(FeedbackDataset).where(FeedbackDataset.id == dataset_id, FeedbackDataset.project_id == project_id)
    ).first()


def get_dataset_of_source(session: Session, source_id: uuid.UUID) -> FeedbackDataset | None:
    return session.scalars(select(FeedbackDataset).where(FeedbackDataset.source_id == source_id)).first()


def datasets_of_sources(session: Session, source_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, uuid.UUID]:
    """source id → its dataset id."""
    if not source_ids:
        return {}
    rows = session.execute(
        select(FeedbackDataset.source_id, FeedbackDataset.id).where(FeedbackDataset.source_id.in_(source_ids))
    )
    return {source_id: dataset_id for source_id, dataset_id in rows}


def uploads_of(session: Session, dataset_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, FeedbackUpload]:
    if not dataset_ids:
        return {}
    uploads = session.scalars(select(FeedbackUpload).where(FeedbackUpload.dataset_id.in_(dataset_ids)))
    return {u.dataset_id: u for u in uploads}


def item_counts(session: Session, dataset_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, int]:
    if not dataset_ids:
        return {}
    rows = session.execute(
        select(FeedbackItem.dataset_id, func.count())
        .where(FeedbackItem.dataset_id.in_(dataset_ids))
        .group_by(FeedbackItem.dataset_id)
    )
    return {dataset_id: count for dataset_id, count in rows}


def add_items(session: Session, rows: list[dict[str, Any]]) -> None:
    if rows:
        session.execute(insert(FeedbackItem), rows)


def add_items_skipping_known(session: Session, rows: list[dict[str, Any]]) -> int:
    """Insert items, skipping any whose (dataset, external id) is already stored; returns how many were new."""
    if not rows:
        return 0
    result = session.execute(
        pg_insert(FeedbackItem)
        .on_conflict_do_nothing(index_elements=["dataset_id", "external_id"])
        .returning(FeedbackItem.id),
        rows,
    )
    return len(result.all())


def known_external_ids(session: Session, dataset_id: uuid.UUID, external_ids: Sequence[str]) -> set[str]:
    if not external_ids:
        return set()
    return set(
        session.scalars(
            select(FeedbackItem.external_id).where(
                FeedbackItem.dataset_id == dataset_id, FeedbackItem.external_id.in_(external_ids)
            )
        )
    )


def max_position(session: Session, dataset_id: uuid.UUID) -> int:
    return session.scalar(select(func.max(FeedbackItem.position)).where(FeedbackItem.dataset_id == dataset_id)) or 0


def list_items(
    session: Session,
    project_id: uuid.UUID,
    *,
    dataset_id: uuid.UUID | None,
    q: str | None,
    limit: int,
    offset: int,
) -> tuple[list[FeedbackItem], int]:
    conditions = [FeedbackItem.project_id == project_id]
    if dataset_id is not None:
        conditions.append(FeedbackItem.dataset_id == dataset_id)
    if q:
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        conditions.append(FeedbackItem.text.ilike(f"%{escaped}%", escape="\\"))
    total = session.scalar(select(func.count()).select_from(FeedbackItem).where(*conditions)) or 0
    items = session.scalars(
        select(FeedbackItem)
        .where(*conditions)
        .order_by(FeedbackItem.created_at, FeedbackItem.dataset_id, FeedbackItem.position, FeedbackItem.id)
        .limit(limit)
        .offset(offset)
    )
    return list(items), total


def items_after(
    session: Session, dataset_id: uuid.UUID, after: tuple[int, uuid.UUID] | None, limit: int
) -> list[FeedbackItem]:
    """The next ``limit`` items of a dataset in (position, id) order, after the key ``after``."""
    query = select(FeedbackItem).where(FeedbackItem.dataset_id == dataset_id)
    if after is not None:
        query = query.where(tuple_(FeedbackItem.position, FeedbackItem.id) > tuple_(*after))
    return list(session.scalars(query.order_by(FeedbackItem.position, FeedbackItem.id).limit(limit)))


def items_by_ids(session: Session, item_ids: Sequence[uuid.UUID]) -> list[FeedbackItem]:
    if not item_ids:
        return []
    return list(session.scalars(select(FeedbackItem).where(FeedbackItem.id.in_(list(item_ids)))))


def count_items(session: Session, dataset_id: uuid.UUID) -> int:
    return session.scalar(select(func.count()).select_from(FeedbackItem).where(FeedbackItem.dataset_id == dataset_id)) or 0


def find_dataset(session: Session, dataset_id: uuid.UUID) -> FeedbackDataset | None:
    return session.get(FeedbackDataset, dataset_id)


# --- Sources -------------------------------------------------------------------------------


def list_sources(session: Session, project_id: uuid.UUID) -> list[FeedbackSource]:
    return list(
        session.scalars(
            select(FeedbackSource).where(FeedbackSource.project_id == project_id).order_by(FeedbackSource.created_at)
        )
    )


def get_source(session: Session, project_id: uuid.UUID, source_id: uuid.UUID) -> FeedbackSource | None:
    return session.scalars(
        select(FeedbackSource).where(FeedbackSource.id == source_id, FeedbackSource.project_id == project_id)
    ).first()


def find_source(session: Session, source_id: uuid.UUID) -> FeedbackSource | None:
    return session.get(FeedbackSource, source_id)


def source_for_channel(session: Session, project_id: uuid.UUID, provider: str, channel_id: str) -> FeedbackSource | None:
    return session.scalars(
        select(FeedbackSource).where(
            FeedbackSource.project_id == project_id,
            FeedbackSource.provider == provider,
            FeedbackSource.channel_id == channel_id,
        )
    ).first()


def source_ids_of_projects(session: Session, project_ids: Sequence[uuid.UUID]) -> list[uuid.UUID]:
    if not project_ids:
        return []
    return list(
        session.scalars(
            select(FeedbackSource.id)
            .where(FeedbackSource.project_id.in_(project_ids))
            .order_by(FeedbackSource.created_at)
        )
    )


# --- Import schedules ----------------------------------------------------------------------


def get_schedule(session: Session, project_id: uuid.UUID) -> ImportSchedule | None:
    return session.scalars(select(ImportSchedule).where(ImportSchedule.project_id == project_id)).first()


def take_due_schedules(session: Session, now: datetime) -> list[ImportSchedule]:
    """Enabled schedules due at ``now``, locked; schedules another worker holds are skipped."""
    return list(
        session.scalars(
            select(ImportSchedule)
            .where(ImportSchedule.enabled.is_(True), ImportSchedule.next_run_at <= now)
            .order_by(ImportSchedule.next_run_at)
            .with_for_update(skip_locked=True)
        )
    )
