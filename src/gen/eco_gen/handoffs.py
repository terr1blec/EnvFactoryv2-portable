"""Source-bound wire checks and evidence for a joint native ecosystem audit."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path

from src.gen import evidence
from src.gen.evidence import (
    handoff_payload, handoff_receiving_arguments, scan_handoff_receipts,
    wire_type_conflict, wire_values_equal,
)
from src.gen.patch import at
from src.utils.parser import json_object
from src.utils.tool_result import is_tool_crash, is_tool_error


def _native_refusal(result):
    try:
        return isinstance(json.loads(result), dict) and is_tool_error(result)
    except (TypeError, ValueError):
        return False


def check_handoff_sources(contracts, config, receiver_schemas=None):
    """Check all observed wires and retain every conflict without constructing worlds."""
    if not contracts:
        return []
    registry = json.loads(config.environment_config_path.read_text())
    bound, rows = {}, []
    for contract in contracts:
        producer, recipient = contract["producer"], contract["recipient"]
        produce = f"{producer.lower()}_{contract['produce_tool']}"
        row = {"producer": producer, "recipient": recipient, "produce_tool": produce,
               "receive_tool": f"{recipient.lower()}_{contract['receive_tool']}",
               "passed": False, "status": "needs_evidence", "source_hashes": {}, "observed_outputs": 0,
               "conflicts": []}
        rows.append(row)
        try:
            row["status"] = "invalid_source"
            for name in (producer, recipient):
                source = registry[name]
                if (not source.get("code_sha256") or hashlib.sha256(Path(source["path"]).read_bytes()).hexdigest()
                        != source["code_sha256"]):
                    raise ValueError(f"The published {name} source does not match its registry hash.")
                row["source_hashes"][name] = source["code_sha256"]
            if producer not in bound:
                try:
                    bound[producer] = evidence._admitted_ledger(registry, config, producer)
                except evidence.MissingSourceEvidence as problem:
                    bound[producer] = (None, str(problem))
            row["status"] = "needs_evidence"
            properties = (receiver_schemas or {}).get(row["receive_tool"], {}).get("properties", {})
            errors = []
            missing = bound[producer][1] if bound[producer][0] is None else None
            for index, entry in enumerate(bound[producer][0] or []):
                if entry.get("tool_name") != produce or entry.get("outcome") != "success":
                    continue
                try:
                    if is_tool_error(entry["result"]):
                        raise ValueError("The producer audit labels a rejected producing call as successful.")
                    payload = handoff_payload(contract, entry["result"], event=entry)
                except evidence.MissingSourceEvidence as problem:
                    missing = str(problem)
                    continue
                except (KeyError, TypeError, ValueError) as problem:
                    errors.append(f"Producer observed event {index}: {problem}")
                    continue
                if payload is None:
                    continue
                row["observed_outputs"] += 1
                for key, value in payload.items():
                    schema = properties.get(key, {})
                    if wire_type_conflict(value, schema):
                        row["conflicts"].append({"producer_event": index, "field": key,
                                                 "value": value, "receiver_schema": deepcopy(schema),
                                                 "status": payload.get("status")})
            if row["conflicts"]:
                fields = sorted({conflict["field"] for conflict in row["conflicts"]})
                errors.append(f"Observed producer wire has incompatible receiver types/nullability: {fields}")
            if errors:
                row.update(status="incompatible", error="; ".join(errors))
                continue
            if missing or not row["observed_outputs"]:
                raise evidence.MissingSourceEvidence(missing or "The current producer audit did not exercise a wire-emitting result.")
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
        self.terminal_probes = [[] for _ in contracts]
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
                    elif (event["outcome"] == "success" and before_hash == after_hash
                          and contract.get("duplicate", {}).get("mode", "reject") == "reject"):
                        self._errors[index].append(f"Receiver event {sequence} acknowledged a source payload without a fresh receipt or native refusal.")
            if env == contract["producer"] and tool == produce and event["outcome"] == "success":
                try:
                    payload = handoff_payload(contract, result, event=event)
                except (TypeError, ValueError) as problem:
                    self._errors[index].append(f"Producer event {sequence}: {problem}")
                else:
                    if payload is None:
                        continue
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

    def probe_terminal(self, manager, client, event):
        """Replay an actual earlier receipt in a copy of the just-settled recipient."""
        if event["outcome"] != "success":
            return
        for key, source in event["source_events"].items():
            index = int(key)
            contract = self.contracts[index]
            rule = contract.get("terminal_replay")
            current = event["arguments"]
            if not rule or current[rule["field"]] != rule["value"]:
                continue
            ids = rule["read_args"]
            prior = next((old for old in reversed(self.ledger[:event["sequence"]])
                          if old["outcome"] == "success" and key in old["source_events"]
                          and old["source_events"][key] < source and old["arguments"][rule["field"]] != rule["value"]
                          and all(old["arguments"][v] == current[v] for v in ids.values())), None)
            if prior is None:
                continue
            env = contract["recipient"]
            probe_client = client + "-terminal-probe"
            manager.get_or_create_client(probe_client, deepcopy(manager.get_config(client)))
            try:
                def read_status():
                    state = manager.get_config(probe_client)
                    read = manager.call_tool(probe_client, env.lower() + "_" + rule["read_tool"],
                                             {arg: current[field] for arg, field in ids.items()})
                    if not is_tool_error(read) and state == manager.get_config(probe_client):
                        try:
                            return at(json_object(read), rule["read_path"])
                        except (KeyError, IndexError, TypeError):
                            pass
                    return None

                before = read_status()
                initial_state = manager.get_config(probe_client)
                result = manager.call_tool(probe_client, event["tool_name"], deepcopy(prior["arguments"]))
                atomic = not is_tool_error(result) or manager.get_config(probe_client) == initial_state
                observed = read_status()
                passed = before == observed == rule["value"] and atomic and not is_tool_crash(result)
                self.terminal_probes[index].append({"earlier_receipt": prior["sequence"], "terminal_receipt": event["sequence"],
                    "expected": rule["value"], "before": before, "observed": observed, "passed": passed})
                if not passed:
                    self._errors[index].append(f"After stale delivery, {rule['read_tool']} did not preserve {rule['value']!r} "
                                               f"(observed {observed!r}).")
            finally:
                manager.close_client(probe_client)

    def results(self):
        """Source-bound native receipt/readback/duplicate proof for every observed fresh transfer."""
        rows = []
        for index, contract in enumerate(self.contracts):
            produce, receive = self._tools(contract)
            local = [event for event in self.ledger if event["environment"] == contract["recipient"]]
            completed, violations = scan_handoff_receipts(
                local, receive, set(contract["payload"]), self.receiver_schemas.get(receive, {}),
                duplicate=contract.get("duplicate"), source_edge=str(index))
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
                if (str(index) in event["source_events"] and event["outcome"] == "success"
                        and event["before_state_hash"] and event["after_state_hash"]
                        and event["before_state_hash"] != event["after_state_hash"]):
                    fresh.append(event["sequence"])
            errors = self._errors[index] + [
                f"Receiver event {local[violation['duplicate']]['sequence']} violated the duplicate "
                f"policy {contract.get('duplicate', {}).get('mode', 'reject')} in the held state."
                for violation in violations]
            rows.append({"producer": contract["producer"], "recipient": contract["recipient"],
                         "produce_tool": produce, "receive_tool": receive,
                         "passed": bool(witnesses)
                                   and set(fresh) == {w["receive_event"] for w in witnesses} and not errors
                                   and ("terminal_replay" not in contract or bool(self.terminal_probes[index])),
                         **({"terminal_probes": self.terminal_probes[index]} if "terminal_replay" in contract else {}),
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
            elif event.get("expected_refusal") and not _native_refusal(event["result"]):
                errors.append(f"Call {event['sequence']} {event['tool_name']} did not return the expected native refusal")
            elif event["outcome"] == "rejected" and event["before_state_hash"] != event["after_state_hash"]:
                errors.append(f"Rejected call {event['sequence']} changed state")
        return errors
