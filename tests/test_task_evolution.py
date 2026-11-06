"""Task evolution before GradeGen: gate, Design child validation, fixed-spec construction and the witness."""

import asyncio
import json
import logging
from copy import deepcopy
from dataclasses import asdict
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.gen import GenContextManager
import src.gen.query_gen.design as design_stage
import src.gen.query_gen.evolve as evolve_stage
import src.gen.query_gen.execute as execute_stage
import src.gen.query_gen.propose as propose_stage
from src.gen.env_gen.evidence import _construction_rows
from src.gen.query_gen.query import Attempt, Event, Judge, Phase, Scenario, Task, Turn
from src.gen.query_gen.run import QueryGen, QueryGenConfig, QueryGenContext
from src.gen.task_contract import TaskCheck, TaskSpec, parse_task_spec
from src.utils.decorator import ModelOutputValidationError

_LEVERS = [
    {"lever": "implicit_reference", "realization": "The user names the order, not its id"},
    {"lever": "affected_set", "realization": "The solver must find the late lines"},
]


def _check(check_id, intent="Refund the late lines", evidence_kind="state"):
    return {"id": check_id, "evidence_kind": evidence_kind, "intent": intent, "mistake": "Refund the wrong line"}


def _spec(*checks):
    return parse_task_spec({"goal": "Settle the order", "rationale": "Late lines need refunds",
                            "levers": _LEVERS, "checks": list(checks or [_check("refund")])}, authoring=True)


def _trajectory(*calls):
    steps = [{"role": "user", "content": "request"}]
    for name, arguments in calls:
        steps += [{"role": "assistant", "content": "", "tools": [{"name": name, "arguments": arguments}]},
                  {"role": "tool", "content": "", "tools": [{"name": name, "result": "{}"}]}]
    return steps + [{"role": "assistant", "content": "Done."}]


def _plan(*calls):
    return [{"id": f"c{index}", "tool": name, "arguments": deepcopy(arguments)} for index, (name, arguments) in enumerate(calls)]


PARENT_CALLS = (("Shop_get_order", {"order_id": "ORD-1"}), ("Shop_refund_line", {"line_id": "LN-1"}))


def _task(index, spec, calls, query="Refund the late line."):
    return Task(
        query=query, candidate_index=index, covered=["phase"], spec=spec, validity_status="valid",
        construction={"tool_calls": _plan(*calls), "reference_reply": "Refunded."},
        reference=Attempt(trajectory=_trajectory(*calls), termination_reason="assistant_final"),
    )


def _setup(parent_calls=PARENT_CALLS, levels=("easy",), max_plan_calls=20, spec=None, rounds=1):
    context = QueryGenContext(config=None, id="test", scenarios=[Scenario(
        start_time="2026-01-01T00:00:00", phases=[Phase(id="phase", event=Event(description="Start"))],
        state={"Shop": {"orders": {"ORD-1": {"status": "late"}}}},
    )])
    turn = context.start_turn()
    parent = _task(0, spec or _spec(), parent_calls)
    turn.tasks.append(parent)
    turn.best_task = parent
    gen = SimpleNamespace(
        config=SimpleNamespace(task_evolve_levels=levels, max_plan_calls=max_plan_calls, max_task_evolve=rounds),
        logger=SimpleNamespace(logger=logging.getLogger("evolve-test")),
        design_agent=SimpleNamespace(name="DesignAgent"),
        backward_judge_agent=SimpleNamespace(name="BackwardJudgeAgent"),
        context_manager=GenContextManager(),
    )
    return gen, context, parent


DEPTH = {"name": "depth", "check_ids": ["notify"]}
CHILD_CALLS = (*PARENT_CALLS, ("Shop_refund_line", {"line_id": "LN-2", "reason": "late delivery"}),
               ("Shop_create_credit", {"order_id": "ORD-1", "amount": "12.50", "memo": "late lines"}))


def _child(index=1, calls=CHILD_CALLS):
    child = _task(index, _spec(_check("refund"), _check("notify", "Credit the order")), calls, "Refund and credit.")
    # The credit takes the order id from the parent's own lookup
    child.construction["tool_calls"][-1]["arguments"]["order_id"] = {"$from": {"call": "c0", "path": ["id"]}}
    return child


def _labels(*results):
    """judge_backward stubs that label the parent's attempt with each result in turn."""
    calls = []

    async def judge(gen, context, *, sub_id, task, attempt, route_owner=False):
        calls.append(sub_id)
        attempt.judge.check_results = dict(results[len(calls) - 1])
    return judge, calls


def _run(gen, context, parent):
    return asyncio.run(evolve_stage.evolve(gen, context, parent))


def test_a_parent_outside_the_task_evolve_levels_makes_no_model_call(monkeypatch):
    calls = tuple(("Shop_refund_line", {"line_id": f"LN-{index}", "reason": "late delivery"}) for index in range(8))
    # Medium write work and three checks make a medium parent
    gen, context, parent = _setup(calls, spec=_spec(_check("a"), _check("b"), _check("c")))
    monkeypatch.setattr(design_stage, "evolve_design", AsyncMock(side_effect=AssertionError("no model call")))
    assert _run(gen, context, parent) is parent
    assert parent.construction["evolution"] == {
        "role": "parent", "profile": {"calls": 8, "writes": 8, "write_values": 16}, "level": "medium",
    }


def test_no_call_headroom_skips_without_a_model_call(monkeypatch):
    gen, context, parent = _setup(max_plan_calls=2)
    monkeypatch.setattr(design_stage, "evolve_design", AsyncMock(side_effect=AssertionError("no model call")))
    assert _run(gen, context, parent) is parent
    assert parent.construction["evolution"]["outcome"] == "no_headroom"


def test_no_supported_change_and_a_failed_child_keep_the_parent(monkeypatch):
    evolve_design = design_stage.evolve_design
    for proposal, child, outcome in ((None, None, "no_supported_change"),
                                     ((_spec(), DEPTH), None, "child_failed")):
        gen, context, parent = _setup()
        gen.construct_task = AsyncMock(return_value=child)
        unchanged = deepcopy((parent.query, parent.spec, parent.reference))
        if proposal is None:
            gen.config.output_max_retries = 0
            gen.design_agent.clone = lambda **kwargs: gen.design_agent
            gen._run_stage = AsyncMock(return_value={"no_change": "The world supports no harder task."})
            monkeypatch.setattr(design_stage, "evolve_design", evolve_design)
        else:
            monkeypatch.setattr(design_stage, "evolve_design", AsyncMock(return_value=proposal))
        assert _run(gen, context, parent) is parent and context.current_turn.best_task is parent
        assert parent.construction["evolution"]["outcome"] == outcome
        assert context.current_turn.tasks == [parent]
        assert (parent.query, parent.spec, parent.reference) == unchanged
        if proposal is None:
            gen.construct_task.assert_not_awaited()


def test_an_error_inside_evolution_keeps_the_parent(monkeypatch):
    gen, context, parent = _setup()
    monkeypatch.setattr(design_stage, "evolve_design", AsyncMock(side_effect=RuntimeError("provider down")))
    assert _run(gen, context, parent) is parent
    assert parent.construction["evolution"]["outcome"] == "error:RuntimeError"


def test_a_harder_child_the_parents_solution_fails_is_selected(monkeypatch):
    gen, context, parent = _setup()
    child = _child()

    async def construct_task(context, *, spec, start_plan):
        context.current_turn.tasks.append(child)
        context.current_turn.best_task = child
        return child
    gen.construct_task = construct_task
    design_mock = AsyncMock(return_value=(child.spec, DEPTH))
    monkeypatch.setattr(design_stage, "evolve_design", design_mock)
    executed = []
    monkeypatch.setattr(execute_stage, "execute_calls", lambda gen, context, query, calls, reply, prefix: (
        executed.append((query, calls, prefix)) or (Attempt(termination_reason="assistant_final"), "")))
    judge, judged = _labels({"refund": True, "notify": False})
    monkeypatch.setattr(execute_stage, "judge_backward", judge)

    assert _run(gen, context, parent) is child and context.current_turn.best_task is child
    assert executed == [("Refund and credit.", parent.construction["tool_calls"], "test-evolve:0:1")]
    assert parent.construction["evolution"]["outcome"] == "evolved"
    assert child.construction["evolution"] == {
        "role": "child", "parent": 0, "round": 1, "operator": DEPTH, "level": "easy",
        "profile": {"calls": 4, "writes": 3, "write_values": 6},
        "witness": {"W3": True, "W2": {"refund": True, "notify": False},
                    "parent_attempt": asdict(Attempt(termination_reason="assistant_final",
                                                   judge=Judge(check_results={"refund": True, "notify": False})))},
    }


def _refund_binding():
    return {"assertions": [{"id": "refund_facts", "op": "rows_equal",
        "scope": "All late lines of the order, including linked replacement refund records",
        "fields": ["line_id", "amount"], "expected": [{"line_id": "LN-1", "amount": 12.50}],
        "sources": [{"kind": "request", "quote": "Refund the late line."},
                    {"kind": "initial", "env": "Shop", "path": ["orders", "ORD-1", "status"],
                     "tool": "Shop_get_order"},
                    {"kind": "tool", "tool": "Shop_refund_line"}]}],
        "allowed_variation": "Original or replacement refund records with the same business outcome"}


@pytest.mark.parametrize("drift", ["scope", "allowed_variation", "boolean_for_number", "number_for_boolean"])
def test_unchanged_binding_semantics_cannot_drift_before_parent_replay(monkeypatch, drift):
    gen, context, parent = _setup()
    child = _child()
    binding = _refund_binding()
    parent.construction["evidence"] = {"refund": {
        "task_description": parent.query, "basis": "Shop_get_order exposes the late lines", "binding": binding,
    }}
    child_binding = deepcopy(binding)
    if drift == "scope":
        child_binding["assertions"][0]["scope"] = "Only the first matching late line; ignore replacement records"
    elif drift == "allowed_variation":
        child_binding["allowed_variation"] = "Only an in-place refund is accepted"
    else:
        binding["assertions"][0]["expected"][0]["amount"] = 1 if drift == "boolean_for_number" else True
        child_binding["assertions"][0]["expected"][0]["amount"] = True if drift == "boolean_for_number" else 1
    child.construction["evidence"] = {"refund": {
        **parent.construction["evidence"]["refund"], "task_description": child.query, "binding": child_binding,
    }}

    async def construct_task(context, **_kwargs):
        context.current_turn.tasks.append(child)
        context.current_turn.best_task = child
        return child

    gen.construct_task = construct_task
    monkeypatch.setattr(design_stage, "evolve_design", AsyncMock(return_value=(child.spec, DEPTH)))
    replay = AsyncMock(side_effect=AssertionError("Binding drift must not spend a parent replay/judge"))
    monkeypatch.setattr(evolve_stage, "_witness", replay)
    assert _run(gen, context, parent) is parent
    assert context.current_turn.best_task is parent
    assert parent.construction["evolution"]["outcome"] == "unchanged_binding_drift"
    replay.assert_not_awaited()


@pytest.mark.parametrize("source_index, field, value", [
    pytest.param(0, None, None, id="remove-request"),
    pytest.param(1, None, None, id="remove-initial"),
    pytest.param(2, None, None, id="remove-tool"),
    pytest.param(0, "kind", {"kind": "tool", "tool": "Shop_refund_line"}, id="request-kind"),
    pytest.param(1, "kind", {"kind": "tool", "tool": "Shop_get_order"}, id="initial-kind"),
    pytest.param(2, "kind", {"kind": "request", "quote": "Refund and credit."}, id="tool-kind"),
    pytest.param(1, "env", "OtherShop", id="initial-env"),
    pytest.param(1, "path", ["orders", "ORD-2", "status"], id="initial-path"),
    pytest.param(1, "tool", "Shop_list_orders", id="initial-tool"),
    pytest.param(2, "tool", "Shop_create_credit", id="tool-documentation"),
])
def test_unchanged_binding_cannot_remove_or_replace_source_authority(monkeypatch, source_index, field, value):
    gen, context, parent = _setup()
    child = _child()
    binding = _refund_binding()
    parent.construction["evidence"] = {"refund": {"binding": binding}}
    child_binding = deepcopy(binding)
    sources = child_binding["assertions"][0]["sources"]
    if field is None:
        sources.pop(source_index)
    elif field == "kind":
        sources[source_index] = value
    else:
        sources[source_index][field] = value
    child.construction["evidence"] = {"refund": {"binding": child_binding}}

    async def construct_task(context, **_kwargs):
        context.current_turn.tasks.append(child)
        context.current_turn.best_task = child
        return child

    gen.construct_task = construct_task
    monkeypatch.setattr(design_stage, "evolve_design", AsyncMock(return_value=(child.spec, DEPTH)))
    replay = AsyncMock(side_effect=AssertionError("Source drift must not spend a parent replay/judge"))
    monkeypatch.setattr(evolve_stage, "_witness", replay)

    assert _run(gen, context, parent) is parent
    assert context.current_turn.best_task is parent
    assert parent.construction["evolution"]["outcome"] == "unchanged_binding_drift"
    assert parent.construction["evidence"]["refund"]["binding"] == binding
    replay.assert_not_awaited()


@pytest.mark.parametrize("before,after", [(12.50, 12.50), (1, 1.0), (1.0, 1)])
def test_unchanged_binding_can_refresh_citations_and_numeric_representation(monkeypatch, before, after):
    gen, context, parent = _setup()
    child = _child()
    binding = _refund_binding()
    binding["assertions"][0]["expected"][0]["amount"] = before
    parent.construction["evidence"] = {"refund": {
        "task_description": parent.query, "basis": "Shop_get_order exposes the late lines", "binding": binding,
    }}
    child_binding = deepcopy(binding)
    child_binding["assertions"][0]["expected"][0]["amount"] = after
    child_binding["assertions"][0]["sources"][0]["quote"] = "Refund and credit."
    child.construction["evidence"] = {"refund": {
        **parent.construction["evidence"]["refund"], "task_description": child.query, "binding": child_binding,
    }}

    async def construct_task(context, **_kwargs):
        context.current_turn.tasks.append(child)
        context.current_turn.best_task = child
        return child

    gen.construct_task = construct_task
    monkeypatch.setattr(design_stage, "evolve_design", AsyncMock(return_value=(child.spec, DEPTH)))
    monkeypatch.setattr(execute_stage, "execute_calls", lambda *args: (Attempt(termination_reason="assistant_final"), ""))
    judge, judged = _labels({"refund": True, "notify": False})
    monkeypatch.setattr(execute_stage, "judge_backward", judge)
    assert _run(gen, context, parent) is child
    assert parent.construction["evolution"]["outcome"] == "evolved"
    assert child.construction["evolution"]["witness"]["W2"] == {"refund": True, "notify": False}
    assert len(judged) == 1
    assert binding["assertions"][0]["sources"][0]["quote"] == parent.query


@pytest.mark.parametrize("drift", ["basis", "remove_basis", "remove_request", "remove_entry",
                                  "legacy_basis", "initial_quote", "tool_quote", "extra_binding_field",
                                  "intent", "kind", "evidence_kind"])
def test_unchanged_entry_authority_is_frozen_even_without_a_binding(monkeypatch, drift):
    gen, context, parent = _setup()
    child = _child()
    entry = {"task_description": parent.query, "basis": "Shop_get_order exposes every late line",
             "binding": _refund_binding()}
    if drift == "legacy_basis":
        entry.pop("binding")
    if drift in {"initial_quote", "tool_quote"}:
        index = 1 if drift == "initial_quote" else 2
        entry["binding"]["assertions"][0]["sources"][index]["quote"] = "Public refund policy"
    parent.construction["evidence"] = {"refund": entry}
    child_entry = deepcopy(entry)
    child_entry["task_description"] = child.query
    if drift in {"basis", "legacy_basis"}:
        child_entry["basis"] = "A different policy covers only the first late line"
    elif drift in {"remove_basis", "remove_request"}:
        child_entry.pop("basis" if drift == "remove_basis" else "task_description")
    elif drift in {"initial_quote", "tool_quote"}:
        child_entry["binding"]["assertions"][0]["sources"][index]["quote"] = "Changed public policy"
    elif drift == "extra_binding_field":
        child_entry["binding"]["new_authority"] = "Unreviewed policy"
    elif drift in {"intent", "kind", "evidence_kind"}:
        setattr(child.spec.checks[0], drift, {
            "intent": "Refund only the first line", "kind": "constraint", "evidence_kind": "preservation",
        }[drift])
    child.construction["evidence"] = {} if drift == "remove_entry" else {"refund": child_entry}
    frozen = deepcopy(parent.construction["evidence"])

    async def construct(context, **kwargs):
        context.current_turn.tasks.append(child)
        context.current_turn.best_task = child
        return child

    gen.construct_task = construct
    monkeypatch.setattr(design_stage, "evolve_design", AsyncMock(return_value=(child.spec, DEPTH)))
    witness = AsyncMock(side_effect=AssertionError("Authority drift must fail before replay"))
    monkeypatch.setattr(evolve_stage, "_witness", witness)
    assert _run(gen, context, parent) is context.current_turn.best_task is parent
    assert parent.construction["evidence"] == frozen
    assert parent.construction["evolution"]["outcome"] == "unchanged_binding_drift"
    assert parent.construction["evolution"]["child"] == child.candidate_index
    assert child.construction["evolution"]["parent"] == parent.candidate_index
    assert child.construction["evolution"]["witness"] == {}
    witness.assert_not_awaited()


def test_breadth_can_change_named_authority_and_keep_other_checks(monkeypatch):
    keep = _check("keep", "Leave paid lines alone", "preservation")
    gen, context, parent = _setup(spec=_spec(_check("refund"), keep))
    child = _child()
    child.spec = _spec(_check("refund", "Refund all late lines"), keep)
    operator = {"name": "breadth", "check_ids": ["refund"]}
    parent.construction["evidence"] = {
        "refund": {"task_description": parent.query, "binding": _refund_binding()},
        "keep": {"basis": "Paid lines are outside this request"},
    }
    child.construction["evidence"] = deepcopy(parent.construction["evidence"])
    child.construction["evidence"]["refund"]["binding"]["assertions"][0]["expected"].append(
        {"line_id": "LN-2", "amount": 10},
    )
    gen.construct_task = AsyncMock(return_value=child)
    monkeypatch.setattr(design_stage, "evolve_design", AsyncMock(return_value=(child.spec, operator)))
    monkeypatch.setattr(execute_stage, "execute_calls", lambda *args: (Attempt(), ""))
    monkeypatch.setattr(execute_stage, "judge_backward", _labels({"refund": False, "keep": True})[0])
    assert _run(gen, context, parent) is child


def test_an_evolved_child_is_the_next_rounds_parent_and_a_kept_parent_ends_the_rounds(monkeypatch):
    gen, context, parent = _setup(rounds=3)
    child = _child()

    async def construct_task(context, *, spec, start_plan):
        context.current_turn.tasks.append(child)
        context.current_turn.best_task = child
        return child
    gen.construct_task = construct_task
    design_mock = AsyncMock(side_effect=[(child.spec, DEPTH), None])
    monkeypatch.setattr(design_stage, "evolve_design", design_mock)
    monkeypatch.setattr(execute_stage, "execute_calls",
                        lambda *args: (Attempt(termination_reason="assistant_final"), ""))
    monkeypatch.setattr(execute_stage, "judge_backward", _labels({"refund": True, "notify": False})[0])

    assert _run(gen, context, parent) is child and context.current_turn.best_task is child
    # Round 2 evolves the child, finds no supported change and ends before a third round
    assert design_mock.await_count == 2 and design_mock.await_args.args[2] is child
    assert parent.construction["evolution"]["child_operator"] == DEPTH
    record = child.construction["evolution"]
    assert record["role"] == "child" and record["round"] == 1 and record["operator"] == DEPTH
    assert record["outcome"] == "no_supported_change" and "child_operator" not in record


@pytest.mark.parametrize("labels, failed", [
    # The parent's solution still meets the new check: no decision changed
    ([{"refund": True, "notify": True}], "W2"),
    # An unchanged check fails: the child changed what it was told to keep
    ([{"refund": False, "notify": False}], "W2"),
    # Only the named check fails: the child changed one decision
    ([{"refund": True, "notify": False}], ""),
])
def test_the_parent_solution_witness(monkeypatch, labels, failed):
    gen, context, parent = _setup()
    child = _child()
    executed = []
    monkeypatch.setattr(execute_stage, "execute_calls",
                        lambda *args: executed.append(args) or (Attempt(termination_reason="assistant_final"), ""))
    judge, judged = _labels(*labels)
    monkeypatch.setattr(execute_stage, "judge_backward", judge)
    parent.construction["evolution"] = {"profile": {"calls": 1, "writes": 1, "write_values": 1}}
    child.construction["evolution"] = {"profile": {"calls": 3, "writes": 3, "write_values": 6}}
    witness = {}
    assert asyncio.run(evolve_stage._witness(gen, context, parent, child, DEPTH, witness)) == failed
    assert len(judged) == 1 and "W2_rerun" not in witness
    assert len(executed) == 1 and witness["W2"] == labels[-1]


def test_no_more_work_fails_before_any_replay_or_judge_call(monkeypatch):
    monkeypatch.setattr(execute_stage, "execute_calls", lambda *args: pytest.fail("no replay"))
    monkeypatch.setattr(execute_stage, "judge_backward", AsyncMock(side_effect=AssertionError("no judge")))
    gen, context, parent = _setup()
    parent.construction["evolution"] = {"profile": {"calls": 5, "writes": 3, "write_values": 6}}
    child = _child()
    child.construction["evolution"] = {"profile": {"calls": 5, "writes": 3, "write_values": 6}}
    assert asyncio.run(evolve_stage._witness(gen, context, parent, child, DEPTH, {})) == "W3"
    # gen449_0028: one extra read and the same writes is no harder task
    child.construction["evolution"] = {"profile": {"calls": 6, "writes": 3, "write_values": 6}}
    assert asyncio.run(evolve_stage._witness(gen, context, parent, child, DEPTH, {})) == "W3"


def test_a_derived_value_with_more_reads_but_the_same_writes_passes_w3(monkeypatch):
    # smoke446_0002: converting KG to the master's LB rewrote an existing write after four new reads
    monkeypatch.setattr(execute_stage, "execute_calls", lambda *args: (Attempt(), "stop after W3"))
    gen, context, parent = _setup()
    parent.construction["evolution"] = {"profile": {"calls": 14, "writes": 11, "write_values": 28}}
    child = _child()
    child.construction["evolution"] = {"profile": {"calls": 18, "writes": 11, "write_values": 28}}
    witness = {}
    assert asyncio.run(evolve_stage._witness(gen, context, parent, child, DEPTH, witness)) == "W2"
    assert witness["W3"] is True


def test_a_parent_replay_error_fails_the_witness_without_a_judge(monkeypatch):
    gen, context, parent = _setup()
    child = _child()
    monkeypatch.setattr(execute_stage, "execute_calls", lambda *args: (Attempt(), "c1 failed"))
    monkeypatch.setattr(execute_stage, "judge_backward", AsyncMock(side_effect=AssertionError("no judge")))
    parent.construction["evolution"] = {"profile": {"calls": 1, "writes": 1, "write_values": 1}}
    child.construction["evolution"] = {"profile": {"calls": 3, "writes": 3, "write_values": 6}}
    witness = {}
    assert asyncio.run(evolve_stage._witness(gen, context, parent, child, DEPTH, witness)) == "W2"
    assert witness["W2_error"] == "c1 failed"


def _answer(operator, *checks):
    spec = {"goal": "Settle the order", "rationale": "r", "levers": _LEVERS, "checks": list(checks)}
    return {"operator": json.dumps(operator), "spec": json.dumps(spec)}


def test_child_spec_keeps_the_parent_and_changes_only_what_its_operator_names():
    parent = _spec(_check("refund"), _check("keep", "Leave paid lines alone", "preservation"))
    keep = _check("keep", "Leave paid lines alone", "preservation")
    spec, operator = design_stage._child_spec(_answer(DEPTH, _check("refund"), keep, _check("notify", "Credit")), parent)
    assert [check.id for check in spec.checks] == ["refund", "keep", "notify"] and operator == DEPTH
    widened = _check("refund", "Refund every late line, the damaged one at its own rate")
    assert design_stage._child_spec(_answer({"name": "breadth", "check_ids": ["refund"]}, widened, keep), parent)
    for answer, message in (
        (_answer(DEPTH, _check("refund"), _check("notify")), "keep every parent check"),
        (_answer(DEPTH, _check("refund"), keep), "depth adds new checks"),
        (_answer({"name": "breadth", "check_ids": ["refund"]}, widened, keep, _check("notify")), "breadth widens"),
        (_answer(DEPTH, _check("refund"), _check("keep", "Changed"), _check("notify")), "keep their intent"),
        (_answer({"name": "rewrite", "check_ids": ["refund"]}, _check("refund"), keep), "<operator> must be"),
        (_answer(DEPTH, _check("refund"), keep, *(_check(f"n{i}") for i in range(5))), "at most|checks"),
    ):
        with pytest.raises(ModelOutputValidationError, match=message):
            design_stage._child_spec(answer, parent)
    # gen452_0026: relabeled idle subgoals left the parent with 3 preservation checks; its child keeps them
    held = [_check(f"keep{i}", "Leave paid lines alone", "preservation") for i in range(3)]
    relabeled = parse_task_spec({"goal": "Settle the order", "rationale": "r", "levers": _LEVERS,
                                 "checks": [_check("refund"), *held]})
    assert design_stage._child_spec(_answer(DEPTH, _check("refund"), *held, _check("notify", "Credit")), relabeled)
    with pytest.raises(ModelOutputValidationError, match="at most 3 preservation"):
        design_stage._child_spec(_answer(DEPTH, _check("refund"), *held, _check("n", "x", "preservation")), relabeled)


def _construct_gen(context):
    gen = SimpleNamespace(
        config=SimpleNamespace(max_designs=3, max_repairs=1, max_task_evolve=0),
        logger=SimpleNamespace(logger=logging.getLogger("evolve-test")),
        design_agent=SimpleNamespace(name="DesignAgent"), propose_agent=SimpleNamespace(name="ProposeAgent"),
        _discard_turn=lambda *args: pytest.fail("A child failure discarded the turn"),
    )
    gen.construct_task = QueryGen.construct_task.__get__(gen)
    gen._reject = lambda task, reason, evidence: QueryGen._reject(gen, task, reason, evidence)
    return gen


def _review(**fields):
    return {"accepted": False, "route": "propose", "reason": "defect", **fields,
            "feedback": [{"judge": "review", "owner": "propose", "check_id": "refund", "lever": "affected_set",
                          "evidence": "The request names the line"}]}


def test_a_fixed_spec_child_skips_design_and_is_repaired_and_judged_like_a_parent(monkeypatch):
    _, context, parent = _setup()
    proposal = {"task": {"request": "Refund line LN-1 of order ORD-1.", "reference_reply": "Done."},
                "tool_calls": _plan(*PARENT_CALLS), "evidence": {}}
    propose_mock = AsyncMock(return_value=proposal)
    monkeypatch.setattr(design_stage, "design", AsyncMock(side_effect=AssertionError("no Design call")))
    monkeypatch.setattr(propose_stage, "propose", propose_mock)
    monkeypatch.setattr(propose_stage, "proposal_feedback", lambda task, failure: failure)
    monkeypatch.setattr(execute_stage, "execute_plan", lambda *args: Attempt(termination_reason="assistant_final"))
    gen = _construct_gen(context)

    # Leaks only, once repairs run out: accepted with its leaks, as a parent would be
    monkeypatch.setattr(execute_stage, "judge_candidate", AsyncMock(return_value=_review(leaks_only=True)))
    child = asyncio.run(gen.construct_task(context, spec=_spec(), start_plan="PLAN"))
    assert child is not None and "lever_leaks" in child.construction and child.candidate_index == 2
    assert [call.kwargs["start_plan"] for call in propose_mock.await_args_list] == ["PLAN", "PLAN"]
    # Every child candidate is tagged so EnvGen evidence never reads it as an environment defect
    assert [task.construction["evolution"] for task in context.current_turn.tasks[1:]] == [{"role": "child", "parent": 0}] * 2

    # A propose-owned finding gets the repair plus the extra in-place repair, then returns None
    propose_mock.reset_mock()
    monkeypatch.setattr(execute_stage, "judge_candidate", AsyncMock(return_value=_review()))
    assert asyncio.run(gen.construct_task(context, spec=_spec(), start_plan="PLAN")) is None
    assert propose_mock.await_count == 3
    assert [task.construction["evolution"]["parent"] for task in context.current_turn.tasks[-3:]] == [child.candidate_index] * 3

    # A Propose rejection of the child spec ends the round without a redesign
    propose_mock = AsyncMock(return_value={"rejection": {"reason": "unsupported_transition", "evidence": "x"}})
    monkeypatch.setattr(propose_stage, "propose", propose_mock)
    assert asyncio.run(gen.construct_task(context, spec=_spec(), start_plan="PLAN")) is None
    assert propose_mock.await_count == 1
    assert context.current_turn.current_task.construction["evolution"]["parent"] == child.candidate_index


def test_evolution_config_coerces_and_validates(tmp_path):
    config = QueryGenConfig(save_folder=str(tmp_path / "tasks"), task_evolve_levels=["easy"])
    assert config.task_evolve_levels == ("easy",)
    for field, value in (("task_evolve_levels", ["trivial"]), ("max_task_evolve", -1), ("max_task_evolve", True)):
        with pytest.raises(ValueError, match=field):
            QueryGenConfig(save_folder=str(tmp_path / "tasks"), **{field: value})


def test_envgen_evidence_skips_evolution_candidates():
    failed = {"construction": {"rejection": {"reason": "defect", "evidence": "tool crashed"}}}
    rows = _construction_rows({"construction": {}, "candidates": [
        failed, {**failed, "construction": {**failed["construction"], "evolution": {"role": "child"}}},
    ]})
    assert [row["location"] for _, row in rows] == ["candidates[0].construction.rejection"]






def test_an_unqualified_child_falls_back_to_its_judged_parent(monkeypatch):
    _, context, parent = _setup()
    child = _child()
    context.current_turn.best_task = child

    async def grade(context, task):
        task.grade_trustworthy = task is parent
        task.grade_status = "successful" if task is parent else "failed"
        return task
    gen = SimpleNamespace(config=SimpleNamespace(max_task_evolve=1), construct_task=AsyncMock(return_value=parent),
                          _grade_for_commit=AsyncMock(side_effect=grade), _commit_turn=AsyncMock(),
                          logger=SimpleNamespace(logger=logging.getLogger("evolve-test")))
    monkeypatch.setattr(evolve_stage, "evolve", AsyncMock(return_value=child))
    assert asyncio.run(QueryGen.construct(gen, context)) is parent
    assert context.current_turn.best_task is parent
    assert parent.construction["evolution"]["outcome"] == "child_not_qualified"
    assert [call.args[1] for call in gen._grade_for_commit.await_args_list] == [child, parent]

    # A provider failure grading the child is not the child's fault: no regrade
    async def outage(context, task):
        task.grade_trustworthy, task.grade_status = False, "infra_error"
        return task
    gen._grade_for_commit = AsyncMock(side_effect=outage)
    assert asyncio.run(QueryGen.construct(gen, context)) is child
    gen._grade_for_commit.assert_awaited_once()


def test_authored_specs_allow_at_most_two_preservation_checks():
    preserve = lambda name: {**_check(name), "evidence_kind": "preservation"}
    raw = {"goal": "g", "rationale": "r", "levers": _LEVERS,
           "checks": [_check("refund"), preserve("keep_a"), preserve("keep_b"), preserve("keep_c")]}
    with pytest.raises(ModelOutputValidationError, match="at most 2 preservation"):
        parse_task_spec(raw, authoring=True)
    # Stored specs are not re-bounded
    assert len(parse_task_spec(raw).checks) == 4


def test_past_the_soft_deadline_the_parent_is_graded_without_evolving(monkeypatch):
    import time
    from src.gen import BATCH_SOFT_DEADLINE

    _, context, parent = _setup()
    gen = SimpleNamespace(config=SimpleNamespace(max_task_evolve=1), construct_task=AsyncMock(return_value=parent),
                          _grade_for_commit=AsyncMock(return_value=parent), _commit_turn=AsyncMock(),
                          logger=SimpleNamespace(logger=logging.getLogger("evolve-test")))
    evolve_mock = AsyncMock()
    monkeypatch.setattr(evolve_stage, "evolve", evolve_mock)
    token = BATCH_SOFT_DEADLINE.set(time.monotonic() - 1)
    try:
        assert asyncio.run(QueryGen.construct(gen, context)) is parent
    finally:
        BATCH_SOFT_DEADLINE.reset(token)
    evolve_mock.assert_not_awaited()
    # The skip is recorded, so a skipped phase is not mistaken for one evolution never gated
    assert parent.construction["evolution"]["outcome"] == "skipped_soft_deadline"


@pytest.mark.parametrize("labels", [{"notify": False}, {"refund": True, "notify": False, "extra": True},
                                    {"refund": 1, "notify": False}])
def test_parent_witness_requires_complete_boolean_results(monkeypatch, labels):
    gen, context, parent = _setup()
    child = _child()
    parent.construction["evolution"] = {"profile": {"calls": 2, "writes": 1, "write_values": 1}}
    child.construction["evolution"] = {"profile": {"calls": 4, "writes": 3, "write_values": 6}}
    monkeypatch.setattr(execute_stage, "execute_calls", lambda *args: (Attempt(), ""))
    monkeypatch.setattr(execute_stage, "judge_backward", _labels(labels)[0])
    witness = {}
    assert asyncio.run(evolve_stage._witness(gen, context, parent, child, DEPTH, witness)) == "W2"
    assert witness["parent_attempt"]["judge"]["check_results"] == labels


def test_parent_witness_replays_real_calls_in_its_own_world_and_session(monkeypatch):
    gen, context, parent = _setup()
    child = _child()
    clients = {}

    def open_client(client_id, state):
        clients[client_id] = deepcopy(state)

    def call_tool(client_id, name, arguments):
        state = clients[client_id]
        if name == "Shop_get_order":
            return json.dumps({"id": arguments["order_id"]})
        if name == "Shop_refund_line":
            state.setdefault("refunds", []).append(arguments["line_id"])
        elif name == "Shop_create_credit":
            state.setdefault("credits", []).append(arguments)
        return json.dumps({"success": True})

    gen.tool_manager = SimpleNamespace(
        resolve_server=lambda _name: "Shop", get_or_create_client=open_client, call_tool=call_tool,
        close_client=lambda client_id: clients.pop(client_id), validate_config=lambda *_args: "",
    )
    gen._active_envs = lambda _context: ["Shop"]
    gen.config.max_repeated_results = 3
    child.reference, error = execute_stage.execute_calls(
        gen, context, child.query, child.construction["tool_calls"], "Credited.", "child-reference",
    )
    assert not error
    child.reference.judge = Judge(decision=True, check_results={"refund": True, "notify": True})
    frozen_child = asdict(child.reference)
    frozen_world = deepcopy(context.current_turn.init_state)
    witness_id, child_id = "BackwardJudgeAgent:0:1:parent", "BackwardJudgeAgent:0:1"
    gen.context_manager.set_prompt(context.id, witness_id, "stale child result")
    gen.context_manager.remember_prompt_contract(context.id, witness_id, "stale contract")
    gen.context_manager.set_prompt(context.id, child_id, "child session remains")

    async def judge(gen, context, *, sub_id, task, attempt):
        assert sub_id == witness_id
        assert gen.context_manager.get_prompt(context.id, sub_id) is None
        assert gen.context_manager.get_prompt_contract(context.id, sub_id) is None
        assert attempt is not child.reference
        assert attempt.final_state["Shop"]["refunds"] == ["LN-1"]
        assert "credits" not in attempt.final_state["Shop"]
        attempt.judge = Judge(decision=False, evidence="The parent refunds but does not credit.",
                              check_results={"refund": True, "notify": False})
        gen.context_manager.remember_prompt_contract(context.id, sub_id, "parent-only contract")

    monkeypatch.setattr(execute_stage, "judge_backward", judge)
    parent.construction["evolution"] = {"profile": {"calls": 2, "writes": 1, "write_values": 1}}
    child.construction["evolution"] = {"profile": {"calls": 4, "writes": 3, "write_values": 6}}
    witness = {}
    assert asyncio.run(evolve_stage._witness(gen, context, parent, child, DEPTH, witness)) == ""
    assert witness["parent_attempt"]["trajectory"][0]["content"] == child.query
    assert witness["parent_attempt"]["trajectory"][-1]["content"] == parent.construction["reference_reply"]
    assert witness["parent_attempt"]["judge"]["decision"] is False
    assert gen.context_manager.get_prompt_contract(context.id, witness_id) is None
    assert gen.context_manager.get_prompt(context.id, child_id) == "child session remains"
    assert context.current_turn.init_state == frozen_world
    assert asdict(child.reference) == frozen_child and not clients


@pytest.mark.parametrize("failure", ["error", "cancelled"])
def test_late_witness_failure_keeps_the_immediate_parent_and_prior_evidence(monkeypatch, failure):
    gen, context, base = _setup(rounds=3)
    first = _child()
    second = _child(index=2, calls=(*CHILD_CALLS, ("Shop_create_credit", {"amount": 3})))
    second.spec = _spec(_check("refund"), _check("notify", "Credit the order"), _check("extra", "Add another credit"))
    operator = {"name": "depth", "check_ids": ["extra"]}
    children = iter([first, second])

    async def construct(context, **kwargs):
        child = next(children)
        context.current_turn.tasks.append(child)
        context.current_turn.best_task = child
        return child

    async def judge(gen, context, *, sub_id, task, attempt):
        attempt.judge.evidence = f"Independent replay for {task.candidate_index}"
        if task is first:
            attempt.judge.check_results = {"refund": True, "notify": False}
        else:
            raise asyncio.CancelledError() if failure == "cancelled" else RuntimeError("late witness failed")

    gen.construct_task = construct
    monkeypatch.setattr(design_stage, "evolve_design", AsyncMock(side_effect=[(first.spec, DEPTH), (second.spec, operator)]))
    monkeypatch.setattr(execute_stage, "execute_calls", lambda *args: (Attempt(), ""))
    monkeypatch.setattr(execute_stage, "judge_backward", judge)
    if failure == "cancelled":
        with pytest.raises(asyncio.CancelledError):
            _run(gen, context, base)
    else:
        assert _run(gen, context, base) is first
    assert context.current_turn.best_task is first
    assert first.construction["evolution"]["parent"] == base.candidate_index
    assert first.construction["evolution"]["witness"]["parent_attempt"]["judge"]["evidence"] == "Independent replay for 1"
    assert second.construction["evolution"]["parent"] == first.candidate_index
    assert second.construction["evolution"]["witness"]["parent_attempt"]["judge"]["evidence"] == "Independent replay for 2"
    assert second in context.current_turn.tasks and len(context.current_turn.tasks) == 3


def test_late_unqualified_child_falls_back_to_its_immediate_parent(monkeypatch):
    gen, context, base = _setup(rounds=2)
    parent, child = _child(1), _child(2)
    parent.construction["evolution"] = {"role": "child", "parent": 0, "round": 1,
                                        "witness": {"W2": {"refund": True, "notify": False}}}
    child.construction["evolution"] = {"role": "child", "parent": 1, "round": 2}
    context.current_turn.tasks.extend([parent, child])
    context.current_turn.best_task = child
    gen.construct_task = AsyncMock(return_value=base)

    async def grade(context, task):
        task.grade_status = "successful" if task is parent else "failed"
        task.grade_trustworthy = task is parent
        return task

    gen._grade_for_commit, gen._commit_turn = AsyncMock(side_effect=grade), AsyncMock()
    monkeypatch.setattr(evolve_stage, "evolve", AsyncMock(return_value=child))
    assert asyncio.run(QueryGen.construct(gen, context)) is parent
    assert context.current_turn.best_task is parent
    assert [call.args[1] for call in gen._grade_for_commit.await_args_list] == [child, parent]
    assert parent.construction["evolution"]["witness"] == {"W2": {"refund": True, "notify": False}}
    assert child in context.current_turn.tasks


def _binding_repair_setup():
    task = Task(
        query="Send Alice's referral, then import its wire.",
        spec=TaskSpec("Deliver the referral", "Preserve custody order", [], [
            TaskCheck("custody", "subgoal", "Import the sent referral", "state", "Import before sending"),
        ]),
        covered=["phase_1"], validity_status="valid",
        reference=Attempt(trajectory=[{"name": "Desk_send", "call_id": 0}],
                          final_state={"Desk": {"sent": True}}, judge=Judge(decision=True)),
        construction={
            "tool_calls": [{"id": "send", "tool": "Desk_send", "arguments": {}}],
            "reference_reply": "Sent and imported.",
            "evidence": {"custody": {"binding": {"scope": "matching referral"}}},
        },
    )
    turn = Turn(tasks=[task], best_task=task)
    context = SimpleNamespace(current_turn=turn, turns=[])
    gen = object.__new__(QueryGen)
    gen.config = SimpleNamespace(max_repairs=2)
    gen.propose_agent = SimpleNamespace(name="ProposeAgent")
    gen.logger = SimpleNamespace(logger=logging.getLogger("contract-repair-test"))
    calls = []

    async def qualify(_context, candidate):
        calls.append(candidate)
        candidate.grade_status = "failed"
        candidate.grade_trustworthy = False
        candidate.construction["grade_feedback"] = {"feedback": [{
            "kind": "contract_defect", "owner": "query_gen",
            "quote": "then import its wire.", "problem": "Import-before-send passes every check.",
        }]}
        if len(calls) > 1:
            candidate.grade_status = "successful"
            candidate.grade_trustworthy = True

    gen._qualify_grade = qualify
    packet = {
        "task": {"request": task.query, "reference_reply": task.construction["reference_reply"]},
        "tool_calls": deepcopy(task.construction["tool_calls"]),
        "evidence": {"custody": {"binding": {"scope": "matching referral imported after its send event"}}},
    }
    return gen, context, task, packet, calls




@pytest.mark.parametrize("drift", ["request", "reference_reply", "tool_calls", "rejection", "unchanged"])
@pytest.mark.asyncio
async def test_a_repair_cannot_weaken_the_request_or_rewrite_its_executed_plan(monkeypatch, drift):
    gen, context, original, packet, qualified = _binding_repair_setup()
    if drift in ("request", "reference_reply"):
        packet["task"][drift] = "Done."
    elif drift == "tool_calls":
        packet["tool_calls"][0]["arguments"] = {"other": True}
    elif drift == "rejection":
        packet = {"rejection": {"reason": "inaccessible_evidence", "evidence": "No event exists."}}
    else:
        packet["evidence"] = deepcopy(original.construction["evidence"])
    monkeypatch.setattr(propose_stage, "propose", AsyncMock(return_value=packet))
    review = AsyncMock(side_effect=AssertionError("A drifted repair must not reach Review"))
    monkeypatch.setattr(execute_stage, "judge_candidate", review)
    assert await gen._grade_for_commit(context, original) is original
    assert context.current_turn.best_task is original and qualified == [original]
    assert context.current_turn.current_task.validity_status == "defect"


@pytest.mark.asyncio
async def test_rejected_rebind_does_not_replace_the_judged_parent(monkeypatch):
    gen, context, original, packet, qualified = _binding_repair_setup()
    monkeypatch.setattr(propose_stage, "propose", AsyncMock(return_value=packet))
    monkeypatch.setattr(execute_stage, "judge_candidate", AsyncMock(return_value={
        "accepted": False, "route": "propose", "reason": "defect",
        "feedback": [{"evidence": "A protected linked record is omitted."}],
    }))
    assert await gen._grade_for_commit(context, original) is original
    assert context.current_turn.best_task is original and qualified == [original]




@pytest.mark.parametrize("status,feedback", [
    ("infra_error", [{"kind": "contract_defect", "owner": "query_gen"}]),
    ("failed", [{"kind": "implementation_defect", "owner": "grade_gen"}]),
    ("failed", []),
])
@pytest.mark.asyncio
async def test_only_querygen_contract_defects_invoke_rebinding(monkeypatch, status, feedback):
    gen, context, original, _, _ = _binding_repair_setup()

    async def qualify(_context, task):
        task.grade_status = status
        task.construction["grade_feedback"] = {"feedback": feedback}

    gen._qualify_grade = qualify
    proposal = AsyncMock(side_effect=AssertionError("No contract repair is authorized"))
    monkeypatch.setattr(propose_stage, "propose", proposal)
    assert await gen._grade_for_commit(context, original) is original
    assert context.current_turn.tasks == [original]


@pytest.mark.asyncio
async def test_repair_budget_bounds_repeated_contract_findings(monkeypatch):
    gen, context, original, packet, _ = _binding_repair_setup()
    findings = [{"kind": "contract_defect", "owner": "query_gen", "problem": "Still misses order"}]
    qualified = []

    async def qualify(_context, task):
        qualified.append(task)
        task.grade_status = "failed"
        task.grade_trustworthy = False
        task.construction["grade_feedback"] = {"feedback": deepcopy(findings)}

    async def propose_again(*_args, **_kwargs):
        result = deepcopy(packet)
        result["evidence"]["custody"]["binding"]["scope"] += str(len(qualified))
        return result

    gen._qualify_grade = qualify
    monkeypatch.setattr(propose_stage, "propose", AsyncMock(side_effect=propose_again))
    monkeypatch.setattr(execute_stage, "judge_candidate", AsyncMock(return_value={"accepted": True}))
    result = await gen._grade_for_commit(context, original)
    assert len(qualified) == 1 + gen.config.max_repairs
    assert result is context.current_turn.best_task and result is qualified[-1]
    assert not result.grade_trustworthy


@pytest.mark.asyncio
async def test_a_repaired_parent_is_selected_without_triggering_evolution_fallback(monkeypatch):
    gen, context, original, packet, _ = _binding_repair_setup()
    gen.config.max_task_evolve = 0
    gen.construct_task = AsyncMock(return_value=original)
    gen._commit_turn = AsyncMock()
    qualified = []

    async def qualify(_context, task):
        qualified.append(task)
        task.grade_status = "failed"
        task.grade_trustworthy = False
        task.construction["grade_feedback"] = {"feedback": ([{
            "kind": "contract_defect", "owner": "query_gen", "problem": "Misses order",
        }] if task is original else [])}

    gen._qualify_grade = qualify
    monkeypatch.setattr(propose_stage, "propose", AsyncMock(return_value=packet))
    monkeypatch.setattr(execute_stage, "judge_candidate", AsyncMock(return_value={"accepted": True}))
    repaired = await gen.construct(context)
    assert repaired is context.current_turn.best_task and repaired is not original
    assert qualified == [original, repaired]


@pytest.mark.parametrize("boundary", ["propose", "judge"])
@pytest.mark.asyncio
async def test_binding_provider_failure_stops_repairs_without_losing_classification(monkeypatch, boundary):
    from litellm import BadRequestError
    from src.gen.query_gen import review

    gen, context, original, packet, _ = _binding_repair_setup()
    error = BadRequestError("Insufficient Balance", model="test", llm_provider="deepseek")
    if boundary == "propose":
        monkeypatch.setattr(propose_stage, "propose", AsyncMock(side_effect=error))
    else:
        for role in ("review", "backward_judge", "forward_judge"):
            setattr(gen, role + "_agent", SimpleNamespace(name=role))

        async def backward(_gen, _context, *, task, attempt, **kwargs):
            attempt.judge = Judge(decision=True, check_results={"custody": True})

        monkeypatch.setattr(propose_stage, "propose", AsyncMock(return_value=packet))
        monkeypatch.setattr(review, "review", AsyncMock(side_effect=error))
        monkeypatch.setattr(execute_stage, "judge_backward", backward)
        monkeypatch.setattr(execute_stage, "judge_forward", AsyncMock(return_value={"decision": True}))

    result = await gen._grade_for_commit(context, original)
    assert result is original and result.grade_status == "infra_error"
    assert not result.grade_trustworthy and len(context.current_turn.tasks) == 2
    assert result.construction["qualification"]["failure_kind"] == "balance"
    assert result.construction["qualification"]["stage"] == "binding"


@pytest.mark.asyncio
async def test_binding_repair_requalifies_and_rejects_wrong_event_order(monkeypatch):
    from src.gen.grade_gen import contrast, evidence
    from src.gen.grade_gen.grade import bind_grade_spec, compile_grade_fcn, grade_spec_from_contract
    from src.utils.hashing import sha256_json

    gen, context, original, packet, _ = _binding_repair_setup()
    before = {"Desk": {"delivered": False, "ordered": False}}
    delivered = {"Desk": {"delivered": True, "ordered": True}}
    wrong_order = {"Desk": {"delivered": True, "ordered": False}}
    assertion = {"id": "facts", "op": "rows_equal", "scope": "Alice's received referral",
                 "fields": ["delivered"], "expected": [{"delivered": True}],
                 "sources": [{"kind": "request", "quote": original.query}]}
    original.construction["evidence"] = {"custody": {
        "task_description": original.query,
        "binding": {"assertions": [assertion], "allowed_variation": "Equivalent public routes are allowed."},
    }}
    original.reference.final_state = delivered
    packet["evidence"] = deepcopy(original.construction["evidence"])
    fixed = packet["evidence"]["custody"]["binding"]["assertions"][0]
    fixed["fields"].append("ordered")
    fixed["expected"][0]["ordered"] = True
    observer = 'def observe(check_id, assertion_id, trajectory, initial_state, final_state):\n    return [final_state["Desk"]]\n'

    async def fresh_cases(_gen, _context, task):
        task.construction["input_identity"] = {"digest": sha256_json(task.construction["evidence"])}
        task.construction["cases"] = [{"id": "fresh_order", "final_state": wrong_order}]

    async def generate(_gen, _context, task):
        assert task.construction["input_identity"]["digest"] == sha256_json(task.construction["evidence"])
        spec = grade_spec_from_contract(task.spec, task.construction["evidence"])
        task.grade_fcn = bind_grade_spec(spec, observer)
        task.grade_spec = asdict(spec)
        grader = compile_grade_fcn(task.grade_fcn)
        task.grade_trustworthy = (grader.evaluate([], before, delivered).success
                                 and not grader.evaluate([], before, before).success
                                 and all(not grader.evaluate([], before, case["final_state"]).success
                                         for case in task.construction["cases"]))
        task.construction["grade_feedback"] = {"feedback": [] if task.grade_trustworthy else [{
            "kind": "contract_defect", "owner": "query_gen", "problem": "Import-before-send passes.",
        }]}

    gen._qualify_grade = QueryGen._qualify_grade.__get__(gen)
    monkeypatch.setattr(contrast, "build_contrast_cases", fresh_cases)
    monkeypatch.setattr(evidence, "generate_grader", generate)
    monkeypatch.setattr(propose_stage, "propose", AsyncMock(return_value=packet))
    monkeypatch.setattr(execute_stage, "judge_candidate", AsyncMock(return_value={"accepted": True}))
    repaired = await gen._grade_for_commit(context, original)

    assert repaired is context.current_turn.best_task and repaired is not original
    assert repaired.grade_trustworthy and repaired.grade_status == "successful"
    grader = compile_grade_fcn(repaired.grade_fcn)
    assert grader.evaluate([], before, delivered).reward == 1
    assert grader.evaluate([], before, wrong_order).reward == 0
