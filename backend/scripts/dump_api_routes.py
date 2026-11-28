"""Write the backend's route list for the frontend API-contract check.

    python scripts/dump_api_routes.py          # rewrite the snapshot
    python scripts/dump_api_routes.py --check  # exit 1 if the snapshot is stale

The snapshot (``saramsa-ai/src/lib/api-contract/backend-routes.json``) is the list of every
``METHOD /path`` the app serves (full paths). The frontend vitest
``api-contract.test.ts`` checks every call it makes against it, and that every backend route is
either called or allowlisted. ``app/tests/test_api_contract.py`` fails when the snapshot no
longer matches the app, so a backend route change must regenerate it in the same commit.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
SNAPSHOT = BACKEND.parent / "saramsa-ai" / "src" / "lib" / "api-contract" / "backend-routes.json"
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}


def backend_routes() -> list[str]:
    """Every ``METHOD /path`` the app serves, sorted: the operations of ``app.openapi()`` plus the
    routes left out of the schema (the docs pages, the Slack OAuth callback)."""
    from starlette.routing import Route

    from app.main import create_app

    app = create_app()
    routes = set()
    for path, operations in app.openapi()["paths"].items():
        routes.update(f"{method.upper()} {path}" for method in operations if method.upper() in METHODS)
    for route in app.routes:
        if isinstance(route, Route) and not getattr(route, "include_in_schema", True):
            routes.update(f"{method} {route.path}" for method in route.methods or () if method in METHODS)
    return sorted(routes)


def render(routes: list[str]) -> str:
    return json.dumps({"generatedBy": "backend/scripts/dump_api_routes.py", "routes": routes}, indent=2) + "\n"


def main(argv: list[str]) -> int:
    # Building the app needs settings, not a database.
    os.environ["ENVIRONMENT"] = "test"
    os.environ.setdefault("SECRET_KEY", "contract-dump")
    os.environ.setdefault("DATABASE_URL", "postgresql://contract:contract@localhost:1/contract")
    sys.path.insert(0, str(BACKEND))
    expected = render(backend_routes())
    if "--check" in argv:
        current = SNAPSHOT.read_text(encoding="utf-8") if SNAPSHOT.exists() else ""
        if current != expected:
            print(f"{SNAPSHOT} is stale: run python backend/scripts/dump_api_routes.py", file=sys.stderr)
            return 1
        return 0
    SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOT.write_text(expected, encoding="utf-8", newline="\n")
    print(f"wrote {SNAPSHOT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
