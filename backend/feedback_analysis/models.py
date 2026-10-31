"""SQLAlchemy models for feedback_analysis.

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
from sqlalchemy import event, func, select
from sqlalchemy.orm import Mapped, mapped_column, relationship

from apis.db import Base, utcnow


class Analysis(Base):
    __tablename__ = "analysis"

    # Durable lifecycle status. The live cache (Redis) reflects the finer
    # states for polling; this column is the durable record so a terminal
    # state (failure included) survives cache eviction and the status endpoint
    # can fall back to it instead of showing "analyzing" forever.
    STATUS_STARTED = "started"
    STATUS_IN_PROGRESS = "in_progress"
    STATUS_FAILED = "failed"
    STATUS_SUCCESSFUL = "successful"
    STATUS_COMPLETED = "completed"
    STATUS_PARTIALLY_COMPLETED = "partially_completed"
    STATUS_CHOICES = [
        (STATUS_STARTED, "Started"),
        (STATUS_IN_PROGRESS, "In progress"),
        (STATUS_FAILED, "Failed"),
        (STATUS_SUCCESSFUL, "Successful"),
        (STATUS_COMPLETED, "Completed"),
        (STATUS_PARTIALLY_COMPLETED, "Partially completed"),
    ]
    TERMINAL_STATUSES = (
        STATUS_FAILED,
        STATUS_SUCCESSFUL,
        STATUS_COMPLETED,
        STATUS_PARTIALLY_COMPLETED,
    )


    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("projects.id", ondelete="CASCADE", name="analysis_project_id_bbce39d7_fk_projects_id"), nullable=True)
    user_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("users.id", ondelete="CASCADE", name="analysis_user_id_5382dacb_fk_users_id"), nullable=True)
    type: Mapped[str] = mapped_column(String(64), nullable=False, default='analysis')
    analysis_type: Mapped[str] = mapped_column(String(64), nullable=False, default='')
    quarter: Mapped[str] = mapped_column(String(32), nullable=False, default='')
    display_number: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default='')
    error: Mapped[str] = mapped_column(Text, nullable=False, default='')
    task_id: Mapped[str] = mapped_column(String(255), nullable=False, default='')
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    result: Mapped[Any] = mapped_column(JSONB, nullable=False, default=dict)
    comments: Mapped[Any] = mapped_column(JSONB, nullable=False, default=list)
    dimensions: Mapped[Any] = mapped_column(JSONB, nullable=False, default=list)
    payload: Mapped[Any] = mapped_column(JSONB, nullable=False, default=dict)

    project: Mapped[Optional["Project"]] = relationship("Project", foreign_keys=[project_id])
    user: Mapped[Optional["UserAccount"]] = relationship("UserAccount", foreign_keys=[user_id])

    __table_args__ = (
        Index('analysis_analysis_type_19fd2b80', 'analysis_type'),
        Index('analysis_analysis_type_19fd2b80_like', 'analysis_type', postgresql_ops={'analysis_type': 'varchar_pattern_ops'}),
        Index('analysis_created_at_caf79a7d', 'created_at'),
        Index('analysis_display_number_9c63200a', 'display_number'),
        Index('analysis_id_5c700a84_like', 'id', postgresql_ops={'id': 'varchar_pattern_ops'}),
        Index('analysis_project_718154_idx', 'project_id', 'created_at'),
        Index('analysis_project_d78eff_idx', 'project_id', 'display_number'),
        Index('analysis_project_id_bbce39d7', 'project_id'),
        Index('analysis_project_id_bbce39d7_like', 'project_id', postgresql_ops={'project_id': 'varchar_pattern_ops'}),
        Index('analysis_quarter_ab44db54', 'quarter'),
        Index('analysis_quarter_ab44db54_like', 'quarter', postgresql_ops={'quarter': 'varchar_pattern_ops'}),
        Index('analysis_status_5b02cb3c', 'status'),
        Index('analysis_status_5b02cb3c_like', 'status', postgresql_ops={'status': 'varchar_pattern_ops'}),
        Index('analysis_status_created_idx', 'status', 'created_at'),
        Index('analysis_task_id_d35abab9', 'task_id'),
        Index('analysis_task_id_d35abab9_like', 'task_id', postgresql_ops={'task_id': 'varchar_pattern_ops'}),
        Index('analysis_task_id_idx', 'task_id'),
        Index('analysis_type_be60db1a', 'type'),
        Index('analysis_type_be60db1a_like', 'type', postgresql_ops={'type': 'varchar_pattern_ops'}),
        Index('analysis_type_fd7a52_idx', 'type', 'created_at'),
        Index('analysis_user_id_5382dacb', 'user_id'),
        Index('analysis_user_id_5382dacb_like', 'user_id', postgresql_ops={'user_id': 'varchar_pattern_ops'}),
        Index('analysis_user_id_a30a3f_idx', 'user_id', 'created_at'),
    )


class Upload(Base):
    __tablename__ = "uploads"

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    user_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("users.id", ondelete="CASCADE", name="uploads_user_id_bea780f6_fk_users_id"), nullable=True)
    project_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("projects.id", ondelete="CASCADE", name="uploads_project_id_c55eee6d_fk_projects_id"), nullable=True)
    type: Mapped[str] = mapped_column(String(64), nullable=False, default='upload')
    filename: Mapped[str] = mapped_column(String(255), nullable=False, default='')
    content_type: Mapped[str] = mapped_column(String(128), nullable=False, default='')
    status: Mapped[str] = mapped_column(String(32), nullable=False, default='uploaded')
    payload: Mapped[Any] = mapped_column(JSONB, nullable=False, default=dict)

    user: Mapped[Optional["UserAccount"]] = relationship("UserAccount", foreign_keys=[user_id])
    project: Mapped[Optional["Project"]] = relationship("Project", foreign_keys=[project_id])

    __table_args__ = (
        Index('uploads_created_at_5174ee22', 'created_at'),
        Index('uploads_id_726c1d4d_like', 'id', postgresql_ops={'id': 'varchar_pattern_ops'}),
        Index('uploads_project_id_c55eee6d', 'project_id'),
        Index('uploads_project_id_c55eee6d_like', 'project_id', postgresql_ops={'project_id': 'varchar_pattern_ops'}),
        Index('uploads_status_0c13e12b', 'status'),
        Index('uploads_status_0c13e12b_like', 'status', postgresql_ops={'status': 'varchar_pattern_ops'}),
        Index('uploads_type_ca1c04d2', 'type'),
        Index('uploads_type_ca1c04d2_like', 'type', postgresql_ops={'type': 'varchar_pattern_ops'}),
        Index('uploads_user_id_bea780f6', 'user_id'),
        Index('uploads_user_id_bea780f6_like', 'user_id', postgresql_ops={'user_id': 'varchar_pattern_ops'}),
    )


class UserData(Base):
    __tablename__ = "user_data"

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    user_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("users.id", ondelete="CASCADE", name="user_data_user_id_11b692a9_fk_users_id"), nullable=True)
    project_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("projects.id", ondelete="CASCADE", name="user_data_project_id_b74d0ad1_fk_projects_id"), nullable=True)
    type: Mapped[str] = mapped_column(String(64), nullable=False, default='user_data')
    payload: Mapped[Any] = mapped_column(JSONB, nullable=False, default=dict)

    user: Mapped[Optional["UserAccount"]] = relationship("UserAccount", foreign_keys=[user_id])
    project: Mapped[Optional["Project"]] = relationship("Project", foreign_keys=[project_id])

    __table_args__ = (
        Index('user_data_created_at_0cfec37b', 'created_at'),
        Index('user_data_id_c1fa8454_like', 'id', postgresql_ops={'id': 'varchar_pattern_ops'}),
        Index('user_data_project_id_b74d0ad1', 'project_id'),
        Index('user_data_project_id_b74d0ad1_like', 'project_id', postgresql_ops={'project_id': 'varchar_pattern_ops'}),
        Index('user_data_type_d77ac989', 'type'),
        Index('user_data_type_d77ac989_like', 'type', postgresql_ops={'type': 'varchar_pattern_ops'}),
        Index('user_data_user_id_11b692a9', 'user_id'),
        Index('user_data_user_id_11b692a9_like', 'user_id', postgresql_ops={'user_id': 'varchar_pattern_ops'}),
    )


class Insight(Base):
    __tablename__ = "insights"

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    user_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("users.id", ondelete="CASCADE", name="insights_user_id_e7894616_fk_users_id"), nullable=True)
    project_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("projects.id", ondelete="CASCADE", name="insights_project_id_101d8894_fk_projects_id"), nullable=True)
    type: Mapped[str] = mapped_column(String(64), nullable=False, default='insight')
    analysis_type: Mapped[str] = mapped_column(String(64), nullable=False, default='')
    analysis_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    display_number: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    payload: Mapped[Any] = mapped_column(JSONB, nullable=False, default=dict)

    user: Mapped[Optional["UserAccount"]] = relationship("UserAccount", foreign_keys=[user_id])
    project: Mapped[Optional["Project"]] = relationship("Project", foreign_keys=[project_id])
    asana_task_mappings: Mapped[List["AsanaTaskMapping"]] = relationship("AsanaTaskMapping", foreign_keys="AsanaTaskMapping.insight_id", back_populates="insight", passive_deletes=True)

    __table_args__ = (
        Index('insights_analysis_date_b6385a57', 'analysis_date'),
        Index('insights_analysis_type_f0725522', 'analysis_type'),
        Index('insights_analysis_type_f0725522_like', 'analysis_type', postgresql_ops={'analysis_type': 'varchar_pattern_ops'}),
        Index('insights_created_at_7ff16e1a', 'created_at'),
        Index('insights_display_number_23a3b1d6', 'display_number'),
        Index('insights_id_a1f5ef53_like', 'id', postgresql_ops={'id': 'varchar_pattern_ops'}),
        Index('insights_project_ece516_idx', 'project_id', 'display_number'),
        Index('insights_project_id_101d8894', 'project_id'),
        Index('insights_project_id_101d8894_like', 'project_id', postgresql_ops={'project_id': 'varchar_pattern_ops'}),
        Index('insights_type_c3c5af13', 'type'),
        Index('insights_type_c3c5af13_like', 'type', postgresql_ops={'type': 'varchar_pattern_ops'}),
        Index('insights_user_id_e7894616', 'user_id'),
        Index('insights_user_id_e7894616_like', 'user_id', postgresql_ops={'user_id': 'varchar_pattern_ops'}),
    )


class Taxonomy(Base):
    __tablename__ = "taxonomies"

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("projects.id", ondelete="CASCADE", name="taxonomies_project_id_3d0a77b7_fk_projects_id"), nullable=True)
    type: Mapped[str] = mapped_column(String(64), nullable=False, default='taxonomy')
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default='active')
    is_pinned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    taxonomy: Mapped[Any] = mapped_column(JSONB, nullable=False, default=dict)
    payload: Mapped[Any] = mapped_column(JSONB, nullable=False, default=dict)

    project: Mapped[Optional["Project"]] = relationship("Project", foreign_keys=[project_id])

    __table_args__ = (
        Index('taxonomies_created_at_98607f1e', 'created_at'),
        Index('taxonomies_id_c1ca2d88_like', 'id', postgresql_ops={'id': 'varchar_pattern_ops'}),
        Index('taxonomies_is_pinned_21426868', 'is_pinned'),
        Index('taxonomies_project_id_3d0a77b7', 'project_id'),
        Index('taxonomies_project_id_3d0a77b7_like', 'project_id', postgresql_ops={'project_id': 'varchar_pattern_ops'}),
        Index('taxonomies_status_2acf6da0', 'status'),
        Index('taxonomies_status_2acf6da0_like', 'status', postgresql_ops={'status': 'varchar_pattern_ops'}),
        Index('taxonomies_type_bbe2a1df', 'type'),
        Index('taxonomies_type_bbe2a1df_like', 'type', postgresql_ops={'type': 'varchar_pattern_ops'}),
        Index('taxonomies_version_4703212a', 'version'),
    )


class UsageRecord(Base):
    __tablename__ = "usage"

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("projects.id", ondelete="CASCADE", name="usage_project_id_55d1a639_fk_projects_id"), nullable=True)
    user_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("users.id", ondelete="CASCADE", name="usage_user_id_4b0190b0_fk_users_id"), nullable=True)
    type: Mapped[str] = mapped_column(String(64), nullable=False, default='usage')
    endpoint: Mapped[str] = mapped_column(String(255), nullable=False, default='')
    count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    payload: Mapped[Any] = mapped_column(JSONB, nullable=False, default=dict)

    project: Mapped[Optional["Project"]] = relationship("Project", foreign_keys=[project_id])
    user: Mapped[Optional["UserAccount"]] = relationship("UserAccount", foreign_keys=[user_id])

    __table_args__ = (
        Index('usage_created_at_97b655c9', 'created_at'),
        Index('usage_endpoint_94e04740', 'endpoint'),
        Index('usage_endpoint_94e04740_like', 'endpoint', postgresql_ops={'endpoint': 'varchar_pattern_ops'}),
        Index('usage_id_7f481b1b_like', 'id', postgresql_ops={'id': 'varchar_pattern_ops'}),
        Index('usage_project_id_55d1a639', 'project_id'),
        Index('usage_project_id_55d1a639_like', 'project_id', postgresql_ops={'project_id': 'varchar_pattern_ops'}),
        Index('usage_type_d98440bd', 'type'),
        Index('usage_type_d98440bd_like', 'type', postgresql_ops={'type': 'varchar_pattern_ops'}),
        Index('usage_user_id_4b0190b0', 'user_id'),
        Index('usage_user_id_4b0190b0_like', 'user_id', postgresql_ops={'user_id': 'varchar_pattern_ops'}),
    )


class CommentExtraction(Base):
    __tablename__ = "comment_extractions"

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("projects.id", ondelete="CASCADE", name="comment_extractions_project_id_4eab6a7d_fk_projects_id"), nullable=True)
    user_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("users.id", ondelete="CASCADE", name="comment_extractions_user_id_e6737972_fk_users_id"), nullable=True)
    type: Mapped[str] = mapped_column(String(64), nullable=False, default='comment_extraction')
    source_type: Mapped[str] = mapped_column(String(64), nullable=False, default='')
    payload: Mapped[Any] = mapped_column(JSONB, nullable=False, default=dict)

    project: Mapped[Optional["Project"]] = relationship("Project", foreign_keys=[project_id])
    user: Mapped[Optional["UserAccount"]] = relationship("UserAccount", foreign_keys=[user_id])

    __table_args__ = (
        Index('comment_extractions_created_at_9f982590', 'created_at'),
        Index('comment_extractions_id_bda4a4d6_like', 'id', postgresql_ops={'id': 'varchar_pattern_ops'}),
        Index('comment_extractions_project_id_4eab6a7d', 'project_id'),
        Index('comment_extractions_project_id_4eab6a7d_like', 'project_id', postgresql_ops={'project_id': 'varchar_pattern_ops'}),
        Index('comment_extractions_type_8ee54ab5', 'type'),
        Index('comment_extractions_type_8ee54ab5_like', 'type', postgresql_ops={'type': 'varchar_pattern_ops'}),
        Index('comment_extractions_user_id_e6737972', 'user_id'),
        Index('comment_extractions_user_id_e6737972_like', 'user_id', postgresql_ops={'user_id': 'varchar_pattern_ops'}),
    )


class InsightRule(Base):
    __tablename__ = "insight_rules"

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), ForeignKey("projects.id", ondelete="CASCADE", name="insight_rules_project_id_2164a3df_fk_projects_id"), nullable=False)
    type: Mapped[str] = mapped_column(String(64), nullable=False, default='insight_rule')
    payload: Mapped[Any] = mapped_column(JSONB, nullable=False, default=dict)

    project: Mapped[Optional["Project"]] = relationship("Project", foreign_keys=[project_id])

    __table_args__ = (
        UniqueConstraint('project_id', name='uq_insight_rule_project'),
        Index('insight_rules_created_at_e5a99c18', 'created_at'),
        Index('insight_rules_id_aa674821_like', 'id', postgresql_ops={'id': 'varchar_pattern_ops'}),
        Index('insight_rules_project_id_2164a3df', 'project_id'),
        Index('insight_rules_project_id_2164a3df_like', 'project_id', postgresql_ops={'project_id': 'varchar_pattern_ops'}),
        Index('insight_rules_type_f1dcb76b', 'type'),
        Index('insight_rules_type_f1dcb76b_like', 'type', postgresql_ops={'type': 'varchar_pattern_ops'}),
    )


class InsightReview(Base):
    __tablename__ = "insight_reviews"

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), ForeignKey("projects.id", ondelete="CASCADE", name="insight_reviews_project_id_1b12c0ce_fk_projects_id"), nullable=False)
    type: Mapped[str] = mapped_column(String(64), nullable=False, default='insight_review')
    status: Mapped[str] = mapped_column(String(64), nullable=False, default='')
    payload: Mapped[Any] = mapped_column(JSONB, nullable=False, default=dict)

    project: Mapped[Optional["Project"]] = relationship("Project", foreign_keys=[project_id])

    __table_args__ = (
        Index('insight_reviews_created_at_4edf3e1c', 'created_at'),
        Index('insight_reviews_id_dbf12f98_like', 'id', postgresql_ops={'id': 'varchar_pattern_ops'}),
        Index('insight_reviews_project_id_1b12c0ce', 'project_id'),
        Index('insight_reviews_project_id_1b12c0ce_like', 'project_id', postgresql_ops={'project_id': 'varchar_pattern_ops'}),
        Index('insight_reviews_status_e5e8098c', 'status'),
        Index('insight_reviews_status_e5e8098c_like', 'status', postgresql_ops={'status': 'varchar_pattern_ops'}),
        Index('insight_reviews_type_d688b734', 'type'),
        Index('insight_reviews_type_d688b734_like', 'type', postgresql_ops={'type': 'varchar_pattern_ops'}),
    )


class IngestionSchedule(Base):
    __tablename__ = "ingestion_schedules"

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[Optional[str]] = mapped_column(String(64), ForeignKey("projects.id", ondelete="CASCADE", name="ingestion_schedules_project_id_d6e35bca_fk_projects_id"), nullable=True)
    type: Mapped[str] = mapped_column(String(64), nullable=False, default='ingestion_schedule')
    status: Mapped[str] = mapped_column(String(32), nullable=False, default='active')
    payload: Mapped[Any] = mapped_column(JSONB, nullable=False, default=dict)

    project: Mapped[Optional["Project"]] = relationship("Project", foreign_keys=[project_id])

    __table_args__ = (
        Index('ingestion_schedules_created_at_a78b78d5', 'created_at'),
        Index('ingestion_schedules_id_7c2f9477_like', 'id', postgresql_ops={'id': 'varchar_pattern_ops'}),
        Index('ingestion_schedules_project_id_d6e35bca', 'project_id'),
        Index('ingestion_schedules_project_id_d6e35bca_like', 'project_id', postgresql_ops={'project_id': 'varchar_pattern_ops'}),
        Index('ingestion_schedules_status_779351d7', 'status'),
        Index('ingestion_schedules_status_779351d7_like', 'status', postgresql_ops={'status': 'varchar_pattern_ops'}),
        Index('ingestion_schedules_type_d6b51b8f', 'type'),
        Index('ingestion_schedules_type_d6b51b8f_like', 'type', postgresql_ops={'type': 'varchar_pattern_ops'}),
    )


def _assign_display_number(mapper, connection, target):
    """Auto-assign the next per-project display number (was Model.save())."""
    if target.display_number is None and target.project_id:
        table = mapper.local_table
        max_num = connection.execute(
            select(func.max(table.c.display_number)).where(table.c.project_id == target.project_id)
        ).scalar()
        target.display_number = (max_num or 0) + 1


event.listen(Analysis, "before_insert", _assign_display_number)
event.listen(Insight, "before_insert", _assign_display_number)
