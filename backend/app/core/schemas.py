"""Base schema, list envelope and shared field types used by every slice."""

from __future__ import annotations

import re
from typing import Annotated, Generic, TypeVar

from pydantic import AfterValidator, BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

T = TypeVar("T")

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class ApiModel(BaseModel):
    """camelCase JSON on the wire, snake_case attributes in Python."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


class Page(ApiModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int


def normalize_email(value: str) -> str:
    return value.strip().lower()


def _validate_email(value: str) -> str:
    value = normalize_email(value)
    if not _EMAIL_RE.match(value):
        raise ValueError("Enter a valid email address")
    return value


#: A syntactically valid email address, trimmed and lower-cased (RFC 5321 length cap).
EmailAddress = Annotated[str, Field(max_length=254), AfterValidator(_validate_email)]
