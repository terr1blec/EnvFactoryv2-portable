"""Draft contracts, bounded Code admission, reached-state replay, and atomic publication."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock
import asyncio
import json

import errno
import hashlib
from pathlib import Path


from src.gen import GenContextManager
from src.gen.artifacts import operation_folder
from src.gen.env_gen import EnvGenConfig, library
from src.tools.tool_validation import ToolValidationError
from src.utils.decorator import ModelOutputError, ModelOutputValidationError
from src.utils.sketch import load_sketches_from_config
import src.gen.env_gen as envgen_module
import pytest

from src.gen.env_gen import (
    EnvGen,
    EnvGenContext,
    EnvGenState,
    _without_tool_docstrings,
)
from src.gen.env_gen.checks import STATE_ROUND_TRIP_PREFIX
from src.gen.env_gen.state import Verdict, validate_judge_output, verdict_artifact
import src.gen.env_gen as module

from tests.test_envgen_checks import BAD_BODY, GOOD_BODY, _manager
from tests.test_envgen_default_state import _FakeContextManager, _FakeToolManager, _env_with


def _generator(tmp_path):
    generator = object.__new__(EnvGen)
    generator.config = EnvGenConfig(
        log_folder=tmp_path / "logs", temp_folder=tmp_path / "temp",
        research_folder=tmp_path / "research", sketch_folder=tmp_path / "sketches",
        tool_folder=tmp_path / "tools", judge_folder=tmp_path / "judges",
        rejected_folder=tmp_path / "rejected", environment_config_path=tmp_path / "envs.json",
    )
    generator.logger = SimpleNamespace(
        logger=SimpleNamespace(info=lambda *_a, **_k: None, warning=lambda *_a, **_k: None, exception=lambda *_a, **_k: None),
        logs={},
    )
    generator.tool_manager = SimpleNamespace(unregister_server=lambda _name: None, filter_tools=lambda _names: [])
    generator.context_manager = GenContextManager()
    generator.code_agent = SimpleNamespace(name="CodeAgent")

    async def dump_log(*_args):
        return ""

    generator.dump_log = dump_log
    return generator




def test_judge_source_compaction_preserves_code_after_a_docstring():
    source = (
        "from src.utils.decorator import tool\nclass Office:\n    @tool\n    def read(self):\n"
        '        """读取记录。"""; return {"value": 1}\n'
    )
    compacted = _without_tool_docstrings(source)
    namespace = {}
    exec(compacted, namespace)
    assert namespace["Office"]().read() == {"value": 1}




def test_a_failed_checker_is_unassessed_instead_of_an_empty_pass():
    def broken_check():
        raise ValueError("checker could not inspect the candidate")

    with pytest.raises(RuntimeError, match="broken_check.*unassessed"):
        asyncio.run(EnvGen._checks(object.__new__(EnvGen), broken_check))


def _code_with_reached_state_replay(tmp_path, *, broken=False):
    env = _generator(tmp_path)
    env.tool_manager = _manager(tmp_path, GOOD_BODY)
    source = (tmp_path / "ClaimsDesk.py").read_text()
    source = source.replace("TOOL_CLASS = ClaimsDesk", '''
    def _current_claim(self, claim_id):
        return self.config.claims.get(claim_id)

    @tool
    def finalize_claim(self, claim_id: str) -> dict:
        """Finalize an existing claim.

        Args:
            claim_id: Existing claim identifier.

        Returns:
            The finalized claim's filing date.
        """
        row = self._current_claim(claim_id)
        if row is None:
            return {"error": "unknown claim"}
        self.config.claim_seq += 1
        return {"filed_on": row.FILING_FIELD}

TOOL_CLASS = ClaimsDesk
'''.replace("FILING_FIELD", "received_at" if broken else "filed_on"))
    context = EnvGenContext(config=env.config, id="repair", env_name="ClaimsDesk", code="old source",
                            code_prev="last judged source", default_state={"obsolete_schema": True},
                            sketch={"tools": [{"name": "finalize_claim", "writes": True}]},
                            verdict=Verdict(tool_ledger=[
                                {"tool_name": "claimsdesk_locate_claim", "arguments": {"acres": 5, "filed_on": "2025-05-01"}},
                                {"tool_name": "claimsdesk_finalize_claim", "arguments": {"claim_id": "clm_1"}},
                            ]))
    context.code_path.write_text(source)
    env._run_stage = AsyncMock(return_value={})
    env._judge_one = AsyncMock(side_effect=AssertionError("repair regression must be checked before Judge"))
    return env, context


@pytest.mark.parametrize("broken", [False, True])
def test_repaired_code_replays_the_previous_judges_reached_states_before_judging(tmp_path, broken):
    env, context = _code_with_reached_state_replay(tmp_path, broken=broken)
    try:
        assert env.tool_manager.register_server(context.env_name, str(context.code_path))
        # Default probes have no claim, so only the prior real call sequence reaches the regression.
        assert module.run_checks(env.tool_manager, context.env_name) == []
        result = asyncio.run(EnvGen.code.__wrapped__(env, context))
        assert result == (EnvGenState.Coding if broken else EnvGenState.Judging)
        if broken:
            assert any("Judge's audit" in f and "finalize_claim" in f and "/claim_seq" in f
                       for f in context.check_findings)
            assert context.check_bounces == 1
            assert "finalize_claim" in env.context_manager.get_prompt(context.id, env.code_agent.name)
        else:
            assert context.check_findings == [] and context.check_bounces == 0
        assert context.code_prev == "last judged source"
        env._judge_one.assert_not_awaited()
    finally:
        env.tool_manager.shutdown()




def test_code_replay_does_not_blame_obsolete_or_malformed_public_calls(tmp_path):
    env, context = _code_with_reached_state_replay(tmp_path)
    context.verdict.tool_ledger = [
        {"tool_name": "claimsdesk_removed_operation", "arguments": {}},
        {"tool_name": "claimsdesk_finalize_claim", "arguments": {"obsolete_argument": "old"}},
        {"tool_name": "claimsdesk_finalize_claim", "arguments": "not JSON"},
    ]
    try:
        assert asyncio.run(EnvGen.code.__wrapped__(env, context)) == EnvGenState.Judging
        assert context.check_findings == []
    finally:
        env.tool_manager.shutdown()


def test_code_replay_keeps_a_revisions_accepted_baseline_findings(tmp_path):
    env, context = _code_with_reached_state_replay(tmp_path, broken=True)
    try:
        assert env.tool_manager.register_server(context.env_name, str(context.code_path))
        context.accepted_findings = module.probe_judge_calls(
            env.tool_manager, context.env_name, env.tool_manager.default_world(context.env_name),
            context.verdict.tool_ledger, module.declared_effects(context.sketch))
        assert context.accepted_findings
        assert asyncio.run(EnvGen.code.__wrapped__(env, context)) == EnvGenState.Judging
        assert context.check_findings == [] and context.check_bounces == 0
    finally:
        env.tool_manager.shutdown()


@pytest.mark.parametrize("failure", [ValueError("replay unavailable"), asyncio.CancelledError()])
def test_code_replay_failure_is_unassessed_or_cancelled(tmp_path, monkeypatch, failure):
    env, context = _code_with_reached_state_replay(tmp_path)

    def fail(*_args):
        raise failure

    monkeypatch.setattr(module, "probe_judge_calls", fail)
    try:
        expected = asyncio.CancelledError if isinstance(failure, asyncio.CancelledError) else RuntimeError
        with pytest.raises(expected, match=None if expected is asyncio.CancelledError else "unassessed"):
            asyncio.run(EnvGen.code.__wrapped__(env, context))
        assert context.check_findings == [] and context.check_bounces == 0
        env._judge_one.assert_not_awaited()
    finally:
        env.tool_manager.shutdown()








def test_repeated_deterministic_findings_block_blanket_judge_pass(tmp_path, monkeypatch):
    env = _generator(tmp_path)
    env.tool_manager = _manager(tmp_path, BAD_BODY)
    try:
        findings = module.run_checks(env.tool_manager, "ClaimsDesk")
        assert any(not finding.startswith(STATE_ROUND_TRIP_PREFIX) for finding in findings)
        context = EnvGenContext(config=env.config, id="repeated-checks", env_name="ClaimsDesk", sketch={})
        context.code_path.write_text((tmp_path / "ClaimsDesk.py").read_text())
        env._run_stage = AsyncMock(return_value={})
        assert asyncio.run(env._check_written_code(context)) == EnvGenState.Coding
        assert context.check_findings == findings
        assert asyncio.run(env._check_written_code(context)) == EnvGenState.Judging
        assert context.check_findings == findings

        env.template = SimpleNamespace(build_system=lambda *_: "audit")
        env.judge_agent = SimpleNamespace(name="JudgeAgent")
        env._judge_one = AsyncMock(return_value=Verdict(decision=True))
        monkeypatch.setattr(module, "probe_judge_calls", lambda *_: [])
        assert asyncio.run(env.judge(context)) == EnvGenState.Coding
        assert context.verdict.decision is False
        assert context.verdict.check_findings == findings
    finally:
        env.tool_manager.shutdown()


@pytest.mark.parametrize("limit", [1, 3])
def test_unresolved_checks_exhaust_existing_judge_budget_without_admission(tmp_path, monkeypatch, limit):
    env = _generator(tmp_path)
    env.tool_manager = _manager(tmp_path, BAD_BODY)
    env.config.max_iterations = 50
    env.config.max_judge_rounds = limit
    env.template = SimpleNamespace(build_system=lambda *_: "audit")
    env.judge_agent = SimpleNamespace(name="JudgeAgent")
    env.code = env._check_written_code
    env._judge_one = AsyncMock(side_effect=lambda *_a, **_k: Verdict(decision=True))
    monkeypatch.setattr(module, "probe_judge_calls", lambda *_: [])
    context = EnvGenContext(config=env.config, id="bounded", env_name="ClaimsDesk", sketch={},
                            state=EnvGenState.Coding)
    context.code_path.write_text((tmp_path / "ClaimsDesk.py").read_text())
    try:
        asyncio.run(env._drive(context))
        assert context.judge_round == limit == env._judge_one.await_count
        assert context.state != EnvGenState.Terminated
        assert context.verdict.check_findings and not context.verdict.decision
        assert all(item["status"] == "unresolved" for item in context.verdict.check_resolutions.values())
    finally:
        env.tool_manager.shutdown()


@pytest.mark.parametrize("waived", [False, True])
def test_deterministic_findings_are_fixed_by_rerun_or_explicitly_waived(tmp_path, monkeypatch, waived):
    env = _generator(tmp_path)
    env.tool_manager = _manager(tmp_path, BAD_BODY)
    try:
        context = EnvGenContext(config=env.config, id="resolution", env_name="ClaimsDesk", sketch={})
        context.code_path.write_text((tmp_path / "ClaimsDesk.py").read_text())
        assert asyncio.run(env._check_written_code(context)) == EnvGenState.Coding
        findings = list(context.check_findings)
        assert findings
        if waived:
            waivers = {finding: "Source review disproves this probe's assumed business precondition."
                       for finding in findings}
        else:
            env.tool_manager.shutdown()
            env.tool_manager = _manager(tmp_path, GOOD_BODY)
            context.code_path.write_text((tmp_path / "ClaimsDesk.py").read_text())
            assert asyncio.run(env._check_written_code(context)) == EnvGenState.Judging
            assert context.check_findings == []
            waivers = {}
        env.template = SimpleNamespace(build_system=lambda *_: "audit")
        env.judge_agent = SimpleNamespace(name="JudgeAgent")
        env._judge_one = AsyncMock(return_value=Verdict(decision=True, check_waivers=waivers))
        monkeypatch.setattr(module, "probe_judge_calls", lambda *_: [])
        assert asyncio.run(env.judge(context)) == EnvGenState.Terminated
        verdict = context.verdict
        assert verdict.check_findings == []
        assert verdict.check_resolutions == {
            finding: ({"status": "waived", "reason": waivers[finding]} if waived else {"status": "fixed"})
            for finding in findings
        }
        artifact = verdict_artifact(verdict)
        assert set(artifact) == {"decision", "feedback", "checklist_items", "tool_ledger", "trajectory",
                                 "code_hash", "default_state_hash", "check_findings"}
        if waived:
            assert all(finding in artifact["feedback"] and reason in artifact["feedback"]
                       for finding, reason in waivers.items())
            context.code_path.write_text(context.code + "\n# changed candidate\n")
            asyncio.run(env._check_written_code(context))
            env._judge_one = AsyncMock(return_value=Verdict(decision=True))
            assert asyncio.run(env.judge(context)) == EnvGenState.Coding
            assert context.verdict.check_findings == findings
            assert all(item == {"status": "unresolved"}
                       for item in context.verdict.check_resolutions.values())
    finally:
        env.tool_manager.shutdown()


@pytest.mark.parametrize("incomplete", [False, True])
def test_partial_waivers_never_clear_other_findings_or_new_replays(monkeypatch, incomplete):
    env = _env_with(_FakeToolManager({"value": 1.0}))
    env.template = SimpleNamespace(build_system=lambda *_: "audit")
    env.judge_agent = SimpleNamespace(name="JudgeAgent")
    env.context_manager = _FakeContextManager()
    env._route_code_revision = lambda *_a, **_k: EnvGenState.Coding
    env.logger = SimpleNamespace(logger=SimpleNamespace(warning=lambda *_a, **_k: None))
    env._judge_one = AsyncMock(return_value=Verdict(
        decision=True, check_waivers={"first": "Exact probe is a false positive because of its precondition."},
        incomplete=incomplete,
    ))
    monkeypatch.setattr(module, "probe_judge_calls", lambda *_: ["new replay", "second"])
    context = SimpleNamespace(id="partial", env_name="Office", code="candidate", sketch={},
                              judge_round=0, guidelines=[], verdict=None, check_findings=["first", "second"])
    assert asyncio.run(env.judge(context)) == EnvGenState.Coding
    resolutions = context.check_resolutions
    assert resolutions["second"] == resolutions["new replay"] == {"status": "unresolved"}
    assert resolutions["first"]["status"] == ("unresolved" if incomplete else "waived")
    if not incomplete:
        assert context.verdict.check_findings == ["second", "new replay"]


@pytest.mark.parametrize("mutates", [False, True])
def test_producer_replay_checks_no_transfer_with_fresh_state_hashes(tmp_path, mutates):
    body = (GOOD_BODY.replace("return self.config.claims[claim_id].model_dump()", 'return {"empty": True}')
            if mutates else 'return {"empty": True}')
    manager = _manager(tmp_path, body)
    contract = {"producer": "ClaimsDesk", "produce_tool": "locate_claim", "payload_path": [],
                "payload": {"claim_id": "clm_1"}, "no_transfer": {"empty": True}}
    ledger = [{"tool_name": "claimsdesk_locate_claim", "arguments": {"acres": 1, "filed_on": "2025-06-01"},
               "outcome": "success", "result": '{"empty": true}',
               "before_state_hash": "old", "after_state_hash": "old"}]
    try:
        findings = module.probe_judge_calls(manager, "ClaimsDesk", manager.default_world("ClaimsDesk"),
                                             ledger, {}, (contract,))
        assert any("no_transfer result requires unchanged producer state" in finding
                   for finding in findings) is mutates
    finally:
        manager.shutdown()


@pytest.mark.parametrize("repair", ["unchanged", "fixed", "obsolete"])
def test_producer_wire_finding_requires_its_actual_payload_check_on_replay(tmp_path, repair):
    env = _generator(tmp_path)
    env.tool_manager = _manager(tmp_path, GOOD_BODY)
    contract = {"producer": "ClaimsDesk", "recipient": "Peer", "produce_tool": "locate_claim",
                "payload_path": [], "payload": {"claim_id": "clm_1"}}
    env.config.handoff_contracts = (contract,)
    args = {"acres": 1, "filed_on": "2025-06-01"}
    env.tool_manager.get_or_create_client("ClaimsDesk-wire-proof", {})
    result = env.tool_manager.call_tool("ClaimsDesk-wire-proof", "claimsdesk_locate_claim", args)
    env.tool_manager.close_client("ClaimsDesk-wire-proof")
    ledger = [{"tool_name": "claimsdesk_locate_claim", "arguments": args,
               "outcome": "success", "result": result}]
    finding, = module.check_producer_output("ClaimsDesk", (contract,), ledger[0], 0)
    context = EnvGenContext(config=env.config, id="wire-replay", env_name="ClaimsDesk", sketch={},
                            check_replay_ledgers=[ledger],
                            check_resolutions={finding: {"status": "unresolved"}})
    source = (tmp_path / "ClaimsDesk.py").read_text()
    if repair == "fixed":
        source = source.replace("return self.config.claims[claim_id].model_dump()",
                                'return {"claim_id": claim_id}', 1)
    elif repair == "obsolete":
        source = source.replace("def locate_claim(", "def file_claim(")
    context.code_path.write_text(source)
    try:
        state = asyncio.run(env._check_written_code(context))
        if repair == "fixed":
            assert state == EnvGenState.Judging
            assert context.check_findings == []
            assert context.check_resolutions[finding] == {"status": "fixed"}
        else:
            assert state == EnvGenState.Coding
            assert finding in context.check_findings
            assert context.check_resolutions[finding] == {"status": "unresolved"}
    finally:
        env.tool_manager.shutdown()


def test_replay_witness_survives_draft_reset_until_code_rerun_proves_fixed(tmp_path, monkeypatch):
    env, context = _code_with_reached_state_replay(tmp_path, broken=True)
    ledger = deepcopy(context.verdict.tool_ledger)
    context.check_replay_ledgers = [ledger]
    context.verdict = None
    context.check_findings = []
    context.check_resolutions = {"prior replay": {"status": "unresolved"}}
    try:
        assert asyncio.run(env._check_written_code(context)) == EnvGenState.Coding
        replay_findings = list(context.check_findings)
        assert any("finalize_claim" in finding for finding in replay_findings)
        assert context.check_replay_ledgers == [ledger]
        source = context.code_path.read_text().replace("return {\"filed_on\": row.received_at}",
                                                       "return {\"filed_on\": row.filed_on}")
        context.code_path.write_text(source)
        assert asyncio.run(env._check_written_code(context)) == EnvGenState.Judging
        assert context.check_findings == []
        assert all(context.check_resolutions[finding] == {"status": "fixed"} for finding in replay_findings)
    finally:
        env.tool_manager.shutdown()


def test_judge_cannot_clear_current_schema_findings_by_avoiding_the_boundary(monkeypatch):
    env = _env_with(_FakeToolManager({"value": 1.0}))
    env.template = SimpleNamespace(build_system=lambda *_: "audit")
    env.judge_agent = SimpleNamespace(name="JudgeAgent")
    env.context_manager = _FakeContextManager()
    env._route_code_revision = lambda *_a, **_k: EnvGenState.Coding
    monkeypatch.setattr(module, "probe_judge_calls", lambda *_: [])

    async def positive_judge(*_args, **_kwargs):
        return Verdict(decision=True)

    env._judge_one = positive_judge
    finding = STATE_ROUND_TRIP_PREFIX + " record_hours(0.01) invalidates the saved state"
    context = SimpleNamespace(id="audit", env_name="Office", code="candidate", sketch={},
        judge_round=0, guidelines=[], verdict=None, strict_checks=False, check_findings=[finding])
    assert asyncio.run(env.judge(context)) == EnvGenState.Coding
    assert context.verdict.decision is False and finding in context.verdict.check_findings
    # Code recomputes findings after a repair; resolved defects must not poison the next audit.
    context.check_findings = []
    context.check_resolutions = {finding: {"status": "fixed"}}
    assert asyncio.run(env.judge(context)) == EnvGenState.Terminated


def _draft_packet():
    return {
        "name": "Portal", "entities": [], "tools": [{
            "name": "record_lot", "writes": True,
            "behavior": "Optional lot_code is opaque and unique. Contrast: two different codes succeed; reusing one refuses.",
            "parameters": [
                {"name": "batch_id", "type": "integer", "required": True},
                {"name": "lot_code", "type": "string", "required": False, "nullable": True, "default": None},
            ],
            "outputs": [{"label": "success", "return": {"lot_code": "Batch A"}}],
        }],
    }


def _draft_env(tmp_path, packet, guidelines):
    env = _generator(tmp_path)
    env.draft_agent = SimpleNamespace(name="DraftAgent")
    env._run_stage = AsyncMock(return_value={"sketch": packet, **guidelines})
    context = EnvGenContext(config=env.config, id="draft", research_report="Saved report")
    return env, context


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["valid", "missing_entry", "invalid_wire"])
async def test_interrupted_native_draft_submits_complete_entries(tmp_path, case):
    import litellm
    from agents import Agent
    from agents.tool_context import ToolContext
    from src.utils.agent_tools import save_draft_items

    packet = _draft_packet()
    declaration = deepcopy(packet["tools"][0])
    if case == "invalid_wire":
        declaration["parameters"][0]["type"] = "string"
    wire = {"producer": "Other", "recipient": "Portal", "produce_tool": "send_lot", "receive_tool": "record_lot",
            "payload_path": [], "payload": {"batch_id": 7}}
    outline = {**packet, "tools": ["missing" if case == "missing_entry" else "record_lot"]}
    env, ctx = _draft_env(tmp_path, outline, {"guidelines": ["A held lot remains readable."]})
    env.config.model, env.config.model_family = "deepseek-hpc4", "Native"
    env.config.handoff_contracts = (wire,)
    env.draft_agent = Agent(name="DraftAgent")
    ctx.state = EnvGenState.Drafting
    attempts = 0

    async def stage(context):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            assert ctx.draft_parts is None
            raise litellm.BadGatewayError("Upstream unavailable", model="test", llm_provider="openai")
        assert ctx.draft_parts == {"entities": {}, "tools": {}}
        args = json.dumps({"section": "tools", "items_json": json.dumps([declaration])})
        tool_context = ToolContext(context=ctx, tool_name=save_draft_items.name, tool_call_id="save", tool_arguments=args)
        assert "Saved tools" in await save_draft_items.on_invoke_tool(tool_context, args)
        return await EnvGen.draft.__wrapped__(env, context)

    if case == "valid":
        assert await env._enter(stage, ctx, "DraftAgent") == EnvGenState.Coding
        assert ctx.sketch == packet and ctx.draft_parts is None
    else:
        with pytest.raises(AssertionError, match="Unsaved|wire JSON type"):
            await env._enter(stage, ctx, "DraftAgent")
        assert not ctx.sketch and not ctx.env_name
    assert env._run_stage.call_args.args[0].tools == [save_draft_items]


@pytest.mark.asyncio
@pytest.mark.parametrize("draft_hpc4,code_hpc4", [(True, True), (False, False), (True, False)])
async def test_named_member_uses_parts_from_first_hpc4_request(tmp_path, draft_hpc4, code_hpc4):
    from agents import Agent
    from src.utils.agent_tools import save_draft_items

    packet = _draft_packet()
    env, ctx = _draft_env(tmp_path, packet, {"guidelines": ["retain receipts"]})
    env.config.expected_name, env.config.environment_guidance = "Portal", "Manage lots."
    env.config.model_family = "Native"
    env.config.agent_settings = {stage: {"model": "deepseek-hpc4" if selected else "other"}
                                 for stage, selected in (("draft", draft_hpc4), ("code", code_hpc4))}
    env.draft_agent = Agent(name="DraftAgent")
    assert await EnvGen.draft.__wrapped__(env, ctx) == EnvGenState.Coding
    assert (save_draft_items in env._run_stage.call_args.args[0].tools) == draft_hpc4
    assert ctx.sketch == packet and ctx.draft_parts is None

    async def write_initial(agent, *, build_prompt, **kwargs):
        prompt = build_prompt()
        assert ("first portion" in prompt) == code_hpc4
        assert "Manage lots." in prompt and "record_lot" in prompt and "retain receipts" in prompt
        ctx.code_path.write_text("class Portal:\n    pass\n")
        return {}

    env._run_stage = write_initial
    env._check_written_code = AsyncMock(return_value=EnvGenState.Judging)
    assert await EnvGen.code.__wrapped__(env, ctx) == EnvGenState.Judging
    env._check_written_code.assert_awaited_once_with(ctx)


@pytest.mark.asyncio
async def test_save_draft_items_validates_writes_and_normalizes_date_types(tmp_path):
    from agents.tool_context import ToolContext
    from src.utils.agent_tools import save_draft_items

    packet = _draft_packet()
    env, ctx = _draft_env(tmp_path, packet, {"guidelines": ["retain receipts"]})
    ctx.draft_parts = {"entities": {}, "tools": {}}

    bad_tool = {
        "name": "get_reference_data",
        "parameters": [{"name": "effective_date", "type": "date", "required": True}],
    }
    bad_args = json.dumps({"section": "tools", "items_json": json.dumps([bad_tool])})
    bad_ctx = ToolContext(context=ctx, tool_name=save_draft_items.name, tool_call_id="bad", tool_arguments=bad_args)
    bad_reply = await save_draft_items.on_invoke_tool(bad_ctx, bad_args)
    assert "Invalid tool definition" in bad_reply and "boolean writes" in bad_reply
    assert ctx.draft_parts["tools"] == {}

    good_tool = {**bad_tool, "writes": False}
    good_args = json.dumps({"section": "tools", "items_json": json.dumps([good_tool])})
    good_ctx = ToolContext(context=ctx, tool_name=save_draft_items.name, tool_call_id="good", tool_arguments=good_args)
    good_reply = await save_draft_items.on_invoke_tool(good_ctx, good_args)
    assert "Saved tools: get_reference_data" in good_reply
    assert ctx.draft_parts["tools"]["get_reference_data"]["parameters"][0]["type"] == "string"

    # Draft stage also normalizes date/datetime aliases inline and aggregates missing-writes errors.
    inline_date = deepcopy(packet)
    inline_date["tools"][0]["parameters"].append({"name": "expected_date", "type": "date", "required": False})
    env2, ctx2 = _draft_env(tmp_path, inline_date, {"guidelines": ["retain receipts"]})
    assert await EnvGen.draft.__wrapped__(env2, ctx2) == EnvGenState.Coding
    assert ctx2.sketch["tools"][0]["parameters"][-1]["type"] == "string"

    missing_writes = deepcopy(packet)
    missing_writes["tools"][0].pop("writes")
    missing_writes["tools"].append({"name": "get_catalog", "parameters": []})
    env3, ctx3 = _draft_env(tmp_path, missing_writes, {"guidelines": ["retain receipts"]})
    with pytest.raises(AssertionError, match=r"(?s)record_lot must declare a boolean writes.*get_catalog must declare a boolean writes"):
        await EnvGen.draft.__wrapped__(env3, ctx3)


@pytest.mark.asyncio
@pytest.mark.parametrize("saved_portion", [False, True])
async def test_initial_code_gateway_retry_keeps_the_sketch_and_any_saved_module(tmp_path, saved_portion):
    import litellm

    env, ctx = _draft_env(tmp_path, _draft_packet(), {"guidelines": ["retain receipts"]})
    env.config.model, env.config.model_family = "deepseek-hpc4", "Native"
    ctx.state, ctx.env_name, ctx.sketch, ctx.guidelines = EnvGenState.Coding, "Portal", _draft_packet(), ["retain receipts"]
    if saved_portion:
        ctx.code_path.write_text("class Portal:\n    pass\n")
    seen = []
    async def stage(context):
        prompt = env.context_manager.get_prompt(context.id, env.code_agent.name)
        seen.append(prompt)
        if len(seen) == 1:
            raise litellm.BadGatewayError("Upstream unavailable", model="test", llm_provider="openai")
        return EnvGenState.Judging

    assert await env._enter(stage, ctx, "CodeAgent") == EnvGenState.Judging
    assert seen[0] is None and "record_lot" in seen[1] and "retain receipts" in seen[1]
    assert "existing edit budget" in seen[1] and "all declared operations" in seen[1]
    if saved_portion:
        assert "already on disk" in seen[1] and ctx.code_path.read_text() == "class Portal:\n    pass\n"
    else:
        assert "first portion" in seen[1] and not ctx.code_path.exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("changed", ["", "guidance", "research_target", "judged", "source",
                                    "reused_study", "missing_log", "different_study", "unrelated_run",
                                    "supplied_study", "supplied_other_study", "supplied_other_scope"])
async def test_named_code_outage_revalidates_only_the_matching_settled_draft(tmp_path, changed, monkeypatch):
    from agents import RunContextWrapper
    from src.gen.env_gen.instructions import get_research_agent_instructions
    from src.gen.env_gen.prompts import DRAFT_AGENT_USER_PROMPT, RESEARCH_AGENT_USER_PROMPT
    from src.utils.mapping import AVAILABLE_DOMAINS

    packet = _draft_packet()
    env, ctx = _draft_env(tmp_path, packet, {"guidelines": ["retain receipts"]})
    env.config.expected_name, env.config.environment_guidance = "Portal", "Manage lots."
    env.config.research_guidance = "Review the receipt schema."
    env.config.model, env.config.model_family = "deepseek-hpc4", "Native"
    env.research_agent = SimpleNamespace(name="ResearchAgent")
    ctx.offline_research = True
    folder = env.config.report_folder/"environments"/"Portal"/"interrupted"
    folder.mkdir(parents=True)
    study, trace = folder/"research.md", folder/"agent.json"
    study.write_text("Saved report")
    trace.write_text(json.dumps({"ResearchAgent": [{
        "system": get_research_agent_instructions(RunContextWrapper(context=ctx), env.research_agent),
        "input": RESEARCH_AGENT_USER_PROMPT.format(current_sketches="Earlier catalog", available_domains=", ".join(AVAILABLE_DOMAINS),
                                                  environment_guidance=env.config.environment_guidance)
                 + "\n\nResearch guidance (source targets and questions):\nReview the receipt schema."
    }], "DraftAgent": [{"input": env._with_guidance(DRAFT_AGENT_USER_PROMPT.format(research_report=study.read_text()))}]}))
    report = {"outcome": "aborted", "registered": False, "env_name": "Portal", "requested_name": "Portal",
              "judge_rounds": int(changed=="judged"), "code_sha256": "present" if changed=="source" else "",
              "reason": "BadGatewayError: upstream", "draft_sketch": packet, "guidelines": ["retain receipts"],
              "artifacts": {"research": str(study)}, "agent_log": str(trace)}
    (folder/"judge.json").write_text(json.dumps(report))
    if changed in {"reused_study", "missing_log", "different_study", "unrelated_run"}:
        import os

        prior = json.loads(trace.read_text())
        prior_study, prior_trace = folder/"first.md", folder/"first.json"
        prior_study.write_text("Different report" if changed == "different_study" else study.read_text())
        prior_trace.write_text(json.dumps({"ResearchAgent": prior.pop("ResearchAgent")}))
        trace.write_text(json.dumps(prior))
        first = folder.parent/"first"
        first.mkdir()
        (first/"judge.json").write_text(json.dumps({**report, "run_id": "earlier" if changed=="unrelated_run" else "same",
            "agent_log": str(prior_trace), "artifacts": {"research": str(prior_study)},
            "draft_sketch": {**packet, "tools": []}}))
        (folder/"judge.json").write_text(json.dumps({**report, "run_id": "same"}))
        os.utime(first/"judge.json", (1, 1))
        if changed == "missing_log":
            missing = folder.parent/"before_first"
            missing.mkdir()
            (missing/"judge.json").write_text(json.dumps({**report, "run_id": "same",
                "agent_log": str(missing/"absent.json")}))
            os.utime(missing/"judge.json", (1, 1))
            glob = type(folder).glob
            monkeypatch.setattr(type(folder), "glob", lambda path, pattern: iter(sorted(glob(path, pattern))))
    supplied = changed.startswith("supplied_")
    if supplied:
        log = json.loads(trace.read_text())
        del log["ResearchAgent"]
        trace.write_text(json.dumps(log))
    if changed in {"guidance", "supplied_other_scope"}:
        env.config.environment_guidance += " Changed."
    elif changed == "research_target":
        env.config.research_guidance += " Changed."
    study_input = study.read_text() if supplied else ""
    if supplied:
        env.config.agent_settings["code"] = {"model": "internal"}
    if changed == "supplied_other_study":
        study_input = "another study"
    retry = EnvGenContext(config=env.config, id="second", research_report=study_input, offline_research=supplied)
    env._recover_precode_draft(retry)
    if changed not in {"", "reused_study", "missing_log", "supplied_study"}:
        assert retry.state == EnvGenState.Researching and not retry.saved_draft
        return
    assert retry.state == EnvGenState.Drafting and retry.offline_research and retry.research_report == study.read_text()
    assert await EnvGen.draft.__wrapped__(env, retry) == EnvGenState.Coding
    env._run_stage.assert_not_awaited()
    assert retry.sketch == packet and retry.guidelines == ["retain receipts"]
    assert retry.resumed_draft_from == str(folder/"judge.json")
    assert "first portion" in env.context_manager.get_prompt(retry.id, env.code_agent.name)


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["", "outside_scope", "same_source", "different_guidance", "registered"])
async def test_prepared_named_source_uses_normal_checks_and_no_prior_verdict(tmp_path, change):
    packet = _draft_packet()
    env, ctx = _draft_env(tmp_path, packet, {"guidelines":["retain receipts"]})
    env.config.expected_name, env.config.environment_guidance = "Portal", "Track portal lots."
    env.config.model, env.config.model_family = "deepseek-hpc4", "Native"
    folder = env.config.report_folder/"environments"/"Portal"/"first"
    folder.mkdir(parents=True)
    before, after, study = folder/"before.py", folder/"after.py", folder/"study.md"
    before.write_text("class Portal:\n    def read(self):\n        return {}\n")
    after.write_text(before.read_text() if change=="same_source" else
                     before.read_text().replace("return {}", "return {'id': 1}") +
                     ("\nother = 3\n" if change=="outside_scope" else ""))
    study.write_text("Saved report")
    record = dict(operation_id="first",outcome="judge_round_limit",requested_name="Portal",env_name="Portal",
                  registered=change=="registered",judge_rounds=4,code_sha256=hashlib.sha256(before.read_bytes()).hexdigest(),
                  artifacts={"research":str(study),"source":str(before)},draft_sketch=packet,guidelines=["retain receipts"])
    (folder/"judge.json").write_text(json.dumps(record))
    note = dict(reason="Read the linked lot ID",operation_id="first",initial_time=env.config.expected_initial_time,
                handoffs=list(env.config.handoff_contracts),research_guidance=env.config.research_guidance,
                environment_guidance="Other scope" if change=="different_guidance" else env.config.environment_guidance,
                corrected_source=str(after),changed_definitions=["Portal.read"],offline_research=True)
    (folder/"source_correction.json").write_text(json.dumps(note))
    env._recover_precode_draft(ctx)
    if change:
        assert ctx.prepared_source is None and ctx.correction_from==""
        return
    assert ctx.judge_round==0 and ctx.verdict is None and ctx.prepared_source==after.read_text()
    assert await EnvGen.draft.__wrapped__(env,ctx)==EnvGenState.Coding
    env._check_written_code=AsyncMock(return_value=EnvGenState.Judging)
    assert await EnvGen.code.__wrapped__(env,ctx)==EnvGenState.Judging
    env._run_stage.assert_not_called()
    env._check_written_code.assert_awaited_once_with(ctx)
    assert ctx.code_path.read_text()==after.read_text() and ctx.prepared_source is None


@pytest.mark.asyncio
async def test_exhausted_incomplete_judge_reports_the_current_missing_receipt(tmp_path):
    env = _generator(tmp_path)
    env.logger.logger.error = lambda *_: None
    env.terminate = AsyncMock()
    async def exhaust(ctx):
        ctx.state = EnvGenState.Judging
        ctx.judge_round = 4
        ctx.judge_incomplete = True
        ctx.verdict = SimpleNamespace(feedback="An older fixed filter failed.")
        ctx.judge_attempts = [{"error":"incomplete audit: receipt still needs a full public readback"}]
    env._drive = exhaust
    assert await env.gen() is None
    assert "receipt still needs a full public readback" in env.failure_reason
    assert "older fixed filter" not in env.failure_reason
    assert env.terminate.await_args.kwargs["outcome"]=="judge_round_limit"


@pytest.mark.parametrize("unique_endpoints,repeats,local_tools,accepted", [
    (30, 1, 6, True),
    (30, 1, 7, False),
    (1, 30, 30, False), # Reusing one endpoint on many edges does not inflate headroom.
])
def test_hub_draft_reserves_only_unique_endpoints_and_modest_local_headroom(
    tmp_path, unique_endpoints, repeats, local_tools, accepted,
):
    packet = _draft_packet()
    template = packet["tools"][0]
    packet["tools"] = []
    contracts = []
    for index in range(unique_endpoints):
        tool = deepcopy(template)
        tool["name"] = f"export_lot_{index}"
        packet["tools"].append(tool)
        for recipient in range(repeats):
            contracts.append({"producer": "Portal", "recipient": f"Peer{recipient}",
                "produce_tool": tool["name"], "receive_tool": "receive_lot", "payload_path": [],
                "payload": {"lot_code": "shared"}})
    for index in range(local_tools):
        tool = deepcopy(template)
        tool["name"] = f"local_workflow_{index}"
        packet["tools"].append(tool)
    env, context = _draft_env(tmp_path, packet, {"guidelines": ["Lot identity remains stable."]})
    env.config.handoff_contracts = tuple(contracts)
    if accepted:
        assert asyncio.run(EnvGen.draft.__wrapped__(env, context)) == EnvGenState.Coding
        assert len(context.sketch["tools"]) == unique_endpoints + local_tools
    else:
        with pytest.raises(AssertionError, match="Too many tools"):
            asyncio.run(EnvGen.draft.__wrapped__(env, context))
        assert context.sketch == {}


@pytest.mark.parametrize("parameter_type,default,nullable,accepted", [
    ("integer", "abc", False, False),
    ("integer", True, False, False),
    ("boolean", 1, False, False),
    ("number", "1", False, False),
    ("number", False, False, False),
    ("string", 42, False, False),
    ("array", {}, False, False),
    ("object", [], False, False),
    ("string", None, False, False),
    ("integer", 1, False, True),
    ("integer", 1.0, False, True),
    ("boolean", False, False, True),
    ("number", 1.5, False, True),
    ("string", "opaque code", False, True),
    ("array", [1], False, True),
    ("object", {"id": 1}, False, True),
    ("string", None, True, True),
])
def test_draft_defaults_match_declared_types_before_contract_installation(
    tmp_path, parameter_type, default, nullable, accepted,
):
    packet = _draft_packet()
    packet["tools"][0]["parameters"][1].update(
        type=parameter_type, default=default, nullable=nullable,
    )
    guidelines = ["Lot identity remains stable through correction."]
    env, context = _draft_env(tmp_path, packet, {"guidelines": guidelines})
    previous = {"name": "Previous", "tools": []}
    context.env_name, context.sketch, context.guidelines = "Previous", deepcopy(previous), ["Previous rule."]
    if accepted:
        assert asyncio.run(EnvGen.draft.__wrapped__(env, context)) == EnvGenState.Coding
        assert context.env_name == "Portal" and context.sketch == packet
        assert context.guidelines == guidelines
    else:
        with pytest.raises(AssertionError):
            asyncio.run(EnvGen.draft.__wrapped__(env, context))
        assert context.env_name == "Previous" and context.sketch == previous
        assert context.guidelines == ["Previous rule."]


@pytest.mark.parametrize("mutation, message", [
    (lambda t: t.pop("writes"), "boolean writes"),
    (lambda t: t.update(writes="false"), "boolean writes"),
    (lambda t: t["parameters"][0].pop("required"), "boolean required"),
    (lambda t: t["parameters"][0].update(required=1), "boolean required"),
    (lambda t: t["parameters"][0].update(default=None), "required; omit default"),
    (lambda t: t["parameters"][1].update(nullable="true"), "nullable must be boolean"),
    (lambda t: t["parameters"][1].update(type="float"), "JSON Schema type"),
    (lambda t: t["parameters"][1].update(type=["string", "null"]), "JSON Schema type"),
    (lambda t: t["parameters"][1].update(type={"type": "string"}), "JSON Schema type"),
    (lambda t: t["parameters"].append(deepcopy(t["parameters"][0])), "names must be unique"),
])
def test_ambiguous_new_draft_contract_requires_correction(tmp_path, mutation, message):
    packet = _draft_packet()
    mutation(packet["tools"][0])
    env, context = _draft_env(tmp_path, packet, {"guidelines": ["Batch and lot linkage persists."]})
    with pytest.raises(AssertionError, match=message):
        asyncio.run(EnvGen.draft.__wrapped__(env, context))


@pytest.mark.parametrize("guidelines", [{}, {"guidelines": []}, {"guidelines": None}])
def test_guidelines_cannot_silently_disappear(tmp_path, guidelines):
    env, context = _draft_env(tmp_path, _draft_packet(), guidelines)
    with pytest.raises(AssertionError, match="<guidelines>"):
        asyncio.run(EnvGen.draft.__wrapped__(env, context))
    assert not context.sketch and not context.env_name and not context.guidelines






@pytest.mark.parametrize("mutation, message", [
    (lambda s: s.pop("name"), "sketch name"),
    (lambda s: s.update(name="Bad_Name"), "sketch name"),
    (lambda s: s.update(name=None), "sketch name"),
    (lambda s: s.update(name="../Escape"), "sketch name"),
    (lambda s: s.update(name="Clock"), "reserved for a host-provided environment"),
    (lambda s: s.update(name="Author"), "reserved for a host-provided environment"),
    (lambda s: s.update(name="clock"), "reserved for a host-provided environment"),
    (lambda s: s.update(tools=[]), "tools must be a non-empty JSON array"),
    (lambda s: s.update(tools=None), "tools must be a non-empty JSON array"),
    (lambda s: s.update(tools={"name": "get_case"}), "tools must be a non-empty JSON array"),
    (lambda s: s["tools"][0].update(outputs="not an array"), "outputs must be an array"),
    (lambda s: s.update(entities="not an array"), "entities must be a JSON array"),
    (lambda s: s.update(entities=[{"name": "Lot"}, {"name": "Lot"}]), "unique"),
])
def test_invalid_draft_is_retryable_and_never_replaces_the_accepted_context(tmp_path, mutation, message):
    packet = _draft_packet()
    mutation(packet)
    env, context = _draft_env(tmp_path, packet, {"guidelines": ["New rule."]})
    previous = {"name": "Previous", "entities": [], "tools": []}
    context.env_name, context.sketch, context.guidelines = "Previous", deepcopy(previous), ["Previous rule."]
    with pytest.raises(AssertionError, match=message):
        asyncio.run(EnvGen.draft.__wrapped__(env, context))
    assert context.env_name == "Previous" and context.sketch == previous
    assert context.guidelines == ["Previous rule."]


@pytest.mark.parametrize("decision,target", [
    (True, "draft"), (True, "code"), (False, "research"), (False, None), (False, ["draft"]),
])
def test_judge_repair_target_only_names_a_failed_code_or_draft_item(decision, target):
    item = {"id": "S1", "decision": decision, "evidence": "A source finding.", "target": target}
    if not decision:
        item["feedback"] = "Keep the submitted reason readable."
    with pytest.raises(ValueError, match="target is only allowed on FAIL"):
        validate_judge_output({"results": [item]}, ["S1"])


@pytest.mark.parametrize("target", [None, "code", "draft"])
def test_judge_defaults_repairs_to_code_and_preserves_an_explicit_draft_target(target):
    item = {"id": "S1", "decision": False, "evidence": "Reason is write-only.", "feedback": "Provide a readback."}
    if target is not None:
        item["target"] = target
    items, passed, feedback = validate_judge_output({"results": [item]}, ["S1"])
    assert not passed and "Provide a readback." in feedback
    assert items["S1"].get("target") == ("draft" if target == "draft" else None)


def _judge_draft_defect(tmp_path, monkeypatch):
    env = _generator(tmp_path)
    env.draft_agent = SimpleNamespace(name="DraftAgent")
    env.judge_agent = SimpleNamespace(name="JudgeAgent")
    env.template = SimpleNamespace(build_system=lambda *_: "audit")
    env.tool_manager = _FakeToolManager({"current_time": "2026-01-01T00:00:00Z"})
    monkeypatch.setattr(module, "probe_judge_calls", lambda *_: ["rejected write changed /sequence"])
    verdict = Verdict(feedback="[S1] Add a correction path.\n[L4] Preserve the computed total.", items={
        "S1": {"id": "S1", "decision": False, "target": "draft", "feedback": "Add a correction path."},
        "L4": {"id": "L4", "decision": False, "feedback": "Preserve the computed total."},
    })
    env._judge_one = AsyncMock(return_value=verdict)
    context = EnvGenContext(config=env.config, id="draft-repair", env_name="Portal", code="candidate",
                            sketch=_draft_packet(), research_report="Saved Research.")
    return env, context


def test_judge_contract_defect_reuses_draft_with_all_failure_feedback(tmp_path, monkeypatch):
    env, context = _judge_draft_defect(tmp_path, monkeypatch)
    env.context_manager.set_prompt(context.id, env.draft_agent.name, "stale Draft retry")
    assert asyncio.run(env.judge(context)) == EnvGenState.Drafting
    assert "Add a correction path" in context.draft_feedback
    assert "Preserve the computed total" in context.draft_feedback
    assert "[Check] rejected write changed /sequence" in context.draft_feedback
    assert env.context_manager.get_prompt(context.id, env.draft_agent.name) is None
    assert context.judge_round == 1 and context.verdict.items["S1"]["target"] == "draft"




@pytest.mark.parametrize("restriction", ["revision_instruction", "frozen_contract", "scope", "revision_only"])
def test_a_scoped_published_revision_never_redrafts(tmp_path, monkeypatch, restriction):
    env, context = _judge_draft_defect(tmp_path, monkeypatch)
    if restriction == "revision_only":
        env.revision_only = True
    else:
        setattr(context, restriction, "Repair only get_case" if restriction == "revision_instruction" else {})
    routed = []
    env._route_code_revision = lambda _ctx, feedback, **_kwargs: routed.append(feedback) or EnvGenState.Coding
    assert asyncio.run(env.judge(context)) == EnvGenState.Coding
    assert routed and "Add a correction path" in routed[0]
    assert context.draft_feedback == "" and context.draft_revisions == []


@pytest.mark.asyncio
async def test_draft_feedback_runs_one_revision_then_a_fresh_audit_without_research(tmp_path, monkeypatch):
    env, context = _judge_draft_defect(tmp_path, monkeypatch)
    monkeypatch.setattr(module, "probe_judge_calls", lambda *_: [])
    revised = deepcopy(context.sketch)
    revised["tools"][0]["behavior"] += " Recorded lot codes remain available through the existing read."
    stages = []
    verdicts = [env._judge_one.return_value, Verdict(decision=True)]

    async def judge_one(*_args, **_kwargs):
        stages.append("judge")
        return verdicts.pop(0)

    async def draft_stage(*_args, **kwargs):
        stages.append("draft")
        return {"sketch": revised, "guidelines": ["Lot identity remains stable through correction."]}

    async def code(ctx):
        stages.append("code")
        assert ctx.sketch == revised and ctx.verdict is None
        return EnvGenState.Judging

    env._judge_one, env._run_stage, env.code = judge_one, draft_stage, code
    env.research_agent = SimpleNamespace(name="ResearchAgent")
    env.research = AsyncMock(side_effect=AssertionError("saved Research must be reused"))
    context.state = EnvGenState.Judging
    await env._drive(context)
    assert stages == ["judge", "draft", "code", "judge"]
    assert context.state == EnvGenState.Terminated and context.judge_round == 2
    env.research.assert_not_called()


@pytest.mark.parametrize("invalid", ["name", "guidelines", "unchanged"])
def test_a_failed_draft_revision_preserves_the_last_contract_and_evidence(tmp_path, invalid):
    original = _draft_packet()
    revised = deepcopy(original)
    revised["tools"][0]["behavior"] += " A later read retains the lot code."
    guidelines = ["Lot codes remain readable after recording."]
    if invalid == "name":
        revised["name"] = "Different"
    elif invalid == "guidelines":
        guidelines = []
    else:
        revised, guidelines = original, ["Original rule."]
    env, context = _draft_env(tmp_path, revised, {"guidelines": guidelines})
    previous_verdict = Verdict(feedback="Add a readback.")
    context.env_name, context.sketch, context.guidelines = "Portal", deepcopy(original), ["Original rule."]
    context.draft_feedback, context.verdict = "Add a readback.", previous_verdict
    with pytest.raises(AssertionError):
        asyncio.run(EnvGen.draft.__wrapped__(env, context))
    assert context.sketch == original and context.guidelines == ["Original rule."]
    assert context.verdict is previous_verdict and context.draft_feedback == "Add a readback."
    assert context.draft_revisions == []


@pytest.mark.asyncio
async def test_a_valid_draft_revision_refreshes_code_and_audit_without_new_budget(tmp_path):
    original = _draft_packet()
    revised = deepcopy(original)
    revised["tools"][0]["behavior"] += " A later read retains the lot code."
    guidelines = ["Lot codes remain readable after recording."]
    env, context = _draft_env(tmp_path, revised, {"guidelines": guidelines})
    feedback = "[S1] Add a readback.\n[L4] Preserve the computed total."
    context.env_name, context.sketch, context.guidelines = "Portal", deepcopy(original), ["Original rule."]
    context.code, context.code_prev = "current candidate", "previous candidate"
    context.draft_feedback, context.verdict = feedback, Verdict(feedback=feedback)
    context.check_findings, context.check_bounces = ["old finding"], 2
    context.check_resolutions = {"old finding": {"status": "unresolved"}}
    context.check_replay_ledgers = [[{"tool_name": "portal_read", "arguments": {}}]]
    context.iterations, context.judge_round = 5, 2
    env.context_manager.set_prompt(context.id, env.code_agent.name, "stale Code prompt")
    draft_prompts = []

    async def draft_stage(*_args, **kwargs):
        draft_prompts.append(kwargs["build_prompt"]())
        return {"sketch": revised, "guidelines": guidelines}

    env._run_stage = draft_stage

    assert await EnvGen.draft.__wrapped__(env, context) == EnvGenState.Coding
    draft_prompt = draft_prompts[0]
    assert "Saved report" in draft_prompt and feedback in draft_prompt
    assert '"Original rule."' in draft_prompt and '"name": "Portal"' in draft_prompt
    code_prompt = env.context_manager.get_prompt(context.id, env.code_agent.name)
    assert feedback in code_prompt and "current candidate" in code_prompt
    assert "A later read retains the lot code." in code_prompt and "stale Code prompt" not in code_prompt
    assert context.sketch == revised and context.guidelines == guidelines
    assert context.verdict is None and context.code_prev == "" and context.check_findings == []
    assert context.draft_feedback == "" and context.check_bounces == 0
    assert context.check_resolutions == {"old finding": {"status": "unresolved"}}
    assert context.check_replay_ledgers == [[{"tool_name": "portal_read", "arguments": {}}]]
    assert context.iterations == 5 and context.judge_round == 2
    history = context.draft_revisions
    assert history[0]["original"] == {"sketch": original, "guidelines": ["Original rule."]}
    assert history[0]["judge_round"] == 2 and "A later read retains" in history[0]["diff"]

    await env.terminate(context, success=False, outcome="aborted", reason="test audit retention")
    artifact = json.loads(next(env.config.rejected_folder.glob("*.judge.json")).read_text())
    assert artifact["draft_revisions"] == history and artifact["draft_sketch"] == revised


def _draft_handoff(*, receiver=False, path=(), payload=None):
    return {"producer": "Peer" if receiver else "Portal", "recipient": "Portal" if receiver else "Peer",
            "produce_tool": "export_lot" if receiver else "record_lot",
            "receive_tool": "record_lot" if receiver else "receive_lot", "payload_path": list(path),
            "payload": payload if payload is not None else {"lot_code": "shared example"}}


@pytest.mark.parametrize("change", ["valid", "tool", "argument", "path"])
def test_draft_checks_the_readback_promised_to_callers(tmp_path, change):
    packet = _draft_packet()
    packet["tools"].append({"name": "get_bill", "writes": False,
        "parameters": [{"name": "bill_id", "type": "string", "required": True}],
        "outputs": [{"label": "found", "return": {"bill": {"outstanding": 5}}}]})
    env, ctx = _draft_env(tmp_path, packet, {"guidelines": ["Read back the outstanding balance."]})
    env.config.public_operations = {"get_bill": {"inputs": ["bill_id"], "returns": [["bill", "outstanding"]]}}
    getter = packet["tools"][-1]
    if change == "tool":
        packet["tools"].pop()
    elif change == "argument":
        getter["parameters"][0]["name"] = "invoice_id"
    elif change == "path":
        getter["outputs"][0]["return"] = {"outstanding": 5}
    if change == "valid":
        assert asyncio.run(EnvGen.draft.__wrapped__(env, ctx)) == EnvGenState.Coding
    else:
        with pytest.raises(AssertionError, match="get_bill"):
            asyncio.run(EnvGen.draft.__wrapped__(env, ctx))


def test_draft_returns_all_missing_public_operations_in_one_retry():
    operations = {name: {"inputs": [], "returns": []} for name in ("export_object_record", "revise_attribution")}
    with pytest.raises(AssertionError) as rejected:
        EnvGen._validate_draft_handoffs({"name": "CollectionCatalog", "tools": []}, (), operations=operations)
    assert all(name in str(rejected.value) for name in operations)


def test_prefixed_draft_and_publication_use_one_method_name(tmp_path):
    from src.gen.env_gen import _published_sketch
    packet = _draft_packet()
    packet["tools"][0]["name"] = "portal_record_lot"
    env, ctx = _draft_env(tmp_path, packet, {"guidelines": ["Read the stored lot code."]})
    env.config.public_operations = {"record_lot": {"inputs": ["lot_code"], "returns": [["lot_code"]]}}
    assert asyncio.run(EnvGen.draft.__wrapped__(env, ctx)) == EnvGenState.Coding
    assert ctx.sketch["tools"][0]["name"] == "record_lot"
    legacy = {**ctx.sketch, "tools": [{**ctx.sketch["tools"][0], "name": "portal_record_lot"}]}
    published = _published_sketch(legacy, [{"function": {"name": "portal_record_lot"}}])
    assert published["tools"][0]["outputs"] == ctx.sketch["tools"][0]["outputs"]
    assert published["tools"][0]["name"] == "record_lot"


@pytest.mark.parametrize("body,accepted", [
    ({"revision": {"source_request": {"id": "x", "requested_at": "y"}}}, True),
    ({"revision": {"id": "x", "applied_at": "y"}}, False),
    ({"rows": [{"id": "x"}, {"requested_at": "y"}]}, False),
    ({"error": "refused", "record": {"id": "x", "requested_at": "y"}}, False),
])
def test_receiving_draft_can_read_back_the_original_request(body, accepted):
    wire = {"id": "A", "requested_at": "B"}
    edge = {**_draft_handoff(receiver=True, payload=wire), "duplicate": {"mode": "reject"}}
    sketch = {"name": "Portal", "tools": [
        {"name": "record_lot", "writes": True,
         "parameters": [{"name": key, "type": "string", "required": True} for key in wire]},
        {"name": "lookup", "writes": False, "outputs": [{"return": body}]},
    ]}
    if accepted:
        EnvGen._validate_draft_handoffs(sketch, (edge,))
    else:
        with pytest.raises(AssertionError, match="requested_at"):
            EnvGen._validate_draft_handoffs(sketch, (edge,))


def test_author_case_runs_saved_candidate_in_fresh_private_world(tmp_path):
    from src.gen.env_gen.validation import try_member_case
    from tests.test_ecosystem_handoffs import NATIVE_SOURCE
    source = NATIVE_SOURCE.encode()
    path = tmp_path / "Producer.py"
    path.write_bytes(source)
    calls = [{"tool": "producer_emit", "arguments": {"quantity": 3}}]
    checks = [{"target": "result", "call": 0, "path": ["value"], "equals": 6}]
    first = try_member_case("Producer", path, source, calls, checks)
    assert first["passed"] and try_member_case("Producer", path, source, calls, checks) == first
    checks[0]["equals"] = 8
    failed = try_member_case("Producer", path, source, calls, checks)
    assert failed["observed"] == 6 and failed["expected"] == 8 and failed["tool"] == "producer_emit"
    failed = try_member_case("Producer", path, source, [{"tool": "Producer.producer_emit", "arguments": {}}], checks)
    assert failed["passed"] is False and failed["call"] == 0 and "producer_emit" in failed["public_tools"]
    with pytest.raises(ValueError, match="public"):
        try_member_case("Producer", path, source, [{"tool":"author_apply_changes","arguments":{}}], checks)


@pytest.mark.asyncio
async def test_author_case_budget_survives_code_rounds_and_parallel_calls(tmp_path):
    from agents.tool_context import ToolContext
    from src.utils.agent_tools import run_member_case
    from tests.test_ecosystem_handoffs import NATIVE_SOURCE
    env = _generator(tmp_path)
    ctx = EnvGenContext(config=env.config, env_name="Producer", id="budget")
    args = json.dumps({"calls": [{"tool": "producer_emit", "arguments": {"quantity": 2}}],
                       "assertions": [{"target": "result", "call": 0, "path": ["value"], "equals": 4}]})
    tool_ctx = ToolContext(context=ctx, tool_name=run_member_case.name, tool_call_id="case", tool_arguments=args)
    missing = json.loads(await run_member_case.on_invoke_tool(tool_ctx, args))
    assert "failed" in missing["error"] and missing["runs_left"] == 1  # 尚未写源码也要扣一次。
    ctx.code_path.write_text(NATIVE_SOURCE)
    ctx.tool_calls.clear()
    a, b = await asyncio.gather(*(run_member_case.on_invoke_tool(tool_ctx, args) for _ in range(2)))
    assert any('"passed": true' in response and '"runs_left": 0' in response for response in (a, b))
    assert any("budget is spent" in response for response in (a, b))
    assert ctx.member_cases_used == 2


@pytest.mark.parametrize("path,body,label", [
    ((), {"lot_code": "a fresh producer value"}, "success"),
    ((), {"lot_code": 17}, "published"), # Values are not constrained by the opening example.
    (("result", "payload"), {"status": 200, "result": {"payload": {"lot_code": "new"}}, "audit": "local"}, "sent"),
])
def test_draft_handoff_preserves_declared_root_or_explicit_envelope(tmp_path, path, body, label):
    packet = _draft_packet()
    packet["tools"][0]["outputs"] = [{"label": label, "return": body},
                                      {"label": "refusal", "return": {"error": {"code": "NOT_READY"}}}]
    env, context = _draft_env(tmp_path, packet, {"guidelines": ["Only current lots may be exported."]})
    env.config.handoff_contracts = (_draft_handoff(path=path),)
    assert asyncio.run(EnvGen.draft.__wrapped__(env, context)) == EnvGenState.Coding
    assert context.sketch is packet


@pytest.mark.parametrize("variant", ["both", "empty_only", "undeclared_empty"])
def test_draft_no_transfer_does_not_replace_a_real_producer_example(variant):
    empty = {"status": "no_matches", "batch": None}
    edge = {**_draft_handoff(path=("batch",)), "no_transfer": empty}
    packet = _draft_packet()
    bodies = [empty]
    if variant != "empty_only":
        bodies.append({"status": "ok", "batch": edge["payload"]})
    if variant == "undeclared_empty":
        del edge["no_transfer"]
    packet["tools"][0]["outputs"] = [{"label": "success", "return": body} for body in bodies]
    if variant == "both":
        EnvGen._validate_draft_handoffs(packet, [edge])
    else:
        with pytest.raises(AssertionError, match="Shared producer"):
            EnvGen._validate_draft_handoffs(packet, [edge])


def test_draft_handoff_accepts_optional_receiver_metadata_without_requiring_it(tmp_path):
    packet = _draft_packet()
    packet["tools"][0]["parameters"].append({"name": "local_note", "type": "string",
                                           "required": False, "default": ""})
    contract = _draft_handoff(receiver=True, payload={"batch_id": 4, "lot_code": "opening"})
    env, context = _draft_env(tmp_path, packet, {"guidelines": ["Imported values retain their source identity."]})
    env.config.handoff_contracts = (contract,)
    assert asyncio.run(EnvGen.draft.__wrapped__(env, context)) == EnvGenState.Coding


@pytest.mark.parametrize("value,parameter_type,nullable,required,accepted", [
    (None, "string", True, True, True),
    (None, "object", True, False, True),
    (None, "string", None, True, False),
    (None, "string", False, False, False),
    (1, "integer", None, True, True),
    (1.0, "integer", None, True, True),
    (1, "number", None, True, True),
    (1.0, "number", None, True, True),
    (1.5, "integer", None, True, False),
    (True, "integer", None, True, False),
    (False, "number", None, True, False),
    (False, "boolean", None, True, True),
    (1, "boolean", None, True, False),
    ("1", "integer", None, True, False),
    (1, "string", None, True, False),
    ("fresh identifier", "string", None, True, True),
    ([{"nested": None}], "array", None, True, True),
    ({"nested": [None]}, "object", None, True, True),
    ({}, "array", None, True, False),
    ([], "object", None, True, False),
])
def test_shared_receiver_accepts_the_literal_json_type_without_coercion(
    tmp_path, value, parameter_type, nullable, required, accepted,
):
    packet = _draft_packet()
    parameter = {"name": "value", "type": parameter_type, "required": required}
    if nullable is not None:
        parameter["nullable"] = nullable
    packet["tools"][0]["parameters"] = [parameter]
    env, context = _draft_env(tmp_path, packet, {"guidelines": ["Imported values retain their wire types."]})
    env.config.handoff_contracts = (_draft_handoff(receiver=True, payload={"value": value}),)
    if accepted:
        assert asyncio.run(EnvGen.draft.__wrapped__(env, context)) == EnvGenState.Coding
    else:
        with pytest.raises(AssertionError, match="literal wire JSON type"):
            asyncio.run(EnvGen.draft.__wrapped__(env, context))
        assert context.sketch == {} and context.env_name == ""


def test_payload_is_valid_as_a_receiver_parameter_when_it_is_the_actual_wire_key(tmp_path):
    packet = _draft_packet()
    packet["tools"][0]["parameters"] = [{"name": "payload", "type": "object", "required": True}]
    env, context = _draft_env(tmp_path, packet, {"guidelines": ["The imported wire object remains readable."]})
    env.config.handoff_contracts = (_draft_handoff(receiver=True, payload={"payload": {"lot_code": "opening"}}),)
    assert asyncio.run(EnvGen.draft.__wrapped__(env, context)) == EnvGenState.Coding


@pytest.mark.parametrize("defect", [
    "missing_producer", "missing_receiver", "receiver_wrapper", "extra_required_receiver",
    "unagreed_producer_wrapper", "wrong_declared_path", "missing_wire_key", "extra_wire_key",
    "no_structured_sample", "one_good_one_bad_sample", "one_good_one_array_sample", "one_good_one_null_sample",
])
def test_invalid_draft_handoff_never_installs_a_contract_or_erases_its_previous_evidence(tmp_path, defect):
    previous = _draft_packet()
    candidate = deepcopy(previous)
    contract = _draft_handoff()
    tool = candidate["tools"][0]
    if defect == "missing_producer":
        contract["produce_tool"] = "absent_export"
    elif defect == "missing_receiver":
        contract = _draft_handoff(receiver=True)
        contract["receive_tool"] = "absent_receive"
    elif defect == "receiver_wrapper":
        contract = _draft_handoff(receiver=True)
        tool["parameters"] = [{"name": "payload", "type": "object", "required": True}]
    elif defect == "extra_required_receiver":
        contract = _draft_handoff(receiver=True)
        # batch_id is required by the tool but is not a wire field.
    elif defect == "unagreed_producer_wrapper":
        tool["outputs"][0]["return"] = {"payload": {"lot_code": "new"}}
    elif defect == "wrong_declared_path":
        contract["payload_path"] = ["wire"]
    elif defect == "missing_wire_key":
        contract["payload"]["source_id"] = "source-1"
    elif defect == "extra_wire_key":
        tool["outputs"][0]["return"]["local_audit"] = 1
    elif defect == "no_structured_sample":
        tool["outputs"] = [{"label": "success", "return": "The outgoing wire payload."}]
    elif defect == "one_good_one_bad_sample":
        tool["outputs"].append({"label": "published correction", "return": {"payload": {"lot_code": "new"}}})
    elif defect == "one_good_one_array_sample":
        tool["outputs"].append({"label": "success", "return": [{"lot_code": "new"}]})
    else:
        tool["outputs"].append({"label": "success", "return": None})
    env, context = _draft_env(tmp_path, candidate, {"guidelines": ["Revised rule."]})
    env.config.handoff_contracts = (contract,)
    old_verdict = Verdict(decision=False, feedback="Keep the original evidence.")
    context.env_name, context.sketch, context.guidelines = "Portal", deepcopy(previous), ["Original rule."]
    context.verdict, context.draft_feedback = old_verdict, "Fix the shared interface."
    context.code_prev, context.check_findings, context.judge_round = "old source", ["old finding"], 2
    with pytest.raises(AssertionError, match="Shared (handoff|receiver|producer)"):
        asyncio.run(EnvGen.draft.__wrapped__(env, context))
    assert context.env_name == "Portal" and context.sketch == previous
    assert context.guidelines == ["Original rule."] and context.verdict is old_verdict
    assert context.draft_feedback == "Fix the shared interface." and context.draft_revisions == []
    assert context.code_prev == "old source" and context.check_findings == ["old finding"] and context.judge_round == 2


@pytest.mark.asyncio
async def test_draft_handoff_failure_uses_the_existing_bounded_output_retry(tmp_path):
    valid = _draft_packet()
    invalid = deepcopy(valid)
    invalid["tools"][0]["outputs"][0]["return"] = {"payload": {"lot_code": "new"}}
    env, context = _draft_env(tmp_path, invalid, {"guidelines": ["Source identity is preserved."]})
    env.config.output_max_retries = 1
    env.config.handoff_contracts = (_draft_handoff(),)
    calls = []

    async def stage(_agent, *, id, sub_id, build_prompt, **_kwargs):
        env.context_manager.remember_prompt_contract(id, sub_id, build_prompt())
        calls.append(env.context_manager.get_prompt(id, sub_id))
        assert context.sketch == {} and context.env_name == "" and context.guidelines == []
        return {"sketch": invalid if len(calls) == 1 else valid, "guidelines": ["Source identity is preserved."]}

    env._run_stage = stage
    assert await env.draft(context) == EnvGenState.Coding
    assert len(calls) == 2 and "payload_path" in calls[1] and "do not add a wrapper" in calls[1]
    assert context.sketch == valid


def test_draft_handoff_does_not_mistake_a_negative_business_outcome_for_a_refusal(tmp_path):
    packet = _draft_packet()
    packet["tools"][0]["outputs"] = [{"label": "failed business outcome", "writes": True, "return": {
        "record_id": "fresh", "status": "denied"}}]
    env, context = _draft_env(tmp_path, packet, {"guidelines": ["Every completed outcome is retained."]})
    env.config.handoff_contracts = (_draft_handoff(payload={"record_id": "opening", "status": "approved"}),)
    assert asyncio.run(EnvGen.draft.__wrapped__(env, context)) == EnvGenState.Coding


def test_draft_cannot_record_a_receipt_for_a_native_refusal(tmp_path):
    packet = _draft_packet()
    packet["tools"][0]["outputs"].append({"label": "refused command", "writes": True,
        "return": {"success": False, "status": "rejected", "reason": "unavailable", "receipt_recorded": True}})
    env, context = _draft_env(tmp_path, packet, {"guidelines": ["Preserve received commands."]})
    with pytest.raises(AssertionError, match="native refusal cannot store a receipt"):
        asyncio.run(EnvGen.draft.__wrapped__(env, context))


@pytest.mark.parametrize("compatible", [False, True])
def test_receiver_draft_covers_observed_null_and_fractional_producer_variants(tmp_path, compatible):
    from tests.test_ecosystem_handoffs import contract, source_fixture
    payloads = [{**contract()["payload"], "lot": None},
                {**contract()["payload"], "revision": 1.5}]
    edge, source_config, _ = source_fixture(tmp_path, payloads)
    edge.update(recipient="Portal", receive_tool="record_lot")
    packet = _draft_packet()
    packet["tools"][0]["parameters"] = [
        {"name": "id", "type": "string", "required": True},
        {"name": "lot", "type": "string", "required": True, "nullable": compatible},
        {"name": "revision", "type": "number" if compatible else "integer", "required": True},
        {"name": "supersedes", "type": "string", "required": True, "nullable": True},
    ]
    env, context = _draft_env(tmp_path, packet, {"guidelines": ["Imported values remain exact."]})
    env.config.environment_config_path = source_config.environment_config_path
    env.config.judge_folder = source_config.judge_folder
    env.config.handoff_contracts = (edge,)
    if compatible:
        assert asyncio.run(EnvGen.draft.__wrapped__(env, context)) == EnvGenState.Coding
        assert all(p["required"] for p in context.sketch["tools"][0]["parameters"])
    else:
        with pytest.raises(AssertionError) as rejected:
            asyncio.run(EnvGen.draft.__wrapped__(env, context))
        assert "record_lot.lot" in str(rejected.value) and "record_lot.revision" in str(rejected.value)
        assert context.sketch == {} and context.env_name == ""


_PUBLICATION_CODE = "# valid code\n"

@pytest.fixture
def _publication_run_id(monkeypatch):
    monkeypatch.setattr("src.gen.env_gen.run_id", lambda: "run1")

def _publication_context(generator, **fields):
    values = dict(id="ctx", env_name="Portal", research_report="report",
                  sketch={"name": "Portal"}, code=_PUBLICATION_CODE, default_state={"rows": 1})
    return EnvGenContext(config=generator.config, **(values | fields))

def _stuck_setup(tmp_path, *, code=_PUBLICATION_CODE):
    generator = _generator(tmp_path)
    context = _publication_context(generator)
    context.code = code
    path = context.code_path
    path.write_text(code, encoding="utf-8")
    manager = generator.context_manager
    manager.set_prompt("ctx", "CodeAgent", "REVISE")
    return generator, context, path, manager

@pytest.mark.usefixtures("_publication_run_id")
class TestPublication:
    @pytest.mark.asyncio
    async def test_an_admitted_env_publishes_with_provenance(self, tmp_path):
        generator = _generator(tmp_path)
        cfg = generator.config
        context = _publication_context(generator, judge_round=2, iterations=5)
        await generator.terminate(context, success=True, outcome="admitted")

        per_run = json.loads((cfg.judge_folder / "Portal.json").read_text())
        assert [path.name for path in cfg.judge_folder.iterdir()] == ["Portal.json"]
        sha = hashlib.sha256(_PUBLICATION_CODE.encode()).hexdigest()
        assert per_run["outcome"] == "admitted" and per_run["run_id"] == "run1" and per_run["code_sha256"] == sha
        assert per_run["iterations"] == 5 and per_run["judge_rounds"] == 2 and per_run["incomplete"] is False
        entry = json.loads(cfg.environment_config_path.read_text())["Portal"]
        assert entry["mode"] == "real" and entry["version"] == "v3" and entry["path"].endswith("tools/Portal.py")
        assert entry["code_sha256"] == sha and entry["run_id"] == "run1"
        assert entry["admitted_at"] == per_run["finished_at"]
        assert not cfg.rejected_folder.exists()
        artifact = Path(generator.last_report)
        report = json.loads(artifact.read_text())
        assert artifact == operation_folder(cfg, "environments", "Portal", context.id) / "judge.json"
        assert Path(report["artifacts"]["sketch"]).is_file()
        (cfg.tool_folder / "Portal.py").write_text("# later evolution\n")
        assert Path(report["artifacts"]["source"]).read_text() == _PUBLICATION_CODE

    @pytest.mark.asyncio
    @pytest.mark.parametrize("collision", ["registry_case", "implementation", "admission"])
    @pytest.mark.parametrize("expected_name", [None, "Portal"])
    async def test_fresh_generation_never_overwrites_case_collisions_or_unregistered_files(self, tmp_path, collision, expected_name):
        generator = _generator(tmp_path)
        cfg = generator.config
        if collision == "registry_case":
            cfg.environment_config_path.write_text('{"portal": {"path": "old.py"}}')
        elif collision == "implementation":
            (cfg.tool_folder / "Portal.py").write_text("# existing user code\n")
        else:
            await generator.terminate(_publication_context(generator), success=True, outcome="admitted")
        cfg.expected_name = expected_name
        registry_before = cfg.environment_config_path.read_bytes()
        published_before = {path: path.read_bytes() for folder in (
            cfg.tool_folder, cfg.sketch_folder, cfg.research_folder, cfg.judge_folder,
        ) for path in folder.iterdir()}
        with pytest.raises(ValueError, match="already registered or its implementation exists"):
            await generator.terminate(_publication_context(generator), success=True, outcome="admitted")
        assert cfg.environment_config_path.read_bytes() == registry_before
        assert all(path.read_bytes() == content for path, content in published_before.items())

    @pytest.mark.asyncio
    async def test_a_rejected_run_records_why_beside_its_artifacts(self, tmp_path):
        generator = _generator(tmp_path)
        cfg = generator.config
        context = _publication_context(generator, judge_incomplete=True)
        await generator.terminate(context, success=False, outcome="aborted", reason="ModelOutputError: boom")

        payload = json.loads((cfg.rejected_folder / "Portal.run1.ctx.judge.json").read_text())
        assert payload["registered"] is False and payload["outcome"] == "aborted"
        assert payload["reason"] == "ModelOutputError: boom" and payload["incomplete"] is True
        assert (cfg.rejected_folder / "Portal.run1.ctx.py").read_text() == _PUBLICATION_CODE
        assert sorted(path.name.removeprefix("Portal.run1.ctx.") for path in cfg.rejected_folder.iterdir()) == [
            "json", "judge.json", "md", "py"]
        assert json.loads(cfg.environment_config_path.read_text()) == {}
        assert not any(any(folder.iterdir()) for folder in (
            cfg.tool_folder, cfg.sketch_folder, cfg.research_folder, cfg.judge_folder,
        ))

    @pytest.mark.asyncio
    async def test_unnamed_research_survives_a_failure_before_draft(self, tmp_path):
        generator = _generator(tmp_path)
        context = _publication_context(generator, env_name="", sketch={}, code="", research_report="Research before Draft failed")
        await generator.terminate(context, success=False, reason="Draft unavailable")
        report = json.loads(Path(generator.last_report).read_text())
        assert Path(report["artifacts"]["research"]).read_text() == context.research_report
        assert report["registered"] is False

    @pytest.mark.asyncio
    async def test_a_rejected_rerun_keeps_every_artifact_of_the_accepted_run(self, tmp_path):
        generator = _generator(tmp_path)
        cfg = generator.config
        await generator.terminate(_publication_context(generator), success=True, outcome="admitted")
        published = {path: path.read_bytes() for folder in (
            cfg.tool_folder, cfg.sketch_folder, cfg.research_folder, cfg.judge_folder,
        ) for path in folder.iterdir()}
        registry = cfg.environment_config_path.read_bytes()
        await generator.terminate(_publication_context(generator, code="# rejected candidate\n",
                                          research_report="rejected report",
                                          sketch={"name": "Rejected"}), success=False)
        assert all(path.read_bytes() == content for path, content in published.items())
        assert cfg.environment_config_path.read_bytes() == registry

    @pytest.mark.asyncio
    async def test_a_failed_commit_still_dumps_the_log_and_keeps_the_scratch_code(self, tmp_path, monkeypatch):
        generator = _generator(tmp_path)
        dumped = []

        async def dump_log(*args):
            dumped.append(args)

        generator.dump_log = dump_log
        context = _publication_context(generator)
        context.code_path.write_text(context.code)
        monkeypatch.setattr("src.gen.env_gen.commit", lambda *_a, **_k: (_ for _ in ()).throw(OSError("disk full")))
        with pytest.raises(OSError, match="disk full"):
            await generator.terminate(context, success=True)
        assert dumped and context.code_path.exists()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("failure", ["dump", "attach"])
    async def test_raw_log_failure_does_not_hide_a_committed_admission(self, tmp_path, monkeypatch, failure):
        generator = _generator(tmp_path)
        generator.revision_only = False

        async def drive(context):
            context.env_name = "Portal"
            context.sketch = {"name": "Portal"}
            context.code = _PUBLICATION_CODE
            context.state = EnvGenState.Terminated

        async def dump(*_args):
            if failure == "dump":
                raise OSError("raw log unavailable")
            return "raw.json"

        generator._drive, generator.dump_log = drive, dump
        atomic = envgen_module.atomic_bytes

        def attach(path, content):
            if json.loads(content).get("agent_log"):
                raise OSError("cannot attach raw log")
            return atomic(path, content)

        if failure == "attach":
            monkeypatch.setattr(envgen_module, "atomic_bytes", attach)
        assert await generator.gen(research_report="saved report") == "Portal"
        entry = json.loads(generator.config.environment_config_path.read_bytes())["Portal"]
        assert Path(entry["path"]).read_text() == _PUBLICATION_CODE
        assert json.loads(Path(generator.last_report).read_bytes())["registered"] is True
        assert not generator.context_manager.sessions

    @pytest.mark.asyncio
    @pytest.mark.parametrize("offline", [False, True])
    async def test_reused_research_keeps_provenance_and_conflict_is_not_admitted(self, tmp_path, offline):
        from src.gen.env_gen import ContractConflictError, _judge_contract
        generator = _generator(tmp_path)
        generator.revision_only = False
        recorded = {}

        async def drive(context):
            assert context.state == EnvGenState.Drafting
            assert context.research_report == "saved evidence"
            assert context.offline_research is offline
            context.sketch = {"name": "Portal"}
            context.env_name = "Portal"
            if offline:
                assert "Offline/model-knowledge research" in _judge_contract(context)
            raise ContractConflictError("The fixed source identity contradicts the required handoff.")

        async def terminate(context, **kwargs):
            recorded.update(kwargs)

        generator._drive, generator.terminate = drive, terminate
        assert await generator.gen("saved evidence", offline_research=offline) is None
        assert generator.research_report == "saved evidence" and generator.offline_research is offline
        assert generator.contract_conflict
        assert recorded["success"] is False and recorded["outcome"] == "contract_conflict"
        assert "source identity" in recorded["reason"]

    @pytest.mark.asyncio
    async def test_a_stuck_code_revision_restarts_from_the_last_valid_code(self, tmp_path):
        generator, context, path, manager = _stuck_setup(tmp_path)
        stale_session = manager.get_session("ctx", "CodeAgent")
        seen = {}

        async def code(ctx):
            if "calls" not in seen:
                seen["calls"] = 1
                ctx.code = "# rejected candidate\n"
                path.write_text(ctx.code, encoding="utf-8")
                raise ModelOutputError("Max output retries reached for CodeAgent: unchanged")
            seen["file"], seen["code"] = path.read_text(encoding="utf-8"), ctx.code
            seen["prompt"] = manager.get_prompt("ctx", "CodeAgent")
            seen["session_is_new"] = manager.get_session("ctx", "CodeAgent") is not stale_session
            return EnvGenState.Judging

        assert await generator._enter(code, context, "CodeAgent") == EnvGenState.Judging
        assert seen == {"calls": 1, "file": _PUBLICATION_CODE, "code": _PUBLICATION_CODE, "prompt": "REVISE", "session_is_new": True}
        assert context.code_restarts == 1

    @pytest.mark.asyncio
    async def test_a_failed_restart_or_an_exhausted_budget_still_raises(self, tmp_path):
        generator, context, _path, _manager = _stuck_setup(tmp_path)
        attempts = []

        async def always_stuck(_ctx):
            attempts.append(1)
            raise ModelOutputError("Max output retries reached for CodeAgent")

        with pytest.raises(ModelOutputError):
            await generator._enter(always_stuck, context, "CodeAgent")
        assert len(attempts) == 2 and context.code_restarts == 1

        attempts.clear()
        context.code_restarts = 2
        with pytest.raises(ModelOutputError):
            await generator._enter(always_stuck, context, "CodeAgent")
        assert len(attempts) == 1

    @pytest.mark.asyncio
    async def test_a_stuck_first_implementation_restarts_by_revising_its_last_candidate(self, tmp_path):
        generator, context, path, manager = _stuck_setup(tmp_path, code="")
        routed = {}
        generator._route_code_revision = lambda ctx, feedback, **kw: routed.update(code=ctx.code, feedback=feedback, **kw)
        attempts = []

        async def code(ctx):
            attempts.append(1)
            if len(attempts) == 1:
                ctx.code = "# rejected candidate\n"
                try:
                    raise ModelOutputValidationError("docstring lists two params on one line")
                except ModelOutputValidationError as cause:
                    raise ModelOutputError("Max output retries reached for CodeAgent") from cause
            return EnvGenState.Judging

        assert await generator._enter(code, context, "CodeAgent") == EnvGenState.Judging
        assert routed == {"code": "# rejected candidate\n", "feedback": "docstring lists two params on one line", "judged": False}
        assert len(attempts) == 2 and context.code_restarts == 1

    @pytest.mark.asyncio
    async def test_a_first_code_stage_without_any_candidate_and_other_stages_do_not_restart(self, tmp_path):
        generator, context, _path, _manager = _stuck_setup(tmp_path, code="")
        attempts = []

        async def stuck(_ctx):
            attempts.append(1)
            raise ModelOutputError("Max output retries reached")

        with pytest.raises(ModelOutputError):
            await generator._enter(stuck, context, "CodeAgent")
        context.code = _PUBLICATION_CODE
        with pytest.raises(ModelOutputError):
            await generator._enter(stuck, context, "DraftAgent")
        assert len(attempts) == 2

    @pytest.mark.asyncio
    async def test_publication_reconciles_tools_but_preserves_original_draft_and_business_rule(self, tmp_path):
        generator = _generator(tmp_path)
        original = {'name': 'Portal', 'entities': [], 'tools': [
            {'name': 'get_case', 'goal': 'Inspect', 'behavior': 'Refuse another owner; Contrast: own case succeeds, another owner refuses.',
             'parameters': [{'name': 'old_id', 'type': 'string'}]},
            {'name': 'cancel_drill', 'behavior': 'Expected cancellation'},
        ]}
        expected = deepcopy(original)
        generator.tool_manager.filter_tools = lambda _: [
            {'function': {'name': 'portal_get_case', 'parameters': {'type': 'object', 'properties': {
                'csid': {'type': 'string', 'description': 'Case identifier'}}, 'required': ['csid']}}},
            {'function': {'name': 'portal_list_cases', 'description': 'Discover cases.\nOnly your cases.',
                          'parameters': {'type': 'object', 'properties': {}}}},
        ]
        context = _publication_context(generator, sketch=original)
        await generator.terminate(context, success=True)
        catalog = json.loads((generator.config.sketch_folder / 'Portal.json').read_text())
        assert [t['name'] for t in catalog['tools']] == ['get_case', 'list_cases']
        assert catalog['tools'][0]['behavior'] == original['tools'][0]['behavior']
        assert catalog['tools'][0]['parameters'][0]['name'] == 'csid'
        audit = json.loads((generator.config.judge_folder / 'Portal.json').read_text())
        assert audit['draft_sketch'] == context.sketch == expected
        assert audit['tool_catalog_changes'] == {'added': ['list_cases'], 'removed': ['cancel_drill']}
        rendered = load_sketches_from_config(generator.config.environment_config_path, generator.config.sketch_folder)
        assert 'get_case, list_cases' in rendered and 'cancel_drill' not in rendered

    @pytest.mark.parametrize("recover", [False, True])
    def test_a_failed_library_lock_never_commits_or_recovers_files(self, tmp_path, monkeypatch, recover):
        tools = tmp_path / "envs" / "tools"
        tools.mkdir(parents=True)
        source = tools / "Office.py"
        source.write_bytes(b"previous source\n")
        registry = tmp_path / "registry.json"
        registry.write_bytes(b'{"Office": {"version": 1}}')
        receipt = library.pending_receipt(tools)
        if recover:
            receipt.write_text(json.dumps({"version": 2, "edit_id": "pending", "files": []}))
        before = {path: path.read_bytes() for path in (source, registry, receipt) if path.exists()}

        def no_lock(*_args):
            raise OSError(errno.ENOTSUP, "file locking unavailable")

        monkeypatch.setattr(library.fcntl, "flock", no_lock)
        with pytest.raises(RuntimeError, match="refusing an unlocked transaction"):
            if recover:
                library.recover_pending_publication(registry, tools)
            else:
                library.commit(tools, registry, {source: b"replacement\n"},
                               lambda current: {**current, "Office": {"version": 2}})
        assert {path: path.read_bytes() for path in before} == before
        assert receipt.exists() is recover

    @pytest.mark.parametrize("indirect", [False, True])
    def test_external_destination_is_rejected_before_any_publication(self, tmp_path, indirect):
        tools = tmp_path / "library" / "tools"
        tools.mkdir(parents=True)
        source = tools / "Office.py"
        source.write_bytes(b"previous source\n")
        registry = tmp_path / "registry.json"
        registry.write_bytes(b'{"Office": {"version": 1}}')
        external = tmp_path / "diagnostics" / "regression_suite.json"
        external.parent.mkdir()
        external.write_bytes(b"previous recovery requirements\n")
        destination = external
        if indirect:
            link = tools.parent / "diagnostics"
            link.symlink_to(external.parent, target_is_directory=True)
            destination = link / external.name
        before = {path: path.read_bytes() for path in (source, registry, external)}
        files = {source: b"candidate\n"}

        def guard(_registry):
            files[destination] = b"candidate recovery\n"
            return ""

        with pytest.raises(ValueError):
            library.commit(tools, registry, files,
                           lambda current: {**current, "Office": {"version": 2}}, guard=guard)
        assert {path: path.read_bytes() for path in before} == before
        assert not library.pending_receipt(tools).exists()
        library.commit(tools, registry, {source: b"valid revision\n"},
                       lambda current: {**current, "Office": {"version": 2}})
        assert source.read_bytes() == b"valid revision\n"
        assert json.loads(registry.read_text())["Office"]["version"] == 2

    def test_a_commit_never_overwrites_an_unreadable_registry(self, tmp_path):
        from src.gen.env_gen.library import commit
        registry = tmp_path / "environments.json"
        registry.write_text('{"Existing": {"path": "a.py"}')
        (tmp_path / "tools").mkdir()
        with pytest.raises(ValueError, match="not valid JSON"):
            commit(tmp_path / "tools", registry, {}, lambda current: {**current, "New": {}})
        assert registry.read_text() == '{"Existing": {"path": "a.py"}'

class _AdmissionManager:
    def __init__(self):
        self.registered = []
        self.unregistered = []

    def register_server(self, env, path):
        self.registered.append((env, path))
        return True

    def unregister_server(self, env):
        self.unregistered.append(env)

class _AdmissionContextManager:
    def __init__(self):
        self.prompts = {}
        self.retries = []

    def get_prompt_contract(self, *_args):
        return "original contract"

    def set_prompt(self, *_args):
        self.retries.append(_args)

    def get_prompt(self, *_args):
        return "original contract"

    def clear_prompt_contract(self, *_args):
        return None

    def close_session(self, *_args, **_kwargs):
        return None

@pytest.fixture
def _no_admission_checks(monkeypatch):
    monkeypatch.setattr(envgen_module, "run_checks", lambda *_args: [])

def _admission_env(tmp_path):
    env = object.__new__(EnvGen)
    env.config = SimpleNamespace(
        temp_folder=Path(tmp_path), max_tools=20, output_max_retries=1,
    )
    env.tool_manager = _AdmissionManager()
    env.code_agent = SimpleNamespace(name="CodeAgent")
    env.context_manager = _AdmissionContextManager()
    env._route_code_revision = lambda *_args, **_kwargs: EnvGenState.Coding
    return env

def _admission_context(folder="."):
    return SimpleNamespace(
        id="run", env_name="Example", code_path=Path(folder) / "Example_code.py", code="old", code_prev="", check_findings=[], check_bounces=0,
        sketch={}, guidelines=[], draft_guidelines="None", tool_calls={},
        draft_parts=None, saved_draft=None, prepared_source=None,
        strict_checks=False, accepted_findings=[], frozen_contract=None, scope=None,
    )

def _nudging_env(tmp_path, nudge_writes):
    env = _admission_env(tmp_path)
    env.code_agent = SimpleNamespace(name="CodeAgent")
    env.context_manager.get_session = lambda **_k: "session"
    env.logger = SimpleNamespace(logger=SimpleNamespace(info=lambda *_a: None, warning=lambda *_a: None))
    env.config.max_sdk_turns = 3
    nudges = []

    async def run_agent(agent, *, input, session, context, max_turns):
        nudges.append(input)
        if nudge_writes:
            (tmp_path / "Example_code.py").write_text("edited", encoding="utf-8")

    async def log(**_kwargs):
        return {}

    async def stage(*_args, **_kwargs):
        pass # Prose only: the file from the last round is still there

    env._run_agent, env.log, env._run_stage = run_agent, log, stage
    return env, nudges

def _draft(tmp_path, sketch, max_tools=20):
    env = _admission_env(tmp_path)
    env.config.max_tools, env.config.max_guidelines, env.config.environment_guidance = max_tools, 3, None
    env.config.max_entities = 10
    env.draft_agent = SimpleNamespace(name="DraftAgent")
    context = _admission_context(tmp_path)
    context.research_report = "Design a request system."

    async def stage(*_args, **_kwargs):
        return {"sketch": sketch, "guidelines": ["Request ownership remains intact across approval and cancellation."]}

    env._run_stage = stage
    asyncio.run(EnvGen.draft.__wrapped__(env, context))
    return context

@pytest.mark.usefixtures("_no_admission_checks")
class TestCodeAdmission:
    def test_code_conflict_reported_on_the_nudge_also_stops(self, tmp_path):
        env, nudges = _nudging_env(tmp_path, nudge_writes=False)
        context = _admission_context(tmp_path)
        context.code_path.write_text(context.code)
        env._run_agent = AsyncMock(return_value=SimpleNamespace(
            final_output="<contract_conflict>The frozen handoff contradicts its prerequisite.</contract_conflict>",
        ))
        env.log = AsyncMock(return_value={"contract_conflict": "The frozen handoff contradicts its prerequisite."})
        with pytest.raises(envgen_module.ContractConflictError, match="frozen handoff"):
            asyncio.run(env.code(context))
        assert env._run_agent.await_count == 1 and env.context_manager.retries == []
        assert env.tool_manager.registered == []

    @pytest.mark.parametrize("validation_error", [
        ToolValidationError(["default state is invalid"]), SyntaxError("default state is invalid"),
    ])
    def test_code_validation_failure_enters_bounded_retry_and_preserves_candidate(self, monkeypatch, tmp_path, validation_error):
        env = _admission_env(tmp_path)
        context = _admission_context(tmp_path)
        context.code_prev = "last judged revision"
        calls = {"stage": 0, "validation": 0}

        async def stage(*_args, **_kwargs):
            calls["stage"] += 1
            (tmp_path / "Example_code.py").write_text(
                "bad candidate" if calls["stage"] == 1 else "fixed candidate",
                encoding="utf-8",
            )

        def validate(*_args, **_kwargs):
            calls["validation"] += 1
            if calls["validation"] == 1:
                raise validation_error

        env._run_stage = stage
        monkeypatch.setattr(envgen_module, "validate_env_file", validate)
        monkeypatch.setattr(envgen_module, "validate_authoring_compatibility", lambda *_: None)
        assert asyncio.run(env.code(context)) == EnvGenState.Judging
        assert calls == {"stage": 2, "validation": 2}
        assert context.code == "fixed candidate"
        assert context.code_prev == "last judged revision"
        assert len(env.tool_manager.registered) == 1
        assert env.context_manager.retries
        assert "default state is invalid" in env.context_manager.retries[0][-1]

    def test_code_exhaustion_never_registers_or_judges_and_keeps_rejected_source(self, monkeypatch, tmp_path):
        env = _admission_env(tmp_path)
        env.config.output_max_retries = 0
        context = _admission_context(tmp_path)

        async def stage(*_args, **_kwargs):
            (tmp_path / "Example_code.py").write_text("rejected source", encoding="utf-8")

        env._run_stage = stage
        monkeypatch.setattr(
            envgen_module, "validate_env_file",
            lambda *_args, **_kwargs: (_ for _ in ()).throw(ToolValidationError(["bad schema"])),
        )
        with pytest.raises(ModelOutputError, match="Max output retries reached"):
            asyncio.run(env.code(context))
        assert context.code == "rejected source"
        assert env.tool_manager.registered == []

    @pytest.mark.parametrize("writes_candidate", [False, True])
    def test_code_conflict_stops_before_nudge_validation_or_retry(self, tmp_path, writes_candidate):
        env = _admission_env(tmp_path)
        context = _admission_context(tmp_path)
        env._run_agent = AsyncMock(side_effect=AssertionError("Conflict must not be nudged"))
        calls = []

        async def stage(*_args, **_kwargs):
            calls.append(1)
            if writes_candidate:
                context.code_path.write_text("unadmitted candidate")
            return {"contract_conflict": "Required analysis precedes the sample it must analyze."}

        env._run_stage = stage
        with pytest.raises(envgen_module.ContractConflictError, match="precedes the sample"):
            asyncio.run(env.code(context))
        assert calls == [1] and env.context_manager.retries == []
        assert env.tool_manager.registered == [] and context.code == "old"
        env._run_agent.assert_not_awaited()

    @pytest.mark.parametrize("error", [
        ValueError("/counters/x is missing"),
        KeyError("generated hook assumed missing state"),
        TypeError("generated hook used the wrong shape"),
        AssertionError("generated hook assertion failed"),
    ])
    def test_authoring_failure_unregisters_candidate_and_is_retryable(self, monkeypatch, tmp_path, error):
        env = _admission_env(tmp_path)
        context = _admission_context(tmp_path)
        calls = {"stage": 0}
        async def stage(*_args, **_kwargs):
            calls["stage"] += 1
            (tmp_path / "Example_code.py").write_text(f"candidate {calls['stage']}", encoding="utf-8")
        env._run_stage = stage
        monkeypatch.setattr(envgen_module, "validate_env_file", lambda *_args, **_kwargs: None)
        monkeypatch.setattr(
            envgen_module, "validate_authoring_compatibility",
            lambda *_args: (_ for _ in ()).throw(error),
        )
        with pytest.raises(ModelOutputError, match="Authoring compatibility"):
            asyncio.run(env.code(context))
        assert len(env.tool_manager.registered) == 2
        assert env.tool_manager.unregistered == ["Example", "Example"]
        assert context.code == "candidate 2"

    def test_infrastructure_validation_error_is_not_model_retryable(self, monkeypatch, tmp_path):
        env = _admission_env(tmp_path)
        context = _admission_context(tmp_path)
        calls = {"stage": 0}
        async def stage(*_args, **_kwargs):
            calls["stage"] += 1
            (tmp_path / "Example_code.py").write_text("candidate", encoding="utf-8")
        env._run_stage = stage
        monkeypatch.setattr(envgen_module, "validate_env_file", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("disk failure")))
        with pytest.raises(RuntimeError, match="disk failure"):
            asyncio.run(EnvGen.code(env, context))
        assert calls["stage"] == 1
        assert env.tool_manager.registered == []

    def test_ecosystem_build_cannot_publish_a_different_name(self, tmp_path):
        env = _admission_env(tmp_path)
        env.config.expected_name = "Requested"
        env.draft_agent = SimpleNamespace(name="DraftAgent")
        context = _admission_context(tmp_path)
        context.research_report = "Report"

        async def stage(*args, **kwargs):
            return {"sketch": {"name": "AlreadyAccepted"}}

        env._run_stage = stage
        with pytest.raises(AssertionError, match="exactly Requested"):
            asyncio.run(EnvGen.draft.__wrapped__(env, context))
        assert context.env_name == "Example"
        assert context.sketch == {}

    @pytest.mark.parametrize("payload", ["", "...", {"reason": "Wrong output shape"}])
    def test_malformed_conflict_remains_a_bounded_output_retry(self, tmp_path, payload):
        env = _admission_env(tmp_path)
        context = _admission_context(tmp_path)
        env._run_stage = AsyncMock(return_value={"contract_conflict": payload})
        with pytest.raises(ModelOutputError, match="must explain"):
            asyncio.run(env.code(context))
        assert env._run_stage.await_count == 2 and len(env.context_manager.retries) == 1
        assert env.tool_manager.registered == []

    def test_a_reply_without_an_edit_gets_a_free_nudge_in_the_same_session(self, monkeypatch, tmp_path):
        env, nudges = _nudging_env(tmp_path, nudge_writes=True)
        context = _admission_context(tmp_path)
        (tmp_path / "Example_code.py").write_text("old", encoding="utf-8")
        validated = []
        monkeypatch.setattr(envgen_module, "validate_env_file", lambda *_a, **_k: validated.append(1))
        monkeypatch.setattr(envgen_module, "validate_authoring_compatibility", lambda *_a: None)
        assert asyncio.run(env.code(context)) == EnvGenState.Judging
        assert len(nudges) == 1 and validated == [1]
        assert context.code == "edited" and not env.context_manager.retries # No retry slot was spent

    def test_an_unchanged_revision_after_the_nudge_goes_on_and_a_missing_file_is_retried(self, monkeypatch, tmp_path):
        env, nudges = _nudging_env(tmp_path, nudge_writes=False)
        context = _admission_context(tmp_path)
        (tmp_path / "Example_code.py").write_text("old", encoding="utf-8")
        monkeypatch.setattr(envgen_module, "validate_env_file", lambda *_a, **_k: None)
        monkeypatch.setattr(envgen_module, "validate_authoring_compatibility", lambda *_a: None)
        assert asyncio.run(env.code(context)) == EnvGenState.Judging and len(nudges) == 1
        (tmp_path / "Example_code.py").unlink()
        with pytest.raises(ModelOutputError, match="write_code"):
            asyncio.run(env.code(context))
        assert len(nudges) == 3 # The retry is nudged again

    def test_check_findings_route_to_revision_without_a_judge_round(self, monkeypatch, tmp_path):
        env = _admission_env(tmp_path)
        context = _admission_context(tmp_path)
        routed = []
        env._route_code_revision = lambda ctx, feedback, **kwargs: routed.append((feedback, kwargs)) or EnvGenState.Coding

        async def stage(*_args, **_kwargs):
            (tmp_path / "Example_code.py").write_text("new", encoding="utf-8")

        env._run_stage = stage
        env.logger = SimpleNamespace(logger=SimpleNamespace(info=lambda *_a: None))
        monkeypatch.setattr(envgen_module, "validate_env_file", lambda *_a, **_k: None)
        monkeypatch.setattr(envgen_module, "validate_authoring_compatibility", lambda *_a: None)
        monkeypatch.setattr(envgen_module, "run_checks", lambda *_a: ["refused call changed /counter"])
        assert asyncio.run(env.code(context)) == EnvGenState.Coding
        assert routed == [("[Check] refused call changed /counter", {"judged": False})]

    def test_repeated_check_findings_go_to_the_judge(self, monkeypatch, tmp_path):
        env = _admission_env(tmp_path)
        context = _admission_context(tmp_path)
        context.check_findings = ["refused call changed /counter"]
        env._route_code_revision = lambda *_a, **_k: pytest.fail("a repeated finding must not bounce again")

        async def stage(*_args, **_kwargs):
            (tmp_path / "Example_code.py").write_text("newer", encoding="utf-8")

        env._run_stage = stage
        env.logger = SimpleNamespace(logger=SimpleNamespace(info=lambda *_a: None, warning=lambda *_a: None))
        monkeypatch.setattr(envgen_module, "validate_env_file", lambda *_a, **_k: None)
        monkeypatch.setattr(envgen_module, "validate_authoring_compatibility", lambda *_a: None)
        monkeypatch.setattr(envgen_module, "run_checks", lambda *_a: ["refused call changed /counter"])
        assert asyncio.run(env.code(context)) == EnvGenState.Judging

    def test_draft_rejects_a_refusal_body_the_host_would_read_as_a_success(self, tmp_path):
        def sketch(refusal):
            return {"name": "Example", "tools": [{"name": "get_item", "writes": False, "behavior": "Contrast: known item reads; unknown item refuses.", "outputs": [
                {"label": "success", "return": {"item_id": "i1"}}, {"label": "refusal", "return": refusal}]}]}

        with pytest.raises(AssertionError, match=r"get_item \['responseCode', 'responseMessage'\].*\"success\": false"):
            _draft(tmp_path, sketch({"responseCode": "99", "responseMessage": "x"}))
        assert _draft(tmp_path, sketch({"errorCode": "NOT_FOUND", "errorMessage": "x", "parameter": "id"})).env_name == "Example"
        assert _draft(tmp_path, sketch({"errorCode": "NOT_FOUND", "message": "x", "success": False})).env_name == "Example"
        assert _draft(tmp_path, sketch({"error": {"code": "not_found"}})).env_name == "Example"

    @pytest.mark.parametrize("actual", ["2026-07-20T14:00:00Z", "2026-07-20T16:00:00+02:00"])
    def test_code_accepts_equivalent_default_instants(self, tmp_path, monkeypatch, actual):
        env, context = _admission_env(tmp_path), _admission_context(tmp_path)
        env.config.expected_initial_time = "2026-07-20T09:00:00-05:00"
        env.tool_manager.default_world = lambda _: {"current_time": actual}

        async def stage(*_args, **_kwargs):
            context.code_path.write_text("candidate")

        env._run_stage = stage
        monkeypatch.setattr(envgen_module, "validate_env_file", lambda *_a, **_k: None)
        monkeypatch.setattr(envgen_module, "validate_authoring_compatibility", lambda *_: None)
        monkeypatch.setattr(envgen_module, "run_checks", lambda *_: [])
        assert asyncio.run(env.code(context)) == EnvGenState.Judging
        assert env.tool_manager.unregistered == []

    def test_code_repairs_a_mismatched_default_before_judge(self, tmp_path, monkeypatch):
        env, context = _admission_env(tmp_path), _admission_context(tmp_path)
        env.config.expected_initial_time = "2026-07-20T09:00:00-05:00"
        calls = []

        async def stage(*_args, **_kwargs):
            calls.append(1)
            context.code_path.write_text(f"candidate-{len(calls)}")

        env._run_stage = stage
        env.tool_manager.default_world = lambda _: {"current_time": "2025-01-01T00:00:00Z" if len(calls) == 1 else "2026-07-20T09:00:00-05:00"}
        monkeypatch.setattr(envgen_module, "validate_env_file", lambda *_a, **_k: None)
        monkeypatch.setattr(envgen_module, "validate_authoring_compatibility", lambda *_: None)
        monkeypatch.setattr(envgen_module, "run_checks", lambda *_: [])
        assert asyncio.run(env.code(context)) == EnvGenState.Judging
        assert len(calls) == 2 and env.tool_manager.unregistered == ["Example"]
        assert "align opening fixtures" in env.context_manager.retries[0][-1]

    @pytest.mark.parametrize("actual", ["2025-01-01T00:00:00Z", "2026-07-20T14:00:00", None])
    def test_an_unrepaired_or_naive_default_never_reaches_judge(self, tmp_path, monkeypatch, actual):
        env, context = _admission_env(tmp_path), _admission_context(tmp_path)
        env.config.expected_initial_time = "2026-07-20T09:00:00-05:00"
        env.config.output_max_retries = 0
        env.tool_manager.default_world = lambda _: {"current_time": actual}

        async def stage(*_args, **_kwargs):
            context.code_path.write_text("candidate")

        env._run_stage = stage
        monkeypatch.setattr(envgen_module, "validate_env_file", lambda *_a, **_k: None)
        monkeypatch.setattr(envgen_module, "validate_authoring_compatibility", lambda *_: None)
        with pytest.raises(ModelOutputError, match="Default current_time.*does not match"):
            asyncio.run(env.code(context))
        assert env.tool_manager.unregistered == ["Example"]


def test_judge_contract_bounds_research_excerpt():
    from src.gen.env_gen import _judge_contract
    from types import SimpleNamespace

    long_report = "# Tool inventory\n" + ("alpha_tool details. " * 2000)
    ctx = SimpleNamespace(
        sketch={"name": "Demo", "tools": [{"name": "alpha_tool"}]},
        research_report=long_report,
        offline_research=False,
    )
    rendered = _judge_contract(ctx)
    assert "alpha_tool" in rendered
    assert len(rendered) < 9000


def test_pre_verified_tools_count_toward_l1_without_waiving_live_calls():
    from src.gen.env_gen.state import expected_checklist_ids, validate_judge_output

    items = [{"id": item_id, "decision": True, "evidence": "Fresh: verified."}
             for item_id in expected_checklist_ids(1)]
    ledger = [
        {"tool_name": "demo_write", "arguments": {}, "result": '{"ok": true}', "outcome": "success",
         "before_state_hash": "a", "after_state_hash": "b"},
        {"tool_name": "demo_write", "arguments": {"bad": 1}, "result": '{"error": "bad"}', "outcome": "rejected",
         "before_state_hash": "b", "after_state_hash": "b"},
    ]
    _, decision, _ = validate_judge_output(
        {"results": items}, expected_checklist_ids(1),
        tool_ledger=ledger, expected_tool_names=["demo_write", "demo_list"],
        pre_verified_tools={"demo_list"},
    )
    assert decision is True


def test_host_coverage_cannot_supply_the_fresh_part_of_mixed_l1():
    from src.gen.env_gen.state import JudgeEvidenceError, validate_judge_output

    results = [{"id": "L1", "decision": True, "evidence": "Fresh+Reused: coverage reviewed."}]
    ledger = [{"tool_name": "demo_write", "outcome": "rejected",
               "before_state_hash": "same", "after_state_hash": "same"}]
    with pytest.raises(JudgeEvidenceError, match="fresh successful public tool call"):
        validate_judge_output({"results": results}, ["L1"], tool_ledger=ledger,
            expected_tool_names=["demo_write", "demo_list"], pre_verified_tools={"demo_list"},
            mixed_l1_tool_names={"demo_write"})


def test_default_world_coverage_and_rejudge_replay_use_isolated_clients(tmp_path):
    from src.gen.env_gen.checks import default_world_coverage
    from src.tools.tool_manager import ToolManager

    source = """from pydantic import BaseModel
from src.utils.decorator import tool

class DemoState(BaseModel):
    items: list[str] = ["a"]

class Demo:
    def __init__(self, state=None):
        self.config = DemoState(**(state or {}))

    @tool
    def list_items(self) -> dict:
        \"\"\"List items.\"\"\"
        return {"items": list(self.config.items)}

    @tool
    def add_item(self, value: str) -> dict:
        \"\"\"Append one item.

        Args:
            value: Item text.
        \"\"\"
        if not value:
            return {"error": "empty"}
        self.config.items.append(value)
        return {"count": len(self.config.items)}

DATABASE_SCHEMA = [DemoState]
TOOL_CLASS = Demo
"""
    path = tmp_path / "Demo.py"
    path.write_text(source, encoding="utf-8")
    manager = ToolManager(builtin_config_path="", check_determinism=False)
    try:
        assert manager.register_server("Demo", str(path), source_code=source)
        covered = default_world_coverage(manager, "Demo", {"list_items": False, "add_item": True})
        assert covered == {"demo_list_items"}

        env = _admission_env(tmp_path)
        env.tool_manager = manager
        default_state = manager.default_world("Demo")
        prior = [
            {"tool_name": "demo_add_item", "arguments": {"value": "b"}, "outcome": "success"},
            {"tool_name": "demo_add_item", "arguments": {"value": ""}, "outcome": "rejected"},
        ]
        replayed, summary = env._replay_prior_judge("Demo", default_state, prior, set())
        assert replayed == {"demo_add_item"}
        assert "Replayed 2 prior calls" in summary
        assert manager.default_world("Demo")["items"] == ["a"]
    finally:
        manager.shutdown()

