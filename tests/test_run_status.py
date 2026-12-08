import json
from types import SimpleNamespace

import pytest

from src.data.task_bundle import (
    _error_parts, save_environment_snapshots,
    save_plan, save_status, save_task, skip_code,
)
from src.utils.run_metadata import inspect_run_metadata, merge_run_metadata
from src.utils.query_sample import is_query_sample, sample_init_state, sample_narrative, sample_turns

TRACE = 'Traceback (most recent call last):\n  File "x.py", line 1\nKeyError: \'missing_counter\'\n'


def sample(phases, turns, **fields):
    scenario = {"narrative": "n", "start_time": "t", "phases": phases, "state": {}, "seed_receipt": {}, "turns": turns}
    return {"id": "abc", "status": "finalized", "outcome": "blocked", "error": None, "envs": [], "scenarios": [scenario], **fields}


def phase(id, status, skip_code=""):
    return {"id": id, "status": status, "skip_reason": f"ladder_blocked:{skip_code}: x" if skip_code else "", "envs": []}


def turn(covered, trusted):
    return {"init_state": {}, "final_state": {}, "next_state": {}, "tasks": [],
            "best_task": {"candidate_index": 0, "query": "q", "grade_fcn": "def f(): ...", "covered": [covered],
                          "grade_trustworthy": trusted, "construction": {}}}


def status_of(folder):
    return json.loads((folder / "status.json").read_text())


def test_error_parts_find_the_exception_line():
    assert _error_parts(TRACE) == ("KeyError", "'missing_counter'")
    assert _error_parts("seeding cancelled: stop") == ("", "seeding cancelled: stop")
    assert _error_parts(None) == ("", "")
    assert len(_error_parts("ValueError: " + "x" * 900)[1]) == 500


def test_plan_folder_starts_running_with_run_id(tmp_path):
    save_plan(tmp_path, {"persona": "p", "scenario": "s", "phases": [{}, {}]})
    status = status_of(tmp_path)
    assert (status["stage"], status["outcome"]) == ("plan", "running")
    assert [row["phase"] for row in status["phases"]] == ["phase_1", "phase_2"]
    assert json.loads((tmp_path / "plan.json").read_text())["run_id"] == status["run_id"]


def test_resumed_checkpoint_keeps_original_planning_run(tmp_path, monkeypatch):
    monkeypatch.setattr("src.data.task_bundle.run_id", lambda: "planning-run")
    save_plan(tmp_path, {"persona": "p", "scenario": "s", "phases": [{}, {}]})
    original = (tmp_path / "plan.json").read_bytes()
    plan = json.loads(original)

    monkeypatch.setattr("src.data.task_bundle.run_id", lambda: "recovery-run")
    save_task(
        sample(
            [phase("phase_1", "done"), phase("phase_2", "pending")],
            [turn("phase_1", True)], plan=plan,
        ),
        tmp_path, SimpleNamespace(builtin_servers=[], _servers={}),
    )

    assert (tmp_path / "plan.json").read_bytes() == original
    assert status_of(tmp_path)["run_id"] == "recovery-run"


def test_failed_seed_is_recorded_and_keeps_the_phase_list(tmp_path):
    save_plan(tmp_path, {"phases": [{}]})
    save_status(tmp_path, stage="seed", outcome="failed", reason_code="seeding_failed", error=TRACE)
    status = status_of(tmp_path)
    assert (status["stage"], status["outcome"], status["reason_code"]) == ("seed", "failed", "seeding_failed")
    assert (status["error_type"], status["error_message"]) == ("KeyError", "'missing_counter'")
    assert len(status["phases"]) == 1


@pytest.mark.parametrize("phases, turns, outcome, reason, qualified", [
    ([phase("phase_1", "done"), phase("phase_2", "done")], [turn("phase_1", True), turn("phase_2", False)],
     "completed", "", [True, False]),
    ([phase("phase_1", "done"), phase("phase_2", "skipped", "advance_failed")], [turn("phase_1", True)],
     "partial", "advance_failed", [True, None]),
    ([phase("phase_1", "skipped", "repeated_world_block")], [], "blocked", "repeated_world_block", [None]),
])
def test_saved_lifecycle_status(tmp_path, phases, turns, outcome, reason, qualified):
    done = all(item["status"] == "done" for item in phases)
    save_task(sample(phases, turns, outcome="succeeded" if done else "blocked"), tmp_path,
              SimpleNamespace(builtin_servers=[], _servers={}))
    status = status_of(tmp_path)
    assert (status["stage"], status["outcome"], status["reason_code"]) == ("done", outcome, reason)
    assert [row["qualified"] for row in status["phases"]] == qualified
    assert "run_id" not in json.loads((tmp_path / "lifecycle.json").read_text())


def test_pipeline_error_is_failed(tmp_path):
    save_task(sample([phase("phase_1", "pending")], [], outcome="failed", error=TRACE), tmp_path,
              SimpleNamespace(builtin_servers=[], _servers={}))
    status = status_of(tmp_path)
    assert (status["outcome"], status["reason_code"], status["error_type"]) == ("failed", "pipeline_error", "KeyError")


def test_skip_code_is_the_ladder_block_reason():
    assert skip_code("ladder_blocked:repeated_world_block: Design died twice: a:b") == "repeated_world_block"
    assert skip_code("ladder_blocked:advance_failed: x") == "advance_failed"
    assert skip_code("test complete") == skip_code("") == ""




def test_recorded_run_finishes_even_after_a_crash(monkeypatch):
    from src.gen.query_gen import QueryGenConfig
    from src.utils import provenance
    calls = []
    monkeypatch.setattr(provenance, "save_run_record", lambda stage, **extra: calls.append((stage, extra)))
    config = QueryGenConfig(model="deepseek")
    with pytest.raises(RuntimeError):
        with provenance.recorded("scengen", config, seed=3) as record:
            record["valid"] = 2
            raise RuntimeError("boom")
    start, end = calls
    assert start[1]["seed"] == 3 and "deepseek" in start[1]["models"]
    assert (end[1]["outcome"], end[1]["error_type"], end[1]["valid"]) == ("failed", "RuntimeError", 2)
    assert end[1]["finished_at"].endswith("Z")


def test_a_run_record_never_inherits_another_process_error(tmp_path, monkeypatch):
    from src.utils import provenance
    monkeypatch.setattr(provenance, "_RECORDS", {})
    stale = tmp_path / f"{provenance.run_id()}.envgen.json"
    stale.write_text(json.dumps({"outcome": "failed", "error_type": "RuntimeError"}))
    provenance.save_run_record("envgen", folder=tmp_path, admitted=1)
    path = provenance.save_run_record("envgen", folder=tmp_path, outcome="completed")
    record = json.loads(path.read_text())
    assert record["outcome"] == "completed" and record["admitted"] == 1 and "error_type" not in record


def test_preallocated_plan_status_gets_its_phase_list(tmp_path):
    save_status(tmp_path, stage="plan", outcome="running")
    save_plan(tmp_path, {"phases": [{}, {}]})
    assert len(status_of(tmp_path)["phases"]) == 2


def test_snapshot_freezes_cached_source_and_rejects_later_changes(tmp_path):
    source = tmp_path / "shared.py"
    source.write_bytes(b"new = 2\n")
    manager = SimpleNamespace(_servers={"A": {"path": str(source), "source_code": b"old = 1\n"}})
    bindings = save_environment_snapshots(tmp_path / "task", manager, ["A"])
    snapshot = tmp_path / "task" / bindings["A"]["path"]
    assert snapshot.read_bytes() == b"old = 1\n"
    assert len(bindings["A"]["sha256"]) == 64
    manager._servers["A"]["source_code"] = b"new = 2\n"
    with pytest.raises(ValueError, match="changed within lifecycle"):
        save_environment_snapshots(tmp_path / "task", manager, ["A"])
    assert snapshot.read_bytes() == b"old = 1\n"


@pytest.mark.parametrize("escape", ["file", "directory"])
def test_snapshot_writer_never_follows_links_outside_the_task(tmp_path, escape):
    outside = tmp_path / "outside"
    outside.mkdir()
    source = outside / "A.py"
    source.write_bytes(b"old = 1\n")
    folder = tmp_path / "task"
    folder.mkdir()
    if escape == "directory":
        (folder / "envs").symlink_to(outside, target_is_directory=True)
    else:
        (folder / "envs").mkdir()
        (folder / "envs" / "A.py").symlink_to(source)
    manager = SimpleNamespace(_servers={"A": {"path": str(source), "source_code": source.read_bytes()}})
    with pytest.raises(ValueError, match="escapes the task's frozen envs"):
        save_environment_snapshots(folder, manager, ["A"])
    assert source.read_bytes() == b"old = 1\n"


def test_missing_environment_cannot_silently_disappear_from_snapshot(tmp_path):
    with pytest.raises(ValueError, match="was not loaded"):
        save_environment_snapshots(tmp_path, SimpleNamespace(_servers={}), ["Missing"])


def test_metadata_merge_preserves_other_module_fields_and_rejects_corruption(tmp_path):
    merge_run_metadata(tmp_path, batch_id="one", evolution={"outcome": "published"})
    result = merge_run_metadata(tmp_path, qualified_graders=2)
    assert result["batch_id"] == "one" and result["evolution"]["outcome"] == "published"
    (tmp_path / "run.json").write_text("invalid")
    with pytest.raises(ValueError):
        merge_run_metadata(tmp_path, outcome="completed")
    assert (tmp_path / "run.json").read_text() == "invalid"


def test_batch_provenance_is_local_and_does_not_bleed_between_destinations(tmp_path, monkeypatch):
    from src.utils import provenance
    monkeypatch.setattr(provenance, "_RECORDS", {})
    first, second = tmp_path / "first", tmp_path / "second"
    merge_run_metadata(first, evolution={"outcome": "unchanged"})
    with pytest.raises(RuntimeError):
        with provenance.recorded("scengen", record_path=first / "run.json"):
            raise RuntimeError("first failed")
    with provenance.recorded("scengen", record_path=second / "run.json") as record:
        record["valid_tasks"] = 1
    a, b = [json.loads((folder / "run.json").read_text()) for folder in (first, second)]
    assert a["outcome"] == "failed" and a["evolution"]["outcome"] == "unchanged"
    assert b["outcome"] == "completed" and b["valid_tasks"] == 1
    assert "error_type" not in b and "error_message" not in b
    assert set(tmp_path.glob("*/*.json")) == {first / "run.json", second / "run.json"}


def test_resume_keeps_original_provenance_and_clears_stale_outcome(tmp_path, monkeypatch):
    from src.utils import provenance
    monkeypatch.setattr(provenance, "_RECORDS", {})
    monkeypatch.setattr(provenance, "run_record", lambda identifier=None: {"run_id": identifier or "first", "started_at": "T0", "commit": "abc"})
    monkeypatch.setattr(provenance, "utc_now", lambda: "T1")
    path = tmp_path / "run.json"
    with pytest.raises(RuntimeError):
        with provenance.recorded("scengen", record_path=path):
            raise RuntimeError("boom")
    merge_run_metadata(tmp_path, evolution={"outcome": "unchanged"})
    monkeypatch.setattr(provenance, "_RECORDS", {})
    monkeypatch.setattr(provenance, "run_record", lambda identifier=None: {"run_id": identifier or "second", "started_at": "T0", "commit": "def"})
    monkeypatch.setattr(provenance, "utc_now", lambda: "T2")
    # A record starts when it is first saved, not when its process started
    with provenance.recorded("querygen", record_path=path):
        running = json.loads(path.read_text())
        assert running["started_at"] == "T2" and not {"finished_at", "outcome", "error_type"} & set(running)
    done = json.loads(path.read_text())
    assert done["outcome"] == "completed" and done["evolution"]["outcome"] == "unchanged"
    [first] = done["attempts"]
    assert (first["run_id"], first["commit"], first["outcome"], first["error_type"]) == ("first", "abc", "failed", "RuntimeError")
    assert first["started_at"] == "T1" and done["started_at"] == "T2"


def test_nested_query_sample_accessors():
    turn = {"tasks": []}
    sample = {
        "scenarios": [
            {
                "narrative": "Opening phase.",
                "state": {"Workspace": {"status": "ready"}},
                "turns": [turn],
            },
            {
                "narrative": "Follow-up phase.",
                "state": {"Workspace": {"status": "updated"}},
                "turns": [],
            },
        ],
    }

    assert is_query_sample(sample)
    assert sample_turns(sample) == [turn]
    assert sample_narrative(sample) == "Opening phase.\n\nFollow-up phase."
    assert sample_init_state(sample) == {"Workspace": {"status": "ready"}}


def test_flat_query_sample_is_not_supported():
    assert not is_query_sample({
        "scenario": "Old phase.",
        "init_state": {"Workspace": {"status": "ready"}},
        "turns": [{"tasks": []}],
    })


def test_envgen_scenarios_are_not_query_samples():
    assert not is_query_sample({"scenarios": [{"trajectory": []}]})


def test_incomplete_batch_metadata_is_not_a_task(tmp_path):
    import pytest
    from src.utils.query_sample import load_query_sample, query_sample_paths
    for name in ("run.json", "status.json"):
        (tmp_path / name).write_text("{}")
    assert query_sample_paths(tmp_path) == []
    assert query_sample_paths(tmp_path / "run.json") == []
    with pytest.raises(ValueError, match="batch metadata"):
        load_query_sample(tmp_path / "run.json")


def test_flat_task_discovery_keeps_committed_batches_only(tmp_path):
    from src.utils.query_sample import query_sample_paths
    for name, artifact in (("done", "lifecycle.json"), ("failed", "run.json"),
                           ("planned", "plan.json")):
        folder = tmp_path / name
        folder.mkdir()
        (folder / artifact).write_text("{}")
    assert query_sample_paths(tmp_path) == [tmp_path / "done"]


def test_configured_batch_id_survives_status_planning_and_resume(tmp_path):
    merge_run_metadata(tmp_path, run_id="configured-first")
    save_status(tmp_path, stage="setup", outcome="running")
    save_plan(tmp_path, {"phases": [{}]})
    original_plan = (tmp_path / "plan.json").read_bytes()
    assert json.loads(original_plan)["run_id"] == "configured-first"
    assert status_of(tmp_path)["run_id"] == "configured-first"
    merge_run_metadata(tmp_path, run_id="configured-resume")
    save_status(tmp_path, stage="query", outcome="running")
    assert status_of(tmp_path)["run_id"] == "configured-resume"
    assert (tmp_path / "plan.json").read_bytes() == original_plan


@pytest.mark.parametrize("status_outcome,expected", [("running", "unreconciled"), ("interrupted", "interrupted")])
def test_unfinished_metadata_inspection_is_read_only(tmp_path, status_outcome, expected):
    merge_run_metadata(tmp_path, run_id="stopped", started_at="original-start")
    save_status(tmp_path, stage="query", outcome=status_outcome, reason_code="batch_interrupted")
    before = {path.name: path.read_bytes() for path in tmp_path.iterdir()}
    report = inspect_run_metadata(tmp_path)
    assert report["outcome"] == expected and report["activity"] == "unverified"
    assert report["reason_code"] == "missing_finalization" and report["finished_at"] is None
    assert {path.name: path.read_bytes() for path in tmp_path.iterdir()} == before


def test_inspection_exposes_terminal_disagreement_without_changing_it(tmp_path):
    merge_run_metadata(tmp_path, outcome="interrupted", finished_at="recorded-finish")
    save_status(tmp_path, stage="query", outcome="running")
    report = inspect_run_metadata(tmp_path)
    assert report["outcome"] == "unreconciled" and report["reason_code"] == "terminal_record_mismatch"
    assert report["finished_at"] == "recorded-finish"
    assert status_of(tmp_path)["outcome"] == "running"


def test_resume_archives_interrupted_attempt_timing_without_inventing_finish(tmp_path, monkeypatch):
    from src.utils import provenance
    monkeypatch.setattr(provenance, "_RECORDS", {})
    merge_run_metadata(tmp_path, run_id="crashed", stage="scengen", started_at="T0",
                       reason_code="old-reason", stage_elapsed_seconds={"generation": 12.5})
    with provenance.recorded("querygen", record_path=tmp_path / "run.json", run_identifier="resumed"):
        current = json.loads((tmp_path / "run.json").read_text())
        assert "stage_elapsed_seconds" not in current and "reason_code" not in current
        [previous] = current["attempts"]
        assert previous["stage_elapsed_seconds"] == {"generation": 12.5}
        assert previous["reason_code"] == "old-reason" and "finished_at" not in previous
