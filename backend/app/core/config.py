"""Application settings, read from the environment and ``backend/.env``."""

from __future__ import annotations

from datetime import timedelta
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    environment: Literal["local", "test", "production"] = "local"
    debug: bool = False
    secret_key: str = ""

    database_url: str
    db_pool_size: int = 10
    db_max_overflow: int = 10
    db_pool_recycle_seconds: int = 300

    frontend_base_url: str = "http://localhost:3000"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    access_token_minutes: int = 60
    refresh_token_days: int = 7

    job_runner: Literal["inline", "hatchet"] = "inline"

    rate_limit_enabled: bool = True
    rate_limit_per_minute: int = 120
    upload_max_bytes: int = 50 * 1024 * 1024

    @model_validator(mode="after")
    def _require_secret_outside_local(self) -> "Settings":
        if not self.secret_key:
            if self.environment == "production":
                raise ValueError("SECRET_KEY must be set in production")
            self.secret_key = "local-insecure-secret-key-change-me"
        return self

    @property
    def access_token_lifetime(self) -> timedelta:
        return timedelta(minutes=self.access_token_minutes)

    @property
    def refresh_token_lifetime(self) -> timedelta:
        return timedelta(days=self.refresh_token_days)


@lru_cache
def get_settings() -> Settings:
    return Settings()
