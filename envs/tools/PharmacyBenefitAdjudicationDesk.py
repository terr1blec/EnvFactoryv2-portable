"""PharmacyBenefitAdjudicationDesk.

A pharmacy benefit manager's real-time NCPDP D.0 point-of-sale claim adjudication,
benefit-accumulator, drug prior-authorization and Part D reporting desk.

All state lives in one Pydantic v2 model (``PharmacyBenefitState``); every agent-facing
mutation is a ``@tool`` method on :class:`PharmacyBenefitAdjudicationDesk`.
"""

from datetime import date, timedelta
import hashlib
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------------------
# small pure helpers
# --------------------------------------------------------------------------------------
def _r(value: float) -> float:
    """Round a money value to cents deterministically."""
    return round(float(value) + 1e-9, 2)


def _add_days(iso_day: str, days: int) -> str:
    """Return ``iso_day`` plus ``days`` calendar days as an ISO date string."""
    return (date.fromisoformat(iso_day) + timedelta(days=days)).isoformat()


def _diff_days(later: str, earlier: str) -> int:
    """Calendar days between two ISO date strings."""
    return (date.fromisoformat(later) - date.fromisoformat(earlier)).days


def _norm_date(value: str) -> str:
    """Normalise CCYYMMDD or YYYY-MM-DD to an ISO date; raises on impossible dates."""
    text = str(value).strip()
    if len(text) == 8 and text.isdigit():
        text = f"{text[0:4]}-{text[4:6]}-{text[6:8]}"
    return date.fromisoformat(text).isoformat()


def _wire(amount: float) -> str:
    """Encode dollars as an NCPDP 6-digit implied-decimal amount."""
    return f"{int(round(float(amount) * 100)):06d}"


def _decode_wire(amount: Optional[str]) -> Optional[float]:
    """Decode an NCPDP implied-decimal amount string into dollars."""
    if amount is None:
        return None
    text = str(amount).strip()
    if text == "":
        return None
    return int(text) / 100.0


def _req_id(code: str, param: Optional[str], message: str) -> str:
    """Deterministic request id for the error envelope."""
    digest = hashlib.md5(f"{code}|{param}|{message}".encode("utf-8")).hexdigest()
    return f"req_{digest[:8]}"


def _err(code: str, message: str, param: Optional[str] = None,
         etype: str = "invalid_request_error") -> dict:
    """Build the native error envelope (never mutates state)."""
    return {
        "error": {
            "type": etype,
            "code": code,
            "message": message,
            "param": param,
            "request_id": _req_id(code, param, message),
        }
    }


# --------------------------------------------------------------------------------------
# reference data (subset of the authoritative NCPDP / Part D lists)
# --------------------------------------------------------------------------------------
REFERENCE_DATA: Dict[str, List[Dict[str, str]]] = {
    "transaction_codes": [
        {"code": "B1", "description": "billing"},
        {"code": "B2", "description": "reversal"},
        {"code": "E1", "description": "eligibility verification"},
        {"code": "N1", "description": "information reporting"},
        {"code": "N2", "description": "information-reporting reversal"},
        {"code": "P1", "description": "prior-authorization request"},
        {"code": "P2", "description": "prior-authorization request reversal"},
        {"code": "P3", "description": "prior-authorization inquiry"},
        {"code": "P4", "description": "prior-authorization request reversal (no response)"},
    ],
    "transaction_response_status_codes": [
        {"code": "P", "description": "paid"},
        {"code": "R", "description": "rejected"},
        {"code": "D", "description": "duplicate of a previously adjudicated claim"},
        {"code": "A", "description": "approved (eligibility / information reporting)"},
        {"code": "C", "description": "captured"},
    ],
    "reject_codes": [
        {"code": "01", "description": "M/I BIN"},
        {"code": "03", "description": "M/I Version/Release Number"},
        {"code": "04", "description": "M/I Processor Control Number"},
        {"code": "05", "description": "M/I Service Provider ID Qualifier"},
        {"code": "07", "description": "M/I Cardholder ID"},
        {"code": "25", "description": "M/I Prescription/Service Reference Number"},
        {"code": "28", "description": "M/I Date Prescription Written"},
        {"code": "29", "description": "M/I Date of Service"},
        {"code": "40", "description": "pharmacy not contracted / not in network"},
        {"code": "56", "description": "non-matched cardholder ID"},
        {"code": "65", "description": "patient not covered on date of service"},
        {"code": "70", "description": "Product/Service Not Covered"},
        {"code": "75", "description": "Prior Authorization Required"},
        {"code": "76", "description": "Plan Limitations Exceeded (quantity / days supply)"},
        {"code": "79", "description": "Refill Too Soon"},
        {"code": "88", "description": "DUR Reject Error"},
        {"code": "90", "description": "host payer unavailable"},
        {"code": "99", "description": "reserved / host-assigned"},
    ],
    "daw_codes": [
        {"code": "0", "description": "no product selection indicated"},
        {"code": "1", "description": "substitution not allowed by prescriber"},
        {"code": "2", "description": "substitution allowed, patient requested brand"},
        {"code": "3", "description": "substitution allowed, pharmacist selected product"},
        {"code": "4", "description": "substitution allowed, generic not in stock"},
        {"code": "5", "description": "substitution allowed, brand dispensed as generic"},
        {"code": "6", "description": "override"},
        {"code": "7", "description": "substitution not allowed, brand mandated by law"},
        {"code": "8", "description": "substitution allowed, generic not available in marketplace"},
        {"code": "9", "description": "other"},
    ],
    "prescription_origin_codes": [
        {"code": "0", "description": "not known"},
        {"code": "1", "description": "written"},
        {"code": "2", "description": "telephone"},
        {"code": "3", "description": "electronic"},
        {"code": "4", "description": "facsimile"},
        {"code": "5", "description": "pharmacy"},
    ],
    "dur_reason_for_service_codes": [
        {"code": "DD", "description": "drug-drug interaction"},
        {"code": "TD", "description": "therapeutic duplication"},
        {"code": "ER", "description": "early refill"},
        {"code": "HD", "description": "high dose"},
        {"code": "PA", "description": "drug-age conflict"},
        {"code": "PG", "description": "drug-pregnancy conflict"},
        {"code": "SX", "description": "drug-sex conflict"},
        {"code": "MN", "description": "insufficient quantity dispensed"},
        {"code": "CS", "description": "drug-disease conflict"},
        {"code": "AT", "description": "additional reason"},
    ],
    "dur_result_of_service_codes": [
        {"code": "1A", "description": "filled as is, false positive"},
        {"code": "1B", "description": "filled prescription as is"},
        {"code": "1C", "description": "filled with different dose"},
        {"code": "1D", "description": "filled with different directions"},
        {"code": "1E", "description": "filled with different drug"},
        {"code": "1F", "description": "filled with different quantity"},
        {"code": "1G", "description": "filled with different drug and dose"},
        {"code": "2A", "description": "prescription not filled"},
        {"code": "2B", "description": "prescription not filled, prescriber consulted"},
        {"code": "3A", "description": "additional result"},
    ],
    "basis_of_cost_determination_codes": [
        {"code": "01", "description": "AWP"},
        {"code": "02", "description": "local wholesaler"},
        {"code": "03", "description": "direct"},
        {"code": "04", "description": "EAC (estimated acquisition cost)"},
        {"code": "05", "description": "acquisition"},
        {"code": "06", "description": "MAC (maximum allowable cost)"},
        {"code": "08", "description": "NADAC"},
    ],
    "prescriber_id_qualifiers": [
        {"code": "01", "description": "NPI"},
        {"code": "08", "description": "DEA"},
        {"code": "12", "description": "state license number"},
    ],
    "service_provider_id_qualifiers": [
        {"code": "01", "description": "NPI"},
        {"code": "02", "description": "plan-assigned provider identifier"},
    ],
    "relationship_codes": [
        {"code": "1", "description": "cardholder"},
        {"code": "2", "description": "spouse"},
        {"code": "3", "description": "child"},
        {"code": "4", "description": "other"},
    ],
    "pharmacy_types": [
        {"code": "retail", "description": "retail"},
        {"code": "chain", "description": "chain"},
        {"code": "mail", "description": "mail"},
        {"code": "specialty", "description": "specialty"},
        {"code": "long_term_care", "description": "long-term care"},
        {"code": "home_infusion", "description": "home infusion"},
        {"code": "indian_health_service", "description": "Indian Health Service"},
        {"code": "federal", "description": "federal"},
    ],
    "coverage_phases": [
        {"code": "deductible", "description": "deductible"},
        {"code": "initial_coverage", "description": "initial coverage"},
        {"code": "coverage_gap", "description": "coverage gap (legacy designs)"},
        {"code": "catastrophic", "description": "catastrophic"},
    ],
    "formulary_tiers": [
        {"code": "1", "description": "generic (default copay 10.00)"},
        {"code": "2", "description": "preferred brand (35.00)"},
        {"code": "3", "description": "non-preferred brand (60.00)"},
        {"code": "4", "description": "preferred specialty (25% coinsurance)"},
        {"code": "5", "description": "non-preferred specialty (25% coinsurance, PA withheld)"},
    ],
    "lics_levels": [
        {"code": "1", "description": "full-benefit dual eligible, institutionalized"},
        {"code": "2", "description": "other full-benefit dual eligible"},
        {"code": "3", "description": "income <= 135% FPL"},
        {"code": "4", "description": "income 135-150% FPL"},
    ],
    "coverage_determination_request_types": [
        {"code": "coverage_determination", "description": "coverage determination"},
        {"code": "exception", "description": "exception"},
        {"code": "formulary_exception", "description": "formulary exception"},
        {"code": "tiering_exception", "description": "tiering exception"},
        {"code": "redetermination", "description": "redetermination"},
        {"code": "reconsideration", "description": "reconsideration"},
        {"code": "grievance", "description": "grievance"},
    ],
    "pa_types": [
        {"code": "prior_authorization", "description": "prior authorization"},
        {"code": "step_therapy", "description": "step therapy"},
        {"code": "quantity_limit", "description": "quantity limit"},
        {"code": "formulary_exception", "description": "formulary exception"},
        {"code": "tiering_exception", "description": "tiering exception"},
        {"code": "non_formulary", "description": "non-formulary"},
    ],
    "denial_reason_codes": [
        {"code": "STEP_THERAPY_NOT_MET", "description": "step therapy not met"},
        {"code": "DIAGNOSIS_NOT_SUPPORTED", "description": "diagnosis not supported"},
        {"code": "NON_FORMULARY_NO_EXCEPTION", "description": "non-formulary, no exception"},
        {"code": "QUANTITY_EXCEEDS_LIMIT", "description": "quantity exceeds limit"},
        {"code": "AGE_RESTRICTION", "description": "age restriction"},
        {"code": "PRESCRIBER_NOT_AUTHORIZED", "description": "prescriber not authorized"},
        {"code": "NOT_A_PART_D_DRUG", "description": "not a Part D drug"},
        {"code": "NOT_MEDICALLY_NECESSARY", "description": "not medically necessary"},
        {"code": "LACK_OF_SUPPORTING_INFORMATION", "description": "lack of supporting information"},
        {"code": "EXCLUDED_BY_PLAN", "description": "excluded by plan"},
        {"code": "LICS_INELIGIBLE", "description": "LICS ineligible"},
        {"code": "DUPLICATE_REQUEST", "description": "duplicate request"},
    ],
    "units_of_measure": [
        {"code": "EA", "description": "each"},
        {"code": "ML", "description": "milliliter"},
        {"code": "GM", "description": "gram"},
        {"code": "CC", "description": "cubic centimeter"},
    ],
    "compound_codes": [
        {"code": "0", "description": "not a compound"},
        {"code": "1", "description": "compound (all ingredients covered)"},
        {"code": "2", "description": "compound (not all ingredients covered)"},
    ],
    "submission_clarification_codes": [
        {"code": "03", "description": "home-infusion dispensing"},
        {"code": "04", "description": "long-term-care dispensing"},
        {"code": "05", "description": "documented refill-too-soon override"},
        {"code": "06", "description": "quantity limit override"},
        {"code": "07", "description": "delayed billing"},
        {"code": "08", "description": "compound prescription processing"},
    ],
    "dispensing_status_codes": [
        {"code": "00", "description": "full fill"},
        {"code": "P", "description": "partial fill"},
        {"code": "O", "description": "other"},
    ],
    "coverage_statuses": [
        {"code": "covered", "description": "covered"},
        {"code": "non_formulary", "description": "non-formulary"},
        {"code": "excluded", "description": "excluded"},
        {"code": "part_d_excluded", "description": "Part D excluded"},
    ],
    "plan_types": [
        {"code": "commercial", "description": "commercial"},
        {"code": "medicare_part_d", "description": "Medicare Part D"},
        {"code": "medicaid_ffs", "description": "Medicaid fee-for-service"},
        {"code": "exchange", "description": "exchange"},
        {"code": "egwp", "description": "employer group waiver plan"},
    ],
    "remittance_payment_methods": [
        {"code": "eft", "description": "electronic funds transfer"},
        {"code": "check", "description": "paper check"},
        {"code": "ncpdp_batch", "description": "NCPDP batch"},
    ],
    "coverage_determination_received_via": [
        {"code": "oral", "description": "oral"},
        {"code": "written", "description": "written"},
        {"code": "portal", "description": "portal"},
        {"code": "fax", "description": "facsimile"},
    ],
}

REFILL_OVERRIDE_SCC = "05"
QUANTITY_OVERRIDE_SCC = "06"

BASIS_OF_COST_CODE: Dict[str, str] = {
    "awp_discount": "01",
    "nadac": "08",
    "wac_acquisition": "05",
    "mac": "06",
}


def _table_codes(table: str) -> List[str]:
    return [row["code"] for row in REFERENCE_DATA[table]]


def _reject_description(code: str) -> str:
    for row in REFERENCE_DATA["reject_codes"]:
        if row["code"] == code:
            return row["description"]
    return "reject"


# --------------------------------------------------------------------------------------
# authoring policy
# --------------------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": [
        "/desk_profile",
        "/plans",
        "/benefit_designs",
        "/formulary_entries",
        "/members",
        "/pharmacies",
        "/prescribers",
        "/accumulators",
    ],
    "advance": [
        "/claims",
        "/prior_authorizations",
        "/coverage_determinations",
        "/pde_records",
        "/remittances",
        "/reconciliations",
        "/events",
    ],
    "protected": [
        "/desk_profile/desk_id",
        "/desk_profile/bin",
        "/desk_profile/processor_control_numbers",
        "/claims/*/claim_id",
        "/pde_records/*/pde_id",
        "/prior_authorizations/*/pa_id",
    ],
    "collections": {
        "/plans": {"key": "plan_id"},
        "/benefit_designs": {"key": "benefit_design_id"},
        "/formulary_entries": {"key": "formulary_entry_id"},
        "/pharmacies": {"key": "pharmacy_id"},
        "/prescribers": {"key": "prescriber_id"},
        "/accumulators": {"key": "accumulator_id"},
        "/claims": {"key": "claim_id", "counter": "/claim_seq"},
        "/prior_authorizations": {"key": "pa_id", "counter": "/pa_seq"},
        "/coverage_determinations": {"key": "coverage_determination_id", "counter": "/cd_seq"},
        "/pde_records": {"key": "pde_id", "counter": "/pde_seq"},
        "/remittances": {"key": "remittance_id", "counter": "/rem_seq"},
        "/reconciliations": {"key": "reconciliation_id", "counter": "/pcr_seq"},
        "/events": {"key": "event_id", "counter": "/event_seq"},
    },
}


# --------------------------------------------------------------------------------------
# database schema
# --------------------------------------------------------------------------------------
class PartDContract(BaseModel):
    """A CMS Part D contract / plan benefit package the desk reports under."""

    contract_id: str = Field(..., description="CMS contract id, e.g. S5601.")
    pbp_code: str = Field(..., description="CMS plan benefit package code.")
    plan_year: int = Field(..., ge=2024, le=2026, description="Contract plan year.")


class ExtensionPolicy(BaseModel):
    """Caps on coverage-determination decision-clock extensions."""

    standard_days: int = Field(default=14, ge=0, description="Maximum standard extension in days.")
    expedited_hours: int = Field(default=72, ge=0, description="Maximum expedited extension in hours.")


class DeskProfile(BaseModel):
    """Singleton desk configuration consumed by every dated derivation."""

    desk_id: str = Field(default="PBM-DESK-001", description="Desk identity.")
    processor_name: str = Field(default="NorthbridgeRx Pharmacy Benefit Services",
                                description="PBM legal/operating name.")
    bin: str = Field(default="610014", description="Issuer BIN the desk answers to (101-A1).")
    processor_control_numbers: List[str] = Field(
        default_factory=lambda: ["PBMADJ01", "PBMADJ02", "PBMMEDD"],
        description="Accepted processor control numbers (104-A4).")
    holiday_calendar: List[str] = Field(
        default_factory=lambda: [
            "2025-01-01", "2025-01-20", "2025-02-17", "2025-05-26", "2025-06-19",
            "2025-07-04", "2025-09-01", "2025-10-13", "2025-11-11", "2025-11-27",
            "2025-12-25",
        ],
        description="Federal holidays used as the business-day base for desk notices.")
    default_plan_year: int = Field(default=2025, ge=2024, le=2026, description="Fallback plan year.")
    part_d_contracts: List[PartDContract] = Field(
        default_factory=lambda: [PartDContract(contract_id="S5601", pbp_code="000", plan_year=2025)],
        description="Part D contracts the desk reports under.")
    pharmacy_help_desk_number: str = Field(default="1-800-555-0142",
                                           description="Contact number surfaced in reject messages.")
    edit_stack_version: str = Field(default="EDITS-2025.02",
                                    description="Version of the adjudication edit sequence.")
    coverage_determination_extension_policy: ExtensionPolicy = Field(
        default_factory=ExtensionPolicy, description="Extension limits per 42 CFR 423.568(c).")
    reversal_window_days: int = Field(default=60, ge=0,
                                      description="Calendar-day window in which a paid claim may be reversed.")


class CostShareByPhase(BaseModel):
    """Member cost share for one tier in each coverage phase."""

    deductible: float = Field(default=0.0, ge=0, description="Deductible-phase member share.")
    initial_coverage: float = Field(default=0.0, ge=0, description="Initial-coverage member share.")
    coverage_gap: float = Field(default=0.0, ge=0, description="Coverage-gap member share (legacy).")
    catastrophic: float = Field(default=0.0, ge=0, description="Catastrophic member share.")


class TierRule(BaseModel):
    """Cost-sharing rule for one formulary tier."""

    tier: int = Field(..., ge=1, le=5, description="Formulary tier 1-5.")
    tier_name: str = Field(..., description="Tier display name.")
    member_cost_type: Literal["copay", "coinsurance_percent"] = Field(..., description="Copay or coinsurance.")
    cost_share_by_phase: CostShareByPhase = Field(..., description="Cost share per phase.")
    deductible_applies: bool = Field(..., description="Whether the tier is subject to the deductible.")
    days_supply_limit: int = Field(default=30, ge=0, description="Per-fill day-supply limit.")
    quantity_limit_required: bool = Field(default=False, description="Whether a quantity edit applies.")


class CoveragePhaseRule(BaseModel):
    """One ordered coverage-phase rule."""

    phase: Literal["deductible", "initial_coverage", "coverage_gap", "catastrophic"] = Field(
        ..., description="Coverage phase.")
    sequence: int = Field(..., ge=1, description="Order in the phase ladder.")
    enters_when_out_of_pocket_reaches: float = Field(..., ge=0, description="TrOOP entry point.")
    applies_to_tiers: List[int] = Field(default_factory=list, description="Tiers this phase applies to.")
    member_cost_share_override: Optional[float] = Field(default=None, ge=0,
                                                        description="Flat override share for the phase.")


class LicsRule(BaseModel):
    """Low-income cost-sharing override for one LICS level (42 CFR 423.780)."""

    level: int = Field(..., ge=1, le=4, description="LICS level 1-4.")
    deductible: float = Field(default=0.0, ge=0, description="Deductible applied at this level.")
    generic_copay: float = Field(..., ge=0, description="Generic copay ceiling.")
    brand_copay: float = Field(..., ge=0, description="Brand copay ceiling.")
    catastrophic_member_cost_share: float = Field(default=0.0, ge=0,
                                                  description="Catastrophic member share at this level.")


class BenefitDesign(BaseModel):
    """The cost-share mathematics that prices a claim."""

    benefit_design_id: str = Field(..., description="Benefit design primary key.")
    plan_id: str = Field(..., description="Owning plan id.")
    plan_year: int = Field(..., ge=2024, le=2026, description="Benefit year.")
    model: Literal["defined_standard_partd_2025", "defined_standard_partd_2026",
                   "commercial_deductible_copay", "medicaid_no_cost_share"] = Field(
        ..., description="Cost-share model.")
    deductible_amount: float = Field(..., ge=0, description="Annual deductible.")
    out_of_pocket_threshold: float = Field(..., ge=0, description="TrOOP cap ending member cost sharing.")
    catastrophic_member_cost_share: float = Field(default=0.0, ge=0,
                                                  description="Post-cap member cost sharing.")
    brand_manufacturer_discount_percent: float = Field(default=10.0, ge=0,
                                                       description="Manufacturer discount percent.")
    phase_rules: List[CoveragePhaseRule] = Field(default_factory=list, description="Ordered phase rules.")
    tier_rules: List[TierRule] = Field(default_factory=list, description="Tier cost-sharing rules.")
    prior_authorization_required_tiers: List[int] = Field(default_factory=lambda: [4, 5],
                                                          description="Tiers where PA is mandatory.")
    step_therapy_required: bool = Field(default=True, description="Step therapy on non-preferred tiers.")
    lics_cost_sharing: List[LicsRule] = Field(default_factory=list, description="LICS overrides.")
    effective_date: str = Field(..., description="Design effective date (ISO).")
    termination_date: str = Field(..., description="Design termination date (ISO).")


class Plan(BaseModel):
    """Benefit plan whose type selects the clock set and benefit model."""

    plan_id: str = Field(..., description="Plan primary key.")
    plan_name: str = Field(..., description="Plan display name.")
    plan_type: Literal["commercial", "medicare_part_d", "medicaid_ffs", "exchange", "egwp"] = Field(
        ..., description="Plan type; selects the applicable clock set.")
    group_id: str = Field(..., description="Group the member's card carries (301-C1).")
    bin: str = Field(..., description="Routing BIN (101-A1).")
    pcn: str = Field(..., description="Processor control number (104-A4).")
    plan_year: int = Field(..., ge=2024, le=2026, description="Benefit year.")
    contract_id: Optional[str] = Field(default=None, description="CMS contract (Part D only).")
    pbp_code: Optional[str] = Field(default=None, description="CMS PBP code (Part D only).")
    benefit_design_id: str = Field(..., description="Active benefit design id.")
    effective_date: str = Field(..., description="Plan availability start.")
    termination_date: str = Field(..., description="Plan availability end.")
    retail_days_supply_limit: int = Field(default=30, ge=0, description="Retail day-supply cap.")
    mail_order_days_supply_limit: int = Field(default=90, ge=0, description="Mail/specialty day-supply cap.")
    refill_too_soon_percent: float = Field(default=80.0, ge=0, description="Percent of prior days supply.")
    duplicate_edit_same_day_only: bool = Field(default=True, description="Duplicate detection scope.")
    other_insurance_required: bool = Field(default=True, description="Whether a COB segment must accompany a claim.")
    pde_reporting_enabled: bool = Field(default=True, description="Whether paid claims become PDE records.")
    status: Literal["active", "terminated"] = Field(default="active", description="Plan status.")


class FormularyEntry(BaseModel):
    """Drug-level coverage and edit profile for one NDC on one benefit design."""

    formulary_entry_id: str = Field(..., description="Formulary entry primary key.")
    benefit_design_id: str = Field(..., description="Owning benefit design.")
    ndc_11: str = Field(..., description="11-digit product/service id (407-D7).")
    ndc_10: str = Field(..., description="Convenience 10-digit NDC.")
    labeler: str = Field(..., description="Manufacturer labeler name.")
    drug_name: str = Field(..., description="Dispensed display name.")
    generic_name: str = Field(..., description="Generic name.")
    brand_name: Optional[str] = Field(default=None, description="Brand name, if any.")
    is_brand: bool = Field(..., description="Brand vs generic treatment.")
    tier: int = Field(..., ge=1, le=5, description="Formulary tier 1-5.")
    drug_type: Literal["generic", "brand", "specialty", "biosimilar", "vaccine"] = Field(
        ..., description="Drug type.")
    protected_class: Optional[Literal["antidepressant", "antipsychotic", "anticonvulsant", "hiv_aids",
                                      "immunosuppressant", "antineoplastic"]] = Field(
        default=None, description="USP protected class or null.")
    prior_authorization_required: bool = Field(default=False, description="Gates reject 75.")
    step_therapy_required: bool = Field(default=False, description="Whether step therapy applies.")
    step_therapy_alternatives: List[str] = Field(default_factory=list, description="NDCs that must be tried first.")
    quantity_limit: float = Field(default=0.0, ge=0, description="Quantity edit ceiling.")
    quantity_limit_unit: Literal["EA", "ML", "GM", "CC"] = Field(default="EA", description="Quantity limit unit.")
    quantity_limit_per_days: int = Field(default=30, ge=0, description="Days the quantity limit applies over.")
    days_supply_limit: int = Field(default=30, ge=0, description="Per-fill day-supply cap.")
    specialty_pharmacy_required: bool = Field(default=False, description="Specialty network gate.")
    maintenance_drug: bool = Field(default=False, description="90-day / mail eligibility.")
    controlled_schedule: Optional[Literal["II", "III", "IV", "V"]] = Field(
        default=None, description="Controlled schedule or null.")
    coverage_status: Literal["covered", "non_formulary", "excluded", "part_d_excluded"] = Field(
        default="covered", description="Coverage status; gates reject 70.")
    effective_date: str = Field(..., description="Coverage start at date_of_service.")
    termination_date: str = Field(..., description="Coverage end at date_of_service.")


class OtherInsurance(BaseModel):
    """Coordination-of-benefits record on a member."""

    payer_id: str = Field(..., description="Other payer identifier.")
    payer_name: str = Field(..., description="Other payer name.")
    payer_sequence: Literal["primary", "secondary", "tertiary"] = Field(..., description="Payer sequence.")
    coverage_type: str = Field(..., description="Type of other coverage.")
    effective_date: str = Field(..., description="Other coverage start.")
    termination_date: str = Field(..., description="Other coverage end.")
    cob_required: bool = Field(default=False, description="Whether a COB segment is required on claims.")


class Member(BaseModel):
    """Benefit-eligible person referenced by claims, PAs and determinations."""

    member_id: str = Field(..., max_length=20, description="Cardholder ID (312-CC).")
    person_code: str = Field(default="01", description="Family member index (313-CD).")
    relationship_code: Literal["1", "2", "3", "4"] = Field(default="1", description="306-C6.")
    first_name: str = Field(..., description="Given name.")
    last_name: str = Field(..., description="Family name.")
    date_of_birth: str = Field(..., description="DOB, transmitted CCYYMMDD.")
    gender: Literal["M", "F", "U"] = Field(default="U", description="Gender.")
    group_id: str = Field(..., description="Group routing value.")
    plan_id: str = Field(..., description="Coverage plan.")
    bin: str = Field(..., description="Card BIN.")
    pcn: str = Field(..., description="Card PCN.")
    coverage_effective_date: str = Field(..., description="Eligibility start.")
    coverage_termination_date: str = Field(..., description="Eligibility end.")
    lics_level: Optional[Literal["1", "2", "3", "4"]] = Field(default=None, description="LICS level 1-4 or null.")
    dual_eligible: bool = Field(default=False, description="Medicare/Medicaid dual status.")
    hospice: bool = Field(default=False, description="Hospice benefit-exclusion gate.")
    nursing_facility_resident: bool = Field(default=False, description="Nursing-facility gate.")
    medicare_beneficiary_id: Optional[str] = Field(default=None, description="11-char MBI.")
    other_insurance: List[OtherInsurance] = Field(default_factory=list, description="COB records.")
    mail_order_eligible: bool = Field(default=False, description="Mail channel eligibility.")
    maintenance_90_day_eligible: bool = Field(default=False, description="90-day supply eligibility.")
    state: str = Field(default="", description="Residence state.")
    zip: str = Field(default="", description="Residence ZIP.")
    status: Literal["active", "terminated", "suspended"] = Field(default="active", description="Member status.")


class FillHistory(BaseModel):
    """One historical fill used for refill-too-soon and duplicate edits."""

    prescription_reference_number: str = Field(..., description="Rx reference number.")
    pharmacy_id: str = Field(..., description="Dispensing pharmacy.")
    last_fill_date: str = Field(..., description="Fill date (ISO).")
    last_days_supply: int = Field(..., ge=0, description="Days supply dispensed.")
    last_quantity: float = Field(..., ge=0, description="Quantity dispensed.")
    fill_number: int = Field(..., ge=0, description="Fill number.")
    last_ndc_11: str = Field(..., description="NDC dispensed.")


class MemberAccumulator(BaseModel):
    """Per member / person / plan-year benefit position."""

    accumulator_id: str = Field(..., description="Accumulator primary key.")
    member_id: str = Field(..., description="Member id.")
    person_code: str = Field(..., description="Person code.")
    plan_id: str = Field(..., description="Plan id.")
    plan_year: int = Field(..., ge=2024, le=2026, description="Plan year.")
    current_phase: Literal["deductible", "initial_coverage", "coverage_gap", "catastrophic"] = Field(
        default="deductible", description="Phase reached.")
    deductible_applied: float = Field(default=0.0, ge=0, description="Deductible dollars satisfied YTD.")
    deductible_remaining: float = Field(default=0.0, ge=0, description="Deductible dollars remaining.")
    troop_applied: float = Field(default=0.0, ge=0, description="True out-of-pocket accumulated.")
    out_of_pocket_threshold: float = Field(default=0.0, ge=0, description="TrOOP cap in effect.")
    out_of_pocket_remaining: float = Field(default=0.0, ge=0, description="Threshold minus TrOOP applied.")
    catastrophic_effective_date: Optional[str] = Field(default=None, description="Date the cap was reached.")
    total_drug_cost_ytd: float = Field(default=0.0, ge=0, description="Total drug cost YTD.")
    plan_paid_ytd: float = Field(default=0.0, ge=0, description="Plan-paid dollars YTD.")
    lics_level_in_effect: Optional[Literal["1", "2", "3", "4"]] = Field(default=None,
                                                                        description="LICS level in effect.")
    last_fill_history: List[FillHistory] = Field(default_factory=list, description="Recent fills.")
    last_claim_date: Optional[str] = Field(default=None, description="Most recent paid claim date.")
    pde_reported_through: Optional[str] = Field(default=None, description="PDE coverage watermark.")


class Pharmacy(BaseModel):
    """Network counterparty whose contract terms determine whether and how a claim pays."""

    pharmacy_id: str = Field(..., description="7-char NCPDP provider id.")
    npi: str = Field(..., description="10-digit NPI.")
    service_provider_id_qualifier: Literal["01", "02"] = Field(default="01", description="202-B2.")
    store_name: str = Field(..., description="Store display name.")
    chain_name: str = Field(default="", description="Chain name.")
    chain_code: str = Field(default="", description="Chain code.")
    pharmacy_type: Literal["retail", "chain", "mail", "specialty", "long_term_care", "home_infusion",
                           "indian_health_service", "federal"] = Field(..., description="Pharmacy type.")
    address: str = Field(default="", description="Street address.")
    city: str = Field(default="", description="City.")
    state: str = Field(default="", description="State.")
    zip: str = Field(default="", description="ZIP.")
    network_status: Literal["in_network", "out_of_network", "terminated"] = Field(
        ..., description="Network status; non-network rejects 40.")
    contract_effective_date: str = Field(..., description="Contract start.")
    contract_termination_date: str = Field(..., description="Contract end.")
    cost_basis_type: Literal["awp_discount", "nadac", "wac_acquisition", "mac"] = Field(
        ..., description="Cost basis type driving 423-DN.")
    cost_basis_percent: float = Field(default=0.0, ge=0, description="Discount from the basis.")
    dispensing_fee: float = Field(default=1.25, ge=0, description="Standard contracted dispensing fee.")
    generic_dispensing_fee: float = Field(default=1.50, ge=0, description="Generic dispensing fee.")
    specialty_dispensing_fee: float = Field(default=3.00, ge=0, description="Specialty dispensing fee.")
    ninety_day_dispensing_fee: float = Field(default=2.00, ge=0, description="90-day dispensing fee.")
    usual_and_customary_pricing: bool = Field(default=True, description="Payment capped by submitted U&C.")
    specialty_accredited: bool = Field(default=False, description="URAC/ACHC specialty accreditation.")
    contract_340b: bool = Field(default=False, description="340B contract pharmacy flag.")
    credentialing_expires_on: str = Field(..., description="Credentialing expiry.")
    status: Literal["active", "suspended", "terminated"] = Field(default="active", description="Pharmacy status.")


class Prescriber(BaseModel):
    """Ordering counterparty validated inside adjudication."""

    prescriber_id: str = Field(..., description="NPI or DEA value (411-DB).")
    prescriber_id_qualifier: Literal["01", "08", "12"] = Field(default="01", description="466-EZ.")
    npi: Optional[str] = Field(default=None, description="NPI when present.")
    dea_number: Optional[str] = Field(default=None, description="DEA number when present.")
    state_license_number: Optional[str] = Field(default=None, description="State license when present.")
    license_state: Optional[str] = Field(default=None, description="State of licensure.")
    first_name: str = Field(default="", description="Given name.")
    last_name: str = Field(default="", description="Family name.")
    credential: str = Field(default="", description="e.g. MD, NP.")
    specialty: str = Field(default="", description="Practice specialty.")
    practice_name: str = Field(default="", description="Practice name.")
    address: str = Field(default="", description="Street address.")
    city: str = Field(default="", description="City.")
    state: str = Field(default="", description="State.")
    zip: str = Field(default="", description="ZIP.")
    phone: str = Field(default="", description="Contact phone.")
    in_network: bool = Field(default=True, description="Network participation.")
    controlled_substance_authorized: bool = Field(default=False, description="Required for schedule II-V claims.")
    epcs_enabled: bool = Field(default=False, description="Electronic prescribing enabled.")
    status: Literal["active", "inactive"] = Field(default="active", description="Prescriber status.")


class DurPss(BaseModel):
    """One DUR/PPS conflict entry carried on a claim."""

    reason_for_service_code: str = Field(..., description="439-E4 reason for service.")
    professional_service_code: str = Field(..., description="440-E5 professional service code.")
    result_of_service_code: str = Field(..., description="441-E6 result of service.")


class OtherPayer(BaseModel):
    """One COB segment on a claim."""

    other_payer_id: str = Field(..., description="Other payer identifier.")
    other_payer_id_qualifier: str = Field(default="01", description="Other payer id qualifier.")
    benefit_type: str = Field(default="", description="Benefit type.")
    amount_paid: float = Field(default=0.0, ge=0, description="Amount paid by the other payer in dollars.")


class RejectCode(BaseModel):
    """A reject code with its reference-data description."""

    code: str = Field(..., description="Reject code.")
    description: str = Field(..., description="Reject description.")


class AdditionalMessageInformation(BaseModel):
    """A 504-F4 / 526-FQ message pair surfaced to the pharmacy."""

    reason_code: str = Field(..., description="504-F4 reason-for-service code.")
    messages: List[str] = Field(default_factory=list, description="526-FQ additional message text.")


class PdeLink(BaseModel):
    """PDE linkage echoed on a claim."""

    pde_id: str = Field(..., description="Linked PDE id.")
    submitted_at: Optional[str] = Field(default=None, description="Submission timestamp.")
    cms_status: Literal["pending", "accepted", "rejected"] = Field(default="pending", description="CMS status.")
    due_date: str = Field(..., description="Submission due date.")
    adjustment_of_pde_id: Optional[str] = Field(default=None, description="PDE this record adjusts.")


class ReversalRecord(BaseModel):
    """B2 reversal detail."""

    reversal_id: str = Field(..., description="Reversal id.")
    original_claim_id: str = Field(..., description="Claim reversed.")
    reversal_date: str = Field(..., description="Reversal effective date.")
    reversal_reason: Optional[str] = Field(default=None, description="Free-text reason.")
    status: str = Field(default="completed", description="Reversal status.")


class AccumulatorSnapshot(BaseModel):
    """Accumulator position captured on a claim response."""

    current_phase: str = Field(..., description="Phase after the claim.")
    deductible_applied: float = Field(..., description="Deductible applied YTD.")
    deductible_remaining: float = Field(..., description="Deductible remaining.")
    troop_applied: float = Field(..., description="TrOOP applied.")
    out_of_pocket_threshold: float = Field(..., description="TrOOP threshold.")
    out_of_pocket_remaining: float = Field(..., description="TrOOP remaining.")
    total_drug_cost_ytd: float = Field(..., description="Total drug cost YTD.")
    plan_paid_ytd: float = Field(..., description="Plan paid YTD.")
    catastrophic_effective_date: Optional[str] = Field(default=None, description="Catastrophic effective date.")


class Claim(BaseModel):
    """Central NCPDP D.0 transaction state machine."""

    claim_id: str = Field(..., description="Claim primary key.")
    transaction_code: str = Field(default="B1", description="B1 billing | B2 reversal | ...")
    version_release: str = Field(default="D0", description="Always D0.")
    transaction_count: int = Field(default=1, ge=1, description="Transactions in the transmission.")
    bin: str = Field(default="", description="Submitted BIN (101-A1).")
    pcn: str = Field(default="", description="Submitted PCN (104-A4).")
    plan_id: Optional[str] = Field(default=None, description="Resolved plan id.")
    member_id: str = Field(default="", description="Cardholder ID (312-CC).")
    person_code: str = Field(default="01", description="Family member index (313-CD).")
    relationship_code: str = Field(default="1", description="306-C6.")
    date_of_birth: str = Field(default="", description="DOB.")
    group_id: str = Field(default="", description="Group (301-C1).")
    service_provider_id: str = Field(default="", description="201-B1 pharmacy identifier.")
    service_provider_id_qualifier: str = Field(default="01", description="202-B2.")
    pharmacy_id: str = Field(default="", description="Resolved pharmacy.")
    prescriber_id: str = Field(default="", description="411-DB.")
    prescriber_id_qualifier: str = Field(default="01", description="466-EZ.")
    date_of_service: str = Field(default="", description="401-D1 service date.")
    date_prescription_written: Optional[str] = Field(default=None, description="414-DE.")
    prescription_reference_number: str = Field(default="", description="402-D2.")
    fill_number: int = Field(default=0, ge=0, description="403-D3.")
    product_service_id: str = Field(default="", description="407-D7 NDC-11.")
    product_service_id_qualifier: str = Field(default="03", description="436-E1.")
    quantity_dispensed: float = Field(default=0.0, ge=0, description="442-E7.")
    days_supply: int = Field(default=0, ge=0, description="405-D5.")
    quantity_prescribed: Optional[float] = Field(default=None, ge=0, description="460-ET.")
    compound_code: Optional[str] = Field(default=None, description="406-D6.")
    dispense_as_written: Optional[int] = Field(default=None, ge=0, le=9, description="408-D8 DAW.")
    prescription_origin_code: Optional[str] = Field(default=None, description="419-DJ.")
    submission_clarification_codes: List[str] = Field(default_factory=list, description="420-DK, up to 4.")
    ingredient_cost_submitted: Optional[str] = Field(default=None, description="409-D9 wire amount.")
    dispensing_fee_submitted: Optional[str] = Field(default=None, description="412-DC wire amount.")
    usual_and_customary_charge_submitted: Optional[str] = Field(default=None, description="426-DQ wire amount.")
    gross_amount_due_submitted: Optional[str] = Field(default=None, description="430-DU wire amount.")
    patient_paid_amount_submitted: Optional[str] = Field(default=None, description="433-DX wire amount.")
    other_payers: List[OtherPayer] = Field(default_factory=list, description="COB segments.")
    dur_pss: List[DurPss] = Field(default_factory=list, description="Up to 3 DUR/PPS entries.")
    authorization_number_submitted: Optional[str] = Field(default=None, description="503-F3 quoted.")
    received_at: str = Field(default="", description="Receipt timestamp.")
    adjudicated_at: Optional[str] = Field(default=None, description="Adjudication timestamp.")
    adjudication_status: Literal["received", "paid", "rejected", "duplicate", "captured", "approved",
                                 "reversed", "cancelled"] = Field(default="received",
                                                                   description="Claim lifecycle status.")
    transaction_response_status: Optional[Literal["P", "R", "D", "A", "C"]] = Field(
        default=None, description="112-AN response status.")
    reject_count: str = Field(default="0", description="510-FA.")
    reject_codes: List[RejectCode] = Field(default_factory=list, description="511-FB ... 514-FE.")
    pricing_response: Dict[str, str] = Field(default_factory=dict, description="NCPDP pricing response block.")
    amounts: Dict[str, float] = Field(default_factory=dict, description="Decoded pricing amounts.")
    coverage_phase_applied: Optional[str] = Field(default=None, description="Phase used for the cost share.")
    member_accumulator_after: Optional[AccumulatorSnapshot] = Field(default=None,
                                                                    description="Accumulator snapshot after payment.")
    additional_message_information: List[AdditionalMessageInformation] = Field(
        default_factory=list, description="504-F4 / 526-FQ message pairs.")
    authorization_number_returned: Optional[str] = Field(default=None, description="503-F3 returned.")
    reversal: Optional[ReversalRecord] = Field(default=None, description="B2 reversal detail.")
    original_claim_id: Optional[str] = Field(default=None, description="Set on a B2 reversal.")
    resubmission_of_claim_id: Optional[str] = Field(default=None, description="Set on a corrected B1.")
    resolution_of_reject_code: Optional[str] = Field(default=None, description="Reject code resolved.")
    duplicate_of_claim_id: Optional[str] = Field(default=None, description="Original claim for a duplicate.")
    pde: Optional[PdeLink] = Field(default=None, description="Linked PDE.")


class PriorAuthorization(BaseModel):
    """Drug prior-authorization / step-therapy / quantity-limit ledger record."""

    pa_id: str = Field(..., description="PA primary key.")
    authorization_number: Optional[str] = Field(default=None, description="503-F3 value issued on approval.")
    member_id: str = Field(..., description="Requesting member.")
    person_code: str = Field(..., description="Family member index.")
    plan_id: str = Field(..., description="Plan whose clock set applies.")
    ndc_11: str = Field(..., description="Drug requested.")
    pa_type: Literal["prior_authorization", "step_therapy", "quantity_limit", "formulary_exception",
                     "tiering_exception", "non_formulary"] = Field(..., description="PA type.")
    request_source: Literal["prescriber", "pharmacy", "member"] = Field(..., description="Request source.")
    prescriber_id: str = Field(..., description="Requesting prescriber.")
    prescriber_id_qualifier: str = Field(default="01", description="Prescriber id qualifier.")
    request_date: str = Field(..., description="Basis date for the decision clock.")
    requested_quantity: float = Field(..., ge=0, description="Quantity asked for.")
    requested_days_supply: int = Field(..., ge=0, description="Days supply asked for.")
    requested_fills: int = Field(..., ge=0, description="Fills asked for.")
    expedited: bool = Field(default=False, description="Expedited handling (72 hours).")
    step_therapy_tried: List[str] = Field(default_factory=list, description="Alternatives already tried.")
    diagnosis_codes: List[str] = Field(default_factory=list, description="Supporting diagnoses.")
    clinical_information: str = Field(default="", description="Free-text clinical justification.")
    supporting_documentation_received: bool = Field(default=False, description="Documentation status.")
    status: Literal["submitted", "pended", "approved", "denied", "expired", "cancelled"] = Field(
        default="submitted", description="PA status.")
    criteria_met: List[str] = Field(default_factory=list, description="Criteria satisfied at decision.")
    approved_quantity: Optional[float] = Field(default=None, ge=0, description="Authorized quantity.")
    approved_days_supply: Optional[int] = Field(default=None, ge=0, description="Authorized days supply.")
    approved_fills: Optional[int] = Field(default=None, ge=0, description="Authorized fill count.")
    fills_used: int = Field(default=0, ge=0, description="Fills consumed by paid claims.")
    effective_date: Optional[str] = Field(default=None, description="Authorization start.")
    expiration_date: Optional[str] = Field(default=None, description="Authorization end.")
    decision_due_date: str = Field(..., description="Decision deadline.")
    decision_date: Optional[str] = Field(default=None, description="Date decided.")
    reviewer_id: Optional[str] = Field(default=None, description="Reviewer identity.")
    denial_reason_code: Optional[str] = Field(default=None, description="Reference denial reason.")
    denial_notice_sent_date: Optional[str] = Field(default=None, description="Notice obligation on denial.")
    appeal: Optional[Dict[str, Union[int, str]]] = Field(default=None, description="Appeal linkage.")


class CoverageDetermination(BaseModel):
    """Part D coverage-determination / exception / appeal / grievance ledger record."""

    coverage_determination_id: str = Field(..., description="Determination primary key.")
    request_type: Literal["coverage_determination", "exception", "formulary_exception", "tiering_exception",
                          "redetermination", "reconsideration", "grievance"] = Field(
        ..., description="Request type.")
    level: int = Field(..., ge=1, le=3, description="1 plan | 2 redetermination | 3 IRE reconsideration.")
    member_id: str = Field(..., description="Requesting member.")
    person_code: str = Field(..., description="Family member index.")
    plan_id: str = Field(..., description="Plan whose clocks apply.")
    contract_id: Optional[str] = Field(default=None, description="CMS Part D contract.")
    ndc_11: str = Field(..., description="Drug in dispute.")
    related_pa_id: Optional[str] = Field(default=None, description="Prior authorization concerned.")
    received_date: str = Field(..., description="Clock basis date.")
    received_via: Literal["oral", "written", "portal", "fax"] = Field(..., description="Intake channel.")
    expedited: bool = Field(default=False, description="Expedited request flag.")
    expedited_supported: bool = Field(default=False, description="Whether the expedited clock is honored.")
    prescriber_support_statement_received: bool = Field(default=False, description="Support statement status.")
    supporting_information: str = Field(default="", description="Narrative support.")
    status: Literal["received", "pended", "approved", "denied", "partially_approved", "withdrawn",
                    "dismissed"] = Field(default="received", description="Determination status.")
    decision_due_date: str = Field(..., description="Decision deadline.")
    extension_used: bool = Field(default=False, description="Whether the clock was extended.")
    extension_due_date: Optional[str] = Field(default=None, description="Extended deadline.")
    decision_date: Optional[str] = Field(default=None, description="Date decided.")
    decision: Optional[str] = Field(default=None, description="Decision outcome.")
    denial_reason: Optional[str] = Field(default=None, description="Denial reason.")
    notice_type: Optional[str] = Field(default=None, description="Notice issued.")
    notice_sent_date: Optional[str] = Field(default=None, description="Notice dispatch date.")
    notice_delivery_method: Optional[str] = Field(default=None, description="Delivery channel.")
    reviewer_id: Optional[str] = Field(default=None, description="Reviewer identity.")
    appealed_to_level: Optional[int] = Field(default=None, description="Level appealed to, if any.")
    closed_date: Optional[str] = Field(default=None, description="Date closed.")
    filing_party: Optional[str] = Field(default=None, description="Who filed a redetermination.")
    rationale: Optional[str] = Field(default=None, description="Grounds recorded on filing.")


class PdeRecord(BaseModel):
    """Per-claim Part D prescription drug event."""

    pde_id: str = Field(..., description="PDE primary key.")
    claim_id: str = Field(..., description="Source paid claim.")
    member_id: str = Field(..., description="Member id.")
    person_code: str = Field(..., description="Person code.")
    contract_id: str = Field(..., description="CMS contract reported under.")
    pbp_code: str = Field(..., description="CMS PBP code.")
    plan_year: int = Field(..., ge=2024, le=2026, description="Plan year.")
    pde_date: str = Field(..., description="Date of service / PDE date.")
    ndc_11: str = Field(..., description="Drug NDC.")
    quantity_dispensed: float = Field(..., ge=0, description="Quantity dispensed.")
    days_supply: int = Field(..., ge=0, description="Days supply.")
    dispensing_status_code: Literal["00", "P", "O"] = Field(default="00", description="Dispensing status.")
    drug_coverage_status_code: str = Field(default="01", description="CMS coverage status code.")
    ingredient_cost_paid: float = Field(..., description="Ingredient cost paid.")
    dispensing_fee_paid: float = Field(..., description="Dispensing fee paid.")
    total_amount_paid: float = Field(..., description="Total paid by the plan.")
    patient_pay_amount: float = Field(..., description="Member cost share.")
    low_income_cost_share_level: Optional[str] = Field(default=None, description="LICS level in effect.")
    manufacturer_discount_amount: float = Field(default=0.0, description="Brand manufacturer discount.")
    gross_drug_cost_above_oop_threshold: bool = Field(default=False, description="Gross cost above OOP threshold.")
    troop_basis_reported: float = Field(default=0.0, description="TrOOP basis reported.")
    prescriber_id: str = Field(..., description="Prescriber.")
    prescriber_id_qualifier: str = Field(..., description="Prescriber id qualifier.")
    submission_date: Optional[str] = Field(default=None, description="Date submitted to CMS.")
    submission_batch_id: Optional[str] = Field(default=None, description="Batch submitted in.")
    due_date: str = Field(..., description="Adjudication date + 7 calendar days.")
    cms_status: Literal["pending", "accepted", "rejected"] = Field(default="pending", description="CMS status.")
    cms_error_text: Optional[str] = Field(default=None, description="CMS rejection text.")
    reversal_of_pde_id: Optional[str] = Field(default=None, description="PDE this record reverses.")
    reversed: bool = Field(default=False, description="Whether this PDE was reversed.")
    late_submission: bool = Field(default=False, description="Whether submission missed the 7-day window.")


class PharmacyRemittance(BaseModel):
    """Periodic payment advice for one pharmacy."""

    remittance_id: str = Field(..., description="Remittance primary key.")
    pharmacy_id: str = Field(..., description="Payee pharmacy.")
    period_start: str = Field(..., description="Inclusive period start.")
    period_end: str = Field(..., description="Inclusive period end.")
    claims_paid_count: int = Field(default=0, ge=0, description="Paid claims included.")
    ingredient_cost_total: float = Field(default=0.0, description="Ingredient cost total.")
    dispensing_fee_total: float = Field(default=0.0, description="Dispensing fee total.")
    incentive_total: float = Field(default=0.0, description="Generic incentive total.")
    gross_paid: float = Field(default=0.0, description="Gross paid before concessions.")
    price_concession_reduction: float = Field(default=0.0, description="Concession carried from reconciliation.")
    net_paid: float = Field(default=0.0, description="Gross paid minus concession reduction.")
    claim_ids: List[str] = Field(default_factory=list, description="Sample of included claim ids.")
    payment_method: Optional[Literal["eft", "check", "ncpdp_batch"]] = Field(default=None,
                                                                             description="Payment method.")
    payment_date: Optional[str] = Field(default=None, description="Settlement date.")
    payment_reference: Optional[str] = Field(default=None, description="Payment trace reference.")
    status: Literal["draft", "approved", "paid"] = Field(default="draft", description="Remittance status.")


class PriceConcessionReconciliation(BaseModel):
    """Quarterly POS vs retrospective pharmacy price-concession statement."""

    reconciliation_id: str = Field(..., description="Reconciliation primary key.")
    pharmacy_id: str = Field(..., description="Pharmacy reconciled.")
    plan_id: str = Field(..., description="Plan reconciled.")
    quarter: str = Field(..., description="Quarter, e.g. 2025-Q1.")
    period_start: str = Field(..., description="Quarter start.")
    period_end: str = Field(..., description="Quarter end.")
    pos_concessions_reflected: float = Field(default=0.0, description="Concessions reflected at POS.")
    retrospective_concessions: float = Field(default=0.0, description="Concessions still to recover.")
    total_concessions: float = Field(default=0.0, description="Sum of POS and retrospective concessions.")
    claims_count: int = Field(default=0, ge=0, description="Claims in scope.")
    total_ingredient_cost: float = Field(default=0.0, description="Ingredient cost in scope.")
    total_dispensing_fee: float = Field(default=0.0, description="Dispensing fees in scope.")
    amount_due_to_plan: float = Field(default=0.0, description="Net owed to the plan.")
    amount_due_to_pharmacy: float = Field(default=0.0, description="Net owed to the pharmacy.")
    reconciliation_due_date: str = Field(..., description="Quarter close + 30 calendar days.")
    status: Literal["draft", "finalized", "paid", "disputed"] = Field(default="draft",
                                                                      description="Reconciliation status.")
    remittance_id: Optional[str] = Field(default=None, description="Remittance that settled this statement.")


class DeskEvent(BaseModel):
    """Append-only audit event."""

    event_id: str = Field(..., description="Event primary key.")
    event_type: str = Field(..., description="Dotted event name.")
    subject_type: str = Field(..., description="Entity type the event concerns.")
    subject_id: str = Field(..., description="Identifier of the subject record.")
    occurred_at: str = Field(..., description="Timestamp derived from the desk clock.")
    actor: str = Field(..., description="Actor that caused the event.")
    payload: Dict[str, Union[str, int, float, bool, None]] = Field(default_factory=dict,
                                                                   description="Event-specific detail.")


# --------------------------------------------------------------------------------------
# seed fixture
# --------------------------------------------------------------------------------------
def _partd_tier_rules() -> List[TierRule]:
    return [
        TierRule(tier=1, tier_name="generic", member_cost_type="copay",
                 cost_share_by_phase=CostShareByPhase(initial_coverage=10.0),
                 deductible_applies=False, days_supply_limit=30, quantity_limit_required=False),
        TierRule(tier=2, tier_name="preferred brand", member_cost_type="copay",
                 cost_share_by_phase=CostShareByPhase(initial_coverage=35.0),
                 deductible_applies=False, days_supply_limit=30, quantity_limit_required=False),
        TierRule(tier=3, tier_name="non-preferred brand", member_cost_type="copay",
                 cost_share_by_phase=CostShareByPhase(initial_coverage=60.0),
                 deductible_applies=True, days_supply_limit=30, quantity_limit_required=False),
        TierRule(tier=4, tier_name="preferred specialty", member_cost_type="coinsurance_percent",
                 cost_share_by_phase=CostShareByPhase(initial_coverage=25.0),
                 deductible_applies=True, days_supply_limit=30, quantity_limit_required=True),
        TierRule(tier=5, tier_name="non-preferred specialty", member_cost_type="coinsurance_percent",
                 cost_share_by_phase=CostShareByPhase(initial_coverage=25.0),
                 deductible_applies=True, days_supply_limit=30, quantity_limit_required=True),
    ]


def _partd_phase_rules(deductible: float, threshold: float) -> List[CoveragePhaseRule]:
    return [
        CoveragePhaseRule(phase="deductible", sequence=1, enters_when_out_of_pocket_reaches=0.0,
                          applies_to_tiers=[1, 2, 3, 4, 5]),
        CoveragePhaseRule(phase="initial_coverage", sequence=2,
                          enters_when_out_of_pocket_reaches=deductible, applies_to_tiers=[1, 2, 3, 4, 5]),
        CoveragePhaseRule(phase="catastrophic", sequence=3,
                          enters_when_out_of_pocket_reaches=threshold, applies_to_tiers=[1, 2, 3, 4, 5]),
    ]


def _lics_rules() -> List[LicsRule]:
    return [
        LicsRule(level=1, deductible=0.0, generic_copay=1.00, brand_copay=3.30,
                 catastrophic_member_cost_share=0.0),
        LicsRule(level=2, deductible=0.0, generic_copay=1.55, brand_copay=4.15,
                 catastrophic_member_cost_share=0.0),
        LicsRule(level=3, deductible=0.0, generic_copay=3.10, brand_copay=8.30,
                 catastrophic_member_cost_share=0.0),
        LicsRule(level=4, deductible=0.0, generic_copay=3.50, brand_copay=8.30,
                 catastrophic_member_cost_share=0.0),
    ]


def _seed_benefit_designs() -> Dict[str, BenefitDesign]:
    designs = [
        BenefitDesign(
            benefit_design_id="BD-MEDD-2025", plan_id="PLN-MEDD-0001", plan_year=2025,
            model="defined_standard_partd_2025", deductible_amount=590.00,
            out_of_pocket_threshold=2000.00, catastrophic_member_cost_share=0.00,
            brand_manufacturer_discount_percent=10.0,
            phase_rules=_partd_phase_rules(590.00, 2000.00), tier_rules=_partd_tier_rules(),
            prior_authorization_required_tiers=[4, 5], step_therapy_required=True,
            lics_cost_sharing=_lics_rules(), effective_date="2025-01-01",
            termination_date="2025-12-31"),
        BenefitDesign(
            benefit_design_id="BD-COMM-2025", plan_id="PLN-COMM-0001", plan_year=2025,
            model="commercial_deductible_copay", deductible_amount=250.00,
            out_of_pocket_threshold=5000.00, catastrophic_member_cost_share=0.00,
            brand_manufacturer_discount_percent=0.0,
            phase_rules=_partd_phase_rules(250.00, 5000.00), tier_rules=_partd_tier_rules(),
            prior_authorization_required_tiers=[4, 5], step_therapy_required=True,
            lics_cost_sharing=[], effective_date="2025-01-01", termination_date="2025-12-31"),
    ]
    return {design.benefit_design_id: design for design in designs}


def _seed_plans() -> Dict[str, Plan]:
    plans = [
        Plan(plan_id="PLN-MEDD-0001", plan_name="NorthbridgeRx Standard PDP 2025",
             plan_type="medicare_part_d", group_id="GRP-4410", bin="610014", pcn="PBMMEDD",
             plan_year=2025, contract_id="S5601", pbp_code="000", benefit_design_id="BD-MEDD-2025",
             effective_date="2025-01-01", termination_date="2025-12-31",
             retail_days_supply_limit=30, mail_order_days_supply_limit=90,
             refill_too_soon_percent=80.0, duplicate_edit_same_day_only=True,
             other_insurance_required=True, pde_reporting_enabled=True, status="active"),
        Plan(plan_id="PLN-COMM-0001", plan_name="NorthbridgeRx Commercial Copay 2025",
             plan_type="commercial", group_id="GRP-7788", bin="610014", pcn="PBMADJ01",
             plan_year=2025, contract_id=None, pbp_code=None, benefit_design_id="BD-COMM-2025",
             effective_date="2025-01-01", termination_date="2025-12-31",
             retail_days_supply_limit=30, mail_order_days_supply_limit=90,
             refill_too_soon_percent=80.0, duplicate_edit_same_day_only=True,
             other_insurance_required=False, pde_reporting_enabled=False, status="active"),
    ]
    return {plan.plan_id: plan for plan in plans}


def _seed_formulary() -> Dict[str, FormularyEntry]:
    specs = [
        ("FE-00091", "BD-MEDD-2025", "00093314098", "00093-3140", "Teva",
         "Amlodipine 10 mg tablet", "amlodipine besylate", None, False, 1, "generic", None,
         False, False, [], 30.0, "EA", 30, 30, False, True, None, "covered"),
        ("FE-00092", "BD-MEDD-2025", "00071015523", "00071-0155", "Pfizer",
         "Lipitor 20 mg tablet", "atorvastatin calcium", "Lipitor", True, 2, "brand", None,
         False, False, [], 30.0, "EA", 30, 30, False, True, None, "covered"),
        ("FE-00093", "BD-MEDD-2025", "00074371701", "00074-3717", "AbbVie",
         "Humira 40 mg/0.4 mL pen", "adalimumab", "Humira", True, 4, "specialty", None,
         True, True, ["00071015523"], 2.0, "EA", 28, 28, True, True, None, "covered"),
        ("FE-00094", "BD-MEDD-2025", "00054419025", "00054-4190", "Roxane",
         "Oxycodone HCl 5 mg tablet", "oxycodone hydrochloride", None, False, 2, "generic", None,
         False, False, [], 120.0, "EA", 30, 30, False, False, "II", "covered"),
        ("FE-00095", "BD-MEDD-2025", "00049349031", "00049-3490", "Pfizer",
         "Sertraline 50 mg tablet", "sertraline hydrochloride", None, False, 1, "generic",
         "antidepressant", False, False, [], 30.0, "EA", 30, 30, False, True, None, "covered"),
        ("FE-00096", "BD-MEDD-2025", "00378161205", "00378-1612", "Mylan",
         "Sildenafil 100 mg tablet", "sildenafil citrate", None, False, 3, "generic", None,
         True, False, [], 10.0, "EA", 30, 30, False, False, None, "part_d_excluded"),
        ("FE-00101", "BD-COMM-2025", "00093314098", "00093-3140", "Teva",
         "Amlodipine 10 mg tablet", "amlodipine besylate", None, False, 1, "generic", None,
         False, False, [], 30.0, "EA", 30, 30, False, True, None, "covered"),
        ("FE-00102", "BD-COMM-2025", "00071015523", "00071-0155", "Pfizer",
         "Lipitor 20 mg tablet", "atorvastatin calcium", "Lipitor", True, 2, "brand", None,
         False, False, [], 30.0, "EA", 30, 30, False, True, None, "covered"),
        ("FE-00103", "BD-COMM-2025", "00049349031", "00049-3490", "Pfizer",
         "Sertraline 50 mg tablet", "sertraline hydrochloride", None, False, 1, "generic",
         "antidepressant", False, False, [], 30.0, "EA", 30, 30, False, True, None, "covered"),
    ]
    entries: Dict[str, FormularyEntry] = {}
    for (fid, design, ndc11, ndc10, labeler, drug_name, generic_name, brand_name, is_brand, tier,
         drug_type, protected, pa_req, step_req, alts, qty, unit, per_days, ds_limit, spec_req,
         maintenance, schedule, coverage) in specs:
        entries[fid] = FormularyEntry(
            formulary_entry_id=fid, benefit_design_id=design, ndc_11=ndc11, ndc_10=ndc10,
            labeler=labeler, drug_name=drug_name, generic_name=generic_name, brand_name=brand_name,
            is_brand=is_brand, tier=tier, drug_type=drug_type, protected_class=protected,
            prior_authorization_required=pa_req, step_therapy_required=step_req,
            step_therapy_alternatives=list(alts), quantity_limit=qty, quantity_limit_unit=unit,
            quantity_limit_per_days=per_days, days_supply_limit=ds_limit,
            specialty_pharmacy_required=spec_req, maintenance_drug=maintenance,
            controlled_schedule=schedule, coverage_status=coverage,
            effective_date="2025-01-01", termination_date="2025-12-31")
    return entries


def _seed_members() -> Dict[str, Member]:
    members = [
        Member(member_id="C4410001234", person_code="01", relationship_code="1", first_name="Dana",
               last_name="Whitfield", date_of_birth="19560214", gender="F", group_id="GRP-4410",
               plan_id="PLN-MEDD-0001", bin="610014", pcn="PBMMEDD",
               coverage_effective_date="2025-01-01", coverage_termination_date="2025-12-31",
               lics_level=None, dual_eligible=False, hospice=False, nursing_facility_resident=False,
               medicare_beneficiary_id="1EG4-TE5-MK73",
               other_insurance=[OtherInsurance(payer_id="PARTB", payer_name="Medicare Part B",
                                               payer_sequence="secondary", coverage_type="medical",
                                               effective_date="2025-01-01",
                                               termination_date="2025-12-31", cob_required=False)],
               mail_order_eligible=True, maintenance_90_day_eligible=True, state="WA", zip="98101",
               status="active"),
        Member(member_id="C4410001234", person_code="02", relationship_code="2", first_name="Mark",
               last_name="Whitfield", date_of_birth="19581103", gender="M", group_id="GRP-4410",
               plan_id="PLN-MEDD-0001", bin="610014", pcn="PBMMEDD",
               coverage_effective_date="2025-01-01", coverage_termination_date="2025-12-31",
               lics_level="2", dual_eligible=True, hospice=False, nursing_facility_resident=False,
               medicare_beneficiary_id="1EG4-TE5-MK74", other_insurance=[],
               mail_order_eligible=True, maintenance_90_day_eligible=True, state="WA", zip="98101",
               status="active"),
        Member(member_id="M8800112233", person_code="01", relationship_code="1", first_name="Priya",
               last_name="Raman", date_of_birth="19820311", gender="F", group_id="GRP-7788",
               plan_id="PLN-COMM-0001", bin="610014", pcn="PBMADJ01",
               coverage_effective_date="2025-01-01", coverage_termination_date="2025-12-31",
               lics_level=None, dual_eligible=False, hospice=False, nursing_facility_resident=False,
               medicare_beneficiary_id=None, other_insurance=[], mail_order_eligible=True,
               maintenance_90_day_eligible=False, state="OR", zip="97201", status="active"),
    ]
    return {f"{m.member_id}/{m.person_code}": m for m in members}


def _seed_accumulators() -> Dict[str, MemberAccumulator]:
    accumulators = [
        MemberAccumulator(accumulator_id="ACC-2025-C4410001234-01", member_id="C4410001234",
                          person_code="01", plan_id="PLN-MEDD-0001", plan_year=2025,
                          current_phase="initial_coverage", deductible_applied=590.00,
                          deductible_remaining=0.00, troop_applied=742.50,
                          out_of_pocket_threshold=2000.00, out_of_pocket_remaining=1257.50,
                          catastrophic_effective_date=None, total_drug_cost_ytd=3114.80,
                          plan_paid_ytd=2372.30, lics_level_in_effect=None,
                          last_fill_history=[FillHistory(prescription_reference_number="7782110933360",
                                                         pharmacy_id="1234567", last_fill_date="2025-02-14",
                                                         last_days_supply=30, last_quantity=30.0,
                                                         fill_number=2, last_ndc_11="00093314098")],
                          last_claim_date="2025-03-04", pde_reported_through="2025-03-04"),
        MemberAccumulator(accumulator_id="ACC-2025-C4410001234-02", member_id="C4410001234",
                          person_code="02", plan_id="PLN-MEDD-0001", plan_year=2025,
                          current_phase="deductible", deductible_applied=0.00,
                          deductible_remaining=590.00, troop_applied=0.00,
                          out_of_pocket_threshold=2000.00, out_of_pocket_remaining=2000.00,
                          catastrophic_effective_date=None, total_drug_cost_ytd=0.00,
                          plan_paid_ytd=0.00, lics_level_in_effect="2", last_fill_history=[],
                          last_claim_date=None, pde_reported_through=None),
        MemberAccumulator(accumulator_id="ACC-2025-M8800112233-01", member_id="M8800112233",
                          person_code="01", plan_id="PLN-COMM-0001", plan_year=2025,
                          current_phase="deductible", deductible_applied=0.00,
                          deductible_remaining=250.00, troop_applied=0.00,
                          out_of_pocket_threshold=5000.00, out_of_pocket_remaining=5000.00,
                          catastrophic_effective_date=None, total_drug_cost_ytd=0.00,
                          plan_paid_ytd=0.00, lics_level_in_effect=None, last_fill_history=[],
                          last_claim_date=None, pde_reported_through=None),
    ]
    return {a.accumulator_id: a for a in accumulators}


def _seed_pharmacies() -> Dict[str, Pharmacy]:
    pharmacies = [
        Pharmacy(pharmacy_id="1234567", npi="1234567893", store_name="Bayside Drug #214",
                 chain_name="Bayside", chain_code="AKQ", pharmacy_type="chain", address="214 Harbor Way",
                 city="Seattle", state="WA", zip="98101", network_status="in_network",
                 contract_effective_date="2025-01-01", contract_termination_date="2025-12-31",
                 cost_basis_type="awp_discount", cost_basis_percent=15.0, dispensing_fee=1.25,
                 generic_dispensing_fee=1.50, specialty_dispensing_fee=3.00,
                 ninety_day_dispensing_fee=2.00, usual_and_customary_pricing=True,
                 specialty_accredited=False, contract_340b=False,
                 credentialing_expires_on="2026-03-31", status="active"),
        Pharmacy(pharmacy_id="7654321", npi="1234567894", store_name="NorthbridgeRx Mail Order",
                 chain_name="NorthbridgeRx", chain_code="NBRX", pharmacy_type="mail",
                 address="1 Distribution Way", city="Portland", state="OR", zip="97201",
                 network_status="in_network", contract_effective_date="2025-01-01",
                 contract_termination_date="2025-12-31", cost_basis_type="awp_discount",
                 cost_basis_percent=18.0, dispensing_fee=0.00, generic_dispensing_fee=0.50,
                 specialty_dispensing_fee=2.00, ninety_day_dispensing_fee=1.00,
                 usual_and_customary_pricing=True, specialty_accredited=False, contract_340b=False,
                 credentialing_expires_on="2026-03-31", status="active"),
        Pharmacy(pharmacy_id="2468135", npi="1234567895", store_name="Cascade Specialty Pharmacy",
                 chain_name="Cascade", chain_code="CSCD", pharmacy_type="specialty",
                 address="88 Oncology Plaza", city="Seattle", state="WA", zip="98104",
                 network_status="in_network", contract_effective_date="2025-01-01",
                 contract_termination_date="2025-12-31", cost_basis_type="awp_discount",
                 cost_basis_percent=12.0, dispensing_fee=3.00, generic_dispensing_fee=2.00,
                 specialty_dispensing_fee=3.00, ninety_day_dispensing_fee=2.50,
                 usual_and_customary_pricing=True, specialty_accredited=True, contract_340b=False,
                 credentialing_expires_on="2025-12-31", status="active"),
        Pharmacy(pharmacy_id="4444444", npi="1234567896", store_name="Out-of-Network Drug Mart",
                 chain_name="", chain_code="", pharmacy_type="retail", address="5 Old Road",
                 city="Tacoma", state="WA", zip="98402", network_status="out_of_network",
                 contract_effective_date="2024-01-01", contract_termination_date="2024-12-31",
                 cost_basis_type="awp_discount", cost_basis_percent=10.0, dispensing_fee=1.50,
                 generic_dispensing_fee=1.50, specialty_dispensing_fee=3.00,
                 ninety_day_dispensing_fee=2.00, usual_and_customary_pricing=True,
                 specialty_accredited=False, contract_340b=False,
                 credentialing_expires_on="2025-06-30", status="active"),
    ]
    return {p.pharmacy_id: p for p in pharmacies}


def _seed_prescribers() -> Dict[str, Prescriber]:
    prescribers = [
        Prescriber(prescriber_id="1234567893", prescriber_id_qualifier="01", npi="1234567893",
                   first_name="Alice", last_name="Nguyen", credential="MD", specialty="Internal Medicine",
                   practice_name="Harborview Internal Medicine", address="100 Main St", city="Seattle",
                   state="WA", zip="98101", phone="206-555-0101", in_network=True,
                   controlled_substance_authorized=True, epcs_enabled=True, status="active"),
        Prescriber(prescriber_id="AB1234563", prescriber_id_qualifier="08", dea_number="AB1234563",
                   first_name="Brian", last_name="Okafor", credential="NP", specialty="Pain Management",
                   practice_name="Cascade Pain Center", address="42 Pine Ave", city="Portland",
                   state="OR", zip="97201", phone="503-555-0110", in_network=True,
                   controlled_substance_authorized=True, epcs_enabled=True, status="active"),
        Prescriber(prescriber_id="1987654321", prescriber_id_qualifier="01", npi="1987654321",
                   first_name="Carol", last_name="Reyes", credential="MD", specialty="Dermatology",
                   practice_name="Sunrise Dermatology", address="9 Bay Rd", city="Tacoma",
                   state="WA", zip="98402", phone="253-555-0190", in_network=False,
                   controlled_substance_authorized=False, epcs_enabled=False, status="inactive"),
    ]
    return {p.prescriber_id: p for p in prescribers}


class PharmacyBenefitState(BaseModel):
    """Complete desk state: reference layer, transaction ledgers, ledgers and counters."""

    current_time: str = Field(default="2025-03-10T14:00:00Z",
                              description="Desk clock; every derived date reads from it.")
    desk_profile: DeskProfile = Field(default_factory=DeskProfile, description="Singleton desk configuration.")
    plans: Dict[str, Plan] = Field(default_factory=_seed_plans, description="Plans keyed by plan_id.")
    benefit_designs: Dict[str, BenefitDesign] = Field(default_factory=_seed_benefit_designs,
                                                      description="Benefit designs keyed by design id.")
    formulary_entries: Dict[str, FormularyEntry] = Field(default_factory=_seed_formulary,
                                                         description="Formulary keyed by entry id.")
    members: Dict[str, Member] = Field(default_factory=_seed_members,
                                       description="Members keyed by member_id/person_code.")
    accumulators: Dict[str, MemberAccumulator] = Field(default_factory=_seed_accumulators,
                                                       description="Accumulators keyed by accumulator_id.")
    pharmacies: Dict[str, Pharmacy] = Field(default_factory=_seed_pharmacies,
                                            description="Pharmacies keyed by pharmacy_id.")
    prescribers: Dict[str, Prescriber] = Field(default_factory=_seed_prescribers,
                                               description="Prescribers keyed by prescriber_id.")
    claims: Dict[str, Claim] = Field(default_factory=dict, description="Claims keyed by claim_id.")
    prior_authorizations: Dict[str, PriorAuthorization] = Field(default_factory=dict,
                                                                description="PAs keyed by pa_id.")
    coverage_determinations: Dict[str, CoverageDetermination] = Field(
        default_factory=dict, description="Coverage determinations keyed by id.")
    pde_records: Dict[str, PdeRecord] = Field(default_factory=dict, description="PDEs keyed by pde_id.")
    remittances: Dict[str, PharmacyRemittance] = Field(default_factory=dict,
                                                       description="Remittances keyed by remittance_id.")
    reconciliations: Dict[str, PriceConcessionReconciliation] = Field(
        default_factory=dict, description="Reconciliations keyed by reconciliation_id.")
    events: Dict[str, DeskEvent] = Field(default_factory=dict, description="Append-only event stream.")
    claim_seq: int = Field(default=0, ge=0, description="Claim id counter.")
    pa_seq: int = Field(default=0, ge=0, description="Prior-authorization id counter.")
    cd_seq: int = Field(default=0, ge=0, description="Coverage-determination id counter.")
    pde_seq: int = Field(default=0, ge=0, description="PDE id counter.")
    rem_seq: int = Field(default=0, ge=0, description="Remittance id counter.")
    pcr_seq: int = Field(default=0, ge=0, description="Reconciliation id counter.")
    event_seq: int = Field(default=0, ge=0, description="Event id counter.")
    batch_seq: int = Field(default=0, ge=0, description="PDE batch id counter.")


DATABASE_SCHEMA = [
    PartDContract, ExtensionPolicy, DeskProfile, CostShareByPhase, TierRule, CoveragePhaseRule,
    LicsRule, BenefitDesign, Plan, FormularyEntry, OtherInsurance, Member, FillHistory,
    MemberAccumulator, Pharmacy, Prescriber, DurPss, OtherPayer, RejectCode,
    AdditionalMessageInformation, PdeLink, ReversalRecord, AccumulatorSnapshot, Claim,
    PriorAuthorization, CoverageDetermination, PdeRecord, PharmacyRemittance,
    PriceConcessionReconciliation, DeskEvent, PharmacyBenefitState,
]


# --------------------------------------------------------------------------------------
# authoring hook
# --------------------------------------------------------------------------------------
def _claim_rows(state: dict) -> Dict[str, dict]:
    return state.get("claims") or {}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate authored state changes; pure and non-mutating.

    Raises ValueError for invalid links, conflicting identity copies, incomplete domain
    effects or changed committed history. Counter/clock maintenance is host-owned.
    """
    claims = _claim_rows(after)
    pdes = after.get("pde_records") or {}
    plans = after.get("plans") or {}
    members = after.get("members") or {}
    accumulators = after.get("accumulators") or {}
    pas = after.get("prior_authorizations") or {}

    for key, row in claims.items():
        if row.get("claim_id") and key != row["claim_id"]:
            raise ValueError(f"claims[{key}] stores claim_id {row['claim_id']!r}; "
                             f"expected the row key to equal its claim_id.")
    for key, row in pdes.items():
        if row.get("pde_id") and key != row["pde_id"]:
            raise ValueError(f"pde_records[{key}] stores pde_id {row['pde_id']!r}; expected the same value.")

    for key, row in pdes.items():
        claim_id = row.get("claim_id")
        claim = claims.get(str(claim_id))
        if claim is None:
            raise ValueError(f"pde_records[{key}] references claim {claim_id!r}, which does not exist; "
                             f"add the claim first or drop the PDE.")
        if claim.get("adjudication_status") not in ("paid", "reversed"):
            raise ValueError(f"pde_records[{key}] is linked to claim {claim_id!r} with "
                             f"adjudication_status {claim.get('adjudication_status')!r}; a PDE may only "
                             f"exist for a paid claim.")

    for key, row in claims.items():
        claim_id = row.get("claim_id", key)
        link = row.get("pde")
        if link:
            pde_id = link.get("pde_id")
            if pde_id not in pdes:
                raise ValueError(f"claims[{claim_id}] links PDE {pde_id!r}, which does not exist.")
        plan_id = row.get("plan_id")
        if row.get("adjudication_status") == "paid" and plan_id:
            plan = plans.get(plan_id)
            if plan is None:
                raise ValueError(f"claims[{claim_id}] references plan {plan_id!r}, which does not exist.")
            if plan.get("pde_reporting_enabled") and not link:
                raise ValueError(f"claims[{claim_id}] is paid on PDE-reporting plan {plan_id!r} but has no "
                                 f"linked pde; create exactly one pde_record with due_date "
                                 f"adjudicated_at + 7 calendar days.")
        member_key = f"{row.get('member_id')}/{row.get('person_code')}"
        if row.get("member_id") and member_key not in members:
            raise ValueError(f"claims[{claim_id}] references member {member_key!r}, which does not exist.")

    for key, row in pas.items():
        if row.get("pa_id") and key != row["pa_id"]:
            raise ValueError(f"prior_authorizations[{key}] stores pa_id {row['pa_id']!r}; expected the same value.")
        if row.get("status") == "approved" and not row.get("authorization_number"):
            raise ValueError(f"prior_authorizations[{key}] is approved without an authorization_number; "
                             f"issue the 503-F3 value on approval.")
        if row.get("status") == "denied" and not row.get("denial_reason_code"):
            raise ValueError(f"prior_authorizations[{key}] is denied without a denial_reason_code; supply one "
                             f"from the denial_reason_codes reference table.")

    for key, row in accumulators.items():
        if row.get("accumulator_id") and key != row["accumulator_id"]:
            raise ValueError(f"accumulators[{key}] stores accumulator_id {row['accumulator_id']!r}; expected the same.")
        member_key = f"{row.get('member_id')}/{row.get('person_code')}"
        if member_key not in members:
            raise ValueError(f"accumulators[{key}] references member {member_key!r}, which does not exist.")

    committed_before = {}
    for key, row in _claim_rows(before).items():
        if row.get("adjudication_status") in ("paid", "reversed"):
            committed_before[key] = row
    for key, old in committed_before.items():
        new = claims.get(key)
        if new is None:
            raise ValueError(f"claims[{key}] was committed and has been removed; committed claim history is immutable.")
        if new.get("adjudication_status") in ("paid", "reversed") and old.get("pricing_response") != \
                new.get("pricing_response") and old.get("adjudication_status") == new.get("adjudication_status"):
            raise ValueError(f"claims[{key}] is a committed {new.get('adjudication_status')} claim and its "
                             f"pricing_response cannot be rewritten; reverse it and resubmit instead.")


def advance(state: dict, new_time: str) -> dict:
    """Advance the desk clock; no time-driven effect is applied implicitly."""
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


# --------------------------------------------------------------------------------------
# environment
# --------------------------------------------------------------------------------------
class PharmacyBenefitAdjudicationDesk:
    """NCPDP D.0 pharmacy benefit adjudication desk."""

    def __init__(self, config: dict):
        """Initialise the desk; ALL state lives in self.config."""
        self.config = PharmacyBenefitState(**config)

    # ---------------------------------------------------------------- internal helpers
    def _today(self) -> str:
        return self.config.current_time[:10]

    def _now(self) -> str:
        return self.config.current_time

    def _year(self) -> str:
        return self._today()[:4]

    def _prepare_event(self, event_type: str, subject_type: str, subject_id: str,
                       actor: str, payload: Optional[dict] = None) -> DeskEvent:
        """Build an audit event before any mutation, so a bad payload cannot half-apply it."""
        next_seq = self.config.event_seq + 1
        return DeskEvent(event_id=f"EV-{next_seq:08d}", event_type=event_type,
                         subject_type=subject_type, subject_id=subject_id,
                         occurred_at=self._now(), actor=actor, payload=payload or {})

    def _commit_event(self, event: DeskEvent) -> str:
        """Append a previously prepared event and advance the event counter."""
        self.config.event_seq += 1
        self.config.events[event.event_id] = event
        return event.event_id

    def _add_event(self, event_type: str, subject_type: str, subject_id: str,
                   actor: str, payload: Optional[dict] = None) -> str:
        """Prepare and immediately commit an audit event."""
        return self._commit_event(self._prepare_event(event_type, subject_type, subject_id,
                                                      actor, payload))

    def _peek_id(self, prefix: str, seq_attr: str, taken: Dict[str, Claim]) -> Tuple[str, int]:
        """Reserve an id and its next counter value without committing either of them."""
        seq = getattr(self.config, seq_attr)
        while True:
            seq += 1
            candidate = f"{prefix}-{self._year()}-{seq:07d}"
            if candidate not in taken:
                return candidate, seq

    def _member_key(self, member_id: str, person_code: str) -> str:
        return f"{member_id}/{person_code}"

    def _find_accumulator(self, member_id: str, person_code: str,
                          plan_id: str, plan_year: int) -> Optional[MemberAccumulator]:
        for accum in self.config.accumulators.values():
            if (accum.member_id == member_id and accum.person_code == person_code
                    and accum.plan_id == plan_id and accum.plan_year == plan_year):
                return accum
        return None

    def _build_accumulator(self, member: Member, plan: Plan) -> MemberAccumulator:
        """Build (without storing) the accumulator row for a member / plan year."""
        accum_id = f"ACC-{plan.plan_year}-{member.member_id}-{member.person_code}"
        design = self.config.benefit_designs.get(plan.benefit_design_id)
        threshold = design.out_of_pocket_threshold if design else 0.0
        deductible = design.deductible_amount if design else 0.0
        return MemberAccumulator(
            accumulator_id=accum_id, member_id=member.member_id, person_code=member.person_code,
            plan_id=plan.plan_id, plan_year=plan.plan_year, current_phase="deductible",
            deductible_applied=0.0, deductible_remaining=deductible, troop_applied=0.0,
            out_of_pocket_threshold=threshold, out_of_pocket_remaining=threshold,
            lics_level_in_effect=member.lics_level)

    def _find_formulary(self, design_id: str, ndc_11: str, on_date: str) -> Optional[FormularyEntry]:
        matches = [e for e in self.config.formulary_entries.values()
                   if e.benefit_design_id == design_id and e.ndc_11 == ndc_11
                   and e.effective_date <= on_date <= e.termination_date]
        if not matches:
            return None
        matches.sort(key=lambda e: e.formulary_entry_id)
        return matches[0]

    def _find_prescriber(self, prescriber_id: str, qualifier: Optional[str] = None) -> Optional[Prescriber]:
        record = self.config.prescribers.get(prescriber_id)
        if record is None:
            return None
        if qualifier is not None and record.prescriber_id_qualifier != qualifier:
            return None
        return record

    def _resolve_plan(self, bin_value: str, pcn: str, group_id: str = "",
                      member: Optional[Member] = None) -> Optional[Plan]:
        if member is not None:
            plan = self.config.plans.get(member.plan_id)
            if plan is not None:
                return plan
        candidates = [p for p in self.config.plans.values() if p.bin == bin_value and p.pcn == pcn]
        if group_id:
            scoped = [p for p in candidates if p.group_id == group_id]
            if scoped:
                candidates = scoped
        if not candidates:
            return None
        candidates.sort(key=lambda p: p.plan_id)
        return candidates[0]

    def _tier_rule(self, design: BenefitDesign, tier: int) -> Optional[TierRule]:
        for rule in design.tier_rules:
            if rule.tier == tier:
                return rule
        return None

    def _business_days(self, start: str, count: int) -> str:
        holidays = set(self.config.desk_profile.holiday_calendar)
        cursor = date.fromisoformat(start)
        remaining = count
        while remaining > 0:
            cursor = cursor + timedelta(days=1)
            if cursor.weekday() >= 5:
                continue
            if cursor.isoformat() in holidays:
                continue
            remaining -= 1
        return cursor.isoformat()

    def _pa_decision_due(self, plan: Plan, request_date: str, expedited: bool) -> str:
        if plan.plan_type in ("medicare_part_d", "egwp"):
            return _add_days(request_date, 3 if expedited else 7)
        return self._business_days(request_date, 2)

    def _coverage_determination_due(self, request_type: str, received_date: str,
                                    expedited: bool, expedited_supported: bool) -> str:
        if request_type == "grievance":
            return _add_days(received_date, 30)
        if expedited and expedited_supported:
            return _add_days(received_date, 3)
        return _add_days(received_date, 7)

    def _accumulator_snapshot(self, accum: MemberAccumulator) -> AccumulatorSnapshot:
        return AccumulatorSnapshot(
            current_phase=accum.current_phase, deductible_applied=accum.deductible_applied,
            deductible_remaining=accum.deductible_remaining, troop_applied=accum.troop_applied,
            out_of_pocket_threshold=accum.out_of_pocket_threshold,
            out_of_pocket_remaining=accum.out_of_pocket_remaining,
            total_drug_cost_ytd=accum.total_drug_cost_ytd, plan_paid_ytd=accum.plan_paid_ytd,
            catastrophic_effective_date=accum.catastrophic_effective_date)

    def _find_authorization(self, number: str) -> Optional[PriorAuthorization]:
        for pa in self.config.prior_authorizations.values():
            if pa.authorization_number == number:
                return pa
        return None

    def _authorization_valid(self, pa: PriorAuthorization, on_date: str) -> bool:
        if pa.status != "approved":
            return False
        if pa.effective_date is None or pa.expiration_date is None:
            return False
        if not (pa.effective_date <= on_date <= pa.expiration_date):
            return False
        if pa.approved_fills is not None and pa.fills_used >= pa.approved_fills:
            return False
        return True

    def _message(self, code: str, text: str) -> AdditionalMessageInformation:
        return AdditionalMessageInformation(reason_code=code, messages=[text])

    @staticmethod
    def _wire_messages(messages: List[AdditionalMessageInformation]) -> List[dict]:
        return [{"504-F4": m.reason_code, "526-FQ": list(m.messages)} for m in messages]

    def _deadlines(self) -> List[dict]:
        """Derive every forward-looking obligation; shared by list_deadlines and check_compliance."""
        today = self._today()
        rows: List[dict] = []

        for pde in self.config.pde_records.values():
            claim = self.config.claims.get(pde.claim_id)
            basis = pde.pde_date
            if claim is not None and claim.adjudicated_at:
                basis = claim.adjudicated_at[:10]
            if pde.reversed and pde.cms_status == "accepted":
                if any(other.reversal_of_pde_id == pde.pde_id
                       for other in self.config.pde_records.values()):
                    continue
                reversal_date = basis
                if claim is not None and claim.reversal is not None:
                    reversal_date = claim.reversal.reversal_date
                rows.append({
                    "category": "pde_reversal", "subject_type": "claim", "subject_id": pde.claim_id,
                    "obligation": "Part D PDE reversal submission", "basis_date": reversal_date,
                    "due_date": _add_days(reversal_date, 7),
                    "authority": "42 CFR 423.322; CMS PDE data submission requirement (7 calendar days)"})
                continue
            if pde.cms_status == "pending" and pde.submission_date is None and not pde.reversed:
                rows.append({
                    "category": "pde_submission", "subject_type": "claim", "subject_id": pde.claim_id,
                    "obligation": "Part D PDE submission", "basis_date": basis,
                    "due_date": pde.due_date,
                    "authority": "42 CFR 423.322; CMS PDE data submission requirement (7 calendar days)"})

        for cd in self.config.coverage_determinations.values():
            if cd.status not in ("received", "pended"):
                continue
            category = "grievance_response" if cd.request_type == "grievance" else \
                "coverage_determination_decision"
            authority = "42 CFR 423.564 (30 calendar days)" if cd.request_type == "grievance" else (
                "42 CFR 423.568 (72 hours expedited)" if cd.expedited and cd.expedited_supported
                else "42 CFR 423.568 (7 calendar days)")
            obligation = "Grievance response" if cd.request_type == "grievance" else (
                "Expedited coverage determination decision" if cd.expedited and cd.expedited_supported
                else "Coverage determination decision")
            rows.append({
                "category": category, "subject_type": "coverage_determination",
                "subject_id": cd.coverage_determination_id, "obligation": obligation,
                "basis_date": cd.received_date, "due_date": cd.decision_due_date, "authority": authority})

        for pa in self.config.prior_authorizations.values():
            if pa.status in ("submitted", "pended"):
                rows.append({
                    "category": "pa_decision", "subject_type": "prior_authorization", "subject_id": pa.pa_id,
                    "obligation": "Prior authorization decision", "basis_date": pa.request_date,
                    "due_date": pa.decision_due_date,
                    "authority": "42 CFR 423.568 (Part D benefit determination clock)"})
            elif pa.status == "approved" and pa.expiration_date:
                rows.append({
                    "category": "pa_expiration", "subject_type": "prior_authorization",
                    "subject_id": pa.pa_id, "obligation": "Prior authorization expiry",
                    "basis_date": today, "due_date": pa.expiration_date,
                    "authority": "plan authorization terms"})
                if pa.approved_fills is not None and pa.fills_used < pa.approved_fills:
                    rows.append({
                        "category": "pa_remaining_fill", "subject_type": "prior_authorization",
                        "subject_id": pa.pa_id,
                        "obligation": f"{pa.approved_fills - pa.fills_used} authorized fill(s) remaining",
                        "basis_date": today, "due_date": pa.expiration_date,
                        "authority": "plan authorization terms"})

        for accum in self.config.accumulators.values():
            accum_plan = self.config.plans.get(accum.plan_id)
            percent = accum_plan.refill_too_soon_percent if accum_plan else 80.0
            for fill in accum.last_fill_history:
                eligible = _add_days(fill.last_fill_date,
                                     int(fill.last_days_supply * percent / 100.0 + 0.9999))
                rows.append({
                    "category": "refill_eligible", "subject_type": "member",
                    "subject_id": f"{accum.member_id}/{accum.person_code}/"
                                  f"{fill.prescription_reference_number}",
                    "obligation": "Next eligible refill date", "basis_date": fill.last_fill_date,
                    "due_date": eligible, "authority": "plan refill-too-soon edit"})

        for member in self.config.members.values():
            if member.status == "active":
                rows.append({
                    "category": "member_coverage_termination", "subject_type": "member",
                    "subject_id": self._member_key(member.member_id, member.person_code),
                    "obligation": "Member coverage termination", "basis_date": today,
                    "due_date": member.coverage_termination_date,
                    "authority": "plan eligibility terms"})

        for pharmacy in self.config.pharmacies.values():
            rows.append({
                "category": "pharmacy_contract_expiration", "subject_type": "pharmacy",
                "subject_id": pharmacy.pharmacy_id, "obligation": "Pharmacy network contract expiration",
                "basis_date": today, "due_date": pharmacy.contract_termination_date,
                "authority": "network participation agreement"})
            rows.append({
                "category": "pharmacy_credentialing_expiry", "subject_type": "pharmacy",
                "subject_id": pharmacy.pharmacy_id, "obligation": "Pharmacy credentialing expiry",
                "basis_date": today, "due_date": pharmacy.credentialing_expires_on,
                "authority": "network credentialing policy"})

        for recon in self.config.reconciliations.values():
            if recon.status in ("draft", "finalized"):
                rows.append({
                    "category": "price_concession_reconciliation", "subject_type": "reconciliation",
                    "subject_id": recon.reconciliation_id,
                    "obligation": "Quarterly price-concession reconciliation due",
                    "basis_date": recon.period_end, "due_date": recon.reconciliation_due_date,
                    "authority": "CMS CY2023 final rule (87 FR 27704); quarterly 30-day settlement"})

        rows.sort(key=lambda row: (row["due_date"], row["category"], row["subject_id"]))
        for index, row in enumerate(rows, start=1):
            row["deadline_id"] = f"DL-{index:06d}"
            row["days_remaining"] = _diff_days(row["due_date"], today)
            row["status"] = "overdue" if row["due_date"] < today else "open"
        return rows

    def _quarter_period(self, quarter: str):
        text = quarter.strip().upper()
        if len(text) != 7 or text[4] != "-" or not text[:4].isdigit() or text[5] != "Q" \
                or text[6] not in "1234":
            return None
        year = int(text[:4])
        q = int(text[6])
        start_month = 3 * (q - 1) + 1
        start = date(year, start_month, 1)
        if q == 4:
            end = date(year, 12, 31)
        else:
            end = date(year, start_month + 3, 1) - timedelta(days=1)
        return start.isoformat(), end.isoformat()

    # ---------------------------------------------------------------- discovery tools
    @tool
    def get_desk_profile(self) -> dict:
        """Return the singleton desk configuration, with `today` derived from the desk clock.

        Returns:
            Dictionary with BIN/PCN routing, Part D contracts, extension policy, reversal
            window and the holiday calendar.
        """
        profile = self.config.desk_profile
        return {
            "desk_id": profile.desk_id,
            "processor_name": profile.processor_name,
            "bin": profile.bin,
            "processor_control_numbers": list(profile.processor_control_numbers),
            "today": self._today(),
            "default_plan_year": profile.default_plan_year,
            "part_d_contracts": [c.model_dump() for c in profile.part_d_contracts],
            "pharmacy_help_desk_number": profile.pharmacy_help_desk_number,
            "edit_stack_version": profile.edit_stack_version,
            "reversal_window_days": profile.reversal_window_days,
            "coverage_determination_extension_policy": {
                "standard_days": profile.coverage_determination_extension_policy.standard_days,
                "expedited_hours": profile.coverage_determination_extension_policy.expedited_hours,
            },
            "holiday_calendar": list(profile.holiday_calendar),
        }

    @tool
    def get_reference_data(self, table: Optional[str] = None, filter: Optional[str] = None) -> dict:
        """Resolve NCPDP / Part D code tables before authoring a receive, adjudicate or decide call.

        Args:
            table: Reference table name, e.g. 'reject_codes'; omit to return all tables.
            filter: Substring matched against the code or the description.

        Returns:
            The requested table entries (or every shipped table) as code/description pairs.
        """
        if table is None:
            return {"tables": {name: list(rows) for name, rows in sorted(REFERENCE_DATA.items())}}
        if table not in REFERENCE_DATA:
            names = ", ".join(sorted(REFERENCE_DATA))
            return _err("unknown_table", f"Reference table {table!r} is not shipped by this desk; "
                                           f"accepted tables: {names}.", "table")
        rows = list(REFERENCE_DATA[table])
        if filter:
            needle = filter.lower()
            rows = [r for r in rows if needle in r["code"].lower() or needle in r["description"].lower()]
        return {"table": table, "entries": rows}

    @tool
    def list_plans(self, plan_type: Optional[str] = None, plan_year: Optional[int] = None,
                   group_id: Optional[str] = None, status: Optional[str] = None,
                   limit: int = 25, offset: int = 0) -> dict:
        """Enumerate benefit plans so a plan_id can be picked before searching drugs or members.

        Args:
            plan_type: Filter by plan type.
            plan_year: Filter by plan year (2024-2026).
            group_id: Filter by group.
            status: Filter by plan status ('active' | 'terminated').
            limit: Page size.
            offset: Page offset.

        Returns:
            A plans array with a pagination envelope.
        """
        if plan_year is not None and not 2024 <= plan_year <= 2026:
            return _err("invalid_filter", "plan_year must be between 2024 and 2026.", "plan_year")
        if limit < 1:
            return _err("invalid_filter", "limit must be at least 1.", "limit")
        if offset < 0:
            return _err("invalid_filter", "offset must be non-negative.", "offset")
        rows = sorted(self.config.plans.values(), key=lambda p: p.plan_id)
        if plan_type is not None:
            rows = [p for p in rows if p.plan_type == plan_type]
        if plan_year is not None:
            rows = [p for p in rows if p.plan_year == plan_year]
        if group_id is not None:
            rows = [p for p in rows if p.group_id == group_id]
        if status is not None:
            rows = [p for p in rows if p.status == status]
        total = len(rows)
        page = rows[offset:offset + limit]
        return {
            "plans": [{"plan_id": p.plan_id, "plan_name": p.plan_name, "plan_type": p.plan_type,
                       "group_id": p.group_id, "plan_year": p.plan_year, "contract_id": p.contract_id,
                       "pbp_code": p.pbp_code, "status": p.status} for p in page],
            "pagination": {"total": total, "limit": limit, "offset": offset,
                           "has_more": offset + limit < total,
                           "next_offset": offset + limit if offset + limit < total else None},
        }

    @tool
    def get_plan(self, plan_id: str, include_benefit_design: bool = True) -> dict:
        """Return one plan and, by default, the benefit design that prices its claims.

        Args:
            plan_id: Plan to fetch.
            include_benefit_design: Nest the active benefit design.

        Returns:
            The plan record, optionally with the benefit design (phase rules, tier rules,
            thresholds and LICS overrides).
        """
        plan = self.config.plans.get(plan_id)
        if plan is None:
            return _err("unknown_plan", f"Plan {plan_id!r} does not exist.", "plan_id")
        payload = plan.model_dump()
        if include_benefit_design:
            design = self.config.benefit_designs.get(plan.benefit_design_id)
            payload["benefit_design"] = design.model_dump() if design else None
        return payload

    @tool
    def search_drugs(self, ndc_11: Optional[str] = None, drug_name: Optional[str] = None,
                     generic_name: Optional[str] = None, plan_id: Optional[str] = None,
                     tier: Optional[int] = None, prior_authorization_required: Optional[bool] = None,
                     specialty_only: Optional[bool] = None, covered: Optional[bool] = None,
                     limit: int = 25) -> dict:
        """Resolve an NDC and its edit profile (tier, PA, step therapy, limits, coverage) on a plan.

        Args:
            ndc_11: Exact NDC-11 match.
            drug_name: Case-insensitive substring on the display name.
            generic_name: Case-insensitive substring on the generic name.
            plan_id: Plan whose benefit design is searched (required).
            tier: Filter by tier 1-5.
            prior_authorization_required: Filter by PA requirement.
            specialty_only: Restrict to specialty drugs.
            covered: Restrict to coverage_status 'covered'.
            limit: Page size.

        Returns:
            Formulary entries with their effective/termination windows and an envelope.
        """
        if not plan_id:
            return _err("unknown_plan", "plan_id is required for a formulary search.", "plan_id")
        plan = self.config.plans.get(plan_id)
        if plan is None:
            return _err("unknown_plan", f"Plan {plan_id!r} does not exist; plan_id is required "
                                        f"for a formulary search.", "plan_id")
        if limit < 1:
            return _err("invalid_filter", "limit must be at least 1.", "limit")
        rows = sorted(self.config.formulary_entries.values(), key=lambda e: e.formulary_entry_id)
        rows = [e for e in rows if e.benefit_design_id == plan.benefit_design_id]
        if ndc_11 is not None:
            rows = [e for e in rows if e.ndc_11 == ndc_11]
        if drug_name is not None:
            needle = drug_name.lower()
            rows = [e for e in rows if needle in e.drug_name.lower()]
        if generic_name is not None:
            needle = generic_name.lower()
            rows = [e for e in rows if needle in e.generic_name.lower()]
        if tier is not None:
            rows = [e for e in rows if e.tier == tier]
        if prior_authorization_required is not None:
            rows = [e for e in rows if e.prior_authorization_required == prior_authorization_required]
        if specialty_only:
            rows = [e for e in rows if e.drug_type == "specialty"]
        if covered:
            rows = [e for e in rows if e.coverage_status == "covered"]
        total = len(rows)
        page = rows[:limit]
        return {
            "drugs": [e.model_dump() for e in page],
            "pagination": {"total": total, "limit": limit, "offset": 0,
                           "has_more": total > limit, "next_offset": limit if total > limit else None},
        }

    @tool
    def search_members(self, member_id: Optional[str] = None, last_name: Optional[str] = None,
                       date_of_birth: Optional[str] = None, group_id: Optional[str] = None,
                       plan_id: Optional[str] = None, state: Optional[str] = None,
                       limit: int = 25) -> dict:
        """Find members and their member_id/person_code identifiers.

        Args:
            member_id: Exact cardholder ID.
            last_name: Case-insensitive substring on the family name.
            date_of_birth: Exact DOB (CCYYMMDD or YYYY-MM-DD).
            group_id: Group filter.
            plan_id: Plan filter.
            state: Residence state filter.
            limit: Page size.

        Returns:
            Member summaries with card identifiers and a pagination envelope.
        """
        if date_of_birth is not None:
            try:
                dob = _norm_date(date_of_birth)
            except ValueError:
                return _err("invalid_filter", "date_of_birth must be CCYYMMDD or YYYY-MM-DD.",
                            "date_of_birth")
        else:
            dob = None
        rows = sorted(self.config.members.values(), key=lambda m: (m.member_id, m.person_code))
        if member_id is not None:
            rows = [m for m in rows if m.member_id == member_id]
        if last_name is not None:
            needle = last_name.lower()
            rows = [m for m in rows if needle in m.last_name.lower()]
        if dob is not None:
            kept_rows = []
            for m in rows:
                try:
                    if _norm_date(m.date_of_birth) == dob:
                        kept_rows.append(m)
                except ValueError:
                    continue
            rows = kept_rows
        if group_id is not None:
            rows = [m for m in rows if m.group_id == group_id]
        if plan_id is not None:
            rows = [m for m in rows if m.plan_id == plan_id]
        if state is not None:
            rows = [m for m in rows if m.state == state]
        total = len(rows)
        page = rows[:limit]
        return {
            "members": [{"member_id": m.member_id, "person_code": m.person_code,
                         "first_name": m.first_name, "last_name": m.last_name,
                         "date_of_birth": m.date_of_birth, "group_id": m.group_id,
                         "plan_id": m.plan_id, "status": m.status,
                         "coverage_effective_date": m.coverage_effective_date,
                         "coverage_termination_date": m.coverage_termination_date} for m in page],
            "pagination": {"total": total, "limit": limit, "offset": 0,
                           "has_more": total > limit, "next_offset": limit if total > limit else None},
        }

    @tool
    def get_member(self, member_id: str, person_code: Optional[str] = None) -> dict:
        """Return a member's coverage, COB, LICS level and current benefit accumulator.

        Args:
            member_id: Cardholder ID.
            person_code: Family member index; omit to return every person code on the card.

        Returns:
            The member record(s) with the current benefit accumulator.
        """
        rows = [m for m in self.config.members.values()
                if m.member_id == member_id and (person_code is None or m.person_code == person_code)]
        if not rows:
            target = f"{member_id}/{person_code}" if person_code else member_id
            return _err("member_not_found", f"No member {target!r} on BIN "
                                            f"{self.config.desk_profile.bin}.", "member_id")
        rows.sort(key=lambda m: m.person_code)
        payloads = []
        for member in rows:
            plan = self.config.plans.get(member.plan_id)
            plan_year = plan.plan_year if plan else self.config.desk_profile.default_plan_year
            accum = self._find_accumulator(member.member_id, member.person_code, member.plan_id, plan_year)
            item = member.model_dump()
            item["member_accumulator"] = accum.model_dump() if accum else None
            payloads.append(item)
        if person_code is not None:
            return payloads[0]
        return {"member_id": member_id, "members": payloads}

    @tool
    def get_pharmacy(self, pharmacy_id: Optional[str] = None, npi: Optional[str] = None) -> dict:
        """Return a pharmacy's network status, contract dates, cost basis and credentialing expiry.

        Args:
            pharmacy_id: 7-char NCPDP provider ID.
            npi: 10-digit NPI.

        Returns:
            The pharmacy record.
        """
        if pharmacy_id is None and npi is None:
            return _err("invalid_request", "Provide pharmacy_id or npi.", "pharmacy_id")
        if pharmacy_id is not None:
            pharmacy = self.config.pharmacies.get(pharmacy_id)
            if pharmacy is not None:
                return pharmacy.model_dump()
        if npi is not None:
            matches = sorted([p for p in self.config.pharmacies.values() if p.npi == npi],
                             key=lambda p: p.pharmacy_id)
            if matches:
                return matches[0].model_dump()
        target = pharmacy_id if pharmacy_id is not None else npi
        param = "pharmacy_id" if pharmacy_id is not None else "npi"
        return _err("pharmacy_not_found", f"No pharmacy matches {param} {target!r}.", param)

    @tool
    def list_prescribers(self, prescriber_id: Optional[str] = None, npi: Optional[str] = None,
                         last_name: Optional[str] = None, in_network: Optional[bool] = None,
                         status: Optional[str] = None,
                         controlled_substance_authorized: Optional[bool] = None,
                         limit: int = 25, offset: int = 0) -> dict:
        """Enumerate prescribers so a prescriber_id / qualifier pair can be quoted on a claim or PA.

        Args:
            prescriber_id: Exact prescriber identifier (411-DB).
            npi: Exact 10-digit NPI.
            last_name: Case-insensitive substring on the family name.
            in_network: Restrict to network or out-of-network prescribers.
            status: 'active' | 'inactive'.
            controlled_substance_authorized: Restrict by controlled-substance authority.
            limit: Page size.
            offset: Page offset.

        Returns:
            A prescribers array with prescriber_id, prescriber_id_qualifier, network participation,
            status and the controlled-substance / e-prescribing flags, plus a pagination envelope.
        """
        if status is not None and status not in ("active", "inactive"):
            return _err("invalid_filter", f"status {status!r} is not a prescriber status; accepted: "
                                           f"active, inactive.", "status")
        if limit < 1:
            return _err("invalid_filter", "limit must be at least 1.", "limit")
        if offset < 0:
            return _err("invalid_filter", "offset must be non-negative.", "offset")
        rows = sorted(self.config.prescribers.values(), key=lambda p: p.prescriber_id)
        if prescriber_id is not None:
            rows = [p for p in rows if p.prescriber_id == prescriber_id]
        if npi is not None:
            rows = [p for p in rows if p.npi == npi]
        if last_name is not None:
            needle = last_name.lower()
            rows = [p for p in rows if needle in p.last_name.lower()]
        if in_network is not None:
            rows = [p for p in rows if p.in_network == in_network]
        if status is not None:
            rows = [p for p in rows if p.status == status]
        if controlled_substance_authorized is not None:
            rows = [p for p in rows
                    if p.controlled_substance_authorized == controlled_substance_authorized]
        total = len(rows)
        page = rows[offset:offset + limit]
        return {
            "prescribers": [{"prescriber_id": p.prescriber_id,
                             "prescriber_id_qualifier": p.prescriber_id_qualifier,
                             "npi": p.npi, "dea_number": p.dea_number,
                             "state_license_number": p.state_license_number,
                             "first_name": p.first_name, "last_name": p.last_name,
                             "credential": p.credential, "specialty": p.specialty,
                             "practice_name": p.practice_name, "in_network": p.in_network,
                             "controlled_substance_authorized": p.controlled_substance_authorized,
                             "epcs_enabled": p.epcs_enabled, "status": p.status} for p in page],
            "pagination": {"total": total, "limit": limit, "offset": offset,
                           "has_more": offset + limit < total,
                           "next_offset": offset + limit if offset + limit < total else None},
        }

    # ---------------------------------------------------------------- eligibility
    @tool
    def check_member_eligibility(self, member_id: str, person_code: str = "01",
                                 pharmacy_id: Optional[str] = None,
                                 date_of_service: Optional[str] = None,
                                 ndc_11: Optional[str] = None) -> dict:
        """Answer a D.0 E1-style eligibility inquiry before a claim is submitted.

        Args:
            member_id: Cardholder ID.
            person_code: Family member index.
            pharmacy_id: Pharmacy being queried.
            date_of_service: Service date tested against coverage (defaults to the desk clock day).
            ndc_11: Drug to test coverage and prior-authorization requirements on.

        Returns:
            An E1 response with 112-AN 'A' (coverage window, COB list, phase position, LICS and
            drug check). This is a pure read: nothing in the state, not even the event log, changes.
        """
        member = self.config.members.get(self._member_key(member_id, person_code))
        if member is None:
            return _err("member_not_found", f"No member {member_id!r}/{person_code} on BIN "
                                            f"{self.config.desk_profile.bin}.", "member_id")
        if date_of_service is not None:
            try:
                service_date = _norm_date(date_of_service)
            except ValueError:
                return _err("invalid_request", f"date_of_service {date_of_service!r} is not a valid "
                                               f"CCYYMMDD or YYYY-MM-DD date.", "date_of_service")
        else:
            service_date = self._today()
        plan = self.config.plans.get(member.plan_id)
        plan_year = plan.plan_year if plan else self.config.desk_profile.default_plan_year
        accum = self._find_accumulator(member.member_id, member.person_code, member.plan_id, plan_year)

        covered = (member.status == "active"
                   and member.coverage_effective_date <= service_date <= member.coverage_termination_date
                   and plan is not None and plan.status == "active")
        drug_check = None
        if ndc_11 is not None and plan is not None:
            entry = self._find_formulary(plan.benefit_design_id, ndc_11, service_date)
            if entry is None:
                drug_check = {"ndc_11": ndc_11, "covered": False, "tier": None,
                              "prior_authorization_required": None, "quantity_limit": None}
            else:
                drug_check = {
                    "ndc_11": ndc_11, "covered": entry.coverage_status == "covered", "tier": entry.tier,
                    "prior_authorization_required": entry.prior_authorization_required,
                    "quantity_limit": f"{entry.quantity_limit:g} {entry.quantity_limit_unit} per "
                                      f"{entry.quantity_limit_per_days} days"}
        response = {
            "member_id": member.member_id,
            "person_code": member.person_code,
            "date_of_service": service_date,
            "transaction_response_status": "A",
            "plan": None if plan is None else {
                "plan_id": plan.plan_id, "plan_name": plan.plan_name, "plan_type": plan.plan_type,
                "group_id": plan.group_id, "contract_id": plan.contract_id, "pbp_code": plan.pbp_code},
            "coverage": {
                "status": "active" if covered else "not_covered",
                "effective_date": member.coverage_effective_date,
                "termination_date": member.coverage_termination_date,
                "other_insurance": [{"payer_id": oi.payer_id, "payer_name": oi.payer_name,
                                     "payer_sequence": oi.payer_sequence} for oi in member.other_insurance],
            },
            "benefit_state": {} if accum is None else {
                "current_phase": accum.current_phase,
                "deductible_applied": accum.deductible_applied,
                "deductible_remaining": accum.deductible_remaining,
                "troop_applied": accum.troop_applied,
                "out_of_pocket_remaining": accum.out_of_pocket_remaining,
                "lics_level": member.lics_level},
            "drug_check": drug_check,
        }
        if pharmacy_id is not None:
            pharmacy = self.config.pharmacies.get(pharmacy_id)
            response["pharmacy"] = None if pharmacy is None else {
                "pharmacy_id": pharmacy.pharmacy_id, "network_status": pharmacy.network_status,
                "status": pharmacy.status}
        return response

    # ---------------------------------------------------------------- claim lifecycle
    @tool
    def receive_pharmacy_claim(self, bin: str, pcn: str, pharmacy_id: str, member_id: str,
                               person_code: str, date_of_service: str,
                               prescription_reference_number: str, fill_number: int,
                               product_service_id: str, quantity_dispensed: float, days_supply: int,
                               prescriber_id: str, transaction_code: str = "B1",
                               prescriber_id_qualifier: str = "01",
                               date_prescription_written: Optional[str] = None,
                               quantity_prescribed: Optional[float] = None,
                               compound_code: Optional[str] = None,
                               dispense_as_written: Optional[int] = None,
                               prescription_origin_code: Optional[str] = None,
                               submission_clarification_codes: Optional[List[str]] = None,
                               ingredient_cost_submitted: Optional[str] = None,
                               dispensing_fee_submitted: Optional[str] = None,
                               usual_and_customary_charge_submitted: Optional[str] = None,
                               gross_amount_due_submitted: Optional[str] = None,
                               patient_paid_amount_submitted: Optional[str] = None,
                               other_payers: Optional[List[dict]] = None,
                               dur_pss: Optional[List[dict]] = None,
                               authorization_number_submitted: Optional[str] = None,
                               received_at: Optional[str] = None) -> dict:
        """Accept an NCPDP D.0 B1 billing transaction with format and routing validation only.

        Args:
            bin: Issuer BIN (101-A1).
            pcn: Processor control number (104-A4).
            pharmacy_id: Service provider ID (201-B1).
            member_id: Cardholder ID (312-CC).
            person_code: Family member index (313-CD).
            date_of_service: Service date (401-D1, CCYYMMDD or YYYY-MM-DD).
            prescription_reference_number: Rx reference number (402-D2).
            fill_number: Fill number (403-D3).
            product_service_id: NDC-11 (407-D7).
            quantity_dispensed: Quantity dispensed (442-E7).
            days_supply: Days supply (405-D5).
            prescriber_id: Prescriber ID (411-DB).
            transaction_code: Transaction code; 'B1' for billing.
            prescriber_id_qualifier: Prescriber ID qualifier (466-EZ).
            date_prescription_written: Date written (414-DE).
            quantity_prescribed: Quantity prescribed (460-ET).
            compound_code: Compound code (406-D6).
            dispense_as_written: DAW code 0-9 (408-D8).
            prescription_origin_code: Origin code 0-5 (419-DJ).
            submission_clarification_codes: Up to 4 SCCs (420-DK).
            ingredient_cost_submitted: Ingredient cost (409-D9), implied decimals.
            dispensing_fee_submitted: Dispensing fee (412-DC), implied decimals.
            usual_and_customary_charge_submitted: U&C charge (426-DQ), implied decimals.
            gross_amount_due_submitted: Gross amount due (430-DU), implied decimals.
            patient_paid_amount_submitted: Patient paid amount (433-DX), implied decimals.
            other_payers: COB segments with other_payer_id, other_payer_id_qualifier, benefit_type,
                amount_paid.
            dur_pss: Up to 3 DUR/PPS entries with reason_for_service_code, professional_service_code
                and result_of_service_code.
            authorization_number_submitted: Quoted authorization number (503-F3).
            received_at: Receipt timestamp; defaults to the desk clock.

        Returns:
            The claim in 'received' status. Errors: unknown_bin, unknown_pcn,
            invalid_transaction_code, invalid_request, duplicate_reference.
        """
        profile = self.config.desk_profile
        if transaction_code not in _table_codes("transaction_codes"):
            return _err("invalid_transaction_code",
                        f"Transaction code {transaction_code!r} is not an NCPDP transaction code; "
                        f"accepted: {', '.join(_table_codes('transaction_codes'))}.",
                        "transaction_code")
        if transaction_code != "B1":
            return _err("invalid_transaction_code",
                        f"Transaction code {transaction_code!r} is not accepted on the billing channel; "
                        f"use 'B1' or submit the request with submit_prior_authorization.",
                        "transaction_code")
        if bin != profile.bin:
            return _err("unknown_bin", f"BIN {bin!r} is not routable by this desk; "
                                       f"expected {profile.bin!r}.", "bin")
        if pcn not in profile.processor_control_numbers:
            return _err("unknown_pcn", f"Processor control number {pcn!r} is not configured for BIN "
                                       f"{bin}; accepted: {', '.join(profile.processor_control_numbers)}.",
                        "pcn")

        try:
            service_date = _norm_date(date_of_service)
        except (ValueError, TypeError):
            return _err("invalid_request", f"date_of_service {date_of_service!r} is not a valid "
                                           f"CCYYMMDD or YYYY-MM-DD date.", "date_of_service")
        written = None
        if date_prescription_written is not None:
            try:
                written = _norm_date(date_prescription_written)
            except (ValueError, TypeError):
                return _err("invalid_request",
                            f"date_prescription_written {date_prescription_written!r} is not a valid date.",
                            "date_prescription_written")

        if received_at is not None:
            try:
                received = _norm_date(received_at[:10])
            except ValueError:
                return _err("invalid_request", f"received_at {received_at!r} is not a valid timestamp.",
                            "received_at")
            received = f"{received}T{received_at[11:]}" if len(received_at) > 11 else f"{received}T00:00:00Z"
        else:
            received = self._now()

        try:
            fill_value = int(fill_number)
        except (TypeError, ValueError):
            return _err("invalid_request", "fill_number must be a non-negative integer.", "fill_number")
        try:
            quantity_value = float(quantity_dispensed)
        except (TypeError, ValueError):
            return _err("invalid_request", "quantity_dispensed must be greater than 0.",
                        "quantity_dispensed")
        try:
            days_value = int(days_supply)
        except (TypeError, ValueError):
            return _err("invalid_request", "days_supply must be a positive integer.", "days_supply")
        if fill_value < 0:
            return _err("invalid_request", "fill_number must be a non-negative integer.", "fill_number")
        if quantity_value <= 0:
            return _err("invalid_request", "quantity_dispensed must be greater than 0.",
                        "quantity_dispensed")
        if days_value <= 0:
            return _err("invalid_request", "days_supply must be a positive integer.", "days_supply")
        quantity_prescribed_value = None
        if quantity_prescribed is not None:
            try:
                quantity_prescribed_value = float(quantity_prescribed)
            except (TypeError, ValueError):
                return _err("invalid_request",
                            "quantity_prescribed must be a non-negative number (460-ET).",
                            "quantity_prescribed")
            if quantity_prescribed_value < 0:
                return _err("invalid_request",
                            "quantity_prescribed must be a non-negative number (460-ET).",
                            "quantity_prescribed")
        if not (len(product_service_id) == 11 and product_service_id.isdigit()):
            return _err("invalid_request", "product_service_id must be an 11-digit NDC-11.",
                        "product_service_id")
        if not prescription_reference_number:
            return _err("invalid_request", "prescription_reference_number is required.",
                        "prescription_reference_number")
        if prescriber_id_qualifier not in _table_codes("prescriber_id_qualifiers"):
            return _err("invalid_request",
                        f"prescriber_id_qualifier {prescriber_id_qualifier!r} is not a prescriber ID "
                        f"qualifier; accepted: {', '.join(_table_codes('prescriber_id_qualifiers'))}.",
                        "prescriber_id_qualifier")

        wire_fields = {
            "ingredient_cost_submitted": ingredient_cost_submitted,
            "dispensing_fee_submitted": dispensing_fee_submitted,
            "usual_and_customary_charge_submitted": usual_and_customary_charge_submitted,
            "gross_amount_due_submitted": gross_amount_due_submitted,
            "patient_paid_amount_submitted": patient_paid_amount_submitted,
        }
        for name, value in wire_fields.items():
            if value is None:
                continue
            if not (isinstance(value, str) and value.isdigit()):
                return _err("invalid_request",
                            f"{name} must be an NCPDP implied-decimal amount string of digits, "
                            f"e.g. '004000' for 40.00.", name)

        if dispense_as_written is not None and not 0 <= dispense_as_written <= 9:
            return _err("invalid_request", "dispense_as_written must be a DAW code 0-9.",
                        "dispense_as_written")
        if compound_code is not None and compound_code not in _table_codes("compound_codes"):
            return _err("invalid_request", f"compound_code {compound_code!r} is not a compound code.",
                        "compound_code")
        if prescription_origin_code is not None and \
                prescription_origin_code not in _table_codes("prescription_origin_codes"):
            return _err("invalid_request",
                        f"prescription_origin_code {prescription_origin_code!r} is not an origin code 0-5.",
                        "prescription_origin_code")

        sccs = list(submission_clarification_codes or [])
        if len(sccs) > 4:
            return _err("invalid_request", "At most 4 submission clarification codes are accepted.",
                        "submission_clarification_codes")
        for code in sccs:
            if code not in _table_codes("submission_clarification_codes"):
                return _err("invalid_request",
                            f"submission clarification code {code!r} is not honored by this desk; "
                            f"accepted: {', '.join(_table_codes('submission_clarification_codes'))}.",
                            "submission_clarification_codes")

        payer_rows: List[OtherPayer] = []
        for row in other_payers or []:
            if not isinstance(row, dict) or "other_payer_id" not in row:
                return _err("invalid_request",
                            "Each other_payers entry needs other_payer_id, other_payer_id_qualifier, "
                            "benefit_type and amount_paid.", "other_payers")
            amount = row.get("amount_paid", 0.0)
            try:
                amount = float(amount)
            except (TypeError, ValueError):
                return _err("invalid_request", "other_payers.amount_paid must be a number.",
                            "other_payers")
            if amount < 0:
                return _err("invalid_request", "other_payers.amount_paid must be non-negative.",
                            "other_payers")
            payer_rows.append(OtherPayer(other_payer_id=str(row["other_payer_id"]),
                                         other_payer_id_qualifier=str(row.get("other_payer_id_qualifier", "01")),
                                         benefit_type=str(row.get("benefit_type", "")),
                                         amount_paid=round(amount, 2)))

        dur_rows: List[DurPss] = []
        for row in dur_pss or []:
            if not isinstance(row, dict):
                return _err("invalid_request", "Each dur_pss entry must be an object.", "dur_pss")
            reason = str(row.get("reason_for_service_code", ""))
            result = str(row.get("result_of_service_code", ""))
            professional = str(row.get("professional_service_code", ""))
            if reason not in _table_codes("dur_reason_for_service_codes"):
                return _err("invalid_request",
                            f"dur reason_for_service_code {reason!r} is not a DUR reason code.",
                            "dur_pss")
            if result not in _table_codes("dur_result_of_service_codes"):
                return _err("invalid_request",
                            f"dur result_of_service_code {result!r} is not a DUR result code.", "dur_pss")
            if not professional:
                return _err("invalid_request",
                            "dur_pss entries need a professional_service_code (440-E5).", "dur_pss")
            dur_rows.append(DurPss(reason_for_service_code=reason,
                                   professional_service_code=professional,
                                   result_of_service_code=result))
        if len(dur_rows) > 3:
            return _err("invalid_request", "At most 3 DUR/PPS entries are accepted.", "dur_pss")

        for existing in self.config.claims.values():
            if (existing.prescription_reference_number == prescription_reference_number
                    and existing.fill_number == fill_value
                    and existing.date_of_service == service_date
                    and existing.adjudication_status == "received"):
                return _err("duplicate_reference",
                            f"Rx {prescription_reference_number} fill {fill_number} dated {service_date} "
                            f"is already received on claim {existing.claim_id} and not yet adjudicated.",
                            "prescription_reference_number")

        member = self.config.members.get(self._member_key(member_id, person_code))
        plan = self._resolve_plan(bin, pcn, member.group_id if member else "", member)
        claim_id, next_claim_seq = self._peek_id("CLM", "claim_seq", self.config.claims)
        claim = Claim(
            claim_id=claim_id, transaction_code=transaction_code, version_release="D0",
            transaction_count=1, bin=bin, pcn=pcn, plan_id=plan.plan_id if plan else None,
            member_id=member_id, person_code=person_code,
            relationship_code=member.relationship_code if member else "1",
            date_of_birth=member.date_of_birth if member else "", group_id=member.group_id if member else "",
            service_provider_id=pharmacy_id, service_provider_id_qualifier="01", pharmacy_id=pharmacy_id,
            prescriber_id=prescriber_id, prescriber_id_qualifier=prescriber_id_qualifier,
            date_of_service=service_date, date_prescription_written=written,
            prescription_reference_number=prescription_reference_number, fill_number=fill_value,
            product_service_id=product_service_id, product_service_id_qualifier="03",
            quantity_dispensed=quantity_value, days_supply=days_value,
            quantity_prescribed=quantity_prescribed_value, compound_code=compound_code,
            dispense_as_written=dispense_as_written, prescription_origin_code=prescription_origin_code,
            submission_clarification_codes=sccs, ingredient_cost_submitted=ingredient_cost_submitted,
            dispensing_fee_submitted=dispensing_fee_submitted,
            usual_and_customary_charge_submitted=usual_and_customary_charge_submitted,
            gross_amount_due_submitted=gross_amount_due_submitted,
            patient_paid_amount_submitted=patient_paid_amount_submitted, other_payers=payer_rows,
            dur_pss=dur_rows, authorization_number_submitted=authorization_number_submitted,
            received_at=received, adjudication_status="received")
        self.config.claim_seq = next_claim_seq
        self.config.claims[claim_id] = claim
        self._add_event("claim.received", "claim", claim_id, f"pharmacy:{pharmacy_id}",
                        {"transaction_code": transaction_code, "date_of_service": service_date,
                         "ndc_11": product_service_id, "fill_number": fill_number})
        return {
            "claim_id": claim_id, "transaction_code": claim.transaction_code,
            "version_release": claim.version_release, "adjudication_status": claim.adjudication_status,
            "bin": claim.bin, "pcn": claim.pcn, "member_id": claim.member_id,
            "person_code": claim.person_code, "service_provider_id": claim.service_provider_id,
            "prescriber_id": claim.prescriber_id,
            "prescriber_id_qualifier": claim.prescriber_id_qualifier,
            "date_of_service": claim.date_of_service,
            "date_prescription_written": claim.date_prescription_written,
            "prescription_reference_number": claim.prescription_reference_number,
            "fill_number": claim.fill_number, "product_service_id": claim.product_service_id,
            "product_service_id_qualifier": claim.product_service_id_qualifier,
            "quantity_dispensed": claim.quantity_dispensed, "days_supply": claim.days_supply,
            "dispense_as_written": claim.dispense_as_written,
            "prescription_origin_code": claim.prescription_origin_code,
            "ingredient_cost_submitted": claim.ingredient_cost_submitted,
            "dispensing_fee_submitted": claim.dispensing_fee_submitted,
            "usual_and_customary_charge_submitted": claim.usual_and_customary_charge_submitted,
            "gross_amount_due_submitted": claim.gross_amount_due_submitted,
            "authorization_number_submitted": claim.authorization_number_submitted,
            "received_at": claim.received_at,
        }

    @tool
    def adjudicate_claim(self, claim_id: str) -> dict:
        """Run the ordered D.0 edit stack, price a received claim and update benefit accumulators.

        Args:
            claim_id: Received claim to adjudicate.

        Returns:
            The transaction response (112-AN P/R/D) with rejects, pricing, accumulator position
            and PDE link. Errors: claim_not_adjudicable.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return _err("claim_not_found", f"Claim {claim_id!r} does not exist.", "claim_id")
        if claim.adjudication_status != "received":
            return _err("claim_not_adjudicable",
                        f"Claim {claim_id} has adjudication_status {claim.adjudication_status!r} and "
                        f"cannot be adjudicated again.",
                        "claim_id", etype="conflict_error")

        today = self._today()
        rejects: List[RejectCode] = []
        messages: List[AdditionalMessageInformation] = []

        def add_reject(code: str, text: str) -> None:
            if code not in [r.code for r in rejects]:
                rejects.append(RejectCode(code=code, description=_reject_description(code)))
            messages.append(self._message(code, text))

        profile = self.config.desk_profile
        if claim.bin != profile.bin:
            add_reject("01", f"M/I BIN {claim.bin}")
        if claim.pcn not in profile.processor_control_numbers:
            add_reject("04", f"M/I PROCESSOR CONTROL NUMBER {claim.pcn}")
        if claim.version_release != "D0":
            add_reject("03", "M/I VERSION/RELEASE NUMBER")

        pharmacy = self.config.pharmacies.get(claim.pharmacy_id)
        if pharmacy is None:
            add_reject("40", f"PHARMACY {claim.pharmacy_id} NOT ON FILE")
        else:
            if (pharmacy.network_status != "in_network" or pharmacy.status != "active"
                    or not (pharmacy.contract_effective_date <= claim.date_of_service
                            <= pharmacy.contract_termination_date)
                    or pharmacy.credentialing_expires_on < claim.date_of_service):
                add_reject("40", f"PHARMACY {claim.pharmacy_id} NOT CONTRACTED FOR DATE OF SERVICE "
                                 f"{claim.date_of_service}")

        prescriber = self._find_prescriber(claim.prescriber_id, claim.prescriber_id_qualifier)
        if prescriber is None:
            add_reject("99", f"M/I PRESCRIBER ID {claim.prescriber_id} (QUALIFIER "
                             f"{claim.prescriber_id_qualifier})")
        elif prescriber.status != "active":
            add_reject("99", f"PRESCRIBER {claim.prescriber_id} IS {prescriber.status.upper()}")

        member = self.config.members.get(self._member_key(claim.member_id, claim.person_code))
        plan = None
        entry = None
        accum = None
        if member is None:
            add_reject("07", f"M/I CARDHOLDER ID {claim.member_id}")
        else:
            plan = self.config.plans.get(member.plan_id)
            if plan is None:
                add_reject("65", f"PATIENT NOT COVERED ON DATE OF SERVICE - NO PLAN {member.plan_id}")
            else:
                if member.group_id != claim.group_id or member.bin != claim.bin or member.pcn != claim.pcn:
                    add_reject("56", f"NON-MATCHED CARDHOLDER ID - GROUP/ROUTING MISMATCH "
                                     f"({claim.group_id}/{claim.bin}/{claim.pcn})")
                if (member.status != "active"
                        or not (member.coverage_effective_date <= claim.date_of_service
                                <= member.coverage_termination_date)
                        or plan.status != "active"):
                    add_reject("65", f"PATIENT NOT COVERED ON DATE OF SERVICE {claim.date_of_service}")
                if member.hospice:
                    add_reject("65", "PATIENT IS IN HOSPICE - BENEFIT EXCLUDED")
                accum = self._find_accumulator(member.member_id, member.person_code, plan.plan_id,
                                               plan.plan_year)
                if accum is None:
                    accum = self._build_accumulator(member, plan)
                design = self.config.benefit_designs.get(plan.benefit_design_id)
                if design is None:
                    add_reject("70", f"NO BENEFIT DESIGN {plan.benefit_design_id}")
                else:
                    entry = self._find_formulary(plan.benefit_design_id, claim.product_service_id,
                                                 claim.date_of_service)

        design = self.config.benefit_designs.get(plan.benefit_design_id) if plan is not None else None
        if plan is None or design is None or accum is None:
            return self._finalize_rejected(claim, rejects, messages, today, [])
        if entry is None:
            add_reject("70", f"PRODUCT/SERVICE ID {claim.product_service_id} IS NOT COVERED ON "
                             f"{claim.date_of_service} FOR PLAN {plan.plan_id}")
            return self._finalize_rejected(claim, rejects, messages, today, [])
        if entry.coverage_status != "covered":
            add_reject("70", f"PRODUCT/SERVICE ID {claim.product_service_id} COVERAGE STATUS "
                             f"{entry.coverage_status.upper()}")
            return self._finalize_rejected(claim, rejects, messages, today, [])
        if entry.specialty_pharmacy_required and pharmacy is not None and pharmacy.pharmacy_type != "specialty":
            add_reject("76", f"SPECIALTY PHARMACY REQUIRED FOR NDC {claim.product_service_id}; "
                             f"PHARMACY TYPE {pharmacy.pharmacy_type.upper()}")
        day_limit = plan.retail_days_supply_limit
        if pharmacy is not None and pharmacy.pharmacy_type in ("mail", "specialty"):
            day_limit = plan.mail_order_days_supply_limit
        if claim.days_supply > day_limit:
            add_reject("76", f"DAYS SUPPLY {claim.days_supply} EXCEEDS PLAN LIMIT {day_limit}")

        # duplicate detection
        for other in sorted(self.config.claims.values(), key=lambda c: c.claim_id):
            if (other.claim_id != claim.claim_id and other.adjudication_status == "paid"
                    and other.member_id == claim.member_id and other.person_code == claim.person_code
                    and other.prescription_reference_number == claim.prescription_reference_number
                    and other.fill_number == claim.fill_number
                    and other.date_of_service == claim.date_of_service
                    and other.product_service_id == claim.product_service_id):
                claim.adjudication_status = "duplicate"
                claim.transaction_response_status = "D"
                claim.duplicate_of_claim_id = other.claim_id
                event = self._prepare_event("claim.adjudicated", "claim", claim.claim_id, "desk:auto",
                                            {"outcome": "duplicate",
                                             "duplicate_of_claim_id": other.claim_id})
                claim.adjudicated_at = self._now()
                claim.additional_message_information = [self._message(
                    "D", f"DUPLICATE OF CLAIM {other.claim_id} PAID {other.date_of_service} FOR RX "
                         f"{claim.prescription_reference_number} FILL {claim.fill_number}")]
                self._commit_event(event)
                return {"claim_id": claim.claim_id, "adjudication_status": "duplicate",
                        "transaction_response_status": "D", "duplicate_of_claim_id": other.claim_id,
                        "additional_message_information": self._wire_messages(
                            claim.additional_message_information),
                        "member_accumulator_after": self._accumulator_snapshot(accum).model_dump(),
                        "adjudicated_at": claim.adjudicated_at}

        # quantity limit
        if entry.quantity_limit and entry.quantity_limit > 0:
            scaled = entry.quantity_limit
            if entry.quantity_limit_per_days and claim.days_supply > entry.quantity_limit_per_days:
                scaled = entry.quantity_limit * (claim.days_supply / entry.quantity_limit_per_days)
            if claim.quantity_dispensed > scaled + 1e-9 and QUANTITY_OVERRIDE_SCC not in \
                    claim.submission_clarification_codes:
                add_reject("76", f"QUANTITY {claim.quantity_dispensed:g} EXCEEDS LIMIT "
                                 f"{entry.quantity_limit:g} {entry.quantity_limit_unit} PER "
                                 f"{entry.quantity_limit_per_days} DAYS")

        # refill too soon
        next_eligible = None
        prior = None
        for fill in accum.last_fill_history:
            if fill.prescription_reference_number == claim.prescription_reference_number:
                if prior is None or fill.last_fill_date > prior.last_fill_date:
                    prior = fill
        if prior is not None:
            elapsed = _diff_days(claim.date_of_service, prior.last_fill_date)
            required = prior.last_days_supply * plan.refill_too_soon_percent / 100.0
            next_eligible = _add_days(prior.last_fill_date, int(required + 0.9999))
            if elapsed < required - 1e-9 and REFILL_OVERRIDE_SCC not in claim.submission_clarification_codes:
                add_reject("79", f"REFILL TOO SOON - LAST FILL {prior.last_fill_date} QTY "
                                 f"{prior.last_quantity:g} DAYS SUPPLY; NEXT ELIGIBLE FILL DATE "
                                 f"{next_eligible}")

        # PA / step therapy / quantity limit UM
        authorization = None
        if claim.authorization_number_submitted:
            authorization = self._find_authorization(claim.authorization_number_submitted)
        pa_required = (entry.prior_authorization_required
                       or entry.tier in design.prior_authorization_required_tiers
                       or (entry.step_therapy_required and design.step_therapy_required))
        if pa_required:
            if authorization is None:
                add_reject("75", f"PRIOR AUTHORIZATION REQUIRED FOR NDC {claim.product_service_id} - "
                                 f"SUBMIT P1 OR CALL {profile.pharmacy_help_desk_number}")
            elif not self._authorization_valid(authorization, claim.date_of_service):
                add_reject("75", f"AUTHORIZATION {authorization.authorization_number} IS NOT VALID FOR "
                                 f"{claim.date_of_service} (STATUS {authorization.status.upper()}, "
                                 f"WINDOW {authorization.effective_date}..{authorization.expiration_date}, "
                                 f"FILLS USED {authorization.fills_used}/{authorization.approved_fills})")
            elif authorization.member_id != claim.member_id or \
                    authorization.person_code != claim.person_code:
                add_reject("75", f"AUTHORIZATION {authorization.authorization_number} IS NOT ISSUED TO "
                                 f"MEMBER {claim.member_id}/{claim.person_code}")
            elif authorization.ndc_11 != claim.product_service_id:
                add_reject("75", f"AUTHORIZATION {authorization.authorization_number} IS ISSUED FOR NDC "
                                 f"{authorization.ndc_11}")
        if authorization is not None and self._authorization_valid(authorization, claim.date_of_service) \
                and not pa_required:
            claim.authorization_number_returned = authorization.authorization_number

        # DUR/PPS
        for dur in claim.dur_pss:
            if dur.result_of_service_code.startswith("2"):
                add_reject("88", f"DUR REJECT ERROR - {dur.reason_for_service_code} NOT RESOLVED "
                                 f"(RESULT {dur.result_of_service_code})")

        # coordination of benefits
        other_paid = 0.0
        for payer in claim.other_payers:
            other_paid += payer.amount_paid
        primary_cob = [oi for oi in member.other_insurance if oi.cob_required]
        if primary_cob and plan.other_insurance_required and not claim.other_payers:
            add_reject("99", "OTHER PAYER AMOUNT PAID REQUIRED - MEMBER HAS PRIMARY COVERAGE "
                             f"{primary_cob[0].payer_name}")

        if rejects:
            return self._finalize_rejected(claim, rejects, messages, today,
                                           [] if next_eligible is None else
                                           [{"category": "refill_eligible", "subject_type": "member",
                                             "subject_id": f"{claim.member_id}/{claim.person_code}/"
                                                           f"{claim.prescription_reference_number}",
                                             "due_date": next_eligible}])

        return self._finalize_paid(claim, plan, design, entry, pharmacy, member, accum, other_paid, today)

    def _finalize_rejected(self, claim: Claim, rejects: List[RejectCode],
                           messages: List[AdditionalMessageInformation], today: str,
                           deadlines: List[dict]) -> dict:
        event = self._prepare_event("claim.adjudicated", "claim", claim.claim_id, "desk:auto",
                                    {"outcome": "rejected",
                                     "reject_codes": ",".join(r.code for r in rejects),
                                     "reject_count": str(len(rejects))})
        claim.adjudication_status = "rejected"
        claim.transaction_response_status = "R"
        claim.reject_codes = list(rejects)
        claim.reject_count = str(len(rejects))
        claim.adjudicated_at = self._now()
        claim.pricing_response = {"418-DJ": "000000", "420-DK": "000000", "521-FL": "000000",
                                  "426-DQ": "000000", "430-DU": "000000", "505-F5": "000000",
                                  "509-F9": "000000", "517-FH": "000000", "518-FI": "000000",
                                  "519-FJ": "000000", "520-FK": "000000", "423-DN": "00"}
        claim.amounts = {"total_amount_paid": 0.0, "patient_pay_amount": 0.0}
        claim.additional_message_information = list(messages)
        self._commit_event(event)
        return {
            "claim_id": claim.claim_id, "transaction_code": claim.transaction_code,
            "adjudication_status": "rejected", "transaction_response_status": "R",
            "reject_count": claim.reject_count,
            "reject_codes": [r.model_dump() for r in claim.reject_codes],
            "amounts": dict(claim.amounts),
            "additional_message_information": self._wire_messages(claim.additional_message_information),
            "deadlines": deadlines,
            "adjudicated_at": claim.adjudicated_at,
        }

    def _finalize_paid(self, claim: Claim, plan: Plan, design: BenefitDesign, entry: FormularyEntry,
                       pharmacy: Optional[Pharmacy], member: Member, accum: MemberAccumulator,
                       other_paid: float, today: str) -> dict:
        ingredient_sub = _decode_wire(claim.ingredient_cost_submitted)
        fee_sub = _decode_wire(claim.dispensing_fee_submitted)
        uc_sub = _decode_wire(claim.usual_and_customary_charge_submitted)
        ingredient_sub = 0.0 if ingredient_sub is None else ingredient_sub
        if ingredient_sub <= 0:
            ingredient_sub = max(1.0, round(claim.quantity_dispensed * 0.5, 2))

        if pharmacy is None:
            percent = 15.0
            fee_contracted = 1.25
            ninety_fee = 2.00
            specialty_fee = 3.00
            generic_fee = 1.50
            basis_type = "awp_discount"
            uc_cap = True
        else:
            percent = pharmacy.cost_basis_percent
            fee_contracted = pharmacy.dispensing_fee
            ninety_fee = pharmacy.ninety_day_dispensing_fee
            specialty_fee = pharmacy.specialty_dispensing_fee
            generic_fee = pharmacy.generic_dispensing_fee
            basis_type = pharmacy.cost_basis_type
            uc_cap = pharmacy.usual_and_customary_pricing

        if basis_type == "mac":
            ingredient = _r(ingredient_sub)
        else:
            ingredient = _r(ingredient_sub * (1.0 - percent / 100.0))
        if ingredient < 0:
            ingredient = 0.0

        if claim.days_supply >= 90:
            contracted_fee = ninety_fee
        elif entry.drug_type == "specialty":
            contracted_fee = specialty_fee
        elif not entry.is_brand:
            contracted_fee = generic_fee
        else:
            contracted_fee = fee_contracted
        fee = contracted_fee if fee_sub is None else min(contracted_fee, fee_sub)
        fee = _r(fee)
        incentive = 0.0
        allowed = _r(ingredient + fee - incentive)
        if uc_cap and uc_sub is not None:
            allowed = _r(min(allowed, uc_sub))
        net_allowed = _r(max(0.0, allowed - other_paid))

        threshold = design.out_of_pocket_threshold
        deductible = design.deductible_amount
        ded_remaining = _r(max(0.0, deductible - accum.deductible_applied))
        if accum.troop_applied >= threshold:
            phase = "catastrophic"
        elif ded_remaining > 0:
            phase = "deductible"
        else:
            phase = "initial_coverage"

        tier_rule = self._tier_rule(design, entry.tier)
        if tier_rule is None:
            tier_rule = TierRule(tier=entry.tier, tier_name="default",
                                 member_cost_type="copay",
                                 cost_share_by_phase=CostShareByPhase(initial_coverage=35.0),
                                 deductible_applies=entry.is_brand, days_supply_limit=30)

        applied_ded = 0.0
        if phase == "catastrophic":
            member_pay = design.catastrophic_member_cost_share
        elif phase == "deductible" and tier_rule.deductible_applies:
            applied_ded = _r(min(net_allowed, ded_remaining))
            excess = _r(net_allowed - applied_ded)
            member_pay = _r(applied_ded + self._member_share(tier_rule, "initial_coverage", excess))
        else:
            member_pay = self._member_share(tier_rule, phase, net_allowed)

        if member.lics_level:
            lics = None
            for rule in design.lics_cost_sharing:
                if str(rule.level) == member.lics_level:
                    lics = rule
                    break
            if lics is not None:
                cap = lics.generic_copay if not entry.is_brand else lics.brand_copay
                if phase == "catastrophic":
                    member_pay = min(member_pay, lics.catastrophic_member_cost_share)
                else:
                    member_pay = min(member_pay, cap)
                    applied_ded = 0.0
        member_pay = _r(min(max(0.0, member_pay), net_allowed))

        manufacturer_discount = 0.0
        if (entry.is_brand and phase == "initial_coverage"
                and plan.plan_type in ("medicare_part_d", "egwp")):
            manufacturer_discount = _r(net_allowed * design.brand_manufacturer_discount_percent / 100.0)

        plan_paid = _r(max(0.0, net_allowed - member_pay))
        troop_delta = _r(member_pay + manufacturer_discount)
        event = self._prepare_event("claim.adjudicated", "claim", claim.claim_id, "desk:auto",
                                    {"outcome": "paid", "transaction_response_status": "P",
                                     "total_amount_paid": plan_paid, "patient_pay_amount": member_pay,
                                     "coverage_phase_applied": phase})

        if accum.accumulator_id not in self.config.accumulators:
            self.config.accumulators[accum.accumulator_id] = accum
        accum.deductible_applied = _r(min(deductible, accum.deductible_applied + applied_ded))
        accum.troop_applied = _r(accum.troop_applied + troop_delta)
        accum.total_drug_cost_ytd = _r(accum.total_drug_cost_ytd + allowed)
        accum.plan_paid_ytd = _r(accum.plan_paid_ytd + plan_paid)
        if accum.troop_applied >= threshold:
            accum.current_phase = "catastrophic"
            if not accum.catastrophic_effective_date:
                accum.catastrophic_effective_date = claim.date_of_service
        elif accum.deductible_applied >= deductible:
            accum.current_phase = "initial_coverage"
        else:
            accum.current_phase = "deductible"
        accum.deductible_remaining = _r(max(0.0, deductible - accum.deductible_applied))
        accum.out_of_pocket_remaining = _r(max(0.0, threshold - accum.troop_applied))
        accum.lics_level_in_effect = member.lics_level
        accum.last_claim_date = claim.date_of_service
        accum.last_fill_history.append(FillHistory(
            prescription_reference_number=claim.prescription_reference_number,
            pharmacy_id=claim.pharmacy_id, last_fill_date=claim.date_of_service,
            last_days_supply=claim.days_supply, last_quantity=claim.quantity_dispensed,
            fill_number=claim.fill_number, last_ndc_11=claim.product_service_id))

        basis_code = BASIS_OF_COST_CODE.get(basis_type, "01")
        gross_due = _decode_wire(claim.gross_amount_due_submitted)
        gross_due = allowed if gross_due is None else gross_due
        uc_value = allowed if uc_sub is None else uc_sub
        claim.pricing_response = {
            "418-DJ": _wire(ingredient), "420-DK": _wire(fee), "521-FL": _wire(incentive),
            "426-DQ": _wire(uc_value), "430-DU": _wire(gross_due), "505-F5": _wire(member_pay),
            "509-F9": _wire(plan_paid), "517-FH": _wire(applied_ded), "518-FI": _wire(member_pay),
            "519-FJ": "000000", "520-FK": "000000", "423-DN": basis_code,
        }
        claim.amounts = {
            "ingredient_cost_paid": ingredient, "dispensing_fee_paid": fee,
            "incentive_amount_paid": incentive, "total_amount_paid": plan_paid,
            "patient_pay_amount": member_pay, "usual_and_customary_charge": _r(uc_value),
            "gross_amount_due": _r(gross_due), "amount_of_copay": member_pay,
            "amount_applied_to_periodic_deductible": applied_ded,
            "manufacturer_discount_amount": manufacturer_discount, "troop_amount": troop_delta,
            "total_drug_cost": allowed, "other_payer_amount": _r(other_paid),
        }
        claim.coverage_phase_applied = phase
        claim.member_accumulator_after = self._accumulator_snapshot(accum)
        claim.transaction_response_status = "P"
        claim.adjudication_status = "paid"
        claim.adjudicated_at = self._now()
        claim.reject_count = "0"
        claim.reject_codes = []
        if claim.authorization_number_submitted:
            authorization = self._find_authorization(claim.authorization_number_submitted)
            if authorization is not None and self._authorization_valid(authorization,
                                                                       claim.date_of_service):
                authorization.fills_used += 1
                claim.authorization_number_returned = authorization.authorization_number
        messages = [self._message("M0", "CLAIM PAID PER NETWORK CONTRACT")]
        claim.additional_message_information = messages

        pde_link = None
        if plan.plan_type in ("medicare_part_d", "egwp") and plan.pde_reporting_enabled:
            pde_link = self._create_pde(claim, plan, entry, member, manufacturer_discount,
                                        accum.troop_applied >= threshold, troop_delta, today)
            claim.pde = pde_link

        self._commit_event(event)
        response = {
            "claim_id": claim.claim_id, "transaction_code": claim.transaction_code,
            "version_release": claim.version_release, "adjudication_status": "paid",
            "transaction_response_status": "P", "reject_count": "0",
            "date_of_service": claim.date_of_service, "member_id": claim.member_id,
            "person_code": claim.person_code, "service_provider_id": claim.pharmacy_id,
            "prescription_reference_number": claim.prescription_reference_number,
            "fill_number": claim.fill_number, "product_service_id": claim.product_service_id,
            "coverage_phase_applied": phase,
            "pricing_response": dict(claim.pricing_response),
            "amounts": {"ingredient_cost_paid": ingredient, "dispensing_fee_paid": fee,
                        "total_amount_paid": plan_paid, "patient_pay_amount": member_pay,
                        "usual_and_customary_charge": _r(uc_value),
                        "gross_amount_due": _r(gross_due), "amount_of_copay": member_pay,
                        "amount_applied_to_periodic_deductible": applied_ded},
            "member_accumulator_after": claim.member_accumulator_after.model_dump(),
            "pde": None if pde_link is None else {
                "pde_id": pde_link.pde_id, "submitted_at": pde_link.submitted_at,
                "cms_status": pde_link.cms_status, "due_date": pde_link.due_date},
            "additional_message_information": self._wire_messages(messages),
            "adjudicated_at": claim.adjudicated_at,
        }
        if claim.authorization_number_returned:
            response["authorization_number_returned"] = claim.authorization_number_returned
        return response

    def _member_share(self, tier_rule: TierRule, phase: str, amount: float) -> float:
        if amount <= 0:
            return 0.0
        if tier_rule.member_cost_type == "copay":
            share = getattr(tier_rule.cost_share_by_phase, phase, 0.0)
            return _r(min(share, amount))
        percent = getattr(tier_rule.cost_share_by_phase, phase, 0.0)
        return _r(min(amount, amount * percent / 100.0))

    def _create_pde(self, claim: Claim, plan: Plan, entry: FormularyEntry, member: Member,
                    manufacturer_discount: float, above_threshold: bool, troop_delta: float,
                    today: str) -> PdeLink:
        self.config.pde_seq += 1
        pde_id = f"PDE-{self.config.pde_seq:07d}"
        due_date = _add_days(claim.adjudicated_at[:10] if claim.adjudicated_at else today, 7)
        pde = PdeRecord(
            pde_id=pde_id, claim_id=claim.claim_id, member_id=claim.member_id,
            person_code=claim.person_code, contract_id=plan.contract_id or "",
            pbp_code=plan.pbp_code or "", plan_year=plan.plan_year, pde_date=claim.date_of_service,
            ndc_11=claim.product_service_id, quantity_dispensed=claim.quantity_dispensed,
            days_supply=claim.days_supply, dispensing_status_code="00",
            ingredient_cost_paid=claim.amounts.get("ingredient_cost_paid", 0.0),
            dispensing_fee_paid=claim.amounts.get("dispensing_fee_paid", 0.0),
            total_amount_paid=claim.amounts.get("total_amount_paid", 0.0),
            patient_pay_amount=claim.amounts.get("patient_pay_amount", 0.0),
            low_income_cost_share_level=member.lics_level,
            manufacturer_discount_amount=manufacturer_discount,
            gross_drug_cost_above_oop_threshold=above_threshold, troop_basis_reported=troop_delta,
            prescriber_id=claim.prescriber_id,
            prescriber_id_qualifier=claim.prescriber_id_qualifier, submission_date=None,
            submission_batch_id=None, due_date=due_date, cms_status="pending")
        self.config.pde_records[pde_id] = pde
        return PdeLink(pde_id=pde_id, submitted_at=None, cms_status="pending", due_date=due_date)

    @tool
    def get_claim(self, claim_id: str) -> dict:
        """Return one claim's submitted segments, response block and event history.

        Args:
            claim_id: Claim to fetch.

        Returns:
            The complete claim record with DUR/PPS, other payers, accumulator snapshot, PDE and
            reversal links, plus the event history.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return _err("claim_not_found", f"Claim {claim_id!r} does not exist.", "claim_id")
        payload = claim.model_dump()
        payload["additional_message_information"] = self._wire_messages(
            claim.additional_message_information)
        events = [e for e in self.config.events.values()
                  if e.subject_type == "claim" and e.subject_id == claim_id]
        events.sort(key=lambda e: e.event_id)
        payload["events"] = [{"event_id": e.event_id, "event_type": e.event_type,
                              "occurred_at": e.occurred_at, "actor": e.actor,
                              "payload": dict(e.payload)} for e in events]
        return payload

    @tool
    def list_claims(self, status: Optional[str] = None, member_id: Optional[str] = None,
                    pharmacy_id: Optional[str] = None, plan_id: Optional[str] = None,
                    transaction_code: Optional[str] = None, ndc_11: Optional[str] = None,
                    date_of_service_from: Optional[str] = None,
                    date_of_service_to: Optional[str] = None,
                    received_from: Optional[str] = None,
                    limit: int = 25, offset: int = 0) -> dict:
        """Page the adjudication work queue with each claim's next obligation.

        Args:
            status: adjudication_status filter.
            member_id: Member filter.
            pharmacy_id: Pharmacy filter.
            plan_id: Plan filter.
            transaction_code: Transaction code filter.
            ndc_11: NDC filter.
            date_of_service_from: Inclusive lower service date.
            date_of_service_to: Inclusive upper service date.
            received_from: Inclusive lower receipt timestamp.
            limit: Page size.
            offset: Page offset.

        Returns:
            A claims array plus a pagination envelope.
        """
        if date_of_service_from is not None:
            try:
                start = _norm_date(date_of_service_from)
            except ValueError:
                return _err("invalid_filter", "date_of_service_from must be a valid date.",
                            "date_of_service_from")
        else:
            start = None
        if date_of_service_to is not None:
            try:
                end = _norm_date(date_of_service_to)
            except ValueError:
                return _err("invalid_filter", "date_of_service_to must be a valid date.",
                            "date_of_service_to")
        else:
            end = None
        if start and end and start > end:
            return _err("invalid_filter", "date_of_service_from must not be after date_of_service_to.",
                        "date_of_service_from")
        if limit < 1:
            return _err("invalid_filter", "limit must be at least 1.", "limit")

        rows = sorted(self.config.claims.values(), key=lambda c: c.claim_id)
        if status is not None:
            rows = [c for c in rows if c.adjudication_status == status]
        if member_id is not None:
            rows = [c for c in rows if c.member_id == member_id]
        if pharmacy_id is not None:
            rows = [c for c in rows if c.pharmacy_id == pharmacy_id]
        if plan_id is not None:
            rows = [c for c in rows if c.plan_id == plan_id]
        if transaction_code is not None:
            rows = [c for c in rows if c.transaction_code == transaction_code]
        if ndc_11 is not None:
            rows = [c for c in rows if c.product_service_id == ndc_11]
        if start is not None:
            rows = [c for c in rows if c.date_of_service >= start]
        if end is not None:
            rows = [c for c in rows if c.date_of_service <= end]
        if received_from is not None:
            rows = [c for c in rows if c.received_at >= received_from]

        total = len(rows)
        page = rows[offset:offset + limit] if offset >= 0 else []
        summaries = []
        for claim in page:
            item = {
                "claim_id": claim.claim_id, "transaction_code": claim.transaction_code,
                "adjudication_status": claim.adjudication_status,
                "date_of_service": claim.date_of_service, "member_id": claim.member_id,
                "person_code": claim.person_code, "pharmacy_id": claim.pharmacy_id,
                "product_service_id": claim.product_service_id,
                "patient_pay_amount": claim.amounts.get("patient_pay_amount", 0.0),
                "total_amount_paid": claim.amounts.get("total_amount_paid", 0.0),
            }
            if claim.reject_codes:
                item["reject_codes"] = [r.code for r in claim.reject_codes]
            if claim.pde is not None and claim.pde.cms_status == "pending" \
                    and claim.pde.submitted_at is None and not claim.duplicate_of_claim_id:
                pde = self.config.pde_records.get(claim.pde.pde_id)
                if pde is not None and not pde.reversed:
                    item["next_obligation"] = {"category": "pde_submission", "due_date": pde.due_date}
            summaries.append(item)
        return {
            "claims": summaries,
            "pagination": {"total": total, "limit": limit, "offset": offset,
                           "has_more": offset + limit < total,
                           "next_offset": offset + limit if offset + limit < total else None},
        }

    @tool
    def reverse_claim(self, claim_id: str, reversal_date: Optional[str] = None,
                      reversal_reason: Optional[str] = None) -> dict:
        """Void a paid claim with a B2 reversal, restoring the member's accumulators.

        Args:
            claim_id: Paid claim to reverse.
            reversal_date: Reversal effective date; defaults to the desk clock day.
            reversal_reason: Free-text reason recorded on the reversal.

        Returns:
            The reversal record, the updated claim, the restored accumulator and the flagged PDE.
            Errors: claim_not_reversible, already_reversed, reversal_window_expired.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return _err("claim_not_found", f"Claim {claim_id!r} does not exist.", "claim_id")
        if claim.adjudication_status == "reversed":
            return _err("already_reversed", f"Claim {claim_id} has already been reversed.",
                        "claim_id", etype="conflict_error")
        if claim.adjudication_status != "paid":
            return _err("claim_not_reversible",
                        f"Claim {claim_id} has adjudication_status {claim.adjudication_status!r} and "
                        f"cannot be reversed; use resubmit_corrected_claim.",
                        "claim_id", etype="conflict_error")
        if reversal_date is not None:
            try:
                rev_date = _norm_date(reversal_date)
            except ValueError:
                return _err("invalid_request", f"reversal_date {reversal_date!r} is not a valid date.",
                            "reversal_date")
        else:
            rev_date = self._today()
        adjudicated_day = (claim.adjudicated_at or self._now())[:10]
        if _diff_days(rev_date, adjudicated_day) > self.config.desk_profile.reversal_window_days:
            return _err("reversal_window_expired",
                        f"Claim {claim_id} was adjudicated {adjudicated_day}; the reversal window is "
                        f"{self.config.desk_profile.reversal_window_days} calendar days.",
                        "reversal_date", etype="conflict_error")

        reversal_id = f"REV-{claim.claim_id[4:]}"
        event = self._prepare_event("claim.reversed", "claim", claim.claim_id, "desk:operator",
                                    {"reversal_id": reversal_id, "reversal_date": rev_date,
                                     "reversal_reason": reversal_reason or ""})
        member = self.config.members.get(self._member_key(claim.member_id, claim.person_code))
        plan = self.config.plans.get(claim.plan_id) if claim.plan_id else None
        accum = None
        if member is not None and plan is not None:
            accum = self._find_accumulator(member.member_id, member.person_code, plan.plan_id,
                                           plan.plan_year)
        if accum is not None:
            amounts = dict(claim.amounts or {})
            design = self.config.benefit_designs.get(plan.benefit_design_id)
            deductible = design.deductible_amount if design else 0.0
            threshold = design.out_of_pocket_threshold if design else 0.0
            accum.deductible_applied = _r(max(0.0, accum.deductible_applied - amounts.get(
                "amount_applied_to_periodic_deductible", 0.0)))
            accum.troop_applied = _r(max(0.0, accum.troop_applied - amounts.get("troop_amount", 0.0)))
            accum.total_drug_cost_ytd = _r(max(0.0, accum.total_drug_cost_ytd - amounts.get(
                "total_drug_cost", 0.0)))
            accum.plan_paid_ytd = _r(max(0.0, accum.plan_paid_ytd - amounts.get(
                "total_amount_paid", 0.0)))
            accum.deductible_remaining = _r(max(0.0, deductible - accum.deductible_applied))
            accum.out_of_pocket_remaining = _r(max(0.0, threshold - accum.troop_applied))
            if accum.troop_applied < threshold:
                accum.catastrophic_effective_date = None
                accum.current_phase = "initial_coverage" if accum.deductible_applied >= deductible \
                    else "deductible"
            if accum.deductible_applied < deductible and accum.troop_applied < threshold:
                accum.current_phase = "deductible"
            removed = False
            kept: List[FillHistory] = []
            for fill in reversed(accum.last_fill_history):
                if (not removed and fill.prescription_reference_number ==
                        claim.prescription_reference_number and fill.fill_number == claim.fill_number
                        and fill.last_fill_date == claim.date_of_service):
                    removed = True
                    continue
                kept.append(fill)
            kept.reverse()
            accum.last_fill_history = kept

        claim.adjudication_status = "reversed"
        claim.transaction_response_status = "C"
        claim.reversal = ReversalRecord(reversal_id=reversal_id, original_claim_id=claim.claim_id,
                                        reversal_date=rev_date, reversal_reason=reversal_reason,
                                        status="completed")
        pde_payload = None
        if claim.pde is not None:
            pde = self.config.pde_records.get(claim.pde.pde_id)
            if pde is not None:
                reversal_pde_id = None
                if pde.cms_status == "accepted" and pde.submission_date is not None:
                    reversal_pde_id = self._create_reversal_pde(pde, rev_date, claim)
                pde.reversed = True
                pde_payload = {"pde_id": pde.pde_id, "reversed": True, "cms_status": pde.cms_status,
                               "reversal_pde_id": reversal_pde_id}
        self._commit_event(event)
        return {
            "reversal": claim.reversal.model_dump(),
            "claim": {"claim_id": claim.claim_id, "adjudication_status": "reversed",
                      "transaction_response_status": "C"},
            "member_accumulator_after": None if accum is None else self._accumulator_snapshot(accum).model_dump(),
            "pde": pde_payload,
            "reversed_at": self._now(),
        }

    def _create_reversal_pde(self, original: PdeRecord, reversal_date: str, claim: Claim) -> str:
        self.config.pde_seq += 1
        pde_id = f"PDE-{self.config.pde_seq:07d}"
        reversal = PdeRecord(
            pde_id=pde_id, claim_id=original.claim_id, member_id=original.member_id,
            person_code=original.person_code, contract_id=original.contract_id,
            pbp_code=original.pbp_code, plan_year=original.plan_year, pde_date=reversal_date,
            ndc_11=original.ndc_11, quantity_dispensed=original.quantity_dispensed,
            days_supply=original.days_supply, dispensing_status_code="00",
            ingredient_cost_paid=0.0, dispensing_fee_paid=0.0, total_amount_paid=0.0,
            patient_pay_amount=0.0, low_income_cost_share_level=original.low_income_cost_share_level,
            manufacturer_discount_amount=0.0, gross_drug_cost_above_oop_threshold=False,
            troop_basis_reported=0.0, prescriber_id=claim.prescriber_id,
            prescriber_id_qualifier=claim.prescriber_id_qualifier, due_date=_add_days(reversal_date, 7),
            cms_status="pending", reversal_of_pde_id=original.pde_id)
        self.config.pde_records[pde_id] = reversal
        return pde_id

    @tool
    def resubmit_corrected_claim(self, claim_id: str, corrections: dict,
                                 resubmission_reason: str) -> dict:
        """Supersede a rejected claim with a corrected B1 that echoes the prior reject codes.

        Args:
            claim_id: Rejected claim being corrected.
            corrections: Fields to change: quantity_dispensed, days_supply, dispense_as_written,
                submission_clarification_codes, other_payers, authorization_number_submitted or
                patient_paid_amount_submitted.
            resubmission_reason: Why the claim is being resubmitted.

        Returns:
            The new 'received' claim linked by resubmission_of_claim_id. Errors: no_rejectable_state,
            missing_correction, invalid_correction.
        """
        original = self.config.claims.get(claim_id)
        if original is None:
            return _err("claim_not_found", f"Claim {claim_id!r} does not exist.", "claim_id")
        if original.adjudication_status != "rejected":
            return _err("no_rejectable_state",
                        f"Claim {claim_id} has adjudication_status {original.adjudication_status!r}; "
                        f"only a rejected claim can be resubmitted.",
                        "claim_id", etype="conflict_error")
        if not isinstance(corrections, dict) or not corrections:
            return _err("missing_correction",
                        "A corrected claim must change at least one submitted field (quantity, days "
                        "supply, DAW, submission clarification code, other payer amount, or "
                        "authorization number).", "corrections")
        allowed = {"quantity_dispensed", "days_supply", "dispense_as_written",
                   "submission_clarification_codes", "other_payers", "authorization_number_submitted",
                   "patient_paid_amount_submitted"}
        unknown = sorted(set(corrections) - allowed)
        if unknown:
            return _err("invalid_correction",
                        f"Corrections {', '.join(unknown)} are not correctable fields; accepted: "
                        f"{', '.join(sorted(allowed))}.", "corrections")
        if not resubmission_reason:
            return _err("invalid_request", "resubmission_reason is required.", "resubmission_reason")

        changed = False
        for key, value in corrections.items():
            current = getattr(original, key, None)
            if isinstance(current, list) and isinstance(value, list):
                if [c.model_dump() if hasattr(c, "model_dump") else c for c in current] != value:
                    changed = True
            elif current != value:
                changed = True
        if not changed:
            return _err("missing_correction",
                        "A corrected claim must change at least one submitted field (quantity, days "
                        "supply, DAW, submission clarification code, other payer amount, or "
                        "authorization number).", "corrections")

        payer_rows: List[OtherPayer] = []
        if "other_payers" in corrections:
            for row in corrections["other_payers"] or []:
                if not isinstance(row, dict) or "other_payer_id" not in row:
                    return _err("invalid_correction",
                                "Each other_payers entry needs other_payer_id and amount_paid.",
                                "corrections")
                try:
                    amount = float(row.get("amount_paid", 0.0))
                except (TypeError, ValueError):
                    return _err("invalid_correction", "other_payers.amount_paid must be a number.",
                                "corrections")
                if amount < 0:
                    return _err("invalid_correction", "other_payers.amount_paid must be non-negative.",
                                "corrections")
                payer_rows.append(OtherPayer(other_payer_id=str(row["other_payer_id"]),
                                             other_payer_id_qualifier=str(
                                                 row.get("other_payer_id_qualifier", "01")),
                                             benefit_type=str(row.get("benefit_type", "")),
                                             amount_paid=round(amount, 2)))

        new_claim_id, next_claim_seq = self._peek_id("CLM", "claim_seq", self.config.claims)
        payload = original.model_dump()
        payload["claim_id"] = new_claim_id
        payload["adjudication_status"] = "received"
        payload["transaction_response_status"] = None
        payload["adjudicated_at"] = None
        payload["reject_codes"] = []
        payload["reject_count"] = "0"
        payload["pricing_response"] = {}
        payload["amounts"] = {}
        payload["reversal"] = None
        payload["original_claim_id"] = None
        payload["duplicate_of_claim_id"] = None
        payload["pde"] = None
        payload["member_accumulator_after"] = None
        payload["coverage_phase_applied"] = None
        payload["additional_message_information"] = []
        payload["authorization_number_returned"] = None
        payload["received_at"] = self._now()
        payload["resubmission_of_claim_id"] = original.claim_id
        payload["resolution_of_reject_code"] = original.reject_codes[0].code if original.reject_codes else None
        payload["other_payers"] = payer_rows if "other_payers" in corrections else original.other_payers
        for key, value in corrections.items():
            if key == "other_payers":
                continue
            if key in ("quantity_dispensed", "days_supply"):
                payload[key] = value
            else:
                payload[key] = value

        try:
            new_claim = Claim(**payload)
        except Exception as exc:  # controlled refusal instead of a crash
            return _err("invalid_correction", f"Corrected claim could not be built: {exc}.", "corrections")
        for existing in self.config.claims.values():
            if (existing.prescription_reference_number == new_claim.prescription_reference_number
                    and existing.fill_number == new_claim.fill_number
                    and existing.date_of_service == new_claim.date_of_service
                    and existing.adjudication_status == "received"):
                return _err("duplicate_reference",
                            f"Rx {new_claim.prescription_reference_number} fill {new_claim.fill_number} "
                            f"dated {new_claim.date_of_service} is already received on claim "
                            f"{existing.claim_id}.", "corrections")
        self.config.claim_seq = next_claim_seq
        self.config.claims[new_claim_id] = new_claim
        self._add_event("claim.resubmitted", "claim", new_claim_id, "desk:operator",
                        {"resubmission_of_claim_id": original.claim_id,
                         "resolution_of_reject_code": new_claim.resolution_of_reject_code,
                         "resubmission_reason": resubmission_reason})
        return {
            "claim_id": new_claim_id, "transaction_code": new_claim.transaction_code,
            "adjudication_status": "received",
            "resubmission_of_claim_id": original.claim_id,
            "resolution_of_reject_code": new_claim.resolution_of_reject_code,
            "prior_reject_codes": [r.code for r in original.reject_codes],
            "authorization_number_submitted": new_claim.authorization_number_submitted,
            "quantity_dispensed": new_claim.quantity_dispensed, "days_supply": new_claim.days_supply,
            "resubmission_reason": resubmission_reason, "received_at": new_claim.received_at,
        }

    @tool
    def cancel_claim(self, claim_id: str, reason: str) -> dict:
        """Void a claim that has not yet been adjudicated.

        Args:
            claim_id: Received claim to void.
            reason: Reason recorded on the cancellation.

        Returns:
            The cancelled claim. Errors: claim_already_adjudicated.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return _err("claim_not_found", f"Claim {claim_id!r} does not exist.", "claim_id")
        if claim.adjudication_status != "received":
            return _err("claim_already_adjudicated",
                        f"Claim {claim_id} has adjudication_status {claim.adjudication_status!r}; "
                        f"use reverse_claim.",
                        "claim_id", etype="conflict_error")
        claim.adjudication_status = "cancelled"
        claim.transaction_response_status = "C"
        claim.adjudicated_at = self._now()
        self._add_event("claim.cancelled", "claim", claim.claim_id, "desk:operator",
                        {"reason": reason})
        return {"claim_id": claim.claim_id, "adjudication_status": "cancelled",
                "transaction_response_status": "C", "reason": reason, "cancelled_at": self._now()}

    # ---------------------------------------------------------------- prior authorization
    @tool
    def submit_prior_authorization(self, member_id: str, person_code: str, plan_id: str, ndc_11: str,
                                   prescriber_id: str, pa_type: str, request_source: str,
                                   requested_quantity: float, requested_days_supply: int,
                                   requested_fills: int, prescriber_id_qualifier: str = "01",
                                   step_therapy_tried: Optional[List[str]] = None,
                                   diagnosis_codes: Optional[List[str]] = None,
                                   clinical_information: Optional[str] = None,
                                   expedited: bool = False,
                                   request_date: Optional[str] = None) -> dict:
        """Open a drug prior-authorization, step-therapy, quantity-limit or exception request.

        Args:
            member_id: Requesting member.
            person_code: Family member index.
            plan_id: Plan whose clock set applies.
            ndc_11: Drug requested.
            prescriber_id: Requesting prescriber.
            pa_type: prior_authorization | step_therapy | quantity_limit | formulary_exception |
                tiering_exception | non_formulary.
            request_source: prescriber | pharmacy | member.
            requested_quantity: Quantity requested.
            requested_days_supply: Days supply requested.
            requested_fills: Fills requested.
            prescriber_id_qualifier: 01 NPI | 08 DEA | 12 state license.
            step_therapy_tried: Alternatives already tried.
            diagnosis_codes: Supporting diagnoses.
            clinical_information: Clinical justification.
            expedited: Expedited handling (72 hours).
            request_date: Request date; defaults to the desk clock day.

        Returns:
            The PA in 'submitted' or 'pended' with its decision_due_date. Errors: unknown_member,
            unknown_plan, unknown_drug, invalid_request.
        """
        member = self.config.members.get(self._member_key(member_id, person_code))
        if member is None:
            return _err("unknown_member", f"Member {member_id!r}/{person_code} is not on plan "
                                          f"{plan_id!r}.", "member_id")
        plan = self.config.plans.get(plan_id)
        if plan is None:
            return _err("unknown_plan", f"Plan {plan_id!r} does not exist.", "plan_id")
        if plan_id != member.plan_id:
            return _err("unknown_member", f"Member {member_id!r}/{person_code} is not on plan "
                                          f"{plan_id!r}; the card plan is {member.plan_id!r}.",
                        "plan_id")
        if pa_type not in _table_codes("pa_types"):
            return _err("invalid_request", f"pa_type {pa_type!r} is not a prior-authorization type; "
                                           f"accepted: {', '.join(_table_codes('pa_types'))}.", "pa_type")
        if request_source not in ("prescriber", "pharmacy", "member"):
            return _err("invalid_request", "request_source must be prescriber, pharmacy or member.",
                        "request_source")
        if prescriber_id_qualifier not in _table_codes("prescriber_id_qualifiers"):
            return _err("invalid_request",
                        f"prescriber_id_qualifier {prescriber_id_qualifier!r} is not a prescriber ID "
                        f"qualifier.", "prescriber_id_qualifier")
        if requested_quantity is None or requested_quantity <= 0 or requested_days_supply is None \
                or requested_days_supply <= 0 or requested_fills is None or requested_fills <= 0:
            return _err("invalid_request",
                        "requested_quantity, requested_days_supply and requested_fills must all be "
                        "greater than 0.", "requested_quantity")
        if request_date is not None:
            try:
                basis_date = _norm_date(request_date)
            except ValueError:
                return _err("invalid_request", f"request_date {request_date!r} is not a valid date.",
                            "request_date")
        else:
            basis_date = self._today()
        entry = self._find_formulary(plan.benefit_design_id, ndc_11, self._today())
        if entry is None and pa_type not in ("formulary_exception", "tiering_exception", "non_formulary"):
            return _err("unknown_drug", f"NDC {ndc_11!r} is not on the formulary for plan {plan_id!r}; "
                                        f"submit a formulary_exception request instead.", "ndc_11")

        documentation = bool(clinical_information) or bool(diagnosis_codes)
        if pa_type == "step_therapy" and not step_therapy_tried:
            documentation = False
        status = "submitted" if documentation else "pended"
        self.config.pa_seq += 1
        pa_id = f"PA-{self._year()}-{self.config.pa_seq:06d}"
        pa = PriorAuthorization(
            pa_id=pa_id, authorization_number=None, member_id=member_id, person_code=person_code,
            plan_id=plan_id, ndc_11=ndc_11, pa_type=pa_type, request_source=request_source,
            prescriber_id=prescriber_id, prescriber_id_qualifier=prescriber_id_qualifier,
            request_date=basis_date, requested_quantity=float(requested_quantity),
            requested_days_supply=int(requested_days_supply), requested_fills=int(requested_fills),
            expedited=bool(expedited), step_therapy_tried=list(step_therapy_tried or []),
            diagnosis_codes=list(diagnosis_codes or []), clinical_information=clinical_information or "",
            supporting_documentation_received=documentation, status=status,
            decision_due_date=self._pa_decision_due(plan, basis_date, bool(expedited)))
        self.config.prior_authorizations[pa_id] = pa
        self._add_event("pa.submitted", "prior_authorization", pa_id,
                        f"source:{request_source}", {"status": status, "ndc_11": ndc_11,
                                                     "pa_type": pa_type})
        payload = pa.model_dump()
        payload["plan_id"] = plan_id
        return payload

    @tool
    def decide_prior_authorization(self, pa_id: str, decision: str,
                                   criteria_met: Optional[List[str]] = None,
                                   approved_quantity: Optional[float] = None,
                                   approved_days_supply: Optional[int] = None,
                                   approved_fills: Optional[int] = None,
                                   effective_date: Optional[str] = None,
                                   expiration_date: Optional[str] = None,
                                   denial_reason_code: Optional[str] = None,
                                   reviewer_id: Optional[str] = None,
                                   decided_at: Optional[str] = None) -> dict:
        """Record the desk's decision on a submitted or pended prior authorization.

        Args:
            pa_id: PA to decide.
            decision: approved | denied.
            criteria_met: Criteria satisfied, on approval.
            approved_quantity: Authorized quantity.
            approved_days_supply: Authorized days supply.
            approved_fills: Authorized fill count.
            effective_date: Authorization start; defaults to the clock day.
            expiration_date: Authorization end; defaults to effective_date + 180 days.
            denial_reason_code: Reference denial reason, on denial.
            reviewer_id: Reviewer identity.
            decided_at: Decision timestamp; defaults to the desk clock day.

        Returns:
            The decided PA with its authorization number or denial notice obligation.
            Errors: pa_not_decidable, invalid_effective_window, invalid_request.
        """
        pa = self.config.prior_authorizations.get(pa_id)
        if pa is None:
            return _err("pa_not_found", f"Prior authorization {pa_id!r} does not exist.", "pa_id")
        if pa.status not in ("submitted", "pended"):
            return _err("pa_not_decidable",
                        f"Prior authorization {pa_id} already has status {pa.status!r}.", "pa_id",
                        etype="conflict_error")
        if decision not in ("approved", "denied"):
            return _err("invalid_request", "decision must be 'approved' or 'denied'.", "decision")
        today = self._today()
        if decided_at is not None:
            try:
                decision_day = _norm_date(decided_at)
            except ValueError:
                return _err("invalid_request", f"decided_at {decided_at!r} is not a valid date.",
                            "decided_at")
        else:
            decision_day = today

        if decision == "approved":
            if effective_date is not None:
                try:
                    eff = _norm_date(effective_date)
                except ValueError:
                    return _err("invalid_effective_window", f"effective_date {effective_date!r} is not a "
                                                            f"valid date.", "effective_date")
            else:
                eff = decision_day
            if expiration_date is not None:
                try:
                    exp = _norm_date(expiration_date)
                except ValueError:
                    return _err("invalid_effective_window", f"expiration_date {expiration_date!r} is not "
                                                            f"a valid date.", "expiration_date")
            else:
                exp = _add_days(eff, 180)
            if eff > exp or exp < today:
                return _err("invalid_effective_window",
                            f"Authorization window {eff}..{exp} is invalid; effective_date must not be "
                            f"after expiration_date and the window must not be in the past.",
                            "expiration_date", etype="conflict_error")
            if approved_quantity is None or approved_quantity <= 0 or approved_days_supply is None \
                    or approved_days_supply <= 0 or approved_fills is None or approved_fills <= 0:
                return _err("invalid_request",
                            "An approval needs approved_quantity, approved_days_supply and "
                            "approved_fills, all greater than 0.", "approved_quantity")
            pa.status = "approved"
            pa.approved_quantity = float(approved_quantity)
            pa.approved_days_supply = int(approved_days_supply)
            pa.approved_fills = int(approved_fills)
            pa.fills_used = 0
            pa.effective_date = eff
            pa.expiration_date = exp
            pa.criteria_met = list(criteria_met or [])
            pa.reviewer_id = reviewer_id
            pa.decision_date = decision_day
            pa.authorization_number = self._next_authorization_number()
            pa.denial_reason_code = None
            notice = {"notice_type": "approval", "notice_sent_date": decision_day,
                      "notice_delivery_method": "portal"}
        else:
            if not denial_reason_code:
                return _err("invalid_request", "A denial needs a denial_reason_code from the "
                                               "denial_reason_codes reference table.", "denial_reason_code")
            if denial_reason_code not in _table_codes("denial_reason_codes"):
                return _err("invalid_request",
                            f"denial_reason_code {denial_reason_code!r} is not a denial reason; "
                            f"accepted: {', '.join(_table_codes('denial_reason_codes'))}.",
                            "denial_reason_code")
            pa.status = "denied"
            pa.denial_reason_code = denial_reason_code
            pa.denial_notice_sent_date = decision_day
            pa.reviewer_id = reviewer_id
            pa.decision_date = decision_day
            pa.criteria_met = list(criteria_met or [])
            notice = {"notice_type": "denial", "notice_sent_date": decision_day,
                      "notice_delivery_method": "written"}

        within = pa.decision_due_date is None or decision_day <= pa.decision_due_date
        self._add_event("pa.decided", "prior_authorization", pa.pa_id,
                        f"reviewer:{reviewer_id or 'desk'}", {"decision": decision, "status": pa.status})
        return {
            "pa_id": pa.pa_id, "authorization_number": pa.authorization_number, "status": pa.status,
            "member_id": pa.member_id, "person_code": pa.person_code, "ndc_11": pa.ndc_11,
            "pa_type": pa.pa_type, "approved_quantity": pa.approved_quantity,
            "approved_days_supply": pa.approved_days_supply, "approved_fills": pa.approved_fills,
            "fills_used": pa.fills_used, "effective_date": pa.effective_date,
            "expiration_date": pa.expiration_date, "criteria_met": list(pa.criteria_met),
            "reviewer_id": pa.reviewer_id, "decision_date": pa.decision_date,
            "decision_due_date": pa.decision_due_date, "within_timeframe": within,
            "denial_reason_code": pa.denial_reason_code, "notice": notice,
        }

    def _next_authorization_number(self) -> str:
        existing = [pa.authorization_number for pa in self.config.prior_authorizations.values()
                    if pa.authorization_number]
        counter = len(existing) + 1
        while True:
            candidate = f"A{counter:010d}"
            if candidate not in existing:
                return candidate
            counter += 1

    @tool
    def get_prior_authorization(self, pa_id: Optional[str] = None,
                                authorization_number: Optional[str] = None) -> dict:
        """Read one prior authorization by pa_id or authorization number.

        Args:
            pa_id: PA identifier.
            authorization_number: 503-F3 authorization number.

        Returns:
            The PA with fills used, remaining fills, expiry window and appeal linkage.
            Errors: pa_not_found, invalid_request.
        """
        if pa_id is None and authorization_number is None:
            return _err("invalid_request", "Provide pa_id or authorization_number.", "pa_id")
        pa = None
        if pa_id is not None:
            pa = self.config.prior_authorizations.get(pa_id)
        elif authorization_number is not None:
            pa = self._find_authorization(authorization_number)
        if pa is None:
            target = pa_id if pa_id is not None else authorization_number
            param = "pa_id" if pa_id is not None else "authorization_number"
            return _err("pa_not_found", f"No prior authorization matches {param} {target!r}.", param)
        remaining = None
        if pa.approved_fills is not None:
            remaining = max(0, pa.approved_fills - pa.fills_used)
        expired = bool(pa.status == "approved" and pa.expiration_date
                       and pa.expiration_date < self._today())
        payload = pa.model_dump()
        payload["remaining_fills"] = remaining
        payload["expired_by_clock"] = expired
        return payload

    @tool
    def list_prior_authorizations(self, status: Optional[str] = None, member_id: Optional[str] = None,
                                  prescriber_id: Optional[str] = None, plan_id: Optional[str] = None,
                                  ndc_11: Optional[str] = None, due_before: Optional[str] = None,
                                  expires_before: Optional[str] = None,
                                  limit: int = 25, offset: int = 0) -> dict:
        """Page the prior-authorization ledger by status, member, prescriber, plan or dates.

        Args:
            status: PA status filter.
            member_id: Member filter.
            prescriber_id: Prescriber filter.
            plan_id: Plan filter.
            ndc_11: NDC filter.
            due_before: Decision due on or before this date.
            expires_before: Expiration on or before this date.
            limit: Page size.
            offset: Page offset.

        Returns:
            A prior_authorizations array plus a pagination envelope.
        """
        if status is not None and status not in ("submitted", "pended", "approved", "denied",
                                                 "expired", "cancelled"):
            return _err("invalid_filter", f"status {status!r} is not a valid prior authorization "
                                          f"status.", "status")
        for name, value in (("due_before", due_before), ("expires_before", expires_before)):
            if value is not None:
                try:
                    _norm_date(value)
                except ValueError:
                    return _err("invalid_filter", f"{name} must be a valid date.", name)
        rows = sorted(self.config.prior_authorizations.values(), key=lambda p: p.pa_id)
        if status is not None:
            rows = [p for p in rows if p.status == status]
        if member_id is not None:
            rows = [p for p in rows if p.member_id == member_id]
        if prescriber_id is not None:
            rows = [p for p in rows if p.prescriber_id == prescriber_id]
        if plan_id is not None:
            rows = [p for p in rows if p.plan_id == plan_id]
        if ndc_11 is not None:
            rows = [p for p in rows if p.ndc_11 == ndc_11]
        if due_before is not None:
            boundary = _norm_date(due_before)
            rows = [p for p in rows if p.decision_due_date <= boundary]
        if expires_before is not None:
            boundary = _norm_date(expires_before)
            rows = [p for p in rows if p.expiration_date is not None and p.expiration_date <= boundary]
        total = len(rows)
        page = rows[offset:offset + limit] if offset >= 0 else []
        return {
            "prior_authorizations": [{"pa_id": p.pa_id, "authorization_number": p.authorization_number,
                                      "status": p.status, "member_id": p.member_id,
                                      "person_code": p.person_code, "ndc_11": p.ndc_11,
                                      "pa_type": p.pa_type, "approved_fills": p.approved_fills,
                                      "fills_used": p.fills_used, "effective_date": p.effective_date,
                                      "expiration_date": p.expiration_date,
                                      "decision_due_date": p.decision_due_date} for p in page],
            "pagination": {"total": total, "limit": limit, "offset": offset,
                           "has_more": offset + limit < total,
                           "next_offset": offset + limit if offset + limit < total else None},
        }

    # ---------------------------------------------------------------- determinations
    @tool
    def submit_coverage_determination(self, request_type: str, level: int, member_id: str,
                                      person_code: str, plan_id: str, ndc_11: str, received_via: str,
                                      expedited: bool = False, related_pa_id: Optional[str] = None,
                                      prescriber_id: Optional[str] = None,
                                      prescriber_support_statement_received: Optional[bool] = None,
                                      supporting_information: Optional[str] = None,
                                      received_date: Optional[str] = None) -> dict:
        """Open a Part D coverage determination, exception, reconsideration or grievance.

        Args:
            request_type: coverage_determination | exception | formulary_exception | tiering_exception |
                reconsideration | grievance.
            level: 1 plan | 3 IRE reconsideration.
            member_id: Requesting member.
            person_code: Family member index.
            plan_id: Plan whose clocks apply.
            ndc_11: Drug in dispute.
            received_via: oral | written | portal | fax.
            expedited: Request expedited handling.
            related_pa_id: Prior authorization this determination concerns.
            prescriber_id: Supporting prescriber.
            prescriber_support_statement_received: Whether the prescriber support statement arrived.
            supporting_information: Narrative support.
            received_date: Clock basis date; defaults to the desk clock day.

        Returns:
            The determination in 'received' with its decision_due_date. Errors: unknown_member,
            unknown_plan, invalid_level_reference, invalid_request.
        """
        if request_type not in _table_codes("coverage_determination_request_types"):
            return _err("invalid_request",
                        f"request_type {request_type!r} is not a coverage determination request type.",
                        "request_type")
        if request_type == "redetermination":
            return _err("invalid_level_reference",
                        "A level 2 redetermination must reference a decided level 1 coverage "
                        "determination for the same member and ndc_11; use request_redetermination.",
                        "level")
        if received_via not in _table_codes("coverage_determination_received_via"):
            return _err("invalid_request", f"received_via {received_via!r} is not an intake channel; "
                                           f"accepted: {', '.join(_table_codes('coverage_determination_received_via'))}.",
                        "received_via")
        member = self.config.members.get(self._member_key(member_id, person_code))
        if member is None:
            return _err("unknown_member", f"Member {member_id!r}/{person_code} was not found.",
                        "member_id")
        plan = self.config.plans.get(plan_id)
        if plan is None:
            return _err("unknown_plan", f"Plan {plan_id!r} does not exist.", "plan_id")
        if plan_id != member.plan_id:
            return _err("unknown_member", f"Member {member_id!r}/{person_code} is not on plan "
                                          f"{plan_id!r}.", "plan_id")
        if request_type == "reconsideration" and level != 3:
            return _err("invalid_level_reference", "A reconsideration must be filed at level 3 (IRE).",
                        "level")
        if request_type != "reconsideration" and level != 1:
            return _err("invalid_level_reference",
                        "Level 1 is the only level accepted for this request type.", "level")
        if related_pa_id is not None and related_pa_id not in self.config.prior_authorizations:
            return _err("invalid_level_reference",
                        f"related_pa_id {related_pa_id!r} does not exist.", "related_pa_id")
        if received_date is not None:
            try:
                basis_date = _norm_date(received_date)
            except ValueError:
                return _err("invalid_request", f"received_date {received_date!r} is not a valid date.",
                            "received_date")
        else:
            basis_date = self._today()
        supported = bool(expedited and prescriber_support_statement_received)
        self.config.cd_seq += 1
        cd_id = f"CD-{self._year()}-{self.config.cd_seq:05d}"
        cd = CoverageDetermination(
            coverage_determination_id=cd_id, request_type=request_type, level=level,
            member_id=member_id, person_code=person_code, plan_id=plan_id,
            contract_id=plan.contract_id, ndc_11=ndc_11, related_pa_id=related_pa_id,
            received_date=basis_date, received_via=received_via, expedited=bool(expedited),
            expedited_supported=supported,
            prescriber_support_statement_received=bool(prescriber_support_statement_received),
            supporting_information=supporting_information or "", status="received",
            decision_due_date=self._coverage_determination_due(request_type, basis_date,
                                                               bool(expedited), supported))
        self.config.coverage_determinations[cd_id] = cd
        self._add_event("coverage_determination.submitted", "coverage_determination", cd_id,
                        prescriber_id or f"member:{member_id}",
                        {"request_type": request_type, "level": level, "ndc_11": ndc_11})
        return {
            "coverage_determination_id": cd_id, "request_type": request_type, "level": level,
            "member_id": member_id, "person_code": person_code, "plan_id": plan_id,
            "contract_id": plan.contract_id, "ndc_11": ndc_11, "related_pa_id": related_pa_id,
            "received_date": basis_date, "received_via": received_via, "expedited": cd.expedited,
            "expedited_supported": supported, "status": "received",
            "decision_due_date": cd.decision_due_date, "extension_used": False,
            "extension_due_date": None,
        }

    @tool
    def record_coverage_determination_decision(self, coverage_determination_id: str, decision: str,
                                               rationale: str,
                                               denial_reason: Optional[str] = None,
                                               notice_type: Optional[str] = None,
                                               notice_sent_date: Optional[str] = None,
                                               extension_days: Optional[int] = None,
                                               reviewer_id: Optional[str] = None,
                                               decided_at: Optional[str] = None) -> dict:
        """Decide a coverage determination and compute whether the decision met its clock.

        Args:
            coverage_determination_id: Determination to decide.
            decision: approved | denied | partially_approved.
            rationale: Decision rationale.
            denial_reason: Denial reason code or text.
            notice_type: Notice issued.
            notice_sent_date: Notice dispatch date; defaults to the decision date.
            extension_days: Days to extend the decision clock (capped by desk policy).
            reviewer_id: Reviewer identity.
            decided_at: Decision timestamp; defaults to the desk clock day.

        Returns:
            The decided determination with timeframe compliance and, on approval, the issued
            authorization number.
            Errors: determination_already_decided, extension_exceeds_policy, invalid_request.
        """
        cd = self.config.coverage_determinations.get(coverage_determination_id)
        if cd is None:
            return _err("coverage_determination_not_found",
                        f"Coverage determination {coverage_determination_id!r} does not exist.",
                        "coverage_determination_id")
        if cd.status not in ("received", "pended"):
            return _err("determination_already_decided",
                        f"Coverage determination {coverage_determination_id} already has status "
                        f"{cd.status!r}.", "coverage_determination_id", etype="conflict_error")
        if decision not in ("approved", "denied", "partially_approved"):
            return _err("invalid_request",
                        "decision must be approved, denied or partially_approved.", "decision")
        today = self._today()
        if decided_at is not None:
            try:
                decision_day = _norm_date(decided_at)
            except ValueError:
                return _err("invalid_request", f"decided_at {decided_at!r} is not a valid date.",
                            "decided_at")
        else:
            decision_day = today
        if notice_sent_date is not None:
            try:
                notice_day = _norm_date(notice_sent_date)
            except ValueError:
                return _err("invalid_request", f"notice_sent_date {notice_sent_date!r} is not a valid "
                                               f"date.", "notice_sent_date")
        else:
            notice_day = decision_day

        policy = self.config.desk_profile.coverage_determination_extension_policy
        if extension_days is not None:
            if extension_days < 0:
                return _err("invalid_request", "extension_days must be non-negative.", "extension_days")
            limit = policy.standard_days
            if cd.expedited and cd.expedited_supported:
                limit = min(limit, max(1, policy.expedited_hours // 24))
            if extension_days > limit:
                return _err("extension_exceeds_policy",
                            f"extension_days {extension_days} exceeds the desk policy cap of {limit} "
                            f"days ({policy.standard_days} standard days / {policy.expedited_hours} "
                            f"expedited hours).", "extension_days", etype="conflict_error")
            cd.extension_used = True
            cd.extension_due_date = _add_days(cd.decision_due_date, extension_days)

        due = cd.extension_due_date or cd.decision_due_date
        cd.status = decision
        cd.decision = rationale
        cd.rationale = rationale
        cd.denial_reason = denial_reason
        cd.notice_type = notice_type or decision
        cd.notice_sent_date = notice_day
        cd.notice_delivery_method = "portal"
        cd.reviewer_id = reviewer_id
        cd.decision_date = decision_day
        cd.closed_date = decision_day

        issued = None
        if decision in ("approved", "partially_approved") and cd.related_pa_id:
            pa = self.config.prior_authorizations.get(cd.related_pa_id)
            if pa is not None:
                if pa.authorization_number is None:
                    pa.authorization_number = self._next_authorization_number()
                pa.status = "approved"
                pa.effective_date = decision_day
                pa.expiration_date = _add_days(decision_day, 180)
                pa.approved_quantity = pa.approved_quantity or pa.requested_quantity
                pa.approved_days_supply = pa.approved_days_supply or pa.requested_days_supply
                pa.approved_fills = pa.approved_fills or pa.requested_fills
                pa.fills_used = 0
                pa.decision_date = decision_day
                pa.decision_due_date = pa.decision_due_date or decision_day
                pa.denial_reason_code = None
                pa.reviewer_id = reviewer_id
                pa.appeal = {"level": cd.level, "coverage_determination_id": cd.coverage_determination_id}
                issued = pa.authorization_number
        self._add_event("coverage_determination.decided", "coverage_determination",
                        cd.coverage_determination_id, f"reviewer:{reviewer_id or 'desk'}",
                        {"decision": decision, "within_timeframe": decision_day <= due})
        return {
            "coverage_determination_id": cd.coverage_determination_id, "status": cd.status,
            "decision": cd.decision, "decision_date": cd.decision_date,
            "decision_due_date": cd.decision_due_date, "extension_used": cd.extension_used,
            "extension_due_date": cd.extension_due_date, "within_timeframe": decision_day <= due,
            "notice": {"notice_type": cd.notice_type, "notice_sent_date": cd.notice_sent_date,
                       "notice_delivery_method": cd.notice_delivery_method},
            "reviewer_id": cd.reviewer_id, "related_pa_id": cd.related_pa_id,
            "issued_authorization_number": issued,
        }

    @tool
    def request_redetermination(self, coverage_determination_id: str, filing_party: str,
                                rationale: str, expedited: bool = False,
                                received_date: Optional[str] = None) -> dict:
        """File a level-2 Part D redetermination against a decided level-1 determination.

        Args:
            coverage_determination_id: Decided level-1 determination being appealed.
            filing_party: Who filed: member | prescriber | authorized_representative.
            rationale: Grounds for the redetermination.
            expedited: Request expedited handling (72 hours).
            received_date: Filing date; defaults to the desk clock day.

        Returns:
            The new level-2 record with its own decision clock. Errors: prior_level_not_decided,
            coverage_determination_not_found, invalid_level_reference.
        """
        cd = self.config.coverage_determinations.get(coverage_determination_id)
        if cd is None:
            return _err("coverage_determination_not_found",
                        f"Coverage determination {coverage_determination_id!r} does not exist.",
                        "coverage_determination_id")
        if cd.status not in ("approved", "denied", "partially_approved"):
            return _err("prior_level_not_decided",
                        f"Coverage determination {coverage_determination_id} is still {cd.status!r}; "
                        f"a redetermination requires a decided level 1 record.",
                        "coverage_determination_id")
        if cd.level != 1:
            return _err("invalid_level_reference",
                        f"Coverage determination {coverage_determination_id} is level {cd.level}; a "
                        f"redetermination must reference a level 1 record.",
                        "coverage_determination_id")
        if filing_party not in ("member", "prescriber", "authorized_representative"):
            return _err("invalid_request",
                        "filing_party must be member, prescriber or authorized_representative.",
                        "filing_party")
        if received_date is not None:
            try:
                basis_date = _norm_date(received_date)
            except ValueError:
                return _err("invalid_request", f"received_date {received_date!r} is not a valid date.",
                            "received_date")
        else:
            basis_date = self._today()
        plan = self.config.plans.get(cd.plan_id)
        self.config.cd_seq += 1
        new_id = f"CD-{self._year()}-{self.config.cd_seq:05d}"
        record = CoverageDetermination(
            coverage_determination_id=new_id, request_type="redetermination", level=2,
            member_id=cd.member_id, person_code=cd.person_code, plan_id=cd.plan_id,
            contract_id=cd.contract_id or (plan.contract_id if plan else None), ndc_11=cd.ndc_11,
            related_pa_id=cd.related_pa_id, received_date=basis_date, received_via="written",
            expedited=bool(expedited), expedited_supported=bool(expedited), status="received",
            decision_due_date=self._coverage_determination_due("redetermination", basis_date,
                                                               bool(expedited), bool(expedited)),
            filing_party=filing_party, rationale=rationale)
        self.config.coverage_determinations[new_id] = record
        cd.appealed_to_level = 2
        self._add_event("coverage_determination.redetermination_filed", "coverage_determination",
                        new_id, filing_party,
                        {"appealed_from": coverage_determination_id, "rationale": rationale})
        return {
            "coverage_determination_id": new_id, "request_type": "redetermination", "level": 2,
            "member_id": record.member_id, "person_code": record.person_code,
            "plan_id": record.plan_id, "ndc_11": record.ndc_11, "received_date": basis_date,
            "received_via": "written", "expedited": record.expedited, "status": "received",
            "decision_due_date": record.decision_due_date,
            "appealed_from": {"coverage_determination_id": cd.coverage_determination_id,
                              "level": cd.level, "decision": cd.decision},
        }

    # ---------------------------------------------------------------- Part D reporting
    @tool
    def submit_pde_batch(self, plan_id: Optional[str] = None, contract_id: Optional[str] = None,
                         claim_ids: Optional[List[str]] = None,
                         as_of_date: Optional[str] = None) -> dict:
        """Submit CMS PDE records for paid Part D claims not yet reported.

        Args:
            plan_id: Restrict to one plan.
            contract_id: Restrict to one CMS contract.
            claim_ids: Explicit claims to report.
            as_of_date: Reporting cutoff date; defaults to the desk clock day.

        Returns:
            Per-record CMS status with errors, plus the count of late records.
            Errors: no_reportable_claims, unknown_plan, invalid_request.
        """
        if plan_id is not None and plan_id not in self.config.plans:
            return _err("unknown_plan", f"Plan {plan_id!r} does not exist.", "plan_id")
        if as_of_date is not None:
            try:
                cutoff = _norm_date(as_of_date)
            except ValueError:
                return _err("invalid_request", f"as_of_date {as_of_date!r} is not a valid date.",
                            "as_of_date")
        else:
            cutoff = self._today()

        candidates = []
        for pde in sorted(self.config.pde_records.values(), key=lambda p: p.pde_id):
            if pde.submission_date is not None or pde.reversed or pde.cms_status != "pending":
                continue
            claim = self.config.claims.get(pde.claim_id)
            if claim is None or claim.adjudication_status != "paid":
                continue
            plan = self.config.plans.get(claim.plan_id) if claim.plan_id else None
            if plan is None or not plan.pde_reporting_enabled:
                continue
            if plan_id is not None and plan.plan_id != plan_id:
                continue
            if contract_id is not None and pde.contract_id != contract_id:
                continue
            if claim_ids is not None and pde.claim_id not in claim_ids:
                continue
            if pde.pde_date > cutoff:
                continue
            candidates.append(pde)

        if not candidates:
            scope = contract_id or plan_id or "the supplied scope"
            return _err("no_reportable_claims",
                        f"No paid Part D claims on {scope} are awaiting PDE submission.",
                        "contract_id" if contract_id else "plan_id")

        self.config.batch_seq += 1
        batch_id = f"PDE-BATCH-{cutoff}-{self.config.batch_seq:03d}"
        accepted = 0
        rejected = 0
        late = 0
        rejections = []
        for pde in candidates:
            pde.submission_date = cutoff
            pde.submission_batch_id = batch_id
            if pde.due_date < cutoff:
                pde.late_submission = True
                late += 1
            duplicate = False
            for other in self.config.pde_records.values():
                if other.pde_id == pde.pde_id:
                    continue
                if (other.claim_id == pde.claim_id and other.pde_date == pde.pde_date
                        and not other.reversed and other.cms_status == "accepted"):
                    duplicate = True
                    break
            error = None
            if pde.pde_date[:4] != str(pde.plan_year):
                error = "PDE DATE PRECEDES PLAN YEAR / NDC NOT PAYABLE"
            elif duplicate:
                error = "DUPLICATE PDE"
            if error is None:
                pde.cms_status = "accepted"
                pde.cms_error_text = None
                accepted += 1
            else:
                pde.cms_status = "rejected"
                pde.cms_error_text = error
                rejected += 1
                rejections.append({
                    "pde_id": pde.pde_id, "claim_id": pde.claim_id, "due_date": pde.due_date,
                    "days_late": max(0, _diff_days(cutoff, pde.due_date)),
                    "cms_status": "rejected", "cms_error_text": error})
            claim = self.config.claims.get(pde.claim_id)
            if claim is not None and claim.pde is not None and claim.pde.pde_id == pde.pde_id:
                claim.pde.submitted_at = cutoff
                claim.pde.cms_status = pde.cms_status
            if claim is not None:
                plan = self.config.plans.get(claim.plan_id) if claim.plan_id else None
                if plan is not None:
                    member = self.config.members.get(self._member_key(claim.member_id,
                                                                      claim.person_code))
                    plan_year = plan.plan_year
                    accum = self._find_accumulator(claim.member_id, claim.person_code, plan.plan_id,
                                                   plan_year) if member else None
                    if accum is not None and (accum.pde_reported_through is None
                                              or pde.pde_date > accum.pde_reported_through):
                        accum.pde_reported_through = pde.pde_date
        self._add_event("pde.submitted", "batch", batch_id, "desk:auto",
                        {"records_submitted": len(candidates), "accepted": accepted,
                         "rejected": rejected, "late_records": late})
        return {
            "batch_id": batch_id, "contract_id": contract_id or candidates[0].contract_id,
            "submitted_at": self._now(), "records_submitted": len(candidates),
            "accepted": accepted, "rejected": rejected, "late_records": late,
            "rejections": rejections,
        }

    @tool
    def run_price_concession_reconciliation(self, pharmacy_id: str, plan_id: str, quarter: str) -> dict:
        """Produce a quarterly pharmacy price-concession statement for a pharmacy/plan pair.

        Args:
            pharmacy_id: Pharmacy reconciled.
            plan_id: Plan reconciled.
            quarter: Quarter, e.g. '2025-Q1'.

        Returns:
            The draft statement with POS and retrospective concessions, net amounts due and the
            reconciliation due date. Errors: reconciliation_already_finalized, unknown_pharmacy,
            unknown_plan, invalid_request.
        """
        if pharmacy_id not in self.config.pharmacies:
            return _err("unknown_pharmacy", f"Pharmacy {pharmacy_id!r} does not exist.", "pharmacy_id")
        if plan_id not in self.config.plans:
            return _err("unknown_plan", f"Plan {plan_id!r} does not exist.", "plan_id")
        period = self._quarter_period(quarter)
        if period is None:
            return _err("invalid_request", f"quarter {quarter!r} must look like '2025-Q1'.",
                        "quarter")
        period_start, period_end = period

        existing = [r for r in self.config.reconciliations.values()
                    if r.pharmacy_id == pharmacy_id and r.plan_id == plan_id
                    and r.quarter.upper() == quarter.upper()]
        for recon in existing:
            if recon.status in ("finalized", "paid"):
                return _err("reconciliation_already_finalized",
                            f"A {recon.status} reconciliation already exists for pharmacy "
                            f"{pharmacy_id} / plan {plan_id} / {quarter}.",
                            "quarter", etype="conflict_error")

        claims = []
        for claim in sorted(self.config.claims.values(), key=lambda c: c.claim_id):
            if claim.adjudication_status != "paid" or claim.pharmacy_id != pharmacy_id:
                continue
            if claim.plan_id != plan_id:
                continue
            day = (claim.adjudicated_at or claim.date_of_service)[:10]
            if period_start <= day <= period_end:
                claims.append(claim)

        ingredient_total = _r(sum(c.amounts.get("ingredient_cost_paid", 0.0) for c in claims))
        fee_total = _r(sum(c.amounts.get("dispensing_fee_paid", 0.0) for c in claims))
        pos_concessions = _r(sum(max(0.0, c.amounts.get("usual_and_customary_charge", 0.0)
                                     - c.amounts.get("total_amount_paid", 0.0)
                                     - c.amounts.get("patient_pay_amount", 0.0)) for c in claims))
        retrospective = _r(ingredient_total * 0.005)
        amount_due_to_plan = retrospective
        amount_due_to_pharmacy = 0.0
        due_date = _add_days(period_end, 30)

        if existing:
            recon = existing[0]
        else:
            self.config.pcr_seq += 1
            recon = PriceConcessionReconciliation(
                reconciliation_id=f"PCR-{self.config.pcr_seq:05d}-{pharmacy_id}",
                pharmacy_id=pharmacy_id, plan_id=plan_id, quarter=quarter.upper(),
                period_start=period_start, period_end=period_end, reconciliation_due_date=due_date)
            self.config.reconciliations[recon.reconciliation_id] = recon
        recon.period_start = period_start
        recon.period_end = period_end
        recon.pos_concessions_reflected = pos_concessions
        recon.retrospective_concessions = retrospective
        recon.total_concessions = _r(pos_concessions + retrospective)
        recon.claims_count = len(claims)
        recon.total_ingredient_cost = ingredient_total
        recon.total_dispensing_fee = fee_total
        recon.amount_due_to_plan = amount_due_to_plan
        recon.amount_due_to_pharmacy = amount_due_to_pharmacy
        recon.reconciliation_due_date = due_date
        recon.status = "draft"
        self._add_event("reconciliation.drafted", "reconciliation", recon.reconciliation_id,
                        "desk:auto", {"quarter": quarter.upper(), "amount_due_to_plan": amount_due_to_plan})
        return recon.model_dump()

    @tool
    def generate_pharmacy_remittance(self, pharmacy_id: str, period_start: str, period_end: str) -> dict:
        """Build a draft remittance summing paid claims for one pharmacy over a period.

        Args:
            pharmacy_id: Payee pharmacy.
            period_start: Inclusive period start.
            period_end: Inclusive period end.

        Returns:
            The draft remittance with ingredient cost, dispensing fees, incentives and the carried
            price-concession reduction. Errors: unknown_pharmacy, invalid_period.
        """
        if pharmacy_id not in self.config.pharmacies:
            return _err("unknown_pharmacy", f"Pharmacy {pharmacy_id!r} does not exist.", "pharmacy_id")
        try:
            start = _norm_date(period_start)
        except ValueError:
            return _err("invalid_period", f"period_start {period_start!r} is not a valid date.",
                        "period_start")
        try:
            end = _norm_date(period_end)
        except ValueError:
            return _err("invalid_period", f"period_end {period_end!r} is not a valid date.", "period_end")
        if start > end:
            return _err("invalid_period", f"period_start {start} must not be after period_end {end}.",
                        "period_start")

        claims = []
        for claim in sorted(self.config.claims.values(), key=lambda c: c.claim_id):
            if claim.adjudication_status != "paid" or claim.pharmacy_id != pharmacy_id:
                continue
            day = (claim.adjudicated_at or claim.date_of_service)[:10]
            if start <= day <= end:
                claims.append(claim)

        ingredient_total = _r(sum(c.amounts.get("ingredient_cost_paid", 0.0) for c in claims))
        fee_total = _r(sum(c.amounts.get("dispensing_fee_paid", 0.0) for c in claims))
        incentive_total = _r(sum(c.amounts.get("incentive_amount_paid", 0.0) for c in claims))
        gross_paid = _r(ingredient_total + fee_total + incentive_total)
        reduction = _r(sum(recon.amount_due_to_plan for recon in self.config.reconciliations.values()
                           if recon.pharmacy_id == pharmacy_id and recon.remittance_id is None
                           and recon.status in ("draft", "finalized")
                           and recon.amount_due_to_plan > 0))
        self.config.rem_seq += 1
        remittance_id = f"REM-{self.config.rem_seq:06d}"
        remittance = PharmacyRemittance(
            remittance_id=remittance_id, pharmacy_id=pharmacy_id, period_start=start, period_end=end,
            claims_paid_count=len(claims), ingredient_cost_total=ingredient_total,
            dispensing_fee_total=fee_total, incentive_total=incentive_total, gross_paid=gross_paid,
            price_concession_reduction=reduction, net_paid=_r(gross_paid - reduction),
            claim_ids=[c.claim_id for c in claims[:5]], status="draft")
        self.config.remittances[remittance_id] = remittance
        self._add_event("remittance.drafted", "remittance", remittance_id, "desk:auto",
                        {"pharmacy_id": pharmacy_id, "claims_paid_count": len(claims)})
        return remittance.model_dump()

    @tool
    def approve_remittance(self, remittance_id: str, approver_id: Optional[str] = None) -> dict:
        """Approve a draft remittance so it can be settled by record_pharmacy_payment.

        Args:
            remittance_id: Draft remittance to approve.
            approver_id: Identity of the approving operator.

        Returns:
            The remittance in 'approved' status with its gross and net paid amounts.
            Errors: remittance_not_found, remittance_not_approvable.
        """
        remittance = self.config.remittances.get(remittance_id)
        if remittance is None:
            return _err("remittance_not_found", f"Remittance {remittance_id!r} does not exist.",
                        "remittance_id")
        if remittance.status != "draft":
            return _err("remittance_not_approvable",
                        f"Remittance {remittance_id} has status {remittance.status!r}; only a draft "
                        f"remittance can be approved.", "remittance_id", etype="conflict_error")
        remittance.status = "approved"
        self._add_event("remittance.approved", "remittance", remittance.remittance_id,
                        f"desk:{approver_id or 'operator'}",
                        {"net_paid": remittance.net_paid, "approver_id": approver_id or ""})
        payload = remittance.model_dump()
        payload["approved_by"] = approver_id
        return payload

    @tool
    def record_pharmacy_payment(self, remittance_id: str, payment_date: str, payment_method: str,
                                payment_reference: str) -> dict:
        """Settle a draft or approved remittance and link the reconciliation it discharges.

        Args:
            remittance_id: Remittance being settled.
            payment_date: Settlement date.
            payment_method: eft | check | ncpdp_batch.
            payment_reference: Payment trace reference.

        Returns:
            The paid remittance and the linked reconciliation status.
            Errors: remittance_not_payable, remittance_not_found, invalid_request.
        """
        remittance = self.config.remittances.get(remittance_id)
        if remittance is None:
            return _err("remittance_not_found", f"Remittance {remittance_id!r} does not exist.",
                        "remittance_id")
        if remittance.status == "paid":
            return _err("remittance_not_payable",
                        f"Remittance {remittance_id} already has status 'paid'.", "remittance_id",
                        etype="conflict_error")
        # A remittance covering a reversed claim must not be paid out.
        reversed_ids = [cid for cid in remittance.claim_ids
                        if cid in self.config.claims
                        and self.config.claims[cid].adjudication_status == "reversed"]
        if reversed_ids:
            return _err("remittance_not_payable",
                        f"Remittance {remittance_id} includes reversed claim(s) "
                        f"{', '.join(reversed_ids)}; regenerate the remittance before paying.",
                        "remittance_id", etype="conflict_error")
        if payment_method not in _table_codes("remittance_payment_methods"):
            return _err("invalid_request",
                        f"payment_method {payment_method!r} is not supported; accepted: "
                        f"{', '.join(_table_codes('remittance_payment_methods'))}.", "payment_method")
        if not payment_reference:
            return _err("invalid_request", "payment_reference is required.", "payment_reference")
        try:
            settled = _norm_date(payment_date)
        except ValueError:
            return _err("invalid_request", f"payment_date {payment_date!r} is not a valid date.",
                        "payment_date")

        remittance.status = "paid"
        remittance.payment_date = settled
        remittance.payment_method = payment_method
        remittance.payment_reference = payment_reference

        linked = None
        candidates = sorted([r for r in self.config.reconciliations.values()
                             if r.pharmacy_id == remittance.pharmacy_id
                             and r.status in ("draft", "finalized")
                             and r.amount_due_to_plan > 0],
                            key=lambda r: r.reconciliation_id)
        if candidates:
            recon = candidates[0]
            recon.remittance_id = remittance.remittance_id
            recon.status = "paid"
            linked = {"reconciliation_id": recon.reconciliation_id, "status": recon.status}
        self._add_event("remittance.paid", "remittance", remittance.remittance_id, "desk:operator",
                        {"payment_method": payment_method, "payment_reference": payment_reference,
                         "net_paid": remittance.net_paid})
        payload = remittance.model_dump()
        payload["reconciliation"] = linked
        return payload

    # ---------------------------------------------------------------- deadlines and compliance
    @tool
    def list_deadlines(self, category: Optional[str] = None, subject_id: Optional[str] = None,
                       due_from: Optional[str] = None, due_to: Optional[str] = None,
                       status: Optional[str] = None, limit: int = 25) -> dict:
        """Inventory every forward-looking obligation derived from the desk clock.

        Args:
            category: Deadline category filter, e.g. pde_submission.
            subject_id: Restrict to one subject identifier.
            due_from: Inclusive lower due date.
            due_to: Inclusive upper due date.
            status: open | overdue.
            limit: Page size.

        Returns:
            Deadline entries with obligation, basis_date, due_date, days_remaining, status and
            authority, plus a pagination envelope.
        """
        if limit < 1:
            return _err("invalid_filter", "limit must be at least 1.", "limit")
        rows = self._deadlines()
        if category is not None:
            known = sorted({r["category"] for r in rows})
            if category not in known:
                return _err("invalid_category", f"Deadline category {category!r} is not recognized; "
                                                f"known categories: {', '.join(known)}.", "category")
            rows = [r for r in rows if r["category"] == category]
        if subject_id is not None:
            rows = [r for r in rows if r["subject_id"] == subject_id]
        if due_from is not None:
            try:
                boundary = _norm_date(due_from)
            except ValueError:
                return _err("invalid_filter", "due_from must be a valid date.", "due_from")
            rows = [r for r in rows if r["due_date"] >= boundary]
        if due_to is not None:
            try:
                boundary = _norm_date(due_to)
            except ValueError:
                return _err("invalid_filter", "due_to must be a valid date.", "due_to")
            rows = [r for r in rows if r["due_date"] <= boundary]
        if status is not None:
            if status not in ("open", "overdue", "closed"):
                return _err("invalid_filter", "status must be open, overdue or closed.", "status")
            rows = [r for r in rows if r["status"] == status]
        total = len(rows)
        page = rows[:limit]
        return {
            "deadlines": page,
            "pagination": {"total": total, "limit": limit, "offset": 0,
                           "has_more": total > limit, "next_offset": limit if total > limit else None},
        }

    @tool
    def check_compliance(self, plan_id: Optional[str] = None, pharmacy_id: Optional[str] = None,
                         member_id: Optional[str] = None, horizon_days: int = 30,
                         include_ok: bool = False) -> dict:
        """Sweep Part D and network rules over a horizon and return findings with remediation.

        Args:
            plan_id: Scope to one plan.
            pharmacy_id: Scope to one pharmacy.
            member_id: Scope to one member.
            horizon_days: Look-ahead window in calendar days.
            include_ok: Include satisfied rules alongside findings.

        Returns:
            Findings with severity, rule, subject, detail, authority and remediation tool.
            Errors: unknown_plan, unknown_pharmacy, unknown_member, invalid_filter.
        """
        if plan_id is not None and plan_id not in self.config.plans:
            return _err("unknown_plan", f"Plan {plan_id!r} does not exist; cannot sweep compliance "
                                        f"for it.", "plan_id")
        if pharmacy_id is not None and pharmacy_id not in self.config.pharmacies:
            return _err("unknown_pharmacy", f"Pharmacy {pharmacy_id!r} does not exist.", "pharmacy_id")
        if member_id is not None and not any(m.member_id == member_id
                                             for m in self.config.members.values()):
            return _err("unknown_member", f"Member {member_id!r} does not exist.", "member_id")
        if horizon_days < 0:
            return _err("invalid_filter", "horizon_days must be non-negative.", "horizon_days")

        today = self._today()
        horizon_end = _add_days(today, horizon_days)
        findings: List[dict] = []

        def add(severity: str, rule: str, subject_type: str, subject: str, detail: str,
                authority: str, remediation: str) -> None:
            findings.append({"severity": severity, "rule": rule, "subject_type": subject_type,
                             "subject_id": subject, "detail": detail, "authority": authority,
                             "remediation": remediation})

        deadlines = self._deadlines()
        for entry in deadlines:
            if entry["category"] == "pde_submission":
                claim = self.config.claims.get(entry["subject_id"])
                if claim is None or (plan_id is not None and claim.plan_id != plan_id):
                    continue
                if entry["due_date"] < today:
                    add("violation", "pde_late_submission", "claim", entry["subject_id"],
                        f"PDE not submitted; due {entry['due_date']}, "
                        f"{abs(entry['days_remaining'])} calendar days late",
                        "CMS PDE data submission requirement (7 calendar days)", "submit_pde_batch")
                elif entry["due_date"] <= horizon_end:
                    add("at_risk", "pde_submission_due", "claim", entry["subject_id"],
                        f"PDE due {entry['due_date']}; {entry['days_remaining']} calendar days remaining",
                        "CMS PDE data submission requirement (7 calendar days)", "submit_pde_batch")
            elif entry["category"] in ("coverage_determination_decision", "grievance_response"):
                cd = self.config.coverage_determinations.get(entry["subject_id"])
                if cd is None or (plan_id is not None and cd.plan_id != plan_id):
                    continue
                if member_id is not None and cd.member_id != member_id:
                    continue
                if entry["due_date"] < today:
                    add("violation", "coverage_determination_decision_overdue",
                        "coverage_determination", entry["subject_id"],
                        f"Decision due {entry['due_date']}; still in {cd.status!r}",
                        entry["authority"], "record_coverage_determination_decision")
                elif entry["due_date"] <= horizon_end:
                    add("at_risk", "coverage_determination_decision_due", "coverage_determination",
                        entry["subject_id"],
                        f"Decision due {entry['due_date']}; still in {cd.status!r}",
                        entry["authority"], "record_coverage_determination_decision")
            elif entry["category"] == "pa_decision":
                pa = self.config.prior_authorizations.get(entry["subject_id"])
                if pa is None or (plan_id is not None and pa.plan_id != plan_id):
                    continue
                if member_id is not None and pa.member_id != member_id:
                    continue
                if entry["due_date"] < today:
                    add("violation", "pa_decision_overdue", "prior_authorization",
                        entry["subject_id"],
                        f"Decision due {entry['due_date']}; still in {pa.status!r}",
                        "42 CFR 423.568 (Part D benefit determination clock)",
                        "decide_prior_authorization")
                elif entry["due_date"] <= horizon_end:
                    add("at_risk", "pa_decision_due", "prior_authorization", entry["subject_id"],
                        f"Decision due {entry['due_date']}; still in {pa.status!r}",
                        "42 CFR 423.568 (Part D benefit determination clock)",
                        "decide_prior_authorization")
            elif entry["category"] == "member_coverage_termination":
                if member_id is not None and not entry["subject_id"].startswith(f"{member_id}/"):
                    continue
                if today <= entry["due_date"] <= horizon_end:
                    add("at_risk", "member_coverage_termination", "member", entry["subject_id"],
                        f"Member coverage ends {entry['due_date']}",
                        "plan eligibility terms", "check_member_eligibility")
            elif entry["category"] == "pharmacy_credentialing_expiry":
                if pharmacy_id is not None and entry["subject_id"] != pharmacy_id:
                    continue
                if entry["due_date"] < today:
                    add("violation", "pharmacy_credentialing_expired", "pharmacy",
                        entry["subject_id"],
                        f"Credentialing expired {entry['due_date']}; claims dated after it cannot pay",
                        "network credentialing policy", "get_pharmacy")
                elif entry["due_date"] <= horizon_end:
                    add("at_risk", "pharmacy_credentialing_expiring", "pharmacy", entry["subject_id"],
                        f"Credentialing expires {entry['due_date']}",
                        "network credentialing policy", "get_pharmacy")
            elif entry["category"] == "price_concession_reconciliation":
                recon = self.config.reconciliations.get(entry["subject_id"])
                if recon is None or (pharmacy_id is not None
                                     and recon.pharmacy_id != pharmacy_id):
                    continue
                if entry["due_date"] < today:
                    add("violation", "price_concession_reconciliation_overdue", "reconciliation",
                        entry["subject_id"],
                        f"Reconciliation due {entry['due_date']}; status {recon.status!r}",
                        "CMS CY2023 final rule (87 FR 27704)",
                        "generate_pharmacy_remittance")

        for claim in sorted(self.config.claims.values(), key=lambda c: c.claim_id):
            if claim.adjudication_status != "paid":
                continue
            if plan_id is not None and claim.plan_id != plan_id:
                continue
            if pharmacy_id is not None and claim.pharmacy_id != pharmacy_id:
                continue
            if member_id is not None and claim.member_id != member_id:
                continue
            member = self.config.members.get(self._member_key(claim.member_id, claim.person_code))
            flag = False
            if claim.authorization_number_submitted:
                pa = self._find_authorization(claim.authorization_number_submitted)
                if pa is not None and pa.expiration_date is not None \
                        and claim.date_of_service > pa.expiration_date:
                    flag = True
                    add("violation", "claim_paid_on_expired_authorization", "claim", claim.claim_id,
                        f"Claim paid on {pa.pa_id} (expired {pa.expiration_date})",
                        "plan authorization terms", "reverse_claim")
            if flag:
                continue
            pharmacy = self.config.pharmacies.get(claim.pharmacy_id)
            if pharmacy is not None:
                if (pharmacy.status == "terminated" or pharmacy.network_status == "out_of_network"
                        or claim.date_of_service > pharmacy.contract_termination_date
                        or claim.date_of_service > pharmacy.credentialing_expires_on):
                    flag = True
                    add("violation", "claim_paid_to_terminated_pharmacy", "claim", claim.claim_id,
                        f"Claim paid to pharmacy {claim.pharmacy_id} not contracted for "
                        f"{claim.date_of_service}", "network participation agreement", "reverse_claim")
            if flag:
                continue
            if member is not None and claim.date_of_service > member.coverage_termination_date:
                flag = True
                add("violation", "claim_paid_after_coverage_termination", "claim", claim.claim_id,
                    f"Claim paid for {member.member_id}/{member.person_code} after coverage ended "
                    f"{member.coverage_termination_date}", "plan eligibility terms", "reverse_claim")
            if flag:
                continue
            if member is not None and any(oi.cob_required for oi in member.other_insurance) \
                    and not claim.other_payers:
                add("violation", "missing_required_cob", "claim", claim.claim_id,
                    "Claim paid without the required other-payer (COB) segment; correct and "
                    "resubmit after reversing",
                    "42 CFR 423.462 coordination of benefits",
                    "reverse_claim, resubmit_corrected_claim")

        if include_ok:
            ok_count = 0
            for pde in sorted(self.config.pde_records.values(), key=lambda p: p.pde_id):
                if pde.cms_status == "accepted":
                    ok_count += 1
                    add("ok", "pde_submitted_on_time", "claim", pde.claim_id,
                        f"PDE {pde.pde_id} accepted for {pde.pde_date}",
                        "CMS PDE data submission requirement (7 calendar days)", "none")
            if ok_count == 0:
                add("ok", "no_open_pde_obligations", "desk", self.config.desk_profile.desk_id,
                    "No accepted PDE records in scope", "CMS PDE data submission requirement "
                    "(7 calendar days)", "none")

        findings.sort(key=lambda f: (f["severity"], f["rule"], f["subject_id"]))
        for index, finding in enumerate(findings, start=1):
            finding["finding_id"] = f"F-{index:06d}"
        return {"findings": findings,
                "scope": {"plan_id": plan_id, "pharmacy_id": pharmacy_id, "member_id": member_id,
                          "horizon_days": horizon_days, "as_of": today}}


TOOL_CLASS = PharmacyBenefitAdjudicationDesk
