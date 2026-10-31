"""SQLAlchemy models for authentication.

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


class UserAccount(Base):
    __tablename__ = "users"

    # Request handlers receive an AppUser proxy; these let tests pass a
    # UserAccount where a user is expected.
    is_authenticated = True
    is_anonymous = False

    def check_password(self, raw_password: str) -> bool:
        from apis.core.passwords import check_password
        return check_password(raw_password, self.password)

    def set_password(self, raw_password: str) -> None:
        from apis.core.passwords import make_password
        self.password = make_password(raw_password)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    email: Mapped[str] = mapped_column(String(254), nullable=False, default='')
    password: Mapped[str] = mapped_column(Text, nullable=False, default='')
    first_name: Mapped[str] = mapped_column(String(150), nullable=False, default='')
    last_name: Mapped[str] = mapped_column(String(150), nullable=False, default='')
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_staff: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    date_joined: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    profile: Mapped[Any] = mapped_column(JSONB, nullable=False, default=dict)
    company_name: Mapped[str] = mapped_column(String(255), nullable=False, default='')
    company_url: Mapped[str] = mapped_column(String(200), nullable=False, default='')
    avatar_url: Mapped[str] = mapped_column(String(200), nullable=False, default='')
    extra: Mapped[Any] = mapped_column(JSONB, nullable=False, default=dict)

    created_organizations: Mapped[List["Organization"]] = relationship("Organization", foreign_keys="Organization.created_by_id", back_populates="created_by", passive_deletes=True)
    organization_memberships: Mapped[List["OrganizationMembership"]] = relationship("OrganizationMembership", foreign_keys="OrganizationMembership.user_id", back_populates="user", passive_deletes=True)
    sent_invites: Mapped[List["OrganizationInvite"]] = relationship("OrganizationInvite", foreign_keys="OrganizationInvite.invited_by_id", back_populates="invited_by", passive_deletes=True)
    accepted_invites: Mapped[List["OrganizationInvite"]] = relationship("OrganizationInvite", foreign_keys="OrganizationInvite.accepted_by_id", back_populates="accepted_by", passive_deletes=True)
    updated_prompt_overrides: Mapped[List["PromptOverride"]] = relationship("PromptOverride", foreign_keys="PromptOverride.updated_by_id", back_populates="updated_by", passive_deletes=True)
    projects: Mapped[List["Project"]] = relationship("Project", foreign_keys="Project.user_id", back_populates="user", passive_deletes=True)
    integration_accounts: Mapped[List["IntegrationAccount"]] = relationship("IntegrationAccount", foreign_keys="IntegrationAccount.user_id", back_populates="user", passive_deletes=True)
    oauth_states: Mapped[List["OAuthState"]] = relationship("OAuthState", foreign_keys="OAuthState.user_id", back_populates="user", passive_deletes=True)
    feedback_sources: Mapped[List["FeedbackSource"]] = relationship("FeedbackSource", foreign_keys="FeedbackSource.user_id", back_populates="user", passive_deletes=True)
    slack_feedback_items: Mapped[List["SlackFeedbackItem"]] = relationship("SlackFeedbackItem", foreign_keys="SlackFeedbackItem.user_id", back_populates="user", passive_deletes=True)
    project_roles: Mapped[List["ProjectRole"]] = relationship("ProjectRole", foreign_keys="ProjectRole.user_id", back_populates="user", passive_deletes=True)
    project_last_viewed: Mapped[List["ProjectLastViewed"]] = relationship("ProjectLastViewed", foreign_keys="ProjectLastViewed.user_id", back_populates="user", passive_deletes=True)

    __table_args__ = (
        UniqueConstraint('email', name='users_email_key'),
        Index('users_created_6541e9_idx', 'created_at'),
        Index('users_created_at_4d680f01', 'created_at'),
        Index('users_date_joined_3eea5ab9', 'date_joined'),
        Index('users_email_0ea73cca_like', 'email', postgresql_ops={'email': 'varchar_pattern_ops'}),
        Index('users_email_4b85f2_idx', 'email'),
        Index('users_id_605f60ff_like', 'id', postgresql_ops={'id': 'varchar_pattern_ops'}),
        Index('users_is_active_1197087a', 'is_active'),
        Index('users_is_staff_f8449bb2', 'is_staff'),
    )


class PasswordResetToken(Base):
    __tablename__ = "password_resets"

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    email: Mapped[str] = mapped_column(String(254), nullable=False, default='')
    token: Mapped[str] = mapped_column(String(255), nullable=False, default='')
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    used_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint('token', name='password_resets_token_key'),
        Index('password_re_email_40850e_idx', 'email', 'used'),
        Index('password_re_expires_d36310_idx', 'expires_at'),
        Index('password_resets_created_at_3b9c9950', 'created_at'),
        Index('password_resets_email_e408d6f9', 'email'),
        Index('password_resets_email_e408d6f9_like', 'email', postgresql_ops={'email': 'varchar_pattern_ops'}),
        Index('password_resets_expires_at_c4b84ba6', 'expires_at'),
        Index('password_resets_id_3f230b68_like', 'id', postgresql_ops={'id': 'varchar_pattern_ops'}),
        Index('password_resets_token_7951b41c_like', 'token', postgresql_ops={'token': 'varchar_pattern_ops'}),
        Index('password_resets_used_d46b4fb6', 'used'),
    )
