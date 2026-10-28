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
        }}, "rejected": {}}

    async def rollout(*args, case_id, instruction, **kwargs):
        # Only the correct alternative is a rollout; near-misses are plan edits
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
    assert [case["id"] for case in task.construction["cases"]] == ["alternative"]
    failed = task.construction["contrast_repairs"]
    assert len(failed) == 2 and all(item["executor"] == "edit" for item in failed)
    assert attempted == [("alternative", contrast.ALTERNATIVE_INSTRUCTION)]


def test_repair_feedback_reaches_the_executor(monkeypatch):
    expected = True
    prompts = []

    async def run_loop(gen, context, agent, prompt, **kwargs):
        prompts.append(prompt)
        return [{"role": "assistant", "content": "Finished."}], {"Env": {"done": True}}, "assistant_final", None

    async def judge(*args, attempt, **kwargs):
        attempt.judge = Judge(decision=expected, termination_reason="assistant_final",
                              check_results={"finish": expected})

    monkeypatch.setattr(contrast.execute, "run_public_tool_loop", run_loop)
    monkeypatch.setattr(contrast.execute, "replay_attempt", lambda *args: "")
    monkeypatch.setattr(contrast.execute, "judge_backward", judge)
    asyncio.run(contrast.execute_contrast_case(
        _gen(), _context(), _task(), case_id="repair", provenance="alternative", instruction="Original brief",
        target_check_ids=["finish"], expected=expected, repair_attempt=1,
        repair_feedback='{"actual_check_results": {"finish": false}}',
    ))

    assert "actual_check_results" in prompts[0]


@pytest.mark.parametrize("case_id,provenance,has_bindings", [
    ("alternative", "alternative", False),
    ("audit_pass_finish", "alternative", True),
    ("near_miss_finish", "near_miss", True),
    ("alternative", "near_miss", True),
])
def test_initial_alternative_is_independent_of_private_binding_rows(
    monkeypatch, case_id, provenance, has_bindings,
):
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
        gen, context, task, case_id=case_id, provenance=provenance,
        instruction="Execute the assigned public case.",
    ))

    assert ("PRIVATE_BINDING_ROW_SENTINEL" in captured["prompt"]) is has_bindings
    assert ("# Frozen bindings" in captured["prompt"]) is has_bindings
    assert task.query in captured["prompt"] and "Alice is done" in captured["prompt"]
    assert "COMMITTED_PUBLIC_HISTORY" in captured["prompt"]
    assert "PUBLIC_TOOL_SCHEMA" in captured["system"]
    gen.template.build_system.assert_called_once_with(contrast.CONTRAST_AGENT_PROMPT, context.assistant_tools)


@pytest.mark.parametrize("wrapped", [False, True])
def test_plan_edits_accepts_bare_json_through_existing_parser(wrapped):
    task = _task()
    packet = {"near_misses": {"finish": {"tool_calls": [], "reply": "Alice remains pending."}}}
    gen = _gen()
    gen.agent_model_settings = lambda name: {}
    gen._run_stage = AsyncMock(return_value={"edits": {"edits": packet} if wrapped else packet})
    context = _context()
    context.assistant_tools = [{"type": "function", "function": {"name": "Env_mark"}}]

    edits = asyncio.run(contrast.plan_edits.__wrapped__(gen, context, task, {}, sub_id="edits"))

    assert edits["near_misses"]["finish"]["tool_calls"] == []
    assert gen._run_stage.call_args.kwargs["bare_json_tag"] == "edits"


def test_plan_edits_does_not_unwrap_mixed_or_invalid_payloads():
    gen = _gen()
    gen.agent_model_settings = lambda name: {}
    for payload in (
        {"edits": {"near_misses": {}}, "extra": True},
        {"edits": {"near_misses": {"unknown": {"tool_calls": [], "reply": "No."}}}},
        {"edits": "invalid JSON"},
    ):
        gen._run_stage = AsyncMock(return_value={"edits": payload})
        with pytest.raises(AssertionError):
            asyncio.run(contrast.plan_edits.__wrapped__(gen, _context(), _task(), {}, sub_id="edits"))


def test_rollout_ending_in_unexecuted_tool_call_is_repairable_not_judged(monkeypatch):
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
    with pytest.raises(contrast.ContrastCaseError, match="tool-call syntax") as caught:
        asyncio.run(contrast.execute_contrast_case(
            gen, _context(), _task(), case_id="audit_1", provenance="near_miss", instruction="Wrong version.",
            target_check_ids=["finish"], expected=False,
        ))
    judge.assert_not_awaited()
    assert caught.value.repairable


# Refusal texts copied from the Oct 10 runs
AUTHOR_ERRORS = [
    '{"Fault": {"Error": [{"Message": "ValidationError", "Detail": "Invalid bank account", "code": "6140"}], "type": "ValidationFault"}}',
    '{"Fault": {"Error": [{"Message": "ValidationError", "Detail": "Invalid credit card account", "code": "6140"}], "type": "ValidationFault"}}',
    '{"error": {"code": "CLAIM.TYPE_INVALID", "message": "Invalid claim reason", "errors": []}}',
    '{"error": {"code": "INSURANCE.NOT_ELIGIBLE", "message": "Invalid insurance provider", "errors": []}}',
    '{"error": {"code": "BUY_SHIPMENT_INVALID_RATE", "message": "A rate is required", "errors": []}}',
    '{"error": {"code": "RATE_UNSELECTABLE", "message": "Buying shipment failed: invalid or expired rate", "errors": []}}',
    '{"error": {"code": "RATE_UNSELECTABLE", "message": "Rate is no longer selectable: pricing window has lapsed", "errors": []}}',
    '{"error": {"code": "bond_not_found", "message": "No bond with id BND-178 exists.", "details": {"bond_id": "BND-178"}}}',
    '{"error_type": "business_rules_error", "error_code": "rate_not_found", "message": "Rate rat_se-1006_ups_ground not found or does not belong to this shipment."}',
    '{"errors": [{"code": "not_found", "message": "Payment order not found.", "param": "payment_order_id", "metadata": {}}]}',
    "Error calling Env_mark: missing argument",
    '{"error": {"code": "field_validation_error", "message": "to_address, from_address, and parcel are required"}}',
    '{"errors": [{"code": "invalid_param", "message": "applied_bills must be a list", "param": "applied_bills"}]}',
    '{"error": {"code": "invalid_claim", "message": "Invalid claim_reason \'x\'"}}',
    '{"errors": [{"code": "invalid_param", "message": "Line amount must be greater than 0"}]}',
]
BUSINESS_REFUSALS = [
    '{"Fault": {"Error": [{"Message": "ValidationError", "Detail": "Credit can only offset bills of the same vendor", "code": "6240"}], "type": "ValidationFault"}}',
    '{"Fault": {"Error": [{"Message": "ValidationError", "Detail": "Bill bl_212 is not open", "code": "10003"}], "type": "ValidationFault"}}',
    '{"Fault": {"Error": [{"Message": "ValidationError", "Detail": "Purchase order po_101 does not belong to vendor vendor_1003", "code": "6240"}], "type": "ValidationFault"}}',
    '{"error": {"code": "termination_invalid_for_state", "message": "Nonpayment termination requires an unpaid rental past the grace period."}}',
    '{"error_type": "business_rules_error", "error_code": "duplicate_claim", "message": "An open claim already exists for label lab_1."}',
    '{"error_type": "business_rules_error", "error_code": "label_not_delivered", "message": "Claims may only be filed against delivered labels."}',
    '{"errors": [{"code": "insufficient_funds", "message": "Insufficient available balance for this payment.", "param": "source_account"}]}',
    '{"errors": [{"code": "invalid_param", "message": "actual_amount falls outside the tolerance bounds.", "param": "actual_amount"}]}',
    '{"errors": [{"code": "invalid_state", "message": "Return is already resolved.", "param": "return_id"}]}',
    '{"error": {"code": "approval_required", "message": "Manager approval is required for refunds above the limit."}}',
]


@pytest.mark.parametrize("result", AUTHOR_ERRORS)
def test_argument_and_lookup_errors_are_not_environment_refusals(result):
    assert not contrast.is_business_refusal(result)


@pytest.mark.parametrize("result", BUSINESS_REFUSALS)
def test_business_rule_refusals_exempt_the_check(result):
    assert contrast.is_business_refusal(result)


def test_non_error_result_is_not_a_refusal():
    assert not contrast.is_business_refusal('{"id": "r1", "status": "done"}')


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
    }}, "rejected": {}}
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
    refusal = BUSINESS_REFUSALS[5]
    task = _run_edits(monkeypatch, refusal, (_edit_attempt(refusal), "mark (Env_mark) failed: " + refusal))
    assert task.construction["env_refused_checks"] == ["finish"]


def test_redo_admitted_after_a_refusal_still_becomes_a_case(monkeypatch):
    task = _run_edits(monkeypatch, BUSINESS_REFUSALS[5], (_edit_attempt('{"id": "r1"}', name="Carol"), ""))
    assert {case["id"] for case in task.construction["cases"]} == {"near_miss_finish", "alternative"}
