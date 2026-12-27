"""Render and verify hierarchical SFT using the same resolver as live attempts."""
import hashlib
import itertools
import json

from src.data.sft_messages import failed_tool_result
from src.tools.discovery import CALL, KNOWN_TOOL_MENUS, PROTOCOL, Discovery, select_ecosystem
from src.tools.tool_parser import ToolCall
from src.utils.data_root import ROOT
from src.utils.qwen_tool_serialization import serialize_tool_call
from src.utils.strict_json import parse_json


def ecosystem_catalog(manager, active, version, preferred=None):
    ecosystems = json.loads((ROOT / "configs/ecosystem_config.json").read_text())
    name, members = select_ecosystem(ecosystems, active, preferred)
    missing = sorted(set(members) - set(manager.servers))
    if missing:
        registry = json.loads((ROOT / "configs/environment_config.json").read_text())
        for env in missing:
            info = registry.get(env, {})
            if not info.get("path"):
                raise ValueError(f"Missing ecosystem environment {env}")
            path = ROOT / info["path"]
            source = path.read_bytes()
            if hashlib.sha256(source).hexdigest() != info.get("code_sha256"):
                raise ValueError(f"Environment hash mismatch: {env}")
            if not manager.register_server(env, str(path), source_code=source):
                raise ValueError(f"Cannot register ecosystem environment {env}")
    schemas = manager.filter_tools(sorted(members), exporter_version=version)
    return name, members, manager.discovery_groups(sorted(members), schemas)


def render_phase(messages, groups):
    """Preserve each native execution batch and its existing loss decisions."""
    protocol = Discovery(groups)
    output, positions = [], {}
    for role, batch in itertools.groupby(enumerate(messages), lambda pair: pair[1]["role"]):
        entries = list(batch)
        if role == "user":
            # The live runtime starts a fresh discovery scope at every user
            # turn.  Keep flat->hier conversion off-policy consistent with it.
            protocol.loaded.clear()
            protocol.browsed.clear()
        if role == "tool_call":
            calls = [parse_json(message["content"]) for _, message in entries]
            names = list(dict.fromkeys(call["name"] for call in calls))
            loss = all(message["loss"] for _, message in entries)
            for name in names:
                if name not in protocol.owners:
                    if loss:
                        raise ValueError(f"Source tool absent from frozen ecosystem: {name}")
                    # Masked historical calls can reference a tool removed from
                    # the current frozen menu.  Preserve the call as a masked
                    # discovery wrapper; no synthetic unlock is possible.
                    continue
                for action, args, result in protocol.discovery_steps(name):
                    output.extend([{"role": "tool_call", "loss": loss, "content": serialize_tool_call(action, args)},
                                   {"role": "tool_response", "content": result}])
            for (index, message), call in zip(entries, calls):
                positions[index] = len(output)
                args = {"agent_tool_name": call["name"],
                        "arguments": json.dumps(call["arguments"], ensure_ascii=False, allow_nan=False)}
                output.append({**message, "content": serialize_tool_call(CALL, args)})
        else:
            for index, message in entries:
                positions[index] = len(output)
                output.append(message)
    return output, positions


def validate_protocol(row, metadata):
    if metadata is None:
        metadata = {}
    if not isinstance(metadata, dict):
        raise ValueError("SFT metadata must be an object")
    contract = metadata.get("discovery_phases")
    menu = parse_json(row["tools"])
    hierarchical_menu = menu in KNOWN_TOOL_MENUS
    if contract is None and not hierarchical_menu and metadata.get("tool_protocol") != PROTOCOL:
        return
    if (not hierarchical_menu or metadata.get("tool_protocol", PROTOCOL) != PROTOCOL
            or not isinstance(contract, list) or not contract or not all(isinstance(p, dict) for p in contract)):
        raise ValueError("Hierarchical SFT requires the frozen phase contracts from its audit row")
    messages = row["messages"]
    boundaries = [phase.get("start") for phase in contract]
    user_turns = [i for i, message in enumerate(messages) if message["role"] == "user"]
    if (any(type(start) is not int for start in boundaries) or boundaries[0] != 1
            or any(start <= 0 or start >= len(messages) for start in boundaries)
            or any(messages[start].get("role") != "user" for start in boundaries)
            or boundaries != sorted(set(boundaries)) or not set(boundaries).issubset(user_turns)):
        raise ValueError("Invalid hierarchical phase boundaries")
    validation = metadata.get("sft_validation", {})
    if not isinstance(validation, dict) or ("current_message_start" in validation and (
            type(validation["current_message_start"]) is not int
            or validation["current_message_start"] != boundaries[-1]
            or validation["current_message_start"] <= 0
            or validation["current_message_start"] >= len(messages)
            or messages[validation["current_message_start"]].get("role") != "user")):
        raise ValueError("Invalid hierarchical current_message_start")
    if any(m.get("loss") is True for m in messages[:boundaries[-1]]):
        raise ValueError("Hierarchical SFT history must remain masked")
    for phase, end in zip(contract, boundaries[1:] + [len(messages)]):
        # Keep malformed audit contracts on the validation error path. Without
        # this guard, missing/non-mapping ``groups`` leaks KeyError/AttributeError
        # to direct callers instead of producing a rejected row.
        try:
            groups = phase["groups"]
            protocol = Discovery(groups, tools=menu)
        except (KeyError, TypeError, AttributeError, ValueError) as exc:
            raise ValueError(f"Invalid hierarchical phase contract: {exc}") from exc
        pending = []
        for role, batch in itertools.groupby(messages[phase["start"]:end], lambda message: message["role"]):
            batch = list(batch)
            if role == "user":
                # Runtime discovery state is scoped to each user turn, even
                # when several user turns belong to one frozen phase contract.
                protocol.loaded.clear()
                protocol.browsed.clear()
                continue
            if role == "tool_response":
                if len(batch) != len(pending):
                    raise ValueError("Unmatched hierarchical tool responses")
                for message, (expected, error, loss) in zip(batch, pending):
                    actual = parse_json(message["content"])
                    if error is not None:
                        if loss or not failed_tool_result(actual):
                            raise ValueError(f"Invalid hierarchical call: {error}")
                    elif isinstance(expected, str) and parse_json(expected) != actual:
                        raise ValueError("Discovery result differs from the frozen tool catalog")
                pending.clear()
            elif pending:
                raise ValueError("Missing hierarchical tool response")
            elif role == "tool_call":
                loaded = protocol.loaded.copy()
                for message in batch:
                    call = parse_json(message["content"])
                    try:
                        expected = protocol.resolve(ToolCall(name=call["name"], arguments=json.dumps(call["arguments"])), loaded)
                    except ValueError as exc:
                        pending.append((None, str(exc), message["loss"]))
                    else:
                        pending.append((expected, None, message["loss"]))
        if pending:
            raise ValueError("Missing hierarchical tool response")
