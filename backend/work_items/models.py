"""SQLAlchemy models for work_items.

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

# Single source of truth for the WorkItemCandidate review lifecycle. Referenced
# by both repositories.py (to reject invalid values reaching the DB — see
# _apply_updates) and review_service.py (to validate service-level transitions),
# so the two can't drift out of sync.
WORK_ITEM_VALID_STATUSES = {"pending", "approved", "dismissed", "snoozed", "merged"}


class UserStory(Base):
    __tablename__ = "user_stories"

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("projects.id", ondelete="CASCADE", name="user_stories_project_id_a4ca35cf_fk_projects_id"), nullable=True)
    user_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("users.id", ondelete="CASCADE", name="user_stories_user_id_46ed3a23_fk_users_id"), nullable=True)
    type: Mapped[str] = mapped_column(String(64), nullable=False, default='user_story')
    status: Mapped[str] = mapped_column(String(64), nullable=False, default='')
    title: Mapped[str] = mapped_column(String(500), nullable=False, default='')
    description: Mapped[str] = mapped_column(Text, nullable=False, default='')
    generated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    work_items: Mapped[Any] = mapped_column(JSONB, nullable=False, default=list)
    payload: Mapped[Any] = mapped_column(JSONB, nullable=False, default=dict)

    project: Mapped[Optional["Project"]] = relationship("Project", foreign_keys=[project_id])
    user: Mapped[Optional["UserAccount"]] = relationship("UserAccount", foreign_keys=[user_id])
    candidates: Mapped[List["WorkItemCandidate"]] = relationship("WorkItemCandidate", foreign_keys="WorkItemCandidate.user_story_id", back_populates="user_story", passive_deletes=True)

    __table_args__ = (
        Index('user_storie_project_fb5dcf_idx', 'project_id', 'created_at'),
        Index('user_storie_type_dca1b5_idx', 'type', 'generated_at'),
        Index('user_storie_user_id_6b2a67_idx', 'user_id', 'created_at'),
        Index('user_stories_created_at_b4ff12a3', 'created_at'),
        Index('user_stories_generated_at_8822e2c6', 'generated_at'),
        Index('user_stories_id_75c2e7ab_like', 'id', postgresql_ops={'id': 'varchar_pattern_ops'}),
        Index('user_stories_project_id_a4ca35cf', 'project_id'),
        Index('user_stories_project_id_a4ca35cf_like', 'project_id', postgresql_ops={'project_id': 'varchar_pattern_ops'}),
        Index('user_stories_status_ffe2aa99', 'status'),
        Index('user_stories_status_ffe2aa99_like', 'status', postgresql_ops={'status': 'varchar_pattern_ops'}),
        Index('user_stories_type_9e9e2ab3', 'type'),
        Index('user_stories_type_9e9e2ab3_like', 'type', postgresql_ops={'type': 'varchar_pattern_ops'}),
        Index('user_stories_user_id_46ed3a23', 'user_id'),
        Index('user_stories_user_id_46ed3a23_like', 'user_id', postgresql_ops={'user_id': 'varchar_pattern_ops'}),
    )


class WorkItemCandidate(Base):
    __tablename__ = "work_item_candidates"

    def to_dict(self):
        """Serialize to the dict format the API and frontend expect."""
        d = {
            "id": str(self.id),
            "title": self.title,
            "description": self.description,
            "type": self.type,
            "priority": self.priority,
            "feature_area": self.feature_area,
            "acceptance_criteria": self.acceptance_criteria,
            "business_value": self.business_value,
            "effort_estimate": self.effort_estimate,
            "tags": self.tags or [],
            "evidence": self.evidence or [],
            "candidate_id": self.candidate_id,
            "aspect_key": self.aspect_key,
            "platform": self.platform,
            "process_template": self.process_template,
            "status": self.status,
            "review_status": self.status,
            "push_status": self.push_status,
            "projectId": str(self.project_id) if self.project_id else "",
            "project_id": str(self.project_id) if self.project_id else "",
            "createdAt": self.created_at.isoformat() if self.created_at else None,
            "updatedAt": self.updated_at.isoformat() if self.updated_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
        if self.status_changed_at:
            d["status_changed_at"] = self.status_changed_at.isoformat()
        if self.status_changed_by:
            d["status_changed_by"] = self.status_changed_by
        if self.dismiss_reason:
            d["dismiss_reason"] = self.dismiss_reason
        if self.snooze_until:
            d["snooze_until"] = self.snooze_until.isoformat()
        if self.merged_into:
            d["merged_into"] = self.merged_into
        if self.external_id:
            d["external_id"] = self.external_id
        if self.external_url:
            d["external_url"] = self.external_url
        if self.external_platform:
            d["external_platform"] = self.external_platform
        if self.push_error:
            d["push_error"] = self.push_error
        if self.pushed_at:
            d["pushed_at"] = self.pushed_at.isoformat()
        if self.analysis_id:
            d["analysis_id"] = self.analysis_id
        if self.extra:
            d.update(self.extra)
        return d


    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_story_id: Mapped[Optional[str]] = mapped_column(String(128), ForeignKey("user_stories.id", ondelete="CASCADE", name="work_item_candidates_user_story_id_79c53a25_fk_user_stories_id"), nullable=True)
    project_id: Mapped[str] = mapped_column(String(64), ForeignKey("projects.id", ondelete="CASCADE", name="work_item_candidates_project_id_7dadc3c3_fk_projects_id"), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False, default='')
    description: Mapped[str] = mapped_column(Text, nullable=False, default='')
    type: Mapped[str] = mapped_column(String(64), nullable=False, default='task')
    priority: Mapped[str] = mapped_column(String(32), nullable=False, default='medium')
    feature_area: Mapped[str] = mapped_column(String(256), nullable=False, default='')
    acceptance_criteria: Mapped[str] = mapped_column(Text, nullable=False, default='')
    business_value: Mapped[str] = mapped_column(Text, nullable=False, default='')
    effort_estimate: Mapped[str] = mapped_column(String(64), nullable=False, default='')
    tags: Mapped[Any] = mapped_column(JSONB, nullable=False, default=list)
    evidence: Mapped[Any] = mapped_column(JSONB, nullable=False, default=list)
    candidate_id: Mapped[str] = mapped_column(String(256), nullable=False, default='')
    aspect_key: Mapped[str] = mapped_column(String(256), nullable=False, default='')
    analysis_id: Mapped[str] = mapped_column(String(256), nullable=False, default='')
    platform: Mapped[str] = mapped_column(String(64), nullable=False, default='')
    process_template: Mapped[str] = mapped_column(String(128), nullable=False, default='')
    status: Mapped[str] = mapped_column(String(32), nullable=False, default='pending')
    status_changed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    status_changed_by: Mapped[str] = mapped_column(String(128), nullable=False, default='')
    dismiss_reason: Mapped[str] = mapped_column(String(64), nullable=False, default='')
    snooze_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    merged_into: Mapped[str] = mapped_column(String(128), nullable=False, default='')
    push_status: Mapped[str] = mapped_column(String(32), nullable=False, default='not_pushed')
    external_id: Mapped[str] = mapped_column(String(256), nullable=False, default='')
    external_url: Mapped[str] = mapped_column(String(1024), nullable=False, default='')
    external_platform: Mapped[str] = mapped_column(String(64), nullable=False, default='')
    push_error: Mapped[str] = mapped_column(Text, nullable=False, default='')
    pushed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    extra: Mapped[Any] = mapped_column(JSONB, nullable=False, default=dict)

    user_story: Mapped[Optional["UserStory"]] = relationship("UserStory", foreign_keys=[user_story_id], back_populates="candidates")
    project: Mapped[Optional["Project"]] = relationship("Project", foreign_keys=[project_id])

    __table_args__ = (
        Index('work_item_c_project_3e71cf_idx', 'project_id', text('created_at DESC')),
        Index('work_item_c_project_48c3f1_idx', 'project_id', 'status', text('created_at DESC')),
        Index('work_item_c_status_b1bb70_idx', 'status', 'snooze_until'),
        Index('work_item_c_user_st_b6dfb5_idx', 'user_story_id', 'status'),
        Index('work_item_candidates_created_at_fe6953b0', 'created_at'),
        Index('work_item_candidates_project_id_7dadc3c3', 'project_id'),
        Index('work_item_candidates_project_id_7dadc3c3_like', 'project_id', postgresql_ops={'project_id': 'varchar_pattern_ops'}),
        Index('work_item_candidates_push_status_7b0fecd3', 'push_status'),
        Index('work_item_candidates_push_status_7b0fecd3_like', 'push_status', postgresql_ops={'push_status': 'varchar_pattern_ops'}),
        Index('work_item_candidates_snooze_until_f3db70b1', 'snooze_until'),
        Index('work_item_candidates_status_1482e475', 'status'),
        Index('work_item_candidates_status_1482e475_like', 'status', postgresql_ops={'status': 'varchar_pattern_ops'}),
        Index('work_item_candidates_user_story_id_79c53a25', 'user_story_id'),
        Index('work_item_candidates_user_story_id_79c53a25_like', 'user_story_id', postgresql_ops={'user_story_id': 'varchar_pattern_ops'}),
    )


class WorkItemQualityRule(Base):
    __tablename__ = "work_item_quality_rules"

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), ForeignKey("projects.id", ondelete="CASCADE", name="work_item_quality_rules_project_id_690ac4df_fk_projects_id"), nullable=False)
    type: Mapped[str] = mapped_column(String(64), nullable=False, default='work_item_quality_rule')
    payload: Mapped[Any] = mapped_column(JSONB, nullable=False, default=dict)

    project: Mapped[Optional["Project"]] = relationship("Project", foreign_keys=[project_id])

    __table_args__ = (
        UniqueConstraint('project_id', name='uq_work_item_quality_rule_project'),
        Index('work_item_quality_rules_created_at_75529226', 'created_at'),
        Index('work_item_quality_rules_id_bd801b37_like', 'id', postgresql_ops={'id': 'varchar_pattern_ops'}),
        Index('work_item_quality_rules_project_id_690ac4df', 'project_id'),
        Index('work_item_quality_rules_project_id_690ac4df_like', 'project_id', postgresql_ops={'project_id': 'varchar_pattern_ops'}),
        Index('work_item_quality_rules_type_4773f153', 'type'),
        Index('work_item_quality_rules_type_4773f153_like', 'type', postgresql_ops={'type': 'varchar_pattern_ops'}),
    )
