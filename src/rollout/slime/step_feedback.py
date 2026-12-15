"""Evidence-only GRPO weighting. Never change the scalar reward or group filter."""
from __future__ import annotations

import math

from src.rollout.slime.local_feedback import FEEDBACK_SPANS


def step_settings(args):
    mode = getattr(args, "reward_step_mode", "off")
    if mode is None:
        mode = "off"
    if mode not in ("off", "shadow", "apply"):
        raise ValueError('reward_step_mode must be "off", "shadow" or "apply".')
    if mode != "off" and getattr(args, "group_rm", False) and getattr(args, "partial_rollout", False):
        raise ValueError("Group step credit requires fresh prompts without partial rollout.")
    weight = getattr(args, "reward_step_weight", 0.25)
    if isinstance(weight, bool) or not isinstance(weight, (int, float)) or not 0 <= weight <= 1:
        raise ValueError("reward_step_weight must be finite and in [0,1].")
    share = getattr(args, "reward_step_link_share", 0.0)
    if isinstance(share, bool) or not isinstance(share, (int, float)) or not 0 <= share <= .25:
        raise ValueError("reward_step_link_share must be finite and in [0,0.25].")
    prerequisites = getattr(args, "reward_step_prerequisite_share", 0.0)
    if (isinstance(prerequisites, bool) or not isinstance(prerequisites, (int, float))
            or not 0 <= prerequisites <= .25 or share + prerequisites > .25):
        raise ValueError("reward_step_prerequisite_share must be nonnegative; combined step shares cannot exceed 0.25.")
    if prerequisites and mode != "off" and getattr(args, "max_tool_response_length", 0):
        raise ValueError("Prerequisite credit needs complete tool results (max_tool_response_length=0).")
    if mode == "apply" and (
        getattr(args, "advantage_estimator", None) != "grpo"
        or not getattr(args, "rewards_normalization", False)
        or getattr(args, "n_samples_per_prompt", 2) < 2
        or getattr(args, "normalize_advantages", False) or getattr(args, "use_opd", False)
    ):
        raise ValueError("Step credit requires group-centered GRPO (K >= 2) without whitening or OPD.")
    return mode, float(weight)


MAX_RELATIVE_L1 = .02
# Abstention by design is not a failure of the replay service. Unknown
# statuses count as failures, so new error paths cannot improve this ratio.
STEP_ABSTENTIONS = frozenset({"zero", "hard_gate", "unfinished", "readonly_effect", "flat_group"})


def step_health(statuses):
    """Use the same denominator for an offline shadow probe and learner logs."""
    total = sum(statuses.values())
    eligible = total - sum(statuses.get(s, 0) for s in STEP_ABSTENTIONS)
    failures = eligible - statuses.get("ok", 0)
    return dict(step_eligible=eligible, step_failures=failures,
                step_fallback=failures / total if total else None,
                step_fallback_eligible=failures / eligible if eligible else None)


def supported_spans(spans, result, meta, loss_mask):
    """Retain only positive, host-aligned evidence on policy tokens."""
    blocked = [span for field in FEEDBACK_SPANS.values() for span in meta.get(field, ())]
    valid = []
    for (start, end), gain, eligible in zip(spans, result["gains"], result["eligible"], strict=True):
        if not eligible or not gain or any(start < right and end > left for left, right in blocked):
            continue
        if not all(v == 1 for v in loss_mask[start:end]):
            raise ValueError("Step span touches masked tokens")
        valid.append((start, end, gain))
    return valid


def evidence_tilt(spans, response_length, action_count, weight):
    """Only increase the advantage of proven steps, never debit unscored prerequisites.

    A fixed-suffix omission audit ruled out using zero-gain writes as donors.
    Keep the original scalar objective; bound the (not mean-zero) extra actor
    term per token by weight * mass, and per trajectory by 2% * mass.
    """
    if not spans or not weight:
        return []
    if not 0 < weight <= 1 or not 0 < action_count <= response_length:
        raise ValueError("Invalid step weight or trainable token count")
    stop, total, mass, peak = 0, 0, 0., 0.
    for start, end, gain in spans:
        if (type(start) is not int or type(end) is not int or not stop <= start < end <= response_length
                or isinstance(gain, bool) or not math.isfinite(gain) or gain <= 0):
            raise ValueError("Invalid step span or gain")
        total += end - start
        mass += gain
        peak = max(peak, gain / (end - start))
        stop = end
    if mass > 1.0 + 1e-7 or total > action_count:
        raise ValueError("Step gains or trainable spans exceed budget")
    if peak < 1e-12:
        return []
    scale = min(weight * min(1., mass) / peak, MAX_RELATIVE_L1 * action_count)
    return [(start, end, scale * gain / (end - start)) for start, end, gain in spans]
