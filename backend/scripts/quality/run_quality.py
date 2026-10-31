"""Analysis output-quality comparison: Django backend vs FastAPI backend.

Runs the real LLM pipeline end to end (API -> Celery worker -> Azure OpenAI ->
database) on both backends with the same datasets, several times each, then
scores every output:

* correctness  - schema validity, comment coverage, failed comments,
                 sentiment percentages summing to 100
* richness     - features, keywords, sample comments, descriptions
* accuracy     - on the labelled tickertape CSV: sentiment of sample comments
                 vs the human label, and feature purity vs the labelled
                 feature_area
* stability    - feature-set overlap between runs of the same backend and
                 between the two backends
* work items   - count, field completeness, duplicate titles

Only the Azure OpenAI settings are taken from the Django repo's .env; the
database, Redis, Celery broker, email, Stripe, Slack and telemetry all point at
local/blank values so nothing touches production.

    python scripts/quality/run_quality.py --django-repo ../../Saramsa/backend --runs 2
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from statistics import mean
from typing import Any, Dict, List, Optional

import httpx
from dotenv import dotenv_values
from sqlalchemy import create_engine, text

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent.parent
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "scripts" / "parity"))

SECRET_KEY = "quality-secret-key"
AI_KEYS = ("AZURE_ENDPOINT_URL", "AZURE_DEPLOYMENT_NAME", "AZURE_API_KEY", "AZURE_API_VERSION",
           "LLM_MAX_CONCURRENT_REQUESTS", "AZURE_OPENAI_EMBEDDING_DEPLOYMENT")
BLANK = ("JIRA_EMAIL", "JIRA_API_TOKEN", "JIRA_DOMAIN", "JIRA_PROJECT_KEY", "AZURE_DEVOPS_ORGANIZATION",
         "AZURE_DEVOPS_PROJECT", "AZURE_DEVOPS_PAT", "SLACK_WEBHOOK_URL", "LINEAR_API_KEY",
         "AZURE_EMAIL_CONNECTION_STRING", "SLACK_CLIENT_ID", "SLACK_CLIENT_SECRET", "SLACK_SIGNING_SECRET",
         "SLACK_REDIRECT_URI", "STRIPE_SECRET_KEY", "STRIPE_WEBHOOK_SECRET", "PII_LANGUAGE_KEY",
         "APPLICATIONINSIGHTS_CONNECTION_STRING", "FLOWER_BASIC_AUTH", "BACKEND_BASE_URL")


def _datasets(data_dir: Path) -> List[dict]:
    rows = list(csv.DictReader(open(data_dir / "tickertape_customer_feedback (1).csv", encoding="utf-8")))
    return [
        {"name": "hotel-10", "kind": "json", "comments": json.load(open(data_dir / "Data-30.json", encoding="utf-8"))},
        {"name": "hotel-101", "kind": "json", "comments": json.load(open(data_dir / "Data-100.json", encoding="utf-8"))},
        {"name": "tickertape-200", "kind": "csv", "path": data_dir / "tickertape_customer_feedback (1).csv",
         "labels": {r["feedback_text"].strip(): (r["sentiment"], r["feature_area"]) for r in rows},
         "comments": [r["feedback_text"] for r in rows]},
    ]


# --------------------------------------------------------------------------- stack

def _env(base: dict, extra: dict) -> dict:
    env = {**os.environ, **base, **extra}
    for k in BLANK:
        env[k] = ""
    return env


def start_stack(name: str, python: Path, cwd: Path, port: int, env: dict, logs: Path, server_cmd: List[str]):
    server = subprocess.Popen([str(python), *server_cmd], cwd=cwd, env=env,
                              stdout=open(logs / f"quality_{name}_api.log", "w"), stderr=subprocess.STDOUT)
    worker = subprocess.Popen([str(python), "-m", "celery", "-A", "apis", "worker", "--pool=solo", "-l", "info",
                               "-n", f"quality-{name}@%h"], cwd=cwd, env=env,
                              stdout=open(logs / f"quality_{name}_worker.log", "w"), stderr=subprocess.STDOUT)
    deadline = time.time() + 180
    while time.time() < deadline:
        if server.poll() is not None:
            raise RuntimeError(f"{name} API exited ({server.returncode})")
        try:
            httpx.get(f"http://127.0.0.1:{port}/", timeout=2)
            break
        except httpx.HTTPError:
            time.sleep(1)
    else:
        raise RuntimeError(f"{name} API did not start")
    while time.time() < deadline:
        if "ready." in (logs / f"quality_{name}_worker.log").read_text(errors="ignore"):
            return server, worker
        if worker.poll() is not None:
            raise RuntimeError(f"{name} worker exited ({worker.returncode})")
        time.sleep(1)
    raise RuntimeError(f"{name} worker did not become ready")


# --------------------------------------------------------------------------- run

def _token() -> str:
    os.environ.update({"DEBUG": "True", "SARAMSA_TESTING": "True", "SECRET_KEY": SECRET_KEY,
                       "DB_SSL_REQUIRE": "false", "DATABASE_URL": "postgresql://unused@localhost/unused"})
    from apis.core.jwt_tokens import tokens_for_user
    from seed import USERS

    uid, email, profile = USERS["owner"]
    return tokens_for_user({"id": uid, "email": email, "profile": profile})["access"]


def run_one(base: str, token: str, ds: dict, label: str, db_url: str) -> dict:
    h = {"Authorization": f"Bearer {token}"}
    out: Dict[str, Any] = {"backend": label, "dataset": ds["name"], "n_comments": len(ds["comments"])}
    with httpx.Client(timeout=300) as c:
        r = c.post(f"{base}/api/integrations/projects/create/", headers=h,
                   json={"project_name": f"Quality {ds['name']} {time.time():.0f}", "description": "quality run"})
        r.raise_for_status()
        body = r.json()["data"]
        project_id = body.get("id") or (body.get("project") or {}).get("id")
        out["project_id"] = project_id
        t0 = time.time()
        if ds["kind"] == "json":
            r = c.post(f"{base}/api/insights/analyze/", headers=h,
                       json={"comments": ds["comments"], "project_id": project_id, "file_name": f"{ds['name']}.json"})
        else:
            with open(ds["path"], "rb") as fh:
                r = c.post(f"{base}/api/insights/ingest/", headers=h, data={"project_id": project_id},
                           files={"file": ("tickertape.csv", fh.read(), "text/csv")})
        out["start_status"] = r.status_code
        if r.status_code >= 300:
            out["error"] = r.text[:500]
            return out
        start = r.json().get("data") or {}
        task_id, analysis_id = start.get("task_id"), start.get("analysis_id")
        out.update(task_id=task_id, analysis_id=analysis_id)
        status = None
        while time.time() - t0 < 1800:
            s = c.get(f"{base}/api/insights/task-status/{task_id}/", headers=h)
            data = (s.json().get("data") or s.json()) if s.status_code == 200 else {}
            status = data.get("status")
            if status in ("SUCCESS", "PARTIAL", "FAILED", "FAILURE", "COMPLETED") or data.get("ready"):
                break
            time.sleep(5)
        out["final_status"] = status
        out["duration_s"] = round(time.time() - t0, 1)
        eng = create_engine(db_url)
        with eng.connect() as conn:
            row = conn.execute(text("select payload, status from analysis where project_id = :p order by created_at desc limit 1"),
                               {"p": project_id}).first()
        eng.dispose()
        out["db_status"] = row[1] if row else None
        payload = row[0] if row else {}
        out["payload"] = {k: payload.get(k) for k in ("analysisData", "failed_count", "partial", "narration",
                                                     "work_item_candidates", "insights", "comments_count")}
        if not payload.get("analysisData"):
            out["error"] = "no analysisData saved"
            return out
        w0 = time.time()
        r = c.post(f"{base}/api/insights/user-story-creation/", headers=h, timeout=600, json={
            "analysis_data": {**payload["analysisData"], "narration": payload.get("narration"),
                              "work_item_candidates": payload.get("work_item_candidates")},
            "comments": ds["comments"], "platform": "jira", "process_template": "Agile", "project_id": project_id,
        })
        out["work_items_status"] = r.status_code
        out["work_items_duration_s"] = round(time.time() - w0, 1)
        try:
            wdata = r.json().get("data") or {}
        except ValueError:
            wdata = {}
        out["work_items"] = _find_work_items(wdata)
    return out


def _find_work_items(obj: Any) -> List[dict]:
    if isinstance(obj, dict):
        for key in ("work_items", "user_stories", "items"):
            v = obj.get(key)
            if isinstance(v, list) and v and isinstance(v[0], dict) and "title" in v[0]:
                return v
        for v in obj.values():
            found = _find_work_items(v)
            if found:
                return found
    if isinstance(obj, list):
        for v in obj:
            found = _find_work_items(v)
            if found:
                return found
    return []


# --------------------------------------------------------------------------- scoring

def _tokens(name: str) -> frozenset:
    return frozenset(w for w in re.findall(r"[a-z]+", name.lower()) if len(w) > 2 and w not in {"and", "the", "with"})


def feature_overlap(a: List[str], b: List[str]) -> float:
    """Greedy fuzzy match of feature names (token Jaccard >= 0.34) -> F1."""
    if not a or not b:
        return 0.0
    ta, tb = [_tokens(x) for x in a], [_tokens(x) for x in b]
    used, hits = set(), 0
    for x in ta:
        best, bi = 0.0, None
        for j, y in enumerate(tb):
            if j in used or not (x | y):
                continue
            s = len(x & y) / len(x | y)
            if s > best:
                best, bi = s, j
        if bi is not None and best >= 0.34:
            used.add(bi)
            hits += 1
    p, r = hits / len(a), hits / len(b)
    return round(2 * p * r / (p + r), 3) if p + r else 0.0


def _evidence_text(e: Any) -> str:
    return (e.get("text") if isinstance(e, dict) else str(e) or "").strip()


def score(run: dict, ds: dict) -> dict:
    s: Dict[str, Any] = {k: run.get(k) for k in ("backend", "dataset", "n_comments", "final_status", "db_status",
                                               "duration_s", "work_items_status", "work_items_duration_s")}
    ad = (run.get("payload") or {}).get("analysisData")
    if not ad:
        s["ok"] = False
        s["error"] = run.get("error")
        return s
    try:
        from feedback_analysis.schemas.analysis_data_schema import validate_analysis_data

        validate_analysis_data(ad)
        s["schema_valid"] = True
    except Exception as exc:  # noqa: BLE001
        s["schema_valid"] = False
        s["schema_error"] = str(exc)[:200]
    feats = ad.get("features") or []
    counts = ad.get("counts") or {}
    overall = ad.get("overall") or {}
    s["ok"] = True
    s["counted"] = counts.get("total")
    s["coverage"] = round((counts.get("total") or 0) / run["n_comments"], 3)
    s["failed_comments"] = (run.get("payload") or {}).get("failed_count") or 0
    s["overall_pos_neg_neu"] = [round(overall.get(k, 0), 1) for k in ("positive", "negative", "neutral")]
    s["overall_sums_100"] = abs(sum(overall.get(k, 0) for k in ("positive", "negative", "neutral")) - 100) < 1.5
    s["features"] = len(feats)
    s["feature_names"] = [f.get("name") for f in feats]
    s["features_with_keywords"] = sum(1 for f in feats if f.get("keywords"))
    s["features_with_description"] = sum(1 for f in feats if (f.get("description") or "").strip())
    s["features_with_samples"] = sum(1 for f in feats if any((f.get("sample_comments") or {}).get(b) for b in ("positive", "negative", "neutral")))
    s["feature_sentiment_sums_100"] = all(
        abs(sum((f.get("sentiment") or {}).get(k, 0) for k in ("positive", "negative", "neutral")) - 100) < 1.5 for f in feats)
    s["insights"] = len((run.get("payload") or {}).get("insights") or [])
    if ds.get("labels"):
        labels = ds["labels"]
        hits = total = 0
        purity_num = purity_den = 0
        for f in feats:
            areas = []
            for bucket, expect in (("positive", "Positive"), ("negative", "Negative"), ("neutral", None)):
                for e in (f.get("sample_comments") or {}).get(bucket) or []:
                    lab = labels.get(_evidence_text(e))
                    if not lab:
                        continue
                    areas.append(lab[1])
                    if lab[0] in ("Positive", "Negative"):
                        total += 1
                        hits += int(expect == lab[0])
            if areas:
                purity_num += Counter(areas).most_common(1)[0][1]
                purity_den += len(areas)
        s["sample_sentiment_accuracy"] = round(hits / total, 3) if total else None
        s["sample_sentiment_n"] = total
        s["feature_purity"] = round(purity_num / purity_den, 3) if purity_den else None
        lab_pos = sum(1 for v in labels.values() if v[0] == "Positive") / len(labels) * 100
        lab_neg = sum(1 for v in labels.values() if v[0] == "Negative") / len(labels) * 100
        s["overall_vs_labels_abs_err"] = round(abs(overall.get("positive", 0) - lab_pos) + abs(overall.get("negative", 0) - lab_neg), 1)
    wis = run.get("work_items") or []
    s["work_items"] = len(wis)
    if wis:
        def has(w, *keys):
            return any(str(w.get(k) or "").strip() for k in keys)
        s["wi_title_pct"] = round(mean(has(w, "title") for w in wis) * 100)
        s["wi_description_pct"] = round(mean(has(w, "description") for w in wis) * 100)
        s["wi_acceptance_pct"] = round(mean(has(w, "acceptance_criteria", "acceptancecriteria") for w in wis) * 100)
        s["wi_priority_pct"] = round(mean(has(w, "priority") for w in wis) * 100)
        titles = [(w.get("title") or "").strip().lower() for w in wis]
        s["wi_duplicate_titles"] = len(titles) - len(set(titles))
        s["wi_avg_description_words"] = round(mean(len(str(w.get("description") or "").split()) for w in wis), 1)
    return s


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--django-repo", required=True)
    ap.add_argument("--pg", default="postgresql://saramsa:saramsa@localhost:55432")
    ap.add_argument("--redis", default="redis://localhost:56379")
    ap.add_argument("--runs", type=int, default=2)
    ap.add_argument("--datasets", default="hotel-10,hotel-101,tickertape-200")
    ap.add_argument("--out", default=str(BACKEND / "quality_report.json"))
    args = ap.parse_args()

    django_repo = Path(args.django_repo).resolve()
    secrets = dotenv_values(django_repo / ".env")
    ai = {k: secrets[k] for k in AI_KEYS if secrets.get(k)}
    missing = [k for k in AI_KEYS[:4] if k not in ai]
    if missing:
        print("Missing Azure OpenAI settings:", missing)
        return 2

    from parity_reseed import reseed_quality  # local helper below
    reseed_quality(args.pg, SECRET_KEY)

    base_env = {"DEBUG": "True", "SECRET_KEY": SECRET_KEY, "ALLOWED_HOSTS": "127.0.0.1,localhost",
                "DB_SSL_REQUIRE": "false", "ALLOW_IN_MEMORY_CACHE": "true", "PYTHONIOENCODING": "utf-8",
                "THROTTLE_RATE_USER": "100000/minute", "THROTTLE_RATE_ANALYSIS": "100000/minute",
                "THROTTLE_RATE_UPLOAD": "100000/minute", "THROTTLE_RATE_WORK_ITEMS": "100000/minute",
                "OTEL_SDK_DISABLED": "true", "WORKITEMS_V2_ENABLED": "true", "EMAIL_BACKEND": "django.core.mail.backends.console.EmailBackend",
                **ai}
    stacks = {
        "django": dict(python=django_repo / "venv" / "Scripts" / "python.exe", cwd=django_repo, port=18101,
                       db=f"{args.pg}/quality_django",
                       server_cmd=["manage.py", "runserver", "127.0.0.1:18101", "--noreload"],
                       env=_env(base_env, {"DJANGO_TEST_MODE": "1", "DJANGO_SETTINGS_MODULE": "apis.settings",
                                           "DATABASE_URL": f"{args.pg}/quality_django",
                                           "REDIS_URL": f"{args.redis}/9", "CELERY_BROKER_URL": f"{args.redis}/10",
                                           "CELERY_RESULT_BACKEND": f"{args.redis}/11"})),
        "fastapi": dict(python=BACKEND / ".venv" / "Scripts" / "python.exe", cwd=BACKEND, port=18102,
                        db=f"{args.pg}/quality_fastapi",
                        server_cmd=["-m", "uvicorn", "apis.main:create_app", "--factory", "--host", "127.0.0.1",
                                    "--port", "18102"],
                        env=_env(base_env, {"SARAMSA_TESTING": "True", "DATABASE_URL": f"{args.pg}/quality_fastapi",
                                            "REDIS_URL": f"{args.redis}/12", "CELERY_BROKER_URL": f"{args.redis}/13",
                                            "CELERY_RESULT_BACKEND": f"{args.redis}/14"})),
    }
    logs = BACKEND / "logs"
    logs.mkdir(exist_ok=True)
    procs = []
    results = []
    try:
        for name, st in stacks.items():
            procs += list(start_stack(name, st["python"], st["cwd"], st["port"], st["env"], logs, st["server_cmd"]))
            print(f"{name} stack ready", flush=True)
        token = _token()
        wanted = set(args.datasets.split(","))
        for ds in _datasets(django_repo.parent / "Saramsa-Data"):
            if ds["name"] not in wanted:
                continue
            for run in range(1, args.runs + 1):
                for name, st in stacks.items():  # interleave so time-of-day/rate effects hit both equally
                    print(f"-> {ds['name']} run {run} on {name} ...", flush=True)
                    raw = run_one(f"http://127.0.0.1:{st['port']}", token, ds, name, st["db"])
                    raw["run"] = run
                    sc = score(raw, ds)
                    sc["run"] = run
                    results.append({"raw": raw, "score": sc})
                    print("   ", json.dumps({k: sc.get(k) for k in ("final_status", "duration_s", "coverage", "features",
                                                                     "failed_comments", "work_items",
                                                                     "sample_sentiment_accuracy", "feature_purity")}),
                          flush=True)
                    Path(args.out).write_text(json.dumps(results, indent=1, default=str))
    finally:
        for p in procs:
            p.terminate()
            try:
                p.wait(15)
            except subprocess.TimeoutExpired:
                p.kill()

    # stability
    stab = []
    for ds_name in sorted({r["score"]["dataset"] for r in results}):
        by = {(r["score"]["backend"], r["score"]["run"]): r["score"].get("feature_names") or [] for r in results
              if r["score"]["dataset"] == ds_name}
        for backend in ("django", "fastapi"):
            if (backend, 1) in by and (backend, 2) in by:
                stab.append({"dataset": ds_name, "pair": f"{backend} run1 vs run2",
                             "feature_f1": feature_overlap(by[(backend, 1)], by[(backend, 2)])})
        for run in range(1, args.runs + 1):
            if ("django", run) in by and ("fastapi", run) in by:
                stab.append({"dataset": ds_name, "pair": f"django vs fastapi run{run}",
                             "feature_f1": feature_overlap(by[("django", run)], by[("fastapi", run)])})
    Path(args.out).write_text(json.dumps({"runs": results, "stability": stab}, indent=1, default=str))
    print("\nSTABILITY", json.dumps(stab, indent=1))
    print("report:", args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
