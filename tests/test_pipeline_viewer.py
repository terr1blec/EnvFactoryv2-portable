"""The walkthrough must distinguish saved outputs from inferred agent activity."""
import json
import gzip
from pathlib import Path

import pytest
from flask import Flask

from src.app import pipeline_viewer as viewer


def save(folder, path, value):
    target = folder / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(value), encoding="utf-8")


def text(folder, path, value):
    target = folder / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(value, encoding="utf-8")


@pytest.fixture
def task(tmp_path):
    folder = tmp_path / "task-example"
    save(folder, "plan.json", {"persona": "Ops manager", "scenario": "Prepare a handoff", "phases": [
        {"at": "2026-10-15T09:00:00Z", "event": "A request arrives", "envs": ["Ledger"]},
        {"at": "2026-10-16T09:00:00Z", "event": "Approval arrives", "envs": ["Ledger"]},
        {"at": "2026-10-17T09:00:00Z", "event": "A later phase", "envs": ["Ledger"]},
    ]})
    save(folder, "lifecycle.json", {"id": "example", "status": "finalized", "outcome": "succeeded", "envs": ["Ledger"], "scenarios": [{
        "phases": [{"id": "phase_1", "status": "done"}, {"id": "phase_2", "status": "done"},
                   {"id": "phase_3", "status": "skipped", "skip_reason": "ladder_blocked:missing_data"}],
        "seed_receipt": {"status": "seeded", "envs": ["Ledger"], "state_sha256": "abc"},
        "state": {"Ledger": {"current_time": "2026-10-15T09:00:00Z", "requests": {"r1": {"title": "Handoff", "approved": False}}}},
        "turns": ["phase_0", "phase_1"],
    }]})
    return folder


def committed(folder, pid="phase_0", *, best=None, construction=None, advance=None):
    save(folder, f"{pid}/task.json", {"task_id": "example", "best_task": best or {}, "advance": advance})
    if construction is not None:
        save(folder, f"{pid}/construction.json", {"construction": construction, "candidates": []})


def test_frozen_implementation_is_available_but_does_not_prove_envgen_ran(task, tmp_path, monkeypatch):
    text(task, "envs/Ledger.py", "class Ledger:\n    def list_requests(self): pass\nclass LaterModel:\n    def helper(self): pass\n")
    # Shared artifacts can belong to a later implementation and must never be
    # mistaken for this lifecycle's Research, Sketch or Judge output.
    monkeypatch.setattr(viewer, "_BASE_DIR", tmp_path / "unrelated-library")
    save(viewer._BASE_DIR, "envs/judges/Ledger.json", {"registered": True})
    text(viewer._BASE_DIR, "envs/research/Ledger.md", "unrelated private report")
    stage = viewer.build_task_payload(task)["stages"]["envgen"]
    assert stage["status"] == "snapshot"
    assert stage["run_observed"] is False
    assert all(stage["nodes"][key]["ran"] is False for key in ("research", "sketch", "judge"))
    snapshot = stage["nodes"]["code"]
    assert snapshot["ran"] is True and snapshot["run_observed"] is False
    assert snapshot["outputs"]["environments"][0]["tools"] == ["Ledger.list_requests"]
    assert "unrelated private report" not in json.dumps(stage)


def test_absent_grader_and_empty_diagnostics_do_not_enable_nodes(task):
    committed(task, construction={"cases": [], "audit_cases": [], "audit_rejections": [], "grade_reports": {}, "qualification": {}})
    data = viewer.build_task_payload(task)
    assert data["stages"]["querygen"]["ran"] is False
    assert data["stages"]["gradegen"]["ran"] is False
    assert all(not node["per_phase"][0]["ran"] for node in data["stages"]["gradegen"]["nodes"].values())
    assert not data["stages"]["querygen"]["nodes"]["design"]["per_phase"][0]["ran"]


def test_saved_false_verdicts_are_clickable_and_output_contains_no_judge_reasoning(task, monkeypatch):
    committed(task, best={"spec": {"goal": "Approve r1", "rationale": "PRIVATE_REASONING", "checks": [{"id": "approval", "intent": "Approved"}]}},
              construction={"review": {"accepted": False, "reason": "PRIVATE_REASONING"},
                            "judges": {"backward": {"decision": False, "evidence": "PRIVATE_REASONING", "check_results": {"approval": False}},
                                       "forward": {"decision": False, "difficulty_reason": "PRIVATE_REASONING"}}})
    request = "Approve r1. " + "Additional user context. " * 60
    text(task, "phase_0/task.md", request)
    # A transcript may exist, but the API only opens structured output paths.
    text(task, "logs/QueryGen/do-not-open.json", "PRIVATE_REASONING")
    original = Path.read_text
    def guarded(path, *args, **kwargs):
        assert "logs/QueryGen" not in str(path)
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, "read_text", guarded)
    data = viewer.build_task_payload(task)
    nodes = data["stages"]["querygen"]["nodes"]
    assert all(nodes[key]["per_phase"][0]["ran"] for key in ("review", "backward", "forward"))
    assert nodes["propose"]["per_phase"][0]["request_text"] == request
    assert "PRIVATE_REASONING" not in json.dumps(data)


def test_phase_mapping_and_boundary_order_preserve_skipped_phases(task):
    committed(task, "phase_0", best={"spec": {"goal": "First"}}, advance={
        "target_phase_id": "phase_2", "effective_at": "2026-10-16T09:00:00Z", "envs": ["Clock"], "calls": [], "summary": ""})
    committed(task, "phase_1", best={"spec": {"goal": "Second"}})
    data = viewer.build_task_payload(task)
    assert [(p["folder"], p["lifecycle_id"], p["status"]) for p in data["phase_summaries"]] == [
        ("phase_0", "phase_1", "done"), ("phase_1", "phase_2", "done"), ("phase_2", "phase_3", "skipped")]
    assert data["phase_summaries"][2]["committed"] is False
    flow = [step["id"] for step in data["workflow"]]
    assert flow.index("phase_0:gradegen") < flow.index("phase_0:advance") < flow.index("phase_1:querygen")
    boundary = data["stages"]["scengen"]["nodes"]["advance"]["outputs"]["records"][0]
    assert boundary["target_phase_id"] == "phase_2"
    assert boundary["transition_saved"] is True and boundary["ran"] is False
    assert data["stages"]["scengen"]["nodes"]["advance"]["ran"] is False


def test_phase_folder_sort_is_numeric(task):
    for name in ("phase_10", "phase_2", "phase_1"):
        committed(task, name)
    assert viewer.build_task_payload(task)["phases"] == ["phase_1", "phase_2", "phase_10"]


def test_grade_outputs_show_case_verdicts_and_draft_provenance(task):
    committed(task, best={"grade_status": "failed", "grade_trustworthy": False}, construction={
        "cases": [{"id": "near_miss", "provenance": "near_miss", "judge_decision": False, "target_check_ids": ["approval"], "check_results": {"approval": False}}],
        "grade_reports": {"near_miss": {"reward": 1, "success": True}},
        "grade_feedback": {"accepted": False}, "audit_cases": [], "audit_rejections": [],
        "qualification": {"status": "unqualified"},
    })
    text(task, "phase_0/reward_draft.py", "def grade(): return 1\n")
    nodes = viewer.build_task_payload(task)["stages"]["gradegen"]["nodes"]
    assert nodes["grade"]["per_phase"][0]["reward_file"] == "reward_draft.py"
    assert nodes["contrast"]["per_phase"][0]["cases"][0]["judge_decision"] is False
    assert nodes["contrast"]["per_phase"][0]["cases"][0]["grade"]["success"] is True
    assert nodes["validate"]["per_phase"][0]["ran"] is True
    assert nodes["audit"]["per_phase"][0]["ran"] is False
    assert nodes["qualification"]["per_phase"][0]["qualification"]["status"] == "unqualified"


def test_contrast_handoff_does_not_assert_gradegen_ran(task):
    committed(task, construction={"cases": [{"id": "near_miss", "provenance": "near_miss", "judge_decision": False}]})
    stage = viewer.build_task_payload(task)["stages"]["gradegen"]
    assert stage["nodes"]["contrast"]["ran"] is True
    assert stage["ran"] is False
    assert stage["status"] == "not_observed"


def test_payload_reads_each_artifact_once_and_next_build_sees_fresh_outputs(task, monkeypatch):
    committed(task, best={"spec": {"goal": "Original goal"}}, construction={"review": {"accepted": True}})
    reads = {}
    original = Path.read_text
    def counted(path, *args, **kwargs):
        reads[path] = reads.get(path, 0) + 1
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, "read_text", counted)
    first = viewer.build_task_payload(task)
    assert first["query_phases"][0]["spec"]["goal"] == "Original goal"
    for name in ("lifecycle.json", "phase_0/task.json", "phase_0/construction.json"):
        assert reads[task / name] == 1
    assert viewer._ARTIFACT_CACHE.get() is None
    committed(task, best={"spec": {"goal": "New goal"}}, construction={"review": {"accepted": False}})
    second = viewer.build_task_payload(task)
    assert second["query_phases"][0]["spec"]["goal"] == "New goal"
    assert second["query_phases"][0]["review"]["accepted"] is False
    for name in ("lifecycle.json", "phase_0/task.json", "phase_0/construction.json"):
        assert reads[task / name] == 2
    assert viewer._ARTIFACT_CACHE.get() is None


@pytest.mark.parametrize("outcome, published", [("disabled", False), ("unchanged", False), ("proposed", False), ("would_publish", False), ("rejected", False), ("published", True)])
def test_evolution_receipt_does_not_infer_critique_revision_or_publication(task, outcome, published):
    save(task, "logs/EnvEvo/result.json", {"outcome": outcome, "changed_environments": ["Ledger"] if published else [], "reason": "PRIVATE_REASONING"})
    stage = viewer.build_task_payload(task)["stages"]["envevo"]
    assert stage["nodes"]["critique"]["ran"] is False
    assert stage["nodes"]["revise"]["ran"] is False
    assert stage["nodes"]["publish"]["ran"] is published
    assert stage["ran"] is (outcome != "disabled")
    assert "PRIVATE_REASONING" not in json.dumps(stage)


def test_evolution_decision_and_failed_validation_are_saved_outputs(task):
    save(task, "logs/EnvEvo/decision.json", {"decision": {"action": "repair", "environment": "Ledger", "reason": "PRIVATE_REASONING"}})
    save(task, "logs/EnvEvo/validation.json", {"passed": False, "reason": "PRIVATE_REASONING"})
    data = viewer.build_task_payload(task)["stages"]["envevo"]["nodes"]
    assert data["critique"]["ran"] and data["revise"]["ran"]
    assert data["critique"]["outputs"]["environment"] == "Ledger"
    assert data["revise"]["outputs"]["validation_passed"] is False
    assert data["publish"]["ran"] is False
    assert "PRIVATE_REASONING" not in json.dumps(data)


def test_saved_assessments_follow_gradegen_and_omit_trial_reasoning(task):
    run = {"status": "complete", "band": "very_hard", "planned": 4, "resolved": 4, "successes": 0,
           "trials": [{"outcome": "confirmed_failure", "calls": 8, "evidence": "PRIVATE_REASONING"}]}
    committed(task, best={"candidate_index": 2, "spec": {"goal": "Approve r1"}}, construction={"assessments": [run]})
    data = viewer.build_task_payload(task)
    node = data["stages"]["querygen"]["nodes"]["evolution"]
    assert node["ran"] is True
    assert node["per_phase"][0]["assessment_runs"][0]["band"] == "very_hard"
    flow = [step["id"] for step in data["workflow"]]
    assert flow.index("phase_0:gradegen") < flow.index("phase_0:assessment")
    assert "PRIVATE_REASONING" not in json.dumps(data)


def test_seed_exposes_real_bounded_opening_values(task):
    node = viewer.build_task_payload(task)["stages"]["scengen"]["nodes"]["seed"]
    assert node["outputs"]["world"][0]["collections"][0]["sample"]["r1"]["approved"] is False
    assert node["outputs"]["state_preview"]["Ledger"]["requests"]["r1"]["title"] == "Handoff"


def test_interrupted_turn_preserves_latest_candidate_outputs_without_committing(task):
    lifecycle = json.loads((task / "lifecycle.json").read_text())
    lifecycle["outcome"] = "incomplete"
    lifecycle["scenarios"][0]["phases"][0]["status"] = "pending"
    lifecycle["current_turn"] = {"best_task": None, "tasks": [
        {"candidate_index": 0, "covered": ["phase_1"], "spec": {"goal": "First failed design"}},
        {"candidate_index": 1, "covered": ["phase_1"], "spec": {"goal": "Latest saved design", "rationale": "PRIVATE_REASONING"},
         "query": "Approve the request", "grade_fcn": "def grade(): return 0\n", "construction": {
             "judges": {"backward": {"decision": False, "evidence": "PRIVATE_REASONING"}}}},
    ]}
    save(task, "lifecycle.json", lifecycle)
    data = viewer.build_task_payload(task)
    assert data["phases"] == ["phase_0"]
    assert data["phase_summaries"][0]["attempt_saved"] is True
    assert data["phase_summaries"][0]["committed"] is False
    row = data["stages"]["querygen"]["nodes"]["design"]["per_phase"][0]
    assert row["goal"] == "Latest saved design"
    assert row["ran"] and row["current_attempt"] and not row["committed"]
    assert row["artifacts"] == ["lifecycle.json"]
    assert data["query_phases"][0]["selected_candidate_index"] is None
    assert not any(c["selected"] for c in data["query_phases"][0]["candidates"])
    grade = data["stages"]["gradegen"]["nodes"]["grade"]["per_phase"][0]
    assert grade["ran"] and grade["reward_file"] is None and grade["reward_lines"] == 1
    assert grade["reward_source"] == "lifecycle.json#current_turn"
    assert "PRIVATE_REASONING" not in json.dumps(data)


def test_overview_filters_folders_and_prefers_saved_generation_status(task):
    save(task, "status.json", {"stage": "query", "outcome": "failed", "reason_code": "querygen_failed"})
    save(task, "run.json", {"outcome": "completed", "generation_outcome": "completed"})
    app = Flask(__name__)
    app.register_blueprint(viewer.pipeline_bp)
    client = app.test_client()
    response = client.get("/api/overview", query_string={"root": str(task.parent), "q": "TASK-EX"})
    assert response.status_code == 200
    assert response.json["tasks"][0]["outcome"] == "failed"
    assert response.json["tasks"][0]["stage"] == "query"
    assert client.get("/api/overview", query_string={"root": str(task.parent), "q": "absent"}).json["tasks"] == []
    # A selected folder can itself be the root.
    assert client.get("/api/task/task-example", query_string={"root": str(task)}).status_code == 200
    assert client.get("/api/task/..", query_string={"root": str(task.parent)}).status_code == 400


def test_corrupt_optional_json_and_symlink_escape_do_not_break_api(task, tmp_path):
    text(task, "run.json", "{incomplete")
    text(task, "status.json", "[]")
    outside = tmp_path.parent / (tmp_path.name + "-outside")
    save(outside, "plan.json", {"persona": "Outside root"})
    (task.parent / "escape").symlink_to(outside, target_is_directory=True)
    app = Flask(__name__)
    app.register_blueprint(viewer.pipeline_bp)
    client = app.test_client()
    assert client.get("/api/task/task-example", query_string={"root": str(task.parent)}).status_code == 200
    assert client.get("/api/task/escape", query_string={"root": str(task.parent)}).status_code == 404


def app_client():
    app = Flask(__name__)
    app.register_blueprint(viewer.pipeline_bp)
    return app, app.test_client()


def test_catalog_caches_small_metadata_and_refreshes_rewritten_status(task, monkeypatch):
    save(task, "status.json", {"stage": "query", "outcome": "failed"})
    viewer._CATALOG_CACHE.clear()
    reads = []
    original = Path.read_text
    def counted(path, *args, **kwargs):
        reads.append(path)
        assert path.name != "lifecycle.json", "plan/status suffice for the folder catalog"
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, "read_text", counted)
    assert viewer.list_tasks(task.parent)[0]["outcome"] == "failed"
    first_reads = len(reads)
    assert first_reads == 2
    assert viewer.list_tasks(task.parent)[0]["outcome"] == "failed"
    assert len(reads) == first_reads
    # Equal-size status updates must invalidate the cache without a TTL wait.
    save(task, "status.json", {"stage": "query", "outcome": "passed"})
    assert viewer.list_tasks(task.parent)[0]["outcome"] == "passed"
    assert len(reads) == first_reads + 2
    viewer.list_tasks(task.parent, refresh=True)
    assert len(reads) == first_reads + 4


def test_summary_omits_output_bodies_and_skips_env_ast_and_request_reads(task, monkeypatch):
    committed(task, best={"spec": {"goal": "SECRET_OUTPUT", "checks": [{"id": "c"}]}},
              construction={"tool_calls": [{"tool": "Ledger.get", "arguments": {"id": "r1"}}]})
    text(task, "phase_0/task.md", "REQUEST_OUTPUT")
    text(task, "envs/Ledger.py", "class Ledger:\n    def get(self): pass\n")
    original = Path.read_text
    def guarded(path, *args, **kwargs):
        assert path.suffix != ".py" and path.name != "task.md"
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, "read_text", guarded)
    data = viewer.build_task_payload(task, summary=True)
    assert data["view"] == "summary"
    assert "SECRET_OUTPUT" not in json.dumps(data) and "REQUEST_OUTPUT" not in json.dumps(data)
    nodes = data["stages"]["querygen"]["nodes"]
    assert nodes["design"]["per_phase"][0]["check_count"] == 1
    assert nodes["propose"]["per_phase"][0]["tool_call_count"] == 1
    assert all("outputs" not in node for stage in data["stages"].values() for node in stage["nodes"].values())
    assert data["stages"]["envgen"]["nodes"]["code"]["ran"]
    assert data["query_phases"][0]["validity_status"] is None


def test_empty_saved_request_remains_unavailable_in_summary_and_detail(task):
    committed(task)
    text(task, "phase_0/task.md", "")
    for summary in (False, True):
        node = viewer.build_task_payload(task, summary=summary)["stages"]["querygen"]["nodes"]["propose"]
        assert node["ran"] is False


def test_summary_preserves_false_verdicts_and_grade_status_without_heavy_outputs(task):
    committed(task, best={"grade_status": "failed", "grade_trustworthy": False}, construction={
        "review": {"accepted": False, "reason": "PRIVATE_REASONING"},
        "judges": {"backward": {"decision": False, "check_results": {"long": "HEAVY_RESULTS"}}, "forward": {"decision": True}},
        "solver_probe": {"solved": False, "evidence": "PRIVATE_REASONING"},
        "qualification": {"status": "unqualified", "grade_fcn_sha256": "HEAVY_RESULTS"},
        "grade_reports": {"near_miss": {"reward": 1}},
        "audit_cases": [{"id": "audit", "trajectory": [{"name": "Ledger.get", "result": "HEAVY_RESULTS"}]}],
    })
    full = viewer.build_task_payload(task)
    summary = viewer.build_task_payload(task, summary=True)
    def row(data, stage, node):
        return data["stages"][stage]["nodes"][node]["per_phase"][0]
    assert row(summary, "querygen", "review")["review"]["accepted"] is row(full, "querygen", "review")["review"]["accepted"] is False
    for node, verdict in (("backward", False), ("forward", True)):
        assert row(summary, "querygen", node)["judges"][node]["decision"] is row(full, "querygen", node)["judges"][node]["decision"] is verdict
    assert row(summary, "querygen", "probe")["solver_probe"]["solved"] is False
    assert row(summary, "gradegen", "grade")["grade_status"] == row(full, "gradegen", "grade")["grade_status"] == "failed"
    assert row(summary, "gradegen", "qualification")["qualification"] == {"status": "unqualified"}
    assert row(summary, "gradegen", "validate")["validation"]["report_count"] == 1
    assert row(summary, "gradegen", "audit")["audit_case_count"] == 1
    assert "HEAVY_RESULTS" not in json.dumps(summary) and "PRIVATE_REASONING" not in json.dumps(summary)


def test_lazy_node_reads_only_selected_phase_and_returns_full_public_calls(task, monkeypatch):
    long_result = "A" * 25000
    committed(task, "phase_0", best={"reference": {"tool_calls": 3, "trajectory": [
        {"role": "user", "content": "PRIVATE_REASONING"},
        {"role": "assistant", "content": "PRIVATE_REASONING", "reasoning_content": "PRIVATE_REASONING",
         "tools": [{"name": "Ledger.get", "arguments": {"id": "r1"}}, {"name": "Ledger.get", "arguments": {"id": "r2"}}]},
        {"role": "tool", "content": "PRIVATE_REASONING", "tools": [{"name": "Ledger.get", "result": long_result}]},
        {"role": "assistant", "tools": [{"name": "Ledger.empty", "arguments": {}}]},
        {"role": "tool", "tools": [{"name": "Ledger.empty", "result": None}]},
        {"role": "assistant", "content": "public final reply"},
    ]}}, construction={"reference_reply": "public final reply"})
    committed(task, "phase_1", best={"spec": {"goal": "unrelated"}})
    text(task, "envs/Ledger.py", "class Ledger: pass")
    _, client = app_client()
    original = Path.read_text
    def guarded(path, *args, **kwargs):
        assert "phase_1" not in str(path) and path.suffix != ".py"
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, "read_text", guarded)
    response = client.get("/api/task/task-example/node/querygen/execute", query_string={"root": str(task.parent), "phase": "phase_0"})
    assert response.status_code == 200
    row = response.json["detail"]["per_phase"][0]
    assert len(row["reference_trajectory"]) == 3
    assert row["reference_trajectory"][0]["result"] == long_result
    assert row["reference_trajectory"][1]["has_result"] is False and "result" not in row["reference_trajectory"][1]
    assert row["reference_trajectory"][2]["has_result"] is True and row["reference_trajectory"][2]["result"] is None
    assert row["reference"]["reply"] == "public final reply"
    assert "PRIVATE_REASONING" not in response.get_data(as_text=True)


def test_lazy_call_arguments_and_state_diff_are_complete_while_legacy_previews_stay_bounded(task):
    long_argument = "Saved request body. " * 1000
    long_diff = "Saved world change.\n" * 1000
    calls = [{"id": str(index), "tool": "Ledger.update", "arguments": {"text": long_argument}} for index in range(55)]
    committed(task, best={"reference": {"tool_calls": 55, "state_diff": long_diff}}, construction={"tool_calls": calls})
    legacy = viewer.build_task_payload(task)["stages"]["querygen"]["nodes"]
    assert len(legacy["propose"]["per_phase"][0]["tool_calls"]) == 50
    assert legacy["propose"]["per_phase"][0]["tool_calls_omitted"] == 5
    assert legacy["propose"]["per_phase"][0]["tool_calls"][0]["arguments"]["text"] != long_argument
    assert legacy["execute"]["per_phase"][0]["reference"]["state_diff"] != long_diff
    _, client = app_client()
    args = {"root": str(task.parent), "phase": "phase_0"}
    propose = client.get("/api/task/task-example/node/querygen/propose", query_string=args).json["detail"]["per_phase"][0]
    execute = client.get("/api/task/task-example/node/querygen/execute", query_string=args).json["detail"]["per_phase"][0]
    assert len(propose["tool_calls"]) == 55 and propose["tool_calls_omitted"] == 0
    assert propose["tool_calls"][0]["arguments"]["text"] == long_argument
    assert execute["reference"]["state_diff"] == long_diff


def test_summary_cache_revision_and_lazy_detail_remain_fresh(task, monkeypatch):
    committed(task, best={"spec": {"goal": "First goal"}})
    viewer._PAYLOAD_CACHE.clear()
    _, client = app_client()
    args = {"root": str(task.parent), "view": "summary"}
    first = client.get("/api/task/task-example", query_string=args).json
    original = Path.read_text
    reads = []
    def counted(path, *pos, **kwargs):
        reads.append(path)
        return original(path, *pos, **kwargs)
    monkeypatch.setattr(Path, "read_text", counted)
    second = client.get("/api/task/task-example", query_string=args).json
    assert second["revision"] == first["revision"] and reads == []
    assert second["root"] == str(task.parent)
    detail_args = {"root": str(task.parent), "phase": "phase_0", "revision": first["revision"]}
    endpoint = "/api/task/task-example/node/querygen/design"
    assert client.get(endpoint, query_string=detail_args).json["detail"]["per_phase"][0]["goal"] == "First goal"
    reads.clear()
    assert client.get(endpoint, query_string=detail_args).status_code == 200 and reads == []
    committed(task, best={"spec": {"goal": "Later goal"}})
    assert client.get(endpoint, query_string=detail_args).status_code == 409
    latest = client.get("/api/task/task-example", query_string=args).json
    assert latest["revision"] != first["revision"]
    detail_args["revision"] = latest["revision"]
    assert client.get(endpoint, query_string=detail_args).json["detail"]["per_phase"][0]["goal"] == "Later goal"
    assert client.get("/api/task/task-example/node/querygen/probe", query_string=detail_args).status_code == 404
    assert client.get(endpoint, query_string={"root": str(task.parent), "phase": "../phase_0"}).status_code == 400
    assert client.get(endpoint, query_string={"root": str(task.parent)}).status_code == 400


def test_cache_has_entry_and_byte_bounds():
    cache = viewer._BoundedCache(2, 40)
    cache.put("a", 1, "one")
    cache.put("b", 1, "two")
    assert cache.get("a", 1) == "one"
    cache.put("c", 1, "three")
    assert cache.get("b", 1) is None and len(cache.entries) == 2
    assert cache.get("a", 2) is None
    cache.put("large", 1, "x" * 100)
    assert cache.get("large", 1) is None and cache.bytes <= 40


def test_gzip_revalidates_and_unified_hook_does_not_double_compress(task, monkeypatch):
    from src.app import viewer as unified
    committed(task, best={"spec": {"goal": "Large public output. " * 2000}})
    app, client = app_client()
    monkeypatch.setattr(unified, "_GZIP_MIN_BYTES", 0)
    app.after_request(unified._gzip_response)
    args = {"root": str(task.parent)}
    response = client.get("/api/task/task-example", query_string=args, headers={"Accept-Encoding": "gzip"})
    assert response.headers["Content-Encoding"] == "gzip"
    assert json.loads(gzip.decompress(response.data))["id"] == "task-example"
    assert "Accept-Encoding" in response.headers["Vary"]
    assert "private" in response.headers["Cache-Control"]
    same = client.get("/api/task/task-example", query_string=args, headers={
        "Accept-Encoding": "gzip", "If-None-Match": response.headers["ETag"]})
    assert same.status_code == 304 and same.data == b""
    plain = client.get("/api/task/task-example", query_string=args)
    assert "Content-Encoding" not in plain.headers and plain.headers["ETag"] != response.headers["ETag"]


def test_blueprint_static_compression_works_without_unified_app(task, tmp_path, monkeypatch):
    (tmp_path / "test.js").write_text("const publicValue = 'readable';\n" * 200)
    monkeypatch.setattr(viewer.pipeline_bp, "static_folder", str(tmp_path))
    _, client = app_client()
    response = client.get("/assets/test.js", headers={"Accept-Encoding": "gzip"})
    assert response.status_code == 200 and response.headers["Content-Encoding"] == "gzip"
    assert gzip.decompress(response.data).startswith(b"const publicValue")
    assert "Accept-Encoding" in response.headers["Vary"]
    cached = client.get("/assets/test.js", headers={"Accept-Encoding": "gzip", "If-None-Match": response.headers["ETag"]})
    assert cached.status_code == 304


def test_component_filter_uses_saved_envevo_outputs_and_excludes_disabled(task, monkeypatch):
    root = task.parent
    save(root / "with-evolution", "plan.json", {"scenario": "A real evolution"})
    save(root / "with-evolution", "logs/EnvEvo/decision.json", {"action": "repair", "environment": "Ledger"})
    save(root / "disabled-evolution", "plan.json", {"scenario": "Disabled"})
    save(root / "disabled-evolution", "run.json", {"evolution": {"outcome": "disabled"}})
    (task / "logs/EnvEvo").mkdir(parents=True)
    text(task, "logs/EnvEvo/transcript.json", "must not be read")
    original = Path.read_text
    def guarded(path, *args, **kwargs):
        assert path.name != "transcript.json"
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, "read_text", guarded)
    _, client = app_client()
    args = {"root": str(root), "component": "EnvEvo"}
    response = client.get("/api/overview", query_string=args)
    assert response.status_code == 200
    assert [r["id"] for r in response.json["tasks"]] == ["with-evolution"]
    assert response.json["component_filter"] == "envevo"
    assert response.json["total_tasks"] == 3
    assert client.get("/api/overview", query_string={**args, "q": "absent"}).json["tasks"] == []
    assert client.get("/api/overview", query_string={**args, "component": "unknown"}).status_code == 400


def test_component_presence_cache_refreshes_when_evolution_outputs_appear(task, monkeypatch):
    viewer._COMPONENT_CACHE.clear()
    calls = []
    original = viewer._extract_envevo
    def counted(folder):
        calls.append(folder)
        return original(folder)
    monkeypatch.setattr(viewer, "_extract_envevo", counted)
    assert not viewer._has_component(task, "envevo")
    assert not viewer._has_component(task, "envevo")
    assert len(calls) == 1
    save(task, "logs/EnvEvo/result.json", {"outcome": "unchanged"})
    assert viewer._has_component(task, "envevo")
    assert len(calls) == 2
    save(task, "logs/EnvEvo/result.json", {"outcome": "disabled"})
    assert not viewer._has_component(task, "envevo")
    assert len(calls) == 3
    assert not viewer._has_component(task, "envevo", refresh=True)
    assert len(calls) == 4


def test_component_filters_match_stage_availability_and_keep_contrast_separate(task):
    committed(task, best={}, construction={})
    assert viewer.list_tasks(task.parent, component="scengen")
    assert not viewer.list_tasks(task.parent, component="envgen")
    assert not viewer.list_tasks(task.parent, component="querygen")
    assert not viewer.list_tasks(task.parent, component="gradegen")
    text(task, "envs/Ledger.py", "class Ledger: pass\n")
    committed(task, best={"spec": {"goal": "Approve"}}, construction={
        "cases": [{"id": "near_miss", "provenance": "near_miss"}]})
    assert viewer.list_tasks(task.parent, component="envgen")
    assert viewer.list_tasks(task.parent, component="querygen")
    assert not viewer.list_tasks(task.parent, component="gradegen")
    text(task, "phase_0/reward_draft.py", "def grade(): return 0\n")
    assert viewer.list_tasks(task.parent, component="gradegen")
    full = viewer.build_task_payload(task)
    for component in viewer._COMPONENTS:
        assert bool(viewer.list_tasks(task.parent, component=component)) == full["stages"][component]["ran"]


def test_component_filter_includes_saved_uncommitted_candidates(task):
    lifecycle = json.loads((task / "lifecycle.json").read_text())
    lifecycle["current_turn"] = {"tasks": [{"covered": ["phase_3"], "spec": {"goal": "Saved attempt"},
                                              "grade_fcn": "def grade(): return 0\n"}]}
    save(task, "lifecycle.json", lifecycle)
    assert viewer.list_tasks(task.parent, component="querygen")
    assert viewer.list_tasks(task.parent, component="gradegen")


def test_component_presence_uses_committed_outputs_without_loading_trajectories(task, monkeypatch):
    committed(task, construction={})
    text(task, "phase_0/task.md", "Approve the request")
    text(task, "phase_0/reward.py", "def grade(): return 0\n")
    def unexpected(*args, **kwargs):
        raise AssertionError("Saved requests/rewards already prove output presence")
    monkeypatch.setattr(viewer, "_extract_querygen_phase", unexpected)
    monkeypatch.setattr(viewer, "_extract_gradegen_phase", unexpected)
    assert viewer._has_component(task, "querygen", refresh=True)
    assert viewer._has_component(task, "gradegen", refresh=True)
