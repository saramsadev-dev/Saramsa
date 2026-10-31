"""Management commands for the integrations app (``python -m apis.cli integrations ...``).

createorg: bootstrap a Saramsa workspace for a fresh deployment.

Saramsa is invite-only, so a brand-new install has no way to create the
first user via the web UI. This command seeds an organization and its
owner so the platform can be operated and further invitations issued.

Usage:
    python -m apis.cli integrations createorg --org-name "Acme" \\
        --owner-email admin@acme.com \\
        --owner-password '<password>' \\
        --first-name Admin --last-name User

If --owner-password is omitted, the command prompts interactively. If a
user with the given email already exists, the existing account is used
and the new organization is attached to them.
"""

from __future__ import annotations

import uuid
from getpass import getpass
from typing import Optional

import typer
from sqlalchemy import select

cli = typer.Typer(help="Integrations commands", no_args_is_help=True)


class CommandError(Exception):
    """Raised for invalid command input (printed as an error, exit code 1)."""


def createorg_command(
    *,
    org_name: str,
    owner_email: str,
    owner_password: Optional[str] = None,
    first_name: str = "",
    last_name: str = "",
    description: str = "",
    echo=print,
) -> dict:
    """Create (or attach) the owner user and create the organization with
    that user as owner. Returns the organization dict."""
    from apis.core.passwords import make_password
    from apis.db import atomic
    from authentication.models import UserAccount
    from integrations.services import get_organization_service

    org_name = org_name.strip()
    email = owner_email.strip().lower()
    if not org_name:
        raise CommandError("--org-name cannot be empty.")
    if not email:
        raise CommandError("--owner-email cannot be empty.")

    with atomic() as s:
        user = s.scalars(select(UserAccount).where(UserAccount.email == email).limit(1)).first()
        if user is None:
            password = owner_password
            if not password:
                password = getpass("Owner password: ")
            if not password or len(password) < 6:
                raise CommandError("Password must be at least 6 characters.")

            user = UserAccount(
                id=f"user_{uuid.uuid4().hex[:12]}",
                email=email,
                first_name=first_name,
                last_name=last_name,
                profile={"role": "admin"},
                is_staff=True,
                password=make_password(password),
            )
            s.add(user)
            s.flush()
            echo(f"Created user {user.id} ({email}).")
        else:
            echo(f"User {email} already exists ({user.id}); attaching to new workspace.")

        org = get_organization_service().create_organization(
            name=org_name,
            description=description,
            created_by_user_id=str(user.id),
        )

        profile = dict(user.profile or {})
        profile["active_organization_id"] = org["id"]
        user.profile = profile

    echo(f"Created organization '{org_name}' (id={org['id']}) with owner {email}.")
    return org


@cli.command("createorg")
def createorg(
    org_name: str = typer.Option(..., "--org-name", help="Workspace name, e.g. 'Acme Corp'."),
    owner_email: str = typer.Option(..., "--owner-email", help="Email of the workspace owner."),
    owner_password: Optional[str] = typer.Option(None, "--owner-password", help="Password for a new owner (omit to be prompted)."),
    first_name: str = typer.Option("", "--first-name", help="Owner's first name (only used for new users)."),
    last_name: str = typer.Option("", "--last-name", help="Owner's last name (only used for new users)."),
    description: str = typer.Option("", "--description", help="Optional workspace description."),
) -> None:
    """Bootstrap a Saramsa workspace: create (or attach) the owner user and
    create the organization with that user as owner."""
    try:
        createorg_command(
            org_name=org_name,
            owner_email=owner_email,
            owner_password=owner_password,
            first_name=first_name,
            last_name=last_name,
            description=description,
            echo=typer.echo,
        )
    except CommandError as exc:
        typer.secho(f"CommandError: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1)
