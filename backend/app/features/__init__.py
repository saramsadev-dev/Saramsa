"""Feature slices.

``ROUTER_MODULES`` lists each slice's router module (mounted under /api/v1 by
``app.main``). ``MODEL_MODULES`` lists each slice's models module (imported by
``app.core.db.import_all_models`` for Alembic and the test schema).
``JOB_MODULES`` lists modules that register job handlers (imported by the API
and the worker so ``enqueue`` and the worker know every job).
"""

ROUTER_MODULES: list[str] = []
MODEL_MODULES: list[str] = []
JOB_MODULES: list[str] = []
