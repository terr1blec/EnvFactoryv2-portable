import hashlib
import json
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path

import pytest

from src.data import process_data
from src.gen.evidence import current_time_note
from src.gen.grade_gen.state import QUALIFICATION_POLICY_VERSION
from src.utils import data_root
from src.data.process_judge_sft import convert_querygen_sample_to_rows

TASK = Path(__file__).resolve().parents[1] / "task" / "hr-onboarding-access-handoff_20261008_ab06595b"



@pytest.fixture(autouse=True)
def legacy_policy_floor(monkeypatch):
    """These fixtures use older qualification policies; the default floor is tested separately."""
    monkeypatch.setattr(process_data, "MIN_POLICY", 0)

@pytest.fixture
def qualified_task(tmp_path, monkeypatch):
    """A current tool/state task with an independently replayable reference."""
    from src.data.task_bundle import save_task
    from src.gen.grade_gen.evidence import candidate_input_identity, qualification_evidence_digest
    from src.gen.grade_gen.grade import CheckSpec, GradeSpec, bind_grade_spec
    from src.gen.query_gen.query import Attempt, Judge, Phase, Scenario, Task, Turn
    from src.gen.task_contract import parse_task_spec
    from src.tools.tool_manager import ToolManager
    from src.utils.hashing import sha256_json, sha256_text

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
    task = Task(query=query, covered=["phase_1"], validity_status="valid", grade_status="successful",
                grade_trustworthy=True, grade_fcn=code, grade_spec=asdict(grade_spec),
                spec=parse_task_spec({"goal": "Complete the work", "rationale": "Find the outstanding work",
                    "levers": [{"lever": "implicit_reference", "realization": "Find the outstanding work"},
                               {"lever": "affected_set", "realization": "Complete the outstanding item"}],
                    "checks": [{"id": "done", "intent": "The work is complete", "evidence_kind": "state", "mistake": "Leave it unfinished"}]}),
                reference=Attempt(trajectory=trajectory, final_state=final, termination_reason="assistant_final",
                                  judge=Judge(decision=True, evidence="The work is complete", check_results={"done": True})))
    start = "2026-10-19T08:00:00Z"
    identity = candidate_input_identity(manager, opening=opening, query=query, spec=asdict(task.spec),
        evidence={}, tool_calls=[], history="No previous conversation.", opening_time=start, active_envs=["Counter"])
    task.construction["input_identity"] = identity
    task.construction["qualification"] = {"status": "qualified", "policy_version": QUALIFICATION_POLICY_VERSION,
        "input_sha256": identity["digest"],
        "grade_fcn_sha256": sha256_text(code), "contract_sha256": sha256_json(asdict(task.spec)),
        "grade_spec_sha256": sha256_json(task.grade_spec), "evidence_sha256": qualification_evidence_digest(task)}
    turn = Turn(start_time=start, init_state=opening, final_state=final, next_state=final, best_task=task)
    scenario = Scenario(state=opening, phases=[Phase(id="phase_1", envs=["Counter"], status="done")], turns=[turn])
    sample = {"id": "qualified-counter", "envs": ["Counter"], "status": "finalized", "outcome": "succeeded",
              "scenarios": [asdict(scenario)]}
    folder = tmp_path / "task" / "qualified-counter"
    try:
        save_task(sample, folder, manager)
    finally:
        manager.shutdown()
    return folder


def test_current_time_note_matches_the_probe_suffix():
    assert current_time_note("2026-08-04T09:00:00Z") == "\n\nCurrent time: 2026-08-04T09:00:00Z"
    assert current_time_note("") == "\n\nCurrent time: unspecified"


def test_system_message_carries_the_turn_clock():
    message = process_data._system_message({"start_time": "2026-08-04T09:00:00Z"})
    assert message["content"].endswith("\n\nCurrent time: 2026-08-04T09:00:00Z")
    assert message["content"].startswith(process_data.INSTRUCTION.strip())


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


def test_rejections_name_the_failed_gate():
    log = process_data.ExportLog()
    sample = {"id": "L", "environment_config_path": "/x/task/folder/lifecycle.json"}
    reference = {"judge": {"decision": True}}
    trusted = {"grade_status": "successful", "grade_trustworthy": True, "validity_status": "valid", "reference": reference,
               "covered": ["phase_2"], "construction": {"qualification": {
                   "status": "qualified", "policy_version": QUALIFICATION_POLICY_VERSION},
                                                        "input_identity": {"digest": "d", "component_hashes": {"tools": "old", "query": "q"}}}}
    current = {"digest": "e", "component_hashes": {"tools": "new", "query": "q"}}
    for turn, identity in (({}, None), ({"best_task": {}}, None),
                           ({"best_task": {**trusted, "grade_trustworthy": False}}, current),
                           ({"best_task": trusted}, current)):
        assert process_data._task_and_attempts(
            turn, require_trust=True, input_identity=identity, reject=lambda reason, turn=turn: log.reject(sample, turn, reason),
        ) is None
    assert log.counts == {"rejected_no_task": 1, "rejected_invalid_reference": 1, "rejected_untrusted": 1,
                          "rejected_identity_mismatch": 1}
    assert log.excluded[-1] == {"task": "folder", "phase": "phase_2", "reason": "identity_mismatch:tools"}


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


@pytest.mark.parametrize("policy_version", [None, 1, 3])
def test_export_accepts_older_qualifications_without_rewriting_task(qualified_task, policy_version):
    sample = process_data.load_query_sample(qualified_task)
    task = sample["scenarios"][0]["turns"][0]["best_task"]
    qualification = task["construction"]["qualification"]
    if policy_version is None:
        qualification.pop("policy_version")
    else:
        qualification["policy_version"] = policy_version
    saved_files = {path: path.read_bytes() for path in qualified_task.rglob("*") if path.is_file()}
    log = process_data.ExportLog()
    assert len(process_data.convert_to_slime_format(sample, log=log)) == 1
    assert log.counts["exported"] == 1
    assert all(path.read_bytes() == contents for path, contents in saved_files.items())


def test_exported_rows_carry_clock_and_identity(qualified_task):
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
    assert meta["qualification"]["grade_fcn_sha256"] and row["id"] == f"{sample['id']}:{meta['phase_id']}"
    assert meta["difficulty"]["level"] in {"easy", "medium", "hard"}
    assert log.counts["exported"] >= 1


@pytest.mark.parametrize("name", ["author_apply_changes", "clock_set_time"])
@pytest.mark.parametrize("source", ["reference", "history", "response"])
@pytest.mark.parametrize("format", ["slime", "swift"])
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


def test_overlapping_input_roots_load_each_task_once(qualified_task):
    samples = process_data.load_raw_data([qualified_task.parent, qualified_task])
    assert len(samples) == 1
    rows = process_data.convert_to_slime_data(samples, None)
    assert len(rows) == len({row["id"] for row in rows}) == 1


def test_duplicate_row_ids_do_not_replace_an_existing_dataset(tmp_path, qualified_task):
    sample = process_data.load_query_sample(qualified_task)
    destination = tmp_path / "train.jsonl"
    destination.write_text("previous export\n")
    with pytest.raises(ValueError, match="Duplicate RL row id"):
        process_data.convert_to_slime_data([("first", sample), ("second", deepcopy(sample))], destination)
    assert destination.read_text() == "previous export\n"


def test_default_partition_keeps_all_samples_for_training():
    samples = [(str(index), {"id": str(index)}) for index in range(5)]
    assert process_data.split_raw_data(samples) == (samples, [])


@pytest.mark.parametrize("ratio", [-0.1, 1.1, float("nan"), float("inf")])
def test_invalid_partition_ratio_is_rejected(ratio):
    with pytest.raises(ValueError, match="between 0 and 1"):
        process_data.split_raw_data([], ratio)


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

    def convert(sample, manager):
        if sample["id"] == "bad":
            raise ValueError("invalid reference")
        return [{"messages": []}]

    monkeypatch.setattr(process_data, "convert_to_swift_format", convert)
    rows = process_data.convert_to_swift_data([("a", {"id": "bad"}), ("b", {"id": "good"})], tmp_path / "sft.jsonl")
    assert rows == [{"messages": []}]
    assert closed == ["bad", "good"]


@pytest.mark.skipif(not TASK.is_dir(), reason="no local legacy task folder")
def test_legacy_reply_dependent_grader_is_excluded_without_changing_artifacts():
    from src.gen.grade_gen.grade import compile_grade_fcn

    artifacts = [TASK / "lifecycle.json", *(path for folder in TASK.glob("phase_*")
                  for path in folder.iterdir() if path.is_file())]
    before = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in artifacts}
    sample = process_data.load_query_sample(TASK)
    turn = sample["scenarios"][0]["turns"][0]
    task = turn["best_task"]
    report = compile_grade_fcn(task["grade_fcn"], execution_timeout=10.0).evaluate(
        task["reference"]["trajectory"], turn["init_state"], task["reference"]["final_state"])
    assert report.reward == 0.75 and not report.success and not report.error
    assert report.failed_subgoal_ids == ["onboarding_handoff_payload"]
    log = process_data.ExportLog()
    rows = process_data.convert_to_slime_format(sample, log=log)
    assert not any(row["metadata"]["phase_id"] == "phase_1" for row in rows)
    # Exclude an actually failing grader, not the age of its qualification.
    assert any(item["phase"] == "phase_1" and item["reason"].startswith("grade_replay_reference")
               for item in log.excluded)
    assert {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in artifacts} == before


@pytest.mark.parametrize("expression, expected", [
    ("True", "grade_replay_noop"),
    ("False", "grade_replay_reference"),
    ("1 / 0", "grade_replay_reference_error"),
    ("(", "grade_replay_compile_error"),
])
def test_export_rechecks_saved_grader_instead_of_trusting_qualification_flags(qualified_task, expression, expected):
    from src.utils.hashing import sha256_text

    sample = process_data.load_query_sample(qualified_task)
    task = sample["scenarios"][0]["turns"][0]["best_task"]
    predicate = "final_state['Counter']['done'] is True"
    assert predicate in task["grade_fcn"]
    task["grade_fcn"] = task["grade_fcn"].replace(predicate, expression)
    task["construction"]["qualification"]["grade_fcn_sha256"] = sha256_text(task["grade_fcn"])
    log = process_data.ExportLog()
    assert process_data.convert_to_slime_format(sample, log=log) == []
    assert log.counts["rejected_" + expected] == 1
    assert log.excluded[0]["reason"].startswith(expected + ":")
    assert not log.counts["exported"]


def test_export_replay_configures_a_bounded_grader_execution(qualified_task, monkeypatch):
    compile_grade = process_data.compile_grade_fcn

    def compile_quick_timeout(code, *, execution_timeout):
        assert execution_timeout == 10.0
        return compile_grade(code, execution_timeout=0.02)

    monkeypatch.setattr(process_data, "compile_grade_fcn", compile_quick_timeout)
    sample = process_data.load_query_sample(qualified_task)
    turn = sample["scenarios"][0]["turns"][0]
    task = turn["best_task"]
    task["grade_fcn"] = task["grade_fcn"].replace("final_state['Counter']['done'] is True", 'hang()')
    task["grade_fcn"] += "\ndef hang():\n    while True:\n        pass\n"
    assert process_data._grade_replay_problem(turn, task).startswith("grade_replay_reference_error:TimeoutError:")


def _trajectory(*calls):
    return [{"role": "assistant", "tools": [{"name": name, "arguments": args}]} for name, args in calls]


def test_difficulty_comes_from_the_references_write_work_not_the_probe():
    from src.data.process_data import _task_difficulty
    spec = {"checks": [{"id": "a"}, {"id": "b"}], "levers": [{"lever": "affected_set"}]}
    reads = [("Crm_get_account", {"account_id": "ACC-1"})] * 6
    write = ("Crm_update_account", json.dumps({"account_id": "ACC-1", "status": "closed", "note": "ok", "flag": True}))
    task = {"spec": spec, "construction": {"solver_probe": {"solved": True, "failed_checks": [], "calls": 3}}}
    # The string arguments decode; the short value and the bool carry no write work
    assert _task_difficulty(task, {"trajectory": _trajectory(*reads, write)}) == {
        "level": "easy", "source": "structure", "calls": 7, "writes": 1, "write_values": 2,
        "checks": 2, "reference_calls": 7, "levers": ["affected_set"],
    }
    assert _task_difficulty({"spec": spec}, {"trajectory": []})["level"] == "easy"


def test_difficulty_levels_score_write_work_and_checks():
    from src.gen.query_gen.complexity import difficulty_level
    # Write work: a short reference or few write values scores 0, 21+ values 2, else 1
    assert difficulty_level({"calls": 5, "write_values": 40}, 2) == "easy"
    assert difficulty_level({"calls": 5, "write_values": 40}, 3) == "easy"
    assert difficulty_level({"calls": 6, "write_values": 6}, 6) == "easy"
    assert difficulty_level({"calls": 6, "write_values": 7}, 2) == "easy"
    # Three or more checks add a point
    assert difficulty_level({"calls": 6, "write_values": 7}, 3) == "medium"
    assert difficulty_level({"calls": 6, "write_values": 21}, 2) == "medium"
    assert difficulty_level({"calls": 6, "write_values": 20}, 6) == "medium"
    assert difficulty_level({"calls": 6, "write_values": 21}, 3) == "hard"


def test_profile_counts_nested_write_values_and_skips_reads():
    from src.gen.query_gen.complexity import reference_profile
    trajectory = _trajectory(
        ("Desk_check_in_guest", {"guest": {"id": "G-17", "rooms": ["R-101", "R-102"]}, "count": 2}),
        ("Desk_check_availability", {"room": "R-101"}),
        ("Desk_list_rooms", {}),
    )
    assert reference_profile(trajectory) == {"calls": 3, "writes": 1, "write_values": 3}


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
    relative = f"envs/{binding['sha256']}.py"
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
    assert len(list(destination.rglob("*.py"))) == 2
    for original, after, binding in zip(original_rows, rows, bindings):
        before = deepcopy(original)
        assert (destination / binding["path"]).read_bytes() == originals[root / before["metadata"]["envs"]["Env"]["path"]]
        before["metadata"]["envs"]["Env"]["path"] = binding["path"]
        assert before == after
    assert all(path.read_bytes() == source for path, source in originals.items())
    assert process_data.bundle_environments(original_rows, destination) == 2
    assert original_rows == rows
    assert len(list(destination.rglob("*.py"))) == 2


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
    assert binding["path"] == f"envs/{binding['sha256']}.py"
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


def test_export_replay_runs_off_the_main_thread(qualified_task):
    from concurrent.futures import ThreadPoolExecutor

    turn = process_data.load_query_sample(qualified_task)["scenarios"][0]["turns"][0]
    with ThreadPoolExecutor(1) as pool:
        assert pool.submit(process_data._grade_replay_problem, turn, turn["best_task"]).result() == ""


def _sample():
    reference = {
        "grade_success": True,
        "judge": {
            "decision": True,
            "evidence": "Verified.",
            "termination_reason": "assistant_final",
            "trajectory": [
                {"role": "user", "content": "Verify it."},
                {"role": "assistant", "content": "Approved.", "tools": []},
            ],
        },
    }
    task = {"covered": ["first"], "reference": reference}
    return {
        "envs": ["App"],
        "scenarios": [{
            "phases": [{"id": "first", "envs": ["App"]}],
            "turns": [{
                "init_state": {"App": {}},
                "tasks": [task],
                "best_task": task,
            }],
        }],
    }


def test_judge_sft_exports_verified_trajectories():
    assert len(convert_querygen_sample_to_rows(_sample())) == 1


def test_judge_sft_uses_the_turns_progressively_unlocked_tools():
    sample = _sample()
    turn = sample["scenarios"][0]["turns"][0]
    turn["init_state"] = {"Early": {}, "Future": {}}
    turn["best_task"] = {"covered": ["first"]}
    sample["envs"] = ["Early", "Future"]
    sample["scenarios"] = [{
        "phases": [
            {"id": "first", "envs": ["Early"]},
            {"id": "second", "envs": ["Future"]},
        ],
        "turns": [turn],
    }]

    class Manager:
        def filter_tools(self, envs):
            return [{"name": f"{env.lower()}_lookup"} for env in envs]

    rows = convert_querygen_sample_to_rows(sample, tool_manager=Manager())

    assert rows[0]["meta_info"]["envs"] == ["Early"]
    assert rows[0]["tools"] == [{"name": "early_lookup"}]
