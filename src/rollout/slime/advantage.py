"""PPO GAE with action-token centering and Monte Carlo critic targets.

Center advantages without variance scaling. With gamma=lambda=1, this removes
uniform critic bias from every action token, including EOS. Context-parallel
ranks reduce masked statistics together even when a rank has no action tokens.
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

    cp_size = mpu.get_context_parallel_world_size()
    token_rewards = []
    for index, (reward, k) in enumerate(zip(rewards, kl, strict=True)):
        r = -args.kl_coef * k
        if cp_size == 1:
            r[-1] += reward
        else:
            from slime.backends.megatron_utils.cp_utils import get_logits_and_tokens_offset_with_cp

            _, _, _, offsets = get_logits_and_tokens_offset_with_cp(total_lengths[index], response_lengths[index])
            local_start = 0
            for start, end in offsets:
                # Padding can move the final real token away from CP rank zero.
                if start <= total_lengths[index] - 1 < end:
                    r[local_start + total_lengths[index] - 1 - start] += reward
                local_start += end - start
        token_rewards.append(r)

    with torch.no_grad():
        advantages, returns = get_advantages_and_returns_batch(
            total_lengths, response_lengths, values, token_rewards, args.gamma, args.lambd
        )
        if args.lambd != 1.0:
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
            cp_size,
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
