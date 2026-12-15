"""Whole-turn diagnostics on public tool responses, without inferred write semantics."""
from collections import Counter
import json


def status(content):
    try:
        value = json.loads(content)
    except (ValueError, TypeError):
        return "unknown"
    if isinstance(value, dict):
        if value.get("error") or value.get("success") is False:
            return "error"
        if value.get("success") is True:
            return "success"
    return "unknown"


def summarize(events, row):
    """Count suffixes *after* a trigger, at most once per trigger per task.

    A later explicit success need not be useful. An observed passing suffix
    must not be advertised as free budget to remove. Triggers can overlap.
    """
    if row is None:
        return Counter(timeout=1)
    turns, pending = [], set()
    for msg in row["messages"]:
        if msg["role"] == "assistant":
            if pending:
                return Counter(unaligned=1)
            ids = [json.loads(raw)["id"] for raw in msg.get("tool_calls") or []]
            pending = set(ids)
            if len(pending) != len(ids):
                return Counter(unaligned=1)
            turns.append(Counter())
        elif msg["role"] == "tool":
            call = msg["tool_call_id"]
            if call not in pending:
                return Counter(unaligned=1)
            pending.remove(call)
            turns[-1][status(msg["content"])] += 1
    if not turns or len(turns) != row.get("num_model_calls") or len(turns) != len(events):
        return Counter(unaligned=1)
    # The official horizon can end with an assistant request and no observed
    # tool response. Keep the verified prefix; the request itself is not an error.
    if pending:
        turns[-1]["unanswered"] = len(pending)
    passed = int(row["passed"])
    stats = Counter(aligned=1, passed=passed, turns=len(turns), open_final_tasks=int(bool(pending)))
    streak = 0
    first = {}
    for i, (event, calls) in enumerate(zip(events, turns, strict=True)):
        if (not event or event.get("status_code") != 200 or type(event.get("completion_tokens")) is not int
                or event["completion_tokens"] < 0 or event.get("tool_calls") != sum(calls.values())):
            return Counter(unaligned=1)
        stats["tokens"] += event["completion_tokens"]
        for kind, count in calls.items():
            stats[kind + "_calls"] += count
        stats["tool_turns"] += bool(calls)
        failed = bool(calls) and set(calls) == {"error"}
        mixed = bool(calls["error"] and calls["success"])
        streak = streak + 1 if failed else 0
        if failed:
            stats["error_turns"] += 1
        if mixed:
            stats["mixed_turns"] += 1
            first.setdefault("mixed", i)
        if streak >= 3:
            first.setdefault("errors3", i)
        if event.get("finish_reason") == "length":
            first.setdefault("length", i)
            stats["length_turns"] += 1
            stats["length_with_success"] += bool(calls["success"])
            stats["length_all_errors"] += failed
    for key, i in first.items():
        stats[key + "_tasks"] += 1
        stats[key + "_passed"] += passed
        stats[key + "_later_success"] += any(t["success"] for t in turns[i + 1:])
        suffix = sum(e["completion_tokens"] for e in events[i + 1:])
        stats[key + "_suffix_tokens"] += suffix
        stats[key + "_passed_suffix_tokens"] += passed * suffix
    return stats
