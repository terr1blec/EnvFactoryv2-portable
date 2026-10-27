"""Failed writes stay visible; audit captures cannot silently lose state changes."""

import asyncio
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from agents import RunContextWrapper

from src.gen.grade_gen import GradeGenContext
from src.gen.grade_gen import contrast
from src.gen.grade_gen.evidence import qualification_evidence_digest, qualification_problem, run_audit_case
from src.gen.grade_gen.instructions import (
    get_audit_agent_instructions, get_grade_agent_instructions, query_block, shared_task_context,
)
from src.gen.grade_gen.state import select_evidence_envs
from src.gen.task_contract import TaskCheck, TaskSpec
from src.utils.hashing import sha256_json, sha256_text


@pytest.mark.parametrize("bound", [False, True])
def test_grading_roles_share_task_prefix_and_expose_the_mode_interface(bound):
    query = "Pay Alice 1500 USD."
    evidence = {"pay": {"task_description": query}}
    if bound:
        evidence["pay"]["binding"] = {
            "assertions": [{
                "id": "facts", "op": "rows_equal", "scope": "Alice's payments",
                "fields": ["subject", "amount", "currency"],
                "expected": [{"subject": "Alice", "amount": 1500, "currency": "USD"}],
                "sources": [{"kind": "request", "quote": query}],
            }],
            "allowed_variation": "Generated payment IDs and ordering may differ.",
        }
    context = GradeGenContext(
        id="shared-evidence", query=query, initial_state={"Env": {"payments": []}},
        spec=TaskSpec(goal=query, rationale="Pay the requested amount", levers=[], checks=[
            TaskCheck("pay", "subgoal", query, "state", "Pay another person"),
        ]),
        evidence=evidence,
    )
    wrapper = RunContextWrapper(context=context)
    grade = get_grade_agent_instructions(wrapper, None)
    audit = get_audit_agent_instructions(wrapper, None)
    shared = shared_task_context(context) + "\n\n" + query_block(context)
    assert grade.startswith(shared + "\n\n# Role")
    assert audit.startswith(shared + "\n\n# Role")
    interface = "Define observe(check_id, assertion_id, trajectory, initial_state, final_state)." if bound else (
        "Define evaluate(trajectory, initial_state, final_state)"
    )
    assert interface in grade
    if bound:
        assert "Define evaluate(trajectory, initial_state, final_state)" not in grade


@pytest.mark.parametrize("result", [
    '{"error": "write committed before validation failed"}',
    "Error calling Other_update: validation failed after writing",
])
def test_failed_call_environment_is_part_of_fixed_evidence(result):
    assert select_evidence_envs(
        ["Main", "Other"], ["Main"],
        [[{"name": "Other_update", "arguments": {}, "result": result, "ok": False}]],
    ) == ["Main", "Other"]


def test_failed_builtin_call_environment_is_part_of_fixed_evidence():
    assert select_evidence_envs(
        ["Main"], ["Main"],
        [[{"name": "Builtin_update", "result": '{"error": "partial write"}'}]],
        builtin_envs=["Builtin"],
    ) == ["Main", "Builtin"]


def _capture(monkeypatch, *, final=None, trajectory=None, scope=("Main",)):
    opening = {
        "Main": {"done": False},
        "Other": {"account": {"closed": False, "balance": 100}},
    }
    case = {
        "id": "audit_1", "provenance": "near_miss",
        "trajectory": deepcopy(trajectory or []),
        "final_state": deepcopy(final if final is not None else {
            **opening, "Main": {"done": True},
        }),
        "state_diff": "original full-world diff",
        "judge_decision": False, "check_results": {"finish": False},
    }
    runner = AsyncMock(return_value=case)
    monkeypatch.setattr(contrast, "execute_contrast_case", runner)
    context = SimpleNamespace(current_turn=SimpleNamespace(init_state=opening))
    grade_context = SimpleNamespace(
        initial_state={env: deepcopy(opening[env]) for env in scope},
        trials=[{"id": "reference", "provenance": "reference"}], audit_trials=[],
    )
    challenge = {"check_id": "finish", "expect": "fail", "instruction": "Leave Main unfinished."}

    def execute():
        return asyncio.run(run_audit_case(
            SimpleNamespace(), context, object(), grade_context, challenge, "audit_1",
        ))

    return execute, case, runner


@pytest.mark.parametrize("result", [
    '{"balance": 100}', '{"error": "read unavailable"}',
])
def test_unchanged_unused_state_may_be_narrowed_but_full_read_trajectory_survives(monkeypatch, result):
    event = {"call_id": 0, "name": "Other_read", "arguments": {}, "result": result}
    execute, _, runner = _capture(monkeypatch, trajectory=[event])

    admitted = execute()

    assert admitted["final_state"] == {"Main": {"done": True}}
    assert admitted["trajectory"] == [event]
    assert "Main" in admitted["state_diff"] and "Other" not in admitted["state_diff"]
    assert runner.await_args.kwargs["target_check_ids"] == ["finish"]
    assert runner.await_args.kwargs["baseline"]["id"] == "reference"


@pytest.mark.parametrize("trajectory", [[], [{
    "call_id": 0, "name": "Other_update", "arguments": {"closed": True},
    "result": '{"error": "update failed after commit"}', "ok": False,
}]])
def test_changed_outside_state_is_rejected_before_it_can_be_discarded(monkeypatch, trajectory):
    execute, produced, _ = _capture(monkeypatch, final={
        "Main": {"done": True}, "Other": {"account": {"closed": True, "balance": 100}},
    }, trajectory=trajectory)
    complete = deepcopy(produced)

    with pytest.raises(ValueError, match="outside the fixed grader evidence scope.*Other"):
        execute()

    # A rejected capture retains the evidence that explained the rejection.
    assert produced == complete


def test_outside_boolean_number_change_is_not_hidden_by_python_equality(monkeypatch):
    execute, _, _ = _capture(monkeypatch, final={
        "Main": {"done": True}, "Other": {"account": {"closed": 0, "balance": 100}},
    })
    with pytest.raises(ValueError, match="outside the fixed grader evidence scope.*Other"):
        execute()


@pytest.mark.parametrize("final, diagnostic", [
    ({"Main": {"done": True}}, "missing=.*Other"),
    ({"Other": {"account": {"closed": False, "balance": 100}}}, "missing=.*Main"),
    ({"Main": {"done": True}, "Other": None}, "non_object=.*Other"),
    ({"Main": {"done": True}, "Other": {}, "Unknown": {}}, "unexpected=.*Unknown"),
])
def test_incomplete_or_unknown_capture_is_rejected(monkeypatch, final, diagnostic):
    execute, _, _ = _capture(monkeypatch, final=final)
    with pytest.raises(ValueError, match=diagnostic):
        execute()


@pytest.mark.parametrize("final", [None, [], "capture failed"])
def test_missing_or_non_object_full_capture_is_rejected(monkeypatch, final):
    execute, produced, _ = _capture(monkeypatch)
    produced["final_state"] = final
    with pytest.raises(ValueError, match="no complete audit state capture"):
        execute()


def test_changed_environment_already_in_fixed_scope_remains_visible(monkeypatch):
    final = {
        "Main": {"done": True}, "Other": {"account": {"closed": True, "balance": 100}},
    }
    execute, _, _ = _capture(monkeypatch, final=final, scope=("Main", "Other"))

    admitted = execute()

    assert admitted["final_state"] == final
    assert "Other" in admitted["state_diff"]


@pytest.mark.parametrize("version", [None, 1, 2, 3, 4, 5])
def test_saved_qualification_preserves_older_policies_and_checks_bound_evidence(version):
    identity = {"digest": "checked-inputs"}
    task = {
        "grade_status": "successful", "grade_trustworthy": True,
        "grade_fcn": "def evaluate(t, i, f): return {}",
        "spec": {"checks": [{"id": "finish"}]},
        "grade_spec": {"subgoals": [{"id": "finish"}]},
        "construction": {"input_identity": identity},
    }
    qualification = {
        "status": "qualified", "input_sha256": identity["digest"],
        "grade_fcn_sha256": sha256_text(task["grade_fcn"]),
        "contract_sha256": sha256_json(task["spec"]),
        "grade_spec_sha256": sha256_json(task["grade_spec"]),
        "evidence_sha256": qualification_evidence_digest(task),
    }
    if version is not None:
        qualification["policy_version"] = version
    task["construction"]["qualification"] = qualification

    assert qualification_problem(task, identity) == "stale_policy" # the default floor is the current policy
    assert qualification_problem(task, identity, min_policy=0) == (
        "binding_missing" if version == 5 else "")
