"""Sync api-registry.json with the API's OpenAPI schema.

By default the schema is generated in-process from the FastAPI app
(``create_app().openapi()``), so no running server is needed and it works even
where the ``/api/schema/`` route is disabled (production serves it only with
``ENABLE_OPENAPI_SCHEMA=true``). Pass ``--remote`` (or set
``API_SCHEMA_SOURCE=remote``) to fetch ``<API_BASE_URL>/api/schema/`` from a
deployed server instead.

    python scripts/sync_api_registry_from_swagger.py            # in-process
    python scripts/sync_api_registry_from_swagger.py --remote   # from API_BASE_URL
"""

import hashlib
import json
import os
import sys
import urllib.request
from urllib.parse import urlparse


BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REGISTRY_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "api-registry.json")
DOTENV_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env")


def _load_dotenv(path):
    if not os.path.exists(path):
        return
    try:
        with open(path, "r", encoding="utf-8") as f:
            for raw in f.readlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = value
    except Exception:
        return


def _fetch_schema(base_url):
    normalized = (base_url or "").strip().rstrip("/")
    if not normalized:
        print("ERROR: base_url is empty. Cannot fetch Swagger schema.")
        sys.exit(1)
    if "://" not in normalized:
        normalized = "https://" + normalized
    parsed = urlparse(normalized)
    if parsed.scheme == "http" and parsed.hostname not in ("127.0.0.1", "localhost"):
        normalized = "https://" + normalized[len("http://"):]

    if normalized.endswith("/api"):
        url = normalized + "/schema/"
    else:
        url = normalized + "/api/schema/"
    print(f"Fetching Swagger schema from: {url}")
    req = urllib.request.Request(url)
    req.add_header("Accept", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        print(f"ERROR: Swagger schema fetch failed with HTTP {e.code}: {e.reason}")
        print(f"  URL: {url}")
        sys.exit(1)
    except urllib.error.URLError as e:
        print(f"ERROR: Cannot reach Swagger schema endpoint: {e.reason}")
        print(f"  URL: {url}")
        sys.exit(1)
    except Exception as e:
        print(f"ERROR: Unexpected error fetching Swagger schema: {e}")
        print(f"  URL: {url}")
        sys.exit(1)


def _local_schema():
    """Build the OpenAPI document from the FastAPI app without serving it.

    Importing the app needs settings, but generating the schema never touches
    the database, Redis or Azure, so placeholders are fine for anything the
    environment doesn't already provide.
    """
    if BACKEND_DIR not in sys.path:
        sys.path.insert(0, BACKEND_DIR)
    for key, value in {
        "DEBUG": "True",
        "SARAMSA_TESTING": "True",
        "SECRET_KEY": "openapi-schema-export",
        "ALLOWED_HOSTS": "localhost",
        "DATABASE_URL": "postgresql://schema:schema@localhost:5432/schema",
        "DB_SSL_REQUIRE": "false",
        "ALLOW_IN_MEMORY_CACHE": "true",
    }.items():
        os.environ.setdefault(key, value)
    print("Generating OpenAPI schema in-process (apis.main.create_app().openapi())")
    from apis.main import create_app

    return create_app().openapi()


def _load_registry():
    if not os.path.exists(REGISTRY_PATH):
        return {"version": 1, "endpoints": []}
    with open(REGISTRY_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_registry(data):
    with open(REGISTRY_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=False)
        f.write("\n")


SKIP_PREFIXES = [
    "/api/projects/",
    "/insights/",
]

SKIP_ENDPOINTS = {
    "GET /api/auth/register/",
    "GET /api/integrations/azure/",
    "POST /api/performance/reset/",
    "GET /api/integrations/{project_id}/",
    "DELETE /api/integrations/{project_id}/",
    "GET /api/integrations/{project_id}/analysis/latest/",
    "GET /api/integrations/{project_id}/trends/",
    "GET /api/integrations/{project_id}/trends/aspects/{aspect_key}/",
    "GET /api/integrations/list/",
}

FEEDBACK_INSIGHT_ALIASES = {
    "/api/feedback/analyze/": "/api/insights/analyze/",
    "/api/feedback/task-status/": "/api/insights/task-status/",
    "/api/feedback/tasks/": "/api/insights/tasks/",
    "/api/feedback/comments/": "/api/insights/comments/",
    "/api/feedback/upload/": "/api/insights/upload/",
    "/api/feedback/keywords/update/": "/api/insights/keywords/update/",
    "/api/feedback/insights/": "/api/insights/insights/",
    "/api/feedback/ingestion/": "/api/insights/ingestion/",
}


def _is_redundant(method, path):
    key = f"{method.upper()} {path}"
    if key in SKIP_ENDPOINTS:
        return True
    if any(path.startswith(prefix) for prefix in SKIP_PREFIXES):
        return True
    for feedback_prefix in FEEDBACK_INSIGHT_ALIASES:
        if path.startswith(feedback_prefix):
            return True
    return False


def _endpoint_key(method, path):
    return f"{method.upper()} {path}"


def _schema_hash(meta):
    """Deterministic hash of a Swagger operation definition.

    Captures parameters, request body, responses, and security so any
    change to the endpoint contract is detected.
    """
    sig = {
        "parameters": meta.get("parameters"),
        "requestBody": meta.get("requestBody"),
        "responses": meta.get("responses"),
        "security": meta.get("security"),
    }
    canonical = json.dumps(sig, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    _load_dotenv(DOTENV_PATH)
    remote = "--remote" in argv or os.getenv("API_SCHEMA_SOURCE", "").strip().lower() == "remote"
    if remote:
        base_url = os.getenv("API_BASE_URL", "").strip()
        if not base_url:
            # Only fall back to localhost when running locally (not in CI)
            if os.getenv("CI") or os.getenv("GITHUB_ACTIONS"):
                print("ERROR: API_BASE_URL is not set. Required in CI with --remote.")
                return 1
            base_url = "http://127.0.0.1:8000"
            print(f"API_BASE_URL not set, using local fallback: {base_url}")
        schema = _fetch_schema(base_url)
    else:
        schema = _local_schema()
    registry = _load_registry()

    existing = {}
    for ep in registry.get("endpoints", []):
        key = _endpoint_key(ep.get("method", "GET"), ep.get("path", ""))
        existing[key] = ep

    updated = []
    new_endpoints = []
    changed_endpoints = []

    paths = schema.get("paths", {})
    for path, methods in paths.items():
        if not isinstance(methods, dict):
            continue
        for method, meta in methods.items():
            if method.upper() not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                continue
            if _is_redundant(method, path):
                continue
            key = _endpoint_key(method, path)
            current_hash = _schema_hash(meta)

            if key in existing:
                ep = existing[key]
                prev_hash = ep.get("schema_hash")

                if prev_hash and prev_hash != current_hash:
                    ep["schema_changed"] = True
                    ep["prev_schema_hash"] = prev_hash
                    changed_endpoints.append(ep)

                ep["schema_hash"] = current_hash
                updated.append(ep)
                continue

            name = (meta.get("summary") or meta.get("operationId") or key)
            entry = {
                "name": name,
                "method": method.upper(),
                "path": path,
                "auth": "bearer",
                "enabled": False,
                "expected_status": 200,
                "expect_json_keys": ["data"],
                "source": "swagger",
                "discovered": True,
                "schema_hash": current_hash
            }
            updated.append(entry)
            new_endpoints.append(entry)

    unconfigured = [
        ep for ep in updated
        if ep.get("discovered") and not ep.get("enabled")
    ]

    registry["endpoints"] = updated
    _save_registry(registry)

    has_issues = False

    if new_endpoints:
        print(f"Synced registry from Swagger. {len(new_endpoints)} NEW endpoint(s) added.")
        for ep in new_endpoints:
            print(f"  + {ep['method']} {ep['path']}  ({ep['name']})")

    if changed_endpoints:
        has_issues = True
        print(f"\nWARNING: {len(changed_endpoints)} endpoint(s) have CHANGED their Swagger schema:")
        for ep in changed_endpoints:
            print(f"  ~ {ep['method']} {ep['path']}  ({ep.get('name', '')})")
        print(
            "\nThe API contract changed for the endpoints above. For each one:\n"
            "  1. Check the route handler — did the request/response shape change?\n"
            "  2. Update \"expected_status\", \"expect_json_keys\", and \"body\" in api-registry.json if needed\n"
            "  3. Remove the \"schema_changed\" flag once verified\n"
        )

    if unconfigured:
        has_issues = True
        print(f"\nERROR: {len(unconfigured)} endpoint(s) need test configuration in api-registry.json:")
        for ep in unconfigured:
            print(f"  - {ep['method']} {ep['path']}  ({ep['name']})")
        print(
            "\nFor each endpoint above, open api-registry.json and:\n"
            "  1. Set \"enabled\": true\n"
            "  2. Set the correct \"expected_status\" (e.g. 200, 201, 204)\n"
            "  3. Set \"expect_json_keys\" to match the actual response shape\n"
            "  4. Add a \"body\" object if the method requires a request body\n"
            "  5. Remove the \"discovered\": true flag once configured\n"
        )

    if has_issues:
        return 1

    print("Synced registry from Swagger. All endpoints configured, no schema changes.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
