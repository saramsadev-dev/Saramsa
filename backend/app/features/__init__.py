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
    "app.features.feedback.router",
    "app.features.product_features.router",
    "app.features.analysis.router",
    "app.features.insights.router",
    "app.features.digests.router",
    "app.features.work_items.router",
]
MODEL_MODULES: list[str] = [
    "app.features.identity.models",
    "app.features.workspaces.models",
    "app.features.projects.models",
    "app.features.prompts.models",
    "app.features.billing.models",
    "app.features.integrations.models",
    "app.features.feedback.models",
    "app.features.product_features.models",
    "app.features.analysis.models",
    "app.features.insights.models",
    "app.features.digests.models",
    "app.features.work_items.models",
]
JOB_MODULES: list[str] = [
    "app.features.billing.listeners",
    "app.features.feedback.jobs",
    "app.features.product_features.jobs",
    "app.features.analysis.jobs",
    "app.features.digests.jobs",
    "app.features.work_items.jobs",
]
