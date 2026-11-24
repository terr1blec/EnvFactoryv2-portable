from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from src.analysis.task_quality_report import build_report, canonical, main, render_markdown


ROOT = Path(__file__).resolve().parents[1]
SOURCE = b'''raise RuntimeError("Environment source must never execute")
class Example:
    @tool
    def list_records(self):
        return []
    @tool
    def save_record(self, value):
        return value
    def private_helper(self):
        pass
'''


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def bundle(tmp_path, monkeypatch):
    from src.data import task_bundle

    monkeypatch.setattr(task_bundle, "run_id", lambda: "fixture-run")
    monkeypatch.setattr(task_bundle, "utc_now", lambda: "2026-01-01T00:00:00Z")
    folder = tmp_path / "tasks" / "batch"
    source_map = {name: {"source_code": SOURCE, "source_path": f"library/{name}.py", "path": f"library/{name}.py"} for name in ("Alpha", "Beta")}
    manager = SimpleNamespace(_servers=source_map, builtin_servers=set())

    def task(index, qualified, calls):
        return {
            "query": "Reconcile the account records and save the corrected values.", "candidate_index": index,
            "covered": [f"phase_{index + 1}"], "validity_status": "valid", "grade_trustworthy": qualified,
            "grade_status": "successful" if qualified else "failed", "grade_error": "" if qualified else "audit mismatch",
            "grade_fcn": 'raise RuntimeError("Reward must never execute")\n',
            "spec": {"checks": [{"id": "check_1"}]},
            "construction": {"qualification": {"status": "qualified" if qualified else "failed"},
                "judges": {"review": {"accepted": True}, "forward": {"decision": True}, "backward": {"decision": True}},
                "review": {"accepted": False},
                **({"contract_repair": {"parent": 0, "round": 1}} if index else {})},
            "reference": {"judge": {"decision": True}, "trajectory": [
                {"role": "assistant", "content": "", "tools": [{"name": name, "arguments": {}} for name in calls]},
                {"role": "tool", "tools": [{"name": name, "result": {}} for name in calls]},
                {"role": "assistant", "content": "Done"}], "termination_reason": "assistant_final"},
        }

    tasks = [task(0, True, ["alpha_list_records", "alpha_save_record"]), task(1, False, ["alpha_list_records", "beta_list_records", "beta_save_record"])]
    turns = []
    rejected_candidate = deepcopy(tasks[0])
    rejected_candidate.update(candidate_index=99, validity_status="invalid")
    rejected_candidate["construction"] = {"judges": {"review": {"accepted": False, "feedback": [{"owner": "propose", "problem": "missing field"}]}}, "rejection": {"reason": "judge_reject", "evidence": "field missing"}}
    for task_record in tasks:
        turns.append({"start_time": "2026-01-01T00:00:00Z", "end_time": "2026-01-02T00:00:00Z", "best_task": task_record,
                      "tasks": [deepcopy(task_record), *([deepcopy(rejected_candidate)] if task_record["candidate_index"] == 0 else [])],
                      "init_state": {}, "final_state": {}, "next_state": {}})
    phases = [
        {"id": "phase_1", "status": "done", "envs": ["Alpha", "Beta"]},
        {"id": "phase_2", "status": "done", "envs": ["Alpha", "Beta"]},
        {"id": "phase_3", "status": "skipped", "envs": ["Alpha", "Beta"], "skip_reason": "ladder_blocked:budget: exhausted"},
    ]
    sample = {"id": "lifecycle-fixture", "status": "finalized", "outcome": "incomplete", "envs": ["Alpha", "Beta"],
              "plan": {"persona": {}, "phases": [{"envs": phase["envs"]} for phase in phases]},
              "scenarios": [{"phases": phases, "turns": turns}]}
    task_bundle.save_task(sample, folder, manager)
    write_json(folder / "run.json", {"run_id": "fixture-run", "generation_outcome": "completed", "valid_tasks": 2,
               "qualified_graders": 1, "lifecycles_completed": 0, "started_at": "2026-01-01T00:00:00Z", "finished_at": "2026-01-01T00:00:12Z"})
    rejected_turn = {"tasks": [rejected_candidate], "candidates": [rejected_candidate], "construction": {"rejection": {"reason": "budget", "evidence": "exhausted"}}}
    write_json(folder / "phase_2" / "construction.json", rejected_turn)
    return SimpleNamespace(folder=folder, root=folder.parent, sample=sample, tmp=tmp_path)


def test_current_writer_quality_phase_identity_and_diversity(bundle):
    report = build_report([bundle.root])
    assert report["funnel"]["batch_folders"] == 1
    assert report["funnel"]["parsed_lifecycles"] == 1
    assert report["funnel"]["planned_phases_observed"] == 3
    assert report["funnel"]["committed_phases"] == 2
    assert report["funnel"]["valid_tasks"] == 2
    assert report["funnel"]["qualified_graders"] == 1
    assert report["funnel"]["actual_exported_phases"]["status"] == "unknown"
    phases = report["lifecycles"][0]["phases"]
    assert phases[0]["folder_phase"] == "phase_0" and phases[0]["phase_id"] == "phase_1"
    assert phases[0]["planned_systems"]["value"] == ["Alpha", "Beta"]
    assert phases[0]["actual_systems"]["value"] == ["Alpha"]
    assert phases[1]["actual_systems"]["value"] == ["Alpha", "Beta"]
    assert phases[0]["reference_calls"]["value"] == 2
    assert phases[0]["reference_steps"]["value"] == 2
    assert report["quality"]["judges"]["review"]["counts"] == {"pass": 2}
    assert report["quality"]["discarded_candidates"] == 2
    assert report["quality"]["observed_binding_repair_candidates"] == 1
    assert report["quality"]["skipped_phase_reason_counts"] == {"budget": 1}
    assert report["quality"]["rejection_reason_counts"] == {"budget": 1, "judge_reject": 2}
    assert report["quality"]["judge_rejection_categories"] == {"review/propose": 2}
    assert report["quality"]["discarded_candidate_judges"]["review"]["counts"] == {"reject": 2}
    assert report["diversity"]["near_duplicates"]["affected_text_fraction"]["value"] == 1
    assert report["diversity"]["near_duplicates"]["matching_pair_fraction"]["value"] == 1
    assert report["diversity"]["environment_phase_use"]["top_share"]["value"] == pytest.approx(2 / 3)
    assert report["lifecycles"][0]["ecosystem"]["status"] == "unknown"
    assert (bundle.folder / "phase_0" / "reward.py").is_file()
    assert (bundle.folder / "phase_1" / "reward_draft.py").is_file()


def test_export_actual_rows_join_authored_not_folder_phase(bundle):
    path = bundle.tmp / "exports" / "train.jsonl"
    path.parent.mkdir()
    rows = [{"id": "lifecycle-fixture:phase_1", "metadata": {"phase_id": "phase_1"}},
            {"id": "lifecycle-fixture:phase_1", "metadata": {}}, {"id": "other:phase_1", "metadata": {}}]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    write_json(path.parent / "manifest.json", {"source_runs": ["other-run"], "files": {str(path): {"kind": "slime", "split": "train", "rows": 3}}, "filters": {"slime": {"exported": 3}}, "excluded": []})
    report = build_report([bundle.root], export_paths=[path.parent])
    assert report["exports"]["unique_cohort_phases"]["value"] == 1
    assert report["exports"]["rows"][1]["duplicate_identity"]
    assert report["exports"]["outside_cohort_rows"] == 1
    assert report["exports"]["manifests"][0]["attribution"] == "mixed_or_unattributed"
    assert report["funnel"]["actual_exported_valid_phases"]["value"] == 1
    assert report["cost_and_speed"]["per_exported_valid_task"]["batch_wall_seconds"]["value"] == 12


@pytest.mark.parametrize("kind", ["missing", "empty_dir", "manifest_only", "malformed", "sft"])
def test_unavailable_or_unattributed_exports_are_unknown(bundle, kind):
    path = bundle.tmp / "exports"
    if kind != "missing":
        path.mkdir()
    if kind == "manifest_only":
        write_json(path / "manifest.json", {"source_runs": ["fixture-run"], "filters": {"slime": {"exported": 500}}})
    if kind == "malformed":
        (path / "train.jsonl").write_text('{bad}\n')
    if kind == "sft":
        (path / "train.jsonl").write_text('{"messages": []}\n')
    report = build_report([bundle.root], export_paths=[path])
    assert report["exports"]["unique_cohort_phases"]["status"] == "unknown"


def test_existing_finalized_log_usage_schema_and_discarded(bundle):
    records = {
        "phase_1": [{"agent": "Propose", "usage": {"requests": 3, "prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15, "cost": 0.25, "cache_hit_tokens": None}}],
        "_discarded": [{"agent": "Discarded", "usage": {"requests": 1, "prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5, "cost": 0.1}}],
    }
    write_json(bundle.folder / "logs" / "QueryGen" / "trace.json", records)
    write_json(bundle.folder / "logs" / "QueryGen" / "in_progress" / "trace.json", records)
    export = bundle.tmp / "train.jsonl"
    export.write_text('{"id": "lifecycle-fixture:phase_1"}\n')
    report = build_report([bundle.root], export_paths=[export], log_roots=[bundle.folder / "logs"])
    usage = report["cost_and_speed"]
    assert usage["totals"]["usage_records"] == 2
    assert usage["totals"]["total_tokens"]["total"]["value"] == 20
    assert usage["totals"]["cost"]["total"]["value"] == pytest.approx(0.35)
    assert usage["totals"]["cache_hit_tokens"]["total"]["status"] == "unknown"
    assert usage["per_exported_valid_task"]["total_tokens"]["value"] == 20
    assert usage["per_exported_valid_task"]["cost"]["value"] == pytest.approx(0.35)
    assert usage["agent_wall_seconds"]["status"] == "unknown"
    assert usage["retries"]["status"] == "unknown"
    assert "batch-wide" in usage["scope"]


def test_missing_usage_record_does_not_disappear_from_cost_denominator(bundle):
    write_json(bundle.folder / "logs" / "QueryGen" / "trace.json", {
        "phase_1": [{"agent": "Propose", "usage": {"total_tokens": 15, "cost": 0.25}},
                    {"agent": "Propose", "output": "No usage returned"}]})
    report = build_report([bundle.root])
    totals = report["cost_and_speed"]["totals"]
    assert totals["usage_records"] == 2
    assert totals["total_tokens"]["observed_sum"] == 15
    assert totals["total_tokens"]["unknown_records"] == 1
    assert totals["total_tokens"]["total"]["status"] == "unknown"
    assert totals["cost"]["total"]["status"] == "unknown"


def registries(tmp_path, sources=None):
    root = tmp_path / "catalog"
    sources = sources or {"Alpha": SOURCE, "Beta": SOURCE, "Unused": SOURCE}
    entries = {}
    for name, source in sources.items():
        source_path = root / "envs_new" / "tools" / (name + ".py")
        source_path.parent.mkdir(parents=True, exist_ok=True)
        source_path.write_bytes(source)
        entries[name] = {"path": f"envs_new/tools/{name}.py", "code_sha256": hashlib.sha256(source).hexdigest()}
        write_json(root / "envs_new" / "sketches" / (name + ".json"), {"tools": [{"name": "list_records", "writes": False}, {"name": "save_record", "writes": True}]})
    env = root / "configs" / "environment_config.json"
    eco = root / "configs" / "ecosystem_config.json"
    write_json(env, entries)
    write_json(eco, {"Shared": {"environments": {"Alpha": "Account operator", "Beta": "Record reviewer"}}, "Overlap": {"environments": {"Alpha": "Shared operator"}}})
    return env, eco


def test_registry_only_and_frozen_ast_coverage_metadata(bundle):
    env, eco = registries(bundle.tmp)
    registry_only = build_report(environment_config=env, ecosystem_config=eco)
    assert registry_only["registry"]["environments"]["value"] == 3
    assert registry_only["registry"]["ecosystems"]["value"] == 2
    assert registry_only["registry"]["unique_members"]["value"] == 2
    assert registry_only["registry"]["standalone"]["value"] == 1
    assert len(registry_only["tool_coverage"]) == 3
    report = build_report([bundle.root], environment_config=env, ecosystem_config=eco)
    alpha = next(row for row in report["tool_coverage"] if row["environment"] == "Alpha")
    assert alpha["all_tools"]["value"] == ["list_records", "save_record"]
    assert alpha["coverage"]["value"] == 1
    assert alpha["read_write_calls"] == {"read": 2, "write": 1, "unknown": 0}
    assert alpha["read_write_ratio"]["value"] == 2
    assert report["registry"]["standalone_not_observed_in_references"] == ["Unused"]
    assert report["diversity"]["ecosystem_lifecycles"]["unknown"] == 1


def test_canonical_registry_role_maps_match_documented_library_counts():
    report = build_report(environment_config=ROOT / "configs/environment_config.json",
                          ecosystem_config=ROOT / "configs/ecosystem_config.json")
    assert [report["registry"][key]["value"] for key in ("environments", "ecosystems", "unique_members", "standalone")] == [257, 22, 109, 148]
    assert not report["input_issues"]


def test_legacy_ecosystem_name_lists_remain_supported(tmp_path):
    env, eco = registries(tmp_path)
    write_json(eco, {"Legacy": {"environments": ["Alpha", "Beta"]}})
    report = build_report(environment_config=env, ecosystem_config=eco)
    assert report["registry"]["unique_members"]["value"] == 2
    assert report["registry"]["standalone"]["value"] == 1


def test_source_versions_do_not_share_arbitrary_denominators(bundle):
    changed = SOURCE + b'\nclass Added:\n    @tool\n    def extra_tool(self):\n        pass\n'
    env, eco = registries(bundle.tmp, {"Alpha": changed, "Beta": SOURCE})
    report = build_report([bundle.root], environment_config=env, ecosystem_config=eco)
    alpha_versions = [row for row in report["tool_coverage"] if row["environment"] == "Alpha"]
    assert len(alpha_versions) == 2
    assert sorted(len(row["all_tools"]["value"]) for row in alpha_versions) == [2, 3]
    observed = next(row for row in alpha_versions if row["observed_tools"])
    assert observed["read_write_calls"]["unknown"] == 3


def test_ast_invalid_or_tampered_source_stays_unknown(bundle):
    source = bundle.folder / "envs" / "Alpha.py"
    source.write_text("def broken(")
    report = build_report([bundle.root])
    alpha = next(row for row in report["tool_coverage"] if row["environment"] == "Alpha")
    assert alpha["coverage"]["status"] == "unknown"
    assert any("source hash mismatch" in issue["reason"] for issue in report["input_issues"])
    lifecycle = read_json(bundle.folder / "lifecycle.json")
    lifecycle["environment_bindings"]["Alpha"]["sha256"] = hashlib.sha256(source.read_bytes()).hexdigest()
    write_json(bundle.folder / "lifecycle.json", lifecycle)
    report = build_report([bundle.root])
    assert any("never closed" in issue["reason"] or "invalid syntax" in issue["reason"] for issue in report["input_issues"])


def test_legacy_nested_sample_is_supported_without_executing_sources(bundle):
    path = bundle.tmp / "legacy.json"
    write_json(path, bundle.sample)
    report = build_report([path])
    assert report["funnel"]["committed_phases"] == 2
    assert report["funnel"]["valid_tasks"] == 2
    assert report["lifecycles"][0]["format"] == "legacy_nested_json"
    assert all(row["coverage"]["status"] == "unknown" for row in report["tool_coverage"])


@pytest.mark.parametrize("shape", [None, [], 3, "old", {"scenarios": None}, {"scenarios": []}, {"scenarios": [None]}, {"scenarios": [{"turns": 3}], "id": "bad"}])
def test_malformed_and_unsupported_samples_do_not_crash(tmp_path, shape):
    path = tmp_path / "raw.json"
    write_json(path, shape)
    report = build_report([path])
    assert report["input_issues"]
    canonical(report)


@pytest.mark.parametrize("field,value", [("reference", []), ("trajectory", [None]), ("trajectory", [{"role": "assistant", "tools": 7}]), ("trajectory", [{"role": "assistant", "tools": [None]}])])
def test_malformed_reference_shapes_are_unknown_not_zero(bundle, field, value):
    path = bundle.folder / "phase_0" / "task.json"
    task = read_json(path)
    if field == "reference":
        task["best_task"]["reference"] = value
    else:
        task["best_task"]["reference"][field] = value
    write_json(path, task)
    report = build_report([bundle.root])
    phase = report["lifecycles"][0]["phases"][0]
    assert phase["reference_calls"]["status"] == "unknown"
    assert phase["actual_systems"]["status"] == "unknown"
    assert report["input_issues"]


@pytest.mark.parametrize("value", [[], {"Alpha": 7}, {"Alpha": {"path": None}}])
def test_bad_registries_do_not_become_invented_zero(tmp_path, value):
    env = tmp_path / "configs" / "environment_config.json"
    write_json(env, value)
    report = build_report(environment_config=env)
    assert report["input_issues"]
    if not isinstance(value, dict) or isinstance(value.get("Alpha"), int):
        assert report["registry"]["environments"]["status"] == "unknown"


def test_plan_only_and_early_failed_batches_are_funnel_inputs(tmp_path):
    root = tmp_path / "tasks"
    write_json(root / "planned" / "plan.json", {"phases": [{"envs": ["Alpha"]}, {"envs": ["Alpha", "Beta"]}]})
    write_json(root / "failed" / "run.json", {"generation_outcome": "failed"})
    report = build_report([root])
    assert report["funnel"]["batch_folders"] == 2
    assert report["funnel"]["parsed_lifecycles"] == 0
    assert report["funnel"]["plan_only_batches"] == 1
    assert report["funnel"]["planned_phases_observed"] == 2
    assert report["funnel"]["committed_phases"] == 0
    assert report["cost_and_speed"]["batch_wall_seconds_sum"]["status"] == "unknown"


def snapshot(root):
    return {str(p.relative_to(root)): (p.read_bytes(), p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file()}


def test_deterministic_and_read_only_repeated_inputs(bundle):
    before = snapshot(bundle.root)
    first = build_report([bundle.root, bundle.folder, bundle.folder / "phase_0"])
    second = build_report([bundle.folder / "phase_0", bundle.root, bundle.folder])
    assert canonical(first) == canonical(second)
    assert render_markdown(first) == render_markdown(second)
    assert render_markdown(first).startswith("# Missing logs and required inputs\n")
    assert snapshot(bundle.root) == before


@pytest.mark.parametrize("alias", ["inside", "symlink", "hardlink", "phase_input", "lifecycle_file"])
def test_cli_refuses_output_inside_or_aliasing_inputs(bundle, alias):
    target = bundle.folder / "phase_0" / "task.json"
    inputs = [bundle.root]
    if alias == "inside":
        output = bundle.folder / "new-report.json"
    elif alias == "phase_input":
        inputs = [bundle.folder / "phase_0"]
        output = bundle.folder / "new-report.json"
    elif alias == "lifecycle_file":
        inputs = [bundle.folder / "lifecycle.json"]
        output = bundle.folder / "new-report.json"
    else:
        output = bundle.tmp / "alias.json"
        if alias == "symlink":
            output.symlink_to(target)
        else:
            os.link(target, output)
    before = snapshot(bundle.root)
    with pytest.raises(SystemExit) as exc:
        main([*(str(p) for p in inputs), "--json-output", str(output)])
    assert exc.value.code == 2
    assert snapshot(bundle.root) == before


def test_cli_protects_registry_sources_and_sketches(bundle):
    env, eco = registries(bundle.tmp)
    for output in (env.parent.parent / "envs_new" / "tools" / "Alpha.py", env.parent.parent / "envs_new" / "tools" / "new.py", env.parent.parent / "envs_new" / "sketches" / "new.json"):
        before = snapshot(env.parent.parent)
        with pytest.raises(SystemExit):
            main(["--environment-config", str(env), "--ecosystem-config", str(eco), "--json-output", str(output)])
        assert snapshot(env.parent.parent) == before


def test_cli_thin_wrapper_works_without_site_packages_or_runtime_imports(bundle):
    output = bundle.tmp / "report.json"
    markdown = bundle.tmp / "report.md"
    result = subprocess.run([sys.executable, "-S", str(ROOT / "scripts" / "analysis" / "task_quality_report.py"), str(bundle.root), "--json-output", str(output), "--markdown-output", str(markdown)], cwd=bundle.tmp, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    assert read_json(output)["funnel"]["qualified_graders"] == 1
    assert next(iter(read_json(output))) == "required_inputs"
    assert markdown.read_text().startswith("# Missing logs and required inputs")
    forbidden = {"src.gen", "src.tools", "src.data.process_data", "litellm", "torch", "agents"}
    code = "import sys; import src.analysis.task_quality_report; assert not any(n in sys.modules for n in " + repr(forbidden) + ")"
    result = subprocess.run([sys.executable, "-S", "-c", code], cwd=ROOT, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("token", ["NaN", "Infinity", "1e999", "broken"])
def test_damaged_export_keeps_observed_counts_but_totals_and_averages_unknown(bundle, token):
    path = bundle.tmp / "partial.jsonl"
    path.write_text('{"id":"lifecycle-fixture:phase_1"}\n{"id":' + token + '}\n')
    write_json(bundle.folder / "logs" / "QueryGen" / "cost.json", {"phase_1": [{"agent": "Propose", "usage": {"total_tokens": 100, "cost": 0.5}}]})
    report = build_report([bundle.root], export_paths=[path])
    assert report["exports"]["observed_unique_cohort_phases"] == 1
    assert report["exports"]["unique_cohort_phases"]["status"] == "unknown"
    assert report["funnel"]["observed_exported_valid_phases"] == 1
    assert report["funnel"]["actual_exported_valid_phases"]["status"] == "unknown"
    assert all(value["status"] == "unknown" for value in report["cost_and_speed"]["per_exported_valid_task"].values())
    canonical(report)


@pytest.mark.parametrize("phase", [{"status": "skipped", "phase": []}, {"status": "skipped", "phase": "phase_1", "skip_code": []}])
def test_malformed_status_nested_shapes_do_not_crash(bundle, phase):
    write_json(bundle.folder / "status.json", {"phases": [phase]})
    report = build_report([bundle.root])
    assert any("unparseable status" in issue["reason"] for issue in report["input_issues"])
    canonical(report)


def test_unknown_qualification_and_skipped_judges_are_not_false(bundle):
    task_path = bundle.folder / "phase_0" / "task.json"
    task = read_json(task_path)
    task["best_task"]["grade_trustworthy"] = None
    write_json(task_path, task)
    path = bundle.folder / "phase_0" / "construction.json"
    construction = read_json(path)
    construction["construction"]["judges"]["backward"] = {"status": "skipped", "reason": "review failed"}
    write_json(path, construction)
    report = build_report([bundle.root])
    assert report["quality"]["qualified_graders"] == {"yes": 0, "no": 1, "unknown": 1}
    assert report["quality"]["judges"]["backward"]["skipped"] == 1
    assert report["quality"]["judges"]["backward"]["counts"] == {"pass": 1}


@pytest.mark.parametrize("token", ["NaN", "Infinity", "1e999", "broken"])
def test_invalid_json_or_nonfinite_sample_is_reported_not_crashed(tmp_path, token):
    path = tmp_path / "bad.json"
    path.write_text('{"outcome":' + token + '}')
    report = build_report([path])
    assert report["input_issues"]
    assert report["funnel"]["parsed_lifecycles"] == 0
    canonical(report)


def test_malformed_source_binding_and_sketch_metadata_stay_unknown(bundle):
    path = bundle.folder / "lifecycle.json"
    record = read_json(path)
    record["environment_bindings"]["Alpha"]["sha256"] = []
    write_json(path, record)
    env, eco = registries(bundle.tmp)
    write_json(env.parent.parent / "envs_new" / "sketches" / "Beta.json", {"tools": [{"name": [], "writes": True}]})
    report = build_report([bundle.root], environment_config=env, ecosystem_config=eco)
    canonical(report)
    beta = next(row for row in report["tool_coverage"] if row["environment"] == "Beta")
    assert beta["read_write_calls"] == {"read": 0, "write": 0, "unknown": 2}


def test_reference_systems_exclude_builtin_and_tool_result_names(bundle):
    path = bundle.folder / "phase_0" / "task.json"
    task = read_json(path)
    trajectory = task["best_task"]["reference"]["trajectory"]
    trajectory[0]["tools"].extend([{"name": "clock_now", "arguments": {}}, {"name": "author_edit", "arguments": {}}])
    trajectory[1]["tools"].append({"name": "gamma_unexecuted", "result": {}})
    write_json(path, task)
    report = build_report([bundle.root])
    phase = report["lifecycles"][0]["phases"][0]
    assert phase["actual_systems"]["value"] == ["Alpha"]
    assert phase["reference_calls"]["value"] == 4


def test_goal_metadata_missing_on_old_tasks_is_unknown(bundle):
    report = build_report([bundle.root])
    assert report["diversity"]["goal_kinds_planned"]["unknown"] == 3
    assert report["diversity"]["goal_kinds_committed"]["unknown"] == 2
    assert report["quality"]["goal_dependencies_used"] == {"yes": 0, "no": 0, "unknown": 2}
    for phase in report["lifecycles"][0]["phases"]:
        assert phase["goal_kind"]["status"] == "unknown"
        assert phase["goal_dependencies"]["status"] == "unknown"
        assert phase["goal_dependencies_used"]["status"] == "unknown"
    assert "Goal dependency use" in render_markdown(report)


def test_goal_dependency_coverage_counts_by_kind_and_keeps_pending_unknown(bundle):
    path = bundle.folder / "lifecycle.json"
    record = read_json(path)
    for phase in record["scenarios"][0]["phases"]:
        phase.update(goal_kind="conditional_decision", goal_dependencies={"Alpha": "Supplies the policy", "Beta": "Receives decisions"})
    write_json(path, record)
    for index, used in enumerate((["Alpha"], ["Alpha", "Beta"])):
        path = bundle.folder / f"phase_{index}" / "construction.json"
        diagnostics = read_json(path)
        diagnostics["construction"]["goal_dependency_use"] = {
            "declared": ["Alpha", "Beta"], "used": used,
            "missing": sorted({"Alpha", "Beta"} - set(used)),
        }
        write_json(path, diagnostics)
    report = build_report([bundle.root])
    phases = report["lifecycles"][0]["phases"]
    assert phases[0]["missing_goal_systems"]["value"] == ["Beta"]
    assert phases[0]["goal_dependencies_used"]["value"] is False
    assert phases[1]["missing_goal_systems"]["value"] == []
    assert phases[1]["goal_dependencies_used"]["value"] is True
    assert phases[2]["goal_dependencies_used"]["status"] == "unknown"
    assert report["diversity"]["goal_kinds_planned"]["counts"] == {"conditional_decision": 3}
    assert report["quality"]["goal_dependencies_used_by_kind"] == {"conditional_decision": {"yes": 1, "no": 1, "unknown": 0}}
    assert "missing goal systems: Beta" in render_markdown(report)


def test_goal_metadata_plan_fallback_and_unused_cumulative_system(bundle):
    path = bundle.folder / "plan.json"
    plan = read_json(path)
    plan["phases"][0].update(goal_kind="retrieve_explain", goal_dependencies={"Alpha": "Contains the requested evidence"})
    write_json(path, plan)
    path = bundle.folder / "phase_0" / "construction.json"
    diagnostics = read_json(path)
    diagnostics["construction"]["goal_dependency_use"] = {"declared": ["Alpha"], "used": ["Alpha"], "missing": []}
    write_json(path, diagnostics)
    phase = build_report([bundle.root])["lifecycles"][0]["phases"][0]
    assert phase["goal_kind"]["value"] == "retrieve_explain"
    assert phase["goal_dependencies_used"]["value"] is True


def test_saved_dependency_check_preserves_exact_system_attribution(bundle):
    path = bundle.folder / "lifecycle.json"
    record = read_json(path)
    record["scenarios"][0]["phases"][0].update(
        envs=["Alpha_Desk", "Beta"], goal_kind="create_build",
        goal_dependencies={"Alpha_Desk": "Constructs the requested package"},
    )
    write_json(path, record)
    path = bundle.folder / "phase_0" / "construction.json"
    diagnostics = read_json(path)
    diagnostics["construction"]["goal_dependency_use"] = {"declared": ["Alpha_Desk"], "used": ["Alpha_Desk"], "missing": []}
    write_json(path, diagnostics)
    phase = build_report([bundle.root])["lifecycles"][0]["phases"][0]
    assert phase["goal_dependencies_used"]["value"] is True
    assert phase["missing_goal_systems"]["value"] == []
    assert "Recorded executed-reference" in phase["goal_dependencies_used"]["reason"]


@pytest.mark.parametrize("receipt", [None, {}, {"declared": ["Beta"], "used": ["Alpha"], "missing": []}])
def test_unchecked_or_inconsistent_goal_usage_stays_unknown(bundle, receipt):
    path = bundle.folder / "lifecycle.json"
    record = read_json(path)
    record["scenarios"][0]["phases"][0].update(
        goal_kind="retrieve_explain", goal_dependencies={"Alpha": "Evidence"},
    )
    write_json(path, record)
    path = bundle.folder / "phase_0" / "task.json"
    task = read_json(path)
    task["best_task"]["reference"].update(
        termination_reason="plan_error", trajectory=[{"role": "assistant", "tools": [{"name": "alpha_list_records"}]}],
    )
    write_json(path, task)
    if receipt is not None:
        path = bundle.folder / "phase_0" / "construction.json"
        diagnostics = read_json(path)
        diagnostics["construction"]["goal_dependency_use"] = receipt
        write_json(path, diagnostics)
    phase = build_report([bundle.root])["lifecycles"][0]["phases"][0]
    assert phase["goal_dependencies_used"]["status"] == "unknown"
    assert phase["missing_goal_systems"]["status"] == "unknown"


@pytest.mark.parametrize("dependencies", [{}, {"Alpha": ""}, {"Other": "Outside scope"}, ["Alpha"]])
def test_malformed_goal_dependencies_remain_unknown(bundle, dependencies):
    path = bundle.folder / "lifecycle.json"
    record = read_json(path)
    record["scenarios"][0]["phases"][0]["goal_dependencies"] = dependencies
    write_json(path, record)
    phase = build_report([bundle.root])["lifecycles"][0]["phases"][0]
    assert phase["goal_dependencies_used"]["status"] == "unknown"
