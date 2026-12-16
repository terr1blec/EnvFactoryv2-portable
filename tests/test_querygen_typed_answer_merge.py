"""Q1-A: align authoring instructions with hard's existing typed delivery contract.

Rendered text tests check instructions, not model compliance. Host/parser tests keep
numeric and finite-vocabulary reason delivery separate from arbitrary prose grading.
"""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from src.gen.query_gen.prompts import FORWARD_JUDGE_AGENT_PROMPT, PROPOSE_AGENT_PROMPT
from src.gen.query_gen.review import ReviewContext, get_review_agent_instructions, parse_review
from src.gen.task_contract import OUTCOME_CONTRACT, parse_task_spec, validate_evidence
from src.rewards.answer_delivery import contract_from_bindings, evaluate_delivery
from src.utils.decorator import ModelOutputValidationError


REQUEST = "Report each order reference, its missing-item count and its blocker reason."
FIELDS = {"ref": "id", "count": "number", "blocker": "reason"}
ROWS = [
    {"ref": "ORD-101", "count": 3, "blocker": ["missing_authorization", "approval required"]},
    {"ref": "ORD-202", "count": 0, "blocker": "expired_deadline"},
]
GOOD_REPLY = "ORD-101: 3, approval required.\nORD-202: 0, expired deadline."


def _raw_spec(kind="state"):
    return {
        "goal": "Report the audited order facts", "rationale": "Use public inventory and authority records",
        "levers": [{"lever": "affected_set", "realization": "Select the relevant orders"},
                   {"lever": "derivation", "realization": "Count missing items from public inventory"}],
        "checks": [{"id": "audit", "intent": "Establish the requested audit facts",
                    "evidence_kind": kind, "mistake": "Report the wrong count or blocker"}],
    }


def _packet(request=REQUEST, *, number_type="number"):
    spec = parse_task_spec(_raw_spec(), authoring=True)
    fields = {**FIELDS, "count": number_type}
    evidence = validate_evidence({
        "audit": {
            "task_description": request,
            "binding": {
                "assertions": [{"id": "rows", "op": "rows_equal", "scope": "public order audit results",
                                "fields": list(fields), "expected": deepcopy(ROWS),
                                "sources": [{"kind": "tool", "tool": "desk_audit"}]}],
                "allowed_variation": "Any supported public read route.",
                "answer_facts": [{"assertion": "rows", "quote": request, "key": "ref", "fields": fields}],
            },
        },
    }, spec, request, require_bindings=True, tools={"desk_audit"})
    review = {"checks": [{"check_id": "audit", "verdict": "ok", "problem": ""}], "request_gaps": []}
    return spec, evidence, review


def _render_review():
    spec, evidence, _ = _packet()
    ctx = ReviewContext(id="typed-answer-merge", query=REQUEST, spec=spec, evidence=evidence,
                        executed_calls=[], history="None", tools="desk_audit")
    return get_review_agent_instructions(SimpleNamespace(context=ctx), None)


def test_rendered_review_uses_new_numeric_boundary_and_keeps_legacy_contracts():
    prompt = " ".join(_render_review().split())
    for kind in ('"id"', '"amount:<code>"', '"number:<unit>"'):
        assert kind in prompt
    assert "already-frozen legacy answer_facts" in prompt
    assert "unsupported_reply owned by propose" in prompt
    assert "mark the affected check design" in prompt
    assert "Do not demand status/reason enum parroting" in prompt


def test_shared_outcome_preserves_delivery_without_status_parroting():
    shared = " ".join(OUTCOME_CONTRACT.split())
    assert "never silently replace telling with a persisted artifact" in shared
    assert "host checks frozen answer_facts" in shared
    assert "Prose alone cannot prove an action or state outcome" in shared
    assert '"number:<unit>"' in PROPOSE_AGENT_PROMPT
    assert "An empty reply" in PROPOSE_AGENT_PROMPT
    assert "Do not create new status, reason, instant or bare-number answer facts" in PROPOSE_AGENT_PROMPT


def test_forward_judge_does_not_claim_reply_is_globally_ungraded():
    prompt = " ".join(FORWARD_JUDGE_AGENT_PROMPT.split())
    assert "not graded by this Forward Judge" in prompt
    assert "host checks requested typed answer_facts separately" in prompt


@pytest.mark.parametrize("authoring,kind", [(True, "report"), (True, "reply"), (False, "reply")])
def test_invalid_evidence_kind_diagnostic_keeps_host_delivery_distinct(authoring, kind):
    with pytest.raises(ModelOutputValidationError) as caught:
        parse_task_spec(_raw_spec(kind), authoring=authoring)
    message = str(caught.value)
    assert "evidence_kind must be one of" in message
    assert "binding.answer_facts" in message
    assert "is not graded" not in message
    assert "recorded in state" not in message


def test_legacy_report_remains_loadable_but_not_authorable():
    assert parse_task_spec(_raw_spec("report")).checks[0].evidence_kind == "report"
    with pytest.raises(ModelOutputValidationError):
        parse_task_spec(_raw_spec("report"), authoring=True)


@pytest.mark.parametrize("number_type", ["number", "number:each"])
def test_existing_host_review_accepts_complete_typed_count_and_reason_inventory(number_type):
    spec, evidence, review = _packet(number_type=number_type)
    assert parse_review(review, spec, REQUEST, evidence)["accepted"]


def test_review_routes_missing_required_delivery_as_check_defect():
    spec, evidence, review = _packet()
    del evidence["audit"]["binding"]["answer_facts"]
    review["checks"][0].update(verdict="propose", problem="Requested audit delivery is not bound in answer_facts.")
    result = parse_review(review, spec, REQUEST, evidence)
    assert not result["accepted"] and result["feedback"][0]["owner"] == "propose"


def test_review_routes_added_prose_to_propose_not_design():
    request = REQUEST.rstrip(".") + " and explain why the policy is fair."
    spec, evidence, review = _packet(request)
    review["request_gaps"] = [{"quote": "explain why the policy is fair", "kind": "unsupported_reply",
                               "owner": "propose", "problem": "Extra duty unsupported by typed delivery."}]
    result = parse_review(review, spec, request, evidence)
    assert not result["accepted"] and result["feedback"][0]["owner"] == "propose"


@pytest.mark.parametrize("reply,passed", [
    (GOOD_REPLY, True),
    (GOOD_REPLY.replace("approval required", "missing authorization"), True),
    ("", False),
    ("Done; the audit is recorded.", False),
    (GOOD_REPLY.replace("3,", "4,"), False),
    (GOOD_REPLY.replace("approval required", "expired deadline"), False),
    (GOOD_REPLY.replace("approval required", "not missing authorization"), False),
    (GOOD_REPLY.replace("approval required", "approval required and expired deadline"), False),
    (GOOD_REPLY.replace("approval required", "someone should sign off first"), False),
    ("ORD-101: 0, expired deadline.\nORD-202: 3, approval required.", False),
])
def test_existing_host_checks_counts_reason_vocabulary_negation_and_row_ownership(reply, passed):
    _, evidence, _ = _packet()
    contract = contract_from_bindings({key: value["binding"] for key, value in evidence.items()})
    assert evaluate_delivery(contract, reply)["passed"] is passed


@pytest.mark.parametrize("reply,passed", [
    ("ORD-101: 3 each, approval required.\nORD-202: 0 each, expired deadline.", True),
    (GOOD_REPLY, False),
    ("ORD-101: 3 hours, approval required.\nORD-202: 0 hours, expired deadline.", False),
])
def test_existing_host_enforces_unit_bearing_counts(reply, passed):
    _, evidence, _ = _packet(number_type="number:each")
    contract = contract_from_bindings({key: value["binding"] for key, value in evidence.items()})
    assert evaluate_delivery(contract, reply)["passed"] is passed
