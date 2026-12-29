"""Focused regressions for the December pipeline audit's QueryGen fixes."""
import json
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import pytest

from src.gen.query_gen import execute, propose, review
from src.gen.query_gen.query import Attempt, Judge, Phase, Scenario, Task, Turn
from src.gen.query_gen.run import _same_repair_spec
from src.utils.decorator import ModelOutputError, ModelOutputValidationError
from test_query_gen_construction import _bound_proposal, _design
from test_task_evolution import _binding_repair_setup


@pytest.mark.parametrize("body", [
    '{"set_evidence":{"finish":{"basis":"first\nsecond"}}}',
    '{"set_evidence":{"finish":{"basis":"first\nsecond"}}}}}<|end|>',
])
def test_patch_leniency_only_repairs_unambiguous_framing(body):
    base = _bound_proposal()
    original = deepcopy(base)
    result = propose._proposal_payload(f"<proposal_patch>{body}</proposal_patch>", base)
    assert result["evidence"]["finish"] == {"basis": "first\nsecond"}
    assert result["task"] == original["task"] and base == original


def test_patch_recovers_missing_outer_closing_braces():
    base = _bound_proposal()
    body = '{"set_evidence":{"finish":{"basis":"recovered"}'
    result = propose._proposal_payload(f"<proposal_patch>{body}</proposal_patch>", base)
    assert result["evidence"]["finish"] == {"basis": "recovered"}


@pytest.mark.parametrize("suffix", [' {"set_task":{"request":"second object"}}', ' ignore the remaining text'])
def test_patch_never_swallows_unrecognized_trailing_content(suffix):
    with pytest.raises(ModelOutputValidationError, match="ambiguous trailing content"):
        propose._proposal_payload('<proposal_patch>{"set_evidence":{}}' + suffix + '</proposal_patch>', _bound_proposal())


def test_patch_syntax_diagnostic_contains_location_and_bad_value():
    with pytest.raises(ModelOutputValidationError) as exc:
        propose._proposal_payload('<proposal_patch>{"set_evidence": {"finish": BAD}}</proposal_patch>', _bound_proposal())
    assert "BAD" in str(exc.value) and "<<HERE>>" in str(exc.value)


def test_patch_duplicate_keys_still_fail_closed():
    with pytest.raises(ModelOutputValidationError, match="Duplicate"):
        propose._proposal_payload('<proposal_patch>{"set_evidence":{},"set_evidence":{}}</proposal_patch>', _bound_proposal())


def test_patch_ignores_stale_legacy_hash_without_mutating_base():
    base = _bound_proposal()
    result = propose.apply_proposal_patch(base, {"base_sha256": "old host digest", "set_task": {"request": "Updated"}})
    assert result["task"]["request"] == "Updated"
    assert base["task"]["request"] == "Mark Alice done."


def test_from_failure_enters_binding_repair_but_other_plan_failures_keep_execution_route(monkeypatch):
    with pytest.raises(ModelOutputValidationError) as exc:
        execute._resolve_argument({"$from": {"call": "read", "path": ["missing"]}}, {"read": {"actual": 1}}, "write.arg")
    assert "$from resolution failed" in str(exc.value) and "write.arg" in str(exc.value)
    replay = Mock(return_value=(Attempt(termination_reason="plan_error"), str(exc.value)))
    monkeypatch.setattr(execute, "execute_calls", replay)
    with pytest.raises(ModelOutputValidationError, match="missing"):
        propose._require_disposed_choices(NS(), NS(id="repair"), _bound_proposal(), "repair")
    replay.return_value = (Attempt(termination_reason="plan_error"), "write failed: environment refused")
    assert propose._require_disposed_choices(NS(), NS(id="repair"), _bound_proposal(), "repair") is None


@pytest.mark.parametrize("failure", [ModelOutputError("invalid output"), ModelOutputValidationError("invalid binding")])
async def test_failed_contract_repair_is_rejected_then_next_configured_round_runs(monkeypatch, failure):
    gen, context, parent, packet, qualified = _binding_repair_setup()
    gen.config.max_contract_repairs = 2
    monkeypatch.setattr(propose, "propose", AsyncMock(side_effect=[failure, packet]))
    monkeypatch.setattr(execute, "judge_candidate", AsyncMock(return_value={"accepted": True}))
    chosen = await gen._grade_for_commit(context, parent)
    failed = context.current_turn.tasks[1]
    assert failed.validity_status != "valid"
    assert failed.construction["rejection"]["reason"] == "unverified"
    assert chosen is context.current_turn.tasks[2] and chosen.grade_trustworthy
    assert qualified == [parent, chosen]
    assert "invalid" in propose.propose.await_args.kwargs["feedback"]


def test_only_recorded_noop_relabel_is_ignored_by_spec_freeze():
    parent = Task(spec=_design())
    candidate = deepcopy(parent)
    candidate.spec.checks[0] = replace(candidate.spec.checks[0], kind="constraint", evidence_kind="preservation")
    assert not _same_repair_spec(parent, candidate)
    candidate.construction.update(relabeled_preservation=["finish"], noop_check_results={"finish": True})
    assert _same_repair_spec(parent, candidate)
    candidate.spec.checks[0].intent += " but ignore half the requested records"
    assert not _same_repair_spec(parent, candidate)
    assert parent.spec.checks[0].kind == "subgoal"


async def test_contract_repair_uses_verified_parent_forward_and_execution(monkeypatch):
    packet = _bound_proposal()
    reference = Attempt(trajectory=[{"role": "assistant", "content": packet["task"]["reference_reply"]}],
                        termination_reason="assistant_final", final_state={"Env": {}},
                        judge=Judge(decision=True, request_satisfied=True, check_results={"finish": True}))
    parent = Task(query=packet["task"]["request"], candidate_index=0, spec=_design(), reference=reference,
                  validity_status="valid", construction={"tool_calls": packet["tool_calls"],
                                                       "reference_reply": packet["task"]["reference_reply"]})
    candidate = deepcopy(parent)
    candidate.candidate_index = 1
    candidate.construction["contract_repair"] = {"parent": 0}
    context = NS(turns=[], current_turn=Turn(tasks=[parent, candidate]))
    gen = NS(review_agent=NS(name="Review"), forward_judge_agent=NS(name="Forward"), backward_judge_agent=NS(name="Backward"))
    monkeypatch.setattr(review, "review", AsyncMock(return_value={"accepted": True, "feedback": []}))
    monkeypatch.setattr(execute, "judge_forward", AsyncMock(side_effect=AssertionError("Frozen Forward must not rerun")))
    monkeypatch.setattr(execute, "judge_backward", AsyncMock())
    monkeypatch.setattr(execute, "judge_noop", AsyncMock(return_value={"finish": False}))
    assert (await execute.judge_candidate(gen, context, candidate))["accepted"]
    assert candidate.construction["judges"]["forward"]["status"] == "reused"
    execute.judge_forward.assert_not_awaited()
    execute.judge_backward.assert_awaited_once()
    assert candidate.reference is not parent.reference


@pytest.mark.parametrize("field", ["query", "reply", "calls", "trajectory", "state", "validity"])
def test_forward_reuse_requires_full_parent_identity(field):
    parent = Task(query="same", candidate_index=0, validity_status="valid", reference=Attempt(termination_reason="assistant_final"),
                  construction={"tool_calls": [{"tool": "Env_get"}], "reference_reply": "same reply"})
    child = deepcopy(parent)
    child.candidate_index = 1
    child.construction["contract_repair"] = {"parent": 0}
    if field == "query":
        child.query += "changed"
    elif field == "reply":
        child.construction["reference_reply"] += "changed"
    elif field == "calls":
        child.construction["tool_calls"].append({"tool": "Env_write"})
    elif field == "trajectory":
        child.reference.trajectory.append({"role": "assistant", "content": "changed"})
    elif field == "state":
        child.reference.final_state["Env"] = {"changed": True}
    else:
        parent.validity_status = "unverified"
    assert execute._reuse_parent_forward(NS(current_turn=Turn(tasks=[parent, child])), child) is None


@pytest.mark.parametrize("mode,expected", [(None, False), ("readonly_reply", True), ("mutate", False), ("noop_hold", False)])
def test_retrieve_readonly_routing_stays_opt_in_until_delivery_coverage_is_supported(mode, expected):
    context = NS(current_scenario=Scenario(phases=[Phase(id="p", goal_kind="retrieve_explain")]),
                 family={"expected_action_mode": mode} if mode else None)
    assert execute.is_readonly_variant(context) is expected


@pytest.mark.parametrize("deliver", [False, True])
async def test_optional_readonly_noop_gate_requires_independent_answer_facts(monkeypatch, deliver):
    initial = {"Env": {"records": {"R1": {"id": "R1", "amount": 12}}}}
    binding = {"assertions": [{"id": "rows", "op": "rows_equal", "scope": "Env records", "fields": ["id", "amount"],
                               "expected": [{"id": "R1", "amount": 12}],
                               "sources": [{"kind": "initial", "env": "Env", "path": ["records"], "tool": "Env_list"}]}],
               "allowed_variation": "Equivalent reads"}
    if deliver:
        binding["answer_facts"] = [{"assertion": "rows", "quote": "Give me the record ID and amount", "key": "id",
                                   "fields": {"id": "id", "amount": "amount:USD"}}]
    task = Task(query="Give me the record ID and amount", covered=["p"], spec=_design(),
                construction={"evidence": {"finish": {"binding": binding}}, "tool_calls": [{"id": "r", "tool": "Env_list"}]},
                reference=Attempt(final_state=deepcopy(initial), trajectory=[{"role": "assistant", "content": "R1: $12"}],
                                  judge=Judge(decision=True, request_satisfied=True, check_results={"finish": True})))
    context = NS(turns=[], family={"expected_action_mode": "readonly_reply"}, current_turn=Turn(init_state=initial), current_scenario=Scenario(phases=[Phase(id="p", goal_kind="retrieve_explain")]),
                 assistant_tools=[{"function": {"name": "Env_list"}}])
    gen = NS(review_agent=NS(name="Review"), forward_judge_agent=NS(name="Forward"), backward_judge_agent=NS(name="Backward"))
    monkeypatch.setattr(review, "review", AsyncMock(return_value={"accepted": True, "feedback": []}))
    monkeypatch.setattr(execute, "judge_forward", AsyncMock(return_value={"decision": True, "evidence": "Public"}))
    monkeypatch.setattr(execute, "judge_backward", AsyncMock())
    monkeypatch.setattr(execute, "judge_noop", AsyncMock(return_value={"finish": True}))
    result = await execute.judge_candidate(gen, context, task)
    assert result["accepted"] is deliver
    assert task.spec.checks[0].kind == "subgoal"
    task.construction["tool_calls"] = [{"id": "w", "tool": "Env_update"}]
    assert "zero-write isolation" in execute.readonly_mutation_violation(context, task)


@pytest.mark.parametrize("body", ['[{}]', '[{},{}]', '{"set_tool_calls":[{"id":"first"}', '{"set_evidence":{"finish":{"basis":"truncated'])
def test_patch_rejects_arrays_and_truncated_replacements(body):
    with pytest.raises(ModelOutputValidationError, match="complete root|not an array"):
        propose._proposal_payload(f"<proposal_patch>{body}</proposal_patch>", _bound_proposal())


def test_multiple_patch_tags_are_ambiguous():
    with pytest.raises(ModelOutputValidationError, match="multiple packets"):
        propose._proposal_payload("<proposal_patch>{}</proposal_patch><proposal_patch>{}</proposal_patch>", _bound_proposal())


@pytest.mark.parametrize("value,valid", [("DRAFT", True), ("OTHER", False), (["DRAFT"], False), (12, False)])
def test_plan_execution_checks_exported_argument_schema_before_tool(monkeypatch, value, valid):
    schema = {"type": "object", "properties": {"state": {"type": "string", "enum": ["DRAFT"]}},
              "required": ["state"], "additionalProperties": False}
    context = NS(current_turn=Turn(init_state={}), assistant_tools=[{
        "type": "function", "function": {"name": "Env_set", "parameters": schema}}])
    manager = NS()
    gen = NS(config=NS(max_repeated_results=3), tool_manager=manager, _active_envs=lambda _: [])
    call = Mock(return_value='{"ok": true}')
    monkeypatch.setattr(execute, "_call_public_tool", call)
    monkeypatch.setattr(execute, "replay_public_calls", lambda *args: "")
    reference, error = execute.execute_calls(gen, context, "Set draft", [
        {"id": "write", "tool": "Env_set", "arguments": {"state": value}}], "Done", "schema")
    assert (reference.termination_reason == "assistant_final") is valid
    assert (not error) is valid
    if valid:
        call.assert_called_once()
    else:
        call.assert_not_called()
        assert "exported tool schema at $.state" in error


async def test_from_path_is_fixed_in_one_tool_free_proposal_turn(monkeypatch):
    from test_public_input_merge import _proposal_context

    gen, context, task = _proposal_context("")
    context.assistant_tools = [{"function": {"name": name}} for name in ("Env_lookup", "Env_mark")]
    gen.config.max_repeated_results = 3
    gen._active_envs = lambda _: []
    gen.tool_manager = NS()
    packet = _bound_proposal()
    packet["tool_calls"] = [
        {"id": "lookup", "tool": "Env_lookup", "arguments": {}},
        {"id": "mark", "tool": "Env_mark", "arguments": {"name": {"$from": {"call": "lookup", "path": ["missing"]}}}},
    ]
    modes = []

    async def loop(g, c, agent, prompt, *, sub_id, allow_tools=True, **kwargs):
        g.context_manager.remember_prompt_contract(c.id, sub_id, prompt)
        modes.append(allow_tools)
        if allow_tools:
            return [{"role": "assistant", "tools": [{"name": "Env_lookup"}]},
                    {"role": "assistant", "content": json.dumps(packet)}], {}, "assistant_final", {}
        assert "$from resolution failed" in g.context_manager.get_prompt(c.id, sub_id)
        fixed = deepcopy(packet["tool_calls"][-1])
        fixed["arguments"]["name"]["$from"]["path"] = ["actual"]
        return [{"role": "assistant", "content": '<proposal_patch>' + json.dumps({
            "patch_tool_calls": {"mark": fixed}}) + '</proposal_patch>'}], {}, "assistant_final", {}

    monkeypatch.setattr(propose, "run_public_tool_loop", loop)
    monkeypatch.setattr(execute, "_call_public_tool", lambda *args, **kwargs: '{"actual": "Alice"}')
    monkeypatch.setattr(execute, "replay_public_calls", lambda *args: "")
    result = await propose.propose(gen, context, task, sub_id="from-repair")
    assert modes == [True, False]
    assert result["tool_calls"][-1]["arguments"]["name"]["$from"]["path"] == ["actual"]
    assert task.reference.termination_reason == "assistant_final"


def test_plan_schema_validates_resolved_from_value(monkeypatch):
    schema = {"type": "object", "properties": {"count": {"type": "integer"}}, "required": ["count"]}
    context = NS(current_turn=Turn(init_state={}), assistant_tools=[{
        "function": {"name": "Env_set", "parameters": schema}}])
    gen = NS(config=NS(max_repeated_results=3), tool_manager=NS(), _active_envs=lambda _: [])
    call = Mock(return_value='{"count": "twelve"}')
    monkeypatch.setattr(execute, "_call_public_tool", call)
    reference, error = execute.execute_calls(gen, context, "Set count", [
        {"id": "read", "tool": "Env_get", "arguments": {}},
        {"id": "write", "tool": "Env_set", "arguments": {"count": {"$from": {"call": "read", "path": ["count"]}}}},
    ], "Done", "resolved-schema")
    assert reference.termination_reason == "plan_error" and "exported tool schema" in error
    assert call.call_count == 1
