from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.features.prompts.models import PromptOverride


def get_override(session: Session, key: str, workspace_id: uuid.UUID | None) -> PromptOverride | None:
    scope = PromptOverride.workspace_id.is_(None) if workspace_id is None else PromptOverride.workspace_id == workspace_id
    return session.scalars(select(PromptOverride).where(PromptOverride.key == key, scope)).first()


def get_effective_override(session: Session, key: str, workspace_id: uuid.UUID | None) -> PromptOverride | None:
    """The workspace's override if it has one, else the platform override."""
    scope = PromptOverride.workspace_id.is_(None)
    if workspace_id is not None:
        scope = scope | (PromptOverride.workspace_id == workspace_id)
    return session.scalars(
        select(PromptOverride)
        .where(PromptOverride.key == key, scope)
        .order_by(PromptOverride.workspace_id.is_(None))
        .limit(1)
    ).first()


def list_overrides(session: Session, workspace_id: uuid.UUID | None) -> list[PromptOverride]:
    """Platform overrides plus, if given, that workspace's."""
    scope = PromptOverride.workspace_id.is_(None)
    if workspace_id is not None:
        scope = scope | (PromptOverride.workspace_id == workspace_id)
    return list(session.scalars(select(PromptOverride).where(scope)))
