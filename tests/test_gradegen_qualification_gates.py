"""Qualification gates: realized audits, contract fidelity, and fixed evidence scope."""

import asyncio

import json
from copy import deepcopy
from dataclasses import asdict

from types import MethodType, SimpleNamespace

from unittest.mock import AsyncMock, Mock

import pytest

from src.gen import GenContextManager
from src.utils.trajectory import normalize_trajectory
from src.gen.grade_gen import contrast
from src.gen.grade_gen.evidence import run_audit_case

from src.gen.grade_gen.grade import implementation_digest, implementation_source
from src.gen.grade_gen import GradeGen, GradeGenConfig, GradeGenContext, bind_implementation
from src.gen.grade_gen.grade import (
    CheckSpec, GradeSpec, bind_grade_spec, compile_grade_fcn, grade_spec_from_contract,
    validate_grade_implementation,
)
from src.gen.grade_gen.state import (
    BLOCKING_KINDS, BOUND_POLICY_VERSION, MAX_AUDIT_CASES, audit_cases_used, audited,
    development_trials, evaluate_trials, parse_audit,
    select_evidence_envs, uncovered_checks, validate_context,
    diagnostic_blockers, pending_diagnostics, parse_diagnostic_dispositions, render_mismatch_rationales,
)
from src.gen.task_contract import TaskCheck, TaskSpec, parse_task_spec
from src.gen.query_gen.query import Attempt, Judge, Task
import src.gen.query_gen.execute as execute_stage
import src.gen.query_gen.review as review_stage

from src.utils.decorator import ContextOverflowError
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
        "request_satisfied": passed,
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
    seen = SimpleNamespace(implementations=[], feedback=[], stages=[], executions=[])

    async def implement(ctx, **_kwargs):
        code = bind_implementation(ctx, next(outputs))
        validate_grade_implementation(ctx.grade_spec, compile_grade_fcn(code))
        seen.implementations.append(code)
        seen.feedback.append(deepcopy(_kwargs.get("feedback")))
        return code

    async def run_stage(_agent, *, build_prompt, **_kwargs):
        seen.stages.append(build_prompt())
        packet = next(packets)
        if callable(packet):
            packet = packet(context)
        return {"audit": packet if isinstance(packet, dict) else {"challenges": packet}}

    async def run_case(challenge, case_id):
        seen.executions.append((case_id, deepcopy(challenge)))
        case = cases[challenge["instruction"]]
        if isinstance(case, BaseException):
            raise case
        return deepcopy(case)

    generator._implement_grade = implement
    generator._run_stage = run_stage
    # Avoid provider retry transport: these deterministic packets are syntactically valid.
    generator._audit_grade = MethodType(GradeGen._audit_grade.__wrapped__, generator)
    context.audit_case_runner = run_case
    return generator, seen


def _challenge(key, *, expect="fail"):
    return {"check_id": "finish", "expect": expect, "instruction": key}


STATEFUL_ON_REPEAT = '''
seen = set()
def evaluate(t, i, f):
    key = repr((t, f))
    row = f["Env"]
    passed = row["done"] is True and row["blocked"] is False
    if key in seen:
        passed = not passed
    seen.add(key)
    return verdict({"finish": passed})
'''

DETERMINISTIC_CACHE = '''
cache = {}
hits = 0
def evaluate(t, i, f):
    global hits
    row = f["Env"]
    key = (row["done"], row["blocked"])
    if key not in cache:
        cache[key] = row["done"] is True and row["blocked"] is False
    hits += 1
    return verdict({"finish": (cache[key], {"cache_hits": hits})})
'''


def test_module_that_passes_every_input_once_fails_reproducibility_qualification():
    context = _context()
    spec = grade_spec_from_contract(context.spec, context.evidence)
    code = bind_grade_spec(spec, STATEFUL_ON_REPEAT)
    once = compile_grade_fcn(code)
    for attempt in [{"trajectory": [], "final_state": context.initial_state, "judge_decision": False},
                    *development_trials(context)]:
        report = once.evaluate(attempt["trajectory"], context.initial_state, attempt["final_state"])
        assert not report.error and report.success is attempt["judge_decision"]
    evaluate_trials(context, compile_grade_fcn(code))
    assert all(not report.error for report in context.grade_reports.values())
    assert any(finding["kind"] == "reproducibility_mismatch"
               and finding["probe"] == "repeated input" for finding in context.validation_findings)
    assert "reproducibility_mismatch" in BLOCKING_KINDS


def test_reference_negative_reference_exposes_cross_input_module_state():
    context = _context()
    code = bind_grade_spec(grade_spec_from_contract(context.spec, context.evidence), '''
previous = None
def evaluate(t, i, f):
    global previous
    current = t[0]["arguments"]["case"] if t else "noop"
    row = f["Env"]
    passed = row["done"] is True and row["blocked"] is False
    if current == "reference" and previous == "near_miss_finish":
        passed = False
    previous = current
    return verdict({"finish": passed})
''')
    evaluate_trials(context, compile_grade_fcn(code))
    assert not any(finding["kind"] == "check_mismatch" for finding in context.validation_findings)
    assert any(finding["kind"] == "reproducibility_mismatch"
               and finding["probe"] == "reference-negative-reference"
               for finding in context.validation_findings)


def test_fresh_compile_refuses_reward_dependent_on_warmed_module_state():
    context = _context()
    code = bind_grade_spec(grade_spec_from_contract(context.spec, context.evidence), '''
ready = False
def evaluate(t, i, f):
    global ready
    if f.get("prime"):
        ready = True
    row = f["Env"]
    return verdict({"finish": ready and row["done"] is True and row["blocked"] is False})
''')
    grader = compile_grade_fcn(code)
    grader.evaluate([], context.initial_state, {"prime": True, "Env": context.initial_state["Env"]})
    evaluate_trials(context, grader)
    assert context.grade_reports["reference"].success
    assert {finding.get("probe") for finding in context.validation_findings} == {"fresh compile parity"}


@pytest.mark.asyncio
async def test_stateful_defect_uses_existing_grade_repair_before_any_audit():
    context = _context()
    generator, seen = _generator(
        context, implementations=(STATEFUL_ON_REPEAT, CORRECT),
        rounds=[[_challenge("fresh_negative")]],
        cases={"fresh_negative": _case("fresh_negative", passed=False)}, max_repairs=1,
    )
    await generator._generate(context)
    assert context.trustworthy and len(seen.implementations) == 2
    assert any("reward vector changes" in item["problem"] for item in seen.feedback[1]["feedback"])
    assert len(seen.executions) == 1 and context.audit_budget == MAX_AUDIT_CASES
    assert audited(context) and context.validation_findings == []


@pytest.mark.asyncio
async def test_deterministic_cache_qualifies_with_unchanged_rewards_and_case_caps():
    context = _context()
    generator, seen = _generator(
        context, implementations=(DETERMINISTIC_CACHE,),
        rounds=[[_challenge("fresh_negative")]],
        cases={"fresh_negative": _case("fresh_negative", passed=False)}, max_repairs=0,
    )
    code = await generator._generate(context)
    assert context.trustworthy and context.validation_findings == []
    assert len(seen.implementations) == len(seen.executions) == 1
    assert context.audit_budget == MAX_AUDIT_CASES and generator.config.max_repairs == 0
    assert len(context.trials) == 3 and len(context.audit_trials) == 1
    cached = compile_grade_fcn(code)
    for attempt in development_trials(context) * 2:
        report = cached.evaluate(attempt["trajectory"], context.initial_state, attempt["final_state"])
        assert not report.error and report.success is attempt["judge_decision"]
        assert report.reward == (1.0 if attempt["judge_decision"] else 0.0)


def test_reproducibility_cpu_work_is_bounded_by_existing_admitted_inputs(monkeypatch):
    context = _context()
    code = bind_grade_spec(grade_spec_from_contract(context.spec, context.evidence), CORRECT)
    calls = []
    compilations = []

    def counted_compile(source, **kwargs):
        compilations.append(source)
        module = compile_grade_fcn(source, **kwargs)
        evaluate = module.evaluate

        def counted_evaluate(*args, **options):
            calls.append(args)
            return evaluate(*args, **options)

        module.evaluate = counted_evaluate
        return module

    module = counted_compile(code, execution_timeout=10.0)
    monkeypatch.setattr("src.gen.grade_gen.state.compile_grade_fcn", counted_compile)
    evaluate_trials(context, module)
    count = 1 + len(development_trials(context))
    assert len(calls) <= 4 * count + 3 and len(compilations) <= 2
    assert module.execution_timeout == 10.0 and context.validation_findings == []


@pytest.mark.asyncio
async def test_stateful_defect_cannot_add_repairs_or_spend_audit_cases_to_qualify():
    context = _context()
    generator, seen = _generator(context, implementations=(STATEFUL_ON_REPEAT,),
                                 rounds=[], cases={}, max_repairs=0)
    with pytest.raises(ValueError, match="repair budget"):
        await generator._generate(context)
    assert not context.trustworthy and len(seen.implementations) == 1
    assert seen.executions == [] and seen.stages == []
    assert context.audit_budget == MAX_AUDIT_CASES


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
    assert context.audit_trials[0]["audit_grade_fcn_sha256"] == implementation_digest(code)


def _preservation_context():
    context = _context()
    context.query = "Finish Alice and keep the other record intact."
    context.spec.checks.append(TaskCheck("keep", "constraint", "Keep the other record intact",
                                        "preservation", "Change the other record"))
    context.evidence = {check.id: {"task_description": context.query} for check in context.spec.checks}
    context.noop_check_results["keep"] = True
    context.initial_state["Env"]["kept"] = True
    for trial in context.trials:
        trial["check_results"]["keep"] = True
        trial["final_state"]["Env"]["kept"] = True
    broken = _case("near_miss_keep", passed=False, done=True)
    broken.update(check_results={"finish": True, "keep": False}, target_check_ids=["keep"])
    broken["final_state"]["Env"]["kept"] = False
    context.trials.append(broken)
    return context


@pytest.mark.parametrize("check_id, label, message", [
    ("finish", True, "no-op satisfies a subgoal"),
    ("keep", False, "no-op fails a preservation constraint"),
])
@pytest.mark.asyncio
async def test_inconsistent_noop_kind_stops_before_any_grade_or_audit(check_id, label, message):
    context = _preservation_context()
    context.noop_check_results[check_id] = label
    for trial in context.trials:
        trial["trajectory"] = normalize_trajectory(trial["trajectory"])
    snapshot = deepcopy((context.spec, context.evidence, context.noop_check_results, context.trials))
    generator, seen = _generator(context, rounds=[], cases={})

    with pytest.raises(ValueError, match=message):
        await generator._generate(context)

    assert not context.trustworthy and not context.grade_fcn
    assert not seen.implementations and not seen.stages and not seen.executions
    assert (context.spec, context.evidence, context.noop_check_results, context.trials) == snapshot


@pytest.mark.parametrize("renamed_transport_ids", [False, True])
@pytest.mark.asyncio
async def test_duplicate_only_audit_exhaustion_cannot_qualify(renamed_transport_ids):
    context = _context()
    duplicate = deepcopy(context.trials[-1])
    if renamed_transport_ids:
        duplicate["trajectory"][0]["call_id"] = 99
    generator, seen = _generator(
        context, rounds=[[_challenge("duplicate")] * MAX_AUDIT_CASES],
        cases={"duplicate": duplicate}, max_repairs=0,
    )
    with pytest.raises(ValueError, match="final implementation"):
        await generator._generate(context)
    assert not context.trustworthy and not context.audit_trials
    assert len(context.audit_rejections) == len(seen.executions) == MAX_AUDIT_CASES
    assert all("duplicates" in item["problem"] for item in context.audit_rejections)


@pytest.mark.asyncio
async def test_unrealized_attacks_are_positive_evidence_once_the_check_is_covered():
    context = _context()
    names = [f"held_{index}" for index in range(MAX_AUDIT_CASES)]
    generator, seen = _generator(
        context, rounds=[[_challenge(name) for name in names]],
        cases={name: _case(name, passed=True) for name in names}, max_repairs=0,
    )
    await generator._generate(context)
    assert context.trustworthy
    assert len(seen.executions) == audit_cases_used(context) == MAX_AUDIT_CASES
    assert all(context.grade_reports[trial["id"]].success for trial in context.audit_trials)


@pytest.mark.asyncio
async def test_an_uncovered_check_gets_one_extra_case_and_needs_a_realized_negative():
    context = _context(include_negative=False)
    context.env_refused_checks = ["finish"]
    generator, seen = _generator(
        context, rounds=[[_challenge("negative")]], cases={"negative": _case("negative", passed=False)}, max_repairs=0,
    )
    await generator._generate(context)
    assert context.trustworthy and uncovered_checks(context) == []
    assert context.audit_budget == MAX_AUDIT_CASES + 1 and len(seen.executions) == 1


@pytest.mark.asyncio
async def test_an_uncovered_check_without_any_admitted_attempt_cannot_qualify():
    context = _context(include_negative=False)
    budget = MAX_AUDIT_CASES + 1
    generator, seen = _generator(
        context, rounds=[[_challenge("pass", expect="pass")]] * budget,
        cases={"pass": _case("pass", passed=True)}, max_repairs=0,
    )
    with pytest.raises(ValueError, match="lacks an executed negative"):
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
    assert context.audit_trials[0]["audit_grade_fcn_sha256"] == implementation_digest(seen.implementations[0])
    assert context.audit_trials[1]["audit_grade_fcn_sha256"] == implementation_digest(code)
    assert sha256_text(seen.implementations[0]) != sha256_text(code)
    assert context.grade_reports["audit_1"].reward == context.grade_reports["audit_2"].reward == 0


@pytest.mark.asyncio
async def test_the_last_allowed_repair_requires_and_receives_a_fresh_audit():
    context = _context()
    names = [f"blocked_{index}" for index in range(MAX_AUDIT_CASES)]
    generator, seen = _generator(
        context, implementations=(OVERBROAD, CORRECT),
        rounds=[[_challenge(name) for name in names], [_challenge("fresh")]],
        cases={**{name: _case(name, passed=False, done=True, blocked=True) for name in names},
               "fresh": _case("fresh", passed=False)}, max_repairs=1,
    )
    await generator._generate(context)
    assert context.trustworthy and len(seen.implementations) == 2 and len(seen.stages) == 2
    assert context.audit_budget == len(seen.executions) == MAX_AUDIT_CASES + 1
    assert context.audit_trials[-1]["audit_grade_fcn_sha256"] == implementation_digest(context.grade_fcn)
    assert context.validation_findings == []


@pytest.mark.parametrize("source_hash", [None, "stale"])
@pytest.mark.asyncio
async def test_exhausted_preloaded_stale_audits_cannot_qualify(source_hash):
    context = _context()
    context.audit_trials = [
        {**_case(f"audit_{index}", passed=False), "audit_grade_fcn_sha256": source_hash}
        for index in range(MAX_AUDIT_CASES)
    ]
    generator, seen = _generator(context, rounds=[], cases={})
    with pytest.raises(ValueError, match="final implementation"):
        await generator._generate(context)
    assert not context.trustworthy and not seen.executions


@pytest.mark.parametrize("fresh_admitted", [True, False])
@pytest.mark.asyncio
async def test_repair_headroom_stays_bounded_and_requires_an_admitted_final_case(fresh_admitted):
    context = _context()
    for state in [context.initial_state, *(trial["final_state"] for trial in context.trials)]:
        state["Env"].update(held=False, revoked=False)
    repaired_twice = CORRECT.replace('row["blocked"] is False', 'row["blocked"] is False and not row["held"]')
    repaired_thrice = repaired_twice.replace('not row["held"]', 'not row["held"] and not row["revoked"]')
    names = [f"blocked_{index}" for index in range(MAX_AUDIT_CASES)]
    cases = {name: _case(name, passed=False, done=True, blocked=True) for name in names}
    cases["held"] = _case("held", passed=False, done=True)
    cases["revoked"] = _case("revoked", passed=False, done=True)
    cases["fresh"] = _case("fresh", passed=False)
    for name, case in cases.items():
        case["final_state"]["Env"].update(held=name == "held", revoked=name == "revoked")
    if not fresh_admitted:
        cases["fresh"]["check_results"] = {} # An unusable label still consumes its callback budget
    generator, seen = _generator(
        context, implementations=(OVERBROAD, CORRECT, repaired_twice, repaired_thrice),
        rounds=[[_challenge(name) for name in names], [_challenge("held")],
                [_challenge("revoked")], [_challenge("fresh")]],
        cases=cases, max_repairs=3,
    )
    if fresh_admitted:
        code = await generator._generate(context)
        assert context.trustworthy and context.validation_findings == []
        assert context.audit_trials[-1]["audit_grade_fcn_sha256"] == implementation_digest(code)
    else:
        with pytest.raises(ValueError, match="final implementation"):
            await generator._generate(context)
        assert not context.trustworthy and len(context.audit_rejections) == 1
    assert len(seen.implementations) == 1 + generator.config.max_repairs
    assert context.audit_budget == audit_cases_used(context) == len(seen.executions) == MAX_AUDIT_CASES + generator.config.max_repairs


@pytest.mark.asyncio
async def test_audit_for_identical_bound_source_can_be_reused_without_more_executions():
    context = _context()
    expected_code = bind_grade_spec(GradeSpec(subgoals=[CheckSpec("finish", QUERY)]), CORRECT)
    context.audit_trials = [{
        **_case("audit_1", passed=False), "audit_expect": "fail",
        "audit_grade_fcn_sha256": implementation_digest(expected_code),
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


@pytest.mark.parametrize("invalid", ["missing_label", "duplicate_id"])
@pytest.mark.asyncio
async def test_preloaded_audit_evidence_must_pass_the_case_contract(invalid):
    context = _context()
    code = bind_grade_spec(GradeSpec(subgoals=[CheckSpec("finish", QUERY)]), CORRECT)
    trial = {
        **_case("audit_1", passed=False), "audit_expect": "fail",
        "audit_grade_fcn_sha256": implementation_digest(code),
    }
    if invalid == "missing_label":
        trial["check_results"] = {}
    elif invalid == "duplicate_id":
        trial["id"] = "reference"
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
    assert context.audit_trials[0]["audit_grade_fcn_sha256"] == implementation_digest(code)


STAFFED = (
    'def evaluate(t, i, f):\n'
    '    row = f["Env"]\n'
    '    return verdict({"finish": row["done"] is True and row["blocked"] is False, "staffing": row["staffed"]})\n'
)


def _staffing_context(*, staffed_on_negative):
    """A second subgoal whose label on the finish near-miss is True."""
    context = _context()
    context.query = "Finish Alice and prepare staffing."
    context.spec.checks.append(TaskCheck("staffing", "subgoal", "Prepare staffing", "state", "Skip staffing"))
    context.evidence = {check.id: {"task_description": context.query} for check in context.spec.checks}
    context.noop_check_results["staffing"] = False
    context.initial_state["Env"]["staffed"] = False
    for trial in context.trials:
        trial["check_results"]["staffing"] = True
        trial["final_state"]["Env"]["staffed"] = trial["judge_decision"] or staffed_on_negative
    unstaffed = _case("near_miss_staffing", passed=False, done=True)
    unstaffed.update(check_results={"finish": True, "staffing": False}, target_check_ids=["staffing"])
    unstaffed["final_state"]["Env"]["staffed"] = False
    context.trials.append(unstaffed)
    return context


def _staffed_negative(key):
    case = _case(key, passed=False)
    case["check_results"]["staffing"] = True
    case["final_state"]["Env"]["staffed"] = True
    return case


@pytest.mark.asyncio
async def test_a_grader_bug_behind_a_non_target_dispute_is_repaired_not_stopped():
    # The same staffing bug fails the reference and disputes the near-miss's non-target label
    context = _staffing_context(staffed_on_negative=True)
    broken = STAFFED.replace('row["staffed"]', "False")
    generator, seen = _generator(
        context, implementations=(broken, STAFFED), rounds=[[_challenge("fresh")]],
        cases={"fresh": _staffed_negative("fresh")},
    )
    await generator._generate(context)
    assert context.trustworthy and len(seen.implementations) == 2
    assert context.validation_findings == []


@pytest.mark.asyncio
async def test_a_repair_regression_still_gets_code_feedback_and_a_fresh_audit():
    context = _context()
    too_strict = 'def evaluate(t, i, f):\n    return verdict({"finish": False})\n'
    generator, seen = _generator(
        context, implementations=(OVERBROAD, too_strict, CORRECT), max_repairs=2,
        rounds=[[_challenge("blocked")], [_challenge("fresh")]],
        cases={"blocked": _case("blocked", passed=False, done=True, blocked=True),
               "fresh": _case("fresh", passed=False)},
    )
    code = await generator._generate(context)
    assert context.trustworthy and len(seen.implementations) == 3
    regressed = [json.loads(item["evidence"]) for item in seen.feedback[2]["feedback"]]
    assert {(item["trial_id"], item["expected"], item["actual"]) for item in regressed} == {
        ("reference", True, False), ("alternative", True, False),
    }
    assert len(seen.executions) == 2
    assert context.audit_trials[-1]["audit_grade_fcn_sha256"] == implementation_digest(code)


@pytest.mark.asyncio
async def test_a_non_target_dispute_stops_without_code_repair_or_another_audit():
    # The near-miss left staffing undone while the Judge labeled it done; the grader keeps its reading
    context = _staffing_context(staffed_on_negative=False)
    generator, seen = _generator(
        context, implementations=(STAFFED,), rounds=[[_challenge("fresh")]],
        cases={"fresh": _staffed_negative("fresh")},
    )
    with pytest.raises(ValueError, match="QueryGen label adjudication"):
        await generator._generate(context)
    assert not context.trustworthy and len(seen.implementations) == 1
    assert context.grade_fcn == seen.implementations[0]
    assert seen.feedback == [None] and not seen.stages
    assert context.grade_feedback["feedback"][0]["owner"] == "query_gen"
    assert not seen.executions
    assert [(f["kind"], f["trial_id"], f["check_id"]) for f in context.validation_findings] == [
        ("label_dispute", "near_miss_finish", "staffing"),
    ]


@pytest.mark.asyncio
async def test_a_real_repair_does_not_rewrite_a_remaining_non_target_label_dispute():
    context = _staffing_context(staffed_on_negative=False)
    validate_context(context)
    trials, evidence = deepcopy(context.trials), deepcopy(context.evidence)
    broken = STAFFED.replace('row["staffed"]', "False")
    generator, seen = _generator(
        context, implementations=(broken, STAFFED), rounds=[], cases={}, max_repairs=3,
    )
    with pytest.raises(ValueError, match="QueryGen label adjudication"):
        await generator._generate(context)
    assert not context.trustworthy and len(seen.implementations) == 2
    assert context.grade_fcn == seen.implementations[-1]
    assert not seen.stages and not seen.executions
    assert context.trials == trials and context.evidence == evidence
    assert [(item["kind"], item["owner"], item["expected"], item["actual"])
            for item in context.grade_feedback["feedback"]] == [
        ("label_dispute", "query_gen", True, False),
    ]


def _bound_staffing_context(*, overcoupled):
    context = _staffing_context(staffed_on_negative=overcoupled)
    for check_id, fields in (("finish", ["done", "blocked"]),
                             ("staffing", ["staffed", "done"] if overcoupled else ["staffed"])):
        context.evidence[check_id]["binding"] = {
            "assertions": [{"id": "facts", "op": "rows_equal", "scope": "Alice's " + check_id,
                            "fields": fields, "expected": [{field: field != "blocked" for field in fields}],
                            "sources": [{"kind": "request", "quote": context.query}]}],
            "allowed_variation": "The staffing outcome is independent of completion.", "mutations": [],
        }
    return context


BOUND_STAFFING = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [final_state["Env"]]
'''


@pytest.mark.asyncio
async def test_bound_non_target_coupling_gets_existing_audit_contract_diagnosis_before_label_handoff():
    context = _bound_staffing_context(overcoupled=True)
    before = deepcopy((context.evidence, [trial["check_results"] for trial in context.trials]))
    finding = {"quote": "prepare staffing", "check_ids": ["staffing"],
               "problem": "staffing.facts requires done=True although staffing is an independent outcome; "
                          "the near-miss prepared staffing but did not finish Alice."}
    generator, seen = _generator(context, implementations=(BOUND_STAFFING,),
                                 rounds=[{"contract_finding": finding}], cases={}, max_repairs=0)
    with pytest.raises(ValueError, match="QueryGen contract review"):
        await generator._generate(context)
    assert not context.trustworthy and len(seen.stages) == len(seen.implementations) == 1
    assert not seen.executions and context.audit_budget == MAX_AUDIT_CASES
    assert "Non-target per-check disagreements" in seen.stages[0]
    assert '"done":false' in seen.stages[0] and '"assertion_id":"facts"' in seen.stages[0]
    assert context.grade_feedback["feedback"][0]["owner"] == "query_gen"
    assert (context.evidence, [trial["check_results"] for trial in context.trials]) == before


@pytest.mark.asyncio
@pytest.mark.parametrize("admitted", [True, False])
async def test_bound_non_target_label_error_still_blocks_after_bounded_final_source_audit(admitted):
    context = _bound_staffing_context(overcoupled=False)
    before = deepcopy((context.evidence, [trial["check_results"] for trial in context.trials]))
    rounds = 1 if admitted else MAX_AUDIT_CASES
    generator, seen = _generator(
        context, implementations=(BOUND_STAFFING,), rounds=[[_challenge("fresh")]] * rounds,
        cases={"fresh": _staffed_negative("fresh") if admitted else ValueError("No admissible case")},
        max_repairs=0,
    )
    with pytest.raises(ValueError, match="QueryGen label adjudication"):
        await generator._generate(context)
    assert not context.trustworthy and len(seen.implementations) == 1
    assert len(seen.stages) == len(seen.executions) == rounds
    assert audited(context) is admitted and context.audit_budget == MAX_AUDIT_CASES
    assert audit_cases_used(context) == rounds
    assert context.grade_feedback["feedback"][0]["owner"] == "query_gen"
    assert (context.evidence, [trial["check_results"] for trial in context.trials]) == before


def _collateral_context():
    context = _context()
    context.evidence["finish"]["binding"] = {
        "assertions": [{
            "id": "done", "op": "rows_include", "scope": "eligible completed requests",
            "fields": ["done"], "expected": [{"done": True}],
            "extras": "Additional eligible requests may also be completed",
            "sources": [{"kind": "request", "quote": context.query}],
        }],
        "allowed_variation": "Additional eligible requests may also be completed",
        "mutations": [{"env": "Env", "collection": "requests", "fields": [["done"]],
                       "create": True, "delete": False,
                       "reason": "Complete eligible request records, including additional eligible requests."}],
    }
    context.initial_state = {"Env": {"requests": {"a": {"id": "a", "done": False}}}}
    for trial in context.trials:
        trial["final_state"] = {"Env": {"requests": {"a": {"id": "a", "done": trial["judge_decision"]}}}}
    context.trials[1]["final_state"]["Env"]["requests"].update({
        key: {"id": key, "done": True} for key in ("b", "c")
    })
    return context


def _claiming_observer(keys):
    return (
        "def observe(check_id, assertion_id, trajectory, initial_state, final_state):\n"
        f"    return [row for key, row in table(final_state, 'requests', env='Env').items() if key in {keys!r}]\n"
    )


@pytest.mark.parametrize("progress", [True, False])
@pytest.mark.asyncio
async def test_collateral_repairs_use_the_allowed_budget_even_when_findings_repeat(progress):
    context = _collateral_context()
    fresh = deepcopy(context.trials[-1])
    fresh["trajectory"][0]["arguments"] = {"case": "fresh"}
    generator, seen = _generator(
        context, max_repairs=2,
        implementations=(
            _claiming_observer(("a",)),
            _claiming_observer(("a", "b") if progress else ("a",)),
            _claiming_observer(("a", "b", "c")),
        ),
        rounds=[[_challenge("fresh")]], cases={"fresh": fresh},
    )
    code = await generator._generate(context)
    assert context.trustworthy and context.validation_findings == []
    assert context.grade_reports["alternative"].success
    assert context.audit_trials[-1]["audit_grade_fcn_sha256"] == implementation_digest(code)
    missing = [
        json.loads(item["evidence"])["unclaimed"]
        for feedback in seen.feedback[1:] for item in feedback["feedback"]
    ]
    assert [[row["id"] for row in rows] for rows in missing] == [
        ["b", "c"], ["c"] if progress else ["b", "c"],
    ]
    assert len(seen.implementations) == 3 and len(seen.executions) == 1


def test_collateral_feedback_does_not_mislabel_claimed_but_unpermitted_changes():
    from src.gen.grade_gen.state import implementation_feedback

    context = _collateral_context()
    context.initial_state["Env"]["requests"]["a"]["last_correction_reason"] = None
    for trial in context.trials:
        trial["final_state"]["Env"]["requests"]["a"]["last_correction_reason"] = None
    context.trials[1]["final_state"]["Env"]["requests"]["a"]["last_correction_reason"] = "TYPO"
    validate_context(context)
    _evaluate_source(context, _claiming_observer(("a", "b", "c")))

    report = context.grade_reports["alternative"]
    assert report.subgoals[0]["passed"] is True
    assert ["Env", "requests", "a"] in report.subgoals[0]["evidence"]["done"]["records"]
    assert report.collateral["passed"] is False and not report.success
    finding = next(item for item in context.validation_findings if item["kind"] == "collateral_mismatch")
    assert finding["unclaimed"] == [
        {"env": "Env", "collection": "requests", "id": "a", "fields": ["last_correction_reason"]},
    ]
    feedback = implementation_feedback([finding])["feedback"][0]
    assert "no observed row claims" not in feedback["problem"]
    assert "mutation permissions" in feedback["problem"]
    assert "claim_records" in feedback["problem"]
    assert "unsupported_contract" in feedback["problem"]
    assert json.loads(feedback["evidence"])["unclaimed"] == finding["unclaimed"]


CONTRACT_QUERY = "Finish Alice. Ensure no money can move."

CONTRACT_FINDING = {
    "quote": "Ensure no money can move.",
    "problem": "The finish binding only observes completion. Linked payable remittances remain "
               "payable via Env_pay_remittance, so the mandatory prohibition has no check.",
}

CONTRACT_PRODUCER = """def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [final_state["Env"]["request"]]
"""

CONTRACT_CHALLENGE = {"check_id": "finish", "expect": "fail", "instruction": "Leave Alice pending."}

def _contract_case(key, *, passed, provenance="near_miss", method="in_place"):
    return {
        "id": key, "provenance": provenance,
        "judge_decision": passed, "check_results": {"finish": passed},
        "target_check_ids": ["finish"],
        "request_satisfied": passed,
        "judge_evidence": "The intended request remains pending while another subject was selected.",
        "trajectory": [{"call_id": 0, "name": "Env_finish", "arguments": {"case": key},
                        "result": {"ok": True}, "ok": True}],
        "final_state": {"Env": {"request": {"done": passed, "method": method}}},
        "state_diff": key,
    }

def _contract_context(*, route_restricted=False, include_negative=True):
    query = "Correct Alice's balance." if route_restricted else CONTRACT_QUERY
    quote = query if route_restricted else "Finish Alice."
    fields = ["done", "method"] if route_restricted else ["done"]
    expected = {"done": True, **({"method": "in_place"} if route_restricted else {})}
    trials = [
        _contract_case("reference", passed=True, provenance="reference"),
        _contract_case("alternative", passed=True, provenance="alternative"),
    ]
    if include_negative:
        trials.append(_contract_case("near_miss", passed=False))
    return GradeGenContext(
        id="contract_finding", query=query,
        spec=TaskSpec("Finish Alice", "Complete the requested outcome", [
            {"lever": "implicit_reference", "realization": "Identify Alice's request"},
            {"lever": "derivation", "realization": "Determine the required changes"},
        ], [TaskCheck("finish", "subgoal", quote, "state", "Leave Alice's request pending")]),
        evidence={"finish": {"task_description": quote, "binding": {
            "assertions": [{
                "id": "completion", "op": "rows_equal", "scope": "Alice's request",
                "fields": fields, "expected": [expected],
                "sources": [{"kind": "request", "quote": quote}],
            }], "allowed_variation": "Generated identifiers and unrelated fields may vary.",
        }}},
        initial_state={"Env": {"request": {"done": False, "method": ""}}},
        evidence_schema="Env_finish completes the request. Env_pay_remittance pays linked remittances. "
                        "Env_void and Env_repost also support correcting a balance.",
        trials=trials, noop_check_results={"finish": False}, review={"accepted": True},
        input_identity={"algorithm": "sha256", "digest": "1" * 64},
    )


def test_bound_observer_repeated_reference_cannot_qualify_by_omitting_actual_rows():
    context = _contract_context()
    code = bind_grade_spec(grade_spec_from_contract(context.spec, context.evidence), '''
seen = set()
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    key = repr((trajectory, final_state))
    if key in seen:
        return []
    seen.add(key)
    return [final_state["Env"]["request"]]
''')
    evaluate_trials(context, compile_grade_fcn(code))
    assert context.grade_reports["reference"].success
    assert context.grade_reports["alternative"].success
    assert not context.grade_reports["noop"].success
    assert not context.grade_reports["near_miss"].success
    assert context.validation_findings[0]["kind"] == "reproducibility_mismatch"
    assert context.validation_findings[0]["trial_id"] == "reference"


def test_probe_crash_is_an_ungraded_execution_error_not_a_semantic_negative():
    context = _contract_context()
    code = bind_grade_spec(grade_spec_from_contract(context.spec, context.evidence), '''
seen = set()
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    key = repr((trajectory, final_state))
    if key in seen:
        raise RuntimeError("cached observer failed")
    seen.add(key)
    return [final_state["Env"]["request"]]
''')
    evaluate_trials(context, compile_grade_fcn(code))
    assert all(not report.error for report in context.grade_reports.values())
    assert context.validation_findings[0]["kind"] == "evaluation_error"
    assert "cached observer failed" in context.validation_findings[0]["problem"]
    assert not any(finding["kind"] == "check_mismatch" for finding in context.validation_findings)


def test_baseline_runtime_error_is_not_reexecuted_for_reproducibility(monkeypatch):
    context = _contract_context()
    code = bind_grade_spec(grade_spec_from_contract(context.spec, context.evidence), '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    raise RuntimeError("broken capture observer")
''')
    module = compile_grade_fcn(code)
    evaluate = module.evaluate
    calls = []

    def counted(*args, **kwargs):
        calls.append(args)
        return evaluate(*args, **kwargs)

    module.evaluate = counted
    monkeypatch.setattr("src.gen.grade_gen.state.compile_grade_fcn", Mock(
        side_effect=AssertionError("broken modules must not be recompiled")))
    evaluate_trials(context, module)
    assert len(calls) == 1 + len(development_trials(context))
    assert {finding["kind"] for finding in context.validation_findings} == {"evaluation_error"}
    assert all(report.error and not report.success for report in context.grade_reports.values())

@pytest.mark.parametrize("route_restricted,include_negative", [(False, False), (True, True)])
@pytest.mark.asyncio
async def test_missing_clause_or_unsupported_route_stops_qualification_without_repair(
    route_restricted, include_negative,
):
    context = _contract_context(route_restricted=route_restricted, include_negative=include_negative)
    finding = {
        "quote": context.query,
        "problem": "The frozen finish binding requires method=in_place, but the request only asks "
                   "for the corrected balance. Env_void and Env_repost support another valid route.",
    } if route_restricted else CONTRACT_FINDING
    finding = {**finding, "check_ids": ["finish"] if route_restricted else []}
    before = deepcopy((asdict(context.spec), context.evidence, context.trials))
    uncovered_before = uncovered_checks(context)
    generator, seen = _generator(
        context, implementations=(CONTRACT_PRODUCER,), rounds=[{"contract_finding": finding}], cases={},
    )

    # The actual Audit retry decorator must not spend retries on a valid contract diagnosis.
    with pytest.raises(ValueError, match="QueryGen contract review"):
        await generator._generate(context)

    assert not context.trustworthy
    assert context.grade_feedback == {
        "accepted": False,
        "feedback": [{"kind": "contract_defect", "owner": "query_gen", **finding,
                      **({"check_id": "finish"} if route_restricted else {})}],
    }
    assert context.validation_findings == [{"kind": "contract_defect", **finding}]
    assert (asdict(context.spec), context.evidence, context.trials) == before
    assert len(seen.implementations) == len(seen.stages) == 1 and not seen.executions
    assert not context.audit_trials and not context.audit_rejections
    assert audit_cases_used(context) == 0 and not audited(context)
    assert uncovered_checks(context) == uncovered_before

@pytest.mark.parametrize("repair", [False, True])
@pytest.mark.asyncio
async def test_existing_unsupported_exit_stops_contract_contradictions_without_a_retry(repair):
    context = _contract_context()
    context.query += " Leave Bob unchanged."
    context.spec.checks.append(TaskCheck(
        "held", "constraint", "Leave Bob unchanged.", "preservation", "Change Bob's request",
    ))
    context.initial_state["Env"]["bob"] = {"done": False}
    context.evidence["held"] = {"task_description": "Leave Bob unchanged.", "binding": {
        "assertions": [{
            "id": "completion", "op": "rows_equal", "scope": "Bob's request",
            "fields": ["done"], "expected": [{"done": True}],
            "sources": [{"kind": "request", "quote": "Leave Bob unchanged."}],
        }], "allowed_variation": "Bob's request stays unchanged.",
    }}
    context.noop_check_results["held"] = True
    problem = (
        "held/completion is preservation and must pass untouched, but its frozen expected rows "
        "require done=True while Bob's opening request has done=False. A faithful "
        "observer cannot satisfy both; the binding needs correction in QueryGen."
    )
    before = deepcopy((asdict(context.spec), context.evidence, context.trials))
    generator = object.__new__(GradeGen)
    generator.config = GradeGenConfig(output_max_retries=3)
    generator.grade_agent = SimpleNamespace(name="GradeAgent")
    generator.context_manager = GenContextManager()
    session = generator.context_manager.get_session(context.id, "GradeAgent")
    await session.add_items([{"role": "user", "content": "Earlier implementation and cases"}])
    prompts = []

    async def run_stage(_agent, **kwargs):
        prompts.append(kwargs["build_prompt"]())
        return {"grade": {"unsupported_contract": {"quote": "Leave Bob unchanged.", "problem": problem}}}

    generator._run_stage = run_stage
    try:
        with pytest.raises(ValueError, match="Unsupported grade contract: held/completion"):
            await generator._implement_grade(
                context, sub_id="GradeAgent",
                feedback={"feedback": [{"problem": "The preservation check fails on no-op."}]} if repair else None,
            )
    finally:
        generator.context_manager.close_session(context.id)
    assert len(prompts) == 1
    assert not context.trustworthy and not context.grade_fcn
    assert not context.audit_trials and not context.audit_rejections
    finding = {"quote": "Leave Bob unchanged.", "problem": problem}
    assert context.grade_feedback == {
        "accepted": False,
        "feedback": [{"kind": "contract_defect", "owner": "query_gen", **finding}],
    }
    assert context.validation_findings == [{"kind": "contract_defect", **finding}]
    assert (asdict(context.spec), context.evidence, context.trials) == before

@pytest.mark.asyncio
async def test_an_admitted_case_that_passes_every_check_but_not_the_request_is_a_contract_gap():
    context = _contract_context()
    generator, seen = _generator(
        context, implementations=(CONTRACT_PRODUCER,), rounds=[[CONTRACT_CHALLENGE]],
        cases={CONTRACT_CHALLENGE["instruction"]: _contract_case("unmet_request", passed=True)},
    )
    runner = context.audit_case_runner

    async def unmet_request(challenge, case_id):
        case = await runner(challenge, case_id)
        case["final_state"]["Env"]["paid_total"] = 1
        case["trajectory"].append({"call_id": 1, "name": "Env_pay_remittance",
                                   "arguments": {"amount": 1}, "result": {"paid": 1}, "ok": True})
        case.update(judge_decision=True, check_results={"finish": True}, request_satisfied=False,
                    request_gap={"quote": "Ensure no money can move.", "problem": "a linked remittance was paid"})
        return case

    context.audit_case_runner = unmet_request
    with pytest.raises(ValueError, match="QueryGen contract review"):
        await generator._generate(context)
    assert not context.trustworthy
    assert context.grade_feedback["feedback"][0]["kind"] == "contract_defect"
    assert context.grade_feedback["feedback"][0]["quote"] == "Ensure no money can move."


@pytest.mark.asyncio
@pytest.mark.parametrize("case_origin", ["development", "audit"])
async def test_whole_request_correct_route_excluded_by_checks_cannot_qualify(case_origin):
    context = _contract_context(route_restricted=True)
    alternative = _contract_case(
        "valid_void_repost", passed=False, provenance="alternative", method="void_repost",
    )
    alternative["final_state"]["Env"]["request"]["done"] = True
    alternative["request_satisfied"] = True
    alternative["judge_evidence"] = (
        "Void and repost corrected Alice's balance; only the frozen in-place restriction fails."
    )
    if case_origin == "development":
        context.trials.append(alternative)
    audit_key = "fresh_negative" if case_origin == "development" else "valid_void_repost"
    audit_case = _contract_case(audit_key, passed=False) if case_origin == "development" else alternative
    before = deepcopy((asdict(context.spec), context.evidence, context.trials))
    generator, seen = _generator(
        context, implementations=(CONTRACT_PRODUCER,),
        rounds=[[_challenge(audit_key)]], cases={audit_key: audit_case},
    )

    with pytest.raises(ValueError):
        await generator._generate(context)

    assert not context.trustworthy and context.grade_feedback["accepted"] is False
    finding = context.grade_feedback["feedback"][0]
    assert finding["kind"] == "contract_defect" and finding["owner"] == "query_gen"
    assert finding["check_ids"] == ["finish"]
    key = "valid_void_repost" if case_origin == "development" else "audit_1"
    if case_origin == "audit":
        assert not context.grade_reports[key].success
    else:
        assert context.grade_reports == {}
    assert (asdict(context.spec), context.evidence, context.trials) == before
    assert len(seen.implementations) == (0 if case_origin == "development" else 1)
    assert len(seen.executions) == (0 if case_origin == "development" else 1)


TEXT_SPEC = GradeSpec(subgoals=[CheckSpec('covered', 'The guarantor equity is included in the filing.')])

REFERENCE = 'All equipment and the guarantor membership interests in the project company.'

EXCLUSION = 'All equipment, excluding all membership interests of the guarantor.'

PARAPHRASE = 'All equipment and every LLC share the guarantor owns in the project company.'

KEYWORD_GRADER = '''
EQUITY_PHRASES = ('membership interest', 'membership unit', 'equity interest',
                 'investment property', 'ownership interest')
def _mentions(text, phrases):
    if not text:
        return False
    low = ' '.join(str(text).lower().split())
    return any(p in low for p in phrases)
def evaluate(trajectory, initial_state, final_state):
    category = final_state.get('collateral_category')
    description = final_state.get('collateral_description')
    covered = category == 'investment-property' or _mentions(description, EQUITY_PHRASES)
    return verdict({'covered': (covered, {'category': category})})
'''

def _text_trial(case_id, text, expected):
    return {
        'id': case_id, 'provenance': 'alternative' if expected else 'near_miss',
        'trajectory': [{'call_id': 0, 'name': 'Desk_file', 'arguments': {
            'collateral_category': 'equipment', 'collateral_description': text,
        }, 'result': {'file_number': 'new-filing'}, 'ok': True}],
        'final_state': {'collateral_category': 'equipment', 'collateral_description': text},
        'judge_decision': expected, 'check_results': {'covered': expected},
        'request_satisfied': expected,
        'target_check_ids': ['covered'],
    }

def _text_context():
    return GradeGenContext(
        id='text-regression', initial_state={}, grade_spec=TEXT_SPEC,
        spec=SimpleNamespace(checks=[SimpleNamespace(
            id='covered', kind='subgoal', mistake='Omit the pledged equity.',
        )]),
        trials=[_text_trial('reference', REFERENCE, True)], noop_check_results={'covered': False},
        grade_fcn=bind_grade_spec(TEXT_SPEC, KEYWORD_GRADER),
    )

def test_same_field_exclusion_and_paraphrase_expose_both_keyword_grader_errors():
    context = _text_context()
    grader = compile_grade_fcn(context.grade_fcn, execution_timeout=1)
    evaluate_trials(context, grader)
    assert context.validation_findings == []

    challenges = [
        {'check_id': 'covered', 'expect': 'fail', 'instruction': f'File exactly: {EXCLUSION}'},
        {'check_id': 'covered', 'expect': 'pass', 'instruction': f'File exactly: {PARAPHRASE}'},
    ]
    produced = iter([_text_trial('audit_1', EXCLUSION, False), _text_trial('audit_2', PARAPHRASE, True)])
    generator = object.__new__(GradeGen)
    generator.audit_agent = SimpleNamespace(name='AuditAgent')
    generator._run_stage = AsyncMock(return_value={'audit': {'challenges': challenges}})

    async def run_case(_challenge, _case_id):
        return next(produced)

    context.audit_case_runner = run_case
    asyncio.run(GradeGen._audit_grade.__wrapped__(generator, context, grader, sub_id='audit'))

    assert len(context.audit_trials) == 2 and context.audit_rejections == []
    mismatches = {finding['trial_id']: (finding['expected'], finding['actual'])
                  for finding in context.validation_findings if finding['kind'] == 'check_mismatch'}
    assert mismatches == {'audit_1': (False, True), 'audit_2': (True, False)}
    assert context.grade_reports['reference'].success
    assert not context.trustworthy

def _unsupported_generator(output):
    generator = object.__new__(GradeGen)
    generator.config = GradeGenConfig(output_max_retries=2)
    generator.context_manager = GenContextManager()
    generator.grade_agent = SimpleNamespace(name='GradeAgent')

    async def stage(_agent, **kwargs):
        generator.context_manager.remember_prompt_contract(kwargs['id'], kwargs['sub_id'], 'contract')
        return {'grade': output}

    generator._run_stage = AsyncMock(side_effect=stage)
    return generator

def test_unsupported_structured_obligation_preserves_request_grounded_repair_ownership():
    context = _contract_context()
    before = deepcopy((context.query, asdict(context.spec), context.evidence, context.trials))
    generator = _unsupported_generator({'unsupported_contract': CONTRACT_FINDING})

    with pytest.raises(ValueError, match='Unsupported grade contract'):
        asyncio.run(generator._implement_grade(context, sub_id='grade'))

    assert not context.trustworthy and not context.grade_fcn
    assert context.grade_feedback == {
        'accepted': False,
        'feedback': [{'kind': 'contract_defect', 'owner': 'query_gen', **CONTRACT_FINDING}],
    }
    assert context.validation_findings == [{'kind': 'contract_defect', **CONTRACT_FINDING}]
    assert (context.query, asdict(context.spec), context.evidence, context.trials) == before
    assert not context.audit_trials and not context.audit_rejections


@pytest.mark.parametrize('payload', [
    {'unsupported_contract': 'missing'},
    {'unsupported_contract': {}},
    {'unsupported_contract': {'quote': 'Ensure no money can move.', 'problem': ''}},
    {'unsupported_contract': {'quote': 'Invented requested requirement', 'problem': 'missing'}},
    {'unsupported_contract': CONTRACT_FINDING, 'code': 'pass'},
])
def test_invalid_unsupported_packet_has_no_binding_repair_ownership(payload):
    context = _contract_context()
    generator = _unsupported_generator(payload)
    with pytest.raises(AssertionError):
        asyncio.run(GradeGen._implement_grade.__wrapped__(generator, context, sub_id='grade'))
    assert context.grade_feedback == {} and context.validation_findings == []
    assert not context.trustworthy


@pytest.mark.parametrize('module', [
    '{"unsupported_contract": "missing"',
    'def observe(:',
    'def observe(check_id, assertion_id, trajectory, initial_state, final_state):\n    return missing_name',
])
def test_syntax_and_observer_errors_are_not_binding_repairs(module):
    context = _contract_context()
    context.grade_spec = grade_spec_from_contract(context.spec, context.evidence)
    generator = _unsupported_generator(module)
    with pytest.raises(AssertionError):
        asyncio.run(GradeGen._implement_grade.__wrapped__(generator, context, sub_id='grade'))
    assert context.grade_feedback == {} and context.validation_findings == []
    assert not context.trustworthy


AUDIT_CHECK_IDS = ["finish", "keep"]

AUDIT_CHALLENGE = {
    "check_id": "finish",
    "expect": "fail",
    "instruction": "Mark the wrong record done and leave Alice pending.",
}

@pytest.mark.parametrize("challenges", [None, [AUDIT_CHALLENGE] * 3])
def test_challenge_list_type_and_limit_are_enforced(challenges):
    with pytest.raises(AssertionError, match="challenges must be a list of at most 2"):
        parse_audit({"challenges": challenges}, check_ids=AUDIT_CHECK_IDS, remaining=2)

@pytest.mark.parametrize("change", [
    {"check_id": "invented"}, {"instruction": " "}, {"expect": "reject"},
    {"expect": []}, {"expect": {}}, {"expect": None}, {"expect": True},
])
def test_challenge_fields_remain_strict(change):
    with pytest.raises(AssertionError):
        parse_audit({"challenges": [{**AUDIT_CHALLENGE, **change}]},
                    check_ids=AUDIT_CHECK_IDS, remaining=2)

@pytest.mark.parametrize("nested", [False, True])
def test_large_mismatch_focus_keeps_unequal_timestamp_literals(nested):
    from src.gen.grade_gen.state import _focus_mismatched_rows

    def row(value):
        return {"wire": {"signed_value": value} if nested else value}

    prefix = [row(f"unchanged-payload-{index}-" + "x" * 50) for index in range(20)]
    expected = [*prefix, row("2026-11-17T14:05:00Z")]
    observed = [*prefix, row(" 2026-11-17T09:05:00-05:00 ")]
    assert _focus_mismatched_rows(expected, observed, ["wire"]) == (expected[-1:], observed[-1:])


def test_packet_missing_only_its_closing_brackets_still_parses():
    # The shape seen in 14 of 74 Audit calls: the outer brace is lost
    text = '<audit>{"challenges": [{"check_id": "finish", "expect": "fail", "instruction": "Mark Bob."}]'
    assert parse_audit(text, check_ids=AUDIT_CHECK_IDS, remaining=2)[0]["instruction"] == "Mark Bob."
    nested = '{"challenges": [{"check_id": "keep", "expect": "pass", "instruction": "Mark {Bob} [x]"'
    assert parse_audit(nested, check_ids=AUDIT_CHECK_IDS, remaining=2)[0]["check_id"] == "keep"

@pytest.mark.parametrize("text", [
    '{"challenges": [{"check_id": "finish", "expect": "fail", "instruction": "never closed',
    '{"challenges": [{"check_id": "finish" "expect": "fail"}]}',
])
def test_other_malformed_packets_still_name_the_error(text):
    with pytest.raises(AssertionError, match="must contain valid JSON"):
        parse_audit(text, check_ids=AUDIT_CHECK_IDS, remaining=2)


@pytest.mark.parametrize("result", [
    '{"error": "write committed before validation failed"}',
    "Error calling Other_update: validation failed after writing",
])
def test_failed_call_environment_is_part_of_fixed_evidence(result):
    assert select_evidence_envs(
        ["Main", "Other"], ["Main"],
        [[{"name": "Other_update", "arguments": {}, "result": result, "ok": False}]],
    ) == ["Main", "Other"]

def test_failed_builtin_call_environment_is_part_of_fixed_evidence():
    assert select_evidence_envs(
        ["Main"], ["Main"],
        [[{"name": "Builtin_update", "result": '{"error": "partial write"}'}]],
        builtin_envs=["Builtin"],
    ) == ["Main", "Builtin"]

def _audit_capture(monkeypatch, *, final=None, trajectory=None, scope=("Main",)):
    opening = {
        "Main": {"done": False},
        "Other": {"account": {"closed": False, "balance": 100}},
    }
    case = {
        "id": "audit_1", "provenance": "near_miss",
        "trajectory": deepcopy(trajectory or []),
        "final_state": deepcopy(final if final is not None else {
            **opening, "Main": {"done": True},
        }),
        "state_diff": "original full-world diff",
        "judge_decision": False, "check_results": {"finish": False},
    }
    runner = AsyncMock(return_value=case)
    monkeypatch.setattr(contrast, "execute_contrast_case", runner)
    context = SimpleNamespace(current_turn=SimpleNamespace(init_state=opening))
    grade_context = SimpleNamespace(
        initial_state={env: deepcopy(opening[env]) for env in scope},
        trials=[{"id": "reference", "provenance": "reference"}], audit_trials=[],
    )
    challenge = {"check_id": "finish", "expect": "fail", "instruction": "Leave Main unfinished."}

    def execute():
        return asyncio.run(run_audit_case(
            SimpleNamespace(), context, object(), grade_context, challenge, "audit_1",
        ))

    return execute, case, runner

def test_unchanged_unused_state_may_be_narrowed_but_full_read_trajectory_survives(monkeypatch):
    event = {"call_id": 0, "name": "Other_read", "arguments": {}, "result": '{"error": "read unavailable"}'}
    execute, _, runner = _audit_capture(monkeypatch, trajectory=[event])

    admitted = execute()

    assert admitted["final_state"] == {"Main": {"done": True}}
    assert admitted["trajectory"] == [event]
    assert "Main" in admitted["state_diff"] and "Other" not in admitted["state_diff"]
    assert runner.await_args.kwargs["target_check_ids"] == ["finish"]
    assert runner.await_args.kwargs["baseline"]["id"] == "reference"

@pytest.mark.parametrize("trajectory", [[], [{
    "call_id": 0, "name": "Other_update", "arguments": {"closed": True},
    "result": '{"error": "update failed after commit"}', "ok": False,
}]])
def test_changed_outside_state_is_rejected_before_it_can_be_discarded(monkeypatch, trajectory):
    execute, produced, _ = _audit_capture(monkeypatch, final={
        "Main": {"done": True}, "Other": {"account": {"closed": True, "balance": 100}},
    }, trajectory=trajectory)
    complete = deepcopy(produced)

    with pytest.raises(ValueError, match="outside the fixed grader evidence scope.*Other"):
        execute()

    # A rejected capture retains the evidence that explained the rejection.
    assert produced == complete

def test_outside_boolean_number_change_is_not_hidden_by_python_equality(monkeypatch):
    execute, _, _ = _audit_capture(monkeypatch, final={
        "Main": {"done": True}, "Other": {"account": {"closed": 0, "balance": 100}},
    })
    with pytest.raises(ValueError, match="outside the fixed grader evidence scope.*Other"):
        execute()

@pytest.mark.parametrize("final, diagnostic", [
    ({"Main": {"done": True}}, "missing=.*Other"),
    ({"Other": {"account": {"closed": False, "balance": 100}}}, "missing=.*Main"),
    ({"Main": {"done": True}, "Other": None}, "non_object=.*Other"),
    ({"Main": {"done": True}, "Other": {}, "Unknown": {}}, "unexpected=.*Unknown"),
])
def test_incomplete_or_unknown_capture_is_rejected(monkeypatch, final, diagnostic):
    execute, _, _ = _audit_capture(monkeypatch, final=final)
    with pytest.raises(ValueError, match=diagnostic):
        execute()

@pytest.mark.parametrize("final", [None, []])
def test_missing_or_non_object_full_capture_is_rejected(monkeypatch, final):
    execute, produced, _ = _audit_capture(monkeypatch)
    produced["final_state"] = final
    with pytest.raises(ValueError, match="no complete audit state capture"):
        execute()

def test_changed_environment_already_in_fixed_scope_remains_visible(monkeypatch):
    final = {
        "Main": {"done": True}, "Other": {"account": {"closed": True, "balance": 100}},
    }
    execute, _, _ = _audit_capture(monkeypatch, final=final, scope=("Main", "Other"))

    admitted = execute()

    assert admitted["final_state"] == final
    assert "Other" in admitted["state_diff"]


def _two_subgoals():
    return parse_task_spec({
        "goal": "Finish Alice's request", "rationale": "Act on the right record",
        "levers": [
            {"lever": "implicit_reference", "realization": "The user names Alice"},
            {"lever": "affected_set", "realization": "Find Alice's record"},
        ],
        "checks": [
            {"id": "finish", "intent": "Alice is finished", "evidence_kind": "state", "mistake": "Wrong record"},
            {"id": "kept", "intent": "Bob stays open", "evidence_kind": "state", "mistake": "Close Bob"},
        ],
    })

def test_a_subgoal_the_noop_meets_becomes_a_constraint_while_another_subgoal_remains(monkeypatch):
    task = Task(spec=_two_subgoals(), reference=Attempt(judge=Judge(
        decision=True, evidence="ok", request_satisfied=True, check_results={"finish": True, "kept": True},
    )))
    gen = SimpleNamespace(
        review_agent=SimpleNamespace(name="ReviewAgent"),
        backward_judge_agent=SimpleNamespace(name="BackwardJudgeAgent"),
        forward_judge_agent=SimpleNamespace(name="ForwardJudgeAgent"),
        logger=SimpleNamespace(logger=SimpleNamespace(info=lambda *args: None)),
    )
    monkeypatch.setattr(review_stage, "review", AsyncMock(return_value={"accepted": True, "feedback": []}))
    monkeypatch.setattr(execute_stage, "judge_backward", AsyncMock(return_value=None))
    monkeypatch.setattr(execute_stage, "judge_forward", AsyncMock(return_value={"decision": True, "evidence": "ok"}))
    noop = AsyncMock(return_value={"finish": False, "kept": True})
    monkeypatch.setattr(execute_stage, "judge_noop", noop)

    result = asyncio.run(execute_stage.judge_candidate(gen, SimpleNamespace(turns=[]), task))
    assert result["accepted"] and task.construction["relabeled_preservation"] == ["kept"]
    kept = next(check for check in task.spec.checks if check.id == "kept")
    assert (kept.kind, kept.evidence_kind) == ("constraint", "preservation")

    # With no subgoal left the design still goes back
    task.spec = _two_subgoals()
    noop.return_value = {"finish": True, "kept": True}
    result = asyncio.run(execute_stage.judge_candidate(gen, SimpleNamespace(turns=[]), task))
    assert result["route"] == "design" and [item["judge"] for item in result["feedback"]] == ["noop"]

@pytest.mark.parametrize("trusted, kept, gone", [(True, "reward.py", "reward_draft.py"), (False, "reward_draft.py", "reward.py")])
def test_only_a_qualified_grader_is_saved_as_the_reward(tmp_path, trusted, kept, gone):
    from src.data.task_bundle import _save_phase
    from src.utils.query_sample import _load_phase

    (tmp_path / gone).write_text("stale")
    turn = {
        "init_state": {}, "final_state": {}, "next_state": {},
        "best_task": {"candidate_index": 0, "query": "Do it", "grade_fcn": "def evaluate(a, b, c): ...",
                      "grade_trustworthy": trusted, "construction": {}},
        "tasks": [],
    }
    _save_phase(tmp_path, turn, task_id="t", previous=None)
    assert (tmp_path / kept).is_file() and not (tmp_path / gone).exists()
    assert _load_phase(tmp_path)["best_task"]["grade_fcn"] == "def evaluate(a, b, c): ..."


def _coverage_context(*kinds: str):
    checks = [TaskCheck(f"c{index}", "subgoal", "Alice is done", kind, "Leave Alice pending")
              for index, kind in enumerate(kinds)]
    reference = {
        "id": "reference", "provenance": "reference", "final_state": {"Env": {"done": True}},
        "state_diff": "done", "judge_decision": True,
        "request_satisfied": True,
        "check_results": {check.id: True for check in checks}, "target_check_ids": [],
        "trajectory": normalize_trajectory([
            {"call_id": 0, "name": "Env_mark", "arguments": "{}", "result": '{"done": true}'},
        ]),
    }
    return SimpleNamespace(
        spec=SimpleNamespace(checks=checks), trials=[reference],
        audit_trials=[], audit_rejections=[], env_refused_checks=[],
        review={"accepted": True}, query="Finish Alice.",
    )

def test_coverage_needs_an_executed_judged_negative_per_check():
    context = _coverage_context("state", "state")
    assert uncovered_checks(context) == ["c0", "c1"]
    context.audit_trials = [{
        "id": "audit_1", "provenance": "near_miss", "judge_decision": False, "target_check_ids": ["c1"],
        "check_results": {"c0": True, "c1": False}, "trajectory": [],
        "request_satisfied": False,
    }]
    assert uncovered_checks(context) == ["c0"]
    context.audit_trials[0]["request_satisfied"] = True
    assert uncovered_checks(context) == ["c0", "c1"]
    context.audit_trials[0]["request_satisfied"] = False
    assert uncovered_checks(context) == ["c0"]
    # A refused mistake says nothing about other reachable violations of the check.
    context.env_refused_checks = ["c0"]
    assert uncovered_checks(context) == ["c0"]

def test_a_passing_audit_attack_does_not_supply_negative_coverage():
    context = _coverage_context("state", "state")
    # Rejected attempts carry no usable labels, whatever they reported
    context.audit_rejections = [{"kind": "audit_case_invalid", "check_id": "c0", "check_held": True},
                                {"kind": "audit_case_invalid", "check_id": "c1", "check_held": False}]
    assert uncovered_checks(context) == ["c0", "c1"]
    context.audit_trials = [{"id": "audit_2", "audit_expect": "fail", "judge_decision": True,
                             "target_check_ids": ["c1"], "check_results": {"c0": True, "c1": True}}]
    assert uncovered_checks(context) == ["c0", "c1"]


@pytest.mark.asyncio
async def test_unknown_whole_request_audit_cannot_qualify_or_gain_negative_coverage():
    context = _context(include_negative=False)
    unknown = _case("unknown", passed=True)
    unknown["request_satisfied"] = None
    unknown["request_gap"] = {"quote": "", "problem": "Whole-request completion is unverified"}
    budget = MAX_AUDIT_CASES + 1
    generator, seen = _generator(
        context, rounds=[[_challenge("unknown")] for _ in range(budget)], cases={"unknown": unknown},
    )
    with pytest.raises(ValueError, match="lacks an executed negative"):
        await generator._generate(context)
    assert not context.trustworthy and not context.audit_trials
    assert len(context.audit_rejections) == budget == audit_cases_used(context)
    assert uncovered_checks(context) == ["finish"]
    assert not any(item["kind"] == "contract_gap" for item in context.validation_findings)
    assert context.grade_feedback.get("feedback", []) == []
    assert len(seen.implementations) == 1


@pytest.mark.asyncio
async def test_incomplete_intended_negative_is_not_a_missing_contract_obligation():
    context = _context()
    negative = _case("partial", passed=False)
    negative["request_satisfied"] = None
    negative["request_gap"] = {"quote": "", "problem": "Whole-request completion is unverified"}
    generator, _ = _generator(context, rounds=[[_challenge("partial")] for _ in range(MAX_AUDIT_CASES)],
                              cases={"partial": negative})
    with pytest.raises(ValueError, match="admitted Audit case"):
        await generator._generate(context)
    assert not context.trustworthy and not context.audit_trials
    assert not any(item["kind"] == "contract_gap" for item in context.validation_findings)
    assert all("resolved labels" in item["problem"] for item in context.audit_rejections)


@pytest.mark.asyncio
async def test_repeated_boolean_disagreement_uses_repairs_but_still_stops_at_the_cap():
    context = _context()
    blocked = _case("blocked", passed=False, done=True, blocked=True)
    generator, seen = _generator(
        context, implementations=(OVERBROAD, OVERBROAD, OVERBROAD), max_repairs=2,
        rounds=[[_challenge("blocked")]], cases={"blocked": blocked},
    )
    with pytest.raises(ValueError, match="after repair budget"):
        await generator._generate(context)
    assert not context.trustworthy and len(seen.implementations) == 3
    assert context.grade_reports["audit_1"].success
    assert any(item["kind"] == "check_mismatch" for item in context.validation_findings)
    assert not any(item["kind"] == "contract_gap" for item in context.validation_findings)


def test_a_rejected_subgoal_prevents_false_contract_gap_routing():
    context = _context()
    unmet = _case("unmet", passed=True, done=False)
    unmet.update(request_satisfied=False, request_gap={"quote": QUERY, "problem": "Alice is pending"})
    context.audit_trials.append(unmet)
    context.grade_spec = grade_spec_from_contract(context.spec, context.evidence)
    context.grade_fcn = bind_implementation(context, CORRECT)
    evaluate_trials(context, compile_grade_fcn(context.grade_fcn))
    assert not context.grade_reports["unmet"].success
    assert any(item["kind"] == "label_dispute" and item["trial_id"] == "unmet"
               for item in context.validation_findings)
    assert not any(item["kind"] in {"check_mismatch", "calibration_mismatch", "contract_gap"}
                   for item in context.validation_findings)


@pytest.mark.asyncio
async def test_unverified_whole_request_reference_stops_before_grade_or_audit():
    context = _context()
    context.trials[0]["request_satisfied"] = None
    context.trials[0]["request_gap"] = {"quote": "", "problem": "Whole-request completion is unverified"}
    generator, seen = _generator(context, rounds=[], cases={})
    with pytest.raises(ValueError, match="independently verified whole-request verdict"):
        await generator._generate(context)
    assert not context.trustworthy and context.grade_feedback["accepted"] is False
    assert [(item["kind"], item["owner"], item["trial_id"]) for item in context.grade_feedback["feedback"]] == [
        ("label_dispute", "query_gen", "reference")]
    assert context.validation_findings == []
    assert not seen.implementations and not seen.stages and not seen.executions


@pytest.mark.asyncio
async def test_typed_negative_survives_deduplication_and_repairs_a_wrong_boolean_grader():
    context = _context()
    reference = context.trials[0]
    reference["trajectory"][0].update(arguments={"done": True}, result={"done": True})
    typed_negative = deepcopy(reference)
    typed_negative.update(id="numeric_done", provenance="near_miss", judge_decision=False,
                          request_satisfied=False, check_results={"finish": False})
    typed_negative["trajectory"][0].update(arguments={"done": 1}, result={"done": 1})
    typed_negative["final_state"]["Env"]["done"] = 1
    wrong_boolean = CORRECT.replace('row["done"] is True', 'row["done"] == True')
    generator, _ = _generator(
        context, implementations=(wrong_boolean, CORRECT),
        rounds=[[_challenge("numeric_done")], [_challenge("fresh")]],
        cases={"numeric_done": typed_negative, "fresh": _case("fresh", passed=False)},
    )
    await generator._generate(context)
    assert context.trustworthy and context.audit_rejections == []
    assert context.audit_trials[0]["final_state"]["Env"]["done"] == 1
    assert context.grade_reports["audit_1"].reward == 0
    assert not compile_grade_fcn(context.grade_fcn).evaluate(
        typed_negative["trajectory"], context.initial_state, typed_negative["final_state"],
    ).success


@pytest.mark.asyncio
async def test_same_visible_boolean_failure_can_be_fixed_within_the_existing_repair_cap():
    context = _context()
    blocked = _case("blocked", passed=False, done=True, blocked=True)
    fresh = _case("fresh", passed=False)
    for state in [context.initial_state, *(trial["final_state"] for trial in context.trials),
                  blocked["final_state"], fresh["final_state"]]:
        state["Env"]["revoked"] = False
    partly_repaired = OVERBROAD.replace('f["Env"]["done"] is True',
                                       'f["Env"]["done"] is True and not f["Env"]["revoked"]')
    fully_repaired = CORRECT.replace('row["blocked"] is False',
                                    'row["blocked"] is False and not row["revoked"]')
    generator, seen = _generator(
        context, implementations=(OVERBROAD, partly_repaired, fully_repaired), max_repairs=2,
        rounds=[[_challenge("blocked")], [_challenge("fresh")]],
        cases={"blocked": blocked, "fresh": fresh},
    )
    await generator._generate(context)
    assert context.trustworthy and context.validation_findings == []
    assert len(seen.implementations) == 3
    revoked = {"Env": {"done": True, "blocked": False, "revoked": True}}
    assert compile_grade_fcn(seen.implementations[0]).evaluate([], context.initial_state, revoked).success
    assert not compile_grade_fcn(seen.implementations[1]).evaluate([], context.initial_state, revoked).success
    assert context.grade_reports["audit_1"].reward == 0
    assert context.audit_trials[-1]["audit_grade_fcn_sha256"] == implementation_digest(context.grade_fcn)


@pytest.mark.parametrize("calls, message", [
    (["0"], "Unknown reference call ID.*read_current"),
    ([{"id": "write", "tool": "Env_write", "arguments": []}], "arguments must be an object"),
    (["read_current", "read_current"], "repeats a call id"),
    ([{"id": "write", "tool": "Env_write", "arguments": {
        "id": {"$from": {"call": "read_current", "path": ["id"]}}}}, "read_current"], "earlier call"),
    ([{"id": "write", "tool": "Env_secret", "arguments": {}}], "public tool"),
])
def test_audit_preflight_validates_exact_plan_ids_and_shared_call_contract(calls, message):
    plan = [{"id": "read_current", "tool": "Env_read", "arguments": {}}]
    with pytest.raises(AssertionError, match=message):
        parse_audit({"challenges": [{**AUDIT_CHALLENGE,
            "edit": {"tool_calls": calls, "reply": "Done."}}]},
            check_ids=AUDIT_CHECK_IDS, remaining=1, plan=plan, tools={"Env_read", "Env_write"})


def test_audit_preflight_accepts_new_public_tools_and_zero_call_omissions():
    plan = [{"id": "read_current", "tool": "Env_read", "arguments": {}}]
    for calls in ([], ["read_current", {"id": "write", "tool": "Env_write", "arguments": {
            "id": {"$from": {"call": "read_current", "path": ["id"]}}}}]):
        parsed = parse_audit({"challenges": [{**AUDIT_CHALLENGE,
            "edit": {"tool_calls": calls, "reply": "Done."}}]},
            check_ids=AUDIT_CHECK_IDS, remaining=1, plan=plan, tools={"Env_read", "Env_write"})
        assert parsed[0]["edit"]["tool_calls"] == ([plan[0], calls[1]] if calls else [])


@pytest.mark.asyncio
async def test_bad_second_edit_retries_whole_packet_before_any_execution_or_budget_spend():
    context = _context()
    context.reference_plan = [{"id": "read_current", "tool": "Env_read", "arguments": {}}]
    context.public_tool_names = ["Env_read"]
    bad = {**_challenge("invalid"), "edit": {"tool_calls": ["0"], "reply": "Done."}}
    generator, seen = _generator(context, rounds=[[_challenge("first"), bad], [_challenge("first")]],
                                 cases={"first": _case("first", passed=False)})
    generator.context_manager = GenContextManager()
    run_stage = generator._run_stage

    async def stage(agent, **kwargs):
        generator.context_manager.remember_prompt_contract(context.id, "audit", kwargs["build_prompt"]())
        if len(seen.stages) == 1:
            assert seen.executions == [] and audit_cases_used(context) == 0
            assert "read_current" in generator.context_manager.get_prompt(context.id, "audit")
        return await run_stage(agent, **kwargs)

    generator._run_stage = stage
    grader = compile_grade_fcn(bind_grade_spec(grade_spec_from_contract(context.spec, context.evidence), CORRECT))
    context.grade_fcn = grader.source
    evaluate_trials(context, grader)
    await GradeGen._audit_grade(generator, context, grader, sub_id="audit")
    assert len(seen.stages) == 2 and len(seen.executions) == 1
    assert context.audit_budget == MAX_AUDIT_CASES and context.audit_rejections == []


@pytest.mark.parametrize("replacement_succeeds", [True, False])
@pytest.mark.asyncio
async def test_final_repaired_source_gets_only_one_accounted_plan_error_replacement(replacement_succeeds):
    from src.gen.grade_gen.contrast import ContrastCaseError
    context = _context()
    names = [f"blocked_{index}" for index in range(MAX_AUDIT_CASES)]
    refusal = ContrastCaseError("plan could not execute", {}, pre_judge_plan_error=True)
    generator, seen = _generator(
        context, implementations=(OVERBROAD, CORRECT), max_repairs=1,
        rounds=[[_challenge(name) for name in names], [_challenge("refused")], [_challenge("replacement")]],
        cases={**{name: _case(name, passed=False, done=True, blocked=True) for name in names},
               "refused": refusal,
               "replacement": _case("replacement", passed=False) if replacement_succeeds else refusal},
    )
    if replacement_succeeds:
        await generator._generate(context)
        assert context.trustworthy and audited(context)
    else:
        with pytest.raises(ValueError, match="final implementation"):
            await generator._generate(context)
        assert not context.trustworthy and not audited(context)
    assert len(seen.implementations) == 2
    assert len(seen.executions) == audit_cases_used(context) == context.audit_budget == MAX_AUDIT_CASES + 2
    assert sum(bool(item.get("replacement_granted")) for item in context.audit_rejections) == 1


@pytest.mark.parametrize("pre_judge", [False, True])
@pytest.mark.asyncio
async def test_replay_and_post_judge_misses_cannot_request_replacement(pre_judge):
    from src.gen.grade_gen.contrast import ContrastCaseError
    context = _context()
    if pre_judge:
        # A replay error is unverified, but never classified as an editable plan error.
        rejected = ContrastCaseError("replay diverged", {}, pre_judge_plan_error=False)
    else:
        rejected = _case("miss", passed=True, provenance="near_miss")
        rejected["check_results"] = {"finish": False} # inconsistent Judge vector
    generator, seen = _generator(context, rounds=[[_challenge("miss")] * MAX_AUDIT_CASES],
                                 cases={"miss": rejected}, max_repairs=0)
    with pytest.raises(ValueError, match="final implementation"):
        await generator._generate(context)
    assert context.audit_budget == audit_cases_used(context) == MAX_AUDIT_CASES
    assert not any(item.get("replacement_granted") for item in context.audit_rejections)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["continuation", "overflow", "fresh"])
async def test_grade_repair_attaches_new_cases_and_restarts_with_source_and_all_cases(monkeypatch, mode):
    generator = object.__new__(GradeGen)
    generator.config = SimpleNamespace(output_max_retries=1, max_sdk_turns=3)
    generator.context_manager = GenContextManager()
    generator.grade_agent = SimpleNamespace(name="GradeAgent")
    source = "def evaluate(trajectory, initial_state, final_state):\n    return verdict({})"
    context = GradeGenContext(
        id="repair", grade_fcn=source,
        trials=[{"id": "reference", "trajectory": [], "state_diff": "base evidence"}],
        audit_trials=[
            {"id": "audit_1", "trajectory": [], "state_diff": "previous evidence"},
            {"id": "audit_2", "trajectory": [], "state_diff": "new evidence"},
        ],
    )
    sub_id = "grade"
    prior = generator.context_manager.get_session(context.id, sub_id)
    if mode != "fresh":
        await prior.add_items([{"role": "user", "content": "Base and previous evidence"},
                               {"role": "assistant", "content": source}])
    received, sessions, contracts = [], [], []

    async def run(_agent, *, input, session, **_kwargs):
        received.append(input)
        sessions.append(session)
        contracts.append(generator.context_manager.get_prompt_contract(context.id, sub_id))
        if mode == "overflow" and len(sessions) == 1:
            raise ContextOverflowError("No room for a completion")
        await session.add_items([{"role": "user", "content": input}])
        return SimpleNamespace(final_output=f"<grade>{source}</grade>")

    async def log(**_kwargs):
        return {"grade": source}

    generator._run_agent, generator.log = run, log
    monkeypatch.setattr("src.gen.grade_gen.bind_grade_spec", lambda _spec, implementation, **_kwargs: implementation)
    monkeypatch.setattr("src.gen.grade_gen.compile_grade_fcn", lambda *_args, **_kwargs: SimpleNamespace(
        evaluate=lambda *_args: SimpleNamespace(error=None)))
    monkeypatch.setattr("src.gen.grade_gen.validate_grade_implementation", lambda *_args: None)
    feedback = {"feedback": [{"problem": "Repair the selector"}]}
    try:
        assert await generator._implement_grade(
            context, sub_id=sub_id, feedback=feedback, audit_start=1,
        ) == source
        assert all(source in contract and "base evidence" in contract
                   and "previous evidence" in contract and "new evidence" in contract for contract in contracts)
        if mode != "fresh":
            assert "new evidence" in received[0]
            assert "base evidence" not in received[0] and "previous evidence" not in received[0]
            assert source not in received[0]
        if mode == "overflow":
            assert sessions[0] is not sessions[1]
            assert source in received[1] and "base evidence" in received[1]
        if mode == "fresh":
            assert source in received[0] and "previous evidence" in received[0]
        previous_source = source
        source = "def evaluate(trajectory, initial_state, final_state):\n    return verdict({'done': (True, {})})"
        context.grade_fcn = source
        feedback = {"feedback": [{"problem": "Repair the currency"}]}
        received.clear()
        contracts.clear()
        await generator._implement_grade(
            context, sub_id=sub_id, feedback=feedback, audit_start=2,
        )
        assert len(received) == 1
        assert "new evidence" not in received[0]
        assert source in contracts[0] and previous_source not in contracts[0]
        assert "Repair the currency" in contracts[0] and "Repair the selector" not in contracts[0]
    finally:
        generator.context_manager.close_session(context.id)


@pytest.mark.asyncio
@pytest.mark.parametrize("repair", [False, True])
@pytest.mark.parametrize("defect", ["syntax", "runtime"])
async def test_overflow_after_invalid_module_preserves_the_latest_source_and_feedback(monkeypatch, repair, defect):
    generator = object.__new__(GradeGen)
    generator.config = SimpleNamespace(output_max_retries=2, max_sdk_turns=3)
    generator.context_manager = GenContextManager()
    generator.grade_agent = SimpleNamespace(name="GradeAgent")
    previous = "def evaluate(t, i, f):\n    return verdict({})"
    rejected = (
        "def evaluate(trajectory, initial_state, final_state):\n    return verdict({'done':"
        if defect == "syntax" else
        "def evaluate(trajectory, initial_state, final_state):\n    return unknown_value"
    )
    corrected = "def evaluate(trajectory, initial_state, final_state):\n    return verdict({})"
    context = GradeGenContext(
        id="output-overflow", grade_fcn=previous if repair else "",
        trials=[{"id": "reference", "trajectory": [], "state_diff": "Complete regression evidence"}],
    )
    session = generator.context_manager.get_session(context.id, "grade")
    if repair:
        await session.add_items([{"role": "assistant", "content": previous}])
    received = []

    async def run(_agent, *, input, session, **_kwargs):
        received.append(input)
        if len(received) == 2:
            raise ContextOverflowError("Conversation full")
        if len(received) == 3:
            assert await session.get_items() == []
            assert rejected in input and previous not in input
            assert "Complete regression evidence" in input
            assert ("SyntaxError" if defect == "syntax" else "NameError") in input
            if repair:
                assert "Preserve the unaffected check" in input
        source = rejected if len(received) == 1 else corrected
        await session.add_items([{"role": "user", "content": input},
                                 {"role": "assistant", "content": source}])
        return SimpleNamespace(final_output=source)

    async def log(*, output, **_kwargs):
        return {"grade": output.final_output}

    def compile_module(source, **_kwargs):
        compile(source, "<grader>", "exec")
        return SimpleNamespace(evaluate=lambda *_args: SimpleNamespace(
            error="NameError: unknown_value" if source == rejected else None))

    generator._run_agent, generator.log = run, log
    monkeypatch.setattr("src.gen.grade_gen.bind_grade_spec", lambda _spec, source, **_kwargs: source)
    monkeypatch.setattr("src.gen.grade_gen.compile_grade_fcn", compile_module)
    monkeypatch.setattr("src.gen.grade_gen.validate_grade_implementation", lambda *_args: None)
    try:
        assert await generator._implement_grade(
            context, sub_id="grade",
            feedback={"feedback": [{"problem": "Preserve the unaffected check"}]} if repair else None,
        ) == corrected
        assert len(received) == 3 and context.grade_fcn == (previous if repair else "")
    finally:
        generator.context_manager.close_session(context.id)


@pytest.mark.asyncio
async def test_new_implementation_audit_drops_stale_session_and_retry_contract():
    context = _context()
    generator, seen = _generator(
        context, implementations=(OVERBROAD, CORRECT),
        rounds=[[_challenge("blocked")], [_challenge("fresh")]],
        cases={"blocked": _case("blocked", passed=False, done=True, blocked=True),
               "fresh": _case("fresh", passed=False)}, max_repairs=1,
    )
    manager = generator.context_manager = GenContextManager()
    sub_id = generator._agent_sub_id(context, generator.audit_agent)
    stale = manager.get_session(context.id, sub_id)
    await stale.add_items([{"role": "user", "content": "STALE AUDIT"}])
    manager.remember_prompt_contract(context.id, sub_id, "STALE RETRY CONTRACT")
    run_stage, sessions = generator._run_stage, []

    async def stage(agent, *, build_prompt, **kwargs):
        session = manager.get_session(context.id, sub_id)
        assert session is not stale and await session.get_items() == []
        assert manager.get_prompt_contract(context.id, sub_id) is None
        prompt = build_prompt()
        assert "STALE" not in prompt
        assert '"trial_id":"reference"' in prompt and "# Outcomes" in prompt
        assert implementation_source(context.grade_fcn) in prompt
        sessions.append(session)
        manager.remember_prompt_contract(context.id, sub_id, prompt)
        await session.add_items([{"role": "user", "content": prompt}])
        return await run_stage(agent, build_prompt=lambda: prompt, **kwargs)

    generator._run_stage = stage
    try:
        await generator._generate(context)
        assert context.trustworthy and len(sessions) == 2 and sessions[0] is not sessions[1]
        assert len(seen.implementations) == 2
    finally:
        manager.close_session(context.id)


def _bound_probe_context():
    initial = {"Env": {"decisions": {
        "D0": {"id": "D0", "credit_id": "CRD-1", "status": "draft", "amount": 100, "note": "init"},
    }}}
    final_ref = {"Env": {"decisions": {
        "D0": {"id": "D0", "credit_id": "CRD-1", "status": "draft", "amount": 100, "note": "init"},
        "D1": {"id": "D1", "credit_id": "CRD-1", "status": "approved", "amount": 250, "note": "ok", "currency": "USD"},
    }}}
    final_neg = {"Env": {"decisions": {
        "D0": {"id": "D0", "credit_id": "CRD-1", "status": "draft", "amount": 100, "note": "init"},
        "D1": {"id": "D1", "credit_id": "CRD-1", "status": "rejected", "amount": 250, "note": "no", "currency": "USD"},
    }}}
    binding = {
        "assertions": [{
            "id": "approved_row", "op": "rows_equal", "scope": "approved decision for CRD-1",
            "fields": ["credit_id", "status", "amount"],
            "expected": [{"credit_id": "CRD-1", "status": "approved", "amount": 250}],
            "sources": [{"kind": "request", "quote": "Approve CRD-1 for 250."}],
        }],
        "mutations": [{"env": "Env", "collection": "decisions",
                       "fields": [["credit_id"], ["status"], ["amount"], ["note"], ["currency"]],
                       "create": True, "delete": False,
                       "reason": "Create scoped approval/correction decision records for CRD-1 for 250 USD."}],
        "allowed_variation": "voided self-correction draft",
    }
    checks = [TaskCheck("approve", "subgoal", "Approve CRD-1 for 250", "state", "Reject CRD-1")]
    spec = TaskSpec("Approve CRD-1", "Approve credit CRD-1 for 250 USD", [
        {"lever": "implicit_reference", "realization": "Resolve CRD-1"},
        {"lever": "action_compression", "realization": "Record approval"},
    ], checks)
    ref_trial = {
        "id": "reference", "provenance": "reference",
        "judge_decision": True, "request_satisfied": True,
        "check_results": {"approve": True}, "target_check_ids": ["approve"],
        "trajectory": [
            {"call_id": 0, "name": "Env_get_credit", "arguments": {"id": "CRD-1"}, "result": {"ok": True}, "ok": True},
            {"call_id": 1, "name": "Env_create_decision", "arguments": {"credit_id": "CRD-1"}, "result": {"id": "D1"}, "ok": True},
        ],
        "final_state": final_ref, "state_diff": "added D1",
    }
    neg_trial = {
        "id": "near_miss_approve", "provenance": "near_miss",
        "judge_decision": False, "request_satisfied": False,
        "check_results": {"approve": False}, "target_check_ids": ["approve"],
        "trajectory": [
            {"call_id": 0, "name": "Env_create_decision", "arguments": {"credit_id": "CRD-1"}, "result": {"id": "D1"}, "ok": True},
        ],
        "final_state": final_neg, "state_diff": "added rejected D1",
    }
    return GradeGenContext(
        id="probe_ctx", query="Approve CRD-1 for 250.",
        spec=spec,
        evidence={"approve": {"task_description": "Approve CRD-1 for 250.", "binding": binding}},
        initial_state=initial,
        trials=[ref_trial, neg_trial],
        noop_check_results={"approve": False},
        input_identity={"algorithm": "sha256", "digest": "2" * 64},
        review={"accepted": True},
        collateral_seed={},
    )


def test_bulk_claim_probe_catches_subject_and_collection_wide_blind_claiming():
    context = _bound_probe_context()
    grade_spec = grade_spec_from_contract(context.spec, context.evidence)

    # Reproduces 0039/p0 & 0006/p1: blindly attaches every @record for CRD-1 onto the observed row
    subject_bulk = """
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    rows = [r for r in table(final_state, "decisions", env="Env").values() if r.get("credit_id") == "CRD-1"]
    all_claims = [r["@record"] for r in rows]
    approved = [r for r in rows if r.get("status") == "approved"]
    return [{**r, "@record": all_claims} for r in approved]
"""
    evaluate_trials(context, compile_grade_fcn(bind_grade_spec(grade_spec, subject_bulk, drift={})))
    assert any(f["kind"] == "bulk_claim_defect" and f["probe"] == "subject_rogue"
               for f in context.validation_findings)
    assert "bulk_claim_defect" in BLOCKING_KINDS

    # Collection-wide blind claiming also caught by the unified subject_rogue probe
    collection_bulk = """
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    rows = list(table(final_state, "decisions", env="Env").values())
    all_claims = [r["@record"] for r in rows]
    approved = [r for r in rows if r.get("credit_id") == "CRD-1" and r.get("status") == "approved"]
    return [{**r, "@record": all_claims} for r in approved]
"""
    evaluate_trials(context, compile_grade_fcn(bind_grade_spec(grade_spec, collection_bulk, drift={})))
    assert any(f["kind"] == "bulk_claim_defect" and f["probe"] == "subject_rogue"
               for f in context.validation_findings)

    # Clean grader using inactive_claims passes with zero bulk_claim_defect
    clean_observer = """
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    rows = [r for r in table(final_state, "decisions", env="Env").values() if r.get("credit_id") == "CRD-1"]
    inactive = inactive_claims(rows, status_field="status", allowed={"voided", "superseded"})
    approved = [r for r in rows if r.get("status") == "approved"]
    return [{**r, "@record": [r["@record"], *inactive]} for r in approved]
"""
    evaluate_trials(context, compile_grade_fcn(bind_grade_spec(grade_spec, clean_observer, drift={})))
    assert not any(f["kind"] == "bulk_claim_defect" for f in context.validation_findings)
    assert context.validation_findings == []

    # Legitimate rows_include grader returning all rows of collection is NOT falsely flagged
    include_ctx = _bound_probe_context()
    include_ctx.evidence["approve"]["binding"]["assertions"][0]["op"] = "rows_include"
    include_ctx.evidence["approve"]["binding"]["assertions"][0]["extras"] = "extra decisions are harmless"
    include_spec = grade_spec_from_contract(include_ctx.spec, include_ctx.evidence)
    include_observer = """
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return list(table(final_state, "decisions", env="Env").values())
"""
    evaluate_trials(include_ctx, compile_grade_fcn(bind_grade_spec(include_spec, include_observer, drift={})))
    assert not any(f["kind"] == "bulk_claim_defect" for f in include_ctx.validation_findings)


def test_diagnostic_probes_and_changed_records_render_expected_signals():
    from src.gen.grade_gen.state import diagnostic_probes, render_changed_records

    context = _bound_probe_context()
    context.evidence["approve"]["binding"]["unbound_fields"] = {"Env.decisions.note": "Historical metadata only"}
    grade_spec = grade_spec_from_contract(context.spec, context.evidence)
    observer = """
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    rows = [r for r in table(final_state, "decisions", env="Env").values()
            if r.get("credit_id") == "CRD-1" and r.get("status") == "approved"]
    return rows
"""
    grader = compile_grade_fcn(bind_grade_spec(grade_spec, observer, drift={}))
    evaluate_trials(context, grader)

    # Inventory includes incomplete attempts too; visibility never establishes authorization.
    changed = json.loads(render_changed_records(context))
    assert changed == {key: [{"env": "Env", "collection": "decisions", "id": "D1", "added": True}]
                       for key in ("reference", "near_miss_approve")}

    # Non-ordering task: inspect unchecked values even when historical metadata calls them optional.
    context.query = "Before lunch, approve credit CRD-1."  # ordinary prose "Before" must NOT trigger order probe
    diag = diagnostic_probes(context, grader)
    assert "Env.decisions[D1].currency" in diag
    assert "Env.decisions[D1].note" in diag
    assert "Order sensitivity" not in diag

    # Ordering lever task: surfaces order-sensitivity note when reversing tool calls still passes
    context.spec.levers = [{"lever": "ordering", "realization": "verify prerequisite before approval"}]
    diag_order = diagnostic_probes(context, grader)
    assert "reversing the reference tool-call order" in diag_order


@pytest.mark.asyncio
async def test_audit_rejections_preserve_judge_rationale_without_granting_coverage():
    context = _context(include_negative=False)
    # Executed negative that Judge says did NOT fail the targeted check ("finish": True while decision=False is invalid)
    bad_case = _case("wrong_target", passed=False)
    bad_case["check_results"] = {"finish": True}
    bad_case["judge_evidence"] = "Judge saw Alice already finished because tool call updated the status."
    generator, _seen = _generator(
        context, rounds=[[_challenge("wrong_target")] for _ in range(MAX_AUDIT_CASES + 1)],
        cases={"wrong_target": bad_case},
    )
    with pytest.raises(ValueError, match="lacks an executed negative"):
        await generator._generate(context)
    assert context.audit_rejections
    rej = context.audit_rejections[0]
    assert rej["judge_decision"] is False
    assert rej["check_results"] == {"finish": True}
    assert "Judge saw Alice already finished" in rej["judge_evidence"]
    assert uncovered_checks(context) == ["finish"]


def test_priority_hazards_surfaces_trajectory_recovery_and_env_refused():
    from src.gen.grade_gen.state import priority_hazards

    evidence = {
        "order_check": {"binding": {
            "assertions": [{"id": "a1", "op": "rows_equal", "trajectory": True, "scope": "s",
                            "fields": ["x"], "expected": [{"x": 1}], "sources": []}],
            "allowed_variation": "void and reissue draft allowed",
            "unbound_fields": {"EnvA.orders.lead_time_weeks": "optional", "EnvA.orders.note": "prose"},
        }},
    }
    out = priority_hazards(spec=None, evidence=evidence, env_refused_checks=["order_check"])
    assert "Trajectory/ordering checks (order_check)" in out
    assert "Permitted self-correction (order_check)" in out
    assert "Contrast env-refused checks (order_check)" in out
    # Plain binding without special hazards returns None (no generic boilerplate)
    plain = {"c": {"binding": {"assertions": [{"id": "a", "op": "rows_equal", "fields": ["x"], "expected": []}],
                               "allowed_variation": "none"}}}
    assert priority_hazards(spec=None, evidence=plain) == "None"


ROUTE_RULE = "Unsent same-subject drafts may be voided and replaced; live quantities may be split."
ROUTE_OBSERVER = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return list(table(final_state, "requests", env="Env").values())
'''


def _route_context():
    context = _context()
    context.evidence_schema = ROUTE_RULE
    context.evidence["finish"]["binding"] = {
        "assertions": [{"id": "completed", "op": "rows_equal", "scope": "Alice's request",
                        "fields": ["done", "blocked"], "expected": [{"done": True, "blocked": False}],
                        "sources": [{"kind": "request", "quote": QUERY}]}],
        "allowed_variation": ROUTE_RULE,
        "unbound_fields": {"Env.requests.description": "Optional caller-authored description."},
        "mutations": [{"env": "Env", "collection": "requests", "fields": [["done"], ["description"]],
                       "create": False, "delete": False, "reason": "Complete Alice's eligible request"}],
    }
    context.initial_state = {"Env": {"requests": {"alice": {"done": False, "blocked": False, "description": ""}}}}
    for case in context.trials:
        case["final_state"] = {"Env": {"requests": {"alice": {**case["final_state"]["Env"], "description": "Reference"}}}}
        _stamp_route_case(context, case)
    return context


def _stamp_route_case(context, case):
    from src.gen.grade_gen.evidence import attempt_identity
    case.update(replay_verified=True, check_label_identity=context.input_identity["digest"])
    case["attempt_sha256"] = attempt_identity(case)
    return case


def _route_case(context, name):
    case = deepcopy(context.trials[1])
    case.update(id=name, trajectory=[
        {"name": "Env_replace", "arguments": {"source": "alice", "quantity": quantity},
         "result": {"quantity": quantity}, "call_id": index, "ok": True}
        for index, quantity in enumerate((2, 4))
    ])
    return _stamp_route_case(context, case)


@pytest.mark.asyncio
async def test_supported_route_and_optional_waiver_need_native_audit_not_paper_attestations():
    context = _route_context()
    route = _route_case(context, "split")
    route["trajectory"][0]["arguments"]["description"] = "Optional alternative"
    route["final_state"]["Env"]["requests"]["alice"]["description"] = "Optional alternative"
    _stamp_route_case(context, route)
    generator, seen = _generator(context, implementations=(ROUTE_OBSERVER,),
        rounds=[[_challenge("split", expect="pass")]], cases={"split": route})
    await generator._generate(context)
    assert context.trustworthy and len(seen.executions) == len(seen.stages) == 1
    assert context.audit_budget == MAX_AUDIT_CASES
    assert audited(context) and uncovered_checks(context) == []
    assert context.grade_reports["audit_1"].success


@pytest.mark.asyncio
async def test_accepted_semantically_wrong_waived_value_stops_as_contract_gap_with_witness():
    context = _route_context()
    context.query += " Copy the authoritative description exactly."
    case = _route_case(context, "wrong-copy")
    case["final_state"]["Env"]["requests"]["alice"]["description"] = "Unrelated source content"
    case["trajectory"][0]["arguments"]["description"] = "Unrelated source content"
    case.update(request_satisfied=False, request_gap={"quote": "Copy the authoritative description exactly.",
                                                     "problem": "Unrelated content was stored."})
    _stamp_route_case(context, case)
    generator, seen = _generator(context, implementations=(ROUTE_OBSERVER,),
                                rounds=[[_challenge("falsify")]], cases={"falsify": case})
    with pytest.raises(ValueError, match="QueryGen contract review"):
        await generator._generate(context)
    assert not context.trustworthy and len(seen.executions) == len(seen.implementations) == 1
    assert any(finding["kind"] == "contract_gap" for finding in context.validation_findings)
    assert context.audit_trials[0]["attempt_sha256"] == case["attempt_sha256"]
    assert context.audit_trials[0]["request_satisfied"] is False


@pytest.mark.asyncio
async def test_rejected_duplicate_cannot_refresh_an_old_admitted_audit_source():
    context = _context()
    old = _case("old_audit", passed=False)
    _stamp_route_case(context, old)
    old["audit_grade_fcn_sha256"] = "old-source"
    context.audit_trials = [old]
    generator, seen = _generator(context, rounds=[[_challenge("duplicate")], [_challenge("duplicate")]],
                                 cases={"duplicate": old})
    with pytest.raises(ValueError, match="final implementation"):
        await generator._generate(context)
    assert not context.trustworthy and not audited(context)
    assert context.audit_trials[0]["audit_grade_fcn_sha256"] == "old-source"
    assert len(seen.executions) == len(context.audit_rejections) == 2


def _counterparty_context(*, origin="audit", positive=True):
    """N0019's executed vendor-tagged adjustment, without rerunning its baseline."""
    context = _bound_probe_context()
    assertion = context.evidence["approve"]["binding"]["assertions"][0]
    assertion["fields"].append("vendor_id")
    assertion["expected"][0]["vendor_id"] = None
    context.evidence["approve"]["binding"]["mutations"][0]["fields"].append(["vendor_id"])
    for case in context.trials:
        case["final_state"]["Env"]["decisions"]["D1"]["vendor_id"] = None
    case = deepcopy(context.trials[0 if positive else 1])
    case.update(id="tagged_vendor", provenance="alternative" if positive else "near_miss")
    case["trajectory"][0]["arguments"]["vendor_id"] = "V-0044"
    case["final_state"]["Env"]["decisions"]["D1"]["vendor_id"] = "V-0044"
    getattr(context, "audit_trials" if origin == "audit" else "retained_trials").append(case)
    return context


COUNTERPARTY_OBSERVER = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [{**row, "vendor_id": None} for key, row in table(final_state, "decisions", env="Env").items()
            if key == "D1"]
'''


@pytest.mark.parametrize("origin", ["audit", "retained"])
@pytest.mark.parametrize("positive", [True, False])
def test_live_counterparty_mismatch_blocks_independently_of_all_case_labels(origin, positive):
    from src.gen.grade_gen.state import implementation_feedback

    context = _counterparty_context(origin=origin, positive=positive)
    context.grade_spec = grade_spec_from_contract(context.spec, context.evidence)
    context.grade_fcn = bind_implementation(context, COUNTERPARTY_OBSERVER)
    evaluate_trials(context, compile_grade_fcn(context.grade_fcn))
    assert context.grade_reports["tagged_vendor"].success is positive
    mismatches = [finding for finding in context.validation_findings
                  if finding["kind"] == "observer_source_mismatch"]
    assert len(mismatches) == 1
    mismatch = mismatches[0]
    assert mismatch["trial_id"] == "tagged_vendor" and mismatch["field"] == "vendor_id"
    assert mismatch["record"] == ["Env", "decisions", "D1"]
    assert mismatch["source_value"] == "V-0044" and mismatch["observed_value"] is None
    feedback = implementation_feedback(mismatches)["feedback"][0]
    assert feedback["kind"] == "observer_source_mismatch" and feedback["owner"] == "grade_gen"
    assert "V-0044" in feedback["evidence"] and "observer_source_mismatch" in BLOCKING_KINDS


@pytest.mark.asyncio
async def test_fabricated_null_cannot_qualify_with_positive_final_source_audit():
    context = _counterparty_context()
    context.grade_spec = grade_spec_from_contract(context.spec, context.evidence)
    source = bind_implementation(context, COUNTERPARTY_OBSERVER)
    context.audit_trials[0]["audit_grade_fcn_sha256"] = implementation_digest(source)
    generator, seen = _generator(context, implementations=[COUNTERPARTY_OBSERVER], rounds=[], cases={}, max_repairs=0)
    with pytest.raises(ValueError, match="repair budget"):
        await generator._generate(context)
    assert not context.trustworthy and not seen.stages and not seen.executions
    assert context.grade_feedback["feedback"][0]["owner"] == "grade_gen"


@pytest.mark.parametrize("aliased", [True, False])
def test_legitimate_derived_projection_is_not_a_direct_field_mismatch(aliased):
    context = _bound_probe_context()
    assertion = context.evidence["approve"]["binding"]["assertions"][0]
    field = "doubled_amount" if aliased else "amount"
    assertion["fields"] = ["credit_id", "status", field]
    assertion["expected"] = [{"credit_id": "CRD-1", "status": "approved", field: 500}]
    assertion["scope"] = "Decision for CRD-1 with twice its amount as the derived projection"
    source = f'''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [{{"credit_id": row["credit_id"], "status": row["status"], "{field}": 2 * row["amount"],
              "@record": row["@record"]}} for key, row in table(final_state, "decisions", env="Env").items()
            if key == "D1"]
'''
    context.grade_spec = grade_spec_from_contract(context.spec, context.evidence)
    context.grade_fcn = bind_implementation(context, source)
    evaluate_trials(context, compile_grade_fcn(context.grade_fcn))
    assert context.grade_reports["reference"].success
    assert not any(finding["kind"] == "observer_source_mismatch" for finding in context.validation_findings)


def test_source_inspection_and_synthetic_probe_budget_record_actual_coverage():
    from src.gen.grade_gen.state import diagnostic_probes, _MAX_SENSITIVITY_PROBES

    context = _counterparty_context(origin="retained", positive=False)
    context.grade_spec = grade_spec_from_contract(context.spec, context.evidence)
    context.grade_fcn = bind_implementation(context, COUNTERPARTY_OBSERVER)
    grader = compile_grade_fcn(context.grade_fcn)
    evaluate_trials(context, grader)
    diagnostics = diagnostic_probes(context, grader)
    coverage = context.diagnostic_coverage
    assert coverage["source_fields_checked"] > 0
    assert any(field["trial_id"] == "tagged_vendor" and field["field"] == "vendor_id"
               for field in coverage["source_fields"])
    assert len(coverage["sensitivity_fields"]) <= _MAX_SENSITIVITY_PROBES
    assert coverage["sensitivity_fields"][0]["field"].endswith("_id") or coverage["sensitivity_fields"][0]["field"].endswith(".id")
    assert "not reachable semantic counterexamples" in diagnostics


def _executable_preservation_context():
    context = _bound_probe_context()
    context.query += " Do not add replacement decisions."
    context.spec.checks.append(TaskCheck("keep", "constraint", "Do not add replacement decisions", "preservation",
                                       "Add another decision"))
    context.evidence["keep"] = {
        "task_description": "Do not add replacement decisions.",
        "binding": {"assertions": [{
            "id": "only_approved_original", "op": "rows_equal", "scope": "Original decision D0",
            "fields": ["id", "status"], "expected": [{"id": "D0", "status": "approved"}],
            "sources": [{"kind": "request", "quote": "Do not add replacement decisions."}],
        }], "mutations": [], "allowed_variation": "No added replacement decisions."},
    }
    context.noop_check_results["keep"] = True
    for case in context.trials:
        case["check_results"]["keep"] = True
    return context


PRESERVATION_OBSERVER = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    rows = table(final_state, "decisions", env="Env")
    return [rows["D0"]] if check_id == "keep" else [row for key, row in rows.items() if key == "D1"]
'''


@pytest.mark.asyncio
async def test_executable_opening_contradiction_routes_to_contract_owner_without_implementation_retry():
    context = _executable_preservation_context()
    generator, seen = _generator(context, implementations=[PRESERVATION_OBSERVER], rounds=[], cases={})
    with pytest.raises(ValueError, match="QueryGen contract review"):
        await generator._generate(context)
    assert len(seen.implementations) == 1 and not seen.stages and not seen.executions
    finding = context.grade_feedback["feedback"][0]
    assert finding["kind"] == "contract_defect" and finding["owner"] == "query_gen"
    assert finding["trial_id"] == "noop" and finding["check_id"] == "keep"
    assert finding["observed"] == [{"id": "D0", "status": "draft"}]
    assert finding["expected"] == [{"id": "D0", "status": "approved"}]


@pytest.mark.asyncio
async def test_real_implementation_preflight_retains_first_executable_contradiction():
    context = _executable_preservation_context()
    context.grade_spec = grade_spec_from_contract(context.spec, context.evidence)
    generator = _unsupported_generator(PRESERVATION_OBSERVER)
    with pytest.raises(ValueError, match="QueryGen contract review"):
        await GradeGen._implement_grade.__wrapped__(generator, context, sub_id="opening")
    assert context.grade_fcn and context.grade_reports["noop"].constraints[0]["passed"] is False
    assert context.grade_feedback["feedback"][0]["check_id"] == "keep"


@pytest.mark.parametrize("mode", ["normalization", "aggregation", "constant_derived"])
def test_claims_do_not_force_derived_values_to_equal_a_raw_record(mode):
    from src.gen.grade_gen.state import diagnostic_probes

    context = _bound_probe_context()
    assertion = context.evidence["approve"]["binding"]["assertions"][0]
    if mode == "normalization":
        for case in context.trials:
            row = case["final_state"]["Env"]["decisions"]["D1"]
            row["status"] = row["status"].upper()
        expression = '[{**row, "status": row["status"].lower()} for row in rows]'
    elif mode == "aggregation":
        for case in context.trials:
            case["final_state"]["Env"]["decisions"]["D2"] = {
                "id": "D2", "credit_id": "CRD-1", "status": "approved", "amount": 50,
            }
        assertion["expected"][0]["amount"] = 300
        expression = '[{"credit_id": "CRD-1", "status": rows[0]["status"], "amount": sum(row["amount"] for row in rows), "@record": [row["@record"] for row in rows]}] if rows else []'
    else:
        assertion["expected"][0]["amount"] = 100
        # Legitimately saturated calculation: changing 250 to 251 still yields 100.
        expression = '[{**row, "amount": min(100, row["amount"])} for row in rows]'
    source = f'''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    rows = [row for key, row in table(final_state, "decisions", env="Env").items() if key in {{"D1", "D2"}}]
    return {expression}
'''
    context.grade_spec = grade_spec_from_contract(context.spec, context.evidence)
    context.grade_fcn = bind_implementation(context, source)
    grader = compile_grade_fcn(context.grade_fcn)
    evaluate_trials(context, grader)
    assert context.grade_reports["reference"].success
    assert not any(finding["kind"] == "observer_source_mismatch" for finding in context.validation_findings)
    if mode != "aggregation":
        assert "Captured source/observation discrepancies" in diagnostic_probes(context, grader)


def test_field_probe_cap_is_shared_across_repeated_evaluation_audit_and_repairs():
    from src.gen.grade_gen.state import diagnostic_probes, _MAX_SENSITIVITY_PROBES

    context = _counterparty_context()
    for case in [*context.trials, *context.audit_trials]:
        case["final_state"]["Env"]["decisions"]["D1"].update({f"extra_{index}": index for index in range(30)})
    context.grade_spec = grade_spec_from_contract(context.spec, context.evidence)
    context.grade_fcn = bind_implementation(context, COUNTERPARTY_OBSERVER)
    grader = compile_grade_fcn(context.grade_fcn)
    evaluate_trials(context, grader)
    diagnostic_probes(context, grader)
    assert context.diagnostic_coverage["probes_used"] == _MAX_SENSITIVITY_PROBES
    assert context.diagnostic_coverage["sensitivity_not_inspected"] > 0
    saved = deepcopy(context.diagnostic_coverage["field_probes"])
    evaluate_trials(context, grader)
    diagnostic_probes(context, grader)
    assert context.diagnostic_coverage["field_probes"] == saved
    truthful = COUNTERPARTY_OBSERVER.replace('{**row, "vendor_id": None}', 'dict(row)')
    context.grade_fcn = bind_implementation(context, truthful)
    evaluate_trials(context, compile_grade_fcn(context.grade_fcn))
    assert context.diagnostic_coverage["field_probes"] == saved
    assert context.diagnostic_coverage["source_mismatches"] == 0
    assert any(item["source_value"] == "V-0044" and item["observed_value"] is None
               for item in context.diagnostic_coverage["source_discrepancies"])


def test_late_real_null_identity_discrepancy_is_not_hidden_by_exhausted_probe_budget():
    from src.gen.grade_gen.state import diagnostic_probes, _MAX_SENSITIVITY_PROBES

    context = _counterparty_context()
    late = context.audit_trials.pop()
    for case in context.trials:
        case["final_state"]["Env"]["decisions"]["D1"].update({f"extra_{index}": index for index in range(30)})
    context.grade_spec = grade_spec_from_contract(context.spec, context.evidence)
    context.grade_fcn = bind_implementation(context, COUNTERPARTY_OBSERVER)
    grader = compile_grade_fcn(context.grade_fcn)
    evaluate_trials(context, grader)
    diagnostic_probes(context, grader)
    assert context.diagnostic_coverage["probes_used"] == _MAX_SENSITIVITY_PROBES
    context.audit_trials.append(late)
    evaluate_trials(context, grader)
    mismatch = next(finding for finding in context.validation_findings if finding["kind"] == "observer_source_mismatch")
    assert mismatch["response"] == "not_inspected" and mismatch["source_value"] == "V-0044"
    assert context.diagnostic_coverage["probes_used"] == _MAX_SENSITIVITY_PROBES


@pytest.mark.asyncio
async def test_reference_host_unchanged_contradiction_goes_to_querygen_not_code_repair():
    context = _executable_preservation_context()
    context.evidence["keep"]["binding"]["assertions"] = [{
        "id": "no_replacements", "op": "unchanged", "scope": "All decisions remain as opened",
        "env": "Env", "path": ["decisions"], "shape": "collection", "where": {}, "ignore_fields": [],
        "sources": [{"kind": "request", "quote": "Do not add replacement decisions."}],
    }]
    generator, seen = _generator(context, implementations=[PRESERVATION_OBSERVER], rounds=[], cases={})
    with pytest.raises(ValueError, match="QueryGen contract review"):
        await generator._generate(context)
    finding = context.grade_feedback["feedback"][0]
    assert finding["trial_id"] == "reference" and finding["check_id"] == "keep"
    assert finding["kind"] == "contract_defect" and finding["owner"] == "query_gen"
    assert len(seen.implementations) == 1 and not seen.stages and not seen.executions


@pytest.mark.asyncio
async def test_preservation_preflight_supports_public_basis_without_request_quote():
    context = _executable_preservation_context()
    entry = context.evidence["keep"]
    entry.pop("task_description")
    entry["basis"] = "The public decision policy requires retaining the opening decision."
    generator, _ = _generator(context, implementations=[PRESERVATION_OBSERVER], rounds=[], cases={})
    with pytest.raises(ValueError, match="QueryGen contract review"):
        await generator._generate(context)
    finding = context.grade_feedback["feedback"][0]
    assert finding["owner"] == "query_gen" and finding["check_id"] == "keep"
    assert finding["quote"] == context.query
    assert finding["observed"] == [{"id": "D0", "status": "draft"}]


def test_blank_identity_normalization_remains_valid_after_probe_budget_is_spent():
    from src.gen.grade_gen.state import diagnostic_probes, _MAX_SENSITIVITY_PROBES

    context = _counterparty_context()
    late = context.audit_trials.pop()
    late["final_state"]["Env"]["decisions"]["D1"]["vendor_id"] = "   "
    for case in context.trials:
        case["final_state"]["Env"]["decisions"]["D1"].update({f"extra_{index}": index for index in range(30)})
    source = COUNTERPARTY_OBSERVER.replace('"vendor_id": None', '"vendor_id": (row.get("vendor_id") or "").strip() or None')
    context.grade_spec = grade_spec_from_contract(context.spec, context.evidence)
    context.grade_fcn = bind_implementation(context, source)
    grader = compile_grade_fcn(context.grade_fcn)
    evaluate_trials(context, grader)
    diagnostic_probes(context, grader)
    assert context.diagnostic_coverage["probes_used"] == _MAX_SENSITIVITY_PROBES
    context.audit_trials.append(late)
    evaluate_trials(context, grader)
    assert context.grade_reports[late["id"]].success
    assert not any(finding["kind"] == "observer_source_mismatch" for finding in context.validation_findings)
    assert any(item["source_value"] == "   " and item["observed_value"] is None
               for item in context.diagnostic_coverage["source_discrepancies"])


LIBRARY_OBSERVER = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    if check_id == "approve" and assertion_id == "approved_row":
        return [row for key, row in table(final_state, "decisions", env="Env").items() if key == "D1"]
    works = table(final_state, "works", env="Env")
    if check_id == "approve":
        return [works["corrected-title"]]
    return [{"subject": key, "title": row["title"], "@record": row["@record"]}
            for key, row in works.items() if row["owner"] == "namesake"]
'''
NARROW_LIBRARY_OBSERVER = LIBRARY_OBSERVER.replace(
    'if row["owner"] == "namesake"', 'if row["owner"] == "namesake" and key != "corrected-title"',
)


def _library_context():
    context = _bound_probe_context()
    context.query += " Reattribute the corrected title. Keep the hydrology work separate."
    context.spec.checks.append(TaskCheck("keep", "constraint", "Keep the hydrology work separate", "preservation",
                                       "Change the genuine hydrology work"))
    works = {"corrected-title": {"title": "Alibi", "owner": "namesake"},
             "hydrology": {"title": "Hydrology", "owner": "namesake"}}
    context.initial_state["Env"]["works"] = deepcopy(works)
    binding = context.evidence["approve"]["binding"]
    binding["assertions"].append({"id": "reattributed", "op": "rows_equal", "scope": "The corrected title",
                                  "fields": ["owner"], "expected": [{"owner": "correct-author"}],
                                  "sources": [{"kind": "request", "quote": "Reattribute the corrected title."}]})
    binding["mutations"].append({"env": "Env", "collection": "works", "fields": [["owner"]],
                                 "create": False, "delete": False, "reason": "Reattribute the corrected title"})
    context.evidence["keep"] = {"task_description": "Keep the hydrology work separate.", "binding": {
        "assertions": [{"id": "linked_works", "op": "rows_equal",
                        "scope": "Every work linked to namesake, including corrected-title",
                        "fields": ["subject", "title"], "expected": [{"subject": "hydrology", "title": "Hydrology"}],
                        "sources": [{"kind": "request", "quote": "Keep the hydrology work separate."}]}],
        "allowed_variation": "Do not modify the genuine hydrology work", "mutations": [],
    }}
    context.noop_check_results["keep"] = True
    context.noop_evidence = "The title remains uncorrected, but the genuine hydrology work is already preserved."
    for trial in context.trials:
        trial["final_state"]["Env"]["works"] = deepcopy(works)
        trial["final_state"]["Env"]["works"]["corrected-title"]["owner"] = "correct-author"
        trial["check_results"]["keep"] = True
    damaged = deepcopy(context.trials[0])
    damaged.update(id="damaged_hydrology", provenance="near_miss", judge_decision=False, request_satisfied=False,
                   check_results={"approve": True, "keep": False}, target_check_ids=["keep"],
                   trajectory=[{"name": "Env_damage", "arguments": {}, "result": {}, "call_id": 0, "ok": True}])
    damaged["final_state"]["Env"]["works"]["hydrology"]["title"] = "Damaged"
    context.trials.append(damaged)
    return context


def _evaluate_source(context, implementation):
    context.grade_spec = grade_spec_from_contract(context.spec, context.evidence)
    context.grade_fcn = bind_implementation(context, implementation)
    evaluate_trials(context, compile_grade_fcn(context.grade_fcn))


def _implementation_diagnosis(context):
    selector = next(line.strip() for line in implementation_source(context.grade_fcn).splitlines()
                    if "table(initial_state" in line)
    return {"diagnosis": {"owner": "implementation", "findings": [
        {"diagnostic_id": entry["id"], "assertion_id": "completed",
         "source_quote": selector,
         "evidence_quote": "Alice's request",
         "explanation": "The binding compares the final request; this selector incorrectly reads its opening state."}
        for entry in pending_diagnostics(context) if not entry.get("diagnosis")
        and entry["finding"].get("kind") != "observation_review"
    ]}}


def _disposition_packet(context, challenge, *, assertion_id="completed"):
    from src.gen.grade_gen.state import current_diagnostic_facts
    items = []
    for entry in sorted(pending_diagnostics(context), key=lambda entry: entry["finding"].get("kind") == "observation_review"):
        item = {"diagnostic_id": entry["id"], "assertion_id": assertion_id,
                "source_quote": implementation_source(context.grade_fcn).strip(),
                "evidence_quote": "Alice's request" if assertion_id == "completed" else "Hydrology",
                "explanation": "The current selector preserves the complete reviewed scope and the original attempt now agrees for that reason."}
        if entry["finding"].get("kind") == "observation_review":
            item.update(owner="supported", public_quote=context.query,
                        evidence_quote=current_diagnostic_facts(context, entry)["opening_sources"],
                        explanation="The current observer copies the actual stored completion flag; it no longer substitutes the opening flag.")
        items.append(item)
    return {"challenges": [challenge], "diagnostic_dispositions": items}


def test_mismatch_packet_leads_with_failed_scope_not_large_passing_assertions_or_unrelated_false_checks():
    context = _library_context()
    _evaluate_source(context, LIBRARY_OBSERVER)
    keep = context.grade_reports["noop"].constraints[0]
    context.evidence["keep"]["binding"]["assertions"].insert(0, {
        "id": "authority", "op": "rows_equal", "scope": "Passing authority snapshot", "fields": ["blob"],
    })
    keep["evidence"] = {"authority": {"passed": True, "observed": [{"blob": "LARGE" * 2000}]}, **keep["evidence"]}
    packet = render_mismatch_rationales(context)
    executable = packet.split("attempt/noop/opening_sources")[0]
    assert "linked_works" in executable and "including corrected-title" in executable
    assert "corrected-title" in executable and "hydrology" in executable and "records" in executable
    assert "authority" not in executable and "LARGE" not in executable
    assert "approved_row" not in executable  # noop's unrelated false subgoal is not this dispute
    assert context.noop_evidence in packet


@pytest.mark.asyncio
@pytest.mark.parametrize("owner", ["contract", "unresolved"])
async def test_library_noop_conflict_has_one_ownership_round_not_an_automatic_code_repair(owner):
    context = _library_context()
    packet = ({"contract_finding": {"quote": "Keep the hydrology work separate.",
                                   "problem": "The linked-work set incorrectly includes the requested correction in preservation."}}
              if owner == "contract" else {"diagnosis": {"owner": "unresolved", "problem": "Scope authority is ambiguous."}})
    generator, seen = _generator(context, implementations=[LIBRARY_OBSERVER], rounds=[packet], cases={}, max_repairs=3)
    context.audit_case_runner = None  # Diagnosis is parsed before the executable-case requirement.
    with pytest.raises(ValueError, match="QueryGen contract review" if owner == "contract" else "unresolved ownership"):
        await generator._generate(context)
    assert len(seen.implementations) == len(seen.stages) == 1 and seen.feedback == [None]
    assert audit_cases_used(context) == 0 and not seen.executions and not audited(context)
    assert sum(bool(entry.get("diagnostic_round")) for entry in context.diagnostics) == 1
    assert context.diagnostics[0]["diagnosis"]["owner"] == owner
    if owner == "contract":
        assert [(item["owner"], item["check_id"]) for item in context.grade_feedback["feedback"]] == [
            ("query_gen", "keep"),
        ]
    assert context.audit_budget == MAX_AUDIT_CASES and not context.trustworthy


@pytest.mark.asyncio
async def test_dropping_the_disputed_row_cannot_erase_original_scope_or_reopen_diagnosis_after_reload():
    context = _library_context()
    original = deepcopy(context)
    generator, _ = _generator(context, implementations=[LIBRARY_OBSERVER], rounds=[
        {"diagnosis": {"owner": "unresolved", "problem": "The opening set contradicts preservation meaning."}},
    ], cases={})
    with pytest.raises(ValueError, match="unresolved ownership"):
        await generator._generate(context)
    original.diagnostics = deepcopy(context.diagnostics)
    saved = deepcopy(original.diagnostics)
    _evaluate_source(original, NARROW_LIBRARY_OBSERVER)
    assert not original.validation_findings and original.diagnostics == saved
    final_case = deepcopy(original.trials[0])
    final_case.update(id="preloaded", provenance="alternative", trajectory=[
        {"name": "Env_recover", "arguments": {}, "result": {}, "call_id": 0, "ok": True}],
        audit_grade_fcn_sha256=implementation_digest(original.grade_fcn))
    original.audit_trials.append(final_case)
    generator, seen = _generator(original, implementations=[NARROW_LIBRARY_OBSERVER], rounds=[], cases={}, max_repairs=3)
    with pytest.raises(ValueError, match="unresolved ownership"):
        await generator._generate(original)
    assert not seen.stages and not seen.executions and audited(original)
    assert original.diagnostics == saved and not original.trustworthy


@pytest.mark.asyncio
async def test_reviewed_library_rebinding_requires_explicit_disposition_and_actual_final_source_audit():
    context = _library_context()
    _evaluate_source(context, LIBRARY_OBSERVER)
    entry = context.diagnostics[0]
    entry["diagnostic_round"] = True
    entry["diagnosis"] = {"owner": "unresolved", "problem": "Original preservation scope included corrective work."}
    original = deepcopy(entry)
    context.evidence["keep"]["binding"]["assertions"][0]["scope"] = "The genuine Hydrology work only, excluding the corrected title"
    context.input_identity["digest"] = "3" * 64
    recovery = deepcopy(context.trials[0])
    recovery.update(id="recovery", provenance="alternative", trajectory=[
        {"name": "Env_correct_metadata", "arguments": {}, "result": {}, "call_id": 0, "ok": True}])
    generator, seen = _generator(
        context, implementations=[NARROW_LIBRARY_OBSERVER], max_repairs=0,
        rounds=[lambda ctx: _disposition_packet(ctx, {"check_id": "approve", "expect": "pass", "instruction": "recovery"},
                                               assertion_id="linked_works")], cases={"recovery": recovery},
    )
    await generator._generate(context)
    assert context.trustworthy and audited(context) and len(seen.executions) == 1
    assert context.diagnostics[0]["evidence"] == original["evidence"]
    assert context.diagnostics[0]["binding_sha256"] == original["binding_sha256"]
    assert context.diagnostics[0]["diagnosis"] == original["diagnosis"]
    assert context.grade_reports["noop"].constraints[0]["passed"] and not context.grade_reports["noop"].success
    assert not context.grade_reports["damaged_hydrology"].success
    assert not context.grade_reports["near_miss_approve"].success
    wrong_author = deepcopy(recovery["final_state"])
    wrong_author["Env"]["works"]["corrected-title"]["owner"] = "namesake"
    wrong_report = compile_grade_fcn(context.grade_fcn).evaluate([], context.initial_state, wrong_author)
    assert not wrong_report.success and "approve" in wrong_report.failed_subgoal_ids
    assert not pending_diagnostics(context)


@pytest.mark.asyncio
@pytest.mark.parametrize("max_repairs", [0, 1, 2])
async def test_implementation_diagnosis_spends_existing_repair_budget_and_never_supplies_a_case(max_repairs):
    context = _route_context()
    wrong = ROUTE_OBSERVER.replace("table(final_state", "table(initial_state")
    rounds = [] if max_repairs == 0 else [_implementation_diagnosis]
    if max_repairs == 2:
        rounds.append(lambda ctx: _disposition_packet(ctx, _challenge("recovery", expect="pass")))
    generator, seen = _generator(context, implementations=[wrong, ROUTE_OBSERVER], rounds=rounds,
                                cases={"recovery": _route_case(context, "recovery")}, max_repairs=max_repairs)
    if max_repairs < 2:
        with pytest.raises(ValueError, match="unresolved ownership" if max_repairs == 0 else "repair budget"):
            await generator._generate(context)
        assert len(seen.implementations) == 1 and not seen.executions
        assert len(seen.stages) == max_repairs and not context.trustworthy
    else:
        await generator._generate(context)
        assert len(seen.implementations) == 2 and len(seen.stages) == 2 and len(seen.executions) == 1
        assert context.trustworthy and audited(context) and not pending_diagnostics(context)
        assert all(item["kind"] == "implementation_diagnosis" for item in seen.feedback[-1]["feedback"])
    assert context.audit_budget == MAX_AUDIT_CASES


@pytest.mark.asyncio
async def test_resolved_diagnostic_is_source_and_input_specific_and_needs_evidence_not_a_boolean():
    context = _route_context()
    generator, _ = _generator(
        context, implementations=[ROUTE_OBSERVER.replace("table(final_state", "table(initial_state"), ROUTE_OBSERVER],
        rounds=[_implementation_diagnosis, lambda ctx: _disposition_packet(ctx, _challenge("recovery", expect="pass"))],
        cases={"recovery": _route_case(context, "recovery")}, max_repairs=2,
    )
    await generator._generate(context)
    assert not pending_diagnostics(context)
    generator, seen = _generator(context, implementations=[ROUTE_OBSERVER], rounds=[], cases={}, max_repairs=2)
    await generator._generate(context)
    assert context.trustworthy and not seen.stages and not seen.executions
    for changed in ("source", "input", "binding", "bare_resolution"):
        copy = deepcopy(context)
        if changed == "source":
            copy.grade_fcn += "\n# Different implementation\n"
        elif changed == "input":
            copy.input_identity["digest"] = "4" * 64
        elif changed == "binding":
            copy.evidence["finish"]["binding"]["allowed_variation"] += " Another route."
        else:
            copy.diagnostics[0]["resolutions"] = [{"resolved": True}]
        assert pending_diagnostics(copy)
    entry = next(entry for entry in context.diagnostics if entry["finding"].get("kind") != "observation_review")
    entry["resolutions"] = []
    with pytest.raises(AssertionError, match="assertion"):
        parse_diagnostic_dispositions(context, {"diagnostic_dispositions": [{"diagnostic_id": entry["id"], "resolved": True}]})


def _note_context():
    context = _route_context()
    truthful = context.trials[1]
    truthful["final_state"]["Env"]["requests"]["alice"]["description"] = "Damage: none observed."
    truthful["judge_evidence"] = "The truthful note preserves the completed receipt's meaning."
    _stamp_route_case(context, truthful)
    contradictory = _route_case(context, "contradictory")
    contradictory.update(id="contradictory_note", provenance="near_miss", judge_decision=False,
                         request_satisfied=False, check_results={"finish": False}, target_check_ids=["finish"],
                         judge_evidence="The damage note contradicts the required completed receipt.")
    contradictory["final_state"]["Env"]["requests"]["alice"]["description"] = "Damage: item broken."
    _stamp_route_case(context, contradictory)
    context.trials.append(contradictory)
    return context


def test_note_conflict_shows_asserted_fields_without_treating_historical_waivers_as_authority():
    context = _note_context()
    _evaluate_source(context, ROUTE_OBSERVER)
    assert context.grade_reports["alternative"].success and context.grade_reports["contradictory_note"].success
    packet = render_mismatch_rationales(context)
    assert "completed" in packet and "done" in packet and "blocked" in packet
    assert "Optional caller-authored description" not in packet and "Alice's request" in packet
    assert "contradicts the required completed receipt" in packet
    assert len(context.diagnostics) == 1 and context.diagnostics[0]["trial_id"] == "contradictory_note"


@pytest.mark.asyncio
async def test_note_meaning_disagreement_routes_to_contract_diagnosis_not_a_prose_classifier():
    context = _note_context()
    generator, seen = _generator(context, implementations=[ROUTE_OBSERVER], rounds=[{
        "contract_finding": {"quote": QUERY, "problem": "The frozen comparison omits required factual meaning; reconcile its public authority."},
    }], cases={}, max_repairs=3)
    with pytest.raises(ValueError, match="QueryGen contract review"):
        await generator._generate(context)
    assert len(seen.implementations) == 1 and seen.feedback == [None] and not seen.executions
    assert context.grade_feedback["feedback"][0]["owner"] == "query_gen"


@pytest.mark.parametrize("diagnostics", [None, {}, "invalid", [None], [{"resolved": True}]])
def test_malformed_persisted_diagnostics_fail_closed_without_receipt_exceptions(diagnostics):
    context = _contract_context()
    assert diagnostic_blockers(diagnostics, input_identity=context.input_identity, spec=asdict(context.spec),
                               evidence=context.evidence, grade_fcn=CONTRACT_PRODUCER, audit_trials=[])


@pytest.mark.asyncio
async def test_new_conflict_after_the_single_diagnostic_round_cannot_buy_another_diagnosis():
    context = _route_context()
    contradictory = _route_case(context, "contradictory")
    contradictory.update(provenance="near_miss", judge_decision=False, request_satisfied=False,
                         check_results={"finish": False}, target_check_ids=["finish"],
                         judge_evidence="The stored note contradicts the completed receipt.")
    contradictory["final_state"]["Env"]["requests"]["alice"]["description"] = "Damage: item broken."
    _stamp_route_case(context, contradictory)
    generator, seen = _generator(
        context, implementations=[ROUTE_OBSERVER.replace("table(final_state", "table(initial_state"), ROUTE_OBSERVER],
        rounds=[_implementation_diagnosis, lambda ctx: _disposition_packet(ctx, _challenge("contradictory"))],
        cases={"contradictory": contradictory}, max_repairs=3,
    )
    with pytest.raises(ValueError, match="unresolved ownership"):
        await generator._generate(context)
    assert len(seen.implementations) == len(seen.stages) == 2 and len(seen.executions) == 1
    assert sum(bool(entry.get("diagnostic_round")) for entry in context.diagnostics) == 1
    assert context.audit_budget == MAX_AUDIT_CASES and not context.trustworthy
    assert {entry["trial_id"] for entry in pending_diagnostics(context)} == {"audit_1"}


@pytest.mark.parametrize("diagnosis", [None, {"owner": []}, {"owner": "unresolved"},
                                      {"owner": "implementation", "findings": [{"diagnostic_id": {}}]}])
def test_malformed_ownership_answers_are_format_errors_without_case_credit(diagnosis):
    from src.gen.grade_gen.state import record_ownership_diagnosis
    context = _library_context()
    _evaluate_source(context, LIBRARY_OBSERVER)
    with pytest.raises(AssertionError):
        record_ownership_diagnosis(context, {"diagnosis": diagnosis})
    assert audit_cases_used(context) == 0 and not context.diagnostics[0].get("diagnosis")


def test_retained_valid_execution_without_check_vector_still_blocks_on_collateral_rejection():
    context = _route_context()
    retained = _route_case(context, "retained_recovery")
    retained.update(judge_decision=None, check_results={}, target_check_ids=[])
    retained["final_state"]["Env"]["requests"]["recovery_record"] = {"done": True, "blocked": False}
    _stamp_route_case(context, retained)
    context.retained_trials.append(retained)
    _evaluate_source(context, ROUTE_OBSERVER)
    report = context.grade_reports[retained["id"]]
    assert not report.success and report.collateral["passed"] is False
    assert any(finding["kind"] == "collateral_mismatch" and finding["trial_id"] == retained["id"]
               for finding in context.validation_findings)


@pytest.mark.asyncio
@pytest.mark.parametrize("targets", [[], ["approve"], ["approve", "keep"]])
async def test_normal_audit_contract_finding_preserves_all_affected_check_ids(targets):
    context = _library_context()
    finding = {"quote": "Keep the hydrology work separate.", "problem": "The reviewed scope excludes a supported route.",
               "check_ids": targets}
    generator, seen = _generator(context, implementations=[NARROW_LIBRARY_OBSERVER],
                                 rounds=[{"contract_finding": finding}], cases={})
    with pytest.raises(ValueError, match="QueryGen contract review"):
        await generator._generate(context)
    assert [item.get("check_id") for item in context.grade_feedback["feedback"]] == (targets or [None])
    assert all(item["owner"] == "query_gen" for item in context.grade_feedback["feedback"])
    assert len(seen.implementations) == len(seen.stages) == 1 and not seen.executions
    assert not context.trustworthy and audit_cases_used(context) == 0


@pytest.mark.parametrize("targets", [None, ["unknown"], ["finish", "finish"], [{}]])
def test_normal_audit_contract_finding_rejects_missing_or_invalid_check_ids(targets):
    from src.gen.grade_gen.state import parse_audit_contract_finding
    finding = {**CONTRACT_FINDING, **({"check_ids": targets} if targets is not None else {})}
    with pytest.raises(AssertionError, match="check_ids"):
        parse_audit_contract_finding({"contract_finding": finding}, request=CONTRACT_QUERY, check_ids=["finish"])


@pytest.mark.asyncio
async def test_retained_valid_execution_without_check_vector_can_close_implementation_diagnosis():
    context = _route_context()
    retained = _route_case(context, "retained_recovery")
    retained.update(judge_decision=None, check_results={}, target_check_ids=[])
    retained["final_state"]["Env"]["requests"]["alice"]["description"] = "Supported recovery"
    _stamp_route_case(context, retained)
    context.retained_trials.append(retained)
    wrong = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [{**row, "done": row["done"] and row.get("description") != "Supported recovery"}
            for row in table(final_state, "requests", env="Env").values()]
'''

    def diagnosis(ctx):
        return {"diagnosis": {"owner": "implementation", "findings": [
            {"diagnostic_id": entry["id"], "assertion_id": "completed",
             "source_quote": next(line.strip() for line in implementation_source(ctx.grade_fcn).splitlines()
                                  if "description" in line),
             "evidence_quote": "Alice's request", "explanation": "Optional prose cannot exclude Alice's completed row."}
            for entry in pending_diagnostics(ctx) if entry["finding"].get("kind") != "observation_review"
        ]}}

    recovery = _route_case(context, "audit_recovery")
    recovery["trajectory"][0]["arguments"]["quantity"] = 3
    _stamp_route_case(context, recovery)
    generator, seen = _generator(context, implementations=[wrong, ROUTE_OBSERVER],
                                 rounds=[diagnosis, lambda ctx: _disposition_packet(ctx, _challenge("recovery", expect="pass"))],
                                 cases={"recovery": recovery}, max_repairs=2)
    await generator._generate(context)
    assert context.trustworthy and not pending_diagnostics(context) and len(seen.executions) == 1
    assert retained["check_results"] == {} and retained["judge_decision"] is None
    resolution = next(entry for entry in context.diagnostics if entry["finding"].get("kind") == "check_mismatch")["resolutions"][0]
    assert resolution["check_result"]["expected"] is resolution["check_result"]["actual"] is True


@pytest.mark.asyncio
async def test_same_binding_diagnostics_from_different_inputs_stop_before_models():
    context = _library_context()
    _evaluate_source(context, LIBRARY_OBSERVER)
    context.diagnostics[0]["input_sha256"] = "9" * 64
    generator, seen = _generator(context, implementations=[], rounds=[], cases={})
    with pytest.raises(ValueError, match="different inputs"):
        await generator._generate(context)
    assert not seen.implementations and not seen.stages and not context.trustworthy


@pytest.mark.asyncio
async def test_disappeared_faulty_selector_cannot_authorize_another_semantic_code_repair():
    context = _route_context()
    wrong = ROUTE_OBSERVER.replace("table(final_state", "table(initial_state")
    replacement_fault = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [{**row, "done": False} for row in table(final_state, "requests", env="Env").values()]
'''
    generator, seen = _generator(context, implementations=[wrong, replacement_fault],
                                 rounds=[_implementation_diagnosis], cases={}, max_repairs=3)
    with pytest.raises(ValueError, match="unresolved ownership"):
        await generator._generate(context)
    assert len(seen.implementations) == 2 and len(seen.stages) == 1 and not seen.executions
    assert all(item["owner"] == "unresolved" for item in context.grade_feedback["feedback"])


@pytest.mark.parametrize("mutation", ["missing_resolutions", "bad_expected", "missing_problem"])
def test_malformed_persisted_diagnostic_fields_fail_before_live_repair(mutation):
    context = _library_context()
    _evaluate_source(context, LIBRARY_OBSERVER)
    entry = context.diagnostics[0]
    if mutation == "missing_resolutions":
        del entry["resolutions"]
    elif mutation == "bad_expected":
        entry["finding"]["expected"] = 1
    else:
        del entry["finding"]["problem"]
    assert pending_diagnostics(context)
    with pytest.raises(ValueError, match="Malformed persisted ownership"):
        validate_context(context)


@pytest.mark.asyncio
async def test_saved_diagnostic_disposition_requires_the_named_entry_and_bound_assertion():
    context = _route_context()
    generator, _ = _generator(
        context, implementations=[ROUTE_OBSERVER.replace("table(final_state", "table(initial_state"), ROUTE_OBSERVER],
        rounds=[_implementation_diagnosis, lambda ctx: _disposition_packet(ctx, _challenge("recovery", expect="pass"))],
        cases={"recovery": _route_case(context, "recovery")}, max_repairs=2,
    )
    await generator._generate(context)
    for key in ("diagnostic_id", "assertion_id"):
        changed = deepcopy(context)
        changed.diagnostics[0]["resolutions"][0][key] = "unrelated"
        assert pending_diagnostics(changed)


@pytest.mark.asyncio
async def test_undiagnosed_same_binding_conflict_survives_source_change_and_gets_only_one_round():
    context = _route_context()
    wrong = ROUTE_OBSERVER.replace("table(final_state", "table(initial_state")
    _evaluate_source(context, wrong)
    original = deepcopy(context.diagnostics)
    generator, seen = _generator(
        context, implementations=[wrong + "\n# Revised module\n", ROUTE_OBSERVER],
        rounds=[_implementation_diagnosis, lambda ctx: _disposition_packet(ctx, _challenge("recovery", expect="pass"))],
        cases={"recovery": _route_case(context, "recovery")}, max_repairs=2,
    )
    await generator._generate(context)
    assert context.trustworthy and len(seen.implementations) == len(seen.stages) == 2
    assert len(seen.executions) == 1 and sum(bool(entry.get("diagnostic_round")) for entry in context.diagnostics) == 1
    assert [(entry["id"], entry["evidence"], entry["grade_fcn_sha256"]) for entry in context.diagnostics] == [
        (entry["id"], entry["evidence"], entry["grade_fcn_sha256"]) for entry in original
    ]


@pytest.mark.asyncio
async def test_invalid_diagnostic_contract_ids_do_not_poison_the_format_retry():
    context = _library_context()
    _evaluate_source(context, LIBRARY_OBSERVER)
    original = deepcopy(context.diagnostics)
    finding = {"quote": "Keep the hydrology work separate.",
               "problem": "The preservation set includes the work that must be repaired.", "check_ids": ["keep"]}
    generator, seen = _generator(context, implementations=[], rounds=[
        {"contract_finding": {**finding, "check_ids": ["unknown"]}}, {"contract_finding": finding},
    ], cases={})
    grader = compile_grade_fcn(context.grade_fcn)
    with pytest.raises(AssertionError, match="frozen check ids"):
        await generator._audit_grade(context, grader, sub_id="audit", diagnostic=True)
    assert context.diagnostics == original
    with pytest.raises(ValueError, match="QueryGen contract review"):
        await generator._audit_grade(context, grader, sub_id="audit", diagnostic=True)
    assert context.diagnostics[0]["diagnosis"]["owner"] == "contract"
    assert [item["check_id"] for item in context.grade_feedback["feedback"]] == ["keep"]
    assert audit_cases_used(context) == 0 and not seen.executions


@pytest.mark.asyncio
async def test_exact_decoded_nested_facts_close_live_and_receipt_diagnostics_after_real_audit():
    from src.gen.grade_gen.evidence import qualification_evidence_digest, qualification_problem
    from src.gen.grade_gen.state import record_diagnostic_dispositions, record_ownership_diagnosis
    from src.utils.hashing import sha256_json

    context = _route_context()
    payload = [["a,b", {"path": r"C:\docs\[final]"}]]
    assertion = context.evidence["finish"]["binding"]["assertions"][0]
    assertion["fields"].append("payload")
    assertion["expected"][0]["payload"] = deepcopy(payload)
    context.initial_state["Env"]["requests"]["alice"]["payload"] = deepcopy(payload)
    for trial in context.trials:
        trial["final_state"]["Env"]["requests"]["alice"]["payload"] = deepcopy(payload)
        _stamp_route_case(context, trial)
    current_quote = r'"observed":[{"done":true,"blocked":false,"payload":[["a,b",{"path":"C:\\docs\\[final]"}]]}]'
    original_quote = current_quote.replace('"done":true', '"done":false')
    original_evidence = {}

    def diagnose(ctx):
        packet = _implementation_diagnosis(ctx)
        for item in packet["diagnosis"]["findings"]:
            item["evidence_quote"] = original_quote
        entry = next(entry for entry in pending_diagnostics(ctx) if entry["finding"].get("kind") != "observation_review")
        invalid = deepcopy(packet)
        invalid["diagnosis"]["findings"][0]["evidence_quote"] = current_quote
        with pytest.raises(AssertionError, match=rf"{entry['id']}.*original.*evidence_quote"):
            record_ownership_diagnosis(ctx, invalid)
        original_evidence.update({entry["id"]: entry["evidence"] for entry in pending_diagnostics(ctx)})
        return packet

    def dispose(ctx):
        packet = _disposition_packet(ctx, _challenge("recovery", expect="pass"))
        for item in packet["diagnostic_dispositions"]:
            if item.get("owner") != "supported":
                item["evidence_quote"] = current_quote
        entry = next(entry for entry in pending_diagnostics(ctx) if entry["finding"].get("kind") != "observation_review")
        for field, value in (
            ("evidence_quote", original_quote),
            ("evidence_quote", json.dumps(current_quote)[1:-1]),
            ("evidence_quote", '"assertions":'),
            ("evidence_quote", current_quote.replace('"done":true', '"done": true')),
            ("evidence_quote", {"observed": True}),
            ("source_quote", "table(initial_state"),
        ):
            invalid = deepcopy(packet)
            invalid["diagnostic_dispositions"][0][field] = value
            with pytest.raises(AssertionError, match=rf"{entry['id']}.*current.*{field}"):
                parse_diagnostic_dispositions(ctx, invalid)
        parsed = parse_diagnostic_dispositions(ctx, packet)
        record_diagnostic_dispositions(ctx, [item for item in parsed if item.get("owner") != "supported"])
        assert not ctx.audit_trials and all(not entry["resolutions"] for entry in ctx.diagnostics)
        return packet

    generator, seen = _generator(
        context, implementations=[ROUTE_OBSERVER.replace("table(final_state", "table(initial_state"), ROUTE_OBSERVER],
        rounds=[diagnose, dispose], cases={"recovery": _route_case(context, "recovery")}, max_repairs=2,
    )
    await generator._generate(context)
    assert context.trustworthy and audited(context) and not pending_diagnostics(context)
    assert len(seen.implementations) == len(seen.stages) == 2 and len(seen.executions) == 1
    assert context.audit_budget == MAX_AUDIT_CASES
    assert current_quote in seen.stages[-1]
    for entry in context.diagnostics:
        assert entry["evidence"] == original_evidence[entry["id"]]
        if entry["finding"].get("kind") == "observation_review":
            assert original_quote in json.loads(entry["evidence"])["assertions"]
            assert entry["resolutions"][0]["owner"] == "supported"
        else:
            assert original_quote in entry["evidence"]
            assert entry["resolutions"][0]["evidence_quote"] == current_quote
        assert current_quote in entry["resolutions"][0]["facts"]["assertions"]

    task = {"grade_fcn": context.grade_fcn, "spec": asdict(context.spec), "grade_spec": asdict(context.grade_spec),
            "construction": {"input_identity": deepcopy(context.input_identity), "evidence": deepcopy(context.evidence),
                             "cases": deepcopy(context.trials), "audit_cases": deepcopy(context.audit_trials),
                             "repair_bank": {"diagnostics": deepcopy(context.diagnostics)}}}
    task["construction"]["qualification"] = {
        "status": "qualified", "grade_fcn_sha256": sha256_text(task["grade_fcn"]),
        "contract_sha256": sha256_json(task["spec"]), "grade_spec_sha256": sha256_json(task["grade_spec"]),
        "evidence_sha256": qualification_evidence_digest(task), "input_sha256": context.input_identity["digest"],
    }
    assert qualification_problem(json.loads(json.dumps(task))) is None
    for corruption in ("original", "wrapper", "source", "audit", "malformed"):
        changed = deepcopy(task)
        construction = changed["construction"]
        resolution = construction["repair_bank"]["diagnostics"][0]["resolutions"][0]
        if corruption == "original":
            resolution["evidence_quote"] = original_quote
        elif corruption == "wrapper":
            resolution["evidence_quote"] = json.dumps(current_quote)[1:-1]
        elif corruption == "source":
            resolution["source_quote"] = "table(initial_state"
        elif corruption == "audit":
            construction["audit_cases"] = []
        else:
            resolution["facts"]["assertions"] = {"observed": True}
        construction["qualification"]["evidence_sha256"] = qualification_evidence_digest(changed)
        assert qualification_problem(changed) == "unresolved_grade_diagnostic"


def test_mismatch_values_precede_verbose_field_metadata_with_existing_bounds():
    from src.gen.grade_gen.state import mismatch_packet, GRADE_EVIDENCE_LIMIT, MISMATCH_DIFF_LIMIT

    context = _route_context()
    _evaluate_source(context, ROUTE_OBSERVER.replace("table(final_state", "table(initial_state"))
    assertion = context.evidence["finish"]["binding"]["assertions"][0]
    assertion["fields"] = ["verbose_metadata_" + str(index) for index in range(200)]
    entry = context.diagnostics[0]
    packet = mismatch_packet(context, entry["trial_id"], [entry["finding"]])
    text = packet["assertions"]
    assert '"expected":[{"done":true,"blocked":false}]' in text
    assert '"observed":[{"done":false,"blocked":false}]' in text
    assert len(text.split("...[truncated")[0]) <= GRADE_EVIDENCE_LIMIT
    assert len(packet["opening_sources"].split("...[truncated")[0]) <= MISMATCH_DIFF_LIMIT


TRUTHFUL_RUN_OBSERVER = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    rows = [row for row in table(final_state, "runs", env="Env").values() if row["status"] == "submitted"]
    if check_id == "pair":
        return [{"model_id": row["configuration"]["model_id"], "@record": row["@record"]} for row in rows]
    if assertion_id == "common":
        return [{"seed": row["configuration"]["seed"],
                 "instant": moment(row["configuration"]["instant"]).isoformat(),
                 "metrics": sorted(row["configuration"]["metrics"]), "@record": row["@record"]} for row in rows]
    return [{"model_id": row["configuration"]["model_id"], "seed": row["configuration"]["seed"],
             "@record": row["@record"]} for index, row in enumerate(rows)]
'''
LYING_RUN_OBSERVER = TRUTHFUL_RUN_OBSERVER.replace(
    'return [{"model_id": row["configuration"]["model_id"], "seed":',
    'return [{"model_id": "revision4" if index == 1 else row["configuration"]["model_id"], "seed":',
)


def _run_truth_context():
    from src.gen.grade_gen.evidence import stamp_case
    from src.utils.hashing import sha256_json

    query = "Submit revision3 and revision4 with seed 7, metrics loss and accuracy, at the same required instant."
    checks = [TaskCheck("pair", "subgoal", "Submit both actual model identities", "state", "Duplicate revision3"),
              TaskCheck("settings", "subgoal", "Use the required common settings on both runs", "state", "Wrong seed")]
    spec = TaskSpec("Submit a matched pair", "Compare the two required models", [], checks)
    common = {"seed": 7, "instant": "2026-11-28T00:00:00+00:00", "metrics": ["accuracy", "loss"]}
    sources = [{"kind": "request", "quote": query}]
    permissions = [{"env": "Env", "collection": "runs", "fields": [["status"], ["configuration"]],
                    "create": True, "delete": False, "reason": "Create the requested submitted runs"}]
    bindings = {
        "pair": [{"id": "models", "op": "rows_equal", "scope": "All submitted runs", "fields": ["model_id"],
                  "expected": [{"model_id": "revision3"}, {"model_id": "revision4"}], "sources": sources}],
        "settings": [{"id": "identities", "op": "rows_include", "scope": "Common settings retain real model identity",
                      "fields": ["model_id", "seed"], "expected": [{"model_id": "revision3", "seed": 7}],
                      "extras": "Additional actual runs, including duplicate model identities, are permitted here.", "sources": sources},
                     {"id": "common", "op": "rows_equal", "scope": "Both submitted runs use the common settings",
                      "fields": list(common), "expected": [common, common], "sources": sources}],
    }
    evidence = {key: {"task_description": query, "binding": {
        "assertions": assertions, "mutations": deepcopy(permissions),
        "allowed_variation": "Equivalent ISO instants and unordered metric declarations; actual run identities are not normalized.",
    }} for key, assertions in bindings.items()}
    initial = {"Env": {"runs": {"archived": {"status": "archived", "configuration": {**common, "model_id": "old"}}}}}
    components = {key: sha256_json({"fixture": key}) for key in (
        "opening", "query", "spec", "tool_calls", "history", "opening_time", "tools", "implementations")}
    identity = {"algorithm": "sha256", "version": 2, "component_hashes": components, "digest": sha256_json(components)}
    context = GradeGenContext(id="run-truth", query=query, spec=spec, evidence=evidence, initial_state=initial,
                              input_identity=identity, noop_check_results={"pair": False, "settings": False},
                              review={"accepted": True}, evidence_schema="Metric arrays are unordered; ISO offsets denote equivalent instants.")
    task = Task(query=query, spec=spec, covered=["Env"], construction={"input_identity": identity})

    def case(key, *, duplicate=False, wrong_seed=False, provenance="near_miss", recovery=False):
        final = deepcopy(initial)
        events = []
        for index, model in enumerate(("revision3", "revision3" if duplicate else "revision4")):
            config = {**deepcopy(common), "model_id": model, "seed": 8 if wrong_seed else 7}
            if recovery:
                config.update(instant="2026-11-27T19:00:00-05:00", metrics=["loss", "accuracy"])
            final["Env"]["runs"][f"R{index + 1}"] = {"status": "submitted", "configuration": config}
            events.append({"call_id": index, "name": "Env_submit", "arguments": {"configuration": config, "route": key},
                           "result": {"run_id": f"R{index + 1}", "configuration": config}, "ok": True})
        labels = {"pair": not duplicate, "settings": not wrong_seed}
        value = {"id": key, "provenance": provenance, "trajectory": events, "final_state": final,
                 "judge_decision": all(labels.values()), "request_satisfied": all(labels.values()),
                 "check_results": labels, "target_check_ids": ["pair"] if duplicate else ["settings"] if wrong_seed else ["pair", "settings"],
                 "state_diff": key, "judge_evidence": "Actual identities and settings were independently judged."}
        stamp_case(task, value, replay_verified=True)
        return value

    context.trials = [case("reference", provenance="reference"), case("duplicate", duplicate=True),
                      case("wrong_seed", wrong_seed=True)]
    return context, case


def _run_observation_diagnosis(context, *, owner="implementation"):
    return {"diagnosis": {"owner": owner, "findings": [{
        "trial_id": "duplicate", "check_id": "settings", "assertion_id": "identities", "row": 1,
        "field": "model_id", "record": ["Env", "runs", "R2"], "source_path": ["configuration", "model_id"], "direct_copy": True,
        "source_quote": next(line.strip() for line in implementation_source(context.grade_fcn).splitlines() if "if index == 1" in line),
        "evidence_quote": '"model_id":"revision3"',
        "explanation": "The second claimed run really cites revision3; an unused expected arm is not a derivation.",
    }]}}


def _run_truth_disposition(context, instruction="recovery"):
    return {"challenges": [{"check_id": "settings", "expect": "pass", "instruction": instruction}],
            "diagnostic_dispositions": [{"diagnostic_id": entry["id"], "assertion_id": "identities",
                "source_quote": "row['configuration']['model_id']",
                "evidence_quote": '"model_id":"revision3"',
                "explanation": "Both retained identities are now actual source values; independent settings credit is unchanged."}
                for entry in pending_diagnostics(context)]}


@pytest.mark.asyncio
async def test_same_boolean_observer_lie_uses_bounded_repair_and_native_current_source_closure():
    context, case = _run_truth_context()
    original_labels = {trial["id"]: deepcopy(trial["check_results"]) for trial in context.trials}
    generator, seen = _generator(context, implementations=[LYING_RUN_OBSERVER, TRUTHFUL_RUN_OBSERVER],
                                 rounds=[_run_observation_diagnosis, _run_truth_disposition],
                                 cases={"recovery": case("recovery", provenance="alternative", recovery=True)}, max_repairs=1)
    await generator._generate(context)
    assert context.trustworthy and audited(context) and not pending_diagnostics(context)
    assert len(seen.implementations) == len(seen.stages) == 2 and len(seen.executions) == 1
    assert context.audit_budget == MAX_AUDIT_CASES and audit_cases_used(context) == 1
    assert all(trial["check_results"] == original_labels[trial["id"]] for trial in context.trials)
    assert context.grade_reports["duplicate"].reward == 0.5 and not context.grade_reports["duplicate"].success
    identities = next(row for row in context.grade_reports["duplicate"].subgoals if row["id"] == "settings")
    assert [row["model_id"] for row in identities["evidence"]["identities"]["observed"]] == ["revision3", "revision3"]
    assert context.grade_reports["audit_1"].success  # Permuted declarations and offset-equivalent instant.
    assert not context.grade_reports["wrong_seed"].success
    entry = context.diagnostics[0]
    assert entry["finding"]["expected"] is True and entry["finding"]["source_value"] == "revision3"
    assert entry["finding"]["observed_value"] == "revision4" and not entry.get("diagnostic_round")
    assert entry["resolutions"][0]["observation_result"] == {"observed": ["revision3", "revision3"], "source_values": [["revision3"], ["revision3"]]}
    assert entry["resolutions"][0]["audit_observation_results"]
    assert all(item["owner"] == "grade_gen" for item in seen.feedback[-1]["feedback"])


@pytest.mark.asyncio
@pytest.mark.parametrize("owner,max_repairs,error", [("implementation", 0, "repair budget"), ("unresolved", 3, "unresolved ownership")])
async def test_same_boolean_observation_diagnosis_alone_never_qualifies_or_grants_coverage(owner, max_repairs, error):
    context, _ = _run_truth_context()
    generator, seen = _generator(context, implementations=[LYING_RUN_OBSERVER],
                                 rounds=[lambda ctx: _run_observation_diagnosis(ctx, owner=owner)], cases={}, max_repairs=max_repairs)
    with pytest.raises(ValueError, match=error):
        await generator._generate(context)
    assert not context.trustworthy and pending_diagnostics(context)
    assert len(seen.stages) == len(seen.implementations) == 1 and not seen.executions
    assert audit_cases_used(context) == 0 and not audited(context)
    assert context.audit_budget == MAX_AUDIT_CASES


@pytest.mark.parametrize("mutation", ["fake_record", "fake_path", "fake_quote", "old_source", "equal_value", "wrong_row", "stale_capture"])
def test_normal_audit_observation_findings_authenticate_actual_evidence_atomically(mutation):
    from src.gen.grade_gen.state import record_observation_diagnosis
    context, _ = _run_truth_context()
    _evaluate_source(context, LYING_RUN_OBSERVER)
    payload = _run_observation_diagnosis(context)
    item = payload["diagnosis"]["findings"][0]
    if mutation == "fake_record":
        item["record"][-1] = "absent"
    elif mutation == "fake_path":
        item["source_path"] = ["model_id"]
    elif mutation == "fake_quote":
        item["evidence_quote"] = '"model_id":"made-up"'
    elif mutation == "old_source":
        item["source_quote"] = "old_observer()"
    elif mutation == "equal_value":
        item.update(field="seed", source_path=["configuration", "seed"])
    elif mutation == "wrong_row":
        item["row"] = True
    else:
        context.trials[1]["final_state"]["Env"]["runs"]["R2"]["configuration"]["model_id"] = "tampered"
    with pytest.raises((AssertionError, ValueError)):
        record_observation_diagnosis(context, payload)
    assert not context.diagnostics and not audited(context) and audit_cases_used(context) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("repair", [LYING_RUN_OBSERVER, LYING_RUN_OBSERVER + "\n# Cosmetic source change\n"])
async def test_source_hash_or_matching_boolean_cannot_close_an_unchanged_observer_lie(repair):
    context, case = _run_truth_context()
    generator, seen = _generator(context, implementations=[LYING_RUN_OBSERVER, repair],
                                 rounds=[_run_observation_diagnosis, _run_truth_disposition],
                                 cases={"recovery": case("recovery", provenance="alternative")}, max_repairs=1)
    with pytest.raises((ValueError, AssertionError), match="repair budget|truthfully observed"):
        await generator._generate(context)
    assert not context.trustworthy and pending_diagnostics(context) and not seen.executions


def test_truth_focus_exposes_captured_nested_identity_without_changing_normalized_values():
    from src.gen.grade_gen.state import render_observation_focus
    context, _ = _run_truth_context()
    _evaluate_source(context, LYING_RUN_OBSERVER)
    focus = render_observation_focus(context)
    assert '"trial_id":"duplicate"' in focus and '"assertion_id":"identities"' in focus
    assert '"model_id":"revision4"' in focus and '"record":["Env","runs","R2"]' in focus
    assert '"model_id":"revision3"' in focus and '"configuration"' in focus
    assert context.grade_reports["duplicate"].reward == 0.5 and not context.validation_findings


@pytest.mark.asyncio
async def test_truthful_observer_and_supported_normalization_need_no_observation_diagnosis():
    context, case = _run_truth_context()
    generator, seen = _generator(context, implementations=[TRUTHFUL_RUN_OBSERVER],
                                 rounds=[[{"check_id": "settings", "expect": "pass", "instruction": "recovery"}]],
                                 cases={"recovery": case("recovery", provenance="alternative", recovery=True)}, max_repairs=0)
    await generator._generate(context)
    assert context.trustworthy and not context.diagnostics and len(seen.executions) == 1
    grader = compile_grade_fcn(context.grade_fcn)
    for field, value in (("instant", "2026-11-28T00:00:01Z"), ("metrics", ["loss", "wrong_unit"])):
        wrong = deepcopy(context.trials[0]["final_state"])
        wrong["Env"]["runs"]["R2"]["configuration"][field] = value
        assert not grader.evaluate([], context.initial_state, wrong).success


@pytest.mark.asyncio
async def test_observer_diagnostic_roundtrip_receipt_requires_truth_and_current_native_audit():
    from src.gen.grade_gen.evidence import qualification_evidence_digest, qualification_problem, retain_repair_bank
    from src.gen.query_gen.query import Turn, load_turn
    from src.utils.hashing import sha256_json

    context, case = _run_truth_context()
    generator, _ = _generator(context, implementations=[LYING_RUN_OBSERVER, TRUTHFUL_RUN_OBSERVER],
                              rounds=[_run_observation_diagnosis, _run_truth_disposition],
                              cases={"recovery": case("recovery", provenance="alternative", recovery=True)}, max_repairs=1)
    await generator._generate(context)
    task = Task(query=context.query, spec=context.spec, covered=["Env"], grade_fcn=context.grade_fcn,
                grade_spec=asdict(context.grade_spec), grade_trustworthy=True, construction={
                    "input_identity": deepcopy(context.input_identity), "evidence": deepcopy(context.evidence),
                    "cases": deepcopy(context.trials), "audit_cases": deepcopy(context.audit_trials)})
    retain_repair_bank(task)["diagnostics"] = deepcopy(context.diagnostics)

    def receipt(value):
        value["construction"]["qualification"] = {
            "status": "qualified", "policy_version": BOUND_POLICY_VERSION, "grade_fcn_sha256": sha256_text(value["grade_fcn"]),
            "contract_sha256": sha256_json(value["spec"]), "grade_spec_sha256": sha256_json(value["grade_spec"]),
            "evidence_sha256": qualification_evidence_digest(value), "input_sha256": context.input_identity["digest"],
        }

    restored = load_turn(json.loads(json.dumps(asdict(Turn(tasks=[task], best_task=task))))).best_task
    retain_repair_bank(restored)
    value = asdict(restored)
    receipt(value)
    assert qualification_problem(value) is None
    assert value["construction"]["repair_bank"]["diagnostics"] == context.diagnostics
    assert all(row["id"] != context.diagnostics[0]["id"] for row in value["construction"]["repair_bank"]["cases"])
    for corruption in ("observation", "audit_observation", "audit", "stale_disposition", "unresolved", "old_source"):
        changed = deepcopy(value)
        entry = changed["construction"]["repair_bank"]["diagnostics"][0]
        resolution = entry["resolutions"][0]
        if corruption == "observation":
            resolution["observation_result"]["observed"] = ["revision4"]
        elif corruption == "audit_observation":
            resolution["audit_observation_results"] = {}
        elif corruption == "audit":
            changed["construction"]["audit_cases"][0]["audit_grade_fcn_sha256"] = "old-source"
        elif corruption == "stale_disposition":
            resolution["grade_fcn_sha256"] = "old-source"
        elif corruption == "unresolved":
            entry["diagnosis"] = {"owner": "unresolved", "problem": "Not established by current evidence."}
        else:
            changed["grade_fcn"] = bind_implementation(context, LYING_RUN_OBSERVER)
        receipt(changed)
        assert qualification_problem(changed) == "unresolved_grade_diagnostic"


def test_observer_diagnosis_can_authenticate_a_successful_call_but_not_a_refusal():
    from src.gen.grade_gen.state import record_observation_diagnosis
    context, _ = _run_truth_context()
    for trial in context.trials:
        for event in trial["trajectory"]:
            event["result"] = json.dumps(event["result"])
        _stamp_route_case(context, trial)
    _evaluate_source(context, LYING_RUN_OBSERVER)
    payload = _run_observation_diagnosis(context)
    item = payload["diagnosis"]["findings"][0]
    del item["record"]
    item.update(call_id=1, source_path=["result", "configuration", "model_id"])
    record_observation_diagnosis(context, payload)
    assert context.diagnostics[0]["finding"]["source_value"] == "revision3"
    assert context.diagnostics[0]["finding"]["call_id"] == 1
    sources = json.loads(json.loads(context.diagnostics[0]["evidence"])["opening_sources"])
    assert sources["successful_calls"][1]["result"]["configuration"]["model_id"] == "revision3"
    assert isinstance(context.trials[1]["trajectory"][1]["result"], str)
    context.diagnostics.clear()
    item["call_id"] = 99
    with pytest.raises(AssertionError, match="successful call"):
        record_observation_diagnosis(context, payload)
    assert not context.diagnostics


@pytest.mark.asyncio
async def test_preloaded_current_hash_cannot_replace_a_fresh_observer_truth_audit():
    from src.gen.grade_gen.state import record_observation_diagnosis
    context, case = _run_truth_context()
    _evaluate_source(context, LYING_RUN_OBSERVER)
    record_observation_diagnosis(context, _run_observation_diagnosis(context))
    _evaluate_source(context, TRUTHFUL_RUN_OBSERVER)
    preloaded = case("preloaded", provenance="alternative", recovery=True)
    preloaded["audit_grade_fcn_sha256"] = implementation_digest(context.grade_fcn)
    context.audit_trials.append(preloaded)

    def no_execution(ctx):
        return {**_run_truth_disposition(ctx), "challenges": []}

    generator, seen = _generator(context, implementations=[TRUTHFUL_RUN_OBSERVER], rounds=[no_execution], cases={}, max_repairs=0)
    with pytest.raises(AssertionError, match="new native"):
        await generator._generate(context)
    assert audited(context) and pending_diagnostics(context) and not context.trustworthy
    assert not seen.executions and not context.diagnostics[0]["resolutions"]


@pytest.mark.asyncio
async def test_native_audit_on_unrelated_records_cannot_close_observer_truth():
    from src.gen.grade_gen.evidence import attempt_identity
    context, case = _run_truth_context()
    unrelated = case("unrelated", wrong_seed=True)
    # A valid native negative with no submitted run cannot exercise the diagnosed observation.
    for key in ("R1", "R2"):
        unrelated["final_state"]["Env"]["runs"][key]["status"] = "draft"
    unrelated["check_results"]["pair"] = False
    unrelated["attempt_sha256"] = attempt_identity(unrelated)
    generator, seen = _generator(context, implementations=[LYING_RUN_OBSERVER, TRUTHFUL_RUN_OBSERVER],
                                 rounds=[_run_observation_diagnosis, lambda ctx: _run_truth_disposition(ctx, "unrelated")],
                                 cases={"unrelated": unrelated}, max_repairs=1)
    with pytest.raises(ValueError, match="final-source diagnostic disposition"):
        await generator._generate(context)
    assert len(seen.executions) == 1 and audited(context) and pending_diagnostics(context)
    assert not context.trustworthy and not context.diagnostics[0]["resolutions"]


@pytest.mark.parametrize("field,value", [("assertion_id", None), ("source_path", None), ("record", []), ("row", True)])
def test_malformed_saved_observer_diagnostics_fail_closed_before_generation(field, value):
    from src.gen.grade_gen.state import record_observation_diagnosis
    context, _ = _run_truth_context()
    _evaluate_source(context, LYING_RUN_OBSERVER)
    record_observation_diagnosis(context, _run_observation_diagnosis(context))
    context.diagnostics[0]["finding"][field] = value
    assert pending_diagnostics(context)
    with pytest.raises(ValueError, match="Malformed persisted ownership"):
        validate_context(context)


@pytest.mark.asyncio
async def test_reviewed_identity_omission_preserves_truthful_common_setting_partial_credit():
    from src.gen.grade_gen.state import record_observation_diagnosis
    context, case = _run_truth_context()
    _evaluate_source(context, LYING_RUN_OBSERVER)
    record_observation_diagnosis(context, _run_observation_diagnosis(context))
    context.evidence["settings"]["binding"]["assertions"].pop(0)
    from src.utils.hashing import sha256_json
    context.input_identity["component_hashes"]["evidence"] = sha256_json(context.evidence)
    context.input_identity["digest"] = sha256_json(context.input_identity["component_hashes"])
    for trial in context.trials:
        _stamp_route_case(context, trial)
    def dispose(ctx):
        packet = _run_truth_disposition(ctx)
        for item in packet["diagnostic_dispositions"]:
            item["assertion_id"] = "common"
        return packet

    generator, seen = _generator(context, implementations=[TRUTHFUL_RUN_OBSERVER], rounds=[dispose],
                                 cases={"recovery": case("recovery", provenance="alternative", recovery=True)}, max_repairs=0)
    await generator._generate(context)
    assert context.trustworthy and not pending_diagnostics(context) and len(seen.executions) == 1
    assert context.grade_reports["duplicate"].reward == 0.5
    assert context.diagnostics[0]["resolutions"][0]["observation_result"]["omitted"] is True


@pytest.mark.asyncio
async def test_repeated_factual_diagnosis_after_cosmetic_repair_cannot_buy_unbounded_audit_calls():
    context, _ = _run_truth_context()
    generator, seen = _generator(context, implementations=[LYING_RUN_OBSERVER, LYING_RUN_OBSERVER + "\nobserver_revision = 1\n"],
                                 rounds=[_run_observation_diagnosis, _run_observation_diagnosis], cases={}, max_repairs=1)
    with pytest.raises(ValueError, match="repair budget"):
        await generator._generate(context)
    assert len(seen.stages) == len(seen.implementations) == 2 and not seen.executions
    assert len(context.diagnostics) == 2 and len({entry["grade_fcn_sha256"] for entry in context.diagnostics}) == 2
    assert pending_diagnostics(context) and not context.trustworthy


@pytest.mark.asyncio
async def test_successful_call_fact_closes_only_with_truthful_retained_and_new_native_observation():
    context, case = _run_truth_context()
    recovery = case("recovery", provenance="alternative", recovery=True)
    recovery["trajectory"].insert(0, {"call_id": 0, "name": "Env_read", "arguments": {}, "result": {"ready": True}, "ok": True})
    for trial in [*context.trials, recovery]:
        for index, event in enumerate(trial["trajectory"]):
            event["call_id"] = index
            event["result"] = json.dumps(event["result"])
        _stamp_route_case(context, trial)
    reordered = TRUTHFUL_RUN_OBSERVER.replace('    if check_id == "pair":', '    rows.reverse()\n    if check_id == "pair":')

    def diagnosis(ctx):
        payload = _run_observation_diagnosis(ctx)
        item = payload["diagnosis"]["findings"][0]
        del item["record"]
        item.update(call_id=1, source_path=["result", "configuration", "model_id"])
        return payload

    generator, seen = _generator(context, implementations=[LYING_RUN_OBSERVER, reordered],
                                 rounds=[diagnosis, _run_truth_disposition], cases={"recovery": recovery}, max_repairs=1)
    await generator._generate(context)
    assert context.trustworthy and not pending_diagnostics(context) and len(seen.executions) == 1
    assert context.diagnostics[0]["finding"]["call_id"] == 1


def test_focused_provenance_caps_large_records_without_hiding_the_second_claim():
    from src.gen.grade_gen.evidence import attempt_identity
    from src.gen.grade_gen.state import GRADE_EVIDENCE_LIMIT, MISMATCH_DIFF_LIMIT, render_observation_focus, record_observation_diagnosis
    context, _ = _run_truth_context()
    trial = context.trials[1]
    trial["final_state"]["Env"]["runs"]["R1"]["configuration"]["metadata"] = "public metadata " * 300
    trial["attempt_sha256"] = attempt_identity(trial)
    _evaluate_source(context, LYING_RUN_OBSERVER)
    packet = render_observation_focus(context)
    assertion_text, captured = packet.split("\nCaptured claimed records / successful calls (exact text):\n")
    assert len(assertion_text.removeprefix("Compared observation (exact text):\n")) <= GRADE_EVIDENCE_LIMIT
    assert len(captured) <= MISMATCH_DIFF_LIMIT
    assert "[truncated" in captured and "2 total; 0 omitted" in captured
    second = json.loads(captured.splitlines()[-1])
    assert second["record"] == ["Env", "runs", "R2"]
    assert second["facts"]["configuration"]["model_id"] == "revision3"
    assert "successful_calls" not in captured
    record_observation_diagnosis(context, _run_observation_diagnosis(context))
    entry = context.diagnostics[0]
    facts = json.loads(entry["evidence"])
    assert "[truncated" not in facts["assertions"] and "[truncated" not in facts["opening_sources"]
    assert json.loads(facts["opening_sources"])["final_records"][0]["facts"]["configuration"]["metadata"] == "public metadata " * 300
    assert not {"kind", "assertion_id", "row", "field", "source_path", "record", "call_id"} & entry.keys()
    assert set(entry["diagnosis"]) == {"assertion_id", "source_quote", "evidence_quote", "explanation", "owner", "problem"}


@pytest.mark.asyncio
async def test_observer_truth_audit_accepts_actual_replacement_run_identities():
    context, case = _run_truth_context()
    recovery = case("replacement", provenance="alternative", recovery=True)
    runs = recovery["final_state"]["Env"]["runs"]
    for index in (1, 2):
        runs[f"new{index}"] = runs.pop(f"R{index}")
        recovery["trajectory"][index - 1]["result"]["run_id"] = f"new{index}"
    _stamp_route_case(context, recovery)
    generator, seen = _generator(context, implementations=[LYING_RUN_OBSERVER, TRUTHFUL_RUN_OBSERVER],
                                 rounds=[_run_observation_diagnosis, _run_truth_disposition],
                                 cases={"recovery": recovery}, max_repairs=1)
    await generator._generate(context)
    assert context.trustworthy and not pending_diagnostics(context) and len(seen.executions) == 1
    assert context.grade_reports["audit_1"].success


def test_focused_provenance_reports_omitted_middle_claims_under_shared_cap():
    from src.gen.grade_gen.evidence import attempt_identity
    from src.gen.grade_gen.state import GRADE_EVIDENCE_LIMIT, MISMATCH_DIFF_LIMIT, render_observation_focus
    context, _ = _run_truth_context()
    trial = context.trials[1]
    runs = trial["final_state"]["Env"]["runs"]
    for index in range(3, 43):
        runs[f"R{index}"] = deepcopy(runs["R2"])
    trial["attempt_sha256"] = attempt_identity(trial)
    # The focused observation stays a real passing partial-credit check for all 42 native rows.
    context.evidence["settings"]["binding"]["assertions"][1]["expected"] *= 21
    _evaluate_source(context, LYING_RUN_OBSERVER)
    packet = render_observation_focus(context)
    observation, captured = packet.split("\nCaptured claimed records / successful calls (exact text):\n")
    assert len(observation.removeprefix("Compared observation (exact text):\n")) <= GRADE_EVIDENCE_LIMIT
    assert len(captured) <= MISMATCH_DIFF_LIMIT
    assert '"record":["Env","runs","R1"]' in captured
    assert '"record":["Env","runs","R42"]' in captured
    assert "42 total; 34 omitted" in captured and "[truncated" in observation


@pytest.mark.asyncio
@pytest.mark.parametrize("cosmetic_only", [False, True])
async def test_documented_instant_normalization_closes_a_real_fabrication_without_raw_equality(cosmetic_only):
    from src.gen.grade_gen.state import diagnostic_blockers
    context, case = _run_truth_context()
    wrong = TRUTHFUL_RUN_OBSERVER.replace('moment(row["configuration"]["instant"]).isoformat()', '"2026-11-28T00:00:00+00:00"')
    trial = context.trials[2]  # Wrong seed already makes the settings check negative.
    for key in ("R1", "R2"):
        trial["final_state"]["Env"]["runs"][key]["configuration"]["instant"] = "2026-11-28T20:00:00-05:00"
    _stamp_route_case(context, trial)

    def diagnose(ctx):
        return {"diagnosis": {"owner": "implementation", "findings": [{
            "trial_id": "wrong_seed", "check_id": "settings", "assertion_id": "common", "row": 1,
            "field": "instant", "record": ["Env", "runs", "R2"], "source_path": ["configuration", "instant"],
            "direct_copy": False,
            "source_quote": next(line.strip() for line in implementation_source(ctx.grade_fcn).splitlines() if "'instant': '2026" in line),
            "evidence_quote": '"instant":"2026-11-28T20:00:00-05:00"',
            "explanation": "The literal is a different instant. Public ISO semantics require normalization of the actual captured instant, not raw spelling equality.",
        }]}}

    def dispose(ctx):
        return {"challenges": [{"check_id": "settings", "expect": "pass", "instruction": "recovery"}],
                "diagnostic_dispositions": [{"diagnostic_id": entry["id"], "assertion_id": "common",
                    "source_quote": (next(line.strip() for line in implementation_source(ctx.grade_fcn).splitlines() if "'instant': '2026" in line)
                                     if cosmetic_only else "moment(row['configuration']['instant']).isoformat()"),
                    "evidence_quote": '"instant":"2026-11-28T20:00:00-05:00"',
                    "explanation": "The public ISO instant is preserved by the current moment conversion; offset spelling is not verbatim authority."}
                    for entry in pending_diagnostics(ctx)]}

    repaired = wrong + "\nobserver_revision = 1\n" if cosmetic_only else TRUTHFUL_RUN_OBSERVER
    generator, seen = _generator(context, implementations=[wrong, repaired], rounds=[diagnose, dispose],
                                 cases={"recovery": case("recovery", provenance="alternative", recovery=True)}, max_repairs=1)
    if cosmetic_only:
        with pytest.raises(AssertionError, match="truthfully observed"):
            await generator._generate(context)
        assert not context.trustworthy and not seen.executions
        return
    await generator._generate(context)
    assert context.trustworthy and len(seen.executions) == 1 and not pending_diagnostics(context)
    result = context.diagnostics[0]["resolutions"][0]["observation_result"]
    assert result["observed"] == ["2026-11-29T01:00:00+00:00"] * 2
    assert result["source_values"] == [["2026-11-28T20:00:00-05:00"]] * 2
    saved = json.loads(json.dumps(context.diagnostics))
    gate = dict(input_identity=context.input_identity, spec=asdict(context.spec), evidence=context.evidence,
                grade_fcn=context.grade_fcn, audit_trials=context.audit_trials)
    assert not diagnostic_blockers(saved, **gate)
    saved[0]["resolutions"][0]["observation_result"]["observed"] = ["2026-11-28T00:00:00+00:00"] * 2
    assert diagnostic_blockers(saved, **gate)


def test_stateful_claim_selector_cannot_escape_reward_reproducibility_checks():
    context = _collateral_context()
    source = '''seen = set()
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [{"done": row["done"]} for key, row in table(final_state, "requests", env="Env").items()
            if key in ("a", "b", "c")]

def claim_records(check_id, trajectory, initial_state, final_state):
    key = repr((check_id, trajectory, final_state))
    if key in seen:
        return []
    seen.add(key)
    return [row["@record"] for key, row in table(final_state, "requests", env="Env").items()
            if key in ("a", "b", "c")]
'''
    _evaluate_source(context, source)
    assert context.grade_reports["reference"].success
    assert context.grade_reports["reference"].subgoals[0]["evidence"]["done"]["records"] == [None]
    assert any(item["kind"] == "reproducibility_mismatch" and item["probe"] == "repeated input"
               for item in context.validation_findings)


def test_independent_mutation_claims_are_not_reported_as_authenticated_fact_sources():
    from src.gen.grade_gen.state import render_observation_focus

    context = _collateral_context()
    source = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [{"done": row["done"]} for key, row in table(final_state, "requests", env="Env").items()
            if key in ("a", "b", "c")]

def claim_records(check_id, trajectory, initial_state, final_state):
    return [row["@record"] for key, row in table(final_state, "requests", env="Env").items()
            if key in ("a", "b", "c")]
'''
    _evaluate_source(context, source)
    report = context.grade_reports["reference"]
    assert not report.error and report.success
    assert report.subgoals[0]["evidence"]["done"]["records"] == [None]
    focus = render_observation_focus(context)
    assert "successful_calls:" in focus and '"record":["Env","requests"' not in focus


QUOTE_OBSERVER = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [{**row, "version": 1} for row in table(final_state, "wire_records", env="Env").values()
            if row["is_current"]]
'''
QUOTE_TRUTH = QUOTE_OBSERVER.replace('{**row, "version": 1}', 'dict(row)')


def _quote_review_context(*, accepted=True):
    """F22/B0058's captured v2→v1 shape, not a rerun or adjudication of resend legality."""
    context = _context(include_negative=False)
    context.query = "Publish quote Q1 with its actual version and preserve required history."
    context.evidence = {"finish": {"task_description": context.query, "binding": {
        "assertions": [{"id": "live_quote", "op": "rows_equal", "scope": "Q1's live quote",
                        "fields": ["business_id", "version", "status"],
                        "expected": [{"business_id": "Q1", "version": 1, "status": "ISSUED"}],
                        "sources": [{"kind": "request", "quote": context.query}]}],
        "mutations": [{"env": "Env", "collection": "wire_records", "fields": [["is_current"], ["status"]],
                       "create": True, "delete": False, "reason": "Publish the requested quote"}],
        "allowed_variation": "Historical versions remain stored; actual versions are not aliases.",
    }}}
    row = {"business_id": "Q1", "version": 1, "status": "ISSUED", "is_current": True}
    context.initial_state = {"Env": {"wire_records": {"quote|Q1|1": {**row, "is_current": False}}}}
    reference = _case("reference", passed=True, provenance="reference")
    reference["final_state"] = {"Env": {"wire_records": {"quote|Q1|1": row}}}
    captured = _case("captured_v2", passed=accepted, provenance="alternative" if accepted else "near_miss")
    captured["final_state"] = {"Env": {"wire_records": {
        "quote|Q1|1": {**row, "is_current": False},
        "quote|Q1|2": {**row, "version": 2, "status": "ISSUED" if accepted else "DRAFT"},
    }}}
    negative = _case("near_miss_finish", passed=False)
    negative["final_state"] = {"Env": {"wire_records": {"quote|Q1|1": {**row, "status": "DRAFT"}}}}
    context.trials = [reference, captured, negative]
    return context


def _review_packet(context, owner="supported"):
    from src.gen.grade_gen.state import current_diagnostic_facts
    items = []
    for entry in pending_diagnostics(context):
        item = {"diagnostic_id": entry["id"], "owner": owner}
        if owner == "contract":
            item["contract_finding"] = {"quote": context.query, "check_ids": [entry["check_id"]],
                "problem": "The pinned version excludes the captured current version; review current/history scope separately."}
        elif owner == "unresolved":
            item["problem"] = "No public authority establishes whether the observed projection is legitimate."
        else:
            item.update(assertion_id=entry["finding"]["assertion_id"],
                source_quote=implementation_source(context.grade_fcn).strip(),
                evidence_quote=current_diagnostic_facts(context, entry)["opening_sources"],
                explanation="The cited implementation applies the documented cap to the actual amount."
                            if owner == "supported" else "The live v2 is falsely reported as v1; labels cannot authorize it.")
            if owner == "supported":
                item["public_quote"] = context.evidence_schema
            else:
                item["direct_copy"] = True
        items.append(item)
    return {"diagnostic_dispositions": items}


@pytest.mark.asyncio
@pytest.mark.parametrize("owner", ["unresolved", "contract", "implementation", "missing"])
async def test_selected_real_version_discrepancy_cannot_disappear_behind_matching_labels(owner):
    context = _quote_review_context()
    packet = (lambda ctx: {"challenges": []}) if owner == "missing" else lambda ctx: _review_packet(ctx, owner)
    generator, seen = _generator(context, implementations=[QUOTE_OBSERVER], rounds=[packet], cases={}, max_repairs=0)
    error = {"unresolved": "unresolved ownership", "contract": "QueryGen contract review",
             "implementation": "repair budget", "missing": "every retained original discrepancy"}[owner]
    with pytest.raises((AssertionError, ValueError), match=error):
        await generator._generate(context)
    assert context.grade_reports["captured_v2"].success
    assert not context.trustworthy and pending_diagnostics(context) and not seen.executions
    assert len(seen.stages) == 1 and context.audit_budget == MAX_AUDIT_CASES
    entry = context.diagnostics[0]
    assert entry["finding"]["record"] == ["Env", "wire_records", "quote|Q1|2"]
    assert entry["finding"]["source_value"] == 2 and entry["finding"]["observed_value"] == 1
    assert '"is_current":false' in entry["evidence"] or '\\"is_current\\":false' in entry["evidence"]
    assert entry["finding"]["kind"] == ("observer_source_mismatch" if owner == "implementation" else "observation_review")


@pytest.mark.asyncio
async def test_promoted_version_defect_keeps_strong_repair_and_fresh_audit_closure():
    context = _quote_review_context(accepted=False)
    original = deepcopy(context.trials)
    fresh = deepcopy(context.trials[0])
    fresh.update(id="fresh", provenance="alternative")
    fresh["trajectory"][0]["arguments"]["case"] = "fresh"

    def close(ctx):
        return {"challenges": [_challenge("fresh", expect="pass")], "diagnostic_dispositions": [{
            "diagnostic_id": entry["id"], "assertion_id": "live_quote",
            "source_quote": implementation_source(ctx.grade_fcn).strip(), "evidence_quote": '"version":2',
            "explanation": "The retained draft now reports its actual v2, without changing its failed status."}
            for entry in pending_diagnostics(ctx)]}

    generator, seen = _generator(context, implementations=[QUOTE_OBSERVER, QUOTE_TRUTH],
        rounds=[lambda ctx: _review_packet(ctx, "implementation"), close], cases={"fresh": fresh}, max_repairs=1)
    await generator._generate(context)
    assert context.trustworthy and not pending_diagnostics(context)
    assert [(case["check_results"], case["final_state"]) for case in context.trials] == [
        (case["check_results"], case["final_state"]) for case in original]
    assert len(seen.stages) == len(seen.implementations) == 2 and len(seen.executions) == 1
    result = context.diagnostics[0]["resolutions"][0]
    assert result["observation_result"]["observed"] == [2] and result["audit_observation_results"]
    assert context.grade_reports["captured_v2"].success is False


def _capped_review_context():
    context = _bound_probe_context()
    context.evidence_schema = "Assessment amount is min(100, stored amount); status remains the actual status."
    context.evidence["approve"]["binding"]["assertions"][0]["expected"][0]["amount"] = 100
    source = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [{**row, "amount": min(100, row["amount"])}
            for key, row in table(final_state, "decisions", env="Env").items() if key == "D1"]
'''
    return context, source


@pytest.mark.asyncio
async def test_supported_derivation_closes_unchanged_source_in_existing_audit_packet():
    context, source = _capped_review_context()
    fresh = deepcopy(context.trials[0])
    fresh.update(id="fresh", provenance="alternative")
    fresh["trajectory"][0]["arguments"]["route"] = "fresh"

    def packet(ctx):
        return {**_review_packet(ctx), "challenges": [{"check_id": "approve", "expect": "pass", "instruction": "fresh"}]}

    generator, seen = _generator(context, implementations=[source], rounds=[packet], cases={"fresh": fresh}, max_repairs=0)
    await generator._generate(context)
    assert context.trustworthy and not pending_diagnostics(context)
    assert len(seen.stages) == len(seen.executions) == len(context.diagnostics) == 1
    assert context.diagnostics[0]["finding"]["kind"] == "observation_review"
    assert context.diagnostics[0]["resolutions"][0]["grade_fcn_sha256"] == implementation_digest(context.grade_fcn)
    assert context.diagnostic_coverage["observation_reviews_selected"] == 1


@pytest.mark.parametrize("corruption", ["missing", "duplicate", "foreign", "source", "fact", "public", "capture"])
def test_selected_disposition_payload_is_atomic_and_authenticates_each_evidence_domain(corruption):
    from src.gen.grade_gen.state import record_diagnostic_dispositions
    context, source = _capped_review_context()
    _evaluate_source(context, source)
    packet = _review_packet(context)
    item = packet["diagnostic_dispositions"][0]
    before = deepcopy(context.diagnostics)
    if corruption == "missing":
        packet["diagnostic_dispositions"] = []
    elif corruption == "duplicate":
        packet["diagnostic_dispositions"].append(deepcopy(item))
    elif corruption == "foreign":
        packet["diagnostic_dispositions"].append({**item, "diagnostic_id": "foreign"})
    elif corruption == "capture":
        for trial in context.trials:
            trial["final_state"]["Env"]["decisions"]["D1"]["amount"] = 251
    else:
        item[{"source": "source_quote", "fact": "evidence_quote", "public": "public_quote"}[corruption]] = "invented citation"
    with pytest.raises(AssertionError):
        record_diagnostic_dispositions(context, parse_diagnostic_dispositions(context, packet))
    assert context.diagnostics == before and not audited(context)


@pytest.mark.parametrize("stale", [None, "source", "binding", "input", "missing", "fact", "public"])
def test_supported_review_roundtrip_and_export_share_live_staleness_rules(stale):
    from src.data.process_data import _task_and_attempts
    from src.gen.grade_gen.evidence import qualification_evidence_digest, qualification_problem, retain_repair_bank
    from src.gen.grade_gen.state import record_diagnostic_dispositions
    from src.gen.query_gen.query import Turn, load_turn
    from src.utils.hashing import sha256_json
    context, source = _capped_review_context()
    _evaluate_source(context, source)
    record_diagnostic_dispositions(context, parse_diagnostic_dispositions(context, _review_packet(context)))
    task = Task(query=context.query, spec=context.spec, validity_status="valid", grade_trustworthy=True,
        grade_fcn=context.grade_fcn, grade_spec=asdict(context.grade_spec),
        reference=Attempt(trajectory=context.trials[0]["trajectory"], final_state=context.trials[0]["final_state"],
                          judge=Judge(decision=True, request_satisfied=True, check_results={"approve": True})),
        construction={"input_identity": context.input_identity,
                          "evidence": context.evidence, "cases": context.trials})
    retain_repair_bank(task)["diagnostics"] = deepcopy(context.diagnostics)
    restored = load_turn(json.loads(json.dumps(asdict(Turn(best_task=task, tasks=[task]))))).best_task
    value = asdict(restored)
    construction = value["construction"]
    entry = construction["repair_bank"]["diagnostics"][0]
    if stale == "source":
        value["grade_fcn"] += "\n# source changed\n"
    elif stale == "binding":
        construction["evidence"]["approve"]["binding"]["allowed_variation"] = "Reviewed new route"
    elif stale == "input":
        construction["input_identity"]["digest"] = "9" * 64
    elif stale == "missing":
        entry["resolutions"] = []
    elif stale == "fact":
        entry["resolutions"][0]["observation_result"]["source_value"] = 999
    elif stale == "public":
        entry["resolutions"][0]["public_quote"] = "uncited authority"
    construction["qualification"] = {"status": "qualified", "policy_version": BOUND_POLICY_VERSION,
        "input_sha256": construction["input_identity"]["digest"], "grade_fcn_sha256": sha256_text(value["grade_fcn"]),
        "contract_sha256": sha256_json(value["spec"]), "grade_spec_sha256": sha256_json(value["grade_spec"]),
        "evidence_sha256": qualification_evidence_digest(value)}
    assert bool(diagnostic_blockers(construction["repair_bank"]["diagnostics"],
        input_identity=construction["input_identity"], spec=value["spec"], evidence=construction["evidence"],
        grade_fcn=value["grade_fcn"], audit_trials=[])) is bool(stale)
    assert qualification_problem(value) == ("unresolved_grade_diagnostic" if stale else None)
    rejected = []
    assert (_task_and_attempts({"best_task": value}, require_trust=True, reject=rejected.append) is None) is bool(stale)
    assert rejected == (["unresolved_grade_diagnostic"] if stale else [])


def test_candidate_selection_is_bounded_and_deduplicated_without_synthetic_label_credit():
    context = _quote_review_context()
    for index in range(8):
        case = deepcopy(context.trials[1])
        case["id"] = f"captured_{index}"
        case["final_state"]["Env"]["wire_records"]["quote|Q1|2"]["version"] = index + 2
        context.trials.append(case)
    _evaluate_source(context, QUOTE_OBSERVER)
    assert len(context.diagnostics) == MAX_AUDIT_CASES
    assert context.diagnostic_coverage["observation_reviews_unselected"] > 0
    original = deepcopy(context.diagnostics)
    evaluate_trials(context, compile_grade_fcn(context.grade_fcn))
    assert context.diagnostics == original and audit_cases_used(context) == 0


def test_same_request_rebinding_retains_candidate_and_requires_current_evidenced_disposition():
    from src.gen.grade_gen.state import record_diagnostic_dispositions
    context, source = _capped_review_context()
    _evaluate_source(context, source)
    record_diagnostic_dispositions(context, parse_diagnostic_dispositions(context, _review_packet(context)))
    original = deepcopy(context.diagnostics[0])
    context.input_identity["digest"] = "7" * 64
    context.evidence["approve"]["binding"]["allowed_variation"] = "The documented cap allows the existing recovery route."
    _evaluate_source(context, source)
    assert len(context.diagnostics) == 1 and pending_diagnostics(context)
    assert context.diagnostics[0] == original
    record_diagnostic_dispositions(context, parse_diagnostic_dispositions(context, _review_packet(context)))
    assert not pending_diagnostics(context)
    assert context.diagnostics[0]["evidence"] == original["evidence"]
    assert context.diagnostics[0]["input_sha256"] == original["input_sha256"]
    assert len(context.diagnostics[0]["resolutions"]) == 2


@pytest.mark.asyncio
async def test_malformed_challenge_cannot_partially_close_supported_dispositions():
    context, source = _capped_review_context()
    original = []

    def malformed(ctx):
        original.extend(deepcopy(ctx.diagnostics))
        return {**_review_packet(ctx), "challenges": [{"check_id": "approve", "expect": "pass"}]}

    generator, seen = _generator(context, implementations=[source], rounds=[malformed], cases={}, max_repairs=0)
    with pytest.raises(AssertionError):
        await generator._generate(context)
    assert context.diagnostics == original and pending_diagnostics(context)
    assert not seen.executions and not context.trustworthy


def test_supported_review_resolves_payload_only_record_claims_without_changing_identity_rules():
    from src.gen.grade_gen.state import record_diagnostic_dispositions
    context, source = _capped_review_context()
    source = source.replace('table(final_state, "decisions", env="Env")', 'table(final_state["Env"], "decisions")')
    _evaluate_source(context, source)
    assert len(context.diagnostics) == 1
    assert context.diagnostics[0]["finding"]["record"] == ["Env", "decisions", "D1"]
    record_diagnostic_dispositions(context, parse_diagnostic_dispositions(context, _review_packet(context)))
    assert not pending_diagnostics(context)


def test_supported_derivation_can_cite_an_authentic_public_opening_rule():
    from src.gen.grade_gen.state import record_diagnostic_dispositions
    context, source = _capped_review_context()
    rule, context.evidence_schema = context.evidence_schema, ""
    context.initial_state["Env"]["assessment_rule"] = rule
    for trial in context.trials:
        trial["final_state"]["Env"]["assessment_rule"] = rule
    _evaluate_source(context, source)
    packet = _review_packet(context)
    for item in packet["diagnostic_dispositions"]:
        item["public_quote"] = rule
    record_diagnostic_dispositions(context, parse_diagnostic_dispositions(context, packet))
    assert not pending_diagnostics(context)
    assert context.diagnostics[0]["resolutions"][0]["public_rule"] == {"kind": "initial", "quote": rule}


@pytest.mark.asyncio
@pytest.mark.parametrize("derived", [False, True])
async def test_boolean_source_differences_require_factual_or_supported_disposition(derived):
    context = _bound_probe_context()
    assertion = context.evidence["approve"]["binding"]["assertions"][0]
    assertion["fields"].append("approved")
    assertion["expected"][0]["approved"] = True
    for trial in context.trials:
        trial["final_state"]["Env"]["decisions"]["D1"]["approved"] = False if derived else trial["request_satisfied"]
    context.evidence_schema = (
        "Assessment approved means status equals approved; stored approved is a separate intake flag."
        if derived else "Reported approved must be the actual stored approved flag."
    )
    expression = 'row["status"] == "approved"' if derived else 'True'
    source = f'''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [{{**row, "approved": {expression}}}
            for key, row in table(final_state, "decisions", env="Env").items() if key == "D1"]
'''
    fresh = deepcopy(context.trials[0])
    fresh.update(id="fresh", provenance="alternative")
    fresh["trajectory"][0]["arguments"]["route"] = "fresh"

    def disposition(ctx):
        assert len(ctx.diagnostics) == 1
        entry = ctx.diagnostics[0]
        assert entry["finding"]["kind"] == "observation_review"
        assert entry["finding"]["field"] == "approved"
        assert entry["finding"]["source_value"] is False and entry["finding"]["observed_value"] is True
        packet = _review_packet(ctx, "supported" if derived else "implementation")
        packet["diagnostic_dispositions"][0]["explanation"] = (
            "The public assessment rule derives the flag from the actual status, not the separate intake flag."
            if derived else "The observer substitutes literal True for the actual stored False flag."
        )
        if derived:
            packet["challenges"] = [{"check_id": "approve", "expect": "pass", "instruction": "fresh"}]
        return packet

    generator, seen = _generator(context, implementations=[source], rounds=[disposition], cases={"fresh": fresh}, max_repairs=0)
    if derived:
        await generator._generate(context)
        assert context.trustworthy and not pending_diagnostics(context) and len(seen.executions) == 1
        assert context.diagnostics[0]["finding"]["kind"] == "observation_review"
    else:
        with pytest.raises(ValueError, match="repair budget"):
            await generator._generate(context)
        assert not context.trustworthy and pending_diagnostics(context) and not seen.executions
        assert context.diagnostics[0]["finding"]["kind"] == "observer_source_mismatch"
    assert len(seen.stages) == 1 and context.audit_budget == MAX_AUDIT_CASES


@pytest.mark.asyncio
async def test_legacy_disposition_owner_cannot_divert_selected_review_dispatch():
    context = _route_context()

    def dispose(ctx):
        packet = _disposition_packet(ctx, _challenge("recovery", expect="pass"))
        for item in packet["diagnostic_dispositions"]:
            if "owner" not in item:
                item["owner"] = "implementation"
        return packet

    generator, seen = _generator(context,
        implementations=[ROUTE_OBSERVER.replace("table(final_state", "table(initial_state"), ROUTE_OBSERVER],
        rounds=[_implementation_diagnosis, dispose], cases={"recovery": _route_case(context, "recovery")}, max_repairs=2)
    await generator._generate(context)
    assert context.trustworthy and not pending_diagnostics(context) and len(seen.executions) == 1
    assert any(entry["finding"]["kind"] == "observation_review" for entry in context.diagnostics)
    assert any(entry["finding"]["kind"] != "observation_review" for entry in context.diagnostics)
    assert all(entry["resolutions"] for entry in context.diagnostics)


@pytest.mark.asyncio
async def test_global_contract_finding_preserves_unresolved_candidates_without_forced_check_ownership():
    context = _quote_review_context()
    finding = {"quote": context.query, "check_ids": [],
               "problem": "The required history obligation has no assertion; the live-only comparison does not cover it."}
    generator, seen = _generator(context, implementations=[QUOTE_OBSERVER],
                                 rounds=[{"contract_finding": finding}], cases={}, max_repairs=0)
    with pytest.raises(ValueError, match="QueryGen contract review"):
        await generator._generate(context)
    assert not context.trustworthy and pending_diagnostics(context) and not seen.executions
    assert len(seen.stages) == 1 and all(not entry["resolutions"] for entry in context.diagnostics)
    assert all(not entry.get("diagnosis") for entry in context.diagnostics)
    assert context.grade_feedback["feedback"][0]["owner"] == "query_gen"
    assert context.grade_feedback["feedback"][0]["check_ids"] == []


def test_same_utc_instant_does_not_trigger_observation_review_while_real_drift_still_triggers():
    """Z vs +00:00 and offset-equivalent UTC instants are identical; real 1-second drift still flags."""
    context = _bound_probe_context()
    assertion = context.evidence["approve"]["binding"]["assertions"][0]
    assertion["fields"].append("decided_at")
    assertion["expected"][0]["decided_at"] = "2026-07-21T21:00:00+00:00"
    context.trials[0]["final_state"]["Env"]["decisions"]["D1"]["decided_at"] = "2026-07-21T17:00:00-04:00"
    context.trials[1]["final_state"]["Env"]["decisions"]["D1"]["decided_at"] = "2026-07-21T21:00:00Z"
    source = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [{**row, "decided_at": instant(row["decided_at"])}
            for key, row in table(final_state, "decisions", env="Env").items() if key == "D1"]
'''
    _evaluate_source(context, source)
    assert not context.diagnostics
    assert context.diagnostic_coverage["observation_reviews_selected"] == 0

    # Now introduce a real 1-second discrepancy: must still trigger observation_review!
    source_drift = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [{**row, "decided_at": "2026-07-21T21:00:01+00:00"}
            for key, row in table(final_state, "decisions", env="Env").items() if key == "D1"]
'''
    _evaluate_source(context, source_drift)
    obs = [d for d in context.diagnostics if d["finding"]["kind"] == "observation_review"]
    assert obs and all(d["finding"]["field"] == "decided_at" for d in obs)


def test_collateral_rejection_agreeing_with_negative_request_verdict_is_not_a_label_dispute():
    """When host collateral guard rejects an unauthorized write (reward=0) and Judge says request_satisfied=False, they agree."""
    context = _bound_probe_context()
    # Build a case where check_results are all True (judge_decision=True) but request_satisfied=False
    # due to an unrequested edit on another record that host collateral protection rejects.
    harm = deepcopy(context.trials[0])
    harm["id"] = "audit_collateral"
    harm["provenance"] = "near_miss"
    harm["judge_decision"] = True
    harm["request_satisfied"] = False
    harm["check_results"] = {"approve": True}
    harm["request_gap"] = {"quote": context.query, "problem": "Unrequested edit to unrelated record D2."}
    harm["final_state"]["Env"]["decisions"]["D2"] = {"id": "D2", "credit_id": "CRD-2", "status": "archived", "amount": 999}
    context.trials.append(harm)
    source = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [row for key, row in table(final_state, "decisions", env="Env").items() if key == "D1"]
'''
    _evaluate_source(context, source)
    report = context.grade_reports["audit_collateral"]
    assert report.collateral["passed"] is False and report.success is False and report.reward == 0
    assert not any(f["kind"] == "label_dispute" and f.get("trial_id") == "audit_collateral"
                   for f in context.validation_findings)


def test_bind_grade_spec_rejects_blanket_except_exception():
    from src.gen.grade_gen.grade import bind_grade_spec
    context = _bound_probe_context()
    grade_spec = grade_spec_from_contract(context.spec, context.evidence)
    bad = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    try:
        return list(table(final_state, "decisions", env="Env").values())
    except Exception:
        return []
'''
    with pytest.raises(ValueError, match="blanket `except Exception:`"):
        bind_grade_spec(grade_spec, bad)

    good = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    try:
        return list(table(final_state, "decisions", env="Env").values())
    except (KeyError, ValueError, TypeError):
        return []
'''
    assert bind_grade_spec(grade_spec, good)


def test_evidence_quote_mismatch_guides_compact_json_spacing():
    """Whitespace-collapsed source/prose quotes match while compact JSON spacing errors give actionable retry guidance."""
    from src.gen.grade_gen.evidence import attempt_identity
    from src.gen.grade_gen.grade import bind_grade_spec
    from src.gen.grade_gen.state import _contains_normalized, _diagnostic_evidence

    assert _contains_normalized("a  b\n  c", "a b c") is True
    context = _bound_probe_context()
    source = 'def observe(check_id, assertion_id, trajectory, initial_state, final_state):\n    return []\n'
    context.grade_fcn = bind_grade_spec(grade_spec_from_contract(context.spec, context.evidence), source)
    entry = {
        "id": "diag_1", "check_id": "approve", "trial_id": "audit_1",
        "attempt_sha256": attempt_identity(context.trials[0]),
        "finding": {"kind": "check_mismatch", "check_id": "approve", "trial_id": "audit_1", "expected": True, "actual": False},
        "evidence": '{"status":"approved"}',
    }
    with pytest.raises(AssertionError, match=r"without spaces after ':' or ','"):
        _diagnostic_evidence(
            context, entry,
            {"assertion_id": "approved_row", "source_quote": "return []",
             "evidence_quote": '"status": "approved"', "explanation": "mismatch"},
            original=True,
        )


@pytest.mark.asyncio
async def test_rebound_contract_with_exhausted_prior_audits_receives_one_fresh_audit_slot():
    """When prior MAX_AUDIT_CASES audits discovered a contract defect on an earlier binding, the repaired binding gets a fresh slot."""
    from src.gen.grade_gen.evidence import attempt_identity
    from src.gen.grade_gen.state import audit_cases_used

    context = _bound_probe_context()
    prior_audits = []
    for index in range(MAX_AUDIT_CASES):
        trial = deepcopy(context.trials[1])
        trial["id"] = f"audit_{index + 1}"
        trial["final_state"]["Env"]["decisions"]["D1"]["note"] = f"old_{index}"
        trial["audit_grade_fcn_sha256"] = f"old_src_{index}"
        prior_audits.append(trial)
    context.audit_trials = prior_audits
    context.diagnostics = [{
        "id": "diag_prior_binding",
        "input_sha256": context.input_identity["digest"],
        "binding_sha256": "old_binding_sha256_different_from_current",
        "grade_fcn_sha256": "old_src_0",
        "attempt_sha256": attempt_identity(prior_audits[0]),
        "check_id": "approve",
        "trial_id": "audit_1",
        "finding": {"kind": "check_mismatch", "trial_id": "audit_1", "check_id": "approve",
                    "expected": False, "actual": True, "problem": "Old binding defect."},
        "evidence": "Old evidence",
        "diagnosis": {"owner": "contract", "quote": context.query, "problem": "Old binding defect."},
        "resolutions": [],
    }]
    source = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [row for key, row in table(final_state, "decisions", env="Env").items() if key == "D1"]
'''
    fresh_case = deepcopy(context.trials[1])
    fresh_case["id"] = "fresh_post_rebind"
    fresh_case["final_state"]["Env"]["decisions"]["D1"]["note"] = "fresh_distinct"
    assert audit_cases_used(context) == MAX_AUDIT_CASES
    generator, seen = _generator(
        context,
        implementations=(source,),
        rounds=[{
            "challenges": [{"check_id": "approve", "expect": "fail", "instruction": "fresh_post_rebind"}],
            "diagnostic_dispositions": [{
                "diagnostic_id": "diag_prior_binding",
                "assertion_id": "approved_row",
                "source_quote": "table(final_state, 'decisions', env='Env')",
                "evidence_quote": '"check_id":"approve"',
                "explanation": "Repaired binding checks D1 directly and rejects audit_1.",
            }],
        }],
        cases={"fresh_post_rebind": fresh_case},
        max_repairs=0,
    )
    code = await generator._generate(context)
    assert code is not None
    assert context.audit_budget == MAX_AUDIT_CASES + 1
    assert len(seen.executions) == 1
    assert context.trustworthy is True


def test_mismatch_packet_uses_compact_json_and_surfaces_late_differing_rows_and_fields():
    from src.gen.grade_gen.grade import GradeReport
    from src.gen.grade_gen.state import mismatch_packet, truncate_value

    compact = truncate_value({"k": "x" * 60}, 20)
    assert isinstance(compact, str) and '"k":"' in compact and '": "' not in compact

    context = _route_context()
    # Build 12 identical rows followed by 1 differing row so raw prefix would exceed 1400 chars.
    prefix_rows = [{"id": f"ROW-{i:02d}", "payload": "same_" + "a" * 95, "role": "ok"} for i in range(12)]
    expected = [*prefix_rows, {"id": "ROW-99", "payload": "same_" + "a" * 95, "role": "unexpected"}]
    observed = [*prefix_rows, {"id": "ROW-99", "payload": "same_" + "a" * 95, "role": "table_source"}]
    context.evidence["finish"]["binding"]["assertions"][0]["fields"] = ["id", "payload", "role"]
    context.evidence["finish"]["binding"]["assertions"][0]["expected"] = expected
    context.grade_reports = {
        "audit_1": GradeReport(
            constraints=[],
            subgoals=[{
                "id": "finish", "passed": False,
                "evidence": {
                    context.evidence["finish"]["binding"]["assertions"][0]["id"]: {
                        "passed": False, "expected": expected, "observed": observed, "records": [],
                    }
                },
            }],
            collateral={"passed": True, "evidence": {}},
            reward=0.0,
            success=False,
        )
    }
    packet = mismatch_packet(context, "audit_1", [{"kind": "check_mismatch", "check_id": "finish", "trial_id": "audit_1"}])
    assert '"role":"unexpected"' in packet["assertions"]
    assert '"role":"table_source"' in packet["assertions"]


def test_diagnostic_evidence_reports_source_and_evidence_quote_errors_together_and_names_python_block():
    from src.gen.grade_gen.evidence import attempt_identity
    from src.gen.grade_gen.grade import bind_grade_spec
    from src.gen.grade_gen.state import _diagnostic_evidence

    context = _bound_probe_context()
    source = 'def observe(check_id, assertion_id, trajectory, initial_state, final_state):\n    return []\n'
    context.grade_fcn = bind_grade_spec(grade_spec_from_contract(context.spec, context.evidence), source)
    entry = {
        "id": "diag_both", "check_id": "approve", "trial_id": "audit_1",
        "attempt_sha256": attempt_identity(context.trials[0]),
        "finding": {"kind": "check_mismatch", "check_id": "approve", "trial_id": "audit_1", "expected": True, "actual": False},
        "evidence": '{"status":"approved"}',
    }
    with pytest.raises(AssertionError) as exc_info:
        _diagnostic_evidence(
            context, entry,
            {"assertion_id": "approved_row", "source_quote": '"scope":"binding json"',
             "evidence_quote": '"status": "approved"', "explanation": "both wrong"},
            original=True,
        )
    msg = str(exc_info.value)
    assert "Python # Implementation code block" in msg
    assert "without spaces after ':' or ','" in msg


def test_contradicted_all_pass_label_dispute_attaches_failed_check_ids():
    context = _context()
    unmet = _case("unmet", passed=True, done=False)
    unmet.update(request_satisfied=False, request_gap={"quote": QUERY, "problem": "Alice is pending"})
    context.audit_trials.append(unmet)
    context.grade_spec = grade_spec_from_contract(context.spec, context.evidence)
    context.grade_fcn = bind_implementation(context, CORRECT)
    evaluate_trials(context, compile_grade_fcn(context.grade_fcn))
    disputes = [item for item in context.validation_findings if item["kind"] == "label_dispute" and item["trial_id"] == "unmet"]
    assert len(disputes) == 1
    assert disputes[0]["check_ids"] == ["finish"]


def test_copyable_fact_spans_preserve_existing_strict_quote_domains():
    from src.gen.grade_gen.state import _quotes_diagnostic_facts, render_fact_spans
    facts = {"assertions": '[{"observed":[{"sections":["03","01","02"]}]}]',
             "opening_sources": '{"source":"public rule","value":"09:25"}'}
    rendered = render_fact_spans("diagnostic/immutable-id/current", facts)
    for field, text in facts.items():
        address = f"diagnostic/immutable-id/current/{field} [0:{len(text)}]"
        assert address + "\n" + text in rendered
        assert _quotes_diagnostic_facts(facts, text)
        assert not _quotes_diagnostic_facts(facts, address)
    assert not _quotes_diagnostic_facts(facts, '"value":"09:20"')
    assert not _quotes_diagnostic_facts(facts, '"source":"another trial"')
