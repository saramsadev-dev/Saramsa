# Luna, cluster discovery and observability: merge notes (2026-11-29)

Lathiesh's commit `bb76bb9` (`feat/backend-revamp`) was merged into `staging` in PR #133. This note
records what it changed, how it compared with the previous behaviour on real AI calls, and what is
still to do. Owner of the follow-ups: Lathiesh (discovery and model), Rakesh (settings and deploy).

## What the change does

| Area | Before | After |
|---|---|---|
| Feature discovery | The model proposes features from a sample of comments | Every comment is embedded (`text-embedding-3-large`), grouped with UMAP + HDBSCAN, and one model call names each group. No cap on the number of features |
| Model | `gpt-4.1-mini` | `gpt-6-luna` is the code default. Staging and production still set `AZURE_OPENAI_DEPLOYMENT=gpt-4.1-mini` explicitly, so they did **not** switch on merge |
| Output length | `max_tokens` per call (`LLM_MAX_COMPLETION_TOKENS`, narration and classification limits) | No limit on any call |
| Observability | Basic logs | Request, user, workspace, project, job and run on every log line; `X-Request-ID`; `audit_events` row for every POST/PUT/PATCH/DELETE; AI cost per run in `llm_usage` |

## Integration fixes made in the merge

- Conflicts in `config.py`, `llm/usage.py` and `architecture.md`: both sides kept.
- Migration `observability_audit_usage` now follows `run_datasets_story_generation`, keeping one
  linear history (`test_migrations` requires it). It used to fork at `drop_schedules_digests`.
- The workspace-isolation tests skip `audit_events` when fingerprinting a workspace: a refused
  cross-workspace request is now, correctly, recorded with outcome `denied`.
- `test_llm_robustness` model stubs no longer take `max_tokens`.

Backend suite after the merge: 956 passed.

## Real-AI comparison

Run locally on 2026-11-29 against the Saramsa-Credits Azure OpenAI resource; each setup used its
own fresh database. Total cost of the comparison: $0.71.

- **A**: `staging` before the merge (`gpt-4.1-mini`, sample discovery)
- **B**: the merge as designed (`gpt-6-luna`, cluster discovery)
- **C**: the merge with the old model (`gpt-4.1-mini`, cluster discovery)

### 500 fintech comments (`backend/eval_data/e2e/fintech_500.csv`, 12 true topics)

Scored against `fintech_500_answers.json` using each comment's first feature.

| | A | B | C |
|---|---|---|---|
| True topics found | 9 of 12 (missed refunds, virtual cards, account management) | 10 of 12 | 12 of 12 |
| Features shown to the user | 14 | 37 | 39 |
| Purity / NMI / ARI | 0.72 / 0.60 / 0.49 | 0.81 / 0.63 / 0.30 | 0.80 / 0.62 / 0.28 |
| Comments with no feature | 33 | 25 | 26 |
| Work items | 25 | 25 | 25 |
| Cost | $0.297 | **$0.126** | $0.230 |
| Tokens | 662k | 994k | 1,028k |
| Time | 58 s | 176 s | 80 s |
| Peak server memory (API + inline jobs) | 334 MB | 592 MB | 591 MB |

### 30-comment B2B file (`backend/eval/real_api/fixtures/feedback.csv`)

| | A | B | C |
|---|---|---|---|
| Features | 13 | 15, specific ("Salesforce integration", "Gantt chart performance") | 4, broad ("Integrations and APIs") |
| Work items | 15 | 12 | 9 |
| Cost | $0.0275 | **$0.0088** | $0.0181 |
| Time | 52 s | 93 s | 57 s |

### Reading the results

- **`gpt-6-luna`** cost 58–68% less per analysis, with similar or better output: feature names and
  work items were more specific. It was 2–3 times slower, because it reasons before answering. The
  price in `pricing.py` ($0.10 input / $0.50 output per 1M tokens) matches the Azure retail price
  list for Global Standard, short context.
- **Cluster discovery** found more of the true topics (9 → 10–12 of 12) and left fewer comments
  unassigned. With no cap it showed 37–39 features for 12 topics, splitting most topics three ways
  ("Pending transfers", "Failed transfers", "Canceling transfers"). That is too granular for the
  dashboard, and it lowers ARI.
- **More features make classification more expensive.** Every classification call lists all the
  features, so input tokens rose by about 50%. That is why C cost more than its model alone
  explains.
- **On small files clustering is unstable**: 4 features in C and 15 in B, from the same 30 comments.
- **Memory** roughly doubled, to about 590 MB. That still fits the 1 GiB worker, with less headroom.
- **No output limit**: work-item generation used about 25k reasoning tokens in B. That was cheap
  here, but nothing stops a runaway answer.

## Follow-ups

1. **Switch staging to `gpt-6-luna`**: set `AZURE_OPENAI_DEPLOYMENT` in
   `infra/aca/staging.bicepparam`, run the real-AI suite on staging, then do the same in
   `production.bicepparam` in a release. Expect cheaper and slower analyses.
2. **Cap discovered features at about 15–20**, merging similar clusters (or naming parent groups),
   so that users see "Transfers" rather than three transfer variants.
3. **Cluster only above about 100 comments** (`DISCOVERY_MIN_FOR_CLUSTER`, now 30); use the sample
   path below that.
4. **Restore a generous output-token ceiling** (for example 16k) as a cost guard, high enough not to
   cut off reasoning.
5. **Watch worker memory** on staging once clustering runs on real uploads; raise the worker to
   1.5 GiB if it gets near 1 GiB.
6. **Retention for `audit_events`**: it grows with every write request; add a cleanup (for example
   keep 90 days) before it gets large. With `DB_NULL_POOL` each audit write opens a connection.

## Action for Lathiesh: the `dev` Neon branch

The `dev` branch of the `saramsa-dev` Neon project (`weathered-mountain-53417460`) applied
`observability_audit_usage` on its old parent. Its schema no longer matches the migration history.
Reset it before migrating again:

```bash
neon branches reset dev --parent --project-id weathered-mountain-53417460   # back to main
cd backend && python -m app.cli migrate
```

## Reproducing the comparison

The harness has two parts: `drive.py`, which uploads, analyses, generates stories and reads
`llm_usage` and `comment_extractions` for cost and accuracy, and `run_all.sh`, which runs each setup
on a fresh database. It was a one-off and is not committed. To repeat a single setup quickly, run
the real-AI suite (`backend/eval/real_api`, see its docstring) against a local or staging API,
together with the fintech file above.
