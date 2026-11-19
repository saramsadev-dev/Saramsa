"""Identity: user accounts, sign-in (JWT access + refresh tokens), password reset.

Public interface for other slices:

- ``CurrentUser``: route dependency, the signed-in active ``User`` (401 otherwise).
- ``PlatformAdmin``: like ``CurrentUser`` but 403 unless ``user.is_platform_admin``.
- ``User``: the type ``CurrentUser`` resolves to (for annotations; never query it directly).
- ``get_user``, ``get_user_by_email``, ``get_users_by_ids``: look users up.
- ``create_user``: add a user and flush; the caller commits.
- ``issue_auth_tokens``: the login response (access + refresh token + user) for a user.
- ``AuthTokens``, ``NewUser``, ``UserOut``: the matching schemas.
"""

from app.features.identity.dependencies import CurrentUser, PlatformAdmin, get_current_user
from app.features.identity.models import User
from app.features.identity.schemas import AuthTokens, NewUser, UserOut
from app.features.identity.service import (
    create_user,
    get_user,
    get_user_by_email,
    get_users_by_ids,
    issue_auth_tokens,
)

__all__ = [
    "AuthTokens",
    "CurrentUser",
    "NewUser",
    "PlatformAdmin",
    "User",
    "UserOut",
    "create_user",
    "get_current_user",
    "get_user",
    "get_user_by_email",
    "get_users_by_ids",
    "issue_auth_tokens",
]
