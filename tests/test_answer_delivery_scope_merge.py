"""Q1-C: require typed neutral RHS evidence before the unchanged keyless fallback."""
from copy import deepcopy

import pytest

from src.rewards.answer_delivery import diagnose_delivery_missing, evaluate_delivery


def _contract(field="total", kind="amount:USD", expected=12345, *, check="finish", assertion="done"):
    return [{"check": check, "assertion": assertion, "quote": "Report the requested fact",
             "key": None, "fields": {field: kind}, "expected": [{field: expected}]}]


def _assert_delivery(reply, passed, *, field="total", kind="amount:USD", expected=12345,
                     check="finish", assertion="done"):
    contract = _contract(field, kind, expected, check=check, assertion=assertion)
    frozen = deepcopy(contract)
    report = evaluate_delivery(contract, reply)
    assert report["passed"] is passed, report
    assert report["evidence"]["missing_count"] == (0 if passed else 1)
    assert report["evidence"]["matched_rows"] == (1 if passed else 0)
    assert report["evidence"]["total_rows"] == 1
    assert bool(diagnose_delivery_missing(contract, reply)) is not passed
    assert evaluate_delivery(contract, reply) == report
    assert contract == frozen


@pytest.mark.parametrize("check,assertion", [("finish", "done"), ("c", "a")])
@pytest.mark.parametrize("separator", ["\n", "; "])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("kind,foreign,neutral", [
    ("amount:USD", "Fees: $12,345", "Total: not supplied"),
    ("amount:USD", "Fees: $12,345", "Answer: unavailable"),
    ("amount:USD", "Fees: $12,345", "Total: 12345"),
    ("amount:USD", "Fees: $12,345", "Total: EUR 12345"),
    ("number", "Deleted: 12345", "Total: not supplied"),
    ("number:bytes", "Deleted: 12345 bytes", "Total: not supplied"),
    ("number:bytes", "Deleted: 12345 bytes", "Total: 12345 records"),
])
def test_foreign_values_cannot_supply_missing_or_wrongly_typed_neutral_rhs(
        check, assertion, separator, reverse, kind, foreign, neutral):
    parts = [foreign, neutral]
    reply = separator.join(reversed(parts) if reverse else parts)
    _assert_delivery(reply, False, kind=kind, check=check, assertion=assertion)


@pytest.mark.parametrize("reply", [
    "Answer: $12,345", "Total: $12,345", "Value = USD 12345",
    "**Answer:** The requested total is **$12,345**.",
    "Fees: $12,345\nTotal: $12,345",
    "Total: $12,345\nTotal: $12,345",
    # Preserve existing True/None aggregation, not an every-mention-must-be-typed policy.
    "Total: $12,345\nTotal: not supplied",
    "Total: not supplied\nTotal: $12,345",
    "Total: $12,345\nCorrection: $12,345",
    "Total: $12,345\nTotal (USD): $12,345",
])
def test_correct_neutral_rhs_keeps_supported_legacy_positive_formats(reply):
    _assert_delivery(reply, True)


@pytest.mark.parametrize("reply", [
    "Total: not supplied\nAnswer: unavailable",
    "Fees: $12,345\nTotal: not supplied\nAnswer: unavailable",
    "Total: not supplied\nCorrection: $12,345",
    "Correction: $12,345\nTotal: not supplied",
    "Total: not supplied\n$12,345",
    "Total: not supplied\nSummary\nCorrection: $12,345",
    "Fees total: $12,345\nTotal: not supplied",
])
def test_neutral_rhs_must_supply_evidence_not_borrow_corrections_or_unassigned_values(reply):
    _assert_delivery(reply, False)


@pytest.mark.parametrize("reply", [
    # Keep existing false negatives: this slice adds a gate, not a more permissive scope profile.
    "Fees: $200\nTotal: $12,345",
    "Fees: $200; Total: $12,345",
    "Total: $12,345\nCorrection: fees are $200",
    "Total: $12,345\nFees: $200\nCorrection: $100",
    "Total: $12,345\nTotal: $200",
    "Total: $12,345; Total: $200",
    "Total: $12,345. The actual value is $200",
    "Total: $12,345; Correction: $200",
    "Total: $12,345\nTotal (USD): $12,345\nCorrection: $200",
    "Total: $12,345\nSummary\nCorrection: $200",
    "Total: $12,345\nFees: $200\nnote\nCorrection: $100",
    "Total: $12,345\nCorrection: fees are $200; Total: $100",
    "Total: $12,345\nCorrection: fees are $200; Correction: total is $100",
    "Total: $12,345\nCorrection: $12,345; $100",
])
def test_successful_neutral_gate_keeps_the_complete_legacy_fallback_scope(reply):
    _assert_delivery(reply, False)


@pytest.mark.parametrize("reply,passed", [
    ("Fees: $200\nReserve: $12,345", True),
    ("Fees: $12,345\nReserve: $200", False),
    ("Reserve: $12,345\nTotal: $200", True),
    ("Reserve: not supplied\nTotal: $12,345", False),
    ("Reserve: $12,345\nCorrection: $200", False),
    ("Reserve: $12,345\nnote\nCorrection: $200", False),
    ("Reserve: $12,345\nCorrection: fees are $200", True),
    ("## Reserve\n- Amount: $12,345\n## Fees\n- Amount: $200", True),
    ("## Reserve\n- Amount: not supplied\n## Fees\n- Amount: $12,345", False),
    ("Answer: $12,345", True),
    # Existing heading and target-semicolon limitations are not widened or repaired here.
    ("## Fees\nTotal: $12,345", True),
    ("Reserve: $12,345; Correction: $200", True),
])
def test_specific_target_priority_headings_and_correction_policy_are_unchanged(reply, passed):
    _assert_delivery(reply, passed, field="reserve_usd")


@pytest.mark.parametrize("field,kind,reply,passed", [
    ("total", "amount:USD", "$12,345", True),
    ("total", "amount:USD", "The requested total is $12,345.", True),
    ("total", "amount:USD", "Answer: 12345", False),
    ("total", "amount:USD", "Answer: EUR 12345", False),
    ("total", "amount:USD", "Answer: $123450", False),
    ("total", "amount:USD", "Answer: -$12345", False),
    ("total", "amount:USD", "Answer: ($12345)", False),
    ("count", "number", "Answer: 12345", True),
    ("count", "number", "12345", True),
    ("count", "number", "Answer: $12345", False),
    ("retained_bytes", "number:bytes", "Answer: 12345 bytes", True),
    ("retained_bytes", "number:bytes", "12345 bytes", True),
    ("retained_bytes", "number:bytes", "Answer: 12345 records", False),
    ("retained_bytes", "number:bytes", "Answer: $12345 bytes", False),
])
def test_no_label_legacy_answers_and_numeric_type_boundaries(field, kind, reply, passed):
    _assert_delivery(reply, passed, field=field, kind=kind)


@pytest.mark.parametrize("check,assertion,passed", [("finish", "done", False), ("c", "a", True)])
def test_without_neutral_assignments_anchorless_legacy_fallback_is_unchanged(check, assertion, passed):
    _assert_delivery("Fees: $12,345", passed, check=check, assertion=assertion)


@pytest.mark.parametrize("kind", ["status", "reason"])
def test_non_numeric_types_do_not_enter_the_neutral_gate(kind):
    _assert_delivery("Answer: ready", True, field=kind, kind=kind, expected="ready")


def test_rejected_neutral_rhs_uses_existing_missing_diagnostics_without_foreign_observations():
    contract = _contract()
    reply = "Fees: $12,345\nTotal: not supplied"
    report = evaluate_delivery(contract, reply)
    assert report["passed"] is False
    assert report["evidence"]["missing"] == [{"check": "finish", "assertion": "done", "row": 0, "fields": ["total"]}]
    problem, = diagnose_delivery_missing(contract, reply)
    assert problem["reason"] == "missing_or_untyped_value_in_scope"
    assert "observed" not in problem


def test_successful_gate_preserves_whole_reply_conflict_diagnostics():
    contract = _contract()
    reply = "Fees: $200\nTotal: $12,345"
    assert evaluate_delivery(contract, reply)["passed"] is False
    problem, = diagnose_delivery_missing(contract, reply)
    assert problem["reason"] == "competing_or_wrong_values_in_scope"
    assert problem["observed"] == ["200 USD", "12345 USD"]


def test_number_unit_equation_acceptance_is_not_the_amount_policy():
    _assert_delivery("1 hours + 2 hours = 3 hours", True, field="hours", kind="number:hours", expected=3)
    _assert_delivery("Subtotal $11000 + expense $1345 = total $12345", False)
