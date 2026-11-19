from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator

from app.core.schemas import ApiModel

PromptKey = Literal["classification", "sentiment", "sentiment_confidence", "work_items", "narration", "clarification"]


class PromptOverrideOut(ApiModel):
    key: PromptKey
    workspace_id: uuid.UUID | None
    content: str
    updated_by_id: uuid.UUID | None
    updated_at: datetime


class PromptOut(ApiModel):
    """A prompt key with its default text, the platform override and (if asked for) one workspace's override."""

    key: PromptKey
    default_content: str
    platform_override: PromptOverrideOut | None
    workspace_override: PromptOverrideOut | None


class PromptOverrideSet(ApiModel):
    content: str = Field(max_length=100_000)
    #: Null for the platform-wide override.
    workspace_id: uuid.UUID | None = None

    @field_validator("content")
    @classmethod
    def _content_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Prompt content cannot be empty")
        return value
