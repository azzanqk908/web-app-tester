"""Anthropic API pricing — used to compute the dollar cost of a job from
its recorded token usage. Prices are per-1M-tokens, in USD.

Cache pricing follows Anthropic's standard table: 1h-TTL cache writes cost
2x base input, 5min-TTL writes cost 1.25x, cache reads cost 0.1x. We use
the 1h TTL (see `engine/llm.py:CACHE_CONTROL`)."""
from __future__ import annotations


# Per-1M-token rates (input, output) in USD. Cache rates are derived.
PRICING: dict[str, dict[str, float]] = {
    "claude-opus-4-7":     {"input": 15.00, "output": 75.00},
    "claude-opus-4-6":     {"input": 15.00, "output": 75.00},
    "claude-sonnet-4-6":   {"input":  3.00, "output": 15.00},
    "claude-sonnet-4-5":   {"input":  3.00, "output": 15.00},
    "claude-haiku-4-5":    {"input":  1.00, "output":  5.00},
}

CACHE_WRITE_1H_MULT = 2.0
CACHE_READ_MULT = 0.1


def _rates(model: str) -> dict[str, float]:
    if model in PRICING:
        return PRICING[model]
    # Heuristic fallback by family — keeps us functional after a model rename.
    if "opus" in model:
        return PRICING["claude-opus-4-7"]
    if "haiku" in model:
        return PRICING["claude-haiku-4-5"]
    return PRICING["claude-sonnet-4-6"]


def compute_cost_usd(model: str, usage: dict | None) -> float | None:
    """Return USD cost for one Claude API call, or None if usage is missing.

    `usage` keys mirror Anthropic SDK: `input_tokens`,
    `cache_creation_input_tokens`, `cache_read_input_tokens`, `output_tokens`."""
    if not usage:
        return None
    rates = _rates(model)
    in_rate = rates["input"]
    out_rate = rates["output"]

    base_in   = (usage.get("input_tokens") or 0) * in_rate
    cache_wr  = (usage.get("cache_creation_input_tokens") or 0) * in_rate * CACHE_WRITE_1H_MULT
    cache_rd  = (usage.get("cache_read_input_tokens") or 0) * in_rate * CACHE_READ_MULT
    base_out  = (usage.get("output_tokens") or 0) * out_rate

    return round((base_in + cache_wr + cache_rd + base_out) / 1_000_000, 4)
