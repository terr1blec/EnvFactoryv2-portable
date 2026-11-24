"""Offline native replays preserve documented refusals without publishing anything."""

import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/analysis/replay_harborcloud.py"
CASES = ROOT / "tests/fixtures/harborcloud/cases.json"


def replay_module():
    spec = importlib.util.spec_from_file_location("harborcloud_replay", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_original_shared_scope_and_current_source_binding(tmp_path):
    module = replay_module()
    scope, edges, proofs = module.original_scope(ROOT)
    assert scope.startswith("Ecosystem: HarborCloud\n")
    assert len(edges) == 9
    assert len({proof["shared_scope_sha256"] for proof in proofs.values()}) == 1
    assert set(proofs) == set(module.MEMBERS)
    for proof in proofs.values():
        assert hashlib.sha256(Path(proof["source"]).read_bytes()).hexdigest() == proof["sha256"]
    registry = json.loads((ROOT / "configs/environment_config.json").read_text())
    (tmp_path / "configs").mkdir()
    (tmp_path / "envs_new/judges").mkdir(parents=True)
    for name, proof in proofs.items():
        registry[name]["path"] = proof["source"]
        judge = json.loads(Path(proof["judge"]).read_text())
        if name in ("HarborDesk", "Ledgerline"):
            for scenario in judge["scenarios"]:
                scenario.pop("trajectory", None)
        (tmp_path / "envs_new/judges" / f"{name}.json").write_text(json.dumps(judge))
    (tmp_path / "configs/environment_config.json").write_text(json.dumps(registry))
    ecosystem_path = tmp_path / "configs/ecosystem_config.json"
    ecosystem_path.write_text("{}")
    compact_scope, compact_edges, compact_proofs = module.original_scope(tmp_path)
    assert (compact_scope, compact_edges) == (scope, edges)
    assert compact_proofs["HarborDesk"]["judge_scope_available"] is False
    assert all(any(name in key for key in compact_proofs["HarborDesk"]["scope_sources"])
               for name in ("Covenant", "Shipyard", "Watchtower"))
    registered = module.candidate_spec(scope, edges, json.loads(CASES.read_text()))
    ecosystem_path.write_text(json.dumps({"HarborCloud": registered}))
    assert module.original_scope(tmp_path)[:2] == (scope, edges)
    registered["facts"] += " conflicting facts"
    ecosystem_path.write_text(json.dumps({"HarborCloud": registered}))
    with pytest.raises(ValueError, match="disagree"):
        module.original_scope(tmp_path)
    registered["facts"] = scope
    registered["handoffs"][0]["payload"] = {}
    ecosystem_path.write_text(json.dumps({"HarborCloud": registered}))
    with pytest.raises(ValueError, match="handoffs disagree"):
        module.original_scope(tmp_path)
    ecosystem_path.write_text("{}")
    judge_path = tmp_path / "envs_new/judges/HarborDesk.json"
    judge = json.loads(judge_path.read_text())
    for scenario in judge["scenarios"]:
        scenario["decision"] = False
    judge_path.write_text(json.dumps(judge))
    with pytest.raises(ValueError, match="passing current source-bound Judge"):
        module.original_scope(tmp_path)


def test_cases_cover_every_receiver_and_document_post_decision_refusal():
    from src.gen.eco_gen.repair_evidence import refusal_calls, validate_case_routes

    module = replay_module()
    _, edges, _ = module.original_scope(ROOT)
    cases = json.loads(CASES.read_text())
    assert len(cases) == 14
    negative = [case for case in cases if case["id"].startswith("refuse_")]
    receivers = {edge["recipient"].lower() + "_" + edge["receive_tool"] for edge in edges}
    assert len(negative) == len(edges)
    assert {case["calls"][0]["tool"] for case in negative} == receivers
    combined = cases[-1]
    assert combined["id"] == "all_nine_edges_with_documented_post_decision_refusal"
    assert len(combined["calls"]) == 80
    assert 66 in refusal_calls(combined)
    correction = cases[-2]
    assert correction["id"] == "documented_refusal_review_correction_after_decision"
    assert correction["assertions"] == [
        {"target": "result", "call": 12, "path": ["error", "code"], "equals": "invalid_request"}]
    stale_receivers = set()
    for case in cases[:3]:
        assert len(case["calls"]) <= 80
        for index in refusal_calls(case):
            call = case["calls"][index]
            stale_receivers.add(call["tool"])
            assert set(call["arguments"]) == {"$result", "path"}
            assert call["arguments"]["$result"] < index
            read_index = index + 1
            assert "import_" not in case["calls"][read_index]["tool"]
            assert any(check["call"] == read_index and check["equals"] in
                       {"WITHDRAWN", "RESOLVED", "DENIED", "VOIDED"}
                       for check in case["assertions"])
    assert stale_receivers == receivers
    validate_case_routes(cases, edges)


def test_candidate_with_acceptance_cases_is_fully_registrable():
    from src.gen.eco_gen.registry import validate_ecosystem

    module = replay_module()
    scope, edges, _ = module.original_scope(ROOT)
    cases = json.loads(CASES.read_text())
    candidate = module.candidate_spec(scope, edges, cases)
    validate_ecosystem(candidate)
    assert candidate["initial_time"] == "2026-09-14T13:00:00+00:00"
    assert candidate["handoffs"] == edges
    assert all(set(edge) == {"producer", "recipient", "produce_tool", "receive_tool",
                             "payload_path", "payload"} for edge in candidate["handoffs"])
    assert candidate["acceptance_cases"] == cases
    assert candidate["facts"] == scope
    assert isinstance(candidate["environments"], dict)
    assert candidate["keywords"]
    assert "handoff_validation" not in candidate


def test_output_boundary_rejects_repository_and_forbidden_checkout(tmp_path):
    module = replay_module()
    for path in (ROOT, ROOT / "configs", ROOT / "envs_new", Path("/Users/terr1ble/Code/ToolAgent/evidence")):
        with pytest.raises(ValueError, match="outside the repository"):
            module.output_folder(path)
    assert module.output_folder(tmp_path) == tmp_path.resolve()
    (tmp_path / "summary.json").symlink_to(ROOT / "configs/ecosystem_config.json")
    with pytest.raises(ValueError, match="must not be symlinks"):
        module.output_folder(tmp_path)


def test_network_guard_never_falls_back():
    with pytest.raises(RuntimeError, match="forbids network and model execution"):
        replay_module().no_network("https://example.invalid")


def test_cli_rejects_wrong_working_directory_without_outputs(tmp_path):
    output = tmp_path / "evidence"
    completed = subprocess.run([sys.executable, str(SCRIPT), "--output-folder", str(output)],
                               cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert completed.returncode == 2, completed.stderr
    assert not output.exists()


def test_cli_rejects_stale_output_without_overwriting(tmp_path):
    artifact = tmp_path / "summary.json"
    artifact.write_text("old evidence\n")
    completed = subprocess.run([sys.executable, str(SCRIPT), "--output-folder", str(tmp_path)],
                               cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert completed.returncode == 2, completed.stderr
    assert artifact.read_text() == "old evidence\n"
    assert list(tmp_path.iterdir()) == [artifact]


def test_cli_reports_semantic_failure_without_admission(tmp_path):
    cases = json.loads(CASES.read_text())
    cases[-2]["assertions"] = [
        {"target": "result", "call": 12, "path": ["request_status"], "equals": "SUBMITTED"}]
    input_path = tmp_path / "failing-cases.json"
    input_path.write_text(json.dumps(cases))
    output = tmp_path / "evidence"
    completed = subprocess.run([sys.executable, str(SCRIPT), "--output-folder", str(output),
                                "--cases", str(input_path)],
                               cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert completed.returncode == 1, completed.stderr + completed.stdout
    summary = json.loads((output / "summary.json").read_text())
    assert summary["status"] == "defect"
    assert summary["diagnostic_only"] is True
    assert summary["publication_unchanged"] is True
    assert summary["blocked_execution_attempts"] == {"network": 0, "model": 0}
    assert next(case for case in summary["cases"] if case["id"] == cases[-2]["id"])["passed"] is False


def test_native_cases_enforce_exact_canonical_source_regime(tmp_path):
    protected = [ROOT / "configs/environment_config.json", ROOT / "configs/ecosystem_config.json",
                 ROOT / "envs_new/publication_manifest.json"]
    protected += [ROOT / "envs_new/judges" / f"{name}.json" for name in replay_module().MEMBERS]
    _, _, proofs = replay_module().original_scope(ROOT)
    protected += [Path(proof["source"]) for proof in proofs.values()]
    before = {path: path.read_bytes() for path in protected}
    identities = {name: proofs[name]["sha256"] for name in ("HarborDesk", "Ledgerline")}
    old = {"HarborDesk": "4a040a0015be1ba02d7b38dbbce63bc85407a4811db6701b97cc6848e8a54946",
           "Ledgerline": "30369fb8cf5c2dd788c7dfeb280ae99494465efdfe5ed3b899657191abeab01e"}
    fixed = {"HarborDesk": "a382040956331cb3abf9ae477d9b603ce82f11b2e5c2b1c1ef552aee291d9041",
             "Ledgerline": "eaf62697ad14fbe1e68c9d8e30917451b47540e7dc6c68b7d3b8459a1614b108"}
    assert identities == old or identities == fixed, "Unknown or partially restored canonical sources"
    restored = identities == fixed
    registry_before = json.loads(before[ROOT / "configs/ecosystem_config.json"])
    assert ("HarborCloud" in registry_before) is restored
    if restored:
        module = replay_module()
        scope, edges, _ = module.original_scope(ROOT)
        declared = registry_before["HarborCloud"]
        expected = module.candidate_spec(scope, edges, json.loads(CASES.read_text()))
        for key in ("facts", "initial_time", "environments", "acceptance_cases"):
            assert declared[key] == expected[key]
    completed = subprocess.run([sys.executable, str(SCRIPT), "--output-folder", str(tmp_path)],
                               cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert completed.returncode == (0 if restored else 1), completed.stderr + completed.stdout
    summary = json.loads((tmp_path / "summary.json").read_text())
    assert summary["diagnostic_only"] is True
    assert summary["registered"] is restored
    assert summary["publication_unchanged"] is True
    assert summary["blocked_execution_attempts"] == {"network": 0, "model": 0}
    assert summary["model_requests"] == 0
    assert summary["status"] == ("passed" if restored else "invalid_sources")
    assert summary["native_regression_status"] == "passed"
    assert len(summary["source_checks"]) == 9
    incompatible = [row for row in summary["source_checks"] if row["status"] == "incompatible"]
    assert {row["recipient"] for row in incompatible} == (set() if restored else {"HarborDesk", "Ledgerline"})
    if restored:
        from src.gen.eco_gen.registry import native_handoff_passed

        assert all(row["status"] in {"compatible", "needs_evidence"} for row in summary["source_checks"])
        published = registry_before["HarborCloud"]
        native_path = published["handoff_validation"]["artifact"]
        assert native_path in summary["publication_hashes_before"]
        assert native_path in summary["publication_hashes_after"]
        native = json.loads((ROOT / native_path).read_text())
        assert native_handoff_passed(published, native)
        assert native["source_hashes"] == {name: proof["sha256"] for name, proof in proofs.items()}
        assert len(native["checks"]) == 9 and all(check["passed"] for check in native["checks"])
    else:
        assert sum(row["status"] == "compatible" and row["passed"] for row in summary["source_checks"]) == 7
    assert all(row["producer"] == "Covenant" for row in incompatible)
    assert all({conflict["field"] for conflict in row["conflicts"]} == {"sla_target_minutes"}
               for row in incompatible)
    assert all(edge["native_gate_passed_in_cases"] for edge in summary["coverage"])
    report = json.loads((tmp_path / "native-report.json").read_text())
    cases = json.loads(CASES.read_text())
    by_id = {case["id"]: case for case in report["regressions"]}
    assert len(by_id) == 14
    assert set(by_id) == {case["id"] for case in cases}
    assert all(case["passed"] for case in by_id.values())
    assert all(not case["unresolved_calls"] and not case["state_errors"] for case in by_id.values())
    combined = by_id["all_nine_edges_with_documented_post_decision_refusal"]
    assert all(check["passed"] for check in combined["checks"])
    assert len(combined["checks"]) == 9
    assert not report["blocked_attempts"]
    from src.gen.eco_gen.registry import validate_ecosystem

    candidate = json.loads((tmp_path / "candidate-spec.DO-NOT-REGISTER.json").read_text())
    validate_ecosystem(candidate)
    assert candidate["acceptance_cases"] == cases
    assert all("terminal_replay" not in edge for edge in candidate["handoffs"])
    assert not (tmp_path / "diagnostic-spec.NOT-REGISTRABLE.json").exists()
    assert before == {path: path.read_bytes() for path in protected}
