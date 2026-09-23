"""MilkPoolSettlementDesk.

A dairy cooperative handler's monthly producer-settlement and Federal milk order
pool desk for FMMO Order 1 (Northeast Marketing Area, 7 CFR Part 1001):
capture farm pickups and lab tests, classify plant utilization into Classes I-IV,
wait out the Market Administrator's announcement calendar, compute the handler
value of milk and the producer-settlement-fund obligation, and pay each member a
partial then a final milk check with the prescribed statement.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, ConfigDict, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Date / arithmetic helpers (pure functions, no wall clock)
# ---------------------------------------------------------------------------

_US_HOLIDAYS = {
    "2024-01-01", "2024-01-15", "2024-02-19", "2024-05-27", "2024-06-19",
    "2024-07-04", "2024-09-02", "2024-10-14", "2024-11-11", "2024-11-28",
    "2024-12-25",
    "2025-01-01", "2025-01-20", "2025-02-17", "2025-05-26", "2025-06-19",
    "2025-07-04", "2025-09-01", "2025-10-13", "2025-11-11", "2025-11-27",
    "2025-12-25",
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-05-25", "2026-06-19",
    "2026-07-04", "2026-09-07", "2026-10-12", "2026-11-11", "2026-11-26",
    "2026-12-25",
}


def _parse(value: str) -> date:
    return date.fromisoformat(value)


def _fmt(value: date) -> str:
    return value.isoformat()


def _valid_date(value: Optional[str]) -> bool:
    if not isinstance(value, str) or len(value) != 10:
        return False
    try:
        _parse(value)
    except ValueError:
        return False
    return True


def _is_business_day(value: date) -> bool:
    return value.weekday() < 5 and value.isoformat() not in _US_HOLIDAYS


def _add_days(value: str, days: int) -> str:
    return _fmt(_parse(value) + timedelta(days=days))


def _roll_business_day(value: str) -> str:
    d = _parse(value)
    while not _is_business_day(d):
        d += timedelta(days=1)
    return _fmt(d)


def _day_gap(later: str, earlier: str) -> int:
    return (_parse(later) - _parse(earlier)).days


def _month_of(value: str) -> str:
    return value[:7]


def _valid_month(value: Optional[str]) -> bool:
    if not isinstance(value, str) or len(value) != 7 or value[4] != "-":
        return False
    try:
        year = int(value[:4])
        month = int(value[5:7])
    except ValueError:
        return False
    return 1900 <= year <= 2200 and 1 <= month <= 12


def _month_end(month: str) -> str:
    year, mon = int(month[:4]), int(month[5:7])
    if mon == 12:
        return f"{year}-12-31"
    return _fmt(date(year, mon + 1, 1) - timedelta(days=1))


def _next_month(month: str) -> str:
    year, mon = int(month[:4]), int(month[5:7])
    return f"{year + 1}-01" if mon == 12 else f"{year}-{mon + 1:02d}"


def _prev_month(month: str) -> str:
    year, mon = int(month[:4]), int(month[5:7])
    return f"{year - 1}-12" if mon == 1 else f"{year}-{mon - 1:02d}"


def _day_in_month(month: str, day: int) -> str:
    return f"{month}-{day:02d}"


def _r2(value: float) -> float:
    return float(round(value + 0.0, 2))


def _r4(value: float) -> float:
    return float(round(value + 0.0, 4))


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------

class Address(BaseModel):
    """Postal address of a producer, required on the payment statement."""

    line1: str = Field(default="", description="Street address line")
    city: str = Field(default="", description="City")
    state: str = Field(default="", description="Two-letter state code")
    postal_code: str = Field(default="", description="ZIP / postal code")


class PolicyWindows(BaseModel):
    """Every statutory day, cap and tolerance the desk's clocks derive from."""

    class_component_announcement_day: int = Field(default=5, ge=1, le=31, description="Day of the following month the eleven class/component prices are due (7 CFR 1000.53(a))")
    advanced_price_announcement_day: int = Field(default=23, ge=1, le=31, description="Day the advanced prices and pricing factors are due (7 CFR 1000.53(b))")
    ppd_announcement_day: int = Field(default=14, ge=1, le=31, description="Day after month end the PPD and uniform price are due (7 CFR 1001.62)")
    ppd_rollover_business_days: int = Field(default=2, ge=0, description="Business days the PPD announcement may roll past the 14th")
    receipts_utilization_report_day: int = Field(default=10, ge=1, le=31, description="Day of the following month the receipts and utilization report is due (7 CFR 1001.30)")
    producer_payroll_report_day: int = Field(default=20, ge=1, le=31, description="Day of the following month the producer payroll report is due")
    psf_receipt_days_after_announcement: int = Field(default=2, ge=0, description="Days after the PPD announcement funds must reach the Market Administrator (7 CFR 1001.71)")
    psf_payment_days_after_announcement: int = Field(default=4, ge=0, description="Days after the PPD announcement the handler's fund payment date falls")
    producer_partial_payment_day: int = Field(default=26, ge=1, le=31, description="Day of the delivery month the partial payment is due (7 CFR 1001.73(a)(1))")
    producer_final_payment_days_after_psf: int = Field(default=1, ge=0, description="Days after the fund payment date the final producer payment is due")
    marketing_service_assessment_max_cents_per_cwt: float = Field(default=7.0, ge=0, description="Cap on the marketing-service assessment (7 CFR 1000.86(a))")
    national_promotion_cents_per_cwt: float = Field(default=15.0, ge=0, description="Dairy promotion and research assessment (7 CFR 1150.152(a)(1))")
    qualified_program_credit_max_cents_per_cwt: float = Field(default=10.0, ge=0, description="Maximum qualified-program credit against the promotion assessment (7 CFR 1150.152(c))")
    scc_standard_thousands: float = Field(default=350.0, ge=0, description="Somatic cell count standard in thousands (7 CFR 1000.50(p)(2))")
    scc_regulatory_limit_thousands: float = Field(default=750.0, ge=0, description="Federal regulatory somatic cell count limit in thousands")
    scc_adjustment_factor: float = Field(default=0.0005, ge=0, description="Somatic cell adjustment factor (7 CFR 1000.50(p)(1))")
    overage_tolerance_pct: float = Field(default=0.5, ge=0, description="Permitted overage/loss percentage of receipts")
    diversion_limit_pct_sep_nov: float = Field(default=80.0, ge=0, le=100, description="Diversion limit September through November (7 CFR 1001.13(d)(2))")
    diversion_limit_pct_other_months: float = Field(default=90.0, ge=0, le=100, description="Diversion limit in all other months")
    drug_residue_negative_loads_for_reinstatement: int = Field(default=3, ge=0, description="Consecutive negative loads needed to clear a drug-residue hold")


class CooperativeProfile(BaseModel):
    """The authenticated handler identity and the simulated date every clock runs from."""

    cooperative_id: str = Field(default="COOP-33", description="Handler identity, e.g. COOP-33")
    legal_name: str = Field(default="Champlain Valley Milk Producers Cooperative", description="Registered cooperative name")
    order_number: str = Field(default="1", description="FMMO order number (Order 1 = Northeast)")
    order_name: str = Field(default="Northeast Marketing Area", description="Regulated marketing area name")
    cfr_part: str = Field(default="7 CFR Part 1001", description="Governing order citation")
    market_administrator_name: str = Field(default="Milk Market Administrator, Northeast Marketing Area", description="The administrator this desk files and pays")
    handler_type: str = Field(default="cooperative_association", description="Handler classification; the co-op also markets its members' milk")
    fsa_plant_numbers: List[str] = Field(default_factory=lambda: ["36-0421", "36-0422"], description="USDA plant numbers of the co-op's pool plants")
    grade_a_permits: List[str] = Field(default_factory=lambda: ["NY-A-10047", "VT-A-2214"], description="State Grade A permit numbers held by the handler")
    membership_agreement_reference: str = Field(default="MA-2024-01 Cooperative Marketing Agreement", description="Marketing contract authorizing cooperative deductions")
    pool_plant_ids: List[str] = Field(default_factory=lambda: ["PL-101", "PL-102"], description="Plants eligible for utilization recording and pooling")
    today: str = Field(default="2025-09-05", description="Simulated current date (ISO-8601) driving every announcement, deadline and lateness rule")
    policy_windows: PolicyWindows = Field(default_factory=PolicyWindows, description="Every statutory window, cap and tolerance")


class ReferenceRow(BaseModel):
    """One controlled-vocabulary or statutory-constant row."""

    table: str = Field(default="", description="Reference table name")
    code: str = Field(default="", description="Validated code")
    description: str = Field(default="", description="Human reading of the code")
    attributes: Dict[str, Union[str, float, int, bool]] = Field(default_factory=dict, description="Code-specific attributes and regulation citations")


class DeductionAuthorization(BaseModel):
    """A deduction the producer authorized in writing (7 CFR 1001.73(a)(1))."""

    code: str = Field(default="", description="Deduction code from deduction_codes")
    rate: float = Field(default=0.0, description="Rate in dollars per cwt, per pound, or flat dollars")
    basis: str = Field(default="per_cwt", description="per_cwt | per_lb | flat")
    agreement_reference: Optional[str] = Field(default=None, description="The writing that authorizes the deduction")
    effective_date: str = Field(default="", description="Date the authorization took effect")


class QualityHold(BaseModel):
    """The dated state that suspends payment eligibility after a quality breach."""

    hold_id: str = Field(default="", description="Hold identity, e.g. QH-0142-001")
    producer_id: str = Field(default="", description="Held producer")
    farm_id: Optional[str] = Field(default=None, description="Farm whose load caused the hold")
    hold_code: str = Field(default="drug_residue_positive", description="drug_residue_positive | scc_above_limit | state_hold | grade_a_suspended")
    started_date: str = Field(default="", description="Date the hold opened")
    cause_load_id: Optional[str] = Field(default=None, description="Pickup that opened the hold")
    negative_loads_since_hold: int = Field(default=0, ge=0, description="Consecutive negative drug-residue loads since the hold opened")
    required_negative_loads: int = Field(default=3, ge=0, description="Negative loads required for reinstatement")
    reinstatement_status: str = Field(default="open", description="open | testing | cleared")
    cleared_date: Optional[str] = Field(default=None, description="Date the hold cleared")


class Farm(BaseModel):
    """The pickup location that fixes pricing location, hauling and the Class I adjustment."""

    farm_id: str = Field(default="", description="Farm identity, e.g. FM-0142-01")
    producer_id: str = Field(default="", description="Owning producer")
    farm_name: str = Field(default="", description="Operating name")
    county: str = Field(default="", description="County of first physical receipt")
    state: str = Field(default="", description="Two-letter state code")
    grade_a_permit_number: str = Field(default="", description="Grade A permit for this dairy")
    location_adjustment_cents_per_cwt: float = Field(default=0.0, description="Class I location adjustment for the farm's county (7 CFR 1001.75)")
    hauling_zone: str = Field(default="", description="Zone used to pick the hauling rate")
    hauling_rate_cents_per_cwt: float = Field(default=0.0, ge=0, description="Rate applied to this farm's pounds")
    pickup_schedule: str = Field(default="daily", description="daily | every_other_day")
    tank_capacity_gallons: int = Field(default=0, ge=0, description="Farm tank size in gallons")
    active: bool = Field(default=True, description="Inactive farms refuse new pickups")


class Producer(BaseModel):
    """The settlement counterparty: payroll identity, authorizations and quality state."""

    producer_id: str = Field(default="", description="Environment id, e.g. PR-0142")
    payroll_number: str = Field(default="", description="Payroll number shown on the statement, e.g. 0142")
    name: str = Field(default="", description="Individual patron name")
    farm_business_name: str = Field(default="", description="d/b/a of the dairy operation")
    address: Address = Field(default_factory=Address, description="Mailing address required by 7 CFR 1001.73(e)(1)")
    grade_a_identifier: str = Field(default="", description="Grade A identifier assigned by a regulatory agency")
    producer_status: str = Field(default="active", description="active | suspended | pending_reinstatement | withdrawn")
    member_type: str = Field(default="member", description="member | nonmember_authorized_collect")
    membership_agreement_reference: str = Field(default="", description="Writing that authorizes deductions from this producer")
    hauling_zone: str = Field(default="", description="Default hauling zone")
    hauling_rate_cents_per_cwt: float = Field(default=0.0, ge=0, description="Default hauling rate in cents per cwt")
    deduction_authorizations: List[DeductionAuthorization] = Field(default_factory=list, description="The only deductions that may appear on a settlement")
    first_15_days_cwt: float = Field(default=0.0, ge=0, description="Derived hundredweight picked up the 1st-15th; the partial-payment base")
    month_avg_scc_thousands: float = Field(default=0.0, ge=0, description="Derived weighted month-average somatic cell count in thousands")
    quality_hold: Optional[QualityHold] = Field(default=None, description="Open quality hold, null when none")
    discontinued_shipments_before_23rd: bool = Field(default=False, description="Derived; when true no partial payment is owed for the month")


class PickupAdjustment(BaseModel):
    """Audit block written when a load is corrected."""

    adjusted_by: Optional[str] = Field(default=None, description="Actor that corrected the load")
    adjusted_date: Optional[str] = Field(default=None, description="Date of the correction")
    reason: Optional[str] = Field(default=None, description="Why the load was corrected")


class Pickup(BaseModel):
    """One farm tanker pickup - the atomic quantity the desk prices."""

    pickup_id: str = Field(default="", description="Pickup identity, e.g. PK-2025-08-0001")
    producer_id: str = Field(default="", description="Resolved from the farm")
    farm_id: str = Field(default="", description="Pickup location")
    pickup_date: str = Field(default="", description="Date picked up at the farm; fixes the month of receipt (7 CFR 1001.13(a))")
    received_date: Optional[str] = Field(default=None, description="Plant receipt date when different from the pickup date")
    route_id: Optional[str] = Field(default=None, description="Hauling route")
    truck_id: Optional[str] = Field(default=None, description="Tanker id")
    driver_name: Optional[str] = Field(default=None, description="Hauler of record")
    weight_ticket_number: Optional[str] = Field(default=None, description="Scale ticket; part of the duplicate-load key")
    pounds: float = Field(default=0.0, ge=0, description="Milk weight in pounds, greater than zero")
    temperature_f: Optional[float] = Field(default=None, description="Load temperature at receipt")
    sample_id: Optional[str] = Field(default=None, description="Link to the load sample")
    load_status: str = Field(default="pooled", description="pooled | diverted | excluded | pending")
    exclusion_code: Optional[str] = Field(default=None, description="Code from exclusion_codes when the load is excluded")
    diversion_plant_id: Optional[str] = Field(default=None, description="Plant diverted to")
    diversion_price_location: Optional[str] = Field(default=None, description="Pricing location used for diverted milk")
    pool_month: str = Field(default="", description="YYYY-MM derived from the pickup date")
    adjustment: PickupAdjustment = Field(default_factory=PickupAdjustment, description="Audit block written by update_pickup")


class RetestBlock(BaseModel):
    """A component or somatic-cell retest request recorded against a sample or month test."""

    requested_date: Optional[str] = Field(default=None, description="Date the retest was requested")
    reason: Optional[str] = Field(default=None, description="Why the result is challenged")
    split_sample_available: Optional[bool] = Field(default=None, description="Whether a retained split sample exists")
    request_status: Optional[str] = Field(default=None, description="requested | answered | withdrawn")
    disputed_basis: Optional[str] = Field(default=None, description="Component challenged")


class LabSample(BaseModel):
    """The lab evidence that turns pounds into component pounds and drives quality state."""

    sample_id: str = Field(default="", description="Sample identity, e.g. LS-2025-08-0001")
    pickup_id: Optional[str] = Field(default=None, description="Load sampled; null for composites")
    producer_id: str = Field(default="", description="Sampled producer")
    farm_id: Optional[str] = Field(default=None, description="Sampled farm")
    sample_date: str = Field(default="", description="Date the sample was drawn")
    tested_date: Optional[str] = Field(default=None, description="Date the result was reported")
    sample_type: str = Field(default="tanker_load", description="tanker_load | producer_composite | split_retained | ma_verification | bulk_tanker_check | reserve_inventory_check")
    lab: str = Field(default="cooperative_lab", description="cooperative_lab | market_administrator_lab | third_party_certified_lab")
    butterfat_pct: float = Field(default=0.0, ge=0, le=100, description="Butterfat percent")
    protein_pct: float = Field(default=0.0, ge=0, le=100, description="Protein percent")
    other_solids_pct: float = Field(default=0.0, ge=0, le=100, description="Other-solids percent")
    nonfat_solids_pct: float = Field(default=0.0, ge=0, le=100, description="Nonfat-solids percent")
    somatic_cell_count: int = Field(default=0, ge=0, description="Somatic cell count in cells per millilitre")
    somatic_cell_count_thousands: float = Field(default=0.0, ge=0, description="Somatic cell count in thousands; basis of the SCC adjustment")
    standard_plate_count: Optional[int] = Field(default=None, ge=0, description="Sanitation plate count")
    preliminary_incubation_count: Optional[int] = Field(default=None, ge=0, description="Preliminary incubation count")
    drug_residue_result: str = Field(default="not_tested", description="negative | positive | not_tested")
    result_status: str = Field(default="preliminary", description="preliminary | official | superseded")
    superseded_by: Optional[str] = Field(default=None, description="Sample id of the Market Administrator result that replaced this one")
    producer_notified_date: Optional[str] = Field(default=None, description="Date the producer was told of the result")
    retest: RetestBlock = Field(default_factory=RetestBlock, description="Retest request block")


class MissingSample(BaseModel):
    """A pooled load still lacking a usable sample."""

    pickup_id: str = Field(default="", description="Load without a usable sample")
    pickup_date: str = Field(default="", description="Date the load was picked up")
    pounds: float = Field(default=0.0, description="Pounds represented by the missing sample")


class ProducerMonthTest(BaseModel):
    """The producer's month-average test - the pricing input and settlement gate."""

    producer_id: str = Field(default="", description="Producer tested")
    month: str = Field(default="", description="YYYY-MM tested")
    pounds_sampled: float = Field(default=0.0, ge=0, description="Pounds behind the average")
    samples_used: int = Field(default=0, ge=0, description="Samples in the average")
    samples_expected: int = Field(default=0, ge=0, description="Samples required for completeness")
    weighted_butterfat_pct: float = Field(default=0.0, ge=0, description="Pounds-weighted butterfat percent")
    weighted_protein_pct: float = Field(default=0.0, ge=0, description="Pounds-weighted protein percent")
    weighted_other_solids_pct: float = Field(default=0.0, ge=0, description="Pounds-weighted other-solids percent")
    weighted_nonfat_solids_pct: float = Field(default=0.0, ge=0, description="Pounds-weighted nonfat-solids percent")
    butterfat_pounds: float = Field(default=0.0, ge=0, description="Component pounds to be priced")
    protein_pounds: float = Field(default=0.0, ge=0, description="Component pounds to be priced")
    other_solids_pounds: float = Field(default=0.0, ge=0, description="Component pounds to be priced")
    month_avg_scc_thousands: float = Field(default=0.0, ge=0, description="Average somatic cell count in thousands")
    drug_residue_loads_tested: int = Field(default=0, ge=0, description="Loads screened")
    drug_residue_positives: int = Field(default=0, ge=0, description="Loads found positive")
    test_status: str = Field(default="incomplete", description="incomplete | complete | verified | disputed")
    official_source: Optional[str] = Field(default=None, description="Which lab's result governs")
    missing_samples: List[MissingSample] = Field(default_factory=list, description="Pooled loads still without a usable sample")
    retest: RetestBlock = Field(default_factory=RetestBlock, description="Open retest request, if any")


class PoolPlant(BaseModel):
    """The regulated plant whose receipts and utilization are classified."""

    plant_id: str = Field(default="", description="Plant identity, e.g. PL-101")
    plant_name: str = Field(default="", description="Operating name")
    fsa_plant_number: str = Field(default="", description="USDA plant number")
    city: str = Field(default="", description="City")
    state: str = Field(default="", description="Two-letter state code")
    county: str = Field(default="", description="County for the location adjustment")
    pool_status: str = Field(default="pool_plant", description="pool_plant | partially_regulated | nonpool")
    location_adjustment_cents_per_cwt: float = Field(default=0.0, description="Class I location adjustment at this plant")
    reconstitutes_milk: bool = Field(default=False, description="True triggers the $1.00 per cwt reconstituted-milk deduction (7 CFR 1001.60(j))")


class PlantUtilization(BaseModel):
    """The classification of pounds into Classes I-IV that 7 CFR 1001.60 turns into value."""

    model_config = ConfigDict(populate_by_name=True)

    utilization_id: str = Field(default="", description="Row identity, e.g. UT-2025-08-PL101-0001")
    plant_id: str = Field(default="", description="Classifying plant")
    utilization_date: str = Field(default="", description="Date the milk was used")
    month: str = Field(default="", description="YYYY-MM derived from the utilization date")
    class_: str = Field(default="I", alias="class", description="I | II | III | IV")
    product_pounds: float = Field(default=0.0, ge=0, description="Product pounds reported")
    pounds_of_skim_milk: float = Field(default=0.0, ge=0, description="Skim milk pounds in the class")
    pounds_of_butterfat: float = Field(default=0.0, ge=0, description="Butterfat pounds in the class")
    pounds_of_protein: float = Field(default=0.0, ge=0, description="Protein pounds in the class")
    pounds_of_other_solids: float = Field(default=0.0, ge=0, description="Other-solids pounds in the class")
    pounds_of_nonfat_solids: float = Field(default=0.0, ge=0, description="Nonfat-solids pounds in the class")
    source: str = Field(default="producer_milk", description="producer_milk | other_pool_plant | other_source_milk | inventory_begin | inventory_end")
    receipts_cwt: Optional[float] = Field(default=None, ge=0, description="Hundredweight of producer milk received that date")
    overage_pounds: Optional[float] = Field(default=None, ge=0, description="Skim / butterfat overage (7 CFR 1001.60(e))")


class SurveyPrices(BaseModel):
    """The AMS survey prices the component price formulas are built on."""

    butter_per_lb: float = Field(default=0.0, ge=0, description="AMS AA butter survey price per pound")
    block_cheese_40lb_per_lb: float = Field(default=0.0, ge=0, description="AMS 40-lb block cheddar survey price per pound")
    dry_whey_per_lb: float = Field(default=0.0, ge=0, description="AMS dry whey survey price per pound")
    nonfat_dry_milk_per_lb: float = Field(default=0.0, ge=0, description="AMS nonfat dry milk survey price per pound")
    weekly_weeks_used: int = Field(default=5, ge=0, description="Number of survey weeks used")


class PriceAnnouncement(BaseModel):
    """The Market Administrator's published prices - the only legal source of every rate."""

    announcement_id: str = Field(default="", description="Announcement identity, e.g. ANN-2025-08-CLASS")
    order_number: str = Field(default="1", description="FMMO order number")
    month: str = Field(default="", description="The month the prices apply to (YYYY-MM)")
    kind: str = Field(default="class_component", description="advanced | class_component | producer_prices")
    announced_date: Optional[str] = Field(default=None, description="Date made public; null while scheduled")
    scheduled_date: str = Field(default="", description="Statutory day of publication")
    status: str = Field(default="scheduled", description="scheduled | announced")
    class_i_price: Optional[float] = Field(default=None, description="Class I price per cwt")
    class_i_skim_price: Optional[float] = Field(default=None, description="Class I skim milk price")
    class_i_butterfat_price: Optional[float] = Field(default=None, description="Class I butterfat price")
    class_i_base_price: Optional[float] = Field(default=None, description="Class I base price")
    class_i_differential: Optional[float] = Field(default=None, description="Class I differential applied")
    class_i_esl_adjustment: Optional[float] = Field(default=None, description="Extended-shelf-life adjuster")
    advanced_class_iii_skim_price: Optional[float] = Field(default=None, description="Advanced Class III skim milk pricing factor")
    advanced_class_iv_skim_price: Optional[float] = Field(default=None, description="Advanced Class IV skim milk pricing factor")
    advanced_butterfat_price: Optional[float] = Field(default=None, description="Advanced butterfat pricing factor")
    class_ii_skim_price: Optional[float] = Field(default=None, description="Class II skim milk price")
    class_ii_nonfat_solids_price: Optional[float] = Field(default=None, description="Class II nonfat solids price")
    class_ii_price: Optional[float] = Field(default=None, description="Class II price per cwt")
    class_ii_butterfat_price: Optional[float] = Field(default=None, description="Butterfat price plus the Class II adder")
    class_iii_price: Optional[float] = Field(default=None, description="Class III price per cwt")
    class_iii_skim_price: Optional[float] = Field(default=None, description="Class III skim milk price")
    class_iv_price: Optional[float] = Field(default=None, description="Class IV price per cwt")
    class_iv_skim_price: Optional[float] = Field(default=None, description="Class IV skim milk price")
    butterfat_price: Optional[float] = Field(default=None, description="(AA butter survey price - 0.2272) x 1.211")
    nonfat_solids_price: Optional[float] = Field(default=None, description="(NFDM survey price - 0.2393) x 0.99")
    protein_price: Optional[float] = Field(default=None, description="Block cheese formula of 7 CFR 1000.50(n)")
    other_solids_price: Optional[float] = Field(default=None, description="(dry whey survey price - 0.2668) x 1.03")
    somatic_cell_adjustment_rate: Optional[float] = Field(default=None, description="0.0005 x weighted average block cheese price, rounded to five decimals")
    producer_price_differential: Optional[float] = Field(default=None, description="The PPD settlements add to cwt; null until announced")
    statistical_uniform_price: Optional[float] = Field(default=None, description="Class III price plus the PPD")
    average_butterfat_pct: Optional[float] = Field(default=None, description="Marketwide average butterfat content")
    average_protein_pct: Optional[float] = Field(default=None, description="Marketwide average protein content")
    average_nonfat_solids_pct: Optional[float] = Field(default=None, description="Marketwide average nonfat-solids content")
    average_other_solids_pct: Optional[float] = Field(default=None, description="Marketwide average other-solids content")
    survey_prices: SurveyPrices = Field(default_factory=SurveyPrices, description="AMS survey prices behind the formulas")


class SomaticCellAdjustment(BaseModel):
    """The somatic-cell quality adjustment applied across Classes II, III and IV."""

    rate: float = Field(default=0.0, description="Announced somatic cell adjustment rate")
    market_avg_scc_thousands: float = Field(default=0.0, ge=0, description="Pooled market average somatic cell count in thousands")
    amount: float = Field(default=0.0, description="Total somatic cell adjustment dollars in the pool")


class MarketPool(BaseModel):
    """The month's handler-value and pool computation and the co-op's fund obligation."""

    pool_id: str = Field(default="", description="Pool identity, e.g. POOL-2025-08")
    month: str = Field(default="", description="YYYY-MM pooled")
    order_number: str = Field(default="1", description="FMMO order number")
    announcement_ids: List[str] = Field(default_factory=list, description="The announcements the pool was computed from")
    class_values: Dict[str, float] = Field(default_factory=dict, description="Class values keyed I, II, III, IV (7 CFR 1001.60(a)-(d))")
    overage_value: float = Field(default=0.0, description="Value of skim and butterfat overage (7 CFR 1001.60(e))")
    location_adjustment_net: float = Field(default=0.0, description="Net Class I location adjustments")
    esl_adjustment: float = Field(default=0.0, description="Extended-shelf-life adjuster")
    reconstituted_milk_deduction: float = Field(default=0.0, description="$1.00 per cwt deduction for reconstituted milk (7 CFR 1001.60(j))")
    handler_value_of_milk: float = Field(default=0.0, description="The 7 CFR 1001.71(a) total")
    producer_milk_cwt: float = Field(default=0.0, ge=0, description="Hundredweight of producer milk pooled")
    producer_butterfat_pounds: float = Field(default=0.0, ge=0, description="Producer-milk butterfat pounds")
    producer_protein_pounds: float = Field(default=0.0, ge=0, description="Producer-milk protein pounds")
    producer_other_solids_pounds: float = Field(default=0.0, ge=0, description="Producer-milk other-solids pounds")
    value_of_producer_milk: float = Field(default=0.0, description="The 7 CFR 1001.71(b)(1)-(3) value of producer milk")
    psf_settlement_amount: float = Field(default=0.0, ge=0, description="The co-op's producer-settlement-fund obligation or receivable")
    psf_direction: str = Field(default="pay_to_fund", description="pay_to_fund | receive_from_fund")
    psf_due_date: Optional[str] = Field(default=None, description="Date funds must reach the Market Administrator")
    somatic_cell_adjustment: SomaticCellAdjustment = Field(default_factory=SomaticCellAdjustment, description="Somatic cell adjustment block")
    uniform_price: Optional[float] = Field(default=None, description="Statistical uniform price echoed from the announcement")
    producer_price_differential: Optional[float] = Field(default=None, description="PPD echoed from the announcement")
    included_in_pool: bool = Field(default=True, description="False when the handler is excluded from the PPD computation for an unpaid prior fund obligation")
    exclusion_reason: Optional[str] = Field(default=None, description="UNPAID_PRIOR_FUND_OBLIGATION when excluded")
    status: str = Field(default="draft", description="draft | computed | stale")
    computed_date: str = Field(default="", description="Date the pool was computed")
    notes: str = Field(default="", description="Free-text reconciliation notes")


class SettlementLine(BaseModel):
    """One priced line of a milk check (7 CFR 1001.73(a)(2)(i)-(iv))."""

    code: str = Field(default="", description="ppd_cwt | butterfat | protein | other_solids | somatic_cell_adjustment")
    basis: str = Field(default="cwt", description="cwt | pounds")
    rate: float = Field(default=0.0, description="Rate applied to the basis")
    amount: float = Field(default=0.0, description="Dollars for this line")


class SettlementDeduction(BaseModel):
    """One deduction claimed on a milk check."""

    code: str = Field(default="", description="Deduction code from deduction_codes")
    description: str = Field(default="", description="Nature of the deduction")
    basis: str = Field(default="per_cwt", description="per_cwt | per_lb | flat")
    rate: float = Field(default=0.0, description="Rate applied")
    amount: float = Field(default=0.0, description="Dollars deducted")
    agreement_reference: Optional[str] = Field(default=None, description="The writing that authorized the deduction")


class PartialPayment(BaseModel):
    """The mid-month partial payment computed for milk received the first 15 days."""

    cwt_basis: float = Field(default=0.0, ge=0, description="First-15-days hundredweight behind the partial")
    rate_basis: str = Field(default="", description="Plain-language statement of the minimum rate")
    rate: float = Field(default=0.0, description="Lowest announced class price of the preceding month")
    amount: float = Field(default=0.0, description="Dollars due for the partial")
    due_date: Optional[str] = Field(default=None, description="The 26th of the delivery month (7 CFR 1001.73(a)(1))")
    paid_date: Optional[str] = Field(default=None, description="Date the partial was paid")
    status: str = Field(default="scheduled", description="scheduled | paid | late | not_required")


class FinalPayment(BaseModel):
    """The final settlement payment made in the following month."""

    amount: float = Field(default=0.0, description="Dollars due on the final")
    due_date: Optional[str] = Field(default=None, description="Day after the fund payment date")
    paid_date: Optional[str] = Field(default=None, description="Date the final was paid")
    status: str = Field(default="scheduled", description="scheduled | paid | late")


class SccBlock(BaseModel):
    """The somatic-cell quality block as shown on the settlement."""

    rate: float = Field(default=0.0, description="Announced somatic cell adjustment rate")
    standard_thousands: float = Field(default=350.0, ge=0, description="Somatic cell count standard in thousands")
    producer_scc_thousands: float = Field(default=0.0, ge=0, description="Producer month-average somatic cell count in thousands")
    cents_per_cwt: float = Field(default=0.0, description="Adjustment in dollars per hundredweight")


class StatementRef(BaseModel):
    """Reference to the supporting statement that accompanies the payment."""

    statement_id: str = Field(default="", description="Statement identity, e.g. STMT-2025-08-0142")
    issued_date: Optional[str] = Field(default=None, description="Date the statement was issued")
    delivery_method: str = Field(default="mail", description="mail | email | portal")


class ProducerSettlement(BaseModel):
    """One producer's milk check for one month, computed to the cent."""

    settlement_id: str = Field(default="", description="Settlement identity, e.g. STL-2025-08-0142")
    producer_id: str = Field(default="", description="Payee")
    month: str = Field(default="", description="Month settled (YYYY-MM)")
    pounds: float = Field(default=0.0, ge=0, description="Pooled pounds priced")
    cwt: float = Field(default=0.0, ge=0, description="Pounds divided by one hundred")
    butterfat_pounds: float = Field(default=0.0, ge=0, description="Component pounds priced")
    protein_pounds: float = Field(default=0.0, ge=0, description="Component pounds priced")
    other_solids_pounds: float = Field(default=0.0, ge=0, description="Component pounds priced")
    month_avg_scc_thousands: float = Field(default=0.0, ge=0, description="Somatic cell count used in the quality line")
    lines: List[SettlementLine] = Field(default_factory=list, description="Priced lines")
    gross_value: float = Field(default=0.0, description="Sum of the priced lines")
    deductions: List[SettlementDeduction] = Field(default_factory=list, description="Deductions claimed")
    total_deductions: float = Field(default=0.0, description="Sum of the deduction lines")
    prior_period_error: float = Field(default=0.0, description="Add or subtract for errors in previous payments (7 CFR 1001.73(a)(2)(v)(C))")
    partial_payment: PartialPayment = Field(default_factory=PartialPayment, description="Partial payment block")
    final_payment: FinalPayment = Field(default_factory=FinalPayment, description="Final payment block")
    somatic_cell_adjustment: SccBlock = Field(default_factory=SccBlock, description="Somatic cell adjustment block")
    net_payable: float = Field(default=0.0, description="Gross value minus deductions plus or minus the prior-period error")
    status: str = Field(default="draft", description="draft | computed | partial_paid | final_paid | adjusted")
    excluded_load_ids: List[str] = Field(default_factory=list, description="Loads removed from producer milk before pricing")
    statement: StatementRef = Field(default_factory=StatementRef, description="Supporting statement reference")


class Payment(BaseModel):
    """Every dated money movement the desk owes or receives."""

    payment_id: str = Field(default="", description="Payment identity")
    kind: str = Field(default="producer_partial", description="producer_partial | producer_final | psf_payment | psf_receipt | coop_marketing_service_remittance | promotion_assessment_remittance")
    settlement_id: Optional[str] = Field(default=None, description="Settlement paid; null for fund movements")
    pool_id: Optional[str] = Field(default=None, description="Pool the fund movement belongs to")
    producer_id: Optional[str] = Field(default=None, description="Producer paid; null for fund movements")
    amount: float = Field(default=0.0, description="Dollars moved")
    due_date: Optional[str] = Field(default=None, description="Statutory or contractual due date")
    paid_date: Optional[str] = Field(default=None, description="Date actually paid")
    status: str = Field(default="scheduled", description="scheduled | paid | late")
    method: str = Field(default="ach", description="ach | check | wire")
    confirmation_reference: Optional[str] = Field(default=None, description="Bank or administrator reference")
    note: str = Field(default="", description="Free-text note")


class ReportReceipts(BaseModel):
    """The receipt side of the monthly handler report."""

    producer_milk_cwt: float = Field(default=0.0, ge=0, description="Hundredweight of producer milk received")
    butterfat_pounds: float = Field(default=0.0, ge=0, description="Butterfat pounds in producer milk")
    protein_pounds: float = Field(default=0.0, ge=0, description="Protein pounds in producer milk")
    other_solids_pounds: float = Field(default=0.0, ge=0, description="Other-solids pounds in producer milk")
    other_source_milk_pounds: float = Field(default=0.0, ge=0, description="Milk received from other sources")
    inventory_begin_pounds: float = Field(default=0.0, ge=0, description="Beginning inventory pounds")
    inventory_end_pounds: float = Field(default=0.0, ge=0, description="Ending inventory pounds")


class ReportUtilizationLine(BaseModel):
    """One class line of the report's utilization section."""

    class_: str = Field(default="I", alias="class", description="I | II | III | IV")
    pounds_of_skim_milk: float = Field(default=0.0, ge=0, description="Skim milk pounds classified")
    pounds_of_butterfat: float = Field(default=0.0, ge=0, description="Butterfat pounds classified")
    pounds_of_protein: float = Field(default=0.0, ge=0, description="Protein pounds classified")
    pounds_of_other_solids: float = Field(default=0.0, ge=0, description="Other-solids pounds classified")

    model_config = ConfigDict(populate_by_name=True)


class PayrollSummary(BaseModel):
    """Summary figures carried on a producer payroll report."""

    producer_count: int = Field(default=0, ge=0, description="Producers paid")
    total_cwt: float = Field(default=0.0, ge=0, description="Total hundredweight settled")
    total_gross: float = Field(default=0.0, description="Total gross value")
    total_deductions: float = Field(default=0.0, description="Total deductions")
    total_net: float = Field(default=0.0, description="Total net payable")


class ValidationError(BaseModel):
    """A validation finding carried on a filed report."""

    code: str = Field(default="", description="Finding code")
    message: str = Field(default="", description="Human reading of the finding")


class HandlerReport(BaseModel):
    """What the co-op filed with the Market Administrator for a month."""

    report_id: str = Field(default="", description="Report identity, e.g. R&U-2025-08")
    kind: str = Field(default="receipts_utilization", description="receipts_utilization | producer_payroll | nmdr_drug_residue")
    month: str = Field(default="", description="Month reported (YYYY-MM)")
    due_date: str = Field(default="", description="10th day after month end for Order 1 (7 CFR 1001.30)")
    filed_date: Optional[str] = Field(default=None, description="Date filed")
    status: str = Field(default="pending", description="pending | filed | late | rejected")
    receipts: ReportReceipts = Field(default_factory=ReportReceipts, description="Receipt side of the report")
    utilization: List[ReportUtilizationLine] = Field(default_factory=list, description="Utilization side of the report")
    payroll_summary: PayrollSummary = Field(default_factory=PayrollSummary, description="Payroll summary for payroll reports")
    validation_errors: List[ValidationError] = Field(default_factory=list, description="Empty only on a clean report")
    confirmation_number: Optional[str] = Field(default=None, description="Administrator acknowledgement")


# ---------------------------------------------------------------------------
# Seed data
# ---------------------------------------------------------------------------

def _derive_prices(survey: Dict[str, float]) -> Dict[str, float]:
    """Derive every 7 CFR 1000.50 price from a set of AMS survey prices."""
    butter = survey["butter_per_lb"]
    cheese = survey["block_cheese_40lb_per_lb"]
    whey = survey["dry_whey_per_lb"]
    nfdm = survey["nonfat_dry_milk_per_lb"]
    butterfat = _r4((butter - 0.2272) * 1.211)
    nonfat_solids = _r4((nfdm - 0.2393) * 0.99)
    other_solids = _r4((whey - 0.2668) * 1.03)
    protein = _r4((cheese - 0.2519) * 1.383 + (((cheese - 0.2519) * 1.589) - 0.91 * butterfat) * 1.17)
    class3_skim = _r2(protein * 3.30 + other_solids * 6.00)
    class3 = _r2(0.965 * class3_skim + 3.5 * butterfat)
    class4_skim = _r2(nonfat_solids * 9.30)
    class4 = _r2(0.965 * class4_skim + 3.5 * butterfat)
    class2_butterfat = _r4(butterfat + 0.007)
    class2_skim = _r2(class4_skim + 0.70)
    class2 = _r2(0.965 * class2_skim + 3.5 * class2_butterfat)
    scc_rate = float(round(0.0005 * cheese, 5))
    return {
        "butterfat_price": butterfat,
        "nonfat_solids_price": nonfat_solids,
        "other_solids_price": other_solids,
        "protein_price": protein,
        "class_iii_skim_price": class3_skim,
        "class_iii_price": class3,
        "class_iv_skim_price": class4_skim,
        "class_iv_price": class4,
        "class_ii_butterfat_price": class2_butterfat,
        "class_ii_skim_price": class2_skim,
        "class_ii_price": class2,
        "somatic_cell_adjustment_rate": scc_rate,
    }


_SURVEYS: Dict[str, Dict[str, float]] = {
    "2025-06": {"butter_per_lb": 2.4600, "block_cheese_40lb_per_lb": 1.7700, "dry_whey_per_lb": 0.5400, "nonfat_dry_milk_per_lb": 1.1750},
    "2025-07": {"butter_per_lb": 2.4750, "block_cheese_40lb_per_lb": 1.7850, "dry_whey_per_lb": 0.5450, "nonfat_dry_milk_per_lb": 1.1850},
    "2025-08": {"butter_per_lb": 2.4899, "block_cheese_40lb_per_lb": 1.8000, "dry_whey_per_lb": 0.5500, "nonfat_dry_milk_per_lb": 1.2000},
    "2025-09": {"butter_per_lb": 2.5100, "block_cheese_40lb_per_lb": 1.8150, "dry_whey_per_lb": 0.5600, "nonfat_dry_milk_per_lb": 1.2100},
}

_PPD_SEED: Dict[str, Dict[str, float]] = {
    "2025-06": {"ppd": 0.38, "sup": 17.98, "abf": 3.79, "aprot": 3.08, "anfs": 8.66, "aos": 5.70},
    "2025-07": {"ppd": 0.42, "sup": 18.21, "abf": 3.82, "aprot": 3.10, "anfs": 8.70, "aos": 5.75},
}

_ANNOUNCEMENT_PRICE_FIELDS = (
    "class_i_price", "class_i_skim_price", "class_i_butterfat_price", "class_i_base_price",
    "class_i_differential", "class_i_esl_adjustment",
    "advanced_class_iii_skim_price", "advanced_class_iv_skim_price", "advanced_butterfat_price",
    "class_ii_skim_price", "class_ii_nonfat_solids_price", "class_ii_price", "class_ii_butterfat_price",
    "class_iii_price", "class_iii_skim_price", "class_iv_price", "class_iv_skim_price",
    "butterfat_price", "nonfat_solids_price", "protein_price", "other_solids_price",
    "somatic_cell_adjustment_rate", "producer_price_differential", "statistical_uniform_price",
    "average_butterfat_pct", "average_protein_pct", "average_nonfat_solids_pct",
    "average_other_solids_pct",
)


def _seed_reference_tables() -> Dict[str, ReferenceRow]:
    rows: Dict[str, ReferenceRow] = {}

    def add(table: str, code: str, description: str, attrs: Dict[str, Union[str, float, int, bool]]) -> None:
        rows[f"{table}:{code}"] = ReferenceRow(table=table, code=code, description=description, attributes=attrs)

    for num, name, part in [
        ("1", "Northeast Marketing Area", "7 CFR Part 1001"),
        ("5", "Appalachian Marketing Area", "7 CFR Part 1005"),
        ("6", "Florida Marketing Area", "7 CFR Part 1006"),
        ("7", "Southeast Marketing Area", "7 CFR Part 1007"),
        ("30", "Upper Midwest Marketing Area", "7 CFR Part 1030"),
        ("32", "Central Marketing Area", "7 CFR Part 1032"),
        ("33", "Mideast Marketing Area", "7 CFR Part 1033"),
        ("51", "California Marketing Area", "7 CFR Part 1051"),
        ("124", "Pacific Northwest Marketing Area", "7 CFR Part 1124"),
        ("126", "Southwest Marketing Area", "7 CFR Part 1126"),
        ("131", "Arizona Marketing Area", "7 CFR Part 1131"),
    ]:
        add("fmmo_orders", num, name, {"cfr_part": part})

    for code, products, priced in [
        ("I_FLUID", "whole, 2%, 1% and skim fluid milk; flavoured fluid milk; cultured buttermilk", "Class I skim price + Class I butterfat price"),
        ("I_CREAM", "fluid cream products", "Class I skim price + Class I butterfat price"),
        ("II_YOGURT", "yogurt, ice cream and frozen desserts, cottage cheese, sour cream", "Class II nonfat solids price + Class II butterfat price"),
        ("II_CREAM", "fluid cream products not in Class I", "Class II nonfat solids price + Class II butterfat price"),
        ("III_CHEESE", "cheddar, mozzarella and other hard cheeses, cream cheese", "protein price + other solids price + butterfat price"),
        ("III_BYPRODUCT", "cheese by-products priced in Class III", "protein price + other solids price + butterfat price"),
        ("IV_BUTTER", "butter", "butterfat price (plus the nonfat solids price for the skim)"),
        ("IV_NFDM", "nonfat dry milk and dry milk powders", "nonfat solids price"),
        ("IV_EVAP", "evaporated, condensed milk and other Class IV products", "nonfat solids price + butterfat price"),
        ("IV_RECONSTITUTED", "reconstituted milk made from nonfat or fluid concentrates", "nonfat solids price subject to the $1.00 per cwt deduction"),
        ("II_IV_COMPONENT", "producer milk components used in manufacturing", "component prices with the somatic cell adjustment applied"),
    ]:
        add("product_classes", code, products, {"priced_components": priced, "regulation": "7 CFR 1001.60"})

    for code, name, basis, cap, remit, written in [
        ("hauling", "Farm pickup and hauling", "per_cwt", 0.0, "cooperative", True),
        ("cooperative_marketing_service", "Marketing services performed by the association", "per_cwt", 0.0, "cooperative", True),
        ("marketing_service_assessment", "Marketing-service deduction where the Market Administrator performs the services", "per_cwt", 7.0, "market_administrator", False),
        ("national_promotion", "Dairy promotion and research assessment", "per_cwt", 15.0, "dairy_board", False),
        ("qualified_program_credit", "Credit for participation in a qualified program", "per_cwt", 10.0, "none", False),
        ("state_promotion", "State promotion assessment", "per_cwt", 0.0, "state_board", False),
        ("cooperative_dues", "Cooperative membership dues", "per_cwt", 0.0, "cooperative", True),
        ("capital_retain", "Capital retain", "per_cwt", 0.0, "cooperative", True),
        ("equity_redemption", "Equity redemption", "flat", 0.0, "cooperative", True),
        ("lab_testing_fee", "Component and somatic cell testing", "per_cwt", 0.0, "cooperative", True),
        ("quality_testing_fee", "Quality testing per load", "per_load", 0.0, "cooperative", True),
        ("advance_repayment", "Repayment of a producer advance", "flat", 0.0, "cooperative", True),
        ("prior_period_error", "Correction for an error in a previous payment", "flat", 0.0, "none", False),
        ("feed_supply_netting", "Netting of feed supplied by the cooperative", "flat", 0.0, "cooperative", True),
        ("hauling_adjustment_zone", "Hauling adjustment by zone", "per_cwt", 0.0, "cooperative", True),
        ("balancing_charge", "Balancing charge", "per_cwt", 0.0, "cooperative", True),
    ]:
        add("deduction_codes", code, name, {"basis": basis, "max_cents_per_cwt": cap, "remit_to": remit,
                                            "requires_written_authorization": written,
                                            "regulation": "7 CFR 1000.86" if code in ("marketing_service_assessment", "cooperative_marketing_service") else "7 CFR 1001.73(a)(2)"})

    for code, desc, reg in [
        ("drug_residue_positive", "Load tested positive for a drug residue", "7 CFR 1001.13 (producer milk) / NMDRD program"),
        ("not_merchantable", "Milk not merchantable", "7 CFR 1001.13"),
        ("adulterated_or_water_added", "Adulterated or water added", "7 CFR 1001.13"),
        ("temperature_abuse", "Milk received above the temperature limit", "7 CFR 1001.13"),
        ("over_diversion_limit", "Diverted beyond the seasonal diversion limit", "7 CFR 1001.13(d)(2)"),
        ("other_federal_pool", "Subject to another government entity's marketwide equalization pool", "7 CFR 1001.13(e)"),
        ("grade_a_permit_lapsed", "Grade A permit lapsed", "7 CFR 1001.13"),
        ("state_regulatory_hold", "Held by a state regulatory agency", "7 CFR 1001.13"),
        ("spilled_or_transport_loss", "Spilled or lost in transport", "7 CFR 1001.13"),
        ("tanker_failure_dumped", "Dumped because of a tanker failure", "7 CFR 1001.13"),
        ("producer_not_pooled", "Producer milk not eligible for the pool", "7 CFR 1001.13"),
        ("diverted_nonpool_ineligible", "Diverted to a nonpool plant and ineligible", "7 CFR 1001.13(d)(3)"),
        ("farm_testing_positive_beta_lactam", "Farm test positive for beta lactam", "NMDRD program"),
        ("unapproved_farm_addition", "Milk from an unapproved farm addition", "7 CFR 1001.13"),
    ]:
        add("exclusion_codes", code, desc, {"regulation_basis": reg})

    for code in ["tanker_load", "producer_composite", "split_retained", "ma_verification", "bulk_tanker_check", "reserve_inventory_check"]:
        add("sample_types", code, code.replace("_", " "), {"regulation": "7 CFR Part 1000"})
    for code in ["cooperative_lab", "market_administrator_lab", "third_party_certified_lab"]:
        add("labs", code, code.replace("_", " "), {"regulation": "7 CFR Part 1000"})
    for code in ["producer_partial", "producer_final", "psf_payment", "psf_receipt",
                 "coop_marketing_service_remittance", "promotion_assessment_remittance"]:
        add("payment_kinds", code, code.replace("_", " "), {"regulation": "7 CFR 1001.73"})
    for code in ["active", "suspended", "pending_reinstatement", "withdrawn"]:
        add("producer_statuses", code, code.replace("_", " "), {"regulation": "7 CFR 1001.13"})
    for code in ["pooled", "diverted", "excluded", "pending"]:
        add("pickup_statuses", code, code.replace("_", " "), {"regulation": "7 CFR 1001.13"})
    for code in ["draft", "computed", "partial_paid", "final_paid", "adjusted"]:
        add("settlement_statuses", code, code.replace("_", " "), {"regulation": "7 CFR 1001.73"})
    for code in ["pending", "filed", "late", "rejected"]:
        add("report_statuses", code, code.replace("_", " "), {"regulation": "7 CFR 1001.30"})
    for code in ["drug_residue_positive", "scc_above_limit", "state_hold", "grade_a_suspended"]:
        add("hold_codes", code, code.replace("_", " "), {"regulation": "7 CFR 1001.13"})

    for code, obligation, attrs in [
        ("ADVANCED_PRICE_ANNOUNCEMENT", "Class I and Class II prices and the advanced pricing factors for the following month", {"day_of_month": 23, "regulation": "7 CFR 1000.53(b)"}),
        ("CLASS_COMPONENT_PRICE_ANNOUNCEMENT", "Eleven class, component and somatic-cell prices for the preceding month", {"day_of_following_month": 5, "regulation": "7 CFR 1000.53(a)"}),
        ("RECEIPTS_UTILIZATION_REPORT", "Monthly receipts and utilization report", {"day_of_following_month": 10, "regulation": "7 CFR 1001.30"}),
        ("PRODUCER_PAYROLL_REPORT", "Monthly producer payroll report", {"day_of_following_month": 20, "regulation": "7 CFR 1001.30"}),
        ("PPD_ANNOUNCEMENT", "Producer price differential and statistical uniform price", {"day_of_following_month": 14, "rollover_business_days": 2, "regulation": "7 CFR 1001.62"}),
        ("PSF_RECEIPT", "Funds must reach the Market Administrator for the fund obligation", {"days_after_announcement": 2, "regulation": "7 CFR 1001.71"}),
        ("PSF_PAYMENT", "The handler's producer-settlement-fund payment date", {"days_after_announcement": 4, "regulation": "7 CFR 1001.72"}),
        ("PRODUCER_PARTIAL_PAYMENT", "Partial payment for milk received during the first 15 days of the month", {"day_of_month": 26, "regulation": "7 CFR 1001.73(a)(1)"}),
        ("PRODUCER_FINAL_PAYMENT", "Final settlement payment for the preceding month", {"day_of_following_month": 19, "regulation": "7 CFR 1001.73(a)(2)"}),
        ("MARKETING_SERVICE_REMITTANCE", "Remit marketing-service deductions with the per-producer statement", {"day_of_following_month": 15, "regulation": "7 CFR 1000.86(b)"}),
        ("PROMOTION_ASSESSMENT_REMITTANCE", "Remit the dairy promotion and research assessment", {"regulation": "7 CFR 1150.152"}),
        ("PRODUCER_STATEMENT_ISSUANCE", "Issue the supporting statement with each payment", {"regulation": "7 CFR 1001.73(e)"}),
        ("COMPONENT_RETEST_WINDOW", "Component retest window through the Market Administrator's laboratory", {"days": 14, "regulation": "7 CFR Part 1000"}),
        ("REINSTATEMENT_TEST", "Collect consecutive negative drug-residue loads before reinstatement", {"days": 30, "regulation": "policy_windows.drug_residue_negative_loads_for_reinstatement"}),
        ("NMDRD_REPORT", "National Milk Drug Residue Database report", {"regulation": "NMDRD reporting instructions"}),
    ]:
        add("deadline_categories", code, obligation, attrs)

    for state, county, plant, diff in [
        ("VT", "Franklin", "PL-102", 165.0),
        ("VT", "Chittenden", "PL-102", 165.0),
        ("VT", "Grand Isle", "PL-102", 165.0),
        ("NY", "Clinton", "PL-101", 190.0),
        ("NY", "Franklin", "PL-101", 190.0),
        ("NY", "St. Lawrence", "PL-101", 190.0),
        ("NY", "Essex", "PL-101", 190.0),
        ("MA", "Franklin", "PL-101", 205.0),
        ("NH", "Coos", "PL-101", 205.0),
    ]:
        add("class_i_differential_zones", f"{state}-{county}", f"{county} County, {state}",
            {"state": state, "county": county, "plant_id": plant,
             "class_i_differential_cents_per_cwt": diff,
             "source_note": "values are order-provision data (7 CFR 1000.52)"})

    for code, desc, value, reg in [
        ("grade_fat_factor", "Class price = 0.965 x skim milk price + 3.5 x butterfat price", 0.965, "7 CFR 1000.50(a),(d),(h),(j)"),
        ("butterfat_cwt_factor", "Butterfat multiplier used in the class prices", 3.5, "7 CFR 1000.50"),
        ("class3_protein_factor", "Class III skim milk price = protein price x 3.30", 3.30, "7 CFR 1000.50(i)"),
        ("class3_other_solids_factor", "Class III skim milk price = other solids price x 6.00", 6.00, "7 CFR 1000.50(i)"),
        ("class4_nonfat_solids_factor", "Class IV skim milk price = nonfat solids price x 9.30", 9.30, "7 CFR 1000.50(j)"),
        ("class2_skim_adder", "Class II skim milk price = advanced Class IV skim milk price + 0.70", 0.70, "7 CFR 1000.50(h)"),
        ("class2_butterfat_adder", "Class II butterfat price = butterfat price + 0.007", 0.007, "7 CFR 1000.50(h)"),
        ("butterfat_make_allowance", "Butter make allowance", 0.2272, "7 CFR 1000.50(l)"),
        ("butterfat_multiplier", "Butter yield multiplier", 1.211, "7 CFR 1000.50(l)"),
        ("nfdm_make_allowance", "Nonfat dry milk make allowance", 0.2393, "7 CFR 1000.50(o)"),
        ("nfdm_multiplier", "Nonfat dry milk yield multiplier", 0.99, "7 CFR 1000.50(o)"),
        ("cheese_make_allowance", "Cheese make allowance", 0.2519, "7 CFR 1000.50(n)"),
        ("protein_multiplier_a", "Protein price first multiplier", 1.383, "7 CFR 1000.50(n)"),
        ("protein_multiplier_b", "Protein price second multiplier", 1.589, "7 CFR 1000.50(n)"),
        ("protein_butterfat_factor", "Butterfat deduction used in the protein price", 0.91, "7 CFR 1000.50(n)"),
        ("protein_multiplier_c", "Protein price third multiplier", 1.17, "7 CFR 1000.50(n)"),
        ("dry_whey_make_allowance", "Dry whey make allowance", 0.2668, "7 CFR 1000.50(m)"),
        ("dry_whey_multiplier", "Dry whey yield multiplier", 1.03, "7 CFR 1000.50(m)"),
        ("scc_adjustment_factor", "Multiply 0.0005 by the weighted average block cheese price", 0.0005, "7 CFR 1000.50(p)(1)"),
        ("scc_standard_thousands", "Subtract the somatic cell count of the milk (reported in thousands) from 350", 350, "7 CFR 1000.50(p)(2)"),
        ("reconstituted_milk_deduction_per_cwt", "Deduction applied to reconstituted milk", 1.00, "7 CFR 1001.60(j)"),
        ("overage_tolerance_pct", "Permitted overage percentage of receipts", 0.5, "7 CFR 1001.60(e)"),
        ("diversion_limit_pct_sep_nov", "Diversion limit September through November", 80, "7 CFR 1001.13(d)(2)"),
        ("diversion_limit_pct_other_months", "Diversion limit in other months", 90, "7 CFR 1001.13(d)(2)"),
    ]:
        add("base_pricing_factors", code, desc, {"value": value, "regulation": reg})

    return rows


def _seed_pool_plants() -> Dict[str, PoolPlant]:
    return {
        "PL-101": PoolPlant(plant_id="PL-101", plant_name="Champlain Plant", fsa_plant_number="36-0421",
                            city="Plattsburgh", state="NY", county="Clinton", pool_status="pool_plant",
                            location_adjustment_cents_per_cwt=190.0, reconstitutes_milk=False),
        "PL-102": PoolPlant(plant_id="PL-102", plant_name="Enosburg Plant", fsa_plant_number="36-0422",
                            city="Enosburg Falls", state="VT", county="Franklin", pool_status="pool_plant",
                            location_adjustment_cents_per_cwt=165.0, reconstitutes_milk=False),
    }


def _seed_farms() -> Dict[str, Farm]:
    return {
        "FM-0142-01": Farm(farm_id="FM-0142-01", producer_id="PR-0142", farm_name="Ridge Road",
                           county="Franklin", state="VT", grade_a_permit_number="VT-A-2214",
                           location_adjustment_cents_per_cwt=165.0, hauling_zone="2",
                           hauling_rate_cents_per_cwt=35.0, pickup_schedule="every_other_day",
                           tank_capacity_gallons=2500, active=True),
        "FM-0142-02": Farm(farm_id="FM-0142-02", producer_id="PR-0142", farm_name="Ridge Road North",
                           county="Franklin", state="VT", grade_a_permit_number="VT-A-2215",
                           location_adjustment_cents_per_cwt=165.0, hauling_zone="2",
                           hauling_rate_cents_per_cwt=35.0, pickup_schedule="every_other_day",
                           tank_capacity_gallons=1800, active=True),
        "FM-0219-01": Farm(farm_id="FM-0219-01", producer_id="PR-0219", farm_name="Lakeside Dairy",
                           county="Clinton", state="NY", grade_a_permit_number="NY-A-11427",
                           location_adjustment_cents_per_cwt=190.0, hauling_zone="1",
                           hauling_rate_cents_per_cwt=30.0, pickup_schedule="daily",
                           tank_capacity_gallons=3000, active=True),
        "FM-0301-01": Farm(farm_id="FM-0301-01", producer_id="PR-0301", farm_name="Beaulieu Farm",
                           county="Franklin", state="VT", grade_a_permit_number="VT-A-3310",
                           location_adjustment_cents_per_cwt=165.0, hauling_zone="2",
                           hauling_rate_cents_per_cwt=35.0, pickup_schedule="every_other_day",
                           tank_capacity_gallons=2200, active=True),
    }


def _seed_producers() -> Dict[str, Producer]:
    return {
        "PR-0142": Producer(
            producer_id="PR-0142", payroll_number="0142", name="Glenn R. Aucoin",
            farm_business_name="Ridge Road Dairy",
            address=Address(line1="1442 Ridge Road", city="Enosburg Falls", state="VT", postal_code="05450"),
            grade_a_identifier="VT-A-2214", producer_status="active", member_type="member",
            membership_agreement_reference="MA-2024-01 Cooperative Marketing Agreement",
            hauling_zone="2", hauling_rate_cents_per_cwt=35.0,
            deduction_authorizations=[
                DeductionAuthorization(code="hauling", rate=0.35, basis="per_cwt",
                                       agreement_reference="MA-2024-01 §4.2", effective_date="2025-01-01"),
                DeductionAuthorization(code="cooperative_marketing_service", rate=0.10, basis="per_cwt",
                                       agreement_reference="MA-2024-01 §5.1", effective_date="2025-01-01"),
                DeductionAuthorization(code="national_promotion", rate=0.15, basis="per_cwt",
                                       agreement_reference=None, effective_date="2025-01-01"),
                DeductionAuthorization(code="qualified_program_credit", rate=0.05, basis="per_cwt",
                                       agreement_reference=None, effective_date="2025-01-01"),
                DeductionAuthorization(code="lab_testing_fee", rate=0.02, basis="per_cwt",
                                       agreement_reference="MA-2024-01 §6.4", effective_date="2025-01-01"),
            ]),
        "PR-0219": Producer(
            producer_id="PR-0219", payroll_number="0219", name="Marlene D. Thibault",
            farm_business_name="Lakeside Dairy LLC",
            address=Address(line1="88 Lakeside Lane", city="Champlain", state="NY", postal_code="12919"),
            grade_a_identifier="NY-A-11427", producer_status="active", member_type="member",
            membership_agreement_reference="MA-2024-01 Cooperative Marketing Agreement",
            hauling_zone="1", hauling_rate_cents_per_cwt=30.0,
            deduction_authorizations=[
                DeductionAuthorization(code="hauling", rate=0.30, basis="per_cwt",
                                       agreement_reference="MA-2024-01 §4.2", effective_date="2025-01-01"),
                DeductionAuthorization(code="cooperative_marketing_service", rate=0.10, basis="per_cwt",
                                       agreement_reference="MA-2024-01 §5.1", effective_date="2025-01-01"),
                DeductionAuthorization(code="national_promotion", rate=0.15, basis="per_cwt",
                                       agreement_reference=None, effective_date="2025-01-01"),
            ]),
        "PR-0301": Producer(
            producer_id="PR-0301", payroll_number="0301", name="Orin P. Beaulieu",
            farm_business_name="Beaulieu Farm",
            address=Address(line1="512 Beaulieu Road", city="Sheldon", state="VT", postal_code="05483"),
            grade_a_identifier="VT-A-3310", producer_status="active", member_type="member",
            membership_agreement_reference="MA-2024-01 Cooperative Marketing Agreement",
            hauling_zone="2", hauling_rate_cents_per_cwt=35.0,
            deduction_authorizations=[
                DeductionAuthorization(code="hauling", rate=0.35, basis="per_cwt",
                                       agreement_reference="MA-2024-01 §4.2", effective_date="2025-01-01"),
                DeductionAuthorization(code="cooperative_marketing_service", rate=0.08, basis="per_cwt",
                                       agreement_reference="MA-2024-01 §5.1", effective_date="2025-01-01"),
                DeductionAuthorization(code="national_promotion", rate=0.15, basis="per_cwt",
                                       agreement_reference=None, effective_date="2025-01-01"),
            ]),
    }


_PICKUP_PLAN: List[tuple] = [
    ("2025-07", "PR-0142", "FM-0142-01", "03", 100000.0),
    ("2025-07", "PR-0142", "FM-0142-01", "10", 100000.0),
    ("2025-07", "PR-0142", "FM-0142-01", "17", 100000.0),
    ("2025-07", "PR-0142", "FM-0142-01", "24", 100000.0),
    ("2025-07", "PR-0219", "FM-0219-01", "05", 100000.0),
    ("2025-07", "PR-0219", "FM-0219-01", "15", 100000.0),
    ("2025-07", "PR-0219", "FM-0219-01", "25", 100000.0),
    ("2025-07", "PR-0301", "FM-0301-01", "07", 100000.0),
    ("2025-07", "PR-0301", "FM-0301-01", "17", 100000.0),
    ("2025-07", "PR-0301", "FM-0301-01", "27", 100000.0),
    ("2025-08", "PR-0142", "FM-0142-01", "03", 100000.0),
    ("2025-08", "PR-0142", "FM-0142-01", "10", 100000.0),
    ("2025-08", "PR-0142", "FM-0142-01", "17", 100000.0),
    ("2025-08", "PR-0142", "FM-0142-01", "24", 100000.0),
    ("2025-08", "PR-0219", "FM-0219-01", "05", 100000.0),
    ("2025-08", "PR-0219", "FM-0219-01", "15", 100000.0),
    ("2025-08", "PR-0219", "FM-0219-01", "25", 100000.0),
    ("2025-08", "PR-0301", "FM-0301-01", "07", 100000.0),
    ("2025-08", "PR-0301", "FM-0301-01", "17", 100000.0),
    ("2025-08", "PR-0301", "FM-0301-01", "27", 100000.0),
]

_SAMPLE_PROFILE: Dict[str, Dict[str, float]] = {
    "PR-0142": {"butterfat_pct": 3.80, "protein_pct": 3.10, "other_solids_pct": 5.70,
                "nonfat_solids_pct": 8.80, "somatic_cell_count": 192000},
    "PR-0219": {"butterfat_pct": 3.65, "protein_pct": 3.02, "other_solids_pct": 5.55,
                "nonfat_solids_pct": 8.60, "somatic_cell_count": 812000},
    "PR-0301": {"butterfat_pct": 3.90, "protein_pct": 3.20, "other_solids_pct": 5.85,
                "nonfat_solids_pct": 8.95, "somatic_cell_count": 412000},
}


def _seed_pickups() -> Dict[str, Pickup]:
    pickups, _samples, _c = _build_volume_seed()
    return pickups


def _seed_samples() -> Dict[str, LabSample]:
    _pickups, samples, _c = _build_volume_seed()
    return samples


def _build_volume_seed():
    pickups: Dict[str, Pickup] = {}
    samples: Dict[str, LabSample] = {}
    counter = 0
    for i, (month, producer_id, farm_id, day, pounds) in enumerate(_PICKUP_PLAN):
        counter += 1
        pickup_id = f"PK-{month}-{counter:04d}"
        sample_id = f"LS-{month}-{counter:04d}"
        pickup_date = f"{month}-{day}"
        drug = "positive" if (month == "2025-08" and producer_id == "PR-0142" and day == "24") else "negative"
        pickups[pickup_id] = Pickup(
            pickup_id=pickup_id, producer_id=producer_id, farm_id=farm_id,
            pickup_date=pickup_date, received_date=pickup_date,
            route_id=f"R-{(i % 4) + 1}", truck_id=f"T-{100 + i}",
            driver_name="M. Bouchard" if i % 2 == 0 else "J. Cote",
            weight_ticket_number=f"WT-{80000 + counter}", pounds=pounds,
            temperature_f=38.2, sample_id=sample_id, load_status="pooled",
            pool_month=month)
        profile = _SAMPLE_PROFILE[producer_id]
        samples[sample_id] = LabSample(
            sample_id=sample_id, pickup_id=pickup_id, producer_id=producer_id, farm_id=farm_id,
            sample_date=pickup_date, tested_date=pickup_date, sample_type="tanker_load",
            lab="cooperative_lab",
            butterfat_pct=profile["butterfat_pct"], protein_pct=profile["protein_pct"],
            other_solids_pct=profile["other_solids_pct"], nonfat_solids_pct=profile["nonfat_solids_pct"],
            somatic_cell_count=int(profile["somatic_cell_count"]),
            somatic_cell_count_thousands=round(profile["somatic_cell_count"] / 1000.0, 2),
            standard_plate_count=4200, preliminary_incubation_count=60,
            drug_residue_result=drug, result_status="official",
            producer_notified_date=pickup_date)
    counters = {"pickups": counter, "lab_samples": counter, "utilization": 8, "quality_holds": 0}
    return pickups, samples, counters


def _seed_utilization() -> Dict[str, PlantUtilization]:
    rows: Dict[str, PlantUtilization] = {}
    plan = [
        ("I", 498000.0, 18000.0, 0.0, 0.0, 0.0, 10000.0, 0.0),
        ("II", 79000.0, 3000.0, 0.0, 0.0, 0.0, None, 0.0),
        ("III", 250000.0, 9000.0, 8000.0, 14000.0, 22000.0, None, 40.0),
        ("IV", 135000.0, 5000.0, 0.0, 0.0, 12000.0, None, 0.0),
    ]
    counter = 0
    for month in ("2025-07", "2025-08"):
        for cls, skim, bf, protein, other, nfs, receipts, overage in plan:
            counter += 1
            uid = f"UT-{month}-PL101-{counter:04d}"
            rows[uid] = PlantUtilization(
                utilization_id=uid, plant_id="PL-101", utilization_date=_month_end(month), month=month,
                class_=cls, product_pounds=round(skim + bf, 4),
                pounds_of_skim_milk=skim, pounds_of_butterfat=bf,
                pounds_of_protein=protein, pounds_of_other_solids=other,
                pounds_of_nonfat_solids=nfs, source="producer_milk",
                receipts_cwt=receipts, overage_pounds=overage)
    return rows


def _seed_announcements() -> Dict[str, PriceAnnouncement]:
    today = "2025-09-05"
    out: Dict[str, PriceAnnouncement] = {}
    for month in ("2025-06", "2025-07", "2025-08", "2025-09"):
        survey = _SURVEYS[month]
        prices = _derive_prices(survey)
        adv_scheduled = f"{month}-23"
        class_scheduled = f"{_next_month(month)}-05"
        ppd_scheduled = f"{_next_month(month)}-14"

        def status_of(scheduled: str) -> Optional[str]:
            return scheduled if scheduled <= today else None

        adv = PriceAnnouncement(
            announcement_id=f"ANN-{month}-ADV", order_number="1", month=month, kind="advanced",
            scheduled_date=adv_scheduled, announced_date=status_of(adv_scheduled),
            status="announced" if status_of(adv_scheduled) else "scheduled",
            class_i_differential=1.65, class_i_esl_adjustment=0.0,
            advanced_class_iii_skim_price=prices["class_iii_skim_price"],
            advanced_class_iv_skim_price=prices["class_iv_skim_price"],
            advanced_butterfat_price=prices["butterfat_price"],
            class_i_skim_price=_r2(max(prices["class_iii_skim_price"], prices["class_iv_skim_price"]) + 1.65),
            class_i_butterfat_price=_r4(prices["butterfat_price"] + 1.65),
            class_i_base_price=_r2(0.965 * max(prices["class_iii_skim_price"], prices["class_iv_skim_price"]) + 3.5 * prices["butterfat_price"]),
            class_ii_skim_price=prices["class_ii_skim_price"],
            class_ii_nonfat_solids_price=_r4(prices["class_ii_skim_price"] / 9.30),
            survey_prices=SurveyPrices(**survey, weekly_weeks_used=5))
        adv.class_i_price = _r2(0.965 * adv.class_i_skim_price + 3.5 * adv.class_i_butterfat_price)
        out[adv.announcement_id] = adv

        cls_ann = PriceAnnouncement(
            announcement_id=f"ANN-{month}-CLASS", order_number="1", month=month, kind="class_component",
            scheduled_date=class_scheduled, announced_date=status_of(class_scheduled),
            status="announced" if status_of(class_scheduled) else "scheduled",
            class_i_price=adv.class_i_price, class_i_skim_price=adv.class_i_skim_price,
            class_i_butterfat_price=adv.class_i_butterfat_price,
            class_i_base_price=adv.class_i_base_price, class_i_differential=1.65,
            class_i_esl_adjustment=0.0,
            class_ii_price=prices["class_ii_price"],
            class_ii_butterfat_price=prices["class_ii_butterfat_price"],
            class_ii_skim_price=prices["class_ii_skim_price"],
            class_ii_nonfat_solids_price=adv.class_ii_nonfat_solids_price,
            class_iii_price=prices["class_iii_price"],
            class_iii_skim_price=prices["class_iii_skim_price"],
            class_iv_price=prices["class_iv_price"],
            class_iv_skim_price=prices["class_iv_skim_price"],
            butterfat_price=prices["butterfat_price"],
            nonfat_solids_price=prices["nonfat_solids_price"],
            protein_price=prices["protein_price"],
            other_solids_price=prices["other_solids_price"],
            somatic_cell_adjustment_rate=prices["somatic_cell_adjustment_rate"],
            survey_prices=SurveyPrices(**survey, weekly_weeks_used=5))
        out[cls_ann.announcement_id] = cls_ann

        ppd_seed = _PPD_SEED.get(month)
        ppd = PriceAnnouncement(
            announcement_id=f"ANN-{month}-PPD", order_number="1", month=month, kind="producer_prices",
            scheduled_date=ppd_scheduled, announced_date=status_of(ppd_scheduled),
            status="announced" if status_of(ppd_scheduled) else "scheduled",
            survey_prices=SurveyPrices(**survey, weekly_weeks_used=5))
        if ppd.announced_date and ppd_seed:
            ppd.producer_price_differential = ppd_seed["ppd"]
            ppd.statistical_uniform_price = ppd_seed["sup"]
            ppd.average_butterfat_pct = ppd_seed["abf"]
            ppd.average_protein_pct = ppd_seed["aprot"]
            ppd.average_nonfat_solids_pct = ppd_seed["anfs"]
            ppd.average_other_solids_pct = ppd_seed["aos"]
        out[ppd.announcement_id] = ppd
    return out


def _seed_handler_reports() -> Dict[str, HandlerReport]:
    return {
        "R&U-2025-07": HandlerReport(
            report_id="R&U-2025-07", kind="receipts_utilization", month="2025-07",
            due_date="2025-08-10", filed_date="2025-08-08", status="filed",
            confirmation_number="MA1-RU-2025-07-0398"),
        "PAY-2025-07": HandlerReport(
            report_id="PAY-2025-07", kind="producer_payroll", month="2025-07",
            due_date="2025-08-20", filed_date="2025-08-19", status="filed",
            confirmation_number="MA1-PR-2025-07-0399"),
        "R&U-2025-08": HandlerReport(
            report_id="R&U-2025-08", kind="receipts_utilization", month="2025-08",
            due_date="2025-09-10", filed_date=None, status="pending"),
        "PAY-2025-08": HandlerReport(
            report_id="PAY-2025-08", kind="producer_payroll", month="2025-08",
            due_date="2025-09-20", filed_date=None, status="pending"),
    }


# ---------------------------------------------------------------------------
# Main state model
# ---------------------------------------------------------------------------

class MilkPoolSettlementDeskState(BaseModel):
    """Complete state of the producer-settlement and pool desk."""

    current_time: str = Field(default="2025-09-05T00:00:00Z", description="Current timestamp as an ISO-8601 string")
    profile: CooperativeProfile = Field(default_factory=CooperativeProfile, description="The handler identity row")
    reference_tables: Dict[str, ReferenceRow] = Field(default_factory=_seed_reference_tables, description="Controlled vocabularies and statutory constants, keyed table:code")
    producers: Dict[str, Producer] = Field(default_factory=_seed_producers, description="Producers keyed by producer id")
    farms: Dict[str, Farm] = Field(default_factory=_seed_farms, description="Farms keyed by farm id")
    pickups: Dict[str, Pickup] = Field(default_factory=_seed_pickups, description="Farm pickups keyed by pickup id")
    lab_samples: Dict[str, LabSample] = Field(default_factory=_seed_samples, description="Lab samples keyed by sample id")
    month_tests: Dict[str, ProducerMonthTest] = Field(default_factory=dict, description="Month-average tests keyed producer_id_month")
    quality_holds: Dict[str, QualityHold] = Field(default_factory=dict, description="Quality holds keyed by hold id")
    pool_plants: Dict[str, PoolPlant] = Field(default_factory=_seed_pool_plants, description="Regulated plants keyed by plant id")
    utilization: Dict[str, PlantUtilization] = Field(default_factory=_seed_utilization, description="Utilization rows keyed by utilization id")
    announcements: Dict[str, PriceAnnouncement] = Field(default_factory=_seed_announcements, description="Price announcements keyed by announcement id")
    pools: Dict[str, MarketPool] = Field(default_factory=dict, description="Computed market pools keyed by pool id")
    settlements: Dict[str, ProducerSettlement] = Field(default_factory=dict, description="Producer settlements keyed by settlement id")
    payments: Dict[str, Payment] = Field(default_factory=dict, description="Payments keyed by payment id")
    handler_reports: Dict[str, HandlerReport] = Field(default_factory=_seed_handler_reports, description="Filed handler reports keyed by report id")
    counters: Dict[str, int] = Field(default_factory=lambda: {"pickups": 20, "lab_samples": 20, "utilization": 8, "quality_holds": 0},
                                     description="Deterministic id counters maintained by the desk")


DATABASE_SCHEMA = [
    Address, PolicyWindows, CooperativeProfile, ReferenceRow, DeductionAuthorization,
    QualityHold, Farm, Producer, PickupAdjustment, Pickup, RetestBlock, LabSample,
    MissingSample, ProducerMonthTest, PoolPlant, PlantUtilization, SurveyPrices,
    PriceAnnouncement, SomaticCellAdjustment, MarketPool, SettlementLine,
    SettlementDeduction, PartialPayment, FinalPayment, SccBlock, StatementRef,
    ProducerSettlement, Payment, ReportReceipts, ReportUtilizationLine, PayrollSummary,
    ValidationError, HandlerReport, MilkPoolSettlementDeskState,
]


# ---------------------------------------------------------------------------
# Authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/profile", "/reference_tables", "/producers", "/farms", "/pool_plants",
        "/pickups", "/lab_samples", "/utilization", "/announcements", "/month_tests",
        "/quality_holds", "/pools", "/settlements", "/payments", "/handler_reports",
        "/counters",
    ],
    "advance": [
        "/profile/today", "/current_time", "/announcements", "/payments",
        "/handler_reports", "/utilization", "/lab_samples", "/pickups", "/counters",
    ],
    "protected": [
        "/profile/cooperative_id", "/profile/order_number", "/profile/cfr_part",
        "/profile/order_name",
        "/producers/*/producer_id", "/producers/*/payroll_number",
        "/producers/*/grade_a_identifier",
    ],
    "collections": {
        "/producers": {"key": "producer_id"},
        "/farms": {"key": "farm_id"},
        "/pool_plants": {"key": "plant_id"},
        "/announcements": {"key": "announcement_id"},
        "/pools": {"key": "pool_id"},
        "/settlements": {"key": "settlement_id"},
        "/payments": {"key": "payment_id"},
        "/handler_reports": {"key": "report_id"},
        "/pickups": {"key": "pickup_id", "counter": "/counters/pickups",
                     "counter_prefix": "PK-", "counter_base": 10, "counter_offset": 0},
        "/lab_samples": {"key": "sample_id", "counter": "/counters/lab_samples",
                         "counter_prefix": "LS-", "counter_base": 10, "counter_offset": 0},
        "/utilization": {"key": "utilization_id", "counter": "/counters/utilization",
                         "counter_prefix": "UT-", "counter_base": 10, "counter_offset": 0},
        "/quality_holds": {"key": "hold_id", "counter": "/counters/quality_holds",
                           "counter_prefix": "QH-", "counter_base": 10, "counter_offset": 0},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate a host-authored seed or advance without mutating either mapping."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"unknown authoring mode {mode!r}")

    producers = after.get("producers") or {}
    farms = after.get("farms") or {}
    pickups = after.get("pickups") or {}
    samples = after.get("lab_samples") or {}
    plants = after.get("pool_plants") or {}
    utilization = after.get("utilization") or {}
    pools = after.get("pools") or {}
    settlements = after.get("settlements") or {}
    payments = after.get("payments") or {}
    holds = after.get("quality_holds") or {}

    if not isinstance(producers, dict) or not isinstance(farms, dict):
        raise ValueError("producers and farms must be mappings keyed by id")

    for farm_id, farm in farms.items():
        pid = farm.get("producer_id")
        if pid not in producers:
            raise ValueError(f"farm {farm_id} references unknown producer {pid!r}")
    for pickup_id, pickup in pickups.items():
        pid = pickup.get("producer_id")
        fid = pickup.get("farm_id")
        if pid not in producers:
            raise ValueError(f"pickup {pickup_id} references unknown producer {pid!r}")
        farm = farms.get(fid)
        if farm is None:
            raise ValueError(f"pickup {pickup_id} references unknown farm {fid!r}")
        if farm.get("producer_id") != pid:
            raise ValueError(f"pickup {pickup_id} producer {pid!r} does not own farm {fid!r}")
    for sample_id, sample in samples.items():
        pid = sample.get("producer_id")
        if pid not in producers:
            raise ValueError(f"sample {sample_id} references unknown producer {pid!r}")
        link = sample.get("pickup_id")
        if link is not None and link not in pickups:
            raise ValueError(f"sample {sample_id} references unknown pickup {link!r}")
    for uid, row in utilization.items():
        if row.get("plant_id") not in plants:
            raise ValueError(f"utilization {uid} references unknown plant {row.get('plant_id')!r}")
    for sid, settlement in settlements.items():
        if settlement.get("producer_id") not in producers:
            raise ValueError(f"settlement {sid} references unknown producer {settlement.get('producer_id')!r}")
        pool_id = f"POOL-{settlement.get('month')}"
        if pool_id not in pools:
            raise ValueError(f"settlement {sid} has no pool for {settlement.get('month')!r}")
    for pid, payment in payments.items():
        sid = payment.get("settlement_id")
        if sid is not None and sid not in settlements:
            raise ValueError(f"payment {pid} references unknown settlement {sid!r}")
        pool_id = payment.get("pool_id")
        if pool_id is not None and pool_id not in pools:
            raise ValueError(f"payment {pid} references unknown pool {pool_id!r}")
    for hid, hold in holds.items():
        if hold.get("producer_id") not in producers:
            raise ValueError(f"hold {hid} references unknown producer {hold.get('producer_id')!r}")

    if mode == "advance":
        for key in ("producers", "settlements", "pools", "month_tests", "quality_holds"):
            if (before.get(key) or {}) != (after.get(key) or {}):
                raise ValueError(f"advance mode may not rewrite {key}")

    committed = {sid for sid, s in (before.get("settlements") or {}).items()
                 if s.get("status") == "final_paid"}
    for sid in committed:
        if (after.get("settlements") or {}).get(sid) != (before.get("settlements") or {}).get(sid):
            raise ValueError(f"settlement {sid} is finally paid and cannot be rewritten")

    frozen_loads = set()
    for s in (before.get("settlements") or {}).values():
        if s.get("status") == "final_paid":
            frozen_loads.update(s.get("excluded_load_ids") or [])
    before_pickups = before.get("pickups") or {}
    for pickup_id, pickup in pickups.items():
        old = before_pickups.get(pickup_id)
        if old is None:
            continue
        if old.get("load_status") == "excluded" and pickup.get("load_status") != "excluded":
            raise ValueError(f"committed exclusion of load {pickup_id} cannot be reversed")
    if frozen_loads:
        for pickup_id in frozen_loads:
            if before_pickups.get(pickup_id) != pickups.get(pickup_id):
                raise ValueError(f"load {pickup_id} belongs to a finally paid settlement and is immutable")


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------

class MilkPoolSettlementDesk:
    """The handler-side monthly producer-settlement and Federal milk order pool desk."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = MilkPoolSettlementDeskState(**config)
        self._rebuild_derived()

    # -- generic helpers ---------------------------------------------------

    def _refuse(self, code: str, message: str, param: Optional[str] = None, **extra) -> dict:
        out: Dict[str, Union[str, float, int, bool, list, dict, None]] = {
            "error": code, "message": message,
        }
        if param is not None:
            out["param"] = param
        out.update(extra)
        return out

    def _today(self) -> str:
        return self.config.profile.today

    def _current_month(self) -> str:
        return _prev_month(self._today()[:7])

    def _resolve_month(self, month: Optional[str]) -> str:
        if month is None or month == "current":
            return self._current_month()
        return month

    def _next_seq(self, key: str) -> int:
        value = int(self.config.counters.get(key, 0)) + 1
        self.config.counters[key] = value
        return value

    def _announcement(self, month: str, kind: str) -> Optional[PriceAnnouncement]:
        suffix = {"advanced": "ADV", "class_component": "CLASS", "producer_prices": "PPD"}[kind]
        return self.config.announcements.get(f"ANN-{month}-{suffix}")

    def _announced(self, ann: Optional[PriceAnnouncement]) -> bool:
        if ann is None:
            return False
        if ann.announced_date is not None:
            return True
        return self.config.profile.today >= ann.scheduled_date

    def _effective_announced_date(self, ann: PriceAnnouncement) -> Optional[str]:
        if ann.announced_date is not None:
            return ann.announced_date
        if self.config.profile.today >= ann.scheduled_date:
            return ann.scheduled_date
        return None

    def _announcement_view(self, ann: PriceAnnouncement) -> dict:
        data = ann.model_dump()
        announced = self._announced(ann)
        data["status"] = "announced" if announced else "scheduled"
        data["announced_date"] = self._effective_announced_date(ann)
        if not announced:
            for name in _ANNOUNCEMENT_PRICE_FIELDS:
                data[name] = None
            data["survey_prices"] = SurveyPrices().model_dump()
        return data

    def _governing_sample_for_pickup(self, pickup_id: str) -> Optional[LabSample]:
        candidates = [s for s in self.config.lab_samples.values()
                      if s.pickup_id == pickup_id and s.result_status != "superseded"]
        candidates.sort(key=lambda s: (s.sample_date, s.sample_id))
        return candidates[-1] if candidates else None

    def _pooled_pickups(self, producer_id: str, month: str) -> List[Pickup]:
        rows = [p for p in self.config.pickups.values()
                if p.producer_id == producer_id and p.pool_month == month
                and p.load_status in ("pooled", "diverted")]
        rows.sort(key=lambda p: (p.pickup_date, p.pickup_id))
        return rows

    def _excluded_pickups(self, producer_id: str, month: str) -> List[Pickup]:
        rows = [p for p in self.config.pickups.values()
                if p.producer_id == producer_id and p.pool_month == month
                and p.load_status == "excluded"]
        rows.sort(key=lambda p: (p.pickup_date, p.pickup_id))
        return rows

    def _producer_of_farm(self, farm_id: str) -> Optional[Producer]:
        farm = self.config.farms.get(farm_id)
        if farm is None:
            return None
        return self.config.producers.get(farm.producer_id)

    # -- derived month tests ----------------------------------------------

    def _build_month_test(self, producer_id: str, month: str) -> ProducerMonthTest:
        prior = self.config.month_tests.get(f"{producer_id}_{month}")
        pickups = self._pooled_pickups(producer_id, month)
        total_pounds = _r4(sum(p.pounds for p in pickups))

        governing: List[tuple] = []
        missing: List[MissingSample] = []
        for pickup in pickups:
            sample = self._governing_sample_for_pickup(pickup.pickup_id)
            if sample is None:
                missing.append(MissingSample(pickup_id=pickup.pickup_id,
                                             pickup_date=pickup.pickup_date,
                                             pounds=pickup.pounds))
            else:
                governing.append((pickup, sample))

        samples_expected = len(pickups)
        samples_used = len(governing)
        tested = [s for _p, s in governing if s.drug_residue_result in ("negative", "positive")]
        positives = [s for s in tested if s.drug_residue_result == "positive"]

        verified_sample = None
        if prior is not None and prior.test_status == "verified":
            candidates = [s for s in self.config.lab_samples.values()
                          if s.producer_id == producer_id and _month_of(s.sample_date) == month
                          and s.result_status == "official" and s.lab == "market_administrator_lab"]
            candidates.sort(key=lambda s: (s.sample_date, s.sample_id))
            verified_sample = candidates[-1] if candidates else None

        if verified_sample is not None:
            wbf = verified_sample.butterfat_pct
            wprot = verified_sample.protein_pct
            wos = verified_sample.other_solids_pct
            wnfs = verified_sample.nonfat_solids_pct
            scc = verified_sample.somatic_cell_count_thousands
            pounds_sampled = total_pounds
            samples_used = samples_expected
            missing = []
            test_status = "verified"
            official_source = "market_administrator_lab"
        else:
            weight = sum(p.pounds for p, _s in governing)
            if weight > 0:
                wbf = sum(p.pounds * s.butterfat_pct for p, s in governing) / weight
                wprot = sum(p.pounds * s.protein_pct for p, s in governing) / weight
                wos = sum(p.pounds * s.other_solids_pct for p, s in governing) / weight
                wnfs = sum(p.pounds * s.nonfat_solids_pct for p, s in governing) / weight
                scc = sum(p.pounds * s.somatic_cell_count_thousands for p, s in governing) / weight
            else:
                wbf = wprot = wos = wnfs = scc = 0.0
            pounds_sampled = _r4(weight)
            if prior is not None and prior.test_status == "disputed":
                test_status = "disputed"
            elif samples_expected > 0 and samples_used == samples_expected:
                test_status = "complete"
            else:
                test_status = "incomplete"
            official_source = "cooperative_lab" if samples_used > 0 else None

        return ProducerMonthTest(
            producer_id=producer_id, month=month,
            pounds_sampled=pounds_sampled, samples_used=samples_used,
            samples_expected=samples_expected,
            weighted_butterfat_pct=_r4(wbf), weighted_protein_pct=_r4(wprot),
            weighted_other_solids_pct=_r4(wos), weighted_nonfat_solids_pct=_r4(wnfs),
            butterfat_pounds=_r4(wbf / 100.0 * total_pounds),
            protein_pounds=_r4(wprot / 100.0 * total_pounds),
            other_solids_pounds=_r4(wos / 100.0 * total_pounds),
            month_avg_scc_thousands=_r4(scc),
            drug_residue_loads_tested=len(tested), drug_residue_positives=len(positives),
            test_status=test_status, official_source=official_source,
            missing_samples=missing,
            retest=(prior.retest if prior is not None else RetestBlock()))

    def _store_month_test(self, producer_id: str, month: str) -> ProducerMonthTest:
        built = self._build_month_test(producer_id, month)
        self.config.month_tests[f"{producer_id}_{month}"] = built
        return built

    def _refresh_producer_derived(self, producer_id: str) -> None:
        producer = self.config.producers.get(producer_id)
        if producer is None:
            return
        month = self._current_month()
        pickups = self._pooled_pickups(producer_id, month)
        producer.first_15_days_cwt = _r4(sum(p.pounds for p in pickups if int(p.pickup_date[8:10]) <= 15) / 100.0)
        if pickups:
            producer.discontinued_shipments_before_23rd = max(int(p.pickup_date[8:10]) for p in pickups) < 23
        else:
            producer.discontinued_shipments_before_23rd = False
        built = self._store_month_test(producer_id, month)
        producer.month_avg_scc_thousands = built.month_avg_scc_thousands
        open_hold = producer.quality_hold
        if open_hold is None:
            producer.quality_hold = None
        elif open_hold.reinstatement_status == "cleared":
            producer.quality_hold = None

    def _rebuild_derived(self) -> None:
        months = sorted({p.pool_month for p in self.config.pickups.values() if p.pool_month})
        for producer_id in sorted(self.config.producers):
            for month in months:
                if any(p.producer_id == producer_id and p.pool_month == month
                       for p in self.config.pickups.values()):
                    self._store_month_test(producer_id, month)
            self._refresh_producer_derived(producer_id)

    # -- pools and settlements --------------------------------------------

    def _mark_pool_stale(self, month: str) -> bool:
        pool = self.config.pools.get(f"POOL-{month}")
        if pool is None or pool.status == "stale":
            return False
        pool.status = "stale"
        for settlement in self.config.settlements.values():
            if settlement.month == month and settlement.status in ("computed", "partial_paid"):
                settlement.status = "adjusted"
        return True

    def _month_producer_milk(self, month: str) -> List[Pickup]:
        rows = [p for p in self.config.pickups.values()
                if p.pool_month == month and p.load_status in ("pooled", "diverted")]
        rows.sort(key=lambda p: (p.pickup_date, p.pickup_id))
        return rows

    def _classified_cwt(self, month: str) -> float:
        total = 0.0
        for row in self.config.utilization.values():
            if row.month == month and row.source in ("producer_milk",):
                total += row.pounds_of_skim_milk + row.pounds_of_butterfat
        return _r4(total / 100.0)

    def _lowest_class_price(self, month: str) -> Optional[float]:
        ann = self._announcement(month, "class_component")
        if ann is None or not self._announced(ann):
            return None
        values = [v for v in (ann.class_i_price, ann.class_ii_price, ann.class_iii_price, ann.class_iv_price)
                  if v is not None]
        return min(values) if values else None

    def _producer_farm_adjustment(self, producer_id: str, month: str) -> float:
        pickups = self._pooled_pickups(producer_id, month)
        if not pickups:
            return 0.0
        weights: Dict[str, float] = {}
        for pickup in pickups:
            weights[pickup.farm_id] = weights.get(pickup.farm_id, 0.0) + pickup.pounds
        best = sorted(weights.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        farm = self.config.farms.get(best)
        if farm is not None:
            return farm.location_adjustment_cents_per_cwt
        return 0.0

    def _deduction_lines(self, producer: Producer, cwt: float, pounds: float) -> List[SettlementDeduction]:
        lines: List[SettlementDeduction] = []
        known = {row.code for row in self.config.reference_tables.values()
                 if row.table == "deduction_codes"}
        credit = 0.0
        for auth in producer.deduction_authorizations:
            if auth.code == "qualified_program_credit":
                credit += min(max(auth.rate, 0.0), 0.10)
        for auth in producer.deduction_authorizations:
            if auth.code not in known or auth.code == "qualified_program_credit":
                continue
            rate = auth.rate
            if auth.code == "marketing_service_assessment":
                rate = min(rate, 0.07)
            elif auth.code == "national_promotion":
                rate = min(rate, 0.15)
            if auth.basis == "per_cwt":
                amount = _r2(rate * cwt)
            elif auth.basis == "per_lb":
                amount = _r2(rate * pounds)
            else:
                amount = _r2(rate)
            lines.append(SettlementDeduction(
                code=auth.code, description=auth.code.replace("_", " ").capitalize(),
                basis=auth.basis, rate=rate, amount=amount,
                agreement_reference=auth.agreement_reference))
        if credit > 0.0:
            lines.append(SettlementDeduction(
                code="qualified_program_credit", description="Qualified program credit",
                basis="per_cwt", rate=-_r4(credit), amount=_r2(-credit * cwt),
                agreement_reference=None))
        return lines

    def _final_due_date(self, month: str) -> Optional[str]:
        ann = self._announcement(month, "producer_prices")
        if ann is None:
            return None
        announced = self._effective_announced_date(ann)
        if announced is None:
            return None
        window = int(self.config.profile.policy_windows.psf_receipt_days_after_announcement) + 3
        return _roll_business_day(_add_days(announced, window))

    # -- authoring-support helpers ----------------------------------------

    def _settlement_id(self, producer: Producer, month: str) -> str:
        return f"STL-{month}-{producer.payroll_number or producer.producer_id}"

    def _payments_for(self, settlement_id: str) -> List[Payment]:
        rows = [p for p in self.config.payments.values() if p.settlement_id == settlement_id]
        rows.sort(key=lambda p: p.payment_id)
        return rows

    def _pool_paid_amount(self, pool_id: str) -> float:
        return sum(p.amount for p in self.config.payments.values()
                   if p.pool_id == pool_id and p.status in ("paid", "late"))

    # ==================================================================
    # Tools
    # ==================================================================

    # -- discovery and configuration --------------------------------------

    @tool
    def get_cooperative_profile(self) -> dict:
        """Load the handler identity, the simulated date every clock runs from and the policy windows.

        Returns:
            Dictionary with the cooperative profile including today and the full policy_windows dict.
        """
        return self.config.profile.model_dump()

    @tool
    def get_reference_data(self, table: Optional[str] = None, query: Optional[str] = None, limit: int = 50) -> dict:
        """Resolve the valid codes every mutation validates against and the statutory price constants.

        Args:
            table: Restrict to one table, e.g. base_pricing_factors, deduction_codes, exclusion_codes.
            query: Substring match on code or description.
            limit: Maximum rows returned per table.

        Returns:
            Dictionary with one entry per reference table and its rows, or a refusal.
        """
        rows = list(self.config.reference_tables.values())
        if table is not None:
            if not any(r.table == table for r in rows):
                return self._refuse("UNKNOWN_TABLE", f"No reference table named '{table}'.", "table")
            rows = [r for r in rows if r.table == table]
        if query:
            needle = query.lower()
            rows = [r for r in rows if needle in r.code.lower() or needle in r.description.lower()]
        grouped: Dict[str, List[dict]] = {}
        for row in rows:
            grouped.setdefault(row.table, []).append(
                {"code": row.code, "description": row.description, "attributes": row.attributes})
        out = []
        for name in sorted(grouped):
            out.append({"table": name, "rows": grouped[name][:max(int(limit), 0)]})
        return {"tables": out}

    @tool
    def list_producers(self, status: Optional[str] = None, missing_tests_for_month: Optional[str] = None,
                       quality_hold: bool = False, hauling_zone: Optional[str] = None,
                       limit: int = 50, cursor: Optional[str] = None) -> dict:
        """Find the member to settle or test; the discovery entry point for every producer id.

        Args:
            status: Filter on producer_status.
            missing_tests_for_month: YYYY-MM; return producers whose month test is not complete or verified.
            quality_hold: True returns only producers with an open quality hold.
            hauling_zone: Filter by default hauling zone.
            limit: Page size.
            cursor: Opaque pagination cursor from the previous page.

        Returns:
            Dictionary with the as_of date, the matching producer rows and the next cursor.
        """
        month = self._resolve_month(missing_tests_for_month)
        rows = []
        for producer_id in sorted(self.config.producers):
            producer = self.config.producers[producer_id]
            if status is not None and producer.producer_status != status:
                continue
            if hauling_zone is not None and producer.hauling_zone != hauling_zone:
                continue
            hold = producer.quality_hold
            if quality_hold and hold is None:
                continue
            test = self.config.month_tests.get(f"{producer_id}_{month}")
            test_status = test.test_status if test is not None else "incomplete"
            if missing_tests_for_month is not None and test_status in ("complete", "verified"):
                continue
            settlement = self.config.settlements.get(self._settlement_id(producer, month))
            pickups = self._pooled_pickups(producer_id, month)
            rows.append({
                "producer_id": producer_id,
                "name": producer.name,
                "payroll_number": producer.payroll_number,
                "producer_status": producer.producer_status,
                "farms": len([f for f in self.config.farms.values() if f.producer_id == producer_id]),
                "cwt_this_month": _r4(sum(p.pounds for p in pickups) / 100.0),
                "month_test_status": test_status,
                "hold_status": None if hold is None else hold.reinstatement_status,
                "settlement_status": None if settlement is None else settlement.status,
            })
        start = 0
        if cursor:
            ids = [r["producer_id"] for r in rows]
            start = ids.index(cursor) + 1 if cursor in ids else len(rows)
        page = rows[start:start + max(int(limit), 1)]
        next_cursor = page[-1]["producer_id"] if page and (start + len(page)) < len(rows) else None
        return {"as_of": self._today(), "month": month, "producers": page, "next_cursor": next_cursor}

    @tool
    def get_producer(self, producer_id: str, month: Optional[str] = None) -> dict:
        """Read one producer aggregate: farms, deduction authorizations, quality hold, month test and settlements.

        Args:
            producer_id: Producer to read.
            month: YYYY-MM of the month test to include; defaults to the desk's current month.

        Returns:
            Dictionary with the producer aggregate, or a refusal.
        """
        producer = self.config.producers.get(producer_id)
        if producer is None:
            return self._refuse("PRODUCER_NOT_FOUND", f"No producer with id {producer_id}.", "producer_id")
        resolved = self._resolve_month(month)
        test = self.config.month_tests.get(f"{producer_id}_{resolved}")
        if test is None:
            test = self._build_month_test(producer_id, resolved)
        settlements = [s for s in self.config.settlements.values() if s.producer_id == producer_id]
        settlements.sort(key=lambda s: (s.month, s.settlement_id))
        farms = [f for f in self.config.farms.values() if f.producer_id == producer_id]
        farms.sort(key=lambda f: f.farm_id)
        data = producer.model_dump()
        data["farms"] = [f.model_dump() for f in farms]
        data["month_test"] = test.model_dump()
        data["settlements"] = [{"settlement_id": s.settlement_id, "month": s.month,
                                "status": s.status, "net_payable": s.net_payable} for s in settlements]
        return data

    # -- volume and quality capture ---------------------------------------

    @tool
    def list_pickups(self, producer_id: Optional[str] = None, farm_id: Optional[str] = None,
                     month: Optional[str] = None, load_status: Optional[str] = None,
                     include_excluded: bool = True, limit: int = 100, cursor: Optional[str] = None) -> dict:
        """Daily work queue and reconciliation of received pounds.

        Args:
            producer_id: Restrict to one producer.
            farm_id: Restrict to one farm.
            month: YYYY-MM of the pickup date; defaults to the desk's current month.
            load_status: pooled | diverted | excluded | pending.
            include_excluded: False omits excluded rows from the list but not from the totals.
            limit: Page size.
            cursor: Opaque pagination cursor.

        Returns:
            Dictionary with total, pooled and excluded pounds plus the matching rows.
        """
        resolved = self._resolve_month(month)
        rows = [p for p in self.config.pickups.values() if p.pool_month == resolved]
        if producer_id is not None:
            rows = [p for p in rows if p.producer_id == producer_id]
        if farm_id is not None:
            rows = [p for p in rows if p.farm_id == farm_id]
        rows.sort(key=lambda p: (p.pickup_date, p.pickup_id))
        total_pounds = _r4(sum(p.pounds for p in rows))
        pooled_pounds = _r4(sum(p.pounds for p in rows if p.load_status in ("pooled", "diverted")))
        excluded_pounds = _r4(sum(p.pounds for p in rows if p.load_status == "excluded"))
        if load_status is not None:
            rows = [p for p in rows if p.load_status == load_status]
        if not include_excluded:
            rows = [p for p in rows if p.load_status != "excluded"]
        start = 0
        if cursor:
            ids = [p.pickup_id for p in rows]
            start = ids.index(cursor) + 1 if cursor in ids else len(rows)
        page = rows[start:start + max(int(limit), 1)]
        next_cursor = page[-1].pickup_id if page and (start + len(page)) < len(rows) else None
        return {
            "month": resolved, "total_pounds": total_pounds, "pooled_pounds": pooled_pounds,
            "excluded_pounds": excluded_pounds,
            "pickups": [p.model_dump() for p in page], "next_cursor": next_cursor,
        }

    @tool
    def record_pickup(self, farm_id: str, pickup_date: str, pounds: float,
                      received_date: Optional[str] = None, route_id: Optional[str] = None,
                      truck_id: Optional[str] = None, driver_name: Optional[str] = None,
                      weight_ticket_number: Optional[str] = None, temperature_f: Optional[float] = None,
                      sample_id: Optional[str] = None) -> dict:
        """Advance the month's raw volume; creates the load every test and settlement is built on.

        Args:
            farm_id: Farm the tanker was picked up from.
            pickup_date: Date picked up at the farm; fixes the pool month.
            pounds: Milk weight; must be greater than zero.
            received_date: Plant receipt date when different from the pickup date.
            route_id: Hauling route.
            truck_id: Tanker id.
            driver_name: Hauler of record.
            weight_ticket_number: Scale ticket; part of the duplicate key.
            temperature_f: Load temperature at receipt.
            sample_id: Existing sample to link, if any.

        Returns:
            Dictionary with the created pickup, or a refusal.
        """
        farm = self.config.farms.get(farm_id)
        if farm is None:
            return self._refuse("FARM_NOT_FOUND", f"No farm with id {farm_id}.", "farm_id")
        if not farm.active:
            return self._refuse("FARM_INACTIVE", f"Farm {farm_id} is not active for pickups.", "farm_id")
        if not _valid_date(pickup_date):
            return self._refuse("INVALID_DATE", "pickup_date must be formatted YYYY-MM-DD.", "pickup_date")
        if pounds is None or float(pounds) <= 0:
            return self._refuse("INVALID_POUNDS", "pounds must be greater than zero.", "pounds")
        if received_date is not None and not _valid_date(received_date):
            return self._refuse("INVALID_DATE", "received_date must be formatted YYYY-MM-DD.", "received_date")
        producer = self.config.producers.get(farm.producer_id)
        if producer is None:
            return self._refuse("PRODUCER_NOT_FOUND", f"No producer for farm {farm_id}.", "farm_id")
        if producer.producer_status in ("suspended", "withdrawn"):
            return self._refuse("PRODUCER_SUSPENDED",
                                f"Producer {producer.producer_id} is {producer.producer_status}.",
                                "farm_id")
        if sample_id is not None and sample_id not in self.config.lab_samples:
            return self._refuse("SAMPLE_NOT_FOUND", f"No sample with id {sample_id}.", "sample_id")
        for existing in self.config.pickups.values():
            if (existing.farm_id == farm_id and existing.pickup_date == pickup_date
                    and weight_ticket_number is not None
                    and existing.weight_ticket_number == weight_ticket_number):
                return self._refuse("DUPLICATE_PICKUP",
                                    "A load for farm {} on {} with ticket {} already exists as {}.".format(
                                        farm_id, pickup_date, weight_ticket_number, existing.pickup_id),
                                    "weight_ticket_number")

        month = _month_of(pickup_date)
        seq = self._next_seq("pickups")
        pickup_id = f"PK-{month}-{seq:04d}"
        pickup = Pickup(
            pickup_id=pickup_id, producer_id=farm.producer_id, farm_id=farm_id,
            pickup_date=pickup_date, received_date=received_date or pickup_date,
            route_id=route_id, truck_id=truck_id, driver_name=driver_name,
            weight_ticket_number=weight_ticket_number, pounds=float(pounds),
            temperature_f=temperature_f, sample_id=sample_id, load_status="pooled",
            pool_month=month)
        self.config.pickups[pickup_id] = pickup
        if sample_id is not None:
            self.config.lab_samples[sample_id].pickup_id = pickup_id
        self._refresh_producer_derived(farm.producer_id)
        stale = self._mark_pool_stale(month)
        data = pickup.model_dump()
        data["pool_marked_stale"] = stale
        return data

    @tool
    def update_pickup(self, pickup_id: str, pounds: Optional[float] = None,
                      pickup_date: Optional[str] = None, received_date: Optional[str] = None,
                      temperature_f: Optional[float] = None, sample_id: Optional[str] = None,
                      reason: Optional[str] = None) -> dict:
        """Recovery: correct a mis-weighed or mis-dated load without deleting audit history.

        Args:
            pickup_id: Load to correct.
            pounds: Corrected weight.
            pickup_date: Corrected pickup date.
            received_date: Corrected plant receipt date.
            temperature_f: Corrected temperature.
            sample_id: Corrected sample link.
            reason: Why the load was corrected; copied into the adjustment block.

        Returns:
            Dictionary with the corrected pickup, or a refusal.
        """
        pickup = self.config.pickups.get(pickup_id)
        if pickup is None:
            return self._refuse("PICKUP_NOT_FOUND", f"No pickup with id {pickup_id}.", "pickup_id")
        if pounds is not None and float(pounds) <= 0:
            return self._refuse("INVALID_POUNDS", "pounds must be greater than zero.", "pounds")
        if pickup_date is not None and not _valid_date(pickup_date):
            return self._refuse("INVALID_DATE", "pickup_date must be formatted YYYY-MM-DD.", "pickup_date")

        for settlement in self.config.settlements.values():
            if settlement.final_payment.status in ("paid", "late") and pickup_id in self._settlement_load_ids(settlement):
                return self._refuse(
                    "POOL_ALREADY_PAID",
                    f"Load {pickup_id} belongs to settlement {settlement.settlement_id}, whose final payment "
                    "is recorded. Record the correction as next month's prior_period_error.",
                    "pickup_id")
        if sample_id is not None and sample_id not in self.config.lab_samples:
            return self._refuse("SAMPLE_NOT_FOUND", f"No sample with id {sample_id}.", "sample_id")

        old_month = pickup.pool_month
        if pounds is not None:
            pickup.pounds = float(pounds)
        if pickup_date is not None:
            pickup.pickup_date = pickup_date
            pickup.pool_month = _month_of(pickup_date)
        if received_date is not None:
            pickup.received_date = received_date
        if temperature_f is not None:
            pickup.temperature_f = temperature_f
        if sample_id is not None:
            pickup.sample_id = sample_id
        pickup.adjustment.adjusted_by = "desk"
        pickup.adjustment.adjusted_date = self._today()
        pickup.adjustment.reason = reason
        self._refresh_producer_derived(pickup.producer_id)
        stale = self._mark_pool_stale(old_month)
        stale = self._mark_pool_stale(pickup.pool_month) or stale
        data = pickup.model_dump()
        data["pool_marked_stale"] = stale
        return data

    def _settlement_load_ids(self, settlement: ProducerSettlement) -> List[str]:
        return [p.pickup_id for p in self.config.pickups.values()
                if p.producer_id == settlement.producer_id and p.pool_month == settlement.month]

    @tool
    def exclude_load(self, pickup_id: str, exclusion_code: str, reason: Optional[str] = None,
                     open_quality_hold: bool = False) -> dict:
        """Remove a load from producer milk so it is never paid for.

        Args:
            pickup_id: Load to remove.
            exclusion_code: Code from exclusion_codes.
            reason: Why the load is excluded; echoed on the response.
            open_quality_hold: True opens a quality hold when the code is drug_residue_positive.

        Returns:
            Dictionary with the excluded load, the producer's remaining cwt and any hold, or a refusal.
        """
        pickup = self.config.pickups.get(pickup_id)
        if pickup is None:
            return self._refuse("PICKUP_NOT_FOUND", f"No pickup with id {pickup_id}.", "pickup_id")
        known = {row.code for row in self.config.reference_tables.values() if row.table == "exclusion_codes"}
        if exclusion_code not in known:
            return self._refuse("UNKNOWN_EXCLUSION_CODE",
                                f"exclusion_code '{exclusion_code}' is not in exclusion_codes.",
                                "exclusion_code")
        for settlement in self.config.settlements.values():
            if settlement.final_payment.status in ("paid", "late") and pickup_id in self._settlement_load_ids(settlement):
                return self._refuse(
                    "POOL_ALREADY_PAID",
                    f"Load {pickup_id} belongs to settlement {settlement.settlement_id}, whose final payment "
                    "is recorded. Record the correction as next month's prior_period_error.",
                    "pickup_id")
        if pickup.load_status == "excluded":
            return self._refuse("LOAD_ALREADY_EXCLUDED", f"Load {pickup_id} is already excluded.", "pickup_id")

        month = pickup.pool_month
        pickup.load_status = "excluded"
        pickup.exclusion_code = exclusion_code
        hold_view = None
        if exclusion_code == "drug_residue_positive" and open_quality_hold:
            producer = self.config.producers.get(pickup.producer_id)
            if producer is not None and (producer.quality_hold is None
                                         or producer.quality_hold.reinstatement_status == "cleared"):
                seq = self._next_seq("quality_holds")
                hold = QualityHold(
                    hold_id=f"QH-{producer.payroll_number or producer.producer_id}-{seq:03d}",
                    producer_id=producer.producer_id, farm_id=pickup.farm_id,
                    hold_code="drug_residue_positive", started_date=self._today(),
                    cause_load_id=pickup_id, negative_loads_since_hold=0,
                    required_negative_loads=int(self.config.profile.policy_windows.drug_residue_negative_loads_for_reinstatement),
                    reinstatement_status="open", cleared_date=None)
                self.config.quality_holds[hold.hold_id] = hold
                producer.quality_hold = hold
                hold_view = hold.model_dump()
            elif producer is not None and producer.quality_hold is not None:
                hold_view = producer.quality_hold.model_dump()

        self._refresh_producer_derived(pickup.producer_id)
        stale = self._mark_pool_stale(month)
        remaining = sum(p.pounds for p in self._pooled_pickups(pickup.producer_id, month))
        return {
            "pickup_id": pickup_id,
            "producer_id": pickup.producer_id,
            "load_status": pickup.load_status,
            "exclusion_code": pickup.exclusion_code,
            "reason": reason,
            "excluded_pounds": pickup.pounds,
            "producer_month_cwt_after_exclusion": _r4(remaining / 100.0),
            "quality_hold": hold_view,
            "pool_marked_stale": stale,
        }

    @tool
    def record_lab_test(self, producer_id: str, pickup_id: Optional[str] = None, sample_date: Optional[str] = None,
                        sample_type: str = "tanker_load", lab: str = "cooperative_lab",
                        butterfat_pct: Optional[float] = None, protein_pct: Optional[float] = None,
                        other_solids_pct: Optional[float] = None, nonfat_solids_pct: Optional[float] = None,
                        somatic_cell_count: Optional[int] = None, standard_plate_count: Optional[int] = None,
                        preliminary_incubation_count: Optional[int] = None,
                        drug_residue_result: str = "not_tested",
                        producer_notified_date: Optional[str] = None) -> dict:
        """Turn pounds into component pounds and advance quality state for a producer, load or composite.

        Args:
            producer_id: Sampled producer.
            pickup_id: Load sampled; null for a producer composite.
            sample_date: Date the sample was drawn.
            sample_type: Sample type code.
            lab: Laboratory code.
            butterfat_pct: Butterfat percent, 0-100.
            protein_pct: Protein percent, 0-100.
            other_solids_pct: Other-solids percent, 0-100.
            nonfat_solids_pct: Nonfat-solids percent, 0-100.
            somatic_cell_count: Somatic cell count in cells per millilitre.
            standard_plate_count: Sanitation plate count.
            preliminary_incubation_count: Preliminary incubation count.
            drug_residue_result: negative | positive | not_tested; negative advances open holds.
            producer_notified_date: Date the producer was notified.

        Returns:
            Dictionary with the created sample and any hold update, or a refusal.
        """
        producer = self.config.producers.get(producer_id)
        if producer is None:
            return self._refuse("PRODUCER_NOT_FOUND", f"No producer with id {producer_id}.", "producer_id")
        if not _valid_date(sample_date):
            return self._refuse("INVALID_DATE", "sample_date must be formatted YYYY-MM-DD.", "sample_date")
        known_types = {row.code for row in self.config.reference_tables.values() if row.table == "sample_types"}
        if sample_type not in known_types:
            return self._refuse("UNKNOWN_SAMPLE_TYPE", f"sample_type '{sample_type}' is not in sample_types.",
                                "sample_type")
        known_labs = {row.code for row in self.config.reference_tables.values() if row.table == "labs"}
        if lab not in known_labs:
            return self._refuse("UNKNOWN_LAB", f"lab '{lab}' is not in labs.", "lab")
        if drug_residue_result not in ("negative", "positive", "not_tested"):
            return self._refuse("UNKNOWN_DRUG_RESIDUE_RESULT",
                                "drug_residue_result must be negative, positive or not_tested.",
                                "drug_residue_result")
        for name, value in (("butterfat_pct", butterfat_pct), ("protein_pct", protein_pct),
                            ("other_solids_pct", other_solids_pct), ("nonfat_solids_pct", nonfat_solids_pct)):
            if value is not None and (float(value) < 0 or float(value) > 100):
                return self._refuse("INVALID_PERCENTAGE", f"{name} must be between 0 and 100.", name)
        if somatic_cell_count is not None and int(somatic_cell_count) < 0:
            return self._refuse("INVALID_SCC", "somatic_cell_count must not be negative.", "somatic_cell_count")

        farm_id = None
        if pickup_id is not None:
            pickup = self.config.pickups.get(pickup_id)
            if pickup is None:
                return self._refuse("PICKUP_NOT_FOUND", f"No pickup with id {pickup_id}.", "pickup_id")
            if pickup.producer_id != producer_id:
                return self._refuse("PRODUCER_MISMATCH",
                                    f"Load {pickup_id} belongs to {pickup.producer_id}, not {producer_id}.",
                                    "pickup_id")
            farm_id = pickup.farm_id

        month = _month_of(sample_date)
        seq = self._next_seq("lab_samples")
        sample_id = f"LS-{month}-{seq:04d}"
        scc = int(somatic_cell_count) if somatic_cell_count is not None else 0
        sample = LabSample(
            sample_id=sample_id, pickup_id=pickup_id, producer_id=producer_id, farm_id=farm_id,
            sample_date=sample_date, tested_date=sample_date, sample_type=sample_type, lab=lab,
            butterfat_pct=float(butterfat_pct or 0.0), protein_pct=float(protein_pct or 0.0),
            other_solids_pct=float(other_solids_pct or 0.0), nonfat_solids_pct=float(nonfat_solids_pct or 0.0),
            somatic_cell_count=scc, somatic_cell_count_thousands=_r4(scc / 1000.0),
            standard_plate_count=standard_plate_count,
            preliminary_incubation_count=preliminary_incubation_count,
            drug_residue_result=drug_residue_result, result_status="preliminary",
            producer_notified_date=producer_notified_date)
        self.config.lab_samples[sample_id] = sample
        if pickup_id is not None:
            self.config.pickups[pickup_id].sample_id = sample_id

        hold_update = None
        if drug_residue_result == "negative":
            hold = producer.quality_hold
            if hold is not None and hold.reinstatement_status != "cleared":
                hold.negative_loads_since_hold += 1
                if hold.negative_loads_since_hold >= hold.required_negative_loads:
                    hold.reinstatement_status = "cleared"
                    hold.cleared_date = self._today()
                    producer.quality_hold = None
                else:
                    hold.reinstatement_status = "testing"
                hold_update = hold.model_dump()
                self.config.quality_holds[hold.hold_id] = hold

        self._refresh_producer_derived(producer_id)
        stale = self._mark_pool_stale(month)
        data = sample.model_dump()
        data["quality_hold_update"] = hold_update
        data["pool_marked_stale"] = stale
        return data

    @tool
    def list_lab_tests(self, producer_id: Optional[str] = None, pickup_id: Optional[str] = None,
                       month: Optional[str] = None, lab: Optional[str] = None,
                       result_status: Optional[str] = None, limit: int = 100) -> dict:
        """Audit which samples exist for a producer, load or month and which have been superseded.

        Args:
            producer_id: Restrict to one producer.
            pickup_id: Restrict to one load.
            month: YYYY-MM of the sample date; defaults to the desk's current month.
            lab: Laboratory code.
            result_status: preliminary | official | superseded.
            limit: Maximum rows returned.

        Returns:
            Dictionary with the matching samples.
        """
        resolved = self._resolve_month(month)
        rows = [s for s in self.config.lab_samples.values() if _month_of(s.sample_date) == resolved]
        if producer_id is not None:
            rows = [s for s in rows if s.producer_id == producer_id]
        if pickup_id is not None:
            rows = [s for s in rows if s.pickup_id == pickup_id]
        if lab is not None:
            rows = [s for s in rows if s.lab == lab]
        if result_status is not None:
            rows = [s for s in rows if s.result_status == result_status]
        rows.sort(key=lambda s: (s.sample_date, s.sample_id))
        return {"month": resolved, "total": len(rows),
                "samples": [s.model_dump() for s in rows[:max(int(limit), 1)]]}

    @tool
    def get_producer_month_test(self, producer_id: str, month: Optional[str] = None) -> dict:
        """Verify the month-average test is complete and official before pricing the month.

        Args:
            producer_id: Producer tested.
            month: YYYY-MM of the test; defaults to the desk's current month.

        Returns:
            Dictionary with the month test, or a refusal.
        """
        if producer_id not in self.config.producers:
            return self._refuse("PRODUCER_NOT_FOUND", f"No producer with id {producer_id}.", "producer_id")
        resolved = self._resolve_month(month)
        test = self.config.month_tests.get(f"{producer_id}_{resolved}")
        if test is None:
            test = self._build_month_test(producer_id, resolved)
        return test.model_dump()

    @tool
    def request_component_retest(self, producer_id: str, month: str, disputed_basis: str,
                                 reason: Optional[str] = None, requested_date: Optional[str] = None) -> dict:
        """Challenge a component or somatic-cell test through the Market Administrator's laboratory.

        Args:
            producer_id: Producer challenging the result.
            month: YYYY-MM of the disputed test.
            disputed_basis: butterfat | protein | other_solids | nonfat_solids | somatic_cell_count.
            reason: Why the result is challenged.
            requested_date: Date the retest is requested; defaults to the desk's today.

        Returns:
            Dictionary with the disputed test and the retest window, or a refusal.
        """
        if producer_id not in self.config.producers:
            return self._refuse("PRODUCER_NOT_FOUND", f"No producer with id {producer_id}.", "producer_id")
        if not _valid_month(month):
            return self._refuse("INVALID_MONTH", "month must be formatted YYYY-MM.", "month")
        if disputed_basis not in ("butterfat", "protein", "other_solids", "nonfat_solids", "somatic_cell_count"):
            return self._refuse("UNKNOWN_DISPUTED_BASIS",
                                "disputed_basis must be a component or somatic_cell_count.",
                                "disputed_basis")
        test = self.config.month_tests.get(f"{producer_id}_{month}")
        if test is None or (test.samples_used == 0 and test.test_status == "incomplete"):
            return self._refuse("NO_TEST_ON_FILE",
                                f"No month test on file for {producer_id} for {month}.", "month")
        if test.test_status == "disputed":
            return self._refuse("RETEST_ALREADY_REQUESTED",
                                f"A component retest for {producer_id} for {month} is already open.", "month")
        request_date = requested_date or self._today()
        if not _valid_date(request_date):
            return self._refuse("INVALID_DATE", "requested_date must be formatted YYYY-MM-DD.", "requested_date")
        window_close = _add_days(_month_end(month), 14)
        if self._today() > window_close:
            return self._refuse("RETEST_WINDOW_CLOSED",
                                f"The retained-sample window for {month} closed on {window_close}.", "month")

        test.test_status = "disputed"
        test.retest = RetestBlock(requested_date=request_date, reason=reason,
                                  split_sample_available=True, request_status="requested",
                                  disputed_basis=disputed_basis)
        self.config.month_tests[f"{producer_id}_{month}"] = test
        due = _add_days(request_date, 14)
        return {
            "producer_id": producer_id, "month": month, "test_status": test.test_status,
            "disputed_basis": disputed_basis, "retest": test.retest.model_dump(),
            "deadline": {
                "category": "COMPONENT_RETEST_WINDOW", "entity_ref": f"{producer_id}:{month}",
                "due_date": _roll_business_day(due),
                "status": "OVERDUE" if self._today() > due else "SCHEDULED",
            },
            "settlement_blocked": True,
        }

    @tool
    def record_retest_result(self, producer_id: str, month: str, sample_id: str,
                             butterfat_pct: Optional[float] = None, protein_pct: Optional[float] = None,
                             other_solids_pct: Optional[float] = None,
                             nonfat_solids_pct: Optional[float] = None,
                             somatic_cell_count: Optional[int] = None,
                             result_status: str = "official") -> dict:
        """Install the Market Administrator's official result, which overrides the co-op test for pricing.

        Args:
            producer_id: Producer whose result is replaced.
            month: YYYY-MM of the disputed test.
            sample_id: The Market Administrator sample now governing.
            butterfat_pct: Official butterfat percent.
            protein_pct: Official protein percent.
            other_solids_pct: Official other-solids percent.
            nonfat_solids_pct: Official nonfat-solids percent.
            somatic_cell_count: Official somatic cell count in cells per millilitre.
            result_status: official | verified.

        Returns:
            Dictionary with the superseded sample and the verified month test, or a refusal.
        """
        if producer_id not in self.config.producers:
            return self._refuse("PRODUCER_NOT_FOUND", f"No producer with id {producer_id}.", "producer_id")
        if not _valid_month(month):
            return self._refuse("INVALID_MONTH", "month must be formatted YYYY-MM.", "month")
        if sample_id not in self.config.lab_samples:
            return self._refuse("SAMPLE_NOT_FOUND", f"No sample with id {sample_id}.", "sample_id")
        test = self.config.month_tests.get(f"{producer_id}_{month}")
        if test is None or test.test_status != "disputed":
            return self._refuse("RETEST_NOT_REQUESTED",
                                f"No component retest is open for {producer_id} for {month}.", "month")
        for name, value in (("butterfat_pct", butterfat_pct), ("protein_pct", protein_pct),
                            ("other_solids_pct", other_solids_pct), ("nonfat_solids_pct", nonfat_solids_pct)):
            if value is not None and (float(value) < 0 or float(value) > 100):
                return self._refuse("INVALID_PERCENTAGE", f"{name} must be between 0 and 100.", name)
        if result_status not in ("official", "verified"):
            return self._refuse("UNKNOWN_RESULT_STATUS", "result_status must be official or verified.",
                                "result_status")

        prior_samples = [s for s in self.config.lab_samples.values()
                         if s.producer_id == producer_id and _month_of(s.sample_date) == month
                         and s.result_status != "superseded"]
        prior_samples.sort(key=lambda s: (s.sample_date, s.sample_id))
        superseded_id = None
        for sample in prior_samples:
            if sample.sample_id == sample_id:
                continue
            if superseded_id is None:
                superseded_id = sample.sample_id
            sample.result_status = "superseded"
            sample.superseded_by = sample_id

        target = self.config.lab_samples[sample_id]
        target.producer_id = producer_id
        target.sample_type = "ma_verification"
        target.lab = "market_administrator_lab"
        target.result_status = result_status
        target.superseded_by = None
        if butterfat_pct is not None:
            target.butterfat_pct = float(butterfat_pct)
        if protein_pct is not None:
            target.protein_pct = float(protein_pct)
        if other_solids_pct is not None:
            target.other_solids_pct = float(other_solids_pct)
        if nonfat_solids_pct is not None:
            target.nonfat_solids_pct = float(nonfat_solids_pct)
        if somatic_cell_count is not None:
            if int(somatic_cell_count) < 0:
                return self._refuse("INVALID_SCC", "somatic_cell_count must not be negative.",
                                    "somatic_cell_count")
            target.somatic_cell_count = int(somatic_cell_count)
            target.somatic_cell_count_thousands = _r4(int(somatic_cell_count) / 1000.0)
        if not target.sample_date:
            target.sample_date = self._today()
        if not target.tested_date:
            target.tested_date = self._today()

        test.test_status = "verified"
        test.official_source = "market_administrator_lab"
        test.retest = RetestBlock(requested_date=test.retest.requested_date, reason=test.retest.reason,
                                  split_sample_available=test.retest.split_sample_available,
                                  request_status="answered", disputed_basis=test.retest.disputed_basis)
        self.config.month_tests[f"{producer_id}_{month}"] = test
        rebuilt = self._store_month_test(producer_id, month)
        self._refresh_producer_derived(producer_id)
        stale = self._mark_pool_stale(month)
        return {
            "producer_id": producer_id, "month": month, "sample_id": sample_id,
            "superseded_sample_id": superseded_id,
            "result_status": target.result_status,
            "month_test": {
                "test_status": rebuilt.test_status, "official_source": rebuilt.official_source,
                "weighted_butterfat_pct": rebuilt.weighted_butterfat_pct,
                "weighted_protein_pct": rebuilt.weighted_protein_pct,
                "butterfat_pounds": rebuilt.butterfat_pounds,
                "protein_pounds": rebuilt.protein_pounds,
                "other_solids_pounds": rebuilt.other_solids_pounds,
                "month_avg_scc_thousands": rebuilt.month_avg_scc_thousands,
            },
            "settlement_blocked": False,
            "pool_marked_stale": stale,
        }

    # -- pricing and pooling ----------------------------------------------

    @tool
    def list_price_announcements(self, month: Optional[str] = None, kind: Optional[str] = None,
                                 status: Optional[str] = None, order_number: str = "1") -> dict:
        """See which of the month's announcements are published and which are still scheduled.

        Args:
            month: YYYY-MM the prices apply to; defaults to the desk's current month.
            kind: advanced | class_component | producer_prices.
            status: scheduled | announced.
            order_number: FMMO order number.

        Returns:
            Dictionary with the month's announcements, or a refusal.
        """
        resolved = self._resolve_month(month)
        if not _valid_month(resolved):
            return self._refuse("INVALID_MONTH", "month must be formatted YYYY-MM.", "month")
        rows = []
        for ann in self.config.announcements.values():
            if ann.month != resolved or ann.order_number != order_number:
                continue
            if kind is not None and ann.kind != kind:
                continue
            view = self._announcement_view(ann)
            if status is not None and view["status"] != status:
                continue
            rows.append(view)
        rows.sort(key=lambda r: (r["kind"], r["announcement_id"]))
        return {"month": resolved, "as_of": self._today(), "announcements": rows}

    @tool
    def get_price_announcement(self, month: str, kind: str) -> dict:
        """Obtain the exact rates a pool or settlement multiplies pounds by.

        Args:
            month: YYYY-MM the prices apply to.
            kind: advanced | class_component | producer_prices.

        Returns:
            Dictionary with the full announcement, or a refusal.
        """
        if not _valid_month(month):
            return self._refuse("INVALID_MONTH", "month must be formatted YYYY-MM.", "month")
        if kind not in ("advanced", "class_component", "producer_prices"):
            return self._refuse("UNKNOWN_ANNOUNCEMENT_KIND",
                                "kind must be advanced, class_component or producer_prices.", "kind")
        ann = self._announcement(month, kind)
        if ann is None:
            return self._refuse("ANNOUNCEMENT_NOT_FOUND",
                                f"No {kind} announcement for {month}.", "month")
        if not self._announced(ann):
            return self._refuse(
                "PRICE_NOT_YET_ANNOUNCED",
                f"The {kind} announcement for {month} is still scheduled for {ann.scheduled_date}.",
                "month", month=month, kind=kind, scheduled_date=ann.scheduled_date,
                regulation="7 CFR 1000.53" if kind != "producer_prices" else "7 CFR 1001.62")
        return self._announcement_view(ann)

    @tool
    def get_plant_utilization(self, month: Optional[str] = None, plant_id: Optional[str] = None,
                              class_name: Optional[str] = None, group_by: str = "class") -> dict:
        """Verify class balances and see how much producer milk is still unclassified before pooling.

        Args:
            month: YYYY-MM to report; defaults to the desk's current month.
            plant_id: Restrict to one plant; null returns all pool plants.
            class_name: I | II | III | IV.
            group_by: day | class | source.

        Returns:
            Dictionary with the grouped totals, receipts, overage and unclassified cwt.
        """
        resolved = self._resolve_month(month)
        if not _valid_month(resolved):
            return self._refuse("INVALID_MONTH", "month must be formatted YYYY-MM.", "month")
        if group_by not in ("day", "class", "source"):
            return self._refuse("INVALID_GROUP_BY", "group_by must be day, class or source.", "group_by")
        if class_name is not None and class_name not in ("I", "II", "III", "IV"):
            return self._refuse("UNKNOWN_CLASS", "class must be I, II, III or IV.", "class_name")
        plant_ids = [plant_id] if plant_id else list(self.config.profile.pool_plant_ids)
        for pid in plant_ids:
            if pid not in self.config.pool_plants:
                return self._refuse("PLANT_NOT_FOUND", f"No plant with id {pid}.", "plant_id")
        rows = [r for r in self.config.utilization.values()
                if r.month == resolved and r.plant_id in plant_ids]
        if class_name is not None:
            rows = [r for r in rows if r.class_ == class_name]
        rows.sort(key=lambda r: (r.utilization_date, r.utilization_id))
        groups: Dict[str, dict] = {}
        for row in rows:
            key = {"class": row.class_, "source": row.source, "day": row.utilization_date}[group_by]
            bucket = groups.setdefault(key, {
                group_by: key, "product_pounds": 0.0, "pounds_of_skim_milk": 0.0,
                "pounds_of_butterfat": 0.0, "pounds_of_protein": 0.0,
                "pounds_of_other_solids": 0.0, "pounds_of_nonfat_solids": 0.0})
            bucket["product_pounds"] = _r4(bucket["product_pounds"] + row.product_pounds)
            bucket["pounds_of_skim_milk"] = _r4(bucket["pounds_of_skim_milk"] + row.pounds_of_skim_milk)
            bucket["pounds_of_butterfat"] = _r4(bucket["pounds_of_butterfat"] + row.pounds_of_butterfat)
            bucket["pounds_of_protein"] = _r4(bucket["pounds_of_protein"] + row.pounds_of_protein)
            bucket["pounds_of_other_solids"] = _r4(bucket["pounds_of_other_solids"] + row.pounds_of_other_solids)
            bucket["pounds_of_nonfat_solids"] = _r4(bucket["pounds_of_nonfat_solids"] + row.pounds_of_nonfat_solids)
        ordered = [groups[k] for k in sorted(groups)]
        plants = []
        for pid in plant_ids:
            plant = self.config.pool_plants[pid]
            plants.append({"plant_id": plant.plant_id, "plant_name": plant.plant_name,
                           "pool_status": plant.pool_status,
                           "location_adjustment_cents_per_cwt": plant.location_adjustment_cents_per_cwt,
                           "reconstitutes_milk": plant.reconstitutes_milk})
        producer_milk_cwt = _r4(sum(p.pounds for p in self._month_producer_milk(resolved)) / 100.0)
        return {
            "month": resolved, "group_by": group_by, "plants": plants, "groups": ordered,
            "receipts_cwt": producer_milk_cwt,
            "overage_pounds": _r4(sum(r.overage_pounds or 0.0 for r in rows)),
            "unclassified_cwt": _r4(producer_milk_cwt - self._classified_cwt(resolved)),
        }

    @tool
    def record_plant_utilization(self, plant_id: str, utilization_date: str, class_name: str,
                                 product_pounds: Optional[float] = None,
                                 pounds_of_skim_milk: Optional[float] = None,
                                 pounds_of_butterfat: Optional[float] = None,
                                 pounds_of_protein: Optional[float] = None,
                                 pounds_of_other_solids: Optional[float] = None,
                                 pounds_of_nonfat_solids: Optional[float] = None,
                                 source: str = "producer_milk", receipts_cwt: Optional[float] = None,
                                 overage_pounds: Optional[float] = None) -> dict:
        """Classify the month's milk into Classes I-IV, the input the pool cannot be computed without.

        Args:
            plant_id: Classifying plant.
            utilization_date: Date the milk was used.
            class_name: I | II | III | IV.
            product_pounds: Product pounds of the disposition.
            pounds_of_skim_milk: Skim milk pounds.
            pounds_of_butterfat: Butterfat pounds.
            pounds_of_protein: Protein pounds.
            pounds_of_other_solids: Other-solids pounds.
            pounds_of_nonfat_solids: Nonfat-solids pounds.
            source: producer_milk | other_pool_plant | other_source_milk | inventory_begin | inventory_end.
            receipts_cwt: Hundredweight of producer milk received that date.
            overage_pounds: Skim / butterfat overage for the row.

        Returns:
            Dictionary with the created utilization row, or a refusal.
        """
        if plant_id not in self.config.pool_plants:
            return self._refuse("PLANT_NOT_FOUND", f"No plant with id {plant_id}.", "plant_id")
        if not _valid_date(utilization_date):
            return self._refuse("INVALID_DATE", "utilization_date must be formatted YYYY-MM-DD.",
                                "utilization_date")
        if class_name not in ("I", "II", "III", "IV"):
            return self._refuse("UNKNOWN_CLASS", "class must be I, II, III or IV.", "class_name")
        known_sources = ("producer_milk", "other_pool_plant", "other_source_milk",
                         "inventory_begin", "inventory_end")
        if source not in known_sources:
            return self._refuse("UNKNOWN_SOURCE", f"source '{source}' is not a utilization source.", "source")
        for name, value in (("product_pounds", product_pounds), ("pounds_of_skim_milk", pounds_of_skim_milk),
                            ("pounds_of_butterfat", pounds_of_butterfat),
                            ("pounds_of_protein", pounds_of_protein),
                            ("pounds_of_other_solids", pounds_of_other_solids),
                            ("pounds_of_nonfat_solids", pounds_of_nonfat_solids)):
            if value is not None and float(value) < 0:
                return self._refuse("INVALID_POUNDS", f"{name} must not be negative.", name)

        month = _month_of(utilization_date)
        skim = float(pounds_of_skim_milk or 0.0)
        butterfat = float(pounds_of_butterfat or 0.0)
        producer_milk_cwt = _r4(sum(p.pounds for p in self._month_producer_milk(month)) / 100.0)
        producer_id_milk = self._classified_cwt(month)
        if source == "producer_milk":
            projected = producer_id_milk + (skim + butterfat) / 100.0
            tolerance = producer_milk_cwt * float(self.config.profile.policy_windows.overage_tolerance_pct) / 100.0
            if projected - producer_milk_cwt > tolerance:
                excess = (projected - producer_milk_cwt) / producer_milk_cwt * 100.0 if producer_milk_cwt else 0.0
                return self._refuse(
                    "COMPONENT_BALANCE_OUT_OF_TOLERANCE",
                    "Recording this row would put overage at {:.2f}% of receipts, beyond the {}% tolerance.".format(
                        excess, self.config.profile.policy_windows.overage_tolerance_pct),
                    "pounds_of_skim_milk")

        seq = self._next_seq("utilization")
        utilization_id = f"UT-{month}-{plant_id.replace('-', '')}-{seq:04d}"
        row = PlantUtilization(
            utilization_id=utilization_id, plant_id=plant_id, utilization_date=utilization_date,
            month=month, class_=class_name,
            product_pounds=float(product_pounds or (skim + butterfat)),
            pounds_of_skim_milk=skim, pounds_of_butterfat=butterfat,
            pounds_of_protein=float(pounds_of_protein or 0.0),
            pounds_of_other_solids=float(pounds_of_other_solids or 0.0),
            pounds_of_nonfat_solids=float(pounds_of_nonfat_solids or 0.0),
            source=source, receipts_cwt=receipts_cwt, overage_pounds=overage_pounds)
        self.config.utilization[utilization_id] = row
        stale = self._mark_pool_stale(month)
        data = row.model_dump()
        data["class"] = data.pop("class_")
        data["unclassified_cwt"] = _r4(producer_milk_cwt - self._classified_cwt(month))
        data["pool_marked_stale"] = stale
        return data

    @tool
    def compute_market_pool(self, month: str, plant_ids: Optional[List[str]] = None,
                            computed_date: Optional[str] = None) -> dict:
        """Produce the month's handler value, uniform price basis and the co-op's fund obligation.

        Args:
            month: YYYY-MM to pool.
            plant_ids: Plants to include; null uses every pool plant in the profile.
            computed_date: Date of computation; defaults to the desk's today.

        Returns:
            Dictionary with the computed pool, or a refusal.
        """
        if not _valid_month(month):
            return self._refuse("INVALID_MONTH", "month must be formatted YYYY-MM.", "month")
        if computed_date is None or computed_date == "today":
            computed_date = self._today()
        if not _valid_date(computed_date):
            return self._refuse("INVALID_DATE", "computed_date must be formatted YYYY-MM-DD.", "computed_date")
        selected = list(plant_ids) if plant_ids else list(self.config.profile.pool_plant_ids)
        for pid in selected:
            if pid not in self.config.pool_plants:
                return self._refuse("PLANT_NOT_FOUND", f"No plant with id {pid}.", "plant_ids")
        class_ann = self._announcement(month, "class_component")
        if class_ann is None:
            return self._refuse("ANNOUNCEMENT_NOT_FOUND",
                                f"No class and component announcement for {month}.", "month")
        if not self._announced(class_ann):
            return self._refuse(
                "PRICE_NOT_ANNOUNCED",
                f"The {month} class and component prices are still scheduled for {class_ann.scheduled_date}.",
                "month", scheduled_date=class_ann.scheduled_date, regulation="7 CFR 1000.53(a)")
        ppd_ann = self._announcement(month, "producer_prices")
        if ppd_ann is None or not self._announced(ppd_ann):
            scheduled = ppd_ann.scheduled_date if ppd_ann is not None else ""
            return self._refuse(
                "PRICE_NOT_ANNOUNCED",
                f"The {month} producer price differential is still scheduled for {scheduled}.",
                "month", scheduled_date=scheduled, regulation="7 CFR 1001.62")

        producer_ids = sorted({p.producer_id for p in self._month_producer_milk(month)})
        offenders = []
        built_tests: Dict[str, ProducerMonthTest] = {}
        for producer_id in producer_ids:
            test = self._build_month_test(producer_id, month)
            built_tests[producer_id] = test
            if test.test_status not in ("complete", "verified"):
                offenders.append({
                    "producer_id": producer_id, "test_status": test.test_status,
                    "missing_samples": len(test.missing_samples)})
        if offenders:
            return self._refuse("TESTS_INCOMPLETE",
                                f"{month} month tests are not complete or verified for {len(offenders)} producers.",
                                "month", producers=offenders)

        producer_milk = self._month_producer_milk(month)
        producer_milk_cwt = _r4(sum(p.pounds for p in producer_milk) / 100.0)
        unclassified = _r4(producer_milk_cwt - self._classified_cwt(month))
        tolerance = producer_milk_cwt * float(self.config.profile.policy_windows.overage_tolerance_pct) / 100.0
        if abs(unclassified) > tolerance:
            return self._refuse("UTILIZATION_UNCLASSIFIED",
                                f"{unclassified} cwt of producer milk is still unclassified for {month}.",
                                "month", unclassified_cwt=unclassified)

        rows = [r for r in self.config.utilization.values()
                if r.month == month and r.plant_id in selected]

        def skim_cwt(row) -> float:
            return row.pounds_of_skim_milk / 100.0

        class_values = {"I": 0.0, "II": 0.0, "III": 0.0, "IV": 0.0}
        location_net = 0.0
        for row in rows:
            plant = self.config.pool_plants[row.plant_id]
            if row.class_ == "I":
                class_values["I"] += skim_cwt(row) * float(class_ann.class_i_skim_price or 0.0)
                class_values["I"] += (row.pounds_of_butterfat / 100.0) * float(class_ann.class_i_butterfat_price or 0.0)
                location_net += skim_cwt(row) * plant.location_adjustment_cents_per_cwt / 100.0
            elif row.class_ == "II":
                class_values["II"] += skim_cwt(row) * float(class_ann.class_ii_skim_price or 0.0)
                class_values["II"] += (row.pounds_of_butterfat / 100.0) * float(class_ann.class_ii_butterfat_price or 0.0)
            elif row.class_ == "III":
                class_values["III"] += row.pounds_of_protein * float(class_ann.protein_price or 0.0)
                class_values["III"] += row.pounds_of_other_solids * float(class_ann.other_solids_price or 0.0)
                class_values["III"] += (row.pounds_of_butterfat / 100.0) * float(class_ann.butterfat_price or 0.0)
            elif row.class_ == "IV":
                class_values["IV"] += skim_cwt(row) * float(class_ann.class_iv_skim_price or 0.0)
                class_values["IV"] += (row.pounds_of_butterfat / 100.0) * float(class_ann.butterfat_price or 0.0)
        class_values = {k: _r2(v) for k, v in class_values.items()}
        location_net = _r2(location_net)

        overage_pounds = sum(r.overage_pounds or 0.0 for r in rows if r.source == "producer_milk")
        overage_value = _r2(overage_pounds / 100.0 * float(class_ann.class_iv_skim_price or 0.0))
        esl_adjustment = _r2(float(class_ann.class_i_esl_adjustment or 0.0) * producer_milk_cwt)
        reconstituted = 0.0
        for pid in selected:
            plant = self.config.pool_plants[pid]
            if plant.reconstitutes_milk:
                plant_cwt = sum((r.pounds_of_skim_milk + r.pounds_of_butterfat) / 100.0
                                for r in rows if r.plant_id == pid)
                reconstituted += plant_cwt * 1.00
        reconstituted = _r2(reconstituted)

        handler_value = _r2(sum(class_values.values()) + overage_value + location_net
                            + esl_adjustment - reconstituted)

        ppd = float(ppd_ann.producer_price_differential or 0.0)
        butterfat_price = float(class_ann.butterfat_price or 0.0)
        protein_price = float(class_ann.protein_price or 0.0)
        other_solids_price = float(class_ann.other_solids_price or 0.0)
        scc_rate = float(class_ann.somatic_cell_adjustment_rate or 0.0)
        standard = float(self.config.profile.policy_windows.scc_standard_thousands)

        value_producer = 0.0
        bf_total = 0.0
        protein_total = 0.0
        os_total = 0.0
        scc_amount = 0.0
        scc_weight = 0.0
        for producer_id in producer_ids:
            test = built_tests[producer_id]
            cwt = _r4(sum(p.pounds for p in self._month_producer_milk(month)
                          if p.producer_id == producer_id) / 100.0)
            adjustment = self._producer_farm_adjustment(producer_id, month) / 100.0
            value_producer += cwt * (ppd + adjustment)
            value_producer += test.butterfat_pounds * butterfat_price
            value_producer += test.protein_pounds * protein_price
            value_producer += test.other_solids_pounds * other_solids_price
            per_cwt = _r2(scc_rate * (standard - test.month_avg_scc_thousands))
            scc_amount += per_cwt * cwt
            scc_weight += cwt
            bf_total += test.butterfat_pounds
            protein_total += test.protein_pounds
            os_total += test.other_solids_pounds
        value_producer = _r2(value_producer)
        scc_amount = _r2(scc_amount)
        market_scc = _r4(scc_weight and (sum(built_tests[p].month_avg_scc_thousands
                                              * _r4(sum(x.pounds for x in self._month_producer_milk(month)
                                                        if x.producer_id == p) / 100.0)
                                              for p in producer_ids) / scc_weight) or 0.0)

        difference = _r2(handler_value - value_producer)
        direction = "pay_to_fund" if difference >= 0 else "receive_from_fund"
        psf_due = _roll_business_day(_add_days(
            self._effective_announced_date(ppd_ann) or ppd_ann.scheduled_date,
            int(self.config.profile.policy_windows.psf_receipt_days_after_announcement)))

        included = True
        exclusion_reason = None
        prior_pool = self.config.pools.get(f"POOL-{_prev_month(month)}")
        if prior_pool is not None and prior_pool.psf_direction == "pay_to_fund" \
                and prior_pool.psf_settlement_amount > 0:
            if self._pool_paid_amount(prior_pool.pool_id) + 1e-6 < prior_pool.psf_settlement_amount:
                included = False
                exclusion_reason = "UNPAID_PRIOR_FUND_OBLIGATION"

        existing = self.config.pools.get(f"POOL-{month}")
        reflag = existing is not None and existing.status == "computed"
        pool = MarketPool(
            pool_id=f"POOL-{month}", month=month, order_number=self.config.profile.order_number,
            announcement_ids=[class_ann.announcement_id, ppd_ann.announcement_id],
            class_values=class_values, overage_value=overage_value,
            location_adjustment_net=location_net, esl_adjustment=esl_adjustment,
            reconstituted_milk_deduction=reconstituted, handler_value_of_milk=handler_value,
            producer_milk_cwt=producer_milk_cwt, producer_butterfat_pounds=_r4(bf_total),
            producer_protein_pounds=_r4(protein_total), producer_other_solids_pounds=_r4(os_total),
            value_of_producer_milk=value_producer,
            psf_settlement_amount=abs(difference), psf_direction=direction,
            psf_due_date=psf_due,
            somatic_cell_adjustment=SomaticCellAdjustment(
                rate=scc_rate, market_avg_scc_thousands=market_scc, amount=scc_amount),
            uniform_price=ppd_ann.statistical_uniform_price,
            producer_price_differential=ppd_ann.producer_price_differential,
            included_in_pool=included, exclusion_reason=exclusion_reason,
            status="computed", computed_date=computed_date,
            notes="Handler value of milk per 7 CFR 1001.60; fund obligation per 7 CFR 1001.71.")
        if reflag:
            self._mark_pool_stale(month)
        for producer_id, test in built_tests.items():
            self.config.month_tests[f"{producer_id}_{month}"] = test
        self.config.pools[pool.pool_id] = pool
        return pool.model_dump()

    @tool
    def get_market_pool(self, pool_id: Optional[str] = None, month: Optional[str] = None,
                        include_lines: bool = True) -> dict:
        """Verify a computed pool and read the producer price differential a settlement uses.

        Args:
            pool_id: Pool to read, e.g. POOL-2025-08.
            month: YYYY-MM used when pool_id is omitted.
            include_lines: Include the per-class value lines.

        Returns:
            Dictionary with the stored pool, or a refusal.
        """
        key = pool_id
        if key is None:
            if month is None or not _valid_month(month):
                return self._refuse("INVALID_MONTH", "Provide pool_id or a YYYY-MM month.", "month")
            key = f"POOL-{month}"
        pool = self.config.pools.get(key)
        if pool is None:
            return self._refuse("POOL_NOT_FOUND", f"No pool for {key}.", "pool_id" if pool_id else "month")
        data = pool.model_dump()
        if not include_lines:
            data.pop("class_values", None)
        data["payments"] = [p.model_dump() for p in self.config.payments.values() if p.pool_id == key]
        return data

    # -- settlement and payment -------------------------------------------

    @tool
    def compute_producer_settlement(self, producer_id: str, month: str,
                                    as_of: Optional[str] = None) -> dict:
        """Price one member's month from the computed pool and the announced rates.

        Args:
            producer_id: Member to settle.
            month: YYYY-MM to settle.
            as_of: Date the settlement is computed; defaults to the desk's today.

        Returns:
            Dictionary with the computed settlement, or a refusal.
        """
        producer = self.config.producers.get(producer_id)
        if producer is None:
            return self._refuse("PRODUCER_NOT_FOUND", f"No producer with id {producer_id}.", "producer_id")
        if not _valid_month(month):
            return self._refuse("INVALID_MONTH", "month must be formatted YYYY-MM.", "month")
        computation_date = as_of or self._today()
        if computation_date == "today":
            computation_date = self._today()
        if not _valid_date(computation_date):
            return self._refuse("INVALID_DATE", "as_of must be formatted YYYY-MM-DD.", "as_of")

        pool = self.config.pools.get(f"POOL-{month}")
        if pool is None or pool.status != "computed":
            return self._refuse(
                "POOL_NOT_COMPUTED",
                f"The {month} pool is not computed. Recompute it before settling.",
                "month")
        test = self._build_month_test(producer_id, month)
        if test.test_status == "disputed":
            return self._refuse("TEST_DISPUTED",
                                f"The {month} month test for {producer_id} is under challenge.",
                                "month")
        if test.test_status not in ("complete", "verified"):
            return self._refuse("TEST_INCOMPLETE",
                                f"The {month} month test for {producer_id} is incomplete "
                                f"({test.samples_used} of {test.samples_expected} samples).",
                                "month")
        if producer.quality_hold is not None and producer.quality_hold.reinstatement_status != "cleared":
            return self._refuse(
                "PRODUCER_SUSPENDED_QUALITY_HOLD",
                f"Producer {producer_id} is under quality hold {producer.quality_hold.hold_id}.",
                "producer_id")
        pickups = self._pooled_pickups(producer_id, month)
        if not pickups:
            return self._refuse("NO_POOLED_MILK",
                                f"{producer_id} has no pooled milk for {month}.", "month")

        class_ann = self._announcement(month, "class_component")
        if class_ann is None or not self._announced(class_ann):
            return self._refuse("PRICE_NOT_ANNOUNCED",
                                f"The {month} class and component prices are not announced.", "month")

        pounds = _r4(sum(p.pounds for p in pickups))
        cwt = _r4(pounds / 100.0)
        adjustment_dollars = self._producer_farm_adjustment(producer_id, month) / 100.0
        ppd_rate = _r4(float(pool.producer_price_differential or 0.0) + adjustment_dollars)
        butterfat_price = float(class_ann.butterfat_price or 0.0)
        protein_price = float(class_ann.protein_price or 0.0)
        other_solids_price = float(class_ann.other_solids_price or 0.0)
        scc_rate = float(class_ann.somatic_cell_adjustment_rate or 0.0)
        standard = float(self.config.profile.policy_windows.scc_standard_thousands)
        scc = test.month_avg_scc_thousands
        scc_per_cwt = _r2(scc_rate * (standard - scc))

        lines = [
            SettlementLine(code="ppd_cwt", basis="cwt", rate=ppd_rate, amount=_r2(cwt * ppd_rate)),
            SettlementLine(code="butterfat", basis="pounds", rate=butterfat_price,
                           amount=_r2(test.butterfat_pounds * butterfat_price)),
            SettlementLine(code="protein", basis="pounds", rate=protein_price,
                           amount=_r2(test.protein_pounds * protein_price)),
            SettlementLine(code="other_solids", basis="pounds", rate=other_solids_price,
                           amount=_r2(test.other_solids_pounds * other_solids_price)),
            SettlementLine(code="somatic_cell_adjustment", basis="cwt", rate=scc_per_cwt,
                           amount=_r2(cwt * scc_per_cwt)),
        ]
        gross = _r2(sum(line.amount for line in lines))
        deductions = self._deduction_lines(producer, cwt, pounds)
        total_deductions = _r2(sum(d.amount for d in deductions))
        prior_error = 0.0
        existing = self.config.settlements.get(self._settlement_id(producer, month))
        if existing is not None:
            prior_error = existing.prior_period_error
        net = _r2(gross - total_deductions + prior_error)

        previous_lowest = self._lowest_class_price(_prev_month(month))
        partial_cwt = _r4(sum(p.pounds for p in pickups if int(p.pickup_date[8:10]) <= 15) / 100.0)
        suppressed = bool(pickups) and max(int(p.pickup_date[8:10]) for p in pickups) < 23
        rate_basis = "lowest announced class price, prior month"
        partial_rate = previous_lowest or 0.0
        partial_amount = _r2(0.0 if suppressed else partial_cwt * partial_rate)
        partial = PartialPayment(
            cwt_basis=partial_cwt, rate_basis=rate_basis, rate=partial_rate, amount=partial_amount,
            due_date=_roll_business_day(_day_in_month(month, int(self.config.profile.policy_windows.producer_partial_payment_day))),
            paid_date=None, status="not_required" if suppressed else "scheduled")
        final_amount = _r2(net - partial_amount)
        final = FinalPayment(amount=final_amount, due_date=self._final_due_date(month),
                             paid_date=None, status="scheduled")

        status = "computed"
        if existing is not None:
            if existing.final_payment.status in ("paid", "late"):
                status = "final_paid"
                final = existing.final_payment
                partial = existing.partial_payment
                final_amount = final.amount
            elif existing.partial_payment.status in ("paid", "late", "not_required"):
                status = "partial_paid"
                partial = existing.partial_payment
                final = FinalPayment(amount=_r2(net - partial.amount), due_date=self._final_due_date(month),
                                     paid_date=None, status="scheduled")

        settlement_id = self._settlement_id(producer, month)
        settlement = ProducerSettlement(
            settlement_id=settlement_id, producer_id=producer_id, month=month,
            pounds=pounds, cwt=cwt, butterfat_pounds=test.butterfat_pounds,
            protein_pounds=test.protein_pounds, other_solids_pounds=test.other_solids_pounds,
            month_avg_scc_thousands=scc, lines=lines, gross_value=gross,
            deductions=deductions, total_deductions=total_deductions,
            prior_period_error=prior_error, partial_payment=partial, final_payment=final,
            somatic_cell_adjustment=SccBlock(rate=scc_rate, standard_thousands=standard,
                                             producer_scc_thousands=scc, cents_per_cwt=scc_per_cwt),
            net_payable=net, status=status,
            excluded_load_ids=[p.pickup_id for p in self._excluded_pickups(producer_id, month)],
            statement=StatementRef(
                statement_id=f"STMT-{month}-{producer.payroll_number or producer_id}",
                issued_date=(final.due_date if status in ("computed", "partial_paid", "final_paid") else None),
                delivery_method="mail"))
        self.config.settlements[settlement_id] = settlement
        self.config.month_tests[f"{producer_id}_{month}"] = test
        data = settlement.model_dump()
        data["month_avg_scc_thousands"] = scc
        return data

    @tool
    def list_settlements(self, month: str, status: Optional[str] = None, producer_id: Optional[str] = None,
                         overdue_only: bool = False, limit: int = 50) -> dict:
        """The month's payment queue: which checks are computed, partially paid, fully paid or overdue.

        Args:
            month: YYYY-MM to list.
            status: draft | computed | partial_paid | final_paid | adjusted.
            producer_id: Restrict to one producer.
            overdue_only: True returns only settlements past the final payment due date and unpaid.
            limit: Page size.

        Returns:
            Dictionary with the month's settlements, or a refusal.
        """
        if not _valid_month(month):
            return self._refuse("INVALID_MONTH", "month must be formatted YYYY-MM.", "month")
        rows = [s for s in self.config.settlements.values() if s.month == month]
        if status is not None:
            rows = [s for s in rows if s.status == status]
        if producer_id is not None:
            rows = [s for s in rows if s.producer_id == producer_id]
        if overdue_only:
            rows = [s for s in rows
                    if s.final_payment.paid_date is None and s.final_payment.due_date is not None
                    and self._today() > s.final_payment.due_date]
        rows.sort(key=lambda s: (s.producer_id, s.settlement_id))
        out = []
        for s in rows[:max(int(limit), 1)]:
            days = None
            if s.final_payment.due_date is not None:
                days = -_day_gap(self._today(), s.final_payment.due_date)
            out.append({
                "settlement_id": s.settlement_id, "producer_id": s.producer_id, "cwt": s.cwt,
                "net_payable": s.net_payable,
                "partial_due_date": s.partial_payment.due_date,
                "partial_paid_date": s.partial_payment.paid_date,
                "final_due_date": s.final_payment.due_date,
                "final_paid_date": s.final_payment.paid_date,
                "status": s.status, "days_to_final_due": days,
            })
        return {"month": month, "as_of": self._today(), "settlements": out}

    @tool
    def get_settlement(self, settlement_id: str, include_lines: bool = True,
                       include_payments: bool = True) -> dict:
        """Verify every line, deduction and payment of a computed check before money moves.

        Args:
            settlement_id: Settlement to read.
            include_lines: Include priced lines, deductions and the somatic-cell block.
            include_payments: Include the payment rows recorded against this settlement.

        Returns:
            Dictionary with the stored settlement, or a refusal.
        """
        settlement = self.config.settlements.get(settlement_id)
        if settlement is None:
            return self._refuse("SETTLEMENT_NOT_FOUND", f"No settlement with id {settlement_id}.",
                                "settlement_id")
        data = settlement.model_dump()
        if not include_lines:
            data.pop("lines", None)
            data.pop("deductions", None)
            data.pop("somatic_cell_adjustment", None)
        if include_payments:
            data["payments"] = [p.model_dump() for p in self._payments_for(settlement_id)]
        data["days_to_final_due"] = None
        if settlement.final_payment.due_date is not None:
            data["days_to_final_due"] = -_day_gap(self._today(), settlement.final_payment.due_date)
        return data

    @tool
    def get_producer_statement(self, settlement_id: str, format: str = "json") -> dict:
        """Issue the supporting statement the order requires with the payment.

        Args:
            settlement_id: Settlement to render.
            format: json | text.

        Returns:
            Dictionary with the mandated statement elements, or a refusal.
        """
        settlement = self.config.settlements.get(settlement_id)
        if settlement is None:
            return self._refuse("SETTLEMENT_NOT_FOUND", f"No settlement with id {settlement_id}.",
                                "settlement_id")
        if settlement.status == "draft":
            return self._refuse("SETTLEMENT_NOT_COMPUTED",
                                f"Settlement {settlement_id} has no computed payment to state.",
                                "settlement_id")
        if format not in ("json", "text"):
            return self._refuse("INVALID_FORMAT", "format must be json or text.", "format")
        producer = self.config.producers.get(settlement.producer_id)
        if producer is None:
            return self._refuse("PRODUCER_NOT_FOUND",
                                f"No producer with id {settlement.producer_id}.", "settlement_id")
        pickups = self._pooled_pickups(settlement.producer_id, settlement.month)
        daily: Dict[str, float] = {}
        for pickup in pickups:
            daily[pickup.pickup_date] = _r4(daily.get(pickup.pickup_date, 0.0) + pickup.pounds)
        dates = sorted(daily)
        pool = self.config.pools.get(f"POOL-{settlement.month}")
        class_ann = self._announcement(settlement.month, "class_component")
        minimum_rates = {
            "ppd": None if pool is None else pool.producer_price_differential,
            "butterfat_price": None if class_ann is None else class_ann.butterfat_price,
            "protein_price": None if class_ann is None else class_ann.protein_price,
            "other_solids_price": None if class_ann is None else class_ann.other_solids_price,
            "somatic_cell_adjustment_rate": None if class_ann is None else class_ann.somatic_cell_adjustment_rate,
            "statistical_uniform_price": None if pool is None else pool.uniform_price,
        }
        statement = {
            "statement_id": settlement.statement.statement_id,
            "settlement_id": settlement.settlement_id,
            "producer": {
                "name": producer.name,
                "address": producer.address.model_dump(),
                "grade_a_identifier": producer.grade_a_identifier,
                "payroll_number": producer.payroll_number,
            },
            "month": settlement.month,
            "receipts": {
                "dates_received": dates,
                "daily_pounds": [daily[d] for d in dates],
                "days_received": len(dates),
                "total_pounds": settlement.pounds,
            },
            "components": {
                "butterfat_pounds": settlement.butterfat_pounds,
                "protein_pounds": settlement.protein_pounds,
                "other_solids_pounds": settlement.other_solids_pounds,
                "month_avg_scc_thousands": settlement.month_avg_scc_thousands,
            },
            "minimum_rates": minimum_rates,
            "rate_used": {
                "ppd": None if pool is None else pool.producer_price_differential,
                "note": "Announced producer price differential (7 CFR 1001.62)",
            },
            "deductions": [
                {"nature": d.description, "rate_basis": d.basis, "rate": d.rate, "amount": d.amount}
                for d in settlement.deductions
            ],
            "partial_payment": settlement.partial_payment.amount,
            "net_amount_of_payment": settlement.net_payable,
            "final_payment_due_date": settlement.final_payment.due_date,
            "issued_date": settlement.statement.issued_date,
            "retainable": True,
        }
        if format == "text":
            lines = [
                f"SUPPORTING STATEMENT {statement['statement_id']}",
                f"Producer: {producer.name}",
                "Address: {} {} {} {}".format(producer.address.line1, producer.address.city,
                                              producer.address.state, producer.address.postal_code),
                f"Grade A identifier: {producer.grade_a_identifier}   Payroll number: {producer.payroll_number}",
                f"Month of receipt: {settlement.month}   Days received: {len(dates)}",
                "Daily pounds: " + ", ".join(f"{d}={daily[d]:.0f}" for d in dates),
                f"Total pounds: {settlement.pounds:.0f}",
                "Butterfat {:.2f} lb   Protein {:.2f} lb   Other solids {:.2f} lb".format(
                    settlement.butterfat_pounds, settlement.protein_pounds, settlement.other_solids_pounds),
                "Minimum rates: " + ", ".join(f"{k}={v}" for k, v in sorted(minimum_rates.items())),
                f"Rate used: PPD {minimum_rates['ppd']} (7 CFR 1001.62)",
                "Deductions: " + "; ".join(f"{d.description} ({d.basis}) {d.rate} = {d.amount}"
                                           for d in settlement.deductions),
                f"Partial payment: {settlement.partial_payment.amount:.2f}",
                f"Net amount of payment: {settlement.net_payable:.2f}",
                f"Final payment due: {settlement.final_payment.due_date}",
            ]
            return {"statement_id": statement["statement_id"], "settlement_id": settlement_id,
                    "format": "text", "text": "\n".join(lines), "statement": statement}
        return statement

    @tool
    def record_payment(self, settlement_id: str, kind: str, amount: float,
                       paid_date: Optional[str] = None, method: str = "ach",
                       confirmation_reference: Optional[str] = None) -> dict:
        """Make the partial payment in-month and the final payment in the following month.

        Args:
            settlement_id: Settlement being paid.
            kind: partial | final.
            amount: Dollars paid.
            paid_date: Date the payment is made; defaults to the desk's today.
            method: ach | check | wire.
            confirmation_reference: Bank or administrator reference.

        Returns:
            Dictionary with the recorded payment and the advanced settlement status, or a refusal.
        """
        settlement = self.config.settlements.get(settlement_id)
        if settlement is None:
            return self._refuse("SETTLEMENT_NOT_FOUND", f"No settlement with id {settlement_id}.",
                                "settlement_id")
        if kind not in ("partial", "final"):
            return self._refuse("INVALID_PAYMENT_KIND", "kind must be partial or final.", "kind")
        if method not in ("ach", "check", "wire"):
            return self._refuse("INVALID_METHOD", "method must be ach, check or wire.", "method")
        pool = self.config.pools.get(f"POOL-{settlement.month}")
        if pool is None or pool.status not in ("computed", "stale"):
            return self._refuse("ORDER_NOT_POOLED",
                                f"The {settlement.month} pool is not computed; the settlement cannot be paid.",
                                "settlement_id")
        when = paid_date or self._today()
        if when == "today":
            when = self._today()
        if not _valid_date(when):
            return self._refuse("INVALID_DATE", "paid_date must be formatted YYYY-MM-DD.", "paid_date")

        if kind == "partial":
            if settlement.partial_payment.paid_date is not None:
                return self._refuse("PARTIAL_ALREADY_PAID",
                                    f"Settlement {settlement_id} already has a partial payment recorded.",
                                    "settlement_id")
            producer = self.config.producers.get(settlement.producer_id)
            suppressed = producer is not None and producer.discontinued_shipments_before_23rd
            minimum = _r2(settlement.partial_payment.cwt_basis * settlement.partial_payment.rate)
            if not suppressed and float(amount) + 1e-6 < minimum:
                previous = self._lowest_class_price(_prev_month(settlement.month)) or 0.0
                return self._refuse(
                    "PARTIAL_PAYMENT_BELOW_MINIMUM",
                    "Partial payment of ${:,.2f} is below the minimum for milk received during the first "
                    "15 days: the lowest announced class price for the preceding month was ${:,.2f} per cwt "
                    "on {:,.1f} cwt.".format(float(amount), previous, settlement.partial_payment.cwt_basis),
                    "amount", regulation="7 CFR 1001.73(a)(1)", settlement_id=settlement_id)
            due = settlement.partial_payment.due_date or _roll_business_day(
                _day_in_month(settlement.month,
                              int(self.config.profile.policy_windows.producer_partial_payment_day)))
            status = "late" if when > due else "paid"
            payment = Payment(
                payment_id=f"PMT-{settlement.month}-{self._payroll(settlement)}-P", kind="producer_partial",
                settlement_id=settlement_id, pool_id=None, producer_id=settlement.producer_id,
                amount=float(amount), due_date=due, paid_date=when, status=status, method=method,
                confirmation_reference=confirmation_reference,
                note="Partial payment for the first 15 days of the month")
            self.config.payments[payment.payment_id] = payment
            settlement.partial_payment.amount = float(amount)
            settlement.partial_payment.paid_date = when
            settlement.partial_payment.status = status
            settlement.final_payment.amount = _r2(settlement.net_payable - float(amount))
            settlement.status = "partial_paid"
            if settlement.statement.issued_date is None:
                settlement.statement.issued_date = when
        else:
            expected = _r2(settlement.net_payable - settlement.partial_payment.amount)
            if settlement.final_payment.paid_date is not None:
                if abs(float(amount) - settlement.final_payment.amount) < 0.01:
                    existing_payment = None
                    for candidate in self._payments_for(settlement_id):
                        if candidate.kind == "producer_final":
                            existing_payment = candidate
                    if existing_payment is not None:
                        data = existing_payment.model_dump()
                        data["settlement_status"] = settlement.status
                        return data
                return self._refuse("FINAL_ALREADY_PAID",
                                    f"Settlement {settlement_id} already has a final payment recorded.",
                                    "settlement_id")
            if abs(float(amount) - expected) > 0.01:
                return self._refuse(
                    "PAYMENT_AMOUNT_MISMATCH",
                    "The final payment must equal the net payable minus the partial paid: expected "
                    "${:,.2f}, received ${:,.2f}.".format(expected, float(amount)),
                    "amount", expected=expected, settlement_id=settlement_id)
            due = settlement.final_payment.due_date or self._final_due_date(settlement.month)
            status = "late" if (due is not None and when > due) else "paid"
            payment = Payment(
                payment_id=f"PMT-{settlement.month}-{self._payroll(settlement)}-F", kind="producer_final",
                settlement_id=settlement_id, pool_id=None, producer_id=settlement.producer_id,
                amount=float(amount), due_date=due, paid_date=when, status=status, method=method,
                confirmation_reference=confirmation_reference,
                note="Final settlement payment for the month")
            self.config.payments[payment.payment_id] = payment
            settlement.final_payment.amount = float(amount)
            settlement.final_payment.paid_date = when
            settlement.final_payment.status = status
            settlement.status = "final_paid"
            if settlement.statement.issued_date is None:
                settlement.statement.issued_date = when

        data = payment.model_dump()
        data["settlement_status"] = settlement.status
        return data

    def _payroll(self, settlement: ProducerSettlement) -> str:
        producer = self.config.producers.get(settlement.producer_id)
        return (producer.payroll_number or settlement.producer_id) if producer is not None else settlement.producer_id

    @tool
    def record_psf_transaction(self, pool_id: str, kind: str, amount: float,
                               date: Optional[str] = None, method: str = "wire",
                               confirmation_reference: Optional[str] = None) -> dict:
        """Settle the co-op's own obligation to or from the producer-settlement fund.

        Args:
            pool_id: Pool whose fund obligation is being met.
            kind: psf_payment when the co-op owes the fund, psf_receipt when it receives.
            amount: Dollars; must equal the pool's settlement amount.
            date: Date the funds move; defaults to the desk's today.
            method: ach | check | wire.
            confirmation_reference: Administrator reference.

        Returns:
            Dictionary with the recorded fund payment, or a refusal.
        """
        pool = self.config.pools.get(pool_id)
        if pool is None:
            return self._refuse("POOL_NOT_FOUND", f"No pool with id {pool_id}.", "pool_id")
        if pool.status != "computed":
            return self._refuse("POOL_NOT_COMPUTED", f"Pool {pool_id} is not computed.", "pool_id")
        if kind not in ("psf_payment", "psf_receipt"):
            return self._refuse("INVALID_PAYMENT_KIND", "kind must be psf_payment or psf_receipt.", "kind")
        expected_kind = "psf_payment" if pool.psf_direction == "pay_to_fund" else "psf_receipt"
        if kind != expected_kind:
            return self._refuse(
                "PSF_DIRECTION_MISMATCH",
                f"The {pool.month} fund obligation is {pool.psf_direction}, so kind must be {expected_kind}.",
                "kind")
        if abs(float(amount) - pool.psf_settlement_amount) > 0.005:
            return self._refuse(
                "AMOUNT_MISMATCH",
                "The {} fund obligation is {:,.2f} {}; {:,.2f} was submitted.".format(
                    pool.month, pool.psf_settlement_amount, pool.psf_direction, float(amount)),
                "amount", expected=pool.psf_settlement_amount)
        when = date or self._today()
        if when == "today":
            when = self._today()
        if not _valid_date(when):
            return self._refuse("INVALID_DATE", "date must be formatted YYYY-MM-DD.", "date")
        due = pool.psf_due_date
        late = due is not None and when > due
        payment_id = f"PMT-{pool.month}-PSF"
        payment = Payment(
            payment_id=payment_id, kind=kind, settlement_id=None, pool_id=pool_id, producer_id=None,
            amount=float(amount), due_date=due, paid_date=when, status="late" if late else "paid",
            method=method, confirmation_reference=confirmation_reference,
            note=f"Producer-settlement fund obligation for {pool.month}")
        self.config.payments[payment_id] = payment
        data = payment.model_dump()
        data["late"] = late
        return data

    @tool
    def record_remittance(self, month: str, kind: str, amount: float,
                          paid_date: Optional[str] = None, method: str = "ach",
                          confirmation_reference: Optional[str] = None) -> dict:
        """Remit the marketing-service and dairy promotion assessments withheld from the month's settlements.

        Args:
            month: YYYY-MM whose withheld assessments are being remitted.
            kind: coop_marketing_service_remittance | promotion_assessment_remittance.
            amount: Dollars remitted to the cooperative association or the Dairy Board.
            paid_date: Date the funds move; defaults to the desk's today.
            method: ach | check | wire.
            confirmation_reference: Bank or Dairy Board reference.

        Returns:
            Dictionary with the recorded remittance and the amount the settlements withheld, or a refusal.
        """
        if not _valid_month(month):
            return self._refuse("INVALID_MONTH", "month must be formatted YYYY-MM.", "month")
        if kind not in ("coop_marketing_service_remittance", "promotion_assessment_remittance"):
            return self._refuse(
                "INVALID_PAYMENT_KIND",
                "kind must be coop_marketing_service_remittance or promotion_assessment_remittance.",
                "kind")
        if method not in ("ach", "check", "wire"):
            return self._refuse("INVALID_METHOD", "method must be ach, check or wire.", "method")
        if float(amount) < 0:
            return self._refuse("INVALID_AMOUNT", "amount must not be negative.", "amount")
        when = paid_date or self._today()
        if when == "today":
            when = self._today()
        if not _valid_date(when):
            return self._refuse("INVALID_DATE", "paid_date must be formatted YYYY-MM-DD.", "paid_date")

        codes = ("cooperative_marketing_service",) if kind == "coop_marketing_service_remittance" \
            else ("national_promotion", "qualified_program_credit")
        withheld = _r2(sum(deduction.amount for settlement in self.config.settlements.values()
                           if settlement.month == month
                           for deduction in settlement.deductions if deduction.code in codes))
        due = _roll_business_day(_day_in_month(_next_month(month), 15))
        payment_id = f"PMT-{month}-{'MSR' if kind == 'coop_marketing_service_remittance' else 'PROMO'}"
        existing = self.config.payments.get(payment_id)
        if existing is not None:
            data = existing.model_dump()
            data["already_recorded"] = True
            data["withheld_on_settlements"] = withheld
            return data

        pool = self.config.pools.get(f"POOL-{month}")
        payment = Payment(
            payment_id=payment_id, kind=kind, settlement_id=None,
            pool_id=f"POOL-{month}" if pool is not None else None, producer_id=None,
            amount=float(amount), due_date=due, paid_date=when,
            status="late" if when > due else "paid", method=method,
            confirmation_reference=confirmation_reference,
            note=f"{kind.replace('_', ' ').capitalize()} for {month}")
        self.config.payments[payment_id] = payment
        data = payment.model_dump()
        data["withheld_on_settlements"] = withheld
        return data

    @tool
    def list_producer_payments(self, month: Optional[str] = None, producer_id: Optional[str] = None,
                               kind: Optional[str] = None, status: Optional[str] = None,
                               limit: int = 100) -> dict:
        """Audit partial versus final producer payments, fund movements and deduction remittances.

        Args:
            month: YYYY-MM to list; defaults to the desk's current month.
            producer_id: Restrict to one producer.
            kind: Payment kind code.
            status: scheduled | paid | late.
            limit: Maximum rows returned.

        Returns:
            Dictionary with the matching payments and their total.
        """
        resolved = self._resolve_month(month)
        rows = []
        for payment in self.config.payments.values():
            if payment.settlement_id is not None:
                settlement = self.config.settlements.get(payment.settlement_id)
                if settlement is None or settlement.month != resolved:
                    continue
            elif payment.pool_id is not None:
                if payment.pool_id != f"POOL-{resolved}":
                    continue
            else:
                continue
            rows.append(payment)
        if producer_id is not None:
            rows = [p for p in rows if p.producer_id == producer_id]
        if kind is not None:
            rows = [p for p in rows if p.kind == kind]
        if status is not None:
            rows = [p for p in rows if p.status == status]
        rows.sort(key=lambda p: (p.paid_date or p.due_date or "", p.payment_id))
        return {"month": resolved, "total_amount": _r2(sum(p.amount for p in rows)),
                "payments": [p.model_dump() for p in rows[:max(int(limit), 1)]]}

    # -- filing, clocks and compliance ------------------------------------

    @tool
    def file_receipts_utilization_report(self, month: str, kind: str = "receipts_utilization",
                                         filed_date: Optional[str] = None,
                                         confirm: Optional[bool] = None) -> dict:
        """File the monthly report the pool depends on, and see whether it is clean or late.

        Args:
            month: YYYY-MM being reported.
            kind: receipts_utilization | producer_payroll | nmdr_drug_residue.
            filed_date: Date filed; defaults to the desk's today.
            confirm: Must be true to file.

        Returns:
            Dictionary with the filed report, or a refusal.
        """
        if not _valid_month(month):
            return self._refuse("INVALID_MONTH", "month must be formatted YYYY-MM.", "month")
        if kind not in ("receipts_utilization", "producer_payroll", "nmdr_drug_residue"):
            return self._refuse("UNKNOWN_REPORT_KIND", "kind must be a known handler report kind.", "kind")
        if confirm is not True:
            return self._refuse("CONFIRMATION_REQUIRED", "confirm must be true to file the report.", "confirm")
        when = filed_date or self._today()
        if when == "today":
            when = self._today()
        if not _valid_date(when):
            return self._refuse("INVALID_DATE", "filed_date must be formatted YYYY-MM-DD.", "filed_date")

        prefix = {"receipts_utilization": "R&U", "producer_payroll": "PAY", "nmdr_drug_residue": "NMDRD"}[kind]
        report_id = f"{prefix}-{month}"
        existing = self.config.handler_reports.get(report_id)
        if existing is not None and existing.status in ("filed", "late"):
            return self._refuse("REPORT_ALREADY_FILED",
                                f"Report {report_id} has already been filed; amend it with a correction note.",
                                "month")

        pickups = self._month_producer_milk(month)
        producer_milk_cwt = _r4(sum(p.pounds for p in pickups) / 100.0)
        classified = self._classified_cwt(month)
        tolerance = producer_milk_cwt * float(self.config.profile.policy_windows.overage_tolerance_pct) / 100.0
        if abs(producer_milk_cwt - classified) > tolerance and kind == "receipts_utilization":
            variation = (abs(producer_milk_cwt - classified) / producer_milk_cwt * 100.0) if producer_milk_cwt else 0.0
            return self._refuse(
                "COMPONENT_BALANCE_OUT_OF_TOLERANCE",
                "{:.1f}% receipts and utilization difference, beyond the {}% tolerance.".format(
                    variation, self.config.profile.policy_windows.overage_tolerance_pct),
                "month")

        receipts = ReportReceipts()
        utilization: List[ReportUtilizationLine] = []
        payroll = PayrollSummary()
        validation: List[ValidationError] = []
        if kind == "receipts_utilization":
            butterfat = protein = other = 0.0
            for producer_id in sorted({p.producer_id for p in pickups}):
                test = self._build_month_test(producer_id, month)
                butterfat += test.butterfat_pounds
                protein += test.protein_pounds
                other += test.other_solids_pounds
                if test.test_status not in ("complete", "verified"):
                    validation.append(ValidationError(
                        code="MONTH_TEST_INCOMPLETE",
                        message=f"{producer_id} month test is {test.test_status}."))
            grouped: Dict[str, dict] = {}
            for row in self.config.utilization.values():
                if row.month != month or row.source != "producer_milk":
                    continue
                bucket = grouped.setdefault(row.class_, {"skim": 0.0, "bf": 0.0, "protein": 0.0, "other": 0.0})
                bucket["skim"] += row.pounds_of_skim_milk
                bucket["bf"] += row.pounds_of_butterfat
                bucket["protein"] += row.pounds_of_protein
                bucket["other"] += row.pounds_of_other_solids
            for cls in sorted(grouped):
                bucket = grouped[cls]
                utilization.append(ReportUtilizationLine(
                    class_=cls, pounds_of_skim_milk=_r4(bucket["skim"]),
                    pounds_of_butterfat=_r4(bucket["bf"]), pounds_of_protein=_r4(bucket["protein"]),
                    pounds_of_other_solids=_r4(bucket["other"])))
            receipts = ReportReceipts(
                producer_milk_cwt=producer_milk_cwt, butterfat_pounds=_r4(butterfat),
                protein_pounds=_r4(protein), other_solids_pounds=_r4(other),
                other_source_milk_pounds=_r4(sum(r.product_pounds for r in self.config.utilization.values()
                                                 if r.month == month and r.source == "other_source_milk")),
                inventory_begin_pounds=_r4(sum(r.product_pounds for r in self.config.utilization.values()
                                               if r.month == month and r.source == "inventory_begin")),
                inventory_end_pounds=_r4(sum(r.product_pounds for r in self.config.utilization.values()
                                             if r.month == month and r.source == "inventory_end")))
        elif kind == "producer_payroll":
            rows = [s for s in self.config.settlements.values() if s.month == month]
            rows.sort(key=lambda s: s.producer_id)
            payroll = PayrollSummary(
                producer_count=len(rows), total_cwt=_r4(sum(s.cwt for s in rows)),
                total_gross=_r2(sum(s.gross_value for s in rows)),
                total_deductions=_r2(sum(s.total_deductions for s in rows)),
                total_net=_r2(sum(s.net_payable for s in rows)))
            if not rows:
                validation.append(ValidationError(
                    code="NO_SETTLEMENTS", message=f"No settlements computed for {month}."))
        else:
            tested = 0
            positive = 0
            for sample in self.config.lab_samples.values():
                if _month_of(sample.sample_date) != month:
                    continue
                if sample.drug_residue_result in ("negative", "positive"):
                    tested += 1
                if sample.drug_residue_result == "positive":
                    positive += 1
            if tested == 0:
                validation.append(ValidationError(
                    code="NO_DRUG_RESIDUE_TESTS", message=f"No drug residue tests recorded for {month}."))
            receipts = ReportReceipts(producer_milk_cwt=producer_milk_cwt)

        due_date = _roll_business_day(_day_in_month(_next_month(month),
                                                    int(self.config.profile.policy_windows.receipts_utilization_report_day)) if kind == "receipts_utilization"
                                      else _day_in_month(_next_month(month),
                                                         int(self.config.profile.policy_windows.producer_payroll_report_day)) if kind == "producer_payroll"
                                      else _day_in_month(_next_month(month), int(self.config.profile.policy_windows.receipts_utilization_report_day)))
        status = "late" if when > due_date else "filed"
        report = HandlerReport(
            report_id=report_id, kind=kind, month=month, due_date=due_date, filed_date=when,
            status=status, receipts=receipts, utilization=utilization, payroll_summary=payroll,
            validation_errors=validation,
            confirmation_number=f"MA1-{prefix.replace('&', '')}-{month}-{len(self.config.handler_reports) + 1:04d}")
        self.config.handler_reports[report_id] = report
        return report.model_dump()

    @tool
    def list_handler_reports(self, month: Optional[str] = None, kind: Optional[str] = None,
                             status: Optional[str] = None) -> dict:
        """See what the co-op has filed, what is late and what the Market Administrator rejected.

        Args:
            month: YYYY-MM to list; defaults to the desk's current month.
            kind: receipts_utilization | producer_payroll | nmdr_drug_residue.
            status: pending | filed | late | rejected.

        Returns:
            Dictionary with the matching reports.
        """
        resolved = self._resolve_month(month)
        rows = [r for r in self.config.handler_reports.values() if r.month == resolved]
        if kind is not None:
            rows = [r for r in rows if r.kind == kind]
        if status is not None:
            rows = [r for r in rows if r.status == status]
        rows.sort(key=lambda r: r.report_id)
        return {"month": resolved, "reports": [r.model_dump() for r in rows]}

    @tool
    def list_deadlines(self, month: Optional[str] = None, category: Optional[str] = None,
                       entity_ref: Optional[str] = None, horizon_days: int = 30,
                       include_overdue: bool = True) -> dict:
        """Prioritise the day's work across announcements, filings, fund and producer payments and holds.

        Args:
            month: YYYY-MM basis; defaults to the desk's current month.
            category: A deadline_categories code.
            entity_ref: Restrict to one record.
            horizon_days: How far ahead to include.
            include_overdue: Include items already past due.

        Returns:
            Dictionary with the deadline rows plus overdue and due-soon counts.
        """
        resolved = self._resolve_month(month)
        if not _valid_month(resolved):
            return self._refuse("INVALID_MONTH", "month must be formatted YYYY-MM.", "month")
        today = self._today()
        items: List[dict] = []

        def add(cat: str, ref: str, obligation: str, regulation: str, basis: str, due: Optional[str],
                met: bool) -> None:
            if due is None:
                return
            rolled = _roll_business_day(due)
            remaining = -_day_gap(today, rolled)
            if met:
                st = "MET"
            elif remaining < 0:
                st = "OVERDUE"
            elif remaining <= 7:
                st = "DUE_SOON"
            else:
                st = "SCHEDULED"
            items.append({"category": cat, "entity_ref": ref, "obligation": obligation,
                          "regulation": regulation, "basis_date": basis, "due_date": rolled,
                          "days_remaining": remaining, "status": st})

        for ann in self.config.announcements.values():
            if ann.month != resolved:
                continue
            cat = {"advanced": "ADVANCED_PRICE_ANNOUNCEMENT",
                   "class_component": "CLASS_COMPONENT_PRICE_ANNOUNCEMENT",
                   "producer_prices": "PPD_ANNOUNCEMENT"}[ann.kind]
            regulation = {"advanced": "7 CFR 1000.53(b)", "class_component": "7 CFR 1000.53(a)",
                          "producer_prices": "7 CFR 1001.62"}[ann.kind]
            basis = _day_in_month(ann.month, 1) if ann.kind == "advanced" else _month_end(ann.month)
            add(cat, ann.announcement_id,
                f"Market Administrator publishes the {ann.kind} announcement for {resolved}",
                regulation, basis, ann.scheduled_date, self._announced(ann))

        for report_id, report in sorted(self.config.handler_reports.items()):
            if report.month != resolved:
                continue
            cat = {"receipts_utilization": "RECEIPTS_UTILIZATION_REPORT",
                   "producer_payroll": "PRODUCER_PAYROLL_REPORT",
                   "nmdr_drug_residue": "NMDRD_REPORT"}[report.kind]
            regulation = "7 CFR 1001.30" if report.kind != "nmdr_drug_residue" else "NMDRD reporting instructions"
            add(cat, report.report_id, f"File the {resolved} {report.kind.replace('_', ' ')} report",
                regulation, _month_end(resolved), report.due_date,
                report.filed_date is not None)

        pool = self.config.pools.get(f"POOL-{resolved}")
        if pool is not None and pool.psf_due_date is not None:
            add("PSF_RECEIPT", pool.pool_id,
                "Funds must reach the Market Administrator for the producer-settlement fund obligation",
                "7 CFR 1001.71", self._effective_announced_date(self._announcement(resolved, "producer_prices"))
                or _month_end(resolved), pool.psf_due_date,
                self._pool_paid_amount(pool.pool_id) + 1e-6 >= pool.psf_settlement_amount)
            add("PSF_PAYMENT", pool.pool_id, "The handler's fund payment date", "7 CFR 1001.72",
                self._effective_announced_date(self._announcement(resolved, "producer_prices"))
                or _month_end(resolved), pool.psf_due_date,
                self._pool_paid_amount(pool.pool_id) + 1e-6 >= pool.psf_settlement_amount)

        for settlement in sorted(self.config.settlements.values(), key=lambda s: s.settlement_id):
            if settlement.month != resolved:
                continue
            add("PRODUCER_PARTIAL_PAYMENT", settlement.settlement_id,
                f"Partial payment received by {settlement.producer_id} for milk received the first 15 days",
                "7 CFR 1001.73(a)(1)", _day_in_month(resolved, 15),
                settlement.partial_payment.due_date, settlement.partial_payment.paid_date is not None)
            add("PRODUCER_FINAL_PAYMENT", settlement.settlement_id,
                f"Final settlement payment received by {settlement.producer_id} for {resolved} milk",
                "7 CFR 1001.73(a)(2)", _month_end(resolved),
                settlement.final_payment.due_date, settlement.final_payment.paid_date is not None)
            add("PRODUCER_STATEMENT_ISSUANCE", settlement.statement.statement_id,
                f"Issue the supporting statement to {settlement.producer_id}",
                "7 CFR 1001.73(e)", settlement.month + "-01", settlement.statement.issued_date,
                settlement.statement.issued_date is not None)

        remitted = any(p.kind == "coop_marketing_service_remittance" for p in self.config.payments.values())
        add("MARKETING_SERVICE_REMITTANCE", f"PROM-{resolved}",
            "Pay marketing-service deductions to the cooperative association with the per-producer statement",
            "7 CFR 1000.86(b)", _month_end(resolved), _day_in_month(_next_month(resolved), 15), remitted)
        promotion = any(p.kind == "promotion_assessment_remittance" for p in self.config.payments.values())
        add("PROMOTION_ASSESSMENT_REMITTANCE", f"PROMO-{resolved}",
            "Remit the dairy promotion and research assessment to the Dairy Board",
            "7 CFR 1150.152", _month_end(resolved), _day_in_month(_next_month(resolved), 15), promotion)

        for hold_id, hold in sorted(self.config.quality_holds.items()):
            if hold.reinstatement_status == "cleared":
                continue
            add("REINSTATEMENT_TEST", hold_id,
                f"Collect consecutive negative drug-residue loads before the producer is reinstated "
                f"({hold.negative_loads_since_hold} of {hold.required_negative_loads})",
                "policy_windows.drug_residue_negative_loads_for_reinstatement", hold.started_date,
                _add_days(hold.started_date, 30), False)
        for key, test in sorted(self.config.month_tests.items()):
            if test.test_status != "disputed" or test.month != resolved:
                continue
            add("COMPONENT_RETEST_WINDOW", f"{test.producer_id}:{test.month}",
                f"Resolve the component retest for {test.producer_id}",
                "7 CFR Part 1000", _month_end(test.month),
                _add_days(test.retest.requested_date or self._month_end(test.month), 14), False)

        filtered = []
        for item in items:
            if category is not None and item["category"] != category:
                continue
            if entity_ref is not None and item["entity_ref"] != entity_ref:
                continue
            if item["status"] == "OVERDUE" and not include_overdue:
                continue
            if item["status"] != "OVERDUE" and item["days_remaining"] > int(horizon_days):
                continue
            filtered.append(item)
        filtered.sort(key=lambda i: (i["due_date"], i["category"], i["entity_ref"]))
        for index, item in enumerate(filtered, start=1):
            item["deadline_id"] = f"DL-{index:04d}"
        return {
            "as_of": today, "month": resolved, "deadlines": filtered,
            "overdue_count": sum(1 for i in filtered if i["status"] == "OVERDUE"),
            "due_soon_count": sum(1 for i in filtered if i["status"] == "DUE_SOON"),
        }

    @tool
    def check_order_compliance(self, month: Optional[str] = None, producer_id: Optional[str] = None) -> dict:
        """The audit a Market Administrator would raise over a month's filings, payments and quality.

        Args:
            month: YYYY-MM audited; defaults to the desk's current month.
            producer_id: Restrict findings to one producer.

        Returns:
            Dictionary with violations and warnings drawn from the current ledger.
        """
        resolved = self._resolve_month(month)
        if not _valid_month(resolved):
            return self._refuse("INVALID_MONTH", "month must be formatted YYYY-MM.", "month")
        today = self._today()
        violations: List[dict] = []
        warnings: List[dict] = []

        def violation(code: str, ref: str, message: str, regulation: str) -> None:
            violations.append({"code": code, "entity_ref": ref, "message": message, "regulation": regulation})

        def warning(code: str, ref: str, message: str, regulation: str) -> None:
            warnings.append({"code": code, "entity_ref": ref, "message": message, "regulation": regulation})

        def relevant(ref: str) -> bool:
            return producer_id is None or ref == producer_id or ref.endswith(producer_id)

        for kind, cat, regulation in [("receipts_utilization", "R&U_REPORT_MISSED", "7 CFR 1001.30"),
                                      ("producer_payroll", "PRODUCER_PAYROLL_REPORT_MISSED", "7 CFR 1001.30"),
                                      ("nmdr_drug_residue", "NMDRD_REPORT_MISSED", "NMDRD reporting instructions")]:
            prefix = {"receipts_utilization": "R&U", "producer_payroll": "PAY", "nmdr_drug_residue": "NMDRD"}[kind]
            report_id = f"{prefix}-{resolved}"
            report = self.config.handler_reports.get(report_id)
            if producer_id is not None:
                continue
            due = _day_in_month(_next_month(resolved), int(self.config.profile.policy_windows.receipts_utilization_report_day))
            if report is None or report.filed_date is None:
                if today > due:
                    violation(cat, report_id,
                              f"The {resolved} {kind.replace('_', ' ')} report was due on {due} and has not been filed.",
                              regulation)
            elif report.status == "late":
                violation(cat, report_id, f"The {resolved} report was filed late on {report.filed_date}.", regulation)

        pool = self.config.pools.get(f"POOL-{resolved}")
        if pool is not None:
            if producer_id is None:
                paid = self._pool_paid_amount(pool.pool_id)
                if pool.psf_direction == "pay_to_fund" and paid + 1e-6 < pool.psf_settlement_amount:
                    if pool.psf_due_date is not None and today > pool.psf_due_date:
                        violation("PSF_OBLIGATION_UNPAID", pool.pool_id,
                                  f"The {resolved} fund obligation of {pool.psf_settlement_amount:,.2f} was due "
                                  f"{pool.psf_due_date} and remains unpaid.", "7 CFR 1001.71")
                    else:
                        warning("PSF_OBLIGATION_UNPAID", pool.pool_id,
                                f"The {resolved} fund obligation is unpaid; it is due {pool.psf_due_date}.",
                                "7 CFR 1001.71")
                for payment in self.config.payments.values():
                    if payment.pool_id == pool.pool_id and payment.status == "late":
                        violation("PSF_PAYMENT_LATE", payment.payment_id,
                                  f"The fund payment was made on {payment.paid_date}, after {payment.due_date}.",
                                  "7 CFR 1001.71")
                if not pool.included_in_pool:
                    violation("POOL_EXCLUDED_FOR_NONPAYMENT", pool.pool_id,
                              "The handler is excluded from the producer price differential computation "
                              "until its prior fund obligation is paid in full.", "7 CFR 1001.61")

        producer_ids = sorted({p.producer_id for p in self.config.pickups.values() if p.pool_month == resolved})
        for pid in producer_ids:
            if producer_id is not None and pid != producer_id:
                continue
            test = self.config.month_tests.get(f"{pid}_{resolved}") or self._build_month_test(pid, resolved)
            if test.test_status not in ("complete", "verified"):
                violation("MONTH_TEST_INCOMPLETE", pid,
                          f"The {resolved} month test for {pid} is {test.test_status}.", "7 CFR 1000.50(p)")
            limit = float(self.config.profile.policy_windows.scc_regulatory_limit_thousands)
            if test.month_avg_scc_thousands > limit and test.samples_used > 0:
                violation("SCC_ABOVE_REGULATORY_LIMIT", pid,
                          f"{resolved} producer milk average somatic cell count was "
                          f"{int(test.month_avg_scc_thousands * 1000):,} cells/mL, above the federal limit "
                          f"of {int(limit * 1000):,}.",
                          "Federal SCC regulatory limit (750,000 cells/mL)")
            if test.samples_used > 0 and test.month_avg_scc_thousands > 350:
                per_cwt = 0.0005 * (350 - test.month_avg_scc_thousands)
                warning("SCC_ADJUSTMENT_NEGATIVE", pid,
                        f"Producer month-average SCC of {int(test.month_avg_scc_thousands * 1000):,} gives a "
                        f"negative somatic cell adjustment of ${abs(per_cwt):.2f} per cwt.",
                        "7 CFR 1000.50(p)")
            producer = self.config.producers.get(pid)
            if producer is not None and producer.quality_hold is not None \
                    and producer.quality_hold.reinstatement_status != "cleared":
                started = producer.quality_hold.started_date
                if _day_gap(today, started) > 30:
                    violation("QUALITY_HOLD_OPEN_OVER_LIMIT", producer.quality_hold.hold_id,
                              f"Quality hold opened {started} remains open after 30 days.", "7 CFR 1001.13")

        for pickup in sorted(self.config.pickups.values(), key=lambda p: p.pickup_id):
            if pickup.pool_month != resolved:
                continue
            if not relevant(pickup.producer_id):
                continue
            if pickup.load_status == "excluded" and pickup.exclusion_code == "drug_residue_positive":
                violation("DRUG_RESIDUE_POSITIVE_LOAD", pickup.pickup_id,
                          f"Tanker load tested positive for a drug residue and was excluded from producer milk; "
                          f"no payment is due for {pickup.pounds:,.0f} pounds.",
                          "7 CFR 1001.13 (producer milk) / National Milk Drug Residue Database program")
            elif pickup.load_status == "pooled":
                sample = self._governing_sample_for_pickup(pickup.pickup_id)
                if sample is not None and sample.drug_residue_result == "positive":
                    violation("DRUG_RESIDUE_POSITIVE_LOAD", pickup.pickup_id,
                              f"Tanker load tested positive for a drug residue and must be excluded from "
                              f"producer milk ({pickup.pounds:,.0f} pounds).",
                              "7 CFR 1001.13 (producer milk) / National Medical Drug Residue Database program")

        pickups = self._month_producer_milk(resolved)
        total_pounds = sum(p.pounds for p in pickups)
        diverted = sum(p.pounds for p in pickups if p.load_status == "diverted")
        if total_pounds > 0 and producer_id is None:
            limit_pct = (float(self.config.profile.policy_windows.diversion_limit_pct_sep_nov)
                         if resolved[5:7] in ("09", "10", "11")
                         else float(self.config.profile.policy_windows.diversion_limit_pct_other_months))
            pct = diverted / total_pounds * 100.0
            if pct > limit_pct:
                violation("OVER_DIVERSION_LIMIT", resolved,
                          f"{pct:.1f}% of producer milk was diverted, above the {limit_pct:.0f}% limit.",
                          "7 CFR 1001.13(d)(2)")

        if producer_id is None:
            producer_milk_cwt = _r4(total_pounds / 100.0)
            if abs(_r4(producer_milk_cwt - self._classified_cwt(resolved))) > \
                    producer_milk_cwt * float(self.config.profile.policy_windows.overage_tolerance_pct) / 100.0:
                violation("UTILIZATION_UNCLASSIFIED", resolved,
                          "Producer milk remains unclassified for the month.", "7 CFR 1001.30")

        month_settlements = [s for s in self.config.settlements.values() if s.month == resolved]
        for settlement in sorted(month_settlements, key=lambda s: s.settlement_id):
            if producer_id is not None and settlement.producer_id != producer_id:
                continue
            if settlement.partial_payment.due_date is not None and settlement.partial_payment.paid_date is None:
                if today > settlement.partial_payment.due_date:
                    violation("PARTIAL_PAYMENT_MISSED_26TH", settlement.producer_id,
                              f"Partial payment for milk received the first 15 days of {resolved} was due "
                              f"{settlement.partial_payment.due_date}.", "7 CFR 1001.73(a)(1)")
                elif -_day_gap(today, settlement.partial_payment.due_date) <= 7:
                    warning("PARTIAL_PAYMENT_DUE_SOON", settlement.producer_id,
                            f"Partial payment for milk received the first 15 days of {resolved} is due by "
                            f"{settlement.partial_payment.due_date}.", "7 CFR 1001.73(a)(1)")
            if settlement.final_payment.due_date is not None and settlement.final_payment.paid_date is None:
                if today > settlement.final_payment.due_date:
                    violation("FINAL_PAYMENT_MISSED", settlement.producer_id,
                              f"The final settlement payment for {resolved} was due "
                              f"{settlement.final_payment.due_date}.", "7 CFR 1001.73(a)(2)")
            if settlement.status in ("computed", "partial_paid", "final_paid") and settlement.statement.issued_date is None:
                violation("PRODUCER_STATEMENT_NOT_ISSUED", settlement.statement.statement_id,
                          f"The supporting statement for {resolved} has not been issued.",
                          "7 CFR 1001.73(e)")
            for deduction in settlement.deductions:
                if deduction.code == "marketing_service_assessment" and deduction.rate > 0.0700001:
                    violation("MARKETING_SERVICE_DEDUCTION_OVER_CAP", settlement.producer_id,
                              f"The marketing-service assessment of {deduction.rate:.4f} per cwt exceeds the "
                              f"7 cent cap.", "7 CFR 1000.86(a)")
                if deduction.code == "qualified_program_credit" and abs(deduction.rate) > 0.1000001:
                    violation("MARKETING_SERVICE_DEDUCTION_OVER_CAP", settlement.producer_id,
                              "The qualified program credit exceeds the 10 cent cap.", "7 CFR 1150.152(c)")
            if any(d.code == "national_promotion" for d in settlement.deductions) and not any(
                    p.kind == "promotion_assessment_remittance" for p in self.config.payments.values()):
                violation("PROMOTION_ASSESSMENT_NOT_REMITTED", settlement.producer_id,
                          f"The dairy promotion assessment for {resolved} has not been remitted.",
                          "7 CFR 1150.152(a)(1)")

        ppd_ann = self._announcement(resolved, "producer_prices")
        if ppd_ann is not None and not self._announced(ppd_ann) and producer_id is None:
            warning("PPD_ANNOUNCEMENT_PENDING", ppd_ann.announcement_id,
                    f"The {resolved} producer price differential is still scheduled; settlements cannot be "
                    f"finalized before {ppd_ann.scheduled_date}.", "7 CFR 1001.62")
        for key, test in sorted(self.config.month_tests.items()):
            if test.test_status != "disputed" or test.month != resolved:
                continue
            due = _add_days(test.retest.requested_date or self._month_end(resolved), 14)
            if -_day_gap(today, due) <= 3:
                warning("RETEST_WINDOW_CLOSING", f"{test.producer_id}:{test.month}",
                        f"The component retest window closes {due}.", "7 CFR Part 1000")

        if ppd_ann is not None and ppd_ann.average_butterfat_pct is not None:
            for pid in producer_ids:
                if producer_id is not None and pid != producer_id:
                    continue
                test = self.config.month_tests.get(f"{pid}_{resolved}")
                if test is not None and 0 < test.weighted_butterfat_pct < float(ppd_ann.average_butterfat_pct):
                    warning("AVERAGE_TEST_BELOW_ORDER_AVERAGE", pid,
                            f"{pid} butterfat of {test.weighted_butterfat_pct:.2f}% is below the order "
                            f"average of {ppd_ann.average_butterfat_pct:.2f}%.", "7 CFR 1001.62")

        return {
            "as_of": today,
            "scope": {"month": resolved, "producer_id": producer_id},
            "violations": violations,
            "warnings": warnings,
        }


TOOL_CLASS = MilkPoolSettlementDesk
