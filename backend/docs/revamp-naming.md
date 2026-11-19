# Revamp naming reference

The backend is being rebuilt from the legacy apps (`authentication`, `billing`,
`feedback_analysis`, `integrations`, `work_items`, `aiCore`, `apis`) into the
feature slices under `app/features/`. Nothing from the legacy database or API
has to stay compatible: names, tables and URLs are designed fresh.

## Slices, tables and model classes

| Slice | Model class → table | Legacy source |
|---|---|---|
| identity | `User` → `users`; `PasswordResetToken` → `password_reset_tokens`; `RevokedToken` → `revoked_tokens` (new: replaces the Redis JWT denylist) | `authentication/` (minus organizations) |
| workspaces | `Workspace` → `workspaces`; `WorkspaceMember` → `workspace_members`; `WorkspaceInvite` → `workspace_invites` | `integrations/models.py` Organization*, `integrations/services/organization_*`, `authentication/routers.py` /organizations + /invites |
| projects | `Project` → `projects`; `ProjectMember` → `project_members`; `ProjectView` → `project_views` | `integrations/models.py` Project*, `integrations/services/project_service.py`, `integrations/routers.py` /projects |
| prompts | `PromptOverride` → `prompt_overrides` | `apis/prompts/`, `integrations/services/prompt_override_service.py`, `authentication/routers.py` /admin/prompts |
| billing | `Subscription` → `subscriptions`; `StripeWebhookEvent` → `stripe_webhook_events`; `MonthlyUsage` → `monthly_usage`; `LlmUsage` → `llm_usage` | `billing/` |
| integrations | `IntegrationAccount` → `integration_accounts`; `OAuthState` → `oauth_states`. `AsanaTaskLink` → `asana_task_links` is not built: it only made Insight→Asana push idempotent, which nothing calls and which has no `insights` table to point at yet; add it with Insight push if that returns. Work items keep their own external id. | `integrations/` (providers: jira, azure_devops, asana, linear, slack), `work_items/services/devops_service.py`, `provider_adapters.py` |
| product_features | `FeatureTaxonomy` → `feature_taxonomies` (one row per version; `features` JSONB `[{key, name, description, keywords}]`, exactly one `is_active` per project); `TaxonomyDiscovery` → `taxonomy_discoveries` (a user's discovery request and its job status). Legacy `taxonomies` rows kept per-aspect `usage_count`/`synonyms`, a `health_snapshot`/`taxonomy_health` and `is_pinned`/`is_locked`: nothing read them (health was warning-only), so they are not built. `domain_templates` and the in-memory `aspect_taxonomy_service` are not built either (see `docs/api-migration.md`). | `feedback_analysis/services/{taxonomy,aspect_taxonomy,aspect_suggestion,aspect_discovery_factory,domain_templates}*`, `aiCore/services/taxonomy_discovery_service.py` |
| feedback | `FeedbackDataset` → `feedback_datasets` (a named set of feedback for a project: one upload, one paste, or everything one source synced); `FeedbackItem` → `feedback_items` (one row per comment/row/message: text, author, posted_at, attributes JSONB, external_id, pii_masked; replaces the comment lists in legacy JSON blobs); `FeedbackUpload` → `feedback_uploads` (the file a dataset came from: name, type, size, detected text/context/category columns, warnings; 1:1 with its dataset); `FeedbackSource` → `feedback_sources` (one Slack channel per source, linked to a project through the workspace's integration account); `ImportSchedule` → `import_schedules` (one per project). `SlackMessage` / legacy `slack_feedback_items` is not built: synced messages are `feedback_items` in the source's dataset, deduplicated by `unique(dataset_id, external_id)` with the Slack `ts` as `external_id`. Legacy `user_data` held a per-user, per-project copy of the last upload's comment list (`{feedback: [...], file_name, uploaded_date, is_personal}`); nothing has written it since the Cosmos-era code was removed (only readers remain), and legacy `uploads` likewise has readers only: both are replaced by datasets + items. Uploads are parsed in the request (no job); no language column (non-English is refused at import, so it would always be `en`). | `feedback_analysis/{file_extractors,language_check}.py`, `services/{column_classifier,pii_masking,ingestion_schedule}*`, `integrations/services/{source,slack}_service.py`, `feedback_analysis/tasks.py` (Slack sync). `services/chunking_service.py` is analysis-side (prompt batching) and stays with the analysis slice. |
| analysis | `AnalysisRun` → `analysis_runs` (one row per run of a dataset: status, progress counters, the pinned taxonomy version, results JSON; replaces legacy `analysis` rows and the Redis task list/status); `CommentExtraction` → `comment_extractions` (one row per classified feedback item per run, unique `(run_id, feedback_item_id)`: feature keys, overall and per-feature sentiment, confidences; it is the run's checkpoint). `NarrationUsage` / legacy `usage` is **not built**: it held per-project day/month narration token counters, and every narration call is now an `llm_usage` row (`task_type = analysis_narration`, written by billing's usage listener) charged to the project's workspace. The Redis narration budgets/throttles (`MAX_NARRATION_*`, `MAX_ANALYSES_PER_HOUR`) are gone with it: the monthly `analysis` and `llm_tokens` quotas bound spend. `gpu_routing_service` and `feedback_extraction_service` (only used by legacy cluster discovery) are not ported. | `feedback_analysis/` pipeline (`local_processing_service`, `analysis_service`, `narration*`, `retry_service`, `pipeline_health`, `task_service`, `tasks.py`), `aiCore/services/{llm_aspect,feedback_extraction}*` |
| insights | `Insight` → `insights`; `InsightRule` → `insight_rules`; `InsightReview` → `insight_reviews` | `feedback_analysis/` insights, history, trends routes and `trend_service.py` |
| digests | (no tables; digest preferences live where they live today, check `digest_service.py`) | `feedback_analysis/services/digest_service.py` |
| work_items | `UserStory` → `user_stories`; `WorkItem` → `work_items`; `WorkItemQualityRule` → `work_item_quality_rules` | `work_items/` (merge `v2/` into `generation/`; drop v1 generation if unused) |

Shared, not slices:

| Location | Contents | Legacy source |
|---|---|---|
| `app/infrastructure/llm/` | Azure OpenAI client, circuit breaker, 429 gate, completion helper, embeddings, pricing, usage hook | `aiCore/services/{openai_client,circuit_breaker,rate_limit,completion_service,embedding_api_service,usage_tracking}.py`, `billing/pricing.py` |
| `app/infrastructure/email/` | email sending (console, SMTP, Azure Communication Services) | `apis/infrastructure/email.py`, `authentication/email_backend.py` |
| `app/infrastructure/observability/` | OpenTelemetry bootstrap | `apis/observability/`, `apis/infrastructure/otel.py` |

## URLs

Every route is under `/api/v1`, plural kebab-case nouns, no trailing slash.
Each slice records its endpoints in `docs/api-migration.md` (legacy path →
new path) so the frontend can be updated from that table.
