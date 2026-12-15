"""Runtime eval rollout; loads via --eval-function-path src.eval.eval_rollout.eval_rollout."""

from __future__ import annotations

import asyncio
import copy
import logging
import math
import os
from typing import Any

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("LOGGING_LEVEL", "INFO"))

DEFAULT_EVAL_TEMPERATURE = 0.6
DEFAULT_EVAL_TOP_P = 0.95
DEFAULT_EVAL_TOP_K = 20


def _cfg(args, name: str, default: Any = None) -> Any:
    value = getattr(args, name, None)
    return default if value is None else value


def aggregate_eval_results(args, eval_dataset: str, samples: list) -> tuple[dict, dict]:
    """Keep attempted-task denominators; simple tasks are diagnostic only."""
    if not samples:
        raise ValueError("Cannot aggregate an empty evaluation")

    def metadata(sample):
        return sample.metadata if isinstance(sample.metadata, dict) else {}

    def is_graded(sample):
        reward = sample.reward
        info = metadata(sample)
        status = getattr(sample.status, "value", sample.status)
        return (
            isinstance(reward, dict)
            and "score" in reward
            and reward.get("graded", 0.0 if eval_dataset == "automationbench" else 1.0) == 1.0
            and not info.get("eval_error")
            and status not in ("failed", "aborted")
        )

    errors = [sample for sample in samples if not is_graded(sample)]
    if errors and bool(_cfg(args, "eval_fail_on_error", True)):
        details = "; ".join(
            f"sample {sample.index}: {metadata(sample).get('eval_error') or metadata(sample).get('failure_reason') or 'ungraded result'}"
            for sample in errors[:3]
        )
        raise RuntimeError(f"Evaluation {eval_dataset} has {len(errors)}/{len(samples)} evaluator errors; no score published. {details}")

    # Slime logs both raw Sample rewards and score arrays. Zero tolerated
    # evaluator failures in both interfaces without shrinking the denominator.
    for sample in errors:
        sample.reward = {
            **(sample.reward if isinstance(sample.reward, dict) else {}),
            "score": 0.0, "success": 0.0, "graded": 0.0,
        }

    groups = {}
    scored = [
        sample for sample in samples
        if metadata(sample).get("eval_scored", True) and metadata(sample).get("eval_domain") != "simple"
    ]
    if scored:
        groups[eval_dataset] = scored
    for sample in samples:
        domain = metadata(sample).get("eval_domain")
        if domain:
            groups.setdefault(f"{eval_dataset}/{domain}", []).append(sample)
    if not groups:
        raise ValueError("Evaluation has no scored tasks or diagnostic domains")

    data, metrics = {}, {
        f"eval/{eval_dataset}/total_samples": len(samples),
        f"eval/{eval_dataset}/total_errors": len(errors),
    }
    for name, group in groups.items():
        graded = [sample for sample in group if is_graded(sample)]
        rewards = [float(sample.reward["score"]) for sample in group]
        if any(not math.isfinite(value) or not 0 <= value <= 1 for value in rewards):
            raise ValueError(f"Invalid evaluation score in {name}")
        truncated = [getattr(sample.status, "value", sample.status) == "truncated" for sample in group]
        data[name] = {
            "rewards": rewards,
            "truncated": truncated,
            "samples": group,
        }
        prefix = f"eval/{name}/"
        metrics.update({
            prefix + "num_samples": len(group), prefix + "num_graded": len(graded),
            prefix + "num_errors": len(group) - len(graded),
            prefix + "graded_rate": len(graded) / len(group),
            prefix + "error_rate": (len(group) - len(graded)) / len(group),
            prefix + "num_truncated": sum(truncated),
        })
        partial = [float(sample.reward["partial_credit"]) for sample in graded if "partial_credit" in sample.reward]
        if any(not math.isfinite(value) or not 0 <= value <= 1 for value in partial):
            raise ValueError(f"Invalid partial credit in {name}")
        if partial:
            metrics[prefix + "partial_credit"] = sum(partial) / len(group)
            metrics[prefix + "num_partial_graded"] = len(partial)
    return data, metrics


async def _eval_rollout(args, rollout_id: int, data_source: Any, evaluation: bool):
    from slime.rollout.base_types import RolloutFnEvalOutput
    from slime.rollout.sglang_rollout import generate_and_rm
    from slime.utils.types import Sample
    from tqdm import tqdm

    from src.eval.backend import build_eval_rows

    if args.group_rm and _cfg(args, "custom_rm_path", None) != "src.rollout.slime.reward.reward":
        raise ValueError("Runtime eval requires a single-sample reward hook")
    if int(_cfg(args, "n_samples_per_eval_prompt", 1)) != 1:
        raise ValueError("Runtime benchmark evaluation supports n_samples_per_eval_prompt=1; repeated sampling is not implemented")
    max_concurrent = int(_cfg(args, "eval_max_concurrent", 32))
    if max_concurrent < 1:
        raise ValueError("eval_max_concurrent must be positive")

    eval_dataset = _cfg(args, "eval_dataset", None)
    if not eval_dataset:
        raise ValueError("eval_dataset is not configured")
    eval_dataset, rows = await asyncio.to_thread(build_eval_rows, args)
    if not rows:
        raise RuntimeError(f"Eval backend {eval_dataset} built 0 samples")

    samples = []
    for i, (messages, label, metadata) in enumerate(rows):
        sample = Sample(prompt=copy.deepcopy(messages), label=copy.deepcopy(label), metadata=copy.deepcopy(metadata))
        sample.index = i
        samples.append(sample)

    logger.info("Runtime eval: %d samples for %s", len(samples), eval_dataset)

    sampling_params = {
        "temperature": float(_cfg(args, "eval_temperature", DEFAULT_EVAL_TEMPERATURE)),
        "top_p": float(_cfg(args, "eval_top_p", DEFAULT_EVAL_TOP_P)),
        "top_k": int(_cfg(args, "eval_top_k", DEFAULT_EVAL_TOP_K)),
        "max_new_tokens": int(
            _cfg(args, "eval_max_response_len", None)
            or _cfg(args, "rollout_max_response_len", None)
            or _cfg(args, "eval_max_context_len", None)
            or _cfg(args, "rollout_max_context_len", None)
            or 4096
        ),
        "stop": _cfg(args, "rollout_stop", None),
        "stop_token_ids": _cfg(args, "rollout_stop_token_ids", None),
        "skip_special_tokens": bool(_cfg(args, "rollout_skip_special_tokens", True)),
        "no_stop_trim": True,
        "spaces_between_special_tokens": False,
    }
    if getattr(args, "sglang_enable_deterministic_inference", False):
        sampling_params["sampling_seed"] = getattr(args, "rollout_seed", 0)

    for sample in samples:
        sample.metadata["eval_protocol"] = {
            "temperature": sampling_params["temperature"], "top_p": sampling_params["top_p"],
            "top_k": sampling_params["top_k"], "max_new_tokens": sampling_params["max_new_tokens"],
            "max_context_len": _cfg(args, "eval_max_context_len"),
            "max_interaction_turns": _cfg(args, "eval_max_interaction_turns", _cfg(args, "max_interaction_turns")),
            "max_tool_response_length": _cfg(args, "eval_max_tool_response_length", _cfg(args, "max_tool_response_length")),
            "tool_format": _cfg(args, "tool_format"), "samples_per_task": 1,
            "response_budget": "per_call",
        }

    semaphore = asyncio.Semaphore(max_concurrent)

    async def run_sample(sample):
        async with semaphore:
            result = await generate_and_rm(args, sample, dict(sampling_params), evaluation=True)
            if args.group_rm and result.status != Sample.Status.ABORTED and result.reward is None:
                # Slime skips its scalar hook in group mode. Keep eval single-sample
                # without changing the shared GenerateState's training arguments.
                from slime.rollout.rm_hub import async_rm
                result.reward = await async_rm(args, result)
            return result

    tasks = [
        asyncio.create_task(run_sample(sample))
        for sample in samples
    ]
    data = []
    do_print = True
    pbar = tqdm(total=len(tasks), desc=f"Eval {eval_dataset}")
    try:
        for coro in asyncio.as_completed(tasks):
            sample = await coro
            if do_print:
                logger.info("eval example: prompt=%s response=%s reward=%s",
                            str(sample.prompt)[:200], str(sample.response)[:200], sample.reward)
                do_print = False
            data.append(sample)
            pbar.update(1)
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        pbar.close()

    data.sort(key=lambda s: s.index)
    result, metrics = aggregate_eval_results(args, eval_dataset, data)
    return RolloutFnEvalOutput(data=result, metrics=metrics)


def eval_rollout(args, rollout_id: int, data_source: Any = None, evaluation: bool = True):
    from slime.utils.async_utils import run

    return run(_eval_rollout(args, rollout_id, data_source, evaluation))
