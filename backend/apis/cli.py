"""Command-line entry point (replaces ``manage.py``).

    python -m apis.cli --help
    python -m apis.cli <app> <command> [options]

Each app contributes a Typer sub-app named ``cli`` in ``<app>/commands.py``.
"""

from __future__ import annotations

import importlib

import typer

app = typer.Typer(help="Saramsa backend commands", no_args_is_help=True)

for _name in ("authentication", "integrations", "feedback_analysis", "work_items", "billing", "apis"):
    try:
        _module = importlib.import_module(f"{_name}.commands")
    except ModuleNotFoundError as exc:
        if exc.name != f"{_name}.commands":
            raise
        continue
    app.add_typer(_module.cli, name=_name.replace("_", "-"))


if __name__ == "__main__":
    app()
