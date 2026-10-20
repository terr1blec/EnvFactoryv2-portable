"""BFCL v3 multi-turn reward."""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from src.eval.bfcl_v3.checkers.multi_turn_checker import multi_turn_checker

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("LOGGING_LEVEL", "INFO"))

_ZERO_REWARD = {"score": 0.0, "success": 0.0, "penalty": 0.0, "graded": 0.0}


def _reward(valid: bool, graded: float = 1.0) -> dict:
    return {"score": 1.0 if valid else 0.0, "success": 1.0 if valid else 0.0, "penalty": 0.0, "graded": graded}


def _bfcl_repr(value: Any) -> str:
    """Render an argument value in BFCL ground-truth style (single-quoted strings/lists)."""
    if isinstance(value, str):
        return repr(value)
    if isinstance(value, list):
        return "[" + ", ".join(_bfcl_repr(v) for v in value) + "]"
    if isinstance(value, dict):
        return "{" + ", ".join(f"{_bfcl_repr(k)}: {_bfcl_repr(v)}" for k, v in value.items()) + "}"
    return repr(value)


def _call_string(name: str, arguments: Any) -> str:
    if isinstance(arguments, str):
        arguments = json.loads(arguments)
    if not isinstance(arguments, dict):
        raise ValueError(f"Tool arguments for {name!r} must be a JSON object")
    return f"{name}({', '.join(f'{key}={_bfcl_repr(value)}' for key, value in arguments.items())})"


def _model_turns_from_messages(messages: list[dict], round_calls: list[list[dict]]) -> list[list[str]]:
    """Group the recorded per-round tool calls by user-turn boundaries.

    ``round_calls`` holds one bucket per assistant message (== per round), so a bucket is
    consumed whenever an assistant message appears; user messages delimit the turns.
    """
    turns: list[list[str]] = []
    turn_idx = -1
    call_iter = iter(round_calls or [])
    for message in messages:
        role = message.get("role")
        if role == "system":
            continue
        if role == "user":
            turn_idx += 1
            turns.append([])
        elif role == "assistant" and turn_idx >= 0:
            calls = next(call_iter, [])
            turns[turn_idx].extend(_call_string(tc["name"], tc["arguments"]) for tc in calls)
    return turns


def grade_multi_turn(metadata: dict, index=None) -> dict:
    messages = metadata.get("messages")
    if not isinstance(messages, list) or not messages:
        logger.warning(f"bfcl sample {index}: no saved messages")
        return dict(_ZERO_REWARD)

    gt_turns = metadata.get("bfcl_ground_truth_turns") or []
    if not gt_turns:
        logger.warning(f"bfcl sample {index}: no ground truth")
        return dict(_ZERO_REWARD)
    test_entry = {
        "id": metadata.get("bfcl_entry_id", "bfcl_0"),
        "initial_config": metadata.get("initial_state") or {},
        "involved_classes": metadata.get("involved_classes") or [],
    }
    category = str(metadata.get("bfcl_category") or "")

    try:
        model_turns = _model_turns_from_messages(messages, metadata.get("tool_calls"))
    except Exception as e:
        logger.warning(f"bfcl multi-turn checker failed for sample {index}: {e}")
        return dict(_ZERO_REWARD)
    # Upstream fails a force-terminated entry outright (multi_turn:force_terminated):
    # a rollout that did not reach every user turn cannot pass on empty later turns.
    if metadata.get("force_terminated") or len(model_turns) != len(gt_turns):
        return _reward(False)
    try:
        decoded = [[step] for step in model_turns]
        result = multi_turn_checker(decoded, gt_turns, test_entry, category, "toolagent")
    except Exception as e:
        logger.warning(f"bfcl multi-turn checker failed for sample {index}: {e}")
        return dict(_ZERO_REWARD)
    return _reward(bool(result.get("valid")))


def grade_sample(args, sample, **kwargs) -> dict:
    metadata = sample.metadata if isinstance(sample.metadata, dict) else {}
    return grade_multi_turn(metadata, getattr(sample, "index", None))
