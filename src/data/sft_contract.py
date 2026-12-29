"""Swift admission shared by QueryGen, teacher exports and repaired batches."""
from __future__ import annotations

from collections import Counter

from src.tools.argument_schema import validate_tool_args_against_schema
from src.utils.hashing import sha256_json
from src.utils.qwen_tool_serialization import loads_strict
from src.data.sft_messages import failed_tool_result as is_error_tool_response
from src.utils.tool_result import is_malformed_tool_response


def _disable(message):
    message["loss"] = False
    if "loss_scale" in message:
        message["loss_scale"] = 0.0


def current_phase_start(messages: list[dict]) -> int:
    return 1 + max((i for i, m in enumerate(messages) if m.get("role") == "user"), default=-1)


def mask_history(messages):
    first = current_phase_start(messages)
    for m in messages[:first]:
        if m["role"] in {"assistant", "tool_call"}:
            _disable(m)
    return first


def mask_call_batches(messages):
    """Honor the native Swift batch granularity (ToolAgent 5111e0b).

    Never unmask. Compare whole call batches, including their results.
    Rechecking after another action, or getting a changed result, is not a loop.
    """
    stats = Counter()
    first = mask_history(messages)
    previous_batch = None
    i = first
    while i < len(messages):
        if messages[i]["role"] != "tool_call":
            if messages[i]["role"] != "assistant":
                previous_batch = None
            i += 1
            continue
        start = i
        while i < len(messages) and messages[i]["role"] == "tool_call":
            i += 1
        middle = i
        while i < len(messages) and messages[i]["role"] == "tool_response":
            i += 1
        calls = messages[start:middle]
        responses = messages[middle:i]
        if len(calls) != len(responses):
            raise ValueError("Unpaired call batch")
        mask = any(c.get("loss") is False or c.get("loss_scale") == 0 for c in calls)
        batch_identities = []
        for call, response in zip(calls, responses):
            text = response["content"]
            mask |= is_error_tool_response(text)
            try:
                pair = [loads_strict(call["content"]), loads_strict(text)]
            except ValueError:
                if call.get("loss") is not False and call.get("loss_scale") != 0:
                    raise
                pair = ["raw", call["content"], text]
            batch_identities.append(sha256_json(pair, strict=True))
        if (batch_identities == previous_batch
                or (len(batch_identities) > 1 and len(set(batch_identities)) == 1)):
            mask = True
            stats["adjacent_duplicate_pairs"] += 1
        previous_batch = batch_identities
        if not mask:
            continue
        left = start
        while left > first and messages[left - 1]["role"] == "assistant":
            left -= 1
        for msg in messages[left:middle]:
            if msg.get("loss") is not False:
                stats["newly_masked_" + msg["role"]] += 1
            _disable(msg)
    return stats
