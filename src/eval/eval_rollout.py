"""Runtime eval rollout; loads via --eval-function-path src.eval.eval_rollout.eval_rollout."""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("LOGGING_LEVEL", "INFO"))

DEFAULT_EVAL_TEMPERATURE = 0.0
DEFAULT_EVAL_TOP_P = 1.0
DEFAULT_EVAL_TOP_K = -1


def _cfg(args, name: str, default: Any = None) -> Any:
    value = getattr(args, name, None)
    return default if value is None else value


async def _eval_rollout(args, rollout_id: int, data_source: Any, evaluation: bool):
    from slime.rollout.base_types import RolloutFnEvalOutput
    from slime.rollout.sglang_rollout import generate_and_rm
    from slime.utils.types import Sample
    from tqdm import tqdm

    from src.eval.backend import build_eval_rows

    assert not args.group_rm, "Group RM is not supported for eval rollout"

    eval_dataset = _cfg(args, "eval_dataset", None)
    if not eval_dataset:
        raise ValueError("eval_dataset is not configured")
    eval_dataset, rows = build_eval_rows(args)
    if not rows:
        raise RuntimeError(f"Eval backend {eval_dataset} built 0 samples")

    samples = []
    for i, (messages, label, metadata) in enumerate(rows):
        sample = Sample(prompt=messages, label=label, metadata=metadata)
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

    tasks = [
        asyncio.create_task(generate_and_rm(args, sample, sampling_params, evaluation=True))
        for sample in samples
    ]
    data = []
    do_print = True
    pbar = tqdm(total=len(tasks), desc=f"Eval {eval_dataset}")
    for coro in asyncio.as_completed(tasks):
        sample = await coro
        if do_print:
            logger.info("eval example: prompt=%s response=%s reward=%s",
                        str(sample.prompt)[:200], str(sample.response)[:200], sample.reward)
            do_print = False
        data.append(sample)
        pbar.update(1)
    pbar.close()

    data.sort(key=lambda s: s.index)
    rewards, truncated = [], []
    for sample in data:
        reward = sample.reward
        rewards.append(float(reward.get("score", 0.0)) if isinstance(reward, dict) else float(reward or 0.0))
        truncated.append(sample.status == Sample.Status.TRUNCATED)

    return RolloutFnEvalOutput(
        data={eval_dataset: {"rewards": rewards, "truncated": truncated, "samples": data}}
    )


def eval_rollout(args, rollout_id: int, data_source: Any = None, evaluation: bool = True):
    from slime.utils.async_utils import run

    return run(_eval_rollout(args, rollout_id, data_source, evaluation))
