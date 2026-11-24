"""Unadmitted consumer candidate, applied only inside pytest temporary directories."""

import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import socket
import subprocess

import jsonschema
import pytest

from src.tools.tool_manager import ToolManager


ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / "tests/fixtures/harborcloud/nullable_minutes.patch"
CONSUMERS = ("HarborDesk", "Ledgerline")
SOURCE_HASHES = {
    "HarborDesk": ("4a040a0015be1ba02d7b38dbbce63bc85407a4811db6701b97cc6848e8a54946",
                   "a382040956331cb3abf9ae477d9b603ce82f11b2e5c2b1c1ef552aee291d9041"),
    "Ledgerline": ("30369fb8cf5c2dd788c7dfeb280ae99494465efdfe5ed3b899657191abeab01e",
                   "eaf62697ad14fbe1e68c9d8e30917451b47540e7dc6c68b7d3b8459a1614b108"),
}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def blocked(*args, **kwargs):
        pytest.fail("Candidate verification must not contact network or models")

    for name in ("create_connection", "getaddrinfo"):
        monkeypatch.setattr(socket, name, blocked)
    for name in ("connect", "connect_ex", "sendto"):
        monkeypatch.setattr(socket.socket, name, blocked)


@pytest.fixture
def candidate_sources(tmp_path):
    allowed = {f"envs_new/tools/{name}.py" for name in CONSUMERS}
    headers = [line[4:] for line in PATCH.read_text().splitlines()
               if line.startswith(("--- ", "+++ "))]
    assert len(headers) == 4
    for header in headers:
        path = PurePosixPath(header)
        assert path.parts[0] in ("a", "b") and ".." not in path.parts
        assert str(PurePosixPath(*path.parts[1:])) in allowed
    baseline, candidate = tmp_path / "original", tmp_path / "candidate"
    patches = {chunk.splitlines()[0]: "--- a/" + chunk
               for chunk in PATCH.read_text().split("--- a/")[1:]}
    for name in CONSUMERS:
        source = ROOT / "envs_new/tools" / f"{name}.py"
        canonical_bytes = source.read_bytes()
        original_hash, candidate_hash = SOURCE_HASHES[name]
        digest = hashlib.sha256(canonical_bytes).hexdigest()
        assert digest in (original_hash, candidate_hash), f"Unknown canonical {name} source"
        target = baseline / "envs_new/tools" / source.name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(canonical_bytes)
        if digest == candidate_hash:
            reversed_patch = subprocess.run(
                ["patch", "-R", "-p1", "--batch", "--fuzz=0"],
                input=patches[f"envs_new/tools/{name}.py"], cwd=baseline,
                capture_output=True, text=True, check=False,
            )
            assert reversed_patch.returncode == 0, reversed_patch.stdout + reversed_patch.stderr
        assert hashlib.sha256(target.read_bytes()).hexdigest() == original_hash
        assert source.read_bytes() == canonical_bytes
    shutil.copytree(baseline, candidate)
    applied = subprocess.run(
        ["patch", "--forward", "-p1", "--batch", "--fuzz=0", "-i", str(PATCH)],
        cwd=candidate, capture_output=True, text=True, check=False,
    )
    assert applied.returncode == 0, applied.stdout + applied.stderr
    for name in CONSUMERS:
        target = candidate / "envs_new/tools" / f"{name}.py"
        assert hashlib.sha256(target.read_bytes()).hexdigest() == SOURCE_HASHES[name][1]
    return candidate


def manager_at(root, names=CONSUMERS):
    manager = ToolManager(builtin_config_path="")
    for name in names:
        assert manager.register_server(name, str(root / "envs_new/tools" / f"{name}.py"))
    return manager


def call(manager, name, tool, arguments, client="probe"):
    result = manager.call_tool(f"{name}-{client}", f"{name.lower()}_{tool}", arguments)
    return json.loads(result)


def saved_producer():
    judge = json.loads((ROOT / "envs_new/judges/Covenant.json").read_text())
    source = ROOT / "envs_new/tools/Covenant.py"
    registry = json.loads((ROOT / "configs/environment_config.json").read_text())
    assert hashlib.sha256(source.read_bytes()).hexdigest() == judge["code_sha256"] == registry["Covenant"]["code_sha256"]
    scenario = next(s for s in judge["scenarios"] if s.get("tool_ledger"))
    ledger = scenario["tool_ledger"]
    event = ledger[44]
    assert event["tool_name"] == "covenant_export_credit_decision"
    payload = json.loads(event["result"])
    assert payload["sla_target_minutes"] is None
    assert payload["reason_code"] == "OUT_OF_SCOPE" and payload["outcome"] == "DENIED"
    return ledger, payload


def recipient_world(manager, name, ledger, payload):
    world = manager.default_world(name)
    if name == "HarborDesk":
        reviews = [json.loads(row["result"]) for row in ledger
                   if row["tool_name"] == "covenant_import_commitment_review" and row["outcome"] == "success"]
        reviews = [row for row in reviews if row["review_request_id"] == payload["review_request_id"]]
        assert {row["request_version"] for row in reviews} == {1, 2}
        world["review_requests"] = {
            f'{row["review_request_id"]}#v{row["request_version"]}': row for row in reviews
        }
    manager.get_or_create_client(f"{name}-probe", world)


def schema_for(manager, name):
    return next(row["function"]["parameters"] for row in manager.tool_schemas
                if row["function"]["name"] == f"{name.lower()}_import_credit_decision")


def refused(result):
    return "error" in result or result.get("success") is False


@pytest.mark.parametrize("name", CONSUMERS)
def test_saved_event44_native_refuses_candidate_preserves_null(candidate_sources, name):
    ledger, payload = saved_producer()
    prior = next(json.loads(row["result"]) for row in ledger
                 if row["tool_name"] == "covenant_export_credit_decision"
                 and json.loads(row["result"]).get("decision_id") == payload["decision_id"]
                 and json.loads(row["result"]).get("decision_version") == 1)
    for root, candidate in ((candidate_sources.parent / "original", False), (candidate_sources, True)):
        manager = manager_at(root, (name,))
        try:
            recipient_world(manager, name, ledger, payload)
            assert call(manager, name, "import_credit_decision", prior) == prior
            before = manager.get_config(f"{name}-probe")
            result = call(manager, name, "import_credit_decision", payload)
            schema = schema_for(manager, name)
            if not candidate:
                assert refused(result)
                assert before == manager.get_config(f"{name}-probe")
                with pytest.raises(jsonschema.ValidationError):
                    jsonschema.validate(payload, schema)
                continue
            jsonschema.validate(payload, schema)
            assert result == payload
            after = manager.get_config(f"{name}-probe")
            assert before != after
            duplicate = call(manager, name, "import_credit_decision", payload)
            assert refused(duplicate)
            assert "duplicate" in json.dumps(duplicate).lower()
            assert after == manager.get_config(f"{name}-probe")
            if name == "HarborDesk":
                readback = call(manager, name, "get_case", {"case_id": payload["case_id"]})
            else:
                readback = call(manager, name, "list_credit_decisions", {"decision_id": payload["decision_id"]})
            assert contains_exact_wire(readback, payload)
            manager.close_client(f"{name}-probe")
            manager.get_or_create_client(f"{name}-probe", after)
            assert manager.get_config(f"{name}-probe") == after
        finally:
            manager.shutdown()


def contains_exact_wire(value, wire):
    if isinstance(value, dict):
        return all(key in value and value[key] == item for key, item in wire.items()) or any(
            contains_exact_wire(item, wire) for item in value.values())
    if isinstance(value, list):
        return any(contains_exact_wire(item, wire) for item in value)
    return False


@pytest.mark.parametrize("name", CONSUMERS)
@pytest.mark.parametrize("field,bad", [("sla_target_minutes", -1), ("sla_target_minutes", True),
                                      ("sla_target_minutes", "0"), ("sla_target_minutes", 1.5),
                                      ("actual_minutes", None), ("actual_minutes", -1),
                                      ("actual_minutes", False)])
def test_invalid_minutes_refused_atomically(candidate_sources, name, field, bad):
    ledger, payload = saved_producer()
    manager = manager_at(candidate_sources, (name,))
    try:
        recipient_world(manager, name, ledger, payload)
        invalid = {**payload, field: bad}
        if bad == -1:
            # The existing tool exporter omits numeric bounds; storage schemas retain them.
            jsonschema.validate(invalid, schema_for(manager, name))
        else:
            with pytest.raises(jsonschema.ValidationError):
                jsonschema.validate(invalid, schema_for(manager, name))
        module = manager._servers[name]["module"]
        model = module.CreditDecision if name == "HarborDesk" else module.ReceivedCreditDecision
        jsonschema.validate(payload, model.model_json_schema())
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(invalid, model.model_json_schema())
        before = manager.get_config(f"{name}-probe")
        assert refused(call(manager, name, "import_credit_decision", invalid))
        assert before == manager.get_config(f"{name}-probe")
    finally:
        manager.shutdown()


@pytest.mark.parametrize("reason", ("NO_BREACH", "GOODWILL"))
def test_fresh_targetless_case_cannot_fabricate_null_decision(candidate_sources, reason):
    manager = manager_at(candidate_sources, ("HarborDesk",))
    try:
        assert manager.register_server("Covenant", str(ROOT / "envs_new/tools/Covenant.py"))
        for name in ("HarborDesk", "Covenant"):
            manager.get_or_create_client(f"{name}-probe", manager.default_world(name))
        resolved = call(manager, "HarborDesk", "resolve_case", {
            "case_id": "CASE-2026-0408", "resolution_notes": "Upload retry completed successfully.",
        })
        assert not refused(resolved)
        review = call(manager, "HarborDesk", "export_commitment_review", {
            "case_id": "CASE-2026-0408", "request_status": "SUBMITTED",
            "customer_impact": "Freight uploads were delayed.",
        })
        assert review["severity"] == "SEV-3"
        assert call(manager, "Covenant", "import_commitment_review", review) == review
        before = manager.get_config("Covenant-probe")
        result = call(manager, "Covenant", "create_credit_decision", {
            "review_request_id": review["review_request_id"], "review_request_version": 1,
            "outcome": "DENIED", "reason_code": reason, "credit_amount": 0,
        })
        assert result["error"]["code"] == "MISSING_SEVERITY_TARGET"
        assert before == manager.get_config("Covenant-probe")
    finally:
        manager.shutdown()


def test_fresh_covenant_replay_produces_saved_event44(candidate_sources):
    ledger, payload = saved_producer()
    manager = manager_at(ROOT, ("Covenant",))
    try:
        world = manager.default_world("Covenant")
        world = manager.advance_state("Covenant", world, "2026-09-14T17:00:00Z")
        manager.get_or_create_client("Covenant-probe", world)
        observed = None
        for event in ledger[:45]:
            if event["tool_name"] == "advance_time":
                continue
            observed = json.loads(manager.call_tool("Covenant-probe", event["tool_name"], json.loads(event["arguments"])))
            assert observed == json.loads(event["result"])
        assert observed == payload
    finally:
        manager.shutdown()
    recipients = manager_at(candidate_sources)
    try:
        prior = next(json.loads(event["result"]) for event in ledger[:44]
                     if event["tool_name"] == "covenant_export_credit_decision"
                     and json.loads(event["result"]).get("decision_id") == observed["decision_id"])
        for name in CONSUMERS:
            recipient_world(recipients, name, ledger, observed)
            assert call(recipients, name, "import_credit_decision", prior) == prior
            assert call(recipients, name, "import_credit_decision", observed) == observed
    finally:
        recipients.shutdown()
