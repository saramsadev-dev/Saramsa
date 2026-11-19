"""Password hashing and JWT access/refresh tokens."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal

import bcrypt
import jwt

from app.core.config import get_settings
from app.core.errors import Unauthorized

TokenType = Literal["access", "refresh"]
_ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=get_settings().password_hash_rounds)).decode()


def verify_password(password: str, password_hash: str) -> bool:
    if not password_hash:
        return False
    try:
        return bcrypt.checkpw(password.encode(), password_hash.encode())
    except ValueError:
        return False


@dataclass(frozen=True)
class TokenClaims:
    user_id: uuid.UUID
    token_id: str
    token_type: TokenType
    issued_at: datetime
    expires_at: datetime


def create_token(user_id: uuid.UUID, token_type: TokenType) -> str:
    settings = get_settings()
    lifetime = settings.access_token_lifetime if token_type == "access" else settings.refresh_token_lifetime
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "jti": uuid.uuid4().hex,
        "type": token_type,
        # Sub-second precision so a token minted right after a password reset is not
        # mistaken for one issued before it (users.tokens_valid_after).
        "iat": now.timestamp(),
        "exp": now + lifetime,
    }
    return jwt.encode(payload, settings.secret_key, algorithm=_ALGORITHM)


def decode_token(token: str, expected_type: TokenType) -> TokenClaims:
    try:
        payload = jwt.decode(token, get_settings().secret_key, algorithms=[_ALGORITHM])
    except jwt.ExpiredSignatureError as exc:
        raise Unauthorized("Token expired") from exc
    except jwt.PyJWTError as exc:
        raise Unauthorized("Invalid token") from exc
    if payload.get("type") != expected_type:
        raise Unauthorized("Wrong token type")
    try:
        user_id = uuid.UUID(payload["sub"])
    except (KeyError, ValueError) as exc:
        raise Unauthorized("Invalid token") from exc
    return TokenClaims(
        user_id=user_id,
        token_id=payload["jti"],
        token_type=expected_type,
        issued_at=datetime.fromtimestamp(payload["iat"], tz=timezone.utc),
        expires_at=datetime.fromtimestamp(payload["exp"], tz=timezone.utc),
    )
