"""Shared wire and receipt evidence contracts, independent of ecosystem generation."""

import json

import pytest

from src.gen.evidence import contains_wire_payload, handoff_payload, scan_handoff_receipts, wire_type_conflict


def payload():
    return {"id": "C1", "lot": "L1", "revision": 1, "supersedes": None}


def receipt_ledger(wire):
    held = "1" * 64
    return [
        {"tool_name": "plant_import_result", "outcome": "success", "arguments": json.dumps(wire),
         "result": '{"status":"IMPORTED"}', "before_state_hash": "0" * 64, "after_state_hash": held},
        {"tool_name": "plant_import_result", "outcome": "rejected", "arguments": json.dumps(wire),
         "result": '{"error":{"code":"DUPLICATE"}}', "before_state_hash": held, "after_state_hash": held},
        {"tool_name": "plant_lookup", "outcome": "success", "arguments": '{"record_type":"result","business_id":"C1"}',
         "result": json.dumps({"items": [wire]}), "before_state_hash": held, "after_state_hash": held},
    ]


def receiver_schema(*, required_hint=False):
    return {"properties": {**{key: {} for key in payload()},
                           "purchase_order_id": {"nullable": True}},
            "required": list(payload()) + (["purchase_order_id"] if required_hint else [])}


@pytest.mark.parametrize("expected,actual,equal", [
    (1, True, False), (True, 1, False), (1, 1.0, True),
    (1, "1", False), (None, "null", False),
    ({"x": [1, {"valid": False}]}, {"x": [True, {"valid": 0}]}, False),
    ({"x": [1, {"valid": False}]}, {"x": [1.0, {"valid": False}]}, True),
])
def test_readback_equality_respects_json_types(expected, actual, equal):
    assert contains_wire_payload({"response": {"value": actual}}, {"value": expected}) is equal


@pytest.mark.parametrize("value,schema,conflict", [
    (None, {"type": "string"}, True),
    (None, {"type": "string", "nullable": True}, False),
    (None, {"type": "null"}, False),
    ("null", {"type": "null"}, True),
    (True, {"type": "integer"}, True),
    (False, {"type": "number"}, True),
    (1, {"type": "integer"}, False),
    (1.0, {"type": "integer"}, False),
    (1.5, {"type": "integer"}, True),
    (1, {"type": "number"}, False),
    (1.5, {"type": "number"}, False),
    ("1", {"type": "number"}, True),
    (1, {"type": "boolean"}, True),
    (False, {"type": "boolean"}, False),
    ({}, {"type": "array"}, True),
    ([], {"type": "array"}, False),
    ([], {"type": "object"}, True),
    ({"nested": None}, {"type": "object"}, False),
    (None, {"type": ["string", "null"]}, False),
    (True, {"type": ["string", "number"]}, True),
    (None, {"anyOf": [{"type": "string"}, {"type": "null"}]}, False),
    (None, {"anyOf": [{"type": "string"}, {"type": "number"}]}, True),
    (1, {"anyOf": [{"type": "string"}, {"type": "integer"}]}, False),
    (None, {"type": "string", "anyOf": [{"type": "null"}]}, True),
    (None, {}, False),
    (None, {"$ref": "#/$defs/Unknown"}, False),
    (None, {"type": []}, False),
    (None, {"type": "unsupported"}, False),
    (None, {"anyOf": [{"type": "string"}, {}]}, False),
    (None, {"type": ["string", "unsupported"]}, False),
    ("FAIL", {"type": "string", "enum": ["PASS"]}, False),
    ("not a date", {"type": "string", "format": "date-time"}, False),
])
def test_wire_type_check_only_reports_provable_primitive_conflicts(value, schema, conflict):
    assert wire_type_conflict(value, schema) is conflict


@pytest.mark.parametrize("read_first", [False, True])
@pytest.mark.parametrize("arguments", ['{}', '{"record_type":"result","business_id":"C1"}'])
@pytest.mark.parametrize("receipt_result", ['{"status":"IMPORTED"}', "Imported C1"])
def test_public_lists_and_generic_getters_prove_readback_without_argument_mapping(read_first, arguments, receipt_result):
    wire = payload()
    ledger = receipt_ledger(wire)
    ledger[0]["result"] = receipt_result
    ledger[-1]["arguments"] = arguments
    if read_first:
        ledger[1], ledger[2] = ledger[2], ledger[1]
    witnesses, violations = scan_handoff_receipts(ledger, "plant_import_result", set(wire), {})
    assert not violations and len(witnesses) == 1
    assert witnesses[0]["receipt"] == 0
    assert witnesses[0]["read"] == (1 if read_first else 2)
    assert witnesses[0]["duplicate"] == (2 if read_first else 1)
    assert witnesses[0]["payload"] == wire


@pytest.mark.parametrize("missing", ["read", "duplicate", "both"])
def test_pending_receipt_diagnostics_identify_only_the_missing_components(missing):
    ledger = receipt_ledger(payload())
    if missing in {"read", "both"}:
        ledger.pop(2)
    if missing in {"duplicate", "both"}:
        ledger.pop(1)
    pending = []
    assert scan_handoff_receipts(ledger, "plant_import_result", set(payload()), {}, pending=pending) == ([], [])
    assert len(pending) == 1 and pending[0]["receipt"] == 0
    assert (pending[0]["read"] is None) == (missing in {"read", "both"})
    assert (pending[0]["duplicate"] is None) == (missing in {"duplicate", "both"})


@pytest.mark.parametrize("broken", [
    "missing_duplicate", "duplicate_before_receipt", "success_noop", "success_error_body", "rejected_success_body",
    "raw_exception", "duplicate_writes", "duplicate_missing_hash", "duplicate_empty_hash", "duplicate_different_state",
    "duplicate_extra_argument", "duplicate_changed_value", "duplicate_wrong_tool", "read_different_state", "read_missing_hash",
    "receipt_noop", "receipt_missing_hash", "receipt_extra_argument", "wrong_read_values",
    "duplicate_unknown_outcome", "duplicate_nonstring_outcome", "duplicate_nonstring_result",
    "duplicate_transport_refusal", "duplicate_malformed_call",
])
def test_member_receipt_evidence_still_requires_the_native_atomic_triplet(broken):
    wire = payload()
    ledger = receipt_ledger(wire)
    receipt, duplicate, read = ledger
    if broken == "missing_duplicate":
        ledger.remove(duplicate)
    elif broken == "duplicate_before_receipt":
        ledger[0], ledger[1] = duplicate, receipt
    elif broken == "success_noop":
        duplicate.update(outcome="success", result='{"duplicate":true}')
    elif broken == "success_error_body":
        duplicate["outcome"] = "success"
    elif broken == "rejected_success_body":
        duplicate["result"] = '{"duplicate":true}'
    elif broken == "raw_exception":
        duplicate["result"] = "Error calling plant_import_result: duplicate guard crashed"
    elif broken == "duplicate_writes":
        duplicate["after_state_hash"] = "2" * 64
    elif broken == "duplicate_missing_hash":
        duplicate.pop("after_state_hash")
    elif broken == "duplicate_empty_hash":
        duplicate.update(before_state_hash="", after_state_hash="")
    elif broken == "duplicate_different_state":
        duplicate.update(before_state_hash="2" * 64, after_state_hash="2" * 64)
    elif broken == "duplicate_extra_argument":
        duplicate["arguments"] = json.dumps({**wire, "unknown": "value"})
    elif broken == "duplicate_changed_value":
        duplicate["arguments"] = json.dumps({**wire, "revision": True})
    elif broken == "duplicate_wrong_tool":
        duplicate["tool_name"] = "plant_other_import"
    elif broken == "read_different_state":
        read.update(before_state_hash="2" * 64, after_state_hash="2" * 64)
    elif broken == "read_missing_hash":
        read.pop("before_state_hash")
    elif broken == "receipt_noop":
        receipt["before_state_hash"] = receipt["after_state_hash"]
    elif broken == "receipt_missing_hash":
        receipt.pop("after_state_hash")
    elif broken == "receipt_extra_argument":
        receipt["arguments"] = json.dumps({**wire, "unknown": "value"})
    elif broken == "duplicate_unknown_outcome":
        duplicate["outcome"] = "unknown"
    elif broken == "duplicate_nonstring_outcome":
        duplicate["outcome"] = ["rejected"]
    elif broken == "duplicate_nonstring_result":
        duplicate["result"] = {"error": "not a recorded tool result"}
    elif broken == "duplicate_transport_refusal":
        duplicate["result"] = "[Tool call limit reached]"
    elif broken == "duplicate_malformed_call":
        duplicate.update(outcome="error", result="Error calling plant_import_result: unknown tool")
    else:
        read["result"] = json.dumps({"items": [{**wire, "revision": True}]})
    witnesses, violations = scan_handoff_receipts(ledger, "plant_import_result", set(wire), {})
    assert not witnesses
    assert bool(violations) is (broken in {"success_noop", "raw_exception", "duplicate_writes"})


@pytest.mark.parametrize("bad_result,outcome,writes", [
    ('{"duplicate":true}', "success", False),
    ('{"duplicate":true}', "success", True),
    ("Error calling plant_import_result: duplicate guard crashed", "error", False),
])
def test_a_complete_triplet_cannot_hide_a_later_bad_exact_duplicate(bad_result, outcome, writes):
    wire = payload()
    ledger = receipt_ledger(wire)
    bad = {**ledger[1], "outcome": outcome, "result": bad_result}
    if writes:
        bad["after_state_hash"] = "2" * 64
    ledger.append(bad)
    witnesses, violations = scan_handoff_receipts(ledger, "plant_import_result", set(wire), {})
    assert len(witnesses) == len(violations) == 1
    assert violations[0]["receipt"] == 0 and violations[0]["duplicate"] == 3


@pytest.mark.parametrize("transition", ["stale", "missing_before", "missing_after", "continuous_return"])
def test_duplicate_violation_requires_a_continuous_hash_chain_from_its_receipt(transition):
    wire = payload()
    ledger = receipt_ledger(wire)
    held, changed = "1" * 64, "2" * 64
    write = {"tool_name": "plant_update", "arguments": "{}", "result": '{"updated":true}',
             "outcome": "success", "before_state_hash": held, "after_state_hash": changed}
    if transition == "missing_before":
        write.pop("before_state_hash")
    elif transition == "missing_after":
        write.pop("after_state_hash")
    ledger.insert(1, write)
    if transition == "continuous_return":
        ledger.insert(2, {**write, "before_state_hash": changed, "after_state_hash": held})
    duplicate = ledger[-2]
    duplicate.update(outcome="success", result='{"duplicate":true}')
    witnesses, violations = scan_handoff_receipts(ledger, "plant_import_result", set(wire), {})
    assert not witnesses
    assert bool(violations) is (transition == "continuous_return")


def test_nullable_null_transport_is_normalized_for_member_duplicate_evidence():
    wire = payload()
    ledger = receipt_ledger(wire)
    ledger[1]["arguments"] = json.dumps({**wire, "supersedes": "null"})
    schema = {"properties": {"supersedes": {"nullable": True}}}
    witnesses, violations = scan_handoff_receipts(ledger, "plant_import_result", set(wire), schema)
    assert len(witnesses) == 1 and not violations
    assert witnesses[0]["arguments"]["supersedes"] is None
    assert scan_handoff_receipts(ledger, "plant_import_result", set(wire), {}) == ([], [])
    ledger[1].update(outcome="success", result='{"duplicate":true}')
    assert scan_handoff_receipts(ledger, "plant_import_result", set(wire), schema)[1]
    assert not scan_handoff_receipts(ledger, "plant_import_result", set(wire), {})[1]


@pytest.mark.parametrize("hint,duplicate_hint", [("PO-39", "PO-39"), (None, "null")])
def test_optional_receiver_hints_are_part_of_duplicate_identity_but_not_public_wire(hint, duplicate_hint):
    wire = payload()
    ledger = receipt_ledger(wire)
    ledger[0]["arguments"] = json.dumps({**wire, "purchase_order_id": hint})
    ledger[1]["arguments"] = json.dumps({**wire, "purchase_order_id": duplicate_hint})
    schema = receiver_schema()
    witnesses, violations = scan_handoff_receipts(ledger, "plant_import_result", set(wire), schema)
    assert len(witnesses) == 1 and not violations
    assert witnesses[0]["payload"] == wire
    assert witnesses[0]["arguments"] == {**wire, "purchase_order_id": hint}
    ledger.append({**ledger[1], "outcome": "success", "result": '{"duplicate":true}'})
    witnesses, violations = scan_handoff_receipts(ledger, "plant_import_result", set(wire), schema)
    assert len(witnesses) == 1 and len(violations) == 1
    assert violations[0]["receipt"] == 0 and violations[0]["duplicate"] == 3


@pytest.mark.parametrize("broken", ["changed_hint", "omitted_hint", "unknown_hint", "required_hint", "missing_wire"])
def test_receiver_hints_do_not_relax_exact_call_or_wire_requirements(broken):
    wire = payload()
    ledger = receipt_ledger(wire)
    schema = receiver_schema(required_hint=broken == "required_hint")
    args = {**wire, "purchase_order_id": "PO-39"}
    ledger[0]["arguments"] = json.dumps(args)
    duplicate = dict(args)
    if broken == "changed_hint":
        duplicate["purchase_order_id"] = "PO-40"
    elif broken == "omitted_hint":
        duplicate.pop("purchase_order_id")
    elif broken == "unknown_hint":
        duplicate["unknown"] = "value"
    elif broken == "missing_wire":
        duplicate.pop("lot")
    ledger[1]["arguments"] = json.dumps(duplicate)
    assert scan_handoff_receipts(ledger, "plant_import_result", set(wire), schema) == ([], [])


@pytest.mark.parametrize("nested", [False, True])
def test_nonfinite_wire_cannot_prove_a_member_receipt(nested):
    wire = {**payload(), "revision": {"values": [float("inf")]} if nested else float("inf")}
    ledger = receipt_ledger(wire)
    assert scan_handoff_receipts(ledger, "plant_import_result", set(wire), {}) == ([], [])


def test_nonfinite_producer_wire_is_rejected():
    contract = {"payload_path": ["wire"], "payload": payload()}
    raw = json.dumps({"wire": {**payload(), "revision": {"values": [float("inf")]}}, "local": "audit"})
    with pytest.raises(ValueError):
        handoff_payload(contract, raw)


def test_interleaved_receipts_keep_immediate_duplicate_proof_and_allow_later_reads():
    wire = payload()
    first = receipt_ledger(wire)
    other = receipt_ledger({**wire, "id": "C2"})
    other[0].update(before_state_hash="1" * 64, after_state_hash="2" * 64)
    for event in [first[2], *other[1:]]:
        event.update(before_state_hash="2" * 64, after_state_hash="2" * 64)
    ledger = [first[0], first[1], other[0], other[1], first[2], other[2]]
    witnesses, violations = scan_handoff_receipts(ledger, "plant_import_result", set(wire), {})
    assert {w["receipt"] for w in witnesses} == {0, 2}
    assert not violations


def test_later_expiry_refusal_is_not_proof_of_duplicate_safety():
    wire = payload()
    receipt, duplicate, read = receipt_ledger(wire)
    clock = {"tool_name": "advance_time", "arguments": "{}", "result": '{"success":true}',
             "outcome": "success", "before_state_hash": "1" * 64, "after_state_hash": "2" * 64}
    read.update(before_state_hash="2" * 64, after_state_hash="2" * 64)
    duplicate.update(before_state_hash="2" * 64, after_state_hash="2" * 64,
                     result='{"error":{"code":"EXPIRED"}}')
    assert scan_handoff_receipts([receipt, clock, read, duplicate], "plant_import_result", set(wire), {}) == ([], [])


@pytest.mark.parametrize("result,outcome,writes", [
    ('{"duplicate":true}', "success", False),
    ('{"duplicate":true}', "success", True),
    ('Error calling plant_import_result: crashed', "error", False),
    ('{"error":{"code":"DUPLICATE"}}', "rejected", True),
])
def test_read_after_an_unrelated_write_still_exposes_bad_duplicate(result, outcome, writes):
    wire = payload()
    receipt, duplicate, read = receipt_ledger(wire)
    write = {"tool_name": "plant_update_other", "arguments": "{}", "result": '{"updated":true}',
             "outcome": "success", "before_state_hash": "1" * 64, "after_state_hash": "2" * 64}
    read.update(before_state_hash="2" * 64, after_state_hash="2" * 64)
    duplicate.update(before_state_hash="2" * 64, after_state_hash=("3" if writes else "2") * 64,
                     result=result, outcome=outcome)
    witnesses, violations = scan_handoff_receipts([receipt, write, read, duplicate], "plant_import_result", set(wire), {})
    assert not witnesses and len(violations) == 1


@pytest.mark.parametrize("read_time,declared,equal", [
    ("2026-08-03T13:00:00Z", True, True),
    ("2026-08-03T15:00:00+02:00", True, True),
    ("2026-08-03T13:00:01Z", True, False),
    ("2026-08-03T13:00:00", True, False),
    ("2026-08-03T13:00:00Z", False, False),
])
def test_only_declared_datetime_readbacks_compare_instants(read_time, declared, equal):
    wire = {**payload(), "observed_at": "2026-08-03T13:00:00+00:00"}
    schema = {"properties": {"observed_at": {"type": "string", **({"format": "date-time"} if declared else {})}}}
    ledger = receipt_ledger(wire)
    ledger[2]["result"] = json.dumps({"wire": {**wire, "observed_at": read_time}})
    witnesses, violations = scan_handoff_receipts(ledger, "plant_import_result", set(wire), schema)
    assert bool(witnesses) is equal and not violations
    # A semantic read does not permit changing the original receiving arguments.
    ledger[1]["arguments"] = json.dumps({**wire, "observed_at": "2026-08-03T13:00:00Z"})
    assert scan_handoff_receipts(ledger, "plant_import_result", set(wire), schema) == ([], [])


@pytest.mark.parametrize("sent,read,equal", [
    ("2026-08-03T13:00:00.0000001Z", "2026-08-03T13:00:00.0000002Z", False),
    ("2026-08-03T13:00:00.1234567Z", "2026-08-03T15:00:00.12345670+02:00", True),
    ("2026-08-03T13:00:00.9999999Z", "2026-08-03T13:00:01Z", False),
])
def test_datetime_readback_preserves_submicrosecond_precision(sent, read, equal):
    wire = {**payload(), "observed_at": sent}
    schema = {"properties": {"observed_at": {"type": "string", "format": "date-time"}}}
    ledger = receipt_ledger(wire)
    ledger[2]["result"] = json.dumps({"wire": {**wire, "observed_at": read}})
    witnesses, violations = scan_handoff_receipts(ledger, "plant_import_result", set(wire), schema)
    assert bool(witnesses) is equal and not violations
