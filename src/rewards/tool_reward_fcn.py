import logging
import os
from functools import lru_cache

from src.rewards.penalty import count_tool_calls, format_penalty, length_penalty
from src.tools.tool_grade import GradeFCN, compile_grade_fcn
from src.tools.tool_parser import get_tool_parser
from src.utils.parser import to_JSON

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("VERL_LOGGING_LEVEL", "WARN"))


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
    tool_format: str = "qwen3",
    **kwargs,
) -> dict:
    """Compute reward for tool agent loop using function-based method."""
    extra_info = extra_info or {}
    try:
        code = extra_info.get("grade_fcn") or ""
        if not code:
            return {"score": 0.0, "success": 0.0, "penalty": 0.0}

        grade_fcn = compile_grade_fcn_cache(code)
        trajectory = get_tool_parser(tool_format).reconstruct_trajectory(solution_str)
        state = get_state(extra_info)
        if not state:
            logger.warning("⚠️ compute_tool_reward_fcn: rollout_state missing; grading without env state")
        report = grade_fcn.evaluate(trajectory, state)

        gt_calls = to_JSON(ground_truth)
        n_sol, n_fail = count_tool_calls(solution_str, tool_format)
        penalty = length_penalty(n_sol, len(gt_calls) if isinstance(gt_calls, list) else 0)
        penalty += format_penalty(n_fail)

        return {
            "score": max(0.0, report.reward - penalty),
            "success": float(report.success),
            "penalty": penalty,
        }
    except Exception as e:
        logger.warning(f"⚠️ compute_tool_reward_fcn failed: {e}")
        return {"score": 0.0, "success": 0.0, "penalty": 0.0}
