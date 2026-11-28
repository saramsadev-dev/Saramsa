"""The backend half of the frontend/backend API contract.

1. ``saramsa-ai/src/lib/api-contract/backend-routes.json`` (what the frontend's contract test checks
   its calls against) is exactly the route list ``app.openapi()`` produces. A route change must
   regenerate it: ``python backend/scripts/dump_api_routes.py``.
2. Type drift: the camelCase field names of the key response schemas match the hand-written wire
   types in ``saramsa-ai/src/types/api.ts``. (When ``openapi-typescript`` is adopted these types can
   be generated instead; see docs/architecture.md, "API contract".)
"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
API_TS = REPO / "saramsa-ai" / "src" / "types" / "api.ts"


def _dump_module():
    spec = importlib.util.spec_from_file_location("dump_api_routes", REPO / "backend" / "scripts" / "dump_api_routes.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def openapi(_app):
    return _app.openapi()


# --- route snapshot ------------------------------------------------------------------------------


def test_route_snapshot_matches_the_app():
    dump = _dump_module()
    snapshot = json.loads(dump.SNAPSHOT.read_text(encoding="utf-8"))

    assert snapshot["routes"] == dump.backend_routes(), (
        "backend-routes.json is stale: run `python backend/scripts/dump_api_routes.py` and commit it"
    )


def test_snapshot_covers_every_openapi_operation(openapi):
    snapshot = set(json.loads(_dump_module().SNAPSHOT.read_text(encoding="utf-8"))["routes"])
    operations = {f"{m.upper()} {p}" for p, ops in openapi["paths"].items() for m in ops}

    assert operations <= snapshot


def test_api_paths_follow_the_conventions(openapi):
    """docs/architecture.md: every route under /api/v1, plural kebab-case nouns, no trailing slash."""
    bad = []
    for path in openapi["paths"]:
        if path in ("/health/live", "/health/ready"):
            continue
        if not path.startswith("/api/v1/") or path.endswith("/"):
            bad.append(path)
            continue
        for segment in path[len("/api/v1/"):].split("/"):
            if not (re.fullmatch(r"\{[a-z_]+\}", segment) or re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*(\.json)?", segment)):
                bad.append(path)
    assert bad == []


# --- type drift: OpenAPI schemas vs saramsa-ai/src/types/api.ts -----------------------------------


def _strip_comments(source: str) -> str:
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    return re.sub(r"//[^\n]*", "", source)


def _split_top(text: str, separators: str) -> list[str]:
    """Split ``text`` on ``separators`` that are not nested in () [] {} <>."""
    parts, depth, current = [], 0, []
    i = 0
    while i < len(text):
        ch = text[i]
        if text.startswith("=>", i):
            current.append("=>")
            i += 2
            continue
        if ch in "([{<":
            depth += 1
        elif ch in ")]}>":
            depth -= 1
        if depth == 0 and ch in separators:
            parts.append("".join(current))
            current = []
        else:
            current.append(ch)
        i += 1
    parts.append("".join(current))
    return [p.strip() for p in parts if p.strip()]


class TsTypes:
    """Field names of the object types in a TypeScript module of ``export type X = ...`` aliases."""

    def __init__(self, source: str) -> None:
        source = _strip_comments(source)
        self.aliases: dict[str, str] = {}
        for match in re.finditer(r"export type (\w+)(?:<[^=]*>)?\s*=", source):
            body = source[match.end():]
            self.aliases[match.group(1)] = _split_top(body, ";")[0]

    def fields(self, type_expr: str) -> dict[str, str]:
        """``{field: type}`` of an alias name or an inline type; follows ``&``, ``| null``, arrays."""
        type_expr = type_expr.strip()
        alternatives = [t for t in _split_top(type_expr, "|") if t not in ("null", "undefined")]
        if len(alternatives) == 1 and alternatives[0] != type_expr:
            return self.fields(alternatives[0])
        if (parts := _split_top(type_expr, "&")) and len(parts) > 1:
            merged: dict[str, str] = {}
            for part in parts:
                merged.update(self.fields(part))
            return merged
        if m := re.fullmatch(r"Array<(.*)>", type_expr, flags=re.S):
            return self.fields(m.group(1))
        if type_expr.endswith("[]"):
            return self.fields(type_expr[:-2])
        if type_expr.startswith("{") and type_expr.endswith("}"):
            out = {}
            for member in _split_top(type_expr[1:-1], ";,\n"):
                if m := re.match(r"(\w+)\??\s*:\s*(.*)", member, flags=re.S):
                    out[m.group(1)] = m.group(2).strip()
            return out
        if type_expr in self.aliases:
            return self.fields(self.aliases[type_expr])
        raise KeyError(f"cannot resolve TypeScript type {type_expr!r}")

    def at(self, name: str, *path: str) -> set[str]:
        fields = self.fields(name)
        for step in path:
            fields = self.fields(fields[step])
        return set(fields)


# (OpenAPI schema, TypeScript type, path of nested fields inside it)
KEY_SCHEMAS = [
    ("RunOut", "AnalysisRun", ()),
    ("RunSummaryOut", "AnalysisRunSummary", ()),
    ("RunResults", "RunResults", ()),
    ("Totals", "RunResults", ("totals",)),
    ("ExtractionOut", "Extraction", ()),
    ("ExtractionFeature", "Extraction", ("features",)),
    ("WorkItemOut", "WorkItem", ()),
    ("Evidence", "WorkItem", ("evidence",)),
    ("UserStoryOut", "UserStory", ()),
    ("ProjectOut", "ApiProject", ()),
    ("UsageSummary", "UsageSummary", ()),
    ("QuotaUsage", "QuotaUsage", ()),
]


@pytest.fixture(scope="module")
def ts_types() -> TsTypes:
    return TsTypes(API_TS.read_text(encoding="utf-8"))


@pytest.mark.parametrize(("schema", "ts_type", "path"), KEY_SCHEMAS, ids=[s[0] for s in KEY_SCHEMAS])
def test_response_schema_fields_match_the_frontend_types(openapi, ts_types, schema, ts_type, path):
    backend = set(openapi["components"]["schemas"][schema]["properties"])
    frontend = ts_types.at(ts_type, *path)

    assert {
        "missing in api.ts": sorted(backend - frontend),
        "not sent by the backend": sorted(frontend - backend),
    } == {"missing in api.ts": [], "not sent by the backend": []}, f"{schema} vs {ts_type}{''.join('.' + p for p in path)}"


def test_ts_parser_reads_intersections_nesting_and_optional_fields():
    types = TsTypes(
        """
        /** doc */
        export type A = { id: string; nested: { x: number; y?: string | null } | null };
        export type B = A & { extra: Array<{ q: string }> };
        """
    )
    assert types.at("B") == {"id", "nested", "extra"}
    assert types.at("B", "nested") == {"x", "y"}
    assert types.at("B", "extra") == {"q"}
