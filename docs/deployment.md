# Deployment: CI/CD for the Saramsa v1 app

How code gets from a pull request to production: environments, pipelines, the configuration
the owner sets up once, the release process and the rollback runbook. Everything here is code in
`.github/workflows/`, `scripts/ci/` and `infra/aca/`.

## Architecture

```
                     GitHub (saramsadev-dev/Saramsa)
   PR -> master|staging            push staging                    tag v1.2.3 / dispatch
   ───────────────────            ─────────────                   ──────────────────────
   test.yml  e2e.yml              deploy-staging.yml               promote.yml
   ai-quality.yml                  ├ test.yml (reusable)            ├ resolve: tag -> sha, needs
   (+ migration safety,            ├ _build-images.yml                │  deploy/staging + digests
    N-1 compatibility)             │   :<sha> -> Docker Hub          ├ _deploy.yml  [env production,
                                   └ _deploy.yml [env staging]       │   required reviewers]
                                                                     └ tag images :v1.2.3
                                         │                                 │
            Docker Hub  saramsa/saramsa-api@sha256:…  saramsa/saramsa-worker@sha256:…
                                         │                                 │
   ┌──────────── Azure, resource group per environment (infra/aca/main.bicep) ─────────────┐
   │  Container Apps environment ── Log Analytics                                          │
   │   ├ migrate (job)  python -m app.cli migrate   ← run ONCE per deploy, before rolling │
   │   ├ api            gunicorn :8000, ingress, probes /health/live (+ startup ?deep=1)   │
   │   └ worker         python -m app.worker, no ingress, Hatchet health server :8000      │
   │  Key Vault ← managed identity (secrets as Key Vault references)                       │
   └───────────────────────────────────────────────────────────────────────────────────────┘
        │ DATABASE_URL                        │ HATCHET_CLIENT_TOKEN
   Neon (free plan, one account, two projects)  Hatchet Cloud: tenant per environment
     saramsa-prod     default branch + pre-<version> restore points (newest 3)
     saramsa-staging  default branch, empty schema + demo seed, no restore points

   Vercel (saramsa-ai/): deployed by the pipeline AFTER the API is healthy
     staging    -> preview deployment + staging alias, NEXT_PUBLIC_API_BASE_URL = staging API
     production -> vercel deploy --prod,            NEXT_PUBLIC_API_BASE_URL = production API
```

## Environments

| | Local | Staging | Production |
|---|---|---|---|
| Branch / trigger | any | push to `staging` | tag `v*` on a staging commit (or dispatch) |
| GitHub Environment | - | `staging` (no reviewers) | `production` (required reviewers) |
| API + worker | `honcho start` | Container Apps, RG `vars.AZURE_RESOURCE_GROUP` | Container Apps, its own RG |
| API min replicas | - | 0 (scale to zero) | 1 |
| Worker min replicas | - | 1 | 1 |
| `ENVIRONMENT` | `local` | `staging` | `production` |
| Database | local Postgres | Neon project `saramsa-staging` (default branch) | Neon project `saramsa-prod` (default branch) |
| Data | anything | empty schema + `seed-demo` (synthetic) | real |
| Restore point | - | - | Neon branch `pre-<version>` before every migration; newest 3 kept |
| Hatchet | inline jobs | Hatchet Cloud tenant `saramsa-staging` | tenant `saramsa-production` |
| Frontend | `npm run dev` | Vercel preview + `vars.VERCEL_STAGING_ALIAS` | Vercel production |
| Images | - | `:<git-sha>` by digest | the same digest, also tagged `:v1.2.3` |

Today's production (until the cutover below) is still App Service: `saramsa-api-prod`,
`saramsa-celery-prod-2` in resource group `saramsa`, deployed from `master` by the legacy
workflows.

## Workflows

| File | Trigger | What it does |
|---|---|---|
| `test.yml` | PR to `master`/`staging`, push to `master`, `workflow_call` | frontend (lint, contract, vitest), backend (pytest + diff-cover), secret scan, **migration safety**, **previous release compatibility** |
| `e2e.yml` | PR to `master`/`staging`, push to `master`, manual | Playwright against API + app |
| `ai-quality.yml` | PRs touching AI code (to `master`/`staging`), nightly, manual | offline AI tests; live benchmark nightly |
| `deploy-staging.yml` | push to `staging`, manual | tests -> build once -> deploy staging -> `deploy/staging` status |
| `promote.yml` | tag `v*`, manual (`version`) | deploy the staging-verified digests to production, then tag `:vX.Y.Z` |
| `rollback.yml` | manual (`version`, `environment`) | redeploy API + worker to an earlier release, no migrations |
| `_build-images.yml` | reusable | API + worker images `:<sha>`, digests as commit statuses |
| `_deploy.yml` | reusable | restore point, migrations, roll, health, smoke, auto-revert, Vercel |
| `ai-autofix.yml` | failed push runs on master/staging | uploads failure context (read-only, see Security) |
| `legacy-appservice-api.yml`, `legacy-appservice-worker.yml` | push to `master` | **legacy** App Service deploys, until the cutover |

A push to `staging` starts only `deploy-staging.yml` (the tests run inside it through
`workflow_call`; the legacy workflows only react to `master`).

**Concurrency.** Test and build jobs: `cancel-in-progress: true` per ref (a newer push cancels
them). Deploy jobs: group `deploy-staging` / `deploy-production`, `cancel-in-progress: false`
(deploys queue; a migration or roll is never cancelled half-way; GitHub keeps only the newest
pending run). Every job has `timeout-minutes`.

### What one deploy does (`_deploy.yml`)

One job, so production needs one approval and holds the environment lock throughout:

1. Check configuration (fails early, naming any missing var/secret).
2. Azure login (OIDC, no stored credentials).
3. Record the images and `RELEASE` running now (for the revert).
4. Production only: **Neon restore point**, branch `pre-<version>` of the production branch,
   then **prune**: older `pre-*` branches are deleted, keeping the newest 3
   (`scripts/ci/neon_prune_restore_points.py`; never the default branch or a branch not named
   `pre-*`; an API error is a warning, never a failed deploy). Staging takes no restore points.
5. **Migrations**: point the `migrate` job at the new API image and start ONE execution; wait for
   `Succeeded`. On failure the workflow stops: nothing was rolled, the old release keeps serving.
6. Roll the API, then the worker (`az containerapp update --image <repo>@sha256:...`, `RELEASE`
   env var = version) and wait until each new revision is provisioned and healthy (ACA only moves
   traffic to a revision that passes its probes).
7. `/health/ready?deep=1` (always queries the database) through the public URL, then
   `scripts/ci/smoke.sh` (health, 401 on an anonymous
   `/api/v1/me`, and with `SMOKE_EMAIL`/`SMOKE_PASSWORD`: login, `/me`, `/workspaces`; read-only).
8. Any failure in 6-7: **auto-revert** both apps to the images from step 3 and re-check health.
   Code only; the schema is never downgraded.
9. Frontend to Vercel (only now that the API is healthy). A failed frontend deploy does not revert
   the backend (the backend is backward compatible; the old frontend keeps serving).
10. Commit status `deploy/<environment>` = success.

The containers start with `RUN_MIGRATIONS_ON_STARTUP=false` (set by the Bicep), so
`backend/startup.sh` goes straight to gunicorn. App Service (legacy) keeps the default `true`.

## GitHub configuration

### Environments (Settings -> Environments)

| Environment | Protection | Deployment branches and tags |
|---|---|---|
| `staging` | none | branch `staging` |
| `production` | **Required reviewers** (at least 1, e.g. the product owner + a tech lead); "Prevent self-review" on; optional wait timer | tags `v*` (and branch `staging` for manual promote/rollback dispatches) |

Reviewers are configured in the GitHub UI only; the workflows simply reference the environment.
Rollbacks of production use the same environment, so they need the same approval: keep at least
two reviewers reachable (see Open decisions).

### Repository variables (Settings -> Secrets and variables -> Actions -> Variables)

| Variable | Default when unset | Purpose |
|---|---|---|
| `DOCKERHUB_NAMESPACE` | `saramsa` | Docker Hub namespace |
| `API_IMAGE_NAME` | `saramsa-api` | API repository |
| `WORKER_IMAGE_NAME` | `saramsa-worker` | worker repository |
| `BASE_IMAGE_NAME` | `saramsa-api-base` | dependency base image repository |
| `VERCEL_CLI_VERSION` | `39` | Vercel CLI version for `npm i -g vercel@...` (pin an exact version) |
| `LEGACY_APPSERVICE_DEPLOY` | (enabled) | set to `disabled` to stop the legacy App Service workflows |

### Repository secrets

| Secret | Purpose |
|---|---|
| `DOCKERHUB_USERNAME`, `DOCKERHUB_TOKEN` | push/re-tag images (already used by the legacy workflows). Use an access token scoped to the `saramsa/*` repositories, read/write. |


**Docker Hub (kept for now; ACR is a later, small switch).** The `saramsa/*` repositories hold the
backend code, so they must be **private**:

- **Pull login for Container Apps:** set `registryUsername` in `infra/aca/staging.bicepparam` and
  `production.bicepparam` to the Docker Hub account, and store a **read-only** Docker Hub access token
  in each environment's Key Vault as secret `dockerhub-token` (`main.bicep` wires it as the apps'
  registry credential). Keep it separate from the read-write `DOCKERHUB_TOKEN` GitHub uses to push.
- **Retention:** every commit pushes a 1.4-2.3 GB image tagged `:<git-sha>`. Prune old `:<git-sha>`
  tags periodically, but **never delete `v*` tags**: `rollback.yml` redeploys them.
- Tags, digests, promote re-tagging and rollback work the same on Docker Hub and ACR.
| `AZUREAPPSERVICE_*` (existing) | legacy App Service workflows only |
| `AZURE_OPENAI_*` (existing) | `ai-quality.yml` live run |

### Environment variables (same names in `staging` and `production`)

| Variable | Example (staging) | Purpose |
|---|---|---|
| `AZURE_RESOURCE_GROUP` | `saramsa-staging` | resource group of the Container Apps |
| `ACA_API_APP` | `saramsa-api-stg` | API container app |
| `ACA_WORKER_APP` | `saramsa-worker-stg` | worker container app |
| `ACA_MIGRATE_JOB` | `saramsa-migrate-stg` | migration job |
| `API_BASE_URL` | `https://api-staging.saramsa.ai` | health/smoke target, and `NEXT_PUBLIC_API_BASE_URL` of the frontend build |
| `FRONTEND_URL` | `https://staging.saramsa.ai` | shown as the environment URL |
| `VERCEL_STAGING_ALIAS` (staging only) | `staging.saramsa.ai` | domain aliased to each staging deployment |
| `NEON_PROJECT_ID` | `divine-surf-07878104` (saramsa-staging) / `divine-salad-36519208` (saramsa-prod) | the environment's own Neon project (production: restore points + pruning; staging: documentation only, no API calls) |
| `NEON_PARENT_BRANCH_ID` (production, optional) | `br-...` | production branch id; default = the project's default branch. Never pruned |

### Environment secrets

| Secret | staging | production | Purpose |
|---|---|---|---|
| `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID` | yes | yes | OIDC login (`azure/login@v2`); one app registration per environment recommended |
| `VERCEL_TOKEN`, `VERCEL_ORG_ID`, `VERCEL_PROJECT_ID` | yes | yes | Vercel CLI (may also be repository secrets if both environments use the same project) |
| `NEON_API_KEY` | - | yes | create `pre-<version>` branches and delete older ones. A Neon API key acts on every project of the account; only `production` holds one |
| `SMOKE_EMAIL`, `SMOKE_PASSWORD` | recommended | optional | a dedicated smoke-test account (never a real user) for the signed-in smoke checks |

Application secrets (database URL, `SECRET_KEY`, Hatchet token, Azure OpenAI key, ...) are NOT
GitHub secrets: they live in each environment's Key Vault and reach the containers as Key Vault
references (`infra/aca/*.bicepparam`, `secretEnv`).

## First-time setup

Do staging end to end first; production is the same with its own names.

### 1. Azure

1. Resource groups: `az group create -n saramsa-staging -l southeastasia` (and `saramsa-production`, same region). Southeast Asia (Singapore) sits next to the Neon projects (AWS `ap-southeast-1`), so every query stays in-region.
   Keep them separate from the legacy `saramsa` group.
2. OIDC identity for GitHub (per environment): an Entra app registration (or user-assigned
   identity) with a **federated credential**: issuer `https://token.actions.githubusercontent.com`,
   subject `repo:saramsadev-dev/Saramsa:environment:staging` (resp. `:environment:production`),
   audience `api://AzureADTokenExchange`. The existing `AZUREAPPSERVICE_*` registration can be
   reused by adding these federated credentials, but a separate one per environment means staging
   credentials can never touch production.
3. Least-privilege role for that identity: **Contributor on its resource group only**
   (`containerapp update`, `job start/update`, `revision show`). It needs no Key Vault data access.
4. Infrastructure, phase 1 (by an admin with Owner/User Access Administrator on the RG, because
   the template creates a role assignment):
   ```
   DEPLOY_APPS=false az deployment group create -g saramsa-staging \
     -f infra/aca/main.bicep -p infra/aca/staging.bicepparam
   ```
5. Secrets into the vault (output `keyVaultName`); the admin needs "Key Vault Secrets Officer":
   ```
   az keyvault secret set --vault-name <kv> -n database-url --file <(printf %s "$NEON_STAGING_URL")
   az keyvault secret set --vault-name <kv> -n secret-key --value "$(openssl rand -hex 32)"
   az keyvault secret set --vault-name <kv> -n hatchet-client-token --file <(printf %s "$TOKEN")
   # ...every secretName in the .bicepparam
   ```
6. First images: run the staging pipeline once (`deploy-staging.yml`, it fails at "Record the
   running release" because the apps don't exist yet, but the build job has pushed the images),
   or build locally. Take the digests from the run summary.
7. Phase 2:
   ```
   API_IMAGE=docker.io/saramsa/saramsa-api@sha256:... WORKER_IMAGE=docker.io/saramsa/saramsa-worker@sha256:... \
     az deployment group create -g saramsa-staging -f infra/aca/main.bicep -p infra/aca/staging.bicepparam
   ```
   Then run the migration job once by hand
   (`AZURE_RESOURCE_GROUP=saramsa-staging scripts/ci/aca.sh migrate saramsa-migrate-stg <api image>`).
8. Custom domain for the API (`api-staging.saramsa.ai`): `az containerapp hostname add` + `bind`
   with a managed certificate (CNAME to the app's FQDN, TXT `asuid`). Set `API_BASE_URL` to it.
9. Later re-runs of the Bicep must pass the images that are running (see the header of
   `infra/aca/main.bicep`), or they redeploy the template's images.

### 2. Neon (free plan)

The team uses Neon's **free plan**. Its limits are **per project** (at the time of writing:
100 CU-hours of compute per month, 1 GB of storage, 10 branches, ~6 hours of
point-in-time history), so staging and production are **two projects in one Neon account**:
staging can never eat production's compute hours, storage or branch slots.

| Project | Branches | Data | Restore points |
|---|---|---|---|
| `saramsa-prod` | default branch (production) + `pre-<version>` | real | before every production migration; the newest 3 are kept |
| `saramsa-staging` | default branch only | empty schema (migrations) + anonymised demo seed | none |
| `saramsa-dev` (`weathered-mountain-53417460`) | `main` (default, empty) + per-developer branches (e.g. `dev`) | developers' own test data | none; not used by the pipeline |

1. Both projects exist (created 2026-11-28 in the Neon org **Saramsa**, `org-lively-tooth-99508927`, region **AWS ap-southeast-1 (Singapore)**, Postgres 18): `saramsa-staging` = `divine-surf-07878104`, `saramsa-prod` = `divine-salad-36519208`, each with default branch `main`. To recreate: `neon projects create --org-id org-lively-tooth-99508927 --name <name> --region-id aws-ap-southeast-1 --pg-version 18`. Keep the Container Apps in the same region. In each, copy the **pooled**
   connection string of the default branch (host `...-pooler...neon.tech`) into that
   environment's vault as `database-url`. The app derives the direct endpoint for migrations
   itself (`app.core.db.direct_database_url`).
2. GitHub: `vars.NEON_PROJECT_ID` in **each** environment (the staging one is informational;
   the pipeline never calls Neon for staging). `secrets.NEON_API_KEY` in `production` only
   (Account settings -> API keys). Optional `vars.NEON_PARENT_BRANCH_ID` in production.
3. **Staging data is synthetic, never a copy of production.** The first staging deploy runs the
   migrations on the empty project; then seed it once (Container Apps job or a local shell with
   the staging `DATABASE_URL`):
   ```
   DEMO_PASSWORD=... python -m app.cli seed-demo        # demo@saramsa.example, idempotent
   ```
   It creates a demo user (not an admin) owning "Demo workspace" with "Demo project" and 12
   invented feedback comments; it is refused when `ENVIRONMENT=production`. Accounts for the
   smoke test and the real-AI suites (`SMOKE_EMAIL`, `REAL_E2E_EMAIL`) are made with
   `create-admin` or an invite, also never real users. To start over, reset the staging branch
   in the Neon console (or drop and recreate the project), redeploy (migrations) and seed again.
4. **Restore points** (production only): `scripts/ci/neon-restore-point.sh` creates
   `pre-<version>` from the production branch right before migrating; then
   `scripts/ci/neon_prune_restore_points.py --keep 3` deletes older `pre-*` branches. With the
   default branch that is at most 4 of the 10 branches, leaving room for ad-hoc branches. The
   prune step only ever deletes branches named `pre-*` that are not the default, primary,
   protected or `NEON_PARENT_BRANCH_ID` branch, never the one just created, and its errors are
   warnings (`continue-on-error`): a failed delete leaves the branch for the next run or the
   console. If creating the restore point itself fails (e.g. the branch limit is reached by
   hand-made branches), the deploy stops before migrating: delete branches in the console and
   re-run.
5. **Keep the compute asleep when idle** (the free plan's CU-hours are the scarce resource;
   Neon suspends a compute after ~5 idle minutes and wakes it on the next query):
   * Probes: liveness and readiness use `/health/live`, which never touches the database; only
     the startup probe (once per replica start) and the pipeline's post-deploy check call
     `/health/ready?deep=1`. Plain `/health/ready` (external monitors, older scripts) reuses a
     successful check for `HEALTH_DB_CACHE_SECONDS` (default 300) and reports `"cached": true`;
     failures are never cached. Do not point an uptime monitor at `?deep=1`; even plain
     `/health/ready` every few minutes wakes the database every 5 minutes.
   * Connection pool: SQLAlchemy's `pool_pre_ping` and `pool_recycle` (300 s) act only when a
     connection is checked out, so an idle app sends no queries. But an idle pool keeps up to
     `DB_POOL_SIZE` connections open, which may keep the compute from suspending. Both
     bicepparams therefore set `DB_NULL_POOL=true`: each session opens a connection to Neon's
     pooler and closes it at the end (a few ms extra per request in the same region). Set it
     to `false` (and size `DB_POOL_SIZE`) on a paid plan with an always-on compute.
   * The worker only queries the database while it runs a job (no cron/polling jobs).
6. **Free-plan risks** (accepted for now; revisit before real customer load):
   * **Compute suspension when CU-hours run out**: when a project uses its monthly CU-hours, Neon
     suspends its compute until the next month: the API answers 503 on everything that reads
     the database. Staging and production are separate projects, so staging cannot cause this
     for production. Watch Neon's usage page (and set its usage email alerts); production is
     the reason to move to the Launch plan first.
   * **Cold starts**: the first query after an idle period waits for the compute to start
     (typically 0.5-2 s, occasionally more). Combined with the staging API scaling to zero, a
     first request to staging can take several seconds. The startup probe allows 15 s per try.
   * **Short history (~6 h)**: point-in-time restore only reaches back a few hours; the
     `pre-<version>` branches are the only older restore points, and only the newest 3 exist.
     They are not backups: they live in the same project. Take a `pg_dump` before risky
     migrations or schedule one (follow-up).
   * **Storage limit**: restore points keep pages that diverge from the default branch; many
     large migrations in a row can push the project towards its storage limit. Pruning to 3
     bounds this.
   * No SLA on the free plan.

### 3. Hatchet Cloud

1. One tenant per environment (`saramsa-staging`, `saramsa-production`) so staging jobs never
   reach production workers.
2. In each tenant create an API token; store it as `hatchet-client-token` in that environment's
   vault. The worker registers itself; there is no workflow config to deploy.
3. Worker health: `HATCHET_CLIENT_WORKER_HEALTHCHECK_ENABLED=true` on port 8000 (image default
   and Bicep); the Container Apps startup and liveness probes call `/health`.

### 4. Vercel

1. Project settings: Root Directory `saramsa-ai`, framework Next.js. The pipeline runs
   `vercel pull/build/deploy --prebuilt` from the repository root with `VERCEL_ORG_ID` /
   `VERCEL_PROJECT_ID`, so the project must exist and be linked to the repository.
2. Environment variables in Vercel: `NEXT_PUBLIC_API_BASE_URL` for Production (production API)
   and for Preview on branch `staging` (staging API). The pipeline also sets it during the build.
3. Staging domain (`staging.saramsa.ai`) added to the project, not assigned to a branch; the
   pipeline aliases each staging deployment to it (`vars.VERCEL_STAGING_ALIAS`).
4. **Disable Vercel's Git auto-deploy for the pipeline branches** so FE and BE ship together:
   `saramsa-ai/vercel.json` sets `git.deploymentEnabled.staging = false`. At the cutover add
   `"master": false` (or the production branch) there too; until then master keeps deploying
   through Vercel's Git integration as today. Pull-request previews stay on.
5. Token: an Access Token scoped to the team (`VERCEL_TOKEN`), plus `VERCEL_ORG_ID` and
   `VERCEL_PROJECT_ID` from `.vercel/project.json` after `vercel link`.

### 5. GitHub

1. Environments `staging` and `production` with the variables/secrets above; required reviewers
   on `production`.
2. Branch protection on `staging` and `master`: require the checks of `Tests` (Frontend tests,
   Backend coverage gate, Secret scan, Migration safety, Previous release compatibility) and `E2E`
   (Playwright (chromium); skipped, i.e. passing, when a PR changes nothing it tests). The backend
   runs as `Backend tests (1/2)` / `(2/2)`; the coverage gate fails when either shard fails, so
   requiring the gate is enough (requiring the shards too is fine).
3. Tag protection (rulesets): only maintainers may create `v*` tags.
4. Run `scripts/ci/verify-action-pins.sh` once to confirm the pinned action SHAs (see Security).

## Release process

1. Merge PRs into `staging` (CI green). Each merge deploys to staging automatically.
2. Check staging (smoke runs automatically; do a manual pass of the release's features).
3. Tag the commit that is live on staging and push the tag:
   ```
   git fetch origin && git tag -a v1.4.0 <sha> -m "v1.4.0" && git push origin v1.4.0
   ```
   (or Actions -> Promote to production -> Run workflow with `version: v1.4.0` for an existing tag).
4. `promote.yml` checks the commit is on `staging` and has `deploy/staging = success`, then
   waits for a `production` reviewer. On approval: restore point `pre-v1.4.0`, migrations,
   roll, health + smoke, auto-revert on failure, Vercel `--prod`, then tags `:v1.4.0` in Docker Hub.
5. Merge `staging` into `master` after the release (master mirrors production once the legacy
   App Service is gone).

Versions follow semver; a hotfix is a PR into `staging` like any other change (tag `v1.4.1`).

## Migrations: expand / contract

Migrations run before the new code and the previous release keeps running on the new schema
(during the roll, after an auto-revert, after a rollback). So:

* **Expand** (any release): add tables, add nullable columns or NOT NULL columns with a
  `server_default`, add indexes, backfill data. Old code ignores what it doesn't know.
* **Contract** (a later release, once no running or rollback-target release reads the old shape):
  drop or rename columns/tables, tighten NOT NULL, change types. A rename is
  add-new + dual-write + backfill (release N), switch reads (N+1), drop old (N+2).
* CI enforces it: `Migration safety` (`scripts/ci/check_migration_safety.py`) fails a PR whose new
  or changed migration's `upgrade()` drops/renames a table or column, changes a type, or adds NOT
  NULL without a server default, unless the file contains
  `# contract-migration: approved` with a comment explaining why it is safe now. Two
  already-applied migrations (`drop_schedules_digests`, `drop_insight_reviews_rules`) would be
  flagged; the check only looks at migrations a change adds or modifies.
* `Previous release compatibility` (N-1): when the migrations changed since the newest `v*` tag,
  CI migrates a fresh database with the PR's migrations, then checks out that tag and (a) compares
  its SQLAlchemy models with the live schema (`scripts/ci/check_schema_compat.py`: a mapped table
  or column that disappeared, or an unknown NOT NULL column without default, fails), (b) boots its
  API, creates an account through its CLI and runs the smoke test against it. Green and skipped
  while there is no tag or the migrations are unchanged.
* **Full N-1 test suite (designed, not automated):** the previous tag's pytest suite builds its
  schema with `create_all` (`app/conftest.py`), so it cannot run unchanged against a migrated
  database. To run it: add a `TEST_SCHEMA=migrated` switch to `conftest._schema` that skips
  DROP/`create_all` and only truncates; ship it in a release; from then on a CI job can check out
  the previous tag's tests, run `python -m app.cli migrate` with the new migrations and run
  `pytest` with `TEST_SCHEMA=migrated`. Cost: one extra backend test run (~10 min) per PR that
  touches migrations.
* Never downgrade automatically. `alembic downgrade` is not part of any workflow.

## Rollback runbook

Decide by symptom; act in this order.

1. **Deploy failed** (migration, health or smoke): nothing to do, the pipeline already stopped
   (migration) or reverted the apps. Read the run summary, fix forward.
2. **Bad release in production, schema fine** (the usual case) - roll code back by tag:
   Actions -> **Rollback** -> `version: v1.3.2`, `environment: production` -> approve.
   It redeploys the API and worker to `:v1.3.2` by digest (no migrations), waits for health and
   smoke. Then roll the frontend back in Vercel: Deployments -> the previous production
   deployment -> **Instant Rollback** (or `vercel rollback <url> --token ...`). The next promote
   re-enables automatic production assignment.
   Works because of expand/contract: v1.3.2 runs on the newer schema.
3. **Only the frontend is bad**: Vercel Instant Rollback alone.
4. **Staging**: the same Rollback workflow with `environment: staging` and a commit sha or tag.
5. **Data corrupted by a migration or a bug (last resort, manual)** - Neon restore point:
   * Every production deploy created branch `pre-<version>` right before migrating; only the
     newest 3 are kept, and Neon's own point-in-time history on the free plan is ~6 hours.
   * Restoring loses every write made after that point. Get the product owner's decision first;
     announce downtime; disable writes (scale the API to 0, stop the worker:
     `az containerapp update -n <app> -g <rg> --min-replicas 0 --max-replicas 0`).
   * Either restore the production branch from the restore point (Neon console -> Branches ->
     production -> Restore -> from branch `pre-<version>`; Neon keeps a backup branch of the
     state before the restore), or point `database-url` in Key Vault at a new branch created from
     `pre-<version>` and restart the revisions.
   * Roll the code back to the release that matches that schema (step 2), bring the apps back,
     smoke test, and reconcile lost writes from the backup branch if needed.
   * Postmortem; never automate this path.

## Security

* `permissions:` is declared on every workflow (default `contents: read`) and widened per job only
  where needed: `id-token: write` (Azure OIDC) and `statuses: write` (deploy/image statuses) on the
  build and deploy jobs. No workflow has `contents: write`.
* Azure login is OIDC (`azure/login@v2` with federated credentials); no client secrets.
* Third-party actions are pinned to full commit SHAs with the version as a comment:
  `actions/checkout` v4.2.2, `actions/setup-python` v5.3.0, `actions/setup-node` v4.1.0,
  `actions/upload-artifact` v4.4.3, `actions/cache` v4.1.2, `actions/github-script` v7.0.1,
  `azure/login` v2.2.0, `docker/login-action` v3.3.0. The SHAs were filled in from the known
  release commits without network access: **run `scripts/ci/verify-action-pins.sh` before
  merging** and let Dependabot (`github-actions` ecosystem) keep them current.
  The script covers every file in `.github/workflows/` (and `.github/actions/`, if added): it fails
  on any third-party `uses:` that is not SHA-pinned, then checks each SHA against its tag with
  `git ls-remote`. The `Secret scan` job of `test.yml` runs the offline half
  (`verify-action-pins.sh --offline`) on every PR, so a new unpinned action fails CI.
  Actions with no pin yet are listed in `UNPINNED_TODO` in the script (currently none: the
  real-AI workflows' `@v4`/`@v5` references now use the same pins as the rest).
* No docker/build-push or setup-buildx actions: images are built with the runner's `docker` CLI.
* Containers run as uid 10001 (`USER 10001:10001` in `Dockerfile.api` and `Dockerfile.worker`);
  the code is root-owned and read-only for that user, bytecode is compiled at build time,
  `NUMBA_CACHE_DIR=/tmp/numba-cache`. Verified locally: API boots, migrates and serves; worker
  imports and starts (fails only on the missing Hatchet token).
* Images are deployed by digest; `:latest` is never deployed by the new pipeline.
* `ai-autofix.yml` (changed): it ran on `workflow_run` - which executes in the default branch's
  context with secrets, also for runs triggered by fork PRs - with `contents: write` and
  `pull-requests: write`, and checked out the failing run's `head_sha` (possibly an untrusted fork
  commit) with that token persisted in `.git/config`. Nothing used the checkout or the write
  scopes. Now: `contents: read` + `actions: read`, no checkout, and it only runs for failed
  **push** runs of this repository's `master`/`staging` (not PR runs, not forks), or manually.
* TODO:
  * pin `python:3.11-slim` by digest in `Dockerfile.api-base` (and have Dependabot `docker` bump it);
  * pin `vars.VERCEL_CLI_VERSION` to an exact version;
  * pin `postgres:16-alpine` service images by digest;
  * add Dependabot config for `github-actions`, `docker`, `pip`, `npm`;
  * image scanning (Trivy/Grype) in `_build-images.yml` and signing (cosign) once ACR is used;
  * move Docker Hub -> ACR with the managed identity's `AcrPull` (no registry password at all).

## Django -> v1 cutover checklist

The v1 backend replaces the Django backend that `master` deploys to App Service today. Saramsa
is not live yet, so this is a go-live, not a data migration: no user data moves across.

Before
- [ ] Staging on Container Apps green for at least a week of normal use; e2e and smoke green.
- [ ] Production Container Apps environment created (phases 1-2), Key Vault filled, custom domain
      `api.saramsa.ai` (or a new host) bound, Hatchet production tenant, Neon production branch.
- [x] **No data migration.** Saramsa is not live yet (decided 2026-11-28), so production starts
      empty on `saramsa-prod`; the first production deploy builds the schema with migrations.
- [ ] Stripe webhook endpoint, Slack OAuth redirect URI, email sender, OAuth callback URLs updated
      for the new API host (`backend/docs/api-migration.md`).
- [ ] Rehearse the whole cutover on staging, including the rollback.
- [ ] Announce a freeze window; no merges to `master`/`staging` during it.

During (freeze window)
- [ ] Put the Django app in maintenance / read-only mode (stop the Celery worker, block writes).
- [ ] Keep the old database **read-only** and untouched (Neon: protect the branch or revoke
      write grants); it is the fallback.
- [ ] Promote the first release (`v1.0.0`) onto the empty `saramsa-prod`.
- [ ] Switch DNS / the frontend's `NEXT_PUBLIC_API_BASE_URL` to the new API; Vercel `--prod` deploy
      comes from the promote.
- [ ] Smoke test as real users (login, project, upload, analysis, work items, push).

Fallback (until the window closes): point DNS / the frontend back at App Service and the old
database; nothing was written to it.

After
- [ ] Set `vars.LEGACY_APPSERVICE_DEPLOY=disabled`; add `"master": false` to
      `saramsa-ai/vercel.json` if master still auto-deploys.
- [ ] After a stable period: delete `legacy-appservice-*.yml`, the legacy `infra/*.bicep`, the App
      Service apps and plan, and archive the Django database.
- [ ] Decide what `master` means from now on (mirror of production, or retire it in favour of
      `staging` + tags).

## Open decisions

1. **Staging data** (decided): a separate Neon project with an empty schema and the synthetic
   `seed-demo` data; never production data.
2. **`ENVIRONMENT=staging`** (decided, implemented): `app.core.config` accepts `staging`.
   `Settings.is_deployed` (staging or production) guards everything security-related: a
   `SECRET_KEY` is required, `LLM_PROVIDER=fake` is refused, the interactive API docs are off
   (unless `API_DOCS_ENABLED=true`). `Settings.is_production` is used only where the two must
   differ (`seed-demo` is refused in production). Caveat: a release older than this change
   rejects `ENVIRONMENT=staging` at startup, so never roll staging back to such a release
   (staging's first release already contains it).
3. **Approvals for rollbacks**: production rollbacks currently need a `production` reviewer.
   Alternative: a separate `production-rollback` environment with a shorter reviewer list.
4. **Docker Hub vs ACR**: kept Docker Hub for now (public pulls, no registry secret). ACR would
   remove the Docker Hub token from GitHub and let the managed identity pull.
5. **Same or separate Azure subscription / OIDC identity per environment** (recommended: separate
   identity, same subscription is fine).
6. **Who merges `staging` -> `master`** and when, after the cutover.
7. **Vercel projects**: one project with preview-for-staging (implemented) vs. a separate staging
   project (then `VERCEL_PROJECT_ID` differs per environment, already supported as environment
   secrets).
