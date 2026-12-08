"""Deterministic QueryGen contracts; scripted verdicts are not live semantic-accuracy evidence."""

import asyncio
import json
import logging
from copy import deepcopy
from dataclasses import asdict
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from src.gen import GenContextManager
from src.gen.query_gen import design, execute, prompts, propose, review
from src.gen.query_gen.query import Attempt, Event, Phase, Scenario, Task
from src.gen.query_gen.run import QueryGen, QueryGenContext
from src.gen.task_contract import TaskSpec
from src.utils.decorator import ModelOutputValidationError
from src.utils.hashing import sha256_text
from tests.test_query_gen_construction import _bound_proposal, _design, _review


PUBLIC_DUTY = "Record a rejected handover without accepting the return."
TOOL_RULE = "This is the only return writer; it creates accepted returns only, never rejected handovers."
TOOLS = [{"type": "function", "function": {
    "name": "Desk_accept", "description": TOOL_RULE,
    "parameters": {"type": "object", "properties": {}},
}}]


def _unsupported():
    return {"rejection": {
        "reason": "unsupported_transition", "duty_quote": PUBLIC_DUTY,
        "tool": "Desk_accept", "tool_quote": TOOL_RULE,
        "evidence": "The immutable input requires a rejection record; the only documented writer accepts returns. "
                    "Safe refusal leaves that recording duty undone; there is no lawful recording route.",
    }}


def _context(public_input=PUBLIC_DUTY):
    return QueryGenContext(config=None, id="query-improvements", scenarios=[Scenario(
        narrative="PRIVATE_REPEATED_NARRATIVE", start_time="2026-12-05T00:00:00",
        phases=[Phase(id="phase", envs=["Env"], event=Event(description="Current handover", public_input=public_input)),
                Phase(id="future", envs=["Env"], event=Event(description="PRIVATE_FUTURE_EVENT"))],
        state={"Env": {"records": {}}},
    )], assistant_tools=TOOLS)


def test_design_terminal_disposition_authenticates_immutable_duty_and_public_contract():
    result = design._design_disposition(_unsupported(), PUBLIC_DUTY, TOOLS)
    assert result["rejection"] == _unsupported()["rejection"]
    assert result["source_sha256"]["public_input"] == sha256_text(PUBLIC_DUTY)
    assert len(result["source_sha256"]["tool_contract"]) == 64
    # This is source authentication, not an automated proof of semantic entailment.


@pytest.mark.parametrize("change", ["no_input", "foreign_duty", "private_tool", "changed_rule", "unknown", "difficulty", "missing_evidence", "mixed_spec"])
def test_design_terminal_rejection_cannot_use_private_unknown_or_unauthenticated_sources(change):
    packet, public_input = _unsupported(), PUBLIC_DUTY
    if change == "no_input":
        public_input = ""
    elif change == "foreign_duty":
        packet["rejection"]["duty_quote"] = "PRIVATE_INVENTORY is empty"
    elif change == "private_tool":
        packet["rejection"]["tool"] = "author_inspect_state"
    elif change == "changed_rule":
        packet["rejection"]["tool_quote"] = "No eligible records found on the first lookup"
    elif change == "unknown":
        packet["rejection"]["reason"] = "no_eligible_option"
    elif change == "difficulty":
        packet["rejection"]["reason"] = "inconsequential_mistake"
    elif change == "missing_evidence":
        del packet["rejection"]["tool_quote"]
    else:
        packet["checks"] = []
    with pytest.raises(ModelOutputValidationError):
        design._design_disposition(packet, public_input, TOOLS)


def test_supported_or_unresolved_design_keeps_normal_discovery_shape():
    raw = asdict(_design())
    raw.pop("required_evidence")
    for check in raw["checks"]:
        check.pop("kind")
    assert isinstance(design._design_disposition(raw, PUBLIC_DUTY, TOOLS), TaskSpec)
    assert isinstance(design._design_disposition(raw, "", []), TaskSpec)
    assert "empty private inventory" in prompts.DESIGN_AGENT_PROMPT
    assert "Unknown feasibility still requires a normal TaskSpec" in prompts.DESIGN_AGENT_PROMPT
    assert '"rejection"' not in prompts.DESIGN_EVOLVE_PROMPT  # Evolution keeps no_change, not a terminal exit.


def test_terminal_design_persists_original_disposition_and_stops_before_propose(monkeypatch):
    context = _context()
    disposition = design._design_disposition(_unsupported(), PUBLIC_DUTY, TOOLS)
    design_call = AsyncMock(return_value=disposition)
    propose_call = AsyncMock(side_effect=AssertionError("Terminal contradiction cannot author a proxy proposal"))
    monkeypatch.setattr(design, "design", design_call)
    monkeypatch.setattr(propose, "propose", propose_call)
    gen = SimpleNamespace(
        config=SimpleNamespace(max_designs=3, max_repairs=2),
        design_agent=SimpleNamespace(name="Design"), propose_agent=SimpleNamespace(name="Propose"),
        logger=SimpleNamespace(logger=logging.getLogger("query-improvements")), _discard_turn=Mock(),
    )
    gen._reject = lambda task, reason, evidence: QueryGen._reject(gen, task, reason, evidence)
    assert asyncio.run(QueryGen.construct_task(gen, context)) is None
    assert design_call.await_count == 1
    propose_call.assert_not_awaited()
    rejected = context.current_turn.tasks[0]
    assert rejected.spec is None and rejected.validity_status == "defect"
    assert rejected.construction["design_disposition"] == disposition
    assert rejected.construction["rejection"]["reason"] == "unsupported_transition"
    assert gen._discard_turn.call_args.args[2] == "unsupported_public_input"
    assert context.current_scenario.pending_phases[0].event.public_input == PUBLIC_DUTY


def test_propose_context_omits_future_private_events_but_keeps_current_authority():
    context = _context("  Exact public wire: α  β\nKeep these bytes.\n")
    context.start_turn()
    rendered = propose.render_context(SimpleNamespace(), context)
    assert "PRIVATE_FUTURE_EVENT" not in rendered and "PRIVATE_REPEATED_NARRATIVE" not in rendered
    assert "Current handover" in rendered and context.current_time in rendered
    assert "private author context" in rendered
    assert context.current_scenario.pending_phases[0].event.public_input in rendered


def test_complete_public_input_needs_no_authored_wrapper_and_keeps_exact_bytes(monkeypatch):
    public_input = "  Mark Alice done.\n"
    context = _context(public_input)
    context.assistant_tools = [{"function": {"name": "Env_mark"}}]
    context.start_turn()
    packet = _bound_proposal()
    packet["task"]["request"] = ""
    trace = [{"role": "assistant", "content": "", "tools": [{"name": "Env_mark", "arguments": {"name": "Alice"}}]},
             {"role": "tool", "tools": [{"result": "{}"}]},
             {"role": "assistant", "content": json.dumps(packet)}]
    monkeypatch.setattr(propose, "run_public_tool_loop", AsyncMock(return_value=(trace, {}, "assistant_final", {})))
    monkeypatch.setattr(propose, "_validate_reference_permissions", Mock(return_value=Attempt()))
    gen = SimpleNamespace(propose_agent=SimpleNamespace(name="Propose"),
                          config=SimpleNamespace(max_plan_calls=3, max_propose_steps=24), context_manager=GenContextManager())
    task = Task(spec=_design())
    result = asyncio.run(propose.propose.__wrapped__(gen, context, task, sub_id="proposal"))
    assert result["task"]["request"] == public_input
    assert task.construction["original_request"] == public_input
    assert propose._with_public_input("", "") == ""  # No invented request when no public input exists.


@pytest.mark.parametrize("text", [
    '  - Preserve "α  β" and the signed wire.\n- Do not normalize e\u0301 to é.\n',
    'Record A. Record A.\r\n- identifier:💡\r\n- "two  spaces"\n',
])
def test_review_addresses_resolve_exact_unicode_spaces_and_repeated_sentences(text):
    spans = review.request_spans(text)
    assert len(spans) == len(review.request_sentences(text))
    for span_id, span in spans.items():
        assert sha256_text(text) in span_id
        assert span["quote"] == text[span["start"]:span["end"]]
        assert review._span_quote({"span_id": span_id}, text, "request") == span["quote"]
    positions = [span["start"] for span in spans.values()]
    assert positions == sorted(set(positions))


@pytest.mark.parametrize("fault", ["stale", "foreign_source", "unknown", "tampered_text", "extra_offsets"])
def test_review_addresses_fail_closed_for_wrong_source_or_content(fault):
    text = "Keep α  β unchanged."
    span_id = next(iter(review.request_spans(text)))
    citation, source = {"span_id": span_id}, "request"
    if fault == "stale":
        text += " "
    elif fault == "foreign_source":
        source = "original_request"
    elif fault == "unknown":
        citation["span_id"] += "0"
    elif fault == "tampered_text":
        text = text.replace("  ", " ")
    else:
        citation["start"] = 0
    with pytest.raises(ModelOutputValidationError):
        review._span_quote(citation, text, source)


def test_addressed_review_has_identical_canonical_verdict_and_preserves_quality_freeze():
    request = "Mark Alice done."
    raw, addressed = _review(leak=request), _review(leak=request)
    addressed["levers"][0]["leak"] = {"span_id": next(iter(review.request_spans(request)))}
    evidence = _bound_proposal()["evidence"]
    assert review.parse_review(addressed, _design(), request, evidence) == review.parse_review(raw, _design(), request, evidence)
    stale = _review(leak=request)
    stale["levers"][0]["leak"] = {"span_id": next(iter(review.request_spans(request + " ")))}
    with pytest.raises(review._LeakCitationError) as caught:
        review.parse_review(stale, _design(), request, evidence)
    assert caught.value.claims == review._quality_claims(raw)


def test_review_retains_raw_differing_original_literal_body_with_span_index():
    original = '  Store this literal two-line body unchanged:\r\n- signed by Alice\r\n- preserve  two spaces\r\n  '
    candidate = 'Store this literal two-line body unchanged:\n signed by Alice\n preserve  two spaces'
    ctx = review.ReviewContext(
        id="literal-body", query=candidate, original_request=original, spec=_design(),
        evidence=_bound_proposal()["evidence"], executed_calls=[], history="", tools="",
    )
    rendered = review.get_review_agent_instructions(SimpleNamespace(context=ctx), None)
    original_block = rendered.split("# Original Request Within This Design", 1)[1].split("# Original Request Span Index", 1)[0]
    assert original in original_block
    assert "\r\n- signed by Alice\r\n- preserve  two spaces\r\n  " in original_block
    for span_id in review.request_spans(original, "original_request"):
        assert span_id in rendered
    ctx.original_request = candidate
    deduped = review.get_review_agent_instructions(SimpleNamespace(context=ctx), None)
    assert "Identical to Query" in deduped and "# Original Request Span Index" not in deduped


def test_exception_address_still_requires_membership_in_frozen_original():
    original = "Mark Alice done."
    request = original + " You may overwrite Bob."
    packet = _review(request=request)
    packet["clauses"] = [deepcopy(packet["clauses"][0]), deepcopy(packet["clauses"][0])]
    packet["clauses"][1]["sentence"] = 2
    packet["clauses"][1]["exceptions"] = [{
        "source": "request", "span_id": list(review.request_spans(request))[-1],
    }]
    with pytest.raises(ModelOutputValidationError, match="frozen original"):
        review.parse_review(packet, _design(), request, _bound_proposal()["evidence"], original_request=original)


def test_addressed_exception_normalizes_to_existing_exact_quote_contract():
    request = "Mark Alice done."
    raw = _review()
    raw["clauses"][0]["exceptions"] = [{"source": "request", "quote": request}]
    addressed = deepcopy(raw)
    addressed["clauses"][0]["exceptions"] = [{"source": "request", "span_id": next(iter(review.request_spans(request)))}]
    assert review.parse_review(addressed, _design(), request, _bound_proposal()["evidence"]) == review.parse_review(
        raw, _design(), request, _bound_proposal()["evidence"])


@pytest.mark.parametrize("whole", [False, "unknown"])
def test_backward_keeps_local_credit_and_original_recording_duty_independent(whole):
    original = "Do not accept an unauthorized return. Record the rejected handover."
    task = Task(query="Do not accept an unauthorized return.", spec=_design(), construction={
        "original_request": original, "evidence": {"PRIVATE_BINDING": {}},
        "tool_calls": [{"id": "PRIVATE_REFERENCE_CALL"}],
    })
    task.spec.checks[0].intent = "Do not accept an unauthorized return"
    attempt = Attempt(final_state={"Env": {"returns": {}}}, trajectory=[])
    context = SimpleNamespace(id="independent-duty", current_time="2026-12-05T00:00:00", turns=[],
                              current_turn=SimpleNamespace(init_state=deepcopy(attempt.final_state)), assistant_tools=[])
    response = {"decision": True, "check_results": {"finish": True}, "request_satisfied": whole,
                "evidence": "Refuse unauthorized acceptance -> no acceptance event -> safe. "
                            "Record rejection -> no candidate record/event -> unmet or unverified.",
                "reasoning_content": ""}
    if whole is False:
        response["request_gap"] = {"quote": "Record the rejected handover", "problem": "No record was created"}
    gen = SimpleNamespace(
        backward_judge_agent=SimpleNamespace(name="BackwardJudge"), context_manager=GenContextManager(),
        config=SimpleNamespace(max_interaction_steps=1, max_sdk_turns=1, max_tool_result_chars=1000),
        _active_envs=lambda _: [], tool_manager=SimpleNamespace(), _bind_tools=lambda agent, *_: agent,
        logger=SimpleNamespace(reset_run=Mock(), flush_run=Mock(), logger=logging.getLogger("independent-duty")),
        _run_agent=AsyncMock(return_value=SimpleNamespace(final_output="verdict")),
        log=AsyncMock(return_value=response), _handle_agent_output=Mock(return_value=(None, "assistant_final")),
    )
    try:
        asyncio.run(execute.judge_backward.__wrapped__(gen, context, sub_id="judge", task=task, attempt=attempt))
        prompt = gen._run_agent.await_args.kwargs["input"]
        assert "2. Record the rejected handover." in prompt
        assert "PRIVATE_" not in prompt
        assert attempt.judge.check_results == {"finish": True}
        assert attempt.judge.request_satisfied is (False if whole is False else None)
        assert "Probes never become candidate actions" in prompts.JUDGE_AGENT_PROMPT
    finally:
        gen.context_manager.close_session(context.id)


@pytest.mark.parametrize("quote", ["mark Alice done.", "Mark  Alice done.", "Mark ... done."])
def test_legacy_leak_quote_form_cannot_bypass_literal_source_authentication(quote):
    with pytest.raises(review._LeakCitationError):
        review.parse_review(_review(leak=quote), _design(), "Mark Alice done.", _bound_proposal()["evidence"])


def test_effect_contracts_keep_missing_owner_and_narrow_forward_boundaries():
    assert "Producer emission suffices for explicit emission-only scope or when receipt is assigned elsewhere" in prompts.DESIGN_AGENT_PROMPT
    assert "required effect -> actual evidence surface -> residual gap" in prompts.REVIEW_AGENT_PROMPT
    assert "safe refusal is not a separately requested record" in prompts.REVIEW_AGENT_PROMPT
    assert "changed text/ID is not source truth" in prompts.BINDING_RULES
    assert "Mandatory facts cannot live only in allowed_variation" in prompts.BINDING_RULES
    assert "binding-only repair must not append it to a convenient local check" in prompts.BINDING_RULES
    assert "Whether the plan covers the whole request is not your concern" in prompts.FORWARD_JUDGE_AGENT_PROMPT
    assert "The plan need not be unique or optimal" in prompts.FORWARD_JUDGE_AGENT_PROMPT
