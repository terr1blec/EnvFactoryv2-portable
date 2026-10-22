"""Training preflight verifies saved provenance without executing reward code."""

import hashlib
import json

import pytest

from src.rewards.qualification import TRUSTED_POLICY_VERSIONS, training_row_digest, validate_training_file


@pytest.fixture
def bundle(tmp_path):
    code = 'raise RuntimeError("This code must never execute in preflight")\n'
    source = tmp_path / "environment.py"
    source.write_text(code)
    row = {"prompt": [{"role": "user", "content": "Complete the work."}], "label": {"ground_truth": []}, "metadata": {
        "initial_state": {"Test": {"done": False}},
        "grade_fcn": code,
        "qualification": {"status": "qualified", "policy_version": 4, "input_sha256": "0" * 64,
                          "grade_fcn_sha256": hashlib.sha256(code.encode()).hexdigest()},
        "envs": {"Test": {"path": "environment.py", "sha256": hashlib.sha256(source.read_bytes()).hexdigest()}},
    }}
    row["metadata"]["export_sha256"] = training_row_digest(row)
    return tmp_path / "train.jsonl", row, source


@pytest.mark.parametrize("version", TRUSTED_POLICY_VERSIONS)
def test_qualified_rows_validate_without_loading_graders_or_environments(bundle, version):
    path, row, _ = bundle
    row["metadata"]["qualification"]["policy_version"] = version
    row["metadata"]["export_sha256"] = training_row_digest(row)
    path.write_text(json.dumps(row) + "\n" + json.dumps(row) + "\n")
    assert validate_training_file(path, path.parent) == 2


@pytest.mark.parametrize("field", ["prompt", "label", "initial_state", "missing_digest"])
def test_changed_policy_inputs_cannot_reuse_exported_qualification(bundle, field):
    path, row, _ = bundle
    if field == "prompt":
        row["prompt"][0]["content"] = "Different task."
    elif field == "label":
        row["label"]["ground_truth"] = [{"name": "different_call"}]
    elif field == "initial_state":
        row["metadata"]["initial_state"]["Test"]["done"] = True
    else:
        row["metadata"].pop("export_sha256")
    path.write_text(json.dumps(row) + "\n")
    with pytest.raises(ValueError, match="exported row SHA-256 mismatch"):
        validate_training_file(path, path.parent)


def test_relocating_frozen_sources_preserves_export_identity(bundle):
    path, row, source = bundle
    moved = source.parent / "relocated.py"
    source.rename(moved)
    row["metadata"]["envs"]["Test"]["path"] = moved.name
    path.write_text(json.dumps(row) + "\n")
    assert validate_training_file(path, path.parent) == 1


@pytest.mark.parametrize("field,value", [
    ("policy_version", None), ("policy_version", 1), ("policy_version", 3),
    ("policy_version", "4"), ("policy_version", 4.0), ("policy_version", True),
    ("status", "failed"), ("input_sha256", "missing"), ("grade_fcn_sha256", "0" * 64),
])
def test_unqualified_or_changed_grader_rows_fail_with_actionable_location(bundle, field, value):
    path, row, _ = bundle
    row["metadata"]["qualification"][field] = value
    path.write_text(json.dumps(row) + "\n")
    with pytest.raises(ValueError, match=r"train.jsonl:1:.*re-export qualified tasks"):
        validate_training_file(path, path.parent)


@pytest.mark.parametrize("change", ["source", "missing", "hash", "binding", "envs"])
def test_invalid_frozen_sources_fail_before_execution(bundle, change):
    path, row, source = bundle
    if change == "source":
        source.write_text("# Changed after qualification\n")
    elif change == "missing":
        source.unlink()
    elif change == "hash":
        row["metadata"]["envs"]["Test"]["sha256"] = "0" * 64
    elif change == "binding":
        row["metadata"]["envs"]["Test"] = None
    else:
        row["metadata"]["envs"] = {}
    path.write_text(json.dumps(row) + "\n")
    with pytest.raises(ValueError, match=r"train.jsonl:1:"):
        validate_training_file(path, path.parent)


@pytest.mark.parametrize("contents", ["", "\n", "{broken\n", "[]\n", "{}\n", '{"metadata": null}\n'])
def test_empty_or_malformed_files_are_rejected(tmp_path, contents):
    path = tmp_path / "train.jsonl"
    path.write_text(contents)
    with pytest.raises(ValueError, match="train.jsonl"):
        validate_training_file(path, tmp_path)
