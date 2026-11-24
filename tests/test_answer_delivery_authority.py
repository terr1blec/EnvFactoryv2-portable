"""Only requested reply facts may become grading requirements."""
from copy import deepcopy

from src.gen.query_gen.review import parse_review
from src.gen.task_contract import validate_evidence
from src.rewards.answer_delivery import evaluate_delivery
from test_answer_delivery import (FINAL, INITIAL, REQUEST, REQUESTED, SPEC, TABLE, TOOLS,
                                  _review, bound_grader, events, raw_evidence)


def test_review_rejects_answer_facts_for_an_action_that_asks_for_no_reply_fields():
    evidence = raw_evidence()
    evidence["relink"]["binding"]["answer_facts"] = [{
        "assertion": "relink",
        "quote": "Move order ORD-7103 onto the household that actually belongs to its buyer",
        "key": "order_reference",
        "fields": {"order_reference": "id", "household_reference": "id"},
    }]
    evidence = validate_evidence(evidence, SPEC, REQUEST, require_bindings=True, tools=TOOLS)
    result = parse_review(_review(REQUESTED), SPEC, REQUEST, evidence)
    assert result["accepted"] is False
    assert any("unrequested reply fields" in finding["problem"] and finding["check_id"] == "relink"
               for finding in result["feedback"])


def test_review_combines_requested_answer_fields_across_sentences():
    evidence = validate_evidence(raw_evidence(), SPEC, REQUEST, require_bindings=True, tools=TOOLS)
    review = _review(deepcopy(REQUESTED))
    row_fields = review["clauses"][1]["answer_fields"]["worksheet"]["worksheet_rows"]
    row_fields.remove("order_reference")
    review["clauses"][0]["answer_fields"] = {"worksheet": {"worksheet_rows": ["order_reference"]}}
    assert parse_review(review, SPEC, REQUEST, evidence)["accepted"] is True


def test_unknown_row_cannot_supply_a_requested_rows_facts():
    contract = [{"check": "c", "assertion": "a", "quote": "q", "key": "ref",
                 "fields": {"ref": "id", "gross": "amount:USD"},
                 "expected": [{"ref": "R-1", "gross": 190}]}]
    for reply in ("- R-1:\n  R-9 says $190", "- R-1:\n  - R-9: $190", "R-1; R-9: $190"):
        assert evaluate_delivery(contract, reply)["passed"] is False
    assert evaluate_delivery(contract, "- R-1:\n  - gross: $190")["passed"] is True


def test_delivery_matching_obeys_the_grader_execution_deadline(monkeypatch):
    from src.rewards import grade_runtime

    def stuck_matcher(*args):
        while True:
            pass

    _, grader = bound_grader()
    grader.execution_timeout = 0.02
    monkeypatch.setattr(grade_runtime, "evaluate_delivery", stuck_matcher)
    report = grader.evaluate(events(TABLE), INITIAL, FINAL)
    assert report.timed_out is True and report.success is False and report.reward == 0
