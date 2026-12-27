import json
from pathlib import Path
import subprocess

import pytest

from src.data.sft_messages import ensure_current_thinking


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def row():
    tools = [{"type": "function", "function": {
        "name": "lookup", "parameters": {"type": "object"},
    }}]
    return {
        "tools": json.dumps(tools),
        "messages": [
            {"role": "system", "content": "System"},
            {"role": "user", "content": "Request"},
            {"role": "tool_call", "content": '{"name":"lookup","arguments":{}}', "loss": True},
            {"role": "tool_response", "content": '{"ok":true}'},
            {"role": "assistant", "content": "Done.", "loss": True},
        ],
    }


@pytest.fixture
def run_sft(tmp_path):
    def run(*rows, sft_format=None):
        path = tmp_path / "renamed.jsonl"
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        command = ["bash", str(ROOT / "scripts/data/validate_data.sh"), str(path), "--split", "sft"]
        if sft_format:
            command.extend(["--sft-format", sft_format])
        return subprocess.run(command, cwd=tmp_path, capture_output=True, text=True, check=False)
    return run


def test_sft_format_is_independent_of_filename(row, run_sft):
    row["metadata"] = {"source": "review"}
    result = run_sft(row)
    assert result.returncode == 1
    assert "Swift rows must contain only messages and tools" in result.stdout
    assert run_sft(row, sft_format="export").returncode == 0


@pytest.mark.parametrize("tool_name", ["lookup", "unused"])
def test_invalid_menu_schema_reports_and_continues(row, run_sft, tool_name):
    tools = json.loads(row["tools"])
    invalid_tool = {"type": "function", "function": {
        "name": tool_name, "parameters": {"type": "typo"},
    }}
    if tool_name == "lookup":
        tools[0] = invalid_tool
    else:
        tools.append(invalid_tool)
    result = run_sft(dict(row, tools=json.dumps(tools)), row)
    assert result.returncode == 1
    assert f"{tool_name} has invalid parameters schema" in result.stdout
    assert "SFT tool calls: 1" in result.stdout
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize("final, diagnostic", [
    ({"content": "<think>Plan</think>"}, "must have visible content"),
    ({"content": "<think>Unfinished"}, "must have visible content"),
    ({"loss_scale": 0}, "only reasoning may use a non-unit loss_scale"),
])
def test_final_reply_requires_visible_supervised_text(row, run_sft, final, diagnostic):
    row["messages"][-1].update(final)
    result = run_sft(row)
    assert result.returncode == 1
    assert diagnostic in result.stdout


def test_tool_batch_disallows_mixed_loss_scales(row, run_sft):
    messages = row["messages"]
    messages[3:3] = [dict(messages[2], loss_scale=0.5), messages[3].copy()]
    result = run_sft(row)
    assert result.returncode == 1
    assert "only reasoning may use a non-unit loss_scale" in result.stdout


@pytest.mark.parametrize("scale, loss, expected", [(0.5, True, 0), (0, False, 0), (0, True, 1)])
def test_reasoning_accepts_valid_weights(row, run_sft, scale, loss, expected):
    row["messages"].insert(2, {
        "role": "assistant", "content": "<think>Check lookup.</think>", "loss": loss, "loss_scale": scale,
    })
    assert run_sft(row).returncode == expected


def test_response_requires_json(row, run_sft):
    row["messages"][3]["content"] = "plain text"
    result = run_sft(row)
    assert result.returncode == 1
    assert "message 4: invalid tool response JSON" in result.stdout


@pytest.mark.parametrize("masked", [False, True])
def test_adjacent_identical_execution_requires_batch_mask(row, run_sft, masked):
    call = dict(row["messages"][2], loss=not masked)
    response = row["messages"][3].copy()
    row["messages"][4:4] = [call, response]
    result = run_sft(row)
    assert result.returncode == (0 if masked else 1)
    if not masked:
        assert "adjacent identical call/response" in result.stdout


def test_failed_response_requires_masked_call(row, run_sft):
    row["messages"][3]["content"] = '{"success":false,"error":"lookup was rejected"}'
    result = run_sft(row)
    assert result.returncode == 1
    assert "message 4: failed response must mask its tool batch (call at message 3)" in result.stdout
    row["messages"][2]["loss"] = False
    assert run_sft(row).returncode == 0


def test_nullable_schema_matches_export_semantics(row, run_sft):
    tools = json.loads(row["tools"])
    tools[0]["function"]["parameters"] = {
        "type": "object", "properties": {"value": {"type": "string", "nullable": True}},
    }
    row["tools"] = json.dumps(tools)
    row["messages"][2]["content"] = '{"name":"lookup","arguments":{"value":null}}'
    assert run_sft(row).returncode == 0


def test_unknown_kwargs_are_rejected_even_without_additional_properties(row, run_sft):
    tools = json.loads(row["tools"])
    tools[0]["function"]["parameters"] = {"type": "object", "properties": {"value": {"type": "string"}}}
    row["tools"] = json.dumps(tools)
    row["messages"][2]["content"] = '{"name":"lookup","arguments":{"typo":"test"}}'
    result = run_sft(row)
    assert result.returncode == 1
    assert "Additional properties" in result.stdout


@pytest.mark.parametrize("index, content, diagnostic", [
    (2, '{"name":"lookup","arguments":{"value":"\ufffd"}}',
     "message 3: supervised text contains a replacement character"),
    (4, "Done with \ufffd.", "message 5: supervised text is garbled or non-English: ['garbled:\ufffd']"),
])
def test_supervised_text_rejects_replacement_characters(row, run_sft, index, content, diagnostic):
    tools = json.loads(row["tools"])
    tools[0]["function"]["parameters"] = {"type": "object", "properties": {"value": {"type": "string"}}}
    row.update(tools=json.dumps(tools))
    row["messages"][index]["content"] = content
    result = run_sft(row)
    assert result.returncode == 1
    assert diagnostic in result.stdout


def test_supervised_assistant_text_rejects_stray_foreign_script(row, run_sft):
    row["messages"].insert(2, {
        "role": "assistant", "content": "<think>Check the \u534a\u65e5 horizon.</think>", "loss": True,
    })
    result = run_sft(row)
    assert result.returncode == 1
    assert "message 3: supervised text is garbled or non-English: ['foreign:\u534a\u65e5']" in result.stdout
    row["messages"][2]["loss"] = False
    assert run_sft(row).returncode == 0


def test_quoted_foreign_text_and_single_greek_letters_are_valid(row, run_sft):
    row["messages"][3]["content"] = '{"result":"\u53f0\u7063\u516c\u53f8"}'
    row["messages"].insert(4, {"role": "assistant", "content": "Use \u0394 and \u53f0\u7063\u516c\u53f8.", "loss": True})
    assert run_sft(row).returncode == 0


def test_masked_text_and_responses_may_carry_replacement_characters(row, run_sft):
    row["messages"][2].update(content='{"name":"lookup","arguments":{"value":"\ufffd"}}', loss=False)
    row["messages"][3]["content"] = '{"result":"\ufffd"}'
    assert run_sft(row).returncode == 0


def test_report_json_cannot_overwrite_input(tmp_path, row):
    path = tmp_path / "train.jsonl"
    original = json.dumps(row) + "\n"
    path.write_text(original)
    result = subprocess.run([
        "bash", str(ROOT / "scripts/data/validate_data.sh"), str(path),
        "--split", "sft", "--report-json", str(path),
    ], capture_output=True, text=True)
    assert result.returncode == 2
    assert "must not overwrite dataset inputs" in result.stderr
    assert path.read_text() == original


def test_remote_schema_references_are_not_fetched(row, run_sft):
    tools = json.loads(row["tools"])
    tools[0]["function"]["parameters"] = {"$ref": "https://example.invalid/schema.json"}
    row["tools"] = json.dumps(tools)
    result = run_sft(row)
    assert result.returncode == 1
    assert "sft_schema_definition" in result.stdout
    assert "Traceback" not in result.stderr


def test_hierarchical_rl_none_system_content_reports_cleanly(tmp_path, capsys):
    from src.data.validate_data import Report, validate_rl

    envs_dir = tmp_path / "envs"
    envs_dir.mkdir()
    rl_path = tmp_path / "rl.jsonl"
    rows = [{
        "id": "demo_none",
        "prompt": [{"role": "system", "content": None}, {"role": "user", "content": "hi"}],
        "label": {"ground_truth": []},
        "metadata": {"tool_protocol": "hierarchical", "ecosystem": "Demo", "active_envs": ["A"]},
    }]
    rl_path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    report = Report(50)
    validate_rl(rl_path, envs_dir, report)
    out = capsys.readouterr().out
    assert report.issues[("error", "rl_row")] == 1
    assert "invalid message role or content" in out


def test_recorded_boundary_requires_current_thinking_wrapper(row, run_sft):
    row["messages"], _ = ensure_current_thinking([
        {"role": "system", "content": "System"},
        {"role": "user", "content": "Request"},
        {"role": "tool_call", "content": '{"name":"lookup","arguments":{}}', "loss": True},
        {"role": "tool_response", "content": '{"ok":true}'},
        {"role": "assistant", "content": "Done.", "loss": True},
    ], 1)
    row["metadata"] = {"sft_validation": {"current_message_start": 1}}
    assert run_sft(row, sft_format="export").returncode == 0
    del row["messages"][5]  # remove the wrapper before the final assistant reply
    result = run_sft(row, sft_format="export")
    assert result.returncode == 1
    assert "current assistant turn is missing a thinking wrapper" in result.stdout
