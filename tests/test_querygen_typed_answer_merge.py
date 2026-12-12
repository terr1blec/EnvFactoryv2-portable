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
    review = {
        "checks": [{"check_id": "audit", "verdict": "ok", "problem": ""}],
        "levers": [{"lever": item["lever"], "leak": ""} for item in spec.levers],
        "clauses": [{
            "sentence": 1, "kind": "obligation", "assertions": {"audit": {"rows": list(fields)}},
            "mandatory_fields": {}, "answer_fields": {"audit": {"rows": list(fields)}},
            "reply_obligations": [{"quote": request, "coverage": "facts"}],
            "why": "The public audit rows freeze each requested count and blocker; answer_facts delivers them.",
            "problem": "", "violation": "",
        }],
    }
    return spec, evidence, review


def _render_review():
    spec, evidence, _ = _packet()
    ctx = ReviewContext(id="typed-answer-merge", query=REQUEST, spec=spec, evidence=evidence,
                        executed_calls=[], history="None", tools="desk_audit")
    return get_review_agent_instructions(SimpleNamespace(context=ctx), None)


@pytest.mark.parametrize("kind", ["id", "status", "instant", "number", "number:<unit>", "reason", "amount:<code>"])
def test_rendered_review_inventories_existing_host_types(kind):
    prompt = _render_review()
    inventory = prompt.split("- reply_obligations", 1)[1].split("- why", 1)[0]
    assert f'"{kind}"' in inventory
    assert "Explanations, reasons, rationales, counts" not in inventory


def test_rendered_review_preserves_frozen_reason_and_unsupported_prose_boundary():
    prompt = " ".join(_render_review().split())
    assert "frozen authoritative phrases/codes or explicit synonym sets" in prompt
    assert "not arbitrary semantic prose grading" in prompt
    assert "unsupported always routes a blocking Design finding" in prompt
    assert "Never silently omit" in prompt
    answer_fields = prompt.split("- answer_fields", 1)[1].split("- why", 1)[0]
    assert "number" in answer_fields and "reason" in answer_fields


def test_shared_outcome_preserves_slime_non_substitution_without_dropping_hard_delivery():
    shared = " ".join(OUTCOME_CONTRACT.split())
    assert "never silently replace telling with a persisted artifact" in shared
    assert "host checks frozen answer_facts" in shared
    assert "Prose alone cannot prove an action or state outcome" in shared
    assert "the final reply is never graded" not in shared
    # Propose already has the broader host contract; do not simplify it to state-only.
    assert '"number:<unit>"' in PROPOSE_AGENT_PROMPT
    assert '"reason"' in PROPOSE_AGENT_PROMPT
    assert "An empty reply fails" in PROPOSE_AGENT_PROMPT


def test_propose_reason_aliases_are_alternatives_not_all_required_phrases():
    prompt = " ".join(PROPOSE_AGENT_PROMPT.split())
    assert "one accepted phrase suffices" in prompt
    assert "not multiple required reasons" in prompt
    assert "states every answer_facts value" not in prompt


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
    assert parse_review(review, spec, REQUEST, evidence, require_reply_obligations=True)["accepted"]


@pytest.mark.parametrize("gap", ["no_answer_facts", "no_answer_fields", "missing_count", "missing_reason"])
def test_existing_host_review_blocks_incomplete_delivery_even_with_ok_state_checks(gap):
    spec, evidence, review = _packet()
    if gap == "no_answer_facts":
        del evidence["audit"]["binding"]["answer_facts"]
    elif gap == "no_answer_fields":
        review["clauses"][0]["answer_fields"] = {}
    else:
        field = "count" if gap == "missing_count" else "blocker"
        del evidence["audit"]["binding"]["answer_facts"][0]["fields"][field]
    result = parse_review(review, spec, REQUEST, evidence, require_reply_obligations=True)
    assert not result["accepted"]
    assert any(item["owner"] == "propose" for item in result["feedback"])


def test_existing_host_review_blocks_arbitrary_rationale_in_a_mixed_clause():
    request = REQUEST.rstrip(".") + " and explain why the policy is fair."
    spec, evidence, review = _packet(request)
    review["clauses"][0]["reply_obligations"] = [
        {"quote": REQUEST.rstrip("."), "coverage": "facts"},
        {"quote": "explain why the policy is fair", "coverage": "unsupported"},
    ]
    result = parse_review(review, spec, request, evidence, require_reply_obligations=True)
    assert not result["accepted"]
    assert any(item["owner"] == "design" and "Unsupported reply delivery" in item["problem"]
               for item in result["feedback"])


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
