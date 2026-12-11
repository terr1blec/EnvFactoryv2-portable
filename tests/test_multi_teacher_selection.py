"""Opt-in teacher diversity never changes the training/rendering contract."""
import hashlib
import json
from copy import deepcopy

import pytest

from src.data import process_data
from test_export_rows import (  # Reuse the frozen, audited export fixtures.
    _save_split_evidence,
    evaluated_task,
    qualified_task,
    two_phase_task,
)


OPTIONS = {
    "trajectory_source": "eval_then_reference",
    "solver_order": ["deepseek41", "qwen9b"],
    "max_samples_per_task": 1,
    "require_grade": True,
    "all_distinct_teacher": "deepseek41",
    # Legacy diversity tests deliberately vary nonexistent kwargs to isolate hashing.
    "sft_schema": "legacy-action",
}


def _read(path):
    return json.loads(path.read_bytes())


def _write_attempt(folder, index, *, solver="deepseek41", arguments="{}", calls=None,
                   tokens=40, rejected=0, extra_steps=0, reasoning="Call the tool."):
    """Vary the small eval record, not the frozen environment/task setup."""
    root = folder / "phase_0/eval"
    attempt = _read(root / "attempts/deepseek41__001.json")
    attempt.update(solver=solver, sample_index=index, session_id=f"{solver}-session-{index}",
                   num_rejected_calls=rejected, usage={"completion_tokens": tokens})
    tool_step, final_step = deepcopy(attempt["steps"][0]), deepcopy(attempt["steps"][-1])
    tool_step["assistant_message"] = {"content": "", "reasoning_content": reasoning}
    tool_step["tool_calls"] = calls if calls is not None else [{"name": "counter_complete", "arguments": arguments}]
    tool_step["tool_results"] = [{"name": call["name"], "visible": '{"done": true}'}
                                 for call in tool_step["tool_calls"]]
    attempt["steps"] = [tool_step] + [
        {"assistant_message": {"content": "Consider the result."}, "tool_calls": [], "tool_results": []}
        for _ in range(extra_steps)
    ] + [final_step]
    stem = f"{solver}__{index:03d}.json"
    # Deliberately use noncanonical bytes so provenance cannot hash reserialized objects.
    (root / "attempts" / stem).write_text(json.dumps(attempt, indent=2) + "\n", encoding="utf-8")
    judgment = {"attempt_session_id": attempt["session_id"], "status": "complete",
                "verdict": {"success": True}, "grade_report": {"reward": 1.0}}
    (root / "judgments/grade" / stem).write_text(json.dumps(judgment, indent=4) + "\n", encoding="utf-8")
    return attempt


def _set_passing(folder, indices, solver="deepseek41"):
    root = folder / "phase_0/eval"
    path = root / "solvers" / f"{solver}.json"
    info = _read(path)
    info["clean_passing_samples"] = indices
    info["samples"] = [
        {"sample_index": index, "session_id": _read(root / "attempts" / f"{solver}__{index:03d}.json")["session_id"]}
        for index in indices
    ]
    path.write_text(json.dumps(info), encoding="utf-8")
    return info


def _rows(folder, options=None, log=None):
    sample = process_data.load_query_sample(folder)
    manager = process_data._sample_tool_manager(sample, frozen=True)
    try:
        return process_data.convert_to_swift_format(sample, manager, sft_options=OPTIONS if options is None else options, log=log)
    finally:
        manager.shutdown()


def _trajectory(*calls):
    return [{"role": "assistant", "content": "", "tools": list(calls)}]


def _call(arguments, name="counter_complete"):
    return {"name": name, "arguments": arguments}


def test_tool_fingerprint_ignores_nontool_content_keys_whitespace_ids_and_batches():
    calls = [_call('{"z": [1, 2], "a": {"y": true, "x": "雪"}}'), _call("{}", "finish")]
    original = [{"role": "user", "content": "Do it"}, *_trajectory(*calls),
                {"role": "tool", "tools": [{"name": "irrelevant", "result": "old"}]},
                {"role": "assistant", "content": "First final", "reasoning_content": "First CoT"}]
    changed = [
        {"role": "assistant", "content": "Different", "reasoning_content": "Second CoT", "tools": [
            {**_call({"a": {"x": "雪", "y": True}, "z": [1, 2]}), "tool_call_id": "new-id"}]},
        {"role": "tool", "content": "Changed result"},
        {"role": "assistant", "content": "Another final", "tools": [calls[1]]},
    ]
    saved = deepcopy(original)
    canonical = [{"name": call["name"], "arguments": json.loads(call["arguments"])} for call in calls]
    expected = hashlib.sha256(json.dumps(canonical, ensure_ascii=False, sort_keys=True,
                                         separators=(",", ":")).encode("utf-8")).hexdigest()
    assert process_data.tool_call_trajectory_sha256(original) == expected
    assert process_data.tool_call_trajectory_sha256(changed) == expected
    assert original == saved


@pytest.mark.parametrize("calls", [
    [_call('{"items": [2, 1]}'), _call("{}", "finish")],
    [_call('{"items": [1, 3]}'), _call("{}", "finish")],
    [_call("{}", "finish"), _call('{"items": [1, 2]}')],
    [_call('{"items": [1, 2]}', "another_tool"), _call("{}", "finish")],
])
def test_tool_fingerprint_retains_call_order_list_order_values_and_names(calls):
    original = _trajectory(_call('{"items": [1, 2]}'), _call("{}", "finish"))
    assert process_data.tool_call_trajectory_sha256(original) != process_data.tool_call_trajectory_sha256(_trajectory(*calls))


@pytest.mark.parametrize("arguments", [
    None, [], "[]", "null", '"text"', "bad JSON", '{"x": NaN}', '{"x": Infinity}',
    '{"x": -Infinity}', '{"x": 1e999}', {"nested": [float("nan")]}, {"x": float("inf")},
    {1: "lossy key"}, {"tuple": (1, 2)}, '{"x": 1, "x": 2}',
])
def test_tool_fingerprint_rejects_nonobjects_invalid_and_nonfinite_arguments(arguments):
    with pytest.raises(ValueError):
        process_data.tool_call_trajectory_sha256(_trajectory(_call(arguments)))


def test_all_distinct_teacher_collapses_cot_and_key_order_but_keeps_argument_values(evaluated_task):
    _write_attempt(evaluated_task, 2, arguments=' { "b": [1,2], "a": 1 } ', tokens=30, reasoning="Best CoT")
    _write_attempt(evaluated_task, 3, arguments={"a": 1, "b": [1, 2]}, tokens=50, reasoning="Other CoT")
    _write_attempt(evaluated_task, 4, arguments={"a": 2, "b": [1, 2]}, tokens=60)
    _write_attempt(evaluated_task, 5, arguments={"b": [2, 1], "a": 1}, tokens=70)
    _set_passing(evaluated_task, [5, 3, 1, 4, 2])
    rows = _rows(evaluated_task)
    assert [row["metadata"]["sample_index"] for row in rows] == [2, 1, 4, 5]
    assert all(row["metadata"]["solver"] == "deepseek41" for row in rows)
    assert len({row["metadata"]["sft_selection"]["tool_call_sha256"] for row in rows}) == 4
    assert rows[0]["metadata"]["sft_selection"]["duplicate_sample_indices"] == [2, 3]
    assert any("Best CoT" in message["content"] for message in rows[0]["messages"])
    assert not any("Other CoT" in message["content"] for row in rows for message in row["messages"])


def test_call_order_distinguishes_teacher_trajectories(evaluated_task):
    calls = [_call('{"value": 1}'), _call('{"value": 2}')]
    _write_attempt(evaluated_task, 2, calls=calls)
    _write_attempt(evaluated_task, 3, calls=list(reversed(calls)))
    _set_passing(evaluated_task, [2, 3])
    assert len(_rows(evaluated_task)) == 2


def test_best_duplicate_representative_uses_existing_full_rank(evaluated_task):
    _write_attempt(evaluated_task, 2, tokens=1, rejected=1)
    _write_attempt(evaluated_task, 3, tokens=1, extra_steps=1)
    _write_attempt(evaluated_task, 4, tokens=5, reasoning="Rank winner")
    _write_attempt(evaluated_task, 5, tokens=5, reasoning="Index tie loser")
    _set_passing(evaluated_task, [5, 3, 2, 4, 1])
    rows = _rows(evaluated_task)
    assert len(rows) == 1
    assert rows[0]["metadata"]["sample_index"] == 4
    assert rows[0]["metadata"]["sft_selection"]["duplicate_sample_indices"] == [1, 2, 3, 4, 5]
    assert any("Rank winner" in message["content"] for message in rows[0]["messages"])


@pytest.mark.parametrize("teacher_candidates", ["none", "invalid_structure", "nonfinite"])
def test_no_valid_teacher_falls_back_to_one_qwen_with_verified_provenance(evaluated_task, teacher_candidates):
    _write_attempt(evaluated_task, 2, solver="qwen9b", arguments='{"value": 2}')
    _write_attempt(evaluated_task, 3, solver="qwen9b", arguments='{"value": 3}')
    _set_passing(evaluated_task, [2, 3], "qwen9b")
    if teacher_candidates == "none":
        _set_passing(evaluated_task, [])
    else:
        path = evaluated_task / "phase_0/eval/attempts/deepseek41__001.json"
        attempt = _read(path)
        if teacher_candidates == "invalid_structure":
            attempt["steps"][0]["tool_results"] = []
        else:
            attempt["steps"][0]["tool_calls"][0]["arguments"] = '{"value": NaN}'
        path.write_text(json.dumps(attempt))
    rows = _rows(evaluated_task, {**OPTIONS, "max_samples_per_task": 5})
    assert len(rows) == 1
    assert rows[0]["metadata"]["solver"] == "qwen9b"
    selection = rows[0]["metadata"]["sft_selection"]
    assert selection["source"] == "eval" and selection["selected_trajectory_reward"] == 1.0
    assert selection["selected_session_id"] == "qwen9b-session-2"
    assert selection["duplicate_sample_indices"] == [2]


def test_reference_fallback_is_one_and_never_fabricates_eval_evidence(evaluated_task):
    _set_passing(evaluated_task, [])
    rows = _rows(evaluated_task)
    assert len(rows) == 1
    assert rows[0]["metadata"]["trajectory_source"] == "reference"
    task = process_data.load_query_sample(evaluated_task)["scenarios"][0]["turns"][0]["best_task"]
    assert rows[0]["metadata"]["sft_selection"] == {
        "policy": "all_distinct_teacher", "source": "reference", "selected_trajectory_reward": None,
        "tool_call_sha256": process_data.tool_call_trajectory_sha256(task["reference"]["trajectory"]),
    }


@pytest.mark.parametrize("mutation", ["partial_reward", "session", "cached_session", "task_issue", "error"])
def test_cached_passing_indices_do_not_bypass_full_reward_and_session_gate(evaluated_task, mutation):
    path = evaluated_task / "phase_0/eval/judgments/grade/deepseek41__001.json"
    judgment = _read(path)
    if mutation == "partial_reward":
        judgment["grade_report"]["reward"] = 0.999
    elif mutation == "session":
        judgment["attempt_session_id"] = "stale-session"
    elif mutation == "cached_session":
        info_path = evaluated_task / "phase_0/eval/solvers/deepseek41.json"
        info = _read(info_path)
        info["samples"][0]["session_id"] = "cached-stale-session"
        info_path.write_text(json.dumps(info))
    elif mutation == "task_issue":
        judgment["verdict"]["task_issues"] = ["invalid task"]
    else:
        judgment["grade_report"]["error"] = "evaluation failed"
    path.write_text(json.dumps(judgment))
    with pytest.raises(ValueError, match="Unverified SFT attempt"):
        _rows(evaluated_task)


def test_opt_in_provenance_hashes_original_bytes_without_modifying_loss_or_render(evaluated_task):
    _write_attempt(evaluated_task, 2, tokens=1)
    info = _set_passing(evaluated_task, [2])
    root = evaluated_task / "phase_0/eval"
    before = {path: path.read_bytes() for path in root.rglob("*.json")}
    default_options = {key: value for key, value in OPTIONS.items() if key != "all_distinct_teacher"}
    legacy = _rows(evaluated_task, default_options)
    opted = _rows(evaluated_task)
    selection = opted[0]["metadata"].pop("sft_selection")
    assert json.dumps(opted, ensure_ascii=False) == json.dumps(legacy, ensure_ascii=False)
    assert "sft_selection" not in legacy[0]["metadata"]
    attempt_path, judgment_path = root / "attempts/deepseek41__002.json", root / "judgments/grade/deepseek41__002.json"
    assert selection == {
        "policy": "all_distinct_teacher", "source": "eval", "selected_trajectory_reward": 1.0,
        "selected_session_id": "deepseek41-session-2", "duplicate_sample_indices": [2],
        "tool_call_sha256": process_data.tool_call_trajectory_sha256(_trajectory(_call("{}"))),
        "attempt_sha256": hashlib.sha256(before[attempt_path]).hexdigest(),
        "judgment_sha256": hashlib.sha256(before[judgment_path]).hexdigest(),
    }
    assert selection["attempt_sha256"] != hashlib.sha256(json.dumps(_read(attempt_path)).encode()).hexdigest()
    assert process_data._load_sft_attempt(evaluated_task / "phase_0", "deepseek41", 2, info) == _read(attempt_path)
    assert all(path.read_bytes() == contents for path, contents in before.items())


def test_default_selection_still_limits_without_deduplication(evaluated_task):
    _write_attempt(evaluated_task, 2, tokens=1)
    _set_passing(evaluated_task, [1, 2])
    default_options = {key: value for key, value in OPTIONS.items() if key != "all_distinct_teacher"}
    assert len(_rows(evaluated_task, default_options)) == 1
    rows = _rows(evaluated_task, {**default_options, "max_samples_per_task": 2})
    assert [row["metadata"]["sample_index"] for row in rows] == [2, 1]
    assert all("sft_selection" not in row["metadata"] for row in rows)
    assert len(_rows(evaluated_task)) == 1


def test_opt_in_reference_preserves_historical_loss_masks_and_messages(two_phase_task):
    folder = two_phase_task / "phase_1"
    _save_split_evidence(folder, student_reward=0.1, teacher_reward=0.9)
    legacy = _rows(folder, {key: value for key, value in OPTIONS.items() if key != "all_distinct_teacher"})
    opted = _rows(folder)
    assert opted[0]["messages"] == legacy[0]["messages"]
    assert opted[0]["tools"] == legacy[0]["tools"]
    messages = opted[0]["messages"]
    queries = [i for i, message in enumerate(messages) if message["role"] == "user"]
    assert len(queries) == 2
    assert all(message["loss"] is False for message in messages[:queries[-1]]
               if message["role"] in {"assistant", "tool_call"})
    assert all(message["loss"] is True for message in messages[queries[-1]:]
               if message["role"] in {"assistant", "tool_call"})
    assert opted[0]["metadata"]["sft_selection"]["source"] == "reference"


STRICT_OPTIONS = {key: value for key, value in OPTIONS.items() if key != "sft_schema"}


def _clear_reasoning(folder, index=1, solver="deepseek41"):
    path = folder / "phase_0/eval/attempts" / f"{solver}__{index:03d}.json"
    attempt = _read(path)
    for step in attempt["steps"]:
        step["assistant_message"].pop("reasoning_content", None)
    path.write_text(json.dumps(attempt))


def test_strict_missing_reasoning_filters_before_teacher_fallback_and_dedup(evaluated_task):
    _clear_reasoning(evaluated_task)
    _write_attempt(evaluated_task, 2, tokens=50, reasoning="Real current reasoning")
    _set_passing(evaluated_task, [1, 2])
    log = process_data.ExportLog()
    rows = _rows(evaluated_task, STRICT_OPTIONS, log)
    assert [row["metadata"]["sample_index"] for row in rows] == [2]
    assert rows[0]["metadata"]["sft_selection"]["duplicate_sample_indices"] == [2]
    assert log.excluded[0]["reason"] == "sft_candidate_excluded:deepseek41__001:missing_current_reasoning"


def test_strict_missing_eval_and_reference_reasoning_excludes_without_fabrication(evaluated_task):
    _clear_reasoning(evaluated_task)
    log = process_data.ExportLog()
    assert _rows(evaluated_task, STRICT_OPTIONS, log) == []
    reasons = [entry["reason"] for entry in log.excluded]
    assert "sft_candidate_excluded:deepseek41__001:missing_current_reasoning" in reasons
    assert "sft_candidate_excluded:reference:missing_current_reasoning" in reasons


@pytest.mark.parametrize("inline", [False, True])
def test_strict_reference_requires_real_current_reasoning_and_preserves_input(qualified_task, inline):
    sample = process_data.load_query_sample(qualified_task)
    reference = sample["scenarios"][0]["turns"][0]["best_task"]["reference"]
    if inline:
        reference["trajectory"][1]["content"] = "<think>Saved reference reasoning</think>"
    else:
        reference["trajectory"][1]["reasoning_content"] = "Saved reference reasoning"
    before = deepcopy(sample)
    manager = process_data._sample_tool_manager(sample, frozen=True)
    try:
        rows = process_data.convert_to_swift_format(sample, manager, sft_options={"sft_schema": "reasoning-action"})
    finally:
        manager.shutdown()
    assert len(rows) == 1 and sample == before
    assert any("Saved reference reasoning" in message["content"] and message["loss"] is True
               for message in rows[0]["messages"] if message["role"] == "assistant")


@pytest.mark.parametrize("reasoning", ["", "  ", None])
def test_strict_empty_reasoning_is_not_a_label(evaluated_task, reasoning):
    _clear_reasoning(evaluated_task)
    path = evaluated_task / "phase_0/eval/attempts/deepseek41__001.json"
    attempt = _read(path)
    attempt["steps"][0]["assistant_message"].update(content="<think> </think>", reasoning_content=reasoning)
    path.write_text(json.dumps(attempt))
    assert _rows(evaluated_task, STRICT_OPTIONS) == []


@pytest.mark.parametrize("location,encoded", [("raw", False), ("raw", True), ("visible", False), ("visible", True)])
def test_strict_invalid_argument_masks_batch_and_keeps_recovery(evaluated_task, location, encoded):
    path = evaluated_task / "phase_0/eval/attempts/deepseek41__001.json"
    attempt = _read(path)
    recovery = deepcopy(attempt["steps"][0])
    # A changed observation distinguishes the recovery from an exact duplicate.
    for key in ("raw", "visible"):
        recovery["tool_results"][0][key] = '{"done": true, "recovered": true}'
    batch = attempt["steps"][0]
    batch["tool_calls"] = [_call('{"page_size": 50}'), _call("{}")]
    rejected = {"success": False, "error": {"code": "INVALID_ARGUMENT", "message": "unexpected keyword"}}
    batch["tool_results"] = [{"name": "counter_complete", "raw": "truncated", "visible": "truncated",
                              location: json.dumps(rejected) if encoded else rejected},
                             {"name": "counter_complete", "raw": '{"done": true}', "visible": '{"done": true}'}]
    attempt["steps"].insert(1, recovery)
    attempt["num_rejected_calls"] = 1
    path.write_text(json.dumps(attempt))
    rows = _rows(evaluated_task, STRICT_OPTIONS)
    assert len(rows) == 1
    actions = [message for message in rows[0]["messages"] if message["role"] == "tool_call"]
    assert [message["loss"] for message in actions] == [False, False, True]
    assert json.loads(actions[0]["content"])["arguments"] == {"page_size": 50}
    reasoning = [m for m in rows[0]["messages"] if m["role"] == "assistant" and m["content"].startswith("<think>")]
    assert [m["loss"] for m in reasoning] == [False, True, True]
    audit = rows[0]["metadata"]["sft_validation"]
    assert audit["supervised_tool_calls"] == 1
    assert audit["masked_tool_batches"][0]["reasons"] == ["failed_tool_call"]
    assert len(audit["masked_tool_calls"]) == 2
    assert audit["masked_tool_calls"][0]["call_index"] == 0
    assert audit["masked_tool_calls"][0]["reasons"] == ["failed_tool_call"]
    assert audit["context_warnings"][0]["reason"] == "unexpected_parameters:counter_complete:page_size"


@pytest.mark.parametrize("result", [
    {"success": False, "error": {"code": "INVALID_ARGUMENT"}},
    {"success": False, "error": {"code": "MALFORMED_CALL"}},
    "Error calling counter_complete: Counter.complete() got an unexpected keyword argument 'page_size'",
])
def test_strict_all_masked_actions_exclude_candidate(evaluated_task, result):
    path = evaluated_task / "phase_0/eval/attempts/deepseek41__001.json"
    attempt = _read(path)
    attempt["steps"][0]["tool_results"][0]["raw"] = result
    path.write_text(json.dumps(attempt))
    log = process_data.ExportLog()
    assert _rows(evaluated_task, STRICT_OPTIONS, log) == []
    assert any("no_valid_current_supervised_action" in entry["reason"] for entry in log.excluded)
    assert log.masked[0]["disposition"] == "candidate_excluded"
    assert log.masked[0]["candidate"] == "deepseek41__001"


@pytest.mark.parametrize("code", ["NOT_FOUND", "CONFLICT", "INSUFFICIENT_FUNDS", "PERMISSION_DENIED"])
def test_explicit_error_envelopes_are_masked_but_recovery_is_supervised(evaluated_task, code):
    path = evaluated_task / "phase_0/eval/attempts/deepseek41__001.json"
    attempt = _read(path)
    recovery = deepcopy(attempt["steps"][0])
    for key in ("raw", "visible"):
        attempt["steps"][0]["tool_results"][0][key] = {"success": False, "error": {"code": code}}
    attempt["steps"].insert(1, recovery)
    path.write_text(json.dumps(attempt))
    rows = _rows(evaluated_task, STRICT_OPTIONS)
    assert len(rows) == 1
    actions = [message for message in rows[0]["messages"] if message["role"] == "tool_call"]
    assert [message["loss"] for message in actions] == [False, True]
    assert rows[0]["metadata"]["sft_validation"]["masked_tool_batches"][0]["reasons"] == ["failed_tool_call"]


@pytest.mark.parametrize("result", [
    {"success": True, "rejected": True}, {"rejected": True},
    {"success": True, "code": "INVALID_ARGUMENT", "type": "UNKNOWN_TOOL"},
])
def test_domain_rejected_code_type_are_not_call_boundary_markers(evaluated_task, result):
    path = evaluated_task / "phase_0/eval/attempts/deepseek41__001.json"
    attempt = _read(path)
    for key in ("raw", "visible"):
        attempt["steps"][0]["tool_results"][0][key] = result
    path.write_text(json.dumps(attempt))
    rows = _rows(evaluated_task, STRICT_OPTIONS)
    assert len(rows) == 1
    assert all(message["loss"] is True for message in rows[0]["messages"] if message["role"] == "tool_call")


def test_eval_response_record_rejected_is_still_masked(evaluated_task):
    path = evaluated_task / "phase_0/eval/attempts/deepseek41__001.json"
    attempt = _read(path)
    attempt["steps"][0]["tool_results"][0]["rejected"] = True
    path.write_text(json.dumps(attempt))
    log = process_data.ExportLog()
    assert _rows(evaluated_task, STRICT_OPTIONS, log) == []
    assert log.masked[0]["mask_scope"] == "batch"
    assert log.masked[0]["reasons"] == ["failed_tool_call"]


def test_strict_schema_exclusion_falls_back_to_valid_same_teacher(evaluated_task):
    _write_attempt(evaluated_task, 1, arguments='{"unexpected": 1}', tokens=1)
    _write_attempt(evaluated_task, 2, tokens=50)
    _set_passing(evaluated_task, [1, 2])
    log = process_data.ExportLog()
    rows = _rows(evaluated_task, STRICT_OPTIONS, log)
    assert [row["metadata"]["sample_index"] for row in rows] == [2]
    assert any("invalid_current_tool_call:unexpected_parameters" in item["reason"] for item in log.excluded)


@pytest.mark.parametrize("loss_owner", ["message", "step"])
@pytest.mark.parametrize("distinct", [False, True], ids=["single", "distinct"])
@pytest.mark.parametrize("options", [OPTIONS, STRICT_OPTIONS], ids=["legacy", "reasoning-action"])
def test_masked_final_is_excluded_before_same_teacher_ranking(evaluated_task, loss_owner, distinct, options):
    options = dict(options)
    if not distinct:
        options.pop("all_distinct_teacher")
    _write_attempt(evaluated_task, 1, tokens=1)
    _write_attempt(evaluated_task, 2, tokens=50)
    _set_passing(evaluated_task, [1, 2])
    path = evaluated_task / "phase_0/eval/attempts/deepseek41__001.json"
    raw = _read(path)
    final = raw["steps"][-1]
    (final["assistant_message"] if loss_owner == "message" else final)["loss"] = False
    path.write_text(json.dumps(raw))
    before = path.read_bytes()
    log = process_data.ExportLog()
    rows = _rows(evaluated_task, options, log)
    assert [row["metadata"]["sample_index"] for row in rows] == [2]
    if distinct:
        assert rows[0]["metadata"]["sft_selection"]["duplicate_sample_indices"] == [2]
    assert rows[0]["messages"][-1]["loss"] is True
    assert any("deepseek41__001:missing_current_supervised_final_reply" in item["reason"]
               for item in log.excluded)
    assert path.read_bytes() == before, "Excluded final loss must not be restored in the source"


@pytest.mark.parametrize("options", [OPTIONS, STRICT_OPTIONS], ids=["legacy", "reasoning-action"])
def test_all_masked_finals_produce_no_rows_without_overriding_masks(evaluated_task, options):
    path = evaluated_task / "phase_0/eval/attempts/deepseek41__001.json"
    raw = _read(path)
    raw["steps"][-1]["assistant_message"]["loss"] = False
    path.write_text(json.dumps(raw))
    log = process_data.ExportLog()
    assert _rows(evaluated_task, {**options, "trajectory_source": "eval"}, log) == []
    assert any("missing_current_supervised_final_reply" in item["reason"] for item in log.excluded)


@pytest.mark.parametrize("arguments,problem", [
    ({"mode": "invalid"}, "enum"), ({"mode": 7}, "type"), ({}, "required"),
    ({"mode": "ok", "options": {"count": "wrong"}}, "type"),
])
def test_strict_schema_validates_required_enum_and_nested_types(arguments, problem):
    tools = [{"function": {"name": "do", "parameters": {
        "type": "object", "properties": {"mode": {"type": "string", "enum": ["ok"]},
        "options": {"type": "object", "additionalProperties": {"type": "integer"}}}, "required": ["mode"]}}}]
    issue = process_data._sft_call_schema_issue({"name": "do", "arguments": arguments}, tools)
    assert issue and issue.endswith(":" + problem)


def test_strict_historical_invalid_calls_warn_without_mutating_or_dropping(two_phase_task):
    sample = process_data.load_query_sample(two_phase_task / "phase_1")
    previous, current = sample["scenarios"][0]["turns"]
    old = previous["best_task"]["reference"]["trajectory"][1]
    old["tools"][0]["arguments"] = '{"historical_extra": "kept"}'
    old["reasoning_content"] = "Historical reasoning is not a current label"
    current["best_task"]["reference"]["trajectory"][1]["reasoning_content"] = "Actual current reasoning"
    before = deepcopy(sample)
    manager = process_data._sample_tool_manager(sample, frozen=True)
    try:
        rows = process_data.convert_to_swift_format(sample, manager, sft_options={"sft_schema": "reasoning-action"})
        current["best_task"]["reference"]["trajectory"][1].pop("reasoning_content")
        log = process_data.ExportLog()
        missing = process_data.convert_to_swift_format(sample, manager, sft_options={"sft_schema": "reasoning-action"}, log=log)
    finally:
        manager.shutdown()
    assert len(rows) == 1 and missing == []
    current["best_task"]["reference"]["trajectory"][1]["reasoning_content"] = "Actual current reasoning"
    assert sample == before
    actions = [message for message in rows[0]["messages"] if message["role"] == "tool_call"]
    assert [message["loss"] for message in actions] == [False, True]
    assert json.loads(actions[0]["content"])["arguments"] == {"historical_extra": "kept"}
    assert "historical_extra" in rows[0]["metadata"]["sft_validation"]["context_warnings"][0]["reason"]
    assert "missing_current_reasoning" in log.excluded[-1]["reason"]


def test_strict_distinct_action_dedup_keeps_existing_rank_and_teacher_semantics(evaluated_task):
    _write_attempt(evaluated_task, 2, tokens=10, reasoning="Best valid duplicate")
    _write_attempt(evaluated_task, 3, calls=[_call("{}"), _call("{}")], tokens=20)
    _set_passing(evaluated_task, [3, 1, 2])
    rows = _rows(evaluated_task, STRICT_OPTIONS)
    # Candidate 3 has an adjacent duplicate, so its entire action batch is masked.
    assert [row["metadata"]["sample_index"] for row in rows] == [2]
    assert rows[0]["metadata"]["sft_selection"]["duplicate_sample_indices"] == [1, 2]
    assert all(row["metadata"]["solver"] == "deepseek41" for row in rows)


def test_strict_masked_reasoning_is_filtered_before_same_sequence_ranking(evaluated_task):
    for index, tokens in [(2, 1), (3, 50)]:
        _write_attempt(evaluated_task, index, tokens=tokens)
        path = evaluated_task / f"phase_0/eval/attempts/deepseek41__{index:03d}.json"
        attempt = _read(path)
        first = attempt["steps"][0]
        recovery = deepcopy(first)
        first["tool_results"][0]["visible"] = '{"error": "failed"}'
        recovery["tool_results"][0]["visible"] = '{"done": true, "recovered": true}'
        if index == 2:
            recovery["assistant_message"].pop("reasoning_content")
        attempt["steps"] = [first, recovery, attempt["steps"][-1]]
        attempt["steps"][-1]["assistant_message"].pop("reasoning_content", None)
        path.write_text(json.dumps(attempt))
    _set_passing(evaluated_task, [2, 3])
    log = process_data.ExportLog()
    rows = _rows(evaluated_task, STRICT_OPTIONS, log)
    assert [row["metadata"]["sample_index"] for row in rows] == [3]
    assert rows[0]["metadata"]["sft_selection"]["duplicate_sample_indices"] == [3]
    assert any("no_valid_current_supervised_reasoning" in item["reason"] for item in log.excluded)


def test_strict_masked_batch_cannot_displace_valid_same_sequence(evaluated_task):
    calls = [_call("{}"), _call("{}")]
    _write_attempt(evaluated_task, 2, calls=calls, tokens=1)
    _write_attempt(evaluated_task, 3, calls=calls, tokens=50)
    root = evaluated_task / "phase_0/eval/attempts"
    masked = _read(root / "deepseek41__002.json")
    masked["steps"][0]["tool_results"][0]["visible"] = '{"success": false, "error": "failed"}'
    (root / "deepseek41__002.json").write_text(json.dumps(masked))
    valid = _read(root / "deepseek41__003.json")
    valid["steps"][0]["tool_results"][1]["visible"] = '{"done": true, "second": true}'
    (root / "deepseek41__003.json").write_text(json.dumps(valid))
    _set_passing(evaluated_task, [2, 3])
    rows = _rows(evaluated_task, STRICT_OPTIONS)
    assert [row["metadata"]["sample_index"] for row in rows] == [3]
    assert rows[0]["metadata"]["sft_selection"]["duplicate_sample_indices"] == [3]
    assert rows[0]["metadata"]["sft_validation"]["supervised_tool_calls"] == 2
