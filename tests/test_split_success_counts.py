"""Count-based routing must not regress to mean rewards or trust inconsistent caches."""
import hashlib
import json

import pytest

from test_split_training_multi import (
    split, _baseline, _load, _save_split_evidence, _set_split_successes, InlineExecutor,
)
from test_export_rows import qualified_task, evaluated_task
from test_multi_teacher_selection import _set_passing, _write_attempt


def _run_cli(monkeypatch, root, output, *options):
    """Run real CLI publication/replay synchronously with explicit test paths."""
    monkeypatch.setattr(split, "ProcessPoolExecutor", InlineExecutor)
    monkeypatch.setattr("sys.argv", ["split", "--task-root", str(root), "--output-dir", str(output), *options])
    split.main()


def _info(successes=4):
    return {
        "complete": True, "n_samples": 8, "complete_attempts": 8, "valid_judgments": 8,
        "successes": successes, "success_rate": successes / 8,
        "mean_grade_reward": .375, "clean_passing_samples": [],
        "samples": [{"sample_index": i, "session_id": f"session-{i}", "status": "complete",
                     "success": i < successes, "clean_for_sft": False} for i in range(8)],
    }


def test_historical_bound_cache_without_session_ids_is_accepted():
    # Shape observed in 20261016_eco443_0000/phase_0/eval/solvers/qwen9b.json:
    # successes at indices 3 and 7; historical caches have no sample session_id.
    info = _info(2)
    info["clean_passing_samples"] = [3, 7]
    for row in info["samples"]:
        row.pop("session_id")
        row.update(success=row["sample_index"] in (3, 7), clean_for_sft=row["sample_index"] in (3, 7))
    before = json.dumps(info, sort_keys=True)
    assert split._solver_success_count(info, "qwen9b") == 2
    assert json.dumps(info, sort_keys=True) == before
    assert all("session_id" not in row for row in info["samples"])


@pytest.mark.parametrize("mutation", ["one_missing", "only_one_present", "all_null", "one_null", "duplicate"])
def test_optional_sessions_must_be_complete_and_valid_when_provided(mutation):
    info = _info()
    if mutation == "one_missing":
        info["samples"][0].pop("session_id")
    elif mutation == "only_one_present":
        for row in info["samples"][1:]:
            row.pop("session_id")
    elif mutation == "all_null":
        for row in info["samples"]:
            row["session_id"] = None
    elif mutation == "one_null":
        info["samples"][0]["session_id"] = None
    else:
        info["samples"][0]["session_id"] = "session-1"
    with pytest.raises(ValueError, match="sample session"):
        split._solver_success_count(info, "qwen9b")


@pytest.mark.parametrize("student", range(9))
@pytest.mark.parametrize("teacher", range(9))
def test_every_count_pair(student, teacher):
    expected = "sft" if (student == 0 and teacher > 0) or student in (6, 7, 8) else "rl"
    assert split.success_count_split(student, teacher) == expected


@pytest.mark.parametrize("count", range(9))
def test_valid_solver_success_counts(count):
    assert split._solver_success_count(_info(count), "student") == count


@pytest.mark.parametrize("count", [None, True, False, -1, 9, 1.0, "6", float("nan"), float("inf")])
@pytest.mark.parametrize("role", ["student", "teacher"])
def test_invalid_success_counts_fail_closed(count, role):
    args = {"student_successes": 0, "teacher_successes": 0, f"{role}_successes": count}
    with pytest.raises(ValueError, match="successes"):
        split.success_count_split(**args)


@pytest.mark.parametrize("samples", [None, True, 0, 7, 9, 8.0, "8", float("nan")])
@pytest.mark.parametrize("role", ["student", "teacher"])
def test_denominator_must_be_integer_eight(samples, role):
    with pytest.raises(ValueError, match="n_samples"):
        split.success_count_split(0, 0, **{f"{role}_samples": samples})


@pytest.mark.parametrize("field,value", [
    ("n_samples", 7), ("n_samples", True), ("n_samples", 8.0),
    ("complete", 1), ("complete_attempts", True), ("complete_attempts", 8.0),
    ("valid_judgments", 7), ("valid_judgments", 8.0),
    ("successes", True), ("successes", 4.0), ("successes", float("nan")), ("successes", 9),
    ("success_rate", None), ("success_rate", True), ("success_rate", float("nan")),
    ("success_rate", float("inf")), ("success_rate", .625), ("samples", []),
    ("clean_passing_samples", [False]), ("clean_passing_samples", [7]),
    ("clean_passing_samples", [0, 0]), ("clean_passing_samples", [0]),
])
def test_invalid_metadata_aggregates_are_rejected(field, value):
    info = _info()
    info[field] = value
    with pytest.raises(ValueError):
        split._solver_success_count(info, "qwen9b")


@pytest.mark.parametrize("field", ["successes", "success_rate", "samples", "n_samples", "clean_passing_samples"])
def test_missing_metadata_fails_closed(field):
    info = _info()
    info.pop(field)
    with pytest.raises(ValueError):
        split._solver_success_count(info, "qwen9b")


@pytest.mark.parametrize("field,value", [
    ("sample_index", True), ("sample_index", 1), ("sample_index", 8),
    ("session_id", ""), ("session_id", "session-1"), ("status", "pending"),
    ("success", 1), ("success", None), ("success", False), ("clean_for_sft", True),
    ("clean_for_sft", 0),
])
def test_sample_verdict_and_cache_consistency(field, value):
    info = _info()
    info["samples"][0][field] = value
    with pytest.raises(ValueError):
        split._solver_success_count(info, "qwen9b")


@pytest.mark.parametrize("student,teacher,expected", [
    (0, 0, "rl"), (0, 1, "sft"), (1, 8, "rl"), (2, 0, "rl"), (3, 8, "rl"),
    (4, 8, "rl"), (5, 8, "rl"), (6, 0, "sft"), (7, 0, "sft"), (8, 0, "sft"),
])
def test_process_phase_routes_counts_not_mean_rewards(qualified_task, student, teacher, expected):
    folder = qualified_task / "phase_0"
    # Deliberately put rewards in the old policy's opposite bucket.
    reward = .5 if expected == "sft" else 0.
    _save_split_evidence(folder, student_reward=reward, teacher_reward=reward,
                         student_successes=student, teacher_successes=teacher)
    record, rows = split.process_phase((str(folder), "qwen9b", "deepseek41", .2, .8))
    assert record["split"] == expected and len(rows) == 1
    for role, count in (("student", student), ("teacher", teacher)):
        assert record[f"{role}_successes"] == count
        assert record[f"{role}_success_rate"] == count / 8
        assert record[f"{role}_samples"] == 8
    metadata = rows[0]["metadata"]["reward_split"]
    assert metadata["metric"] == "successes"
    assert metadata["split_policy"] == split.SUCCESS_COUNT_POLICY
    assert metadata["split"] == expected
    assert metadata["student_reward"] == reward
    assert "rl_min" not in metadata and "rl_max" not in metadata


@pytest.mark.parametrize("role", ["qwen9b", "deepseek41"])
@pytest.mark.parametrize("mutation", ["denominator", "rate", "count", "samples", "stale"])
def test_process_phase_rejects_invalid_metadata_before_export(qualified_task, monkeypatch, role, mutation):
    folder = qualified_task / "phase_0"
    _save_split_evidence(folder)
    path = folder / "eval/solvers" / f"{role}.json"
    info = json.loads(path.read_bytes())
    if mutation == "denominator":
        info.update(n_samples=7, complete_attempts=7, valid_judgments=7)
    elif mutation == "rate":
        info["success_rate"] = float("nan")
    elif mutation == "count":
        info["successes"] = True
    elif mutation == "samples":
        info["samples"][0]["success"] = not info["samples"][0]["success"]
    else:
        info["prompt_sha256"] = "stale"
    path.write_text(json.dumps(info))
    def forbidden(*args, **kwargs):
        raise AssertionError("invalid evaluation must not reach row export")
    monkeypatch.setattr(split.export, "convert_to_slime_format", forbidden)
    monkeypatch.setattr(split.export, "convert_to_swift_format", forbidden)
    with pytest.raises(ValueError):
        split.process_phase((str(folder), "qwen9b", "deepseek41", .2, .8))


def test_old_manifest_requires_explicit_legacy_policy(tmp_path):
    path, root, baseline = _baseline(tmp_path)
    baseline["policy"] = split.split_policy_metadata("qwen9b", "deepseek41", split_policy="legacy-reward")
    path.write_text(json.dumps(baseline))
    with pytest.raises(ValueError, match="policy mismatch"):
        _load(path, root)
    assert split.load_split_manifest(path, [str(root)], student="qwen9b", teacher="deepseek41",
                                     split_policy="legacy-reward") == baseline


@pytest.mark.parametrize("field,value", [
    ("student_successes", True), ("student_successes", 1), ("student_success_rate", float("nan")),
    ("teacher_samples", 7), ("split", "excluded_both_zero"), ("split", "rl"),
])
def test_manifest_rejects_invalid_counts_and_routing(tmp_path, field, value):
    path, root, baseline = _baseline(tmp_path)
    baseline["phases"][0][field] = value
    path.write_text(json.dumps(baseline))
    with pytest.raises(ValueError):
        _load(path, root)


@pytest.mark.parametrize("field,value", [("n_samples", 8.0), ("rl_min", .2)])
def test_manifest_rejects_mislabelled_policy(tmp_path, field, value):
    path, root, baseline = _baseline(tmp_path)
    baseline["policy"][field] = value
    path.write_text(json.dumps(baseline))
    with pytest.raises(ValueError, match="policy mismatch"):
        _load(path, root)


@pytest.mark.parametrize("args", [["--rl-min", ".2"], ["--rl-max", ".8"], ["--split-policy", "legacy-reward"]])
def test_cli_rejects_implicit_or_nonreplay_legacy_options(monkeypatch, args):
    monkeypatch.setattr("sys.argv", ["split", *args])
    with pytest.raises(SystemExit) as error:
        split.main()
    assert error.value.code == 2


def test_cli_help_explains_new_default_and_double_zero(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["split", "--help"])
    with pytest.raises(SystemExit) as error:
        split.main()
    assert error.value.code == 0
    help_text = capsys.readouterr().out
    assert "success-count-v1" in help_text and "double-zero" in help_text and "6/8" in help_text


def test_explicit_legacy_process_preserves_old_reward_metadata(qualified_task):
    folder = qualified_task / "phase_0"
    _save_split_evidence(folder, student_reward=.5, student_successes=8)
    record, rows = split.process_phase((str(folder), "qwen9b", "deepseek41", .2, .8,
                                        "single", "auto", "legacy-reward"))
    assert record["split"] == "rl" and "student_successes" not in record
    assert rows[0]["metadata"]["reward_split"] == {
        "student_solver": "qwen9b", "teacher_solver": "deepseek41",
        "student_reward": .5, "teacher_reward": 1., "rl_min": .2, "rl_max": .8,
    }


def test_cli_new_manifest_roundtrip_keeps_double_zero_rl_bytes(qualified_task, tmp_path, monkeypatch):
    folder = qualified_task / "phase_0"
    _save_split_evidence(folder, student_reward=.8, teacher_reward=.8,
                         student_successes=0, teacher_successes=0)
    original, replay = tmp_path / "count-original", tmp_path / "count-replay"
    _run_cli(monkeypatch, folder / "task.json", original)
    manifest = json.loads((original / "manifest.json").read_bytes())
    assert manifest["counts"] == {"rl": 1}
    assert manifest["policy"]["metric"] == "successes"
    assert "rl_min" not in manifest["policy"]
    assert manifest["phases"][0]["student_successes"] == 0
    _run_cli(monkeypatch, folder / "task.json", replay, "--split-manifest", str(original / "manifest.json"))
    assert (original / "rl/train.jsonl").read_bytes() == (replay / "rl/train.jsonl").read_bytes()


def test_cli_replay_refuses_count_drift_without_reward_change(qualified_task, tmp_path, monkeypatch):
    folder = qualified_task / "phase_0"
    _save_split_evidence(folder, student_successes=4)
    original, replay = tmp_path / "drift-original", tmp_path / "drift-replay"
    _run_cli(monkeypatch, folder / "task.json", original)
    _save_split_evidence(folder, student_successes=5)
    with pytest.raises(ValueError, match="Fixed split drift.*student_successes"):
        _run_cli(monkeypatch, folder / "task.json", replay, "--split-manifest", str(original / "manifest.json"))
    assert not replay.exists()
    assert not list(tmp_path.glob(".drift-replay-*"))


def test_cli_explicit_legacy_manifest_replay_preserves_rl_bytes(qualified_task, tmp_path, monkeypatch):
    folder = qualified_task / "phase_0"
    _save_split_evidence(folder, student_successes=8)
    record, rows = split.process_phase((str(folder), "qwen9b", "deepseek41", .2, .8,
                                        "single", "auto", "legacy-reward"))
    split.export.bundle_environments(rows, tmp_path / "legacy-baseline-rl")
    payload = (json.dumps(rows[0], ensure_ascii=False, allow_nan=False) + "\n").encode()
    baseline = {
        "policy": split.split_policy_metadata("qwen9b", "deepseek41", split_policy="legacy-reward"),
        "canonical_phases": 1, "phases": [record], "counts": {"rl": 1},
        "files": {"rl/train.jsonl": {"rows": 1, "sha256": hashlib.sha256(payload).hexdigest()}},
    }
    manifest_path = tmp_path / "old-reward-manifest.json"
    manifest_path.write_text(json.dumps(baseline))
    replay = tmp_path / "legacy-replay"
    _run_cli(monkeypatch, folder / "task.json", replay, "--split-manifest", str(manifest_path),
             "--split-policy", "legacy-reward")
    assert (replay / "rl/train.jsonl").read_bytes() == payload
    assert json.loads((replay / "manifest.json").read_bytes())["policy"]["metric"] == "mean_grade_reward"


@pytest.mark.parametrize("policy,schema", [("single", "legacy-action"),
                                           ("all-distinct-teacher", "reasoning-action")])
def test_fresh_sft_task_without_admissible_trace_keeps_zero_row_audit(qualified_task, monkeypatch, policy, schema):
    folder = qualified_task / "phase_0"
    _save_split_evidence(folder, student_reward=.1, teacher_reward=.9, student_successes=0)
    monkeypatch.setattr(split.export, "convert_to_swift_format", lambda *a, **k: [])
    record, rows = split.process_phase((str(folder), "qwen9b", "deepseek41", .2, .8, policy, schema))
    assert record["split"] == "sft" and record["row_count"] == 0 and rows == []
    assert "sft_exclusions" in record
    assert record["exclusion_reason"] in {"no_verified_sft_candidate", "no_valid_reasoning_action_candidate"}
    assert "sft_source_baseline" not in record


def test_fresh_quality_waived_sft_is_audited_without_aborting_export(qualified_task):
    folder = qualified_task / "phase_0"
    path = folder / "construction.json"
    construction = json.loads(path.read_text())
    construction["construction"]["quality_acceptance"] = {
        "status": "waived", "reasons": ["naturalness"], "repair_count": 1, "source": "review",
    }
    path.write_text(json.dumps(construction))
    task_path = folder / "task.json"
    task = json.loads(task_path.read_text())
    task["best_task"]["reference"]["trajectory"][1]["reasoning_content"] = "Complete the outstanding work."
    task_path.write_text(json.dumps(task))
    _save_split_evidence(folder, student_reward=.1, teacher_reward=.9, student_successes=0)
    record, rows = split.process_phase((str(folder), "qwen9b", "deepseek41", .2, .8,
                                       "all-distinct-teacher", "reasoning-action"))
    assert record["split"] == "sft" and record["row_count"] == 0 and rows == []
    assert any(item["reason"].startswith("quality_waiver:") for item in record["sft_exclusions"])


def test_legacy_replay_still_requires_verifiable_baseline_source(qualified_task, monkeypatch):
    folder = qualified_task / "phase_0"
    _save_split_evidence(folder, student_reward=.1, teacher_reward=.9, student_successes=0)
    monkeypatch.setattr(split.export, "convert_to_swift_format", lambda *a, **k: [])
    with pytest.raises(ValueError, match="Cannot verify legacy SFT source"):
        split.process_phase((str(folder), "qwen9b", "deepseek41", .2, .8,
                             "all-distinct-teacher", "reasoning-action", "legacy-reward"))


@pytest.mark.parametrize("constant", ["NaN", "Infinity"])
@pytest.mark.parametrize("valid_fallback", [False, True])
def test_fresh_sft_unrenderable_legacy_candidate_does_not_block_strict_selection(
        evaluated_task, constant, valid_fallback):
    folder = evaluated_task / "phase_0"
    if valid_fallback:
        # Legacy ranking prefers sample 1; strict selection must discard it first.
        _write_attempt(evaluated_task, 2, tokens=80)
    path = folder / "eval/attempts/deepseek41__001.json"
    attempt = json.loads(path.read_bytes())
    attempt["steps"][0]["tool_calls"][0]["arguments"] = '{"value": ' + constant + '}'
    path.write_text(json.dumps(attempt))
    _set_passing(evaluated_task, [1, 2] if valid_fallback else [1])
    _set_split_successes(folder, student_successes=0, teacher_successes=2 if valid_fallback else 1)

    record, rows = split.process_phase((str(folder), "qwen9b", "deepseek41", .2, .8,
                                       "all-distinct-teacher", "reasoning-action"))

    assert record["split"] == "sft"
    assert "Out of range float values" in record["sft_source_baseline_error"]
    assert "sft_source_baseline" not in record
    assert any("invalid_json_arguments" in item["reason"] for item in record["sft_exclusions"])
    if valid_fallback:
        assert len(rows) == 1 and record["sft_source"] == "deepseek41"
        assert rows[0]["metadata"]["sample_index"] == 2
    else:
        assert rows == [] and record["row_count"] == 0
        assert record["exclusion_reason"] == "no_valid_reasoning_action_candidate"


def test_legacy_replay_still_rejects_unrenderable_baseline_candidate(evaluated_task):
    folder = evaluated_task / "phase_0"
    path = folder / "eval/attempts/deepseek41__001.json"
    attempt = json.loads(path.read_bytes())
    attempt["steps"][0]["tool_calls"][0]["arguments"] = '{"value": NaN}'
    path.write_text(json.dumps(attempt))
    with pytest.raises(ValueError, match="Out of range float values"):
        split.process_phase((str(folder), "qwen9b", "deepseek41", .2, .8,
                             "all-distinct-teacher", "reasoning-action", "legacy-reward"))


def test_fresh_sft_baseline_error_does_not_bypass_attempt_session_gate(evaluated_task):
    folder = evaluated_task / "phase_0"
    path = folder / "eval/attempts/deepseek41__001.json"
    attempt = json.loads(path.read_bytes())
    attempt["session_id"] = "unjudged-replacement"
    path.write_text(json.dumps(attempt))
    with pytest.raises(ValueError, match="Unverified SFT attempt"):
        split.process_phase((str(folder), "qwen9b", "deepseek41", .2, .8,
                             "all-distinct-teacher", "reasoning-action"))
