"""Management commands for feedback_analysis (``python -m apis.cli feedback-analysis ...``).

Ported from ``feedback_analysis/management/commands/``:

* ``migrate-safe``            (was ``migrate_safe``): apply Alembic migrations
  under the PostgreSQL advisory lock (``apis.db_migrate.run_migrations``, same
  lock id / MIGRATION_LOCK_* env vars as the Django command). The Django-only
  ``--fake`` / ``--fake-initial`` options have no Alembic equivalent and were
  dropped.
* ``run-ingestion-schedules`` (was ``run_ingestion_schedules``).
"""

from __future__ import annotations

import logging
import time

import typer

logger = logging.getLogger(__name__)

cli = typer.Typer(help="Feedback analysis commands", no_args_is_help=True)


@cli.command("migrate-safe")
def migrate_safe(
    no_lock: bool = typer.Option(False, "--no-lock", help="Skip advisory lock (use for local dev only)"),
) -> None:
    """Run migrations with PostgreSQL advisory lock protection."""
    from apis.db_migrate import MigrationLockTimeout, run_migrations

    if no_lock:
        typer.echo("⚠ Skipping advisory lock (--no-lock mode)")
    typer.echo("Running migrations...")
    start_time = time.time()
    try:
        run_migrations(use_lock=not no_lock)
    except MigrationLockTimeout as exc:
        typer.echo(f"✗ {exc}")
        raise typer.Exit(code=1)
    except Exception as exc:
        typer.echo(f"✗ Migration failed: {exc}")
        raise
    typer.echo(f"✓ Migrations completed successfully ({time.time() - start_time:.1f}s)")


@cli.command("run-ingestion-schedules")
def run_ingestion_schedules() -> None:
    """Run due ingestion schedules and enqueue analysis tasks."""
    from feedback_analysis.services.ingestion_schedule_service import get_ingestion_schedule_service

    service = get_ingestion_schedule_service()
    results = service.run_due_schedules()
    typer.echo(
        f"Scheduled ingestion run completed: "
        f"due={results.get('due')} started={results.get('started')} skipped={results.get('skipped')}"
    )
    logger.info(
        "Scheduled ingestion run completed via management command: due=%s started=%s skipped=%s",
        results.get("due"),
        results.get("started"),
        results.get("skipped"),
    )
