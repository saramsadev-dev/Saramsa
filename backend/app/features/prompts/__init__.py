"""Prompts: the default LLM prompt templates and the overrides platform admins save.

Public interface for other slices:

- ``resolve_prompt(session, key, *, workspace_id=None, project_id=None) -> str``: the
  template to use (workspace override > platform override > default). Callers fill
  in the template's placeholders themselves.
- ``default_prompt(key) -> str``: the built-in template.
- ``PROMPT_KEYS``: ``classification`` (per-comment features + sentiment, used by analysis runs), ``sentiment``, ``sentiment_confidence``, ``work_items`` (per-feature work-item proposals, used by work-item generation), ``narration``,
  ``clarification``.
"""

from app.features.prompts.service import PROMPT_KEYS, default_prompt, resolve_prompt

__all__ = ["PROMPT_KEYS", "default_prompt", "resolve_prompt"]
