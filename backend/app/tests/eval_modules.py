"""Load the benchmark tooling in ``backend/eval/`` (scripts, not a package) for tests."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

EVAL_DIR = Path(__file__).resolve().parents[2] / "eval"


def load(name: str) -> ModuleType:
    """``eval/<name>.py`` as module ``saramsa_eval_<name>`` (its sibling imports, e.g. ``scoring``,
    resolve because ``eval/`` is put on ``sys.path``)."""
    key = f"saramsa_eval_{name}"
    if key in sys.modules:
        return sys.modules[key]
    if str(EVAL_DIR) not in sys.path:
        sys.path.append(str(EVAL_DIR))
    spec = importlib.util.spec_from_file_location(key, EVAL_DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[key] = module
    spec.loader.exec_module(module)
    return module
