"""Shared execution evidence helpers for generation and validation."""
from __future__ import annotations

from src.utils.diff import diff_dict
from src.utils.trajectory import FINAL_REPLY, decode_arguments, final_reply_text, normalize_trajectory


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


def wire_type_conflict(value, schema):
    """Recognize declared JSON type conflicts inside records, typed maps, arrays and unions."""
    if not isinstance(schema, dict) or value is None and schema.get("nullable") is True:
        return False
    declared = schema.get("type")
    if isinstance(declared, list):
        if declared and all(wire_type_conflict(value, {"type": kind}) for kind in declared):
            return True
    elif isinstance(declared, str):
        if declared == "null":
            compatible = value is None
        elif declared == "integer":
            compatible = type(value) is int or type(value) is float and value.is_integer()
        elif declared == "number":
            compatible = type(value) in (int, float)
        elif declared in {"string", "boolean", "array", "object"}:
            compatible = isinstance(value, {"string": str, "boolean": bool, "array": list, "object": dict}[declared])
        else:
            compatible = True  # Unsupported schema vocabulary is not proof of a mismatch.
        if not compatible:
            return True
    if isinstance(value, dict):
        fields = schema.get("properties", {})
        fallback = schema.get("additionalProperties")
        if isinstance(fields, dict) and any(wire_type_conflict(item, fields.get(key, fallback))
                                            for key, item in value.items()):
            return True
    elif isinstance(value, list) and isinstance(schema.get("items"), dict):
        if any(wire_type_conflict(item, schema["items"]) for item in value):
            return True
    alternatives = schema.get("anyOf")
    return (isinstance(alternatives, list) and bool(alternatives)
            and all(wire_type_conflict(value, branch) for branch in alternatives))
