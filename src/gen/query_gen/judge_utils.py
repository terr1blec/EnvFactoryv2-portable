import json
from typing import List


JUDGE_PROMPT_VERSION = "full_trajectory_v1"
AJBENCH_JUDGE_PROMPT_VERSION = "ajbench_ds_v1"
DEFAULT_MAX_SUMMARY_ENTRIES = 30
DEFAULT_MAX_ASSISTANT_TEXT_LEN = 200
DEFAULT_MAX_TOOL_ARGUMENTS_LEN = 100


def _truncate_prefix(text: object, max_len: int) -> str:
    rendered = text if isinstance(text, str) else json.dumps(text, ensure_ascii=False)
    if len(rendered) <= max_len:
        return rendered
    return rendered[:max_len] + "..."


def _without_reasoning(value: object) -> object:
    if isinstance(value, dict):
        return {
            key: _without_reasoning(item)
            for key, item in value.items()
            if key != "reasoning_content"
        }
    if isinstance(value, list):
        return [_without_reasoning(item) for item in value]
    return value


def format_full_candidate_trajectory(trajectory: List[dict]) -> str:
    """Serialize every observable candidate step without hidden reasoning."""
    entries = []
    for index, step in enumerate(trajectory or []):
        if index == 0 and step.get("role") == "user":
            continue
        observable = _without_reasoning(step)
        entries.append(json.dumps(observable, ensure_ascii=False, sort_keys=True))
    return "\n".join(entries)


def format_candidate_trajectory(
    trajectory: List[dict],
    *,
    max_entries: int = DEFAULT_MAX_SUMMARY_ENTRIES,
    max_assistant_text_len: int = DEFAULT_MAX_ASSISTANT_TEXT_LEN,
    max_tool_arguments_len: int = DEFAULT_MAX_TOOL_ARGUMENTS_LEN,
) -> str:
    """Build the compact DS-style trajectory hint used by AJ-Bench."""
    steps = list(trajectory or [])
    if steps and steps[-1].get("role") == "assistant":
        steps = steps[:-1]

    entries = []
    for step in steps:
        role = step.get("role")
        if role == "assistant":
            content = step.get("content", "")
            if content:
                entries.append(
                    f"[ORIGINAL AGENT] {_truncate_prefix(content, max_assistant_text_len)}"
                )
        elif role == "tool_call":
            reasoning = step.get("reasoning_content", "")
            if reasoning:
                entries.append(
                    f"[ORIGINAL AGENT] {_truncate_prefix(reasoning, max_assistant_text_len)}"
                )
            for call in step.get("content") or []:
                name = call.get("name", "unknown")
                arguments = _truncate_prefix(call.get("arguments", "{}"), max_tool_arguments_len)
                entries.append(f"[TOOL CALL] {name}: {arguments}")

    if max_entries <= 0:
        return ""
    return "\n".join(entries[-max_entries:])
