"""Regression coverage for the audited export/eval boundaries (no source rewrites)."""
import json
from copy import deepcopy
from pathlib import Path

import pytest

from src.data import process_data as data
from src.eval.toolagent.core.storage import read, write
from src.eval.toolagent.core.tasks import load_tasks
from src.grade.scanner import phase_input_sha256
from src.tools.tool_schema import build_schema_from_fn
from src.tools.tool_validation import load_module_from_path, release_module
from src.utils.hashing import sha256_text
from tests.test_export_rows import qualified_task, two_phase_task


@pytest.mark.parametrize("future", [False, True])
@pytest.mark.parametrize("version", [1, 2, 3])
def test_literal_alias_order_is_independent_of_other_environment_imports(tmp_path, future, version):
    def load(name, values):
        path = tmp_path / f"{name}.py"
        path.write_text(("from __future__ import annotations\n" if future else "") +
                        "from typing import Literal, List\n" +
                        f"def choose(value: List[Literal[{values}]]):\n"
                        '    """Choose values.\n\n    Args:\n        value: Allowed values.\n    """\n')
        return load_module_from_path(name, str(path))
    first = load("first", "'DRAFT', 'DISCARDED', 'EXPORTED'")
    second = load("second", "'DRAFT', 'EXPORTED', 'DISCARDED'")
    try:
        for module, expected in [(first, ["DRAFT", "DISCARDED", "EXPORTED"]),
                                 (second, ["DRAFT", "EXPORTED", "DISCARDED"]),
                                 (first, ["DRAFT", "DISCARDED", "EXPORTED"])]:
            schema = build_schema_from_fn(module.choose, exporter_version=version).model_dump()
            assert schema["function"]["parameters"]["properties"]["value"]["items"]["enum"] == expected
    finally:
        release_module(first)
        release_module(second)


@pytest.mark.parametrize("defect", ["contract", "overrestrictive", "grader_only"])
def test_sft_rejects_task_defects_not_merely_untrusted_graders(qualified_task, defect):
    sample = data.load_query_sample(qualified_task)
    task = sample["scenarios"][0]["turns"][0]["best_task"]
    task["grade_trustworthy"] = False
    task["construction"]["qualification"] = {"status": "failed", "error": "Python observer missing negative test"}
    if defect == "contract":
        task["construction"]["qualification"]["error"] = "ValueError: Grade qualification needs QueryGen contract review: missing duty"
    elif defect == "overrestrictive":
        task["construction"]["audit_cases"] = [{"request_satisfied": True, "judge_decision": False}]
    result = data._task_and_attempts({"best_task": task}, require_trust=False)
    assert (result is not None) is (defect == "grader_only")


def _grade(bundle, phase, status="passed", safe=True):
    folder = bundle / phase
    value = {"input_sha256": phase_input_sha256(folder),
             "grade_fcn_sha256": sha256_text((folder / "reward.py").read_text()),
             "decision": {"status": status, "eval_grade_safe": safe}}
    write(folder / "grade.json", value)
    return value


@pytest.mark.parametrize("damage", [None, "unsafe", "review", "stale", "malformed"])
def test_rl_honors_present_standalone_grade(qualified_task, damage):
    grade = _grade(qualified_task, "phase_0", "review" if damage == "review" else "passed", damage != "unsafe")
    if damage == "stale":
        grade["input_sha256"] = "0" * 64
    write(qualified_task / "phase_0/grade.json", [] if damage == "malformed" else grade)
    sample = data.load_query_sample(qualified_task)
    log = data.ExportLog()
    assert bool(data.convert_to_slime_format(sample, log=log)) is (damage is None)
    if damage:
        assert log.excluded[0]["reason"].startswith("standalone_grade_")


@pytest.mark.parametrize("damage", ["untrusted", "contract", "opening", "grade"])
def test_rl_rejects_unsafe_prior_history_even_for_selected_phase(two_phase_task, damage):
    sample = data.load_query_sample(two_phase_task / "phase_1")
    prior = sample["scenarios"][0]["turns"][0]
    if damage == "untrusted":
        prior["best_task"]["grade_trustworthy"] = False
    elif damage == "contract":
        prior["best_task"]["construction"]["qualification"] = {"status": "failed", "code": "needs_querygen_contract_review"}
    elif damage == "opening":
        prior["init_state"]["Counter"]["done"] = True
    else:
        _grade(two_phase_task, "phase_0", safe=False)
    log = data.ExportLog()
    assert data.convert_to_slime_format(sample, log=log) == []
    assert any(row["reason"] == "unsafe_reference_history" for row in log.excluded)


@pytest.mark.parametrize("selector", ["task_dir", "checkpoint"])
@pytest.mark.parametrize("damage", ["waiver", "contract", "unsafe_grade", "stale_grade", "draft"])
def test_trusted_bundle_cannot_bypass_eval_safety(qualified_task, damage, selector):
    folder = qualified_task / "phase_0"
    if damage in {"waiver", "contract"}:
        construction = read(folder / "construction.json")
        construction["construction"].update(
            {"quality_acceptance": {"status": "waived"}} if damage == "waiver" else
            {"qualification": {"status": "failed", "code": "needs_querygen_contract_review"}})
        write(folder / "construction.json", construction)
    elif damage == "draft":
        (folder / "reward_draft.py").write_bytes((folder / "reward.py").read_bytes())
        (folder / "reward.py").unlink()
    else:
        grade = _grade(qualified_task, "phase_0", safe=damage != "unsafe_grade")
        if damage == "stale_grade":
            grade["input_sha256"] = "0" * 64
            write(folder / "grade.json", grade)
    selected = load_tasks([{selector: str(qualified_task), "ignore_grade": True}])
    assert selected[0]["private"]["grade_qualified"] is False
    if damage == "draft":
        assert data.load_query_sample(folder)["scenarios"][0]["turns"][0]["best_task"]["grade_fcn_is_draft"] is True


def test_checkpoint_eval_includes_phase_current_time(qualified_task):
    selected = load_tasks([{"checkpoint": str(qualified_task)}])
    assert selected[0]["opening_time"] in selected[0]["messages"][0]["content"]


def test_grade_prepare_excludes_drafts_but_retains_qualified_tasks(two_phase_task, tmp_path):
    from src.eval.toolagent.run import prepare
    folder = two_phase_task / "phase_1"
    (folder / "reward_draft.py").write_bytes((folder / "reward.py").read_bytes())
    (folder / "reward.py").unlink()
    config = tmp_path / "eval.yaml"
    model = {"backend": "api", "model": "fake", "name": "fake", "n_samples": 1}
    write(config, {"tasks": [], "solvers": [model], "judge": model, "judge_modes": ["llm", "grade"]})
    prepare(config, tmp_path / "run", task_dir_paths=[two_phase_task])
    assert len(read(tmp_path / "run/details/tasks.json")) == 1


def test_outing_assessment_schema_allows_observed_history_list():
    from src.data.process_data import _sft_call_schema_issue
    path = Path(__file__).resolve().parents[1] / "envs_verified/tools/OutingDesk.py"
    module = load_module_from_path("OutingDesk", str(path))
    try:
        schema = build_schema_from_fn(module.TOOL_CLASS.write_route_comparison,
                                      tool_name="outingdesk_write_route_comparison").model_dump(exclude_none=True)
        assert _sft_call_schema_issue({"name": "outingdesk_write_route_comparison", "arguments": {
            "case_id": "case", "ranked_candidate_ids": ["c"], "rationale": "compare",
            "candidate_assessments": [{"candidate_id": "c", "observed_history_references": ["H1"]}],
        }}, [schema]) is None
    finally:
        release_module(module)


def test_shared_sft_mask_keeps_prior_masks_and_masks_parallel_reasoning():
    from scripts.sft.build_teacher_sft import mask_swift_tool_batches, visible_answer
    messages = [{"role": "user", "content": "work"},
                {"role": "assistant", "content": "<think>both</think>", "loss": True},
                *[{"role": "tool_call", "content": json.dumps({"name": name, "arguments": {}}), "loss": loss}
                  for name, loss in [("a", True), ("b", False)]],
                {"role": "tool_response", "content": "{}"}, {"role": "tool_response", "content": "{}"},
                {"role": "assistant", "content": "Done", "loss": True}]
    assert mask_swift_tool_batches(messages) == 1
    assert [m["loss"] for m in messages[1:4]] == [False, False, False]
    assert messages[-1]["loss"] is True
    assert visible_answer("<think>secret answer 123</think> Visible 456") == "Visible 456"
    assert visible_answer("<think>never completed") == ""


@pytest.mark.parametrize(("result", "failed"), [
    ({"job_id": "J1", "status": "failed", "scheduled_at": None}, False),
    ({"ok": False}, False),
    ({"status": "failed"}, False),
    ({"result": {"ok": False}}, False),
    ({"ok": False, "detail": "tool failed"}, True),
    ({"status": "error", "message": "tool failed"}, True),
    ({"result": "ERROR: tool failed"}, True),
])
def test_sft_export_paths_agree_on_tool_execution_errors(result, failed):
    from scripts.sft import build_teacher_sft as sft

    call = {"name": "jobfloor_cancel_scheduled_job", "arguments": {"job_id": "J1"}}
    trajectory = [
        {"role": "assistant", "tools": [call]},
        {"role": "tool", "tools": [{"name": call["name"], "result": result}]},
    ]
    messages = [
        {"role": "tool_call", "content": json.dumps(call), "loss": True},
        {"role": "tool_response", "content": json.dumps(result)},
    ]

    assert sft.is_error_tool_response(result) is failed
    assert data._tool_call_mask_plan(trajectory)[0]["loss"] is not failed
    sft.mask_swift_tool_batches(messages)
    assert messages[0]["loss"] is not failed


@pytest.mark.parametrize("declared", [False, True])
def test_rl_metadata_preserves_only_declared_ecosystem(qualified_task, declared):
    sample = data.load_query_sample(qualified_task)
    sample.pop("ecosystem", None)
    if declared:
        sample["ecosystem"] = "CounterOffice"
    rows = data.convert_to_slime_format(sample)
    assert len(rows) == 1
    if declared:
        assert rows[0]["metadata"]["ecosystem"] == "CounterOffice"
    else:
        assert "ecosystem" not in rows[0]["metadata"]
