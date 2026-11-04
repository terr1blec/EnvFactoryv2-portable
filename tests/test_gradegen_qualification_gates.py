"""Qualification must use realized counterexamples against the final grader.

Only model output and public case execution are fixtures. Contract validation,
binding, compilation, case admission, scoring, and the generation loop are real.
"""

import json
from copy import deepcopy
from types import MethodType, SimpleNamespace

import pytest

from src.gen.grade_gen.grade import implementation_digest
from src.gen.grade_gen import GradeGen, GradeGenConfig, GradeGenContext, bind_implementation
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
    seen = SimpleNamespace(implementations=[], feedback=[], stages=[], executions=[])

    async def implement(ctx, **_kwargs):
        code = bind_implementation(ctx, next(outputs))
        validate_grade_implementation(ctx.grade_spec, compile_grade_fcn(code))
        seen.implementations.append(code)
        seen.feedback.append(deepcopy(_kwargs.get("feedback")))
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
    from src.gen.evidence import normalize_trajectory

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
async def test_true_noop_preservation_keeps_the_normal_qualification_path():
    context = _preservation_context()
    code = CORRECT.replace('"blocked"] is False}', '"blocked"] is False, "keep": row["kept"] is True}')
    negative = _case("fresh_negative", passed=False)
    negative["check_results"]["keep"] = True
    negative["final_state"]["Env"]["kept"] = True
    generator, seen = _generator(context, implementations=(code,), rounds=[[_challenge("fresh")]],
                                 cases={"fresh": negative})

    await generator._generate(context)

    assert context.trustworthy and len(seen.implementations) == len(seen.executions) == 1
    assert context.noop_check_results == {"finish": False, "keep": True}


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
async def test_a_repair_after_a_spent_budget_gets_one_fresh_case_for_the_repaired_source():
    context = _context()
    names = [f"blocked_{index}" for index in range(MAX_AUDIT_CASES)]
    cases = {name: _case(name, passed=False, done=True, blocked=True) for name in names}
    cases["fresh"] = _case("fresh", passed=False)
    generator, seen = _generator(
        context, implementations=(OVERBROAD, CORRECT),
        rounds=[[_challenge(name) for name in names], [_challenge("fresh")]], cases=cases, max_repairs=3,
    )
    code = await generator._generate(context)
    assert context.trustworthy and len(seen.implementations) == 2
    assert context.audit_budget == len(seen.executions) == audit_cases_used(context) == MAX_AUDIT_CASES + 1
    assert context.audit_trials[-1]["audit_grade_fcn_sha256"] == implementation_digest(code)
    assert all(trial["audit_grade_fcn_sha256"] != implementation_digest(code) for trial in context.audit_trials[:-1])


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


@pytest.mark.asyncio
async def test_a_later_repair_after_the_extra_audit_receives_its_own_fresh_case():
    context = _context()
    context.initial_state["Env"]["held"] = False
    for trial in context.trials:
        trial["final_state"]["Env"]["held"] = False
    repaired_twice = CORRECT.replace('row["blocked"] is False', 'row["blocked"] is False and not row["held"]')
    names = [f"blocked_{index}" for index in range(MAX_AUDIT_CASES)]
    cases = {name: _case(name, passed=False, done=True, blocked=True) for name in names}
    cases["held"] = _case("held", passed=False, done=True)
    cases["fresh"] = _case("fresh", passed=False)
    for case in cases.values():
        case["final_state"]["Env"]["held"] = case["id"] == "held"
    generator, seen = _generator(
        context, implementations=(OVERBROAD, CORRECT, repaired_twice),
        rounds=[[_challenge(name) for name in names], [_challenge("held")], [_challenge("fresh")]],
        cases=cases, max_repairs=3,
    )
    code = await generator._generate(context)
    assert context.trustworthy and len(seen.implementations) == 3
    assert audit_cases_used(context) == context.audit_budget == MAX_AUDIT_CASES + 2
    assert context.audit_trials[-1]["audit_grade_fcn_sha256"] == implementation_digest(code)
    assert all(trial["audit_grade_fcn_sha256"] != implementation_digest(code) for trial in context.audit_trials[:-1])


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


@pytest.mark.parametrize("invalid", ["missing_label", "duplicate_id", "missing_id", "empty_id", "numeric_id"])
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


@pytest.mark.asyncio
async def test_a_dispute_without_repair_budget_requires_querygen_adjudication():
    context = _staffing_context(staffed_on_negative=False)
    generator, seen = _generator(
        context, rounds=[], cases={}, max_repairs=0,
        implementations=(STAFFED,),
    )
    with pytest.raises(ValueError, match="QueryGen label adjudication"):
        await generator._generate(context)
    assert not context.trustworthy and len(seen.implementations) == 1
    assert context.grade_feedback["feedback"][0]["owner"] == "query_gen"
    assert {finding["kind"] for finding in context.validation_findings} == {"label_dispute"}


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
