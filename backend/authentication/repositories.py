"""
User repository for user-related data operations.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select

from apis.db import session_scope, utcnow

from .models import PasswordResetToken, UserAccount

# Columns Django's model_to_dict() returned for a UserAccount.
_USER_FIELDS = (
    "created_at", "updated_at", "id", "email", "password", "first_name", "last_name", "is_active",
    "is_staff", "date_joined", "profile", "company_name", "company_url", "avatar_url", "extra",
)


def _iso(dt: Optional[datetime]) -> Optional[str]:
    """
    Convert a datetime to ISO 8601 string.

    In some environments/serialization paths, datetime-like fields may already
    be strings when they reach this helper. To keep the repository layer
    resilient and avoid AttributeError on .utcoffset(), we accept strings as-is.
    """
    if not dt:
        return None

    # If the value is already a string, assume it's an ISO-like representation
    # and return it directly.
    if isinstance(dt, str):
        return dt

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def _user_to_dict(user: UserAccount) -> Dict[str, Any]:
    data = {field: getattr(user, field) for field in _USER_FIELDS}
    data["createdAt"] = _iso(user.created_at)
    data["updatedAt"] = _iso(user.updated_at)
    data["date_joined"] = _iso(user.date_joined)
    return data


class UserRepository:
    """Repository for user operations."""

    def __init__(self):
        self.entity_type = "user"

    def create(self, data: Dict[str, Any]) -> Dict[str, Any]:
        user = UserAccount(
            id=data["id"],
            email=data["email"],
            password=data["password"],
            first_name=data.get("first_name", ""),
            last_name=data.get("last_name", ""),
            is_active=data.get("is_active", True),
            is_staff=data.get("is_staff", False),
            date_joined=data.get("date_joined") or utcnow(),
            profile=data.get("profile") or {},
            company_name=data.get("company_name", ""),
            company_url=data.get("company_url", ""),
            avatar_url=data.get("avatar_url", ""),
            extra={k: v for k, v in data.items() if k not in {
                "id", "email", "password", "first_name", "last_name",
                "is_active", "is_staff", "date_joined", "profile", "company_name",
                "company_url", "avatar_url", "createdAt", "updatedAt", "type",
            }},
        )
        with session_scope() as s:
            s.add(user)
            s.flush()
            return _user_to_dict(user)

    def get_by_id(self, user_id: str) -> Optional[Dict[str, Any]]:
        with session_scope() as s:
            user = s.get(UserAccount, user_id)
            return _user_to_dict(user) if user else None

    def get_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        with session_scope() as s:
            user = s.scalars(select(UserAccount).where(UserAccount.email == email).limit(1)).first()
            return _user_to_dict(user) if user else None

    def update(self, user_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
        with session_scope() as s:
            user = s.get(UserAccount, user_id)
            if user is None:
                raise LookupError(f"UserAccount {user_id!r} does not exist")
            return self._apply_update(s, user, data)

    @staticmethod
    def _apply_update(s, user: UserAccount, data: Dict[str, Any]) -> Dict[str, Any]:
        fields = [
            "email", "password", "first_name", "last_name",
            "is_active", "is_staff", "profile", "company_name", "company_url", "avatar_url",
        ]
        for field in fields:
            if field in data:
                setattr(user, field, data[field])
        user.updated_at = utcnow()
        s.flush()
        return _user_to_dict(user)

    def get_all(self) -> List[Dict[str, Any]]:
        with session_scope() as s:
            return [_user_to_dict(u) for u in s.scalars(select(UserAccount).order_by(UserAccount.created_at.desc()))]

    def create_user(self, user_data: Dict[str, Any]) -> Dict[str, Any]:
        if self.get_by_email(user_data["email"]):
            raise ValueError(f"User with email '{user_data['email']}' already exists")
        return self.create(user_data)

    def save_reset_token(self, email: str, token: str, expires_at: str) -> Dict[str, Any]:
        dt = datetime.fromisoformat(expires_at)
        with session_scope() as s:
            item = PasswordResetToken(id=f"reset_token_{token}", email=email, token=token, expires_at=dt, used=False)
            s.add(item)
            s.flush()
        return {
            "id": item.id,
            "type": "password_reset_token",
            "email": item.email,
            "token": item.token,
            "expires_at": _iso(item.expires_at),
            "used": item.used,
            "created_at": _iso(item.created_at),
            "updated_at": _iso(item.updated_at),
        }

    def get_reset_token(self, token: str) -> Optional[Dict[str, Any]]:
        with session_scope() as s:
            item = s.scalars(select(PasswordResetToken).where(PasswordResetToken.token == token).limit(1)).first()
        if not item:
            return None
        return {
            "id": item.id,
            "type": "password_reset_token",
            "email": item.email,
            "token": item.token,
            "expires_at": _iso(item.expires_at),
            "used": item.used,
            "used_at": _iso(item.used_at),
            "created_at": _iso(item.created_at),
            "updated_at": _iso(item.updated_at),
        }

    def mark_reset_token_used(self, token: str) -> bool:
        with session_scope() as s:
            item = s.scalars(select(PasswordResetToken).where(PasswordResetToken.token == token).limit(1)).first()
            if not item:
                return False
            item.used = True
            item.used_at = utcnow()
            item.updated_at = utcnow()
        return True

    def save_user(self, user_data: Dict[str, Any]) -> Dict[str, Any]:
        return self.update(user_data["id"], user_data)

