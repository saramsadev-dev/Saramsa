"""Django ↔ FastAPI parity check.

Starts the old Django backend and the new FastAPI backend side by side on two
identically seeded PostgreSQL databases, replays the same requests against
both (every route, as every role, with invalid and valid bodies) and diffs the
responses: status code, selected headers and the JSON body after normalising
values that are legitimately random (ids, timestamps, tokens).

    python scripts/parity/run.py --django-repo ../../Saramsa/backend \
        --pg postgresql://saramsa:saramsa@localhost:55432 [--report parity_report.json]

Exit code 0 when every response matches.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent.parent
sys.path.insert(0, str(BACKEND))

SECRET_KEY = "parity-secret-key"
sys.path.insert(0, str(HERE))
from scenarios import build_scenarios  # noqa: E402
from seed import USERS  # noqa: E402

COMMON_ENV = {
    "DEBUG": "True",
    "SECRET_KEY": SECRET_KEY,
    "ALLOWED_HOSTS": "127.0.0.1,localhost",
    "DB_SSL_REQUIRE": "false",
    "ALLOW_IN_MEMORY_CACHE": "true",
    "THROTTLE_RATE_USER": "100000/minute",
    "THROTTLE_RATE_ANON": "100000/minute",
    "THROTTLE_RATE_LOGIN": "100000/minute",
    "THROTTLE_RATE_ANALYSIS": "100000/minute",
    "THROTTLE_RATE_WORK_ITEMS": "100000/minute",
    "FRONTEND_BASE_URL": "http://localhost:3001",
    "BACKEND_BASE_URL": "",
    "PYTHONIOENCODING": "utf-8",
    "OTEL_SDK_DISABLED": "true",
}
for _var in ("REDIS_URL", "AZURE_API_KEY", "AZURE_ENDPOINT_URL", "AZURE_DEPLOYMENT_NAME", "STRIPE_SECRET_KEY",
             "SLACK_CLIENT_ID", "APPLICATIONINSIGHTS_CONNECTION_STRING", "AZURE_EMAIL_CONNECTION_STRING",
             "PII_LANGUAGE_KEY", "STRIPE_WEBHOOK_SECRET"):
    COMMON_ENV[_var] = ""

UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
HEX32_RE = re.compile(r"\b[0-9a-f]{32}\b")
JWT_RE = re.compile(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")
ISO_RE = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?")
EPOCH_RE = re.compile(r"\b1[6-9]\d{8}(\.\d+)?\b")
TOKEN_RE = re.compile(r"\b[A-Za-z0-9_-]{40,}\b")
VOLATILE_KEYS = {"timestamp", "request_id", "processing_time", "duration_ms", "latency_ms", "last_updated"}


def _norm_str(value: str) -> str:
    value = JWT_RE.sub("<jwt>", value)
    value = UUID_RE.sub("<uuid>", value)
    value = ISO_RE.sub("<datetime>", value)
    value = HEX32_RE.sub("<hex>", value)
    value = EPOCH_RE.sub("<epoch>", value)
    value = TOKEN_RE.sub("<token>", value)
    value = re.sub(r"_\d{10}\.\d+", "_<ts>", value)  # f"insight_{timestamp}" style ids
    value = re.sub(r"\b([a-z]+_)[0-9a-f]{8,16}\b", r"\1<hexid>", value)  # user_6de785df0e70 style ids
    return value


def normalise(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: ("<volatile>" if k in VOLATILE_KEYS else normalise(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [normalise(v) for v in obj]
    if isinstance(obj, str):
        return _norm_str(obj)
    if isinstance(obj, float) and obj > 1e9:
        return "<epoch>"
    return obj


def _diff(a: Any, b: Any, path: str = "$") -> List[str]:
    if type(a) is not type(b) and not (isinstance(a, (int, float)) and isinstance(b, (int, float))):
        return [f"{path}: {json.dumps(a)[:200]} != {json.dumps(b)[:200]}"]
    if isinstance(a, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            if k not in a:
                out.append(f"{path}.{k}: missing in django (fastapi={json.dumps(b[k])[:120]})")
            elif k not in b:
                out.append(f"{path}.{k}: missing in fastapi (django={json.dumps(a[k])[:120]})")
            else:
                out.extend(_diff(a[k], b[k], f"{path}.{k}"))
        return out
    if isinstance(a, list):
        if len(a) != len(b):
            return [f"{path}: list length {len(a)} != {len(b)}"]
        out = []
        for i, (x, y) in enumerate(zip(a, b)):
            out.extend(_diff(x, y, f"{path}[{i}]"))
        return out
    return [] if a == b else [f"{path}: {json.dumps(a)[:200]} != {json.dumps(b)[:200]}"]


def _wait(url: str, proc: subprocess.Popen, name: str, timeout: float = 180) -> None:
    start = time.time()
    while time.time() - start < timeout:
        if proc.poll() is not None:
            raise RuntimeError(f"{name} exited with {proc.returncode}")
        try:
            httpx.get(url, timeout=2)
            return
        except httpx.HTTPError:
            time.sleep(1)
    raise RuntimeError(f"{name} did not start within {timeout}s")


def _tokens() -> Dict[str, str]:
    os.environ.update({"DEBUG": "True", "SARAMSA_TESTING": "True", "SECRET_KEY": SECRET_KEY,
                       "DB_SSL_REQUIRE": "false", "DATABASE_URL": "postgresql://unused@localhost/unused"})
    from apis.core.jwt_tokens import tokens_for_user

    out = {}
    for key, (uid, email, profile) in USERS.items():
        out[key] = tokens_for_user({"id": uid, "email": email, "is_staff": key == "superadmin", "profile": profile})["access"]
    return out


class _Ctx(dict):
    def __missing__(self, key):
        return f"missing-{key}"


def _send(client: httpx.Client, base: str, sc: dict, auth: Optional[str], ctx: dict) -> dict:
    path = sc["path"].format_map(_Ctx(ctx))
    headers = dict(sc.get("headers") or {})
    if auth:
        headers["Authorization"] = f"Bearer {auth}"
    kwargs: Dict[str, Any] = {"headers": headers, "params": sc.get("params")}
    if "json" in sc:
        raw = json.dumps(sc["json"])
        for var, val in ctx.items():
            raw = raw.replace("{%s}" % var, val)
        kwargs["json"] = json.loads(raw)
    if "files" in sc:
        kwargs["files"] = sc["files"]
        kwargs["data"] = sc.get("data")
    if "content" in sc:
        kwargs["content"] = sc["content"]
    start = time.time()
    try:
        resp = client.request(sc["method"], base + path, **kwargs)
    except httpx.HTTPError as exc:
        return {"status": "error", "error": f"{exc.__class__.__name__}: {exc}", "elapsed": time.time() - start}
    try:
        body = resp.json()
    except ValueError:
        body = {"<non-json>": resp.text[:300]}
    return {
        "status": resp.status_code,
        "body": body,
        "headers": {h: resp.headers.get(h) for h in ("content-type", "www-authenticate", "retry-after", "location")
                    if resp.headers.get(h)},
        "elapsed": round(time.time() - start, 3),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--django-repo", required=True, help="path to the Django backend (with venv/)")
    parser.add_argument("--pg", default="postgresql://saramsa:saramsa@localhost:55432")
    parser.add_argument("--redis", default="redis://localhost:56379")
    parser.add_argument("--report", default=str(BACKEND / "parity_report.json"))
    parser.add_argument("--only", default="", help="regex filter on scenario names")
    parser.add_argument("--no-reseed", action="store_true")
    args = parser.parse_args()

    django_repo = Path(args.django_repo).resolve()
    if not args.no_reseed:
        reseed(args.pg)

    dj_env = {**os.environ, **COMMON_ENV, "DJANGO_TEST_MODE": "1", "DJANGO_SETTINGS_MODULE": "apis.settings",
              "DATABASE_URL": f"{args.pg}/parity_django",
              "CELERY_BROKER_URL": f"{args.redis}/1", "CELERY_RESULT_BACKEND": f"{args.redis}/2"}
    fa_env = {**os.environ, **COMMON_ENV, "SARAMSA_TESTING": "True", "DATABASE_URL": f"{args.pg}/parity_fastapi",
              "CELERY_BROKER_URL": f"{args.redis}/3", "CELERY_RESULT_BACKEND": f"{args.redis}/4"}
    dj_python = django_repo / "venv" / "Scripts" / "python.exe"
    fa_python = BACKEND / ".venv" / "Scripts" / "python.exe"
    logs = BACKEND / "logs"
    logs.mkdir(exist_ok=True)
    dj = subprocess.Popen([str(dj_python), "manage.py", "runserver", "127.0.0.1:18001", "--noreload"],
                          cwd=django_repo, env=dj_env, stdout=open(logs / "parity_django.log", "w"),
                          stderr=subprocess.STDOUT)
    fa = subprocess.Popen([str(fa_python), "-m", "uvicorn", "apis.main:create_app", "--factory", "--host",
                           "127.0.0.1", "--port", "18002"], cwd=BACKEND, env=fa_env,
                          stdout=open(logs / "parity_fastapi.log", "w"), stderr=subprocess.STDOUT)
    results = []
    try:
        _wait("http://127.0.0.1:18001/", dj, "django")
        _wait("http://127.0.0.1:18002/", fa, "fastapi")
        tokens = _tokens()
        only = re.compile(args.only) if args.only else None
        ctx_dj: Dict[str, str] = {}
        ctx_fa: Dict[str, str] = {}
        with httpx.Client(timeout=90) as client:
            for sc in build_scenarios():
                if only and not only.search(sc["name"]):
                    continue
                auth = tokens.get(sc.get("as")) if sc.get("as") else None
                r_dj = _send(client, "http://127.0.0.1:18001", sc, auth, ctx_dj)
                r_fa = _send(client, "http://127.0.0.1:18002", sc, auth, ctx_fa)
                for side, r, ctx in (("django", r_dj, ctx_dj), ("fastapi", r_fa, ctx_fa)):
                    for var, expr in (sc.get("capture") or {}).items():
                        val = _extract(r.get("body"), expr)
                        if val is not None:
                            ctx[var] = str(val)
                diffs = []
                if r_dj["status"] != r_fa["status"]:
                    diffs.append(f"status {r_dj['status']} != {r_fa['status']}")
                if not sc.get("status_only"):
                    diffs.extend(_diff(normalise(r_dj.get("body")), normalise(r_fa.get("body"))))
                    for h in ("www-authenticate", "retry-after"):
                        if (r_dj.get("headers") or {}).get(h) != (r_fa.get("headers") or {}).get(h):
                            diffs.append(f"header {h}: {r_dj.get('headers', {}).get(h)} != {r_fa.get('headers', {}).get(h)}")
                results.append({"name": sc["name"], "method": sc["method"], "path": sc["path"], "as": sc.get("as"),
                                "match": not diffs, "diffs": diffs[:20], "django": r_dj, "fastapi": r_fa})
    finally:
        for p in (dj, fa):
            p.terminate()
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                p.kill()

    matched = sum(r["match"] for r in results)
    Path(args.report).write_text(json.dumps(results, indent=1, default=str))
    print(f"\n{matched}/{len(results)} responses identical  (report: {args.report})")
    for r in results:
        if not r["match"]:
            print(f"\nDIFF {r['name']}  [{r['method']} {r['path']} as {r['as']}]")
            for d in r["diffs"][:6]:
                print("   ", d)
    return 0 if matched == len(results) else 1


def _extract(body: Any, expr: str) -> Any:
    cur = body
    for part in expr.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return None
    return cur


def reseed(pg: str) -> None:
    env = {**os.environ, "DEBUG": "True", "SARAMSA_TESTING": "True", "SECRET_KEY": SECRET_KEY,
           "DB_SSL_REQUIRE": "false", "PYTHONPATH": str(BACKEND), "PARITY_SECRET_KEY": SECRET_KEY}
    admin = f"{pg}/postgres"
    from sqlalchemy import create_engine, text

    eng = create_engine(admin, isolation_level="AUTOCOMMIT")
    with eng.connect() as conn:
        for db, template in (("parity_django", "django_ref"), ("parity_fastapi", "alembic_gen")):
            conn.execute(text(f'DROP DATABASE IF EXISTS "{db}" WITH (FORCE)'))
            conn.execute(text(f'CREATE DATABASE "{db}" TEMPLATE "{template}"'))
    eng.dispose()
    for db in ("parity_django", "parity_fastapi"):
        subprocess.run([str(BACKEND / ".venv" / "Scripts" / "python.exe"), "-W", "ignore", str(HERE / "seed.py"),
                        f"{pg}/{db}"], check=True, env={**env, "DATABASE_URL": f"{pg}/{db}"}, cwd=BACKEND)


if __name__ == "__main__":
    sys.exit(main())
