
"""Recognize a candidate's terminal failure to fit the configured native service context."""
from datetime import datetime
import os

_SINGLE_CONTROLLER = datetime.fromisoformat("2026-11-30T04:08:00+08:00")


def task_with_context_failure(start, end):
    if not start or not end or start.get("trace_id") != end.get("trace_id"):
        return None
    if datetime.fromisoformat(start["timestamp"]) < _SINGLE_CONTROLLER:
        return None
    context = os.environ.get("CLAW_CONTEXT_LIMIT", "262144")
    for reason in end.get("failure_modes", []):
        if ("Error code: 400" in reason
                and f"maximum context length is {context} tokens" in reason
                and "requested 16384 output tokens" in reason):
            return start.get("task_id")
    return None
