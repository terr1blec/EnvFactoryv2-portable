"""Multi-turn tool-agent reward for slime using ToolManager."""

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
DEFAULT_SUCCESS_BONUS = 0.3

_ZERO_REWARD = {"score": 0.0, "success": 0.0, "penalty": 0.0, "graded": 0.0}


def _cfg(args, name: str, default: Any) -> Any:
    value = getattr(args, name, None)
    return default if value is None else value


def _ground_truth(sample: Sample) -> Any:
    """Extract the reference tool-call trace."""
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
