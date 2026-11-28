"""Merge the per-test durations that the backend test shards measured into one pytest-split file.

    python scripts/ci/merge_test_durations.py --out merged.json backend/.test_durations shard1.json shard2.json

Each shard runs with ``--store-durations``, which rewrites its copy of the committed file with the
durations of the tests it ran (pytest-split merges; it does not drop the other entries). An entry
that is new or differs from the committed file therefore comes from the shard that ran that test.
``--out`` gets the committed file updated with those entries (sorted, pytest-split's format);
stdout gets a Markdown table of what each shard ran. The "Backend coverage gate" job uploads the
file as the ``backend-test-durations`` artifact: commit it as ``backend/.test_durations`` to
rebalance the shards (docs/testing.md -> Backend test shards).
"""

from __future__ import annotations

import argparse
import json


def ran_by(committed: dict[str, float], shard: dict[str, float]) -> dict[str, float]:
    """The entries the shard measured: new, or different from the committed file."""
    return {test: s for test, s in shard.items() if committed.get(test) != s}


def merge(committed: dict[str, float], shards: list[dict[str, float]]) -> dict[str, float]:
    merged = dict(committed)
    for shard in shards:
        merged.update(ran_by(committed, shard))
    return dict(sorted(merged.items()))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True)
    parser.add_argument("committed")
    parser.add_argument("shards", nargs="+")
    args = parser.parse_args(argv)

    def load(path: str) -> dict[str, float]:
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    committed = load(args.committed)
    shards = [load(p) for p in args.shards]
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(merge(committed, shards), f, indent=4)
        f.write("\n")

    print("### Backend shard durations (this run)\n")
    print("| Shard file | Tests | Seconds |\n|---|---|---|")
    for path, shard in zip(args.shards, shards):
        ran = ran_by(committed, shard)
        print(f"| `{path.rsplit('/', 1)[-1]}` | {len(ran)} | {sum(ran.values()):.1f} |")
    print("\nArtifact `backend-test-durations`: commit it as `backend/.test_durations` to rebalance.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
