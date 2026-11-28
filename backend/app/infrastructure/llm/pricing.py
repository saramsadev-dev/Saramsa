"""Per-model LLM price table and cost math.

Prices are USD per 1,000 tokens (vendor price lists quote per 1,000,000:
divide by 1,000). Money is always ``Decimal``.

Token classes:

* input: ``prompt_tokens`` at ``input_per_1k``;
* cached input: ``prompt_tokens_details.cached_tokens``, a SUBSET of the
  input, re-priced at ``cached_input_per_1k`` when the model has that rate;
* output: ``completion_tokens`` at ``output_per_1k``. Reasoning tokens are a
  subset of the output and billed at the output rate on OpenAI / Azure, so they
  are never charged twice. ``reasoning_per_1k`` exists only for a provider that
  bills them separately.

Overrides without a deploy: ``LLM_PRICING_JSON`` holds a JSON object of the
same shape (``{"gpt-5-mini": {"input_per_1k": "0.00025", ...}}``); fields not
given keep their base value. Set ``LLM_PRICING_VERSION`` when prices change so
recorded rows stay auditable.

An unknown model costs zero with ``priced=False`` and a warning logged once
per model name: tokens are still recorded.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from dataclasses import dataclass, replace
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from app.core.config import get_settings

logger = logging.getLogger(__name__)

DEFAULT_CURRENCY = "USD"
PRICING_VERSION = "2026-07-29.1"
# 8 dp: a cheap call costs ~$0.00025, which 6 dp would round towards zero.
COST_QUANTIZE = Decimal("0.00000001")
ZERO = Decimal("0")

_DATE_SUFFIX_RE = re.compile(r"-(\d{4}-\d{2}-\d{2}|\d{4})$")
_PREFIX_RE = re.compile(r"^(llm|azure|azure_openai|openai):")


@dataclass(frozen=True)
class ModelPrice:
    model: str
    input_per_1k: Decimal
    output_per_1k: Decimal
    cached_input_per_1k: Decimal | None = None
    reasoning_per_1k: Decimal | None = None


@dataclass(frozen=True)
class CostBreakdown:
    priced: bool
    model: str
    input_cost: Decimal
    output_cost: Decimal
    total_cost: Decimal
    currency: str
    pricing_version: str


def _p(model: str, input_: str, output: str, cached: str | None = None) -> ModelPrice:
    return ModelPrice(model, Decimal(input_), Decimal(output), Decimal(cached) if cached else None)


# Public OpenAI / Azure OpenAI Global Standard list prices, captured 2026-07-29.
# gpt-5-mini (the default deployment) was checked against Azure's own pricing.
# Contracted / PTU / regional prices differ: override via LLM_PRICING_JSON.
_BASE_PRICING: dict[str, ModelPrice] = {
    p.model: p
    for p in (
        # gpt-6 prices from OpenAI's model pages (2026-11-21); check Azure's own rate card.
        _p("gpt-6-luna", "0.0001", "0.0005", "0.00001"),
        _p("gpt-6.1-sol", "0.002", "0.01", "0.0001"),
        _p("gpt-5", "0.00125", "0.01", "0.000125"),
        _p("gpt-5-mini", "0.00025", "0.002", "0.000025"),
        _p("gpt-5-nano", "0.00005", "0.0004", "0.000005"),
        _p("gpt-4.1", "0.002", "0.008", "0.0005"),
        _p("gpt-4.1-mini", "0.0004", "0.0016", "0.0001"),
        _p("gpt-4.1-nano", "0.0001", "0.0004", "0.000025"),
        _p("gpt-4o", "0.0025", "0.01", "0.00125"),
        _p("gpt-4o-mini", "0.00015", "0.0006", "0.000075"),
        _p("o3", "0.002", "0.008", "0.0005"),
        _p("o3-mini", "0.0011", "0.0044", "0.00055"),
        _p("o4-mini", "0.0011", "0.0044", "0.000275"),
        # Embeddings: input only.
        _p("text-embedding-3-small", "0.00002", "0"),
        _p("text-embedding-3-large", "0.00013", "0"),
        _p("text-embedding-ada-002", "0.0001", "0"),
    )
}

# Azure deployment names people actually create for a base model.
_ALIASES: dict[str, str] = {
    "gpt5": "gpt-5",
    "gpt5mini": "gpt-5-mini",
    "gpt-5mini": "gpt-5-mini",
    "gpt5-mini": "gpt-5-mini",
    "gpt5nano": "gpt-5-nano",
    "gpt-41": "gpt-4.1",
    "gpt-41-mini": "gpt-4.1-mini",
    "gpt-41-nano": "gpt-4.1-nano",
}

_FIELD_ALIASES = {
    "input": "input_per_1k",
    "input_per_1k": "input_per_1k",
    "output": "output_per_1k",
    "output_per_1k": "output_per_1k",
    "cached": "cached_input_per_1k",
    "cached_input": "cached_input_per_1k",
    "cached_input_per_1k": "cached_input_per_1k",
    "reasoning": "reasoning_per_1k",
    "reasoning_per_1k": "reasoning_per_1k",
}

_cache_lock = threading.Lock()
_resolved: dict[str, ModelPrice] | None = None
_warned: set[str] = set()


def normalize_model_name(model: str | None) -> str:
    """``"llm:GPT-5-mini"`` → ``"gpt-5-mini"``."""
    if not model:
        return ""
    return _PREFIX_RE.sub("", str(model).strip().lower()).strip()


def _candidate_keys(model: str | None):
    name = normalize_model_name(model)
    while name:
        yield name
        if name in _ALIASES:
            yield _ALIASES[name]
        stripped = _DATE_SUFFIX_RE.sub("", name)
        if stripped == name:
            return
        name = stripped


def _apply_override(table: dict[str, ModelPrice], model: str, spec: dict) -> None:
    key = normalize_model_name(model)
    fields: dict[str, Decimal | None] = {}
    for raw_field, raw_value in spec.items():
        field = _FIELD_ALIASES.get(str(raw_field).strip().lower())
        if field is None:
            logger.warning("Ignoring unknown LLM pricing field", extra={"field": raw_field, "model": model})
            continue
        try:
            fields[field] = None if raw_value in (None, "") else Decimal(str(raw_value).strip())
        except (InvalidOperation, ValueError):
            logger.warning("Ignoring unparseable LLM price", extra={"field": field, "model": model})
    if not key or not fields:
        return
    existing = table.get(key)
    if existing is not None:
        table[key] = replace(existing, **fields)
    elif fields.get("input_per_1k") is not None and fields.get("output_per_1k") is not None:
        table[key] = ModelPrice(model=key, **{"cached_input_per_1k": None, "reasoning_per_1k": None, **fields})
    else:
        logger.warning("Pricing override for a new model needs input_per_1k and output_per_1k", extra={"model": model})


def _build_table() -> dict[str, ModelPrice]:
    table = dict(_BASE_PRICING)
    raw = get_settings().llm_pricing_json.strip()
    if raw:
        try:
            overrides = json.loads(raw)
        except ValueError as exc:
            logger.error("LLM_PRICING_JSON is not valid JSON; ignoring it: %s", exc)
            overrides = {}
        if not isinstance(overrides, dict):
            logger.warning("LLM_PRICING_JSON must be a JSON object; ignoring it")
            overrides = {}
        for model, spec in overrides.items():
            if isinstance(spec, dict):
                _apply_override(table, model, spec)
    return table


def _table() -> dict[str, ModelPrice]:
    global _resolved
    if _resolved is None:
        with _cache_lock:
            if _resolved is None:
                _resolved = _build_table()
    return _resolved


def reset_pricing_cache() -> None:
    """Re-read overrides on next use (after a settings change)."""
    global _resolved
    with _cache_lock:
        _resolved = None
        _warned.clear()


def known_models() -> dict[str, ModelPrice]:
    return dict(_table())


def pricing_version() -> str:
    return get_settings().llm_pricing_version or PRICING_VERSION


def get_model_price(model: str | None) -> ModelPrice | None:
    table = _table()
    for key in _candidate_keys(model):
        if key in table:
            return table[key]
    return None


def _tokens(value: int | None) -> int:
    return max(0, int(value or 0))


def _q(value: Decimal) -> Decimal:
    return value.quantize(COST_QUANTIZE, rounding=ROUND_HALF_UP)


def compute_cost(
    model: str | None,
    *,
    input_tokens: int | None = 0,
    output_tokens: int | None = 0,
    cached_input_tokens: int | None = None,
    reasoning_tokens: int | None = None,
) -> CostBreakdown:
    """Price one LLM call. Cached and reasoning tokens are clamped to their parent totals."""
    version = pricing_version()
    price = get_model_price(model)
    if price is None:
        key = normalize_model_name(model) or "<empty>"
        with _cache_lock:
            first = key not in _warned
            _warned.add(key)
        if first:
            logger.warning(
                "No LLM price for model %r; recording its tokens at zero cost. Add it to "
                "app.infrastructure.llm.pricing or LLM_PRICING_JSON.",
                model,
            )
        return CostBreakdown(False, normalize_model_name(model), ZERO, ZERO, ZERO, DEFAULT_CURRENCY, version)

    n_in, n_out = _tokens(input_tokens), _tokens(output_tokens)
    n_cached = min(_tokens(cached_input_tokens), n_in)
    n_reasoning = min(_tokens(reasoning_tokens), n_out)
    k = Decimal(1000)

    if price.cached_input_per_1k is None:
        input_cost = Decimal(n_in) / k * price.input_per_1k
    else:
        input_cost = Decimal(n_in - n_cached) / k * price.input_per_1k + Decimal(n_cached) / k * price.cached_input_per_1k

    if price.reasoning_per_1k is None:
        output_cost = Decimal(n_out) / k * price.output_per_1k
    else:
        output_cost = (
            Decimal(n_out - n_reasoning) / k * price.output_per_1k + Decimal(n_reasoning) / k * price.reasoning_per_1k
        )

    input_cost, output_cost = _q(input_cost), _q(output_cost)
    return CostBreakdown(True, price.model, input_cost, output_cost, _q(input_cost + output_cost), DEFAULT_CURRENCY, version)
