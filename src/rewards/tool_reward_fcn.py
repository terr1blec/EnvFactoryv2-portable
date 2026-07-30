import logging
import os
from functools import lru_cache

from src.rewards.penalty import calculate_penalty, parse_tool_calls
from src.rewards.tool_reward_rule import compute_tool_reward_rule
from src.tools.tool_grade import GradeFCN, compile_grade_fcn
from src.tools.tool_parser import get_tool_parser
from src.utils.parser import to_JSON

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("VERL_LOGGING_LEVEL", "WARN"))


SCORE_FLOOR = -0.3


def _reward(score=0.0, success=0.0, penalty=0.0, graded=0.0, success_bonus=0.0) -> dict:
    return {
        "score": max(SCORE_FLOOR, score + success_bonus * success),
        "success": success,
        "penalty": penalty,
        "graded": graded,
    }


@lru_cache(maxsize=256)
def compile_grade_fcn_cache(code: str) -> GradeFCN:
    """Compile and cache a raw grade function."""
    return compile_grade_fcn(code)


def get_state(extra_info: dict) -> dict:
    """Return rollout final state."""
    state = to_JSON(extra_info.get("rollout_state", {}))
    if not isinstance(state, dict):
        return {}
    return {env: to_JSON(cfg) for env, cfg in state.items()}


def compute_tool_reward_fcn(
    data_source,
    solution_str,
    ground_truth,
    extra_info=None,
    trace_weight: float = 0.5,
    state_weight: float = 0.5,
    success_bonus: float = 0.0,
    tool_format: str = "qwen3",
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
        grade_fcn = compile_grade_fcn_cache(code)
        trajectory = get_tool_parser(tool_format).reconstruct_trajectory(solution_str)
        state = get_state(extra_info)
        if not state:
            logger.warning("⚠️ compute_tool_reward_fcn: rollout_state missing; grading without env state")
        report = grade_fcn.evaluate(trajectory, state)

        gt_calls = to_JSON(ground_truth)
        sol_calls, n_fail = parse_tool_calls(solution_str, tool_format)
        penalty = calculate_penalty(
            len(sol_calls), len(gt_calls) if isinstance(gt_calls, list) else 0, n_fail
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
