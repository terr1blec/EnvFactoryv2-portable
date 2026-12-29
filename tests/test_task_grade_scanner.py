"""Consumer edges for frozen task-only grading; no providers or environment execution."""
from datetime import datetime, timezone
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
from threading import Thread

import pytest

from src.grade.judge import RUBRICS
from src.grade.report import grade_paths
from src.grade.scanner import _compact_reward_source, build_judge_packet, phase_input_sha256, scan_task_phases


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


def _grade_opts(monkeypatch, endpoint="http://127.0.0.1:1/v1") -> dict:
    monkeypatch.setattr("dotenv.load_dotenv", lambda: False)
    monkeypatch.setenv("TASK_GRADE_TEST_KEY", "fixture-key")
    return {"model": "fixture", "endpoint": endpoint, "api_key_env": "TASK_GRADE_TEST_KEY"}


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


@pytest.mark.parametrize("filename,value", [
    ("task.md", "A different user request"),
    ("reward.py", GOOD_REWARD.replace('== "done"', '== "open"')),
    ("construction.json", {"construction": {"assessment_review": {"verdict": "drop"}}}),
])
def test_conflicting_core_copy_is_not_silently_deduplicated(tmp_path, filename, value):
    full = _bundle(tmp_path / "full")
    other = tmp_path / "other"
    shutil.copytree(full, other)
    _put(other / "phase_0" / filename, value)
    with pytest.raises(ValueError, match="Conflicting .* artifacts"):
        scan_task_phases([full, other])


def test_trimmed_candidate_diagnostics_remain_equivalent(tmp_path):
    full = _bundle(tmp_path / "full", phases=1)
    trimmed = tmp_path / "trimmed"
    shutil.copytree(full, trimmed)
    path = trimmed / "phase_0" / "construction.json"
    diagnostics = json.loads(path.read_text())
    diagnostics.pop("candidates")
    _put(path, diagnostics)
    phases = scan_task_phases([trimmed, full])
    assert len(phases) == 1 and phases[0].folder == (full / "phase_0").resolve()
    assert phases[0].mirror_folders == ((trimmed / "phase_0").resolve(),)


def test_trimmed_construction_subkeys_remain_equivalent(tmp_path):
    full = _bundle(tmp_path / "full", phases=1)
    _put(
        full / "phase_0" / "construction.json",
        {
            "construction": {
                "qualification": {"status": "qualified"},
                "evidence": {"basis": "request"},
            },
            "candidates": [{"diagnostics": "full"}],
        },
    )
    trimmed = tmp_path / "trimmed"
    shutil.copytree(full, trimmed)
    _put(
        trimmed / "phase_0" / "construction.json",
        {"construction": {"qualification": {"status": "qualified"}}, "candidates": []},
    )
    for order in ([trimmed, full], [full, trimmed]):
        phases = scan_task_phases(order)
        assert len(phases) == 1 and phases[0].folder == (full / "phase_0").resolve()
        assert phases[0].mirror_folders == ((trimmed / "phase_0").resolve(),)


@pytest.mark.parametrize("field,value", [
    ("scenarios", None),
    ("scenarios", {}),
    ("scenarios", [None]),
    ("scenarios", ["not a scenario"]),
    ("environment_bindings", {"Desk": None}),
    ("environment_bindings", {"Desk": {"path": None}}),
])
def test_malformed_bundle_shapes_are_isolated(tmp_path, field, value):
    good = _bundle(tmp_path / "good", phases=1)
    bad = _bundle(tmp_path / "bad", phases=1)
    header = json.loads((bad / "lifecycle.json").read_text())
    header[field] = value
    _put(bad / "lifecycle.json", header)
    rejected = []
    phases = scan_task_phases([tmp_path], rejected_bundles=rejected)
    assert len(phases) == 1 and phases[0].folder == (good / "phase_0").resolve()
    assert len(rejected) == 1 and rejected[0].path == bad.resolve()
    assert phase_input_sha256(bad / "phase_0") is None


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



def test_multi_root_skips_empty_cohorts_live_writers_and_deduplicates_drafts(tmp_path):
    empty_cohort = tmp_path / "tasks_empty"
    empty_cohort.mkdir()
    live_bundle = _bundle(tmp_path / "tasks_live" / "B0001", phases=1)
    header = json.loads((live_bundle / "lifecycle.json").read_text())
    header["id"] = "lifecycle-live"
    _put(live_bundle / "lifecycle.json", header)
    _put(live_bundle / "status.json", {"stage": "query", "outcome": "running",
                                       "updated_at": datetime.now(timezone.utc).isoformat()})
    _bundle(tmp_path / "tasks_done" / "B0000", phases=1)
    phases = scan_task_phases([empty_cohort, tmp_path / "tasks_live", tmp_path / "tasks_done"])
    assert [item.lifecycle_id for item in phases] == ["lifecycle-one"]

    first = _bundle(tmp_path / "cohort_a" / "B0000", phases=1)
    (first / "phase_0" / "reward.py").unlink()
    _put(first / "phase_0" / "reward_draft.py", GOOD_REWARD)
    shutil.copytree(first, tmp_path / "cohort_b" / "B0000")
    assert len(scan_task_phases([tmp_path / "cohort_a", tmp_path / "cohort_b"])) == 1

    # Depth-3 archive root rejects malformed legacy bundles without aborting and deduplicates judge_config-trimmed copies.
    archive = tmp_path / "data_root"
    full_copy = _bundle(archive / "tasks" / "tasks_full" / "B_good", full=True, phases=1)
    min_copy = archive / "tasks" / "tasks_min" / "B_good"
    shutil.copytree(full_copy, min_copy)
    min_lc = json.loads((min_copy / "lifecycle.json").read_text())
    min_lc.pop("judge_config", None)
    full_lc = {**min_lc, "judge_config": {"provider": "deepseek"}}
    _put(full_copy / "lifecycle.json", full_lc)
    _put(min_copy / "lifecycle.json", min_lc)
    _put(archive / "tasks" / "tasks_legacy" / "B_no_id" / "lifecycle.json", {"environment_bindings": {}})
    rejected = []
    scanned = scan_task_phases([archive], rejected_bundles=rejected)
    assert len(scanned) == 1 and scanned[0].folder == (full_copy / "phase_0").resolve()
    assert scanned[0].mirror_folders == ((min_copy / "phase_0").resolve(),)
    assert len(rejected) == 1 and "Invalid lifecycle id" in rejected[0].reason



@pytest.mark.asyncio
async def test_quarantine_and_drop_verdict_exclude_without_llm_call(tmp_path, monkeypatch):
    root = _bundle(tmp_path / "task", phases=1)
    reward_sha = hashlib.sha256((root / "phase_0" / "reward.py").read_bytes()).hexdigest()
    q_file = tmp_path / "quarantine.json"
    _put(q_file, {"sources": [{"grade_fcn_sha256": reward_sha, "finding": "known_bad_grader"}], "references": []})
    q_packet = build_judge_packet(scan_task_phases([root])[0], quarantine_path=q_file)
    assert "known_bad_grader" in q_packet["precheck"]["quarantine"]["reason"]

    _put(root / "phase_0" / "construction.json", {
        "construction": {"qualification": {"grade_fcn_sha256": reward_sha}, "assessment_review": {"verdict": "drop"}},
        "candidates": [],
    })

    async def should_not_call(*args, **kwargs):
        raise AssertionError("Quarantined task should not invoke LLM judge")

    monkeypatch.setattr("src.grade.report.judge_task", should_not_call)
    summary = await grade_paths([root], summary_path=tmp_path / "summary.json", **_grade_opts(monkeypatch))
    assert (summary["excluded_low_quality"], summary["retained"]) == (1, 0)
    assert json.loads((tmp_path / "summary.json").read_text())["excluded_low_quality"] == 1
    saved = json.loads((root / "phase_0" / "grade.json").read_text())
    assert saved["decision"]["status"] == "failed" and saved["decision"]["eval_grade_safe"] is False



@pytest.mark.asyncio
async def test_larger_evidence_budget_invalidates_cached_review(tmp_path, monkeypatch):
    root = _bundle(tmp_path / "task", phases=1)
    options = _grade_opts(monkeypatch)
    budgets = []

    async def assessed(*args, **kwargs):
        budgets.append(kwargs["max_input_chars"])
        rubrics = [{"id": key, "status": "passed", "reason": "Assessed public outcome",
                    "findings": [], **({"tier": "medium"} if key == "rl_challenge" else {})}
                   for key in RUBRICS]
        if kwargs["max_input_chars"] < 800_000:
            rubrics[0].update(status="unassessed", reason="Full evidence exceeds the input budget")
        return {"rubrics": rubrics, "errors": {}, "confirmation": None, "usage": {}}

    monkeypatch.setattr("src.grade.report.judge_task", assessed)
    first = await grade_paths([root], max_input_chars=400_000, **options)
    assert first["review_needed"] == 1 and first["cached"] == 0
    cached = await grade_paths([root], max_input_chars=400_000, **options)
    assert cached["review_needed"] == 1 and cached["cached"] == 1
    expanded = await grade_paths([root], max_input_chars=800_000, **options)
    assert expanded["eval_eligible"] == 1 and expanded["cached"] == 0
    assert budgets == [400_000, 800_000]



@pytest.mark.parametrize("full", [False, True])
def test_phase_hash_matches_head_files_contract_and_ignores_grade_eval_outputs(tmp_path, full):
    from src.grade.scanner import _files, _hash

    root = _bundle(tmp_path / "task", full=full)
    phase = scan_task_phases([root / "phase_1"])[-1]
    expected = _hash(_files(phase, diagnostics=True))
    assert phase_input_sha256(phase.folder) == expected
    assert build_judge_packet(phase)["input_sha256"] == expected
    _put(phase.folder / "grade.json", {"decision": {"status": "passed"}})
    _put(phase.folder / "eval" / "solvers" / "test.json", {"reward": 1})
    assert phase_input_sha256(phase.folder) == expected
    if full:
        doc = json.loads((root / "phase_0" / "construction.json").read_text())
        doc["candidates"].append({"different_unsampled_diagnostics": True})
        _put(root / "phase_0" / "construction.json", doc)
        assert phase_input_sha256(phase.folder) != expected


@pytest.mark.parametrize("field,value", [
    ("input_sha256", None), ("input_sha256", "a" * 64),
    ("grade_fcn_sha256", None), ("grade_fcn_sha256", "a" * 64),
])
@pytest.mark.asyncio
async def test_saved_cache_requires_both_current_hashes_even_with_matching_cache_key(tmp_path, monkeypatch, field, value):
    root = _bundle(tmp_path / "task", phases=1)
    calls = []

    async def assessed(*args, **kwargs):
        calls.append(True)
        return {"rubrics": [{"id": key, "status": "passed", "reason": "Public outcome verified",
                             "findings": [], **({"tier": "medium"} if key == "rl_challenge" else {})}
                            for key in RUBRICS], "errors": {}, "confirmation": None, "usage": {}}

    monkeypatch.setattr("src.grade.report.judge_task", assessed)
    options = _grade_opts(monkeypatch)
    await grade_paths([root], **options)
    path = root / "phase_0" / "grade.json"
    saved = json.loads(path.read_text())
    if value is None:
        saved.pop(field)
    else:
        saved[field] = value
    _put(path, saved)
    summary = await grade_paths([root], **options)
    assert summary["cached"] == 0 and len(calls) == 2
    assert summary["eval_eligible"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("profile", [None, "invalid", {"task_family": "bad"},
                                     {"task_family": "policy_eligibility_adjudication"}])
async def test_cached_optional_semantic_profile_is_normalized_before_corpus_summary(tmp_path, monkeypatch, profile):
    root = _bundle(tmp_path / "task", phases=1)
    calls = []

    async def assessed(*args, **kwargs):
        calls.append(True)
        return {"rubrics": [{"id": key, "status": "passed", "reason": "Public outcome verified",
                             "findings": [], **({"tier": "medium"} if key == "rl_challenge" else {})}
                            for key in RUBRICS], "errors": {}, "confirmation": None, "usage": {}}

    monkeypatch.setattr("src.grade.report.judge_task", assessed)
    options = _grade_opts(monkeypatch)
    await grade_paths([root], **options)
    path = root / "phase_0" / "grade.json"
    saved = json.loads(path.read_text())
    expected = saved["semantic_profile"]
    saved["semantic_profile"] = profile
    _put(path, saved)
    summary = await grade_paths([root], **options)
    assert summary["cached"] == 1 and summary["eval_eligible"] == 1 and calls == [True]
    assert json.loads(path.read_text())["semantic_profile"] == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("external", [False, True])
async def test_batch_mirrors_and_external_cohort_modes_preserve_input_identity(tmp_path, monkeypatch, external):
    full = _bundle(tmp_path / "full", phases=1)
    minimal = tmp_path / "minimal"
    shutil.copytree(full, minimal)
    path = minimal / "phase_0" / "construction.json"
    doc = json.loads(path.read_text())
    doc.pop("candidates")
    _put(path, doc)
    header = json.loads((minimal / "lifecycle.json").read_text())
    header["judge_config"] = {"provider": "old-export-config"}
    _put(minimal / "lifecycle.json", header)
    before = {root: phase_input_sha256(root / "phase_0") for root in (full, minimal)}
    calls = []

    async def assessed(*args, **kwargs):
        calls.append(True)
        return {"rubrics": [{"id": key, "status": "passed", "reason": "Public outcome verified",
                             "findings": [], **({"tier": "medium"} if key == "rl_challenge" else {})}
                            for key in RUBRICS], "errors": {}, "confirmation": None,
                "usage": {}, "raw_responses": ["provider diagnostics"]}

    monkeypatch.setattr("src.grade.report.judge_task", assessed)
    options = _grade_opts(monkeypatch)
    if external:
        options["output_dir"] = tmp_path / "reports"
    summary = await grade_paths([minimal, full], summary_path=tmp_path / "summary.json", **options)
    assert summary["selected"] == summary["eval_eligible"] == summary["rl_training"]["selected_count"] == 1
    assert len(calls) == 1
    assert json.loads((tmp_path / "summary.json").read_text()) == summary
    for root in (full, minimal):
        assert phase_input_sha256(root / "phase_0") == before[root]
        grade_file = root / "phase_0" / "grade.json"
        if external:
            assert not grade_file.exists()
        else:
            saved = json.loads(grade_file.read_text())
            assert saved["input_sha256"] == before[root]
            assert saved["decision"]["eval_grade_safe"] is True
            assert "raw_responses" not in saved
    if external:
        report = json.loads((tmp_path / "reports" / "tasks" / "lifecycle-one" / "phase_0" / "grade.json").read_text())
        assert report["raw_responses"] == ["provider diagnostics"]
        assert (tmp_path / "reports" / "rl_training_tasks.json").is_file()
    await grade_paths([minimal, full], **options)
    assert len(calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("prior_status", ["passed", "unassessed"])
async def test_interrupted_inplace_grading_keeps_child_history_unsafe_and_cacheable(tmp_path, monkeypatch, prior_status):
    import asyncio

    from src.eval.toolagent.core.task_eval_store import phase_grade_allows_eval
    from src.utils.run_metadata import atomic_write

    full = _bundle(tmp_path / "full")
    mirror = tmp_path / "mirror"
    shutil.copytree(full, mirror)
    for phase in ("phase_0", "phase_1"):
        _put(mirror / phase / "construction.json", {"construction": {"evidence": {"basis": "request"}}})
    prior_ready, child_saved = asyncio.Event(), asyncio.Event()
    calls = []

    async def assessed(client, packet, **kwargs):
        calls.append(packet["phase"])
        if packet["phase"] == "phase_0":
            await prior_ready.wait()
        rubrics = [{"id": key, "status": "passed", "reason": "Public outcome verified", "findings": [],
                    **({"tier": "medium"} if key == "rl_challenge" else {})} for key in RUBRICS]
        if packet["phase"] == "phase_0" and prior_status == "unassessed":
            next(row for row in rubrics if row["id"] == "task_authenticity")["status"] = "unassessed"
        return {"rubrics": rubrics, "errors": {}, "confirmation": None, "usage": {}}

    def published(path, value):
        atomic_write(path, value)
        if Path(path).resolve() == (mirror / "phase_1" / "grade.json").resolve():
            child_saved.set()

    monkeypatch.setattr("src.grade.report.judge_task", assessed)
    monkeypatch.setattr("src.grade.report.atomic_write", published)
    options = _grade_opts(monkeypatch)
    pending = asyncio.create_task(grade_paths([full, mirror], **options))
    try:
        await asyncio.wait_for(child_saved.wait(), timeout=5)
    finally:
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending

    for root in (full, mirror):
        assert not (root / "phase_0" / "grade.json").exists()
        child = root / "phase_1"
        saved = json.loads((child / "grade.json").read_text())
        assert saved["self_decision"]["status"] == "passed"
        assert saved["decision"]["status"] == "review"
        assert saved["decision"]["eval_grade_safe"] is False
        assert saved["decision"]["sft_reference_safe"] is False
        assert saved["history_review"] == [{"phase": "phase_0", "reason": "Prior quality is unassessed"}]
        assert saved["input_sha256"] == phase_input_sha256(child)
        assert phase_grade_allows_eval(child, require_grade=True) == (False, "grade_review")

    # Resume reuses the child's assessed self-decision, not its provisional history verdict.
    prior_ready.set()
    summary = await grade_paths([full, mirror], retry_review=True, **options)
    assert summary["cached"] == 1
    assert calls.count("phase_0") == 2 and calls.count("phase_1") == 1
    safe = prior_status == "passed"
    assert summary["eval_eligible"] == (2 if safe else 0)
    for root in (full, mirror):
        saved = json.loads((root / "phase_1" / "grade.json").read_text())
        assert saved["self_decision"]["status"] == "passed"
        assert saved["decision"]["status"] == ("passed" if safe else "review")
        assert saved["decision"]["eval_grade_safe"] is safe
        assert saved["decision"]["sft_reference_safe"] is safe
        assert bool(saved["history_review"]) is not safe


@pytest.mark.asyncio
@pytest.mark.parametrize("quarantine_target", ["current", "ancestor"])
async def test_default_reference_quarantine_binds_inplace_and_external_double_hashes(tmp_path, monkeypatch, quarantine_target):
    from src.grade.scanner import _reference_sha256

    root = _bundle(tmp_path / "task")
    # Distinguish the two references; their tool operation alone is otherwise identical.
    task = json.loads((root / "phase_1" / "task.json").read_text())
    task["best_task"]["reference"]["trajectory"][0]["result"]["phase"] = 1
    _put(root / "phase_1" / "task.json", task)
    target = root / ("phase_0" if quarantine_target == "ancestor" else "phase_1")
    reference = json.loads((target / "task.json").read_text())["best_task"]["reference"]
    q_file = tmp_path / "quarantine.json"
    _put(q_file, {"sources": [], "references": [{"reference_sha256": _reference_sha256(reference),
                                                "finding": "known_bad_reference"}]})
    monkeypatch.setattr("src.grade.scanner._DEFAULT_QUARANTINE", q_file)

    async def assessed(*args, **kwargs):
        return {"rubrics": [{"id": key, "status": "passed", "reason": "Public outcome verified", "findings": [],
                             **({"tier": "medium"} if key == "rl_challenge" else {})} for key in RUBRICS],
                "errors": {}, "confirmation": None, "usage": {}}

    monkeypatch.setattr("src.grade.report.judge_task", assessed)
    options = _grade_opts(monkeypatch)
    await grade_paths([root / "phase_1"], **options)
    saved = json.loads((root / "phase_1" / "grade.json").read_text())
    assert saved["decision"]["status"] == "failed"
    assert saved["decision"]["owner"] == "task"
    assert saved["decision"]["sft_reference_safe"] is False
    await grade_paths([root / "phase_1"], output_dir=tmp_path / "reports", **options)
    exclusions = json.loads((tmp_path / "reports" / "source_exclusions.json").read_text())
    child = next(row for row in exclusions["tasks"] if row["phase"] == "phase_1")
    assert child["input_sha256"] == phase_input_sha256(root / "phase_1")
    assert child["grade_fcn_sha256"] == hashlib.sha256((root / "phase_1" / "reward.py").read_bytes()).hexdigest()


def test_mirror_does_not_rebind_manual_adjudication_to_trimmed_input(tmp_path):
    from src.grade.report import _mirror_grade_payload

    full = _bundle(tmp_path / "full", phases=1)
    minimal = tmp_path / "minimal"
    shutil.copytree(full, minimal)
    (minimal / "phase_0" / "construction.json").unlink()
    phase = scan_task_phases([full, minimal])[0]
    packet = build_judge_packet(phase)
    row = {"lifecycle_id": phase.lifecycle_id, "phase": phase.phase, "prior_phases": [],
           "input_sha256": packet["input_sha256"], "grade_fcn_sha256": packet["grade_fcn_sha256"],
           "self_decision": {"status": "passed"}, "decision": {"status": "passed"},
           "adjudication": {"input_sha256": packet["input_sha256"], "verdict": "retain"}}
    assert _mirror_grade_payload(row, minimal / "phase_0") is None


def test_duplicate_core_hash_verifies_unselected_snapshot_bytes(tmp_path):
    full = _bundle(tmp_path / "full", phases=1)
    corrupt = tmp_path / "corrupt"
    shutil.copytree(full, corrupt)
    _put(corrupt / "envs" / "Desk.py", ENV_SOURCE + "# unnoticed corrupt copy")
    with pytest.raises(ValueError, match="snapshot hash mismatch"):
        scan_task_phases([full, corrupt])


def test_duplicate_prior_construction_conflicts_are_not_hidden(tmp_path):
    full = _bundle(tmp_path / "full")
    other = tmp_path / "other"
    shutil.copytree(full, other)
    _put(other / "phase_0" / "construction.json", {"construction": {"evidence": {"basis": "different"}}})
    with pytest.raises(ValueError, match="Conflicting .*construction.json artifacts"):
        scan_task_phases([full / "phase_1", other / "phase_1"])


@pytest.mark.parametrize("has_reply", [False, True])
def test_precheck_honors_current_host_answer_delivery_without_changing_runtime(tmp_path, has_reply):
    root = _bundle(tmp_path / "task", phases=1)
    delivery = [{"check": "changed", "assertion": "status", "quote": "Tell me the final status.",
                 "key": "id", "fields": {"id": "id", "status": "status"},
                 "expected": [{"id": "target", "status": "done"}]}]
    source = "_gg_delivery = " + repr(delivery) + "\n# --- End of host-provided definitions ---\n" + GOOD_REWARD
    _put(root / "phase_0" / "reward.py", source)
    if has_reply:
        task = json.loads((root / "phase_0" / "task.json").read_text())
        task["best_task"]["reference"]["trajectory"].append({
            "call_id": 1, "name": "final_reply", "arguments": {}, "result": "target status: done", "ok": True})
        _put(root / "phase_0" / "task.json", task)
    packet = build_judge_packet(scan_task_phases([root])[0])
    assert packet["precheck"]["passed"] is has_reply
    assert packet["precheck"]["reference_reward"] == (1.0 if has_reply else 0.5)
    assert packet["precheck"]["noop_reward"] == 0.0
    assert "delivery" in packet["reward_contract"]["binary_success"]
    assert "_gg_delivery" in packet["reward_contract"]["dense_rl_reward"]


def test_judge_reward_source_compacts_only_verbatim_generated_helpers():
    from src.gen.grade_gen.grade import CheckSpec, GradeSpec, bind_grade_spec

    source = bind_grade_spec(
        GradeSpec(subgoals=[CheckSpec("changed", "Update target")]),
        "def evaluate(trajectory, initial_state, final_state):\n    return {'constraints': [], 'subgoals': []}",
    )
    compact = _compact_reward_source(source)
    assert len(compact) < len(source)
    assert "def _gg_decode" not in compact
    assert "CONSTRAINTS =" in compact and "SUBGOALS =" in compact
    assert "def evaluate(trajectory, initial_state, final_state):" in compact
    assert "# --- End of host-provided definitions ---" in compact
    altered = source.replace("def _gg_decode", "def _gg_decode_changed", 1)
    assert _compact_reward_source(altered) == altered
    incomplete = source.replace("# --- End of host-provided definitions ---", "")
    assert _compact_reward_source(incomplete) == incomplete
    assert _compact_reward_source(GOOD_REWARD) == GOOD_REWARD


def test_extract_authoring_diagnostics_reads_top_level_cases_and_audit_cases():
    from src.grade.scanner import _extract_authoring_diagnostics

    diag = _extract_authoring_diagnostics(
        {"cases": [{"id": "c1"}, {"id": "c2"}], "audit_cases": [{"id": "a1"}], "evidence": {}},
        grade_sha="abc",
    )
    assert diag["contrast_case_count"] == 2
    assert diag["audit_case_count"] == 1


def test_compact_packet_retains_bound_checks_and_hashes_raw_executable(tmp_path):
    from src.gen.grade_gen.grade import CheckSpec, GradeSpec, bind_grade_spec

    root = _bundle(tmp_path / "task", phases=1)
    binding = {
        "assertions": [{"id": "status", "op": "rows_equal", "fields": ["id", "status"],
                        "expected": [{"id": "target", "status": "done"}]}],
        "answer_facts": [{"assertion": "status", "quote": "Tell me the final status.",
                          "key": "id", "fields": {"id": "id", "status": "status"}}],
    }
    source = bind_grade_spec(
        GradeSpec(subgoals=[CheckSpec("changed", "Update target", binding)]),
        "from __future__ import annotations\n"
        "def observe(check_id, assertion_id, trajectory, initial_state, final_state):\n"
        "    row = table(final_state, 'records', env='Desk')['target']\n"
        "    return [{'id': 'target', 'status': row['value'], '@record': row['@record']}]\n",
        drift={},
    )
    _put(root / "phase_0" / "reward.py", source)
    task_path = root / "phase_0" / "task.json"
    task = json.loads(task_path.read_text())
    task["best_task"]["reference"]["trajectory"].append({
        "call_id": 1, "name": "final_reply", "arguments": {}, "result": "target status: done", "ok": True})
    _put(task_path, task)
    phase = scan_task_phases([root])[0]
    packet = build_judge_packet(phase)
    compact = packet["reward_source"]
    assert compact.startswith("from __future__ import annotations")
    assert compact.endswith(source[source.index("\nCONSTRAINTS = "):])
    assert "def _gg_evaluate" not in compact
    assert all(name in compact for name in ("_gg_delivery =", "_gg_bindings =", "_gg_drift =", "def observe("))
    assert packet["precheck"]["passed"] is True
    assert packet["grade_fcn_sha256"] == hashlib.sha256(source.encode()).hexdigest()
    assert packet["input_sha256"] == phase_input_sha256(phase.folder)


@pytest.mark.asyncio
async def test_precheck_only_needs_no_provider_and_does_not_publish_grade(tmp_path, monkeypatch):
    root = _bundle(tmp_path / "task")
    before = {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()}

    def no_settings(*args, **kwargs):
        raise AssertionError("Precheck must not load provider settings")

    async def no_judge(*args, **kwargs):
        raise AssertionError("Precheck must not call a judge")

    monkeypatch.setattr("src.grade.report._model_settings", no_settings)
    monkeypatch.setattr("src.grade.report.judge_task", no_judge)
    summary = await grade_paths([root], precheck_only=True, summary_path=tmp_path / "summary.json")
    assert summary["status_counts"] == {"prechecked": 2}
    assert summary["eval_eligible"] == summary["rl_eligible"] == summary["sft_eligible"] == 0
    assert summary["usage"] == {}
    assert not list(root.glob("phase_*/grade.json"))
    assert {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()} == before


@pytest.mark.asyncio
async def test_external_reports_cannot_collide_with_bundle_through_ancestor_output(tmp_path):
    root = _bundle(tmp_path / "reports" / "tasks" / "lifecycle-one", phases=1)
    with pytest.raises(ValueError, match="Reports must be outside"):
        await grade_paths([root], output_dir=tmp_path / "reports", precheck_only=True)
    assert not (root / "phase_0" / "grade.json").exists()


@pytest.mark.asyncio
async def test_output_safety_covers_mirror_bundles_and_summary_paths(tmp_path):
    full = _bundle(tmp_path / "full", phases=1)
    mirror = tmp_path / "mirror"
    shutil.copytree(full, mirror)
    with pytest.raises(ValueError, match="Reports must be outside"):
        await grade_paths([full, mirror], output_dir=mirror / "reports", precheck_only=True)
    with pytest.raises(ValueError, match="Summary must be outside"):
        await grade_paths([full, mirror], summary_path=mirror / "phase_0" / "task.json", precheck_only=True)


@pytest.mark.asyncio
async def test_changed_mirror_during_judgment_never_rebinds_old_evidence(tmp_path, monkeypatch):
    full = _bundle(tmp_path / "full", phases=1)
    mirror = tmp_path / "mirror"
    shutil.copytree(full, mirror)
    _put(mirror / "phase_0" / "construction.json", {"construction": {"evidence": {"basis": "request"}}})

    async def assessed(*args, **kwargs):
        _put(mirror / "phase_0" / "task.md", "A different obligation appeared during the judgment.")
        return {"rubrics": [{"id": key, "status": "passed", "reason": "Frozen public outcome verified",
                             "findings": [], **({"tier": "medium"} if key == "rl_challenge" else {})}
                            for key in RUBRICS], "errors": {}, "confirmation": None, "usage": {}}

    monkeypatch.setattr("src.grade.report.judge_task", assessed)
    summary = await grade_paths([full, mirror], **_grade_opts(monkeypatch))
    assert summary["eval_eligible"] == 1
    assert (full / "phase_0" / "grade.json").exists()
    assert not (mirror / "phase_0" / "grade.json").exists()
