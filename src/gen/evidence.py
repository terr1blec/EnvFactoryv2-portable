"""Shared execution evidence helpers for QueryGen and GradeGen."""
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
