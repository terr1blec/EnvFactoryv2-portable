"""Supplier units survive the public intake, correction and reissue routes."""

import pytest
from pydantic import ValidationError

from envs_verified.tools.VendorPortal import VendorPortal


def _credit_args(unit="EA"):
    return {
        "supplier_reference": "SUP-0001",
        "vendor_bill_number": "CN-UNIT-TEST",
        "applies_to_vendor_bill_number": "NW-4471",
        "document_date": "2026-07-18",
        "source_channel": "email_attachment",
        "stated_total": 19.20,
        "stated_credit_status": "not_stated",
        "lines": [{
            "line_number": 1, "description": "Short shipment",
            "quantity": 2, "unit_of_measure": unit, "unit_price": 9.60,
            "credit_reason_code": "short_shipment", "related_bill_line_number": 7,
        }],
    }


def _read(portal, reference):
    return portal.get_submission(submission_reference=reference)["submissions"][0]


@pytest.mark.parametrize("unit", ["EA", "CS", "PK", "KG", "LB"])
def test_recorded_credit_preserves_supplied_unit_after_reload(unit):
    portal = VendorPortal({})
    recorded = portal.record_credit_submission(**_credit_args(unit))["submission"]
    reference = recorded["submission_reference"]
    assert recorded["lines"][0]["unit_of_measure"] == unit
    assert recorded["line_total"] == 19.20
    state = portal.config.model_dump(mode="json")
    assert state["submissions"][reference]["credit_lines"][0]["unit_of_measure"] == unit
    restored = VendorPortal(state)
    assert _read(restored, reference)["lines"][0]["unit_of_measure"] == unit
    # The linked bill's CS unit is not substituted for what this supplier submitted.
    assert _read(restored, "SUB-000102")["lines"][0]["unit_of_measure"] == "CS"


def test_credit_draft_promotion_and_correction_preserve_unit_history():
    portal = VendorPortal({})
    args = _credit_args("PK")
    draft = portal.save_submission_draft(document_type="credit_note", **args)["draft"]
    reference = draft["submission_reference"]
    assert _read(portal, reference)["lines"][0]["unit_of_measure"] == "PK"
    recorded = portal.record_credit_submission(submission_reference=reference, **args)["submission"]
    assert recorded["status"] == "recorded"
    assert recorded["lines"][0]["unit_of_measure"] == "PK"
    corrected = portal.correct_submission_line(
        submission_reference=reference, line_number=1,
        reason_code="wrong_unit", unit_of_measure="EA",
    )
    assert corrected["line"]["unit_of_measure"] == "EA"
    assert corrected["line_total"] == 19.20
    event = corrected["events"][0]
    assert (event["field_name"], event["previous_value"], event["new_value"]) == (
        "lines[1].unit_of_measure", "PK", "EA",
    )
    restored = VendorPortal(portal.config.model_dump(mode="json"))
    assert _read(restored, reference)["lines"][0]["unit_of_measure"] == "EA"
    assert event in restored.list_submission_events(submission_reference=reference)["items"]


@pytest.mark.parametrize("replacement_unit", [None, "KG"])
def test_credit_reissue_keeps_prior_unit_and_preserves_replacement_unit(replacement_unit):
    portal = VendorPortal({})
    original = portal.record_credit_submission(**_credit_args("EA"))["submission"]
    reference = original["submission_reference"]
    args = {} if replacement_unit is None else {"lines": _credit_args(replacement_unit)["lines"]}
    reissued = portal.supersede_submission(
        submission_reference=reference, reason_code="supplier_reissued",
        note="Supplier corrected the credit document", **args,
    )
    replacement = reissued["replacement"]["submission_reference"]
    restored = VendorPortal(portal.config.model_dump(mode="json"))
    old, new = _read(restored, reference), _read(restored, replacement)
    assert old["status"] == "superseded"
    assert old["lines"][0]["unit_of_measure"] == "EA"
    assert new["status"] == "recorded"
    assert new["supersedes_submission_reference"] == reference
    assert new["lines"][0]["unit_of_measure"] == (replacement_unit or "EA")
    assert new["line_total"] == original["line_total"]


@pytest.mark.parametrize("unit", [None, "issued", "BOX"])
def test_invalid_credit_unit_cannot_mutate_state(unit):
    portal = VendorPortal({})
    before = portal.config.model_dump(mode="json")
    args = _credit_args(unit)
    if unit is None:
        del args["lines"][0]["unit_of_measure"]
    refusal = portal.record_credit_submission(**args)
    assert refusal["error"]["code"] == "INVALID_UNIT"
    assert portal.config.model_dump(mode="json") == before


def test_credit_state_without_unit_is_not_silently_filled_from_bill():
    state = VendorPortal({}).config.model_dump(mode="json")
    del state["submissions"]["SUB-000102"]["credit_lines"][0]["unit_of_measure"]
    with pytest.raises(ValidationError):
        VendorPortal(state)


def test_credit_status_does_not_acquire_unsupported_issued_alias():
    portal = VendorPortal({})
    before = portal.config.model_dump(mode="json")
    args = _credit_args()
    args["stated_credit_status"] = "ISSUED"
    refusal = portal.record_credit_submission(**args)
    assert refusal["error"]["field"] == "stated_credit_status"
    assert portal.config.model_dump(mode="json") == before
