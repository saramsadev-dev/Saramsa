"""The real-API suite's fixtures (eval/real_api/fixtures) parse to the same 30 lines in every
format, offline, so a failure of the live suite is about the model or the API, not the files."""

from __future__ import annotations

import json

import pytest

from app.features.feedback.parsing import detect_format, parse
from app.tests.eval_modules import EVAL_DIR

FIXTURES = EVAL_DIR / "real_api" / "fixtures"
EXPECTED = json.loads((FIXTURES / "expected.json").read_text(encoding="utf-8"))


def _texts(name: str) -> list[str]:
    parsed = parse(detect_format(name), (FIXTURES / name).read_bytes())
    return parsed.lines if parsed.lines is not None else [row["comment"] for row in parsed.rows]


@pytest.mark.parametrize("fmt", ["csv", "xlsx", "json", "pdf", "txt", "docx"])
def test_every_format_holds_the_same_rows(fmt):
    assert _texts(f"feedback.{fmt}") == _texts("feedback.txt")
    assert len(_texts(f"feedback.{fmt}")) == EXPECTED["rows"] == 30


def test_the_expectations_are_reachable():
    assert EXPECTED["min_not_feedback"] <= EXPECTED["planted_not_feedback"] == 3
    assert EXPECTED["min_themes"] <= len(EXPECTED["themes"])
