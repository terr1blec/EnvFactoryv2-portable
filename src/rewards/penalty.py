"""Shared tool-call penalties for the rule and function rewards."""

from src.tools.tool_parser import get_tool_parser

LENGTH_PENALTY_PER_CALL = 0.05
FORMAT_PENALTY_PER_FAIL = 0.05
MAX_PENALTY = 0.5


def count_tool_calls(text: str, tool_format: str) -> tuple[int, int]:
    """Return (valid tool calls, malformed tool-call blocks) parsed from a rollout."""
    parser = get_tool_parser(tool_format)
    n_valid = len(parser.extract_tool_calls(text))
    n_fail = max(0, text.count(parser.tool_call_start_token) - n_valid)
    return n_valid, n_fail


def length_penalty(n_solution: int, n_ground_truth: int) -> float:
    """Penalize each surplus tool call beyond the ground-truth count."""
    if not n_solution or not n_ground_truth:
        return 0.0
    return min(max(n_solution - n_ground_truth, 0) * LENGTH_PENALTY_PER_CALL, MAX_PENALTY)


def format_penalty(n_fail: int) -> float:
    """Penalize each malformed tool call."""
    return min(n_fail * FORMAT_PENALTY_PER_FAIL, MAX_PENALTY)
