"""Accounts, sign-in sessions and password resets."""

from __future__ import annotations

import hashlib
import logging
import secrets
import uuid
from collections.abc import Iterable
from datetime import timedelta

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import utcnow
from app.core.errors import AppError, Conflict, Unauthorized
from app.core.schemas import normalize_email
from app.core.security import TokenClaims, create_token, decode_token, hash_password, verify_password
from app.features.identity import repository as repo
from app.features.identity.models import PasswordResetToken, User
from app.features.identity.schemas import AccessToken, AuthTokens, UserOut, UserUpdate
from app.infrastructure.email import send_email

logger = logging.getLogger(__name__)

RESET_TOKEN_LIFETIME = timedelta(hours=1)
PASSWORD_RESET_SENT = "If an account exists for this email, a password reset link has been sent."
# Verified when the email is unknown so a miss costs as much as a wrong password.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


class InvalidResetToken(AppError):
    status_code, code, default_message = 400, "invalid_reset_token", "Invalid or expired reset link"


def hash_token(token: str) -> str:
    """SHA-256 hex of an emailed one-time token; tokens have 256 bits of entropy, so no salt is needed."""
    return hashlib.sha256(token.encode()).hexdigest()


# --- Users -----------------------------------------------------------------------


def get_user(session: Session, user_id: uuid.UUID) -> User | None:
    return repo.get_user(session, user_id)


def get_user_by_email(session: Session, email: str) -> User | None:
    return repo.get_user_by_email(session, normalize_email(email))


def get_users_by_ids(session: Session, user_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, User]:
    return {user.id: user for user in repo.get_users(session, user_ids)}


def create_user(
    session: Session, *, email: str, password: str, first_name: str = "", last_name: str = ""
) -> User:
    """Add a new active user and flush. The caller commits, so account creation can
    share a transaction with whatever grants the account access (an invite)."""
    email = normalize_email(email)
    if repo.get_user_by_email(session, email):
        raise Conflict("An account with this email already exists")
    user = User(
        email=email,
        password_hash=hash_password(password),
        first_name=first_name.strip(),
        last_name=last_name.strip(),
    )
    repo.add(session, user)
    return user


def update_profile(session: Session, user: User, changes: UserUpdate) -> User:
    for field, value in changes.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(user, field, value.strip())
    session.commit()
    return user


# --- Sessions --------------------------------------------------------------------


def issue_auth_tokens(user: User) -> AuthTokens:
    return AuthTokens(
        access_token=create_token(user.id, "access"),
        refresh_token=create_token(user.id, "refresh"),
        user=UserOut.model_validate(user),
    )


def login(session: Session, email: str, password: str) -> AuthTokens:
    user = repo.get_user_by_email(session, normalize_email(email))
    if user is None:
        verify_password(password, _DUMMY_HASH)
        raise Unauthorized("Invalid credentials")
    if not verify_password(password, user.password_hash):
        raise Unauthorized("Invalid credentials")
    if not user.is_active:
        raise Unauthorized("User account is disabled")
    return issue_auth_tokens(user)


def refresh(session: Session, refresh_token: str) -> AccessToken:
    claims = decode_token(refresh_token, "refresh")
    if repo.is_token_revoked(session, claims.token_id):
        raise Unauthorized("Token revoked")
    user = _token_user(session, claims)
    return AccessToken(access_token=create_token(user.id, "access"), user=UserOut.model_validate(user))


def logout(session: Session, refresh_token: str | None) -> None:
    """Revoke the refresh token. Never fails: a missing, expired or garbage token is already logged out."""
    if not refresh_token:
        return
    try:
        claims = decode_token(refresh_token, "refresh")
    except Unauthorized:
        return
    repo.prune_revoked_tokens(session, utcnow())
    repo.revoke_token(session, claims.token_id, claims.expires_at)
    session.commit()


def authenticate_access_token(session: Session, token: str) -> User:
    return _token_user(session, decode_token(token, "access"))


def _token_user(session: Session, claims: TokenClaims) -> User:
    """The active user a token belongs to, unless the token predates their last password reset."""
    user = repo.get_user(session, claims.user_id)
    if user is None or not user.is_active:
        raise Unauthorized("User not found or inactive")
    if user.tokens_valid_after is not None and claims.issued_at < user.tokens_valid_after:
        raise Unauthorized("Session ended; sign in again")
    return user


# --- Password reset --------------------------------------------------------------


def request_password_reset(session: Session, email: str) -> None:
    """Email a reset link if an active account exists. Always looks the same to the caller."""
    user = repo.get_user_by_email(session, normalize_email(email))
    if user is None or not user.is_active:
        return
    token = secrets.token_urlsafe(32)
    repo.delete_unused_reset_tokens(session, user.id)
    repo.add(
        session,
        PasswordResetToken(user_id=user.id, token_hash=hash_token(token), expires_at=utcnow() + RESET_TOKEN_LIFETIME),
    )
    session.commit()

    link = f"{get_settings().frontend_base_url.rstrip('/')}/reset-password?token={token}"
    try:
        send_email(
            user.email,
            "Reset your Saramsa password",
            "You requested a password reset for your Saramsa account.\n\n"
            f"Reset your password using this link (valid for 1 hour):\n{link}\n\n"
            "If you did not request this, you can ignore this email.",
            "<p>You requested a password reset for your Saramsa account.</p>"
            f'<p><a href="{link}">Reset your password</a> (valid for 1 hour)</p>'
            "<p>If you did not request this, you can ignore this email.</p>",
        )
    except Exception:
        logger.exception("Failed to send password reset email for user %s", user.id)


def confirm_password_reset(session: Session, token: str, new_password: str) -> None:
    reset = repo.get_reset_token(session, hash_token(token))
    if reset is None:
        raise InvalidResetToken()
    if reset.used_at is not None:
        raise InvalidResetToken("This reset link has already been used")
    if reset.expires_at <= utcnow():
        raise InvalidResetToken("This reset link has expired")
    user = repo.get_user(session, reset.user_id)
    if user is None or not user.is_active:
        raise InvalidResetToken()
    now = utcnow()
    user.password_hash = hash_password(new_password)
    user.tokens_valid_after = now
    reset.used_at = now
    session.commit()
