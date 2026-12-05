from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import and_, case, delete, func, select
from sqlalchemy.orm import Session

from app.features.work_items.models import UserStory, WorkItem, WorkItemQualityRule

_PRIORITY_RANK = case(
    (WorkItem.priority == "critical", 0), (WorkItem.priority == "high", 1), (WorkItem.priority == "medium", 2), else_=3
)
#: The impact score generation stored (``priority_breakdown.score``); null for items without one.
IMPACT_SCORE = WorkItem.priority_breakdown["score"].as_float()
#: Customers citing the item (``priority_breakdown.customer_count``); null for items without one.
CUSTOMERS = WorkItem.priority_breakdown["customer_count"].as_integer()
#: Impact order: priority, then customers, then impact score (most first), then creation. Priority
#: already weighs severity; within one priority, the issue more customers report comes first.
IMPACT_ORDER = (
    _PRIORITY_RANK, CUSTOMERS.desc().nulls_last(), IMPACT_SCORE.desc().nulls_last(), WorkItem.created_at, WorkItem.id,
)


def add(session: Session, obj) -> None:
    session.add(obj)
    session.flush()


def add_all(session: Session, objs: Sequence) -> None:
    session.add_all(objs)
    session.flush()


def delete_obj(session: Session, obj) -> None:
    session.delete(obj)
    session.flush()


# --- User stories -------------------------------------------------------------------------------


def get_story(session: Session, project_id: uuid.UUID, story_id: uuid.UUID) -> UserStory | None:
    return session.scalars(select(UserStory).where(UserStory.id == story_id, UserStory.project_id == project_id)).first()


def story_statuses_for_run(session: Session, project_id: uuid.UUID, run_id: uuid.UUID) -> set[str]:
    """The statuses of the run's user stories (one entry per distinct status)."""
    return set(session.scalars(
        select(UserStory.status).where(UserStory.project_id == project_id, UserStory.analysis_run_id == run_id).distinct()
    ))


def lock_story(session: Session, story_id: uuid.UUID) -> UserStory | None:
    """Lock the story row and read it fresh: sessions keep objects after commit
    (expire_on_commit=False), and another attempt may have changed the row meanwhile."""
    return session.scalars(
        select(UserStory).where(UserStory.id == story_id).with_for_update()
        .execution_options(populate_existing=True)
    ).first()


def list_stories(
    session: Session, project_id: uuid.UUID, *, analysis_run_id: uuid.UUID | None, limit: int, offset: int
) -> tuple[list[UserStory], int]:
    where = [UserStory.project_id == project_id]
    if analysis_run_id is not None:
        where.append(UserStory.analysis_run_id == analysis_run_id)
    total = session.scalar(select(func.count()).select_from(UserStory).where(*where)) or 0
    rows = session.scalars(
        select(UserStory).where(*where).order_by(UserStory.created_at.desc(), UserStory.id).limit(limit).offset(offset)
    ).all()
    return list(rows), total


def stories_in(session: Session, project_id: uuid.UUID, ids: Sequence[uuid.UUID]) -> list[UserStory]:
    return list(session.scalars(select(UserStory).where(UserStory.project_id == project_id, UserStory.id.in_(ids))))


def item_counts(session: Session, story_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, int]:
    if not story_ids:
        return {}
    rows = session.execute(
        select(WorkItem.user_story_id, func.count())
        .where(WorkItem.user_story_id.in_(story_ids), WorkItem.status != "merged")
        .group_by(WorkItem.user_story_id)
    ).all()
    return dict(rows)


def delete_story_items(session: Session, story_id: uuid.UUID) -> None:
    session.execute(delete(WorkItem).where(WorkItem.user_story_id == story_id))


# --- Work items ---------------------------------------------------------------------------------


def effective_status(now: datetime):
    """``status`` as users see it: a snooze whose time has come is ``pending``."""
    return case(
        (and_(WorkItem.status == "snoozed", WorkItem.snoozed_until.is_not(None), WorkItem.snoozed_until <= now), "pending"),
        else_=WorkItem.status,
    )


def get_item(session: Session, project_id: uuid.UUID, item_id: uuid.UUID, *, for_update: bool = False) -> WorkItem | None:
    query = select(WorkItem).where(WorkItem.id == item_id, WorkItem.project_id == project_id)
    if for_update:
        query = query.with_for_update()
    return session.scalars(query).first()


def items_in(session: Session, project_id: uuid.UUID, ids: Sequence[uuid.UUID]) -> list[WorkItem]:
    return list(session.scalars(select(WorkItem).where(WorkItem.project_id == project_id, WorkItem.id.in_(ids))))


def list_items(
    session: Session,
    project_id: uuid.UUID,
    *,
    now: datetime,
    status: str | None,
    feature_key: str | None,
    user_story_id: uuid.UUID | None,
    priority: str | None,
    limit: int,
    offset: int,
    analysis_run_id: uuid.UUID | None = None,
) -> tuple[list[WorkItem], int]:
    where = [WorkItem.project_id == project_id]
    if status is None:
        where.append(WorkItem.status != "merged")
    else:
        where.append(effective_status(now) == status)
    if feature_key is not None:
        where.append(WorkItem.feature_key == feature_key)
    if user_story_id is not None:
        where.append(WorkItem.user_story_id == user_story_id)
    if analysis_run_id is not None:
        # Every generation (user story) made from that run, not only the newest.
        where.append(
            WorkItem.user_story_id.in_(select(UserStory.id).where(UserStory.analysis_run_id == analysis_run_id))
        )
    if priority is not None:
        where.append(WorkItem.priority == priority)
    total = session.scalar(select(func.count()).select_from(WorkItem).where(*where)) or 0
    rows = session.scalars(
        select(WorkItem).where(*where).order_by(*IMPACT_ORDER).limit(limit).offset(offset)
    ).all()
    return list(rows), total


def impact_ranks(session: Session, story_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, int]:
    """Each item's 1-based rank by impact within its generation (user story), merged items left
    out (they have no rank)."""
    if not story_ids:
        return {}
    rank = func.row_number().over(partition_by=WorkItem.user_story_id, order_by=IMPACT_ORDER)
    rows = session.execute(
        select(WorkItem.id, rank).where(WorkItem.user_story_id.in_(set(story_ids)), WorkItem.status != "merged")
    ).all()
    return dict(rows)


def status_counts(session: Session, project_id: uuid.UUID, *, now: datetime, week_start: datetime) -> dict[str, int]:
    status = effective_status(now)
    recent = WorkItem.status_changed_at >= week_start
    row = session.execute(
        select(
            func.count().filter(status == "pending"),
            func.count().filter(status == "snoozed"),
            func.count().filter(status == "approved"),
            func.count().filter(status == "dismissed"),
            func.count().filter(status == "approved", recent),
            func.count().filter(status == "dismissed", recent),
        ).where(WorkItem.project_id == project_id)
    ).one()
    keys = ("pending", "snoozed", "approved", "dismissed", "approved_this_week", "dismissed_this_week")
    return dict(zip(keys, row, strict=True))


def delete_items(session: Session, project_id: uuid.UUID, ids: Sequence[uuid.UUID]) -> list[uuid.UUID]:
    """Delete exactly these items of the project; returns the ids deleted."""
    result = session.execute(
        delete(WorkItem).where(WorkItem.project_id == project_id, WorkItem.id.in_(ids)).returning(WorkItem.id)
    )
    return list(result.scalars())


# --- Quality rules ------------------------------------------------------------------------------


def get_rule(session: Session, project_id: uuid.UUID) -> WorkItemQualityRule | None:
    return session.scalars(select(WorkItemQualityRule).where(WorkItemQualityRule.project_id == project_id)).first()


def count_open_by_project(session: Session, project_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, int]:
    """Work items per project that are neither dismissed nor merged into another item."""
    if not project_ids:
        return {}
    rows = session.execute(
        select(WorkItem.project_id, func.count())
        .where(WorkItem.project_id.in_(project_ids), WorkItem.status.not_in(("dismissed", "merged")))
        .group_by(WorkItem.project_id)
    )
    return {key: value for key, value in rows}
