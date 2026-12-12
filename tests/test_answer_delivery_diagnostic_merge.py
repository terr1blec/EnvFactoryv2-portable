"""Q1-B: enrich discarded keyless amount equations without relaxing delivery."""
from copy import deepcopy

import pytest

from src.rewards.answer_delivery import diagnose_delivery_missing, evaluate_delivery


SUM = "Subtotal $11,000.00 + expense $1,345.00 = total $12,345.00"


def _contract(*, field="total", kind="amount:USD", key=None):
    fields = {"ref": "id"} if key else {}
    row = {"ref": "REF-1"} if key else {}
    return [{"check": "finish", "assertion": "done", "quote": "Report the requested fact", "key": key,
             "fields": {**fields, field: kind}, "expected": [{**row, field: 12345.0}]}]


@pytest.mark.parametrize("field,reply", [
    ("total", SUM),
    ("total", "Subtotal USD 11000 + expense USD 1345 = total USD 12345"),
    ("total", "Subtotal $11,000 + expense $1,345 = $12,345 TOTAL."),
    ("total", SUM + "; Fees: $99"),
    ("total", SUM + "\nOther amount: $99"),
    ("net_total", SUM.replace("= total", "= Net total")),
])
def test_discarded_target_equation_reports_competing_amounts(field, reply):
    contract = _contract(field=field)
    original = deepcopy(contract)
    report = evaluate_delivery(contract, reply)
    assert report["passed"] is False
    assert report["evidence"]["missing"] == [
        {"check": "finish", "assertion": "done", "row": 0, "fields": [field]},
    ]
    assert diagnose_delivery_missing(contract, reply) == [{
        "check": "finish", "assertion": "done", "row": 0, "key_field": None,
        "field": field, "type": "amount:USD", "expected": 12345.0,
        "reason": "competing_or_wrong_values_in_scope", "observed": ["11000 USD", "1345 USD", "12345 USD"],
    }]
    assert evaluate_delivery(contract, reply) == report
    assert contract == original


@pytest.mark.parametrize("reply", [
    "Fees: $12,345",
    "Fees $12,345 = total $12,345",  # Discarding a foreign label must not make this pass.
    "Fees $12,345 = not applicable",
    "Fees: " + SUM,
    SUM.replace("= total", "= invoice total"),
    SUM.replace("= total", "= subtotal"),
    SUM.replace("= total", "= fees"),
    SUM.replace("= total", "= not total"),
    "Subtotal 11000 + expense 1345 = total $12345",  # Untyped LHS.
    "Subtotal $11000 + expense $1345 = total 12345",  # Untyped RHS.
    "Subtotal EUR 11000 + expense EUR 1345 = total $12345",
    "Subtotal $11000 + expense $1345 = total EUR 12345",
])
def test_missing_foreign_or_untyped_assignments_stay_missing(reply):
    contract = _contract()
    assert evaluate_delivery(contract, reply)["passed"] is False
    problem, = diagnose_delivery_missing(contract, reply)
    assert problem["reason"] == "missing_or_untyped_value_in_scope"
    assert "observed" not in problem


@pytest.mark.parametrize("reply,passed", [
    (None, False),
    ("", False),
    ("Total: $12,345", True),
    ("Answer: $12,345", True),
    ("Total: $12,345 or $12,000", False),
    ("Subtotal $11000 + expense $1345 =\n total $12345", False),
    ("| Subtotal $11000 + expense $1345 = total $12345 |", False),
])
def test_existing_delivery_and_diagnostic_agreement_stays_intact(reply, passed):
    contract = _contract()
    report = evaluate_delivery(contract, reply)
    assert report["passed"] is passed
    diagnostics = diagnose_delivery_missing(contract, reply)
    assert bool(diagnostics) is not passed
    assert evaluate_delivery(contract, reply) == report


def test_keyed_amount_diagnostics_keep_row_local_values():
    contract = _contract(key="ref")
    reply = "REF-1: " + SUM + "\nREF-2: $99"
    problem, = diagnose_delivery_missing(contract, reply)
    assert problem["row"] == "REF-1"
    assert problem["observed"] == ["11000 USD", "1345 USD", "12345 USD"]
    assert evaluate_delivery(contract, reply)["passed"] is False


def test_diagnostic_limits_and_inputs_are_preserved():
    contract = _contract()
    assert diagnose_delivery_missing(contract, SUM, limit=0) == []
    assert len(diagnose_delivery_missing(contract, SUM, limit=1)) == 1


def test_numeric_fields_do_not_acquire_currency_conflict_diagnostics():
    contract = _contract(kind="number")
    assert evaluate_delivery(contract, SUM)["passed"] is False
    problem, = diagnose_delivery_missing(contract, SUM)
    assert problem["reason"] == "missing_or_untyped_value_in_scope"
    assert "observed" not in problem
