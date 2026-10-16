import json
from pathlib import Path

import pytest

from src.data import process_data
from src.gen.evidence import current_time_note
from src.utils import data_root

TASK = Path(__file__).resolve().parents[1] / "task" / "hr-onboarding-access-handoff_20261008_ab06595b"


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
               "covered": ["phase_2"], "construction": {"qualification": {"status": "qualified"},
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


@pytest.mark.skipif(not TASK.is_dir(), reason="no local task folder")
def test_exported_rows_carry_clock_and_identity():
    sample = process_data.load_query_sample(TASK)
    start = sample["scenarios"][0]["turns"][0]["start_time"]
    log = process_data.ExportLog()
    rows = process_data.convert_to_slime_format(sample, log=log)
    assert rows
    row = rows[0]
    meta = row["metadata"]
    system = row["prompt"][0]["content"]
    assert system.endswith(f"Current time: {start}") and meta["start_time"] == start
    assert meta["environment_config_path"] == f"task/{TASK.name}/lifecycle.json"
    assert meta["qualification"]["grade_fcn_sha256"] and row["id"] == f"{sample['id']}:{meta['phase_id']}"
    assert meta["difficulty"]["level"] in {"easy", "medium", "hard"}
    assert log.counts["exported"] >= 1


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
    import hashlib
    from src.data.process_data import bundle_environments
    folder = tmp_path / "root" / "task" / "b_0000"
    (folder / "envs").mkdir(parents=True)
    (folder / "envs" / "Env.py").write_text("old snapshot")
    (folder / "lifecycle.json").write_text(json.dumps({
        "scenarios": [{"turns": []}],
        "environment_bindings": {"Env": {"path": "envs/Env.py", "source_path": "envs/tools/Env.py"}},
    }))
    monkeypatch.setenv("TOOLAGENT_ROOT", str(tmp_path / "root"))
    rows = [{"metadata": {"environment_config_path": "task/b_0000/lifecycle.json"}}] * 2
    assert bundle_environments(rows, tmp_path / "out") == 1
    bundled = json.loads((tmp_path / "out" / "task" / "b_0000" / "lifecycle.json").read_text())
    assert set(bundled) == {"environment_bindings"}
    assert (tmp_path / "out" / "task" / "b_0000" / "envs" / "Env.py").read_text() == "old snapshot"
    assert bundled["environment_bindings"]["Env"]["sha256"] == hashlib.sha256(b"old snapshot").hexdigest()


def test_bundling_refuses_a_shared_registry_before_copying(tmp_path, monkeypatch):
    from src.data.process_data import bundle_environments
    (tmp_path / "root" / "envs").mkdir(parents=True)
    (tmp_path / "root" / "envs" / "environment_config.json").write_text(json.dumps({"Env": {"path": "envs/tools/Env.py"}}))
    monkeypatch.setenv("TOOLAGENT_ROOT", str(tmp_path / "root"))
    for path in ("envs/environment_config.json", "/abs/lifecycle.json", "../lifecycle.json"):
        with pytest.raises(ValueError):
            bundle_environments([{"metadata": {"environment_config_path": path}}], tmp_path / "out")
    assert not (tmp_path / "out").exists()
