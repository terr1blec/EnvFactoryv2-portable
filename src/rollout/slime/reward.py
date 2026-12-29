"""Multi-turn tool-agent reward for slime using ToolManager."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import inspect
import logging
import math
import os
import statistics
import subprocess
import time
from typing import Any
import zlib

from slime.utils.types import Sample

from src.rewards.penalty import calculate_penalty_components
from src.rewards.tool_reward_fcn import compute_tool_reward_fcn, get_grade_states, has_complete_rollout_state
from src.eval.backend import grade_eval_sample
from src.tools.discovery import PROTOCOL
from src.utils.data_root import data_root
from src.utils.parser import to_JSON
from src.rollout.slime.local_feedback import FEEDBACK_SPANS, feedback_budget
from src.rollout.slime.step_feedback import evidence_tilt, step_settings, supported_spans
from src.rollout.slime.calibrated_gae import (
    calibrated_gae_settings, credit_extra_settings,
)

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("LOGGING_LEVEL", "INFO"))

DEFAULT_DATA_SOURCE = "tool_agent"
DEFAULT_TOOL_FORMAT = "qwen3_coder"
DEFAULT_TRACE_WEIGHT = 0.5
DEFAULT_STATE_WEIGHT = 0.5
DEFAULT_SUCCESS_BONUS = 0.0
DEFAULT_LENGTH_TOLERANCE_RATIO = 0.0
_STEP_WORKERS = ThreadPoolExecutor(max_workers=4, thread_name_prefix="step-credit")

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


@lru_cache(maxsize=None)
def _prefix_workers(count):
    from src.rewards.prefix_features import PrefixWorkerPool

    return ThreadPoolExecutor(count, thread_name_prefix="turn-prefix"), PrefixWorkerPool(count)


async def _attach_prefix(sample, trace, info, args, workers):
    from src.rewards.grade_runtime import GRADE_TIMEOUT

    started = time.monotonic()
    deadline = started + GRADE_TIMEOUT

    def run():
        initial, final = get_grade_states(info)
        payload = dict(
            code=info["grade_fcn"], initial=initial,
            final=final if sample.status is Sample.Status.COMPLETED else None,
            trajectory=info["executed_trajectory"], updates=trace.updates,
            turn_call_counts=trace.turn_call_counts, max_turns=_cfg(args, "max_interaction_turns", 16),
        )
        return pool.run(payload, deadline=deadline)

    try:
        if trace is None or trace.error:
            result = {"status": trace.error if trace else "missing_trace"}
        else:
            executor, pool = _prefix_workers(workers)
            pending = asyncio.get_running_loop().run_in_executor(executor, run)
            result = await asyncio.wait_for(pending, timeout=deadline - time.monotonic())
    except (asyncio.TimeoutError, subprocess.TimeoutExpired):
        result = {"status": "timeout"}
    except Exception as exc:
        logger.warning("Turn prefixes skipped for sample %s: %s", sample.index, type(exc).__name__)
        result = {"status": "worker_error"}
    sample.metadata["_prefix_features"] = result
    sample.metadata["calibrated_gae_prefix_seconds"] = time.monotonic() - started


def _stash_rgcc_payload(sample, trace, info, outcome, args):
    """Defer expensive RGCC replay until after Slime fixes rollout group selection."""
    _, perms, _ = credit_extra_settings(args)
    if trace is None or trace.error:
        sample.metadata["_rgcc_credit"] = {"status": trace.error if trace else "missing_trace"}
        return
    try:
        initial, _ = get_grade_states(info)
        task = info.get("task_id", info.get("prompt_id", getattr(sample, "group_index", None)))
        attempt = info.get("attempt_idx")
        if attempt is None:
            attempt = (sample.index or 0) % _cfg(args, "n_samples_per_prompt", 1)
        seed = zlib.crc32(f"{task}:{attempt}".encode()) & 0x7fffffff
        sample._rgcc_payload = dict(
            envs=info["envs"], code=info["grade_fcn"], initial=initial,
            trajectory=info["executed_trajectory"], turn_call_counts=trace.turn_call_counts,
            perms=perms, seed=seed, expected_success=float(outcome["raw_success"]),
            expected_shaped=float(outcome["shaped_reward"]), toolagent_root=str(data_root()),
        )
    except Exception as exc:
        logger.warning("RGCC payload skipped for sample %s: %s", sample.index, type(exc).__name__)
        sample.metadata["_rgcc_credit"] = {"status": "worker_error"}


async def _credit(sample, trace, info, outcome, shaped, mode, weight, *, flat=False):
    from src.rewards.grade_runtime import GRADE_TIMEOUT
    from src.rewards.step_credit import in_worker

    if sample.status is not Sample.Status.COMPLETED:
        return {"status": "unfinished"}
    if not outcome["constraints_passed"] or not outcome["collateral_passed"]:
        return {"status": "hard_gate"}
    if not outcome["shaped_reward" if shaped else "coarse_reward"]:
        return {"status": "zero"}
    if trace is None or trace.error:
        return {"status": trace.error if trace else "missing_trace"}
    if getattr(trace, "alignment_error", None):
        return {"status": trace.alignment_error}
    if info.get("expected_action_mode") == "readonly_reply" and any(trace.updates):
        return {"status": "readonly_effect"}
    if not outcome.get("grade_report_sha256"):
        return {"status": "unbound_grade"}
    if flat:
        return {"status": "flat_group"}
    initial, final = get_grade_states(info)
    rejected = [s for field in FEEDBACK_SPANS.values() for s in sample.train_metadata.get(field, ())]
    blocked = [i for i, (a, b) in enumerate(trace.spans)
               if i in trace.blocked or any(a < y and b > x for x, y in rejected)]
    payload = dict(
        code=info["grade_fcn"], initial=initial, final=final, trajectory=info["executed_trajectory"],
        updates=trace.updates, shaped=shaped, link_context=trace.link_context, blocked=blocked,
        expected={key: outcome[key] for key in ("coarse_reward", "shaped_reward", "success", "grade_report_sha256")},
    )
    submitted = time.monotonic()

    def run():
        start = time.monotonic()
        result = in_worker(payload, deadline=submitted + GRADE_TIMEOUT)
        return result, start - submitted, time.monotonic() - start

    # Cancelling the future alone cannot stop an already running subprocess.
    # Charge queueing and serialization to the same wall-clock budget.
    pending = asyncio.get_running_loop().run_in_executor(_STEP_WORKERS, run)
    result, queue_seconds, worker_seconds = await asyncio.wait_for(pending, timeout=GRADE_TIMEOUT)
    if result["status"] != "ok":
        return {"status": result["status"]}
    spans = supported_spans(trace.spans, result, sample.train_metadata, sample.loss_mask)
    action_count = sum(sample.loss_mask)
    tilt = evidence_tilt(spans, sample.response_length, action_count, weight)
    active = bool(tilt)
    summary = {k: result[k] for k in ("status", "mass", "read_gain", "direct_read_gain", "final_gain", "initial")}
    summary.update(row_splits=result.get("row_splits", 0), protected_writes=result.get("protected_writes", 0))
    summary["link_gain"] = sum(link[2] for link in result["links"])
    prerequisites = result.get("prerequisites", ())
    summary["prerequisite_gain"] = sum(amount for _, _, amount in prerequisites)
    summary["prerequisite_writes"] = len({source for source, _, _ in prerequisites})
    relative_l1 = sum((b - a) * v for a, b, v in tilt) / max(1, action_count)
    summary.update(supported_mass=sum(g for _, _, g in spans), active=active, decisions=len(spans),
                   relative_l1=relative_l1, queue_seconds=queue_seconds, worker_seconds=worker_seconds)
    if mode == "apply" and active:
        sample.train_metadata["step_credit_spans"] = spans
    return summary


async def _attach_credit(sample, *inputs, flat=False):
    started = time.monotonic()
    try:
        summary = await _credit(sample, *inputs, flat=flat)
    except (asyncio.TimeoutError, subprocess.TimeoutExpired):
        summary = {"status": "timeout"}
    except Exception as exc:
        logger.warning("Step feedback skipped for sample %s: %s", sample.index, type(exc).__name__)
        summary = {"status": "worker_error"}
    sample.metadata["step_credit"] = dict(summary, seconds=time.monotonic() - started)


async def reward(args, sample: Sample | list[Sample], **kwargs) -> dict | list[dict]:
    """Slime passes a list to the same hook under --group-rm."""
    if isinstance(sample, list) and getattr(args, "group_rm", False):
        return await batched_reward(args, sample, **kwargs)
    return await _reward(args, sample, None, **kwargs)


async def _reward(args, sample, pending, **kwargs):
    if not isinstance(sample, Sample):
        raise TypeError(f"Expected a slime Sample, got {type(sample).__name__}.")

    trace = vars(sample).pop("_step_trace", None)
    vars(sample).pop("_rgcc_payload", None)
    if isinstance(sample.metadata, dict):
        sample.metadata.pop("step_credit", None)
        sample.metadata.pop("_prefix_features", None)
        sample.metadata.pop("_rgcc_credit", None)
        sample.metadata.pop("calibrated_gae", None)
        sample.metadata.pop("calibrated_gae_prefix_seconds", None)
    if isinstance(getattr(sample, "train_metadata", None), dict):
        sample.train_metadata.pop("step_credit_spans", None)
        sample.train_metadata.pop("calibrated_gae_spans", None)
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

    direct = extra_info.get("tool_protocol", "direct") != PROTOCOL
    step_mode, step_weight = step_settings(args) if direct else ("off", 0.0)
    reward_kwargs = {
        "tool_format": _cfg(args, "tool_format", DEFAULT_TOOL_FORMAT),
        "trace_weight": float(_cfg(args, "reward_trace_weight", DEFAULT_TRACE_WEIGHT)),
        "state_weight": float(_cfg(args, "reward_state_weight", DEFAULT_STATE_WEIGHT)),
        "success_bonus": float(_cfg(args, "reward_success_bonus", DEFAULT_SUCCESS_BONUS)),
        "use_shaped_reward": bool(_cfg(args, "reward_use_shaped", False)),
        **kwargs,
        # Slime applies length shaping below; format feedback is local to bad-call tokens.
        "apply_penalty": False,
        "include_grade_digest": step_mode != "off",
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

    gae_mode, _, gae_model, _, workers = calibrated_gae_settings(args)
    if direct and gae_mode != "off" and gae_model != "rgcc" and extra_info.get("grade_fcn"):
        await _attach_prefix(sample, trace, extra_info, args, workers)
    if step_mode != "off" and extra_info.get("grade_fcn"):
        # Keep a private snapshot of the terminal grade, before scalar penalties
        # and digest removal. Never put the trace in serialized Sample metadata.
        inputs = sample, trace, extra_info, dict(result), reward_kwargs["use_shaped_reward"], step_mode, step_weight
        if pending is None:
            await _attach_credit(*inputs)
        else:
            pending.append(inputs)
    result.pop("grade_report_sha256", None)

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
    if direct and gae_mode != "off" and gae_model == "rgcc" and extra_info.get("grade_fcn"):
        _stash_rgcc_payload(sample, trace, extra_info, result, args)
    return result


def _can_defer(args, samples):
    if not getattr(args, "group_rm", False) or step_settings(args)[0] == "off":
        return False
    if any(getattr(s, "reward", None) is not None for s in samples):
        raise ValueError("Step credit cannot regrade retained group rewards without the original traces")
    return (len(samples) >= 2 and len(samples) == getattr(args, "n_samples_per_prompt", None)
            and getattr(samples[0], "group_index", None) is not None
            and all(getattr(s, "group_index", None) == samples[0].group_index and not _is_eval_sample(s)
                    for s in samples)
            and getattr(args, "advantage_estimator", None) == "grpo"
            and getattr(args, "rewards_normalization", False)
            and not getattr(args, "normalize_advantages", False) and not getattr(args, "use_opd", False)
            and getattr(args, "reward_key", None) == "score"
            and getattr(args, "custom_reward_post_process_path", None)
            == "src.rollout.slime.reward_post_process.post_process_rewards"
            and getattr(args, "custom_advantage_function_path", None)
            == "src.rollout.slime.advantage.compute_advantages")


async def batched_reward(args, samples: list[Sample], **kwargs) -> list[dict]:
    """Grade outcomes before deciding which groups need counterfactual replay."""
    if any(not isinstance(s, Sample) for s in samples):
        raise TypeError("Group reward requires a flat list of slime Samples")
    if any(getattr(s, "custom_rm_path", None) not in (None, "", getattr(args, "custom_rm_path", None))
           for s in samples):
        raise ValueError("Group reward cannot override a sample-specific reward hook")
    pending = [] if _can_defer(args, samples) else None
    results = await asyncio.gather(*(_reward(args, s, pending, **kwargs) for s in samples))
    if pending:
        # Exactly the same valid set, centering and scalar as post_process_rewards.
        # A small but nonzero advantage still deserves the ordinary prefix replay.
        values = [r["score"] for s, r in zip(samples, results, strict=True) if not s.remove_sample]
        mean = statistics.fmean(values) if values else None
        flat = bool(values) and all(value == mean for value in values)
        await asyncio.gather(*(_attach_credit(*inputs, flat=flat) for inputs in pending))
    return list(results)
