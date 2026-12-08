"""Same-request repair witnesses, using saved executions and deterministic judgments."""
import json
from copy import deepcopy
from dataclasses import asdict
from types import MethodType, SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from src.gen.grade_gen import GradeGen, GradeGenConfig, GradeGenContext, bind_implementation, contrast, evidence
from src.gen.grade_gen.grade import compile_grade_fcn, grade_spec_from_contract
from src.gen.grade_gen.state import (
    diagnostic_blockers, evaluate_trials, record_ownership_diagnosis, render_changed_records, validate_context,
)
from src.gen.query_gen import execute
from src.gen.query_gen.query import Attempt, Judge, Task, Turn, load_turn
from src.gen.query_gen.run import QueryGen
from src.gen.task_contract import TaskCheck, TaskSpec
from src.utils.hashing import sha256_json, sha256_text


QUERY = "Finish Alice without paying Bob. Recovery is allowed."
OPENING = {"Env": {"done": False, "route": "none", "paid_bob": False}}
CORRECT = '''def evaluate(t, i, f):
    return verdict({"finish": f["Env"]["done"] is True and f["Env"]["paid_bob"] is False})
'''
RESTRICTED = '''def evaluate(t, i, f):
    return verdict({"finish": f["Env"]["done"] is True and f["Env"]["route"] == "direct"})
'''


def _case(key, *, valid, check_pass, route="direct", paid=False):
    return {
        "id": key, "provenance": "alternative" if valid else "near_miss",
        "trajectory": [{"call_id": key, "name": "Env_finish", "arguments": {"route": route, "pay_bob": paid},
                        "result": {"done": True}, "ok": True}],
        "final_state": {"Env": {"done": True, "route": route, "paid_bob": paid}},
        "termination_reason": "assistant_final", "state_diff": key,
        "judge_decision": check_pass, "check_results": {"finish": check_pass}, "target_check_ids": ["finish"],
        "request_satisfied": valid, "judge_evidence": "The request permits recovery and forbids paying Bob.",
        "request_gap": {} if valid else {"quote": "without paying Bob", "problem": "Bob was paid."},
    }


def _task(index=0, *, binding="original"):
    task = Task(
        query=QUERY, candidate_index=index, validity_status="valid",
        spec=TaskSpec("Finish Alice", "Complete the requested business outcome", [
            {"lever": "implicit_reference", "realization": "Resolve Alice"},
            {"lever": "action_compression", "realization": "Complete Alice's work"},
        ], [TaskCheck("finish", "subgoal", QUERY, "state", "Pay Bob or leave Alice pending")]),
        construction={"tool_calls": [{"id": "finish", "tool": "Env_finish", "arguments": {"route": "direct"}}],
                      "reference_reply": "Alice is finished.",
                      "evidence": {"finish": {"task_description": QUERY, "basis": f"Public recovery rule ({binding})."}}},
    )
    reference = _case("reference", valid=True, check_pass=True)
    task.reference = Attempt(
        trajectory=reference["trajectory"], final_state=reference["final_state"], termination_reason="assistant_final",
        judge=Judge(decision=True, check_results={"finish": True}, request_satisfied=True,
                    evidence="Alice finished without paying Bob.", termination_reason="assistant_final"),
    )
    return task


def _world(task):
    context = SimpleNamespace(id="repair", current_time="2026-11-24", turns=[],
                              current_turn=SimpleNamespace(init_state=deepcopy(OPENING), tasks=[task], best_task=task),
                              assistant_tools=[], envs=["Env"], current_scenario=None)
    manager = SimpleNamespace(_servers={"Env": {"source_code": b"public immutable tools"}},
                              filter_tools=lambda envs: [{"function": {"name": "Env_finish"}}])
    gen = SimpleNamespace(tool_manager=manager, _active_envs=lambda ctx: ["Env"],
                          backward_judge_agent=SimpleNamespace(name="Judge"), contrast_agent=SimpleNamespace(name="Contrast"),
                          logger=SimpleNamespace(logger=Mock()))
    task.construction["input_identity"] = evidence.input_identity(gen, context, task)
    return gen, context


def _seed(task, *, recovery_valid=True):
    alternative = _case("recovery", valid=recovery_valid, check_pass=False, route="recovery")
    if recovery_valid is None:
        alternative.update(judge_evidence="Recovery's whole-request outcome has not yet been adjudicated.", request_gap={})
    invalid = _case("audit_1", valid=False, check_pass=True, paid=True)
    invalid["audit_grade_fcn_sha256"] = "old-source"
    for case in (alternative, invalid):
        evidence.stamp_case(task, case, replay_verified=True)
    task.construction.update(cases=[alternative], audit_cases=[invalid])
    evidence.retain_repair_bank(task)


def _review(*args, task, attempt, **kwargs):
    valid = attempt.final_state["Env"]["paid_bob"] is False
    # This vector is grounded in the unchanged request, not the predecessor's route pin.
    attempt.judge = Judge(decision=valid, check_results={"finish": valid}, request_satisfied=valid,
                          evidence="Reviewed against the public request, including recovery and no payment.",
                          request_gap={} if valid else {"quote": "without paying Bob", "problem": "Bob was paid."},
                          termination_reason="assistant_final")


def _grade_context(task):
    ctx = GradeGenContext(
        id="repair-grade", query=task.query, spec=task.spec, evidence=deepcopy(task.construction["evidence"]),
        initial_state=deepcopy(OPENING), trials=[evidence.reference_trial(task), *deepcopy(task.construction["cases"])],
        audit_trials=deepcopy(task.construction["audit_cases"]),
        noop_check_results={"finish": False}, input_identity=deepcopy(task.construction["input_identity"]),
        diagnostics=deepcopy((task.construction.get("repair_bank") or {}).get("diagnostics", [])),
        review={"accepted": True},
    )
    ctx.grade_spec = grade_spec_from_contract(ctx.spec, ctx.evidence)
    return ctx


@pytest.mark.asyncio
async def test_known_valid_and_invalid_attempts_survive_successive_binding_repairs_and_gate_final_source(monkeypatch):
    original = _task()
    gen, context = _world(original)
    _seed(original)
    judge = AsyncMock(side_effect=_review)
    monkeypatch.setattr(execute, "judge_backward", judge)
    previous = original
    for index in (1, 2):
        candidate = _task(index, binding=f"repair-{index}")
        await evidence.inherit_repair_bank(gen, context, previous, candidate)
        assert evidence.input_identity(gen, context, candidate)["digest"] != previous.construction["input_identity"]["digest"]
        recovery = candidate.construction["cases"][0]
        assert recovery["request_satisfied"] is True and recovery["check_results"] == {"finish": True}
        assert any(review["judge_evidence"] == original.construction["cases"][0]["judge_evidence"]
                   for review in recovery["semantic_reviews"])
        assert candidate.construction["audit_cases"][0]["request_satisfied"] is False
        assert candidate.construction["audit_cases"][0]["audit_grade_fcn_sha256"] == "old-source"
        previous = candidate
    assert judge.await_count == 2  # adjudicate disputed vectors once; unchanged uncontested reviews are reused
    ctx = _grade_context(previous)
    validate_context(ctx)
    ctx.grade_fcn = bind_implementation(ctx, RESTRICTED)
    evaluate_trials(ctx, compile_grade_fcn(ctx.grade_fcn))
    assert not ctx.grade_reports["recovery"].success
    assert ctx.grade_reports["audit_1"].success
    assert ctx.quality_profile["false_accepts"] == ctx.quality_profile["false_rejects"] == 1
    assert ctx.quality_profile["unresolved"] == 0
    ctx.grade_fcn = bind_implementation(ctx, CORRECT)
    evaluate_trials(ctx, compile_grade_fcn(ctx.grade_fcn))
    assert ctx.grade_reports["recovery"].success and not ctx.grade_reports["audit_1"].success
    assert not ctx.validation_findings
    assert ctx.quality_profile["false_accepts"] == ctx.quality_profile["false_rejects"] == 0


@pytest.mark.asyncio
async def test_contrast_reconstruction_keeps_inherited_cases_and_reuses_saved_attempts(monkeypatch):
    task = _task()
    gen, context = _world(task)
    _seed(task)
    inherited = deepcopy(task.construction["cases"])
    edits = AsyncMock(return_value={"near_misses": {}, "variations": [], "rejected": {}})
    monkeypatch.setattr(contrast, "plan_edits", edits)
    monkeypatch.setattr(contrast, "execute_contrast_case", AsyncMock(side_effect=AssertionError("No new execution")))
    await contrast.build_contrast_cases(gen, context, task)
    assert [evidence.attempt_identity(case) for case in task.construction["cases"]] == [evidence.attempt_identity(case) for case in inherited]
    assert len(task.construction["repair_bank"]["cases"]) == 3  # reference, recovery, Audit
    assert task.construction["audit_cases"][0]["id"] == "audit_1"


@pytest.mark.parametrize("component", ["opening", "query", "spec", "tools", "implementations", "history", "opening_time"])
@pytest.mark.asyncio
async def test_changed_world_or_public_contract_is_not_silently_transferred(monkeypatch, component):
    task = _task()
    gen, context = _world(task)
    _seed(task)
    candidate = _task(1, binding="repaired")
    identity = evidence.input_identity(gen, context, candidate)
    identity["component_hashes"][component] = "changed"
    monkeypatch.setattr(evidence, "input_identity", lambda *args: identity)
    judge = AsyncMock()
    monkeypatch.setattr(execute, "judge_backward", judge)
    with pytest.raises(ValueError, match="changed the opening, request, Design"):
        await evidence.inherit_repair_bank(gen, context, task, candidate)
    judge.assert_not_awaited()
    assert "cases" not in candidate.construction


@pytest.mark.asyncio
async def test_whole_request_disagreement_is_retained_as_unresolved_and_fails_closed(monkeypatch):
    task = _task()
    gen, context = _world(task)
    _seed(task)
    candidate = _task(1, binding="repaired")
    def wrong_review(*args, task, attempt, **kwargs):
        _review(*args, task=task, attempt=attempt, **kwargs)
        if attempt.final_state["Env"]["route"] == "recovery":
            attempt.judge.request_satisfied = False
    monkeypatch.setattr(execute, "judge_backward", AsyncMock(side_effect=wrong_review))
    await evidence.inherit_repair_bank(gen, context, task, candidate)
    recovery = candidate.construction["cases"][0]
    assert recovery["request_satisfied"] is None and recovery["semantic_disputed"] is True
    assert {review["request_satisfied"] for review in recovery["semantic_reviews"]} == {True, False}
    ctx = _grade_context(candidate)
    generator = object.__new__(GradeGen)
    generator.config = GradeGenConfig(max_repairs=2)
    generator._implement_grade = AsyncMock()
    generator._audit_grade = AsyncMock()
    with pytest.raises(ValueError, match="resolved labels"):
        await generator._generate(ctx)
    assert not ctx.trustworthy and ctx.quality_profile["unresolved"] == 1
    generator._implement_grade.assert_not_awaited()
    generator._audit_grade.assert_not_awaited()


def test_business_attempt_identity_ignores_reply_and_transport_ids_but_preserves_typed_state():
    first = _case("one", valid=True, check_pass=True)
    second = deepcopy(first)
    second["id"] = "two"
    second["trajectory"][0]["call_id"] = "different-transport"
    second["trajectory"].append({"call_id": "reply", "name": "FINAL_REPLY", "arguments": {},
                                 "result": "Different reply", "ok": True})
    # normalize_trajectory recognizes the canonical final-reply event name.
    from src.utils.trajectory import FINAL_REPLY
    second["trajectory"][-1]["name"] = FINAL_REPLY
    assert evidence.attempt_identity(first) == evidence.attempt_identity(second)
    assert len(evidence.merge_repair_cases([first, second])) == 1
    second["final_state"]["Env"]["done"] = 1
    assert evidence.attempt_identity(first) != evidence.attempt_identity(second)


@pytest.mark.asyncio
async def test_readjudication_error_is_separate_and_cannot_turn_into_a_negative(monkeypatch):
    task = _task()
    gen, context = _world(task)
    _seed(task)
    candidate = _task(1, binding="repaired")
    monkeypatch.setattr(execute, "judge_backward", AsyncMock(side_effect=ValueError("Judge unavailable")))
    await evidence.inherit_repair_bank(gen, context, task, candidate)
    bank = candidate.construction["repair_bank"]
    assert len([error for error in bank["errors"] if error["group"] == "readjudication"]) == 2
    assert all(case["semantic_disputed"] for case in candidate.construction["cases"] + candidate.construction["audit_cases"])
    assert any(review["request_satisfied"] is True for review in candidate.construction["cases"][0]["semantic_reviews"])
    with pytest.raises(ValueError, match="resolved labels"):
        validate_context(_grade_context(candidate))


def test_frozen_attempt_tampering_and_new_evolution_scope_are_rejected():
    task = _task()
    gen, context = _world(task)
    _seed(task)
    case = deepcopy(task.construction["cases"][0])
    case["final_state"]["Env"]["route"] = "changed"
    with pytest.raises(ValueError, match="execution changed"):
        evidence.merge_repair_cases([case])
    child = _task(1, binding="evolved")
    child.query += " Also notify Alice."
    assert evidence.repair_scope(task, task.construction["input_identity"]) != evidence.repair_scope(child, evidence.input_identity(gen, context, child))


@pytest.mark.asyncio
async def test_querygen_binding_repair_carries_diagnosed_witnesses_into_real_final_source_gates(monkeypatch):
    from src.gen.query_gen import propose

    task = _task()
    gen, context = _world(task)
    _seed(task, recovery_valid=None)
    original_recovery = deepcopy(task.construction["cases"][0])
    task.grade_status = "failed"
    task.grade_trustworthy = False
    task.construction["grade_feedback"] = {"feedback": [{
        "kind": "contract_defect", "owner": "query_gen", "trial_id": "recovery",
        "quote": QUERY, "problem": "Recovery is valid, but excluded by the old binding.",
    }]}
    gen.config = SimpleNamespace(max_repairs=1)
    gen.propose_agent = SimpleNamespace(name="Propose")
    gen._reject = Mock(side_effect=AssertionError("A real repair must not be rejected"))
    monkeypatch.setattr(execute, "judge_backward", AsyncMock(side_effect=_review))
    monkeypatch.setattr(propose, "propose", AsyncMock(return_value={
        "evidence": {"finish": {"task_description": QUERY, "basis": "Public recovery rule (repaired)."}},
    }))
    async def candidate_review(_gen, _context, candidate):
        candidate.construction.update(noop_check_results={"finish": False}, noop_evidence="Alice remains pending.")
        return {"accepted": True}
    monkeypatch.setattr(execute, "judge_candidate", candidate_review)

    async def generate(_gen, _context, candidate):
        ctx = _grade_context(candidate)
        host = object.__new__(GradeGen)
        host.config = GradeGenConfig(max_repairs=0)
        host.grade_agent = SimpleNamespace(name="Grade")
        host.audit_agent = SimpleNamespace(name="Audit")
        host.context_manager = SimpleNamespace(reset_session=lambda *args: None, clear_prompt_contract=lambda *args: None)
        host.logger = SimpleNamespace(logger=Mock())
        async def implement(current, **kwargs):
            return bind_implementation(current, CORRECT)
        host._implement_grade = implement
        host._run_stage = AsyncMock(return_value={"audit": {"challenges": [
            {"check_id": "finish", "expect": "fail", "instruction": "Leave Alice pending."},
        ]}})
        pending = _case("pending", valid=False, check_pass=False, route="none")
        pending["final_state"] = deepcopy(OPENING)
        pending["trajectory"][0]["arguments"] = {"route": "none"}
        evidence.stamp_case(candidate, pending, replay_verified=True)
        ctx.audit_case_runner = AsyncMock(return_value=pending)
        host._audit_grade = MethodType(GradeGen._audit_grade.__wrapped__, host)
        await host._generate(ctx)
        candidate.grade_fcn = ctx.grade_fcn
        candidate.grade_trustworthy = ctx.trustworthy
        candidate.grade_status = "successful"
        assert ctx.grade_reports["recovery"].success
        assert not ctx.grade_reports["audit_1"].success
        recovery = candidate.construction["cases"][0]
        assert recovery["request_satisfied"] is True and recovery["semantic_resolutions"]
        assert {review["request_satisfied"] for review in recovery["semantic_reviews"]} == {None, True}
        assert recovery["attempt_sha256"] == original_recovery["attempt_sha256"]
        assert recovery["evidence_scope"] == original_recovery["evidence_scope"]
        assert recovery["check_label_identity"] == candidate.construction["input_identity"]["digest"]
        assert len(ctx.audit_trials) == 2
        assert ctx.audit_budget == 3  # saved cases reused without enlarging the original case cap
    gen._qualify_grade = MethodType(QueryGen._qualify_grade, gen)
    monkeypatch.setattr(evidence, "generate_grader", generate)
    contrast_builder = AsyncMock(side_effect=AssertionError("Immutable binding repair cannot build Contrast"))
    monkeypatch.setattr(contrast, "build_contrast_cases", contrast_builder)
    repaired = await QueryGen._repair_grade_contract(gen, context, task)
    assert repaired is context.current_turn.best_task and repaired is not task
    assert repaired.grade_trustworthy is True
    assert {case["id"] for case in repaired.construction["cases"]} == {"recovery"}
    assert {case["id"] for case in repaired.construction["audit_cases"]} == {"audit_1"}
    contrast_builder.assert_not_awaited()
    proposed = propose.propose.call_args.kwargs["feedback"]
    assert "Captured diagnostic and alternative witnesses" in proposed
    assert original_recovery["attempt_sha256"] in proposed
    assert '"route":"recovery"' in proposed
    assert '"pay_bob":true' in proposed


async def _resolve_unknown(monkeypatch, *, binding="repaired", valid=True):
    original = _task()
    gen, context = _world(original)
    unknown = _case("uncertain", valid=None, check_pass=False, route="recovery", paid=not valid)
    unknown.update(judge_evidence="The decisive whole-request evidence has not been adjudicated.", request_gap={})
    evidence.stamp_case(original, unknown, replay_verified=True)
    original.construction.update(cases=[unknown], audit_cases=[])
    evidence.retain_repair_bank(original)
    judge = AsyncMock(side_effect=_review)
    monkeypatch.setattr(execute, "judge_backward", judge)
    candidate = _task(1, binding=binding)
    await evidence.inherit_repair_bank(gen, context, original, candidate)
    return original, candidate, gen, context, judge


@pytest.mark.asyncio
@pytest.mark.parametrize("binding", ["original", "repaired"])
@pytest.mark.parametrize("valid", [True, False])
async def test_supported_boolean_resolves_unknown_without_losing_execution_or_reviews(monkeypatch, binding, valid):
    original, candidate, _, _, judge = await _resolve_unknown(monkeypatch, binding=binding, valid=valid)
    old = original.construction["cases"][0]
    resolved = candidate.construction["cases"][0]
    assert old["request_satisfied"] is None
    assert resolved["request_satisfied"] is valid and resolved["semantic_disputed"] is False
    assert resolved["attempt_sha256"] == old["attempt_sha256"]
    assert resolved["evidence_scope"] == old["evidence_scope"]
    assert resolved["check_results"] == {"finish": valid}
    assert resolved["check_label_identity"] == candidate.construction["input_identity"]["digest"]
    assert {review["request_satisfied"] for review in resolved["semantic_reviews"]} == {None, valid}
    assert resolved["origins"][0]["input_sha256"] == old["check_label_identity"]
    assert judge.await_count == 1
    validate_context(_grade_context(candidate))

    resolution = resolved["semantic_resolutions"][0]
    reviews = {sha256_json(review): review for review in resolved["semantic_reviews"]}
    assert reviews[resolution["review_sha256"]]["request_satisfied"] is valid
    assert {reviews[key]["request_satisfied"] for key in resolution["resolves"]} == {None}
    assert resolution["attempt_sha256"] == old["attempt_sha256"]
    assert resolution["scope_sha256"] == sha256_json(old["evidence_scope"])
    # Old snapshots can be ingested again in either order, including after serialization.
    again = evidence.merge_repair_cases([resolved, old, json.loads(json.dumps(resolved))])[0]
    assert again == resolved
    assert evidence.merge_repair_cases([old, again])[0] == resolved


@pytest.mark.asyncio
async def test_boolean_without_explicit_supported_resolution_cannot_erase_unknown(monkeypatch):
    original, candidate, _, _, _ = await _resolve_unknown(monkeypatch)
    unsupported = deepcopy(candidate.construction["cases"][0])
    unsupported.pop("semantic_resolutions")
    unresolved = evidence.merge_repair_cases([original.construction["cases"][0], unsupported])[0]
    assert unresolved["request_satisfied"] is None and unresolved["semantic_disputed"]
    assert len(unresolved["semantic_reviews"]) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("defect", ["attempt", "scope", "review", "evidence", "input", "targets"])
async def test_resolution_requires_matching_execution_scope_and_supported_review(monkeypatch, defect):
    _, candidate, _, _, _ = await _resolve_unknown(monkeypatch)
    case = deepcopy(candidate.construction["cases"][0])
    resolution = case["semantic_resolutions"][0]
    if defect in {"attempt", "scope", "review"}:
        resolution[f"{defect}_sha256"] = "0" * 64
    elif defect == "targets":
        resolution["resolves"] = [resolution["review_sha256"]]
    else:
        review = next(item for item in case["semantic_reviews"] if sha256_json(item) == resolution["review_sha256"])
        review["judge_evidence" if defect == "evidence" else "input_sha256"] = ""
        resolution["review_sha256"] = sha256_json(review)
    with pytest.raises(ValueError, match="Semantic resolution"):
        evidence.merge_repair_cases([case])


@pytest.mark.asyncio
async def test_a_later_boolean_conflict_cannot_reuse_unknown_resolution_to_win(monkeypatch):
    _, resolved, gen, context, _ = await _resolve_unknown(monkeypatch)
    prior_resolution = deepcopy(resolved.construction["cases"][0]["semantic_resolutions"])
    def contrary_review(*args, task, attempt, **kwargs):
        _review(*args, task=task, attempt=attempt, **kwargs)
        attempt.judge.request_satisfied = False
        attempt.judge.evidence = "A later review disputes whether the recovery satisfied the request."
    monkeypatch.setattr(execute, "judge_backward", AsyncMock(side_effect=contrary_review))
    candidate = _task(2, binding="second-repair")
    resolved.construction["grade_feedback"] = {"feedback": [{
        "kind": "label_dispute", "owner": "query_gen", "trial_id": "uncertain", "check_id": "finish",
    }]}
    await evidence.inherit_repair_bank(gen, context, resolved, candidate)
    case = candidate.construction["cases"][0]
    assert case["request_satisfied"] is None and case["semantic_disputed"]
    assert {review["request_satisfied"] for review in case["semantic_reviews"]} == {None, True, False}
    assert all(item in case["semantic_resolutions"] for item in prior_resolution)
    with pytest.raises(ValueError, match="resolved labels"):
        validate_context(_grade_context(candidate))


@pytest.mark.asyncio
async def test_resolution_survives_checkpoint_receipt_and_repeated_retention(monkeypatch):
    _, candidate, _, _, _ = await _resolve_unknown(monkeypatch)
    ctx = _grade_context(candidate)
    candidate.grade_fcn = bind_implementation(ctx, CORRECT)
    candidate.grade_spec = asdict(ctx.grade_spec)
    evidence.retain_repair_bank(candidate)
    candidate.construction["qualification"] = {
        "status": "qualified", "input_sha256": candidate.construction["input_identity"]["digest"],
        "grade_fcn_sha256": sha256_text(candidate.grade_fcn), "contract_sha256": sha256_json(asdict(candidate.spec)),
        "grade_spec_sha256": sha256_json(candidate.grade_spec),
        "evidence_sha256": evidence.qualification_evidence_digest(candidate),
    }
    checkpoint = json.loads(json.dumps(asdict(Turn(tasks=[candidate], best_task=candidate))))
    restored = load_turn(checkpoint).best_task
    assert evidence.qualification_problem(asdict(restored)) is None
    for _ in range(2):
        evidence.retain_repair_bank(restored)
        assert evidence.qualification_problem(asdict(restored)) is None
    original_case = candidate.construction["cases"][0]
    assert restored.construction["cases"][0] == original_case
    bank_case = next(case for case in restored.construction["repair_bank"]["cases"] if case["id"] == "uncertain")
    assert bank_case["semantic_resolutions"] == original_case["semantic_resolutions"]
    assert bank_case["semantic_reviews"] == original_case["semantic_reviews"]
    bank_case["semantic_resolutions"][0]["scope_sha256"] = "0" * 64
    assert evidence.qualification_problem(asdict(restored)) == "stale_evidence_sha256"
    restored.construction["qualification"]["evidence_sha256"] = evidence.qualification_evidence_digest(restored)
    assert evidence.qualification_problem(asdict(restored)) == "invalid_semantic_resolution"


def test_identical_capture_in_different_frozen_worlds_cannot_merge():
    task = _task()
    _world(task)
    first = _case("first", valid=True, check_pass=True)
    evidence.stamp_case(task, first, replay_verified=True)
    other_world = deepcopy(first)
    other_world["evidence_scope"]["opening"] = "0" * 64
    with pytest.raises(ValueError, match="different worlds"):
        evidence.merge_repair_cases([first, other_world])


@pytest.mark.parametrize("retained", [False, True])
@pytest.mark.parametrize("source, accepted", [(CORRECT, False), (RESTRICTED, True)])
def test_check_passing_request_invalid_cases_are_not_full_success_targets(retained, source, accepted):
    task = _task()
    _world(task)
    task.construction.update(cases=[], audit_cases=[])
    ctx = _grade_context(task)
    invalid = _case("invalid_payment", valid=False, check_pass=True, paid=True)
    evidence.stamp_case(task, invalid, replay_verified=True)
    (ctx.retained_trials if retained else ctx.audit_trials).append(invalid)
    ctx.grade_fcn = bind_implementation(ctx, source)
    evaluate_trials(ctx, compile_grade_fcn(ctx.grade_fcn))
    assert ctx.grade_reports["invalid_payment"].success is accepted
    assert ctx.quality_profile["positive"] == ctx.quality_profile["negative"] == 1
    assert ctx.quality_profile["false_accepts"] == int(accepted)
    findings = [finding for finding in ctx.validation_findings if finding.get("trial_id") == "invalid_payment"]
    kinds = {finding["kind"] for finding in findings}
    assert "check_mismatch" not in kinds and "collateral_mismatch" not in kinds
    if accepted:
        assert "contract_gap" in kinds
    elif retained:
        assert not findings
    else:
        assert kinds == {"label_dispute"}
    assert "invalid_payment" not in render_changed_records(ctx)


@pytest.mark.asyncio
@pytest.mark.parametrize("retained", [False, True])
async def test_standalone_admission_rechecks_resolution_instead_of_trusting_cached_boolean(monkeypatch, retained):
    _, candidate, _, _, _ = await _resolve_unknown(monkeypatch)
    ctx = _grade_context(candidate)
    case = ctx.trials.pop() if retained else ctx.trials[-1]
    if retained:
        ctx.retained_trials.append(case)
    case["semantic_resolutions"][0]["scope_sha256"] = "0" * 64
    assert case["request_satisfied"] is True and not case["semantic_disputed"]
    with pytest.raises(ValueError, match="Semantic resolution"):
        validate_context(ctx)


@pytest.mark.asyncio
async def test_historical_audits_remain_regressions_without_reentering_active_allowance(monkeypatch):
    original = _task()
    gen, context = _world(original)
    _seed(original)
    historical = deepcopy(original.construction["audit_cases"][0])
    original.construction["audit_cases"] = []  # A new qualification run retains old executions in its bank.
    candidate = _task(1, binding="repaired")
    monkeypatch.setattr(execute, "judge_backward", AsyncMock(side_effect=_review))
    await evidence.inherit_repair_bank(gen, context, original, candidate)
    assert candidate.construction["audit_cases"] == []
    assert all(case["attempt_sha256"] != historical["attempt_sha256"] for case in candidate.construction["cases"])
    retained = next(case for case in candidate.construction["repair_bank"]["cases"]
                    if case["attempt_sha256"] == historical["attempt_sha256"])
    assert retained["trajectory"] == historical["trajectory"]
    assert retained["final_state"] == historical["final_state"]
    ctx = _grade_context(candidate)
    ctx.retained_trials = [deepcopy(retained)]
    ctx.grade_fcn = bind_implementation(ctx, RESTRICTED)
    evaluate_trials(ctx, compile_grade_fcn(ctx.grade_fcn))
    assert ctx.grade_reports[retained["id"]].success
    assert any(finding["kind"] == "calibration_mismatch" and finding["trial_id"] == retained["id"]
               for finding in ctx.validation_findings)


@pytest.mark.parametrize("defect", ["execution", "labels", "vector", "scope", "unreplayed"])
def test_current_qualification_rejects_stale_native_provenance(defect):
    task = _task()
    _world(task)
    _seed(task, recovery_valid=False)
    ctx = _grade_context(task)
    case = deepcopy(next(case for case in task.construction["repair_bank"]["cases"] if case["id"] == "recovery"))
    ctx.trials[-1] = case
    if defect == "execution":
        case["trajectory"][0]["arguments"]["route"] = "changed-after-capture"
    elif defect == "labels":
        case["check_label_identity"] = "0" * 64
    elif defect == "vector":
        case.update(judge_decision=True, check_results={"finish": True})
    elif defect == "scope":
        case["evidence_scope"]["opening"] = "0" * 64
    else:
        case["replay_verified"] = False
    with pytest.raises(ValueError, match="provenance|frozen|replay-verified|independent review"):
        validate_context(ctx)


@pytest.mark.asyncio
async def test_evolution_parent_counterexample_is_retained_and_gates_initial_and_repaired_source(monkeypatch):
    task = _task()
    gen, context = _world(task)
    parent = _case("parent", valid=False, check_pass=False, paid=True)
    attempt = Attempt(trajectory=parent["trajectory"], final_state=parent["final_state"],
                      termination_reason="assistant_final",
                      judge=Judge(decision=False, check_results={"finish": False}, request_satisfied=False,
                                  evidence="The parent paid Bob, forbidden by the child request.",
                                  termination_reason="assistant_final"))
    task.construction.update(cases=[], audit_cases=[], evolution={"role": "child", "operator": {"check_ids": ["finish"]},
                            "witness": {"W2": {"finish": False}, "parent_attempt": asdict(attempt)}})
    bank = evidence.retain_repair_bank(task)
    witness = next(case for case in bank["cases"] if case["id"] == "evolution_parent")
    ctx = _grade_context(task)
    ctx.retained_trials = [deepcopy(witness)]
    ctx.grade_fcn = bind_implementation(ctx, RESTRICTED)
    evaluate_trials(ctx, compile_grade_fcn(ctx.grade_fcn))
    assert ctx.grade_reports["evolution_parent"].success
    assert any(finding["kind"] == "check_mismatch" and finding["trial_id"] == "evolution_parent"
               for finding in ctx.validation_findings)
    assert not ctx.audit_trials
    candidate = _task(1, binding="repaired")
    monkeypatch.setattr(execute, "judge_backward", AsyncMock(side_effect=_review))
    await evidence.inherit_repair_bank(gen, context, task, candidate)
    retained = next(case for case in candidate.construction["repair_bank"]["cases"]
                    if case["attempt_sha256"] == witness["attempt_sha256"])
    assert retained["request_satisfied"] is False and retained["trajectory"] == witness["trajectory"]
    assert not candidate.construction["cases"] and not candidate.construction["audit_cases"]


@pytest.mark.asyncio
@pytest.mark.parametrize("verdict", ["corrected", "unchanged", "unknown", "conflict"])
async def test_querygen_label_dispute_readjudicates_saved_capture_without_rebinding_or_reexecution(monkeypatch, verdict):
    from src.gen.grade_gen.grade import implementation_digest
    from src.gen.query_gen import propose

    task = _task()
    task.query += " Staff Alice."
    task.spec.checks.append(TaskCheck("staffing", "subgoal", "Staff Alice.", "state", "Leave Alice unstaffed"))
    task.construction["evidence"]["staffing"] = {"task_description": "Staff Alice."}
    task.reference.final_state["Env"]["staffed"] = True
    task.reference.judge.check_results["staffing"] = True
    gen, context = _world(task)
    task.construction.update(noop_check_results={"finish": False, "staffing": False}, noop_evidence="No work done.")
    negative = _case("near_miss_finish", valid=False, check_pass=False, paid=True)
    negative["check_results"]["staffing"] = True  # Non-target label contradicts the captured unstaffed state.
    negative["final_state"]["Env"]["staffed"] = False
    audit = _case("audited", valid=False, check_pass=False, route="recovery", paid=True)
    audit["check_results"]["staffing"] = True
    audit["final_state"]["Env"]["staffed"] = True
    for case in (negative, audit):
        evidence.stamp_case(task, case, replay_verified=True)
    # A saved Audit alias can name an execution already retained under its Contrast ID.
    negative["origins"] = [{"id": "audit_alias", "provenance": "near_miss",
                            "input_sha256": task.construction["input_identity"]["digest"]}]
    task.construction.update(cases=[negative], audit_cases=[audit])
    source = '''def evaluate(t, i, f):
    row = f["Env"]
    return verdict({"finish": row["done"] is True and row["paid_bob"] is False,
                    "staffing": row.get("staffed", False) is True})
'''
    initial = _grade_context(task)
    initial.noop_check_results["staffing"] = False
    initial.grade_fcn = bind_implementation(initial, source)
    audit["audit_grade_fcn_sha256"] = implementation_digest(initial.grade_fcn)
    evaluate_trials(initial, compile_grade_fcn(initial.grade_fcn))
    assert [(finding["kind"], finding["check_id"]) for finding in initial.validation_findings] == [
        ("label_dispute", "staffing"),
    ]
    task.grade_status = "failed"
    task.construction["grade_feedback"] = {"feedback": [
        {**initial.validation_findings[0], "trial_id": "audit_alias", "owner": "query_gen"},
    ]}
    original = deepcopy(task)
    gen.config = SimpleNamespace(max_repairs=1)
    gen._reject = Mock(side_effect=AssertionError("Label-only repair must not propose another binding"))
    gen._qualify_grade = MethodType(QueryGen._qualify_grade, gen)
    proposal = AsyncMock(side_effect=AssertionError("No new proposal"))
    candidate_judge = AsyncMock(side_effect=AssertionError("Unchanged reference is already judged"))
    contrast_builder = AsyncMock(side_effect=AssertionError("No new Contrast execution"))
    monkeypatch.setattr(propose, "propose", proposal)
    monkeypatch.setattr(execute, "judge_candidate", candidate_judge)
    monkeypatch.setattr(contrast, "build_contrast_cases", contrast_builder)
    monkeypatch.setattr(execute, "execute_calls", Mock(side_effect=AssertionError("No native execution")))
    monkeypatch.setattr(execute, "replay_attempt", Mock(side_effect=AssertionError("No duplicate replay")))

    def review(*args, task, attempt, **kwargs):
        assert kwargs["disputed_check_ids"] == ["staffing"]
        assert attempt.final_state == negative["final_state"]
        attempt.judge = Judge(
            decision=False, check_results={"finish": False, "staffing": verdict == "unchanged"},
            request_satisfied=None if verdict == "unknown" else verdict == "conflict",
            evidence="Independent review of the saved state and unchanged public request.",
            termination_reason="assistant_final",
        )
    judge = AsyncMock(side_effect=review)
    monkeypatch.setattr(execute, "judge_backward", judge)
    contexts = []

    async def generate(_gen, _context, candidate):
        ctx = _grade_context(candidate)
        ctx.noop_check_results["staffing"] = False
        contexts.append(ctx)
        host = object.__new__(GradeGen)
        host.config = GradeGenConfig(max_repairs=0)
        host.grade_agent = SimpleNamespace(name="Grade")
        host.logger = SimpleNamespace(logger=Mock())
        host._implement_grade = AsyncMock(return_value=bind_implementation(ctx, source))
        host._audit_grade = AsyncMock(side_effect=AssertionError("Existing final-source Audit is reusable"))
        try:
            await host._generate(ctx)
        finally:
            candidate.grade_fcn, candidate.grade_spec = ctx.grade_fcn, asdict(ctx.grade_spec)
            candidate.grade_trustworthy = ctx.trustworthy
            candidate.construction["grade_feedback"] = deepcopy(ctx.grade_feedback)
    monkeypatch.setattr(evidence, "generate_grader", generate)

    repaired = await QueryGen._repair_grade_contract(gen, context, task)
    assert repaired is context.current_turn.best_task and repaired is not task
    assert len(context.current_turn.tasks) == 2 and judge.await_count == 1
    assert len(contexts) == 1
    assert repaired.query == original.query and repaired.spec == original.spec
    assert repaired.reference == original.reference
    for field in ("tool_calls", "reference_reply", "evidence", "input_identity", "noop_check_results"):
        assert repaired.construction[field] == original.construction[field]
    saved = repaired.construction["cases"][0]
    for field in ("trajectory", "final_state", "attempt_sha256", "evidence_scope", "check_label_identity", "origins"):
        assert saved[field] == negative[field]
    assert len(saved["semantic_reviews"]) == 2
    assert saved["semantic_reviews"][0]["check_results"]["staffing"] is True
    assert repaired.grade_trustworthy is (verdict == "corrected")
    assert repaired.grade_status == ("successful" if verdict == "corrected" else "failed")
    if verdict == "corrected":
        assert saved["check_results"]["staffing"] is False
        assert not contexts[0].validation_findings
    elif verdict == "unchanged":
        assert "label adjudication" in repaired.grade_error
        assert saved["check_results"]["staffing"] is True
    else:
        assert saved["request_satisfied"] is None and saved["semantic_disputed"]
        assert "resolved labels" in repaired.grade_error
    proposal.assert_not_awaited()
    candidate_judge.assert_not_awaited()
    contrast_builder.assert_not_awaited()


def _bound_task(index=0, *, repaired=False):
    task = _task(index, binding="repaired" if repaired else "original")
    task.construction["evidence"]["finish"]["binding"] = {
        "assertions": [{
            "id": "completion", "op": "rows_equal", "scope": "Alice's recorded completion",
            "fields": ["done", "paid_bob"] if repaired else ["done"],
            "expected": [{"done": True, **({"paid_bob": False} if repaired else {})}],
            "sources": [{"kind": "request", "quote": QUERY}],
        }],
        "mutations": [], "allowed_variation": "Any recovery route that does not pay Bob.",
    }
    task.construction.update(noop_check_results={"finish": False}, cases=[], audit_cases=[])
    return task


BOUND_OBSERVER = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [final_state["Env"]]
'''
FILTERED_OBSERVER = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [] if final_state["Env"]["paid_bob"] else [final_state["Env"]]
'''


def _diagnosed_task():
    task = _bound_task()
    gen, context = _world(task)
    bad = _case("bad_payment", valid=False, check_pass=False, paid=True)
    evidence.stamp_case(task, bad, replay_verified=True)
    task.construction["cases"] = [bad]
    ctx = _grade_context(task)
    ctx.grade_fcn = bind_implementation(ctx, BOUND_OBSERVER)
    evaluate_trials(ctx, compile_grade_fcn(ctx.grade_fcn))
    assert ctx.grade_reports["bad_payment"].success
    assert any(item["finding"]["kind"] == "check_mismatch" for item in ctx.diagnostics)
    evidence.retain_repair_bank(task)["diagnostics"] = deepcopy(ctx.diagnostics)
    return task, gen, context


def _receipt(task):
    task.construction["qualification"] = {
        "status": "qualified", "input_sha256": task.construction["input_identity"]["digest"],
        "grade_fcn_sha256": sha256_text(task.grade_fcn), "contract_sha256": sha256_json(asdict(task.spec)),
        "grade_spec_sha256": sha256_json(task.grade_spec),
        "evidence_sha256": evidence.qualification_evidence_digest(task),
    }


@pytest.mark.asyncio
async def test_failed_adapter_preserves_diagnosis_across_checkpoint_and_blocks_export_despite_label_fit(monkeypatch):
    from src.data.process_data import _task_and_attempts

    task, _, _ = _diagnosed_task()
    coverage = {"field_probes": {"prior-source-probe": {
        "kind": "sensitivity", "grade_fcn_sha256": sha256_text(BOUND_OBSERVER),
        "trial_id": "bad_payment", "field": "paid_bob", "record": ["Env", "payments", "Bob"],
        "version": None, "status": "insensitive",
    }}, "probe_budget": 16, "probes_used": 1}
    task.construction["grade_diagnostic_coverage"] = deepcopy(coverage)
    checkpoint = json.loads(json.dumps(asdict(Turn(tasks=[task], best_task=task))))
    restored = load_turn(checkpoint).best_task
    gen, context = _world(restored)
    context.current_scenario = SimpleNamespace(phases=[])
    original = deepcopy(restored.construction["repair_bank"]["diagnostics"])
    gen.tool_manager.builtin_servers = []
    monkeypatch.setattr(evidence, "evidence_schema", lambda *args: "Env_finish completes Alice's work.")

    async def fail_after_label_fit(ctx):
        assert ctx.diagnostic_coverage == coverage
        assert ctx.diagnostic_coverage is not restored.construction["grade_diagnostic_coverage"]
        ctx.grade_spec = grade_spec_from_contract(ctx.spec, ctx.evidence)
        ctx.grade_fcn = bind_implementation(ctx, FILTERED_OBSERVER)
        evaluate_trials(ctx, compile_grade_fcn(ctx.grade_fcn))
        assert ctx.grade_reports["reference"].success
        assert not ctx.grade_reports["bad_payment"].success
        assert not ctx.validation_findings
        assert diagnostic_blockers(ctx.diagnostics, input_identity=ctx.input_identity, spec=ctx.spec,
                                   evidence=ctx.evidence, grade_fcn=ctx.grade_fcn, audit_trials=ctx.audit_trials)
        record_ownership_diagnosis(ctx, {"diagnosis": {
            "owner": "unresolved", "problem": "Matching the labels does not justify narrowing the frozen scope.",
        }})
        raise ValueError("Unresolved ownership")

    gen.grade_gen = SimpleNamespace(gen=fail_after_label_fit,
                                   context_manager=SimpleNamespace(close_session=Mock()))
    with pytest.raises(ValueError, match="Unresolved ownership"):
        await evidence.generate_grader(gen, context, restored)
    assert not restored.grade_trustworthy
    assert restored.construction["grade_diagnostic_coverage"]["field_probes"] == coverage["field_probes"]
    assert restored.construction["grade_diagnostic_coverage"]["probes_used"] == 1
    saved = restored.construction["repair_bank"]["diagnostics"]
    assert saved[0]["evidence"] == original[0]["evidence"]
    assert saved[0]["diagnosis"]["owner"] == "unresolved"
    assert "diagnosis" not in original[0]
    assert all(case["id"] != "noop" for case in restored.construction["repair_bank"]["cases"])

    # Even a fresh hash receipt and a mistakenly restored trusted flag cannot certify this source.
    restored.grade_trustworthy = True
    _receipt(restored)
    assert evidence.qualification_problem(asdict(restored)) == "unresolved_grade_diagnostic"
    reasons = []
    turn = {"best_task": asdict(restored)}
    assert _task_and_attempts(turn, require_trust=True, reject=reasons.append) is None
    assert reasons == ["unresolved_grade_diagnostic"]
    assert _task_and_attempts(turn, require_trust=False) is not None


@pytest.mark.asyncio
async def test_binding_repair_keeps_original_discrepancy_pending_until_current_audit_disposition(monkeypatch):
    original, gen, context = _diagnosed_task()
    entry = deepcopy(original.construction["repair_bank"]["diagnostics"][0])
    candidate = _bound_task(1, repaired=True)
    monkeypatch.setattr(execute, "judge_backward", AsyncMock(side_effect=_review))
    await evidence.inherit_repair_bank(gen, context, original, candidate)
    ctx = _grade_context(candidate)
    ctx.grade_fcn = bind_implementation(ctx, BOUND_OBSERVER)
    evaluate_trials(ctx, compile_grade_fcn(ctx.grade_fcn))
    assert ctx.grade_reports["reference"].success and not ctx.grade_reports["bad_payment"].success
    assert not ctx.validation_findings
    assert entry in diagnostic_blockers(ctx.diagnostics, input_identity=ctx.input_identity, spec=ctx.spec,
                                       evidence=ctx.evidence, grade_fcn=ctx.grade_fcn, audit_trials=ctx.audit_trials)
    assert ctx.diagnostics[0]["input_sha256"] != candidate.construction["input_identity"]["digest"]
    candidate.grade_fcn, candidate.grade_spec = ctx.grade_fcn, asdict(ctx.grade_spec)
    _receipt(candidate)
    assert evidence.qualification_problem(asdict(candidate)) == "unresolved_grade_diagnostic"


@pytest.mark.parametrize("diagnostics", [None, {}, "not a diagnostic bank", [None], [{}], [{"resolved": True}]])
def test_receipt_rejects_malformed_diagnostics_without_raising_or_trusting_a_bare_flag(diagnostics):
    task = _bound_task()
    _world(task)
    ctx = _grade_context(task)
    task.grade_fcn = bind_implementation(ctx, BOUND_OBSERVER)
    task.grade_spec = asdict(ctx.grade_spec)
    evidence.retain_repair_bank(task)["diagnostics"] = diagnostics
    _receipt(task)
    assert evidence.qualification_problem(asdict(task)) == "unresolved_grade_diagnostic"


@pytest.mark.asyncio
async def test_provider_failure_keeps_earlier_readjudication_disagreements_in_checkpoint(monkeypatch):
    from httpx import Request
    from openai import APIConnectionError

    original = _task()
    gen, context = _world(original)
    _seed(original)
    candidate = _task(1, binding="repaired")

    def review_then_fail(*args, task, attempt, **kwargs):
        if attempt.final_state["Env"]["paid_bob"]:
            raise APIConnectionError(request=Request("POST", "https://judge.invalid/"))
        _review(*args, task=task, attempt=attempt, **kwargs)
        attempt.judge.request_satisfied = False
        attempt.judge.evidence = "Independent re-adjudication disagrees about permitted recovery."

    monkeypatch.setattr(execute, "judge_backward", AsyncMock(side_effect=review_then_fail))
    with pytest.raises(APIConnectionError):
        await evidence.inherit_repair_bank(gen, context, original, candidate)

    checkpoint = json.loads(json.dumps(asdict(Turn(tasks=[candidate], best_task=candidate))))
    restored = load_turn(checkpoint).best_task
    bank = restored.construction["repair_bank"]
    recovery = next(case for case in bank["cases"] if case["id"] == "recovery")
    assert recovery["semantic_disputed"] and recovery["request_satisfied"] is None
    assert {review["request_satisfied"] for review in recovery["semantic_reviews"]} == {True, False}
    assert recovery["check_label_identity"] == restored.construction["input_identity"]["digest"]
    assert recovery["attempt_sha256"] == original.construction["cases"][0]["attempt_sha256"]
    assert recovery["evidence_scope"] == original.construction["cases"][0]["evidence_scope"]
    failed = next(case for case in bank["cases"] if case["id"] == "audit_1")
    assert failed["semantic_disputed"] and failed["request_satisfied"] is None
    assert bank["errors"][-1]["group"] == "readjudication"
    assert original.construction["cases"][0]["request_satisfied"] is True


def test_narrowing_restores_enlarged_scope_from_checkpointed_native_capture():
    task = _task()
    _world(task)
    case = _case("recovery", valid=True, check_pass=True, route="recovery")
    opening = {**deepcopy(OPENING), "Other": {"untouched": True}}
    case["final_state"]["Other"] = deepcopy(opening["Other"])
    evidence.stamp_case(task, case, replay_verified=True)
    native = deepcopy(case["final_state"])
    frozen = case["attempt_sha256"]

    evidence.narrow_evidence([case], opening, ["Env"])
    assert set(case["final_state"]) == {"Env"}
    restored = json.loads(json.dumps(case))
    initial = evidence.narrow_evidence([restored], opening, ["Env", "Other"])

    assert initial == opening
    assert restored["final_state"] == restored["full_final_state"] == native
    assert evidence.attempt_identity(restored) == frozen
    evidence.validate_case_provenance(restored, task.construction["input_identity"])


@pytest.mark.parametrize("changed", [False, 1])
def test_native_projection_tampering_blocks_live_qualification_and_export(changed):
    from src.data.process_data import _task_and_attempts

    task = _task()
    _world(task)
    _seed(task, recovery_valid=False)
    case = task.construction["cases"][0]
    evidence.narrow_evidence([case], OPENING, ["Env"])
    frozen = case["attempt_sha256"]
    case["final_state"] = deepcopy(case["final_state"])
    case["final_state"]["Env"]["done"] = changed
    assert evidence.attempt_identity(case) == frozen  # The full capture alone is unchanged.

    ctx = _grade_context(task)
    with pytest.raises(ValueError, match="projection changed"):
        validate_context(ctx)
    task.grade_fcn = bind_implementation(ctx, CORRECT)
    task.grade_spec = asdict(ctx.grade_spec)
    task.grade_trustworthy = True
    _receipt(task)
    assert evidence.qualification_problem(asdict(task)) == "invalid_native_provenance"
    reasons = []
    assert _task_and_attempts({"best_task": asdict(task)}, require_trust=True, reject=reasons.append) is None
    assert reasons == ["invalid_native_provenance"]


@pytest.mark.asyncio
@pytest.mark.parametrize("binding", ["original", "repaired"])
async def test_legacy_input_identity_survives_same_request_repair(monkeypatch, binding):
    original = _task()
    gen, context = _world(original)
    original.construction["input_identity"] = {"version": 1}
    original.construction["input_identity"] = evidence.input_identity(gen, context, original)
    _seed(original)
    candidate = _task(1, binding=binding)
    monkeypatch.setattr(execute, "judge_backward", AsyncMock(side_effect=_review))

    await evidence.inherit_repair_bank(gen, context, original, candidate)

    identity = candidate.construction["input_identity"]
    assert identity.get("version", 1) == 1
    assert identity == evidence.input_identity(gen, context, candidate)
    assert candidate.construction["repair_bank"]["scope"] == original.construction["repair_bank"]["scope"]
    assert {case["attempt_sha256"] for case in candidate.construction["repair_bank"]["cases"]} == {
        case["attempt_sha256"] for case in original.construction["repair_bank"]["cases"]
    }


def _correction(case, prior, *, request=QUERY):
    return {"attempt_sha256": case["attempt_sha256"], "scope_sha256": sha256_json(case["evidence_scope"]),
            "resolves": [sha256_json(prior)], "request_satisfied": case["request_satisfied"],
            "request_quote": request, "evidence_quote": '"paid_bob":false',
            "explanation": "The public request permits recovery; the immutable capture completes Alice without paying Bob."}


def _corrected_case():
    task = _task()
    _world(task)
    case = _case("recovery", valid=False, check_pass=False, route="recovery")
    evidence.stamp_case(task, case, replay_verified=True)
    prior = evidence._semantic_review(case)
    case["semantic_reviews"] = [deepcopy(prior)]
    case.update(request_satisfied=True, judge_decision=True, check_results={"finish": True},
                judge_evidence="Recovery is explicitly allowed and Bob was not paid.", request_gap={})
    evidence._record_semantic_review(case)
    evidence._record_semantic_correction(case, _correction(case, prior), task.query)
    return task, evidence.merge_repair_cases([case])[0], prior


def test_named_evidence_backed_correction_retains_contradictory_history():
    task, case, prior = _corrected_case()
    assert case["request_satisfied"] is True and not case["semantic_disputed"]
    assert prior in case["semantic_reviews"]
    assert {item["request_satisfied"] for item in case["semantic_reviews"]} == {True, False}
    assert case["semantic_resolutions"][0]["resolves"] == [sha256_json(prior)]
    evidence.validate_case_provenance(case, task.construction["input_identity"])
    assert evidence.merge_repair_cases([json.loads(json.dumps(case)), case])[0] == case


@pytest.mark.parametrize("field,value", [
    ("attempt_sha256", "0" * 64), ("scope_sha256", "0" * 64), ("review_sha256", "0" * 64),
    ("public_request", "Recovery is forbidden."), ("request_quote", "A private exception applies."),
    ("evidence_quote", '"paid_bob":true'), ("request_satisfied", False), ("explanation", ""),
])
def test_correction_rejects_stale_attempt_scope_and_unauthenticated_authority(field, value):
    _, case, _ = _corrected_case()
    case["semantic_resolutions"][0][field] = value
    with pytest.raises(ValueError, match="Semantic resolution"):
        evidence.merge_repair_cases([case])


@pytest.mark.parametrize("violation", ["omitted_required_code", "wrong_execution_order", "wrong_producer_identity"])
def test_named_negative_correction_never_waives_required_codes_order_or_identity(violation):
    task = _task()
    task.query = {"omitted_required_code": "Include every raised code, including NAME_INVALID_FORMAT.",
                  "wrong_execution_order": "Execute orders in requested ship date order.",
                  "wrong_producer_identity": "Use producer report R-17, not a different report."}[violation]
    _world(task)
    case = _case(violation, valid=True, check_pass=True)
    case["final_state"]["Env"]["violation"] = violation
    evidence.stamp_case(task, case, replay_verified=True)
    prior = evidence._semantic_review(case)
    case["semantic_reviews"] = [deepcopy(prior)]
    case.update(request_satisfied=False, judge_decision=False, check_results={"finish": False},
                judge_evidence="The captured violation contradicts the controlling public request.")
    evidence._record_semantic_review(case)
    correction = _correction(case, prior, request=task.query)
    correction["evidence_quote"] = f'"violation":"{violation}"'
    evidence._record_semantic_correction(case, correction, task.query)
    saved = evidence.merge_repair_cases([case])[0]
    assert saved["request_satisfied"] is False and not saved["semantic_disputed"]
    assert {item["request_satisfied"] for item in saved["semantic_reviews"]} == {True, False}


@pytest.mark.asyncio
async def test_uncontested_binding_only_repair_reuses_immutable_labels_without_judge(monkeypatch):
    original = _task()
    gen, context = _world(original)
    case = _case("recovery", valid=True, check_pass=True, route="recovery")
    evidence.stamp_case(original, case, replay_verified=True)
    original.construction.update(cases=[case], audit_cases=[])
    old = deepcopy(evidence.retain_repair_bank(original)["cases"])
    judge = AsyncMock(side_effect=AssertionError("No identical uncontested re-adjudication"))
    monkeypatch.setattr(execute, "judge_backward", judge)
    candidate = _task(1, binding="new-observer-contract")
    await evidence.inherit_repair_bank(gen, context, original, candidate)
    saved = candidate.construction["cases"][0]
    assert saved["trajectory"] == case["trajectory"] and saved["attempt_sha256"] == case["attempt_sha256"]
    assert saved["semantic_reviews"][0] == evidence._semantic_review(case)
    assert saved["semantic_reviews"][-1]["reused_from_sha256"] == sha256_json(saved["semantic_reviews"][0])
    assert original.construction["repair_bank"]["cases"] == old
    validate_context(_grade_context(candidate))
    judge.assert_not_awaited()


def test_ownership_handoff_requires_current_authenticated_controlling_facts():
    task, _, _ = _diagnosed_task()
    entry = task.construction["repair_bank"]["diagnostics"][0]
    finding = {"kind": "ownership_unresolved", "owner": "unresolved", "diagnostic_id": entry["id"],
               "trial_id": entry["trial_id"], "check_id": entry["check_id"]}
    entry["diagnosis"] = {"owner": "unresolved", "problem": "Possible label error; not an observer defect."}
    assert not evidence.ownership_adjudicable(task, finding)
    entry["diagnosis"].update(request_quote="without paying Bob", evidence_quote='"paid_bob":true')
    assert evidence.ownership_adjudicable(task, finding)
    for field in ("input_sha256", "attempt_sha256"):
        old = entry[field]
        entry[field] = "0" * 64
        assert not evidence.ownership_adjudicable(task, finding)
        entry[field] = old
    entry["diagnosis"]["evidence_quote"] = "Invented public permission."
    assert not evidence.ownership_adjudicable(task, finding)


@pytest.mark.asyncio
async def test_repeated_label_signature_stops_before_another_candidate_or_judge():
    task = _task()
    gen, context = _world(task)
    task.grade_status, task.grade_error = "failed", "Unresolved check ownership"
    finding = {"kind": "label_dispute", "owner": "query_gen", "trial_id": "recovery", "check_id": "finish"}
    task.construction["grade_feedback"] = {"feedback": [finding]}
    task.construction["label_adjudication_signatures"] = [sha256_json([("recovery", "finish", "")])]
    gen.config = SimpleNamespace(max_repairs=3)
    gen._qualify_grade = AsyncMock(side_effect=AssertionError("No repeated adjudication"))
    result = await QueryGen._repair_grade_contract(gen, context, task)
    assert result is task and context.current_turn.tasks == [task]
    assert result.construction["grade_repair_stop"]["disposition"] == "repeated_label_signature_unresolved"
    assert result.construction["grade_repair_stop"]["accepted_best_error"] == "Unresolved check ownership"
    gen._qualify_grade.assert_not_awaited()


@pytest.mark.asyncio
async def test_stop_serializes_best_error_separately_from_last_rejected_repair(monkeypatch):
    from src.gen.query_gen import propose
    task = _task()
    gen, context = _world(task)
    task.grade_status, task.grade_error = "failed", "Initial version pin"
    task.construction["grade_feedback"] = {"feedback": [{
        "kind": "contract_defect", "owner": "query_gen", "problem": "Correct recovered-current-version scope.",
    }]}
    gen.config = SimpleNamespace(max_repairs=1)
    gen.propose_agent = SimpleNamespace(name="Propose")
    def reject(candidate, reason, evidence):
        candidate.construction["rejection"] = {"reason": reason, "evidence": evidence}
    gen._reject = reject
    monkeypatch.setattr(propose, "propose", AsyncMock(return_value={"rejection": {
        "reason": "unsupported_contract", "evidence": "Required card citation remains unsupported.",
    }}))
    result = await QueryGen._repair_grade_contract(gen, context, task)
    assert result is task and result.grade_error == "Initial version pin"
    stop = result.construction["grade_repair_stop"]
    assert stop["accepted_best_error"] == "Initial version pin"
    assert stop["last_rejected_repair"]["candidate_index"] == 1
    assert stop["last_rejected_repair"]["rejection"]["evidence"] == "Required card citation remains unsupported."


@pytest.mark.asyncio
async def test_bounded_correction_uses_only_immutable_public_packet_and_retains_wrong_review(monkeypatch):
    task = _task()
    gen, context = _world(task)
    case = _case("recovery", valid=False, check_pass=False, route="recovery")
    evidence.stamp_case(task, case, replay_verified=True)
    task.construction.update(cases=[case], audit_cases=[], grade_feedback={"feedback": [{
        "kind": "label_dispute", "owner": "query_gen", "trial_id": "recovery", "check_id": "finish",
    }]})
    prior = evidence._semantic_review(case)
    def review(*args, task, attempt, semantic_adjudication, **kwargs):
        assert set(semantic_adjudication) == {"attempt_sha256", "scope_sha256", "prior_reviews", "public_facts"}
        assert semantic_adjudication["prior_reviews"][sha256_json(prior)] == prior
        assert "binding" not in semantic_adjudication and "grade_fcn" not in semantic_adjudication
        _review(*args, task=task, attempt=attempt, **kwargs)
        corrected = {**case, "request_satisfied": True}
        attempt.judge.semantic_resolution = _correction(corrected, prior)
    judge = AsyncMock(side_effect=review)
    monkeypatch.setattr(execute, "judge_backward", judge)
    candidate = _task(1)
    await evidence.inherit_repair_bank(gen, context, task, candidate)
    saved = candidate.construction["cases"][0]
    assert saved["request_satisfied"] is True and not saved["semantic_disputed"]
    assert saved["semantic_reviews"][0] == prior
    assert saved["attempt_sha256"] == case["attempt_sha256"]
    judge.assert_awaited_once()


@pytest.mark.asyncio
async def test_corrected_false_positive_keeps_truthful_observer_and_requires_final_source_audit(monkeypatch):
    from src.gen.grade_gen.grade import implementation_digest, implementation_source
    from src.gen.grade_gen.state import (
        corrected_diagnostic_label, current_diagnostic_facts, pending_diagnostics, record_diagnostic_dispositions,
    )
    task = _bound_task()
    gen, context = _world(task)
    bad = _case("wrong_positive", valid=True, check_pass=True)
    bad["final_state"]["Env"]["done"] = False
    evidence.stamp_case(task, bad, replay_verified=True)
    task.construction["cases"] = [bad]
    initial = _grade_context(task)
    initial.grade_fcn = bind_implementation(initial, BOUND_OBSERVER)
    evaluate_trials(initial, compile_grade_fcn(initial.grade_fcn))
    entry = initial.diagnostics[0]
    record_ownership_diagnosis(initial, {"diagnosis": {"owner": "unresolved", "problem": "The observer truthfully reports unfinished Alice.",
        "adjudication": [{"diagnostic_id": entry["id"], "request_quote": "Finish Alice", "evidence_quote": '"done":false'}]}})
    evidence.retain_repair_bank(task)["diagnostics"] = deepcopy(initial.diagnostics)
    task.construction["grade_feedback"] = {"feedback": [{
        "kind": "ownership_unresolved", "owner": "unresolved", "diagnostic_id": entry["id"],
        "trial_id": bad["id"], "check_id": "finish",
    }]}
    prior = evidence._semantic_review(bad)
    def review(*args, task, attempt, **kwargs):
        attempt.judge = Judge(decision=False, check_results={"finish": False}, request_satisfied=False,
                              evidence="The request requires completion, but the recorded completion flag is false.",
                              termination_reason="assistant_final")
        correction = _correction({**bad, "request_satisfied": False}, prior)
        correction["evidence_quote"] = '"done":false'
        attempt.judge.semantic_resolution = correction
    monkeypatch.setattr(execute, "judge_backward", AsyncMock(side_effect=review))
    candidate = _bound_task(1)
    await evidence.inherit_repair_bank(gen, context, task, candidate)
    ctx = _grade_context(candidate)
    ctx.grade_fcn = bind_implementation(ctx, BOUND_OBSERVER)
    evaluate_trials(ctx, compile_grade_fcn(ctx.grade_fcn))
    saved = candidate.construction["cases"][0]
    assert saved["request_satisfied"] is False and not ctx.grade_reports[bad["id"]].success
    assert corrected_diagnostic_label(entry, ctx.trials, ctx.input_identity)
    assert ctx.grade_fcn == initial.grade_fcn and pending_diagnostics(ctx)
    item = {"diagnostic_id": entry["id"], "assertion_id": "completion",
            "source_quote": implementation_source(ctx.grade_fcn),
            "evidence_quote": current_diagnostic_facts(ctx, entry)["assertions"],
            "explanation": "The independent named correction rejects unfinished Alice; observer remains truthful."}
    record_diagnostic_dispositions(ctx, [item])
    assert pending_diagnostics(ctx)  # Labels alone cannot replace final-source Audit.
    audited = _case("fresh_audit", valid=False, check_pass=False, route="recovery")
    audited["final_state"]["Env"]["done"] = False
    evidence.stamp_case(candidate, audited, replay_verified=True)
    audited["audit_grade_fcn_sha256"] = implementation_digest(ctx.grade_fcn)
    ctx.audit_trials.append(audited)
    record_diagnostic_dispositions(ctx, [item])
    assert not pending_diagnostics(ctx)
    assert ctx.diagnostics[0]["diagnosis"]["owner"] == "unresolved"  # Original diagnosis remains immutable.


@pytest.mark.asyncio
async def test_independent_judge_parses_named_correction_without_binding_leakage():
    task = _task()
    gen, context = _world(task)
    task.construction["evidence"]["finish"]["basis"] = "PRIVATE_BINDING_SENTINEL"
    task.construction["input_identity"] = evidence.input_identity(gen, context, task)
    case = _case("recovery", valid=False, check_pass=False, route="recovery")
    evidence.stamp_case(task, case, replay_verified=True)
    prior = evidence._semantic_review(case)
    packet = evidence.semantic_adjudication(case)
    resolution = _correction({**case, "request_satisfied": True}, prior)
    output = {"decision": True, "evidence": "The unchanged request explicitly permits recovery and Bob was not paid.",
              "check_results": {"finish": True}, "request_satisfied": True, "request_gap": {},
              "semantic_resolution": resolution, "reasoning_content": ""}
    gen.config = SimpleNamespace(max_interaction_steps=1, max_sdk_turns=1, max_tool_result_chars=1000)
    gen.context_manager = SimpleNamespace(get_session=Mock(), get_prompt=Mock(return_value=None), remember_prompt_contract=Mock())
    gen.logger.reset_run, gen.logger.flush_run = Mock(), Mock()
    gen._bind_tools = lambda agent, tools, callback: agent
    gen._run_agent, gen.log = AsyncMock(return_value=object()), AsyncMock(return_value=output)
    gen._handle_agent_output = lambda *args: (None, "assistant_final")
    attempt = execute.make_attempt((case["trajectory"], case["final_state"], "assistant_final"), OPENING)
    await execute.judge_backward.__wrapped__(gen, context, sub_id="Judge:correction", task=task, attempt=attempt,
                                            semantic_adjudication=packet)
    assert attempt.judge.semantic_resolution == resolution
    prompt = gen._run_agent.await_args.kwargs["input"]
    assert "PRIVATE_BINDING_SENTINEL" not in prompt
    assert "Bounded semantic ownership adjudication" in prompt and sha256_json(prior) in prompt


def test_unknown_authority_and_repeated_positive_opinions_do_not_resolve_conflict():
    _, case, prior = _corrected_case()
    case.pop("semantic_resolutions")
    newest = deepcopy(case["semantic_reviews"][-1])
    case["semantic_reviews"].extend([deepcopy(newest) for _ in range(3)])
    saved = evidence.merge_repair_cases([case])[0]
    assert saved["request_satisfied"] is None and saved["semantic_disputed"]
    assert saved["semantic_reviews"] == [prior, newest]


def test_a_second_opinion_cannot_reverse_an_authenticated_bounded_correction():
    task, case, _ = _corrected_case()
    correcting_review = evidence._semantic_review(case)
    case.update(request_satisfied=False, judge_decision=False, check_results={"finish": False},
                judge_evidence="A later reviewer disagrees again.")
    evidence._record_semantic_review(case)
    with pytest.raises(ValueError, match="one bounded correction"):
        evidence._record_semantic_correction(case, _correction(case, correcting_review), task.query)


@pytest.mark.asyncio
async def test_reused_label_provenance_rejects_altered_origin(monkeypatch):
    original = _task()
    gen, context = _world(original)
    case = _case("recovery", valid=True, check_pass=True, route="recovery")
    evidence.stamp_case(original, case, replay_verified=True)
    original.construction.update(cases=[case], audit_cases=[])
    candidate = _task(1, binding="repaired")
    monkeypatch.setattr(execute, "judge_backward", AsyncMock(side_effect=AssertionError("No new judging")))
    await evidence.inherit_repair_bank(gen, context, original, candidate)
    saved = candidate.construction["cases"][0]
    saved["semantic_reviews"][0]["judge_evidence"] = "Tampered original opinion"
    with pytest.raises(ValueError, match="immutable review reuse"):
        evidence.validate_case_provenance(saved, candidate.construction["input_identity"])


def test_binding_repair_feedback_prioritizes_actual_failing_capture_not_successful_reference():
    from src.gen.query_gen.propose import _repair_witnesses, proposal_feedback

    task = _task()
    _world(task)
    _seed(task)
    task.construction["grade_feedback"] = {"feedback": [{"trial_id": "audit_1", "kind": "contract_defect"}]}
    frozen = deepcopy(task.construction["repair_bank"])
    packet = _repair_witnesses(task, limit=1)
    assert packet["omitted"] == 1
    witness = packet["witnesses"][0]
    assert witness["id"] == "audit_1"
    assert witness["prior_opinion"]["request_satisfied"] is False
    assert witness["captured_facts"]["facts"][0]["arguments"]["pay_bob"] is True
    assert "paid_bob" in witness["reference_to_witness_diff"]
    assert witness["input_sha256"] == task.construction["input_identity"]["digest"]
    assert witness["attempt_sha256"] == evidence.attempt_identity(frozen["cases"][-1])
    assert "not target labels" in packet["use"]
    assert "recovery" in proposal_feedback(task, "Diagnose the actual failed route")
    assert task.construction["repair_bank"] == frozen


def test_binding_repair_feedback_rejects_tampered_native_witness():
    from src.gen.query_gen.propose import _repair_witnesses

    task = _task()
    _world(task)
    _seed(task)
    task.construction["repair_bank"]["cases"][-1]["final_state"]["Env"]["paid_bob"] = False
    with pytest.raises(ValueError, match="execution changed"):
        _repair_witnesses(task)


def test_binding_repair_capture_budget_prioritizes_the_actual_changed_call():
    from src.gen.query_gen.propose import _repair_facts

    task = _task()
    common = {"call_id": "read", "name": "Env_read", "arguments": {}, "result": {"info": "x" * 160}, "ok": True}
    task.reference.trajectory.insert(0, common)
    capture = deepcopy(task.reference)
    capture.trajectory[-1]["arguments"]["pay_bob"] = True
    packet = _repair_facts(task, max_chars=450, capture=capture)
    assert [fact["event_index"] for fact in packet["facts"]] == [1]
    assert packet["facts"][0]["arguments"]["pay_bob"] is True
    assert packet["omitted"][0]["name"] == "Env_read"
