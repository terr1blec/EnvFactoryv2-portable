"""Reward grouping and sampling filters that exclude infrastructure failures."""

import statistics
import logging
import math
from src.rollout.slime.consumption_ledger import record_group

from slime.utils.types import Sample
from src.rollout.slime.local_feedback import FEEDBACK_SPANS, call_feedback_weights, feedback_enabled, feedback_settings

logger = logging.getLogger(__name__)


def _has_local_feedback(args, samples, kind):
    return feedback_enabled(args, kind) and any(
        (getattr(sample, "train_metadata", None) or {}).get(FEEDBACK_SPANS[kind])
        for sample in samples if not sample.remove_sample
    )


def _has_reward_variance(values):
    return len(values) > 1 and statistics.pstdev(values) > 1e-6


def check_reward_nonzero_std(args, samples: list[Sample], **kwargs):
    """Prefer informative groups without endlessly resampling a uniform policy."""
    from slime.rollout.filter_hub.base_types import DynamicFilterOutput

    rewards = [sample.get_reward_value(args) for sample in samples if not sample.remove_sample]
    keep = _has_reward_variance(rewards) or any(_has_local_feedback(args, samples, kind) for kind in FEEDBACK_SPANS)
    return DynamicFilterOutput(
        keep=keep, reason=None if keep else "no_valid_reward_variance",
        keep_when_insufficient=True,
    )


def post_process_rewards(args, samples: list[Sample]) -> tuple[list[float], list[float]]:
    """Center each prompt group using only valid rollouts, keeping their order."""
    raw_rewards = [sample.get_reward_value(args) for sample in samples]
    if samples and all(sample.remove_sample for sample in samples):
        raise RuntimeError("Every rollout in the training batch failed; refusing an entirely masked update.")
    rewards = [0.0 if sample.remove_sample else value for sample, value in zip(samples, raw_rewards)]
    if not (
        args.advantage_estimator in ["grpo", "gspo", "cispo", "reinforce_plus_plus_baseline"]
        and args.rewards_normalization
    ):
        record_group(args, samples, rewards)
        return raw_rewards, rewards

    groups = {}
    for index, sample in enumerate(samples):
        group = sample.group_index
        if group is None:
            group = index // args.n_samples_per_prompt
        if not sample.remove_sample:
            groups.setdefault(group, []).append(index)

    normalize_std = args.advantage_estimator in ["grpo", "gspo", "cispo"] and args.grpo_std_normalization
    for indices in groups.values():
        values = [raw_rewards[index] for index in indices]
        mean = statistics.fmean(values)
        std = statistics.stdev(values) if normalize_std and len(values) > 1 else 0.0
        scale = std + 1e-6 if normalize_std else 1.0
        for index in indices:
            rewards[index] = (raw_rewards[index] - mean) / scale
    record_group(args, samples, rewards)
    return raw_rewards, rewards


def log_reward_components(rollout_id, args, samples, rollout_extra_metrics, rollout_time):
    """Log task outcomes separately from scalar deductions and local format loss."""
    from slime.observability import logging_utils
    from slime.observability.metric_utils import compute_rollout_step

    if not samples:
        return False
    keys = ("score", "task_score", "success", "raw_score", "raw_partial", "raw_success",
            "coarse_reward", "shaped_reward", "collateral_passed", "constraints_passed",
            "subgoal_pass_rate", "delivery_passed",
            "penalty", "penalty_length", "penalty_format", "penalty_repetition", "penalty_truncation", "graded", "grader_error")
    valid_samples = [sample for sample in samples if not sample.remove_sample]
    metrics = {}
    for key in keys:
        # Keep grader health over all requests; removed outcomes are not tasks.
        outcomes = samples if key in {"graded", "grader_error"} else valid_samples
        metrics[f"rollout/{key}"] = (
            statistics.fmean(float((sample.reward or {}).get(key, 0)) for sample in outcomes)
            if outcomes else 0.0
        )
    metrics["rollout/malformed_call_count"] = statistics.fmean(
        len((getattr(sample, "train_metadata", None) or {}).get("malformed_tool_call_spans", []))
        for sample in samples
    )
    metrics["rollout/repetition_call_count"] = statistics.fmean(
        len((getattr(sample, "train_metadata", None) or {}).get("repetition_tool_call_spans", []))
        for sample in valid_samples
    ) if valid_samples else 0.0
    groups = {}
    for index, sample in enumerate(samples):
        if sample.remove_sample:
            continue
        group = sample.group_index
        if group is None:
            group = index // getattr(args, "n_samples_per_prompt", 8)
        groups.setdefault(group, []).append(sample)
    active = uniform_zero = uniform_positive = mixed_success = format_only = repetition_only = shaped_variance_gain = 0
    spreads = []
    for group in groups.values():
        values = [sample.get_reward_value(args) for sample in group]
        low, high = min(values), max(values)
        spread = high - low
        spreads.append(spread)
        informative = _has_reward_variance(values)
        active += informative
        uniform_zero += not informative and high == 0
        uniform_positive += not informative and high > 0
        format_only += not informative and _has_local_feedback(args, group, "format")
        repetition_only += not informative and _has_local_feedback(args, group, "repetition")
        coarse_vals = [float((sample.reward or {}).get("coarse_reward", sample.get_reward_value(args))) for sample in group]
        shaped_vals = [float((sample.reward or {}).get("shaped_reward", sample.get_reward_value(args))) for sample in group]
        shaped_variance_gain += (not _has_reward_variance(coarse_vals)) and _has_reward_variance(shaped_vals)
        successes = [float((sample.reward or {}).get("success", 0)) for sample in group]
        mixed_success += min(successes) != max(successes)
    metrics.update({
        "rollout/task_active_groups": active,
        "rollout/valid_groups": len(groups),
        "rollout/task_active_group_fraction": active / len(groups) if groups else 0,
        "rollout/uniform_zero_groups": uniform_zero,
        "rollout/uniform_positive_groups": uniform_positive,
        "rollout/mixed_success_groups": mixed_success,
        "rollout/format_only_groups": format_only,
        "rollout/repetition_only_groups": repetition_only,
        "rollout/shaped_variance_gain_groups": shaped_variance_gain,
        "rollout/reward_spread": statistics.fmean(spreads) if spreads else 0,
        "rollout/removed_fraction": statistics.fmean(float(getattr(s, "remove_sample", False)) for s in samples),
    })
    for reason in ("completed", "response_budget", "context_budget", "turn_budget", "step_budget", "generation_limit"):
        metrics[f"rollout/termination_{reason}"] = statistics.fmean(
            float((s.metadata or {}).get("termination_reason") == reason) for s in samples
        )
    lengths = [
        (sample.metadata or {}).get("rollout_stats", {}).get(
            "num_generated_tokens", sample.effective_response_length
        ) for sample in samples if hasattr(sample, "effective_response_length")
    ]
    if lengths:
        ordered = sorted(lengths)
        for quantile in (50, 90, 99):
            metrics[f"rollout/generated_tokens_p{quantile}"] = ordered[max(0, math.ceil(len(ordered) * quantile / 100) - 1)]
    for kind, field in FEEDBACK_SPANS.items():
        max_weight, capped = 0, 0
        settings = feedback_settings(args, kind)
        for sample in valid_samples:
            if not hasattr(sample, "effective_response_length"):
                continue
            spans = (getattr(sample, "train_metadata", None) or {}).get(field, [])
            for _, _, weight, cap_hit in call_feedback_weights(
                settings, spans, sample.response_length, sample.effective_response_length,
            ):
                capped += cap_hit
                max_weight = max(max_weight, weight)
        metrics[f"rollout/{kind}_token_weight_max"] = max_weight
        metrics[f"rollout/{kind}_capped_spans"] = capped
    stats = [s for sample in samples
             if isinstance(sample.metadata, dict) and isinstance(s := sample.metadata.get("rollout_stats"), dict)]
    for counter, name in (("num_turns", "turns"), ("num_tool_calls", "tool_calls"),
                          ("num_parse_failures", "parse_failures"),
                          ("num_content_after_tool_call", "content_after_call"),
                          ("num_hallucinated_tool_responses", "hallucinated_responses"),
                          ("num_repetition_single_calls", "repetition_single_calls"),
                          ("num_repetition_cycle_calls", "repetition_cycle_calls")):
        if stats:
            metrics[f"rollout/{name}"] = statistics.fmean(float(s.get(counter, 0)) for s in stats)
    metrics["rollout/step"] = compute_rollout_step(args, rollout_id)
    logger.info("reward components %s: %s", rollout_id, metrics)
    logging_utils.log(args, metrics, step_key="rollout/step")
    return False
