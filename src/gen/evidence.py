"""Shared execution evidence helpers for QueryGen and GradeGen."""
from __future__ import annotations

import json
from typing import List

from src.utils.diff import diff_dict
from src.utils.parser import json_object
from src.utils.tool_result import is_tool_error


def last_payload(value: object) -> object:
    """Return the final payload when a tag was emitted multiple times; a parsed JSON block beats prose mentions."""
    if not isinstance(value, list) or not value:
        return value
    return next((item for item in reversed(value) if not isinstance(item, str)), value[-1])


def render_state_diff(initial_state: dict, final_state: dict) -> str:
    """Render a deterministic per-environment structural diff."""
    blocks = []
    for env in sorted(final_state):
        changes = diff_dict(initial_state.get(env, {}), final_state[env])
        if changes:
            blocks.append(f"## {env}\n" + "\n".join(changes))
    return "\n\n".join(blocks) if blocks else "No environment state changed."


def current_time_note(current_time: str) -> str:
    """The system-prompt suffix that gives the assistant the world clock it was validated with."""
    return f"\n\nCurrent time: {current_time or 'unspecified'}"


FINAL_REPLY = "final_reply" # Event name of the attempt's closing message to the user


def decode_arguments(value):
    """A call's arguments as an object: JSON text is decoded, other text is kept under `_raw`."""
    decoded = json_object(value)
    return {"_raw": decoded} if isinstance(decoded, str) else decoded


def normalize_trajectory(trajectory: list) -> list:
    """Pair tool calls with their results and mark each `ok`; only the final reply survives of the prose."""
    if trajectory and all(
        isinstance(event, dict)
        and {"call_id", "name", "arguments", "result"} <= set(event)
        and "role" not in event
        for event in trajectory
    ):
        return [
            {
                "call_id": event["call_id"],
                "name": event["name"],
                "arguments": decode_arguments(event["arguments"]),
                "result": event["result"],
                "ok": _succeeded(event["name"], event["result"]),
            }
            for event in trajectory
        ]

    normalized = []
    pending: List[int] = []
    next_call_id = 0
    for message in trajectory or []:
        if not isinstance(message, dict):
            continue
        tools = [
            tool
            for tool in (message.get("tools") or [])
            if isinstance(tool, dict)
        ]
        if not tools:
            continue
        if message.get("role") == "assistant":
            for tool in tools:
                normalized.append(
                    {
                        "call_id": next_call_id,
                        "name": tool.get("name", ""),
                        "arguments": decode_arguments(tool.get("arguments")),
                        "result": None,
                    }
                )
                pending.append(len(normalized) - 1)
                next_call_id += 2
        elif message.get("role") == "tool":
            for tool in tools:
                name = tool.get("name", "")
                match = next(
                    (
                        index
                        for index in pending
                        if normalized[index]["name"] == name
                    ),
                    None,
                )
                if match is None:
                    normalized.append(
                        {
                            "call_id": next_call_id,
                            "name": name,
                            "arguments": None,
                            "result": tool.get("result"),
                        }
                    )
                    next_call_id += 2
                    continue
                normalized[match]["result"] = tool.get("result")
                pending.remove(match)
    last = next((message for message in reversed(trajectory or []) if isinstance(message, dict)), None)
    if last and last.get("role") == "assistant" and not last.get("tools") and str(last.get("content") or "").strip():
        normalized.append({
            "call_id": next_call_id, "name": FINAL_REPLY, "arguments": None, "result": str(last["content"]).strip(),
        })
    for event in normalized:
        event["ok"] = _succeeded(event["name"], event["result"])
    return normalized


def _succeeded(name: str, result) -> bool:
    """A tool event succeeded when it has a result the host does not classify as an error."""
    if name == FINAL_REPLY:
        return True
    if result is None:
        return False
    return not is_tool_error(result if isinstance(result, str) else json.dumps(result, default=str))


def final_reply_text(events: list, default: str = "") -> str:
    """The closing reply of a normalized trajectory, or `default` when it has none."""
    return next(
        (event.get("result") for event in reversed(events) if event.get("name") == FINAL_REPLY),
        default,
    )


