"""Multi-turn tool-agent reward for slime using ToolManager."""

from __future__ import annotations

import asyncio
import inspect
import logging
import math
import os
from typing import Any

from slime.utils.types import Sample

from src.rewards.penalty import calculate_penalty_components
from src.rewards.tool_reward_fcn import compute_tool_reward_fcn, has_complete_rollout_state
from src.eval.backend import grade_eval_sample
from src.utils.parser import to_JSON
from src.rollout.slime.local_feedback import feedback_budget

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("LOGGING_LEVEL", "INFO"))

DEFAULT_DATA_SOURCE = "tool_agent"
DEFAULT_TOOL_FORMAT = "qwen3_coder"
DEFAULT_TRACE_WEIGHT = 0.5
DEFAULT_STATE_WEIGHT = 0.5
DEFAULT_SUCCESS_BONUS = 0.3
DEFAULT_LENGTH_TOLERANCE_RATIO = 0.0

_ZERO_REWARD = {"score": 0.0, "success": 0.0, "penalty": 0.0, "penalty_length": 0.0, "penalty_format": 0.0,
                "penalty_repetition": 0.0,
                "task_score": 0.0, "graded": 0.0, "grader_error": 0.0,
                "coarse_reward": 0.0, "shaped_reward": 0.0, "collateral_passed": 0.0,
                "constraints_passed": 0.0, "subgoal_pass_rate": 0.0, "delivery_passed": 0.0}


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
    """verl-style ``extra_info``: the dataset row metadata, including host rollout_state."""
    metadata = sample.metadata if isinstance(sample.metadata, dict) else {}
    return dict(metadata)


def _is_eval_sample(sample: Sample) -> bool:
    """True for samples marked by the eval rollout."""
    metadata = sample.metadata if isinstance(sample.metadata, dict) else {}
    eval_name = metadata.get("eval_name")
    return isinstance(eval_name, str) and bool(eval_name)


async def reward(args, sample: Sample, **kwargs) -> dict:
    """Grade one rollout; eval samples go to src.eval.backend."""
    if not isinstance(sample, Sample):
        raise TypeError(f"Expected a slime Sample, got {type(sample).__name__}.")

    if _is_eval_sample(sample):
        try:
            # Benchmark simulators/checkers can block; keep the rollout event loop free.
            result = await asyncio.to_thread(grade_eval_sample, args, sample)
            if inspect.isawaitable(result):
                return await result
            return result
        except Exception as e:
            logger.warning(f"⚠️ Eval reward failed for sample {sample.index}: {e}")
            sample.metadata["eval_error"] = f"{type(e).__name__}: {e}"
            return dict(_ZERO_REWARD)

    if sample.remove_sample or sample.status is Sample.Status.FAILED:
        return dict(_ZERO_REWARD)

    extra_info = _extra_info(sample)
    if extra_info.get("grade_fcn") and not isinstance(extra_info.get("executed_trajectory"), list):
        sample.remove_sample = True
        sample.metadata["reward_error"] = "Missing host-recorded executed_trajectory; refusing transcript-based grading."
        return dict(_ZERO_REWARD)
    if extra_info.get("grade_fcn") and not has_complete_rollout_state(extra_info):
        sample.remove_sample = True
        sample.metadata["reward_error"] = "Missing host-recorded rollout_state; refusing stateful grading."
        return dict(_ZERO_REWARD)

    reward_kwargs = {
        "tool_format": _cfg(args, "tool_format", DEFAULT_TOOL_FORMAT),
        "trace_weight": float(_cfg(args, "reward_trace_weight", DEFAULT_TRACE_WEIGHT)),
        "state_weight": float(_cfg(args, "reward_state_weight", DEFAULT_STATE_WEIGHT)),
        "success_bonus": float(_cfg(args, "reward_success_bonus", DEFAULT_SUCCESS_BONUS)),
        "use_shaped_reward": bool(_cfg(args, "reward_use_shaped", False)),
        **kwargs,
        # Slime applies length shaping below; format feedback is local to bad-call tokens.
        "apply_penalty": False,
    }

    try:
        result = await asyncio.to_thread(
            compute_tool_reward_fcn,
            _cfg(args, "reward_data_source", DEFAULT_DATA_SOURCE),
            sample.response,
            _ground_truth(sample),
            extra_info,
            **reward_kwargs,
        )
    except Exception as e:
        logger.warning(f"⚠️ Reward failed for sample {sample.index}: {e}")
        sample.remove_sample = True
        if isinstance(sample.metadata, dict):
            sample.metadata["reward_error"] = f"{type(e).__name__}: {e}"
        return dict(_ZERO_REWARD)

    if extra_info.get("grade_fcn") and not result.get("graded"):
        # No policy outcome exists when its grader failed. Exclude it from both
        # group baselines and token losses, while retaining the failure type.
        sample.remove_sample = True
        if result.get("grader_error"):
            sample.metadata["reward_error"] = "The generated grader crashed on this rollout; excluded from training."
        else:
            sample.metadata["reward_error"] = "The generated grader did not complete successfully."
        return {**_ZERO_REWARD, "grader_error": result.get("grader_error", 0.0)}

    ground_truth = to_JSON(_ground_truth(sample))
    stats = extra_info.get("rollout_stats") or {}
    train_metadata = getattr(sample, "train_metadata", None) or {}
    length_penalty, _ = calculate_penalty_components(
        stats.get("num_tool_calls", 0), len(ground_truth) if isinstance(ground_truth, list) else 0, 0,
        float(_cfg(args, "reward_length_tolerance_ratio", DEFAULT_LENGTH_TOLERANCE_RATIO)),
        length_penalty_per_call=float(_cfg(args, "reward_length_penalty_per_call", 0.0)),
        length_penalty_max=float(_cfg(args, "reward_length_penalty_max", 0.1)),
        format_penalty_per_call=0.0,
    )
    result.update(
        raw_score=result["score"],
        raw_success=result["success"],
        raw_partial=max(0.0, result["score"] - reward_kwargs["success_bonus"] * result["success"]),
        task_score=result["score"], penalty=length_penalty,
        penalty_length=length_penalty,
        penalty_format=feedback_budget(args, "format", len(train_metadata.get("malformed_tool_call_spans", []))),
        penalty_repetition=feedback_budget(args, "repetition", len(train_metadata.get("repetition_tool_call_spans", []))),
        penalty_truncation=0.0,
        score=max(0.0, result["score"] - length_penalty),
    )

    if sample.status is Sample.Status.TRUNCATED:
        # Only known policy budgets retain credit from host-executed state.
        # An unfinished trajectory receives no completion bonus, even if its
        # state grader reports success before the final answer is delivered.
        budgets = {"response_budget", "context_budget", "turn_budget", "step_budget"}
        preserve = bool(_cfg(args, "reward_preserve_truncated_partial", False))
        if preserve and extra_info.get("termination_reason") in budgets:
            cost = float(_cfg(args, "reward_truncation_penalty", 0.0))
            if not math.isfinite(cost) or cost < 0:
                raise ValueError("Truncation penalty must be finite and nonnegative.")
            result.update(
                score=max(0.0, result["raw_partial"] - length_penalty - cost),
                task_score=result["raw_partial"], success=0.0,
                penalty=length_penalty + cost, penalty_truncation=cost,
            )
        else:
            result.update(score=0.0, task_score=0.0, success=0.0)
    result['score_breakdown'] = {
        'grade_reward': result['raw_partial'], 'strict_success': bool(result['raw_success']),
        'shaped_reward': float(result.get('shaped_reward', result['raw_partial'])),
        'collateral_passed': bool(result.get('collateral_passed', True)),
        'penalized_task_reward': result['score'], 'group_reward': None, 'advantage': None,
    }
    return result


async def batched_reward(args, samples: list[Sample], **kwargs) -> list[dict]:
    """``--group-rm`` variant: grade a whole group concurrently."""
    return list(await asyncio.gather(*(reward(args, sample, **kwargs) for sample in samples)))
