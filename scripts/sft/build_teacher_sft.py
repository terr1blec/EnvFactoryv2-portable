#!/usr/bin/env python3
"""Production closed-book Teacher Rejection Sampling & MS-Swift Agent SFT builder.

Subcommands:
  1. export-slime : Export qualified EnvFactoryv2 tasks into bundled Slime RL JSONL.
  2. rollout      : Run checkpoint-resumable closed-book Teacher rollouts with exact compile_grade_fcn().
  3. build-sft    : Convert verified passing rollouts into exact MS-Swift Agent SFT JSONL with
                    cleanliness filtering, errored tool-call loss masking, exact tokenizer length
                    filtering, path deduplication, real write-action taxonomy, and full audit.
"""
from __future__ import annotations

import argparse
import asyncio
import copy
import hashlib
import json
import os
import random
import re
import sys
import time
import uuid
from collections import Counter
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

LEAK_PATTERNS = [
    re.compile(
        r"\bgrade_fcn\b|\breward\.py\b|\bcheck_results\b|\bTaskSpec\b|\breference_reply\b|\bBlindSolver\b|\bBackwardJudge\b",
        re.I,
    ),
]

MALFORMED_PREFIXES = (
    "Unknown function ",
    "Invalid JSON in arguments",
    "Error calling ",
)

WRITE_TOOL_VERBS = re.compile(
    r"(?:^|_)(create|update|delete|remove|post|issue|submit|approve|reject|cancel|close|open|"
    r"record|set|write|assign|publish|send|apply|void|withdraw|transfer|book|schedule|patch|"
    r"put|modify|add|revoke|mark|save|confirm|release|hold|lock|unlock|resolve|escalate|"
    r"attach|detach|link|unlink|file|amend|replace|discard|archive|restore|register|enroll|"
    r"bill|charge|refund|credit|debit|settle|pay|reconcile|sync|refresh|import|export|move|"
    r"stage|promote|demote|flag|unflag|tag|untag|notify|reply|comment|log|append|insert)(?:_|$)",
    re.I,
)

READ_ONLY_TOOL_PREFIXES = re.compile(
    r"^(get|list|search|find|fetch|read|view|show|inspect|check|query|lookup|describe|"
    r"count|summarize|summary|preview|validate|verify|calculate|compute|estimate|compare)_",
    re.I,
)


def format_tool_response(result: Any) -> str:
    """Format a tool response into a valid JSON string matching src/data/process_data.py."""
    if isinstance(result, str):
        try:
            json.loads(result)
            return result
        except (TypeError, ValueError):
            return json.dumps({"result": result}, ensure_ascii=False)
    return json.dumps(result, ensure_ascii=False)


def is_malformed_tool_response(result: Any) -> bool:
    """True when the tool harness rejected a tool call due to unknown name / bad JSON / harness error."""
    if isinstance(result, str):
        return result.startswith(MALFORMED_PREFIXES)
    return False


def is_error_tool_response(result: Any) -> bool:
    """True when a tool response represents a harness or runtime tool error."""
    from src.data.process_data import _failed_tool_result

    return _failed_tool_result(result)


def current_phase_start(messages: list[dict]) -> int:
    return 1 + max((i for i, m in enumerate(messages) if m.get("role") == "user"), default=-1)


def count_tool_response_errors(messages: list[dict]) -> int:
    """Count current-phase tool errors in OpenAI-format messages."""
    return sum(
        1 for m in messages[current_phase_start(messages):]
        if m.get("role") == "tool" and is_error_tool_response(m.get("content", ""))
    )


def classify_write_behavior(messages: list[dict]) -> dict[str, Any]:
    """Inspect executed assistant tool calls to report real write vs read behavior."""
    write_calls = 0
    read_calls = 0
    write_tool_names: list[str] = []
    for m in messages:
        if m.get("role") != "assistant":
            continue
        for tc in m.get("tool_calls") or []:
            fn = tc.get("function") or {}
            name = str(fn.get("name") or "")
            if not name:
                continue
            # Tool name format is often EnvName__action_name or action_name
            action = name.split("__", 1)[-1]
            if READ_ONLY_TOOL_PREFIXES.search(action):
                read_calls += 1
            elif WRITE_TOOL_VERBS.search(action):
                write_calls += 1
                write_tool_names.append(name)
            else:
                read_calls += 1
    if write_calls == 0:
        bucket = "read_only"
    elif write_calls <= 3:
        bucket = "guarded_write_1_to_3"
    else:
        bucket = "multi_write_4_plus"
    return {
        "actual_write_calls": write_calls,
        "actual_read_calls": read_calls,
        "behavior_bucket": bucket,
        "distinct_write_tools": len(set(write_tool_names)),
    }


def tool_call_sequence_signature(messages: list[dict]) -> str:
    """Deterministic SHA-256 signature of the executed tool-call sequence (name + normalized args)."""
    sig_items: list[tuple[str, Any]] = []
    for m in messages:
        if m.get("role") != "assistant":
            continue
        for tc in m.get("tool_calls") or []:
            fn = tc.get("function") or {}
            name = str(fn.get("name") or "")
            raw_args = fn.get("arguments", "{}")
            if isinstance(raw_args, str):
                try:
                    norm_args = json.loads(raw_args)
                except Exception:
                    norm_args = raw_args
            else:
                norm_args = raw_args
            sig_items.append((name, norm_args))
    return hashlib.sha256(json.dumps(sig_items, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def add_tool_turn_options(parser):
    for positive, negative, dest in [
        ("strip-tool-turn-text", "keep-tool-turn-text", "strip_tool_turn_text"),
        ("mask-all-error-turn-think", "no-mask-all-error-turn-think", "mask_all_error_turn_think"),
    ]:
        group = parser.add_mutually_exclusive_group()
        group.add_argument("--" + positive, dest=dest, action="store_true")
        group.add_argument("--" + negative, dest=dest, action="store_false")
        parser.set_defaults(**{dest: True})


def mask_swift_tool_batches(messages: list[dict], *, mask_errors: bool = True) -> int:
    """Apply the canonical exporter mask to flattened Swift batches, in place.

    Swift merges parallel calls using the first call's flags. Preserve existing
    masks and mask associated reasoning whenever any sibling call is masked.
    Historical messages are never rewritten or unmasked.
    """
    from src.data.process_data import _tool_call_mask_plan, _masked_reasoning_steps

    trajectory, locations = [], []
    i = current_phase_start(messages)
    while i < len(messages):
        message = messages[i]
        if message["role"] != "tool_call":
            trajectory.append(dict(message))
            locations.append([i])
            i += 1
            continue
        calls, call_locations = [], []
        while i < len(messages) and messages[i]["role"] == "tool_call":
            try:
                call = json.loads(messages[i]["content"])
                if not isinstance(call, dict):
                    raise ValueError("tool call is not an object")
            except (ValueError, TypeError):
                call = {"name": "", "arguments": {}, "loss": False}
            calls.append({**call, "loss": messages[i].get("loss", True) and call.get("loss", True)})
            call_locations.append(i)
            i += 1
        trajectory.append({"role": "assistant", "content": "", "tools": calls})
        locations.append(call_locations)
        responses = []
        while i < len(messages) and messages[i]["role"] == "tool_response":
            index = len(responses)
            responses.append({"name": calls[index].get("name") if index < len(calls) else "",
                              "result": messages[i]["content"]})
            i += 1
        trajectory.append({"role": "tool", "content": "", "tools": responses})
        locations.append([])
    plan = _tool_call_mask_plan(trajectory, strict_ra=True, mask_errors=mask_errors)
    for index, batch in plan.items():
        for location in locations[index]:
            if not batch["loss"]:
                messages[location]["loss"] = False
    masked = 0
    for index in _masked_reasoning_steps(trajectory, plan):
        for location in locations[index]:
            message = messages[location]
            if message["role"] == "assistant" and THINK_BLOCK.search(message["content"]):
                masked += message.get("loss") is not False
                message["loss"] = False
    return masked


def openai_to_swift_messages(
    messages: list[dict],
    *,
    think: bool = True,
    mask_errored_tool_calls: bool = True,
    strip_tool_turn_text: bool = True,
    mask_all_error_turn_think: bool = True,
    stats: Counter | None = None,
) -> list[dict]:
    """Convert OpenAI-chat messages (with reasoning_content & tool_calls) into exact
    MS-Swift Agent SFT format matching src/data/process_data.py:convert_to_swift_format.

    Loss masking rules:
    - If a turn's tool_call / tool_response count mismatches or any call is malformed,
      every tool_call in that turn receives `loss: False`.
    - When `mask_errored_tool_calls=True`, any error masks the entire contiguous
      call batch and its preceding reasoning, as in the direct exporter.
    - Existing masks always propagate across the batch; optional reasoning flags
      cannot re-enable reasoning attached to a masked action.
    """
    out: list[dict] = []
    n = len(messages)
    start = current_phase_start(messages)
    for i, msg in enumerate(messages):
        role = msg.get("role")
        content = msg.get("content") or ""
        if role == "system":
            out.append({"role": "system", "content": content})
        elif role == "user":
            out.append({"role": "user", "content": content})
        elif role == "assistant":
            rc = msg.get("reasoning_content")
            tcs = msg.get("tool_calls") or []
            current = i >= start
            call_losses = [False] * len(tcs)
            turn_asst_loss = current and msg.get("loss") is not False
            if current and tcs:
                next_tool_resps: list[dict] = []
                j = i + 1
                while j < n and messages[j].get("role") == "tool":
                    next_tool_resps.append(messages[j])
                    j += 1
                batch_malformed = len(next_tool_resps) != len(tcs)
                if not batch_malformed:
                    for tr in next_tool_resps:
                        if is_malformed_tool_response(tr.get("content", "")):
                            batch_malformed = True
                            break
                call_errored = [
                    batch_malformed or is_error_tool_response(next_tool_resps[idx].get("content", ""))
                    for idx in range(len(tcs))
                ]
                if not batch_malformed:
                    batch_malformed = any(
                        tc.get("id") is not None and tr.get("tool_call_id") is not None
                        and tc["id"] != tr["tool_call_id"]
                        for tc, tr in zip(tcs, next_tool_resps)
                    )
                call_losses = [msg.get("loss") is not False and tc.get("loss") is not False
                               and not batch_malformed and not (mask_errored_tool_calls and err)
                               for tc, err in zip(tcs, call_errored)]
                turn_asst_loss = (turn_asst_loss and not (mask_all_error_turn_think and all(call_errored)))
            if current and rc and think:
                out.append({"role": "assistant", "content": f"<think>\n{rc}\n</think>\n", "loss": turn_asst_loss})
                if not turn_asst_loss and stats is not None:
                    stats["masked_all_error_turn_thinks"] += 1
            if content:
                if current and tcs and strip_tool_turn_text:
                    blocks = COMPLETE_THINK.findall(content)
                    if stats is not None and COMPLETE_THINK.sub("", content).strip():
                        stats["stripped_tool_turn_texts"] += 1
                    if blocks:
                        out.append({"role": "assistant", "content": "\n".join(blocks) + "\n", "loss": turn_asst_loss})
                        if not turn_asst_loss and stats is not None:
                            stats["masked_all_error_turn_thinks"] += 1
                else:
                    out.append({"role": "assistant", "content": content, "loss": turn_asst_loss})
                    if current and not turn_asst_loss and stats is not None and THINK_BLOCK.search(content):
                        stats["masked_all_error_turn_thinks"] += 1
            for tc, call_loss in zip(tcs, call_losses):
                fn = tc.get("function") or {}
                name = fn.get("name", "")
                raw_args = fn.get("arguments", "{}")
                try:
                    args_obj = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except Exception:
                    args_obj = raw_args
                payload = json.dumps({"name": name, "arguments": args_obj}, ensure_ascii=False)
                out.append({"role": "tool_call", "content": payload, "loss": call_loss})
        elif role == "tool":
            out.append({"role": "tool_response", "content": format_tool_response(content)})
    masked = mask_swift_tool_batches(out, mask_errors=mask_errored_tool_calls)
    if stats is not None and masked:
        stats["masked_all_error_turn_thinks"] += masked
    if think:
        user_turns = [i for i, message in enumerate(out) if message["role"] == "user"]
        if user_turns:
            from src.data.sft_messages import ensure_current_thinking
            out, _ = ensure_current_thinking(out, user_turns[-1])
    return out


NULL_POLICIES = ("strip-optional", "drop-any-null", "keep")
META_GAMING = re.compile(r"\b(?:graders?|benchmarks?|task designers?|test cases?)\b", re.I)
THINK_BLOCK = re.compile(r"<think>(.*?)(?:</think>|$)", re.S)
COMPLETE_THINK = re.compile(r"<think>.*?</think>", re.S)


def visible_answer(content: str) -> str:
    """Delivery grades only user-visible text, never hidden/truncated reasoning."""
    return THINK_BLOCK.sub("", content).strip()


def has_nonempty_think(messages: list[dict]) -> bool:
    # Presence, unlike length/ranking, includes reasoning on fully masked turns.
    return any(match[1].strip() for m in messages[current_phase_start(messages):] if m["role"] == "assistant"
               for match in THINK_BLOCK.finditer(m["content"]))


def reasoning_metrics(messages: list[dict]) -> tuple[int, int, bool]:
    blocks, longest, meta = 0, 0, False
    for msg in messages:
        if msg["role"] != "assistant" or msg.get("loss") is False:
            continue
        content = msg["content"]
        meta |= bool(META_GAMING.search(content))
        for match in THINK_BLOCK.finditer(content):
            body = match[1].strip("\n")
            if not body:
                continue
            blocks += 1
            longest = max(longest, len(body))
    return blocks, longest, meta


def _leaves(value):
    if isinstance(value, (dict, list)):
        for item in value.values() if isinstance(value, dict) else value:
            yield from _leaves(item)
    else:
        yield value


def apply_null_policy(messages: list[dict], schemas: dict, policy: str) -> Counter:
    """Inspect every call, including masked history. Never infer optionality for unknown schemas."""
    if policy not in NULL_POLICIES:
        raise ValueError(f"Unknown null policy: {policy}")
    counts = Counter()
    for msg in messages:
        if msg["role"] != "tool_call":
            continue
        try:
            call = json.loads(msg["content"])
            raw = call["arguments"]
            args = json.loads(raw) if isinstance(raw, str) else raw
            if not isinstance(args, dict):
                raise ValueError("non-object arguments")
            params = schemas.get(call["name"], {}).get("function", {}).get("parameters")
        except (KeyError, TypeError, ValueError):
            counts["uninspectable_calls"] += 1
            continue
        nulls = {key for key, value in args.items() if value is None}
        counts["nested_null_tcs"] += any(
            leaf is None for v in args.values() if isinstance(v, (dict, list)) for leaf in _leaves(v)
        )
        counts["literal_None_str_tcs"] += any(leaf == "None" for leaf in _leaves(args))
        if not nulls:
            continue
        if not isinstance(params, dict) or params.keys() & {
            "$ref", "allOf", "anyOf", "oneOf", "if", "dependentRequired", "dependencies",
            "dependentSchemas", "minProperties", "not",
        }:
            counts["unclassified_nulls"] += len(nulls)
            continue
        required = nulls.intersection(params.get("required", []))
        optional = nulls - required
        if msg.get("loss") is not False:
            counts["supervised_required_nulls"] += len(required)
            counts["supervised_optional_nulls"] += len(optional)
        counts["required_nulls"] += len(required)
        counts["required_null_calls"] += bool(required)
        counts["optional_nulls"] += len(optional)
        if optional and policy != "keep":
            for key in optional:
                del args[key]
            call["arguments"] = json.dumps(args, ensure_ascii=False) if isinstance(raw, str) else args
            msg["content"] = json.dumps(call, ensure_ascii=False)
            counts["optional_nulls_stripped"] += len(optional)
    counts["required_null_rows"] = int(bool(counts["required_nulls"]))
    return counts


def blocks_null_policy(counts: Counter, policy: str) -> bool:
    return policy == "drop-any-null" and any(
        counts[key] for key in ("required_nulls", "unclassified_nulls", "uninspectable_calls")
    )


def validate_tool_args_against_schema(
    name: str, args_obj: Any, schema_by_name: dict[str, dict]
) -> list[str]:
    """Validate tool call name and top-level arguments against OpenAI tool JSON schema."""
    errs: list[str] = []
    if name not in schema_by_name:
        return [f"unknown_tool:{name}"]
    if not isinstance(args_obj, dict):
        return [f"non_dict_args:{name}"]
    params = (schema_by_name[name].get("function") or {}).get("parameters") or {}
    required = set(params.get("required") or [])
    props = params.get("properties") or {}
    missing = sorted(required - set(args_obj.keys()))
    if missing:
        errs.append(f"missing_required:{name}:{missing}")
    if params.get("additionalProperties") is False:
        extra = sorted(set(args_obj.keys()) - set(props.keys()))
        if extra:
            errs.append(f"extra_props:{name}:{extra}")
    return errs


def build_token_length_counter(
    tokenizer_path: str | Path | None = None,
    *,
    use_swift_template: bool = False,
    agent_template: str = "qwen3_5",
) -> tuple[Callable[[list[dict], list[dict], str], int], str]:
    """Return `(counter_fn, mode_label)` for measuring MS-Swift token length.

    `counter_fn(swift_messages, tools_list, tools_str) -> int`
    """
    if use_swift_template:
        if not tokenizer_path:
            raise ValueError("--use-swift-template requires --tokenizer-path")
        try:
            # MS-Swift >= 4.x API (installed by scripts/sft/setup_swift.sh)
            from swift.model import get_model_processor  # type: ignore
            from swift.template import get_template  # type: ignore

            _, processor = get_model_processor(str(tokenizer_path), load_model=False)
            template = get_template(
                processor,
                agent_template=agent_template,
                max_length=None,
            )
        except ImportError:
            # Legacy MS-Swift 3.x fallback
            from swift.llm import get_model_tokenizer, get_template  # type: ignore

            _, tok = get_model_tokenizer(str(tokenizer_path), load_model=False)
            template = get_template(
                tok.model_meta.template,
                tok,
                agent_template=agent_template,
                max_length=None,
            )

        # Match `swift sft` training tokenization and prevent inherited context-limit raises.
        if hasattr(template, "set_mode"):
            template.set_mode("train")
        template.max_length = None

        def _swift_exact_count(swift_messages: list[dict], tools_list: list[dict], tools_str: str) -> int:
            try:
                encoded = template.encode({"messages": swift_messages, "tools": tools_str})
                return len(encoded["input_ids"])
            except Exception as exc:
                if type(exc).__name__ == "MaxLengthError":
                    return sys.maxsize
                raise

        return _swift_exact_count, f"swift_template_exact:{agent_template}:{Path(tokenizer_path).name}"

    if tokenizer_path:
        from transformers import AutoTokenizer

        tok = AutoTokenizer.from_pretrained(str(tokenizer_path), trust_remote_code=True)

        def _piecewise_count(swift_messages: list[dict], tools_list: list[dict], tools_str: str) -> int:
            # Piecewise HF tokenization over tools + role contents + template overhead estimate.
            # Not identical to MS-Swift's agent_template.encode(); pair with length_margin for safety.
            parts = [tools_str]
            overhead = 32
            for m in swift_messages:
                role = m.get("role", "")
                content = m.get("content", "")
                if role == "tool_call":
                    parts.append(f"<tool_call>\n{content}\n</tool_call>")
                elif role == "tool_response":
                    parts.append(f"<tool_response>\n{content}\n</tool_response>")
                else:
                    parts.append(content)
                overhead += 6
            total = overhead
            for p in parts:
                if p:
                    total += len(tok.encode(p, add_special_tokens=False))
            return total

        return _piecewise_count, f"hf_piecewise_est:{Path(tokenizer_path).name}"

    def _char_estimate(swift_messages: list[dict], tools_list: list[dict], tools_str: str) -> int:
        raw_chars = len(tools_str) + sum(len(m.get("content", "")) + 16 for m in swift_messages)
        return max(1, int(raw_chars / 3.0))

    return _char_estimate, "char_estimate_div3"


def audit_swift_row(
    row_id: str,
    swift_msgs: list[dict],
    schema_by_name: dict[str, dict],
) -> dict[str, Any]:
    """Validate structure, tool_call JSON schemas, and leakage on a single MS-Swift row."""
    fmt_errs: list[str] = []
    sch_errs: list[str] = []
    leak_hits: list[str] = []
    total_tcs = 0
    masked_tcs = 0

    if not swift_msgs or swift_msgs[0].get("role") != "system":
        fmt_errs.append(f"{row_id}: missing leading system message")
    if not any(m.get("role") == "user" and str(m.get("content") or "").strip() for m in swift_msgs):
        fmt_errs.append(f"{row_id}: missing non-empty user message")
    if not swift_msgs or swift_msgs[-1].get("role") != "assistant" or not str(swift_msgs[-1].get("content") or "").strip():
        fmt_errs.append(f"{row_id}: final message is not non-empty assistant reply")
    has_think = has_nonempty_think(swift_msgs)
    from src.data.process_data import validate_swift_row

    # Older shared corpora omit explicit True flags. Validate their equivalent
    # native representation without rewriting unrelated historical messages.
    current_start = current_phase_start(swift_msgs)
    canonical = [dict(m, loss=i >= current_start and m.get("loss", True))
                 if m.get("role") in {"assistant", "tool_call"} else m
                 for i, m in enumerate(swift_msgs)]
    try:
        # Read-only compatibility for historical double-encoded OpenAI arguments.
        for m in canonical:
            if m.get("role") == "tool_call" and m.get("loss") is False:
                call = json.loads(m["content"])
                if isinstance(call, dict) and isinstance(call.get("arguments"), str):
                    call["arguments"] = json.loads(call["arguments"])
                    m["content"] = json.dumps(call)
        validate_swift_row({"messages": canonical, "tools": json.dumps(list(schema_by_name.values()))})
    except (ValueError, TypeError, KeyError) as exc:
        fmt_errs.append(f"{row_id}: {exc}")

    tc_count = sum(1 for m in swift_msgs if m.get("role") == "tool_call")
    tr_count = sum(1 for m in swift_msgs if m.get("role") == "tool_response")
    if tc_count != tr_count:
        fmt_errs.append(f"{row_id}: tool_call({tc_count}) != tool_response({tr_count})")

    for m in swift_msgs:
        role = m.get("role")
        if role == "tool_call":
            total_tcs += 1
            if m.get("loss") is False:
                masked_tcs += 1
            try:
                parsed = json.loads(m["content"])
                args = parsed.get("arguments")
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except ValueError:
                        pass
                errs = validate_tool_args_against_schema(parsed.get("name", ""), args, schema_by_name)
                if errs and m.get("loss") is not False:
                    sch_errs.append(f"{row_id}: {errs}")
            except Exception as exc:
                fmt_errs.append(f"{row_id}: unparseable tool_call json: {exc}")
        elif role == "tool_response":
            try:
                json.loads(m["content"])
            except Exception as exc:
                fmt_errs.append(f"{row_id}: non-json tool_response: {exc}")
        elif role == "assistant":
            for pat in LEAK_PATTERNS:
                if pat.search(str(m.get("content") or "")):
                    leak_hits.append(f"{row_id}: matched {pat.pattern}")

    return {
        "passed": not (fmt_errs or sch_errs or leak_hits),
        "format_errors": fmt_errs,
        "schema_errors": sch_errs,
        "leak_hits": leak_hits,
        "total_tool_calls": total_tcs,
        "masked_tool_calls": masked_tcs,
        "has_think": has_think,
    }


def _percentile(values: list[int], pct: float) -> int:
    if not values:
        return 0
    s = sorted(values)
    idx = min(len(s) - 1, max(0, int(round((pct / 100.0) * (len(s) - 1)))))
    return s[idx]


def build_sft_dataset(
    slime_rows: list[dict],
    attempts: list[dict],
    get_tools_fn: Callable[[dict], list[dict]],
    *,
    max_per_task: int = 2,
    null_policy: str = "strip-optional",
    max_tool_errors: int = 2,
    max_length: int = 65536,
    extended_max_length: int = 98304,
    length_margin: int | None = None,
    mask_errored_tool_calls: bool = True,
    strip_tool_turn_text: bool = True,
    mask_all_error_turn_think: bool = True,
    max_single_think_chars: int = 0,
    require_think: bool = True,
    require_completed: bool = True,
    token_counter: Callable[[list[dict], list[dict], str], int] | None = None,
    tokenizer_mode: str = "char_estimate_div3",
) -> dict[str, Any]:
    """Filter, deduplicate, rank, convert, and strictly audit Teacher rollouts into MS-Swift SFT rows."""
    if token_counter is None:
        token_counter, tokenizer_mode = build_token_length_counter(None)

    if length_margin is None:
        is_exact = tokenizer_mode.startswith(("swift_template_exact", "mock_exact"))
        effective_margin = 0 if is_exact else min(2048, max(0, max_length // 16))
    else:
        effective_margin = max(0, int(length_margin))
    effective_max_length = max(1, max_length - effective_margin)
    effective_ext_max_length = max(effective_max_length, extended_max_length - effective_margin)

    from src.utils.parser import to_JSON

    row_by_idx = {idx: row for idx, row in enumerate(slime_rows, 1)}
    row_by_task_id = {str(row.get("id")): row for row in slime_rows if row.get("id")}

    by_task_all: dict[str, list[dict]] = {}
    for a in attempts:
        key = str(a.get("task_id") or f"row_{a.get('row_idx')}")
        by_task_all.setdefault(key, []).append(a)

    swift_rows: list[dict] = []
    swift_extended_rows: list[dict] = []
    openai_rows: list[dict] = []
    all_viewer_rows: list[dict] = []

    kept_token_lengths: list[int] = []
    all_passing_token_lengths: list[int] = []
    kept_ecos: set[str] = set()
    kept_tasks: set[str] = set()

    audit: dict[str, Any] = {
        "tokenizer_mode": tokenizer_mode,
        "max_length": max_length,
        "length_margin": effective_margin,
        "effective_max_length": effective_max_length,
        "extended_max_length": extended_max_length,
        "effective_extended_max_length": effective_ext_max_length,
        "max_tool_errors": max_tool_errors,
        "max_per_task": max_per_task,
        "null_policy": null_policy,
        "dropped_null_policy": 0,
        "optional_nulls_stripped": 0,
        "required_null_rows": 0,
        "required_null_calls": 0,
        "meta_gaming_rows": 0,
        "max_single_think_gt12k_rows": 0,
        "mask_errored_tool_calls": mask_errored_tool_calls,
        "strip_tool_turn_text": strip_tool_turn_text,
        "mask_all_error_turn_think": mask_all_error_turn_think,
        "max_single_think_chars": max_single_think_chars,
        "stripped_tool_turn_texts": 0,
        "masked_all_error_turn_thinks": 0,
        "dropped_long_think": 0,
        "require_completed": require_completed,
        "total_attempts": len(attempts),
        "unique_tasks_attempted": len(by_task_all),
        "passed_attempts": 0,
        "dropped_non_completed": 0,
        "dropped_tool_errors": 0,
        "dropped_missing_think": 0,
        "dropped_empty_final_reply": 0,
        "dropped_dedup": 0,
        "dropped_audit_failed": 0,
        "dropped_over_max_length": 0,
        "extended_bucket_rows": 0,
        "dropped_top_k": 0,
        "selected_sft_rows": 0,
        "unique_tasks_covered": 0,
        "unique_ecosystems_covered": 0,
        "pass_at_1": round(sum(1 for a in attempts if a.get("success")) / max(len(attempts), 1), 4),
        "pass_at_k": round(
            sum(1 for rs in by_task_all.values() if any(a.get("success") for a in rs)) / max(len(by_task_all), 1),
            4,
        ),
        "format_errors": [],
        "schema_errors": [],
        "leak_hits": [],
        "missing_think_rows": 0,
        "masked_tool_calls": 0,
        "total_tool_calls": 0,
        "token_length_stats": {},
        "by_variant": Counter(),
        "by_behavior_bucket": Counter(),
        "by_ecosystem": Counter(),
    }

    for a in attempts:
        rep_id = a.get("replicate", a.get("rep", 0))
        row_idx = int(a.get("row_idx", 0))
        all_viewer_rows.append({
            "id": f"task{row_idx:03d}_rep{rep_id}_{a.get('ecosystem', 'unknown')}",
            "reward": a.get("reward", 0.0),
            "success": bool(a.get("success", False)),
            "messages": a.get("messages") or [],
            "metadata": {
                "task_id": a.get("task_id", ""),
                "ecosystem": a.get("ecosystem", ""),
                "difficulty": a.get("difficulty", ""),
                "reward": a.get("reward", 0.0),
                "shaped_reward": a.get("shaped_reward", 0.0),
                "success": bool(a.get("success", False)),
                "collateral_passed": a.get("collateral_passed"),
                "err_tool_resps": count_tool_response_errors(a.get("messages") or []),
                "failed_constraints": a.get("failed_constraints", []),
                "failed_subgoals": a.get("failed_subgoals", []),
                "turns": a.get("turns", 0),
                "tool_calls": a.get("tool_calls", 0),
                "termination": a.get("termination_reason", ""),
                "error": a.get("error", ""),
            },
        })

    for task_key, task_attempts in sorted(by_task_all.items()):
        first_a = task_attempts[0]
        row = row_by_task_id.get(task_key) or row_by_idx.get(int(first_a.get("row_idx", 0)))
        if row is None:
            audit["format_errors"].append(f"{task_key}: matching slime row not found")
            continue
        tools = get_tools_fn(row)
        tools_str = json.dumps(tools, ensure_ascii=False)
        schema_by_name = {t["function"]["name"]: t for t in tools}
        md = to_JSON(row.get("metadata") or {}, force_return_dict=True)
        vtype = (
            md.get("family_variant")
            or md.get("variant_id")
            or (Path(str(md.get("source_folder", ""))).name if md.get("source_folder") else "")
            or "hard"
        )

        # 1. Strict pass filter
        passing = [
            a for a in task_attempts
            if a.get("success") is True
            and float(a.get("reward", 0.0)) >= 0.9999
            and a.get("collateral_passed") is True
            and not a.get("error")
        ]
        audit["passed_attempts"] += len(passing)

        # 2. Cleanliness scoring & pre-filtering
        candidates = []
        for a in passing:
            term = str(a.get("termination_reason") or "").strip()
            if require_completed and term != "completed":
                audit["dropped_non_completed"] += 1
                continue
            msgs = a.get("messages") or []
            if not msgs or msgs[-1].get("role") != "assistant" or not str(msgs[-1].get("content") or "").strip():
                audit["dropped_empty_final_reply"] += 1
                continue
            err_resps = count_tool_response_errors(msgs)
            if err_resps > max_tool_errors:
                audit["dropped_tool_errors"] += 1
                continue
            rep_id = a.get("replicate", a.get("rep", 0))
            row_idx = int(a.get("row_idx", 0))
            eco = str(a.get("ecosystem") or md.get("ecosystem") or "unknown")
            row_id = f"task{row_idx:03d}_rep{rep_id}_{eco}"
            leak_hits = [
                f"{row_id}: matched {pat.pattern} in {field}"
                for msg in msgs if msg.get("role") == "assistant"
                for field in ("content", "reasoning_content")
                for pat in LEAK_PATTERNS if pat.search(str(msg.get(field) or ""))
            ]
            if leak_hits:
                audit["leak_hits"].extend(leak_hits)
                audit["dropped_audit_failed"] += 1
                continue
            hygiene = Counter()
            swift_msgs = openai_to_swift_messages(
                msgs, think=True, mask_errored_tool_calls=mask_errored_tool_calls,
                strip_tool_turn_text=strip_tool_turn_text, mask_all_error_turn_think=mask_all_error_turn_think,
                stats=hygiene,
            )
            if require_think and not has_nonempty_think(swift_msgs):
                audit["dropped_missing_think"] += 1
                continue
            nulls = apply_null_policy(swift_msgs, schema_by_name, null_policy)
            if blocks_null_policy(nulls, null_policy):
                audit["dropped_null_policy"] += 1
                continue
            _, longest, meta = reasoning_metrics(swift_msgs)
            if max_single_think_chars > 0 and longest > max_single_think_chars:
                audit["dropped_long_think"] += 1
                continue
            row_audit = audit_swift_row(row_id, swift_msgs, schema_by_name)
            if not row_audit["passed"]:
                for key in ("format_errors", "schema_errors", "leak_hits"):
                    audit[key].extend(row_audit[key])
                audit["dropped_audit_failed"] += 1
                continue
            tok_len = token_counter(swift_msgs, tools, tools_str)
            all_passing_token_lengths.append(tok_len)
            rank_key = (meta, longest, nulls["required_nulls"], err_resps, tok_len)
            beh = classify_write_behavior(msgs)
            candidates.append((rank_key, a, err_resps, tok_len, swift_msgs, beh, nulls, row_audit, hygiene))

        # 3. Rank cleanest first, deduplicate by tool-call sequence, enforce length & top-K
        candidates.sort(key=lambda x: x[0])
        seen_sigs: set[str] = set()
        kept_for_task = 0
        for rank_key, a, err_resps, tok_len, swift_msgs, beh, nulls, row_audit, hygiene in candidates:
            msgs = a.get("messages") or []
            if nulls["optional_nulls_stripped"]:
                # Keep the selected OpenAI export and its dedup signature aligned with
                # the training targets. The all-attempts viewer retains the raw trace.
                msgs = copy.deepcopy(msgs)
                functions = (tc["function"] for m in msgs if m["role"] == "assistant"
                             for tc in m.get("tool_calls") or [])
                for fn, call in zip(functions, (m for m in swift_msgs if m["role"] == "tool_call")):
                    args = json.loads(call["content"])["arguments"]
                    if isinstance(fn.get("arguments"), str) and not isinstance(args, str):
                        args = json.dumps(args, ensure_ascii=False)
                    fn["arguments"] = args
            sig = tool_call_sequence_signature(msgs)
            if sig in seen_sigs:
                audit["dropped_dedup"] += 1
                continue

            rep_id = a.get("replicate", a.get("rep", 0))
            row_idx = int(a.get("row_idx", 0))
            eco = str(a.get("ecosystem") or md.get("ecosystem") or "unknown")
            row_id = f"task{row_idx:03d}_rep{rep_id}_{eco}"

            seen_sigs.add(sig)

            # Build MS-Swift row
            swift_row = {
                "messages": swift_msgs,
                "tools": tools_str,
                "metadata": {
                    "task_id": a.get("task_id", task_key),
                    "row_idx": row_idx,
                    "rep": rep_id,
                    "ecosystem": eco,
                    "difficulty": a.get("difficulty", ""),
                    "variant": vtype,
                    "behavior_bucket": beh["behavior_bucket"],
                    "actual_write_calls": beh["actual_write_calls"],
                    "actual_read_calls": beh["actual_read_calls"],
                    "teacher_model": a.get("model", ""),
                    "reward": a.get("reward", 1.0),
                    "shaped_reward": a.get("shaped_reward", 1.0),
                    "turns": a.get("turns", 0),
                    "tool_calls": a.get("tool_calls", 0),
                    "err_tool_resps": err_resps,
                    "token_length": tok_len,
                    "tokenizer_mode": tokenizer_mode,
                },
            }

            if tok_len > effective_max_length:
                audit["dropped_over_max_length"] += 1
                if extended_max_length > max_length and tok_len <= effective_ext_max_length:
                    swift_extended_rows.append(swift_row)
                    audit["extended_bucket_rows"] += 1
                continue

            if kept_for_task >= max_per_task:
                audit["dropped_top_k"] += 1
                continue

            if not row_audit["has_think"]:
                audit["missing_think_rows"] += 1
            audit["total_tool_calls"] += row_audit["total_tool_calls"]
            audit["masked_tool_calls"] += row_audit["masked_tool_calls"]

            swift_rows.append(swift_row)
            for key, value in hygiene.items():
                audit[key] += value
            for key in ("required_null_rows", "required_null_calls", "optional_nulls_stripped"):
                audit[key] += nulls[key]
            audit["meta_gaming_rows"] += rank_key[0]
            audit["max_single_think_gt12k_rows"] += rank_key[1] > 12000
            openai_rows.append({
                "id": row_id,
                "reward": a.get("reward", 1.0),
                "messages": msgs,
                "tools": tools,
                "metadata": swift_row["metadata"],
            })
            kept_token_lengths.append(tok_len)
            kept_for_task += 1
            kept_tasks.add(task_key)
            kept_ecos.add(eco)
            audit["by_variant"][vtype] += 1
            audit["by_behavior_bucket"][beh["behavior_bucket"]] += 1
            audit["by_ecosystem"][eco] += 1

    audit["selected_sft_rows"] = len(swift_rows)
    audit["unique_tasks_covered"] = len(kept_tasks)
    audit["unique_ecosystems_covered"] = len(kept_ecos)
    audit["token_length_stats"] = {
        "kept_min": min(kept_token_lengths) if kept_token_lengths else 0,
        "kept_p50": _percentile(kept_token_lengths, 50),
        "kept_p90": _percentile(kept_token_lengths, 90),
        "kept_p95": _percentile(kept_token_lengths, 95),
        "kept_max": max(kept_token_lengths) if kept_token_lengths else 0,
        "kept_avg": int(sum(kept_token_lengths) / len(kept_token_lengths)) if kept_token_lengths else 0,
        "all_passing_max": max(all_passing_token_lengths) if all_passing_token_lengths else 0,
    }
    audit["by_variant"] = dict(audit["by_variant"])
    audit["by_behavior_bucket"] = dict(audit["by_behavior_bucket"])
    audit["by_ecosystem"] = dict(sorted(audit["by_ecosystem"].items()))

    return {
        "swift_rows": swift_rows,
        "swift_extended_rows": swift_extended_rows,
        "openai_rows": openai_rows,
        "all_viewer_rows": all_viewer_rows,
        "audit": audit,
    }


def load_completed_keys(
    attempts_path: Path, *, retry_api_errors: bool = False
) -> tuple[set[tuple[str, int]], dict[str, int]]:
    """Read existing attempts.jsonl for checkpoint-resumable rollout skipping.

    Returns `(completed_pairs, clean_pass_count_by_task_id)`.
    """
    completed: set[tuple[str, int]] = set()
    clean_passes: dict[str, int] = Counter()
    if not attempts_path.exists():
        return completed, clean_passes
    for line in attempts_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except Exception:
            continue
        if retry_api_errors and rec.get("termination_reason") in {"api_error", "runner_error"}:
            continue
        tid = str(rec.get("task_id") or f"row_{rec.get('row_idx')}")
        rep = int(rec.get("replicate", rec.get("rep", 0)))
        completed.add((tid, rep))
        if (
            rec.get("success") is True
            and float(rec.get("reward", 0.0)) >= 0.9999
            and rec.get("collateral_passed") is True
            and rec.get("termination_reason") == "completed"
            and not rec.get("error")
        ):
            clean_passes[tid] += 1
    return completed, clean_passes


def _split_tokens(row: dict, group_by: str) -> list[str]:
    from src.data.process_data import _family_split_tokens

    md = row.get("metadata")
    if isinstance(md, str):
        try:
            md = json.loads(md)
        except ValueError:
            md = None
    if not isinstance(md, dict):
        md = {}
    row_id = str(row.get("id") or "")
    lifecycle = md.get("lifecycle_id")
    if not lifecycle and md.get("phase_id") and row_id.endswith(f":{md['phase_id']}"):
        lifecycle = row_id.rsplit(":", 1)[0]
    tokens = _family_split_tokens(md)
    if lifecycle:
        tokens.append(f"lifecycle:{lifecycle}")
    if md.get("source_folder"):
        path = Path(md["source_folder"])
        group_path = path.parent if path.name.startswith("variant_") else path
        tokens.append(f"source:{group_path}")
    if group_by == "ecosystem":
        ecosystem = md.get("ecosystem")
        if not isinstance(ecosystem, str) or not ecosystem.strip():
            raise ValueError(f"Ecosystem validation split requires declared ecosystem for row {row_id!r}")
        tokens.append(f"ecosystem:{ecosystem.strip()}")
    return tokens or [f"row:{row_id}"]


def split_rows_by_group(
    rows: list[dict],
    *,
    val_ratio: float,
    group_by: str = "family",
    seed: int = 42,
) -> tuple[list[dict], list[dict], dict[str, Any]]:
    """Deterministically split rows into (train_rows, val_rows, stats) with zero group overlap."""
    if not 0.0 <= val_ratio < 1.0:
        raise ValueError(f"val_ratio must be in [0.0, 1.0), got {val_ratio}")
    from src.data.process_data import connected_split_groups

    keys = connected_split_groups(_split_tokens(row, group_by) for row in rows)
    grouped: dict[str, list[dict]] = {}
    for row, key in zip(rows, keys):
        grouped.setdefault(key, []).append(row)
    if not val_ratio:
        return list(rows), [], {
            "group_by": group_by, "train_rows": len(rows), "val_rows": 0,
            "train_groups": len(grouped), "val_groups": 0, "overlap_groups": 0,
        }

    group_keys = sorted(grouped.keys())
    rng = random.Random(seed)
    rng.shuffle(group_keys)

    target_val_rows = max(1, int(round(len(rows) * val_ratio)))
    val_groups: set[str] = set()
    val_count = 0
    for gk in group_keys:
        if len(val_groups) >= len(group_keys) - 1:
            break  # always keep at least one group in train
        if val_count >= target_val_rows:
            break
        val_groups.add(gk)
        val_count += len(grouped[gk])

    train_rows = [r for gk in group_keys if gk not in val_groups for r in grouped[gk]]
    val_rows = [r for gk in group_keys if gk in val_groups for r in grouped[gk]]
    stats = {
        "group_by": group_by,
        "train_rows": len(train_rows),
        "val_rows": len(val_rows),
        "train_groups": len(grouped) - len(val_groups),
        "val_groups": len(val_groups),
        "overlap_groups": 0,
    }
    return train_rows, val_rows, stats


# ---------------------------------------------------------------------------
# Subcommand 1: export-slime
# ---------------------------------------------------------------------------

def cmd_export_slime(args: argparse.Namespace) -> None:
    from src.data import process_data

    task_dirs: list[Path] = []
    if args.hard_index:
        for line in args.hard_index.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            row_diff = str(row.get("difficulty") or row.get("difficulty_tier") or "")
            if args.difficulty and row_diff.lower() != args.difficulty.lower():
                continue
            if args.ecosystems:
                eco = str(row.get("ecosystem") or "")
                if eco not in args.ecosystems:
                    continue
            src_dir = row.get("variant_dir") or row.get("task_dir") or row.get("source_dir")
            if not src_dir and row.get("task_json"):
                tp = Path(str(row["task_json"]))
                src_dir = str(tp.parents[1] if tp.parent.name.startswith("phase_") else tp.parent)
            if src_dir and Path(src_dir).is_dir():
                task_dirs.append(Path(src_dir))
    for root in args.roots or []:
        for lc in sorted(Path(root).rglob("lifecycle.json")):
            task_dirs.append(lc.parent)

    # Deduplicate while preserving order
    seen: set[str] = set()
    unique_dirs: list[Path] = []
    for d in task_dirs:
        key = str(d.resolve())
        if key not in seen:
            seen.add(key)
            unique_dirs.append(d)
    if args.max_tasks and args.max_tasks > 0:
        unique_dirs = unique_dirs[: args.max_tasks]
    if not unique_dirs:
        raise SystemExit("No task directories discovered for export-slime.")

    log = process_data.ExportLog()
    samples = process_data.load_raw_data([str(d) for d in unique_dirs])
    rows = process_data.convert_to_slime_data(
        samples,
        output_path=None,
        shuffle=False,
        seed=args.seed,
        log=log,
    )
    if args.val_ratio:
        train_rows, val_rows, split_stats = split_rows_by_group(
            rows, val_ratio=args.val_ratio, group_by=args.split_by, seed=args.seed
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    bundle_root = args.out.resolve().parent
    bundled_count = process_data.bundle_environments(rows, bundle_root)

    summary: dict[str, Any] = {
        "discovered_dirs": len(unique_dirs),
        "loaded_samples": len(samples),
        "exported_rows": len(rows),
        "bundled_env_files": bundled_count,
        "output": str(args.out),
        "counts": dict(log.counts),
    }
    outputs: list[tuple[str, str, Path, list[dict]]] = []
    if args.val_ratio:
        val_out = args.val_out or args.out.with_name(f"{args.out.stem}_val{args.out.suffix}")
        process_data._write_jsonl(args.out, train_rows, args.shuffle, args.seed)
        process_data._write_jsonl(val_out, val_rows, args.shuffle, args.seed)
        outputs.append(("slime", "train", args.out, train_rows))
        outputs.append(("slime", "val", val_out, val_rows))
        summary["val_output"] = str(val_out)
        summary["split"] = split_stats
    else:
        process_data._write_jsonl(args.out, rows, args.shuffle, args.seed)
        outputs.append(("slime", "train", args.out, rows))

    process_data.write_manifest(bundle_root / "manifest.json", samples, outputs, {"slime": log})
    print(json.dumps(summary, indent=2, ensure_ascii=False))


# ---------------------------------------------------------------------------
# Subcommand 2: rollout (checkpoint-resumable Teacher Rejection Sampling)
# ---------------------------------------------------------------------------

def _exec_tool_calls(
    tool_manager,
    tool_calls,
    valid_tools: set[str],
    client_ids: dict[str, str],
    initial_state: dict,
    session_id: str,
) -> list[dict]:
    out = []
    for tc in tool_calls:
        name = tc.function.name
        raw_args = tc.function.arguments or "{}"
        if name not in valid_tools:
            result = f"Unknown function '{name}'. Available tools: {sorted(valid_tools)}"
        else:
            try:
                arguments = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                if not isinstance(arguments, dict):
                    raise ValueError("arguments must be a JSON object")
            except Exception as exc:
                result = f"Invalid JSON in arguments for '{name}': {exc}"
            else:
                env = tool_manager.resolve_server(name)
                cid = client_ids.get(env)
                if cid is None:
                    cid = f"{env}-{session_id}"
                    tool_manager.get_or_create_client(cid, copy.deepcopy(initial_state.get(env, {})))
                    client_ids[env] = cid
                result = tool_manager.call_tool(cid, name, arguments)
        out.append({"id": tc.id, "name": name, "arguments": raw_args, "result": result})
    return out


def _maybe_configure_toolagent_root(slime_data_path: Path) -> None:
    """Auto-point TOOLAGENT_ROOT at bundled envs/ next to slime_data when not already set."""
    if os.environ.get("TOOLAGENT_ROOT"):
        return
    bundle_root = slime_data_path.resolve().parent
    if (bundle_root / "envs").is_dir():
        os.environ["TOOLAGENT_ROOT"] = str(bundle_root)


async def _run_rollout_async(args: argparse.Namespace) -> None:
    _maybe_configure_toolagent_root(args.slime_data)
    from openai import AsyncOpenAI
    from src.rewards.grade_runtime import compile_grade_fcn
    from src.tools.tool_manager import get_snapshot_tool_manager
    from src.tools.tool_schema import validate_schema_exporter_version
    from src.utils.parser import to_JSON

    slime_rows = [
        json.loads(line) for line in args.slime_data.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    completed, clean_passes = load_completed_keys(args.out, retry_api_errors=args.retry_api_errors)

    api_key = args.api_key or os.environ.get("OPENAI_API_KEY") or "EMPTY"
    client = AsyncOpenAI(base_url=args.base_url, api_key=api_key)
    managers_cache: dict[str, Any] = {}

    def get_mgr(envs_map: dict):
        key = json.dumps(envs_map, sort_keys=True)
        if key not in managers_cache:
            managers_cache[key] = get_snapshot_tool_manager(envs_map)
        return managers_cache[key]

    extra_body: dict[str, Any] = {}
    if args.thinking:
        extra_body["thinking"] = {"type": "enabled"}

    sem = asyncio.Semaphore(args.concurrency)
    write_lock = asyncio.Lock()

    pending_jobs: list[tuple[int, dict, int]] = []
    for row_idx, row in enumerate(slime_rows, 1):
        tid = str(row.get("id") or f"row_{row_idx}")
        if args.early_stop_per_task and clean_passes.get(tid, 0) >= args.early_stop_per_task:
            continue
        for rep in range(args.k):
            if (tid, rep) in completed:
                continue
            pending_jobs.append((row_idx, row, rep))

    print(
        f"[rollout] tasks={len(slime_rows)} K={args.k} already_done={len(completed)} "
        f"pending={len(pending_jobs)} model={args.model} conc={args.concurrency}",
        flush=True,
    )
    if not pending_jobs:
        return

    async def run_one(row_idx: int, row: dict, rep: int) -> None:
        tid = str(row.get("id") or f"row_{row_idx}")
        if args.early_stop_per_task and clean_passes.get(tid, 0) >= args.early_stop_per_task:
            return
        async with sem:
            if args.early_stop_per_task and clean_passes.get(tid, 0) >= args.early_stop_per_task:
                return
            t0 = time.monotonic()
            md = to_JSON(row["metadata"], force_return_dict=True)
            envs_map = md["envs"]
            env_names = list(envs_map.keys())
            initial_state = copy.deepcopy(to_JSON(md["initial_state"], force_return_dict=True))
            exporter_version = validate_schema_exporter_version(md.get("schema_exporter_version", 1))
            diff = (md.get("difficulty") or {}).get("level", "hard")
            eco = md.get("ecosystem") or (env_names[0] if env_names else "?")

            tool_manager = await asyncio.to_thread(get_mgr, envs_map)
            tool_schemas = await asyncio.to_thread(
                tool_manager.filter_tools, env_names, exporter_version=exporter_version
            )
            valid_tools = {s["function"]["name"] for s in tool_schemas}

            messages = copy.deepcopy(to_JSON(row["prompt"]))
            session_id = uuid.uuid4().hex
            client_ids: dict[str, str] = {}
            executed_trajectory: list[dict] = []
            usage_totals = {"prompt_tokens": 0, "completion_tokens": 0, "reasoning_tokens": 0}
            reasoning_chars = 0
            turns = 0
            tool_calls_total = 0
            term = "turn_budget"
            error_str = ""

            try:
                for turn in range(args.max_turns):
                    turns = turn + 1
                    req_kwargs: dict[str, Any] = {
                        "model": args.model,
                        "messages": messages,
                        "tools": tool_schemas,
                        "max_tokens": args.max_tokens,
                        "temperature": args.temperature,
                    }
                    if args.reasoning_effort:
                        req_kwargs["reasoning_effort"] = args.reasoning_effort
                    if extra_body:
                        req_kwargs["extra_body"] = extra_body

                    resp = None
                    last_exc = None
                    for attempt in range(4):
                        try:
                            resp = await client.chat.completions.create(**req_kwargs, timeout=240.0)
                            break
                        except Exception as exc:
                            last_exc = exc
                            await asyncio.sleep(3 * (attempt + 1))
                    if resp is None:
                        term = "api_error"
                        error_str = f"{type(last_exc).__name__}: {last_exc}"
                        break

                    if resp.usage:
                        usage_totals["prompt_tokens"] += int(getattr(resp.usage, "prompt_tokens", 0) or 0)
                        usage_totals["completion_tokens"] += int(getattr(resp.usage, "completion_tokens", 0) or 0)
                        det = getattr(resp.usage, "completion_tokens_details", None)
                        if det and getattr(det, "reasoning_tokens", None):
                            usage_totals["reasoning_tokens"] += int(det.reasoning_tokens)

                    choice = resp.choices[0]
                    msg = choice.message
                    content = msg.content or ""
                    rc = getattr(msg, "reasoning_content", None) or ""
                    reasoning_chars += len(rc)
                    tcs = msg.tool_calls or []

                    asst_msg: dict[str, Any] = {"role": "assistant", "content": content}
                    if rc:
                        asst_msg["reasoning_content"] = rc
                    if tcs:
                        asst_msg["tool_calls"] = [
                            {
                                "id": tc.id,
                                "type": "function",
                                "function": {"name": tc.function.name, "arguments": tc.function.arguments or "{}"},
                            }
                            for tc in tcs
                        ]
                    messages.append(asst_msg)

                    if choice.finish_reason == "length":
                        term = "length"
                        if not tcs and content.strip():
                            executed_trajectory.append({"role": "assistant", "content": visible_answer(content)})
                        break

                    if not tcs:
                        term = "completed" if choice.finish_reason in (None, "stop") else str(choice.finish_reason)
                        if content.strip():
                            executed_trajectory.append({"role": "assistant", "content": visible_answer(content)})
                        break

                    executed = await asyncio.to_thread(
                        _exec_tool_calls, tool_manager, tcs, valid_tools, client_ids, initial_state, session_id
                    )
                    tool_calls_total += len(executed)
                    executed_trajectory.extend([
                        {"role": "assistant", "tools": [{"name": e["name"], "arguments": e["arguments"]} for e in executed]},
                        {"role": "tool", "tools": [{"name": e["name"], "result": e["result"]} for e in executed]},
                    ])
                    for e in executed:
                        res_str = e["result"] if isinstance(e["result"], str) else json.dumps(e["result"], ensure_ascii=False)
                        messages.append({"role": "tool", "tool_call_id": e["id"], "content": res_str})

                final_state = copy.deepcopy(initial_state)
                for env, cid in client_ids.items():
                    final_state[env] = await asyncio.to_thread(tool_manager.get_config, cid)

                grade_fcn = compile_grade_fcn(md["grade_fcn"], execution_timeout=10.0)
                report = grade_fcn.evaluate(
                    executed_trajectory, initial_state, final_state, include_final_reply=True
                )
                grade_dict = report.to_dict()
            except Exception as exc:
                term = "runner_error"
                error_str = f"{type(exc).__name__}: {exc}"
                grade_dict = {"reward": 0.0, "shaped_reward": 0.0, "success": False, "error": error_str}
            finally:
                for cid in client_ids.values():
                    try:
                        await asyncio.to_thread(tool_manager.close_client, cid)
                    except Exception:
                        pass

            elapsed = round(time.monotonic() - t0, 1)
            record = {
                "model": args.model,
                "row_idx": row_idx,
                "task_id": tid,
                "ecosystem": eco,
                "difficulty": diff,
                "replicate": rep,
                "termination_reason": term,
                "turns": turns,
                "tool_calls": tool_calls_total,
                "err_tool_resps": count_tool_response_errors(messages),
                "elapsed_s": elapsed,
                "reasoning_chars": reasoning_chars,
                "usage": usage_totals,
                "reward": grade_dict.get("reward", 0.0),
                "shaped_reward": grade_dict.get("shaped_reward", 0.0),
                "success": bool(grade_dict.get("success", False)),
                "collateral_passed": (grade_dict.get("collateral") or {}).get("passed", True),
                "failed_constraints": [c["id"] for c in grade_dict.get("constraints", []) if not c.get("passed")],
                "failed_subgoals": [s["id"] for s in grade_dict.get("subgoals", []) if not s.get("passed")],
                "delivery": grade_dict.get("delivery"),
                "error": error_str or grade_dict.get("error", ""),
                "grade_report": grade_dict,
                "messages": messages,
                "executed_trajectory": executed_trajectory,
            }
            async with write_lock:
                with args.out.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(record, ensure_ascii=False) + "\n")
                if (
                    record["success"]
                    and float(record["reward"]) >= 0.9999
                    and record["collateral_passed"]
                    and record["termination_reason"] == "completed"
                    and not record["error"]
                ):
                    clean_passes[tid] = clean_passes.get(tid, 0) + 1
            print(
                f"[{args.model[:24]:24s}] #{row_idx:03d} {eco[:20]:20s} ({diff:4s}) rep={rep} | "
                f"rew={record['reward']:.3f} succ={int(record['success'])} col={int(record['collateral_passed'])} "
                f"errs={record['err_tool_resps']} | turns={turns:2d} calls={tool_calls_total:2d} | {elapsed:5.1f}s | {term}",
                flush=True,
            )

    await asyncio.gather(*(run_one(i, r, rep) for i, r, rep in pending_jobs))


def cmd_rollout(args: argparse.Namespace) -> None:
    asyncio.run(_run_rollout_async(args))


# ---------------------------------------------------------------------------
# Subcommand 3: build-sft
# ---------------------------------------------------------------------------

def cmd_build_sft(args: argparse.Namespace) -> None:
    _maybe_configure_toolagent_root(args.slime_data)
    from src.tools.tool_manager import get_snapshot_tool_manager
    from src.tools.tool_schema import validate_schema_exporter_version
    from src.utils.parser import to_JSON

    slime_rows = [
        json.loads(line) for line in args.slime_data.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    attempts = [
        json.loads(line) for line in args.attempts.read_text(encoding="utf-8").splitlines() if line.strip()
    ]

    tool_cache: dict[str, list[dict]] = {}

    def get_tools_for_row(row: dict) -> list[dict]:
        md = to_JSON(row["metadata"], force_return_dict=True)
        envs_map = md["envs"]
        key = json.dumps(envs_map, sort_keys=True)
        if key not in tool_cache:
            mgr = get_snapshot_tool_manager(envs_map)
            ev = validate_schema_exporter_version(md.get("schema_exporter_version", 1))
            tool_cache[key] = mgr.filter_tools(list(envs_map.keys()), exporter_version=ev)
        return tool_cache[key]

    token_counter, tokenizer_mode = build_token_length_counter(
        args.tokenizer_path,
        use_swift_template=args.use_swift_template,
        agent_template=args.agent_template,
    )
    margin_arg = None if args.length_margin < 0 else args.length_margin
    result = build_sft_dataset(
        slime_rows,
        attempts,
        get_tools_for_row,
        max_per_task=args.max_per_task,
        null_policy=args.null_policy,
        max_tool_errors=args.max_tool_errors,
        max_length=args.max_length,
        extended_max_length=args.extended_max_length,
        length_margin=margin_arg,
        mask_errored_tool_calls=not args.no_mask_errored_tool_calls,
        strip_tool_turn_text=args.strip_tool_turn_text,
        mask_all_error_turn_think=args.mask_all_error_turn_think,
        max_single_think_chars=args.max_single_think_chars,
        require_think=not args.allow_no_think,
        require_completed=not args.allow_non_completed,
        token_counter=token_counter,
        tokenizer_mode=tokenizer_mode,
    )

    args.out_dir.mkdir(parents=True, exist_ok=True)

    def _write_jsonl(path: Path, rows: list[dict]) -> None:
        path.write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + ("\n" if rows else ""),
            encoding="utf-8",
        )

    _write_jsonl(args.out_dir / "sft_swift.jsonl", result["swift_rows"])
    if result["swift_extended_rows"] or (args.out_dir / "sft_swift_extended.jsonl").exists():
        _write_jsonl(args.out_dir / "sft_swift_extended.jsonl", result["swift_extended_rows"])
    _write_jsonl(args.out_dir / "sft_openai.jsonl", result["openai_rows"])
    _write_jsonl(args.out_dir / "all_attempts_viewer.jsonl", result["all_viewer_rows"])
    report = json.dumps(result["audit"], indent=2, ensure_ascii=False) + "\n"
    for filename in ("sft_audit_report.json", "sft_stats.json"):
        (args.out_dir / filename).write_text(report, encoding="utf-8")
    print(json.dumps(result["audit"], indent=2, ensure_ascii=False))


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Closed-book Teacher SFT pipeline for EnvFactoryv2 (MS-Swift Agent Format)")
    sub = ap.add_subparsers(dest="command", required=True)

    p_exp = sub.add_parser("export-slime", help="Export qualified task directories into bundled Slime RL JSONL")
    p_exp.add_argument("--hard-index", type=Path, help="Path to hard_only_qualified_tasks_and_trajectories.jsonl")
    p_exp.add_argument("--roots", type=Path, nargs="*", help="Root output directories to scan for lifecycle.json")
    p_exp.add_argument("--env-config", type=Path, default=REPO_ROOT / "configs/environment_config.json")
    p_exp.add_argument("--difficulty", type=str, default=None)
    p_exp.add_argument("--ecosystems", type=str, nargs="*", default=None)
    p_exp.add_argument("--max-tasks", type=int, default=0)
    p_exp.add_argument("--shuffle", action="store_true")
    p_exp.add_argument("--seed", type=int, default=42)
    p_exp.add_argument("--val-ratio", type=float, default=0.0, help="Optional leakage-free validation split ratio (0.0 disables)")
    p_exp.add_argument("--split-by", choices=["family", "ecosystem"], default="family")
    p_exp.add_argument("--val-out", type=Path, default=None)
    p_exp.add_argument("--out", type=Path, required=True)
    p_exp.set_defaults(func=cmd_export_slime)

    p_roll = sub.add_parser("rollout", help="Checkpoint-resumable closed-book Teacher Rejection Sampling")
    p_roll.add_argument("--slime-data", type=Path, required=True)
    p_roll.add_argument("--out", type=Path, required=True)
    p_roll.add_argument("--base-url", type=str, required=True)
    p_roll.add_argument("--api-key", type=str, default="")
    p_roll.add_argument("--model", type=str, default="deepseek_v41_flash_1017_B200_32card")
    p_roll.add_argument("--k", type=int, default=2)
    p_roll.add_argument("--concurrency", type=int, default=3)
    p_roll.add_argument("--max-turns", type=int, default=35)
    p_roll.add_argument("--max-tokens", type=int, default=16384)
    p_roll.add_argument("--temperature", type=float, default=1.0)
    p_roll.add_argument("--thinking", action="store_true", default=True)
    p_roll.add_argument("--no-thinking", dest="thinking", action="store_false")
    p_roll.add_argument("--reasoning-effort", type=str, default=None)
    p_roll.add_argument("--early-stop-per-task", type=int, default=0)
    p_roll.add_argument("--retry-api-errors", action="store_true")
    p_roll.set_defaults(func=cmd_rollout)

    p_sft = sub.add_parser("build-sft", help="Filter, tokenize, convert, and audit Teacher rollouts into MS-Swift SFT")
    p_sft.add_argument("--slime-data", type=Path, required=True)
    p_sft.add_argument("--attempts", type=Path, required=True)
    p_sft.add_argument("--out-dir", type=Path, required=True)
    p_sft.add_argument("--max-per-task", type=int, default=2)
    p_sft.add_argument("--null-policy", choices=NULL_POLICIES, default="strip-optional")
    p_sft.add_argument("--max-tool-errors", type=int, default=2)
    p_sft.add_argument("--max-length", type=int, default=65536)
    p_sft.add_argument("--extended-max-length", type=int, default=98304)
    p_sft.add_argument("--length-margin", type=int, default=-1, help="Safety token margin below max-length (-1 = auto: 0 for swift_template_exact, else min(2048, max_length//16))")
    p_sft.add_argument("--tokenizer-path", type=Path, default=None)
    p_sft.add_argument("--use-swift-template", action="store_true", help="Encode via MS-Swift get_template().encode() for exact training token count")
    p_sft.add_argument("--agent-template", type=str, default="qwen3_5")
    p_sft.add_argument("--no-mask-errored-tool-calls", action="store_true")
    add_tool_turn_options(p_sft)
    p_sft.add_argument("--max-single-think-chars", type=int, default=0)
    p_sft.add_argument("--allow-no-think", action="store_true")
    p_sft.add_argument("--allow-non-completed", action="store_true")
    p_sft.set_defaults(func=cmd_build_sft)

    return ap


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
