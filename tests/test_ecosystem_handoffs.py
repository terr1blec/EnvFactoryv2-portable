"""Source-bound handshake coverage uses actual joint-world calls, never cold replay."""

from copy import deepcopy
import hashlib
import json
from types import SimpleNamespace

import pytest

from src.gen.eco_gen.handoffs import HandoffAudit, check_handoff_sources
from src.gen.eco_gen.registry import handoff_fingerprint, load_ecosystems, save_ecosystems, usable_ecosystems, validate_ecosystem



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


def test_static_source_check_catches_nullable_status_outputs_before_joint_model_calls(tmp_path):
    c, config, _ = source_fixture(tmp_path, [{**contract()["payload"], "lot": None}])
    schemas = {"plant_import_result": {"properties": {"lot": {"type": "string"}}}}
    row = check_handoff_sources([c], config, schemas)[0]
    assert not row["passed"] and "types/nullability" in row["error"]
    schemas["plant_import_result"]["properties"]["lot"]["nullable"] = True
    assert check_handoff_sources([c], config, schemas)[0]["passed"]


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


@pytest.mark.parametrize("member", ["Lab", "Plant"])
@pytest.mark.parametrize("change", ["source", "audit"])
def test_changed_source_or_stale_admitted_audit_cannot_supply_static_evidence(tmp_path, member, change):
    c, config, _ = source_fixture(tmp_path)
    if change == "source":
        (tmp_path / f"{member}.py").write_text("# changed\n")
    else:
        audit = json.loads((tmp_path / f"{member}.json").read_text())
        audit["scenarios"][0]["code_hash"] = "old"
        (tmp_path / f"{member}.json").write_text(json.dumps(audit))
    row = check_handoff_sources([c], config)[0]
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


def test_corrupted_read_values_do_not_count_as_a_completed_transfer():
    audit = HandoffAudit([contract()]); payload = contract()["payload"]
    transfer(audit, payload, read={"rows": [{**payload, "revision": True}]})
    transfer(audit, {**payload, "id": "C2"})
    row = audit.results()[0]
    assert not row["passed"] and row["fresh_receipts"] == 2 and row["completed_receipts"] == 1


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




def test_native_missing_owner_prerequisite_refusal_is_not_a_fresh_receipt():
    audit = HandoffAudit([contract()]); payload = contract()["payload"]
    record(audit, "Lab", "lab_issue_result", {}, payload)
    assert audit.receiver_error("Plant", "plant_import_result", payload) is None
    record(audit, "Plant", "plant_import_result", payload, {"error": {"code": "UNKNOWN_REQUEST"}}, "default", "default")
    row = audit.results()[0]
    assert not row["passed"] and row["fresh_receipts"] == row["completed_receipts"] == 0
    assert row["errors"] == [] # The auditor still has to prepare the real local request publicly.


def test_failed_missing_or_stale_handoff_receipt_cannot_be_selected():
    current = spec(); hashes = {"Lab": "a" * 64, "Plant": "b" * 64}
    args = ({"Port": current}, ["Lab", "Plant"], 16, hashes)
    assert usable_ecosystems(*args) == {}
    current["handoff_validation"] = {"passed": False, "contract_hash": handoff_fingerprint(current), "source_hashes": hashes}
    assert usable_ecosystems(*args) == {}
    current["handoff_validation"]["passed"] = True
    assert "Port" in usable_ecosystems(*args)
    assert usable_ecosystems(*args[:3], {"Lab": "c" * 64, "Plant": "b" * 64}) == {}
    current["handoffs"][0]["payload"]["revision"] = 2
    assert usable_ecosystems(*args) == {}


@pytest.mark.asyncio
async def test_resume_replaces_failed_receipt_with_current_source_bound_pass(tmp_path):
    from src.gen.eco_gen import EcoGen
    paths = {}
    for name in ("Lab", "Plant"):
        paths[name] = tmp_path / f"{name}.py"; paths[name].write_text(f"# {name}\n")
    registry = tmp_path / "environments.json"
    registry.write_text(json.dumps({name: {"path": str(path)} for name, path in paths.items()}))
    generator = object.__new__(EcoGen)
    generator.config = SimpleNamespace(environment_config_path=registry, ecosystem_config_path=tmp_path / "ecosystems.json")
    current = spec(); save_ecosystems(generator.config.ecosystem_config_path, {"Port": current})
    await generator._record_handoff_validation(current, False)
    hashes = generator._library_hashes(paths)
    assert usable_ecosystems(load_ecosystems(generator.config.ecosystem_config_path), list(paths), 16, hashes) == {}
    await generator._record_handoff_validation(current, True)
    assert "Port" in usable_ecosystems(load_ecosystems(generator.config.ecosystem_config_path), list(paths), 16, hashes)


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
        environment_config_path=native.environment_config_path, tool_folder=library,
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
        assert load_ecosystems(path)["Certified"]["handoff_validation"]["passed"] is False
        assert not usable_ecosystems(load_ecosystems(path), list(registry), 2, hashes)
        generator._operation.assert_awaited_once()
