from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.features.identity.models import PasswordResetToken, RevokedToken, User


def get_user(session: Session, user_id: uuid.UUID) -> User | None:
    return session.get(User, user_id)


def get_user_by_email(session: Session, email: str) -> User | None:
    return session.scalars(select(User).where(User.email == email)).first()


def get_users(session: Session, user_ids: Iterable[uuid.UUID]) -> list[User]:
    ids = list(set(user_ids))
    if not ids:
        return []
    return list(session.scalars(select(User).where(User.id.in_(ids))))


def add(session: Session, obj) -> None:
    session.add(obj)
    session.flush()


def get_reset_token(session: Session, token_hash: str) -> PasswordResetToken | None:
    return session.scalars(
        select(PasswordResetToken).where(PasswordResetToken.token_hash == token_hash).with_for_update()
    ).first()


def delete_unused_reset_tokens(session: Session, user_id: uuid.UUID) -> None:
    session.execute(
        delete(PasswordResetToken).where(
            PasswordResetToken.user_id == user_id, PasswordResetToken.used_at.is_(None)
        )
    )


def is_token_revoked(session: Session, jti: str) -> bool:
    return session.scalar(select(RevokedToken.id).where(RevokedToken.jti == jti)) is not None


def revoke_token(session: Session, jti: str, expires_at: datetime) -> None:
    session.execute(
        insert(RevokedToken)
        .values(id=uuid.uuid4(), jti=jti, expires_at=expires_at)
        .on_conflict_do_nothing(index_elements=["jti"])
    )


def prune_revoked_tokens(session: Session, now: datetime) -> None:
    session.execute(delete(RevokedToken).where(RevokedToken.expires_at < now))
