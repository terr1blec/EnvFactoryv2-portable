"""PPO GAE with action-token centering and Monte Carlo critic targets.

Center advantages without variance scaling. With gamma=lambda=1, this removes
uniform critic bias from every action token, including EOS. Context-parallel
ranks reduce masked statistics together even when a rank has no action tokens.
"""

import math

import torch

from src.rollout.slime.calibrated_gae import (
    calibrated_gae_settings, compute_turn_balance_weights, turn_balance_settings,
)
from src.rollout.slime.local_feedback import FEEDBACK_SPANS, call_feedback_weights, feedback_settings
from src.rollout.slime.step_feedback import evidence_tilt, step_settings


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


def _local_turn_tensor(spans, full, action_mask, total_length, cp_size, advantage):
    end = 0
    selected = torch.zeros_like(full, dtype=torch.bool)
    for start, stop, value in spans:
        if (type(start) is not int or type(stop) is not int or not end <= start < stop <= len(full)
                or not math.isfinite(value)):
            raise ValueError("Invalid turn span or value")
        full[start:stop] = value
        selected[start:stop] = True
        end = stop
    if torch.any(selected & (action_mask != 1)):
        raise ValueError("Turn spans must contain only generated assistant tokens.")
    local = _cp_local_mask_chunks([full], [total_length], [len(full)], cp_size, full.device)[0]
    if local.shape != advantage.shape:
        raise ValueError("Turn spans do not match the context-parallel advantage layout.")
    return local


def compute_advantages(args, rollout_data):
    """Compute task advantages, add optional bounded evidence, then apply local penalties.

    Returns/critic targets retain the task objective. The existing binary loss
    mask remains unchanged; separate response-token spans select negative policy
    advantages. Per-call normalization limits dilution by long reasoning;
    per-sample and per-token ceilings bound the format weight. Stronger negative
    task advantages are preserved, so the token ceiling only bounds format.
    """
    from megatron.core import mpu

    step_mode, step_weight = step_settings(args)
    use_step = step_mode == "apply" and step_weight > 0
    use_gae = calibrated_gae_settings(args)[0] == "apply"
    balance, cap = turn_balance_settings(args)
    if getattr(args, "normalize_advantages", False):
        raise ValueError("Local format feedback requires normalize_advantages=False; whitening could reverse its sign.")
    if getattr(args, "use_opd", False):
        raise ValueError("Local format feedback does not support OPD; its later advantage update could reverse the negative signal.")
    if args.advantage_estimator == "ppo":
        compute_decoupled_gae(args, rollout_data)
    elif args.advantage_estimator in {"grpo", "cispo"}:
        from slime.utils.ppo_utils import get_grpo_returns

        kl = rollout_data["kl"]
        rewards = torch.as_tensor(rollout_data["rewards"], device=kl[0].device, dtype=torch.float32)
        returns = get_grpo_returns(rewards, kl)
        rollout_data["returns"] = returns
        rollout_data["advantages"] = list(returns)
    else:
        raise ValueError(f"Local format feedback does not support {args.advantage_estimator!r}.")

    settings = {kind: feedback_settings(args, kind) for kind in FEEDBACK_SPANS}
    enabled = {kind: values for kind, values in settings.items() if all(values)}
    if not enabled and not use_step and not use_gae and balance == "off":
        return

    advantages = rollout_data["advantages"]
    metadata = rollout_data.get("metadata")
    if metadata is None or len(metadata) != len(advantages):
        raise ValueError("Missing per-sample format metadata; use the updated Slime BatchBuilder metadata transport.")
    cp_size = mpu.get_context_parallel_world_size()
    for index, (advantage, meta, loss_mask, response_length) in enumerate(zip(
        advantages, metadata, rollout_data["loss_masks"], rollout_data["response_lengths"], strict=True
    )):
        missing = [FEEDBACK_SPANS[kind] for kind in enabled
                   if not isinstance(meta, dict) or FEEDBACK_SPANS[kind] not in meta]
        if missing:
            if not torch.any(loss_mask):
                continue
            raise ValueError(f"Missing {missing[0]}; use the tool-agent rollout generator.")
        credit = (meta or {}).get("step_credit_spans", ()) if use_step else ()
        gae = (meta or {}).get("calibrated_gae_spans") if use_gae else None
        turns = (meta or {}).get("turn_token_spans") if balance == "sqrt" else None
        has_negative = any(meta[FEEDBACK_SPANS[kind]] for kind in enabled)
        if not credit and not has_negative and not gae and not turns:
            continue
        action_mask = loss_mask.to(device=advantage.device, dtype=advantage.dtype)
        # A bf16 reduction can round a long response below its supported span
        # count. Count binary labels exactly, even when KL tensors are bf16.
        action_count = action_mask.sum(dtype=torch.int64).item()
        if action_count == 0:
            # Infrastructure failures are excluded by BatchBuilder even if the
            # generator recorded a malformed call before the failure occurred.
            continue
        if gae:
            # GRPO is constant over the response, including observation tokens.
            base = advantage[0].float() if advantage.numel() else rewards[index]
            full = base.expand(response_length).clone()
            advantage = _local_turn_tensor(
                gae, full, action_mask, rollout_data["total_lengths"][index], cp_size, advantage,
            )
            advantages[index] = advantage
        if turns:
            weights = compute_turn_balance_weights([(s, e) for s, e in turns if e != s], cap)
            full = torch.ones(response_length, device=advantage.device, dtype=torch.float32)
            advantage = advantage * _local_turn_tensor(
                weights, full, action_mask, rollout_data["total_lengths"][index], cp_size, advantage,
            )
            advantages[index] = advantage
        if credit:
            tilt = torch.zeros(response_length, device=advantage.device, dtype=torch.float32)
            blocked = [span for field in FEEDBACK_SPANS.values() for span in meta.get(field, ())]
            for start, end, weight in evidence_tilt(credit, response_length, action_count, step_weight):
                if any(start < right and end > left for left, right in blocked):
                    raise ValueError("Step spans overlap a rejected call.")
                tilt[start:end] = weight
            if torch.any((tilt != 0) & (action_mask != 1)):
                raise ValueError("Step spans must contain only generated assistant tokens.")
            local_tilt = _cp_local_mask_chunks(
                [tilt], [rollout_data["total_lengths"][index]], [response_length], cp_size, advantage.device
            )[0]
            if local_tilt.shape != advantage.shape:
                raise ValueError("Step spans do not match the context-parallel advantage layout.")
            # Out of place: GRPO advantages initially share the returns' storage.
            advantage = advantage + advantage.abs() * local_tilt
            advantages[index] = advantage
        if not has_negative:
            continue
        weights = torch.zeros(response_length, device=advantage.device, dtype=advantage.dtype)
        for kind, settings in enabled.items():
            for start, end, weight, _ in call_feedback_weights(
                settings, meta[FEEDBACK_SPANS[kind]], response_length, action_count,
            ):
                if not torch.all(action_mask[start:end] == 1):
                    raise ValueError(f"{kind.title()} call spans must contain only generated assistant tokens.")
                # A call with multiple labels gets the stronger local weight,
                # not a sum of format and repetition penalties.
                weights[start:end].clamp_min_(weight)
        local_weights = _cp_local_mask_chunks(
            [weights], [rollout_data["total_lengths"][index]], [response_length], cp_size, advantage.device
        )[0]
        if local_weights.shape != advantage.shape:
            raise ValueError("Local call spans do not match the context-parallel advantage layout.")
        # Keep stronger negative task feedback; never reward a rejected call.
        advantages[index] = torch.where(
            local_weights > 0, torch.minimum(advantage, -local_weights), advantage
        )
