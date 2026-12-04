"""Replay the draft consolidation and reach-based priority on an exported generation, offline.

Usage (from backend/):
    venv/Scripts/python.exe scripts/condense_replay.py path/to/drafts.json [--top 25]

The export is ``{"totals": {...}, "features": [...], "work_items": [...]}`` with the saved work-item
columns (title, description, acceptance_criteria, type, priority, severity, category, feature_key,
evidence, priority_breakdown). No database and no model calls:

- the candidate groups are found by the production code (``condense.candidate_groups``);
- MODEL CONFIRMATION IS REPLACED BY A DETERMINISTIC DECISION (``condense.strict_decision``): only the
  parts of each candidate group that are clear duplicates under the stricter ``STRICT``
  thresholds merge. In production the model confirms the candidate groups instead (bounded by
  ``WORK_ITEM_CONDENSE_MAX_CALLS``), so it may merge more or fewer;
- priority is recomputed by the production code (``guardrails.validate_and_merge`` with the
  default ``PriorityPolicy``) over the generation's feedback comments.

Prints, before and after: the draft count, the priority distribution, the top drafts with their
customer counts, and the near-duplicate pairs (candidate similarity) left among the top drafts.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import uuid
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# Importing the work-items slice reads the settings; nothing here connects to a database.
os.environ.setdefault("DATABASE_URL", "postgresql://offline:offline@localhost:1/offline")

from app.features.work_items.generation import condense  # noqa: E402
from app.features.work_items.generation.guardrails import validate_and_merge  # noqa: E402
from app.features.work_items.generation.schemas import UNMAPPED_KEY, EvidenceRecord, ProposedItem  # noqa: E402

#: Saved tracker types back to the analyst's kinds.
_KIND = {"bug": "bug", "story": "improvement", "feature": "feature_request", "task": "strength"}
_ORDER = ["critical", "high", "medium", "low"]


def load(path: Path) -> tuple[list[ProposedItem], dict[str, EvidenceRecord], dict, list[dict]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    records: dict[str, EvidenceRecord] = {}
    items = []
    for row in data["work_items"]:
        refs = []
        for e in row.get("evidence") or []:
            # Each folded-in copy is a customer too: it gets its own record with the quote's text.
            for fid in [e["feedback_item_id"], *(e.get("duplicate_ids") or [])]:
                records.setdefault(fid, EvidenceRecord(
                    ref=fid, feedback_item_id=uuid.UUID(fid), text=e.get("quote") or "",
                    metadata={k: str(v) for k, v in (e.get("attributes") or {}).items()}, author=e.get("author"),
                ))
                refs.append(fid)
        items.append(ProposedItem(
            title=row["title"], type=_KIND.get(row["type"], "improvement"), category=row["category"],
            severity=row["severity"], evidence_refs=list(dict.fromkeys(refs)), description=row["description"] or "",
            acceptance_criteria=row["acceptance_criteria"] or "", business_value=row.get("business_value") or "",
            theme=row.get("feature_key") or UNMAPPED_KEY,
        ))
    return items, records, data.get("totals") or {}, data["work_items"]


def _customers(evidence: list[dict]) -> int:
    return len({i for e in evidence for i in [e["feedback_item_id"], *(e.get("duplicate_ids") or [])]})


def _distribution(priorities: list[str]) -> str:
    counts = Counter(priorities)
    total = len(priorities) or 1
    return " / ".join(f"{p} {counts.get(p, 0)} ({counts.get(p, 0) / total:.0%})" for p in _ORDER)


def _near_duplicates(rows: list[tuple[str, str, str]], records: dict[str, EvidenceRecord], refs: list[list[str]]) -> list[str]:
    """Pairs among ``rows`` (title, feature, description) the candidate thresholds call similar."""
    items = [ProposedItem(title=t, type="bug", category="other", severity="moderate", evidence_refs=r,
                          description=d, acceptance_criteria="", business_value="", theme=f)
             for (t, f, d), r in zip(rows, refs)]
    signals = condense._Signals(items, records)
    found = []
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            s = signals.pair(i, j)
            if condense.is_similar(s, items[i].theme == items[j].theme):
                found.append(f"  #{i + 1} {items[i].title!r} ~ #{j + 1} {items[j].title!r} (similarity {condense.similarity(s):.2f})")
    return found


def _print_top(rows: list[tuple[str, int, str, float]], top: int) -> None:
    for n, (title, customers, priority, score) in enumerate(rows[:top], start=1):
        label = f"{customers} customer" + ("" if customers == 1 else "s")
        print(f"  {n:2}. [{priority:8}] {label:>13}  score {score:7.1f}  {title}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("path", type=Path)
    parser.add_argument("--top", type=int, default=25)
    args = parser.parse_args()

    items, records, totals, saved = load(args.path)
    comments = int(totals.get("items") or 0) - int(totals.get("not_feedback") or 0) or len(records)
    print(f"Generation: {len(saved)} drafts from {comments} feedback comments "
          f"({totals.get('items', '?')} uploaded, {totals.get('not_feedback', 0)} not feedback).\n")

    # --- Before: as saved ----------------------------------------------------------------------
    before = sorted(saved, key=lambda w: (_ORDER.index(w["priority"]), -float((w.get("priority_breakdown") or {}).get("score") or 0)))
    print(f"BEFORE (as saved): {len(saved)} drafts; priority {_distribution([w['priority'] for w in saved])}")
    print(f"Top {args.top} as listed before (priority, then old score):")
    _print_top([(w["title"], _customers(w["evidence"]), w["priority"], float(w["priority_breakdown"]["score"])) for w in before], args.top)
    head = before[:args.top]
    by_title = {item.title: item for item in items}
    pairs = _near_duplicates([(w["title"], w.get("feature_key") or UNMAPPED_KEY, w["description"]) for w in head], records,
                             [by_title[w["title"]].evidence_refs for w in head])
    print(f"Near-duplicate pairs among the top {args.top}: {len(pairs)}")
    print("\n".join(pairs))

    # --- Reach-based priority alone (no consolidation) -------------------------------------------
    reprioritized, _ = validate_and_merge([ProposedItem(**vars(i)) for i in items], records, total_comments=comments)
    print(f"\nPRIORITY ONLY (reach x severity, no consolidation): {len(reprioritized)} drafts; "
          f"priority {_distribution([i.priority for i in reprioritized])}")

    # --- After: consolidation + reach-based priority --------------------------------------------
    pool = [ProposedItem(**vars(i)) for i in items]
    groups = condense.candidate_groups(pool, records)
    calls = math.ceil(len(groups) / condense.GROUPS_PER_CALL)
    everything, _ = condense.condense([ProposedItem(**vars(i)) for i in items], records, decide=lambda _, group: [group])
    condensed, report = condense.condense(pool, records, decide=condense.strict_decision(records))
    final, guard = validate_and_merge(condensed, records, total_comments=comments)
    print(f"\nCandidate groups (what the model would be asked to confirm): {len(groups)} groups, "
          f"{sum(len(g) for g in groups)} drafts, {calls} confirmation call(s) of {condense.GROUPS_PER_CALL} groups; "
          f"if the model confirmed every candidate: {len(items)} -> {len(everything)} drafts (upper bound of this pass).")
    print(f"Deterministic decision (STRICT thresholds, NO model): {report['merged_groups']} groups merged, "
          f"{report['drafts_before']} -> {report['drafts_after']} drafts; guardrail merges after: {len(guard['merged_pairs'])}.")
    for merge in report["merges"]:
        print(f"  kept {merge['kept']!r} <- {merge['merged']!r}")
    customers = {id(i): len({e['feedback_item_id'] for e in i.evidence} | {d for e in i.evidence for d in e['duplicate_ids']}) for i in final}
    print(f"\nAFTER: {len(final)} drafts; priority {_distribution([i.priority for i in final])}")
    print(f"Top {args.top} after (impact order):")
    _print_top([(i.title, customers[id(i)], i.priority, i.priority_breakdown.score) for i in final], args.top)
    head = final[:args.top]
    refs = [[e["feedback_item_id"] for e in i.evidence] for i in head]
    pairs = _near_duplicates([(i.title, i.theme, i.description) for i in head], records, refs)
    print(f"Near-duplicate pairs left among the top {args.top}: {len(pairs)}")
    print("\n".join(pairs))
    print(f"\nExample explanation (#1): {final[0].priority_breakdown.explanation}")


if __name__ == "__main__":
    main()
