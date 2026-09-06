import json
from typing import Any


_ERROR_PREFIXES = (
    "Error calling ",
    "[Tool call limit reached]",
    "[Repeated result]",
)
_ERROR_STATUSES = {"error", "failed", "rejected"}


def is_tool_error(result: Any) -> bool:
    """Return whether a tool result represents a rejected or failed call."""
    if not isinstance(result, str):
        return False
    if result.startswith(_ERROR_PREFIXES):
        return True
    try:
        payload = json.loads(result)
    except (TypeError, ValueError, json.JSONDecodeError):
        return False
    if not isinstance(payload, dict):
        return False
    if "error" in payload or payload.get("success") is False:
        return True
    if str(payload.get("status", "")).lower() in _ERROR_STATUSES:
        return True
    issues = payload.get("issue")
    return (
        payload.get("resourceType") == "OperationOutcome"
        and isinstance(issues, list)
        and any(
            isinstance(issue, dict)
            and issue.get("severity") in {"error", "fatal"}
            for issue in issues
        )
    )
