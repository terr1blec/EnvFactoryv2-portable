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
import src.gen.query_gen.review as review_stage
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
        construction={"tool_calls": _plan(*calls), "reference_reply": "Refunded.", "evidence": {}},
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
        _save_qualification=lambda *args: None,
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
    calls = tuple(("Shop_refund_line", {"line_id": f"LN-{index}", "reason": "late delivery"}) for index in range(4))
    # Medium write work and three state checks make a medium parent (outside levels=("easy",))
    gen, context, parent = _setup(calls, spec=_spec(_check("a"), _check("b"), _check("c")))
    monkeypatch.setattr(design_stage, "evolve_design", AsyncMock(side_effect=AssertionError("no model call")))
    assert _run(gen, context, parent) is parent
    assert parent.construction["evolution"] == {
        "role": "parent",
        "profile": {
            "calls": 4, "writes": 4, "write_values": 8,
            "capped_write_values": 8, "unique_write_tools": 1, "write_envs": 1,
        },
        "level": "medium",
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

    async def construct_task(context, *, spec, start_plan, preserved_evidence):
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
        "profile": {
            "calls": 4, "writes": 3, "write_values": 6,
            "capped_write_values": 6, "unique_write_tools": 2, "write_envs": 1,
        },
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


@pytest.mark.parametrize("drift", ["basis", "scope", "allowed_variation", "expected", "source", "missing"])
def test_evolved_proposal_restores_unnamed_contract_before_every_consumer(monkeypatch, drift):
    _, context, parent = _setup()
    parent.construction["evidence"] = {"refund": {
        "task_description": parent.query, "basis": "Shop_get_order exposes the late lines",
        "binding": _refund_binding(),
    }}
    frozen = deepcopy(parent.construction["evidence"])
    request = parent.query + " Credit the order."
    named = {"task_description": "Credit the order", "binding": {
        "assertions": [{"id": "credit", "op": "rows_equal", "scope": "The order's current credit",
                        "fields": ["amount"], "expected": [{"amount": 12.50}],
                        "sources": [{"kind": "request", "quote": "Credit the order"}]}],
        "allowed_variation": "Any supported credit route",
    }}
    packet = {"task": {"request": request, "reference_reply": "Done."},
              "tool_calls": _plan(*CHILD_CALLS), "evidence": {**deepcopy(frozen), "notify": named}}
    entry = packet["evidence"]["refund"]
    if drift == "basis":
        entry["basis"] = "An invented authority"
    elif drift in ("scope", "expected"):
        entry["binding"]["assertions"][0][drift] = "malformed or unauthorized"
    elif drift == "allowed_variation":
        entry["binding"]["allowed_variation"] = "A narrower route"
    elif drift == "source":
        entry["binding"]["assertions"][0]["sources"] = [{"kind": "tool", "tool": "missing"}]
    else:
        del packet["evidence"]["refund"]
    context.assistant_tools = [{"function": {"name": name}} for name in {call[0] for call in CHILD_CALLS}]
    trajectory = _trajectory(("Shop_get_order", {"order_id": "ORD-1"}))
    trajectory[-1]["content"] = json.dumps(packet)
    monkeypatch.setattr(propose_stage, "run_public_tool_loop", AsyncMock(return_value=(trajectory, {}, "assistant_final", {})))
    observed = []

    def choices(gen, context, proposal, sub_id, task):
        observed.append("choices")
        assert proposal["evidence"]["refund"] == frozen["refund"]
        assert proposal["evidence"]["notify"] == named
        return Attempt(termination_reason="assistant_final", final_state=deepcopy(context.current_turn.init_state))

    async def judge(gen, context, task):
        observed.append("judges")
        assert task.construction["evidence"]["refund"] == frozen["refund"]
        assert task.construction["evidence"]["notify"] == named
        return {"accepted": True, "feedback": []}

    monkeypatch.setattr(propose_stage, "_require_disposed_choices", choices)
    monkeypatch.setattr(execute_stage, "judge_candidate", judge)
    monkeypatch.setattr(execute_stage, "underived_identifiers", lambda *args: [])
    gen = _construct_gen(context)
    gen.config.max_plan_calls = 20
    gen.context_manager = GenContextManager()
    child = asyncio.run(gen.construct_task(
        context, spec=_child().spec, start_plan=propose_stage.start_plan(parent, DEPTH),
        preserved_evidence=frozen,
    ))
    assert child is context.current_turn.best_task and child.validity_status == "valid"
    assert observed == ["choices", "judges"]
    assert parent.construction["evidence"] == frozen
    child.construction["evidence"]["refund"]["binding"]["assertions"][0]["expected"][0]["amount"] = 99
    assert parent.construction["evidence"] == frozen


@pytest.mark.parametrize("refresh", [True, False])
def test_evolution_request_citations_refresh_without_losing_authority(monkeypatch, refresh):
    from src.gen.task_contract import parse_proposal

    _, context, parent = _setup()
    parent.construction["evidence"] = {"refund": {"task_description": parent.query, "binding": _refund_binding()}}
    frozen = deepcopy(parent.construction["evidence"])
    request = "Refund the delayed line."
    packet = {"task": {"request": request, "reference_reply": "Done."},
              "tool_calls": _plan(*PARENT_CALLS), "evidence": deepcopy(frozen)}
    if refresh:
        packet["evidence"]["refund"]["task_description"] = request
        packet["evidence"]["refund"]["binding"]["assertions"][0]["sources"][0]["quote"] = request
    context.assistant_tools = [{"function": {"name": call[0]}} for call in PARENT_CALLS]
    trajectory = _trajectory(PARENT_CALLS[0])
    trajectory[-1]["content"] = json.dumps(packet)
    monkeypatch.setattr(propose_stage, "run_public_tool_loop", AsyncMock(return_value=(trajectory, {}, "assistant_final", {})))
    choices = AsyncMock()  # Parsing must reject a stale quote before the reference is executed.
    monkeypatch.setattr(propose_stage, "_require_disposed_choices", choices)
    gen = _construct_gen(context)
    gen.config.max_plan_calls = 20
    task = _task(1, parent.spec, PARENT_CALLS)
    if not refresh:
        with pytest.raises(ModelOutputValidationError, match="must quote the child request"):
            asyncio.run(propose_stage.propose.__wrapped__(gen, context, task, sub_id="child", preserved_evidence=frozen))
        choices.assert_not_called()
    else:
        monkeypatch.setattr(propose_stage, "_require_disposed_choices", lambda *args: None)
        result = asyncio.run(propose_stage.propose.__wrapped__(gen, context, task, sub_id="child", preserved_evidence=frozen))
        parsed = parse_proposal(result, design=parent.spec, tool_names={call[0] for call in PARENT_CALLS},
                                max_steps=20, require_bindings=True)
        sources = parsed["evidence"]["refund"]["binding"]["assertions"][0]["sources"]
        assert sources[0] == {"kind": "request", "quote": request}
        assert sources[1:] == frozen["refund"]["binding"]["assertions"][0]["sources"][1:]
    assert parent.construction["evidence"] == frozen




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

    async def construct_task(context, *, spec, start_plan, preserved_evidence):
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
    widened_spec, _ = design_stage._child_spec(
        _answer({"name": "breadth", "check_ids": ["refund"]}, widened, keep), parent,
    )
    assert widened_spec.checks[0].intent == widened["intent"]
    assert widened_spec.checks[1] == parent.checks[1]
    for answer, message in (
        (_answer(DEPTH, _check("refund"), _check("notify")), "keep every parent check"),
        (_answer(DEPTH, _check("refund"), keep), "depth adds new checks"),
        (_answer({"name": "breadth", "check_ids": ["refund"]}, widened, keep, _check("notify")), "breadth widens"),
        (_answer(DEPTH, _check("refund"), _check("keep", "Changed"), _check("notify")), "keep their intent"),
        (_answer({"name": "rewrite", "check_ids": ["refund"]}, _check("refund"), keep), "<operator> must be"),
        (_answer(DEPTH, _check("refund"), keep, *(_check(f"n{i}") for i in range(6))), "at most|checks"),
    ):
        with pytest.raises(ModelOutputValidationError, match=message):
            design_stage._child_spec(answer, parent)
    # gen452_0026: relabeled idle subgoals left the parent with 3 preservation checks; its child keeps them
    held = [_check(f"keep{i}", "Leave paid lines alone", "preservation") for i in range(3)]
    relabeled = parse_task_spec({"goal": "Settle the order", "rationale": "r", "levers": _LEVERS,
                                 "checks": [_check("refund"), *held]})
    held_spec, _ = design_stage._child_spec(
        _answer(DEPTH, _check("refund"), *held, _check("notify", "Credit")), relabeled,
    )
    assert held_spec.checks[:-1] == relabeled.checks
    assert held_spec.checks[-1].id == "notify"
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


@pytest.mark.parametrize("finding", ["binding_conflict", "request", "quote", "mixed_clause"])
def test_review_routes_frozen_child_conflicts_without_blocking_repairable_requests(monkeypatch, finding):
    _, context, parent = _setup()
    parent.construction["evidence"] = {"refund": {
        "task_description": parent.query, "binding": _refund_binding(),
    }}
    frozen = deepcopy(parent.construction["evidence"])
    child_spec = _child().spec
    packets, reviewed, outputs = [], [], []

    async def explore(*args, **kwargs):
        first = not packets
        refund = "Please refund it." if finding == "request" and first else (
            "Refund the delayed line." if finding == "quote" else parent.query
        )
        entry = deepcopy(frozen["refund"])
        entry["task_description"] = refund
        entry["binding"]["assertions"][0]["sources"][0]["quote"] = refund
        # Propose cannot rewrite inherited semantics, including during a request repair.
        entry["binding"]["assertions"][0]["scope"] = "A narrower, reauthored scope"
        credit = {"id": "credit", "op": "rows_equal", "scope": "The order credit",
                  "fields": ["amount"], "expected": [{"amount": 12.50}],
                  "sources": [{"kind": "request", "quote": "Credit the order."}]}
        if finding == "mixed_clause" and not first:
            credit["fields"].append("line_id")
            credit["expected"][0]["line_id"] = "LN-1"
        packet = {"task": {"request": refund + " Credit the order.", "reference_reply": "Done."},
                  "tool_calls": _plan(*CHILD_CALLS), "evidence": {
                      "refund": entry, "notify": {"task_description": "Credit the order.", "binding": {
                          "assertions": [credit], "allowed_variation": "Any supported credit route",
                      }},
                  }}
        packets.append(packet)
        trajectory = _trajectory(PARENT_CALLS[0])
        trajectory[-1]["content"] = json.dumps(packet)
        return trajectory, {}, "assistant_final", {}

    async def run_review(agent, *, context, **kwargs):
        del agent, kwargs
        review_context = context
        reviewed.append(review_context)
        assert review_context.preserved_check_ids == ["refund"]
        first = len(reviewed) == 1
        output = {
            "query_writing": {"decisions": [], "omissions": []},
            "checks": [{"check_id": check.id, "verdict": "ok", "problem": ""} for check in child_spec.checks],
            "levers": [{"lever": lever["lever"], "leak": ""} for lever in child_spec.levers],
            "clauses": [{"sentence": index, "kind": "obligation", "assertions": mapping,
                         "mandatory_fields": {}, "answer_fields": {}, "reply_obligations": [],
                         "why": "The named fields establish the requested outcome",
                         "problem": "", "violation": ""} for index, mapping in enumerate([
                             {"refund": {"refund_facts": ["line_id", "amount"]}},
                             {"notify": {"credit": ["amount"]}},
                         ], 1)],
        }
        from src.gen.query_gen.value_grounding import frozen_value_targets
        output["value_grounding"] = [
            {**target, "classification": "unique_derivation", "sources": [0], "alternatives": [],
             "reason": "The new credit follows the public order amount and relationship."}
            for target in frozen_value_targets(review_context.evidence, review_context.preserved_check_ids)
        ]
        if first and finding in {"binding_conflict", "request"}:
            output["checks"][0].update(
                verdict="design" if finding == "binding_conflict" else "propose",
                problem="The child needs a different inherited scope" if finding == "binding_conflict"
                        else "The request needs to identify the late line",
            )
        if first and finding == "mixed_clause":
            output["clauses"][1]["assertions"]["refund"] = {"refund_facts": ["line_id"]}
            output["clauses"][1]["problem"] = "The new credit needs its refund-line relationship bound"
        outputs.append(output)
        return {"review": output}

    gen = _construct_gen(context)
    gen.config.max_plan_calls = 20
    gen.config.max_evidence_item_chars = 1000
    gen.review_agent = SimpleNamespace(name="ReviewAgent")
    gen.backward_judge_agent = SimpleNamespace(name="BackwardJudgeAgent")
    gen.forward_judge_agent = SimpleNamespace(name="ForwardJudgeAgent")
    gen._active_envs = lambda _context: ["Shop"]
    gen.tool_manager = SimpleNamespace(filter_tools=lambda _active, *, exporter_version=2: [])
    gen._run_stage = run_review
    context.assistant_tools = [{"function": {"name": name}} for name in {call[0] for call in CHILD_CALLS}]
    monkeypatch.setattr(propose_stage, "propose", propose_stage.propose.__wrapped__)
    monkeypatch.setattr(propose_stage, "run_public_tool_loop", explore)
    monkeypatch.setattr(propose_stage, "_require_disposed_choices", lambda *args: Attempt(
        trajectory=_trajectory(*CHILD_CALLS), termination_reason="assistant_final",
    ))
    monkeypatch.setattr(review_stage, "review", review_stage.review.__wrapped__)
    monkeypatch.setattr(execute_stage, "underived_identifiers", lambda *args: [])
    monkeypatch.setattr(execute_stage, "judge_forward", AsyncMock(return_value={"decision": True, "evidence": "Public"}))

    async def backward(gen, context, *, attempt, **kwargs):
        attempt.judge = Judge(decision=True, check_results={"refund": True, "notify": True}, request_satisfied=True)

    monkeypatch.setattr(execute_stage, "judge_backward", backward)
    monkeypatch.setattr(execute_stage, "judge_noop", AsyncMock(return_value={"refund": False, "notify": False}))
    child = asyncio.run(gen.construct_task(context, spec=child_spec, preserved_evidence=frozen))
    assert parent.construction["evidence"] == frozen
    assert all(item.evidence["refund"]["binding"]["assertions"][0]["scope"]
               == frozen["refund"]["binding"]["assertions"][0]["scope"] for item in reviewed)
    if finding == "binding_conflict":
        assert child is None and context.current_turn.best_task is parent
        assert len(packets) == len(reviewed) == 1
    else:
        assert child is context.current_turn.best_task and child.validity_status == "valid"
        assert len(packets) == len(reviewed) == (1 if finding == "quote" else 2)
        if finding == "quote":
            assert child.construction["evidence"]["refund"]["task_description"] == "Refund the delayed line."
        if finding == "mixed_clause":
            assert child.construction["evidence"]["notify"]["binding"]["assertions"][0]["fields"] == ["amount", "line_id"]

    # GradeGen repairs retain the same inherited authority boundary as child construction.
    rebound = deepcopy(context.current_turn.current_task)
    rebound.construction["contract_repair"] = {"parent": rebound.candidate_index}

    async def rebind_review(agent, *, context, **kwargs):
        assert context.preserved_check_ids == ["refund"]
        return {"review": outputs[-1]}

    gen._run_stage = rebind_review
    asyncio.run(review_stage.review(gen, context, rebound, sub_id="binding-repair"))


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
                          _save_qualification=lambda *args: None,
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
    from src.gen.grade_gen import contrast
    from src.gen.grade_gen.grade import bind_grade_spec, compile_grade_fcn, grade_spec_from_contract
    from src.utils.hashing import sha256_json, sha256_text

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
        task.construction["input_identity"] = {"algorithm": "sha256", "digest": sha256_json(task.construction["evidence"])}
        task.construction["cases"] = [{"id": "fresh_order", "final_state": wrong_order}]

    async def generate(_gen, _context, task):
        assert task.construction["input_identity"]["digest"] == sha256_json(task.construction["evidence"])
        spec = grade_spec_from_contract(task.spec, task.construction["evidence"])
        task.grade_fcn = bind_grade_spec(spec, observer)
        task.grade_spec = asdict(spec)
        grader = compile_grade_fcn(task.grade_fcn)
        task.construction["audit_cases"] = [{"audit_grade_fcn_sha256": sha256_text(task.grade_fcn)}]
        task.grade_trustworthy = (grader.evaluate([], before, delivered).success
                                 and not grader.evaluate([], before, before).success
                                 and all(not grader.evaluate([], before, case["final_state"]).success
                                         for case in task.construction["cases"]))
        task.construction["grade_feedback"] = {"feedback": [] if task.grade_trustworthy else [{
            "kind": "contract_defect", "owner": "query_gen", "problem": "Import-before-send passes.",
        }]}

    gen._qualify_grade = QueryGen._qualify_grade.__get__(gen)
    monkeypatch.setattr(contrast, "build_contrast_cases", fresh_cases)
    gen._save_qualification = lambda *args: None
    monkeypatch.setattr("src.gen.query_gen.evidence.generate_grader",
                        lambda g, c, t, *args: generate(g, c, t))
    monkeypatch.setattr(propose_stage, "propose", AsyncMock(return_value=packet))
    monkeypatch.setattr(execute_stage, "judge_candidate", AsyncMock(return_value={"accepted": True}))
    repaired = await gen._grade_for_commit(context, original)

    assert repaired is context.current_turn.best_task and repaired is not original
    assert repaired.grade_trustworthy and repaired.grade_status == "successful"
    grader = compile_grade_fcn(repaired.grade_fcn)
    assert grader.evaluate([], before, delivered).reward == 1
    assert grader.evaluate([], before, wrong_order).reward == 0


def test_named_evolution_bindings_still_fail_normal_proposal_validation(monkeypatch):
    _, context, parent = _setup()
    frozen = {"refund": {"task_description": parent.query, "binding": _refund_binding()}}
    request = parent.query + " Credit the order."
    packet = {"task": {"request": request, "reference_reply": "Done."},
              "tool_calls": _plan(*CHILD_CALLS), "evidence": {
                  "refund": {"binding": "ignored inherited drift"},
                  "notify": {"task_description": "Credit the order", "binding": {
                      "assertions": [{"id": "credit", "op": "rows_equal", "scope": "The current order credit",
                                      "fields": ["amount", "amount"], "expected": [{"amount": 12.50}],
                                      "sources": [{"kind": "request", "quote": "Credit the order"}]}],
                      "allowed_variation": "Any supported credit route",
                  }},
              }}
    context.assistant_tools = [{"function": {"name": name}} for name in {call[0] for call in CHILD_CALLS}]
    trajectory = _trajectory(PARENT_CALLS[0])
    trajectory[-1]["content"] = json.dumps(packet)
    monkeypatch.setattr(propose_stage, "run_public_tool_loop", AsyncMock(return_value=(trajectory, {}, "assistant_final", {})))
    choices = AsyncMock()
    monkeypatch.setattr(propose_stage, "_require_disposed_choices", choices)
    gen = _construct_gen(context)
    gen.config.max_plan_calls = 20
    with pytest.raises(ModelOutputValidationError, match="unique field names"):
        asyncio.run(propose_stage.propose.__wrapped__(gen, context, _child(), sub_id="child", preserved_evidence=frozen))
    choices.assert_not_called()


def test_noop_relabel_of_inherited_check_keeps_parent_even_when_both_witnesses_pass(monkeypatch):
    gen, context, parent = _setup()
    child = _child()
    validated_spec = deepcopy(child.spec)
    parent.construction["evolution"] = {"role": "parent", "profile": evolve_stage.reference_profile(parent.reference.trajectory)}
    child.construction["evolution"] = {"profile": evolve_stage.reference_profile(child.reference.trajectory)}
    monkeypatch.setattr(execute_stage, "execute_calls", lambda *args: (Attempt(termination_reason="assistant_final"), ""))

    async def judge(gen, context, *, attempt, **kwargs):
        attempt.judge.check_results = {"refund": True, "notify": False}

    monkeypatch.setattr(execute_stage, "judge_backward", judge)
    witness = {}
    assert asyncio.run(evolve_stage._witness(gen, context, parent, child, DEPTH, witness)) == ""
    assert witness["W3"] and witness["W2"] == {"refund": True, "notify": False}
    monkeypatch.setattr(design_stage, "evolve_design", AsyncMock(return_value=(validated_spec, DEPTH)))

    async def construct_task(context, *, spec, **kwargs):
        assert spec.checks[0].kind == "subgoal" and spec.checks[0].evidence_kind == "state"
        # judge_candidate may make this change after _child_spec has accepted the Design.
        child.spec.checks[0].kind = "constraint"
        child.spec.checks[0].evidence_kind = "preservation"
        context.current_turn.tasks.append(child)
        context.current_turn.best_task = child
        return child

    gen.construct_task = construct_task
    assert _run(gen, context, parent) is parent
    assert context.current_turn.best_task is parent
    assert parent.construction["evolution"]["outcome"] == "inherited_check_drift"
    assert parent.spec.checks[0].kind == "subgoal" and parent.spec.checks[0].evidence_kind == "state"


def test_parent_locked_summary_renders_scopes_and_unbound_fields():
    _, _context, parent = _setup()
    binding = _refund_binding()
    binding["unbound_fields"] = {
        "Shop.orders.credit_note": "not part of parent",
        "Shop.orders.memo": "arbitrary text",
    }
    parent.construction["evidence"] = {"refund": {"task_description": parent.query, "binding": binding}}
    locked = design_stage._parent_locked_summary(parent)
    assert "Shop.orders.credit_note" in locked and "refund" in locked


def test_evolve_round_retries_once_on_child_failed_and_caps_medium_to_one_round(monkeypatch):
    gen, context, parent = _setup(rounds=2)
    child = _child()
    attempts = []

    async def construct_task(context, *, spec, start_plan, preserved_evidence):
        attempts.append(spec)
        if len(attempts) == 1:
            failed = _task(1, spec, PARENT_CALLS)
            failed.construction["rejection"] = {"reason": "defect", "evidence": "collides with preserved unchanged"}
            context.current_turn.tasks.append(failed)
            return None
        context.current_turn.tasks.append(child)
        context.current_turn.best_task = child
        return child

    gen.construct_task = construct_task
    design_mock = AsyncMock(side_effect=[(child.spec, DEPTH), (child.spec, DEPTH), None])
    monkeypatch.setattr(design_stage, "evolve_design", design_mock)
    monkeypatch.setattr(execute_stage, "execute_calls", lambda *args: (Attempt(termination_reason="assistant_final"), ""))
    monkeypatch.setattr(execute_stage, "judge_backward", _labels({"refund": True, "notify": False})[0])

    assert _run(gen, context, parent) is child
    assert parent.construction["evolution"]["retry_after_child_failed"] is True
    assert "collides with preserved unchanged" in design_mock.await_args_list[1].kwargs["rejected_attempt"]

    # Medium parent capped at 1 round even when config.max_task_evolve == 2
    med_calls = tuple(("Shop_refund_line", {"line_id": f"LN-{i}", "reason": "late delivery"}) for i in range(4))
    gen2, ctx2, med_parent = _setup(med_calls, levels=("easy", "medium"),
                                    spec=_spec(_check("a"), _check("b"), _check("c")), rounds=2)
    med_child = _task(1, _spec(_check("a"), _check("b"), _check("c"), _check("d")),
                      (*med_calls, ("Shop_create_credit", {"order_id": "ORD-1", "amount": "12.50"})), "Extended.")
    gen2.construct_task = AsyncMock(return_value=med_child)
    design_mock2 = AsyncMock(return_value=(med_child.spec, {"name": "depth", "check_ids": ["d"]}))
    monkeypatch.setattr(design_stage, "evolve_design", design_mock2)
    monkeypatch.setattr(execute_stage, "judge_backward", _labels({"a": True, "b": True, "c": True, "d": False})[0])
    assert _run(gen2, ctx2, med_parent) is med_child
    assert design_mock2.await_count == 1


def test_w3_blocks_pure_read_padding_without_write_or_check_growth(monkeypatch):
    monkeypatch.setattr(execute_stage, "execute_calls", lambda *args: pytest.fail("no replay"))
    monkeypatch.setattr(execute_stage, "judge_backward", AsyncMock(side_effect=AssertionError("no judge")))
    gen, context, parent = _setup()
    # Breadth child with identical writes & state checks, only adding 9 read calls -> fails W3
    child = _task(1, _spec(_check("refund", "Refund late line after extra reads")), PARENT_CALLS)
    parent.construction["evolution"] = {
        "profile": {"calls": 5, "writes": 2, "write_values": 6, "capped_write_values": 6,
                    "unique_write_tools": 1, "write_envs": 1},
    }
    child.construction["evolution"] = {
        "profile": {"calls": 14, "writes": 2, "write_values": 6, "capped_write_values": 6,
                    "unique_write_tools": 1, "write_envs": 1},
    }
    witness = {}
    assert asyncio.run(evolve_stage._witness(gen, context, parent, child, {"name": "breadth", "check_ids": ["refund"]}, witness)) == "W3"
    assert witness["W3"] is False


@pytest.mark.parametrize("padding", ["reference_rewire", "json_bloat"])
def test_w3_ignores_reference_spelling_and_values_above_the_per_write_cap(monkeypatch, padding):
    gen, context, parent = _setup()
    if padding == "reference_rewire":
        child = _task(1, parent.spec, (("Shop_list_orders", {}), ("Shop_get_policy", {}), *PARENT_CALLS))
        child.construction["tool_calls"][-1]["arguments"] = {
            "line_id": {"$from": {"call": "c2", "path": ["line_id"]}},
        }
        for step in child.reference.trajectory:
            if step.get("role") == "tool" and step["tools"][0]["name"] == "Shop_get_order":
                step["tools"][0]["result"] = '{"line_id":"LN-1"}'
    else:
        arguments = {"line_id": "LN-1", **{f"value_{index}": "existing" for index in range(6)}}
        parent = _task(0, parent.spec, (("Shop_refund_line", arguments),))
        child = _task(1, parent.spec, (("Shop_refund_line", {**arguments, "memo": "optional note"}),))
    for task in (parent, child):
        task.construction["evolution"] = {"profile": evolve_stage.reference_profile(task.reference.trajectory)}
    monkeypatch.setattr(execute_stage, "execute_calls", lambda *args: pytest.fail("padding must not replay"))
    witness = {}
    assert asyncio.run(evolve_stage._witness(gen, context, parent, child,
                                           {"name": "breadth", "check_ids": ["refund"]}, witness)) == "W3"
    assert witness == {"W3": False}


@pytest.mark.asyncio
async def test_binding_repair_cannot_relabel_a_design_check(monkeypatch):
    gen, context, original, packet, qualified = _binding_repair_setup()
    monkeypatch.setattr(propose_stage, "propose", AsyncMock(return_value=packet))

    async def judge(_gen, _context, candidate):
        candidate.spec.checks[0].kind = "constraint"
        candidate.spec.checks[0].evidence_kind = "preservation"
        return {"accepted": True}

    monkeypatch.setattr(execute_stage, "judge_candidate", judge)
    assert await gen._grade_for_commit(context, original) is original
    assert qualified == [original] and context.current_turn.best_task is original
    assert original.spec.checks[0].kind == "subgoal"
    assert context.current_turn.current_task.construction["rejection"]["reason"] == "contract_repair_drift"


@pytest.mark.asyncio
async def test_binding_repair_cannot_change_an_unnamed_inherited_binding(monkeypatch):
    gen, old_context, original, packet, qualified = _binding_repair_setup()
    _, context, _ = _setup()
    context.current_turn = old_context.current_turn
    original.spec.levers = deepcopy(_LEVERS)
    original.construction["evidence"] = {"custody": {
        "task_description": original.query,
        "binding": {"assertions": [{"id": "custody", "op": "rows_equal", "scope": "Complete custody chain",
                                    "fields": ["sent"], "expected": [{"sent": True}],
                                    "sources": [{"kind": "request", "quote": original.query}]}],
                    "allowed_variation": "Equivalent custody routes"},
    }}
    frozen = deepcopy(original.construction["evidence"])
    original.construction["evolution"] = {"role": "child", "parent": 7, "preserved_check_ids": ["custody"]}
    packet["evidence"] = deepcopy(frozen)
    packet["evidence"]["custody"]["binding"]["assertions"][0]["scope"] = "Only the sent record"
    context.assistant_tools = [{"function": {"name": "Desk_send"}}]
    gen.config.max_plan_calls = 20
    gen.context_manager = GenContextManager()
    trajectory = _trajectory(("Desk_send", {}))
    trajectory[-1]["content"] = json.dumps(packet)
    monkeypatch.setattr(propose_stage, "propose", propose_stage.propose.__wrapped__)
    monkeypatch.setattr(propose_stage, "run_public_tool_loop", AsyncMock(return_value=(trajectory, {}, "assistant_final", {})))
    monkeypatch.setattr(propose_stage, "_require_disposed_choices", lambda *args, **kwargs: deepcopy(original.reference))
    judge = AsyncMock(side_effect=AssertionError("A frozen-only rewrite must not be judged"))
    monkeypatch.setattr(execute_stage, "judge_candidate", judge)

    assert await gen._grade_for_commit(context, original) is original
    assert qualified == [original] and context.current_turn.best_task is original
    assert original.construction["evidence"] == frozen
    assert context.current_turn.current_task.construction["rejection"]["reason"] == "contract_repair_unchanged"
    judge.assert_not_awaited()




@pytest.mark.parametrize("parent_now_passes", [False, True])
@pytest.mark.parametrize("witness_shape", ["complete", "missing", "unfinished"])
@pytest.mark.asyncio
async def test_qualified_binding_repair_rechecks_the_saved_parent_witness(monkeypatch, parent_now_passes, witness_shape):
    gen, context, original, packet, qualified = _binding_repair_setup()
    gen.config.max_repairs = 1
    opening = {"Desk": {"sent": False, "received": parent_now_passes}}
    context.current_turn.init_state = deepcopy(opening)
    original.construction["evolution"] = {
        "role": "child", "parent": 7, "operator": {"name": "breadth", "check_ids": ["custody"]},
        "witness": {"W2": {"custody": False}, "parent_attempt": {
            "trajectory": [], "final_state": deepcopy(opening), "termination_reason": "assistant_final",
        }},
    }
    if witness_shape == "missing":
        del original.construction["evolution"]["witness"]["parent_attempt"]
    elif witness_shape == "unfinished":
        original.construction["evolution"]["witness"]["parent_attempt"]["termination_reason"] = "plan_error"
    grader = '''CONSTRAINTS = []
SUBGOALS = [{"id": "custody", "description": "Deliver the referral"}]
def evaluate(trajectory, initial_state, final_state):
    return {"constraints": [], "subgoals": [{"id": "custody", "passed":
        final_state["Desk"]["sent"] or final_state["Desk"].get("received", False), "evidence": {}}]}
'''

    async def qualify(_context, task):
        qualified.append(task)
        task.grade_status = "failed" if task is original else "successful"
        task.grade_trustworthy = task is not original
        task.grade_fcn = grader
        task.construction["grade_feedback"] = {"feedback": [{
            "kind": "contract_defect", "owner": "query_gen", "problem": "Custody order is missing",
        }] if task is original else []}

    gen._qualify_grade = qualify
    monkeypatch.setattr(propose_stage, "propose", AsyncMock(return_value=packet))
    monkeypatch.setattr(execute_stage, "judge_candidate", AsyncMock(return_value={"accepted": True}))
    result = await gen._grade_for_commit(context, original)
    repaired = context.current_turn.current_task
    assert qualified == [original, repaired]
    rejected = parent_now_passes or witness_shape != "complete"
    assert (result is original) is rejected
    assert context.current_turn.best_task is result
    if witness_shape == "complete":
        report = repaired.construction["evolution"]["witness"]["binding_repair"]["report"]
        assert report["subgoals"][0]["passed"] is parent_now_passes
    assert original.construction["evolution"]["witness"]["W2"] == {"custody": False}
    assert "binding_repair" not in original.construction["evolution"]["witness"]
    if rejected:
        assert repaired.construction["rejection"]["reason"] == "evolution_witness_drift"
