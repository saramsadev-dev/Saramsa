"""Billing tables: Stripe subscriptions, webhook receipts, monthly quota counters and the LLM cost ledger."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import BigInteger, Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin

#: Stripe subscription statuses that unlock the paid features.
ACTIVE_STATUSES = ("active", "trialing")
#: Statuses after which Stripe no longer bills the subscription.
ENDED_STATUSES = ("inactive", "canceled", "incomplete_expired")


class Subscription(TimestampMixin, Base):
    """A workspace's Stripe customer and subscription, kept in sync by the webhook. At most one per workspace."""

    __tablename__ = "subscriptions"

    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), unique=True)
    stripe_customer_id: Mapped[str | None] = mapped_column(String(128), index=True)
    stripe_subscription_id: Mapped[str | None] = mapped_column(String(128), index=True)
    stripe_price_id: Mapped[str | None] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(32), default="inactive")
    current_period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    current_period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_at_period_end: Mapped[bool] = mapped_column(Boolean, default=False)
    canceled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    livemode: Mapped[bool] = mapped_column(Boolean, default=False)
    #: Per-workspace monthly limits that replace the defaults, keyed by quota kind: ``{"analysis": 500}``.
    quota_overrides: Mapped[dict] = mapped_column(JSONB, default=dict)


class StripeWebhookEvent(TimestampMixin, Base):
    """Every Stripe event received; ``processed_at`` set once it has been applied (replays are skipped)."""

    __tablename__ = "stripe_webhook_events"

    stripe_event_id: Mapped[str] = mapped_column(String(128), unique=True)
    event_type: Mapped[str] = mapped_column(String(128))
    livemode: Mapped[bool] = mapped_column(Boolean, default=False)
    payload: Mapped[dict] = mapped_column(JSONB)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_message: Mapped[str] = mapped_column(Text, default="")


class MonthlyUsage(TimestampMixin, Base):
    """A workspace's quota counters for one calendar month (UTC), ``period`` = ``"YYYY-MM"``."""

    __tablename__ = "monthly_usage"
    __table_args__ = (
        Index("uq_monthly_usage_workspace_period", "workspace_id", "period", unique=True),
        CheckConstraint("analysis_count >= 0", name="ck_monthly_usage_analysis_count"),
        CheckConstraint("work_item_generation_count >= 0", name="ck_monthly_usage_work_item_generation_count"),
        CheckConstraint("llm_tokens_used >= 0", name="ck_monthly_usage_llm_tokens_used"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    period: Mapped[str] = mapped_column(String(7))
    analysis_count: Mapped[int] = mapped_column(Integer, default=0)
    work_item_generation_count: Mapped[int] = mapped_column(Integer, default=0)
    llm_tokens_used: Mapped[int] = mapped_column(BigInteger, default=0)


class LlmUsage(TimestampMixin, Base):
    """One row per LLM request: tokens, cost and who pays.

    An append-only cost ledger, so the attribution columns are plain ids, not
    foreign keys: rows outlive deleted workspaces and projects. ``priced`` is
    False when the model has no known price (costs are then 0).
    """

    __tablename__ = "llm_usage"
    __table_args__ = (
        Index("ix_llm_usage_workspace_created", "workspace_id", "created_at"),
        Index("ix_llm_usage_project_created", "project_id", "created_at"),
    )

    workspace_id: Mapped[uuid.UUID | None] = mapped_column()
    project_id: Mapped[uuid.UUID | None] = mapped_column()
    user_id: Mapped[uuid.UUID | None] = mapped_column()
    task_type: Mapped[str] = mapped_column(String(64))
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(128))
    operation: Mapped[str] = mapped_column(String(16))
    input_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    output_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    reasoning_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    cached_input_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    total_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    input_cost: Mapped[Decimal] = mapped_column(Numeric(20, 10), default=Decimal(0))
    output_cost: Mapped[Decimal] = mapped_column(Numeric(20, 10), default=Decimal(0))
    total_cost: Mapped[Decimal] = mapped_column(Numeric(20, 10), default=Decimal(0))
    currency: Mapped[str] = mapped_column(String(8), default="USD")
    priced: Mapped[bool] = mapped_column(Boolean, default=False)
    pricing_version: Mapped[str] = mapped_column(String(32), default="")
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    success: Mapped[bool] = mapped_column(Boolean, default=True)
    error: Mapped[str | None] = mapped_column(Text)
    #: Fixed failure category (``rate_limited``, ``timeout_or_network``...): group by this, not ``error``.
    error_type: Mapped[str | None] = mapped_column(String(32))
    #: The background run the call belonged to (analysis run, discovery or work-item request id).
    run_id: Mapped[str | None] = mapped_column(String(64), index=True)
    #: The API request that made the call, or that started its run.
    request_id: Mapped[str | None] = mapped_column(String(64))
