"""Consumer edges for frozen task-only grading; no providers or environment execution."""
import hashlib
import json
from pathlib import Path
import shutil

import pytest

from src.grade.scanner import build_judge_packet, scan_task_phases


ENV_SOURCE = '''from typing import Literal
from nonexistent_environment_package import tool as public_tool
raise RuntimeError("frozen environment source must never execute")
Mode = Literal["open", "closed"]
class Base:
    @public_tool
    def desk_list(self, mode: Mode = "open") -> list[dict]:
        """List all matching records.\n\nUse the stored version, not a guessed version."""
        return []
class Desk(Base):
    def internal(self):
        return "private"
    @public_tool
    def update(self, record_id: str, value: str) -> str:
        """Change the named record only."""
        return "ok"
class Decoy:
    @public_tool
    def fake(self):
        """Not registered."""
        return "bad"
TOOL_CLASS = Desk
'''

GOOD_REWARD = '''CONSTRAINTS = []
SUBGOALS = [{"id": "changed", "description": "Update target"}]
def evaluate(trajectory, initial_state, final_state):
    passed = final_state["Desk"]["records"]["target"]["value"] == "done"
    return {"constraints": [], "subgoals": [{"id": "changed", "passed": passed, "evidence": {}}]}
'''


def _put(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf-8")


def _bundle(root: Path, *, full=True, phases=2) -> Path:
    names = [f"phase_{index}" for index in range(phases)]
    _put(root / "envs" / "Desk.py", ENV_SOURCE)
    _put(root / "lifecycle.json", {
        "id": "lifecycle-one", "envs": ["Desk"],
        "environment_bindings": {"Desk": {"path": "envs/Desk.py", "source_path": "/old/shared/Desk.py",
                                              "sha256": hashlib.sha256(ENV_SOURCE.encode()).hexdigest()}},
        "scenarios": [{"start_time": "2026-01-01T09:00:00Z", "turns": names,
                       "phases": [{"id": f"phase_{index + 1}", "envs": ["Desk"]}
                                  for index in range(phases)]}],
    })
    for index, name in enumerate(names):
        initial = {"Desk": {"records": {"target": {"value": "open"},
                                        **{f"other-{i}": {"value": str(i)} for i in range(20)}}}}
        final = json.loads(json.dumps(initial))
        final["Desk"]["records"]["target"]["value"] = "done"
        trace = [{"call_id": 0, "name": "desk_update", "arguments": {"record_id": "target", "value": "done"},
                  "result": {"records": list(range(30))}}]
        _put(root / name / "task.md", f"Phase {index}: update target to done.")
        _put(root / name / "reward.py", GOOD_REWARD)
        _put(root / name / "state.json", {"init_state": initial, "final_state": initial, "next_state": {}})
        _put(root / name / "task.json", {
            "task_id": "lifecycle-one", "phase": name,
            "previous_phase": names[index - 1] if index else None, "start_time": "2026-01-01T09:00:00Z",
            "best_task": {"covered": [f"phase_{index + 1}"], "spec": {"goal": "Update target"},
                          "grade_spec": {"constraints": [], "subgoals": [{"id": "changed"}]},
                          "reference": {"trajectory": trace, "final_state": final}},
        })
        if full:
            _put(root / name / "construction.json", {"construction": {"evidence": {"basis": "request"}},
                                                       "candidates": [{"diagnostics": "not judge evidence"}]})
    return root


def test_later_phase_includes_required_ancestors_and_ignores_uncommitted(tmp_path):
    root = _bundle(tmp_path / "task")
    _put(root / "phase_9" / "task.json", {})
    phases = scan_task_phases([root / "phase_1" / "task.json"])
    assert [(item.phase, item.prior_phases, item.selected) for item in phases] == [
        ("phase_0", (), False), ("phase_1", ("phase_0",), True)]
    packet = build_judge_packet(phases[-1])
    assert packet["prior_history"][0]["request"] == "Phase 0: update target to done."
    assert packet["precheck"]["passed"] is True
    assert packet["precheck"]["reference_reward"] == 1
    assert packet["precheck"]["noop_reward"] == 0
    assert packet["state_changes"] == ['~ Desk.records.target.value: "open" -> "done"']
    assert [item.phase for item in scan_task_phases([root])] == ["phase_0", "phase_1"]


def test_roots_cohort_symlinks_and_copies_prefer_full_deterministically(tmp_path):
    batch = tmp_path / "batch"
    full = _bundle(batch / "full")
    minimal = tmp_path / "minimal"
    shutil.copytree(full, minimal)
    for path in minimal.glob("phase_*/construction.json"):
        path.unlink()
    cohort = tmp_path / "cohort"
    cohort.mkdir()
    (cohort / "source").symlink_to(full, target_is_directory=True)
    _put(batch / "_metadata" / "lifecycle.json", {"bad": "ignored"})
    paths = [minimal / "phase_1", batch, cohort, full, minimal]
    forward = scan_task_phases(paths)
    backward = scan_task_phases(list(reversed(paths)))
    assert forward == backward
    assert all(item.folder.parent == full.resolve() and item.selected for item in forward)
    assert scan_task_phases([tmp_path])[0].folder.parent == full.resolve()


def test_conflicting_core_copy_is_not_silently_deduplicated(tmp_path):
    full = _bundle(tmp_path / "full")
    other = tmp_path / "other"
    shutil.copytree(full, other)
    _put(other / "phase_0" / "task.md", "A different user request")
    with pytest.raises(ValueError, match="Conflicting core artifacts"):
        scan_task_phases([full, other])


def test_optional_minimal_diagnostics_and_frozen_public_registration(tmp_path):
    root = _bundle(tmp_path / "minimal", full=False, phases=1)
    packet = build_judge_packet(scan_task_phases([root / "lifecycle.json"])[0])
    assert packet["construction_evidence"] is None
    assert packet["active_envs"] == ["Desk"]
    assert packet["grade_fcn_sha256"] == hashlib.sha256((root / "phase_0" / "reward.py").read_bytes()).hexdigest()
    public = packet["public_tools"][0]
    assert [tool["name"] for tool in public["tools"]] == ["desk_list", "desk_update"]
    assert public["annotation_aliases"]["Mode"] == "Literal['open', 'closed']"
    assert public["tools"][0]["signature"] == "(mode: Mode='open') -> list[dict]"
    assert "Use the stored version, not a guessed version." in public["tools"][0]["docstring"]
    assert "/old/shared/Desk.py" not in json.dumps(packet)
    assert str(root) not in json.dumps(packet)


@pytest.mark.parametrize("reward,error", [
    (GOOD_REWARD.replace('passed = final_state["Desk"]["records"]["target"]["value"] == "done"',
                         "passed = True"), "Noop reward"),
    (GOOD_REWARD.replace('passed = final_state["Desk"]["records"]["target"]["value"] == "done"',
                         "passed = False"), "Reference reward"),
    (GOOD_REWARD.replace('"passed": passed', '"passed": "yes"'), "must be boolean"),
    (GOOD_REWARD.replace('def evaluate(', '_probe_count = 0\ndef evaluate(').replace(
        '    passed = final_state["Desk"]["records"]["target"]["value"] == "done"',
        '    global _probe_count\n    _probe_count += 1\n    passed = _probe_count == 1'), "Noop reward"),
    ("not valid python !!!", "SyntaxError"),
])
def test_prechecks_reject_consumer_visible_defective_grader(tmp_path, reward, error):
    root = _bundle(tmp_path / "task", phases=1)
    _put(root / "phase_0" / "reward.py", reward)
    packet = build_judge_packet(scan_task_phases([root])[0])
    assert packet["precheck"]["passed"] is False
    assert packet["precheck"]["owner"] == "grader"
    assert error in packet["precheck"]["error"]


def test_omitted_evidence_is_labeled_and_still_hashed(tmp_path):
    root = _bundle(tmp_path / "task")
    phase = scan_task_phases([root / "phase_1"])[-1]
    before = build_judge_packet(phase)
    summary = before["initial_state"]["Desk"]["records"]
    assert summary["omitted_count"] == 9
    assert "not_exhaustive" in summary["summary_kind"]
    result = before["reference_trace"][0]["result"]["records"]
    assert result["omitted_count"] == 18
    assert before["reference_trace"][0]["arguments"] == {"record_id": "target", "value": "done"}
    state_path = root / "phase_1" / "state.json"
    state = json.loads(state_path.read_text())
    state["init_state"]["Desk"]["records"]["other-19"]["value"] = "unsampled change"
    _put(state_path, state)
    after = build_judge_packet(phase)
    assert before["input_sha256"] != after["input_sha256"]
    assert before["grade_fcn_sha256"] == after["grade_fcn_sha256"]
    assert any("other-19" in change for change in after["state_changes"])
    prior_path = root / "phase_0" / "task.md"
    _put(prior_path, prior_path.read_text() + " Prior clarification.")
    assert after["input_sha256"] != build_judge_packet(phase)["input_sha256"]


def test_snapshot_integrity_and_empty_explicit_inputs_fail(tmp_path):
    root = _bundle(tmp_path / "task", phases=1)
    _put(root / "envs" / "Desk.py", ENV_SOURCE + "\n# changed source\n")
    with pytest.raises(ValueError, match="snapshot hash mismatch"):
        build_judge_packet(scan_task_phases([root])[0])
    with pytest.raises(ValueError, match="At least one"):
        scan_task_phases([])
    with pytest.raises(ValueError, match="Empty task input"):
        scan_task_phases([""])
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ValueError, match="No committed task phases"):
        scan_task_phases([empty])


def test_one_missing_reward_does_not_hide_healthy_sibling_phases(tmp_path):
    root = _bundle(tmp_path / "task")
    (root / "phase_1" / "reward.py").unlink()
    phases = scan_task_phases([root])
    assert build_judge_packet(phases[0])["precheck"]["passed"] is True
    with pytest.raises(FileNotFoundError):
        build_judge_packet(phases[1])


def test_private_authoring_tools_are_not_solver_visible(tmp_path):
    root = _bundle(tmp_path / "task", phases=1)
    source = "from private_authoring_module import Author\nTOOL_CLASS = Author\n"
    _put(root / "envs" / "Author.py", source)
    header = json.loads((root / "lifecycle.json").read_text())
    header["environment_bindings"]["Author"] = {
        "path": "envs/Author.py", "sha256": hashlib.sha256(source.encode()).hexdigest()}
    _put(root / "lifecycle.json", header)
    packet = build_judge_packet(scan_task_phases([root])[0])
    assert packet["active_envs"] == ["Desk"]
    assert all(tool["environment"] != "Author" for tool in packet["public_tools"])


@pytest.mark.asyncio
async def test_gateway_compression_failure_does_not_block_task_admission(tmp_path, monkeypatch):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    from src.grade.judge import RUBRICS
    from src.grade.report import grade_paths

    root = _bundle(tmp_path / "task", phases=1)
    rubrics = [{"id": key, "status": "passed", "reason": "The target update fulfills the public request.",
                "findings": [], **({"tier": "medium"} if key == "rl_challenge" else {})}
               for key in RUBRICS]

    class Gateway(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            # Reproduce ROW OG's failure to decode a compressed upstream response.
            if "gzip" in self.headers.get("Accept-Encoding", ""):
                status = 403
                value = {"error": {"message": "Gateway response decompression failed"}}
            else:
                status = 200
                value = {"id": "grade", "object": "chat.completion", "created": 0, "model": "fixture",
                         "choices": [{"index": 0, "finish_reason": "stop", "message": {
                             "role": "assistant", "content": json.dumps({"rubrics": rubrics})}}]}
            body = json.dumps(value).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    monkeypatch.setattr("dotenv.load_dotenv", lambda: False)
    monkeypatch.setenv("TASK_GRADE_TEST_KEY", "fixture-key")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Gateway)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        summary = await grade_paths([root], output_dir=tmp_path / "reports", model="fixture",
                                    endpoint=f"http://127.0.0.1:{server.server_port}/v1",
                                    api_key_env="TASK_GRADE_TEST_KEY", timeout=5)
        assert summary["retained"] == 1
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_missing_prior_reward_does_not_hide_runnable_current_task(tmp_path):
    root = _bundle(tmp_path / "task")
    (root / "phase_0" / "reward.py").unlink()
    phase = scan_task_phases([root / "phase_1"])[-1]
    packet = build_judge_packet(phase)
    assert packet["precheck"]["passed"] is True
    assert packet["prior_history"][0]["request"] == "Phase 0: update target to done."


@pytest.mark.asyncio
@pytest.mark.parametrize("provider_error", [ConnectionError("judge unavailable"),
                                           json.JSONDecodeError("Invalid provider response", "", 0)])
async def test_provider_error_retains_runtime_valid_task_for_review(tmp_path, monkeypatch, provider_error):
    from src.grade.report import grade_paths

    root = _bundle(tmp_path / "task", phases=1)
    monkeypatch.setattr("dotenv.load_dotenv", lambda: False)
    monkeypatch.setenv("TASK_GRADE_TEST_KEY", "fixture-key")

    async def offline(*args, **kwargs):
        raise provider_error

    monkeypatch.setattr("src.grade.report.judge_task", offline)
    summary = await grade_paths([root], output_dir=tmp_path / "reports", model="fixture",
                                endpoint="http://127.0.0.1:1/v1", api_key_env="TASK_GRADE_TEST_KEY")
    assert summary["retained"] == 1
    assert summary["review_needed"] == 1
    assert summary["excluded_low_quality"] == 0
    assert json.loads((tmp_path / "reports" / "source_exclusions.json").read_text())["tasks"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("force", [False, True])
async def test_accepted_adjudication_survives_rejudging_but_not_changed_input(tmp_path, monkeypatch, force):
    from src.grade.judge import RUBRICS
    from src.grade.report import grade_paths

    root = _bundle(tmp_path / "task", phases=1)
    output = tmp_path / "reports"
    monkeypatch.setattr("dotenv.load_dotenv", lambda: False)
    monkeypatch.setenv("TASK_GRADE_TEST_KEY", "fixture-key")
    options = dict(output_dir=output, model="fixture", endpoint="http://127.0.0.1:1/v1",
                   api_key_env="TASK_GRADE_TEST_KEY")

    async def assessed(*args, **kwargs):
        rubrics = [{"id": key, "status": "passed", "reason": "Assessed public outcome",
                    "findings": [], **({"tier": "high"} if key == "rl_challenge" else {})}
                   for key in RUBRICS]
        return {"rubrics": rubrics, "errors": {}, "confirmation": None, "usage": {}, "raw_responses": []}

    monkeypatch.setattr("src.grade.report.judge_task", assessed)
    await grade_paths([root], **options)
    path = output / "tasks" / "lifecycle-one" / "phase_0" / "grade.json"
    record = json.loads(path.read_text())
    record["adjudication"] = {"input_sha256": record["input_sha256"],
        "grade_fcn_sha256": record["grade_fcn_sha256"], "reviewer": "accepted_source_review",
        "reason": "Accepted curation decision for these exact inputs", "verdict": "exclude_low_quality",
        "failed_rubrics": ["grader_precision"]}
    path.write_text(json.dumps(record))

    async def offline(*args, **kwargs):
        raise ConnectionError("judge unavailable")

    monkeypatch.setattr("src.grade.report.judge_task", offline)
    summary = await grade_paths([root], force=force, **options)
    assert summary["retained"] == 0
    assert summary["excluded_low_quality"] == 1
    assert json.loads((output / "source_exclusions.json").read_text())["tasks"][0]["phase"] == "phase_0"

    (root / "phase_0" / "task.md").write_text("Only the targeted field value matters.")
    summary = await grade_paths([root], **options)
    assert summary["retained"] == 1
    assert summary["excluded_low_quality"] == 0
    assert json.loads((output / "source_exclusions.json").read_text())["tasks"] == []


def test_guarded_tool_wrappers_preserve_public_solution_operations(tmp_path):
    root = _bundle(tmp_path / "guarded", phases=1)
    source = ENV_SOURCE.replace("@public_tool", "@guarded_tool").replace(
        "class Base:", "def guarded_tool(fn):\n    return public_tool(fn)\nclass Base:")
    _put(root / "envs" / "Desk.py", source)
    header = json.loads((root / "lifecycle.json").read_text())
    header["environment_bindings"]["Desk"]["sha256"] = hashlib.sha256(source.encode()).hexdigest()
    _put(root / "lifecycle.json", header)
    packet = build_judge_packet(scan_task_phases([root])[0])
    assert {tool["name"] for tool in packet["public_tools"][0]["tools"]} == {"desk_list", "desk_update"}


def test_multi_root_skips_empty_cohorts_and_live_running_writers(tmp_path):
    from datetime import datetime, timezone

    empty_cohort = tmp_path / "tasks_empty"
    empty_cohort.mkdir()
    running_cohort = tmp_path / "tasks_live"
    live_bundle = _bundle(running_cohort / "B0001", phases=1)
    header = json.loads((live_bundle / "lifecycle.json").read_text())
    header["id"] = "lifecycle-live"
    _put(live_bundle / "lifecycle.json", header)
    _put(live_bundle / "status.json", {
        "stage": "query",
        "outcome": "running",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    })
    valid_cohort = tmp_path / "tasks_done"
    _bundle(valid_cohort / "B0000", phases=1)

    phases = scan_task_phases([empty_cohort, running_cohort, valid_cohort])
    assert [item.lifecycle_id for item in phases] == ["lifecycle-one"]


def test_duplicate_draft_only_phases_deduplicate_without_crashing(tmp_path):
    first = _bundle(tmp_path / "cohort_a" / "B0000", phases=1)
    (first / "phase_0" / "reward.py").unlink()
    _put(first / "phase_0" / "reward_draft.py", GOOD_REWARD)
    second = tmp_path / "cohort_b" / "B0000"
    shutil.copytree(first, second)
    phases = scan_task_phases([tmp_path / "cohort_a", tmp_path / "cohort_b"])
    assert len(phases) == 1


@pytest.mark.parametrize("reward,expected_error", [
    (
        '''CONSTRAINTS = []
SUBGOALS = [{"id": "called", "description": "Call update"}]
def evaluate(trajectory, initial_state, final_state):
    passed = any(call.get("name") == "desk_update" for call in trajectory)
    return {"constraints": [], "subgoals": [{"id": "called", "passed": passed, "evidence": {}}]}
''',
        "Failed-tool-calls rollout earned nonzero reward",
    ),
    (
        '''CONSTRAINTS = []
SUBGOALS = [{"id": "once", "description": "Stateful counter"}]
_calls = 0
def evaluate(trajectory, initial_state, final_state):
    global _calls
    _calls += 1
    passed = bool(trajectory) and _calls == 1 and final_state["Desk"]["records"]["target"]["value"] == "done"
    return {"constraints": [], "subgoals": [{"id": "once", "passed": passed, "evidence": {}}]}
''',
        "stateful or nondeterministic",
    ),
])
def test_prechecks_catch_failed_call_reward_hacking_and_stateful_cached_graders(tmp_path, reward, expected_error):
    root = _bundle(tmp_path / "task", phases=1)
    _put(root / "phase_0" / "reward.py", reward)
    packet = build_judge_packet(scan_task_phases([root])[0])
    assert packet["precheck"]["passed"] is False
    assert expected_error in packet["precheck"]["error"]


def test_relevance_aware_sampling_retains_late_target_entity(tmp_path):
    root = _bundle(tmp_path / "task", phases=1)
    records = {f"item-{i:02d}": {"value": "idle"} for i in range(20)}
    records["zzz-late-target"] = {"value": "open"}
    final_records = json.loads(json.dumps(records))
    final_records["zzz-late-target"]["value"] = "done"
    _put(root / "phase_0" / "task.md", "Please set zzz-late-target to done.")
    _put(root / "phase_0" / "state.json", {
        "init_state": {"Desk": {"records": records}},
        "final_state": {"Desk": {"records": records}},
        "next_state": {},
    })
    task_doc = json.loads((root / "phase_0" / "task.json").read_text())
    task_doc["best_task"]["reference"] = {
        "trajectory": [{"call_id": 0, "name": "desk_update",
                        "arguments": {"record_id": "zzz-late-target", "value": "done"},
                        "result": {"ok": True}}],
        "final_state": {"Desk": {"records": final_records}},
    }
    _put(root / "phase_0" / "task.json", task_doc)
    _put(root / "phase_0" / "reward.py", GOOD_REWARD.replace('"target"', '"zzz-late-target"'))
    packet = build_judge_packet(scan_task_phases([root])[0])
    sampled = packet["initial_state"]["Desk"]["records"]
    assert sampled["omitted_count"] == 9
    assert "zzz-late-target" in sampled["items"]


@pytest.mark.asyncio
async def test_quarantined_grader_hash_excludes_without_llm_call(tmp_path, monkeypatch):
    from src.grade.report import grade_paths

    root = _bundle(tmp_path / "task", phases=1)
    reward_sha = hashlib.sha256((root / "phase_0" / "reward.py").read_bytes()).hexdigest()
    q_file = tmp_path / "quarantine.json"
    _put(q_file, {"sources": [{"grade_fcn_sha256": reward_sha, "finding": "known_bad_grader"}], "references": []})
    monkeypatch.setattr("src.grade.scanner._DEFAULT_QUARANTINE", q_file)
    monkeypatch.setattr("dotenv.load_dotenv", lambda: False)
    monkeypatch.setenv("TASK_GRADE_TEST_KEY", "fixture-key")

    async def should_not_call(*args, **kwargs):
        raise AssertionError("Quarantined task should not invoke LLM judge")

    monkeypatch.setattr("src.grade.report.judge_task", should_not_call)
    summary = await grade_paths([root], output_dir=tmp_path / "reports", model="fixture",
                                endpoint="http://127.0.0.1:1/v1", api_key_env="TASK_GRADE_TEST_KEY")
    assert summary["excluded_low_quality"] == 1
    assert summary["retained"] == 0
    exclusions = json.loads((tmp_path / "reports" / "source_exclusions.json").read_text())
    assert exclusions["tasks"][0]["grade_fcn_sha256"] == reward_sha

