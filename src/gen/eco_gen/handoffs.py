"""Source-bound wire checks and evidence for a joint native ecosystem audit."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path

from src.gen.evidence import (
    handoff_payload as _payload, handoff_receiving_arguments, scan_handoff_receipts,
    wire_type_conflict, wire_values_equal,
)
from src.utils.tool_result import is_tool_crash, is_tool_error


def _native_refusal(result):
    try:
        return isinstance(json.loads(result), dict) and is_tool_error(result)
    except (TypeError, ValueError):
        return False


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
    ledger = scenarios[-1].get("tool_ledger", [])
    if not isinstance(ledger, list) or any(not isinstance(entry, dict) for entry in ledger):
        raise MissingSourceEvidence(f"Invalid admitted {name} tool ledger.")
    return ledger, source_hash


def check_handoff_sources(contracts, config, receiver_schemas=None):
    """Check every observed producer wire shape, without reconstructing recipient worlds."""
    if not contracts:
        return []
    registry = json.loads(config.environment_config_path.read_text())
    bound, rows = {}, []
    for contract in contracts:
        producer, recipient = contract["producer"], contract["recipient"]
        produce = f"{producer.lower()}_{contract['produce_tool']}"
        row = {"producer": producer, "recipient": recipient, "produce_tool": produce,
               "receive_tool": f"{recipient.lower()}_{contract['receive_tool']}",
               "passed": False, "status": "needs_evidence", "source_hashes": {}, "observed_outputs": 0}
        rows.append(row)
        try:
            row["status"] = "invalid_source"
            for name in (producer, recipient):
                source = registry[name]
                if (not source.get("code_sha256") or hashlib.sha256(Path(source["path"]).read_bytes()).hexdigest()
                        != source["code_sha256"]):
                    row["status"] = "invalid_source"
                    raise ValueError(f"The published {name} source does not match its registry hash.")
                row["source_hashes"][name] = source["code_sha256"]
            row["status"] = "needs_evidence"
            missing = []
            for name in (producer, recipient):
                if name not in bound:
                    try:
                        bound[name] = _admitted_ledger(registry, config, name)
                    except MissingSourceEvidence as problem:
                        bound[name] = (None, str(problem))
                if bound[name][0] is None:
                    missing.append(bound[name][1])
            for entry in bound[producer][0] or []:
                if entry.get("tool_name") == produce and entry.get("outcome") == "success":
                    row["status"] = "incompatible"
                    if is_tool_error(entry["result"]):
                        raise ValueError("The producer audit labels a rejected producing call as successful.")
                    payload = _payload(contract, entry["result"])
                    properties = (receiver_schemas or {}).get(row["receive_tool"], {}).get("properties", {})
                    incompatible = [key for key, value in payload.items()
                                    if wire_type_conflict(value, properties.get(key, {}))]
                    if incompatible:
                        raise ValueError(f"Observed producer wire has incompatible receiver types/nullability: {incompatible}")
                    row["observed_outputs"] += 1
            row["status"] = "needs_evidence"
            if missing or not row["observed_outputs"]:
                raise MissingSourceEvidence("; ".join(missing) or
                                            "The current producer audit did not exercise its declared producing tool.")
        except (OSError, KeyError, TypeError, ValueError) as problem:
            row["error"] = str(problem)
        else:
            row["passed"] = True
            row["status"] = "compatible"
    return rows


class HandoffAudit:
    """Pure evidence controller; execution and private member worlds belong to the driver."""

    def __init__(self, contracts, receiver_schemas=None):
        self.contracts = deepcopy(contracts)
        self.receiver_schemas = deepcopy(receiver_schemas or {})
        self.ledger = []
        self._outputs = [[] for _ in contracts]
        self._errors = [[] for _ in contracts]

    @staticmethod
    def _tools(contract):
        return (f"{contract['producer'].lower()}_{contract['produce_tool']}",
                f"{contract['recipient'].lower()}_{contract['receive_tool']}")

    def _source_event(self, index, args):
        contract = self.contracts[index]
        arguments = handoff_receiving_arguments(args, set(contract["payload"]),
                                                self.receiver_schemas.get(self._tools(contract)[1], {}))
        if arguments is None:
            return None
        wire = {key: arguments[key] for key in contract["payload"]}
        return next((event for payload, event in reversed(self._outputs[index])
                     if wire_values_equal(wire, payload)), None)

    def receiver_error(self, env, tool, args):
        """A receiving call must copy an earlier actual output, never fabricate a peer record."""
        matching = [index for index, contract in enumerate(self.contracts)
                    if env == contract["recipient"] and tool == self._tools(contract)[1]]
        if matching and not any(self._source_event(index, args) is not None for index in matching):
            return ("This receiving call is not an exact earlier successful producer output through its declared "
                    "payload_path. Prepare the source through public tools and forward its actual wire values.")
        return None

    def record(self, env, tool, args, result, before_hash, after_hash, clock):
        """Record one actual public call; controller-blocked attempts must not enter this ledger."""
        sequence = len(self.ledger)
        event = {"sequence": sequence, "environment": env, "tool_name": tool, "arguments": deepcopy(args),
                 "result": result, "outcome": "rejected" if is_tool_error(result) else "success",
                 "before_state_hash": before_hash, "after_state_hash": after_hash,
                 "current_time": clock, "source_events": {}}
        for index, contract in enumerate(self.contracts):
            produce, receive = self._tools(contract)
            if env == contract["recipient"] and tool == receive:
                source = self._source_event(index, args)
                if source is not None:
                    event["source_events"][str(index)] = source
                    if event["outcome"] == "rejected" and (before_hash != after_hash or not _native_refusal(result)):
                        self._errors[index].append(f"Receiver event {sequence} crashed or did not refuse the error atomically.")
                    elif event["outcome"] == "success" and before_hash == after_hash:
                        self._errors[index].append(f"Receiver event {sequence} acknowledged a source payload without a fresh receipt or native refusal.")
            if env == contract["producer"] and tool == produce and event["outcome"] == "success":
                try:
                    payload = _payload(contract, result)
                except (TypeError, ValueError) as problem:
                    self._errors[index].append(f"Producer event {sequence}: {problem}")
                else:
                    properties = self.receiver_schemas.get(receive, {}).get("properties", {})
                    for key, value in payload.items():
                        prefix = f"Producer wire field {key!r}: "
                        if (wire_type_conflict(value, properties.get(key, {}))
                                and not any(error.startswith(prefix) for error in self._errors[index])):
                            actual = "null" if value is None else type(value).__name__
                            self._errors[index].append(
                                f"{prefix}event {sequence} emitted JSON {actual}, incompatible with "
                                f"{receive}'s declared input type/nullability."
                            )
                    self._outputs[index].append((deepcopy(payload), sequence))
        self.ledger.append(event)

    def results(self):
        """Source-bound native receipt/readback/duplicate proof for every observed fresh transfer."""
        rows = []
        for index, contract in enumerate(self.contracts):
            produce, receive = self._tools(contract)
            local = [event for event in self.ledger if event["environment"] == contract["recipient"]
                     and (event["tool_name"] != receive or str(index) in event["source_events"])]
            completed, violations = scan_handoff_receipts(
                local, receive, set(contract["payload"]), self.receiver_schemas.get(receive, {}))
            witnesses = []
            for witness in completed:
                receipt = local[witness["receipt"]]
                witnesses.append({"payload": witness["payload"],
                                  "producer_event": receipt["source_events"][str(index)],
                                  "receive_event": receipt["sequence"],
                                  "read_event": local[witness["read"]]["sequence"],
                                  "duplicate_event": local[witness["duplicate"]]["sequence"]})
            fresh = []
            for event in local:
                if (event["tool_name"] == receive and event["outcome"] == "success"
                        and event["before_state_hash"] and event["after_state_hash"]
                        and event["before_state_hash"] != event["after_state_hash"]):
                    fresh.append(event["sequence"])
            errors = self._errors[index] + [
                f"Receiver event {local[violation['duplicate']]['sequence']} did not refuse a held-state duplicate atomically."
                for violation in violations]
            rows.append({"producer": contract["producer"], "recipient": contract["recipient"],
                         "produce_tool": produce, "receive_tool": receive,
                         "passed": bool(witnesses)
                                   and set(fresh) == {w["receive_event"] for w in witnesses} and not errors,
                         "required_receipts": 1, "fresh_receipts": len(fresh),
                         "completed_receipts": len(witnesses),
                         "pending_receipts": sorted(set(fresh) - {w["receive_event"] for w in witnesses}),
                         "witnesses": witnesses, "errors": errors})
        return rows

    def errors(self):
        """Native failures in any exercised tool, including helpers outside an edge."""
        errors = [error for check in self.results() for error in check["errors"]]
        for event in self.ledger:
            if is_tool_crash(event["result"]):
                errors.append(f"Call {event['sequence']} {event['tool_name']} crashed: {event['result']}")
            elif event["outcome"] == "rejected" and event["before_state_hash"] != event["after_state_hash"]:
                errors.append(f"Rejected call {event['sequence']} changed state")
        return errors
