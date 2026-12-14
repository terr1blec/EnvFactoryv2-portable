"""Source-bound handoffs: wire evidence, native atomic receipts, and exact-scope recovery."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.gen.eco_gen.handoffs import HandoffAudit, check_handoff_sources
from src.gen.eco_gen.registry import handoff_fingerprint, load_ecosystems, native_handoff_passed, save_ecosystems, usable_ecosystems, validate_ecosystem
from src.gen.evidence import admitted_handoff_payloads, contains_wire_payload, handoff_payload, scan_handoff_receipts, wire_type_conflict


def with_design_cases(spec, edges=None):
    """Supply viable public-interface fixtures to tests whose focus is a different design constraint."""
    edges = spec.get("handoffs", []) if edges is None else edges
    if edges:
        for edge in edges:
            edge["rules"] = "The producer owns the decision. The recipient records it once and exposes its current status."
            edge.setdefault("duplicate", {"mode": "reject"})
        edge = edges[0]
        prefix = edge["recipient"].lower() + "_"
        spec["acceptance_cases"] = [
            {"id": status, "calls": [
                {"tool": edge["producer"].lower() + "_" + edge["produce_tool"], "arguments": {"status": status}},
                {"tool": prefix + edge["receive_tool"], "arguments": {"$result": 0, "path": edge["payload_path"]}},
                {"tool": prefix + "lookup", "arguments": {"id": "E1"}}],
             "assertions": [{"target": "result", "call": 2, "path": ["status"], "equals": status}]}
            for status in ("accepted", "withdrawn")]
    return spec


def quantity_case(expected):
    return {"id": "private_quantity_probe", "calls": [
        {"tool": "producer_emit", "arguments": {"quantity": 3}},
        {"tool": "recipient_prepare", "arguments": {"record_id": {"$result": 0, "path": ["record_id"]}}},
        {"tool": "recipient_receive", "arguments": {"$result": 0, "path": []}},
        {"tool": "recipient_lookup", "arguments": {"business_id": {"$result": 0, "path": ["record_id"]}}}],
        "assertions": [{"target": "result", "call": 3, "path": ["record", "value"], "equals": expected}]}


@pytest.mark.asyncio
@pytest.mark.parametrize("expected", [6, 7])
async def test_design_cases_gate_normal_publication_and_replay_real_wire(tmp_path, monkeypatch, expected):
    from src.gen.eco_gen.grade import regression_requirements
    from src.gen.eco_gen.registry import render_ecosystem
    from tests.test_ecosystem_grade import library

    gen, original, base, seen, entries = library(tmp_path, monkeypatch)
    spec = deepcopy(original)
    spec["handoffs"][0]["rules"] = "Producer owns the quantity. Recipient stores the doubled result against its order."
    spec["acceptance_cases"] = [quantity_case(expected)]
    interface = render_ecosystem(spec)
    assert "recipient_lookup" in interface and "private_quantity_probe" not in interface
    assert "`producer_emit` → `recipient_receive`" in interface
    assert 'Exact repeat, with no writes: {"mode": "reject"}' in interface
    assert "recipient_receive: named arguments ['record_id', 'value']" in interface
    assert handoff_fingerprint(original) != handoff_fingerprint(spec)
    save_ecosystems(gen.config.ecosystem_config_path, {"Linked": spec})
    folder = tmp_path / "acceptance"
    folder.mkdir()
    audit = await gen._recover_handoffs(spec, base, folder)
    receipt = load_ecosystems(gen.config.ecosystem_config_path)["Linked"]["handoff_validation"]
    assert native_handoff_passed(spec, audit) == receipt["passed"] == (expected == 6)
    rows = json.loads((folder / "regressions.json").read_text())["regressions"]
    assert rows[0]["observed"] == [6] and rows[0]["passed"] == (expected == 6)
    assert not seen and not regression_requirements(gen, "Linked")
    if expected == 6:
        assert (folder / "replay.json").is_file()
        spec["acceptance_cases"][0]["assertions"][0]["equals"] = 7
        assert not usable_ecosystems({"Linked": {**spec, "handoff_validation": receipt}}, list(entries), 2,
                                     {m: e["code_sha256"] for m, e in entries.items()})


@pytest.mark.asyncio
async def test_native_publication_preserves_relative_evidence_path(tmp_path, monkeypatch):
    from tests.test_ecosystem_grade import library

    gen, original, base, seen, entries = library(tmp_path, monkeypatch)
    spec = deepcopy(original)
    spec["acceptance_cases"] = [quantity_case(6)]
    save_ecosystems(gen.config.ecosystem_config_path, {"Linked": spec})
    monkeypatch.chdir(tmp_path)
    folder = Path("portable-evidence")
    folder.mkdir()
    audit = await gen._recover_handoffs(spec, base, folder)
    receipt = load_ecosystems(gen.config.ecosystem_config_path)["Linked"]["handoff_validation"]
    assert native_handoff_passed(spec, audit)
    assert receipt["artifact"] == "portable-evidence/replay.json"
    assert Path(receipt["artifact"]).is_file()
    assert "name" not in json.loads(gen.config.ecosystem_config_path.read_text())["Linked"]
    assert not seen


NATIVE_SOURCE = r'''from copy import deepcopy
from pydantic import BaseModel, Field
from src.utils.decorator import tool

class State(BaseModel):
    current_time: str = "2026-07-20T14:00:00Z"
    next_id: int = 1
    prepared: list[str] = Field(default_factory=list)
    rows: dict = Field(default_factory=dict)

class Producer:
    def __init__(self, config: dict):
        self.config = State(**config)
    @tool
    def emit(self, quantity: int) -> dict:
        """Issue a calculated result with a new business ID.

        Args:
            quantity: Source quantity.
        """
        record_id = f"R{self.config.next_id}"
        self.config.next_id += 1
        wire = {"record_id": record_id, "value": quantity * 2}
        self.config.rows[record_id] = wire
        return deepcopy(wire)
    @tool
    def note(self) -> str:
        """Read the source operator's status."""
        return "Source operator ready"

class Recipient:
    def __init__(self, config: dict):
        self.config = State(**config)
    @tool
    def prepare(self, record_id: str) -> dict:
        """Create the recipient's local order before receipt.

        Args:
            record_id: Source business ID.
        """
        if record_id not in self.config.prepared:
            self.config.prepared.append(record_id)
        return {"prepared": record_id}
    @tool
    def receive(self, record_id: str, value: int) -> dict:
        """Receive a result against a prepared local order.

        Args:
            record_id: Source business ID.
            value: Calculated source value.
        """
        if record_id not in self.config.prepared:
            return {"error": {"code": "PREREQUISITE_REQUIRED"}}
        if record_id in self.config.rows:
            return {"error": {"code": "DUPLICATE"}}
        self.config.rows[record_id] = {"record_id": record_id, "value": value}
        return {"received": record_id}
    @tool
    def lookup(self, business_id: str) -> dict:
        """Read the stored incoming result by its business ID.

        Args:
            business_id: Source business ID.
        """
        return {"record": deepcopy(self.config.rows.get(business_id))}
    @tool
    def remove(self, business_id: str) -> dict:
        """Remove a stored result so its order may receive it again.

        Args:
            business_id: Source business ID.
        """
        self.config.rows.pop(business_id, None)
        return {"removed": business_id}

TOOL_CLASS = Producer
DATABASE_SCHEMA = [State]
'''


def native_library(tmp_path, *, source=NATIVE_SOURCE):
    """Frozen native sources and admitted audit input with results from actual public calls."""
    from src.tools.tool_manager import ToolManager
    from src.utils.hashing import sha256_json

    judges = tmp_path / "judges"
    judges.mkdir()
    registry = {}
    manager = ToolManager(builtin_config_path="")
    try:
        for name in ("Producer", "Recipient"):
            path = tmp_path / f"{name}.py"
            path.write_text(source.replace("TOOL_CLASS = Producer", f"TOOL_CLASS = {name}"))
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            registry[name] = {"path": str(path), "code_sha256": digest}
            assert manager.register_server(name, str(path))
            client = f"{name}-admitted"
            manager.get_or_create_client(client, manager.default_world(name))
            ledger = []
            for tool, args in (("producer_emit", {"quantity": 2}), ("producer_note", {})) if name == "Producer" else ():
                before = manager.get_config(client)
                result = manager.call_tool(client, tool, args)
                after = manager.get_config(client)
                ledger.append({"tool_name": tool, "arguments": args, "result": result, "outcome": "success",
                               "before_state_hash": sha256_json(before, strict=True),
                               "after_state_hash": sha256_json(after, strict=True)})
            (judges / f"{name}.json").write_text(json.dumps({"scenarios": [{
                "decision": True, "code_hash": digest, "tool_ledger": ledger}]}))
    finally:
        manager.shutdown()
    path = tmp_path / "environment_config.json"
    path.write_text(json.dumps(registry))
    return SimpleNamespace(environment_config_path=path, judge_folder=judges, max_interaction_steps=40), registry


@pytest.mark.parametrize("broken", [None, "duplicate_noop", "corrupt_read"])
def test_actual_native_receipt_proof_and_reacceptance_after_removal(tmp_path, broken):
    from src.tools.tool_manager import ToolManager
    from src.utils.hashing import sha256_json

    source = NATIVE_SOURCE
    if broken == "duplicate_noop":
        source = source.replace('return {"error": {"code": "DUPLICATE"}}', 'return {"duplicate": True}')
    elif broken == "corrupt_read":
        source = source.replace('return {"record": deepcopy(self.config.rows.get(business_id))}',
                                'return {"record": {**self.config.rows[business_id], "value": -1}}')
    base, registry = native_library(tmp_path, source=source)
    manager = ToolManager(str(base.environment_config_path), builtin_config_path="")
    edge = {"producer": "Producer", "recipient": "Recipient", "produce_tool": "emit", "receive_tool": "receive",
            "payload_path": [], "payload": {"record_id": "example", "value": 0}}
    audit = HandoffAudit([edge], {s["function"]["name"]: s["function"]["parameters"]
                                   for s in manager.filter_tools(["Producer", "Recipient"])})
    def call(name, tool, args):
        assert audit.receiver_error(name, tool, args) is None
        client = f"{name}-test"
        before = manager.get_config(client)
        result = manager.call_tool(client, tool, args)
        after = manager.get_config(client)
        audit.record(name, tool, args, result, sha256_json(before, strict=True), sha256_json(after, strict=True),
                     after["current_time"])
        return json.loads(result)
    try:
        for name in registry:
            manager.get_or_create_client(f"{name}-test", manager.default_world(name))
        wire = call("Producer", "producer_emit", {"quantity": 3})
        assert wire == {"record_id": "R1", "value": 6}
        assert audit.receiver_error("Recipient", "recipient_receive", {**wire, "value": True})
        assert call("Recipient", "recipient_receive", wire)["error"]["code"] == "PREREQUISITE_REQUIRED"
        call("Recipient", "recipient_prepare", {"record_id": wire["record_id"]})
        for number in (1, 2):
            if number == 2:
                call("Recipient", "recipient_remove", {"business_id": wire["record_id"]})
            assert call("Recipient", "recipient_receive", wire) == {"received": wire["record_id"]}
            call("Recipient", "recipient_lookup", {"business_id": wire["record_id"]})
            call("Recipient", "recipient_receive", wire)
            row = audit.results()[0]
            assert row["passed"] is (broken is None)
            assert row["fresh_receipts"] == number
            if broken is None:
                assert row["completed_receipts"] == number and not row["errors"]
                assert all(w["producer_event"] < w["receive_event"] for w in row["witnesses"])
            elif broken == "duplicate_noop":
                assert row["errors"]
            else:
                assert row["completed_receipts"] == 0
    finally:
        manager.shutdown()

def contract():
    return {"producer": "Lab", "recipient": "Plant", "produce_tool": "issue_result",
            "receive_tool": "import_result", "payload_path": [],
            "payload": {"id": "C1", "lot": "L1", "revision": 1, "supersedes": None}}


def spec():
    return {"name": "Port", "description": "A lab and its terminal.", "keywords": ["produce"],
            "environments": {"Lab": "Issues test results", "Plant": "Receives test results"},
            "handoffs": [contract()]}


def receiver_schema(*, required_hint=False):
    return {"properties": {**{key: {} for key in contract()["payload"]},
                           "purchase_order_id": {"nullable": True}},
            "required": list(contract()["payload"]) + (["purchase_order_id"] if required_hint else [])}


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


@pytest.mark.parametrize("change", ["valid", "wrong_id", "changed_record", "empty", "second_write", "refused", "unrelated_read"])
def test_return_existing_requires_the_original_public_receipt(change):
    wire = contract()["payload"]
    ledger = receipt_ledger(wire)
    first, repeat, read = ledger
    first["result"] = json.dumps({"receipt_id": "R1", "record": wire})
    repeat.update(outcome="success", result=first["result"])
    read["result"] = json.dumps({"items": [{"receipt_id": "R1", "wire": wire}]})
    if change == "wrong_id":
        repeat["result"] = '{"receipt_id":"R2"}'
    elif change == "changed_record":
        repeat["result"] = json.dumps({"receipt_id": "R1", "record": {**wire, "lot": "another"}})
    elif change == "empty":
        repeat["result"] = '{}'
    elif change == "second_write":
        repeat["after_state_hash"] = "edited"
    elif change == "refused":
        repeat.update(outcome="rejected", result='{"error":"duplicate"}')
    elif change == "unrelated_read":
        read["result"] = json.dumps({"items": [{"receipt_id": "R1"}, {"receipt_id": "R2", "wire": wire}]})
    witnesses, defects = scan_handoff_receipts(ledger, first["tool_name"], set(wire), {},
        duplicate={"mode": "return_existing", "receipt_path": ["receipt_id"]})
    assert bool(witnesses) == (change == "valid")
    assert bool(defects) == (change not in ("valid", "unrelated_read"))


@pytest.mark.parametrize("late_id", ["RCPT-A", "WRONG"])
def test_two_senders_to_one_endpoint_preserve_each_others_state_transitions(late_id):
    edges = [{"producer": name, "produce_tool": "export", "recipient": "Cashier", "receive_tool": "pay",
              "payload_path": [], "payload": {"order_id": name},
              "duplicate": {"mode": "return_existing", "receipt_path": ["receipt_id"]}} for name in ("A", "B")]
    audit = HandoffAudit(edges)
    before = "initial"
    for name in ("A", "B"):
        payload = {"order_id": name}
        receipt = {"receipt_id": "RCPT-" + name}
        audit.record(name, name.lower() + "_export", {}, json.dumps(payload), "source", "source", None)
        audit.record("Cashier", "cashier_pay", payload, json.dumps(receipt), before, name, None)
        audit.record("Cashier", "cashier_pay", payload, json.dumps(receipt), name, name, None)
        audit.record("Cashier", "cashier_get", {}, json.dumps({**receipt, **payload}), name, name, None)
        before = name
    audit.record("Cashier", "cashier_pay", {"order_id": "A"}, json.dumps({"receipt_id": late_id}), "B", "B", None)
    first, second = audit.results()
    assert first["fresh_receipts"] == second["fresh_receipts"] == 1
    assert second["passed"]
    assert first["passed"] == (late_id == "RCPT-A")


def test_each_design_transfer_uses_its_own_export_and_member_view_hides_answers():
    from src.gen.eco_gen.registry import render_ecosystem
    from src.gen.eco_gen.repair_evidence import validate_case_routes
    design = with_design_cases(spec())
    edge = design["handoffs"][0]
    design["environments"]["Store"] = "Archives a copy."
    design["handoffs"].append({**edge, "producer": "Plant", "recipient": "Store", "rules": "Store-only details."})
    design["environments"]["Records"] = "Archives historic records."
    case = design["acceptance_cases"][0]
    full = render_ecosystem(design)
    for member in ("Lab", "Plant"):
        view = render_ecosystem(design, member=member)
        assert edge["rules"] in view and case["id"] not in view.split("Public operations used")[1]
        assert ("Store-only details." in view) == (member == "Plant")
    assert "Store-only details." in full
    validate_case_routes([case], design["handoffs"])
    bad = deepcopy(case)
    bad["calls"].insert(1, {"tool": "lab_preview", "arguments": {}})
    bad["calls"][2]["arguments"]["$result"] = 1
    bad["assertions"][0]["call"] += 1
    with pytest.raises(ValueError, match="call 2"):
        validate_case_routes([case, bad], design["handoffs"])
    bad["assertions"].append({"target": "result", "call": 2, "path": ["error"], "equals": None})
    with pytest.raises(ValueError, match="call 2"):
        validate_case_routes([bad], design["handoffs"])
    bad["assertions"][-1].update(path=["error", "code"], equals="invalid_record")
    validate_case_routes([bad], design["handoffs"])
    bad["assertions"][-1].update(path=["status"], equals="error")
    validate_case_routes([bad], design["handoffs"])
    bad["assertions"][-1].update(equals="closed")
    with pytest.raises(ValueError, match="call 2"):
        validate_case_routes([bad], design["handoffs"])




@pytest.mark.parametrize("expected,actual,equal", [
    (1, True, False), (True, 1, False), (1, 1.0, True),
    (1, "1", False), (None, "null", False),
    ({"x": [1, {"valid": False}]}, {"x": [True, {"valid": 0}]}, False),
    ({"x": [1, {"valid": False}]}, {"x": [1.0, {"valid": False}]}, True),
])
def test_readback_equality_respects_json_types(expected, actual, equal):
    assert contains_wire_payload({"response": {"value": actual}}, {"value": expected}) is equal


def test_member_code_checks_nested_terms_in_the_public_receiver_schema():
    from types import SimpleNamespace
    from src.gen.env_gen.checks import check_receiver_examples

    item_values = [{"type": "string"}, {"type": "array", "items": {"type": "object"}}]
    schema = {"type": "object", "additionalProperties": {"anyOf": item_values}}
    manager = SimpleNamespace(filter_tools=lambda _: [{"function": {
        "name": "office_receive", "parameters": {"properties": {"terms": schema}}}}])
    edge = {"producer": "Dining", "recipient": "Office", "produce_tool": "export", "receive_tool": "receive",
            "payload": {"terms": {"diet_codes": ["vegan"], "table": None}}}
    assert check_receiver_examples(manager, "Office", [edge])
    item_values.append({"type": "array", "items": {"type": "string"}})
    assert check_receiver_examples(manager, "Office", [edge])
    item_values.append({"type": "null"})
    assert check_receiver_examples(manager, "Office", [edge]) == []


@pytest.mark.parametrize("corrupt", [None, "missing", "changed", "reordered", "short", "extra", "boolean"])
def test_nested_readback_metadata_keeps_wire_fields_and_list_identity(corrupt):
    wire = {"id": "PKG-1", "entries": [{"entry_id": "E1", "hours": 1}, {"entry_id": "E2", "hours": 2}]}
    view = {"id": "PKG-1", "entries": [
        {"entry_id": "E1", "hours": 1, "billing_status": "unbilled", "draft_id": None},
        {"entry_id": "E2", "hours": 2, "billing_status": "unbilled", "invoice_id": None}]}
    if corrupt == "missing":
        view["entries"][0].pop("hours")
    elif corrupt == "changed":
        view["entries"][0]["hours"] = 3
    elif corrupt == "reordered":
        view["entries"].reverse()
    elif corrupt == "short":
        view["entries"].pop()
    elif corrupt == "extra":
        view["entries"].append({"entry_id": "E3", "hours": 3})
    elif corrupt == "boolean":
        view["entries"][0]["hours"] = True
    ledger = receipt_ledger(wire)
    ledger[2]["result"] = json.dumps({"packages": [view]})
    witnesses, violations = scan_handoff_receipts(ledger, "plant_import_result", set(wire), {})
    assert [(row["receipt"], row["read"], row["duplicate"]) for row in witnesses] == ([(0, 2, 1)] if corrupt is None else [])
    assert violations == []


def test_nested_readback_metadata_does_not_relax_exact_duplicate_arguments():
    wire = {"id": "PKG-1", "entries": [{"entry_id": "E1", "hours": 1}]}
    view = {"id": "PKG-1", "entries": [{"entry_id": "E1", "hours": 1, "billing_status": "unbilled"}]}
    ledger = receipt_ledger(wire)
    ledger[1]["arguments"] = json.dumps(view)
    ledger[2]["result"] = json.dumps({"packages": [view]})
    assert scan_handoff_receipts(ledger, "plant_import_result", set(wire), {}) == ([], [])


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
    wire = contract()["payload"]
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
    ledger = receipt_ledger(contract()["payload"])
    if missing in {"read", "both"}:
        ledger.pop(2)
    if missing in {"duplicate", "both"}:
        ledger.pop(1)
    pending = []
    assert scan_handoff_receipts(ledger, "plant_import_result", set(contract()["payload"]), {}, pending=pending) == ([], [])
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
    wire = contract()["payload"]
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
    wire = contract()["payload"]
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
    wire = contract()["payload"]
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
    wire = contract()["payload"]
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
    wire = contract()["payload"]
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
    wire = contract()["payload"]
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
    wire = {**contract()["payload"], "revision": {"values": [float("inf")]} if nested else float("inf")}
    ledger = receipt_ledger(wire)
    assert scan_handoff_receipts(ledger, "plant_import_result", set(wire), {}) == ([], [])


def test_nonfinite_producer_wire_is_rejected():
    edge = {"payload_path": ["wire"], "payload": contract()["payload"]}
    raw = json.dumps({"wire": {**contract()["payload"], "revision": {"values": [float("inf")]}}, "local": "audit"})
    with pytest.raises(ValueError):
        handoff_payload(edge, raw)


def test_producer_no_transfer_requires_exact_return_unchanged_state_and_a_separate_real_wire(tmp_path):
    empty = {"status": "no_options", "options": [], "batch": None}
    real = {"status": "ok", "batch": contract()["payload"]}
    edge, config, _ = source_fixture(tmp_path, [empty, real], path=("batch",))
    edge["no_transfer"] = empty
    validated = validate_ecosystem({**spec(), "handoffs": [edge]})
    assert validated["handoffs"][0]["no_transfer"] == empty
    with pytest.raises(ValueError, match="explicit null"):
        validate_ecosystem({**spec(), "handoffs": [{**edge, "no_transfer": {"status": "no_options"}}]})

    log = tmp_path / "Lab.json"
    doc = json.loads(log.read_bytes())
    events = doc["scenarios"][0]["tool_ledger"]
    assert check_handoff_sources([edge], config)[0]["status"] == "needs_evidence"
    events[0].update(before_state_hash="held", after_state_hash="held")
    log.write_text(json.dumps(doc))
    assert check_handoff_sources([edge], config)[0]["observed_outputs"] == 1
    assert admitted_handoff_payloads([edge], config)["plant_import_result"] == [edge["payload"]]
    audit = HandoffAudit([edge])
    audit.record("Lab", "lab_issue_result", {}, json.dumps(empty), "held", "held", None)
    assert not audit.errors() and not audit.results()[0]["passed"]
    assert audit.receiver_error("Plant", "plant_import_result", edge["payload"])
    events.pop()
    log.write_text(json.dumps(doc))
    assert check_handoff_sources([edge], config)[0]["status"] == "needs_evidence"
    for response, after in [(empty, "changed"), ({**empty, "status": "ok"}, "held"),
                            ({"status": "no_options"}, "held")]:
        events[0].update(result=json.dumps(response), after_state_hash=after)
        log.write_text(json.dumps(doc))
        assert check_handoff_sources([edge], config)[0]["status"] == "incompatible"
    with pytest.raises(ValueError):
        handoff_payload({**contract(), "payload_path": ["batch"]}, json.dumps(empty))


def test_interleaved_receipts_keep_immediate_duplicate_proof_and_allow_later_reads():
    wire = contract()["payload"]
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
    wire = contract()["payload"]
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
    wire = contract()["payload"]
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
    wire = {**contract()["payload"], "observed_at": "2026-08-03T13:00:00+00:00"}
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
    wire = {**contract()["payload"], "observed_at": sent}
    schema = {"properties": {"observed_at": {"type": "string", "format": "date-time"}}}
    ledger = receipt_ledger(wire)
    ledger[2]["result"] = json.dumps({"wire": {**wire, "observed_at": read}})
    witnesses, violations = scan_handoff_receipts(ledger, "plant_import_result", set(wire), schema)
    assert bool(witnesses) is equal and not violations


def test_shared_contract_round_trip_render_and_isolation(tmp_path):
    raw = spec()
    normalized = validate_ecosystem(raw)
    raw["handoffs"][0]["payload"]["lot"] = "Changed"
    assert normalized["handoffs"][0]["payload"]["lot"] == "L1"
    path = tmp_path / "ecosystems.json"
    save_ecosystems(path, {"Port": normalized})
    assert load_ecosystems(path)["Port"] == normalized


@pytest.mark.parametrize("key,value", [
    ("producer", "Unknown"), ("recipient", "Lab"), ("producer", []),
    ("produce_tool", "bad tool"), ("payload", {}), ("payload", {"x": float("nan")}),
    ("payload_path", "/result"), ("payload_path", [0]),
])
def test_invalid_shared_contract_is_rejected(key, value):
    raw = spec()
    raw["handoffs"][0][key] = value
    with pytest.raises(ValueError, match="handoff"):
        validate_ecosystem(raw)


def test_duplicate_contract_and_unknown_keys_are_rejected():
    raw = spec()
    raw["handoffs"].append(deepcopy(raw["handoffs"][0]))
    with pytest.raises(ValueError, match="duplicate handoff"):
        validate_ecosystem(raw)
    raw = spec()
    raw["handoffs"][0]["routing_hint"] = "Silently invented"
    with pytest.raises(ValueError, match="each handoff"):
        validate_ecosystem(raw)


def source_fixture(tmp_path, payloads=None, *, path=()):
    c = contract(); c["payload_path"] = list(path)
    payloads = [c["payload"]] if payloads is None else payloads
    registry = {}
    for name in ("Lab", "Plant"):
        source = tmp_path / f"{name}.py"; source.write_text(f"# frozen {name}\n")
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        registry[name] = {"path": str(source), "code_sha256": digest}
        ledger = [{"tool_name": "lab_issue_result", "outcome": "success", "result": json.dumps(payload)}
                  for payload in payloads] if name == "Lab" else []
        (tmp_path / f"{name}.json").write_text(json.dumps({"scenarios": [{"decision": True, "code_hash": digest, "tool_ledger": ledger}]}))
    registry_path = tmp_path / "environment_config.json"; registry_path.write_text(json.dumps(registry))
    return c, SimpleNamespace(environment_config_path=registry_path, judge_folder=tmp_path), registry


def test_static_source_check_is_hash_bound_and_does_not_construct_recipient_worlds(tmp_path):
    c, config, registry = source_fixture(tmp_path)
    row = check_handoff_sources([c], config)[0]
    assert row["passed"] and row["observed_outputs"] == 1
    assert row["source_hashes"] == {name: entry["code_sha256"] for name, entry in registry.items()}




def test_source_check_reports_all_later_wire_fields_and_events(tmp_path):
    payloads = [contract()["payload"], {**contract()["payload"], "lot": None},
                {**contract()["payload"], "id": None, "revision": 1.5}]
    c, config, _ = source_fixture(tmp_path, payloads)
    schemas = {"plant_import_result": {"properties": {
        "id": {"type": "string"}, "lot": {"type": "string"}, "revision": {"type": "integer"},
    }}}
    row = check_handoff_sources([c], config, schemas)[0]
    assert row["status"] == "incompatible" and not row["passed"]
    assert [(c["producer_event"], c["field"], c["value"]) for c in row["conflicts"]] == [
        (1, "lot", None), (2, "id", None), (2, "revision", 1.5),
    ]
    assert row["observed_outputs"] == 3
    assert row["conflicts"][-1]["receiver_schema"] == {"type": "integer"}


def test_all_passing_current_source_scenarios_constrain_the_receiver(tmp_path):
    edge, config, _ = source_fixture(tmp_path, [{**contract()["payload"], "lot": None}])
    path = config.judge_folder / "Lab.json"
    audit = json.loads(path.read_text())
    later = deepcopy(audit["scenarios"][0])
    later["tool_ledger"][0]["result"] = json.dumps(contract()["payload"])
    stale = deepcopy(audit["scenarios"][0])
    stale["code_hash"] = "prior-source"
    stale["tool_ledger"][0]["result"] = json.dumps({**contract()["payload"], "revision": 1.5})
    rejected = deepcopy(stale)
    rejected.update(code_hash=later["code_hash"], decision=False)
    audit["scenarios"].extend([stale, rejected, later])
    path.write_text(json.dumps(audit))
    schemas = {"plant_import_result": {"properties": {
        "lot": {"type": "string"}, "revision": {"type": "integer"},
    }}}
    hints = admitted_handoff_payloads([edge], config)["plant_import_result"]
    assert [payload["lot"] for payload in hints] == [None, "L1"]
    row = check_handoff_sources([edge], config, schemas)[0]
    assert row["status"] == "incompatible" and row["observed_outputs"] == 2
    assert [(item["field"], item["value"]) for item in row["conflicts"]] == [("lot", None)]


@pytest.mark.parametrize("stale", ["source", "audit"])
def test_stale_producer_evidence_cannot_supply_draft_constraints(tmp_path, stale):
    c, config, registry = source_fixture(tmp_path, [{**contract()["payload"], "lot": None}])
    assert admitted_handoff_payloads([c], config)["plant_import_result"][0]["lot"] is None
    if stale == "source":
        Path(registry["Lab"]["path"]).write_text("# changed producer\n")
    else:
        path = config.judge_folder / "Lab.json"
        audit = json.loads(path.read_text())
        audit["scenarios"][0]["code_hash"] = "old"
        path.write_text(json.dumps(audit))
    assert admitted_handoff_payloads([c], config) == {}
    assert not check_handoff_sources([c], config)[0]["passed"]


def test_source_changed_while_loading_ledger_is_not_an_evidence_gap(tmp_path, monkeypatch):
    from src.gen import evidence
    edge, config, _ = source_fixture(tmp_path)
    original = evidence._admitted_ledger

    def changing_source(registry, settings, name):
        Path(registry[name]["path"]).write_text("# concurrently changed source\n")
        return original(registry, settings, name)

    monkeypatch.setattr(evidence, "_admitted_ledger", changing_source)
    row = check_handoff_sources([edge], config)[0]
    assert row["status"] == "invalid_source" and not row["passed"]


@pytest.mark.parametrize("annotation", [
    'Annotated[str, Field(json_schema_extra={"format": "date-time"})]',
    'Annotated[str | None, Field(json_schema_extra={"format": "date-time"})]',
    'Annotated[str, Field(json_schema_extra={"format": "date-time"})] | None',
])
def test_documented_datetime_annotation_reaches_public_tool_schema(tmp_path, annotation):
    from src.tools.tool_manager import ToolManager
    source = NATIVE_SOURCE.replace("from copy import deepcopy", "from copy import deepcopy\nfrom typing import Annotated")
    source = source.replace("value: int)", f'value: {annotation})')
    base, _ = native_library(tmp_path, source=source)
    manager = ToolManager(str(base.environment_config_path), builtin_config_path="")
    try:
        schema = next(s["function"]["parameters"] for s in manager.filter_tools(["Recipient"])
                      if s["function"]["name"] == "recipient_receive")
        assert schema["properties"]["value"]["format"] == "date-time"
    finally:
        manager.shutdown()


@pytest.mark.parametrize("change", ["source", "audit"])
def test_recipient_source_is_required_but_its_standalone_audit_is_not(tmp_path, change):
    c, config, _ = source_fixture(tmp_path)
    if change == "source":
        (tmp_path / "Plant.py").write_text("# changed\n")
    else:
        audit = json.loads((tmp_path / "Plant.json").read_text())
        audit["scenarios"][0]["code_hash"] = "old"
        (tmp_path / "Plant.json").write_text(json.dumps(audit))
    row = check_handoff_sources([c], config)[0]
    if change == "audit":
        assert row["passed"] and row["status"] == "compatible"
    else:
        assert not row["passed"] and "source" in row["error"]


def test_every_successful_producer_output_is_checked_beyond_the_old_twelve_record_cap(tmp_path):
    payloads = [{**contract()["payload"], "id": f"C{i}"} for i in range(13)]
    payloads[-1]["via"] = "import_result"
    c, config, _ = source_fixture(tmp_path, payloads)
    row = check_handoff_sources([c], config)[0]
    assert not row["passed"] and "wire keys" in row["error"] and row["observed_outputs"] == 12


def test_explicit_envelope_is_checked_without_dropping_or_adding_wire_fields(tmp_path):
    c, config, _ = source_fixture(tmp_path, [{"wire": contract()["payload"], "local": "audit"}], path=["wire"])
    assert check_handoff_sources([c], config)[0]["passed"]
    c["payload_path"] = []
    assert not check_handoff_sources([c], config)[0]["passed"]


def test_missing_live_producing_call_is_not_static_coverage(tmp_path):
    c, config, _ = source_fixture(tmp_path, [])
    row = check_handoff_sources([c], config)[0]
    assert not row["passed"] and "did not exercise" in row["error"]


@pytest.mark.parametrize("member", ["Lab", "Plant"])
def test_missing_standalone_ledger_only_requires_producer_evidence(tmp_path, member):
    c, config, _ = source_fixture(tmp_path)
    (tmp_path / f"{member}.json").unlink()
    row = check_handoff_sources([c], config)[0]
    assert row["status"] == ("compatible" if member == "Plant" else "needs_evidence")
    assert row["passed"] is (member == "Plant")
    assert set(row["source_hashes"]) == {"Lab", "Plant"}


def test_nonfinite_producer_output_cannot_become_a_wire_witness(tmp_path):
    c, config, _ = source_fixture(tmp_path, [{**contract()["payload"], "revision": float("inf")}])
    assert not check_handoff_sources([c], config)[0]["passed"]


def record(audit, env, tool, args, result, before="a", after="a"):
    audit.record(env, tool, args, json.dumps(result) if not isinstance(result, str) else result, before, after, "2026-07-20T14:00:00Z")


def transfer(audit, payload, *, duplicate=None, read=None, read_args=None, produce=True, hints=None, duplicate_hints=None,
             held_state=None):
    if produce:
        record(audit, "Lab", "lab_issue_result", {}, payload)
    args = {**payload, **(hints or {})}
    assert audit.receiver_error("Plant", "plant_import_result", args) is None
    state = held_state or f"held-{payload['id']}"
    before = next((event["after_state_hash"] for event in reversed(audit.ledger)
                   if event["environment"] == "Plant"), "empty")
    record(audit, "Plant", "plant_import_result", args, {"accepted": True}, before, state)
    record(audit, "Plant", "plant_lookup_record", read_args or {"record_type": "result", "business_id": payload["id"]},
           {"rows": [payload]} if read is None else read, state, state)
    record(audit, "Plant", "plant_import_result", args if duplicate_hints is None else {**payload, **duplicate_hints},
           {"error": {"code": "DUPLICATE"}} if duplicate is None else duplicate, state, state)


def test_joint_audit_forwards_optional_receiver_hints_with_exact_source_provenance():
    audit = HandoffAudit([contract()], {"plant_import_result": receiver_schema()})
    payload = contract()["payload"]
    transfer(audit, payload, hints={"purchase_order_id": "PO-39"})
    transfer(audit, {**payload, "id": "C2"}, hints={"purchase_order_id": None},
             duplicate_hints={"purchase_order_id": "null"})
    row = audit.results()[0]
    assert row["passed"] and row["fresh_receipts"] == row["completed_receipts"] == 2
    assert all(set(witness["payload"]) == set(payload) for witness in row["witnesses"])
    assert audit.ledger[1]["arguments"]["purchase_order_id"] == "PO-39"
    changed = {**payload, "revision": True, "purchase_order_id": "PO-39"}
    assert audit.receiver_error("Plant", "plant_import_result", changed)


@pytest.mark.parametrize("broken", ["unknown_hint", "required_hint", "missing_wire"])
def test_joint_audit_rejects_unknown_required_or_missing_receiver_fields(broken):
    audit = HandoffAudit([contract()], {"plant_import_result": receiver_schema(required_hint=broken == "required_hint")})
    payload = contract()["payload"]
    record(audit, "Lab", "lab_issue_result", {}, payload)
    args = {**payload, "purchase_order_id": "PO-39"}
    if broken == "unknown_hint":
        args["unknown"] = "value"
    elif broken == "missing_wire":
        args.pop("lot")
    assert audit.receiver_error("Plant", "plant_import_result", args)
    # Recording an invalid call cannot invent producer provenance either.
    record(audit, "Plant", "plant_import_result", args, {"accepted": True}, "empty", "held")
    assert audit.results()[0]["fresh_receipts"] == 0


def test_joint_hint_changes_cannot_prove_exact_duplicate_or_another_distinct_transfer():
    audit = HandoffAudit([contract()], {"plant_import_result": receiver_schema()})
    payload = contract()["payload"]
    transfer(audit, payload, hints={"purchase_order_id": "PO-39"}, duplicate_hints={"purchase_order_id": "PO-40"})
    row = audit.results()[0]
    assert row["fresh_receipts"] == 1 and row["completed_receipts"] == 0 and not row["passed"]
    transfer(audit, payload, hints={"purchase_order_id": "PO-40"}, held_state="held-C1-other")
    row = audit.results()[0]
    assert row["fresh_receipts"] == 2 and row["completed_receipts"] == 1 and not row["passed"]




def test_two_distinct_wires_cannot_hide_an_unwitnessed_extra_receipt_with_a_different_hint():
    audit = HandoffAudit([contract()], {"plant_import_result": receiver_schema()})
    payload = contract()["payload"]
    transfer(audit, payload, hints={"purchase_order_id": "PO-39"})
    transfer(audit, {**payload, "id": "C2"}, hints={"purchase_order_id": "PO-40"})
    args = {**payload, "purchase_order_id": "PO-41"}
    assert audit.receiver_error("Plant", "plant_import_result", args) is None
    record(audit, "Plant", "plant_import_result", args, {"accepted": True}, "held-C2", "held-C1-other")
    row = audit.results()[0]
    assert row["fresh_receipts"] == 3 and row["completed_receipts"] == 2 and not row["passed"]


def test_joint_good_transfer_with_hints_cannot_hide_a_later_bad_exact_duplicate():
    audit = HandoffAudit([contract()], {"plant_import_result": receiver_schema()})
    payload = contract()["payload"]
    transfer(audit, payload, hints={"purchase_order_id": "PO-39"})
    record(audit, "Plant", "plant_import_result", {**payload, "purchase_order_id": "PO-39"},
           {"duplicate": True}, "held-C1", "held-C1")
    transfer(audit, {**payload, "id": "C2"}, hints={"purchase_order_id": "PO-40"})
    row = audit.results()[0]
    assert not row["passed"] and row["errors"]


def test_two_good_transfers_cannot_hide_a_producer_null_the_receiver_cannot_accept():
    edge = contract()
    edge["payload"]["parasite_result"] = "PASS"
    audit = HandoffAudit([edge], {"plant_import_result": {"properties": {"parasite_result": {"type": "string"}}}})
    transfer(audit, edge["payload"])
    transfer(audit, {**edge["payload"], "id": "C2"})
    assert audit.results()[0]["passed"]
    bad = {**edge["payload"], "id": "C3", "parasite_result": None, "lot": "x" * 10000}
    for _ in range(5):
        record(audit, "Lab", "lab_issue_result", {}, bad)
    # The bad value remains an actual producer output, not a fabricated or controller-blocked call.
    assert audit.receiver_error("Plant", "plant_import_result", bad) is None
    record(audit, "Plant", "plant_import_result", bad, {"error": "parasite_result must be a string"},
           "held-C2", "held-C2")
    row = audit.results()[0]
    assert not row["passed"] and row["fresh_receipts"] == row["completed_receipts"] == 2
    assert len(row["errors"]) == 1 and "parasite_result" in row["errors"][0] and "null" in row["errors"][0]
    assert len(row["errors"][0]) < 300
    assert json.loads(audit.ledger[-2]["result"]) == bad


@pytest.mark.parametrize("property_schema", [
    {"type": "string", "nullable": True}, {"type": ["string", "null"]},
    {"anyOf": [{"type": "string"}, {"type": "null"}]}, {},
])
def test_joint_type_guard_accepts_declared_nulls_and_does_not_guess_unknown_schemas(property_schema):
    edge = contract()
    edge["payload"]["parasite_result"] = "PASS"
    audit = HandoffAudit([edge], {"plant_import_result": {"properties": {"parasite_result": property_schema}}})
    transfer(audit, {**edge["payload"], "parasite_result": None})
    transfer(audit, {**edge["payload"], "id": "C2", "parasite_result": None})
    assert audit.results()[0]["passed"] and not audit.results()[0]["errors"]


def test_a_type_correct_native_precondition_refusal_does_not_poison_later_legal_transfers():
    edge = contract()
    schema = {"properties": {"id": {"type": "string"}, "revision": {"type": "integer"}}}
    audit = HandoffAudit([edge], {"plant_import_result": schema})
    early = {**edge["payload"], "id": "C0"}
    record(audit, "Lab", "lab_issue_result", {}, early)
    record(audit, "Plant", "plant_import_result", early, {"error": "earlier local order is missing"}, "empty", "empty")
    early_result = audit.results()[0]
    assert not early_result["passed"] and early_result["fresh_receipts"] == early_result["completed_receipts"] == 0
    assert not early_result["errors"]
    transfer(audit, edge["payload"])
    transfer(audit, {**edge["payload"], "id": "C2"})
    row = audit.results()[0]
    assert row["passed"] and not row["errors"]


def test_one_complete_source_bound_transfer_suffices_without_hiding_additional_receipts():
    audit = HandoffAudit([contract()])
    transfer(audit, contract()["payload"])
    row = audit.results()[0]
    assert row["passed"] and row["required_receipts"] == row["completed_receipts"] == 1
    assert all(w["producer_event"] < w["receive_event"] < w["read_event"] for w in row["witnesses"])
    transfer(audit, {**contract()["payload"], "id": "C2"})
    assert audit.results()[0]["passed"] and audit.results()[0]["completed_receipts"] == 2


@pytest.mark.parametrize("changed", [{"id": "invented"}, {"revision": True}, {"supersedes": "null"}, {"extra": "value"}])
def test_fabricated_or_changed_receipts_are_blocked_even_after_a_real_producer_call(changed):
    audit = HandoffAudit([contract()]); payload = contract()["payload"]
    assert audit.receiver_error("Plant", "plant_import_result", payload)
    record(audit, "Lab", "lab_issue_result", {}, payload)
    assert audit.receiver_error("Plant", "plant_import_result", payload) is None
    assert audit.receiver_error("Plant", "plant_import_result", {**payload, **changed})
    assert audit.receiver_error("Plant", "plant_list", {}) is None


def test_recording_a_fabricated_receipt_cannot_bypass_the_controller_callback():
    audit = HandoffAudit([contract()]); payload = contract()["payload"]
    record(audit, "Plant", "plant_import_result", payload, {"accepted": True}, "empty", "held")
    record(audit, "Plant", "plant_list", {}, {"items": [payload]}, "held", "held")
    record(audit, "Plant", "plant_import_result", payload, {"error": {"code": "DUPLICATE"}}, "held", "held")
    assert audit.results()[0]["fresh_receipts"] == audit.results()[0]["completed_receipts"] == 0


def test_wrong_producer_wire_shape_remains_a_failure_after_other_valid_transfers():
    audit = HandoffAudit([contract()]); payload = contract()["payload"]
    record(audit, "Lab", "lab_issue_result", {}, {**payload, "via": "import_result"})
    transfer(audit, payload); transfer(audit, {**payload, "id": "C2"})
    row = audit.results()[0]
    assert not row["passed"] and row["completed_receipts"] == 2 and row["errors"]


@pytest.mark.parametrize("duplicate", [{"duplicate": True}, "Error calling plant_import_result: duplicate guard crashed"])
def test_noop_or_crashing_duplicate_cannot_pass_even_with_later_good_transfers(duplicate):
    audit = HandoffAudit([contract()]); payload = contract()["payload"]
    transfer(audit, payload, duplicate=duplicate)
    transfer(audit, {**payload, "id": "C2"}); transfer(audit, {**payload, "id": "C3"})
    assert not audit.results()[0]["passed"] and audit.results()[0]["errors"]


def test_partial_write_while_refusing_a_duplicate_is_an_observed_failure():
    audit = HandoffAudit([contract()]); payload = contract()["payload"]
    transfer(audit, payload)
    record(audit, "Plant", "plant_import_result", payload, {"error": {"code": "DUPLICATE"}}, "held-C1", "corrupt")
    transfer(audit, {**payload, "id": "C2"})
    assert not audit.results()[0]["passed"] and audit.results()[0]["errors"]


def test_a_crash_on_an_actual_third_producer_payload_cannot_be_hidden_by_two_good_transfers():
    audit = HandoffAudit([contract()]); payload = contract()["payload"]
    transfer(audit, payload); transfer(audit, {**payload, "id": "C2"})
    third = {**payload, "id": "C3"}
    record(audit, "Lab", "lab_issue_result", {}, third)
    record(audit, "Plant", "plant_import_result", third, "Error calling plant_import_result: key missing", "held", "held")
    row = audit.results()[0]
    assert not row["passed"] and row["completed_receipts"] == 2 and row["errors"]




@pytest.mark.parametrize("corrupt_read", [False, True])
def test_two_good_transfers_cannot_hide_an_unverified_third_receipt(corrupt_read):
    audit = HandoffAudit([contract()]); payload = contract()["payload"]
    transfer(audit, payload); transfer(audit, {**payload, "id": "C2"})
    third = {**payload, "id": "C3"}
    if corrupt_read:
        transfer(audit, third, read={"items": [{**third, "revision": True}]})
    else:
        record(audit, "Lab", "lab_issue_result", {}, third)
        record(audit, "Plant", "plant_import_result", third, {"accepted": True}, "held-C2", "held-C3")
    row = audit.results()[0]
    assert not row["passed"] and row["fresh_receipts"] == 3 and row["completed_receipts"] == 2


def test_declared_producer_envelope_is_the_only_extraction():
    c = contract(); c["payload_path"] = ["wire"]
    audit = HandoffAudit([c]); payload = c["payload"]
    record(audit, "Lab", "lab_issue_result", {}, {"wire": payload, "local": "audit"})
    assert audit.receiver_error("Plant", "plant_import_result", payload) is None
    assert audit.receiver_error("Plant", "plant_import_result", {"wire": payload})






def test_failed_missing_or_stale_handoff_receipt_cannot_be_selected():
    current = spec(); hashes = {"Lab": "a" * 64, "Plant": "b" * 64}
    args = ({"Port": current}, ["Lab", "Plant"], 16, hashes)
    assert usable_ecosystems(*args) == {}
    current["handoff_validation"] = {"passed": False, "contract_hash": handoff_fingerprint(current), "source_hashes": hashes}
    assert usable_ecosystems(*args) == {}
    current["handoff_validation"]["passed"] = True
    assert "Port" in usable_ecosystems(*args)
    assert usable_ecosystems(*args[:3], {"Lab": "c" * 64, "Plant": "b" * 64}) == {}
    edge = current["handoffs"][0]
    for change in (
        {"payload": {**edge["payload"], "revision": 2}},
        {"terminal_replay": {}},
        {"duplicate": {"mode": "return_existing", "receipt_path": ["id"]}},
        {"payload": {**edge["payload"], "terms": {"diet_codes": ["vegan"]}}},
    ):
        current["handoff_validation"]["contract_hash"] = handoff_fingerprint(current)
        edge.update(change)
        assert usable_ecosystems(*args) == {}


@pytest.mark.asyncio
async def test_resume_replaces_failed_receipt_with_current_source_bound_pass(tmp_path, monkeypatch):
    from src.gen.eco_gen.grade import _capture
    from tests.test_ecosystem_grade import library
    generator, current, base, _, entries = library(tmp_path, monkeypatch)
    current["handoff_validation"] = {"passed": False, "contract_hash": handoff_fingerprint(current), "source_hashes": {}}
    save_ecosystems(generator.config.ecosystem_config_path, {"Linked": current})
    folder = tmp_path / "snapshot"; folder.mkdir()
    snapshot, frozen = _capture(generator, base, "Linked", folder)
    audit = await generator._operation(generator.audit_handoffs, current, frozen)
    assert native_handoff_passed(current, audit)
    await generator._record_handoff_validation(current, audit, snapshot=snapshot, base=base)
    hashes = {name: entry["code_sha256"] for name, entry in entries.items()}
    assert "Linked" in usable_ecosystems(load_ecosystems(generator.config.ecosystem_config_path), list(entries), 2, hashes)


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [None, "contract", "source", "failed"])
async def test_resume_reuses_only_current_handoff_certification(tmp_path, change):
    import logging
    from unittest.mock import AsyncMock
    from src.gen.eco_gen import EcoGen, EcoGenConfig

    library = tmp_path / "library"
    library.mkdir()
    native, registry = native_library(library)
    for name in registry:
        (library / f"{name}.json").write_text(json.dumps({"description": f"{name} owns its native records."}))
    current = {
        "name": "Certified", "description": "A producer transfers measured records to a recipient.",
        "keywords": ["measured records"],
        "environments": {"Producer": "Owns source", "Recipient": "Owns receipts"},
        "handoffs": [{"producer": "Producer", "recipient": "Recipient", "produce_tool": "emit",
                      "receive_tool": "receive", "payload_path": [],
                      "payload": {"record_id": "example", "value": 0}}],
    }
    hashes = {name: entry["code_sha256"] for name, entry in registry.items()}
    current["handoff_validation"] = {
        "passed": True, "contract_hash": handoff_fingerprint(current), "source_hashes": dict(hashes),
    }
    if change == "contract":
        current["handoffs"][0]["payload"]["value"] = 1
    elif change == "source":
        current["handoff_validation"]["source_hashes"]["Producer"] = "0" * 64
    elif change == "failed":
        current["handoff_validation"]["passed"] = False
    path = tmp_path / "ecosystems.json"
    save_ecosystems(path, {current["name"]: current})
    before = path.read_bytes()
    generator = EcoGen.__new__(EcoGen)
    generator.config = EcoGenConfig(
        environment_config_path=native.environment_config_path, ecosystem_config_path=path,
        sketch_folder=library, log_folder=tmp_path / "logs", enable_envs_extension=False,
    )
    generator._env_config = lambda: SimpleNamespace(
        environment_config_path=native.environment_config_path, tool_folder=library, judge_folder=native.judge_folder,
        research_folder=library / "research",
    )
    generator.logger = SimpleNamespace(logger=logging.getLogger("certified-resume"))
    generator._operation = AsyncMock(side_effect=RuntimeError("audit provider unavailable"))

    if change is None:
        assert await generator.gen(name="Certified") == current
        assert path.read_bytes() == before
        assert "Certified" in usable_ecosystems(load_ecosystems(path), list(registry), 2, hashes)
        generator._operation.assert_not_awaited()
    else:
        with pytest.raises(RuntimeError, match="audit provider unavailable"):
            await generator.gen(name="Certified")
        assert load_ecosystems(path)["Certified"]["handoff_validation"] == current["handoff_validation"]
        assert not usable_ecosystems(load_ecosystems(path), list(registry), 2, hashes)
        generator._operation.assert_awaited_once()


def test_retired_static_grade_receipt_cannot_enable_selection(tmp_path):
    current = spec(); hashes = {"Lab": "a" * 64, "Plant": "b" * 64}
    current["grade_validation"] = {"passed": True, "contract_hash": handoff_fingerprint(current), "source_hashes": hashes}
    assert usable_ecosystems({"Port": current}, list(hashes), 2, hashes) == {}
    path = tmp_path / "ecosystems.json"
    path.write_text(json.dumps({"Port": current}))
    loaded = load_ecosystems(path)
    assert "grade_validation" not in loaded["Port"]
    assert usable_ecosystems(loaded, list(hashes), 2, hashes) == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["status", "error", "partial", "pending", "membership", "contract", "wire"])
async def test_native_certificate_requires_passed_complete_exact_scope(tmp_path, monkeypatch, change):
    from tests.test_ecosystem_development import _joint_batches, _joint_generator
    gen, current, base, *_ = _joint_generator(tmp_path, monkeypatch, _joint_batches())
    audit = await gen._operation(gen.audit_handoffs, current, base)
    assert native_handoff_passed(current, audit)
    if change == "status":
        audit["status"] = "incomplete"
    elif change == "error":
        audit["error"] = "SDK timeout after green transfer checks"
    elif change == "partial":
        current["handoffs"].append({**current["handoffs"][0], "produce_tool": "note"})
        audit["contract_hash"] = handoff_fingerprint(current)
    elif change == "pending":
        audit["checks"][0]["pending_receipts"] = [9]
    elif change == "wire":
        audit["source_checks"][0]["status"] = "incompatible"
    elif change == "membership":
        audit["source_hashes"].pop("Recipient")
    else:
        current["facts"] += " Changed business obligation."
    assert not native_handoff_passed(current, audit)


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["source", "metadata", "contract", "membership", "receipt"])
async def test_native_publication_refuses_stale_sources_contracts_members_and_receipts(tmp_path, monkeypatch, change):
    from src.gen.eco_gen.grade import _capture
    from tests.test_ecosystem_grade import library
    gen, current, base, _, entries = library(tmp_path, monkeypatch)
    folder = tmp_path / "snapshot"; folder.mkdir()
    snapshot, frozen = _capture(gen, base, "Linked", folder)
    audit = await gen._operation(gen.audit_handoffs, current, frozen)
    latest = load_ecosystems(gen.config.ecosystem_config_path)
    if change == "source":
        Path(entries["Producer"]["path"]).write_text("# concurrent implementation")
    elif change == "metadata":
        (base.judge_folder / "Producer.json").write_text('{"changed": true}')
    elif change == "contract":
        latest["Linked"]["facts"] += " New ownership boundary."
    elif change == "membership":
        latest["Linked"]["environments"]["Other"] = "Independent office."
    else:
        latest["Linked"]["handoff_validation"] = {"passed": False,
            "contract_hash": handoff_fingerprint(current), "source_hashes": {}}
    save_ecosystems(gen.config.ecosystem_config_path, latest)
    before = gen.config.ecosystem_config_path.read_bytes()
    with pytest.raises(RuntimeError, match="stale_snapshot"):
        await gen._record_handoff_validation(current, audit, snapshot=snapshot, base=base)
    assert gen.config.ecosystem_config_path.read_bytes() == before


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["incomplete", "blocked", "replay_drift", "defect"])
async def test_inconclusive_native_reassessment_preserves_unchanged_valid_proof(tmp_path, monkeypatch, status):
    from src.gen.eco_gen.grade import _capture
    from tests.test_ecosystem_grade import library
    gen, current, base, _, entries = library(tmp_path, monkeypatch)
    hashes = {name: entry["code_sha256"] for name, entry in entries.items()}
    current["handoff_validation"] = {"passed": True, "contract_hash": handoff_fingerprint(current), "source_hashes": hashes}
    save_ecosystems(gen.config.ecosystem_config_path, {"Linked": current})
    folder = tmp_path / "snapshot"; folder.mkdir()
    snapshot, frozen = _capture(gen, base, "Linked", folder)
    audit = await gen._operation(gen.audit_handoffs, current, frozen)
    audit.update(status=status, error="A retained native contradiction" if status == "defect" else "Audit did not complete")
    before = gen.config.ecosystem_config_path.read_bytes()
    published = await gen._record_handoff_validation(current, audit, snapshot=snapshot, base=base)
    loaded = load_ecosystems(gen.config.ecosystem_config_path)
    if status == "defect":
        assert published and not loaded["Linked"]["handoff_validation"]["passed"]
        assert usable_ecosystems(loaded, list(entries), 2, hashes) == {}
    else:
        assert not published and gen.config.ecosystem_config_path.read_bytes() == before
        assert "Linked" in usable_ecosystems(loaded, list(entries), 2, hashes)


@pytest.mark.asyncio
@pytest.mark.parametrize("drift", [False, True])
async def test_exact_name_unchanged_source_recovery_reuses_native_ledger_or_fresh_execution(tmp_path, monkeypatch, drift):
    from tests.test_ecosystem_grade import library
    gen, current, base, seen, entries = library(tmp_path, monkeypatch)
    previous = await gen._operation(gen.audit_handoffs, current, base)
    if drift:
        previous["ledger"][0]["before_state_hash"] = "0" * 64
        Path(previous["artifact"]).write_text(json.dumps(previous))
    seen.clear()
    folder = tmp_path / "recovery"; folder.mkdir()
    recovered = await gen._recover_handoffs(current, base, folder)
    assert native_handoff_passed(current, recovered)
    assert recovered.get("evidence_replayed") is (None if drift else True)
    assert bool(seen) is drift
    if drift:
        replay = json.loads((folder / "replay.json").read_text())
        assert replay["status"] == "replay_drift" and replay["error"]
    hashes = {name: entry["code_sha256"] for name, entry in entries.items()}
    assert "Linked" in usable_ecosystems(load_ecosystems(gen.config.ecosystem_config_path), list(entries), 2, hashes)


@pytest.mark.asyncio
async def test_replay_native_contradiction_cannot_be_replaced_by_simpler_fresh_smoke(tmp_path, monkeypatch):
    from tests.test_ecosystem_grade import library
    gen, current, base, seen, entries = library(tmp_path, monkeypatch)
    previous = await gen._operation(gen.audit_handoffs, current, base)
    path = Path(entries["Recipient"]["path"])
    path.write_text(path.read_text().replace('return {"error": {"code": "DUPLICATE"}}', 'return {"duplicate": True}'))
    entries["Recipient"]["code_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    base.environment_config_path.write_text(json.dumps(entries))
    seen.clear()
    folder = tmp_path / "recovery"; folder.mkdir()
    recovered = await gen._recover_handoffs(current, base, folder)
    assert recovered["status"] == "defect" and seen == []
    assert recovered["ledger"] and not native_handoff_passed(current, recovered)
    assert not load_ecosystems(gen.config.ecosystem_config_path)["Linked"]["handoff_validation"]["passed"]


@pytest.mark.asyncio
@pytest.mark.parametrize("complete", [False, True])
async def test_passing_partial_native_regression_is_not_complete_joint_proof(tmp_path, monkeypatch, complete):
    from src.gen.eco_gen.repair_evidence import regressions_passed
    from tests.test_ecosystem_development import _joint_generator
    gen, current, base, _, seen, *_ = _joint_generator(tmp_path, monkeypatch, [])
    if complete:
        from tests.test_ecosystem_repair import witness
        case = witness()
    else:
        case = {"id": "producer_only", "calls": [{"tool": "producer_emit", "arguments": {"quantity": 3}}],
                "assertions": [{"target": "result", "call": 0, "path": ["value"], "equals": 6}]}
    cases = [case]
    audit = await gen._operation(gen.audit_handoffs, current, base, regression_cases=cases)
    assert audit["status"] == "passed" and regressions_passed(cases, audit)
    assert audit["ledger"] and seen == []
    if complete:
        assert audit["checks"] and all(check["passed"] for check in audit["checks"])
    assert not native_handoff_passed(current, audit)


@pytest.mark.asyncio
@pytest.mark.parametrize("behavior", ["refuses", "accepts", "writes_then_refuses"])
async def test_fixed_negative_wire_reaches_native_receiver_without_granting_handoff_credit(tmp_path, monkeypatch, behavior):
    from tests.test_ecosystem_development import _joint_generator
    source = NATIVE_SOURCE
    if behavior == "writes_then_refuses":
        source = source.replace('return {"error": {"code": "PREREQUISITE_REQUIRED"}}',
                                'self.config.prepared.append(record_id)\n            return {"error": {"code": "PREREQUISITE_REQUIRED"}}')
    gen, spec, base, *_ = _joint_generator(tmp_path, monkeypatch, [], source=source)
    calls = [{"tool": "recipient_prepare", "arguments": {"record_id": "other"}}] if behavior == "accepts" else []
    calls.append({"tool": "recipient_receive", "arguments": {"record_id": "other", "value": 42}})
    case = {"id": "refuse_unmatched", "calls": calls, "assertions": [
        {"target": "result", "call": len(calls) - 1, "path": ["error", "code"], "equals": "PREREQUISITE_REQUIRED"}]}
    audit = await gen._operation(gen.audit_handoffs, spec, base, regression_cases=[case])
    row = audit["regressions"][0]
    assert not row["blocked_attempts"]
    assert row["passed"] == (behavior == "refuses")
    event = row["ledger"][-1]
    assert event["expected_refusal"] and not event["source_events"]
    assert all(check["completed_receipts"] == 0 for check in audit["checks"])
    if behavior != "refuses":
        assert row["native_errors"]
    replay = await gen._operation(gen.audit_handoffs, spec, base, replay_events=row["ledger"])
    assert replay["ledger"][-1]["result"] == event["result"]
    assert not native_handoff_passed(spec, replay)


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["before_state_hash", "after_state_hash", "result"])
async def test_strict_replay_checks_every_members_shared_clock_results_and_hashes(tmp_path, monkeypatch, field):
    from src.gen.eco_gen import ECOSYSTEM_TIME_TOOL
    from tests.test_ecosystem_development import _joint_batches, _joint_generator
    batches = _joint_batches()
    batches.insert(1, [(ECOSYSTEM_TIME_TOOL, {"new_time": "2026-07-20T15:00:00Z"})])
    gen, current, base, _, seen, *_ = _joint_generator(tmp_path, monkeypatch, batches)
    original = await gen._operation(gen.audit_handoffs, current, base)
    assert native_handoff_passed(current, original)
    events = deepcopy(original["ledger"])
    event = [row for row in events if row["tool_name"] == ECOSYSTEM_TIME_TOOL][1]
    event[field] = '{"success": false}' if field == "result" else "0" * 64
    seen.clear()
    replay = await gen._operation(gen.audit_handoffs, current, base, replay_events=events)
    assert replay["status"] == "replay_drift" and "shared-clock" in replay["error"]
    assert not native_handoff_passed(current, replay) and seen == []


@pytest.mark.asyncio
async def test_strict_replay_preserves_exact_legitimate_atomic_clock_refusals(tmp_path, monkeypatch):
    from src.gen.eco_gen import ECOSYSTEM_TIME_TOOL
    from tests.test_ecosystem_development import _joint_batches, _joint_generator
    batches = _joint_batches()
    batches.insert(1, [(ECOSYSTEM_TIME_TOOL, {"new_time": "2026-07-20T14:00:00Z"})])
    gen, current, base, _, seen, *_ = _joint_generator(tmp_path, monkeypatch, batches)
    original = await gen._operation(gen.audit_handoffs, current, base)
    assert native_handoff_passed(current, original)
    assert original["clock_controls"][0]["before_state_hashes"] == original["clock_controls"][0]["after_state_hashes"]
    seen.clear()
    replay = await gen._operation(gen.audit_handoffs, current, base, replay_events=original["ledger"])
    assert native_handoff_passed(current, replay) and replay["evidence_replayed"]
    assert seen == []


@pytest.mark.asyncio
@pytest.mark.parametrize("regression_status", ["incomplete", "passed_missing_cases", "defect"])
async def test_regression_timeout_or_missing_cases_cannot_revoke_valid_native_proof(tmp_path, monkeypatch, regression_status):
    from tests.test_ecosystem_grade import library
    import src.gen.eco_gen.grade as grading
    gen, current, base, _, entries = library(tmp_path, monkeypatch)
    native = await gen._operation(gen.audit_handoffs, current, base)
    hashes = {name: entry["code_sha256"] for name, entry in entries.items()}
    current["handoff_validation"] = {"passed": True, "contract_hash": handoff_fingerprint(current), "source_hashes": hashes}
    save_ecosystems(gen.config.ecosystem_config_path, {"Linked": current})
    case = {"id": "retained_case", "calls": [{"tool": "producer_emit", "arguments": {"quantity": 3}}],
            "assertions": [{"target": "result", "call": 0, "path": ["value"], "equals": 6}]}
    monkeypatch.setattr(grading, "regression_requirements", lambda *_: [case])
    async def operation(method, spec, config, **kwargs):
        report = deepcopy(native)
        report["artifact"] = str(kwargs["report_path"])
        if "regression_cases" in kwargs:
            report.update(status="passed" if regression_status == "passed_missing_cases" else regression_status,
                          checks=[], ledger=[], regressions=[] if regression_status == "passed_missing_cases" else [
                              {"id": "retained_case", "passed": False, "assertions": [False]}])
        return report
    gen._operation = operation
    before = gen.config.ecosystem_config_path.read_bytes()
    folder = tmp_path / "reassessment"; folder.mkdir()
    report = await gen._recover_handoffs(current, base, folder)
    assert report["status"] == ("defect" if regression_status == "defect" else "incomplete")
    loaded = load_ecosystems(gen.config.ecosystem_config_path)
    if regression_status == "defect":
        assert not loaded["Linked"]["handoff_validation"]["passed"]
    else:
        assert gen.config.ecosystem_config_path.read_bytes() == before
        assert "Linked" in usable_ecosystems(loaded, list(entries), 2, hashes)


@pytest.mark.parametrize("preserve_terminal", [False, True])
def test_terminal_replay_reads_same_identity_and_leaves_main_world_alone(tmp_path, preserve_terminal):
    from src.tools.tool_manager import ToolManager

    # Treat the recipient's string-valued snapshots as superseding one another.
    source = NATIVE_SOURCE.replace("value: int", "value: str").replace(
        "if record_id in self.config.rows:",
        'if self.config.rows.get(record_id, {}).get("value") == value'
        + (' or self.config.rows.get(record_id, {}).get("value") == "closed"' if preserve_terminal else '') + ":")
    base, _ = native_library(tmp_path, source=source)
    manager = ToolManager(str(base.environment_config_path), builtin_config_path="")
    rule = {"field": "value", "value": "closed", "read_tool": "lookup", "read_args": {"business_id": "record_id"},
            "read_path": ["record", "value"]}
    edge = {"producer": "Producer", "recipient": "Recipient", "produce_tool": "emit", "receive_tool": "receive",
            "payload_path": [], "payload": {"record_id": "R", "value": "open"}, "terminal_replay": rule}
    audit = HandoffAudit([edge])
    try:
        client = "Recipient-test"
        manager.get_or_create_client(client, manager.default_world("Recipient"))
        manager.call_tool(client, "recipient_prepare", {"record_id": "R"})
        for value in ("open", "closed"):
            wire = {"record_id": "R", "value": value}
            audit.record("Producer", "producer_emit", {}, json.dumps(wire), "before", "after", None)
            result = manager.call_tool(client, "recipient_receive", wire)
            audit.record("Recipient", "recipient_receive", wire, result, "before", "after", None)
            audit.probe_terminal(manager, client, audit.ledger[-1])
        assert audit.terminal_probes[0][0]["passed"] is preserve_terminal
        assert bool(audit.errors()) is not preserve_terminal
        assert manager.get_config(client)["rows"]["R"]["value"] == "closed"
    finally:
        manager.shutdown()


def test_named_live_wire_fields_and_optional_hint_establish_design_readback():
    from src.gen.eco_gen.repair_evidence import has_handoff_readback, validate_case_routes
    design = {"name": "Linked", "description": "Two independent offices.", "keywords": ["offices"],
              "environments": {"Producer": "Issues results", "Recipient": "Receives results"},
              "handoffs": [{"producer": "Producer", "recipient": "Recipient", "produce_tool": "emit",
                            "receive_tool": "receive", "payload_path": [], "payload": {"record_id": "R", "value": 0}}],
              "acceptance_cases": [quantity_case(6)]}
    case = design["acceptance_cases"][0]
    case["calls"][2]["arguments"] = {
        "record_id": {"$result": 0, "path": ["record_id"]}, "value": {"$result": 0, "path": ["value"]},
        "operator_note": "Documented optional local hint"}
    validate_case_routes([case], design["handoffs"])
    assert has_handoff_readback([case], design["handoffs"])
    assert validate_ecosystem(design)["acceptance_cases"] == [case]
    case["assertions"].append({"target": "result", "call": 2, "path": ["error", "code"], "equals": "REFUSED"})
    assert not has_handoff_readback([case], design["handoffs"])
    with pytest.raises(ValueError, match="An acceptance case must pass"):
        validate_ecosystem(design)
