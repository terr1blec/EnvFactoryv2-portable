"""Exact elapsed billing, grace-only late fees and immutable correction history."""

import copy

import pytest

from envs_verified.tools.ChargeSheet import ChargeSheet, validate_authoring


BOOKING = "BK-2026-0718-01"
TICKET = "RT-2026-0718-01"


def _terms(**overrides):
    return {
        "booking_reference": BOOKING,
        "member_reference": "AC-2018-0347",
        "fleet_number": "AC-04",
        "scheduled_pickup_at": "2026-07-18T09:00:00-07:00",
        "scheduled_return_at": "2026-07-18T14:00:00-07:00",
        "hourly_rate_cents": 1200,
        "included_miles": 60,
        "excess_mile_rate_cents": 45,
        "late_grace_minutes": 30,
        "late_fee_cents_per_hour": 1500,
        "protection_option_label": "COOP-CARE",
        "protection_fee_cents": 1500,
        "pickup_odometer_miles": 48161,
        "released_at": "2026-07-18T09:00:00-07:00",
        **overrides,
    }


def _sheet(returned_at="2026-07-18T14:20:00-07:00", **overrides):
    sheet = ChargeSheet({})
    assert "snapshot" in sheet.record_booking_snapshot(**_terms(**overrides))
    assert "return_facts" in sheet.record_return_facts(
        return_ticket_reference=TICKET,
        booking_reference=BOOKING,
        fleet_number="AC-04",
        returned_at=returned_at,
        odometer_in_miles=48392,
        condition_summary="Clean return; no new damage.",
        fault_observed=False,
        faults=[],
    )
    return sheet


@pytest.mark.parametrize("returned_at,hours,minutes,late_hours", [
    ("2026-07-18T09:00:00-07:00", 1, 0, 0),
    ("2026-07-18T14:00:00-07:00", 5, 0, 0),
    ("2026-07-18T14:00:00.000001-07:00", 6, 0, 0),
    ("2026-07-18T14:12:00-07:00", 6, 12, 0),
    ("2026-07-18T14:20:00-07:00", 6, 20, 0),
    ("2026-07-18T14:30:00-07:00", 6, 30, 0),
    ("2026-07-18T14:30:00.000001-07:00", 6, 30, 1),
    ("2026-07-18T14:30:59-07:00", 6, 30, 1),
    ("2026-07-18T15:30:00-07:00", 7, 90, 1),
    ("2026-07-18T15:30:00.000001-07:00", 7, 90, 2),
])
def test_preview_and_post_use_exact_started_hours_and_grace(returned_at, hours, minutes, late_hours):
    sheet = _sheet(returned_at)
    opening = sheet.config.model_dump()
    preview = sheet.preview_settlement(BOOKING, TICKET)["preview"]
    assert sheet.config.model_dump() == opening
    assert preview["billed_hours"] == hours
    assert preview["late_minutes"] == minutes
    assert preview["late_hours_charged"] == late_hours
    assert preview["total_cents"] == hours * 1200 + 171 * 45 + late_hours * 1500 + 1500
    posted = sheet.settle_charge(BOOKING, TICKET)["charge"]
    for field in ("billed_hours", "late_minutes", "late_hours_charged", "lines", "total_cents"):
        assert posted[field] == preview[field]
    restored = ChargeSheet(sheet.config.model_dump())
    assert restored.get_settlement(posted["charge_reference"])["charge"] == posted


@pytest.mark.parametrize("grace,fee,late_hours", [(0, 1500, 1), (30, 1500, 0), (90, 1500, 0), (0, 0, 0)])
def test_grace_and_disabled_late_fee_never_waive_actual_usage(grace, fee, late_hours):
    preview = _sheet(late_grace_minutes=grace, late_fee_cents_per_hour=fee).preview_settlement(BOOKING, TICKET)["preview"]
    assert preview["billed_hours"] == 6
    assert preview["lines"][0]["amount_cents"] == 7200
    assert preview["late_minutes"] == 20
    assert preview["late_hours_charged"] == late_hours


def test_effective_pickup_is_release_when_present_and_schedule_otherwise():
    for released_at, hours in [(None, 6), ("2026-07-18T10:00:00-07:00", 5)]:
        preview = _sheet(released_at=released_at).preview_settlement(BOOKING, TICKET)["preview"]
        assert preview["billed_hours"] == hours
        assert preview["late_minutes"] == 20
        assert preview["effective_pickup_at"] == (released_at or _terms()["scheduled_pickup_at"])


def test_allowance_correction_preserves_terms_and_repairs_disputed_history_without_rewriting_it():
    sheet = _sheet()
    posted = sheet.settle_charge(BOOKING, TICKET)["charge"]
    assert posted["billed_hours"] == 6
    assert posted["net_total_cents"] == 16395

    # An imported historical posting can be arithmetically wrong while remaining
    # valid documentary evidence. This is the seed354 5h-vs-6h discrepancy, not
    # permission to mutate its frozen line after loading or to waive hourly use.
    state = sheet.config.model_dump()
    historical = state["settlements"][posted["charge_reference"]]
    historical["billed_hours"] = 5
    historical["lines"][0].update(quantity=5, amount_cents=6000, description="5 billed hours at $12.00 per hour")
    historical.update(subtotal_cents=15195, total_cents=15195, net_total_cents=15195)
    sheet = ChargeSheet(state)
    opening = copy.deepcopy(state)
    assert sheet.get_settlement(posted["charge_reference"])["charge"]["total_cents"] == 15195
    for mode in ("seed", "advance"):
        validate_authoring(state, state, mode)

    before_snapshot = sheet.get_booking_snapshot(BOOKING)["snapshot"]
    corrected = sheet.correct_booking_snapshot(
        correction_reason="Frozen booking quote includes 120 miles, not the transcribed 60.",
        **_terms(included_miles=120),
    )["snapshot"]
    for field, value in _terms().items():
        if field != "included_miles":
            assert corrected[field] == value == before_snapshot[field]
    assert corrected["included_miles"] == 120
    assert sheet.config.model_dump()["settlements"] == opening["settlements"]

    result = sheet.resettle_charge(BOOKING, "Recompute from corrected allowance and actual return time.")["charge"]
    assert result["billed_hours"] == 6
    assert result["late_hours_charged"] == 0
    assert result["excess_miles"] == 111
    assert result["net_total_cents"] == 13695
    assert result["total_cents"] == -1500
    assert result["lines"][0]["line_type"] == "CREDIT"
    old = sheet.get_settlement(posted["charge_reference"])["charge"]
    assert old["status"] == "SUPERSEDED"
    for field in ("billed_hours", "lines", "subtotal_cents", "total_cents", "settled_at", "snapshot_id"):
        assert old[field] == historical[field]
    assert sheet.config.model_dump()["return_facts"] == opening["return_facts"]
    assert ChargeSheet(sheet.config.model_dump()).get_settlement(posted["charge_reference"])["charge"] == old
    validate_authoring(opening, sheet.config.model_dump(), "advance")
    unchanged = sheet.config.model_dump()
    assert sheet.resettle_charge(BOOKING, "Same calculation")["error"]["code"] == "conflict"
    assert sheet.config.model_dump() == unchanged


def test_sequential_return_corrections_keep_all_evidence_and_price_current_facts():
    sheet = _sheet()
    original = sheet.settle_charge(BOOKING, TICKET)["charge"]
    first_facts = next(iter(sheet.config.return_facts.values())).model_dump()
    prior = first_facts
    for odometer in (48300, 48215):
        current = sheet.correct_return_facts(
            TICKET, "Dashboard transcription corrected", "2026-07-18T14:20:00-07:00",
            odometer, "Clean return; no new damage.", False, [],
        )["return_facts"]
        assert current["supersedes_return_facts_id"] == prior["return_facts_id"]
        retained = sheet.config.return_facts[prior["return_facts_id"]].model_dump()
        assert retained == {**prior, "status": "SUPERSEDED"}
        prior = current
    assert sheet.get_settlement(original["charge_reference"])["charge"] == original
    corrected = sheet.resettle_charge(BOOKING, "Use final corrected dashboard reading")["charge"]
    assert corrected["return_facts_id"] == current["return_facts_id"]
    assert corrected["miles_driven"] == 54
    assert corrected["excess_miles"] == 0
    assert corrected["billed_hours"] == 6
    assert corrected["net_total_cents"] == 8700
    assert corrected["total_cents"] == 8700 - original["net_total_cents"]
    assert len(sheet.config.return_facts) == 3
