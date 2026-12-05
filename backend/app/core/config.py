"""Application settings, read from the environment and ``backend/.env``."""

from __future__ import annotations

from datetime import timedelta
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]

# Dotted backend paths still present in deployed App Service settings.
_LEGACY_EMAIL_BACKENDS = {
    "django.core.mail.backends.console.EmailBackend": "console",
    "django.core.mail.backends.smtp.EmailBackend": "smtp",
    "django.core.mail.backends.locmem.EmailBackend": "memory",
    "authentication.email_backend.AzureEmailBackend": "acs",
    "locmem": "memory",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    # "staging" and "production" are the deployed environments (``is_deployed``): both get the
    # production safety rules (SECRET_KEY required, fake LLM refused, API docs off unless
    # API_DOCS_ENABLED=true). Only seed/demo tooling tells them apart (``is_production``).
    environment: Literal["local", "test", "staging", "production"] = "local"
    debug: bool = False
    # Interactive API docs (/api/v1/docs, /api/v1/openapi.json). Unset: on locally and in tests,
    # off in staging and production; set explicitly to override either way.
    api_docs_enabled: bool | None = None
    # Console logging: level, and "text" (readable) or "json" (one object per line).
    log_level: str = "INFO"
    log_format: Literal["text", "json"] = "text"
    # Signs JWTs and derives the key that encrypts integration credentials (rotating it
    # means reconnecting every integration).
    secret_key: str = ""

    database_url: str
    db_pool_size: int = 10
    db_max_overflow: int = 10
    db_pool_recycle_seconds: int = 300
    # Close every connection when its session ends instead of keeping up to DB_POOL_SIZE idle
    # connections open (SQLAlchemy NullPool). For scale-to-zero databases (Neon free plan): an
    # idle pool holds connections open indefinitely, which can keep the compute from
    # suspending. Costs one connection setup per request (cheap against Neon's -pooler endpoint).
    db_null_pool: bool = False
    # Readiness probe: a successful database check is reused for this many seconds so frequent
    # probes don't keep a scale-to-zero database (Neon) awake. 0 = check on every probe.
    # GET /health/ready?deep=1 always checks the database.
    health_db_cache_seconds: float = Field(300.0, ge=0)

    frontend_base_url: str = "http://localhost:3000"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    access_token_minutes: int = 60
    refresh_token_days: int = 7
    # bcrypt cost factor; tests lower it to keep hashing cheap.
    password_hash_rounds: int = Field(12, ge=4, le=31)

    job_runner: Literal["inline", "hatchet"] = "inline"

    rate_limit_enabled: bool = True
    rate_limit_per_minute: int = 120
    upload_max_bytes: int = 50 * 1024 * 1024

    # Azure OpenAI. The AZURE_ENDPOINT_URL-style names are the legacy env names.
    azure_openai_endpoint: str = Field("", validation_alias=AliasChoices("AZURE_OPENAI_ENDPOINT", "AZURE_ENDPOINT_URL"))
    azure_openai_api_key: str = Field("", validation_alias=AliasChoices("AZURE_OPENAI_API_KEY", "AZURE_API_KEY"))
    azure_openai_api_version: str = Field(
        "2025-04-01-preview", validation_alias=AliasChoices("AZURE_OPENAI_API_VERSION", "AZURE_API_VERSION")
    )
    azure_openai_deployment: str = Field(
        "gpt-6-luna", validation_alias=AliasChoices("AZURE_OPENAI_DEPLOYMENT", "AZURE_DEPLOYMENT_NAME")
    )
    # Embeddings default to the chat resource when no separate endpoint is set.
    azure_openai_embedding_endpoint: str = ""
    azure_openai_embedding_api_key: str = ""
    azure_openai_embedding_deployment: str = "text-embedding-3-large"
    embedding_dimensions: int | None = None
    embedding_batch_size: int = 1000

    # "fake": a deterministic, offline stand-in that answers every task from keyword rules
    # (app.infrastructure.llm.fake), for end-to-end tests and CI. Refused in production.
    llm_provider: Literal["azure", "fake"] = "azure"
    llm_request_timeout_seconds: float = 180.0
    llm_circuit_failure_threshold: int = 5
    llm_circuit_reset_timeout: float = 30.0
    llm_rate_limit_max_retries: int = 8
    llm_rate_limit_max_wait_s: float = 60.0
    # JSON object {"model": {"input_per_1k": "...", "output_per_1k": "...", ...}}
    llm_pricing_json: str = ""
    llm_pricing_version: str = ""
    # Opt-in deep probe GET /health/llm: one tiny real completion. Disabled (404) while empty;
    # callers send the value in the X-Health-Token header. Results are reused for
    # HEALTH_LLM_CACHE_SECONDS so a probe loop cannot run up a bill.
    health_llm_token: str = ""
    health_llm_cache_seconds: float = Field(60.0, ge=0)

    # Stripe (billing). Empty keys disable the Stripe endpoints (503 billing_not_configured).
    stripe_secret_key: str = ""
    stripe_publishable_key: str = ""
    stripe_webhook_secret: str = ""
    stripe_default_price_id: str = ""

    # Slack app (OAuth bot install). Empty client id/secret/redirect disable the install (503).
    # SLACK_REDIRECT_URI must point at /api/v1/integrations/slack/oauth/callback.
    slack_client_id: str = ""
    slack_client_secret: str = ""
    slack_redirect_uri: str = ""
    # Pins the install screen to one Slack team (optional).
    slack_team_id: str = ""

    # Feedback import. Most comments one upload or paste may hold.
    feedback_max_items_per_upload: int = 50_000
    # PII masking of feedback text before it is stored, via Azure AI Language (a separate
    # resource from Azure OpenAI). Off by default; enabled without endpoint/key it masks nothing.
    pii_masking_enabled: bool = False
    pii_language_endpoint: str = ""
    pii_language_key: str = ""
    pii_language_api_version: str = "2023-04-01"
    pii_masking_language: str = "en"
    pii_masking_timeout_seconds: float = 30.0

    # Product-feature discovery. "cluster": embed every comment, cluster (UMAP + HDBSCAN), then
    # one model call names the features from all clusters; "sample": one model call over an
    # evenly spread sample of the feedback. No cap on the number of features either way.
    discovery_method: Literal["sample", "cluster"] = "cluster"
    # Cluster method: below this many comments it asks the model directly instead of clustering.
    discovery_min_for_cluster: int = 30
    discovery_min_cluster_size: int = 5
    discovery_umap_neighbors: int = 15
    discovery_umap_components: int = 10

    # Analysis runs. Feedback items are classified in batches of ANALYSIS_BATCH_SIZE (the unit
    # that is committed, counted and checked for cancellation); up to ANALYSIS_CONCURRENCY
    # batches run at once, one model call per comment in each. The LLM_ASPECT_* / LLM_PARTIAL_*
    # / NARRATION_* names are the legacy env names.
    analysis_batch_size: int = Field(25, ge=1)
    analysis_concurrency: int = Field(
        20, ge=1, validation_alias=AliasChoices("ANALYSIS_CONCURRENCY", "LLM_ASPECT_CONCURRENCY")
    )
    analysis_max_features_per_comment: int = Field(
        3, ge=1, validation_alias=AliasChoices("ANALYSIS_MAX_FEATURES_PER_COMMENT", "LLM_ASPECT_MAX_ASPECTS")
    )
    analysis_reasoning_effort: str = Field(
        "low", validation_alias=AliasChoices("ANALYSIS_REASONING_EFFORT", "LLM_ASPECT_REASONING")
    )
    # User-story (work-item) generation is bounded so a large upload finishes in minutes, not hours:
    # each feature, and the unmatched group, is read from a representative sample of its comments
    # (complaints and specific comments first, exact duplicates once), and the sweep for requests
    # missed by the first pass reads at most work_item_max_coverage_records comments. Every comment
    # still counts in Insights; the sample only bounds the model calls that draft work items.
    work_item_max_records_per_feature: int = Field(36, ge=1)
    work_item_max_unmapped_records: int = Field(15, ge=1)
    work_item_max_coverage_records: int = Field(60, ge=0)
    # Drafting needs little deliberation; "low" keeps reasoning models from spending most of a
    # call thinking. The output ceiling stops one runaway answer (a draft is a few hundred tokens).
    work_item_reasoning_effort: str = "low"
    work_item_max_output_tokens: int = Field(6000, ge=256)
    # Near-duplicate drafts found by code across the whole generation are confirmed by the model
    # before they merge: at most this many calls per generation (8 candidate groups each); 0 turns
    # the confirmation, and so the merging, off.
    work_item_condense_max_calls: int = Field(10, ge=0, le=50)
    # The sample leaves most comments of a big feature unread, so its drafts would show only the
    # sampled customers. After condensing, the comments no draft cites are matched by code to their
    # likeliest drafts and the model confirms which one each reports (or none): at most this many
    # calls per generation, attribution_batch_size comments each, complaints first; 0 turns it off.
    work_item_attribution_max_calls: int = Field(20, ge=0, le=100)
    work_item_attribution_batch_size: int = Field(20, ge=1, le=50)
    # Priority is reach x severity. Critical needs a bug or improvement of critical or major
    # severity that at least max(critical_min_customers, critical_min_reach x the generation's
    # feedback comments) customers report, and at most critical_max_share of the drafts are
    # Critical; High needs max(high_min_customers, high_min_reach x comments) customers, and
    # critical + high are at most high_max_share of the drafts. A critical-severity safety issue
    # (data loss, money, billing, crash, security) with safety_min_customers reports is at least High.
    work_item_critical_min_customers: int = Field(8, ge=1)
    work_item_critical_min_reach: float = Field(0.01, ge=0, le=1)
    work_item_high_min_customers: int = Field(3, ge=1)
    work_item_high_min_reach: float = Field(0.004, ge=0, le=1)
    work_item_critical_max_share: float = Field(0.10, gt=0, le=1)
    work_item_high_max_share: float = Field(0.30, gt=0, le=1)
    work_item_safety_min_customers: int = Field(2, ge=1)
    analysis_classify_timeout_seconds: float = Field(
        60.0, validation_alias=AliasChoices("ANALYSIS_CLASSIFY_TIMEOUT_SECONDS", "LLM_ASPECT_REQUEST_TIMEOUT")
    )
    # Retries of one comment after a transient failure (timeout, 5xx); 429s are retried by the
    # shared rate-limit gate on top of this. Backoff: base * 2**attempt seconds.
    analysis_item_max_retries: int = Field(
        4, ge=0, validation_alias=AliasChoices("ANALYSIS_ITEM_MAX_RETRIES", "LLM_ASPECT_MAX_RETRIES")
    )
    analysis_retry_backoff_seconds: float = 1.0
    # A run whose failed share of comments is above this is failed instead of partial.
    analysis_max_failure_rate: float = Field(
        0.5, ge=0, le=1, validation_alias=AliasChoices("ANALYSIS_MAX_FAILURE_RATE", "LLM_PARTIAL_MAX_FAILURE_RATE")
    )
    narration_max_attempts: int = Field(3, ge=1)

    # Monthly quotas per workspace; a workspace's subscription may override them.
    # The token budget is sized so that on typical datasets (~500 comments) the counts,
    # not tokens, are what run out. Measured: a 517-comment analysis spends ~690k tokens
    # and a work-item generation ~86k, so 50 x 690k + 100 x 86k ~= 43M, plus ~2M for
    # rewrites, retries and rediscoveries. Much larger datasets hit the token limit first,
    # which is intended: tokens are the real cost.
    quota_analysis_per_month: int = 50
    quota_work_items_per_month: int = 100
    quota_llm_tokens_per_month: int = 45_000_000

    # Email
    email_backend: Literal["console", "smtp", "acs", "memory"] = "console"
    default_from_email: str = "no-reply@saramsa.ai"
    email_host: str = ""
    email_port: int = 587
    email_host_user: str = ""
    email_host_password: str = ""
    email_use_tls: bool = True
    email_use_ssl: bool = False
    azure_email_connection_string: str = ""

    # Observability (OpenTelemetry → Azure Monitor / console)
    applicationinsights_connection_string: str = ""
    otel_console_exporter: bool = False
    otel_service_name: str = Field(
        "saramsa-backend", validation_alias=AliasChoices("OTEL_SERVICE_NAME", "WEBSITE_SITE_NAME")
    )
    otel_excluded_urls: str = Field(
        r"://[^/]+/$", validation_alias=AliasChoices("OTEL_EXCLUDED_URLS", "OTEL_PYTHON_FASTAPI_EXCLUDED_URLS")
    )

    @field_validator("email_backend", mode="before")
    @classmethod
    def _map_legacy_email_backend(cls, value: object) -> object:
        return _LEGACY_EMAIL_BACKENDS.get(value, value) if isinstance(value, str) else value

    @model_validator(mode="after")
    def _require_secret_outside_local(self) -> "Settings":
        if not self.secret_key:
            if self.is_deployed:
                raise ValueError(f"SECRET_KEY must be set in {self.environment}")
            self.secret_key = "local-insecure-secret-key-change-me"
        if self.llm_provider == "fake" and self.is_deployed:
            raise ValueError(
                f"LLM_PROVIDER=fake is for tests and CI; it cannot be used in {self.environment}"
            )
        return self

    @property
    def is_deployed(self) -> bool:
        """Staging or production: a shared, internet-facing deployment."""
        return self.environment in ("staging", "production")

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def docs_enabled(self) -> bool:
        if self.api_docs_enabled is not None:
            return self.api_docs_enabled
        return not self.is_deployed

    @property
    def access_token_lifetime(self) -> timedelta:
        return timedelta(minutes=self.access_token_minutes)

    @property
    def refresh_token_lifetime(self) -> timedelta:
        return timedelta(days=self.refresh_token_days)


@lru_cache
def get_settings() -> Settings:
    return Settings()
