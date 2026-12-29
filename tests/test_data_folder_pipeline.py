import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.data import process_data as data
from src.data.sft_messages import ensure_current_thinking
from src.data.validate_data import validate_package


@pytest.mark.parametrize("student", range(9))
@pytest.mark.parametrize("teacher", range(9))
def test_all_success_count_routes(student, teacher):
    expected = "sft" if student >= 6 or student == 0 and teacher > 0 else "rl"
    assert data.success_count_split(student, teacher) == expected


@pytest.mark.parametrize("counts", [(True, 1), (-1, 1), (9, 1), (1, .5)])
def test_invalid_success_counts_fail(counts):
    with pytest.raises(ValueError):
        data.success_count_split(*counts)


def evaluation():
    samples = [{"sample_index": i, "status": "complete", "session_id": f"s{i}",
                "success": i == 0, "grade_reward": float(i == 0), "clean_for_sft": i == 0}
               for i in range(8)]
    return {"n_samples": 8, "successes": 1, "success_rate": 1 / 8, "complete": True,
            "complete_attempts": 8, "valid_judgments": 8, "samples": samples,
            "clean_passing_samples": [0], "judge_id": "grade", "mean_grade_reward": 1 / 8}


@pytest.mark.parametrize("damage", ["session", "success", "fingerprint", "protocol", "reward", "missing",
                                  "attempt_shape", "verdict_shape", None])
def test_raw_evaluations_are_bound_to_summary(tmp_path, monkeypatch, damage):
    info = evaluation()
    monkeypatch.setattr(data, "_load_solver_eval", lambda *args: info)
    for i in range(8):
        stem = f"student__{i:03d}.json"
        attempt = {"session_id": f"s{i}", "solver": "student", "sample_index": i,
                   "status": "complete", "task_fingerprints": {"prompt": "current"}}
        judgment = {"attempt_session_id": f"s{i}", "solver": "student", "sample_index": i,
                    "status": "complete", "verdict": {"success": i == 0, "task_issues": []},
                    "grade_report": {"reward": float(i == 0), "error": ""}}
        if i == 0:
            if damage == "session":
                judgment["attempt_session_id"] = "another"
            elif damage == "success":
                judgment["verdict"]["success"] = False
            elif damage == "fingerprint":
                attempt["task_fingerprints"]["prompt"] = "stale"
            elif damage == "protocol":
                attempt["tool_protocol"] = "hierarchical"
            elif damage == "reward":
                judgment["grade_report"]["reward"] = .5
            elif damage == "attempt_shape":
                attempt = ["not an object"]
            elif damage == "verdict_shape":
                judgment["verdict"] = ["not an object"]
        for directory, value in [("attempts", attempt), ("judgments/grade", judgment)]:
            path = tmp_path / "eval" / directory / stem
            path.parent.mkdir(parents=True, exist_ok=True)
            if not (damage == "missing" and i == 7 and directory == "attempts"):
                path.write_text(json.dumps(value))
    if damage is None:
        assert data._checked_solver_evaluation(tmp_path / "eval", "student", {"prompt": "current"}) is info
    else:
        with pytest.raises((ValueError, FileNotFoundError)):
            data._checked_solver_evaluation(tmp_path / "eval", "student", {"prompt": "current"})


@pytest.mark.parametrize("protocol", ["direct", "hierarchical", "mixed"])
def test_external_eval_root_is_exclusive_and_allows_direct_evidence(tmp_path, monkeypatch, protocol):
    folder = tmp_path / "local" / "phase_0"
    (folder / "eval_hierarchical").mkdir(parents=True)
    root = tmp_path / "external"
    phase = root / "tasks/life/phase_0"
    direct = phase / "eval"
    (direct / "solvers").mkdir(parents=True)
    sample = {"id": "life"}
    monkeypatch.setattr(data, "_current_fingerprints", lambda *args: {"prompt": "current"})
    monkeypatch.setattr(data, "_hierarchical_fingerprints", lambda *args: {"tool_protocol": "hierarchical"})
    directory, fps = data._evaluation_inputs(folder, sample, protocol, None, root)
    assert directory == direct and fps == {"prompt": "current"}
    info = {**evaluation(), **fps, "solver": "student", "judge_mode": "grade"}
    (direct / "solvers/student.json").write_text(json.dumps(info))
    for i in range(8):
        common = {"status": "complete", "solver": "student", "sample_index": i}
        attempt = {**common, "session_id": f"s{i}", "task_fingerprints": fps}
        judgment = {**common, "attempt_session_id": f"s{i}", "verdict": {"success": i == 0},
                    "grade_report": {"reward": float(i == 0)}}
        for subdir, value in [("attempts", attempt), ("judgments/grade", judgment)]:
            path = direct / subdir / f"student__{i:03d}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(value))
    assert data._checked_solver_evaluation(directory, "student", fps) == info
    assert data._load_sft_attempt(directory, "student", 0, info)["session_id"] == "s0"
    native = phase / "eval_hierarchical"
    native.mkdir()
    directory, _ = data._evaluation_inputs(folder, sample, protocol, None, root)
    assert directory == (native if protocol in ("hierarchical", "mixed") else direct)
    with pytest.raises(ValueError):
        data._evaluation_inputs(folder, {"id": "../escape"}, protocol, None, root)


@pytest.mark.parametrize("eval_protocol,expected_teacher", [
    ("direct", "deepseek41"),
    ("hierarchical", "deepseek41_1214"),
])
def test_mixed_protocol_selects_teacher_and_export_protocol_per_phase(tmp_path, monkeypatch, eval_protocol, expected_teacher):
    from src.tools.discovery import PROTOCOL

    monkeypatch.setattr(data, "load_query_sample", lambda path: {"id": "life"})
    grade = {"input_sha256": "input", "decision": {"status": "passed", "eval_grade_safe": True,
                                                 "sft_reference_safe": True}}
    monkeypatch.setattr(data, "_load_fresh_phase_grade", lambda *args, **kwargs: grade)
    fps = {"tool_protocol": PROTOCOL} if eval_protocol == PROTOCOL else {}
    monkeypatch.setattr(data, "_evaluation_inputs", lambda *args: (tmp_path / "eval", fps))
    seen_teachers = []
    def checked(directory, solver, fingerprints):
        if solver in ("deepseek41", "deepseek41_1214"):
            seen_teachers.append(solver)
        return {"successes": 6, "mean_grade_reward": 1.0, "model": f"model-{solver}"}
    monkeypatch.setattr(data, "_checked_solver_evaluation", checked)
    monkeypatch.setattr(data, "_sample_tool_manager", lambda *args, **kwargs: SimpleNamespace(shutdown=lambda: None))
    captured = {}
    def fake_convert(sample, manager, *, log, sft_options):
        captured.update(sft_options)
        meta = {"solver": expected_teacher, "sft_selection": {"tool_call_sha256": "abc"}}
        if sft_options["tool_protocol"] == PROTOCOL:
            meta["tool_protocol"] = PROTOCOL
        return [{"messages": [], "tools": "[]", "metadata": meta}]
    monkeypatch.setattr(data, "convert_to_swift_format", fake_convert)
    monkeypatch.setattr(data, "validate_swift_row", lambda *args, **kwargs: None)

    record, rows = data.process_task_phase(
        tmp_path / "phase_0", ["qwen9b_base"], "deepseek41",
        tool_protocol="mixed", hierarchical_teacher_solver="deepseek41_1214",
    )
    assert seen_teachers == [expected_teacher]
    assert captured["tool_protocol"] == eval_protocol
    assert captured["all_distinct_teacher"] == expected_teacher
    assert record["tool_protocol"] == eval_protocol
    assert record["eval_tool_protocol"] == eval_protocol
    assert record["teacher_solver_actual"] == expected_teacher
    assert rows[0]["metadata"]["solver_model_actual"] == f"model-{expected_teacher}"
    assert rows[0]["metadata"]["example_id"].endswith(":hierarchical") is (eval_protocol == PROTOCOL)


@pytest.mark.parametrize("student_count,teacher_count,expected", [(0, 0, "rl"), (0, 1, "sft"), (6, 0, "sft"), (5, 8, "rl")])
def test_phase_routes_use_first_valid_student_alias(tmp_path, monkeypatch, student_count, teacher_count, expected):
    monkeypatch.setattr(data, "load_query_sample", lambda path: {"id": "lifecycle"})
    grade = {"input_sha256": "input", "decision": {"status": "passed", "eval_grade_safe": True,
                                                 "sft_reference_safe": False}}
    monkeypatch.setattr(data, "_load_fresh_phase_grade", lambda *args, **kwargs: grade)
    monkeypatch.setattr(data, "_current_fingerprints", lambda *args: {})
    def checked(folder, solver, fingerprints):
        if solver == "qwen9b":
            raise ValueError("stale primary")
        return {"successes": teacher_count if solver == "deepseek41" else student_count,
                "mean_grade_reward": 0, "model": solver}
    monkeypatch.setattr(data, "_checked_solver_evaluation", checked)
    monkeypatch.setattr(data, "convert_to_slime_format", lambda *args, **kwargs: [])
    record, rows = data.process_task_phase(tmp_path, ["qwen9b", "qwen9b_base"], "deepseek41")
    assert record["split"] == expected
    assert record["student_solver_actual"] == "qwen9b_base"
    assert record["student_alias_rejections"] == {"qwen9b": "stale primary"}
    assert rows == []


def sft_row():
    messages, _ = ensure_current_thinking([
        {"role": "system", "content": "System"},
        {"role": "user", "content": "Request"},
        {"role": "assistant", "content": "<think>Plan</think>", "loss": True},
        {"role": "tool_call", "content": '{"name":"lookup","arguments":{}}', "loss": True},
        {"role": "tool_response", "content": '{"ok":true}'},
        {"role": "assistant", "content": "Done", "loss": True},
    ], 1)
    return {"messages": messages,
            "tools": json.dumps([{"type": "function", "function": {"name": "lookup", "parameters": {"type": "object"}}}]),
            "metadata": {"lifecycle_id": "life", "phase": "phase_0", "example_id": "example", "solver_actual": "teacher",
                        "sft_validation": {"current_message_start": 1, "masked_tool_calls": [], "masked_text_messages": []},
                        "sft_selection": {"policy": "clean_first_distinct_teacher", "selection_policy": "clean-first",
                                          "selection_tier": "clean", "masked_tool_calls": 0, "masked_text_messages": 0}}}


@pytest.fixture
def fake_export(monkeypatch, tmp_path):
    import src.grade.scanner
    phase = SimpleNamespace(folder=tmp_path / "source/phase_0", selected=True, phase="phase_0",
                            lifecycle_id="life", mirror_folders=[])
    monkeypatch.setattr(src.grade.scanner, "scan_task_phases", lambda *args, **kwargs: [phase])
    record = {"lifecycle_id": "life", "phase": "phase_0", "split": "sft", "row_count": 1,
              "student_successes": 6, "teacher_successes": 1, "student_samples": 8, "teacher_samples": 8,
              "path": str(phase.folder), "grade_safe": True}
    monkeypatch.setattr(data, "_process_canonical_phase", lambda job: (copy.deepcopy(record), [sft_row()]))
    return tmp_path / "source", tmp_path / "package"


def test_package_projection_membership_and_empty_rl(fake_export):
    source, target = fake_export
    manifest = data.export_task_folders([source], target, workers=1)
    assert manifest["row_counts"] == {"sft": 1, "rl": 0}
    assert validate_package(target)["errors"] == 0
    swift = json.loads((target / "sft/swift_train.jsonl").read_text())
    assert set(swift) == {"messages", "tools"}
    swift["messages"][-1]["content"] = "Changed"
    path = target / "sft/swift_train.jsonl"
    path.write_text(json.dumps(swift) + "\n")
    assert validate_package(target)["errors"] >= 2  # Hash and projection both detect drift.


def test_folder_export_forwards_external_root_in_direct_mode(fake_export, monkeypatch):
    source, target = fake_export
    root = target.parent / "evidence"
    (root / "tasks").mkdir(parents=True)
    process = data._process_canonical_phase

    def check_job(job):
        assert job[-1]["eval_root"] == root.resolve()
        return process(job)

    monkeypatch.setattr(data, "_process_canonical_phase", check_job)
    manifest = data.export_task_folders([source], target, workers=1, eval_root=root)
    assert manifest["eval_root"] == str(root.resolve())


def test_existing_target_is_preserved(fake_export):
    source, target = fake_export
    target.mkdir()
    sentinel = target / "keep"
    sentinel.write_text("previous")
    with pytest.raises(ValueError, match="already exists"):
        data.export_task_folders([source], target, workers=1)
    assert sentinel.read_text() == "previous"


def test_failed_validation_does_not_publish(fake_export, monkeypatch):
    source, target = fake_export
    import src.data.validate_data
    monkeypatch.setattr(src.data.validate_data, "validate_package", lambda *args, **kwargs: {"errors": 1})
    with pytest.raises(ValueError, match="validation failed"):
        data.export_task_folders([source], target, workers=1)
    assert not target.exists()
    assert not list(target.parent.glob(".package-*"))


def test_empty_export_does_not_publish(fake_export, monkeypatch):
    source, target = fake_export
    monkeypatch.setattr(data, "_process_canonical_phase", lambda job: (
        {"lifecycle_id": "life", "phase": "phase_0", "split": "excluded_stale_grade", "row_count": 0}, []))
    with pytest.raises(ValueError, match="No trainable rows"):
        data.export_task_folders([source], target, workers=1)
    assert not target.exists()


def test_malformed_audit_metadata_is_reported(fake_export):
    source, target = fake_export
    data.export_task_folders([source], target, workers=1)
    audit = target / "sft/train.jsonl"
    row = json.loads(audit.read_text())
    row["metadata"] = ["bad metadata"]
    audit.write_text(json.dumps(row) + "\n")
    summary = validate_package(target)
    assert summary["errors"] > 0
    assert summary["issues"]["error:membership"] == 1


def test_invalid_package_split_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="split must be"):
        validate_package(tmp_path, split="typo")


def test_custom_solver_name_is_not_mislabeled(tmp_path, monkeypatch):
    monkeypatch.setattr(data, "load_query_sample", lambda path: {"id": "life"})
    grade = {"input_sha256": "input", "decision": {
        "status": "passed", "eval_grade_safe": True, "sft_reference_safe": True,
    }}
    monkeypatch.setattr(data, "_load_fresh_phase_grade", lambda *args, **kwargs: grade)
    monkeypatch.setattr(data, "_current_fingerprints", lambda *args: {})
    monkeypatch.setattr(data, "_checked_solver_evaluation", lambda *args: {
        "successes": 8, "mean_grade_reward": 1, "model": "custom-model",
    })
    monkeypatch.setattr(data, "_sample_tool_manager", lambda *args, **kwargs:
                        SimpleNamespace(shutdown=lambda: None))
    row = sft_row()
    row["metadata"].update(solver="custom_teacher", sft_selection={"tool_call_sha256": "signature"})
    monkeypatch.setattr(data, "convert_to_swift_format", lambda *args, **kwargs: [copy.deepcopy(row)])
    monkeypatch.setattr(data, "validate_swift_row", lambda *args, **kwargs: None)
    _, rows = data.process_task_phase(tmp_path, ["custom_student"], "custom_teacher")
    assert rows[0]["metadata"]["solver"] == "custom_teacher"
    assert rows[0]["metadata"]["solver_actual"] == "custom_teacher"
    assert rows[0]["metadata"]["solver_model_actual"] == "custom-model"


@pytest.mark.parametrize("steps", [["bad step"], {"bad": "steps"}, [
    {"assistant_message": ["bad message"], "tool_calls": [], "tool_results": []},
]])
def test_malformed_rollout_steps_are_excluded(steps):
    assert data._eval_attempt_to_sft_attempt("Request", {
        "status": "complete", "termination_reason": "assistant_final",
        "final_reply": "Done", "steps": steps,
    }) is None


@pytest.mark.parametrize("teacher_valid", [True, False])
def test_sft_selects_distinct_teacher_before_student(tmp_path, monkeypatch, teacher_valid):
    folder = tmp_path / "phase_0"
    solvers = folder / "eval/solvers"
    solvers.mkdir(parents=True)
    for name in ("teacher", "student"):
        (solvers / f"{name}.json").write_text("{}")
    grade = {"decision": {"status": "passed", "eval_grade_safe": True, "sft_reference_safe": True}}
    monkeypatch.setattr(data, "_bundle_phase_context", lambda *args: (tmp_path, "phase_0"))
    monkeypatch.setattr(data, "_load_fresh_phase_grade", lambda *args, **kwargs: grade)
    monkeypatch.setattr(data, "_current_fingerprints", lambda *args: {})
    monkeypatch.setattr(data, "_load_solver_eval", lambda folder, name, fps: {
        "clean_passing_samples": [0, 1, 2] if name == "teacher" else [0]})
    def attempt(folder, solver, index, info, **kwargs):
        value = 1 if index < 2 else 2
        return {
            "status": "complete", "termination_reason": "assistant_final", "final_reply": "Done",
            "solver": solver, "sample_index": index, "sft_selection": {"source": "eval"},
            "steps": [{"assistant_message": {"reasoning_content": "Look up", "content": ""},
                       "tool_calls": [{"name": "lookup", "arguments": {"n": value}}],
                       "tool_results": [{"name": "lookup", "visible": {"ok": True}}]},
                      {"assistant_message": {"content": "Done"}, "tool_calls": [], "tool_results": []}],
        }
    monkeypatch.setattr(data, "_load_sft_attempt", attempt)
    original = data._validate_reasoning_action_attempt
    monkeypatch.setattr(data, "_validate_reasoning_action_attempt", lambda attempt, tools:
        ("missing_current_reasoning", {"masked_tool_batches": [], "masked_tool_calls": []})
        if not teacher_valid and attempt.get("eval_solver") == "teacher" else original(attempt, tools))
    tools = [{"type": "function", "function": {"name": "lookup", "parameters": {
        "type": "object", "properties": {"n": {"type": "integer"}}}}}]
    selected = data._load_bound_sft_attempts(
        {"id": "life"}, [], {}, {"query": "Request"}, {
            "trajectory_source": "eval_then_reference", "solver_order": ["teacher", "student"],
            "all_distinct_teacher": "teacher", "sft_schema": "reasoning-action", "require_grade": True,
        }, lambda *args: None, tool_names={"lookup"}, tools=tools,
    )
    assert len(selected) == (2 if teacher_valid else 1)
    assert {attempt["eval_solver"] for attempt in selected} == ({"teacher"} if teacher_valid else {"student"})
    if teacher_valid:
        assert selected[0]["sft_selection"]["duplicate_sample_indices"] == [0, 1]


def test_truncated_native_contract_excludes_only_affected_candidate(tmp_path, monkeypatch):
    from src.tools.discovery import PROTOCOL, UNLOCK

    folder = tmp_path / "phase_0"
    solvers = folder / "eval_hierarchical/solvers"
    solvers.mkdir(parents=True)
    (solvers / "teacher.json").write_text("{}")
    monkeypatch.setattr(data, "_bundle_phase_context", lambda *args: (tmp_path, folder.name))
    monkeypatch.setattr(data, "_hierarchical_fingerprints", lambda *args: {"tool_protocol": PROTOCOL})
    monkeypatch.setattr(data, "_load_solver_eval", lambda *args: {"clean_passing_samples": [0, 1]})

    def attempt(folder, solver, index, info, **kwargs):
        raw = json.dumps({"description": "A" * 1300})
        return {"tool_protocol": PROTOCOL, "solver": solver, "sample_index": index, "status": "complete",
                "termination_reason": "assistant_final", "final_reply": "Done", "steps": [
                    {"tool_calls": [{"name": UNLOCK, "arguments": {"agent_tool_name": "lookup"}}],
                     "tool_results": [{"name": UNLOCK, "raw": raw, "visible": raw if index else raw[:1024]}]},
                    {"assistant_message": {"content": "Done"}},
                ]}

    monkeypatch.setattr(data, "_load_sft_attempt", attempt)
    rejected = []
    selected = data._load_bound_sft_attempts(
        {}, [], {}, {"query": "Request"}, {"trajectory_source": "eval", "tool_protocol": PROTOCOL},
        rejected.append, tool_names=set(), tools=[],
    )
    assert rejected == ["sft_candidate_excluded:teacher__000:truncated_discovery_result"]
    assert [item["eval_sample_index"] for item in selected] == [1]


def test_manifest_records_multi_teacher_policy(fake_export):
    source, target = fake_export
    manifest = data.export_task_folders(
        [source], target, workers=1, student_solvers=["qwen9b_base"],
        teacher_solvers=["deepseek41_1214", "deepseek41_1017"], teacher_policy="require-all",
    )
    policy = manifest["policy"]
    assert policy["student_solvers"] == ["qwen9b_base"]
    assert policy["teacher_solver"] == "deepseek41_1214"
    assert policy["teacher_solvers"] == ["deepseek41_1214", "deepseek41_1017"]
    assert policy["teacher_policy"]["name"] == "require-all"
    assert policy["teacher_policy"]["validity"] == "current-fingerprints-only"
    assert policy["teacher_policy"]["routing"] == "max-teacher-successes"
    assert policy["teacher_policy"]["solver_aliases"]["deepseek41_1017"] == ["deepseek41_1017", "deepseek41"]
    assert validate_package(target)["errors"] == 0


def test_validator_requires_best_teacher_successes(fake_export):
    source, target = fake_export
    data.export_task_folders([source], target, workers=1)
    path = target / "manifest.json"
    manifest = json.loads(path.read_text())
    phase = manifest["phases"][0]
    phase.update(
        teacher_solvers_actual=["deepseek41_1214", "deepseek41_1017"],
        teacher_evaluations=[
            {"solver": "deepseek41_1214", "successes": 2},
            {"solver": "deepseek41_1017", "successes": 5},
        ],
        teacher_solver_actual="deepseek41_1017", teacher_successes=2,
        teacher_policy="all-valid", teacher_specs=["deepseek41_1214", "deepseek41_1017"],
    )
    path.write_text(json.dumps(manifest))
    summary = validate_package(target)
    assert summary["issues"]["error:membership"] == 1
