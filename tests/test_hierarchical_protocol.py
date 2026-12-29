import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.data.discovery import render_phase, validate_protocol
from src.data.sft_messages import (
    THINK_CLOSE, THINK_OPEN, current_thinking_issue, ensure_current_thinking,
)
from src.eval.toolagent.runtime.session import Session
from src.tools.discovery import (
    CALL, LEGACY_TOOLS, LOAD_ENVIRONMENT, PREVIOUS_TOOLS, PROTOCOL, TOOLS, UNLOCK, instructions,
)
from src.tools.tool_parser import ToolCall


NAME = "ledger_record"
PARAMETERS = {"type": "object", "properties": {"count": {"type": "integer"}}, "required": ["count"]}
TARGET = {"type": "function", "function": {"name": NAME, "description": "Record count.", "parameters": PARAMETERS}}
GROUPS = {"Ledger": [TARGET]}


def call(name, **args):
    return ToolCall(name=name, arguments=json.dumps(args))


@pytest.mark.parametrize(("menu", "environment_tool", "unlock_tool"), [
    (TOOLS, "load_environment_tools", "unlock_agent_tool"),
    (PREVIOUS_TOOLS, "load_environment_tools", "unlock_agent_tool"),
    (LEGACY_TOOLS, "list_environment_tools", "load_agent_tool"),
])
def test_only_previously_unlocked_valid_calls_reach_manager(menu, environment_tool, unlock_tool):
    assert [entry["function"]["name"] for entry in menu] == [environment_tool, unlock_tool, "call_agent_tool"]
    manager = Mock()
    manager.resolve_server.return_value = "Ledger"
    manager.discovery_groups.return_value = GROUPS
    manager.call_tool.return_value = "recorded"
    task = {"envs": ["Ledger"], "tools": menu, "business_tools": [TARGET],
            "initial_state": {"Ledger": {}}, "tool_protocol": PROTOCOL}
    session = Session(manager, task)
    unlock = call(unlock_tool, agent_tool_name=NAME)
    execute = call(CALL, agent_tool_name=NAME, arguments='{"count":2}')
    listed, events = session.execute([call(environment_tool, environment_name="Ledger")])
    assert json.loads(listed[0]) == [{"name": NAME, "summary": "Record count."}]
    assert not events
    other_unlock = "load_agent_tool" if unlock_tool == UNLOCK else UNLOCK
    for batch in ([execute], [call(NAME, count=2)], [call(other_unlock, agent_tool_name=NAME), execute], [unlock, execute]):
        results, events = session.execute(batch)
        assert results[-1].startswith("Error calling") and not events
    for invalid in ('{"count":"2"}', '{"count":2,"count":3}', '{"count":NaN}', '[]'):
        _, events = session.execute([call(CALL, agent_tool_name=NAME, arguments=invalid)])
        assert not events
    manager.call_tool.assert_not_called()
    assert session.execute([execute])[1] == [{"name": NAME, "arguments": {"count": 2}, "raw_result": "recorded"}]
    assert not Session(manager, task).execute([execute])[1]


def test_swift_validation_requires_observed_contract_and_typed_payload():
    source = [{"role": "tool_call", "loss": True, "content": json.dumps({"name": NAME, "arguments": {"count": 2}})},
              {"role": "tool_response", "content": '{"ok":true}'}]
    phase, mapping = render_phase(source, GROUPS)
    assert mapping[0] == 4
    assert [json.loads(m["content"])["name"] for m in phase if m["role"] == "tool_call"] == [
        LOAD_ENVIRONMENT, UNLOCK, CALL,
    ]
    prefix = [{"role": "system", "content": ""}, {"role": "user", "content": "Record two"}]
    row = {"tools": json.dumps(TOOLS), "messages": prefix + phase}
    meta = {"discovery_phases": [{"start": 1, "groups": GROUPS}]}
    validate_protocol(row, meta)
    validate_protocol({**row, "tools": json.dumps(PREVIOUS_TOOLS)}, meta)
    legacy_names = dict(zip((LOAD_ENVIRONMENT, UNLOCK), ("list_environment_tools", "load_agent_tool")))
    legacy_messages = []
    for message in row["messages"]:
        if message["role"] == "tool_call":
            payload = json.loads(message["content"])
            payload["name"] = legacy_names.get(payload["name"], payload["name"])
            message = {**message, "content": json.dumps(payload)}
        legacy_messages.append(message)
    validate_protocol({"tools": json.dumps(LEGACY_TOOLS), "messages": legacy_messages}, meta)
    with pytest.raises(ValueError, match="advertised"):
        validate_protocol({**row, "messages": legacy_messages}, meta)
    with pytest.raises(ValueError, match="earlier turn"):
        validate_protocol({**row, "messages": prefix + phase[:2] + phase[4:]}, meta)
    phase[4]["content"] = json.dumps({"name": CALL, "arguments": {"agent_tool_name": NAME, "arguments": '{"count":"2"}'}})
    with pytest.raises(ValueError, match="count"):
        validate_protocol(row, meta)


def test_instruction_distinguishes_browsing_from_unlocking_the_current_attempt():
    prompt = instructions("Ledger", {"Ledger": "Records entries"})
    assert all(name in prompt for name in (LOAD_ENVIRONMENT, UNLOCK, CALL))
    assert "current attempt" in prompt and "later turn" in prompt
    assert "JSON object string" in prompt and "double-encoded" in prompt


def test_render_phase_resets_discovery_after_each_user_turn():
    source = [
        {"role": "user", "content": "First"},
        {"role": "tool_call", "loss": True,
         "content": json.dumps({"name": NAME, "arguments": {"count": 1}})},
        {"role": "tool_response", "content": "{\"ok\":true}"},
        {"role": "user", "content": "Second"},
        {"role": "tool_call", "loss": True,
         "content": json.dumps({"name": NAME, "arguments": {"count": 2}})},
        {"role": "tool_response", "content": "{\"ok\":true}"},
    ]
    rendered, _ = render_phase(source, GROUPS)
    names = [json.loads(item["content"])["name"] for item in rendered if item["role"] == "tool_call"]
    assert names.count(LOAD_ENVIRONMENT) == 2
    assert names.count(UNLOCK) == 2


def test_render_phase_preserves_masked_unknown_historical_call():
    source = [
        {"role": "tool_call", "loss": False,
         "content": json.dumps({"name": "removed_tool", "arguments": {}})},
        {"role": "tool_response", "content": "{\"error\":\"removed\"}"},
    ]
    rendered, mapping = render_phase(source, GROUPS)
    assert mapping[0] == 0
    assert json.loads(rendered[0]["content"])["name"] == CALL
    assert rendered[0]["loss"] is False


def test_validate_protocol_allows_user_turns_inside_one_phase():
    source = [
        {"role": "user", "content": "First"},
        {"role": "tool_call", "loss": True,
         "content": json.dumps({"name": NAME, "arguments": {"count": 1}})},
        {"role": "tool_response", "content": "{\"ok\":true}"},
        {"role": "user", "content": "Second"},
        {"role": "tool_call", "loss": True,
         "content": json.dumps({"name": NAME, "arguments": {"count": 2}})},
        {"role": "tool_response", "content": "{\"ok\":true}"},
    ]
    rendered, _ = render_phase(source, GROUPS)
    validate_protocol(
        {"tools": json.dumps(TOOLS),
         "messages": [{"role": "system", "content": ""}] + rendered},
        {"discovery_phases": [{"start": 1, "groups": GROUPS}]},
    )


@pytest.mark.parametrize("groups", [None, [], {"Ledger": None}, {"Ledger": [{"bad": True}]}])
def test_validate_protocol_rejects_malformed_phase_groups_as_value_error(groups):
    source = [{"role": "tool_call", "loss": True, "content": json.dumps({"name": NAME, "arguments": {"count": 2}})},
              {"role": "tool_response", "content": '{"ok":true}'}]
    phase, _ = render_phase(source, GROUPS)
    row = {"tools": json.dumps(TOOLS), "messages": [{"role": "system", "content": ""},
                                           {"role": "user", "content": "Record two"}] + phase}
    with pytest.raises(ValueError, match="Invalid hierarchical phase contract"):
        validate_protocol(row, {"discovery_phases": [{"start": 1, "groups": groups}]})


def test_validate_protocol_rejects_missing_phase_groups_as_value_error():
    row = {"tools": json.dumps(TOOLS), "messages": [
        {"role": "system", "content": ""},
        {"role": "user", "content": "Record two"},
    ]}
    with pytest.raises(ValueError, match="Invalid hierarchical phase contract"):
        validate_protocol(row, {"discovery_phases": [{"start": 1}]})
@pytest.mark.parametrize("start", [0, 2, -1])
def test_validate_protocol_rejects_phase_start_not_at_user_boundary(start):
    source = [{"role": "tool_call", "loss": True, "content": json.dumps({"name": NAME, "arguments": {"count": 2}})},
              {"role": "tool_response", "content": '{"ok":true}'}]
    phase, _ = render_phase(source, GROUPS)
    row = {"tools": json.dumps(TOOLS), "messages": [{"role": "system", "content": ""},
                                           {"role": "user", "content": "Record two"}] + phase}
    with pytest.raises(ValueError, match="Invalid hierarchical phase boundaries"):
        validate_protocol(row, {"discovery_phases": [{"start": start, "groups": GROUPS}]})


def test_tool_descriptions_are_self_contained_with_argument_descriptions():
    names = {entry["function"]["name"] for entry in TOOLS}
    for entry in TOOLS:
        fn = entry["function"]
        others = names - {fn["name"]}
        assert not any(other in fn["description"] for other in others)
        for prop in fn["parameters"]["properties"].values():
            assert isinstance(prop.get("description"), str) and prop["description"].strip()
            assert not any(other in prop["description"] for other in others)


def test_hierarchical_package_resets_unlocks_and_verifies_audit(tmp_path):
    from src.data.process_data import validate_swift_row
    from src.data.validate_data import file_sha256, validate_package

    def phase(count, loss):
        rendered = render_phase([
            {"role": "user", "content": f"Record {count}"},
            {"role": "tool_call", "loss": loss, "content": json.dumps({"name": NAME, "arguments": {"count": count}})},
            {"role": "tool_response", "content": '{"ok":true}'},
            {"role": "assistant", "content": "Recorded", "loss": loss},
        ], GROUPS)[0]
        return ensure_current_thinking(rendered, 1)[0]

    history = [{"role": "system", "content": "Ledger"}] + phase(1, False)
    current = phase(2, True)
    contracts = [{"start": index, "groups": GROUPS} for index in (1, len(history))]
    metadata = {"tool_protocol": PROTOCOL, "discovery_phases": contracts,
                "sft_validation": {"current_message_start": len(history)}}
    projection = {"messages": history + current, "tools": json.dumps(TOOLS)}
    validate_swift_row({**projection, "metadata": metadata})
    missing_unlock = {**projection, "messages": history + current[:1] + current[7:]}
    with pytest.raises(ValueError, match="earlier turn"):
        validate_swift_row({**missing_unlock, "metadata": metadata})
    for starts in ([1], [1, len(history) + 1]):
        with pytest.raises(ValueError, match="(?:phase boundaries|earlier turn)"):
            validate_protocol(missing_unlock, {"discovery_phases": [{"start": i, "groups": GROUPS} for i in starts]})
    with pytest.raises(ValueError, match="current_message_start"):
        validate_protocol(projection, {**metadata, "sft_validation": {"current_message_start": 1}})

    audit = tmp_path / "sft/train.jsonl"
    audit.parent.mkdir()
    audit.write_text(json.dumps({**projection, "metadata": metadata}) + "\n")
    (audit.parent / "swift_train.jsonl").write_text(json.dumps(projection) + "\n")
    manifest = {"policy": {"sft_tool_protocol": PROTOCOL}, "files": {"sft/train.jsonl": {"sha256": file_sha256(audit)}}}
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest))
    assert validate_package(tmp_path, split="sft")["errors"] == 0
    audit.write_text(json.dumps({**projection, "metadata": {**metadata, "discovery_phases": contracts[:1]}}) + "\n")
    issues = validate_package(tmp_path, split="sft")["issues"]
    assert issues["error:sft_row"] == issues["error:manifest"] == 1
    for damage in ({"policy": ["bad"]}, {"files": {"sft/train.jsonl": []}}):
        path.write_text(json.dumps({**manifest, **damage}))
        assert validate_package(tmp_path, split="sft")["issues"]["error:manifest"] == 1


def test_mixed_package_validates_direct_and_hierarchical_rows_together(tmp_path):
    from src.data.validate_data import file_sha256, validate_package

    direct_meta = {"lifecycle_id": "d1", "phase": "phase_0", "sft_validation": {"current_message_start": 2}}
    direct_messages, _ = ensure_current_thinking([
            {"role": "system", "content": "Ledger"},
            {"role": "user", "content": "Record 1"},
            {"role": "assistant", "content": "<think>Call</think>", "loss": True},
            {"role": "tool_call", "loss": True, "content": json.dumps({"name": NAME, "arguments": {"count": 1}})},
            {"role": "tool_response", "content": '{"ok":true}'},
            {"role": "assistant", "content": "Recorded 1", "loss": True},
        ], 2)
    direct_proj = {"tools": json.dumps([TARGET]), "messages": direct_messages}
    hier_body = render_phase([
        {"role": "user", "content": "Record 2"},
        {"role": "assistant", "content": "<think>Discover</think>", "loss": True},
        {"role": "tool_call", "loss": True, "content": json.dumps({"name": NAME, "arguments": {"count": 2}})},
        {"role": "tool_response", "content": '{"ok":true}'},
        {"role": "assistant", "content": "Recorded 2", "loss": True},
    ], GROUPS)[0]
    hier_body, _ = ensure_current_thinking(hier_body, 1)
    hier_meta = {
        "lifecycle_id": "h1", "phase": "phase_0", "tool_protocol": PROTOCOL,
        "discovery_phases": [{"start": 1, "groups": GROUPS}],
        "sft_validation": {"current_message_start": 1},
    }
    hier_proj = {"tools": json.dumps(TOOLS), "messages": [{"role": "system", "content": "Ledger"}] + hier_body}

    audit = tmp_path / "sft/train.jsonl"
    audit.parent.mkdir()
    audit.write_text(
        json.dumps({**direct_proj, "metadata": direct_meta}) + "\n"
        + json.dumps({**hier_proj, "metadata": hier_meta}) + "\n"
    )
    swift = audit.parent / "swift_train.jsonl"
    swift.write_text(json.dumps(direct_proj) + "\n" + json.dumps(hier_proj) + "\n")
    manifest = {
        "policy": {"sft_tool_protocol": "mixed", "split_policy": "success-count-v1"},
        "counts": {"sft": 2},
        "row_counts": {"sft": 2},
        "files": {"sft/train.jsonl": {"sha256": file_sha256(audit), "rows": 2}},
        "phases": [
            {"lifecycle_id": "d1", "phase": "phase_0", "split": "sft", "tool_protocol": "direct",
             "row_count": 1, "student_successes": 6, "teacher_successes": 8, "student_samples": 8, "teacher_samples": 8},
            {"lifecycle_id": "h1", "phase": "phase_0", "split": "sft", "tool_protocol": PROTOCOL,
             "row_count": 1, "student_successes": 6, "teacher_successes": 8, "student_samples": 8, "teacher_samples": 8},
        ],
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest))
    result = validate_package(tmp_path, split="sft")
    assert result["errors"] == 0, result

    manifest["phases"][1]["tool_protocol"] = "direct"
    manifest_path.write_text(json.dumps(manifest))
    mismatch = validate_package(tmp_path, split="sft")
    assert mismatch["issues"]["error:membership"] == 1


def test_hierarchical_export_wraps_discovery_turns_and_remaps_masks(monkeypatch):
    from src.data import process_data as data

    failed = {"role": "assistant", "content": "Preamble", "reasoning_content": "",
              "tools": [{"name": NAME, "arguments": {"count": "bad"}}]}
    failed_result = {"role": "tool", "content": "",
                     "tools": [{"name": NAME, "result": {"success": False}}]}
    recovery = {"role": "assistant", "content": "", "reasoning_content": "Retry with two.",
                "tools": [{"name": NAME, "arguments": {"count": 2}}]}
    recovery_result = {"role": "tool", "content": "",
                       "tools": [{"name": NAME, "result": {"ok": True}}]}
    final = {"role": "assistant", "content": "Recorded.", "reasoning_content": "Done."}
    attempt = {"judge": {"decision": True}, "termination_reason": "assistant_final",
               "trajectory": [{"role": "user", "content": "Record two"}, failed, failed_result,
                               recovery, recovery_result, final]}
    task = {"construction": {}}
    turn = {"best_task": task, "init_state": {}, "start_time": ""}
    monkeypatch.setattr(data, "_training_turns",
                        lambda *a, **k: [(turn, [], [(task, [attempt])])])
    monkeypatch.setattr(data, "ecosystem_catalog",
                        lambda *a, **k: ("Ledger", {"Ledger": "Records"}, GROUPS))
    manager = SimpleNamespace(
        filter_tools=lambda envs, *, exporter_version=1: [TARGET],
    )
    rows = data.convert_to_swift_format(
        {"id": "hier-format", "envs": ["Ledger"]}, manager,
        sft_options={"tool_protocol": PROTOCOL, "sft_schema": "legacy-action"},
    )
    assert len(rows) == 1
    row = rows[0]
    messages = row["messages"]
    assert current_thinking_issue(messages, 1) is None
    preamble = next(i for i, m in enumerate(messages) if m["content"] == "Preamble")
    assert messages[preamble - 1]["content"] == f"{THINK_OPEN}\n\n{THINK_CLOSE}\n"
    load = preamble + 1
    assert messages[load]["role"] == "tool_call"
    assert json.loads(messages[load]["content"])["name"] == LOAD_ENVIRONMENT
    assert messages[load]["loss"] is False
    assert messages[load + 1]["role"] == "tool_response"
    assert messages[load + 2]["content"] == f"{THINK_OPEN}\n\n{THINK_CLOSE}\n"
    assert messages[load + 2]["loss"] is False
    assert json.loads(messages[load + 3]["content"])["name"] == UNLOCK
    mark = row["metadata"]["sft_call_masking"]["masked_calls"][0]
    marked = messages[mark["message_index"]]
    assert marked["role"] == "tool_call" and marked["loss"] is False
    payload = json.loads(marked["content"])
    assert payload["name"] == CALL
    assert payload["arguments"]["agent_tool_name"] == NAME
    data.validate_swift_row(row)
