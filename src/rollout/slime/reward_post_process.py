"""Reward grouping and sampling filters that exclude infrastructure failures."""

import statistics

from slime.utils.types import Sample


def check_reward_nonzero_std(args, samples: list[Sample], **kwargs):
    """Prefer informative groups without endlessly resampling a uniform policy."""
    from slime.rollout.filter_hub.base_types import DynamicFilterOutput

    rewards = [sample.get_reward_value(args) for sample in samples if not sample.remove_sample]
    keep = len(rewards) > 1 and statistics.pstdev(rewards) > 1e-6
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
