"""ENVIRONMENT=staging gets the same safety rules as production."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.config import Settings

DB = "postgresql://x/y"


@pytest.mark.parametrize("env", ["staging", "production"])
def test_deployed_environments_require_a_secret_key(env, monkeypatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    with pytest.raises(ValidationError, match=f"SECRET_KEY must be set in {env}"):
        Settings(database_url=DB, environment=env, secret_key="", _env_file=None)


@pytest.mark.parametrize("env", ["staging", "production"])
def test_deployed_environments_refuse_the_fake_llm(env):
    with pytest.raises(ValidationError, match="LLM_PROVIDER=fake"):
        Settings(database_url=DB, environment=env, secret_key="s", llm_provider="fake", _env_file=None)


@pytest.mark.parametrize(
    ("env", "deployed", "production", "docs"),
    [
        ("local", False, False, True),
        ("test", False, False, True),
        ("staging", True, False, False),
        ("production", True, True, False),
    ],
)
def test_environment_helpers(env, deployed, production, docs):
    s = Settings(database_url=DB, environment=env, secret_key="s", llm_provider="azure", _env_file=None)
    assert s.is_deployed is deployed
    assert s.is_production is production
    assert s.docs_enabled is docs


def test_api_docs_can_be_enabled_explicitly_in_staging():
    s = Settings(database_url=DB, environment="staging", secret_key="s", llm_provider="azure", api_docs_enabled=True, _env_file=None)
    assert s.docs_enabled is True


def test_local_falls_back_to_an_insecure_secret(monkeypatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    s = Settings(database_url=DB, environment="local", secret_key="", _env_file=None)
    assert s.secret_key


def test_unknown_environment_is_rejected():
    with pytest.raises(ValidationError):
        Settings(database_url=DB, environment="prod", secret_key="s", _env_file=None)


def test_staging_app_hides_the_api_docs(monkeypatch):
    from app.core import config
    from app.main import create_app

    staging = Settings(database_url=DB, environment="staging", secret_key="s", llm_provider="azure", _env_file=None)
    monkeypatch.setattr(config, "get_settings", lambda: staging)
    import app.main as main

    monkeypatch.setattr(main, "get_settings", lambda: staging)
    monkeypatch.setattr(main, "setup_observability", lambda _s: False)
    from fastapi.testclient import TestClient

    client = TestClient(create_app())
    assert client.get("/api/v1/docs").status_code == 404
    assert client.get("/api/v1/openapi.json").status_code == 404
