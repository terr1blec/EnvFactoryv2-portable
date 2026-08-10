"""Estimate LLM API cost in USD from token usage."""

from typing import Optional

# USD per 1M tokens: (cache_hit, cache_miss, output)
MODEL_PRICING = {
    "deepseek-v4-flash": (0.0028, 0.14, 0.28),
    "deepseek-v4-pro": (0.003625, 0.435, 0.87),
}


def estimate_cost(
    model: str, prompt_tokens: int, cache_hit_tokens: Optional[int], completion_tokens: int
) -> Optional[float]:
    """USD cost of one run; falls back to the cache-miss rate when cache stats are missing; None for unknown models."""
    for key, (hit_price, miss_price, output_price) in MODEL_PRICING.items():
        if key in (model or ""):
            hit = cache_hit_tokens or 0
            return (hit * hit_price + (prompt_tokens - hit) * miss_price + completion_tokens * output_price) / 1e6
    return None
