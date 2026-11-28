"""Monthly quotas: checking and consuming per workspace and per period."""

from __future__ import annotations

import threading

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import session_scope
from app.core.errors import QuotaExceeded
from app.features.billing import QuotaKind, check_quota, check_token_budget, consume_quota, current_period
from app.features.billing.models import MonthlyUsage, Subscription


@pytest.fixture
def limits(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "quota_analysis_per_month", 3)
    monkeypatch.setattr(settings, "quota_work_items_per_month", 2)
    monkeypatch.setattr(settings, "quota_llm_tokens_per_month", 1000)
    return settings


def _usage(workspace_id, period=None) -> MonthlyUsage | None:
    with session_scope() as s:
        return s.scalars(
            select(MonthlyUsage).where(
                MonthlyUsage.workspace_id == workspace_id, MonthlyUsage.period == (period or current_period())
            )
        ).one_or_none()


def _consume(workspace_id, kind, amount=1) -> int:
    with session_scope() as s:
        return consume_quota(s, workspace_id, kind, amount)


def test_under_the_limit_check_passes_and_consume_counts(limits, make_user, make_workspace):
    ws = make_workspace(make_user())

    with session_scope() as s:
        check_quota(s, ws.id, QuotaKind.ANALYSIS)
    assert _consume(ws.id, QuotaKind.ANALYSIS) == 1
    assert _consume(ws.id, QuotaKind.ANALYSIS, 2) == 3

    usage = _usage(ws.id)
    assert (usage.analysis_count, usage.work_item_generation_count, usage.llm_tokens_used) == (3, 0, 0)


def test_at_the_limit_check_raises_429_quota_exceeded_with_details(limits, make_user, make_workspace):
    ws = make_workspace(make_user())
    _consume(ws.id, QuotaKind.WORK_ITEM_GENERATION, 2)

    with session_scope() as s, pytest.raises(QuotaExceeded) as exc:
        check_quota(s, ws.id, QuotaKind.WORK_ITEM_GENERATION)

    err = exc.value
    assert (err.status_code, err.code) == (429, "quota_exceeded")
    assert err.details == {"kind": "work_item_generation", "limit": 2, "used": 2, "period": current_period()}


def test_consume_never_pushes_the_counter_past_the_limit(limits, make_user, make_workspace):
    ws = make_workspace(make_user())
    _consume(ws.id, QuotaKind.ANALYSIS, 2)

    with pytest.raises(QuotaExceeded):
        _consume(ws.id, QuotaKind.ANALYSIS, 2)  # 2 + 2 > 3
    assert _usage(ws.id).analysis_count == 2

    assert _consume(ws.id, QuotaKind.ANALYSIS) == 3
    with pytest.raises(QuotaExceeded):
        _consume(ws.id, QuotaKind.ANALYSIS)
    assert _usage(ws.id).analysis_count == 3


def test_a_first_charge_larger_than_the_limit_is_refused(limits, make_user, make_workspace):
    ws = make_workspace(make_user())

    with pytest.raises(QuotaExceeded):
        _consume(ws.id, QuotaKind.ANALYSIS, 4)
    assert _usage(ws.id) is None


def test_quotas_are_counted_per_workspace(limits, make_user, make_workspace):
    owner = make_user()
    full, other = make_workspace(owner, "Full"), make_workspace(owner, "Other")
    _consume(full.id, QuotaKind.ANALYSIS, 3)

    with session_scope() as s:
        check_quota(s, other.id, QuotaKind.ANALYSIS)
    assert _consume(other.id, QuotaKind.ANALYSIS) == 1


def test_quotas_reset_with_the_period(limits, make_user, make_workspace):
    ws = make_workspace(make_user())
    with session_scope() as s:
        s.add(MonthlyUsage(workspace_id=ws.id, period="2000-01", analysis_count=3))

    with session_scope() as s:
        check_quota(s, ws.id, QuotaKind.ANALYSIS)
    assert _consume(ws.id, QuotaKind.ANALYSIS) == 1
    assert _usage(ws.id, "2000-01").analysis_count == 3


def test_subscription_quota_overrides_replace_the_default_limit(limits, make_user, make_workspace):
    ws = make_workspace(make_user())
    with session_scope() as s:
        s.add(Subscription(workspace_id=ws.id, quota_overrides={"analysis": 5}))

    assert _consume(ws.id, QuotaKind.ANALYSIS, 5) == 5
    with pytest.raises(QuotaExceeded):
        _consume(ws.id, QuotaKind.ANALYSIS)


def test_token_budget_passes_while_the_estimate_fits_what_is_left(limits, make_user, make_workspace):
    ws = make_workspace(make_user())
    _consume(ws.id, QuotaKind.LLM_TOKENS, 400)

    with session_scope() as s:
        check_token_budget(s, ws.id, 600, work="This analysis")


def test_token_budget_refuses_an_estimate_larger_than_what_is_left(limits, make_user, make_workspace):
    ws = make_workspace(make_user())
    _consume(ws.id, QuotaKind.LLM_TOKENS, 400)

    with session_scope() as s, pytest.raises(QuotaExceeded) as exc:
        check_token_budget(s, ws.id, 1_300, work="This analysis")

    err = exc.value
    assert (err.status_code, err.code) == (429, "quota_exceeded")
    assert err.message.startswith("This analysis needs about 1,300 tokens; 600 left this month.")
    assert err.details == {"kind": "llm_tokens", "limit": 1000, "used": 400, "needed": 1300, "period": current_period()}


def test_token_budget_used_up_refuses_with_the_usual_limit_message(limits, make_user, make_workspace):
    ws = make_workspace(make_user())
    _consume(ws.id, QuotaKind.LLM_TOKENS, 1000)

    with session_scope() as s, pytest.raises(QuotaExceeded) as exc:
        check_token_budget(s, ws.id, 1, work="This analysis")

    assert exc.value.message.startswith("Monthly AI tokens limit reached (1,000/1,000).")


def test_concurrent_consumption_counts_every_charge_and_stops_at_the_limit(limits, make_user, make_workspace):
    ws = make_workspace(make_user())
    limits.quota_analysis_per_month = 5
    results: list[str] = []
    barrier = threading.Barrier(8)

    def worker():
        barrier.wait()
        try:
            _consume(ws.id, QuotaKind.ANALYSIS)
            results.append("ok")
        except QuotaExceeded:
            results.append("refused")

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(results) == ["ok"] * 5 + ["refused"] * 3
    assert _usage(ws.id).analysis_count == 5


def test_two_concurrent_increments_both_land(limits, make_user, make_workspace):
    ws = make_workspace(make_user())
    barrier = threading.Barrier(2)

    def worker():
        barrier.wait()
        _consume(ws.id, QuotaKind.WORK_ITEM_GENERATION)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert _usage(ws.id).work_item_generation_count == 2
