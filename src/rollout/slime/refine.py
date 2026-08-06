"""Self-refine rollout helpers for slime (``enable_refine: true``).

After every rollout step the log hook requeues the just-trained groups as "echo" copies whose
metadata embeds one sibling's sanitized attempt as a reference. When the echo is re-served, the
prompt is switched: the system prompt notes that a reference attempt is present, the reference
messages are appended as conversation history, and a final user turn asks the model to redo the
task from scratch. Correctness of the reference is never revealed. The refine rollout is then
generated, rewarded, and trained exactly like any other sample.
"""

from __future__ import annotations

import copy
import difflib
import hashlib
import logging
import os

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("LOGGING_LEVEL", "INFO"))

DEFAULT_REFINE_RATIO = 0.5
DEFAULT_MAX_REFERENCE_CHARS = 16000

REFINE_SYSTEM_NOTE = (
    "\n\nA previous attempt at the upcoming task is included as a reference. It may be fully "
    "correct, partially correct, or entirely wrong -- you are not told which. Verify it "
    "against the environment instead of trusting it."
)

REFINE_USER_INSTRUCTION = (
    "The conversation above is a previous attempt at this task, shown as a reference. It may or "
    "may not be correct, and the environment has been reset since then -- none of its actions "
    "have taken effect. Redo the task from scratch: verify the reference's steps where it "
    "matters, reuse what is right, and fix what is wrong."
)


def _truncate(text: str, max_length: int, side: str = "middle") -> str:
    """Truncate text based on max length and side, mirroring the rollout's observation trim."""
    if not text or len(text) <= max_length:
        return text
    if side == "left":
        return "(truncated)..." + text[-max_length:]
    if side == "right":
        return text[:max_length] + "...(truncated)"
    half = max_length // 2
    return text[:half] + "...(truncated)..." + text[-half:]


def _strip_reasoning(content: str) -> str:
    """Drop the reasoning block; the reference should carry actions, not deliberation."""
    return content.split("</think>")[-1].strip() if "</think>" in content else content


def sanitize_reference_messages(
    messages: list[dict],
    *,
    max_chars: int = DEFAULT_MAX_REFERENCE_CHARS,
) -> list[dict]:
    """Compress a rollout's turns for use as a reference: no reasoning, capped total size.

    Observations need no per-message trim here: the rollout already truncated them to
    ``max_tool_response_length`` before saving the messages.
    """
    sanitized = []
    remaining = max_chars
    for message in messages:
        role = message.get("role", "")
        content = message.get("content") or ""
        if role == "assistant":
            content = _strip_reasoning(content)
        content = _truncate(content, max(0, remaining))
        remaining -= len(content)
        sanitized.append({"role": role, "content": content})
        if remaining <= 0:
            break
    return sanitized


def build_refine_messages(original_messages: list[dict], reference_messages: list[dict]) -> list[dict]:
    """Switch the prompt: note the reference in the system prompt, append the previous attempt,
    and close with a user turn asking for a fresh solution."""
    messages = copy.deepcopy(list(original_messages))
    if messages and messages[0].get("role") == "system":
        messages[0]["content"] = (messages[0].get("content") or "") + REFINE_SYSTEM_NOTE
    else:
        messages.insert(0, {"role": "system", "content": REFINE_SYSTEM_NOTE.strip()})
    messages.extend(copy.deepcopy(reference_messages))
    messages.append({"role": "user", "content": REFINE_USER_INSTRUCTION})
    return messages


def group_coin(group_index, ratio: float) -> bool:
    """Deterministic per-group refine/plain coin every sibling agrees on, stable across processes."""
    if group_index is None or ratio <= 0.0:
        return False
    if ratio >= 1.0:
        return True
    digest = hashlib.md5(f"refine-{group_index}".encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64 < ratio


def _tool_call_sequence(trajectory: list[dict]) -> list[str]:
    return [
        f"{call.get('name', '')}({call.get('arguments', '')})"
        for step in trajectory
        if step["role"] == "assistant"
        for call in step.get("tools") or []
    ]


def copy_similarity(response_a: str, response_b: str, tool_parser) -> float:
    """Similarity of two rollouts' tool-call sequences; 1.0 means pass 2 copied the reference."""
    seq_a = _tool_call_sequence(tool_parser.reconstruct_trajectory(response_a))
    seq_b = _tool_call_sequence(tool_parser.reconstruct_trajectory(response_b))
    if not seq_a and not seq_b:
        return 1.0
    return difflib.SequenceMatcher(a=seq_a, b=seq_b, autojunk=False).ratio()
