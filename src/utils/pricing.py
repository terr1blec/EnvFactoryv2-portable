"""Estimate LLM API cost in USD from token usage."""

from typing import Optional

# USD per 1M tokens: (cache_hit, cache_miss, output)
MODEL_PRICING = {
    "deepseek-v4-flash": (0.003, 0.15, 0.6),
    "deepseek-flash": (0.003, 0.15, 0.6), # The same V4 flash model under its short id
    "glm-5.3-flash": (0.03, 0.15, 0.50),
    "mimo-v2.6-flash": (0.0028, 0.14, 0.28),
    "gpt-6-luna": (0.01, 0.10, 0.50), # Standard short-context rates; excludes cache writes
    "gpt-6.1-sol": (0.10, 2.00, 10.00), # Standard short-context rates; excludes surcharges/proxy markups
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
