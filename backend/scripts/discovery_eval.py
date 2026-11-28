"""Compare feature-discovery methods against a source-of-truth dataset.

Usage (from backend/):
    venv/Scripts/python.exe scripts/discovery_eval.py --domain fintech [--out DIR] [--methods ...]

1. Load eval_data/sot/<domain>.json (built by scripts/build_sot.py): comments with their true topics.
2. Discover features with each method:
   - sample:        the current default (one call over a 300-comment sample)
   - cluster_small: embed every comment with text-embedding-3-small, UMAP + HDBSCAN, name clusters
   - cluster_large: the same with text-embedding-3-large
   - sample_extend: sample, classify, then discover again from the unmapped comments only
3. Classify every comment against each method's features (the production Classifier).
4. Score against the true topics: topics found, rare topics found, coverage, precision/recall,
   ARI/NMI, cost and time.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("AZURE_OPENAI_EMBEDDING_DEPLOYMENT", "text-embedding-ada-002")

from app.features.analysis.classification import Classifier  # noqa: E402
from app.features.product_features.discovery import (  # noqa: E402
    _discover_by_clusters,
    _discover_by_sample,
)
from app.features.product_features.service import ProductFeature, feature_key  # noqa: E402
from app.features.prompts.service import default_prompt  # noqa: E402
from app.infrastructure.llm import UsageContext, complete  # noqa: E402
from app.infrastructure.llm.usage import register_usage_listener  # noqa: E402

_cost_lock = threading.Lock()
_cost: dict[str, Decimal] = defaultdict(Decimal)
_tokens: dict[str, int] = defaultdict(int)
_latency: dict[str, list[float]] = defaultdict(list)
_errors: dict[str, int] = defaultdict(int)


@register_usage_listener
def _track(record) -> None:
    key = f"{record.context.task_type}:{record.operation}"
    with _cost_lock:
        _cost[key] += record.total_cost
        _tokens[key] += record.total_tokens
        _latency[key].append(record.latency_ms)
        if record.error:
            _errors[key] += 1


def _calls_report(method: str) -> dict:
    """Cost, call count, errors and latency (ms) per step of ``method``, e.g. discover:chat."""
    out = {}
    for key in sorted(k for k in _latency if k.startswith(method + ":")):
        lat = sorted(_latency[key])
        out[key.removeprefix(method + ":")] = {
            "calls": len(lat),
            "errors": _errors[key],
            "cost_usd": float(round(_cost[key], 5)),
            "latency_p50_ms": round(lat[len(lat) // 2]),
            "latency_p95_ms": round(lat[min(len(lat) - 1, int(len(lat) * 0.95))]),
        }
    return out


NO_LIMIT = 200


def remove_feature_limits() -> None:
    """Let discovery return as many features as it finds (test only; production caps at 12-15)."""
    from app.features.product_features import discovery

    os.environ["DISCOVERY_MAX_FEATURES"] = str(NO_LIMIT)
    for fn in (discovery.clean_features, discovery._answer_features):
        fn.__kwdefaults__["limit"] = NO_LIMIT
    original = discovery._sample_prompt

    def unlimited_prompt(sample: list[str]) -> str:
        prompt = original(sample)
        cap = "Generate 8-14 areas depending on the variety of topics."
        assert cap in prompt, "sample prompt changed; update remove_feature_limits"
        return prompt.replace(cap, "Generate one area for every distinct topic customers discuss, however "
                                   "many that is; keep small topics as their own areas.")

    discovery._sample_prompt = unlimited_prompt


def ctx(task: str) -> UsageContext:
    return UsageContext(task_type=task)


SOT_DIR = Path(__file__).resolve().parents[1] / "eval_data" / "sot"
RARE: set[str] = set()


def load_sot(domain: str) -> list[dict]:
    """Rows of eval_data/sot/<domain>.json (built by scripts/build_sot.py); sets RARE."""
    sot = json.loads((SOT_DIR / f"{domain}.json").read_text(encoding="utf-8"))
    RARE.clear()
    RARE.update(t["id"] for t in sot["topics"] if t["rare"])
    print(f"SOT {domain}: {len(sot['rows'])} rows, {len(sot['topics'])} topics ({sot['source']})")
    return sot["rows"]


# --- 2/3. discovery + classification --------------------------------------------------------------


def to_features(drafts) -> list[ProductFeature]:
    out, seen = [], set()
    for d in drafts:
        key = feature_key(d.name)
        if key in seen:
            continue
        seen.add(key)
        out.append(ProductFeature(key=key, name=d.name, description=d.description, keywords=tuple(d.keywords)))
    return out


def classify_all(texts: list[str], features: list[ProductFeature], task: str) -> list[tuple[str, ...] | None]:
    classifier = Classifier(default_prompt("classification"), features, ctx(task))

    def one(text: str):
        try:
            return classifier.classify(text).feature_keys
        except Exception:  # noqa: BLE001 - a failed comment is scored as unclassified
            return None

    with ThreadPoolExecutor(max_workers=20) as pool:
        return list(pool.map(one, texts))


EMBEDDING_MODELS = {"cluster_small": "text-embedding-3-small", "cluster_large": "text-embedding-3-large"}


def use_embedding(deployment: str) -> None:
    """Point the app's embedding client at ``deployment`` (settings and client are cached)."""
    from app.core.config import get_settings
    from app.infrastructure.llm import client

    os.environ["AZURE_OPENAI_EMBEDDING_DEPLOYMENT"] = deployment
    get_settings.cache_clear()
    client._embedding_client = None


def run_method(method: str, texts: list[str]) -> dict:
    started = time.time()
    if method == "sample":
        result = _discover_by_sample(texts, ctx(f"{method}:discover"))
        features = to_features(result.features)
        preds = classify_all(texts, features, f"{method}:classify")
        stats = result.stats
    elif method in EMBEDDING_MODELS:
        use_embedding(EMBEDDING_MODELS[method])
        result = _discover_by_clusters(texts, ctx(f"{method}:discover"))
        features = to_features(result.features)
        preds = classify_all(texts, features, f"{method}:classify")
        stats = result.stats
    elif method == "sample_extend":
        first = _discover_by_sample(texts, ctx(f"{method}:discover"))
        features = to_features(first.features)
        preds = classify_all(texts, features, f"{method}:classify")
        unmapped = [i for i, p in enumerate(preds) if p is not None and not p]
        stats = {**first.stats, "unmapped_after_first_pass": len(unmapped)}
        if len(unmapped) >= 10:
            extra = _discover_by_sample([texts[i] for i in unmapped], ctx(f"{method}:discover"))
            known = {f.key for f in features}
            added = [f for f in to_features(extra.features) if f.key not in known]
            stats["added_features"] = [f.name for f in added]
            if added:
                features = features + added
                again = classify_all([texts[i] for i in unmapped], features, f"{method}:classify")
                for i, p in zip(unmapped, again):
                    preds[i] = p
    else:
        raise SystemExit(f"Unknown method {method}")
    return {
        "method": method,
        "features": [{"key": f.key, "name": f.name, "description": f.description} for f in features],
        "preds": preds,
        "stats": stats,
        "seconds": round(time.time() - started, 1),
    }


# --- 4. scoring -----------------------------------------------------------------------------------


def score(rows: list[dict], run: dict) -> dict:
    preds = run["preds"]
    # Map each discovered feature to the planted topic most of its comments belong to.
    by_feature: dict[str, Counter] = defaultdict(Counter)
    for row, pred in zip(rows, preds):
        for key in pred or ():
            for topic in row["topics"]:
                by_feature[key][topic] += 1
    mapping = {key: counts.most_common(1)[0][0] for key, counts in by_feature.items()}
    purity = {
        key: round(counts.most_common(1)[0][1] / sum(counts.values()), 2) for key, counts in by_feature.items()
    }

    topic_total: Counter = Counter()
    topic_hit: Counter = Counter()
    tp = fp = fn = 0
    covered = failed = 0
    for row, pred in zip(rows, preds):
        if pred is None:
            failed += 1
        elif pred:
            covered += 1
        gold = set(row["topics"])
        got = {mapping[k] for k in pred or () if k in mapping}
        tp += len(gold & got)
        fp += len(got - gold)
        fn += len(gold - got)
        for topic in gold:
            topic_total[topic] += 1
            topic_hit[topic] += topic in got
    # ARI / NMI on single-topic comments: true topic vs the first predicted feature ("none" if unmapped).
    single = [(row["topics"][0], (pred[0] if pred else "none")) for row, pred in zip(rows, preds)
              if len(row["topics"]) == 1 and pred is not None]
    try:
        from sklearn.metrics import adjusted_rand_score, normalized_mutual_info_score

        ari = round(adjusted_rand_score([g for g, _ in single], [p for _, p in single]), 3)
        nmi = round(normalized_mutual_info_score([g for g, _ in single], [p for _, p in single]), 3)
    except ImportError:
        ari = nmi = None
    recall_by_topic = {t: round(topic_hit[t] / topic_total[t], 2) for t in topic_total}
    found = {t for t, r in recall_by_topic.items() if r >= 0.5}
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    return {
        "features": len(run["features"]),
        "topics_found": f"{len(found)}/{len(topic_total)}",
        "rare_found": f"{len(found & RARE)}/{len(RARE)}",
        "coverage": round(covered / len(rows), 3),
        "failed": failed,
        "precision": round(precision, 3),
        "recall": round(recall, 3),
        "f1": round(2 * precision * recall / (precision + recall), 3) if precision + recall else 0.0,
        "ari": ari,
        "nmi": nmi,
        "recall_by_topic": recall_by_topic,
        "feature_to_topic": {k: (mapping[k], purity[k]) for k in mapping},
        "seconds": run["seconds"],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="eval_out")
    parser.add_argument("--domain", required=True, help="fintech | saas | ecommerce")
    parser.add_argument("--no-limit", action="store_true", help="no cap on the number of discovered features")
    parser.add_argument("--methods", default="sample,cluster_small,cluster_large")
    args = parser.parse_args()
    out = Path(args.out) / args.domain
    out.mkdir(parents=True, exist_ok=True)

    if args.no_limit:
        remove_feature_limits()
    rows = load_sot(args.domain)
    texts = [r["text"] for r in rows]
    report = {}
    for method in args.methods.split(","):
        print(f"\n=== {method} ===")
        run = run_method(method, texts)
        result = score(rows, run)
        cost = sum(v for k, v in _cost.items() if k.startswith(method + ":"))
        result["cost_usd"] = float(round(cost, 4))
        result["discovered"] = [f["name"] for f in run["features"]]
        result["stats"] = run["stats"]
        result["calls"] = _calls_report(method)
        report[method] = result
        (out / f"run_{method}.json").write_text(json.dumps({**run, "score": result}, indent=1, default=str), encoding="utf-8")
        print(json.dumps({k: v for k, v in result.items() if k not in ("feature_to_topic",)}, indent=1, default=str))

    (out / "report.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    print("\n| method | features | topics found | rare found | coverage | precision | recall | F1 | cost $ | time s |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for m, r in report.items():
        print(f"| {m} | {r['features']} | {r['topics_found']} | {r['rare_found']} | {r['coverage']} | "
              f"{r['precision']} | {r['recall']} | {r['f1']} | {r['cost_usd']} | {r['seconds']} |")


if __name__ == "__main__":
    main()
