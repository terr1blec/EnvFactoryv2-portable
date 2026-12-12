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


def validate_goal_schedule(schedule: dict, *, enabled: bool, weights: dict[str, int]) -> None:
    """Validate saved assignment metadata, not a reallocation of the caller's chosen goal."""
    required = {"enabled", "goal_kind", "seed", "index", "count", "weights", "policy"}
    if not isinstance(schedule, dict) or not required <= set(schedule):
        raise ValueError("goal_schedule must be an object with complete assignment metadata.")
    validate_goal_weights(schedule["weights"])
    if (type(schedule["enabled"]) is not bool or schedule["enabled"] != enabled
            or type(schedule["seed"]) is not int
            or type(schedule["index"]) is not int or type(schedule["count"]) is not int
            or not 0 <= schedule["index"] < schedule["count"]
            or schedule["weights"] != weights
            or schedule["policy"] != "opening_phase"
            or schedule["goal_kind"] not in (GOAL_KINDS if enabled else (None,))):
        raise ValueError("goal_schedule must match enabled state, goal kind, weights, batch bounds and opening_phase policy.")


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
