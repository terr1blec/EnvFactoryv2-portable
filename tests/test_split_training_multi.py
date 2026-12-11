"""Regression coverage for fixed-task, multi-row training exports."""
import hashlib
import io
import json
import importlib.util
from pathlib import Path
from collections import Counter
from copy import deepcopy

import pytest

# Resolve the sibling script so the same tests exercise either a staged copy or the repo.
_spec = importlib.util.spec_from_file_location(
    "split_training_data_under_test", Path(__file__).resolve().parents[1] / "scripts/data/split_training_data.py",
)
split = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(split)
from test_export_rows import (qualified_task, two_phase_task, evaluated_task,
                              _save_split_evidence as _save_legacy_split_evidence)
from test_multi_teacher_selection import _clear_reasoning, _set_passing, _write_attempt


def _policy():
    return {"student_solver": "qwen9b", "teacher_solver": "deepseek41",
            "split_policy": "success-count-v1", "metric": "successes", "n_samples": 8,
            "sft_student_successes": [6, 7, 8], "sft_student_zero_requires_teacher_positive": True,
            "rl_all_other_grade_safe": True, "exclude_sft_both_zero": False}


def _set_split_successes(folder, *, student_successes=4, teacher_successes=8):
    """Complete the old shared fixture's sparse metadata, without changing that fixture."""
    for name, successes in (("qwen9b", student_successes), ("deepseek41", teacher_successes)):
        path = folder / "eval/solvers" / f"{name}.json"
        info = json.loads(path.read_bytes())
        clean = info["clean_passing_samples"]
        assert len(clean) <= successes
        passed = set((clean + [i for i in range(8) if i not in clean])[:successes])
        info.update(successes=successes, success_rate=successes / 8, samples=[
            # Match historical bound caches; never invent absent session provenance.
            {"sample_index": i, "status": "complete", "success": i in passed, "clean_for_sft": i in clean}
            for i in range(8)
        ])
        path.write_text(json.dumps(info))


def _save_split_evidence(folder, student_reward=.5, teacher_reward=1., *,
                         student_successes=4, teacher_successes=8):
    _save_legacy_split_evidence(folder, student_reward, teacher_reward)
    _set_split_successes(folder, student_successes=student_successes, teacher_successes=teacher_successes)


def _baseline(tmp_path, phases=None):
    root = tmp_path / "tasks"
    root.mkdir(exist_ok=True)
    records = phases or [{"lifecycle_id": "example", "phase": "phase_0",
                          "path": str(root / "example" / "phase_0"), "split": "sft"}]
    for record in records:
        if record["split"] == "excluded_not_grade_safe":
            continue
        student, teacher = (0, 1) if record["split"] == "sft" else (4, 8)
        record.update(student_samples=8, teacher_samples=8,
                      student_successes=student, teacher_successes=teacher,
                      student_success_rate=student / 8, teacher_success_rate=teacher / 8)
    baseline = {"policy": _policy(), "phases": records, "canonical_phases": len(records),
                "counts": dict(Counter(r["split"] for r in records))}
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(baseline))
    return path, root, baseline


def _load(path, root):
    return split.load_split_manifest(path, [str(root)], student="qwen9b", teacher="deepseek41", lower=.2, upper=.8)


def test_load_split_manifest_preserves_record_order(tmp_path):
    path, root, baseline = _baseline(tmp_path)
    assert _load(path, root) == baseline


@pytest.mark.parametrize("mutation,match", [
    ("policy", "policy mismatch"), ("duplicate", "duplicate"),
    ("escape", "outside task roots"), ("phase_name", "outside task roots"),
    ("count", "counts mismatch"), ("canonical", "canonical phase count"),
])
def test_load_split_manifest_fails_closed(tmp_path, mutation, match):
    path, root, baseline = _baseline(tmp_path)
    if mutation == "policy":
        baseline["policy"]["n_samples"] = 7
    elif mutation == "duplicate":
        baseline["phases"].append(deepcopy(baseline["phases"][0]))
    elif mutation == "escape":
        baseline["phases"][0]["path"] = str(tmp_path / "elsewhere" / "phase_0")
    elif mutation == "phase_name":
        baseline["phases"][0]["phase"] = "phase_1"
    elif mutation == "count":
        baseline["counts"]["sft"] = 100
    else:
        baseline["canonical_phases"] = 0
    path.write_text(json.dumps(baseline))
    with pytest.raises(ValueError, match=match):
        _load(path, root)


def test_legacy_ancestor_inclusive_scan_count_is_accepted(tmp_path):
    path, root, baseline = _baseline(tmp_path)
    baseline["canonical_phases"] = 2
    path.write_text(json.dumps(baseline))
    assert len(_load(path, root)["phases"]) == 1


@pytest.mark.parametrize("filename", ["lifecycle.json", "task.json"])
def test_split_manifest_accepts_supported_file_roots(tmp_path, filename):
    path, root, baseline = _baseline(tmp_path)
    folder = root / "example"
    if filename == "task.json":
        folder = folder / "phase_0"
    folder.mkdir(parents=True)
    input_file = folder / filename
    input_file.write_text("{}")
    assert _load(path, input_file) == baseline


def test_split_manifest_rejects_unsupported_file_root(tmp_path):
    path, root, _ = _baseline(tmp_path)
    input_file = root / "other.json"
    input_file.write_text("{}")
    with pytest.raises(ValueError, match="Not a lifecycle.json or task.json"):
        _load(path, input_file)


@pytest.mark.parametrize("field", ["split", "student_reward", "teacher_reward", "input_sha256", "fingerprints", "sft_source",
                                   "student_samples", "teacher_samples", "student_successes", "teacher_successes",
                                   "student_success_rate", "teacher_success_rate"])
def test_fixed_phase_detects_drift(field):
    baseline = {"lifecycle_id": "example", "phase": "phase_0", "split": "sft",
                "student_reward": .1, "teacher_reward": .8, "input_sha256": "abc",
                "fingerprints": {"prompt_sha256": "def"}, "sft_source": "deepseek41"}
    actual = deepcopy(baseline)
    actual[field] = "changed"
    with pytest.raises(ValueError, match=f"Fixed split drift.*{field}"):
        split.validate_fixed_phase(actual, baseline)


def test_write_phase_rows_counts_examples_and_records_each_line():
    stream, digest, row_counts, sources = io.BytesIO(), hashlib.sha256(), Counter(sft=3), Counter()
    rows = [{"messages": [], "metadata": {"solver": "deepseek41", "sample_index": i}} for i in (2, 7)]
    record = {"split": "sft", "samples": [{"sample_index": 2}, {"sample_index": 7}]}
    split.write_phase_rows(record, rows, stream, digest, row_counts, sources)
    assert row_counts == {"sft": 5}
    assert sources == {"deepseek41": 2}
    assert record["line"] == 4 and record["lines"] == [4, 5] and record["row_count"] == 2
    assert [r["line"] for r in record["samples"]] == [4, 5]
    assert digest.hexdigest() == hashlib.sha256(stream.getvalue()).hexdigest()
    assert len(stream.getvalue().splitlines()) == 2


def test_excluded_phase_has_zero_rows_without_stream():
    counts, sources = Counter(), Counter()
    record = {"split": "excluded_both_zero"}
    split.write_phase_rows(record, [], None, None, counts, sources)
    assert record["row_count"] == 0 and not counts and not sources


@pytest.mark.parametrize("loss", [None, 0, 1, "true", "false"])
@pytest.mark.parametrize("role", ["assistant", "tool_call"])
def test_validate_swift_row_requires_boolean_supervision_flags(loss, role):
    row = {"tools": json.dumps([{"function": {"name": "demo_read"}}]), "messages": [
        {"role": "system", "content": "System"},
        {"role": "assistant", "content": "Reasoning", "loss": True},
        {"role": "tool_call", "content": json.dumps({"name": "demo_read", "arguments": {}}), "loss": True},
        {"role": "tool_response", "content": "{}"},
        {"role": "assistant", "content": "Done", "loss": True},
    ]}
    split.validate_swift_row(row)
    row["messages"][1 if role == "assistant" else 2]["loss"] = loss
    with pytest.raises(ValueError, match="require boolean loss"):
        split.validate_swift_row(row)


@pytest.mark.parametrize("flags", [(True, False), (False, True)])
def test_validator_rejects_mixed_parallel_masks(flags):
    row = {"tools": json.dumps([{"function": {"name": "demo_read"}}]), "messages": [
        {"role": "system", "content": "System"},
        *[{"role": "tool_call", "content": json.dumps({"name": "demo_read", "arguments": {}}), "loss": flag}
          for flag in flags],
        {"role": "assistant", "content": "Done", "loss": True},
    ]}
    with pytest.raises(ValueError, match="share batch loss"):
        split.validate_swift_row(row)


@pytest.mark.parametrize("separate_content", [False, True])
def test_validator_requires_masked_batch_reasoning_and_keeps_recovery(separate_content):
    row = {"tools": json.dumps([{"function": {"name": "demo_read"}}]), "messages": [
        {"role": "system", "content": "System"},
        {"role": "assistant", "content": "<think>BATCH_PLAN</think>", "loss": True},
        *([{"role": "assistant", "content": "CONTENT", "loss": True}] if separate_content else []),
        {"role": "tool_call", "content": json.dumps({"name": "demo_read", "arguments": {}}), "loss": False},
        {"role": "tool_response", "content": "{}"},
        {"role": "assistant", "content": "<think>RECOVERY</think>", "loss": True},
        {"role": "assistant", "content": "Done", "loss": True},
    ]}
    with pytest.raises(ValueError, match="also mask its reasoning"):
        split.validate_swift_row(row)
    row["messages"][1]["loss"] = False
    split.validate_swift_row(row)


def test_multi_policy_keeps_rl_row_byte_structure(qualified_task):
    folder = qualified_task / "phase_0"
    _save_split_evidence(folder)
    args = (str(folder), "qwen9b", "deepseek41", .2, .8)
    before = split.process_phase(args)
    after = split.process_phase((*args, "all-distinct-teacher"))
    assert after == before


def test_multi_policy_keeps_one_reference_and_history_masks(two_phase_task):
    folder = two_phase_task / "phase_1"
    _save_split_evidence(folder, student_reward=.1, teacher_reward=.9, student_successes=0)
    args = (str(folder), "qwen9b", "deepseek41", .2, .8)
    _, before = split.process_phase(args)
    record, after = split.process_phase((*args, "all-distinct-teacher", "legacy-action"))
    assert len(after) == 1 and record["sft_source"] == "reference"
    assert after[0]["messages"] == before[0]["messages"]
    assert after[0]["tools"] == before[0]["tools"]
    selection = after[0]["metadata"]["sft_selection"]
    assert selection["selected_trajectory_reward"] is None
    assert selection["task_example_count"] == 1 and selection["uniform_task_weight"] == 1
    assert record["samples"][0]["sft_selection"] == selection


class InlineExecutor:
    def __init__(self, **kwargs): pass
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def map(self, function, items, **kwargs): return map(function, items)


def test_cli_multi_manifest_counts_and_atomic_publication(tmp_path, monkeypatch):
    path, root, baseline = _baseline(tmp_path)
    baseline["files"] = {"rl/train.jsonl": {"rows": 0, "sha256": hashlib.sha256(b"").hexdigest()}}
    path.write_text(json.dumps(baseline))
    output = tmp_path / "new-export"
    record = {**baseline["phases"][0], "samples": [{"sample_index": 0}, {"sample_index": 1}]}
    rows = [{"messages": [], "metadata": {"solver": "deepseek41", "sample_index": i}} for i in range(2)]
    monkeypatch.setattr(split, "ProcessPoolExecutor", InlineExecutor)
    monkeypatch.setattr(split, "process_phase", lambda job: (deepcopy(record), deepcopy(rows)))
    monkeypatch.setattr("sys.argv", ["split", "--task-root", str(root), "--split-manifest", str(path),
                                    "--output-dir", str(output), "--sft-policy", "all-distinct-teacher"])
    split.main()
    manifest = json.loads((output / "manifest.json").read_text())
    assert manifest["counts"] == {"sft": 1}
    assert manifest["row_counts"] == {"rl": 0, "sft": 2}
    assert manifest["files"]["sft/train.jsonl"]["rows"] == 2
    assert manifest["phases"][0]["lines"] == [1, 2]
    assert manifest["sft_sources"] == {"deepseek41": 2}
    assert manifest["split_manifest"]["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    policy = manifest["policy"]
    assert policy["ordering"] == "split_manifest"
    assert policy["sft_invalid_argument_policy"] == "any-masked-call-masks-batch-and-reasoning-v2"
    assert policy["sft_tool_call_mask_policy"] == "any-masked-call-masks-batch-and-reasoning-v2"
    assert policy["sft_mask_granularity"] == "tool_call_batch_and_reasoning"
    assert policy["sft_backend"] == "ms-swift-native"
    assert policy["sft_swift_template_backend"] == "swift"
    assert policy["sft_swift_add_non_thinking_prefix"] is False
    assert not any("plugin" in key for key in policy)
    with pytest.raises(SystemExit):
        split.main()


def test_cli_drift_refuses_publication(tmp_path, monkeypatch):
    path, root, baseline = _baseline(tmp_path)
    output = tmp_path / "must-not-publish"
    monkeypatch.setattr(split, "ProcessPoolExecutor", InlineExecutor)
    monkeypatch.setattr(split, "process_phase", lambda job: ({**baseline["phases"][0], "split": "rl"}, []))
    monkeypatch.setattr("sys.argv", ["split", "--task-root", str(root), "--split-manifest", str(path),
                                    "--output-dir", str(output)])
    with pytest.raises(ValueError, match="Fixed split drift.*split"):
        split.main()
    assert not output.exists()
    assert not list(tmp_path.glob(".must-not-publish-*"))


def test_single_phase_file_export_can_replay_its_own_manifest(two_phase_task, tmp_path, monkeypatch):
    folder = two_phase_task / "phase_1"
    _save_split_evidence(folder, student_reward=.1, teacher_reward=.9, student_successes=0)
    original, replay = tmp_path / "original-export", tmp_path / "replay-export"
    monkeypatch.setattr(split, "ProcessPoolExecutor", InlineExecutor)
    common = ["split", "--task-root", str(folder / "task.json")]
    monkeypatch.setattr("sys.argv", [*common, "--output-dir", str(original)])
    split.main()
    manifest = json.loads((original / "manifest.json").read_text())
    assert manifest["canonical_phases"] == len(manifest["phases"]) == 1
    monkeypatch.setattr("sys.argv", [*common, "--split-manifest", str(original / "manifest.json"),
                                    "--output-dir", str(replay), "--sft-policy", "all-distinct-teacher"])
    split.main()
    replay_manifest = json.loads((replay / "manifest.json").read_text())
    assert replay_manifest["counts"] == manifest["counts"] == {"sft": 1}
    assert replay_manifest["row_counts"] == {"rl": 0, "sft": 0}
    assert replay_manifest["policy"]["sft_schema"] == "reasoning-action"
    phase = replay_manifest["phases"][0]
    assert phase["sft_source_baseline"] == "reference"
    assert phase["row_count"] == 0 and phase["exclusion_reason"] == "no_valid_reasoning_action_candidate"
    assert phase["sft_exclusions"][0]["reason"] == "sft_candidate_excluded:reference:missing_current_reasoning"
    assert (replay / "rl/train.jsonl").read_bytes() == (original / "rl/train.jsonl").read_bytes()


def test_strict_source_fallback_keeps_independently_verified_legacy_source(evaluated_task):
    folder = evaluated_task / "phase_0"
    _write_attempt(evaluated_task, 2, solver="qwen9b")
    _set_passing(evaluated_task, [2], "qwen9b")
    _set_split_successes(folder, student_successes=6, teacher_successes=1)
    _clear_reasoning(evaluated_task)
    args = (str(folder), "qwen9b", "deepseek41", .2, .8)
    baseline, _ = split.process_phase(args)
    record, rows = split.process_phase((*args, "all-distinct-teacher"))
    assert baseline["sft_source"] == record["sft_source_baseline"] == "deepseek41"
    assert record["sft_source"] == "qwen9b" and len(rows) == 1
    split.validate_fixed_phase(record, baseline)
    record["sft_source_baseline"] = "reference"
    with pytest.raises(ValueError, match="Fixed split drift.*sft_source"):
        split.validate_fixed_phase(record, baseline)


@pytest.mark.parametrize("policy,schema", [("single", "reasoning-action"), ("all-distinct-teacher", "auto")])
def test_ra_options_never_enter_or_change_rl_branch(qualified_task, monkeypatch, policy, schema):
    folder = qualified_task / "phase_0"
    _save_split_evidence(folder)
    args = (str(folder), "qwen9b", "deepseek41", .2, .8)
    before = split.process_phase(args)
    def forbidden(*args, **kwargs):
        raise AssertionError("RL must never invoke SFT validation or selection")
    monkeypatch.setattr(split.export, "convert_to_swift_format", forbidden)
    after = split.process_phase((*args, policy, schema))
    assert json.dumps(after, ensure_ascii=False) == json.dumps(before, ensure_ascii=False)


def test_fixed_manifest_zero_sft_rows_keeps_rl_bytes_routing_and_phase_order(tmp_path, monkeypatch):
    root = tmp_path / "tasks"
    records = [{"lifecycle_id": name, "phase": "phase_0", "path": str(root / name / "phase_0"), "split": kind}
               for name, kind in [("s", "sft"), ("excluded", "excluded_not_grade_safe"), ("r", "rl")]]
    records[0]["sft_source"] = "reference"
    path, root, baseline = _baseline(tmp_path, records)
    rl_row = {"id": "unchanged-rl", "prompt": [], "label": {}, "metadata": {}}
    rl_bytes = (json.dumps(rl_row, ensure_ascii=False) + "\n").encode()
    baseline["files"] = {"rl/train.jsonl": {"rows": 1, "sha256": hashlib.sha256(rl_bytes).hexdigest()}}
    path.write_text(json.dumps(baseline))
    original_manifest_bytes = path.read_bytes()
    def process(job):
        row = deepcopy(next(r for r in records if r["path"] == job[0]))
        if row["split"] == "rl":
            return row, [deepcopy(rl_row)]
        row.pop("sft_source")
        row.update(sft_source_baseline="reference", exclusion_reason="no_valid_reasoning_action_candidate",
                   sft_exclusions=[{"reason": "sft_candidate_excluded:reference:missing_current_reasoning"}])
        return row, []
    output = tmp_path / "fixed-output"
    monkeypatch.setattr(split, "ProcessPoolExecutor", InlineExecutor)
    monkeypatch.setattr(split, "process_phase", process)
    monkeypatch.setattr(split.export, "bundle_environments", lambda *args: None)
    monkeypatch.setattr("sys.argv", ["split", "--task-root", str(root), "--split-manifest", str(path),
                                    "--output-dir", str(output), "--sft-policy", "all-distinct-teacher"])
    split.main()
    manifest = json.loads((output / "manifest.json").read_bytes())
    assert [r["lifecycle_id"] for r in manifest["phases"]] == ["s", "excluded", "r"]
    assert manifest["counts"] == baseline["counts"]
    assert manifest["row_counts"] == {"rl": 1, "sft": 0} and manifest["sft_zero_row_phases"] == 1
    assert (output / "rl/train.jsonl").read_bytes() == rl_bytes
    assert path.read_bytes() == original_manifest_bytes
