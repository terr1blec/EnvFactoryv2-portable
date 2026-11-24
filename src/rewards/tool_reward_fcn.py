import logging
import json
import os
import subprocess
import sys
import threading
from copy import deepcopy
from functools import lru_cache
from pathlib import Path

from src.rewards.grade_runtime import GRADE_TIMEOUT, GradeFCN, compile_grade_fcn, enforceable_timeout
from src.rewards.penalty import calculate_penalty, parse_tool_calls
from src.rewards.tool_reward_rule import compute_tool_reward_rule
from src.tools.tool_parser import get_tool_parser
from src.utils.parser import to_JSON

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("VERL_LOGGING_LEVEL", "WARN"))


def _reward(score=0.0, success=0.0, penalty=0.0, graded=0.0, success_bonus=0.0, grader_error=0.0) -> dict:
    return {
        "score": max(0.0, score + success_bonus * success),
        "success": success,
        "penalty": penalty,
        "graded": graded,
        "grader_error": grader_error,
    }


@lru_cache(maxsize=256)
def compile_grade_fcn_cache(code: str, timeout: float | None = None) -> GradeFCN:
    """Compile and cache a raw grade function."""
    return compile_grade_fcn(code, execution_timeout=timeout)


def _grade_timeout() -> float | None:
    """Use the in-process deadline only where POSIX signals are supported."""
    return enforceable_timeout(GRADE_TIMEOUT)


def _grade_in_worker(payload: dict) -> dict:
    """Run threaded training rewards on a killable Python main thread."""
    result = subprocess.run(
        [sys.executable, "-m", "src.rewards.grade_worker"],
        # stderr is inherited so the child's grader failures reach the worker log.
        input=json.dumps(payload), text=True, stdout=subprocess.PIPE, timeout=GRADE_TIMEOUT, check=True,
        cwd=Path(__file__).resolve().parents[2],
        # One hash seed for every grading, so set-order-dependent graders score identical rollouts alike.
        env={"PYTHONHASHSEED": "0", **os.environ},
    )
    return json.loads(result.stdout)


def get_state(extra_info: dict, key: str = "rollout_state") -> dict:
    """Load one environment-state mapping from reward metadata."""
    state = to_JSON(extra_info.get(key, {}))
    if not isinstance(state, dict):
        return {}
    return {env: to_JSON(cfg) for env, cfg in state.items()}


def get_grade_states(extra_info: dict) -> tuple[dict, dict]:
    """Return initial state and a full final state from sparse rollout output."""
    initial_state = get_state(extra_info, "initial_state")
    final_state = deepcopy(initial_state)
    final_state.update(get_state(extra_info))
    return initial_state, final_state


def compute_tool_reward_fcn(
    data_source,
    solution_str,
    ground_truth,
    extra_info=None,
    trace_weight: float = 0.5,
    state_weight: float = 0.5,
    success_bonus: float = 0.0,
    tool_format: str = "qwen3",
    length_tolerance_ratio: float = 0.0,
    apply_penalty: bool = True,
    **kwargs,
) -> dict:
    """Compute reward for tool agent loop using function-based method."""
    extra_info = extra_info or {}
    code = extra_info.get("grade_fcn") or ""
    if not code:
        rule = compute_tool_reward_rule(
            data_source,
            solution_str,
            ground_truth,
            extra_info,
            trace_weight=trace_weight,
            state_weight=state_weight,
            tool_format=tool_format,
            length_tolerance_ratio=length_tolerance_ratio,
            apply_penalty=apply_penalty,
            **kwargs,
        )
        return _reward(
            score=rule["score"],
            success=float(rule["trace_score"] == 1.0 and rule["state_score"] == 1.0),
            penalty=rule["penalty"],
            graded=0.0,
            success_bonus=success_bonus,
        )

    try:
        if threading.current_thread() is not threading.main_thread():
            # asyncio.to_thread cannot use SIGALRM, and cancelling an executor
            # future leaves its Python code running. A spawned interpreter has
            # a hard wall deadline; subprocess.run kills and reaps it on expiry.
            return _grade_in_worker({
                "data_source": data_source, "solution_str": solution_str,
                "ground_truth": ground_truth,
                # The graded path reads only these fields, not the rollout transcript.
                "extra_info": {key: extra_info[key] for key in ("grade_fcn", "initial_state", "rollout_state", "executed_trajectory")
                               if key in extra_info},
                "trace_weight": trace_weight, "state_weight": state_weight,
                "success_bonus": success_bonus, "tool_format": tool_format,
                "length_tolerance_ratio": length_tolerance_ratio,
                "apply_penalty": apply_penalty,
                **kwargs,
            })
        grade_fcn = compile_grade_fcn_cache(code, _grade_timeout())
        if "executed_trajectory" in extra_info:
            trajectory = extra_info["executed_trajectory"]
            if not isinstance(trajectory, list):
                raise ValueError("executed_trajectory must be the host-recorded tool trajectory")
        else:
            # Legacy offline callers have no rollout host; Slime requires the
            # authoritative field before invoking this shared reward function.
            trajectory = get_tool_parser(tool_format).reconstruct_trajectory(solution_str)
        initial_state, final_state = get_grade_states(extra_info)
        if not get_state(extra_info):
            logger.warning(
                "⚠️ compute_tool_reward_fcn: rollout_state missing; "
                "using initial_state as final_state"
            )
        report = grade_fcn.evaluate(trajectory, initial_state, final_state)
        if report.error:
            # Keep crashes distinguishable from timeouts. graded=0 marks an
            # invalid result that the Slime adapter excludes from learning.
            logger.warning(f"⚠️ compute_tool_reward_fcn: grade function failed: {report.error}")
            return _reward(grader_error=0.0 if report.timed_out else 1.0)

        penalty = 0.0
        if apply_penalty:
            gt_calls = to_JSON(ground_truth)
            sol_calls, n_fail = parse_tool_calls(solution_str, tool_format)
            penalty = calculate_penalty(
                len(sol_calls), len(gt_calls) if isinstance(gt_calls, list) else 0, n_fail, length_tolerance_ratio
            )

        return _reward(
            score=report.reward - penalty,
            success=float(report.success),
            penalty=penalty,
            graded=1.0,
            success_bonus=success_bonus,
        )
    except Exception as e:
        logger.warning(f"⚠️ compute_tool_reward_fcn failed: {e}")
        return _reward()
