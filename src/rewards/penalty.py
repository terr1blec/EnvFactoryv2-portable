"""Shared tool-call parsing and penalties for the rule and function rewards."""

import math

from src.tools.tool_parser import get_tool_parser

LENGTH_TOLERANCE = 2
LENGTH_PENALTY_PER_CALL = 0.05
FORMAT_PENALTY_PER_FAIL = 0.05
MAX_PENALTY = 0.5


def parse_tool_calls(text: str, tool_format: str) -> tuple[list, int]:
    """Parse a rollout's tool calls, returning them and the count of malformed blocks."""
    parser = get_tool_parser(tool_format)
    calls = parser.extract_tool_calls(text)
    n_fail = max(0, text.count(parser.tool_call_start_token) - len(calls))
    return calls, n_fail


def _length_penalty(
    n_solution: int, n_ground_truth: int, tolerance_ratio: float = 0.0,
    *, per_call: float = LENGTH_PENALTY_PER_CALL, maximum: float = MAX_PENALTY,
) -> float:
    """Penalize each surplus tool call beyond the ground-truth count plus max(2, ratio * count) free calls."""
    if not n_solution or not n_ground_truth:
        return 0.0
    tolerance = max(LENGTH_TOLERANCE, int(tolerance_ratio * n_ground_truth))
    return min(max(n_solution-n_ground_truth-tolerance, 0) * per_call, maximum)


def _format_penalty(
    n_fail: int, *, per_call: float = FORMAT_PENALTY_PER_FAIL, maximum: float = MAX_PENALTY,
) -> float:
    """Penalize each malformed tool call."""
    return min(n_fail * per_call, maximum)


def calculate_penalty_components(
    n_solution: int, n_ground_truth: int, n_fail: int, tolerance_ratio: float = 0.0,
    *, length_penalty_per_call: float = LENGTH_PENALTY_PER_CALL,
    length_penalty_max: float = MAX_PENALTY,
    format_penalty_per_call: float = FORMAT_PENALTY_PER_FAIL,
    format_penalty_max: float = MAX_PENALTY,
) -> tuple[float, float]:
    """Return independently scaled and capped length/format penalty magnitudes."""
    values = (tolerance_ratio, length_penalty_per_call, length_penalty_max, format_penalty_per_call, format_penalty_max)
    if any(not math.isfinite(value) or value < 0 for value in values):
        raise ValueError("Penalty scales, ceilings and tolerance ratio must be finite and nonnegative.")
    return (
        _length_penalty(n_solution, n_ground_truth, tolerance_ratio, per_call=length_penalty_per_call, maximum=length_penalty_max),
        _format_penalty(n_fail, per_call=format_penalty_per_call, maximum=format_penalty_max),
    )


def calculate_penalty(n_solution: int, n_ground_truth: int, n_fail: int, tolerance_ratio: float = 0.0) -> float:
    """Legacy scalar length and format penalty."""
    return _length_penalty(n_solution, n_ground_truth, tolerance_ratio) + _format_penalty(n_fail)
