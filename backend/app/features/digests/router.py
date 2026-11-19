from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.db import get_session
from app.features.digests import service
from app.features.digests.schemas import DigestOut, SendOut, SubscriptionIn, SubscriptionOut
from app.features.workspaces import CurrentWorkspace

router = APIRouter(prefix="/digests", tags=["digests"])
SessionDep = Annotated[Session, Depends(get_session)]


@router.get("/subscription", response_model=SubscriptionOut)
def get_subscription(ctx: CurrentWorkspace, session: SessionDep):
    return service.get_subscription(session, ctx)


@router.put("/subscription", response_model=SubscriptionOut)
def set_subscription(body: SubscriptionIn, ctx: CurrentWorkspace, session: SessionDep):
    return service.set_subscription(session, ctx, body)


@router.get("/preview", response_model=DigestOut)
def preview(ctx: CurrentWorkspace, session: SessionDep):
    return service.preview(session, ctx)


@router.post("/send-now", response_model=SendOut)
def send_now(ctx: CurrentWorkspace, session: SessionDep):
    return service.send_now(session, ctx)
