#!/usr/bin/env python3
"""Flag backward-incompatible ("contract") Alembic operations in new or changed migrations.

Deploys follow the expand/contract rule (docs/deployment.md): a migration runs BEFORE the new
API and worker roll out, and the previous release keeps serving on the migrated schema until
the roll finishes (and again if we roll the code back). So a migration must not break the
previous release. These operations in ``upgrade()`` do, and fail the check:

  * drop_table, drop_column
  * rename_table, alter_column(new_column_name=...)
  * alter_column(type_=...)                       type change
  * alter_column(nullable=False) without server_default
  * add_column(sa.Column(..., nullable=False)) without server_default
  * op.execute() SQL containing DROP TABLE/COLUMN, RENAME, ALTER COLUMN ... TYPE / SET NOT NULL

A migration that does one on purpose (the "contract" step, shipped only after no running
release uses the old shape) must carry this line, which turns its findings into notices:

    # contract-migration: approved

Usage:
    python scripts/ci/check_migration_safety.py --base origin/staging     # files changed vs base
    python scripts/ci/check_migration_safety.py path/to/migration.py ...  # explicit files

Only ``upgrade()`` is inspected (``downgrade()`` undoes an expand, so it naturally drops).
Exit status: 0 clean or approved, 1 unapproved findings, 2 usage/parse errors.
"""

from __future__ import annotations

import argparse
import ast
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

MARKER = re.compile(r"#\s*contract-migration:\s*approved\b", re.IGNORECASE)
VERSIONS_DIR = "backend/alembic/versions"

DROP_OPS = {"drop_table": "drops a table", "drop_column": "drops a column"}
RENAME_OPS = {"rename_table": "renames a table"}
DANGEROUS_SQL = [
    (re.compile(r"\bDROP\s+(TABLE|COLUMN)\b", re.I), "raw SQL drops a table/column"),
    (re.compile(r"\bRENAME\s+(COLUMN\b|TO\b)", re.I), "raw SQL renames a table/column"),
    (re.compile(r"\bALTER\s+COLUMN\s+\S+\s+(SET\s+DATA\s+)?TYPE\b", re.I), "raw SQL changes a column type"),
    (re.compile(r"\bSET\s+NOT\s+NULL\b", re.I), "raw SQL sets NOT NULL"),
]


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    message: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.message}"


def _kw(call: ast.Call, name: str) -> ast.expr | None:
    for kw in call.keywords:
        if kw.arg == name:
            return kw.value
    return None


def _is_false(node: ast.expr | None) -> bool:
    return isinstance(node, ast.Constant) and node.value is False


def _is_none(node: ast.expr | None) -> bool:
    return node is None or (isinstance(node, ast.Constant) and node.value is None)


def _method_name(call: ast.Call) -> str | None:
    # op.drop_column(...), batch_op.drop_column(...), alembic.op.drop_column(...)
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    return None


def _is_column_call(node: ast.expr) -> bool:
    return isinstance(node, ast.Call) and (
        (isinstance(node.func, ast.Attribute) and node.func.attr == "Column")
        or (isinstance(node.func, ast.Name) and node.func.id == "Column")
    )


def _string_value(node: ast.expr) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str))
    if isinstance(node, ast.Call) and node.args:  # sa.text("...")
        return _string_value(node.args[0])
    return None


def _check_call(call: ast.Call) -> list[tuple[int, str]]:
    name = _method_name(call)
    out: list[tuple[int, str]] = []
    if name in DROP_OPS:
        out.append((call.lineno, f"{name}: {DROP_OPS[name]}"))
    elif name in RENAME_OPS:
        out.append((call.lineno, f"{name}: {RENAME_OPS[name]}"))
    elif name == "alter_column":
        if _kw(call, "new_column_name") is not None:
            out.append((call.lineno, "alter_column(new_column_name=...): renames a column"))
        if _kw(call, "type_") is not None:
            out.append((call.lineno, "alter_column(type_=...): changes a column type"))
        if _is_false(_kw(call, "nullable")) and _is_none(_kw(call, "server_default")):
            out.append((call.lineno, "alter_column(nullable=False) without server_default: sets NOT NULL"))
    elif name == "add_column":
        for arg in list(call.args) + [kw.value for kw in call.keywords]:
            if _is_column_call(arg) and _is_false(_kw(arg, "nullable")) and _is_none(_kw(arg, "server_default")):
                out.append((call.lineno, "add_column: NOT NULL column without server_default "
                                         "(the previous release's INSERTs would fail)"))
    elif name == "execute" and call.args:
        sql = _string_value(call.args[0]) or ""
        for pattern, message in DANGEROUS_SQL:
            if pattern.search(sql):
                out.append((call.lineno, f"execute(): {message}"))
    return out


def check_source(source: str, path: str = "<migration>") -> list[Finding]:
    """Findings for the upgrade() function of one migration's source."""
    tree = ast.parse(source, filename=path)
    findings: list[Finding] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "upgrade":
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call):
                    findings.extend(Finding(path, line, msg) for line, msg in _check_call(sub))
    return sorted(findings, key=lambda f: f.line)


def is_approved(source: str) -> bool:
    return bool(MARKER.search(source))


def changed_migrations(base: str) -> list[Path]:
    """Migrations added or modified since the merge base with ``base``."""
    out = subprocess.run(
        ["git", "diff", "--name-only", "--diff-filter=AM", f"{base}...HEAD", "--", VERSIONS_DIR],
        check=True, capture_output=True, text=True,
    ).stdout
    return [Path(p) for p in out.splitlines() if p.endswith(".py")]


def run(paths: list[Path], *, github: bool = False) -> int:
    failed = False
    for path in paths:
        if not path.exists():  # deleted in a later commit of the range
            continue
        source = path.read_text(encoding="utf-8")
        try:
            findings = check_source(source, str(path))
        except SyntaxError as exc:
            print(f"{path}: cannot parse: {exc}")
            return 2
        if not findings:
            print(f"ok       {path}")
            continue
        approved = is_approved(source)
        print(f"{'approved' if approved else 'UNSAFE  '} {path}")
        for f in findings:
            print(f"    line {f.line}: {f.message}")
            if github:
                level = "notice" if approved else "error"
                print(f"::{level} file={f.path},line={f.line},title=Contract migration::{f.message}")
        failed = failed or not approved
    if failed:
        print(
            "\nThese operations break the release that is still running while (and after) the migration "
            "applies. Split the change into expand (this release) and contract (a later release, once "
            "nothing reads the old shape), or, for the contract step, add the line\n"
            "    # contract-migration: approved\n"
            "to the migration with a comment saying why it is safe now. See docs/deployment.md."
        )
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="*", type=Path, help="migration files (default: changed vs --base)")
    parser.add_argument("--base", help="git ref to diff against, e.g. origin/staging")
    parser.add_argument("--github", action="store_true", help="emit GitHub Actions annotations")
    args = parser.parse_args(argv)
    if args.files:
        paths = args.files
    elif args.base:
        paths = changed_migrations(args.base)
    else:
        parser.error("pass migration files or --base")
    if not paths:
        print("No new or changed migrations.")
        return 0
    return run(paths, github=args.github)


if __name__ == "__main__":
    sys.exit(main())
