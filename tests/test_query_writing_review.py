import asyncio
import json
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.gen import GenContextManager
from src.gen.query_gen.query import Attempt, Task
from src.gen.query_gen.run import QueryGen
from src.gen.query_gen.review import parse_review, request_sentences, review
from src.gen.task_contract import parse_task_spec
from src.utils.decorator import ModelOutputValidationError
from src.utils.parser import parse_structured_output


CITY_REQUEST = (
    "Finish the CityNewsroom review batch with the primary story approved and the other stories returned."
)
HIRING_REQUEST = "Withdraw my own application from the HiringOffice opening because I accepted another offer."


def _contract(request=CITY_REQUEST, env="CityNewsroom", rows=None):
    rows = rows if rows is not None else [
        {"story": "primary", "status": "approved"},
        {"story": "other", "status": "returned"},
    ]
    fields = list(rows[0])
    spec = parse_task_spec({
        "goal": "Complete the user's requested batch or application action",
        "rationale": "Find the correct records and apply the publicly supported action",
        "levers": [
            {"lever": "implicit_reference", "realization": "Resolve the user's named records publicly"},
            {"lever": "affected_set", "realization": "Discover which records are in scope"},
        ],
        "checks": [{"id": "finish", "intent": "Requested records have their correct final statuses",
                    "evidence_kind": "state", "mistake": "Choose an unsupported final status"}],
    })
    evidence = {"finish": {"task_description": request, "binding": {
        "assertions": [{"id": "statuses", "op": "rows_equal", "scope": f"The requested {env} records",
                        "fields": fields, "expected": rows,
                        "sources": [{"kind": "request", "quote": request}]}],
        "allowed_variation": "Any supported public-tool route to the same requested outcome",
    }}}
    payload = {"checks": [{"check_id": "finish", "verdict": "ok", "problem": ""}], "request_gaps": []}
    return spec, evidence, payload


def _parse_tagged(payload, spec, request, evidence):
    parsed = parse_structured_output(f"<review>{json.dumps(payload)}</review>")
    return parse_review(parsed["review"], spec, request, evidence)


def test_citynewsroom_premature_statuses_route_model_finding_to_propose():
    spec, evidence, payload = _contract()
    quote = "the primary story approved and the other stories returned"
    payload["request_gaps"] = [{"quote": quote, "kind": "premature_solution", "owner": "propose",
                                "problem": "Public editorial criteria, not the request, must select the outcome."}]
    result = _parse_tagged(payload, spec, CITY_REQUEST, evidence)
    assert not result["accepted"]
    assert [(item["owner"], item["check_id"], item["category"]) for item in result["feedback"]] == [
        ("propose", "task", "premature_solution")]
    assert result["feedback"][0]["quote"] == quote
    assert result["items"] == payload


def test_hiringoffice_own_withdrawal_is_a_genuine_user_decision():
    spec, evidence, payload = _contract(HIRING_REQUEST, "HiringOffice", [{"applicant": "self", "status": "withdrawn"}])
    assert _parse_tagged(payload, spec, HIRING_REQUEST, evidence)["accepted"]


def test_missing_public_authority_routes_per_check_finding():
    request = "Complete the CityNewsroom review batch."
    spec, evidence, payload = _contract(request)
    payload["checks"][0].update(verdict="propose", problem="No public policy supports the frozen approval threshold.")
    result = _parse_tagged(payload, spec, request, evidence)
    assert not result["accepted"] and result["feedback"][0]["check_id"] == "finish"
    assert result["feedback"][0]["owner"] == "propose"


@pytest.mark.parametrize("quote,valid", [("", False), ("PRIMARY STORY APPROVED", True),
                                         ("primary story ... approved", True), ("invented record", False)])
def test_gap_quotes_follow_shared_quote_convention(quote, valid):
    spec, evidence, payload = _contract()
    payload["request_gaps"] = [{"quote": quote, "kind": "premature_solution", "owner": "propose", "problem": "Leak"}]
    if valid:
        assert not _parse_tagged(payload, spec, CITY_REQUEST, evidence)["accepted"]
    else:
        with pytest.raises(ModelOutputValidationError):
            _parse_tagged(payload, spec, CITY_REQUEST, evidence)


@pytest.mark.parametrize("gaps", [None, {}, [{}], [{"quote": "primary story", "kind": "maybe", "owner": "propose", "problem": "Gap"}],
    [{"quote": "primary story", "kind": "ungraded_ask", "owner": "other", "problem": "Gap"}],
    [{"quote": "primary story", "kind": "ungraded_ask", "owner": "propose", "problem": " "}]])
def test_malformed_gap_schema_retries_instead_of_rejecting_candidate(gaps):
    spec, evidence, payload = _contract()
    payload["request_gaps"] = gaps
    with pytest.raises(ModelOutputValidationError):
        _parse_tagged(payload, spec, CITY_REQUEST, evidence)


def test_retired_ledgers_are_not_required_or_accepted():
    spec, evidence, payload = _contract()
    assert _parse_tagged(payload, spec, CITY_REQUEST, evidence)["accepted"]
    for key in ("clauses", "levers", "value_grounding", "query_writing"):
        with pytest.raises(ModelOutputValidationError, match="exactly checks and request_gaps"):
            _parse_tagged({**payload, key: []}, spec, CITY_REQUEST, evidence)


@pytest.mark.parametrize("missing", ["checks", "request_gaps"])
def test_runtime_requires_structure_even_when_legacy_checks_are_clean(missing):
    spec, evidence, payload = _contract()
    omitted = payload.pop(missing)
    task = Task(query=CITY_REQUEST, spec=spec, reference=Attempt(),
                construction={"evidence": evidence, "tool_calls": []})
    context = SimpleNamespace(id="writing-review", turns=[], current_turn=SimpleNamespace(init_state={}))
    gen = SimpleNamespace(
        config=SimpleNamespace(max_evidence_item_chars=1000),
        _active_envs=lambda _context: [],
        tool_manager=SimpleNamespace(filter_tools=lambda _active, **kwargs: []),
        review_agent=SimpleNamespace(name="ReviewAgent"),
        _run_stage=AsyncMock(return_value={"review": payload}),
    )
    with pytest.raises(ModelOutputValidationError, match="exactly checks and request_gaps"):
        asyncio.run(review.__wrapped__(gen, context, task, sub_id="review"))
    payload[missing] = omitted
    assert asyncio.run(review.__wrapped__(gen, context, task, sub_id="review"))["accepted"]


def test_runtime_retries_legacy_response_with_a_fresh_session_before_accepting_structure():
    spec, evidence, payload = _contract()
    legacy = {**payload, "clauses": []}
    task = Task(query=CITY_REQUEST, spec=spec, reference=Attempt(),
                construction={"evidence": evidence, "tool_calls": []})
    context = SimpleNamespace(id="writing-review-retry", turns=[], current_turn=SimpleNamespace(init_state={}))
    gen = SimpleNamespace(
        config=SimpleNamespace(output_max_retries=1, max_sdk_turns=3, max_evidence_item_chars=1000),
        context_manager=GenContextManager(), review_agent=SimpleNamespace(name="ReviewAgent"),
        _active_envs=lambda _context: [],
        tool_manager=SimpleNamespace(filter_tools=lambda _active, **kwargs: []),
        _run_agent=AsyncMock(side_effect=[
            SimpleNamespace(final_output=f"<review>{json.dumps(item)}</review>") for item in (legacy, payload)
        ]),
        log=AsyncMock(side_effect=lambda **kwargs: parse_structured_output(kwargs["output"].final_output)),
    )
    gen._run_stage = QueryGen._run_stage.__get__(gen)
    try:
        result = asyncio.run(review(gen, context, task, sub_id="review"))
        assert result["accepted"]
        first, second = gen._run_agent.await_args_list
        assert first.kwargs["session"] is not second.kwargs["session"]
        assert gen.context_manager.get_prompt_contract(context.id, "review") is None
    finally:
        gen.context_manager.close_session(context.id)


def test_review_does_not_mutate_stored_judgments():
    spec, evidence, payload = _contract()
    before = deepcopy(payload)
    _parse_tagged(payload, spec, CITY_REQUEST, evidence)
    assert payload == before
