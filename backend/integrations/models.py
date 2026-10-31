"""SQLAlchemy models for integrations.

Generated from the Django models and the live schema (same tables, columns,
index and constraint names), then hand-maintained.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, List, Optional

from sqlalchemy import (BigInteger, Boolean, CheckConstraint, Date, DateTime, Double, ForeignKey,
                        Index, Integer, Numeric, String, Text, UniqueConstraint, Uuid, text)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from apis.db import Base, utcnow


def _gen_view_id():
    return uuid.uuid4().hex


class Organization(Base):
    __tablename__ = "organizations"

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, default='')
    slug: Mapped[str] = mapped_column(String(255), nullable=False, default='')
    description: Mapped[str] = mapped_column(Text, nullable=False, default='')
    settings: Mapped[Any] = mapped_column(JSONB, nullable=False, default=dict)
    metadata_: Mapped[Any] = mapped_column('metadata', JSONB, nullable=False, default=dict)
    created_by_id: Mapped[Optional[str]] = mapped_column('created_by_user_id', String(64), ForeignKey("users.id", ondelete="SET NULL", name="organizations_created_by_user_id_ca7323f9_fk_users_id"), nullable=True)

    created_by: Mapped[Optional["UserAccount"]] = relationship("UserAccount", foreign_keys=[created_by_id], back_populates="created_organizations")
    memberships: Mapped[List["OrganizationMembership"]] = relationship("OrganizationMembership", foreign_keys="OrganizationMembership.organization_id", back_populates="organization", passive_deletes=True)
    invites: Mapped[List["OrganizationInvite"]] = relationship("OrganizationInvite", foreign_keys="OrganizationInvite.organization_id", back_populates="organization", passive_deletes=True)
    prompt_overrides: Mapped[List["PromptOverride"]] = relationship("PromptOverride", foreign_keys="PromptOverride.organization_id", back_populates="organization", passive_deletes=True)
    projects: Mapped[List["Project"]] = relationship("Project", foreign_keys="Project.organization_id", back_populates="organization", passive_deletes=True)
    integration_accounts: Mapped[List["IntegrationAccount"]] = relationship("IntegrationAccount", foreign_keys="IntegrationAccount.organization_id", back_populates="organization", passive_deletes=True)
    feedback_sources: Mapped[List["FeedbackSource"]] = relationship("FeedbackSource", foreign_keys="FeedbackSource.organization_id", back_populates="organization", passive_deletes=True)
    slack_feedback_items: Mapped[List["SlackFeedbackItem"]] = relationship("SlackFeedbackItem", foreign_keys="SlackFeedbackItem.organization_id", back_populates="organization", passive_deletes=True)
    asana_task_mappings: Mapped[List["AsanaTaskMapping"]] = relationship("AsanaTaskMapping", foreign_keys="AsanaTaskMapping.organization_id", back_populates="organization", passive_deletes=True)

    __table_args__ = (
        UniqueConstraint('slug', name='organizations_slug_key'),
        Index('organizatio_created_8a4b5e_idx', 'created_at'),
        Index('organizatio_slug_5b8b37_idx', 'slug'),
        Index('organizations_created_at_c3d31430', 'created_at'),
        Index('organizations_created_by_user_id_ca7323f9', 'created_by_user_id'),
        Index('organizations_created_by_user_id_ca7323f9_like', 'created_by_user_id', postgresql_ops={'created_by_user_id': 'varchar_pattern_ops'}),
        Index('organizations_id_61bd698f_like', 'id', postgresql_ops={'id': 'varchar_pattern_ops'}),
        Index('organizations_slug_aaafa6fa_like', 'slug', postgresql_ops={'slug': 'varchar_pattern_ops'}),
    )


class OrganizationMembership(Base):
    __tablename__ = "organization_memberships"

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(64), ForeignKey("organizations.id", ondelete="CASCADE", name="organization_members_organization_id_751136d1_fk_organizat"), nullable=False)
    user_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id", ondelete="CASCADE", name="organization_memberships_user_id_6319c433_fk_users_id"), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default='')
    status: Mapped[str] = mapped_column(String(32), nullable=False, default='active')
    actor_id: Mapped[str] = mapped_column(String(64), nullable=False, default='')

    organization: Mapped[Optional["Organization"]] = relationship("Organization", foreign_keys=[organization_id], back_populates="memberships")
    user: Mapped[Optional["UserAccount"]] = relationship("UserAccount", foreign_keys=[user_id], back_populates="organization_memberships")

    __table_args__ = (
        UniqueConstraint('organization_id', 'user_id', name='uq_organization_user_membership'),
        Index('organizatio_organiz_25ae86_idx', 'organization_id', 'role'),
        Index('organizatio_status_6e78b1_idx', 'status'),
        Index('organizatio_user_id_63960f_idx', 'user_id', 'role'),
        Index('organization_memberships_created_at_1e401185', 'created_at'),
        Index('organization_memberships_id_58448341_like', 'id', postgresql_ops={'id': 'varchar_pattern_ops'}),
        Index('organization_memberships_organization_id_751136d1', 'organization_id'),
        Index('organization_memberships_organization_id_751136d1_like', 'organization_id', postgresql_ops={'organization_id': 'varchar_pattern_ops'}),
        Index('organization_memberships_role_24eecb33', 'role'),
        Index('organization_memberships_role_24eecb33_like', 'role', postgresql_ops={'role': 'varchar_pattern_ops'}),
        Index('organization_memberships_status_75b6a46a', 'status'),
        Index('organization_memberships_status_75b6a46a_like', 'status', postgresql_ops={'status': 'varchar_pattern_ops'}),
        Index('organization_memberships_user_id_6319c433', 'user_id'),
        Index('organization_memberships_user_id_6319c433_like', 'user_id', postgresql_ops={'user_id': 'varchar_pattern_ops'}),
    )


class OrganizationInvite(Base):
    __tablename__ = "organization_invites"

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(64), ForeignKey("organizations.id", ondelete="CASCADE", name="organization_invites_organization_id_0a90a678_fk_organizat"), nullable=False)
    email: Mapped[str] = mapped_column(String(254), nullable=False, default='')
    role: Mapped[str] = mapped_column(String(32), nullable=False, default='member')
    token: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, default='')
    invited_by_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("users.id", ondelete="SET NULL", name="organization_invites_invited_by_id_8e5809f4_fk_users_id"), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default='pending')
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    accepted_by_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("users.id", ondelete="SET NULL", name="organization_invites_accepted_by_id_e673671c_fk_users_id"), nullable=True)

    organization: Mapped[Optional["Organization"]] = relationship("Organization", foreign_keys=[organization_id], back_populates="invites")
    invited_by: Mapped[Optional["UserAccount"]] = relationship("UserAccount", foreign_keys=[invited_by_id], back_populates="sent_invites")
    accepted_by: Mapped[Optional["UserAccount"]] = relationship("UserAccount", foreign_keys=[accepted_by_id], back_populates="accepted_invites")

    __table_args__ = (
        UniqueConstraint('token_hash', name='organization_invites_token_hash_key'),
        UniqueConstraint('token', name='organization_invites_token_key'),
        Index('organizatio_email_35a01b_idx', 'email', 'status'),
        Index('organizatio_expires_d4f028_idx', 'expires_at'),
        Index('organizatio_organiz_2a0909_idx', 'organization_id', 'status'),
        Index('organization_invites_accepted_by_id_e673671c', 'accepted_by_id'),
        Index('organization_invites_accepted_by_id_e673671c_like', 'accepted_by_id', postgresql_ops={'accepted_by_id': 'varchar_pattern_ops'}),
        Index('organization_invites_created_at_0d49167e', 'created_at'),
        Index('organization_invites_email_84f4f193', 'email'),
        Index('organization_invites_email_84f4f193_like', 'email', postgresql_ops={'email': 'varchar_pattern_ops'}),
        Index('organization_invites_expires_at_63d50594', 'expires_at'),
        Index('organization_invites_id_db7a73a0_like', 'id', postgresql_ops={'id': 'varchar_pattern_ops'}),
        Index('organization_invites_invited_by_id_8e5809f4', 'invited_by_id'),
        Index('organization_invites_invited_by_id_8e5809f4_like', 'invited_by_id', postgresql_ops={'invited_by_id': 'varchar_pattern_ops'}),
        Index('organization_invites_organization_id_0a90a678', 'organization_id'),
        Index('organization_invites_organization_id_0a90a678_like', 'organization_id', postgresql_ops={'organization_id': 'varchar_pattern_ops'}),
        Index('organization_invites_status_0e591556', 'status'),
        Index('organization_invites_status_0e591556_like', 'status', postgresql_ops={'status': 'varchar_pattern_ops'}),
        Index('organization_invites_token_57b08fe5_like', 'token', postgresql_ops={'token': 'varchar_pattern_ops'}),
        Index('organization_invites_token_hash_df61ca49_like', 'token_hash', postgresql_ops={'token_hash': 'varchar_pattern_ops'}),
        Index('uq_invite_org_email_pending', 'organization_id', 'email', unique=True, postgresql_where=text("(status)::text = 'pending'::text")),
    )


class PromptOverride(Base):
    __tablename__ = "prompt_overrides"

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    scope: Mapped[str] = mapped_column(String(32), nullable=False, default='')
    prompt_type: Mapped[str] = mapped_column(String(64), nullable=False, default='')
    organization_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("organizations.id", ondelete="CASCADE", name="prompt_overrides_organization_id_5595c489_fk_organizations_id"), nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False, default='')
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_by_id: Mapped[Optional[str]] = mapped_column('updated_by_user_id', String(64), ForeignKey("users.id", ondelete="SET NULL", name="prompt_overrides_updated_by_user_id_d922d555_fk_users_id"), nullable=True)
    metadata_: Mapped[Any] = mapped_column('metadata', JSONB, nullable=False, default=dict)

    organization: Mapped[Optional["Organization"]] = relationship("Organization", foreign_keys=[organization_id], back_populates="prompt_overrides")
    updated_by: Mapped[Optional["UserAccount"]] = relationship("UserAccount", foreign_keys=[updated_by_id], back_populates="updated_prompt_overrides")

    __table_args__ = (
        Index('prompt_over_is_acti_8a57e6_idx', 'is_active'),
        Index('prompt_over_organiz_1f5ac7_idx', 'organization_id', 'prompt_type'),
        Index('prompt_over_scope_6769ad_idx', 'scope', 'prompt_type'),
        Index('prompt_overrides_created_at_3be19bd5', 'created_at'),
        Index('prompt_overrides_id_639d5c9d_like', 'id', postgresql_ops={'id': 'varchar_pattern_ops'}),
        Index('prompt_overrides_is_active_9d79985d', 'is_active'),
        Index('prompt_overrides_organization_id_5595c489', 'organization_id'),
        Index('prompt_overrides_organization_id_5595c489_like', 'organization_id', postgresql_ops={'organization_id': 'varchar_pattern_ops'}),
        Index('prompt_overrides_prompt_type_db40f5be', 'prompt_type'),
        Index('prompt_overrides_prompt_type_db40f5be_like', 'prompt_type', postgresql_ops={'prompt_type': 'varchar_pattern_ops'}),
        Index('prompt_overrides_scope_fc2ab3cf', 'scope'),
        Index('prompt_overrides_scope_fc2ab3cf_like', 'scope', postgresql_ops={'scope': 'varchar_pattern_ops'}),
        Index('prompt_overrides_updated_by_user_id_d922d555', 'updated_by_user_id'),
        Index('prompt_overrides_updated_by_user_id_d922d555_like', 'updated_by_user_id', postgresql_ops={'updated_by_user_id': 'varchar_pattern_ops'}),
    )


class Project(Base):
    __tablename__ = "projects"

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("users.id", ondelete="CASCADE", name="projects_user_id_155ff78a_fk_users_id"), nullable=True)
    organization_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("organizations.id", ondelete="CASCADE", name="projects_organization_id_47aa5be7_fk_organizations_id"), nullable=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, default='')
    description: Mapped[str] = mapped_column(Text, nullable=False, default='')
    status: Mapped[str] = mapped_column(String(32), nullable=False, default='active')
    external_links: Mapped[Any] = mapped_column(JSONB, nullable=False, default=list)
    metadata_: Mapped[Any] = mapped_column('metadata', JSONB, nullable=False, default=dict)
    last_analysis_id: Mapped[str] = mapped_column(String(128), nullable=False, default='')
    last_analyzed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped[Optional["UserAccount"]] = relationship("UserAccount", foreign_keys=[user_id], back_populates="projects")
    organization: Mapped[Optional["Organization"]] = relationship("Organization", foreign_keys=[organization_id], back_populates="projects")
    feedback_sources: Mapped[List["FeedbackSource"]] = relationship("FeedbackSource", foreign_keys="FeedbackSource.project_id", back_populates="project", passive_deletes=True)
    slack_feedback_items: Mapped[List["SlackFeedbackItem"]] = relationship("SlackFeedbackItem", foreign_keys="SlackFeedbackItem.project_id", back_populates="project", passive_deletes=True)
    project_roles: Mapped[List["ProjectRole"]] = relationship("ProjectRole", foreign_keys="ProjectRole.project_id", back_populates="project", passive_deletes=True)
    last_viewed_records: Mapped[List["ProjectLastViewed"]] = relationship("ProjectLastViewed", foreign_keys="ProjectLastViewed.project_id", back_populates="project", passive_deletes=True)

    __table_args__ = (
        Index('projects_created_at_2184aeba', 'created_at'),
        Index('projects_id_a0f92e8b_like', 'id', postgresql_ops={'id': 'varchar_pattern_ops'}),
        Index('projects_last_analyzed_at_2a1ac4d4', 'last_analyzed_at'),
        Index('projects_organiz_10366f_idx', 'organization_id', 'created_at'),
        Index('projects_organization_id_47aa5be7', 'organization_id'),
        Index('projects_organization_id_47aa5be7_like', 'organization_id', postgresql_ops={'organization_id': 'varchar_pattern_ops'}),
        Index('projects_status_6303d7_idx', 'status'),
        Index('projects_status_a3935f73', 'status'),
        Index('projects_status_a3935f73_like', 'status', postgresql_ops={'status': 'varchar_pattern_ops'}),
        Index('projects_user_id_155ff78a', 'user_id'),
        Index('projects_user_id_155ff78a_like', 'user_id', postgresql_ops={'user_id': 'varchar_pattern_ops'}),
        Index('projects_user_id_259761_idx', 'user_id', 'created_at'),
    )


class IntegrationAccount(Base):
    __tablename__ = "integrations"

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("users.id", ondelete="CASCADE", name="integrations_user_id_8162b4e4_fk_users_id"), nullable=True)
    organization_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("organizations.id", ondelete="CASCADE", name="integrations_organization_id_b67edbe5_fk_organizations_id"), nullable=True)
    provider: Mapped[str] = mapped_column(String(64), nullable=False, default='')
    type: Mapped[str] = mapped_column(String(64), nullable=False, default='integration_account')
    account_name: Mapped[str] = mapped_column(String(255), nullable=False, default='')
    credentials: Mapped[Any] = mapped_column(JSONB, nullable=False, default=dict)
    config: Mapped[Any] = mapped_column(JSONB, nullable=False, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    user: Mapped[Optional["UserAccount"]] = relationship("UserAccount", foreign_keys=[user_id], back_populates="integration_accounts")
    organization: Mapped[Optional["Organization"]] = relationship("Organization", foreign_keys=[organization_id], back_populates="integration_accounts")
    asana_task_mappings: Mapped[List["AsanaTaskMapping"]] = relationship("AsanaTaskMapping", foreign_keys="AsanaTaskMapping.integration_id", back_populates="integration", passive_deletes=True)

    __table_args__ = (
        UniqueConstraint('organization_id', 'provider', name='uq_integration_org_provider'),
        Index('integration_organiz_23fd5b_idx', 'organization_id', 'created_at'),
        Index('integration_provide_ec0335_idx', 'provider', 'created_at'),
        Index('integrations_created_at_f0a94156', 'created_at'),
        Index('integrations_id_e8f568b5_like', 'id', postgresql_ops={'id': 'varchar_pattern_ops'}),
        Index('integrations_is_active_25d93b7f', 'is_active'),
        Index('integrations_organization_id_b67edbe5', 'organization_id'),
        Index('integrations_organization_id_b67edbe5_like', 'organization_id', postgresql_ops={'organization_id': 'varchar_pattern_ops'}),
        Index('integrations_provider_6537a106', 'provider'),
        Index('integrations_provider_6537a106_like', 'provider', postgresql_ops={'provider': 'varchar_pattern_ops'}),
        Index('integrations_type_c8532bba', 'type'),
        Index('integrations_type_c8532bba_like', 'type', postgresql_ops={'type': 'varchar_pattern_ops'}),
        Index('integrations_user_id_8162b4e4', 'user_id'),
        Index('integrations_user_id_8162b4e4_like', 'user_id', postgresql_ops={'user_id': 'varchar_pattern_ops'}),
    )


class OAuthState(Base):
    __tablename__ = "oauth_states"

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    user_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("users.id", ondelete="CASCADE", name="oauth_states_user_id_a0715194_fk_users_id"), nullable=True)
    provider: Mapped[str] = mapped_column(String(64), nullable=False, default='')
    status: Mapped[str] = mapped_column(String(32), nullable=False, default='active')
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    metadata_: Mapped[Any] = mapped_column('metadata', JSONB, nullable=False, default=dict)

    user: Mapped[Optional["UserAccount"]] = relationship("UserAccount", foreign_keys=[user_id], back_populates="oauth_states")

    __table_args__ = (
        Index('oauth_state_provide_89615c_idx', 'provider', 'status', 'created_at'),
        Index('oauth_states_created_at_e244ddf9', 'created_at'),
        Index('oauth_states_expires_at_ff98f51e', 'expires_at'),
        Index('oauth_states_id_34a9883e_like', 'id', postgresql_ops={'id': 'varchar_pattern_ops'}),
        Index('oauth_states_provider_f340099d', 'provider'),
        Index('oauth_states_provider_f340099d_like', 'provider', postgresql_ops={'provider': 'varchar_pattern_ops'}),
        Index('oauth_states_status_03ea48d7', 'status'),
        Index('oauth_states_status_03ea48d7_like', 'status', postgresql_ops={'status': 'varchar_pattern_ops'}),
        Index('oauth_states_user_id_a0715194', 'user_id'),
        Index('oauth_states_user_id_a0715194_like', 'user_id', postgresql_ops={'user_id': 'varchar_pattern_ops'}),
    )


class FeedbackSource(Base):
    __tablename__ = "feedback_sources"

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("users.id", ondelete="CASCADE", name="feedback_sources_user_id_997c8c76_fk_users_id"), nullable=True)
    organization_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("organizations.id", ondelete="CASCADE", name="feedback_sources_organization_id_fec49962_fk_organizations_id"), nullable=True)
    project_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("projects.id", ondelete="CASCADE", name="feedback_sources_project_id_288afd80_fk_projects_id"), nullable=True)
    type: Mapped[str] = mapped_column(String(64), nullable=False, default='feedbackSource')
    provider: Mapped[str] = mapped_column(String(64), nullable=False, default='')
    account_id: Mapped[str] = mapped_column(String(64), nullable=False, default='')
    status: Mapped[str] = mapped_column(String(32), nullable=False, default='active')
    config: Mapped[Any] = mapped_column(JSONB, nullable=False, default=dict)
    metadata_: Mapped[Any] = mapped_column('metadata', JSONB, nullable=False, default=dict)

    user: Mapped[Optional["UserAccount"]] = relationship("UserAccount", foreign_keys=[user_id], back_populates="feedback_sources")
    organization: Mapped[Optional["Organization"]] = relationship("Organization", foreign_keys=[organization_id], back_populates="feedback_sources")
    project: Mapped[Optional["Project"]] = relationship("Project", foreign_keys=[project_id], back_populates="feedback_sources")

    __table_args__ = (
        Index('feedback_so_organiz_d75de5_idx', 'organization_id', 'created_at'),
        Index('feedback_so_project_794e2b_idx', 'project_id', 'created_at'),
        Index('feedback_so_provide_87abe2_idx', 'provider', 'status', 'created_at'),
        Index('feedback_so_user_id_2ae10f_idx', 'user_id', 'created_at'),
        Index('feedback_sources_account_id_875317e3', 'account_id'),
        Index('feedback_sources_account_id_875317e3_like', 'account_id', postgresql_ops={'account_id': 'varchar_pattern_ops'}),
        Index('feedback_sources_created_at_7a451016', 'created_at'),
        Index('feedback_sources_id_83f7999c_like', 'id', postgresql_ops={'id': 'varchar_pattern_ops'}),
        Index('feedback_sources_organization_id_fec49962', 'organization_id'),
        Index('feedback_sources_organization_id_fec49962_like', 'organization_id', postgresql_ops={'organization_id': 'varchar_pattern_ops'}),
        Index('feedback_sources_project_id_288afd80', 'project_id'),
        Index('feedback_sources_project_id_288afd80_like', 'project_id', postgresql_ops={'project_id': 'varchar_pattern_ops'}),
        Index('feedback_sources_provider_462a67d9', 'provider'),
        Index('feedback_sources_provider_462a67d9_like', 'provider', postgresql_ops={'provider': 'varchar_pattern_ops'}),
        Index('feedback_sources_status_048b469d', 'status'),
        Index('feedback_sources_status_048b469d_like', 'status', postgresql_ops={'status': 'varchar_pattern_ops'}),
        Index('feedback_sources_type_241dcd99', 'type'),
        Index('feedback_sources_type_241dcd99_like', 'type', postgresql_ops={'type': 'varchar_pattern_ops'}),
        Index('feedback_sources_user_id_997c8c76', 'user_id'),
        Index('feedback_sources_user_id_997c8c76_like', 'user_id', postgresql_ops={'user_id': 'varchar_pattern_ops'}),
    )


class SlackFeedbackItem(Base):
    __tablename__ = "slack_feedback_items"

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("organizations.id", ondelete="CASCADE", name="slack_feedback_items_organization_id_52621f8a_fk_organizat"), nullable=True)
    project_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("projects.id", ondelete="CASCADE", name="slack_feedback_items_project_id_a841426e_fk_projects_id"), nullable=True)
    user_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("users.id", ondelete="CASCADE", name="slack_feedback_items_user_id_9b6b6615_fk_users_id"), nullable=True)
    source_id: Mapped[str] = mapped_column(String(255), nullable=False, default='')
    comment: Mapped[str] = mapped_column(Text, nullable=False, default='')
    source_channel: Mapped[str] = mapped_column(String(255), nullable=False, default='')
    author: Mapped[str] = mapped_column(String(255), nullable=False, default='')
    feedback_created_at: Mapped[str] = mapped_column(String(64), nullable=False, default='')

    organization: Mapped[Optional["Organization"]] = relationship("Organization", foreign_keys=[organization_id], back_populates="slack_feedback_items")
    project: Mapped[Optional["Project"]] = relationship("Project", foreign_keys=[project_id], back_populates="slack_feedback_items")
    user: Mapped[Optional["UserAccount"]] = relationship("UserAccount", foreign_keys=[user_id], back_populates="slack_feedback_items")

    __table_args__ = (
        Index('slack_feedb_organiz_4e784f_idx', 'organization_id', 'source_id'),
        Index('slack_feedb_project_579a10_idx', 'project_id', 'source_id'),
        Index('slack_feedback_items_created_at_e8ddc387', 'created_at'),
        Index('slack_feedback_items_id_2bda0a21_like', 'id', postgresql_ops={'id': 'varchar_pattern_ops'}),
        Index('slack_feedback_items_organization_id_52621f8a', 'organization_id'),
        Index('slack_feedback_items_organization_id_52621f8a_like', 'organization_id', postgresql_ops={'organization_id': 'varchar_pattern_ops'}),
        Index('slack_feedback_items_project_id_a841426e', 'project_id'),
        Index('slack_feedback_items_project_id_a841426e_like', 'project_id', postgresql_ops={'project_id': 'varchar_pattern_ops'}),
        Index('slack_feedback_items_source_id_f04dd774', 'source_id'),
        Index('slack_feedback_items_source_id_f04dd774_like', 'source_id', postgresql_ops={'source_id': 'varchar_pattern_ops'}),
        Index('slack_feedback_items_user_id_9b6b6615', 'user_id'),
        Index('slack_feedback_items_user_id_9b6b6615_like', 'user_id', postgresql_ops={'user_id': 'varchar_pattern_ops'}),
    )


class AsanaTaskMapping(Base):
    __tablename__ = "asana_task_mappings"

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("organizations.id", ondelete="CASCADE", name="asana_task_mappings_organization_id_b5853d53_fk_organizat"), nullable=True)
    insight_id: Mapped[str] = mapped_column(String(128), ForeignKey("insights.id", ondelete="CASCADE", name="asana_task_mappings_insight_id_ad24e844_fk_insights_id"), nullable=False)
    integration_id: Mapped[str] = mapped_column(String(64), ForeignKey("integrations.id", ondelete="CASCADE", name="asana_task_mappings_integration_id_11733d21_fk_integrations_id"), nullable=False)
    asana_task_gid: Mapped[str] = mapped_column(String(64), nullable=False, default='')
    asana_project_gid: Mapped[str] = mapped_column(String(64), nullable=False, default='')
    last_known_state_hash: Mapped[str] = mapped_column(String(64), nullable=False, default='')
    last_synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    organization: Mapped[Optional["Organization"]] = relationship("Organization", foreign_keys=[organization_id], back_populates="asana_task_mappings")
    insight: Mapped[Optional["Insight"]] = relationship("Insight", foreign_keys=[insight_id], back_populates="asana_task_mappings")
    integration: Mapped[Optional["IntegrationAccount"]] = relationship("IntegrationAccount", foreign_keys=[integration_id], back_populates="asana_task_mappings")

    __table_args__ = (
        UniqueConstraint('insight_id', name='uq_asana_task_mapping_insight'),
        UniqueConstraint('organization_id', 'asana_task_gid', name='uq_asana_task_mapping_org_gid'),
        Index('asana_task__integra_112905_idx', 'integration_id', 'last_synced_at'),
        Index('asana_task__organiz_1dd616_idx', 'organization_id', 'asana_project_gid'),
        Index('asana_task_mappings_asana_project_gid_83c86a7a', 'asana_project_gid'),
        Index('asana_task_mappings_asana_project_gid_83c86a7a_like', 'asana_project_gid', postgresql_ops={'asana_project_gid': 'varchar_pattern_ops'}),
        Index('asana_task_mappings_asana_task_gid_11d4a50d', 'asana_task_gid'),
        Index('asana_task_mappings_asana_task_gid_11d4a50d_like', 'asana_task_gid', postgresql_ops={'asana_task_gid': 'varchar_pattern_ops'}),
        Index('asana_task_mappings_created_at_04abf8b3', 'created_at'),
        Index('asana_task_mappings_id_1b439e34_like', 'id', postgresql_ops={'id': 'varchar_pattern_ops'}),
        Index('asana_task_mappings_insight_id_ad24e844', 'insight_id'),
        Index('asana_task_mappings_insight_id_ad24e844_like', 'insight_id', postgresql_ops={'insight_id': 'varchar_pattern_ops'}),
        Index('asana_task_mappings_integration_id_11733d21', 'integration_id'),
        Index('asana_task_mappings_integration_id_11733d21_like', 'integration_id', postgresql_ops={'integration_id': 'varchar_pattern_ops'}),
        Index('asana_task_mappings_last_synced_at_45bb9863', 'last_synced_at'),
        Index('asana_task_mappings_organization_id_b5853d53', 'organization_id'),
        Index('asana_task_mappings_organization_id_b5853d53_like', 'organization_id', postgresql_ops={'organization_id': 'varchar_pattern_ops'}),
    )


class ProjectRole(Base):
    __tablename__ = "project_roles"

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), ForeignKey("projects.id", ondelete="CASCADE", name="project_roles_project_id_2645eb13_fk_projects_id"), nullable=False)
    user_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id", ondelete="CASCADE", name="project_roles_user_id_efd6a4e2_fk_users_id"), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default='')
    actor_id: Mapped[str] = mapped_column(String(64), nullable=False, default='')

    project: Mapped[Optional["Project"]] = relationship("Project", foreign_keys=[project_id], back_populates="project_roles")
    user: Mapped[Optional["UserAccount"]] = relationship("UserAccount", foreign_keys=[user_id], back_populates="project_roles")

    __table_args__ = (
        UniqueConstraint('project_id', 'user_id', name='uq_project_user_role'),
        Index('project_rol_project_019c60_idx', 'project_id', 'role'),
        Index('project_rol_user_id_3713b5_idx', 'user_id', 'role'),
        Index('project_roles_created_at_712c9083', 'created_at'),
        Index('project_roles_id_9995541d_like', 'id', postgresql_ops={'id': 'varchar_pattern_ops'}),
        Index('project_roles_project_id_2645eb13', 'project_id'),
        Index('project_roles_project_id_2645eb13_like', 'project_id', postgresql_ops={'project_id': 'varchar_pattern_ops'}),
        Index('project_roles_role_898fb34b', 'role'),
        Index('project_roles_role_898fb34b_like', 'role', postgresql_ops={'role': 'varchar_pattern_ops'}),
        Index('project_roles_user_id_efd6a4e2', 'user_id'),
        Index('project_roles_user_id_efd6a4e2_like', 'user_id', postgresql_ops={'user_id': 'varchar_pattern_ops'}),
    )


class ProjectLastViewed(Base):
    __tablename__ = "project_last_viewed"

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    id: Mapped[str] = mapped_column(String(128), primary_key=True, default=_gen_view_id)
    project_id: Mapped[str] = mapped_column(String(64), ForeignKey("projects.id", ondelete="CASCADE", name="project_last_viewed_project_id_329fcc7d_fk_projects_id"), nullable=False)
    user_id: Mapped[str] = mapped_column(String(64), ForeignKey("users.id", ondelete="CASCADE", name="project_last_viewed_user_id_c9c055c2_fk_users_id"), nullable=False)
    viewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    project: Mapped[Optional["Project"]] = relationship("Project", foreign_keys=[project_id], back_populates="last_viewed_records")
    user: Mapped[Optional["UserAccount"]] = relationship("UserAccount", foreign_keys=[user_id], back_populates="project_last_viewed")

    __table_args__ = (
        UniqueConstraint('project_id', 'user_id', name='uq_project_user_last_viewed'),
        Index('project_las_user_id_d53817_idx', 'user_id', 'viewed_at'),
        Index('project_last_viewed_created_at_cf9d4b70', 'created_at'),
        Index('project_last_viewed_id_3e5a7db7_like', 'id', postgresql_ops={'id': 'varchar_pattern_ops'}),
        Index('project_last_viewed_project_id_329fcc7d', 'project_id'),
        Index('project_last_viewed_project_id_329fcc7d_like', 'project_id', postgresql_ops={'project_id': 'varchar_pattern_ops'}),
        Index('project_last_viewed_user_id_c9c055c2', 'user_id'),
        Index('project_last_viewed_user_id_c9c055c2_like', 'user_id', postgresql_ops={'user_id': 'varchar_pattern_ops'}),
        Index('project_last_viewed_viewed_at_482f843a', 'viewed_at'),
    )
