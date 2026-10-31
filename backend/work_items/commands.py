"""Management commands for the work_items app (``python -m apis.cli work-items ...``).

inspect-review-queue EMAIL
    Inspect review queue data for a specific user email (debugging).

migrate-work-items-json [--apply]
    One-time data migration: extract embedded JSON work items from
    UserStory.work_items into the WorkItemCandidate table (dry-run by default).
"""

from __future__ import annotations

import logging
import uuid

import typer
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

cli = typer.Typer(help="Work items commands", no_args_is_help=True)

logger = logging.getLogger(__name__)


def _echo(msg: str = "", fg: str | None = None) -> None:
    typer.secho(msg, fg=fg) if fg else typer.echo(msg)


def inspect_review_queue_command(email: str) -> None:
    from apis.db import import_all_models, session_scope

    import_all_models()
    from authentication.models import UserAccount
    from integrations.models import Project
    from work_items.models import WorkItemCandidate

    _echo(f"\n=== Inspecting Review Queue for {email} ===\n")

    with session_scope() as s:
        users = s.scalars(select(UserAccount).where(UserAccount.email == email).limit(2)).all()
        if not users:
            _echo(f"User with email {email} not found", fg=typer.colors.RED)
            return
        if len(users) > 1:
            # Django's .get() raised MultipleObjectsReturned here.
            raise RuntimeError(f"Multiple users found with email {email}")
        user = users[0]
        _echo(f"Found user: {user.email} (ID: {user.id})\n")

        projects = s.scalars(select(Project).where(Project.user_id == user.id)).all()
        _echo(f"User has {len(projects)} projects\n")

        def count(project_id: str, status: str) -> int:
            return s.scalar(
                select(func.count()).select_from(WorkItemCandidate).where(
                    WorkItemCandidate.project_id == project_id, WorkItemCandidate.status == status
                )
            )

        for project in projects:
            _echo(f"\n--- Project: {project.name} (ID: {project.id}) ---")

            pending = count(project.id, "pending")
            approved = count(project.id, "approved")
            dismissed = count(project.id, "dismissed")
            snoozed = count(project.id, "snoozed")

            _echo(f"  Pending: {pending}")
            _echo(f"  Approved: {approved}")
            _echo(f"  Dismissed: {dismissed}")
            _echo(f"  Snoozed: {snoozed}")

            if pending > 0:
                _echo("\n  Sample pending candidates:")
                samples = s.scalars(
                    select(WorkItemCandidate)
                    .where(WorkItemCandidate.project_id == project.id, WorkItemCandidate.status == "pending")
                    .order_by(WorkItemCandidate.created_at.desc())
                    .limit(3)
                ).all()
                for candidate in samples:
                    _echo(f"    - {candidate.title[:60]} (ID: {candidate.id}, created: {candidate.created_at})")

    _echo("\n=== Inspection Complete ===", fg=typer.colors.GREEN)


def migrate_work_items_json_command(apply: bool = False) -> dict:
    from apis.db import atomic, import_all_models, session_scope

    import_all_models()
    from work_items.models import UserStory, WorkItemCandidate
    from work_items.repositories import _dict_to_candidate_kwargs, _with_column_defaults

    mode = "APPLY" if apply else "DRY-RUN"
    _echo(f"\n=== Migrate Work Items JSON -> Table ({mode}) ===\n")

    has_items = (UserStory.work_items.is_not(None)) & (UserStory.work_items != [])
    with session_scope() as s:
        total_stories = s.scalar(select(func.count()).select_from(UserStory).where(has_items))
        story_rows = s.execute(
            select(UserStory.id, UserStory.project_id, UserStory.work_items).where(has_items)
        ).all()
    _echo(f"Found {total_stories} UserStory rows with embedded work_items.\n")

    total_created = 0
    total_skipped = 0
    total_errors = 0

    for story_id, story_project_id, story_items in story_rows:
        items = story_items or []
        if not items:
            continue

        project_id = str(story_project_id) if story_project_id else ""
        if not project_id:
            _echo(f"  Skipping story {story_id}: no project_id", fg=typer.colors.YELLOW)
            total_skipped += len(items)
            continue

        _echo(f"  Story {story_id}: {len(items)} items")
        rows = []
        for d in items:
            item_id = d.get("id") or d.get("work_item_id")
            if not item_id:
                total_skipped += 1
                continue

            try:
                item_uuid = uuid.UUID(str(item_id))
            except (ValueError, AttributeError, TypeError):
                # Django's .filter(id=<non-uuid>) raised here and aborted the run.
                _echo(f"    Error building candidate from item {item_id}: not a valid UUID", fg=typer.colors.RED)
                total_errors += 1
                continue

            with session_scope() as s:
                if s.get(WorkItemCandidate, item_uuid) is not None:
                    total_skipped += 1
                    continue

            try:
                kwargs = _dict_to_candidate_kwargs(d, project_id, None)
                kwargs.pop("user_story", None)
                kwargs["user_story_id"] = story_id
                kwargs["id"] = item_uuid
                rows.append(_with_column_defaults(kwargs))
            except Exception as e:
                _echo(f"    Error building candidate from item {item_id}: {e}", fg=typer.colors.RED)
                total_errors += 1

        if rows and apply:
            try:
                with atomic() as s:
                    s.execute(pg_insert(WorkItemCandidate).values(rows).on_conflict_do_nothing())
                    total_created += len(rows)
            except Exception as e:
                _echo(f"    Bulk create failed for story {story_id}: {e}", fg=typer.colors.RED)
                total_errors += 1
        elif rows:
            total_created += len(rows)

    _echo(f"\n--- Summary ({mode}) ---")
    _echo(f"  Created:  {total_created}")
    _echo(f"  Skipped:  {total_skipped}")
    _echo(f"  Errors:   {total_errors}")

    if not apply:
        _echo("\nDry-run complete. Re-run with --apply to persist.\n", fg=typer.colors.GREEN)
    else:
        _echo("\nMigration complete.\n", fg=typer.colors.GREEN)
    return {"created": total_created, "skipped": total_skipped, "errors": total_errors}


@cli.command("inspect-review-queue")
def inspect_review_queue(email: str = typer.Argument(..., help="User email to inspect")) -> None:
    """Inspect review queue data for a specific user email."""
    inspect_review_queue_command(email)


@cli.command("migrate-work-items-json")
def migrate_work_items_json(
    apply: bool = typer.Option(False, "--apply", help="Actually write to the database (default is dry-run)."),
) -> None:
    """Migrate embedded JSON work items into the work_item_candidates table."""
    migrate_work_items_json_command(apply=apply)
