"""Rubric judgments are stubbed; repairs execute the real evolver's witnesses and commits."""

import json
import asyncio
from contextlib import nullcontext
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import hashlib

from src.gen import GenContextManager, GenLogger
from src.gen.env_gen import CandidateRevision, EnvGen, EnvGenConfig, EnvGenState
from src.gen.env_gen.evolve import EvolutionDecision
from src.gen.env_gen.validation import validate_candidate
from src.gen.rubrics import judge
import src.gen.env_gen as module
import src.gen.env_gen.library as library
import pytest

from src.gen.env_gen import grade as grading
from src.gen.rubrics import RUBRICS, parse_grade
from src.utils.decorator import ModelOutputError, ModelOutputValidationError
from tests.test_envgen_evolve import fixture, _generator, SOURCE, FIXED


def verdict(level="environment", *, failed=False):
    rows = [{"id": key, "status": "passed", "reason": "Source satisfies the rubric", "findings": []}
            for key in RUBRICS[level]]
    if failed:
        rows[0].update(status="failed", findings=[{"message": "Increment adds one too much",
            "members": ["Counter"], "scope": ["Counter.add"], "evidence": ["Counter.add: amount + 1"]}])
    return {"rubrics": rows}


@pytest.mark.parametrize("mutation", ["missing", "duplicate", "empty_failure", "foreign_member", "pass_with_issues"])
def test_malformed_rubric_result_cannot_pass(mutation):
    packet = verdict(failed=True)
    if mutation == "missing":
        packet["rubrics"].pop()
    elif mutation == "duplicate":
        packet["rubrics"].append(packet["rubrics"][0])
    elif mutation == "empty_failure":
        packet["rubrics"][0]["findings"] = []
    elif mutation == "foreign_member":
        packet["rubrics"][0]["findings"][0]["members"] = ["Unknown"]
    else:
        packet["rubrics"][0]["status"] = "passed"
    with pytest.raises(ModelOutputValidationError):
        parse_grade(packet, "environment", ["Counter"])


def offline(fixture, monkeypatch):
    gen = _generator(fixture, monkeypatch)
    gen.critique_model = "test-model"
    calls = []
    async def judge(_gen, level, packet):
        calls.append(packet)
        return parse_grade(verdict(failed="amount + 1" in packet["source"]), level, ["Counter"])
    monkeypatch.setattr(grading, "judge", judge)
    async def stage(*_args, **_kwargs):
        diagnosis = json.loads(_kwargs["build_prompt"]())["grade"]
        regression = deepcopy(fixture.decision.regression)
        regression["calls"].append({"tool": "counter_get", "arguments": {}})
        regression["assertions"].append({"target": "result", "call": 1, "path": ["value"], "equals": 2, "preserve": False})
        regression["calls"].insert(0, {"tool": "counter_get", "arguments": {}})
        for item in regression["assertions"]:
            if item["target"] == "result":
                item["call"] += 1
        regression["assertions"].append({"target": "result", "call": 0, "path": ["value"], "equals": 0, "preserve": True})
        return {"repair": {"reason": fixture.decision.reason,
            "finding_ids": [item["id"] for item in diagnosis["findings"] if item["status"] == "failed"],
            "scope": ["Counter.add"], "required_behavior": fixture.decision.required_behavior,
            "preserve": fixture.decision.preserve, "regression": regression}}
    async def review(*args, **kwargs):
        return {"verdict": "approve", "findings": [], "reason": "Native correction and preservation hold"}
    gen._review = review
    gen._run_stage = stage
    return gen, calls


@pytest.mark.asyncio
async def test_standalone_grade_reports_source_defect_without_generation(fixture, monkeypatch):
    gen, calls = offline(fixture, monkeypatch)
    report = await gen.grade(name="Counter")
    assert report["status"] == "failed" and len(report["rubrics"]) == 4
    assert len(calls) == 1 and fixture.source_path.read_text() == SOURCE
    assert report["findings"][0]["reproduced"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("deferred", [{"F2": "Peer must supply the upstream order."},
                                    {"unknown": "Missing owner"}, {"F2": ""}, {"F1": "Peer", "F2": "Peer"}])
async def test_local_repair_keeps_deferred_findings_open(fixture, monkeypatch, deferred):
    gen, _ = offline(fixture, monkeypatch)
    async def assess(_gen, level, packet):
        raw = verdict(failed=True)
        raw["rubrics"][0]["findings"].append({"message": "The upstream owner must preserve order sequence",
            "members": ["Counter"], "scope": ["Counter.get"], "evidence": ["Counter.get returns the received total"]})
        return parse_grade(raw, level, ["Counter"])
    monkeypatch.setattr(grading, "judge", assess)
    original = gen._run_stage
    async def stage(*args, **kwargs):
        answer = await original(*args, **kwargs)
        answer["repair"]["deferred"] = deferred
        return answer
    gen._run_stage = stage
    report = await gen.repair(name="Counter")
    assert report["status"] != "passed"
    if set(deferred) == {"F2"} and deferred["F2"]:
        assert report["published"] and report["deferred_findings"] == deferred
        assert fixture.source_path.read_text() == FIXED
        baseline = json.loads(Path(report["baseline_grade"]).read_bytes())
        assert baseline["status"] == "failed" and len(baseline["findings"]) == 2
    else:
        assert not report["published"] and fixture.source_path.read_text() == SOURCE


@pytest.mark.asyncio
@pytest.mark.parametrize("dry_run", [False, True])
async def test_grade_repair_uses_evolver_and_appends_standard_history(fixture, monkeypatch, dry_run):
    gen, calls = offline(fixture, monkeypatch)
    result = await gen.repair(name="Counter", dry_run=dry_run)
    assert result["status"] == "passed", result
    assert result["outcome"] == ("dry_run" if dry_run else "published")
    assert len(calls) == 1
    history = fixture.shared / "evolution/Counter.json"
    if dry_run:
        assert fixture.source_path.read_text() == SOURCE and not history.exists()
    else:
        assert fixture.source_path.read_text() == FIXED
        revision = json.loads(history.read_text())["revisions"][-1]
        assert revision["action"] == "repair" and revision["reason"] == fixture.decision.reason
        assert revision["before_sha256"] != revision["after_sha256"]
        assert revision["validation"]["passed"] is True and revision["report"]


def test_new_member_witness_fills_only_omitted_opening_fields(fixture):
    source = SOURCE.replace("    value: int = 0", "    value: int = 0\n    venues: List[str] = []")
    source = source.replace("self.config = CounterState(**(config or {}))",
                            'self.config = CounterState(**(config or {"venues": ["V-BIRCH"]}))')
    for fresh, fields, expected in (
        (True, {"value": 0}, {"value": 0, "venues": ["V-BIRCH"]}),
        (True, {"venues": []}, {"value": 0, "venues": []}),
        (False, {"value": 0}, {"value": 0}),
    ):
        witness = {**deepcopy(fixture.decision.regression), "initial_state": {"Counter": fields}}
        problem = grading._witness_problem(fixture.folder, "Counter", source.encode(), witness, "repair",
                                           member_overrides=fresh)
        assert not problem, problem
        assert witness["initial_state"]["Counter"] == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["published", "refused", "cancelled"])
async def test_repair_finalizes_only_its_own_agent_logs(fixture, monkeypatch, outcome):
    gen, _ = offline(fixture, monkeypatch)
    original = gen._run_stage
    traced = {}
    unrelated = "another-running-operation"
    gen.logger.add_log(unrelated, "OtherAgent", {"agent": "OtherAgent"})
    gen.logger.save_progress(unrelated)
    gen.context_manager.remember_prompt_contract(unrelated, "OtherAgent", "keep")

    async def stage(*args, **kwargs):
        traced["id"] = kwargs["id"]
        traced["payload"] = {"agent": kwargs["sub_id"], "output": {"repair": "preserved trace"}}
        gen.logger.add_log(kwargs["id"], kwargs["sub_id"], traced["payload"])
        gen.logger.save_progress(kwargs["id"])
        gen.context_manager.remember_prompt_contract(kwargs["id"], kwargs["sub_id"], "repair")
        if outcome == "refused":
            raise grading.RepairBlocked("No safe repair")
        if outcome == "cancelled":
            raise asyncio.CancelledError()
        return await original(*args, **kwargs)

    gen._run_stage = stage
    if outcome == "cancelled":
        with pytest.raises(asyncio.CancelledError):
            await gen.repair(name="Counter")
    else:
        result = await gen.repair(name="Counter")
        assert result["outcome"] == outcome
    operation = traced["id"]
    report = json.loads((Path(gen.config.report_folder) / "environments" / "Counter" / operation / "repair.json").read_text())
    assert report["outcome"] == outcome
    logs = list(gen.logger.folder(operation).glob(f"*_Counter_repair_id{operation[:8]}.json"))
    assert len(logs) == 1
    assert json.loads(logs[0].read_text())["EnvironmentRepairPlanAgent"] == [traced["payload"]]
    assert report["agent_log"] == str(logs[0])
    assert operation not in gen.logger.logs
    assert not (gen.logger.folder(operation) / "in_progress" / f"{operation}.json").exists()
    assert gen.context_manager.get_prompt_contract(operation, "EnvironmentRepairPlanAgent") is None
    assert unrelated in gen.logger.logs
    assert (gen.logger.folder(unrelated) / "in_progress" / f"{unrelated}.json").is_file()
    assert gen.context_manager.get_prompt_contract(unrelated, "OtherAgent") == "keep"


@pytest.mark.asyncio
async def test_repair_log_write_failure_keeps_publication_and_closes_session(fixture, monkeypatch):
    gen, _ = offline(fixture, monkeypatch)
    original = gen._run_stage
    operations, dumps = [], []

    async def stage(*args, **kwargs):
        operations.append(kwargs["id"])
        gen.context_manager.remember_prompt_contract(kwargs["id"], kwargs["sub_id"], "repair")
        return await original(*args, **kwargs)

    async def fail_dump(*args):
        dumps.append(args)
        raise OSError("Log destination unavailable")

    gen._run_stage, gen.dump_log = stage, fail_dump
    report = await gen.repair(name="Counter")
    assert dumps == [(operations[0], "Counter", "repair")]
    assert report["outcome"] == "published"
    assert fixture.source_path.read_text() == FIXED
    assert json.loads(Path(report["artifact"]).read_text())["outcome"] == "published"
    assert "agent_log" not in report
    assert gen.context_manager.get_prompt_contract(operations[0], "EnvironmentRepairPlanAgent") is None


@pytest.mark.asyncio
async def test_independent_review_blocks_repair_even_when_evolution_review_disabled(fixture, monkeypatch):
    gen, calls = offline(fixture, monkeypatch)
    gen.config = replace(gen.config, evolve_review=False)
    async def review(*args, **kwargs):
        return {"verdict": "reject", "owner": "critique", "reason": "Unsupported diagnosis",
                "findings": [{"claim": "Original behavior is required", "cite": "sketch", "blocking": True}]}
    gen._review = review
    result = await gen.repair(name="Counter")
    assert result["status"] == "failed" and result["outcome"] == "rejected"
    assert len(calls) == 1
    assert fixture.source_path.read_text() == SOURCE
    assert not (fixture.shared / "evolution/Counter.json").exists()


@pytest.mark.asyncio
async def test_incomplete_review_retains_candidate_without_regrading_or_rewriting(fixture, monkeypatch):
    gen, calls = offline(fixture, monkeypatch)
    gen.config = replace(gen.config, max_evolve_repairs=1)
    async def review(*args, **kwargs):
        raise ModelOutputValidationError("Review output exhausted")
    gen._review = review
    result = await gen.repair(name="Counter")
    assert result["status"] == "incomplete" and result["outcome"] == "incomplete"
    assert len(calls) == 1 and len(result["attempts"]) == 1
    retained = Path(result["attempts"][0]["artifact_path"])
    validation = json.loads((retained / "validation.json").read_text())
    assert validation["checks"]["regression"] == "passed"
    assert validation["failure_stage"] == "review"
    assert (retained / "candidate.py").read_text() == FIXED
    assert fixture.source_path.read_text() == SOURCE
    assert not (fixture.shared / "evolution/Counter.json").exists()


@pytest.mark.asyncio
async def test_candidate_correction_keeps_frozen_witness(fixture, monkeypatch):
    gen, calls = offline(fixture, monkeypatch)
    gen.config = replace(gen.config, max_evolve_repairs=1)
    original = gen._revise_and_validate
    decisions = []
    async def revise(*args, **kwargs):
        decisions.append(deepcopy(args[2]))
        return await original(*args, **kwargs)
    gen._revise_and_validate = revise
    candidates = iter([replace(fixture.candidate, source=SOURCE.encode()), fixture.candidate])
    async def code(**kwargs):
        return next(candidates)
    gen.revise = code
    result = await gen.repair(name="Counter")
    assert result["outcome"] == "published", result
    assert len(decisions) == 2 and decisions[0] == decisions[1]
    assert len(result["attempts"]) == 2


def related_failures():
    packet = verdict(failed=True)
    packet["rubrics"][2].update(status="failed", findings=[{
        "message": "Readback must retain the exact sum of accepted increments",
        "members": ["Counter"], "scope": ["Counter.add", "Counter.get"],
        "evidence": ["Counter.add stores amount + 1, which Counter.get exposes"]}])
    return packet


def assert_public_counter(fixture, folder, expected):
    from src.gen.env_gen.validation import _manager, _witness, regression_opening
    folder.mkdir(parents=True)
    manager = _manager(fixture.folder, "Counter", fixture.source_path, folder, "finding-coverage")
    try:
        regression = {"calls": [{"tool": "counter_add", "arguments": {"amount": 2}},
                                {"tool": "counter_get", "arguments": {}}],
                      "assertions": [{"target": "result", "call": 1, "path": ["value"], "equals": expected}]}
        assert _witness(manager, regression, regression_opening(manager, regression))["passed"]
    finally:
        manager.shutdown()


@pytest.mark.asyncio
async def test_related_findings_share_revision_and_reach_code_and_review(fixture, monkeypatch):
    gen, calls = offline(fixture, monkeypatch)
    plans, revisions, reviews = [], [], []
    original_stage, original_revise = gen._run_stage, gen.revise

    async def judge(_gen, level, packet):
        calls.append(packet)
        return parse_grade(related_failures(), level, ["Counter"])

    async def stage(*args, **kwargs):
        plans.append(json.loads(kwargs["build_prompt"]()))
        return await original_stage(*args, **kwargs)

    async def revise(**kwargs):
        revisions.append(kwargs)
        return await original_revise(**kwargs)

    async def review(context, packet, **kwargs):
        reviews.append(packet)
        return {"verdict": "approve", "findings": [], "reason": "Both obligations corrected"}

    monkeypatch.setattr(grading, "judge", judge)
    gen._run_stage, gen.revise, gen._review = stage, revise, review
    report = await gen.repair(name="Counter")
    assert report["outcome"] == "published", report
    assert len(calls) == len(plans) == len(revisions) == len(reviews) == 1
    failed = plans[0]["grade"]["findings"]
    assert {item["id"] for item in failed} == {"F1", "F2"}
    for item in failed:
        assert item["message"] in revisions[0]["feedback"]
        assert item["message"] in reviews[0]["decision"]["required_behavior"]
        assert item["message"] in reviews[0]["evidence"]["diagnosis.json"]
    assert_public_counter(fixture, fixture.tmp / "repaired-consumer", 2)
    assert len(json.loads((fixture.shared / "evolution/Counter.json").read_text())["revisions"]) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("corrected", [True, False])
async def test_module_helper_scope_is_corrected_before_witness(fixture, monkeypatch, corrected):
    gen, _ = offline(fixture, monkeypatch)
    gen.config = replace(gen.config, output_max_retries=1)
    gen.critique_agent = SimpleNamespace(name="EnvironmentRepairPlanAgent")
    original = gen._run_stage
    attempts, witnesses = [], []
    async def stage(*args, **kwargs):
        gen.context_manager.remember_prompt_contract(kwargs["id"], kwargs["sub_id"], "repair contract")
        result = await original(*args, **kwargs)
        attempts.append(result)
        binding = "_parse_instant" if corrected and len(attempts) > 1 else "Counter._parse_instant"
        result["repair"]["scope"].append(binding)
        return result
    def witness(*args, **kwargs):
        witnesses.append(args)
        return ""
    gen._run_stage = stage
    monkeypatch.setattr(grading, "_witness_problem", witness)
    source = SOURCE.encode() + b'\ndef _parse_instant(value):\n    return value\n'
    diagnosis = parse_grade(verdict(failed=True), "environment", ["Counter"])
    operation = grading._plan(gen, SimpleNamespace(id="binding-correction"), fixture.folder,
        "Counter", source, {}, diagnosis, sub_id="EnvironmentRepairPlanAgent")
    if corrected:
        decision = await operation
        assert decision.regression["scope"] == ["Counter.add", "_parse_instant"]
        assert len(witnesses) == 1
    else:
        with pytest.raises(ModelOutputError, match="module-level binding"):
            await operation
        assert witnesses == []
    assert len(attempts) == 2 and fixture.source_path.read_text() == SOURCE


@pytest.mark.asyncio
async def test_valid_json_text_plan_uses_real_repair_without_correction(fixture, monkeypatch):
    gen, _ = offline(fixture, monkeypatch)
    gen.config = replace(gen.config, output_max_retries=0)
    original = gen._run_stage
    attempts = []
    async def stage(*args, **kwargs):
        result = await original(*args, **kwargs)
        attempts.append(result)
        return {"repair": json.dumps(result["repair"])}
    gen._run_stage = stage
    assert (await gen.repair(name="Counter"))["outcome"] == "published"
    assert len(attempts) == 1 and fixture.source_path.read_text() == FIXED


@pytest.mark.asyncio
async def test_repair_reuses_only_a_source_and_contract_bound_grade(fixture, monkeypatch):
    gen, calls = offline(fixture, monkeypatch)
    report = await gen.grade(name="Counter")
    assert len(calls) == 1
    assert (await gen.repair(name="Counter"))["outcome"] == "published"
    assert len(calls) == 1
    assert json.loads(Path(report["artifact"]).read_text())["status"] == "failed"


@pytest.mark.asyncio
@pytest.mark.parametrize("binding", ["source", "contract"])
async def test_newer_candidate_grade_does_not_hide_matching_baseline(fixture, monkeypatch, binding):
    gen, calls = offline(fixture, monkeypatch)
    baseline = await gen.grade(name="Counter")
    sketch = json.loads((gen.config.sketch_folder / "Counter.json").read_text())
    if binding == "contract":
        sketch = {**sketch, "description": "An unpublished candidate contract"}
    candidate = await grading.grade_source(gen, "Counter", (FIXED if binding == "source" else SOURCE).encode(), sketch)
    assert candidate["artifact"] != baseline["artifact"] and len(calls) == 2
    result = await gen.repair(name="Counter")
    assert result["outcome"] == "published", result
    assert result["baseline_grade"] == baseline["artifact"]
    assert len(calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("earlier_complete", [False, True])
async def test_failed_grade_with_unassessed_rubric_is_not_reused(fixture, monkeypatch, earlier_complete):
    gen, calls = offline(fixture, monkeypatch)
    baseline = await gen.grade(name="Counter") if earlier_complete else None
    complete_judge = grading.judge

    async def partial_judge(_gen, level, packet):
        calls.append(packet)
        raw = verdict(failed=True)
        raw["rubrics"][1].update(status="unassessed", reason="Workflow evidence remains unresolved")
        return parse_grade(raw, level, ["Counter"])

    monkeypatch.setattr(grading, "judge", partial_judge)
    partial = await gen.grade(name="Counter")
    assert partial["status"] == "failed"
    monkeypatch.setattr(grading, "judge", complete_judge)
    result = await gen.repair(name="Counter")
    assert result["outcome"] == "published", result
    assert result["baseline_grade"] != partial["artifact"]
    if baseline:
        assert result["baseline_grade"] == baseline["artifact"]
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_repair_reuses_concrete_gateway_failure_without_certifying_missing_rubrics(fixture, monkeypatch):
    gen, calls = offline(fixture, monkeypatch)

    async def partial_judge(_gen, level, packet):
        calls.append(packet)
        raw = verdict(failed=True)
        raw["rubrics"][-1].update(status="unassessed", reason=grading.GATEWAY_RUBRIC_ERROR)
        report = parse_grade(raw, level, ["Counter"])
        report["errors"] = {"usability": grading.GATEWAY_RUBRIC_ERROR}
        return report

    monkeypatch.setattr(grading, "judge", partial_judge)
    previous = await gen.grade(name="Counter")
    assert previous["status"] == "failed"
    assert not grading.latest_grades(gen.config, ["Counter"])
    result = await gen.repair(name="Counter")
    assert result["outcome"] == "published", result
    assert result["baseline_grade"] == previous["artifact"] and len(calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["unassessed", "missing", "provider"])
async def test_incomplete_judgment_without_failed_findings_cannot_start_repair(fixture, monkeypatch, failure):
    gen, calls = offline(fixture, monkeypatch)

    async def judge(_gen, level, packet):
        calls.append(packet)
        if failure == "provider":
            raise ModelOutputError("Provider output unavailable")
        raw = verdict()
        if failure == "unassessed":
            raw["rubrics"][1].update(status="unassessed", reason="Workflow evidence unresolved")
        else:
            raw["rubrics"].pop()
        return parse_grade(raw, level, ["Counter"], partial=True)

    async def no_stage(*args, **kwargs):
        pytest.fail("An incomplete source judgment cannot reach planning or Code")

    monkeypatch.setattr(grading, "judge", judge)
    gen._run_stage, gen.revise = no_stage, no_stage
    report = await gen.repair(name="Counter")
    assert report["status"] == report["outcome"] == "incomplete"
    assert "No concrete failed rubric finding" in report["reason"]
    assert len(calls) == 1 and "attempts" not in report
    assert fixture.source_path.read_text() == SOURCE
    assert not (fixture.shared / "evolution/Counter.json").exists()
    assert_public_counter(fixture, fixture.tmp / "incomplete-grade-consumer", 3)


@pytest.mark.asyncio
async def test_failed_finding_is_repaired_despite_another_unassessed_rubric(fixture, monkeypatch):
    gen, calls = offline(fixture, monkeypatch)

    async def judge(_gen, level, packet):
        calls.append(packet)
        raw = verdict(failed=True)
        raw["rubrics"][-1].update(status="unassessed", reason="Usability evidence unresolved")
        return parse_grade(raw, level, ["Counter"], partial=True)

    monkeypatch.setattr(grading, "judge", judge)
    report = await gen.repair(name="Counter")
    assert report["outcome"] == "published", report
    assert len(calls) == 1
    assert_public_counter(fixture, fixture.tmp / "partial-grade-consumer", 2)

@pytest.mark.asyncio
async def test_repair_publishes_through_a_symlinked_report_root(fixture, monkeypatch):
    gen, _ = offline(fixture, monkeypatch)
    real, link = fixture.shared / "real-reports", fixture.shared / "linked-reports"
    real.mkdir()
    link.symlink_to(real, target_is_directory=True)
    gen.config = replace(gen.config, report_folder=link)
    report = await gen.repair(name="Counter")
    assert report["outcome"] == "published", report
    assert_public_counter(fixture, fixture.tmp / "symlinked-consumer", 2)


@pytest.mark.asyncio
@pytest.mark.parametrize("binding", ["source_hash", "contract_hash"])
async def test_repair_regrades_mismatched_cached_evidence(fixture, monkeypatch, binding):
    gen, calls = offline(fixture, monkeypatch)
    report = await gen.grade(name="Counter")
    path = Path(report["artifact"])
    report[binding] = "stale"
    path.write_text(json.dumps(report))
    assert (await gen.repair(name="Counter"))["outcome"] == "published"
    assert len(calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("path", [
    ["value"], ["Unknown", "value"], [], "/value", "/Unknown/value", "",
])
async def test_state_witness_path_is_corrected_before_revision(fixture, monkeypatch, path):
    gen, _ = offline(fixture, monkeypatch)
    gen.config = replace(gen.config, output_max_retries=1)
    original = gen._run_stage
    attempts, revisions = [], []
    async def stage(*args, **kwargs):
        gen.context_manager.remember_prompt_contract(kwargs["id"], kwargs["sub_id"], "repair contract")
        result = await original(*args, **kwargs)
        attempts.append(deepcopy(result))
        if len(attempts) == 1:
            result["repair"]["regression"]["assertions"][1]["path"] = path
        return result
    gen._run_stage = stage
    revise = gen.revise
    async def checked_revision(**kwargs):
        revisions.append(kwargs)
        assert len(attempts) == 2
        return await revise(**kwargs)
    gen.revise = checked_revision
    result = await gen.repair(name="Counter")
    assert result["outcome"] == "published", result
    assert len(attempts) == 2 and len(revisions) == 1
    assert fixture.source_path.read_text() == FIXED


@pytest.mark.asyncio
@pytest.mark.parametrize("corrected", [True, False])
async def test_invalid_result_reference_gets_bounded_evolver_plan_correction(fixture, monkeypatch, corrected):
    gen, _ = offline(fixture, monkeypatch)
    gen.config = replace(gen.config, output_max_retries=1)
    original = gen._run_stage
    attempts = []
    async def stage(*args, **kwargs):
        gen.context_manager.remember_prompt_contract(kwargs["id"], kwargs["sub_id"], "repair contract")
        result = await original(*args, **kwargs)
        attempts.append(result)
        if not corrected or len(attempts) == 1:
            result["repair"]["regression"]["calls"][1]["arguments"] = {
                "amount": {"$result": 0, "path": ["missing"]}}
        return result
    gen._run_stage = stage
    result = await gen.repair(name="Counter")
    assert len(attempts) == 2
    if corrected:
        assert result["outcome"] == "published", result
        assert fixture.source_path.read_text() == FIXED
    else:
        assert result["outcome"] == "incomplete" and "Result 0 has no path" in result["reason"]
        assert '{"value": 0}' in result["reason"]
        assert fixture.source_path.read_text() == SOURCE


@pytest.mark.asyncio
@pytest.mark.parametrize("valid_after", [2, None])
async def test_llm_schema_correction_is_bounded_and_closes_session(valid_after):
    from src.gen.rubrics import judge
    prompts, closed, dumped = [], [], []
    async def stage(*args, **kwargs):
        prompts.append(kwargs["build_prompt"]())
        return {"grade": verdict() if len(prompts) == valid_after else {"rubrics": []}}
    async def dump(*args):
        dumped.append(args)
    gen = SimpleNamespace(config=SimpleNamespace(model_alias=lambda alias: "test-model"),
        _load_model=lambda *args, **kwargs: "test-model", agent_model_settings=lambda alias: {},
        _run_stage=stage, dump_log=dump, context_manager=SimpleNamespace(close_session=closed.append))
    if valid_after is None:
        result = await judge(gen, "environment", {"name": "Counter", "members": ["Counter"]})
        assert result["status"] == "incomplete" and result["errors"]
        assert len(prompts) == 2 and "output_errors" in prompts[1]
    else:
        assert (await judge(gen, "environment", {"name": "Counter", "members": ["Counter"]}))["status"] == "passed"
    assert len(closed) == len(dumped) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("interrupt", [False, True])
@pytest.mark.parametrize("retry_saved", [False, True])
async def test_gateway_split_preserves_source_effort_and_completed_verdicts(interrupt, retry_saved):
    from src.gen.rubrics import judge

    class GatewayError(Exception):
        status_code = 502

    prompts = []
    async def stage(*args, **kwargs):
        packet = json.loads(kwargs["build_prompt"]())
        prompts.append(packet)
        if (not retry_saved and len(prompts) == 1) or (interrupt and list(packet["rubrics"]) == ["integrity"]):
            raise GatewayError("upstream unavailable")
        return {"grade": {"rubrics": [row for row in verdict(failed=interrupt)["rubrics"]
                                      if row["id"] in packet["rubrics"]]}}

    async def dump(*args):
        pass

    gen = SimpleNamespace(config=SimpleNamespace(model_alias=lambda _: "test"), _load_model=lambda *a, **kw: "test",
        agent_model_settings=lambda _: {}, _load_model_setting=lambda **kw: pytest.fail("changed grading effort"),
        _run_stage=stage, dump_log=dump, context_manager=SimpleNamespace(close_session=lambda _: None))
    report = await judge(gen, "environment", {"name": "Counter", "members": ["Counter"], "source": "same source"},
                         single_rubrics=retry_saved)
    groups = [["contract"], ["workflow"], ["integrity"], ["usability"]]
    assert report["gateway_rubric_groups"] == groups
    calls = prompts if retry_saved else prompts[1:]
    assert [list(p["rubrics"]) for p in calls] == report["gateway_rubric_groups"]
    assert all(p["source"] == "same source" for p in prompts)
    assert all(list(p) == ["name", "members", "source", "rubrics"] for p in prompts)
    assert report["status"] == ("failed" if interrupt else "passed")
    assert [r["status"] for r in report["rubrics"]] == (
        ["failed", "passed", "unassessed", "passed"] if interrupt else ["passed"] * 4)
    if interrupt:
        row = next(r for r in report["rubrics"] if r["id"] == "integrity")
        assert row["reason"] == report["errors"]["integrity"] and "502" in row["reason"]


def test_retry_starts_with_single_rubrics_only_after_matching_empty_gateway_assessment(tmp_path):
    from src.gen.rubrics import gateway_retry_options

    record = {"artifact": str(tmp_path/"current/grade.json"), "source_hash": "current", "contract_hash": "same",
              "grade_version": 4}
    prior = tmp_path/"previous/grade.json"
    prior.parent.mkdir()
    prior.write_text(json.dumps({**record, "error": "BadGatewayError", "rubrics": []}))
    assert gateway_retry_options(record) == {"single_rubrics": True}
    assert gateway_retry_options({**record, "source_hash": "other"}) == {}
    prior.write_text(json.dumps({**record, "error": "BadGatewayError", "rubrics": [{"status": "failed"}]}))
    assert gateway_retry_options(record) == {}
    prior.write_text(json.dumps({**record, "gateway_rubric_groups": [["contract"], ["workflow"]],
        "rubrics": [{"status": "passed"}, {"status": "unassessed"}]}))
    assert gateway_retry_options(record) == {"single_rubrics": True}
    assert gateway_retry_options({**record, "contract_hash": "changed"}) == {}


@pytest.mark.parametrize("path", [["missing"], "/missing"])
@pytest.mark.parametrize("expected", [None, "boom"])
def test_absent_result_path_never_satisfies_a_witness(fixture, tmp_path, path, expected):
    from src.gen.env_gen.validation import _manager, _witness, regression_opening
    manager = _manager(fixture.folder, "Counter", fixture.source_path, tmp_path, "absence")
    try:
        regression = {"calls": [{"tool": "counter_get", "arguments": {}}],
                      "assertions": [{"target": "result", "call": 0, "path": path, "equals": expected}]}
        assert not _witness(manager, regression, regression_opening(manager, regression))["passed"]
    finally:
        manager.shutdown()


@pytest.mark.asyncio
async def test_environment_maintenance_limits_entire_operation_to_three(fixture, monkeypatch, capsys):
    from scripts.gen import run_envgen
    active, peak, started = 0, 0, 0
    release = asyncio.Event()
    entered = asyncio.Event()
    async def repair(**kwargs):
        nonlocal active, peak, started
        active += 1
        started += 1
        peak = max(peak, active)
        if started == 3:
            entered.set()
        await release.wait()
        active -= 1
        return {"environment": kwargs["name"], "status": "passed"}
    config = fixture.config
    config.environment_config_path.write_text(json.dumps({str(i): {} for i in range(5)}))
    monkeypatch.setattr(run_envgen.EnvGen, "for_evolution", lambda _: SimpleNamespace(repair=repair))
    monkeypatch.setattr(run_envgen, "recorded", lambda *args, **kwargs: nullcontext({}))
    task = asyncio.create_task(run_envgen.run_maintenance(config, None, "repair", 3))
    try:
        await asyncio.wait_for(entered.wait(), 5)
        assert started == active == 3
    finally:
        release.set()
    assert await task == 0 and peak == 3 and started == 5


@pytest.mark.asyncio
@pytest.mark.parametrize("indirect", [False, True])
async def test_standalone_repair_cannot_publish_a_frozen_task_source(fixture, monkeypatch, indirect):
    gen, calls = offline(fixture, monkeypatch)
    frozen = fixture.folder / "envs/Counter.py"
    original = frozen.read_bytes()
    path = frozen
    if indirect:
        path = gen.config.tool_folder / "External.py"
        path.symlink_to(frozen)
    registry = json.loads(fixture.registry.read_text())
    registry["Counter"]["path"] = str(path)
    fixture.registry.write_text(json.dumps(registry))

    # External frozen bindings remain readable for diagnosis, but never become write targets.
    assert (await gen.grade(name="Counter"))["status"] == "failed"
    assert len(calls) == 1
    with pytest.raises(ValueError, match="configured tool folder"):
        await gen.repair(name="Counter")
    assert frozen.read_bytes() == original
    assert fixture.source_path.read_text() == SOURCE
    assert not gen._evolution_path("Counter").exists()


class _RevisionManager:
    instances = []

    def __init__(self, **_kwargs):
        self.registered, self.unregistered, self.clients = [], [], {}
        self._servers = {"Example": {"database_schema": []}}
        self.instances.append(self)

    def register_server(self, env, path):
        self.registered.append((env, path))
        return True

    def unregister_server(self, env):
        self.unregistered.append(env)

    def filter_tools(self, _envs):
        return [{"function": {"name": "example_read", "parameters": {}}}]

    def get_or_create_client(self, client, state):
        self.clients[client] = state or {"Example": {"items": []}}

    def close_client(self, client):
        return self.clients.pop(client, {})

@pytest.fixture
def private_revision_generator(monkeypatch, tmp_path):
    shared = tmp_path / "envs"
    private_revision_generator = object.__new__(EnvGen)
    private_revision_generator.config = EnvGenConfig(
        max_iterations=2, output_max_retries=0,
        log_folder=tmp_path / "task" / "batch" / "logs" / "EnvEvo",
        temp_folder=shared / "temp", research_folder=shared / "research",
        sketch_folder=shared / "sketches", tool_folder=shared / "tools",
        judge_folder=shared / "judges", rejected_folder=shared / "rejected",
        environment_config_path=shared / "registry.json",
    )
    config = private_revision_generator.config
    (config.tool_folder / "Example.py").write_bytes(b"value = 'old'\n")
    (config.sketch_folder / "Example.json").write_text('{"name":"Example"}')
    (config.judge_folder / "Example.json").write_text('{"outcome":"admitted"}')
    config.environment_config_path.write_text('{"Example":{"path":"old.py"}}')
    private_revision_generator.logger = GenLogger(config.log_folder, stage="EnvGen")
    private_revision_generator.context_manager = GenContextManager()
    private_revision_generator.tool_manager = object()
    private_revision_generator.code_agent = SimpleNamespace(name="CodeAgent")
    private_revision_generator.judge_agent = SimpleNamespace(name="JudgeAgent")
    private_revision_generator.template = SimpleNamespace(build_system=lambda *_: "Judge contract")
    _RevisionManager.instances = []
    monkeypatch.setattr(module, "ToolManager", _RevisionManager)
    monkeypatch.setattr(module, "validate_env_file", lambda *_a, **_k: None)
    monkeypatch.setattr(module, "validate_authoring_compatibility", lambda *_: None)
    monkeypatch.setattr(module, "run_checks", lambda *_: [])

    async def stage(_agent, *, id, context, **_kwargs):
        context.code_path.write_text("value = 'new'\n", encoding="utf-8")
        private_revision_generator.logger.add_log(id, "CodeAgent", {"revision": True})

    async def judge(_context, **_kwargs):
        pytest.fail("A revision is admitted by its caller's validation, never a Judge")

    private_revision_generator._run_stage = stage
    private_revision_generator._judge_one = judge
    private_revision_generator.terminate = lambda *_a, **_k: pytest.fail("revise must never publish")
    return private_revision_generator

def _revise_private(private_revision_generator, tmp_path, **overrides):
    arguments = dict(
        env_name="Example", source=b"value = 'old'\n",
        sketch={"name": "Example", "tools": []}, feedback="Fix the observable value.",
        staging_folder=tmp_path / "staging", guidelines=["Return the corrected value."],
    )
    arguments.update(overrides)
    return asyncio.run(private_revision_generator.revise(**arguments))

def _private_revision_files(private_revision_generator):
    return {path: path.read_bytes() for path in private_revision_generator.config.tool_folder.parent.rglob("*") if path.is_file()}

CATALOG_SOURCE = '''from pydantic import BaseModel
from src.utils.decorator import tool

class State(BaseModel):
    value: int = 0

DATABASE_SCHEMA = [State]

class Counter:
    def __init__(self, config):
        self.config = State(**config)

    @tool
    def add(self, amount: int) -> dict:
        """Increment the counter.

        Args:
            amount: Increment to apply.
        """
        self.config.value += amount + 1
        return {"value": self.config.value}

TOOL_CLASS = Counter
'''

CATALOG_REVISED = CATALOG_SOURCE.replace("amount + 1", "amount").replace("TOOL_CLASS = Counter", '''
    @tool
    def inspect(self) -> dict:
        """Read the counter."""
        return {"value": self.config.value}

TOOL_CLASS = Counter''')

def _catalog_setup(tmp_path):
    shared = tmp_path / "library"
    private_revision_generator = EnvGen.__new__(EnvGen)
    private_revision_generator.config = EnvGenConfig(
        temp_folder=tmp_path / "temp", log_folder=tmp_path / "logs",
        tool_folder=shared / "tools", sketch_folder=shared / "sketches",
        research_folder=shared / "research", judge_folder=shared / "judges",
        environment_config_path=tmp_path / "registry.json",
        ecosystem_config_path=tmp_path / "ecosystems.json",
    )
    private_revision_generator.logger = GenLogger(private_revision_generator.config.log_folder, "EnvEvo")
    private_revision_generator.context_manager = GenContextManager()
    private_revision_generator.code_agent = SimpleNamespace(name="CodeAgent")
    private_revision_generator.revision_only = True
    private_revision_generator.tool_manager = None

    async def dump_log(*_args):
        pass

    private_revision_generator.dump_log = dump_log
    source = shared / "tools" / "Counter.py"
    source.write_text(CATALOG_SOURCE)
    # A saved sketch can already contain stale tools/parameter names.
    sketch = {"name": "Counter", "tools": [
        {"name": "add", "behavior": "Increment by amount; reject negatives.",
         "parameters": [{"name": "old_amount", "type": "integer"}]},
        {"name": "obsolete", "behavior": "An obsolete catalog entry."},
    ]}
    (shared / "sketches" / "Counter.json").write_text(json.dumps(sketch))
    private_revision_generator.config.environment_config_path.write_text(json.dumps({"Counter": {
        "path": str(source), "code_sha256": hashlib.sha256(CATALOG_SOURCE.encode()).hexdigest()}}))
    folder = tmp_path / "batch"
    (folder / "envs").mkdir(parents=True)
    (folder / "envs" / "Counter.py").write_text(CATALOG_SOURCE)
    (folder / "run.json").write_text("{}")
    return private_revision_generator, folder, sketch

class TestPrivateRevision:
    def test_code_edits_last_candidate_while_original_stays_the_baseline(self, private_revision_generator, tmp_path):
        baseline, candidate, corrected = b"value = 'old'\n", b"value = 'partial'\n", b"value = 'corrected'\n"
        async def stage(_agent, *, context, **_kwargs):
            assert context.code.encode() == context.code_path.read_bytes() == candidate
            assert context.baseline_code.encode() == baseline
            context.code_path.write_bytes(corrected)
        private_revision_generator._run_stage = stage
        result = _revise_private(private_revision_generator, tmp_path, source=baseline, starting_source=candidate)
        assert result.admission["admitted"] and result.source == corrected

    def test_admitted_revision_is_returned_without_publishing_and_cleans_private_runtime(self, private_revision_generator, tmp_path):
        originals = _private_revision_files(private_revision_generator)
        config, manager, contexts = private_revision_generator.config, private_revision_generator.tool_manager, private_revision_generator.context_manager
        result = _revise_private(private_revision_generator, tmp_path)

        assert isinstance(result, CandidateRevision)
        assert result.env_name == "Example" and result.source == b"value = 'new'\n"
        assert result.admission["admitted"] is True and result.admission["registered"] is False
        assert result.admission["outcome"] == "admitted"
        assert result.admission["code_sha256"] == hashlib.sha256(result.source).hexdigest()
        assert _private_revision_files(private_revision_generator) == originals
        assert private_revision_generator.config is config and private_revision_generator.tool_manager is manager and private_revision_generator.context_manager is contexts
        private = _RevisionManager.instances[0]
        # Once after reading the frozen interface, once at cleanup
        assert private.unregistered == ["Example", "Example"] and private.clients == {}
        assert Path(private.registered[0][1]).is_relative_to(tmp_path / "staging")
        assert not list((tmp_path / "staging").rglob("*.py"))
        assert not config.rejected_folder.exists()
        logs = list(config.log_folder.glob("*.json"))
        assert len(logs) == 1 and "revision" in logs[0].name
        assert json.loads(logs[0].read_text())["CodeAgent"] == [{"revision": True}]

    def test_scope_bounce_keeps_original_witness_and_restoration_source_before_loading(self, private_revision_generator, monkeypatch, tmp_path):
        baseline = b"value = 'old'\nKEEP = 'untouched'\n"
        wrong = b"value = 'new'\nKEEP = 'changed'\n"
        fixed = b"value = 'new'\nKEEP = 'untouched'\n"
        instruction = 'Correct value; witness: example_read returns {"value": "new"}.'
        report = "The documented example_read response uses the corrected value and preserves KEEP."
        sketch = {"name": "Example", "tools": [], "entities": [
            {"name": "Record", "lifecycle": "Retire the old contribution before replacement."}]}
        prompts, loaded, checked = [], [], []
        set_prompt = GenContextManager.set_prompt

        def remember_prompt(manager, id, sub_id, new_prompt):
            prompts.append(new_prompt)
            set_prompt(manager, id, sub_id, new_prompt)

        def load(_env, path, **_kwargs):
            loaded.append(Path(path).read_bytes())

        async def stage(_agent, *, context, **_kwargs):
            assert context.revision_instruction == instruction
            assert context.baseline_code.encode() == baseline
            context.code_path.write_bytes(wrong if len(prompts) == 1 else fixed)

        monkeypatch.setattr(GenContextManager, "set_prompt", remember_prompt)
        monkeypatch.setattr(module, "validate_env_file", load)
        monkeypatch.setattr(module, "run_checks", lambda *_: checked.append(True) or [])
        private_revision_generator._run_stage = stage
        result = _revise_private(private_revision_generator, tmp_path, source=baseline, feedback=instruction, research_report=report, sketch=sketch,
                        scope={"value"}, scope_exact=True)

        assert result.admission["admitted"] and result.source == fixed
        assert len(prompts) == 2
        # Only the corrected candidate reaches import, registration and runtime probes.
        assert loaded == [fixed] and checked == [True]
        assert len(_RevisionManager.instances[0].registered) == 2

    def test_revision_factory_cannot_generate_or_construct_runtime(self, private_revision_generator, monkeypatch):
        private_revision_generator.config.agent_settings = {
            role: {"model": role} for role in ("research", "draft", "code", "judge", "critique", "review")
        }

        def model(_self, name, **_kwargs):
            return name

        monkeypatch.setattr(EnvGen, "_load_model", model)
        monkeypatch.setattr(module, "Agent", lambda **kwargs: SimpleNamespace(**kwargs))
        monkeypatch.setattr(module, "ToolManager", lambda **_kwargs: pytest.fail("The factory must not load a runtime"))
        editor = EnvGen.for_evolution(private_revision_generator.config)

        assert editor.tool_manager is None
        with pytest.raises(RuntimeError, match="revision-only"):
            asyncio.run(editor.gen())

    def test_checker_exception_blocks_admission(self, private_revision_generator, monkeypatch, tmp_path, checker="run_checks"):
        originals = _private_revision_files(private_revision_generator)

        def unavailable(*_args):
            raise RuntimeError("Required validation could not execute")

        monkeypatch.setattr(module, checker, unavailable)
        result = _revise_private(private_revision_generator, tmp_path)
        assert result.admission["admitted"] is False
        assert result.admission["outcome"] == "aborted"
        assert "Required validation could not execute" in result.admission["reason"]
        assert _private_revision_files(private_revision_generator) == originals
        assert _RevisionManager.instances[0].unregistered == ["Example", "Example"]
        assert not list((tmp_path / "staging").rglob("*.py"))

    def test_uncleared_prejudge_findings_cannot_be_overridden_by_judge_pass(self, private_revision_generator, monkeypatch, tmp_path):
        monkeypatch.setattr(module, "run_checks", lambda *_: ["A rejected call changes state"])
        result = _revise_private(private_revision_generator, tmp_path)
        assert result.admission["admitted"] is False
        assert result.admission["check_findings"] == ["A rejected call changes state"]

    def test_unchanged_source_is_not_an_admitted_evolution(self, private_revision_generator, tmp_path):
        async def no_change(_agent, *, context, **_kwargs):
            context.code_path.write_text(context.code)

        async def nudge(*_args, **_kwargs):
            return None

        async def log(**_kwargs):
            return {}

        private_revision_generator._run_stage, private_revision_generator._run_agent, private_revision_generator.log = no_change, nudge, log
        result = _revise_private(private_revision_generator, tmp_path)
        assert result.source == b"value = 'old'\n"
        assert not result.admission["admitted"] and result.admission["outcome"] == "unchanged"

    @pytest.mark.parametrize("overrides, error", [
        ({"env_name": "../Example"}, ValueError),
        ({"source": "source string"}, TypeError),
        ({"sketch": {"name": "Other"}}, ValueError),
        ({"feedback": ""}, ValueError),
        ({"guidelines": [""]}, ValueError),
    ])
    def test_invalid_revision_inputs_do_not_create_runtime(self, private_revision_generator, tmp_path, overrides, error):
        with pytest.raises(error):
            _revise_private(private_revision_generator, tmp_path, **overrides)
        assert not (tmp_path / "staging").exists()
        assert _RevisionManager.instances == []

    @pytest.mark.parametrize("baseline,old,new,binding", [
        (b"from math import sqrt\nvalue = 'old'\n", b"import sqrt", b"import floor as sqrt", "sqrt"),
        (b"class Example:\n    RATE = LIMIT = 2\n", b"LIMIT = 2", b"LIMIT = 2\n    LIMIT = 3", "Example.LIMIT"),
    ])
    def test_binding_revisions_block_the_real_revision_path(self, private_revision_generator, tmp_path, baseline, old, new, binding):
        edits = iter(range(3))

        async def stage(_agent, *, context, **_kwargs):
            context.code_path.write_bytes(baseline.replace(old, new)
                                          + f"# candidate {next(edits)}\n".encode())

        private_revision_generator._run_stage = stage
        originals = _private_revision_files(private_revision_generator)
        result = _revise_private(private_revision_generator, tmp_path, source=baseline, scope=set(), additive=True)
        assert not result.admission["admitted"] and binding in result.admission["reason"]
        assert _private_revision_files(private_revision_generator) == originals

    @pytest.mark.parametrize("additive", [False, True])
    def test_only_an_additive_revision_may_add_tools(self, private_revision_generator, monkeypatch, tmp_path, additive):
        contracts = iter([{"tools": {"example_read": {}}, "state": []}])
        monkeypatch.setattr(module, "public_contract",
                            lambda *_: next(contracts, {"tools": {"example_read": {}, "example_list": {}}, "state": []}))
        edits = iter(range(10))

        async def stage(_agent, *, id, context, **_kwargs):
            context.code_path.write_text(f"value = 'new{next(edits)}'\n", encoding="utf-8")

        private_revision_generator._run_stage = stage
        result = _revise_private(private_revision_generator, tmp_path, additive=additive)
        assert result.admission["admitted"] is additive

    def test_revision_reconciles_runtime_tools_and_parameters_without_rewriting_draft(self, tmp_path, monkeypatch):
        private_revision_generator, _folder, sketch = _catalog_setup(tmp_path)
        original = deepcopy(sketch)

        async def drive(worker, context):
            context.code = CATALOG_REVISED
            context.code_path.write_text(CATALOG_REVISED)
            assert worker.tool_manager.register_server("Counter", str(context.code_path))
            context.state = EnvGenState.Terminated

        monkeypatch.setattr(EnvGen, "_drive", drive)
        candidate = asyncio.run(private_revision_generator.revise(
            env_name="Counter", source=CATALOG_SOURCE.encode(), sketch=sketch,
            feedback="Correct the increment and expose a read.", staging_folder=tmp_path / "staging",
            additive=True,
        ))

        assert candidate.admission["admitted"], candidate.admission
        tools = {tool["name"]: tool for tool in candidate.sketch["tools"]}
        assert set(tools) == {"add", "inspect"}
        assert tools["add"]["parameters"][0]["name"] == "amount"
        assert tools["add"]["parameters"][0]["required"] is True
        assert tools["add"]["behavior"] == original["tools"][0]["behavior"]
        assert sketch == original
        # revise() still publishes nothing.
        assert (private_revision_generator.config.sketch_folder / "Counter.json").read_text() == json.dumps(original)

    @pytest.mark.parametrize("failure", [False, True])
    def test_evolution_commits_or_rolls_back_the_reconciled_catalog_with_source(self, tmp_path, monkeypatch, failure):
        private_revision_generator, folder, sketch = _catalog_setup(tmp_path)
        _, entries, baselines = private_revision_generator._shared_environments(folder)
        published = {**sketch, "tools": [
            {"name": "add", "behavior": sketch["tools"][0]["behavior"],
             "parameters": [{"name": "amount", "type": "integer", "required": True}]},
            {"name": "inspect", "parameters": []},
        ]}
        candidate = CandidateRevision("Counter", CATALOG_REVISED.encode(), published, {"admitted": True})
        source_path = private_revision_generator.config.tool_folder / "Counter.py"
        sketch_path = private_revision_generator.config.sketch_folder / "Counter.json"
        original_sketch = sketch_path.read_bytes()
        original_registry = private_revision_generator.config.environment_config_path.read_bytes()
        judge_path = private_revision_generator.config.judge_folder / "Counter.json"
        from src.gen.env_gen.consumers import capture_consumers, validate_consumers
        snapshot = capture_consumers(private_revision_generator.config, ["Counter"])
        consumers = asyncio.run(validate_consumers(private_revision_generator, snapshot, {"Counter": {
            "source": candidate.source, "sketch": candidate.sketch, "admission": candidate.admission}},
            folder / "reports/consumers"))
        if failure:
            real_atomic = library.atomic_bytes

            def fail_judge(path, value):
                if path == judge_path and not getattr(fail_judge, "failed", False):
                    fail_judge.failed = True
                    raise OSError("injected judge write failure")
                return real_atomic(path, value)

            monkeypatch.setattr(library, "atomic_bytes", fail_judge)

        def publish():
            return private_revision_generator._publish_revision(
                folder, "Counter", CATALOG_SOURCE.encode(), entries["Counter"], baselines["Counter"], candidate,
                {"passed": True}, EvolutionDecision("extend", "Counter", "Expose the read"),
                consumer_snapshot=snapshot, consumer_validation=consumers,
            )

        if failure:
            with pytest.raises(OSError, match="injected judge write failure"):
                publish()
            assert source_path.read_bytes() == CATALOG_SOURCE.encode()
            assert sketch_path.read_bytes() == original_sketch
            assert private_revision_generator.config.environment_config_path.read_bytes() == original_registry
            assert not judge_path.exists()
            assert not library.pending_receipt(private_revision_generator.config.tool_folder).exists()
        else:
            result = publish()
            assert result.outcome == "published", result
            assert source_path.read_bytes() == CATALOG_REVISED.encode()
            assert json.loads(sketch_path.read_bytes()) == published
            assert (folder / "envs" / "Counter.py").read_text() == CATALOG_SOURCE

    def test_exact_schema_delta_matches_native_requiredness_change(self, tmp_path):
        from src.gen.env_gen.checks import contract_drift, public_contract
        from src.tools.tool_manager import ToolManager
        from src.utils.tool_result import is_tool_error

        sources = [CATALOG_SOURCE, CATALOG_SOURCE.replace("amount: int", "amount: int = 0").replace("amount + 1", "amount")]
        contracts, results = [], []
        for index, source in enumerate(sources):
            path = tmp_path / f"counter_{index}.py"
            path.write_text(source)
            manager = ToolManager(builtin_config_path="")
            try:
                assert manager.register_server("Counter", str(path))
                contracts.append(public_contract(manager, "Counter"))
                manager.get_or_create_client("Counter-contract", {})
                results.append(manager.call_tool("Counter-contract", "counter_add", {}))
                manager.close_client("Counter-contract")
            finally:
                manager.shutdown()

        assert is_tool_error(results[0]) and not is_tool_error(results[1])
        before, after = contracts
        delta = [{"path": ["tools", "counter_add", "required"], "before_present": True,
                  "before": before["tools"]["counter_add"]["required"],
                  "after_present": "required" in after["tools"]["counter_add"],
                  "after": after["tools"]["counter_add"].get("required")}]
        wrong = deepcopy(delta)
        wrong[0].update(after_present=True, after=["amount"])
        assert contract_drift(before, after)
        assert contract_drift(before, after, schema_delta=wrong)
        assert not contract_drift(before, after, schema_delta=delta)

class TestGradeRefinement:
    @pytest.mark.asyncio
    async def test_grade_retries_only_invalid_rubric_and_keeps_failed_evidence(self):
        prompts = []
        first = verdict(failed=True)
        first["rubrics"][-1]["reason"] = ""

        async def stage(*args, **kwargs):
            packet = json.loads(kwargs["build_prompt"]())
            prompts.append(packet)
            return {"grade": first if len(prompts) == 1 else {"rubrics": [verdict()["rubrics"][-1]]}}

        async def dump(*args):
            pass

        gen = SimpleNamespace(config=SimpleNamespace(model_alias=lambda alias: "test"),
            _load_model=lambda *args, **kwargs: "test", agent_model_settings=lambda alias: {},
            _run_stage=stage, dump_log=dump, context_manager=SimpleNamespace(close_session=lambda _: None))
        report = await judge(gen, "environment", {"name": "Counter", "members": ["Counter"]})
        assert report["status"] == "failed" and len(report["findings"]) == 1
        assert report["findings"][0]["rubric"] == "contract"
        assert set(prompts[1]["rubrics"]) == {"usability"}
        assert "errors" not in report and len(prompts) == 2

    @pytest.mark.asyncio
    async def test_grade_keeps_valid_failure_when_correction_is_unparseable(self):
        first = verdict(failed=True)
        first["rubrics"][-1]["reason"] = ""
        calls = []

        async def stage(*args, **kwargs):
            calls.append(kwargs)
            return {"grade": first if len(calls) == 1 else None}

        async def dump(*args):
            pass

        gen = SimpleNamespace(config=SimpleNamespace(model_alias=lambda alias: "test"),
            _load_model=lambda *args, **kwargs: "test", agent_model_settings=lambda alias: {},
            _run_stage=stage, dump_log=dump, context_manager=SimpleNamespace(close_session=lambda _: None))
        report = await judge(gen, "environment", {"name": "Counter", "members": ["Counter"]})
        assert report["status"] == "failed" and report["errors"]
        assert len(report["findings"]) == 1 and report["rubrics"][-1]["status"] == "unassessed"

    @pytest.mark.asyncio
    async def test_complete_rubrics_survive_a_foreign_row_without_a_second_request(self):
        first = verdict()
        first["rubrics"].append({"id": "extra", "status": "passed", "reason": "Not a supplied rubric"})
        calls = []

        async def stage(*args, **kwargs):
            calls.append(kwargs)
            if len(calls) > 1:
                raise RuntimeError("Provider unavailable")
            return {"grade": first}

        async def dump(*args):
            pass

        gen = SimpleNamespace(config=SimpleNamespace(model_alias=lambda alias: "test"),
            _load_model=lambda *args, **kwargs: "test", agent_model_settings=lambda alias: {},
            _run_stage=stage, dump_log=dump, context_manager=SimpleNamespace(close_session=lambda _: None))
        report = await judge(gen, "environment", {"name": "Counter", "members": ["Counter"]})
        assert report["status"] == "passed" and "errors" not in report and len(calls) == 1

    @pytest.mark.parametrize("mutation", ["duplicate", "foreign", "missing"])
    def test_partial_parsing_never_certifies_invalid_envelope(self, mutation):
        raw = verdict()
        if mutation == "duplicate":
            raw["rubrics"].append(deepcopy(raw["rubrics"][0]))
        elif mutation == "foreign":
            raw["rubrics"].append({"id": "unknown"})
        else:
            raw["rubrics"].pop()
        report = parse_grade(raw, "environment", ["Counter"], partial=True)
        assert report["status"] == "incomplete" and report["errors"]

    def test_grade_normalizes_single_citation_without_mutating_model_output(self):
        raw = verdict(failed=True)
        citation = raw["rubrics"][0]["findings"][0]["evidence"][0]
        raw["rubrics"][0]["findings"][0]["evidence"] = citation
        report = parse_grade(raw, "environment", ["Counter"])
        assert report["status"] == "failed"
        assert report["findings"][0]["evidence"] == [citation]
        assert raw["rubrics"][0]["findings"][0]["evidence"] == citation
        assert "errors" not in report

    @pytest.mark.parametrize("citation", ["", "  ", None, [], [""]])
    def test_grade_still_rejects_missing_citation(self, citation):
        raw = verdict(failed=True)
        raw["rubrics"][0]["findings"][0]["evidence"] = citation
        report = parse_grade(raw, "environment", ["Counter"], partial=True)
        assert report["status"] == "incomplete"
        assert "contract" in report["errors"] and not report["findings"]

    @pytest.mark.asyncio
    @pytest.mark.parametrize("effort, recovered_effort", [
        ("high", "low"), ("xhigh", "low"), ("medium", "low"), ("low", "low"), ("none", "none"),
    ])
    async def test_grade_correction_reduces_budget_without_increasing_effort(self, effort, recovered_effort):
        from agents import ModelSettings
        calls, settings = [], []

        async def stage(*args, **kwargs):
            calls.append(kwargs)
            return {"grade": {"rubrics": []} if len(calls) == 1 else verdict()}

        async def dump(*args):
            pass

        def configure(**kwargs):
            settings.append(kwargs)
            return ModelSettings(max_tokens=kwargs["max_tokens"])

        gen = SimpleNamespace(config=SimpleNamespace(model_alias=lambda alias: "test",
            agent_settings={}, reasoning_effort=effort), _load_model=lambda *args, **kwargs: "test",
            agent_model_settings=lambda alias: ModelSettings(max_tokens=65536), _load_model_setting=configure,
            _run_stage=stage, dump_log=dump, context_manager=SimpleNamespace(close_session=lambda _: None))
        assert (await judge(gen, "environment", {"name": "Counter", "members": ["Counter"]}))["status"] == "passed"
        assert settings == [{"effort": recovered_effort, "max_tokens": 32768}]

    @pytest.mark.asyncio
    async def test_incomplete_code_admission_never_triggers_another_rewrite(self, fixture, monkeypatch):
        gen, _ = offline(fixture, monkeypatch)
        gen.config = replace(gen.config, max_evolve_repairs=3)
        calls = []

        async def revise(**kwargs):
            calls.append(kwargs)
            return replace(fixture.candidate, admission={
                "admitted": False, "incomplete": True, "outcome": "aborted", "reason": "No provider output"})

        gen.revise = revise
        report = await gen.repair(name="Counter")
        assert report["status"] == report["outcome"] == "incomplete"
        assert len(calls) == len(report["attempts"]) == 1 and fixture.source_path.read_text() == SOURCE

    @pytest.mark.asyncio
    async def test_simplified_repair_plan_derives_behavior_contract(self, fixture, monkeypatch):
        gen, _ = offline(fixture, monkeypatch)
        stage = gen._run_stage

        async def simplified(*args, **kwargs):
            output = await stage(*args, **kwargs)
            for key in ("required_behavior", "preserve"):
                output["repair"].pop(key)
            return output


        gen._run_stage = simplified
        assert (await gen.repair(name="Counter"))["outcome"] == "published"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("reason, outcome", [("", "incomplete"), ("No public witness for this conflict", "refused")])
    async def test_blocked_plan_requires_a_concrete_reason(self, fixture, monkeypatch, reason, outcome):
        gen, _ = offline(fixture, monkeypatch)

        async def blocked(*args, **kwargs):
            return {"repair": {"blocked": reason}}

        async def no_revision(**kwargs):
            pytest.fail("An unsupported or invalid plan cannot start Code")

        gen._run_stage, gen.revise = blocked, no_revision
        report = await gen.repair(name="Counter")
        assert report["outcome"] == outcome and fixture.source_path.read_text() == SOURCE

    @pytest.mark.asyncio
    async def test_repair_review_receives_frozen_diagnosis_research_and_shared_contract(self, fixture, monkeypatch):
        gen, _ = offline(fixture, monkeypatch)
        ecosystem = fixture.tmp / "configs/ecosystems.json"
        ecosystem.write_text(json.dumps({"Linked": {
            "description": "An independent counter operator", "keywords": ["counter"],
            "environments": {"Counter": "Local operator"}, "facts": "Do not accept negative increments"}}))
        gen.config = replace(gen.config, evolve_review=True, ecosystem_config_path=ecosystem)
        research = "# Counter\nRule: refuse negative increments without writes."
        (gen.config.research_folder / "Counter.md").write_text(research)
        seen = []

        async def review(context, packet, **kwargs):
            seen.append(packet)
            return {"verdict": "approve", "findings": [], "reason": "Behavior preserved"}

        gen._review = review
        result = await gen.repair(name="Counter")
        assert result["outcome"] == "published"
        assert seen[0]["research"] == research
        assert "Increment adds one too much" in seen[0]["evidence"]["diagnosis.json"]
        assert seen[0]["shared_contracts"]["Linked"]["facts"] == "Do not accept negative increments"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("owner,expected_plans", [("critique", 2), ("code", 1)])
    async def test_review_owner_routes_bounded_correction(self, fixture, monkeypatch, owner, expected_plans):
        gen, _ = offline(fixture, monkeypatch)
        gen.config = replace(gen.config, evolve_review=True, max_evolve_repairs=1)
        calls = []
        plans = []
        edits = []
        original_code = gen.revise
        async def code(**kwargs):
            edits.append((kwargs["source"], kwargs["starting_source"]))
            return await original_code(**kwargs)
        gen.revise = code
        original_stage = gen._run_stage
        async def stage(*args, **kwargs):
            plans.append(kwargs["sub_id"])
            return await original_stage(*args, **kwargs)
        gen._run_stage = stage

        async def review(*args, **kwargs):
            calls.append(kwargs)
            return {"verdict": "reject", "owner": owner, "reason": "Unresolved defect",
                    "findings": [{"claim": "Original behavior is required", "cite": "sketch", "blocking": True}]}

        gen._review = review
        result = await gen.repair(name="Counter")
        assert result["outcome"] == "rejected" and len(result["attempts"]) == len(calls) == 2
        assert len(plans) == expected_plans
        assert edits == [(SOURCE.encode(), None), (SOURCE.encode(), FIXED.encode())]
        assert fixture.source_path.read_text() == SOURCE

    @pytest.mark.asyncio
    async def test_published_local_witness_blocks_later_collateral_regression(self, fixture, monkeypatch):
        gen, _ = offline(fixture, monkeypatch)
        assert (await gen.repair(name="Counter"))["outcome"] == "published"
        history = json.loads(gen._evolution_path("Counter").read_text())
        saved = history["revisions"][-1]["regression"]
        source = FIXED.replace(
            '"""Read the current counter without mutation."""\n        return {"value": self.config.value}',
            '"""Read the current counter without mutation."""\n        return {"value": self.config.value + 1}')
        assert source != FIXED
        candidate = CandidateRevision("Counter", source.encode(), fixture.sketch, {"admitted": True})
        decision = deepcopy(fixture.decision)
        decision.regression["scope"].append("Counter.get")
        staging = fixture.tmp / "preservation"
        staging.mkdir()
        report = validate_candidate(fixture.folder, "Counter", SOURCE.encode(), candidate, decision, staging, [],
                                    regressions=[saved, saved])
        assert report["checks"]["regression"] == "passed"
        assert report["passed"] is False and report["failure_stage"] == "preservation"



@pytest.mark.parametrize("mode", ["seed", "advance"])
def test_scoped_authoring_witness_replays_approved_and_refused_edits(tmp_path, mode):
    from src.gen.env_gen.evolve import local_regression
    from src.gen.env_gen.validation import _witness
    from src.tools.tool_manager import ToolManager

    def edit(value):
        return {"tool": "author_apply_changes", "mode": mode, "arguments": {"edits": [
            {"env": "Counter", "op": "replace", "path": "/value", "value": value}]}}
    regression = {"authoring_member": "Counter", "calls": [edit(2), edit(-1), {"tool": "counter_get", "arguments": {}}],
                  "assertions": [{"target": "result", "call": 0, "path": ["applied"], "equals": True, "preserve": True},
                                 {"target": "result", "call": 1, "path": ["applied"], "equals": False},
                                 {"target": "result", "call": 2, "path": ["value"], "equals": 2}]}
    assert local_regression("Counter", regression) == regression
    for fixed in (False, True):
        manager = ToolManager(builtin_config_path="")
        try:
            path = tmp_path / "Counter.py"
            source = SOURCE + '\nAUTHORING_POLICY = {"seed":["/value"],"advance":["/value"]}\n'
            if fixed:
                source += 'def validate_authoring(before, after, mode):\n    if after["value"] < 0: raise ValueError("negative")\n'
            path.write_text(source)
            assert manager.register_server("Counter", str(path))
            result = _witness(manager, regression, {"Counter": manager.default_world("Counter")})
            assert result["passed"] is fixed and result["assertions"][0]
        finally:
            manager.shutdown()


def test_authoring_upsert_witness_requires_separate_key():
    from src.gen.env_gen.validation import witness_spec

    edit = {"env": "Counter", "op": "upsert", "path": "/records/R1", "value": {"id": "R1"}}
    call = {"tool": "author_apply_changes", "mode": "seed", "arguments": {"edits": [edit]}}
    case = {"authoring_member": "Counter", "calls": [call], "assertions": [
        {"target": "result", "call": 0, "path": ["applied"], "equals": False}]}
    with pytest.raises(ValueError, match="separate row key"):
        witness_spec(case, members=["Counter"], new_plan=True)
    witness_spec(case, members=["Counter"])  # 已保存的回放沿用当时的请求形状。
    edit.update(path="/records", key="R1")
    witness_spec(case, members=["Counter"], new_plan=True)


@pytest.mark.parametrize("counter_assertion,widen,expected", [(True, False, True), (False, False, False),
                                                            (True, True, False)])
def test_counter_offset_repair_requires_its_own_witness_and_fixed_permissions(fixture, counter_assertion, widen, expected):
    baseline = FIXED.replace("value: int = 0", 'value: int = 0\n    seq: int = 0\n    rows: dict = {}')
    baseline = baseline.replace("self.config.value += amount", 'self.config.rows["R1"] = {"id": "R1"}\n'
                                '        self.config.seq = 1\n        self.config.value += amount + 1')
    baseline += ('\nAUTHORING_POLICY = {"seed":["/value"], "advance":[], "collections":'
                 '{"/rows":{"key":"id", "counter":"/seq", "counter_prefix":"R"}}}\n')
    candidate = baseline.replace('"counter_prefix":"R"', '"counter_prefix":"R", "counter_offset":0')
    candidate = candidate.replace("self.config.value += amount + 1", "self.config.value += amount")
    if widen:
        candidate = candidate.replace('"advance":[]', '"advance":["/value"]')
    decision = deepcopy(fixture.decision)
    regression = decision.regression
    regression.update(scope=["Counter.add", "AUTHORING_POLICY"], authoring_member="Counter")
    regression["calls"].append({"tool": "author_apply_changes", "mode": "seed", "arguments": {"edits": [
        {"env": "Counter", "op": "replace", "path": "/value", "value": 2}]}})
    if counter_assertion:
        regression["assertions"].append({"target": "state", "path": ["Counter", "seq"], "equals": 1})
    staging = fixture.tmp / "offset"
    staging.mkdir()
    report = validate_candidate(fixture.folder, "Counter", baseline.encode(),
                                replace(fixture.candidate, source=candidate.encode()), decision, staging, [])
    assert report["passed"] is expected, report
    if not expected:
        assert ("permissions" if widen else "state assertion on each counter") in report["reason"]


def test_counter_proof_can_extend_only_the_unchanged_authoring_witness(fixture):
    from dataclasses import asdict
    from src.gen.env_gen.evolve import parse_decision

    previous = deepcopy(fixture.decision)
    previous.regression["authoring_member"] = "Counter"
    previous.regression["calls"].append({"tool": "author_apply_changes", "mode": "seed", "arguments": {"edits": [
        {"env": "Counter", "op": "replace", "path": "/value", "value": 2}]}})
    amended = asdict(previous)
    amended["regression"]["scope"].append("AUTHORING_POLICY")
    amended["regression"]["assertions"].append({"target": "state", "path": ["Counter", "seq"], "equals": 1})
    existing = (SOURCE + '\nAUTHORING_POLICY = {"seed": ["/value"], "advance": []}\n').encode()
    def parse():
        return parse_decision(amended, fixture.folder, {"Counter": existing}, ("repair",),
                              previous=previous, allow_authoring=True)
    assert parse().regression == amended["regression"]
    amended["regression"]["assertions"][0]["equals"] = 3
    with pytest.raises(ModelOutputValidationError, match="validation correction"):
        parse()


@pytest.mark.asyncio
@pytest.mark.parametrize("changed_permissions", [False, True])
async def test_standalone_repair_publishes_authoring_only_correction(fixture, monkeypatch, changed_permissions):
    gen, _ = offline(fixture, monkeypatch)
    gen.config = replace(gen.config, max_evolve_repairs=int(changed_permissions))
    policy = '\nAUTHORING_POLICY = {"seed":["/value"],"advance":["/value"]}\n'
    baseline = FIXED + policy + 'def validate_authoring(before, after, mode):\n    pass\n'
    corrected = baseline.replace('    pass\n', '    if after["value"] < 0: raise ValueError("negative")\n')
    fixture.source_path.write_text(baseline)
    registry = json.loads(fixture.config.environment_config_path.read_text())
    registry["Counter"]["code_sha256"] = hashlib.sha256(baseline.encode()).hexdigest()
    fixture.config.environment_config_path.write_text(json.dumps(registry))

    async def judge(_gen, level, packet):
        rows = verdict(failed=True)
        rows["rubrics"][0]["findings"][0].update(message="Negative authored counters must be rejected",
                                                  scope=["validate_authoring"])
        return parse_grade(rows, level, ["Counter"])

    plans = []
    async def stage(*args, **kwargs):
        plans.append(kwargs["sub_id"])
        assert '"env":"Counter"' in args[0].instructions
        def edit(value):
            return {"tool": "author_apply_changes", "mode": "seed", "arguments": {"edits": [
                {"env": "Counter", "op": "replace", "path": "/value", "value": value}]}}
        return {"repair": {"reason": "Reject negative authored counters", "scope": ["validate_authoring"],
                "regression": {"calls": [edit(2), edit(-1)], "assertions": [
                    {"target": "result", "call": 0, "path": ["applied"], "equals": True, "preserve": True},
                    {"target": "result", "call": 1, "path": ["applied"], "equals": False}]}}}

    candidates = [corrected.replace('"advance":["/value"]', '"advance":[]'), corrected] if changed_permissions else [corrected]
    async def revise(**kwargs):
        return replace(fixture.candidate, source=candidates.pop(0).encode())

    monkeypatch.setattr(grading, "judge", judge)
    gen._run_stage, gen.revise = stage, revise
    result = await gen.repair(name="Counter")
    assert result["outcome"] == "published", result
    assert len(plans) == 1 and not candidates
    assert fixture.source_path.read_text() == corrected
    history = json.loads((fixture.shared / "evolution/Counter.json").read_text())
    assert history["revisions"][-1]["regression"]["authoring_member"] == "Counter"
