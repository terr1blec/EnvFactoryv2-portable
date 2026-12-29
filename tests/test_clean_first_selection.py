import copy
import json
from types import SimpleNamespace

import pytest

from src.data import process_data as data
from src.data.validate_data import validate_package


TOOLS = [{
    "type": "function",
    "function": {
        "name": "lookup",
        "parameters": {"type": "object", "properties": {"n": {"type": "integer"}}},
    },
}]


def _make_attempt(
    solver: str,
    index: int,
    *,
    good_calls: list[int],
    failed_batches: list[list[int]] = (),
    foreign_step: bool = False,
    num_rejected_calls: int = 0,
):
    steps = []
    for batch_idx, batch in enumerate(failed_batches):
        steps.append({
            "assistant_message": {"reasoning_content": f"Try failing batch {batch_idx}", "content": ""},
            "tool_calls": [{"name": "lookup", "arguments": {"n": n}} for n in batch],
            "tool_results": [
                {"name": "lookup", "visible": {"success": False, "error": "bad"} if i == 0 else {"ok": True}}
                for i in range(len(batch))
            ],
        })
    if foreign_step:
        steps.append({
            "assistant_message": {"reasoning_content": "先检查一下结果", "content": ""},
            "tool_calls": [],
            "tool_results": [],
        })
    for step_idx, n in enumerate(good_calls):
        steps.append({
            "assistant_message": {"reasoning_content": f"Clean lookup {step_idx}", "content": ""},
            "tool_calls": [{"name": "lookup", "arguments": {"n": n}}],
            "tool_results": [{"name": "lookup", "visible": {"ok": True}}],
        })
    steps.append({
        "assistant_message": {"reasoning_content": "All done.", "content": "Done."},
        "tool_calls": [],
        "tool_results": [],
    })
    return {
        "status": "complete",
        "termination_reason": "assistant_final",
        "final_reply": "Done.",
        "solver": solver,
        "sample_index": index,
        "num_rejected_calls": num_rejected_calls,
        "sft_selection": {"source": "eval", "policy": "all_distinct_teacher"},
        "steps": steps,
    }


def _patch_solver_dir(tmp_path, monkeypatch, samples: dict[str, list[int]]):
    folder = tmp_path / "phase_0"
    solvers = folder / "eval/solvers"
    solvers.mkdir(parents=True, exist_ok=True)
    for name in samples:
        (solvers / f"{name}.json").write_text("{}")
    grade = {"decision": {"status": "passed", "eval_grade_safe": True, "sft_reference_safe": True}}
    monkeypatch.setattr(data, "_bundle_phase_context", lambda *args: (tmp_path, "phase_0"))
    monkeypatch.setattr(data, "_load_fresh_phase_grade", lambda *args, **kwargs: grade)
    monkeypatch.setattr(data, "_current_fingerprints", lambda *args: {})
    monkeypatch.setattr(data, "_load_solver_eval", lambda folder_, name, fps: {
        "clean_passing_samples": samples[name],
    })


def test_clean_first_filters_masked_when_clean_exists_and_orders_shortest_first(tmp_path, monkeypatch):
    samples = {"teacher": [0, 1, 2]}
    _patch_solver_dir(tmp_path, monkeypatch, samples)
    attempts = {
        # Shortest overall (2 tool calls) but contains 1 failed/masked call.
        ("teacher", 0): _make_attempt("teacher", 0, good_calls=[10], failed_batches=[[1]]),
        # Clean, 4 tool calls.
        ("teacher", 1): _make_attempt("teacher", 1, good_calls=[1, 2, 3, 4]),
        # Clean, 3 tool calls -> should rank 1st.
        ("teacher", 2): _make_attempt("teacher", 2, good_calls=[1, 2, 3]),
    }
    monkeypatch.setattr(data, "_load_sft_attempt",
                        lambda folder, solver, index, info, **kwargs: attempts[(solver, index)])

    rejected = []
    selected = data._load_bound_sft_attempts(
        {"id": "life"}, [], {}, {"query": "Request"}, {
            "trajectory_source": "eval_then_reference",
            "solver_order": ["teacher"],
            "all_distinct_teachers": ["teacher"],
            "sft_schema": "reasoning-action",
            "require_grade": True,
        }, rejected.append, tool_names={"lookup"}, tools=TOOLS,
    )
    assert [item["eval_sample_index"] for item in selected] == [2, 1]
    assert [item["sft_selection"]["selection_rank"] for item in selected] == [1, 2]
    assert all(item["sft_selection"]["selection_tier"] == "clean" for item in selected)
    assert all(item["sft_selection"]["policy"] == "clean_first_distinct_teacher" for item in selected)
    assert all(item["sft_selection"]["eligible_distinct_candidates"] == 3 for item in selected)
    assert rejected == ["sft_candidate_excluded:teacher__000:clean_first_masked_filtered"]

    # Explicit all-distinct keeps all 3, still ordered clean-first then shortest-first.
    rejected_all = []
    selected_all = data._load_bound_sft_attempts(
        {"id": "life"}, [], {}, {"query": "Request"}, {
            "trajectory_source": "eval_then_reference",
            "solver_order": ["teacher"],
            "all_distinct_teachers": ["teacher"],
            "sft_selection_policy": "all-distinct",
            "sft_schema": "reasoning-action",
            "require_grade": True,
        }, rejected_all.append, tool_names={"lookup"}, tools=TOOLS,
    )
    assert [item["eval_sample_index"] for item in selected_all] == [2, 1, 0]
    assert [item["sft_selection"]["selection_tier"] for item in selected_all] == ["clean", "clean", "masked"]
    assert rejected_all == []


def test_clean_first_falls_back_to_minimal_masked_tier_when_all_dirty(tmp_path, monkeypatch):
    samples = {"teacher": [0, 1, 2, 3]}
    _patch_solver_dir(tmp_path, monkeypatch, samples)
    attempts = {
        # 3 masked calls (1 batch of 3), 4 total calls
        ("teacher", 0): _make_attempt("teacher", 0, good_calls=[10], failed_batches=[[1, 2, 3]]),
        # 1 masked call, 5 total calls -> kept (rank 2)
        ("teacher", 1): _make_attempt("teacher", 1, good_calls=[10, 11, 12, 13], failed_batches=[[1]]),
        # 1 masked call, 3 total calls -> kept (rank 1)
        ("teacher", 2): _make_attempt("teacher", 2, good_calls=[20, 21], failed_batches=[[1]]),
        # 2 masked calls (1 batch of 2), 3 total calls -> filtered out
        ("teacher", 3): _make_attempt("teacher", 3, good_calls=[30], failed_batches=[[1, 2]]),
    }
    monkeypatch.setattr(data, "_load_sft_attempt",
                        lambda folder, solver, index, info, **kwargs: attempts[(solver, index)])

    rejected = []
    selected = data._load_bound_sft_attempts(
        {"id": "life"}, [], {}, {"query": "Request"}, {
            "trajectory_source": "eval_then_reference",
            "solver_order": ["teacher"],
            "all_distinct_teachers": ["teacher"],
            "sft_selection_policy": "clean-first",
            "sft_schema": "reasoning-action",
            "require_grade": True,
        }, rejected.append, tool_names={"lookup"}, tools=TOOLS,
    )
    assert [item["eval_sample_index"] for item in selected] == [2, 1]
    assert all(item["sft_selection"]["selection_tier"] == "min_masked_fallback" for item in selected)
    assert all(item["sft_selection"]["masked_tool_calls"] == 1 for item in selected)
    assert set(rejected) == {
        "sft_candidate_excluded:teacher__000:clean_first_masked_filtered",
        "sft_candidate_excluded:teacher__003:clean_first_masked_filtered",
    }


def test_clean_first_prefers_zero_masked_text_and_cleanest_multi_teacher(tmp_path, monkeypatch):
    samples = {"teacher_a": [0], "teacher_b": [0]}
    _patch_solver_dir(tmp_path, monkeypatch, samples)
    attempts = {
        # 0 masked tool calls, 1 masked non-English reasoning message.
        ("teacher_a", 0): _make_attempt("teacher_a", 0, good_calls=[1], foreign_step=True),
        # Fully clean (0 masked tool calls, 0 masked text), longer (2 tool calls).
        ("teacher_b", 0): _make_attempt("teacher_b", 0, good_calls=[1, 2]),
    }
    monkeypatch.setattr(data, "_load_sft_attempt",
                        lambda folder, solver, index, info, **kwargs: attempts[(solver, index)])

    rejected = []
    selected = data._load_bound_sft_attempts(
        {"id": "life"}, [], {}, {"query": "Request"}, {
            "trajectory_source": "eval_then_reference",
            "solver_order": ["teacher_a", "teacher_b"],
            "all_distinct_teachers": ["teacher_a", "teacher_b"],
            "sft_selection_policy": "clean-first",
            "sft_schema": "reasoning-action",
            "require_grade": True,
        }, rejected.append, tool_names={"lookup"}, tools=TOOLS,
    )
    assert [(item["eval_solver"], item["eval_sample_index"]) for item in selected] == [("teacher_b", 0)]
    assert selected[0]["sft_selection"]["selection_tier"] == "clean"
    assert rejected == ["sft_candidate_excluded:teacher_a__000:clean_first_masked_filtered"]


def test_clean_first_dedup_and_student_fallback_pick_cleanest(tmp_path, monkeypatch):
    # 1) Same signature: clean representative wins even when dirty duplicate has lower sample_index.
    samples = {"teacher": [0, 1]}
    _patch_solver_dir(tmp_path, monkeypatch, samples)
    attempts = {
        ("teacher", 0): _make_attempt("teacher", 0, good_calls=[1, 2], foreign_step=True),
        ("teacher", 1): _make_attempt("teacher", 1, good_calls=[1, 2]),
    }
    monkeypatch.setattr(data, "_load_sft_attempt",
                        lambda folder, solver, index, info, **kwargs: attempts[(solver, index)])
    selected_all = data._load_bound_sft_attempts(
        {"id": "life"}, [], {}, {"query": "Request"}, {
            "trajectory_source": "eval_then_reference",
            "solver_order": ["teacher"],
            "all_distinct_teachers": ["teacher"],
            "sft_selection_policy": "all-distinct",
            "sft_schema": "reasoning-action",
            "require_grade": True,
        }, lambda *args: None, tool_names={"lookup"}, tools=TOOLS,
    )
    assert len(selected_all) == 1
    assert selected_all[0]["eval_sample_index"] == 1
    assert selected_all[0]["sft_selection"]["duplicate_sample_indices"] == [0, 1]

    # 2) Student fallback picks cleanest student attempt even if longer.
    samples_fb = {"teacher": [], "student": [0, 1]}
    _patch_solver_dir(tmp_path, monkeypatch, samples_fb)
    fb_attempts = {
        ("student", 0): _make_attempt("student", 0, good_calls=[10], failed_batches=[[1]]),
        ("student", 1): _make_attempt("student", 1, good_calls=[1, 2, 3]),
    }
    monkeypatch.setattr(data, "_load_sft_attempt",
                        lambda folder, solver, index, info, **kwargs: fb_attempts[(solver, index)])
    selected_fb = data._load_bound_sft_attempts(
        {"id": "life"}, [], {}, {"query": "Request"}, {
            "trajectory_source": "eval_then_reference",
            "solver_order": ["teacher", "student"],
            "all_distinct_teachers": ["teacher"],
            "sft_selection_policy": "clean-first",
            "sft_schema": "reasoning-action",
            "require_grade": True,
        }, lambda *args: None, tool_names={"lookup"}, tools=TOOLS,
    )
    assert [(item["eval_solver"], item["eval_sample_index"]) for item in selected_fb] == [("student", 1)]
    assert selected_fb[0]["sft_selection"]["selection_tier"] == "clean"


def test_clean_first_compares_all_solvers_before_fallback(tmp_path, monkeypatch):
    # The first configured solver has an eligible but masked rollout; a later
    # solver has a clean rollout. Clean-first must inspect both before choosing.
    samples = {"teacher": [0], "student": [0]}
    _patch_solver_dir(tmp_path, monkeypatch, samples)
    attempts = {
        ("teacher", 0): _make_attempt("teacher", 0, good_calls=[10], failed_batches=[[1]]),
        ("student", 0): _make_attempt("student", 0, good_calls=[1, 2]),
    }
    monkeypatch.setattr(data, "_load_sft_attempt",
                        lambda folder, solver, index, info, **kwargs: attempts[(solver, index)])

    rejected = []
    selected = data._load_bound_sft_attempts(
        {"id": "life"}, [], {}, {"query": "Request"}, {
            "trajectory_source": "eval_then_reference",
            "solver_order": ["teacher", "student"],
            "sft_selection_policy": "clean-first",
            "sft_schema": "reasoning-action",
            "require_grade": True,
        }, rejected.append, tool_names={"lookup"}, tools=TOOLS,
    )
    assert [(item["eval_solver"], item["eval_sample_index"]) for item in selected] == [("student", 0)]
    assert rejected == ["sft_candidate_excluded:teacher__000:clean_first_masked_filtered"]


def test_invalid_sft_selection_policy_rejected(tmp_path):
    with pytest.raises(ValueError, match="Unknown sft_selection_policy"):
        data._validate_direct_sft_options({"sft_selection_policy": "invalid"})
    with pytest.raises(ValueError, match="Unknown sft_selection_policy"):
        data.export_task_folders([tmp_path], tmp_path / "out", sft_selection_policy="invalid")


def test_parse_args_and_process_task_phase_wire_sft_selection_policy(tmp_path, monkeypatch):
    monkeypatch.setattr("sys.argv", ["process_data.py", str(tmp_path)])
    assert data.parse_args().sft_selection_policy == "clean-first"
    monkeypatch.setattr("sys.argv", ["process_data.py", str(tmp_path), "--sft-selection-policy", "all-distinct"])
    assert data.parse_args().sft_selection_policy == "all-distinct"

    grade = {"input_sha256": "input", "decision": {
        "status": "passed", "eval_grade_safe": True, "sft_reference_safe": True,
    }}
    monkeypatch.setattr(data, "load_query_sample", lambda path: {"id": "life"})
    monkeypatch.setattr(data, "_load_fresh_phase_grade", lambda *args, **kwargs: grade)
    monkeypatch.setattr(data, "_evaluation_inputs", lambda *args: (tmp_path / "eval", {}))
    monkeypatch.setattr(data, "_checked_solver_evaluation", lambda directory, solver, fps: {
        "successes": 8 if solver == "deepseek41" else 0, "mean_grade_reward": 1.0 if solver == "deepseek41" else 0.0,
        "model": "m",
    })
    monkeypatch.setattr(data, "_sample_tool_manager", lambda *args, **kwargs: SimpleNamespace(shutdown=lambda: None))
    monkeypatch.setattr(data, "validate_swift_row", lambda *args, **kwargs: None)
    captured = {}

    def fake_convert(sample, manager, *, log, sft_options):
        captured.update(sft_options)
        return [{
            "messages": [], "tools": "[]",
            "metadata": {"solver": "deepseek41", "sample_index": 0, "sft_selection": {"tool_call_sha256": "sig"}},
        }]

    monkeypatch.setattr(data, "convert_to_swift_format", fake_convert)
    data.process_task_phase(tmp_path / "phase_0", ["qwen9b_base"], ["deepseek41"])
    assert captured["sft_selection_policy"] == "clean-first"
    data.process_task_phase(tmp_path / "phase_0", ["qwen9b_base"], ["deepseek41"], sft_selection_policy="all-distinct")
    assert captured["sft_selection_policy"] == "all-distinct"


def test_validate_package_checks_clean_first_policy_and_tier_consistency(tmp_path):
    from src.data.sft_messages import ensure_current_thinking
    from src.data.validate_data import file_sha256

    sft_dir = tmp_path / "sft"
    sft_dir.mkdir()
    clean_msgs, _ = ensure_current_thinking([
        {"role": "system", "content": "System"},
        {"role": "user", "content": "Request"},
        {"role": "assistant", "content": "<think>\nCheck\n</think>\n", "loss": True},
        {"role": "tool_call", "content": json.dumps({"name": "lookup", "arguments": {"n": 1}}), "loss": True},
        {"role": "tool_response", "content": '{"ok":true}'},
        {"role": "assistant", "content": "Done.", "loss": True},
    ], 1)
    dirty_msgs, _ = ensure_current_thinking([
        {"role": "system", "content": "System"},
        {"role": "user", "content": "Request"},
        {"role": "assistant", "content": "<think>\nFail\n</think>\n", "loss": False},
        {"role": "tool_call", "content": json.dumps({"name": "lookup", "arguments": {"n": 9}}), "loss": False},
        {"role": "tool_response", "content": '{"success":false}'},
        {"role": "assistant", "content": "<think>\nRecover\n</think>\n", "loss": True},
        {"role": "tool_call", "content": json.dumps({"name": "lookup", "arguments": {"n": 2}}), "loss": True},
        {"role": "tool_response", "content": '{"ok":true}'},
        {"role": "assistant", "content": "Done.", "loss": True},
    ], 1)
    row_clean = {
        "messages": clean_msgs,
        "tools": json.dumps(TOOLS),
        "metadata": {
            "lifecycle_id": "life", "phase": "phase_0",
            "sft_validation": {
                "current_message_start": 1,
                "masked_tool_calls": [],
                "masked_text_messages": [],
            },
        },
    }
    row_dirty = {
        "messages": dirty_msgs,
        "tools": json.dumps(TOOLS),
        "metadata": {
            "lifecycle_id": "life", "phase": "phase_0",
            "sft_validation": {
                "current_message_start": 1,
                "masked_tool_calls": [{"message_index": 3, "loss": False}],
                "masked_text_messages": [],
            },
        },
    }

    def write_pkg(rows, selection_policy, traj_policy):
        train = sft_dir / "train.jsonl"
        swift = sft_dir / "swift_train.jsonl"
        train.write_text("".join(json.dumps(r) + "\n" for r in rows))
        swift.write_text("".join(json.dumps({"messages": r["messages"], "tools": r["tools"]}) + "\n" for r in rows))
        manifest = {
            "row_counts": {"sft": len(rows)},
            "counts": {"sft": 1},
            "files": {
                "sft/train.jsonl": {"sha256": file_sha256(train), "rows": len(rows)},
                "sft/swift_train.jsonl": {"sha256": file_sha256(swift), "rows": len(rows)},
            },
            "policy": {
                "sft_tool_protocol": "direct",
                "sft_selection_policy": selection_policy,
                "sft_policy": traj_policy,
                "teacher_solvers": ["deepseek41"],
                "teacher_policy": {
                    "name": "all-valid",
                    "validity": "current-fingerprints-only",
                    "routing": "max-teacher-successes",
                    "sft_trajectory_policy": traj_policy,
                    "solver_aliases": {"deepseek41": ["deepseek41"]},
                },
            },
            "phases": [{"lifecycle_id": "life", "phase": "phase_0", "split": "sft", "row_count": len(rows)}],
        }
        (tmp_path / "manifest.json").write_text(json.dumps(manifest))

    # Valid clean-first package (only clean row).
    write_pkg([row_clean], "clean-first", "clean-first-distinct-teacher")
    assert validate_package(tmp_path, split="sft")["errors"] == 0

    # Mixed tiers in same phase under clean-first must fail membership validation.
    write_pkg([row_clean, row_dirty], "clean-first", "clean-first-distinct-teacher")
    mixed = validate_package(tmp_path, split="sft")
    assert mixed["issues"]["error:membership"] == 1

    # Same mixed rows under all-distinct must pass.
    write_pkg([row_clean, row_dirty], "all-distinct", "all-distinct-teacher")
    assert validate_package(tmp_path, split="sft")["errors"] == 0

    # Conflicting manifest policy fields must fail manifest validation.
    write_pkg([row_clean], "clean-first", "all-distinct-teacher")
    conflict = validate_package(tmp_path, split="sft")
    assert conflict["issues"]["error:manifest"] == 1


def test_attempt_mask_counts_uses_export_reasoning_split_without_audit():
    from src.data.sft_messages import THINK_CLOSE, THINK_OPEN

    trajectory = [{
        "role": "assistant", "loss": True,
        "content": f"{THINK_OPEN}\n中文\n{THINK_CLOSE}\n中文 answer",
    }]
    # The Swift exporter splits the leading think block into reasoning and
    # visible content before masking, so both fields are masked separately.
    assert data._attempt_mask_counts({"trajectory": trajectory}) == (0, 2)


@pytest.mark.parametrize("policy, trajectory_policy", [
    ("clean-first", "clean-first-distinct-teacher"),
    ("all-distinct", "all-distinct-teacher"),
])
def test_export_task_folders_records_sft_selection_policy(
        tmp_path, monkeypatch, policy, trajectory_policy):
    import src.grade.scanner

    phase = SimpleNamespace(folder=tmp_path / "source/phase_0", selected=True, phase="phase_0",
                            lifecycle_id="life", mirror_folders=[])
    monkeypatch.setattr(src.grade.scanner, "scan_task_phases", lambda *args, **kwargs: [phase])
    record = {"lifecycle_id": "life", "phase": "phase_0", "split": "sft", "row_count": 1,
              "student_successes": 6, "teacher_successes": 1,
              "student_samples": 8, "teacher_samples": 8, "grade_safe": True}
    row = {
        "messages": [
            {"role": "system", "content": "System"},
            {"role": "user", "content": "Request"},
            {"role": "assistant", "content": "<think>\nRead the record.\n</think>\n", "loss": True},
            {"role": "tool_call", "content": '{"name":"lookup","arguments":{"n":1}}', "loss": True},
            {"role": "tool_response", "content": '{"ok":true}'},
            {"role": "assistant", "content": "<think>\n\n</think>\nDone", "loss": True},
        ],
        "tools": json.dumps(TOOLS),
        "metadata": {
            "lifecycle_id": "life", "phase": "phase_0", "example_id": "example",
            "solver_actual": "teacher",
            "sft_selection": {"selection_tier": "clean", "tool_call_sha256": "signature"},
            "sft_validation": {"current_message_start": 1, "masked_tool_calls": [], "masked_text_messages": []},
        },
    }
    seen_jobs = []
    def fake_process(job):
        seen_jobs.append(job)
        return copy.deepcopy(record), [copy.deepcopy(row)]
    monkeypatch.setattr(data, "_process_canonical_phase", fake_process)
    target = tmp_path / f"package-{policy}"
    manifest = data.export_task_folders(
        [tmp_path / "source"], target, workers=1, sft_selection_policy=policy)
    assert manifest["policy"]["sft_selection_policy"] == policy
    assert manifest["policy"]["sft_policy"] == trajectory_policy
    assert manifest["policy"]["teacher_policy"]["sft_trajectory_policy"] == trajectory_policy
    assert manifest["sft_selection_tiers"] == {"clean": 1}
    assert validate_package(target)["errors"] == 0
    assert seen_jobs and seen_jobs[0][-1]["sft_selection_policy"] == policy


def test_clean_first_rejects_row_without_masking_metadata(tmp_path):
    from src.data.validate_data import file_sha256
    sft_dir = tmp_path / "sft"
    sft_dir.mkdir()
    row = {
        "messages": [{"role": "system", "content": "S"}, {"role": "user", "content": "Q"},
                     {"role": "assistant", "content": "Done", "loss": True}],
        "tools": "[]",
        "metadata": {"lifecycle_id": "life", "phase": "phase_0"},
    }
    train = sft_dir / "train.jsonl"
    swift = sft_dir / "swift_train.jsonl"
    train.write_text(json.dumps(row) + "\n")
    swift.write_text(json.dumps({"messages": row["messages"], "tools": row["tools"]}) + "\n")
    manifest = {
        "row_counts": {"sft": 1}, "counts": {"sft": 1},
        "files": {"sft/train.jsonl": {"sha256": file_sha256(train), "rows": 1},
                  "sft/swift_train.jsonl": {"sha256": file_sha256(swift), "rows": 1}},
        "policy": {"sft_tool_protocol": "direct", "sft_selection_policy": "clean-first",
                   "sft_policy": "clean-first-distinct-teacher",
                   "teacher_solvers": ["teacher"],
                   "teacher_policy": {"name": "all-valid", "validity": "current-fingerprints-only",
                                      "routing": "max-teacher-successes",
                                      "sft_trajectory_policy": "clean-first-distinct-teacher",
                                      "solver_aliases": {"teacher": ["teacher"]}}},
        "phases": [{"lifecycle_id": "life", "phase": "phase_0", "split": "sft", "row_count": 1}],
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    result = validate_package(tmp_path, split="sft")
    assert result["issues"]["error:membership"] == 1


def test_reasoning_action_manifest_requires_current_reasoning_and_action(tmp_path):
    from src.data.validate_data import file_sha256
    sft_dir = tmp_path / "sft"
    sft_dir.mkdir()
    messages = [
        {"role": "system", "content": "System"},
        {"role": "user", "content": "Request"},
        {"role": "assistant", "content": "Done", "loss": True},
    ]
    row = {"messages": messages, "tools": "[]",
           "metadata": {"lifecycle_id": "life", "phase": "phase_0"}}
    train = sft_dir / "train.jsonl"
    swift = sft_dir / "swift_train.jsonl"
    train.write_text(json.dumps(row) + "\n")
    swift.write_text(json.dumps({"messages": messages, "tools": "[]"}) + "\n")
    (tmp_path / "manifest.json").write_text(json.dumps({
        "row_counts": {"sft": 1}, "counts": {"sft": 1},
        "files": {"sft/train.jsonl": {"sha256": file_sha256(train), "rows": 1},
                  "sft/swift_train.jsonl": {"sha256": file_sha256(swift), "rows": 1}},
        "policy": {"sft_schema": "reasoning-action", "sft_tool_protocol": "direct"},
        "phases": [{"lifecycle_id": "life", "phase": "phase_0", "split": "sft", "row_count": 1}],
    }))
    result = validate_package(tmp_path, split="sft")
    assert result["errors"] >= 1
