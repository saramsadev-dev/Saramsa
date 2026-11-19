from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import ConfigDict, Field

from app.core.schemas import ApiModel, EmailAddress

#: Password rules for every place a password is set.
Password = Annotated[str, Field(min_length=6, max_length=256)]


class UserOut(ApiModel):
    id: uuid.UUID
    email: str
    first_name: str
    last_name: str
    company_name: str
    company_url: str
    avatar_url: str
    is_platform_admin: bool
    created_at: datetime


class AuthTokens(ApiModel):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"
    user: UserOut


class AccessToken(ApiModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    user: UserOut


class LoginRequest(ApiModel):
    # Plain strings, not EmailAddress: a malformed email must get the same 401 as a wrong password.
    email: str = Field(max_length=254)
    password: str = Field(max_length=256)


class RefreshRequest(ApiModel):
    refresh_token: str = Field(max_length=4096)


class LogoutRequest(ApiModel):
    refresh_token: str | None = Field(None, max_length=4096)


class PasswordResetRequest(ApiModel):
    email: str = Field(max_length=254)


class PasswordResetConfirm(ApiModel):
    token: str = Field(max_length=256)
    new_password: Password


class Message(ApiModel):
    message: str


class UserUpdate(ApiModel):
    model_config = ConfigDict(extra="forbid")

    first_name: str | None = Field(None, max_length=150)
    last_name: str | None = Field(None, max_length=150)
    company_name: str | None = Field(None, max_length=255)
    company_url: str | None = Field(None, max_length=500)
    avatar_url: str | None = Field(None, max_length=500)


class NewUser(ApiModel):
    """Fields a new account is created with (used by invite registration)."""

    email: EmailAddress
    password: Password
    first_name: str = Field("", max_length=150)
    last_name: str = Field("", max_length=150)
