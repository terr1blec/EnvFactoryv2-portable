"""Cold Brook Forestry sale-management console for the Cold Brook Tract 7 pay-as-cut harvest.

The forester owns the sale, tract and landowner records, drafts and exports the New Hampshire
intent to cut and the harvest work order, imports the town decision, and reconciles logger
production reports against mill settlement statements. It owns neither scale, custody nor
town permitting.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

TZ = ZoneInfo("America/New_York")

SpeciesCode = Literal["SPF", "HEM", "HWD", "WP"]
ProductCode = Literal["SAWLOG", "PULP", "VENEER"]
GradeCode = Literal["F1", "F2", "F3", "PULP"]
ApplicationStatus = Literal["SUBMITTED", "WITHDRAWN"]
DecisionCode = Literal["APPROVED", "CONDITIONAL", "DENIED", "WITHDRAWN"]
WorkOrderStatus = Literal["ACTIVE", "WITHDRAWN"]
ReportStatus = Literal["SUBMITTED", "VOID"]
SettlementStatus = Literal["ISSUED", "VOID"]

DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
TS_PATTERN = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$"

FLAG_ORDER = [
    "LOAD_VARIANCE",
    "VOLUME_VARIANCE",
    "WEIGHT_VARIANCE",
    "IMPLIED_RATE_OUT_OF_RANGE",
    "IMPLIED_RATE_UNAVAILABLE",
    "OVERLAPPING_PRODUCTION_REPORTS",
    "NET_AMOUNT_INCONSISTENT",
    "VOID_SETTLEMENT_OPEN",
    "INTENT_VOLUME_ESTIMATE_UNAVAILABLE",
    "INTENT_VOLUME_110_PERCENT",
    "INTENT_VOLUME_125_PERCENT",
    "NO_PRODUCTION_REPORTS",
]


# ---------------------------------------------------------------------------
# small deterministic helpers
# ---------------------------------------------------------------------------


def _idv(business_id: str, version: int) -> str:
    """Deterministic state key for a versioned business identity."""
    return f"{business_id}#v{version}"


def _parse_ts(value: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("timestamp must be a non-empty string")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("timestamp must carry a UTC offset")
    return parsed.astimezone(timezone.utc)


def _parse_date(value: str) -> date:
    if not isinstance(value, str) or len(value) != 10:
        raise ValueError("date must be YYYY-MM-DD")
    return date.fromisoformat(value)


def _local_date(moment: datetime) -> date:
    return moment.astimezone(TZ).date()


def _local_midnight_utc(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=TZ).astimezone(timezone.utc)


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _decimal(value) -> Decimal:
    return Decimal(str(value))


def _places(value) -> int:
    exponent = _decimal(value).as_tuple().exponent
    return -exponent if exponent < 0 else 0


def _round2(value: Decimal) -> float:
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _round1(value: Decimal) -> float:
    return float(value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------


class RateEntry(BaseModel):
    species_code: SpeciesCode = Field(description="Species code the rate applies to.")
    product_code: ProductCode = Field(description="Product code the rate applies to.")
    grade_code: GradeCode = Field(description="Grade code the rate applies to.")
    rate_usd_per_mbf: float = Field(
        ge=0, description="Illustrative pay-as-cut rate in USD per thousand board feet."
    )


def _default_rate_schedule() -> List[RateEntry]:
    return [
        RateEntry(species_code="SPF", product_code="SAWLOG", grade_code="F2", rate_usd_per_mbf=385.0),
        RateEntry(species_code="HEM", product_code="SAWLOG", grade_code="F2", rate_usd_per_mbf=305.0),
        RateEntry(species_code="HWD", product_code="SAWLOG", grade_code="F1", rate_usd_per_mbf=620.0),
        RateEntry(species_code="SPF", product_code="PULP", grade_code="PULP", rate_usd_per_mbf=95.0),
    ]


class Sale(BaseModel):
    sale_id: str = Field(default="TS-2026-014", description="Business sale ID.")
    sale_name: str = Field(default="Cold Brook Tract 7 Timber Sale", description="Sale display name.")
    tract_id: str = Field(default="MR-07", description="Tract identifier.")
    landowner_id: str = Field(default="OWN-0042", description="Landowner party ID.")
    landowner_name: str = Field(default="Maple Ridge Land Trust", description="Landowner display name.")
    logger_id: str = Field(default="LOG-0018", description="Logger party ID.")
    logger_name: str = Field(default="North Branch Logging LLC", description="Logger display name.")
    hauler_id: str = Field(default="HAUL-0009", description="Hauler party ID.")
    hauler_name: str = Field(default="Contoocook Log Transport", description="Hauler display name.")
    mill_id: str = Field(default="MILL-0003", description="Mill party ID.")
    mill_name: str = Field(default="Kearsarge Sawmill", description="Mill display name.")
    town_id: str = Field(default="TOWN-MAPLE-RIDGE", description="Town party ID.")
    town_name: str = Field(
        default="Town of Maple Ridge Assessing Office", description="Town display name."
    )
    acres: float = Field(default=42.5, gt=0, description="Sale acreage, decimal acres to one place.")
    harvest_start_date: str = Field(
        default="2026-06-15", pattern=DATE_PATTERN, description="First harvest-window date, America/New_York."
    )
    harvest_end_date: str = Field(
        default="2026-08-31", pattern=DATE_PATTERN, description="Last harvest-window date, America/New_York."
    )
    waterbody_buffer_ft: int = Field(default=50, ge=0, description="Sale waterbody buffer width in feet.")
    authorized_species_codes: List[SpeciesCode] = Field(
        default_factory=lambda: ["SPF", "HEM", "HWD"],
        description="Species codes authorized on this sale.",
    )
    authorized_product_codes: List[ProductCode] = Field(
        default_factory=lambda: ["SAWLOG", "PULP"],
        description="Product codes authorized on this sale.",
    )
    rate_schedule: List[RateEntry] = Field(
        default_factory=_default_rate_schedule,
        description="Illustrative pay-as-cut rate schedule used only for the advisory implied-rate range.",
    )
    currency: Literal["USD"] = Field(default="USD", description="Currency of settlement obligations.")
    intent_id: str = Field(default="ITC-2026-0031", description="Intent business ID for this sale.")
    work_order_id: str = Field(default="WO-2026-014", description="Work-order business ID for this sale.")


def _default_sales() -> Dict[str, Sale]:
    sale = Sale()
    return {sale.sale_id: sale}


class IntentDraft(BaseModel):
    draft_id: str = Field(description="Local unsent draft identifier.")
    draft_status: Literal["DRAFT"] = Field(default="DRAFT", description="Always DRAFT while unsent.")
    intent_id: str = Field(description="Intent business ID the draft would be exported under.")
    sale_id: str = Field(description="Sale ID.")
    tract_id: str = Field(description="Tract ID.")
    landowner_id: str = Field(description="Landowner ID.")
    logger_id: str = Field(description="Logger ID.")
    town_id: str = Field(description="Town ID.")
    acres: float = Field(gt=0, description="Planned acreage, decimal acres to one place.")
    planned_start_date: str = Field(pattern=DATE_PATTERN, description="Planned first cutting date.")
    planned_end_date: str = Field(pattern=DATE_PATTERN, description="Planned last cutting date.")
    waterbody_buffer_ft: int = Field(ge=0, description="Planned waterbody buffer width in feet.")
    estimated_volume_by_species: Optional[Dict[str, int]] = Field(
        default=None, description="Local non-wire estimate of board feet by species code."
    )
    created_at: str = Field(pattern=TS_PATTERN, description="UTC timestamp the draft was created.")
    updated_at: str = Field(pattern=TS_PATTERN, description="UTC timestamp of the last draft edit.")


class IntentApplication(BaseModel):
    intent_id: str = Field(description="Intent business ID.")
    version: int = Field(ge=1, description="Exported wire version; highest is current.")
    sale_id: str = Field(description="Sale ID.")
    tract_id: str = Field(description="Tract ID.")
    landowner_id: str = Field(description="Landowner ID.")
    logger_id: str = Field(description="Logger ID.")
    town_id: str = Field(description="Town ID.")
    application_status: ApplicationStatus = Field(description="SUBMITTED or WITHDRAWN.")
    acres: float = Field(gt=0, description="Planned acreage, decimal acres to one place.")
    planned_start_date: str = Field(pattern=DATE_PATTERN, description="Planned first cutting date.")
    planned_end_date: str = Field(pattern=DATE_PATTERN, description="Planned last cutting date.")
    waterbody_buffer_ft: int = Field(ge=0, description="Planned waterbody buffer width in feet.")
    submitted_at: str = Field(pattern=TS_PATTERN, description="UTC timestamp the version was exported.")
    estimated_volume_by_species: Optional[Dict[str, int]] = Field(
        default=None, description="Local non-wire estimate of board feet by species code."
    )
    created_at: str = Field(pattern=TS_PATTERN, description="UTC timestamp the version was exported.")
    updated_at: str = Field(pattern=TS_PATTERN, description="UTC timestamp the version was exported.")


def _default_intent_applications() -> Dict[str, IntentApplication]:
    record = IntentApplication(
        intent_id="ITC-2026-0031",
        version=1,
        sale_id="TS-2026-014",
        tract_id="MR-07",
        landowner_id="OWN-0042",
        logger_id="LOG-0018",
        town_id="TOWN-MAPLE-RIDGE",
        application_status="SUBMITTED",
        acres=42.5,
        planned_start_date="2026-06-15",
        planned_end_date="2026-08-31",
        waterbody_buffer_ft=50,
        submitted_at="2026-06-11T14:00:00Z",
        estimated_volume_by_species=None,
        created_at="2026-06-11T14:00:00Z",
        updated_at="2026-06-11T14:00:00Z",
    )
    return {_idv(record.intent_id, record.version): record}


class IntentDecision(BaseModel):
    decision_id: str = Field(description="Town decision business ID.")
    decision_version: int = Field(ge=1, description="Decision version; highest is current.")
    intent_id: str = Field(description="Intent ID the decision cites.")
    intent_version: int = Field(ge=1, description="Exact intent version the decision authorizes.")
    sale_id: str = Field(description="Sale ID.")
    tract_id: str = Field(description="Tract ID.")
    landowner_id: str = Field(description="Landowner ID.")
    logger_id: str = Field(description="Logger ID.")
    town_id: str = Field(description="Town ID.")
    decision: DecisionCode = Field(description="APPROVED, CONDITIONAL, DENIED or WITHDRAWN.")
    conditions: List[str] = Field(description="Condition strings; may be empty.")
    valid_from: str = Field(pattern=DATE_PATTERN, description="First effective date, inclusive.")
    valid_through: str = Field(pattern=DATE_PATTERN, description="Last effective date, inclusive.")
    issued_at: str = Field(pattern=TS_PATTERN, description="UTC timestamp the town issued the decision.")


def _default_intent_decisions() -> Dict[str, IntentDecision]:
    record = IntentDecision(
        decision_id="ITC-2026-0031-D1",
        decision_version=1,
        intent_id="ITC-2026-0031",
        intent_version=1,
        sale_id="TS-2026-014",
        tract_id="MR-07",
        landowner_id="OWN-0042",
        logger_id="LOG-0018",
        town_id="TOWN-MAPLE-RIDGE",
        decision="APPROVED",
        conditions=[
            "Maintain a 50-foot uncut buffer along Cold Brook.",
            "Suspend operations when soils are saturated.",
        ],
        valid_from="2026-06-15",
        valid_through="2026-08-31",
        issued_at="2026-06-12T15:00:00Z",
    )
    return {_idv(record.decision_id, record.decision_version): record}


class HarvestWorkOrder(BaseModel):
    work_order_id: str = Field(description="Work-order business ID.")
    version: int = Field(ge=1, description="Work-order version; highest is current.")
    sale_id: str = Field(description="Sale ID.")
    tract_id: str = Field(description="Tract ID.")
    landowner_id: str = Field(description="Landowner ID.")
    logger_id: str = Field(description="Logger ID.")
    intent_id: str = Field(description="Cited intent ID.")
    intent_version: int = Field(ge=1, description="Cited intent version.")
    intent_decision_id: str = Field(description="Cited town decision ID.")
    intent_decision_version: int = Field(ge=1, description="Cited town decision version.")
    work_order_status: WorkOrderStatus = Field(description="ACTIVE or WITHDRAWN.")
    start_date: str = Field(pattern=DATE_PATTERN, description="First authorized work date, inclusive.")
    end_date: str = Field(pattern=DATE_PATTERN, description="Last authorized work date, inclusive.")
    acres: float = Field(gt=0, description="Authorized acreage, decimal acres to one place.")
    species_codes: List[SpeciesCode] = Field(description="Authorized species codes.")
    product_codes: List[ProductCode] = Field(description="Authorized product codes.")
    issued_at: str = Field(pattern=TS_PATTERN, description="UTC timestamp the version was issued or withdrawn.")


def _default_work_orders() -> Dict[str, HarvestWorkOrder]:
    record = HarvestWorkOrder(
        work_order_id="WO-2026-014",
        version=1,
        sale_id="TS-2026-014",
        tract_id="MR-07",
        landowner_id="OWN-0042",
        logger_id="LOG-0018",
        intent_id="ITC-2026-0031",
        intent_version=1,
        intent_decision_id="ITC-2026-0031-D1",
        intent_decision_version=1,
        work_order_status="ACTIVE",
        start_date="2026-06-15",
        end_date="2026-08-31",
        acres=42.5,
        species_codes=["SPF", "HEM", "HWD"],
        product_codes=["SAWLOG", "PULP"],
        issued_at="2026-06-15T11:00:00Z",
    )
    return {_idv(record.work_order_id, record.version): record}


class ProductionReport(BaseModel):
    production_report_id: str = Field(description="Logger production-report business ID.")
    report_version: int = Field(ge=1, description="Report version; highest is current.")
    sale_id: str = Field(description="Sale ID.")
    tract_id: str = Field(description="Tract ID.")
    logger_id: str = Field(description="Logger ID.")
    report_period_start: str = Field(pattern=DATE_PATTERN, description="First date of the reporting period.")
    report_period_end: str = Field(pattern=DATE_PATTERN, description="Last date of the reporting period.")
    loads_dispatched: int = Field(ge=0, description="Number of loads dispatched.")
    volume_bf: int = Field(ge=0, description="Reported board feet under the International 1/4-inch rule.")
    weight_tons: float = Field(ge=0, description="Reported US short tons, one decimal place.")
    report_status: ReportStatus = Field(description="SUBMITTED or VOID.")
    submitted_at: str = Field(pattern=TS_PATTERN, description="UTC timestamp the logger submitted the report.")


class SettlementStatement(BaseModel):
    settlement_id: str = Field(description="Mill settlement business ID.")
    settlement_version: int = Field(ge=1, description="Settlement version; highest is current.")
    sale_id: str = Field(description="Sale ID.")
    tract_id: str = Field(description="Tract ID.")
    landowner_id: str = Field(description="Landowner ID.")
    mill_id: str = Field(description="Mill ID.")
    period_start: str = Field(pattern=DATE_PATTERN, description="First date of the settled period.")
    period_end: str = Field(pattern=DATE_PATTERN, description="Last date of the settled period.")
    load_count: int = Field(ge=0, description="Settled load count.")
    total_volume_bf: int = Field(ge=0, description="Settled board feet under the International 1/4-inch rule.")
    total_weight_tons: float = Field(ge=0, description="Settled US short tons, one decimal place.")
    gross_amount_usd: float = Field(ge=0, description="Gross obligation in USD, two decimal places.")
    deductions_usd: float = Field(ge=0, description="Deductions in USD, two decimal places.")
    net_amount_usd: float = Field(ge=0, description="Net obligation in USD, two decimal places.")
    currency: Literal["USD"] = Field(default="USD", description="Currency of the obligation.")
    settlement_status: SettlementStatus = Field(description="ISSUED or VOID.")
    issued_at: str = Field(pattern=TS_PATTERN, description="UTC timestamp the mill issued the statement.")


class ComparedReport(BaseModel):
    production_report_id: str = Field(description="Compared production-report ID.")
    report_version: int = Field(ge=1, description="Compared report version.")
    report_period_start: str = Field(pattern=DATE_PATTERN, description="First date of the compared period.")
    report_period_end: str = Field(pattern=DATE_PATTERN, description="Last date of the compared period.")
    loads_dispatched: int = Field(ge=0, description="Loads reported for the compared period.")
    volume_bf: int = Field(ge=0, description="Board feet reported for the compared period.")
    weight_tons: float = Field(ge=0, description="Short tons reported for the compared period.")
    report_status: ReportStatus = Field(description="SUBMITTED or VOID.")


class ReconciliationFinding(BaseModel):
    finding_id: str = Field(description="Local reconciliation finding identifier.")
    settlement_id: str = Field(description="Compared settlement business ID.")
    settlement_version: int = Field(ge=1, description="Compared settlement version.")
    period_start: str = Field(pattern=DATE_PATTERN, description="Settled period first date.")
    period_end: str = Field(pattern=DATE_PATTERN, description="Settled period last date.")
    settlement_status: SettlementStatus = Field(description="Status of the compared settlement version.")
    settled_load_count: int = Field(ge=0, description="Load count from the settlement wire.")
    settled_volume_bf: int = Field(ge=0, description="Settled board feet from the settlement wire.")
    settled_weight_tons: float = Field(ge=0, description="Settled short tons from the settlement wire.")
    gross_amount_usd: float = Field(ge=0, description="Gross USD from the settlement wire.")
    deductions_usd: float = Field(ge=0, description="Deductions USD from the settlement wire.")
    net_amount_usd: float = Field(ge=0, description="Net USD from the settlement wire.")
    implied_rate_usd_per_mbf: Optional[float] = Field(
        default=None, description="Gross USD per thousand board feet, rounded to two decimals."
    )
    rate_range_min_usd_per_mbf: float = Field(ge=0, description="Minimum applicable sale rate.")
    rate_range_max_usd_per_mbf: float = Field(ge=0, description="Maximum applicable sale rate.")
    compared_reports: List[ComparedReport] = Field(
        default_factory=list, description="Current SUBMITTED reports fully inside the settlement period."
    )
    reported_loads: int = Field(ge=0, description="Sum of loads across compared reports.")
    reported_volume_bf: int = Field(ge=0, description="Sum of board feet across compared reports.")
    reported_weight_tons: float = Field(ge=0, description="Sum of short tons across compared reports.")
    load_variance: int = Field(description="Settled load count minus reported loads.")
    volume_variance_bf: int = Field(description="Settled board feet minus reported board feet.")
    weight_variance_tons: float = Field(description="Settled tons minus reported tons.")
    flags: List[str] = Field(default_factory=list, description="Advisory flags from the closed set.")
    cumulative_settled_volume_bf: int = Field(ge=0, description="Cumulative current ISSUED volume through this period end.")
    intent_id: Optional[str] = Field(default=None, description="Intent ID cited by the covering decision.")
    intent_version: Optional[int] = Field(default=None, description="Intent version cited by the covering decision.")
    intent_volume_estimate_bf: Optional[int] = Field(default=None, description="Local species-volume estimate total.")
    intent_volume_percent: Optional[float] = Field(default=None, description="Cumulative volume as a percent of the estimate.")
    authorizing_decision_id: str = Field(description="Decision ID chosen to cover the settlement period.")
    authorizing_decision_version: int = Field(ge=1, description="Decision version chosen to cover the period.")
    decision_valid_from: str = Field(pattern=DATE_PATTERN, description="Covering decision valid_from.")
    decision_valid_through: str = Field(pattern=DATE_PATTERN, description="Covering decision valid_through.")
    created_at: str = Field(pattern=TS_PATTERN, description="UTC timestamp the finding was created.")
    is_stale: bool = Field(default=False, description="Stored as false; recomputed on every read.")
    stale_reasons: List[str] = Field(default_factory=list, description="Stored empty; recomputed on every read.")


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-06-15T11:00:00+00:00",
        pattern=TS_PATTERN,
        description="Current instant as an ISO-8601 UTC timestamp; the only clock in this state.",
    )
    sales: Dict[str, Sale] = Field(default_factory=_default_sales, description="Forester-owned sale records by sale_id.")
    intent_drafts: Dict[str, IntentDraft] = Field(
        default_factory=dict, description="Unsent intent drafts by draft_id."
    )
    intent_applications: Dict[str, IntentApplication] = Field(
        default_factory=_default_intent_applications, description="Exported intent versions by intent_id and version."
    )
    intent_decisions: Dict[str, IntentDecision] = Field(
        default_factory=_default_intent_decisions, description="Imported town decision versions by decision_id and version."
    )
    work_orders: Dict[str, HarvestWorkOrder] = Field(
        default_factory=_default_work_orders, description="Harvest work-order versions by work_order_id and version."
    )
    production_reports: Dict[str, ProductionReport] = Field(
        default_factory=dict, description="Imported logger production-report versions."
    )
    settlements: Dict[str, SettlementStatement] = Field(
        default_factory=dict, description="Imported mill settlement-statement versions."
    )
    reconciliation_findings: Dict[str, ReconciliationFinding] = Field(
        default_factory=dict, description="Local reconciliation findings by finding_id."
    )
    draft_seq: int = Field(default=0, ge=0, description="Last issued local intent-draft number.")
    finding_seq: int = Field(default=0, ge=0, description="Last issued local reconciliation-finding number.")


DATABASE_SCHEMA = [
    RateEntry,
    Sale,
    IntentDraft,
    IntentApplication,
    IntentDecision,
    HarvestWorkOrder,
    ProductionReport,
    SettlementStatement,
    ComparedReport,
    ReconciliationFinding,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/sales",
        "/intent_applications",
        "/intent_decisions",
        "/work_orders",
        "/production_reports",
        "/settlements",
    ],
    "advance": [
        "/intent_decisions",
        "/production_reports",
        "/settlements",
    ],
    "protected": [
        "/sales/*/sale_id",
        "/sales/*/tract_id",
        "/sales/*/landowner_id",
        "/sales/*/logger_id",
        "/sales/*/hauler_id",
        "/sales/*/mill_id",
        "/sales/*/town_id",
        "/sales/*/intent_id",
        "/sales/*/work_order_id",
        "/sales/*/acres",
        "/sales/*/harvest_start_date",
        "/sales/*/harvest_end_date",
        "/intent_applications/*/intent_id",
        "/intent_applications/*/version",
        "/intent_applications/*/submitted_at",
        "/intent_decisions/*/decision_id",
        "/intent_decisions/*/decision_version",
        "/intent_decisions/*/intent_id",
        "/intent_decisions/*/intent_version",
        "/intent_decisions/*/issued_at",
        "/work_orders/*/work_order_id",
        "/work_orders/*/version",
        "/work_orders/*/issued_at",
        "/production_reports/*/production_report_id",
        "/production_reports/*/report_version",
        "/production_reports/*/submitted_at",
        "/settlements/*/settlement_id",
        "/settlements/*/settlement_version",
        "/settlements/*/issued_at",
    ],
    "collections": {
        "/sales": {"key": "sale_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring; never mutates its inputs."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"Unknown authoring mode {mode!r}; expected 'seed' or 'advance'.")

    sales = after.get("sales") or {}
    drafts = after.get("intent_drafts") or {}
    intents = after.get("intent_applications") or {}
    decisions = after.get("intent_decisions") or {}
    work_orders = after.get("work_orders") or {}
    reports = after.get("production_reports") or {}
    settlements = after.get("settlements") or {}
    findings = after.get("reconciliation_findings") or {}

    def sale_for(sale_id, where):
        sale = sales.get(sale_id)
        if sale is None:
            raise ValueError(
                f"{where} references sale_id {sale_id!r} which is not in /sales; "
                f"accepted sale_ids are {sorted(sales.keys())}."
            )
        return sale

    def check_subject(record, sale, where):
        for field_name in ("tract_id", "landowner_id", "logger_id"):
            if field_name in record and record.get(field_name) != sale.get(field_name):
                raise ValueError(
                    f"{where} field {field_name} is {record.get(field_name)!r} but sale "
                    f"{sale.get('sale_id')!r} carries {sale.get(field_name)!r}."
                )

    for key, draft in drafts.items():
        where = f"intent draft {draft.get('draft_id', key)!r}"
        sale = sale_for(draft.get("sale_id"), where)
        check_subject(draft, sale, where)
        if draft.get("town_id") != sale.get("town_id"):
            raise ValueError(
                f"{where} field town_id is {draft.get('town_id')!r} but sale "
                f"{sale.get('sale_id')!r} carries {sale.get('town_id')!r}."
            )

    for key, app in intents.items():
        where = f"intent application {key!r}"
        sale = sale_for(app.get("sale_id"), where)
        check_subject(app, sale, where)
        if app.get("town_id") != sale.get("town_id"):
            raise ValueError(
                f"{where} field town_id is {app.get('town_id')!r} but sale "
                f"{sale.get('sale_id')!r} carries {sale.get('town_id')!r}."
            )

    for key, decision in decisions.items():
        where = f"decision {key!r}"
        cited_key = _idv(decision.get("intent_id"), decision.get("intent_version"))
        cited = intents.get(cited_key)
        if cited is None:
            raise ValueError(
                f"{where} cites intent {decision.get('intent_id')!r} version "
                f"{decision.get('intent_version')!r} which is not an exported intent version; "
                f"accepted citations are {sorted(intents.keys())}."
            )
        for field_name in ("sale_id", "tract_id", "landowner_id", "logger_id", "town_id"):
            if decision.get(field_name) != cited.get(field_name):
                raise ValueError(
                    f"{where} field {field_name} is {decision.get(field_name)!r} but cited intent "
                    f"{cited_key!r} carries {cited.get(field_name)!r}."
                )

    for key, order in work_orders.items():
        where = f"work order {key!r}"
        sale = sale_for(order.get("sale_id"), where)
        check_subject(order, sale, where)
        cited_intent = intents.get(_idv(order.get("intent_id"), order.get("intent_version")))
        if cited_intent is None:
            raise ValueError(
                f"{where} cites intent {order.get('intent_id')!r} version "
                f"{order.get('intent_version')!r} which is not an exported intent version."
            )
        cited_decision = decisions.get(
            _idv(order.get("intent_decision_id"), order.get("intent_decision_version"))
        )
        if cited_decision is None:
            raise ValueError(
                f"{where} cites decision {order.get('intent_decision_id')!r} version "
                f"{order.get('intent_decision_version')!r} which is not an imported decision version."
            )

    for key, report in reports.items():
        where = f"production report {key!r}"
        sale = sale_for(report.get("sale_id"), where)
        check_subject(report, sale, where)

    for key, statement in settlements.items():
        where = f"settlement statement {key!r}"
        sale = sale_for(statement.get("sale_id"), where)
        check_subject(statement, sale, where)
        if statement.get("mill_id") != sale.get("mill_id"):
            raise ValueError(
                f"{where} field mill_id is {statement.get('mill_id')!r} but sale "
                f"{sale.get('sale_id')!r} carries {sale.get('mill_id')!r}."
            )

    for key, finding in findings.items():
        where = f"reconciliation finding {key!r}"
        settlement_key = _idv(finding.get("settlement_id"), finding.get("settlement_version"))
        if settlement_key not in settlements:
            raise ValueError(
                f"{where} compares settlement {settlement_key!r} which is not on file; "
                f"accepted settlements are {sorted(settlements.keys())}."
            )
        for compared in finding.get("compared_reports") or []:
            compared_key = _idv(compared.get("production_report_id"), compared.get("report_version"))
            if compared_key not in reports:
                raise ValueError(
                    f"{where} compares production report {compared_key!r} which is not on file."
                )

    for bucket_name, label in (
        ("intent_applications", "intent application"),
        ("intent_decisions", "decision"),
        ("work_orders", "work order"),
        ("production_reports", "production report"),
        ("settlements", "settlement statement"),
    ):
        previous = before.get(bucket_name) or {}
        current = after.get(bucket_name) or {}
        for key, record in previous.items():
            if key in current and current[key] != record:
                raise ValueError(
                    f"{label} {key!r} is already committed and may not be edited; "
                    f"issue a new version of the same business ID instead of changing existing fields."
                )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class ColdBrookForestry:
    """Cold Brook Forestry's sale-management console for sale TS-2026-014 on tract MR-07."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- helpers ----------------------------------------------------------

    @staticmethod
    def _error(code: str, message: str, field: Optional[str] = None, **extra) -> dict:
        body: dict = {"code": code, "message": message}
        if field:
            body["field"] = field
        body.update(extra)
        return {"error": body}

    def _now(self) -> datetime:
        return _parse_ts(self.config.current_time)

    def _sale(self) -> Sale:
        return self.config.sales[sorted(self.config.sales.keys())[0]]

    def _current_intent(self, sale: Sale) -> Optional[IntentApplication]:
        versions = [a for a in self.config.intent_applications.values() if a.intent_id == sale.intent_id]
        if not versions:
            return None
        return max(versions, key=lambda a: a.version)

    def _current_decisions(self) -> List[IntentDecision]:
        latest: Dict[str, IntentDecision] = {}
        for decision in self.config.intent_decisions.values():
            held = latest.get(decision.decision_id)
            if held is None or decision.decision_version > held.decision_version:
                latest[decision.decision_id] = decision
        return [latest[key] for key in sorted(latest.keys())]

    def _current_reports(self) -> List[ProductionReport]:
        latest: Dict[str, ProductionReport] = {}
        for report in self.config.production_reports.values():
            held = latest.get(report.production_report_id)
            if held is None or report.report_version > held.report_version:
                latest[report.production_report_id] = report
        return [latest[key] for key in sorted(latest.keys())]

    def _current_settlements(self) -> List[SettlementStatement]:
        latest: Dict[str, SettlementStatement] = {}
        for statement in self.config.settlements.values():
            held = latest.get(statement.settlement_id)
            if held is None or statement.settlement_version > held.settlement_version:
                latest[statement.settlement_id] = statement
        return [latest[key] for key in sorted(latest.keys())]

    def _effective_decision(self, intent: IntentApplication):
        citing = [
            d
            for d in self.config.intent_decisions.values()
            if d.intent_id == intent.intent_id and d.intent_version == intent.version
        ]
        latest: Dict[str, IntentDecision] = {}
        for decision in citing:
            held = latest.get(decision.decision_id)
            if held is None or decision.decision_version > held.decision_version:
                latest[decision.decision_id] = decision
        if not latest:
            return None, False
        ordered = sorted(latest.values(), key=lambda d: (_parse_ts(d.issued_at), d.decision_id))
        top = _parse_ts(ordered[-1].issued_at)
        tied = [d for d in ordered if _parse_ts(d.issued_at) == top]
        distinct: List[str] = []
        for decision in tied:
            if decision.decision_id not in distinct:
                distinct.append(decision.decision_id)
        if len(distinct) > 1:
            return None, True
        return tied[-1], False

    def _clean_estimate(self, estimate, sale: Sale):
        if estimate is None:
            return None, None
        if not isinstance(estimate, dict):
            return None, self._error(
                "INVALID_DRAFT",
                "estimated_volume_by_species must be an object mapping an authorized species_code to integer board feet.",
                "estimated_volume_by_species",
            )
        if not estimate:
            return None, None
        cleaned: Dict[str, int] = {}
        for code, board_feet in estimate.items():
            if code not in sale.authorized_species_codes:
                return None, self._error(
                    "INVALID_DRAFT",
                    f"estimated_volume_by_species key {code!r} is not an authorized species code for sale "
                    f"{sale.sale_id}; accepted codes are {', '.join(sale.authorized_species_codes)}.",
                    "estimated_volume_by_species",
                )
            if not _is_int(board_feet):
                return None, self._error(
                    "INVALID_DRAFT",
                    f"estimated_volume_by_species value for {code} must be a nonnegative integer number of board feet.",
                    "estimated_volume_by_species",
                )
            if board_feet < 0:
                return None, self._error(
                    "INVALID_DRAFT",
                    f"estimated_volume_by_species value for {code} must be nonnegative.",
                    "estimated_volume_by_species",
                )
            cleaned[code] = int(board_feet)
        return cleaned, None

    def _validate_intent_fields(self, sale, acres, planned_start_date, planned_end_date, waterbody_buffer_ft, estimate):
        if not _is_number(acres):
            return None, self._error(
                "INVALID_DRAFT", "acres must be a number of decimal acres to one place.", "acres"
            )
        if not math.isfinite(float(acres)):
            return None, self._error("INVALID_DRAFT", "acres must be a finite number.", "acres")
        if _places(acres) > 1:
            return None, self._error(
                "INVALID_DRAFT", "acres must carry at most one decimal place.", "acres"
            )
        acres_value = float(_decimal(acres))
        if acres_value <= 0:
            return None, self._error("INVALID_DRAFT", "acres must be greater than zero.", "acres")
        if acres_value > sale.acres:
            return None, self._error(
                "INVALID_DRAFT",
                f"acres {acres_value} exceeds the sale acreage {sale.acres} on sale {sale.sale_id}.",
                "acres",
            )
        try:
            window_start = _parse_date(sale.harvest_start_date)
            window_end = _parse_date(sale.harvest_end_date)
            start = _parse_date(planned_start_date)
            end = _parse_date(planned_end_date)
        except ValueError:
            return None, self._error(
                "INVALID_DRAFT",
                "planned_start_date and planned_end_date must be calendar dates in YYYY-MM-DD form.",
                "planned_start_date",
            )
        if start > end:
            return None, self._error(
                "INVALID_DRAFT",
                f"planned_start_date {planned_start_date} is after planned_end_date {planned_end_date}.",
                "planned_start_date",
            )
        if start < window_start or start > window_end:
            return None, self._error(
                "INVALID_DRAFT",
                f"planned_start_date {planned_start_date} falls outside the sale harvest window "
                f"{sale.harvest_start_date} to {sale.harvest_end_date}.",
                "planned_start_date",
            )
        if end < window_start or end > window_end:
            return None, self._error(
                "INVALID_DRAFT",
                f"planned_end_date {planned_end_date} falls outside the sale harvest window "
                f"{sale.harvest_start_date} to {sale.harvest_end_date}.",
                "planned_end_date",
            )
        if not _is_int(waterbody_buffer_ft) or waterbody_buffer_ft < 0:
            return None, self._error(
                "INVALID_DRAFT",
                "waterbody_buffer_ft must be a nonnegative integer number of feet.",
                "waterbody_buffer_ft",
            )
        cleaned, err = self._clean_estimate(estimate, sale)
        if err is not None:
            return None, err
        return {
            "acres": acres_value,
            "planned_start_date": planned_start_date,
            "planned_end_date": planned_end_date,
            "waterbody_buffer_ft": int(waterbody_buffer_ft),
            "estimated_volume_by_species": cleaned,
        }, None

    @staticmethod
    def _draft_view(draft: IntentDraft) -> dict:
        return {
            "draft_id": draft.draft_id,
            "draft_status": draft.draft_status,
            "intent_id": draft.intent_id,
            "version": None,
            "sale_id": draft.sale_id,
            "tract_id": draft.tract_id,
            "landowner_id": draft.landowner_id,
            "logger_id": draft.logger_id,
            "town_id": draft.town_id,
            "application_status": None,
            "acres": draft.acres,
            "planned_start_date": draft.planned_start_date,
            "planned_end_date": draft.planned_end_date,
            "waterbody_buffer_ft": draft.waterbody_buffer_ft,
            "submitted_at": None,
            "estimated_volume_by_species": dict(draft.estimated_volume_by_species)
            if draft.estimated_volume_by_species
            else None,
            "created_at": draft.created_at,
            "updated_at": draft.updated_at,
            "is_current": False,
        }

    @staticmethod
    def _wire_intent(app: IntentApplication) -> dict:
        return {
            "intent_id": app.intent_id,
            "version": app.version,
            "sale_id": app.sale_id,
            "tract_id": app.tract_id,
            "landowner_id": app.landowner_id,
            "logger_id": app.logger_id,
            "town_id": app.town_id,
            "application_status": app.application_status,
            "acres": app.acres,
            "planned_start_date": app.planned_start_date,
            "planned_end_date": app.planned_end_date,
            "waterbody_buffer_ft": app.waterbody_buffer_ft,
            "submitted_at": app.submitted_at,
        }

    @staticmethod
    def _wire_decision(decision: IntentDecision) -> dict:
        return {
            "decision_id": decision.decision_id,
            "decision_version": decision.decision_version,
            "intent_id": decision.intent_id,
            "intent_version": decision.intent_version,
            "sale_id": decision.sale_id,
            "tract_id": decision.tract_id,
            "landowner_id": decision.landowner_id,
            "logger_id": decision.logger_id,
            "town_id": decision.town_id,
            "decision": decision.decision,
            "conditions": list(decision.conditions),
            "valid_from": decision.valid_from,
            "valid_through": decision.valid_through,
            "issued_at": decision.issued_at,
        }

    @staticmethod
    def _wire_work_order(order: HarvestWorkOrder) -> dict:
        return {
            "work_order_id": order.work_order_id,
            "version": order.version,
            "sale_id": order.sale_id,
            "tract_id": order.tract_id,
            "landowner_id": order.landowner_id,
            "logger_id": order.logger_id,
            "intent_id": order.intent_id,
            "intent_version": order.intent_version,
            "intent_decision_id": order.intent_decision_id,
            "intent_decision_version": order.intent_decision_version,
            "work_order_status": order.work_order_status,
            "start_date": order.start_date,
            "end_date": order.end_date,
            "acres": order.acres,
            "species_codes": list(order.species_codes),
            "product_codes": list(order.product_codes),
            "issued_at": order.issued_at,
        }

    @staticmethod
    def _wire_report(report: ProductionReport) -> dict:
        return {
            "production_report_id": report.production_report_id,
            "report_version": report.report_version,
            "sale_id": report.sale_id,
            "tract_id": report.tract_id,
            "logger_id": report.logger_id,
            "report_period_start": report.report_period_start,
            "report_period_end": report.report_period_end,
            "loads_dispatched": report.loads_dispatched,
            "volume_bf": report.volume_bf,
            "weight_tons": report.weight_tons,
            "report_status": report.report_status,
            "submitted_at": report.submitted_at,
        }

    @staticmethod
    def _wire_settlement(statement: SettlementStatement) -> dict:
        return {
            "settlement_id": statement.settlement_id,
            "settlement_version": statement.settlement_version,
            "sale_id": statement.sale_id,
            "tract_id": statement.tract_id,
            "landowner_id": statement.landowner_id,
            "mill_id": statement.mill_id,
            "period_start": statement.period_start,
            "period_end": statement.period_end,
            "load_count": statement.load_count,
            "total_volume_bf": statement.total_volume_bf,
            "total_weight_tons": statement.total_weight_tons,
            "gross_amount_usd": statement.gross_amount_usd,
            "deductions_usd": statement.deductions_usd,
            "net_amount_usd": statement.net_amount_usd,
            "currency": statement.currency,
            "settlement_status": statement.settlement_status,
            "issued_at": statement.issued_at,
        }

    @staticmethod
    def _finding_view(finding: ReconciliationFinding, is_stale: bool, stale_reasons: List[str]) -> dict:
        return {
            "finding_id": finding.finding_id,
            "settlement_id": finding.settlement_id,
            "settlement_version": finding.settlement_version,
            "period_start": finding.period_start,
            "period_end": finding.period_end,
            "settlement_status": finding.settlement_status,
            "settled_load_count": finding.settled_load_count,
            "settled_volume_bf": finding.settled_volume_bf,
            "settled_weight_tons": finding.settled_weight_tons,
            "gross_amount_usd": finding.gross_amount_usd,
            "deductions_usd": finding.deductions_usd,
            "net_amount_usd": finding.net_amount_usd,
            "implied_rate_usd_per_mbf": finding.implied_rate_usd_per_mbf,
            "rate_range_min_usd_per_mbf": finding.rate_range_min_usd_per_mbf,
            "rate_range_max_usd_per_mbf": finding.rate_range_max_usd_per_mbf,
            "compared_reports": [row.model_dump() for row in finding.compared_reports],
            "reported_loads": finding.reported_loads,
            "reported_volume_bf": finding.reported_volume_bf,
            "reported_weight_tons": finding.reported_weight_tons,
            "load_variance": finding.load_variance,
            "volume_variance_bf": finding.volume_variance_bf,
            "weight_variance_tons": finding.weight_variance_tons,
            "flags": list(finding.flags),
            "cumulative_settled_volume_bf": finding.cumulative_settled_volume_bf,
            "intent_id": finding.intent_id,
            "intent_version": finding.intent_version,
            "intent_volume_estimate_bf": finding.intent_volume_estimate_bf,
            "intent_volume_percent": finding.intent_volume_percent,
            "authorizing_decision_id": finding.authorizing_decision_id,
            "authorizing_decision_version": finding.authorizing_decision_version,
            "decision_valid_from": finding.decision_valid_from,
            "decision_valid_through": finding.decision_valid_through,
            "created_at": finding.created_at,
            "is_stale": is_stale,
            "stale_reasons": stale_reasons,
        }

    # -- intent drafting --------------------------------------------------

    @tool
    def create_intent_draft(
        self,
        sale_id: str,
        acres: float,
        planned_start_date: str,
        planned_end_date: str,
        waterbody_buffer_ft: int,
        estimated_volume_by_species: Optional[Dict[str, int]] = None,
    ) -> dict:
        """Create an unsent draft for the next ITC-2026-0031 version; no peer sees it.

        Args:
            sale_id: Sale ID from list_sales; TS-2026-014 is the only sale and supplies the tract, landowner, logger and town.
            acres: Planned acreage, decimal acres to one place, greater than zero and not more than the sale acreage.
            planned_start_date: Planned first cutting date, YYYY-MM-DD in America/New_York, inside the sale harvest window.
            planned_end_date: Planned last cutting date, YYYY-MM-DD, inside the sale harvest window and not before planned_start_date.
            waterbody_buffer_ft: Planned waterbody buffer width in feet, a nonnegative integer.
            estimated_volume_by_species: Optional local non-wire estimate mapping an authorized species_code (SPF, HEM, HWD) to integer board feet; omit for no estimate.

        Returns:
            The full draft object: draft_id, draft_status DRAFT, null version, application_status and submitted_at, the derived sale subject IDs, the estimate and is_current false.
        """
        if not isinstance(sale_id, str):
            return self._error("UNKNOWN_SALE", "sale_id must be a sale identifier string from list_sales.", "sale_id")
        sale = self.config.sales.get(sale_id)
        if sale is None:
            return self._error(
                "UNKNOWN_SALE",
                f"Sale {sale_id!r} is not on file; use a sale_id from list_sales.",
                "sale_id",
            )
        fields, err = self._validate_intent_fields(
            sale, acres, planned_start_date, planned_end_date, waterbody_buffer_ft, estimated_volume_by_species
        )
        if err is not None:
            return err
        seq = self.config.draft_seq
        draft_id = ""
        while True:
            seq += 1
            draft_id = f"DRF-ITC-{seq:04d}"
            if draft_id not in self.config.intent_drafts:
                break
        now = self.config.current_time
        try:
            draft = IntentDraft(
                draft_id=draft_id,
                draft_status="DRAFT",
                intent_id=sale.intent_id,
                sale_id=sale.sale_id,
                tract_id=sale.tract_id,
                landowner_id=sale.landowner_id,
                logger_id=sale.logger_id,
                town_id=sale.town_id,
                acres=fields["acres"],
                planned_start_date=fields["planned_start_date"],
                planned_end_date=fields["planned_end_date"],
                waterbody_buffer_ft=fields["waterbody_buffer_ft"],
                estimated_volume_by_species=fields["estimated_volume_by_species"],
                created_at=now,
                updated_at=now,
            )
        except ValidationError as exc:
            detail = exc.errors()[0]
            return self._error("INVALID_DRAFT", f"Draft content is invalid: {detail.get('msg')}.", "draft")
        self.config.intent_drafts[draft_id] = draft
        self.config.draft_seq = seq
        return self._draft_view(draft)

    @tool
    def update_intent_draft(
        self,
        draft_id: str,
        acres: Optional[float] = None,
        planned_start_date: Optional[str] = None,
        planned_end_date: Optional[str] = None,
        waterbody_buffer_ft: Optional[int] = None,
        estimated_volume_by_species: Optional[Dict[str, int]] = None,
    ) -> dict:
        """Correct an unsent intent draft; no version is consumed and the town sees nothing.

        Args:
            draft_id: Draft ID returned by create_intent_draft or list_intent_applications.
            acres: Replacement acreage, decimal acres to one place, greater than zero and not more than the sale acreage.
            planned_start_date: Replacement first cutting date, YYYY-MM-DD inside the sale harvest window.
            planned_end_date: Replacement last cutting date, YYYY-MM-DD inside the sale harvest window.
            waterbody_buffer_ft: Replacement buffer width in feet, a nonnegative integer.
            estimated_volume_by_species: Replacement local estimate; an empty object clears the estimate, omit the argument to leave it unchanged.

        Returns:
            The full updated draft object with the same draft_id, the preserved created_at, updated_at set to current_time and is_current false.
        """
        if not isinstance(draft_id, str):
            return self._error("UNKNOWN_DRAFT", "draft_id must be a draft identifier string.", "draft_id")
        draft = self.config.intent_drafts.get(draft_id)
        if draft is None:
            return self._error(
                "UNKNOWN_DRAFT",
                f"Draft {draft_id!r} is not an unsent intent draft; use a draft_id from list_intent_applications.",
                "draft_id",
            )
        supplied = [
            name
            for name, value in (
                ("acres", acres),
                ("planned_start_date", planned_start_date),
                ("planned_end_date", planned_end_date),
                ("waterbody_buffer_ft", waterbody_buffer_ft),
                ("estimated_volume_by_species", estimated_volume_by_species),
            )
            if value is not None
        ]
        if not supplied:
            return self._error(
                "NO_CHANGES",
                "Supply at least one of acres, planned_start_date, planned_end_date, waterbody_buffer_ft or estimated_volume_by_species.",
                None,
            )
        sale = self.config.sales.get(draft.sale_id)
        if sale is None:
            return self._error(
                "UNKNOWN_SALE",
                f"Draft {draft_id} references sale {draft.sale_id!r} which is no longer on file.",
                "sale_id",
            )
        new_acres = draft.acres if acres is None else acres
        new_start = draft.planned_start_date if planned_start_date is None else planned_start_date
        new_end = draft.planned_end_date if planned_end_date is None else planned_end_date
        new_buffer = draft.waterbody_buffer_ft if waterbody_buffer_ft is None else waterbody_buffer_ft
        new_estimate = (
            draft.estimated_volume_by_species
            if estimated_volume_by_species is None
            else estimated_volume_by_species
        )
        fields, err = self._validate_intent_fields(sale, new_acres, new_start, new_end, new_buffer, new_estimate)
        if err is not None:
            return err
        try:
            updated = IntentDraft(
                draft_id=draft.draft_id,
                draft_status="DRAFT",
                intent_id=draft.intent_id,
                sale_id=draft.sale_id,
                tract_id=draft.tract_id,
                landowner_id=draft.landowner_id,
                logger_id=draft.logger_id,
                town_id=draft.town_id,
                acres=fields["acres"],
                planned_start_date=fields["planned_start_date"],
                planned_end_date=fields["planned_end_date"],
                waterbody_buffer_ft=fields["waterbody_buffer_ft"],
                estimated_volume_by_species=fields["estimated_volume_by_species"],
                created_at=draft.created_at,
                updated_at=self.config.current_time,
            )
        except ValidationError as exc:
            detail = exc.errors()[0]
            return self._error("INVALID_DRAFT", f"Draft content is invalid: {detail.get('msg')}.", "draft")
        self.config.intent_drafts[draft_id] = updated
        return self._draft_view(updated)

    @tool
    def discard_intent_draft(self, draft_id: str) -> dict:
        """Remove an unsent intent draft so a mistaken draft leaves no trace and consumes no version.

        Args:
            draft_id: Draft ID returned by create_intent_draft or list_intent_applications.

        Returns:
            An object with the discarded draft_id and discarded true. Exported intent versions and the town record are untouched.
        """
        if not isinstance(draft_id, str) or draft_id not in self.config.intent_drafts:
            return self._error(
                "UNKNOWN_DRAFT",
                f"Draft {draft_id!r} is not an unsent intent draft; exported versions can only be superseded or withdrawn.",
                "draft_id",
            )
        del self.config.intent_drafts[draft_id]
        return {"draft_id": draft_id, "discarded": True}

    @tool
    def export_intent_to_cut_application(
        self,
        application_status: Literal["SUBMITTED", "WITHDRAWN"],
        draft_id: Optional[str] = None,
    ) -> dict:
        """Emit the next ITC-2026-0031 version to Maple Ridge Assessing as the whole handoff payload.

        Args:
            application_status: SUBMITTED to file a validated draft as a new version, or WITHDRAWN to retire the current SUBMITTED version under a new version.
            draft_id: Draft ID from create_intent_draft; required for SUBMITTED and must be omitted for WITHDRAWN.

        Returns:
            The fixed intent wire object: intent_id, version, the sale subject IDs, application_status, acres, planned dates, waterbody_buffer_ft and submitted_at set to current_time.
        """
        if application_status not in ("SUBMITTED", "WITHDRAWN"):
            return self._error(
                "INVALID_STATUS", "application_status must be SUBMITTED or WITHDRAWN.", "application_status"
            )
        sale = self._sale()
        versions = [a.version for a in self.config.intent_applications.values() if a.intent_id == sale.intent_id]
        next_version = (max(versions) + 1) if versions else 1
        now = self.config.current_time
        if application_status == "SUBMITTED":
            if draft_id is None:
                return self._error(
                    "DRAFT_REQUIRED",
                    "draft_id is required when application_status is SUBMITTED; create one with create_intent_draft.",
                    "draft_id",
                )
            if not isinstance(draft_id, str):
                return self._error("UNKNOWN_DRAFT", "draft_id must be a draft identifier string.", "draft_id")
            draft = self.config.intent_drafts.get(draft_id)
            if draft is None:
                return self._error(
                    "UNKNOWN_DRAFT",
                    f"Draft {draft_id!r} is not an unsent intent draft; use a draft_id from list_intent_applications.",
                    "draft_id",
                )
            fields, err = self._validate_intent_fields(
                sale,
                draft.acres,
                draft.planned_start_date,
                draft.planned_end_date,
                draft.waterbody_buffer_ft,
                draft.estimated_volume_by_species,
            )
            if err is not None:
                return err
            try:
                record = IntentApplication(
                    intent_id=sale.intent_id,
                    version=next_version,
                    sale_id=sale.sale_id,
                    tract_id=sale.tract_id,
                    landowner_id=sale.landowner_id,
                    logger_id=sale.logger_id,
                    town_id=sale.town_id,
                    application_status="SUBMITTED",
                    acres=fields["acres"],
                    planned_start_date=fields["planned_start_date"],
                    planned_end_date=fields["planned_end_date"],
                    waterbody_buffer_ft=fields["waterbody_buffer_ft"],
                    submitted_at=now,
                    estimated_volume_by_species=fields["estimated_volume_by_species"],
                    created_at=now,
                    updated_at=now,
                )
            except ValidationError as exc:
                detail = exc.errors()[0]
                return self._error("INVALID_DRAFT", f"Intent content is invalid: {detail.get('msg')}.", "draft")
            self.config.intent_applications[_idv(record.intent_id, record.version)] = record
            del self.config.intent_drafts[draft.draft_id]
            return self._wire_intent(record)
        if draft_id is not None:
            return self._error(
                "UNEXPECTED_DRAFT",
                "draft_id must be omitted when application_status is WITHDRAWN; the current version is copied.",
                "draft_id",
            )
        current = self._current_intent(sale)
        if current is None:
            return self._error(
                "NO_CURRENT_INTENT",
                f"Sale {sale.sale_id} has no exported intent version to withdraw; file one with SUBMITTED first.",
                "application_status",
            )
        if current.application_status != "SUBMITTED":
            return self._error(
                "INTENT_ALREADY_WITHDRAWN",
                f"Intent {current.intent_id} v{current.version} is already WITHDRAWN; export a new SUBMITTED version before withdrawing again.",
                "application_status",
            )
        try:
            record = IntentApplication(
                intent_id=current.intent_id,
                version=next_version,
                sale_id=current.sale_id,
                tract_id=current.tract_id,
                landowner_id=current.landowner_id,
                logger_id=current.logger_id,
                town_id=current.town_id,
                application_status="WITHDRAWN",
                acres=current.acres,
                planned_start_date=current.planned_start_date,
                planned_end_date=current.planned_end_date,
                waterbody_buffer_ft=current.waterbody_buffer_ft,
                submitted_at=now,
                estimated_volume_by_species=current.estimated_volume_by_species,
                created_at=now,
                updated_at=now,
            )
        except ValidationError as exc:
            detail = exc.errors()[0]
            return self._error("INVALID_DRAFT", f"Intent content is invalid: {detail.get('msg')}.", "draft")
        self.config.intent_applications[_idv(record.intent_id, record.version)] = record
        return self._wire_intent(record)

    # -- received town decision -------------------------------------------

    @tool
    def import_intent_to_cut_decision(
        self,
        decision_id: str,
        decision_version: int,
        intent_id: str,
        intent_version: int,
        sale_id: str,
        tract_id: str,
        landowner_id: str,
        logger_id: str,
        town_id: str,
        decision: Literal["APPROVED", "CONDITIONAL", "DENIED", "WITHDRAWN"],
        conditions: List[str],
        valid_from: str,
        valid_through: str,
        issued_at: str,
    ) -> dict:
        """Receive and store a Maple Ridge Assessing intent-to-cut decision verbatim as work-order authority.

        Args:
            decision_id: Decision business ID from the town wire, such as ITC-2026-0031-D1.
            decision_version: Positive decision version; the highest version of a decision ID is current.
            intent_id: Intent ID the decision cites; must be an intent filed by this office.
            intent_version: Exact exported intent version the decision authorizes.
            sale_id: Sale ID; must equal the cited intent version's sale_id.
            tract_id: Tract ID; must equal the cited intent version's tract_id.
            landowner_id: Landowner ID; must equal the cited intent version's landowner_id.
            logger_id: Logger ID; must equal the cited intent version's logger_id.
            town_id: Town ID; must equal the cited intent version's town_id.
            decision: APPROVED, CONDITIONAL, DENIED or WITHDRAWN.
            conditions: Array of condition strings; may be empty.
            valid_from: First effective date, YYYY-MM-DD in America/New_York, inclusive.
            valid_through: Last effective date, YYYY-MM-DD, inclusive and not before valid_from.
            issued_at: UTC issuance timestamp, not before the cited intent's submitted_at and not after current_time.

        Returns:
            The imported decision wire object with every received field and value unchanged. A repeated identical import is refused and writes nothing.
        """
        if not isinstance(decision_id, str) or not decision_id.strip():
            return self._error("INVALID_IMPORT", "decision_id must be a non-empty string.", "decision_id")
        if not _is_int(decision_version) or decision_version < 1:
            return self._error(
                "INVALID_IMPORT", "decision_version must be a positive integer.", "decision_version"
            )
        if not isinstance(intent_id, str):
            return self._error("INVALID_IMPORT", "intent_id must be a string.", "intent_id")
        if not _is_int(intent_version) or intent_version < 1:
            return self._error(
                "INVALID_IMPORT", "intent_version must be a positive integer.", "intent_version"
            )
        intent = self.config.intent_applications.get(_idv(intent_id, intent_version))
        if intent is None:
            return self._error(
                "UNKNOWN_INTENT_VERSION",
                f"Intent {intent_id!r} version {intent_version!r} is not an exported intent version on file; "
                f"decisions may only cite versions this office already filed.",
                "intent_version",
            )
        for field_name, value in (
            ("sale_id", sale_id),
            ("tract_id", tract_id),
            ("landowner_id", landowner_id),
            ("logger_id", logger_id),
            ("town_id", town_id),
        ):
            expected = getattr(intent, field_name)
            if value != expected:
                return self._error(
                    "SUBJECT_MISMATCH",
                    f"decision field {field_name} is {value!r} but intent {intent_id} v{intent_version} was filed with {expected!r}.",
                    field_name,
                )
        if decision not in ("APPROVED", "CONDITIONAL", "DENIED", "WITHDRAWN"):
            return self._error(
                "INVALID_DECISION",
                "decision must be APPROVED, CONDITIONAL, DENIED or WITHDRAWN.",
                "decision",
            )
        if not isinstance(conditions, list) or any(not isinstance(item, str) for item in conditions):
            return self._error(
                "INVALID_IMPORT",
                "conditions must be an array of condition strings; use an empty array when there are no conditions.",
                "conditions",
            )
        try:
            from_date = _parse_date(valid_from)
            through_date = _parse_date(valid_through)
        except ValueError:
            return self._error(
                "INVALID_DATE",
                "valid_from and valid_through must be calendar dates in YYYY-MM-DD form.",
                "valid_from",
            )
        if through_date < from_date:
            return self._error(
                "INVALID_DATE_RANGE",
                f"valid_through {valid_through} is before valid_from {valid_from}.",
                "valid_through",
            )
        try:
            issued = _parse_ts(issued_at)
        except ValueError:
            return self._error(
                "INVALID_TIMESTAMP",
                "issued_at must be an ISO-8601 UTC timestamp such as 2026-06-12T15:00:00Z.",
                "issued_at",
            )
        if issued < _parse_ts(intent.submitted_at):
            return self._error(
                "INVALID_ISSUED_AT",
                f"issued_at {issued_at} is before the cited intent version's submitted_at {intent.submitted_at}.",
                "issued_at",
            )
        if issued > self._now():
            return self._error(
                "INVALID_ISSUED_AT",
                f"issued_at {issued_at} is after current_time {self.config.current_time}.",
                "issued_at",
            )
        try:
            record = IntentDecision(
                decision_id=decision_id,
                decision_version=decision_version,
                intent_id=intent_id,
                intent_version=intent_version,
                sale_id=sale_id,
                tract_id=tract_id,
                landowner_id=landowner_id,
                logger_id=logger_id,
                town_id=town_id,
                decision=decision,
                conditions=list(conditions),
                valid_from=valid_from,
                valid_through=valid_through,
                issued_at=issued_at,
            )
        except ValidationError as exc:
            detail = exc.errors()[0]
            return self._error("INVALID_IMPORT", f"Decision content is invalid: {detail.get('msg')}.", "decision")
        key = _idv(decision_id, decision_version)
        existing = self.config.intent_decisions.get(key)
        if existing is not None:
            if self._wire_decision(existing) == self._wire_decision(record):
                return self._error(
                    "DUPLICATE_IMPORT",
                    "An identical decision at this decision_id and decision_version is already stored.",
                    "decision_version",
                )
            return self._error(
                "IMMUTABLE_VERSION_CONFLICT",
                f"Decision {decision_id} v{decision_version} is already stored with different content; "
                f"send a higher decision_version instead of changing a received version.",
                "decision_version",
            )
        self.config.intent_decisions[key] = record
        return self._wire_decision(record)

    # -- work-order gate --------------------------------------------------

    def _gate(self, start: date, end: date, acres, species_codes, product_codes):
        sale = self._sale()
        reasons: List[str] = []
        info = {
            "intent_id": None,
            "intent_version": None,
            "decision_id": None,
            "decision_version": None,
            "decision": None,
            "valid_from": None,
            "valid_through": None,
        }
        intent = self._current_intent(sale)
        decision = None
        if intent is None:
            reasons.append("NO_CURRENT_INTENT")
        else:
            info["intent_id"] = intent.intent_id
            info["intent_version"] = intent.version
            if intent.application_status != "SUBMITTED":
                reasons.append("INTENT_WITHDRAWN")
            else:
                decision, ambiguous = self._effective_decision(intent)
                if ambiguous:
                    reasons.append("DECISION_AMBIGUOUS")
                elif decision is None:
                    reasons.append("NO_CURRENT_DECISION")
                else:
                    info["decision_id"] = decision.decision_id
                    info["decision_version"] = decision.decision_version
                    info["decision"] = decision.decision
                    info["valid_from"] = decision.valid_from
                    info["valid_through"] = decision.valid_through
                    if decision.decision == "DENIED":
                        reasons.append("DECISION_DENIED")
                    elif decision.decision == "WITHDRAWN":
                        reasons.append("DECISION_WITHDRAWN")
        if start > end:
            reasons.append("INVALID_DATE_RANGE")
        if decision is not None:
            if start < _parse_date(decision.valid_from):
                reasons.append("START_BEFORE_DECISION")
            if end > _parse_date(decision.valid_through):
                reasons.append("END_AFTER_DECISION")
        if start < _parse_date(sale.harvest_start_date):
            reasons.append("START_BEFORE_SALE")
        if end > _parse_date(sale.harvest_end_date):
            reasons.append("END_AFTER_SALE")
        if (not _is_number(acres)) or float(acres) <= 0 or float(acres) > sale.acres:
            reasons.append("ACRES_EXCEEDS_SALE")
        if (
            not isinstance(species_codes, list)
            or not species_codes
            or any(code not in sale.authorized_species_codes for code in species_codes)
        ):
            reasons.append("SPECIES_NOT_AUTHORIZED")
        if (
            not isinstance(product_codes, list)
            or not product_codes
            or any(code not in sale.authorized_product_codes for code in product_codes)
        ):
            reasons.append("PRODUCT_NOT_AUTHORIZED")
        deduped: List[str] = []
        for reason in reasons:
            if reason not in deduped:
                deduped.append(reason)
        return info, deduped

    @tool
    def preview_work_order_gate(
        self,
        start_date: str,
        end_date: str,
        acres: float,
        species_codes: List[str],
        product_codes: List[str],
    ) -> dict:
        """Check, without writing, whether a harvest work order would be authorized right now.

        Args:
            start_date: Proposed first work date, YYYY-MM-DD in America/New_York.
            end_date: Proposed last work date, YYYY-MM-DD in America/New_York.
            acres: Proposed authorized acreage, decimal acres to one place.
            species_codes: Proposed species codes; only sale-authorized codes pass.
            product_codes: Proposed product codes; only sale-authorized codes pass.

        Returns:
            allowed plus blocking_reasons drawn from the documented closed set, and the intent and decision identities, decision and validity dates the gate evaluated (null when unavailable).
        """
        try:
            start = _parse_date(start_date)
            end = _parse_date(end_date)
        except ValueError:
            return self._error(
                "INVALID_DATE",
                "start_date and end_date must be calendar dates in YYYY-MM-DD form.",
                "start_date",
            )
        info, reasons = self._gate(start, end, acres, species_codes, product_codes)
        return {
            "allowed": not reasons,
            "blocking_reasons": reasons,
            "intent_id": info["intent_id"],
            "intent_version": info["intent_version"],
            "decision_id": info["decision_id"],
            "decision_version": info["decision_version"],
            "decision": info["decision"],
            "valid_from": info["valid_from"],
            "valid_through": info["valid_through"],
        }

    @tool
    def export_harvest_work_order(
        self,
        work_order_status: Literal["ACTIVE", "WITHDRAWN"],
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        acres: Optional[float] = None,
        species_codes: Optional[List[str]] = None,
        product_codes: Optional[List[str]] = None,
    ) -> dict:
        """Issue the next WO-2026-014 version to North Branch Logging as the whole handoff payload.

        Args:
            work_order_status: ACTIVE to issue or replace authority after the gate passes, or WITHDRAWN to retire the current ACTIVE version.
            start_date: Proposed first work date, YYYY-MM-DD in America/New_York; required for ACTIVE, omit for WITHDRAWN.
            end_date: Proposed last work date, YYYY-MM-DD; required for ACTIVE, omit for WITHDRAWN.
            acres: Proposed acreage, decimal acres to one place; required for ACTIVE, omit for WITHDRAWN.
            species_codes: Proposed species codes, a nonempty subset of SPF, HEM, HWD; required for ACTIVE, omit for WITHDRAWN.
            product_codes: Proposed product codes, a nonempty subset of SAWLOG, PULP; required for ACTIVE, omit for WITHDRAWN.

        Returns:
            The fixed work-order wire object with the next version, derived sale, intent and decision identities, status, dates, acreage, codes and issued_at set to current_time.
        """
        if work_order_status not in ("ACTIVE", "WITHDRAWN"):
            return self._error(
                "INVALID_STATUS", "work_order_status must be ACTIVE or WITHDRAWN.", "work_order_status"
            )
        sale = self._sale()
        versions = [w.version for w in self.config.work_orders.values() if w.work_order_id == sale.work_order_id]
        next_version = (max(versions) + 1) if versions else 1
        now = self.config.current_time
        if work_order_status == "WITHDRAWN":
            provided = [
                name
                for name, value in (
                    ("start_date", start_date),
                    ("end_date", end_date),
                    ("acres", acres),
                    ("species_codes", species_codes),
                    ("product_codes", product_codes),
                )
                if value is not None
            ]
            if provided:
                return self._error(
                    "INVALID_WITHDRAWAL",
                    f"A WITHDRAWN version copies the current work order; omit {', '.join(provided)}.",
                    provided[0],
                )
            current = None
            for order in self.config.work_orders.values():
                if order.work_order_id != sale.work_order_id:
                    continue
                if current is None or order.version > current.version:
                    current = order
            if current is None:
                return self._error(
                    "NO_CURRENT_WORK_ORDER",
                    f"Sale {sale.sale_id} has no {sale.work_order_id} version to withdraw.",
                    "work_order_status",
                )
            if current.work_order_status != "ACTIVE":
                return self._error(
                    "WORK_ORDER_ALREADY_WITHDRAWN",
                    f"Work order {current.work_order_id} v{current.version} is already WITHDRAWN.",
                    "work_order_status",
                )
            try:
                record = HarvestWorkOrder(
                    work_order_id=current.work_order_id,
                    version=next_version,
                    sale_id=current.sale_id,
                    tract_id=current.tract_id,
                    landowner_id=current.landowner_id,
                    logger_id=current.logger_id,
                    intent_id=current.intent_id,
                    intent_version=current.intent_version,
                    intent_decision_id=current.intent_decision_id,
                    intent_decision_version=current.intent_decision_version,
                    work_order_status="WITHDRAWN",
                    start_date=current.start_date,
                    end_date=current.end_date,
                    acres=current.acres,
                    species_codes=list(current.species_codes),
                    product_codes=list(current.product_codes),
                    issued_at=now,
                )
            except ValidationError as exc:
                detail = exc.errors()[0]
                return self._error("INVALID_WORK_ORDER", f"Work order content is invalid: {detail.get('msg')}.", "work_order")
            self.config.work_orders[_idv(record.work_order_id, record.version)] = record
            return self._wire_work_order(record)
        missing = [
            name
            for name, value in (
                ("start_date", start_date),
                ("end_date", end_date),
                ("acres", acres),
                ("species_codes", species_codes),
                ("product_codes", product_codes),
            )
            if value is None
        ]
        if missing:
            return self._error(
                "MISSING_FIELDS",
                f"An ACTIVE work order requires {', '.join(missing)}.",
                missing[0],
            )
        try:
            start = _parse_date(start_date)
            end = _parse_date(end_date)
        except ValueError:
            return self._error(
                "INVALID_DATE",
                "start_date and end_date must be calendar dates in YYYY-MM-DD form.",
                "start_date",
            )
        if not _is_number(acres) or not math.isfinite(float(acres)):
            return self._error("INVALID_ACRES", "acres must be a finite number.", "acres")
        if _places(acres) > 1:
            return self._error("INVALID_ACRES", "acres must carry at most one decimal place.", "acres")
        info, reasons = self._gate(start, end, acres, species_codes, product_codes)
        if reasons:
            return self._error(
                "WORK_ORDER_GATE_BLOCKED",
                f"The harvest work order gate is blocked: {', '.join(reasons)}.",
                None,
                blocking_reasons=reasons,
            )
        try:
            record = HarvestWorkOrder(
                work_order_id=sale.work_order_id,
                version=next_version,
                sale_id=sale.sale_id,
                tract_id=sale.tract_id,
                landowner_id=sale.landowner_id,
                logger_id=sale.logger_id,
                intent_id=info["intent_id"],
                intent_version=info["intent_version"],
                intent_decision_id=info["decision_id"],
                intent_decision_version=info["decision_version"],
                work_order_status="ACTIVE",
                start_date=start_date,
                end_date=end_date,
                acres=float(_decimal(acres)),
                species_codes=list(species_codes),
                product_codes=list(product_codes),
                issued_at=now,
            )
        except ValidationError as exc:
            detail = exc.errors()[0]
            return self._error("INVALID_WORK_ORDER", f"Work order content is invalid: {detail.get('msg')}.", "work_order")
        self.config.work_orders[_idv(record.work_order_id, record.version)] = record
        return self._wire_work_order(record)

    # -- received production reports --------------------------------------

    @tool
    def import_production_report(
        self,
        production_report_id: str,
        report_version: int,
        sale_id: str,
        tract_id: str,
        logger_id: str,
        report_period_start: str,
        report_period_end: str,
        loads_dispatched: int,
        volume_bf: int,
        weight_tons: float,
        report_status: Literal["SUBMITTED", "VOID"],
        submitted_at: str,
    ) -> dict:
        """Receive and store a North Branch Logging weekly production report verbatim for reconciliation.

        Args:
            production_report_id: Business production-report ID from the logger wire.
            report_version: Positive report version; the highest version of a report ID is current.
            sale_id: Sale ID; must be TS-2026-014.
            tract_id: Tract ID; must be MR-07.
            logger_id: Logger ID; must be LOG-0018.
            report_period_start: First date of the weekly period, YYYY-MM-DD in America/New_York, inclusive.
            report_period_end: Last date of the weekly period, YYYY-MM-DD, inclusive, not before the start and not after the current local date.
            loads_dispatched: Number of loads dispatched, a nonnegative integer.
            volume_bf: Reported board feet under the International 1/4-inch rule, a nonnegative integer.
            weight_tons: Reported US short tons, one decimal place, nonnegative.
            report_status: SUBMITTED, or VOID to retire the report while keeping it readable.
            submitted_at: UTC submission timestamp, not before report_period_start local midnight and not after current_time.

        Returns:
            The imported production-report wire object with every received field and value unchanged. A repeated identical import is refused and writes nothing.
        """
        if not isinstance(production_report_id, str) or not production_report_id.strip():
            return self._error(
                "INVALID_IMPORT", "production_report_id must be a non-empty string.", "production_report_id"
            )
        if not _is_int(report_version) or report_version < 1:
            return self._error("INVALID_IMPORT", "report_version must be a positive integer.", "report_version")
        sale = self._sale()
        for field_name, value, expected in (
            ("sale_id", sale_id, sale.sale_id),
            ("tract_id", tract_id, sale.tract_id),
            ("logger_id", logger_id, sale.logger_id),
        ):
            if value != expected:
                return self._error(
                    "SUBJECT_MISMATCH",
                    f"production report field {field_name} is {value!r} but this office manages {expected!r}.",
                    field_name,
                )
        try:
            period_start = _parse_date(report_period_start)
            period_end = _parse_date(report_period_end)
        except ValueError:
            return self._error(
                "INVALID_PERIOD",
                "report_period_start and report_period_end must be calendar dates in YYYY-MM-DD form.",
                "report_period_start",
            )
        if period_end < period_start:
            return self._error(
                "INVALID_PERIOD",
                f"report_period_end {report_period_end} is before report_period_start {report_period_start}.",
                "report_period_end",
            )
        now = self._now()
        local_today = _local_date(now)
        if period_end > local_today:
            return self._error(
                "PERIOD_IN_FUTURE",
                f"report_period_end {report_period_end} is after the current date {local_today.isoformat()} in America/New_York.",
                "report_period_end",
            )
        try:
            submitted = _parse_ts(submitted_at)
        except ValueError:
            return self._error(
                "INVALID_TIMESTAMP",
                "submitted_at must be an ISO-8601 UTC timestamp such as 2026-06-22T13:00:00Z.",
                "submitted_at",
            )
        if submitted > now:
            return self._error(
                "INVALID_SUBMITTED_AT",
                f"submitted_at {submitted_at} is after current_time {self.config.current_time}.",
                "submitted_at",
            )
        if submitted < _local_midnight_utc(period_start):
            return self._error(
                "INVALID_SUBMITTED_AT",
                f"submitted_at {submitted_at} precedes the start of report_period_start {report_period_start} in America/New_York.",
                "submitted_at",
            )
        if not _is_int(loads_dispatched) or loads_dispatched < 0:
            return self._error(
                "INVALID_IMPORT", "loads_dispatched must be a nonnegative integer.", "loads_dispatched"
            )
        if not _is_int(volume_bf) or volume_bf < 0:
            return self._error("INVALID_IMPORT", "volume_bf must be a nonnegative integer.", "volume_bf")
        if not _is_number(weight_tons) or not math.isfinite(float(weight_tons)):
            return self._error("INVALID_IMPORT", "weight_tons must be a finite number.", "weight_tons")
        if float(weight_tons) < 0:
            return self._error("INVALID_IMPORT", "weight_tons must be nonnegative.", "weight_tons")
        if _places(weight_tons) > 1:
            return self._error(
                "INVALID_IMPORT", "weight_tons must carry at most one decimal place.", "weight_tons"
            )
        if report_status not in ("SUBMITTED", "VOID"):
            return self._error(
                "INVALID_STATUS", "report_status must be SUBMITTED or VOID.", "report_status"
            )
        try:
            record = ProductionReport(
                production_report_id=production_report_id,
                report_version=report_version,
                sale_id=sale_id,
                tract_id=tract_id,
                logger_id=logger_id,
                report_period_start=report_period_start,
                report_period_end=report_period_end,
                loads_dispatched=loads_dispatched,
                volume_bf=volume_bf,
                weight_tons=float(_decimal(weight_tons)),
                report_status=report_status,
                submitted_at=submitted_at,
            )
        except ValidationError as exc:
            detail = exc.errors()[0]
            return self._error(
                "INVALID_IMPORT", f"Production report content is invalid: {detail.get('msg')}.", "production_report"
            )
        key = _idv(production_report_id, report_version)
        existing = self.config.production_reports.get(key)
        if existing is not None:
            if self._wire_report(existing) == self._wire_report(record):
                return self._error(
                    "DUPLICATE_IMPORT",
                    "An identical production report at this production_report_id and report_version is already stored.",
                    "report_version",
                )
            return self._error(
                "IMMUTABLE_VERSION_CONFLICT",
                f"Production report {production_report_id} v{report_version} is already stored with different content; "
                f"send a higher report_version instead of changing a received version.",
                "report_version",
            )
        self.config.production_reports[key] = record
        return self._wire_report(record)

    # -- received settlement statements -----------------------------------

    @tool
    def import_settlement_statement(
        self,
        settlement_id: str,
        settlement_version: int,
        sale_id: str,
        tract_id: str,
        landowner_id: str,
        mill_id: str,
        period_start: str,
        period_end: str,
        load_count: int,
        total_volume_bf: int,
        total_weight_tons: float,
        gross_amount_usd: float,
        deductions_usd: float,
        net_amount_usd: float,
        currency: Literal["USD"],
        settlement_status: Literal["ISSUED", "VOID"],
        issued_at: str,
    ) -> dict:
        """Receive and store a Kearsarge Sawmill settlement statement verbatim as a payment obligation.

        Args:
            settlement_id: Business settlement ID from the mill wire.
            settlement_version: Positive settlement version; the highest version of a settlement ID is current.
            sale_id: Sale ID; must be TS-2026-014.
            tract_id: Tract ID; must be MR-07.
            landowner_id: Landowner ID; must be OWN-0042.
            mill_id: Mill ID; must be MILL-0003.
            period_start: First date of the settled period, YYYY-MM-DD in America/New_York, inclusive.
            period_end: Last date of the settled period, YYYY-MM-DD, inclusive, not before the start and not after the current local date.
            load_count: Settled load count, a nonnegative integer.
            total_volume_bf: Settled board feet under the International 1/4-inch rule, a nonnegative integer.
            total_weight_tons: Settled US short tons, one decimal place, nonnegative.
            gross_amount_usd: Gross obligation in USD, at most two decimal places.
            deductions_usd: Deductions in USD, at most two decimal places.
            net_amount_usd: Net obligation in USD as received, at most two decimal places; arithmetic is checked only in reconciliation.
            currency: Must be USD.
            settlement_status: ISSUED for an obligation, or VOID to retire it while keeping it readable.
            issued_at: UTC issuance timestamp, not before period_start local midnight and not after current_time.

        Returns:
            The imported settlement wire object with every received field and value unchanged. A repeated identical import is refused and writes nothing.
        """
        if not isinstance(settlement_id, str) or not settlement_id.strip():
            return self._error("INVALID_IMPORT", "settlement_id must be a non-empty string.", "settlement_id")
        if not _is_int(settlement_version) or settlement_version < 1:
            return self._error(
                "INVALID_IMPORT", "settlement_version must be a positive integer.", "settlement_version"
            )
        sale = self._sale()
        for field_name, value, expected in (
            ("sale_id", sale_id, sale.sale_id),
            ("tract_id", tract_id, sale.tract_id),
            ("landowner_id", landowner_id, sale.landowner_id),
            ("mill_id", mill_id, sale.mill_id),
        ):
            if value != expected:
                return self._error(
                    "SUBJECT_MISMATCH",
                    f"settlement field {field_name} is {value!r} but this office manages {expected!r}.",
                    field_name,
                )
        try:
            period_start_date = _parse_date(period_start)
            period_end_date = _parse_date(period_end)
        except ValueError:
            return self._error(
                "INVALID_PERIOD",
                "period_start and period_end must be calendar dates in YYYY-MM-DD form.",
                "period_start",
            )
        if period_end_date < period_start_date:
            return self._error(
                "INVALID_PERIOD",
                f"period_end {period_end} is before period_start {period_start}.",
                "period_end",
            )
        now = self._now()
        local_today = _local_date(now)
        if period_end_date > local_today:
            return self._error(
                "PERIOD_IN_FUTURE",
                f"period_end {period_end} is after the current date {local_today.isoformat()} in America/New_York.",
                "period_end",
            )
        try:
            issued = _parse_ts(issued_at)
        except ValueError:
            return self._error(
                "INVALID_TIMESTAMP",
                "issued_at must be an ISO-8601 UTC timestamp such as 2026-07-03T14:00:00Z.",
                "issued_at",
            )
        if issued > now:
            return self._error(
                "INVALID_ISSUED_AT",
                f"issued_at {issued_at} is after current_time {self.config.current_time}.",
                "issued_at",
            )
        if issued < _local_midnight_utc(period_start_date):
            return self._error(
                "INVALID_ISSUED_AT",
                f"issued_at {issued_at} precedes the start of period_start {period_start} in America/New_York.",
                "issued_at",
            )
        if not _is_int(load_count) or load_count < 0:
            return self._error("INVALID_IMPORT", "load_count must be a nonnegative integer.", "load_count")
        if not _is_int(total_volume_bf) or total_volume_bf < 0:
            return self._error(
                "INVALID_IMPORT", "total_volume_bf must be a nonnegative integer.", "total_volume_bf"
            )
        if not _is_number(total_weight_tons) or not math.isfinite(float(total_weight_tons)):
            return self._error(
                "INVALID_IMPORT", "total_weight_tons must be a finite number.", "total_weight_tons"
            )
        if float(total_weight_tons) < 0:
            return self._error("INVALID_IMPORT", "total_weight_tons must be nonnegative.", "total_weight_tons")
        if _places(total_weight_tons) > 1:
            return self._error(
                "INVALID_IMPORT",
                "total_weight_tons must carry at most one decimal place.",
                "total_weight_tons",
            )
        for field_name, value in (
            ("gross_amount_usd", gross_amount_usd),
            ("deductions_usd", deductions_usd),
            ("net_amount_usd", net_amount_usd),
        ):
            if not _is_number(value) or not math.isfinite(float(value)):
                return self._error("INVALID_IMPORT", f"{field_name} must be a finite number.", field_name)
            if float(value) < 0:
                return self._error("INVALID_IMPORT", f"{field_name} must be nonnegative.", field_name)
            if _places(value) > 2:
                return self._error(
                    "INVALID_IMPORT", f"{field_name} must carry at most two decimal places.", field_name
                )
        if currency != "USD":
            return self._error("INVALID_CURRENCY", "currency must be USD.", "currency")
        if settlement_status not in ("ISSUED", "VOID"):
            return self._error(
                "INVALID_STATUS", "settlement_status must be ISSUED or VOID.", "settlement_status"
            )
        try:
            record = SettlementStatement(
                settlement_id=settlement_id,
                settlement_version=settlement_version,
                sale_id=sale_id,
                tract_id=tract_id,
                landowner_id=landowner_id,
                mill_id=mill_id,
                period_start=period_start,
                period_end=period_end,
                load_count=load_count,
                total_volume_bf=total_volume_bf,
                total_weight_tons=float(_decimal(total_weight_tons)),
                gross_amount_usd=float(_decimal(gross_amount_usd)),
                deductions_usd=float(_decimal(deductions_usd)),
                net_amount_usd=float(_decimal(net_amount_usd)),
                currency=currency,
                settlement_status=settlement_status,
                issued_at=issued_at,
            )
        except ValidationError as exc:
            detail = exc.errors()[0]
            return self._error(
                "INVALID_IMPORT", f"Settlement content is invalid: {detail.get('msg')}.", "settlement"
            )
        key = _idv(settlement_id, settlement_version)
        existing = self.config.settlements.get(key)
        if existing is not None:
            if self._wire_settlement(existing) == self._wire_settlement(record):
                return self._error(
                    "DUPLICATE_IMPORT",
                    "An identical settlement statement at this settlement_id and settlement_version is already stored.",
                    "settlement_version",
                )
            return self._error(
                "IMMUTABLE_VERSION_CONFLICT",
                f"Settlement {settlement_id} v{settlement_version} is already stored with different content; "
                f"send a higher settlement_version instead of changing a received version.",
                "settlement_version",
            )
        self.config.settlements[key] = record
        return self._wire_settlement(record)

    # -- reconciliation ---------------------------------------------------

    @tool
    def reconcile_settlement_period(self, settlement_id: str, settlement_version: int) -> dict:
        """Create a local reconciliation finding for one settlement version against current production reports.

        Args:
            settlement_id: Settlement ID from list_settlement_statements.
            settlement_version: Exact settlement version to reconcile.

        Returns:
            The full finding: settled and reported loads, volume and weight, variances, advisory flags, implied USD per Mbf against the sale rate range, cumulative settled volume against the intent estimate, and staleness fields.
        """
        sale = self._sale()
        if not isinstance(settlement_id, str):
            return self._error(
                "UNKNOWN_SETTLEMENT_VERSION",
                "settlement_id must be a settlement identifier string from list_settlement_statements.",
                "settlement_id",
            )
        if not _is_int(settlement_version):
            return self._error(
                "UNKNOWN_SETTLEMENT_VERSION",
                "settlement_version must be an integer version number.",
                "settlement_version",
            )
        statement = self.config.settlements.get(_idv(settlement_id, settlement_version))
        if statement is None:
            return self._error(
                "UNKNOWN_SETTLEMENT_VERSION",
                f"Settlement {settlement_id!r} version {settlement_version!r} is not on file; use values from list_settlement_statements.",
                "settlement_version",
            )
        period_start = _parse_date(statement.period_start)
        period_end = _parse_date(statement.period_end)
        window_start = _parse_date(sale.harvest_start_date)
        window_end = _parse_date(sale.harvest_end_date)
        if period_start < window_start or period_end > window_end:
            return self._error(
                "PERIOD_OUTSIDE_HARVEST_WINDOW",
                f"Settlement period {statement.period_start} to {statement.period_end} is not wholly inside the sale "
                f"harvest window {sale.harvest_start_date} to {sale.harvest_end_date}.",
                "period_start",
            )
        covering: List[IntentDecision] = []
        for decision in self._current_decisions():
            if decision.decision not in ("APPROVED", "CONDITIONAL"):
                continue
            try:
                valid_from_date = _parse_date(decision.valid_from)
                valid_through_date = _parse_date(decision.valid_through)
            except ValueError:
                continue
            if valid_from_date <= period_start and valid_through_date >= period_end:
                covering.append(decision)
        if not covering:
            return self._error(
                "NO_COVERING_DECISION",
                f"No current APPROVED or CONDITIONAL town decision covers {statement.period_start} to "
                f"{statement.period_end}; import the decision that authorizes this period first.",
                "period_start",
            )
        covering.sort(key=lambda d: (_parse_ts(d.issued_at), d.decision_version, d.decision_id))
        authorizing = covering[-1]

        compared: List[ProductionReport] = []
        for report in self._current_reports():
            if report.report_status != "SUBMITTED":
                continue
            try:
                report_start = _parse_date(report.report_period_start)
                report_end = _parse_date(report.report_period_end)
            except ValueError:
                continue
            if report_start >= period_start and report_end <= period_end:
                compared.append(report)
        compared.sort(key=lambda r: (r.report_period_start, r.report_period_end, r.production_report_id, r.report_version))

        reported_loads = sum(report.loads_dispatched for report in compared)
        reported_volume = sum(report.volume_bf for report in compared)
        reported_weight = Decimal("0")
        for report in compared:
            reported_weight += _decimal(report.weight_tons)

        settled_weight = _decimal(statement.total_weight_tons)
        load_variance = statement.load_count - reported_loads
        volume_variance = statement.total_volume_bf - reported_volume
        weight_variance = settled_weight - reported_weight

        flags: List[str] = []

        def variance_exceeded(variance: Decimal, reported: Decimal) -> bool:
            if reported == 0:
                return variance != 0
            return abs(variance) > reported * Decimal("0.01")

        if variance_exceeded(Decimal(load_variance), Decimal(reported_loads)):
            flags.append("LOAD_VARIANCE")
        if variance_exceeded(Decimal(volume_variance), Decimal(reported_volume)):
            flags.append("VOLUME_VARIANCE")
        if variance_exceeded(weight_variance, reported_weight):
            flags.append("WEIGHT_VARIANCE")

        rate_entries = [
            entry
            for entry in sale.rate_schedule
            if entry.species_code in sale.authorized_species_codes
            and entry.product_code in sale.authorized_product_codes
        ]
        if not rate_entries:
            return self._error(
                "NO_APPLICABLE_RATE",
                f"Sale {sale.sale_id} has no rate schedule entry for an authorized species and product code, "
                f"so no advisory rate range can be derived.",
                "settlement_id",
            )
        rate_min = min(entry.rate_usd_per_mbf for entry in rate_entries)
        rate_max = max(entry.rate_usd_per_mbf for entry in rate_entries)

        implied_rate: Optional[float] = None
        if statement.total_volume_bf > 0:
            implied_decimal = _decimal(statement.gross_amount_usd) / (
                Decimal(statement.total_volume_bf) / Decimal(1000)
            )
            implied_rate = _round2(implied_decimal)
            if implied_decimal < _decimal(rate_min) or implied_decimal > _decimal(rate_max):
                flags.append("IMPLIED_RATE_OUT_OF_RANGE")
        else:
            flags.append("IMPLIED_RATE_UNAVAILABLE")

        overlapping = False
        for index in range(len(compared)):
            for other in range(index + 1, len(compared)):
                first = compared[index]
                second = compared[other]
                if _parse_date(first.report_period_start) <= _parse_date(
                    second.report_period_end
                ) and _parse_date(second.report_period_start) <= _parse_date(first.report_period_end):
                    overlapping = True
        if overlapping:
            flags.append("OVERLAPPING_PRODUCTION_REPORTS")

        net_difference = _decimal(statement.net_amount_usd) - (
            _decimal(statement.gross_amount_usd) - _decimal(statement.deductions_usd)
        )
        if abs(net_difference) > Decimal("0.005"):
            flags.append("NET_AMOUNT_INCONSISTENT")

        if statement.settlement_status == "VOID":
            flags.append("VOID_SETTLEMENT_OPEN")

        cumulative = 0
        for current in self._current_settlements():
            if current.settlement_status != "ISSUED":
                continue
            if _parse_date(current.period_end) <= period_end:
                cumulative += current.total_volume_bf

        intent = self.config.intent_applications.get(
            _idv(authorizing.intent_id, authorizing.intent_version)
        )
        estimate_total: Optional[int] = None
        if intent is not None and intent.estimated_volume_by_species:
            estimate_total = sum(intent.estimated_volume_by_species.values())

        intent_percent: Optional[float] = None
        if estimate_total is None or estimate_total <= 0:
            flags.append("INTENT_VOLUME_ESTIMATE_UNAVAILABLE")
        else:
            ratio = Decimal(cumulative) / Decimal(estimate_total) * Decimal(100)
            intent_percent = _round2(ratio)
            if ratio >= Decimal(125):
                flags.append("INTENT_VOLUME_125_PERCENT")
            elif ratio >= Decimal(110):
                flags.append("INTENT_VOLUME_110_PERCENT")

        if not compared:
            flags.append("NO_PRODUCTION_REPORTS")

        ordered_flags = [flag for flag in FLAG_ORDER if flag in flags]

        seq = self.config.finding_seq
        finding_id = ""
        while True:
            seq += 1
            finding_id = f"RCN-2026-{seq:04d}"
            if finding_id not in self.config.reconciliation_findings:
                break

        try:
            finding = ReconciliationFinding(
                finding_id=finding_id,
                settlement_id=statement.settlement_id,
                settlement_version=statement.settlement_version,
                period_start=statement.period_start,
                period_end=statement.period_end,
                settlement_status=statement.settlement_status,
                settled_load_count=statement.load_count,
                settled_volume_bf=statement.total_volume_bf,
                settled_weight_tons=statement.total_weight_tons,
                gross_amount_usd=statement.gross_amount_usd,
                deductions_usd=statement.deductions_usd,
                net_amount_usd=statement.net_amount_usd,
                implied_rate_usd_per_mbf=implied_rate,
                rate_range_min_usd_per_mbf=rate_min,
                rate_range_max_usd_per_mbf=rate_max,
                compared_reports=[
                    ComparedReport(
                        production_report_id=report.production_report_id,
                        report_version=report.report_version,
                        report_period_start=report.report_period_start,
                        report_period_end=report.report_period_end,
                        loads_dispatched=report.loads_dispatched,
                        volume_bf=report.volume_bf,
                        weight_tons=report.weight_tons,
                        report_status=report.report_status,
                    )
                    for report in compared
                ],
                reported_loads=reported_loads,
                reported_volume_bf=reported_volume,
                reported_weight_tons=_round1(reported_weight),
                load_variance=load_variance,
                volume_variance_bf=volume_variance,
                weight_variance_tons=_round1(weight_variance),
                flags=ordered_flags,
                cumulative_settled_volume_bf=cumulative,
                intent_id=authorizing.intent_id,
                intent_version=authorizing.intent_version,
                intent_volume_estimate_bf=estimate_total,
                intent_volume_percent=intent_percent,
                authorizing_decision_id=authorizing.decision_id,
                authorizing_decision_version=authorizing.decision_version,
                decision_valid_from=authorizing.valid_from,
                decision_valid_through=authorizing.valid_through,
                created_at=self.config.current_time,
                is_stale=False,
                stale_reasons=[],
            )
        except (ValidationError, TypeError) as exc:
            return self._error(
                "INVALID_FINDING", f"Reconciliation finding could not be built: {exc}.", "settlement_id"
            )
        self.config.reconciliation_findings[finding_id] = finding
        self.config.finding_seq = seq
        is_stale, stale_reasons = self._staleness(finding)
        return self._finding_view(finding, is_stale, stale_reasons)

    # -- readbacks --------------------------------------------------------

    @tool
    def list_sales(self, sale_id: Optional[str] = None) -> dict:
        """Read the forester-owned sale and its fixed parties, window, buffer, authorized codes and rate schedule.

        Args:
            sale_id: Optional sale ID filter; TS-2026-014 is the only sale.

        Returns:
            An items array of full sale records plus total; other tools take their sale_id, party IDs, harvest window and authorized codes from here.
        """
        items = []
        for key in sorted(self.config.sales.keys()):
            sale = self.config.sales[key]
            if sale_id is not None and sale.sale_id != sale_id:
                continue
            items.append(sale.model_dump())
        return {"items": items, "total": len(items)}

    @tool
    def list_intent_applications(
        self,
        intent_id: Optional[str] = None,
        version: Optional[int] = None,
        application_status: Optional[str] = None,
    ) -> dict:
        """Read unsent intent drafts and every exported ITC-2026-0031 version with currentness.

        Args:
            intent_id: Optional intent ID filter.
            version: Optional exported version filter; drafts never match a version filter.
            application_status: Optional SUBMITTED or WITHDRAWN filter; drafts never match a status filter.

        Returns:
            An items array of drafts (draft_id, DRAFT status, null wire fields) and exported versions (every wire field plus the local estimate and is_current) plus total.
        """
        items: List[dict] = []
        if version is None and application_status is None:
            for draft_id in sorted(self.config.intent_drafts.keys()):
                draft = self.config.intent_drafts[draft_id]
                if intent_id is not None and draft.intent_id != intent_id:
                    continue
                items.append(self._draft_view(draft))
        max_by_intent: Dict[str, int] = {}
        for app in self.config.intent_applications.values():
            held = max_by_intent.get(app.intent_id, 0)
            if app.version > held:
                max_by_intent[app.intent_id] = app.version
        ordered = sorted(
            self.config.intent_applications.values(),
            key=lambda a: (a.intent_id, a.version),
        )
        for app in ordered:
            if intent_id is not None and app.intent_id != intent_id:
                continue
            if version is not None and app.version != version:
                continue
            if application_status is not None and app.application_status != application_status:
                continue
            view = {
                "draft_id": None,
                "draft_status": None,
                "intent_id": app.intent_id,
                "version": app.version,
                "sale_id": app.sale_id,
                "tract_id": app.tract_id,
                "landowner_id": app.landowner_id,
                "logger_id": app.logger_id,
                "town_id": app.town_id,
                "application_status": app.application_status,
                "acres": app.acres,
                "planned_start_date": app.planned_start_date,
                "planned_end_date": app.planned_end_date,
                "waterbody_buffer_ft": app.waterbody_buffer_ft,
                "submitted_at": app.submitted_at,
                "estimated_volume_by_species": dict(app.estimated_volume_by_species)
                if app.estimated_volume_by_species
                else None,
                "created_at": app.created_at,
                "updated_at": app.updated_at,
                "is_current": app.version == max_by_intent.get(app.intent_id, app.version),
            }
            items.append(view)
        return {"items": items, "total": len(items)}

    @tool
    def list_intent_to_cut_decisions(
        self,
        decision_id: Optional[str] = None,
        decision_version: Optional[int] = None,
        intent_id: Optional[str] = None,
        intent_version: Optional[int] = None,
    ) -> dict:
        """Read every imported town decision version with conditions, validity dates and currentness.

        Args:
            decision_id: Optional decision ID filter.
            decision_version: Optional decision version filter.
            intent_id: Optional cited intent ID filter.
            intent_version: Optional cited intent version filter.

        Returns:
            An items array of decision versions, each with every wire field plus computed is_current, plus total.
        """
        max_by_id: Dict[str, int] = {}
        for decision in self.config.intent_decisions.values():
            held = max_by_id.get(decision.decision_id, 0)
            if decision.decision_version > held:
                max_by_id[decision.decision_id] = decision.decision_version
        items: List[dict] = []
        for decision in sorted(
            self.config.intent_decisions.values(),
            key=lambda d: (d.decision_id, d.decision_version),
        ):
            if decision_id is not None and decision.decision_id != decision_id:
                continue
            if decision_version is not None and decision.decision_version != decision_version:
                continue
            if intent_id is not None and decision.intent_id != intent_id:
                continue
            if intent_version is not None and decision.intent_version != intent_version:
                continue
            view = self._wire_decision(decision)
            view["is_current"] = decision.decision_version == max_by_id.get(decision.decision_id)
            items.append(view)
        return {"items": items, "total": len(items)}

    @tool
    def list_harvest_work_orders(
        self,
        work_order_id: Optional[str] = None,
        version: Optional[int] = None,
    ) -> dict:
        """Read every WO-2026-014 version with its cited authority, dates, status, currentness and derived authority.

        Args:
            work_order_id: Optional work-order ID filter.
            version: Optional work-order version filter.

        Returns:
            An items array of work-order versions, each with every wire field plus computed is_current, authority_current, authority_state (CURRENT, WITHDRAWN, STALE_AUTHORITY or SUPERSEDED_VERSION) and authority_reasons (INTENT_SUPERSEDED, DECISION_SUPERSEDED, DECISION_NOT_EFFECTIVE), plus total.
        """
        max_by_id: Dict[str, int] = {}
        for order in self.config.work_orders.values():
            held = max_by_id.get(order.work_order_id, 0)
            if order.version > held:
                max_by_id[order.work_order_id] = order.version
        items: List[dict] = []
        for order in sorted(
            self.config.work_orders.values(),
            key=lambda w: (w.work_order_id, w.version),
        ):
            if work_order_id is not None and order.work_order_id != work_order_id:
                continue
            if version is not None and order.version != version:
                continue
            is_current = order.version == max_by_id.get(order.work_order_id)
            authority_current, authority_state, authority_reasons = self._work_order_authority(
                order, is_current
            )
            view = self._wire_work_order(order)
            view["is_current"] = is_current
            view["authority_current"] = authority_current
            view["authority_state"] = authority_state
            view["authority_reasons"] = authority_reasons
            items.append(view)
        return {"items": items, "total": len(items)}

    @tool
    def list_production_reports(
        self,
        production_report_id: Optional[str] = None,
        report_version: Optional[int] = None,
        report_status: Optional[str] = None,
    ) -> dict:
        """Read every imported production-report version with reported loads, volume, weight and currentness.

        Args:
            production_report_id: Optional production-report ID filter.
            report_version: Optional report version filter.
            report_status: Optional SUBMITTED or VOID filter.

        Returns:
            An items array of report versions, each with every wire field plus computed is_current, plus total.
        """
        max_by_id: Dict[str, int] = {}
        for report in self.config.production_reports.values():
            held = max_by_id.get(report.production_report_id, 0)
            if report.report_version > held:
                max_by_id[report.production_report_id] = report.report_version
        items: List[dict] = []
        for report in sorted(
            self.config.production_reports.values(),
            key=lambda r: (r.production_report_id, r.report_version),
        ):
            if production_report_id is not None and report.production_report_id != production_report_id:
                continue
            if report_version is not None and report.report_version != report_version:
                continue
            if report_status is not None and report.report_status != report_status:
                continue
            view = self._wire_report(report)
            view["is_current"] = report.report_version == max_by_id.get(report.production_report_id)
            items.append(view)
        return {"items": items, "total": len(items)}

    @tool
    def list_settlement_statements(
        self,
        settlement_id: Optional[str] = None,
        settlement_version: Optional[int] = None,
        settlement_status: Optional[str] = None,
    ) -> dict:
        """Read every imported settlement version with settled loads, volume, weight, USD amounts and currentness.

        Args:
            settlement_id: Optional settlement ID filter.
            settlement_version: Optional settlement version filter.
            settlement_status: Optional ISSUED or VOID filter.

        Returns:
            An items array of settlement versions, each with every wire field plus computed is_current, plus total.
        """
        max_by_id: Dict[str, int] = {}
        for statement in self.config.settlements.values():
            held = max_by_id.get(statement.settlement_id, 0)
            if statement.settlement_version > held:
                max_by_id[statement.settlement_id] = statement.settlement_version
        items: List[dict] = []
        for statement in sorted(
            self.config.settlements.values(),
            key=lambda s: (s.settlement_id, s.settlement_version),
        ):
            if settlement_id is not None and statement.settlement_id != settlement_id:
                continue
            if settlement_version is not None and statement.settlement_version != settlement_version:
                continue
            if settlement_status is not None and statement.settlement_status != settlement_status:
                continue
            view = self._wire_settlement(statement)
            view["is_current"] = statement.settlement_version == max_by_id.get(statement.settlement_id)
            items.append(view)
        return {"items": items, "total": len(items)}

    def _authority_staleness(
        self,
        intent_id: Optional[str],
        intent_version: Optional[int],
        decision_id: str,
        decision_version: int,
        period_start: Optional[str],
        period_end: Optional[str],
    ) -> List[str]:
        """Reasons an earlier authority basis (intent version + decision) is no longer current evidence."""
        reasons: List[str] = []
        if intent_id is None or intent_version is None:
            return reasons
        intent_versions = [
            app.version for app in self.config.intent_applications.values() if app.intent_id == intent_id
        ]
        current_intent_version = max(intent_versions) if intent_versions else None
        if current_intent_version is not None and current_intent_version > intent_version:
            reasons.append("INTENT_SUPERSEDED")

        held_decision_versions = [
            decision.decision_version
            for decision in self.config.intent_decisions.values()
            if decision.decision_id == decision_id
        ]
        decision_superseded = bool(
            held_decision_versions and max(held_decision_versions) > decision_version
        )
        cited_intent = self.config.intent_applications.get(_idv(intent_id, intent_version))
        effective = None
        ambiguous = False
        if cited_intent is not None:
            effective, ambiguous = self._effective_decision(cited_intent)
        if ambiguous:
            decision_superseded = True
        elif effective is not None and effective.decision_id != decision_id:
            decision_superseded = True
        if decision_superseded:
            reasons.append("DECISION_SUPERSEDED")

        not_effective = False
        if not ambiguous:
            if effective is None:
                not_effective = True
            elif effective.decision not in ("APPROVED", "CONDITIONAL"):
                not_effective = True
            elif period_start is not None and period_end is not None:
                try:
                    if _parse_date(effective.valid_from) > _parse_date(period_start) or _parse_date(
                        effective.valid_through
                    ) < _parse_date(period_end):
                        not_effective = True
                except ValueError:
                    not_effective = True
        if not_effective:
            reasons.append("DECISION_NOT_EFFECTIVE")
        return reasons

    def _work_order_authority(self, order: HarvestWorkOrder, is_current: bool):
        """Compute (authority_current, authority_state, authority_reasons) for a work-order version."""
        if not is_current:
            return False, "SUPERSEDED_VERSION", []
        if order.work_order_status == "WITHDRAWN":
            return False, "WITHDRAWN", []
        reasons = self._authority_staleness(
            order.intent_id,
            order.intent_version,
            order.intent_decision_id,
            order.intent_decision_version,
            order.start_date,
            order.end_date,
        )
        if reasons:
            return False, "STALE_AUTHORITY", reasons
        return True, "CURRENT", []

    def _staleness(self, finding: ReconciliationFinding):
        reasons: List[str] = []
        versions = [
            s.settlement_version
            for s in self.config.settlements.values()
            if s.settlement_id == finding.settlement_id
        ]
        if versions and max(versions) > finding.settlement_version:
            reasons.append("SETTLEMENT_SUPERSEDED")
        compared_keys = [
            (row.production_report_id, row.report_version) for row in finding.compared_reports
        ]
        report_superseded = False
        for report_id, report_version in compared_keys:
            versions_held = [
                r.report_version
                for r in self.config.production_reports.values()
                if r.production_report_id == report_id
            ]
            if versions_held and max(versions_held) > report_version:
                report_superseded = True
                break
        if report_superseded:
            reasons.append("REPORT_SUPERSEDED")
        period_start = _parse_date(finding.period_start)
        period_end = _parse_date(finding.period_end)
        new_report = False
        for report in self._current_reports():
            if report.report_status != "SUBMITTED":
                continue
            if (report.production_report_id, report.report_version) in compared_keys:
                continue
            if (
                _parse_date(report.report_period_start) >= period_start
                and _parse_date(report.report_period_end) <= period_end
            ):
                new_report = True
                break
        if new_report:
            reasons.append("NEW_REPORT_IN_PERIOD")
        reasons.extend(
            self._authority_staleness(
                finding.intent_id,
                finding.intent_version,
                finding.authorizing_decision_id,
                finding.authorizing_decision_version,
                finding.period_start,
                finding.period_end,
            )
        )
        return (len(reasons) > 0), reasons

    @tool
    def list_reconciliation_findings(
        self,
        finding_id: Optional[str] = None,
        settlement_id: Optional[str] = None,
        settlement_version: Optional[int] = None,
    ) -> dict:
        """Read local reconciliation findings with computed staleness; stale findings stay visible but are not current evidence.

        Args:
            finding_id: Optional local finding ID filter.
            settlement_id: Optional settlement ID filter.
            settlement_version: Optional settlement version filter.

        Returns:
            An items array of findings with every stored field plus computed is_stale and stale_reasons (SETTLEMENT_SUPERSEDED, REPORT_SUPERSEDED, NEW_REPORT_IN_PERIOD, INTENT_SUPERSEDED, DECISION_SUPERSEDED, DECISION_NOT_EFFECTIVE), plus total.
        """
        items: List[dict] = []
        for key in sorted(self.config.reconciliation_findings.keys()):
            finding = self.config.reconciliation_findings[key]
            if finding_id is not None and finding.finding_id != finding_id:
                continue
            if settlement_id is not None and finding.settlement_id != settlement_id:
                continue
            if settlement_version is not None and finding.settlement_version != settlement_version:
                continue
            is_stale, reasons = self._staleness(finding)
            items.append(self._finding_view(finding, is_stale, reasons))
        return {"items": items, "total": len(items)}


TOOL_CLASS = ColdBrookForestry
