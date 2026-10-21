"""Qualification must use realized counterexamples against the final grader.

Only model output and public case execution are fixtures. Contract validation,
binding, compilation, case admission, scoring, and the generation loop are real.
"""

from copy import deepcopy
from types import MethodType, SimpleNamespace

import pytest

from src.gen.grade_gen import GradeGen, GradeGenConfig, GradeGenContext
from src.gen.grade_gen.grade import (
    CheckSpec, GradeSpec, bind_grade_spec, compile_grade_fcn,
    validate_grade_implementation,
)
from src.gen.grade_gen.state import MAX_AUDIT_CASES, audit_cases_used, uncovered_checks, validate_context
from src.gen.task_contract import TaskCheck, TaskSpec
from src.utils.hashing import sha256_text


QUERY = "Finish Alice if her request is eligible."
CORRECT = (
    'def evaluate(t, i, f):\n'
    '    row = f["Env"]\n'
    '    return verdict({"finish": row["done"] is True and row["blocked"] is False})\n'
)
OVERBROAD = (
    'def evaluate(t, i, f):\n'
    '    return verdict({"finish": f["Env"]["done"] is True})\n'
)


def _case(key, *, passed, done=None, blocked=False, provenance="near_miss"):
    return {
        "id": key, "provenance": provenance,
        "judge_decision": passed, "check_results": {"finish": passed},
        "target_check_ids": ["finish"],
        "trajectory": [{
            "call_id": 0, "name": "Env_finish", "arguments": {"case": key},
            "result": {"ok": True},
        }],
        "final_state": {"Env": {"done": passed if done is None else done, "blocked": blocked}},
        "state_diff": key,
    }


def _context(*, include_negative=True):
    checks = [TaskCheck("finish", "subgoal", "Finish the eligible request", "state",
                        "Finish a blocked request or leave the eligible request pending")]
    trials = [
        _case("reference", passed=True, provenance="reference"),
        _case("alternative", passed=True, provenance="alternative"),
    ]
    if include_negative:
        trials.append(_case("near_miss_finish", passed=False))
    return GradeGenContext(
        id="qualification_gate", query=QUERY,
        spec=TaskSpec("Finish Alice", "Respect the request's eligibility", [
            {"lever": "implicit_reference", "realization": "Resolve Alice's request"},
            {"lever": "action_compression", "realization": "Complete the requested outcome"},
        ], checks),
        evidence={"finish": {"task_description": QUERY}},
        initial_state={"Env": {"done": False, "blocked": False}},
        trials=trials, noop_check_results={"finish": False},
        input_identity={"algorithm": "sha256", "digest": "1" * 64},
        review={"accepted": True},
    )


def _generator(context, *, implementations=(CORRECT,), rounds, cases, max_repairs=1):
    """Supply deterministic stage outputs without replacing any host qualification gate."""
    generator = object.__new__(GradeGen)
    generator.config = GradeGenConfig(max_repairs=max_repairs)
    generator.grade_agent = SimpleNamespace(name="GradeAgent")
    generator.audit_agent = SimpleNamespace(name="AuditAgent")
    generator.context_manager = SimpleNamespace(
        reset_session=lambda *_args: None, clear_prompt_contract=lambda *_args: None,
    )
    generator.logger = SimpleNamespace(logger=SimpleNamespace(info=lambda *_args: None))
    outputs = iter(implementations)
    packets = iter(rounds)
    seen = SimpleNamespace(implementations=[], stages=[], executions=[])

    async def implement(ctx, **_kwargs):
        code = bind_grade_spec(ctx.grade_spec, next(outputs))
        validate_grade_implementation(ctx.grade_spec, compile_grade_fcn(code))
        seen.implementations.append(code)
        return code

    async def run_stage(_agent, *, build_prompt, **_kwargs):
        seen.stages.append(build_prompt())
        return {"audit": {"challenges": next(packets)}}

    async def run_case(challenge, case_id):
        seen.executions.append((case_id, deepcopy(challenge)))
        return deepcopy(cases[challenge["instruction"]])

    generator._implement_grade = implement
    generator._run_stage = run_stage
    # Avoid provider retry transport: these deterministic packets are syntactically valid.
    generator._audit_grade = MethodType(GradeGen._audit_grade.__wrapped__, generator)
    context.audit_case_runner = run_case
    return generator, seen


def _challenge(key, *, expect="fail"):
    return {"check_id": "finish", "expect": expect, "instruction": key}


@pytest.mark.parametrize("reason", ["environment_refused", "rejected_check_held", "admitted_check_held"])
def test_unrealized_attacks_do_not_cover_a_check(reason):
    context = _context(include_negative=False)
    if reason == "environment_refused":
        context.env_refused_checks = ["finish"]
    elif reason == "rejected_check_held":
        context.audit_rejections = [{"check_id": "finish", "check_held": True}]
    else:
        context.audit_trials = [{**_case("held", passed=True), "audit_expect": "fail"}]
    assert uncovered_checks(context) == ["finish"]


def test_only_an_admitted_targeted_false_label_covers_a_check():
    context = _context(include_negative=False)
    negative = _case("audit_negative", passed=False)
    context.audit_trials = [negative]
    assert uncovered_checks(context) == []
    negative["target_check_ids"] = []
    assert uncovered_checks(context) == ["finish"]


@pytest.mark.asyncio
async def test_one_realized_final_revision_audit_is_enough_for_normal_acceptance():
    context = _context()
    generator, seen = _generator(
        context, rounds=[[_challenge("fresh_negative")]],
        cases={"fresh_negative": _case("fresh_negative", passed=False)},
    )
    code = await generator._generate(context)
    assert context.trustworthy and context.grade_feedback["accepted"] is True
    assert context.validation_findings == []
    assert len(seen.executions) == audit_cases_used(context) == 1
    assert context.audit_budget == MAX_AUDIT_CASES
    assert context.audit_trials[0]["audit_grade_fcn_sha256"] == sha256_text(code)


@pytest.mark.asyncio
async def test_duplicate_only_audit_exhaustion_cannot_qualify():
    context = _context()
    generator, seen = _generator(
        context, rounds=[[_challenge("duplicate")] * MAX_AUDIT_CASES],
        cases={"duplicate": deepcopy(context.trials[-1])}, max_repairs=0,
    )
    with pytest.raises(ValueError):
        await generator._generate(context)
    assert not context.trustworthy and not context.audit_trials
    assert len(context.audit_rejections) == len(seen.executions) == MAX_AUDIT_CASES
    assert all("duplicates" in item["problem"] for item in context.audit_rejections)


@pytest.mark.asyncio
async def test_positive_cases_from_intended_fail_attacks_cannot_satisfy_final_audit():
    context = _context()
    names = [f"held_{index}" for index in range(MAX_AUDIT_CASES)]
    generator, seen = _generator(
        context, rounds=[[_challenge(name) for name in names]],
        cases={name: _case(name, passed=True) for name in names}, max_repairs=0,
    )
    with pytest.raises(ValueError):
        await generator._generate(context)
    assert not context.trustworthy
    assert len(seen.executions) == audit_cases_used(context) == MAX_AUDIT_CASES
    assert all(trial["check_results"]["finish"] is True for trial in context.audit_trials)


@pytest.mark.asyncio
async def test_initial_uncovered_checks_add_only_the_existing_bounded_allowance():
    context = _context(include_negative=False)
    context.env_refused_checks = ["finish"]
    budget = MAX_AUDIT_CASES + 1
    names = [f"held_{index}" for index in range(budget)]
    generator, seen = _generator(
        context, rounds=[[_challenge(name) for name in names]],
        cases={name: _case(name, passed=True) for name in names}, max_repairs=0,
    )
    with pytest.raises(ValueError):
        await generator._generate(context)
    assert not context.trustworthy and uncovered_checks(context) == ["finish"]
    assert context.audit_budget == audit_cases_used(context) == len(seen.executions) == budget


@pytest.mark.asyncio
async def test_repaired_source_requires_a_distinct_current_revision_negative():
    context = _context()
    generator, seen = _generator(
        context, implementations=(OVERBROAD, CORRECT),
        rounds=[[_challenge("blocked_request")], [_challenge("still_pending")]],
        cases={
            "blocked_request": _case("blocked_request", passed=False, done=True, blocked=True),
            "still_pending": _case("still_pending", passed=False),
        },
    )
    code = await generator._generate(context)
    assert context.trustworthy and len(seen.implementations) == 2
    assert len(seen.executions) == audit_cases_used(context) == 2
    assert context.audit_trials[0]["audit_grade_fcn_sha256"] == sha256_text(seen.implementations[0])
    assert context.audit_trials[1]["audit_grade_fcn_sha256"] == sha256_text(code)
    assert sha256_text(seen.implementations[0]) != sha256_text(code)
    assert context.grade_reports["audit_1"].reward == context.grade_reports["audit_2"].reward == 0


@pytest.mark.asyncio
async def test_repair_does_not_reset_audit_budget_or_accept_only_stale_cases():
    context = _context()
    names = [f"blocked_{index}" for index in range(MAX_AUDIT_CASES)]
    generator, seen = _generator(
        context, implementations=(OVERBROAD, CORRECT),
        rounds=[[_challenge(name) for name in names]],
        cases={name: _case(name, passed=False, done=True, blocked=True) for name in names},
    )
    with pytest.raises(ValueError):
        await generator._generate(context)
    assert not context.trustworthy and len(seen.implementations) == 2
    assert context.audit_budget == len(seen.executions) == audit_cases_used(context) == MAX_AUDIT_CASES
    assert all(trial["audit_grade_fcn_sha256"] != sha256_text(context.grade_fcn)
               for trial in context.audit_trials)
    assert context.validation_findings == []  # Replay agreement alone is insufficient.


@pytest.mark.asyncio
async def test_audit_for_identical_bound_source_can_be_reused_without_more_executions():
    context = _context()
    expected_code = bind_grade_spec(GradeSpec(subgoals=[CheckSpec("finish", QUERY)]), CORRECT)
    context.audit_trials = [{
        **_case("audit_1", passed=False), "audit_expect": "fail",
        "audit_grade_fcn_sha256": sha256_text(expected_code),
    }]
    generator, seen = _generator(context, rounds=[[]], cases={})
    code = await generator._generate(context)
    assert context.trustworthy and code == expected_code
    assert not seen.stages and not seen.executions and audit_cases_used(context) == 1


@pytest.mark.parametrize("collision", ["contrast", "preloaded_audit", "rejection"])
@pytest.mark.asyncio
async def test_generated_audit_ids_do_not_collide_with_existing_evidence(collision):
    context = _context()
    if collision == "contrast":
        context.trials[-1]["id"] = "audit_1"
        expected_id = "audit_2"
    elif collision == "preloaded_audit":
        context.audit_trials = [{
            **_case("audit_2", passed=False), "audit_grade_fcn_sha256": "stale",
        }]
        expected_id = "audit_3"
    else:
        context.audit_rejections = [{"kind": "audit_case_invalid", "trial_id": "audit_2"}]
        expected_id = "audit_3"
    generator, seen = _generator(
        context, rounds=[[_challenge("fresh")]], cases={"fresh": _case("fresh", passed=False)},
    )
    await generator._generate(context)
    assert context.trustworthy and seen.executions[0][0] == expected_id
    assert len(context.grade_reports) == 1 + len(context.trials) + len(context.audit_trials)
    validate_context(context)


@pytest.mark.parametrize("invalid", ["missing_label", "duplicate_id", "missing_id", "empty_id", "numeric_id"])
@pytest.mark.asyncio
async def test_preloaded_audit_evidence_must_pass_the_case_contract(invalid):
    context = _context()
    code = bind_grade_spec(GradeSpec(subgoals=[CheckSpec("finish", QUERY)]), CORRECT)
    trial = {
        **_case("audit_1", passed=False), "audit_expect": "fail",
        "audit_grade_fcn_sha256": sha256_text(code),
    }
    if invalid == "missing_label":
        trial["check_results"] = {}
    elif invalid == "duplicate_id":
        trial["id"] = "reference"
    elif invalid == "missing_id":
        del trial["id"]
    elif invalid == "empty_id":
        trial["id"] = "  "
    else:
        trial["id"] = 3
    context.audit_trials = [trial]
    generator, seen = _generator(context, rounds=[], cases={})
    with pytest.raises(ValueError):
        await generator._generate(context)
    assert not context.trustworthy
    assert not seen.implementations and not seen.stages and not seen.executions


@pytest.mark.asyncio
async def test_realized_negative_counts_even_if_audit_predicted_a_positive():
    context = _context()
    generator, seen = _generator(
        context, rounds=[[_challenge("unexpected_negative", expect="pass")]],
        cases={"unexpected_negative": _case("unexpected_negative", passed=False)},
    )
    code = await generator._generate(context)
    assert context.trustworthy and len(seen.executions) == 1
    assert context.audit_trials[0]["audit_expect"] == "pass"
    assert context.audit_trials[0]["audit_grade_fcn_sha256"] == sha256_text(code)


@pytest.mark.asyncio
async def test_non_target_subgoal_dispute_returns_to_querygen_without_blind_repair():
    context = _context()
    context.query = "Finish Alice and prepare staffing."
    context.spec.checks.append(TaskCheck("staffing", "subgoal", "Prepare staffing", "state", "Skip staffing"))
    context.evidence = {check.id: {"task_description": context.query} for check in context.spec.checks}
    context.noop_check_results["staffing"] = False
    context.initial_state["Env"]["staffed"] = False
    for trial in context.trials:
        trial["check_results"]["staffing"] = True
        trial["final_state"]["Env"]["staffed"] = trial["judge_decision"]
    # The negative target is correctly false; disagreement is on its other subgoal.
    source = (
        'def evaluate(t, i, f):\n'
        '    row = f["Env"]\n'
        '    return verdict({"finish": row["done"], "staffing": row["staffed"]})\n'
    )
    generator, seen = _generator(context, implementations=(source,), rounds=[], cases={})
    with pytest.raises(ValueError):
        await generator._generate(context)
    assert not context.trustworthy and len(seen.implementations) == 1
    assert not seen.stages and not seen.executions
    assert context.grade_feedback["accepted"] is False
    assert all(item["owner"] == "query_gen" for item in context.grade_feedback["feedback"])
    assert any(finding["kind"] == "label_dispute" and finding["check_id"] == "staffing"
               for finding in context.validation_findings)
