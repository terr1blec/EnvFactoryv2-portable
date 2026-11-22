"""Two-level LLM grades have fixed rubrics and never explore native worlds."""

from contextlib import nullcontext
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.gen.artifacts import report_root
from src.gen.eco_gen.registry import load_ecosystems, save_ecosystems
from src.gen.rubrics import RUBRICS, parse_grade
from tests.test_ecosystem_development import _joint_batches, _joint_generator


def library(tmp_path, monkeypatch, *, static_failure=False, **kwargs):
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
    generator.gen = AsyncMock(side_effect=AssertionError("grade must not generate"))
    generator.build_environments = AsyncMock(side_effect=AssertionError("grade must not build"))
    generator.rubric_calls = []
    async def judge(gen, level, packet):
        generator.rubric_calls.append((level, packet))
        if kwargs.get("failure"):
            raise kwargs["failure"]
        if level == "ecosystem" and kwargs.get("mutate"):
            kwargs["mutate"](packet)
        rows = [{"id": key, "status": "passed", "reason": "Source satisfies the rubric", "findings": []}
                for key in RUBRICS[level]]
        if level == "ecosystem" and static_failure:
            rows[-1].update(status="failed", findings=[{"message": "Duplicate receive changes accepted receipt semantics",
                "members": ["Recipient"], "scope": ["Recipient.receive"], "evidence": ["Recipient.receive duplicate branch"]}])
        return parse_grade({"rubrics": rows}, level, packet["members"])
    import src.gen.eco_gen.grade as eco_grade
    import src.gen.env_gen.grade as env_grade
    monkeypatch.setattr(eco_grade, "judge", judge)
    monkeypatch.setattr(env_grade, "judge", judge)
    return generator, spec, base, seen, entries


def receipt(generator):
    return load_ecosystems(generator.config.ecosystem_config_path)["Linked"].get("handoff_validation")


@pytest.mark.asyncio
async def test_grade_has_local_and_joint_rubrics_without_native_agent_calls(tmp_path, monkeypatch):
    gen, _, _, seen, entries = library(tmp_path, monkeypatch)
    before = {Path(e["path"]): Path(e["path"]).read_bytes() for e in entries.values()}
    registry_before = gen.config.ecosystem_config_path.read_bytes()
    report = await gen.grade(name="Linked")
    assert report["status"] == "passed", report
    assert len(report["rubrics"]) == 3 and len(report["member_grades"]) == 2
    assert [level for level, _ in gen.rubric_calls] == ["environment", "environment", "ecosystem"]
    assert seen == [] and all(p.read_bytes() == b for p, b in before.items())
    assert receipt(gen) is None and gen.config.ecosystem_config_path.read_bytes() == registry_before
    assert "handoff_audit" not in report and "stages" not in report and "receipt_published" not in report


@pytest.mark.asyncio
async def test_unchanged_local_grades_are_reused_and_joint_grade_is_fresh(tmp_path, monkeypatch):
    gen, _, _, seen, _ = library(tmp_path, monkeypatch)
    previous = await gen.grade(name="Linked")
    gen.rubric_calls.clear()
    current = await gen.grade(name="Linked", member_grades=previous["member_grades"])
    assert current["status"] == "passed"
    assert [level for level, _ in gen.rubric_calls] == ["ecosystem"]
    assert seen == []


@pytest.mark.asyncio
async def test_shared_wire_rule_reaches_member_grades_and_expires_old_local_verdicts(tmp_path, monkeypatch):
    from src.gen.eco_gen.registry import save_ecosystems
    gen, _, _, _, _ = library(tmp_path, monkeypatch)
    before = await gen.grade(name="Linked")
    specs = load_ecosystems(gen.config.ecosystem_config_path)
    rule = "All recipients use classification declaration order, including downstream manifests."
    specs["Linked"]["handoffs"][0]["rules"] = rule
    save_ecosystems(gen.config.ecosystem_config_path, specs)
    gen.rubric_calls.clear()
    after = await gen.grade(name="Linked", member_grades=before["member_grades"])
    local = [packet for level, packet in gen.rubric_calls if level == "environment"]
    assert len(local) == 2 and all(rule in packet["shared_interface"] for packet in local)
    assert all("Receiver wire example" not in packet["shared_interface"] for packet in local)
    assert before["snapshot_hash"] != after["snapshot_hash"]
    assert all(before["member_grades"][name]["contract_hash"] != row["contract_hash"]
               for name, row in after["member_grades"].items())


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["incomplete", "unassessed", "pending", None])
async def test_nonterminal_cached_member_grade_requires_fresh_judgment(tmp_path, monkeypatch, status):
    gen, _, _, seen, _ = library(tmp_path, monkeypatch)
    previous = await gen.grade(name="Linked")
    previous["member_grades"]["Producer"]["status"] = status
    gen.rubric_calls.clear()
    current = await gen.grade(name="Linked", member_grades=previous["member_grades"])
    assert current["status"] == "passed", current
    assert current["member_grades"]["Producer"]["status"] == "passed"
    assert [level for level, _ in gen.rubric_calls] == ["environment", "ecosystem"]
    assert gen.rubric_calls[0][1]["name"] == "Producer"
    assert seen == []


@pytest.mark.asyncio
async def test_failed_cached_member_with_unassessed_rubric_requires_fresh_judgment(tmp_path, monkeypatch):
    gen, _, _, seen, _ = library(tmp_path, monkeypatch)
    previous = await gen.grade(name="Linked")
    rows = [{"id": key, "status": "passed", "reason": "Assessed", "findings": []}
            for key in RUBRICS["environment"]]
    rows[0].update(status="failed", findings=[{
        "message": "Claimed local defect", "members": ["Producer"], "scope": ["Producer.export"],
        "evidence": ["Source contradiction"],
    }])
    rows[1].update(status="unassessed", reason="Workflow evidence remains unresolved")
    previous["member_grades"]["Producer"].update(parse_grade(
        {"rubrics": rows}, "environment", ["Producer"]))
    assert previous["member_grades"]["Producer"]["status"] == "failed"
    gen.rubric_calls.clear()
    current = await gen.grade(name="Linked", member_grades=previous["member_grades"])
    assert current["status"] == "passed", current
    assert [level for level, _ in gen.rubric_calls] == ["environment", "ecosystem"]
    assert gen.rubric_calls[0][1]["name"] == "Producer"
    assert seen == []


@pytest.mark.asyncio
async def test_provider_failure_retains_incomplete_report(tmp_path, monkeypatch):
    gen, _, _, _, _ = library(tmp_path, monkeypatch, failure=ConnectionError("gateway offline"))
    report = await gen.grade(name="Linked")
    assert report["status"] == "incomplete"
    assert report["findings"][-1]["code"] == "grade_error"
    assert receipt(gen) is None


@pytest.mark.asyncio
async def test_source_change_during_grade_marks_the_static_report_stale(tmp_path, monkeypatch):
    def mutate(_):
        Path(entries["Producer"]["path"]).write_text("# concurrent change")
    gen, _, _, _, entries = library(tmp_path, monkeypatch, mutate=mutate)
    report = await gen.grade(name="Linked")
    assert report["status"] == "incomplete" and "receipt_published" not in report
    assert report["findings"][-1]["code"] == "stale_snapshot" and receipt(gen) is None


@pytest.mark.asyncio
async def test_member_grade_retained_and_no_more_requests_for_superseded_source(tmp_path, monkeypatch):
    import src.gen.env_gen.grade as env_grade
    gen, _, _, _, entries = library(tmp_path, monkeypatch)
    original = env_grade.judge
    async def supersede(*args, **kwargs):
        result = await original(*args, **kwargs)
        Path(entries["Producer"]["path"]).write_text("# replacement published during member grade")
        return result
    monkeypatch.setattr(env_grade, "judge", supersede)
    report = await gen.grade(name="Linked")
    assert report["status"] == "incomplete" and report["findings"][-1]["code"] == "stale_snapshot"
    assert len(report["member_grades"]) == 1 and [level for level, _ in gen.rubric_calls] == ["environment"]




@pytest.mark.asyncio
async def test_unknown_name_never_creates_artifacts(tmp_path, monkeypatch):
    gen, _, _, _, _ = library(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="Unknown ecosystem"):
        await gen.grade(name="Missing")
    assert not list(report_root(gen.config).rglob("grade.json"))


@pytest.mark.asyncio
async def test_cancelled_grade_records_incomplete_without_publication(tmp_path, monkeypatch):
    gen, _, _, _, _ = library(tmp_path, monkeypatch)
    entered = asyncio.Event()
    async def wait(*_args):
        entered.set()
        await asyncio.Future()
    import src.gen.eco_gen.grade as grading
    monkeypatch.setattr(grading, "judge", wait)
    task = asyncio.create_task(gen.grade(name="Linked"))
    await asyncio.wait_for(entered.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    reports = [json.loads(p.read_text()) for p in report_root(gen.config).rglob("grade.json")]
    assert any(r.get("ecosystem") == "Linked" and r["status"] == "incomplete" for r in reports)
    assert receipt(gen) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("result", ["passed", "failed", "error"])
async def test_static_assessment_neither_certifies_nor_erases_native_proof(tmp_path, monkeypatch, result):
    from src.gen.eco_gen.registry import handoff_fingerprint, usable_ecosystems
    gen, spec, _, _, entries = library(tmp_path, monkeypatch, static_failure=result == "failed",
        **({"failure": ConnectionError("provider down")} if result == "error" else {}))
    hashes = {name: entry["code_sha256"] for name, entry in entries.items()}
    spec["handoff_validation"] = {"passed": True, "contract_hash": handoff_fingerprint(spec), "source_hashes": hashes}
    save_ecosystems(gen.config.ecosystem_config_path, {"Linked": spec})
    before = gen.config.ecosystem_config_path.read_bytes()
    report = await gen.grade(name="Linked")
    assert report["status"] == ("incomplete" if result == "error" else result)
    assert gen.config.ecosystem_config_path.read_bytes() == before
    assert "Linked" in usable_ecosystems(load_ecosystems(gen.config.ecosystem_config_path), list(entries), 2, hashes)






@pytest.mark.asyncio
async def test_ecosystem_maintenance_limits_entire_operation_to_three(tmp_path, monkeypatch, capsys):
    from scripts.gen import run_ecogen
    from dataclasses import replace
    generator, spec, base, _, _ = library(tmp_path, monkeypatch)
    config = replace(generator.config, concurrency=3)
    save_ecosystems(config.ecosystem_config_path,
        {f"Item{i}": {**spec, "name": f"Item{i}"} for i in range(5)})
    active, peak, started = 0, 0, 0
    release, entered = asyncio.Event(), asyncio.Event()
    async def repair(**kwargs):
        nonlocal active, peak, started
        active += 1
        started += 1
        peak = max(peak, active)
        if started == 3:
            entered.set()
        await release.wait()
        active -= 1
        return {"ecosystem": kwargs["name"], "status": "passed"}
    monkeypatch.setattr(run_ecogen, "EcoGen", lambda _: SimpleNamespace(_env_config=lambda: base, repair=repair))
    monkeypatch.setattr(run_ecogen, "latest_grades", lambda *args, **kwargs: {})
    monkeypatch.setattr(run_ecogen, "recorded", lambda *args, **kwargs: nullcontext({}))
    args = SimpleNamespace(repair=True, dry_run=False, allow_contract_update=False)
    task = asyncio.create_task(run_ecogen.run_maintenance(args, config))
    try:
        await asyncio.wait_for(entered.wait(), 5)
        assert started == active == 3
    finally:
        release.set()
    await task
    assert peak == 3 and started == 5


@pytest.mark.asyncio
@pytest.mark.parametrize("status,exit_code", [("passed", 0), ("failed", 1), ("incomplete", 2)])
async def test_grade_cli_returns_status_code(tmp_path, monkeypatch, status, exit_code):
    from scripts.gen import run_ecogen
    report = {"ecosystem": "A", "artifact": str(tmp_path / "grade.json"), "status": status}
    grade = AsyncMock(return_value=report)
    record = {}
    monkeypatch.setattr(run_ecogen, "load_settings", lambda _: SimpleNamespace(ecosystem_config_path=None))
    monkeypatch.setattr(run_ecogen, "recorded", lambda *a, **kw: nullcontext(record))
    monkeypatch.setattr(run_ecogen, "load_ecosystems", lambda _: {"A": {"environments": ["M"]}})
    cached = {"M": {"status": "passed"}}
    monkeypatch.setattr(run_ecogen, "latest_grades", lambda _base, members, *, ecosystems: cached if members == ["M"] and "A" in ecosystems else {})
    monkeypatch.setattr(run_ecogen, "EcoGen", lambda _: SimpleNamespace(grade=grade, _env_config=lambda: None))
    call = run_ecogen.main(run_ecogen.parser().parse_args(["--ecosystem", "A", "--grade"]))
    if exit_code:
        with pytest.raises(SystemExit) as caught:
            await call
        assert caught.value.code == exit_code
    else:
        await call
    assert grade.await_args.kwargs == {"name": "A", "member_grades": cached}


@pytest.mark.parametrize("level", ["environment", "ecosystem"])
@pytest.mark.parametrize("status,expected", [("passed", "passed"), ("unassessed", "incomplete")])
def test_empty_findings_may_be_omitted_without_losing_rubric_coverage(level, status, expected):
    rows = [{"id": key, "status": status, "reason": "Source assessed" if status == "passed" else "Evidence unavailable"}
            for key in RUBRICS[level]]
    report = parse_grade({"rubrics": rows}, level, ["Counter"])
    assert report["status"] == expected
    assert "errors" not in report and report["findings"] == []
    assert {row["id"]: row["status"] for row in report["rubrics"]} == {key: status for key in RUBRICS[level]}
    assert all("findings" not in row for row in rows)


@pytest.mark.parametrize("status,findings,present", [("passed", None, True), ("passed", {}, True), ("failed", None, False)])
def test_omitted_empty_findings_does_not_accept_malformed_or_unsupported_verdicts(status, findings, present):
    from src.utils.decorator import ModelOutputValidationError

    rows = [{"id": key, "status": "passed", "reason": "Source assessed"} for key in RUBRICS["environment"]]
    rows[0]["status"] = status
    if present:
        rows[0]["findings"] = findings
    with pytest.raises(ModelOutputValidationError):
        parse_grade({"rubrics": rows}, "environment", ["Counter"])
