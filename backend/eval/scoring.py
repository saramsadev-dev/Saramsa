"""Scoring for the labelled quality benchmark (see DATASET_SPEC.md).

Pure functions, no I/O: match the system's per-comment output to the reference
labels, build the reference ("Claude") analysis from the labels, and score a run.
``score(run, labels)`` takes the pipeline output in this shape::

    {"dataset", "final_status", "duration_s", "error",
     "analysis": {"analysisData": {"overall", "counts", "features": [{"name", "sentiment",
                  "keywords", "description", "sample_comments"}]}},
     "matches": {"matches": [{"text", "aspects", "sentiment", "aspect_sentiments"}],
                 "failed_comments": [...]},
     "work_items": [{"title", "description", "acceptance_criteria", "priority", "feature_area"}],
     "work_items_status"}

Carried over unchanged from the FastAPI branch's eval/run_eval.py, so scores stay
comparable across backends.
"""

from __future__ import annotations

import difflib
import html
import re
from collections import Counter, defaultdict
from statistics import mean
from typing import Dict, List, Optional, Tuple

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
        # Priority mix: the rationing in work_items/generation/priority.py keeps Critical near
        # 1/8 of the items; a model or prompt change that floods Critical shows up here.
        prio = Counter(str(w.get("priority") or "").lower() for w in wis)
        s["wi_priority_counts"] = dict(prio)
        s["wi_critical_share"] = round(prio.get("critical", 0) / len(wis), 3)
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
    ("wi_critical_share", "Work items Critical share", False),
    ("llm_cost_per_1k_comments", "LLM cost per 1k comments ($)", False),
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
