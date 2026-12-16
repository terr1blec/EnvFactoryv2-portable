"""Hard optional evolution keeps its lever mix without reapplying initial check floors."""
from copy import deepcopy
from dataclasses import asdict
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.gen.query_gen import design, execute, review
from src.gen.query_gen.prompts import (
    DESIGN_EVOLVE_PROMPT, DESIGN_HARD_EVOLVE_LEVERS_ADDENDUM, DESIGN_HARD_MODE_ADDENDUM,
    DESIGN_READONLY_EVOLVE_PROMPT, DESIGN_READONLY_MODE_ADDENDUM,
)
from src.gen.query_gen.query import Attempt, Event, Judge, Phase, Scenario, Task
from src.gen.query_gen.run import QueryGenConfig, QueryGenContext
from src.gen.task_contract import load_task_spec, parse_task_spec
from src.utils.decorator import ModelOutputValidationError


HARD_MIX = ("affected_set", "reconciliation", "implicit_reference")
REQUEST_ONLY = ("implicit_reference", "action_compression")
BREADTH = {"name": "breadth", "check_ids": ["resolve"]}
LITERAL = "  Resolve the exceptions; leave paid orders alone.\r\n\t"


def _levers(names=HARD_MIX):
    return [{"lever": name, "realization": "Derive the affected orders from public status and settlement history"}
            for name in names]


def _check(name, kind="state"):
    return {"id": name, "intent": f"Resolve {name} under current settlement rules", "evidence_kind": kind,
            "mistake": "Apply a stale settlement rule"}


def _raw(names=HARD_MIX):
    return {"goal": "Settle eligible orders", "rationale": "Public settlement history determines each branch",
            "levers": _levers(names),
            "checks": [_check("resolve"), _check("reconcile"), _check("keep_paid", "preservation")]}


def _child_raw(parent, names=HARD_MIX):
    raw = {key: value for key, value in asdict(parent).items() if key != "required_evidence"}
    for check in raw["checks"]:
        check.pop("kind")
    raw["checks"][0]["intent"] += " including the newly eligible branch at its documented rate"
    raw["levers"] = _levers(names)
    return raw


def _answer(raw, operator=BREADTH):
    return {"operator": deepcopy(operator), "spec": deepcopy(raw)}


def _routing(raw, *, tier="hard", readonly=False, parent_spec=None):
    context = QueryGenContext(config=None, id="hard-evolution", scenarios=[Scenario(
        narrative="Settle orders under the current policy", start_time="2026-01-01T00:00:00",
        state={"Shop": {"orders": {"o1": {"status": "late"}}}},
        phases=[Phase(id="covered", envs=["Shop"], event=Event(description="Incoming settlement request",
                      situation="The current policy applies", public_input=LITERAL))],
    )])
    context.start_turn()
    # A later pending phase must not replace the parent's covered public input.
    context.phases[0].status = "done"
    context.phases.append(Phase(id="next", event=Event(description="Future event", public_input="FUTURE INPUT")))
    context.family = {"family_id": "settlement", "variant_id": "audit" if readonly else "execute",
                      "expected_action_mode": "readonly_reply" if readonly else "mutate"}
    parent = Task(query=LITERAL, covered=["covered"], spec=parent_spec or parse_task_spec(
        _raw(), authoring=True, difficulty_tier="hard"), reference=Attempt(trajectory=[]))
    captured = []

    def clone(**kwargs):
        return SimpleNamespace(name="DesignAgent", **kwargs)

    async def stage(agent, **kwargs):
        captured.append({"instructions": agent.instructions, "prompt": kwargs["build_prompt"]()})
        return deepcopy(raw)

    config = SimpleNamespace(max_plan_calls=20)
    if tier is not None:
        config.difficulty_tier = tier
    gen = SimpleNamespace(config=config, design_agent=SimpleNamespace(clone=clone), _run_stage=stage,
                          _active_envs=lambda c: ["Shop"],
                          logger=SimpleNamespace(logger=logging.getLogger("hard-evolution-test")))
    return gen, context, parent, captured


async def test_configured_hard_evolution_rejects_request_only_breadth_child():
    parent = parse_task_spec(_raw(), authoring=True, difficulty_tier="hard")
    child = _child_raw(parent, REQUEST_ONLY)
    # This is an otherwise legal breadth child, not an invalid inheritance/operator fixture.
    standard, operator = design._child_spec(_answer(child), parent)
    assert operator == BREADTH and standard.checks[1:] == parent.checks[1:]
    with pytest.raises(ModelOutputValidationError, match="two world levers and one request lever"):
        parse_task_spec(child, authoring=True, difficulty_tier="hard")
    gen, context, task, captured = _routing(_answer(child), parent_spec=parent)
    # Only the provider transport is supplied: real evolve_design -> _child_spec -> parser.
    with pytest.raises(ModelOutputValidationError, match="two world levers and one request lever"):
        await design.evolve_design.__wrapped__(gen, context, task, headroom="4", sub_id="evolve")
    assert len(captured) == 1


@pytest.mark.parametrize("names,accepted", [
    (HARD_MIX, True), ((*HARD_MIX, "derivation"), True), ((*HARD_MIX, "action_compression"), True),
    (REQUEST_ONLY, False), ((*REQUEST_ONLY, "latent_goal"), False),
    (("affected_set", "reconciliation"), False),
    (("affected_set", "reconciliation", "derivation"), False),
    (("affected_set", "reconciliation", "derivation", "ordering"), False),
    (("affected_set", *REQUEST_ONLY), False), (("affected_set", *REQUEST_ONLY, "latent_goal"), False),
])
def test_initial_and_evolved_hard_authoring_share_the_lever_mix(names, accepted):
    parent = parse_task_spec(_raw(), authoring=True, difficulty_tier="hard")
    raw = _child_raw(parent, names)
    before = deepcopy((parent, raw))
    if accepted:
        initial = parse_task_spec(raw, authoring=True, difficulty_tier="hard")
        child, operator = design._child_spec(_answer(raw), parent, difficulty_tier="hard")
        assert child == initial and operator == BREADTH
    else:
        for parse in (lambda: parse_task_spec(raw, authoring=True, difficulty_tier="hard"),
                      lambda: design._child_spec(_answer(raw), parent, difficulty_tier="hard")):
            with pytest.raises(ModelOutputValidationError, match="two world levers and one request lever"):
                parse()
    assert (parent, raw) == before


@pytest.mark.parametrize("tier", ["standard", "hard"])
@pytest.mark.parametrize("levers,message", [
    (None, "2 to 4"), (_levers(HARD_MIX[:1]), "2 to 4"),
    (_levers((*HARD_MIX, "derivation", "ordering")), "2 to 4"),
    (_levers((*HARD_MIX, HARD_MIX[0])), "listed twice"),
    (_levers((*HARD_MIX[:2], "imaginary")), "must be one of"),
    ([*_levers()[:2], {"lever": "implicit_reference", "realization": " \t"}], "non-empty text"),
    ([*_levers()[:2], {"lever": "implicit_reference", "realization": 3}], "non-empty text"),
    ([*_levers()[:2], {"lever": "implicit_reference"}], "exactly lever and realization"),
    ([*_levers()[:2], {**_levers()[-1], "extra": "comment"}], "exactly lever and realization"),
    ([*_levers()[:2], "implicit_reference"], "exactly lever and realization"),
])
def test_generic_lever_validation_is_unchanged_for_both_authoring_layers(tier, levers, message):
    parent = parse_task_spec(_raw())
    raw = _child_raw(parent)
    raw["levers"] = deepcopy(levers)
    for parse in (lambda: parse_task_spec(raw, authoring=True, difficulty_tier=tier),
                  lambda: design._child_spec(_answer(raw), parent, difficulty_tier=tier)):
        with pytest.raises(ModelOutputValidationError, match=message):
            parse()


@pytest.mark.parametrize("tier", [None, "standard"])
def test_default_and_standard_child_keep_two_request_lever_compatibility(tier):
    parent = parse_task_spec(_raw())
    kwargs = {} if tier is None else {"difficulty_tier": tier}
    child, operator = design._child_spec(_answer(_child_raw(parent, REQUEST_ONLY)), parent, **kwargs)
    assert child.levers == _levers(REQUEST_ONLY) and operator == BREADTH
    assert child.checks[1:] == parent.checks[1:]


def test_persisted_non_authoring_keeps_legacy_fields_and_shape_without_hard_gate():
    raw = _raw(REQUEST_ONLY)
    raw["checks"] = [_check("resolve"), *[_check(f"kept_{i}", "preservation") for i in range(7)]]
    raw["checks"][0].update(kind="subgoal", evidence_kind="report", depends_on=[])
    raw["required_evidence"] = [{"legacy": "still retained"}]
    before = deepcopy(raw)
    stored = load_task_spec(raw)
    assert parse_task_spec(raw, difficulty_tier="hard") == stored
    assert len(stored.checks) == 8 and stored.checks[0].evidence_kind == "report"
    assert stored.levers == _levers(REQUEST_ONLY) and stored.required_evidence == raw["required_evidence"]
    assert raw == before


async def test_real_noop_relabelled_parent_keeps_one_state_and_three_preservations(monkeypatch):
    raw = _raw()
    raw["checks"].append(_check("keep_scope", "preservation"))
    spec = parse_task_spec(raw, authoring=True, difficulty_tier="hard")
    task = Task(spec=spec, reference=Attempt(judge=Judge(
        decision=True, request_satisfied=True, check_results={check.id: True for check in spec.checks},
    )))
    gen = SimpleNamespace(review_agent=SimpleNamespace(name="ReviewAgent"),
                          backward_judge_agent=SimpleNamespace(name="BackwardJudgeAgent"),
                          forward_judge_agent=SimpleNamespace(name="ForwardJudgeAgent"),
                          logger=SimpleNamespace(logger=logging.getLogger("hard-noop-test")))
    monkeypatch.setattr(review, "review", AsyncMock(return_value={"accepted": True, "feedback": []}))
    monkeypatch.setattr(execute, "judge_backward", AsyncMock(return_value=None))
    monkeypatch.setattr(execute, "judge_forward", AsyncMock(return_value={"decision": True, "evidence": "ok"}))
    monkeypatch.setattr(execute, "judge_noop", AsyncMock(return_value={
        "resolve": False, "reconcile": True, "keep_paid": True, "keep_scope": True,
    }))
    judged = await execute.judge_candidate(gen, SimpleNamespace(turns=[]), task)
    assert judged["accepted"] and task.construction["relabeled_preservation"] == ["reconcile"]
    parent = task.spec
    assert [check.evidence_kind for check in parent.checks] == ["state", "preservation", "preservation", "preservation"]
    child_raw = _child_raw(parent)
    with pytest.raises(ModelOutputValidationError, match="three checks including two state subgoals"):
        parse_task_spec(child_raw, authoring=True, difficulty_tier="hard", max_preservation=3)
    gen, context, task, _ = _routing(_answer(child_raw), parent_spec=parent)
    child, _ = await design.evolve_design.__wrapped__(gen, context, task, headroom="3", sub_id="relabeled")
    assert child.checks[1:] == parent.checks[1:]
    assert [check.evidence_kind for check in child.checks] == [check.evidence_kind for check in parent.checks]
    extra = _child_raw(parent)
    extra["checks"].append(_check("extra", "preservation"))
    with pytest.raises(ModelOutputValidationError, match="at most 3 preservation"):
        design._child_spec(_answer(extra, {"name": "depth", "check_ids": ["extra"]}), parent, difficulty_tier="hard")


@pytest.mark.parametrize("drift,message", [
    ("missing", "keep every parent check"), ("unnamed_intent", "keep their intent and evidence_kind"),
    ("unnamed_kind", "keep their intent and evidence_kind"), ("duplicate_id", "IDs must be unique"),
    ("breadth_extra", "breadth widens"), ("breadth_wrong_id", "breadth widens"),
    ("depth_wrong_id", "depth adds new checks"), ("extra_preservation", "at most 2 preservation"),
    ("too_many", "1-7 checks"), ("unknown_operator", "<operator> must be"),
])
def test_hard_children_keep_identity_operator_and_cap_boundaries(drift, message):
    parent = parse_task_spec(_raw())
    raw, operator = _child_raw(parent), deepcopy(BREADTH)
    if drift == "missing":
        raw["checks"].pop()
    elif drift == "unnamed_intent":
        raw["checks"][1]["intent"] = "A different unapproved duty"
    elif drift == "unnamed_kind":
        raw["checks"][1]["evidence_kind"] = "preservation"
    elif drift == "duplicate_id":
        raw["checks"][1]["id"] = "resolve"
    elif drift == "breadth_extra":
        raw["checks"].append(_check("extra"))
    elif drift == "breadth_wrong_id":
        operator["check_ids"] = ["absent"]
    elif drift == "unknown_operator":
        operator["name"] = "rewrite"
    else:
        raw = _raw()
        operator = {"name": "depth", "check_ids": ["extra"]}
        if drift == "depth_wrong_id":
            raw["checks"].append(_check("new_id"))
        elif drift == "extra_preservation":
            raw["checks"].extend([_check("extra", "preservation"), _check("extra_two", "preservation")])
            operator["check_ids"].append("extra_two")
        else:
            raw["checks"].extend(_check(f"new_{i}") for i in range(5))
            operator["check_ids"] = [f"new_{i}" for i in range(5)]
    with pytest.raises(ModelOutputValidationError, match=message):
        design._child_spec(_answer(raw, operator), parent, difficulty_tier="hard")


def test_hard_depth_can_reach_seven_checks_without_changing_parent():
    parent = parse_task_spec(_raw())
    raw = _raw()
    raw["checks"].extend(_check(f"new_{i}") for i in range(4))
    operator = {"name": "depth", "check_ids": [f"new_{i}" for i in reversed(range(4))]}
    child, parsed = design._child_spec(_answer(raw, operator), parent, difficulty_tier="hard")
    assert len(child.checks) == 7 and child.checks[:3] == parent.checks
    assert parsed["check_ids"] == sorted(operator["check_ids"])


@pytest.mark.parametrize("tier", [None, "standard", "hard"])
@pytest.mark.parametrize("readonly", [False, True])
@pytest.mark.parametrize("no_change", [False, True])
async def test_real_evolution_prompt_routing_and_covered_context(tier, readonly, no_change):
    raw = _raw(HARD_MIX if tier == "hard" else REQUEST_ONLY)
    raw["checks"][0]["intent"] += " including another eligible branch"
    response = {"no_change": "No publicly supported expansion"} if no_change else _answer(raw)
    gen, context, parent, captured = _routing(response, tier=tier, readonly=readonly)
    family, frozen = deepcopy(context.family), deepcopy(parent)
    result = await design.evolve_design.__wrapped__(gen, context, parent, headroom="4", sub_id="routing")
    if no_change:
        assert result is None
    else:
        assert result[0].levers == raw["levers"] and result[1] == BREADTH
    assert context.family == family and parent == frozen
    system, prompt = captured[0]["instructions"], captured[0]["prompt"]
    assert system == (DESIGN_READONLY_EVOLVE_PROMPT if readonly else DESIGN_EVOLVE_PROMPT)
    assert (DESIGN_HARD_EVOLVE_LEVERS_ADDENDUM in prompt) == (tier == "hard")
    assert (DESIGN_READONLY_MODE_ADDENDUM in prompt) == readonly
    assert DESIGN_HARD_MODE_ADDENDUM not in prompt
    assert "Prefer three distinct difficulty levers" in DESIGN_HARD_EVOLVE_LEVERS_ADDENDUM
    assert "at least two world levers\nand one request lever" in DESIGN_HARD_EVOLVE_LEVERS_ADDENDUM
    assert LITERAL in prompt and "FUTURE INPUT" not in prompt
    assert "# Phase Entry Event\nIncoming settlement request" in prompt
    if readonly:
        assert "ZERO WRITES" in system and "answer_facts" in system
        for mutation_mandate in ("state change the solver makes", "prefer a coupled cross-system write handoff",
                                "at least two distinct write tools"):
            assert mutation_mandate not in system + prompt


async def test_hard_readonly_routing_also_rejects_request_only_child():
    gen, context, parent, captured = _routing(_answer(_raw(REQUEST_ONLY)), readonly=True)
    with pytest.raises(ModelOutputValidationError, match="two world levers and one request lever"):
        await design.evolve_design.__wrapped__(gen, context, parent, headroom="4", sub_id="readonly")
    assert "ZERO WRITES" in captured[0]["instructions"]


@pytest.mark.parametrize("mode", ["clean", "mutation", "idempotent_write", "write_then_undo"])
async def test_accepted_hard_readonly_child_still_obeys_real_zero_write_gate(mode):
    gen, context, parent, _ = _routing(_answer(_raw()), readonly=True)
    spec, _ = await design.evolve_design.__wrapped__(gen, context, parent, headroom="4", sub_id="zero-writes")
    context.assistant_tools = [
        {"function": {"name": "Shop_list_orders", "description": "List current orders."}},
        {"function": {"name": "Shop_record_settlement", "description": "Record settlement idempotently."}},
    ]
    child = Task(spec=spec, reference=Attempt(final_state=deepcopy(context.current_turn.init_state)),
                 construction={"execution": {}, "tool_calls": [{"id": "read", "tool": "Shop_list_orders", "arguments": {}}]})
    if mode == "mutation":
        child.reference.final_state["Shop"]["orders"]["o1"]["status"] = "settled"
    elif mode == "idempotent_write":
        child.construction["tool_calls"].append({"id": "write", "tool": "Shop_record_settlement", "arguments": {}})
    elif mode == "write_then_undo":
        child.construction["execution"]["mutated_steps"] = ["write (record_settlement -> Shop)"]
    diagnostic = execute.readonly_mutation_violation(context, child)
    assert bool(diagnostic) == (mode != "clean")
    if mode == "idempotent_write":
        assert "write-capable tool calls" in diagnostic


@pytest.mark.parametrize("tier,default", [("standard", 2), ("hard", 0)])
def test_evolution_defaults_and_explicit_nonnegative_overrides_remain_unchanged(tier, default):
    assert QueryGenConfig(difficulty_tier=tier).max_task_evolve == default
    for override in (0, 1, 3):
        assert QueryGenConfig(difficulty_tier=tier, max_task_evolve=override).max_task_evolve == override
    for invalid in (-1, True, 1.5):
        with pytest.raises(ValueError, match="max_task_evolve"):
            QueryGenConfig(difficulty_tier=tier, max_task_evolve=invalid)
