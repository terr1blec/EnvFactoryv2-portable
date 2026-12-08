"""Backward adjudication retries output defects, never the captured business execution."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from src.gen import GenContextManager
from src.gen.query_gen import execute
from src.gen.query_gen.query import Task
from src.gen.task_contract import TaskCheck, TaskSpec
from src.utils.decorator import ModelOutputError


def _verdict(**fields):
    return {
        "decision": True, "check_results": {"finish": True},
        "evidence": "The captured final state shows Alice finished without paying Bob.",
        "reasoning_content": "", **fields,
    }


def _judge(outputs, *, finalize=False):
    task = Task(
        query="Finish Alice without paying Bob.",
        spec=TaskSpec("Finish Alice", "Complete Alice's work", [], [
            TaskCheck("finish", "subgoal", "Alice is finished", "state", "Leave Alice pending"),
        ]),
    )
    opening = {"Env": {"done": False, "paid_bob": False}}
    attempt = execute.make_attempt(([
        {"name": "Env_finish", "arguments": {}, "result": {"done": True}, "ok": True},
    ], {"Env": {"done": True, "paid_bob": False}}, "assistant_final"), opening)
    context = SimpleNamespace(
        id="semantic-verdict", current_time="2026-11-24", turns=[], assistant_tools=[],
        current_turn=SimpleNamespace(init_state=opening),
    )
    gen = SimpleNamespace(
        backward_judge_agent=SimpleNamespace(name="BackwardJudge"),
        config=SimpleNamespace(output_max_retries=1, max_interaction_steps=1,
                               max_sdk_turns=1, max_tool_result_chars=1000),
        context_manager=GenContextManager(), tool_manager=Mock(), logger=Mock(),
        _active_envs=lambda context: ["Env"],
        _bind_tools=lambda agent, tools, call_tool: agent,
        _run_agent=AsyncMock(return_value=SimpleNamespace(final_output="verdict")),
        _handle_agent_output=Mock(return_value=("finalize", "max_step") if finalize else (None, "assistant_final")),
        log=AsyncMock(side_effect=[{"reasoning_content": ""}] * len(outputs) if finalize else outputs),
        _finalize=AsyncMock(side_effect=outputs) if finalize else AsyncMock(),
    )
    return gen, context, task, attempt


@pytest.mark.asyncio
@pytest.mark.parametrize("fields", [{}, {"request_satisfied": None}, {"request_satisfied": "perhaps"},
                                   {"request_satisfied": 1}, {"request_satisfied": {"satisfied": True}}])
@pytest.mark.parametrize("finalize", [False, True])
async def test_missing_or_malformed_request_verdict_retries_same_capture(fields, finalize):
    gen, context, task, attempt = _judge([
        _verdict(**fields), _verdict(request_satisfied=True),
    ], finalize=finalize)
    capture = deepcopy((attempt.trajectory, attempt.final_state, attempt.state_diff, attempt.termination_reason))
    await execute.judge_backward(gen, context, sub_id="judge", task=task, attempt=attempt)
    assert attempt.judge.request_satisfied is True
    assert attempt.judge.check_results == {"finish": True}
    assert gen._run_agent.await_count == 2
    assert (attempt.trajectory, attempt.final_state, attempt.state_diff, attempt.termination_reason) == capture
    sessions = [call.kwargs["session"] for call in gen._run_agent.await_args_list]
    assert sessions[0] is not sessions[1]
    assert gen._finalize.await_count == (2 if finalize else 0)
    gen.tool_manager.call_tool.assert_not_called()


@pytest.mark.asyncio
async def test_explicit_unknown_remains_unknown_without_output_retry():
    gen, context, task, attempt = _judge([_verdict(request_satisfied="unknown")])
    await execute.judge_backward(gen, context, sub_id="judge", task=task, attempt=attempt)
    assert attempt.judge.decision is True
    assert attempt.judge.check_results == {"finish": True}
    assert attempt.judge.request_satisfied is None
    assert attempt.judge.termination_reason == "assistant_final"
    assert attempt.judge.request_gap["quote"] == ""
    assert gen._run_agent.await_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("checks_pass, semantic", [(True, False), (False, True)])
async def test_independent_request_verdict_is_not_the_check_conjunction(checks_pass, semantic):
    gen, context, task, attempt = _judge([_verdict(
        decision=checks_pass, check_results={"finish": checks_pass}, request_satisfied=semantic,
        request_gap={"quote": "without paying Bob", "problem": "Bob was paid."},
    )])
    await execute.judge_backward(gen, context, sub_id="judge", task=task, attempt=attempt)
    assert attempt.judge.decision is checks_pass
    assert attempt.judge.request_satisfied is semantic
    assert gen._run_agent.await_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("fields", [{}, {"request_satisfied": True, "check_results": {"finish": False}}])
async def test_exhausted_or_contradictory_outputs_do_not_leave_valid_labels(fields):
    invalid = _verdict(**fields)
    gen, context, task, attempt = _judge([invalid, invalid])
    attempt.judge.request_satisfied = True
    attempt.judge.check_results = {"finish": True}
    with pytest.raises(ModelOutputError):
        await execute.judge_backward(gen, context, sub_id="judge", task=task, attempt=attempt)
    assert gen._run_agent.await_count == 2
    assert attempt.judge.termination_reason == "missing_verdict"
    assert attempt.judge.decision is False
    assert attempt.judge.request_satisfied is None
    assert attempt.judge.check_results == {}
    gen.tool_manager.call_tool.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("gap", [None, {}, "not JSON", [], "\"bare problem\"",
                                  {"quote": "another request", "problem": "Bob was paid"},
                                  {"quote": "without paying Bob", "problem": ""},
                                  {"quote": "without paying Bob", "problem": 1}])
async def test_malformed_request_gap_retries_only_the_verdict(gap):
    valid_gap = {"quote": "without paying Bob", "problem": "Bob was paid"}
    gen, context, task, attempt = _judge([
        _verdict(request_satisfied=False, request_gap=gap),
        _verdict(request_satisfied=False, request_gap=valid_gap),
    ])
    capture = deepcopy((attempt.trajectory, attempt.final_state, attempt.state_diff))
    await execute.judge_backward(gen, context, sub_id="judge", task=task, attempt=attempt)
    assert gen._run_agent.await_count == 2
    assert attempt.judge.request_satisfied is False and attempt.judge.request_gap == valid_gap
    assert (attempt.trajectory, attempt.final_state, attempt.state_diff) == capture
    gen.tool_manager.call_tool.assert_not_called()


@pytest.mark.asyncio
async def test_exhausted_mutating_verification_publishes_no_valid_labels():
    verdict = _verdict(request_satisfied=True)
    gen, context, task, attempt = _judge([verdict, verdict])
    dispatch = None

    def bind(agent, tools, call_tool):
        nonlocal dispatch
        dispatch = call_tool
        return agent

    async def verify(*args, **kwargs):
        dispatch(SimpleNamespace(name="Env_finish", arguments={}))
        return SimpleNamespace(final_output="verdict")

    gen._bind_tools = bind
    gen._run_agent.side_effect = verify
    gen.tool_manager.resolve_server.return_value = "Env"
    gen.tool_manager.get_config.return_value = deepcopy(attempt.final_state["Env"])
    gen.tool_manager.close_client.return_value = {"done": True, "paid_bob": True}
    capture = deepcopy((attempt.trajectory, attempt.final_state, attempt.state_diff))
    with pytest.raises(ModelOutputError, match="verification changed the state"):
        await execute.judge_backward(gen, context, sub_id="judge", task=task, attempt=attempt)
    assert gen._run_agent.await_count == 2
    assert attempt.judge.decision is False and attempt.judge.check_results == {}
    assert attempt.judge.request_satisfied is None and attempt.judge.request_gap == {}
    assert attempt.judge.termination_reason == "missing_verdict"
    assert (attempt.trajectory, attempt.final_state, attempt.state_diff) == capture


@pytest.mark.asyncio
@pytest.mark.parametrize("satisfied", [True, False])
async def test_focused_readjudication_keeps_verdict_independent_of_previous_labels_and_binding(satisfied):
    gen, context, task, attempt = _judge([_verdict(
        decision=satisfied, check_results={"finish": satisfied}, request_satisfied=satisfied,
    )])
    task.construction["evidence"] = {"finish": {"binding": {"private_observer_marker": "hidden_binding"}}}
    task.construction["grade_feedback"] = {"feedback": [{"private_label_marker": "hidden_label"}]}
    attempt.judge.check_results = {"finish": not satisfied}
    capture = deepcopy((attempt.trajectory, attempt.final_state, attempt.state_diff))
    await execute.judge_backward(
        gen, context, sub_id="adjudication", task=task, attempt=attempt, disputed_check_ids=["finish"],
    )
    assert attempt.judge.check_results == {"finish": satisfied}
    assert attempt.judge.request_satisfied is satisfied
    assert gen._run_agent.await_count == 1
    prompt = gen._run_agent.await_args.kwargs["input"]
    assert "hidden_binding" not in prompt and "hidden_label" not in prompt
    assert (attempt.trajectory, attempt.final_state, attempt.state_diff) == capture
    gen.tool_manager.call_tool.assert_not_called()


@pytest.mark.asyncio
async def test_unknown_readjudication_check_cannot_spend_model_calls():
    gen, context, task, attempt = _judge([_verdict(request_satisfied=True)])
    with pytest.raises(ValueError, match="Unknown re-adjudication checks"):
        await execute.judge_backward(
            gen, context, sub_id="adjudication", task=task, attempt=attempt,
            disputed_check_ids=["not_in_frozen_design"],
        )
    gen._run_agent.assert_not_awaited()
    gen.tool_manager.call_tool.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("original,current,quote,problem", [
    ("Bill October's six lines on standard terms.", "Prepare October's six-line draft.",
     "Bill October's six lines", "Only a draft exists; the six lines remain unbilled"),
    ("Explain the preview before posting.", "Preview and post the charges.",
     "Explain the preview before posting", "The explanation was given only after posting"),
    ("Record 2 EA and supplier status ISSUED.", "Record the credit quantity.",
     "supplier status ISSUED", "The material supplier fact was silently replaced with unapplied"),
])
async def test_original_request_gap_survives_check_passing_rewritten_candidate(original, current, quote, problem):
    gap = {"quote": quote, "problem": problem}
    gen, context, task, attempt = _judge([_verdict(request_satisfied=False, request_gap=gap)])
    task.query = current
    task.construction.update(original_request=original, evidence={"finish": {"binding": {"hidden_marker": "PRIVATE_BINDING"}}})
    capture = deepcopy((attempt.trajectory, attempt.final_state, attempt.state_diff))

    await execute.judge_backward(gen, context, sub_id="original-scope", task=task, attempt=attempt)

    assert attempt.judge.decision is True and attempt.judge.check_results == {"finish": True}
    assert attempt.judge.request_satisfied is False and attempt.judge.request_gap == gap
    assert gen._run_agent.await_count == 1
    delivered = gen._run_agent.await_args.kwargs["input"]
    assert original in delivered and current in delivered and "PRIVATE_BINDING" not in delivered
    assert (attempt.trajectory, attempt.final_state, attempt.state_diff) == capture
    gen.tool_manager.call_tool.assert_not_called()

    # A quoted obligation removed from the wording remains blocking at the next owner.
    from src.gen.grade_gen.evidence import trial
    from tests.test_gradegen_qualification_gates import _context, _generator

    grade_context = _context()
    grade_context.query = current
    grade_context.evidence["finish"]["task_description"] = current
    grade_context.initial_state = context.current_turn.init_state
    grade_context.trials[0] = trial(attempt, "reference", "reference", target_check_ids=["finish"])
    implementation = 'def evaluate(t, i, f):\n    return verdict({"finish": f["Env"]["done"] is True})\n'
    grader, seen = _generator(
        grade_context, implementations=[implementation], rounds=[], cases={}, max_repairs=0,
    )
    with pytest.raises(ValueError, match="QueryGen contract review"):
        await grader._generate(grade_context)
    finding = next(item for item in grade_context.grade_feedback["feedback"]
                   if item["kind"] == "contract_defect")
    assert finding["owner"] == "query_gen" and finding["quote"] == quote
    assert problem in finding["problem"] and not grade_context.trustworthy
    assert not seen.stages and not seen.executions


@pytest.mark.asyncio
async def test_explicit_design_restart_does_not_inherit_an_unrelated_original_obligation():
    gen, context, task, attempt = _judge([_verdict(request_satisfied=True)])
    prior = Task(query="Bill the work immediately.", spec=deepcopy(task.spec))
    task.query = "Stage the work for billing when issuance opens."
    context.current_turn.tasks = [prior, task]

    await execute.judge_backward(gen, context, sub_id="redesign", task=task, attempt=attempt)

    assert attempt.judge.request_satisfied is True
    delivered = gen._run_agent.await_args.kwargs["input"]
    assert task.query in delivered and prior.query not in delivered
    assert gen._run_agent.await_count == 1


@pytest.mark.asyncio
async def test_original_scope_does_not_authorize_a_foreign_request_gap():
    original = "Finish Alice and preserve Bob."
    valid = {"quote": "preserve Bob", "problem": "Bob was changed"}
    gen, context, task, attempt = _judge([
        _verdict(request_satisfied=False, request_gap={"quote": "Refund Carol", "problem": "Not refunded"}),
        _verdict(request_satisfied=False, request_gap=valid),
    ])
    task.query = "Finish Alice."
    task.construction["original_request"] = original

    await execute.judge_backward(gen, context, sub_id="scope-quote", task=task, attempt=attempt)

    assert attempt.judge.request_gap == valid and gen._run_agent.await_count == 2
    gen.tool_manager.call_tool.assert_not_called()
