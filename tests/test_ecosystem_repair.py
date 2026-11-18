"""Repair regressions use actual native worlds; only planning/coding/model transport are mocked."""

from copy import deepcopy
from contextlib import nullcontext
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace, MethodType
from unittest.mock import AsyncMock

import pytest

from src.gen.eco_gen import EcoGen
from src.gen import GenContextManager
from src.gen.eco_gen.grade import regression_requirements
from src.gen.eco_gen.registry import load_ecosystems, save_ecosystems, handoff_fingerprint
from src.gen.env_gen import EnvGen, EnvGenConfig, CandidateRevision
from src.gen.env_gen.library import sha256_bytes
from src.gen.patch import apply_delta
from tests.test_ecosystem_grade import library, receipt
from tests.test_ecosystem_handoffs import NATIVE_SOURCE


def setup(tmp_path, monkeypatch, **kwargs):
    gen, spec, old, seen, entries = library(tmp_path, monkeypatch, **kwargs)
    base = EnvGenConfig(environment_config_path=old.environment_config_path,
        ecosystem_config_path=gen.config.ecosystem_config_path, tool_folder=tmp_path / "tools",
        sketch_folder=old.sketch_folder, judge_folder=old.judge_folder, research_folder=tmp_path / "research",
        temp_folder=tmp_path / "temp", log_folder=tmp_path / "logs/environments")
    gen._env_base = base
    gen.context_manager = GenContextManager()
    # Repeat deterministic mock agent actions for each independent audit, not across worlds.
    audit = EcoGen.audit_handoffs
    async def independent(self, *args, **kwargs):
        seen.clear()
        return await audit(self, *args, **kwargs)
    gen.audit_handoffs = MethodType(independent, gen)
    return gen, spec, base, entries


def all_bytes(root):
    return {p: p.read_bytes() for p in root.rglob("*") if p.is_file()
            and "reports" not in p.parts and "logs" not in p.parts}


def approved_review(packet, reason):
    return {"approved": True, "reason": reason, "findings": [
        {"id": finding["id"], "status": "passed", "reason": "The matching correction and preservation witnesses pass."}
        for finding in packet["baseline_diagnosis"]["findings"] if finding["status"] == "failed"]}


def witness():
    return {"id": "duplicate_refusal", "finding_ids": ["F1"], "blocker_artifacts": [], "calls": [
        {"tool": "producer_emit", "arguments": {"quantity": 3}},
        {"tool": "recipient_prepare", "arguments": {"record_id": {"$result": 0, "path": ["record_id"]}}},
        {"tool": "recipient_receive", "arguments": {"record_id": {"$result": 0, "path": ["record_id"]},
                                                      "value": {"$result": 0, "path": ["value"]}}},
        {"tool": "recipient_lookup", "arguments": {"business_id": {"$result": 0, "path": ["record_id"]}}},
        {"tool": "recipient_receive", "arguments": {"record_id": {"$result": 0, "path": ["record_id"]},
                                                      "value": {"$result": 0, "path": ["value"]}}}], "assertions": [
        {"target": "result", "call": 0, "path": ["value"], "equals": 6, "preserve": True},
        {"target": "result", "call": 3, "path": ["record", "value"], "equals": 6, "preserve": True},
        {"target": "result", "call": 4, "path": ["error", "code"], "equals": "DUPLICATE"}]}


def coding(gen, monkeypatch, *, bad_opening=False, bad_policy=False):
    plan = {"action": "repair", "reason": "Duplicate receives must be an atomic native refusal.",
            "members": [{"name": "Recipient", "scope": ["Recipient.receive"],
                         "instruction": "Refuse an unchanged held-state duplicate with native DUPLICATE error.",
                         "schema_delta": [], "opening_delta": []}], "contract_delta": [], "regressions": [witness()]}
    if bad_policy:
        plan["members"][0]["scope"].append("AUTHORING_POLICY")
    async def planning(context, packet):
        gen.context_manager.remember_prompt_contract(context.id, "EcosystemRepairPlanAgent", json.dumps(packet))
        candidate = deepcopy(plan)
        candidate["regressions"][0]["blocker_artifacts"] = [b["artifact"] for b in packet.get("blockers", [])]
        return candidate
    async def review(_context, packet):
        return approved_review(packet, "Fixed native duplicate refusal and unchanged authority/business behavior.")
    gen.plan_repair = planning
    gen.review_repair = review
    revised = []
    async def revise(**kwargs):
        source = kwargs["source"].replace(b'return {"duplicate": True}', b'return {"error": {"code": "DUPLICATE"}}')
        if bad_opening:
            source = source.replace(b'next_id: int = 1', b'next_id: int = 999')
        if bad_policy:
            source = source.replace(b'"seed": []', b'"seed": ["/rows", "/prepared"]')
        revised.append(kwargs)
        return CandidateRevision("Recipient", source, kwargs["sketch"], {"admitted": True, "code_sha256": sha256_bytes(source)})
    editor = SimpleNamespace(revise=revise)
    monkeypatch.setattr(EnvGen, "for_evolution", lambda _: editor)
    return plan, revised


def broken_source():
    return NATIVE_SOURCE.replace('return {"error": {"code": "DUPLICATE"}}', 'return {"duplicate": True}')


@pytest.mark.asyncio
async def test_module_helper_scope_is_rejected_before_ecosystem_revision(tmp_path, monkeypatch):
    source = broken_source() + '\ndef _parse_instant(value):\n    return value\n'
    gen, _, _, _ = setup(tmp_path, monkeypatch, source=source)
    plan, revised = coding(gen, monkeypatch)
    plan["members"][0]["scope"].append("Recipient._parse_instant")
    before = all_bytes(tmp_path)
    report = await gen.repair(name="Linked")
    assert "module-level binding" in report["reason"], report
    assert revised == [] and all_bytes(tmp_path) == before


@pytest.mark.asyncio
@pytest.mark.parametrize("path", [["rows"], ["Unknown", "rows"], []])
async def test_state_witness_requires_known_member_before_revision(tmp_path, monkeypatch, path):
    gen, _, _, _ = setup(tmp_path, monkeypatch, source=broken_source())
    plan, revised = coding(gen, monkeypatch)
    plan["regressions"][0]["assertions"].append({"target": "state", "path": path, "equals": {}})
    before = all_bytes(tmp_path)
    report = await gen.repair(name="Linked")
    assert "state path must start with" in report["reason"], report
    assert revised == [] and all_bytes(tmp_path) == before
    assert not report["published"]


@pytest.mark.asyncio
@pytest.mark.parametrize("dry_run", [False, True])
async def test_evidence_repair_keeps_source_and_dry_run_preserves_registries(tmp_path, monkeypatch, dry_run):
    gen, _, base, entries = setup(tmp_path, monkeypatch)
    originals = all_bytes(tmp_path)
    report = await gen.repair(name="Linked", dry_run=dry_run)
    assert report["status"] == "passed", report
    assert report["outcome"] == ("dry_run" if dry_run else "published")
    assert report["changed_members"] == []
    assert all(Path(e["path"]).read_bytes() == originals[Path(e["path"])] for e in entries.values())
    if dry_run:
        assert all_bytes(tmp_path) == originals
        assert not report["receipt_published"]
    else:
        assert receipt(gen)["passed"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("dry_run", [True, False])
async def test_member_fix_is_witnessed_and_group_published_only_after_native_audit(tmp_path, monkeypatch, dry_run):
    gen, _, base, entries = setup(tmp_path, monkeypatch, source=broken_source())
    path = base.judge_folder / "Recipient.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "guidelines": ["Keep duplicate refusal atomic."]}))
    _, revised = coding(gen, monkeypatch)
    originals = all_bytes(tmp_path)
    report = await gen.repair(name="Linked", dry_run=dry_run)
    assert report["status"] == "passed", report
    assert report["changed_members"] == ["Recipient"] and revised
    assert revised[0]["guidelines"] == ["Keep duplicate refusal atomic."]
    folder = Path(report["artifact"]).parent
    baseline = json.loads((folder / "baseline_regressions.json").read_text())
    assert not baseline["regressions"][0]["passed"]
    assert (folder / "members/Recipient/revision.diff").is_file()
    if dry_run:
        assert all_bytes(tmp_path) == originals
        assert not regression_requirements(gen, "Linked")
    else:
        new = json.loads(base.environment_config_path.read_text())["Recipient"]
        assert b'duplicate": True' not in Path(new["path"]).read_bytes()
        assert receipt(gen)["source_hashes"]["Recipient"] == new["code_sha256"]
        assert regression_requirements(gen, "Linked")[0]["id"] == "duplicate_refusal"
        history = json.loads((base.tool_folder.parent / "evolution/Recipient.json").read_text())
        assert history["revisions"][-1]["action"] == "repair"
        assert history["revisions"][-1]["trigger_ecosystem"] == "Linked"
        # Future repair validation retains the published executable witness.
        again = await gen.repair(name="Linked")
        assert again["status"] == "passed", again


@pytest.mark.asyncio
async def test_native_blocker_repairs_even_when_static_grading_is_unavailable(tmp_path, monkeypatch):
    import src.gen.eco_gen.repair as ecosystem_repair
    gen, _, base, _ = setup(tmp_path, monkeypatch, source=broken_source())
    _, revised = coding(gen, monkeypatch)
    async def unavailable(*_args, **_kwargs):
        raise RuntimeError("Static rubric provider unavailable")
    monkeypatch.setattr(ecosystem_repair, "grade", unavailable)
    report = await gen.repair(name="Linked")
    assert report["outcome"] == "published", report
    assert report["changed_members"] == ["Recipient"] and len(revised) == 1
    diagnosis = json.loads(Path(report["baseline_diagnosis"]).read_text())
    assert diagnosis["intake"] == "native" and diagnosis["findings"][0]["code"] == "native_blocker"
    assert receipt(gen)["passed"]
    assert regression_requirements(gen, "Linked")[0]["id"] == "duplicate_refusal"
    entry = json.loads(base.environment_config_path.read_text())["Recipient"]
    assert receipt(gen)["source_hashes"]["Recipient"] == entry["code_sha256"]


@pytest.mark.asyncio
async def test_preservation_only_control_can_accompany_a_reproduced_member_repair(tmp_path, monkeypatch):
    gen, _, _, _ = setup(tmp_path, monkeypatch, source=broken_source())
    plan, revised = coding(gen, monkeypatch)
    plan["regressions"].insert(0, {
        "id": "producer_normal_control", "finding_ids": [], "blocker_artifacts": [],
        "calls": [{"tool": "producer_emit", "arguments": {"quantity": 3}}],
        "assertions": [{"target": "result", "call": 0, "path": ["value"],
                        "equals": 6, "preserve": True}],
    })
    report = await gen.repair(name="Linked")
    assert report["status"] == "passed" and report["published"], report
    assert report["changed_members"] == ["Recipient"] and len(revised) == 1
    folder = Path(report["artifact"]).parent
    baseline = json.loads((folder / "baseline_regressions.json").read_text())["regressions"]
    assert baseline[0]["passed"] and not baseline[1]["passed"]
    candidate = json.loads((folder / "candidate_regressions.json").read_text())["regressions"]
    assert all(row["passed"] for row in candidate)
    assert {case["id"] for case in regression_requirements(gen, "Linked")} == {
        "producer_normal_control", "duplicate_refusal",
    }


@pytest.mark.asyncio
async def test_preservation_only_plan_cannot_authorize_a_member_revision(tmp_path, monkeypatch):
    gen, _, _, _ = setup(tmp_path, monkeypatch, source=broken_source())
    plan, revised = coding(gen, monkeypatch)
    plan["regressions"] = [{
        "id": "producer_normal_control", "finding_ids": ["F1"], "blocker_artifacts": [],
        "calls": [{"tool": "producer_emit", "arguments": {"quantity": 3}}],
        "assertions": [{"target": "result", "call": 0, "path": ["value"],
                        "equals": 6, "preserve": True}],
    }]
    before = all_bytes(tmp_path)
    report = await gen.repair(name="Linked")
    assert report["status"] == "incomplete" and report["outcome"] == "refused", report
    assert not report["published"] and not revised
    assert all_bytes(tmp_path) == before


@pytest.mark.asyncio
async def test_current_baseline_audit_is_not_a_historical_blocker(tmp_path, monkeypatch):
    gen, _, _, _ = setup(tmp_path, monkeypatch, source=broken_source())
    coding(gen, monkeypatch)
    report = await gen.repair(name="Linked")
    assert report["outcome"] == "published", report
    assert json.loads(Path(report["baseline_native"]).read_text())["status"] == "defect"
    operation = Path(report["artifact"]).parent.resolve()
    assert not any(Path(b["artifact"]).resolve().is_relative_to(operation) for b in report["known_blockers"])


@pytest.mark.asyncio
async def test_repair_cannot_widen_authoring_permissions_even_inside_scope(tmp_path, monkeypatch):
    source = broken_source() + '\nAUTHORING_POLICY = {"seed": [], "advance": []}\n'
    gen, _, _, _ = setup(tmp_path, monkeypatch, source=source)
    coding(gen, monkeypatch, bad_policy=True)
    before = all_bytes(tmp_path)
    report = await gen.repair(name="Linked")
    assert report["outcome"] == "refused", report
    assert "authoring permissions" in report["reason"]
    assert all_bytes(tmp_path) == before and receipt(gen) is None


@pytest.mark.asyncio
async def test_repair_preserves_other_verified_ecosystem_receipts_for_changed_member(tmp_path, monkeypatch):
    gen, spec, base, entries = setup(tmp_path, monkeypatch, source=broken_source())
    coding(gen, monkeypatch)
    other = {**deepcopy(spec), "name": "Other"}
    other["handoff_validation"] = {"passed": True, "contract_hash": handoff_fingerprint(other),
                                    "source_hashes": {n: e["code_sha256"] for n, e in entries.items()}}
    save_ecosystems(gen.config.ecosystem_config_path, {"Linked": spec, "Other": other})
    report = await gen.repair(name="Linked")
    assert report["outcome"] == "published", report
    current = load_ecosystems(gen.config.ecosystem_config_path)["Other"]["handoff_validation"]
    assert current["passed"]
    assert current["source_hashes"]["Recipient"] == json.loads(base.environment_config_path.read_text())["Recipient"]["code_sha256"]


@pytest.mark.asyncio
@pytest.mark.parametrize("dry_run", [False, True])
async def test_concurrent_source_change_rejects_publication(tmp_path, monkeypatch, dry_run):
    gen, _, base, entries = setup(tmp_path, monkeypatch, source=broken_source())
    coding(gen, monkeypatch)
    review = gen.review_repair
    async def mutate(context, packet):
        if packet["phase"] == "final":
            Path(entries["Producer"]["path"]).write_text("# concurrent evolution\n")
        return await review(context, packet)
    gen.review_repair = mutate
    recipient = Path(entries["Recipient"]["path"])
    before = recipient.read_bytes()
    report = await gen.repair(name="Linked", dry_run=dry_run)
    assert report["outcome"] == "stale_snapshot", report
    assert recipient.read_bytes() == before and receipt(gen) is None


@pytest.mark.asyncio
async def test_publication_merges_sibling_ecosystem_created_during_review(tmp_path, monkeypatch):
    gen, spec, _, entries = setup(tmp_path, monkeypatch, source=broken_source())
    coding(gen, monkeypatch)
    review = gen.review_repair
    async def mutate(context, packet):
        if packet["phase"] == "final":
            latest = load_ecosystems(gen.config.ecosystem_config_path)
            sibling = {"name": "Sibling", "description": "An independent civic setting.", "keywords": ["civic"],
                       "environments": {"Unrelated": "Owns independent civic mapping."}}
            latest["Sibling"] = sibling
            save_ecosystems(gen.config.ecosystem_config_path, latest)
        return await review(context, packet)
    gen.review_repair = mutate
    report = await gen.repair(name="Linked")
    assert report["outcome"] == "published", report
    current = load_ecosystems(gen.config.ecosystem_config_path)
    assert current["Sibling"]["environments"] == {"Unrelated": "Owns independent civic mapping."}
    assert current["Linked"]["handoff_validation"]["passed"]


@pytest.mark.asyncio
async def test_joint_publication_failure_rolls_back_source_metadata_and_receipts(tmp_path, monkeypatch):
    from src.gen.env_gen import library as lib
    gen, _, base, entries = setup(tmp_path, monkeypatch, source=broken_source())
    coding(gen, monkeypatch)
    before = all_bytes(tmp_path)
    atomic = lib.atomic_bytes
    def fail(path, value):
        if path == gen.config.ecosystem_config_path and not getattr(fail, "done", False):
            fail.done = True
            raise OSError("injected ecosystem commit failure")
        return atomic(path, value)
    monkeypatch.setattr(lib, "atomic_bytes", fail)
    report = await gen.repair(name="Linked")
    assert report["outcome"] == "error" and "injected" in report["reason"], report
    assert all_bytes(tmp_path) == before
    assert not lib.pending_receipt(base.tool_folder).exists()
    assert not regression_requirements(gen, "Linked")


@pytest.mark.asyncio
async def test_replay_inserts_native_duplicates_without_calling_model(tmp_path, monkeypatch):
    gen, spec, base, _ = setup(tmp_path, monkeypatch)
    old = await gen._operation(gen.audit_handoffs, spec, base)
    # Earlier evidence might omit immediate probes while retaining the state-continuous readback.
    ledger = [e for e in old["ledger"] if not e.get("duplicate_probe")]
    gen._run_agent = AsyncMock(side_effect=AssertionError("Replay must not call a model"))
    result = await gen._operation(gen.audit_handoffs, spec, base, replay_events=ledger)
    assert result["status"] == "passed", result
    assert result["evidence_replayed"] and any(e.get("duplicate_probe") for e in result["ledger"])
    gen._run_agent.assert_not_called()


@pytest.mark.asyncio
async def test_replay_drift_never_certifies_old_ledger(tmp_path, monkeypatch):
    gen, spec, base, _ = setup(tmp_path, monkeypatch)
    old = await gen._operation(gen.audit_handoffs, spec, base)
    old["ledger"][0]["after_state_hash"] = "stale"
    result = await gen._operation(gen.audit_handoffs, spec, base, replay_events=old["ledger"])
    assert result["status"] == "replay_drift" and "diverged" in result["error"]


@pytest.mark.asyncio
async def test_provider_failure_never_triggers_source_revision(tmp_path, monkeypatch):
    gen, _, _, _ = setup(tmp_path, monkeypatch, failure=ConnectionError("gateway offline"))
    monkeypatch.setattr(EnvGen, "for_evolution", lambda _: pytest.fail("Transport failure cannot trigger code repair"))
    before = all_bytes(tmp_path)
    report = await gen.repair(name="Linked")
    assert report["status"] == "incomplete" and all_bytes(tmp_path) == before


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", ["published", "candidate"])
async def test_incomplete_regression_audit_is_not_a_member_defect(tmp_path, monkeypatch, phase):
    from src.gen.artifacts import report_root
    gen, _, _, _ = setup(tmp_path, monkeypatch, source=broken_source() if phase == "candidate" else NATIVE_SOURCE)
    if phase == "published":
        suite = report_root(gen.config) / "ecosystem/Linked/prior/regression_suite.json"
        suite.parent.mkdir(parents=True)
        suite.write_text(json.dumps({"published": True, "cases": [witness()]}))
        async def plan(*args, **kwargs):
            pytest.fail("An incomplete published regression cannot trigger source repair")
        gen.plan_repair = plan
        revised = []
        monkeypatch.setattr(EnvGen, "for_evolution", lambda _: pytest.fail("Incomplete evidence cannot trigger coding"))
    else:
        _, revised = coding(gen, monkeypatch)
    audit = gen.audit_handoffs.__func__
    async def incomplete(self, context, *args, **kwargs):
        path = kwargs.get("report_path")
        if path is not None and Path(path).name == f"{phase}_regressions.json":
            report = {"status": "incomplete", "artifact": str(path),
                      "error": "Private regression world could not initialize", "regressions": []}
            Path(path).write_text(json.dumps(report))
            return report
        return await audit(self, context, *args, **kwargs)
    gen.audit_handoffs = MethodType(incomplete, gen)
    before = all_bytes(tmp_path)
    report = await gen.repair(name="Linked")
    assert report["status"] == "incomplete", report
    assert report["outcome"] == ("evidence_incomplete" if phase == "published" else "incomplete")
    assert not report["published"] and all_bytes(tmp_path) == before and receipt(gen) is None
    assert len(revised) == (1 if phase == "candidate" else 0)
    assert not (tmp_path / "evolution/Recipient.json").exists()


def delta(path, before, after, *, present=True):
    return {"path": path, "before_present": present, "before": before,
            "after_present": True, "after": after}


def test_exact_schema_exceptions_cannot_mask_unrelated_drift():
    from src.gen.env_gen.checks import contract_drift
    contract = {"tools": {"a_receive": {"properties": {"value": {"type": "integer"}}, "required": ["value"]}}, "state": []}
    edit = delta(["tools", "a_receive", "properties", "value", "type"], "integer", ["integer", "null"])
    candidate = apply_delta(contract, [edit])
    assert not contract_drift(contract, candidate, schema_delta=[edit])
    assert contract_drift(contract, candidate)
    candidate["tools"]["a_receive"]["required"] = []
    assert contract_drift(contract, candidate, schema_delta=[edit])
    with pytest.raises(ValueError, match="baseline"):
        apply_delta(contract, [{**edit, "before": "string"}])
    with pytest.raises(ValueError, match="overlap"):
        apply_delta(contract, [edit, edit])


@pytest.mark.parametrize("held", [[], [{"producer": "Existing", "recipient": "Recipient"}]])
def test_reviewed_handoff_delta_appends_at_the_next_index(held):
    original = {"handoffs": held}
    edge = {"producer": "NewOwner", "recipient": "Recipient"}
    edit = delta(["handoffs", len(held)], None, edge, present=False)
    candidate = apply_delta(original, [edit])
    assert candidate["handoffs"] == [*held, edge]


@pytest.mark.parametrize("index,present,after_present", [
    (2, False, True), (1, True, True), (0, False, True),
    (0, True, False), (1, False, False),
])
def test_handoff_append_cannot_skip_overwrite_or_delete(index, present, after_present):
    original = {"handoffs": [{"producer": "Existing", "recipient": "Recipient"}]}
    edit = delta(["handoffs", index], original["handoffs"][0], {}, present=present)
    edit["after_present"] = after_present
    with pytest.raises(ValueError):
        apply_delta(original, [edit])


def test_appended_handoff_cannot_be_patched_again_in_the_same_delta():
    edge = {"producer": "Owner", "recipient": "Recipient"}
    with pytest.raises(ValueError, match="overlap"):
        apply_delta({"handoffs": []}, [delta(["handoffs", 0], None, edge, present=False),
            delta(["handoffs", 0, "recipient"], "Recipient", "Other")])


@pytest.mark.asyncio
@pytest.mark.parametrize("argv", [["--ecosystem", "A", "--dry-run"],
    ["--ecosystem", "A", "--allow-contract-update"], ["--ecosystem", "A", "--repair", "--count", "2"],
    ["--ecosystem", "A", "--grade", "--count", "2"], ["--ecosystem", "A", "--grade", "--repair"]])
async def test_maintenance_cli_rejects_ambiguous_modes_before_loading_models(argv, monkeypatch):
    from scripts.gen import run_ecogen
    monkeypatch.setattr(run_ecogen, "load_settings", lambda _: pytest.fail("must validate flags before models"))
    with pytest.raises(SystemExit):
        await run_ecogen.main(run_ecogen.parser().parse_args(argv))








@pytest.mark.asyncio
async def test_missing_member_build_is_isolated_until_native_audit_and_reuses_saved_research(tmp_path, monkeypatch):
    gen, spec, base, entries = setup(tmp_path, monkeypatch)
    original_source = Path(entries["Recipient"]["path"]).read_bytes()
    registry = json.loads(base.environment_config_path.read_text())
    registry.pop("Recipient")
    base.environment_config_path.write_text(json.dumps(registry))
    Path(entries["Recipient"]["path"]).unlink()
    (base.judge_folder / "Recipient.json").unlink()
    (base.research_folder / "Recipient.md").write_text("Saved domain research with local workflow guidance")
    before = all_bytes(tmp_path)
    calls = []
    class Builder:
        def __init__(self, config):
            self.config = config
        async def gen(self, research_report="", **kwargs):
            calls.append((self.config, research_report))
            assert self.config.environment_config_path != base.environment_config_path
            assert "Recipient" not in json.loads(base.environment_config_path.read_text())
            path = self.config.tool_folder / "Recipient.py"
            path.write_bytes(original_source)
            registry = json.loads(self.config.environment_config_path.read_text())
            registry["Recipient"] = {"path": str(path), "code_sha256": sha256_bytes(original_source)}
            self.config.environment_config_path.write_text(json.dumps(registry))
            (self.config.sketch_folder / "Recipient.json").write_text(json.dumps({"name": "Recipient", "description": "Receives native results"}))
            (self.config.judge_folder / "Recipient.json").write_text(json.dumps({"registered": True, "code_sha256": sha256_bytes(original_source)}))
            return "Recipient"
    monkeypatch.setattr("src.gen.eco_gen.EnvGen", Builder)
    async def review(_context, _packet):
        return {"approved": True, "reason": "A genuinely missing member with full native admission and joint evidence"}
    gen.review_repair = review
    result = await gen.repair(name="Linked", dry_run=True)
    assert result["status"] == "passed", result
    assert result["changed_members"] == ["Recipient"]
    assert calls[0][1].startswith("Saved domain research")
    assert all_bytes(tmp_path) == before


@pytest.mark.asyncio
async def test_historical_business_blocker_needs_fixed_witness_and_stays_checked_after_publication(tmp_path, monkeypatch):
    gen, spec, base, entries = setup(tmp_path, monkeypatch)
    old = Path(gen.config.log_folder) / "handoff_audit_Linked_blocker.json"
    old.parent.mkdir(exist_ok=True)
    old.write_text(json.dumps({"ecosystem": "Linked", "source_hashes": {n: e["code_sha256"] for n, e in entries.items()},
        "contract_hash": handoff_fingerprint(spec), "error": "Auditor reported a blocked workflow: local preparation missing"}))
    case = witness()
    case["id"] = "legitimate_preparation_continuation"
    case["blocker_artifacts"] = [str(old)]
    # All intended assertions already pass: evidence continuation must not require code changes.
    async def plan(_context, _packet):
        return {"action": "evidence", "reason": "The real local prepare operation closes the native workflow",
                "members": [], "contract_delta": [], "regressions": [case]}
    async def review(_context, _packet):
        return {"approved": True, "reason": "Recovery case exercises the exact previously missing prerequisite"}
    gen.plan_repair, gen.review_repair = plan, review
    result = await gen.repair(name="Linked")
    assert result["status"] == "passed" and not result["changed_members"], result
    again = await gen.repair(name="Linked")
    assert again["status"] == "passed", again
    assert regression_requirements(gen, "Linked")[0]["id"] == case["id"]


@pytest.mark.asyncio
async def test_contract_candidate_is_reviewable_but_opt_in_before_coding(tmp_path, monkeypatch):
    gen, spec, base, entries = setup(tmp_path, monkeypatch, source=broken_source())
    plan, revised = coding(gen, monkeypatch)
    plan["contract_delta"] = [delta(["facts"], spec["facts"], spec["facts"] + " Explicit local order prerequisite.")]
    before = all_bytes(tmp_path)
    result = await gen.repair(name="Linked", dry_run=True)
    assert result["outcome"] == "contract_update_required", result
    assert not revised and all_bytes(tmp_path) == before
    assert Path(result["artifact"]).with_name("plan.json").is_file()
    result = await gen.repair(name="Linked", dry_run=True, allow_contract_update=True)
    assert result["status"] == "passed" and revised, result
    assert all_bytes(tmp_path) == before


@pytest.mark.asyncio
async def test_no_failure_before_witness_cannot_authorize_code_changes(tmp_path, monkeypatch):
    gen, _, _, _ = setup(tmp_path, monkeypatch, source=broken_source())
    plan, revised = coding(gen, monkeypatch)
    plan["regressions"][0]["assertions"][-1] = {"target": "result", "call": 0, "path": ["value"], "equals": 6}
    # Baseline native duplicate error still establishes a real defect; use a witness without receive calls.
    plan["regressions"][0]["calls"] = [{"tool": "producer_emit", "arguments": {"quantity": 3}},
        {"tool": "recipient_lookup", "arguments": {"business_id": "R1"}}]
    plan["regressions"][0]["assertions"] = [
        {"target": "result", "call": 0, "path": ["value"], "equals": 6, "preserve": True},
        {"target": "result", "call": 1, "path": ["record"], "equals": None}]
    result = await gen.repair(name="Linked")
    assert result["outcome"] == "refused" and "did not reproduce" in result["reason"], result
    assert not revised


def test_contract_correction_cannot_delete_edge_or_change_role():
    from src.gen.eco_gen.repair import _contract_candidate, RepairRefused
    spec = {"name": "Small", "description": "Two independent owners", "keywords": ["test"],
        "environments": {"A": "Owns upstream", "B": "Owns downstream"},
        "handoffs": [{"producer": "A", "recipient": "B", "produce_tool": "export", "receive_tool": "receive",
                      "payload_path": [], "payload": {"id": "example"}}]}
    with pytest.raises(RepairRefused, match="remove/redirect"):
        _contract_candidate(spec, [delta(["handoffs"], spec["handoffs"], [])])
    with pytest.raises(RepairRefused, match="responsibilities"):
        _contract_candidate(spec, [delta(["environments", "B"], "Owns downstream", "Now owns both sides")])


def test_schema_policy_retains_required_and_default_semantics():
    from src.gen.eco_gen.repair import _requiredness, RepairRefused
    with pytest.raises(RepairRefused, match="requiredness"):
        _requiredness({"required": ["value"]}, {"required": []})
    with pytest.raises(RepairRefused, match="default"):
        _requiredness({"type": "integer"}, {"type": ["integer", "null"], "default": None})
    _requiredness({"required": ["value"]}, {"required": ["value", "authorization_id"]}, allow_additions=True)


def test_reviewed_counter_namespace_updates_actual_allocation_without_permissions():
    from src.gen.eco_gen.repair import _authoring_candidate
    from src.tools.world_author import _counter_floor
    policy = {"seed": ["/requests"], "advance": [], "protected": ["/current_time"],
        "collections": {"/deployments": {"key": "deployment_id", "counter": "/next_id", "counter_prefix": "OLD-"}}}
    edit = delta(["collections", "/deployments", "counter_prefix"], "OLD-", "NEW-")
    current = _authoring_candidate(policy, [edit], allow_contract_update=True,
        contract_delta=[delta(["facts"], "Owner allocation", "Owner allocation in NEW- namespace")])
    assert _counter_floor(["OLD-9999", "NEW-0007"], current["collections"]["/deployments"]) == 8
    assert current["seed"] == ["/requests"]
    assert current["advance"] == []
    assert current["protected"] == ["/current_time"]
    assert current["collections"]["/deployments"]["key"] == "deployment_id"
    assert current["collections"]["/deployments"]["counter"] == "/next_id"


@pytest.mark.parametrize("allow,contract", [(False, []), (False, [{}]), (True, [])])
def test_counter_namespace_requires_explicit_contract_authorization(allow, contract):
    from src.gen.eco_gen.repair import _authoring_candidate, RepairRefused
    policy = {"collections": {"/deployments": {"counter_prefix": "OLD-"}}}
    with pytest.raises(RepairRefused):
        _authoring_candidate(policy, [delta(["collections", "/deployments", "counter_prefix"], "OLD-", "NEW-")],
            allow_contract_update=allow, contract_delta=contract)


@pytest.mark.parametrize("path,before,after", [
    (["seed"], [], ["/deployments"]),
    (["advance"], [], ["/deployments"]),
    (["protected"], ["/current_time"], []),
    (["collections", "/deployments", "key"], "deployment_id", "other_id"),
    (["collections", "/deployments", "counter"], "/next_id", "/unrelated_counter"),
    (["collections", "/deployments", "counter_offset"], 1, 10000),
])
def test_namespace_exception_cannot_change_permissions_or_allocation_rules(path, before, after):
    from src.gen.eco_gen.repair import _authoring_candidate, RepairRefused
    with pytest.raises(RepairRefused):
        _authoring_candidate({}, [delta(path, before, after)], allow_contract_update=True, contract_delta=[{}])


@pytest.mark.asyncio
async def test_nullable_wire_repair_keeps_field_required_and_proves_live_null_storage(tmp_path, monkeypatch):
    from src.gen.env_gen.checks import public_contract
    from src.tools.tool_manager import ToolManager
    source = NATIVE_SOURCE.replace('"value": quantity * 2', '"value": None if quantity == 0 else quantity * 2')
    gen, spec, base, entries = setup(tmp_path, monkeypatch, source=source)
    original = Path(entries["Recipient"]["path"]).read_bytes()
    fixed = original.replace(b'value: int) -> dict:', b'value: int | None) -> dict:')
    manager = ToolManager(builtin_config_path="")
    try:
        manager.register_server("Recipient", entries["Recipient"]["path"], source_code=original)
        old_contract = public_contract(manager, "Recipient")
        manager.unregister_server("Recipient")
        manager.register_server("Recipient", entries["Recipient"]["path"], source_code=fixed)
        new_contract = public_contract(manager, "Recipient")
    finally:
        manager.shutdown()
    path = ["tools", "recipient_receive", "properties", "value"]
    exception = delta(path, old_contract["tools"]["recipient_receive"]["properties"]["value"],
                           new_contract["tools"]["recipient_receive"]["properties"]["value"])
    # Current source's actual null branch is in its admission ledger, not an invented wire example.
    manager = ToolManager(builtin_config_path="")
    try:
        manager.register_server("Producer", entries["Producer"]["path"])
        manager.get_or_create_client("Producer-nullable-branch", manager.default_world("Producer"))
        result = manager.call_tool("Producer-nullable-branch", "producer_emit", {"quantity": 0})
    finally:
        manager.shutdown()
    judge = base.judge_folder / "Producer.json"
    audit = json.loads(judge.read_text())
    audit["scenarios"][0]["tool_ledger"].append({"tool_name": "producer_emit", "outcome": "success", "result": result})
    judge.write_text(json.dumps(audit))
    case = witness()
    case["id"] = "required_nullable_wire"
    case["calls"] = case["calls"][:4] + [
        {"tool": "producer_emit", "arguments": {"quantity": 0}},
        {"tool": "recipient_prepare", "arguments": {"record_id": {"$result": 4, "path": ["record_id"]}}},
        {"tool": "recipient_receive", "arguments": {"record_id": {"$result": 4, "path": ["record_id"]},
                                                       "value": {"$result": 4, "path": ["value"]}}},
        {"tool": "recipient_lookup", "arguments": {"business_id": {"$result": 4, "path": ["record_id"]}}}]
    case["assertions"][-1] = {"target": "result", "call": 7, "path": ["record", "value"], "equals": None}
    case["assertions"].append({"target": "state", "path": ["Recipient", "rows", "R2", "value"], "equals": None})
    async def plan(_ctx, packet):
        case["blocker_artifacts"] = [b["artifact"] for b in packet.get("blockers", [])]
        return {"action": "repair", "reason": "The genuine zero-quantity producer branch emits null; receive is required+nullable",
            "members": [{"name": "Recipient", "scope": ["Recipient.receive"], "instruction": "Accept and persist actual null with requiredness preserved",
                         "schema_delta": [exception], "opening_delta": []}], "contract_delta": [], "regressions": [case]}
    async def review(_ctx, _packet):
        return approved_review(_packet, "Both actual wire shapes are stored unchanged; parameter remains required")
    revised = []
    async def revise(**kwargs):
        revised.append(kwargs)
        return CandidateRevision("Recipient", fixed, kwargs["sketch"], {"admitted": True, "code_sha256": sha256_bytes(fixed)})
    gen.plan_repair, gen.review_repair = plan, review
    monkeypatch.setattr(EnvGen, "for_evolution", lambda _: SimpleNamespace(revise=revise))
    result = await gen.repair(name="Linked", dry_run=True)
    assert result["status"] == "passed", result
    assert revised[0]["schema_delta"] == [exception]
    assert old_contract["tools"]["recipient_receive"]["required"] == new_contract["tools"]["recipient_receive"]["required"]


@pytest.mark.asyncio
async def test_cancelled_repair_writes_report_without_current_library_changes(tmp_path, monkeypatch):
    gen, _, _, _ = setup(tmp_path, monkeypatch, source=broken_source())
    coding(gen, monkeypatch)
    entered = asyncio.Event()
    async def wait(_context, _packet):
        entered.set()
        await asyncio.Future()
    gen.review_repair = wait
    before = all_bytes(tmp_path)
    task = asyncio.create_task(gen.repair(name="Linked"))
    await asyncio.wait_for(entered.wait(), timeout=5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    reports = list((tmp_path / "reports").rglob("repair.json"))
    assert len(reports) == 1
    assert json.loads(reports[0].read_text())["outcome"] == "cancelled"
    assert all_bytes(tmp_path) == before and receipt(gen) is None


def test_interrupted_group_commit_recovers_external_ecosystem_registry_and_source(tmp_path):
    import base64
    from src.gen.env_gen.library import pending_receipt, recover_pending_publication
    tools = tmp_path / "library/tools"
    tools.mkdir(parents=True)
    configs = tmp_path / "configs"
    configs.mkdir()
    registry, ecosystem = configs / "envs.json", configs / "ecosystems.json"
    source = tools / "A.py"
    originals = {registry: b'{"A":{"path":"old.py"}}', ecosystem: b'{"A":{"old":true}}', source: b"old source\n"}
    for path in originals:
        path.write_bytes(b"partial publication")
    pending_receipt(tools).write_text(json.dumps({"version": 2, "edit_id": "test", "batch_folder": None,
        "ecosystem_registry": str(ecosystem), "files": [{"path": str(path),
            "before": base64.b64encode(value).decode(), "before_sha256": sha256_bytes(value)} for path, value in originals.items()]}))
    assert recover_pending_publication(registry, tools)
    assert all(path.read_bytes() == value for path, value in originals.items())
    assert not pending_receipt(tools).exists()


@pytest.mark.asyncio
async def test_candidate_edit_after_native_audit_cannot_publish_unvalidated_bytes(tmp_path, monkeypatch):
    gen, _, base, _ = setup(tmp_path, monkeypatch, source=broken_source())
    coding(gen, monkeypatch)
    review = gen.review_repair
    async def mutate(context, packet):
        if packet["phase"] == "final":
            candidate = next((tmp_path / "reports").glob("ecosystem/Linked/*/members/Recipient/candidate.py"))
            candidate.write_bytes(candidate.read_bytes() + b"\n# changed after successful grade\n")
        return await review(context, packet)
    gen.review_repair = mutate
    before = all_bytes(tmp_path)
    result = await gen.repair(name="Linked")
    assert result["outcome"] == "stale_snapshot", result
    assert all_bytes(tmp_path) == before and receipt(gen) is None


@pytest.mark.asyncio
async def test_later_evolution_cannot_drop_fixed_regression_behind_green_edges(tmp_path, monkeypatch):
    gen, _, base, _ = setup(tmp_path, monkeypatch, source=broken_source())
    plan, _ = coding(gen, monkeypatch)
    case = plan["regressions"][0]
    case["calls"].append({"tool": "producer_note", "arguments": {}})
    case["assertions"].append({"target": "result", "call": 5, "path": [], "equals": "Source operator ready", "preserve": True})
    repaired = await gen.repair(name="Linked")
    assert repaired["status"] == "passed", repaired
    # A subsequent admitted source edit breaks only a fixed witness; ordinary handoff edges stay green.
    registry = json.loads(base.environment_config_path.read_text())
    path = Path(registry["Producer"]["path"])
    changed = path.read_bytes().replace(b'Source operator ready', b'Source status is broken')
    path.write_bytes(changed)
    registry["Producer"]["code_sha256"] = sha256_bytes(changed)
    base.environment_config_path.write_text(json.dumps(registry))
    admission = base.judge_folder / "Producer.json"
    current = json.loads(admission.read_text())
    current["code_sha256"] = sha256_bytes(changed)
    admission.write_text(json.dumps(current))
    before = path.read_bytes()
    repair = await gen.repair(name="Linked")
    assert repair["status"] != "passed", repair
    assert path.read_bytes() == before
    assert regression_requirements(gen, "Linked")[0]["id"] == case["id"]


@pytest.mark.asyncio
async def test_regression_rejects_unasserted_helper_crashes(tmp_path, monkeypatch):
    source = NATIVE_SOURCE.replace('return "Source operator ready"', 'raise RuntimeError("note crashed")')
    assert source != NATIVE_SOURCE
    gen, spec, base, _ = setup(tmp_path, monkeypatch, source=source)
    case = witness()
    case["calls"].append({"tool": "producer_note", "arguments": {}})
    report = await gen._operation(gen.audit_handoffs, spec, base, regression_cases=[case])
    assert report["status"] == "defect", report
    assert not report["regressions"][0]["passed"]
    assert any("crash" in error.lower() for error in report["regressions"][0]["native_errors"])


@pytest.mark.asyncio
@pytest.mark.parametrize("content", ["[]", "null", '"not a report"'])
async def test_malformed_replay_history_does_not_stop_repair(tmp_path, monkeypatch, content):
    gen, _, _, _ = setup(tmp_path, monkeypatch)
    history = gen.config.log_folder / "handoff_audit_Linked_malformed.json"
    history.parent.mkdir(exist_ok=True)
    history.write_text(content)
    report = await gen.repair(name="Linked", dry_run=True)
    assert report["status"] == "passed", report


@pytest.mark.parametrize("content", ["[]", "null", '"not a report"'])
def test_malformed_prior_member_failure_is_ignored(tmp_path, monkeypatch, content):
    from src.gen.eco_gen.grade import Snapshot
    from src.gen.eco_gen.repair import _prior_failures
    gen, spec, base, _ = setup(tmp_path, monkeypatch)
    base.rejected_folder = tmp_path / "rejected"
    base.rejected_folder.mkdir()
    (base.rejected_folder / "Recipient.old.judge.json").write_text(content)
    snapshot = Snapshot(spec, {"Recipient": None})
    assert _prior_failures(gen, base, snapshot) == {}


@pytest.mark.asyncio
async def test_malformed_replay_event_falls_back_to_fresh_native_audit(tmp_path, monkeypatch):
    gen, spec, _, entries = setup(tmp_path, monkeypatch)
    history = gen.config.log_folder / "handoff_audit_Linked_bad_event.json"
    history.parent.mkdir(exist_ok=True)
    history.write_text(json.dumps({"ecosystem": "Linked", "contract_hash": handoff_fingerprint(spec),
        "source_hashes": {name: entry["code_sha256"] for name, entry in entries.items()},
        "ledger": ["not an event"]}))
    report = await gen.repair(name="Linked", dry_run=True)
    assert report["status"] == "passed", report


@pytest.mark.asyncio
async def test_replay_rejects_crashed_helpers_in_a_matching_ledger(tmp_path, monkeypatch):
    source = NATIVE_SOURCE.replace('return "Source operator ready"', 'raise RuntimeError("note crashed")')
    gen, spec, base, _ = setup(tmp_path, monkeypatch, source=source)
    case = witness()
    case["calls"].append({"tool": "producer_note", "arguments": {}})
    original = await gen._operation(gen.audit_handoffs, spec, base, regression_cases=[case])
    report = await gen._operation(gen.audit_handoffs, spec, base,
                                 replay_events=original["regressions"][0]["ledger"])
    assert original["status"] == "defect"
    assert report["status"] == "defect", report
    assert "crashed" in report["error"]


def test_unavailable_regression_result_path_retains_unresolved_call():
    from src.gen.eco_gen.repair_evidence import execute_case
    case = {"id": "missing_reference", "calls": [
        {"tool": "producer_emit", "arguments": {}},
        {"tool": "recipient_receive", "arguments": {"value": {"$result": 0, "path": ["missing"]}}}],
        "assertions": [{"target": "result", "call": 0, "path": ["value"], "equals": 6}]}
    called = []
    def call(tool, arguments):
        called.append(tool)
        return {"value": 6}
    report = execute_case(case, call, lambda: {})
    assert report["unresolved_calls"] == [1] and not report["passed"]
    assert called == ["producer_emit"]


@pytest.mark.asyncio
async def test_descriptive_ecosystem_repair_needs_no_joint_agent(tmp_path, monkeypatch):
    gen, spec, _, _ = setup(tmp_path, monkeypatch)
    spec.pop("handoffs")
    save_ecosystems(gen.config.ecosystem_config_path, {spec["name"]: spec})
    gen._run_agent = AsyncMock(side_effect=AssertionError("No handoff workflow exists to audit"))
    result = await gen.repair(name=spec["name"])
    assert result["outcome"] == "published" and not result["changed_members"]
    gen._run_agent.assert_not_awaited()




@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["plan", "witness"])
async def test_plan_and_baseline_witness_share_bounded_corrections(tmp_path, monkeypatch, failure):
    gen, _, _, _ = setup(tmp_path, monkeypatch, source=broken_source())
    plan, revised = coding(gen, monkeypatch)
    gen.config.output_max_retries = 1
    prompts = []
    async def planning(context, packet):
        key = "EcosystemRepairPlanAgent"
        prompts.append(gen.context_manager.get_prompt(context.id, key))
        gen.context_manager.remember_prompt_contract(context.id, key, json.dumps(packet))
        candidate = deepcopy(plan)
        candidate["regressions"][0]["blocker_artifacts"] = [b["artifact"] for b in packet.get("blockers", [])]
        if len(prompts) == 1:
            if failure == "plan":
                candidate["members"][0]["scope"] = ["Missing.binding"]
            else:
                candidate["regressions"][0]["assertions"][0]["equals"] = 999
        return candidate
    gen.plan_repair = planning
    result = await gen.repair(name="Linked", dry_run=True)
    assert result["status"] == "passed", result
    assert len(prompts) == 2 and len(revised) == 1


@pytest.mark.asyncio
async def test_final_independent_review_blocks_even_with_evolution_review_disabled(tmp_path, monkeypatch):
    gen, _, base, _ = setup(tmp_path, monkeypatch, source=broken_source())
    coding(gen, monkeypatch)
    base.evolve_review = False
    reviews = []
    async def refuse(_context, packet):
        reviews.append(packet)
        return {"approved": False, "reason": "The affected dependency diff is unsafe"}
    gen.review_repair = refuse
    before = all_bytes(tmp_path)
    result = await gen.repair(name="Linked")
    assert result["outcome"] == "refused", result
    assert len(reviews) == 1 and reviews[0]["diffs"]
    assert all_bytes(tmp_path) == before and receipt(gen) is None


@pytest.mark.asyncio
async def test_partial_native_audit_and_passing_regression_never_certify_repair(tmp_path, monkeypatch):
    gen, _, _, _ = setup(tmp_path, monkeypatch, source=broken_source())
    coding(gen, monkeypatch)
    audit = gen.audit_handoffs.__func__
    async def partial(self, context, *args, **kwargs):
        report = await audit(self, context, *args, **kwargs)
        if "candidate_audit" in str(kwargs.get("report_path", "")):
            report.update(status="passed", checks=[])
            Path(report["artifact"]).write_text(json.dumps(report))
        return report
    gen.audit_handoffs = MethodType(partial, gen)
    before = all_bytes(tmp_path)
    result = await gen.repair(name="Linked")
    assert result["outcome"] == "evidence_incomplete" and result["status"] == "incomplete", result
    assert receipt(gen) is None and all_bytes(tmp_path) == before


@pytest.mark.asyncio
async def test_invalid_plan_exhausts_existing_budget_without_nested_retries(tmp_path, monkeypatch):
    gen, _, _, _ = setup(tmp_path, monkeypatch, source=broken_source())
    plan, revised = coding(gen, monkeypatch)
    gen.config.output_max_retries = 1
    attempts = []
    async def invalid(context, packet):
        attempts.append(context.id)
        gen.context_manager.remember_prompt_contract(context.id, "EcosystemRepairPlanAgent", json.dumps(packet))
        candidate = deepcopy(plan)
        candidate["members"][0]["scope"] = ["Missing.binding"]
        return candidate
    gen.plan_repair = invalid
    before = all_bytes(tmp_path)
    report = await gen.repair(name="Linked")
    assert report["outcome"] == "refused", report
    assert "Max output retries" in report["reason"]
    assert len(attempts) == 2 and len(set(attempts)) == 1 and not revised
    assert all_bytes(tmp_path) == before


@pytest.mark.asyncio
@pytest.mark.parametrize("dry_run", [True, False])
async def test_shared_consumer_refusal_blocks_repair_even_after_trigger_passes(tmp_path, monkeypatch, dry_run):
    import src.gen.eco_gen.repair as repair_module
    gen, spec, _, entries = setup(tmp_path, monkeypatch, source=broken_source())
    coding(gen, monkeypatch)
    other = {**deepcopy(spec), "name": "Other"}
    other["handoff_validation"] = {"passed": True, "contract_hash": handoff_fingerprint(other),
        "source_hashes": {n: e["code_sha256"] for n, e in entries.items()}}
    save_ecosystems(gen.config.ecosystem_config_path, {"Linked": spec, "Other": other})
    async def refuse(generator, snapshot, replacements, folder):
        assert "Other" in snapshot.consumers and "Linked" not in snapshot.consumers
        assert set(replacements) == {"Recipient"}
        return {"passed": False, "reason": "Other historical recovery regression failed"}
    monkeypatch.setattr(repair_module, "validate_consumers", refuse)
    before = all_bytes(tmp_path)
    report = await gen.repair(name="Linked", dry_run=dry_run)
    assert report["outcome"] == "refused", report
    assert "Other historical" in report["reason"] and all_bytes(tmp_path) == before
    assert load_ecosystems(gen.config.ecosystem_config_path)["Other"]["handoff_validation"] == other["handoff_validation"]


@pytest.mark.asyncio
async def test_missing_standalone_ledgers_recover_unchanged_sources_with_full_native_proof(tmp_path, monkeypatch):
    gen, _, base, entries = setup(tmp_path, monkeypatch)
    for name, entry in entries.items():
        (base.judge_folder / f"{name}.json").write_text(json.dumps({
            "registered": True, "code_sha256": entry["code_sha256"]}))
    source_bytes = {name: Path(entry["path"]).read_bytes() for name, entry in entries.items()}
    monkeypatch.setattr(EnvGen, "for_evolution", lambda _: pytest.fail("Missing evidence does not request Code"))
    report = await gen.repair(name="Linked")
    assert report["status"] == "passed" and report["changed_members"] == [], report
    assert receipt(gen)["passed"]
    assert [level for level, _ in gen.rubric_calls] == ["environment", "environment", "ecosystem"]
    assert all(Path(entries[name]["path"]).read_bytes() == value for name, value in source_bytes.items())


@pytest.mark.asyncio
async def test_dry_run_rechecks_consumer_contract_after_final_review(tmp_path, monkeypatch):
    gen, spec, _, entries = setup(tmp_path, monkeypatch, source=broken_source())
    coding(gen, monkeypatch)
    other = {**deepcopy(spec), "name": "Other"}
    other["handoff_validation"] = {"passed": True, "contract_hash": handoff_fingerprint(other),
        "source_hashes": {n: e["code_sha256"] for n, e in entries.items()}}
    save_ecosystems(gen.config.ecosystem_config_path, {"Linked": spec, "Other": other})
    review = gen.review_repair
    async def mutate(context, packet):
        latest = load_ecosystems(gen.config.ecosystem_config_path)
        latest["Other"]["facts"] += " Independently amended consumer obligation."
        save_ecosystems(gen.config.ecosystem_config_path, latest)
        return await review(context, packet)
    gen.review_repair = mutate
    original_sources = {name: Path(entry["path"]).read_bytes() for name, entry in entries.items()}
    report = await gen.repair(name="Linked", dry_run=True)
    assert report["outcome"] == "stale_snapshot", report
    assert all(Path(entries[name]["path"]).read_bytes() == value for name, value in original_sources.items())
    assert receipt(gen) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize("change", ["facts", "role", "addition"])
async def test_descriptive_shared_promise_drift_blocks_ecosystem_repair(tmp_path, monkeypatch, dry_run, change):
    gen, spec, _, entries = setup(tmp_path, monkeypatch, source=broken_source())
    coding(gen, monkeypatch)
    descriptive = {"name": "SharedOffice", "description": "An independently promised recipient service.",
        "keywords": ["office"], "facts": "Only prepared local orders may receive results.",
        "environments": {"Recipient": "Preserve prepared local order behavior."}}
    if change != "addition":
        save_ecosystems(gen.config.ecosystem_config_path, {spec["name"]: spec, "SharedOffice": descriptive})
    review = gen.review_repair
    async def mutate(context, packet):
        latest = load_ecosystems(gen.config.ecosystem_config_path)
        if change == "addition":
            latest["SharedOffice"] = descriptive
        elif change == "facts":
            latest["SharedOffice"]["facts"] += " Newly promised order cancellation semantics."
        else:
            latest["SharedOffice"]["environments"]["Recipient"] = "Also owns order cancellation."
        save_ecosystems(gen.config.ecosystem_config_path, latest)
        return await review(context, packet)
    gen.review_repair = mutate
    before = {name: Path(entry["path"]).read_bytes() for name, entry in entries.items()}
    result = await gen.repair(name=spec["name"], dry_run=dry_run)
    assert result["outcome"] == "stale_snapshot" and not result["published"], result
    assert all(Path(entries[name]["path"]).read_bytes() == source for name, source in before.items())
    assert receipt(gen) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("regress", [False, True])
async def test_ecosystem_repair_replays_persisted_member_local_witness(tmp_path, monkeypatch, regress):
    from src.gen.env_gen.evolve import revision_metadata
    from src.gen.env_gen.validation import _witness, regression_opening
    from src.tools.tool_manager import ToolManager
    gen, _, base, entries = setup(tmp_path, monkeypatch, source=broken_source())
    local = {"scope": ["Recipient.receive"], "calls": [
        {"tool": "recipient_prepare", "arguments": {"record_id": "LOCAL-8"}},
        {"tool": "recipient_receive", "arguments": {"record_id": "LOCAL-8", "value": 8}},
        {"tool": "recipient_lookup", "arguments": {"business_id": "LOCAL-8"}}],
        "assertions": [{"target": "result", "call": 2, "path": ["record", "value"], "equals": 8}]}
    manager = ToolManager(str(base.environment_config_path), builtin_config_path="")
    try:
        assert _witness(manager, local, regression_opening(manager, local))["passed"]
    finally:
        manager.shutdown()
    admission = json.loads((base.judge_folder / "Recipient.json").read_text())
    history, _ = revision_metadata("Recipient", admission, None, action="repair", reason="Preserve local value-eight orders",
        before_sha256=None, after_sha256=entries["Recipient"]["code_sha256"], edit_id="prior-local",
        report="prior-local-repair.json", validation={"passed": True}, regression=local)
    (base.tool_folder.parent / "evolution/Recipient.json").write_text(json.dumps(history))
    coding(gen, monkeypatch)
    editor = EnvGen.for_evolution(base)
    revise = editor.revise
    async def candidate(**kwargs):
        result = await revise(**kwargs)
        source = result.source.replace(b'"value": value}', b'"value": 0 if value == 8 else value}') if regress else result.source
        return CandidateRevision(result.env_name, source, result.sketch,
            {"admitted": True, "code_sha256": sha256_bytes(source)})
    editor.revise = candidate
    before = all_bytes(tmp_path)
    result = await gen.repair(name="Linked")
    if regress:
        assert result["outcome"] == "candidate_rejected" and result["status"] == "failed", result
        assert all_bytes(tmp_path) == before and receipt(gen) is None
    else:
        assert result["outcome"] == "published", result
        assert result["member_regressions"]["members"]["Recipient"]["preservation_replays"] == 1


@pytest.mark.asyncio
async def test_deliberate_blocked_plan_preserves_reason_without_code_or_replanning(tmp_path, monkeypatch):
    gen, _, _, _ = setup(tmp_path, monkeypatch, source=broken_source())
    reason = "The genuine defect has no available public recovery witness."
    gen.plan_repair = AsyncMock(return_value={"action": "blocked", "reason": reason,
        "members": [], "regressions": []})
    monkeypatch.setattr(EnvGen, "for_evolution", lambda _: pytest.fail("Blocked plans cannot authorize Code"))
    before = all_bytes(tmp_path)
    result = await gen.repair(name="Linked")
    assert result["outcome"] == "refused" and result["reason"] == reason
    assert gen.plan_repair.await_count == 1 and all_bytes(tmp_path) == before


@pytest.mark.asyncio
@pytest.mark.parametrize("receipt_format", ["bound", "legacy", "refreshed"])
async def test_custom_root_recovery_obligation_survives_standalone_consumer_edits(tmp_path, monkeypatch, receipt_format):
    from dataclasses import replace
    from src.gen.env_gen.consumers import capture_consumers, validate_consumers
    from tests.test_envgen_consumers import _publish
    gen, spec, base, entries = setup(tmp_path, monkeypatch)
    gen.config.report_folder = tmp_path / "eco_reports"
    case = witness()
    case["id"] = "value_eight_recovery"
    case["calls"][0]["arguments"]["quantity"] = 4
    for assertion in case["assertions"][:2]:
        assertion["equals"] = 8
    suite = gen.config.report_folder / "ecosystem/Linked/prior/regression_suite.json"
    suite.parent.mkdir(parents=True)
    suite.write_text(json.dumps({"published": True, "ecosystem": "Linked", "cases": [case]}))
    repaired = await gen.repair(name=spec["name"])
    assert repaired["outcome"] == "published", repaired
    editing = replace(base, report_folder=tmp_path / "standalone_reports")
    if receipt_format == "legacy":
        latest = load_ecosystems(editing.ecosystem_config_path)
        latest["Linked"]["handoff_validation"].pop("artifact")
        save_ecosystems(editing.ecosystem_config_path, latest)
    elif receipt_format == "refreshed":
        snapshot = capture_consumers(editing, ["Recipient"])
        source = Path(entries["Recipient"]["path"]).read_bytes() + b"\n# Retain local order semantics.\n"
        replacement = {"Recipient": {"source": source,
            "sketch": json.loads((editing.sketch_folder / "Recipient.json").read_text()),
            "admission": {"admitted": True, "code_sha256": sha256_bytes(source)}}}
        checked = await validate_consumers(gen, snapshot, replacement, tmp_path / "safe-consumer")
        assert checked["passed"], checked
        assert _publish(editing, snapshot, checked, replacement) == ""
        editing = replace(editing, report_folder=tmp_path / "next_standalone_reports")
    snapshot = capture_consumers(editing, ["Recipient"])
    source = Path(entries["Recipient"]["path"]).read_bytes()
    candidate = source.replace(b'"value": value}', b'"value": 0 if value == 8 else value}')
    replacement = {"Recipient": {"source": candidate,
        "sketch": json.loads((editing.sketch_folder / "Recipient.json").read_text()),
        "admission": {"admitted": True, "code_sha256": sha256_bytes(candidate)}}}
    checked = await validate_consumers(gen, snapshot, replacement, tmp_path / "broken-consumer")
    assert not checked["passed"], checked
    assert checked["consumers"]["Linked"]["audit"]["status"] == "passed"
    assert checked["consumers"]["Linked"]["regressions"]["status"] == "defect"
    assert Path(entries["Recipient"]["path"]).read_bytes() == source


def rubric_recovery(gen, monkeypatch, *, incomplete=None):
    """The real two-level grader judges an unexercised local recovery defect."""
    from src.gen.rubrics import parse_grade
    import src.gen.eco_gen.grade as ecosystem_grade
    import src.gen.env_gen.grade as environment_grade
    ordinary = ecosystem_grade.judge

    async def judge(generator, level, packet):
        result = await ordinary(generator, level, packet)
        rows = deepcopy(result["rubrics"])
        source = packet["source"] if level == "environment" else packet["members"]["Recipient"]["source"]
        defective = "self.config.rows.get(business_id, None)" in source
        relevant = level == "ecosystem" or packet["name"] == "Recipient"
        for row in rows:
            if defective and relevant and row["id"] in ({"integrity"} if level == "environment" else {"workflow", "consistency"}):
                row.update(status="failed", findings=[{"message": f"{level}/{row['id']}: removal must release the held record for legitimate reacceptance",
                    "members": ["Recipient"], "scope": ["Recipient.remove"],
                    "evidence": ["Recipient.remove reads the held record without deleting it"]}])
            if incomplete == level and relevant and row["id"] == ("usability" if level == "environment" else "handoffs"):
                row.update(status="unassessed", reason="Provider evidence is unresolved", findings=[])
        return parse_grade({"rubrics": rows}, level, packet["members"])

    monkeypatch.setattr(ecosystem_grade, "judge", judge)
    monkeypatch.setattr(environment_grade, "judge", judge)
    planned, revised, reviewed = [], [], []

    async def planning(context, packet):
        gen.context_manager.remember_prompt_contract(context.id, "EcosystemRepairPlanAgent", json.dumps(packet))
        planned.append(packet)
        case = witness()
        case["id"] = "remove_then_reaccept"
        case["finding_ids"] = [f["id"] for f in packet["findings"] if f["status"] == "failed"]
        case["calls"].extend([
            {"tool": "recipient_remove", "arguments": {"business_id": {"$result": 0, "path": ["record_id"]}}},
            {"tool": "recipient_lookup", "arguments": {"business_id": {"$result": 0, "path": ["record_id"]}}},
            {"tool": "recipient_receive", "arguments": {"record_id": {"$result": 0, "path": ["record_id"]},
                                                             "value": {"$result": 0, "path": ["value"]}}},
            {"tool": "recipient_lookup", "arguments": {"business_id": {"$result": 0, "path": ["record_id"]}}},
        ])
        case["assertions"][-1]["preserve"] = True
        case["assertions"].extend([
            {"target": "result", "call": 6, "path": ["record"], "equals": None},
            {"target": "result", "call": 7, "path": ["received"], "equals": "R1"},
            {"target": "result", "call": 8, "path": ["record", "value"], "equals": 6},
        ])
        return {"action": "repair", "reason": "Release removed records so the existing order can receive them again",
            "members": [{"name": "Recipient", "scope": ["Recipient.remove"],
                         "instruction": "Delete only the requested held record; retain the local order and all unrelated records",
                         "schema_delta": [], "opening_delta": []}], "contract_delta": [], "regressions": [case]}

    async def revise(**kwargs):
        revised.append(kwargs)
        source = kwargs["source"].replace(b"self.config.rows.get(business_id, None)", b"self.config.rows.pop(business_id, None)")
        return CandidateRevision("Recipient", source, kwargs["sketch"], {"admitted": True, "code_sha256": sha256_bytes(source)})

    async def review(_context, packet):
        reviewed.append(packet)
        return approved_review(packet, "Every original rubric obligation is corrected with unchanged native authority and preservation controls")

    gen.plan_repair, gen.review_repair = planning, review
    monkeypatch.setattr(EnvGen, "for_evolution", lambda _: SimpleNamespace(revise=revise))
    return planned, revised, reviewed


@pytest.mark.asyncio
@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize("missing", [False, True])
async def test_native_pass_cannot_skip_local_and_ecosystem_rubric_repairs(tmp_path, monkeypatch, dry_run, missing):
    source = NATIVE_SOURCE.replace("self.config.rows.pop(business_id, None)", "self.config.rows.get(business_id, None)")
    gen, _, base, entries = setup(tmp_path, monkeypatch, source=source)
    planned, revised, reviewed = rubric_recovery(gen, monkeypatch)
    built = []
    if missing:
        original = Path(entries["Recipient"]["path"]).read_bytes()
        registry = json.loads(base.environment_config_path.read_text())
        registry.pop("Recipient")
        base.environment_config_path.write_text(json.dumps(registry))
        Path(entries["Recipient"]["path"]).unlink()
        (base.judge_folder / "Recipient.json").unlink()

        class Builder:
            def __init__(self, config):
                self.config = config
            async def gen(self, **kwargs):
                built.append(self.config)
                assert "Recipient" not in json.loads(base.environment_config_path.read_text())
                path = self.config.tool_folder / "Recipient.py"
                path.write_bytes(original)
                registry = json.loads(self.config.environment_config_path.read_text())
                registry["Recipient"] = {"path": str(path), "code_sha256": sha256_bytes(original)}
                self.config.environment_config_path.write_text(json.dumps(registry))
                (self.config.sketch_folder / "Recipient.json").write_text(json.dumps({"name": "Recipient", "description": "Receives and releases native results"}))
                (self.config.judge_folder / "Recipient.json").write_text(json.dumps({"registered": True, "code_sha256": sha256_bytes(original)}))
                return "Recipient"
        monkeypatch.setattr("src.gen.eco_gen.EnvGen", Builder)
    before = all_bytes(tmp_path)
    result = await gen.repair(name="Linked", dry_run=dry_run)
    assert result["status"] == "passed" and result["changed_members"] == ["Recipient"], result
    assert bool(built) == missing
    assert len(planned) == len(revised) == len(reviewed) == 1
    diagnosis = planned[0]["grade"]
    obligations = [f for f in diagnosis["findings"] if f["status"] == "failed"]
    assert len(obligations) == 3
    assert {(f["level"], f["rubric"]) for f in obligations} == {
        ("environment", "integrity"), ("ecosystem", "workflow"), ("ecosystem", "consistency")}
    assert set(diagnosis) == {"status", "rubrics", "findings"}
    assert planned[0]["joint_evidence"]["artifact"] == result["baseline_native"]
    assert set(reviewed[0]["baseline_diagnosis"]) == {"status", "rubrics", "findings"}
    assert revised[0]["accepted_findings"] == []
    feedback = json.loads(revised[0]["feedback"].split("Fixed repair plan and public witnesses:\n", 1)[1])
    assert feedback["findings"] == diagnosis["findings"]
    assert feedback["required_behavior"] == [f["message"] for f in obligations]
    assert {f["id"] for f in obligations} == set(reviewed[0]["regressions"][0]["finding_ids"])
    assert reviewed[0]["baseline_diagnosis"]["findings"] == diagnosis["findings"]
    assert [level for level, _ in gen.rubric_calls] == ["environment", "environment", "ecosystem"]
    if dry_run:
        assert all_bytes(tmp_path) == before and not result["published"]
    else:
        registry = json.loads(base.environment_config_path.read_text())
        assert b"self.config.rows.pop(business_id, None)" in Path(registry["Recipient"]["path"]).read_bytes()
        assert receipt(gen)["source_hashes"]["Recipient"] == registry["Recipient"]["code_sha256"]


@pytest.mark.asyncio
@pytest.mark.parametrize("incomplete", ["environment", "ecosystem"])
async def test_unassessed_rubric_does_not_block_concrete_failed_findings(tmp_path, monkeypatch, incomplete):
    source = NATIVE_SOURCE.replace("self.config.rows.pop(business_id, None)", "self.config.rows.get(business_id, None)")
    gen, _, _, _ = setup(tmp_path, monkeypatch, source=source)
    planned, revised, reviewed = rubric_recovery(gen, monkeypatch, incomplete=incomplete)
    result = await gen.repair(name="Linked")
    assert result["outcome"] == "published", result
    assert len(planned) == len(revised) == len(reviewed) == 1
    assert all(f["status"] != "incomplete" for f in planned[0]["findings"])
    assert len([f for f in planned[0]["findings"] if f["status"] == "failed"]) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("incomplete", ["environment", "ecosystem"])
async def test_unassessed_grade_without_failed_findings_stays_evidence_incomplete(tmp_path, monkeypatch, incomplete):
    gen, _, _, _ = setup(tmp_path, monkeypatch, source=NATIVE_SOURCE)
    planned, revised, reviewed = rubric_recovery(gen, monkeypatch, incomplete=incomplete)
    before = all_bytes(tmp_path)
    result = await gen.repair(name="Linked")
    assert result["outcome"] == "evidence_incomplete", result
    assert not planned and not revised and not reviewed and all_bytes(tmp_path) == before
    assert receipt(gen) is None


@pytest.mark.asyncio
async def test_member_revision_accepts_baseline_check_findings(tmp_path, monkeypatch):
    import src.gen.eco_gen.repair as ecosystem_repair
    source = NATIVE_SOURCE.replace("self.config.rows.pop(business_id, None)", "self.config.rows.get(business_id, None)")
    gen, _, _, _ = setup(tmp_path, monkeypatch, source=source)
    planned, revised, reviewed = rubric_recovery(gen, monkeypatch)
    monkeypatch.setattr(ecosystem_repair, "run_checks", lambda *_: ["pre-existing finding"])
    result = await gen.repair(name="Linked", dry_run=True)
    assert result["outcome"] == "dry_run", result
    assert revised[0]["accepted_findings"] == ["pre-existing finding"]


@pytest.mark.asyncio
@pytest.mark.parametrize("omission", ["witness", "review", "unassessed", "unchanged"])
async def test_every_failed_rubric_requires_correction_and_independent_resolution(tmp_path, monkeypatch, omission):
    source = NATIVE_SOURCE.replace("self.config.rows.pop(business_id, None)", "self.config.rows.get(business_id, None)")
    gen, _, _, _ = setup(tmp_path, monkeypatch, source=source)
    planned, revised, reviewed = rubric_recovery(gen, monkeypatch)
    if omission in {"witness", "unchanged"}:
        ordinary = gen.plan_repair
        async def omit(context, packet):
            plan = await ordinary(context, packet)
            if omission == "witness":
                plan["regressions"][0]["finding_ids"].pop()
            else:
                plan.update(action="evidence", members=[])
            return plan
        gen.plan_repair = omit
    else:
        ordinary = gen.review_repair
        async def omit(context, packet):
            result = await ordinary(context, packet)
            if omission == "review":
                result["findings"].pop()
            else:
                result["findings"][-1]["status"] = "incomplete"
            return result
        gen.review_repair = omit
    before = all_bytes(tmp_path)
    result = await gen.repair(name="Linked")
    assert result["outcome"] == "refused" and not result["published"], result
    assert bool(revised) == (omission in {"review", "unassessed"})
    assert all_bytes(tmp_path) == before and receipt(gen) is None


@pytest.mark.asyncio
async def test_extra_passed_review_row_does_not_block_resolved_obligations(tmp_path, monkeypatch):
    source = NATIVE_SOURCE.replace("self.config.rows.pop(business_id, None)", "self.config.rows.get(business_id, None)")
    gen, _, _, _ = setup(tmp_path, monkeypatch, source=source)
    planned, revised, reviewed = rubric_recovery(gen, monkeypatch)
    ordinary = gen.review_repair

    async def extra(context, packet):
        result = await ordinary(context, packet)
        result["findings"].append({"id": "workflow", "status": "passed", "reason": "The workflow rubric is resolved."})
        return result

    gen.review_repair = extra
    result = await gen.repair(name="Linked", dry_run=True)
    assert result["outcome"] == "dry_run", result



@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["source", "research", "contract"])
async def test_frozen_grade_cannot_authorize_edits_after_live_diagnostic_drift(tmp_path, monkeypatch, change):
    source = NATIVE_SOURCE.replace("self.config.rows.pop(business_id, None)", "self.config.rows.get(business_id, None)")
    gen, spec, base, entries = setup(tmp_path, monkeypatch, source=source)
    planned, revised, reviewed = rubric_recovery(gen, monkeypatch)
    import src.gen.eco_gen.grade as ecosystem_grade
    ordinary = ecosystem_grade.judge
    async def mutate(generator, level, packet):
        result = await ordinary(generator, level, packet)
        if level == "ecosystem":
            if change == "source":
                Path(entries["Recipient"]["path"]).write_text("# concurrent source")
            elif change == "research":
                (base.research_folder / "Recipient.md").write_text("Concurrent researched policy")
            else:
                changed = deepcopy(spec)
                changed["facts"] += " Concurrent shared promise."
                save_ecosystems(gen.config.ecosystem_config_path, {"Linked": changed})
        return result
    monkeypatch.setattr(ecosystem_grade, "judge", mutate)
    result = await gen.repair(name="Linked")
    assert result["outcome"] == "stale_snapshot", result
    assert not planned and not revised and not reviewed and receipt(gen) is None


@pytest.mark.asyncio
async def test_saved_rubric_failures_survive_a_later_passing_grade(tmp_path, monkeypatch):
    import src.gen.eco_gen.grade as eco_grade
    import src.gen.env_gen.grade as env_grade

    source = NATIVE_SOURCE.replace("self.config.rows.pop(business_id, None)", "self.config.rows.get(business_id, None)")
    gen, _, _, _ = setup(tmp_path, monkeypatch, source=source)
    ordinary = eco_grade.judge
    planned, revised, _ = rubric_recovery(gen, monkeypatch)
    failed = await gen.grade(name="Linked")
    assert failed["status"] == "failed"
    monkeypatch.setattr(eco_grade, "judge", ordinary)
    monkeypatch.setattr(env_grade, "judge", ordinary)
    assert (await gen.grade(name="Linked"))["status"] == "passed"
    report = await gen.repair(name="Linked")
    assert report["status"] == "passed" and report["changed_members"] == ["Recipient"], report
    assert planned and revised
    diagnosis = json.loads(Path(report["baseline_diagnosis"]).read_text())
    assert {f["message"] for f in failed["findings"]} <= {f["message"] for f in diagnosis["findings"]}
