"""Pure exporter regression tests; load the adjacent staged module, never tools."""
import importlib.util
import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest
from src.data.sft_messages import (
    THINK_CLOSE, THINK_OPEN, current_thinking_issue, ensure_current_thinking, reasoning_and_content,
)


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


def convert(exporter, monkeypatch, value, *, history=None, schema="reasoning-action", weight=None):
    class SchemaView:
        builtin_servers = ()
        def filter_tools(self, envs, *, exporter_version=2):
            assert exporter_version in {1, 2, 3}  # Unmarked historical tasks retain hard's legacy v1 pin.
            return deepcopy(TOOLS)
    task = {"construction": {}, "reference": None}
    turn = {"best_task": task, "init_state": {}, "start_time": ""}
    turns = [(turn, [], [(task, [value])])]
    if history is not None:
        turns.insert(0, ({"best_task": {"reference": history, "construction": {}}}, [], []))
    monkeypatch.setattr(exporter, "_training_turns", lambda *a, **k: turns)
    options = {"sft_schema": schema}
    if weight is not None:
        options["reasoning_loss_weight"] = weight
    rows = exporter.convert_to_swift_format({"id": "mask-fixture", "envs": ["Demo"]}, SchemaView(),
                                           sft_options=options)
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


def test_failed_call_masks_batch_but_keeps_independent_recovery(exporter, monkeypatch):
    value = attempt(batch([call("wrong-type"), call(2)], [response({"error": "invalid type"}), response({"value": 2})]),
                    batch([call(3)], [response({"value": 3})]))
    original = deepcopy(value)
    issue, audit = exporter._validate_reasoning_action_attempt(value, TOOLS)
    assert issue is None and audit["supervised_tool_calls"] == 1
    assert audit["masked_tool_batches"][0]["reasons"] == ["failed_tool_call"]
    assert audit["masked_tool_calls"][0]["call_index"] == 0
    row = convert(exporter, monkeypatch, value)
    actions = [m for m in row["messages"] if m["role"] == "tool_call"]
    assert [m["loss"] for m in actions] == [False, False, True]
    assert any(m["role"] == "tool_response" and 'invalid type' in m["content"] for m in row["messages"])
    assert [m["loss"] for m in row["messages"] if m["role"] == "assistant"] == [False, True, True, True]
    contract = row["metadata"]["sft_call_masking"]
    assert contract["policy"] == "any-masked-call-masks-batch-and-reasoning-v2"
    assert contract["granularity"] == "tool_call_batch_and_reasoning"
    assert len(contract["masked_calls"]) == 2
    assert contract["masked_calls"][1]["reasons"] == ["batch_contains_masked_tool_call"]
    mark = contract["masked_calls"][0]
    assert mark["reasons"] == ["failed_tool_call"]
    assert row["messages"][mark["message_index"]] == actions[0]
    assert value == original


def test_native_swift_export_preserves_json_literals_without_plugin(exporter, monkeypatch):
    arguments = {"value": 1, "items": [None, True, False, {"nested": None, "text": "雪"}]}
    value = attempt(batch([call(arguments=arguments)], [response({"value": None, "ok": True})]))
    before = deepcopy(value)
    row = convert(exporter, monkeypatch, value)
    assert isinstance(row["tools"], str) and json.loads(row["tools"]) == TOOLS
    actions = [m for m in row["messages"] if m["role"] == "tool_call"]
    assert len(actions) == 1
    assert json.loads(actions[0]["content"]) == {"name": "demo_read", "arguments": arguments}
    assert 'null' in actions[0]["content"] and 'true' in actions[0]["content"] and 'false' in actions[0]["content"]
    assert all(type(m["loss"]) is bool for m in row["messages"] if m["role"] in {"assistant", "tool_call"})
    assert any(m["role"] == "tool_response" for m in row["messages"])
    assert row["metadata"]["sft_tool_serialization"] == {
        "policy": "json-literals-v1",
        "backend": "ms-swift-native",
    }
    assert "conversations" not in row and value == before


def test_masked_sibling_is_context_but_independent_normal_batch_is_schema_checked(exporter):
    failed = batch([call("bad"), call("also-bad")], [response({"success": False}), response({"value": 2})])
    value = attempt(failed, batch([call(3)], [response({"value": 3})]))
    issue, audit = exporter._validate_reasoning_action_attempt(value, TOOLS)
    assert issue is None and audit["supervised_tool_calls"] == 1
    assert len(audit["masked_tool_calls"]) == 2
    value = attempt(failed, batch([call("still-bad")], [response({"value": 3})]))
    issue, _ = exporter._validate_reasoning_action_attempt(value, TOOLS)
    assert issue.startswith("invalid_current_tool_call:")


@pytest.mark.parametrize("parallel", [False, True])
def test_adjacent_identical_call_and_response_ignores_object_key_order(exporter, parallel):
    a = {"name": "demo_read", "arguments": '{"value":1,"items":[1,2]}'}
    b = {"name": "demo_read", "arguments": {"items": [1, 2], "value": 1}}
    ra, rb = response('{"a":1,"b":[2,3]}'), response({"b": [2, 3], "a": 1})
    value = attempt(batch([a, b], [ra, rb])) if parallel else attempt(batch([a], [ra]), batch([b], [rb]))
    assert flags(exporter, value) == ([False, False] if parallel else [True, False])


def test_masked_predecessor_still_counts_and_intervening_call_breaks_adjacency(exporter):
    value = attempt(batch([call(loss=False), call(), call()], [response(), response(), response()]))
    assert flags(exporter, value) == [False, False, False]
    value = attempt(batch([call(), call(2, loss=False), call()], [response(), response(), response()]))
    assert flags(exporter, value) == [False, False, False]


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
    manager = SimpleNamespace(filter_tools=lambda envs, *, exporter_version=1: deepcopy(TOOLS))
    assert exporter.convert_to_swift_format({"id": "masked-final", "envs": ["Demo"]}, manager,
                                            sft_options={"sft_schema": schema}) == []
    assert value == before


def test_fully_masked_attempt_remains_ineligible(exporter):
    value = attempt(batch([call()], [response({"error": "bad"})]))
    issue, _ = exporter._validate_reasoning_action_attempt(value, TOOLS)
    assert issue == "no_valid_current_supervised_action"










def test_failure_then_correct_recovery_keeps_recovery_reasoning_and_action(exporter, monkeypatch):
    value = attempt(batch([call("bad")], [response({"error_code": "INVALID_ARGUMENT"})]),
                    batch([call(2)], [response({"value": 2})]))
    row = convert(exporter, monkeypatch, value)
    assert [m["loss"] for m in row["messages"] if m["role"] == "tool_call"] == [False, True]
    assert [m["loss"] for m in row["messages"] if m["role"] == "assistant"] == [False, True, True, True]
    assert row["messages"][-1]["content"] == "Completed."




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


@pytest.mark.parametrize("failures", [(False, False), (True, False), (False, True), (True, True)])
def test_batch_failure_policy_is_order_independent(exporter, monkeypatch, failures):
    results = [response({"error": "failed"}) if failed else response({"value": i})
               for i, failed in enumerate(failures, 1)]
    value = attempt(batch([call(1), call(2)], results), batch([call(3)], [response({"value": 3})]))
    before = deepcopy(value)
    row = convert(exporter, monkeypatch, value)
    actions = [m for m in row["messages"] if m["role"] == "tool_call"]
    assert [m["loss"] for m in actions] == [not any(failures)] * 2 + [True]
    assert all(type(m["loss"]) is bool and isinstance(m["content"], str) for m in actions)
    assert value == before


def test_all_masked_parallel_batch_is_excluded_before_export(exporter):
    value = attempt(batch([call(1), call(2)], [response({"error": "failed"}), response({"value": 2})]))
    issue, audit = exporter._validate_reasoning_action_attempt(value, TOOLS)
    assert issue == "no_valid_current_supervised_action"
    assert audit["supervised_tool_calls"] == 0 and len(audit["masked_tool_calls"]) == 2


def test_duplicate_masks_entire_parallel_batch_but_not_later_batch(exporter, monkeypatch):
    value = attempt(batch([call(1), call(1)], [response(), response()]),
                    batch([call(3)], [response({"value": 3})]))
    row = convert(exporter, monkeypatch, value)
    assert [m["loss"] for m in row["messages"] if m["role"] == "tool_call"] == [False, False, True]
    marks = row["metadata"]["sft_call_masking"]["masked_calls"]
    assert marks[0]["reasons"] == ["batch_contains_masked_tool_call"]
    assert marks[1]["reasons"] == ["adjacent_identical_tool_call_and_response"]


@pytest.mark.parametrize("separator", ["", "   "])
def test_emitted_assistant_text_is_the_batch_boundary(exporter, monkeypatch, separator):
    value = attempt(batch([call(1)], []),
                    [{"role": "assistant", "content": separator, "reasoning_content": "", "tools": [call(2)]},
                     {"role": "tool", "content": "", "tools": [response({"value": 2})]}],
                    batch([call(3)], [response({"value": 3})]))
    row = convert(exporter, monkeypatch, value)
    messages = row["messages"]
    actions = [m for m in messages if m["role"] == "tool_call"]
    assert [m["loss"] for m in actions] == ([False, True, True] if separator else [False, False, True])
    first = next(i for i, m in enumerate(messages) if m["role"] == "tool_call")
    if not separator:
        assert messages[first:first + 2] == actions[:2]
    else:
        assert messages[first + 1]["role"] == "assistant" and messages[first + 1]["content"] == separator
    assert row["metadata"]["sft_validation"]["supervised_tool_calls"] == (2 if separator else 1)


@pytest.mark.parametrize("masked_index", [0, 1])
def test_existing_false_masks_successful_batch_without_restoring_flags(exporter, monkeypatch, masked_index):
    calls = [call(1), call(2)]
    calls[masked_index]["loss"] = False
    value = attempt(batch(calls, [response({"value": 1}), response({"value": 2})]),
                    batch([call(3)], [response({"value": 3})]))
    before = deepcopy(value)
    row = convert(exporter, monkeypatch, value)
    assert [m["loss"] for m in row["messages"] if m["role"] == "tool_call"] == [False, False, True]
    assert [m["loss"] for m in row["messages"] if m["content"].startswith("<think>")] == [False, True, True]
    assert value == before


@pytest.mark.parametrize("schema", ["legacy-action", "reasoning-action"])
@pytest.mark.parametrize("inline", [False, True])
def test_batch_masks_separate_and_same_step_reasoning_not_content(exporter, monkeypatch, schema, inline):
    failed = batch([call(1), call(2, loss=False)], [response(), response({"value": 2})])
    failed[0]["content"] = "INDEPENDENT_CONTENT"
    separate = {"role": "assistant", "content": "", "reasoning_content": "SEPARATE_PLAN"}
    if inline:
        separate = {"role": "assistant", "content": "<think>SEPARATE_PLAN</think>"}
        failed[0].pop("reasoning_content")
        failed[0]["content"] = "<think>SAME_STEP_PLAN</think>INDEPENDENT_CONTENT"
    value = attempt([separate], failed, batch([call(3)], [response({"value": 3})]))
    before = deepcopy(value)
    task = {"construction": {}}
    monkeypatch.setattr(exporter, "_training_turns", lambda *a, **k: [
        ({"best_task": task, "init_state": {}, "start_time": ""}, [], [(task, [value])]),
    ])
    rows = exporter.convert_to_swift_format({"id": "separate-think", "envs": ["Demo"]},
        SimpleNamespace(filter_tools=lambda envs, *, exporter_version=1: deepcopy(TOOLS)), sft_options={"sft_schema": schema})
    assert len(rows) == 1
    messages = rows[0]["messages"]
    think = [m for m in messages if m["content"].startswith("<think>")]
    assert [m["loss"] for m in think] == [False, False, True, True]
    assert next(m for m in messages if m["content"] == "INDEPENDENT_CONTENT")["loss"] is True
    assert [m["loss"] for m in messages if m["role"] == "tool_call"] == [False, False, True]
    assert messages[-1]["loss"] is True and value == before


def test_only_masked_reasoning_cannot_satisfy_strict_admission(exporter):
    value = attempt(batch([call(1, loss=False), call(2)], [response(), response({"value": 2})]),
                    batch([call(3)], [response({"value": 3})]))
    value["trajectory"][3].pop("reasoning_content")
    value["trajectory"][-1].pop("reasoning_content")
    issue, audit = exporter._validate_reasoning_action_attempt(value, TOOLS)
    assert issue == "no_valid_current_supervised_reasoning"
    assert audit["supervised_tool_calls"] == 1


@pytest.mark.parametrize("where, issue", [("reasoning", None), ("final", "corrupt_current_text"),
                                           ("arguments", "corrupt_current_text")])
def test_replacement_character_is_masked_or_rejects_the_attempt(exporter, where, issue):
    value = attempt(batch([call(3)], [response({"value": 3})]))
    if where == "reasoning":
        value["trajectory"][1]["reasoning_content"] = "Read the \ufffd value."
    elif where == "final":
        value["trajectory"][-1]["content"] = "Completed with \ufffd."
    else:
        value["trajectory"][1]["tools"] = [call(arguments={"value": 3, "items": ["a\ufffdb"]})]
    problem, audit = exporter._validate_reasoning_action_attempt(value, TOOLS)
    assert problem == issue
    garbled = ["garbled:\ufffd"]
    assert audit["masked_text_messages"] == {
        "reasoning": [{"trajectory_step": 1, "field": "reasoning", "issues": garbled}],
        "final": [{"trajectory_step": 3, "field": "content", "issues": garbled}],
        "arguments": [],
    }[where]


def test_stray_foreign_text_masks_only_the_affected_message(exporter, monkeypatch):
    mixed = batch([call(1)], [response({"value": 1})])
    mixed[0]["reasoning_content"] = "Check the st\u9a6c\u62c9eness of the record."
    value = attempt(mixed, batch([call(3)], [response({"value": 3})]))
    before = deepcopy(value)
    issue, audit = exporter._validate_reasoning_action_attempt(value, TOOLS)
    assert issue is None and audit["supervised_tool_calls"] == 2
    assert audit["masked_text_messages"] == [
        {"trajectory_step": 1, "field": "reasoning", "issues": ["foreign:\u9a6c\u62c9"]}]
    messages = convert(exporter, monkeypatch, value)["messages"]
    assert [m["loss"] for m in messages if m["role"] == "assistant"] == [False, True, True, True]
    assert [m["loss"] for m in messages if m["role"] == "tool_call"] == [True, True]
    assert value == before


def test_foreign_text_in_final_reply_or_only_reasoning_rejects_the_attempt(exporter):
    value = attempt(batch([call(3)], [response({"value": 3})]))
    value["trajectory"][-1]["content"] = "Done, \u5b8c\u6210."
    issue, _ = exporter._validate_reasoning_action_attempt(value, TOOLS)
    assert issue == "foreign_language_current_text"
    value = attempt(batch([call(3)], [response({"value": 3})]))
    value["trajectory"][1].pop("reasoning_content")
    value["trajectory"][-1].pop("reasoning_content")
    value["trajectory"][1]["content"] = "<think>\u9700\u8981\u67e5\u8be2</think>"
    issue, _ = exporter._validate_reasoning_action_attempt(value, TOOLS)
    assert issue == "no_valid_current_supervised_reasoning"


def test_quoted_foreign_text_and_symbols_are_not_defects(exporter):
    assert exporter.text_defects("Use \u0394 and \u03b2-lactam; M\u00fcller caf\u00e9") == []
    assert exporter.text_defects("Wait 30 \u00b5s for 5 \u00b5g") == []
    assert exporter.text_defects("\u03ba\u03b1\u03bb\u03b7\u03bc\u03ad\u03c1\u03b1") == ["greek:\u03ba\u03b1\u03bb\u03b7\u03bc\u03ad\u03c1\u03b1"]
    assert exporter.text_defects("Q\u0421-0003") == ["foreign:\u0421"]
    assert exporter.text_defects("</\uff5cDSML\uff5c parameter>") == ["look_alike:\uff5c", "look_alike:\uff5c"]
    assert exporter.text_defects("\u00c3\u00a9 and \u00e2\u20ac\u2122") == ["mojibake:\u00c3\u00a9", "mojibake:\u00e2\u20ac\u2122"]
    assert exporter.text_defects("\u53f0\u7063\u516c\u53f8", "\u53f0\u7063\u516c\u53f8") == []
    quoted = batch([call(3)], [response({"value": "\u53f0\u7063\u516c\u53f8"})])
    quoted[0]["reasoning_content"] = "The desk is \u53f0\u7063\u516c\u53f8."
    # Reasoning can only quote responses that precede it, never the one its own call returns.
    issue, audit = exporter._validate_reasoning_action_attempt(attempt(quoted), TOOLS)
    assert issue is None and audit["masked_text_messages"] == [
        {"trajectory_step": 1, "field": "reasoning", "issues": ["foreign:\u53f0\u7063\u516c\u53f8"]}]
    echo = batch([call(3)], [response({"value": 3})])
    echo[0]["reasoning_content"] = "The desk is \u53f0\u7063\u516c\u53f8."
    issue, audit = exporter._validate_reasoning_action_attempt(attempt(quoted, echo), TOOLS)
    assert issue is None and [m["trajectory_step"] for m in audit["masked_text_messages"]] == [1]


def test_replacement_character_in_masked_or_environment_text_is_only_context(exporter):
    failed = batch([call("bad")], [response({"error": "invalid type"})])
    failed[0]["reasoning_content"] = "Read the \ufffd value."
    history = {"role": "assistant", "content": "Earlier \ufffd reply.", "reasoning_content": "Earlier plan",
               "loss": False}
    value = attempt([history], failed, batch([call(3)], [response({"value": "a\ufffdb"})]))
    issue, audit = exporter._validate_reasoning_action_attempt(value, TOOLS)
    assert issue is None and audit["supervised_tool_calls"] == 1


def test_user_and_observation_boundaries_do_not_mask_unrelated_reasoning(exporter):
    for boundary in [{"role": "user", "content": "NEXT_TASK"},
                     {"role": "tool", "content": "", "tools": [response()]}]:
        value = attempt([{ "role": "assistant", "content": "", "reasoning_content": "UNRELATED"}, boundary],
                        batch([call(loss=False)], [response()]), batch([call(3)], [response({"value": 3})]))
        plan = exporter._tool_call_mask_plan(value["trajectory"], strict_ra=True)
        assert exporter._masked_reasoning_steps(value["trajectory"], plan) == {3}


@pytest.mark.parametrize("schema", ["legacy-action", "reasoning-action"])
@pytest.mark.parametrize("empty_step", [
    {"content": "<think></think>"},
    {"content": "", "reasoning_content": "   "},
])
def test_empty_reasoning_does_not_split_actual_call_batch(exporter, monkeypatch, schema, empty_step):
    value = attempt(batch([call(1)], []),
                    [{"role": "assistant", **empty_step, "tools": [call(2)]},
                     {"role": "tool", "content": "", "tools": [response({"value": 2})]}],
                    batch([call(3)], [response({"value": 3})]))
    row = convert(exporter, monkeypatch, value, schema=schema)
    actions = [m for m in row["messages"] if m["role"] == "tool_call"]
    assert [m["loss"] for m in actions] == [False, False, True]
    start = row["messages"].index(actions[0])
    assert row["messages"][start:start + 2] == actions[:2]
    assert [m["loss"] for m in row["messages"] if m["content"].startswith("<think>")] == [False, True, True]


def test_skipped_system_step_does_not_split_emitted_tool_call_batch(exporter, monkeypatch):
    value = attempt(batch([call(1)], []), [{"role": "system", "content": "not emitted"}],
                    [{"role": "assistant", "content": "", "tools": [call(2)]},
                     {"role": "tool", "content": "", "tools": [response({"value": 2})]}],
                    batch([call(3)], [response({"value": 3})]))
    row = convert(exporter, monkeypatch, value)
    assert [m["loss"] for m in row["messages"] if m["role"] == "tool_call"] == [False, False, True]


@pytest.mark.parametrize("saved_reason", [False, True])
def test_canonical_raw_error_context_survives_visible_truncation(exporter, monkeypatch, saved_reason):
    failed_call = call("bad")
    failed_response = response("truncated", raw='{"error":"bad type"}')
    if saved_reason:
        # QueryGen's saved mask evidence must survive absent full raw execution text.
        failed_call["sft_mask_reasons"] = ["failed_tool_call"]
        failed_response.pop("raw")
    value = attempt(batch([failed_call, call(2)], [failed_response, response({"value": 2})]),
                    batch([call(3)], [response({"value": 3})]))
    frozen = deepcopy(value)
    assert flags(exporter, value) == [False, False, True]
    row = convert(exporter, monkeypatch, value)
    assert [m["loss"] for m in row["messages"] if m["role"] == "tool_call"] == [False, False, True]
    results = [json.loads(m["content"]) for m in row["messages"] if m["role"] == "tool_response"]
    assert results == [{"result": "truncated"}, {"value": 2}, {"value": 3}]
    assert value == frozen


def test_canonical_existing_false_is_not_restored(exporter):
    value = attempt(batch([call(1), call(2, loss=False)], [response(), response({"value": 2})]),
                    batch([call(3)], [response({"value": 3})]))
    frozen = deepcopy(value)
    assert flags(exporter, value) == [False, False, True]
    assert value == frozen


def test_canonical_rejected_record_masks_batch_but_not_recovery(exporter):
    value = attempt(batch([call(1), call(2)], [response("redacted", rejected=True), response({"value": 2})]),
                    batch([call(3)], [response({"value": 3})]))
    frozen = deepcopy(value)
    assert flags(exporter, value) == [False, False, True]
    assert value == frozen


@pytest.mark.parametrize("loss", [None, 0, 1, "true", "false"])
@pytest.mark.parametrize("role", ["assistant", "tool_call"])
def test_validate_swift_row_requires_boolean_supervision_flags(exporter, loss, role):
    row = {"tools": json.dumps([{"function": {"name": "demo_read"}}]), "messages": [
        {"role": "system", "content": "System"},
        {"role": "assistant", "content": "Reasoning", "loss": True},
        {"role": "tool_call", "content": json.dumps({"name": "demo_read", "arguments": {}}), "loss": True},
        {"role": "tool_response", "content": "{}"},
        {"role": "assistant", "content": "Done", "loss": True},
    ]}
    exporter.validate_swift_row(row)
    row["messages"][1 if role == "assistant" else 2]["loss"] = loss
    with pytest.raises(ValueError, match="require boolean loss"):
        exporter.validate_swift_row(row)


@pytest.mark.parametrize("flags_", [(True, False), (False, True)])
def test_validator_rejects_mixed_parallel_masks(exporter, flags_):
    row = {"tools": json.dumps([{"function": {"name": "demo_read"}}]), "messages": [
        {"role": "system", "content": "System"},
        *[{"role": "tool_call", "content": json.dumps({"name": "demo_read", "arguments": {}}), "loss": flag}
          for flag in flags_],
        {"role": "assistant", "content": "Done", "loss": True},
    ]}
    with pytest.raises(ValueError, match="share batch loss"):
        exporter.validate_swift_row(row)


@pytest.mark.parametrize("separate_content", [False, True])
def test_validator_requires_masked_batch_reasoning_and_keeps_recovery(exporter, separate_content):
    row = {"tools": json.dumps([{"function": {"name": "demo_read"}}]), "messages": [
        {"role": "system", "content": "System"},
        {"role": "assistant", "content": "<think>BATCH_PLAN</think>", "loss": True},
        *([{"role": "assistant", "content": "CONTENT", "loss": True}] if separate_content else []),
        {"role": "tool_call", "content": json.dumps({"name": "demo_read", "arguments": {}}), "loss": False},
        {"role": "tool_response", "content": "{}"},
        {"role": "assistant", "content": "<think>RECOVERY</think>", "loss": True},
        {"role": "assistant", "content": "Done", "loss": True},
    ]}
    with pytest.raises(ValueError, match="also mask its reasoning"):
        exporter.validate_swift_row(row)
    row["messages"][1]["loss"] = False
    exporter.validate_swift_row(row)


@pytest.mark.parametrize("messages", [[], None, {}, [None], [{"role": "assistant", "content": 1}]])
def test_validator_rejects_malformed_message_container(exporter, messages):
    with pytest.raises(ValueError, match="messages"):
        exporter.validate_swift_row({"tools": json.dumps([{"function": {"name": "read"}}]), "messages": messages})


@pytest.mark.parametrize("tools", [None, [], "null", "{}", "[]", '[{"function": {}}]'])
def test_validator_rejects_malformed_tools(exporter, tools):
    with pytest.raises(ValueError):
        exporter.validate_swift_row({"tools": tools, "messages": []})


@pytest.mark.parametrize("boundary", [None, True, -1, 2, 1.0, "0"])
def test_validator_requires_exact_current_boundary(exporter, boundary):
    row = {"tools": json.dumps([{"function": {"name": "read"}}]), "messages": [
        {"role": "system", "content": "System"}, {"role": "assistant", "content": "Done", "loss": True}],
        "metadata": {"sft_validation": {"current_message_start": boundary}}}
    with pytest.raises(ValueError, match="current_message_start"):
        exporter.validate_swift_row(row, sft_schema="reasoning-action")


def test_validator_does_not_unmask_historical_reasoning(exporter):
    row = {"tools": json.dumps([{"function": {"name": "read"}}]), "messages": [
        {"role": "system", "content": "System"}, {"role": "assistant", "content": "History", "loss": True},
        {"role": "assistant", "content": "Done", "loss": True}],
        "metadata": {"sft_validation": {"current_message_start": 2}}}
    with pytest.raises(ValueError, match="history"):
        exporter.validate_swift_row(row, sft_schema="reasoning-action")


def test_current_no_reasoning_turns_get_empty_thinking_wrappers(exporter, monkeypatch):
    value = attempt(
        batch([call(1)], [response()]),
        [{"role": "assistant", "content": "Preamble", "reasoning_content": "", "tools": [call(2)]},
         {"role": "tool", "content": "", "tools": [response({"value": 2})]}],
    )
    value["trajectory"][-1].pop("reasoning_content")
    row = convert(exporter, monkeypatch, value)
    messages = row["messages"]
    start = row["metadata"]["sft_validation"]["current_message_start"]
    assert current_thinking_issue(messages, start) is None
    empty = [m for m in messages if m["role"] == "assistant"
             and m["content"].startswith(THINK_OPEN)
             and reasoning_and_content(m) == ("", "")]
    assert len(empty) == 2
    assert all(m["content"] == f"{THINK_OPEN}\n\n{THINK_CLOSE}\n" and m["loss"] is True
               for m in empty)
    preamble = next(i for i, m in enumerate(messages) if m["content"] == "Preamble")
    assert messages[preamble - 1]["content"] == f"{THINK_OPEN}\n\n{THINK_CLOSE}\n"
    assert messages[-1]["content"] == "Completed."
    assert messages[-2]["content"] == f"{THINK_OPEN}\n\n{THINK_CLOSE}\n"
    exporter.validate_swift_row(row, sft_schema="reasoning-action")


def test_empty_wrapper_loss_follows_masked_turn_supervision(exporter, monkeypatch):
    value = attempt(
        [{"role": "assistant", "content": "", "reasoning_content": "", "tools": [call("bad")]},
         {"role": "tool", "content": "", "tools": [response({"success": False})]}],
        [{"role": "assistant", "content": "Preamble", "reasoning_content": "", "tools": [call(2)]},
         {"role": "tool", "content": "", "tools": [response({"success": False})]}],
        batch([call(3)], [response({"value": 3})]),
    )
    row = convert(exporter, monkeypatch, value)
    messages = row["messages"]
    empty = [m for m in messages if m["role"] == "assistant"
             and m["content"].startswith(THINK_OPEN)
             and reasoning_and_content(m) == ("", "")]
    assert [m["loss"] for m in empty] == [False, True]
    preamble = next(i for i, m in enumerate(messages) if m["content"] == "Preamble")
    assert messages[preamble - 1] is empty[1]
    assert messages[preamble + 1]["role"] == "tool_call" and messages[preamble + 1]["loss"] is False
    exporter.validate_swift_row(row, sft_schema="reasoning-action")


def test_validate_swift_row_requires_closed_current_thinking_wrapper(exporter):
    messages = [
        {"role": "system", "content": "System"},
        {"role": "user", "content": "Request"},
        {"role": "assistant", "content": f"{THINK_OPEN}\n\n{THINK_CLOSE}\n", "loss": False},
        {"role": "tool_call", "content": json.dumps({"name": "demo_read", "arguments": {"value": 1}}),
         "loss": True},
        {"role": "tool_response", "content": "{}"},
        {"role": "assistant", "content": f"{THINK_OPEN}\n\n{THINK_CLOSE}\n", "loss": True},
        {"role": "assistant", "content": "Done.", "loss": True},
    ]
    row = {"tools": json.dumps(TOOLS), "messages": messages,
           "metadata": {"sft_validation": {"current_message_start": 1}}}
    exporter.validate_swift_row(row)
    damaged = deepcopy(row)
    del damaged["messages"][5]
    with pytest.raises(ValueError, match="(?:missing a thinking wrapper|unclosed)"):
        exporter.validate_swift_row(damaged)
    damaged = deepcopy(row)
    damaged["messages"][2]["content"] = f"{THINK_OPEN}\nunclosed"
    with pytest.raises(ValueError, match="(?:missing a thinking wrapper|unclosed)"):
        exporter.validate_swift_row(damaged)


def test_validate_swift_row_rejects_unclosed_thinking_in_later_current_block(exporter):
    messages = [
        {"role": "system", "content": "System"},
        {"role": "user", "content": "Request"},
        {"role": "assistant", "content": f"{THINK_OPEN}\nunclosed", "loss": False},
        {"role": "tool_call", "content": json.dumps({"name": "demo_read", "arguments": {"value": 1}}),
         "loss": False},
        {"role": "tool_response", "content": "{}"},
        {"role": "assistant", "content": f"{THINK_OPEN}\nvalid\n{THINK_CLOSE}\n", "loss": True},
        {"role": "tool_call", "content": json.dumps({"name": "demo_read", "arguments": {"value": 1}}),
         "loss": True},
        {"role": "tool_response", "content": "{}"},
        {"role": "assistant", "content": "Done.", "loss": True},
    ]
    row = {"tools": json.dumps(TOOLS), "messages": messages,
           "metadata": {"sft_validation": {"current_message_start": 1}}}
    with pytest.raises(ValueError, match="unclosed"):
        exporter.validate_swift_row(row, sft_schema="reasoning-action")


def test_ensure_current_thinking_is_idempotent_and_leaves_history_untouched():
    history = {"role": "assistant", "content": "History", "loss": False}
    current = {"role": "assistant", "content": "No wrapper", "loss": True}
    wrapped, positions = ensure_current_thinking([history, current], 1)
    assert wrapped[0] == history
    assert positions[0] == 0
    assert wrapped[1]["content"] == f"{THINK_OPEN}\n\n{THINK_CLOSE}\n"
    assert wrapped[2] == current
    assert current_thinking_issue(wrapped, 1) is None
    again, again_positions = ensure_current_thinking(wrapped, 1)
    assert again == wrapped
    assert again_positions == {index: index for index in range(len(wrapped))}
