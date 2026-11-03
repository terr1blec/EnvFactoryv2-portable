"""EnvGen contract validation and real Code admission/replay regressions."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock
import asyncio
import json

import pytest

from src.gen.env_gen import EnvGen, EnvGenContext, EnvGenState
from src.gen.env_gen.checks import STATE_ROUND_TRIP_PREFIX
from src.gen.env_gen.state import Verdict
import src.gen.env_gen as module

from tests.test_envgen_artifacts import _generator
from tests.test_envgen_code_admission import _context, _env
from tests.test_envgen_checks import GOOD_BODY, _manager
from tests.test_envgen_default_state import _FakeContextManager, _FakeToolManager, _env_with


def test_code_does_not_reapply_the_draft_tool_budget(tmp_path, monkeypatch):
    env, context = _env(tmp_path), _context(tmp_path)
    env.config.max_tools = 1
    observed = []

    async def stage(*_args, **_kwargs):
        context.code_path.write_text("a repaired implementation with a necessary extra read tool")

    def validate(*_args, **kwargs):
        observed.append(kwargs["max_tools"])
        assert kwargs["max_tools"] is None, "Code must not reapply the Draft ceiling"

    env._run_stage = stage
    monkeypatch.setattr(module, "validate_env_file", validate)
    monkeypatch.setattr(module, "validate_authoring_compatibility", lambda *_: None)
    monkeypatch.setattr(module, "run_checks", lambda *_: [])
    assert asyncio.run(env.code(context)) == EnvGenState.Judging
    assert observed == [None]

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

@pytest.mark.parametrize("verdict", [None, Verdict(tool_ledger=[])])
def test_code_without_actual_judge_calls_skips_replay(tmp_path, monkeypatch, verdict):
    env, context = _code_with_reached_state_replay(tmp_path)
    context.verdict = verdict
    monkeypatch.setattr(module, "probe_judge_calls", lambda *_: pytest.fail("no prior calls to replay"))
    try:
        assert asyncio.run(EnvGen.code.__wrapped__(env, context)) == EnvGenState.Judging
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

def _draft_handoff(*, receiver=False, path=(), payload=None):
    return {"producer": "Peer" if receiver else "Portal", "recipient": "Portal" if receiver else "Peer",
            "produce_tool": "export_lot" if receiver else "record_lot",
            "receive_tool": "record_lot" if receiver else "receive_lot", "payload_path": list(path),
            "payload": payload if payload is not None else {"lot_code": "shared example"}}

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
    packet["tools"][0]["outputs"] = [{"label": "failed business outcome", "return": {
        "record_id": "fresh", "status": "denied"}}]
    env, context = _draft_env(tmp_path, packet, {"guidelines": ["Every completed outcome is retained."]})
    env.config.handoff_contracts = (_draft_handoff(payload={"record_id": "opening", "status": "approved"}),)
    assert asyncio.run(EnvGen.draft.__wrapped__(env, context)) == EnvGenState.Coding
