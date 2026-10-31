"""Management commands for the authentication app (``python -m apis.cli authentication ...``).

The Django app shipped no management commands (``management/commands`` held only
an ``__init__.py``), so this Typer app is empty; add commands here as needed.
"""

import typer

cli = typer.Typer(help="Authentication commands", no_args_is_help=True)
