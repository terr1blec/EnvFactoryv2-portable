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
    payload = {
        "checks": [{"check_id": "finish", "verdict": "ok", "problem": ""}],
        "levers": [{"lever": lever["lever"], "leak": ""} for lever in spec.levers],
        "clauses": [{"sentence": index, "kind": "obligation",
                     "assertions": {"finish": {"statuses": fields}}, "mandatory_fields": {}, "answer_fields": {},
                     "reply_obligations": [],
                     "why": "The frozen assertion compares the requested record identities and final statuses",
                     "problem": "", "violation": ""}
                    for index, _ in enumerate(request_sentences(request), 1)],
        "query_writing": {"decisions": [], "omissions": []},
    }
    payload["value_grounding"] = [
        {"check_id": "finish", "assertion_id": "statuses", "row": index, "field": field,
         "classification": "unique_derivation", "sources": [0], "alternatives": [],
         "reason": "The supplied semantic judgment finds this value uniquely authorized by the user's choice."}
        for index, row in enumerate(rows) for field in row
    ]
    return spec, evidence, payload


def _parse_tagged(payload, spec, request, evidence):
    parsed = parse_structured_output(f"<review>{json.dumps(payload)}</review>")
    return parse_review(parsed["review"], spec, request, evidence, require_query_writing=True)


def test_citynewsroom_premature_statuses_route_model_finding_to_propose():
    spec, evidence, payload = _contract()
    quote = "the primary story approved and the other stories returned"
    payload["query_writing"]["decisions"] = [{
        "quote": quote, "judgment": "solver_conclusion",
        "reason": "The review outcome belongs to the solver after reading the stories and public editorial criteria.",
    }]
    result = _parse_tagged(payload, spec, CITY_REQUEST, evidence)
    assert not result["accepted"]
    assert [(item["owner"], item["check_id"], item["category"]) for item in result["feedback"]] == [
        ("propose", "task", "decisions")
    ]
    assert result["feedback"][0]["quote"] == quote
    assert "solver must derive" in result["feedback"][0]["suggestion"]
    assert result["items"] == payload


def test_hiringoffice_own_withdrawal_is_a_genuine_user_decision():
    spec, evidence, payload = _contract(
        HIRING_REQUEST, "HiringOffice", [{"applicant": "self", "status": "withdrawn"}]
    )
    payload["query_writing"]["decisions"] = [{
        "quote": "Withdraw my own application", "judgment": "user_decision",
        "reason": "The applicant chooses to withdraw their own application; no eligibility decision is delegated.",
    }]
    assert _parse_tagged(payload, spec, HIRING_REQUEST, evidence)["accepted"]


def test_parser_routes_model_judgment_not_status_keywords():
    spec, evidence, payload = _contract()
    item = {"quote": "primary story approved", "judgment": "user_decision",
            "reason": "In this supplied judgment, the user has authority and explicitly chooses the outcome."}
    payload["query_writing"]["decisions"] = [item]
    assert _parse_tagged(payload, spec, CITY_REQUEST, evidence)["accepted"]
    item.update(judgment="solver_conclusion", reason="The supplied model instead judges this to be solver-owned.")
    assert not _parse_tagged(payload, spec, CITY_REQUEST, evidence)["accepted"]


@pytest.mark.parametrize("basis,required_information,accepted", [
    ("ordinary_business_default", "query_and_public", True),
    ("public_fact", "query_and_public", True),
    ("hidden_rule", "query_and_public", False),
    ("unsupported", "query_and_public", False),
    ("ordinary_business_default", "missing", False),
    ("public_fact", "missing", False),
    ("hidden_rule", "missing", False),
])
def test_omitted_preservation_requires_allowed_basis_and_public_task_information(
    basis, required_information, accepted,
):
    request = "Complete the CityNewsroom review batch."
    spec, evidence, payload = _contract(request)
    payload["query_writing"]["omissions"] = [{
        "quote": "Complete the CityNewsroom review batch", "basis": basis,
        "required_information": required_information,
        "reason": "Model assessment of whether unrelated stories remain untouched and the task is publicly solvable.",
    }]
    result = _parse_tagged(payload, spec, request, evidence)
    assert result["accepted"] is accepted
    if not accepted:
        assert result["feedback"][0]["owner"] == "propose"
        assert "never hidden rules" in result["feedback"][0]["suggestion"]
        assert "query plus publicly discoverable" in result["feedback"][0]["suggestion"]


@pytest.mark.parametrize("category,item", [
    ("decisions", {"quote": "primary story approved", "judgment": "solver_conclusion", "reason": "Model rationale"}),
    ("decisions", {"quote": "primary story approved", "judgment": "user_decision", "reason": "Model rationale"}),
    ("omissions", {"quote": "CityNewsroom review batch", "basis": "public_fact",
                   "required_information": "query_and_public", "reason": "Model rationale"}),
])
@pytest.mark.parametrize("bad_quote", ["", "PRIMARY STORY APPROVED", "primary story ... approved", "invented record"])
def test_every_judgment_requires_a_literal_quote_even_when_nonblocking(category, item, bad_quote):
    spec, evidence, payload = _contract()
    payload["query_writing"][category] = [{**item, "quote": bad_quote}]
    with pytest.raises(ModelOutputValidationError):
        _parse_tagged(payload, spec, CITY_REQUEST, evidence)


@pytest.mark.parametrize("writing", [
    None, [], {}, {"decisions": [], "omissions": [], "accepted": True},
    {"decisions": {}, "omissions": []},
    {"decisions": [{"quote": "primary story", "judgment": "maybe", "reason": "Model rationale"}], "omissions": []},
    {"decisions": [{"quote": "primary story", "judgment": "user_decision", "reason": " "}], "omissions": []},
    {"decisions": [{"quote": "primary story", "judgment": "user_decision", "reason": 42}], "omissions": []},
    {"decisions": [{"quote": "primary story", "judgment": "user_decision"}], "omissions": []},
    {"decisions": [], "omissions": [{"quote": "primary story", "basis": "public_fact",
                                      "required_information": "query_only", "reason": "Model rationale"}]},
])
def test_malformed_structured_reviews_retry_instead_of_rejecting_candidate(writing):
    spec, evidence, payload = _contract()
    payload["query_writing"] = writing
    with pytest.raises(ModelOutputValidationError):
        _parse_tagged(payload, spec, CITY_REQUEST, evidence)


def test_legacy_review_parser_shape_is_preserved_but_new_review_requires_structure():
    spec, evidence, payload = _contract()
    del payload["query_writing"]
    result = parse_review(payload, spec, CITY_REQUEST, evidence)
    assert result == {"accepted": True, "feedback": [], "items": payload}
    with pytest.raises(ModelOutputValidationError, match="New reviews require structured"):
        _parse_tagged(payload, spec, CITY_REQUEST, evidence)


@pytest.mark.parametrize("missing", ["query_writing", "value_grounding"])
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
    with pytest.raises(ModelOutputValidationError, match="New reviews require structured"):
        asyncio.run(review.__wrapped__(gen, context, task, sub_id="review"))
    payload[missing] = omitted
    assert asyncio.run(review.__wrapped__(gen, context, task, sub_id="review"))["accepted"]


def test_runtime_retries_legacy_response_with_a_fresh_session_before_accepting_structure():
    spec, evidence, payload = _contract()
    legacy = {key: value for key, value in payload.items() if key != "query_writing"}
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
