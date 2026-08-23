"""Decoupled GAE with shift-only advantage centering for slime PPO
(--custom-advantage-function-path).

The shield against the critic's *level* error — the one error a slime critic
reliably makes (ppo-exp4: pass-1 value_loss equaled bias^2 with per-token
variance ~0.03-0.09, i.e. the differential was learned almost perfectly while
the level sat 0.4 below returns; ppo-exp6: response length tracked
sign(values - returns) through three swings, because at lambda<1 the level
error concentrates in the terminal ~1/(1-lambda) tokens where the EOS credit
lives and a mean over thousands of tokens cannot touch it).

As of ppo-exp7 the shield is the PAIR lambda=1 + shift-only centering: at
gamma=1, lambda=1 the advantage is A_t = R - V_t, so a level error is UNIFORM
across every token and the centering below cancels it exactly — EOS included.
(exp4 ran lambda=1 uncentered and clone-collapsed on the uncancelled +0.4;
exp5/6 ran lambda=0.95 + centering and left the terminal region exposed.)
Centering: masked mean over action tokens, all-reduced across the DP-with-CP
group, subtracted. Shift ONLY — the variance-rescaling half of
--normalize-advantages is what amplified exp3's critic noise into
full-strength gradients, so it stays off.

Actor advantages still honor args.lambd, so the lambda<1 regime remains
available as a fallback (run_ppo.sh documents when). Critic regression targets
stay unbiased Monte-Carlo returns (a second GAE pass at lambda=1, identical to
the actor pass when args.lambd == 1; value-independent at gamma=1). The KL
tensors in rollout_data are not mutated in place, so rollout/kl logs the raw
KL. See docs/slime_exp.md Exp4/Exp6.
"""

import torch


def _cp_local_mask_chunks(loss_masks, total_lengths, response_lengths, cp_size, device):
    """Slice full response-space loss masks into this CP rank's zigzag chunks.

    Mirrors the mask-chunk construction of slime's --normalize-advantages branch
    (megatron_utils/loss.py) so the masked statistics align with the CP-local
    advantage slices that get_advantages_and_returns_batch returns.
    """
    if cp_size == 1:
        return list(loss_masks)

    from slime.backends.megatron_utils.cp_utils import get_logits_and_tokens_offset_with_cp

    chunks = []
    for i in range(len(loss_masks)):
        total_len, response_len = total_lengths[i], response_lengths[i]
        prompt_len = total_len - response_len
        _, _, _, token_offsets = get_logits_and_tokens_offset_with_cp(total_len, response_len)
        full_mask = loss_masks[i]
        parts = []
        for start, end in token_offsets:
            res_start, res_end = max(0, start - prompt_len), max(0, end - prompt_len)
            if res_end > res_start:
                parts.append(full_mask[res_start:res_end])
        chunks.append(
            torch.cat(parts) if parts else torch.tensor([], device=device, dtype=full_mask.dtype)
        )
    return chunks


def compute_decoupled_gae(args, rollout_data):
    import torch.distributed as dist
    from megatron.core import mpu

    from slime.utils.ppo_utils import get_advantages_and_returns_batch

    rewards = rollout_data["rewards"]
    values = rollout_data["values"]
    kl = rollout_data["kl"]
    response_lengths = rollout_data["response_lengths"]
    total_lengths = rollout_data["total_lengths"]
    loss_masks = rollout_data["loss_masks"]

    cp_rank = mpu.get_context_parallel_rank()
    token_rewards = []
    for reward, k in zip(rewards, kl, strict=False):
        r = -args.kl_coef * k
        if cp_rank == 0:
            r[-1] += reward
        token_rewards.append(r)

    with torch.no_grad():
        advantages, _ = get_advantages_and_returns_batch(
            total_lengths, response_lengths, values, token_rewards, args.gamma, args.lambd
        )
        _, returns = get_advantages_and_returns_batch(
            total_lengths, response_lengths, values, token_rewards, args.gamma, 1.0
        )

        # Shift-only centering. The collective is unconditional: a CP rank can own
        # zero response tokens for a prompt-heavy sample, and skipping the
        # all_reduce on just that rank would desync the group (same constraint as
        # slime's own normalize_advantages branch).
        device = advantages[0].device if advantages else torch.device("cuda")
        mask_chunks = _cp_local_mask_chunks(
            loss_masks,
            total_lengths,
            response_lengths,
            mpu.get_context_parallel_world_size(),
            device,
        )
        flat_adv = (
            torch.cat(advantages)
            if advantages
            else torch.zeros(0, device=device, dtype=torch.float32)
        )
        flat_mask = (
            torch.cat([m.to(device=device, dtype=torch.float32) for m in mask_chunks])
            if mask_chunks
            else torch.zeros(0, device=device, dtype=torch.float32)
        )
        assert flat_adv.size() == flat_mask.size(), (
            f"advantage/mask misalignment before centering: {flat_adv.size()} vs {flat_mask.size()}"
        )
        stats = torch.stack(
            [
                (flat_adv.float() * flat_mask).sum(),
                flat_mask.sum(),
            ]
        )
        dist.all_reduce(stats, group=mpu.get_data_parallel_group(with_context_parallel=True))
        if stats[1].item() > 0:
            mean = (stats[0] / stats[1]).to(dtype=flat_adv.dtype)
            advantages = [a - mean for a in advantages]

    rollout_data["advantages"] = advantages
    rollout_data["returns"] = returns
