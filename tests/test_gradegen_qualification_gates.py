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

from src.gen.grade_gen.grade import implementation_digest
from src.gen.grade_gen import GradeGen, GradeGenConfig, GradeGenContext, bind_implementation
from src.gen.grade_gen.grade import (
    CheckSpec, GradeSpec, bind_grade_spec, compile_grade_fcn,
    validate_grade_implementation,
)
from src.gen.grade_gen.state import (
    MAX_AUDIT_CASES, audit_cases_used, audited, evaluate_trials, parse_audit,
    select_evidence_envs, uncovered_checks, validate_context,
)
from src.gen.task_contract import TaskCheck, TaskSpec, parse_task_spec
from src.gen.query_gen.query import Attempt, Judge, Task
import src.gen.query_gen.execute as execute_stage
import src.gen.query_gen.review as review_stage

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
        return deepcopy(cases[challenge["instruction"]])

    generator._implement_grade = implement
    generator._run_stage = run_stage
    # Avoid provider retry transport: these deterministic packets are syntactically valid.
    generator._audit_grade = MethodType(GradeGen._audit_grade.__wrapped__, generator)
    context.audit_case_runner = run_case
    return generator, seen


def _challenge(key, *, expect="fail"):
    return {"check_id": "finish", "expect": expect, "instruction": key}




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
async def test_collateral_repairs_continue_only_when_unclaimed_records_change(progress):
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
    if progress:
        code = await generator._generate(context)
        assert context.trustworthy and context.validation_findings == []
        assert context.grade_reports["alternative"].success
        assert context.audit_trials[-1]["audit_grade_fcn_sha256"] == implementation_digest(code)
        missing = [
            json.loads(item["evidence"])["unclaimed"]
            for feedback in seen.feedback[1:] for item in feedback["feedback"]
        ]
        assert [[row["id"] for row in rows] for rows in missing] == [["b", "c"], ["c"]]
    else:
        with pytest.raises(ValueError, match="a repair left the same findings"):
            await generator._generate(context)
        assert not context.trustworthy and not seen.executions
        assert len(seen.implementations) == 2
        assert [row["id"] for row in context.validation_findings[-1]["unclaimed"]] == ["b", "c"]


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
        return {"grade": {"unsupported_contract": problem}}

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
    assert (asdict(context.spec), context.evidence, context.trials) == before

@pytest.mark.asyncio
async def test_an_admitted_case_that_passes_every_check_but_not_the_request_is_a_contract_gap():
    context = _contract_context()
    generator, seen = _generator(
        context, implementations=(CONTRACT_PRODUCER,), rounds=[[CONTRACT_CHALLENGE]],
        cases={CONTRACT_CHALLENGE["instruction"]: _contract_case("unmet_request", passed=False)},
    )
    runner = context.audit_case_runner

    async def unmet_request(challenge, case_id):
        case = await runner(challenge, case_id)
        case.update(judge_decision=True, check_results={"finish": True}, request_satisfied=False,
                    request_gap={"quote": "Ensure no money can move.", "problem": "a linked remittance was paid"})
        return case

    context.audit_case_runner = unmet_request
    with pytest.raises(ValueError, match="QueryGen contract review"):
        await generator._generate(context)
    assert not context.trustworthy
    assert context.grade_feedback["feedback"][0]["kind"] == "contract_defect"
    assert context.grade_feedback["feedback"][0]["quote"] == "Ensure no money can move."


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

def test_unsupported_structured_obligation_is_terminal_without_compile_or_retries(monkeypatch):
    output = {'unsupported_contract':
        'Pledged equity coverage exists only in solver-authored collateral prose; no structured coverage field.'}
    generator = _unsupported_generator(output)
    compile_spy = Mock()
    monkeypatch.setattr('src.gen.grade_gen.compile_grade_fcn', compile_spy)
    context = _text_context()

    with pytest.raises(ValueError, match='Unsupported grade contract: Pledged equity coverage'):
        asyncio.run(generator._implement_grade(context, sub_id='grade'))

    generator._run_stage.assert_awaited_once()
    compile_spy.assert_not_called()
    assert not context.trustworthy

@pytest.mark.parametrize('payload', [
    {'unsupported_contract': ''}, {'unsupported_contract': 'missing', 'code': 'pass'},
])
def test_empty_or_mixed_unsupported_packet_is_an_output_error(payload):
    generator = _unsupported_generator(payload)
    with pytest.raises(AssertionError, match='exactly one nonempty unsupported_contract'):
        asyncio.run(GradeGen._implement_grade.__wrapped__(generator, _text_context(), sub_id='grade'))

def test_malformed_unsupported_packet_cannot_qualify():
    generator = _unsupported_generator('{"unsupported_contract": "missing"')
    with pytest.raises(AssertionError, match='not a valid grader'):
        asyncio.run(GradeGen._implement_grade.__wrapped__(generator, _text_context(), sub_id='grade'))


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
        decision=True, evidence="ok", check_results={"finish": True, "kept": True},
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

