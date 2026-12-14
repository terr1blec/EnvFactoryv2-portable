from __future__ import annotations

import hashlib
import random
from copy import deepcopy
from fractions import Fraction

WRITING_VALUES = {
    "length": ("short", "medium", "detailed"),
    "form": ("casual", "ticket", "bullets", "forwarded"),
    "organization": ("goal_first", "background_first", "distributed"),
    "protection": ("explicit", "summary", "omitted"),
}
DEFAULT_WRITING_WEIGHTS = {
    "length": dict(zip(WRITING_VALUES["length"], (40, 40, 20))),
    "form": dict(zip(WRITING_VALUES["form"], (30, 25, 25, 20))),
    "organization": dict(zip(WRITING_VALUES["organization"], (40, 30, 30))),
    "protection": dict(zip(WRITING_VALUES["protection"], (35, 35, 30))),
}
ORIGINAL_WRITING_RULE = "- Weave sequential, parallel, conditional, and timed subgoals into one cohesive, conversational, first-person request in the scenario's voice — never a checklist."


def validate_writing_weights(weights: dict) -> None:
    if not isinstance(weights, dict) or set(weights) != set(WRITING_VALUES):
        raise ValueError(f"writing_weights must contain exactly {list(WRITING_VALUES)}.")
    for axis, values in WRITING_VALUES.items():
        choices = weights[axis]
        if not isinstance(choices, dict) or set(choices) != set(values):
            raise ValueError(f"writing_weights.{axis} must contain exactly {list(values)}.")
        if any(type(weight) is not int or not 0 <= weight <= 100 for weight in choices.values()):
            raise ValueError(f"writing_weights.{axis} weights must be integers in 0..100.")
        if not 1 <= sum(choices.values()) <= 100:
            raise ValueError(f"writing_weights.{axis} must sum to 1..100.")


def validate_writing_style(style: dict) -> None:
    if not isinstance(style, dict) or set(style) != set(WRITING_VALUES):
        raise ValueError("writing_style must contain all four writing axes.")
    for axis, values in WRITING_VALUES.items():
        if style[axis] not in values:
            raise ValueError(f"Unknown writing_style.{axis}: {style[axis]!r}.")


def allocate_writing(count: int, weights: dict, seed: int, *, namespace: str = "opening", enabled: bool = True) -> list[dict | None]:
    """Largest remainder per axis, independently shuffled with SHA256-derived streams."""
    validate_writing_weights(weights)
    if type(count) is not int or count < 0:
        raise ValueError("Writing schedule count must be a nonnegative integer.")
    if type(seed) is not int:
        raise ValueError("writing_seed must be an integer.")
    if type(enabled) is not bool:
        raise ValueError("writing_diversity_enabled must be boolean.")
    if not enabled:
        return [None] * count
    profiles = [{} for _ in range(count)]
    for axis, values in WRITING_VALUES.items():
        rng = random.Random(int.from_bytes(hashlib.sha256(f"writing-v1:{seed}:{namespace}:{axis}".encode()).digest(), "big"))
        total = sum(weights[axis].values())
        shares = {value: Fraction(count * weights[axis][value], total) for value in values}
        quotas = {value: int(shares[value]) for value in values}
        ties = list(values)
        rng.shuffle(ties)
        order = sorted(ties, key=lambda value: shares[value] - quotas[value], reverse=True)
        for value in order[:count - sum(quotas.values())]:
            quotas[value] += 1
        labels = [value for value in values for _ in range(quotas[value])]
        rng.shuffle(labels)
        for profile, label in zip(profiles, labels):
            profile[axis] = label
    return profiles


def opening_writing_schedules(count: int, weights: dict, seed: int, *, enabled: bool = True) -> list[dict]:
    profiles = allocate_writing(count, weights, seed, enabled=enabled)
    return [{"enabled": enabled, "seed": seed, "index": index, "count": count,
             "weights": deepcopy(weights), "policy": "opening_batches_then_lifecycle_suffix",
             "opening": profile} for index, profile in enumerate(profiles)]


def validate_writing_schedule(schedule: dict, *, enabled: bool, seed: int | None, weights: dict) -> None:
    if not isinstance(schedule, dict):
        raise ValueError("writing_schedule must be an object.")
    validate_writing_weights(schedule.get("weights"))
    if (type(schedule.get("enabled")) is not bool or schedule["enabled"] != enabled
            or type(schedule.get("seed")) is not int
            or (seed is not None and schedule["seed"] != seed)
            or type(schedule.get("index")) is not int or type(schedule.get("count")) is not int
            or not 0 <= schedule["index"] < schedule["count"]
            or schedule.get("weights") != weights):
        raise ValueError("writing_schedule must match enabled state, seed, weights and batch bounds.")
    if enabled:
        validate_writing_style(schedule.get("opening"))
    elif schedule.get("opening") is not None:
        raise ValueError("Disabled writing_schedule cannot assign a profile.")


def annotate_writing_plan(phases: list, plan: dict, schedule: dict) -> None:
    """Annotate only newly accepted plans, never loaded checkpoints."""
    suffix = allocate_writing(len(phases) - 1, schedule["weights"], schedule["seed"],
                              namespace=f"batch:{schedule['index']}:suffix", enabled=schedule["enabled"])
    profiles = [schedule["opening"], *suffix]
    for phase, raw, profile in zip(phases, plan["phases"], profiles):
        phase.writing_style = deepcopy(profile)
        raw["writing_style"] = deepcopy(profile)
    plan["writing_schedule"] = {**deepcopy(schedule), "suffix_count": len(suffix),
                                "phases": {phase.id: deepcopy(profile) for phase, profile in zip(phases, profiles)}}


def phase_writing_style(context, task=None) -> dict | None:
    """A repair's covered phase is authoritative even after its phase was committed."""
    scenario = context.current_scenario
    if scenario is None or not any(getattr(phase, "writing_style", None) is not None for phase in scenario.phases):
        return None
    if task is not None and task.covered:
        if len(task.covered) != 1:
            raise ValueError("Writing assignment requires exactly one covered phase.")
        phase = next((phase for phase in scenario.phases if phase.id == task.covered[0]), None)
        if phase is None:
            raise ValueError(f"Unknown covered writing phase {task.covered[0]!r}.")
    else:
        phase = next(iter(scenario.pending_phases), None)
    return getattr(phase, "writing_style", None)


_LENGTH_RULES = {
    "short": "Aim for 2-4 sentences.",
    "medium": "Aim for 5-8 sentences.",
    "detailed": "Aim for 9-12 sentences, without padding or invented details.",
}
_FORM_RULES = {
    "casual": "Write a natural conversational request in the user's voice.",
    "ticket": "Write a concise work ticket with a descriptive subject and practical labeled sections where useful.",
    "bullets": "Write a brief introduction followed by clear bullets for the user's needs, not a tool-call checklist.",
    "forwarded": "Use a handoff or forwarded-note form grounded only in established facts. Do not invent a received message, sender, quotation, attachment, or received fact.",
}
_ORGANIZATION_RULES = {
    "goal_first": "Lead with the desired outcome, then supply context and constraints.",
    "background_first": "Lead with relevant background, then state the desired outcome and constraints.",
    "distributed": "Distribute goals and their relevant context together through the request, keeping their relationships clear.",
}
_PROTECTION_RULES = {
    "explicit": "State relevant ordinary preservation expectations explicitly when appropriate, without adding new restrictions.",
    "summary": "Summarize ordinary business-default preservation expectations in one sentence. Never hide or generalize away a material restriction.",
    "omitted": "Omit only ordinary business-default protections, such as leaving unrelated objects alone and ordinary no-collateral expectations. Never omit a material restriction.",
}


def render_writing_rules(style: dict) -> str:
    validate_writing_style(style)
    return "\n".join([
        f"- Host writing profile: length={style['length']}; form={style['form']}; organization={style['organization']}; protection={style['protection']}.",
        "- " + _LENGTH_RULES[style["length"]] + " Length is soft; completeness always wins.",
        "- " + _FORM_RULES[style["form"]],
        "- " + _ORGANIZATION_RULES[style["organization"]],
        "- " + _PROTECTION_RULES[style["protection"]],
        "- Preserve all required information and genuine user decisions. Keep every user-only restriction explicit, including irreversible no-touch or history requirements and non-obvious exclusions. Do not create graded hidden conditions. A public rule may remain implied only when discoverable from public sources; never hide material restrictions through summary or omission.",
        "- Keep sequential, parallel, conditional, and timed subgoals cohesive in the scenario's voice. Do not leak tools, internal labels, checks, or reference steps into the user request. Do not invent facts to satisfy a writing profile.",
    ])
