from __future__ import annotations

import uuid

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.features.integrations.models import IntegrationAccount, OAuthState


def add(session: Session, obj) -> None:
    session.add(obj)
    session.flush()


def list_accounts(session: Session, workspace_id: uuid.UUID) -> list[IntegrationAccount]:
    return list(
        session.scalars(
            select(IntegrationAccount)
            .where(IntegrationAccount.workspace_id == workspace_id)
            .order_by(IntegrationAccount.provider)
        )
    )


def get_account(session: Session, workspace_id: uuid.UUID, account_id: uuid.UUID) -> IntegrationAccount | None:
    return session.scalars(
        select(IntegrationAccount).where(
            IntegrationAccount.id == account_id, IntegrationAccount.workspace_id == workspace_id
        )
    ).first()


def get_account_by_provider(
    session: Session, workspace_id: uuid.UUID, provider: str, *, for_update: bool = False
) -> IntegrationAccount | None:
    query = select(IntegrationAccount).where(
        IntegrationAccount.workspace_id == workspace_id, IntegrationAccount.provider == provider
    )
    if for_update:
        query = query.with_for_update()
    return session.scalars(query).first()


def take_oauth_state(session: Session, state: str, provider: str) -> OAuthState | None:
    """Delete and return the pending install with this state (single use)."""
    return session.scalars(
        delete(OAuthState)
        .where(OAuthState.state == state, OAuthState.provider == provider)
        .returning(OAuthState)
    ).first()
