"""Reusable identity test helpers, loaded for every test by ``app/conftest.py``.

    def test_something(client, make_user):
        user = make_user()                      # active user, password DEFAULT_PASSWORD
        resp = client.get("/api/v1/me", headers=auth_headers(user))

``auth_headers`` is a plain function: ``from app.features.identity.tests.fixtures import auth_headers``.
"""

from __future__ import annotations

import uuid

import pytest

from app.core.db import session_scope
from app.core.security import create_token
from app.features.identity import User, create_user

__all__ = ["make_user"]

DEFAULT_PASSWORD = "correct-horse-42"


def auth_headers(user: User) -> dict[str, str]:
    """``Authorization`` header carrying a fresh access token for ``user``."""
    return {"Authorization": f"Bearer {create_token(user.id, 'access')}"}


@pytest.fixture
def make_user():
    """Factory: ``make_user(email=None, *, password=DEFAULT_PASSWORD, first_name="Test",
    last_name="User", is_active=True, is_platform_admin=False) -> User`` (committed)."""

    def _make(
        email: str | None = None,
        *,
        password: str = DEFAULT_PASSWORD,
        first_name: str = "Test",
        last_name: str = "User",
        is_active: bool = True,
        is_platform_admin: bool = False,
    ) -> User:
        with session_scope() as session:
            user = create_user(
                session,
                email=email or f"user-{uuid.uuid4().hex[:10]}@example.com",
                password=password,
                first_name=first_name,
                last_name=last_name,
            )
            user.is_active = is_active
            user.is_platform_admin = is_platform_admin
        return user

    return _make
