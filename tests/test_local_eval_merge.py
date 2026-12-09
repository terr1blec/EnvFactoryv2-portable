"""Stash/HEAD integration: task-local evaluation must retain frozen qualification gates."""
from unittest.mock import AsyncMock, patch

import pytest

from src.data import process_data
from src.eval.toolagent.core.config import CONFIG_DIR, load
from src.eval.toolagent.core.storage import read, write
from src.eval.toolagent.core.tasks import freeze_tasks, load_tasks
from src.eval.toolagent.run import evaluate, main, prepare
from src.grade.scanner import phase_input_sha256
from src.utils.hashing import sha256_text
from tests.test_export_rows import qualified_task, two_phase_task


@pytest.mark.parametrize("entry", ["api", "cli"])
@pytest.mark.parametrize("kind, preset", [("query", "query_json.yaml"), ("task_dir", "rl_api.yaml")])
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
    monkeypatch.setenv("EVAL_QUERY_JSON", "")
    cfg = load(CONFIG_DIR / "query_json.yaml", query_json_path=tmp_path / "query.json",
               task_roots=["tasks"], bind_tasks=False, samples=2, judge_modes=["llm"])
    assert cfg["judge_modes"] == ["llm"] and cfg["solvers"][0]["n_samples"] == 2
    assert cfg["bind_tasks"] is False
    assert cfg["runtime"]["max_tool_response_length"] == 0
    with pytest.raises(ValueError, match="Choose one input"):
        load(CONFIG_DIR / "rl_api.yaml", input_path="row.jsonl", task_dir_paths=["tasks"])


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
    saved["best_task"]["grade_trustworthy"] = False
    write(folder / "task.json", saved)
    grade = {"input_sha256": phase_input_sha256(folder),
             "grade_fcn_sha256": sha256_text((folder / "reward.py").read_bytes().decode("utf-8")),
             "decision": {"status": "passed", "eval_grade_safe": True}}
    assert grade["input_sha256"]
    write(folder / "grade.json", grade)
    return folder, grade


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


@pytest.mark.parametrize("mutation", [None, "query", "opening", "time", "messages", "source", "environment"])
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
    monkeypatch.setattr(process_data, "_QUARANTINED_SOURCES", frozenset([grade["grade_fcn_sha256"]]))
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


@pytest.mark.parametrize("damage", [None, "missing_input", "missing_source", "stale_input", "stale_source"])
def test_require_grade_admission_matches_both_frozen_receipt_hashes(qualified_task, damage):
    from src.eval.toolagent.core.task_eval_store import phase_grade_allows_eval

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
    allowed, reason = phase_grade_allows_eval(folder, require_grade=True)
    assert allowed is (damage is None)
    assert reason == ("passed" if damage is None else "stale_grade")


@pytest.mark.parametrize("safe", ["missing", None, False, 0, "false", 1, True])
def test_require_grade_needs_explicit_boolean_eval_safety(qualified_task, safe):
    from src.eval.toolagent.core.task_eval_store import phase_grade_allows_eval

    folder, grade = _standalone_grade(qualified_task)
    if safe == "missing":
        grade["decision"].pop("eval_grade_safe")
    else:
        grade["decision"]["eval_grade_safe"] = safe
    write(folder / "grade.json", grade)
    assert phase_grade_allows_eval(folder, require_grade=True)[0] is (safe is True)
    assert phase_grade_allows_eval(folder)[0] is (safe is not False)


@pytest.mark.parametrize("receipt", [[], None, "passed", {"decision": []}, {"decision": "passed"}])
@pytest.mark.parametrize("require_grade", [False, True])
def test_malformed_grade_receipts_are_rejected_without_crashing(qualified_task, receipt, require_grade):
    from src.eval.toolagent.core.task_eval_store import phase_grade_allows_eval

    folder = qualified_task / "phase_0"
    write(folder / "grade.json", receipt)
    assert phase_grade_allows_eval(folder, require_grade=require_grade) == (False, "corrupt_grade")


def test_task_dir_snapshot_hash_is_verified_before_loading_code(qualified_task, tmp_path, monkeypatch):
    selected = load_tasks([{"task_dir": str(qualified_task)}])
    source = qualified_task / "envs/Counter.py"
    source.write_bytes(source.read_bytes() + b"\n# unqualified change\n")
    monkeypatch.setattr("src.eval.toolagent.core.tasks.make_manager",
                        lambda *args: pytest.fail("Changed source must never be imported"))
    with pytest.raises(ValueError, match="Frozen environment hash mismatch"):
        freeze_tasks(selected, tmp_path / "frozen")
