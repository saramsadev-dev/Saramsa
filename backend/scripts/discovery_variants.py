"""Produce feature lists with five discovery variants (no scoring; that is done afterwards).

Usage (from backend/, with the testingresource env vars set):
    venv/Scripts/python.exe scripts/discovery_variants.py [--domains fintech,saas,ecommerce]
        [--variants sample,small_luna,large_luna,small_sol,large_sol] [--out eval_out_variants]

Variants:
- sample:     the current default: gpt-6-luna reads a 300-comment sample (no feature-count limit).
- small_*:    embed every comment with text-embedding-3-small, UMAP + HDBSCAN (fixed seed), then ONE
              chat call sees every group (size + sample comments) and the outliers, and returns
              the final feature list.
- large_*:    the same with text-embedding-3-large.
- *_luna / *_sol: the chat model for that one call (gpt-6-luna / gpt-6.1-sol).

Writes <out>/<domain>/<variant>.json (features, the groups each feature came from, cost, time,
per-call latency) and caches embeddings in <out>/<domain>/vectors_<model>.npy.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import threading
import time
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings  # noqa: E402
from app.features.product_features import discovery  # noqa: E402
from app.infrastructure.llm import UsageContext, complete, embed  # noqa: E402
from app.infrastructure.llm import client as llm_client  # noqa: E402
from app.infrastructure.llm.usage import register_usage_listener  # noqa: E402

SOT_DIR = Path(__file__).resolve().parents[1] / "eval_data" / "sot"
EMBEDDING = {"small": "text-embedding-3-small", "large": "text-embedding-3-large"}
CHAT = {"luna": "gpt-6-luna", "sol": "gpt-6.1-sol"}
SAMPLES_PER_GROUP = 5
OUTLIER_SAMPLES = 20
COMMENT_CHARS = 200
NO_LIMIT = 200

_lock = threading.Lock()
_calls: list[dict] = []


@register_usage_listener
def _track(record) -> None:
    with _lock:
        _calls.append({
            "task": record.context.task_type, "operation": record.operation, "model": record.model,
            "input_tokens": record.input_tokens, "output_tokens": record.output_tokens,
            "reasoning_tokens": record.reasoning_tokens, "cost": record.total_cost,
            "latency_ms": record.latency_ms, "error": record.error,
        })


def calls_for(task: str) -> dict:
    rows = [c for c in _calls if c["task"] == task]
    by_step: dict[str, dict] = {}
    for c in rows:
        step = by_step.setdefault(c["operation"], {"calls": 0, "errors": 0, "cost_usd": Decimal(0), "input_tokens": 0,
                                                   "output_tokens": 0, "reasoning_tokens": 0, "latency_ms": []})
        step["calls"] += 1
        step["errors"] += bool(c["error"])
        step["cost_usd"] += c["cost"]
        for k in ("input_tokens", "output_tokens", "reasoning_tokens"):
            step[k] += c[k] or 0
        step["latency_ms"].append(round(c["latency_ms"]))
    for step in by_step.values():
        step["cost_usd"] = float(round(step["cost_usd"], 5))
    return by_step


def use_models(chat: str | None = None, embedding: str | None = None) -> None:
    """Point the app's (cached) settings and clients at the given deployments."""
    if chat:
        os.environ["AZURE_OPENAI_DEPLOYMENT"] = chat
    if embedding:
        os.environ["AZURE_OPENAI_EMBEDDING_DEPLOYMENT"] = embedding
    get_settings.cache_clear()
    llm_client._client = None
    llm_client._embedding_client = None


def remove_feature_limits() -> None:
    os.environ["DISCOVERY_MAX_FEATURES"] = str(NO_LIMIT)
    for fn in (discovery.clean_features, discovery._answer_features):
        fn.__kwdefaults__["limit"] = NO_LIMIT
    original = discovery._sample_prompt
    cap = "Generate 8-14 areas depending on the variety of topics."

    def unlimited(sample: list[str]) -> str:
        prompt = original(sample)
        assert cap in prompt, "sample prompt changed; update remove_feature_limits"
        return prompt.replace(cap, "Generate one area for every distinct topic customers discuss, however many "
                                   "that is; keep small topics as their own areas.")

    discovery._sample_prompt = unlimited


# --- variants -------------------------------------------------------------------------------------


def run_sample(texts: list[str], task: str) -> dict:
    use_models(chat=CHAT["luna"])
    result = discovery._discover_by_sample(texts, UsageContext(task_type=task))
    return {
        "domain_named": result.domain,
        "features": [{"name": f.name, "description": f.description} for f in result.features],
        "stats": result.stats,
    }


def vectors(texts: list[str], size: str, cache_dir: Path):
    import numpy as np

    path = cache_dir / f"vectors_{EMBEDDING[size]}.npy"
    if path.exists():
        return np.load(path), True
    use_models(embedding=EMBEDDING[size])
    matrix = np.array(embed(texts, context=UsageContext(task_type=f"embed_{size}")), dtype="float32")
    np.save(path, matrix)
    return matrix, False


ONE_CALL_SYSTEM = (
    "You build the feature/aspect list for a product-feedback analysis. The customer comments "
    "were grouped by meaning; you get every group with its size and a few example comments, plus "
    "some comments that fitted no group.\n"
    "Return the final list of product features/areas customers talk about:\n"
    "- Merge groups that are about the same feature into one aspect.\n"
    "- Keep a small group as its own aspect when its topic is distinct from the others: rare "
    "topics matter.\n"
    "- Use the outliers only to add topics no group covers.\n"
    "- Skip groups with no product topic (greetings, thanks, gibberish).\n"
    "- No fixed number of aspects: as many as there are distinct features.\n"
    "- Names: 1-4 word noun phrases in the customers' terminology; specific, not generic.\n"
    'Respond as JSON: {"identified_domain": "...", "aspects": [{"name": "...", '
    '"description": "<one line: what comments about it discuss>", "groups": [<group ids>]}]}'
)


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= COMMENT_CHARS else text[:COMMENT_CHARS].rsplit(" ", 1)[0] + "..."


def one_call_prompt(texts: list[str], labels: list[int]) -> str:
    groups: dict[int, list[int]] = defaultdict(list)
    for i, label in enumerate(labels):
        groups[label].append(i)
    rng = random.Random(42)
    parts = []
    for gid, members in sorted(((g, m) for g, m in groups.items() if g != -1), key=lambda x: -len(x[1])):
        picks = members if len(members) <= SAMPLES_PER_GROUP else rng.sample(members, SAMPLES_PER_GROUP)
        lines = "\n".join(f"  - {_short(texts[i])}" for i in picks)
        parts.append(f"Group {gid} ({len(members)} comments):\n{lines}")
    outliers = groups.get(-1, [])
    if outliers:
        picks = outliers if len(outliers) <= OUTLIER_SAMPLES else rng.sample(outliers, OUTLIER_SAMPLES)
        lines = "\n".join(f"  - {_short(texts[i])}" for i in picks)
        parts.append(f"Outliers ({len(outliers)} comments fitted no group; {len(picks)} shown):\n{lines}")
    return "\n\n".join(parts)


def run_cluster(texts: list[str], size: str, chat: str, task: str, cache_dir: Path) -> dict:
    started = time.time()
    matrix, cached = vectors(texts, size, cache_dir)
    t_embed = time.time() - started
    t0 = time.time()
    labels = [int(x) for x in discovery._cluster(discovery._reduce(matrix.tolist()))]
    t_group = time.time() - t0
    group_sizes: dict[int, int] = defaultdict(int)
    for label in labels:
        group_sizes[label] += 1

    use_models(chat=CHAT[chat])
    prompt = one_call_prompt(texts, labels)
    t0 = time.time()
    result = complete(
        [{"role": "system", "content": ONE_CALL_SYSTEM}, {"role": "user", "content": prompt}],
        context=UsageContext(task_type=task), max_tokens=16000, json_mode=True, reasoning_effort="low",
    )
    t_name = time.time() - t0
    answer = discovery.parse_json_object(result.text) or {}
    aspects = answer.get("aspects") if isinstance(answer.get("aspects"), list) else []
    return {
        "domain_named": answer.get("identified_domain"),
        "features": [
            {"name": a.get("name"), "description": a.get("description"), "groups": a.get("groups", [])}
            for a in aspects if isinstance(a, dict) and a.get("name")
        ],
        "stats": {
            "groups": len([g for g in group_sizes if g != -1]),
            "outliers": group_sizes.get(-1, 0),
            "group_sizes": {str(g): n for g, n in sorted(group_sizes.items())},
            "labels": labels,
            "embeddings_cached": cached,
            "seconds_embed": round(t_embed, 1),
            "seconds_group": round(t_group, 1),
            "seconds_name": round(t_name, 1),
        },
        "raw_answer": result.text if not aspects else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--domains", default="fintech,saas,ecommerce")
    parser.add_argument("--variants", default="sample,small_luna,large_luna,small_sol,large_sol")
    parser.add_argument("--out", default="eval_out_variants")
    args = parser.parse_args()
    remove_feature_limits()

    summary = []
    for domain in args.domains.split(","):
        sot = json.loads((SOT_DIR / f"{domain}.json").read_text(encoding="utf-8"))
        texts = [r["text"] for r in sot["rows"]]
        out = Path(args.out) / domain
        out.mkdir(parents=True, exist_ok=True)
        for variant in args.variants.split(","):
            task = f"{domain}:{variant}"
            print(f"=== {domain} / {variant} ===", flush=True)
            started = time.time()
            if variant == "sample":
                run = run_sample(texts, task)
            else:
                size, chat = variant.split("_")
                run = run_cluster(texts, size, chat, task, out)
            seconds = round(time.time() - started, 1)
            embed_task = f"embed_{variant.split('_')[0]}" if variant != "sample" else None
            run.update({"domain": domain, "variant": variant, "seconds": seconds,
                        "calls": calls_for(task), "embedding_calls": calls_for(embed_task) if embed_task else {}})
            (out / f"{variant}.json").write_text(json.dumps(run, indent=1, ensure_ascii=False, default=str),
                                                 encoding="utf-8")
            cost = sum(s["cost_usd"] for s in run["calls"].values())
            summary.append((domain, variant, len(run["features"]), run["stats"].get("groups", "-"),
                            run["stats"].get("outliers", "-"), round(cost, 4), seconds))
            print(f"  {len(run['features'])} features, ${cost:.4f}, {seconds}s", flush=True)

    print("\n| domain | variant | features | groups | outliers | cost $ (chat) | seconds |")
    print("|---|---|---|---|---|---|---|")
    for row in summary:
        print("| " + " | ".join(str(x) for x in row) + " |")
    total = sum(c["cost"] for c in _calls)
    print(f"\nTotal cost incl. embeddings: ${float(total):.4f}")


if __name__ == "__main__":
    main()
