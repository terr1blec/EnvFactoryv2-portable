"""slime reward hook for the tool-agent rollout.

Thin adapter around ``src.rewards.tool_reward_fcn.compute_tool_reward_fcn``: it
maps slime's ``(args, sample)`` calling convention onto the verl reward-manager
convention ``(data_source, solution_str, ground_truth, extra_info)``.

Wiring::

    --custom-rm-path src.rollout.slime.reward.reward
    --reward-key score

``compute_tool_reward_fcn`` returns a dict (``score`` / ``success`` /
``penalty`` / ``graded``); returning it whole keeps the auxiliary channels
available for logging, and ``--reward-key score`` selects the scalar that
advantage computation uses (``Sample.get_reward_value``).

The reward reads the final environment state from
``extra_info["rollout_state"]``, which ``generate.generate`` writes
into ``sample.metadata`` when it closes the env clients. Grading is done
without it (trace-only) if the rollout never touched a tool.
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any

from slime.utils.types import Sample

from src.rewards.tool_reward_fcn import compute_tool_reward_fcn

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("LOGGING_LEVEL", "INFO"))

DEFAULT_DATA_SOURCE = "tool_agent"
DEFAULT_TOOL_FORMAT = "qwen3_coder"
DEFAULT_TRACE_WEIGHT = 0.5
DEFAULT_STATE_WEIGHT = 0.5
DEFAULT_SUCCESS_BONUS = 0.0

_ZERO_REWARD = {"score": 0.0, "success": 0.0, "penalty": 0.0, "graded": 0.0}


def _cfg(args, name: str, default: Any) -> Any:
    value = getattr(args, name, None)
    return default if value is None else value


def _ground_truth(sample: Sample) -> Any:
    """Extract the reference tool-call trace.

    ``--label-key reward_model`` hands over the whole ``{"style", "ground_truth"}``
    dict; ``--label-key`` pointed at a flattened column hands over the raw value.
    """
    label = sample.label
    if isinstance(label, dict):
        return label.get("ground_truth", "")
    return label if label is not None else ""


def _extra_info(sample: Sample) -> dict:
    """verl-style ``extra_info``: the dataset row's extra_info plus rollout_state."""
    metadata = sample.metadata if isinstance(sample.metadata, dict) else {}
    extra_info = dict(metadata)
    extra_info.setdefault("rollout_state", {})
    return extra_info


async def reward(args, sample: Sample, **kwargs) -> dict:
    """Grade one tool-agent rollout. Returns the full reward dict."""
    if not isinstance(sample, Sample):
        raise TypeError(f"Expected a slime Sample, got {type(sample).__name__}.")

    extra_info = _extra_info(sample)
    if not extra_info.get("rollout_state"):
        logger.warning(f"⚠️ Sample {sample.index}: no rollout_state; grading trace only.")

    reward_kwargs = {
        "tool_format": _cfg(args, "tool_format", DEFAULT_TOOL_FORMAT),
        "trace_weight": float(_cfg(args, "reward_trace_weight", DEFAULT_TRACE_WEIGHT)),
        "state_weight": float(_cfg(args, "reward_state_weight", DEFAULT_STATE_WEIGHT)),
        "success_bonus": float(_cfg(args, "reward_success_bonus", DEFAULT_SUCCESS_BONUS)),
        **kwargs,
    }

    try:
        # compute_tool_reward_fcn compiles and executes the per-sample grade
        # function: blocking CPU work. The whole rollout runs on a single event
        # loop inside the RolloutManager actor, so it has to be offloaded or it
        # stalls every other in-flight rollout.
        return await asyncio.to_thread(
            compute_tool_reward_fcn,
            _cfg(args, "reward_data_source", DEFAULT_DATA_SOURCE),
            sample.response,
            _ground_truth(sample),
            extra_info,
            **reward_kwargs,
        )
    except Exception as e:
        logger.warning(f"⚠️ Reward failed for sample {sample.index}: {e}")
        return dict(_ZERO_REWARD)


async def batched_reward(args, samples: list[Sample], **kwargs) -> list[dict]:
    """``--group-rm`` variant: grade a whole group concurrently."""
    return list(await asyncio.gather(*(reward(args, sample, **kwargs) for sample in samples)))
