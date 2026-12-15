import json
import re
from typing import Any


_ERROR_PREFIXES = (
    "Error calling ",
    "[Tool call limit reached]",
    "[Repeated result]",
)
_ERROR_STATUSES = {"error", "failed", "rejected", "denied"}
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
    "reason", "action", "retry_after", "retryable", "remediation", "hint", "warnings", "warninglist",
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
    if not all(key in _ENVELOPE_KEYS or key.startswith("error")
               or key.replace("_", "") in _TRACE_IDS for key in fields): # errorNumber, requestId, ...
        return False
    code = fields.get("code")
    status = fields.get("status")
    return bool(
        any(value for key, value in fields.items() if key.startswith("error"))
        or isinstance(status, str) and status.lower() in _ERROR_STATUSES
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
    # Record fields distinguish failed domain outcomes from native call refusals.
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


MALFORMED_PREFIXES = (
    "Unknown function ",
    "Invalid JSON in arguments",
    "Error calling ",
)


def is_malformed_tool_response(result: Any) -> bool:
    """True when the tool harness rejected a tool call due to unknown name / bad JSON / harness error."""
    if isinstance(result, str):
        return result.startswith(MALFORMED_PREFIXES)
    return False


def _failed_record(fields: dict) -> bool:
    """A returned job/export can itself have failed even though the call worked."""
    # Stay conservative on ambiguous payloads. A request ID or error timestamp
    # alone is not evidence of a business object.
    if any(value and (key in {"code", "message", "detail", "fault", "retryable", "status_code"}
                      or key.startswith("error")) for key, value in fields.items()):
        return False
    has_identity = any(value and (key in {"id", "reference"} or key.endswith(("_reference", "_id")))
                       and key.replace("_", "") not in _TRACE_IDS for key, value in fields.items())
    return bool(has_identity and any(fields.get(k) for k in ("created_at", "requested_at", "started_at"))
                and any(fields.get(k) for k in ("updated_at", "ended_at", "completed_at")))


def is_error_tool_response(result: Any) -> bool:
    """True when a tool response represents a harness or runtime tool error."""
    if is_malformed_tool_response(result) or is_tool_error(result):
        return True
    parsed = result
    if isinstance(result, str):
        s = result.strip()
        if s.startswith("Error:") or s.startswith("ERROR:"):
            return True
        try:
            parsed = json.loads(s)
        except (TypeError, ValueError):
            return False
    if isinstance(parsed, dict):
        if parsed.get("ok") is False or parsed.get("success") is False:
            return True
        status = str(parsed.get("status", "")).strip().lower()
        if status in {"error", "failure"}:
            return True
        if status == "failed" and not _failed_record({str(k).lower(): v for k, v in parsed.items()}):
            return True
        err_val = parsed.get("error")
        if err_val not in (None, "", False):
            return True
        if isinstance(parsed.get("result"), str) and parsed["result"].startswith((*MALFORMED_PREFIXES, "Error:", "ERROR:")):
            return True
    return False
