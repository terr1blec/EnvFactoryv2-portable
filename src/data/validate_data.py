"""Validate packaged Swift SFT and Slime RL JSONL files without executing tools."""

import argparse
from collections import Counter
from functools import lru_cache
import hashlib
import itertools
import math
import json
from pathlib import Path
import sys

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from referencing import Registry
from referencing.exceptions import Unresolvable

from src.data.discovery import validate_protocol
from src.tools.discovery import PROTOCOL, TOOLS
from src.utils.strict_json import parse_json
from src.data.sft_messages import (
    current_thinking_issue, failed_tool_result, has_supervised_final_reply,
    is_empty_thinking_wrapper, reasoning_and_content, text_defects,
)
from src.data.tool_name_styles import (
    TOOL_NAME_STYLE_GRANULARITIES,
    TOOL_NAME_STYLE_POLICIES,
    TOOL_NAME_STYLES,
    VALID_TOOL_NAME_RE,
    style_assignment_key,
    validate_normalized_style_weights,
    validate_style_metadata,
)
from src.utils.hashing import sha256_json

TOOL_PROTOCOLS = ("direct", PROTOCOL)
HIERARCHICAL_TOOL_NAMES = {tool["function"]["name"] for tool in TOOLS}



def require(condition, message):
    if not condition:
        raise ValueError(message)


def fingerprint(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode()).digest()


def file_sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class Report:
    def __init__(self, limit):
        self.limit = limit
        self.issues = Counter()
        self.examples = Counter()
        self.stats = Counter()

    def issue(self, level, code, location, detail):
        key = (level, code)
        self.issues[key] += 1
        if self.examples[level] < self.limit:
            print(f"{level.upper()} {code} {location}  {detail}")
            self.examples[level] += 1

    def finish(self):
        for name, count in sorted(self.stats.items()):
            print(f"{name}: {count}")
        for (level, code), count in sorted(self.issues.items()):
            print(f"{level} {code}: {count}")
        errors = sum(count for (level, _), count in self.issues.items() if level == "error")
        warnings = sum(count for (level, _), count in self.issues.items() if level == "warning")
        print(f"Validation {'failed' if errors else 'passed'} ({errors} errors, {warnings} warnings)")
        return int(bool(errors))

    def summary(self):
        return {
            "errors": sum(n for (level, _), n in self.issues.items() if level == "error"),
            "warnings": sum(n for (level, _), n in self.issues.items() if level == "warning"),
            "stats": dict(self.stats),
            "issues": {f"{level}:{code}": n for (level, code), n in self.issues.items()},
        }


def read_rows(path, report):
    try:
        with path.open("rb") as stream:
            for number, line in enumerate(stream, 1):
                try:
                    row = parse_json(line.decode("utf-8"))
                    require(isinstance(row, dict), "expected a JSON object")
                    yield number, row
                except (ValueError, RecursionError) as error:
                    report.issue("error", "jsonl", f"{path}:{number}", str(error))
    except OSError as error:
        report.issue("error", "file", path, str(error))


@lru_cache(maxsize=128)
def tool_menu(encoded):
    from src.tools.tool_schema import normalize_schema_for_validation

    tools = parse_json(encoded)
    require(isinstance(tools, list) and tools, "tools must encode a nonempty list")
    validators = {}
    seen_lower = {}
    for entry in tools:
        require(isinstance(entry, dict) and entry.get("type") == "function",
                "expected a function tool definition")
        tool = entry.get("function")
        require(isinstance(tool, dict), "expected a function object")
        name = tool.get("name")
        require(isinstance(name, str) and name and name not in validators,
                "expected a nonempty, unique tool name")
        require(VALID_TOOL_NAME_RE.fullmatch(name) is not None,
                f"tool name contains invalid characters: {name!r}")
        low = name.lower()
        require(low not in seen_lower,
                f"case-fold duplicate tool names: {seen_lower.get(low)!r} and {name!r}")
        seen_lower[low] = name
        schema = tool.get("parameters")
        require(isinstance(schema, dict), f"{name} parameters must be a schema object")
        # Match export-time Optional/nullable semantics without changing the menu.
        schema = normalize_schema_for_validation(schema)
        # Python tool methods have named kwargs, never arbitrary top-level kwargs.
        if isinstance(schema.get("properties"), dict):
            schema["additionalProperties"] = False
        try:
            Draft202012Validator.check_schema(schema)
        except SchemaError as error:
            raise ValueError(f"{name} has invalid parameters schema at {error.json_path}: {error.message}") from error
        # Permit local references only; external schemas are never fetched.
        validators[name] = Draft202012Validator(schema, registry=Registry())
    return validators


def read_call(call, *, allow_encoded_args=False):
    require(isinstance(call, dict), "expected a tool call object")
    name, args = call.get("name"), call.get("arguments")
    require(isinstance(name, str) and name, "expected a nonempty tool name")
    if allow_encoded_args and isinstance(args, str):
        args = parse_json(args)
    require(isinstance(args, dict), f"{name} arguments must be a JSON object")
    return name, args


def validate_messages(messages, roles, final_role):
    require(isinstance(messages, list) and messages, "expected a nonempty message list")
    for message in messages:
        require(isinstance(message, dict) and isinstance(message.get("role"), str)
                and message["role"] in roles and isinstance(message.get("content"), str),
                "invalid message role or content")
    require(messages[0]["role"] == "system" and messages[-1]["role"] == final_role
            and any(message["role"] == "user" for message in messages),
            f"expected an opening system message, a user message and a final {final_role} message")


def duplicates(groups, report, path, code, level):
    for lines in groups.values():
        if len(lines) > 1:
            report.stats[f"{code} extra rows"] += len(lines) - 1
            examples = ", ".join(str(line) for line in lines[:8])
            report.issue(level, code, path, f"{len(lines)} matching rows, starting at {examples}")
    report.stats.setdefault(f"{code} extra rows", 0)


def validate_sft(path, report, *, sft_format="swift", audit_rows=None, sft_schema=None,
                 reasoning_loss_weight=None, reasoning_weight_policy=None, style_options=None):
    exact, names = {}, {}
    canonical_exact, canonical_names = {}, {}
    for number, row in read_rows(path, report):
        report.stats["SFT rows"] += 1
        location = f"{path}:{number}"
        try:
            metadata = row.get("metadata")
            if audit_rows is not None:
                audit_number, audit = next(audit_rows, (None, {}))
                require(audit_number == number, "Missing or misaligned SFT audit row")
                metadata = audit.get("metadata")
            require(isinstance(row.get("tools"), str), "tools must be a JSON string")
            if sft_format == "swift":
                require(set(row) == {"messages", "tools"}, "Swift rows must contain only messages and tools")
            validators = tool_menu(row["tools"])
            messages = row.get("messages")
            validate_messages(messages, {"system", "user", "assistant", "tool_call", "tool_response"}, "assistant")
            policy_meta = metadata.get("reasoning_loss_policy") if isinstance(metadata, dict) else None
            row_policy = policy_meta.get("policy") if isinstance(policy_meta, dict) else None
            if reasoning_weight_policy is not None and row_policy is not None:
                require(row_policy == reasoning_weight_policy,
                        "row reasoning weight policy conflicts with package policy")
            effective_policy = reasoning_weight_policy or row_policy or "constant"
            dynamic_policy = effective_policy == "dynamic_cap_v2"
            dynamic_w0 = None
            if dynamic_policy:
                require(isinstance(policy_meta, dict),
                        "dynamic SFT rows require reasoning_loss_policy metadata")
                config = policy_meta.get("config") if isinstance(policy_meta.get("config"), dict) else {}
                dynamic_w0 = config.get("w0", config.get("weight"))
                require(type(dynamic_w0) in (int, float) and dynamic_w0 > 0,
                        "dynamic reasoning policy requires a positive w0")
                if reasoning_loss_weight is not None:
                    require(float(dynamic_w0) == float(reasoning_loss_weight),
                            "row reasoning weight conflicts with package policy")
            validation = metadata.get("sft_validation") if isinstance(metadata, dict) else None
            current_start = (validation.get("current_message_start")
                             if isinstance(validation, dict) else None)
            if sft_schema == "reasoning-action":
                require(isinstance(validation, dict),
                        "reasoning-action SFT requires sft_validation metadata")
                require(type(current_start) is int and 0 <= current_start < len(messages),
                        "reasoning-action SFT requires a valid current_message_start boundary")
                current = messages[current_start:]
                require(any(message["role"] == "assistant"
                            and (message.get("loss") is True
                                 or reasoning_loss_weight == 0
                                 or (dynamic_policy
                                     and message.get("loss") is False
                                     and message.get("loss_scale") == 0.0))
                            and reasoning_and_content(message)[0]
                            for message in current),
                        "reasoning-action SFT requires supervised current reasoning")
                require(any(message["role"] == "tool_call" and message.get("loss") is True
                            for message in current),
                        "reasoning-action SFT requires a supervised current tool call")
            if current_start is not None:
                require(type(current_start) is int and 0 <= current_start < len(messages),
                        "invalid current_message_start boundary")
                issue = current_thinking_issue(messages, current_start)
                require(issue is None, issue)
            try:
                validate_protocol(row, metadata)
            except (KeyError, TypeError, AttributeError, SchemaError, Unresolvable) as error:
                raise ValueError(f"Invalid discovery contract or message: {error}") from error
            style_meta = metadata.get("sft_tool_name_style") if isinstance(metadata, dict) else None
            style_inverse = None
            selection = None
            selection_sig = None
            if style_meta is not None:
                selection = metadata.get("sft_selection")
                selection_sig = selection.get("tool_call_sha256") if isinstance(selection, dict) else None
                style_key = style_assignment_key(
                    style_meta.get("granularity") if isinstance(style_meta, dict) else None,
                    lifecycle_id=metadata.get("lifecycle_id"),
                    phase=metadata.get("phase"),
                    canonical_sha256=selection_sig,
                )
                validate_style_metadata(
                    style_meta, menu_names=set(validators), messages=messages,
                    expected_config=style_options, style_key=style_key,
                )
                style_inverse = {rendered: canonical for canonical, rendered in style_meta["name_map"].items()}
                report.stats[f"SFT tool_name_style:{style_meta['style']}"] += 1
            require(messages[-1].get("loss") is True and has_supervised_final_reply(messages),
                    "final assistant reply must have visible content and carry loss")
            context = ""  # Prompts and tool responses: text the model may legitimately quote.
            for index, message in enumerate(messages, 1):
                require(("loss" not in message and message["role"] not in {"assistant", "tool_call"})
                        or type(message.get("loss")) is bool, "expected boolean loss")
                scale = message.get("loss_scale", 1)
                require(type(scale) in (int, float) and math.isfinite(scale) and scale >= 0,
                        f"message {index}: invalid loss_scale")
                if message["role"] in {"assistant", "tool_call"}:
                    thought, rest = reasoning_and_content(message)
                    is_reasoning = message["role"] == "assistant" and bool(thought)
                    is_empty_think = is_empty_thinking_wrapper(message)
                    if is_empty_think and dynamic_policy:
                        require(message.get("loss") is False and "loss_scale" in message and scale == 0.0,
                                f"message {index}: dynamic empty thinking wrapper requires loss=false and loss_scale=0")
                    elif not is_reasoning:
                        require(scale == 1,
                                f"message {index}: only reasoning may use a non-unit loss_scale")
                    elif dynamic_policy:
                        require(not rest.strip(),
                                f"message {index}: only reasoning may use a non-unit loss_scale")
                        require("loss_scale" in message,
                                f"message {index}: dynamic reasoning requires explicit loss_scale")
                        if message.get("loss") is True:
                            require(0 < scale <= dynamic_w0,
                                    f"message {index}: dynamic reasoning loss_scale must be in (0, w0]")
                        else:
                            require(scale == 0.0,
                                    f"message {index}: dynamic masked reasoning requires loss_scale 0")
                    elif scale != 1:
                        require(not rest.strip(),
                                f"message {index}: only reasoning may use a non-unit loss_scale")
                        require(scale > 0 or message["loss"] is False,
                                f"message {index}: zero-weight reasoning must have loss=false")
                if message["role"] in {"system", "user", "tool_response"}:
                    context += message["content"]
                if message["role"] == "assistant" and message.get("loss") is True:
                    issues = text_defects(message["content"], context)
                    require(not issues, f"message {index}: supervised text is garbled or non-English: {issues[:3]}")
                if message["role"] == "tool_call" and message.get("loss") is True:
                    require("\ufffd" not in message["content"],
                            f"message {index}: supervised text contains a replacement character")

            calls = []
            canonical_calls, current_canonical_calls = [], []
            reasoning = []
            pending = []
            previous_execution = None
            for role, batch in itertools.groupby(enumerate(messages, 1), key=lambda item: item[1]["role"]):
                batch = list(batch)
                if pending and role != "tool_response":
                    raise ValueError("tool call batch is missing its tool responses")
                if role == "assistant":
                    reasoning = [m for _, m in batch if reasoning_and_content(m)[0]]
                elif role == "tool_response":
                    require(len(batch) == len(pending), "tool call and response counts differ")
                    for (call_index, call), (index, message) in zip(pending, batch):
                        try:
                            result = parse_json(message["content"])
                        except (ValueError, RecursionError) as error:
                            raise ValueError(f"message {index}: invalid tool response JSON: {error}") from error
                        require(not call["loss"] or not failed_tool_result(result),
                                f"message {index}: failed response must mask its tool batch (call at message {call_index})")
                        execution = fingerprint([parse_json(call["content"]), result])
                        require(not call["loss"] or execution != previous_execution,
                                f"message {index}: adjacent identical call/response must mask its tool batch")
                        previous_execution = execution
                    pending = []
                    reasoning = []
                elif role == "tool_call":
                    pending = batch
                    losses = {m["loss"] for _, m in batch}
                    require(len(losses) == 1, "tool calls in a batch must share loss")
                    require(losses != {False} or all(m["loss"] is False for m in reasoning),
                            "masked tool call batch has supervised reasoning")
                    for index, message in batch:
                        name, args = read_call(parse_json(message["content"]))
                        if style_inverse is not None:
                            canonical_name = style_inverse.get(name, name)
                            canonical_calls.append((canonical_name, args))
                            if type(current_start) is int and index - 1 >= current_start:
                                current_canonical_calls.append((canonical_name, args))
                        if name not in validators:
                            require(message["loss"] is False, f"tool {name!r} is absent from the menu")
                            # Historical masked calls may refer to a tool that is no
                            # longer in the current menu.  Their JSON shape is still
                            # checked above, but no current schema exists to apply.
                            calls.append((name, args))
                            report.stats["SFT tool calls"] += 1
                            continue
                        calls.append((name, args))
                        report.stats["SFT tool calls"] += 1
                        try:
                            errors = list(validators[name].iter_errors(args))
                        except (Unresolvable, SchemaError, TypeError, KeyError) as error:
                            report.issue("error", "sft_schema_definition", location, f"message {index}, {name}: {error}")
                            continue
                        if errors:
                            level = "error" if message["loss"] else "warning"
                            detail = "; ".join(f"{e.json_path} ({e.validator}) {e.message}" for e in errors)
                            report.issue(level, "sft_arguments", location, f"message {index}, {name}: {detail}")
                else:
                    reasoning = []
                    previous_execution = None
            if calls:
                exact.setdefault(fingerprint(calls), []).append(number)
                names.setdefault(fingerprint([name for name, _ in calls]), []).append(number)
                if style_inverse is not None:
                    canonical_exact.setdefault(fingerprint(canonical_calls), []).append(number)
                    canonical_names.setdefault(
                        fingerprint([name for name, _ in canonical_calls]), [],
                    ).append(number)
                if style_inverse is not None and selection is not None and type(current_start) is int:
                    require(isinstance(selection, dict) and isinstance(selection_sig, str) and selection_sig,
                            "SFT styled rows require a canonical selection signature")
                    canonical_hash = sha256_json(
                        [{"name": name, "arguments": args} for name, args in current_canonical_calls],
                        strict=True,
                    )
                    require(canonical_hash == selection_sig,
                            "SFT styled tool calls do not match canonical selection signature")
                    report.stats["SFT canonical tool signatures verified"] += 1
            else:
                report.stats["SFT rows without calls"] += 1
        except (ValueError, RecursionError) as error:
            report.issue("error", "sft_row", location, str(error))
    duplicates(exact, report, path, "sft_exact_trajectory", "error")
    duplicates(names, report, path, "sft_tool_names", "warning")
    duplicates(canonical_exact, report, path, "sft_canonical_exact_trajectory", "error")
    duplicates(canonical_names, report, path, "sft_canonical_tool_names", "warning")


def validate_rl(path, envs_dir, report):
    ids, prompts, gold = {}, {}, {}
    environments = {}
    env_root = envs_dir.resolve() if envs_dir.is_dir() else None
    if env_root is None:
        report.issue("error", "rl_envs_dir", envs_dir, "expected an environment directory")
    for number, row in read_rows(path, report):
        report.stats["RL rows"] += 1
        location = f"{path}:{number}"
        try:
            task_id = row.get("id")
            require(isinstance(task_id, str) and task_id, "expected a nonempty task ID")
            ids.setdefault(task_id, []).append(number)
            messages = row.get("prompt")
            validate_messages(messages, {"system", "user", "assistant", "tool"}, "user")
            pending = []
            for message in messages:
                role = message["role"]
                if role == "tool":
                    require(pending and pending.pop() == message.get("name"), "unmatched history tool response")
                    continue
                require(not pending, "history tool call is missing its response")
                if "tool_calls" in message:
                    calls = message["tool_calls"]
                    require(role == "assistant" and isinstance(calls, list), "invalid history tool_calls")
                    for call in calls:
                        require(isinstance(call, dict) and call.get("type") == "function", "invalid history function call")
                        name, _ = read_call(call.get("function"), allow_encoded_args=True)
                        pending.append(name)
                        report.stats["RL history calls"] += 1
                    pending.reverse()
            label, meta = row.get("label"), row.get("metadata")
            require(isinstance(label, dict) and isinstance(label.get("ground_truth"), list),
                    "ground_truth must be a tool call list")
            reference = [read_call(call) for call in label["ground_truth"]]
            require(isinstance(meta, dict), "expected metadata object")
            protocol = meta.get("tool_protocol", "direct")
            require(protocol in TOOL_PROTOCOLS, f"invalid metadata.tool_protocol: {protocol!r}")
            if protocol == PROTOCOL:
                require("### Using Agent Tools" in messages[0]["content"],
                        "hierarchical RL requires hierarchical instructions in the system prompt")
                for message in messages:
                    for tool_call in message.get("tool_calls") or []:
                        name = (tool_call.get("function") or {}).get("name")
                        require(name in HIERARCHICAL_TOOL_NAMES,
                                f"hierarchical RL history uses non-hierarchical tool {name!r}")
            for state in ("initial_state", "final_state"):
                require(isinstance(meta.get(state), dict), f"{state} must be an object")
            grader = meta.get("grade_fcn")
            require(isinstance(grader, str) and grader.strip(), "expected a nonempty grade_fcn")
            require(hashlib.sha256(grader.encode()).hexdigest() == meta.get("grade_fcn_sha256"),
                    "grade_fcn SHA-256 mismatch")
            require(isinstance(meta.get("envs"), dict), "envs must be an object")
            require(bool(meta["envs"]), "envs must not be empty")
            for spec in meta["envs"].values():
                require(isinstance(spec, dict) and isinstance(spec.get("path"), str),
                        "expected a bundled environment path")
                relative = Path(spec["path"])
                require(len(relative.parts) == 2 and relative.parts[0] == "envs" and relative.suffix == ".py",
                        f"invalid bundled environment path {relative}")
                if env_root is None:
                    continue
                bundled = env_root / relative.name
                require(not bundled.is_symlink() and bundled.resolve().is_relative_to(env_root),
                        f"environment must be a local bundle file: {relative}")
                if relative not in environments:
                    environments[relative] = file_sha256(bundled)
                require(environments[relative] == spec.get("sha256"), f"environment SHA-256 mismatch: {relative}")
            prompts.setdefault(fingerprint(messages), []).append(number)
            if reference:
                gold.setdefault(fingerprint(reference), []).append(number)
        except (ValueError, OSError, RecursionError) as error:
            report.issue("error", "rl_row", location, str(error))
    report.stats["RL referenced environments"] = len(environments)
    duplicates(ids, report, path, "rl_id", "error")
    duplicates(prompts, report, path, "rl_prompt", "warning")
    duplicates(gold, report, path, "rl_reference_trajectory", "warning")


def validate_manifest(root, selected, report):
    path = root / "manifest.json"
    if not path.exists():
        return
    try:
        manifest = parse_json(path.read_text(encoding="utf-8"))
        require(isinstance(manifest, dict), "expected an object")
        counts = manifest.get("row_counts", {})
        files = manifest.get("files", {})
        policy = manifest.get("policy", {})
        require(isinstance(policy, dict), "manifest policy must be an object")
        if "sft_schema" in policy:
            require(policy["sft_schema"] in ("legacy-action", "reasoning-action"),
                    "invalid SFT schema")
        if "reasoning_weight_policy" in policy:
            require(policy["reasoning_weight_policy"] in ("constant", "dynamic_cap_v2"),
                    "invalid reasoning weight policy")
        if "reasoning_loss_weight" in policy:
            value = policy["reasoning_loss_weight"]
            try:
                valid = type(value) in (int, float) and math.isfinite(value) and value >= 0
            except OverflowError:
                valid = False
            require(valid,
                    "invalid reasoning loss weight")
        if "reasoning_weight_config" in policy:
            config = policy["reasoning_weight_config"]
            require(isinstance(config, dict), "invalid reasoning weight config")
            weight = config.get("w0", config.get("weight"))
            try:
                valid = type(weight) in (int, float) and math.isfinite(weight) and weight >= 0
            except OverflowError:
                valid = False
            require(valid,
                    "invalid reasoning weight config weight")
            if "reasoning_loss_weight" in policy:
                require(float(weight) == float(policy["reasoning_loss_weight"]),
                        "reasoning weight config conflicts with loss weight")
        require(policy.get("sft_tool_protocol", "direct") in ("direct", PROTOCOL, "mixed"), "invalid SFT tool protocol")
        if "rl_tool_protocol" in policy:
            require(policy["rl_tool_protocol"] in ("direct", PROTOCOL, "mixed"), "invalid RL tool protocol")
        if "teacher_solvers" in policy:
            teachers = policy["teacher_solvers"]
            require(isinstance(teachers, list) and teachers
                    and all(isinstance(name, str) and name for name in teachers)
                    and len(set(teachers)) == len(teachers), "invalid teacher_solvers policy")
            if "teacher_solver" in policy:
                require(policy["teacher_solver"] == teachers[0],
                        "teacher_solver must match teacher_solvers[0]")
        if "teacher_policy" in policy:
            teacher_policy = policy["teacher_policy"]
            require(isinstance(teacher_policy, dict), "invalid teacher_policy")
            require(teacher_policy.get("name") in ("all-valid", "require-all"), "invalid teacher_policy name")
            require(teacher_policy.get("validity") == "current-fingerprints-only",
                    "teacher_policy must require current fingerprints")
            require(teacher_policy.get("routing") == "max-teacher-successes",
                    "invalid teacher_policy routing")
            require(teacher_policy.get("sft_trajectory_policy")
                    in ("all-distinct-teacher", "clean-first-distinct-teacher"),
                    "invalid teacher_policy SFT trajectory policy")
            aliases = teacher_policy.get("solver_aliases")
            require(isinstance(aliases, dict) and all(
                isinstance(key, str) and key and isinstance(value, list) and value
                and all(isinstance(name, str) and name for name in value)
                for key, value in aliases.items()), "invalid teacher_policy solver_aliases")
            if "teacher_solvers" in policy:
                require(set(aliases) == set(policy["teacher_solvers"]),
                        "teacher_policy solver_aliases must cover teacher_solvers")
        if "sft_tool_name_style_policy" in policy:
            style_policy = policy["sft_tool_name_style_policy"]
            require(style_policy in TOOL_NAME_STYLE_POLICIES, "invalid SFT tool_name_style_policy")
            if style_policy == "diverse_v1":
                require("sft_tool_name_style_weights" in policy,
                        "diverse_v1 policy requires sft_tool_name_style_weights")
                validate_normalized_style_weights(
                    policy["sft_tool_name_style_weights"],
                    label="sft_tool_name_style_weights",
                )
                require(policy.get("sft_tool_name_style_granularity", "row") in TOOL_NAME_STYLE_GRANULARITIES,
                        "invalid SFT tool_name_style_granularity")
                if "sft_tool_name_style_seed" in policy:
                    require(type(policy["sft_tool_name_style_seed"]) is int,
                            "invalid SFT tool_name_style_seed")
                style_counts = manifest.get("sft_tool_name_styles")
                require(isinstance(style_counts, dict) and all(
                    k in TOOL_NAME_STYLES and type(v) is int and v >= 0
                    for k, v in style_counts.items()
                ), "invalid manifest sft_tool_name_styles")
        if "sft_selection_policy" in policy:
            require(policy["sft_selection_policy"] in ("clean-first", "all-distinct"),
                    "invalid SFT selection policy")
            if "teacher_policy" in policy:
                expected_traj = ("clean-first-distinct-teacher"
                                 if policy["sft_selection_policy"] == "clean-first"
                                 else "all-distinct-teacher")
                require(policy["teacher_policy"].get("sft_trajectory_policy") == expected_traj,
                        "teacher_policy SFT trajectory policy conflicts with sft_selection_policy")
        require(isinstance(counts, dict) and isinstance(files, dict), "invalid counts or files object")
        for kind, training_path in selected.items():
            if kind in counts:
                require(type(counts[kind]) is int and counts[kind] == report.stats[f"{kind.upper()} rows"],
                        f"{kind} row count mismatch")
            bundle = manifest.get(kind, {})
            require(isinstance(bundle, dict), f"invalid {kind} manifest entry")
            relative = training_path.relative_to(root).as_posix()
            entry = bundle if bundle.get("path") == relative else files.get(relative, {})
            require(isinstance(entry, dict), f"invalid {relative} manifest entry")
            if "rows" in entry:
                require(type(entry["rows"]) is int and entry["rows"] == report.stats[f"{kind.upper()} rows"],
                        f"{relative} manifest row count mismatch")
            if "sha256" in entry:
                require(file_sha256(training_path) == entry["sha256"], f"{relative} SHA-256 mismatch")
            if kind == "sft" and (policy.get("sft_tool_protocol") in (PROTOCOL, "mixed")
                                  or policy.get("sft_tool_name_style_policy") == "diverse_v1"
                                  or policy.get("reasoning_weight_policy") == "dynamic_cap_v2"):
                audit = root / "sft/train.jsonl"
                audit_entry = files.get("sft/train.jsonl", {})
                require(isinstance(audit_entry, dict), "invalid SFT audit manifest entry")
                digest = audit_entry.get("sha256")
                require(digest and file_sha256(audit) == digest, "SFT audit contract SHA-256 mismatch")
            if kind == "rl":
                expected = bundle.get("bundled_environments", manifest.get("bundled_environments"))
                if expected is not None:
                    require(expected == report.stats["RL referenced environments"], "environment count mismatch")
    except (ValueError, OSError, RecursionError) as error:
        report.issue("error", "manifest", path, str(error))


def validate_membership(root, selected, report):
    """Cross-check routing, row ownership and the exact Swift training projection."""
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        return
    try:
        manifest = parse_json(manifest_path.read_text(encoding="utf-8"))
        require(isinstance(manifest, dict), "manifest must be an object")
        policy = manifest.get("policy", {})
        require(isinstance(policy, dict), "manifest policy must be an object")
        phases = manifest.get("phases")
        if phases is None:
            return  # Older packages have no phase routing audit.
        require(isinstance(phases, list), "manifest phases must be a list")
        membership = {}
        routed = Counter()
        rl_protocol_counts = Counter()
        sft_style_counts = Counter()
        for phase in phases:
            require(isinstance(phase, dict), "invalid phase record")
            key = (phase.get("lifecycle_id"), phase.get("phase"))
            require(all(isinstance(value, str) and value for value in key), "invalid phase identity")
            require(key not in membership, f"duplicate manifest phase {key}")
            membership[key] = phase
            kind = phase.get("split")
            require(isinstance(kind, str), f"invalid split: {key}")
            require(type(phase.get("row_count")) is int and phase["row_count"] >= 0,
                    f"invalid phase row count: {key}")
            routed[kind] += 1
            if "teacher_solvers_actual" in phase:
                actual = phase["teacher_solvers_actual"]
                require(isinstance(actual, list) and all(isinstance(name, str) and name for name in actual)
                        and len(set(actual)) == len(actual), f"invalid teacher_solvers_actual: {key}")
            if "teacher_evaluations" in phase:
                evaluations = phase["teacher_evaluations"]
                require(isinstance(evaluations, list), f"invalid teacher_evaluations: {key}")
                eval_solvers = []
                for evaluation in evaluations:
                    require(isinstance(evaluation, dict)
                            and isinstance(evaluation.get("solver"), str) and evaluation["solver"]
                            and type(evaluation.get("successes")) is int
                            and 0 <= evaluation["successes"] <= 8, f"invalid teacher evaluation: {key}")
                    eval_solvers.append(evaluation["solver"])
                require(len(set(eval_solvers)) == len(eval_solvers), f"duplicate teacher evaluation: {key}")
                if "teacher_solvers_actual" in phase:
                    require(eval_solvers == phase["teacher_solvers_actual"],
                            f"teacher evaluation/actual mismatch: {key}")
                if kind in {"sft", "rl"}:
                    require(bool(evaluations), f"missing valid teacher evaluation: {key}")
                    require(type(phase.get("teacher_successes")) is int
                            and phase["teacher_successes"] == max(item["successes"] for item in evaluations),
                            f"teacher_successes must equal the best valid teacher: {key}")
            if "teacher_solvers_actual" in phase and "teacher_solver_actual" in phase:
                require(phase["teacher_solver_actual"] in phase["teacher_solvers_actual"],
                        f"routing teacher is not a valid teacher: {key}")
            if "teacher_solver_rejections" in phase:
                require(isinstance(phase["teacher_solver_rejections"], dict),
                        f"invalid teacher_solver_rejections: {key}")
            if "teacher_specs" in phase:
                require(isinstance(phase["teacher_specs"], list) and phase["teacher_specs"]
                        and all(isinstance(name, str) and name for name in phase["teacher_specs"]),
                        f"invalid teacher_specs: {key}")
            if kind in {"sft", "rl"} and policy.get("split_policy") == "success-count-v1":
                qs, ds = phase.get("student_successes"), phase.get("teacher_successes")
                require(type(qs) is int and type(ds) is int and 0 <= qs <= 8 and 0 <= ds <= 8,
                        f"invalid success counts: {key}")
                require(type(phase.get("student_samples")) is int and phase["student_samples"] == 8
                        and type(phase.get("teacher_samples")) is int and phase["teacher_samples"] == 8,
                        f"incomplete eight-attempt evaluation: {key}")
                expected = "sft" if qs >= 6 or qs == 0 and ds > 0 else "rl"
                require(kind == expected, f"split rule mismatch: {key}")
        if "counts" in manifest:
            require(dict(routed) == manifest["counts"], "manifest split counts mismatch")
        ownership = {}
        for kind in selected:
            seen = Counter()
            clean_tiers = {}
            audit = root / kind / "train.jsonl"
            for number, row in read_rows(audit, report):
                metadata = row.get("metadata") or {}
                require(isinstance(metadata, dict), f"{kind} row {number} metadata must be an object")
                key = (metadata.get("lifecycle_id"), metadata.get("phase"))
                require(key in membership, f"{kind} row {number} has unknown phase {key}")
                require(membership[key]["split"] == kind, f"{kind} row {number} belongs to another split")
                if kind == "sft" and policy.get("sft_selection_policy") == "clean-first":
                    validation = metadata.get("sft_validation")
                    require(isinstance(validation, dict),
                            f"clean-first SFT row {number} is missing sft_validation")
                    masked_calls = validation.get("masked_tool_calls")
                    masked_text = validation.get("masked_text_messages")
                    require(isinstance(masked_calls, list) and isinstance(masked_text, list),
                            f"clean-first SFT row {number} has invalid masking metadata")
                    tier = (len(masked_calls), len(masked_text))
                    if key in clean_tiers:
                        require(clean_tiers[key] == tier,
                                f"clean-first SFT phase {key} mixes masking tiers {clean_tiers[key]} and {tier}")
                    else:
                        clean_tiers[key] = tier
                if kind == "sft" and "sft_tool_protocol" in policy:
                    actual_protocol = metadata.get("tool_protocol", "direct")
                    if policy["sft_tool_protocol"] == "mixed":
                        require(actual_protocol in ("direct", PROTOCOL),
                                "SFT tool protocol must be direct or hierarchical")
                        if "tool_protocol" in membership[key]:
                            require(actual_protocol == membership[key]["tool_protocol"],
                                    "SFT tool protocol differs from phase record")
                    else:
                        require(actual_protocol == policy["sft_tool_protocol"],
                                "SFT tool protocol differs from the manifest")
                if kind == "sft" and policy.get("sft_tool_name_style_policy") == "diverse_v1":
                    actual_protocol = metadata.get("tool_protocol", "direct")
                    style_info = metadata.get("sft_tool_name_style")
                    if actual_protocol == PROTOCOL:
                        require(style_info is None,
                                f"hierarchical SFT row {number} must not carry sft_tool_name_style")
                    else:
                        require(isinstance(style_info, dict) and style_info.get("policy") == "diverse_v1",
                                f"direct SFT row {number} is missing diverse_v1 sft_tool_name_style")
                        require(style_info.get("style") in TOOL_NAME_STYLES,
                                f"direct SFT row {number} has invalid sft_tool_name_style")
                        sft_style_counts[style_info["style"]] += 1
                if kind == "rl" and "rl_tool_protocol" in policy:
                    actual_protocol = metadata.get("tool_protocol", "direct")
                    require(actual_protocol in TOOL_PROTOCOLS,
                            "RL tool protocol must be direct or hierarchical")
                    if "tool_protocol" in membership[key]:
                        require(actual_protocol == membership[key]["tool_protocol"],
                                "RL tool protocol differs from phase record")
                    rl_protocol_counts[actual_protocol] += 1
                require(key not in ownership or ownership[key] == kind, f"SFT/RL phase overlap: {key}")
                ownership[key] = kind
                seen[key] += 1
            for key, phase in membership.items():
                if phase["split"] == kind:
                    require(seen[key] == phase.get("row_count"), f"{kind} phase row count mismatch: {key}")
            if kind == "sft" and selected[kind] != audit:
                left = read_rows(audit, report)
                right = read_rows(selected[kind], report)
                for pair in itertools.zip_longest(left, right):
                    require(pair[0] is not None and pair[1] is not None, "SFT projection row count mismatch")
                    (number, exported), (_, swift) = pair
                    require(swift == {key: exported[key] for key in ("messages", "tools")},
                            f"SFT projection mismatch at row {number}")
        if "sft" in selected and policy.get("sft_tool_name_style_policy") == "diverse_v1":
            require(dict(sft_style_counts) == manifest.get("sft_tool_name_styles", {}),
                    "SFT tool_name_style counts mismatch")
        if "rl" in selected and "rl_tool_protocol" in policy and "rl_tool_protocols" in manifest:
            require(dict(rl_protocol_counts) == manifest["rl_tool_protocols"],
                    "RL tool protocol counts mismatch")
        report.stats["Manifest phases"] = len(membership)
    except (ValueError, OSError, RecursionError, KeyError, TypeError) as error:
        report.issue("error", "membership", manifest_path, str(error))


def validate_package(root, *, split="all", max_issues=12, sft_format=None, envs_dir=None):
    require(split in {"all", "sft", "rl"}, "split must be all, sft, or rl")
    root = Path(root)
    report = Report(max_issues)
    try:
        package_manifest = parse_json((root / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        package_manifest = {}
    package_policy = package_manifest.get("policy", {}) if isinstance(package_manifest, dict) else {}
    package_sft_schema = package_policy.get("sft_schema") if isinstance(package_policy, dict) else None
    package_reasoning_weight = (
        package_policy.get("reasoning_loss_weight", 1.0)
        if isinstance(package_policy, dict) else 1.0
    )
    package_reasoning_policy = (
        package_policy.get("reasoning_weight_policy", "constant")
        if isinstance(package_policy, dict) else "constant"
    )
    package_style_options = None
    if isinstance(package_policy, dict) and "sft_tool_name_style_policy" in package_policy:
        package_style_options = {
            "tool_name_style_policy": package_policy.get("sft_tool_name_style_policy"),
            "tool_name_style_weights": package_policy.get("sft_tool_name_style_weights"),
            "tool_name_style_granularity": package_policy.get("sft_tool_name_style_granularity", "row"),
            "tool_name_style_seed": package_policy.get("sft_tool_name_style_seed", 42),
        }
    selected = {}
    if split in {"all", "sft"}:
        swift = root / "sft/swift_train.jsonl"
        selected["sft"] = swift if swift.is_file() else root / "sft/train.jsonl"
    if split in {"all", "rl"}:
        selected["rl"] = root / "rl/train.jsonl"
    for kind, path in selected.items():
        if kind == "sft":
            audit = root / "sft/train.jsonl"
            audit_rows = read_rows(audit, report) if path != audit and audit.is_file() else None
            validate_sft(path, report, audit_rows=audit_rows,
                         sft_format=sft_format or ("swift" if path.name == "swift_train.jsonl" else "export"),
                         sft_schema=package_sft_schema,
                         reasoning_loss_weight=package_reasoning_weight,
                         reasoning_weight_policy=package_reasoning_policy,
                         style_options=package_style_options)
        else:
            validate_rl(path, envs_dir or path.parent / "envs", report)
        # A recorded empty split is valid; a bare empty file is a likely bad input.
        if not report.stats[f"{kind.upper()} rows"] and path.is_file():
            try:
                manifest = parse_json((root / "manifest.json").read_text(encoding="utf-8"))
                require(isinstance(manifest, dict) and isinstance(manifest.get("row_counts", {}), dict),
                        "invalid manifest row_counts")
                expected = manifest.get("row_counts", {}).get(kind)
            except (OSError, ValueError):
                expected = None
            if expected != 0:
                report.issue("error", "empty_split", path, "no valid JSONL rows")
    validate_manifest(root, selected, report)
    validate_membership(root, selected, report)
    return report.summary()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="dataset directory or a single training JSONL file")
    parser.add_argument("--split", choices=("all", "sft", "rl"), default="all",
                        help="split to validate (required for a single file; default for a directory: both)")
    parser.add_argument("--envs-dir", type=Path, help="RL environment directory (default: envs/ beside the RL JSONL)")
    parser.add_argument("--sft-format", choices=("swift", "export"),
                        help="SFT row format (default: swift; package fallback sft/train.jsonl uses export)")
    parser.add_argument("--max-issues", type=int, default=12, metavar="N",
                        help="maximum example diagnostics per severity (default: 12)")
    parser.add_argument("--report-json", type=Path, help="Save machine-readable validation counts.")
    args = parser.parse_args(argv)
    if args.report_json:
        target = args.report_json.resolve()
        source = args.input.resolve()
        protected = {source}
        if args.input.is_dir():
            protected.update(source / name for name in (
                "manifest.json", "README.md", "task_split.csv", "sft_zero_rows.jsonl", "rl_zero_rows.jsonl",
            ))
        if (target in protected or args.input.is_dir() and
                any(target.is_relative_to(source / kind) for kind in ("sft", "rl"))):
            parser.error("--report-json must not overwrite dataset inputs")
    if args.max_issues < 0:
        parser.error("--max-issues must be nonnegative")
    if args.envs_dir is not None and args.split != "rl":
        parser.error("--envs-dir requires --split rl")
    if args.sft_format is not None and args.split == "rl":
        parser.error("--sft-format requires an SFT input")
    if args.input.is_file() and args.split == "all":
        parser.error("a single input file requires --split sft or --split rl")
    if args.input.is_dir() or args.split == "all":
        summary = validate_package(args.input, split=args.split, max_issues=args.max_issues,
                                   sft_format=args.sft_format, envs_dir=args.envs_dir)
        for key, value in sorted(summary["stats"].items()):
            print(f"{key}: {value}")
        for key, value in sorted(summary["issues"].items()):
            print(f"{key}: {value}")
        print(f"Validation {'failed' if summary['errors'] else 'passed'} "
              f"({summary['errors']} errors, {summary['warnings']} warnings)")
        if args.report_json:
            args.report_json.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        return int(bool(summary["errors"]))
    report = Report(args.max_issues)
    sft_format = args.sft_format or "swift"
    if args.split == "sft":
        validate_sft(args.input, report, sft_format=sft_format)
    else:
        validate_rl(args.input, args.envs_dir or args.input.parent / "envs", report)
    if not report.stats[f"{args.split.upper()} rows"] and args.input.is_file():
        report.issue("error", "empty_split", args.input, "no valid JSONL rows")
    if args.report_json:
        args.report_json.write_text(json.dumps(report.summary(), indent=2) + "\n", encoding="utf-8")
    return report.finish()


if __name__ == "__main__":
    sys.exit(main())
