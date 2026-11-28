"""Production AI telemetry, read-only: what the LLM calls cost and how the classifier behaves.

    python eval/usage_report.py --db postgresql://... [--since 2026-11-01] [--project <uuid>] [--runs 20] [--json out.json]

Per task (``llm_usage.task_type``: analysis_classification, narration, feature discovery,
work-item generation...): calls, failed calls and failure rate, tokens (input / output /
reasoning / cached), cost, latency (mean, p95) and the models used.

Per analysis run (newest first): status, items, failed items, the share the classifier said is
not feedback and the share of feedback mapped to no feature. A jump in either after a prompt or
model change is the first sign of a quality regression in production.

Everything runs in a READ ONLY transaction. ``--db`` defaults to DATABASE_URL.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection

TASK_SQL = """
select task_type,
       count(*)                                             as calls,
       sum(case when success then 0 else 1 end)             as failed,
       coalesce(sum(input_tokens), 0)                       as input_tokens,
       coalesce(sum(output_tokens), 0)                      as output_tokens,
       coalesce(sum(reasoning_tokens), 0)                   as reasoning_tokens,
       coalesce(sum(cached_input_tokens), 0)                as cached_input_tokens,
       coalesce(sum(total_cost), 0)                         as cost,
       avg(latency_ms)                                      as latency_mean_ms,
       percentile_cont(0.95) within group (order by latency_ms) as latency_p95_ms,
       sum(case when priced then 0 else 1 end)              as unpriced,
       string_agg(distinct model, ',')                      as models
from llm_usage
where (cast(:since as timestamptz) is null or created_at >= cast(:since as timestamptz))
  and (cast(:project as uuid) is null or project_id = cast(:project as uuid))
group by task_type
order by cost desc, calls desc
"""

RUN_SQL = """
select r.id, r.project_id, r.display_number, r.status, r.items_total, r.items_failed, r.created_at,
       count(e.id)                                                    as extractions,
       count(e.id) filter (where not e.is_feedback)                   as not_feedback,
       count(e.id) filter (where e.is_feedback and jsonb_array_length(e.feature_keys) = 0) as unmapped
from analysis_runs r
left join comment_extractions e on e.run_id = r.id
where (cast(:since as timestamptz) is null or r.created_at >= cast(:since as timestamptz))
  and (cast(:project as uuid) is null or r.project_id = cast(:project as uuid))
group by r.id
order by r.created_at desc
limit :limit
"""


def _num(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, int):
        return v
    try:
        return round(float(v), 6)
    except (TypeError, ValueError):
        return v


def per_task(conn: Connection, *, since: str | None = None, project: str | None = None) -> list[dict]:
    rows = conn.execute(text(TASK_SQL), {"since": since, "project": project}).mappings().all()
    out = []
    for r in rows:
        row = {k: _num(v) if k not in ("task_type", "models") else v for k, v in r.items()}
        row["failure_rate"] = round(row["failed"] / row["calls"], 4) if row["calls"] else None
        out.append(row)
    return out


def per_run(conn: Connection, *, since: str | None = None, project: str | None = None, limit: int = 20) -> list[dict]:
    rows = conn.execute(text(RUN_SQL), {"since": since, "project": project, "limit": limit}).mappings().all()
    out = []
    for r in rows:
        feedback = r["extractions"] - r["not_feedback"]
        out.append({
            "run_id": str(r["id"]), "project_id": str(r["project_id"]), "number": r["display_number"],
            "status": r["status"], "created_at": r["created_at"].isoformat() if r["created_at"] else None,
            "items_total": r["items_total"], "items_failed": r["items_failed"], "extractions": r["extractions"],
            "not_feedback_share": round(r["not_feedback"] / r["extractions"], 4) if r["extractions"] else None,
            "unmapped_share": round(r["unmapped"] / feedback, 4) if feedback else None,
        })
    return out


def report(conn: Connection, **kw) -> dict:
    """Both tables, inside a READ ONLY transaction (PostgreSQL refuses any write in it)."""
    limit = kw.pop("limit", 20)
    with conn.begin():
        conn.execute(text("SET TRANSACTION READ ONLY"))
        return {"tasks": per_task(conn, **kw), "runs": per_run(conn, limit=limit, **kw)}


def _table(rows: list[dict], cols: list[str]) -> str:
    if not rows:
        return "(none)"
    cells = [cols] + [["" if r.get(c) is None else str(r.get(c)) for c in cols] for r in rows]
    widths = [max(len(row[i]) for row in cells) for i in range(len(cols))]
    fmt = "  ".join(f"{{:<{w}}}" for w in widths)
    return "\n".join([fmt.format(*cells[0]), fmt.format(*("-" * w for w in widths))] + [fmt.format(*c) for c in cells[1:]])


def render(data: dict) -> str:
    return "\n".join([
        "LLM calls per task",
        _table(data["tasks"], ["task_type", "calls", "failed", "failure_rate", "input_tokens", "output_tokens",
                               "reasoning_tokens", "cost", "latency_mean_ms", "latency_p95_ms", "models"]),
        "",
        "Analysis runs",
        _table(data["runs"], ["number", "status", "items_total", "items_failed", "not_feedback_share",
                              "unmapped_share", "created_at", "run_id"]),
    ])


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--db", default=os.environ.get("DATABASE_URL"), help="database URL (default: DATABASE_URL)")
    ap.add_argument("--since", type=datetime.fromisoformat, help="only calls / runs from this date")
    ap.add_argument("--project", help="only this project id")
    ap.add_argument("--runs", type=int, default=20, help="how many recent runs to list")
    ap.add_argument("--json", help="also write the report as JSON to this file")
    args = ap.parse_args(argv)
    if not args.db:
        ap.error("--db or DATABASE_URL is required")
    engine = create_engine(args.db)
    try:
        with engine.connect() as conn:
            data = report(conn, since=args.since.isoformat() if args.since else None, project=args.project,
                          limit=args.runs)
    finally:
        engine.dispose()
    print(render(data))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1, default=str)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
