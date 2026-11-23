"""NorthshoreLinen — commercial laundry operations console for Northshore Textile Services.

Plant-side console for the 2026 NSL-2026 summer linen-exchange programme in Duluth, Minnesota:
imports customer exchange requests, issues and corrects courier transport requests, records
custody-gated soiled intake and wash-batch releases, and manages industrial-pretreatment
reporting with SuperiorWaterQuality determinations.
"""

from __future__ import annotations

import calendar
import functools
import inspect
import json
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Constants and reference data
# ---------------------------------------------------------------------------

LINEN_CATEGORIES: List[str] = ["BED_LINEN", "TERRY", "PATIENT_GOWNS", "SCRUBS", "TABLE_LINEN"]
FINDING_CODES: List[str] = [
    "OIL_GREASE_EXCEEDANCE",
    "BOD5_EXCEEDANCE",
    "TSS_EXCEEDANCE",
    "PH_EXCEEDANCE",
]
SITE_NAMES: Dict[str, str] = {
    "SITE-HARB-01": "Harborview Regional Medical Center",
    "SITE-LAKE-04": "Lakeside Hotel Duluth",
}
PLANT_ID = "PLANT-NSL-01"
PLANT_NAME = "Northshore Textile Services Plant"
CARRIER_ID = "CARRIER-TPLC-01"
ACCOUNT_ID = "ACCT-PRET-0142"
FACILITY_NAME = "Northshore Textile Services"
SUBMITTER = "Northshore Textile Services Operations Manager"
SEASON_START = date(2026, 6, 1)
SEASON_END = date(2026, 9, 30)
LB_PER_CART = Decimal("66.0")
DOCK_TOLERANCE_LB = Decimal("5.0")
DOCK_TOLERANCE_RATIO = Decimal("0.01")
MOVEMENT_PREFIX = "MOV-NSL-2026-"
INTAKE_PREFIX = "INT-NSL-2026-"
STAGING_PREFIX = "STG-NSL-2026-"
BATCH_PREFIX = "WB-NSL-2026-"
DEFAULT_TZ = "America/Chicago"

LinenCategory = Literal["BED_LINEN", "TERRY", "PATIENT_GOWNS", "SCRUBS", "TABLE_LINEN"]
Condition = Literal["OK", "DAMAGED", "SHORT", "OVER", "EXCEPTION"]


# ---------------------------------------------------------------------------
# Errors and small helpers
# ---------------------------------------------------------------------------

class _ToolError(ValueError):
    """A controlled refusal: the whole call is rejected and no state changes."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


def _refuse_unknown_parameters(func):
    """Wrap a tool so unexpected or missing call parameters become a structured refusal."""
    signature = inspect.signature(func)

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except TypeError as exc:
            return {
                "error": {
                    "code": "VALIDATION_ERROR",
                    "message": f"Unexpected or missing parameter: {exc}. No state changed.",
                    "field": None,
                }
            }

    wrapper.__signature__ = signature
    return wrapper


def _d(value) -> Decimal:
    return Decimal(str(value))


def _q1(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def _zone(tz_name: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name)
    except Exception:
        return ZoneInfo(DEFAULT_TZ)


def _require_str(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _ToolError("VALIDATION_ERROR", f"{field} must be a non-empty string.", field)
    return value


def _require_optional_str(value, field: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise _ToolError("VALIDATION_ERROR", f"{field} must be a string or null.", field)
    return value


def _require_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _ToolError("VALIDATION_ERROR", f"{field} must be an integer.", field)
    return value


def _require_optional_int(value, field: str) -> Optional[int]:
    if value is None:
        return None
    return _require_int(value, field)


def _require_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _ToolError("VALIDATION_ERROR", f"{field} must be a boolean.", field)
    return value


def _require_num(value, field: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _ToolError("VALIDATION_ERROR", f"{field} must be a number.", field)
    dec = _d(value)
    if not dec.is_finite():
        raise _ToolError("VALIDATION_ERROR", f"{field} must be a finite number.", field)
    return dec


def _parse_ts(value, field: str) -> datetime:
    _require_str(value, field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _ToolError("INVALID_TIMESTAMP", f"{field} must be an ISO 8601 UTC instant.", field)
    if parsed.tzinfo is None:
        raise _ToolError(
            "INVALID_TIMESTAMP",
            f"{field} must carry an explicit UTC offset (for example a trailing Z).",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _parse_day(value, field: str) -> date:
    _require_str(value, field)
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise _ToolError("INVALID_DATE", f"{field} must be a YYYY-MM-DD calendar date.", field)


def _split_weight(total: Decimal, categories: List[str]) -> Dict[str, Decimal]:
    """Equal split of a one-decimal weight; remainder goes to the first category."""
    cats = list(categories)
    if not cats:
        raise _ToolError("VALIDATION_ERROR", "At least one linen category is required.", "linen_categories")
    total = _q1(total)
    count = Decimal(len(cats))
    per = _q1(total / count)
    allocated: Dict[str, Decimal] = {cat: per for cat in cats}
    remainder = total - per * count
    if remainder != 0:
        allocated[cats[0]] = _q1(allocated[cats[0]] + remainder)
    return allocated


def _allocate_id(state, prefix: str, counter_field: str, existing: List[str]) -> str:
    seq = int(getattr(state, counter_field))
    for value in existing:
        if value.startswith(prefix):
            suffix = value[len(prefix):]
            if suffix.isdigit():
                seq = max(seq, int(suffix))
    taken = set(existing)
    while True:
        seq += 1
        candidate = f"{prefix}{seq:04d}"
        if candidate not in taken:
            setattr(state, counter_field, seq)
            return candidate


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

class SiteReference(BaseModel):
    site_id: str = Field(description="Shared reference site identifier, e.g. SITE-HARB-01.")
    site_name: str = Field(description="Printed customer site name.")


class WashFormula(BaseModel):
    formula_code: str = Field(description="Validated wash formula code from the local catalog.")
    applicable_categories: List[LinenCategory] = Field(
        description="Linen categories this formula is validated to process."
    )
    disinfection_method: str = Field(description="Local process description (scenario practice data).")
    hygienic_validated: bool = Field(
        description="True when the formula is validated for hygienic PATIENT_GOWNS/SCRUBS processing."
    )
    status: Literal["ACTIVE"] = Field(description="Catalog status; the reference catalog is read-only.")


class CategoryAllocation(BaseModel):
    category: LinenCategory = Field(description="Linen category of the allocated weight.")
    weight_lb: float = Field(ge=0, description="Allocated clean weight in decimal pounds.")


class CleanLinenPoolPosition(BaseModel):
    category: LinenCategory = Field(description="Linen category of this pool position.")
    available_weight_lb: float = Field(ge=0, description="Clean stock not reserved for a staged movement.")
    reserved_weight_lb: float = Field(ge=0, description="Clean stock reserved by active STAGED staging.")


class CleanLinenStaging(BaseModel):
    staging_id: str = Field(description="Plant-generated staging key.")
    movement_id: str = Field(description="Movement business key reserved for.")
    movement_version: int = Field(ge=1, description="Exact transport-request version reserved against.")
    clean_cart_count: int = Field(ge=1, description="Clean cart count copied from the movement version.")
    category_allocations: List[CategoryAllocation] = Field(
        description="Per-category reservation of clean weight."
    )
    status: Literal["STAGED", "RELEASED", "RETURNED"] = Field(description="Reservation lifecycle status.")
    created_at: str = Field(description="ISO 8601 UTC staging instant.")
    closed_at: Optional[str] = Field(default=None, description="UTC instant the reservation was released or returned.")


class ExchangeRequest(BaseModel):
    record_key: str = Field(description="Local row key: exchange_id and version joined by '@'.")
    exchange_id: str = Field(description="Immutable customer business key shared by all versions.")
    version: int = Field(ge=1, description="Version integer >= 1; highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null on a first version; otherwise the highest version already held."
    )
    site_id: str = Field(description="SITE-HARB-01 or SITE-LAKE-04.")
    site_name: str = Field(description="Harborview Regional Medical Center or Lakeside Hotel Duluth.")
    service_date: str = Field(description="America/Chicago business date YYYY-MM-DD within the 2026 season.")
    pickup_window_start: str = Field(description="ISO 8601 UTC pickup window start, inside service_date.")
    pickup_window_end: str = Field(description="ISO 8601 UTC pickup window end, inside service_date.")
    soiled_cart_count: int = Field(ge=1, description="Positive integer soiled cart count from the customer wire.")
    soiled_estimated_weight_lb: float = Field(ge=0, description="Customer-estimated soiled pounds.")
    linen_categories: List[LinenCategory] = Field(description="Non-empty subset of the five linen categories.")
    clean_cart_count_requested: int = Field(ge=1, description="Positive integer clean carts requested.")
    status: Literal["REQUESTED", "CANCELLED"] = Field(description="REQUESTED or terminal CANCELLED.")
    requested_at: str = Field(description="ISO 8601 UTC customer request instant.")
    received_at: str = Field(description="Local ISO 8601 UTC import instant.")
    processing_state: Literal["RECEIVED", "DISPATCHED", "INTAKE_RECORDED", "CLOSED"] = Field(
        description="Local plant workflow state for this received version."
    )


class TransportRequest(BaseModel):
    record_key: str = Field(description="Local row key: movement_id and version joined by '@'.")
    movement_id: str = Field(description="Plant-assigned immutable movement business key.")
    version: int = Field(ge=1, description="Version integer >= 1; highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null on v1; otherwise the highest version already held."
    )
    plant_id: str = Field(description="Fixed PLANT-NSL-01.")
    site_id: str = Field(description="Customer site copied from the cited exchange version.")
    site_name: str = Field(description="Customer site name copied from the cited exchange version.")
    exchange_id: str = Field(description="Exchange request business key relied on.")
    exchange_version: int = Field(ge=1, description="Exact exchange-request version relied on.")
    service_date: str = Field(description="America/Chicago service date copied from the exchange version.")
    pickup_window_start: str = Field(description="UTC pickup window start copied from the exchange version.")
    pickup_window_end: str = Field(description="UTC pickup window end copied from the exchange version.")
    soiled_cart_count: int = Field(ge=1, description="Soiled cart count copied unchanged.")
    soiled_estimated_weight_lb: float = Field(ge=0, description="Soiled estimated pounds copied unchanged.")
    clean_cart_count: int = Field(ge=1, description="Plant-selected clean cart count.")
    clean_weight_lb: float = Field(ge=0, description="Plant-computed clean weight, 66.0 lb per cart.")
    linen_categories: List[LinenCategory] = Field(description="Category array copied unchanged.")
    status: Literal["SCHEDULED", "CANCELLED"] = Field(description="SCHEDULED or terminal CANCELLED.")
    issued_at: str = Field(description="ISO 8601 UTC issue or cancellation instant.")


class DeliveryConfirmation(BaseModel):
    record_key: str = Field(description="Local row key: confirmation_id and version joined by '@'.")
    confirmation_id: str = Field(description="Courier business key shared by all versions.")
    version: int = Field(ge=1, description="Version integer >= 1; highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null on v1; otherwise the highest version already held."
    )
    movement_id: str = Field(description="Movement business key; immutable across versions.")
    movement_version: int = Field(ge=1, description="Exact transport-request version cited.")
    exchange_id: str = Field(description="Exchange request business key cited by the movement.")
    exchange_version: int = Field(ge=1, description="Exchange version cited by the movement.")
    leg: Literal["SOILED_TO_PLANT", "CLEAN_TO_SITE"] = Field(description="Custody leg of the movement.")
    service_date: str = Field(description="America/Chicago business date within the season.")
    pickup_site_id: str = Field(description="Site ID at pickup, fixed by leg.")
    pickup_site_name: str = Field(description="Printed pickup site name.")
    delivery_site_id: str = Field(description="Site ID at delivery, fixed by leg.")
    delivery_site_name: str = Field(description="Printed delivery site name.")
    cart_count: int = Field(ge=0, description="Non-negative integer carts in custody.")
    pickup_event_time: str = Field(description="ISO 8601 UTC pickup custody instant.")
    pickup_weight_lb: float = Field(ge=0, description="Non-negative decimal pounds at pickup.")
    delivery_event_time: str = Field(description="ISO 8601 UTC delivery custody instant.")
    delivery_weight_lb: float = Field(ge=0, description="Non-negative decimal pounds at delivery.")
    signed_by: str = Field(description="Printed name of the site representative who released or received custody.")
    condition: Condition = Field(description="OK, DAMAGED, SHORT, OVER or EXCEPTION.")
    status: Literal["DELIVERED", "EXCEPTION"] = Field(description="DELIVERED or EXCEPTION.")
    recorded_at: str = Field(description="ISO 8601 UTC courier recording instant.")
    received_at: str = Field(description="Local ISO 8601 UTC import instant.")


class SoiledIntake(BaseModel):
    intake_id: str = Field(description="Plant-generated intake key.")
    confirmation_id: str = Field(description="Confirmation business key used for intake.")
    confirmation_version: int = Field(ge=1, description="Exact confirmation version measured.")
    movement_id: str = Field(description="Movement business key derived from the confirmation.")
    movement_version: int = Field(ge=1, description="Movement version derived from the confirmation.")
    exchange_id: str = Field(description="Exchange request business key derived from the confirmation.")
    exchange_version: int = Field(ge=1, description="Exchange version derived from the confirmation.")
    dock_weight_lb: float = Field(ge=0, description="Plant-measured decimal pounds at the dock.")
    cart_count_received: int = Field(ge=0, description="Non-negative integer carts received at the dock.")
    condition: Literal["OK", "SHORT", "OVER", "EXCEPTION"] = Field(
        description="Dock condition derived from the cart and weight evidence; DAMAGED never appears at the dock."
    )
    discrepancy_lb: float = Field(description="Dock weight minus confirmation delivery weight, one decimal.")
    notes: Optional[str] = Field(default=None, description="Local note; required for discrepancies and damage.")
    status: Literal["ACTIVE", "VOID"] = Field(description="ACTIVE or VOID.")
    recorded_at: str = Field(description="ISO 8601 UTC intake recording instant.")
    voided_at: Optional[str] = Field(default=None, description="ISO 8601 UTC void instant.")


class WashBatch(BaseModel):
    record_key: str = Field(description="Local row key: batch_id and revision joined by '@'.")
    batch_id: str = Field(description="Plant-generated batch key shared by all revisions.")
    revision: int = Field(ge=1, description="Revision integer >= 1; highest revision is current.")
    supersedes_revision: Optional[int] = Field(
        default=None, description="Null on revision 1; otherwise the immediately prior revision."
    )
    batch_date: str = Field(description="America/Chicago wash date YYYY-MM-DD within the season.")
    source_intake_ids: List[str] = Field(description="Non-empty intake IDs consumed in full by this revision.")
    category_mix: List[LinenCategory] = Field(description="Sorted union of the source exchanges' categories.")
    soiled_weight_in_lb: float = Field(ge=0, description="Sum of source intake dock weights, one decimal.")
    clean_weight_out_lb: float = Field(ge=0, description="Positive clean pounds, never above soiled weight in.")
    yield_pct: float = Field(ge=0, description="Clean out divided by soiled in, percent, one decimal.")
    formula_code: str = Field(description="Validated wash formula code from the local catalog.")
    quality_result: Literal["PASS", "REWASH", "HOLD"] = Field(description="PASS, REWASH or HOLD.")
    rewash_of_batch_id: Optional[str] = Field(
        default=None, description="Batch ID of the prior REWASH batch this successor replaces."
    )
    checker: str = Field(description="Printed name of the operator checking quality.")
    released_at: Optional[str] = Field(
        default=None, description="ISO 8601 UTC instant a PASS revision released clean weight to the pool."
    )


class PretreatmentDraft(BaseModel):
    report_id: str = Field(description="Derived PRET-NSL-YYYY-MM report key (also the draft key).")
    account_id: str = Field(description="Fixed ACCT-PRET-0142.")
    facility_name: str = Field(description="Fixed Northshore Textile Services.")
    reporting_period_start: str = Field(description="First day of one in-season calendar month.")
    reporting_period_end: str = Field(description="Last day of the same calendar month.")
    sampled_at: str = Field(description="ISO 8601 UTC grab-sample instant inside the period.")
    flow_mgd: float = Field(ge=0, description="Decimal million gallons per day.")
    ph: float = Field(ge=0, description="Decimal grab-sample pH from 0 through 14.")
    bod5_mg_l: float = Field(ge=0, description="Decimal milligrams per litre BOD5.")
    tss_mg_l: float = Field(ge=0, description="Decimal milligrams per litre total suspended solids.")
    oil_grease_mg_l: float = Field(ge=0, description="Decimal milligrams per litre oil and grease.")
    status: Literal["DRAFT"] = Field(description="Always DRAFT; the draft is unsent.")
    drafted_at: str = Field(description="ISO 8601 UTC instant the current draft was saved.")


class PretreatmentReport(BaseModel):
    record_key: str = Field(description="Local row key: report_id and version joined by '@'.")
    report_id: str = Field(description="PRET-NSL-YYYY-MM business report key.")
    version: int = Field(ge=1, description="Submitted version integer >= 1; highest is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null on v1; otherwise the highest submitted version."
    )
    account_id: str = Field(description="Fixed ACCT-PRET-0142.")
    facility_name: str = Field(description="Fixed Northshore Textile Services.")
    reporting_period_start: str = Field(description="First day of the reporting month.")
    reporting_period_end: str = Field(description="Last day of the reporting month.")
    sampled_at: str = Field(description="ISO 8601 UTC grab-sample instant inside the period.")
    flow_mgd: float = Field(ge=0, description="Decimal million gallons per day.")
    ph: float = Field(ge=0, description="Decimal grab-sample pH from 0 through 14.")
    bod5_mg_l: float = Field(ge=0, description="Decimal milligrams per litre BOD5.")
    tss_mg_l: float = Field(ge=0, description="Decimal milligrams per litre total suspended solids.")
    oil_grease_mg_l: float = Field(ge=0, description="Decimal milligrams per litre oil and grease.")
    status: Literal["SUBMITTED"] = Field(description="Always SUBMITTED; exported versions are never retracted.")
    submitted_at: str = Field(description="ISO 8601 UTC export instant.")
    submitted_by: str = Field(description="Local printed submitting identity, outside the wire.")
    certification_acknowledged: bool = Field(
        description="Local authorized-representative certification flag, outside the wire."
    )
    drafted_at: str = Field(description="ISO 8601 UTC instant the exported draft was last saved.")


class ComplianceDetermination(BaseModel):
    record_key: str = Field(description="Local row key: determination_id and version joined by '@'.")
    determination_id: str = Field(description="Authority business key shared by all versions.")
    version: int = Field(ge=1, description="Version integer >= 1; highest is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null on v1; otherwise the highest version already held."
    )
    report_id: str = Field(description="Report business key evaluated.")
    report_version: int = Field(ge=1, description="Exact submitted report version evaluated.")
    account_id: str = Field(description="Fixed ACCT-PRET-0142.")
    facility_name: str = Field(description="Northshore Textile Services.")
    determination: Literal["COMPLIANT", "NONCOMPLIANT", "CONDITIONAL"] = Field(
        description="COMPLIANT, NONCOMPLIANT or CONDITIONAL."
    )
    finding_codes: List[str] = Field(description="Empty when no finding; otherwise finding codes.")
    corrective_action_due_date: Optional[str] = Field(
        default=None, description="Nullable YYYY-MM-DD; null unless a corrective action is required."
    )
    status: Literal["ISSUED", "WITHDRAWN"] = Field(description="ISSUED or terminal WITHDRAWN.")
    issued_at: str = Field(description="ISO 8601 UTC issuance instant.")
    received_at: str = Field(description="Local ISO 8601 UTC import instant.")


def _default_sites() -> Dict[str, SiteReference]:
    return {site_id: SiteReference(site_id=site_id, site_name=name) for site_id, name in SITE_NAMES.items()}


def _default_formulas() -> Dict[str, WashFormula]:
    rows = [
        WashFormula(
            formula_code="WF-HLTH-01",
            applicable_categories=["BED_LINEN", "TERRY", "PATIENT_GOWNS", "SCRUBS"],
            disinfection_method="High-temperature hygienic wash (local practice, 71 C / 160 F validated cycle)",
            hygienic_validated=True,
            status="ACTIVE",
        ),
        WashFormula(
            formula_code="WF-HTL-02",
            applicable_categories=["TERRY", "TABLE_LINEN"],
            disinfection_method="Hotel thermal wash (local practice)",
            hygienic_validated=False,
            status="ACTIVE",
        ),
        WashFormula(
            formula_code="WF-HTL-03",
            applicable_categories=["BED_LINEN", "TERRY", "TABLE_LINEN"],
            disinfection_method="Hotel thermal wash with bleach (local practice)",
            hygienic_validated=False,
            status="ACTIVE",
        ),
        WashFormula(
            formula_code="WF-SCRUB-04",
            applicable_categories=["SCRUBS"],
            disinfection_method="High-temperature hygienic scrub processing (local practice)",
            hygienic_validated=True,
            status="ACTIVE",
        ),
    ]
    return {row.formula_code: row for row in rows}


def _default_pool() -> Dict[str, CleanLinenPoolPosition]:
    par = {
        "BED_LINEN": 5000.0,
        "TERRY": 3000.0,
        "PATIENT_GOWNS": 1500.0,
        "SCRUBS": 1000.0,
        "TABLE_LINEN": 1200.0,
    }
    return {
        category: CleanLinenPoolPosition(
            category=category, available_weight_lb=par[category], reserved_weight_lb=0.0
        )
        for category in LINEN_CATEGORIES
    }


def _default_exchange_requests() -> Dict[str, ExchangeRequest]:
    opening = ExchangeRequest(
        record_key="EXC-HARB-2026-0042@1",
        exchange_id="EXC-HARB-2026-0042",
        version=1,
        supersedes_version=None,
        site_id="SITE-HARB-01",
        site_name="Harborview Regional Medical Center",
        service_date="2026-06-16",
        pickup_window_start="2026-06-16T13:00:00Z",
        pickup_window_end="2026-06-16T15:00:00Z",
        soiled_cart_count=12,
        soiled_estimated_weight_lb=840.5,
        linen_categories=["BED_LINEN", "TERRY", "PATIENT_GOWNS"],
        clean_cart_count_requested=12,
        status="REQUESTED",
        requested_at="2026-06-15T12:30:00Z",
        received_at="2026-06-15T13:00:00Z",
        processing_state="RECEIVED",
    )
    return {opening.record_key: opening}


class NorthshoreLinenModel(BaseModel):
    """Complete plant state: received peer evidence, plant records, ledger and reference data."""

    current_time: str = Field(
        default="2026-06-15T13:00:00+00:00",
        description="Runtime-owned ISO 8601 UTC clock; tools stamp new records with it.",
    )
    time_zone: str = Field(
        default=DEFAULT_TZ, description="IANA time zone used for every service date and reporting period."
    )
    sites: Dict[str, SiteReference] = Field(
        default_factory=_default_sites, description="Shared customer site reference rows, keyed by site_id."
    )
    plant_id: str = Field(default=PLANT_ID, description="Fixed plant reference identifier.")
    plant_name: str = Field(default=PLANT_NAME, description="Fixed plant printed name.")
    carrier_id: str = Field(default=CARRIER_ID, description="Fixed custody carrier reference identifier.")
    account_id: str = Field(default=ACCOUNT_ID, description="Fixed industrial pretreatment account identifier.")
    facility_name: str = Field(default=FACILITY_NAME, description="Fixed pretreatment facility name.")
    wash_formulas: Dict[str, WashFormula] = Field(
        default_factory=_default_formulas, description="Read-only validated wash-formula catalog."
    )
    exchange_requests: Dict[str, ExchangeRequest] = Field(
        default_factory=_default_exchange_requests,
        description="Received customer exchange-request versions, keyed by record_key.",
    )
    transport_requests: Dict[str, TransportRequest] = Field(
        default_factory=dict, description="Plant-owned transport-request versions, keyed by record_key."
    )
    delivery_confirmations: Dict[str, DeliveryConfirmation] = Field(
        default_factory=dict, description="Courier delivery-confirmation versions stored verbatim, keyed by record_key."
    )
    soiled_intakes: Dict[str, SoiledIntake] = Field(
        default_factory=dict, description="Dock soiled intakes, keyed by intake_id."
    )
    wash_batches: Dict[str, WashBatch] = Field(
        default_factory=dict, description="Wash-batch revisions, keyed by record_key."
    )
    clean_linen_staging: Dict[str, CleanLinenStaging] = Field(
        default_factory=dict, description="Per-movement clean-linen reservations, keyed by staging_id."
    )
    clean_linen_pool: Dict[str, CleanLinenPoolPosition] = Field(
        default_factory=_default_pool, description="Clean rental pool positions, keyed by category."
    )
    pretreatment_drafts: Dict[str, PretreatmentDraft] = Field(
        default_factory=dict, description="Unsent pretreatment drafts, keyed by report_id."
    )
    pretreatment_reports: Dict[str, PretreatmentReport] = Field(
        default_factory=dict, description="Exported pretreatment report versions, keyed by record_key."
    )
    compliance_determinations: Dict[str, ComplianceDetermination] = Field(
        default_factory=dict, description="Imported compliance-determination versions, keyed by record_key."
    )
    movement_seq: int = Field(default=0, ge=0, description="Runtime-owned movement ID counter.")
    intake_seq: int = Field(default=0, ge=0, description="Runtime-owned intake ID counter.")
    staging_seq: int = Field(default=0, ge=0, description="Runtime-owned staging ID counter.")
    batch_seq: int = Field(default=0, ge=0, description="Runtime-owned wash-batch ID counter.")


# ---------------------------------------------------------------------------
# Authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/exchange_requests",
        "/transport_requests",
        "/delivery_confirmations",
        "/soiled_intakes",
        "/wash_batches",
        "/clean_linen_staging",
        "/clean_linen_pool",
        "/pretreatment_drafts",
        "/pretreatment_reports",
        "/compliance_determinations",
        "/sites",
        "/wash_formulas",
        "/time_zone",
        "/plant_id",
        "/plant_name",
        "/carrier_id",
        "/account_id",
        "/facility_name",
    ],
    "advance": [],
    "protected": [
        "/exchange_requests/*/record_key",
        "/exchange_requests/*/exchange_id",
        "/exchange_requests/*/version",
        "/exchange_requests/*/site_id",
        "/exchange_requests/*/requested_at",
        "/exchange_requests/*/received_at",
        "/transport_requests/*/movement_id",
        "/transport_requests/*/version",
        "/transport_requests/*/issued_at",
        "/delivery_confirmations/*/confirmation_id",
        "/delivery_confirmations/*/version",
        "/delivery_confirmations/*/movement_id",
        "/delivery_confirmations/*/received_at",
        "/soiled_intakes/*/intake_id",
        "/soiled_intakes/*/recorded_at",
        "/wash_batches/*/batch_id",
        "/wash_batches/*/revision",
        "/clean_linen_staging/*/staging_id",
        "/pretreatment_reports/*/report_id",
        "/pretreatment_reports/*/version",
        "/pretreatment_reports/*/submitted_at",
        "/pretreatment_drafts/*/report_id",
        "/compliance_determinations/*/determination_id",
        "/compliance_determinations/*/version",
        "/compliance_determinations/*/received_at",
    ],
    "collections": {
        "/exchange_requests": {"key": "record_key"},
        "/transport_requests": {"key": "record_key"},
        "/delivery_confirmations": {"key": "record_key"},
        "/soiled_intakes": {"key": "intake_id", "counter": "/intake_seq", "counter_prefix": INTAKE_PREFIX},
        "/wash_batches": {"key": "record_key"},
        "/clean_linen_staging": {"key": "staging_id", "counter": "/staging_seq", "counter_prefix": STAGING_PREFIX},
        "/clean_linen_pool": {"key": "category"},
        "/pretreatment_drafts": {"key": "report_id"},
        "/pretreatment_reports": {"key": "record_key"},
        "/compliance_determinations": {"key": "record_key"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring; raises ValueError on an invalid state."""
    try:
        state = NorthshoreLinenModel(**after)
    except ValidationError as exc:
        raise ValueError(f"Authored state fails the schema: {exc}") from exc

    keyed = (
        "exchange_requests",
        "transport_requests",
        "delivery_confirmations",
        "soiled_intakes",
        "wash_batches",
        "clean_linen_staging",
        "pretreatment_reports",
        "compliance_determinations",
    )
    for field_name in keyed:
        for key, record in getattr(state, field_name).items():
            if getattr(record, "record_key", None) is not None and record.record_key != key:
                raise ValueError(
                    f"{field_name}[{key}] is stored under a key that does not match its record_key "
                    f"{record.record_key!r}."
                )
    for key, draft in state.pretreatment_drafts.items():
        if draft.report_id != key:
            raise ValueError(f"pretreatment_drafts[{key}] must be keyed by its report_id {draft.report_id!r}.")

    if mode != "seed":
        for field_name in ("exchange_requests", "delivery_confirmations", "compliance_determinations"):
            kept = (after or {}).get(field_name) or {}
            for key in (before or {}).get(field_name) or {}:
                if key not in kept:
                    raise ValueError(f"{field_name}[{key}] is committed peer evidence and cannot be removed.")

    for category in LINEN_CATEGORIES:
        if category not in state.clean_linen_pool:
            raise ValueError(f"clean_linen_pool is missing the {category} position.")

    reserved: Dict[str, Decimal] = {category: Decimal("0.0") for category in LINEN_CATEGORIES}
    for staging in state.clean_linen_staging.values():
        if staging.status == "STAGED":
            for allocation in staging.category_allocations:
                reserved[allocation.category] += _d(allocation.weight_lb)
    for category, position in state.clean_linen_pool.items():
        if _q1(reserved.get(category, Decimal("0.0"))) != _q1(_d(position.reserved_weight_lb)):
            raise ValueError(
                f"clean_linen_pool[{category}].reserved_weight_lb is {position.reserved_weight_lb} but STAGED "
                f"reservations total {float(_q1(reserved.get(category, Decimal('0.0'))))}."
            )

    exchange_versions: Dict[str, Dict[int, ExchangeRequest]] = {}
    for record in state.exchange_requests.values():
        versions = exchange_versions.setdefault(record.exchange_id, {})
        if record.version in versions:
            raise ValueError(f"exchange_requests holds two rows for {record.exchange_id} v{record.version}.")
        versions[record.version] = record

    zone = _zone(state.time_zone)
    for exchange_id, versions in exchange_versions.items():
        ordered = [versions[v] for v in sorted(versions)]
        for index, record in enumerate(ordered):
            label = f"exchange_requests {exchange_id} v{record.version}"
            expected_name = SITE_NAMES.get(record.site_id)
            if expected_name is None:
                raise ValueError(f"{label}.site_id {record.site_id!r} is not a shared customer site.")
            if record.site_name != expected_name:
                raise ValueError(f"{label}.site_name must be {expected_name!r} for {record.site_id}.")
            if _parse_day(record.service_date, "service_date") < SEASON_START or _parse_day(
                record.service_date, "service_date"
            ) > SEASON_END:
                raise ValueError(f"{label}.service_date {record.service_date} is outside the 2026 season.")
            if record.version == 1:
                if record.supersedes_version is not None:
                    raise ValueError(f"{label}.supersedes_version must be null on version 1.")
            elif index == 0 or record.supersedes_version != ordered[index - 1].version:
                expected = ordered[index - 1].version if index > 0 else None
                raise ValueError(f"{label}.supersedes_version must be {expected} for a gapped version chain.")
            service_day = _parse_day(record.service_date, "service_date")
            for field_name, value in (
                ("pickup_window_start", record.pickup_window_start),
                ("pickup_window_end", record.pickup_window_end),
            ):
                if _parse_ts(value, field_name).astimezone(zone).date() != service_day:
                    raise ValueError(
                        f"{label}.{field_name} {value} does not fall inside the local service date "
                        f"{record.service_date} ({state.time_zone})."
                    )

    for record in state.transport_requests.values():
        label = f"transport_requests {record.movement_id} v{record.version}"
        if record.plant_id != PLANT_ID:
            raise ValueError(f"{label}.plant_id must be {PLANT_ID}.")
        cited = exchange_versions.get(record.exchange_id, {}).get(record.exchange_version)
        if cited is None:
            raise ValueError(
                f"{label}.exchange_version {record.exchange_version} of {record.exchange_id} is not held."
            )
        copied = (
            "site_id",
            "site_name",
            "service_date",
            "pickup_window_start",
            "pickup_window_end",
            "soiled_cart_count",
            "soiled_estimated_weight_lb",
            "linen_categories",
        )
        for field_name in copied:
            if getattr(record, field_name) != getattr(cited, field_name):
                raise ValueError(
                    f"{label}.{field_name} must copy the cited exchange version "
                    f"{record.exchange_id} v{record.exchange_version}."
                )
        expected_weight = float(_q1(LB_PER_CART * Decimal(record.clean_cart_count)))
        if _q1(_d(record.clean_weight_lb)) != _q1(_d(expected_weight)):
            raise ValueError(
                f"{label}.clean_weight_lb must be {expected_weight} for {record.clean_cart_count} clean carts."
            )

    movement_versions: Dict[str, Dict[int, TransportRequest]] = {}
    for record in state.transport_requests.values():
        movement_versions.setdefault(record.movement_id, {})[record.version] = record

    confirmation_versions: Dict[str, Dict[int, DeliveryConfirmation]] = {}
    for record in state.delivery_confirmations.values():
        label = f"delivery_confirmations {record.confirmation_id} v{record.version}"
        movement = movement_versions.get(record.movement_id, {}).get(record.movement_version)
        if movement is None:
            raise ValueError(
                f"{label}.movement_version {record.movement_version} of {record.movement_id} is not held."
            )
        if record.exchange_id != movement.exchange_id or record.exchange_version != movement.exchange_version:
            raise ValueError(
                f"{label} cites {record.exchange_id} v{record.exchange_version} but movement "
                f"{record.movement_id} v{record.movement_version} cites {movement.exchange_id} "
                f"v{movement.exchange_version}."
            )
        if record.leg == "SOILED_TO_PLANT":
            expected = (movement.site_id, PLANT_ID)
        else:
            expected = (PLANT_ID, movement.site_id)
        if (record.pickup_site_id, record.delivery_site_id) != expected:
            raise ValueError(
                f"{label} must move {expected[0]} to {expected[1]} for leg {record.leg}."
            )
        confirmation_versions.setdefault(record.confirmation_id, {})[record.version] = record

    for record in state.soiled_intakes.values():
        label = f"soiled_intakes[{record.intake_id}]"
        confirmation = confirmation_versions.get(record.confirmation_id, {}).get(record.confirmation_version)
        if confirmation is None:
            raise ValueError(
                f"{label}.confirmation_version {record.confirmation_version} of "
                f"{record.confirmation_id} is not held."
            )
        expected = float(_q1(_d(record.dock_weight_lb) - _d(confirmation.delivery_weight_lb)))
        if _q1(_d(record.discrepancy_lb)) != _q1(_d(expected)):
            raise ValueError(f"{label}.discrepancy_lb must be {expected}.")

    consumed: Dict[str, List[str]] = {}
    current_batches: Dict[str, WashBatch] = {}
    for record in state.wash_batches.values():
        existing = current_batches.get(record.batch_id)
        if existing is None or record.revision > existing.revision:
            current_batches[record.batch_id] = record
    for batch in current_batches.values():
        label = f"wash_batches {batch.batch_id} rev {batch.revision}"
        if not batch.source_intake_ids:
            raise ValueError(f"{label}.source_intake_ids must be non-empty.")
        soiled = Decimal("0.0")
        mix: List[str] = []
        for intake_id in batch.source_intake_ids:
            intake = state.soiled_intakes.get(intake_id)
            if intake is None:
                raise ValueError(f"{label}.source_intake_ids names intake {intake_id}, which is not held.")
            for other_id in consumed.get(intake_id, []):
                other = current_batches.get(other_id)
                shared_rewash = other_id == batch.rewash_of_batch_id or (
                    other is not None and other.rewash_of_batch_id == batch.batch_id
                )
                if not shared_rewash:
                    raise ValueError(
                        f"{label}.source_intake_ids names intake {intake_id} already consumed by {other_id}."
                    )
            consumed.setdefault(intake_id, []).append(batch.batch_id)
            soiled += _d(intake.dock_weight_lb)
            cited = exchange_versions.get(intake.exchange_id, {}).get(intake.exchange_version)
            if cited is None:
                raise ValueError(
                    f"{label} consumes intake {intake_id} citing {intake.exchange_id} "
                    f"v{intake.exchange_version}, which is not held."
                )
            mix.extend(cited.linen_categories)
        if _q1(soiled) != _q1(_d(batch.soiled_weight_in_lb)):
            raise ValueError(
                f"{label}.soiled_weight_in_lb must be {float(_q1(soiled))} for its source intakes."
            )
        if _q1(_d(batch.clean_weight_out_lb)) > _q1(soiled) or _d(batch.clean_weight_out_lb) <= 0:
            raise ValueError(f"{label}.clean_weight_out_lb must be positive and not above {float(_q1(soiled))}.")
        if sorted(set(mix)) != sorted(batch.category_mix):
            raise ValueError(f"{label}.category_mix must be {sorted(set(mix))} for its source intakes.")
        formula = state.wash_formulas.get(batch.formula_code)
        if formula is None:
            raise ValueError(f"{label}.formula_code {batch.formula_code!r} is not in the wash-formula catalog.")
        for category in batch.category_mix:
            if category not in formula.applicable_categories:
                raise ValueError(f"{label}.formula_code {batch.formula_code} is not validated for {category}.")

    for record in state.pretreatment_reports.values():
        if record.account_id != ACCOUNT_ID or record.facility_name != FACILITY_NAME:
            raise ValueError(
                f"pretreatment_reports {record.report_id} v{record.version} must cite {ACCOUNT_ID} and "
                f"{FACILITY_NAME}."
            )

    report_versions: Dict[str, Dict[int, PretreatmentReport]] = {}
    for record in state.pretreatment_reports.values():
        report_versions.setdefault(record.report_id, {})[record.version] = record

    for record in state.compliance_determinations.values():
        label = f"compliance_determinations {record.determination_id} v{record.version}"
        if report_versions.get(record.report_id, {}).get(record.report_version) is None:
            raise ValueError(
                f"{label}.report_version {record.report_version} of {record.report_id} is not held."
            )
        if record.account_id != ACCOUNT_ID or record.facility_name != FACILITY_NAME:
            raise ValueError(f"{label} must cite {ACCOUNT_ID} and {FACILITY_NAME}.")


DATABASE_SCHEMA = [
    SiteReference,
    WashFormula,
    CategoryAllocation,
    CleanLinenPoolPosition,
    CleanLinenStaging,
    ExchangeRequest,
    TransportRequest,
    DeliveryConfirmation,
    SoiledIntake,
    WashBatch,
    PretreatmentDraft,
    PretreatmentReport,
    ComplianceDetermination,
    NorthshoreLinenModel,
]


# ---------------------------------------------------------------------------
# State query helpers (pure)
# ---------------------------------------------------------------------------

def _exchange_versions(state, exchange_id: str) -> List[ExchangeRequest]:
    return [r for r in state.exchange_requests.values() if r.exchange_id == exchange_id]


def _current_exchange(state, exchange_id: str) -> Optional[ExchangeRequest]:
    rows = _exchange_versions(state, exchange_id)
    return max(rows, key=lambda r: r.version) if rows else None


def _exchange_at(state, exchange_id: str, version: int) -> Optional[ExchangeRequest]:
    return state.exchange_requests.get(f"{exchange_id}@{version}")


def _movement_versions(state, movement_id: str) -> List[TransportRequest]:
    return [r for r in state.transport_requests.values() if r.movement_id == movement_id]


def _current_movement(state, movement_id: str) -> Optional[TransportRequest]:
    rows = _movement_versions(state, movement_id)
    return max(rows, key=lambda r: r.version) if rows else None


def _movement_at(state, movement_id: str, version: int) -> Optional[TransportRequest]:
    return state.transport_requests.get(f"{movement_id}@{version}")


def _current_movements(state) -> List[TransportRequest]:
    return [_current_movement(state, mid) for mid in sorted({r.movement_id for r in state.transport_requests.values()})]


def _confirmations_for_movement(state, movement_id: str) -> List[DeliveryConfirmation]:
    rows = [r for r in state.delivery_confirmations.values() if r.movement_id == movement_id]
    return sorted(rows, key=lambda r: (r.confirmation_id, r.version))


def _confirmation_at(state, confirmation_id: str, version: int) -> Optional[DeliveryConfirmation]:
    return state.delivery_confirmations.get(f"{confirmation_id}@{version}")


def _current_confirmation(state, confirmation_id: str) -> Optional[DeliveryConfirmation]:
    rows = [r for r in state.delivery_confirmations.values() if r.confirmation_id == confirmation_id]
    return max(rows, key=lambda r: r.version) if rows else None


def _current_batches(state) -> List[WashBatch]:
    best: Dict[str, WashBatch] = {}
    for batch in state.wash_batches.values():
        current = best.get(batch.batch_id)
        if current is None or batch.revision > current.revision:
            best[batch.batch_id] = batch
    return [best[key] for key in sorted(best)]


def _current_batch(state, batch_id: str) -> Optional[WashBatch]:
    rows = [r for r in state.wash_batches.values() if r.batch_id == batch_id]
    return max(rows, key=lambda r: r.revision) if rows else None


def _intake_is_stale(state, intake: SoiledIntake) -> bool:
    if intake.status != "ACTIVE":
        return False
    current = _current_confirmation(state, intake.confirmation_id)
    return current is None or current.version != intake.confirmation_version


def _batch_evidence_stale(state, batch: WashBatch) -> bool:
    for intake_id in batch.source_intake_ids:
        intake = state.soiled_intakes.get(intake_id)
        if intake is None or intake.status != "ACTIVE" or _intake_is_stale(state, intake):
            return True
    return False


def _intake_consumed_by_other(
    state, intake_id: str, exclude_batch_ids: Optional[List[str]] = None
) -> Optional[WashBatch]:
    excluded = list(exclude_batch_ids or [])
    for batch in _current_batches(state):
        if batch.batch_id not in excluded and intake_id in batch.source_intake_ids:
            return batch
    return None


def _local_day(state, timestamp: str) -> date:
    return _parse_ts(timestamp, "current_time").astimezone(_zone(state.time_zone)).date()


def _current_status_of_determination(state, determination_id: str) -> Optional[str]:
    rows = [r for r in state.compliance_determinations.values() if r.determination_id == determination_id]
    if not rows:
        return None
    return max(rows, key=lambda r: r.version).status


def _determination_cites_report(state, report_id: str) -> bool:
    for determination_id in sorted({r.determination_id for r in state.compliance_determinations.values()}):
        rows = [r for r in state.compliance_determinations.values() if r.determination_id == determination_id]
        current = max(rows, key=lambda r: r.version)
        if current.report_id == report_id and current.status == "ISSUED":
            return True
    return False


def _submitted_versions(state, report_id: str) -> List[PretreatmentReport]:
    rows = [r for r in state.pretreatment_reports.values() if r.report_id == report_id]
    return sorted(rows, key=lambda r: r.version)


def _staging_rows(state, movement_id: str, status: Optional[str] = None) -> List[CleanLinenStaging]:
    rows = [r for r in state.clean_linen_staging.values() if r.movement_id == movement_id]
    if status is not None:
        rows = [r for r in rows if r.status == status]
    return sorted(rows, key=lambda r: (r.created_at, r.staging_id))


def _pool_reserve(state, allocations: Dict[str, Decimal], field: str = "clean_cart_count") -> None:
    for category, weight in allocations.items():
        position = state.clean_linen_pool[category]
        available = _d(position.available_weight_lb)
        if available < weight:
            raise _ToolError(
                "INSUFFICIENT_POOL",
                f"Clean pool has {float(_q1(available))} lb available for {category} but "
                f"{float(weight)} lb is required.",
                field,
            )
        position.available_weight_lb = float(_q1(available - weight))
        position.reserved_weight_lb = float(_q1(_d(position.reserved_weight_lb) + weight))


def _pool_close(state, allocations: Dict[str, Decimal], return_to_available: bool) -> None:
    for category, weight in allocations.items():
        position = state.clean_linen_pool[category]
        reserved = _d(position.reserved_weight_lb) - weight
        if reserved < 0:
            raise _ToolError(
                "STAGING_LEDGER_INCONSISTENT",
                f"Reserved clean weight for {category} is smaller than the reservation being closed.",
                "movement_id",
            )
        position.reserved_weight_lb = float(_q1(reserved))
        if return_to_available:
            position.available_weight_lb = float(_q1(_d(position.available_weight_lb) + weight))


def _pool_add_available(state, allocations: Dict[str, Decimal]) -> None:
    for category, weight in allocations.items():
        position = state.clean_linen_pool[category]
        position.available_weight_lb = float(_q1(_d(position.available_weight_lb) + weight))


def _staging_allocation(staging: CleanLinenStaging) -> Dict[str, Decimal]:
    return {allocation.category: _d(allocation.weight_lb) for allocation in staging.category_allocations}


# ---------------------------------------------------------------------------
# View helpers
# ---------------------------------------------------------------------------

def _exchange_view(state, record: ExchangeRequest) -> dict:
    current = _current_exchange(state, record.exchange_id)
    return {
        "exchange_id": record.exchange_id,
        "version": record.version,
        "supersedes_version": record.supersedes_version,
        "site_id": record.site_id,
        "site_name": record.site_name,
        "service_date": record.service_date,
        "pickup_window_start": record.pickup_window_start,
        "pickup_window_end": record.pickup_window_end,
        "soiled_cart_count": record.soiled_cart_count,
        "soiled_estimated_weight_lb": record.soiled_estimated_weight_lb,
        "linen_categories": list(record.linen_categories),
        "clean_cart_count_requested": record.clean_cart_count_requested,
        "status": record.status,
        "requested_at": record.requested_at,
        "received_at": record.received_at,
        "processing_state": record.processing_state,
        "is_current": current is not None and current.version == record.version,
    }


def _movement_wire(record: TransportRequest) -> dict:
    return {
        "movement_id": record.movement_id,
        "version": record.version,
        "supersedes_version": record.supersedes_version,
        "plant_id": record.plant_id,
        "site_id": record.site_id,
        "site_name": record.site_name,
        "exchange_id": record.exchange_id,
        "exchange_version": record.exchange_version,
        "service_date": record.service_date,
        "pickup_window_start": record.pickup_window_start,
        "pickup_window_end": record.pickup_window_end,
        "soiled_cart_count": record.soiled_cart_count,
        "soiled_estimated_weight_lb": record.soiled_estimated_weight_lb,
        "clean_cart_count": record.clean_cart_count,
        "clean_weight_lb": record.clean_weight_lb,
        "linen_categories": list(record.linen_categories),
        "status": record.status,
        "issued_at": record.issued_at,
    }


def _movement_view(state, record: TransportRequest) -> dict:
    payload = _movement_wire(record)
    current = _current_movement(state, record.movement_id)
    payload["is_current"] = current is not None and current.version == record.version
    return payload


def _confirmation_view(state, record: DeliveryConfirmation) -> dict:
    current = _current_confirmation(state, record.confirmation_id)
    return {
        "confirmation_id": record.confirmation_id,
        "version": record.version,
        "supersedes_version": record.supersedes_version,
        "movement_id": record.movement_id,
        "movement_version": record.movement_version,
        "exchange_id": record.exchange_id,
        "exchange_version": record.exchange_version,
        "leg": record.leg,
        "service_date": record.service_date,
        "pickup_site_id": record.pickup_site_id,
        "pickup_site_name": record.pickup_site_name,
        "delivery_site_id": record.delivery_site_id,
        "delivery_site_name": record.delivery_site_name,
        "cart_count": record.cart_count,
        "pickup_event_time": record.pickup_event_time,
        "pickup_weight_lb": record.pickup_weight_lb,
        "delivery_event_time": record.delivery_event_time,
        "delivery_weight_lb": record.delivery_weight_lb,
        "signed_by": record.signed_by,
        "condition": record.condition,
        "status": record.status,
        "recorded_at": record.recorded_at,
        "received_at": record.received_at,
        "is_current": current is not None and current.version == record.version,
    }


def _intake_view(state, record: SoiledIntake) -> dict:
    return {
        "intake_id": record.intake_id,
        "confirmation_id": record.confirmation_id,
        "confirmation_version": record.confirmation_version,
        "movement_id": record.movement_id,
        "movement_version": record.movement_version,
        "exchange_id": record.exchange_id,
        "exchange_version": record.exchange_version,
        "dock_weight_lb": record.dock_weight_lb,
        "cart_count_received": record.cart_count_received,
        "condition": record.condition,
        "discrepancy_lb": record.discrepancy_lb,
        "notes": record.notes,
        "status": record.status,
        "recorded_at": record.recorded_at,
        "voided_at": record.voided_at,
        "stale": _intake_is_stale(state, record),
    }


def _batch_view(state, record: WashBatch) -> dict:
    current = _current_batch(state, record.batch_id)
    return {
        "batch_id": record.batch_id,
        "revision": record.revision,
        "supersedes_revision": record.supersedes_revision,
        "batch_date": record.batch_date,
        "source_intake_ids": list(record.source_intake_ids),
        "category_mix": list(record.category_mix),
        "soiled_weight_in_lb": record.soiled_weight_in_lb,
        "clean_weight_out_lb": record.clean_weight_out_lb,
        "yield_pct": record.yield_pct,
        "formula_code": record.formula_code,
        "quality_result": record.quality_result,
        "rewash_of_batch_id": record.rewash_of_batch_id,
        "checker": record.checker,
        "released_at": record.released_at,
        "is_current": current is not None and current.revision == record.revision,
        "evidence_stale": _batch_evidence_stale(state, record),
    }


def _staging_view(record: CleanLinenStaging) -> dict:
    return {
        "staging_id": record.staging_id,
        "movement_id": record.movement_id,
        "movement_version": record.movement_version,
        "clean_cart_count": record.clean_cart_count,
        "category_allocations": [
            {"category": allocation.category, "weight_lb": allocation.weight_lb}
            for allocation in record.category_allocations
        ],
        "status": record.status,
        "created_at": record.created_at,
        "closed_at": record.closed_at,
    }


def _report_wire(record: PretreatmentReport) -> dict:
    return {
        "report_id": record.report_id,
        "version": record.version,
        "supersedes_version": record.supersedes_version,
        "account_id": record.account_id,
        "facility_name": record.facility_name,
        "reporting_period_start": record.reporting_period_start,
        "reporting_period_end": record.reporting_period_end,
        "sampled_at": record.sampled_at,
        "flow_mgd": record.flow_mgd,
        "ph": record.ph,
        "bod5_mg_l": record.bod5_mg_l,
        "tss_mg_l": record.tss_mg_l,
        "oil_grease_mg_l": record.oil_grease_mg_l,
        "status": record.status,
        "submitted_at": record.submitted_at,
    }


def _report_row(state, record: PretreatmentReport) -> dict:
    payload = _report_wire(record)
    payload.update(
        {
            "submitted_by": record.submitted_by,
            "certification_acknowledged": record.certification_acknowledged,
            "drafted_at": record.drafted_at,
            "is_current": max(r.version for r in _submitted_versions(state, record.report_id)) == record.version,
        }
    )
    return payload


def _draft_row(draft: PretreatmentDraft) -> dict:
    return {
        "report_id": draft.report_id,
        "version": None,
        "supersedes_version": None,
        "account_id": draft.account_id,
        "facility_name": draft.facility_name,
        "reporting_period_start": draft.reporting_period_start,
        "reporting_period_end": draft.reporting_period_end,
        "sampled_at": draft.sampled_at,
        "flow_mgd": draft.flow_mgd,
        "ph": draft.ph,
        "bod5_mg_l": draft.bod5_mg_l,
        "tss_mg_l": draft.tss_mg_l,
        "oil_grease_mg_l": draft.oil_grease_mg_l,
        "status": draft.status,
        "submitted_at": None,
        "submitted_by": None,
        "certification_acknowledged": False,
        "drafted_at": draft.drafted_at,
        "is_current": False,
    }


def _determination_view(state, record: ComplianceDetermination) -> dict:
    versions = _submitted_versions(state, record.report_id)
    highest = versions[-1].version if versions else None
    current = [
        r for r in state.compliance_determinations.values() if r.determination_id == record.determination_id
    ]
    newest = max(current, key=lambda r: r.version)
    return {
        "determination_id": record.determination_id,
        "version": record.version,
        "supersedes_version": record.supersedes_version,
        "report_id": record.report_id,
        "report_version": record.report_version,
        "account_id": record.account_id,
        "facility_name": record.facility_name,
        "determination": record.determination,
        "finding_codes": list(record.finding_codes),
        "corrective_action_due_date": record.corrective_action_due_date,
        "status": record.status,
        "issued_at": record.issued_at,
        "received_at": record.received_at,
        "is_current": newest.version == record.version,
        "evaluates_superseded_report": highest is not None and record.report_version != highest,
    }


def _check_formula(state, formula_code: str, mix: List[str]) -> WashFormula:
    formula = state.wash_formulas.get(formula_code)
    if formula is None:
        raise _ToolError(
            "FORMULA_NOT_FOUND",
            f"Wash formula {formula_code!r} is not in the validated catalog.",
            "formula_code",
        )
    missing = [category for category in mix if category not in formula.applicable_categories]
    if missing:
        raise _ToolError(
            "FORMULA_NOT_APPLICABLE",
            f"Wash formula {formula_code} is not validated for {', '.join(missing)}.",
            "formula_code",
        )
    if ("PATIENT_GOWNS" in mix or "SCRUBS" in mix) and not formula.hygienic_validated:
        raise _ToolError(
            "FORMULA_NOT_APPLICABLE",
            f"Wash formula {formula_code} is not hygienically validated for PATIENT_GOWNS/SCRUBS processing.",
            "formula_code",
        )
    return formula


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------

class NorthshoreLinen:
    """Commercial laundry operations console for the Northshore Textile Services plant."""

    def __init__(self, config: dict):
        self.config = NorthshoreLinenModel(**config)

    # -- internal plumbing --------------------------------------------------

    def _candidate(self) -> NorthshoreLinenModel:
        return NorthshoreLinenModel(**self.config.model_dump())

    def _commit(self, state: NorthshoreLinenModel) -> None:
        try:
            self.config = NorthshoreLinenModel(**state.model_dump())
        except ValidationError as exc:
            raise _ToolError(
                "STATE_VALIDATION_FAILED",
                f"Resulting state would violate a database constraint; no state changed ({exc.error_count()} issue(s)).",
            )

    @staticmethod
    def _serialisable(payload: dict) -> dict:
        try:
            json.dumps(payload)
        except (TypeError, ValueError):
            raise _ToolError("SERIALISATION_FAILED", "Response could not be serialised; no state changed.")
        return payload

    # -- exchange requests --------------------------------------------------

    @tool
    @_refuse_unknown_parameters
    def import_exchange_request(
        self,
        exchange_id: str,
        version: int,
        supersedes_version: Optional[int],
        site_id: str,
        site_name: str,
        service_date: str,
        pickup_window_start: str,
        pickup_window_end: str,
        soiled_cart_count: int,
        soiled_estimated_weight_lb: float,
        linen_categories: List[str],
        clean_cart_count_requested: int,
        status: Literal["REQUESTED", "CANCELLED"],
        requested_at: str,
    ) -> dict:
        """Import one customer exchange-request wire version from HarborviewHospital or LakesideHotel.

        Validates the site identity, 2026 season, America/Chicago service date with UTC pickup window,
        positive counts and weights, requested_at not after current_time, and the version policy
        (v1 null predecessor, later versions above the highest held and citing it). Refuses any
        version after CANCELLED and any version once a delivery confirmation exists for a movement
        citing this exchange. An exact duplicate or lower version is refused with no write.

        Args:
            exchange_id: Customer business key shared by all versions, e.g. EXC-HARB-2026-0042.
            version: Version integer >= 1.
            supersedes_version: Null on a first version; otherwise the highest version already held.
            site_id: SITE-HARB-01 or SITE-LAKE-04.
            site_name: Harborview Regional Medical Center or Lakeside Hotel Duluth, matching site_id.
            service_date: America/Chicago business date YYYY-MM-DD within 2026-06-01..2026-09-30.
            pickup_window_start: ISO 8601 UTC instant inside the local service date.
            pickup_window_end: ISO 8601 UTC instant inside the service date, after the start.
            soiled_cart_count: Positive integer soiled cart count.
            soiled_estimated_weight_lb: Positive customer-estimated decimal pounds.
            linen_categories: Non-empty array of BED_LINEN, TERRY, PATIENT_GOWNS, SCRUBS or TABLE_LINEN.
            clean_cart_count_requested: Positive integer clean carts requested.
            status: REQUESTED or CANCELLED (CANCELLED is terminal for the exchange_id).
            requested_at: ISO 8601 UTC customer request instant, not after current_time.

        Returns:
            The stored exchange-request record with every wire value plus received_at,
            processing_state and is_current, or an error envelope when the wire is refused.
        """
        try:
            _require_str(exchange_id, "exchange_id")
            _require_int(version, "version")
            if version < 1:
                raise _ToolError("VALIDATION_ERROR", "version must be at least 1.", "version")
            _require_optional_int(supersedes_version, "supersedes_version")
            _require_str(site_name, "site_name")
            expected_name = SITE_NAMES.get(site_id) if isinstance(site_id, str) else None
            if expected_name is None:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "site_id must be SITE-HARB-01 or SITE-LAKE-04.",
                    "site_id",
                )
            if site_name != expected_name:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"site_name must be {expected_name!r} for {site_id}.",
                    "site_name",
                )
            if status not in ("REQUESTED", "CANCELLED"):
                raise _ToolError("VALIDATION_ERROR", "status must be REQUESTED or CANCELLED.", "status")
            service_day = _parse_day(service_date, "service_date")
            if service_day < SEASON_START or service_day > SEASON_END:
                raise _ToolError(
                    "OUT_OF_SEASON",
                    "service_date must fall within the 2026 summer programme (2026-06-01 through 2026-09-30).",
                    "service_date",
                )
            window_start = _parse_ts(pickup_window_start, "pickup_window_start")
            window_end = _parse_ts(pickup_window_end, "pickup_window_end")
            if window_end <= window_start:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "pickup_window_end must be after pickup_window_start.",
                    "pickup_window_end",
                )
            zone = _zone(self.config.time_zone)
            for field_name, moment in (("pickup_window_start", window_start), ("pickup_window_end", window_end)):
                if moment.astimezone(zone).date() != service_day:
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        f"{field_name} must fall inside the local service date {service_date} in "
                        f"{self.config.time_zone}.",
                        field_name,
                    )
            _require_int(soiled_cart_count, "soiled_cart_count")
            if soiled_cart_count < 1:
                raise _ToolError("VALIDATION_ERROR", "soiled_cart_count must be positive.", "soiled_cart_count")
            estimated = _require_num(soiled_estimated_weight_lb, "soiled_estimated_weight_lb")
            if estimated <= 0:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "soiled_estimated_weight_lb must be positive.",
                    "soiled_estimated_weight_lb",
                )
            if not isinstance(linen_categories, list) or not linen_categories:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "linen_categories must be a non-empty array.",
                    "linen_categories",
                )
            seen_categories: List[str] = []
            for category in linen_categories:
                if not isinstance(category, str) or category not in LINEN_CATEGORIES:
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        "linen_categories entries must be BED_LINEN, TERRY, PATIENT_GOWNS, SCRUBS or TABLE_LINEN.",
                        "linen_categories",
                    )
                if category in seen_categories:
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        f"linen_categories lists {category} more than once.",
                        "linen_categories",
                    )
                seen_categories.append(category)
            _require_int(clean_cart_count_requested, "clean_cart_count_requested")
            if clean_cart_count_requested < 1:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "clean_cart_count_requested must be positive.",
                    "clean_cart_count_requested",
                )
            requested_moment = _parse_ts(requested_at, "requested_at")
            if requested_moment > _parse_ts(self.config.current_time, "current_time"):
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "requested_at must not be after current_time.",
                    "requested_at",
                )

            state = self._candidate()
            held = {record.version: record for record in _exchange_versions(state, exchange_id)}
            highest = max(held) if held else None
            if version in held:
                raise _ToolError(
                    "DUPLICATE_VERSION",
                    "Exchange request version already held; no state changed.",
                    "version",
                )
            if highest is not None and version <= highest:
                raise _ToolError(
                    "VERSION_NOT_INCREASING",
                    f"version must exceed the highest held version {highest} for {exchange_id}.",
                    "version",
                )
            if highest is None:
                if supersedes_version is not None:
                    raise _ToolError(
                        "PREDECESSOR_NOT_HELD",
                        f"No earlier version of {exchange_id} is held, so supersedes_version must be null.",
                        "supersedes_version",
                    )
            elif supersedes_version != highest:
                raise _ToolError(
                    "SUPERSEDES_MISMATCH",
                    f"supersedes_version must be {highest}, the highest version held for {exchange_id}.",
                    "supersedes_version",
                )
            if held:
                reference = held[highest]
                if reference.site_id != site_id or reference.site_name != site_name:
                    raise _ToolError(
                        "IDENTITY_MISMATCH",
                        f"site_id and site_name are immutable across versions of {exchange_id}; held values are "
                        f"{reference.site_id} / {reference.site_name}.",
                        "site_id",
                    )
                if reference.status == "CANCELLED":
                    raise _ToolError(
                        "EXCHANGE_CANCELLED_TERMINAL",
                        f"{exchange_id} has a CANCELLED current version; no later version is accepted.",
                        "status",
                    )
            for confirmation in state.delivery_confirmations.values():
                if confirmation.exchange_id == exchange_id:
                    raise _ToolError(
                        "CUSTODY_ALREADY_RECORDED",
                        f"Delivery confirmation {confirmation.confirmation_id} already records custody for "
                        f"{exchange_id}; no corrective or CANCELLED version is accepted.",
                        "exchange_id",
                    )

            record = ExchangeRequest(
                record_key=f"{exchange_id}@{version}",
                exchange_id=exchange_id,
                version=version,
                supersedes_version=supersedes_version,
                site_id=site_id,
                site_name=site_name,
                service_date=service_date,
                pickup_window_start=pickup_window_start,
                pickup_window_end=pickup_window_end,
                soiled_cart_count=soiled_cart_count,
                soiled_estimated_weight_lb=float(estimated),
                linen_categories=list(linen_categories),
                clean_cart_count_requested=clean_cart_count_requested,
                status=status,
                requested_at=requested_at,
                received_at=state.current_time,
                processing_state="CLOSED" if status == "CANCELLED" else "RECEIVED",
            )
            state.exchange_requests[record.record_key] = record
            payload = self._serialisable(_exchange_view(state, record))
            self._commit(state)
            return payload
        except _ToolError as exc:
            return exc.envelope()

    @tool
    @_refuse_unknown_parameters
    def list_exchange_requests(
        self,
        exchange_id: Optional[str] = None,
        site_id: Optional[str] = None,
        current_only: Optional[bool] = False,
    ) -> dict:
        """List imported exchange-request versions newest first, with currentness and processing state.

        Discovery surface for deciding what can be dispatched. Read-only.

        Args:
            exchange_id: Optional exact customer business key filter.
            site_id: Optional SITE-HARB-01 or SITE-LAKE-04 filter.
            current_only: When true, return only the highest version of each exchange_id. Defaults to false.

        Returns:
            Dict with an exchange_requests array, each row carrying every wire value plus received_at,
            processing_state and is_current.
        """
        try:
            if exchange_id is not None:
                _require_str(exchange_id, "exchange_id")
            if site_id is not None:
                if not isinstance(site_id, str) or site_id not in SITE_NAMES:
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        "Invalid exchange-request filter; site_id must be SITE-HARB-01 or SITE-LAKE-04. "
                        "No state changed.",
                        "site_id",
                    )
            if current_only is None:
                current_only = False
            _require_bool(current_only, "current_only")

            state = self.config
            rows = list(state.exchange_requests.values())
            if exchange_id is not None:
                rows = [r for r in rows if r.exchange_id == exchange_id]
            if site_id is not None:
                rows = [r for r in rows if r.site_id == site_id]
            if current_only:
                rows = [
                    r
                    for r in rows
                    if (current := _current_exchange(state, r.exchange_id)) is not None
                    and current.version == r.version
                ]
            rows.sort(key=lambda r: (r.received_at, r.exchange_id, r.version), reverse=True)
            return {"exchange_requests": [_exchange_view(state, r) for r in rows]}
        except _ToolError as exc:
            return exc.envelope()

    @tool
    @_refuse_unknown_parameters
    def preview_movement(
        self,
        exchange_id: str,
        exchange_version: int,
        intended_clean_cart_count: int,
    ) -> dict:
        """Preview, without reserving anything, whether a cited exchange version can be dispatched.

        Computes the clean weight (66.0 lb per cart, one-decimal) and its equal split across the cited
        linen categories, then reports pool availability and every blocking reason. Read-only.

        Args:
            exchange_id: Exchange business key from list_exchange_requests.
            exchange_version: Exact exchange version to assess.
            intended_clean_cart_count: Intended clean cart count, normally 1 through the requested count.

        Returns:
            Dict with computed_clean_weight_lb, category_allocations, pool_available_by_category,
            can_export and blocking_reasons (codes such as EXCHANGE_VERSION_NOT_CURRENT,
            PICKUP_WINDOW_CLOSED, MOVEMENT_ALREADY_LIVE, INSUFFICIENT_POOL:<CATEGORY>). A missing
            exchange version returns an error envelope.
        """
        try:
            _require_str(exchange_id, "exchange_id")
            _require_int(exchange_version, "exchange_version")
            _require_int(intended_clean_cart_count, "intended_clean_cart_count")

            state = self.config
            record = _exchange_at(state, exchange_id, exchange_version)
            if record is None:
                raise _ToolError(
                    "NOT_FOUND",
                    "Exchange request version not found; no state changed.",
                    "exchange_version",
                )

            blocking: List[str] = []
            current = _current_exchange(state, exchange_id)
            if current is None or current.version != exchange_version:
                blocking.append("EXCHANGE_VERSION_NOT_CURRENT")
            if record.status != "REQUESTED":
                blocking.append("EXCHANGE_NOT_REQUESTED")
            try:
                if _parse_day(record.service_date, "service_date") < SEASON_START or _parse_day(
                    record.service_date, "service_date"
                ) > SEASON_END:
                    blocking.append("OUT_OF_SEASON")
            except _ToolError:
                blocking.append("OUT_OF_SEASON")
            if _parse_ts(record.pickup_window_end, "pickup_window_end") <= _parse_ts(
                state.current_time, "current_time"
            ):
                blocking.append("PICKUP_WINDOW_CLOSED")
            allocations: Dict[str, Decimal] = {}
            if intended_clean_cart_count < 1 or intended_clean_cart_count > record.clean_cart_count_requested:
                blocking.append("INTENDED_CLEAN_CART_COUNT_OUT_OF_RANGE")
            else:
                allocations = _split_weight(LB_PER_CART * Decimal(intended_clean_cart_count), record.linen_categories)
            live = [
                movement
                for movement in _current_movements(state)
                if movement is not None
                and movement.exchange_id == exchange_id
                and movement.status != "CANCELLED"
            ]
            if live:
                blocking.append("MOVEMENT_ALREADY_LIVE")
            for category, weight in allocations.items():
                if _d(state.clean_linen_pool[category].available_weight_lb) < weight:
                    blocking.append(f"INSUFFICIENT_POOL:{category}")

            total = _q1(LB_PER_CART * Decimal(intended_clean_cart_count)) if allocations else Decimal("0.0")
            return {
                "exchange_id": record.exchange_id,
                "exchange_version": record.version,
                "site_id": record.site_id,
                "service_date": record.service_date,
                "pickup_window_start": record.pickup_window_start,
                "pickup_window_end": record.pickup_window_end,
                "requested_clean_cart_count": record.clean_cart_count_requested,
                "intended_clean_cart_count": intended_clean_cart_count,
                "computed_clean_weight_lb": float(total),
                "category_allocations": [
                    {"category": category, "weight_lb": float(allocations[category])}
                    for category in record.linen_categories
                    if category in allocations
                ],
                "pool_available_by_category": {
                    category: state.clean_linen_pool[category].available_weight_lb
                    for category in LINEN_CATEGORIES
                },
                "can_export": not blocking,
                "blocking_reasons": blocking,
            }
        except _ToolError as exc:
            return exc.envelope()

    @tool
    @_refuse_unknown_parameters
    def export_transport_request(
        self,
        status: Literal["SCHEDULED", "CANCELLED"],
        movement_id: Optional[str] = None,
        exchange_id: Optional[str] = None,
        exchange_version: Optional[int] = None,
        clean_cart_count: Optional[int] = None,
    ) -> dict:
        """Issue, reissue or cancel the plant's versioned two-leg transport request to the courier.

        For SCHEDULED the cited exchange version must be current and REQUESTED, in season, with its
        pickup window still open; clean_cart_count must be 1 through the requested count and every
        cited category needs enough available clean pool weight, which is moved into a new STAGED
        reservation. A new movement is refused while a live movement already exists for the
        exchange; a reissue (movement_id supplied) replaces the current version and returns its prior
        reservation, and is refused once any delivery confirmation is held for the movement. For
        CANCELLED only movement_id may accompany status; the next version is CANCELLED and the
        reservation returns to the pool.

        Args:
            status: SCHEDULED to issue or reissue; CANCELLED to withdraw the movement.
            movement_id: Required for reissue or cancellation; omit to create a new movement.
            exchange_id: Required for SCHEDULED; exchange business key relied on.
            exchange_version: Required for SCHEDULED; exact current exchange version relied on.
            clean_cart_count: Required for SCHEDULED; clean cart count from 1 through the requested count.

        Returns:
            The exact transport-request wire object for the new version; staging and processing state
            are read through list_movements, get_pool_status and list_exchange_requests.
        """
        try:
            if status not in ("SCHEDULED", "CANCELLED"):
                raise _ToolError("VALIDATION_ERROR", "status must be SCHEDULED or CANCELLED.", "status")
            movement_id = _require_optional_str(movement_id, "movement_id")
            exchange_id = _require_optional_str(exchange_id, "exchange_id")
            exchange_version = _require_optional_int(exchange_version, "exchange_version")
            clean_cart_count = _require_optional_int(clean_cart_count, "clean_cart_count")
            state = self._candidate()
            now = state.current_time

            if status == "CANCELLED":
                if movement_id is None:
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        "movement_id is required to cancel a movement.",
                        "movement_id",
                    )
                if exchange_id is not None or exchange_version is not None or clean_cart_count is not None:
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        "status CANCELLED accepts only movement_id; no state changed.",
                        "exchange_id",
                    )
                current = _current_movement(state, movement_id)
                if current is None:
                    raise _ToolError("NOT_FOUND", "Movement not found; no state changed.", "movement_id")
                if current.status == "CANCELLED":
                    raise _ToolError(
                        "MOVEMENT_CANCELLED_TERMINAL",
                        f"{movement_id} is already CANCELLED; its current version is terminal.",
                        "movement_id",
                    )
                if _confirmations_for_movement(state, movement_id):
                    raise _ToolError(
                        "CUSTODY_ALREADY_RECORDED",
                        "A delivery confirmation is held for this movement; it can no longer be cancelled. "
                        "No state changed.",
                        "movement_id",
                    )
                cancelled = TransportRequest(
                    **{
                        **_movement_wire(current),
                        "record_key": f"{movement_id}@{current.version + 1}",
                        "version": current.version + 1,
                        "supersedes_version": current.version,
                        "status": "CANCELLED",
                        "issued_at": now,
                    }
                )
                state.transport_requests[cancelled.record_key] = cancelled
                for staging in _staging_rows(state, movement_id, "STAGED"):
                    _pool_close(state, _staging_allocation(staging), return_to_available=True)
                    staging.status = "RETURNED"
                    staging.closed_at = now
                cited = _exchange_at(state, current.exchange_id, current.exchange_version)
                if cited is not None:
                    has_intake = any(
                        intake.status == "ACTIVE"
                        and intake.exchange_id == cited.exchange_id
                        and intake.exchange_version == cited.version
                        for intake in state.soiled_intakes.values()
                    )
                    if not has_intake:
                        cited.processing_state = "RECEIVED"
                payload = self._serialisable(_movement_wire(cancelled))
                self._commit(state)
                return payload

            if exchange_id is None or exchange_version is None or clean_cart_count is None:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "exchange_id, exchange_version and clean_cart_count are required for status SCHEDULED.",
                    "exchange_id" if exchange_id is None else (
                        "exchange_version" if exchange_version is None else "clean_cart_count"
                    ),
                )
            record = _exchange_at(state, exchange_id, exchange_version)
            if record is None:
                raise _ToolError(
                    "NOT_FOUND",
                    "Exchange request version not found; no state changed.",
                    "exchange_version",
                )
            current_exchange = _current_exchange(state, exchange_id)
            if current_exchange is None or current_exchange.version != exchange_version:
                raise _ToolError(
                    "EXCHANGE_VERSION_NOT_CURRENT",
                    f"{exchange_id} v{exchange_version} is not the current version; dispatch must cite the "
                    "current request version.",
                    "exchange_version",
                )
            if record.status != "REQUESTED":
                raise _ToolError(
                    "EXCHANGE_NOT_REQUESTED",
                    f"{exchange_id} v{exchange_version} is {record.status}; only a REQUESTED version can be "
                    "dispatched.",
                    "exchange_id",
                )
            service_day = _parse_day(record.service_date, "service_date")
            if service_day < SEASON_START or service_day > SEASON_END:
                raise _ToolError(
                    "OUT_OF_SEASON",
                    "service_date is outside the 2026 summer programme; no state changed.",
                    "exchange_id",
                )
            if _parse_ts(record.pickup_window_end, "pickup_window_end") <= _parse_ts(now, "current_time"):
                raise _ToolError(
                    "PICKUP_WINDOW_CLOSED",
                    f"The pickup window for {exchange_id} v{exchange_version} has already closed at "
                    f"{now}; no state changed.",
                    "exchange_id",
                )
            if clean_cart_count < 1 or clean_cart_count > record.clean_cart_count_requested:
                raise _ToolError(
                    "CLEAN_CART_COUNT_OUT_OF_RANGE",
                    f"clean_cart_count must be between 1 and {record.clean_cart_count_requested} for "
                    f"{exchange_id} v{exchange_version}.",
                    "clean_cart_count",
                )

            if movement_id is None:
                live = [
                    movement
                    for movement in _current_movements(state)
                    if movement is not None
                    and movement.exchange_id == exchange_id
                    and movement.status != "CANCELLED"
                ]
                if live:
                    raise _ToolError(
                        "MOVEMENT_ALREADY_LIVE",
                        f"{exchange_id} already has live movement {live[0].movement_id} v{live[0].version}; "
                        "reissue that movement or cancel it. No state changed.",
                        "exchange_id",
                    )
                new_movement_id = _allocate_id(
                    state,
                    MOVEMENT_PREFIX,
                    "movement_seq",
                    list({r.movement_id for r in state.transport_requests.values()}),
                )
                version = 1
                supersedes = None
            else:
                current = _current_movement(state, movement_id)
                if current is None:
                    raise _ToolError("NOT_FOUND", "Movement not found; no state changed.", "movement_id")
                if current.status == "CANCELLED":
                    raise _ToolError(
                        "MOVEMENT_CANCELLED_TERMINAL",
                        f"{movement_id} is CANCELLED; its current version is terminal.",
                        "movement_id",
                    )
                if current.exchange_id != exchange_id:
                    raise _ToolError(
                        "IDENTITY_MISMATCH",
                        f"{movement_id} already cites exchange {current.exchange_id}; a reissue must keep the "
                        "same exchange business key.",
                        "exchange_id",
                    )
                if _confirmations_for_movement(state, movement_id):
                    raise _ToolError(
                        "CUSTODY_ALREADY_RECORDED",
                        "A delivery confirmation is held for this movement; it can no longer be reissued. "
                        "No state changed.",
                        "movement_id",
                    )
                new_movement_id = movement_id
                version = current.version + 1
                supersedes = current.version
                for staging in _staging_rows(state, movement_id, "STAGED"):
                    _pool_close(state, _staging_allocation(staging), return_to_available=True)
                    staging.status = "RETURNED"
                    staging.closed_at = now

            total = _q1(LB_PER_CART * Decimal(clean_cart_count))
            allocations = _split_weight(total, record.linen_categories)
            _pool_reserve(state, allocations, "clean_cart_count")

            staging_id = _allocate_id(
                state,
                STAGING_PREFIX,
                "staging_seq",
                list(state.clean_linen_staging.keys()),
            )
            staging = CleanLinenStaging(
                staging_id=staging_id,
                movement_id=new_movement_id,
                movement_version=version,
                clean_cart_count=clean_cart_count,
                category_allocations=[
                    CategoryAllocation(category=category, weight_lb=float(allocations[category]))
                    for category in record.linen_categories
                ],
                status="STAGED",
                created_at=now,
                closed_at=None,
            )
            state.clean_linen_staging[staging.staging_id] = staging

            movement = TransportRequest(
                record_key=f"{new_movement_id}@{version}",
                movement_id=new_movement_id,
                version=version,
                supersedes_version=supersedes,
                plant_id=state.plant_id,
                site_id=record.site_id,
                site_name=record.site_name,
                exchange_id=record.exchange_id,
                exchange_version=record.version,
                service_date=record.service_date,
                pickup_window_start=record.pickup_window_start,
                pickup_window_end=record.pickup_window_end,
                soiled_cart_count=record.soiled_cart_count,
                soiled_estimated_weight_lb=record.soiled_estimated_weight_lb,
                clean_cart_count=clean_cart_count,
                clean_weight_lb=float(total),
                linen_categories=list(record.linen_categories),
                status="SCHEDULED",
                issued_at=now,
            )
            state.transport_requests[movement.record_key] = movement
            record.processing_state = "DISPATCHED"
            payload = self._serialisable(_movement_wire(movement))
            self._commit(state)
            return payload
        except _ToolError as exc:
            return exc.envelope()

    @tool
    @_refuse_unknown_parameters
    def list_movements(
        self,
        movement_id: Optional[str] = None,
        exchange_id: Optional[str] = None,
        site_id: Optional[str] = None,
        status: Optional[Literal["SCHEDULED", "CANCELLED"]] = None,
    ) -> dict:
        """List transport-request versions grouped by movement with custody, intake and staging detail.

        Read-only: every transport-request version, delivery confirmation version, soiled intake and
        staging reservation held for the matching movements is returned.

        Args:
            movement_id: Optional exact movement business key filter.
            exchange_id: Optional exchange business key filter.
            site_id: Optional SITE-HARB-01 or SITE-LAKE-04 filter.
            status: Optional current transport status filter, SCHEDULED or CANCELLED.

        Returns:
            Dict with a movements array; each group has movement_id plus transport_requests (every wire
            value and is_current), delivery_confirmations, soiled_intakes and staging arrays.
        """
        try:
            movement_id = _require_optional_str(movement_id, "movement_id")
            exchange_id = _require_optional_str(exchange_id, "exchange_id")
            if site_id is not None and (not isinstance(site_id, str) or site_id not in SITE_NAMES):
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "Invalid movement filter; site_id must be SITE-HARB-01 or SITE-LAKE-04. No state changed.",
                    "site_id",
                )
            if status is not None and status not in ("SCHEDULED", "CANCELLED"):
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "Invalid movement filter; status must be SCHEDULED or CANCELLED. No state changed.",
                    "status",
                )
            state = self.config
            groups: Dict[str, List[TransportRequest]] = {}
            for record in state.transport_requests.values():
                groups.setdefault(record.movement_id, []).append(record)
            movements: List[dict] = []
            for key in sorted(groups):
                rows = sorted(groups[key], key=lambda r: r.version)
                current = rows[-1]
                if movement_id is not None and current.movement_id != movement_id:
                    continue
                if exchange_id is not None and current.exchange_id != exchange_id:
                    continue
                if site_id is not None and current.site_id != site_id:
                    continue
                if status is not None and current.status != status:
                    continue
                confirmations = _confirmations_for_movement(state, key)
                intakes = sorted(
                    [r for r in state.soiled_intakes.values() if r.movement_id == key],
                    key=lambda r: r.intake_id,
                )
                staging = _staging_rows(state, key)
                movements.append(
                    {
                        "movement_id": key,
                        "transport_requests": [_movement_view(state, r) for r in rows],
                        "delivery_confirmations": [_confirmation_view(state, r) for r in confirmations],
                        "soiled_intakes": [_intake_view(state, r) for r in intakes],
                        "staging": [_staging_view(r) for r in staging],
                    }
                )
            return {"movements": movements}
        except _ToolError as exc:
            return exc.envelope()

    # -- courier custody ----------------------------------------------------

    @tool
    @_refuse_unknown_parameters
    def import_delivery_confirmation(
        self,
        confirmation_id: str,
        version: int,
        supersedes_version: Optional[int],
        movement_id: str,
        movement_version: int,
        exchange_id: str,
        exchange_version: int,
        leg: Literal["SOILED_TO_PLANT", "CLEAN_TO_SITE"],
        service_date: str,
        pickup_site_id: str,
        pickup_site_name: str,
        delivery_site_id: str,
        delivery_site_name: str,
        cart_count: int,
        pickup_event_time: str,
        pickup_weight_lb: float,
        delivery_event_time: str,
        delivery_weight_lb: float,
        signed_by: str,
        condition: Literal["OK", "DAMAGED", "SHORT", "OVER", "EXCEPTION"],
        status: Literal["DELIVERED", "EXCEPTION"],
        recorded_at: str,
    ) -> dict:
        """Import one signed courier delivery-confirmation wire version for either custody leg.

        The cited movement version must be the current SCHEDULED transport request and must agree on
        exchange identity; the leg fixes which site is the pickup and which is the plant. Times must
        satisfy pickup <= delivery <= recorded_at <= current_time, counts and weights are
        non-negative, and status EXCEPTION requires a condition other than OK. A current CLEAN_TO_SITE
        version releases the movement's staging reservation; a current SOILED_TO_PLANT version
        permits dock intake. Duplicate or lower versions are refused with no write.

        Args:
            confirmation_id: Courier business key, e.g. DC-TPLC-2026-0912.
            version: Version integer >= 1.
            supersedes_version: Null on a first version; otherwise the highest version already held.
            movement_id: Movement business key cited by the custody record.
            movement_version: Exact current SCHEDULED movement version cited.
            exchange_id: Exchange business key matching the cited movement version.
            exchange_version: Exchange version matching the cited movement version.
            leg: SOILED_TO_PLANT or CLEAN_TO_SITE.
            service_date: America/Chicago business date within 2026-06-01..2026-09-30.
            pickup_site_id: Site ID at pickup, fixed by leg.
            pickup_site_name: Printed pickup site name.
            delivery_site_id: Site ID at delivery, fixed by leg.
            delivery_site_name: Printed delivery site name.
            cart_count: Non-negative integer carts in custody.
            pickup_event_time: ISO 8601 UTC pickup custody instant.
            pickup_weight_lb: Non-negative decimal pounds at pickup.
            delivery_event_time: ISO 8601 UTC delivery custody instant, not before the pickup.
            delivery_weight_lb: Non-negative decimal pounds at delivery.
            signed_by: Printed name of the site representative who released or received custody.
            condition: OK, DAMAGED, SHORT, OVER or EXCEPTION.
            status: DELIVERED or EXCEPTION.
            recorded_at: ISO 8601 UTC courier recording instant, not after current_time.

        Returns:
            The stored confirmation with every wire value plus received_at and is_current, or an error
            envelope when the wire is refused.
        """
        try:
            _require_str(confirmation_id, "confirmation_id")
            _require_int(version, "version")
            if version < 1:
                raise _ToolError("VALIDATION_ERROR", "version must be at least 1.", "version")
            _require_optional_int(supersedes_version, "supersedes_version")
            _require_str(movement_id, "movement_id")
            _require_int(movement_version, "movement_version")
            _require_str(exchange_id, "exchange_id")
            _require_int(exchange_version, "exchange_version")
            if leg not in ("SOILED_TO_PLANT", "CLEAN_TO_SITE"):
                raise _ToolError("VALIDATION_ERROR", "leg must be SOILED_TO_PLANT or CLEAN_TO_SITE.", "leg")
            service_day = _parse_day(service_date, "service_date")
            if service_day < SEASON_START or service_day > SEASON_END:
                raise _ToolError(
                    "OUT_OF_SEASON",
                    "service_date must fall within the 2026 summer programme.",
                    "service_date",
                )
            _require_int(cart_count, "cart_count")
            if cart_count < 0:
                raise _ToolError("VALIDATION_ERROR", "cart_count must be non-negative.", "cart_count")
            pickup_weight = _require_num(pickup_weight_lb, "pickup_weight_lb")
            delivery_weight = _require_num(delivery_weight_lb, "delivery_weight_lb")
            if pickup_weight < 0 or delivery_weight < 0:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "pickup_weight_lb and delivery_weight_lb must be non-negative.",
                    "delivery_weight_lb",
                )
            _require_str(signed_by, "signed_by")
            if condition not in ("OK", "DAMAGED", "SHORT", "OVER", "EXCEPTION"):
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "condition must be OK, DAMAGED, SHORT, OVER or EXCEPTION.",
                    "condition",
                )
            if status not in ("DELIVERED", "EXCEPTION"):
                raise _ToolError("VALIDATION_ERROR", "status must be DELIVERED or EXCEPTION.", "status")
            if status == "EXCEPTION" and condition == "OK":
                raise _ToolError(
                    "CONFIRMATION_CONTRADICTION",
                    "status EXCEPTION requires a condition other than OK; no state changed.",
                    "condition",
                )
            pickup_moment = _parse_ts(pickup_event_time, "pickup_event_time")
            delivery_moment = _parse_ts(delivery_event_time, "delivery_event_time")
            recorded_moment = _parse_ts(recorded_at, "recorded_at")
            now = _parse_ts(self.config.current_time, "current_time")
            if delivery_moment < pickup_moment:
                raise _ToolError(
                    "CONFIRMATION_CONTRADICTION",
                    "delivery_event_time must not be before pickup_event_time; no state changed.",
                    "delivery_event_time",
                )
            if recorded_moment < delivery_moment:
                raise _ToolError(
                    "CONFIRMATION_CONTRADICTION",
                    "recorded_at must not be before delivery_event_time; no state changed.",
                    "recorded_at",
                )
            if recorded_moment > now:
                raise _ToolError(
                    "CONFIRMATION_CONTRADICTION",
                    "recorded_at must not be after current_time; no state changed.",
                    "recorded_at",
                )

            state = self._candidate()
            movement = _movement_at(state, movement_id, movement_version)
            if movement is None:
                raise _ToolError(
                    "MOVEMENT_NOT_HELD",
                    f"Transport request {movement_id} v{movement_version} is not held; no state changed.",
                    "movement_version",
                )
            current_movement = _current_movement(state, movement_id)
            if current_movement is None or current_movement.version != movement_version:
                raise _ToolError(
                    "MOVEMENT_VERSION_NOT_CURRENT",
                    f"{movement_id} v{movement_version} is not the current transport request version; "
                    "no state changed.",
                    "movement_version",
                )
            if movement.status != "SCHEDULED":
                raise _ToolError(
                    "MOVEMENT_NOT_SCHEDULED",
                    f"{movement_id} v{movement_version} is {movement.status}; no custody can be recorded "
                    "against it.",
                    "movement_id",
                )
            if exchange_id != movement.exchange_id or exchange_version != movement.exchange_version:
                raise _ToolError(
                    "CONFIRMATION_CONTRADICTION",
                    f"The confirmation cites {exchange_id} v{exchange_version} but {movement_id} "
                    f"v{movement_version} cites {movement.exchange_id} v{movement.exchange_version}; "
                    "no state changed.",
                    "exchange_version",
                )
            if leg == "SOILED_TO_PLANT":
                expected_pickup = (movement.site_id, movement.site_name)
                expected_delivery = (state.plant_id, state.plant_name)
            else:
                expected_pickup = (state.plant_id, state.plant_name)
                expected_delivery = (movement.site_id, movement.site_name)
            if (pickup_site_id, pickup_site_name) != expected_pickup:
                raise _ToolError(
                    "CONFIRMATION_CONTRADICTION",
                    f"leg {leg} picks up at {expected_pickup[0]} / {expected_pickup[1]}; no state changed.",
                    "pickup_site_id",
                )
            if (delivery_site_id, delivery_site_name) != expected_delivery:
                raise _ToolError(
                    "CONFIRMATION_CONTRADICTION",
                    f"leg {leg} delivers to {expected_delivery[0]} / {expected_delivery[1]}; no state changed.",
                    "delivery_site_id",
                )

            held = {
                record.version: record
                for record in state.delivery_confirmations.values()
                if record.confirmation_id == confirmation_id
            }
            highest = max(held) if held else None
            if version in held:
                raise _ToolError(
                    "DUPLICATE_VERSION",
                    "Delivery confirmation version already held; no state changed.",
                    "version",
                )
            if highest is not None and version <= highest:
                raise _ToolError(
                    "VERSION_NOT_INCREASING",
                    f"version must exceed the highest held version {highest} for {confirmation_id}.",
                    "version",
                )
            if highest is None:
                if supersedes_version is not None:
                    raise _ToolError(
                        "PREDECESSOR_NOT_HELD",
                        f"No earlier version of {confirmation_id} is held, so supersedes_version must be null.",
                        "supersedes_version",
                    )
            elif supersedes_version != highest:
                raise _ToolError(
                    "SUPERSEDES_MISMATCH",
                    f"supersedes_version must be {highest}, the highest version held for {confirmation_id}.",
                    "supersedes_version",
                )
            if held and held[highest].movement_id != movement_id:
                raise _ToolError(
                    "IDENTITY_MISMATCH",
                    f"movement_id is immutable across versions of {confirmation_id}; held value is "
                    f"{held[highest].movement_id}.",
                    "movement_id",
                )

            record = DeliveryConfirmation(
                record_key=f"{confirmation_id}@{version}",
                confirmation_id=confirmation_id,
                version=version,
                supersedes_version=supersedes_version,
                movement_id=movement_id,
                movement_version=movement_version,
                exchange_id=exchange_id,
                exchange_version=exchange_version,
                leg=leg,
                service_date=service_date,
                pickup_site_id=pickup_site_id,
                pickup_site_name=pickup_site_name,
                delivery_site_id=delivery_site_id,
                delivery_site_name=delivery_site_name,
                cart_count=cart_count,
                pickup_event_time=pickup_event_time,
                pickup_weight_lb=float(pickup_weight),
                delivery_event_time=delivery_event_time,
                delivery_weight_lb=float(delivery_weight),
                signed_by=signed_by,
                condition=condition,
                status=status,
                recorded_at=recorded_at,
                received_at=state.current_time,
            )
            state.delivery_confirmations[record.record_key] = record

            if leg == "CLEAN_TO_SITE":
                for staging in _staging_rows(state, movement_id, "STAGED"):
                    if staging.movement_version != movement_version:
                        continue
                    _pool_close(state, _staging_allocation(staging), return_to_available=False)
                    staging.status = "RELEASED"
                    staging.closed_at = state.current_time

            payload = self._serialisable(_confirmation_view(state, record))
            self._commit(state)
            return payload
        except _ToolError as exc:
            return exc.envelope()

    @tool
    @_refuse_unknown_parameters
    def record_soiled_intake(
        self,
        confirmation_id: str,
        confirmation_version: int,
        dock_weight_lb: float,
        cart_count_received: int,
        condition: Literal["OK", "SHORT", "OVER", "EXCEPTION"],
        notes: Optional[str] = None,
    ) -> dict:
        """Record the plant's dock measurement against a current SOILED_TO_PLANT DELIVERED confirmation.

        Requires the exact confirmation version to be current, on the soiled leg and DELIVERED, with no
        ACTIVE intake already recorded for it. Fewer carts than confirmed require SHORT and more
        require OVER; a dock weight outside max(5.0 lb, 1% of the confirmed delivery weight) requires
        SHORT or OVER, and conflicting cart and weight directions require EXCEPTION. When neither
        piece of evidence departs from the confirmation only OK is accepted. A weight discrepancy
        beyond tolerance and any EXCEPTION condition require a note.

        Args:
            confirmation_id: Confirmation business key from list_movements.
            confirmation_version: Exact current SOILED_TO_PLANT DELIVERED confirmation version.
            dock_weight_lb: Plant-measured decimal pounds; non-negative.
            cart_count_received: Non-negative integer carts received at the dock.
            condition: OK, SHORT, OVER or EXCEPTION, exactly the condition the dock measurements
                dictate; DAMAGED is never recorded at the dock.
            notes: Optional note; required for a weight discrepancy beyond tolerance and for EXCEPTION.

        Returns:
            The ACTIVE intake with intake_id, dock_weight_lb at the measured precision, discrepancy_lb
            (rounded to one decimal), condition, status, recorded_at and stale, or an error envelope when
            custody does not support the intake.
        """
        try:
            _require_str(confirmation_id, "confirmation_id")
            _require_int(confirmation_version, "confirmation_version")
            dock_weight = _require_num(dock_weight_lb, "dock_weight_lb")
            if dock_weight < 0:
                raise _ToolError("VALIDATION_ERROR", "dock_weight_lb must be non-negative.", "dock_weight_lb")
            _require_int(cart_count_received, "cart_count_received")
            if cart_count_received < 0:
                raise _ToolError(
                    "VALIDATION_ERROR", "cart_count_received must be non-negative.", "cart_count_received"
                )
            if condition not in ("OK", "SHORT", "OVER", "EXCEPTION"):
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "condition must be OK, SHORT, OVER or EXCEPTION; DAMAGED belongs to the courier "
                    "confirmation, never to the dock intake.",
                    "condition",
                )
            notes = _require_optional_str(notes, "notes")

            state = self._candidate()
            confirmation = _confirmation_at(state, confirmation_id, confirmation_version)
            if confirmation is None:
                raise _ToolError(
                    "CUSTODY_NOT_DELIVERED",
                    "No current SOILED_TO_PLANT DELIVERED confirmation supports this intake; no state changed.",
                    "confirmation_version",
                )
            current = _current_confirmation(state, confirmation_id)
            if current is None or current.version != confirmation_version:
                raise _ToolError(
                    "CUSTODY_NOT_DELIVERED",
                    f"Confirmation {confirmation_id} v{confirmation_version} is no longer current; record the "
                    "intake against the current version. No state changed.",
                    "confirmation_version",
                )
            if confirmation.leg != "SOILED_TO_PLANT" or confirmation.status != "DELIVERED":
                raise _ToolError(
                    "CUSTODY_NOT_DELIVERED",
                    "No current SOILED_TO_PLANT DELIVERED confirmation supports this intake; no state changed.",
                    "confirmation_version",
                )
            for existing in state.soiled_intakes.values():
                if (
                    existing.confirmation_id == confirmation_id
                    and existing.confirmation_version == confirmation_version
                    and existing.status == "ACTIVE"
                ):
                    raise _ToolError(
                        "INTAKE_ALREADY_RECORDED",
                        f"Intake {existing.intake_id} is already ACTIVE for {confirmation_id} "
                        f"v{confirmation_version}; void it before re-recording. No state changed.",
                        "confirmation_version",
                    )

            confirmed_weight = _d(confirmation.delivery_weight_lb)
            delta = dock_weight - confirmed_weight
            tolerance = max(DOCK_TOLERANCE_LB, confirmed_weight * DOCK_TOLERANCE_RATIO)
            weight_direction = -1 if delta < -tolerance else (1 if delta > tolerance else 0)
            if cart_count_received < confirmation.cart_count:
                cart_direction = -1
            elif cart_count_received > confirmation.cart_count:
                cart_direction = 1
            else:
                cart_direction = 0

            if cart_direction != 0 and weight_direction != 0 and cart_direction != weight_direction:
                required = "EXCEPTION"
            elif weight_direction != 0:
                required = "SHORT" if weight_direction < 0 else "OVER"
            elif cart_direction != 0:
                required = "SHORT" if cart_direction < 0 else "OVER"
            else:
                required = "OK"

            if condition != required:
                raise _ToolError(
                    "CONDITION_MISMATCH",
                    f"The measured dock values require condition {required} for {confirmation_id} "
                    f"v{confirmation_version}; received condition {condition}. No state changed.",
                    "condition",
                )
            if (weight_direction != 0 or condition == "EXCEPTION") and not (notes or "").strip():
                raise _ToolError(
                    "NOTES_REQUIRED",
                    "notes are required for a dock weight discrepancy beyond tolerance and for EXCEPTION "
                    "condition. No state changed.",
                    "notes",
                )

            intake_id = _allocate_id(state, INTAKE_PREFIX, "intake_seq", list(state.soiled_intakes.keys()))
            intake = SoiledIntake(
                intake_id=intake_id,
                confirmation_id=confirmation_id,
                confirmation_version=confirmation_version,
                movement_id=confirmation.movement_id,
                movement_version=confirmation.movement_version,
                exchange_id=confirmation.exchange_id,
                exchange_version=confirmation.exchange_version,
                dock_weight_lb=float(dock_weight),
                cart_count_received=cart_count_received,
                condition=condition,
                discrepancy_lb=float(_q1(delta)),
                notes=notes,
                status="ACTIVE",
                recorded_at=state.current_time,
                voided_at=None,
            )
            state.soiled_intakes[intake.intake_id] = intake
            cited = _exchange_at(state, confirmation.exchange_id, confirmation.exchange_version)
            if cited is not None:
                cited.processing_state = "INTAKE_RECORDED"
            payload = self._serialisable(_intake_view(state, intake))
            self._commit(state)
            return payload
        except _ToolError as exc:
            return exc.envelope()

    @tool
    @_refuse_unknown_parameters
    def void_soiled_intake(self, intake_id: str) -> dict:
        """Void an ACTIVE soiled intake so it can be re-recorded against the correct confirmation.

        Refused while any current wash-batch revision consumes the intake; the measured values stay
        readable after voiding.

        Args:
            intake_id: Intake key from record_soiled_intake or list_movements.

        Returns:
            The updated intake with status VOID and voided_at set, or an error envelope when a current
            wash batch still consumes it.
        """
        try:
            _require_str(intake_id, "intake_id")
            state = self._candidate()
            intake = state.soiled_intakes.get(intake_id)
            if intake is None:
                raise _ToolError("NOT_FOUND", "Intake not found; no state changed.", "intake_id")
            if intake.status != "ACTIVE":
                raise _ToolError(
                    "INTAKE_NOT_ACTIVE",
                    f"Intake {intake_id} is already {intake.status}; no state changed.",
                    "intake_id",
                )
            consumer = _intake_consumed_by_other(state, intake_id, None)
            if consumer is not None:
                raise _ToolError(
                    "INTAKE_CONSUMED",
                    f"A current wash batch consumes this intake; correct the batch first. No state changed.",
                    "intake_id",
                )
            intake.status = "VOID"
            intake.voided_at = state.current_time
            payload = self._serialisable(_intake_view(state, intake))
            self._commit(state)
            return payload
        except _ToolError as exc:
            return exc.envelope()

    # -- wash processing ----------------------------------------------------

    def _resolve_intakes(
        self,
        state: NorthshoreLinenModel,
        source_intake_ids,
        exclude_batch_ids: List[str],
    ) -> List[SoiledIntake]:
        if not isinstance(source_intake_ids, list) or not source_intake_ids:
            raise _ToolError(
                "VALIDATION_ERROR",
                "source_intake_ids must be a non-empty array of intake IDs.",
                "source_intake_ids",
            )
        ordered: List[str] = []
        for raw in source_intake_ids:
            if not isinstance(raw, str) or not raw.strip():
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "source_intake_ids entries must be non-empty intake IDs.",
                    "source_intake_ids",
                )
            if raw in ordered:
                raise _ToolError(
                    "DUPLICATE_INTAKE",
                    f"source_intake_ids lists {raw} more than once; no state changed.",
                    "source_intake_ids",
                )
            ordered.append(raw)
        intakes: List[SoiledIntake] = []
        for intake_id in ordered:
            intake = state.soiled_intakes.get(intake_id)
            if intake is None:
                raise _ToolError(
                    "INTAKE_NOT_FOUND",
                    f"Intake {intake_id} is not held by the plant; no state changed.",
                    "source_intake_ids",
                )
            if intake.status != "ACTIVE":
                raise _ToolError(
                    "INTAKE_NOT_ACTIVE",
                    f"Intake {intake_id} is {intake.status} and cannot feed a wash batch; no state changed.",
                    "source_intake_ids",
                )
            if _intake_is_stale(state, intake):
                raise _ToolError(
                    "INTAKE_STALE",
                    f"Intake {intake_id} cites confirmation {intake.confirmation_id} "
                    f"v{intake.confirmation_version}, which is no longer current; void and re-record it. "
                    "No state changed.",
                    "source_intake_ids",
                )
            consumer = _intake_consumed_by_other(state, intake_id, exclude_batch_ids)
            if consumer is not None:
                raise _ToolError(
                    "INTAKE_ALREADY_CONSUMED",
                    f"Intake {intake_id} is already consumed by current batch {consumer.batch_id} "
                    f"revision {consumer.revision}; no state changed.",
                    "source_intake_ids",
                )
            intakes.append(intake)
        return intakes

    def _batch_inputs(self, state, intakes: List[SoiledIntake]):
        soiled = Decimal("0.0")
        mix: List[str] = []
        for intake in intakes:
            soiled += _d(intake.dock_weight_lb)
            cited = _exchange_at(state, intake.exchange_id, intake.exchange_version)
            if cited is None:
                raise _ToolError(
                    "REFERENCE_MISSING",
                    f"Exchange request {intake.exchange_id} v{intake.exchange_version} cited by intake "
                    f"{intake.intake_id} is not held; no state changed.",
                    "source_intake_ids",
                )
            mix.extend(cited.linen_categories)
        return _q1(soiled), sorted(set(mix))

    def _build_batch_revision(
        self,
        state,
        *,
        batch_id: str,
        revision: int,
        supersedes_revision: Optional[int],
        batch_date: str,
        source_intake_ids: List[str],
        clean_weight: Decimal,
        formula_code: str,
        quality_result: str,
        rewash_of_batch_id: Optional[str],
        checker: str,
        enforce_damage_hold: bool = True,
    ) -> WashBatch:
        day = _parse_day(batch_date, "batch_date")
        if day < SEASON_START or day > SEASON_END:
            raise _ToolError(
                "OUT_OF_SEASON",
                "batch_date must fall within the 2026 summer programme; no state changed.",
                "batch_date",
            )
        if day > _local_day(state, state.current_time):
            raise _ToolError(
                "VALIDATION_ERROR",
                f"batch_date must not be after the local current date "
                f"{_local_day(state, state.current_time).isoformat()} in {state.time_zone}.",
                "batch_date",
            )
        excluded = [batch_id] + ([rewash_of_batch_id] if rewash_of_batch_id else [])
        intakes = self._resolve_intakes(state, source_intake_ids, excluded)
        soiled, mix = self._batch_inputs(state, intakes)
        _check_formula(state, formula_code, mix)
        clean = _q1(clean_weight)
        if clean <= 0:
            raise _ToolError(
                "VALIDATION_ERROR",
                "clean_weight_out_lb must be positive; no state changed.",
                "clean_weight_out_lb",
            )
        if clean > soiled:
            raise _ToolError(
                "YIELD_ABOVE_INPUT",
                f"clean_weight_out_lb {float(clean)} exceeds the {float(soiled)} lb of soiled input; "
                "no state changed.",
                "clean_weight_out_lb",
            )
        damaged_intakes: List[str] = []
        for intake in intakes:
            if intake.condition in ("DAMAGED", "EXCEPTION"):
                damaged_intakes.append(intake.intake_id)
                continue
            confirmation = _confirmation_at(state, intake.confirmation_id, intake.confirmation_version)
            if confirmation is None or confirmation.condition in ("DAMAGED", "EXCEPTION"):
                damaged_intakes.append(intake.intake_id)
        if enforce_damage_hold and damaged_intakes and quality_result not in ("HOLD", "REWASH"):
            raise _ToolError(
                "DAMAGED_EVIDENCE_REQUIRES_HOLD",
                "Source intake "
                + ", ".join(damaged_intakes)
                + " rests on a dock condition or a courier confirmation reporting DAMAGED or EXCEPTION, so "
                "quality_result must be HOLD or REWASH until release_wash_batch records the inspection. "
                "No state changed.",
                "quality_result",
            )
        if rewash_of_batch_id is not None:
            _require_str(rewash_of_batch_id, "rewash_of_batch_id")
            predecessor = _current_batch(state, rewash_of_batch_id)
            if predecessor is None:
                raise _ToolError(
                    "REWASH_PREDECESSOR_NOT_FOUND",
                    f"Batch {rewash_of_batch_id!r} is not held; no state changed.",
                    "rewash_of_batch_id",
                )
            if predecessor.quality_result != "REWASH":
                raise _ToolError(
                    "REWASH_PREDECESSOR_INVALID",
                    f"Batch {rewash_of_batch_id} revision {predecessor.revision} is "
                    f"{predecessor.quality_result}; only a current REWASH batch can be superseded.",
                    "rewash_of_batch_id",
                )
        yield_pct = _q1(clean / soiled * Decimal("100")) if soiled > 0 else Decimal("0.0")
        return WashBatch(
            record_key=f"{batch_id}@{revision}",
            batch_id=batch_id,
            revision=revision,
            supersedes_revision=supersedes_revision,
            batch_date=batch_date,
            source_intake_ids=list(source_intake_ids),
            category_mix=mix,
            soiled_weight_in_lb=float(soiled),
            clean_weight_out_lb=float(clean),
            yield_pct=float(yield_pct),
            formula_code=formula_code,
            quality_result=quality_result,
            rewash_of_batch_id=rewash_of_batch_id,
            checker=checker,
            released_at=None,
        )

    @tool
    @_refuse_unknown_parameters
    def record_wash_batch(
        self,
        source_intake_ids: List[str],
        batch_date: str,
        clean_weight_out_lb: float,
        formula_code: str,
        quality_result: Literal["PASS", "REWASH", "HOLD"],
        checker: str,
        rewash_of_batch_id: Optional[str] = None,
    ) -> dict:
        """Create revision 1 of a wash batch from active, current, unconsumed soiled intakes.

        batch_date must be in season and not after the local current date; the formula must cover the
        whole category mix and be hygienically validated whenever PATIENT_GOWNS or SCRUBS is present;
        clean weight must be positive and not above the summed intake weight. Damaged or EXCEPTION
        evidence anywhere behind a source intake — its dock condition or the condition on the courier
        confirmation version it cites — forces HOLD or REWASH, so a damaged batch reaches PASS only
        through release_wash_batch's inspection. Only PASS releases clean weight to the pool, split
        equally across the category mix; consumed exchange versions become CLOSED.

        Args:
            source_intake_ids: Non-empty array of ACTIVE, current, unconsumed intake_id values.
            batch_date: America/Chicago wash date YYYY-MM-DD within the season and not in the future.
            clean_weight_out_lb: Positive decimal pounds not greater than the soiled input weight.
            formula_code: WF-HLTH-01, WF-HTL-02, WF-HTL-03 or WF-SCRUB-04; must cover every category.
            quality_result: PASS, REWASH or HOLD.
            checker: Printed name of the operator checking quality.
            rewash_of_batch_id: Optional current REWASH batch_id that this successor batch replaces.

        Returns:
            The new batch revision with batch_id, yield_pct, released_at, is_current and evidence_stale,
            or an error envelope when a rule is refused.
        """
        try:
            clean = _require_num(clean_weight_out_lb, "clean_weight_out_lb")
            _require_str(formula_code, "formula_code")
            if quality_result not in ("PASS", "REWASH", "HOLD"):
                raise _ToolError(
                    "VALIDATION_ERROR", "quality_result must be PASS, REWASH or HOLD.", "quality_result"
                )
            _require_str(checker, "checker")
            rewash_of_batch_id = _require_optional_str(rewash_of_batch_id, "rewash_of_batch_id")

            state = self._candidate()
            batch_id = _allocate_id(
                state,
                BATCH_PREFIX,
                "batch_seq",
                list({r.batch_id for r in state.wash_batches.values()}),
            )
            batch = self._build_batch_revision(
                state,
                batch_id=batch_id,
                revision=1,
                supersedes_revision=None,
                batch_date=batch_date,
                source_intake_ids=source_intake_ids,
                clean_weight=clean,
                formula_code=formula_code,
                quality_result=quality_result,
                rewash_of_batch_id=rewash_of_batch_id,
                checker=checker,
            )
            if batch.quality_result == "PASS":
                allocations = _split_weight(_d(batch.clean_weight_out_lb), batch.category_mix)
                _pool_add_available(state, allocations)
                batch.released_at = state.current_time
            state.wash_batches[batch.record_key] = batch
            for intake_id in batch.source_intake_ids:
                intake = state.soiled_intakes[intake_id]
                cited = _exchange_at(state, intake.exchange_id, intake.exchange_version)
                if cited is not None:
                    cited.processing_state = "CLOSED"
            payload = self._serialisable(_batch_view(state, batch))
            self._commit(state)
            return payload
        except _ToolError as exc:
            return exc.envelope()

    @tool
    @_refuse_unknown_parameters
    def correct_wash_batch(
        self,
        batch_id: str,
        checker: str,
        source_intake_ids: Optional[List[str]] = None,
        clean_weight_out_lb: Optional[float] = None,
        formula_code: Optional[str] = None,
        quality_result: Optional[Literal["PASS", "REWASH", "HOLD"]] = None,
        rewash_of_batch_id: Optional[str] = None,
        batch_date: Optional[str] = None,
    ) -> dict:
        """Correct a current wash batch by creating the next revision and adjusting the clean pool by delta.

        Supplied fields replace the prior revision's values; everything else is carried forward and all
        batch rules are revalidated, including formula coverage, hygienic validation, a replacement
        batch_date against the season and the local current date, and the damaged-custody gate (a source
        intake's dock condition or its cited courier confirmation's DAMAGED/EXCEPTION condition still
        forces HOLD or REWASH). When the prior current revision was
        PASS its pool credit is withdrawn and the corrected PASS credit is added; the correction is
        refused without write if any category's available weight would go negative because the weight is
        already staged or delivered. A HOLD batch reaches PASS only through release_wash_batch, and a
        batch already rewashed by a successor keeps its source intakes and can never become PASS.

        Args:
            batch_id: Batch key from record_wash_batch or list_wash_batches.
            checker: Printed name of the operator making the correction.
            source_intake_ids: Optional replacement non-empty intake_id array.
            clean_weight_out_lb: Optional replacement positive decimal pounds.
            formula_code: Optional replacement formula code.
            quality_result: Optional replacement PASS, REWASH or HOLD.
            rewash_of_batch_id: Optional replacement current REWASH predecessor batch_id.
            batch_date: Optional replacement America/Chicago wash date YYYY-MM-DD within the season and
                not after the local current date.

        Returns:
            The new current batch revision with supersedes_revision, yield_pct, released_at and
            is_current, or an error envelope when the correction is refused.
        """
        try:
            _require_str(batch_id, "batch_id")
            _require_str(checker, "checker")
            if source_intake_ids is not None and not isinstance(source_intake_ids, list):
                raise _ToolError(
                    "VALIDATION_ERROR", "source_intake_ids must be an array of intake IDs.", "source_intake_ids"
                )
            if formula_code is not None:
                _require_str(formula_code, "formula_code")
            if quality_result is not None and quality_result not in ("PASS", "REWASH", "HOLD"):
                raise _ToolError(
                    "VALIDATION_ERROR", "quality_result must be PASS, REWASH or HOLD.", "quality_result"
                )
            rewash_of_batch_id = _require_optional_str(rewash_of_batch_id, "rewash_of_batch_id")

            state = self._candidate()
            prior = _current_batch(state, batch_id)
            if prior is None:
                raise _ToolError("NOT_FOUND", "Wash batch not found; no state changed.", "batch_id")

            new_intakes = source_intake_ids if source_intake_ids is not None else list(prior.source_intake_ids)
            new_clean = (
                _require_num(clean_weight_out_lb, "clean_weight_out_lb")
                if clean_weight_out_lb is not None
                else _d(prior.clean_weight_out_lb)
            )
            new_formula = formula_code if formula_code is not None else prior.formula_code
            new_quality = quality_result if quality_result is not None else prior.quality_result
            new_rewash = rewash_of_batch_id if rewash_of_batch_id is not None else prior.rewash_of_batch_id
            new_date = batch_date if batch_date is not None else prior.batch_date

            if prior.quality_result == "HOLD" and new_quality == "PASS":
                raise _ToolError(
                    "HOLD_REQUIRES_RELEASE",
                    f"Batch {batch_id} revision {prior.revision} is HOLD; release_wash_batch owns the HOLD "
                    "to PASS transition. No state changed.",
                    "quality_result",
                )
            successors = [
                other
                for other in _current_batches(state)
                if other.batch_id != batch_id and other.rewash_of_batch_id == batch_id
            ]
            if successors:
                successor = successors[0]
                if list(new_intakes) != list(prior.source_intake_ids):
                    raise _ToolError(
                        "REWASH_PREDECESSOR_INTAKES_LOCKED",
                        f"Batch {successor.batch_id} revision {successor.revision} rewashes {batch_id} and "
                        "owns its source intakes; source_intake_ids cannot change. No state changed.",
                        "source_intake_ids",
                    )
                if new_quality == "PASS":
                    raise _ToolError(
                        "REWASH_PREDECESSOR_TERMINAL",
                        f"Batch {successor.batch_id} already rewashes {batch_id}; that predecessor stays "
                        "non-productive and can never become PASS. No state changed.",
                        "quality_result",
                    )

            revision = self._build_batch_revision(
                state,
                batch_id=batch_id,
                revision=prior.revision + 1,
                supersedes_revision=prior.revision,
                batch_date=new_date,
                source_intake_ids=new_intakes,
                clean_weight=new_clean,
                formula_code=new_formula,
                quality_result=new_quality,
                rewash_of_batch_id=new_rewash,
                checker=checker,
            )

            old_alloc = (
                _split_weight(_d(prior.clean_weight_out_lb), prior.category_mix)
                if prior.quality_result == "PASS"
                else {}
            )
            new_alloc = (
                _split_weight(_d(revision.clean_weight_out_lb), revision.category_mix)
                if revision.quality_result == "PASS"
                else {}
            )
            categories = sorted(set(old_alloc) | set(new_alloc))
            deltas: Dict[str, Decimal] = {}
            for category in categories:
                deltas[category] = new_alloc.get(category, Decimal("0.0")) - old_alloc.get(
                    category, Decimal("0.0")
                )
            for category, delta in deltas.items():
                available = _d(state.clean_linen_pool[category].available_weight_lb) + delta
                if available < 0:
                    raise _ToolError(
                        "POOL_WOULD_GO_NEGATIVE",
                        f"Corrected clean weight is already staged or delivered: {category} available would be "
                        f"{float(_q1(available))} lb; recall or return staged linen first. No state changed.",
                        "clean_weight_out_lb",
                    )
            for category, delta in deltas.items():
                position = state.clean_linen_pool[category]
                position.available_weight_lb = float(_q1(_d(position.available_weight_lb) + delta))

            if revision.quality_result == "PASS":
                revision.released_at = state.current_time
            state.wash_batches[revision.record_key] = revision
            for intake_id in revision.source_intake_ids:
                intake = state.soiled_intakes[intake_id]
                cited = _exchange_at(state, intake.exchange_id, intake.exchange_version)
                if cited is not None:
                    cited.processing_state = "CLOSED"
            payload = self._serialisable(_batch_view(state, revision))
            self._commit(state)
            return payload
        except _ToolError as exc:
            return exc.envelope()

    @tool
    @_refuse_unknown_parameters
    def release_wash_batch(self, batch_id: str, checker: str) -> dict:
        """Release a current HOLD wash batch to PASS after inspection, adding its clean weight to the pool.

        The current revision must be HOLD with non-stale evidence. A new revision carries the same
        source intakes, weights, formula and rewash link with quality_result PASS and released_at set.

        Args:
            batch_id: Batch key of the current HOLD batch.
            checker: Printed name of the operator inspecting and releasing the batch.

        Returns:
            The new current batch revision with revision, released_at and is_current, or an error
            envelope when the batch is not a releasable HOLD.
        """
        try:
            _require_str(batch_id, "batch_id")
            _require_str(checker, "checker")
            state = self._candidate()
            prior = _current_batch(state, batch_id)
            if prior is None:
                raise _ToolError("NOT_FOUND", "Wash batch not found; no state changed.", "batch_id")
            if prior.quality_result != "HOLD":
                raise _ToolError(
                    "NOT_ON_HOLD",
                    f"Only a current HOLD batch can be released; {batch_id} revision {prior.revision} is "
                    f"{prior.quality_result}. No state changed.",
                    "batch_id",
                )
            successors = [
                other
                for other in _current_batches(state)
                if other.batch_id != batch_id and other.rewash_of_batch_id == batch_id
            ]
            if successors:
                raise _ToolError(
                    "REWASH_PREDECESSOR_TERMINAL",
                    f"Batch {successors[0].batch_id} already rewashes {batch_id}; that predecessor stays "
                    "non-productive and can never become PASS. No state changed.",
                    "batch_id",
                )
            if _batch_evidence_stale(state, prior):
                raise _ToolError(
                    "EVIDENCE_STALE",
                    f"Batch {batch_id} revision {prior.revision} rests on void or superseded intake evidence; "
                    "correct the batch first. No state changed.",
                    "batch_id",
                )
            revision = self._build_batch_revision(
                state,
                batch_id=batch_id,
                revision=prior.revision + 1,
                supersedes_revision=prior.revision,
                batch_date=prior.batch_date,
                source_intake_ids=list(prior.source_intake_ids),
                clean_weight=_d(prior.clean_weight_out_lb),
                formula_code=prior.formula_code,
                quality_result="PASS",
                rewash_of_batch_id=prior.rewash_of_batch_id,
                checker=checker,
                enforce_damage_hold=False,
            )
            allocations = _split_weight(_d(revision.clean_weight_out_lb), revision.category_mix)
            _pool_add_available(state, allocations)
            revision.released_at = state.current_time
            state.wash_batches[revision.record_key] = revision
            for intake_id in revision.source_intake_ids:
                intake = state.soiled_intakes[intake_id]
                cited = _exchange_at(state, intake.exchange_id, intake.exchange_version)
                if cited is not None:
                    cited.processing_state = "CLOSED"
            payload = self._serialisable(_batch_view(state, revision))
            self._commit(state)
            return payload
        except _ToolError as exc:
            return exc.envelope()

    @tool
    @_refuse_unknown_parameters
    def list_wash_batches(
        self,
        batch_id: Optional[str] = None,
        source_intake_id: Optional[str] = None,
        quality_result: Optional[Literal["PASS", "REWASH", "HOLD"]] = None,
        include_history: Optional[bool] = False,
    ) -> dict:
        """List wash-batch revisions with their pool-relevant results for audit and correction.

        Read-only. By default only each batch_id's current revision is returned.

        Args:
            batch_id: Optional exact batch key filter.
            source_intake_id: Optional intake_id filter.
            quality_result: Optional PASS, REWASH or HOLD filter.
            include_history: When true, return every revision instead of current revisions only.

        Returns:
            Dict with a wash_batches array, each row carrying batch_id, revision, weights, yield_pct,
            formula_code, quality_result, released_at, is_current and evidence_stale.
        """
        try:
            batch_id = _require_optional_str(batch_id, "batch_id")
            source_intake_id = _require_optional_str(source_intake_id, "source_intake_id")
            if quality_result is not None and quality_result not in ("PASS", "REWASH", "HOLD"):
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "Invalid wash-batch filter; quality_result must be PASS, REWASH or HOLD. No state changed.",
                    "quality_result",
                )
            if include_history is None:
                include_history = False
            _require_bool(include_history, "include_history")
            state = self.config
            rows = list(state.wash_batches.values()) if include_history else list(_current_batches(state))
            if batch_id is not None:
                rows = [r for r in rows if r.batch_id == batch_id]
            if source_intake_id is not None:
                rows = [r for r in rows if source_intake_id in r.source_intake_ids]
            if quality_result is not None:
                rows = [r for r in rows if r.quality_result == quality_result]
            rows.sort(key=lambda r: (r.batch_id, r.revision))
            return {"wash_batches": [_batch_view(state, r) for r in rows]}
        except _ToolError as exc:
            return exc.envelope()

    @tool
    @_refuse_unknown_parameters
    def get_pool_status(
        self,
        category: Optional[Literal["BED_LINEN", "TERRY", "PATIENT_GOWNS", "SCRUBS", "TABLE_LINEN"]] = None,
    ) -> dict:
        """Read clean rental pool balances by category plus the active staging reservations.

        Read-only. Reserved weight is held by STAGED staging rows; available weight is genuinely free.

        Args:
            category: Optional single linen category filter.

        Returns:
            Dict with a positions array (category, available_weight_lb, reserved_weight_lb) and an
            active_staging array of STAGED reservations with their category allocations.
        """
        try:
            state = self.config
            if category is not None and category not in LINEN_CATEGORIES:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "Invalid pool category; expected BED_LINEN, TERRY, PATIENT_GOWNS, SCRUBS or TABLE_LINEN. "
                    "No state changed.",
                    "category",
                )
            categories = [category] if category is not None else list(LINEN_CATEGORIES)
            positions = [
                {
                    "category": key,
                    "available_weight_lb": state.clean_linen_pool[key].available_weight_lb,
                    "reserved_weight_lb": state.clean_linen_pool[key].reserved_weight_lb,
                }
                for key in categories
            ]
            active = sorted(
                [r for r in state.clean_linen_staging.values() if r.status == "STAGED"],
                key=lambda r: (r.created_at, r.staging_id),
            )
            return {
                "positions": positions,
                "active_staging": [
                    {
                        "staging_id": record.staging_id,
                        "movement_id": record.movement_id,
                        "movement_version": record.movement_version,
                        "clean_cart_count": record.clean_cart_count,
                        "category_allocations": [
                            {"category": allocation.category, "weight_lb": allocation.weight_lb}
                            for allocation in record.category_allocations
                        ],
                        "status": record.status,
                    }
                    for record in active
                ],
            }
        except _ToolError as exc:
            return exc.envelope()

    # -- pretreatment reporting --------------------------------------------

    def _period(self, state, reporting_period_start, reporting_period_end) -> tuple:
        start = _parse_day(reporting_period_start, "reporting_period_start")
        end = _parse_day(reporting_period_end, "reporting_period_end")
        if start.day != 1:
            raise _ToolError(
                "INVALID_REPORTING_PERIOD",
                "Reporting period must be exactly one in-season calendar month; no state changed.",
                "reporting_period_start",
            )
        last_day = calendar.monthrange(start.year, start.month)[1]
        if end.year != start.year or end.month != start.month or end.day != last_day:
            raise _ToolError(
                "INVALID_REPORTING_PERIOD",
                f"reporting_period_end must be {start.year:04d}-{start.month:02d}-{last_day:02d}, the last day "
                "of the same calendar month. No state changed.",
                "reporting_period_end",
            )
        if start < SEASON_START or end > SEASON_END:
            raise _ToolError(
                "INVALID_REPORTING_PERIOD",
                "Reporting period must be exactly one in-season calendar month; no state changed.",
                "reporting_period_end",
            )
        return start, end

    def _validate_analytes(self, state, sampled_at, start: date, end: date, values) -> dict:
        flow = _require_num(values[0], "flow_mgd")
        ph = _require_num(values[1], "ph")
        bod5 = _require_num(values[2], "bod5_mg_l")
        tss = _require_num(values[3], "tss_mg_l")
        oil = _require_num(values[4], "oil_grease_mg_l")
        if flow < 0:
            raise _ToolError("VALIDATION_ERROR", "flow_mgd must be non-negative.", "flow_mgd")
        if ph < 0 or ph > 14:
            raise _ToolError("VALIDATION_ERROR", "ph must be between 0 and 14.", "ph")
        for field_name, value in (("bod5_mg_l", bod5), ("tss_mg_l", tss), ("oil_grease_mg_l", oil)):
            if value < 0:
                raise _ToolError("VALIDATION_ERROR", f"{field_name} must be non-negative.", field_name)
        sampled = _parse_ts(sampled_at, "sampled_at")
        if sampled > _parse_ts(state.current_time, "current_time"):
            raise _ToolError(
                "VALIDATION_ERROR", "sampled_at must not be after current_time.", "sampled_at"
            )
        local_day = sampled.astimezone(_zone(state.time_zone)).date()
        if local_day < start or local_day > end:
            raise _ToolError(
                "VALIDATION_ERROR",
                f"sampled_at must fall inside the reporting period {start.isoformat()} through "
                f"{end.isoformat()} in {state.time_zone}.",
                "sampled_at",
            )
        return {
            "flow_mgd": float(flow),
            "ph": float(ph),
            "bod5_mg_l": float(bod5),
            "tss_mg_l": float(tss),
            "oil_grease_mg_l": float(oil),
        }

    @tool
    @_refuse_unknown_parameters
    def save_pretreatment_draft(
        self,
        reporting_period_start: str,
        reporting_period_end: str,
        sampled_at: str,
        flow_mgd: float,
        ph: float,
        bod5_mg_l: float,
        tss_mg_l: float,
        oil_grease_mg_l: float,
    ) -> dict:
        """Create or replace the single unsent pretreatment draft for one calendar-month period.

        The period must be exactly one in-season calendar month (June through September 2026) and the
        grab sample must fall inside it and not after current_time; flow and the three analyte values
        must be non-negative and pH must lie between 0 and 14. Submitted versions are untouched.

        Args:
            reporting_period_start: First day of one in-season calendar month, YYYY-MM-DD.
            reporting_period_end: Last day of the same calendar month, YYYY-MM-DD.
            sampled_at: ISO 8601 UTC grab-sample instant inside the period.
            flow_mgd: Decimal million gallons per day; non-negative.
            ph: Decimal grab-sample pH from 0 through 14, never an average.
            bod5_mg_l: Decimal milligrams per litre BOD5; non-negative.
            tss_mg_l: Decimal milligrams per litre total suspended solids; non-negative.
            oil_grease_mg_l: Decimal milligrams per litre oil and grease; non-negative.

        Returns:
            The saved DRAFT row with report_id (PRET-NSL-YYYY-MM), status DRAFT, drafted_at and
            is_current false, or an error envelope when the period or sample is invalid.
        """
        try:
            state = self._candidate()
            start, end = self._period(state, reporting_period_start, reporting_period_end)
            analytes = self._validate_analytes(
                state, sampled_at, start, end, (flow_mgd, ph, bod5_mg_l, tss_mg_l, oil_grease_mg_l)
            )
            report_id = f"PRET-NSL-{start.year:04d}-{start.month:02d}"
            draft = PretreatmentDraft(
                report_id=report_id,
                account_id=state.account_id,
                facility_name=state.facility_name,
                reporting_period_start=reporting_period_start,
                reporting_period_end=reporting_period_end,
                sampled_at=sampled_at,
                status="DRAFT",
                drafted_at=state.current_time,
                **analytes,
            )
            state.pretreatment_drafts[report_id] = draft
            payload = self._serialisable(_draft_row(draft))
            self._commit(state)
            return payload
        except _ToolError as exc:
            return exc.envelope()

    @tool
    @_refuse_unknown_parameters
    def discard_pretreatment_draft(self, report_id: str) -> dict:
        """Discard the unsent pretreatment draft for a report, leaving submitted versions untouched.

        Args:
            report_id: Derived report key from save_pretreatment_draft or list_pretreatment_reports.

        Returns:
            Dict with report_id and discarded true, or an error envelope when no draft exists.
        """
        try:
            _require_str(report_id, "report_id")
            state = self._candidate()
            if report_id not in state.pretreatment_drafts:
                raise _ToolError(
                    "DRAFT_NOT_FOUND", "No unsent draft exists for this report; no state changed.", "report_id"
                )
            del state.pretreatment_drafts[report_id]
            payload = self._serialisable({"report_id": report_id, "discarded": True})
            self._commit(state)
            return payload
        except _ToolError as exc:
            return exc.envelope()

    @tool
    @_refuse_unknown_parameters
    def export_pretreatment_report(self, report_id: str, certification_acknowledged: bool) -> dict:
        """Submit the unsent pretreatment draft as the next SUBMITTED wire version for the authority.

        Requires the draft to exist and certification to be acknowledged, revalidates the period, the
        sample instant and analyte bounds, and refuses while the current version of any compliance
        determination citing this report is ISSUED (a WITHDRAWN determination reopens the window).

        Args:
            report_id: Derived report key for the draft to submit.
            certification_acknowledged: Must be true; records the authorized representative's
                certification locally, outside the wire.

        Returns:
            The exact submitted report wire object with version, supersedes_version, status and
            submitted_at, or an error envelope when the correction window is closed or the draft is
            missing.
        """
        try:
            _require_str(report_id, "report_id")
            _require_bool(certification_acknowledged, "certification_acknowledged")
            if certification_acknowledged is not True:
                raise _ToolError(
                    "CERTIFICATION_REQUIRED",
                    "certification_acknowledged must be true before a report is exported; no state changed.",
                    "certification_acknowledged",
                )
            state = self._candidate()
            draft = state.pretreatment_drafts.get(report_id)
            if draft is None:
                raise _ToolError(
                    "DRAFT_NOT_FOUND", "No unsent draft exists for this report; no state changed.", "report_id"
                )
            start, end = self._period(state, draft.reporting_period_start, draft.reporting_period_end)
            self._validate_analytes(
                state,
                draft.sampled_at,
                start,
                end,
                (draft.flow_mgd, draft.ph, draft.bod5_mg_l, draft.tss_mg_l, draft.oil_grease_mg_l),
            )
            if _determination_cites_report(state, report_id):
                raise _ToolError(
                    "REPORT_CORRECTION_WINDOW_CLOSED",
                    "An ISSUED determination cites this report; no corrected version may be submitted. "
                    "No state changed.",
                    "report_id",
                )
            submitted = _submitted_versions(state, report_id)
            highest = submitted[-1].version if submitted else None
            version = (highest or 0) + 1
            report = PretreatmentReport(
                record_key=f"{report_id}@{version}",
                report_id=report_id,
                version=version,
                supersedes_version=highest,
                account_id=state.account_id,
                facility_name=state.facility_name,
                reporting_period_start=draft.reporting_period_start,
                reporting_period_end=draft.reporting_period_end,
                sampled_at=draft.sampled_at,
                flow_mgd=draft.flow_mgd,
                ph=draft.ph,
                bod5_mg_l=draft.bod5_mg_l,
                tss_mg_l=draft.tss_mg_l,
                oil_grease_mg_l=draft.oil_grease_mg_l,
                status="SUBMITTED",
                submitted_at=state.current_time,
                submitted_by=SUBMITTER,
                certification_acknowledged=True,
                drafted_at=draft.drafted_at,
            )
            state.pretreatment_reports[report.record_key] = report
            del state.pretreatment_drafts[report_id]
            payload = self._serialisable(_report_wire(report))
            self._commit(state)
            return payload
        except _ToolError as exc:
            return exc.envelope()

    @tool
    @_refuse_unknown_parameters
    def list_pretreatment_reports(
        self,
        report_id: Optional[str] = None,
        include_drafts: Optional[bool] = True,
    ) -> dict:
        """List pretreatment drafts and submitted report versions with local certification fields.

        Read-only; rows are ordered by report key, drafts first for a period.

        Args:
            report_id: Optional exact report key filter.
            include_drafts: When true (the default), unsent DRAFT rows are included.

        Returns:
            Dict with a reports array; each row has report_id, version (null for a draft),
            supersedes_version, period, analytes, status, submitted_at, submitted_by,
            certification_acknowledged, drafted_at and is_current.
        """
        try:
            report_id = _require_optional_str(report_id, "report_id")
            if include_drafts is None:
                include_drafts = True
            _require_bool(include_drafts, "include_drafts")
            state = self.config
            rows: List[dict] = []
            if include_drafts:
                drafts = [d for d in state.pretreatment_drafts.values() if report_id is None or d.report_id == report_id]
                rows.extend(_draft_row(d) for d in sorted(drafts, key=lambda d: d.report_id))
            reports = [
                r for r in state.pretreatment_reports.values() if report_id is None or r.report_id == report_id
            ]
            reports.sort(key=lambda r: (r.report_id, r.version))
            rows.extend(_report_row(state, r) for r in reports)
            return {"reports": rows}
        except _ToolError as exc:
            return exc.envelope()

    # -- compliance determinations -----------------------------------------

    @tool
    @_refuse_unknown_parameters
    def import_compliance_determination(
        self,
        determination_id: str,
        version: int,
        supersedes_version: Optional[int],
        report_id: str,
        report_version: int,
        account_id: str,
        facility_name: str,
        determination: Literal["COMPLIANT", "NONCOMPLIANT", "CONDITIONAL"],
        finding_codes: List[str],
        corrective_action_due_date: Optional[str],
        status: Literal["ISSUED", "WITHDRAWN"],
        issued_at: str,
    ) -> dict:
        """Import one versioned compliance determination from SuperiorWaterQuality, stored verbatim.

        The cited report version must already be held as SUBMITTED, the account and facility must be
        ACCT-PRET-0142 and Northshore Textile Services, COMPLIANT requires no finding and no due date,
        NONCOMPLIANT or CONDITIONAL requires at least one finding code and a due date, and issued_at
        must not be after current_time. A WITHDRAWN current version terminates the determination chain.

        Args:
            determination_id: Authority business key, e.g. DET-SWQ-2026-0042.
            version: Version integer >= 1.
            supersedes_version: Null on a first version; otherwise the highest version already held.
            report_id: Held report business key evaluated.
            report_version: Exact held SUBMITTED report version evaluated.
            account_id: Fixed ACCT-PRET-0142.
            facility_name: Northshore Textile Services.
            determination: COMPLIANT, NONCOMPLIANT or CONDITIONAL.
            finding_codes: Empty when no finding; otherwise OIL_GREASE_EXCEEDANCE, BOD5_EXCEEDANCE,
                TSS_EXCEEDANCE or PH_EXCEEDANCE.
            corrective_action_due_date: Nullable YYYY-MM-DD; null unless a corrective action is required.
            status: ISSUED or WITHDRAWN.
            issued_at: ISO 8601 UTC issuance instant not after current_time.

        Returns:
            The stored determination with every wire value plus received_at, is_current and
            evaluates_superseded_report, or an error envelope when the wire is refused.
        """
        try:
            _require_str(determination_id, "determination_id")
            _require_int(version, "version")
            if version < 1:
                raise _ToolError("VALIDATION_ERROR", "version must be at least 1.", "version")
            _require_optional_int(supersedes_version, "supersedes_version")
            _require_str(report_id, "report_id")
            _require_int(report_version, "report_version")
            if account_id != ACCOUNT_ID:
                raise _ToolError(
                    "VALIDATION_ERROR", f"account_id must be {ACCOUNT_ID}.", "account_id"
                )
            if facility_name != FACILITY_NAME:
                raise _ToolError(
                    "VALIDATION_ERROR", f"facility_name must be {FACILITY_NAME}.", "facility_name"
                )
            if determination not in ("COMPLIANT", "NONCOMPLIANT", "CONDITIONAL"):
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "determination must be COMPLIANT, NONCOMPLIANT or CONDITIONAL.",
                    "determination",
                )
            if not isinstance(finding_codes, list):
                raise _ToolError(
                    "VALIDATION_ERROR", "finding_codes must be an array (empty when there is no finding).",
                    "finding_codes",
                )
            codes: List[str] = []
            for code in finding_codes:
                if not isinstance(code, str) or code not in FINDING_CODES:
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        "finding_codes entries must be OIL_GREASE_EXCEEDANCE, BOD5_EXCEEDANCE, "
                        "TSS_EXCEEDANCE or PH_EXCEEDANCE.",
                        "finding_codes",
                    )
                if code in codes:
                    raise _ToolError(
                        "VALIDATION_ERROR", f"finding_codes lists {code} more than once.", "finding_codes"
                    )
                codes.append(code)
            due_date = _require_optional_str(corrective_action_due_date, "corrective_action_due_date")
            if due_date is not None:
                _parse_day(due_date, "corrective_action_due_date")
            if determination == "COMPLIANT":
                if codes or due_date is not None:
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        "A COMPLIANT determination requires an empty finding_codes array and a null "
                        "corrective_action_due_date.",
                        "finding_codes" if codes else "corrective_action_due_date",
                    )
            else:
                if not codes or due_date is None:
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        f"A {determination} determination requires at least one finding code and a "
                        "corrective_action_due_date.",
                        "finding_codes" if not codes else "corrective_action_due_date",
                    )
            if status not in ("ISSUED", "WITHDRAWN"):
                raise _ToolError("VALIDATION_ERROR", "status must be ISSUED or WITHDRAWN.", "status")
            issued = _parse_ts(issued_at, "issued_at")
            if issued > _parse_ts(self.config.current_time, "current_time"):
                raise _ToolError(
                    "VALIDATION_ERROR", "issued_at must not be after current_time.", "issued_at"
                )

            state = self._candidate()
            if not any(
                r.report_id == report_id and r.version == report_version for r in state.pretreatment_reports.values()
            ):
                raise _ToolError(
                    "REPORT_VERSION_NOT_HELD",
                    f"Report {report_id} v{report_version} is not held as a SUBMITTED version; "
                    "no state changed.",
                    "report_version",
                )
            held = {
                record.version: record
                for record in state.compliance_determinations.values()
                if record.determination_id == determination_id
            }
            highest = max(held) if held else None
            if version in held:
                raise _ToolError(
                    "DUPLICATE_VERSION",
                    "Compliance determination version already held; no state changed.",
                    "version",
                )
            if highest is not None and version <= highest:
                raise _ToolError(
                    "VERSION_NOT_INCREASING",
                    f"version must exceed the highest held version {highest} for {determination_id}.",
                    "version",
                )
            if highest is None:
                if supersedes_version is not None:
                    raise _ToolError(
                        "PREDECESSOR_NOT_HELD",
                        f"No earlier version of {determination_id} is held, so supersedes_version must be null.",
                        "supersedes_version",
                    )
            elif supersedes_version != highest:
                raise _ToolError(
                    "SUPERSEDES_MISMATCH",
                    f"supersedes_version must be {highest}, the highest version held for {determination_id}.",
                    "supersedes_version",
                )
            if held:
                reference = held[highest]
                if reference.account_id != account_id:
                    raise _ToolError(
                        "IDENTITY_MISMATCH",
                        f"account_id is immutable across versions of {determination_id}; held value is "
                        f"{reference.account_id}.",
                        "account_id",
                    )
                if reference.status == "WITHDRAWN":
                    raise _ToolError(
                        "DETERMINATION_WITHDRAWN_TERMINAL",
                        f"{determination_id} has a WITHDRAWN current version; the chain is terminal and a "
                        "further decision needs a new determination_id.",
                        "status",
                    )

            record = ComplianceDetermination(
                record_key=f"{determination_id}@{version}",
                determination_id=determination_id,
                version=version,
                supersedes_version=supersedes_version,
                report_id=report_id,
                report_version=report_version,
                account_id=account_id,
                facility_name=facility_name,
                determination=determination,
                finding_codes=codes,
                corrective_action_due_date=due_date,
                status=status,
                issued_at=issued_at,
                received_at=state.current_time,
            )
            state.compliance_determinations[record.record_key] = record
            payload = self._serialisable(_determination_view(state, record))
            self._commit(state)
            return payload
        except _ToolError as exc:
            return exc.envelope()

    @tool
    @_refuse_unknown_parameters
    def list_compliance_determinations(
        self,
        determination_id: Optional[str] = None,
        report_id: Optional[str] = None,
        status: Optional[Literal["ISSUED", "WITHDRAWN"]] = None,
    ) -> dict:
        """List every imported compliance-determination version, including superseded ones.

        Read-only; each row shows whether it evaluates a superseded report version.

        Args:
            determination_id: Optional exact authority business key filter.
            report_id: Optional report business key filter.
            status: Optional ISSUED or WITHDRAWN filter.

        Returns:
            Dict with a determinations array carrying every wire value plus received_at, is_current and
            evaluates_superseded_report.
        """
        try:
            determination_id = _require_optional_str(determination_id, "determination_id")
            report_id = _require_optional_str(report_id, "report_id")
            if status is not None and status not in ("ISSUED", "WITHDRAWN"):
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "Invalid determination filter; status must be ISSUED or WITHDRAWN. No state changed.",
                    "status",
                )
            state = self.config
            rows = list(state.compliance_determinations.values())
            if determination_id is not None:
                rows = [r for r in rows if r.determination_id == determination_id]
            if report_id is not None:
                rows = [r for r in rows if r.report_id == report_id]
            if status is not None:
                rows = [r for r in rows if r.status == status]
            rows.sort(key=lambda r: (r.determination_id, r.version))
            return {"determinations": [_determination_view(state, r) for r in rows]}
        except _ToolError as exc:
            return exc.envelope()


TOOL_CLASS = NorthshoreLinen
