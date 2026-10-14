import json
import re
from typing import Any


_ERROR_PREFIXES = (
    "Error calling ",
    "[Tool call limit reached]",
    "[Repeated result]",
)
_ERROR_STATUSES = {"error", "failed", "rejected"}
# Refused at the call boundary (the caller's mistake), as opposed to an exception inside the tool
MALFORMED_CALL = re.compile(
    r"unknown tool"                                          # name not namespaced, or absent from this env
    r"|invalid arguments \("                                # arguments were not parsable JSON
    r"|\d+ validation errors? for "                         # pydantic rejected the argument shape
    r"|[\w.]+\(\) (got an unexpected keyword argument"     # wrong argument name
    r"|missing \d+ required|takes \d+ positional argument)"  # wrong argument count
)


def is_tool_crash(result: Any) -> bool:
    """An "Error calling <tool>: ..." result raised inside the tool's code, not a malformed call."""
    text = str(result)
    if not text.startswith("Error calling "):
        return False
    return not MALFORMED_CALL.match(text[len("Error calling "):].partition(": ")[2])
# A body made only of these keys is an error envelope, not a domain object (RFC 7807, Plaid, Twilio, Mambu)
_ENVELOPE_KEYS = {
    "code", "message", "type", "status", "statuscode", "title", "detail", "details", "instance",
    "more_info", "request_id", "documentation_url", "target", "errors", "error_code", "error_type",
    "error_message", "display_message", "causes", "suggested_action", "returncode", "returnstatus",
    "errorcode", "errorsource", "errorreason", "status_code", "param", "parameter", "field", "doc_url", "object", "meta", "elements", "usermessage", "additional_data",
}
_ERROR_CODE = re.compile(
    r"error|invalid|not_?found|fail|denied|forbidden|conflict|unauthori[sz]ed|exceed|missing|"
    r"required|duplicate|reject|expired|unavailable|insufficient|unsupported|bad_?request",
    re.IGNORECASE,
)


def _http_error(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 400 <= value < 600


def _error_envelope(fields: dict) -> bool:
    """A refusal body in a real API's native shape: only envelope keys and an error marker."""
    if not all(key in _ENVELOPE_KEYS or key.startswith("error") for key in fields): # errorNumber, errorMessage, ...
        return False
    code = fields.get("code")
    return bool(
        any(value for key, value in fields.items() if key.startswith("error"))
        or fields.get("object") == "error" # Stripe
        or any(_http_error(fields.get(key)) for key in ("status", "statuscode", "status_code"))
        or _http_error(code)
        or isinstance(code, str) and _ERROR_CODE.search(code)
    )


# Request-tracing ids that error envelopes carry; they do not make a payload a domain object
_TRACE_IDS = {"requestid", "traceid", "correlationid", "errorid", "spanid"}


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
    fields = {str(key).lower(): value for key, value in payload.items()}
    # `Error` (AWS, SOAP-style) as well as `error`; a SOAP `Fault` is an object, an insurance `fault` is not
    if fields.get("error") or isinstance(fields.get("fault"), dict):
        return True
    if fields.get("success") is False:
        return True
    # A domain object (it carries an id) with a failure status is a completed negative outcome, not a refusal
    status = fields.get("status")
    # camelCase ids (`transactionId`, `messageSid`) count too; lowercasing alone hides them
    domain_object = any(
        key in ("id", "sid") or key.endswith(("_id", "_sid")) and key.replace("_", "") not in _TRACE_IDS for key in fields
    ) or any(str(key).endswith(("Id", "Sid")) and str(key).lower() not in _TRACE_IDS for key in payload)
    if not domain_object and isinstance(status, str) and status.lower() in _ERROR_STATUSES:
        return True
    if _error_envelope(fields):
        return True
    # OCPI responses use a numeric status_code envelope: 1000 is success and
    # 2000+ are protocol/application errors (for example 2001 unknown object
    # or invalid parameter). Treat those responses as rejected tool calls so
    # EnvGen's controller-owned L3/L5 evidence checks can see them.
    status_code = payload.get("status_code")
    if isinstance(status_code, int) and not isinstance(status_code, bool) and status_code >= 1000:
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
