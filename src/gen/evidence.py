"""Shared execution evidence helpers for generation and validation."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

from src.gen.patch import at
from src.utils.diff import diff_dict
from src.utils.tool_result import is_tool_crash, is_tool_error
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


class MissingSourceEvidence(ValueError):
    """The current implementation needs fresh execution, not a code repair."""


def _admitted_ledger(registry, config, name):
    source = registry[name]
    source_hash, source_path = source.get("code_sha256"), source.get("path")
    if not source_hash or not source_path or hashlib.sha256(Path(source_path).read_bytes()).hexdigest() != source_hash:
        raise ValueError(f"The published {name} source does not match its registry hash.")
    try:
        audit = json.loads((config.judge_folder / f"{name}.json").read_text())
        if not isinstance(audit, dict) or not isinstance(audit.get("scenarios", []), list):
            raise ValueError("Invalid audit structure")
    except (OSError, ValueError) as exc:
        raise MissingSourceEvidence(f"No readable admitted {name} audit: {exc}") from exc
    scenarios = [s for s in audit.get("scenarios", []) if isinstance(s, dict)
                 and s.get("decision") is True and s.get("code_hash") == source_hash]
    if not scenarios:
        raise MissingSourceEvidence(f"No admitted {name} audit matches the published source.")
    ledgers = [scenario.get("tool_ledger", []) for scenario in scenarios]
    if any(not isinstance(ledger, list) or any(not isinstance(entry, dict) for entry in ledger)
           for ledger in ledgers):
        raise MissingSourceEvidence(f"Invalid admitted {name} tool ledger.")
    ledger = [entry for scenario_ledger in ledgers for entry in scenario_ledger]
    return ledger, source_hash


def admitted_handoff_payloads(contracts, config):
    """Available source-bound producer variants; hints, never admission evidence."""
    if not contracts:
        return {}
    path = Path(config.environment_config_path)
    registry = json.loads(path.read_text()) if path.is_file() else {}
    bound, payloads = {}, {}
    for contract in contracts:
        producer = contract["producer"]
        if producer not in bound:
            try:
                bound[producer] = _admitted_ledger(registry, config, producer)[0]
            except (OSError, KeyError, TypeError, ValueError):
                bound[producer] = [] # Missing or stale evidence cannot constrain a Draft.
        produce = f"{producer.lower()}_{contract['produce_tool']}"
        receive = f"{contract['recipient'].lower()}_{contract['receive_tool']}"
        for entry in bound[producer]:
            if entry.get("tool_name") != produce or entry.get("outcome") != "success":
                continue
            try:
                if is_tool_error(entry["result"]):
                    continue
                payload = handoff_payload(contract, entry["result"], event=entry)
            except (KeyError, TypeError, ValueError):
                continue # Malformed producer wires remain blockers for the joint gate.
            if payload is not None:
                payloads.setdefault(receive, []).append(payload)
    return payloads


def handoff_payload(contract, result, *, event=None):
    """Return the wire, or None for the contract's exact, read-only no-transfer result."""
    value = json.loads(result)
    if "no_transfer" in contract and wire_values_equal(value, contract["no_transfer"]):
        # 空查询也是成功调用，但不能留下写入，也不能充当一次发送。
        if not event or not event.get("before_state_hash") or not event.get("after_state_hash"):
            raise MissingSourceEvidence("The no_transfer event has no before/after producer state evidence.")
        if event["before_state_hash"] != event["after_state_hash"]:
            raise ValueError("A declared no_transfer result requires unchanged producer state.")
        return None
    for key in contract["payload_path"]:
        value = value.get(key) if isinstance(value, dict) else None
    if not isinstance(value, dict) or set(value) != set(contract["payload"]):
        raise ValueError("An actual producer output differs from the agreed wire keys or payload_path.")
    json.dumps(value, allow_nan=False) # Wire records must be finite JSON.
    return value


def _wire_instant(value):
    """Compare RFC 3339 instants without datetime's microsecond truncation."""
    match = re.fullmatch(r"(\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2})(?:\.(\d+))?([Zz]|[+-]\d{2}:\d{2})", value)
    if match is None:
        raise ValueError("A date-time wire needs a timezone-aware RFC 3339 instant.")
    whole = datetime.fromisoformat(match[1] + match[3].upper().replace("Z", "+00:00"))
    return whole, (match[2] or "").rstrip("0")


def wire_values_equal(actual, expected, schema=None, *, allow_extra_fields=False):
    """Keep JSON identity exact; declared date-time readbacks may normalize an instant."""
    schema = schema or {}
    if isinstance(expected, dict):
        return (isinstance(actual, dict)
                and (expected.keys() <= actual.keys() if allow_extra_fields else actual.keys() == expected.keys())
                and all(wire_values_equal(actual[key], value, schema.get("properties", {}).get(key),
                                          allow_extra_fields=allow_extra_fields)
                        for key, value in expected.items()))
    if isinstance(expected, list):
        return (isinstance(actual, list) and len(actual) == len(expected)
                and all(wire_values_equal(a, b, schema.get("items"), allow_extra_fields=allow_extra_fields)
                        for a, b in zip(actual, expected)))
    if type(expected) in (int, float):
        return type(actual) in (int, float) and actual == expected
    if schema.get("format") == "date-time" and isinstance(actual, str) and isinstance(expected, str):
        try:
            return _wire_instant(actual) == _wire_instant(expected)
        except ValueError:
            return False
    return type(actual) is type(expected) and actual == expected


def wire_type_conflict(value, schema):
    """Recognize declared JSON type conflicts inside records, typed maps, arrays and unions."""
    if not isinstance(schema, dict) or value is None and schema.get("nullable") is True:
        return False
    declared = schema.get("type")
    if isinstance(declared, list):
        if declared and all(wire_type_conflict(value, {"type": kind}) for kind in declared):
            return True
    elif isinstance(declared, str):
        if declared == "null":
            compatible = value is None
        elif declared == "integer":
            compatible = type(value) is int or type(value) is float and value.is_integer()
        elif declared == "number":
            compatible = type(value) in (int, float)
        elif declared in {"string", "boolean", "array", "object"}:
            compatible = isinstance(value, {"string": str, "boolean": bool, "array": list, "object": dict}[declared])
        else:
            compatible = True # Unsupported schema vocabulary is not proof of a mismatch.
        if not compatible:
            return True
    if isinstance(value, dict):
        fields = schema.get("properties", {})
        fallback = schema.get("additionalProperties")
        if isinstance(fields, dict) and any(wire_type_conflict(item, fields.get(key, fallback))
                                            for key, item in value.items()):
            return True
    elif isinstance(value, list) and isinstance(schema.get("items"), dict):
        if any(wire_type_conflict(item, schema["items"]) for item in value):
            return True
    alternatives = schema.get("anyOf")
    return (isinstance(alternatives, list) and bool(alternatives)
            and all(wire_type_conflict(value, branch) for branch in alternatives))


def wire_records(value, keys):
    """Find single records with every wire field inside a public response or world table."""
    if isinstance(value, dict):
        if keys <= value.keys():
            yield value
        value = value.values()
    elif not isinstance(value, list):
        return
    for child in value:
        yield from wire_records(child, keys)


def contains_wire_payload(value, payload, schema=None):
    return any(wire_values_equal(record, payload, schema, allow_extra_fields=True)
               for record in wire_records(value, payload.keys()))


def handoff_receiving_arguments(args, keys, schema):
    """Keep the wire and declared optional receiver hints as the exact call identity."""
    properties = schema.get("properties", {})
    optional = properties.keys() - set(schema.get("required", []))
    if not isinstance(args, dict) or not keys <= args.keys() or not args.keys() - keys <= optional:
        return None
    # ToolManager normalizes nullable top-level "null" arguments before execution.
    return {key: None if value == "null" and properties.get(key, {}).get("nullable") else value
            for key, value in args.items()}


def _receipt_id(result, path):
    try:
        value = at(result, path)
    except (KeyError, TypeError, IndexError):
        return None
    return value if type(value) is int or isinstance(value, str) and value.strip() else None


def _reads_receipt(value, payload, schema, id_field, receipt_id):
    return receipt_id is not None and any(
        wire_values_equal(record[id_field], receipt_id) and contains_wire_payload(record, payload, schema)
        for record in wire_records(value, {id_field}))


def scan_handoff_receipts(ledger, receive, keys, schema, *, duplicate=None, pending=None, source_edge=None):
    """Return complete receipt witnesses and executed exact-duplicate violations.

    Read arguments and response envelopes are ordinary public API details; they do
    not need to repeat the wire's field names. Missing or inconsistent ledger data
    is an evidence gap, never an implementation defect.
    Optional ``pending`` collects receipt indices and missing read/duplicate witnesses
    for targeted feedback without changing the acceptance criteria.
    """
    received, violations = [], []
    receipt_path = (duplicate or {}).get("receipt_path")
    previous_after, anchor_floor = None, 0
    for index, entry in enumerate(ledger):
        if not isinstance(entry, dict):
            previous_after, anchor_floor = None, index + 1
            continue
        before, after = entry.get("before_state_hash"), entry.get("after_state_hash")
        if not isinstance(before, str) or not before or not isinstance(after, str) or not after:
            previous_after, anchor_floor = None, index + 1
            continue
        continuous = previous_after is None or before == previous_after
        previous_after = after
        if not continuous:
            anchor_floor = index + 1
            continue # An inconsistent transition cannot bind an earlier receipt to this call.
        # 同一个收件接口可以接多个上游。别的交接也会改变本地状态，但不能给本条交接作收据。
        if source_edge is not None and entry.get("tool_name") == receive and source_edge not in entry.get("source_events", {}):
            continue
        try:
            args = decode_arguments(entry["arguments"])
        except (KeyError, TypeError, ValueError):
            continue
        raw, outcome = entry.get("result"), entry.get("outcome")
        if not isinstance(raw, str) or not isinstance(outcome, str) or outcome not in {"success", "rejected", "error"}:
            continue
        error = is_tool_error(raw)
        if ((outcome == "success" and error) or (outcome != "success" and not error)
                or outcome == "error" and not is_tool_crash(raw)):
            continue
        try:
            result = json.loads(raw)
        except (TypeError, ValueError):
            result = None
        native_error = isinstance(result, dict) and error
        if error and not (native_error or is_tool_crash(raw)):
            continue # A controller/transport refusal is not an executed candidate defect.
        if entry.get("tool_name") == receive:
            arguments = handoff_receiving_arguments(args, keys, schema)
            if arguments is None:
                continue
            witness = next((w for w in reversed(received)
                            if w["receipt"] >= anchor_floor
                            and wire_values_equal(arguments, w["arguments"])), None)
            held = witness is not None and before in (witness["state"], witness.get("read_state"))
            if receipt_path:
                repeat_id = _receipt_id(result, receipt_path)
                correct_repeat = (witness is not None and outcome == "success" and repeat_id is not None
                                  and wire_values_equal(repeat_id, witness["receipt_id"]))
                if correct_repeat and witness["returned_wire"]:
                    correct_repeat = contains_wire_payload(result, witness["payload"], schema)
            else:
                correct_repeat = outcome == "rejected" and native_error
            if held and before == after and correct_repeat:
                # Only the original accepting state establishes duplicate safety:
                # a later expiry/prerequisite refusal is not a duplicate witness.
                if witness["state"] == before:
                    witness["duplicate"] = index
            elif held or (receipt_path and outcome == "success" and before == after and not correct_repeat):
                violations.append({"receipt": witness["receipt"] if witness else index, "duplicate": index,
                                   "result": raw, "outcome": outcome, "changed_state": before != after})
            elif outcome == "success" and before != after:
                payload = {key: arguments[key] for key in keys}
                try:
                    json.dumps(payload, allow_nan=False)
                except (TypeError, ValueError):
                    continue # A nonfinite record cannot witness the agreed JSON wire.
                received.append({"payload": payload, "arguments": arguments, "state": after,
                                 "receipt": index, "read": None, "duplicate": None,
                                 **({"receipt_id": _receipt_id(result, receipt_path),
                                     "returned_wire": contains_wire_payload(result, payload, schema)}
                                    if receipt_path else {})})
        elif outcome == "success" and before == after:
            for witness in received:
                if witness["receipt"] < anchor_floor:
                    continue
                # 读回时把原收据标识和传入数据绑定在同一条公开记录上。
                matches = (_reads_receipt(result, witness["payload"], schema, receipt_path[-1], witness["receipt_id"])
                           if receipt_path else contains_wire_payload(result, witness["payload"], schema))
                if matches:
                    witness.update(read=index, read_state=before)
    complete = [w for w in received if w["read"] is not None and w["duplicate"] is not None]
    if pending is not None:
        pending.extend({"receipt": w["receipt"], "read": w["read"], "duplicate": w["duplicate"]}
                       for w in received if w["read"] is None or w["duplicate"] is None)
    return complete, violations


def handoff_receipt_witnesses(ledger, receive, keys, schema):
    """Actual fresh receipts with full readonly public output and atomic native duplicates."""
    return scan_handoff_receipts(ledger, receive, keys, schema)[0]
