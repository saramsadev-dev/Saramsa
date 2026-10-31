"""End-to-end output-quality evaluation of the Saramsa feedback pipeline.

For every dataset in eval/datasets/<name>/ (input file + Claude-written
reference labels, see DATASET_SPEC.md) this:

1. uploads the file through the real flow (POST /api/insights/ingest/ ->
   Celery worker -> Azure OpenAI -> database), on the FastAPI backend,
2. reads the saved analysis plus the per-comment classifications the worker
   dumps when SARAMSA_EVAL_DUMP_DIR is set,
3. generates work items (POST /api/insights/user-story-creation/),
4. scores everything against the reference labels and writes a JSON + Markdown
   report, alongside a "Claude reference analysis" built from the labels in
   Saramsa's own output shape.

    python eval/run_eval.py --django-repo ../../Saramsa/backend [--datasets a,b] [--tag baseline]

Only the Azure OpenAI settings are read from the Django repo's .env; database,
Redis, broker, email, Stripe, Slack and telemetry are local or blank.
"""

from __future__ import annotations

import argparse
import difflib
import html
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean
from typing import Any, Dict, List, Optional, Tuple

import httpx
from dotenv import dotenv_values
from sqlalchemy import create_engine, text

EVAL = Path(__file__).resolve().parent
BACKEND = EVAL.parent
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "scripts" / "parity"))

SECRET_KEY = "eval-secret-key"
AI_KEYS = ("AZURE_ENDPOINT_URL", "AZURE_DEPLOYMENT_NAME", "AZURE_API_KEY", "AZURE_API_VERSION",
           "LLM_MAX_CONCURRENT_REQUESTS", "AZURE_OPENAI_EMBEDDING_DEPLOYMENT")
BLANK = ("JIRA_EMAIL", "JIRA_API_TOKEN", "JIRA_DOMAIN", "AZURE_DEVOPS_PAT", "LINEAR_API_KEY", "SLACK_WEBHOOK_URL",
         "AZURE_EMAIL_CONNECTION_STRING", "SLACK_CLIENT_ID", "SLACK_CLIENT_SECRET", "STRIPE_SECRET_KEY",
         "STRIPE_WEBHOOK_SECRET", "PII_LANGUAGE_KEY", "APPLICATIONINSIGHTS_CONNECTION_STRING", "BACKEND_BASE_URL")
SENTS = ("positive", "negative", "neutral")


# ============================================================ text matching

_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")
_SLACK = re.compile(r"<(?:https?://[^|>]+\|)?([^>]+)>")


def norm(s: str) -> str:
    s = html.unescape(_TAG.sub(" ", _SLACK.sub(r"\1", s or "")))
    return _WS.sub(" ", s).strip().lower()


class LabelIndex:
    def __init__(self, items: List[dict]):
        self.items = items
        self.by_norm: Dict[str, int] = {}
        for i, it in enumerate(items):
            self.by_norm.setdefault(norm(it["text"]), i)
        self.keys = list(self.by_norm)

    def match(self, extracted: str) -> Optional[int]:
        n = norm(extracted)
        if not n:
            return None
        if n in self.by_norm:
            return self.by_norm[n]
        # enriched comments ("[Rating: 1] text") / label contained in the unit
        best, best_len = None, 0
        for k, i in self.by_norm.items():
            if len(k) >= 12 and k in n and len(k) > best_len:
                best, best_len = i, len(k)
        if best is not None and best_len >= 0.5 * len(n):
            return best
        close = difflib.get_close_matches(n, self.keys, n=1, cutoff=0.82)
        if close:
            return self.by_norm[close[0]]
        if best is not None:
            return best
        return None


# ============================================================ stack

def start_stack(python: Path, cwd: Path, port: int, env: dict, logs: Path):
    api = subprocess.Popen([str(python), "-m", "uvicorn", "apis.main:create_app", "--factory", "--host", "127.0.0.1",
                            "--port", str(port)], cwd=cwd, env=env,
                           stdout=open(logs / "eval_api.log", "w"), stderr=subprocess.STDOUT)
    worker = subprocess.Popen([str(python), "-m", "celery", "-A", "apis", "worker", "--pool=solo", "-l", "info",
                               "-n", "eval@%h"], cwd=cwd, env=env,
                              stdout=open(logs / "eval_worker.log", "w"), stderr=subprocess.STDOUT)
    deadline = time.time() + 180
    while time.time() < deadline:
        try:
            httpx.get(f"http://127.0.0.1:{port}/", timeout=2)
            break
        except httpx.HTTPError:
            if api.poll() is not None:
                raise RuntimeError("API exited")
            time.sleep(1)
    while time.time() < deadline:
        if "ready." in (logs / "eval_worker.log").read_text(errors="ignore"):
            return [api, worker]
        if worker.poll() is not None:
            raise RuntimeError("worker exited")
        time.sleep(1)
    raise RuntimeError("stack did not start")


def reseed(pg: str) -> None:
    eng = create_engine(f"{pg}/postgres", isolation_level="AUTOCOMMIT")
    with eng.connect() as conn:
        conn.execute(text('DROP DATABASE IF EXISTS "eval_fastapi" WITH (FORCE)'))
        conn.execute(text('CREATE DATABASE "eval_fastapi" TEMPLATE "alembic_gen"'))
    eng.dispose()
    env = {**os.environ, "DEBUG": "True", "SARAMSA_TESTING": "True", "SECRET_KEY": SECRET_KEY,
           "PARITY_SECRET_KEY": SECRET_KEY, "DB_SSL_REQUIRE": "false", "PYTHONPATH": str(BACKEND),
           "DATABASE_URL": f"{pg}/eval_fastapi"}
    subprocess.run([str(BACKEND / ".venv" / "Scripts" / "python.exe"), "-W", "ignore",
                    str(BACKEND / "scripts" / "parity" / "seed.py"), f"{pg}/eval_fastapi"], check=True, env=env,
                   cwd=BACKEND)
    # the seeded org has a 50-analyses/month quota; evaluation runs need more
    eng = create_engine(f"{pg}/eval_fastapi")
    with eng.begin() as conn:
        conn.execute(text("""update billing_profiles set metadata = jsonb_build_object('quota_overrides',
                             jsonb_build_object('analysis_limit', 100000, 'work_item_gen_limit', 100000,
                                                'llm_token_limit', 1000000000))"""))
    eng.dispose()


def token() -> str:
    os.environ.update({"DEBUG": "True", "SARAMSA_TESTING": "True", "SECRET_KEY": SECRET_KEY,
                       "DB_SSL_REQUIRE": "false", "DATABASE_URL": "postgresql://unused@localhost/unused"})
    from apis.core.jwt_tokens import tokens_for_user
    from seed import USERS

    uid, email, profile = USERS["owner"]
    return tokens_for_user({"id": uid, "email": email, "profile": profile})["access"]


# ============================================================ run

def _fresh_token_hook(request: httpx.Request) -> None:
    """Mint a new access token for every request: tokens live 1 hour and a
    1000-comment dataset plus work-item generation can outlast one."""
    request.headers["Authorization"] = f"Bearer {token()}"


def run_dataset(base: str, tok: str, ds_dir: Path, labels: dict, db_url: str, dump_dir: Path) -> dict:
    h: Dict[str, str] = {}
    out: Dict[str, Any] = {"dataset": ds_dir.name}
    path = ds_dir / labels["input_file"]
    with httpx.Client(timeout=600, event_hooks={"request": [_fresh_token_hook]}) as c:
        r = c.post(f"{base}/api/integrations/projects/create/", headers=h,
                   json={"project_name": f"Eval {ds_dir.name} {int(time.time())}", "description": labels.get("domain", "")})
        r.raise_for_status()
        body = r.json()["data"]
        project_id = body.get("id") or (body.get("project") or {}).get("id")
        t0 = time.time()
        mime = {".csv": "text/csv", ".json": "application/json", ".txt": "text/plain", ".pdf": "application/pdf",
                ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}[path.suffix]
        r = c.post(f"{base}/api/insights/ingest/", headers=h, data={"project_id": project_id},
                   files={"file": (path.name, path.read_bytes(), mime)})
        out["ingest_status"] = r.status_code
        if r.status_code >= 300:
            out["error"] = f"ingest {r.status_code}: {r.text[:800]}"
            return out
        start = r.json().get("data") or {}
        task_id, analysis_id = start.get("task_id"), start.get("analysis_id")
        out.update(task_id=task_id, analysis_id=analysis_id, ingest_response={k: v for k, v in start.items()
                                                                            if k not in ("comments",)})
        status = None
        while time.time() - t0 < 3600:
            s = c.get(f"{base}/api/insights/task-status/{task_id}/", headers=h)
            data = (s.json().get("data") or s.json()) if s.status_code == 200 else {}
            status = data.get("status")
            if status in ("SUCCESS", "PARTIAL", "FAILED", "FAILURE") or data.get("ready"):
                break
            time.sleep(8)
        out["final_status"] = status
        out["duration_s"] = round(time.time() - t0, 1)
        eng = create_engine(db_url)
        with eng.connect() as conn:
            row = conn.execute(text("select payload, status, error from analysis where project_id = :p "
                                    "order by created_at desc limit 1"), {"p": project_id}).first()
        eng.dispose()
        payload = (row[0] if row else None) or {}
        out["db_status"], out["db_error"] = (row[1], row[2]) if row else (None, None)
        out["analysis"] = {k: payload.get(k) for k in ("analysisData", "failed_count", "partial", "insights",
                                                       "comments_count", "narration", "work_item_candidates")}
        dump = dump_dir / f"{analysis_id}.json"
        out["matches"] = json.loads(dump.read_text(encoding="utf-8")) if dump.exists() else None
        if payload.get("analysisData"):
            w0 = time.time()
            r = c.post(f"{base}/api/insights/user-story-creation/", headers=h, timeout=900, json={
                "analysis_data": {**payload["analysisData"], "narration": payload.get("narration"),
                                  "work_item_candidates": payload.get("work_item_candidates")},
                "comments": payload.get("original_comments") or payload.get("feedback") or [],
                "platform": "jira", "process_template": "Agile", "project_id": project_id})
            out["work_items_status"] = r.status_code
            out["work_items_duration_s"] = round(time.time() - w0, 1)
            try:
                out["work_items"] = find_work_items(r.json().get("data") or {})
            except ValueError:
                out["work_items"] = []
    return out


def find_work_items(obj: Any) -> List[dict]:
    if isinstance(obj, dict):
        for key in ("work_items", "user_stories", "items"):
            v = obj.get(key)
            if isinstance(v, list) and v and isinstance(v[0], dict) and "title" in v[0]:
                return v
        for v in obj.values():
            f = find_work_items(v)
            if f:
                return f
    elif isinstance(obj, list):
        for v in obj:
            f = find_work_items(v)
            if f:
                return f
    return []


# ============================================================ reference analysis (Claude)

def reference_analysis(labels: dict) -> dict:
    fb = [i for i in labels["items"] if i["is_feedback"]]
    per = defaultdict(Counter)
    for it in fb:
        for a in it["aspects"]:
            per[a["aspect"]][a["sentiment"]] += 1
    overall = Counter(it["overall"] for it in fb)
    n = len(fb)
    feats = []
    for a, cnt in sorted(per.items(), key=lambda kv: -sum(kv[1].values())):
        tot = sum(cnt.values())
        feats.append({"name": a, "comment_count": tot, "share_pct": round(tot / n * 100, 1),
                      "sentiment": {s: round(cnt[s] / tot * 100, 1) for s in SENTS}})
    pains = sorted(feats, key=lambda f: -f["sentiment"]["negative"] * f["comment_count"])
    return {"counts": {"total": n, **{s: overall[s] for s in (*SENTS, "mixed")}},
            "overall_pct": {s: round(overall[s] / n * 100, 1) for s in (*SENTS, "mixed")},
            "features": feats, "top_pain_points": [p["name"] for p in pains[:5]]}


# ============================================================ scoring

def _sent(x: Optional[str]) -> Optional[str]:
    if not x:
        return None
    x = str(x).lower()
    return "positive" if x.startswith("pos") else "negative" if x.startswith("neg") else "neutral" if x.startswith("neu") else x


_STOP = {"and", "the", "for", "with", "how", "what", "are", "from", "into", "that", "this", "when", "not", "add",
         "fix", "improve", "make", "reduce", "issues", "issue", "users", "user", "customer", "customers"}


def _topic_tokens(s: str) -> set:
    out = set()
    for w in re.findall(r"[a-z]+", (s or "").lower().replace("_", " ")):
        if len(w) < 3 or w in _STOP:
            continue
        out.add(w[:6])  # crude stemming: refund/refunds, notif/notifications
    return out


def macro_f1(pairs: List[Tuple[str, str]]) -> Optional[float]:
    if not pairs:
        return None
    f1s = []
    for c in SENTS:
        tp = sum(1 for g, p in pairs if g == c and p == c)
        fp = sum(1 for g, p in pairs if g != c and p == c)
        fn = sum(1 for g, p in pairs if g == c and p != c)
        if tp + fp + fn == 0:
            continue
        prec = tp / (tp + fp) if tp + fp else 0
        rec = tp / (tp + fn) if tp + fn else 0
        f1s.append(2 * prec * rec / (prec + rec) if prec + rec else 0)
    return round(mean(f1s), 3) if f1s else None


def score(run: dict, labels: dict) -> dict:
    s: Dict[str, Any] = {"dataset": run["dataset"], "final_status": run.get("final_status"),
                         "duration_s": run.get("duration_s"), "error": run.get("error") or run.get("db_error")}
    items = labels["items"]
    fb_idx = {i for i, it in enumerate(items) if it["is_feedback"]}
    n_fb = len(fb_idx)
    s["reference_feedback"] = n_fb
    ad = (run.get("analysis") or {}).get("analysisData")
    m = run.get("matches")
    if not ad or not m:
        s["ok"] = False
        return s
    s["ok"] = True
    idx = LabelIndex(items)
    rows = m["matches"]
    failed = m.get("failed_comments") or []
    s["processed_units"] = len(rows) + len(failed)
    s["failed_units"] = len(failed)
    matched: Dict[int, dict] = {}
    unmatched_units = 0
    noise_units = 0
    for r in rows:
        i = idx.match(r["text"])
        if i is None:
            unmatched_units += 1
            continue
        if i not in fb_idx:
            noise_units += 1
            continue
        matched.setdefault(i, r)
    s["extraction_recall"] = round(len(matched) / n_fb, 3)
    s["noise_units_processed"] = noise_units
    s["unrecognised_units"] = unmatched_units
    s["extraction_precision"] = round(len(matched) / max(1, len(rows)), 3)

    # ---- aspect mapping (system aspect -> reference aspect by majority vote)
    contingency = defaultdict(Counter)
    for i, r in matched.items():
        gold = [a["aspect"] for a in items[i]["aspects"]]
        for sa in r["aspects"]:
            for g in gold:
                contingency[sa][g] += 1
    mapping = {sa: cnt.most_common(1)[0][0] for sa, cnt in contingency.items() if cnt}
    tot = sum(sum(c.values()) for c in contingency.values())
    s["aspect_purity"] = round(sum(c.most_common(1)[0][1] for c in contingency.values()) / tot, 3) if tot else None
    gold_share = Counter(a["aspect"] for i in fb_idx for a in items[i]["aspects"])
    significant = [g for g, c in gold_share.items() if c / n_fb >= 0.02]
    covered = set(mapping.values())
    s["reference_aspects"] = len(gold_share)
    s["system_aspects"] = len(contingency)
    s["aspect_coverage"] = round(sum(1 for g in significant if g in covered) / len(significant), 3) if significant else None
    s["missed_aspects"] = sorted(g for g in significant if g not in covered)
    frag = Counter(mapping.values())
    s["fragmented_aspects"] = {g: n for g, n in frag.items() if n > 1}
    s["unmapped_comment_rate"] = round(sum(1 for r in matched.values() if not r["aspects"]) / max(1, len(matched)), 3)
    # per-comment aspect set F1 through the mapping
    f1s = []
    for i, r in matched.items():
        gold = {a["aspect"] for a in items[i]["aspects"]}
        pred = {mapping.get(sa) for sa in r["aspects"] if mapping.get(sa)}
        if not gold and not pred:
            continue
        tp = len(gold & pred)
        p = tp / len(pred) if pred else 0
        rc = tp / len(gold) if gold else 0
        f1s.append(2 * p * rc / (p + rc) if p + rc else 0)
    s["comment_aspect_f1"] = round(mean(f1s), 3) if f1s else None
    # Multi-label-fair versions of purity: is each system assignment (comment,
    # aspect) one of the comment's reference aspects (through the mapping), and
    # is each reference (comment, aspect) found?
    hit = tot_assign = found = tot_gold = 0
    for i, r in matched.items():
        gold = {a["aspect"] for a in items[i]["aspects"]}
        mapped = {mapping.get(sa) for sa in r["aspects"] if sa != "UNMAPPED"}
        for sa in r["aspects"]:
            if sa == "UNMAPPED":
                continue
            tot_assign += 1
            hit += int(mapping.get(sa) in gold)
        tot_gold += len(gold)
        found += len(gold & mapped)
    s["aspect_assignment_precision"] = round(hit / tot_assign, 3) if tot_assign else None
    s["aspect_assignment_recall"] = round(found / tot_gold, 3) if tot_gold else None

    # ---- sentiment
    pairs, mixed_pred = [], Counter()
    for i, r in matched.items():
        g = items[i]["overall"]
        p = _sent(r.get("sentiment"))
        if g == "mixed":
            mixed_pred[p] += 1
            continue
        pairs.append((g, p))
    s["comment_sentiment_accuracy"] = round(sum(g == p for g, p in pairs) / len(pairs), 3) if pairs else None
    s["comment_sentiment_macro_f1"] = macro_f1(pairs)
    s["mixed_predicted_as"] = dict(mixed_pred)
    confusion = Counter((g, p) for g, p in pairs if g != p)
    s["top_sentiment_confusions"] = {f"{g}->{p}": n for (g, p), n in confusion.most_common(4)}
    apairs = []
    for i, r in matched.items():
        gold = {a["aspect"]: a["sentiment"] for a in items[i]["aspects"]}
        for sa, sent in (r.get("aspect_sentiments") or {}).items():
            g = mapping.get(sa)
            if g in gold:
                apairs.append((gold[g], _sent(sent)))
    s["aspect_sentiment_accuracy"] = round(sum(g == p for g, p in apairs) / len(apairs), 3) if apairs else None

    # ---- aggregates vs reference
    ref = reference_analysis(labels)
    overall = ad.get("overall") or {}
    ref_pos = ref["overall_pct"]["positive"] + ref["overall_pct"]["mixed"] / 2
    ref_neg = ref["overall_pct"]["negative"] + ref["overall_pct"]["mixed"] / 2
    s["overall_pct_system"] = {k: round(overall.get(k, 0), 1) for k in SENTS}
    s["overall_pct_reference"] = ref["overall_pct"]
    s["overall_abs_error_pp"] = round(abs(overall.get("positive", 0) - ref_pos) + abs(overall.get("negative", 0) - ref_neg), 1)
    ref_feat = {f["name"]: f for f in ref["features"]}
    errs = []
    # Dashboard feature names may differ from per-comment labels in case only.
    mapping_ci = {k.lower(): v for k, v in mapping.items()}
    for f in ad.get("features") or []:
        g = mapping.get(f.get("name")) or mapping_ci.get(str(f.get("name") or "").lower())
        if g in ref_feat:
            errs.append(abs((f.get("sentiment") or {}).get("negative", 0) - ref_feat[g]["sentiment"]["negative"]))
    s["feature_negative_pct_mae"] = round(mean(errs), 1) if errs else None
    s["counted_total"] = (ad.get("counts") or {}).get("total")
    feats = ad.get("features") or []
    s["features"] = len(feats)
    s["features_complete"] = sum(1 for f in feats if f.get("keywords") and (f.get("description") or "").strip()
                                 and any((f.get("sample_comments") or {}).get(b) for b in SENTS))

    # ---- work items
    wis = run.get("work_items") or []
    s["work_items"] = len(wis)
    s["work_items_status"] = run.get("work_items_status")
    if wis:
        def has(w, *ks):
            return any(str(w.get(k) or "").strip() for k in ks)
        s["wi_complete_pct"] = round(mean(all([has(w, "title"), has(w, "description"),
                                                has(w, "acceptance_criteria", "acceptancecriteria"),
                                                has(w, "priority")]) for w in wis) * 100)
        titles = [norm(w.get("title") or "") for w in wis]
        dups = sum(1 for a in range(len(titles)) for b in range(a + 1, len(titles))
                   if difflib.SequenceMatcher(None, titles[a], titles[b]).ratio() > 0.85)
        s["wi_near_duplicates"] = dups
        # Work items carry their own theme names (the V2 generator clusters
        # independently), so map each one to the reference taxonomy by topic:
        # token overlap of feature_area + title with each reference aspect's
        # name and description.
        ref_tokens = {t["aspect"]: _topic_tokens(t["aspect"]) | _topic_tokens(t.get("description", ""))
                      for t in labels["taxonomy"]}
        targets = []
        for w in wis:
            wt = _topic_tokens(f"{w.get('feature_area') or ''} {w.get('aspect_key') or ''} {w.get('title') or ''}")
            best, best_score = None, 0.0
            for name, rt in ref_tokens.items():
                sc = len(wt & rt) / (len(rt) ** 0.5) if rt else 0
                if sc > best_score:
                    best, best_score = name, sc
            targets.append(best if best_score >= 0.5 else None)
        feature_names = [f.get("name") or "" for f in feats]
        s["wi_theme_matches_dashboard_pct"] = round(mean(
            1 if difflib.get_close_matches((w.get("feature_area") or "").lower(), [n.lower() for n in feature_names], n=1, cutoff=0.6) else 0
            for w in wis) * 100)
        top_pains = ref["top_pain_points"][:3]
        s["wi_top3_pain_recall"] = round(sum(1 for p in top_pains if p in targets) / len(top_pains), 3) if top_pains else None
        s["wi_targets_known_aspect_pct"] = round(sum(1 for t in targets if t) / len(targets) * 100)
        s["reference_top_pains"] = top_pains
    s["aspect_mapping"] = mapping
    return s


SCORECARD = [
    ("extraction_recall", "Extraction recall", True),
    ("noise_units_processed", "Noise lines analysed", False),
    ("aspect_purity", "Aspect purity", True),
    ("aspect_assignment_precision", "Aspect assignment precision", True),
    ("aspect_assignment_recall", "Aspect assignment recall", True),
    ("aspect_coverage", "Aspect coverage", True),
    ("comment_aspect_f1", "Comment aspect F1", True),
    ("comment_sentiment_accuracy", "Comment sentiment acc.", True),
    ("comment_sentiment_macro_f1", "Comment sentiment macro-F1", True),
    ("aspect_sentiment_accuracy", "Aspect sentiment acc.", True),
    ("overall_abs_error_pp", "Overall % error (pp)", False),
    ("feature_negative_pct_mae", "Feature neg% MAE (pp)", False),
    ("wi_top3_pain_recall", "Work items cover top-3 pains", True),
    ("wi_complete_pct", "Work items complete %", True),
    ("wi_theme_matches_dashboard_pct", "WI theme = dashboard feature %", True),
    ("wi_near_duplicates", "Work item near-duplicates", False),
    ("failed_units", "Failed comments", False),
    ("duration_s", "Duration (s)", False),
]


def markdown(scores: List[dict], tag: str) -> str:
    names = [s["dataset"] for s in scores]
    lines = [f"# Saramsa output quality — {tag}", "", "| Metric | " + " | ".join(names) + " |",
             "|---|" + "---|" * len(names)]
    for key, label, _ in SCORECARD:
        lines.append(f"| {label} | " + " | ".join(str(s.get(key, "—")) for s in scores) + " |")
    lines += ["", "## Notes per dataset", ""]
    for s in scores:
        lines.append(f"**{s['dataset']}** — status {s.get('final_status')}, units {s.get('processed_units')}/"
                     f"{s.get('reference_feedback')}, system aspects {s.get('system_aspects')} vs reference "
                     f"{s.get('reference_aspects')}; missed {s.get('missed_aspects')}; fragmented "
                     f"{s.get('fragmented_aspects')}; confusions {s.get('top_sentiment_confusions')}; mixed→"
                     f"{s.get('mixed_predicted_as')}; error {s.get('error')}")
    return "\n".join(lines)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--django-repo", required=True, help="only used to read Azure OpenAI settings from its .env")
    ap.add_argument("--pg", default="postgresql://saramsa:saramsa@localhost:55432")
    ap.add_argument("--redis", default="redis://localhost:56379")
    ap.add_argument("--datasets", default="")
    ap.add_argument("--tag", default="run")
    args = ap.parse_args()

    secrets = dotenv_values(Path(args.django_repo).resolve() / ".env")
    ai = {k: secrets[k] for k in AI_KEYS if secrets.get(k)}
    out_dir = EVAL / "results" / args.tag
    dump_dir = out_dir / "matches"
    out_dir.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "DEBUG": "True", "SARAMSA_TESTING": "True", "SECRET_KEY": SECRET_KEY,
           "ALLOWED_HOSTS": "127.0.0.1,localhost", "DB_SSL_REQUIRE": "false", "ALLOW_IN_MEMORY_CACHE": "true",
           "DATABASE_URL": f"{args.pg}/eval_fastapi", "REDIS_URL": f"{args.redis}/12",
           "CELERY_BROKER_URL": f"{args.redis}/13", "CELERY_RESULT_BACKEND": f"{args.redis}/14",
           "THROTTLE_RATE_USER": "100000/minute", "THROTTLE_RATE_UPLOAD": "100000/minute",
           "THROTTLE_RATE_ANALYSIS": "100000/minute", "THROTTLE_RATE_WORK_ITEMS": "100000/minute",
           "OTEL_SDK_DISABLED": "true", "WORKITEMS_V2_ENABLED": "true", "PYTHONIOENCODING": "utf-8",
           "SARAMSA_EVAL_DUMP_DIR": str(dump_dir), "LLM_ASPECT_CONCURRENCY": "6",
           "EXTRACT_CONCURRENCY": "4", "V2_ASSIGN_CONCURRENCY": "3", **ai}
    for k in BLANK:
        env[k] = ""

    datasets = sorted(p for p in (EVAL / "datasets").iterdir() if (p / "labels.json").exists())
    if args.datasets:
        wanted = set(args.datasets.split(","))
        datasets = [d for d in datasets if d.name in wanted]
    reseed(args.pg)
    logs = BACKEND / "logs"
    logs.mkdir(exist_ok=True)
    procs = start_stack(BACKEND / ".venv" / "Scripts" / "python.exe", BACKEND, 18120, env, logs)
    scores = []
    try:
        tok = token()
        for ds in datasets:
            labels = json.loads((ds / "labels.json").read_text(encoding="utf-8"))
            print(f"-> {ds.name} ({sum(i['is_feedback'] for i in labels['items'])} feedback items)", flush=True)
            raw = run_dataset("http://127.0.0.1:18120", tok, ds, labels, f"{args.pg}/eval_fastapi", dump_dir)
            (out_dir / f"{ds.name}.raw.json").write_text(json.dumps(raw, indent=1, default=str), encoding="utf-8")
            (out_dir / f"{ds.name}.reference.json").write_text(json.dumps(reference_analysis(labels), indent=1),
                                                                encoding="utf-8")
            sc = score(raw, labels)
            scores.append(sc)
            (out_dir / "scores.json").write_text(json.dumps(scores, indent=1, default=str), encoding="utf-8")
            print("   ", json.dumps({k: sc.get(k) for k, _, _ in SCORECARD}), flush=True)
    finally:
        for p in procs:
            p.terminate()
            try:
                p.wait(15)
            except subprocess.TimeoutExpired:
                p.kill()
    (out_dir / "report.md").write_text(markdown(scores, args.tag), encoding="utf-8")
    print(markdown(scores, args.tag))
    return 0


if __name__ == "__main__":
    sys.exit(main())
