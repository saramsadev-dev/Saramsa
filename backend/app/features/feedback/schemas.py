from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import Field, StringConstraints, model_validator

from app.core.schemas import ApiModel

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
Cadence = Literal["hourly", "daily", "weekly"]


class UploadOut(ApiModel):
    filename: str
    content_type: str
    #: ``csv`` / ``xlsx`` / ``json`` / ``txt`` / ``pdf`` / ``docx``.
    format: str
    size_bytes: int
    #: Columns joined into each item's text; empty for line formats (TXT, PDF, DOCX, JSON strings).
    text_columns: list[str]
    #: Columns kept as each item's ``attributes``.
    context_columns: list[str]
    #: Column that labels each row's feature/category, if one was found.
    category_column: str | None
    warnings: list[str]


class DatasetOut(ApiModel):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    #: ``upload`` (a file), ``manual`` (pasted through the API) or ``source`` (synced from a channel).
    kind: str
    #: The feedback source this dataset collects (``source`` datasets while the source exists).
    source_id: uuid.UUID | None
    item_count: int
    upload: UploadOut | None
    created_by_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class FeedbackItemIn(ApiModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100_000)]
    author: Annotated[str, StringConstraints(strip_whitespace=True, max_length=255)] | None = None
    posted_at: datetime | None = None
    #: Context such as plan, platform or rating: JSON scalars by key.
    attributes: dict[str, str | int | float | bool | None] = Field(default_factory=dict)


class DatasetCreate(ApiModel):
    name: Name
    items: list[FeedbackItemIn] = Field(min_length=1)


class FeedbackItemOut(ApiModel):
    id: uuid.UUID
    dataset_id: uuid.UUID
    text: str
    author: str | None
    posted_at: datetime | None
    attributes: dict[str, Any]
    #: The source system's id (Slack message ts); null for uploads and pastes.
    external_id: str | None
    #: True when PII was redacted from ``text`` before it was stored.
    pii_masked: bool
    created_at: datetime


class SourceCreate(ApiModel):
    provider: Literal["slack"]
    #: The workspace's Slack integration (``GET /api/v1/integrations``).
    integration_account_id: uuid.UUID
    #: From ``GET /api/v1/integrations/{accountId}/slack-channels``.
    channel_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
    channel_name: Name


class SourceOut(ApiModel):
    id: uuid.UUID
    project_id: uuid.UUID
    provider: str
    integration_account_id: uuid.UUID
    channel_id: str
    channel_name: str
    #: The dataset the channel's messages are synced into.
    dataset_id: uuid.UUID
    last_synced_at: datetime | None
    #: Why the last sync failed; null after a successful one.
    last_sync_error: str | None
    created_by_id: uuid.UUID | None
    created_at: datetime


class ImportQueuedOut(ApiModel):
    #: The sources whose sync was started.
    source_ids: list[uuid.UUID]


class ImportScheduleIn(ApiModel):
    enabled: bool
    cadence: Cadence
    #: Hour of day (UTC) for daily and weekly runs.
    hour_utc: int = Field(2, ge=0, le=23)
    #: Monday = 0 ... Sunday = 6. Required for weekly runs, ignored otherwise.
    day_of_week: int | None = Field(None, ge=0, le=6)

    @model_validator(mode="after")
    def _weekly_needs_a_day(self) -> "ImportScheduleIn":
        if self.cadence == "weekly" and self.day_of_week is None:
            raise ValueError("dayOfWeek is required for a weekly schedule")
        if self.cadence != "weekly":
            self.day_of_week = None
        return self


class ImportScheduleOut(ApiModel):
    enabled: bool
    cadence: Cadence
    hour_utc: int
    day_of_week: int | None
    #: When the project's sources are next synced; null while disabled.
    next_run_at: datetime | None
    last_run_at: datetime | None
