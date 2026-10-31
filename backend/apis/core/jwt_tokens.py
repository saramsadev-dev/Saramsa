"""JWT access/refresh tokens, wire-compatible with the SimpleJWT tokens the
Django backend issued (HS256, ``token_type``/``exp``/``iat``/``jti``/``user_id``
claims, signed with SECRET_KEY). Tokens issued before the switch keep working,
and a rollback to Django would accept tokens issued here.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

import jwt

from apis.config import settings


class TokenError(Exception):
    """Raised for an invalid, expired or wrong-type token."""


class Token(dict):
    """A decoded token payload with SimpleJWT-like helpers."""

    token_type = ""
    lifetime = timedelta()

    @classmethod
    def for_user_id(cls, user_id: str) -> "Token":
        now = datetime.now(timezone.utc)
        token = cls(
            token_type=cls.token_type,
            exp=int((now + cls.lifetime).timestamp()),
            iat=int(now.timestamp()),
            jti=uuid.uuid4().hex,
            user_id=str(user_id),
        )
        return token

    @classmethod
    def decode(cls, raw: str) -> "Token":
        try:
            payload: Dict[str, Any] = jwt.decode(
                raw,
                settings.JWT_SIGNING_KEY,
                algorithms=[settings.JWT_ALGORITHM],
                options={"require": ["exp", "token_type"]},
            )
        except jwt.ExpiredSignatureError as exc:
            raise TokenError("Token is invalid or expired") from exc
        except jwt.PyJWTError as exc:
            raise TokenError("Token is invalid or expired") from exc
        if payload.get("token_type") != cls.token_type:
            raise TokenError("Token has wrong type")
        if "jti" not in payload:
            raise TokenError("Token has no id")
        return cls(payload)

    def encode(self) -> str:
        return jwt.encode(dict(self), settings.JWT_SIGNING_KEY, algorithm=settings.JWT_ALGORITHM)

    def __str__(self) -> str:  # SimpleJWT: str(token) is the encoded JWT
        return self.encode()


class AccessToken(Token):
    token_type = "access"
    lifetime = settings.ACCESS_TOKEN_LIFETIME


class RefreshToken(Token):
    token_type = "refresh"
    lifetime = settings.REFRESH_TOKEN_LIFETIME

    # Claims SimpleJWT does not copy from a refresh token to its access token.
    _NO_COPY = {"token_type", "exp", "iat", "jti"}

    @property
    def access_token(self) -> AccessToken:
        """New access token carrying this refresh token's custom claims."""
        access = AccessToken.for_user_id(self["user_id"])
        for claim, value in self.items():
            if claim not in self._NO_COPY:
                access[claim] = value
        return access


def refresh_token_for_user(user_data: Dict[str, Any]) -> RefreshToken:
    """Refresh token with the claims the login/refresh/org-switch flows add."""
    profile = user_data.get("profile") or {}
    refresh = RefreshToken.for_user_id(user_data.get("id"))
    refresh["email"] = user_data.get("email")
    refresh["is_staff"] = user_data.get("is_staff", False)
    refresh["profile_role"] = profile.get("role", "user")
    if profile.get("active_organization_id"):
        refresh["active_organization_id"] = profile["active_organization_id"]
    return refresh


def tokens_for_user(user_data: Dict[str, Any]) -> Dict[str, str]:
    refresh = refresh_token_for_user(user_data)
    return {"access": refresh.access_token.encode(), "refresh": refresh.encode()}
