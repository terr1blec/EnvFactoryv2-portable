"""Finite goal vocabulary and pure, budget-neutral batch scheduling."""
from __future__ import annotations

import random
from typing import Literal

GoalKind = Literal["audit_correct", "retrieve_explain", "conditional_decision", "plan_schedule", "create_build"]
GOAL_KINDS = ("audit_correct", "retrieve_explain", "conditional_decision", "plan_schedule", "create_build")
DEFAULT_GOAL_WEIGHTS = dict.fromkeys(GOAL_KINDS, 20)


def validate_goal_weights(weights: dict[str, int]) -> None:
    if not isinstance(weights, dict) or set(weights) != set(GOAL_KINDS):
        raise ValueError(f"goal_weights must name exactly {GOAL_KINDS}.")
    if any(type(value) is not int or not 0 <= value <= 100 for value in weights.values()):
        raise ValueError("goal_weights must be nonnegative integers bounded by 100.")
    if not 1 <= sum(weights.values()) <= 100:
        raise ValueError("goal_weights must sum to 1..100.")


def allocate_goals(num_batches: int, weights: dict[str, int], seed: int | None,
                   *, enabled: bool = True) -> list[str | None]:
    """Largest-remainder quotas, seeded tie breaking and shuffle; no generation retries."""
    if type(num_batches) is not int or num_batches < 0:
        raise ValueError("num_batches must be a nonnegative integer.")
    validate_goal_weights(weights)
    if not enabled:
        return [None] * num_batches
    rng = random.Random(seed)
    order = list(GOAL_KINDS)
    rng.shuffle(order)
    total = sum(weights.values())
    counts = {kind: num_batches * weights[kind] // total for kind in order}
    remainder_order = sorted(order, key=lambda kind: num_batches * weights[kind] % total, reverse=True)
    for kind in remainder_order[:num_batches - sum(counts.values())]:
        counts[kind] += 1
    goals = [kind for kind in order for _ in range(counts[kind])]
    rng.shuffle(goals)
    return goals
