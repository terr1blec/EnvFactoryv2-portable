import asyncio
from copy import deepcopy
from dataclasses import FrozenInstanceError
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import src.gen.env_gen as module
from src.gen.env_gen import EnvGen, EnvGenContext, EnvGenState
from src.gen.env_gen.history import (
    MAX_DIAGNOSTIC_BYTES, MAX_HISTORY_BYTES, history_payload, publication_copy, record, sanitize,
)
from src.gen.env_gen.state import Verdict
from src.utils.hashing import sha256_json, sha256_text
from tests.test_envgen_default_state import _FakeToolManager
from tests.test_envgen_pipeline_contract import _generator, _draft_packet


def _env(tmp_path, monkeypatch):
    env = _generator(tmp_path)
    env.judge_agent = SimpleNamespace(name="JudgeAgent")
    env.draft_agent = SimpleNamespace(name="DraftAgent")
    env.template = SimpleNamespace(build_system=lambda *_: "audit")
    env.tool_manager = _FakeToolManager({"current_time": "2026-01-01T00:00:00Z"})
    env.tool_manager.unregister_server = lambda _: None
    env._run_stage = AsyncMock()
    monkeypatch.setattr(module, "probe_judge_calls", lambda *_: [])
    ctx = EnvGenContext(config=env.config, id="history", env_name="Portal", code="version 1",
                        sketch=_draft_packet(), research_report="Saved Research.", guidelines=["Original rule."])
    return env, ctx


def _verdict(decision, reason, *, target="code", **kwargs):
    return Verdict(decision=decision, feedback=reason, items={"S1": {
        "id": "S1", "decision": decision, "evidence": reason,
        **({"feedback": reason, "target": target} if not decision else {}),
    }}, **kwargs)


def test_published_three_round_repair_reconstruction(tmp_path, monkeypatch):
    env, ctx = _env(tmp_path, monkeypatch)
    first = _verdict(False, "Add a correction path.", target="draft")
    second = _verdict(False, "Persist corrected totals.")
    third = _verdict(True, "Corrected totals are readable.")
    env._judge_one = AsyncMock(side_effect=[first, second, third])
    assert asyncio.run(env.judge(ctx)) == EnvGenState.Drafting
    original_hash = sha256_json({"sketch": ctx.sketch, "guidelines": ctx.guidelines})
    revised = deepcopy(ctx.sketch)
    revised["tools"][0]["behavior"] += " Correction remains readable."
    env._run_stage.return_value = {"sketch": revised, "guidelines": ["Corrected totals remain readable."]}
    assert asyncio.run(EnvGen.draft.__wrapped__(env, ctx)) == EnvGenState.Coding
    assert ctx.verdict is None
    ctx.code = "version 2"
    ctx.check_resolutions = {"old defect": {"status": "fixed"}}
    assert asyncio.run(env.judge(ctx)) == EnvGenState.Coding
    ctx.code = "version 3"
    third.code_hash = sha256_text(ctx.code)
    ctx.check_findings = ["native refusal"]
    third.check_waivers = {"native refusal": "No state transition is required."}
    assert asyncio.run(env.judge(ctx)) == EnvGenState.Terminated
    asyncio.run(env.terminate(ctx, success=True))
    judge_path = env.config.judge_folder / "Portal.json"
    published = json.loads(judge_path.read_text())
    registry = json.loads(env.config.environment_config_path.read_text())
    assert registry["Portal"]["code_sha256"] == sha256_text("version 3")
    events = published["history"]["events"]
    judges = [event for event in events if event["kind"] == "judge"]
    assert [event["decision"] for event in judges] == [False, False, True]
    assert [event["detail"]["feedback"].split("\n")[0] for event in judges] == [
        "Add a correction path.", "Persist corrected totals.", "Corrected totals are readable."]
    assert [event["code_sha256"] for event in judges] == [sha256_text(f"version {i}") for i in (1, 2, 3)]
    assert all(event["default_state_sha256"] == sha256_json(env.tool_manager.default_state) for event in judges)
    repairs = [event for event in events if event["kind"] == "code_revision"]
    assert [event["reason"] for event in repairs] == ["Add a correction path.", "Persist corrected totals."]
    draft = next(event for event in events if event["kind"] == "draft_revision")
    assert draft["before_sketch_sha256"] == original_hash
    assert draft["after_sketch_sha256"] == judges[1]["sketch_sha256"]
    assert draft["parent_sequence"] == judges[0]["sequence"]
    assert "Correction remains readable" in draft["detail"]["diff"]
    assert judges[1]["detail"]["check_resolutions"]["old defect"]["status"] == "fixed"
    waived = next(resolution for resolution in judges[2]["resolutions"] if resolution["status"] == "waived")
    assert waived["finding"] == "native refusal" and waived["reason"] == "No state transition is required."
    assert judges[2]["detail"]["check_resolutions"]["native refusal"] == {
        "status": "waived", "reason": "No state transition is required."}
    assert len(published["scenarios"]) == 1 and published["scenarios"][0]["decision"] is True
    assert published["artifact"] == str(judge_path)
    assert published["static_grade"] == {"status": "unassessed", "reason": "not_run"}
    assert first.feedback == "Add a correction path."
    first.items["S1"]["feedback"] = "mutated later"
    assert "mutated later" not in json.dumps(history_payload(ctx.history))
    with pytest.raises(FrozenInstanceError):
        ctx.history[0].detail_json = "{}"


def test_incomplete_early_return_and_provider_failure_are_distinct_rounds(tmp_path, monkeypatch):
    env, ctx = _env(tmp_path, monkeypatch)
    baseline = ctx.verdict = _verdict(True, "prior pass")
    monkeypatch.setattr(module, "provider_failure_kind", lambda _: "provider")
    env._judge_one = AsyncMock(side_effect=[Verdict(incomplete=True, feedback="Missing live evidence"),
                                          RuntimeError("provider unavailable")])
    assert asyncio.run(env.judge(ctx)) == EnvGenState.Judging
    assert ctx.verdict is baseline
    with pytest.raises(RuntimeError, match="provider unavailable"):
        asyncio.run(env.judge(ctx))
    events = history_payload(ctx.history)["events"]
    assert [event["judge_round"] for event in events] == [1, 2]
    assert all(event["incomplete"] for event in events)
    assert events[0]["status"] == "incomplete" and events[1]["status"] == "provider_error"
    assert events[1]["detail"]["feedback"] == "provider unavailable"
    assert ctx.verdict is baseline


def test_prejudge_revision_has_reason_hashes_and_no_fabricated_judge(tmp_path, monkeypatch):
    env, ctx = _env(tmp_path, monkeypatch)
    ctx.check_resolutions = {"changed /sequence": {"status": "unresolved"}}
    assert env._route_code_revision(ctx, "Rejected writes must preserve state", judged=False) == EnvGenState.Coding
    event = history_payload(ctx.history)["events"][0]
    assert event["source"] == "pre_judge" and event["judge_round"] == 0
    assert event["detail"]["reason"] == "Rejected writes must preserve state"
    assert event["code_sha256"] == sha256_text(ctx.code)
    assert event["detail"]["check_resolutions"]["changed /sequence"]["status"] == "unresolved"


def test_sensitive_nested_arguments_json_and_echoes_are_scrubbed_before_shortening(tmp_path, monkeypatch):
    env, ctx = _env(tmp_path, monkeypatch)
    secret = "credential-value-123456"
    nested = {"arguments": json.dumps({"nested": {"api_key": secret}}),
              "error": "x" * 2000 + secret, "trajectory": [{"content": f"provider echoed {secret}"}]}
    record(ctx, "code_revision", {"reason": secret, "attempts": nested})
    assert secret not in json.dumps(history_payload(ctx.history))
    verdict = _verdict(True, f"echo {secret}", tool_ledger=[nested], trajectory=nested["trajectory"])
    ctx.verdict = verdict
    from src.gen.env_gen.state import verdict_artifact
    raw = {"scenarios": [{**verdict_artifact(verdict), "attempts": [nested]}]}
    published = publication_copy(raw)
    assert secret not in json.dumps(published)
    assert published["scenarios"][0]["tool_ledger"] == []
    assert published["scenarios"][0]["tool_ledger_omitted"] == 1
    assert verdict.tool_ledger[0]["arguments"] == nested["arguments"]


def test_normal_legacy_wires_and_short_secrets_do_not_corrupt_hashes():
    ledger = [{"tool_name": "portal_read", "arguments": '{"id":1}', "result": '{"value":1}'}]
    raw = {"code_sha256": "abcdef123456", "scenarios": [{"decision": True, "code_hash": "abcdef123456",
           "tool_ledger": ledger, "trajectory": [{"role": "assistant", "content": "normal"}]}],
           "attempts": [{"password": "1", "error": "password=1"}]}
    published = publication_copy(raw)
    assert published["code_sha256"] == raw["code_sha256"]
    assert published["scenarios"] == [{**raw["scenarios"][0], "tool_ledger_omitted": 0}]
    assert sanitize({"password": True, "hash": "abcdefTrue123"})["hash"] == "abcdefTrue123"
    assert "history" not in published
    overlap = publication_copy({"code_sha256": "abcdef123456",
        "scenarios": [{"code_hash": "abcdef123456", "default_state_hash": "abcdef999999",
                       "attempts": [{"password": "abcdef", "error": "echo abcdef"}]}]})
    assert overlap["code_sha256"] == "abcdef123456"
    assert overlap["scenarios"][0]["code_hash"] == "abcdef123456"
    assert overlap["scenarios"][0]["default_state_hash"] == "abcdef999999"
    token = "abcdefghijklmn"
    scrubbed = sanitize({"feedback": f"Authorization: Bearer {token}",
                        "arguments": {"Authorization": f"Bearer {token}"}, "error": f"echo {token}"})
    assert token not in json.dumps(scrubbed)
    headers = sanitize({"arguments": {"headers": {"X-API-Key": "header-secret", "x_api_key": "other-secret"}},
                        "error": "echo header-secret and other-secret"})
    assert "header-secret" not in json.dumps(headers)
    assert "other-secret" not in json.dumps(headers)


def test_large_diagnostics_keep_round_metadata_and_bounded_final_scenarios(tmp_path, monkeypatch):
    _, ctx = _env(tmp_path, monkeypatch)
    huge = [{"arguments": {"value": "界" * 10000}, "result": "y" * 10000}] * 200
    for index in range(30):
        ctx.judge_round = index + 1
        record(ctx, "judge", {"decision": index == 29, "feedback": f"Reason {index + 1}. " + "z" * 20000,
                              "checklist_items": [{"id": "S1", "decision": index == 29}],
                              "tool_ledger": huge, "trajectory": huge})
    history = history_payload(ctx.history)
    assert len(json.dumps(history, ensure_ascii=False, indent=2).encode()) <= MAX_HISTORY_BYTES
    assert [event["judge_round"] for event in history["events"]] == list(range(1, 31))
    assert all(event["checklist"][0]["id"] == "S1" for event in history["events"])
    assert all(event["reason"].startswith(f"Reason {index + 1}.") for index, event in enumerate(history["events"]))
    assert any(event["truncated"] for event in history["events"])
    payload = publication_copy({"scenarios": [{"decision": True, "code_hash": "abc", "tool_ledger": huge,
        "trajectory": huge, "attempts": huge, "feedback": "f" * 100000,
        "checklist_items": huge, "check_findings": huge}], "draft_revisions": huge, "reason": "r" * 100000})
    assert len(json.dumps(payload, ensure_ascii=False, indent=2).encode()) <= MAX_DIAGNOSTIC_BYTES
    assert payload["scenarios"][0]["decision"] is True and payload["scenarios"][0]["code_hash"] == "abc"
    assert payload["diagnostics_truncated"] is True
    assert payload["scenarios"][0]["tool_ledger_omitted"] == 200
    assert payload["scenarios"][0]["trajectory"] == []


def test_publication_does_not_treat_contract_schema_names_as_runtime_secrets():
    sketch = {"parameters": {"token": {"type": "string", "description": "API credential"}}}
    raw = {"draft_sketch": sketch, "guidelines": ["Return a string"], "scenarios": [{
        "schema": {"token": "canonical-fixture"}, "tool_ledger": [], "feedback": "Returns a string"}]}
    published = publication_copy(raw)
    assert published["draft_sketch"] == sketch
    assert published["guidelines"] == raw["guidelines"]
    assert published["scenarios"][0]["schema"] == raw["scenarios"][0]["schema"]
    assert published["scenarios"][0]["feedback"] == "Returns a string"


def test_legacy_reader_accepts_identical_old_and_additive_history_payloads(tmp_path, monkeypatch):
    from src.gen.evidence import _admitted_ledger, admitted_handoff_payloads
    env, ctx = _env(tmp_path, monkeypatch)
    source = tmp_path / "Portal.py"
    source.write_text(ctx.code)
    code_hash = sha256_text(ctx.code)
    registry = {"Portal": {"path": str(source), "code_sha256": code_hash}}
    env.config.environment_config_path.write_text(json.dumps(registry))
    path = env.config.judge_folder / "Portal.json"
    ledger = [{"tool_name": "portal_read", "outcome": "success", "arguments": '{"id":1}',
               "result": '{"wire":{"value":1}}'}]
    old = {"scenarios": [{"decision": True, "code_hash": code_hash, "tool_ledger": ledger}]}
    contract = {"producer": "Portal", "recipient": "Receiver", "produce_tool": "read",
                "receive_tool": "accept", "payload_path": ["wire"], "payload": {"value": {"type": "integer"}}}
    for payload in (old, {**old, "history": {"version": 1, "events": []}}):
        path.write_text(json.dumps(publication_copy(payload)))
        assert _admitted_ledger(registry, env.config, "Portal") == (ledger, code_hash)
        assert admitted_handoff_payloads([contract], env.config) == {"receiver_accept": [{"value": 1}]}


def test_default_published_judge_destination_is_git_trackable():
    from src.gen.env_gen.history import publish_path
    destination = "envs_new/judges/Portal.json"
    result = subprocess.run(["git", "check-ignore", "--no-index", destination], capture_output=True, text=True)
    assert result.returncode == 1, result.stdout + result.stderr
    assert publish_path(Path.cwd() / destination) == destination
    reports = subprocess.run(["git", "check-ignore", "--no-index", "reports/judge.json"], capture_output=True, text=True)
    assert reports.returncode == 0
