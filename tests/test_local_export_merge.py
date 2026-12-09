"""Upstream admission safeguards must survive local standalone-grade/eval exports."""
from copy import deepcopy

import pytest

from src.data import process_data
from src.utils.hashing import sha256_text
from tests.test_export_rows import _save_split_evidence, evaluated_task, qualified_task, two_phase_task


@pytest.mark.parametrize("admission", ["qualification", "grade"])
@pytest.mark.parametrize("with_log", [False, True])
def test_current_phase_grade_cannot_override_bundled_source_quarantine(
    evaluated_task, monkeypatch, admission, with_log,
):
    sample = process_data.load_query_sample(evaluated_task)
    task = sample["scenarios"][0]["turns"][0]["best_task"]
    monkeypatch.setattr(process_data, "_QUARANTINED_SOURCES", frozenset({sha256_text(task["grade_fcn"])}))
    before = deepcopy(sample)
    log = process_data.ExportLog() if with_log else None
    assert process_data.convert_to_slime_format(sample, admission=admission, log=log) == []
    if log is not None:
        assert log.excluded[0]["reason"] == "source_exclusion"
    assert sample == before


@pytest.mark.parametrize("mode", ["reference", "eval", "eval_then_reference"])
@pytest.mark.parametrize("with_log", [False, True])
def test_bundled_source_quarantine_blocks_eval_sft_but_preserves_reference(
    evaluated_task, monkeypatch, mode, with_log,
):
    sample = process_data.load_query_sample(evaluated_task)
    task = sample["scenarios"][0]["turns"][0]["best_task"]
    monkeypatch.setattr(process_data, "_QUARANTINED_SOURCES", frozenset({sha256_text(task["grade_fcn"])}))
    before = deepcopy(sample)
    manager = process_data._sample_tool_manager(sample, frozen=True)
    log = process_data.ExportLog() if with_log else None
    try:
        rows = process_data.convert_to_swift_format(sample, manager, log=log, sft_options={
            "trajectory_source": mode, "teacher_solver": "deepseek41", "require_grade": True,
        })
    finally:
        manager.shutdown()
    if mode == "eval":
        assert rows == []
        if log is not None:
            assert log.excluded[0]["reason"] == "sft_grader_precision_blocked"
    else:
        assert len(rows) == 1
        assert rows[0]["metadata"]["trajectory_source"] == "reference"
        assert rows[0]["metadata"]["solver"] is None
    assert sample == before


@pytest.mark.parametrize("policy", ["single", "all-distinct-teacher"])
def test_splitter_cannot_use_quarantined_grader_to_select_eval_sft(
    evaluated_task, monkeypatch, policy,
):
    from scripts.data.split_training_data import process_phase

    sample = process_data.load_query_sample(evaluated_task)
    task = sample["scenarios"][0]["turns"][0]["best_task"]
    monkeypatch.setattr(process_data, "_QUARANTINED_SOURCES", frozenset({sha256_text(task["grade_fcn"])}))
    record, rows = process_phase((
        str(evaluated_task / "phase_0"), "qwen9b", "deepseek41", .2, .8, policy, "legacy-action",
    ))
    assert record["split"] == "sft" and record["sft_source"] == "reference"
    assert len(rows) == 1 and rows[0]["metadata"]["trajectory_source"] == "reference"


@pytest.mark.parametrize("waived", [False, True])
def test_verified_eval_teacher_keeps_current_quality_waiver_gate(evaluated_task, waived):
    sample = process_data.load_query_sample(evaluated_task)
    sample["scenarios"][0]["turns"][0]["best_task"]["construction"]["quality_acceptance"] = {
        "status": "waived" if waived else "passed", "reasons": ["naturalness"] if waived else [],
        "repair_count": 1, "source": "review",
    }
    before = deepcopy(sample)
    manager = process_data._sample_tool_manager(sample, frozen=True)
    log = process_data.ExportLog()
    try:
        rows = process_data.convert_to_swift_format(sample, manager, log=log, sft_options={
            "trajectory_source": "eval", "teacher_solver": "deepseek41", "require_grade": True,
        })
    finally:
        manager.shutdown()
    if waived:
        assert rows == []
        assert log.excluded[0]["reason"].startswith("quality_waiver:")
    else:
        assert len(rows) == 1
        assert rows[0]["metadata"]["quality_acceptance"]["status"] == "passed"
        assert rows[0]["metadata"]["trajectory_source"] == "eval"
        assert rows[0]["metadata"]["history_quality_acceptance"] == []
    assert sample == before


def test_legacy_task_exclusion_without_input_identity_is_rejected(tmp_path):
    import json

    path = tmp_path / "unbound-exclusions.json"
    path.write_text(json.dumps({"tasks": [{
        "lifecycle_id": "example", "phase": "phase_0", "grade_fcn_sha256": "a" * 64,
    }]}))
    with pytest.raises(ValueError, match="frozen input SHA256"):
        process_data.ExportLog.from_source_exclusions(path)


@pytest.mark.parametrize("mutation", ["query", "opening", "final_state", "trajectory", "grader", "clock"])
def test_standalone_grade_rejects_in_memory_export_input_changes(evaluated_task, mutation):
    sample = process_data.load_query_sample(evaluated_task)
    turn = sample["scenarios"][0]["turns"][0]
    task = turn["best_task"]
    if mutation == "query":
        task["query"] += " Do different work."
    elif mutation == "opening":
        turn["init_state"]["Counter"]["done"] = True
    elif mutation == "final_state":
        task["reference"]["final_state"]["Counter"]["done"] = False
    elif mutation == "trajectory":
        task["reference"]["trajectory"].append({"role": "assistant", "content": "Different completion."})
    elif mutation == "grader":
        task["grade_fcn"] += "\n# Changed after the audit\n"
    else:
        turn["start_time"] = "2030-01-01T12:00:00Z"
    before = deepcopy(sample)
    log = process_data.ExportLog()
    assert process_data.convert_to_slime_format(sample, admission="grade", log=log) == []
    assert log.excluded[0]["reason"] == "missing_or_stale_grade"
    assert sample == before


def test_standalone_grade_keeps_non_input_construction_metadata(evaluated_task):
    sample = process_data.load_query_sample(evaluated_task)
    sample["scenarios"][0]["turns"][0]["best_task"]["construction"]["local_merge_note"] = "metadata only"
    rows = process_data.convert_to_slime_format(sample, admission="grade")
    assert len(rows) == 1
    assert rows[0]["metadata"]["curation"]["reason"] == "current_phase_grade"


def test_standalone_grade_rejects_changed_prior_history(two_phase_task):
    folder = two_phase_task / "phase_1"
    _save_split_evidence(folder)
    sample = process_data.load_query_sample(folder)
    assert len(process_data.convert_to_slime_format(sample, admission="grade")) == 1
    sample["scenarios"][0]["turns"][0]["best_task"]["reference"]["trajectory"].append({
        "role": "assistant", "content": "Changed prior context.",
    })
    assert process_data.convert_to_slime_format(sample, admission="grade") == []
