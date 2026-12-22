"""Reward grouping and sampling filters that exclude infrastructure failures."""

from collections import Counter
import statistics
import logging
import math
from src.rollout.slime.consumption_ledger import record_group

from slime.utils.types import Sample
from src.rollout.slime.local_feedback import FEEDBACK_SPANS, call_feedback_weights, feedback_enabled, feedback_settings
from src.rollout.slime.step_feedback import step_health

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
    skipped = [i for i, s in enumerate(samples) if not s.remove_sample
               and ((getattr(s, "metadata", None) or {}).get("step_credit") or {}).get("status") == "flat_group"]
    if not (
        args.advantage_estimator in ["grpo", "gspo", "cispo", "reinforce_plus_plus_baseline"]
        and args.rewards_normalization
    ):
        if skipped:
            raise ValueError("Flat-group step credit requires centered rewards")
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
    if any(rewards[i] != 0 for i in skipped):
        raise ValueError("A skipped flat-group replay acquired nonzero advantage")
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
    step_active_groups = 0
    step_pressure = []
    for group in groups.values():
        values = [sample.get_reward_value(args) for sample in group]
        low, high = min(values), max(values)
        spread = high - low
        spreads.append(spread)
        informative = _has_reward_variance(values)
        if informative:
            mean = statistics.fmean(values)
            supported = [s.metadata["step_credit"] for s, value in zip(group, values, strict=True)
                         if abs(value - mean) > 1e-8 and (s.metadata or {}).get("step_credit")]
            step_active_groups += any(item.get("active") for item in supported)
            step_pressure.extend(item.get("relative_l1", 0) for item in supported)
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
        for quantile in (50, 90, 95, 99):
            metrics[f"rollout/generated_tokens_p{quantile}"] = ordered[max(0, math.ceil(len(ordered) * quantile / 100) - 1)]
        passed = sum(bool((s.reward or {}).get("success")) for s in valid_samples)
        if passed and len(lengths) == len(samples):
            metrics["rollout/generated_tokens_per_success"] = sum(lengths) / passed
    gae = [s.metadata["calibrated_gae"] for s in valid_samples if (s.metadata or {}).get("calibrated_gae")]
    if gae:
        metrics["rollout/gae_active_fraction"] = statistics.fmean(g.get("active", False) for g in gae)
        metrics["rollout/gae_fallback_fraction"] = statistics.fmean("fallback_reason" in g for g in gae)
        metrics["rollout/gae_final_turn_neg_count"] = sum(g.get("final_turn_neg", False) for g in gae)
        evals = [g["rgcc_evals"] for g in gae if "rgcc_evals" in g]
        if evals:
            metrics["rollout/gae_rgcc_evals_mean"] = statistics.fmean(evals)
        for key in ("brier_loo", "brier_model", "brier_rel_gain_pct"):
            values = [g[key] for g in gae if key in g]
            if values:
                metrics[f"rollout/gae_{key}"] = statistics.fmean(values)
        times = sorted(s.metadata["calibrated_gae_prefix_seconds"] for s in valid_samples
                       if "calibrated_gae_prefix_seconds" in (s.metadata or {}))
        if times:
            metrics["rollout/gae_prefix_seconds_p95"] = times[math.ceil(.95 * len(times)) - 1]
    summaries = [(s.metadata or {}).get("step_credit") for s in valid_samples]
    summaries = [summary for summary in summaries if summary]
    if summaries:
        metrics["rollout/step_active_groups"] = step_active_groups
        metrics["rollout/step_active_group_fraction"] = step_active_groups / len(groups)
        if active:
            metrics["rollout/step_active_given_nonflat"] = step_active_groups / active
        metrics["rollout/step_relative_l1_nonflat"] = statistics.fmean(step_pressure) if step_pressure else 0
        times = sorted(s["seconds"] for s in summaries)
        metrics["rollout/step_seconds_p95"] = times[math.ceil(.95 * len(times)) - 1]
        work = [s["worker_seconds"] for s in summaries if "worker_seconds" in s]
        if work:
            metrics["rollout/step_worker_seconds_ok"] = statistics.fmean(work)
        waits = sorted(s["queue_seconds"] for s in summaries if "queue_seconds" in s)
        if waits:
            metrics["rollout/step_queue_seconds_ok_p95"] = waits[math.ceil(.95 * len(waits)) - 1]
        for key in ("active", "mass", "supported_mass", "final_gain", "read_gain", "direct_read_gain",
                    "link_gain", "prerequisite_gain", "prerequisite_writes", "seconds", "row_splits", "protected_writes"):
            metrics[f"rollout/step_{key}"] = statistics.fmean(s.get(key, 0) for s in summaries)
        statuses = Counter(s["status"] for s in summaries)
        for status in ("ok", "zero", "hard_gate", "unfinished", "flat_group", "timeout", "worker_error",
                       "no_final", "missing_trace", "call_alignment", "final_alignment", "state_mismatch",
                       "terminal_mismatch", "prefix_error", "call_budget", "snapshot_budget", "snapshot_error",
                       "opening_drift", "unaligned", "terminal_error", "invalid_update", "readonly_effect",
                       "prefix_mismatch", "unbound_grade", "evidence_mismatch"):
            metrics[f"rollout/step_status_{status}"] = statuses[status]
        metrics["rollout/step_missing"] = len(valid_samples) - len(summaries)
        metrics.update({f"rollout/{k}": v for k, v in step_health(statuses).items() if v is not None})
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
