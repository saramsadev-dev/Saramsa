# Feature-discovery test plan (agreed ideas, not yet built or run)

Status 2026-11-21: noted only. Nothing below is built or run. Every run needs an explicit OK
with its cost first.

## Answer keys (built)
`eval_data/sot/{fintech,saas,ecommerce}.json` (built by `scripts/build_sot.py`):
- fintech: 1,500 real Banking77 queries, 12 product areas (3 rare, 15 each).
- saas: 1,501 synthetic comments, 12 topics (3 rare, 13 each), checked by gpt-4.1-mini.
- ecommerce: 1,496 synthetic comments, 12 topics (rare: 13, 13, 8), checked by gpt-4.1-mini.

## Shared setup per domain (once)
1. Embed all comments with text-embedding-3-small and -3-large; save the vectors.
2. UMAP + HDBSCAN once per embedding model with a fixed seed, so every naming variant uses the
   same groups.

## Variants (no feature-count limit)
| # | How features are produced | Model |
|---|---|---|
| 1 | Sample (current default) | luna |
| 2 | Cluster, today's way: name each group, then merge | luna |
| 3 | A: one call with all groups + sizes + sample comments | luna |
| 4 | B: merge close groups by embedding distance, then name each | luna |
| 5 | B + A: merge by distance, then one call | luna |
| 6 | B + A | gpt-6.1-sol (needs deploying on testingresource) |
| 7 | C: no AI, names from the groups' common words | none |
Variants 2-7 on both 3-small and 3-large. The merge-distance threshold for 4/5 is fixed up front,
not tuned to the answer key.

## Scoring (no tagging, no judge model)
Each variant only writes its feature list (name + description) to a file. Claude Code (the
assistant) then matches every feature to one of the 12 true topics or "none", using the rules
below, and shows the full matching table for the user to check.
- Match: the feature clearly covers that true topic.
- Duplicate: a second feature for a topic already matched.
- Junk: matches no true topic, or is too broad to file under one (e.g. "Account Information").
- Recall = true topics matched / 12; precision = features that match a new topic / all features.
Also report rare topics found, feature count, cost, time and per-call latency.

## Later
- UMAP dimensions 5 vs 10 vs 15 (free, local).
- Tagging test for the winning method only: reasoning `low` vs `none`, latency and cost per comment.
- Speed changes for the app: name groups in parallel; embedding batch 64 -> ~1000.

## Results so far (fintech, luna, reasoning low, 12-feature cap, 2026-11-21, stopped early)
- sample: 8/12 topics, 0/3 rare, 13 features.
- cluster 3-small: 7/12 topics, 1/3 rare (refunds); 114 groups, 130 outliers (9%).
- ~30% of tagging calls failed (likely throttling), so tagging scores are unreliable.
