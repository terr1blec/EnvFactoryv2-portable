"""Reasoning-only ablations preserve source admission, hard masks and payloads."""
from copy import deepcopy
import json
from types import SimpleNamespace

import pytest

from src.data import process_data
from test_sft_call_masking import exporter, attempt, batch, call, response, convert, TOOLS
from test_split_training_multi import split, _set_split_successes, InlineExecutor
from test_export_rows import evaluated_task, qualified_task


@pytest.mark.parametrize("weight", [1, .5, 0, 2])
@pytest.mark.parametrize("schema", ["legacy-action", "reasoning-action"])
@pytest.mark.parametrize("inline", [False, True])
def test_weight_changes_only_eligible_reasoning(exporter, monkeypatch, weight, schema, inline):
    value = attempt(batch([call(1), call(2, loss=False)], [response(), response({"value": 2})]),
                    batch([call(3)], [response({"value": 3})]))
    value["trajectory"][3]["content"] = "ORDINARY_CONTENT"
    if inline:
        for step in value["trajectory"]:
            if step.get("reasoning_content"):
                step["content"] = f"<think>{step.pop('reasoning_content')}</think>" + step["content"]
    history = attempt(batch([call(7)], [response({"value": 7})]))
    original = deepcopy(value)
    baseline = convert(exporter, monkeypatch, value, history=history, schema=schema)
    weighted = convert(exporter, monkeypatch, value, history=history, schema=schema, weight=weight)
    assert value == original
    assert len(baseline["messages"]) == len(weighted["messages"])
    for before, after in zip(baseline["messages"], weighted["messages"]):
        if before["role"] == "assistant" and before["content"].startswith("<think>"):
            assert {k: v for k, v in before.items() if k != "loss"} == {
                k: v for k, v in after.items() if k not in {"loss", "loss_scale"}}
            assert after["loss"] is (before["loss"] and weight > 0)
            effective = after.get("loss_scale", 1) if after["loss"] else 0
            assert effective == (weight if before["loss"] else 0)
        else:
            assert after == before
    if weight == 1:
        assert weighted == baseline  # Explicit 1 is exactly the previous export, no new fields.
    else:
        assert weighted["metadata"]["reasoning_loss_weight"] == weight
    split.validate_swift_row(weighted, sft_schema=schema, reasoning_loss_weight=weight)


@pytest.mark.parametrize("weight", [-1, float("nan"), float("inf"), -float("inf"), True, False, None, "0.5", 10**400])
def test_invalid_weights_fail_before_writing(weight, tmp_path):
    with pytest.raises(ValueError, match="reasoning_loss_weight"):
        process_data.validate_reasoning_loss_weight(weight)
    output = tmp_path / "must-not-exist.jsonl"
    with pytest.raises(ValueError, match="reasoning_loss_weight"):
        process_data.convert_to_swift_data([], output, sft_options={"reasoning_loss_weight": weight})
    assert not output.exists()


@pytest.mark.parametrize("flag", ["--reasoning_loss_weight", "--reasoning-loss-weight"])
@pytest.mark.parametrize("weight", ["1", "0.5", "0"])
def test_process_cli_weight_aliases(monkeypatch, flag, weight):
    monkeypatch.setattr("sys.argv", ["process", flag, weight])
    assert process_data.parse_args().reasoning_loss_weight == float(weight)


def test_process_cli_default(monkeypatch):
    monkeypatch.setattr("sys.argv", ["process"])
    assert process_data.parse_args().reasoning_loss_weight == 1


@pytest.mark.parametrize("value", ["-1", "nan", "inf"])
@pytest.mark.parametrize("entry", [process_data.parse_args, split.main])
def test_cli_rejects_bad_weights_before_loading_data(monkeypatch, value, entry):
    monkeypatch.setattr("sys.argv", ["process", "--reasoning_loss_weight", value])
    with pytest.raises(SystemExit) as error:
        entry()
    assert error.value.code == 2


@pytest.mark.parametrize("weight", [1, .5, 0])
def test_strict_selection_remains_identical_for_all_weights(evaluated_task, weight):
    folder = evaluated_task / "phase_0"
    _set_split_successes(folder, student_successes=0, teacher_successes=1)
    job = (str(folder), "qwen9b", "deepseek41", .2, .8, "all-distinct-teacher", "reasoning-action", "success-count-v1")
    original_record, original_rows = split.process_phase(job)
    record, rows = split.process_phase((*job, weight))
    assert record == original_record and len(rows) == len(original_rows) == 1
    assert rows[0]["metadata"]["example_id"] == original_rows[0]["metadata"]["example_id"]
    split.validate_swift_row(rows[0], sft_schema="reasoning-action", reasoning_loss_weight=weight)


def test_zero_weight_does_not_admit_hard_mask_only_reasoning(exporter, monkeypatch):
    value = attempt(batch([call(loss=False)], [response()]), batch([call(2)], [response({"value": 2})]))
    value["trajectory"][3].pop("reasoning_content")
    value["trajectory"][-1].pop("reasoning_content")
    task = {"construction": {}}
    monkeypatch.setattr(exporter, "_training_turns", lambda *a, **k: [
        ({"best_task": task, "init_state": {}, "start_time": ""}, [], [(task, [value])]),
    ])
    log = exporter.ExportLog()
    assert exporter.convert_to_swift_format({"id": "ineligible", "envs": ["Demo"]},
        SimpleNamespace(filter_tools=lambda envs: deepcopy(TOOLS)), log=log,
        sft_options={"sft_schema": "reasoning-action", "reasoning_loss_weight": 0}) == []
    assert "no_valid_current_supervised_reasoning" in log.excluded[0]["reason"]


@pytest.mark.parametrize("weight", [1, .5, 0])
@pytest.mark.parametrize("schema", ["legacy-action", "reasoning-action"])
@pytest.mark.parametrize("final", [
    "<think>Everything is ready.</think>", "  <think></think> \n",
    "<think>Still deciding what to say", "  <think>\n",
])
def test_think_only_final_is_ineligible_before_weighting(exporter, weight, schema, final):
    value = attempt(batch([call()], [response()]))
    value["trajectory"][-1] = {"role": "assistant", "content": final}
    issue, _ = exporter._validate_reasoning_action_attempt(value, TOOLS)
    assert issue == "missing_current_supervised_final_reply"
    task = {"validity_status": "valid", "query": "Complete the work.", "construction": {}, "reference": value}
    sample = {"id": "think-only-final", "envs": ["Demo"], "scenarios": [{"phases": [], "turns": [
        {"best_task": task, "init_state": {}, "start_time": ""},
    ]}]}
    assert exporter.convert_to_swift_format(sample,
        SimpleNamespace(filter_tools=lambda envs: deepcopy(TOOLS), builtin_servers=()),
        sft_options={"sft_schema": schema, "reasoning_loss_weight": weight}) == []


@pytest.mark.parametrize("reason", ["response_truncated", "generation_budget", "context_budget"])
def test_explicitly_truncated_eval_attempt_is_already_excluded(reason):
    from test_sft_call_masking import raw_attempt

    value = raw_attempt()
    assert process_data._eval_attempt_to_sft_attempt("Complete the work.", value) is not None
    value["termination_reason"] = reason
    assert process_data._eval_attempt_to_sft_attempt("Complete the work.", value) is None


@pytest.mark.parametrize("weight", [1, .5, 0])
@pytest.mark.parametrize("schema", ["legacy-action", "reasoning-action"])
def test_inline_think_with_real_final_remains_valid(exporter, monkeypatch, weight, schema):
    value = attempt(batch([call()], [response()]))
    value["trajectory"][-1] = {"role": "assistant", "content": "<think>Ready.</think> Completed."}
    row = convert(exporter, monkeypatch, value, schema=schema, weight=weight)
    assert row["messages"][-1] == {"role": "assistant", "content": "Completed.", "loss": True}
    split.validate_swift_row(row, sft_schema=schema, reasoning_loss_weight=weight)


@pytest.mark.parametrize("weight", [1, .5, 0])
@pytest.mark.parametrize("schema", ["legacy-action", "reasoning-action"])
@pytest.mark.parametrize("unclosed", [False, True])
def test_validator_rejects_missing_or_unclosed_final(exporter, monkeypatch, weight, schema, unclosed):
    row = convert(exporter, monkeypatch, attempt(batch([call()], [response()])), schema=schema, weight=weight)
    if unclosed:
        row["messages"][-1]["content"] = "<think>Still deciding what to say"
    else:
        row["messages"].pop()  # Leave the final reasoning fragment, but no actual answer.
    with pytest.raises(ValueError, match="final assistant reply"):
        split.validate_swift_row(row, sft_schema=schema, reasoning_loss_weight=weight)


@pytest.mark.parametrize("weight", [1, .5, 0])
@pytest.mark.parametrize("schema", ["legacy-action", "reasoning-action"])
def test_final_without_new_reasoning_and_with_literal_tag_is_valid(exporter, monkeypatch, weight, schema):
    value = attempt(batch([call()], [response()]))
    text = "Completed. The literal <think> tag is part of this explanation."
    value["trajectory"][-1] = {"role": "assistant", "content": text}
    row = convert(exporter, monkeypatch, value, schema=schema, weight=weight)
    assert row["messages"][-1] == {"role": "assistant", "content": text, "loss": True}
    split.validate_swift_row(row, sft_schema=schema, reasoning_loss_weight=weight)


@pytest.mark.parametrize("role", ["tool_call", "final"])
def test_validator_rejects_weights_on_non_reasoning(exporter, monkeypatch, role):
    row = convert(exporter, monkeypatch, attempt(batch([call()], [response()])), weight=.5)
    message = row["messages"][-1] if role == "final" else next(m for m in row["messages"] if m["role"] == role)
    message["loss_scale"] = 0
    with pytest.raises(ValueError, match="action/content/final"):
        split.validate_swift_row(row, sft_schema="reasoning-action", reasoning_loss_weight=.5)


def test_validator_requires_explicit_zero_weight(exporter, monkeypatch):
    row = convert(exporter, monkeypatch, attempt(batch([call()], [response()])), weight=0)
    with pytest.raises(ValueError, match="reasoning"):
        split.validate_swift_row(row, sft_schema="reasoning-action")
    split.validate_swift_row(row, sft_schema="reasoning-action", reasoning_loss_weight=0)


@pytest.mark.parametrize("weight", [1, .5, 0])
def test_generic_cli_writes_weighted_jsonl_and_manifest(evaluated_task, tmp_path, monkeypatch, weight):
    output = tmp_path / "generic.jsonl"
    manifest_path = tmp_path / "generic-manifest.json"
    monkeypatch.setattr("sys.argv", ["process", "--raw_data_folder", str(evaluated_task),
        "--swift_sft_output_path", str(output), "--manifest_path", str(manifest_path),
        "--sft_trajectory_source", "eval", "--sft_eval_teacher", "deepseek41", "--require_grade",
        "--reasoning_loss_weight", str(weight)])
    process_data.main()
    rows = [json.loads(line) for line in output.read_text().splitlines()]
    assert len(rows) == 1
    assert json.loads(manifest_path.read_text())["reasoning_loss_weight"] == weight
    reasoning = [m for m in rows[0]["messages"] if m["role"] == "assistant" and m["content"].startswith("<think>")]
    assert reasoning and all(m["loss"] is (weight > 0) for m in reasoning)
    assert all((m.get("loss_scale", 1) if m["loss"] else 0) == weight for m in reasoning)
    assert rows[0]["messages"][-1]["loss"] is True


@pytest.mark.parametrize("weight", [1, .5, 0])
def test_split_cli_propagates_weight_and_records_manifest(evaluated_task, tmp_path, monkeypatch, weight):
    folder = evaluated_task / "phase_0"
    _set_split_successes(folder, student_successes=0, teacher_successes=1)
    out = tmp_path / "output"
    monkeypatch.setattr(split, "ProcessPoolExecutor", InlineExecutor)
    monkeypatch.setattr("sys.argv", ["split", "--task-root", str(folder / "task.json"),
        "--output-dir", str(out), "--sft-policy", "all-distinct-teacher", "--sft-schema", "reasoning-action",
        "--reasoning-loss-weight", str(weight)])
    split.main()
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["policy"]["reasoning_loss_weight"] == weight
    assert manifest["row_counts"]["sft"] == 1
    row = json.loads((out / "sft/train.jsonl").read_text())
    split.validate_swift_row(row, sft_schema="reasoning-action", reasoning_loss_weight=weight)
