"""Review framing and diagnostics must not weaken fail-closed qualification."""
import json
from copy import deepcopy
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import litellm
import pytest
from agents.exceptions import MaxTurnsExceeded

from src.gen import Gen, GenContextManager
from src.gen.query_gen import evidence, execute, propose, review
from src.gen.query_gen.prompts import REVIEW_AGENT_PROMPT
from src.gen.query_gen.query import Attempt, Judge, Task
from src.gen.task_contract import parse_proposal, quotes_request
from src.rewards.answer_delivery import contract_from_bindings, evaluate_delivery
from src.utils.decorator import ModelOutputError, ModelOutputValidationError
from src.utils.parser import parse_structured_output
from test_pending_qualification import contract, query  # noqa: F401 - shared pytest fixtures
from test_public_input_merge import _proposal_context
from test_query_gen_construction import _design
from test_query_writing_review import _contract


def proposal(kind="number:items", expected=3):
    request = "Tell me the total number of items."
    spec, evidence, _ = _contract(request, rows=[{"total": expected}])
    binding = evidence["finish"]["binding"]
    binding["answer_facts"] = [{"assertion": "statuses", "quote": request, "key": None,
                                "fields": {"total": kind}}]
    return spec, {"task": {"request": request, "reference_reply": "Total: 3 items."},
                  "tool_calls": [{"id": "read", "tool": "read_items", "arguments": {}}],
                  "evidence": evidence}


def parse_packet(spec, value, **kwargs):
    return parse_proposal(value, design=spec, tool_names={"read_items"}, max_steps=4,
                          require_bindings=True, **kwargs)


def _stage(raw):
    manager = GenContextManager()
    manager.get_session = Mock(return_value=NS())

    async def log(**kwargs):
        # Exercise the production stage after its ordinary logging parser, which
        # historically discarded duplicate keys before Review could reject them.
        return parse_structured_output(kwargs["output"].final_output)

    return NS(context_manager=manager, config=NS(max_sdk_turns=3),
              logger=NS(record_retry=Mock()), _run_agent=AsyncMock(return_value=NS(final_output=raw)),
              log=log)


async def _review_stage(gen):
    result = await Gen._run_stage(gen, NS(name="Review"), id="test", sub_id="review",
                                 context=NS(), build_prompt=lambda: "Review the contract",
                                 tags=("review",), bare_json_tag="review")
    return review.parse_review(result["review"], _design(), "Mark Alice done", {})


@pytest.mark.parametrize("wrapper", ["{}", "```json\n{}\n```", "<review>{}</review>"])
async def test_review_accepts_one_complete_bare_or_tagged_packet_without_nudge(wrapper):
    payload = {"checks": [{"check_id": "finish", "verdict": "ok", "problem": ""}], "request_gaps": []}
    gen = _stage(wrapper.format(json.dumps(payload)))
    assert (await _review_stage(gen))["accepted"]
    gen._run_agent.assert_awaited_once()
    gen.logger.record_retry.assert_not_called()


@pytest.mark.parametrize("raw", [
    '{"checks":[],"checks":[],"request_gaps":[]}',
    '{"checks":[{"check_id":"finish","verdict":"ok","verdict":"propose","problem":""}],"request_gaps":[]}',
])
@pytest.mark.parametrize("tagged", [False, True])
async def test_review_stage_rejects_duplicate_keys_in_original_packet(raw, tagged):
    gen = _stage(f"<review>{raw}</review>" if tagged else raw)
    with pytest.raises(ModelOutputValidationError, match="Duplicate"):
        await _review_stage(gen)
    gen._run_agent.assert_awaited_once()


@pytest.mark.parametrize("raw", [
    '{"checks":[{"check_id":"finish","verdict":"ok","problem":""}],"request_gaps":[',
    '{"checks":[],"request_gaps":[]} {"checks":[],"request_gaps":[]}',
    '{"checks":[{"check_id":"finish","verdict":"ok","problem":"unterminated',
])
@pytest.mark.parametrize("tagged", [False, True])
async def test_review_stage_never_completes_truncated_or_ambiguous_json(raw, tagged):
    gen = _stage(f"<review>{raw}</review>" if tagged else raw)
    with pytest.raises((AssertionError, ModelOutputValidationError), match="valid JSON"):
        await _review_stage(gen)


async def test_empty_reasoning_only_output_remains_unverified_not_bare_json_success():
    gen = _stage("")
    with pytest.raises(AssertionError, match="XML tag"):
        await _review_stage(gen)
    gen._run_agent.assert_awaited_once()


def test_review_prompt_shows_complete_closing_tag():
    assert "<review>...</review>" in REVIEW_AGENT_PROMPT
    assert "\n</review>" in REVIEW_AGENT_PROMPT


@pytest.mark.parametrize("stage", ["review", "forward", "backward", "noop"])
@pytest.mark.parametrize("network", [False, True])
async def test_output_budget_failure_is_distinct_from_provider_failure(monkeypatch, stage, network):
    calls = {"review": AsyncMock(return_value={"accepted": True, "feedback": []}),
             "forward": AsyncMock(return_value={"decision": True, "evidence": "Public"}),
             "backward": AsyncMock(), "noop": AsyncMock(return_value={"finish": False})}
    error = (litellm.APIConnectionError("provider unavailable", "deepseek", "m") if network
             else ModelOutputError("Reasoning filled the output budget before a verdict"))
    calls[stage].side_effect = error
    monkeypatch.setattr(review, "review", calls["review"])
    monkeypatch.setattr(execute, "judge_forward", calls["forward"])
    monkeypatch.setattr(execute, "judge_backward", calls["backward"])
    monkeypatch.setattr(execute, "judge_noop", calls["noop"])
    gen = NS(review_agent=NS(name="Review"), forward_judge_agent=NS(name="Forward"),
             backward_judge_agent=NS(name="Backward"))
    task = Task(spec=_design(), reference=Attempt(judge=Judge(
        decision=True, request_satisfied=True, check_results={"finish": True})))
    result = await execute.judge_candidate(gen, NS(turns=[]), task)
    assert not result["accepted"] and result["verification_status"] == "unverified"
    assert result["route"] == "infrastructure"
    assert result["failure_kind"] == ("provider" if network else "output")


def test_inherited_legacy_delivery_rows_allow_only_unordered_multiset_equivalence():
    spec, packet = proposal("status", "open")
    binding = packet["evidence"]["finish"]["binding"]
    assertion = binding["assertions"][0]
    assertion["fields"].append("id")
    assertion["expected"] = [{"id": "A1", "total": "open"}, {"id": "A2", "total": "open"}]
    fact = binding["answer_facts"][0]
    fact["key"] = "id"
    fact["fields"]["id"] = "id"
    inherited = deepcopy(packet["evidence"])
    assertion["expected"].reverse()
    assert parse_packet(spec, packet, existing_evidence=inherited)["evidence"] == packet["evidence"]
    assertion["expected"][0]["total"] = "closed"
    with pytest.raises(ModelOutputValidationError, match="New answer_facts"):
        parse_packet(spec, packet, existing_evidence=inherited)


@pytest.mark.parametrize("sent", [False, True])
async def test_sdk_turn_exhaustion_is_contained_only_after_a_proposal_was_sent(monkeypatch, sent):
    gen, context, task = _proposal_context("")
    if sent:
        gen.context_manager.remember_prompt_contract(context.id, "max", "contract")
    monkeypatch.setattr(propose, "run_public_tool_loop", AsyncMock(side_effect=MaxTurnsExceeded("SDK limit")))
    with pytest.raises(ModelOutputError if sent else MaxTurnsExceeded):
        await propose.propose(gen, context, task, sub_id="max")


def test_pending_legacy_leak_metadata_cannot_replace_accepted_review(contract, query):
    context, task, _ = contract
    task.construction["judges"]["review"]["accepted"] = False
    task.construction["lever_leaks"] = [{"lever": "implicit_reference"}]
    snapshot = evidence.snapshot(query, context, task, "contract_accepted")
    with pytest.raises(ValueError, match="accepted judge evidence"):
        evidence.restore(query, context, snapshot, snapshot["turn"])


@pytest.mark.parametrize("kind,expected", [("status", "open"), ("reason", "missing approval"),
                                           ("instant", "2026-07-17T13:00:00Z"), ("number", 3)])
def test_new_legacy_types_rejected_but_inherited_facts_keep_enforcement(kind, expected):
    spec, value = proposal(kind, expected)
    with pytest.raises(ModelOutputValidationError, match="New answer_facts"):
        parse_packet(spec, value)
    before = deepcopy(value)
    parsed = parse_packet(spec, value, existing_evidence=value["evidence"])
    assert parsed["evidence"] == before["evidence"]
    contract = contract_from_bindings({key: entry["binding"] for key, entry in parsed["evidence"].items()})
    assert not evaluate_delivery(contract, "")['passed']
    assert value == before


def test_legacy_fact_survives_binding_repair_that_adds_non_delivery_fields():
    spec, value = proposal("status", "open")
    old = deepcopy(value["evidence"])
    assertion = value["evidence"]["finish"]["binding"]["assertions"][0]
    assertion["fields"].append("owner")
    assertion["expected"][0]["owner"] = "team"
    assert parse_packet(spec, value, existing_evidence=old)["evidence"] == value["evidence"]


@pytest.mark.parametrize("kind", ["number:items", "number:hours", "number:%", "amount:USD"])
def test_genuine_numeric_deliverables_remain_authorable(kind):
    spec, value = proposal(kind)
    assert parse_packet(spec, value)["evidence"] == value["evidence"]


def test_id_deliverables_remain_authorable():
    spec, value = proposal("id", "ORD-3")
    value["evidence"]["finish"]["binding"]["answer_facts"][0]["key"] = "total"
    assert parse_packet(spec, value)["evidence"] == value["evidence"]


def test_compact_review_rejects_missing_duplicate_or_extra_check_ids():
    spec, evidence, _ = _contract()
    check = {"check_id": "finish", "verdict": "ok", "problem": ""}
    for checks in ([], [check, check], [{**check, "check_id": "unknown"}]):
        with pytest.raises(ModelOutputValidationError, match="every check once"):
            review.parse_review({"checks": checks, "request_gaps": []}, spec, "", evidence)


def test_quote_matching_folds_only_typographic_punctuation_and_ordered_spans():
    request = 'Send Dr. Lee’s “ready” report — not a draft.\nThen tell me its ID.'
    assert quotes_request('lee\'s "ready" report - not a draft ... tell me its id', request)
    assert not quotes_request('tell me its ID ... Send Dr.', request)
    assert not quotes_request('Lee\'s "ready" report - a draft', request)
    assert review.request_sentences("Dr. Lena met Mr. A. Smith at Acme Inc. No. 7. Stop!") == [
        "Dr. Lena met Mr. A. Smith at Acme Inc. No. 7.", "Stop!"]
