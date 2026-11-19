"""LLM prompt templates and the admin overrides that replace them.

Each prompt key has a default template in code (``templates/``). A platform admin
can save an override for every workspace (platform scope) or for one workspace.
Resolution: workspace override > platform override > default.
"""

from __future__ import annotations

import uuid

from psycopg2.errorcodes import FOREIGN_KEY_VIOLATION
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import NotFound
from app.features.identity import User
from app.features.projects import get_project
from app.features.prompts import repository as repo
from app.features.prompts.models import PromptOverride
from app.features.prompts.schemas import PromptOut, PromptOverrideOut
from app.features.prompts.templates import DEFAULT_PROMPTS

PROMPT_KEYS: tuple[str, ...] = tuple(DEFAULT_PROMPTS)


def default_prompt(key: str) -> str:
    """The built-in template for ``key`` (ValueError for an unknown key)."""
    if key not in DEFAULT_PROMPTS:
        raise ValueError(f"Unknown prompt key {key!r}; expected one of {PROMPT_KEYS}")
    return DEFAULT_PROMPTS[key]


def resolve_prompt(
    session: Session, key: str, *, workspace_id: uuid.UUID | None = None, project_id: uuid.UUID | None = None
) -> str:
    """The template to use for ``key``: the workspace's override, else the platform
    override, else the default. ``project_id`` stands for its project's workspace."""
    default = default_prompt(key)
    if workspace_id is None and project_id is not None:
        project = get_project(session, project_id)
        workspace_id = project.workspace_id if project else None
    override = repo.get_effective_override(session, key, workspace_id)
    return override.content if override else default


# --- Admin -----------------------------------------------------------------------


def _override_out(override: PromptOverride | None) -> PromptOverrideOut | None:
    if override is None:
        return None
    return PromptOverrideOut(
        key=override.key,
        workspace_id=override.workspace_id,
        content=override.content,
        updated_by_id=override.updated_by_id,
        updated_at=override.updated_at,
    )


def list_prompts(session: Session, workspace_id: uuid.UUID | None = None) -> list[PromptOut]:
    """Every prompt key with its default, the platform override and ``workspace_id``'s override."""
    overrides = {(o.key, o.workspace_id): o for o in repo.list_overrides(session, workspace_id)}
    return [
        PromptOut(
            key=key,
            default_content=default,
            platform_override=_override_out(overrides.get((key, None))),
            workspace_override=_override_out(overrides.get((key, workspace_id))) if workspace_id else None,
        )
        for key, default in DEFAULT_PROMPTS.items()
    ]


def set_override(
    session: Session, admin: User, key: str, content: str, workspace_id: uuid.UUID | None = None
) -> PromptOverrideOut:
    """Save the override for ``key`` in one scope, replacing any existing one."""
    override = repo.get_override(session, key, workspace_id)
    if override is None:
        override = PromptOverride(key=key, workspace_id=workspace_id)
        session.add(override)
    override.content = content
    override.updated_by_id = admin.id
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        if getattr(exc.orig, "pgcode", None) == FOREIGN_KEY_VIOLATION:
            raise NotFound("Workspace not found") from exc
        raise
    return _override_out(override)


def delete_override(session: Session, key: str, workspace_id: uuid.UUID | None = None) -> None:
    override = repo.get_override(session, key, workspace_id)
    if override is None:
        raise NotFound("Prompt override not found")
    session.delete(override)
    session.commit()
