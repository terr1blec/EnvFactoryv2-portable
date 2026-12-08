"""Frozen first-eight confirmation, incomplete groups and private calibration routing."""
from copy import deepcopy

import pytest

from src.eval.toolagent.core.storage import read, write
from src.eval.toolagent.core.tasks import _query_quality_metadata, load_tasks, freeze_tasks
from tests.test_export_rows import qualified_task, two_phase_task
from src.eval.toolagent.evaluation.difficulty import main, prepare_confirmation, report_difficulty


def _run(tmp_path, *, samples=16):
    root = tmp_path / "eval" / "details"
    write(root / "manifest.json", {"config": {"solvers": [
        {"name": "deepseek41", "model": "teacher-v4.1", "n_samples": samples},
        {"name": "qwen9b", "model": "student-9b", "n_samples": samples}]}})
    write(root / "tasks.json", [{"id": "task-0000", "query": "Select a joint plan.",
                               "source": {"lifecycle_id": "life-1", "phase_id": "phase_0"}}])
    write(root / "private.json", {"task-0000": {
        "difficulty_profile": {"target_pool": "hard_teacher", "empirical": {"status": "unmeasured"}},
        "quality_acceptance": {"status": "passed"},
        "calibration_admission": {"eligible": True, "source": "current_export_gates", "input_status": "verified", "reasons": []}}})
    return root.parent


def _samples(run, teacher=4, student=2, *, first=0, stop=8):
    for solver, successes in (("deepseek41", teacher), ("qwen9b", student)):
        for index in range(first, stop):
            key = f"task-0000__{solver}__{index:03d}"
            write(run / "details" / "attempts" / f"{key}.json", {
                "task_id": "task-0000", "solver": solver, "sample_index": index,
                "requested_model": "teacher-v4.1" if solver == "deepseek41" else "student-9b",
                "session_id": key, "status": "complete", "termination_reason": "assistant_final",
                "steps": [{"actual_model": "precise-" + solver}]})
            write(run / "details" / "judgments" / "grade" / f"{key}.json", {
                "task_id": "task-0000", "solver": solver, "sample_index": index,
                "attempt_session_id": key, "status": "complete",
                "verdict": {"success": index - first < successes, "task_issues": []},
                "grade_report": {"reward": 1.0 if index - first < successes else 0.25}})


def test_confirmation_is_fixed_first_eight_and_diagnostics_do_not_change_it(tmp_path):
    run = _run(tmp_path)
    plan = prepare_confirmation(run, "deepseek41", "qwen9b")
    _samples(run)
    report = report_difficulty(run, "deepseek41", "qwen9b", confirmation=plan)
    _samples(run, 8, 8, first=8, stop=16)
    more = report_difficulty(run, "deepseek41", "qwen9b", confirmation=plan)
    assert report["models"] == more["models"]
    assert report["tasks"] == more["tasks"]
    assert report["models"]["deepseek41"]["primary_metrics"]["success_rate"] == .5
    assert report["tasks"][0]["routing_proposal"] == "standard_rl_candidate"
    assert report["tasks"][0]["target_pool"] == "hard_teacher"
    assert report["tasks"][0]["measured_pool"] is None
    assert more["extra_planned_samples_per_task"] == {"deepseek41": 8, "qwen9b": 8}
    assert read(run / "details/private.json")["task-0000"]["difficulty_profile"]["empirical"]["status"] == "unmeasured"
    with pytest.raises(ValueError, match="before any"):
        prepare_confirmation(run, "deepseek41", "qwen9b")


def test_unregistered_historical_results_remain_diagnostic(tmp_path):
    run = _run(tmp_path)
    _samples(run, 0, 0)
    report = report_difficulty(run, "deepseek41", "qwen9b")
    assert report["purpose"] == "diagnostic"
    assert report["models"]["deepseek41"]["primary_metrics"] is None
    metrics = report["models"]["deepseek41"]["descriptive"]["complete_subset"]
    assert metrics["zero_of_8_share"] == 1
    assert metrics["pass_at_8"] == 1 - metrics["zero_of_8_share"]
    assert report["tasks"][0]["routing_proposal"] == "diagnostic_reserve"


@pytest.mark.parametrize("damage,reason", [
    ("missing", "missing_judgment"), ("stale", "stale_judgment"), ("error", "grade_error"),
    ("issue", "task_issue"), ("bool_reward", "invalid_grade_result"),
    ("nan_reward", "invalid_grade_result"), ("null_success", "invalid_grade_result"),
])
def test_incomplete_or_untrustworthy_sample_is_never_zero_of_eight(tmp_path, damage, reason):
    run = _run(tmp_path)
    plan = prepare_confirmation(run, "deepseek41", "qwen9b")
    _samples(run, 0, 0)
    path = run / "details/judgments/grade/task-0000__deepseek41__003.json"
    value = read(path)
    if damage == "missing":
        # Simulate a missing final judgment without deleting any file.
        value = None
    elif damage == "stale":
        value["attempt_session_id"] = "old-attempt"
    elif damage == "error":
        value["grade_report"]["error"] = "observer crashed"
    elif damage == "issue":
        value["verdict"]["task_issues"] = ["ambiguous policy"]
    elif damage == "bool_reward":
        value["grade_report"]["reward"] = True
    elif damage == "nan_reward":
        value["grade_report"]["reward"] = float("nan")
    else:
        value["verdict"]["success"] = None
    write(path, value)
    report = report_difficulty(run, "deepseek41", "qwen9b", confirmation=plan)
    group = report["tasks"][0]["models"]["deepseek41"]
    assert not group["complete"] and group["successes"] is None and group["bin"] is None
    assert group["pass_at_8"] is None and group["exceptions"] == {reason: 1}
    assert report["models"]["deepseek41"]["primary_metrics"] is None
    assert report["tasks"][0]["routing_proposal"] == "pending_evaluation"


def test_confirmation_rejects_changed_artifacts_or_sample_indices(tmp_path):
    run = _run(tmp_path)
    plan = prepare_confirmation(run, "deepseek41", "qwen9b")
    tampered = deepcopy(plan)
    tampered["sample_indices"] = list(range(8, 16))
    with pytest.raises(ValueError, match="identity"):
        report_difficulty(run, "deepseek41", "qwen9b", confirmation=tampered)
    tasks = read(run / "details/tasks.json")
    tasks[0]["query"] += " Changed meaning."
    write(run / "details/tasks.json", tasks)
    with pytest.raises(ValueError, match="identity"):
        report_difficulty(run, "deepseek41", "qwen9b", confirmation=plan)


@pytest.mark.parametrize("evidence", [{}, {"quality_acceptance": {"status": "waived"}},
                                      {"calibration_admission": {"eligible": False, "source": "current_export_gates"}}])
def test_unknown_or_waived_oracle_is_not_routed_as_hard(tmp_path, evidence):
    run = _run(tmp_path)
    write(run / "details/private.json", {"task-0000": evidence})
    _samples(run, 4, 0)
    report = report_difficulty(run, "deepseek41", "qwen9b")
    assert report["tasks"][0]["routing_proposal"] == "quarantine_or_unverified"
    assert report["models"]["deepseek41"]["eligible"]["planned_tasks"] == 0


def test_duplicate_sessions_cannot_be_counted_as_independent_samples(tmp_path):
    run = _run(tmp_path)
    _samples(run)
    root = run / "details"
    a = read(root / "attempts/task-0000__deepseek41__000.json")
    a["sample_index"] = 1
    write(root / "attempts/task-0000__deepseek41__001.json", a)
    report = report_difficulty(run, "deepseek41", "qwen9b")
    assert report["tasks"][0]["models"]["deepseek41"]["exceptions"] == {"duplicate_attempt_session": 1}


@pytest.mark.parametrize("kind,field,value,reason", [
    ("attempts", "task_id", "other-task", "attempt_identity_mismatch"),
    ("attempts", "solver", "other-solver", "attempt_identity_mismatch"),
    ("attempts", "sample_index", True, "attempt_identity_mismatch"),
    ("attempts", "requested_model", "other-model", "requested_model_mismatch"),
    ("judgments/grade", "task_id", "other-task", "judgment_identity_mismatch"),
    ("judgments/grade", "solver", "other-solver", "judgment_identity_mismatch"),
    ("judgments/grade", "sample_index", 7, "judgment_identity_mismatch"),
])
def test_artifact_identity_must_match_cohort_model_and_sample(tmp_path, kind, field, value, reason):
    run = _run(tmp_path)
    _samples(run)
    path = run / "details" / kind / "task-0000__deepseek41__000.json"
    record = read(path)
    record[field] = value
    write(path, record)
    report = report_difficulty(run, "deepseek41", "qwen9b")
    group = report["tasks"][0]["models"]["deepseek41"]
    assert not group["complete"] and group["exceptions"] == {reason: 1}
    assert group["bin"] is None


def test_model_drift_cannot_be_a_confirmed_teacher_success_rate(tmp_path):
    run = _run(tmp_path)
    plan = prepare_confirmation(run, "deepseek41", "qwen9b")
    _samples(run)
    path = run / "details/attempts/task-0000__deepseek41__005.json"
    record = read(path)
    record["steps"][0]["actual_model"] = "changed-model-version"
    write(path, record)
    report = report_difficulty(run, "deepseek41", "qwen9b", confirmation=plan)
    assert report["models"]["deepseek41"]["primary_metrics"] is None
    assert report["models"]["deepseek41"]["model_drift"]
    group = report["tasks"][0]["models"]["deepseek41"]
    assert group["model_identity_status"] == "mixed" and group["exceptions"] == {"model_drift": 1}


def test_cli_cannot_overwrite_registration_or_frozen_eval(tmp_path):
    run = _run(tmp_path)
    output = tmp_path / "registration.json"
    args = ["prepare", "--run-dir", str(run), "--teacher", "deepseek41", "--student", "qwen9b", "--output"]
    main([*args, str(output)])
    with pytest.raises(FileExistsError):
        main([*args, str(output)])
    with pytest.raises(SystemExit):
        main([*args, str(run / "registration.json")])


def test_query_quality_metadata_only_marks_missing_qualification_not_a_valid_hard_task():
    task = {"construction": {"difficulty_profile": {"target_pool": "hard_teacher"}}}
    metadata = _query_quality_metadata(task)
    assert not metadata["calibration_admission"]["eligible"]
    assert metadata["quality_acceptance"]["status"] == "unknown"
    assert metadata["difficulty_profile"]["target_pool"] == "hard_teacher"


@pytest.mark.parametrize("mutation", [None, "query", "opening", "time", "history", "messages"])
def test_raw_query_calibration_checks_actual_inputs_after_freeze(tmp_path, qualified_task, mutation):
    tasks = load_tasks([{"checkpoint": str(qualified_task), "committed_only": True}])
    task = tasks[0]
    # A matching qualification receipt alone is not an end-to-end admission.
    assert task["private"]["calibration_admission"]["eligible"] is False
    if mutation == "query":
        task["query"] += " Extra unqualified duty."
    elif mutation == "opening":
        task["initial_state"]["Counter"]["done"] = True
    elif mutation == "time":
        task["opening_time"] = "2027-01-01T00:00:00Z"
    elif mutation == "history":
        task["private"]["calibration_candidate"]["history"] = "Unqualified earlier instruction"
    elif mutation == "messages":
        task["messages"][-1]["content"] = "An unrelated unqualified user goal"
    output = tmp_path / "freeze"
    freeze_tasks(tasks, output)
    private = read(output / "private.json")["task-0000"]
    receipt = private["calibration_admission"]
    assert receipt["eligible"] is (mutation is None)
    assert receipt["input_status"] == ("verified" if mutation is None else "rejected")
    assert receipt["reasons"] == ([] if mutation is None else [
        "stale_public_messages" if mutation == "messages" else "stale_input_identity"])
    public = read(output / "tasks.json")[0]
    assert "calibration_candidate" not in public and "calibration_admission" not in public
    assert "calibration_candidate" not in private


def test_rl_format_cannot_bypass_unsafe_calibration_history(two_phase_task, tmp_path):
    import json
    from src.data.process_data import convert_to_slime_format
    from src.utils.query_sample import load_query_sample
    from src.eval.toolagent.evaluation.difficulty import _admission
    sample = load_query_sample(two_phase_task)
    turns = sample["scenarios"][0]["turns"]
    for index, turn in enumerate(turns):
        turn["best_task"]["construction"]["quality_acceptance"] = {
            "status": "waived" if index == 0 else "passed", "source": "review", "repair_count": 0,
            "reasons": ["naturalness"] if index == 0 else []}
    rows = convert_to_slime_format(sample)
    assert len(rows) == 2  # Existing RL policy stays unchanged.
    path = tmp_path / "rows.jsonl"
    path.write_text(json.dumps(rows[1]) + "\n")
    task = load_tasks([{"rl_jsonl": str(path)}])[0]
    assert not _admission(task["private"])["eligible"]
    assert _admission(task["private"])["reasons"] == ["unverified_oracle_or_task_quality"]


def test_insufficient_preplanned_sample_budget_is_rejected(tmp_path):
    run = _run(tmp_path, samples=4)
    with pytest.raises(ValueError, match="eight"):
        prepare_confirmation(run, "deepseek41", "qwen9b")


@pytest.mark.parametrize("mutation", [None, "tool_result", "tool_arguments", "missing_qualification", "missing_identity", "waiver"])
@pytest.mark.parametrize("selected_later_only", [False, True])
@pytest.mark.parametrize("across_scenarios", [False, True])
def test_calibration_authenticates_actual_prior_tool_history(
    two_phase_task, tmp_path, mutation, selected_later_only, across_scenarios,
):
    from src.gen.grade_gen.evidence import qualification_problem
    from src.utils.query_sample import load_query_sample

    sample = load_query_sample(two_phase_task)
    scenario = sample["scenarios"][0]
    previous, current = [turn["best_task"] for turn in scenario["turns"]]
    for task in (previous, current):
        task["construction"]["quality_acceptance"] = {
            "status": "passed", "source": "review", "repair_count": 0, "reasons": []}
    assert qualification_problem(previous) is None
    assert qualification_problem(current) is None
    if mutation == "tool_result":
        previous["reference"]["trajectory"][2]["tools"][0]["result"] = '{"done": false, "marker": "unqualified history"}'
    elif mutation == "tool_arguments":
        previous["reference"]["trajectory"][1]["tools"][0]["arguments"] = '{"changed": true}'
    elif mutation == "missing_qualification":
        previous["construction"].pop("qualification")
    elif mutation == "missing_identity":
        previous["construction"].pop("input_identity")
    elif mutation == "waiver":
        previous["construction"]["quality_acceptance"].update(status="waived", reasons=["naturalness"])
    if mutation in ("tool_result", "tool_arguments"):
        assert qualification_problem(previous) == "stale_evidence_sha256"
    # The current phase's own receipt does not authenticate its exposed earlier tool messages.
    assert qualification_problem(current) is None
    if across_scenarios:
        later = deepcopy(scenario)
        later["turns"] = [later["turns"][1]]
        scenario["turns"] = [scenario["turns"][0]]
        sample["scenarios"].append(later)
    raw = tmp_path / "history_sample.json"
    write(raw, sample)
    selector = {"checkpoint": str(raw), "committed_only": True}
    if selected_later_only:
        selector.update(scenario=1 if across_scenarios else 0, turn=0 if across_scenarios else 1)
    selected = load_tasks([selector])
    current_id = selected[-1]["id"]
    messages = deepcopy(selected[-1]["messages"])
    if mutation == "tool_result":
        assert any("unqualified history" in str(message["content"]) for message in messages)
    if selected_later_only:
        assert len(selected) == 1  # Unselected ancestors still participate in admission.
    assert selected[-1]["private"]["calibration_candidate"]["receipt_eligible"] is (mutation is None)
    output = tmp_path / "history_freeze"
    freeze_tasks(selected, output)
    receipt = read(output / "private.json")[current_id]["calibration_admission"]
    assert receipt["eligible"] is (mutation is None)
    if mutation is None:
        assert receipt["input_status"] == "verified"
    else:
        assert "unsafe_reference_history" in receipt["reasons"]
    # Diagnostic tasks keep their actual input; no history is silently removed to gain admission.
    assert read(output / "tasks.json")[-1]["messages"] == messages


@pytest.mark.parametrize("origin", ["unchanged", "unloadable", "forged"])
def test_v1_identity_keeps_original_provenance_across_freezes(qualified_task, tmp_path, origin):
    from pathlib import Path
    from src.data.process_data import convert_to_slime_format
    from src.eval.toolagent.core.tasks import make_manager
    from src.gen.grade_gen.evidence import candidate_input_identity, qualification_problem
    from src.gen.query_gen.query import render_turns
    from src.tools.tool_manager import ToolManager
    from src.utils.query_sample import load_query_sample

    sample = load_query_sample(qualified_task)
    turn = sample["scenarios"][0]["turns"][0]
    task = turn["best_task"]
    construction = task["construction"]
    manager = ToolManager(sample["environment_config_path"], builtin_config_path="", check_determinism=False)
    try:
        original_source = manager._servers["Counter"]["source_path"]
        source_code = manager._servers["Counter"]["source_code"]
        identity = candidate_input_identity(
            manager, opening=turn["init_state"], query=task["query"], spec=task["spec"],
            evidence=construction.get("evidence") or {}, tool_calls=construction.get("tool_calls") or [],
            history=render_turns([]), opening_time=turn["start_time"], active_envs=["Counter"], version=1,
        )
        construction["input_identity"] = identity
        construction["qualification"]["input_sha256"] = identity["digest"]
        assert qualification_problem(task) is None
        assert len(convert_to_slime_format(sample, tool_manager=manager)) == 1
    finally:
        manager.shutdown()
    if origin == "unloadable":
        # A provenance path is not an import source, even when it still exists on this host.
        path = Path(original_source)
        assert path.resolve().is_relative_to(tmp_path.resolve())
        path.write_text("raise AssertionError('must not import provenance source_path')\n")
    elif origin == "forged":
        registry = Path(sample["environment_config_path"])
        value = read(registry)
        value["environment_bindings"]["Counter"]["source_path"] = "/untrusted/other-origin.py"
        write(registry, value)
    raw = tmp_path / "legacy_v1_sample.json"
    write(raw, sample)
    frozen = None
    previous_output = None
    for round_index in range(2):
        selected = load_tasks([{"checkpoint": str(raw), "committed_only": True}])
        if frozen is not None:
            # Freeze an already-frozen binding again: retain its original origin, not the last snapshot path.
            selected[0]["registry_source"] = {
                env: {**info, "path": str(previous_output / info["path"])} for env, info in frozen.items()}
        output = tmp_path / f"v1_freeze_{round_index}"
        freeze_tasks(selected, output)
        receipt = read(output / "private.json")["task-0000"]["calibration_admission"]
        assert receipt["eligible"] is (origin != "forged")
        assert receipt["reasons"] == (["stale_input_identity"] if origin == "forged" else [])
        frozen = selected[0]["registry"]
        expected_origin = "/untrusted/other-origin.py" if origin == "forged" else original_source
        assert frozen["Counter"]["source_path"] == expected_origin
        replay = make_manager(selected[0], output)
        try:
            assert replay._servers["Counter"]["source_path"] == expected_origin
            assert replay._servers["Counter"]["source_code"] == source_code
            assert Path(replay._servers["Counter"]["path"]) == output / frozen["Counter"]["path"]
        finally:
            replay.shutdown()
        previous_output = output


def test_query_snapshot_hash_is_checked_before_import(qualified_task, tmp_path, monkeypatch):
    from unittest.mock import Mock
    import src.eval.toolagent.core.tasks as tasks_module

    selected = load_tasks([{"checkpoint": str(qualified_task), "committed_only": True}])
    snapshot = qualified_task / "envs" / "Counter.py"
    snapshot.write_bytes(snapshot.read_bytes() + b"\n# Changed after qualification.\n")
    factory = Mock(side_effect=AssertionError("Hash mismatch must be rejected before importing frozen code"))
    monkeypatch.setattr(tasks_module, "make_manager", factory)
    with pytest.raises(ValueError, match="Frozen environment hash mismatch: Counter"):
        freeze_tasks(selected, tmp_path / "tampered_freeze")
    factory.assert_not_called()
