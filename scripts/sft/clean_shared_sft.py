#!/usr/bin/env python3
"""Curate text MS-Swift agent JSONL. Null counts cover all calls; error counts
cover calls after the last user message (including masked errors). 'after'
counts describe emitted rows, not all candidates surviving an individual gate.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter, defaultdict
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryFile

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.sft import build_teacher_sft as sft
from src.data.sft_contract import mask_history


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", required=True, type=Path)
    p.add_argument("--out-dir", required=True, type=Path)
    p.add_argument("--null-policy", choices=sft.NULL_POLICIES, default="keep",
                   help=sft.NULL_POLICY_HELP)
    for positive, negative, dest in [
        ("drop-reference", "keep-reference", "drop_reference"),
        ("require-think", "allow-no-think", "require_think"),
        ("drop-schema-errors", "keep-schema-errors", "drop_schema_errors"),
    ]:
        g = p.add_mutually_exclusive_group()
        g.add_argument("--" + positive, dest=dest, action="store_true")
        g.add_argument("--" + negative, dest=dest, action="store_false")
        p.set_defaults(**{dest: True})
    p.add_argument("--error-policy", choices=("mask", "drop"), default="drop")
    sft.add_tool_turn_options(p)
    p.add_argument("--max-tool-errors", type=int, default=0)
    p.add_argument("--max-length", type=int, default=65536)
    p.add_argument("--length-margin", type=int, help="Default: 2048 with piecewise HF tokenization, else 0")
    p.add_argument("--tokenizer-path", type=Path)
    p.add_argument("--use-swift-template", action="store_true", help="Measure exact Swift training tokens")
    p.add_argument("--max-single-think-chars", type=int, default=0)
    p.add_argument("--mask-long-think-chars", type=int, default=0, help="Set loss=False on standalone <think> blocks exceeding N chars (0=disabled)")
    p.add_argument("--drop-meta-gaming", action="store_true")
    p.add_argument("--max-per-phase", type=int, default=1)
    p.add_argument("--max-phases-per-lifecycle", type=int, default=2)
    p.add_argument("--normalize-system-prompt", action="store_true")
    return p


def pair_errors(messages, mask):
    """Swift flattened batches pair by position. Never unmask past phases or ambiguous batches."""
    start = sft.current_phase_start(messages)
    errors = calls = supervised_errors = 0
    valid = True
    i = start
    while i < len(messages):
        if messages[i]["role"] != "tool_call":
            valid &= messages[i]["role"] != "tool_response"
            i += 1
            continue
        first = i
        while i < len(messages) and messages[i]["role"] == "tool_call":
            i += 1
        mid = i
        while i < len(messages) and messages[i]["role"] == "tool_response":
            i += 1
        calls += mid - first
        flags = [sft.is_error_tool_response(m["content"]) for m in messages[mid:i]]
        errors += sum(flags)
        if mid - first != len(flags):
            valid = False
        else:
            repair_batch = mask and any(flags)
            for call, failed in zip(messages[first:mid], flags):
                supervised_errors += failed and call.get("loss") is not False
                if repair_batch:
                    call["loss"] = False  # ms-swift merges the group into one loss span.
    return errors, calls, valid, supervised_errors


def clean_tool_turns(messages, *, strip_tool_turn_text: bool, mask_all_error_turn_think: bool) -> Counter:
    stats = Counter()
    start = sft.current_phase_start(messages)
    cleaned = []
    i = start
    while i < len(messages):
        first = i
        while i < len(messages) and messages[i]["role"] == "assistant":
            i += 1
        mid = i
        while i < len(messages) and messages[i]["role"] == "tool_call":
            i += 1
        calls = messages[mid:i]
        end = i
        while end < len(messages) and messages[end]["role"] == "tool_response":
            end += 1
        responses = messages[i:end]
        mask = mask_all_error_turn_think and bool(calls) and (
            len(responses) != len(calls)
            or all(
                sft.is_error_tool_response(m["content"]) or sft.is_malformed_tool_response(m["content"])
                for m in responses
            )
        )
        for msg in messages[first:mid]:
            if calls and strip_tool_turn_text:
                content = msg["content"]
                blocks = sft.COMPLETE_THINK.findall(content)
                visible = sft.COMPLETE_THINK.sub("", content).strip()
                if visible:
                    stats["stripped_tool_turn_texts"] += 1
                if not blocks:
                    continue
                if visible:
                    msg["content"] = "\n".join(blocks) + "\n"
            if mask and msg.get("loss") is not False:
                msg["loss"] = False
                if sft.THINK_BLOCK.search(msg["content"]):
                    stats["masked_all_error_turn_thinks"] += 1
            cleaned.append(msg)
        cleaned.extend(calls)
        cleaned.extend(responses)
        i = end
        # Responses and any other roles separate assistant/call runs.
        while i < len(messages) and messages[i]["role"] not in ("assistant", "tool_call"):
            cleaned.append(messages[i])
            i += 1
    messages[start:] = cleaned
    return stats


def decode_row(line):
    row = sft.loads_strict(line)
    if not isinstance(row, dict):
        raise ValueError("expected object")
    msgs = row.get("messages")
    if not isinstance(msgs, list) or not all(isinstance(m, dict) and isinstance(m.get("role"), str)
                                            and isinstance(m.get("content"), str) for m in msgs):
        raise ValueError("expected Swift text messages")
    raw = row.get("tools", [])
    tools = sft.loads_strict(raw) if isinstance(raw, str) else raw
    if not isinstance(tools, list):
        raise ValueError("expected list of tools")
    schemas = {}
    for tool in tools:
        if isinstance(tool, str):
            tool = json.loads(tool)
        fn = tool.get("function", tool)
        name = fn["name"]
        params = fn.get("parameters", {})
        if (not isinstance(name, str) or name in schemas or not isinstance(params, dict)
                or not isinstance(params.get("required", []), list)
                or not all(isinstance(k, str) for k in params.get("required", []))
                or not isinstance(params.get("properties", {}), dict)):
            raise ValueError("invalid or ambiguous tool schema")
        schemas[name] = {"function": fn}
    if not isinstance(row.get("metadata", {}), dict):
        raise ValueError("expected metadata object")
    return row, tools, schemas, raw if isinstance(raw, str) else json.dumps(tools, ensure_ascii=False)


def clean(args):
    count, mode = sft.build_token_length_counter(args.tokenizer_path, use_swift_template=args.use_swift_template)
    margin = args.length_margin if args.length_margin is not None else (2048 if mode.startswith("hf_piecewise_est") else 0)
    if (min(args.max_per_phase, args.max_phases_per_lifecycle) < 1 or
            min(margin, args.max_tool_errors, args.max_single_think_chars, args.mask_long_think_chars) < 0 or margin >= args.max_length):
        raise ValueError("invalid limits: need positive quotas and max_length > margin >= 0")
    out = args.out_dir
    names = ["train_clean.jsonl", "train_clean_hard.jsonl", "train_clean_easy.jsonl", "clean_stats.json"]
    if any(args.input.resolve() == (out / name).resolve() for name in names):
        raise ValueError("input would be overwritten")
    out.mkdir(parents=True, exist_ok=True)
    before, after, drops = Counter(), Counter(), Counter()
    groups_before, groups_after = set(), set()
    candidates = []
    has_split = False
    # Keep the corpus on disk; sort only compact rank/offset records.
    with TemporaryFile(dir=out) as spool, args.input.open(encoding="utf8") as src:
        for lineno, line in enumerate(src, 1):
            if not line.strip():
                continue
            before["rows"] += 1
            try:
                row, tools, schemas, tool_text = decode_row(line)
            except (ValueError, TypeError, AttributeError, KeyError):
                drops["invalid_input"] += 1
                continue
            md = row.get("metadata", {})
            split = md.get("reward_split")
            has_split |= split is not None
            reward = split.get("student_reward") if isinstance(split, dict) else md.get("student_reward")
            bucket = None
            if split is not None and isinstance(reward, (float, int)):
                bucket = "hard" if reward < 0.2 else "easy" if reward > 0.8 else None
            msgs = row["messages"]
            if args.batch_mask == "upstream":
                mask_history(msgs)
            life, phase = md.get("lifecycle_id"), md.get("phase")
            group = (str(life), str(phase)) if life is not None and phase is not None else None
            if group is not None:
                groups_before.add(group)
            raw_blocks, raw_longest, raw_meta = sft.reasoning_metrics(msgs)
            raw_leaked = any(
                pat.search(m["content"])
                for m in msgs if m["role"] == "assistant"
                for pat in sft.LEAK_PATTERNS
            )
            strip_all = args.null_policy == "strip-all-nullable"
            raw_nulls = sft.apply_null_policy(msgs, schemas, "keep") if strip_all else None
            metrics = sft.apply_null_policy(msgs, schemas, args.null_policy)
            errors, calls, paired, supervised_errors = pair_errors(msgs, args.error_policy == "mask")
            metrics.update(clean_tool_turns(msgs, strip_tool_turn_text=args.strip_tool_turn_text,
                                            mask_all_error_turn_think=args.mask_all_error_turn_think))
            if paired and args.batch_mask == "upstream" and args.mask_all_error_turn_think:
                try:
                    metrics.update(sft.mask_call_batches(msgs))
                except (TypeError, ValueError):
                    paired = False
            metrics["masked_long_thinks"] = sft.mask_long_thinks(msgs, args.mask_long_think_chars)
            metrics.update(dict(meta_gaming_rows=int(raw_meta), max_think_gt12k_rows=int(raw_longest > 12000),
                                error_calls=errors, supervised_error_calls=supervised_errors,
                                current_phase_calls=calls, no_think_rows=int(not raw_blocks),
                                reference_rows=int(md.get("trajectory_source") == "reference")))
            before.update(metrics if raw_nulls is None else {**metrics, **raw_nulls})
            blocks, longest, meta = sft.reasoning_metrics(msgs)
            metrics["meta_gaming_rows"] = int(meta)
            metrics["max_think_gt12k_rows"] = int(longest > 12000)
            metrics["no_think_rows"] = int(not blocks)
            audit = sft.audit_swift_row(str(lineno), msgs, schemas,
                                        allow_omitted_nullable_required=args.null_policy == "strip-all-nullable")
            reason = next((label for condition, label in [
                (args.drop_reference and metrics["reference_rows"], "reference"),
                (args.require_think and not blocks, "missing_think"),
                (args.drop_schema_errors and (raw_leaked or not audit["passed"] or not paired), "audit_failed"),
                (sft.blocks_null_policy(metrics, args.null_policy), "null_policy"),
                (args.error_policy == "drop" and errors > args.max_tool_errors, "tool_errors"),
                (args.drop_meta_gaming and meta, "meta_gaming"),
                (args.max_single_think_chars and longest > args.max_single_think_chars, "long_think"),
            ] if condition), None)
            if reason:
                drops[reason] += 1
                continue
            if args.normalize_system_prompt:
                for msg in msgs:
                    if msg["role"] == "system":
                        msg["content"] = msg["content"].replace("provide complete, valid parameters",
                            "provide valid parameters for all required arguments and omit unused optional arguments")
            length = count(msgs, tools, tool_text)
            if length > args.max_length - margin:
                drops["length"] += 1
                continue
            if audit["passed"]:
                row.setdefault("metadata", {}).update(
                    **sft.phase_behavior(msgs), token_length=length, tokenizer_mode=mode,
                    sft_tool_serialization={"policy": "json-literals-v1", "backend": "ms-swift-native"},
                )
            data = json.dumps(row, ensure_ascii=False, allow_nan=False).encode() + b"\n"
            rank = (meta, errors, longest, calls, length, hashlib.sha256(data).digest())
            metrics["optional_nulls"] -= metrics["optional_nulls_stripped"]
            if args.error_policy == "mask" or (args.batch_mask == "upstream" and args.mask_all_error_turn_think):
                metrics["supervised_error_calls"] = 0
                supervised = sft.apply_null_policy(msgs, schemas, "keep")
                for key in ("supervised_optional_nulls", "supervised_required_nulls"):
                    metrics[key] = supervised[key]
            elif args.null_policy != "keep":
                metrics["supervised_optional_nulls"] = 0
            candidates.append((rank, spool.tell(), group, bucket, metrics))
            spool.write(data)

        phase_counts, phases = Counter(), defaultdict(set)
        with ExitStack() as stack:
            files = {key: stack.enter_context((out / name).open("wb"))
                     for key, name in zip(("all", "hard", "easy"), names) if key == "all" or has_split}
            for _, offset, group, bucket, metrics in sorted(candidates, key=lambda c: c[0]):
                if group is not None:
                    life, phase = group
                    if phase_counts[group] >= args.max_per_phase:
                        drops["phase_cap"] += 1
                        continue
                    if phase not in phases[life] and len(phases[life]) >= args.max_phases_per_lifecycle:
                        drops["lifecycle_cap"] += 1
                        continue
                    phase_counts[group] += 1
                    phases[life].add(phase)
                    groups_after.add(group)
                spool.seek(offset)
                line = spool.readline()
                files["all"].write(line)
                if bucket:
                    files[bucket].write(line)
                    after[bucket + "_rows"] += 1
                after.update(metrics)
                after["rows"] += 1
        if not has_split:
            for name in names[1:3]:
                (out / name).unlink(missing_ok=True)
    for totals, groups in ((before, groups_before), (after, groups_after)):
        totals["unique_phases"] = len(groups)
        totals["unique_lifecycles"] = len({life for life, _ in groups})
        for key in ("rows", "optional_nulls", "optional_nulls_stripped", "required_nulls", "required_null_rows",
                    "required_null_calls", "nullable_required_nulls_stripped", "nested_null_tcs", "literal_None_str_tcs", "error_calls",
                    "meta_gaming_rows", "max_think_gt12k_rows", "stripped_tool_turn_texts",
                    "masked_all_error_turn_thinks", "masked_long_thinks"):
            totals.setdefault(key, 0)
    stats = dict(before=before, after=after, dropped=drops, tokenizer_mode=mode, length_margin=margin,
                 options={k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()},
                 optional_nulls_stripped=after["optional_nulls_stripped"],
                 nullable_required_nulls_stripped=after["nullable_required_nulls_stripped"],
                 stripped_tool_turn_texts=after["stripped_tool_turn_texts"],
                 masked_all_error_turn_thinks=after["masked_all_error_turn_thinks"],
                 masked_long_thinks=after["masked_long_thinks"],
                 required_null_rows_remaining=after["required_null_rows"],
                 required_null_calls_remaining=after["required_null_calls"],
                 nested_null_tcs=after["nested_null_tcs"], literal_None_str_tcs=after["literal_None_str_tcs"],
                 error_calls_before=before["error_calls"], error_calls_after=after["error_calls"],
                 meta_gaming_rows=after["meta_gaming_rows"], max_think_gt12k_rows=after["max_think_gt12k_rows"])
    (out / names[-1]).write_text(json.dumps(stats, indent=2) + "\n", encoding="utf8")
    return stats


if __name__ == "__main__":
    print(json.dumps(clean(parser().parse_args()), indent=2))
