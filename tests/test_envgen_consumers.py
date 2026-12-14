"""Source revisions retain native certification only for exact, guarded private evidence."""
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
from types import MethodType

import pytest

from src.gen.eco_gen import EcoGen
from src.gen.eco_gen.registry import handoff_fingerprint, load_ecosystems, save_ecosystems, usable_ecosystems, validate_ecosystem
from src.gen.env_gen import CandidateRevision, EnvGenConfig
from src.gen.env_gen.consumers import capture_consumers, merge_consumer_receipts, validate_consumers
from src.gen.env_gen.evolve import EvolutionDecision
from src.gen.env_gen.library import commit, json_bytes, pending_receipt, sha256_bytes
import src.gen.env_gen.library as library
from tests.test_ecosystem_development import _joint_batches, _joint_generator
from tests.test_envgen_evolve import _bare

from tests.test_envgen_evolve import SOURCE, FIXED, fixture, _generator
from tests.test_envgen_grade import offline

async def _setup(tmp_path, monkeypatch, *, regressions=False):
    gen, spec, old, _, seen, _, entries = _joint_generator(tmp_path, monkeypatch, _joint_batches())
    config = EnvGenConfig(environment_config_path=old.environment_config_path,
        ecosystem_config_path=gen.config.ecosystem_config_path, tool_folder=tmp_path / "tools",
        sketch_folder=gen.config.sketch_folder, judge_folder=old.judge_folder,
        research_folder=tmp_path / "research", temp_folder=tmp_path / "temp",
        rejected_folder=tmp_path / "rejected", log_folder=tmp_path / "logs/environments",
        max_interaction_steps=old.max_interaction_steps)
    spec = validate_ecosystem(spec)
    for name, entry in entries.items():
        source_path = config.tool_folder / f"{name}.py"
        source_path.write_bytes(Path(entry["path"]).read_bytes())
        entry["path"] = str(source_path)
    config.environment_config_path.write_bytes(json_bytes(entries))
    for name in entries:
        (config.sketch_folder / f"{name}.json").write_text(json.dumps({"name": name, "tools": []}))
    native = EcoGen.audit_handoffs

    async def independent(self, *args, **kwargs):
        seen.clear()
        return await native(self, *args, **kwargs)

    gen.audit_handoffs = MethodType(independent, gen)
    monkeypatch.setattr(EcoGen, "audit_handoffs", independent)
    audit = await gen._operation(gen.audit_handoffs, spec, config,
        report_path=tmp_path / "reports/ecosystem/Linked/baseline/handoff.json")
    assert audit["status"] == "passed", audit
    spec["handoff_validation"] = {"passed": True, "contract_hash": handoff_fingerprint(spec),
                                  "source_hashes": audit["source_hashes"]}
    save_ecosystems(config.ecosystem_config_path, {"Linked": spec})
    if regressions:
        path = tmp_path / "reports/ecosystem/Linked/baseline/regression_suite.json"
        path.write_text(json.dumps({"published": True, "cases": [{"id": "calculated_wire", "calls": [
            {"tool": "producer_emit", "arguments": {"quantity": 3}}], "assertions": [
            {"target": "result", "call": 0, "path": ["value"], "equals": 6}]}]}))
    return gen, config, entries, seen


def _replacement(config, entries, *, harmful=False, divergent=False):
    name = "Recipient" if not divergent else "Producer"
    before = Path(entries[name]["path"]).read_bytes()
    if harmful:
        source = before.replace(b'return {"error": {"code": "DUPLICATE"}}', b'return {"duplicate": True}')
    elif divergent:
        source = before.replace(b'quantity * 2', b'quantity * 3')
    else:
        source = before + b"\n# Clarify the existing native workflow.\n"
    assert source != before
    return {name: {"source": source,
        "sketch": json.loads((config.sketch_folder / f"{name}.json").read_text()),
        "admission": {"admitted": True, "code_sha256": sha256_bytes(source)}}}


def _publish(config, snapshot, result, replacements, *, files=None):
    files = files or {}
    for name, replacement in replacements.items():
        files.update({Path(snapshot.entries[name]["path"]): replacement["source"],
            config.sketch_folder / f"{name}.json": json_bytes(replacement["sketch"]),
            config.judge_folder / f"{name}.json": json_bytes(replacement["admission"]),
            config.tool_folder.parent / "evolution" / f"{name}.json": json_bytes({"source_hash": sha256_bytes(replacement["source"])})})
    return commit(config.tool_folder, config.environment_config_path, files,
        lambda registry: {**registry, **{name: {**registry[name], "code_sha256": sha256_bytes(value["source"])}
                                       for name, value in replacements.items()}},
        guard=lambda _: merge_consumer_receipts(config, snapshot, result, files),
        ecosystem_config_path=config.ecosystem_config_path)


@pytest.mark.asyncio
async def test_safe_change_replays_without_model_requests_and_retains_certification(tmp_path, monkeypatch):
    gen, config, entries, seen = await _setup(tmp_path, monkeypatch, regressions=True)
    snapshot = capture_consumers(config, ["Recipient"])
    replacements = _replacement(config, entries)
    result = await validate_consumers(gen, snapshot, replacements, tmp_path / "consumer-check")
    assert result["passed"], result
    assert result["consumers"]["Linked"]["audit"]["evidence_replayed"] is True
    assert seen == []
    assert result["consumers"]["Linked"]["regressions"]["regressions"][0]["passed"]
    assert _publish(config, snapshot, result, replacements) == ""
    registry = json.loads(config.environment_config_path.read_text())
    hashes = {name: entry["code_sha256"] for name, entry in registry.items()}
    assert "Linked" in usable_ecosystems(load_ecosystems(config.ecosystem_config_path), list(registry), 16, hashes)
    assert load_ecosystems(config.ecosystem_config_path)["Linked"]["handoff_validation"]["source_hashes"] == hashes
    assert Path(entries["Recipient"]["path"]).read_bytes() == replacements["Recipient"]["source"]


@pytest.mark.asyncio
async def test_harmful_change_withholds_live_source_and_receipt(tmp_path, monkeypatch):
    gen, config, entries, _ = await _setup(tmp_path, monkeypatch)
    before = {path: path.read_bytes() for path in [config.environment_config_path, config.ecosystem_config_path,
                                                 Path(entries["Recipient"]["path"])]}
    snapshot = capture_consumers(config, ["Recipient"])
    replacements = _replacement(config, entries, harmful=True)
    result = await validate_consumers(gen, snapshot, replacements, tmp_path / "consumer-check")
    assert not result["passed"] and "Verified consumer Linked" in result["reason"]
    assert _publish(config, snapshot, result, replacements)
    assert all(path.read_bytes() == content for path, content in before.items())
    assert (tmp_path / "consumer-check/candidate/tools/Recipient.py").read_bytes() == replacements["Recipient"]["source"]
    assert (tmp_path / "consumer-check/validation.json").is_file()


@pytest.mark.asyncio
async def test_legitimate_replay_divergence_needs_fresh_complete_native_audit(tmp_path, monkeypatch):
    gen, config, entries, seen = await _setup(tmp_path, monkeypatch)
    snapshot = capture_consumers(config, ["Producer"])
    replacements = _replacement(config, entries, divergent=True)
    result = await validate_consumers(gen, snapshot, replacements, tmp_path / "consumer-check")
    assert result["passed"], result
    row = result["consumers"]["Linked"]
    assert row["replay"]["status"] == "replay_drift"
    assert row["audit"]["status"] == "passed" and seen
    assert not row["audit"].get("evidence_replayed")


@pytest.mark.asyncio
async def test_published_recovery_case_blocks_otherwise_native_safe_divergence(tmp_path, monkeypatch):
    gen, config, entries, _ = await _setup(tmp_path, monkeypatch, regressions=True)
    snapshot = capture_consumers(config, ["Producer"])
    replacements = _replacement(config, entries, divergent=True)
    result = await validate_consumers(gen, snapshot, replacements, tmp_path / "consumer-check")
    assert not result["passed"]
    assert "published recovery regressions" in result["reason"]
    assert result["consumers"]["Linked"]["audit"]["status"] == "passed"
    assert not result["consumers"]["Linked"]["regressions"]["regressions"][0]["passed"]


@pytest.mark.asyncio
async def test_shared_member_must_preserve_consumers_design_cases(tmp_path, monkeypatch):
    from tests.test_ecosystem_handoffs import quantity_case
    gen, config, entries, _ = await _setup(tmp_path, monkeypatch)
    gen._env_base = config
    spec = load_ecosystems(config.ecosystem_config_path)["Linked"]
    spec.pop("handoff_validation")
    spec["acceptance_cases"] = [quantity_case(6)]
    save_ecosystems(config.ecosystem_config_path, {"Linked": spec})
    folder = tmp_path / "certify"
    folder.mkdir()
    audit = await gen._recover_handoffs(spec, config, folder)
    assert audit["status"] == "passed"
    snapshot = capture_consumers(config, ["Producer"])
    assert not snapshot.regressions["Linked"]
    result = await validate_consumers(gen, snapshot, _replacement(config, entries, divergent=True),
                                      tmp_path / "case-check")
    assert not result["passed"]
    assert result["consumers"]["Linked"]["regressions"]["regressions"][0]["observed"] == [9]


@pytest.mark.asyncio
@pytest.mark.parametrize("descriptive", [False, True])
async def test_unbound_or_descriptive_source_change_performs_no_ecosystem_audit(tmp_path, monkeypatch, descriptive):
    gen, config, entries, seen = await _setup(tmp_path, monkeypatch)
    scopes = {"Descriptive": {"name": "Descriptive", "description": "Recipient obligations",
                             "keywords": ["recipient"], "environments": {"Recipient": "Independent recipient"},
                             "facts": "Only prepared local orders may receive results"}} if descriptive else {}
    save_ecosystems(config.ecosystem_config_path, scopes)
    snapshot = capture_consumers(config, ["Recipient"])
    replacements = _replacement(config, entries)
    seen.clear()

    async def forbidden(*args, **kwargs):
        pytest.fail("An unbound member must not incur a native audit")

    gen.audit_handoffs = forbidden
    result = await validate_consumers(gen, snapshot, replacements, tmp_path / "consumer-check")
    assert result["passed"] and result["consumers"] == {} and seen == []
    assert _publish(config, snapshot, result, replacements) == ""


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["peer_source", "peer_metadata", "receipt", "brief", "new_verified", "new_regression", "candidate"])
async def test_stale_peer_receipt_contract_or_new_consumer_refuses_publication(tmp_path, monkeypatch, change):
    gen, config, entries, _ = await _setup(tmp_path, monkeypatch)
    snapshot = capture_consumers(config, ["Recipient"])
    replacements = _replacement(config, entries)
    result = await validate_consumers(gen, snapshot, replacements, tmp_path / "consumer-check")
    assert result["passed"], result
    if change == "peer_source":
        Path(entries["Producer"]["path"]).write_bytes(Path(entries["Producer"]["path"]).read_bytes() + b"\n# concurrent\n")
    elif change == "peer_metadata":
        (config.judge_folder / "Producer.json").write_text('{"changed": true}')
    elif change == "new_regression":
        path = tmp_path / "reports/ecosystem/Linked/new/regression_suite.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"published": True, "cases": [{"id": "new_case", "calls": [
            {"tool": "producer_note", "arguments": {}}], "assertions": [
            {"target": "result", "call": 0, "path": [], "equals": "Source operator ready"}]}]}))
    elif change == "candidate":
        (tmp_path / "consumer-check/candidate/tools/Recipient.py").write_text("changed private candidate")
    else:
        scopes = load_ecosystems(config.ecosystem_config_path)
        if change == "receipt":
            scopes["Linked"]["handoff_validation"]["passed"] = False
        elif change == "brief":
            scopes["Linked"]["facts"] += " Changed business scope."
        else:
            scopes["Sibling"] = {**deepcopy(scopes["Linked"]), "name": "Sibling"}
        save_ecosystems(config.ecosystem_config_path, scopes)
    original = Path(entries["Recipient"]["path"]).read_bytes()
    assert "stale_snapshot" in _publish(config, snapshot, result, replacements)
    assert Path(entries["Recipient"]["path"]).read_bytes() == original
    assert not pending_receipt(config.tool_folder).exists()


@pytest.mark.asyncio
async def test_new_unrelated_scope_is_preserved_without_readiness(tmp_path, monkeypatch):
    gen, config, entries, _ = await _setup(tmp_path, monkeypatch)
    snapshot = capture_consumers(config, ["Recipient"])
    replacements = _replacement(config, entries)
    result = await validate_consumers(gen, snapshot, replacements, tmp_path / "consumer-check")
    scopes = load_ecosystems(config.ecosystem_config_path)
    scopes["Sibling"] = {"name": "Sibling", "description": "Independent business workflow",
                         "keywords": ["independent"], "environments": {"Other": "Independent operator"}}
    save_ecosystems(config.ecosystem_config_path, scopes)
    assert _publish(config, snapshot, result, replacements) == ""
    current = load_ecosystems(config.ecosystem_config_path)
    assert "Sibling" in current and "handoff_validation" not in current["Sibling"]


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["receipt", "report"])
async def test_failed_group_commit_restores_sources_metadata_history_and_native_receipts(tmp_path, monkeypatch, failure):
    gen, config, entries, _ = await _setup(tmp_path, monkeypatch)
    snapshot = capture_consumers(config, ["Recipient"])
    replacements = _replacement(config, entries)
    result = await validate_consumers(gen, snapshot, replacements, tmp_path / "consumer-check")
    original = {path: path.read_bytes() for path in [config.environment_config_path, config.ecosystem_config_path,
        Path(entries["Recipient"]["path"]), config.sketch_folder / "Recipient.json", config.judge_folder / "Recipient.json"]}
    atomic = library.atomic_bytes
    injected = False

    def fail(path, content):
        nonlocal injected
        if not injected and (Path(path) == config.ecosystem_config_path if failure == "receipt" else Path(path).name == "consumer.json"):
            injected = True
            raise OSError("injected consumer group failure")
        atomic(path, content)

    monkeypatch.setattr(library, "atomic_bytes", fail)
    with pytest.raises(OSError, match="injected consumer group failure"):
        _publish(config, snapshot, result, replacements)
    assert injected and all(path.read_bytes() == content for path, content in original.items())
    assert not (config.tool_folder.parent / "evolution/Recipient.json").exists()
    assert not pending_receipt(config.tool_folder).exists()
    assert not list((tmp_path / "reports/ecosystem/Linked").glob("*/consumer.json"))


@pytest.mark.asyncio
async def test_missing_verified_peer_blocks_even_before_private_audit(tmp_path, monkeypatch):
    gen, config, entries, _ = await _setup(tmp_path, monkeypatch)
    Path(entries["Producer"]["path"]).unlink()
    snapshot = capture_consumers(config, ["Recipient"])
    result = await validate_consumers(gen, snapshot, _replacement(config, entries), tmp_path / "consumer-check")
    assert not result["passed"] and "registered hash" in result["reason"]


@pytest.mark.asyncio
@pytest.mark.parametrize("harmful, dry_run", [(False, False), (False, True), (True, False), (True, True)])
async def test_ordinary_evolution_checks_verified_consumers_before_publication(tmp_path, monkeypatch, harmful, dry_run):
    native, config, entries, _ = await _setup(tmp_path, monkeypatch, regressions=True)
    name = "Producer" if harmful else "Recipient"
    before = Path(entries[name]["path"]).read_bytes()
    source = (before.replace(b"quantity * 2", b"quantity * 3") if harmful else
              before.replace(b"Receive a result against a prepared local order.",
                             b"Receive the exact producer result against an existing prepared local order."))
    folder = tmp_path / "task/batch"
    (folder / "envs").mkdir(parents=True)
    (folder / "envs" / f"{name}.py").write_bytes(before)
    (folder / "run.json").write_text(json.dumps({"environment_bindings": {
        name: {"path": f"envs/{name}.py", "source_path": entries[name]["path"]}}}))
    (folder / "status.json").write_text('{"outcome": "failed"}')
    gen = _bare(replace(config, evolve_review=False, max_evolve_actions=1, max_evolve_repairs=0,
                        evolve_mode="dry_run" if dry_run else "publish"))
    gen.template, gen._request_gate = native.template, native._request_gate
    gen.log, gen.agent_model_settings = native.log, native.agent_model_settings
    gen._load_model = lambda *args, **kwargs: "offline-ecosystem-model"
    sketch = json.loads((config.sketch_folder / f"{name}.json").read_text())
    candidate = CandidateRevision(name, source, sketch, {"admitted": True, "code_sha256": sha256_bytes(source)})
    decision = EvolutionDecision("repair" if harmful else "clarify", name, "Correct the local workflow", regression=(
        {"scope": ["Producer.emit"], "initial_state": {},
         "calls": [{"tool": "producer_emit", "arguments": {"quantity": 3}}],
         "assertions": [{"target": "result", "call": 0, "path": ["value"], "equals": 9}]}
        if harmful else None))

    async def revise(**kwargs):
        assert kwargs["source"] == before
        assert Path(entries[name]["path"]).read_bytes() == before
        return candidate

    async def critique(*args, **kwargs):
        return [decision]

    async def no_review(*args, **kwargs):
        pytest.fail("Ordinary evolution must preserve configured evolve_review=False")

    gen.revise, gen._critique, gen._review = revise, critique, no_review
    registry_before = config.ecosystem_config_path.read_bytes()
    result = await gen.evolve(folder)
    assert result.outcome == ("rejected" if harmful else "would_publish" if dry_run else "published"), result
    if harmful:
        assert "published recovery regressions" in result.reason
    if harmful or dry_run:
        assert Path(entries[name]["path"]).read_bytes() == before
        assert config.ecosystem_config_path.read_bytes() == registry_before
    else:
        assert Path(entries[name]["path"]).read_bytes() == source
        receipt = load_ecosystems(config.ecosystem_config_path)["Linked"]["handoff_validation"]
        assert receipt["source_hashes"][name] == sha256_bytes(source)


@pytest.mark.asyncio
async def test_new_verified_consumer_refuses_an_initially_unbound_revision(tmp_path, monkeypatch):
    gen, config, entries, _ = await _setup(tmp_path, monkeypatch)
    certified = load_ecosystems(config.ecosystem_config_path)
    save_ecosystems(config.ecosystem_config_path, {})
    snapshot = capture_consumers(config, ["Recipient"])
    replacements = _replacement(config, entries)
    result = await validate_consumers(gen, snapshot, replacements, tmp_path / "consumer-check")
    assert result["passed"] and not result["consumers"]
    save_ecosystems(config.ecosystem_config_path, certified)
    assert "stale_snapshot" in _publish(config, snapshot, result, replacements)
    assert Path(entries["Recipient"]["path"]).read_bytes() != replacements["Recipient"]["source"]


@pytest.mark.asyncio
@pytest.mark.parametrize("dry_run", [False, True])
async def test_peer_changed_during_independent_review_blocks_publish_and_dry_run(tmp_path, monkeypatch, dry_run):
    native, config, entries, _ = await _setup(tmp_path, monkeypatch)
    before = Path(entries["Recipient"]["path"]).read_bytes()
    source = before.replace(b"Receive a result against a prepared local order.",
                            b"Receive the exact source result against a prepared local order.")
    folder = tmp_path / "task/batch"
    (folder / "envs").mkdir(parents=True)
    (folder / "envs/Recipient.py").write_bytes(before)
    (folder / "run.json").write_text(json.dumps({"environment_bindings": {
        "Recipient": {"path": "envs/Recipient.py", "source_path": entries["Recipient"]["path"]}}}))
    gen = _bare(replace(config, evolve_review=True, evolve_mode="dry_run" if dry_run else "publish"))
    gen.template = native.template
    candidate = CandidateRevision("Recipient", source,
        json.loads((config.sketch_folder / "Recipient.json").read_text()), {"admitted": True})

    async def revise(**kwargs):
        return candidate

    async def review(*args, **kwargs):
        (config.judge_folder / "Producer.json").write_text('{"concurrent": "metadata edit"}')
        return {"verdict": "approve", "findings": [], "reason": "Candidate reviewed"}

    gen.revise, gen._review = revise, review
    environments, current, baselines = gen._shared_environments(folder)
    receipt_before = config.ecosystem_config_path.read_bytes()
    result = await gen._revise_and_validate(folder, folder / "reports/revision", EvolutionDecision(
        "clarify", "Recipient", "Clarify existing receipt documentation"), environments, current, baselines)
    assert result.outcome == "rejected" and "stale_snapshot" in result.reason, result
    assert Path(entries["Recipient"]["path"]).read_bytes() == before
    assert config.ecosystem_config_path.read_bytes() == receipt_before


@pytest.mark.asyncio
async def test_publication_cannot_append_another_unvalidated_peer_edit(tmp_path, monkeypatch):
    gen, config, entries, _ = await _setup(tmp_path, monkeypatch)
    snapshot = capture_consumers(config, ["Recipient"])
    replacements = _replacement(config, entries)
    result = await validate_consumers(gen, snapshot, replacements, tmp_path / "consumer-check")
    extra = {Path(entries["Producer"]["path"]): Path(entries["Producer"]["path"]).read_bytes() + b"\n# extra edit\n"}
    assert "every published member change" in _publish(config, snapshot, result, replacements, files=extra)


@pytest.mark.asyncio
async def test_invalid_candidate_admission_hash_blocks_without_native_audit(tmp_path, monkeypatch):
    gen, config, entries, seen = await _setup(tmp_path, monkeypatch)
    snapshot = capture_consumers(config, ["Recipient"])
    replacements = _replacement(config, entries)
    replacements["Recipient"]["admission"]["code_sha256"] = "0" * 64
    seen.clear()
    result = await validate_consumers(gen, snapshot, replacements, tmp_path / "consumer-check")
    assert not result["passed"] and "source hash" in result["reason"] and seen == []
    assert _publish(config, snapshot, result, replacements)
    assert Path(entries["Recipient"]["path"]).read_bytes() != replacements["Recipient"]["source"]


@pytest.mark.asyncio
@pytest.mark.parametrize("member", ["Recipient", "Producer", "RecipientSketch", "EnvironmentRegistry"])
async def test_identical_target_rebinding_cannot_redirect_publication(tmp_path, monkeypatch, member):
    gen, config, entries, _ = await _setup(tmp_path, monkeypatch)
    snapshot = capture_consumers(config, ["Recipient"])
    replacements = _replacement(config, entries)
    result = await validate_consumers(gen, snapshot, replacements, tmp_path / "consumer-check")
    assert result["passed"], result
    source = (config.environment_config_path if member == "EnvironmentRegistry" else
              config.sketch_folder / "Recipient.json" if member == "RecipientSketch" else Path(entries[member]["path"]))
    original = source.read_bytes()
    frozen = tmp_path / "tasks/frozen" / source.name
    frozen.parent.mkdir(parents=True)
    frozen.write_bytes(original)
    source.unlink()
    source.symlink_to(frozen)
    receipt = config.ecosystem_config_path.read_bytes()

    assert _publish(config, snapshot, result, replacements)
    assert frozen.read_bytes() == original
    assert config.ecosystem_config_path.read_bytes() == receipt
    assert not pending_receipt(config.tool_folder).exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["add", "change", "remove"])
async def test_descriptive_contract_drift_blocks_an_audit_free_revision(tmp_path, monkeypatch, change):
    gen, config, entries, _ = await _setup(tmp_path, monkeypatch)
    spec = {"name": "Descriptive", "description": "Recipient obligations", "keywords": ["recipient"],
            "environments": {"Recipient": "Independent recipient"}, "facts": "Only prepared orders may receive"}
    save_ecosystems(config.ecosystem_config_path, {} if change == "add" else {"Descriptive": spec})
    snapshot = capture_consumers(config, ["Recipient"])
    replacements = _replacement(config, entries)
    result = await validate_consumers(gen, snapshot, replacements, tmp_path / "consumer-check")
    assert result["passed"] and not result["consumers"]
    spec["facts"] = "Only authorized prepared orders may receive"
    save_ecosystems(config.ecosystem_config_path, {} if change == "remove" else {"Descriptive": spec})
    before = Path(entries["Recipient"]["path"]).read_bytes()
    assert _publish(config, snapshot, result, replacements)
    assert Path(entries["Recipient"]["path"]).read_bytes() == before
    assert not pending_receipt(config.tool_folder).exists()


@pytest.mark.asyncio
async def test_independently_audited_target_keeps_its_shared_contract_frozen(tmp_path, monkeypatch):
    gen, config, entries, _ = await _setup(tmp_path, monkeypatch)
    snapshot = capture_consumers(config, entries, exclude=("Linked",))
    replacements = _replacement(config, entries)
    result = await validate_consumers(gen, snapshot, replacements, tmp_path / "consumer-check")
    assert result["passed"] and not result["consumers"]
    scopes = load_ecosystems(config.ecosystem_config_path)
    scopes["Linked"]["facts"] += " Additional shared approval is required."
    save_ecosystems(config.ecosystem_config_path, scopes)
    before = Path(entries["Recipient"]["path"]).read_bytes()
    assert _publish(config, snapshot, result, replacements)
    assert Path(entries["Recipient"]["path"]).read_bytes() == before
    assert not pending_receipt(config.tool_folder).exists()


class TestSharedBusinessContracts:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("change", ["receipt", "facts"])
    async def test_publication_guards_contract_but_ignores_legacy_receipt_updates(self, fixture, monkeypatch, change):
        gen, _ = offline(fixture, monkeypatch)
        path = fixture.tmp / "configs/ecosystems.json"
        spec = {"Linked": {"description": "An independent counter operator", "keywords": ["counter"],
                           "environments": {"Counter": "Local operator"}, "facts": "Nonnegative increments"}}
        path.write_text(json.dumps(spec))
        gen.config = replace(gen.config, evolve_review=True, ecosystem_config_path=path)

        async def review(*args, **kwargs):
            if change == "receipt":
                spec["Linked"]["handoff_validation"] = {"passed": False,
                    "contract_hash": handoff_fingerprint(spec["Linked"]), "source_hashes": {}}
            else:
                spec["Linked"]["facts"] = "Changed business rule"
            path.write_text(json.dumps(spec))
            return {"verdict": "approve", "findings": [], "reason": "Reviewed the frozen source"}

        gen._review = review
        report = await gen.repair(name="Counter")
        assert report["outcome"] == ("published" if change == "receipt" else "rejected")
        assert fixture.source_path.read_text() == (FIXED if change == "receipt" else SOURCE)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("dry_run", [False, True])
    async def test_new_shared_contract_blocks_initially_unbound_repair(self, fixture, monkeypatch, dry_run):
        gen, _ = offline(fixture, monkeypatch)
        path = gen.config.ecosystem_config_path
        path.write_text("{}")

        async def review(*args, **kwargs):
            path.write_text(json.dumps({"Linked": {
                "description": "Counter obligations", "keywords": ["counter"],
                "environments": {"Counter": "Count accepted events"},
                "facts": "Only increments from authorized events may be accepted"}}))
            return {"verdict": "approve", "findings": [], "reason": "Reviewed the prior contract"}

        gen._review = review
        report = await gen.repair(name="Counter", dry_run=dry_run)
        assert report["outcome"] == "rejected", report
        assert fixture.source_path.read_text() == SOURCE
        assert not gen._evolution_path("Counter").exists()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("dry_run", [False, True])
    async def test_ordinary_evolution_preserves_zero_handoff_business_contract(self, fixture, monkeypatch, dry_run):
        from tests.test_envgen_evolve import _generator
        gen = _generator(fixture, monkeypatch)
        gen.config = replace(gen.config, evolve_review=True, evolve_mode="dry_run" if dry_run else "publish")
        path = gen.config.ecosystem_config_path
        spec = {"Linked": {"description": "Counter obligations", "keywords": ["counter"],
                           "environments": {"Counter": "Count events"}, "facts": "Nonnegative increments"}}
        path.write_text(json.dumps(spec))

        async def review(*args, **kwargs):
            spec["Linked"]["facts"] = "Only authorized events may increment"
            path.write_text(json.dumps(spec))
            return {"verdict": "approve", "findings": [], "reason": "Reviewed the prior contract"}

        gen._review = review
        result = await gen.evolve(fixture.folder)
        assert result.outcome == "rejected", result
        assert fixture.source_path.read_text() == SOURCE
        assert not gen._evolution_path("Counter").exists()

