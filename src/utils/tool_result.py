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
    # OCPI responses use a numeric status_code envelope: 1000 is success and
    # 2000+ are protocol/application errors (for example 2001 unknown object
    # or invalid parameter). Treat those responses as rejected tool calls so
    # EnvGen's controller-owned L3/L5 evidence checks can see them.
    status_code = payload.get("status_code")
    if isinstance(status_code, int) and not isinstance(status_code, bool):
        return status_code >= 2000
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
