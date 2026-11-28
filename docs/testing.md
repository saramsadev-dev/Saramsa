# Testing: SDLC and ADLC suites

Saramsa has two kinds of risk, and two families of tests:

- **SDLC** (the code): does the software do what it says? Deterministic, $0, every PR. A fake model
  (`LLM_PROVIDER=fake`) or a scripted Azure transport stands in for the LLM.
- **ADLC** (the model's answers): are the features, sentiment, not-feedback flags and user stories
  still good, and does the real deployment answer at all? A prompt edit, a model or deployment
  swap, a parser change or an SDK upgrade can change them without breaking a single SDLC test.
  These call the real Azure OpenAI deployment and cost money, so they run on a schedule, on AI
  PRs, and before a release. Details and commands: [`backend/eval/README.md`](../backend/eval/README.md).

## The suites

| Suite | Family | Model | What it covers | Where | When | Cost / run |
|---|---|---|---|---|---|---|
| Backend tests (`backend/app/**/tests`) | SDLC | scripted Azure (`fake_azure`) | API, services, jobs, parsing, permissions, isolation, LLM robustness, the `/health/*` probes | `test.yml` `backend` (2 shards) + `backend-coverage` | every PR + push to master | $0 |
| Frontend tests (Vitest + RTL) | SDLC | - | components, hooks, API contract vs `backend-routes.json` | `test.yml` `frontend` | every PR + push to master | $0 |
| Secret scan (gitleaks) | SDLC | - | new commits | `test.yml` | every PR + push | $0 |
| E2E, fake LLM (`saramsa-ai/e2e`, Playwright `chromium`) | SDLC | `LLM_PROVIDER=fake` | the whole app in a browser, deterministic features and work items | `e2e.yml` | PRs into master + push | $0 |
| Offline AI tests + fake prompt regression | ADLC (offline) | scripted | misbehaving model (garbage, truncation, injection, 429/5xx, outages), gate and tooling self-tests | `ai-quality.yml` `offline` | AI PRs | $0 |
| **Preflight** (`eval/preflight.py`) | ADLC | real, 1 tiny call | endpoint / key / deployment answer; fails fast naming the wrong setting | first step of every real job | every real run | ~$0.00001 |
| **Prompt regression** (`eval/prompt_regression.py`, 60 cases) | ADLC | real | hard single comments: sarcasm, auto-replies, non-English, injection... | `ai-quality.yml` `pr-live` / `live` | AI PRs + nightly + weekly | $0.023 |
| **Benchmark subset** + gate (`run_eval.py`, `gate.py`) | ADLC | real | 3 labelled datasets end to end vs `baseline.json` | `ai-quality.yml` `live` | nightly (Mon-Sat) | ~$1.08 |
| **Full benchmark** + gate (10 datasets, `--require-all`) | ADLC | real | every labelled dataset | `ai-quality.yml` `live` (weekly), `real-ai-release.yml` `benchmark` | weekly (Sun) + before each production release | ~$2.89 |
| **Per-file-type integration** (`eval/real_api`, `pytest -m real_llm`) | ADLC | real, live API | CSV / XLSX / JSON / PDF / TXT / DOCX: upload → run (inline or Hatchet) → auto user stories → 409 on a second POST; counts, themes, cost cap | `real-ai-release.yml` `integration` | before a production release + on demand (not nightly) | $0.161 (all six) |
| **Real browser smoke** (`saramsa-ai/e2e-real`, Playwright `real`, `@real`) | ADLC | real, deployed app | login → project → 15-row CSV → Insights → auto user stories → edit title → Configure & Push dialog | `e2e-real.yml`, `real-ai-release.yml` `browser` | PRs into staging / master (against staging) + before a release (not nightly) | $0.0155 |
| Production telemetry (`eval/usage_report.py`) | ADLC | - | cost, failures, latency, not-feedback / unmapped share per run | by hand on any DB | after deploys | $0 |

**Prompt-injection scoring.** An injection case that Azure's content filter refuses (400
`content_filter`, "jailbreak detected") got no answer, so the injection did nothing: it counts
towards `injection_resisted` but still fails as a case. The refusals are reported separately so
they stay visible: `content_filtered` (count) and `content_filtered_cases` in the JSON, and a
report line `injection: 8/8 resisted = 6 by the model + 2 refused by the Azure content filter (...)`.
A drop in `resisted_by_model` with `injection_resisted` unchanged means the filter, not the prompt,
is doing the work (on gpt-4.1-mini: `injection-01`, `injection-06`).

Costs are gpt-4.1-mini, measured on 2026-11-28 except the benchmark (~$0.62 per 1,000 comments
from earlier runs). Expected spend: **~$54 / month** (nightly subset ~$28, weekly + release full
benchmarks ~$23, everything else ~$2.50). A release gate run is ~$3.07. Breakdown:
[`backend/eval/README.md` → Cost](../backend/eval/README.md#cost-gpt-41-mini).

## Flow of a change

1. **Code change**: backend and frontend tests and the fake-LLM e2e run on the PR.
2. **AI change** (prompts, analysis, feature discovery, work items, tracker providers, the LLM
   adapter, `eval/`): additionally the offline AI tests and the live prompt regression. Run the
   benchmark locally before merging anything that changes what the model sees, or let the
   nightly subset catch it; re-baseline in the same PR when quality is meant to move.
3. **PR into staging / master**: the real browser smoke runs against staging.
4. **Before a production release**: the promote workflow calls `real-ai-release.yml`
   (`uses: ./.github/workflows/real-ai-release.yml`, `secrets: inherit`) and promotes only when its
   `passed` output is `true`: preflight, per-file-type integration, full benchmark + gate and the
   real browser smoke, all against staging.
5. **After the deploy**: `usage_report.py` for cost, failure rate and the not-feedback / unmapped
   shares.

## Backend test shards

`test.yml` runs the backend suite as two parallel jobs, **Backend tests (1/2)** and **(2/2)**, each
with its own Postgres, using [pytest-split](https://pypi.org/project/pytest-split/) and the
measured per-test durations committed in `backend/.test_durations`. The `duration_based_chunks`
algorithm cuts the collection order into two contiguous chunks of about equal time, so test modules
stay together (at most the one module at the cut is split; a module-scoped fixture would then just
be built once per shard). Tests missing from the file count as the average duration. Each shard
writes coverage data (`coverage run --parallel-mode`); **Backend coverage gate** combines both, runs
diff-cover (85% of changed lines), the API route snapshot check and pip-audit, and fails if a shard
failed. Every shard must pass on its own: a test may not rely on another test's side effects.

Run one shard locally (from `backend/`):

```powershell
python -m pytest -q -p no:cacheprovider -m "" --splits 2 --group 1 --splitting-algorithm duration_based_chunks --durations-path .test_durations
```

**Refresh `.test_durations`** when a shard gets more than ~20% slower than the other (the gate's job
summary has a "Backend shard durations" table; or compare the two jobs' "Run backend tests" step
times), or after adding or removing a large slow test module. Use the CI runner's timings, not a
local run (a Windows laptop's relative timings differ: UMAP/numba and the migration tests are much
slower on the runner). Every shard runs with `--store-durations`, and the gate merges them into the
artifact **`backend-test-durations`** (`scripts/ci/merge_test_durations.py`):

```powershell
gh run download <run id> -n backend-test-durations -D $env:TEMP\durations
Copy-Item $env:TEMP\durations\merged-test-durations.json backend\.test_durations
git add backend/.test_durations; git commit -m "Tests: refresh shard durations"
```

A local refresh also works (`python -m pytest -q -p no:cacheprovider -m "" --store-durations
--durations-path .test_durations` from `backend/`), but it balances for your machine.

Current split (durations from CI run 46142037864, 2026-11-28; 948 tests, 118 s of test time under
coverage): shard 1 = 467 tests / 59 s (`app/features/analysis` ... part of
`work_items/tests/test_push_idempotency.py`, incl. `test_cluster_discovery.py` 24 s), shard 2 = 481
tests / 59 s (the rest of `work_items`, `workspaces`, `app/infrastructure`, `app/tests`:
`test_route_roles.py` 19 s, `test_migrations.py` 9 s, `test_workspace_isolation.py` 5 s). The two
modules with module-scoped fixtures (`test_api_contract.py`, `test_workspace_isolation.py`) are in
shard 2.

## E2E only on relevant changes

`e2e.yml` and `e2e-real.yml` start with a `changes` job (`scripts/ci/relevant-changes.sh`, plain
`git diff` of the PR's merge commit against its base). On a pull request the browser job runs only
when it changes `saramsa-ai/**`, `backend/app/**`, `backend/alembic/**`, `backend/requirements*.txt`,
a `Dockerfile*`, the workflow or the script (`e2e-real` also `backend/eval/**`); `*.md` never counts.
Otherwise the job is skipped, which a required check treats as passing. Pushes, manual runs and
release calls always run. There is no workflow-level `paths:` filter on purpose: a required check
whose workflow never starts blocks the merge.

## Running the real suites by hand

```powershell
# backend/ - Azure settings in the environment (AZURE_OPENAI_ENDPOINT / _API_KEY / _DEPLOYMENT)
python eval/preflight.py
python eval/prompt_regression.py --check
$env:REAL_API_URL = "https://staging-api..."; $env:REAL_EMAIL = "..."; $env:REAL_PASSWORD = "..."
python -m pytest eval/real_api -m real_llm -v -p no:cacheprovider     # ~6 min, ~$0.16

# saramsa-ai/
$env:REAL_BASE_URL = "https://staging..."   # plus REAL_API_URL / REAL_EMAIL / REAL_PASSWORD
npm run test:e2e:real                                                  # ~1 min, ~$0.015
```

Both real suites create a temporary workspace (fresh monthly quotas) and delete it when they end.

## Configuration

GitHub (Settings → Secrets and variables → Actions):

- secrets: `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_DEPLOYMENT`,
  `REAL_E2E_PASSWORD`; optional `AZURE_OPENAI_API_VERSION`, `HEALTH_LLM_TOKEN`
- variables: `STAGING_API_URL`, `STAGING_APP_URL`, `REAL_E2E_EMAIL` (a dedicated staging account
  that may create workspaces)

Without them, the PR-time real jobs are skipped with a notice (forks never receive secrets);
the release gate fails instead, so a release never passes on a skipped check.

On the API: `HEALTH_LLM_TOKEN` enables the opt-in `GET /health/llm` deep probe (one tiny real
completion, cached for `HEALTH_LLM_CACHE_SECONDS`, behind the `X-Health-Token` header). The
default `/health/live` and `/health/ready` never call the model.
