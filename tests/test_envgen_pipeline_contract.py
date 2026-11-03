"""Host integration for Draft-only budgets and business-contract audit input."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock
import asyncio
import json

import pytest

from src.gen.env_gen import (
    EnvGen,
    EnvGenContext,
    EnvGenState,
    _without_tool_docstrings,
)
from src.gen.env_gen.checks import STATE_ROUND_TRIP_PREFIX
from src.gen.env_gen.state import Verdict, validate_judge_output
import src.gen.env_gen as module

from tests.test_envgen_artifacts import _generator
from tests.test_envgen_checks import GOOD_BODY, _manager
from tests.test_envgen_default_state import _FakeContextManager, _FakeToolManager, _env_with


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
