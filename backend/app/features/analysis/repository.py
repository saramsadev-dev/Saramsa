from __future__ import annotations

import uuid
from collections.abc import Iterator, Sequence
from typing import Any

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.features.analysis.models import ACTIVE_STATUSES, FINISHED_STATUSES, AnalysisRun, CommentExtraction


def add(session: Session, obj) -> None:
    session.add(obj)
    session.flush()


def next_display_number(session: Session, project_id: uuid.UUID) -> int:
    """The project's next run number; serialised per project until the transaction ends."""
    session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"analysis_runs:{project_id}"})
    current = session.scalar(
        select(func.coalesce(func.max(AnalysisRun.display_number), 0)).where(AnalysisRun.project_id == project_id)
    )
    return current + 1


def get_run(session: Session, run_id: uuid.UUID, *, for_update: bool = False) -> AnalysisRun | None:
    if for_update:
        return session.scalars(select(AnalysisRun).where(AnalysisRun.id == run_id).with_for_update()).first()
    return session.get(AnalysisRun, run_id)


def get_project_run(session: Session, project_id: uuid.UUID, run_id: uuid.UUID) -> AnalysisRun | None:
    run = session.get(AnalysisRun, run_id)
    return run if run is not None and run.project_id == project_id else None


def current_status(session: Session, run_id: uuid.UUID) -> str | None:
    """The status as committed now (another request may have cancelled or deleted the run)."""
    return session.scalar(select(AnalysisRun.status).where(AnalysisRun.id == run_id))


def list_runs(session: Session, project_id: uuid.UUID, *, limit: int, offset: int) -> tuple[list[AnalysisRun], int]:
    where = AnalysisRun.project_id == project_id
    total = session.scalar(select(func.count()).select_from(AnalysisRun).where(where))
    rows = session.scalars(
        select(AnalysisRun)
        .where(where)
        .order_by(AnalysisRun.created_at.desc(), AnalysisRun.display_number.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(rows), total


def latest_finished(session: Session, project_id: uuid.UUID) -> AnalysisRun | None:
    return session.scalars(
        select(AnalysisRun)
        .where(AnalysisRun.project_id == project_id, AnalysisRun.status.in_(FINISHED_STATUSES))
        .order_by(AnalysisRun.created_at.desc(), AnalysisRun.display_number.desc())
        .limit(1)
    ).first()


def latest_finished_for_projects(session: Session, project_ids: Sequence[uuid.UUID]) -> list[Any]:
    """Per project with a finished run, its newest one: ``(project_id, id, status, created_at,
    completed_at, items_classified, totals)`` rows, ``totals`` the results' totals JSON."""
    if not project_ids:
        return []
    query = (
        select(
            AnalysisRun.project_id, AnalysisRun.id, AnalysisRun.status, AnalysisRun.created_at,
            AnalysisRun.completed_at, AnalysisRun.items_classified, AnalysisRun.results["totals"].label("totals"),
        )
        .where(AnalysisRun.project_id.in_(project_ids), AnalysisRun.status.in_(FINISHED_STATUSES))
        .distinct(AnalysisRun.project_id)
        .order_by(AnalysisRun.project_id, AnalysisRun.created_at.desc(), AnalysisRun.display_number.desc())
    )
    return list(session.execute(query))


def list_finished(session: Session, project_id: uuid.UUID, *, limit: int) -> list[AnalysisRun]:
    """The project's ``completed`` / ``partial`` runs, newest first."""
    query = select(AnalysisRun).where(AnalysisRun.project_id == project_id, AnalysisRun.status.in_(FINISHED_STATUSES))
    return list(session.scalars(
        query.order_by(AnalysisRun.created_at.desc(), AnalysisRun.display_number.desc()).limit(limit)
    ))


_ACTIVITY_COLUMNS = (
    AnalysisRun.id, AnalysisRun.project_id, AnalysisRun.display_number, AnalysisRun.name, AnalysisRun.status,
    AnalysisRun.items_total,
    AnalysisRun.started_at, AnalysisRun.created_at, AnalysisRun.completed_at, AnalysisRun.updated_at,
)


def active_runs_for_projects(session: Session, project_ids: Sequence[uuid.UUID]) -> list[Any]:
    """Every ``queued`` / ``running`` run of the projects, oldest first (``_ACTIVITY_COLUMNS`` rows)."""
    if not project_ids:
        return []
    query = (
        select(*_ACTIVITY_COLUMNS)
        .where(AnalysisRun.project_id.in_(project_ids), AnalysisRun.status.in_(ACTIVE_STATUSES))
        .order_by(AnalysisRun.created_at, AnalysisRun.id)
    )
    return list(session.execute(query))


def recently_ended_runs_for_projects(
    session: Session, project_ids: Sequence[uuid.UUID], statuses: Sequence[str], *, limit: int
) -> list[Any]:
    """The newest runs of the projects that ended in one of ``statuses``, by when they ended."""
    if not project_ids:
        return []
    ended = func.coalesce(AnalysisRun.completed_at, AnalysisRun.updated_at)
    query = (
        select(*_ACTIVITY_COLUMNS)
        .where(AnalysisRun.project_id.in_(project_ids), AnalysisRun.status.in_(statuses))
        .order_by(ended.desc(), AnalysisRun.id)
        .limit(limit)
    )
    return list(session.execute(query))


def delete_run(session: Session, run: AnalysisRun) -> None:
    session.delete(run)
    session.flush()


# --- Extractions -------------------------------------------------------------------------------


def extracted_item_ids(session: Session, run_id: uuid.UUID) -> set[uuid.UUID]:
    return set(session.scalars(select(CommentExtraction.feedback_item_id).where(CommentExtraction.run_id == run_id)))


def add_extractions(session: Session, rows: Sequence[dict[str, Any]]) -> None:
    """Insert rows, skipping items the run already has (a duplicate delivery of the same batch)."""
    if rows:
        session.execute(
            pg_insert(CommentExtraction).values(list(rows)).on_conflict_do_nothing(
                index_elements=["run_id", "feedback_item_id"]
            )
        )


def count_extractions(session: Session, run_id: uuid.UUID) -> int:
    return session.scalar(
        select(func.count()).select_from(CommentExtraction).where(CommentExtraction.run_id == run_id)
    ) or 0


def delete_extractions(session: Session, run_id: uuid.UUID) -> None:
    session.execute(delete(CommentExtraction).where(CommentExtraction.run_id == run_id))


def iter_extractions(session: Session, run_id: uuid.UUID, *, batch_size: int = 1000) -> Iterator[CommentExtraction]:
    """Every extraction of a run, keyset-paged by id."""
    after: uuid.UUID | None = None
    while True:
        query = select(CommentExtraction).where(CommentExtraction.run_id == run_id)
        if after is not None:
            query = query.where(CommentExtraction.id > after)
        batch = list(session.scalars(query.order_by(CommentExtraction.id).limit(batch_size)))
        yield from batch
        if len(batch) < batch_size:
            return
        after = batch[-1].id


def list_extractions(
    session: Session,
    run_id: uuid.UUID,
    *,
    feature: str | None,
    sentiment: str | None,
    limit: int,
    offset: int,
) -> tuple[list[CommentExtraction], int]:
    """A page of a run's extractions. ``feature`` ``"none"`` selects unmapped comments; with a
    feature, ``sentiment`` is the sentiment about that feature, else the comment's overall one."""
    conditions = [CommentExtraction.run_id == run_id]
    if feature == "none":
        conditions.append(CommentExtraction.feature_keys == text("'[]'::jsonb"))
    elif feature:
        conditions.append(CommentExtraction.feature_keys.contains([feature]))
    if sentiment:
        if feature and feature != "none":
            conditions.append(CommentExtraction.feature_sentiments[feature].astext == sentiment)
        else:
            conditions.append(CommentExtraction.sentiment == sentiment)
    total = session.scalar(select(func.count()).select_from(CommentExtraction).where(*conditions))
    rows = session.scalars(
        select(CommentExtraction)
        .where(*conditions)
        .order_by(CommentExtraction.item_index, CommentExtraction.id)
        .limit(limit)
        .offset(offset)
    )
    return list(rows), total


def set_counters(session: Session, run_id: uuid.UUID, **values: Any) -> None:
    session.execute(update(AnalysisRun).where(AnalysisRun.id == run_id).values(**values))
