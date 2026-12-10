"""Pure exporter regression tests; load the adjacent staged module, never tools."""
import importlib.util
import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture(scope="module")
def exporter():
    path = Path(__file__).resolve().parents[1] / "src/data/process_data.py"
    spec = importlib.util.spec_from_file_location("src.data._call_masking_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert Path(module.__file__).resolve() == path.resolve()
    return module


TOOLS = [{"type": "function", "function": {
    "name": "demo_read", "description": "Read a value.", "parameters": {
        "type": "object", "properties": {"value": {"type": "integer"}, "items": {"type": "array"}},
    },
}}]


def call(value=1, **extra):
    return {"name": "demo_read", "arguments": {"value": value}, **extra}


def response(value=None, **extra):
    return {"name": "demo_read", "result": {"value": 1} if value is None else value, **extra}


def batch(calls, responses, **extra):
    return [{"role": "assistant", "content": "", "reasoning_content": "Read the value.", "tools": calls, **extra},
            {"role": "tool", "content": "", "tools": responses}]


def attempt(*parts):
    return {"judge": {"decision": True}, "termination_reason": "assistant_final", "trajectory": [
        {"role": "user", "content": "Complete the work."}, *[s for part in parts for s in part],
        {"role": "assistant", "content": "Completed.", "reasoning_content": "The result is sufficient."},
    ]}


def flags(exporter, value):
    plan = exporter._tool_call_mask_plan(value["trajectory"])
    return [c["loss"] for b in plan.values() for c in b["calls"]]


def convert(exporter, monkeypatch, value, *, history=None):
    class SchemaView:
        builtin_servers = ()
        def filter_tools(self, envs):
            return deepcopy(TOOLS)
    task = {"construction": {}, "reference": None}
    turn = {"best_task": task, "init_state": {}, "start_time": ""}
    turns = [(turn, [], [(task, [value])])]
    if history is not None:
        turns.insert(0, ({"best_task": {"reference": history, "construction": {}}}, [], []))
    monkeypatch.setattr(exporter, "_training_turns", lambda *a, **k: turns)
    rows = exporter.convert_to_swift_format({"id": "mask-fixture", "envs": ["Demo"]}, SchemaView(),
                                           sft_options={"sft_schema": "reasoning-action"})
    assert len(rows) == 1
    return rows[0]


@pytest.mark.parametrize("payload", [
    {"error": "bad argument"}, {"error_code": "NOT_FOUND"}, {"success": False},
    {"result": "Error calling demo_read: failed"},
    "Error calling demo_read: failed", "Unknown function demo_read", "Invalid JSON: {",
    '{"success": false}', '"Error calling demo_read: failed"',
])
def test_explicit_execution_failures(exporter, payload):
    assert exporter._failed_tool_result(payload)


@pytest.mark.parametrize("payload", [
    {"ok": False}, {"status": "failed"}, {"error": None, "error_code": ""},
    {"rejected": True}, {"success": True, "rejected": True},
    {"records": [{"error": "historical failure", "success": False}]},
    {"data": {"error": "business attribute"}}, "No error; request completed", "failed record",
    {"result": {"ok": False}}, {"success": 0}, {"error": {}},
])
def test_business_records_are_not_execution_failure(exporter, payload):
    assert not exporter._failed_tool_result(payload)


def test_failed_call_only_masks_itself_and_skips_its_schema_validation(exporter, monkeypatch):
    value = attempt(batch([call("wrong-type"), call(2)], [response({"error": "invalid type"}), response({"value": 2})]))
    original = deepcopy(value)
    issue, audit = exporter._validate_reasoning_action_attempt(value, TOOLS)
    assert issue is None and audit["supervised_tool_calls"] == 1
    assert audit["masked_tool_batches"] == []
    assert audit["masked_tool_calls"][0]["call_index"] == 0
    row = convert(exporter, monkeypatch, value)
    actions = [m for m in row["messages"] if m["role"] == "tool_call"]
    assert [m["loss"] for m in actions] == [False, True]
    assert any(m["role"] == "tool_response" and 'invalid type' in m["content"] for m in row["messages"])
    assert all(m["loss"] is True for m in row["messages"] if m["role"] == "assistant")
    contract = row["metadata"]["sft_call_masking"]
    assert contract["granularity"] == "tool_call" and contract["requires_loss_adapter"] is True
    mark = contract["masked_calls"][0]
    assert mark["reasons"] == ["failed_tool_call"]
    assert row["messages"][mark["message_index"]] == actions[0]
    assert value == original


def test_invalid_normal_sibling_is_still_schema_checked(exporter):
    value = attempt(batch([call("bad"), call("also-bad")], [response({"success": False}), response({"value": 2})]))
    issue, audit = exporter._validate_reasoning_action_attempt(value, TOOLS)
    assert issue.startswith("invalid_current_tool_call:")
    assert len(audit["masked_tool_calls"]) == 1


@pytest.mark.parametrize("parallel", [False, True])
def test_adjacent_identical_call_and_response_ignores_object_key_order(exporter, parallel):
    a = {"name": "demo_read", "arguments": '{"value":1,"items":[1,2]}'}
    b = {"name": "demo_read", "arguments": {"items": [1, 2], "value": 1}}
    ra, rb = response('{"a":1,"b":[2,3]}'), response({"b": [2, 3], "a": 1})
    value = attempt(batch([a, b], [ra, rb])) if parallel else attempt(batch([a], [ra]), batch([b], [rb]))
    assert flags(exporter, value) == [True, False]


def test_masked_predecessor_still_counts_and_intervening_call_breaks_adjacency(exporter):
    value = attempt(batch([call(loss=False), call(), call()], [response(), response(), response()]))
    assert flags(exporter, value) == [False, False, False]
    value = attempt(batch([call(), call(2, loss=False), call()], [response(), response(), response()]))
    assert flags(exporter, value) == [True, False, True]


@pytest.mark.parametrize("calls,responses", [
    pytest.param([call(), call(2)], [response(), response()], id="arguments"),
    pytest.param([call(arguments={"items": [1, 2]}), call(arguments={"items": [2, 1]})],
                 [response(), response()], id="array_order"),
    pytest.param([call(), call()], [response(), response({"value": 2})], id="response"),
    pytest.param([call(), call()], [response([1, 2]), response([2, 1])], id="response_array"),
    pytest.param([call(), call(name="demo_other")], [response(), response(name="demo_other")], id="tool_name"),
    pytest.param([call(None), call("null")], [response(), response()], id="null_vs_string"),
    pytest.param([call(), call()], [response('null'), response('"null"')], id="response_null_vs_string"),
    pytest.param([call(), call()], [response('{"x":1,"x":2}'), response('{"x":1,"x":2}')], id="duplicate_json_keys"),
])
def test_nonidentical_or_ambiguous_values_are_not_duplicates(exporter, calls, responses):
    assert flags(exporter, attempt(batch(calls, responses))) == [True, True]


def test_user_phase_and_orphan_response_boundaries_reset_adjacency(exporter):
    for boundary in ([{"role": "user", "content": "A new request."}],
                     [{"role": "tool", "content": "", "tools": [response()]}]):
        value = attempt(batch([call()], [response()]), boundary, batch([call()], [response()]))
        assert flags(exporter, value) == [True, True]
    value = attempt(batch([call()], [response()], phase="phase_0"), batch([call()], [response()], phase="phase_1"))
    assert flags(exporter, value) == [True, True]


def test_history_is_masked_without_making_first_current_call_a_duplicate(exporter, monkeypatch):
    history = attempt(batch([call()], [response()]))
    row = convert(exporter, monkeypatch, attempt(batch([call()], [response()])), history=history)
    start = row["metadata"]["sft_validation"]["current_message_start"]
    before = [m for m in row["messages"][:start] if m["role"] == "tool_call"]
    current = [m for m in row["messages"][start:] if m["role"] == "tool_call"]
    assert before and all(m["loss"] is False for m in before)
    assert [m["loss"] for m in current] == [True]
    assert row["metadata"]["sft_call_masking"]["masked_calls"] == []


@pytest.mark.parametrize("damage", ["missing", "wrong_name", "wrong_id"])
def test_pairing_damage_masks_whole_batch_but_not_later_recovery(exporter, damage):
    calls = [call(1, id="a"), call(2, id="b")]
    responses = [response(id="a"), response(id="b")]
    if damage == "missing":
        responses.pop()
    elif damage == "wrong_name":
        responses[0]["name"] = "wrong"
    else:
        responses.reverse()
    value = attempt(batch(calls, responses), batch([call(3)], [response({"value": 3})]))
    assert flags(exporter, value) == [False, False, True]
    issue, audit = exporter._validate_reasoning_action_attempt(value, TOOLS)
    assert issue is None and len(audit["masked_tool_batches"]) == 1
    assert audit["supervised_tool_calls"] == 1


@pytest.mark.parametrize("schema", ["legacy-action", "reasoning-action"])
def test_masked_reference_final_is_not_exported(exporter, monkeypatch, schema):
    value = attempt(batch([call()], [response()]))
    value["trajectory"][-1]["loss"] = False
    before = deepcopy(value)
    issue, _ = exporter._validate_reasoning_action_attempt(value, TOOLS)
    assert issue == "missing_current_supervised_final_reply"
    task = {"construction": {}}
    monkeypatch.setattr(exporter, "_training_turns", lambda *a, **k: [
        ({"best_task": task, "init_state": {}, "start_time": ""}, [], [(task, [value])]),
    ])
    manager = SimpleNamespace(filter_tools=lambda envs: deepcopy(TOOLS))
    assert exporter.convert_to_swift_format({"id": "masked-final", "envs": ["Demo"]}, manager,
                                            sft_options={"sft_schema": schema}) == []
    assert value == before


def test_fully_masked_attempt_remains_ineligible(exporter):
    value = attempt(batch([call()], [response({"error": "bad"})]))
    issue, _ = exporter._validate_reasoning_action_attempt(value, TOOLS)
    assert issue == "no_valid_current_supervised_action"


def raw_attempt():
    return {"status": "complete", "termination_reason": "assistant_final", "final_reply": "Done", "steps": [
        {"assistant_message": {"content": "", "reasoning_content": "Read then recover."},
         "tool_calls": [call("bad"), call(2)],
         "tool_results": [{"name": "demo_read", "visible": "truncated", "raw": '{"error":"bad type"}'},
                          {"name": "demo_read", "visible": '{"value":2}'}]},
        {"assistant_message": {"content": "Done"}, "tool_calls": [], "tool_results": []},
    ]}


def test_raw_error_provenance_survives_visible_truncation(exporter, monkeypatch):
    raw = raw_attempt()
    frozen = deepcopy(raw)
    converted = exporter._eval_attempt_to_sft_attempt("Do it", raw, tool_names={"demo_read"})
    assert converted is not None
    assert flags(exporter, converted) == [False, True]
    row = convert(exporter, monkeypatch, converted)
    assert [m["loss"] for m in row["messages"] if m["role"] == "tool_call"] == [False, True]
    results = [json.loads(m["content"]) for m in row["messages"] if m["role"] == "tool_response"]
    assert results == [{"result": "truncated"}, {"value": 2}]
    assert raw == frozen


@pytest.mark.parametrize("damage", ["unknown_tool", "malformed_json", "nonobject_arguments", "missing_result", "reordered_result", "malformed_step"])
def test_raw_eval_structure_still_fails_closed_even_for_failed_calls(exporter, damage):
    raw = raw_attempt()
    step = raw["steps"][0]
    if damage == "unknown_tool":
        step["tool_calls"][0]["name"] = step["tool_results"][0]["name"] = "missing_tool"
    elif damage == "malformed_json":
        step["tool_calls"][0]["arguments"] = "{broken"
    elif damage == "nonobject_arguments":
        step["tool_calls"][0]["arguments"] = "[]"
    elif damage == "missing_result":
        step["tool_results"].pop()
    elif damage == "reordered_result":
        step["tool_calls"][0]["id"], step["tool_calls"][1]["id"] = "a", "b"
        step["tool_results"][0]["tool_call_id"], step["tool_results"][1]["tool_call_id"] = "b", "a"
    else:
        step["malformed"] = True
    assert exporter._eval_attempt_to_sft_attempt("Do it", raw, tool_names={"demo_read"}) is None


def test_raw_existing_false_is_not_restored(exporter):
    raw = raw_attempt()
    raw["steps"][0]["tool_calls"][1]["loss"] = False
    converted = exporter._eval_attempt_to_sft_attempt("Do it", raw, tool_names={"demo_read"})
    assert flags(exporter, converted) == [False, False]


def test_failure_then_correct_recovery_keeps_recovery_reasoning_and_action(exporter, monkeypatch):
    value = attempt(batch([call("bad")], [response({"error_code": "INVALID_ARGUMENT"})]),
                    batch([call(2)], [response({"value": 2})]))
    row = convert(exporter, monkeypatch, value)
    assert [m["loss"] for m in row["messages"] if m["role"] == "tool_call"] == [False, True]
    assert all(m["loss"] is True for m in row["messages"] if m["role"] == "assistant")
    assert row["messages"][-1]["content"] == "Completed."


def test_rejected_raw_call_masks_only_its_own_position(exporter):
    raw = raw_attempt()
    raw["steps"][0]["tool_results"][0] = {"name": "demo_read", "visible": "redacted", "rejected": True}
    converted = exporter._eval_attempt_to_sft_attempt("Do it", raw, tool_names={"demo_read"})
    assert flags(exporter, converted) == [False, True]


def test_step_loss_false_is_preserved_but_not_propagated_to_recovery(exporter, monkeypatch):
    value = attempt(batch([call()], [response()], loss=False), batch([call(2)], [response({"value": 2})]))
    row = convert(exporter, monkeypatch, value)
    assert [m["loss"] for m in row["messages"] if m["role"] == "tool_call"] == [False, True]
    think = [m for m in row["messages"] if m["role"] == "assistant" and m["content"].startswith("<think>")]
    assert think[0]["loss"] is False and think[1]["loss"] is True


def test_invalid_mask_metadata_and_call_container_fail_closed(exporter):
    for calls in (["not-a-call"], {"name": "demo_read"}, [call(sft_mask_reasons="not-a-list")]):
        value = attempt(batch(calls, []))
        issue, _ = exporter._validate_reasoning_action_attempt(value, TOOLS)
        assert issue == "invalid_current_tool_batch_structure"
