"""Qualified task measurements use reward code and keep uncertain failures out of routing."""

import asyncio
import hashlib
from copy import deepcopy
from dataclasses import asdict
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from agents import ModelSettings

from src.gen.grade_gen import evidence
from src.gen.query_gen import execute
from src.gen.query_gen.query import Attempt, Judge, Task
from src.gen.task_contract import TaskCheck, TaskSpec
from src.utils.hashing import sha256_json


GRADE = """CONSTRAINTS = []
SUBGOALS = [{"id": "finish", "description": "Mark Alice done."}]
def evaluate(trajectory, initial_state, final_state):
    return {"constraints": [], "subgoals": [{"id": "finish", "passed": final_state["Env"]["done"], "evidence": {}}]}
"""


def _fixture(monkeypatch):
    task = Task(
        query="Mark Alice done.", validity_status="valid", candidate_index=2,
        spec=TaskSpec("PRIVATE design", "PRIVATE rationale", [],
                      [TaskCheck("finish", "subgoal", "Alice is done", "state", "Leave pending")]),
        reference=Attempt(trajectory=_trajectory(), final_state={"Env": {"done": True}},
                          termination_reason="assistant_final", judge=Judge(decision=True)),
        grade_status="successful", grade_trustworthy=True, grade_fcn=GRADE,
        grade_spec={"constraints": [], "subgoals": [{"id": "finish", "description": "Mark Alice done."}]},
        construction={"input_identity": {"digest": "frozen"}, "evidence": {"finish": {
            "task_description": "Mark Alice done.", "basis": "The public status field records done.",
        }}},
    )
    task.construction["qualification"] = {
        "status": "qualified", "input_sha256": "frozen",
        "contract_sha256": sha256_json(asdict(task.spec)),
        "evidence_sha256": evidence.qualification_evidence_digest(task),
        "grade_spec_sha256": sha256_json(task.grade_spec),
        "grade_fcn_sha256": hashlib.sha256(task.grade_fcn.encode()).hexdigest(),
    }
    context = SimpleNamespace(id="measure", turns=[], current_time="2026-10-12", assistant_tools=[],
                              current_turn=SimpleNamespace(init_state={"Env": {"done": False}}))
    gen = SimpleNamespace(
        config=SimpleNamespace(max_interaction_steps=8, max_agent_turns=1, max_repeated_results=3,
                               max_shown_tool_response_len=1000, max_history_chars=5000),
        propose_agent=SimpleNamespace(clone=lambda **kwargs: SimpleNamespace(**kwargs)),
        backward_judge_agent=SimpleNamespace(name="BackwardJudgeAgent"),
        agent_model_settings=lambda name: ModelSettings(max_tokens=100),
        _active_envs=lambda ctx: ["Env"], tool_manager=SimpleNamespace(validate_config=lambda *args: "Successfully checked"),
        template=SimpleNamespace(name="generator", build_system=lambda prompt, tools: pytest.fail("generator template")),
        context_manager=SimpleNamespace(close_session=Mock()),
        logger=SimpleNamespace(logger=Mock(), add_log=Mock()),
    )
    monkeypatch.setattr(evidence, "input_identity", lambda *args: {"digest": "frozen"})
    return gen, context, task


POLICY = execute.Policy("vllm", "Qwen3.5", SimpleNamespace(name="policy", build_system=lambda prompt, tools: prompt),
                        SimpleNamespace(model="checkpoint-42"), ModelSettings(max_tokens=100), 4)


def _trajectory():
    return [{"role": "user", "content": "Mark Alice done."},
            {"role": "assistant", "content": "Done.", "tools": []}]


def _run_result(done=True, termination="assistant_final"):
    return _trajectory(), {"Env": {"done": done}}, termination, {}


@pytest.mark.parametrize("successes,band", [(4, "easy"), (3, "easy"), (2, "mixed"), (1, "mixed"), (0, "very_hard")])
def test_grade_scoring_uses_public_policy_and_complete_coverage(monkeypatch, successes, band):
    gen, context, task = _fixture(monkeypatch)
    opening, reference = deepcopy(context.current_turn.init_state), deepcopy(task.reference)
    run = AsyncMock(side_effect=[_run_result(index < successes) for index in range(4)])
    monkeypatch.setattr(execute, "run_public_tool_loop", run)

    async def judge(gen, ctx, *, task, attempt, **kwargs):
        assert kwargs["public_audit"] is True and kwargs["route_owner"] is True
        attempt.judge = Judge(decision=False, owner="propose", check_results={"finish": False},
                              evidence="The requested Alice status remains pending.")

    monkeypatch.setattr(execute, "judge_backward", judge)
    assessment = asyncio.run(execute.assess_task(gen, context, task, POLICY))
    assert assessment["status"] == "complete" and assessment["band"] == band
    assert assessment["successes"] == successes and assessment["resolved"] == 4
    assert assessment["counts"]["confirmed_failure"] == 4 - successes
    assert all(call.kwargs["raise_on_error"] for call in run.await_args_list)
    assert len({call.kwargs["sub_id"] for call in run.await_args_list}) == 4
    assert context.current_turn.init_state == opening and task.reference == reference
    # The solver runs in the policy's template; the generator's stays untouched.
    assert all(call.args[0].template is POLICY.template for call in run.await_args_list)
    assert gen.template.name == "generator"
    agent = run.await_args.args[2]
    assert agent.model.model == "checkpoint-42" and "PRIVATE" not in agent.instructions
    assert all("PRIVATE" not in call.args[3] for call in run.await_args_list)
    assert assessment["protocol"]["model"] == "checkpoint-42"
    assert gen.logger.add_log.call_count == 4
    assert all("attempt" not in trial for trial in assessment["trials"])
    assert assessment["protocol"]["model_family"] == "Qwen3.5"
    assert "assessment" not in task.construction


@pytest.mark.parametrize("judge", [
    Judge(decision=True, check_results={"finish": True}),
    Judge(decision=False, owner="design", check_results={"finish": False}, evidence="Unsupported obligation"),
    Judge(decision=False, owner="propose", check_results={"finish": True}, evidence="Another mistake"),
])
def test_disputed_grader_failures_cannot_drive_evolution(monkeypatch, judge):
    gen, context, task = _fixture(monkeypatch)
    monkeypatch.setattr(execute, "run_public_tool_loop", AsyncMock(return_value=_run_result(False)))

    async def audit(*args, attempt, **kwargs):
        attempt.judge = deepcopy(judge)

    monkeypatch.setattr(execute, "judge_backward", audit)
    result = asyncio.run(execute.assess_task(gen, context, task, POLICY))
    assert result["status"] == "incomplete" and result["band"] == "unknown"
    assert result["counts"]["disputed"] == 4 and result["resolved"] == 0
    assert task.validity_status == "valid" and task.grade_trustworthy is True


@pytest.mark.parametrize("stage", ["solver", "judge", "grader"])
def test_errors_are_unknown_and_preserve_the_qualified_parent(monkeypatch, stage):
    gen, context, task = _fixture(monkeypatch)
    run = AsyncMock(return_value=_run_result(False))
    if stage == "solver":
        run.side_effect = RuntimeError("provider unavailable")
    if stage == "grader":
        # Reference passes; these solver worlds cannot be evaluated.
        run.return_value = _trajectory(), {"Env": {}}, "assistant_final", {}
    monkeypatch.setattr(execute, "run_public_tool_loop", run)
    monkeypatch.setattr(execute, "judge_backward", AsyncMock(side_effect=RuntimeError("judge unavailable")))
    result = asyncio.run(execute.assess_task(gen, context, task, POLICY))
    assert result["counts"]["unknown"] == 4 and result["status"] == "incomplete"
    assert result["band"] == "unknown" and task.grade_trustworthy is True
    assert all(trial.get("error") for trial in result["trials"])


@pytest.mark.parametrize("change", ["unqualified", "grader", "spec", "opening", "evidence", "reference"])
def test_untrusted_or_drifted_tasks_make_no_model_calls(monkeypatch, change):
    gen, context, task = _fixture(monkeypatch)
    if change == "unqualified":
        task.grade_trustworthy = False
    elif change == "grader":
        task.grade_fcn += "# changed"
    elif change == "spec":
        task.spec.goal = "changed"
    elif change == "opening":
        monkeypatch.setattr(evidence, "input_identity", lambda *args: {"digest": "changed"})
    elif change == "evidence":
        task.construction["evidence"]["finish"]["basis"] = "changed"
    else:
        task.reference.final_state["Env"]["done"] = False
        task.construction["qualification"]["evidence_sha256"] = evidence.qualification_evidence_digest(task)
    run = AsyncMock()
    monkeypatch.setattr(execute, "run_public_tool_loop", run)
    result = asyncio.run(execute.assess_task(gen, context, task, POLICY))
    assert result["status"] == "skipped" and result["band"] == "unknown" and result["trials"] == []
    run.assert_not_awaited()


def test_a_complete_same_protocol_assessment_is_skipped_without_model_calls(monkeypatch):
    gen, context, task = _fixture(monkeypatch)
    run = AsyncMock(return_value=_run_result())
    monkeypatch.setattr(execute, "run_public_tool_loop", run)
    first = asyncio.run(execute.assess_task(gen, context, task, POLICY))
    task.construction["assessments"] = [first]
    second = asyncio.run(execute.assess_task(gen, context, task, POLICY))
    assert first["status"] == "complete" and second["status"] == "skipped" and second["trials"] == []
    assert run.await_count == 4
    task.construction["assessments"] = [{**first, "status": "incomplete"}]
    assert asyncio.run(execute.assess_task(gen, context, task, POLICY))["status"] == "complete"


def test_one_unknown_trial_does_not_void_the_band_but_two_do(monkeypatch):
    gen, context, task = _fixture(monkeypatch)
    results = [_run_result(), _run_result(), _run_result(), RuntimeError("provider unavailable")]
    monkeypatch.setattr(execute, "run_public_tool_loop", AsyncMock(side_effect=results))
    result = asyncio.run(execute.assess_task(gen, context, task, POLICY))
    assert (result["status"], result["band"], result["resolved"], result["successes"]) == ("complete", "easy", 3, 3)
    assert result["counts"]["unknown"] == 1
    results = [_run_result(), _run_result(), RuntimeError("down"), RuntimeError("down")]
    monkeypatch.setattr(execute, "run_public_tool_loop", AsyncMock(side_effect=results))
    result = asyncio.run(execute.assess_task(gen, context, task, POLICY))
    assert (result["status"], result["band"], result["resolved"]) == ("incomplete", "unknown", 2)


@pytest.mark.parametrize("termination", ["max_step", "repeated_failure"])
def test_clean_budget_exhaustion_is_a_protocol_failure(monkeypatch, termination):
    gen, context, task = _fixture(monkeypatch)
    monkeypatch.setattr(execute, "run_public_tool_loop", AsyncMock(return_value=_run_result(False, termination)))
    audit = AsyncMock()
    monkeypatch.setattr(execute, "judge_backward", audit)
    result = asyncio.run(execute.assess_task(gen, context, task, POLICY))
    assert result["counts"]["confirmed_failure"] == 4 and result["band"] == "very_hard"
    audit.assert_not_called()


def _crashed(final_state):
    trajectory = _trajectory()[:1] + [
        {"role": "assistant", "content": "", "tools": [{"name": "Env_mark", "arguments": {}}]},
        {"role": "tool", "content": "", "tools": [{"name": "Env_mark", "result": "Error calling Env_mark: crash"}]},
        _trajectory()[-1],
    ]
    return trajectory, final_state, "assistant_final", {}


def test_a_passing_trial_that_hit_a_tool_crash_is_a_success_with_the_crash_recorded(monkeypatch):
    gen, context, task = _fixture(monkeypatch)
    monkeypatch.setattr(execute, "run_public_tool_loop", AsyncMock(return_value=_crashed({"Env": {"done": True}})))
    result = asyncio.run(execute.assess_task(gen, context, task, POLICY))
    assert result["counts"]["success"] == 4 and result["band"] == "easy"
    assert all(trial["crash"].startswith("Error calling Env_mark") and trial["tools"] == ["Env_mark"]
               for trial in result["trials"])


def test_a_failing_trial_with_a_tool_crash_is_unknown(monkeypatch):
    gen, context, task = _fixture(monkeypatch)
    monkeypatch.setattr(execute, "run_public_tool_loop", AsyncMock(return_value=_crashed({"Env": {"done": False}})))
    audit = AsyncMock()
    monkeypatch.setattr(execute, "judge_backward", audit)
    result = asyncio.run(execute.assess_task(gen, context, task, POLICY))
    assert result["counts"]["unknown"] == 4 and result["band"] == "unknown"
    assert all(trial["error"].startswith("Tool exception: Error calling Env_mark") for trial in result["trials"])
    audit.assert_not_called()


def test_public_backward_audit_omits_private_events_design_and_reference_proof(monkeypatch):
    from src.gen import GenContextManager

    gen, context, task = _fixture(monkeypatch)
    gen.config.max_retries = 0
    context.current_scenario = SimpleNamespace(phases=[
        SimpleNamespace(id="phase_0", event=SimpleNamespace(description="PRIVATE event", scheduled_at="now")),
        SimpleNamespace(id="phase_1", event=SimpleNamespace(description="PRIVATE future", scheduled_at="later")),
    ])
    task.covered = ["phase_0"]
    task.construction["evidence"]["finish"]["tool_calls_proof"] = "PRIVATE reference"
    gen.context_manager = GenContextManager()
    gen.logger.reset_run, gen.logger.flush_run = Mock(), Mock()
    gen._run_agent = AsyncMock(return_value=SimpleNamespace(final_output="done"))
    gen.log = AsyncMock(return_value={"reasoning_content": "", "decision": False,
                                    "evidence": "Unsupported obligation", "owner": "design",
                                    "check_results": {"finish": False}})
    gen._handle_agent_output = lambda *args, **kwargs: (None, "assistant_final")
    attempt = Attempt(trajectory=_trajectory(), final_state={"Env": {"done": False}},
                      termination_reason="assistant_final")
    try:
        asyncio.run(execute.judge_backward(gen, context, sub_id="audit", task=task, attempt=attempt,
                                          route_owner=True, public_audit=True))
        prompt = gen._run_agent.await_args.kwargs["input"]
        assert "PRIVATE" not in prompt
        assert "hypotheses, not authority" in prompt and "discoverable records" in prompt
        assert "The public status field" in prompt and attempt.judge.owner == "design"
    finally:
        gen.context_manager.close_session(context.id)


def test_trials_of_one_measurement_overlap(monkeypatch):
    gen, context, task = _fixture(monkeypatch)
    active, peaks = [], []

    async def run(*args, **kwargs):
        active.append(kwargs["sub_id"])
        peaks.append(len(active))
        await asyncio.sleep(0.01)
        active.remove(kwargs["sub_id"])
        return _run_result()

    monkeypatch.setattr(execute, "run_public_tool_loop", run)
    result = asyncio.run(execute.assess_task(gen, context, task, POLICY))
    assert result["successes"] == 4 and max(peaks) == 4


def test_a_malformed_call_is_the_solvers_mistake_not_a_tool_crash():
    from src.utils.tool_result import is_tool_crash
    assert not is_tool_crash("Error calling desk_get: unknown tool for environment desk. Available tools: []")
    assert not is_tool_crash("Error calling desk_list: Desk.list() got an unexpected keyword argument 'when'")
    assert is_tool_crash("Error calling desk_quote: could not convert string to float: 'txn_1'")
    assert not is_tool_crash('{"error": "not found"}')
