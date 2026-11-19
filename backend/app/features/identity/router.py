from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.core.db import get_session
from app.core.rate_limit import rate_limit
from app.features.identity import service
from app.features.identity.dependencies import CurrentUser
from app.features.identity.schemas import (
    AccessToken,
    AuthTokens,
    LoginRequest,
    LogoutRequest,
    Message,
    PasswordResetConfirm,
    PasswordResetRequest,
    RefreshRequest,
    UserOut,
    UserUpdate,
)

router = APIRouter(tags=["identity"])
SessionDep = Annotated[Session, Depends(get_session)]


@router.post("/auth/login", response_model=AuthTokens, dependencies=[Depends(rate_limit("login", 10, 60))])
def login(body: LoginRequest, session: SessionDep):
    return service.login(session, body.email, body.password)


@router.post("/auth/refresh", response_model=AccessToken)
def refresh(body: RefreshRequest, session: SessionDep):
    return service.refresh(session, body.refresh_token)


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(session: SessionDep, body: LogoutRequest | None = None):
    service.logout(session, body.refresh_token if body else None)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/auth/password-reset/request",
    response_model=Message,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(rate_limit("password-reset", 5, 60))],
)
def request_password_reset(body: PasswordResetRequest, session: SessionDep):
    service.request_password_reset(session, body.email)
    return Message(message=service.PASSWORD_RESET_SENT)


@router.post("/auth/password-reset/confirm", status_code=status.HTTP_204_NO_CONTENT)
def confirm_password_reset(body: PasswordResetConfirm, session: SessionDep):
    service.confirm_password_reset(session, body.token, body.new_password)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserOut)
def get_me(user: CurrentUser):
    return user


@router.patch("/me", response_model=UserOut)
def update_me(body: UserUpdate, user: CurrentUser, session: SessionDep):
    return service.update_profile(session, user, body)
