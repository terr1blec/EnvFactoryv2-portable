import json
from types import SimpleNamespace

import pytest

from src.data import process_data as data


def _grade():
    return {"input_sha256": "input", "decision": {
        "status": "passed", "eval_grade_safe": True, "sft_reference_safe": True,
    }}


def _fake_swift_row(solver, signature="sig"):
    return {
        "messages": [],
        "tools": "[]",
        "metadata": {
            "solver": solver,
            "sample_index": 0,
            "sft_selection": {"tool_call_sha256": signature},
        },
    }


def test_process_task_phase_uses_all_valid_teachers_and_records_policy(tmp_path, monkeypatch):
    monkeypatch.setattr(data, "load_query_sample", lambda path: {"id": "life"})
    monkeypatch.setattr(data, "_load_fresh_phase_grade", lambda *args, **kwargs: _grade())
    monkeypatch.setattr(data, "_evaluation_inputs", lambda *args: (tmp_path / "eval", {}))
    evaluations = {
        "deepseek41_1214": {"successes": 2, "mean_grade_reward": 0.25, "model": "m1214"},
        "deepseek41_1017": {"successes": 5, "mean_grade_reward": 0.625, "model": "m1017"},
        "qwen9b_base": {"successes": 0, "mean_grade_reward": 0.0, "model": "mqwen"},
    }
    seen = []

    def checked(directory, solver, fingerprints):
        seen.append(solver)
        if solver in evaluations:
            return evaluations[solver]
        raise FileNotFoundError(solver)

    monkeypatch.setattr(data, "_checked_solver_evaluation", checked)
    monkeypatch.setattr(data, "_sample_tool_manager", lambda *args, **kwargs:
                        SimpleNamespace(shutdown=lambda: None))
    captured = {}

    def fake_convert(sample, manager, *, log, sft_options):
        captured.update(sft_options)
        return [_fake_swift_row("deepseek41_1017")]

    monkeypatch.setattr(data, "convert_to_swift_format", fake_convert)
    monkeypatch.setattr(data, "validate_swift_row", lambda *args, **kwargs: None)

    record, rows = data.process_task_phase(
        tmp_path / "phase_0", ["qwen9b_base"], ["deepseek41_1214", "deepseek41_1017"],
        teacher_policy="all-valid",
    )
    assert record["split"] == "sft"
    assert record["teacher_solvers_actual"] == ["deepseek41_1214", "deepseek41_1017"]
    assert record["teacher_solver_actual"] == "deepseek41_1017"  # largest success count
    assert record["teacher_successes"] == 5
    assert record["teacher_successes_by_solver"] == {"deepseek41_1214": 2, "deepseek41_1017": 5}
    assert record["teacher_policy"] == "all-valid"
    assert record["teacher_evaluations"] == [
        {"spec": "deepseek41_1214", "solver": "deepseek41_1214", "model": "m1214",
         "successes": 2, "reward": 0.25},
        {"spec": "deepseek41_1017", "solver": "deepseek41_1017", "model": "m1017",
         "successes": 5, "reward": 0.625},
    ]
    assert record["teacher_solver_rejections"] == {}
    assert captured["all_distinct_teachers"] == ["deepseek41_1214", "deepseek41_1017"]
    assert captured["solver_order"] == ["deepseek41_1214", "deepseek41_1017", "qwen9b_base"]
    assert "all_distinct_teacher" not in captured
    assert seen == ["deepseek41_1214", "deepseek41_1017", "qwen9b_base"]
    metadata = rows[0]["metadata"]
    assert metadata["reward_split"]["teacher_solver"] == "deepseek41_1017"
    assert metadata["reward_split"]["teacher_solvers"] == ["deepseek41_1214", "deepseek41_1017"]
    assert metadata["reward_split"]["teacher_policy"] == "all-valid"
    assert metadata["reward_split"]["teacher_successes_by_solver"] == {
        "deepseek41_1214": 2, "deepseek41_1017": 5,
    }
    assert metadata["solver_actual"] == "deepseek41_1017"
    assert metadata["solver_model_actual"] == "m1017"


@pytest.mark.parametrize("policy,expected_split", [
    ("all-valid", "sft"),
    ("require-all", "excluded_invalid_eval"),
])
def test_teacher_policy_all_valid_vs_require_all(tmp_path, monkeypatch, policy, expected_split):
    monkeypatch.setattr(data, "load_query_sample", lambda path: {"id": "life"})
    monkeypatch.setattr(data, "_load_fresh_phase_grade", lambda *args, **kwargs: _grade())
    monkeypatch.setattr(data, "_evaluation_inputs", lambda *args: (tmp_path / "eval", {}))

    def checked(directory, solver, fingerprints):
        if solver == "deepseek41_1214":
            return {"successes": 3, "mean_grade_reward": 0.375, "model": "m1214"}
        if solver == "deepseek41_1017":
            raise ValueError("Stale deepseek41_1017 evaluation: prompt_sha256")
        if solver == "qwen9b_base":
            return {"successes": 0, "mean_grade_reward": 0.0, "model": "mqwen"}
        raise FileNotFoundError(solver)

    monkeypatch.setattr(data, "_checked_solver_evaluation", checked)
    monkeypatch.setattr(data, "_sample_tool_manager", lambda *args, **kwargs:
                        SimpleNamespace(shutdown=lambda: None))
    monkeypatch.setattr(data, "convert_to_swift_format", lambda *args, **kwargs:
                        [_fake_swift_row("deepseek41_1214")])
    monkeypatch.setattr(data, "validate_swift_row", lambda *args, **kwargs: None)

    record, rows = data.process_task_phase(
        tmp_path / "phase_0", ["qwen9b_base"], ["deepseek41_1214", "deepseek41_1017"],
        teacher_policy=policy,
    )
    assert record["split"] == expected_split
    assert record["teacher_solvers_actual"] == ["deepseek41_1214"]
    assert "deepseek41_1017" in record["teacher_solver_rejections"]
    assert "Stale" in record["teacher_solver_rejections"]["deepseek41_1017"]
    assert len(rows) == (1 if expected_split == "sft" else 0)


def test_teacher_alias_resolution_and_exact_solver_precedence(tmp_path, monkeypatch):
    monkeypatch.setattr(data, "load_query_sample", lambda path: {"id": "life"})
    monkeypatch.setattr(data, "_load_fresh_phase_grade", lambda *args, **kwargs: _grade())
    monkeypatch.setattr(data, "_sample_tool_manager", lambda *args, **kwargs:
                        SimpleNamespace(shutdown=lambda: None))
    monkeypatch.setattr(data, "validate_swift_row", lambda *args, **kwargs: None)
    monkeypatch.setattr(data, "convert_to_swift_format", lambda *args, **kwargs: [])

    # Direct protocol has the 1017 model under the legacy `deepseek41` solver name.
    monkeypatch.setattr(data, "_evaluation_inputs", lambda *args: (tmp_path / "eval", {}))

    def checked_direct(directory, solver, fingerprints):
        if solver == "deepseek41":
            return {"successes": 5, "mean_grade_reward": 0.625,
                    "model": "deepseek_v41_flash_1017_H100_64card"}
        if solver == "qwen9b_base":
            return {"successes": 0, "mean_grade_reward": 0.0, "model": "mqwen"}
        raise FileNotFoundError(solver)

    monkeypatch.setattr(data, "_checked_solver_evaluation", checked_direct)
    record, _ = data.process_task_phase(
        tmp_path / "phase_0", ["qwen9b_base"], ["deepseek41_1214", "deepseek41_1017"],
    )
    assert record["teacher_solvers_actual"] == ["deepseek41"]
    assert record["teacher_evaluations"] == [{
        "spec": "deepseek41_1017", "solver": "deepseek41",
        "model": "deepseek_v41_flash_1017_H100_64card", "successes": 5, "reward": 0.625,
    }]
    assert set(record["teacher_solver_rejections"]) == {"deepseek41_1214"}

    # Hierarchical: exact current deepseek41_1017 must win over the legacy deepseek41 alias.
    monkeypatch.setattr(data, "_evaluation_inputs", lambda *args: (
        tmp_path / "eval_hierarchical", {"tool_protocol": data.PROTOCOL}))
    seen = []

    def checked_hier(directory, solver, fingerprints):
        seen.append(solver)
        if solver == "deepseek41_1017":
            return {"successes": 4, "mean_grade_reward": 0.5,
                    "model": "deepseek_v41_flash_1017_H100_64card"}
        if solver == "deepseek41":
            return {"successes": 8, "mean_grade_reward": 1.0,
                    "model": "deepseek_v41_flash_1017_H100_64card"}
        if solver == "qwen9b_base":
            return {"successes": 0, "mean_grade_reward": 0.0, "model": "mqwen"}
        raise FileNotFoundError(solver)

    monkeypatch.setattr(data, "_checked_solver_evaluation", checked_hier)
    record, _ = data.process_task_phase(
        tmp_path / "phase_0", ["qwen9b_base"], ["deepseek41_1017"], tool_protocol="hierarchical",
    )
    assert record["teacher_solvers_actual"] == ["deepseek41_1017"]
    assert record["teacher_successes"] == 4
    assert seen == ["deepseek41_1017", "qwen9b_base"]


def test_require_all_accepts_alias_specs_resolving_to_the_same_solver(tmp_path, monkeypatch):
    monkeypatch.setattr(data, "load_query_sample", lambda path: {"id": "life"})
    monkeypatch.setattr(data, "_load_fresh_phase_grade", lambda *args, **kwargs: _grade())
    monkeypatch.setattr(data, "_evaluation_inputs", lambda *args: (tmp_path / "eval", {}))
    monkeypatch.setattr(data, "_sample_tool_manager", lambda *args, **kwargs:
                        SimpleNamespace(shutdown=lambda: None))
    monkeypatch.setattr(data, "convert_to_swift_format", lambda *args, **kwargs:
                        [_fake_swift_row("deepseek41")])
    monkeypatch.setattr(data, "validate_swift_row", lambda *args, **kwargs: None)

    def checked(directory, solver, fingerprints):
        if solver == "deepseek41":
            return {"successes": 5, "mean_grade_reward": 0.625,
                    "model": "deepseek_v41_flash_1017_H100_64card"}
        if solver == "qwen9b_base":
            return {"successes": 0, "mean_grade_reward": 0.0, "model": "mqwen"}
        raise FileNotFoundError(solver)

    monkeypatch.setattr(data, "_checked_solver_evaluation", checked)
    record, rows = data.process_task_phase(
        tmp_path / "phase_0", ["qwen9b_base"], ["deepseek41_1017", "deepseek41"],
        teacher_policy="require-all",
    )
    assert record["split"] == "sft" and len(rows) == 1
    assert record["teacher_solvers_actual"] == ["deepseek41"]
    assert record["teacher_solver_rejections"] == {}
    assert record["teacher_policy"] == "require-all"


def _attempt(solver, index, value):
    return {
        "status": "complete", "termination_reason": "assistant_final", "final_reply": "Done",
        "solver": solver, "sample_index": index,
        "sft_selection": {"source": "eval", "policy": "all_distinct_teacher"},
        "steps": [
            {"assistant_message": {"reasoning_content": "Look up", "content": ""},
             "tool_calls": [{"name": "lookup", "arguments": {"n": value}}],
             "tool_results": [{"name": "lookup", "visible": {"ok": True}}]},
            {"assistant_message": {"content": "Done"}, "tool_calls": [], "tool_results": []},
        ],
    }


def _patch_sft_solver_dir(tmp_path, monkeypatch, samples):
    folder = tmp_path / "phase_0"
    solvers = folder / "eval/solvers"
    solvers.mkdir(parents=True)
    for name in samples:
        (solvers / f"{name}.json").write_text("{}")
    grade = {"decision": {"status": "passed", "eval_grade_safe": True, "sft_reference_safe": True}}
    monkeypatch.setattr(data, "_bundle_phase_context", lambda *args: (tmp_path, "phase_0"))
    monkeypatch.setattr(data, "_load_fresh_phase_grade", lambda *args, **kwargs: grade)
    monkeypatch.setattr(data, "_current_fingerprints", lambda *args: {})
    monkeypatch.setattr(data, "_load_solver_eval", lambda folder_, name, fps: {
        "clean_passing_samples": samples[name]})


def test_multi_teacher_sft_collects_distinct_trajectories_across_teachers(tmp_path, monkeypatch):
    samples = {"teacher_a": [0, 1], "teacher_b": [0, 1], "student": [0]}
    _patch_sft_solver_dir(tmp_path, monkeypatch, samples)
    attempts = {
        ("teacher_a", 0): _attempt("teacher_a", 0, 1),
        ("teacher_a", 1): _attempt("teacher_a", 1, 2),
        ("teacher_b", 0): _attempt("teacher_b", 0, 2),
        ("teacher_b", 1): _attempt("teacher_b", 1, 3),
        ("student", 0): _attempt("student", 0, 4),
    }
    monkeypatch.setattr(data, "_load_sft_attempt",
                        lambda folder, solver, index, info, **kwargs: attempts[(solver, index)])
    tools = [{"type": "function", "function": {"name": "lookup", "parameters": {
        "type": "object", "properties": {"n": {"type": "integer"}}}}}]
    selected = data._load_bound_sft_attempts(
        {"id": "life"}, [], {}, {"query": "Request"}, {
            "trajectory_source": "eval_then_reference",
            "solver_order": ["teacher_a", "teacher_b", "student"],
            "all_distinct_teachers": ["teacher_a", "teacher_b"],
            "sft_schema": "reasoning-action", "require_grade": True,
        }, lambda *args: None, tool_names={"lookup"}, tools=tools,
    )
    assert len(selected) == 3
    assert {item["eval_solver"] for item in selected} == {"teacher_a", "teacher_b"}
    assert len({data.tool_call_trajectory_sha256(item["trajectory"]) for item in selected}) == 3
    assert sum(len(item["sft_selection"]["duplicate_sample_indices"]) for item in selected) == 4


def test_multi_teacher_sft_falls_back_to_one_student_row(tmp_path, monkeypatch):
    samples = {"teacher_a": [], "teacher_b": [], "student": [0]}
    _patch_sft_solver_dir(tmp_path, monkeypatch, samples)
    monkeypatch.setattr(data, "_load_sft_attempt",
                        lambda folder, solver, index, info, **kwargs: _attempt(solver, index, 4))
    tools = [{"type": "function", "function": {"name": "lookup", "parameters": {
        "type": "object", "properties": {"n": {"type": "integer"}}}}}]
    selected = data._load_bound_sft_attempts(
        {"id": "life"}, [], {}, {"query": "Request"}, {
            "trajectory_source": "eval_then_reference",
            "solver_order": ["teacher_a", "teacher_b", "student"],
            "all_distinct_teachers": ["teacher_a", "teacher_b"],
            "sft_schema": "reasoning-action", "require_grade": True,
        }, lambda *args: None, tool_names={"lookup"}, tools=tools,
    )
    assert [item["eval_solver"] for item in selected] == ["student"]
