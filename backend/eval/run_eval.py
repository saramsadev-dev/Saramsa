"""End-to-end output-quality benchmark of the analysis pipeline, against a running API.

For every dataset in eval/datasets/<name>/ (an input file plus reference labels; see
DATASET_SPEC.md) this runs the real product flow over HTTP:

1. creates a project and uploads the file (POST .../feedback-uploads),
2. starts an analysis run and waits for it (POST .../analysis-runs),
3. reads the per-comment extractions and the run's results,
4. generates work items (POST .../user-stories),
5. scores everything against the labels (eval/scoring.py) and writes
   eval/results/<tag>/{scores.json, report.md, <dataset>.raw.json}.

Start the API first (JOB_RUNNER=inline runs each job inside its request), with the model
you want to measure, then:

    python eval/run_eval.py --tag gpt41mini --base http://127.0.0.1:8002 \
        --email owner@example.com --password ... [--datasets hotel_json_strings,nps_txt] \
        [--db postgresql://user:pass@localhost:5432/saramsa]   # adds token usage per dataset

``--repeat N`` runs every dataset N times (results/<tag>/rep1..repN/) and writes the mean scores
to results/<tag>/scores.json plus the spread to variance.json / variance.md. Gate the mean with
``python eval/gate.py check results/<tag>/scores.json``; a repeated run of the *reference* code
can become the baseline with its spread as bands:
``python eval/gate.py build --run results/<tag> --variance results/<tag>/variance.json``.

The scores use the same scorer as the earlier Django/FastAPI benchmark, so results from
different backends and models are directly comparable.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

import httpx

EVAL = Path(__file__).resolve().parent
sys.path.insert(0, str(EVAL))
import scoring  # noqa: E402

MIME = {
    ".csv": "text/csv", ".json": "application/json", ".txt": "text/plain", ".pdf": "application/pdf",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
RUN_DONE = ("completed", "partial", "failed", "cancelled")
STORY_DONE = ("completed", "failed")
TIMEOUT_S = 3600
#: ``--cleanup``: delete each dataset's project once it is scored (runs against a shared environment).
CLEANUP = False


class Api:
    """A logged-in client that re-authenticates when the access token expires."""

    def __init__(self, base: str, email: str, password: str):
        self.base, self.email, self.password = base.rstrip("/"), email, password
        self.http = httpx.Client(base_url=self.base, timeout=900)
        self._login()
        workspaces = self.get("/api/v1/workspaces")["items"]
        self.http.headers["X-Workspace-Id"] = workspaces[0]["id"]

    def _login(self) -> None:
        r = self.http.post("/api/v1/auth/login", json={"email": self.email, "password": self.password})
        r.raise_for_status()
        self.http.headers["Authorization"] = f"Bearer {r.json()['accessToken']}"

    def call(self, method: str, url: str, **kw) -> httpx.Response:
        r = self.http.request(method, url, **kw)
        if r.status_code == 401:
            self._login()
            r = self.http.request(method, url, **kw)
        return r

    def get(self, url: str, **kw) -> Any:
        r = self.call("GET", url, **kw)
        r.raise_for_status()
        return r.json()

    def pages(self, url: str, page: int) -> list[dict]:
        out: list[dict] = []
        while True:
            body = self.get(url, params={"limit": page, "offset": len(out)})
            out += body["items"]
            if len(out) >= body["total"] or not body["items"]:
                return out


def wait(api: Api, url: str, done: tuple[str, ...], t0: float) -> dict:
    while True:
        body = api.get(url)
        if body.get("status") in done or time.time() - t0 > TIMEOUT_S:
            return body
        time.sleep(3)


def to_scorer_shape(dataset: str, run: dict, extractions: list[dict], items: list[dict]) -> dict:
    """Map the v1 API's run, extractions and work items onto the scorer's input. Extractions the
    classifier flagged not feedback are left out of ``matches``, as the run's results leave them
    out: the scorer counts noise lines processed (and feedback recall) from ``matches``."""
    results = run.get("results") or {}
    features = results.get("features") or []
    name_by_key = {f["key"]: f["name"] for f in features}
    analysis = {
        "overall": results.get("overall") or {},
        "counts": {"total": (results.get("totals") or {}).get("items"), **(results.get("totals") or {})},
        "features": [{
            "name": f["name"], "sentiment": f.get("sentiment") or {}, "keywords": f.get("keywords") or [],
            "description": f.get("description") or "", "sample_comments": f.get("sampleComments") or {},
            "comment_count": f.get("commentCount"),
        } for f in features],
    }
    # The pipeline labels opinion-free comments (questions, plain facts) "none"; the reference
    # labels call those neutral, and the dashboard counts them as neutral too.
    def sentiment(s: str | None) -> str | None:
        return "neutral" if s == "none" else s

    matches = [{
        "text": e["text"],
        "aspects": [f["name"] for f in e.get("features") or []],
        "sentiment": sentiment(e.get("sentiment")),
        "aspect_sentiments": {f["name"]: sentiment(f.get("sentiment")) for f in e.get("features") or []},
    } for e in extractions if e.get("isFeedback", True)]  # dropped like the dashboard drops them
    failed = int((run.get("progress") or {}).get("itemsFailed") or 0)
    work_items = [{
        "title": w.get("title"), "description": w.get("description"),
        "acceptance_criteria": w.get("acceptanceCriteria"), "priority": w.get("priority"),
        "feature_area": name_by_key.get(w.get("featureKey"), w.get("featureKey")),
        "aspect_key": w.get("featureKey"),
    } for w in items]
    return {
        "dataset": dataset,
        "final_status": run.get("status"),
        "error": run.get("error"),
        "analysis": {"analysisData": analysis if results else None},
        "matches": {"matches": matches, "failed_comments": [{}] * failed} if results else None,
        "work_items": work_items,
    }


def llm_usage(db_url: str, project_id: str) -> dict:
    from sqlalchemy import create_engine, text

    eng = create_engine(db_url)
    with eng.connect() as conn:
        rows = conn.execute(text(
            "select task_type, model, count(*) as calls, sum(input_tokens) as inp, sum(output_tokens) as outp, "
            "sum(reasoning_tokens) as reas, sum(cached_input_tokens) as cached, sum(total_cost) as cost, "
            "sum(case when success then 0 else 1 end) as failed, sum(coalesce(latency_ms, 0)) as lat "
            "from llm_usage where project_id = :p group by task_type, model"), {"p": project_id}).mappings().all()
    eng.dispose()
    by_task = {r["task_type"]: {k: (float(v) if k == "cost" else int(v or 0)) for k, v in r.items()
                                if k not in ("task_type", "model")} for r in rows}
    total = defaultdict(float)
    for t in by_task.values():
        for k, v in t.items():
            total[k] += v
    return {"models": sorted({r["model"] for r in rows}), "by_task": by_task, **{f"llm_{k}": v for k, v in total.items()}}


def run_dataset(api: Api, ds_dir: Path, labels: dict, db: str | None) -> dict:
    out: dict[str, Any] = {"dataset": ds_dir.name}
    path = ds_dir / labels["input_file"]
    t0 = time.time()
    r = api.call("POST", "/api/v1/projects", json={"name": f"Eval {ds_dir.name} {int(t0)}",
                                                    "description": labels.get("domain", "")})
    r.raise_for_status()
    pid = r.json()["id"]
    out["project_id"] = pid
    r = api.call("POST", f"/api/v1/projects/{pid}/feedback-uploads",
                 files={"file": (path.name, path.read_bytes(), MIME[path.suffix])})
    if r.status_code >= 300:
        out["error"] = f"upload {r.status_code}: {r.text[:600]}"
        return out
    dataset = r.json()
    out["items_ingested"] = dataset.get("itemCount")
    r = api.call("POST", f"/api/v1/projects/{pid}/analysis-runs", json={"datasetId": dataset["id"]})
    if r.status_code >= 300:
        out["error"] = f"start run {r.status_code}: {r.text[:600]}"
        return out
    run = wait(api, f"/api/v1/projects/{pid}/analysis-runs/{r.json()['id']}", RUN_DONE, t0)
    out["duration_s"] = round(time.time() - t0, 1)
    extractions = api.pages(f"/api/v1/projects/{pid}/analysis-runs/{run['id']}/extractions", 500) \
        if run.get("status") in ("completed", "partial") else []
    items: list[dict] = []
    if run.get("status") in ("completed", "partial"):
        w0 = time.time()
        # A finished run queues its own user stories (generateUserStories defaults to true); a
        # second POST would be refused with 409. Ask only when the run did not queue them.
        generation = run.get("userStoryGeneration") or {}
        story_id = generation.get("userStoryId") if generation.get("status") == "queued" else None
        if story_id is None:
            r = api.call("POST", f"/api/v1/projects/{pid}/user-stories", json={"analysisRunId": run["id"]})
            out["work_items_status"] = r.status_code
            story_id = r.json()["id"] if r.status_code < 300 else None
        if story_id:
            story = wait(api, f"/api/v1/projects/{pid}/user-stories/{story_id}", STORY_DONE, w0)
            out["work_items_status"] = story.get("status")
            items = api.pages(f"/api/v1/projects/{pid}/work-items", 50)
        out["work_items_duration_s"] = round(time.time() - w0, 1)
    out.update(to_scorer_shape(ds_dir.name, run, extractions, items) | {"duration_s": out["duration_s"]})
    out["run"] = run
    if db:
        out["llm_usage"] = llm_usage(db, pid)
    return out


def cost_per_1k(s: dict) -> float | None:
    """LLM cost per 1,000 processed comments, when the run's usage was read from the database."""
    cost = (s.get("llm_usage") or {}).get("llm_cost")
    units = s.get("processed_units") or s.get("reference_feedback")
    return round(float(cost) / units * 1000, 4) if cost is not None and units else None


def run_round(api: Api, out_dir: Path, wanted: set[str] | None, db: str | None, tag: str) -> list[dict]:
    """One pass over the datasets: raw output, reference and scores written to ``out_dir``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    scores = []
    for ds_dir in sorted(p for p in (EVAL / "datasets").iterdir() if (p / "labels.json").exists()):
        if wanted and ds_dir.name not in wanted:
            continue
        labels = json.loads((ds_dir / "labels.json").read_text(encoding="utf-8"))
        print(f"-> {ds_dir.name} ({sum(1 for i in labels['items'] if i['is_feedback'])} feedback items)", flush=True)
        try:
            raw = run_dataset(api, ds_dir, labels, db)
        except Exception as exc:  # one broken dataset must not stop the round
            raw = {"dataset": ds_dir.name, "error": f"{type(exc).__name__}: {exc}"}
        if CLEANUP and raw.get("project_id"):
            api.call("DELETE", f"/api/v1/projects/{raw['project_id']}")
        (out_dir / f"{ds_dir.name}.raw.json").write_text(json.dumps(raw, indent=1, default=str), encoding="utf-8")
        (out_dir / f"{ds_dir.name}.reference.json").write_text(
            json.dumps(scoring.reference_analysis(labels), indent=1), encoding="utf-8")
        s = scoring.score(raw, labels)
        s["llm_usage"] = raw.get("llm_usage")
        s["llm_cost_per_1k_comments"] = cost_per_1k(s)
        scores.append(s)
        print("   ", json.dumps({k: s.get(k) for k, *_ in scoring.SCORECARD}), flush=True)
        (out_dir / "scores.json").write_text(json.dumps(scores, indent=1), encoding="utf-8")
    (out_dir / "report.md").write_text(scoring.markdown(scores, tag), encoding="utf-8")
    return scores


#: Metrics summarised across repeats (every numeric scorecard metric).
VARIANCE_METRICS = [k for k, *_ in scoring.SCORECARD]
#: A repeat's status, worst first: the aggregate keeps the worst one seen.
_STATUS_ORDER = [None, "failed", "cancelled", "partial", "completed"]


def aggregate_repeats(rounds: list[list[dict]]) -> tuple[list[dict], dict]:
    """Mean scores per dataset (``scores.json`` shape, so ``gate.py`` reads it directly) and the
    spread per metric: ``{"datasets": {name: {"n", "metrics": {m: {mean, sd, min, max, values}}}}}``.
    Pure function (no I/O)."""
    by_ds: dict[str, list[dict]] = defaultdict(list)
    for scores in rounds:
        for s in scores:
            by_ds[s["dataset"]].append(s)
    means, variance = [], {"repeats": len(rounds), "datasets": {}}
    for name, runs in by_ds.items():
        agg = dict(runs[0])
        statuses = [r.get("final_status") for r in runs]
        agg["final_status"] = min(statuses, key=lambda st: _STATUS_ORDER.index(st) if st in _STATUS_ORDER else 0)
        agg["ok"] = all(r.get("ok") for r in runs)
        metrics = {}
        for m in VARIANCE_METRICS:
            vals = [r[m] for r in runs if isinstance(r.get(m), (int, float)) and not isinstance(r.get(m), bool)]
            if not vals:
                continue
            mu = sum(vals) / len(vals)
            sd = (sum((v - mu) ** 2 for v in vals) / (len(vals) - 1)) ** 0.5 if len(vals) > 1 else 0.0
            metrics[m] = {"mean": round(mu, 4), "sd": round(sd, 4), "min": min(vals), "max": max(vals),
                          "values": vals}
            agg[m] = round(mu, 4)
        agg["repeats"] = len(runs)
        means.append(agg)
        variance["datasets"][name] = {"n": len(runs), "metrics": metrics}
    return means, variance


def variance_markdown(variance: dict, tag: str) -> str:
    names = list(variance["datasets"])
    lines = [f"# Variance over {variance['repeats']} repeats - {tag}", "",
             "Cells: mean ± sd [min-max].", "", "| Metric | " + " | ".join(names) + " |",
             "|---|" + "---|" * len(names)]
    for key, label, _ in scoring.SCORECARD:
        cells = []
        for n in names:
            m = variance["datasets"][n]["metrics"].get(key)
            cells.append(f"{m['mean']} ± {m['sd']} [{m['min']}-{m['max']}]" if m else "-")
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--tag", required=True)
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--email", required=True)
    ap.add_argument("--password", required=True)
    ap.add_argument("--datasets", help="comma-separated subset")
    ap.add_argument("--db", help="database URL, to report LLM token usage and cost per dataset")
    ap.add_argument("--repeat", type=int, default=1,
                    help="run every dataset N times (results/<tag>/rep<i>/) and write the mean scores "
                         "plus variance.json / variance.md (mean ± spread) to results/<tag>/")
    ap.add_argument("--cleanup", action="store_true",
                    help="delete each dataset's project after scoring it (e.g. against staging)")
    ap.add_argument("--temp-workspace", action="store_true",
                    help="run in a new workspace (fresh monthly quotas) and delete it at the end")
    args = ap.parse_args()
    global CLEANUP
    CLEANUP = args.cleanup

    out_dir = EVAL / "results" / args.tag
    wanted = set(args.datasets.split(",")) if args.datasets else None
    api = Api(args.base, args.email, args.password)
    temp_workspace = None
    if args.temp_workspace:
        r = api.call("POST", "/api/v1/workspaces", json={"name": f"Eval {args.tag} {int(time.time())}",
                                                          "description": "Temporary benchmark workspace"})
        r.raise_for_status()
        temp_workspace = r.json()["id"]
        api.http.headers["X-Workspace-Id"] = temp_workspace
        print(f"temporary workspace {temp_workspace}", flush=True)
    try:
        return _benchmark(api, args, out_dir, wanted)
    finally:
        if temp_workspace:
            api.call("DELETE", f"/api/v1/workspaces/{temp_workspace}")


def _benchmark(api: Api, args: argparse.Namespace, out_dir: Path, wanted: set[str] | None) -> int:
    if args.repeat <= 1:
        run_round(api, out_dir, wanted, args.db, args.tag)
        print(f"wrote {out_dir}")
        return 0
    rounds = []
    for i in range(1, args.repeat + 1):
        print(f"== repeat {i}/{args.repeat}", flush=True)
        rounds.append(run_round(api, out_dir / f"rep{i}", wanted, args.db, f"{args.tag} rep{i}"))
    means, variance = aggregate_repeats(rounds)
    (out_dir / "scores.json").write_text(json.dumps(means, indent=1), encoding="utf-8")
    (out_dir / "variance.json").write_text(json.dumps(variance, indent=1), encoding="utf-8")
    (out_dir / "variance.md").write_text(variance_markdown(variance, args.tag), encoding="utf-8")
    (out_dir / "report.md").write_text(scoring.markdown(means, f"{args.tag} (mean of {args.repeat})"),
                                       encoding="utf-8")
    print(f"wrote {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
