"""Declared public alternatives require executed, independently verified coverage."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace

import pytest

from src.gen.grade_gen.bindings import validate_binding, validate_binding_paths
from src.gen.grade_gen import state
from src.utils.decorator import ModelOutputValidationError


REQUEST = "Finish Alice"
TOOLS = {"env_finish", "env_correct"}
PLAN = [{"id": "finish", "tool": "env_finish", "arguments": {}}]


def route(name="recover"):
    return {"id": name, "kind": "recovery",
            "description": "Write a reversible draft, correct it with env_correct, then finish the same subject.",
            "sources": [{"kind": "tool", "tool": "env_correct"}]}


def binding():
    return {"assertions": [{"id": "done", "op": "rows_equal", "scope": "Alice",
                            "fields": ["done"], "expected": [{"done": True}],
                            "sources": [{"kind": "request", "quote": REQUEST}]}],
            "allowed_variation": "Correct a reversible draft before finishing."}


def evidence(routes=None):
    value = binding()
    if routes is not None:
        value["supported_variations"] = routes
    return {"finish": {"binding": value}}


def case(name="alternative", **updates):
    value = {"id": name, "provenance": "alternative", "judge_decision": True,
             "request_satisfied": True, "check_results": {"finish": True},
             "target_check_ids": ["finish"], "covers": ["finish/recover"],
             "trajectory": [{"call_id": 0, "name": "env_correct", "arguments": {}, "result": {"ok": True}}],
             "final_state": {"Env": {"drafts": {"alice": {"display": "corrected"}}}}}
    value.update(updates)
    return value


def context(trials=None, routes=None):
    reference = case("reference", provenance="reference", covers=[], trajectory=[],
                     final_state={"Env": {"drafts": {"alice": {"display": "original"}}}})
    return SimpleNamespace(evidence=evidence([route()] if routes is None else routes),
                           trials=[reference, *(trials or [])], audit_trials=[],
                           spec=SimpleNamespace(checks=[SimpleNamespace(id="finish")]))


def test_schema_roundtrip_and_legacy_unchanged():
    old = binding()
    assert validate_binding(old, REQUEST) == old
    assert validate_binding(old, REQUEST, tools=TOOLS) == old
    assert "supported_variations" not in old
    new = {**old, "supported_variations": [route(), {**route("display"), "kind": "representation"}]}
    assert validate_binding(new, REQUEST, tools=TOOLS) == new
    assert state.BOUND_POLICY_VERSION > 13
    assert state.QUALIFICATION_POLICY_VERSION == 5


@pytest.mark.parametrize("routes", [None, {}, [route(), route()], [{**route(), "id": "bad/id"}],
    [{**route(), "kind": "anything"}], [{**route(), "description": " "}],
    [{**route(), "sources": []}], [{**route(), "sources": [{"kind": "tool", "tool": "private"}]}],
    [{**route(), "sources": [{"kind": "request", "quote": "not requested"}]}],
    [{**route(), "extra": True}], [route(str(i)) for i in range(4)]])
def test_schema_rejects_invalid_declarations(routes):
    with pytest.raises(ModelOutputValidationError):
        validate_binding({**binding(), "supported_variations": routes}, REQUEST, tools=TOOLS)


def test_packet_budget_and_opening_sources():
    packet = evidence([route("a"), route("b")])
    packet["other"] = {"binding": {**binding(), "supported_variations": [route("a"), route("b")]}}
    with pytest.raises(ModelOutputValidationError, match="3|three"):
        validate_binding_paths(packet, {})
    packet = evidence([{**route(), "sources": [{"kind": "initial", "env": "Env", "path": ["missing"],
                                                "tool": "env_correct"}]}])
    with pytest.raises(ModelOutputValidationError, match="missing"):
        validate_binding_paths(packet, {"Env": {}})


def test_empty_covers_rejection_is_local_and_positive_edits_survive_a_syntax_error():
    import json
    miss = {"tool_calls": [], "reply": "Not finished."}
    positive = {"claim": "Supported correction", "tool_calls": ["finish", {
        "id": "correct", "tool": "env_correct", "arguments": {}}], "reply": "Done."}
    raw = json.dumps({"near_misses": {"finish": miss},
                      "variations": [positive, {**positive, "covers": ["invented"]}]})
    broken = raw[:-2] + ', {"tool_calls": [{"patch": "finish", "set": {"id": ]}'
    parsed = state.parse_edits(broken, plan=PLAN, check_ids=["finish"], tools=TOOLS,
                               supported_variations={})
    assert parsed["near_misses"] == {"finish": miss}
    assert [v["claim"] for v in parsed["variations"]] == [positive["claim"]]
    assert "covers: []" in parsed["rejected"]["variation_2"]
    assert "packet_tail" in parsed["rejected"]


def test_parse_covers_and_legacy_edits():
    edit = {"claim": "correction", "covers": ["finish/recover"],
            "tool_calls": [{"id": "correct", "tool": "env_correct", "arguments": {}}], "reply": "Done"}
    packet = {"near_misses": {}, "variations": [edit]}
    parsed = state.parse_edits(packet, plan=PLAN, check_ids=["finish"], tools=TOOLS,
                               supported_variations={"finish/recover": route()})
    assert parsed["variations"][0]["covers"] == ["finish/recover"]
    del edit["covers"]
    assert state.parse_edits(packet, plan=PLAN, check_ids=["finish"], tools=TOOLS)["variations"]


@pytest.mark.parametrize("covers", [["finish/unknown"], ["finish/recover"] * 2, "finish/recover", [1]])
def test_parse_rejects_bad_covers(covers):
    packet = {"near_misses": {}, "variations": [{"claim": "valid", "covers": covers,
              "tool_calls": [], "reply": "Done"}]}
    parsed = state.parse_edits(packet, plan=PLAN, check_ids=["finish"], tools=TOOLS,
                               supported_variations={"finish/recover": route()})
    assert not parsed["variations"]
    assert "covers" in parsed["rejected"]["variation_1"]


@pytest.mark.parametrize("alternative", [None, case(covers=[]), case(judge_decision=None),
    case(request_satisfied=None), case(request_satisfied=False),
    case(judge_decision=False, check_results={"finish": False}), case(check_results={}),
    case(provenance="near_miss"), case(trajectory=[]), case(error="rejected")])
def test_lost_rejected_duplicate_or_unverified_cannot_cover(alternative):
    ctx = context([] if alternative is None else [alternative])
    assert state.uncovered_variations(ctx) == ["finish/recover"]


def test_unique_judge_verified_alternative_covers_and_legacy_needs_none():
    assert state.uncovered_variations(context([case()])) == []
    ctx = context()
    ctx.evidence = evidence()
    assert state.uncovered_variations(ctx) == []


def test_duplicate_alternatives_cannot_smuggle_different_coverage():
    first = case(covers=["finish/one"])
    second = case("duplicate", covers=["finish/two"])
    assert state.uncovered_variations(context([first, second], [route("one"), route("two")])) == ["finish/two"]


def test_generate_fails_closed_before_implementation(monkeypatch):
    import asyncio
    from src.gen.grade_gen import GradeGen
    import src.gen.grade_gen as module
    ctx = context()
    ctx.audit_budget = 0
    ctx.query = REQUEST
    monkeypatch.setattr(module, "validate_context", lambda _: None)
    monkeypatch.setattr(module, "grade_spec_from_contract", lambda *_: None)
    generator = object.__new__(GradeGen)
    with pytest.raises(ValueError, match="supported variation|supported route"):
        asyncio.run(generator._generate(ctx))


def test_source_tool_must_be_in_executed_difference_not_claim_or_extra_read():
    unrelated = case(trajectory=[{"call_id": 0, "name": "env_read", "arguments": {}, "result": {}}],
                     variation_claim="env_correct was used")
    assert state.uncovered_variations(context([unrelated])) == ["finish/recover"]
    ctx = context([case()])
    ctx.trials[0]["trajectory"] = deepcopy(ctx.trials[1]["trajectory"])
    ctx.trials[1]["trajectory"].append({"call_id": 2, "name": "env_read", "arguments": {}, "result": {}})
    assert state.uncovered_variations(ctx) == ["finish/recover"]


def test_cited_extra_read_with_no_stable_business_difference_cannot_cover():
    ctx = context([case()])
    ctx.evidence["finish"]["binding"]["supported_variations"][0]["sources"] = [
        {"kind": "initial", "env": "Env", "path": ["drafts"], "tool": "env_get"}]
    ctx.trials[1]["trajectory"] = [{"call_id": 0, "name": "env_get", "arguments": {}, "result": {}}]
    ctx.trials[1]["final_state"] = deepcopy(ctx.trials[0]["final_state"])
    assert state.uncovered_variations(ctx) == ["finish/recover"]


@pytest.mark.parametrize("field", ["updated_at", "read_at", "is_read"])
def test_volatile_or_read_flags_do_not_establish_representation_coverage(field):
    ctx = context([case()])
    ctx.trials[1]["final_state"] = deepcopy(ctx.trials[0]["final_state"])
    ctx.trials[1]["final_state"]["Env"]["drafts"]["alice"][field] = "changed"
    assert state.uncovered_variations(ctx) == ["finish/recover"]


def test_initial_getter_source_is_not_required_as_a_changed_action():
    ctx = context([case()])
    ctx.evidence["finish"]["binding"]["supported_variations"][0]["sources"].append(
        {"kind": "initial", "env": "Env", "path": ["drafts"], "tool": "env_get"})
    assert state.uncovered_variations(ctx) == []


def qualified_context():
    from test_gradegen_qualification_gates import _context
    ctx = _context()
    value = binding()
    value["assertions"][0]["fields"] = ["done", "blocked"]
    value["assertions"][0]["expected"] = [{"done": True, "blocked": False}]
    value["supported_variations"] = [route()]
    ctx.evidence["finish"]["binding"] = value
    ctx.initial_state["Env"]["drafts"] = {"alice": {"display": "original"}}
    for trial in ctx.trials:
        trial["final_state"]["Env"]["drafts"] = {"alice": {"display": "original"}}
    ctx.trials[1]["final_state"]["Env"]["drafts"]["alice"]["display"] = "corrected"
    ctx.trials[1]["covers"] = ["finish/recover"]
    ctx.trials[1]["trajectory"].append({"call_id": 2, "name": "env_correct", "arguments": {}, "result": {}})
    return ctx


@pytest.mark.parametrize("covered", [True, False])
def test_full_qualification_preserves_negative_and_final_source_audit_gates(covered):
    from test_gradegen_qualification_gates import _case, _challenge, _generator
    ctx = qualified_context()
    if not covered:
        ctx.trials[1].pop("covers")
    producer = ("def observe(check_id, assertion_id, trajectory, initial_state, final_state):\n"
                "    return [dict(done=final_state['Env']['done'], blocked=final_state['Env']['blocked'], "
                "**{'@record': ['Env', 'drafts', 'alice']})]\n")
    generator, seen = _generator(ctx, implementations=[producer],
        rounds=[[_challenge("blocked")]], cases={"blocked": _case("blocked", passed=False, done=True, blocked=True)})
    if not covered:
        with pytest.raises(ValueError, match="supported variation"):
            asyncio.run(generator._generate(ctx))
        assert not seen.implementations
        return
    asyncio.run(generator._generate(ctx))
    assert ctx.trustworthy
    assert not state.uncovered_checks(ctx)
    assert state.audited(ctx)
    assert len(seen.executions) == 1


def test_declared_route_rejected_by_checks_still_reports_contract_gap():
    from test_gradegen_qualification_gates import _generator
    ctx = qualified_context()
    ctx.trials[1].update(judge_decision=False, check_results={"finish": False}, request_satisfied=True)
    generator, seen = _generator(ctx, implementations=[], rounds=[], cases={})
    with pytest.raises(ValueError, match="contract review"):
        asyncio.run(generator._generate(ctx))
    assert not seen.implementations
    assert ctx.validation_findings[0]["kind"] == "contract_gap"


def test_contrast_preserves_validated_covers_on_admitted_case(monkeypatch):
    from unittest.mock import AsyncMock
    from src.gen.grade_gen import contrast
    from test_gradegen_contrast_refinement import _task, _gen, _context
    task = _task()
    reference = case("reference", provenance="reference", covers=[], trajectory=[])
    edits = {"near_misses": {}, "variations": [{"claim": "Correct a draft",
             "covers": ["finish/recover"], "tool_calls": [], "reply": "Done"}], "rejected": {}}
    monkeypatch.setattr(contrast.evidence, "input_identity", lambda *_: {"digest": "test"})
    monkeypatch.setattr(contrast.evidence, "reference_trial", lambda *_: reference)
    monkeypatch.setattr(contrast, "plan_edits", AsyncMock(return_value=edits))
    produced = case()
    produced.pop("covers")
    monkeypatch.setattr(contrast, "execute_contrast_case", AsyncMock(return_value=produced))
    asyncio.run(contrast.build_contrast_cases(_gen(), _context(), task))
    assert task.construction["cases"][0]["covers"] == ["finish/recover"]
