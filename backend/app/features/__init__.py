"""Feature slices.

``ROUTER_MODULES`` lists each slice's router module (mounted under /api/v1 by
``app.main``). ``MODEL_MODULES`` lists each slice's models module (imported by
``app.core.db.import_all_models`` for Alembic and the test schema).
``JOB_MODULES`` lists modules that register job handlers or other import-time
hooks (LLM usage listeners, workspace-delete hooks); the API and the worker both
import them.
"""

ROUTER_MODULES: list[str] = [
    "app.features.identity.router",
    "app.features.workspaces.router",
    "app.features.projects.router",
    "app.features.prompts.router",
    "app.features.billing.router",
    "app.features.integrations.router",
]
MODEL_MODULES: list[str] = [
    "app.features.identity.models",
    "app.features.workspaces.models",
    "app.features.projects.models",
    "app.features.prompts.models",
    "app.features.billing.models",
    "app.features.integrations.models",
]
JOB_MODULES: list[str] = [
    "app.features.billing.listeners",
]
