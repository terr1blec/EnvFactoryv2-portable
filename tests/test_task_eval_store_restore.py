"""Offline task-local evidence restoration; every writable bundle lives in tmp_path."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
import math

import pytest

from src.eval.toolagent.core.storage import read, write
from src.eval.toolagent.core.task_eval_store import (
    index_task_bundles,
    load_bound_attempt,
    phase_eval_dir,
    phase_grade_allows_eval,
    rebuild_phase_eval_summary,
    resolve_task_binding,
    sync_attempt_to_task,
    sync_judgment_to_task,
    sync_run_to_task_dirs,
    task_fingerprints,
)
from src.grade.scanner import phase_input_sha256
from src.utils.hashing import sha256_json, sha256_text


@pytest.fixture
def bound(tmp_path):
    bundle = tmp_path / "tasks" / "bundle"
    source = b"# frozen environment; these tests never import or execute it\n"
    env_file = bundle / "envs" / "Test.py"
    env_file.parent.mkdir(parents=True)
    env_file.write_bytes(source)
    write(bundle / "lifecycle.json", {
        "id": "local-lifecycle",
        "environment_bindings": {"Test": {"path": "envs/Test.py", "sha256": sha256(source).hexdigest()}},
        "scenarios": [{"turns": ["phase_0"]}],
    })
    phase = bundle / "phase_0"
    phase.mkdir()
    (phase / "task.md").write_text("Complete the test task.\n", encoding="utf-8")
    (phase / "reward.py").write_text("# frozen grader\n", encoding="utf-8")
    write(phase / "task.json", {"task_id": "local-lifecycle", "phase": "phase_0",
                                "best_task": {"covered": ["p1"]}})
    write(phase / "state.json", {"initial_state": {"Test": {"done": False}}})
    write(phase / "construction.json", {"evidence": {"checked": True}})
    task = {
        "id": "task-0000", "messages": [{"role": "user", "content": "Complete the test task."}],
        "initial_state": {"Test": {"done": False}}, "registry": {"Test": {"sha256": sha256(source).hexdigest()}},
        "task_binding": {"task_dir": str(bundle), "lifecycle_id": "local-lifecycle", "phase": "phase_0"},
    }
    model = {"name": "fake", "model": "fake-model", "n_samples": 8, "concurrency": 1,
             "generation": {"temperature": 0.6}}
    runtime = {"max_interaction_turns": 12, "max_tool_response_length": 0}
    return task, model, runtime, phase


def attempt(task, model, sample=0, session="session-0", **changes):
    return {
        "task_id": task["id"], "solver": model["name"], "requested_model": model["model"],
        "sample_index": sample, "session_id": session, "status": "complete",
        "termination_reason": "assistant_final", "final_reply": "Done.", "steps": [{}],
        **changes,
    }


def judgment(task, model, sample=0, session="session-0", success=True, reward=1.0, **changes):
    return {
        "task_id": task["id"], "solver": model["name"], "sample_index": sample,
        "attempt_session_id": session, "status": "complete",
        "verdict": {"success": success, "task_issues": []},
        "grade_report": {"reward": reward, "shaped_reward": 0.95, "error": "",
                         "delivery": {"passed": True, "evidence": {"matched_rows": 2}}},
        **changes,
    }


def grade_receipt(phase):
    return {"input_sha256": phase_input_sha256(phase),
            "grade_fcn_sha256": sha256((phase / "reward.py").read_bytes()).hexdigest(),
            "decision": {"status": "passed", "eval_grade_safe": True}}


def test_missing_and_ignored_grade_modes(bound):
    phase = bound[3]
    assert phase_grade_allows_eval(phase) == (True, "ungraded")
    assert phase_grade_allows_eval(phase, require_grade=True) == (False, "missing_grade")
    assert phase_grade_allows_eval(phase, ignore_grade=True) == (True, "ignored")
    with pytest.raises(ValueError, match="cannot both"):
        phase_grade_allows_eval(phase, require_grade=True, ignore_grade=True)


@pytest.mark.parametrize("damage", [None, "missing_input", "missing_source", "stale_input", "stale_source"])
def test_strict_grade_requires_both_fresh_hashes(bound, damage):
    phase = bound[3]
    receipt = grade_receipt(phase)
    assert receipt["input_sha256"]
    if damage == "missing_input":
        receipt.pop("input_sha256")
    elif damage == "missing_source":
        receipt.pop("grade_fcn_sha256")
    elif damage == "stale_input":
        receipt["input_sha256"] = "0" * 64
    elif damage == "stale_source":
        receipt["grade_fcn_sha256"] = "0" * 64
    write(phase / "grade.json", receipt)
    assert phase_grade_allows_eval(phase, require_grade=True) == (
        (True, "passed") if damage is None else (False, "stale_grade"))


@pytest.mark.parametrize("safe", ["missing", None, False, 0, 1, "false", True])
def test_strict_grade_needs_literal_true_and_default_keeps_legacy_exclusion_semantics(bound, safe):
    phase = bound[3]
    receipt = grade_receipt(phase)
    if safe == "missing":
        receipt["decision"].pop("eval_grade_safe")
    else:
        receipt["decision"]["eval_grade_safe"] = safe
    write(phase / "grade.json", receipt)
    assert phase_grade_allows_eval(phase, require_grade=True)[0] is (safe is True)
    assert phase_grade_allows_eval(phase)[0] is (safe is not False)


@pytest.mark.parametrize("receipt", [[], None, "passed", {"decision": []}, {"decision": "passed"}])
@pytest.mark.parametrize("strict", [False, True])
def test_malformed_grade_receipts_fail_closed(bound, receipt, strict):
    phase = bound[3]
    write(phase / "grade.json", receipt)
    assert phase_grade_allows_eval(phase, require_grade=strict) == (False, "corrupt_grade")


@pytest.mark.parametrize("changed_file", ["task.md", "task.json", "state.json", "construction.json", "reward.py", "envs/Test.py"])
def test_actual_frozen_inputs_invalidate_strict_grade_without_touching_receipt(bound, changed_file):
    phase = bound[3]
    receipt = grade_receipt(phase)
    write(phase / "grade.json", receipt)
    assert phase_grade_allows_eval(phase, require_grade=True) == (True, "passed")
    path = phase.parent / changed_file if changed_file.startswith("envs/") else phase / changed_file
    path.write_bytes(path.read_bytes() + b"\n ")
    allowed, reason = phase_grade_allows_eval(phase, require_grade=True)
    assert not allowed and reason in {"stale_grade", "invalid_grade_inputs"}
    assert read(phase / "grade.json") == receipt


def test_eval_records_never_modify_grade_input_identity(bound):
    task, model, runtime, phase = bound
    original = phase_input_sha256(phase)
    sync_attempt_to_task(task, attempt(task, model), model=model, runtime=runtime)
    sync_judgment_to_task(task, judgment(task, model), "grade")
    assert phase_input_sha256(phase) == original


def test_default_stale_grade_is_hint_not_strict_admission_and_precheck_is_not_pass(bound):
    phase = bound[3]
    receipt = grade_receipt(phase)
    receipt["input_sha256"] = "0" * 64
    receipt["decision"]["status"] = "excluded"
    write(phase / "grade.json", receipt)
    assert phase_grade_allows_eval(phase) == (True, "stale_grade")
    receipt = grade_receipt(phase)
    receipt["decision"]["status"] = "prechecked"
    write(phase / "grade.json", receipt)
    assert phase_grade_allows_eval(phase) == (True, "prechecked")
    assert phase_grade_allows_eval(phase, require_grade=True) == (False, "grade_prechecked")


def test_legacy_fingerprint_hashes_are_byte_compatible_and_grader_is_private(bound):
    task, _, _, phase = bound
    expected = {
        "prompt_sha256": sha256_json(task["messages"]),
        "initial_state_sha256": sha256_json(task["initial_state"]),
        "grade_fcn_sha256": sha256_text((phase / "reward.py").read_text()),
        "env_sha256": {"Test": task["registry"]["Test"]["sha256"]},
    }
    assert task_fingerprints(task) == expected
    assert task_fingerprints({**task, "schema_exporter_version": 1}) == expected
    assert task_fingerprints(task, {"training_metadata": {"grade_fcn": "new grader"}})["grade_fcn_sha256"] == sha256_text("new grader")


@pytest.mark.parametrize("version", [1, 2, 3])
def test_schema_exporter_versions_segregate_cache_but_allow_unmarked_legacy(bound, version):
    task, model, runtime, phase = bound
    selected = {**task, "schema_exporter_version": version}
    sync_attempt_to_task(selected, attempt(task, model), model=model, runtime=runtime)
    assert load_bound_attempt(selected, model, 0, runtime=runtime)["session_id"] == "session-0"
    for other in (1, 2, 3):
        cached = load_bound_attempt({**task, "schema_exporter_version": other}, model, 0, runtime=runtime)
        assert (cached is not None) is (other == version)
    assert (load_bound_attempt(task, model, 0, runtime=runtime) is not None) is (version == 1)
    saved = read(phase / "eval/attempts/fake__000.json")
    assert saved["task_fingerprints"].get("schema_exporter_version", 1) == version


@pytest.mark.parametrize("change", ["model", "generation", "runtime", "prompt", "opening", "env"])
def test_cache_uses_attempt_own_identity_not_newer_solver_sidecar(bound, change):
    task, model, runtime, phase = bound
    sync_attempt_to_task(task, attempt(task, model), model=model, runtime=runtime)
    selected, solver, settings = deepcopy(task), deepcopy(model), deepcopy(runtime)
    if change == "model":
        solver["model"] = "other-model"
    elif change == "generation":
        solver["generation"]["temperature"] = 0.1
    elif change == "runtime":
        settings["max_interaction_turns"] = 20
    elif change == "prompt":
        selected["messages"][0]["content"] = "Unreviewed prompt"
    elif change == "opening":
        selected["initial_state"]["Test"]["done"] = True
    elif change == "env":
        selected["registry"]["Test"]["sha256"] = "0" * 64
    write(phase / "eval/solvers/fake.json", task_fingerprints(selected))
    assert load_bound_attempt(selected, solver, 0, runtime=settings) is None


def test_cache_rebases_task_id_and_reuses_rollout_after_grader_or_scheduling_change(bound):
    task, model, runtime, _ = bound
    sync_attempt_to_task(task, attempt(task, model), model=model, runtime=runtime)
    reused = load_bound_attempt({**task, "id": "task-9999"}, {**model, "n_samples": 16, "concurrency": 4},
                                0, runtime=runtime, private={"grade_fcn": "new grader"})
    assert reused["task_id"] == "task-9999" and reused["session_id"] == "session-0"


@pytest.mark.parametrize("bad", [[], {}, {"status": "complete", "session_id": "no-fingerprint"}])
def test_cache_rejects_hashless_or_malformed_saved_attempt(bound, bad):
    task, model, runtime, phase = bound
    write(phase / "eval/attempts/fake__000.json", bad)
    assert load_bound_attempt(task, model, 0, runtime=runtime) is None


@pytest.mark.parametrize("change", [{"session_id": "new-session"}, {"final_reply": "Reparsed final reply"}])
def test_new_or_reparsed_attempt_archives_old_judgment_and_stale_summaries(bound, change):
    task, model, runtime, phase = bound
    original = attempt(task, model)
    sync_attempt_to_task(task, original, model=model, runtime=runtime)
    old = judgment(task, model)
    sync_judgment_to_task(task, old, "grade")
    write(phase / "eval/solvers/fake.json", {"complete": True})
    write(phase / "eval/summary.json", {"solvers": {"fake": {"complete": True}}})
    sync_attempt_to_task(task, {**original, **change}, model=model, runtime=runtime)
    assert not (phase / "eval/summary.json").exists()
    assert not (phase / "eval/solvers/fake.json").exists()
    assert not (phase / "eval/judgments/grade/fake__000.json").exists()
    assert read(phase / "eval/judgments/grade/history/fake__000/0000.json") == old


def test_idempotent_sync_and_task_id_rebase_keep_current_judgment(bound):
    task, model, runtime, phase = bound
    original = attempt(task, model)
    sync_attempt_to_task(task, original, model=model, runtime=runtime)
    saved = judgment(task, model)
    sync_judgment_to_task(task, saved, "grade")
    sync_attempt_to_task(task, original, model=model, runtime=runtime)
    sync_attempt_to_task({**task, "id": "new-task-id"}, {**original, "task_id": "new-task-id"}, model=model, runtime=runtime)
    assert read(phase / "eval/judgments/grade/fake__000.json") == saved


def test_judgments_reject_stale_sessions_and_rejudgments_preserve_shaped_delivery(bound):
    task, model, runtime, phase = bound
    sync_attempt_to_task(task, attempt(task, model), model=model, runtime=runtime)
    original = judgment(task, model)
    assert sync_judgment_to_task(task, original, "grade")
    changed = judgment(task, model, success=False, reward=0.5)
    assert sync_judgment_to_task(task, changed, "grade")
    assert sync_judgment_to_task(task, judgment(task, model, session="stale"), "grade") is None
    assert read(phase / "eval/judgments/grade/fake__000.json") == changed
    assert read(phase / "eval/judgments/grade/history/fake__000/0000.json") == original
    assert sync_judgment_to_task({**task, "messages": []}, changed, "grade") is None


def populate_run(records, task, model, rewards, judge_id="review_grade"):
    for index, reward in enumerate(rewards):
        session = f"sample-{index}"
        stem = f'{task["id"]}__{model["name"]}__{index:03d}.json'
        write(records / "attempts" / stem, attempt(task, model, index, session))
        write(records / "judgments" / judge_id / stem, judgment(task, model, index, session, reward == 1.0, reward))
    return {"config": {"solvers": [model], "runtime": {"max_interaction_turns": 12, "max_tool_response_length": 0},
                       "judge_modes": ["grade"]}}


def test_summary_pass_1_4_8_raw_rewards_and_clean_sft_planned_denominator(bound, tmp_path):
    task, model, _, phase = bound
    records = tmp_path / "run"
    rewards = [1.0, 0.0, 0.25, 1.0, 0.5, 0.0, 0.75, 0.0]
    manifest = populate_run(records, task, model, rewards)
    source_judgment = records / "judgments/review_grade/task-0000__fake__000.json"
    original = read(source_judgment)
    write(records / "judgments/grade/task-0000__fake__000.json", judgment(task, model, session="sample-0", reward=0.01))
    result = sync_run_to_task_dirs(records, manifest, [task], judge_ids={"grade": "review_grade"})
    assert result["bound_phases"] == 1 and result["bound_task_dirs"] == 1
    info = read(phase / "eval/solvers/fake.json")
    assert info["complete"] and info["valid_judgments"] == 8 and info["successes"] == 2
    assert info["success_rate"] == 0.25
    assert info["pass_at_k"] == {"1": 0.25, "4": 1 - math.comb(6, 4) / math.comb(8, 4), "8": 1.0}
    assert info["mean_grade_reward"] == sum(rewards) / 8
    assert info["reward_std"] == round(math.sqrt(sum((x - sum(rewards) / 8) ** 2 for x in rewards) / 8), 6)
    assert info["min_grade_reward"] == 0.0 and info["max_grade_reward"] == 1.0
    assert info["clean_passing_samples"] == [0, 3]
    assert read(phase / "eval/judgments/review_grade/fake__000.json") == original
    assert read(source_judgment) == original  # Binding never regrades or mutates source evidence.
    summary = read(phase / "eval/summary.json")
    assert summary["solvers"]["fake"]["pass_at_k"] == info["pass_at_k"]
    assert summary["routing"]["rl_eligible"] and summary["routing"]["sft_eligible"]


@pytest.mark.parametrize("invalid", ["missing", "session", "status", "task_issue"])
def test_incomplete_groups_do_not_report_rate_pass_k_or_full_reward(bound, tmp_path, invalid):
    task, model, _, phase = bound
    records = tmp_path / "run"
    manifest = populate_run(records, task, model, [1.0] * 7)
    # The missing eighth sample cannot be replaced by an earlier task-local attempt.
    sync_attempt_to_task(task, attempt(task, model, 7, "local-only"), model=model, runtime=manifest["config"]["runtime"])
    if invalid != "missing":
        stem = "task-0000__fake__007.json"
        write(records / "attempts" / stem, attempt(task, model, 7, "sample-7"))
        j = judgment(task, model, 7, "sample-7")
        if invalid == "session":
            j["attempt_session_id"] = "old"
        elif invalid == "status":
            j["status"] = "error"
        else:
            j["verdict"]["task_issues"] = ["ambiguous"]
        write(records / "judgments/review_grade" / stem, j)
    sync_run_to_task_dirs(records, manifest, [task], judge_ids={"grade": "review_grade"})
    info = read(phase / "eval/solvers/fake.json")
    assert not info["complete"] and info["valid_judgments"] == 7
    assert info["success_rate"] is None and info["pass_at_k"] == {}
    assert info["mean_grade_reward"] is None and info["reward_std"] is None
    assert read(phase / "eval/summary.json")["routing"]["status"] == "incomplete"


def test_already_bound_stale_run_evidence_is_not_relabelled_with_current_fingerprints(bound, tmp_path):
    task, model, runtime, phase = bound
    records = tmp_path / "run"
    model = {**model, "n_samples": 1}
    manifest = populate_run(records, task, model, [1.0])
    path = records / "attempts/task-0000__fake__000.json"
    old = read(path)
    old["task_fingerprints"] = {**task_fingerprints(task), "prompt_sha256": "0" * 64}
    write(path, old)
    sync_run_to_task_dirs(records, manifest, [task], judge_ids={"grade": "review_grade"})
    assert read(path) == old
    assert not (phase / "eval/attempts/fake__000.json").exists()
    assert not read(phase / "eval/solvers/fake.json")["complete"]


@pytest.mark.parametrize("version", [1, 2, 3])
def test_summary_filters_other_prompt_grader_and_exporter_version_and_missing_roles(bound, version):
    task, _, _, phase = bound
    selected = {**task, "schema_exporter_version": version}
    fps = task_fingerprints(selected)
    base = {**fps, "complete": True, "success_rate": 1.0, "mean_grade_reward": 1.0, "clean_passing_samples": [0]}
    write(phase / "eval/solvers/teacher.json", base)
    write(phase / "eval/solvers/student.json", {**base, "prompt_sha256": "old"})
    write(phase / "eval/solvers/old_grader.json", {**base, "grade_fcn_sha256": "old"})
    write(phase / "eval/solvers/other_schema.json", {**base, "schema_exporter_version": 2 if version == 1 else 1})
    write(phase / "eval/solvers/malformed.json", [])
    summary = rebuild_phase_eval_summary(phase, fingerprints=fps, student_solver="student", teacher_solver="teacher")
    assert set(summary["solvers"]) == {"teacher"}
    assert summary["routing"]["status"] == "incomplete"
    assert not summary["routing"]["rl_eligible"] and not summary["routing"]["sft_eligible"]


def test_binding_resolves_task_dirs_index_and_dataset_identity(bound):
    task, _, _, phase = bound
    index = index_task_bundles([phase.parent.parent])
    assert index == {"local-lifecycle": phase.parent}
    from_dataset = {"source": {"dataset_id": "local-lifecycle:p1"}}
    assert resolve_task_binding(from_dataset, task_index=index) == task["task_binding"]
    from_checkpoint = {"source": {"checkpoint": str(phase.parent.parent / "external.json"),
                                  "lifecycle_id": "local-lifecycle", "phase_id": "p1"}}
    assert resolve_task_binding(from_checkpoint, task_index=index) == task["task_binding"]
    assert resolve_task_binding(from_checkpoint) is None
    assert resolve_task_binding({"source": {"task_dir": str(phase)}}) == task["task_binding"]
    assert resolve_task_binding(task) == task["task_binding"]


@pytest.mark.parametrize("path_kind", ["traversal", "symlink"])
def test_binding_skips_phase_paths_outside_the_bundle(bound, path_kind):
    _, _, _, phase = bound
    bundle = phase.parent
    outside = bundle.parent / "outside"
    write(outside / "task.json", {"best_task": {"covered": ["outside"]}})
    name = "../outside" if path_kind == "traversal" else "phase_99"
    if path_kind == "symlink":
        (bundle / name).symlink_to(outside, target_is_directory=True)
    header = bundle / "lifecycle.json"
    metadata = read(header)
    metadata["scenarios"][0]["turns"].insert(0, name)
    write(header, metadata)

    assert resolve_task_binding({"source": {"checkpoint": str(bundle), "turn": 0}}) is None
    assert resolve_task_binding({"source": {"dataset_id": "local-lifecycle:outside"}},
                                task_index={"local-lifecycle": bundle}) is None


@pytest.mark.parametrize("phase_name", ["../outside", "/absolute", "..", ".", "bad/name"])
def test_phase_paths_reject_traversal_before_writes(bound, phase_name):
    task = bound[0]
    with pytest.raises(ValueError):
        phase_eval_dir({**task["task_binding"], "phase": phase_name})


def test_phase_paths_reject_external_symlinks(bound, tmp_path):
    task, _, _, phase = bound
    external = tmp_path / "outside"
    external.mkdir()
    (phase / "eval").symlink_to(external, target_is_directory=True)
    with pytest.raises(ValueError, match="Escaping"):
        phase_eval_dir(task["task_binding"])
    assert not list(external.iterdir())


def test_parallel_run_sync_keeps_attempt_judgment_and_summary_sessions_consistent(bound, tmp_path):
    task, model, _, phase = bound
    model = {**model, "n_samples": 2}
    runs = []
    for index in range(4):
        records = tmp_path / f"run-{index}"
        manifest = populate_run(records, task, model, [1.0, 1.0])
        for sample in range(2):
            stem = f"task-0000__fake__{sample:03d}.json"
            a_path = records / "attempts" / stem
            j_path = records / "judgments/review_grade" / stem
            write(a_path, {**read(a_path), "session_id": f"run-{index}-{sample}"})
            write(j_path, {**read(j_path), "attempt_session_id": f"run-{index}-{sample}"})
        runs.append(records)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda records: sync_run_to_task_dirs(
            records, manifest, [task], judge_ids={"grade": "review_grade"}), runs))
    assert all(result["bound_phases"] == 1 for result in results)
    info = read(phase / "eval/solvers/fake.json")
    assert info["complete"]
    for sample in info["samples"]:
        stem = f'fake__{sample["sample_index"]:03d}.json'
        a = read(phase / "eval/attempts" / stem)
        j = read(phase / "eval/judgments/review_grade" / stem)
        assert sample["session_id"] == a["session_id"] == j["attempt_session_id"]


@pytest.mark.parametrize("change", [{"session_id": "new-session"}, {"final_reply": "Offline reparse"}])
def test_bind_new_run_without_judgments_invalidates_previous_local_evidence(bound, tmp_path, change):
    task, model, runtime, phase = bound
    model = {**model, "n_samples": 1}
    original = attempt(task, model)
    sync_attempt_to_task(task, original, model=model, runtime=runtime)
    old_j = judgment(task, model)
    sync_judgment_to_task(task, old_j, "grade")
    write(phase / "eval/solvers/fake.json", {"complete": True})
    write(phase / "eval/summary.json", {"routing": {"status": "complete"}})
    records = tmp_path / "new-run"
    write(records / "attempts/task-0000__fake__000.json", {**original, **change})
    manifest = {"config": {"solvers": [model], "runtime": runtime, "judge_modes": ["grade"]}}
    sync_run_to_task_dirs(records, manifest, [task])
    assert not (phase / "eval/judgments/grade/fake__000.json").exists()
    assert read(phase / "eval/judgments/grade/history/fake__000/0000.json") == old_j
    info = read(phase / "eval/solvers/fake.json")
    assert not info["complete"] and info["valid_judgments"] == 0
    assert info["success_rate"] is None and info["pass_at_k"] == {}
    assert read(phase / "eval/summary.json")["routing"]["status"] == "incomplete"


@pytest.mark.parametrize("success", [None, 0, 1, "false", "true"])
def test_non_boolean_verdicts_are_not_valid_judgments(bound, tmp_path, success):
    task, model, _, phase = bound
    model = {**model, "n_samples": 1}
    records = tmp_path / "run"
    manifest = populate_run(records, task, model, [1.0])
    path = records / "judgments/review_grade/task-0000__fake__000.json"
    j = read(path)
    j["verdict"]["success"] = success
    write(path, j)
    sync_run_to_task_dirs(records, manifest, [task], judge_ids={"grade": "review_grade"})
    info = read(phase / "eval/solvers/fake.json")
    assert not info["complete"] and info["valid_judgments"] == 0
    assert info["success_rate"] is None and info["pass_at_k"] == {}


def test_complete_grade_with_report_error_is_not_a_valid_judgment(bound, tmp_path):
    task, model, _, phase = bound
    model = {**model, "n_samples": 1}
    records = tmp_path / "run"
    manifest = populate_run(records, task, model, [1.0])
    path = records / "judgments/review_grade/task-0000__fake__000.json"
    j = read(path)
    j["grade_report"]["error"] = "Invalid grader output"
    write(path, j)
    sync_run_to_task_dirs(records, manifest, [task], judge_ids={"grade": "review_grade"})
    info = read(phase / "eval/solvers/fake.json")
    assert not info["complete"] and info["valid_judgments"] == 0
    assert info["mean_grade_reward"] is None and info["pass_at_k"] == {}


@pytest.mark.parametrize("reward", [True, float("nan"), float("inf")])
def test_invalid_numeric_rewards_are_not_aggregated(bound, tmp_path, reward):
    task, model, _, phase = bound
    model = {**model, "n_samples": 1}
    records = tmp_path / "run"
    manifest = populate_run(records, task, model, [1.0])
    path = records / "judgments/review_grade/task-0000__fake__000.json"
    j = read(path)
    j["grade_report"]["reward"] = reward
    write(path, j)
    sync_run_to_task_dirs(records, manifest, [task], judge_ids={"grade": "review_grade"})
    assert read(phase / "eval/solvers/fake.json")["mean_grade_reward"] is None
