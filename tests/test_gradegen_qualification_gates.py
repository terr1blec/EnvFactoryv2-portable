"""Qualification gates: realized audits, contract fidelity, and fixed evidence scope."""

import asyncio

import json
from copy import deepcopy
from dataclasses import asdict

from types import MethodType, SimpleNamespace

from unittest.mock import AsyncMock, Mock

import pytest

from src.gen import GenContextManager
from src.gen.evidence import normalize_trajectory
from src.gen.grade_gen import contrast
from src.gen.grade_gen.evidence import run_audit_case

from src.gen.grade_gen.grade import implementation_digest, implementation_source
from src.gen.grade_gen import GradeGen, GradeGenConfig, GradeGenContext, bind_implementation
from src.gen.grade_gen.grade import (
    CheckSpec, GradeSpec, bind_grade_spec, compile_grade_fcn, grade_spec_from_contract,
    validate_grade_implementation,
)
from src.gen.grade_gen.state import (
    MAX_AUDIT_CASES, audit_cases_used, audited,
    development_trials, evaluate_trials, parse_audit,
    select_evidence_envs, uncovered_checks, validate_context,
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


@pytest.mark.asyncio
async def test_two_case_gate_counts_only_admitted_cases_on_final_source():
    context = _context()
    generator, seen = _generator(
        context, rounds=[[_challenge('bad'), _challenge('first')], [_challenge('second', expect='pass')]],
        cases={'bad': ValueError('refused'), 'first': _case('first', passed=False),
               'second': _case('second', passed=True, provenance='alternative')},
    )
    generator.config.min_final_audit_cases = 2
    await generator._generate(context)
    assert context.trustworthy and len(seen.stages) == 2
    assert len(context.audit_trials) == 2 and len(context.audit_rejections) == 1
    from src.gen.grade_gen.state import audit_count
    context.audit_trials[0]['audit_grade_fcn_sha256'] = 'old'
    assert audit_count(context) == 1


@pytest.mark.asyncio
async def test_two_case_gate_fails_closed_when_attempts_exhausted():
    context = _context()
    generator, _ = _generator(context, rounds=[[_challenge('first'), _challenge('bad'), _challenge('bad')]],
                              cases={'first': _case('first', passed=False), 'bad': ValueError('refused')})
    generator.config.min_final_audit_cases = 2
    with pytest.raises(ValueError, match='needs 2 admitted'):
        await generator._generate(context)
    assert not context.trustworthy


@pytest.mark.asyncio
async def test_two_case_gate_rejects_positives_only_and_guides_missing_polarity():
    context = _context()
    generator, seen = _generator(
        context,
        rounds=[[_challenge("p1", expect="pass"), _challenge("p2", expect="pass")]],
        cases={
            "p1": _case("p1", passed=True, provenance="alternative"),
            "p2": _case("p2", passed=True, provenance="alternative"),
        },
    )
    generator.config.min_final_audit_cases = 2
    with pytest.raises(AssertionError, match='requires at least one "fail" case'):
        await generator._generate(context)
    assert "Target BOTH precision and recall" in seen.stages[0]

    context2 = _context()
    generator2, seen2 = _generator(
        context2,
        rounds=[[_challenge("f1", expect="fail")], [_challenge("p1", expect="pass")]],
        cases={
            "f1": _case("f1", passed=False),
            "p1": _case("p1", passed=True, provenance="alternative"),
        },
    )
    generator2.config.min_final_audit_cases = 2
    await generator2._generate(context2)
    assert context2.trustworthy
    assert "prioritize a supported alternate-route/recovery/allowed_variation positive" in seen2.stages[1]


@pytest.mark.asyncio
async def test_two_case_gate_requires_admitted_failing_audit_case_after_polarity_flip():
    # Even if Audit proposed expect="fail", BackwardJudge ruling True leaves final_fail==0
    # and must keep auditing (and fail closed if exhausted) rather than qualifying on P2/F0.
    context = _context()
    generator, seen = _generator(
        context,
        rounds=[
            [_challenge("flipped_pos", expect="fail"), _challenge("pos2", expect="pass")],
            [_challenge("real_neg", expect="fail")],
        ],
        cases={
            "flipped_pos": _case("flipped_pos", passed=True, provenance="alternative"),
            "pos2": _case("pos2", passed=True, provenance="alternative"),
            "real_neg": _case("real_neg", passed=False),
        },
    )
    generator.config.min_final_audit_cases = 2
    await generator._generate(context)
    assert context.trustworthy and len(seen.stages) == 2
    assert "including a wrong-value or missing-join negative" in seen.stages[1]

    # Exhausted budget with only positives admitted must refuse qualification.
    context2 = _context()
    generator2, _ = _generator(
        context2,
        rounds=[
            [_challenge("p1", expect="fail"), _challenge("p2", expect="pass")],
            [_challenge("p3", expect="fail")],
        ],
        cases={
            "p1": _case("p1", passed=True, provenance="alternative"),
            "p2": _case("p2", passed=True, provenance="alternative"),
            "p3": _case("p3", passed=True, provenance="alternative"),
        },
    )
    generator2.config.min_final_audit_cases = 2
    with pytest.raises(ValueError, match="at least one admitted failing Audit case"):
        await generator2._generate(context2)
    assert not context2.trustworthy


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
    assert context.audit_budget == MAX_AUDIT_CASES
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
    assert context.validation_findings == []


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




@pytest.mark.parametrize("expect", ["fail", "pass"])
@pytest.mark.asyncio
async def test_one_realized_final_revision_audit_is_enough_for_normal_acceptance(expect):
    context = _context()
    generator, seen = _generator(
        context, rounds=[[_challenge("fresh_negative", expect=expect)]],
        cases={"fresh_negative": _case("fresh_negative", passed=False)},
    )
    code = await generator._generate(context)
    assert context.trustworthy and context.grade_feedback["accepted"] is True
    assert context.validation_findings == []
    assert len(seen.executions) == audit_cases_used(context) == 1
    assert context.audit_budget == MAX_AUDIT_CASES
    assert context.audit_trials[0]["audit_grade_fcn_sha256"] == implementation_digest(code)
    assert context.audit_trials[0]["audit_expect"] == expect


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
        "feedback": [{"kind": "contract_defect", "owner": "query_gen", **finding}],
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
])
def test_challenge_fields_remain_strict(change):
    with pytest.raises(AssertionError):
        parse_audit({"challenges": [{**AUDIT_CHALLENGE, **change}]},
                    check_ids=AUDIT_CHECK_IDS, remaining=2)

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
    generator, _ = _generator(context, rounds=[[_challenge("partial")]], cases={"partial": negative})
    await generator._generate(context)
    assert context.trustworthy and context.validation_findings == []
    assert context.grade_reports["audit_1"].reward == 0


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
    assert any(item["kind"] == "check_mismatch" for item in context.validation_findings)
    assert not any(item["kind"] == "contract_gap" for item in context.validation_findings)


@pytest.mark.asyncio
async def test_unverified_whole_request_reference_stops_before_grade_or_audit():
    context = _context()
    context.trials[0]["request_satisfied"] = None
    context.trials[0]["request_gap"] = {"quote": "", "problem": "Whole-request completion is unverified"}
    generator, seen = _generator(context, rounds=[], cases={})
    with pytest.raises(ValueError, match="independently verified whole-request verdict"):
        await generator._generate(context)
    assert not context.trustworthy and context.grade_feedback == {}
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
        "unbound_fields": {"Env.decisions.note": "Optional note"},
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










@pytest.mark.parametrize(("prefix", "error"), [
    ("import re\n", "disallowed import re; stdlib helpers only"),
    ("from requests import get\n", "disallowed import requests; stdlib helpers only"),
    ("", 'missing @record claim for ["Env","decisions","D1"]'),
])
async def test_bound_grader_reference_preflight_precedes_audit(prefix, error):
    context = _bound_probe_context()
    generator = _unsupported_generator(prefix + """
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [{"credit_id": "CRD-1", "status": "approved", "amount": 250}]
""")
    generator._implement_grade = MethodType(GradeGen._implement_grade.__wrapped__, generator)
    generator.logger = Mock()
    generator._audit_grade = AsyncMock()
    with pytest.raises(AssertionError) as exc:
        await generator._generate(context)
    assert error in str(exc.value)
    generator._audit_grade.assert_not_awaited()
    prompt = generator._run_stage.await_args.kwargs["build_prompt"]()
    assert "# Changed Records Provenance Index" in prompt and '["Env","decisions","D1"]' in prompt


def test_provenance_inventory_is_complete_and_only_hints_at_candidate_scopes():
    from src.gen.grade_gen.state import render_changed_records
    context = _bound_probe_context()
    context.evidence["approve"]["binding"]["assertions"][0]["scope"] = "Env.decisions for CRD-1"
    reference = next(t for t in context.trials if t["provenance"] == "reference")
    reference["final_state"]["Env"]["decisions"].pop("D0")
    reference["final_state"]["Env"]["decisions"].update({f"D{i}": {"status": "new"} for i in range(2, 77)})
    context.initial_state["Env"]["notes"] = {"N1": {"text": "old"}}
    reference["final_state"]["Env"]["notes"] = {"N1": {"text": "new"}}
    index = json.loads(render_changed_records(context))["reference"]
    assert index["records"] == sorted([["Env", "decisions", f"D{i}"] for i in range(77)]
                                      + [["Env", "notes", "N1"]])
    assert index["candidate_collections_by_check"] == {"approve": [["Env", "decisions"]]}


def test_diagnostic_probes_and_changed_records_render_expected_signals():
    from src.gen.grade_gen.state import diagnostic_probes, render_changed_records

    context = _bound_probe_context()
    grade_spec = grade_spec_from_contract(context.spec, context.evidence)
    observer = """
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    rows = [r for r in table(final_state, "decisions", env="Env").values()
            if r.get("credit_id") == "CRD-1" and r.get("status") == "approved"]
    return rows
"""
    grader = compile_grade_fcn(bind_grade_spec(grade_spec, observer, drift={}))
    evaluate_trials(context, grader)

    # Turn-1 changed-record inventory surfaces added D1 on reference
    changed = json.loads(render_changed_records(context))
    assert changed["reference"]["records"] == [["Env", "decisions", "D1"]]

    # Non-ordering task: flags unchecked currency, skips declared unbound_fields (note), omits order-swap noise
    context.query = "Before lunch, approve credit CRD-1."  # ordinary prose "Before" must NOT trigger order probe
    diag = diagnostic_probes(context, grader)
    assert "Env.decisions[D1].currency" in diag
    assert "Env.decisions[D1].note" not in diag
    assert "Order sensitivity" not in diag

    # Ordering lever task: surfaces order-sensitivity note when reversing tool calls still passes
    context.spec.levers = [{"lever": "ordering", "realization": "verify prerequisite before approval"}]
    diag_order = diagnostic_probes(context, grader)
    assert "reversing the reference tool-call order" in diag_order
    assert "Trajectory ablation" in diag_order


def test_diagnostic_probes_prioritizes_distinct_columns_and_versioned_waived_keys():
    from src.gen.grade_gen.state import diagnostic_probes

    context = _bound_probe_context()
    # Waive a solver-chosen foreign key on a versioned collection AND add 20 rows of one column
    context.evidence["approve"]["binding"]["unbound_fields"] = {
        "Env.decisions.note": "incidental note",
        "Env.approvals.current_approval_id": "over-waived foreign key",
    }
    context.initial_state["Env"]["approvals"] = {"CR-206": [{"status": "draft", "current_approval_id": "APR-1"}]}
    reference = next(t for t in context.trials if t["provenance"] == "reference")
    for i in range(2, 22):
        reference["final_state"]["Env"]["decisions"][f"D{i}"] = {
            "credit_id": f"CRD-{i}", "status": "approved", "amount": 250, "currency": "USD", "note": "ok",
        }
    reference["final_state"]["Env"]["approvals"] = {
        "CR-206": [
            {"status": "draft", "current_approval_id": "APR-1"},
            {"status": "applied", "current_approval_id": "APR-2"},
        ]
    }
    reference["trajectory"].append({
        "call_id": 2, "name": "Env_apply_change",
        "arguments": {"change_id": "CR-206", "current_approval_id": "APR-2", "currency": "USD"},
        "result": {"ok": True},
    })
    grade_spec = grade_spec_from_contract(context.spec, context.evidence)
    observer = """
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    rows = [r for r in table(final_state, "decisions", env="Env").values()
            if r.get("credit_id") == "CRD-1" and r.get("status") == "approved"]
    extra = [r["@record"] for r in table(final_state, "decisions", env="Env").values() if r.get("credit_id") != "CRD-1"]
    extra += [v["@record"] for v in table(final_state, "approvals", env="Env").get("CR-206", [])]
    return rows + [{"@record": extra}]
"""
    grader = compile_grade_fcn(bind_grade_spec(grade_spec, observer, drift={}))
    evaluate_trials(context, grader)
    diag = diagnostic_probes(context, grader)
    assert "Env.approvals[CR-206].current_approval_id (waived solver choice)" in diag
    assert "Env.decisions[D1].currency" in diag


def test_rows_include_absorbed_covers_any_of_branches_and_priority_hazards_flags_recall_risks():
    from src.gen.grade_gen.state import _rows_include_absorbed, priority_hazards

    evidence = {
        "ship": {
            "binding": {
                "allowed_variation": "May split writes across separate range updates or leave status cell optional.",
                "assertions": [{
                    "id": "primary", "op": "rows_equal", "scope": "Env.items",
                    "fields": ["id", "endpoints"],
                    "expected": [{"id": "X1", "endpoints": ["a", "b"]}],
                    "sources": [{"kind": "request", "quote": "ship"}],
                }],
                "any_of": [[{
                    "id": "alt_inc", "op": "rows_include", "scope": "Env.items",
                    "fields": ["id"], "expected": [{"id": "X1"}],
                    "extras": "extra rows allowed", "sources": [{"kind": "request", "quote": "ship"}],
                }]],
            }
        }
    }
    ref_report = SimpleNamespace(
        constraints=[],
        subgoals=[{"id": "ship", "evidence": {"alt_inc": {"observed": [{"id": "X1"}]}}}],
    )
    mut_report = SimpleNamespace(
        constraints=[],
        subgoals=[{"id": "ship", "evidence": {"alt_inc": {"observed": [{"id": "X1"}, {"id": "ROGUE"}]}}}],
    )
    assert _rows_include_absorbed(ref_report, mut_report, evidence) is True
    hazards = priority_hazards(None, evidence)
    assert "Declared allowed_variation" in hazards
    assert "Nested list fields" in hazards


@pytest.mark.asyncio
async def test_repaired_source_gets_one_polarity_topup_when_all_minimum_audit_cases_pass():
    context = _context()
    # Mirror 60_0058/phase_1: 3 audit cases on initial source (the 3rd exposes a bug),
    # repair bumps budget from 3 -> 5 (minimum=2), then 2 cases on the repaired source
    # both judge True (e.g. flipped expect="fail" + expect="pass"). One bounded polarity
    # top-up grants slot 6 so a real negative can qualify the repaired source.
    generator, seen = _generator(
        context,
        implementations=[OVERBROAD, CORRECT],
        rounds=[
            [_challenge("init_pos", expect="pass"), _challenge("init_neg_ok", expect="fail"), _challenge("catch_bug", expect="fail")],
            [_challenge("p1", expect="fail"), _challenge("p2", expect="pass")],
            [_challenge("real_neg", expect="fail")],
        ],
        cases={
            "init_pos": _case("init_pos", passed=True, provenance="alternative"),
            "init_neg_ok": _case("init_neg_ok", passed=False, done=False, blocked=False),
            "catch_bug": _case("catch_bug", passed=False, done=True, blocked=True),
            "p1": _case("p1", passed=True, provenance="alternative"),
            "p2": _case("p2", passed=True, provenance="alternative"),
            "real_neg": _case("real_neg", passed=False, done=True, blocked=True),
        },
    )
    generator.config.min_final_audit_cases = 2
    await generator._generate(context)
    assert context.trustworthy
    assert len(seen.stages) == 3 and len(context.audit_trials) == 6


def test_readonly_delivery_helper_ignores_any_of_branches_and_malformed_assertions():
    from src.gen.grade_gen.bindings import is_readonly_delivery_subgoal

    binding = {
        "assertions": [{
            "id": "rows", "op": "rows_equal", "fields": ["id", "amount"],
            "expected": [{"id": "R1", "amount": 12}],
            "sources": [{"kind": "request", "quote": "Report the record."}],
        }],
        "answer_facts": [{
            "assertion": "rows", "quote": "Report the record.", "key": "id",
            "fields": {"id": "id", "amount": "amount:USD"},
        }],
        "allowed_variation": "Report the record without writing.",
    }
    evidence = {"report": {"binding": binding}}
    assert is_readonly_delivery_subgoal(evidence, "report") is True
    binding["any_of"] = [[{
        "id": "alt_rows", "op": "rows_equal", "fields": ["id", "amount"],
        "expected": [{"id": "R1", "amount": 12}],
        "sources": [{"kind": "request", "quote": "Report the record."}],
    }]]
    assert is_readonly_delivery_subgoal(evidence, "report") is True
    malformed = {"report": {"binding": {"assertions": [None], "answer_facts": [{"assertion": "rows"}]}}}
    assert is_readonly_delivery_subgoal(malformed, "report") is False


def test_readonly_answer_fact_noop_may_fail_observe_when_reads_are_gated():
    from src.gen.grade_gen.bindings import is_readonly_delivery_subgoal

    initial = {"Env": {"records": {"R1": {"id": "R1", "amount": 12}}}}
    binding = {
        "assertions": [{
            "id": "rows", "op": "rows_equal", "fields": ["id", "amount"],
            "expected": [{"id": "R1", "amount": 12}],
            "sources": [{"kind": "request", "quote": "Report the record."}],
        }],
        "allowed_variation": "Report the record without writing.",
        "answer_facts": [{
            "assertion": "rows", "quote": "Report the record.", "key": "id",
            "fields": {"id": "id", "amount": "amount:USD"},
        }],
    }
    context = GradeGenContext(
        id="readonly_noop_gate", query="Report the record.",
        spec=TaskSpec("Report the record", "Read the record without writing.", [
            {"lever": "implicit_reference", "realization": "Resolve the record"},
            {"lever": "action_compression", "realization": "Report it"},
        ], [TaskCheck("report", "subgoal", "Report R1", "state", "Omit R1")]),
        evidence={"report": {"task_description": "Report the record.", "binding": binding}},
        initial_state=initial,
        trials=[{
            "id": "reference", "provenance": "reference",
            "judge_decision": True, "request_satisfied": True,
            "check_results": {"report": True}, "target_check_ids": ["report"],
            "trajectory": [{
                "call_id": 0, "name": "Env_read", "arguments": {},
                "result": {"id": "R1", "amount": 12}, "ok": True,
            }],
            "final_state": deepcopy(initial), "state_diff": "",
        }],
        noop_check_results={"report": True},
        input_identity={"algorithm": "sha256", "digest": "3" * 64},
        review={"accepted": True},
    )
    assert is_readonly_delivery_subgoal(context.evidence, "report") is True
    grade_spec = grade_spec_from_contract(context.spec, context.evidence)
    observer = '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    if not calls(trajectory, tool="Env_read"):
        return []
    row = table(final_state, "records", env="Env")["R1"]
    return [{"id": row["id"], "amount": row["amount"], "@record": row["@record"]}]
'''
    grader = compile_grade_fcn(bind_grade_spec(grade_spec, observer, drift={}))
    evaluate_trials(context, grader)
    assert context.grade_reports["noop"].state_success is False
    assert not any(f.get("kind") == "noop_mismatch" and f.get("check_id") == "report"
                   for f in context.validation_findings)
