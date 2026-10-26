"""Audit may stop for a request-grounded contract defect, without inventing case evidence."""

from copy import deepcopy
from dataclasses import asdict
from types import SimpleNamespace

import pytest

from src.gen import GenContextManager
from src.gen.grade_gen import GradeGen, GradeGenConfig, GradeGenContext
from src.gen.grade_gen.grade import bind_grade_spec
from src.gen.grade_gen.state import (
    audit_cases_used, audited, parse_audit, parse_audit_contract_finding,
    uncovered_checks,
)
from src.gen.task_contract import TaskCheck, TaskSpec
from src.utils.hashing import sha256_text


QUERY = "Finish Alice. Ensure no money can move."
FINDING = {
    "quote": "Ensure no money can move.",
    "problem": "The finish binding only observes completion. Linked payable remittances remain "
               "payable via Env_pay_remittance, so the mandatory prohibition has no check.",
}
PRODUCER = """def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [final_state["Env"]["request"]]
"""
CHALLENGE = {"check_id": "finish", "expect": "fail", "instruction": "Leave Alice pending."}


def test_finding_is_optional_and_does_not_change_legacy_challenge_parsing():
    payload = {"challenges": [CHALLENGE]}
    assert parse_audit_contract_finding(payload, request=QUERY) is None
    assert parse_audit(payload, check_ids=["finish"], remaining=1) == [CHALLENGE]
    assert parse_audit_contract_finding({}, request=QUERY) is None


def test_a_grounded_finding_needs_no_existing_check_id():
    payload = {"contract_finding": FINDING}
    assert parse_audit_contract_finding(payload, request=QUERY) == FINDING
    assert parse_audit(payload, check_ids=["finish"], remaining=0) == []


@pytest.mark.parametrize("finding", [
    None, [], {}, {"quote": "Ensure no money can move."},
    {**FINDING, "quote": " "}, {**FINDING, "problem": ""},
    {**FINDING, "problem": 3}, {**FINDING, "check_id": "invented"},
])
def test_malformed_findings_are_output_defects(finding):
    with pytest.raises(AssertionError, match="nonempty quote and problem"):
        parse_audit_contract_finding({"contract_finding": finding}, request=QUERY)


def test_a_fabricated_request_quote_is_rejected():
    with pytest.raises(AssertionError, match="actual words"):
        parse_audit_contract_finding({
            "contract_finding": {**FINDING, "quote": "Pay every remittance immediately."},
        }, request=QUERY)


def test_finding_and_executable_challenges_are_separate_exits():
    with pytest.raises(AssertionError, match="without challenges"):
        parse_audit_contract_finding({
            "contract_finding": FINDING, "challenges": [CHALLENGE],
        }, request=QUERY)


def _case(key, *, passed, provenance="near_miss", method="in_place"):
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


def _context(*, route_restricted=False, include_negative=True):
    query = "Correct Alice's balance." if route_restricted else QUERY
    quote = query if route_restricted else "Finish Alice."
    fields = ["done", "method"] if route_restricted else ["done"]
    expected = {"done": True, **({"method": "in_place"} if route_restricted else {})}
    trials = [
        _case("reference", passed=True, provenance="reference"),
        _case("alternative", passed=True, provenance="alternative"),
    ]
    if include_negative:
        trials.append(_case("near_miss", passed=False))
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


def _generator(context, packet):
    generator = object.__new__(GradeGen)
    generator.config = GradeGenConfig(max_repairs=3)
    generator.grade_agent = SimpleNamespace(name="GradeAgent")
    generator.audit_agent = SimpleNamespace(name="AuditAgent")
    generator.context_manager = SimpleNamespace(
        reset_session=lambda *_args: None, clear_prompt_contract=lambda *_args: None,
    )
    generator.logger = SimpleNamespace(logger=SimpleNamespace(info=lambda *_args: None))
    seen = SimpleNamespace(implementations=0, audits=0, executions=[])

    async def implement(ctx, **_kwargs):
        seen.implementations += 1
        return bind_grade_spec(ctx.grade_spec, PRODUCER)

    async def run_stage(_agent, **_kwargs):
        seen.audits += 1
        return {"audit": deepcopy(packet)}

    async def run_case(challenge, case_id):
        seen.executions.append((case_id, challenge))
        return _case(case_id, passed=False)

    generator._implement_grade = implement
    generator._run_stage = run_stage
    context.audit_case_runner = run_case
    return generator, seen


@pytest.mark.parametrize("route_restricted,include_negative", [
    (False, True), (False, False), (True, True),
])
@pytest.mark.asyncio
async def test_missing_clause_or_unsupported_route_stops_qualification_without_repair(
    route_restricted, include_negative,
):
    context = _context(route_restricted=route_restricted, include_negative=include_negative)
    finding = {
        "quote": context.query,
        "problem": "The frozen finish binding requires method=in_place, but the request only asks "
                   "for the corrected balance. Env_void and Env_repost support another valid route.",
    } if route_restricted else FINDING
    before = deepcopy((asdict(context.spec), context.evidence, context.trials))
    uncovered_before = uncovered_checks(context)
    generator, seen = _generator(context, {"contract_finding": finding})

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
    assert seen.implementations == seen.audits == 1 and not seen.executions
    assert not context.audit_trials and not context.audit_rejections
    assert audit_cases_used(context) == 0 and not audited(context)
    assert uncovered_checks(context) == uncovered_before


@pytest.mark.asyncio
async def test_normal_bound_challenge_still_qualifies_after_public_execution():
    context = _context()
    generator, seen = _generator(context, {"challenges": [{**CHALLENGE, "probe": "selection"}]})
    await generator._generate(context)
    assert context.trustworthy and context.grade_feedback["accepted"] is True
    assert context.validation_findings == []
    assert seen.implementations == seen.audits == len(seen.executions) == 1
    assert audit_cases_used(context) == 1 and audited(context)


@pytest.mark.parametrize("repair", [False, True])
@pytest.mark.asyncio
async def test_existing_unsupported_exit_stops_contract_contradictions_without_a_retry(repair):
    context = _context()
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
    generator.config = GradeGenConfig(max_retries=3)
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
    assert prompts[0].startswith("# Feedback" if repair else "# Attempts")
    assert not context.trustworthy and not context.grade_fcn
    assert not context.audit_trials and not context.audit_rejections
    assert (asdict(context.spec), context.evidence, context.trials) == before


@pytest.mark.parametrize("change", [
    {"audit_probe": "outcome"}, {"judge_decision": True},
    {"target_check_ids": []}, {"check_results": {"finish": True}},
    {"judge_evidence": ""}, {"audit_grade_fcn_sha256": "stale"}, {"trajectory": []},
])
def test_bound_audit_requires_realized_current_source_selection(change):
    context = _context()
    context.grade_fcn = "current source"
    trial = {
        **_case("audit_1", passed=False), "audit_probe": "selection",
        "audit_grade_fcn_sha256": sha256_text(context.grade_fcn),
    }
    context.audit_trials = [trial]
    assert audited(context)
    trial.update(change)
    assert not audited(context)


def test_noop_does_not_discharge_selection_coverage():
    context = _context()
    context.grade_fcn = "current source"
    context.audit_trials = [{
        **_case("noop_attack", passed=False), "audit_probe": "selection",
        "audit_grade_fcn_sha256": sha256_text(context.grade_fcn), "final_state": context.initial_state,
    }]
    assert not audited(context)


def test_selection_probe_cannot_be_a_positive_or_unknown_category():
    for changes in [{"probe": "selection", "expect": "pass"}, {"probe": "invented"}]:
        with pytest.raises(AssertionError):
            parse_audit({"challenges": [{**CHALLENGE, **changes}]}, check_ids=["finish"], remaining=1)


@pytest.mark.asyncio
async def test_ordinary_value_negative_does_not_qualify_a_bound_selector():
    context = _context()
    generator, seen = _generator(context, {"challenges": [CHALLENGE]})
    with pytest.raises(ValueError, match="selection Audit negative"):
        await generator._generate(context)
    assert not context.trustworthy
    assert seen.executions and not audited(context)


@pytest.mark.asyncio
async def test_selection_rejection_keeps_complete_case_evidence():
    context = _context()
    generator, _ = _generator(context, {
        "challenges": [{**CHALLENGE, "probe": "selection"}],
    })
    await generator._generate(context)
    assert context.trustworthy
    case = context.audit_trials[0]
    assert case["audit_probe"] == "selection"
    assert case["judge_decision"] is False and case["check_results"]["finish"] is False
    assert case["judge_evidence"] and case["trajectory"]
