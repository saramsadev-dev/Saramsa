from __future__ import annotations

from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core import log_context
from app.core.db import get_session
from app.core.errors import Forbidden, Unauthorized
from app.features.identity import service
from app.features.identity.models import User

_bearer = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    session: Annotated[Session, Depends(get_session)],
) -> User:
    if credentials is None:
        raise Unauthorized()
    user = service.authenticate_access_token(session, credentials.credentials)
    log_context.bind(user_id=user.id)
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_platform_admin(user: CurrentUser) -> User:
    if not user.is_platform_admin:
        raise Forbidden("Only Saramsa platform admins can do this")
    return user


PlatformAdmin = Annotated[User, Depends(get_platform_admin)]
