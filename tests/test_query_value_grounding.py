from copy import deepcopy

import pytest

from src.gen.query_gen.review import parse_review, request_sentences
from src.gen.query_gen.value_grounding import frozen_value_targets
from src.gen.task_contract import parse_task_spec
from src.utils.decorator import ModelOutputValidationError


def packet(query, field, expected):
    spec = parse_task_spec({
        "goal": "Complete the requested public outcome", "rationale": "Discover and reconcile public evidence",
        "levers": [{"lever": "implicit_reference", "realization": "Discover the relevant records"},
                   {"lever": "derivation", "realization": "Derive the required value"}],
        "checks": [{"id": "outcome", "intent": "The requested outcome holds", "evidence_kind": "state",
                    "mistake": "Use an unsupported business value"}],
    })
    evidence = {"outcome": {"task_description": query, "binding": {
        "assertions": [{"id": "facts", "op": "rows_equal", "scope": "The requested business subject",
                        "fields": [field], "expected": [{field: expected}],
                        "sources": [{"kind": "request", "quote": query}]}],
        "allowed_variation": "Any publicly supported outcome",
    }}}
    payload = {
        "checks": [{"check_id": "outcome", "verdict": "ok", "problem": ""}],
        "levers": [{"lever": lever["lever"], "leak": ""} for lever in spec.levers],
        "clauses": [{"sentence": index, "kind": "obligation", "assertions": {"outcome": {"facts": [field]}},
                     "mandatory_fields": {}, "answer_fields": {}, "reply_obligations": [],
                     "why": "The assertion covers the outcome", "problem": "", "violation": ""}
                    for index, _ in enumerate(request_sentences(query), 1)],
    }
    return spec, evidence, payload


def ground(evidence, classification="unique_derivation", reason="The public premises uniquely determine the result.",
           alternatives=()):
    return [{**target, "classification": classification, "sources": [0],
             "alternatives": list(alternatives), "reason": reason} for target in frozen_value_targets(evidence)]


@pytest.mark.parametrize("task,query,field,expected,candidates,reason", [
    ("1249", "Close the withdrawal; signed at 08:40, called at 09:05, fax received at 09:12 local.",
     "withdrawn_at", "12:40Z", ["signature at 08:40 local", "phone at 09:05 local", "fax at 09:12 local"],
     "The tool asks for the event time but no public rule selects signature, phone or receipt as effective."),
    ("0037", "Set up the building ahead of September; carry the old unitemized balance of $1,412.50.",
     "due_date", "2026-09-01", ["carry arrears at takeover", "date against the upcoming cycle"],
     "The monthly due-day rule does not assign a cycle to the unitemized old balance."),
    ("0284", "Rework the March draft to released stock; add the clinic need on top of what March already asks for.",
     "requested_pounds", 12997, ["original March order plus clinic need", "revised March order plus clinic need"],
     "The February rate and released lots are public; the instruction never selects pre- versus post-revision baseline."),
])
def test_confirmed_ambiguities_previously_passed_now_require_selection_rule(task, query, field, expected,
                                                                           candidates, reason):
    spec, evidence, payload = packet(query, field, expected)
    assert parse_review(payload, spec, query, evidence)["accepted"]
    payload["value_grounding"] = ground(evidence, "multiple_supported", reason, candidates)
    result = parse_review(payload, spec, query, evidence, require_value_grounding=True)
    assert not result["accepted"], task
    assert result["feedback"][0]["category"] == "multiple_supported"
    assert "selection rule" in result["feedback"][0]["suggestion"]
    assert result["feedback"][0]["owner"] == "propose"


@pytest.mark.parametrize("query,field,expected,source,reason", [
    ("Release the read cycle to billing; use corroborated digits, not the unreadable photo's handwritten log.",
     "final_read", 39922, {"kind": "initial", "env": "MeterDesk", "path": ["meter_reads", "read"],
                           "tool": "get_meter_read"},
     "task-0304: join cycle to source read and meter; AMI=39922 corroborates the reading, handwritten=41355 does not."),
    ("Apply the certified 120-day protection for as long as we are allowed.", "duration_days", 90,
     {"kind": "initial", "env": "WaterUtilityBillingDesk", "path": ["profile", "medical_protection_max_days"],
      "tool": "get_utility_profile"},
     "task-0244: join the certified packet to its account and notice; min(requested 120, public cap 90)=90."),
])
def test_unique_multistep_values_need_not_occur_in_request(query, field, expected, source, reason):
    spec, evidence, payload = packet(query, field, expected)
    evidence["outcome"]["binding"]["assertions"][0]["sources"].append(source)
    payload["value_grounding"] = ground(evidence, reason=reason)
    payload["value_grounding"][0]["sources"] = [0, 1]
    assert str(expected) not in query
    assert parse_review(payload, spec, query, evidence, require_value_grounding=True)["accepted"]


@pytest.mark.parametrize("classification,accepted", [
    ("unique_derivation", True), ("missing_fact", False), ("missing_rule", False),
    ("reasoning_disagreement", True),
])
def test_distinct_diagnostics_do_not_turn_reasoning_disagreement_into_missing_premise(classification, accepted):
    query = "Apply the publicly determined outcome."
    spec, evidence, payload = packet(query, "value", 42)
    payload["value_grounding"] = ground(evidence, classification)
    result = parse_review(payload, spec, query, evidence, require_value_grounding=True)
    assert result["accepted"] is accepted
    if not accepted:
        assert result["feedback"][0]["category"] == classification


@pytest.mark.parametrize("change", [
    lambda items: items.clear(),
    lambda items: items.append(deepcopy(items[0])),
    lambda items: items[0].update(row=True),
    lambda items: items[0].update(row=1),
    lambda items: items[0].update(field="invented"),
    lambda items: items[0].update(classification="maybe"),
    lambda items: items[0].update(sources=[1]),
    lambda items: items[0].update(sources=[False]),
    lambda items: items[0].update(sources=[]),
    lambda items: items[0].update(sources=[0, 0]),
    lambda items: items[0].update(reason=" "),
    lambda items: items[0].update(alternatives=["competing value"]),
    lambda items: items[0].update(classification="multiple_supported", alternatives=["same", "same"]),
    lambda items: items[0].update(classification="multiple_supported", alternatives=["same", " same "]),
])
def test_incomplete_or_invalid_inventory_retries_review(change):
    query = "Complete the requested action."
    spec, evidence, payload = packet(query, "value", 42)
    payload["value_grounding"] = ground(evidence)
    change(payload["value_grounding"])
    with pytest.raises(ModelOutputValidationError, match="Review.value_grounding"):
        parse_review(payload, spec, query, evidence, require_value_grounding=True)


def test_legacy_packets_load_but_new_reviews_require_inventory():
    query = "Complete the requested action."
    spec, evidence, payload = packet(query, "value", 42)
    assert parse_review(payload, spec, query, evidence)["accepted"]
    with pytest.raises(ModelOutputValidationError, match="New reviews require structured Review.value_grounding"):
        parse_review(payload, spec, query, evidence, require_value_grounding=True)


def test_inventory_covers_every_row_and_nested_cell_without_mutating_bindings():
    query = "Complete the requested action."
    spec, evidence, payload = packet(query, "value", {"nested": [None, False, 0]})
    assertion = evidence["outcome"]["binding"]["assertions"][0]
    assertion["expected"].append({"value": None})
    original = deepcopy(evidence)
    payload["value_grounding"] = ground(evidence)
    assert len(payload["value_grounding"]) == 2
    assert parse_review(payload, spec, query, evidence, require_value_grounding=True)["accepted"]
    assert evidence == original
    assert frozen_value_targets(evidence, ["outcome"]) == []
    payload["value_grounding"] = []
    assert parse_review(payload, spec, query, evidence, require_value_grounding=True,
                        preserved_check_ids=["outcome"])["accepted"]
    assertion["expected"] = []
    assert frozen_value_targets(evidence) == []
    assertion.update(op="unchanged")
    assert frozen_value_targets(evidence) == []


def test_assertion_local_sources_and_include_cells_cannot_borrow_other_citations():
    query = "Complete the requested action."
    spec, evidence, payload = packet(query, "value", 42)
    first = evidence["outcome"]["binding"]["assertions"][0]
    first["sources"].append({"kind": "tool", "tool": "get_public_policy"})
    second = deepcopy(first)
    second.update(id="included", op="rows_include", extras="Publicly permitted history can remain")
    second["sources"] = second["sources"][:1]
    evidence["outcome"]["binding"]["assertions"].append(second)
    payload["value_grounding"] = ground(evidence)
    payload["value_grounding"][0]["sources"] = [1]
    assert parse_review(payload, spec, query, evidence, require_value_grounding=True)["accepted"]
    payload["value_grounding"][1]["sources"] = [1]
    with pytest.raises(ModelOutputValidationError, match="sources must index this frozen assertion"):
        parse_review(payload, spec, query, evidence, require_value_grounding=True)


def test_genuine_user_selection_criterion_repairs_time_ambiguity_without_leaking_answer():
    query = "Close my withdrawal using the fax receipt as the event, rather than the signature or phone call."
    spec, evidence, payload = packet(query, "withdrawn_at", "13:12Z")
    payload["value_grounding"] = ground(
        evidence, reason="The user owns this selection criterion; convert the discovered receipt instant to UTC."
    )
    assert "13:12" not in query
    assert parse_review(payload, spec, query, evidence, require_value_grounding=True)["accepted"]
