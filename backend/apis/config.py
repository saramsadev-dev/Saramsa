"""Application settings.

Replaces Django's ``settings.py``. Attribute names are kept UPPER_CASE and
identical to the old Django settings so call sites only change their import
(``from apis.config import settings``). Values come from the environment
(and ``backend/.env``), with the same defaults and the same start-up checks.
"""

from __future__ import annotations

import os
import ssl
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _as_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _csv(value: str | None) -> list[str]:
    return [v.strip() for v in (value or "").split(",") if v.strip()]


def _with_ssl_cert_reqs(url: str | None, reqs: str) -> str | None:
    if url and url.startswith("rediss://") and "ssl_cert_reqs" not in url:
        separator = "&" if "?" in url else "?"
        return f"{url}{separator}ssl_cert_reqs={reqs}"
    return url


class Settings:
    """Loaded once at import; tests may call ``reload_settings()``."""

    def __init__(self) -> None:
        env = os.environ
        self.BASE_DIR = BASE_DIR
        self.DEBUG = _as_bool(env.get("DEBUG", "False"))
        self.TESTING = _as_bool(env.get("SARAMSA_TESTING", "False"))
        self.ENABLE_OPENAPI_SCHEMA = _as_bool(env.get("ENABLE_OPENAPI_SCHEMA", "False"))

        self.SECRET_KEY = env.get("SECRET_KEY", "")
        if not self.SECRET_KEY:
            if self.DEBUG:
                self.SECRET_KEY = "django-insecure-local-dev-key"
            else:
                raise RuntimeError("SECRET_KEY must be set when DEBUG=False")

        self.BACKEND_BASE_URL = env.get("BACKEND_BASE_URL", "").rstrip("/")
        self.FRONTEND_BASE_URL = env.get("FRONTEND_BASE_URL", "").rstrip("/")

        allowed = _csv(env.get("ALLOWED_HOSTS"))
        if not allowed:
            if self.DEBUG:
                allowed = ["127.0.0.1", "localhost"]
            else:
                raise RuntimeError("ALLOWED_HOSTS must be set when DEBUG=False")
        if self.BACKEND_BASE_URL:
            backend_host = urlparse(self.BACKEND_BASE_URL).netloc or self.BACKEND_BASE_URL
            if backend_host and backend_host not in allowed:
                allowed.append(backend_host)
        self.ALLOWED_HOSTS = allowed

        self.APPLICATIONINSIGHTS_CONNECTION_STRING = env.get(
            "APPLICATIONINSIGHTS_CONNECTION_STRING",
            "InstrumentationKey=00000000-0000-0000-0000-000000000000",
        )

        # --- Database (Neon PostgreSQL) -------------------------------------
        self.DATABASE_URL = env.get("DATABASE_URL", "").strip()
        if not self.DATABASE_URL:
            raise RuntimeError(
                "DATABASE_URL must be set. Neon PostgreSQL is required and no local DB fallback is supported."
            )
        host = (urlparse(self.DATABASE_URL).hostname or "").lower()
        local_db_bypass = (env.get("DJANGO_TEST_MODE") == "1" or self.TESTING) and self.DEBUG
        if not host.endswith(".neon.tech") and not local_db_bypass:
            raise RuntimeError(
                f"DATABASE_URL must point to Neon PostgreSQL (.neon.tech). Current host: '{host or 'missing'}'."
            )
        if "-pooler." not in host and not local_db_bypass:
            import warnings

            warnings.warn(
                "DATABASE_URL does not use the Neon connection-pooler hostname "
                "(expected '-pooler.' in host). Cold-start latency will be higher. "
                "See https://neon.tech/docs/connect/connection-pooling",
                stacklevel=1,
            )
        self.DB_SSL_REQUIRE = _as_bool(env.get("DB_SSL_REQUIRE", "true"))
        self.DB_POOL_SIZE = int(env.get("DB_POOL_SIZE", env.get("DB_CONNECTION_POOL_SIZE", "10")))
        self.DB_MAX_OVERFLOW = int(env.get("DB_MAX_OVERFLOW", "10"))
        self.DB_POOL_RECYCLE = int(env.get("DB_POOL_RECYCLE", "300"))
        self.DB_REQUEST_TIMEOUT = int(env.get("DB_REQUEST_TIMEOUT", "30"))

        # --- Redis / Celery -------------------------------------------------
        reqs = env.get("REDIS_SSL_CERT_REQS", "required").strip().lower()
        cert_map = {"required": ssl.CERT_REQUIRED, "optional": ssl.CERT_OPTIONAL, "none": ssl.CERT_NONE}
        if reqs not in cert_map:
            raise RuntimeError("REDIS_SSL_CERT_REQS must be one of: required, optional, none")
        self.REDIS_SSL_CERT_REQS = cert_map[reqs]
        self.REDIS_URL = env.get("REDIS_URL")

        resilience = {
            "socket_timeout": 5,
            "socket_connect_timeout": 5,
            "socket_keepalive": True,
            "retry_on_timeout": True,
            "health_check_interval": 30,
        }
        self.CELERY_BROKER_URL = _with_ssl_cert_reqs(env.get("CELERY_BROKER_URL"), reqs)
        self.CELERY_RESULT_BACKEND = _with_ssl_cert_reqs(env.get("CELERY_RESULT_BACKEND"), reqs)
        if self.CELERY_BROKER_URL and self.CELERY_BROKER_URL.startswith("rediss://"):
            os.environ["CELERY_BROKER_URL"] = self.CELERY_BROKER_URL
            self.CELERY_BROKER_TRANSPORT_OPTIONS = {"ssl_cert_reqs": self.REDIS_SSL_CERT_REQS, **resilience}
        else:
            self.CELERY_BROKER_TRANSPORT_OPTIONS = dict(resilience)
        if self.CELERY_RESULT_BACKEND and self.CELERY_RESULT_BACKEND.startswith("rediss://"):
            os.environ["CELERY_RESULT_BACKEND"] = self.CELERY_RESULT_BACKEND
            self.CELERY_RESULT_BACKEND_TRANSPORT_OPTIONS = {
                "ssl_cert_reqs": self.REDIS_SSL_CERT_REQS,
                "retry_policy": {"max_retries": 1, "timeout": 5.0},
            }
        else:
            self.CELERY_RESULT_BACKEND_TRANSPORT_OPTIONS = {"retry_policy": {"max_retries": 1, "timeout": 5.0}}
        self.CELERY_TASK_DEFAULT_QUEUE = env.get("CELERY_TASK_DEFAULT_QUEUE", "celery")
        self.CELERY_TASK_ALWAYS_EAGER = _as_bool(env.get("CELERY_TASK_ALWAYS_EAGER", "False"))

        # --- HTTP -----------------------------------------------------------
        cors = ["https://agent.saramsa.ai"]
        if self.DEBUG:
            cors += ["http://localhost:3000", "http://localhost:3001", "http://localhost:8000", "http://localhost"]
        cors += _csv(env.get("CORS_EXTRA_ORIGINS"))
        self.CORS_ALLOWED_ORIGINS = cors
        self.CORS_ALLOWED_ORIGIN_REGEXES = _csv(env.get("CORS_ALLOWED_ORIGIN_REGEXES"))
        self.CORS_ALLOW_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
        self.CORS_ALLOW_HEADERS = [
            "Accept", "Content-Type", "Authorization", "X-Requested-With", "X-CSRFToken", "Origin", "Referer",
        ]
        self.SECURE_SSL_REDIRECT = (not self.DEBUG) and _as_bool(env.get("SECURE_SSL_REDIRECT", "true"))
        self.SECURE_HSTS_SECONDS = int(env.get("SECURE_HSTS_SECONDS", "31536000"))
        self.DATA_UPLOAD_MAX_MEMORY_SIZE = int(env.get("DATA_UPLOAD_MAX_MEMORY_SIZE", str(10 * 1024 * 1024)))
        self.FILE_UPLOAD_MAX_MEMORY_SIZE = int(env.get("FILE_UPLOAD_MAX_MEMORY_SIZE", str(10 * 1024 * 1024)))
        self.PAGE_SIZE = int(env.get("DEFAULT_PAGE_SIZE", "50"))
        self.DEFAULT_THROTTLE_RATES = {
            "user": env.get("THROTTLE_RATE_USER", "120/minute"),
            "anon": env.get("THROTTLE_RATE_ANON", "30/minute"),
            "analysis": env.get("THROTTLE_RATE_ANALYSIS", "30/hour"),
            "upload": env.get("THROTTLE_RATE_UPLOAD", "10000/hour"),
            "work_items": env.get("THROTTLE_RATE_WORK_ITEMS", "60/hour"),
            "login": env.get("THROTTLE_RATE_LOGIN", "10/minute"),
        }
        self.THROTTLING_ENABLED = _as_bool(env.get("THROTTLING_ENABLED", "True"))
        self.SLOW_REQUEST_THRESHOLD = float(env.get("SLOW_REQUEST_THRESHOLD", "2.0"))
        self.VERY_SLOW_REQUEST_THRESHOLD = float(env.get("VERY_SLOW_REQUEST_THRESHOLD", "5.0"))

        # --- JWT (wire-compatible with the old SimpleJWT tokens) -----------
        self.JWT_SIGNING_KEY = env.get("JWT_SIGNING_KEY", self.SECRET_KEY)
        self.JWT_ALGORITHM = "HS256"
        self.ACCESS_TOKEN_LIFETIME = timedelta(hours=1)
        self.REFRESH_TOKEN_LIFETIME = timedelta(days=7)

        # --- Third-party integrations --------------------------------------
        self.AZURE_DEVOPS_ORGANIZATION = env.get("AZURE_DEVOPS_ORGANIZATION")
        self.AZURE_DEVOPS_PROJECT = env.get("AZURE_DEVOPS_PROJECT")
        self.AZURE_DEVOPS_PAT = env.get("AZURE_DEVOPS_PAT")
        self.JIRA_EMAIL = env.get("JIRA_EMAIL")
        self.JIRA_API_TOKEN = env.get("JIRA_API_TOKEN")
        self.JIRA_PROJECT_KEY = env.get("JIRA_PROJECT_KEY")
        self.JIRA_DOMAIN = env.get("JIRA_DOMAIN")
        self.SLACK_CLIENT_ID = env.get("SLACK_CLIENT_ID", "").strip()
        self.SLACK_CLIENT_SECRET = env.get("SLACK_CLIENT_SECRET", "").strip()
        self.SLACK_REDIRECT_URI = env.get("SLACK_REDIRECT_URI", "").strip()
        self.SLACK_TEAM_ID = env.get("SLACK_TEAM_ID", "").strip()
        self.ASANA_WEBHOOK_TARGET_URL = env.get("ASANA_WEBHOOK_TARGET_URL", "").strip()
        self.STRIPE_SECRET_KEY = env.get("STRIPE_SECRET_KEY", "").strip()
        self.STRIPE_PUBLISHABLE_KEY = env.get("STRIPE_PUBLISHABLE_KEY", "").strip()
        self.STRIPE_WEBHOOK_SECRET = env.get("STRIPE_WEBHOOK_SECRET", "").strip()
        self.STRIPE_DEFAULT_PRICE_ID = env.get("STRIPE_DEFAULT_PRICE_ID", "").strip()
        self.LLM_PRICING_OVERRIDES = None

        # --- Email -----------------------------------------------------------
        # "console" | "smtp" | "locmem" | "acs" (Azure Communication Services).
        # The old Django dotted paths are still accepted.
        self.EMAIL_BACKEND = env.get("EMAIL_BACKEND") or ("console" if self.DEBUG else "smtp")
        self.EMAIL_HOST = env.get("EMAIL_HOST", "")
        self.EMAIL_PORT = int(env.get("EMAIL_PORT", "587"))
        self.EMAIL_HOST_USER = env.get("EMAIL_HOST_USER", "")
        self.EMAIL_HOST_PASSWORD = env.get("EMAIL_HOST_PASSWORD", "")
        self.EMAIL_USE_TLS = env.get("EMAIL_USE_TLS", "True").lower() == "true"
        self.EMAIL_USE_SSL = env.get("EMAIL_USE_SSL", "False").lower() == "true"
        self.DEFAULT_FROM_EMAIL = env.get("DEFAULT_FROM_EMAIL", "no-reply@saramsa.ai")
        self.PASSWORD_RESET_FROM_EMAIL = env.get("PASSWORD_RESET_FROM_EMAIL", self.DEFAULT_FROM_EMAIL)
        self.PASSWORD_RESET_EMAIL_SUBJECT = env.get("PASSWORD_RESET_EMAIL_SUBJECT", "Reset your Saramsa password")


settings = Settings()


def reload_settings() -> Settings:
    """Re-read the environment into the shared ``settings`` object (tests)."""
    fresh = Settings()
    settings.__dict__.clear()
    settings.__dict__.update(fresh.__dict__)
    return settings
