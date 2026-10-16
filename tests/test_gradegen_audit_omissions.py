"""Audit returns executable challenges only; the host decides qualification."""

import asyncio
import json
from copy import deepcopy

import pytest

from src.gen.grade_gen.state import parse_audit


CHECK_IDS = ["finish", "keep"]
CHALLENGE = {
    "check_id": "finish",
    "expect": "fail",
    "instruction": "Mark the wrong record done and leave Alice pending.",
}


def _parse(payload, *, tagged=False, remaining=2):
    value = f"<audit>{json.dumps(payload)}</audit>" if tagged else deepcopy(payload)
    return parse_audit(value, check_ids=CHECK_IDS, remaining=remaining)


@pytest.mark.parametrize("tagged", [False, True], ids=["dict", "tagged-json"])
def test_challenges_are_returned_unchanged(tagged):
    assert _parse({"challenges": [CHALLENGE]}, tagged=tagged) == [CHALLENGE]


@pytest.mark.parametrize("payload", [{}, {"challenges": []}])
def test_omitted_or_empty_challenges_parse_as_none(payload):
    assert _parse(payload) == []


@pytest.mark.parametrize("challenges", [None, {}, "[]", [CHALLENGE] * 3])
def test_challenge_list_type_and_limit_are_enforced(challenges):
    with pytest.raises(AssertionError, match="challenges must be a list of at most 2"):
        _parse({"challenges": challenges})


def test_remaining_budget_bounds_the_list():
    with pytest.raises(AssertionError, match="at most 1"):
        _parse({"challenges": [CHALLENGE, CHALLENGE]}, remaining=1)


@pytest.mark.parametrize("change", [
    {"check_id": "invented"}, {"check_id": ""}, {"instruction": " "},
    {"instruction": None}, {"expect": "reject"},
])
def test_challenge_fields_remain_strict(change):
    with pytest.raises(AssertionError):
        _parse({"challenges": [{**CHALLENGE, **change}]})


def test_public_execution_challenge_can_target_state_check():
    challenge = {"check_id": "finish", "expect": "fail", "instruction": "Leave the requested record untouched."}
    assert _parse({"challenges": [challenge]}) == [challenge]


@pytest.mark.parametrize("tail", ["", " ", "\n"])
def test_packet_missing_only_its_closing_brackets_still_parses(tail):
    # The shape seen in 14 of 74 Audit calls: the outer brace is lost
    text = '<audit>{"challenges": [{"check_id": "finish", "expect": "fail", "instruction": "Mark Bob."}]' + tail
    assert parse_audit(text, check_ids=CHECK_IDS, remaining=2)[0]["instruction"] == "Mark Bob."
    nested = '{"challenges": [{"check_id": "keep", "expect": "pass", "instruction": "Mark {Bob} [x]"'
    assert parse_audit(nested, check_ids=CHECK_IDS, remaining=2)[0]["check_id"] == "keep"


@pytest.mark.parametrize("text", [
    '{"challenges": [{"check_id": "finish", "expect": "fail", "instruction": "never closed',
    '{"challenges": [{"check_id": "finish" "expect": "fail"}]}',
])
def test_other_malformed_packets_still_name_the_error(text):
    with pytest.raises(AssertionError, match="must contain valid JSON"):
        parse_audit(text, check_ids=CHECK_IDS, remaining=2)


@pytest.mark.parametrize("trials, told", [([], True), ([{"id": "audit_1"}], False)])
def test_first_audit_prompt_says_a_case_is_required(monkeypatch, trials, told):
    from types import MethodType, SimpleNamespace

    from src.gen import grade_gen
    from src.gen.grade_gen import GradeGen

    prompts = []

    async def run_stage(self, agent, *, build_prompt, **kwargs):
        prompts.append(build_prompt())
        return {"audit": {"challenges": []}}

    for name in ("render_outcomes", "implementation_source", "render_attempts"):
        monkeypatch.setattr(grade_gen, name, lambda *args: "x")
    monkeypatch.setattr(grade_gen, "uncovered_checks", lambda context: [])
    monkeypatch.setattr(grade_gen, "evaluate_trials", lambda *args: None)
    monkeypatch.setattr(grade_gen, "audit_cases_used", lambda ctx: len(ctx.audit_trials))
    generator = SimpleNamespace(audit_agent=SimpleNamespace(name="AuditAgent"))
    generator._run_stage = MethodType(run_stage, generator)
    context = SimpleNamespace(
        id="t", audit_case_runner=object(), audit_budget=3, audit_trials=trials, audit_rejections=[],
        spec=SimpleNamespace(checks=[]), grade_fcn="",
    )
    call = GradeGen._audit_grade.__wrapped__(generator, context, None, sub_id="s")
    if told:
        with pytest.raises(AssertionError, match="propose at least one"):
            asyncio.run(call)
    else:
        asyncio.run(call)
    assert ("propose at least one" in prompts[0]) is told
