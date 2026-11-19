"""``app.infrastructure`` is shared plumbing: it never reaches into features or legacy apps."""

from __future__ import annotations

import ast
from pathlib import Path

INFRA_DIR = Path(__file__).resolve().parents[1]
FORBIDDEN = ("app.features", "aiCore", "apis", "billing", "authentication", "feedback_analysis",
             "integrations", "work_items")


def _imported_modules(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            yield node.module


def test_infrastructure_imports_no_feature_or_legacy_module():
    offenders = [
        f"{path.relative_to(INFRA_DIR)}: {module}"
        for path in INFRA_DIR.rglob("*.py")
        for module in _imported_modules(path)
        if any(module == name or module.startswith(name + ".") for name in FORBIDDEN)
    ]
    assert offenders == []
