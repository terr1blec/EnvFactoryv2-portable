import json
import logging
import math
import os

from src.rewards.penalty import format_penalty, length_penalty
from src.tools.tool_parser import get_tool_parser

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("VERL_LOGGING_LEVEL", "WARN"))


def _load_json(obj):
    """Parse a JSON string to dict/list; pass dict/list through unchanged."""
    if isinstance(obj, (dict, list)):
        return obj
    try:
        return json.loads(obj)
    except Exception as e:
        logger.debug(f"JSON load failed: {e}")
        return obj


def _extract_tool_calls(text: str, tool_format: str) -> tuple[list[dict], int]:
    """Parse the model's tool calls from response text with the matching parser.

    Returns the calls (name + parsed-dict arguments) and an approximate count of
    malformed tool-call blocks. ``tool_format`` must match ``rollout.multi_turn.format``.
    """
    parser = get_tool_parser(tool_format)
    calls = [
        {"name": tc.name, "arguments": _load_json(tc.arguments)}
        for tc in parser.extract_tool_calls(text)
    ]
    fail_count = max(0, text.count(parser.tool_call_start_token) - len(calls))
    return calls, fail_count


def _value_match(v1, v2) -> bool:
    """Equality with numeric tolerance (1 == 1.0)."""
    if v1 == v2:
        return True
    if isinstance(v1, (int, float)) and isinstance(v2, (int, float)):
        return math.isclose(v1, v2, rel_tol=1e-6)
    return False


def _tool_call_match(sol_call: dict, gt_call: dict) -> bool:
    """Whether a solution call satisfies a ground-truth call, honoring masked_arguments."""
    if sol_call.get("name") != gt_call.get("name"):
        return False
    sol_args = sol_call.get("arguments", {})
    gt_args = gt_call.get("arguments", {})
    masked = set(gt_call.get("masked_arguments", []))
    for key, gt_val in gt_args.items():
        if key in masked:
            continue
        if key not in sol_args or not _value_match(sol_args[key], gt_val):
            return False
    return True


def _trace_score(solution: list[dict], ground_truth: list[dict]) -> float:
    """1.0 iff every ground-truth call is matched by a distinct solution call, else 0.0."""
    if not solution:
        return 0.0
    if not ground_truth:
        return 1.0
    matched: set[int] = set()
    for gt_call in ground_truth:
        for idx, sol_call in enumerate(solution):
            if idx in matched:
                continue
            if _tool_call_match(sol_call, gt_call):
                matched.add(idx)
                break
        else:
            return 0.0
    return 1.0


def _state_score(solution, ground_truth, initial_state=None) -> float:
    """Fraction of ground-truth environments whose final state the solution reproduces."""
    solution = _load_json(solution)
    ground_truth = _load_json(ground_truth)
    initial_state = _load_json(initial_state)
    if not isinstance(ground_truth, dict) or not ground_truth:
        return 0.0
    if not isinstance(solution, dict):
        solution = {}
    if not isinstance(initial_state, dict):
        initial_state = {}
    solution = {env: _load_json(state) for env, state in solution.items()}
    ground_truth = {env: _load_json(state) for env, state in ground_truth.items()}
    initial_state = {env: _load_json(state) for env, state in initial_state.items()}

    # If a env is missing from rollout state, use it from initial state
    matches = sum(
        1 for env, state in ground_truth.items()
        if (solution[env] if env in solution else initial_state.get(env)) == state
    )
    return matches / len(ground_truth)


def compute_tool_reward_rule(
    data_source,
    solution_str,
    ground_truth,
    extra_info=None,
    trace_weight: float = 0.5,
    state_weight: float = 0.5,
    tool_format: str = "qwen3",
    **kwargs,
) -> dict:
    """Compute reward for tool agent loop using rule-based method."""
    extra_info = extra_info or {}
    try:
        gt_calls = _load_json(ground_truth)
        if not isinstance(gt_calls, list):
            gt_calls = []
        sol_calls, fail_count = _extract_tool_calls(solution_str, tool_format)

        rollout_state = extra_info.get("rollout_state", {})
        if not rollout_state:
            logger.warning("⚠️ The `compute_tool_reward_rule` receives empty rollout_state.")

        trace_score = _trace_score(sol_calls, gt_calls)
        state_score = _state_score(
            solution=rollout_state,
            ground_truth=extra_info.get("final_state", {}),
            initial_state=extra_info.get("initial_state", {}),
        )
        penalty = length_penalty(len(sol_calls), len(gt_calls)) + format_penalty(fail_count)

        score = max(0.0, trace_weight * trace_score + state_weight * state_score - penalty)
        return {
            "score": score,
            "trace_score": trace_score,
            "state_score": state_score,
            "penalty": penalty,
        }
    except Exception as e:
        logger.warning(f"⚠️ compute_tool_reward_rule failed: {e}")
        return {"score": 0.0, "trace_score": 0.0, "state_score": 0.0, "penalty": 0.0}
