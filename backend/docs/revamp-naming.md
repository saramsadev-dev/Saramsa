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
| product_features | `FeatureTaxonomy` → `feature_taxonomies` | `feedback_analysis/services/{taxonomy,aspect_taxonomy,aspect_suggestion,aspect_discovery_factory,domain_templates}*`, `aiCore/services/taxonomy_discovery_service.py` |
| feedback | `FeedbackUpload` → `feedback_uploads`; `FeedbackDataset` → `feedback_datasets` (legacy `user_data`: confirm what it holds); `FeedbackSource` → `feedback_sources`; `SlackMessage` → `slack_messages`; `ImportSchedule` → `import_schedules` | `feedback_analysis/{file_extractors,language_check}.py`, `services/{column_classifier,pii_masking,chunking,ingestion_schedule}*`, `integrations/services/{source,slack}_service.py` |
| analysis | `AnalysisRun` → `analysis_runs`; `CommentExtraction` → `comment_extractions`; `NarrationUsage` → `narration_usage` (merge into `llm_usage` if narration calls are already recorded there) | `feedback_analysis/` pipeline (`local_processing_service`, `analysis_service`, `narration*`, `retry_service`, `pipeline_health`, `task_service`, `tasks.py`), `aiCore/services/{llm_aspect,feedback_extraction}*` |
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
