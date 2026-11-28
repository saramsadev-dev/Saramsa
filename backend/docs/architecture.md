# Saramsa backend architecture

The backend is a FastAPI application organised by feature. Each feature slice
owns its tables, business logic and HTTP endpoints. A Hatchet worker runs the
long jobs (analysis, syncs, pushes) from the same codebase.

## Layout

```
backend/app/
├── core/             shared foundations, no business logic, never imports features
│   ├── config.py     Settings (pydantic-settings, read from env / backend/.env)
│   ├── db.py         Base, TimestampMixin, engine, get_session, session_scope
│   ├── errors.py     AppError hierarchy + the JSON error handler
│   ├── schemas.py    ApiModel (camelCase JSON), Page[T]
│   ├── security.py   password hashing, JWT encode/decode
│   ├── rate_limit.py in-process sliding-window limiter
│   └── health.py     liveness + readiness routes
├── infrastructure/   adapters to external systems (LLM, email, storage, observability)
├── jobs/             JobRunner interface, Hatchet adapter, inline runner
├── features/<slice>/
│   ├── router.py     HTTP only: parse input, call the service, return a schema
│   ├── schemas.py    Pydantic request/response models
│   ├── service.py    business rules; the only layer that commits
│   ├── repository.py SQLAlchemy queries; returns model objects
│   ├── models.py     tables
│   ├── jobs.py       job handlers (optional)
│   └── tests/
├── main.py           API entry point (create_app)
└── worker.py         Hatchet worker entry point
```

## Dependency rules

1. Inside a slice: router → service → repository → models. Routers never query
   the database; repositories never commit.
2. Between slices: import only what a slice exports from its `__init__.py`
   (its public service functions and the dependencies such as `CurrentUser`).
   Never import another slice's repository or models.
3. `core`, `infrastructure` and `jobs` never import from `features`.
   When a lower slice must trigger work in a slice that depends on it, it exposes a
   registration hook instead of importing upward: e.g. `workspaces.on_workspace_delete(hook)`,
   which billing registers (from a `JOB_MODULES` module) to cancel the Stripe subscription.
4. Only `worker.py` and `jobs/hatchet.py` import the Hatchet SDK. Features
   enqueue work through `JobRunner` only.

## API conventions

- Every route lives under `/api/v1`. Paths are plural, kebab-case nouns with no
  trailing slash: `/api/v1/projects/{project_id}/analysis-runs`.
- JSON is camelCase on the wire and snake_case in Python. Every schema extends
  `ApiModel`, which sets the alias generator.
- A single resource is returned as the object itself. A list is returned as
  `Page[T]`: `{"items": [...], "total": n, "limit": l, "offset": o}`.
- Errors always look like
  `{"error": {"code": "not_found", "message": "...", "details": {...}}}`.
  Services raise `AppError` subclasses (`NotFound`, `Forbidden`, `Conflict`,
  `ValidationFailed`, `QuotaExceeded`, ...); the handler in `core/errors.py`
  turns them into responses.
- Auth: `Authorization: Bearer <access token>`. Access tokens last 1 hour and
  refresh tokens 7 days (HS256 JWT). Workspace-scoped routes take the active
  workspace from the `X-Workspace-Id` header and check membership.

## Database

- SQLAlchemy 2.0 (sync), Postgres. Every table has a UUID primary key and
  `created_at` / `updated_at` (`TimestampMixin`).
- Table names are plural snake_case nouns naming what one row is
  (see the naming reference in the revamp plan).
- API requests get one session per request through the `get_session`
  dependency. Services call `session.commit()`; anything uncommitted is rolled
  back when the request ends. Workers and scripts use `session_scope()`, which
  commits on success.
- Tables that belong to a project reference `projects.id` with `ondelete="CASCADE"`
  (and workspace-owned tables `workspaces.id`), so deleting a project or workspace is one DELETE.
- Alembic owns the schema in deployed environments. Tests build the schema
  from the models with `create_all`; `app/tests/test_migrations.py` checks that
  the migrations produce exactly that schema. After changing models, run
  `python -m alembic revision --autogenerate -m "..."` and review the file.
  `python -m app.cli migrate` applies migrations under a Postgres advisory lock;
  `startup.sh` runs it before the API starts.

## Jobs

- `JobRunner.enqueue(job_name, payload) -> job_id` is the only way features
  start background work. Payloads carry IDs, never customer content.
- Job handlers are plain functions registered with `@job("name")`. They must be
  idempotent: running one twice for the same payload has the same effect.
- `HatchetJobRunner` sends jobs to Hatchet (Cloud in deployed environments);
  `worker.py` registers every handler as a Hatchet task.
- `InlineJobRunner` runs the handler immediately in-process. Tests and local
  runs without Hatchet use it. `JOB_RUNNER=inline|hatchet` selects one.
- Job progress and results that users see are stored in our own tables
  (for example `analysis_runs.status`), never read back from Hatchet.
- No job runs on a schedule (no cron triggers, no Celery beat); every job is enqueued by a request
  or by another job.

## LLM calls

- Features call Azure OpenAI only through `app.infrastructure.llm`:
  `complete(prompt, context=...)` / `await acomplete(...)` for chat (returns
  `CompletionResult(text, usage, finish_reason)`) and `embed(texts, context=...)`.
  Never build an `openai` client in a feature: the shared circuit breaker and
  429 gate only protect calls that go through this module.
- Every call passes a `UsageContext(task_type=..., workspace_id=..., project_id=...,
  user_id=...)` naming who pays for it. Infrastructure never looks attribution up.
- Each request produces one `LlmCallRecord` (tokens, Decimal costs from
  `llm/pricing.py`, success/error) delivered to listeners registered with
  `register_usage_listener(fn)`. A feature that needs usage (billing writes
  `llm_usage`) registers its listener in a module listed in `JOB_MODULES` so both
  the API and the worker load it. Listeners run in the caller's thread and must
  be quick; their exceptions are logged, never raised.
- Billing's listener stores every call in `llm_usage` and adds its tokens to the
  workspace's `monthly_usage` (a context with only `project_id` is charged to the
  project's workspace).
- `LlmError` (502), `CircuitOpenError` (503) and `LlmEmptyResponse` are
  `AppError`s, so an unhandled one becomes a standard error response.

## Tests

- Tests run against a real Postgres (`TEST_DATABASE_URL`). Every table is
  emptied after each test (one batch of DELETEs; bcrypt runs at cost 4 via `PASSWORD_HASH_ROUNDS`).
- Tests exercise behaviour through the HTTP API or a service function and
  assert on responses and database state. Mock only third-party HTTP
  (Azure OpenAI, Jira, Asana, Stripe, ...), never our own code.

### API contract

- `saramsa-ai/src/lib/api-contract/backend-routes.json` lists every `METHOD /path` the app serves.
  `python backend/scripts/dump_api_routes.py` regenerates it; `app/tests/test_api_contract.py` fails
  while it is stale, so a route change regenerates it in the same commit.
- The frontend's `api-contract.test.ts` (vitest) scans `src/` for `apiRequest('<method>', endpoints.x.y(...))`,
  `fetch(buildApiUrl(endpoints...), {method})` and `axiosInstance.<method>(endpoints...)`, and fails when a
  call is not a backend route, or a backend route is neither called nor listed in
  `api-contract/allowlist.ts` (with a one-line reason).
- Type drift: `test_api_contract.py` compares the camelCase field names of the key response schemas
  (`RunOut`, `RunResults`/`Totals`, `ExtractionOut`, `WorkItemOut`/`Evidence`, `UserStoryOut`, `ProjectOut`,
  `UsageSummary`) with the hand-written types in `saramsa-ai/src/types/api.ts`. To generate the types
  instead: add `openapi-typescript` as a devDependency, run
  `npx openapi-typescript http://localhost:8000/api/v1/openapi.json -o src/types/openapi.gen.ts`
  (or from a `python -c "import json; from app.main import app; print(json.dumps(app.openapi()))"`
  dump in CI), re-export `components["schemas"]["RunOut"]` etc. from `api.ts`, and replace the
  field-name test with a CI step that regenerates the file and fails on `git diff --exit-code`.

### Isolation and roles

- `app/tests/test_workspace_isolation.py` and `test_route_roles.py` enumerate every route scoped to a
  project, a workspace or an integration account from `app.routes` (`app/tests/tenants.py`). A new
  route is covered automatically. A mutating project route is expected to need the editor role
  unless it is listed in `VIEWER_MAY` or `ADMIN_ONLY` (`test_route_roles.py`); a workspace-level
  mutation must be added to `WORKSPACE_MINIMUM` with its lowest allowed role. A new path parameter or
  request body may need an entry in `tenants.py` (`build_world` ids, `body`).

### Test helpers

`app/conftest.py` loads these fixtures for every test, so any slice can use them
without imports:

- `make_user(email=None, *, password=DEFAULT_PASSWORD, first_name, last_name,
  is_active=True, is_platform_admin=False) -> User` creates a committed user.
- `make_workspace(owner, name="Acme", description="") -> WorkspaceOut` creates a
  workspace with `owner` as its owner.
- `add_member(workspace_id, user, role="member")` puts a user straight into a
  workspace (`owner`/`admin`/`member`/`viewer`).
- `make_project(workspace_id, creator, name="Mobile app", description="") -> ProjectOut`
  creates a project; `creator` (a workspace owner/admin/member) becomes its owner.
- `add_project_member(project_id, user, role="viewer")` gives a workspace member a project
  role (`admin`/`editor`/`viewer`).

Plain functions for request headers (import them):

```python
from app.features.identity.tests.fixtures import DEFAULT_PASSWORD, auth_headers
from app.features.workspaces.tests.fixtures import workspace_headers

def test_viewer_cannot_create_projects(client, make_user, make_workspace, add_member):
    ws = make_workspace(make_user())
    viewer = make_user()
    add_member(ws.id, viewer, "viewer")
    resp = client.post("/api/v1/projects", headers=workspace_headers(viewer, ws.id), json={...})
    assert resp.status_code == 403
```

`auth_headers(user)` gives `Authorization: Bearer <access token>`;
`workspace_headers(user, workspace_id)` adds `X-Workspace-Id`. Emails sent during a
test land in `app.infrastructure.email.outbox`, which is cleared after each test.

## Auth and workspace dependencies

- `from app.features.identity import CurrentUser` — the signed-in, active `User`
  (401 otherwise). `PlatformAdmin` additionally requires `user.is_platform_admin`.
- `from app.features.workspaces import CurrentWorkspace, WorkspaceContext, require_workspace_role`
  — `CurrentWorkspace` resolves the `X-Workspace-Id` header to a
  `WorkspaceContext(id, name, role, user)` (422 if the header is missing or not a
  UUID, 403 if the user is not a member). For role checks use
  `Annotated[WorkspaceContext, Depends(require_workspace_role("owner", "admin"))]`
  or `ctx.has_role("admin")` (owner > admin > member > viewer).

## Project access

- `from app.features.projects import ProjectAccess, ProjectContext, require_project_role`
  — for routes with a `{project_id}` path parameter. `ProjectAccess` resolves it to a
  `ProjectContext(id, workspace_id, name, role, user)` (404 if the project doesn't exist,
  403 if the user has no role in it); no `X-Workspace-Id` header is needed. For a minimum
  role use `Annotated[ProjectContext, Depends(require_project_role("editor"))]` or
  `ctx.has_role("editor")`.
- Project roles: owner > admin > editor > viewer. The creator is the owner. Workspace
  owners and admins are project admins on every project in their workspace; other
  workspace members need a `project_members` row. People outside the workspace never
  have access. viewer reads, editor changes project data, admin edits/deletes the
  project and manages its members.
- Outside a request: `get_project(session, id)`, `get_project_role(session, id, user_id)`,
  `user_can_view(...)`, `user_can_edit(...)`.

## Quotas

- `from app.features.billing import QuotaKind, check_quota, consume_quota` — monthly
  per-workspace limits (`ANALYSIS`, `WORK_ITEM_GENERATION`, `LLM_TOKENS`). Charge the
  workspace that owns the work (a project's `workspace_id`). `check_quota` before
  expensive work (429 `quota_exceeded`); `consume_quota(session, workspace_id, kind, amount=1)`
  is the atomic charge and does not commit, so it lands or rolls back with the caller's work.
  Limits: `QUOTA_*_PER_MONTH` settings, overridable per workspace via `subscriptions.quota_overrides`.

## Integrations

- `from app.features.integrations import push_work_item, WorkItemPayload, ExternalRef, ...` — a
  workspace has at most one account per provider (`azure`, `jira`, `asana`, `linear` by API
  token; `slack` by OAuth). `find_account(session, workspace_id, provider)` finds it.
- `push_work_item(session, account_id, project_ref, payload, *, workspace_id) -> ExternalRef(id, key, url)`
  creates a work item; `project_ref` is the `externalId` of the project's external link.
  `get_tracker_client(...)` gives the full `TrackerClient` (`test_connection`, `list_projects`,
  `create_work_item`). `fetch_channel_messages(session, account_id, channel_id, since, *, workspace_id)`
  reads a Slack channel. Every call names the workspace that must own the account (404 otherwise).
- Provider failures raise `ProviderRejected` (422 `provider_rejected`: credentials, permissions,
  invalid input) or `UpstreamError` (502). Credentials are Fernet-encrypted with a key derived from
  `SECRET_KEY`; rotating it means reconnecting every integration.
- Provider HTTP goes through `httpx` with `providers._http.transport`. Integration tests use the
  `fake_http` fixture (`app/features/integrations/tests/fixtures.py`), which installs an
  `httpx.MockTransport` that scripts the provider and records the requests sent. Other slices
  import `fake_http`, `slack_configured` and `slack_account` (installs Slack in a workspace)
  from that module into their own conftest.

## Feedback

- `from app.features.feedback import get_dataset, iter_items, count_items, get_items` — the only way other
  slices (analysis) read feedback. `get_dataset(session, dataset_id, *, project_id) -> DatasetInfo`
  (404 unless the dataset is in that project); `iter_items(session, dataset_id, *, batch_size=1000)`
  yields `FeedbackItemInfo(id, text, author, posted_at, attributes, external_id)` in dataset order;
  `get_items(session, item_ids)` returns the ones that exist, by id (one query, for a page of results).
  `attributes` holds an upload's context columns (plan, platform, rating...): an analysis prompt
  composes them with the text itself.
- Every import path applies the same gates: at most `FEEDBACK_MAX_ITEMS_PER_UPLOAD` items, English
  only, and PII masking of the text through Azure AI Language when `PII_MASKING_ENABLED` (fail-open:
  a failed call stores the text unmasked with `pii_masked = false`). Tests mock the Language service
  by setting `app.features.feedback.pii.transport` (`fake_pii` fixture).

## Product features

- `from app.features.product_features import get_active_taxonomy, discover_taxonomy, should_regenerate, record_analysis, ...`
  — the features ("aspects" in legacy) a project's feedback is classified into, as a versioned
  taxonomy with one active version. `get_active_taxonomy(session, project_id) -> TaxonomyInfo | None`
  (`get_taxonomy(session, taxonomy_id)` reads any version);
  `TaxonomyInfo.features` is a tuple of `ProductFeature(key, name, description, keywords)`: store
  `key` per comment, show and prompt with `name` as is (never re-case it), give the classifier
  `description`.
- `discover_taxonomy(session, project_id, dataset_id, *, context, extend=False)` discovers the
  features in a dataset and saves a new active version (no commit). With no taxonomy yet, an
  upload's category column (2-30 labels, `DatasetInfo.category_key`) is used without a model call.
  `DISCOVERY_METHOD=cluster` (default: embed every comment, UMAP + HDBSCAN, then one call names the
  features from every cluster's size and examples; `DISCOVERY_*` settings) or `sample` (one call
  over an evenly spread 300-comment sample). No cap on the number of features.
- After classifying, `should_regenerate(taxonomy, mapping_rate, force=...)` says `KEEP` (70%+
  mapped), `EXTEND` (30-70%, or 10-30% during the cooldown) or `REPLACE` (10-30% after it, under
  10% always). Replacing an existing taxonomy starts a cooldown: 24 hours and 3 analyses
  (`record_analysis`) before the next replacement. Users may force one through the API.

## Analysis

- `POST /api/v1/projects/{id}/analysis-runs` (editor, one `ANALYSIS` quota unit) creates an
  `analysis_runs` row and enqueues `analysis.run` `{analysis_run_id}` (2 h timeout, 1 retry). The job
  pins the taxonomy version (discovering one first when the project has none, or with
  `rediscoverFeatures`), classifies each comment with one gpt-5-mini call (`classification` prompt:
  features + sentiment per feature, on the comment text alone, plus `is_feedback`: false for text
  that is not customer feedback at all, which is stored but left out of every count except
  `totals.not_feedback`; a missing or unreadable answer counts as feedback), in
  `rediscoverFeatures`), classifies each comment with one chat-model call (`classification` prompt:
  features + sentiment per feature, on the comment text alone), in
  batches of `ANALYSIS_BATCH_SIZE`, `ANALYSIS_CONCURRENCY` batches at a time. Every finished batch
  commits its `comment_extractions` rows: that table is the checkpoint, so a re-run job or
  `POST .../retry` only classifies items without a row. Cancellation is checked between batches.
- Under 30% mapped, `should_regenerate` may extend/replace the features and the run classifies
  again (once). Then aggregation (per-feature counts, TF-IDF keywords, samples, dimensions) and one
  narration call (`narration` prompt; its sample comments and evidence carry each item's
  attributes as a `[Plan: Pro | Platform: iOS]` prefix, as legacy did). Some comments failed: `partial`; more than
  `ANALYSIS_MAX_FAILURE_RATE`, an open circuit breaker or a failed narration: `failed`, keeping the
  extractions for a retry. No dead-letter queue.
- `from app.features.analysis import get_run, list_finished_runs, iter_extractions, RunInfo, ...`
  — trends and work items read analysis only through these: `get_run(session, run_id, *,
  project_id) -> RunInfo` (404 outside the project), `list_finished_runs(session, project_id, *, limit)`
  (newest first), `RunInfo.results` (aggregates, snake_case), and
  `iter_extractions(session, run_id)` yielding `ExtractionInfo(feedback_item_id, text, attributes,
  sentiment, features: (FeatureSentiment(key, sentiment, confidence), ...))`.
- Tests script Azure OpenAI per prompt type with `azure` (`app/features/analysis/tests/fixtures.py`;
  `narration_insights` sets what narration answers) and use `deferred_jobs` to run a queued job
  themselves (crash/resume, cancel mid-run). Other slices import `azure`, `setup`, `_fast_retries` and
  `_reset_llm_state` from that module into their conftest to build real finished runs.

## Trends

- Trends (runs oldest first, per-feature series, change between the two newest runs, alerts),
  run comparison and the breakdown of a run's comments by one context attribute
  (`GET .../insights/breakdown`, kept at its old path for the dashboard's dimension breakdown) are
  computed from finished runs through the analysis exports; no tables.
- A run's insights are the findings its narration wrote (`results.insights`), read with the run.
  Insight review and auto-review rules (`insight_reviews`, `insight_rules`) were removed as unused;
  work-item review covers the need.

## Project overview

- A read-model slice with no tables: `GET /api/v1/project-summaries?projectIds=...` summarises a page of
  the projects list (newest finished run's sentiment counts and classified-comment count, open work
  items) in a fixed number of queries. It filters the ids with `projects.viewable_project_ids`, then
  calls `analysis.latest_run_summaries` and `work_items.count_open_work_items` (batch exports that do
  no access check). It lives in its own slice because it is the only consumer that depends on
  projects, analysis and work items together.
- `GET /api/v1/analysis-runs/recent` (workspace from `X-Workspace-Id`) feeds the navbar's analyses
  menu: every queued/running run and the last 3 that ended, across the workspace's projects the user
  may view (`projects.viewable_project_names`, then `analysis.run_activity`: two run queries).

## Work items

- `POST /api/v1/projects/{id}/user-stories` `{analysisRunId}` (editor, one `WORK_ITEM_GENERATION` quota
  unit, only from a `completed`/`partial` run) creates a `user_stories` row and enqueues
  `work_items.generate` `{user_story_id}` (30 min timeout, 1 retry). The job reads the run through
  `iter_extractions`, skipping comments the analysis flagged `is_feedback = false` (bot lines,
  auto-replies, staff chatter): each product feature of the run (and the comments matched to none)
  is a theme. One `work_items` prompt call per feature with 2+ comments or a non-positive one (in
  parallel, `UsageContext` task type `work_item_generation`) proposes up to 2 items (a 3rd only for a
  distinct critical issue in a feature with negative comments), citing comments by short id; one
  `work_item_merge` call groups same-root-cause drafts. Code then drops uncited items, fixes the
  vocabulary, merges near-duplicate items, renders evidence (`feedback_item_id`, quote, attributes,
  author) and segments from the comments, and collapses near-identical copies of one comment on an
  item into a single evidence entry (`duplicates` counts the copies; they don't add volume)
  (`generation/dedupe.py`). Priority is set by code, never the model: each item is scored from its
  severity, evidence volume and who it comes from, then the generation is ranked as a whole so the
  top priorities stay rationed however large the run (`generation/priority.py` has the rules). The
  top 25 are kept. Items and the `completed` status are written in one commit; a failed generation
  keeps no items and is not refunded.
- Review status `pending` / `approved` / `dismissed` / `snoozed` / `merged`. A snooze ends when
  `snoozed_until` passes: the list, the item and the stats derive it when reading (no sweep job).
- Push: `POST .../work-items/{id}/push` and `POST .../work-items/push` `{ids}` push to the project's
  tracker link (`projects.external_links`, provider azure/jira/asana/linear) with the workspace's
  account, through `integrations.push_work_item`, after the project's quality rules. The created
  item's id/key/URL are written back on the work item and committed per item; a provider failure is
  stored (`push_status = failed`, `push_error`) and pushing again retries it. An item is pushed once.
  Pushes run in the request (one tracker call per item), not as a job.
