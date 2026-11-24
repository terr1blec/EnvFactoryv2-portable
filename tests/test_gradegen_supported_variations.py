"""Declared public alternatives require executed, independently verified coverage."""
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
             "trajectory": [{"name": "env_correct", "arguments": {}, "result": {"ok": True}}],
             "final_state": {"done": True}}
    value.update(updates)
    return value


def context(trials=None, routes=None):
    reference = case("reference", provenance="reference", covers=[], trajectory=[])
    return SimpleNamespace(evidence=evidence([route()] if routes is None else routes),
                           trials=[reference, *(trials or [])], audit_trials=[],
                           spec=SimpleNamespace(checks=[SimpleNamespace(id="finish")]))


def test_schema_roundtrip_and_legacy_unchanged():
    old = binding()
    assert validate_binding(old, REQUEST, tools=TOOLS) == old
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
