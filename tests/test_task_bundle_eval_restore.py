"""Refinement restoration: task-local evaluation retains current frozen-input gates."""
from unittest.mock import AsyncMock, patch

import pytest

from src.data.process_data import ExportLog, convert_to_slime_format
from src.eval.toolagent.core.config import CONFIG_DIR, load
from src.eval.toolagent.core.storage import read, write
from src.eval.toolagent.core.tasks import freeze_tasks, load_tasks
from src.eval.toolagent.run import evaluate, main, prepare
from src.grade.scanner import phase_input_sha256
from src.utils.hashing import sha256_text
from src.utils.query_sample import load_query_sample
from tests.test_export_rows import qualified_task, two_phase_task


@pytest.mark.parametrize("entry", ["api", "cli"])
@pytest.mark.parametrize("kind, preset", [("query", "eval_ds41.yaml"), ("task_dir", "eval_ds41.yaml")])
@pytest.mark.asyncio
async def test_new_entrypoints_combine_head_presets_and_local_inputs(tmp_path, entry, kind, preset):
    source, run_dir = tmp_path / "source", tmp_path / "run"
    roots = [tmp_path / "tasks"]
    with patch("src.eval.toolagent.run.prepare") as prepare, \
         patch("src.eval.toolagent.run.execute", new_callable=AsyncMock,
               return_value={"exit_code": 0}) as execute, \
         patch("src.eval.toolagent.run.load_dotenv"), patch("os.chdir"):
        if entry == "api":
            await evaluate(**({"query_json": source} if kind == "query" else {"task_dir": source}),
                           task_roots=roots, bind_tasks=False, run_dir=run_dir)
        else:
            await main(["prepare", "--query-json" if kind == "query" else "--task-dir", str(source),
                        "--task-root", str(roots[0]), "--no-bind-tasks", "--run-dir", str(run_dir),
                        "--display", "quiet"])
    assert prepare.call_args.args[0] == CONFIG_DIR / preset
    assert prepare.call_args.kwargs["task_roots"] == roots
    assert prepare.call_args.kwargs["bind_tasks"] is False
    assert execute.call_args.kwargs["bind_tasks"] is False
    assert prepare.call_args.kwargs["task_dir_paths"] == ([source] if kind == "task_dir" else None)


def test_config_retains_legacy_kwargs_and_external_runtime_defaults(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_OFFICIAL_BASE_URL", "https://example.invalid")
    monkeypatch.setenv("EVAL_DEEPSEEK_MODEL", "fake")
    cfg = load(CONFIG_DIR / "eval_ds41.yaml", query_json_path=tmp_path / "query.json",
               task_roots=["tasks"], bind_tasks=False, samples=2, judge_modes=["llm"])
    assert cfg["judge_modes"] == ["llm"] and cfg["solvers"][0]["n_samples"] == 2
    assert cfg["bind_tasks"] is False
    assert cfg["runtime"]["max_tool_response_length"] == 0
    with pytest.raises(ValueError, match="Choose one input"):
        load(CONFIG_DIR / "eval_ds41.yaml", input_path="row.jsonl", task_dir_paths=["tasks"])


@pytest.mark.parametrize("mutation", [None, "query", "opening", "time", "history", "messages"])
def test_task_dir_calibration_verifies_actual_inputs_before_admission(tmp_path, qualified_task, mutation):
    selected = load_tasks([{"task_dir": str(qualified_task)}])
    task = selected[0]
    assert task["task_binding"]["task_dir"] == str(qualified_task)
    assert task["private"]["calibration_admission"]["eligible"] is False
    if mutation == "query":
        task["query"] += " An unqualified extra duty."
    elif mutation == "opening":
        task["initial_state"]["Counter"]["done"] = True
    elif mutation == "time":
        task["opening_time"] = "2027-01-01T00:00:00Z"
    elif mutation == "history":
        task["private"]["calibration_candidate"]["history"] = "Unqualified earlier instruction"
    elif mutation == "messages":
        task["messages"][-1]["content"] = "Unrelated user goal"
    output = tmp_path / "frozen"
    freeze_tasks(selected, output)
    private = read(output / "private.json")[task["id"]]
    admission = private["calibration_admission"]
    assert admission["eligible"] is (mutation is None)
    assert admission["reasons"] == ([] if mutation is None else [
        "stale_public_messages" if mutation == "messages" else "stale_input_identity"])
    assert "calibration_candidate" not in private
    assert "calibration_admission" not in read(output / "tasks.json")[0]


def test_task_dir_unselected_prior_reference_is_not_implicitly_qualified(tmp_path, two_phase_task):
    prior = two_phase_task / "phase_0" / "task.json"
    saved = read(prior)
    saved["best_task"]["reference"]["trajectory"][1]["tools"][0]["arguments"] = '{"unqualified":true}'
    write(prior, saved)
    selected = load_tasks([{"task_dir": str(two_phase_task / "phase_1")}])
    assert len(selected) == 1
    freeze_tasks(selected, tmp_path / "frozen")
    admission = read(tmp_path / "frozen/private.json")[selected[0]["id"]]["calibration_admission"]
    assert admission["eligible"] is False
    assert "unsafe_reference_history" in admission["reasons"]


def _standalone_grade(bundle, phase="phase_0"):
    folder = bundle / phase
    saved = read(folder / "task.json")
    saved["best_task"].pop("grade_trustworthy", None)
    write(folder / "task.json", saved)
    grade = {"input_sha256": phase_input_sha256(folder),
             "grade_fcn_sha256": sha256_text((folder / "reward.py").read_bytes().decode("utf-8")),
             "decision": {"status": "passed", "eval_grade_safe": True}}
    assert grade["input_sha256"]
    write(folder / "grade.json", grade)
    return folder, grade


@pytest.mark.asyncio
@pytest.mark.parametrize("explicitly_untrusted", [False, True])
async def test_real_standalone_audit_admits_legacy_but_keeps_explicit_trust_blocker(
    qualified_task, monkeypatch, explicitly_untrusted,
):
    from src.grade.judge import RUBRICS
    from src.grade.report import grade_paths

    folder = qualified_task / "phase_0"
    saved = read(folder / "task.json")
    saved["best_task"].pop("grade_trustworthy", None)
    if explicitly_untrusted:
        saved["best_task"]["grade_trustworthy"] = False
    write(folder / "task.json", saved)

    async def passed_review(*args, **kwargs):
        return {"rubrics": [{"id": key, "status": "passed", "reason": "Frozen outcome verified",
                             "findings": [], **({"tier": "high"} if key == "rl_challenge" else {})}
                            for key in RUBRICS], "errors": {}, "confirmation": None, "usage": {}}

    monkeypatch.setenv("TASK_GRADE_TEST_KEY", "fixture-key")
    monkeypatch.setattr("src.grade.report.judge_task", passed_review)
    summary = await grade_paths([qualified_task], model="fixture", endpoint="https://example.invalid/v1",
                                api_key_env="TASK_GRADE_TEST_KEY")
    grade = read(folder / "grade.json")
    assert grade["precheck"]["passed"] and grade["decision"]["status"] == "passed"
    assert grade["decision"]["eval_grade_safe"] is not explicitly_untrusted
    assert summary["eval_eligible"] == int(not explicitly_untrusted)
    if explicitly_untrusted:
        with pytest.raises(ValueError, match="No executable tasks selected"):
            load_tasks([{"task_dir": str(folder)}], require_grade=True)
    else:
        assert load_tasks([{"task_dir": str(folder)}], require_grade=True)[0]["private"]["grade_qualified"]


@pytest.mark.parametrize("damage", [None, "missing_input", "missing_source", "stale_input", "stale_source"])
def test_standalone_grade_substitutes_only_current_frozen_safe_evidence(qualified_task, damage):
    folder, grade = _standalone_grade(qualified_task)
    if damage == "missing_input":
        grade.pop("input_sha256")
    elif damage == "missing_source":
        grade.pop("grade_fcn_sha256")
    elif damage == "stale_input":
        grade["input_sha256"] = "0" * 64
    elif damage == "stale_source":
        grade["grade_fcn_sha256"] = "0" * 64
    write(folder / "grade.json", grade)
    selected = load_tasks([{"task_dir": str(folder), "ignore_grade": True}])[0]
    assert selected["private"]["grade_qualified"] is (damage is None)
    assert selected["private"]["calibration_admission"]["eligible"] is False


@pytest.mark.parametrize("mutation", [None, "query", "opening", "time", "messages", "source", "environment", "schema"])
def test_standalone_grade_is_rechecked_against_actual_frozen_inputs(qualified_task, tmp_path, mutation):
    folder, _ = _standalone_grade(qualified_task)
    selected = load_tasks([{"task_dir": str(folder)}])
    task = selected[0]
    assert task["private"]["grade_qualified"] is True
    if mutation == "query":
        task["query"] += " Unreviewed duty"
    elif mutation == "opening":
        task["initial_state"]["Counter"]["done"] = True
    elif mutation == "time":
        task["opening_time"] = "2027-01-01T00:00:00Z"
    elif mutation == "messages":
        task["messages"][-1]["content"] = "Unreviewed request"
    elif mutation == "source":
        task["private"]["grade_fcn"] += "\n# unreviewed grader\n"
    elif mutation == "schema":
        task["schema_exporter_version"] = 3
    elif mutation == "environment":
        source = tmp_path / "alternative.py"
        source.write_bytes((qualified_task / "envs/Counter.py").read_bytes() + b"\n# alternative implementation\n")
        task["registry_source"] = {"Counter": {"path": str(source), "sha256": sha256_text(source.read_bytes().decode())}}
    output = tmp_path / "frozen"
    freeze_tasks(selected, output)
    private = read(output / "private.json")[task["id"]]
    assert private["grade_qualified"] is (mutation is None)
    assert private["standalone_grade_admission"]["eligible"] is (mutation is None)
    assert private["calibration_admission"]["eligible"] is False
    assert "standalone_grade_candidate" not in private
    assert "standalone_grade_admission" not in read(output / "tasks.json")[0]


@pytest.mark.parametrize("mutate", [False, True])
def test_prepare_checks_standalone_grade_after_freeze(qualified_task, tmp_path, monkeypatch, mutate):
    folder, _ = _standalone_grade(qualified_task)
    config = tmp_path / "standalone.yaml"
    model = {"backend": "api", "model": "fake", "name": "fake", "n_samples": 1}
    write(config, {"tasks": [], "solvers": [model], "judge": model, "judge_modes": ["grade"]})
    if mutate:
        def changed_freeze(tasks, output):
            tasks[0]["query"] += " Unreviewed duty"
            return freeze_tasks(tasks, output)
        monkeypatch.setattr("src.eval.toolagent.run.freeze_tasks", changed_freeze)
        with pytest.raises(ValueError, match="qualified grade_fcn"):
            prepare(config, tmp_path / "run", task_dir_paths=[folder])
        assert not (tmp_path / "run/details/manifest.json").exists()
    else:
        prepare(config, tmp_path / "run", task_dir_paths=[folder])
        private = read(tmp_path / "run/details/private.json")["task-0000"]
        assert private["standalone_grade_admission"]["input_status"] == "verified"
        assert private["calibration_admission"]["eligible"] is False


def test_standalone_grade_does_not_bypass_source_quarantine(qualified_task, monkeypatch):
    folder, grade = _standalone_grade(qualified_task)
    monkeypatch.setattr("src.grade.admission.QUARANTINED_SOURCES", frozenset([grade["grade_fcn_sha256"]]))
    selected = load_tasks([{"task_dir": str(folder), "ignore_grade": True}])[0]
    assert selected["private"]["grade_qualified"] is False


@pytest.mark.parametrize("scope", ["current", "prior"])
def test_standalone_grade_keeps_known_quality_history_exclusions(two_phase_task, scope):
    folder = two_phase_task / ("phase_1" if scope == "current" else "phase_0")
    construction = read(folder / "construction.json")
    construction["construction"]["quality_acceptance"] = {
        "status": "waived", "source": "review", "repair_count": 0, "reasons": ["naturalness"]}
    write(folder / "construction.json", construction)
    later, _ = _standalone_grade(two_phase_task, "phase_1")
    selected = load_tasks([{"task_dir": str(later), "ignore_grade": True}])[0]
    assert selected["private"]["grade_qualified"] is False
    assert selected["private"]["calibration_admission"]["eligible"] is False


def test_task_dir_snapshot_hash_is_verified_before_loading_code(qualified_task, tmp_path, monkeypatch):
    selected = load_tasks([{"task_dir": str(qualified_task)}])
    source = qualified_task / "envs/Counter.py"
    source.write_bytes(source.read_bytes() + b"\n# unqualified change\n")
    monkeypatch.setattr("src.eval.toolagent.core.tasks.make_manager",
                        lambda *args: pytest.fail("Changed source must never be imported"))
    with pytest.raises(ValueError, match="Frozen environment hash mismatch"):
        freeze_tasks(selected, tmp_path / "frozen")


@pytest.mark.asyncio
async def test_task_dir_evaluation_and_offline_bind_keep_source_artifacts(qualified_task, tmp_path, monkeypatch):
    from src.eval.toolagent.run import execute
    from src.tools.tool_parser import ToolCall
    from tests.test_toolagent_eval import FakeBackend

    folder, _ = _standalone_grade(qualified_task)
    originals = {path: path.read_bytes() for path in qualified_task.rglob("*") if path.is_file()}
    config = tmp_path / "two-solvers.yaml"
    base = {"backend": "api", "n_samples": 2}
    write(config, {
        "tasks": [],
        "solvers": [{**base, "name": "student", "model": "student-model"},
                    {**base, "name": "teacher", "model": "teacher-model"}],
        "judge": {"backend": "api", "model": "unused"}, "judge_modes": ["grade"],
    })

    def backend(model):
        if model["name"] == "student":
            return FakeBackend([([], "Unable to complete.", False, None)])
        return FakeBackend([([ToolCall(name="counter_complete", arguments="{}")], "", False, None),
                            ([], "Completed.", False, None)])

    monkeypatch.setattr("src.eval.toolagent.runtime.rollout.backend", backend)
    result = await evaluate(task_dir=qualified_task.parent, require_grade=True, bind_tasks=False,
                            config=config, run_dir=tmp_path / "run")
    assert result["complete"] and not (folder / "eval").exists()
    monkeypatch.setattr("src.eval.toolagent.run.rollout", lambda *a, **k: pytest.fail("Bind must not run a solver"))
    monkeypatch.setattr("src.eval.toolagent.evaluation.grade.grade_judge",
                        lambda *a, **k: pytest.fail("Bind and resume must not rejudge completed evidence"))
    bound = await execute(result["run_dir"], command="bind", student_solver="student", teacher_solver="teacher")
    assert bound["complete"] and bound["task_binding"]["bound_phases"] == 1
    summary = read(folder / "eval/summary.json")
    assert summary["solvers"]["student"]["mean_grade_reward"] == 0.0
    assert summary["solvers"]["teacher"]["mean_grade_reward"] == 1.0
    assert summary["solvers"]["teacher"]["clean_passing_samples"] == [0, 1]
    assert summary["routing"]["bucket"] == "hard_teacher_solved"
    local = {path: path.read_bytes() for path in (folder / "eval").rglob("*") if path.is_file()}
    assert (await execute(result["run_dir"], bind_tasks=False))["complete"]
    assert all(path.read_bytes() == contents for path, contents in local.items())
    assert all(path.read_bytes() == contents for path, contents in originals.items())


@pytest.mark.asyncio
async def test_reused_rollout_rebinds_new_grader_without_loading_environment(tmp_path, monkeypatch):
    from tests.test_task_eval_store_restore import bound, attempt, judgment
    from src.eval.toolagent.core.task_eval_store import sync_attempt_to_task, sync_judgment_to_task
    from src.eval.toolagent.run import run_rollouts

    task, model, runtime, phase = bound.__wrapped__(tmp_path)
    model = {**model, "n_samples": 1}
    old_private, new_private = {"grade_fcn": "old grader"}, {"grade_fcn": "new grader"}
    saved = attempt(task, model)
    sync_attempt_to_task(task, saved, model=model, runtime=runtime, private=old_private)
    sync_judgment_to_task(task, judgment(task, model), "grade")
    write(phase / "eval/summary.json", {"stale": True})
    run = tmp_path / "new-run/details"
    write(run / "private.json", {task["id"]: new_private})
    monkeypatch.setattr("src.eval.toolagent.run.make_manager", lambda *args: pytest.fail("Cache reuse must not load tools"))
    monkeypatch.setattr("src.eval.toolagent.run.rollout", lambda *args: pytest.fail("Cache reuse must not call a solver"))
    await run_rollouts(run, {"config": {"solvers": [model], "runtime": runtime}}, [task])
    assert read(run / "attempts/task-0000__fake__000.json")["session_id"] == saved["session_id"]
    local = read(phase / "eval/attempts/fake__000.json")
    assert local["task_fingerprints"]["grade_fcn_sha256"] == sha256_text("new grader")
    assert not (phase / "eval/judgments/grade/fake__000.json").exists()
    assert not (phase / "eval/summary.json").exists()
    from src.eval.toolagent.core.task_eval_store import sync_run_to_task_dirs
    sync_run_to_task_dirs(run, {"config": {"solvers": [model], "runtime": runtime,
                                          "judge_modes": ["grade"]}}, [task])
    metrics = read(phase / "eval/solvers/fake.json")
    assert metrics["complete_attempts"] == 1
    assert metrics["valid_judgments"] == 0 and metrics["complete"] is False


def test_task_dir_minimal_diagnostics_preserve_independent_grade_but_not_generation_trust(qualified_task, tmp_path):
    folder = qualified_task / "phase_0"
    diagnostics = folder / "construction.json"
    assert diagnostics.resolve() == qualified_task.resolve() / "phase_0" / "construction.json"
    diagnostics.unlink()
    with pytest.raises(FileNotFoundError, match="construction.json"):
        load_query_sample(folder)  # Existing generation/export callers remain strict.
    _standalone_grade(qualified_task)
    tasks = load_tasks([{"task_dir": str(folder)}], require_grade=True)
    assert tasks[0]["private"]["grade_qualified"]
    freeze_tasks(tasks, tmp_path / "frozen")
    private = read(tmp_path / "frozen/private.json")["task-0000"]
    assert private["standalone_grade_admission"]["eligible"]
    assert not private["calibration_admission"]["eligible"]


@pytest.mark.parametrize("damage", ["corrupt_diagnostics", "missing_state", "missing_request", "missing_reward"])
def test_optional_diagnostics_do_not_mask_present_corruption_or_missing_core(qualified_task, damage):
    folder = qualified_task / "phase_0"
    if damage == "corrupt_diagnostics":
        (folder / "construction.json").write_text("{broken")
    else:
        filename = {"missing_state": "state.json", "missing_request": "task.md", "missing_reward": "reward.py"}[damage]
        path = folder / filename
        assert path.resolve() == qualified_task.resolve() / "phase_0" / filename
        path.unlink()
    with pytest.raises((OSError, ValueError)):
        load_tasks([{"task_dir": str(folder)}], ignore_grade=True)


@pytest.mark.parametrize("selector", ["task_dir", "checkpoint"])
@pytest.mark.parametrize("mutation", [None, "opening", "clock", "request", "tools", "schema"])
def test_calibration_matches_exporter_on_unselected_ancestor_inputs(two_phase_task, tmp_path, selector, mutation):
    prior = two_phase_task / "phase_0"
    if mutation == "opening":
        state = read(prior / "state.json")
        state["init_state"]["Counter"]["done"] = True
        write(prior / "state.json", state)
    elif mutation == "clock":
        record = read(prior / "task.json")
        record["start_time"] = "2027-01-01T00:00:00Z"
        write(prior / "task.json", record)
    elif mutation == "request":
        (prior / "task.md").write_text("Complete different work.")
    elif mutation == "tools":
        record = read(prior / "task.json")
        record["best_task"]["reference"]["trajectory"][1]["tools"][0]["arguments"] = '{"unqualified":true}'
        write(prior / "task.json", record)
    elif mutation == "schema":
        record = read(prior / "construction.json")
        record["construction"]["schema_exporter_version"] = 3
        write(prior / "construction.json", record)
    target = two_phase_task / "phase_1"
    tasks = load_tasks([{selector: str(target)}])
    freeze_tasks(tasks, tmp_path / "frozen")
    admission = read(tmp_path / "frozen/private.json")["task-0000"]["calibration_admission"]
    log = ExportLog()
    rows = convert_to_slime_format(load_query_sample(target), log=log)
    assert admission["eligible"] is bool(rows)
    assert admission["eligible"] is (mutation is None)
    if mutation in {"opening", "clock", "schema"}:
        assert admission["reasons"] == ["unsafe_reference_history"]
        assert log.excluded[-1]["reason"] == "unsafe_reference_history"


@pytest.mark.parametrize("selector", ["task_dir", "checkpoint"])
@pytest.mark.parametrize("escape", ["absolute", "parent", "symlink"])
def test_task_bundle_freeze_checks_containment_before_import(qualified_task, tmp_path, monkeypatch, selector, escape):
    header = read(qualified_task / "lifecycle.json")
    external = tmp_path / "library" / "Counter.py"
    if escape == "absolute":
        binding_path = str(external)
    elif escape == "parent":
        binding_path = "../../library/Counter.py"
    else:
        link = qualified_task / "envs" / "Escaped.py"
        link.symlink_to(external)
        binding_path = "envs/Escaped.py"
    header["environment_bindings"]["Counter"]["path"] = binding_path
    write(qualified_task / "lifecycle.json", header)
    tasks = load_tasks([{selector: str(qualified_task)}])

    def unexpected_manager(*args, **kwargs):
        pytest.fail("Escaping frozen source must be rejected before module import")

    monkeypatch.setattr("src.eval.toolagent.core.tasks.make_manager", unexpected_manager)
    with pytest.raises(ValueError, match="frozen envs"):
        freeze_tasks(tasks, tmp_path / "frozen")


def test_shared_registry_checkpoint_remains_supported(qualified_task, tmp_path):
    sample = load_query_sample(qualified_task)
    registry = tmp_path / "shared-registry.json"
    write(registry, {"Counter": {"path": str(tmp_path / "library" / "Counter.py")}})
    sample["environment_config_path"] = str(registry)
    checkpoint = tmp_path / "checkpoint.json"
    write(checkpoint, sample)
    tasks = load_tasks([{"checkpoint": str(checkpoint)}])
    freeze_tasks(tasks, tmp_path / "frozen")
    assert read(tmp_path / "frozen/tasks.json")[0]["tools"]


@pytest.mark.parametrize("selector", ["task_dir", "checkpoint"])
@pytest.mark.parametrize("damage", ["missing", "empty", "invalid"])
def test_task_bundle_requires_checksum_before_import(qualified_task, tmp_path, monkeypatch, selector, damage):
    header = read(qualified_task / "lifecycle.json")
    binding = header["environment_bindings"]["Counter"]
    if damage == "missing":
        binding.pop("sha256")
    else:
        binding["sha256"] = "" if damage == "empty" else "z" * 64
    write(qualified_task / "lifecycle.json", header)
    tasks = load_tasks([{selector: str(qualified_task)}])

    def unexpected_manager(*args, **kwargs):
        pytest.fail("Missing or invalid frozen checksum must be rejected before module import")

    monkeypatch.setattr("src.eval.toolagent.core.tasks.make_manager", unexpected_manager)
    with pytest.raises(ValueError, match="Frozen environment hash mismatch"):
        freeze_tasks(tasks, tmp_path / "frozen")


@pytest.mark.parametrize("selector", ["task_dir", "checkpoint"])
def test_task_bundle_accepts_matching_uppercase_checksum(qualified_task, tmp_path, selector):
    header = read(qualified_task / "lifecycle.json")
    binding = header["environment_bindings"]["Counter"]
    binding["sha256"] = binding["sha256"].upper()
    write(qualified_task / "lifecycle.json", header)
    tasks = load_tasks([{selector: str(qualified_task)}])
    freeze_tasks(tasks, tmp_path / "frozen")
    assert read(tmp_path / "frozen/tasks.json")[0]["tools"]
