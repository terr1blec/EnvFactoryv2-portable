import asyncio
from copy import deepcopy
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import pytest

from src.gen.query_gen import execute, propose
from src.gen.query_gen.value_grounding import grouped_value_targets, value_grounding_feedback
from src.utils.decorator import ModelOutputValidationError


def evidence():
    assertion = {"id": "a", "op": "rows_equal", "fields": ["name", "status"],
                 "predicates": {"name": "selected"}, "expected": [{"status": "ok"}] * 3,
                 "sources": [{"kind": "request", "quote": "approved"}]}
    return {"c": {"binding": {"assertions": [assertion]}}}


def item(**where):
    return dict(check_id="c", assertion_id="a", field="status", classification="unique_derivation",
                sources=[0], alternatives=[], reason="Request selects approved status.", **where)


def test_groups_include_branches_and_skip_predicates_and_preserved_checks():
    data = evidence()
    binding = data["c"]["binding"]
    binding["any_of"] = [[dict(binding["assertions"][0], id="b", op="rows_include")]]
    data["preserved"] = deepcopy(data["c"])
    assert grouped_value_targets(data, ["preserved"]) == [
        {"check_id": "c", "assertion_id": key, "rows": [0, 1, 2], "field": "status"}
        for key in ("a", "b")]


@pytest.mark.parametrize("entries", [[item(rows="all")], [item(rows=[0, 2]), item(row=1)],
                                     [item(row=i) for i in range(3)]])
def test_exact_cell_coverage(entries):
    assert value_grounding_feedback(entries, evidence()) == []


@pytest.mark.parametrize("entries", [
    [item(rows=[0, 1, 1, 2])], [item(rows=[0, 2]), item(rows=[1, 2])],
    [item(rows=[0, 1])], [item(rows=[0, 1, 3])], [item(rows=[False, 1, 2])],
    [item(rows=[-1, 0, 1, 2])], [item(rows=[])], [item(rows="all", row=0)], [item()],
    [dict(item(rows="all"), sources=[2])],
])
def test_invalid_groups_are_protocol_errors(entries):
    with pytest.raises(ModelOutputValidationError) as exc:
        value_grounding_feedback(entries, evidence())
    assert exc.value.error_kind == "protocol_error"


def test_grouped_semantic_finding_identifies_only_affected_rows():
    finding, = value_grounding_feedback([
        dict(item(rows=[0, 2]), classification="missing_fact", sources=[]), item(row=1)], evidence())
    assert finding["rows"] == [0, 2] and finding["category"] == "missing_fact"
    assert finding["owner"] == "propose" and finding["field"] == "status"


def test_readonly_binding_diff(monkeypatch):
    opening = {"Env": {"items": {"A": {"status": "open"}}}}
    final = {"Env": {"items": {"A": {"status": "closed"}}}}
    trace = [{"role": "assistant", "tools": [{"name": "Env_set", "arguments": {"status": "closed"}}]},
             {"role": "tool", "tools": [{"name": "Env_set", "result": "ok"}]}]
    proposal = {"evidence": {"c": {"binding": {"assertions": []}}}}
    before = deepcopy(proposal)
    for name in ("_auto_unpin_generated_ids", "_auto_sync_uncovered_choices"):
        monkeypatch.setattr(propose, name, Mock(side_effect=AssertionError(name)))
    with pytest.raises(ModelOutputValidationError, match=r"Env\.items\.status") as exc:
        propose._require_disposed_choices(NS(config=NS(enable_auto_diff_binding=False)),
            NS(current_turn=NS(init_state=opening)), proposal, "repair", NS(spec=NS(checks=[])),
            reference=NS(final_state=final, trajectory=trace))
    assert '"A": "closed"' in str(exc.value)
    assert proposal == before


def test_tool_free_turn_never_dispatches_model_output():
    run = AsyncMock(return_value=NS(final_output="<tool_call>Env_set</tool_call>"))
    gen = NS(config=NS(max_interaction_steps=8, max_repeated_results=3, max_sdk_turns=9,
                       max_history_chars=0, max_tool_result_chars=0),
             context_manager=Mock(), logger=Mock(), _active_envs=lambda _: ["Env"],
             template=NS(tool_parser=NS(extract_tool_calls=lambda text: ["Env_set"])),
             _run_agent=run, log=AsyncMock(return_value={"reasoning_content": ""}))
    trace, state, reason, _ = asyncio.run(execute.run_public_tool_loop(gen,
        NS(id="r", current_turn=NS(init_state={"Env": {}}), assistant_tools=[{"name": "Env_set"}]),
        Mock(), "fix", sub_id="p", allow_tools=False, raise_on_error=True))
    assert run.await_count == 1 and run.await_args.kwargs["max_turns"] == 1
    assert run.await_args.kwargs["tool_schemas"] == [] and run.await_args.kwargs["call_tool"] is None
    assert reason == "max_step" and state == {"Env": {}}
    assert [step["role"] for step in trace] == ["user", "assistant"]
