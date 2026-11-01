"""Reward grouping and sampling filters that exclude infrastructure failures."""

import statistics
import logging

from slime.utils.types import Sample

logger = logging.getLogger(__name__)


def check_reward_nonzero_std(args, samples: list[Sample], **kwargs):
    """Prefer informative groups without endlessly resampling a uniform policy."""
    from slime.rollout.filter_hub.base_types import DynamicFilterOutput

    rewards = [sample.get_reward_value(args) for sample in samples if not sample.remove_sample]
    format_feedback = (
        float(getattr(args, "reward_format_penalty_per_call", 0.05)) > 0
        and float(getattr(args, "reward_format_penalty_max", 0.1)) > 0
        and any(
            not sample.remove_sample
            and (getattr(sample, "train_metadata", None) or {}).get("malformed_tool_call_spans")
            for sample in samples
        )
    )
    keep = (len(rewards) > 1 and statistics.pstdev(rewards) > 1e-6) or format_feedback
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
    return raw_rewards, rewards


def log_reward_components(rollout_id, args, samples, rollout_extra_metrics, rollout_time):
    """Log task outcomes separately from scalar deductions and local format loss."""
    from slime.observability import logging_utils
    from slime.observability.metric_utils import compute_rollout_step

    if not samples:
        return False
    keys = ("score", "task_score", "success", "penalty", "penalty_length", "penalty_format", "graded", "grader_error")
    metrics = {
        f"rollout/{key}": statistics.fmean(float((sample.reward or {}).get(key, 0)) for sample in samples)
        for key in keys
    }
    metrics["rollout/malformed_call_count"] = statistics.fmean(
        len((getattr(sample, "train_metadata", None) or {}).get("malformed_tool_call_spans", []))
        for sample in samples
    )
    stats = [s for sample in samples
             if isinstance(sample.metadata, dict) and isinstance(s := sample.metadata.get("rollout_stats"), dict)]
    for counter, name in (("num_turns", "turns"), ("num_tool_calls", "tool_calls"),
                          ("num_parse_failures", "parse_failures"),
                          ("num_content_after_tool_call", "content_after_call"),
                          ("num_hallucinated_tool_responses", "hallucinated_responses")):
        if stats:
            metrics[f"rollout/{name}"] = statistics.fmean(float(s.get(counter, 0)) for s in stats)
    metrics["rollout/step"] = compute_rollout_step(args, rollout_id)
    logger.info("reward components %s: %s", rollout_id, metrics)
    logging_utils.log(args, metrics, step_key="rollout/step")
    return False
