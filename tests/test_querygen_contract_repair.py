"""Audit feedback returns to QueryGen without changing a request or its reference."""

from copy import deepcopy
from dataclasses import asdict
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.gen.query_gen import execute, propose
from src.gen.query_gen.query import Attempt, Judge, Task, Turn
from src.gen.query_gen.run import QueryGen
from src.gen.task_contract import TaskCheck, TaskSpec


def setup():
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
    gen, context, original, packet, qualified = setup()
    if drift in ("request", "reference_reply"):
        packet["task"][drift] = "Done."
    elif drift == "tool_calls":
        packet["tool_calls"][0]["arguments"] = {"other": True}
    elif drift == "rejection":
        packet = {"rejection": {"reason": "inaccessible_evidence", "evidence": "No event exists."}}
    else:
        packet["evidence"] = deepcopy(original.construction["evidence"])
    monkeypatch.setattr(propose, "propose", AsyncMock(return_value=packet))
    review = AsyncMock(side_effect=AssertionError("A drifted repair must not reach Review"))
    monkeypatch.setattr(execute, "judge_candidate", review)
    assert await gen._grade_for_commit(context, original) is original
    assert context.current_turn.best_task is original and qualified == [original]
    assert context.current_turn.current_task.validity_status == "defect"


@pytest.mark.asyncio
async def test_rejected_rebind_does_not_replace_the_judged_parent(monkeypatch):
    gen, context, original, packet, qualified = setup()
    monkeypatch.setattr(propose, "propose", AsyncMock(return_value=packet))
    monkeypatch.setattr(execute, "judge_candidate", AsyncMock(return_value={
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
    gen, context, original, _, _ = setup()

    async def qualify(_context, task):
        task.grade_status = status
        task.construction["grade_feedback"] = {"feedback": feedback}

    gen._qualify_grade = qualify
    proposal = AsyncMock(side_effect=AssertionError("No contract repair is authorized"))
    monkeypatch.setattr(propose, "propose", proposal)
    assert await gen._grade_for_commit(context, original) is original
    assert context.current_turn.tasks == [original]


@pytest.mark.asyncio
async def test_repair_budget_bounds_repeated_contract_findings(monkeypatch):
    gen, context, original, packet, _ = setup()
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
    monkeypatch.setattr(propose, "propose", AsyncMock(side_effect=propose_again))
    monkeypatch.setattr(execute, "judge_candidate", AsyncMock(return_value={"accepted": True}))
    result = await gen._grade_for_commit(context, original)
    assert len(qualified) == 1 + gen.config.max_repairs
    assert result is context.current_turn.best_task and result is qualified[-1]
    assert not result.grade_trustworthy


@pytest.mark.asyncio
async def test_a_repaired_parent_is_selected_without_triggering_evolution_fallback(monkeypatch):
    gen, context, original, packet, _ = setup()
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
    monkeypatch.setattr(propose, "propose", AsyncMock(return_value=packet))
    monkeypatch.setattr(execute, "judge_candidate", AsyncMock(return_value={"accepted": True}))
    repaired = await gen.construct(context)
    assert repaired is context.current_turn.best_task and repaired is not original
    assert qualified == [original, repaired]


@pytest.mark.parametrize("boundary", ["propose", "judge"])
@pytest.mark.asyncio
async def test_binding_provider_failure_stops_repairs_without_losing_classification(monkeypatch, boundary):
    from litellm import BadRequestError
    from src.gen.query_gen import review

    gen, context, original, packet, _ = setup()
    error = BadRequestError("Insufficient Balance", model="test", llm_provider="deepseek")
    if boundary == "propose":
        monkeypatch.setattr(propose, "propose", AsyncMock(side_effect=error))
    else:
        for role in ("review", "backward_judge", "forward_judge"):
            setattr(gen, role + "_agent", SimpleNamespace(name=role))

        async def backward(_gen, _context, *, task, attempt, **kwargs):
            attempt.judge = Judge(decision=True, check_results={"custody": True})

        monkeypatch.setattr(propose, "propose", AsyncMock(return_value=packet))
        monkeypatch.setattr(review, "review", AsyncMock(side_effect=error))
        monkeypatch.setattr(execute, "judge_backward", backward)
        monkeypatch.setattr(execute, "judge_forward", AsyncMock(return_value={"decision": True}))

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

    gen, context, original, packet, _ = setup()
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
    monkeypatch.setattr(propose, "propose", AsyncMock(return_value=packet))
    monkeypatch.setattr(execute, "judge_candidate", AsyncMock(return_value={"accepted": True}))
    repaired = await gen._grade_for_commit(context, original)

    assert repaired is context.current_turn.best_task and repaired is not original
    assert repaired.grade_trustworthy and repaired.grade_status == "successful"
    grader = compile_grade_fcn(repaired.grade_fcn)
    assert grader.evaluate([], before, delivered).reward == 1
    assert grader.evaluate([], before, wrong_order).reward == 0
