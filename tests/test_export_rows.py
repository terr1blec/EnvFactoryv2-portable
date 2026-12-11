import hashlib
import json
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path

import pytest

from src.data import process_data
from src.utils import data_root


def _qualify_fixture(sample, manager):
    from src.gen.grade_gen.evidence import candidate_input_identity, qualification_evidence_digest
    from src.gen.query_gen.query import Attempt, Task, Turn, render_turns
    from src.utils.hashing import sha256_json, sha256_text

    previous = []
    for scenario in sample["scenarios"]:
        for turn in scenario["turns"]:
            task = turn["best_task"]
            construction = task["construction"]
            identity = candidate_input_identity(
                manager, opening=turn["init_state"], query=task["query"], spec=task["spec"],
                evidence=construction.get("evidence") or {}, tool_calls=construction.get("tool_calls") or [],
                history=render_turns(previous), opening_time=turn["start_time"],
                active_envs=process_data.unlocked_envs(scenario["phases"], turn, turn["init_state"]),
            )
            construction["input_identity"] = identity
            construction["qualification"] = {
                "status": "qualified", "input_sha256": identity["digest"],
                "contract_sha256": sha256_json(task["spec"]),
                "grade_spec_sha256": sha256_json(task["grade_spec"]),
                "grade_fcn_sha256": sha256_text(task["grade_fcn"]),
                "evidence_sha256": qualification_evidence_digest(task),
            }
            previous.append(Turn(best_task=Task(query=task["query"],
                reference=Attempt(trajectory=task["reference"]["trajectory"]))))


@pytest.fixture
def qualified_task(tmp_path, monkeypatch):
    """A saved source with genuine hash receipts over its fixture inputs and evidence."""
    from src.data.task_bundle import save_task
    from src.gen.grade_gen.grade import CheckSpec, GradeSpec, bind_grade_spec
    from src.gen.query_gen.query import Attempt, Judge, Phase, Scenario, Task, Turn
    from src.tools.tool_manager import ToolManager

    monkeypatch.setenv("TOOLAGENT_ROOT", str(tmp_path))
    source = tmp_path / "library" / "Counter.py"
    source.parent.mkdir()
    source.write_text('''from pydantic import BaseModel
from src.utils.decorator import tool
class State(BaseModel):
    done: bool = False
class Counter:
    def __init__(self, config: dict):
        self.config = State(**config)
    @tool
    def complete(self) -> dict:
        """Complete the work."""
        self.config.done = True
        return {"done": True}
DATABASE_SCHEMA = [State]
TOOL_CLASS = Counter
''')
    manager = ToolManager(builtin_config_path="")
    assert manager.register_server("Counter", str(source))
    opening, final = {"Counter": {"done": False}}, {"Counter": {"done": True}}
    query = "Complete the outstanding work."
    trajectory = [
        {"role": "user", "content": query},
        {"role": "assistant", "content": "", "tools": [{"name": "counter_complete", "arguments": "{}"}]},
        {"role": "tool", "content": "", "tools": [{"name": "counter_complete", "result": '{"done": true}'}]},
        {"role": "assistant", "content": "Completed."},
    ]
    grade_spec = GradeSpec(subgoals=[CheckSpec("done", "The work is complete")])
    code = bind_grade_spec(grade_spec, '''def evaluate(trajectory, initial_state, final_state):
    return verdict({"done": (final_state["Counter"]["done"] is True, {})})
''')
    task = Task(query=query, covered=["phase_1"], validity_status="valid", grade_trustworthy=True, grade_fcn=code,
                reference=Attempt(trajectory=trajectory, final_state=final, termination_reason="assistant_final",
                                  judge=Judge(decision=True, evidence="The work is complete", check_results={"done": True})))
    start = "2026-10-19T08:00:00Z"
    turn = Turn(start_time=start, init_state=opening, final_state=final, next_state=final, best_task=task)
    scenario = Scenario(state=opening, phases=[Phase(id="phase_1", envs=["Counter"], status="done")], turns=[turn])
    sample = {"id": "qualified-counter", "envs": ["Counter"], "status": "finalized", "outcome": "succeeded",
              "scenarios": [asdict(scenario)]}
    sample["scenarios"][0]["turns"][0]["best_task"]["grade_spec"] = asdict(grade_spec)
    sample["scenarios"][0]["turns"][0]["best_task"]["spec"] = {
        "goal": query, "checks": [{"id": "done", "intent": "The work is complete"}],
    }
    _qualify_fixture(sample, manager)
    folder = tmp_path / "task" / "qualified-counter"
    try:
        save_task(sample, folder, manager)
    finally:
        manager.shutdown()
    return folder


@pytest.fixture
def two_phase_task(qualified_task):
    from src.data.task_bundle import save_task
    from src.tools.tool_manager import ToolManager

    sample = process_data.load_query_sample(qualified_task)
    scenario = sample["scenarios"][0]
    second = deepcopy(scenario["turns"][0])
    second["start_time"] = "2026-10-19T09:00:00Z"
    second["best_task"]["covered"] = ["phase_2"]
    second["best_task"]["query"] = "Complete the next work."
    second["best_task"]["reference"]["trajectory"][0]["content"] = "Complete the next work."
    scenario["phases"].append({"id": "phase_2", "envs": ["Counter"], "status": "done"})
    scenario["turns"].append(second)
    manager = ToolManager(str(qualified_task / "lifecycle.json"), check_determinism=False)
    try:
        _qualify_fixture(sample, manager)
        save_task(sample, qualified_task, manager)
    finally:
        manager.shutdown()
    return qualified_task


def test_registry_paths_are_relative_to_the_data_root(tmp_path, monkeypatch):
    monkeypatch.setenv("TOOLAGENT_ROOT", str(tmp_path))
    registry = tmp_path / "task" / "a" / "lifecycle.json"
    assert data_root.portable_path(registry) == "task/a/lifecycle.json"
    with pytest.raises(FileNotFoundError, match="TOOLAGENT_ROOT"):
        data_root.resolve_data_path("task/a/lifecycle.json")
    registry.parent.mkdir(parents=True)
    registry.write_text("{}")
    assert data_root.resolve_data_path("task/a/lifecycle.json") == str(registry.resolve())
    assert data_root.portable_path("/elsewhere/lifecycle.json") == "/elsewhere/lifecycle.json"
    assert data_root.resolve_data_path("/old/abs/lifecycle.json") == "/old/abs/lifecycle.json"


@pytest.mark.parametrize("validity, judge, accepted", [("valid", True, True), ("pending", True, False),
                                                     ("valid", False, False), ("valid", None, False)])
def test_sft_retains_validity_and_reference_judge_gates(qualified_task, validity, judge, accepted):
    from src.tools.tool_manager import ToolManager

    sample = process_data.load_query_sample(qualified_task)
    task = sample["scenarios"][0]["turns"][0]["best_task"]
    task.update(validity_status=validity, grade_trustworthy=False)
    task["reference"]["judge"] = {"decision": judge} if judge is not None else {}
    manager = ToolManager(str(qualified_task / "lifecycle.json"), check_determinism=False)
    try:
        rows = process_data.convert_to_swift_format(sample, manager)
        assert len(rows) == int(accepted)
        if accepted:
            assert any(message["role"] == "tool_call" and message["loss"] for message in rows[0]["messages"])
    finally:
        manager.shutdown()


def test_manifest_lists_files_filters_and_exclusions(tmp_path):
    data = tmp_path / "a.jsonl"
    data.write_text("{}\n")
    log = process_data.ExportLog()
    log.counts["turns_seen"] = 2
    log.excluded.append({"task": "f", "phase": "phase_1", "reason": "untrusted"})
    samples = [("p", {"plan": {"run_id": "r1"}}), ("q", {"plan": {}})]
    path = tmp_path / "manifest.json"
    process_data.write_manifest(path, samples, [("slime", "train", data, [{}]), ("slime", "val", tmp_path / "none", [])],
                                {"slime": log})
    manifest = json.loads(path.read_text())
    assert manifest["samples_loaded"] == 2 and manifest["source_runs"] == ["r1"]
    assert manifest["filters"] == {"slime": {"turns_seen": 2}} and manifest["excluded"] == log.excluded
    assert manifest["files"][str(data)]["rows"] == 1 and manifest["files"][str(data)]["sha256"]
    assert manifest["files"][str(tmp_path / "none")]["sha256"] is None


def test_valid_qualification_exports_without_modifying_saved_tasks(qualified_task):
    sample = process_data.load_query_sample(qualified_task)
    saved_files = {path: path.read_bytes() for path in qualified_task.rglob("*") if path.is_file()}
    rows = process_data.convert_to_slime_format(sample)
    assert [row["id"] for row in rows] == ["qualified-counter:phase_1"]
    assert all(path.read_bytes() == contents for path, contents in saved_files.items())


@pytest.mark.parametrize("evidence_group", ["cases", "audit_cases"])
def test_rl_rejects_whole_correct_check_failing_evidence_with_valid_hashes(qualified_task, evidence_group):
    from src.gen.grade_gen.evidence import qualification_evidence_digest, stamp_case
    from src.gen.query_gen.execute import replay_public_calls
    from src.gen.query_gen.query import Task
    from src.tools.tool_manager import ToolManager

    sample = process_data.load_query_sample(qualified_task)
    turn = sample["scenarios"][0]["turns"][0]
    task = sample["scenarios"][0]["turns"][0]["best_task"]
    construction = task["construction"]
    case = {
        **deepcopy(task["reference"]), "id": "valid_alternative", "provenance": "alternative",
        "judge_decision": False, "check_results": {"done": False}, "request_satisfied": True,
        "judge_evidence": "The outstanding work is complete despite the check's rejected route.",
    }
    manager = ToolManager(sample["environment_config_path"], check_determinism=False)
    try:
        assert replay_public_calls(manager, turn["init_state"], ["Counter"], "export-alternative",
                                   case["trajectory"], case["final_state"], 3) == ""
    finally:
        manager.shutdown()
    stamp_case(Task(covered=task["covered"], construction=construction), case, replay_verified=True)
    construction[evidence_group] = [case]
    construction["qualification"]["evidence_sha256"] = qualification_evidence_digest(task)
    log = process_data.ExportLog()

    assert process_data.convert_to_slime_format(sample, log=log) == []
    assert log.excluded[0]["reason"] == "overrestrictive_contract"


@pytest.mark.parametrize("mutation, reason", [
    ("source", "stale_grade_fcn_sha256"), ("receipt", "missing_qualification"),
    ("input", "stale_input_identity"), ("evidence", "stale_evidence_sha256"),
    ("missing_input", "missing_input_identity"),
    ("invalid", "invalid_reference"), ("judge", "invalid_reference"),
    ("drop", "assessment_drop"), ("disputed", "assessment_disputed"),
    ("unbound_keep_dispute", "assessment_disputed"),
])
def test_rl_excludes_stale_unreviewed_and_negative_sources(qualified_task, mutation, reason):
    sample = process_data.load_query_sample(qualified_task)
    turn = sample["scenarios"][0]["turns"][0]
    task, construction = turn["best_task"], turn["best_task"]["construction"]
    source = construction["qualification"]["grade_fcn_sha256"]
    if mutation == "source":
        task["grade_fcn"] += "\n# replacement\n"
    elif mutation == "receipt":
        construction.pop("qualification")
    elif mutation == "missing_input":
        construction.pop("input_identity")
    elif mutation == "input":
        turn["init_state"]["Counter"]["done"] = True
    elif mutation == "evidence":
        task["reference"]["trajectory"][-1]["content"] = "Changed reply."
    elif mutation == "invalid":
        task["validity_status"] = "invalid"
    elif mutation == "judge":
        task["reference"]["judge"]["decision"] = False
    elif mutation == "drop":
        construction["assessment_review"] = {"verdict": "drop", "grade_fcn_sha256": source}
    else:
        construction["assessments"] = [{"identity": {"grade_fcn_sha256": source},
                                         "trials": [{"outcome": "disputed"}]}]
        if mutation == "unbound_keep_dispute":
            construction["assessment_review"] = {"verdict": "keep"}
    log = process_data.ExportLog()
    assert process_data.convert_to_slime_format(sample, log=log) == []
    assert log.excluded[0]["reason"] == reason


def test_stale_review_cannot_certify_replacement(qualified_task):
    sample = process_data.load_query_sample(qualified_task)
    task = sample["scenarios"][0]["turns"][0]["best_task"]
    old = task["construction"]["qualification"]["grade_fcn_sha256"]
    task["grade_fcn"] += "\n# replacement\n"
    task["construction"]["assessment_review"] = {"verdict": "keep", "grade_fcn_sha256": old}
    assert process_data.convert_to_slime_format(sample) == []


@pytest.mark.parametrize("reference", [{}, {"trajectory": []},
    {"trajectory": [{"role": "assistant", "content": "Done."}]}])
def test_rl_excludes_unjudged_reference_objects(qualified_task, reference):
    sample = process_data.load_query_sample(qualified_task)
    sample["scenarios"][0]["turns"][0]["best_task"]["reference"] = reference
    log = process_data.ExportLog()
    assert process_data.convert_to_slime_format(sample, log=log) == []
    assert log.excluded[0]["reason"] == "invalid_reference"


@pytest.mark.parametrize("field", ["grade_fcn_sha256", "contract_sha256", "grade_spec_sha256", "evidence_sha256", "input_sha256"])
def test_missing_receipt_hash_is_excluded(qualified_task, field):
    sample = process_data.load_query_sample(qualified_task)
    sample["scenarios"][0]["turns"][0]["best_task"]["construction"]["qualification"].pop(field)
    log = process_data.ExportLog()
    assert process_data.convert_to_slime_format(sample, log=log) == []
    assert log.excluded[0]["reason"] == "missing_" + field


def test_export_verifies_inputs_once_per_selected_turn(qualified_task, monkeypatch):
    sample = process_data.load_query_sample(qualified_task)
    original = process_data.candidate_input_identity
    calls = []

    def checked(*args, **kwargs):
        calls.append(kwargs["query"])
        return original(*args, **kwargs)

    monkeypatch.setattr(process_data, "candidate_input_identity", checked)
    assert len(process_data.convert_to_slime_format(sample)) == 1
    assert calls == [sample["scenarios"][0]["turns"][0]["best_task"]["query"]]


def test_rl_export_verifies_history_across_scenarios(qualified_task):
    from src.tools.tool_manager import ToolManager

    sample = process_data.load_query_sample(qualified_task)
    later = deepcopy(sample["scenarios"][0])
    later["phases"][0]["id"] = "phase_2"
    later["turns"][0]["best_task"]["covered"] = ["phase_2"]
    sample["scenarios"].append(later)
    manager = ToolManager(sample["environment_config_path"], check_determinism=False)
    try:
        _qualify_fixture(sample, manager)
        log = process_data.ExportLog()
        rows = process_data.convert_to_slime_format(sample, tool_manager=manager, log=log)
    finally:
        manager.shutdown()
    assert [row["metadata"]["phase_id"] for row in rows] == ["phase_1", "phase_2"]
    assert not log.excluded
    assert rows[1]["prompt"][1]["content"] == rows[0]["prompt"][-1]["content"]


def test_source_exclusion_report_blocks_rl_without_mutating_tasks_or_sft(qualified_task, tmp_path):
    from src.tools.tool_manager import ToolManager

    sample = process_data.load_query_sample(qualified_task)
    saved = deepcopy(sample)
    source = sample["scenarios"][0]["turns"][0]["best_task"]["construction"]["qualification"]["grade_fcn_sha256"]
    report = tmp_path / "quarantine.json"
    report.write_text(json.dumps({"sources": [{"grade_fcn_sha256": source}]}))
    log = process_data.ExportLog.from_source_exclusions(report)
    assert process_data.convert_to_slime_format(sample, log=log) == []
    assert log.excluded[0]["reason"] == "source_exclusion"
    manager = ToolManager(str(qualified_task / "lifecycle.json"), check_determinism=False)
    try:
        assert len(process_data.convert_to_swift_format(sample, manager)) == 1
    finally:
        manager.shutdown()
    assert sample == saved
    manifest = tmp_path / "manifest.json"
    process_data.write_manifest(manifest, [("saved", sample)], [], {"slime": log})
    result = json.loads(manifest.read_text())
    assert set(result["source_exclusions"]) == process_data._QUARANTINED_SOURCES | {source}
    assert result["excluded"] == log.excluded


def test_task_exclusions_filter_exact_phase_and_current_reward_source(qualified_task, tmp_path):
    from src.grade.scanner import _files, _hash, scan_task_phases

    input_digest = _hash(_files(scan_task_phases([qualified_task])[0], diagnostics=True))
    sample = process_data.load_query_sample(qualified_task)
    turn = sample["scenarios"][0]["turns"][0]
    source = turn["best_task"]["construction"]["qualification"]["grade_fcn_sha256"]
    path = tmp_path / "task-exclusions.json"
    path.write_text(json.dumps({"sources": [], "tasks": [{"lifecycle_id": sample["id"],
        "phase": "phase_0", "grade_fcn_sha256": source, "input_sha256": input_digest}]}))
    log = process_data.ExportLog.from_source_exclusions(path)
    assert process_data.convert_to_slime_format(sample, log=log) == []
    assert log.excluded[0]["reason"] == "task_quality_exclusion"

    path.write_text(json.dumps({"sources": [], "tasks": [{"lifecycle_id": sample["id"],
        "phase": "phase_9", "grade_fcn_sha256": source, "input_sha256": input_digest}]}))
    assert len(process_data.convert_to_slime_format(sample, log=process_data.ExportLog.from_source_exclusions(path))) == 1

    path.write_text(json.dumps({"sources": [], "tasks": [{"lifecycle_id": sample["id"],
        "phase": "phase_0", "grade_fcn_sha256": "a" * 64, "input_sha256": input_digest}]}))
    assert len(process_data.convert_to_slime_format(sample, log=process_data.ExportLog.from_source_exclusions(path))) == 1


@pytest.mark.parametrize("save_corrected", [False, True])
def test_stale_task_exclusion_does_not_reject_corrected_requalified_input(qualified_task, tmp_path, save_corrected):
    from src.grade.scanner import _files, _hash, scan_task_phases
    from src.data.task_bundle import save_task
    from src.tools.tool_manager import ToolManager

    phase = scan_task_phases([qualified_task])[0]
    source = hashlib.sha256((phase.folder / "reward.py").read_bytes()).hexdigest()
    path = tmp_path / "stale-task-exclusion.json"
    path.write_text(json.dumps({"tasks": [{"lifecycle_id": phase.lifecycle_id, "phase": phase.phase,
        "grade_fcn_sha256": source, "input_sha256": _hash(_files(phase, diagnostics=True))}]}))
    corrected = process_data.load_query_sample(qualified_task)
    corrected["scenarios"][0]["turns"][0]["best_task"]["query"] += " Any supported completion route is allowed."
    manager = ToolManager(str(qualified_task / "lifecycle.json"), check_determinism=False)
    try:
        _qualify_fixture(corrected, manager)
        if save_corrected:
            save_task(corrected, qualified_task, manager)
        effective = process_data.load_query_sample(qualified_task) if save_corrected else corrected
        log = process_data.ExportLog.from_source_exclusions(path)
        rows = process_data.convert_to_slime_format(effective, tool_manager=manager, log=log)
    finally:
        manager.shutdown()
    assert hashlib.sha256((phase.folder / "reward.py").read_bytes()).hexdigest() == source
    assert len(rows) == 1
    assert not log.excluded


def test_inplace_phase_grade_filters_rl_and_sft_until_input_changes(qualified_task):
    from src.data.task_bundle import save_task
    from src.grade.scanner import phase_input_sha256
    from src.tools.tool_manager import ToolManager

    phase_dir = qualified_task / "phase_0"
    source = hashlib.sha256((phase_dir / "reward.py").read_bytes()).hexdigest()
    (phase_dir / "grade.json").write_text(json.dumps({
        "lifecycle_id": "qualified-counter", "phase": "phase_0",
        "input_sha256": phase_input_sha256(phase_dir), "grade_fcn_sha256": source,
        "decision": {"status": "failed", "verdict": "exclude_low_quality", "owner": "task",
                     "eval_grade_safe": False, "sft_reference_safe": False},
    }))
    sample = process_data.load_query_sample(qualified_task)
    rl_log = process_data.ExportLog()
    assert process_data.convert_to_slime_format(sample, log=rl_log) == []
    assert rl_log.excluded[0]["reason"] == "grade_failed"

    manager = ToolManager(str(qualified_task / "lifecycle.json"), check_determinism=False)
    try:
        sft_log = process_data.ExportLog()
        assert process_data.convert_to_swift_format(sample, manager, log=sft_log) == []
        assert sft_log.excluded[0]["reason"] == "grade_failed"

        sample["scenarios"][0]["turns"][0]["best_task"]["query"] += " Any supported completion route is allowed."
        _qualify_fixture(sample, manager)
        save_task(sample, qualified_task, manager)
        refreshed = process_data.load_query_sample(qualified_task)
        assert len(process_data.convert_to_slime_format(refreshed, tool_manager=manager)) == 1
    finally:
        manager.shutdown()


@pytest.mark.parametrize("review, trials, expected", [
    ({"verdict": "keep"}, [], ""),
    ({"verdict": "drop"}, [], "drop"),
    ({"verdict": "keep", "grade_fcn_sha256": "old"}, [{"outcome": "disputed"}], "disputed"),
    ({"verdict": "keep", "grade_fcn_sha256": "current"}, [], "keep"),
    ({"verdict": "keep", "grade_fcn_sha256": "current"}, [{"outcome": "disputed"}], "disputed"),
])
def test_assessment_decisions_require_current_source_to_certify(review, trials, expected):
    from src.data.task_bundle import assessment_verdict

    assert assessment_verdict({"qualification": {"grade_fcn_sha256": "current"},
        "assessment_review": review, "assessments": [{"trials": trials}]}) == expected


@pytest.mark.parametrize("flag", [None, False, 1, "true"])
def test_rl_requires_the_literal_saved_qualified_flag(qualified_task, flag):
    sample = process_data.load_query_sample(qualified_task)
    task = sample["scenarios"][0]["turns"][0]["best_task"]
    if flag is None:
        task.pop("grade_trustworthy")
    else:
        task["grade_trustworthy"] = flag
    log = process_data.ExportLog()
    assert process_data.convert_to_slime_format(sample, log=log) == []
    assert log.counts["rejected_untrusted"] == 1


@pytest.mark.parametrize("field, value, reason", [
    ("grade_fcn", None, "missing_grade_fcn"), ("grade_fcn", "", "missing_grade_fcn"),
    ("grade_fcn", 123, "missing_grade_fcn"), ("reference", None, "invalid_reference"),
    ("grade_fcn", " \n\t", "missing_grade_fcn"),
    ("reference", [], "invalid_reference"),
])
def test_qualified_rl_tasks_still_require_grader_and_reference(qualified_task, field, value, reason):
    sample = process_data.load_query_sample(qualified_task)
    task = sample["scenarios"][0]["turns"][0]["best_task"]
    task[field] = value
    sample.pop("environment_config_path")
    log = process_data.ExportLog()
    assert process_data.convert_to_slime_format(sample, log=log) == []
    assert log.counts["rejected_" + reason] == 1


def test_exported_rows_carry_clock_and_saved_qualification(qualified_task):
    sample = process_data.load_query_sample(qualified_task)
    start = sample["scenarios"][0]["turns"][0]["start_time"]
    log = process_data.ExportLog()
    rows = process_data.convert_to_slime_format(sample, log=log)
    assert rows
    row = rows[0]
    meta = row["metadata"]
    system = row["prompt"][0]["content"]
    assert system.endswith(f"Current time: {start}") and meta["start_time"] == start
    assert "environment_config_path" not in meta
    assert meta["envs"]
    for env, binding in meta["envs"].items():
        assert binding["path"] == f"task/{qualified_task.name}/envs/{env}.py"
        assert binding["sha256"] == hashlib.sha256((qualified_task / "envs" / f"{env}.py").read_bytes()).hexdigest()
    assert "Author" not in meta["envs"] and "Clock" not in meta["envs"]
    assert meta["grade_trustworthy"] is True
    assert meta["qualification"]["grade_fcn_sha256"] == meta["grade_fcn_sha256"]
    assert meta["qualification"]["input_sha256"] == meta["input_identity"]["digest"]
    assert row["id"] == f"{sample['id']}:{meta['phase_id']}"
    assert meta["difficulty"]["level"] == "unassessed"
    assert meta["difficulty"]["unknown_effects"] == 1
    assert meta["difficulty"]["calibration"] == "unmeasured"
    assert log.counts["exported"] >= 1


@pytest.mark.parametrize("name", ["author_apply_changes", "clock_set_time"])
@pytest.mark.parametrize("source", ["reference", "history", "response"])
@pytest.mark.parametrize("format", ["slime", "sft"])
def test_training_export_rejects_builtin_calls_in_references_and_history(qualified_task, name, source, format):
    from src.tools.tool_manager import ToolManager

    sample = process_data.load_query_sample(qualified_task)
    scenario = sample["scenarios"][0]
    turn = scenario["turns"][0]
    if source == "history":
        turn = deepcopy(turn)
        scenario["turns"].insert(0, turn)
        sample["task_selection"] = {"scenario": 0, "turn": 1}
    trajectory = turn["best_task"]["reference"]["trajectory"]
    # Include an orphan response too: frozen history exports named results independently of calls.
    role = "tool" if source == "response" else "assistant"
    trajectory.insert(1, {"role": role, "content": "", "tools": [
        {"name": name, "arguments": "{}", "result": "{}"},
    ]})
    manager = ToolManager(str(qualified_task / "lifecycle.json"), check_determinism=False)
    try:
        with pytest.raises(ValueError, match=f"Builtin tool {name}"):
            if format == "slime":
                process_data.convert_to_slime_format(sample, tool_manager=manager)
            else:
                process_data.convert_to_swift_format(sample, manager)
    finally:
        manager.shutdown()


@pytest.mark.parametrize("name", ["Author", "Clock", "author", "clock"])
@pytest.mark.parametrize("scope", ["active", "initial_state", "final_state", "fallback"])
def test_training_export_rejects_builtin_environments(qualified_task, name, scope):
    from src.tools.tool_manager import ToolManager

    sample = process_data.load_query_sample(qualified_task)
    scenario = sample["scenarios"][0]
    turn = scenario["turns"][0]
    if scope in {"active", "initial_state"}:
        turn["init_state"][name] = {}
        if scope == "active":
            scenario["phases"][0]["envs"].append(name)
    elif scope == "final_state":
        turn["best_task"]["reference"]["final_state"][name] = {}
    else:
        scenario["phases"][0]["envs"] = []
        sample["envs"].append(name)
    manager = ToolManager(str(qualified_task / "lifecycle.json"), check_determinism=False)
    try:
        with pytest.raises(ValueError, match=f"Builtin environment {name}"):
            process_data.convert_to_slime_format(sample, tool_manager=manager)
        with pytest.raises(ValueError, match=f"Builtin environment {name}"):
            process_data.convert_to_swift_format(sample, manager)
        with pytest.raises(ValueError, match=f"Builtin environment {name}"):
            process_data._snapshot_paths(sample, ["Counter", name], manager)
    finally:
        manager.shutdown()


@pytest.mark.parametrize("reverse", [False, True])
def test_overlapping_input_roots_load_each_task_once(qualified_task, reverse):
    roots = [qualified_task.parent, qualified_task, qualified_task / "lifecycle.json",
             qualified_task / "phase_0", qualified_task / "phase_0" / "task.json"]
    alias = qualified_task.parent / "registry-alias.json"
    alias.symlink_to(qualified_task / "lifecycle.json")
    roots.append(alias)
    samples = process_data.load_raw_data(list(reversed(roots)) if reverse else roots)
    assert len(samples) == 1
    assert not samples[0][1].get("task_selection")
    rows = process_data.convert_to_slime_data(samples, None)
    assert [row["id"] for row in rows] == ["qualified-counter:phase_1"]


def test_multiple_distinct_input_roots_export_saved_qualified_tasks(tmp_path, qualified_task):
    import shutil

    second_root = tmp_path / "tasks_2"
    second_task = second_root / "qualified-counter-two"
    shutil.copytree(qualified_task, second_task)
    lifecycle_path = second_task / "lifecycle.json"
    lifecycle = json.loads(lifecycle_path.read_text())
    lifecycle["id"] = "qualified-counter-two"
    lifecycle_path.write_text(json.dumps(lifecycle))
    samples = process_data.load_raw_data([qualified_task.parent, second_root, second_task])
    assert len(samples) == 2
    rows = process_data.convert_to_slime_data(samples, None)
    assert sorted(row["id"] for row in rows) == ["qualified-counter-two:phase_1", "qualified-counter:phase_1"]


def test_raw_samples_sharing_a_registry_are_not_deduplicated(tmp_path, qualified_task):
    root = tmp_path / "raw"
    root.mkdir()
    for name in ("first", "second"):
        sample = process_data.load_query_sample(qualified_task)
        sample["id"] = name
        (root / f"{name}.json").write_text(json.dumps(sample))
    samples = process_data.load_raw_data([root, root / "first.json"])
    rows = process_data.convert_to_slime_data(samples, None)
    assert sorted(row["id"] for row in rows) == ["first:phase_1", "second:phase_1"]


@pytest.mark.parametrize("whole_lifecycle", [False, True])
def test_multiple_phase_roots_preserve_selection_and_history(two_phase_task, whole_lifecycle):
    roots = [two_phase_task / "phase_1", two_phase_task / "phase_0", two_phase_task / "phase_1" / "task.json"]
    if whole_lifecycle:
        roots.append(two_phase_task)
    samples = process_data.load_raw_data(roots)
    rows = process_data.convert_to_slime_data(samples, None)
    assert sorted(row["id"] for row in rows) == ["qualified-counter:phase_1", "qualified-counter:phase_2"]
    second = next(row for row in rows if row["metadata"]["phase_id"] == "phase_2")
    assert [message["content"] for message in second["prompt"] if message["role"] == "user"] == [
        "Complete the outstanding work.", "Complete the next work.",
    ]
    calls = [message for message in second["prompt"] if message.get("tool_calls")]
    assert calls[0]["tool_calls"][0]["function"]["arguments"] == {}
    assert second["metadata"]["start_time"] == "2026-10-19T09:00:00Z"
    assert set(second["metadata"]["envs"]) == {"Counter"}


def test_skipped_unqualified_phase_still_contributes_frozen_rl_history(two_phase_task):
    sample = process_data.load_query_sample(two_phase_task)
    sample["scenarios"][0]["turns"][0]["best_task"]["grade_trustworthy"] = False
    log = process_data.ExportLog()
    rows = process_data.convert_to_slime_format(sample, log=log)
    assert [row["id"] for row in rows] == ["qualified-counter:phase_2"]
    assert any(message["role"] == "assistant" and message["content"] == "Completed." for message in rows[0]["prompt"])
    assert log.excluded == [{"task": "qualified-counter", "phase": "phase_1", "reason": "untrusted"}]


def test_unselected_trusted_history_does_not_require_a_registry(two_phase_task):
    sample = process_data.load_query_sample(two_phase_task / "phase_1")
    sample["scenarios"][0]["turns"][1]["best_task"]["grade_trustworthy"] = False
    sample.pop("environment_config_path")
    log = process_data.ExportLog()
    assert process_data.convert_to_slime_format(sample, log=log) == []
    assert log.counts == {"turns_seen": 2, "skipped_not_selected_phase": 1, "rejected_untrusted": 1}


def test_standalone_sft_phase_masks_prior_reference_history(two_phase_task):
    from src.tools.tool_manager import ToolManager

    sample = process_data.load_query_sample(two_phase_task / "phase_1")
    manager = ToolManager(str(two_phase_task / "lifecycle.json"), check_determinism=False)
    try:
        rows = process_data.convert_to_swift_format(sample, manager)
        assert len(rows) == 1
        messages = rows[0]["messages"]
        assert [message["content"] for message in messages if message["role"] == "user"] == [
            "Complete the outstanding work.", "Complete the next work.",
        ]
        assert [message["loss"] for message in messages if message["role"] == "tool_call"] == [False, True]
    finally:
        manager.shutdown()


@pytest.mark.parametrize("trajectory", [None, []])
def test_sft_skips_unusable_reference_without_losing_later_rows(two_phase_task, trajectory):
    from src.tools.tool_manager import ToolManager

    sample = process_data.load_query_sample(two_phase_task)
    reference = sample["scenarios"][0]["turns"][0]["best_task"]["reference"]
    if trajectory is None:
        reference.pop("trajectory")
    else:
        reference["trajectory"] = trajectory
    manager = ToolManager(str(two_phase_task / "lifecycle.json"), check_determinism=False)
    try:
        rows = process_data.convert_to_swift_format(sample, manager)
        assert len(rows) == 1
        assert [message["content"] for message in rows[0]["messages"] if message["role"] == "user"] == ["Complete the next work."]
    finally:
        manager.shutdown()


def test_duplicate_row_ids_do_not_replace_an_existing_dataset(tmp_path, qualified_task):
    sample = process_data.load_query_sample(qualified_task)
    destination = tmp_path / "train.jsonl"
    destination.write_text("previous export\n")
    with pytest.raises(ValueError, match="Duplicate RL row id"):
        process_data.convert_to_slime_data([("first", sample), ("second", deepcopy(sample))], destination)
    assert destination.read_text() == "previous export\n"


@pytest.mark.parametrize("ratio", [-0.1, 1.1, float("nan"), float("inf")])
def test_invalid_partition_ratio_is_rejected(ratio):
    with pytest.raises(ValueError, match="between 0 and 1"):
        process_data.split_raw_data([], ratio)


def test_partition_is_order_independent_and_keeps_lifecycle_phases_together():
    samples = [(f"{name}/{phase}", {"id": name}) for name in ("a", "b", "c", "d") for phase in (0, 1)]
    train, val = process_data.split_raw_data(samples, 0.5)
    other_train, other_val = process_data.split_raw_data(list(reversed(samples)), 0.5)
    assert len(train) == len(val) == 4
    assert {path for path, _ in train} == {path for path, _ in other_train}
    assert {path for path, _ in val} == {path for path, _ in other_val}
    assert {sample["id"] for _, sample in train}.isdisjoint(sample["id"] for _, sample in val)


@pytest.mark.parametrize("option", ["--slime_output_val_path", "--swift_sft_output_path", "--manifest_path"])
def test_colliding_output_paths_cannot_overwrite_an_existing_dataset(tmp_path, monkeypatch, option):
    import sys

    destination = tmp_path / "train.jsonl"
    destination.write_text("previous export\n")
    monkeypatch.setattr(sys, "argv", ["process_data", "--slime_output_train_path", str(destination),
                                     option, str(destination)])
    with pytest.raises(ValueError, match="output paths must be distinct"):
        process_data.main()
    assert destination.read_text() == "previous export\n"


def test_sft_conversion_releases_each_loaded_environment_even_on_failure(tmp_path, monkeypatch):
    from types import SimpleNamespace

    closed = []
    monkeypatch.setattr(process_data, "_sample_tool_manager", lambda sample, manager:
                        SimpleNamespace(shutdown=lambda: closed.append(sample["id"])))

    def convert(sample, manager, **kwargs):
        if sample["id"] == "bad":
            raise ValueError("invalid reference")
        return [{"messages": []}]

    monkeypatch.setattr(process_data, "convert_to_swift_format", convert)
    rows = process_data.convert_to_swift_data([("a", {"id": "bad"}), ("b", {"id": "good"})], tmp_path / "sft.jsonl")
    assert rows == [{"messages": []}]
    assert closed == ["bad", "good"]


def test_swift_cli_writes_one_native_agent_row(qualified_task, tmp_path, monkeypatch):
    destination = tmp_path / "canonical-sft.jsonl"
    monkeypatch.setattr("sys.argv", ["process_data", "--raw_data_folder", str(qualified_task),
                                     "--swift_sft_output_path", str(destination)])
    process_data.main()
    rows = [json.loads(line) for line in destination.read_text().splitlines()]
    assert len(rows) == 1
    row = rows[0]
    assert {"assistant", "tool_call", "tool_response"} <= {m["role"] for m in row["messages"]}
    assert all(type(m["loss"]) is bool for m in row["messages"] if m["role"] in {"assistant", "tool_call"})
    assert isinstance(row["tools"], str) and json.loads(row["tools"])
    assert row["metadata"]["sft_tool_serialization"] == {
        "policy": "json-literals-v1",
        "backend": "ms-swift-native",
    }
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["files"][str(destination)]["kind"] == "sft"
    assert manifest["files"][str(destination)]["rows"] == 1


def _trajectory(*calls):
    return [{"role": "assistant", "tools": [{"name": name, "arguments": args}]} for name, args in calls]


def test_workload_uses_observed_effects_not_probe_or_tool_names():
    from src.data.process_data import _task_difficulty
    spec = {"checks": [{"id": "a"}, {"id": "b"}], "levers": [{"lever": "affected_set"}]}
    reads = [("Crm_read_account", {"account_id": "ACC-1"})] * 6
    write = ("Crm_update_account", json.dumps({"account_id": "ACC-1", "status": "closed", "note": "ok", "flag": True}))
    task = {"spec": spec, "construction": {"solver_probe": {"solved": True, "failed_checks": [], "calls": 3}}}
    trajectory = _trajectory(*reads, write)
    for step, changed in zip(trajectory, [False] * 6 + [True]):
        step["tools"][0]["state_changed"] = changed
    assert _task_difficulty(task, {"trajectory": trajectory}) == {
        "level": "easy", "source": "structure", "calibration": "unmeasured",
        "calls": 7, "writes": 1, "unknown_effects": 0,
        "observed_writes": 1, "observed_noops": 6, "write_values": 2,
        "capped_write_values": 2, "unique_write_tools": 1, "write_envs": 1,
        "checks": 2, "reference_calls": 7, "levers": ["affected_set"],
    }
    historical = _task_difficulty(task, {"trajectory": _trajectory(*reads, write)})
    assert historical["level"] == "unassessed" and historical["unknown_effects"] == 7
    assert historical["writes"] == 0
    assert _task_difficulty({"spec": spec}, {"trajectory": []})["level"] == "easy"


def test_workload_levels_score_write_work_and_checks():
    from src.gen.query_gen.complexity import workload_level
    # Single-write tasks stay easy even with bloated JSON payloads (capped per write)
    assert workload_level({"calls": 4, "writes": 1, "write_values": 29, "capped_write_values": 6,
                             "unique_write_tools": 1, "write_envs": 1}, 2) == "easy"
    # Few capped write values stay easy even with many checks
    assert workload_level({"calls": 6, "writes": 2, "write_values": 6, "capped_write_values": 6,
                             "unique_write_tools": 2, "write_envs": 1}, 6) == "easy"
    # Two-write JSON bloat (0036/p0 pattern) stays medium, not hard
    assert workload_level({"calls": 8, "writes": 2, "write_values": 25, "capped_write_values": 12,
                             "unique_write_tools": 2, "write_envs": 1}, 3) == "medium"
    # Concise multi-env 3-write task is hard without a calls<=5 cliff
    assert workload_level({"calls": 5, "writes": 3, "write_values": 15, "capped_write_values": 15,
                             "unique_write_tools": 3, "write_envs": 2}, 3) == "hard"
    # Preservation checks do not inflate state-check bonus
    checks = [{"evidence_kind": "state"}, {"evidence_kind": "preservation"}, {"evidence_kind": "preservation"}]
    assert workload_level({"calls": 5, "writes": 2, "write_values": 8, "capped_write_values": 8,
                             "unique_write_tools": 2, "write_envs": 1}, checks) == "easy"


def test_profile_counts_nested_write_values_and_skips_reads():
    from src.gen.query_gen.complexity import reference_profile
    trajectory = _trajectory(
        ("Desk_check_in_guest", {"guest": {"id": "G-17", "rooms": ["R-101", "R-102"]}, "count": 2}),
        ("Desk_check_availability", {"room": "R-101"}),
        ("Desk_list_rooms", {}),
    )
    for step, changed in zip(trajectory, [True, False, False]):
        step["tools"][0]["state_changed"] = changed
    assert reference_profile(trajectory) == {
        "calls": 3, "writes": 1, "unknown_effects": 0,
        "observed_writes": 1, "observed_noops": 2,
        "source": "structure", "calibration": "unmeasured", "write_values": 3,
        "capped_write_values": 3, "unique_write_tools": 1, "write_envs": 1,
    }


def test_export_quality_distinguishes_reviewed_decisions_from_authored_levers():
    task = {"spec": {"levers": [{"lever": "history"}, {"lever": "derivation"}]}, "construction": {"judges": {
        "review": {"items": {
            "quality": {"family": "planning_allocation", "presentation": "brief",
                        "naturalness": "", "intent_drift": "", "decision_delta": ""},
            "levers": [
                {"lever": "history", "decision": "Honor the earlier reservation.",
                 "evidence": "Prior booking consumes the available slot.", "leak": ""},
                {"lever": "derivation", "decision": "", "evidence": "", "leak": "Use the supplied total."},
                {"lever": "reconciliation", "decision": " ", "evidence": "\n", "leak": ""},
                {"lever": "ordering", "decision": "Choose an order.", "evidence": "", "leak": ""},
                {"lever": "prerequisite", "decision": None, "evidence": None, "leak": None},
            ],
        }},
    }}}
    quality = process_data._task_metrics(task, {})["quality"]
    assert quality["family"] == "planning_allocation" and quality["realized_levers"] == ["history"]
    assert quality["source"] == "review" and quality["calibration"] == "unmeasured"
    assert "quality" not in process_data._task_metrics({"spec": task["spec"]}, {})


def test_bundled_rows_resolve_to_their_own_env_snapshots(tmp_path, monkeypatch):
    from src.data.process_data import bundle_environments
    folder = tmp_path / "root" / "task" / "b_0000"
    (folder / "envs").mkdir(parents=True)
    (folder / "envs" / "Env.py").write_text("old snapshot")
    # A portable training bundle needs no registry or lifecycle files.
    monkeypatch.setenv("TOOLAGENT_ROOT", str(tmp_path / "root"))
    binding = {"path": "task/b_0000/envs/Env.py", "sha256": hashlib.sha256(b"old snapshot").hexdigest()}
    rows = [{"metadata": {"envs": {"Env": binding}}}] * 2
    assert bundle_environments(rows, tmp_path / "out") == 1
    relative = f"envs/Env_{binding['sha256']}.py"
    assert (tmp_path / "out" / relative).read_text() == "old snapshot"
    assert binding["path"] == relative
    assert not (tmp_path / "out" / "task").exists()
    assert rows[0]["metadata"]["envs"]["Env"] == binding
    monkeypatch.setenv("TOOLAGENT_ROOT", str(tmp_path / "out"))
    assert bundle_environments(rows, tmp_path / "out") == 1
    assert list((tmp_path / "out").rglob("*.py")) == [tmp_path / "out" / relative]


def test_bundling_deduplicates_identical_sources_and_keeps_distinct_versions(tmp_path, monkeypatch):
    root, destination = tmp_path / "root", tmp_path / "out"
    rows, originals = [], {}
    for folder, source in (("task/a", b"version one"), ("tasks/b", b"version one"),
                           ("tasks/c", b"version two")):
        relative = f"{folder}/envs/Env.py"
        path = root / relative
        path.parent.mkdir(parents=True)
        path.write_bytes(source)
        originals[path] = source
        rows.append({"id": folder, "prompt": [{"role": "user", "content": "Keep the task"}],
                     "metadata": {"initial_state": {"Env": {"value": 1}}, "grade_fcn": "saved grader",
                                  "envs": {"Env": {"path": relative, "sha256": hashlib.sha256(source).hexdigest()}}}})
    original_rows = deepcopy(rows)
    monkeypatch.setenv("TOOLAGENT_ROOT", str(root))
    assert process_data.bundle_environments(rows, destination) == 2
    bindings = [row["metadata"]["envs"]["Env"] for row in rows]
    assert bindings[0]["path"] == bindings[1]["path"] != bindings[2]["path"]
    assert all(binding["path"] == f"envs/Env_{binding['sha256']}.py" for binding in bindings)
    for original, after, binding in zip(original_rows, rows, bindings):
        before = deepcopy(original)
        assert (destination / binding["path"]).read_bytes() == originals[root / before["metadata"]["envs"]["Env"]["path"]]
        before["metadata"]["envs"]["Env"]["path"] = binding["path"]
        assert before == after
    assert all(path.read_bytes() == source for path, source in originals.items())
    assert process_data.bundle_environments(original_rows, destination) == 2
    assert original_rows == rows
    assert len(list(destination.rglob("*.py"))) == 2


def test_bundling_keeps_environment_names_for_identical_source_bytes(tmp_path, monkeypatch):
    source = tmp_path / "source.py"
    source.write_bytes(b"shared source")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    rows = [{"metadata": {"envs": {
        name: {"path": "source.py", "sha256": digest} for name in ("Desk", "Warehouse")
    }}}]
    monkeypatch.setenv("TOOLAGENT_ROOT", str(tmp_path))
    destination = tmp_path / "out"
    assert process_data.bundle_environments(rows, destination) == 2
    for name, binding in rows[0]["metadata"]["envs"].items():
        assert binding["path"] == f"envs/{name}_{digest}.py"
        assert (destination / binding["path"]).read_bytes() == b"shared source"


@pytest.mark.parametrize("name", ["../Desk", "/Desk", "Desk/Other", "Desk_Other", ""])
def test_bundling_rejects_invalid_environment_filenames(tmp_path, monkeypatch, name):
    source = tmp_path / "source.py"
    source.write_bytes(b"source")
    rows = [{"metadata": {"envs": {
        name: {"path": "source.py", "sha256": hashlib.sha256(b"source").hexdigest()}
    }}}]
    monkeypatch.setenv("TOOLAGENT_ROOT", str(tmp_path))
    with pytest.raises(ValueError, match="Invalid bundled environment name"):
        process_data.bundle_environments(rows, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_bundle_destination_cannot_redirect_writes_outside_dataset(tmp_path, qualified_task):
    rows = process_data.convert_to_slime_format(process_data.load_query_sample(qualified_task))
    original = deepcopy(rows)
    destination, outside = tmp_path / "bundle", tmp_path / "outside"
    destination.mkdir()
    outside.mkdir()
    (destination / "envs").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="Bundle destination envs"):
        process_data.bundle_environments(rows, destination)
    assert rows == original
    assert not list(outside.iterdir())


def test_bundle_write_failure_keeps_all_row_bindings_and_source_files(tmp_path, monkeypatch):
    root = tmp_path / "root"
    root.mkdir()
    rows = []
    for name in ("one", "two"):
        (root / f"{name}.py").write_text(name)
        rows.append({"metadata": {"envs": {"Env": {"path": f"{name}.py", "sha256": hashlib.sha256(name.encode()).hexdigest()}}}})
    original_rows = deepcopy(rows)
    monkeypatch.setenv("TOOLAGENT_ROOT", str(root))
    write, written = process_data.atomic_write, []

    def fail_second_write(path, source):
        if written:
            raise OSError("bundle destination unavailable")
        write(path, source)
        written.append(path)

    monkeypatch.setattr(process_data, "atomic_write", fail_second_write)
    with pytest.raises(OSError, match="bundle destination unavailable"):
        process_data.bundle_environments(rows, tmp_path / "out")
    assert rows == original_rows
    assert (root / "one.py").read_text() == "one"
    assert (root / "two.py").read_text() == "two"


def test_bundling_verifies_all_hashes_and_paths_before_copying(tmp_path, monkeypatch):
    from src.data.process_data import bundle_environments
    (tmp_path / "root" / "envs").mkdir(parents=True)
    (tmp_path / "root" / "envs" / "Env.py").write_text("source")
    monkeypatch.setenv("TOOLAGENT_ROOT", str(tmp_path / "root"))
    good = {"path": "envs/Env.py", "sha256": hashlib.sha256(b"source").hexdigest()}
    for path in ("envs/Env.py", "../Env.py"):
        with pytest.raises(ValueError):
            bundle_environments([{"metadata": {"envs": {"Good": good, "Bad": {"path": path, "sha256": "0" * 64}}}}],
                                tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_bundling_accepts_frozen_tasks_outside_the_data_root(tmp_path, monkeypatch, qualified_task):
    root = tmp_path / "other-root"
    root.mkdir()
    monkeypatch.setenv("TOOLAGENT_ROOT", str(root))
    rows = process_data.convert_to_slime_format(process_data.load_query_sample(qualified_task))
    assert Path(rows[0]["metadata"]["envs"]["Counter"]["path"]).is_absolute()
    destination = tmp_path / "bundle"
    assert process_data.bundle_environments(rows, destination) == 1
    binding = rows[0]["metadata"]["envs"]["Counter"]
    assert binding["path"] == f"envs/Counter_{binding['sha256']}.py"
    assert (destination / binding["path"]).read_bytes() == (qualified_task / "envs" / "Counter.py").read_bytes()


def test_rl_export_rejects_shared_environment_bindings(tmp_path, qualified_task):
    sample = process_data.load_query_sample(qualified_task)
    sample["environment_config_path"] = str(tmp_path / "registry.json")
    (tmp_path / "registry.json").write_text("{}")
    with pytest.raises(ValueError, match="frozen environment_bindings"):
        process_data._snapshot_paths(sample, ["Counter"], object())


def test_bundled_export_loads_without_any_registry(tmp_path, monkeypatch, qualified_task):
    from src.tools import tool_manager as managers

    rows = process_data.convert_to_slime_format(process_data.load_query_sample(qualified_task))
    assert rows
    bundled = tmp_path / "bundled"
    process_data.bundle_environments(rows, bundled)
    monkeypatch.setenv("TOOLAGENT_ROOT", str(bundled))
    monkeypatch.setattr(managers, "_SNAPSHOT_MANAGERS", type(managers._SNAPSHOT_MANAGERS)())
    try:
        for row in rows:
            manager = managers.get_snapshot_tool_manager(row["metadata"]["envs"])
            assert set(manager.servers) == set(row["metadata"]["envs"])
            assert not manager.builtin_servers
            assert manager.filter_tools(list(row["metadata"]["envs"]))
    finally:
        for manager in managers._SNAPSHOT_MANAGERS.values():
            manager.shutdown()


def test_snapshot_export_failure_does_not_replace_dataset(tmp_path, qualified_task):
    import shutil

    copied = tmp_path / "copied-task"
    shutil.copytree(qualified_task, copied)
    registry_path = copied / "lifecycle.json"
    registry = json.loads(registry_path.read_text())
    registry["environment_bindings"]["Counter"]["sha256"] = "0" * 64
    registry_path.write_text(json.dumps(registry))
    destination = tmp_path / "train.jsonl"
    destination.write_text("previous export\n")
    with pytest.raises(ValueError, match="snapshot SHA-256 mismatch"):
        process_data.convert_to_slime_data([(str(copied), process_data.load_query_sample(copied))], destination)
    assert destination.read_text() == "previous export\n"


@pytest.mark.parametrize("escape", ["absolute", "traversal", "file_symlink", "directory_symlink"])
def test_frozen_path_escapes_are_rejected_before_module_import(tmp_path, qualified_task, escape):
    sample = process_data.load_query_sample(qualified_task)
    registry = qualified_task / "lifecycle.json"
    record = json.loads(registry.read_text())
    marker = tmp_path / "imported"
    outside = tmp_path / "outside"
    outside.mkdir()
    source = outside / "Counter.py"
    source.write_text(f"from pathlib import Path\nPath({str(marker)!r}).touch()\n")
    binding = record["environment_bindings"]["Counter"]
    binding["sha256"] = hashlib.sha256(source.read_bytes()).hexdigest()
    if escape == "absolute":
        binding["path"] = str(source)
    elif escape == "traversal":
        binding["path"] = "../../outside/Counter.py"
    elif escape == "file_symlink":
        frozen = qualified_task / "envs" / "Counter.py"
        frozen.unlink()
        frozen.symlink_to(source)
    else:
        envs = qualified_task / "envs"
        envs.rename(qualified_task / "original_envs")
        envs.symlink_to(outside, target_is_directory=True)
    registry.write_text(json.dumps(record))
    destination = tmp_path / "train.jsonl"
    destination.write_text("previous export\n")
    with pytest.raises(ValueError, match="task's frozen envs"):
        process_data.convert_to_slime_data([(str(qualified_task), sample)], destination)
    assert not marker.exists()
    assert destination.read_text() == "previous export\n"


def test_rl_export_requires_a_recorded_frozen_hash(tmp_path, qualified_task):
    registry = qualified_task / "lifecycle.json"
    record = json.loads(registry.read_text())
    record["environment_bindings"]["Counter"].pop("sha256")
    registry.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="SHA-256 hash"):
        process_data.convert_to_slime_format(process_data.load_query_sample(qualified_task))


def test_custom_manifest_does_not_move_the_bundle_root(tmp_path, monkeypatch, qualified_task):
    import sys

    out = tmp_path / "dataset"
    manifest = tmp_path / "reports" / "manifest.json"
    monkeypatch.setattr(sys, "argv", ["process_data", "--raw_data_folder", str(qualified_task),
        "--slime_output_train_path", str(out / "train.jsonl"),
        "--manifest_path", str(manifest), "--bundle_envs"])
    process_data.main()
    rows = [json.loads(line) for line in (out / "train.jsonl").read_text().splitlines()]
    assert rows and manifest.is_file()
    assert all((out / binding["path"]).is_file() for row in rows for binding in row["metadata"]["envs"].values())
    assert not list(manifest.parent.rglob("*.py"))
    assert not (out / "val.jsonl").exists()
    assert {entry["split"] for entry in json.loads(manifest.read_text())["files"].values()} == {"train"}


@pytest.mark.parametrize("output_dir", [None, "data/custom rl"])
def test_process_script_exports_a_portable_named_dataset(tmp_path, monkeypatch, qualified_task, output_dir):
    import os
    import subprocess
    import sys

    root = Path(__file__).resolve().parents[1]
    project = tmp_path / "project"
    script = project / "scripts/data/process_data.sh"
    script.parent.mkdir(parents=True)
    script.write_bytes((root / "scripts/data/process_data.sh").read_bytes())
    env = {**os.environ, "PYTHON_BIN": sys.executable, "PYTHONPATH": str(root)}
    env.pop("OUTPUT_DIR", None)
    if output_dir is not None:
        env["OUTPUT_DIR"] = output_dir
    subprocess.run(["bash", str(script), str(qualified_task)], env=env,
                   capture_output=True, text=True, check=True)
    destination = project / (output_dir or "data/slime_rl")
    assert {path.name for path in destination.iterdir()} == {"train.jsonl", "manifest.json", "envs"}
    rows = [json.loads(line) for line in (destination / "train.jsonl").read_text().splitlines()]
    assert len(rows) == 1
    binding = rows[0]["metadata"]["envs"]["Counter"]
    assert binding["path"] == f"envs/Counter_{binding['sha256']}.py"
    assert hashlib.sha256((destination / binding["path"]).read_bytes()).hexdigest() == binding["sha256"]
    manifest = json.loads((destination / "manifest.json").read_text())
    assert manifest["files"][str(destination / "train.jsonl")]["rows"] == 1
    assert manifest["files"][str(destination / "train.jsonl")]["sha256"] == hashlib.sha256(
        (destination / "train.jsonl").read_bytes()).hexdigest()
    monkeypatch.setenv("TOOLAGENT_ROOT", str(destination))
    from src.tools.tool_manager import get_snapshot_tool_manager

    manager = get_snapshot_tool_manager(rows[0]["metadata"]["envs"])
    try:
        assert manager.filter_tools(["Counter"])[0]["function"]["name"] == "counter_complete"
    finally:
        manager.shutdown()

@pytest.mark.parametrize("arguments, message", [
    (["--raw_data_folder", "{missing}", "--bundle_envs"], "No task folders"),
    (["--slime_output_val_path", "{val}"], "ratio 1 leaves it empty"),
])
def test_export_cli_never_replaces_a_dataset_it_cannot_rebuild(tmp_path, monkeypatch, arguments, message):
    import sys

    destination = tmp_path / "train.jsonl"
    destination.write_text("previous export\n")
    arguments = [value.format(missing=tmp_path / "missing", val=tmp_path / "val.jsonl") for value in arguments]
    monkeypatch.setattr(sys, "argv", ["process_data", "--slime_output_train_path", str(destination), *arguments])
    with pytest.raises(ValueError, match=message):
        process_data.main()
    assert destination.read_text() == "previous export\n"


def test_untrusted_samples_without_a_registry_are_rejected_not_fatal(qualified_task):
    sample = process_data.load_query_sample(qualified_task)
    sample.pop("environment_config_path")
    for scenario in sample["scenarios"]:
        for turn in scenario["turns"]:
            turn["best_task"]["grade_trustworthy"] = False
    log = process_data.ExportLog()
    assert process_data.convert_to_slime_data([("raw", sample)], None, log=log) == []
    assert log.counts["rejected_untrusted"] == 1


@pytest.fixture
def evaluated_task(qualified_task):
    phase_dir = qualified_task / "phase_0"
    _save_split_evidence(phase_dir, student_reward=0.0, teacher_reward=0.75,
                         student_successes=0, teacher_successes=6)
    grade_file = phase_dir / "grade.json"
    grade = json.loads(grade_file.read_text())
    grade["decision"]["rl_tier"] = "A"
    grade_file.write_text(json.dumps(grade))
    eval_phase = phase_dir / "eval"
    (eval_phase / "attempts").mkdir(parents=True)
    (eval_phase / "judgments/grade").mkdir(parents=True)
    teacher_file = eval_phase / "solvers/deepseek41.json"
    teacher = json.loads(teacher_file.read_text())
    teacher["clean_passing_samples"] = [1]
    # Complete synthetic eight-attempt cache; only index 1 is a selectable SFT trace.
    teacher["samples"] = [
        {"sample_index": i, "session_id": "teacher-success" if i == 1 else f"fixture-teacher-{i}",
         "status": "complete", "success": i < 6, "clean_for_sft": i == 1}
        for i in (1, 0, 2, 3, 4, 5, 6, 7)
    ]
    teacher_file.write_text(json.dumps(teacher))
    (eval_phase / "judgments/grade/deepseek41__001.json").write_text(json.dumps({
        "attempt_session_id": "teacher-success", "status": "complete",
        "verdict": {"success": True}, "grade_report": {"reward": 1.0},
    }))
    (eval_phase / "attempts" / "deepseek41__001.json").write_text(json.dumps({
        "solver": "deepseek41", "sample_index": 1, "session_id": "teacher-success", "status": "complete",
        "termination_reason": "assistant_final", "final_reply": "Counter has been completed.",
        "num_rejected_calls": 0, "usage": {"prompt_tokens": 100, "completion_tokens": 40},
        "steps": [
            {"turn": 0, "assistant_message": {"content": "", "reasoning_content": "Call counter_complete first."},
             "tool_calls": [{"name": "counter_complete", "arguments": "{}"}],
             "tool_results": [{"name": "counter_complete", "raw": '{"done": true}', "visible": '{"done": true}'}],
             "malformed": False},
            {"turn": 1, "assistant_message": {"content": "Counter has been completed.", "reasoning_content": "All done."},
             "tool_calls": [], "tool_results": [], "malformed": False},
        ],
    }))
    return qualified_task


@pytest.mark.parametrize("judge_id", ["grade", "custom-grade"])
def test_bound_task_eval_filters_rl_reward_band_and_exports_teacher_sft_trajectories(evaluated_task, judge_id):
    from src.tools.tool_manager import ToolManager

    qualified_task = evaluated_task
    eval_phase = qualified_task / "phase_0/eval"
    if judge_id != "grade":
        (eval_phase / "judgments/grade").rename(eval_phase / "judgments" / judge_id)
        teacher_file = eval_phase / "solvers/deepseek41.json"
        teacher = json.loads(teacher_file.read_text())
        teacher["judge_id"] = judge_id
        teacher_file.write_text(json.dumps(teacher))

    sample = process_data.load_query_sample(qualified_task)
    rl_log = process_data.ExportLog()
    assert process_data.convert_to_slime_format(
        sample, log=rl_log, rl_eval_filter={"solver": "qwen9b", "min_reward": 0.0, "max_reward": 1.0},
    ) == []
    assert rl_log.counts["rejected_eval_reward_too_low"] == 1

    manager = ToolManager(str(qualified_task / "lifecycle.json"), check_determinism=False)
    try:
        sft_rows = process_data.convert_to_swift_format(
            sample, manager,
            sft_options={"trajectory_source": "eval", "teacher_solver": "deepseek41",
                         "student_solver": "qwen9b", "max_student_reward": 0.0, "max_samples_per_task": 1},
            log=process_data.ExportLog(),
        )
        assert len(sft_rows) == 1
        msgs = sft_rows[0]["messages"]
        assert any(m["role"] == "assistant" and "<think>" in m["content"] and "Call counter_complete" in m["content"] for m in msgs)
        assert any(m["role"] == "tool_call" and m["loss"] is True and "counter_complete" in m["content"] for m in msgs)
        assert msgs[-1] == {"role": "assistant", "content": "Counter has been completed.", "loss": True}
    finally:
        manager.shutdown()

    student_file = eval_phase / "solvers/qwen9b.json"
    student = json.loads(student_file.read_text())
    student.update(mean_grade_reward=0.5, success_rate=0.5, reward_std=0.5)
    student_file.write_text(json.dumps(student))
    rl_rows = process_data.convert_to_slime_format(
        sample, rl_eval_filter={"solver": "qwen9b", "min_reward": 0.0, "max_reward": 1.0, "require_variance": True},
    )
    assert len(rl_rows) == 1
    assert (rl_rows[0]["metadata"]["lifecycle_id"], rl_rows[0]["metadata"]["phase"]) == ("qualified-counter", "phase_0")



@pytest.mark.parametrize("student, teacher, expected", [
    (0.2, 1.0, "rl"), (0.8, 0.0, "rl"), (0.199999, 1.0, "sft"),
    (0.800001, 0.0, "sft"), (0.0, 0.0, "excluded_both_zero"),
    (0.0, 0.01, "sft"), (0.01, 0.0, "sft"), (1.0, 1.0, "sft"),
])
def test_reward_split_uses_inclusive_band_and_exact_double_zero(student, teacher, expected):
    from scripts.data.split_training_data import reward_split

    assert reward_split(student, teacher, 0.2, 0.8) == expected


@pytest.mark.parametrize("reward", [None, True, float("nan"), float("inf"), -0.1, 1.1])
def test_reward_split_never_routes_invalid_scores_as_sft(reward):
    from scripts.data.split_training_data import reward_split

    with pytest.raises(ValueError, match="mean_grade_reward"):
        reward_split(reward, 1.0, 0.2, 0.8)


def _save_split_evidence(folder, student_reward=0.5, teacher_reward=1.0, *,
                         student_successes=4, teacher_successes=8):
    from src.grade.scanner import phase_input_sha256

    sample = process_data.load_query_sample(folder)
    fps = process_data._current_fingerprints(folder, sample)
    (folder / "grade.json").write_text(json.dumps({
        "input_sha256": phase_input_sha256(folder), "grade_fcn_sha256": fps["grade_fcn_sha256"],
        "decision": {"status": "passed", "eval_grade_safe": True,
                     "sft_reference_safe": True, "rl_tier": "sft_only"},
    }))
    solvers = folder / "eval" / "solvers"
    solvers.mkdir(parents=True, exist_ok=True)
    for solver, reward, successes in (("qwen9b", student_reward, student_successes),
                                      ("deepseek41", teacher_reward, teacher_successes)):
        (solvers / f"{solver}.json").write_text(json.dumps({
            **fps, "solver": solver, "complete": True, "judge_mode": "grade", "judge_id": "grade",
            "n_samples": 8, "complete_attempts": 8, "valid_judgments": 8,
            "successes": successes, "success_rate": successes / 8,
            "samples": [{"sample_index": i, "status": "complete", "success": i < successes,
                         "clean_for_sft": False} for i in range(8)],
            "mean_grade_reward": reward, "clean_passing_samples": [],
        }))


def test_empirical_rl_split_uses_current_audit_not_legacy_receipt_or_static_tier(qualified_task):
    from scripts.data.split_training_data import process_phase

    folder = qualified_task / "phase_0"
    construction = json.loads((folder / "construction.json").read_text())
    construction["construction"]["qualification"]["evidence_sha256"] = "0" * 64
    (folder / "construction.json").write_text(json.dumps(construction))
    _save_split_evidence(folder)
    original = (folder / "construction.json").read_bytes()
    record, rows = process_phase((str(folder), "qwen9b", "deepseek41", 0.2, 0.8))
    assert record["split"] == "rl"
    assert [row["id"] for row in rows] == ["qualified-counter:phase_1"]
    assert rows[0]["metadata"]["curation"]["reason"] == "current_phase_grade"
    assert rows[0]["metadata"]["grade_fcn_sha256"] == hashlib.sha256((folder / "reward.py").read_bytes()).hexdigest()
    assert (folder / "construction.json").read_bytes() == original
    assert process_data.convert_to_slime_format(process_data.load_query_sample(folder)) == []


@pytest.mark.parametrize("field", ["prompt_sha256", "initial_state_sha256", "env_sha256", "grade_fcn_sha256"])
def test_reward_split_rejects_stale_evaluation(qualified_task, field):
    from scripts.data.split_training_data import process_phase

    folder = qualified_task / "phase_0"
    _save_split_evidence(folder)
    path = folder / "eval" / "solvers" / "qwen9b.json"
    info = json.loads(path.read_text())
    info[field] = "stale"
    path.write_text(json.dumps(info))
    with pytest.raises(ValueError, match=f"Stale qwen9b evaluation: {field}"):
        process_phase((str(folder), "qwen9b", "deepseek41", 0.2, 0.8))


@pytest.mark.parametrize("mutation", ["missing_hash", "wrong_reward_hash", "changed_input"])
def test_audited_rl_admission_fails_closed_on_unbound_grade(qualified_task, mutation):
    folder = qualified_task / "phase_0"
    _save_split_evidence(folder)
    grade = json.loads((folder / "grade.json").read_text())
    if mutation == "missing_hash":
        grade.pop("input_sha256")
    elif mutation == "wrong_reward_hash":
        grade["grade_fcn_sha256"] = "0" * 64
    else:
        (folder / "task.md").write_text("A different request")
    (folder / "grade.json").write_text(json.dumps(grade))
    log = process_data.ExportLog()
    assert process_data.convert_to_slime_format(process_data.load_query_sample(folder), admission="grade", log=log) == []
    assert log.excluded[0]["reason"] == "missing_or_stale_grade"


def test_reward_sft_split_keeps_audited_reference_and_masks_history(two_phase_task):
    from scripts.data.split_training_data import process_phase

    folder = two_phase_task / "phase_1"
    _save_split_evidence(folder, student_reward=0.1, teacher_reward=0.9, student_successes=0)
    record, rows = process_phase((str(folder), "qwen9b", "deepseek41", 0.2, 0.8))
    assert record["split"] == "sft" and record["sft_source"] == "reference"
    assert len(rows) == 1
    messages = rows[0]["messages"]
    queries = [i for i, msg in enumerate(messages) if msg["role"] == "user"]
    assert len(queries) == 2
    assert all(msg["loss"] is False for msg in messages[:queries[-1]] if msg["role"] in {"assistant", "tool_call"})
    assert all(msg["loss"] is True for msg in messages[queries[-1]:] if msg["role"] in {"assistant", "tool_call"})
    assert rows[0]["metadata"]["phase"] == "phase_1"


@pytest.mark.parametrize("rejudged", [False, True])
def test_sft_export_rejects_replaced_attempt_even_if_clean_index_remains(evaluated_task, rejudged):
    path = evaluated_task / "phase_0/eval/attempts/deepseek41__001.json"
    attempt = json.loads(path.read_text())
    attempt["session_id"] = "replacement-not-judged"
    path.write_text(json.dumps(attempt))
    if rejudged:
        judgment_path = evaluated_task / "phase_0/eval/judgments/grade/deepseek41__001.json"
        judgment = json.loads(judgment_path.read_text())
        judgment["attempt_session_id"] = attempt["session_id"]
        judgment_path.write_text(json.dumps(judgment))
    sample = process_data.load_query_sample(evaluated_task)
    manager = process_data._sample_tool_manager(sample, frozen=True)
    try:
        with pytest.raises(ValueError, match="Unverified SFT attempt"):
            process_data.convert_to_swift_format(sample, manager, sft_options={"trajectory_source": "eval"})
    finally:
        manager.shutdown()


@pytest.mark.parametrize("name, arguments, result_name", [
    ("counter_missing", "{}", "counter_missing"),
    ("counter_complete", "[]", "counter_complete"),
    ("counter_complete", "{}", "counter_other"),
])
def test_passing_eval_with_invalid_tool_calls_is_not_an_sft_target(name, arguments, result_name):
    attempt = {
        "status": "complete", "termination_reason": "assistant_final", "final_reply": "Done",
        "steps": [
            {"assistant_message": {"content": ""},
             "tool_calls": [{"name": name, "arguments": arguments}],
             "tool_results": [{"name": result_name, "visible": "Rejected"}]},
            {"assistant_message": {"content": "Done"}, "tool_calls": [], "tool_results": []},
        ],
    }
    assert process_data._eval_attempt_to_sft_attempt("Complete the work", attempt, tool_names={"counter_complete"}) is None


@pytest.mark.parametrize("field", ["prompt_sha256", "initial_state_sha256", "env_sha256", "grade_fcn_sha256"])
def test_direct_exports_reject_stale_solver_evidence(evaluated_task, field):
    path = evaluated_task / "phase_0/eval/solvers/deepseek41.json"
    info = json.loads(path.read_text())
    info[field] = "stale"
    path.write_text(json.dumps(info))
    sample = process_data.load_query_sample(evaluated_task)
    log = process_data.ExportLog()
    assert process_data.convert_to_slime_format(
        sample, log=log, rl_eval_filter={"solver": "deepseek41", "min_reward": 0.0, "max_reward": 1.0},
    ) == []
    assert log.counts["rejected_eval_invalid_or_stale"] == 1
    manager = process_data._sample_tool_manager(sample, frozen=True)
    try:
        assert process_data.convert_to_swift_format(sample, manager, sft_options={
            "trajectory_source": "eval", "teacher_solver": "deepseek41",
        }) == []
    finally:
        manager.shutdown()
