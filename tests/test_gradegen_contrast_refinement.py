"""Contrast repairs and edit eligibility, without model requests."""

import asyncio
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from src.gen.grade_gen import contrast
from src.gen.query_gen.query import Attempt, Judge, Task
from src.gen.task_contract import TaskCheck, TaskSpec


def _task(evidence_kind="state"):
    return Task(
        query="Finish Alice and report the outcome.",
        spec=TaskSpec(
            goal="Finish Alice", rationale="Act on the matching record", levers=[],
            checks=[TaskCheck("finish", "subgoal", "Alice is done", evidence_kind,
                              "Leave Alice pending")], required_evidence=[],
        ),
        construction={
            "tool_calls": [{"id": "mark", "tool": "Env_mark", "arguments": {"name": "Alice"}}],
            "reference_reply": "Alice is done.",
            "evidence": {"finish": {"task_description": "Finish Alice", "tool_calls_proof": ["mark"]}},
        },
    )


def _context():
    return SimpleNamespace(
        id="contrast", turns=[], current_time="2026-10-03", assistant_tools=[],
        current_turn=SimpleNamespace(init_state={"Env": {"done": False}}),
    )


def _gen():
    return SimpleNamespace(
        config=SimpleNamespace(agent_settings={}),
        contrast_agent=SimpleNamespace(name="Contrast", clone=lambda **kwargs: SimpleNamespace(name="Contrast")),
        template=SimpleNamespace(
            build_system=lambda *args: "system",
            tool_parser=SimpleNamespace(extract_tool_calls=lambda text: [], is_tool_call_attempt=lambda text: False),
        ),
        backward_judge_agent=SimpleNamespace(name="Judge"),
        logger=SimpleNamespace(logger=Mock()),
    )


def test_reply_only_non_report_negative_rejected_before_execution_or_judge(monkeypatch):
    task = _task("state")
    edited_calls = deepcopy(task.construction["tool_calls"])
    edited_calls[0]["id"] = "renamed"
    executor, judge = Mock(), AsyncMock()
    monkeypatch.setattr(contrast.execute, "execute_calls", executor)
    monkeypatch.setattr(contrast.execute, "judge_backward", judge)

    with pytest.raises(ValueError, match="reply-only edit cannot violate a check"):
        asyncio.run(contrast.execute_contrast_case(
            _gen(), _context(), task, case_id="near_miss_finish", provenance="near_miss",
            instruction="Leave Alice pending", target_check_ids=["finish"], expected=False,
            edit={"tool_calls": edited_calls, "reply": "Alice remains pending."},
        ))

    executor.assert_not_called()
    judge.assert_not_called()


def test_unchanged_call_comparison_keeps_argument_types_and_reference_bindings():
    plan = [{"id": "first", "tool": "Env_read", "arguments": {"value": 0}}]
    changed = [{"id": "first", "tool": "Env_read", "arguments": {"value": False}}]
    assert not contrast._same_tool_calls(changed, plan)

    referenced = [*plan, {"id": "next", "tool": "Env_mark", "arguments": {
        "id": {"$from": {"call": "first", "path": ["id"]}},
    }}]
    renamed = deepcopy(referenced)
    renamed[0]["id"] = "next"
    renamed[1]["id"] = "first"
    assert not contrast._same_tool_calls(renamed, referenced)
    assert contrast._same_tool_calls(deepcopy(referenced), referenced)


def test_rejected_edit_is_redone_once_then_left_to_audit(monkeypatch):
    task = _task()
    task.reference = Attempt(
        final_state={"Env": {"done": True}}, termination_reason="assistant_final",
        judge=Judge(decision=True, check_results={"finish": True}),
    )
    edit_calls, attempted = [], []

    async def plan_edits(*args, failures=None, **kwargs):
        edit_calls.append(failures)
        return {"near_misses": {"finish": {
            "tool_calls": task.construction["tool_calls"], "reply": "Alice remains pending.",
        }}, "variations": [], "rejected": {}}

    async def rollout(*args, case_id, instruction, **kwargs):
        # Contrast runs no rollout: near-misses and variations are plan edits
        attempted.append((case_id, instruction))
        return Attempt(
            trajectory=[{"role": "assistant", "content": case_id}],
            final_state={"case": case_id, "positive": True}, termination_reason="assistant_final",
        )

    async def judge(*args, attempt, **kwargs):
        positive = attempt.final_state["positive"]
        attempt.judge = Judge(decision=positive, termination_reason="assistant_final",
                              check_results={"finish": positive})

    executor = Mock()
    monkeypatch.setattr(contrast, "plan_edits", plan_edits)
    monkeypatch.setattr(contrast, "rollout_case", rollout)
    monkeypatch.setattr(contrast.execute, "execute_calls", executor)
    monkeypatch.setattr(contrast.execute, "judge_backward", judge)
    monkeypatch.setattr(contrast.execute, "replay_attempt", lambda *args: "")
    monkeypatch.setattr(contrast.evidence, "input_identity", lambda *args: {"digest": "test"})

    asyncio.run(contrast.build_contrast_cases(_gen(), _context(), task))

    executor.assert_not_called()
    # The redo names the failed check and its reason; no near-miss rollout runs
    assert edit_calls[0] is None and "reply-only" in edit_calls[1]["finish"]
    assert task.construction["cases"] == []
    failed = task.construction["contrast_repairs"]
    assert len(failed) == 2 and all(item["executor"] == "edit" for item in failed)
    assert attempted == []




def test_audit_rollouts_see_the_frozen_bindings_and_public_context(monkeypatch):
    task, context, gen = _task(), _context(), _gen()
    task.construction["evidence"]["finish"]["binding"] = {
        "assertions": [{"expected": [{"private_row": "PRIVATE_BINDING_ROW_SENTINEL"}]}],
    }
    context.assistant_tools = [{"type": "function", "function": {"name": "Env_mark"}}]
    gen.template.build_system = Mock(return_value="PUBLIC_TOOL_SCHEMA")
    gen.contrast_agent.clone = lambda **kwargs: SimpleNamespace(name="Contrast", **kwargs)
    monkeypatch.setattr(contrast, "render_turns", lambda turns: "COMMITTED_PUBLIC_HISTORY")
    captured = {}

    async def run_loop(gen, context, agent, prompt, **kwargs):
        captured.update(prompt=prompt, system=agent.instructions)
        return [{"role": "assistant", "content": "Finished."}], {"Env": {"done": True}}, "assistant_final", None

    monkeypatch.setattr(contrast.execute, "run_public_tool_loop", run_loop)
    asyncio.run(contrast.rollout_case(
        gen, context, task, case_id="audit_1", provenance="near_miss",
        instruction="Execute the assigned public case.",
    ))

    assert "PRIVATE_BINDING_ROW_SENTINEL" in captured["prompt"]
    assert task.query in captured["prompt"] and "Alice is done" in captured["prompt"]
    assert "COMMITTED_PUBLIC_HISTORY" in captured["prompt"]
    assert "PUBLIC_TOOL_SCHEMA" in captured["system"]


def test_rollout_ending_in_unexecuted_tool_call_is_not_judged(monkeypatch):
    async def rollout(*args, **kwargs):
        return Attempt(
            trajectory=[{"role": "assistant", "content": '<tool_call>{"name": "Env_mark"}</tool_call>'}],
            final_state={"Env": {"done": False}}, termination_reason="assistant_final",
        )

    judge = AsyncMock()
    gen = _gen()
    gen.template.tool_parser.is_tool_call_attempt = lambda text: "<tool_call>" in text
    monkeypatch.setattr(contrast, "rollout_case", rollout)
    monkeypatch.setattr(contrast.execute, "judge_backward", judge)
    with pytest.raises(contrast.ContrastCaseError, match="tool-call syntax"):
        asyncio.run(contrast.execute_contrast_case(
            gen, _context(), _task(), case_id="audit_1", provenance="near_miss", instruction="Wrong version.",
            target_check_ids=["finish"], expected=False,
        ))
    judge.assert_not_awaited()


# Refusal texts copied from the Oct 10 runs
AUTHOR_ERRORS = [
    '{"Fault": {"Error": [{"Message": "ValidationError", "Detail": "Invalid bank account", "code": "6140"}], "type": "ValidationFault"}}',
    '{"error": {"code": "CLAIM.TYPE_INVALID", "message": "Invalid claim reason", "errors": []}}',
    '{"error": {"code": "bond_not_found", "message": "No bond with id BND-178 exists.", "details": {"bond_id": "BND-178"}}}',
    'Error calling Env_mark: missing argument',
]
BUSINESS_REFUSALS = [
    '{"Fault": {"Error": [{"Message": "ValidationError", "Detail": "Credit can only offset bills of the same vendor", "code": "6240"}], "type": "ValidationFault"}}',
    '{"error_type": "business_rules_error", "error_code": "label_not_delivered", "message": "Claims may only be filed against delivered labels."}',
    '{"errors": [{"code": "invalid_param", "message": "actual_amount falls outside the tolerance bounds.", "param": "actual_amount"}]}',
]


@pytest.mark.parametrize("result", AUTHOR_ERRORS)
def test_argument_and_lookup_errors_are_not_environment_refusals(result):
    assert not contrast.is_business_refusal(result)


@pytest.mark.parametrize("result", BUSINESS_REFUSALS)
def test_business_rule_refusals_exempt_the_check(result):
    assert contrast.is_business_refusal(result)


def _edit_attempt(result, positive=False, name="Bob"):
    return Attempt(
        trajectory=[
            {"role": "user", "content": "q"},
            {"role": "assistant", "content": "", "tools": [{"name": "Env_mark", "arguments": {"name": name}}]},
            {"role": "tool", "content": "", "tools": [{"name": "Env_mark", "result": result}]},
        ],
        final_state={"positive": positive, "name": name}, termination_reason="assistant_final",
    )


def _run_edits(monkeypatch, first_result, second):
    task = _task()
    task.reference = Attempt(
        final_state={"Env": {"done": True}}, termination_reason="assistant_final",
        judge=Judge(decision=True, check_results={"finish": True}),
    )
    edit = {"near_misses": {"finish": {
        "tool_calls": [{"id": "mark", "tool": "Env_mark", "arguments": {"name": "Bob"}}], "reply": "Done.",
    }}, "variations": [], "rejected": {}}
    outcomes = [(_edit_attempt(first_result), "mark (Env_mark) failed: " + first_result), second]

    async def plan_edits(*args, **kwargs):
        return edit

    async def rollout(*args, case_id, **kwargs):
        return Attempt(
            trajectory=[{"role": "assistant", "content": case_id}],
            final_state={"positive": True}, termination_reason="assistant_final",
        )

    async def judge(*args, attempt, **kwargs):
        positive = attempt.final_state["positive"]
        attempt.judge = Judge(decision=positive, termination_reason="assistant_final",
                              check_results={"finish": positive})

    monkeypatch.setattr(contrast, "plan_edits", plan_edits)
    monkeypatch.setattr(contrast, "rollout_case", rollout)
    monkeypatch.setattr(contrast.execute, "execute_calls", Mock(side_effect=outcomes))
    monkeypatch.setattr(contrast.execute, "judge_backward", judge)
    monkeypatch.setattr(contrast.execute, "replay_attempt", lambda *args: "")
    monkeypatch.setattr(contrast.evidence, "input_identity", lambda *args: {"digest": "test"})
    asyncio.run(contrast.build_contrast_cases(_gen(), _context(), task))
    return task


def test_authors_own_bad_argument_does_not_exempt_the_check(monkeypatch):
    bad = AUTHOR_ERRORS[0]
    task = _run_edits(monkeypatch, bad, (_edit_attempt(bad), "mark (Env_mark) failed: " + bad))
    assert task.construction["env_refused_checks"] == []


def test_business_refusal_exempts_the_check_when_the_redo_is_refused_too(monkeypatch):
    refusal = BUSINESS_REFUSALS[1]
    task = _run_edits(monkeypatch, refusal, (_edit_attempt(refusal), "mark (Env_mark) failed: " + refusal))
    assert task.construction["env_refused_checks"] == ["finish"]


def test_redo_admitted_after_a_refusal_still_becomes_a_case(monkeypatch):
    task = _run_edits(monkeypatch, BUSINESS_REFUSALS[1], (_edit_attempt('{"id": "r1"}', name="Carol"), ""))
    assert {case["id"] for case in task.construction["cases"]} == {"near_miss_finish"}


def test_reply_only_difference_is_not_new_evidence():
    from src.gen.grade_gen.state import validate_contrast_unique

    calls_only = [{"call_id": 0, "name": "Env_mark", "arguments": "{}", "result": '{"done": true}'}]
    reference = {"id": "reference", "trajectory": calls_only, "final_state": {"Env": {}}}
    replied = {**reference, "id": "alternative", "trajectory": [
        *calls_only, {"call_id": 2, "name": "final_reply", "arguments": None, "result": "Done."},
    ]}
    with pytest.raises(ValueError, match="duplicates a development case"):
        validate_contrast_unique(replied, [reference])

