"""Multi-turn tool-agent reward post-processing for slime using ToolManager."""

from __future__ import annotations

import torch

from slime.utils.types import Sample


def post_process_rewards(args, samples: list[Sample]) -> tuple[list[float], list[float]]:
    """Drop-in replacement for slime's default `_post_process_rewards`."""
    raw_rewards = [sample.get_reward_value(args) for sample in samples]
    if not (
        args.advantage_estimator in ["grpo", "gspo", "cispo", "reinforce_plus_plus_baseline"]
        and args.rewards_normalization
    ):
        return raw_rewards, raw_rewards

    rewards = torch.tensor(raw_rewards, dtype=torch.float)
    keep = torch.tensor([0.0 if sample.remove_sample else 1.0 for sample in samples], dtype=torch.float)
    if rewards.shape[-1] == args.n_samples_per_prompt * args.rollout_batch_size:
        rewards = rewards.reshape(-1, args.n_samples_per_prompt)
        keep = keep.reshape(-1, args.n_samples_per_prompt)
    else:
        # when samples count are not equal in each group
        rewards = rewards.view(-1, rewards.shape[-1])
        keep = keep.view(-1, keep.shape[-1])

    # Masked group mean; a group with every sample removed contributes all-zero advantages.
    counts = keep.sum(dim=-1, keepdim=True)
    mean = (rewards * keep).sum(dim=-1, keepdim=True) / counts.clamp(min=1.0)
    rewards = (rewards - mean) * keep

    if args.advantage_estimator in ["grpo", "gspo", "cispo"] and args.grpo_std_normalization:
        # Unbiased std over kept samples, matching torch.std's default correction of the
        # default implementation (rewards are already centered, so E[x] = 0).
        var = (rewards * rewards).sum(dim=-1, keepdim=True) / (counts - 1.0).clamp(min=1.0)
        rewards = rewards / (var.sqrt() + 1e-6)

    return raw_rewards, rewards.flatten().tolist()
