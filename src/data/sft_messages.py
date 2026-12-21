"""Message and tool-result checks shared by SFT export and validation."""

import json


def reasoning_and_content(step: dict) -> tuple[str, str]:
    """Only use saved reasoning or a genuine nonempty leading think block."""
    content = step.get("content") if isinstance(step.get("content"), str) else ""
    reasoning = step.get("reasoning_content")
    if content.lstrip().startswith("<think>") and "</think>" in content:
        think, _, rest = content.lstrip()[len("<think>"):].partition("</think>")
        if not isinstance(reasoning, str) or not reasoning.strip():
            reasoning = think
        content = rest.lstrip()
    return reasoning.strip() if isinstance(reasoning, str) else "", content


def has_supervised_final_reply(trajectory: list) -> bool:
    if not trajectory:
        return False
    final = trajectory[-1]
    raw_content = final.get("content")
    # A truncated leading think block is not visible final-answer content.
    if (isinstance(raw_content, str) and raw_content.lstrip().startswith("<think>")
            and "</think>" not in raw_content):
        return False
    _, content = reasoning_and_content(final)
    return (final.get("role") == "assistant" and final.get("loss") is not False
            and bool(content.strip()))


def failed_tool_result(result) -> bool:
    """Inspect execution envelopes, never nested business records or keywords."""
    prefixes = ("Error calling ", "Unknown function", "Invalid JSON", "Error:", "ERROR:")
    if isinstance(result, str):
        if result.lstrip().startswith(prefixes):
            return True
        try:
            result = json.loads(result)
        except ValueError:
            return False
    if isinstance(result, str):
        return result.lstrip().startswith(prefixes)
    if not isinstance(result, dict):
        return False
    if result.get("success") is False or result.get("error") or result.get("error_code"):
        return True
    envelope = result.keys() <= {"status", "ok", "success", "message", "detail", "error", "error_code"}
    # Bare ok/status flags are ambiguous. An execution envelope also explains the failure.
    if envelope and (result.get("message") or result.get("detail")) and (
        result.get("ok") is False or str(result.get("status", "")).strip().lower() in {"error", "failed", "failure"}
    ):
        return True
    # Swift wraps non-JSON execution text in a single result field.
    return result.keys() == {"result"} and failed_tool_result(result["result"])
