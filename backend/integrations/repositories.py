"""
Integrations repository for integration-related data operations.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import delete, select, update
from sqlalchemy.exc import NoResultFound

from apis.db import atomic, session_scope, utcnow
from authentication.models import UserAccount
from .models import (
    FeedbackSource,
    IntegrationAccount,
    OAuthState,
    Organization,
    OrganizationMembership,
    PromptOverride,
    Project,
    ProjectLastViewed,
    ProjectRole,
    SlackFeedbackItem,
)


def _iso(value):
    if not value:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def _existing_id(s, model, value) -> Optional[str]:
    """FK assignment helper (old ORM: filter(id=str(value)).first()): the id
    when the row exists, else None."""
    if value is None:
        value = "None"
    return s.scalar(select(model.id).where(model.id == str(value)))


def _project_to_dict(project: Project) -> Dict[str, Any]:
    # Same keys/order as the old model_to_dict(project) output
    data = {
        "created_at": project.created_at,
        "updated_at": project.updated_at,
        "id": project.id,
        "user": project.user_id,
        "organization": project.organization_id,
        "name": project.name,
        "description": project.description,
        "status": project.status,
        "external_links": project.external_links,
        "metadata": project.metadata_,
        "last_analysis_id": project.last_analysis_id,
        "last_analyzed_at": project.last_analyzed_at,
    }
    data["userId"] = project.user_id
    data["organizationId"] = project.organization_id
    data["externalLinks"] = project.external_links or []
    data["createdAt"] = _iso(project.created_at)
    data["updatedAt"] = _iso(project.updated_at)
    if project.last_analyzed_at:
        data["lastAnalyzedAt"] = _iso(project.last_analyzed_at)
    data["type"] = "project"
    data.pop("external_links", None)
    return data


def _organization_to_dict(org: Organization) -> Dict[str, Any]:
    data = {
        "created_at": org.created_at,
        "updated_at": org.updated_at,
        "id": org.id,
        "name": org.name,
        "slug": org.slug,
        "description": org.description,
        "settings": org.settings,
        "metadata": org.metadata_,
        "created_by": org.created_by_id,
    }
    data["createdByUserId"] = org.created_by_id
    data["createdAt"] = _iso(org.created_at)
    data["updatedAt"] = _iso(org.updated_at)
    data["type"] = "organization"
    return data


def _organization_membership_to_dict(item: OrganizationMembership) -> Dict[str, Any]:
    return {
        "id": item.id,
        "organizationId": item.organization_id,
        "userId": item.user_id,
        "role": item.role,
        "status": item.status,
        "actorId": item.actor_id,
        "createdAt": _iso(item.created_at),
        "updatedAt": _iso(item.updated_at),
        "type": "organization_membership",
    }


def _prompt_override_to_dict(item: PromptOverride) -> Dict[str, Any]:
    return {
        "id": item.id,
        "scope": item.scope,
        "prompt_type": item.prompt_type,
        "organizationId": item.organization_id,
        "content": item.content,
        "is_active": item.is_active,
        "updatedByUserId": item.updated_by_id,
        "metadata": item.metadata_ or {},
        "createdAt": _iso(item.created_at),
        "updatedAt": _iso(item.updated_at),
        "type": "prompt_override",
    }


def _integration_to_dict(item: IntegrationAccount, *, include_credentials: bool = True) -> Dict[str, Any]:
    data = {
        "created_at": item.created_at,
        "updated_at": item.updated_at,
        "id": item.id,
        "user": item.user_id,
        "organization": item.organization_id,
        "provider": item.provider,
        "type": item.type,
        "account_name": item.account_name,
        "credentials": item.credentials,
        "config": item.config,
        "is_active": item.is_active,
    }
    data["userId"] = item.user_id
    data["organizationId"] = item.organization_id
    data["createdAt"] = _iso(item.created_at)
    data["updatedAt"] = _iso(item.updated_at)
    data["type"] = item.type
    # Flatten config fields to top level for frontend compatibility.
    # Slack OAuth stores displayName, status, metadata, scopes inside config.
    config = data.get("config") or {}
    if "displayName" in config and not data.get("displayName"):
        data["displayName"] = config["displayName"]
    if "status" in config and not data.get("status"):
        data["status"] = config["status"]
    if "metadata" in config and not data.get("metadata"):
        data["metadata"] = config["metadata"]
    if "scopes" in config and not data.get("scopes"):
        data["scopes"] = config["scopes"]
    # Fallbacks: derive status from is_active, displayName from account_name
    if not data.get("status"):
        data["status"] = "active" if item.is_active else "revoked"
    if not data.get("displayName"):
        data["displayName"] = item.account_name or f"{item.provider} integration"
    if not data.get("metadata"):
        data["metadata"] = {}
    if not data.get("scopes"):
        data["scopes"] = []
    if not include_credentials:
        data.pop("credentials", None)
        metadata = dict(data.get("metadata") or {})
        if "email" in metadata:
            metadata.pop("email", None)
        data["metadata"] = metadata
    return data


def _oauth_state_to_dict(item: OAuthState) -> Dict[str, Any]:
    return {
        "id": item.id,
        "type": "oauth_state",
        "userId": item.user_id,
        "provider": item.provider,
        "status": item.status,
        "expiresAt": _iso(item.expires_at),
        "createdAt": _iso(item.created_at),
        "updatedAt": _iso(item.updated_at),
        "metadata": item.metadata_ or {},
    }


def _feedback_source_to_dict(item: FeedbackSource) -> Dict[str, Any]:
    data = {
        "created_at": item.created_at,
        "updated_at": item.updated_at,
        "id": item.id,
        "user": item.user_id,
        "organization": item.organization_id,
        "project": item.project_id,
        "type": item.type,
        "provider": item.provider,
        "account_id": item.account_id,
        "status": item.status,
        "config": item.config,
        "metadata": item.metadata_,
    }
    data["userId"] = item.user_id
    data["organizationId"] = item.organization_id
    data["projectId"] = item.project_id
    data["accountId"] = item.account_id
    data["createdAt"] = _iso(item.created_at)
    data["updatedAt"] = _iso(item.updated_at)
    data["type"] = item.type
    data.pop("account_id", None)
    return data


def _first(s, model, *where, order_by=None):
    stmt = select(model).where(*where)
    if order_by is not None:
        stmt = stmt.order_by(*order_by) if isinstance(order_by, (list, tuple)) else stmt.order_by(order_by)
    return s.scalars(stmt.limit(1)).first()


def _all(s, model, *where, order_by=None):
    stmt = select(model).where(*where)
    if order_by is not None:
        stmt = stmt.order_by(*order_by) if isinstance(order_by, (list, tuple)) else stmt.order_by(order_by)
    return list(s.scalars(stmt))


class IntegrationsRepository:
    """Repository for integrations operations."""

    def __init__(self):
        self.entity_type = "integration_account"

    # Organizations
    def create_organization(self, data: Dict[str, Any]) -> Dict[str, Any]:
        with session_scope() as s:
            item = Organization(
                id=data["id"],
                name=data.get("name", ""),
                slug=data.get("slug", ""),
                description=data.get("description", ""),
                settings=data.get("settings", {}) or {},
                metadata_=data.get("metadata", {}) or {},
                created_by_id=_existing_id(s, UserAccount, data.get("createdByUserId")),
            )
            s.add(item)
            s.flush()
            return _organization_to_dict(item)

    def get_organization_by_id(self, organization_id: str) -> Optional[Dict[str, Any]]:
        with session_scope() as s:
            item = s.get(Organization, str(organization_id))
            return _organization_to_dict(item) if item else None

    def get_organization_by_slug(self, slug: str) -> Optional[Dict[str, Any]]:
        with session_scope() as s:
            item = _first(s, Organization, Organization.slug == slug)
            return _organization_to_dict(item) if item else None

    def list_organizations_for_user(self, user_id: str) -> List[Dict[str, Any]]:
        with session_scope() as s:
            member_org_ids = select(OrganizationMembership.organization_id).where(
                OrganizationMembership.user_id == str(user_id),
                OrganizationMembership.status == "active",
            )
            rows = _all(s, Organization, Organization.id.in_(member_org_ids), order_by=Organization.name)
            return [_organization_to_dict(row) for row in rows]

    def list_all_organizations(self) -> List[Dict[str, Any]]:
        with session_scope() as s:
            rows = _all(s, Organization, order_by=Organization.name)
            return [_organization_to_dict(row) for row in rows]

    def update_organization(self, organization_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
        with session_scope() as s:
            item = s.get(Organization, str(organization_id))
            if item is None:
                raise NoResultFound(f"Organization {organization_id} does not exist")
            item.name = data.get("name", item.name)
            item.slug = data.get("slug", item.slug)
            item.description = data.get("description", item.description)
            item.settings = data.get("settings", item.settings) or {}
            item.metadata_ = data.get("metadata", item.metadata_) or {}
            item.updated_at = utcnow()
            s.flush()
            return _organization_to_dict(item)

    def upsert_organization_membership(self, organization_id: str, user_id: str, role: str, actor_id: Optional[str] = None) -> Dict[str, Any]:
        with atomic() as s:
            item = _first(
                s,
                OrganizationMembership,
                OrganizationMembership.organization_id == str(organization_id),
                OrganizationMembership.user_id == str(user_id),
            )
            if item is None:
                item = OrganizationMembership(
                    id=f"organization_membership:{organization_id}:{user_id}",
                    organization_id=str(organization_id),
                    user_id=str(user_id),
                    role=role,
                    status="active",
                    actor_id=str(actor_id or ""),
                    updated_at=utcnow(),
                )
                s.add(item)
            else:
                item.role = role
                item.status = "active"
                item.actor_id = str(actor_id or "")
                item.updated_at = utcnow()
            s.flush()
            return _organization_membership_to_dict(item)

    def get_organization_membership(self, organization_id: str, user_id: str) -> Optional[Dict[str, Any]]:
        with session_scope() as s:
            item = _first(
                s,
                OrganizationMembership,
                OrganizationMembership.organization_id == str(organization_id),
                OrganizationMembership.user_id == str(user_id),
                OrganizationMembership.status == "active",
            )
            return _organization_membership_to_dict(item) if item else None

    def list_organization_memberships(self, organization_id: str) -> List[Dict[str, Any]]:
        with session_scope() as s:
            rows = _all(
                s,
                OrganizationMembership,
                OrganizationMembership.organization_id == str(organization_id),
                OrganizationMembership.status == "active",
                order_by=OrganizationMembership.created_at,
            )
            return [_organization_membership_to_dict(row) for row in rows]

    def delete_organization_membership(self, organization_id: str, user_id: str) -> bool:
        with session_scope() as s:
            result = s.execute(
                delete(OrganizationMembership).where(
                    OrganizationMembership.organization_id == str(organization_id),
                    OrganizationMembership.user_id == str(user_id),
                )
            )
            return result.rowcount > 0

    def delete_project_roles_for_user_in_organization(self, organization_id: str, user_id: str) -> int:
        with session_scope() as s:
            org_project_ids = select(Project.id).where(Project.organization_id == str(organization_id))
            result = s.execute(
                delete(ProjectRole).where(
                    ProjectRole.project_id.in_(org_project_ids),
                    ProjectRole.user_id == str(user_id),
                )
            )
            return result.rowcount

    def assign_legacy_records_to_organization(self, user_id: str, organization_id: str) -> None:
        user_id = str(user_id)
        organization_id = str(organization_id)
        now = utcnow()
        with session_scope() as s:
            for model in (Project, FeedbackSource, SlackFeedbackItem):
                s.execute(
                    update(model)
                    .where(model.user_id == user_id, model.organization_id.is_(None))
                    .values(organization_id=organization_id, updated_at=now)
                )
        self._reconcile_legacy_integration_accounts(user_id, organization_id, now=now)

        with session_scope() as s:
            org_project_ids = select(Project.id).where(Project.organization_id == organization_id)
            for model in (FeedbackSource, SlackFeedbackItem):
                s.execute(
                    update(model)
                    .where(model.organization_id.is_(None), model.project_id.in_(org_project_ids))
                    .values(organization_id=organization_id, updated_at=now)
                )

    def _reconcile_legacy_integration_accounts(self, user_id: str, organization_id: str, *, now) -> None:
        with session_scope() as s:
            legacy_accounts = _all(
                s,
                IntegrationAccount,
                IntegrationAccount.user_id == user_id,
                IntegrationAccount.organization_id.is_(None),
                order_by=(IntegrationAccount.created_at, IntegrationAccount.id),
            )
            for account in legacy_accounts:
                canonical = _first(
                    s,
                    IntegrationAccount,
                    IntegrationAccount.organization_id == organization_id,
                    IntegrationAccount.provider == account.provider,
                    IntegrationAccount.type == self.entity_type,
                    IntegrationAccount.id != account.id,
                )
                if canonical:
                    config = dict(canonical.config or {})
                    duplicates = list(config.get("legacyDuplicates") or [])
                    duplicates.append(
                        {
                            "id": account.id,
                            "userId": account.user_id,
                            "accountName": account.account_name,
                            "createdAt": _iso(account.created_at),
                        }
                    )
                    config["legacyDuplicates"] = duplicates
                    canonical.config = config
                    canonical.updated_at = now
                    s.delete(account)
                    s.flush()
                    continue

                account.organization_id = organization_id
                account.updated_at = now
                s.flush()

    def get_prompt_override(self, scope: str, prompt_type: str, organization_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        where = [PromptOverride.scope == scope, PromptOverride.prompt_type == prompt_type, PromptOverride.is_active.is_(True)]
        if scope == "organization":
            where.append(PromptOverride.organization_id == str(organization_id))
        else:
            where.append(PromptOverride.organization_id.is_(None))
        with session_scope() as s:
            item = _first(s, PromptOverride, *where, order_by=PromptOverride.updated_at.desc())
            return _prompt_override_to_dict(item) if item else None

    def list_prompt_overrides(self, scope: Optional[str] = None, organization_id: Optional[str] = None) -> List[Dict[str, Any]]:
        where = [PromptOverride.is_active.is_(True)]
        if scope:
            where.append(PromptOverride.scope == scope)
        if organization_id is not None:
            where.append(PromptOverride.organization_id == str(organization_id))
        with session_scope() as s:
            rows = _all(
                s,
                PromptOverride,
                *where,
                order_by=(PromptOverride.scope, PromptOverride.prompt_type, PromptOverride.updated_at.desc()),
            )
            return [_prompt_override_to_dict(row) for row in rows]

    def upsert_prompt_override(
        self,
        *,
        scope: str,
        prompt_type: str,
        content: str,
        updated_by_user_id: str,
        organization_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        where = [PromptOverride.scope == scope, PromptOverride.prompt_type == prompt_type]
        if scope == "organization":
            where.append(PromptOverride.organization_id == str(organization_id))
        else:
            where.append(PromptOverride.organization_id.is_(None))

        with session_scope() as s:
            item = _first(s, PromptOverride, *where)
            if item:
                item.content = content
                item.is_active = True
                item.updated_by_id = _existing_id(s, UserAccount, updated_by_user_id)
                item.updated_at = utcnow()
                s.flush()
                return _prompt_override_to_dict(item)

            item = PromptOverride(
                id=f"prompt_override:{scope}:{organization_id or 'platform'}:{prompt_type}",
                scope=scope,
                prompt_type=prompt_type,
                organization_id=_existing_id(s, Organization, organization_id) if organization_id else None,
                content=content,
                is_active=True,
                updated_by_id=_existing_id(s, UserAccount, updated_by_user_id),
                metadata_={},
            )
            s.add(item)
            s.flush()
            return _prompt_override_to_dict(item)

    def delete_prompt_override(self, scope: str, prompt_type: str, organization_id: Optional[str] = None) -> bool:
        where = [PromptOverride.scope == scope, PromptOverride.prompt_type == prompt_type]
        if scope == "organization":
            where.append(PromptOverride.organization_id == str(organization_id))
        else:
            where.append(PromptOverride.organization_id.is_(None))
        with session_scope() as s:
            return s.execute(delete(PromptOverride).where(*where)).rowcount > 0

    # OAuth state (Slack install flow)
    def create_oauth_state(
        self,
        state_id: str,
        user_id: str,
        provider: str = "slack",
        expires_at: Optional[datetime] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        with session_scope() as s:
            item = OAuthState(
                id=state_id,
                user_id=_existing_id(s, UserAccount, user_id),
                provider=provider,
                status="active",
                expires_at=expires_at,
                metadata_=metadata or {},
            )
            s.add(item)
            s.flush()
            return _oauth_state_to_dict(item)

    def get_oauth_state(self, state_id: str) -> Optional[Dict[str, Any]]:
        with session_scope() as s:
            item = _first(s, OAuthState, OAuthState.id == state_id, OAuthState.status == "active")
            if not item:
                return None
            if item.expires_at and item.expires_at <= utcnow():
                item.status = "expired"
                item.updated_at = utcnow()
                return None
            return _oauth_state_to_dict(item)

    def delete_oauth_state(self, state_id: str) -> bool:
        with session_scope() as s:
            return s.execute(delete(OAuthState).where(OAuthState.id == state_id)).rowcount > 0

    def create_integration_account(self, data: Dict[str, Any]) -> Dict[str, Any]:
        with session_scope() as s:
            item = IntegrationAccount(
                id=data["id"],
                user_id=_existing_id(s, UserAccount, data.get("userId")),
                organization_id=_existing_id(s, Organization, data.get("organizationId")),
                provider=data.get("provider", ""),
                type=self.entity_type,
                account_name=data.get("account_name", data.get("name", "")),
                credentials=data.get("credentials", {}),
                config={k: v for k, v in data.items() if k not in {
                    "id", "userId", "provider", "account_name", "name", "credentials",
                    "type", "createdAt", "updatedAt",
                }},
                is_active=data.get("is_active", True),
            )
            s.add(item)
            s.flush()
            return _integration_to_dict(item)

    def create_or_update_integration_account(self, data: Dict[str, Any]) -> Dict[str, Any]:
        organization_id = str(data.get("organizationId") or "")
        provider = data.get("provider")
        if organization_id and provider:
            existing = self.get_by_organization_and_provider(organization_id, provider)
            if existing:
                updated = {**existing, **data}
                return self.update(existing["id"], updated)
        return self.create_integration_account(data)

    def get_by_id(self, account_id: str) -> Optional[Dict[str, Any]]:
        with session_scope() as s:
            item = s.get(IntegrationAccount, account_id)
            return _integration_to_dict(item) if item else None

    def get_account_organization_id(self, account_id: str) -> Optional[str]:
        """Return the owning organization id for an account, or None if absent."""
        with session_scope() as s:
            row = s.execute(
                select(IntegrationAccount.organization_id).where(IntegrationAccount.id == str(account_id))
            ).first()
        if not row:
            return None
        org_id = row[0]
        return str(org_id) if org_id else None

    def get_integration_account(self, user_id: str, account_id: str, organization_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        if organization_id is not None:
            where = [IntegrationAccount.id == account_id, IntegrationAccount.organization_id == str(organization_id)]
        else:
            where = [IntegrationAccount.id == account_id, IntegrationAccount.user_id == str(user_id)]
        with session_scope() as s:
            item = _first(s, IntegrationAccount, *where)
            return _integration_to_dict(item) if item else None

    def get_integration_account_for_display(
        self,
        user_id: str,
        account_id: str,
        organization_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        if organization_id is not None:
            where = [IntegrationAccount.id == account_id, IntegrationAccount.organization_id == str(organization_id)]
        else:
            where = [IntegrationAccount.id == account_id, IntegrationAccount.user_id == str(user_id)]
        with session_scope() as s:
            item = _first(s, IntegrationAccount, *where)
            return _integration_to_dict(item, include_credentials=False) if item else None

    def get_by_user(self, user_id: str) -> List[Dict[str, Any]]:
        with session_scope() as s:
            items = _all(
                s,
                IntegrationAccount,
                IntegrationAccount.user_id == str(user_id),
                IntegrationAccount.type == self.entity_type,
                order_by=IntegrationAccount.created_at.desc(),
            )
            return [_integration_to_dict(i) for i in items]

    def get_by_organization(self, organization_id: str) -> List[Dict[str, Any]]:
        with session_scope() as s:
            items = _all(
                s,
                IntegrationAccount,
                IntegrationAccount.organization_id == str(organization_id),
                IntegrationAccount.type == self.entity_type,
                order_by=IntegrationAccount.created_at.desc(),
            )
            return [_integration_to_dict(i, include_credentials=False) for i in items]

    def get_integration_accounts_by_user(self, user_id: str) -> List[Dict[str, Any]]:
        return self.get_by_user(user_id)

    def get_by_user_and_provider(self, user_id: str, provider: str) -> Optional[Dict[str, Any]]:
        with session_scope() as s:
            item = _first(
                s,
                IntegrationAccount,
                IntegrationAccount.user_id == str(user_id),
                IntegrationAccount.provider == provider,
                IntegrationAccount.type == self.entity_type,
            )
            return _integration_to_dict(item) if item else None

    def get_by_organization_and_provider(self, organization_id: str, provider: str) -> Optional[Dict[str, Any]]:
        with session_scope() as s:
            item = _first(
                s,
                IntegrationAccount,
                IntegrationAccount.organization_id == str(organization_id),
                IntegrationAccount.provider == provider,
                IntegrationAccount.type == self.entity_type,
            )
            return _integration_to_dict(item) if item else None

    def update(self, account_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
        with session_scope() as s:
            item = s.get(IntegrationAccount, account_id)
            if item is None:
                raise NoResultFound(f"IntegrationAccount {account_id} does not exist")
            item.provider = data.get("provider", item.provider)
            item.account_name = data.get("account_name", data.get("name", item.account_name))
            item.credentials = data.get("credentials", item.credentials)
            item.config = {**(item.config or {}), **data.get("config", {})}
            item.is_active = data.get("is_active", item.is_active)
            if "organizationId" in data:
                item.organization_id = _existing_id(s, Organization, data.get("organizationId"))
            item.updated_at = utcnow()
            s.flush()
            return _integration_to_dict(item)

    def delete(self, account_id: str) -> bool:
        with session_scope() as s:
            return s.execute(delete(IntegrationAccount).where(IntegrationAccount.id == account_id)).rowcount > 0

    def delete_integration_account(self, user_id: str, account_id: str, organization_id: Optional[str] = None) -> bool:
        if organization_id is not None:
            where = [IntegrationAccount.id == account_id, IntegrationAccount.organization_id == str(organization_id)]
        else:
            where = [IntegrationAccount.id == account_id, IntegrationAccount.user_id == str(user_id)]
        with session_scope() as s:
            return s.execute(delete(IntegrationAccount).where(*where)).rowcount > 0

    # Feedback source (Slack sources per project)
    def create_feedback_source(self, data: Dict[str, Any]) -> Dict[str, Any]:
        with session_scope() as s:
            item = FeedbackSource(
                id=data["id"],
                user_id=_existing_id(s, UserAccount, data.get("userId")),
                organization_id=_existing_id(s, Organization, data.get("organizationId")),
                project_id=_existing_id(s, Project, data.get("projectId")),
                type=data.get("type", "feedbackSource"),
                provider=data.get("provider", "slack"),
                account_id=data.get("accountId", ""),
                status=data.get("status", "active"),
                config=data.get("config", {}) or {},
                metadata_={k: v for k, v in data.items() if k not in {
                    "id", "type", "userId", "projectId", "provider", "accountId",
                    "status", "config", "createdAt", "updatedAt",
                }},
            )
            s.add(item)
            s.flush()
            return _feedback_source_to_dict(item)

    def get_feedback_sources_by_project(self, project_id: str) -> List[Dict[str, Any]]:
        with session_scope() as s:
            rows = _all(
                s,
                FeedbackSource,
                FeedbackSource.project_id == str(project_id),
                FeedbackSource.type == "feedbackSource",
                order_by=FeedbackSource.created_at.desc(),
            )
            return [_feedback_source_to_dict(row) for row in rows]

    def get_feedback_source(self, source_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        where = [FeedbackSource.id == str(source_id), FeedbackSource.type == "feedbackSource"]
        if user_id is not None:
            where.append(FeedbackSource.user_id == str(user_id))
        with session_scope() as s:
            row = _first(s, FeedbackSource, *where)
            return _feedback_source_to_dict(row) if row else None

    def update_feedback_source(self, source_id: str, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        with session_scope() as s:
            row = _first(s, FeedbackSource, FeedbackSource.id == str(source_id), FeedbackSource.type == "feedbackSource")
            if not row:
                return None
            if "status" in data:
                row.status = data.get("status") or row.status
            if "accountId" in data:
                row.account_id = data.get("accountId") or row.account_id
            if "config" in data:
                row.config = data.get("config") or {}
            if "metadata" in data:
                row.metadata_ = data.get("metadata") or {}
            row.updated_at = utcnow()
            s.flush()
            return _feedback_source_to_dict(row)

    def delete_feedback_source(self, source_id: str, user_id: Optional[str] = None) -> bool:
        where = [FeedbackSource.id == str(source_id), FeedbackSource.type == "feedbackSource"]
        if user_id is not None:
            where.append(FeedbackSource.user_id == str(user_id))
        with session_scope() as s:
            return s.execute(delete(FeedbackSource).where(*where)).rowcount > 0

    def get_active_feedback_sources_by_provider(self, provider: str) -> List[Dict[str, Any]]:
        with session_scope() as s:
            rows = _all(
                s,
                FeedbackSource,
                FeedbackSource.provider == provider,
                FeedbackSource.type == "feedbackSource",
                FeedbackSource.status == "active",
                order_by=FeedbackSource.created_at,
            )
            return [_feedback_source_to_dict(row) for row in rows]

    def get_feedback_sources_by_account(self, account_id: str) -> List[Dict[str, Any]]:
        with session_scope() as s:
            rows = _all(
                s,
                FeedbackSource,
                FeedbackSource.account_id == str(account_id),
                FeedbackSource.type == "feedbackSource",
                order_by=FeedbackSource.created_at.desc(),
            )
            return [_feedback_source_to_dict(row) for row in rows]

    def delete_feedback_sources_by_account(self, account_id: str) -> int:
        with session_scope() as s:
            return s.execute(
                delete(FeedbackSource).where(
                    FeedbackSource.account_id == str(account_id),
                    FeedbackSource.type == "feedbackSource",
                )
            ).rowcount

    def create_project(self, data: Dict[str, Any]) -> Dict[str, Any]:
        with session_scope() as s:
            project = Project(
                id=data["id"],
                user_id=_existing_id(s, UserAccount, data.get("userId")),
                organization_id=_existing_id(s, Organization, data.get("organizationId")),
                name=data.get("name", ""),
                description=data.get("description", ""),
                status=data.get("status", "active"),
                external_links=data.get("externalLinks", []),
                metadata_={k: v for k, v in data.items() if k not in {
                    "id", "userId", "name", "description", "status", "externalLinks",
                    "createdAt", "updatedAt", "type",
                }},
                last_analysis_id=data.get("lastAnalysisId", ""),
                last_analyzed_at=datetime.fromisoformat(data["lastAnalyzedAt"]) if data.get("lastAnalyzedAt") else None,
            )
            s.add(project)
            s.flush()
            return _project_to_dict(project)

    def get_projects_by_user(self, user_id: str, organization_id: Optional[str] = None) -> List[Dict[str, Any]]:
        where = [Project.user_id == str(user_id)]
        if organization_id is not None:
            where.append(Project.organization_id == str(organization_id))
        with session_scope() as s:
            projects = _all(s, Project, *where, order_by=Project.created_at.desc())
            return [_project_to_dict(p) for p in projects]

    def mark_project_viewed(self, user_id: str, project_id: str) -> None:
        """Upsert the current user's last-viewed timestamp for a project."""
        with atomic() as s:
            row = _first(
                s,
                ProjectLastViewed,
                ProjectLastViewed.project_id == str(project_id),
                ProjectLastViewed.user_id == str(user_id),
            )
            if row is None:
                s.add(ProjectLastViewed(project_id=str(project_id), user_id=str(user_id), viewed_at=utcnow()))
            else:
                row.viewed_at = utcnow()

    def get_last_viewed_map(self, user_id: str, project_ids: List[str]) -> Dict[str, str]:
        """Return {project_id: viewed_at ISO string} for the given user + projects."""
        if not project_ids:
            return {}
        with session_scope() as s:
            rows = s.execute(
                select(ProjectLastViewed.project_id, ProjectLastViewed.viewed_at).where(
                    ProjectLastViewed.user_id == str(user_id),
                    ProjectLastViewed.project_id.in_([str(pid) for pid in project_ids]),
                )
            ).all()
        return {pid: _iso(viewed_at) for pid, viewed_at in rows}

    def get_projects_by_organization(self, organization_id: str) -> List[Dict[str, Any]]:
        with session_scope() as s:
            projects = _all(
                s, Project, Project.organization_id == str(organization_id), order_by=Project.created_at.desc()
            )
            return [_project_to_dict(p) for p in projects]

    def get_project_by_id(self, project_id: str) -> Optional[Dict[str, Any]]:
        with session_scope() as s:
            project = s.get(Project, str(project_id))
            return _project_to_dict(project) if project else None

    def get_project(self, project_id: str, user_id: str) -> Optional[Dict[str, Any]]:
        with session_scope() as s:
            project = _first(s, Project, Project.id == str(project_id), Project.user_id == str(user_id))
            return _project_to_dict(project) if project else None

    def update_project(self, project_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
        with session_scope() as s:
            project = s.get(Project, str(project_id))
            if project is None:
                raise NoResultFound(f"Project {project_id} does not exist")
            project.name = data.get("name", project.name)
            project.description = data.get("description", project.description)
            project.status = data.get("status", project.status)
            if "externalLinks" in data:
                project.external_links = data.get("externalLinks") or []
            if "organizationId" in data:
                project.organization_id = _existing_id(s, Organization, data.get("organizationId"))
            if "lastAnalysisId" in data:
                project.last_analysis_id = data.get("lastAnalysisId") or ""
            if data.get("lastAnalyzedAt"):
                project.last_analyzed_at = datetime.fromisoformat(data["lastAnalyzedAt"])
            project.updated_at = utcnow()
            s.flush()
            return _project_to_dict(project)

    def delete_project(self, project_id: str, user_id: Optional[str] = None) -> bool:
        where = [Project.id == str(project_id)]
        if user_id is not None:
            where.append(Project.user_id == str(user_id))
        with session_scope() as s:
            return s.execute(delete(Project).where(*where)).rowcount > 0

    def check_external_project_exists(
        self,
        provider: str,
        external_id: str,
        user_id: Optional[str] = None,
        organization_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        where = []
        if organization_id:
            where.append(Project.organization_id == str(organization_id))
        elif user_id:
            where.append(Project.user_id == str(user_id))
        with session_scope() as s:
            for project in _all(s, Project, *where):
                links = project.external_links or []
                for link in links:
                    if link.get("provider") == provider and str(link.get("externalId")) == str(external_id):
                        return _project_to_dict(project)
        return None
