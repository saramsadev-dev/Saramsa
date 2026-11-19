"""Feature slices import no legacy app, and reach other slices only through their package exports."""

from __future__ import annotations

import ast
from pathlib import Path

FEATURES_DIR = Path(__file__).resolve().parents[1] / "features"
LEGACY = ("aiCore", "apis", "billing", "authentication", "feedback_analysis", "integrations", "work_items")


def _imports(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            yield node.module


def _slice_files():
    for slice_dir in sorted(p for p in FEATURES_DIR.iterdir() if (p / "__init__.py").exists()):
        for path in slice_dir.rglob("*.py"):
            yield slice_dir.name, path


def test_features_import_no_legacy_app():
    offenders = [
        f"{path.relative_to(FEATURES_DIR)}: {module}"
        for _, path in _slice_files()
        for module in _imports(path)
        if any(module == name or module.startswith(name + ".") for name in LEGACY)
    ]
    assert offenders == []


def test_slices_use_only_other_slices_public_exports():
    """``app.features.<other>`` is fine; ``app.features.<other>.service`` is not.
    Test code may also use another slice's ``tests.fixtures`` helpers."""
    offenders = []
    for owner, path in _slice_files():
        for module in _imports(path):
            parts = module.split(".")
            if parts[:2] != ["app", "features"] or len(parts) < 4 or parts[2] == owner:
                continue
            if parts[3:] == ["tests", "fixtures"] and "tests" in path.relative_to(FEATURES_DIR).parts:
                continue
            offenders.append(f"{path.relative_to(FEATURES_DIR)}: {module}")
    assert offenders == []
