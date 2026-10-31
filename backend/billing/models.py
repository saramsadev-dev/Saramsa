"""SQLAlchemy models for billing.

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


class BillingProfile(Base):
    __tablename__ = "billing_profiles"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    user_id: Mapped[str] = mapped_column(String(64), nullable=False, default='')
    organization_id: Mapped[str] = mapped_column(String(64), nullable=False, default='')
    stripe_customer_id: Mapped[str] = mapped_column(String(128), nullable=False, default='')
    stripe_subscription_id: Mapped[str] = mapped_column(String(128), nullable=False, default='')
    stripe_price_id: Mapped[str] = mapped_column(String(128), nullable=False, default='')
    subscription_status: Mapped[str] = mapped_column(String(32), nullable=False, default='inactive')
    current_period_start: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    current_period_end: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    cancel_at_period_end: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    canceled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    livemode: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    metadata_: Mapped[Any] = mapped_column('metadata', JSONB, nullable=False, default=dict)

    __table_args__ = (
        UniqueConstraint('stripe_customer_id', name='billing_profiles_stripe_customer_id_key'),
        UniqueConstraint('stripe_subscription_id', name='billing_profiles_stripe_subscription_id_key'),
        Index('billing_pro_organiz_1ec0c1_idx', 'organization_id'),
        Index('billing_pro_stripe__174004_idx', 'stripe_subscription_id'),
        Index('billing_pro_stripe__d808dc_idx', 'stripe_customer_id'),
        Index('billing_pro_subscri_1be656_idx', 'subscription_status'),
        Index('billing_pro_user_id_058145_idx', 'user_id'),
        Index('billing_profiles_created_at_f9a67a67', 'created_at'),
        Index('billing_profiles_organization_id_8f2e61d4', 'organization_id'),
        Index('billing_profiles_organization_id_8f2e61d4_like', 'organization_id', postgresql_ops={'organization_id': 'varchar_pattern_ops'}),
        Index('billing_profiles_stripe_customer_id_8fcfa82d_like', 'stripe_customer_id', postgresql_ops={'stripe_customer_id': 'varchar_pattern_ops'}),
        Index('billing_profiles_stripe_subscription_id_89cb8b47_like', 'stripe_subscription_id', postgresql_ops={'stripe_subscription_id': 'varchar_pattern_ops'}),
        Index('billing_profiles_subscription_status_d883b097', 'subscription_status'),
        Index('billing_profiles_subscription_status_d883b097_like', 'subscription_status', postgresql_ops={'subscription_status': 'varchar_pattern_ops'}),
        Index('billing_profiles_user_id_cf55ba80', 'user_id'),
        Index('billing_profiles_user_id_cf55ba80_like', 'user_id', postgresql_ops={'user_id': 'varchar_pattern_ops'}),
        Index('uq_billing_profile_org', 'organization_id', unique=True, postgresql_where=text("(organization_id)::text > ''::text")),
    )


class BillingWebhookEvent(Base):
    __tablename__ = "billing_webhook_events"

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    stripe_event_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(128), nullable=False, default='')
    processed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    processed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[str] = mapped_column(Text, nullable=False, default='')
    payload: Mapped[Any] = mapped_column(JSONB, nullable=False, default=dict)
    livemode: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    __table_args__ = (
        Index('billing_web_created_f6178e_idx', 'created_at'),
        Index('billing_web_event_t_d567de_idx', 'event_type'),
        Index('billing_web_process_177aea_idx', 'processed'),
        Index('billing_webhook_events_created_at_37af96a6', 'created_at'),
        Index('billing_webhook_events_event_type_79cf5928', 'event_type'),
        Index('billing_webhook_events_event_type_79cf5928_like', 'event_type', postgresql_ops={'event_type': 'varchar_pattern_ops'}),
        Index('billing_webhook_events_processed_91d09bbc', 'processed'),
        Index('billing_webhook_events_stripe_event_id_269971fd_like', 'stripe_event_id', postgresql_ops={'stripe_event_id': 'varchar_pattern_ops'}),
    )


class UsageRecord(Base):
    __tablename__ = "billing_usage_records"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    organization_id: Mapped[str] = mapped_column(String(64), nullable=False, default='')
    user_id: Mapped[str] = mapped_column(String(64), nullable=False, default='')
    period: Mapped[str] = mapped_column(String(7), nullable=False, default='')
    analysis_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    work_item_gen_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    llm_tokens_used: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)

    __table_args__ = (
        Index('billing_usa_organiz_92eefa_idx', 'organization_id', 'period'),
        Index('billing_usa_user_id_e84451_idx', 'user_id', 'period'),
        Index('billing_usage_records_created_at_7afd53ef', 'created_at'),
        Index('billing_usage_records_organization_id_f40a323e', 'organization_id'),
        Index('billing_usage_records_organization_id_f40a323e_like', 'organization_id', postgresql_ops={'organization_id': 'varchar_pattern_ops'}),
        Index('billing_usage_records_period_4178cc7c', 'period'),
        Index('billing_usage_records_period_4178cc7c_like', 'period', postgresql_ops={'period': 'varchar_pattern_ops'}),
        Index('billing_usage_records_user_id_41f30651', 'user_id'),
        Index('billing_usage_records_user_id_41f30651_like', 'user_id', postgresql_ops={'user_id': 'varchar_pattern_ops'}),
        Index('uq_usage_org_period', 'organization_id', 'period', unique=True, postgresql_where=text("(organization_id)::text > ''::text")),
        Index('uq_usage_user_period', 'user_id', 'period', unique=True, postgresql_where=text("(organization_id)::text = ''::text")),
        CheckConstraint('(analysis_count >= 0)', name='billing_usage_records_analysis_count_check'),
        CheckConstraint('(llm_tokens_used >= 0)', name='billing_usage_records_llm_tokens_used_check'),
        CheckConstraint('(work_item_gen_count >= 0)', name='billing_usage_records_work_item_gen_count_check'),
    )


class LLMUsageRecord(Base):
    __tablename__ = "billing_llm_usage_records"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    organization_id: Mapped[str] = mapped_column(String(64), nullable=False, default='')
    project_id: Mapped[str] = mapped_column(String(64), nullable=False, default='')
    user_id: Mapped[str] = mapped_column(String(64), nullable=False, default='')
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default='azure_openai')
    model: Mapped[str] = mapped_column(String(128), nullable=False, default='')
    task_type: Mapped[str] = mapped_column(String(64), nullable=False, default='')
    call_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    input_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    reasoning_tokens: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    cached_input_tokens: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    total_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    input_cost: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 10), nullable=True)
    output_cost: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 10), nullable=True)
    total_cost: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 10), nullable=True)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default='USD')
    pricing_version: Mapped[str] = mapped_column(String(32), nullable=False, default='')
    input_price_per_1k: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 10), nullable=True)
    output_price_per_1k: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 10), nullable=True)
    cached_input_price_per_1k: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 10), nullable=True)
    priced: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    request_id: Mapped[str] = mapped_column(String(128), nullable=False, default='')
    analysis_id: Mapped[str] = mapped_column(String(64), nullable=False, default='')
    latency_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    success: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    metadata_: Mapped[Any] = mapped_column('metadata', JSONB, nullable=False, default=dict)

    __table_args__ = (
        Index('billing_llm_usage_records_analysis_id_d49b64a4', 'analysis_id'),
        Index('billing_llm_usage_records_analysis_id_d49b64a4_like', 'analysis_id', postgresql_ops={'analysis_id': 'varchar_pattern_ops'}),
        Index('billing_llm_usage_records_created_at_d5cf276b', 'created_at'),
        Index('billing_llm_usage_records_model_f671f4ba', 'model'),
        Index('billing_llm_usage_records_model_f671f4ba_like', 'model', postgresql_ops={'model': 'varchar_pattern_ops'}),
        Index('billing_llm_usage_records_organization_id_dc44318e', 'organization_id'),
        Index('billing_llm_usage_records_organization_id_dc44318e_like', 'organization_id', postgresql_ops={'organization_id': 'varchar_pattern_ops'}),
        Index('billing_llm_usage_records_priced_0a93c199', 'priced'),
        Index('billing_llm_usage_records_project_id_96c3987d', 'project_id'),
        Index('billing_llm_usage_records_project_id_96c3987d_like', 'project_id', postgresql_ops={'project_id': 'varchar_pattern_ops'}),
        Index('billing_llm_usage_records_provider_199fe047', 'provider'),
        Index('billing_llm_usage_records_provider_199fe047_like', 'provider', postgresql_ops={'provider': 'varchar_pattern_ops'}),
        Index('billing_llm_usage_records_request_id_664eb4e5', 'request_id'),
        Index('billing_llm_usage_records_request_id_664eb4e5_like', 'request_id', postgresql_ops={'request_id': 'varchar_pattern_ops'}),
        Index('billing_llm_usage_records_success_b6994cb7', 'success'),
        Index('billing_llm_usage_records_task_type_881e1709', 'task_type'),
        Index('billing_llm_usage_records_task_type_881e1709_like', 'task_type', postgresql_ops={'task_type': 'varchar_pattern_ops'}),
        Index('billing_llm_usage_records_user_id_6e3471fe', 'user_id'),
        Index('billing_llm_usage_records_user_id_6e3471fe_like', 'user_id', postgresql_ops={'user_id': 'varchar_pattern_ops'}),
        Index('llmusage_analysis_idx', 'analysis_id'),
        Index('llmusage_model_created_idx', 'model', 'created_at'),
        Index('llmusage_org_created_idx', 'organization_id', 'created_at'),
        Index('llmusage_proj_created_idx', 'project_id', 'created_at'),
        Index('llmusage_task_created_idx', 'task_type', 'created_at'),
        Index('llmusage_user_created_idx', 'user_id', 'created_at'),
        CheckConstraint('(cached_input_tokens >= 0)', name='billing_llm_usage_records_cached_input_tokens_check'),
        CheckConstraint('(call_count >= 0)', name='billing_llm_usage_records_call_count_check'),
        CheckConstraint('(input_tokens >= 0)', name='billing_llm_usage_records_input_tokens_check'),
        CheckConstraint('(latency_ms >= 0)', name='billing_llm_usage_records_latency_ms_check'),
        CheckConstraint('(output_tokens >= 0)', name='billing_llm_usage_records_output_tokens_check'),
        CheckConstraint('(reasoning_tokens >= 0)', name='billing_llm_usage_records_reasoning_tokens_check'),
        CheckConstraint('(total_tokens >= 0)', name='billing_llm_usage_records_total_tokens_check'),
    )
