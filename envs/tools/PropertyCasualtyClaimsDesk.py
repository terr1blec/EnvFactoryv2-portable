"""Property & Casualty Claims Desk.

A carrier-side property & casualty claim-adjustment desk for a single insurer,
reproducing the Socotra Insurance Suite claim object model (policy projection ->
claim -> subclaim -> peril reserve -> payable -> ledger) and binding every state
advance to state fair-claim-settlement clock statutes.

Policies, exposures and perils are a *read-only projection* of the policy
administration system.  The desk owns claims, subclaims, dual loss/expense
reserves, payables and their ledgers, notices, documents, activities, SIU
referrals, regulatory inquiries and recoveries.  Every dated obligation is
derived on demand against ``AdjustingProfile.today`` and the holiday calendar.

A deterministic fixture (policies, licensed adjusters and a working claim set)
is populated into every fresh state so that the whole workflow -- claim intake,
reserving, payment, denial, closure, reopen, inquiries and recoveries -- is
reachable from the start.
"""

from __future__ import annotations

import datetime as _dt
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Deterministic helpers
# ---------------------------------------------------------------------------

_CENT = Decimal("0.01")


def _money(value) -> str:
    """Render a value as a 2-decimal money string."""
    return f"{Decimal(str(value)).quantize(_CENT, rounding=ROUND_HALF_UP):.2f}"


def _amount(value) -> Decimal:
    """Parse a money value, raising ValueError on malformed input."""
    if value is None:
        raise ValueError("amount is required")
    text = str(value).strip()
    if not text:
        raise ValueError("amount is required")
    dec = Decimal(text)
    if not dec.is_finite():
        raise ValueError("amount must be finite")
    return dec


def _as_date(value: str) -> _dt.date:
    """Parse the date portion of an ISO-8601 date or timestamp."""
    return _dt.date.fromisoformat(str(value)[:10])


def _days_between(start: str, end: str) -> int:
    return (_as_date(end) - _as_date(start)).days


def _add_years(value: _dt.date, years: int) -> _dt.date:
    try:
        return value.replace(year=value.year + years)
    except ValueError:  # 29 February fallback
        return value.replace(year=value.year + years, day=28)


# ---------------------------------------------------------------------------
# Reference data (shipped code tables -- immutable, never part of state)
# ---------------------------------------------------------------------------

_JURISDICTION_RULES = [
    {
        "state": "CA", "ack_days": 15, "ack_basis": "calendar",
        "decision_days": 40, "decision_basis": "calendar", "decision_start": "proof_of_claim",
        "status_letter_days": 30, "payment_days": 30, "payment_basis": "calendar",
        "inquiry_response_days": 15, "inquiry_response_basis": "business",
        "fraud_extension_days": 80, "late_interest_rate": None, "late_interest_basis": None,
        "sol_years": 2,
        "ack_authority": "10 CCR § 2695.5(b)", "decision_authority": "10 CCR § 2695.7(b)",
        "payment_authority": "10 CCR § 2695.7(h)", "sol_authority": "Cal. Civ. Proc. Code § 335.1",
        "authority": "10 CCR §§ 2695.5(b), 2695.7(b),(c)(1),(h),(k)",
    },
    {
        "state": "TX", "ack_days": 15, "ack_basis": "calendar",
        "decision_days": 15, "decision_basis": "business", "decision_start": "all_requested_items_received",
        "status_letter_days": 30, "payment_days": 5, "payment_basis": "business",
        "inquiry_response_days": 15, "inquiry_response_basis": "business",
        "fraud_extension_days": None, "late_interest_rate": "0.18", "late_interest_basis": "annual",
        "sol_years": 2,
        "ack_authority": "Tex. Ins. Code § 542.055", "decision_authority": "Tex. Ins. Code § 542.056",
        "payment_authority": "Tex. Ins. Code § 542.057", "sol_authority": "Tex. Civ. Prac. & Rem. Code § 16.003",
        "authority": "Tex. Ins. Code §§ 542.055–542.057, 542.060; 28 TAC § 21.203",
    },
    {
        "state": "FL", "ack_days": 7, "ack_basis": "calendar",
        "decision_days": 60, "decision_basis": "calendar", "decision_start": "notice_of_claim",
        "status_letter_days": 30, "payment_days": 60, "payment_basis": "calendar",
        "inquiry_response_days": 20, "inquiry_response_basis": "business",
        "fraud_extension_days": None, "late_interest_rate": "0.06", "late_interest_basis": "annual",
        "sol_years": 4,
        "ack_authority": "Fla. Stat. § 627.70131(5)(a)", "decision_authority": "Fla. Stat. § 627.70131(5)(a)",
        "payment_authority": "Fla. Stat. § 627.70131(5)(a)", "sol_authority": "Fla. Stat. § 95.11(3)",
        "authority": "Fla. Stat. § 627.70131",
    },
    {
        "state": "NY", "ack_days": 15, "ack_basis": "business",
        "decision_days": 30, "decision_basis": "business", "decision_start": "proof_of_loss",
        "status_letter_days": 30, "payment_days": 30, "payment_basis": "calendar",
        "inquiry_response_days": 15, "inquiry_response_basis": "business",
        "fraud_extension_days": None, "late_interest_rate": "0.02", "late_interest_basis": "monthly",
        "sol_years": 3,
        "ack_authority": "11 NYCRR § 216.4(a)", "decision_authority": "11 NYCRR § 216.5",
        "payment_authority": "11 NYCRR § 216.6", "sol_authority": "N.Y. C.P.L.R. § 214",
        "authority": "11 NYCRR §§ 216.4(a), 216.5, 216.6; N.Y. Ins. Law § 5106",
    },
    {
        "state": "VT", "ack_days": 10, "ack_basis": "business",
        "decision_days": 15, "decision_basis": "business", "decision_start": "proof_of_loss",
        "status_letter_days": 30, "payment_days": 10, "payment_basis": "business",
        "inquiry_response_days": 15, "inquiry_response_basis": "business",
        "fraud_extension_days": None, "late_interest_rate": None, "late_interest_basis": None,
        "sol_years": 3,
        "ack_authority": "Vt. Reg. I-1979-02 § 5A", "decision_authority": "Vt. Reg. I-1979-02 § 6A",
        "payment_authority": "Vt. Reg. I-1979-02 § 6G", "sol_authority": "12 V.S.A. § 512",
        "authority": "Reg. I-1979-02 §§ 5–6; 8 V.S.A. §§ 3868, 4724",
    },
    {
        "state": "KS", "ack_days": 10, "ack_basis": "working",
        "decision_days": None, "decision_basis": "calendar", "decision_start": "notice_of_claim",
        "status_letter_days": 30, "payment_days": None, "payment_basis": "calendar",
        "inquiry_response_days": 15, "inquiry_response_basis": "business",
        "fraud_extension_days": None, "late_interest_rate": None, "late_interest_basis": None,
        "sol_years": 2,
        "ack_authority": "K.A.R. 40-1-34", "decision_authority": "K.A.R. 40-1-34",
        "payment_authority": "K.A.R. 40-1-34", "sol_authority": "Kan. Stat. § 60-513",
        "authority": "K.A.R. 40-1-34",
    },
    {
        "state": "MN", "ack_days": None, "ack_basis": "calendar",
        "decision_days": 30, "decision_basis": "business", "decision_start": "notification",
        "status_letter_days": 30, "payment_days": None, "payment_basis": "calendar",
        "inquiry_response_days": 15, "inquiry_response_basis": "business",
        "fraud_extension_days": None, "late_interest_rate": None, "late_interest_basis": None,
        "sol_years": 6,
        "ack_authority": "Minn. Stat. § 72A.201", "decision_authority": "Minn. Stat. § 72A.201",
        "payment_authority": "Minn. Stat. § 72A.201", "sol_authority": "Minn. Stat. § 541.05",
        "authority": "Minn. Stat. § 72A.201",
    },
    {
        "state": "GA", "ack_days": 15, "ack_basis": "calendar",
        "decision_days": 60, "decision_basis": "calendar", "decision_start": "notification",
        "status_letter_days": 30, "payment_days": None, "payment_basis": "calendar",
        "inquiry_response_days": 15, "inquiry_response_basis": "business",
        "fraud_extension_days": None, "late_interest_rate": None, "late_interest_basis": None,
        "sol_years": 2,
        "ack_authority": "O.C.G.A. § 33-6-34", "decision_authority": "O.C.G.A. § 33-6-34",
        "payment_authority": "O.C.G.A. § 33-6-34", "sol_authority": "O.C.G.A. § 9-3-33",
        "authority": "O.C.G.A. § 33-6-34",
    },
    {
        "state": "WA", "ack_days": None, "ack_basis": "calendar",
        "decision_days": 30, "decision_basis": "calendar", "decision_start": "notification",
        "status_letter_days": 30, "payment_days": None, "payment_basis": "calendar",
        "inquiry_response_days": 15, "inquiry_response_basis": "business",
        "fraud_extension_days": None, "late_interest_rate": None, "late_interest_basis": None,
        "sol_years": 3,
        "ack_authority": "RCW 48.30.015", "decision_authority": "RCW 48.30.015",
        "payment_authority": "RCW 48.30.015", "sol_authority": "RCW 4.16.080",
        "authority": "RCW 48.30.015",
    },
    {
        "state": "DE", "ack_days": 10, "ack_basis": "working",
        "decision_days": None, "decision_basis": "calendar", "decision_start": "notice_of_loss",
        "status_letter_days": 30, "payment_days": None, "payment_basis": "calendar",
        "inquiry_response_days": 15, "inquiry_response_basis": "business",
        "fraud_extension_days": None, "late_interest_rate": None, "late_interest_basis": None,
        "sol_years": 2,
        "ack_authority": "18 DE Admin. Code 902", "decision_authority": "18 DE Admin. Code 902",
        "payment_authority": "18 DE Admin. Code 902", "sol_authority": "10 Del. C. § 8106",
        "authority": "18 DE Admin. Code 902 (NAIC Model #902 adoption)",
    },
    {
        "state": "NAIC-DEFAULT", "ack_days": 15, "ack_basis": "calendar",
        "decision_days": 30, "decision_basis": "calendar", "decision_start": "notification",
        "status_letter_days": 30, "payment_days": 30, "payment_basis": "calendar",
        "inquiry_response_days": 15, "inquiry_response_basis": "business",
        "fraud_extension_days": None, "late_interest_rate": None, "late_interest_basis": None,
        "sol_years": 2,
        "ack_authority": "NAIC Model #900", "decision_authority": "NAIC Model #900",
        "payment_authority": "NAIC Model #902-1", "sol_authority": "underlying tort limitation",
        "authority": "NAIC Model #900; Model #902-1",
    },
    {
        "state": "IL", "ack_days": 21, "ack_basis": "calendar",
        "decision_days": 30, "decision_basis": "calendar", "decision_start": "notification",
        "status_letter_days": 30, "payment_days": 30, "payment_basis": "calendar",
        "inquiry_response_days": 15, "inquiry_response_basis": "business",
        "fraud_extension_days": None, "late_interest_rate": None, "late_interest_basis": None,
        "sol_years": 2,
        "ack_authority": "215 ILCS 5/154.6", "decision_authority": "215 ILCS 5/154.6",
        "payment_authority": "215 ILCS 5/154.6", "sol_authority": "735 ILCS 5/13-202",
        "authority": "215 ILCS 5/154.6 (UCSPA) — configured default",
    },
    {
        "state": "PA", "ack_days": 10, "ack_basis": "calendar",
        "decision_days": 30, "decision_basis": "calendar", "decision_start": "notification",
        "status_letter_days": 30, "payment_days": 30, "payment_basis": "calendar",
        "inquiry_response_days": 15, "inquiry_response_basis": "business",
        "fraud_extension_days": None, "late_interest_rate": None, "late_interest_basis": None,
        "sol_years": 2,
        "ack_authority": "40 P.S. § 1171.5", "decision_authority": "40 P.S. § 1171.5",
        "payment_authority": "40 P.S. § 1171.5", "sol_authority": "42 Pa. C.S. § 5524",
        "authority": "40 P.S. § 1171.5 (UCSPA) — configured default",
    },
    {
        "state": "OH", "ack_days": 21, "ack_basis": "calendar",
        "decision_days": 30, "decision_basis": "calendar", "decision_start": "notification",
        "status_letter_days": 30, "payment_days": 30, "payment_basis": "calendar",
        "inquiry_response_days": 15, "inquiry_response_basis": "business",
        "fraud_extension_days": None, "late_interest_rate": None, "late_interest_basis": None,
        "sol_years": 2,
        "ack_authority": "R.C. 3901.21", "decision_authority": "R.C. 3901.21",
        "payment_authority": "R.C. 3901.21", "sol_authority": "R.C. 2305.10",
        "authority": "R.C. 3901.21 (UCSPA) — configured default",
    },
    {
        "state": "VA", "ack_days": 10, "ack_basis": "calendar",
        "decision_days": 30, "decision_basis": "calendar", "decision_start": "notification",
        "status_letter_days": 30, "payment_days": 30, "payment_basis": "calendar",
        "inquiry_response_days": 15, "inquiry_response_basis": "business",
        "fraud_extension_days": None, "late_interest_rate": None, "late_interest_basis": None,
        "sol_years": 2,
        "ack_authority": "Va. Code § 38.2-510", "decision_authority": "Va. Code § 38.2-510",
        "payment_authority": "Va. Code § 38.2-510", "sol_authority": "Va. Code § 8.01-243",
        "authority": "Va. Code § 38.2-510 (UCSPA) — configured default",
    },
    {
        "state": "NC", "ack_days": 30, "ack_basis": "calendar",
        "decision_days": 30, "decision_basis": "calendar", "decision_start": "notification",
        "status_letter_days": 30, "payment_days": 30, "payment_basis": "calendar",
        "inquiry_response_days": 15, "inquiry_response_basis": "business",
        "fraud_extension_days": None, "late_interest_rate": None, "late_interest_basis": None,
        "sol_years": 3,
        "ack_authority": "N.C.G.S. § 58-63-15", "decision_authority": "N.C.G.S. § 58-63-15",
        "payment_authority": "N.C.G.S. § 58-63-15", "sol_authority": "N.C.G.S. § 1-52",
        "authority": "N.C.G.S. § 58-63-15 (UCSPA) — configured default",
    },
]

_LINES_OF_BUSINESS = [
    {"code": "01", "description": "Fire"},
    {"code": "02.1", "description": "Allied Lines"},
    {"code": "03", "description": "Farmowners Multiple Peril"},
    {"code": "04", "description": "Homeowners Multiple Peril"},
    {"code": "05", "description": "Commercial Multiple Peril (non-liability)"},
    {"code": "05.1", "description": "Commercial Multiple Peril (liability)"},
    {"code": "08", "description": "Ocean Marine"},
    {"code": "09", "description": "Inland Marine"},
    {"code": "10", "description": "Financial Guaranty"},
    {"code": "11", "description": "Medical Malpractice"},
    {"code": "12", "description": "Earthquake"},
    {"code": "13", "description": "Group Accident & Health"},
    {"code": "16", "description": "Workers' Compensation"},
    {"code": "17", "description": "Other Liability"},
    {"code": "18", "description": "Products Liability"},
    {"code": "19.2", "description": "Other Commercial Auto Liability"},
    {"code": "19.3", "description": "Commercial Auto Physical Damage"},
    {"code": "21", "description": "Auto Physical Damage"},
    {"code": "22", "description": "Aircraft (all perils)"},
    {"code": "23", "description": "Fidelity"},
    {"code": "24", "description": "Surety"},
    {"code": "26", "description": "Burglary and Theft"},
    {"code": "27", "description": "Boiler and Machinery"},
    {"code": "28", "description": "Credit"},
]

_LOSS_CAUSE_CODES = [
    {"code": "fire_or_lightning", "description": "Fire or lightning"},
    {"code": "windstorm_or_hail", "description": "Windstorm or hail"},
    {"code": "explosion", "description": "Explosion"},
    {"code": "riot_or_civil_commotion", "description": "Riot or civil commotion"},
    {"code": "aircraft", "description": "Aircraft"},
    {"code": "vehicles", "description": "Vehicles"},
    {"code": "smoke", "description": "Smoke"},
    {"code": "vandalism_or_malicious_mischief", "description": "Vandalism or malicious mischief"},
    {"code": "theft", "description": "Theft"},
    {"code": "falling_objects", "description": "Falling objects"},
    {"code": "weight_of_ice_snow_or_sleet", "description": "Weight of ice, snow or sleet"},
    {"code": "accidental_discharge_of_water_or_steam", "description": "Accidental discharge or overflow of water or steam"},
    {"code": "freezing", "description": "Sudden and accidental tearing apart, cracking, burning or bulging"},
    {"code": "sudden_tearing_puffing_burning", "description": "Sudden tearing, puffing or burning"},
    {"code": "sudden_damage_from_artificial_electrical_current", "description": "Sudden damage from artificially generated electrical current"},
    {"code": "collision", "description": "Collision"},
    {"code": "other_than_collision", "description": "Other than collision"},
    {"code": "bodily_injury_liability", "description": "Bodily injury liability"},
    {"code": "property_damage_liability", "description": "Property damage liability"},
    {"code": "personal_injury_protection", "description": "Personal injury protection"},
    {"code": "uninsured_underinsured_motorist", "description": "Uninsured / underinsured motorist"},
    {"code": "medical_payments", "description": "Medical payments"},
    {"code": "premises_liability", "description": "Premises liability"},
]

_NOTICE_BASIS = {
    "acknowledgment": "10 CCR § 2695.5(b); 11 NYCRR § 216.4(a); Vt. Reg. § 5A",
    "status_update": "10 CCR § 2695.7(c)(1)",
    "request_for_information": "Tex. Ins. Code § 542.055",
    "statute_of_limitations_notice": "10 CCR § 2695.7(f)",
    "denial_letter": "10 CCR § 2695.7(b); Vt. Reg. I-1979-02 § 6A",
    "settlement_offer": "UCSPA fair-settlement standards",
    "tender_of_payment": "10 CCR § 2695.7(h)",
    "fraud_referral_notice": "Cal. Ins. Code § 1872.4",
    "subrogation_demand": "carrier recovery practice",
    "regulatory_response": "Vt. Reg. I-1979-02 § 5C",
}

_NOTICE_TYPE_CODES = [
    {"code": "acknowledgment", "statutory_basis": _NOTICE_BASIS["acknowledgment"], "satisfied_clock": "acknowledgment"},
    {"code": "status_update", "statutory_basis": _NOTICE_BASIS["status_update"], "satisfied_clock": "status_letter"},
    {"code": "request_for_information", "statutory_basis": _NOTICE_BASIS["request_for_information"], "satisfied_clock": "correspondence_response"},
    {"code": "denial_letter", "statutory_basis": _NOTICE_BASIS["denial_letter"], "satisfied_clock": "coverage_decision"},
    {"code": "statute_of_limitations_notice", "statutory_basis": _NOTICE_BASIS["statute_of_limitations_notice"], "satisfied_clock": None},
    {"code": "settlement_offer", "statutory_basis": _NOTICE_BASIS["settlement_offer"], "satisfied_clock": None},
    {"code": "tender_of_payment", "statutory_basis": _NOTICE_BASIS["tender_of_payment"], "satisfied_clock": "payment_tender"},
    {"code": "fraud_referral_notice", "statutory_basis": _NOTICE_BASIS["fraud_referral_notice"], "satisfied_clock": "siu_referral"},
    {"code": "subrogation_demand", "statutory_basis": _NOTICE_BASIS["subrogation_demand"], "satisfied_clock": "subrogation_sol"},
    {"code": "regulatory_response", "statutory_basis": _NOTICE_BASIS["regulatory_response"], "satisfied_clock": "regulatory_inquiry_response"},
]

_DOCUMENT_TYPE_CODES = [
    {"code": "proof_of_claim", "triggers_clock": "coverage_decision", "description": "Starts the coverage-decision clock (10 CCR § 2695.7(b))"},
    {"code": "sworn_proof_of_loss", "triggers_clock": "coverage_decision", "description": "Starts the decision clock (Vt. § 6A)"},
    {"code": "executed_release", "triggers_clock": "payment_tender", "description": "Starts the payment clock where a release is required (10 CCR § 2695.7(h))"},
    {"code": "settlement_agreement", "triggers_clock": "payment_tender", "description": "Starts the payment clock"},
    {"code": "police_report", "triggers_clock": None, "description": "No clock"},
    {"code": "fire_report", "triggers_clock": None, "description": "No clock"},
    {"code": "scene_photographs", "triggers_clock": None, "description": "No clock"},
    {"code": "repair_estimate", "triggers_clock": None, "description": "No clock"},
    {"code": "independent_adjuster_report", "triggers_clock": None, "description": "No clock"},
    {"code": "medical_records", "triggers_clock": None, "description": "No clock"},
    {"code": "medical_bills", "triggers_clock": None, "description": "No clock"},
    {"code": "recorded_statement", "triggers_clock": None, "description": "No clock"},
    {"code": "euo_transcript", "triggers_clock": None, "description": "No clock"},
    {"code": "title_report", "triggers_clock": None, "description": "No clock"},
    {"code": "death_certificate", "triggers_clock": None, "description": "No clock"},
    {"code": "vendor_invoice", "triggers_clock": None, "description": "No clock"},
]

_COVERAGE_DISPOSITION_CODES = [
    {"code": "accepted", "description": "Coverage accepted"},
    {"code": "partially_accepted", "description": "Coverage partially accepted"},
    {"code": "denied", "description": "Coverage denied"},
    {"code": "reservation_of_rights", "description": "Reservation of rights"},
    {"code": "withdrawn_by_claimant", "description": "Withdrawn by claimant"},
    {"code": "no_coverage_policy_not_in_force", "description": "No coverage — policy not in force"},
]

_DENIAL_REASON_CODES = [
    {"code": "policy_lapsed_nonpayment", "description": "Policy lapsed for non-payment"},
    {"code": "loss_outside_policy_period", "description": "Loss outside the policy period"},
    {"code": "policy_cancelled_before_loss", "description": "Policy cancelled before the loss"},
    {"code": "peril_excluded_by_endorsement", "description": "Peril excluded by endorsement"},
    {"code": "insured_failed_to_cooperate", "description": "Insured failed to cooperate"},
    {"code": "material_misrepresentation_on_application", "description": "Material misrepresentation on the application"},
    {"code": "no_insurable_interest", "description": "No insurable interest"},
    {"code": "late_notice_prejudicial", "description": "Late notice, prejudicial"},
    {"code": "wear_tear_or_gradual_deterioration", "description": "Wear and tear or gradual deterioration"},
    {"code": "faulty_workmanship_or_maintenance", "description": "Faulty workmanship or maintenance"},
    {"code": "intentional_act_by_insured", "description": "Intentional act by the insured"},
    {"code": "business_use_exclusion", "description": "Business-use exclusion"},
    {"code": "driver_or_vehicle_not_covered", "description": "Driver or vehicle not covered"},
    {"code": "failure_to_mitigate_damages", "description": "Failure to mitigate damages"},
    {"code": "failure_to_submit_proof_of_loss", "description": "Failure to submit proof of loss"},
    {"code": "claim_withdrawn_or_released", "description": "Claim withdrawn or released"},
]

_CLOSURE_REASON_CODES = [
    {"code": "paid_full_and_final", "description": "Paid full and final"},
    {"code": "paid_partial_agreed", "description": "Paid partial as agreed"},
    {"code": "denied_upheld", "description": "Denial upheld"},
    {"code": "no_coverage", "description": "No coverage"},
    {"code": "withdrawn_by_claimant", "description": "Withdrawn by claimant"},
    {"code": "duplicate_of_existing_claim", "description": "Duplicate of an existing claim"},
    {"code": "opened_in_error", "description": "Opened in error"},
    {"code": "transferred_to_other_carrier", "description": "Transferred to another carrier"},
    {"code": "paid_under_reservation", "description": "Paid under reservation of rights"},
    {"code": "subrogated_and_closed", "description": "Subrogated and closed"},
]

_REOPEN_REASON_CODES = [
    {"code": "supplemental_property_damage", "description": "Supplemental property damage"},
    {"code": "newly_discovered_damage", "description": "Newly discovered damage"},
    {"code": "additional_medical_treatment", "description": "Additional medical treatment"},
    {"code": "erroneous_closure", "description": "Erroneous closure"},
    {"code": "recovery_activity_pending", "description": "Recovery activity pending"},
    {"code": "regulatory_direction", "description": "Regulatory direction"},
]

_ACTIVITY_TYPE_CODES = [
    {"code": "fnol_taken", "description": "FNOL taken"},
    {"code": "contact_insured", "description": "Contact with the insured"},
    {"code": "contact_claimant", "description": "Contact with the claimant"},
    {"code": "contact_repair_shop", "description": "Contact with a repair shop"},
    {"code": "scene_inspection", "description": "Scene inspection"},
    {"code": "recorded_statement", "description": "Recorded statement"},
    {"code": "examination_under_oath", "description": "Examination under oath"},
    {"code": "medical_record_review", "description": "Medical record review"},
    {"code": "independent_expert_review", "description": "Independent expert review"},
    {"code": "coverage_analysis", "description": "Coverage analysis"},
    {"code": "reserve_set", "description": "Reserve set"},
    {"code": "payment_issued", "description": "Payment issued"},
    {"code": "siu_review", "description": "SIU review"},
    {"code": "subrogation_assessment", "description": "Subrogation assessment"},
    {"code": "file_review", "description": "File review"},
]

_SIU_INDICATOR_CODES = [
    {"code": "loss_shortly_after_policy_inception", "description": "Loss shortly after policy inception"},
    {"code": "prior_similar_loss_history", "description": "Prior similar loss history"},
    {"code": "multiple_claims_similar_incidents", "description": "Multiple claims for similar incidents"},
    {"code": "cash_purchase_of_claimed_items", "description": "Cash purchase of claimed items"},
    {"code": "receipts_for_claimed_items_missing", "description": "Receipts for claimed items missing"},
    {"code": "seasonal_or_high_value_inventory_loss", "description": "Seasonal or high-value inventory loss"},
    {"code": "no_police_report_or_delayed_reporting", "description": "No police report or delayed reporting"},
    {"code": "claimant_reluctant_to_provide_records", "description": "Claimant reluctant to provide records"},
    {"code": "refusal_of_recorded_statement_or_euo", "description": "Refusal of recorded statement or EUO"},
    {"code": "property_reported_stolen_then_recovered_burned", "description": "Property reported stolen then recovered burned"},
    {"code": "damage_inconsistent_with_reported_cause", "description": "Damage inconsistent with reported cause"},
    {"code": "vehicle_theft_with_keys_left_in_ignition", "description": "Vehicle theft with keys left in ignition"},
    {"code": "high_severity_injury_with_minimal_property_damage", "description": "High severity injury with minimal property damage"},
    {"code": "staged_accident_indicators", "description": "Staged accident indicators"},
    {"code": "insured_and_claimant_related", "description": "Insured and claimant related"},
    {"code": "claimant_knowledgeable_of_insurance_terminology", "description": "Claimant knowledgeable of insurance terminology"},
    {"code": "medical_billing_pattern_indicators", "description": "Medical billing pattern indicators"},
]

_PAYMENT_METHOD_CODES = [
    {"code": "paper_check", "description": "Paper check"},
    {"code": "two_party_check_mortgagee", "description": "Two-party check with mortgagee"},
    {"code": "ach_direct_deposit", "description": "ACH direct deposit"},
    {"code": "eft", "description": "Electronic funds transfer"},
    {"code": "virtual_card", "description": "Virtual card"},
    {"code": "prepaid_debit_card", "description": "Prepaid debit card"},
    {"code": "draft", "description": "Draft"},
    {"code": "direct_pay_repair_facility", "description": "Direct pay to repair facility"},
    {"code": "direct_pay_medical_provider", "description": "Direct pay to medical provider"},
]

_PAYMENT_REVERSAL_REASONS = [
    {"code": "issued_in_error", "description": "Issued in error"},
    {"code": "duplicate_payment", "description": "Duplicate payment"},
    {"code": "overpayment_recovered", "description": "Overpayment recovered"},
    {"code": "returned_nsf", "description": "Returned NSF"},
    {"code": "canceled_at_claimant_request", "description": "Canceled at claimant request"},
    {"code": "payee_deceased", "description": "Payee deceased"},
    {"code": "recovery_offset_applied", "description": "Recovery offset applied"},
    {"code": "fraud_recovery", "description": "Fraud recovery"},
]

_REGULATORY_INQUIRY_TYPES = [
    {"code": "market_conduct", "description": "Market-conduct inquiry"},
    {"code": "consumer_complaint", "description": "Consumer complaint"},
    {"code": "department_inquiry", "description": "Department of insurance inquiry"},
    {"code": "document_request", "description": "Document request"},
    {"code": "examination_follow_up", "description": "Examination follow-up"},
]

_RECOVERY_TYPE_CODES = [
    {"code": "subrogation", "description": "Subrogation"},
    {"code": "salvage", "description": "Salvage"},
    {"code": "third_party_liability", "description": "Third-party liability"},
    {"code": "deductible_recovery", "description": "Deductible recovery"},
]

_STRUCTURES = [
    {"name": "claim_statuses", "values": ["pending", "open", "closed"]},
    {"name": "sub_claim_statuses", "values": ["open", "closed"]},
    {"name": "reserve_change_types", "values": [
        "reserve.opened", "reserve.updated", "reserve.closed", "reserve.reopened",
        "payable.created", "payable.reversed"]},
    {"name": "reserve_statuses", "values": ["opened", "updated", "closed", "reopened"]},
    {"name": "payable_statuses", "values": ["created", "cleared", "reversed"]},
    {"name": "adjuster_authority_tiers", "values": [
        "T1 2500", "T2 10000", "T3 50000", "T4 250000", "T5 unlimited"]},
    {"name": "adjuster_statuses", "values": ["active", "on_leave", "inactive"]},
    {"name": "recovery_statuses", "values": ["identified", "demand_sent", "negotiation", "recovered"]},
    {"name": "notice_methods", "values": ["mail", "email", "portal", "phone_documented"]},
    {"name": "deadline_kinds", "values": [
        "acknowledgment", "coverage_decision", "status_letter", "payment_tender",
        "regulatory_inquiry_response", "siu_referral", "subrogation_sol",
        "reopen_window", "record_retention"]},
    {"name": "deadline_rules", "values": [
        "acknowledgment -> notification_timestamp + jurisdiction ack window",
        "coverage_decision -> proof_of_claim.received_at + jurisdiction decision window",
        "payment_tender -> decided_at (+ release receipt where a release is required) + payment window",
        "status_letter -> last status update + 30 calendar days",
        "regulatory_inquiry_response -> inquiry.received_at + jurisdiction inquiry window",
        "siu_referral -> notification_timestamp + policy_windows.siu_referral_days",
        "subrogation_sol -> incident_timestamp + jurisdiction sol_years",
        "reopen_window -> closed_at + policy_windows.reopen_window_days",
        "record_retention -> closed_at + policy_windows.record_retention_years",
    ]},
]

_REFERENCE_DATA = {
    "jurisdiction_claim_rules": _JURISDICTION_RULES,
    "lines_of_business": _LINES_OF_BUSINESS,
    "loss_cause_codes": _LOSS_CAUSE_CODES,
    "notice_type_codes": _NOTICE_TYPE_CODES,
    "document_type_codes": _DOCUMENT_TYPE_CODES,
    "coverage_disposition_codes": _COVERAGE_DISPOSITION_CODES,
    "denial_reason_codes": _DENIAL_REASON_CODES,
    "closure_reason_codes": _CLOSURE_REASON_CODES,
    "reopen_reason_codes": _REOPEN_REASON_CODES,
    "activity_type_codes": _ACTIVITY_TYPE_CODES,
    "siu_indicator_codes": _SIU_INDICATOR_CODES,
    "payment_method_codes": _PAYMENT_METHOD_CODES,
    "payment_reversal_reasons": _PAYMENT_REVERSAL_REASONS,
    "regulatory_inquiry_types": _REGULATORY_INQUIRY_TYPES,
    "recovery_type_codes": _RECOVERY_TYPE_CODES,
    "structures": _STRUCTURES,
}


def _code_set(table: str) -> List[str]:
    return [row["code"] for row in _REFERENCE_DATA[table]]


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------

class PolicyWindows(BaseModel):
    """Desk-level policy windows used by derived obligations."""
    status_letter_days: int = Field(default=30, ge=0, description="Interim status-letter cadence in calendar days")
    siu_referral_days: int = Field(default=5, ge=0, description="Days from FNOL within which a SIU referral is expected")
    reopen_window_days: int = Field(default=90, ge=0, description="Days after closure in which a claim may be reopened")
    record_retention_years: int = Field(default=10, ge=0, description="Record-retention period in years after closure")
    fraud_extension_days: int = Field(default=80, ge=0, description="Fraud-extension decision window in calendar days")
    correspondence_response_days: int = Field(default=15, ge=0, description="Correspondence response window in calendar days")


class AuthorityTier(BaseModel):
    """One rung of the settlement-authority ladder."""
    tier: str = Field(..., description="Tier code, e.g. T3")
    limit_usd: Optional[str] = Field(default=None, description="Maximum settlement in USD; null means unlimited")


class AdjustingProfile(BaseModel):
    """The single desk identity and the window/holiday configuration every deadline derives from."""
    desk_id: str = Field(default="DESK-CLMS-WEST", description="Desk identifier")
    carrier_name: str = Field(default="Cascade Mutual Insurance Company", description="Insurer name")
    naic_company_code: str = Field(default="12345", description="5-digit NAIC company code", pattern=r"^\d{5}$")
    claim_office: str = Field(default="Sacramento Claim Office", description="Servicing office")
    licensed_jurisdictions: List[str] = Field(
        default_factory=lambda: ["CA", "NV", "OR", "TX", "FL", "NY", "VT", "WA", "GA", "MN"],
        description="2-letter state codes the carrier writes claim-handling obligations in")
    default_jurisdiction: str = Field(default="CA", description="Fallback jurisdiction when a claim's loss_state is absent")
    business_day_holidays: List[str] = Field(
        default_factory=lambda: ["2026-01-01", "2026-05-25", "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25"],
        description="Holiday calendar subtracted from business/working-day clocks")
    today: str = Field(default="2026-03-05", description="Simulated current date; basis of every days_remaining")
    policy_windows: PolicyWindows = Field(default_factory=PolicyWindows, description="Desk policy windows")
    authority_tiers: List[AuthorityTier] = Field(
        default_factory=lambda: [
            AuthorityTier(tier="T1", limit_usd="2500"),
            AuthorityTier(tier="T2", limit_usd="10000"),
            AuthorityTier(tier="T3", limit_usd="50000"),
            AuthorityTier(tier="T4", limit_usd="250000"),
            AuthorityTier(tier="T5", limit_usd=None),
        ],
        description="Settlement-authority ladder consulted by update_claim and close_claim")
    correspondence_signatory: str = Field(default="R. Okafor, Claims Manager", description="Name printed on outbound notices")
    claim_file_documentation_required: bool = Field(default=True, description="Forces at least one ClaimActivity per contact (§ 2695.3)")


class Adjuster(BaseModel):
    """A licensed handler a claim is assigned to."""
    adjuster_id: str = Field(..., description="Desk identifier, e.g. ADJ-0007")
    name: str = Field(..., description="Adjuster name")
    license_states: List[str] = Field(..., description="States where the adjuster is admitted")
    claims_tier: str = Field(default="T1", description="Authority tier T1..T5")
    supervisor_id: Optional[str] = Field(default=None, description="Supervising adjuster; nullable")
    region: Optional[str] = Field(default=None, description="Territory; nullable")
    status: str = Field(default="active", description="active | on_leave | inactive — assignment eligibility")


class Peril(BaseModel):
    """A peril afforded on an exposure."""
    peril_locator: str = Field(..., description="Peril object locator")
    peril_name: str = Field(..., description="Peril name, e.g. fire_or_lightning")
    covered: bool = Field(default=True, description="Whether the peril is afforded for the term")


class Exposure(BaseModel):
    """A covered exposure on a policy."""
    exposure_locator: str = Field(..., description="Exposure object locator")
    exposure_name: str = Field(..., description="Exposure name, e.g. dwelling")
    field_values: Dict[str, str] = Field(default_factory=dict, description="Exposure attributes")
    perils: List[Peril] = Field(default_factory=list, description="Perils afforded on the exposure")


class Coverage(BaseModel):
    """A coverage line on a policy."""
    coverage_locator: str = Field(..., description="Coverage object locator")
    coverage_name: str = Field(..., description="Coverage name, e.g. Dwelling A")
    limit_usd: str = Field(default="0.00", description="Coverage limit")
    deductible_usd: str = Field(default="0.00", description="Deductible")
    sublimit_usd: Optional[str] = Field(default=None, description="Sublimit; nullable")
    aggregate_limit_usd: Optional[str] = Field(default=None, description="Aggregate limit; nullable")


class Policy(BaseModel):
    """Read-only policy-administration projection."""
    policy_locator: str = Field(..., description="32-hex policy object locator")
    display_id: str = Field(..., description="Policy number")
    policyholder_locator: str = Field(..., description="Owning policyholder locator")
    policyholder_name: str = Field(..., description="Insured name")
    product_name: str = Field(..., description="Socotra product name")
    line_of_business_code: str = Field(..., description="NAIC annual-statement line of business")
    status: str = Field(default="in_force", description="in_force | lapsed | cancelled | expired | pending")
    effective_date: str = Field(..., description="Policy term start")
    expiration_date: str = Field(..., description="Policy term end")
    cancellation_date: Optional[str] = Field(default=None, description="Effective cancellation date; nullable")
    coverage_territory_state: str = Field(..., description="Governing jurisdiction of the policy")
    annual_premium_usd: str = Field(default="0.00", description="Written premium")
    invoice_balance_usd: str = Field(default="0.00", description="Outstanding premium on the policy's invoices")
    coverages: List[Coverage] = Field(default_factory=list, description="Coverage lines")
    exposures: List[Exposure] = Field(default_factory=list, description="Exposures and their perils")
    prior_claims_count: int = Field(default=0, ge=0, description="Loss history used in fraud assessment")
    prior_losses_usd: str = Field(default="0.00", description="Unrecovered prior losses")


class Acknowledgment(BaseModel):
    """The FNOL acknowledgment clock and its satisfaction."""
    due_date: str = Field(..., description="Statutory acknowledgment due date")
    basis_days: int = Field(default=15, ge=0, description="Window in days")
    basis: str = Field(default="calendar", description="calendar | business | working")
    sent_at: Optional[str] = Field(default=None, description="Timestamp the acknowledgment was sent; nullable")
    notice_id: Optional[str] = Field(default=None, description="Notice that satisfied the clock; nullable")
    method: Optional[str] = Field(default=None, description="Delivery channel; nullable")
    timely: Optional[bool] = Field(default=None, description="Whether the acknowledgment met the clock; nullable")
    forms_provided: bool = Field(default=False, description="Whether claim forms were provided with the acknowledgment")


class ProofOfClaim(BaseModel):
    """The proof-of-claim receipt and the decision clock it starts."""
    received_at: Optional[str] = Field(default=None, description="Receipt timestamp; nullable")
    decision_due_date: Optional[str] = Field(default=None, description="Accept-or-deny due date; nullable")
    extended_due_date: Optional[str] = Field(default=None, description="Fraud-extended due date; nullable")
    items_received: List[str] = Field(default_factory=list, description="Document types received")


class CoverageDecision(BaseModel):
    """The coverage determination and its written basis."""
    outcome: Optional[str] = Field(default=None, description="accepted | denied | partially_accepted; nullable")
    decided_at: Optional[str] = Field(default=None, description="Decision date; nullable")
    decision_due_date: Optional[str] = Field(default=None, description="Due date the decision was scored against")
    extended_due_date: Optional[str] = Field(default=None, description="Extended due date where a fraud extension applies")
    extension_basis: Optional[str] = Field(default=None, description="Citation authorising the extension; nullable")
    denial_reasons: List[str] = Field(default_factory=list, description="denial_reason_codes relied on")
    citations: List[str] = Field(default_factory=list, description="Policy provisions / conditions / exclusions cited")
    amount_accepted_usd: Optional[str] = Field(default=None, description="Accepted amount; nullable")
    amount_denied_usd: Optional[str] = Field(default=None, description="Denied amount; nullable")
    timely: Optional[bool] = Field(default=None, description="Whether the decision met the clock; nullable")


class StatusLetter(BaseModel):
    """One entry in the 30-day interim status-letter cadence."""
    notice_id: Optional[str] = Field(default=None, description="Notice that produced the entry; nullable until sent")
    sent_at: Optional[str] = Field(default=None, description="Timestamp sent; nullable")
    next_due_date: str = Field(..., description="When the next interim communication is due")
    kind: str = Field(default="status_update", description="Deadline kind the cadence entry belongs to")


class Settlement(BaseModel):
    """The settlement and payment-tender position."""
    agreed_amount_usd: Optional[str] = Field(default=None, description="Agreed settlement amount; nullable")
    agreed_at: Optional[str] = Field(default=None, description="Agreement date; nullable")
    release_required: bool = Field(default=False, description="Whether a properly executed release is required")
    release_received_at: Optional[str] = Field(default=None, description="Release receipt timestamp; nullable")
    payment_due_date: Optional[str] = Field(default=None, description="Payment-tender due date; nullable")
    tendered_at: Optional[str] = Field(default=None, description="Timestamp payment was tendered; nullable")


class SiuBlock(BaseModel):
    """The special-investigation-unit position; a referral is the hard precondition of a fraud extension."""
    referred: bool = Field(default=False, description="Whether the claim was referred to SIU")
    referred_at: Optional[str] = Field(default=None, description="Referral date; nullable")
    indicators: List[str] = Field(default_factory=list, description="siu_indicator_codes relied on")
    referral_reference: Optional[str] = Field(default=None, description="Referral reference; nullable")
    referral_due_date: Optional[str] = Field(default=None, description="Statutory referral due date; nullable")


class RecoverySummary(BaseModel):
    """The claim-level recovery position."""
    recovery_ids: List[str] = Field(default_factory=list, description="Recovery positions opened on the claim")
    total_recovered_usd: str = Field(default="0.00", description="Total recovered to date")
    net_incurred_usd: str = Field(default="0.00", description="Paid plus outstanding case reserves less recoveries")


class Claim(BaseModel):
    """The claim file and aggregate root."""
    locator: str = Field(..., description="32-hex claim locator")
    display_id: str = Field(..., description="9-digit claim number")
    policy_locator: str = Field(..., description="Claimed policy")
    policyholder_locator: str = Field(..., description="Insured, derived from the policy")
    product_name: str = Field(..., description="Product the claim was opened under")
    line_of_business_code: str = Field(..., description="Governing NAIC line of business")
    loss_cause_code: str = Field(..., description="Cause of loss from loss_cause_codes")
    incident_timestamp: str = Field(..., description="ISO-8601 date/time of the loss")
    notification_timestamp: str = Field(..., description="ISO-8601 FNOL receipt")
    loss_state: str = Field(..., description="2-letter jurisdiction whose claim rules apply")
    loss_location: str = Field(..., description="Loss address/description")
    current_status: str = Field(default="pending", description="pending | open | closed")
    assigned_adjuster_id: Optional[str] = Field(default=None, description="Handler; nullable")
    field_values: Dict[str, List[str]] = Field(default_factory=dict, description="User-defined claim attributes")
    sub_claim_locators: List[str] = Field(default_factory=list, description="Child subclaim locators")
    acknowledgment: Acknowledgment = Field(..., description="Acknowledgment clock")
    proof_of_claim: ProofOfClaim = Field(default_factory=ProofOfClaim, description="Proof-of-claim clock")
    coverage_decision: CoverageDecision = Field(default_factory=CoverageDecision, description="Coverage determination")
    status_letters: List[StatusLetter] = Field(default_factory=list, description="Interim status-letter cadence")
    settlement: Settlement = Field(default_factory=Settlement, description="Settlement and payment-tender position")
    siu: SiuBlock = Field(default_factory=SiuBlock, description="SIU position")
    recovery: RecoverySummary = Field(default_factory=RecoverySummary, description="Recovery position")
    regulatory_inquiry_ids: List[str] = Field(default_factory=list, description="Inquiry ids on this claim")
    closed_at: Optional[str] = Field(default=None, description="Closure date; basis of reopen window and retention")
    reopened_at: Optional[str] = Field(default=None, description="Reopen date; basis of a fresh decision clock")
    closure_reason: Optional[str] = Field(default=None, description="closure_reason_codes value; nullable")
    reopen_reason: Optional[str] = Field(default=None, description="reopen_reason_codes value; nullable")
    created_timestamp: str = Field(..., description="Creation timestamp, read-only")
    updated_timestamp: str = Field(..., description="Last-updated timestamp, read-only")


class LedgerLineItem(BaseModel):
    """One append-only money movement on a reserve ledger."""
    entry_id: str = Field(..., description="Ledger entry identifier")
    sub_claim_locator: str = Field(..., description="Owning subclaim")
    reserve_type: str = Field(..., description="loss | expense")
    change_timestamp: str = Field(..., description="ISO-8601 timestamp of the entry")
    change_type: str = Field(..., description="reserve.opened|updated|closed|reopened|payable.created|payable.reversed")
    amount_change: str = Field(..., description="Signed delta the entry applied")
    reserve_balance: str = Field(..., description="Free reserve balance after the entry")
    new_amount: str = Field(..., description="Reserve indicated amount after the entry")
    old_amount: str = Field(..., description="Reserve indicated amount before the entry")
    payable_locator: Optional[str] = Field(default=None, description="Payable that produced the entry; nullable")


class Reserve(BaseModel):
    """The loss or expense reserving balance for one subclaim."""
    reserve_type: str = Field(..., description="loss | expense")
    current_amount: str = Field(default="0.00", description="Indicated reserve, never below outstanding payables")
    currency: str = Field(default="USD", description="Reserve currency")
    status: str = Field(default="opened", description="opened | updated | closed | reopened")
    last_change_type: str = Field(default="reserve.opened", description="Most recent reserve change type")
    history: List[Dict[str, str]] = Field(default_factory=list, description="Reserve version chain")
    created_timestamp: str = Field(..., description="Creation timestamp, read-only")
    updated_timestamp: str = Field(..., description="Last-updated timestamp, read-only")


class SubClaim(BaseModel):
    """One covered exposure/peril unit of loss with its two independent reserves."""
    locator: str = Field(..., description="Subclaim locator")
    claim_locator: str = Field(..., description="Parent claim")
    exposure_locator: str = Field(..., description="Covered exposure, from the claim's policy")
    peril_locator: str = Field(..., description="Covered peril, from that exposure")
    peril_name: str = Field(..., description="Peril name, derived")
    covered_at_loss: bool = Field(..., description="Policy in force at incident_timestamp and peril covered")
    current_status: str = Field(default="open", description="open | closed")
    reserve_currency: str = Field(default="USD", description="Reserve currency")
    loss_reserve: Reserve = Field(..., description="Loss reserve balance object")
    expense_reserve: Reserve = Field(..., description="Expense reserve balance object")
    loss_ledger_entry_ids: List[str] = Field(default_factory=list, description="Loss ledger entry ids, in order")
    expense_ledger_entry_ids: List[str] = Field(default_factory=list, description="Expense ledger entry ids, in order")
    paid_loss_usd: str = Field(default="0.00", description="Sum of unreversed loss payables")
    paid_expense_usd: str = Field(default="0.00", description="Sum of unreversed expense payables")
    field_values: Dict[str, List[str]] = Field(default_factory=dict, description="Subclaim user-defined attributes")
    close_reason: Optional[str] = Field(default=None, description="closure_reason_codes value on close; nullable")
    created_timestamp: str = Field(..., description="Creation timestamp, read-only")
    updated_timestamp: str = Field(..., description="Last-updated timestamp, read-only")


class Payable(BaseModel):
    """One payment drawn against a reserve; reversals are the only sanctioned correction."""
    locator: str = Field(..., description="Payable locator")
    sub_claim_locator: str = Field(..., description="Ledger owner")
    claim_locator: str = Field(..., description="Parent claim")
    reserve_type: str = Field(..., description="loss | expense")
    amount: str = Field(..., description="Payment amount; negative on a reversal payable")
    reserve_currency: str = Field(default="USD", description="Reserve currency")
    recipient: str = Field(..., description="Payee")
    payment_method: str = Field(..., description="payment_method_codes value")
    comment: Optional[str] = Field(default=None, description="Free-text note; nullable")
    issue_date: str = Field(..., description="Issue date")
    status: str = Field(default="created", description="created | cleared | reversed")
    reversal_locator: Optional[str] = Field(default=None, description="Original payable this record reverses; nullable")
    reversed_locator: Optional[str] = Field(default=None, description="Reversal payable created from this one; nullable")
    created_timestamp: str = Field(..., description="Creation timestamp, read-only")


class ClaimNotice(BaseModel):
    """Outbound statutory correspondence and the clock it satisfies."""
    notice_id: str = Field(..., description="Notice identifier, e.g. NTC-000412")
    claim_locator: str = Field(..., description="Subject claim")
    sub_claim_locator: Optional[str] = Field(default=None, description="Subject subclaim; nullable")
    notice_type: str = Field(..., description="notice_type_codes value")
    recipient: str = Field(..., description="Party addressed")
    method: str = Field(default="mail", description="mail | email | portal | phone_documented")
    sent_at: str = Field(..., description="Send timestamp; drives timeliness")
    body: str = Field(..., description="Rendered letter text")
    statutory_basis: str = Field(..., description="Citation derived from notice type")
    citations: List[str] = Field(default_factory=list, description="Policy provisions cited (required for denial_letter)")
    satisfied_clock: Optional[str] = Field(default=None, description="Deadline kind the notice satisfies; nullable")
    timely: Optional[bool] = Field(default=None, description="Whether the notice met the clock; nullable")
    days_late: Optional[int] = Field(default=None, description="Days beyond the clock; nullable")
    amount_usd: Optional[str] = Field(default=None, description="Amount for settlement_offer / tender_of_payment; nullable")


class ClaimDocument(BaseModel):
    """Inbound and outbound documents; only some start clocks."""
    document_id: str = Field(..., description="Document identifier")
    claim_locator: str = Field(..., description="Subject claim")
    document_type: str = Field(..., description="document_type_codes value")
    direction: str = Field(..., description="inbound | outbound")
    party: str = Field(..., description="Source or recipient")
    document_date: str = Field(..., description="Instrument date")
    received_at: str = Field(..., description="Desk receipt timestamp; basis of clock starts")
    description: Optional[str] = Field(default=None, description="Free text; nullable")
    file_reference: Optional[str] = Field(default=None, description="Storage pointer/checksum; nullable")
    triggers_clock: Optional[str] = Field(default=None, description="Deadline kind this document starts; nullable")
    verified: bool = Field(default=True, description="Whether the instrument was reviewed and credited")


class ClaimActivity(BaseModel):
    """The adjuster's documented activity log."""
    activity_id: str = Field(..., description="Activity identifier")
    claim_locator: str = Field(..., description="Subject claim")
    sub_claim_locator: Optional[str] = Field(default=None, description="Subject subclaim; nullable")
    activity_type: str = Field(..., description="activity_type_codes value")
    note_date: str = Field(..., description="Date of the activity")
    description: str = Field(..., description="Narrative")
    author_id: Optional[str] = Field(default=None, description="Adjuster id; nullable")
    result: Optional[str] = Field(default=None, description="Nullable outcome")
    citations: List[str] = Field(default_factory=list, description="Optional authority for the action")


class RegulatoryInquiry(BaseModel):
    """An inbound complaint or market-conduct inquiry with its own response clock."""
    inquiry_id: str = Field(..., description="Inquiry identifier, e.g. INQ-000021")
    claim_locator: str = Field(..., description="Claim complained of")
    inquiry_type: str = Field(..., description="regulatory_inquiry_types value")
    regulator: str = Field(..., description="Regulator name")
    jurisdiction: str = Field(..., description="2-letter code")
    complainant: str = Field(..., description="Party")
    received_at: str = Field(..., description="Receipt date; basis of the response clock")
    response_due_date: str = Field(..., description="released_at + jurisdiction inquiry window")
    status: str = Field(default="open", description="open | answered | closed")
    response_sent_at: Optional[str] = Field(default=None, description="Nullable response date")
    response_body: Optional[str] = Field(default=None, description="Nullable response text")
    resolution: Optional[str] = Field(default=None, description="Nullable regulator disposition")


class Recovery(BaseModel):
    """A subrogation, salvage or third-party recovery position with its limitation clock."""
    recovery_id: str = Field(..., description="Recovery identifier, e.g. REC-000063")
    claim_locator: str = Field(..., description="Subject claim")
    sub_claim_locator: Optional[str] = Field(default=None, description="Subject subclaim; nullable")
    recovery_type: str = Field(..., description="subrogation | salvage | third_party_liability | deductible_recovery")
    responsible_party: str = Field(..., description="Tortfeasor / responsible party")
    amount_sought_usd: str = Field(..., description="Demand amount")
    amount_recovered_usd: str = Field(default="0.00", description="Recovered to date")
    demand_sent_at: Optional[str] = Field(default=None, description="Nullable demand date")
    sol_date: str = Field(..., description="Limitation date")
    status: str = Field(default="identified", description="identified | demand_sent | negotiation | recovered")
    received_at: Optional[str] = Field(default=None, description="Date of last receipt; nullable")
    receipts: List[Dict[str, str]] = Field(default_factory=list, description="Booked receipt trail")


class Deadline(BaseModel):
    """A never-stored dated obligation, derived on demand."""
    deadline_id: str = Field(..., description="Deadline identifier, e.g. DL-0001")
    kind: str = Field(..., description="Deadline kind")
    subject_type: str = Field(..., description="claim | sub_claim | payable | inquiry | recovery")
    subject_id: str = Field(..., description="Identifier of the subject record")
    basis_date: str = Field(..., description="Clock start date")
    due_date: str = Field(..., description="Computed due date")
    days_remaining: int = Field(..., description="due_date − today; negative means overdue")
    status: str = Field(..., description="upcoming | due_soon | met | missed | at_risk")
    statutory_basis: str = Field(..., description="Governing citation")
    exposure_usd: str = Field(default="0.00", description="Interest/penalty exposure where a rate applies")


class Counters(BaseModel):
    """Runtime-owned monotonic identifier allocators."""
    claim_seq: int = Field(default=0, ge=0, description="Claims issued")
    claim_display_seq: int = Field(default=104882300, ge=0, description="Highest claim display number issued")
    sub_claim_seq: int = Field(default=0, ge=0, description="Subclaims issued")
    ledger_seq: int = Field(default=0, ge=0, description="Ledger entries issued")
    payable_seq: int = Field(default=0, ge=0, description="Payables issued")
    notice_seq: int = Field(default=0, ge=0, description="Notices issued")
    document_seq: int = Field(default=0, ge=0, description="Documents issued")
    activity_seq: int = Field(default=0, ge=0, description="Activities issued")
    inquiry_seq: int = Field(default=0, ge=0, description="Inquiries issued")
    recovery_seq: int = Field(default=0, ge=0, description="Recoveries issued")
    siu_seq: int = Field(default=0, ge=0, description="SIU referrals issued")


class ClaimsDeskState(BaseModel):
    """Complete desk state; the single source of truth for every tool."""
    current_time: str = Field(default="2026-03-05T09:00:00Z", description="Current ISO-8601 timestamp stamped on new records")
    profile: AdjustingProfile = Field(default_factory=AdjustingProfile, description="Desk identity and windows")
    adjusters: Dict[str, Adjuster] = Field(
        default_factory=lambda: _seed_section("adjusters"), description="Adjusters keyed by adjuster id")
    policies: Dict[str, Policy] = Field(
        default_factory=lambda: _seed_section("policies"), description="Read-only policy projections keyed by locator")
    claims: Dict[str, Claim] = Field(
        default_factory=lambda: _seed_section("claims"), description="Claims keyed by locator")
    sub_claims: Dict[str, SubClaim] = Field(
        default_factory=lambda: _seed_section("sub_claims"), description="Subclaims keyed by locator")
    ledger_entries: Dict[str, LedgerLineItem] = Field(
        default_factory=lambda: _seed_section("ledger_entries"), description="Ledger entries keyed by entry id")
    payables: Dict[str, Payable] = Field(
        default_factory=lambda: _seed_section("payables"), description="Payables keyed by locator")
    notices: Dict[str, ClaimNotice] = Field(
        default_factory=lambda: _seed_section("notices"), description="Notices keyed by notice id")
    documents: Dict[str, ClaimDocument] = Field(
        default_factory=lambda: _seed_section("documents"), description="Documents keyed by document id")
    activities: Dict[str, ClaimActivity] = Field(
        default_factory=lambda: _seed_section("activities"), description="Activities keyed by activity id")
    inquiries: Dict[str, RegulatoryInquiry] = Field(
        default_factory=lambda: _seed_section("inquiries"), description="Regulatory inquiries keyed by inquiry id")
    recoveries: Dict[str, Recovery] = Field(
        default_factory=lambda: _seed_section("recoveries"), description="Recoveries keyed by recovery id")
    counters: Counters = Field(
        default_factory=lambda: _seed_section("counters"), description="Runtime-owned identifier allocators")


DATABASE_SCHEMA = [
    PolicyWindows,
    AuthorityTier,
    AdjustingProfile,
    Adjuster,
    Peril,
    Exposure,
    Coverage,
    Policy,
    Acknowledgment,
    ProofOfClaim,
    CoverageDecision,
    StatusLetter,
    Settlement,
    SiuBlock,
    RecoverySummary,
    Claim,
    LedgerLineItem,
    Reserve,
    SubClaim,
    Payable,
    ClaimNotice,
    ClaimDocument,
    ClaimActivity,
    RegulatoryInquiry,
    Recovery,
    Deadline,
    Counters,
    ClaimsDeskState,
]

# ---------------------------------------------------------------------------
# Seeded fixture -- read-only policy projection plus the live working set
# ---------------------------------------------------------------------------


def _loc(prefix: str, n: int) -> str:
    """Build a deterministic 32-hex locator from an 8-hex prefix and a sequence number."""
    return prefix + f"{n:024x}"


def _seed_reserve(reserve_type: str, amount: str, status: str, change_type: str,
                  timestamp: str, reason: str) -> Reserve:
    """Build a seeded reserve with a single reserve-version history entry."""
    return Reserve(
        reserve_type=reserve_type,
        current_amount=amount,
        currency="USD",
        status=status,
        last_change_type=change_type,
        history=[{"timestamp": timestamp, "amount": amount, "change_type": change_type, "reason": reason}],
        created_timestamp=timestamp,
        updated_timestamp=timestamp,
    )


def _seed_policies() -> Dict[str, Policy]:
    """Build the read-only policy-administration projection shipped with a fresh desk."""
    rows = [
        Policy(
            policy_locator=_loc("a11ce5e1", 1),
            display_id="HO-4471208",
            policyholder_locator=_loc("b0b0f00d", 1),
            policyholder_name="Marcus Dell",
            product_name="Homeowners HO-3",
            line_of_business_code="04",
            status="in_force",
            effective_date="2025-08-01",
            expiration_date="2026-08-01",
            coverage_territory_state="CA",
            annual_premium_usd="1840.00",
            prior_claims_count=0,
            coverages=[
                Coverage(coverage_locator=_loc("c0c0fade", 1), coverage_name="Dwelling A",
                         limit_usd="450000.00", deductible_usd="2500.00"),
                Coverage(coverage_locator=_loc("c0c0fade", 2), coverage_name="Personal Property C",
                         limit_usd="180000.00", deductible_usd="2500.00"),
                Coverage(coverage_locator=_loc("c0c0fade", 3), coverage_name="Loss of Use D",
                         limit_usd="60000.00", deductible_usd="0.00"),
            ],
            exposures=[
                Exposure(
                    exposure_locator=_loc("e0e0c0de", 1),
                    exposure_name="dwelling",
                    field_values={"construction": "frame", "year_built": "1998", "occupancy": "primary"},
                    perils=[
                        Peril(peril_locator=_loc("d0d0beef", 1), peril_name="fire_or_lightning"),
                        Peril(peril_locator=_loc("d0d0beef", 2), peril_name="windstorm_or_hail"),
                        Peril(peril_locator=_loc("d0d0beef", 3), peril_name="theft"),
                        Peril(peril_locator=_loc("d0d0beef", 4), peril_name="vehicles"),
                        Peril(peril_locator=_loc("d0d0beef", 5), peril_name="falling_objects"),
                    ],
                ),
                Exposure(
                    exposure_locator=_loc("e0e0c0de", 2),
                    exposure_name="personal_property",
                    field_values={"scheduled_jewelry": "included"},
                    perils=[
                        Peril(peril_locator=_loc("d0d0beef", 6), peril_name="theft"),
                        Peril(peril_locator=_loc("d0d0beef", 7), peril_name="fire_or_lightning"),
                        Peril(peril_locator=_loc("d0d0beef", 8), peril_name="vandalism_or_malicious_mischief"),
                    ],
                ),
            ],
        ),
        Policy(
            policy_locator=_loc("a11ce5e1", 2),
            display_id="BA-1180934",
            policyholder_locator=_loc("b0b0f00d", 2),
            policyholder_name="Rio Verde Freight LLC",
            product_name="Commercial Auto CA-00",
            line_of_business_code="19.2",
            status="in_force",
            effective_date="2026-01-01",
            expiration_date="2027-01-01",
            coverage_territory_state="TX",
            annual_premium_usd="12480.00",
            prior_claims_count=1,
            prior_losses_usd="0.00",
            coverages=[
                Coverage(coverage_locator=_loc("c0c0fade", 4), coverage_name="Bodily Injury",
                         limit_usd="500000.00", deductible_usd="0.00"),
                Coverage(coverage_locator=_loc("c0c0fade", 5), coverage_name="Property Damage",
                         limit_usd="100000.00", deductible_usd="1000.00"),
            ],
            exposures=[
                Exposure(
                    exposure_locator=_loc("e0e0c0de", 3),
                    exposure_name="auto_2019_freightliner",
                    field_values={"vin": "1FUJGLDR8CLBP1234", "garaging_state": "TX"},
                    perils=[
                        Peril(peril_locator=_loc("d0d0beef", 9), peril_name="collision"),
                        Peril(peril_locator=_loc("d0d0beef", 10), peril_name="other_than_collision"),
                        Peril(peril_locator=_loc("d0d0beef", 11), peril_name="bodily_injury_liability"),
                        Peril(peril_locator=_loc("d0d0beef", 12), peril_name="property_damage_liability"),
                        Peril(peril_locator=_loc("d0d0beef", 13), peril_name="uninsured_underinsured_motorist"),
                    ],
                ),
            ],
        ),
        Policy(
            policy_locator=_loc("a11ce5e1", 3),
            display_id="HO-5520311",
            policyholder_locator=_loc("b0b0f00d", 3),
            policyholder_name="Elena Marsh",
            product_name="Homeowners HO-3",
            line_of_business_code="04",
            status="in_force",
            effective_date="2025-06-01",
            expiration_date="2026-06-01",
            coverage_territory_state="FL",
            annual_premium_usd="2260.00",
            prior_claims_count=0,
            coverages=[
                Coverage(coverage_locator=_loc("c0c0fade", 6), coverage_name="Dwelling A",
                         limit_usd="350000.00", deductible_usd="2000.00"),
                Coverage(coverage_locator=_loc("c0c0fade", 7), coverage_name="Personal Property C",
                         limit_usd="120000.00", deductible_usd="2000.00"),
            ],
            exposures=[
                Exposure(
                    exposure_locator=_loc("e0e0c0de", 4),
                    exposure_name="dwelling",
                    field_values={"construction": "masonry", "year_built": "2004", "roof": "shingle"},
                    perils=[
                        Peril(peril_locator=_loc("d0d0beef", 14), peril_name="windstorm_or_hail"),
                        Peril(peril_locator=_loc("d0d0beef", 15), peril_name="fire_or_lightning"),
                        Peril(peril_locator=_loc("d0d0beef", 16), peril_name="accidental_discharge_of_water_or_steam"),
                        Peril(peril_locator=_loc("d0d0beef", 17), peril_name="theft"),
                    ],
                ),
            ],
        ),
        Policy(
            policy_locator=_loc("a11ce5e1", 4),
            display_id="HO-6610872",
            policyholder_locator=_loc("b0b0f00d", 4),
            policyholder_name="Priyanka Vasquez",
            product_name="Homeowners HO-3",
            line_of_business_code="04",
            status="in_force",
            effective_date="2026-01-15",
            expiration_date="2027-01-15",
            coverage_territory_state="CA",
            annual_premium_usd="1590.00",
            prior_claims_count=0,
            coverages=[
                Coverage(coverage_locator=_loc("c0c0fade", 8), coverage_name="Dwelling A",
                         limit_usd="600000.00", deductible_usd="5000.00"),
                Coverage(coverage_locator=_loc("c0c0fade", 9), coverage_name="Personal Property C",
                         limit_usd="240000.00", deductible_usd="5000.00"),
            ],
            exposures=[
                Exposure(
                    exposure_locator=_loc("e0e0c0de", 5),
                    exposure_name="dwelling",
                    field_values={"construction": "frame", "year_built": "2011", "wildfire_zone": "2"},
                    perils=[
                        Peril(peril_locator=_loc("d0d0beef", 18), peril_name="fire_or_lightning"),
                        Peril(peril_locator=_loc("d0d0beef", 19), peril_name="windstorm_or_hail"),
                        Peril(peril_locator=_loc("d0d0beef", 20), peril_name="accidental_discharge_of_water_or_steam"),
                    ],
                ),
            ],
        ),
        Policy(
            policy_locator=_loc("a11ce5e1", 5),
            display_id="HO-7723410",
            policyholder_locator=_loc("b0b0f00d", 5),
            policyholder_name="Otis Bradford",
            product_name="Homeowners HO-3",
            line_of_business_code="04",
            status="in_force",
            effective_date="2026-02-01",
            expiration_date="2027-02-01",
            coverage_territory_state="CA",
            annual_premium_usd="1420.00",
            prior_claims_count=0,
            coverages=[
                Coverage(coverage_locator=_loc("c0c0fade", 10), coverage_name="Dwelling A",
                         limit_usd="320000.00", deductible_usd="2500.00"),
            ],
            exposures=[
                Exposure(
                    exposure_locator=_loc("e0e0c0de", 6),
                    exposure_name="dwelling",
                    field_values={"construction": "frame", "year_built": "1986"},
                    perils=[
                        Peril(peril_locator=_loc("d0d0beef", 21), peril_name="windstorm_or_hail"),
                        Peril(peril_locator=_loc("d0d0beef", 22), peril_name="fire_or_lightning"),
                        Peril(peril_locator=_loc("d0d0beef", 23), peril_name="theft"),
                    ],
                ),
            ],
        ),
    ]
    return {row.policy_locator: row for row in rows}


def _seed_adjusters() -> Dict[str, Adjuster]:
    """Build the licensed handler roster shipped with a fresh desk."""
    rows = [
        Adjuster(adjuster_id="ADJ-0001", name="Dana Whitfield", license_states=["CA", "NV", "OR"],
                 claims_tier="T3", supervisor_id=None, region="West", status="active"),
        Adjuster(adjuster_id="ADJ-0002", name="Priya Raman", license_states=["TX", "OK", "NM"],
                 claims_tier="T2", supervisor_id="ADJ-0001", region="Southwest", status="active"),
        Adjuster(adjuster_id="ADJ-0003", name="Luis Ortega", license_states=["FL", "GA"],
                 claims_tier="T4", supervisor_id=None, region="Southeast", status="active"),
        Adjuster(adjuster_id="ADJ-0004", name="Sam Nkemelu", license_states=["CA", "TX", "FL"],
                 claims_tier="T1", supervisor_id="ADJ-0001", region="West", status="active"),
        Adjuster(adjuster_id="ADJ-0005", name="Hana Sato", license_states=["WA", "OR"],
                 claims_tier="T5", supervisor_id=None, region="Northwest", status="on_leave"),
        Adjuster(adjuster_id="ADJ-0006", name="Rene Baptiste", license_states=["NY", "VT", "MA"],
                 claims_tier="T2", supervisor_id=None, region="Northeast", status="active"),
    ]
    return {row.adjuster_id: row for row in rows}


def _build_fixture() -> dict:
    """Build the complete seeded desk fixture (deterministic; one isolated copy per fresh state)."""
    policies = _seed_policies()
    adjusters = _seed_adjusters()
    p1 = policies[_loc("a11ce5e1", 1)]
    p2 = policies[_loc("a11ce5e1", 2)]
    p3 = policies[_loc("a11ce5e1", 3)]
    p4 = policies[_loc("a11ce5e1", 4)]
    p5 = policies[_loc("a11ce5e1", 5)]

    claims: Dict[str, Claim] = {}
    sub_claims: Dict[str, SubClaim] = {}
    ledger_entries: Dict[str, LedgerLineItem] = {}
    payables: Dict[str, Payable] = {}
    notices: Dict[str, ClaimNotice] = {}
    documents: Dict[str, ClaimDocument] = {}
    activities: Dict[str, ClaimActivity] = {}
    inquiries: Dict[str, RegulatoryInquiry] = {}
    recoveries: Dict[str, Recovery] = {}

    def add_ledger(sub: SubClaim, reserve_type: str, change_type: str, delta: str, old: str,
                   new: str, balance: str, timestamp: str,
                   payable_locator: Optional[str] = None) -> None:
        entry_id = f"LED-{len(ledger_entries) + 1:06d}"
        ledger_entries[entry_id] = LedgerLineItem(
            entry_id=entry_id,
            sub_claim_locator=sub.locator,
            reserve_type=reserve_type,
            change_timestamp=timestamp,
            change_type=change_type,
            amount_change=delta,
            reserve_balance=balance,
            new_amount=new,
            old_amount=old,
            payable_locator=payable_locator,
        )
        if reserve_type == "loss":
            sub.loss_ledger_entry_ids.append(entry_id)
        else:
            sub.expense_ledger_entry_ids.append(entry_id)

    c1, c2, c3, c4, c5, c6, c7 = (_loc("8a1d3f6e", n) for n in range(1, 8))
    sub1, sub2, sub3, sub4, sub5 = (_loc("5b2e9a41", n) for n in range(1, 6))
    pay1, pay2, pay3 = (_loc("9c4d1b7a", n) for n in range(1, 4))

    # -- claim 1: fresh FNOL whose acknowledgment clock has already expired ----
    claims[c1] = Claim(
        locator=c1,
        display_id="104882301",
        policy_locator=p1.policy_locator,
        policyholder_locator=p1.policyholder_locator,
        product_name=p1.product_name,
        line_of_business_code=p1.line_of_business_code,
        loss_cause_code="windstorm_or_hail",
        incident_timestamp="2026-01-18T14:20:00Z",
        notification_timestamp="2026-01-20T08:45:00Z",
        loss_state="CA",
        loss_location="1428 Folsom Way, Sacramento, CA 95818",
        current_status="pending",
        assigned_adjuster_id=None,
        field_values={"claimant_name": ["Marcus Dell"], "claimant_role": ["insured"]},
        acknowledgment=Acknowledgment(due_date="2026-02-04", basis_days=15, basis="calendar"),
        siu=SiuBlock(referral_due_date="2026-01-25"),
        regulatory_inquiry_ids=["INQ-000002"],
        created_timestamp="2026-01-20T08:45:00Z",
        updated_timestamp="2026-01-20T08:45:00Z",
    )

    # -- claim 2: acknowledged with one documented activity, ready to open -----
    claims[c2] = Claim(
        locator=c2,
        display_id="104882302",
        policy_locator=p1.policy_locator,
        policyholder_locator=p1.policyholder_locator,
        product_name=p1.product_name,
        line_of_business_code=p1.line_of_business_code,
        loss_cause_code="fire_or_lightning",
        incident_timestamp="2026-02-08T02:10:00Z",
        notification_timestamp="2026-02-10T10:05:00Z",
        loss_state="CA",
        loss_location="1428 Folsom Way, Sacramento, CA 95818",
        current_status="pending",
        assigned_adjuster_id=None,
        field_values={"claimant_name": ["Marcus Dell"], "claimant_role": ["insured"]},
        acknowledgment=Acknowledgment(due_date="2026-02-25", basis_days=15, basis="calendar",
                                      sent_at="2026-02-11T09:00:00Z", notice_id="NTC-000001",
                                      method="mail", timely=True, forms_provided=True),
        siu=SiuBlock(referral_due_date="2026-02-15"),
        created_timestamp="2026-02-10T10:05:00Z",
        updated_timestamp="2026-02-11T09:00:00Z",
    )

    # -- claim 3: accepted, funded reserves, one payable, overdue tender -------
    claims[c3] = Claim(
        locator=c3,
        display_id="104882303",
        policy_locator=p1.policy_locator,
        policyholder_locator=p1.policyholder_locator,
        product_name=p1.product_name,
        line_of_business_code=p1.line_of_business_code,
        loss_cause_code="fire_or_lightning",
        incident_timestamp="2026-01-05T21:40:00Z",
        notification_timestamp="2026-01-06T09:15:00Z",
        loss_state="CA",
        loss_location="1428 Folsom Way, Sacramento, CA 95818",
        current_status="open",
        assigned_adjuster_id="ADJ-0001",
        field_values={"claimant_name": ["Marcus Dell"], "claimant_role": ["insured"]},
        sub_claim_locators=[sub1],
        acknowledgment=Acknowledgment(due_date="2026-01-21", basis_days=15, basis="calendar",
                                      sent_at="2026-01-07T10:00:00Z", notice_id="NTC-000002",
                                      method="portal", timely=True, forms_provided=True),
        proof_of_claim=ProofOfClaim(received_at="2026-01-12T00:00:00Z",
                                    decision_due_date="2026-02-21",
                                    items_received=["proof_of_claim"]),
        coverage_decision=CoverageDecision(outcome="accepted", decided_at="2026-01-20",
                                           decision_due_date="2026-02-21", timely=True,
                                           amount_accepted_usd="25000.00"),
        settlement=Settlement(agreed_amount_usd="25000.00", agreed_at="2026-01-20",
                              payment_due_date="2026-02-19"),
        siu=SiuBlock(referral_due_date="2026-01-11"),
        recovery=RecoverySummary(net_incurred_usd="26500.00"),
        regulatory_inquiry_ids=["INQ-000001"],
        created_timestamp="2026-01-06T09:15:00Z",
        updated_timestamp="2026-01-22T10:00:00Z",
    )

    # -- claim 4: investigation open, no proof of claim yet (fraud-extension) --
    claims[c4] = Claim(
        locator=c4,
        display_id="104882304",
        policy_locator=p4.policy_locator,
        policyholder_locator=p4.policyholder_locator,
        product_name=p4.product_name,
        line_of_business_code=p4.line_of_business_code,
        loss_cause_code="windstorm_or_hail",
        incident_timestamp="2026-01-20T18:00:00Z",
        notification_timestamp="2026-01-21T11:30:00Z",
        loss_state="CA",
        loss_location="77 Cypress Bend Rd, Napa, CA 94558",
        current_status="open",
        assigned_adjuster_id="ADJ-0001",
        field_values={"claimant_name": ["Priyanka Vasquez"], "claimant_role": ["insured"]},
        sub_claim_locators=[sub2],
        acknowledgment=Acknowledgment(due_date="2026-02-05", basis_days=15, basis="calendar",
                                      sent_at="2026-01-22T09:30:00Z", notice_id="NTC-000003",
                                      method="email", timely=True, forms_provided=True),
        status_letters=[StatusLetter(notice_id="NTC-000004", sent_at="2026-02-05T09:00:00Z",
                                     next_due_date="2026-03-07", kind="status_update")],
        siu=SiuBlock(referral_due_date="2026-01-26"),
        regulatory_inquiry_ids=["INQ-000003"],
        created_timestamp="2026-01-21T11:30:00Z",
        updated_timestamp="2026-02-05T09:00:00Z",
    )

    # -- claim 5: denied for a loss outside the policy period -----------------
    claims[c5] = Claim(
        locator=c5,
        display_id="104882305",
        policy_locator=p5.policy_locator,
        policyholder_locator=p5.policyholder_locator,
        product_name=p5.product_name,
        line_of_business_code=p5.line_of_business_code,
        loss_cause_code="windstorm_or_hail",
        incident_timestamp="2026-01-10T07:45:00Z",
        notification_timestamp="2026-01-12T09:00:00Z",
        loss_state="CA",
        loss_location="3051 Cedar Glen Ct, Folsom, CA 95630",
        current_status="open",
        assigned_adjuster_id="ADJ-0001",
        field_values={"claimant_name": ["Otis Bradford"], "claimant_role": ["insured"]},
        sub_claim_locators=[sub5],
        acknowledgment=Acknowledgment(due_date="2026-01-27", basis_days=15, basis="calendar",
                                      sent_at="2026-01-13T08:00:00Z", notice_id="NTC-000005",
                                      method="mail", timely=True, forms_provided=True),
        proof_of_claim=ProofOfClaim(received_at="2026-01-15T00:00:00Z",
                                    decision_due_date="2026-02-24",
                                    items_received=["sworn_proof_of_loss"]),
        coverage_decision=CoverageDecision(
            outcome="denied", decided_at="2026-01-28", decision_due_date="2026-02-24", timely=True,
            denial_reasons=["loss_outside_policy_period"],
            citations=["HO-3 Policy Declarations — term 2026-02-01 to 2027-02-01",
                       "HO-3 Section I, Coverage A — loss must occur during the policy period"],
            amount_accepted_usd="0.00", amount_denied_usd="12000.00"),
        siu=SiuBlock(referral_due_date="2026-01-17"),
        created_timestamp="2026-01-12T09:00:00Z",
        updated_timestamp="2026-01-28T00:00:00Z",
    )

    # -- claim 6: closed inside the reopen window -----------------------------
    claims[c6] = Claim(
        locator=c6,
        display_id="104882306",
        policy_locator=p2.policy_locator,
        policyholder_locator=p2.policyholder_locator,
        product_name=p2.product_name,
        line_of_business_code=p2.line_of_business_code,
        loss_cause_code="collision",
        incident_timestamp="2026-01-05T13:05:00Z",
        notification_timestamp="2026-01-06T08:30:00Z",
        loss_state="TX",
        loss_location="I-35 N at Exit 248, Austin, TX 78741",
        current_status="closed",
        assigned_adjuster_id="ADJ-0002",
        field_values={"claimant_name": ["Rio Verde Freight LLC"], "claimant_role": ["insured"]},
        sub_claim_locators=[sub3],
        acknowledgment=Acknowledgment(due_date="2026-01-21", basis_days=15, basis="calendar",
                                      sent_at="2026-01-07T09:00:00Z", notice_id="NTC-000006",
                                      method="email", timely=True, forms_provided=True),
        proof_of_claim=ProofOfClaim(received_at="2026-01-09T00:00:00Z",
                                    decision_due_date="2026-01-30",
                                    items_received=["proof_of_claim"]),
        coverage_decision=CoverageDecision(outcome="accepted", decided_at="2026-01-20",
                                           decision_due_date="2026-01-30", timely=True,
                                           amount_accepted_usd="10000.00"),
        settlement=Settlement(agreed_amount_usd="10000.00", agreed_at="2026-01-20",
                              payment_due_date="2026-01-27", tendered_at="2026-01-23T11:00:00Z"),
        siu=SiuBlock(referral_due_date="2026-01-11"),
        recovery=RecoverySummary(net_incurred_usd="10000.00"),
        closed_at="2026-02-20",
        closure_reason="paid_full_and_final",
        created_timestamp="2026-01-06T08:30:00Z",
        updated_timestamp="2026-02-20T14:00:00Z",
    )

    # -- claim 7: accepted, paid and recoverable, ready to be driven to close --
    claims[c7] = Claim(
        locator=c7,
        display_id="104882307",
        policy_locator=p3.policy_locator,
        policyholder_locator=p3.policyholder_locator,
        product_name=p3.product_name,
        line_of_business_code=p3.line_of_business_code,
        loss_cause_code="windstorm_or_hail",
        incident_timestamp="2025-09-20T16:00:00Z",
        notification_timestamp="2025-09-21T09:20:00Z",
        loss_state="FL",
        loss_location="812 Bayshore Dr, Tarpon Springs, FL 34689",
        current_status="open",
        assigned_adjuster_id="ADJ-0003",
        field_values={"claimant_name": ["Elena Marsh"], "claimant_role": ["insured"]},
        sub_claim_locators=[sub4],
        acknowledgment=Acknowledgment(due_date="2025-09-28", basis_days=7, basis="calendar",
                                      sent_at="2025-09-22T10:15:00Z", notice_id="NTC-000008",
                                      method="portal", timely=True, forms_provided=True),
        proof_of_claim=ProofOfClaim(received_at="2025-09-25T00:00:00Z",
                                    decision_due_date="2025-11-20",
                                    items_received=["proof_of_claim"]),
        coverage_decision=CoverageDecision(outcome="accepted", decided_at="2025-10-05",
                                           decision_due_date="2025-11-20", timely=True,
                                           amount_accepted_usd="6000.00"),
        settlement=Settlement(agreed_amount_usd="6000.00", agreed_at="2025-10-05",
                              payment_due_date="2025-12-04"),
        siu=SiuBlock(referral_due_date="2025-09-26"),
        recovery=RecoverySummary(recovery_ids=["REC-000001"], total_recovered_usd="0.00",
                                 net_incurred_usd="6000.00"),
        created_timestamp="2025-09-21T09:20:00Z",
        updated_timestamp="2025-11-28T00:00:00Z",
    )

    # -- subclaim 1: claim 3 dwelling fire, funded loss reserve ----------------
    sub_claims[sub1] = SubClaim(
        locator=sub1,
        claim_locator=c3,
        exposure_locator=_loc("e0e0c0de", 1),
        peril_locator=_loc("d0d0beef", 1),
        peril_name="fire_or_lightning",
        covered_at_loss=True,
        current_status="open",
        loss_reserve=_seed_reserve("loss", "25000.00", "updated", "reserve.opened",
                                   "2026-01-06T09:15:00Z", "initial loss reserve"),
        expense_reserve=_seed_reserve("expense", "1500.00", "updated", "reserve.opened",
                                      "2026-01-06T09:15:00Z", "initial expense reserve"),
        paid_loss_usd="5000.00",
        field_values={"damage_extent": ["kitchen and attic smoke damage"]},
        created_timestamp="2026-01-06T09:15:00Z",
        updated_timestamp="2026-01-22T10:00:00Z",
    )
    add_ledger(sub_claims[sub1], "loss", "reserve.opened", "25000.00", "0.00", "25000.00",
               "25000.00", "2026-01-06T09:15:00Z")
    add_ledger(sub_claims[sub1], "expense", "reserve.opened", "1500.00", "0.00", "1500.00",
               "1500.00", "2026-01-06T09:15:00Z")
    add_ledger(sub_claims[sub1], "loss", "payable.created", "-5000.00", "25000.00", "25000.00",
               "20000.00", "2026-01-22T10:00:00Z", payable_locator=pay1)

    # -- subclaim 2: claim 4 dwelling fire, investigating ---------------------
    sub_claims[sub2] = SubClaim(
        locator=sub2,
        claim_locator=c4,
        exposure_locator=_loc("e0e0c0de", 5),
        peril_locator=_loc("d0d0beef", 18),
        peril_name="fire_or_lightning",
        covered_at_loss=True,
        current_status="open",
        loss_reserve=_seed_reserve("loss", "12000.00", "opened", "reserve.opened",
                                   "2026-01-23T10:00:00Z", "initial loss reserve"),
        expense_reserve=_seed_reserve("expense", "900.00", "opened", "reserve.opened",
                                      "2026-01-23T10:00:00Z", "initial expense reserve"),
        created_timestamp="2026-01-23T10:00:00Z",
        updated_timestamp="2026-01-23T10:00:00Z",
    )
    add_ledger(sub_claims[sub2], "loss", "reserve.opened", "12000.00", "0.00", "12000.00",
               "12000.00", "2026-01-23T10:00:00Z")
    add_ledger(sub_claims[sub2], "expense", "reserve.opened", "900.00", "0.00", "900.00",
               "900.00", "2026-01-23T10:00:00Z")

    # -- subclaim 3: claim 6 collision, paid and closed -----------------------
    sub_claims[sub3] = SubClaim(
        locator=sub3,
        claim_locator=c6,
        exposure_locator=_loc("e0e0c0de", 3),
        peril_locator=_loc("d0d0beef", 9),
        peril_name="collision",
        covered_at_loss=True,
        current_status="closed",
        loss_reserve=_seed_reserve("loss", "10000.00", "closed", "reserve.closed",
                                   "2026-02-20T14:00:00Z", "subclaim closed"),
        expense_reserve=_seed_reserve("expense", "0.00", "closed", "reserve.closed",
                                      "2026-02-20T14:00:00Z", "subclaim closed"),
        paid_loss_usd="10000.00",
        close_reason="paid_full_and_final",
        created_timestamp="2026-01-06T08:30:00Z",
        updated_timestamp="2026-02-20T14:00:00Z",
    )
    add_ledger(sub_claims[sub3], "loss", "reserve.opened", "10000.00", "0.00", "10000.00",
               "10000.00", "2026-01-06T08:30:00Z")
    add_ledger(sub_claims[sub3], "loss", "payable.created", "-10000.00", "10000.00", "10000.00",
               "0.00", "2026-01-23T11:00:00Z", payable_locator=pay2)
    add_ledger(sub_claims[sub3], "loss", "reserve.closed", "0.00", "10000.00", "10000.00",
               "0.00", "2026-02-20T14:00:00Z")

    # -- subclaim 4: claim 7 windstorm, paid with a live recovery -------------
    sub_claims[sub4] = SubClaim(
        locator=sub4,
        claim_locator=c7,
        exposure_locator=_loc("e0e0c0de", 4),
        peril_locator=_loc("d0d0beef", 14),
        peril_name="windstorm_or_hail",
        covered_at_loss=True,
        current_status="open",
        loss_reserve=_seed_reserve("loss", "6000.00", "updated", "reserve.opened",
                                   "2025-09-21T09:20:00Z", "initial loss reserve"),
        expense_reserve=_seed_reserve("expense", "0.00", "opened", "reserve.opened",
                                      "2025-09-21T09:20:00Z", "no expense exposure identified"),
        paid_loss_usd="6000.00",
        field_values={"damage_extent": ["shingle and soffit loss"]},
        created_timestamp="2025-09-21T09:20:00Z",
        updated_timestamp="2025-11-28T00:00:00Z",
    )
    add_ledger(sub_claims[sub4], "loss", "reserve.opened", "6000.00", "0.00", "6000.00",
               "6000.00", "2025-09-21T09:20:00Z")
    add_ledger(sub_claims[sub4], "loss", "payable.created", "-6000.00", "6000.00", "6000.00",
               "0.00", "2025-11-28T00:00:00Z", payable_locator=pay3)

    # -- subclaim 5: claim 5, no cover at the loss date -----------------------
    sub_claims[sub5] = SubClaim(
        locator=sub5,
        claim_locator=c5,
        exposure_locator=_loc("e0e0c0de", 6),
        peril_locator=_loc("d0d0beef", 21),
        peril_name="windstorm_or_hail",
        covered_at_loss=False,
        current_status="closed",
        loss_reserve=_seed_reserve("loss", "0.00", "closed", "reserve.closed",
                                   "2026-01-28T00:00:00Z", "written off on denial"),
        expense_reserve=_seed_reserve("expense", "0.00", "closed", "reserve.closed",
                                      "2026-01-28T00:00:00Z", "written off on denial"),
        close_reason="denied_upheld",
        created_timestamp="2026-01-12T09:00:00Z",
        updated_timestamp="2026-01-28T00:00:00Z",
    )

    # -- payables -------------------------------------------------------------
    payables[pay1] = Payable(
        locator=pay1, sub_claim_locator=sub1, claim_locator=c3, reserve_type="loss",
        amount="5000.00", recipient="Marcus Dell", payment_method="paper_check",
        comment="advance payment on dwelling and contents damage",
        issue_date="2026-01-22", status="created", created_timestamp="2026-01-22T10:00:00Z")
    payables[pay2] = Payable(
        locator=pay2, sub_claim_locator=sub3, claim_locator=c6, reserve_type="loss",
        amount="10000.00", recipient="Lone Star Truck Repair", payment_method="direct_pay_repair_facility",
        comment="tractor repair invoice settled",
        issue_date="2026-01-23", status="cleared", created_timestamp="2026-01-23T11:00:00Z")
    payables[pay3] = Payable(
        locator=pay3, sub_claim_locator=sub4, claim_locator=c7, reserve_type="loss",
        amount="6000.00", recipient="Gulf Coast Restoration LLC", payment_method="ach_direct_deposit",
        comment="roof and soffit repairs",
        issue_date="2025-11-28", status="cleared", created_timestamp="2025-11-28T00:00:00Z")

    # -- notices --------------------------------------------------------------
    notices["NTC-000001"] = ClaimNotice(
        notice_id="NTC-000001", claim_locator=c2, notice_type="acknowledgment",
        recipient="Marcus Dell", method="mail", sent_at="2026-02-11T09:00:00Z",
        body="We received your notice of loss on 10 February 2026 and have begun the claim-handling process.",
        statutory_basis=_NOTICE_BASIS["acknowledgment"], satisfied_clock="acknowledgment",
        timely=True, days_late=0)
    notices["NTC-000002"] = ClaimNotice(
        notice_id="NTC-000002", claim_locator=c3, notice_type="acknowledgment",
        recipient="Marcus Dell", method="portal", sent_at="2026-01-07T10:00:00Z",
        body="We received your notice of loss on 6 January 2026 and have assigned this file for investigation.",
        statutory_basis=_NOTICE_BASIS["acknowledgment"], satisfied_clock="acknowledgment",
        timely=True, days_late=0)
    notices["NTC-000003"] = ClaimNotice(
        notice_id="NTC-000003", claim_locator=c4, notice_type="acknowledgment",
        recipient="Priyanka Vasquez", method="email", sent_at="2026-01-22T09:30:00Z",
        body="We received your notice of loss on 21 January 2026 and have begun the claim-handling process.",
        statutory_basis=_NOTICE_BASIS["acknowledgment"], satisfied_clock="acknowledgment",
        timely=True, days_late=0)
    notices["NTC-000004"] = ClaimNotice(
        notice_id="NTC-000004", claim_locator=c4, notice_type="status_update",
        recipient="Priyanka Vasquez", method="email", sent_at="2026-02-05T09:00:00Z",
        body="Your claim remains under active investigation; no coverage position has been reached.",
        statutory_basis=_NOTICE_BASIS["status_update"], satisfied_clock="status_letter")
    notices["NTC-000005"] = ClaimNotice(
        notice_id="NTC-000005", claim_locator=c5, notice_type="acknowledgment",
        recipient="Otis Bradford", method="mail", sent_at="2026-01-13T08:00:00Z",
        body="We received your notice of loss on 12 January 2026 and have begun the claim-handling process.",
        statutory_basis=_NOTICE_BASIS["acknowledgment"], satisfied_clock="acknowledgment",
        timely=True, days_late=0)
    notices["NTC-000006"] = ClaimNotice(
        notice_id="NTC-000006", claim_locator=c6, notice_type="acknowledgment",
        recipient="Rio Verde Freight LLC", method="email", sent_at="2026-01-07T09:00:00Z",
        body="We received your notice of loss on 6 January 2026 and have begun the claim-handling process.",
        statutory_basis=_NOTICE_BASIS["acknowledgment"], satisfied_clock="acknowledgment",
        timely=True, days_late=0)
    notices["NTC-000007"] = ClaimNotice(
        notice_id="NTC-000007", claim_locator=c6, notice_type="tender_of_payment",
        recipient="Lone Star Truck Repair", method="email", sent_at="2026-01-23T11:00:00Z",
        body="Enclosed is the payment tendered in full and final settlement of this claim.",
        statutory_basis=_NOTICE_BASIS["tender_of_payment"], satisfied_clock="payment_tender",
        timely=True, days_late=0, amount_usd="10000.00")
    notices["NTC-000008"] = ClaimNotice(
        notice_id="NTC-000008", claim_locator=c7, notice_type="acknowledgment",
        recipient="Elena Marsh", method="portal", sent_at="2025-09-22T10:15:00Z",
        body="We received your notice of claim on 21 September 2025 and have begun the claim-handling process.",
        statutory_basis=_NOTICE_BASIS["acknowledgment"], satisfied_clock="acknowledgment",
        timely=True, days_late=0)

    # -- documents ------------------------------------------------------------
    documents["DOC-000001"] = ClaimDocument(
        document_id="DOC-000001", claim_locator=c3, document_type="proof_of_claim",
        direction="inbound", party="Marcus Dell", document_date="2026-01-12",
        received_at="2026-01-12T00:00:00Z", description="Signed proof of claim with contents schedule",
        triggers_clock="coverage_decision")
    documents["DOC-000002"] = ClaimDocument(
        document_id="DOC-000002", claim_locator=c5, document_type="sworn_proof_of_loss",
        direction="inbound", party="Otis Bradford", document_date="2026-01-15",
        received_at="2026-01-15T00:00:00Z", description="Sworn proof of loss",
        triggers_clock="coverage_decision")
    documents["DOC-000003"] = ClaimDocument(
        document_id="DOC-000003", claim_locator=c6, document_type="proof_of_claim",
        direction="inbound", party="Rio Verde Freight LLC", document_date="2026-01-09",
        received_at="2026-01-09T00:00:00Z", description="Proof of claim with repair invoice",
        triggers_clock="coverage_decision")
    documents["DOC-000004"] = ClaimDocument(
        document_id="DOC-000004", claim_locator=c7, document_type="proof_of_claim",
        direction="inbound", party="Elena Marsh", document_date="2025-09-25",
        received_at="2025-09-25T00:00:00Z", description="Proof of claim with roofing estimate",
        triggers_clock="coverage_decision")
    documents["DOC-000005"] = ClaimDocument(
        document_id="DOC-000005", claim_locator=c6, document_type="police_report",
        direction="inbound", party="Austin Police Department", document_date="2026-01-06",
        received_at="2026-01-08T00:00:00Z", description="Texas peace officer's crash report",
        file_reference="APD-2026-0114")

    # -- activities -----------------------------------------------------------
    activities["ACT-000001"] = ClaimActivity(
        activity_id="ACT-000001", claim_locator=c2, activity_type="fnol_taken",
        note_date="2026-02-10", author_id="ADJ-0001",
        description="First notice of loss taken by telephone; dwelling fire reported.")
    activities["ACT-000002"] = ClaimActivity(
        activity_id="ACT-000002", claim_locator=c3, activity_type="coverage_analysis",
        note_date="2026-01-15", author_id="ADJ-0001",
        description="Coverage analysis confirmed the dwelling and contents coverage applies to the fire loss.")
    activities["ACT-000003"] = ClaimActivity(
        activity_id="ACT-000003", claim_locator=c3, activity_type="reserve_set",
        note_date="2026-01-16", author_id="ADJ-0001",
        description="Loss and expense reserves established from the independent adjuster's estimate.")
    activities["ACT-000004"] = ClaimActivity(
        activity_id="ACT-000004", claim_locator=c4, activity_type="coverage_analysis",
        note_date="2026-01-23", author_id="ADJ-0001",
        description="Initial coverage review; awaiting the insured's proof of claim.")
    activities["ACT-000005"] = ClaimActivity(
        activity_id="ACT-000005", claim_locator=c5, activity_type="coverage_analysis",
        note_date="2026-01-16", author_id="ADJ-0001",
        description="Policy term verified against the reported date of loss.")
    activities["ACT-000006"] = ClaimActivity(
        activity_id="ACT-000006", claim_locator=c6, activity_type="subrogation_assessment",
        note_date="2026-01-15", author_id="ADJ-0002",
        description="Reviewed the crash report; no third-party liability identified.")
    activities["ACT-000007"] = ClaimActivity(
        activity_id="ACT-000007", claim_locator=c7, activity_type="file_review",
        note_date="2025-09-26", author_id="ADJ-0003",
        description="File review after the adjuster's roof inspection.")

    # -- regulatory inquiries -------------------------------------------------
    inquiries["INQ-000001"] = RegulatoryInquiry(
        inquiry_id="INQ-000001", claim_locator=c3, inquiry_type="consumer_complaint",
        regulator="California Department of Insurance", jurisdiction="CA",
        complainant="Marcus Dell", received_at="2026-02-01", response_due_date="2026-02-20",
        status="open")
    inquiries["INQ-000002"] = RegulatoryInquiry(
        inquiry_id="INQ-000002", claim_locator=c1, inquiry_type="department_inquiry",
        regulator="California Department of Insurance", jurisdiction="CA",
        complainant="Marcus Dell", received_at="2026-02-15", response_due_date="2026-03-06",
        status="open")
    inquiries["INQ-000003"] = RegulatoryInquiry(
        inquiry_id="INQ-000003", claim_locator=c4, inquiry_type="consumer_complaint",
        regulator="California Department of Insurance", jurisdiction="CA",
        complainant="Priyanka Vasquez", received_at="2026-02-10", response_due_date="2026-03-03",
        status="answered", response_sent_at="2026-02-27",
        response_body="The claim remains under active investigation; the insured has been kept informed.")

    # -- recoveries -----------------------------------------------------------
    recoveries["REC-000001"] = Recovery(
        recovery_id="REC-000001", claim_locator=c7, sub_claim_locator=sub4,
        recovery_type="subrogation", responsible_party="Pinellas County Utility Authority",
        amount_sought_usd="6000.00", amount_recovered_usd="0.00",
        demand_sent_at="2025-11-10", sol_date="2029-09-20", status="demand_sent")

    counters = Counters(
        claim_seq=7,
        claim_display_seq=104882307,
        sub_claim_seq=5,
        ledger_seq=len(ledger_entries),
        payable_seq=3,
        notice_seq=8,
        document_seq=5,
        activity_seq=7,
        inquiry_seq=3,
        recovery_seq=1,
        siu_seq=0,
    )

    return {
        "adjusters": adjusters,
        "policies": policies,
        "claims": claims,
        "sub_claims": sub_claims,
        "ledger_entries": ledger_entries,
        "payables": payables,
        "notices": notices,
        "documents": documents,
        "activities": activities,
        "inquiries": inquiries,
        "recoveries": recoveries,
        "counters": counters,
    }


_FIXTURE_CACHE = None


def _seed_section(name: str):
    """Return an isolated deep copy of one seeded fixture section for a fresh state."""
    global _FIXTURE_CACHE
    if _FIXTURE_CACHE is None:
        _FIXTURE_CACHE = _build_fixture()
    value = _FIXTURE_CACHE[name]
    if isinstance(value, dict):
        return {key: row.model_copy(deep=True) for key, row in value.items()}
    return value.model_copy(deep=True)


# ---------------------------------------------------------------------------
# Authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/current_time", "/profile", "/adjusters", "/policies", "/claims", "/sub_claims",
        "/ledger_entries", "/payables", "/notices", "/documents", "/activities",
        "/inquiries", "/recoveries", "/counters",
    ],
    "advance": [
        "/current_time", "/adjusters", "/claims", "/sub_claims", "/ledger_entries",
        "/payables", "/notices", "/documents", "/activities", "/inquiries",
        "/recoveries", "/counters",
    ],
    "protected": ["/profile", "/policies"],
    "collections": {
        "/adjusters": {"key": "adjuster_id"},
        "/policies": {"key": "policy_locator"},
        "/claims": {"key": "locator", "counter": "/counters/claim_seq"},
        "/sub_claims": {"key": "locator", "counter": "/counters/sub_claim_seq"},
        "/ledger_entries": {"key": "entry_id", "counter": "/counters/ledger_seq"},
        "/payables": {"key": "locator", "counter": "/counters/payable_seq"},
        "/notices": {"key": "notice_id", "counter": "/counters/notice_seq"},
        "/documents": {"key": "document_id", "counter": "/counters/document_seq"},
        "/activities": {"key": "activity_id", "counter": "/counters/activity_seq"},
        "/inquiries": {"key": "inquiry_id", "counter": "/counters/inquiry_seq"},
        "/recoveries": {"key": "recovery_id", "counter": "/counters/recovery_seq"},
    },
}


def _unreversed_paid(payables: dict, sub_claim_locator: str, reserve_type: str) -> Decimal:
    """Sum the unreversed, non-reversal payables of one reserve type on a subclaim."""
    total = Decimal("0")
    for key in sorted(payables):
        row = payables[key]
        if row.get("sub_claim_locator") != sub_claim_locator or row.get("reserve_type") != reserve_type:
            continue
        if row.get("reversed_locator") is not None or row.get("reversal_locator") is not None:
            continue
        try:
            total += Decimal(str(row.get("amount", "0")))
        except Exception:
            continue
    return total


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate an authored state transition; raise ValueError when the edit is invalid.

    The hook owns domain invariants only: referential integrity, identity copies,
    the reserve/payable relation and committed-history immutability.
    """
    if mode not in ("seed", "advance"):
        raise ValueError(f"unknown authoring mode: {mode!r}")

    policies = after.get("policies", {}) or {}
    claims = after.get("claims", {}) or {}
    sub_claims = after.get("sub_claims", {}) or {}
    payables = after.get("payables", {}) or {}
    ledger = after.get("ledger_entries", {}) or {}

    for claim_key in sorted(claims):
        claim = claims[claim_key]
        locator = claim.get("locator")
        if locator != claim_key:
            raise ValueError(f"claim key {claim_key!r} does not match its locator")
        policy = policies.get(claim.get("policy_locator"))
        if policy is None:
            raise ValueError(f"claim {locator!r} references an unknown policy")
        if claim.get("policyholder_locator") != policy.get("policyholder_locator"):
            raise ValueError(f"claim {locator!r} carries a conflicting policyholder identity copy")
        if claim.get("product_name") != policy.get("product_name"):
            raise ValueError(f"claim {locator!r} carries a conflicting product identity copy")
        for sub_locator in claim.get("sub_claim_locators", []) or []:
            if sub_locator not in sub_claims:
                raise ValueError(f"claim {locator!r} references unknown subclaim {sub_locator!r}")

    for sub_key in sorted(sub_claims):
        sub = sub_claims[sub_key]
        if sub.get("locator") != sub_key:
            raise ValueError(f"subclaim key {sub_key!r} does not match its locator")
        claim = claims.get(sub.get("claim_locator"))
        if claim is None:
            raise ValueError(f"subclaim {sub_key!r} references an unknown claim")
        if sub_key not in (claim.get("sub_claim_locators") or []):
            raise ValueError(f"subclaim {sub_key!r} is not listed on its parent claim")
        policy = policies.get(claim.get("policy_locator"), {})
        exposures = {e.get("exposure_locator"): e for e in (policy.get("exposures") or [])}
        exposure = exposures.get(sub.get("exposure_locator"))
        if exposure is None:
            raise ValueError(f"subclaim {sub_key!r} references an exposure that is not on its policy")
        perils = {p.get("peril_locator"): p for p in (exposure.get("perils") or [])}
        if sub.get("peril_locator") not in perils:
            raise ValueError(f"subclaim {sub_key!r} references a peril that is not on its exposure")
        for entry_id in (sub.get("loss_ledger_entry_ids") or []) + (sub.get("expense_ledger_entry_ids") or []):
            if entry_id not in ledger:
                raise ValueError(f"subclaim {sub_key!r} references unknown ledger entry {entry_id!r}")
        for rtype in ("loss", "expense"):
            reserve = sub.get(f"{rtype}_reserve") or {}
            try:
                indicated = Decimal(str(reserve.get("current_amount", "0")))
            except Exception as exc:
                raise ValueError(f"subclaim {sub_key!r} has an unparseable {rtype} reserve") from exc
            paid = _unreversed_paid(payables, sub_key, rtype)
            if indicated < paid:
                raise ValueError(
                    f"subclaim {sub_key!r} {rtype} reserve {indicated} is below {paid} of unreversed payables")

    for pay_key in sorted(payables):
        row = payables[pay_key]
        if row.get("locator") != pay_key:
            raise ValueError(f"payable key {pay_key!r} does not match its locator")
        sub = sub_claims.get(row.get("sub_claim_locator"))
        if sub is None:
            raise ValueError(f"payable {pay_key!r} references an unknown subclaim")
        if row.get("claim_locator") != sub.get("claim_locator"):
            raise ValueError(f"payable {pay_key!r} carries a conflicting claim link")
        if row.get("reserve_type") not in ("loss", "expense"):
            raise ValueError(f"payable {pay_key!r} carries an invalid reserve type")

    for claim_key in sorted(claims):
        claim = claims[claim_key]
        for inquiry_id in claim.get("regulatory_inquiry_ids") or []:
            inquiry = (after.get("inquiries", {}) or {}).get(inquiry_id)
            if inquiry is None or inquiry.get("claim_locator") != claim_key:
                raise ValueError(f"claim {claim_key!r} references unknown inquiry {inquiry_id!r}")
        for recovery_id in ((claim.get("recovery") or {}).get("recovery_ids") or []):
            recovery = (after.get("recoveries", {}) or {}).get(recovery_id)
            if recovery is None or recovery.get("claim_locator") != claim_key:
                raise ValueError(f"claim {claim_key!r} references unknown recovery {recovery_id!r}")

    for notice_key in sorted(after.get("notices", {}) or {}):
        if (after["notices"][notice_key].get("claim_locator")) not in claims:
            raise ValueError(f"notice {notice_key!r} references an unknown claim")
    for doc_key in sorted(after.get("documents", {}) or {}):
        if (after["documents"][doc_key].get("claim_locator")) not in claims:
            raise ValueError(f"document {doc_key!r} references an unknown claim")
    for act_key in sorted(after.get("activities", {}) or {}):
        if (after["activities"][act_key].get("claim_locator")) not in claims:
            raise ValueError(f"activity {act_key!r} references an unknown claim")

    if mode == "advance":
        before_ledger = before.get("ledger_entries", {}) or {}
        for entry_id in sorted(before_ledger):
            if after.get("ledger_entries", {}).get(entry_id) != before_ledger[entry_id]:
                raise ValueError(f"committed ledger entry {entry_id!r} may not be rewritten")
        for section in ("notices", "documents", "activities", "payables"):
            before_section = before.get(section, {}) or {}
            after_section = after.get(section, {}) or {}
            for key in sorted(before_section):
                if key not in after_section:
                    raise ValueError(f"committed {section} record {key!r} may not be deleted")
        before_claims = before.get("claims", {}) or {}
        for key in sorted(before_claims):
            old_claim = before_claims[key]
            new_claim = claims.get(key)
            if new_claim is None:
                raise ValueError(f"committed claim {key!r} may not be deleted")
            for field in ("locator", "display_id", "policy_locator", "created_timestamp"):
                if old_claim.get(field) != new_claim.get(field):
                    raise ValueError(f"committed claim field {field!r} of {key!r} may not be rewritten")
            # A closure fact is immutable once recorded; the first closure is a legitimate effect.
            for field in ("closed_at", "closure_reason"):
                if old_claim.get(field) is not None and old_claim.get(field) != new_claim.get(field):
                    raise ValueError(f"committed closure field {field!r} of {key!r} may not be rewritten")
        before_counters = before.get("counters", {}) or {}
        after_counters = after.get("counters", {}) or {}
        for name in sorted(before_counters):
            if int(before_counters[name]) > int(after_counters.get(name, 0)):
                raise ValueError(f"counter {name!r} may not move backwards")


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------

class PropertyCasualtyClaimsDesk:
    """Carrier-side property & casualty claim-adjustment desk."""

    def __init__(self, config: dict):
        """Initialise the desk; ALL state lives in self.config."""
        self.config = ClaimsDeskState(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    def _today(self) -> str:
        return self.config.profile.today

    def _rules(self, state: str) -> dict:
        if not state:
            state = self.config.profile.default_jurisdiction
        for row in _JURISDICTION_RULES:
            if row["state"] == state:
                return row
        for row in _JURISDICTION_RULES:
            if row["state"] == "NAIC-DEFAULT":
                return row
        return {}

    @staticmethod
    def _window(rules: dict, key: str, fallback: int):
        value = rules.get(key)
        return fallback if value is None else value

    def _add_business_days(self, start: _dt.date, days: int) -> _dt.date:
        holidays = self.config.profile.business_day_holidays
        current = start
        added = 0
        while added < days:
            current = current + _dt.timedelta(days=1)
            if current.weekday() < 5 and current.isoformat() not in holidays:
                added += 1
        return current

    def _add_days(self, basis_date: str, days: int, basis: str) -> str:
        start = _as_date(basis_date)
        if days <= 0:
            return start.isoformat()
        if basis in ("business", "working"):
            return self._add_business_days(start, days).isoformat()
        return (start + _dt.timedelta(days=days)).isoformat()

    def _bump(self, name: str) -> int:
        counters = self.config.counters
        setattr(counters, name, getattr(counters, name) + 1)
        return getattr(counters, name)

    def _new_claim_locator(self) -> str:
        return "8a1d3f6e" + f"{self._bump('claim_seq'):024x}"

    def _new_sub_claim_locator(self) -> str:
        return "5b2e9a41" + f"{self._bump('sub_claim_seq'):024x}"

    def _new_payable_locator(self) -> str:
        return "9c4d1b7a" + f"{self._bump('payable_seq'):024x}"

    def _new_ledger_entry_id(self) -> str:
        return f"LED-{self._bump('ledger_seq'):06d}"

    def _paid(self, sub_claim_locator: str, reserve_type: str) -> Decimal:
        total = Decimal("0")
        for locator in sorted(self.config.payables):
            row = self.config.payables[locator]
            if row.sub_claim_locator != sub_claim_locator or row.reserve_type != reserve_type:
                continue
            if row.reversed_locator is not None or row.reversal_locator is not None:
                continue
            total += _amount(row.amount)
        return total

    @staticmethod
    def _reserve_of(sub: SubClaim, reserve_type: str) -> Reserve:
        return sub.loss_reserve if reserve_type == "loss" else sub.expense_reserve

    def _outstanding(self, sub: SubClaim, reserve_type: str) -> Decimal:
        reserve = self._reserve_of(sub, reserve_type)
        return _amount(reserve.current_amount) - self._paid(sub.locator, reserve_type)

    def _recovered_for_sub(self, sub_claim_locator: str) -> Decimal:
        total = Decimal("0")
        for locator in sorted(self.config.recoveries):
            row = self.config.recoveries[locator]
            if row.sub_claim_locator == sub_claim_locator:
                total += _amount(row.amount_recovered_usd)
        return total

    def _accepted_amount(self, claim: Claim) -> Decimal:
        if claim.coverage_decision.amount_accepted_usd is not None:
            return _amount(claim.coverage_decision.amount_accepted_usd)
        return Decimal("0")

    def _claim_paid(self, claim: Claim) -> Decimal:
        total = Decimal("0")
        for sub_locator in claim.sub_claim_locators:
            total += self._paid(sub_locator, "loss") + self._paid(sub_locator, "expense")
        return total

    def _claim_outstanding_reserves(self, claim: Claim) -> Decimal:
        total = Decimal("0")
        for sub_locator in claim.sub_claim_locators:
            sub = self.config.sub_claims.get(sub_locator)
            if sub is None:
                continue
            total += self._outstanding(sub, "loss") + self._outstanding(sub, "expense")
        return total

    def _refresh_recovery_totals(self, claim: Claim) -> None:
        total = Decimal("0")
        for recovery_id in claim.recovery.recovery_ids:
            row = self.config.recoveries.get(recovery_id)
            if row is not None:
                total += _amount(row.amount_recovered_usd)
        claim.recovery.total_recovered_usd = _money(total)
        incurred = self._claim_paid(claim) + self._claim_outstanding_reserves(claim)
        claim.recovery.net_incurred_usd = _money(incurred - total)

    def _authority_limit(self, adjuster_id: Optional[str]) -> Optional[str]:
        if adjuster_id is None:
            return None
        adjuster = self.config.adjusters.get(adjuster_id)
        if adjuster is None:
            return None
        for tier in self.config.profile.authority_tiers:
            if tier.tier == adjuster.claims_tier:
                return tier.limit_usd
        return None

    def _effective_decision_due(self, claim: Claim) -> Optional[str]:
        """Return the coverage-decision due date, honouring a fraud extension on file."""
        base = claim.coverage_decision.decision_due_date or claim.proof_of_claim.decision_due_date
        extended = claim.coverage_decision.extended_due_date
        if extended is None and claim.siu.referred:
            extended = claim.proof_of_claim.extended_due_date
        return extended or base

    def _user(self, claim_locator: str) -> Optional[Claim]:
        return self.config.claims.get(claim_locator)

    # -- response builders --------------------------------------------------

    @staticmethod
    def _ledger_dict(entry: LedgerLineItem) -> dict:
        return {
            "change_timestamp": entry.change_timestamp,
            "change_type": entry.change_type,
            "amount_change": entry.amount_change,
            "new_amount": entry.new_amount,
            "old_amount": entry.old_amount,
            "reserve_balance": entry.reserve_balance,
            "payable_locator": entry.payable_locator,
        }

    def _ledger_rows(self, sub: SubClaim, reserve_type: str) -> List[dict]:
        ids = sub.loss_ledger_entry_ids if reserve_type == "loss" else sub.expense_ledger_entry_ids
        rows = []
        for entry_id in ids:
            entry = self.config.ledger_entries.get(entry_id)
            if entry is not None:
                rows.append(self._ledger_dict(entry))
        return rows

    def _subclaim_dict(self, sub: SubClaim, include_ledgers: bool = True) -> dict:
        return {
            "locator": sub.locator,
            "claim_locator": sub.claim_locator,
            "exposure_locator": sub.exposure_locator,
            "peril_locator": sub.peril_locator,
            "peril_name": sub.peril_name,
            "covered_at_loss": sub.covered_at_loss,
            "current_status": sub.current_status,
            "reserve_currency": sub.reserve_currency,
            "loss_reserve": sub.loss_reserve.model_dump(),
            "expense_reserve": sub.expense_reserve.model_dump(),
            "loss_ledger": self._ledger_rows(sub, "loss") if include_ledgers else [],
            "expense_ledger": self._ledger_rows(sub, "expense") if include_ledgers else [],
            "paid_loss_usd": sub.paid_loss_usd,
            "paid_expense_usd": sub.paid_expense_usd,
            "field_values": sub.field_values,
            "close_reason": sub.close_reason,
            "created_timestamp": sub.created_timestamp,
            "updated_timestamp": sub.updated_timestamp,
        }

    def _claim_dict(self, claim: Claim, include_subclaims: bool = True, include_ledgers: bool = True) -> dict:
        subs = []
        if include_subclaims:
            for locator in claim.sub_claim_locators:
                sub = self.config.sub_claims.get(locator)
                if sub is not None:
                    subs.append(self._subclaim_dict(sub, include_ledgers))
        return {
            "locator": claim.locator,
            "display_id": claim.display_id,
            "policy_locator": claim.policy_locator,
            "policyholder_locator": claim.policyholder_locator,
            "product_name": claim.product_name,
            "line_of_business_code": claim.line_of_business_code,
            "loss_cause_code": claim.loss_cause_code,
            "incident_timestamp": claim.incident_timestamp,
            "notification_timestamp": claim.notification_timestamp,
            "loss_state": claim.loss_state,
            "loss_location": claim.loss_location,
            "current_status": claim.current_status,
            "assigned_adjuster_id": claim.assigned_adjuster_id,
            "field_values": claim.field_values,
            "sub_claims": subs,
            "acknowledgment": claim.acknowledgment.model_dump(),
            "proof_of_claim": claim.proof_of_claim.model_dump(),
            "coverage_decision": claim.coverage_decision.model_dump(),
            "status_letters": [row.model_dump() for row in claim.status_letters],
            "settlement": claim.settlement.model_dump(),
            "siu": claim.siu.model_dump(),
            "recovery": claim.recovery.model_dump(),
            "regulatory_inquiries": list(claim.regulatory_inquiry_ids),
            "closed_at": claim.closed_at,
            "reopened_at": claim.reopened_at,
            "closure_reason": claim.closure_reason,
            "reopen_reason": claim.reopen_reason,
            "created_timestamp": claim.created_timestamp,
            "updated_timestamp": claim.updated_timestamp,
        }

    @staticmethod
    def _payable_dict(payable: Payable) -> dict:
        return {
            "locator": payable.locator,
            "created_timestamp": payable.created_timestamp,
            "amount": payable.amount,
            "claim_locator": payable.claim_locator,
            "sub_claim_locator": payable.sub_claim_locator,
            "reserve_type": payable.reserve_type,
            "reserve_currency": payable.reserve_currency,
            "recipient": payable.recipient,
            "payment_method": payable.payment_method,
            "comment": payable.comment,
            "issue_date": payable.issue_date,
            "status": payable.status,
            "reversal_locator": payable.reversal_locator,
            "reversed_locator": payable.reversed_locator,
        }

    @staticmethod
    def _notice_dict(notice: ClaimNotice) -> dict:
        return {
            "notice_id": notice.notice_id,
            "claim_locator": notice.claim_locator,
            "sub_claim_locator": notice.sub_claim_locator,
            "notice_type": notice.notice_type,
            "recipient": notice.recipient,
            "method": notice.method,
            "sent_at": notice.sent_at,
            "body": notice.body,
            "statutory_basis": notice.statutory_basis,
            "citations": list(notice.citations),
            "satisfied_clock": notice.satisfied_clock,
            "timely": notice.timely,
            "days_late": notice.days_late,
            "amount_usd": notice.amount_usd,
        }

    @staticmethod
    def _recovery_dict(recovery: Recovery) -> dict:
        return {
            "recovery_id": recovery.recovery_id,
            "claim_locator": recovery.claim_locator,
            "sub_claim_locator": recovery.sub_claim_locator,
            "recovery_type": recovery.recovery_type,
            "responsible_party": recovery.responsible_party,
            "amount_sought_usd": recovery.amount_sought_usd,
            "amount_recovered_usd": recovery.amount_recovered_usd,
            "demand_sent_at": recovery.demand_sent_at,
            "sol_date": recovery.sol_date,
            "status": recovery.status,
            "received_at": recovery.received_at,
        }

    # -- ledger writers -----------------------------------------------------

    def _write_ledger(self, sub: SubClaim, reserve_type: str, change_type: str,
                      amount_change: Decimal, old_amount: Decimal, new_amount: Decimal,
                      payable_locator: Optional[str] = None) -> LedgerLineItem:
        reserve = self._reserve_of(sub, reserve_type)
        balance = new_amount - self._paid(sub.locator, reserve_type)
        entry = LedgerLineItem(
            entry_id=self._new_ledger_entry_id(),
            sub_claim_locator=sub.locator,
            reserve_type=reserve_type,
            change_timestamp=self._now(),
            change_type=change_type,
            amount_change=_money(amount_change),
            reserve_balance=_money(balance),
            new_amount=_money(new_amount),
            old_amount=_money(old_amount),
            payable_locator=payable_locator,
        )
        self.config.ledger_entries[entry.entry_id] = entry
        if reserve_type == "loss":
            sub.loss_ledger_entry_ids.append(entry.entry_id)
        else:
            sub.expense_ledger_entry_ids.append(entry.entry_id)
        reserve.updated_timestamp = self._now()
        return entry

    def _refresh_paid(self, sub: SubClaim) -> None:
        sub.paid_loss_usd = _money(self._paid(sub.locator, "loss"))
        sub.paid_expense_usd = _money(self._paid(sub.locator, "expense"))
        sub.updated_timestamp = self._now()
        claim = self.config.claims.get(sub.claim_locator)
        if claim is not None:
            self._refresh_recovery_totals(claim)

    # -- derived deadlines --------------------------------------------------

    def _status_for(self, due_date: str, today: str, met: bool) -> tuple:
        remaining = _days_between(today, due_date)
        if met:
            return remaining, "met"
        if remaining < 0:
            return remaining, "missed"
        if remaining <= 3:
            return remaining, "at_risk"
        if remaining <= 14:
            return remaining, "due_soon"
        return remaining, "upcoming"

    def _deadlines_for_claim(self, claim: Claim) -> List[dict]:
        today = self._today()
        rules = self._rules(claim.loss_state)
        rows: List[dict] = []

        def push(kind, subject_type, subject_id, basis_date, due_date, met, basis, exposure="0.00"):
            remaining, status = self._status_for(due_date, today, met)
            rows.append({
                "kind": kind,
                "subject_type": subject_type,
                "subject_id": subject_id,
                "basis_date": basis_date,
                "due_date": due_date,
                "days_remaining": remaining,
                "status": status,
                "statutory_basis": basis,
                "exposure_usd": exposure,
            })

        # acknowledgment
        ack_basis = _as_date(claim.notification_timestamp).isoformat()
        push("acknowledgment", "claim", claim.display_id, ack_basis,
             claim.acknowledgment.due_date, claim.acknowledgment.sent_at is not None,
             rules.get("ack_authority", "NAIC Model #900"))

        # coverage decision -- the effective due date honours a valid fraud extension
        coverage_due = self._effective_decision_due(claim)
        if coverage_due is not None and claim.proof_of_claim.received_at is not None:
            decision_basis = claim.proof_of_claim.received_at
            if claim.reopened_at is not None and claim.coverage_decision.outcome is None:
                decision_basis = claim.reopened_at
            push("coverage_decision", "claim", claim.display_id,
                 _as_date(decision_basis).isoformat(), coverage_due,
                 claim.coverage_decision.outcome is not None,
                 rules.get("decision_authority", "NAIC Model #900"))

        # interim status letters
        if claim.status_letters:
            last = claim.status_letters[-1]
            push("status_letter", "claim", claim.display_id,
                 _as_date(last.sent_at).isoformat() if last.sent_at else ack_basis,
                 last.next_due_date, False, "10 CCR § 2695.7(c)(1)")

        # payment tender
        if claim.settlement.payment_due_date is not None:
            basis = claim.settlement.agreed_at or (claim.coverage_decision.decided_at or ack_basis)
            met = claim.settlement.tendered_at is not None
            exposure = Decimal("0")
            remaining = _days_between(today, claim.settlement.payment_due_date)
            rate = rules.get("late_interest_rate")
            if not met and remaining < 0 and rate is not None:
                amount = self._accepted_amount(claim)
                if rules.get("late_interest_basis") == "monthly":
                    exposure = amount * _amount(rate) * Decimal(-remaining) / Decimal("30")
                else:
                    exposure = amount * _amount(rate) * Decimal(-remaining) / Decimal("365")
            push("payment_tender", "payable", claim.display_id, basis,
                 claim.settlement.payment_due_date, met,
                 rules.get("payment_authority", "NAIC Model #902-1"), _money(exposure))

        # SIU referral
        if not claim.siu.referred and claim.siu.referral_due_date and claim.current_status != "closed":
            push("siu_referral", "claim", claim.display_id, ack_basis,
                 claim.siu.referral_due_date, False, "10 CCR § 2695.7(k)")

        # regulatory inquiries
        for inquiry_id in claim.regulatory_inquiry_ids:
            inquiry = self.config.inquiries.get(inquiry_id)
            if inquiry is None:
                continue
            push("regulatory_inquiry_response", "inquiry", inquiry.inquiry_id,
                 inquiry.received_at, inquiry.response_due_date,
                 inquiry.status != "open", "Vt. Reg. I-1979-02 § 5C")

        # recovery limitation dates
        for recovery_id in claim.recovery.recovery_ids:
            recovery = self.config.recoveries.get(recovery_id)
            if recovery is None:
                continue
            push("subrogation_sol", "recovery", recovery.recovery_id,
                 _as_date(claim.incident_timestamp).isoformat(), recovery.sol_date,
                 recovery.status == "recovered",
                 rules.get("sol_authority", "underlying tort limitation"))

        # closure clocks
        if claim.current_status == "closed" and claim.closed_at:
            window = self.config.profile.policy_windows.reopen_window_days
            push("reopen_window", "claim", claim.display_id, claim.closed_at,
                 self._add_days(claim.closed_at, window, "calendar"),
                 claim.reopened_at is not None, "carrier reopen window")
            retention = self.config.profile.policy_windows.record_retention_years
            push("record_retention", "claim", claim.display_id, claim.closed_at,
                 _add_years(_as_date(claim.closed_at), retention).isoformat(),
                 False, "record retention policy")
        return rows

    def _all_deadlines(self) -> List[dict]:
        rows: List[dict] = []
        for locator in sorted(self.config.claims,
                              key=lambda key: self.config.claims[key].display_id):
            rows.extend(self._deadlines_for_claim(self.config.claims[locator]))
        for index, row in enumerate(rows, start=1):
            row["deadline_id"] = f"DL-{index:04d}"
        return rows

    def _claim_has_missed(self, claim: Claim) -> bool:
        return any(row["status"] == "missed" for row in self._deadlines_for_claim(claim))

    # ------------------------------------------------------------------
    # 1. get_desk_profile
    # ------------------------------------------------------------------
    @tool
    def get_desk_profile(self) -> dict:
        """Read the single desk configuration every deadline and authority check depends on.

        Returns:
            The desk profile including simulated today, policy windows, holidays and authority tiers.
        """
        return self.config.profile.model_dump()

    # ------------------------------------------------------------------
    # 2. get_reference_data
    # ------------------------------------------------------------------
    @tool
    def get_reference_data(self, table: Optional[str] = None, query: Optional[str] = None,
                           limit: int = 50) -> dict:
        """Discover the shipped code tables before writing any record.

        Args:
            table: Table name to fetch; null returns all tables.
            query: Case-insensitive substring filter over code/description.
            limit: Maximum rows per table.

        Returns:
            A dict with a `tables` key holding the requested rows.
        """
        if table is not None and table not in _REFERENCE_DATA:
            return {"error": "UNKNOWN_TABLE", "table": table}
        names = [table] if table is not None else sorted(_REFERENCE_DATA)
        needle = query.lower() if query else None
        cap = max(0, int(limit))
        output: Dict[str, list] = {}
        for name in names:
            rows = _REFERENCE_DATA[name]
            if needle:
                filtered = []
                for row in rows:
                    haystack = " ".join(str(value) for value in row.values()).lower()
                    if needle in haystack:
                        filtered.append(row)
                rows = filtered
            output[name] = [dict(row) for row in rows[:cap]]
        return {"tables": output}

    # ------------------------------------------------------------------
    # 3. search_policies
    # ------------------------------------------------------------------
    @tool
    def search_policies(self, policy_number: Optional[str] = None, policyholder_name: Optional[str] = None,
                        loss_state: Optional[str] = None, line_of_business_code: Optional[str] = None,
                        limit: int = 25) -> dict:
        """Find the policy a claim is opened against, by number, insured name, state or line of business.

        Args:
            policy_number: Policy display id.
            policyholder_name: Insured name (case-insensitive substring).
            loss_state: Coverage territory state filter.
            line_of_business_code: NAIC line of business filter.
            limit: Maximum results.

        Returns:
            A dict with a `policies` list of matching policy summaries.
        """
        if not any([policy_number, policyholder_name, loss_state, line_of_business_code]):
            return {"error": "SEARCH_FILTER_REQUIRED",
                    "detail": "Supply at least one of policy_number, policyholder_name, loss_state or line_of_business_code."}
        results = []
        for locator in sorted(self.config.policies):
            policy = self.config.policies[locator]
            if policy_number and policy.display_id != policy_number:
                continue
            if policyholder_name and policyholder_name.lower() not in policy.policyholder_name.lower():
                continue
            if loss_state and policy.coverage_territory_state != loss_state:
                continue
            if line_of_business_code and policy.line_of_business_code != line_of_business_code:
                continue
            results.append({
                "policy_locator": policy.policy_locator,
                "display_id": policy.display_id,
                "policyholder_name": policy.policyholder_name,
                "product_name": policy.product_name,
                "line_of_business_code": policy.line_of_business_code,
                "status": policy.status,
                "effective_date": policy.effective_date,
                "expiration_date": policy.expiration_date,
                "coverage_territory_state": policy.coverage_territory_state,
                "prior_claims_count": policy.prior_claims_count,
            })
        return {"policies": results[:max(0, int(limit))]}

    # ------------------------------------------------------------------
    # 4. get_policy
    # ------------------------------------------------------------------
    @tool
    def get_policy(self, policy_locator: Optional[str] = None) -> dict:
        """Read the full policy projection: term, status, coverages, exposures and perils.

        Args:
            policy_locator: Policy locator from search_policies.

        Returns:
            The full policy projection, or a POLICY_NOT_FOUND refusal.
        """
        policy = self.config.policies.get(policy_locator or "")
        if policy is None:
            return {"error": "POLICY_NOT_FOUND", "policy_locator": policy_locator}
        return policy.model_dump()

    # ------------------------------------------------------------------
    # 5. list_adjusters
    # ------------------------------------------------------------------
    @tool
    def list_adjusters(self, jurisdiction: Optional[str] = None, claims_tier: Optional[str] = None,
                       status: Optional[str] = None, limit: int = 25) -> dict:
        """Discover an assignable, authority-bearing handler for a claim.

        Args:
            jurisdiction: 2-letter state the adjuster must be licensed in.
            claims_tier: Authority tier filter.
            status: Assignment-eligibility status filter.
            limit: Maximum results.

        Returns:
            A dict with an `adjusters` list including derived authority limit and open claim count.
        """
        live = [claim for claim in self.config.claims.values() if claim.current_status in ("pending", "open")]
        results = []
        for adjuster_id in sorted(self.config.adjusters):
            adjuster = self.config.adjusters[adjuster_id]
            if jurisdiction and jurisdiction not in adjuster.license_states:
                continue
            if claims_tier and adjuster.claims_tier != claims_tier:
                continue
            if status and adjuster.status != status:
                continue
            open_count = sum(1 for claim in live if claim.assigned_adjuster_id == adjuster_id)
            results.append({
                "adjuster_id": adjuster.adjuster_id,
                "name": adjuster.name,
                "license_states": list(adjuster.license_states),
                "claims_tier": adjuster.claims_tier,
                "authority_limit_usd": self._authority_limit(adjuster.adjuster_id),
                "supervisor_id": adjuster.supervisor_id,
                "region": adjuster.region,
                "open_claim_count": open_count,
                "status": adjuster.status,
            })
        return {"adjusters": results[:max(0, int(limit))]}

    # ------------------------------------------------------------------
    # 6. list_claims
    # ------------------------------------------------------------------
    @tool
    def list_claims(self, status: Optional[str] = None, assigned_adjuster_id: Optional[str] = None,
                    loss_state: Optional[str] = None, policy_locator: Optional[str] = None,
                    notification_from: Optional[str] = None, notification_to: Optional[str] = None,
                    overdue_only: bool = False, limit: int = 25, paging_token: Optional[str] = None) -> dict:
        """Read the work queue and overdue inventory of claims.

        Args:
            status: current_status filter.
            assigned_adjuster_id: Assignee filter.
            loss_state: Jurisdiction filter.
            policy_locator: Policy filter.
            notification_from: Lower bound on notification_timestamp (date).
            notification_to: Upper bound on notification_timestamp (date).
            overdue_only: Return only claims with a missed derived deadline.
            limit: Page size.
            paging_token: Opaque continuation token from a prior page.

        Returns:
            A ClaimPageResponse with `claims` (ledgers omitted) and `pagingToken`.
        """
        ordered = sorted(self.config.claims.values(), key=lambda claim: claim.display_id)
        selected = []
        for claim in ordered:
            if status and claim.current_status != status:
                continue
            if assigned_adjuster_id and claim.assigned_adjuster_id != assigned_adjuster_id:
                continue
            if loss_state and claim.loss_state != loss_state:
                continue
            if policy_locator and claim.policy_locator != policy_locator:
                continue
            if notification_from and _as_date(claim.notification_timestamp) < _as_date(notification_from):
                continue
            if notification_to and _as_date(claim.notification_timestamp) > _as_date(notification_to):
                continue
            if overdue_only and not self._claim_has_missed(claim):
                continue
            selected.append(claim)
        try:
            offset = int(paging_token) if paging_token else 0
        except ValueError:
            offset = 0
        page = selected[offset:offset + max(0, int(limit))]
        token = str(offset + len(page)) if offset + len(page) < len(selected) else None
        summaries = []
        for claim in page:
            summaries.append({
                "locator": claim.locator,
                "display_id": claim.display_id,
                "policy_locator": claim.policy_locator,
                "product_name": claim.product_name,
                "line_of_business_code": claim.line_of_business_code,
                "current_status": claim.current_status,
                "loss_state": claim.loss_state,
                "loss_cause_code": claim.loss_cause_code,
                "notification_timestamp": claim.notification_timestamp,
                "assigned_adjuster_id": claim.assigned_adjuster_id,
                "acknowledgment": {
                    "due_date": claim.acknowledgment.due_date,
                    "basis_days": claim.acknowledgment.basis_days,
                    "sent_at": claim.acknowledgment.sent_at,
                    "timely": claim.acknowledgment.timely,
                },
                "coverage_decision": {
                    "outcome": claim.coverage_decision.outcome,
                    "decided_at": claim.coverage_decision.decided_at,
                },
                "closed_at": claim.closed_at,
            })
        return {"claims": summaries, "pagingToken": token}

    # ------------------------------------------------------------------
    # 7. get_claim
    # ------------------------------------------------------------------
    @tool
    def get_claim(self, claim_locator: Optional[str] = None) -> dict:
        """Read one complete claim file including subclaims, reserves, ledgers and derived clocks.

        Args:
            claim_locator: Claim locator from create_claim or list_claims.

        Returns:
            The full ClaimResponse, or a CLAIM_NOT_FOUND refusal.
        """
        claim = self.config.claims.get(claim_locator or "")
        if claim is None:
            return {"error": "CLAIM_NOT_FOUND", "claim_locator": claim_locator}
        return self._claim_dict(claim, include_subclaims=True, include_ledgers=True)

    # ------------------------------------------------------------------
    # 8. create_claim
    # ------------------------------------------------------------------
    @tool
    def create_claim(self, policy_locator: Optional[str] = None, incident_timestamp: Optional[str] = None,
                     notification_timestamp: Optional[str] = None, loss_cause_code: Optional[str] = None,
                     loss_state: Optional[str] = None, loss_location: Optional[str] = None,
                     line_of_business_code: Optional[str] = None,
                     field_values: Optional[Dict[str, List[str]]] = None,
                     claimant: Optional[dict] = None, initial_status: str = "pending") -> dict:
        """Open the FNOL claim file against a policy, deriving the acknowledgment and SIU clocks.

        Args:
            policy_locator: Claimed policy from search_policies.
            incident_timestamp: ISO-8601 date/time of the loss.
            notification_timestamp: ISO-8601 FNOL receipt.
            loss_cause_code: From loss_cause_codes.
            loss_state: 2-letter jurisdiction; must be a licensed jurisdiction.
            loss_location: Loss address/description.
            line_of_business_code: NAIC LOB; null defaults to the policy's.
            field_values: User-defined claim attributes.
            claimant: Dict with name/role/contact of the first notice party.
            initial_status: Initial claim status; only `pending` is accepted.

        Returns:
            The created ClaimResponse, or an atomic refusal.
        """
        policy = self.config.policies.get(policy_locator or "")
        if policy is None:
            return {"error": "POLICY_NOT_FOUND", "policy_locator": policy_locator}
        if not incident_timestamp or not notification_timestamp:
            return {"error": "TIMESTAMP_REQUIRED", "detail": "incident_timestamp and notification_timestamp are required."}
        try:
            incident = _as_date(incident_timestamp)
            notified = _as_date(notification_timestamp)
        except ValueError:
            return {"error": "INVALID_TIMESTAMP", "detail": "Timestamps must be ISO-8601."}
        if notified < incident:
            return {"error": "NOTIFICATION_BEFORE_INCIDENT", "claim_locator": None,
                    "incident_timestamp": incident_timestamp, "notification_timestamp": notification_timestamp}
        if loss_cause_code not in _code_set("loss_cause_codes"):
            return {"error": "UNKNOWN_LOSS_CAUSE_CODE", "loss_cause_code": loss_cause_code}
        if loss_state not in self.config.profile.licensed_jurisdictions:
            return {"error": "UNSUPPORTED_JURISDICTION", "loss_state": loss_state,
                    "licensed_jurisdictions": list(self.config.profile.licensed_jurisdictions)}
        lob = line_of_business_code or policy.line_of_business_code
        if lob not in _code_set("lines_of_business"):
            return {"error": "UNKNOWN_LINE_OF_BUSINESS", "line_of_business_code": line_of_business_code}
        if initial_status != "pending":
            return {"error": "INVALID_STATUS_TRANSITION", "initial_status": initial_status,
                    "detail": "A new claim may only be created pending."}
        for claim in self.config.claims.values():
            if (claim.policy_locator == policy.policy_locator
                    and _as_date(claim.incident_timestamp) == incident
                    and claim.current_status in ("pending", "open")):
                return {"error": "DUPLICATE_CLAIM", "policy_locator": policy.policy_locator,
                        "incident_date": incident.isoformat(),
                        "existing_claim_locator": claim.locator}

        attributes: Dict[str, List[str]] = {key: list(value) for key, value in (field_values or {}).items()}
        if claimant is not None:
            if not isinstance(claimant, dict):
                return {"error": "INVALID_CLAIMANT", "detail": "claimant must be an object with name/role/contact."}
            name = claimant.get("name")
            role = claimant.get("role")
            if not name or role not in ("insured", "claimant", "third_party", "provider", "mortgagee"):
                return {"error": "INVALID_CLAIMANT",
                        "detail": "claimant requires a name and a role of insured|claimant|third_party|provider|mortgagee."}
            attributes["claimant_name"] = [str(name)]
            attributes["claimant_role"] = [str(role)]
            if claimant.get("contact"):
                attributes["claimant_contact"] = [str(claimant["contact"])]

        rules = self._rules(loss_state)
        ack_days = int(self._window(rules, "ack_days", 15))
        ack_basis = rules.get("ack_basis") or "calendar"
        due_date = self._add_days(notification_timestamp, ack_days, ack_basis)
        siu_due = self._add_days(notification_timestamp,
                                 self.config.profile.policy_windows.siu_referral_days, "calendar")

        locator = self._new_claim_locator()
        display_id = f"{self._bump('claim_display_seq'):09d}"
        claim = Claim(
            locator=locator,
            display_id=display_id,
            policy_locator=policy.policy_locator,
            policyholder_locator=policy.policyholder_locator,
            product_name=policy.product_name,
            line_of_business_code=lob,
            loss_cause_code=loss_cause_code,
            incident_timestamp=incident_timestamp,
            notification_timestamp=notification_timestamp,
            loss_state=loss_state,
            loss_location=loss_location or "",
            current_status="pending",
            assigned_adjuster_id=None,
            field_values=attributes,
            sub_claim_locators=[],
            acknowledgment=Acknowledgment(due_date=due_date, basis_days=ack_days, basis=ack_basis),
            siu=SiuBlock(referral_due_date=siu_due),
            created_timestamp=self._now(),
            updated_timestamp=self._now(),
        )
        self.config.claims[locator] = claim
        return self._claim_dict(claim)

    # ------------------------------------------------------------------
    # 9. update_claim
    # ------------------------------------------------------------------
    @tool
    def update_claim(self, claim_locator: Optional[str] = None, assigned_adjuster_id: Optional[str] = None,
                     field_values: Optional[Dict[str, List[str]]] = None, status: Optional[str] = None,
                     incident_timestamp: Optional[str] = None, notification_timestamp: Optional[str] = None,
                     loss_cause_code: Optional[str] = None, loss_location: Optional[str] = None,
                     close_reason: Optional[str] = None) -> dict:
        """Assign an adjuster, open the claim and correct FNOL metadata.

        Args:
            claim_locator: Claim to update.
            assigned_adjuster_id: Adjuster to assign; null leaves unchanged.
            field_values: Replacement user-defined attributes; null leaves unchanged.
            status: Target status; only `open` is supported (closure runs through close_claim).
            incident_timestamp: Corrected incident timestamp.
            notification_timestamp: Corrected FNOL timestamp; recomputes the acknowledgment clock.
            loss_cause_code: Corrected cause of loss.
            loss_location: Corrected loss location.
            close_reason: Reserved for close_claim; supplying it here is refused.

        Returns:
            The refreshed ClaimResponse, or an atomic refusal.
        """
        claim = self.config.claims.get(claim_locator or "")
        if claim is None:
            return {"error": "CLAIM_NOT_FOUND", "claim_locator": claim_locator}

        # --- validate the complete request before the first write -----------
        adjuster = None
        if assigned_adjuster_id is not None:
            adjuster = self.config.adjusters.get(assigned_adjuster_id)
            if adjuster is None:
                return {"error": "ADJUSTER_NOT_FOUND", "adjuster_id": assigned_adjuster_id}
            if claim.loss_state not in adjuster.license_states:
                return {"error": "ADJUSTER_NOT_LICENSED_IN_JURISDICTION", "claim_locator": claim.locator,
                        "assigned_adjuster_id": assigned_adjuster_id, "loss_state": claim.loss_state}
            limit = self._authority_limit(adjuster.adjuster_id)
            accepted = self._accepted_amount(claim)
            if limit is not None and accepted > _amount(limit):
                return {"error": "ADJUSTER_AUTHORITY_EXCEEDED", "claim_locator": claim.locator,
                        "assigned_adjuster_id": adjuster.adjuster_id,
                        "authority_limit_usd": limit, "accepted_amount_usd": _money(accepted)}

        if close_reason is not None:
            return {"error": "INVALID_STATUS_TRANSITION", "claim_locator": claim.locator,
                    "detail": "close_reason is applied by close_claim, which enforces the closure gates."}
        if status is not None and status not in ("open",):
            return {"error": "INVALID_STATUS_TRANSITION", "claim_locator": claim.locator,
                    "requested_status": status,
                    "detail": "update_claim only advances pending -> open; use close_claim to close."}

        if status == "open":
            if claim.current_status == "closed":
                return {"error": "INVALID_STATUS_TRANSITION", "claim_locator": claim.locator,
                        "current_status": claim.current_status, "requested_status": status,
                        "detail": "A closed claim is reopened with reopen_claim."}
            if claim.current_status == "pending":
                if claim.acknowledgment.sent_at is None:
                    return {"error": "ACKNOWLEDGMENT_NOT_SENT", "claim_locator": claim.locator}
                has_activity = any(row.claim_locator == claim.locator for row in self.config.activities.values())
                if not has_activity:
                    return {"error": "NO_ACTIVITY_DOCUMENTED", "claim_locator": claim.locator}
                effective_adjuster = assigned_adjuster_id or claim.assigned_adjuster_id
                if not effective_adjuster:
                    return {"error": "ADJUSTER_REQUIRED", "claim_locator": claim.locator}

        if notification_timestamp is not None:
            try:
                notified = _as_date(notification_timestamp)
                incident = _as_date(incident_timestamp or claim.incident_timestamp)
            except ValueError:
                return {"error": "INVALID_TIMESTAMP", "detail": "Timestamps must be ISO-8601."}
            if notified < incident:
                return {"error": "NOTIFICATION_BEFORE_INCIDENT", "claim_locator": claim.locator}
        if loss_cause_code is not None and loss_cause_code not in _code_set("loss_cause_codes"):
            return {"error": "UNKNOWN_LOSS_CAUSE_CODE", "loss_cause_code": loss_cause_code}

        # --- apply -----------------------------------------------------------
        if assigned_adjuster_id is not None:
            claim.assigned_adjuster_id = assigned_adjuster_id
        if field_values is not None:
            claim.field_values = {key: list(value) for key, value in field_values.items()}
        if incident_timestamp is not None:
            claim.incident_timestamp = incident_timestamp
        if loss_cause_code is not None:
            claim.loss_cause_code = loss_cause_code
        if loss_location is not None:
            claim.loss_location = loss_location
        result: dict = {}
        if notification_timestamp is not None:
            claim.notification_timestamp = notification_timestamp
            rules = self._rules(claim.loss_state)
            ack_days = int(self._window(rules, "ack_days", 15))
            ack_basis = rules.get("ack_basis") or "calendar"
            claim.acknowledgment.due_date = self._add_days(notification_timestamp, ack_days, ack_basis)
            claim.acknowledgment.basis_days = ack_days
            claim.acknowledgment.basis = ack_basis
            if claim.acknowledgment.sent_at is not None:
                claim.acknowledgment.timely = _as_date(claim.acknowledgment.sent_at) <= _as_date(claim.acknowledgment.due_date)
            result["acknowledgment_timely"] = claim.acknowledgment.timely
        if status == "open":
            claim.current_status = "open"
        claim.updated_timestamp = self._now()
        result.update(self._claim_dict(claim))
        return result

    # ------------------------------------------------------------------
    # 10. send_claim_notice
    # ------------------------------------------------------------------
    @tool
    def send_claim_notice(self, claim_locator: Optional[str] = None, notice_type: Optional[str] = None,
                          recipient: Optional[str] = None, method: str = "mail", sent_at: Optional[str] = None,
                          body: Optional[str] = None, sub_claim_locator: Optional[str] = None,
                          citations: Optional[List[str]] = None, amount_usd: Optional[str] = None) -> dict:
        """Emit statutory correspondence and satisfy or roll the clock it answers.

        Args:
            claim_locator: Subject claim.
            notice_type: From notice_type_codes.
            recipient: Party addressed.
            method: mail | email | portal | phone_documented.
            sent_at: Send timestamp; defaults to the desk current_time.
            body: Rendered letter text.
            sub_claim_locator: Subject subclaim; nullable.
            citations: Required for denial_letter.
            amount_usd: Amount for settlement_offer / tender_of_payment.

        Returns:
            The notice with statutory basis, timeliness and the refreshed clock.
        """
        claim = self.config.claims.get(claim_locator or "")
        if claim is None:
            return {"error": "CLAIM_NOT_FOUND", "claim_locator": claim_locator}
        if notice_type not in _NOTICE_BASIS:
            return {"error": "UNKNOWN_NOTICE_TYPE", "notice_type": notice_type}
        if claim.current_status == "closed":
            return {"error": "CLAIM_CLOSED", "claim_locator": claim.locator}
        if not recipient:
            return {"error": "RECIPIENT_REQUIRED", "claim_locator": claim.locator}
        if not body:
            return {"error": "BODY_REQUIRED", "notice_type": notice_type}
        if method not in ("mail", "email", "portal", "phone_documented"):
            return {"error": "UNKNOWN_NOTICE_METHOD", "method": method}
        if notice_type == "denial_letter" and not citations:
            return {"error": "DENIAL_CITATION_REQUIRED", "notice_type": "denial_letter",
                    "detail": "A denial must reference and explain the statute, policy provision, condition or exclusion relied on (10 CCR § 2695.7(b); Vt. Reg. I-1979-02 § 6A)."}
        if notice_type == "fraud_referral_notice" and not claim.siu.referred:
            return {"error": "SIU_REFERRAL_REQUIRED_FOR_FRAUD_NOTICE", "claim_locator": claim.locator}
        if notice_type == "acknowledgment" and claim.acknowledgment.sent_at is not None:
            return {"error": "ACKNOWLEDGMENT_ALREADY_SENT", "claim_locator": claim.locator,
                    "notice_id": claim.acknowledgment.notice_id}
        if sub_claim_locator is not None and sub_claim_locator not in self.config.sub_claims:
            return {"error": "SUBCLAIM_NOT_FOUND", "sub_claim_locator": sub_claim_locator}
        parsed_amount = None
        if amount_usd is not None:
            try:
                parsed_amount = _money(_amount(amount_usd))
            except ValueError:
                return {"error": "INVALID_AMOUNT", "amount_usd": amount_usd}

        timestamp = sent_at or self._now()
        try:
            sent_date = _as_date(timestamp)
        except ValueError:
            return {"error": "INVALID_TIMESTAMP", "sent_at": sent_at}

        satisfied_clock = None
        timely = None
        days_late = None
        extra: dict = {}

        if notice_type == "acknowledgment":
            due = _as_date(claim.acknowledgment.due_date)
            timely = sent_date <= due
            days_late = max(0, (sent_date - due).days)
            satisfied_clock = "acknowledgment"
            extra["forms_provided"] = True
        elif notice_type == "status_update":
            satisfied_clock = "status_letter"
        elif notice_type == "request_for_information":
            satisfied_clock = "correspondence_response"
        elif notice_type == "denial_letter":
            satisfied_clock = "coverage_decision"
            if claim.proof_of_claim.decision_due_date:
                due = _as_date(claim.proof_of_claim.decision_due_date)
                timely = sent_date <= due
                days_late = max(0, (sent_date - due).days)
        elif notice_type == "tender_of_payment":
            satisfied_clock = "payment_tender"
            if claim.settlement.payment_due_date:
                due = _as_date(claim.settlement.payment_due_date)
                timely = sent_date <= due
                days_late = max(0, (sent_date - due).days)
        elif notice_type == "fraud_referral_notice":
            satisfied_clock = "siu_referral"
            if claim.siu.referral_due_date:
                due = _as_date(claim.siu.referral_due_date)
                timely = sent_date <= due
                days_late = max(0, (sent_date - due).days)
        elif notice_type == "subrogation_demand":
            satisfied_clock = "subrogation_sol"
        elif notice_type == "regulatory_response":
            satisfied_clock = "regulatory_inquiry_response"

        notice_id = f"NTC-{self._bump('notice_seq'):06d}"
        notice = ClaimNotice(
            notice_id=notice_id,
            claim_locator=claim.locator,
            sub_claim_locator=sub_claim_locator,
            notice_type=notice_type,
            recipient=recipient,
            method=method,
            sent_at=timestamp,
            body=body,
            statutory_basis=_NOTICE_BASIS[notice_type],
            citations=list(citations or []),
            satisfied_clock=satisfied_clock,
            timely=timely,
            days_late=days_late,
            amount_usd=parsed_amount,
        )
        self.config.notices[notice_id] = notice

        # -- advance the state the notice governs ---------------------------
        if notice_type == "acknowledgment":
            claim.acknowledgment.sent_at = timestamp
            claim.acknowledgment.notice_id = notice_id
            claim.acknowledgment.method = method
            claim.acknowledgment.timely = timely
            claim.acknowledgment.forms_provided = True
        elif notice_type == "status_update":
            cadence = self.config.profile.policy_windows.status_letter_days
            claim.status_letters.append(StatusLetter(
                notice_id=notice_id,
                sent_at=timestamp,
                next_due_date=self._add_days(timestamp, cadence, "calendar"),
                kind="status_update",
            ))
        elif notice_type == "tender_of_payment":
            claim.settlement.tendered_at = timestamp
            if parsed_amount is not None:
                claim.settlement.agreed_amount_usd = parsed_amount
        elif notice_type == "settlement_offer":
            if parsed_amount is not None:
                claim.settlement.agreed_amount_usd = parsed_amount
                claim.settlement.agreed_at = sent_date.isoformat()
            claim.settlement.release_required = True

        claim.updated_timestamp = self._now()
        result = self._notice_dict(notice)
        if notice_type == "acknowledgment":
            result["acknowledgment"] = claim.acknowledgment.model_dump()
        elif notice_type == "status_update":
            result["status_letters"] = [row.model_dump() for row in claim.status_letters]
        elif notice_type in ("tender_of_payment", "settlement_offer"):
            result["settlement"] = claim.settlement.model_dump()
        result.update(extra)
        return result

    # ------------------------------------------------------------------
    # 11. record_claim_document
    # ------------------------------------------------------------------
    @tool
    def record_claim_document(self, claim_locator: Optional[str] = None, document_type: Optional[str] = None,
                              direction: Optional[str] = None, party: Optional[str] = None,
                              document_date: Optional[str] = None, received_at: Optional[str] = None,
                              description: Optional[str] = None, file_reference: Optional[str] = None,
                              verified: bool = True) -> dict:
        """Record an inbound or outbound document, starting the clock it triggers.

        Args:
            claim_locator: Subject claim.
            document_type: From document_type_codes.
            direction: inbound | outbound.
            party: Source or recipient.
            document_date: Instrument date.
            received_at: Desk receipt timestamp; defaults to the document date.
            description: Free-text description.
            file_reference: Storage pointer/checksum.
            verified: Whether the instrument was reviewed and credited.

        Returns:
            The document with triggers_clock and the refreshed claim clocks.
        """
        claim = self.config.claims.get(claim_locator or "")
        if claim is None:
            return {"error": "CLAIM_NOT_FOUND", "claim_locator": claim_locator}
        type_rows = {row["code"]: row for row in _DOCUMENT_TYPE_CODES}
        if document_type not in type_rows:
            return {"error": "UNKNOWN_DOCUMENT_TYPE", "document_type": document_type}
        if direction not in ("inbound", "outbound"):
            return {"error": "INVALID_DIRECTION", "direction": direction}
        if not party:
            return {"error": "PARTY_REQUIRED", "detail": "party is required."}
        if not document_date:
            return {"error": "DOCUMENT_DATE_REQUIRED", "detail": "document_date is required."}
        try:
            doc_date = _as_date(document_date)
        except ValueError:
            return {"error": "INVALID_DOCUMENT_DATE", "document_date": document_date}
        receipt = received_at or f"{doc_date.isoformat()}T00:00:00Z"
        try:
            receipt_date = _as_date(receipt)
        except ValueError:
            return {"error": "INVALID_TIMESTAMP", "received_at": received_at}

        triggers = type_rows[document_type]["triggers_clock"]
        rules = self._rules(claim.loss_state)

        if document_type in ("proof_of_claim", "sworn_proof_of_loss"):
            if receipt_date < _as_date(claim.notification_timestamp):
                return {"error": "PROOF_OF_CLAIM_BEFORE_NOTIFICATION", "claim_locator": claim.locator,
                        "received_at": receipt, "notification_timestamp": claim.notification_timestamp}
            if claim.coverage_decision.outcome is not None:
                return {"error": "DUPLICATE_PROOF_OF_CLAIM", "claim_locator": claim.locator,
                        "detail": "A coverage decision is already recorded for this claim."}
        if document_type == "executed_release" and not claim.settlement.release_required:
            claim.settlement.release_required = True

        document_id = f"DOC-{self._bump('document_seq'):06d}"
        document = ClaimDocument(
            document_id=document_id,
            claim_locator=claim.locator,
            document_type=document_type,
            direction=direction,
            party=party,
            document_date=doc_date.isoformat(),
            received_at=receipt,
            description=description,
            file_reference=file_reference,
            triggers_clock=triggers,
            verified=verified,
        )
        self.config.documents[document_id] = document

        result = {
            "document_id": document.document_id,
            "claim_locator": document.claim_locator,
            "document_type": document.document_type,
            "direction": document.direction,
            "party": document.party,
            "document_date": document.document_date,
            "received_at": document.received_at,
            "description": document.description,
            "file_reference": document.file_reference,
            "verified": document.verified,
            "triggers_clock": document.triggers_clock,
        }

        if document_type in ("proof_of_claim", "sworn_proof_of_loss"):
            decision_days = int(self._window(rules, "decision_days", 30))
            decision_basis = rules.get("decision_basis") or "calendar"
            due = self._add_days(receipt_date.isoformat(), decision_days, decision_basis)
            claim.proof_of_claim.received_at = receipt
            claim.proof_of_claim.decision_due_date = due
            if document_type not in claim.proof_of_claim.items_received:
                claim.proof_of_claim.items_received.append(document_type)
            claim.coverage_decision.decision_due_date = due
            if claim.siu.referred:
                extension = rules.get("fraud_extension_days")
                if extension is not None:
                    claim.proof_of_claim.extended_due_date = self._add_days(
                        receipt_date.isoformat(), int(extension), "calendar")
            result["proof_of_claim"] = claim.proof_of_claim.model_dump()
            remaining = _days_between(self._today(), due)
            result["next_deadline"] = {
                "kind": "coverage_decision",
                "due_date": due,
                "days_remaining": remaining,
                "statutory_basis": rules.get("decision_authority", "NAIC Model #900"),
            }
        elif document_type == "executed_release":
            claim.settlement.release_received_at = receipt
            payment_days = int(self._window(rules, "payment_days", 30))
            payment_basis = rules.get("payment_basis") or "calendar"
            claim.settlement.payment_due_date = self._add_days(
                receipt_date.isoformat(), payment_days, payment_basis)
            result["settlement"] = claim.settlement.model_dump()
            result["next_deadline"] = {
                "kind": "payment_tender",
                "due_date": claim.settlement.payment_due_date,
                "days_remaining": _days_between(self._today(), claim.settlement.payment_due_date),
                "statutory_basis": rules.get("payment_authority", "NAIC Model #902-1"),
            }
        elif document_type == "settlement_agreement":
            payment_days = int(self._window(rules, "payment_days", 30))
            payment_basis = rules.get("payment_basis") or "calendar"
            claim.settlement.agreed_at = doc_date.isoformat()
            claim.settlement.payment_due_date = self._add_days(
                doc_date.isoformat(), payment_days, payment_basis)
            result["settlement"] = claim.settlement.model_dump()
            result["next_deadline"] = {
                "kind": "payment_tender",
                "due_date": claim.settlement.payment_due_date,
                "days_remaining": _days_between(self._today(), claim.settlement.payment_due_date),
                "statutory_basis": rules.get("payment_authority", "NAIC Model #902-1"),
            }

        claim.updated_timestamp = self._now()
        return result

    # ------------------------------------------------------------------
    # 12. record_coverage_determination
    # ------------------------------------------------------------------
    @tool
    def record_coverage_determination(self, claim_locator: Optional[str] = None, outcome: Optional[str] = None,
                                      decided_at: Optional[str] = None,
                                      denial_reasons: Optional[List[str]] = None,
                                      citations: Optional[List[str]] = None,
                                      amount_accepted_usd: Optional[str] = None,
                                      amount_denied_usd: Optional[str] = None,
                                      sub_claim_locators: Optional[List[str]] = None,
                                      use_fraud_extension: bool = False) -> dict:
        """Record acceptance, partial acceptance or denial of coverage and open the payment clock.

        Args:
            claim_locator: Subject claim.
            outcome: accepted | denied | partially_accepted.
            decided_at: Decision date; defaults to today.
            denial_reasons: From denial_reason_codes; required when denied/partially_accepted.
            citations: Policy provision/exclusion explained; required when denied/partially_accepted.
            amount_accepted_usd: Accepted amount; required for partial.
            amount_denied_usd: Denied amount; required for partial.
            sub_claim_locators: Subclaims the determination applies to.
            use_fraud_extension: Request the fraud extension where available and a SIU referral exists.

        Returns:
            The determination summary with its clocks, or an atomic refusal.
        """
        claim = self.config.claims.get(claim_locator or "")
        if claim is None:
            return {"error": "CLAIM_NOT_FOUND", "claim_locator": claim_locator}
        if outcome not in ("accepted", "denied", "partially_accepted"):
            return {"error": "UNKNOWN_COVERAGE_OUTCOME", "outcome": outcome}
        if claim.proof_of_claim.received_at is None:
            return {"error": "PROOF_OF_CLAIM_REQUIRED", "claim_locator": claim.locator}
        if claim.coverage_decision.outcome is not None:
            return {"error": "DECISION_ALREADY_RECORDED", "claim_locator": claim.locator,
                    "outcome": claim.coverage_decision.outcome}
        if claim.current_status == "closed":
            return {"error": "CLAIM_CLOSED", "claim_locator": claim.locator}

        rules = self._rules(claim.loss_state)
        reasons = list(denial_reasons or [])
        cites = list(citations or [])
        if outcome in ("denied", "partially_accepted"):
            if not reasons:
                return {"error": "DENIAL_REASONS_REQUIRED", "claim_locator": claim.locator}
            unknown = [code for code in reasons if code not in _code_set("denial_reason_codes")]
            if unknown:
                return {"error": "UNKNOWN_DENIAL_REASON", "denial_reasons": unknown}
            if not cites:
                return {"error": "DENIAL_CITATION_REQUIRED", "claim_locator": claim.locator,
                        "detail": "A denial must reference and explain the statute, policy provision, condition or exclusion relied on (10 CCR § 2695.7(b); Vt. Reg. I-1979-02 § 6A)."}
        if outcome == "partially_accepted" and (amount_accepted_usd is None or amount_denied_usd is None):
            return {"error": "PARTIAL_AMOUNTS_REQUIRED", "claim_locator": claim.locator,
                    "detail": "A partial acceptance must state the accepted and denied amounts separately."}
        try:
            accepted = _amount(amount_accepted_usd) if amount_accepted_usd is not None else None
            denied = _amount(amount_denied_usd) if amount_denied_usd is not None else None
        except ValueError:
            return {"error": "INVALID_AMOUNT", "detail": "Amounts must be numeric."}

        extension_days = rules.get("fraud_extension_days")
        extension_basis = None
        if use_fraud_extension:
            if extension_days is None:
                return {"error": "FRAUD_EXTENSION_NOT_AVAILABLE_IN_JURISDICTION",
                        "claim_locator": claim.locator, "loss_state": claim.loss_state}
            if not claim.siu.referred:
                return {"error": "SIU_REFERRAL_REQUIRED_FOR_EXTENSION", "claim_locator": claim.locator,
                        "detail": "The California decision window may be extended only where the insurer has complied with Cal. Ins. Code § 1872.4 (10 CCR § 2695.7(k)); no SIU referral is on file."}
            extension_basis = "10 CCR § 2695.7(k); Cal. Ins. Code § 1872.4"

        if sub_claim_locators:
            for locator in sub_claim_locators:
                if locator not in self.config.sub_claims:
                    return {"error": "SUBCLAIM_NOT_FOUND", "sub_claim_locator": locator}

        decision_date = decided_at or self._today()
        try:
            decided = _as_date(decision_date)
        except ValueError:
            return {"error": "INVALID_DECISION_DATE", "decided_at": decided_at}

        base_due = claim.coverage_decision.decision_due_date or claim.proof_of_claim.decision_due_date
        effective_due = base_due
        if use_fraud_extension:
            receipt = _as_date(claim.proof_of_claim.received_at).isoformat()
            effective_due = self._add_days(receipt, int(extension_days), "calendar")
            claim.proof_of_claim.extended_due_date = effective_due
        timely = None
        days_late = None
        if effective_due:
            timely = decided <= _as_date(effective_due)
            days_late = max(0, (decided - _as_date(effective_due)).days) if not timely else 0

        # --- apply ---------------------------------------------------------
        claim.coverage_decision.outcome = outcome
        claim.coverage_decision.decided_at = decided.isoformat()
        claim.coverage_decision.decision_due_date = base_due
        claim.coverage_decision.extended_due_date = claim.proof_of_claim.extended_due_date if use_fraud_extension else None
        claim.coverage_decision.extension_basis = extension_basis
        claim.coverage_decision.denial_reasons = reasons
        claim.coverage_decision.citations = cites
        claim.coverage_decision.timely = timely

        payment_info = None
        if outcome in ("accepted", "partially_accepted"):
            accepted_value = accepted if accepted is not None else self._reserve_exposure(claim)
            claim.coverage_decision.amount_accepted_usd = _money(accepted_value)
            claim.coverage_decision.amount_denied_usd = _money(denied) if denied is not None else None
            claim.settlement.agreed_amount_usd = _money(accepted_value)
            claim.settlement.agreed_at = decided.isoformat()
            payment_days = int(self._window(rules, "payment_days", 30))
            payment_basis = rules.get("payment_basis") or "calendar"
            if claim.settlement.release_required:
                claim.settlement.payment_due_date = None
                payment_info = {"due_date": None,
                                "basis": "deferred to receipt of a properly executed release"}
            else:
                due = self._add_days(decided.isoformat(), payment_days, payment_basis)
                claim.settlement.payment_due_date = due
                payment_info = {"due_date": due,
                                "basis": f"acceptance + {payment_days} {payment_basis} days ({rules.get('payment_authority', 'NAIC Model #902-1')})"}
        else:
            exposure = self._reserve_exposure(claim)
            claim.coverage_decision.amount_accepted_usd = "0.00"
            claim.coverage_decision.amount_denied_usd = _money(denied if denied is not None else exposure)
            for sub_locator in claim.sub_claim_locators:
                sub = self.config.sub_claims.get(sub_locator)
                if sub is not None and sub.current_status == "open":
                    sub.current_status = "closed"
                    sub.close_reason = "denied_upheld"
                    sub.updated_timestamp = self._now()

        claim.updated_timestamp = self._now()
        next_deadline = None
        if payment_info and payment_info.get("due_date"):
            next_deadline = {"kind": "payment_tender", "due_date": payment_info["due_date"]}
        return {
            "claim_locator": claim.locator,
            "outcome": outcome,
            "decided_at": decided.isoformat(),
            "decision_due_date": base_due,
            "extended_due_date": claim.coverage_decision.extended_due_date,
            "timely": timely,
            "days_late": days_late,
            "denials": [{"reason_code": code, "citations": cites} for code in reasons],
            "amounts": {
                "accepted_usd": claim.coverage_decision.amount_accepted_usd,
                "denied_usd": claim.coverage_decision.amount_denied_usd,
            },
            "payment": payment_info,
            "next": next_deadline,
        }

    def _reserve_exposure(self, claim: Claim) -> Decimal:
        total = Decimal("0")
        for locator in claim.sub_claim_locators:
            sub = self.config.sub_claims.get(locator)
            if sub is None:
                continue
            total += _amount(sub.loss_reserve.current_amount) + _amount(sub.expense_reserve.current_amount)
        return total

    # ------------------------------------------------------------------
    # 13. add_subclaim
    # ------------------------------------------------------------------
    @tool
    def add_subclaim(self, claim_locator: Optional[str] = None, exposure_locator: Optional[str] = None,
                     peril_locator: Optional[str] = None, loss_reserve_amount: str = "0",
                     expense_reserve_amount: str = "0",
                     field_values: Optional[Dict[str, List[str]]] = None) -> dict:
        """Open one covered exposure/peril unit of loss with its initial loss and expense reserves.

        Args:
            claim_locator: Parent claim.
            exposure_locator: Exposure from get_policy.
            peril_locator: Peril from that exposure's perils[].
            loss_reserve_amount: Initial loss reserve.
            expense_reserve_amount: Initial expense reserve.
            field_values: Subclaim user-defined attributes.

        Returns:
            The created SubClaimResponse, or an atomic refusal.
        """
        claim = self.config.claims.get(claim_locator or "")
        if claim is None:
            return {"error": "CLAIM_NOT_FOUND", "claim_locator": claim_locator}
        if claim.current_status == "closed":
            return {"error": "CLAIM_CLOSED", "claim_locator": claim.locator}
        try:
            loss_amount = _amount(loss_reserve_amount)
            expense_amount = _amount(expense_reserve_amount)
        except ValueError:
            return {"error": "INVALID_AMOUNT", "detail": "Reserve amounts must be numeric."}
        if loss_amount < 0 or expense_amount < 0:
            return {"error": "NEGATIVE_RESERVE", "sub_claim_locator": None}
        policy = self.config.policies.get(claim.policy_locator)
        if policy is None:
            return {"error": "POLICY_NOT_FOUND", "policy_locator": claim.policy_locator}
        exposure = None
        for candidate in policy.exposures:
            if candidate.exposure_locator == exposure_locator:
                exposure = candidate
                break
        if exposure is None:
            return {"error": "EXPOSURE_NOT_ON_POLICY", "claim_locator": claim.locator,
                    "exposure_locator": exposure_locator}
        peril = None
        for candidate in exposure.perils:
            if candidate.peril_locator == peril_locator:
                peril = candidate
                break
        if peril is None:
            return {"error": "PERIL_NOT_ON_EXPOSURE", "claim_locator": claim.locator,
                    "exposure_locator": exposure_locator, "peril_locator": peril_locator}
        if not peril.covered:
            return {"error": "PERIL_NOT_COVERED", "claim_locator": claim.locator,
                    "exposure_locator": exposure_locator, "peril_locator": peril_locator}
        for sub_locator in claim.sub_claim_locators:
            existing = self.config.sub_claims.get(sub_locator)
            if existing is not None and existing.peril_locator == peril_locator:
                return {"error": "DUPLICATE_SUBCLAIM_FOR_PERIL", "claim_locator": claim.locator,
                        "peril_locator": peril_locator, "existing_sub_claim_locator": existing.locator}

        incident = _as_date(claim.incident_timestamp)
        covered = (_as_date(policy.effective_date) <= incident <= _as_date(policy.expiration_date)
                   and policy.status in ("in_force", "lapsed")
                   and (policy.cancellation_date is None or _as_date(policy.cancellation_date) > incident)
                   and peril.covered)

        locator = self._new_sub_claim_locator()
        loss_reserve = Reserve(reserve_type="loss", current_amount="0.00", status="opened",
                               last_change_type="reserve.opened", created_timestamp=self._now(),
                               updated_timestamp=self._now())
        expense_reserve = Reserve(reserve_type="expense", current_amount="0.00", status="opened",
                                  last_change_type="reserve.opened", created_timestamp=self._now(),
                                  updated_timestamp=self._now())
        sub = SubClaim(
            locator=locator,
            claim_locator=claim.locator,
            exposure_locator=exposure.exposure_locator,
            peril_locator=peril.peril_locator,
            peril_name=peril.peril_name,
            covered_at_loss=covered,
            current_status="open",
            reserve_currency="USD",
            loss_reserve=loss_reserve,
            expense_reserve=expense_reserve,
            field_values={key: list(value) for key, value in (field_values or {}).items()},
            created_timestamp=self._now(),
            updated_timestamp=self._now(),
        )
        self.config.sub_claims[locator] = sub
        claim.sub_claim_locators.append(locator)

        for rtype, amount in (("loss", loss_amount), ("expense", expense_amount)):
            reserve = self._reserve_of(sub, rtype)
            reserve.current_amount = _money(amount)
            reserve.status = "opened"
            reserve.last_change_type = "reserve.opened"
            reserve.history.append({
                "timestamp": self._now(),
                "amount": _money(amount),
                "change_type": "reserve.opened",
                "reason": "initial reserve at subclaim opening",
            })
            self._write_ledger(sub, rtype, "reserve.opened", amount, Decimal("0"), amount)
        self._refresh_paid(sub)
        claim.updated_timestamp = self._now()
        return self._subclaim_dict(sub)

    # ------------------------------------------------------------------
    # 14. update_subclaim
    # ------------------------------------------------------------------
    @tool
    def update_subclaim(self, sub_claim_locator: Optional[str] = None,
                        field_values: Optional[Dict[str, List[str]]] = None,
                        status: Optional[str] = None, close_reason: Optional[str] = None) -> dict:
        """Edit subclaim attributes and close or reopen the unit under the reserve and payable gates.

        Args:
            sub_claim_locator: Subclaim to update.
            field_values: Replacement attributes; null leaves unchanged.
            status: Target status: open or closed; null leaves unchanged.
            close_reason: From closure_reason_codes when closing.

        Returns:
            The refreshed SubClaimResponse, or an atomic refusal.
        """
        sub = self.config.sub_claims.get(sub_claim_locator or "")
        if sub is None:
            return {"error": "SUBCLAIM_NOT_FOUND", "sub_claim_locator": sub_claim_locator}
        claim = self.config.claims.get(sub.claim_locator)
        if claim is None:
            return {"error": "CLAIM_NOT_FOUND", "claim_locator": sub.claim_locator}
        if status is not None and status not in ("open", "closed"):
            return {"error": "INVALID_STATUS_TRANSITION", "requested_status": status}
        if close_reason is not None and close_reason not in _code_set("closure_reason_codes"):
            return {"error": "UNKNOWN_CLOSURE_REASON", "closure_reason": close_reason}

        if status == "closed":
            if claim.current_status == "closed" and claim.reopened_at is None:
                return {"error": "CLAIM_CLOSED_WITHOUT_REOPEN", "claim_locator": claim.locator}
            for rtype in ("loss", "expense"):
                reserve = self._reserve_of(sub, rtype)
                paid = self._paid(sub.locator, rtype)
                outstanding = _amount(reserve.current_amount) - paid
                if outstanding < 0:
                    return {"error": "OUTSTANDING_PAYABLE", "sub_claim_locator": sub.locator,
                            "reserve_type": rtype,
                            "detail": "An unreversed payable is outstanding against one of the reserves."}
                if outstanding > 0:
                    return {"error": "RESERVE_BALANCE_NOT_ZERO", "sub_claim_locator": sub.locator,
                            "reserve_type": rtype, "outstanding_reserve": _money(outstanding)}
        if status == "open" and claim.current_status == "closed" and claim.reopened_at is None:
            return {"error": "CLAIM_CLOSED_WITHOUT_REOPEN", "claim_locator": claim.locator}

        if field_values is not None:
            sub.field_values = {key: list(value) for key, value in field_values.items()}
        if status is not None:
            if status == "closed":
                sub.current_status = "closed"
                sub.close_reason = close_reason
                for rtype in ("loss", "expense"):
                    reserve = self._reserve_of(sub, rtype)
                    if reserve.status != "closed":
                        old = _amount(reserve.current_amount)
                        consumed = self._paid(sub.locator, rtype)
                        reserve.current_amount = _money(consumed)
                        reserve.status = "closed"
                        reserve.last_change_type = "reserve.closed"
                        reserve.history.append({
                            "timestamp": self._now(),
                            "amount": _money(consumed),
                            "change_type": "reserve.closed",
                            "reason": close_reason or "subclaim closed",
                        })
                        self._write_ledger(sub, rtype, "reserve.closed", consumed - old, old, consumed)
            else:
                reopened = sub.current_status == "closed"
                sub.current_status = "open"
                sub.close_reason = None
                if reopened:
                    reserve = sub.loss_reserve
                    old = _amount(reserve.current_amount)
                    reserve.status = "reopened"
                    reserve.last_change_type = "reserve.reopened"
                    reserve.history.append({
                        "timestamp": self._now(),
                        "amount": _money(old),
                        "change_type": "reserve.reopened",
                        "reason": "subclaim reopened",
                    })
                    self._write_ledger(sub, "loss", "reserve.reopened", Decimal("0"), old, old)
                    if claim.current_status == "open":
                        cadence = self.config.profile.policy_windows.status_letter_days
                        claim.status_letters.append(StatusLetter(
                            notice_id=None,
                            sent_at=None,
                            next_due_date=self._add_days(self._today(), cadence, "calendar"),
                            kind="status_update",
                        ))
        self._refresh_paid(sub)
        return self._subclaim_dict(sub)

    # ------------------------------------------------------------------
    # 15. set_reserve
    # ------------------------------------------------------------------
    @tool
    def set_reserve(self, sub_claim_locator: Optional[str] = None, reserve_type: Optional[str] = None,
                    amount: Optional[str] = None, effective_date: Optional[str] = None,
                    reason: Optional[str] = None, change_reason_code: Optional[str] = None) -> dict:
        """Open, adjust or reopen a loss or expense reserve and write the ledger entry.

        Args:
            sub_claim_locator: Ledger owner.
            reserve_type: loss | expense.
            amount: New reserve amount, >= 0.
            effective_date: Effective date; defaults to today.
            reason: Required when reopening a closed reserve.
            change_reason_code: From activity_type_codes.

        Returns:
            The reserve with its ledger entry, or an atomic refusal.
        """
        sub = self.config.sub_claims.get(sub_claim_locator or "")
        if sub is None:
            return {"error": "SUBCLAIM_NOT_FOUND", "sub_claim_locator": sub_claim_locator}
        if reserve_type not in ("loss", "expense"):
            return {"error": "INVALID_RESERVE_TYPE", "reserve_type": reserve_type}
        try:
            new_amount = _amount(amount)
        except ValueError:
            return {"error": "INVALID_AMOUNT", "amount": amount}
        if new_amount < 0:
            return {"error": "NEGATIVE_RESERVE", "sub_claim_locator": sub.locator,
                    "reserve_type": reserve_type, "requested_amount": _money(new_amount)}
        claim = self.config.claims.get(sub.claim_locator)
        if claim is None:
            return {"error": "CLAIM_NOT_FOUND", "claim_locator": sub.claim_locator}
        if claim.current_status == "closed":
            return {"error": "CLAIM_CLOSED", "claim_locator": claim.locator}
        if claim.coverage_decision.outcome == "denied":
            return {"error": "CLAIM_DENIED", "claim_locator": claim.locator}
        if change_reason_code is not None and change_reason_code not in _code_set("activity_type_codes"):
            return {"error": "UNKNOWN_ACTIVITY_TYPE", "change_reason_code": change_reason_code}

        reserve = self._reserve_of(sub, reserve_type)
        paid = self._paid(sub.locator, reserve_type)
        if new_amount < paid:
            return {"error": "RESERVE_BELOW_PAYABLES", "sub_claim_locator": sub.locator,
                    "reserve_type": reserve_type, "requested_amount": _money(new_amount),
                    "outstanding_payables": _money(paid)}
        if reserve.status == "closed" and not reason:
            return {"error": "RESERVE_ALREADY_CLOSED", "sub_claim_locator": sub.locator,
                    "reserve_type": reserve_type,
                    "detail": "Reopening a closed reserve requires a reason."}

        old_amount = _amount(reserve.current_amount)
        if reserve.status == "closed":
            change_type = "reserve.reopened"
            new_status = "reopened"
        elif not reserve.history and old_amount == 0:
            change_type = "reserve.opened"
            new_status = "opened"
        else:
            change_type = "reserve.updated"
            new_status = "updated"

        reserve.current_amount = _money(new_amount)
        reserve.status = new_status
        reserve.last_change_type = change_type
        reserve.updated_timestamp = self._now()
        reserve.history.append({
            "timestamp": self._now(),
            "amount": _money(new_amount),
            "change_type": change_type,
            "reason": reason or change_reason_code or "",
        })
        entry = self._write_ledger(sub, reserve_type, change_type,
                                   new_amount - old_amount, old_amount, new_amount)
        self._refresh_paid(sub)
        return {
            "sub_claim_locator": sub.locator,
            "reserve_type": reserve_type,
            "status": reserve.status,
            "current_amount": reserve.current_amount,
            "last_change_type": reserve.last_change_type,
            "ledger_entry": self._ledger_dict(entry),
        }

    # ------------------------------------------------------------------
    # 16. close_reserve
    # ------------------------------------------------------------------
    @tool
    def close_reserve(self, sub_claim_locator: Optional[str] = None, reserve_type: Optional[str] = None,
                      closed_at: Optional[str] = None, reason: Optional[str] = None) -> dict:
        """Close an open reserve with a balancing ledger entry once nothing is outstanding against it.

        Args:
            sub_claim_locator: Ledger owner.
            reserve_type: loss | expense.
            closed_at: Closure date; defaults to today.
            reason: Required when the reserve is not zero.

        Returns:
            The reserve with its closing ledger entry, or an atomic refusal.
        """
        sub = self.config.sub_claims.get(sub_claim_locator or "")
        if sub is None:
            return {"error": "SUBCLAIM_NOT_FOUND", "sub_claim_locator": sub_claim_locator}
        if reserve_type not in ("loss", "expense"):
            return {"error": "INVALID_RESERVE_TYPE", "reserve_type": reserve_type}
        reserve = self._reserve_of(sub, reserve_type)
        if reserve.status == "closed":
            return {"error": "RESERVE_ALREADY_CLOSED", "sub_claim_locator": sub.locator,
                    "reserve_type": reserve_type}
        paid = self._paid(sub.locator, reserve_type)
        current = _amount(reserve.current_amount)
        if paid > 0:
            return {"error": "OUTSTANDING_PAYABLE", "sub_claim_locator": sub.locator,
                    "reserve_type": reserve_type, "outstanding_payables": _money(paid)}
        if current > 0 and not reason:
            return {"error": "CLOSE_REASON_REQUIRED", "sub_claim_locator": sub.locator,
                    "reserve_type": reserve_type, "current_amount": _money(current)}

        old_amount = current
        reserve.current_amount = "0.00"
        reserve.status = "closed"
        reserve.last_change_type = "reserve.closed"
        reserve.updated_timestamp = self._now()
        reserve.history.append({
            "timestamp": self._now(),
            "amount": "0.00",
            "change_type": "reserve.closed",
            "reason": reason or "reserve closed",
        })
        entry = self._write_ledger(sub, reserve_type, "reserve.closed", -old_amount, old_amount, Decimal("0"))
        self._refresh_paid(sub)
        result = {
            "sub_claim_locator": sub.locator,
            "reserve_type": reserve_type,
            "status": reserve.status,
            "current_amount": reserve.current_amount,
            "last_change_type": reserve.last_change_type,
            "closed_at": closed_at or self._today(),
            "redundant_amount_usd": _money(old_amount),
            "ledger_entry": self._ledger_dict(entry),
        }
        return result

    # ------------------------------------------------------------------
    # 17. create_payable
    # ------------------------------------------------------------------
    @tool
    def create_payable(self, sub_claim_locator: Optional[str] = None, reserve_type: Optional[str] = None,
                       amount: Optional[str] = None, recipient: Optional[str] = None,
                       payment_method: Optional[str] = None, comment: Optional[str] = None,
                       issue_date: Optional[str] = None) -> dict:
        """Draw a payment against a reserve after an accepted coverage determination.

        Args:
            sub_claim_locator: Ledger owner.
            reserve_type: loss | expense.
            amount: Payment amount > 0.
            recipient: Payee.
            payment_method: From payment_method_codes.
            comment: Free-text note.
            issue_date: Issue date; defaults to today.

        Returns:
            The payable plus its ledger entry, or an atomic refusal.
        """
        sub = self.config.sub_claims.get(sub_claim_locator or "")
        if sub is None:
            return {"error": "SUBCLAIM_NOT_FOUND", "sub_claim_locator": sub_claim_locator}
        if reserve_type not in ("loss", "expense"):
            return {"error": "INVALID_RESERVE_TYPE", "reserve_type": reserve_type}
        claim = self.config.claims.get(sub.claim_locator)
        if claim is None:
            return {"error": "CLAIM_NOT_FOUND", "claim_locator": sub.claim_locator}
        if claim.current_status == "closed":
            return {"error": "CLAIM_CLOSED", "claim_locator": claim.locator}
        if claim.coverage_decision.outcome not in ("accepted", "partially_accepted"):
            return {"error": "COVERAGE_NOT_ACCEPTED", "claim_locator": claim.locator,
                    "coverage_decision": claim.coverage_decision.outcome}
        if not recipient:
            return {"error": "RECIPIENT_REQUIRED", "detail": "recipient is required."}
        if payment_method not in _code_set("payment_method_codes"):
            return {"error": "UNKNOWN_PAYMENT_METHOD", "payment_method": payment_method}
        try:
            payment = _amount(amount)
        except ValueError:
            return {"error": "INVALID_AMOUNT", "amount": amount}
        if payment <= 0:
            return {"error": "INVALID_PAYABLE_AMOUNT", "amount": amount,
                    "detail": "A payable amount must be greater than zero."}

        reserve = self._reserve_of(sub, reserve_type)
        paid = self._paid(sub.locator, reserve_type)
        available = _amount(reserve.current_amount) - paid
        if payment > available:
            return {"error": "PAYABLE_EXCEEDS_RESERVE_BALANCE", "sub_claim_locator": sub.locator,
                    "reserve_type": reserve_type, "requested_amount": _money(payment),
                    "available_reserve_balance": _money(max(available, Decimal("0")))}
        if claim.settlement.release_required and claim.settlement.release_received_at is None:
            return {"error": "RELEASE_NOT_RECEIVED", "claim_locator": claim.locator,
                    "detail": "A properly executed release is required before payment."}

        locator = self._new_payable_locator()
        payable = Payable(
            locator=locator,
            sub_claim_locator=sub.locator,
            claim_locator=claim.locator,
            reserve_type=reserve_type,
            amount=_money(payment),
            reserve_currency=sub.reserve_currency,
            recipient=recipient,
            payment_method=payment_method,
            comment=comment,
            issue_date=issue_date or self._today(),
            status="created",
            created_timestamp=self._now(),
        )
        self.config.payables[locator] = payable
        entry = self._write_ledger(sub, reserve_type, "payable.created", -payment,
                                   _amount(reserve.current_amount), _amount(reserve.current_amount),
                                   payable_locator=locator)
        self._refresh_paid(sub)
        claim.updated_timestamp = self._now()
        result = self._payable_dict(payable)
        result["ledger_entry"] = self._ledger_dict(entry)
        return result

    # ------------------------------------------------------------------
    # 18. reverse_payable
    # ------------------------------------------------------------------
    @tool
    def reverse_payable(self, payable_locator: Optional[str] = None, reason_code: Optional[str] = None,
                        comment: Optional[str] = None, reversed_at: Optional[str] = None) -> dict:
        """Correct an erroneous payment by creating a linked reversal payable.

        Args:
            payable_locator: Payable to reverse.
            reason_code: From payment_reversal_reasons.
            comment: Free-text note.
            reversed_at: Reversal date; defaults to today.

        Returns:
            The reversal payable with both locators, or an atomic refusal.
        """
        payable = self.config.payables.get(payable_locator or "")
        if payable is None:
            return {"error": "PAYABLE_NOT_FOUND", "payable_locator": payable_locator}
        if payable.reversed_locator is None and payable.reversal_locator is not None:
            return {"error": "PAYABLE_IS_A_REVERSAL", "payable_locator": payable.locator,
                    "reversal_of": payable.reversal_locator}
        if payable.reversed_locator is not None:
            return {"error": "PAYABLE_ALREADY_REVERSED", "payable_locator": payable.locator,
                    "existing_reversal_locator": payable.reversed_locator}
        if reason_code not in _code_set("payment_reversal_reasons"):
            return {"error": "UNKNOWN_REVERSAL_REASON", "reason_code": reason_code}
        sub = self.config.sub_claims.get(payable.sub_claim_locator)
        if sub is None:
            return {"error": "SUBCLAIM_NOT_FOUND", "sub_claim_locator": payable.sub_claim_locator}
        claim = self.config.claims.get(payable.claim_locator)
        if claim is None:
            return {"error": "CLAIM_NOT_FOUND", "claim_locator": payable.claim_locator}

        original_amount = _amount(payable.amount)
        locator = self._new_payable_locator()
        reversal = Payable(
            locator=locator,
            sub_claim_locator=payable.sub_claim_locator,
            claim_locator=payable.claim_locator,
            reserve_type=payable.reserve_type,
            amount=_money(-original_amount),
            reserve_currency=payable.reserve_currency,
            recipient=payable.recipient,
            payment_method=payable.payment_method,
            comment=comment or f"reversal: {reason_code}",
            issue_date=reversed_at or self._today(),
            status="created",
            reversal_locator=payable.locator,
            reversed_locator=None,
            created_timestamp=self._now(),
        )
        self.config.payables[locator] = reversal
        payable.status = "reversed"
        payable.reversed_locator = locator
        entry = self._write_ledger(sub, payable.reserve_type, "payable.reversed", original_amount,
                                   _amount(self._reserve_of(sub, payable.reserve_type).current_amount),
                                   _amount(self._reserve_of(sub, payable.reserve_type).current_amount),
                                   payable_locator=locator)
        self._refresh_paid(sub)
        claim.updated_timestamp = self._now()
        result = self._payable_dict(reversal)
        result["reason_code"] = reason_code
        result["ledger_entry"] = self._ledger_dict(entry)
        return result

    # ------------------------------------------------------------------
    # 19. get_subclaim_summary
    # ------------------------------------------------------------------
    @tool
    def get_subclaim_summary(self, sub_claim_locator: Optional[str] = None) -> dict:
        """Reconcile a subclaim's reserves against its payables (reserve − paid = outstanding).

        Args:
            sub_claim_locator: Subclaim to reconcile.

        Returns:
            The subclaim summary amounts plus outstanding reserve and net incurred, or SUBCLAIM_NOT_FOUND.
        """
        sub = self.config.sub_claims.get(sub_claim_locator or "")
        if sub is None:
            return {"error": "SUBCLAIM_NOT_FOUND", "sub_claim_locator": sub_claim_locator}
        loss_paid = self._paid(sub.locator, "loss")
        expense_paid = self._paid(sub.locator, "expense")
        loss_reserve = _amount(sub.loss_reserve.current_amount)
        expense_reserve = _amount(sub.expense_reserve.current_amount)
        outstanding_loss = loss_reserve - loss_paid
        outstanding_expense = expense_reserve - expense_paid
        recovered = self._recovered_for_sub(sub.locator)
        incurred = loss_paid + expense_paid + outstanding_loss + outstanding_expense
        return {
            "sub_claim_locator": sub.locator,
            "expense_reserve_amount": _money(expense_reserve),
            "expense_payable_amount": _money(expense_paid),
            "loss_reserve_amount": _money(loss_reserve),
            "loss_payable_amount": _money(loss_paid),
            "reserve_currency": sub.reserve_currency,
            "outstanding_loss_reserve": _money(outstanding_loss),
            "outstanding_expense_reserve": _money(outstanding_expense),
            "net_incurred_usd": _money(incurred - recovered),
            "current_status": sub.current_status,
        }

    # ------------------------------------------------------------------
    # 20. record_activity
    # ------------------------------------------------------------------
    @tool
    def record_activity(self, claim_locator: Optional[str] = None, activity_type: Optional[str] = None,
                        note_date: Optional[str] = None, description: Optional[str] = None,
                        sub_claim_locator: Optional[str] = None, author_id: Optional[str] = None,
                        result: Optional[str] = None, citations: Optional[List[str]] = None) -> dict:
        """Document an adjuster contact or investigation step.

        Args:
            claim_locator: Subject claim.
            activity_type: From activity_type_codes.
            note_date: Date of the activity.
            description: Narrative; required.
            sub_claim_locator: Subject subclaim; nullable.
            author_id: Adjuster id; nullable.
            result: Outcome of the activity; nullable.
            citations: Authority for the action.

        Returns:
            The created activity entry, or an atomic refusal.
        """
        claim = self.config.claims.get(claim_locator or "")
        if claim is None:
            return {"error": "CLAIM_NOT_FOUND", "claim_locator": claim_locator}
        if activity_type not in _code_set("activity_type_codes"):
            return {"error": "UNKNOWN_ACTIVITY_TYPE", "activity_type": activity_type}
        if not description:
            return {"error": "DESCRIPTION_REQUIRED", "claim_locator": claim.locator,
                    "activity_type": activity_type}
        if sub_claim_locator is not None and sub_claim_locator not in self.config.sub_claims:
            return {"error": "SUBCLAIM_NOT_FOUND", "sub_claim_locator": sub_claim_locator}
        activity_id = f"ACT-{self._bump('activity_seq'):06d}"
        activity = ClaimActivity(
            activity_id=activity_id,
            claim_locator=claim.locator,
            sub_claim_locator=sub_claim_locator,
            activity_type=activity_type,
            note_date=note_date or self._today(),
            description=description,
            author_id=author_id,
            result=result,
            citations=list(citations or []),
        )
        self.config.activities[activity_id] = activity
        claim.updated_timestamp = self._now()
        return activity.model_dump()

    # ------------------------------------------------------------------
    # 21. refer_to_siu
    # ------------------------------------------------------------------
    @tool
    def refer_to_siu(self, claim_locator: Optional[str] = None, indicators: Optional[List[str]] = None,
                     referred_at: Optional[str] = None, narrative: Optional[str] = None,
                     referred_to: str = "state_fraud_bureau", also_notify_nicb: bool = True) -> dict:
        """Record a fraud referral, making the claim eligible for the fraud extension.

        Args:
            claim_locator: Subject claim.
            indicators: From siu_indicator_codes; at least one.
            referred_at: Referral date; defaults to today.
            narrative: Referral narrative; required.
            referred_to: Referral recipient.
            also_notify_nicb: Notify NICB as well.

        Returns:
            The referral with fraud extension availability, or an atomic refusal.
        """
        claim = self.config.claims.get(claim_locator or "")
        if claim is None:
            return {"error": "CLAIM_NOT_FOUND", "claim_locator": claim_locator}
        if not indicators:
            return {"error": "INDICATOR_REQUIRED", "claim_locator": claim.locator,
                    "detail": "Supply at least one siu_indicator_code."}
        unknown = [code for code in indicators if code not in _code_set("siu_indicator_codes")]
        if unknown:
            return {"error": "UNKNOWN_SIU_INDICATOR", "indicators": unknown}
        if not narrative:
            return {"error": "NARRATIVE_REQUIRED", "claim_locator": claim.locator}
        if claim.siu.referred:
            return {"error": "SIU_ALREADY_REFERRED", "claim_locator": claim.locator,
                    "referral_reference": claim.siu.referral_reference}

        date = referred_at or self._today()
        try:
            referred_date = _as_date(date)
        except ValueError:
            return {"error": "INVALID_REFERRAL_DATE", "referred_at": referred_at}

        rules = self._rules(claim.loss_state)
        sequence = self._bump("siu_seq")
        reference = f"SIU-{referred_date.year}-{sequence:05d}"
        claim.siu.referred = True
        claim.siu.referred_at = referred_date.isoformat()
        claim.siu.indicators = list(indicators)
        claim.siu.referral_reference = reference
        claim.field_values.setdefault("siu_narrative", []).append(narrative)
        claim.field_values.setdefault("siu_referred_to", []).append(referred_to)
        if also_notify_nicb:
            claim.field_values.setdefault("siu_nicb_notified", []).append("true")

        timely = None
        days_late = None
        if claim.siu.referral_due_date:
            timely = referred_date <= _as_date(claim.siu.referral_due_date)
            days_late = max(0, (referred_date - _as_date(claim.siu.referral_due_date)).days) if not timely else 0

        extension_days = rules.get("fraud_extension_days")
        extended = None
        if extension_days is not None and claim.proof_of_claim.received_at is not None:
            receipt = _as_date(claim.proof_of_claim.received_at).isoformat()
            extended = self._add_days(receipt, int(extension_days), "calendar")
            claim.proof_of_claim.extended_due_date = extended
            claim.coverage_decision.extended_due_date = extended
        claim.updated_timestamp = self._now()
        return {
            "claim_locator": claim.locator,
            "referred": True,
            "referred_at": claim.siu.referred_at,
            "indicators": list(claim.siu.indicators),
            "referral_reference": reference,
            "referral_due_date": claim.siu.referral_due_date,
            "timely": timely,
            "days_late": days_late,
            "fraud_extension_available": extension_days is not None,
            "extended_decision_due_date": extended,
        }

    # ------------------------------------------------------------------
    # 22. create_recovery
    # ------------------------------------------------------------------
    @tool
    def create_recovery(self, claim_locator: Optional[str] = None, sub_claim_locator: Optional[str] = None,
                        recovery_type: Optional[str] = None, responsible_party: Optional[str] = None,
                        amount_sought_usd: Optional[str] = None, demand_sent_at: Optional[str] = None,
                        sol_date: Optional[str] = None) -> dict:
        """Open a subrogation, salvage or third-party recovery position with its limitation clock.

        Args:
            claim_locator: Subject claim.
            sub_claim_locator: Subject subclaim; nullable.
            recovery_type: subrogation | salvage | third_party_liability | deductible_recovery.
            responsible_party: Tortfeasor / responsible party.
            amount_sought_usd: Demand amount.
            demand_sent_at: Demand date; nullable.
            sol_date: Limitation date; defaults to incident + jurisdiction sol_years.

        Returns:
            The recovery with its limitation clock, or an atomic refusal.
        """
        claim = self.config.claims.get(claim_locator or "")
        if claim is None:
            return {"error": "CLAIM_NOT_FOUND", "claim_locator": claim_locator}
        if claim.coverage_decision.outcome == "denied":
            return {"error": "CLAIM_DENIED", "claim_locator": claim.locator}
        if claim.coverage_decision.outcome not in ("accepted", "partially_accepted"):
            return {"error": "COVERAGE_NOT_ACCEPTED", "claim_locator": claim.locator,
                    "detail": "A recovery position cannot be opened before an accepted or partially accepted coverage determination."}
        if recovery_type not in _code_set("recovery_type_codes"):
            return {"error": "UNKNOWN_RECOVERY_TYPE", "recovery_type": recovery_type}
        if not responsible_party:
            return {"error": "RESPONSIBLE_PARTY_REQUIRED", "detail": "responsible_party is required."}
        try:
            sought = _amount(amount_sought_usd)
        except ValueError:
            return {"error": "INVALID_AMOUNT", "amount_sought_usd": amount_sought_usd}
        if sought < 0:
            return {"error": "INVALID_AMOUNT", "amount_sought_usd": amount_sought_usd}
        if sub_claim_locator is not None:
            sub = self.config.sub_claims.get(sub_claim_locator)
            if sub is None or sub.claim_locator != claim.locator:
                return {"error": "SUBCLAIM_NOT_FOUND", "sub_claim_locator": sub_claim_locator}
        for recovery_id in claim.recovery.recovery_ids:
            existing = self.config.recoveries.get(recovery_id)
            if existing is not None and existing.responsible_party == responsible_party and existing.status != "waived":
                return {"error": "RECOVERY_DUPLICATE_RESPONSIBLE_PARTY",
                        "claim_locator": claim.locator, "responsible_party": responsible_party,
                        "existing_recovery_id": existing.recovery_id}
        rules = self._rules(claim.loss_state)
        if sol_date is not None:
            try:
                _as_date(sol_date)
            except ValueError:
                return {"error": "INVALID_SOL_DATE", "sol_date": sol_date}
            limitation = sol_date
        else:
            years = int(self._window(rules, "sol_years", 2))
            limitation = _add_years(_as_date(claim.incident_timestamp), years).isoformat()

        recovery_id = f"REC-{self._bump('recovery_seq'):06d}"
        status = "identified"
        if demand_sent_at is not None:
            try:
                _as_date(demand_sent_at)
            except ValueError:
                return {"error": "INVALID_DEMAND_DATE", "demand_sent_at": demand_sent_at}
            status = "demand_sent"
        recovery = Recovery(
            recovery_id=recovery_id,
            claim_locator=claim.locator,
            sub_claim_locator=sub_claim_locator,
            recovery_type=recovery_type,
            responsible_party=responsible_party,
            amount_sought_usd=_money(sought),
            amount_recovered_usd="0.00",
            demand_sent_at=demand_sent_at,
            sol_date=limitation,
            status=status,
        )
        self.config.recoveries[recovery_id] = recovery
        claim.recovery.recovery_ids.append(recovery_id)
        self._refresh_recovery_totals(claim)
        claim.updated_timestamp = self._now()
        result = self._recovery_dict(recovery)
        result["days_remaining"] = _days_between(self._today(), limitation)
        return result

    # ------------------------------------------------------------------
    # 23. record_recovery_receipt
    # ------------------------------------------------------------------
    @tool
    def record_recovery_receipt(self, recovery_id: Optional[str] = None,
                                amount_recovered_usd: Optional[str] = None,
                                received_at: Optional[str] = None, method: str = "ach",
                                comment: Optional[str] = None) -> dict:
        """Book a recovery receipt, updating the claim's recovered total and net incurred.

        Args:
            recovery_id: Recovery to book against.
            amount_recovered_usd: Receipt amount > 0.
            received_at: Receipt date.
            method: Receipt rail.
            comment: Free-text note.

        Returns:
            The recovery with the recomputed claim totals, or an atomic refusal.
        """
        recovery = self.config.recoveries.get(recovery_id or "")
        if recovery is None:
            return {"error": "RECOVERY_NOT_FOUND", "recovery_id": recovery_id}
        if recovery.status == "recovered":
            return {"error": "RECOVERY_ALREADY_CLOSED", "recovery_id": recovery.recovery_id}
        if recovery.demand_sent_at is None:
            return {"error": "DEMAND_NOT_SENT", "recovery_id": recovery.recovery_id}
        try:
            receipt = _amount(amount_recovered_usd)
        except ValueError:
            return {"error": "INVALID_AMOUNT", "amount_recovered_usd": amount_recovered_usd}
        if receipt <= 0:
            return {"error": "INVALID_AMOUNT", "amount_recovered_usd": amount_recovered_usd,
                    "detail": "A recovery receipt must be greater than zero."}
        if not received_at:
            return {"error": "RECEIVED_AT_REQUIRED", "recovery_id": recovery.recovery_id}
        try:
            _as_date(received_at)
        except ValueError:
            return {"error": "INVALID_TIMESTAMP", "received_at": received_at}

        claim = self.config.claims.get(recovery.claim_locator)
        if claim is None:
            return {"error": "CLAIM_NOT_FOUND", "claim_locator": recovery.claim_locator}
        accepted = self._accepted_amount(claim)
        if accepted == 0 and recovery.sub_claim_locator:
            sub = self.config.sub_claims.get(recovery.sub_claim_locator)
            if sub is not None:
                accepted = _amount(sub.loss_reserve.current_amount)
        cumulative = _amount(recovery.amount_recovered_usd) + receipt
        if cumulative > accepted:
            return {"error": "RECOVERY_EXCEEDS_ACCEPTED_LOSS", "recovery_id": recovery.recovery_id,
                    "accepted_loss_usd": _money(accepted), "cumulative_recovery_usd": _money(cumulative)}

        recovery.amount_recovered_usd = _money(cumulative)
        recovery.received_at = _as_date(received_at).isoformat()
        recovery.receipts.append({
            "received_at": recovery.received_at,
            "amount_usd": _money(receipt),
            "method": method,
            "comment": comment or "",
        })
        if cumulative >= _amount(recovery.amount_sought_usd):
            recovery.status = "recovered"
        else:
            recovery.status = "negotiation"
        self._refresh_recovery_totals(claim)
        claim.updated_timestamp = self._now()
        result = self._recovery_dict(recovery)
        result["claim_recovery"] = claim.recovery.model_dump()
        result["days_remaining"] = _days_between(self._today(), recovery.sol_date)
        return result

    # ------------------------------------------------------------------
    # 24. close_claim
    # ------------------------------------------------------------------
    @tool
    def close_claim(self, claim_locator: Optional[str] = None, closure_reason: Optional[str] = None,
                    closed_at: Optional[str] = None, paid_amount_usd: Optional[str] = None,
                    narrative: Optional[str] = None) -> dict:
        """Close the claim file once every subclaim, reserve, payable and notice gate is satisfied.

        Args:
            claim_locator: Claim to close.
            closure_reason: From closure_reason_codes.
            closed_at: Closure date; defaults to today.
            paid_amount_usd: Settled amount for the authority check; null derives it.
            narrative: Closure narrative.

        Returns:
            The closed summary with the deadlines opened, or an atomic refusal.
        """
        claim = self.config.claims.get(claim_locator or "")
        if claim is None:
            return {"error": "CLAIM_NOT_FOUND", "claim_locator": claim_locator}
        if claim.current_status == "closed":
            return {"error": "CLAIM_ALREADY_CLOSED", "claim_locator": claim.locator,
                    "closed_at": claim.closed_at}
        if closure_reason not in _code_set("closure_reason_codes"):
            return {"error": "UNKNOWN_CLOSURE_REASON", "closure_reason": closure_reason}
        if claim.current_status == "pending":
            return {"error": "INVALID_STATUS_TRANSITION", "claim_locator": claim.locator,
                    "current_status": claim.current_status,
                    "detail": "A pending claim must be opened before it can be closed."}
        if claim.coverage_decision.outcome is None:
            return {"error": "COVERAGE_DECISION_PENDING", "claim_locator": claim.locator}
        if claim.acknowledgment.sent_at is None:
            return {"error": "ACKNOWLEDGMENT_NOT_SENT", "claim_locator": claim.locator}
        if claim.coverage_decision.outcome == "denied":
            has_denial_letter = any(
                row.claim_locator == claim.locator and row.notice_type == "denial_letter"
                for row in self.config.notices.values())
            if not has_denial_letter:
                return {"error": "DENIAL_NOTICE_REQUIRED", "claim_locator": claim.locator}
        try:
            settled = _amount(paid_amount_usd) if paid_amount_usd is not None else self._claim_paid(claim)
        except ValueError:
            return {"error": "INVALID_AMOUNT", "paid_amount_usd": paid_amount_usd}

        if claim.coverage_decision.outcome == "denied":
            for sub_locator in claim.sub_claim_locators:
                sub = self.config.sub_claims.get(sub_locator)
                if sub is None:
                    continue
                for rtype in ("loss", "expense"):
                    reserve = self._reserve_of(sub, rtype)
                    old = _amount(reserve.current_amount)
                    if old > 0 and reserve.status != "closed":
                        reserve.current_amount = "0.00"
                        reserve.status = "closed"
                        reserve.last_change_type = "reserve.closed"
                        reserve.history.append({
                            "timestamp": self._now(),
                            "amount": "0.00",
                            "change_type": "reserve.closed",
                            "reason": "written off on denial closure",
                        })
                        self._write_ledger(sub, rtype, "reserve.closed", -old, old, Decimal("0"))

        for sub_locator in claim.sub_claim_locators:
            sub = self.config.sub_claims.get(sub_locator)
            if sub is None:
                continue
            if sub.current_status != "closed":
                return {"error": "OPEN_SUBCLAIM", "claim_locator": claim.locator,
                        "sub_claim_locator": sub.locator}
            for rtype in ("loss", "expense"):
                outstanding = self._outstanding(sub, rtype)
                if outstanding > 0:
                    return {"error": "RESERVE_BALANCE_OUTSTANDING", "claim_locator": claim.locator,
                            "sub_claim_locator": sub.locator, "reserve_type": rtype,
                            "outstanding_reserve": _money(outstanding)}
                paid = self._paid(sub.locator, rtype)
                if paid > 0 and self._reserve_of(sub, rtype).status != "closed":
                    return {"error": "OUTSTANDING_PAYABLE", "claim_locator": claim.locator,
                            "sub_claim_locator": sub.locator, "reserve_type": rtype,
                            "detail": "An unreversed payable remains against an open reserve."}

        if claim.assigned_adjuster_id is None:
            return {"error": "ADJUSTER_NOT_ASSIGNED", "claim_locator": claim.locator}
        limit = self._authority_limit(claim.assigned_adjuster_id)
        if limit is not None and settled > _amount(limit):
            return {"error": "AUTHORITY_EXCEEDED", "claim_locator": claim.locator,
                    "assigned_adjuster_id": claim.assigned_adjuster_id,
                    "authority_limit_usd": limit, "settled_amount_usd": _money(settled)}

        closure_date = closed_at or self._today()
        try:
            _as_date(closure_date)
        except ValueError:
            return {"error": "INVALID_CLOSURE_DATE", "closed_at": closed_at}

        claim.current_status = "closed"
        claim.closed_at = closure_date
        claim.closure_reason = closure_reason
        claim.updated_timestamp = self._now()
        if narrative:
            claim.field_values.setdefault("closure_narrative", []).append(narrative)
        self._refresh_recovery_totals(claim)

        window = self.config.profile.policy_windows.reopen_window_days
        retention = self.config.profile.policy_windows.record_retention_years
        return {
            "claim_locator": claim.locator,
            "current_status": "closed",
            "closed_at": closure_date,
            "closure_reason": closure_reason,
            "settled_amount_usd": _money(settled),
            "recovery": claim.recovery.model_dump(),
            "deadlines_opened": [
                {"kind": "reopen_window", "due_date": self._add_days(closure_date, window, "calendar")},
                {"kind": "record_retention",
                 "due_date": _add_years(_as_date(closure_date), retention).isoformat()},
            ],
        }

    # ------------------------------------------------------------------
    # 25. reopen_claim
    # ------------------------------------------------------------------
    @tool
    def reopen_claim(self, claim_locator: Optional[str] = None, reopen_reason: Optional[str] = None,
                     reopened_at: Optional[str] = None, narrative: Optional[str] = None,
                     supplemental_coverage_question: bool = False) -> dict:
        """Reopen a closed claim within the statutory window and open a fresh decision clock.

        Args:
            claim_locator: Claim to reopen.
            reopen_reason: From reopen_reason_codes.
            reopened_at: Reopen date; defaults to today.
            narrative: Reopen narrative; required.
            supplemental_coverage_question: Flag a supplemental coverage question.

        Returns:
            The reopened ClaimResponse with the new clocks, or an atomic refusal.
        """
        claim = self.config.claims.get(claim_locator or "")
        if claim is None:
            return {"error": "CLAIM_NOT_FOUND", "claim_locator": claim_locator}
        if claim.current_status != "closed":
            return {"error": "CLAIM_NOT_CLOSED", "claim_locator": claim.locator,
                    "current_status": claim.current_status}
        if reopen_reason not in _code_set("reopen_reason_codes"):
            return {"error": "UNKNOWN_REOPEN_REASON", "reopen_reason": reopen_reason}
        if not narrative:
            return {"error": "REOPEN_NARRATIVE_REQUIRED", "claim_locator": claim.locator}
        date = reopened_at or self._today()
        try:
            reopen_date = _as_date(date)
        except ValueError:
            return {"error": "INVALID_REOPEN_DATE", "reopened_at": reopened_at}
        closed = _as_date(claim.closed_at) if claim.closed_at else None
        if closed is None:
            return {"error": "CLAIM_NOT_CLOSED", "claim_locator": claim.locator}
        window = self.config.profile.policy_windows.reopen_window_days
        if (reopen_date - closed).days > window:
            return {"error": "REOPEN_WINDOW_EXPIRED", "claim_locator": claim.locator,
                    "closed_at": claim.closed_at, "reopen_window_days": window}

        rules = self._rules(claim.loss_state)
        decision_days = int(self._window(rules, "decision_days", 30))
        decision_basis = rules.get("decision_basis") or "calendar"
        fresh_due = self._add_days(reopen_date.isoformat(), decision_days, decision_basis)

        claim.current_status = "open"
        claim.reopened_at = reopen_date.isoformat()
        claim.reopen_reason = reopen_reason
        claim.field_values.setdefault("reopen_narrative", []).append(narrative)
        if supplemental_coverage_question:
            claim.field_values.setdefault("supplemental_coverage_question", []).append("true")
        claim.coverage_decision = CoverageDecision(decision_due_date=fresh_due)
        claim.settlement.tendered_at = None
        cadence = self.config.profile.policy_windows.status_letter_days
        claim.status_letters.append(StatusLetter(
            notice_id=None,
            sent_at=None,
            next_due_date=self._add_days(reopen_date.isoformat(), cadence, "calendar"),
            kind="status_update",
        ))
        claim.updated_timestamp = self._now()
        result = self._claim_dict(claim)
        result["fresh_coverage_decision_due_date"] = fresh_due
        return result

    # ------------------------------------------------------------------
    # 26. list_regulatory_inquiries
    # ------------------------------------------------------------------
    @tool
    def list_regulatory_inquiries(self, claim_locator: Optional[str] = None, status: Optional[str] = None,
                                  due_within_days: Optional[int] = None, overdue_only: bool = False,
                                  limit: int = 25) -> dict:
        """Read the regulator complaint queue with its derived response deadlines.

        Args:
            claim_locator: Claim filter.
            status: open | answered | closed filter.
            due_within_days: Only inquiries due within this many days.
            overdue_only: Only inquiries past their response due date.
            limit: Maximum results.

        Returns:
            The inquiry queue with days remaining and an overdue count.
        """
        today = self._today()
        results = []
        overdue_count = 0
        for inquiry_id in sorted(self.config.inquiries):
            inquiry = self.config.inquiries[inquiry_id]
            remaining = _days_between(today, inquiry.response_due_date)
            if inquiry.status == "open" and remaining < 0:
                overdue_count += 1
            if claim_locator and inquiry.claim_locator != claim_locator:
                continue
            if status and inquiry.status != status:
                continue
            if due_within_days is not None and remaining > int(due_within_days):
                continue
            if overdue_only and remaining >= 0:
                continue
            results.append({
                "inquiry_id": inquiry.inquiry_id,
                "claim_locator": inquiry.claim_locator,
                "inquiry_type": inquiry.inquiry_type,
                "regulator": inquiry.regulator,
                "jurisdiction": inquiry.jurisdiction,
                "received_at": inquiry.received_at,
                "response_due_date": inquiry.response_due_date,
                "days_remaining": remaining,
                "status": inquiry.status,
            })
        return {"as_of": today, "inquiries": results[:max(0, int(limit))], "overdue_count": overdue_count}

    # ------------------------------------------------------------------
    # 27. respond_to_regulatory_inquiry
    # ------------------------------------------------------------------
    @tool
    def respond_to_regulatory_inquiry(self, inquiry_id: Optional[str] = None, response_body: Optional[str] = None,
                                      responded_at: Optional[str] = None, position: Optional[str] = None,
                                      citations: Optional[List[str]] = None,
                                      attach_documents: Optional[List[str]] = None) -> dict:
        """Answer a regulator inquiry within its clock and record the response.

        Args:
            inquiry_id: Inquiry from list_regulatory_inquiries.
            response_body: Response text; required.
            responded_at: Response date; defaults to today.
            position: Carrier position statement.
            citations: Authority cited.
            attach_documents: Document references attached.

        Returns:
            The answered inquiry with timeliness, or an atomic refusal.
        """
        inquiry = self.config.inquiries.get(inquiry_id or "")
        if inquiry is None:
            return {"error": "INQUIRY_NOT_FOUND", "inquiry_id": inquiry_id}
        if inquiry.status != "open":
            return {"error": "INQUIRY_ALREADY_ANSWERED", "inquiry_id": inquiry.inquiry_id,
                    "response_sent_at": inquiry.response_sent_at}
        if not response_body:
            return {"error": "RESPONSE_BODY_REQUIRED", "inquiry_id": inquiry.inquiry_id}
        date = responded_at or self._today()
        try:
            responded_date = _as_date(date)
        except ValueError:
            return {"error": "INVALID_RESPONSE_DATE", "responded_at": responded_at}
        due = _as_date(inquiry.response_due_date)
        timely = responded_date <= due
        days_late = 0 if timely else (responded_date - due).days
        body = response_body
        if position:
            body = f"{position}\n\n{response_body}"
        if citations:
            body = f"{body}\n\nAuthority: {'; '.join(citations)}"
        if attach_documents:
            body = f"{body}\n\nAttachments: {'; '.join(attach_documents)}"
        inquiry.status = "answered"
        inquiry.response_sent_at = responded_date.isoformat()
        inquiry.response_body = body
        rules = self._rules(inquiry.jurisdiction)
        days = self._window(rules, "inquiry_response_days", 15)
        return {
            "inquiry_id": inquiry.inquiry_id,
            "status": inquiry.status,
            "responded_at": inquiry.response_sent_at,
            "response_due_date": inquiry.response_due_date,
            "timely": timely,
            "days_late": days_late,
            "jurisdiction_basis": f"{rules.get('authority', 'Vt. Reg. I-1979-02 § 5C')} ({days} business days)",
        }

    # ------------------------------------------------------------------
    # 28. list_deadlines
    # ------------------------------------------------------------------
    @tool
    def list_deadlines(self, kind: Optional[str] = None, loss_state: Optional[str] = None,
                       due_from: Optional[str] = None, due_to: Optional[str] = None,
                       status: Optional[str] = None, subject_id: Optional[str] = None,
                       include_overdue: bool = True, horizon_days: int = 90, limit: int = 50) -> dict:
        """Derive the whole dated obligation inventory on demand.

        Args:
            kind: Deadline kind filter.
            loss_state: Jurisdiction filter.
            due_from: Lower bound on due_date.
            due_to: Upper bound on due_date.
            status: Deadline status filter.
            subject_id: Subject identifier filter.
            include_overdue: Include missed deadlines.
            horizon_days: Look-ahead window from today for upcoming items.
            limit: Maximum results.

        Returns:
            The deadline inventory with status counts.
        """
        today = self._today()
        horizon = self._add_days(today, int(horizon_days), "calendar")
        rows = []
        for row in self._all_deadlines():
            claim = None
            for candidate in self.config.claims.values():
                if candidate.display_id == row["subject_id"] or candidate.locator == row["subject_id"]:
                    claim = candidate
                    break
            if loss_state and (claim is None or claim.loss_state != loss_state):
                continue
            if kind and row["kind"] != kind:
                continue
            if status and row["status"] != status:
                continue
            if subject_id and row["subject_id"] != subject_id:
                continue
            if due_from and _as_date(row["due_date"]) < _as_date(due_from):
                continue
            if due_to and _as_date(row["due_date"]) > _as_date(due_to):
                continue
            if row["status"] == "missed" and not include_overdue:
                continue
            if row["status"] not in ("met", "missed") and _as_date(row["due_date"]) > _as_date(horizon):
                continue
            rows.append(row)
        counts = {
            "open": sum(1 for row in rows if row["status"] not in ("met",)),
            "due_soon": sum(1 for row in rows if row["status"] == "due_soon"),
            "at_risk": sum(1 for row in rows if row["status"] == "at_risk"),
            "missed": sum(1 for row in rows if row["status"] == "missed"),
        }
        return {"as_of": today, "deadlines": rows[:max(0, int(limit))], "counts": counts}

    # ------------------------------------------------------------------
    # 29. check_compliance
    # ------------------------------------------------------------------
    @tool
    def check_compliance(self, claim_locator: Optional[str] = None, as_of_date: Optional[str] = None) -> dict:
        """Sweep one claim or the whole desk for clock, documentation, reserving and recovery violations.

        Args:
            claim_locator: Scope to one claim; omit to sweep the desk.
            as_of_date: Evaluation date; defaults to today.

        Returns:
            Violations, warnings, passed checks and totals.
        """
        if claim_locator is not None and claim_locator not in self.config.claims:
            return {"error": "CLAIM_NOT_FOUND", "claim_locator": claim_locator}
        as_of = as_of_date or self._today()
        try:
            as_of_date_value = _as_date(as_of)
        except ValueError:
            return {"error": "INVALID_AS_OF_DATE", "as_of_date": as_of}

        if claim_locator is not None:
            claims = [self.config.claims[claim_locator]]
        else:
            claims = sorted(self.config.claims.values(), key=lambda claim: claim.display_id)

        violations: List[dict] = []
        warnings: List[dict] = []
        checks_run = {
            "acknowledgment_clock": True,
            "decision_citations": True,
            "inquiry_responses": True,
            "recovery_limitation_dates": True,
            "documentation": True,
            "reserve_controls": True,
            "payment_authorisation": True,
        }
        total_exposure = Decimal("0")

        def add_violation(code, subject_id, message, citations, remedy, exposure="0.00"):
            nonlocal total_exposure
            total_exposure += _amount(exposure)
            violations.append({
                "code": code,
                "subject_id": subject_id,
                "message": message,
                "citations": citations,
                "remedy": remedy,
                "exposure_usd": _money(exposure),
            })

        for claim in claims:
            rules = self._rules(claim.loss_state)
            # acknowledgment
            if claim.acknowledgment.sent_at is None and _as_date(claim.acknowledgment.due_date) < as_of_date_value:
                checks_run["acknowledgment_clock"] = False
                add_violation(
                    "ACKNOWLEDGMENT_OVERDUE", claim.display_id,
                    f"FNOL received {_as_date(claim.notification_timestamp).isoformat()} in {claim.loss_state}; the acknowledgment was never sent and the clock expired {claim.acknowledgment.due_date}.",
                    [rules.get("ack_authority", "NAIC Model #900")], "send_claim_notice")
            # coverage decision -- scored against the effective (possibly extended) due date
            coverage_due = self._effective_decision_due(claim)
            if (claim.coverage_decision.outcome is None and coverage_due
                    and _as_date(coverage_due) < as_of_date_value):
                add_violation(
                    "COVERAGE_DECISION_OVERDUE", claim.display_id,
                    f"The accept-or-deny window closed {coverage_due} and no determination is recorded.",
                    [rules.get("decision_authority", "NAIC Model #900")], "record_coverage_determination")
            if claim.coverage_decision.outcome in ("denied", "partially_accepted") and not claim.coverage_decision.citations:
                checks_run["decision_citations"] = False
                add_violation(
                    "DENIAL_CITATIONS_MISSING", claim.display_id,
                    "A denial or partial acceptance was recorded without citing and explaining the provision, condition or exclusion relied on.",
                    ["10 CCR § 2695.7(b)", "Vt. Reg. I-1979-02 § 6A"], "record_coverage_determination")
            # SIU
            if (claim.coverage_decision.extended_due_date and not claim.siu.referred):
                add_violation(
                    "SIU_REFERRAL_MISSING", claim.display_id,
                    "A fraud extension was applied without a SIU referral on file.",
                    ["10 CCR § 2695.7(k)", "Cal. Ins. Code § 1872.4"], "refer_to_siu")
            # status letters
            if claim.status_letters and claim.current_status == "open":
                last = claim.status_letters[-1]
                if _as_date(last.next_due_date) < as_of_date_value:
                    add_violation(
                        "STATUS_LETTER_OVERDUE", claim.display_id,
                        f"The interim written status communication due {last.next_due_date} has not been sent.",
                        ["10 CCR § 2695.7(c)(1)"], "send_claim_notice")
                elif _days_between(as_of, last.next_due_date) <= 7:
                    warnings.append({
                        "code": "STATUS_LETTER_DUE_SOON",
                        "subject_id": claim.display_id,
                        "message": f"The next interim written status communication is due {last.next_due_date}.",
                        "citations": ["10 CCR § 2695.7(c)(1)"],
                    })
            # payment tender
            if claim.settlement.payment_due_date and claim.settlement.tendered_at is None:
                if _as_date(claim.settlement.payment_due_date) < as_of_date_value:
                    exposure = Decimal("0")
                    rate = rules.get("late_interest_rate")
                    overdue = (as_of_date_value - _as_date(claim.settlement.payment_due_date)).days
                    if rate is not None:
                        if rules.get("late_interest_basis") == "monthly":
                            exposure = self._accepted_amount(claim) * _amount(rate) * Decimal(overdue) / Decimal("30")
                        else:
                            exposure = self._accepted_amount(claim) * _amount(rate) * Decimal(overdue) / Decimal("365")
                    add_violation(
                        "PAYMENT_TENDER_OVERDUE", claim.display_id,
                        f"Payment was due {claim.settlement.payment_due_date} and has not been tendered.",
                        [rules.get("payment_authority", "NAIC Model #902-1")], "send_claim_notice",
                        _money(exposure))
            # documentation duty
            has_activity = any(row.claim_locator == claim.locator for row in self.config.activities.values())
            if self.config.profile.claim_file_documentation_required and not has_activity:
                checks_run["documentation"] = False
                add_violation(
                    "UNDOCUMENTED_CLAIM_FILE", claim.display_id,
                    "No claim activity is documented against the file (§ 2695.3 file-documentation duty).",
                    ["10 CCR § 2695.3"], "record_activity")
            # reserves and payables
            for sub_locator in claim.sub_claim_locators:
                sub = self.config.sub_claims.get(sub_locator)
                if sub is None:
                    continue
                if claim.current_status == "closed" and sub.current_status == "open":
                    add_violation(
                        "CLOSED_CLAIM_WITH_OPEN_SUBCLAIM", sub.locator,
                        "The claim is closed but a subclaim remains open.",
                        ["desk closure control"], "update_subclaim")
                for rtype in ("loss", "expense"):
                    paid = self._paid(sub.locator, rtype)
                    current = _amount(self._reserve_of(sub, rtype).current_amount)
                    if current < paid:
                        checks_run["reserve_controls"] = False
                        add_violation(
                            "RESERVE_BELOW_PAYABLES", sub.locator,
                            f"The {rtype} reserve {_money(current)} is below {_money(paid)} of unreversed {rtype} payables.",
                            ["desk reserving control"], "set_reserve", _money(paid - current))
                    if paid > 0 and claim.coverage_decision.outcome not in ("accepted", "partially_accepted"):
                        checks_run["payment_authorisation"] = False
                        add_violation(
                            "PAYABLE_WITHOUT_COVERAGE", sub.locator,
                            "Payments were drawn without an accepted or partially accepted coverage determination.",
                            ["10 CCR § 2695.7(h)"], "record_coverage_determination")
            # reopen window
            if claim.current_status == "closed" and claim.closed_at and claim.reopened_at is None:
                window = self.config.profile.policy_windows.reopen_window_days
                expiry = self._add_days(claim.closed_at, window, "calendar")
                if _as_date(expiry) < as_of_date_value:
                    warnings.append({
                        "code": "REOPEN_WINDOW_EXPIRED",
                        "subject_id": claim.display_id,
                        "message": f"The reopen window closed {expiry}; the claim can no longer be reopened.",
                        "citations": ["carrier reopen window"],
                    })
            # recoveries
            for recovery_id in claim.recovery.recovery_ids:
                recovery = self.config.recoveries.get(recovery_id)
                if recovery is None:
                    continue
                if recovery.status != "recovered" and _as_date(recovery.sol_date) < as_of_date_value:
                    checks_run["recovery_limitation_dates"] = False
                    add_violation(
                        "RECOVERY_LIMITATION_EXPIRED", recovery.recovery_id,
                        f"The limitation date {recovery.sol_date} has passed with the recovery still open.",
                        [rules.get("sol_authority", "underlying tort limitation")], "record_recovery_receipt")

        # inquiries
        for inquiry_id in sorted(self.config.inquiries):
            inquiry = self.config.inquiries[inquiry_id]
            if claim_locator is not None and inquiry.claim_locator != claim_locator:
                continue
            if inquiry.status == "open" and _as_date(inquiry.response_due_date) < as_of_date_value:
                checks_run["inquiry_responses"] = False
                rules = self._rules(inquiry.jurisdiction)
                add_violation(
                    "INQUIRY_RESPONSE_OVERDUE", inquiry.inquiry_id,
                    f"The regulator response was due {inquiry.response_due_date} and has not been sent.",
                    [rules.get("authority", "Vt. Reg. I-1979-02 § 5C")], "respond_to_regulatory_inquiry")

        # duplicate FNOL
        seen: Dict[tuple, str] = {}
        for claim in sorted(self.config.claims.values(), key=lambda row: row.display_id):
            if claim_locator is not None and claim.locator != claim_locator:
                continue
            if claim.current_status == "closed":
                continue
            key = (claim.policy_locator, _as_date(claim.incident_timestamp).isoformat())
            if key in seen:
                add_violation(
                    "DUPLICATE_FNOL", claim.display_id,
                    f"A second live claim exists for the same policy and incident date as {seen[key]}.",
                    ["desk FNOL control"], "close_claim")
            else:
                seen[key] = claim.display_id

        deadline_rows = self._all_deadlines()
        if claim_locator is not None:
            display = self.config.claims[claim_locator].display_id
            deadline_rows = [row for row in deadline_rows if row["subject_id"] == display]
        ok = [name for name, passed in sorted(checks_run.items()) if passed]
        scope = {"claim_locator": claim_locator} if claim_locator else {"desk": True}
        return {
            "as_of": as_of,
            "scope": scope,
            "violations": violations,
            "warnings": warnings,
            "ok": ok,
            "totals": {
                "open_deadlines": sum(1 for row in deadline_rows if row["status"] != "met"),
                "at_risk": sum(1 for row in deadline_rows if row["status"] == "at_risk"),
                "missed": sum(1 for row in deadline_rows if row["status"] == "missed"),
                "exposure_usd": _money(total_exposure),
            },
        }


TOOL_CLASS = PropertyCasualtyClaimsDesk
