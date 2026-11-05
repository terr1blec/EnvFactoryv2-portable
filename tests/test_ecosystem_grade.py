"""Independent grade uses real private-world calls and publishes only current proof."""

from copy import deepcopy
from contextlib import nullcontext
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.gen.artifacts import report_root
from src.gen.eco_gen.registry import handoff_fingerprint, load_ecosystems, save_ecosystems
from tests.test_ecosystem_development import _joint_batches, _joint_generator


def library(tmp_path, monkeypatch, **kwargs):
    generator, spec, base, manager, seen, closed, entries = _joint_generator(tmp_path, monkeypatch, _joint_batches(), **kwargs)
    base.tool_folder = tmp_path / "tools"
    base.sketch_folder = generator.config.sketch_folder
    base.sketch_folder.mkdir(exist_ok=True)
    for member, entry in entries.items():
        path = base.judge_folder / f"{member}.json"
        judge = json.loads(path.read_text())
        judge.update(registered=True, code_sha256=entry["code_sha256"])
        path.write_text(json.dumps(judge))
        (base.sketch_folder / f"{member}.json").write_text(json.dumps({"name": member, "description": f"{member} capabilities"}))
    save_ecosystems(generator.config.ecosystem_config_path, {spec["name"]: spec})
    spec = load_ecosystems(generator.config.ecosystem_config_path)[spec["name"]]
    generator._env_base = base
    generator.gen = AsyncMock(side_effect=AssertionError("grade must not design or build"))
    generator.build_environments = AsyncMock(side_effect=AssertionError("grade must not build"))
    return generator, spec, base, seen, entries


def receipt(generator):
    return load_ecosystems(generator.config.ecosystem_config_path)["Linked"].get("handoff_validation")


@pytest.mark.asyncio
async def test_grade_refreshes_even_a_current_pass_without_changing_members(tmp_path, monkeypatch):
    gen, spec, base, seen, entries = library(tmp_path, monkeypatch)
    before = {Path(e["path"]): Path(e["path"]).read_bytes() for e in entries.values()}
    saved = deepcopy(spec)
    saved["handoff_validation"] = {"passed": True, "contract_hash": handoff_fingerprint(spec),
                                    "source_hashes": {n: e["code_sha256"] for n, e in entries.items()}}
    save_ecosystems(gen.config.ecosystem_config_path, {"Linked": saved})
    report = await gen.grade(name="Linked")
    assert report["status"] == "passed", report
    assert seen and report["receipt_published"]
    assert receipt(gen)["source_hashes"] == report["source_hashes"]
    assert json.loads(Path(report["artifact"]).read_text())["status"] == "passed"
    assert all(p.read_bytes() == content for p, content in before.items())
    assert load_ecosystems(gen.config.ecosystem_config_path)["Linked"]["environments"] == spec["environments"]
    grade_path, handoff_path = Path(report["artifact"]), Path(report["handoff_audit"]["artifact"])
    assert grade_path.parent == handoff_path.parent
    assert grade_path.name == "grade.json" and handoff_path.name == "handoff.json"
    assert "ledger" not in report["handoff_audit"] and json.loads(handoff_path.read_text())["ledger"]
    assert not list(gen.config.log_folder.rglob("grade*.json"))
    gen.gen.assert_not_called()
    gen.build_environments.assert_not_called()


@pytest.mark.asyncio
async def test_evolved_member_collects_fresh_evidence_without_using_old_judge_ledger(tmp_path, monkeypatch):
    gen, _, base, seen, _ = library(tmp_path, monkeypatch)
    path = base.judge_folder / "Producer.json"
    judge = json.loads(path.read_text())
    judge["scenarios"][0]["code_hash"] = "0" * 64
    judge["validation"] = {"passed": True}
    path.write_text(json.dumps(judge))
    report = await gen.grade(name="Linked")
    assert report["status"] == "passed", report
    assert seen
    assert report["source_checks"][0]["status"] == "needs_evidence"
    assert json.loads(Path(report["handoff_audit"]["artifact"]).read_text())["ledger"][0]["tool_name"] == "producer_emit"


@pytest.mark.asyncio
@pytest.mark.parametrize("cause,expected", [("missing_member", "incomplete"), ("missing_admission", "incomplete"),
                                           ("source_mismatch", "failed"), ("wire_incompatible", "failed")])
async def test_preflight_routes_failures_without_spending_model_calls(tmp_path, monkeypatch, cause, expected):
    gen, _, base, seen, entries = library(tmp_path, monkeypatch)
    if cause == "missing_member":
        registry = json.loads(base.environment_config_path.read_text())
        registry.pop("Recipient")
        base.environment_config_path.write_text(json.dumps(registry))
    elif cause == "missing_admission":
        (base.judge_folder / "Producer.json").unlink()
    elif cause == "source_mismatch":
        Path(entries["Producer"]["path"]).write_text("# unpublished change\n")
    else:
        path = base.judge_folder / "Producer.json"
        judge = json.loads(path.read_text())
        judge["scenarios"][0]["tool_ledger"][0]["result"] = json.dumps({"record_id": "R1", "value": None})
        path.write_text(json.dumps(judge))
    report = await gen.grade(name="Linked")
    assert report["status"] == expected, report
    assert any(f["code"] == cause for f in report["findings"])
    assert seen == []
    assert receipt(gen)["passed"] is False


@pytest.mark.asyncio
async def test_provider_failure_invalidates_receipt_and_keeps_a_report(tmp_path, monkeypatch):
    gen, _, _, seen, _ = library(tmp_path, monkeypatch, failure=ConnectionError("offline provider"))
    report = await gen.grade(name="Linked")
    assert report["status"] == "incomplete"
    assert report["findings"][0]["owner"] == "infrastructure"
    assert "offline provider" in report["findings"][0]["message"]
    assert seen and receipt(gen)["passed"] is False


@pytest.mark.asyncio
async def test_source_change_during_grade_does_not_publish_obsolete_receipt(tmp_path, monkeypatch):
    def mutate(entries):
        with Path(entries["Producer"]["path"]).open("a") as stream:
            stream.write("\n# concurrent evolution\n")
    gen, _, _, _, _ = library(tmp_path, monkeypatch, mutate=mutate)
    report = await gen.grade(name="Linked")
    assert report["status"] == "incomplete"
    assert any(f["code"] == "stale_snapshot" for f in report["findings"])
    assert not report["receipt_published"] and receipt(gen) is None


@pytest.mark.asyncio
async def test_contract_change_during_grade_does_not_overwrite_new_definition(tmp_path, monkeypatch):
    def mutate(_):
        current = load_ecosystems(gen.config.ecosystem_config_path)
        current["Linked"]["facts"] += " New shared requirement."
        save_ecosystems(gen.config.ecosystem_config_path, current)
    gen, _, _, _, _ = library(tmp_path, monkeypatch, mutate=mutate)
    report = await gen.grade(name="Linked")
    assert report["status"] == "incomplete" and not report["receipt_published"]
    assert load_ecosystems(gen.config.ecosystem_config_path)["Linked"]["facts"].endswith("New shared requirement.")


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy", [False, True])
async def test_green_edges_cannot_discard_a_known_business_blocker(tmp_path, monkeypatch, legacy):
    gen, spec, _, _, entries = library(tmp_path, monkeypatch)
    old = {"ecosystem": "Linked", "source_hashes": {n: e["code_sha256"] for n, e in entries.items()},
           "contract_hash": handoff_fingerprint(spec),
           "error": "Auditor reported a blocked workflow: paid completion cannot follow revised authorization."}
    folder = gen.config.sketch_folder.parent / "logs/EcoGen" if legacy else Path(gen.config.log_folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "handoff_audit_Linked_prior.json").write_text(json.dumps(old))
    report = await gen.grade(name="Linked")
    assert report["handoff_audit"]["status"] == "passed"
    assert report["status"] == "incomplete"
    assert report["findings"][0]["code"] == "known_blocker_requires_regression"
    assert receipt(gen)["passed"] is False


@pytest.mark.asyncio
async def test_unknown_name_never_creates_an_ecosystem(tmp_path, monkeypatch):
    gen, _, _, seen, _ = library(tmp_path, monkeypatch)
    before = gen.config.ecosystem_config_path.read_bytes()
    with pytest.raises(ValueError, match="Unknown ecosystem"):
        await gen.grade(name="Missing")
    assert gen.config.ecosystem_config_path.read_bytes() == before
    assert seen == []


@pytest.mark.asyncio
async def test_descriptive_membership_needs_no_joint_model_calls(tmp_path, monkeypatch):
    gen, spec, _, seen, _ = library(tmp_path, monkeypatch)
    spec.pop("handoffs")
    save_ecosystems(gen.config.ecosystem_config_path, {"Linked": spec})
    report = await gen.grade(name="Linked")
    assert report["status"] == "passed" and seen == []
    assert report["usage"]["requests"] == 0
    assert report["scope"].startswith("Member authoring")


@pytest.mark.asyncio
async def test_real_duplicate_defect_is_failed_rather_than_incomplete(tmp_path, monkeypatch):
    from tests.test_ecosystem_handoffs import NATIVE_SOURCE
    source = NATIVE_SOURCE.replace('return {"error": {"code": "DUPLICATE"}}', 'return {"duplicate": True}')
    gen, _, _, _, _ = library(tmp_path, monkeypatch, source=source)
    report = await gen.grade(name="Linked")
    assert report["status"] == "failed"
    assert report["findings"][0]["code"] == "joint_defect"
    assert report["findings"][0]["reproduced"] is True
    assert receipt(gen)["passed"] is False


@pytest.mark.asyncio
async def test_tool_budget_exhaustion_is_incomplete(tmp_path, monkeypatch):
    gen, _, _, _, _ = library(tmp_path, monkeypatch, steps=1)
    report = await gen.grade(name="Linked")
    assert report["status"] == "incomplete"
    assert report["findings"][0]["owner"] == "auditor"
    assert receipt(gen)["passed"] is False


@pytest.mark.asyncio
async def test_metadata_changed_during_grade_is_stale_even_with_identical_source(tmp_path, monkeypatch):
    def mutate(_):
        path = base.judge_folder / "Producer.json"
        admission = json.loads(path.read_text())
        admission["registered"] = False
        path.write_text(json.dumps(admission))
    gen, _, base, _, _ = library(tmp_path, monkeypatch, mutate=mutate)
    report = await gen.grade(name="Linked")
    assert report["status"] == "incomplete" and not report["receipt_published"]
    assert report["findings"][-1]["code"] == "stale_snapshot"


def test_missing_recipient_ledger_does_not_hide_observed_nullable_defect(tmp_path):
    from src.gen.eco_gen.handoffs import check_handoff_sources
    from tests.test_ecosystem_handoffs import source_fixture, contract
    edge, base, _ = source_fixture(tmp_path, [{**contract()["payload"], "revision": None}])
    (base.judge_folder / "Plant.json").unlink()
    row = check_handoff_sources([edge], base, {"plant_import_result": {"properties": {"revision": {"type": "integer"}}}})[0]
    assert row["status"] == "incompatible" and row["passed"] is False


@pytest.mark.asyncio
async def test_cancelled_grade_finishes_cleanup_and_records_incomplete(tmp_path, monkeypatch):
    gen, _, _, _, _ = library(tmp_path, monkeypatch)
    entered = asyncio.Event()
    async def wait_for_cancel(*args, **kwargs):
        entered.set()
        await asyncio.Future()
    gen._run_agent = wait_for_cancel
    task = asyncio.create_task(gen.grade(name="Linked"))
    await asyncio.wait_for(entered.wait(), timeout=5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    artifacts = list(report_root(gen.config).rglob("grade.json"))
    report = json.loads(artifacts[0].read_text())
    assert report["status"] == "incomplete"
    assert report["findings"][-1]["code"] == "cancelled"
    assert receipt(gen) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("argv", [["--grade"], ["--grade", "--ecosystem", "A", "--count", "2"]])
async def test_grade_cli_requires_one_named_ecosystem(argv, monkeypatch):
    from scripts.gen import run_ecogen
    monkeypatch.setattr(run_ecogen, "load_settings", lambda _: pytest.fail("invalid CLI must not load models"))
    with pytest.raises(SystemExit):
        await run_ecogen.main(run_ecogen.parser().parse_args(argv))


@pytest.mark.asyncio
@pytest.mark.parametrize("status,exit_code", [("passed", 0), ("failed", 1), ("incomplete", 2)])
async def test_grade_cli_routes_to_grade_and_returns_status_code(tmp_path, monkeypatch, status, exit_code):
    from scripts.gen import run_ecogen
    report = {"ecosystem": "A", "artifact": str(tmp_path / "grade.json"), "status": status}
    grade = AsyncMock(return_value=report)
    record = {}
    monkeypatch.setattr(run_ecogen, "load_settings", lambda _: object())
    monkeypatch.setattr(run_ecogen, "recorded", lambda *a, **kw: nullcontext(record))
    monkeypatch.setattr(run_ecogen, "EcoGen", lambda _: SimpleNamespace(grade=grade))
    call = run_ecogen.main(run_ecogen.parser().parse_args(["--ecosystem", "A", "--grade"]))
    if exit_code:
        with pytest.raises(SystemExit) as caught:
            await call
        assert caught.value.code == exit_code
    else:
        await call
    grade.assert_awaited_once_with(name="A")
    assert record["outcome"] == status


def test_grade_flag_is_not_forwarded_as_a_config_setting(tmp_path):
    from scripts.gen.run_ecogen import parser, load_settings
    config = tmp_path / "eco.yaml"
    config.write_text("model: deepseek\n")
    settings = load_settings(parser().parse_args(["--config", str(config), "--ecosystem", "A", "--grade"]))
    assert settings.enable_envs_extension is True
    assert not hasattr(settings, "grade")


@pytest.mark.asyncio
@pytest.mark.parametrize("sketch", ["{broken", "[]", '{"description": ""}'])
async def test_invalid_sketch_is_missing_evidence_not_a_source_defect(tmp_path, monkeypatch, sketch):
    gen, _, base, seen, entries = library(tmp_path, monkeypatch)
    source = Path(entries["Producer"]["path"]).read_bytes()
    (base.sketch_folder / "Producer.json").write_text(sketch)
    report = await gen.grade(name="Linked")
    assert report["status"] == "incomplete", report
    assert report["findings"][0]["code"] == "missing_metadata"
    assert report["findings"][0]["owner"] == "evidence"
    assert not report["findings"][0]["reproduced"]
    assert seen == [] and Path(entries["Producer"]["path"]).read_bytes() == source


@pytest.mark.asyncio
async def test_fresh_grade_rejects_helper_crashes_outside_handoff_endpoints(tmp_path, monkeypatch):
    from tests.test_ecosystem_handoffs import NATIVE_SOURCE
    batches = _joint_batches()
    batches[-1].append(("producer_note", {}))
    monkeypatch.setitem(library.__globals__, "_joint_batches", lambda: batches)
    source = NATIVE_SOURCE.replace('return "Source operator ready"', 'raise RuntimeError("note crashed")')
    gen, _, _, _, _ = library(tmp_path, monkeypatch, source=source)
    report = await gen.grade(name="Linked")
    assert report["status"] == "failed", report
    assert report["findings"][0]["code"] == "joint_defect"
    assert "crashed" in report["findings"][0]["message"]
