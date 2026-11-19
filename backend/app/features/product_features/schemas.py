from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import Field, StringConstraints

from app.core.schemas import ApiModel

FeatureName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
FeatureKey = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[a-z0-9_]+$")]


class Feature(ApiModel):
    key: str
    name: str
    description: str
    keywords: list[str]


class FeatureIn(ApiModel):
    #: Keep an existing feature's key when renaming it; omitted, it is made from the name.
    key: FeatureKey | None = None
    name: FeatureName
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
    keywords: list[Annotated[str, StringConstraints(max_length=100)]] = Field(default_factory=list, max_length=50)


class TaxonomyIn(ApiModel):
    features: list[FeatureIn] = Field(min_length=1, max_length=50)
    #: Omitted: kept from the active version.
    domain: Annotated[str, StringConstraints(strip_whitespace=True, max_length=255)] | None = None


class TaxonomyOut(ApiModel):
    id: uuid.UUID
    project_id: uuid.UUID
    version: int
    is_active: bool
    source: str
    method: str | None
    domain: str | None
    features: list[Feature]
    dataset_id: uuid.UUID | None
    last_regenerated_at: datetime | None
    analyses_since_regeneration: int
    cooldown_active: bool
    created_by_id: uuid.UUID | None
    created_at: datetime


class DiscoveryIn(ApiModel):
    dataset_id: uuid.UUID
    #: Re-discover even while the cooldown after the last re-discovery is active.
    force: bool = False


class DiscoveryOut(ApiModel):
    id: uuid.UUID
    project_id: uuid.UUID
    dataset_id: uuid.UUID | None
    force: bool
    status: str
    error: str | None
    taxonomy_id: uuid.UUID | None
    requested_by_id: uuid.UUID | None
    created_at: datetime
    finished_at: datetime | None
