"""Cost math for LLM calls. Exact Decimals: input and output must never be conflated."""

from __future__ import annotations

import logging
from decimal import Decimal

import pytest

from app.core.config import get_settings
from app.infrastructure.llm import pricing
from app.infrastructure.llm.pricing import compute_cost, get_model_price, normalize_model_name


@pytest.fixture(autouse=True)
def _fresh_pricing():
    pricing.reset_pricing_cache()
    yield
    get_settings.cache_clear()
    pricing.reset_pricing_cache()


@pytest.fixture
def pricing_env(monkeypatch):
    def apply(**env):
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        get_settings.cache_clear()
        pricing.reset_pricing_cache()

    return apply


def test_default_deployment_is_priced():
    price = get_model_price("gpt-5-mini")
    assert price is not None
    assert (price.input_per_1k, price.output_per_1k, price.cached_input_per_1k) == (
        Decimal("0.00025"), Decimal("0.002"), Decimal("0.000025"),
    )


def test_output_costs_more_than_input_for_every_chat_model():
    for name, price in pricing.known_models().items():
        if price.output_per_1k:
            assert price.output_per_1k > price.input_per_1k, name


def test_normalization_strips_prefix_and_version_date():
    assert normalize_model_name("llm:GPT-5-Mini") == "gpt-5-mini"
    assert get_model_price("gpt-4o-mini-2024-07-18") is not None
    assert get_model_price("gpt-5-mini-2025-08-07").model == "gpt-5-mini"
    assert get_model_price("azure:gpt-5-mini") is not None


def test_exact_cost_for_known_model():
    cost = compute_cost("gpt-5-mini", input_tokens=10_000, output_tokens=5_000)
    assert cost.priced
    assert cost.input_cost == Decimal("0.00250000")
    assert cost.output_cost == Decimal("0.01000000")
    assert cost.total_cost == Decimal("0.01250000")
    assert cost.currency == "USD"


def test_input_and_output_priced_at_different_rates():
    cost = compute_cost("gpt-5-mini", input_tokens=1_000, output_tokens=1_000)
    assert cost.input_cost == Decimal("0.00025000")
    assert cost.output_cost == Decimal("0.00200000")
    assert cost.output_cost == cost.input_cost * 8


def test_costs_are_decimal_never_float():
    cost = compute_cost("gpt-5-mini", input_tokens=333, output_tokens=777)
    assert all(isinstance(v, Decimal) for v in (cost.input_cost, cost.output_cost, cost.total_cost))


def test_reasoning_tokens_are_not_double_billed():
    without = compute_cost("gpt-5-mini", input_tokens=1_000, output_tokens=4_000)
    with_reasoning = compute_cost("gpt-5-mini", input_tokens=1_000, output_tokens=4_000, reasoning_tokens=3_000)
    assert without.total_cost == with_reasoning.total_cost


def test_cached_input_priced_at_the_discounted_rate():
    cost = compute_cost("gpt-5-mini", input_tokens=10_000, output_tokens=0, cached_input_tokens=8_000)
    assert cost.input_cost == Decimal("0.00070000")


def test_cached_tokens_are_clamped_to_input():
    cost = compute_cost("gpt-5-mini", input_tokens=1_000, output_tokens=0, cached_input_tokens=99_999)
    assert cost.input_cost == Decimal("0.00002500")


def test_unknown_model_costs_zero_and_warns_once(caplog):
    with caplog.at_level(logging.WARNING, logger=pricing.__name__):
        for _ in range(5):
            cost = compute_cost("nonexistent-deployment", input_tokens=500, output_tokens=250)
    assert cost.priced is False
    assert (cost.input_cost, cost.output_cost, cost.total_cost) == (Decimal("0"), Decimal("0"), Decimal("0"))
    assert len([r for r in caplog.records if "No LLM price" in r.getMessage()]) == 1


def test_unknown_or_empty_model_has_no_price():
    assert get_model_price("totally-made-up-model") is None
    assert get_model_price("") is None
    assert get_model_price(None) is None


def test_json_override_replaces_only_the_given_fields(pricing_env):
    pricing_env(LLM_PRICING_JSON='{"gpt-5-mini": {"input_per_1k": "0.5"}}')
    price = get_model_price("gpt-5-mini")
    assert price.input_per_1k == Decimal("0.5")
    assert price.output_per_1k == Decimal("0.002")


def test_json_override_can_define_a_new_model(pricing_env):
    pricing_env(LLM_PRICING_JSON='{"my-private-deployment": {"input_per_1k": "0.003", "output_per_1k": "0.012"}}')
    cost = compute_cost("my-private-deployment", input_tokens=1_000, output_tokens=1_000)
    assert cost.priced
    assert cost.total_cost == Decimal("0.01500000")


def test_malformed_json_override_is_ignored(pricing_env):
    pricing_env(LLM_PRICING_JSON="{not json")
    assert get_model_price("gpt-5-mini").input_per_1k == Decimal("0.00025")


def test_pricing_version_is_configurable(pricing_env):
    pricing_env(LLM_PRICING_VERSION="acme-contract-v3")
    assert compute_cost("gpt-5-mini", input_tokens=1, output_tokens=1).pricing_version == "acme-contract-v3"
