"""Replay an audited, pre-update batch once, then resume ordinary live rollout.

Set ``first_batch_replay_dir`` in the custom config and select this module's
``generate_rollout`` as the rollout function. Keep the real evaluation function
and skip only the initial evaluation whose archived result is being reused.
The archive is trusted local training data, including torch recovery objects.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import logging
import math
from collections import Counter
from pathlib import Path

from src.rollout.slime.calibrated_gae import calibrated_gae_settings, turn_balance_settings
from src.rollout.slime.step_feedback import step_settings

logger = logging.getLogger(__name__)

_FROZEN = {
    "hf_checkpoint", "ref_load", "rollout_seed", "rollout_shuffle",
    "rollout_batch_size", "n_samples_per_prompt", "global_batch_size",
    "num_steps_per_rollout", "advantage_estimator", "rewards_normalization",
    "grpo_std_normalization", "reward_key", "custom_reward_post_process_path",
    "custom_rm_path", "group_rm", "custom_generate_function_path", "rollout_temperature",
    "rollout_top_p", "rollout_top_k", "rollout_max_context_len",
    "rollout_max_prompt_len", "rollout_max_response_len", "tool_format",
    "max_interaction_turns", "max_tool_response_length", "truncate_side",
    "stop_on_malformed_tool_calls", "partial_rollout", "rollout_stop",
    "rollout_stop_token_ids", "rollout_skip_special_tokens",
    "input_key", "label_key", "metadata_key", "tool_key",
    "apply_chat_template", "apply_chat_template_kwargs",
    "dynamic_sampling_filter_path", "over_sampling_batch_size",
    "rollout_all_samples_process_path",
    "calculate_per_token_loss", "custom_advantage_function_path",
    "normalize_advantages", "gamma", "lambd", "kl_coef", "use_kl_loss",
    "kl_loss_coef", "kl_loss_type", "entropy_coef", "eps_clip", "eps_clip_high",
    "eps_clip_c", "lr", "lr_warmup_iters", "weight_decay", "clip_grad",
    "eval_dataset", "eval_backend", "eval_ratio", "eval_samples", "eval_seed",
    "eval_domains", "eval_tool_mode", "eval_temperature", "eval_top_p", "eval_top_k",
    "eval_max_context_len", "eval_max_response_len", "eval_max_interaction_turns",
    "eval_max_tool_response_length", "n_samples_per_eval_prompt",
}


def _sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _verified_archive(directory):
    root = Path(directory).resolve(strict=True)
    manifest = json.loads((root / "sha256.json").read_text())
    if not isinstance(manifest, dict):
        raise ValueError("First-batch archive must have a SHA256 mapping")
    required = {"0.pt", "0.pt.train-recovery.pt", "eval_0.pt", "original_launch.json"}
    if not required <= manifest.keys():
        raise ValueError("First-batch archive is missing required hashed files")
    journals = [name for name in manifest if name.startswith(".slime-recovery/") and name.endswith(".pt")]
    if len(journals) != 1:
        raise ValueError("First-batch archive must contain exactly one hashed recovery journal")
    for name, expected in manifest.items():
        path = (root / name).resolve(strict=True)
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError(f"Archive file escapes its directory: {name}")
        if not isinstance(expected, str) or _sha256(path) != expected:
            raise ValueError(f"First-batch archive SHA256 mismatch: {name}")
    return root, root / journals[0]


def _validate_configuration(args, launch, journal):
    expected_hash = launch.get("dataset_sha256")
    if not isinstance(expected_hash, str) or _sha256(args.prompt_data) != expected_hash:
        raise ValueError("First-batch replay requires the original dataset SHA256")
    configuration = journal["configuration"]
    frozen = _FROZEN | {
        name for name in configuration
        if name.startswith("reward_") or name.startswith("calibrated_gae_")
    }
    changed = [name for name in sorted(frozen & configuration.keys())
               if getattr(args, name, None) != configuration[name]]
    if getattr(args, "group_rm", False) and "group_rm" not in configuration:
        changed.append("group_rm")
    if step_settings(args)[0] != "off":
        # Pre-credit archives have no trusted action/evidence alignment.
        changed.extend(sorted({"reward_step_mode", "reward_step_weight",
                               "reward_step_link_share"} - configuration.keys()))
        if getattr(args, "reward_step_prerequisite_share", 0) and "reward_step_prerequisite_share" not in configuration:
            changed.append("reward_step_prerequisite_share")
    mode, _, model, _, _ = calibrated_gae_settings(args)
    if mode != "off":
        changed.extend(sorted({
            "calibrated_gae_mode", "calibrated_gae_lambda",
            "calibrated_gae_model", "calibrated_gae_reg",
            "rollout_all_samples_process_path",
        } - configuration.keys()))
        if model in ("vppo_anchor", "rgcc"):
            changed.extend(sorted({"calibrated_gae_eta", "calibrated_gae_rgcc_perms"} - configuration.keys()))
    if turn_balance_settings(args)[0] != "off":
        changed.extend(sorted({
            "calibrated_gae_turn_balance", "calibrated_gae_turn_balance_max",
        } - configuration.keys()))
    if changed:
        raise ValueError("First-batch replay configuration differs: " + ", ".join(changed))
    boundary = journal["resume_configuration"]
    if journal.get("checkpoint_step") is not None or boundary.get("ckpt_step") is not None:
        raise ValueError("First-batch replay requires a pre-update archive")
    if getattr(args, "load", None) != boundary.get("load"):
        raise ValueError("First-batch replay requires the original initialization checkpoint")
    if getattr(args, "start_rollout_id", 0) not in (None, 0):
        raise ValueError("First-batch replay must start at rollout 0")


def _validate_samples(args, samples, source):
    expected = args.rollout_batch_size * args.n_samples_per_prompt
    if len(samples) != expected:
        raise ValueError(f"First batch has {len(samples)} samples, expected {expected}")
    indices = [sample.index for sample in samples]
    if any(not isinstance(index, int) for index in indices) or indices != sorted(set(indices)):
        raise ValueError("First batch must retain unique ordered sample indices")
    groups = Counter(sample.group_index for sample in samples)
    if None in groups or len(groups) != args.rollout_batch_size or set(groups.values()) != {args.n_samples_per_prompt}:
        raise ValueError("First batch prompt groups differ from the configured batch")
    if not isinstance(source, dict) or source.get("sample_index", -1) <= max(indices):
        raise ValueError("Missing advanced source cursor for the first batch")
    if not {"sample_offset", "epoch_id", "sample_group_index", "sample_index", "metadata", "buffer", "consumers"} <= source.keys():
        raise ValueError("First-batch archive has an incomplete buffered source state")
    if source["sample_group_index"] <= max(groups):
        raise ValueError("First-batch source group cursor is behind its selected samples")


def _validate_conversion(args, samples, converted):
    """Verify deterministic normalization and the action masks before replay."""
    import torch

    hook = args.custom_reward_post_process_path
    if not hook:
        raise ValueError("First-batch replay requires an explicit reward postprocessor")
    module, name = hook.rsplit(".", 1)
    raw, rewards = getattr(importlib.import_module(module), name)(args, samples)
    for key, expected in (("raw_reward", raw), ("rewards", rewards)):
        actual = converted.get(key)
        if actual is None or len(actual) != len(expected) or any(
            not math.isclose(float(a), float(b), rel_tol=1e-6, abs_tol=1e-7)
            for a, b in zip(actual, expected, strict=True)
        ):
            raise ValueError(f"First-batch converted {key} differs")
    if converted.get("sample_indices") != [sample.index for sample in samples]:
        raise ValueError("First-batch converted sample indices differ")
    if (step_settings(args)[0] == "apply"
            or calibrated_gae_settings(args)[0] == "apply"
            or turn_balance_settings(args)[0] != "off"):
        expected = [getattr(sample, "train_metadata", None) for sample in samples]
        if not all(isinstance(meta, dict) for meta in expected) or converted.get("metadata") != expected:
            raise ValueError("First-batch converted step metadata differs")
    for key in ("tokens", "loss_masks"):
        if len(converted.get(key, [])) != len(samples):
            raise ValueError(f"First-batch converted {key} count differs")
    for index, sample in enumerate(samples):
        mask = [0] * sample.response_length if sample.remove_sample else sample.loss_mask
        if mask is None:
            mask = [1] * sample.response_length
        for key, expected in (("tokens", sample.tokens), ("loss_masks", mask)):
            if not torch.equal(torch.as_tensor(converted[key][index]), torch.as_tensor(expected)):
                raise ValueError(f"First-batch converted {key} differs at sample {sample.index}")


def generate_rollout(args, rollout_id, data_source, evaluation=False):
    """Restore the saved input cursor alongside batch zero; generate later batches."""
    if evaluation:
        raise ValueError("First-batch replay is training-only; retain the real evaluation function")
    if rollout_id != 0:
        from slime.rollout.sglang_rollout import generate_rollout as live_generate_rollout

        return live_generate_rollout(args, rollout_id, data_source, evaluation=False)
    if getattr(data_source, "_first_batch_replayed", False):
        raise RuntimeError("First training batch was already replayed by this data source")
    if not callable(getattr(data_source, "load_state_dict", None)):
        raise ValueError("First-batch replay requires a restorable data source")
    directory = getattr(args, "first_batch_replay_dir", None)
    if not directory:
        raise ValueError("Set first_batch_replay_dir to the archived first batch")
    root, journal_path = _verified_archive(directory)
    import torch
    from slime.observability.rollout_data_utils import load_debug_rollout_data
    from slime.rollout.base_types import RolloutFnTrainOutput

    journal = torch.load(journal_path, weights_only=False, map_location="cpu")
    launch = json.loads((root / "original_launch.json").read_text())
    _validate_configuration(args, launch, journal)
    samples = load_debug_rollout_data(str(root / "{rollout_id}.pt"), rollout_id=0)
    source = journal["source_state"]
    _validate_samples(args, samples, source)
    converted = torch.load(root / "0.pt.train-recovery.pt", weights_only=False, map_location="cpu")
    _validate_conversion(args, samples, converted)
    data_source.load_state_dict(source)
    data_source._first_batch_replayed = True
    logger.info("Replaying verified first batch once: %s samples; restored source cursor %s; later batches are live",
                len(samples), source["sample_index"])
    return RolloutFnTrainOutput(samples=samples)
