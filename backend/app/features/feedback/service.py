"""Getting customer feedback into a project: file uploads, pasted feedback and channels synced
from Slack, each landing in a dataset of feedback items, plus the project's import schedule.

Every way in runs the same gates: at most ``FEEDBACK_MAX_ITEMS_PER_UPLOAD`` items, English only
(``language.py``), PII masked before storage when enabled (``pii.py``). Uploads are processed in
the request: parse, find the text columns of a table with one model call, check, store. A
failure stores nothing and answers with the reason.

Viewers read datasets, items, sources and the schedule; editors upload, paste, manage sources,
sync and set the schedule (enforced by the routes' ``require_project_role``).
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime
from typing import BinaryIO

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import utcnow
from app.core.errors import AppError, Conflict, NotFound, ValidationFailed
from app.features.feedback import columns, parsing, pii
from app.features.feedback import repository as repo
from app.features.feedback.columns import ItemDraft
from app.features.feedback.language import require_english
from app.features.feedback.models import FeedbackDataset, FeedbackItem, FeedbackSource, FeedbackUpload, ImportSchedule
from app.features.feedback.schedule import next_run_after
from app.features.feedback.schemas import (
    DatasetCreate,
    DatasetOut,
    FeedbackItemOut,
    ImportQueuedOut,
    ImportScheduleIn,
    ImportScheduleOut,
    SourceCreate,
    SourceOut,
    UploadOut,
)
from app.features.integrations import fetch_channel_messages, find_account
from app.features.projects import ProjectContext, get_project
from app.infrastructure.llm import UsageContext
from app.jobs import enqueue

logger = logging.getLogger(__name__)

SYNC_JOB = "feedback.sync_source"
DEFAULT_SCHEDULE = ImportScheduleOut(
    enabled=False, cadence="daily", hour_utc=2, day_of_week=None, next_run_at=None, last_run_at=None
)


@dataclass(frozen=True)
class DatasetInfo:
    """A dataset as other slices see it."""

    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    kind: str
    source_id: uuid.UUID | None
    item_count: int
    created_at: datetime
    #: The item ``attributes`` key holding each row's feature/category label, when the upload
    #: had such a column (it seeds the project's feature taxonomy).
    category_key: str | None = None


@dataclass(frozen=True)
class FeedbackItemInfo:
    """One feedback item as other slices see it. ``attributes`` holds context (plan, rating...)."""

    id: uuid.UUID
    text: str
    author: str | None
    posted_at: datetime | None
    attributes: dict
    external_id: str | None


# --- Shared gates --------------------------------------------------------------------------


def _check_and_mask(drafts: list[ItemDraft]) -> list[pii.MaskedText]:
    limit = get_settings().feedback_max_items_per_upload
    if len(drafts) > limit:
        raise ValidationFailed(
            f"Too many comments: at most {limit} can be imported at once (got {len(drafts)})",
            details={"limit": limit, "count": len(drafts)},
        )
    texts = [d.text for d in drafts]
    require_english(texts)
    return pii.mask_texts(texts)


def _store_items(session: Session, dataset: FeedbackDataset, drafts: list[ItemDraft], masked: list[pii.MaskedText]) -> None:
    repo.add_items(
        session,
        [
            {
                "project_id": dataset.project_id,
                "dataset_id": dataset.id,
                "position": position,
                "text": m.text,
                "author": d.author,
                "posted_at": d.posted_at,
                "attributes": d.attributes,
                "external_id": d.external_id,
                "pii_masked": m.masked,
            }
            for position, (d, m) in enumerate(zip(drafts, masked), start=1)
        ],
    )


def _dataset_outs(session: Session, datasets: list[FeedbackDataset]) -> list[DatasetOut]:
    ids = [d.id for d in datasets]
    counts = repo.item_counts(session, ids)
    uploads = repo.uploads_of(session, ids)
    return [
        DatasetOut(
            id=d.id,
            project_id=d.project_id,
            name=d.name,
            kind=d.kind,
            source_id=d.source_id,
            item_count=counts.get(d.id, 0),
            upload=UploadOut.model_validate(uploads[d.id]) if d.id in uploads else None,
            created_by_id=d.created_by_id,
            created_at=d.created_at,
            updated_at=d.updated_at,
        )
        for d in datasets
    ]


def _dataset_or_404(session: Session, ctx: ProjectContext, dataset_id: uuid.UUID) -> FeedbackDataset:
    dataset = repo.get_dataset(session, ctx.id, dataset_id)
    if dataset is None:
        raise NotFound("Dataset not found")
    return dataset


# --- Uploads ---------------------------------------------------------------------------------


def _read_limited(stream: BinaryIO) -> bytes:
    limit = get_settings().upload_max_bytes
    content = stream.read(limit + 1)
    if len(content) > limit:
        size = f"{limit // (1024 * 1024)} MB" if limit >= 1024 * 1024 else f"{limit} bytes"
        raise parsing.FileTooLarge(f"The file is larger than the {size} upload limit", details={"maxBytes": limit})
    if not content:
        raise ValidationFailed("The file is empty")
    return content


def _plural(n: int, one: str, many: str) -> str:
    return one.format(n=n) if n == 1 else many.format(n=n)


def upload_file(
    session: Session,
    ctx: ProjectContext,
    *,
    filename: str,
    content_type: str | None,
    stream: BinaryIO,
    name: str | None = None,
) -> DatasetOut:
    """Parse an uploaded file into a new dataset."""
    fmt = parsing.detect_format(filename)
    content = _read_limited(stream)
    parsed = parsing.parse(fmt, content)

    classification = columns.Classification()
    warnings: list[str] = []
    if parsed.is_table:
        classification = columns.classify_columns(
            parsed.headers,
            parsed.rows,
            context=UsageContext(
                task_type=columns.TASK_TYPE, workspace_id=ctx.workspace_id, project_id=ctx.id, user_id=ctx.user.id
            ),
        )
        if not classification.text_columns:
            raise ValidationFailed(
                "Could not find a feedback text column: no column looks like free-form feedback. "
                "Rename the text column to something like 'feedback' or 'comment' and upload again",
                details={"columns": parsed.headers},
            )
        drafts, skipped = columns.build_items(parsed.rows, classification)
        if skipped:
            warnings.append(
                _plural(skipped, "{n} row had no feedback text and was skipped", "{n} rows had no feedback text and were skipped")
            )
    else:
        drafts = [ItemDraft(text=line) for line in parsed.lines or []]
    if not drafts:
        raise ValidationFailed("The file has no feedback text")
    masked = _check_and_mask(drafts)

    dataset = FeedbackDataset(project_id=ctx.id, name=(name or filename)[:255], kind="upload", created_by_id=ctx.user.id)
    repo.add(session, dataset)
    repo.add(
        session,
        FeedbackUpload(
            project_id=ctx.id,
            dataset_id=dataset.id,
            filename=filename[:255],
            content_type=(content_type or "application/octet-stream")[:255],
            format=fmt,
            size_bytes=len(content),
            text_columns=classification.text_columns,
            context_columns=classification.context_columns,
            category_column=classification.category_column,
            warnings=warnings,
            uploaded_by_id=ctx.user.id,
        ),
    )
    _store_items(session, dataset, drafts, masked)
    session.commit()
    logger.info("Feedback upload stored", extra={"dataset_id": str(dataset.id), "format": fmt, "items": len(drafts)})
    return _dataset_outs(session, [dataset])[0]


# --- Pasted feedback and reading -----------------------------------------------------------


def create_dataset(session: Session, ctx: ProjectContext, body: DatasetCreate) -> DatasetOut:
    """A dataset from feedback sent in the request body."""
    drafts = [
        ItemDraft(text=i.text, author=i.author or None, posted_at=i.posted_at, attributes=dict(i.attributes))
        for i in body.items
    ]
    masked = _check_and_mask(drafts)
    dataset = FeedbackDataset(project_id=ctx.id, name=body.name, kind="manual", created_by_id=ctx.user.id)
    repo.add(session, dataset)
    _store_items(session, dataset, drafts, masked)
    session.commit()
    return _dataset_outs(session, [dataset])[0]


def list_datasets(session: Session, ctx: ProjectContext) -> list[DatasetOut]:
    return _dataset_outs(session, repo.list_datasets(session, ctx.id))


def get_dataset_detail(session: Session, ctx: ProjectContext, dataset_id: uuid.UUID) -> DatasetOut:
    return _dataset_outs(session, [_dataset_or_404(session, ctx, dataset_id)])[0]


def list_items(
    session: Session,
    ctx: ProjectContext,
    *,
    dataset_id: uuid.UUID | None,
    q: str | None,
    limit: int,
    offset: int,
) -> dict:
    if dataset_id is not None:
        _dataset_or_404(session, ctx, dataset_id)
    items, total = repo.list_items(session, ctx.id, dataset_id=dataset_id, q=(q or "").strip() or None, limit=limit, offset=offset)
    return {"items": [FeedbackItemOut.model_validate(i) for i in items], "total": total, "limit": limit, "offset": offset}


# --- Sources -----------------------------------------------------------------------------------


def _source_outs(session: Session, sources: list[FeedbackSource]) -> list[SourceOut]:
    datasets = repo.datasets_of_sources(session, [s.id for s in sources])
    return [
        SourceOut(
            id=s.id,
            project_id=s.project_id,
            provider=s.provider,
            integration_account_id=s.integration_account_id,
            channel_id=s.channel_id,
            channel_name=s.channel_name,
            dataset_id=datasets[s.id],
            last_synced_at=s.last_synced_at,
            last_sync_error=s.last_sync_error,
            created_by_id=s.created_by_id,
            created_at=s.created_at,
        )
        for s in sources
    ]


def _source_or_404(session: Session, ctx: ProjectContext, source_id: uuid.UUID) -> FeedbackSource:
    source = repo.get_source(session, ctx.id, source_id)
    if source is None:
        raise NotFound("Feedback source not found")
    return source


def list_sources(session: Session, ctx: ProjectContext) -> list[SourceOut]:
    return _source_outs(session, repo.list_sources(session, ctx.id))


def get_source(session: Session, ctx: ProjectContext, source_id: uuid.UUID) -> SourceOut:
    return _source_outs(session, [_source_or_404(session, ctx, source_id)])[0]


def create_source(session: Session, ctx: ProjectContext, body: SourceCreate) -> SourceOut:
    """Link a Slack channel to the project; its messages are synced into a dataset of its own."""
    account = find_account(session, ctx.workspace_id, body.provider)
    if account is None or account.id != body.integration_account_id:
        raise ValidationFailed("That Slack integration is not connected to this project's workspace")
    if repo.source_for_channel(session, ctx.id, body.provider, body.channel_id):
        raise Conflict("This channel is already a feedback source of the project")
    channel_name = body.channel_name.lstrip("#") or body.channel_id
    source = FeedbackSource(
        project_id=ctx.id,
        provider=body.provider,
        integration_account_id=account.id,
        channel_id=body.channel_id,
        channel_name=channel_name,
        created_by_id=ctx.user.id,
    )
    repo.add(session, source)
    repo.add(
        session,
        FeedbackDataset(
            project_id=ctx.id,
            name=f"#{channel_name} (Slack)"[:255],
            kind="source",
            source_id=source.id,
            created_by_id=ctx.user.id,
        ),
    )
    session.commit()
    return _source_outs(session, [source])[0]


def delete_source(session: Session, ctx: ProjectContext, source_id: uuid.UUID) -> None:
    """Stop syncing the channel. The feedback already synced stays in its dataset."""
    session.delete(_source_or_404(session, ctx, source_id))
    session.commit()


def _enqueue_syncs(source_ids: list[uuid.UUID]) -> ImportQueuedOut:
    for source_id in source_ids:
        enqueue(SYNC_JOB, {"source_id": str(source_id)})
    return ImportQueuedOut(source_ids=source_ids)


def request_sync(session: Session, ctx: ProjectContext, source_id: uuid.UUID) -> ImportQueuedOut:
    source = _source_or_404(session, ctx, source_id)
    return _enqueue_syncs([source.id])


def sync_source(session: Session, source_id: uuid.UUID) -> int:
    """Fetch the channel's messages since the last sync into the source's dataset; returns how
    many were new. Idempotent: a message already stored is never stored again. A provider failure
    is recorded on the source (``last_sync_error``) instead of raised; the next sync retries."""
    source = repo.find_source(session, source_id)
    if source is None:
        return 0  # removed after the sync was queued
    project = get_project(session, source.project_id)
    dataset = repo.get_dataset_of_source(session, source.id)
    try:
        messages = fetch_channel_messages(
            session, source.integration_account_id, source.channel_id, source.last_message_at,
            workspace_id=project.workspace_id,
        )
    except AppError as exc:
        logger.warning("Feedback source sync failed", extra={"source_id": str(source.id), "error": exc.message})
        source.last_sync_error = exc.message[:2000]
        session.commit()
        return 0

    known = repo.known_external_ids(session, dataset.id, [m.ts for m in messages])
    fresh = sorted((m for m in messages if m.ts not in known), key=lambda m: float(m.ts))
    masked = pii.mask_texts([m.text for m in fresh])
    start = repo.max_position(session, dataset.id)
    added = repo.add_items_skipping_known(
        session,
        [
            {
                "project_id": source.project_id,
                "dataset_id": dataset.id,
                "position": start + i,
                "text": masked_text.text,
                "author": m.user_id or None,
                "posted_at": m.posted_at,
                "attributes": {"channel": source.channel_name},
                "external_id": m.ts,
                "pii_masked": masked_text.masked,
            }
            for i, (m, masked_text) in enumerate(zip(fresh, masked), start=1)
        ],
    )
    newest = max((m.posted_at for m in messages), default=None)
    if newest is not None and (source.last_message_at is None or newest > source.last_message_at):
        source.last_message_at = newest
    source.last_synced_at = utcnow()
    source.last_sync_error = None
    session.commit()
    logger.info("Feedback source synced", extra={"source_id": str(source.id), "new_items": added})
    return added


# --- Import schedule ----------------------------------------------------------------------------


def _schedule_out(schedule: ImportSchedule | None) -> ImportScheduleOut:
    return ImportScheduleOut.model_validate(schedule) if schedule else DEFAULT_SCHEDULE


def get_schedule(session: Session, ctx: ProjectContext) -> ImportScheduleOut:
    return _schedule_out(repo.get_schedule(session, ctx.id))


def set_schedule(session: Session, ctx: ProjectContext, body: ImportScheduleIn) -> ImportScheduleOut:
    schedule = repo.get_schedule(session, ctx.id) or ImportSchedule(project_id=ctx.id)
    schedule.enabled = body.enabled
    schedule.cadence = body.cadence
    schedule.hour_utc = body.hour_utc
    schedule.day_of_week = body.day_of_week
    schedule.next_run_at = next_run_after(utcnow(), body.cadence, body.hour_utc, body.day_of_week) if body.enabled else None
    schedule.updated_by_id = ctx.user.id
    repo.add(session, schedule)
    session.commit()
    return _schedule_out(schedule)


def run_now(session: Session, ctx: ProjectContext) -> ImportQueuedOut:
    """Sync every source of the project now, whatever the schedule says."""
    source_ids = repo.source_ids_of_projects(session, [ctx.id])
    if not source_ids:
        raise ValidationFailed("This project has no feedback sources to import from")
    return _enqueue_syncs(source_ids)


def run_due_imports(session: Session) -> list[uuid.UUID]:
    """Start the syncs of every enabled schedule that is due and move it to its next slot."""
    now = utcnow()
    schedules = repo.take_due_schedules(session, now)
    for schedule in schedules:
        schedule.last_run_at = now
        schedule.next_run_at = next_run_after(now, schedule.cadence, schedule.hour_utc, schedule.day_of_week)
    source_ids = repo.source_ids_of_projects(session, [s.project_id for s in schedules])
    session.commit()
    _enqueue_syncs(source_ids)
    return source_ids


# --- Used by other slices ------------------------------------------------------------------------


def get_dataset(session: Session, dataset_id: uuid.UUID, *, project_id: uuid.UUID) -> DatasetInfo:
    """The dataset, if it belongs to ``project_id`` (404 otherwise)."""
    dataset = repo.find_dataset(session, dataset_id)
    if dataset is None or dataset.project_id != project_id:
        raise NotFound("Dataset not found")
    upload = repo.uploads_of(session, [dataset.id]).get(dataset.id)
    return DatasetInfo(
        id=dataset.id,
        project_id=dataset.project_id,
        name=dataset.name,
        kind=dataset.kind,
        source_id=dataset.source_id,
        item_count=repo.count_items(session, dataset.id),
        created_at=dataset.created_at,
        category_key=columns.attribute_key(upload.category_column) if upload and upload.category_column else None,
    )


def count_items(session: Session, dataset_id: uuid.UUID) -> int:
    return repo.count_items(session, dataset_id)


def _item_info(item: FeedbackItem) -> FeedbackItemInfo:
    return FeedbackItemInfo(
        id=item.id,
        text=item.text,
        author=item.author,
        posted_at=item.posted_at,
        attributes=dict(item.attributes or {}),
        external_id=item.external_id,
    )


def iter_items(session: Session, dataset_id: uuid.UUID, *, batch_size: int = 1000) -> Iterator[FeedbackItemInfo]:
    """Every item of the dataset in dataset order, read ``batch_size`` rows at a time."""
    after: tuple[int, uuid.UUID] | None = None
    while True:
        batch: list[FeedbackItem] = repo.items_after(session, dataset_id, after, batch_size)
        for item in batch:
            yield _item_info(item)
        if len(batch) < batch_size:
            return
        after = (batch[-1].position, batch[-1].id)


def get_items(session: Session, item_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, FeedbackItemInfo]:
    """The items with these ids that still exist, by id (one query; for a page of results)."""
    return {item.id: _item_info(item) for item in repo.items_by_ids(session, list(dict.fromkeys(item_ids)))}
