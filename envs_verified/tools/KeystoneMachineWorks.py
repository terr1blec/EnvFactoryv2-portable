import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional, Tuple, TypeVar, Union
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool


VENDOR_ID = "VND-KEY-014"
VENDOR_NAME = "Keystone Machine Works LLC"
CATEGORY = "MACHINE_TOOL_SERVICE"
SITE_ID = "SITE-SAU-01"
OPENING_TIME = "2026-04-13T13:00:00+00:00"
TIME_ZONE = "America/New_York"

VendorId = Literal["VND-KEY-014"]
VendorName = Literal["Keystone Machine Works LLC"]
Category = Literal["MACHINE_TOOL_SERVICE"]
SiteId = Literal["SITE-SAU-01"]
Currency = Literal["USD"]
Unit = Literal["EA", "SHEET", "KIT", "LB"]
SafetyProgram = Literal["OSHA_1910_147"]
TimeZoneName = Literal["America/New_York"]
VoaStatus = Literal["SUBMITTED", "CORRECTED", "WITHDRAWN"]
PoStatus = Literal["ISSUED", "CORRECTED", "CANCELLED", "CLOSED"]
SrStatus = Literal["SUBMITTED", "CORRECTED", "CANCELLED"]
VisitStatus = Literal["SCHEDULED", "IN_PROGRESS", "COMPLETE", "CANCELLED"]
ShipmentStatus = Literal["SHIPPED", "CORRECTED", "CANCELLED"]
ReportStatus = Literal["COMPLETE", "CORRECTED", "VOID"]
DraftType = Literal["VENDOR_APPLICATION", "SHIPMENT_CONFIRMATION", "SERVICE_REPORT"]

DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]
DateStr = Annotated[str, Field(json_schema_extra={"format": "date"})]
JSONValue = Union[str, int, float, bool, None]

try:
    _NY_ZONE = ZoneInfo(TIME_ZONE)
except ZoneInfoNotFoundError:
    _NY_ZONE = timezone(timedelta(hours=-4))


class _ToolError(ValueError):
    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def to_dict(self) -> dict:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error}


def _pydantic_error(exc: ValidationError) -> dict:
    errors = exc.errors()
    first = errors[0] if errors else {}
    location = first.get("loc", [])
    field = ".".join(str(part) for part in location) if location else ""
    message = str(first.get("msg", "invalid value"))
    if field:
        return {"error": {"code": "invalid_argument", "message": f"{field}: {message}", "field": field}}
    return {"error": {"code": "invalid_argument", "message": message}}


def _ver_key(business_id: str, version: int) -> str:
    return f"{business_id}::{version}"


def _require_str(value: JSONValue, field: str) -> str:
    if not isinstance(value, str):
        raise _ToolError("invalid_argument", f"{field} must be a JSON string.", field)
    return value


def _require_nonempty_str(value: JSONValue, field: str) -> str:
    text = _require_str(value, field)
    if not text.strip():
        raise _ToolError("invalid_argument", f"{field} must not be empty.", field)
    return text


def _require_bool(value: JSONValue, field: str) -> bool:
    if not isinstance(value, bool):
        raise _ToolError("invalid_argument", f"{field} must be a JSON boolean.", field)
    return value


def _require_int(value: JSONValue, field: str, *, positive: bool = False, non_negative: bool = False) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _ToolError("invalid_argument", f"{field} must be a JSON integer.", field)
    if positive and value <= 0:
        raise _ToolError("invalid_argument", f"{field} must be a positive integer.", field)
    if non_negative and value < 0:
        raise _ToolError("invalid_argument", f"{field} must be zero or greater.", field)
    return value


def _require_number(
    value: JSONValue,
    field: str,
    *,
    positive: bool = False,
    non_negative: bool = False,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _ToolError("invalid_argument", f"{field} must be a JSON number.", field)
    number = float(value)
    if not math.isfinite(number):
        raise _ToolError("invalid_argument", f"{field} must be finite.", field)
    if positive and number <= 0:
        raise _ToolError("invalid_argument", f"{field} must be greater than zero.", field)
    if non_negative and number < 0:
        raise _ToolError("invalid_argument", f"{field} must be zero or greater.", field)
    return number


def _parse_dt(value: JSONValue, field: str) -> datetime:
    if not isinstance(value, str) or not value:
        raise _ToolError("invalid_argument", f"{field} must be a timezone-aware ISO 8601 date-time.", field)
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise _ToolError("invalid_argument", f"{field} must be a timezone-aware ISO 8601 date-time.", field) from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _ToolError("invalid_argument", f"{field} must include a timezone offset.", field)
    return parsed


def _parse_calendar_date(value: JSONValue, field: str) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise _ToolError("invalid_argument", f"{field} must be a calendar date in YYYY-MM-DD format.", field)
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise _ToolError("invalid_argument", f"{field} must be a valid calendar date.", field) from exc


def _zone_for(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        return _NY_ZONE


def _local_date(value: datetime, time_zone: str) -> date:
    return value.astimezone(_zone_for(time_zone)).date()


def _email_shape_ok(value: str) -> bool:
    return re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value) is not None


def _decimal(value: float) -> Decimal:
    return Decimal(str(value))


class DraftPayload(BaseModel):
    application_id: Optional[str] = Field(default=None, description="VOA business ID carried in a vendor-application draft.")
    vendor_id: Optional[str] = Field(default=None, description="Vendor ID in a VOA or shipment draft.")
    vendor_name: Optional[str] = Field(default=None, description="Vendor legal name in a VOA draft.")
    category: Optional[str] = Field(default=None, description="Vendor category in a VOA draft.")
    site_id: Optional[str] = Field(default=None, description="Site ID in a VOA draft.")
    contact_name: Optional[str] = Field(default=None, description="Vendor contact name in a VOA draft.")
    contact_email: Optional[str] = Field(default=None, description="Vendor contact email in a VOA draft.")
    insurance_carrier: Optional[str] = Field(default=None, description="Insurance carrier name in a VOA draft.")
    insurance_expiry: Optional[str] = Field(default=None, description="Insurance expiry date in a VOA draft.")
    safety_program: Optional[str] = Field(default=None, description="Safety-program code in a VOA draft.")
    w9_received: Optional[bool] = Field(default=None, description="W-9 assertion in a VOA draft.")
    purchase_order_id: Optional[str] = Field(default=None, description="PO business ID in a shipment draft.")
    purchase_order_version: Optional[int] = Field(default=None, ge=1, description="Cited PO version in a shipment draft.")
    carrier: Optional[str] = Field(default=None, description="Carrier name in a shipment draft.")
    tracking_number: Optional[str] = Field(default=None, description="Carrier tracking number, null until assigned.")
    shipped_at: Optional[str] = Field(default=None, description="Dispatch instant in a shipment draft.")
    estimated_delivery: Optional[str] = Field(default=None, description="Estimated delivery calendar date.")
    package_count: Optional[int] = Field(default=None, ge=1, description="Package count in a shipment draft.")
    total_weight_lb: Optional[float] = Field(default=None, ge=0, allow_inf_nan=False, description="Total shipment weight in pounds.")
    quantity_shipped: Optional[float] = Field(default=None, ge=0, allow_inf_nan=False, description="Quantity shipped in this shipment.")
    unit: Optional[Unit] = Field(default=None, description="Unit of measure in a shipment draft.")
    service_request_id: Optional[str] = Field(default=None, description="SR business ID in a service-report draft.")
    service_request_version: Optional[int] = Field(default=None, ge=1, description="Cited SR version in a service-report draft.")
    asset_id: Optional[str] = Field(default=None, description="Asset ID in a service-report draft.")
    technician_name: Optional[str] = Field(default=None, description="Technician name in a service-report draft.")
    arrived_at: Optional[str] = Field(default=None, description="Arrival instant in a service-report draft.")
    completed_at: Optional[str] = Field(default=None, description="Completion instant in a service-report draft.")
    work_performed: Optional[str] = Field(default=None, description="Work narrative in a service-report draft.")
    labor_hours: Optional[float] = Field(default=None, ge=0, allow_inf_nan=False, description="Actual labor hours in a service-report draft.")
    parts_amount: Optional[float] = Field(default=None, ge=0, allow_inf_nan=False, description="Parts and materials amount in USD.")
    currency: Optional[Currency] = Field(default=None, description="Currency code in a service-report draft.")
    next_service_due: Optional[str] = Field(default=None, description="Recommended next-service calendar date.")


class VendorProfile(BaseModel):
    vendor_id: VendorId = Field(..., description="Keystone vendor ID.")
    legal_name: VendorName = Field(..., description="Keystone legal name.")
    category: Category = Field(..., description="Vendor service category.")
    home_site_id: SiteId = Field(..., description="Served FoundryWorks site.")
    contact_name: str = Field(..., description="Default vendor contact name.")
    contact_email: str = Field(..., description="Default vendor contact email.")
    insurance_carrier: str = Field(..., description="Default insurance carrier.")
    insurance_expiry: str = Field(..., description="Default insurance expiry calendar date.")
    safety_program: SafetyProgram = Field(..., description="Keystone hazardous-energy control program code.")
    w9_on_file: bool = Field(..., description="Whether local IRS Form W-9 evidence is on file.")


class Technician(BaseModel):
    technician_id: str = Field(..., description="Local technician ID.")
    name: str = Field(..., description="Technician display name.")
    skills: str = Field(..., description="Technician skills description.")
    active: bool = Field(..., description="Whether the technician may be newly assigned.")


class VendorApplication(BaseModel):
    application_id: str = Field(..., description="VOA business ID, stable across corrections.")
    version: int = Field(..., ge=1, description="Positive version; highest version is current.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="Immediately prior version, null only on version 1.")
    vendor_id: VendorId = Field(..., description="Keystone vendor ID.")
    vendor_name: VendorName = Field(..., description="Keystone legal name.")
    category: Category = Field(..., description="Vendor service category.")
    site_id: SiteId = Field(..., description="FoundryWorks site.")
    submitted_at: str = Field(..., description="Timezone-aware instant when this version was submitted.")
    contact_name: str = Field(..., description="Vendor contact name.")
    contact_email: str = Field(..., description="Vendor contact email.")
    insurance_carrier: str = Field(..., description="Insurance carrier name.")
    insurance_expiry: str = Field(..., description="Insurance expiry calendar date.")
    safety_program: SafetyProgram = Field(..., description="Vendor safety-program code.")
    w9_received: bool = Field(..., description="Whether the vendor asserts W-9 evidence is present.")
    status: VoaStatus = Field(..., description="Exact VOA status enum.")


class PurchaseOrder(BaseModel):
    purchase_order_id: str = Field(..., description="PO business ID.")
    version: int = Field(..., ge=1, description="Positive version; highest version is current.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="Immediately prior version, null only on version 1.")
    request_id: str = Field(..., description="Opaque purchase-request citation.")
    request_version: int = Field(..., ge=1, description="Version of the cited purchase request.")
    vendor_id: VendorId = Field(..., description="Vendor ID addressed by the PO.")
    vendor_name: VendorName = Field(..., description="Vendor legal name.")
    project_id: str = Field(..., description="Shared project code.")
    ship_to_site_id: SiteId = Field(..., description="FoundryWorks ship-to site.")
    line_description: str = Field(..., description="Goods or services line description.")
    quantity: float = Field(..., allow_inf_nan=False, description="Ordered decimal quantity.")
    unit: Unit = Field(..., description="Unit of measure.")
    unit_price: float = Field(..., allow_inf_nan=False, description="Decimal USD unit price.")
    amount: float = Field(..., allow_inf_nan=False, description="Decimal USD PO amount as received.")
    currency: Currency = Field(..., description="Currency code.")
    payment_terms: str = Field(..., description="Producer-supplied payment terms.")
    promised_ship_date: str = Field(..., description="Promised ship calendar date.")
    status: PoStatus = Field(..., description="Exact PO status enum.")
    issued_at: str = Field(..., description="Timezone-aware PO issuance instant.")


class ServiceRequest(BaseModel):
    service_request_id: str = Field(..., description="SR business ID.")
    version: int = Field(..., ge=1, description="Positive version; highest version is current.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="Immediately prior version, null only on version 1.")
    project_id: str = Field(..., description="Shared project code.")
    site_id: SiteId = Field(..., description="FoundryWorks service site.")
    asset_id: str = Field(..., description="Received asset identifier; no local asset master is required.")
    vendor_id: VendorId = Field(..., description="Vendor ID addressed by the request.")
    approval_id: str = Field(..., description="Opaque cited approval ID; not validated by Keystone.")
    approval_version: int = Field(..., ge=1, description="Opaque cited approval version.")
    problem_description: str = Field(..., description="Reported problem description.")
    requested_start: str = Field(..., description="Requested service-window start instant.")
    requested_end: str = Field(..., description="Requested service-window end instant.")
    priority: str = Field(..., description="Producer-supplied priority value.")
    status: SrStatus = Field(..., description="Exact SR status enum.")
    submitted_at: str = Field(..., description="Timezone-aware SR submission instant.")


class ServiceVisit(BaseModel):
    visit_id: str = Field(..., description="Local visit identifier.")
    service_request_id: str = Field(..., description="SR business ID accepted for this visit.")
    service_request_version: int = Field(..., ge=1, description="Exact SR version accepted for this visit.")
    technician_id: str = Field(..., description="Assigned local technician ID.")
    scheduled_start: str = Field(..., description="Scheduled start instant.")
    scheduled_end: str = Field(..., description="Scheduled end instant.")
    arrived_at: Optional[str] = Field(default=None, description="Actual arrival instant, null until recorded.")
    completed_at: Optional[str] = Field(default=None, description="Actual completion instant, null until recorded.")
    status: VisitStatus = Field(..., description="Local visit status.")
    cancellation_reason: Optional[str] = Field(default=None, description="Local cancellation reason, null unless cancelled.")
    cancelled_at: Optional[str] = Field(default=None, description="Cancellation instant, null unless cancelled.")


class ShipmentConfirmation(BaseModel):
    shipment_id: str = Field(..., description="Shipment business ID.")
    version: int = Field(..., ge=1, description="Positive version; highest version is current.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="Immediately prior version, null only on version 1.")
    purchase_order_id: str = Field(..., description="Cited PO business ID.")
    purchase_order_version: int = Field(..., ge=1, description="Cited PO version.")
    vendor_id: VendorId = Field(..., description="Keystone vendor ID.")
    carrier: str = Field(..., description="Carrier name.")
    tracking_number: Optional[str] = Field(default=None, description="Carrier tracking number, null until assigned.")
    shipped_at: str = Field(..., description="Actual dispatch instant.")
    estimated_delivery: str = Field(..., description="Estimated delivery calendar date.")
    package_count: int = Field(..., ge=1, description="Package count.")
    total_weight_lb: float = Field(..., ge=0, allow_inf_nan=False, description="Total shipment weight in pounds.")
    quantity_shipped: float = Field(..., ge=0, allow_inf_nan=False, description="Quantity shipped in this shipment.")
    unit: Unit = Field(..., description="Unit of measure, matching the cited PO.")
    status: ShipmentStatus = Field(..., description="Exact shipment status enum.")


class ServiceReport(BaseModel):
    service_report_id: str = Field(..., description="Service-report business ID.")
    version: int = Field(..., ge=1, description="Positive version; highest version is current.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="Immediately prior version, null only on version 1.")
    service_request_id: str = Field(..., description="Cited SR business ID.")
    service_request_version: int = Field(..., ge=1, description="Exact cited SR version.")
    asset_id: str = Field(..., description="Asset ID, matching the cited SR version.")
    technician_name: str = Field(..., description="Technician who performed the work.")
    arrived_at: str = Field(..., description="Actual arrival instant.")
    completed_at: str = Field(..., description="Actual completion instant.")
    work_performed: str = Field(..., description="Narrative of work performed.")
    labor_hours: float = Field(..., ge=0, allow_inf_nan=False, description="Actual labor hours.")
    parts_amount: float = Field(..., ge=0, allow_inf_nan=False, description="Parts and materials amount in USD.")
    currency: Currency = Field(..., description="Currency code.")
    status: ReportStatus = Field(..., description="Exact service-report status enum.")
    next_service_due: str = Field(..., description="Recommended next-service calendar date.")
    local_visit_id: str = Field(..., description="Local visit link retained outside the wire.")


class LocalDraft(BaseModel):
    draft_id: str = Field(..., description="Local draft identifier.")
    draft_type: DraftType = Field(..., description="Draft type.")
    business_id: Optional[str] = Field(default=None, description="Target business ID, null only if not yet allocated.")
    base_version: Optional[int] = Field(default=None, ge=1, description="Current target version for a correction, cancellation, or void.")
    payload: DraftPayload = Field(..., description="Proposed wire values excluding version, supersedes_version, status, and generated export timestamps.")
    created_at: str = Field(..., description="Current_time when the draft was first created.")
    updated_at: str = Field(..., description="Current_time when the draft was last saved.")
    local_visit_id: Optional[str] = Field(default=None, description="Local completed-visit link for a service-report draft.")


def _opening_profile() -> Dict[str, VendorProfile]:
    profile = VendorProfile(
        vendor_id=VENDOR_ID,
        legal_name=VENDOR_NAME,
        category=CATEGORY,
        home_site_id=SITE_ID,
        contact_name="Marisol Vega",
        contact_email="mvega@keystonemachine.example",
        insurance_carrier="Harleysville Mutual",
        insurance_expiry="2027-01-31",
        safety_program="OSHA_1910_147",
        w9_on_file=True,
    )
    return {profile.vendor_id: profile}


def _opening_technicians() -> Dict[str, Technician]:
    tech = Technician(
        technician_id="TECH-001",
        name="D. Okafor",
        skills="Hydraulic press-brake and LOTO hardware field service",
        active=True,
    )
    return {tech.technician_id: tech}


def _opening_voas() -> Dict[str, VendorApplication]:
    application = VendorApplication(
        application_id="VOA-2026-0042",
        version=1,
        supersedes_version=None,
        vendor_id=VENDOR_ID,
        vendor_name=VENDOR_NAME,
        category=CATEGORY,
        site_id=SITE_ID,
        submitted_at="2026-04-10T18:22:00Z",
        contact_name="Marisol Vega",
        contact_email="mvega@keystonemachine.example",
        insurance_carrier="Harleysville Mutual",
        insurance_expiry="2027-01-31",
        safety_program="OSHA_1910_147",
        w9_received=True,
        status="SUBMITTED",
    )
    return {_ver_key(application.application_id, application.version): application}


class MainModel(BaseModel):
    current_time: str = Field(default=OPENING_TIME, description="Runtime-owned current instant.")
    time_zone: TimeZoneName = Field(default=TIME_ZONE, description="IANA time zone used for all calendar-date interpretation.")
    vendor_profile: Dict[str, VendorProfile] = Field(default_factory=_opening_profile, description="Local Keystone vendor identity and evidence.")
    technicians: Dict[str, Technician] = Field(default_factory=_opening_technicians, description="Local technician roster.")
    vendor_applications: Dict[str, VendorApplication] = Field(default_factory=_opening_voas, description="All sent VOA versions.")
    purchase_orders: Dict[str, PurchaseOrder] = Field(default_factory=dict, description="All imported PO versions.")
    service_requests: Dict[str, ServiceRequest] = Field(default_factory=dict, description="All imported SR versions.")
    service_visits: Dict[str, ServiceVisit] = Field(default_factory=dict, description="Local service visits.")
    shipments: Dict[str, ShipmentConfirmation] = Field(default_factory=dict, description="All sent shipment-confirmation versions.")
    service_reports: Dict[str, ServiceReport] = Field(default_factory=dict, description="All sent service-report versions.")
    drafts: Dict[str, LocalDraft] = Field(default_factory=dict, description="Unsent local drafts.")
    voa_seq: int = Field(default=0, ge=0, description="Last allocated VOA numeric suffix.")
    shipment_seq: int = Field(default=0, ge=0, description="Last allocated shipment numeric suffix.")
    service_report_seq: int = Field(default=0, ge=0, description="Last allocated service-report numeric suffix.")
    visit_seq: int = Field(default=0, ge=0, description="Last allocated visit numeric suffix.")
    draft_seq: int = Field(default=0, ge=0, description="Last allocated draft numeric suffix.")


T = TypeVar("T")


def _matching(rows: Dict[str, T], id_field: str, business_id: str) -> List[T]:
    return [row for row in rows.values() if getattr(row, id_field) == business_id]


def _current_record(rows: Dict[str, T], id_field: str, business_id: str) -> Optional[T]:
    matches = _matching(rows, id_field, business_id)
    if not matches:
        return None
    return max(matches, key=lambda row: getattr(row, "version"))


def _record_at(rows: Dict[str, T], id_field: str, business_id: str, version: int) -> Optional[T]:
    for row in rows.values():
        if getattr(row, id_field) == business_id and getattr(row, "version") == version:
            return row
    return None


def _state_now(state: MainModel) -> datetime:
    return _parse_dt(state.current_time, "current_time")


def _today_local(state: MainModel) -> date:
    return _local_date(_state_now(state), state.time_zone)


def _max_numeric_suffix(ids: set[str], pattern: str) -> int:
    highest = 0
    regex = re.compile(pattern)
    for identifier in ids:
        match = regex.fullmatch(identifier)
        if not match:
            continue
        try:
            number = int(match.group(1))
        except ValueError:
            continue
        if number > highest:
            highest = number
    return highest


def _all_voa_ids(state: MainModel) -> set[str]:
    ids: set[str] = set()
    for row in state.vendor_applications.values():
        ids.add(row.application_id)
    for draft in state.drafts.values():
        if draft.draft_type == "VENDOR_APPLICATION":
            if draft.business_id:
                ids.add(draft.business_id)
            if draft.payload.application_id:
                ids.add(draft.payload.application_id)
    return ids


def _all_shipment_ids(state: MainModel) -> set[str]:
    ids: set[str] = set()
    for row in state.shipments.values():
        ids.add(row.shipment_id)
    for draft in state.drafts.values():
        if draft.draft_type == "SHIPMENT_CONFIRMATION" and draft.business_id:
            ids.add(draft.business_id)
    return ids


def _all_report_ids(state: MainModel) -> set[str]:
    ids: set[str] = set()
    for row in state.service_reports.values():
        ids.add(row.service_report_id)
    for draft in state.drafts.values():
        if draft.draft_type == "SERVICE_REPORT" and draft.business_id:
            ids.add(draft.business_id)
    return ids


def _all_visit_ids(state: MainModel) -> set[str]:
    return {row.visit_id for row in state.service_visits.values()}


def _next_voa_id(state: MainModel) -> str:
    ids = _all_voa_ids(state)
    number = max(state.voa_seq, _max_numeric_suffix(ids, r"VOA-2026-(\d+)")) + 1
    candidate = f"VOA-2026-{number:04d}"
    while candidate in ids:
        number += 1
        candidate = f"VOA-2026-{number:04d}"
    state.voa_seq = number
    return candidate


def _next_shipment_id(state: MainModel) -> str:
    ids = _all_shipment_ids(state)
    number = max(state.shipment_seq, _max_numeric_suffix(ids, r"SHIP-KEY-(\d+)")) + 1
    candidate = f"SHIP-KEY-{number:05d}"
    while candidate in ids:
        number += 1
        candidate = f"SHIP-KEY-{number:05d}"
    state.shipment_seq = number
    return candidate


def _next_report_id(state: MainModel) -> str:
    ids = _all_report_ids(state)
    number = max(state.service_report_seq, _max_numeric_suffix(ids, r"SRP-2026-(\d+)")) + 1
    candidate = f"SRP-2026-{number:04d}"
    while candidate in ids:
        number += 1
        candidate = f"SRP-2026-{number:04d}"
    state.service_report_seq = number
    return candidate


def _next_visit_id(state: MainModel) -> str:
    ids = _all_visit_ids(state)
    number = max(state.visit_seq, _max_numeric_suffix(ids, r"VISIT-2026-(\d+)")) + 1
    candidate = f"VISIT-2026-{number:04d}"
    while candidate in ids:
        number += 1
        candidate = f"VISIT-2026-{number:04d}"
    state.visit_seq = number
    return candidate


def _next_draft_id(state: MainModel) -> str:
    ids = set(state.drafts.keys())
    for draft in state.drafts.values():
        ids.add(draft.draft_id)
    number = max(state.draft_seq, _max_numeric_suffix(ids, r"draft_(\d+)")) + 1
    candidate = f"draft_{number:03d}"
    while candidate in ids:
        number += 1
        candidate = f"draft_{number:03d}"
    state.draft_seq = number
    return candidate


def _draft_public(draft: LocalDraft) -> dict:
    payload = draft.payload
    if draft.draft_type == "VENDOR_APPLICATION":
        proposed = {
            "application_id": payload.application_id,
            "vendor_id": payload.vendor_id,
            "vendor_name": payload.vendor_name,
            "category": payload.category,
            "site_id": payload.site_id,
            "contact_name": payload.contact_name,
            "contact_email": payload.contact_email,
            "insurance_carrier": payload.insurance_carrier,
            "insurance_expiry": payload.insurance_expiry,
            "safety_program": payload.safety_program,
            "w9_received": payload.w9_received,
        }
    elif draft.draft_type == "SHIPMENT_CONFIRMATION":
        proposed = {
            "purchase_order_id": payload.purchase_order_id,
            "purchase_order_version": payload.purchase_order_version,
            "vendor_id": payload.vendor_id,
            "carrier": payload.carrier,
            "tracking_number": payload.tracking_number,
            "shipped_at": payload.shipped_at,
            "estimated_delivery": payload.estimated_delivery,
            "package_count": payload.package_count,
            "total_weight_lb": payload.total_weight_lb,
            "quantity_shipped": payload.quantity_shipped,
            "unit": payload.unit,
        }
    else:
        proposed = {
            "service_request_id": payload.service_request_id,
            "service_request_version": payload.service_request_version,
            "asset_id": payload.asset_id,
            "technician_name": payload.technician_name,
            "arrived_at": payload.arrived_at,
            "completed_at": payload.completed_at,
            "work_performed": payload.work_performed,
            "labor_hours": payload.labor_hours,
            "parts_amount": payload.parts_amount,
            "currency": payload.currency,
            "next_service_due": payload.next_service_due,
        }
    return {
        "draft_id": draft.draft_id,
        "draft_type": draft.draft_type,
        "business_id": draft.business_id,
        "base_version": draft.base_version,
        "payload": proposed,
        "created_at": draft.created_at,
        "updated_at": draft.updated_at,
    }


def _report_public(report: ServiceReport) -> dict:
    return {
        "service_report_id": report.service_report_id,
        "version": report.version,
        "supersedes_version": report.supersedes_version,
        "service_request_id": report.service_request_id,
        "service_request_version": report.service_request_version,
        "asset_id": report.asset_id,
        "technician_name": report.technician_name,
        "arrived_at": report.arrived_at,
        "completed_at": report.completed_at,
        "work_performed": report.work_performed,
        "labor_hours": report.labor_hours,
        "parts_amount": report.parts_amount,
        "currency": report.currency,
        "status": report.status,
        "next_service_due": report.next_service_due,
    }


def _validate_voa_values(
    state: MainModel,
    vendor_id: JSONValue,
    vendor_name: JSONValue,
    category: JSONValue,
    site_id: JSONValue,
    contact_name: JSONValue,
    contact_email: JSONValue,
    insurance_carrier: JSONValue,
    insurance_expiry: JSONValue,
    safety_program: JSONValue,
    w9_received: JSONValue,
    *,
    check_expiry: bool,
) -> None:
    profile = state.vendor_profile.get(VENDOR_ID)
    if profile is None:
        raise _ToolError("vendor_profile_missing", "The Keystone vendor profile is missing from local reference data.")
    if vendor_id != VENDOR_ID:
        raise _ToolError("invalid_vendor", f"vendor_id must be {VENDOR_ID}.", "vendor_id")
    if vendor_name != VENDOR_NAME:
        raise _ToolError("invalid_vendor", f"vendor_name must be {VENDOR_NAME}.", "vendor_name")
    if category != profile.category:
        raise _ToolError("invalid_category", f"category must be {profile.category}.", "category")
    if site_id != profile.home_site_id:
        raise _ToolError("invalid_site", f"site_id must be {profile.home_site_id}.", "site_id")
    if safety_program != profile.safety_program:
        raise _ToolError("invalid_safety_program", f"safety_program must be {profile.safety_program}.", "safety_program")
    _require_nonempty_str(contact_name, "contact_name")
    email = _require_str(contact_email, "contact_email")
    if not _email_shape_ok(email):
        raise _ToolError("invalid_email", "contact_email must be an email-shaped address.", "contact_email")
    _require_nonempty_str(insurance_carrier, "insurance_carrier")
    expiry_date = _parse_calendar_date(insurance_expiry, "insurance_expiry")
    if check_expiry and expiry_date < _today_local(state):
        raise _ToolError(
            "expired_insurance",
            f"insurance_expiry {expiry_date.isoformat()} is before the current America/New_York date {_today_local(state).isoformat()}.",
            "insurance_expiry",
        )
    if not isinstance(w9_received, bool):
        raise _ToolError("invalid_argument", "w9_received must be a JSON boolean.", "w9_received")
    if w9_received and not profile.w9_on_file:
        raise _ToolError("w9_evidence_missing", "w9_received may be true only when VendorProfile.w9_on_file is true.", "w9_received")


def _validate_shipment_values(
    state: MainModel,
    purchase_order_id: JSONValue,
    purchase_order_version: JSONValue,
    unit: JSONValue,
    carrier: JSONValue,
    tracking_number: JSONValue,
    shipped_at: JSONValue,
    estimated_delivery: JSONValue,
    package_count: JSONValue,
    total_weight_lb: JSONValue,
    quantity_shipped: JSONValue,
    *,
    enforce_current_active_po: bool,
    check_cumulative: bool,
    exclude_shipment_id: Optional[str],
) -> None:
    po_id = _require_nonempty_str(purchase_order_id, "purchase_order_id")
    po_version = _require_int(purchase_order_version, "purchase_order_version", positive=True)
    unit_value = _require_str(unit, "unit")
    if unit_value not in ("EA", "SHEET", "KIT", "LB"):
        raise _ToolError("invalid_unit", "unit must be one of EA, SHEET, KIT, LB.", "unit")
    carrier_value = _require_nonempty_str(carrier, "carrier")
    tracking_value: Optional[str] = None
    if tracking_number is not None:
        tracking_value = _require_nonempty_str(tracking_number, "tracking_number")
    shipped_value = _parse_dt(shipped_at, "shipped_at")
    estimated_value = _parse_calendar_date(estimated_delivery, "estimated_delivery")
    package_value = _require_int(package_count, "package_count", positive=True)
    weight_value = _require_number(total_weight_lb, "total_weight_lb", positive=True)
    quantity_value = _require_number(quantity_shipped, "quantity_shipped", positive=True)
    now = _state_now(state)

    po = _record_at(state.purchase_orders, "purchase_order_id", po_id, po_version)
    if po is None:
        raise _ToolError(
            "unknown_purchase_order",
            f"purchase_order_id {po_id} version {po_version} has not been imported.",
            "purchase_order_id",
        )
    if po.vendor_id != VENDOR_ID:
        raise _ToolError("invalid_vendor", f"purchase_order_id {po_id} is not addressed to {VENDOR_ID}.", "purchase_order_id")
    if po.ship_to_site_id != SITE_ID:
        raise _ToolError("invalid_site", f"purchase_order_id {po_id} is not shipped to {SITE_ID}.", "ship_to_site_id")
    if unit_value != po.unit:
        raise _ToolError("unit_mismatch", f"unit must match the cited PO unit {po.unit}.", "unit")

    current_po = _current_record(state.purchase_orders, "purchase_order_id", po_id)
    if current_po is None:
        raise _ToolError("unknown_purchase_order", f"purchase_order_id {po_id} has no current version.", "purchase_order_id")
    if enforce_current_active_po:
        if current_po.version != po_version:
            raise _ToolError(
                "stale_purchase_order",
                f"purchase_order_id {po_id} version {po_version} is not current; current version is {current_po.version}.",
                "purchase_order_version",
            )
        if current_po.status not in ("ISSUED", "CORRECTED"):
            raise _ToolError(
                "purchase_order_not_active",
                f"purchase_order_id {po_id} version {current_po.version} has status {current_po.status}; a new shipment requires ISSUED or CORRECTED.",
                "purchase_order_id",
            )

    po_issued = _parse_dt(po.issued_at, "issued_at")
    if shipped_value > now:
        raise _ToolError("future_event", f"shipped_at {shipped_at} is after current_time {state.current_time}.", "shipped_at")
    if shipped_value < po_issued:
        raise _ToolError(
            "invalid_event_time",
            f"shipped_at {shipped_at} is before the cited PO issued_at {po.issued_at}.",
            "shipped_at",
        )
    if estimated_value < _local_date(shipped_value, state.time_zone):
        raise _ToolError(
            "invalid_estimated_delivery",
            f"estimated_delivery {estimated_value.isoformat()} is before the local shipped date.",
            "estimated_delivery",
        )

    if check_cumulative:
        total = Decimal("0")
        current_by_shipment: Dict[str, ShipmentConfirmation] = {}
        for shipment in state.shipments.values():
            existing = current_by_shipment.get(shipment.shipment_id)
            if existing is None or shipment.version > existing.version:
                current_by_shipment[shipment.shipment_id] = shipment
        for shipment in current_by_shipment.values():
            if exclude_shipment_id and shipment.shipment_id == exclude_shipment_id:
                continue
            if shipment.status == "CANCELLED":
                continue
            if shipment.purchase_order_id != po_id:
                continue
            total += _decimal(shipment.quantity_shipped)
        total += _decimal(quantity_value)
        if total > _decimal(current_po.quantity):
            raise _ToolError(
                "over_purchase_order_quantity",
                f"Cumulative confirmed shipments for {po_id} would be {total} but current PO quantity is {_decimal(current_po.quantity)}.",
                "quantity_shipped",
            )

    _ = carrier_value, tracking_value, package_value, weight_value


def _active_report_for_visit(state: MainModel, visit_id: str, exclude_report_id: Optional[str] = None) -> bool:
    report_ids = {row.service_report_id for row in state.service_reports.values()}
    for report_id in sorted(report_ids):
        current = _current_record(state.service_reports, "service_report_id", report_id)
        if current is None:
            continue
        if current.status not in ("COMPLETE", "CORRECTED"):
            continue
        if current.local_visit_id != visit_id:
            continue
        if exclude_report_id and current.service_report_id == exclude_report_id:
            continue
        return True
    return False


def _validate_report_values(
    state: MainModel,
    service_request_id: JSONValue,
    service_request_version: JSONValue,
    asset_id: JSONValue,
    technician_name: JSONValue,
    arrived_at: JSONValue,
    completed_at: JSONValue,
    work_performed: JSONValue,
    labor_hours: JSONValue,
    parts_amount: JSONValue,
    currency: JSONValue,
    next_service_due: JSONValue,
    local_visit_id: JSONValue,
) -> None:
    sr_id = _require_nonempty_str(service_request_id, "service_request_id")
    sr_version = _require_int(service_request_version, "service_request_version", positive=True)
    asset = _require_nonempty_str(asset_id, "asset_id")
    tech_name = _require_nonempty_str(technician_name, "technician_name")
    arrived_value = _parse_dt(arrived_at, "arrived_at")
    completed_value = _parse_dt(completed_at, "completed_at")
    work = _require_nonempty_str(work_performed, "work_performed")
    labor_value = _require_number(labor_hours, "labor_hours", non_negative=True)
    parts_value = _require_number(parts_amount, "parts_amount", non_negative=True)
    if currency != "USD":
        raise _ToolError("invalid_currency", "currency must be USD.", "currency")
    next_due_value = _parse_calendar_date(next_service_due, "next_service_due")
    visit_id = _require_nonempty_str(local_visit_id, "local_visit_id")
    now = _state_now(state)

    sr = _record_at(state.service_requests, "service_request_id", sr_id, sr_version)
    if sr is None:
        raise _ToolError(
            "unknown_service_request",
            f"service_request_id {sr_id} version {sr_version} has not been imported.",
            "service_request_id",
        )
    if asset != sr.asset_id:
        raise _ToolError(
            "asset_mismatch",
            f"asset_id must match the cited service-request asset {sr.asset_id}.",
            "asset_id",
        )
    visit = state.service_visits.get(visit_id)
    if visit is None:
        for candidate_visit in state.service_visits.values():
            if candidate_visit.visit_id == visit_id:
                visit = candidate_visit
                break
    if visit is None:
        raise _ToolError("unknown_visit", f"Service visit {visit_id} does not exist.", "local_visit_id")
    if visit.status != "COMPLETE":
        raise _ToolError(
            "visit_not_complete",
            f"Service visit {visit_id} has status {visit.status}; a service report requires COMPLETE.",
            "local_visit_id",
        )
    if visit.service_request_id != sr_id or visit.service_request_version != sr_version:
        raise _ToolError(
            "visit_request_mismatch",
            f"Service visit {visit_id} cites {visit.service_request_id} version {visit.service_request_version}.",
            "service_request_id",
        )
    sr_submitted = _parse_dt(sr.submitted_at, "submitted_at")
    if arrived_value < sr_submitted:
        raise _ToolError(
            "invalid_event_time",
            f"arrived_at {arrived_at} is before the cited SR submitted_at {sr.submitted_at}.",
            "arrived_at",
        )
    if arrived_value > now:
        raise _ToolError("future_event", f"arrived_at {arrived_at} is after current_time {state.current_time}.", "arrived_at")
    if completed_value > now:
        raise _ToolError("future_event", f"completed_at {completed_at} is after current_time {state.current_time}.", "completed_at")
    if completed_value < arrived_value:
        raise _ToolError(
            "invalid_event_time",
            f"completed_at {completed_at} is before arrived_at {arrived_at}.",
            "completed_at",
        )
    if next_due_value < _local_date(completed_value, state.time_zone):
        raise _ToolError(
            "invalid_next_service_due",
            f"next_service_due {next_due_value.isoformat()} is before the local completion date.",
            "next_service_due",
        )
    _ = tech_name, work, labor_value, parts_value


AUTHORING_POLICY = {
    "seed": [
        "/vendor_profile",
        "/technicians",
        "/vendor_applications",
        "/purchase_orders",
        "/service_requests",
        "/service_visits",
        "/shipments",
        "/service_reports",
        "/drafts",
    ],
    "advance": [
        "/purchase_orders",
        "/service_requests",
    ],
    "protected": [
        "/time_zone",
        "/vendor_profile/*/vendor_id",
        "/technicians/*/technician_id",
        "/vendor_applications/*/application_id",
        "/purchase_orders/*/purchase_order_id",
        "/service_requests/*/service_request_id",
        "/service_visits/*/visit_id",
        "/shipments/*/shipment_id",
        "/service_reports/*/service_report_id",
        "/drafts/*/draft_id",
    ],
    "collections": {
        "/vendor_profile": {"key": "vendor_id"},
        "/technicians": {"key": "technician_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    if not isinstance(after, dict):
        raise ValueError("Authoring state must be a JSON object.")
    after = dict(after)

    for collection in (
        "vendor_applications",
        "purchase_orders",
        "service_requests",
        "service_visits",
        "shipments",
        "service_reports",
        "drafts",
    ):
        rows = after.get(collection)
        if rows is None:
            after[collection] = {}
        elif not isinstance(rows, dict):
            raise ValueError(f"{collection} must be an object keyed by record storage ID.")

    def grouped(rows: dict, id_field: str):
        result = {}
        for key, row in rows.items():
            if not isinstance(row, dict):
                raise ValueError(f"Record {key} must be a JSON object.")
            business_id = row.get(id_field)
            if not isinstance(business_id, str) or not business_id:
                raise ValueError(f"Record {key} {id_field} must be a non-empty string.")
            result.setdefault(business_id, []).append(row)
        return result

    def check_versions(rows: dict, collection: str, id_field: str, terminal_statuses) -> None:
        for business_id, versions in grouped(rows, id_field).items():
            for row in versions:
                version = row.get("version")
                if not isinstance(version, int) or isinstance(version, bool) or version <= 0:
                    raise ValueError(f"{collection} {business_id} version must be a positive integer; got {version!r}.")
            versions.sort(key=lambda row: row["version"])
            expected = 1
            for row in versions:
                version = row["version"]
                if version != expected:
                    raise ValueError(
                        f"{collection} {business_id} versions must be contiguous from 1; expected version {expected}, got {version}."
                    )
                supersedes = row.get("supersedes_version")
                if version == 1:
                    if supersedes is not None:
                        raise ValueError(
                            f"{collection} {business_id} version 1 supersedes_version must be null; got {supersedes!r}."
                        )
                elif supersedes != version - 1:
                    raise ValueError(
                        f"{collection} {business_id} version {version} supersedes_version must be {version - 1}; got {supersedes!r}."
                    )
                expected += 1
            for row in versions[:-1]:
                if row.get("status") in terminal_statuses:
                    raise ValueError(
                        f"{collection} {business_id} version {row.get('version')} has terminal status {row.get('status')}; "
                        "no later version may be added."
                    )

    check_versions(after.get("vendor_applications", {}), "vendor_applications", "application_id", {"WITHDRAWN"})
    check_versions(after.get("purchase_orders", {}), "purchase_orders", "purchase_order_id", set())
    check_versions(after.get("service_requests", {}), "service_requests", "service_request_id", set())
    check_versions(after.get("shipments", {}), "shipments", "shipment_id", {"CANCELLED"})
    check_versions(after.get("service_reports", {}), "service_reports", "service_report_id", {"VOID"})

    opening_voa = {
        "vendor_id": VENDOR_ID,
        "vendor_name": VENDOR_NAME,
        "category": CATEGORY,
        "site_id": SITE_ID,
        "submitted_at": "2026-04-10T18:22:00Z",
        "contact_name": "Marisol Vega",
        "contact_email": "mvega@keystonemachine.example",
        "insurance_carrier": "Harleysville Mutual",
        "insurance_expiry": "2027-01-31",
        "safety_program": "OSHA_1910_147",
        "w9_received": True,
        "status": "SUBMITTED",
    }
    for row in after.get("vendor_applications", {}).values():
        if row.get("application_id") == "VOA-2026-0042" and row.get("version") == 1:
            for field, expected_value in opening_voa.items():
                if row.get(field) != expected_value:
                    raise ValueError(
                        f"vendor_applications VOA-2026-0042 version 1 {field} must remain {expected_value!r}; "
                        f"got {row.get(field)!r}."
                    )

    for business_id, versions in grouped(after.get("vendor_applications", {}), "application_id").items():
        subject_keys = {(row.get("vendor_id"), row.get("site_id")) for row in versions}
        if len(subject_keys) > 1:
            raise ValueError(
                f"vendor_applications {business_id} changes vendor_id or site_id; a subject-key change requires a new application_id."
            )

    for business_id, versions in grouped(after.get("shipments", {}), "shipment_id").items():
        subject_keys = {(row.get("purchase_order_id"), row.get("purchase_order_version")) for row in versions}
        if len(subject_keys) > 1:
            raise ValueError(
                f"shipments {business_id} changes purchase_order_id or purchase_order_version; a subject-key change requires a new shipment_id and cancellation of the old shipment."
            )

    for business_id, versions in grouped(after.get("service_reports", {}), "service_report_id").items():
        subject_keys = {
            (
                row.get("service_request_id"),
                row.get("service_request_version"),
                row.get("asset_id"),
                row.get("local_visit_id"),
            )
            for row in versions
        }
        if len(subject_keys) > 1:
            raise ValueError(
                f"service_reports {business_id} changes its service request, asset, or visit link; use a new service_report_id and void the old report."
            )

    purchase_orders = after.get("purchase_orders", {})
    po_groups = grouped(purchase_orders, "purchase_order_id")
    for business_id, versions in grouped(after.get("shipments", {}), "shipment_id").items():
        for row in versions:
            po_id = row.get("purchase_order_id")
            po_version = row.get("purchase_order_version")
            po = next((p for p in purchase_orders.values() if p.get("purchase_order_id") == po_id and p.get("version") == po_version), None)
            if po is None:
                raise ValueError(
                    f"shipments {business_id} version {row.get('version')} cites missing purchase_order_id {po_id} version {po_version}."
                )
            if po.get("vendor_id") != VENDOR_ID:
                raise ValueError(f"purchase_orders {po_id} version {po_version} vendor_id must be {VENDOR_ID}.")
            if po.get("ship_to_site_id") != SITE_ID:
                raise ValueError(f"purchase_orders {po_id} version {po_version} ship_to_site_id must be {SITE_ID}.")
            if row.get("unit") != po.get("unit"):
                raise ValueError(
                    f"shipments {business_id} version {row.get('version')} unit {row.get('unit')!r} must match PO unit {po.get('unit')!r}."
                )

    current_shipments = {}
    for shipment in after.get("shipments", {}).values():
        existing = current_shipments.get(shipment.get("shipment_id"))
        if existing is None or shipment.get("version", 0) > existing.get("version", 0):
            current_shipments[shipment.get("shipment_id")] = shipment
    shipment_totals: Dict[str, Decimal] = {}
    for shipment in current_shipments.values():
        if shipment.get("status") == "CANCELLED":
            continue
        po_id = shipment.get("purchase_order_id")
        try:
            quantity = Decimal(str(shipment.get("quantity_shipped")))
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise ValueError(f"shipments {shipment.get('shipment_id')} quantity_shipped must be a decimal number.") from exc
        shipment_totals[po_id] = shipment_totals.get(po_id, Decimal("0")) + quantity
    for po_id, total in shipment_totals.items():
        versions = po_groups.get(po_id, [])
        if not versions:
            raise ValueError(f"Cannot total shipments for missing purchase_order_id {po_id}.")
        ordered_values: List[Decimal] = []
        for row in versions:
            try:
                ordered_values.append(Decimal(str(row.get("quantity"))))
            except (InvalidOperation, ValueError, TypeError) as exc:
                raise ValueError(
                    f"purchase_orders {po_id} version {row.get('version')} quantity must be a decimal number."
                ) from exc
        largest_ordered = max(ordered_values)
        if total > largest_ordered:
            raise ValueError(
                f"Cumulative non-cancelled shipments for purchase_order_id {po_id} total {total}, exceeding the largest ordered "
                f"quantity {largest_ordered} across its PO versions; a later PO correction that lowers the quantity cannot invalidate "
                "shipments already confirmed against an earlier version."
            )

    for visit in after.get("service_visits", {}).values():
        sr_id = visit.get("service_request_id")
        sr_version = visit.get("service_request_version")
        sr = next(
            (row for row in after.get("service_requests", {}).values() if row.get("service_request_id") == sr_id and row.get("version") == sr_version),
            None,
        )
        if sr is None:
            raise ValueError(
                f"service_visits {visit.get('visit_id')} cites missing service_request_id {sr_id} version {sr_version}."
            )

    report_groups = grouped(after.get("service_reports", {}), "service_report_id")
    active_visits: Dict[str, str] = {}
    for report_id, versions in report_groups.items():
        current_report = max(versions, key=lambda row: row.get("version", 0))
        visit_id = current_report.get("local_visit_id")
        visit = next((row for row in after.get("service_visits", {}).values() if row.get("visit_id") == visit_id), None)
        if visit is None:
            raise ValueError(f"service_reports {report_id} local_visit_id {visit_id!r} does not identify a service visit.")
        if visit.get("status") != "COMPLETE":
            raise ValueError(f"service_reports {report_id} requires local_visit_id {visit_id} to be COMPLETE.")
        sr_id = current_report.get("service_request_id")
        sr_version = current_report.get("service_request_version")
        sr = next(
            (row for row in after.get("service_requests", {}).values() if row.get("service_request_id") == sr_id and row.get("version") == sr_version),
            None,
        )
        if sr is None:
            raise ValueError(f"service_reports {report_id} cites missing service_request_id {sr_id} version {sr_version}.")
        if current_report.get("asset_id") != sr.get("asset_id"):
            raise ValueError(f"service_reports {report_id} asset_id must match the cited SR asset {sr.get('asset_id')}.")
        if current_report.get("status") in ("COMPLETE", "CORRECTED"):
            other = active_visits.get(visit_id)
            if other is not None:
                raise ValueError(
                    f"service_visits {visit_id} has two active service reports: {other} and {report_id}. Void or correct one before creating another."
                )
            active_visits[visit_id] = report_id


DATABASE_SCHEMA = [
    DraftPayload,
    VendorProfile,
    Technician,
    VendorApplication,
    PurchaseOrder,
    ServiceRequest,
    ServiceVisit,
    ShipmentConfirmation,
    ServiceReport,
    LocalDraft,
    MainModel,
]


class KeystoneMachineWorks:
    def __init__(self, config: dict):
        self.config = MainModel(**config)

    def _commit(self, candidate: MainModel) -> None:
        validated = MainModel.model_validate(candidate.model_dump())
        before = self.config.model_dump()
        after = validated.model_dump()
        try:
            validate_authoring(before, after, "tool")
        except ValueError as exc:
            raise _ToolError("state_invariant_violation", str(exc)) from exc
        self.config = validated

    def _draft(self, state: MainModel, draft_id: str) -> Tuple[str, LocalDraft]:
        draft = state.drafts.get(draft_id)
        if draft is not None:
            return draft_id, draft
        for key, candidate in state.drafts.items():
            if candidate.draft_id == draft_id:
                return key, candidate
        raise _ToolError("draft_not_found", f"Draft {draft_id} does not exist.", "draft_id")

    @tool
    def save_vendor_application_draft(
        self,
        draft_id: Optional[str] = None,
        application_id: Optional[str] = None,
        contact_name: Optional[str] = None,
        contact_email: Optional[str] = None,
        insurance_carrier: Optional[str] = None,
        insurance_expiry: Optional[DateStr] = None,
        w9_received: Optional[bool] = None,
    ) -> dict:
        """Create or update an unsent vendor-application draft.

        Args:
            draft_id: Existing VENDOR_APPLICATION draft to update; omit to create a draft.
            application_id: Existing VOA business ID for a correction or withdrawal; omit for a new application.
            contact_name: Vendor contact name; defaults to the current draft or application value.
            contact_email: Email-shaped vendor contact; defaults to the current draft or application value.
            insurance_carrier: Insurance carrier name; defaults to the current draft or application value.
            insurance_expiry: Insurance expiry date YYYY-MM-DD; a past date is refused for a new or changed application but is retained when the draft leaves an existing application's values unchanged, so a withdrawal can still be prepared.
            w9_received: W-9 assertion; defaults to the current draft or vendor-profile evidence.

        Returns:
            The local draft with draft_id, business_id, base_version, payload, created_at, and updated_at; invalid input returns an error envelope.
        """
        try:
            if draft_id is not None:
                _require_str(draft_id, "draft_id")
            if application_id is not None:
                _require_str(application_id, "application_id")
            if contact_name is not None:
                _require_nonempty_str(contact_name, "contact_name")
            if contact_email is not None:
                _require_str(contact_email, "contact_email")
            if insurance_carrier is not None:
                _require_nonempty_str(insurance_carrier, "insurance_carrier")
            if insurance_expiry is not None:
                _parse_calendar_date(insurance_expiry, "insurance_expiry")
            if w9_received is not None:
                _require_bool(w9_received, "w9_received")

            candidate = self.config.model_copy(deep=True)
            draft: Optional[LocalDraft] = None
            if draft_id is not None:
                _, draft = self._draft(candidate, draft_id)
                if draft.draft_type != "VENDOR_APPLICATION":
                    raise _ToolError("draft_type_mismatch", f"Draft {draft_id} is not a VENDOR_APPLICATION draft.", "draft_id")
                if application_id is not None and application_id != draft.business_id:
                    raise _ToolError(
                        "draft_target_conflict",
                        f"Draft {draft_id} targets {draft.business_id}, not {application_id}.",
                        "application_id",
                    )

            profile = candidate.vendor_profile.get(VENDOR_ID)
            if profile is None:
                raise _ToolError("vendor_profile_missing", "The Keystone vendor profile is missing from local reference data.")

            target_business_id: str
            base_version: Optional[int]
            current: Optional[VendorApplication] = None
            if draft is not None:
                target_business_id = draft.business_id or ""
                base_version = draft.base_version
                if base_version is not None:
                    current = _current_record(candidate.vendor_applications, "application_id", target_business_id)
                    if current is None:
                        raise _ToolError("application_not_found", f"Vendor application {target_business_id} does not exist.", "application_id")
                    if current.status == "WITHDRAWN":
                        raise _ToolError("terminal_record", f"Vendor application {target_business_id} is WITHDRAWN.", "application_id")
                    if current.version != base_version:
                        raise _ToolError(
                            "stale_draft",
                            f"Draft {draft.draft_id} was based on version {base_version}; {target_business_id} is now version {current.version}.",
                            "draft_id",
                        )
            elif application_id is not None:
                current = _current_record(candidate.vendor_applications, "application_id", application_id)
                if current is None:
                    raise _ToolError("application_not_found", f"Vendor application {application_id} does not exist.", "application_id")
                if current.status == "WITHDRAWN":
                    raise _ToolError("terminal_record", f"Vendor application {application_id} is WITHDRAWN.", "application_id")
                target_business_id = application_id
                base_version = current.version
            else:
                target_business_id = _next_voa_id(candidate)
                base_version = None

            if not target_business_id:
                raise _ToolError("missing_business_id", "A vendor-application draft must have an application_id.")

            defaults = draft.payload if draft is not None else None
            if current is not None:
                default_vendor_id = current.vendor_id
                default_vendor_name = current.vendor_name
                default_category = current.category
                default_site_id = current.site_id
                default_contact_name = current.contact_name
                default_contact_email = current.contact_email
                default_carrier = current.insurance_carrier
                default_expiry = current.insurance_expiry
                default_safety = current.safety_program
                default_w9 = current.w9_received
            else:
                default_vendor_id = profile.vendor_id
                default_vendor_name = profile.legal_name
                default_category = profile.category
                default_site_id = profile.home_site_id
                default_contact_name = profile.contact_name
                default_contact_email = profile.contact_email
                default_carrier = profile.insurance_carrier
                default_expiry = profile.insurance_expiry
                default_safety = profile.safety_program
                default_w9 = profile.w9_on_file
            if defaults is not None:
                default_contact_name = defaults.contact_name if defaults.contact_name is not None else default_contact_name
                default_contact_email = defaults.contact_email if defaults.contact_email is not None else default_contact_email
                default_carrier = defaults.insurance_carrier if defaults.insurance_carrier is not None else default_carrier
                default_expiry = defaults.insurance_expiry if defaults.insurance_expiry is not None else default_expiry
                default_w9 = defaults.w9_received if defaults.w9_received is not None else default_w9

            effective_contact_name = contact_name if contact_name is not None else default_contact_name
            effective_contact_email = contact_email if contact_email is not None else default_contact_email
            effective_carrier = insurance_carrier if insurance_carrier is not None else default_carrier
            effective_expiry = insurance_expiry if insurance_expiry is not None else default_expiry
            effective_w9 = w9_received if w9_received is not None else default_w9

            unchanged_from_current = (
                current is not None
                and default_vendor_id == current.vendor_id
                and default_vendor_name == current.vendor_name
                and default_category == current.category
                and default_site_id == current.site_id
                and effective_contact_name == current.contact_name
                and effective_contact_email == current.contact_email
                and effective_carrier == current.insurance_carrier
                and effective_expiry == current.insurance_expiry
                and default_safety == current.safety_program
                and effective_w9 == current.w9_received
            )
            _validate_voa_values(
                candidate,
                default_vendor_id,
                default_vendor_name,
                default_category,
                default_site_id,
                effective_contact_name,
                effective_contact_email,
                effective_carrier,
                effective_expiry,
                default_safety,
                effective_w9,
                check_expiry=not unchanged_from_current,
            )

            payload = DraftPayload(
                application_id=target_business_id,
                vendor_id=default_vendor_id,
                vendor_name=default_vendor_name,
                category=default_category,
                site_id=default_site_id,
                contact_name=effective_contact_name,
                contact_email=effective_contact_email,
                insurance_carrier=effective_carrier,
                insurance_expiry=effective_expiry,
                safety_program=default_safety,
                w9_received=effective_w9,
            )
            now = candidate.current_time
            if draft is None:
                new_id = _next_draft_id(candidate)
                draft = LocalDraft(
                    draft_id=new_id,
                    draft_type="VENDOR_APPLICATION",
                    business_id=target_business_id,
                    base_version=base_version,
                    payload=payload,
                    created_at=now,
                    updated_at=now,
                    local_visit_id=None,
                )
                candidate.drafts[new_id] = draft
            else:
                draft.business_id = target_business_id
                draft.base_version = base_version
                draft.payload = payload
                draft.updated_at = now
                candidate.drafts[draft.draft_id] = draft
            result = _draft_public(draft)
            self._commit(candidate)
            return result
        except _ToolError as exc:
            return exc.to_dict()
        except ValidationError as exc:
            return _pydantic_error(exc)

    @tool
    def submit_vendor_application(
        self,
        draft_id: str,
        status: Literal["SUBMITTED", "CORRECTED", "WITHDRAWN"],
    ) -> dict:
        """Export a vendor-application draft to VendorGate as a versioned VOA.

        Args:
            draft_id: VENDOR_APPLICATION draft ID from save_vendor_application_draft or list_drafts.
            status: Exact export status SUBMITTED, CORRECTED, or WITHDRAWN.

        Returns:
            The exact VOA wire object with application_id, version, status, and all wire values; invalid targets or failed preflight return an error envelope.
        """
        try:
            _require_str(draft_id, "draft_id")
            _require_str(status, "status")
            if status not in ("SUBMITTED", "CORRECTED", "WITHDRAWN"):
                raise _ToolError("invalid_status", "status must be SUBMITTED, CORRECTED, or WITHDRAWN.", "status")
            candidate = self.config.model_copy(deep=True)
            key, draft = self._draft(candidate, draft_id)
            if draft.draft_type != "VENDOR_APPLICATION":
                raise _ToolError("draft_type_mismatch", f"Draft {draft_id} is not a VENDOR_APPLICATION draft.", "draft_id")
            target_business_id = draft.business_id
            if not target_business_id:
                raise _ToolError("missing_business_id", f"Draft {draft_id} has no application_id.", "draft_id")

            current = _current_record(candidate.vendor_applications, "application_id", target_business_id)
            if status == "SUBMITTED":
                if draft.base_version is not None:
                    raise _ToolError("wrong_target", "SUBMITTED requires a new application draft with no base version.", "status")
                if _matching(candidate.vendor_applications, "application_id", target_business_id):
                    raise _ToolError("wrong_target", f"Vendor application {target_business_id} already has versions.", "application_id")
                version = 1
                supersedes: Optional[int] = None
                wire_status: VoaStatus = "SUBMITTED"
                values = draft.payload
                if values.application_id != target_business_id:
                    raise _ToolError("draft_target_conflict", "The draft payload application_id does not match the draft target.", "draft_id")
            elif status == "CORRECTED":
                if draft.base_version is None:
                    raise _ToolError("wrong_target", "CORRECTED requires an existing application draft.", "status")
                if current is None:
                    raise _ToolError("application_not_found", f"Vendor application {target_business_id} does not exist.", "application_id")
                if current.status == "WITHDRAWN":
                    raise _ToolError("terminal_record", f"Vendor application {target_business_id} is WITHDRAWN.", "application_id")
                if current.version != draft.base_version:
                    raise _ToolError("stale_draft", f"Draft {draft_id} is based on version {draft.base_version}; current is {current.version}.", "draft_id")
                version = current.version + 1
                supersedes = current.version
                wire_status = "CORRECTED"
                values = draft.payload
                if values.application_id != target_business_id:
                    raise _ToolError("draft_target_conflict", "The draft payload application_id does not match the draft target.", "draft_id")
            else:
                if draft.base_version is None:
                    raise _ToolError("wrong_target", "WITHDRAWN requires an existing application draft.", "status")
                if current is None:
                    raise _ToolError("application_not_found", f"Vendor application {target_business_id} does not exist.", "application_id")
                if current.status == "WITHDRAWN":
                    raise _ToolError("terminal_record", f"Vendor application {target_business_id} is already WITHDRAWN.", "application_id")
                if current.version != draft.base_version:
                    raise _ToolError("stale_draft", f"Draft {draft_id} is based on version {draft.base_version}; current is {current.version}.", "draft_id")
                version = current.version + 1
                supersedes = current.version
                wire_status = "WITHDRAWN"
                values = DraftPayload(
                    application_id=current.application_id,
                    vendor_id=current.vendor_id,
                    vendor_name=current.vendor_name,
                    category=current.category,
                    site_id=current.site_id,
                    contact_name=current.contact_name,
                    contact_email=current.contact_email,
                    insurance_carrier=current.insurance_carrier,
                    insurance_expiry=current.insurance_expiry,
                    safety_program=current.safety_program,
                    w9_received=current.w9_received,
                )

            if status in ("SUBMITTED", "CORRECTED"):
                _validate_voa_values(
                    candidate,
                    values.vendor_id,
                    values.vendor_name,
                    values.category,
                    values.site_id,
                    values.contact_name,
                    values.contact_email,
                    values.insurance_carrier,
                    values.insurance_expiry,
                    values.safety_program,
                    values.w9_received,
                    check_expiry=True,
                )
            record = VendorApplication(
                application_id=target_business_id,
                version=version,
                supersedes_version=supersedes,
                vendor_id=values.vendor_id,
                vendor_name=values.vendor_name,
                category=values.category,
                site_id=values.site_id,
                submitted_at=candidate.current_time,
                contact_name=values.contact_name,
                contact_email=values.contact_email,
                insurance_carrier=values.insurance_carrier,
                insurance_expiry=values.insurance_expiry,
                safety_program=values.safety_program,
                w9_received=values.w9_received,
                status=wire_status,
            )
            record_key = _ver_key(target_business_id, version)
            if record_key in candidate.vendor_applications:
                raise _ToolError("version_conflict", f"Vendor application {target_business_id} version {version} already exists.", "version")
            candidate.vendor_applications[record_key] = record
            del candidate.drafts[key]
            result = record.model_dump()
            self._commit(candidate)
            return result
        except _ToolError as exc:
            return exc.to_dict()
        except ValidationError as exc:
            return _pydantic_error(exc)

    @tool
    def list_vendor_applications(
        self,
        application_id: Optional[str] = None,
        version: Optional[int] = None,
    ) -> dict:
        """List stored vendor-application wire versions.

        Args:
            application_id: VOA business ID to filter; omit for all applications.
            version: Exact VOA version to filter; omit for all versions.

        Returns:
            An items array of full VOA wire records sorted by application_id and version; no drafts are included.
        """
        try:
            if application_id is not None:
                _require_str(application_id, "application_id")
            if version is not None:
                _require_int(version, "version", positive=True)
            rows = list(self.config.vendor_applications.values())
            if application_id is not None:
                rows = [row for row in rows if row.application_id == application_id]
            if version is not None:
                rows = [row for row in rows if row.version == version]
            rows.sort(key=lambda row: (row.application_id, row.version))
            return {"items": [row.model_dump() for row in rows]}
        except _ToolError as exc:
            return exc.to_dict()

    @tool
    def import_purchase_order(
        self,
        purchase_order_id: str,
        version: int,
        supersedes_version: Optional[int],
        request_id: str,
        request_version: int,
        vendor_id: str,
        vendor_name: str,
        project_id: str,
        ship_to_site_id: str,
        line_description: str,
        quantity: float,
        unit: str,
        unit_price: float,
        amount: float,
        currency: str,
        payment_terms: str,
        promised_ship_date: DateStr,
        status: Literal["ISSUED", "CORRECTED", "CANCELLED", "CLOSED"],
        issued_at: DateTimeStr,
    ) -> dict:
        """Import a purchase-order version from PurchasingDesk.

        Args:
            purchase_order_id: PO business ID.
            version: Positive integer version being imported.
            supersedes_version: Null on version 1; otherwise the immediately prior integer version.
            request_id: Opaque purchase-request citation.
            request_version: Version of the cited purchase request.
            vendor_id: Must be VND-KEY-014.
            vendor_name: Must be Keystone Machine Works LLC.
            project_id: Shared project code, preserved as received.
            ship_to_site_id: Must be SITE-SAU-01.
            line_description: Goods or services description.
            quantity: Ordered decimal quantity.
            unit: EA, SHEET, KIT, or LB.
            unit_price: Decimal USD unit price.
            amount: Decimal USD amount as received.
            currency: Must be USD.
            payment_terms: Producer-supplied terms, preserved as received.
            promised_ship_date: Calendar date YYYY-MM-DD.
            status: ISSUED, CORRECTED, CANCELLED, or CLOSED.
            issued_at: Timezone-aware PO issuance instant.

        Returns:
            The stored PO wire record with every received value preserved; exact duplicates return duplicate_import without a write.
        """
        try:
            po_id = _require_nonempty_str(purchase_order_id, "purchase_order_id")
            version_value = _require_int(version, "version", positive=True)
            if supersedes_version is not None:
                _require_int(supersedes_version, "supersedes_version", positive=True)
            _require_str(request_id, "request_id")
            _require_int(request_version, "request_version", positive=True)
            _require_str(vendor_id, "vendor_id")
            _require_str(vendor_name, "vendor_name")
            _require_str(project_id, "project_id")
            _require_str(ship_to_site_id, "ship_to_site_id")
            _require_str(line_description, "line_description")
            quantity_value = _require_number(quantity, "quantity")
            unit_value = _require_str(unit, "unit")
            if unit_value not in ("EA", "SHEET", "KIT", "LB"):
                raise _ToolError("invalid_unit", "unit must be one of EA, SHEET, KIT, LB.", "unit")
            unit_price_value = _require_number(unit_price, "unit_price")
            amount_value = _require_number(amount, "amount")
            _require_str(currency, "currency")
            if currency != "USD":
                raise _ToolError("invalid_currency", "currency must be USD.", "currency")
            _require_str(payment_terms, "payment_terms")
            _parse_calendar_date(promised_ship_date, "promised_ship_date")
            _require_str(status, "status")
            if status not in ("ISSUED", "CORRECTED", "CANCELLED", "CLOSED"):
                raise _ToolError("invalid_status", "status must be ISSUED, CORRECTED, CANCELLED, or CLOSED.", "status")
            _parse_dt(issued_at, "issued_at")
            if vendor_id != VENDOR_ID:
                raise _ToolError("invalid_vendor", f"vendor_id must be {VENDOR_ID}.", "vendor_id")
            if vendor_name != VENDOR_NAME:
                raise _ToolError("invalid_vendor", f"vendor_name must be {VENDOR_NAME}.", "vendor_name")
            if ship_to_site_id != SITE_ID:
                raise _ToolError("invalid_site", f"ship_to_site_id must be {SITE_ID}.", "ship_to_site_id")

            record = PurchaseOrder(
                purchase_order_id=po_id,
                version=version_value,
                supersedes_version=supersedes_version,
                request_id=request_id,
                request_version=request_version,
                vendor_id=vendor_id,
                vendor_name=vendor_name,
                project_id=project_id,
                ship_to_site_id=ship_to_site_id,
                line_description=line_description,
                quantity=quantity_value,
                unit=unit_value,
                unit_price=unit_price_value,
                amount=amount_value,
                currency=currency,
                payment_terms=payment_terms,
                promised_ship_date=promised_ship_date,
                status=status,
                issued_at=issued_at,
            )
            candidate = self.config.model_copy(deep=True)
            record_key = _ver_key(po_id, version_value)
            existing = candidate.purchase_orders.get(record_key)
            if existing is not None:
                if existing.model_dump() == record.model_dump():
                    raise _ToolError(
                        "duplicate_import",
                        f"Purchase order {po_id} version {version_value} was already imported.",
                        "purchase_order_id",
                    )
                raise _ToolError(
                    "version_conflict",
                    f"Purchase order {po_id} version {version_value} already exists with different values.",
                    "version",
                )
            if version_value == 1:
                if supersedes_version is not None:
                    raise _ToolError("invalid_version", "Version 1 supersedes_version must be null.", "supersedes_version")
                if _matching(candidate.purchase_orders, "purchase_order_id", po_id):
                    raise _ToolError("version_conflict", f"Purchase order {po_id} already has a later version.", "version")
            else:
                if supersedes_version != version_value - 1:
                    raise _ToolError(
                        "invalid_predecessor",
                        f"Version {version_value} supersedes_version must be {version_value - 1}.",
                        "supersedes_version",
                    )
                current = _current_record(candidate.purchase_orders, "purchase_order_id", po_id)
                if current is None or current.version != version_value - 1:
                    current_version = None if current is None else current.version
                    raise _ToolError(
                        "predecessor_not_current",
                        f"Purchase order {po_id} version {version_value} requires current version {version_value - 1}; current is {current_version}.",
                        "supersedes_version",
                    )
            candidate.purchase_orders[record_key] = record
            result = record.model_dump()
            self._commit(candidate)
            return result
        except _ToolError as exc:
            return exc.to_dict()
        except ValidationError as exc:
            return _pydantic_error(exc)

    @tool
    def list_purchase_orders(
        self,
        purchase_order_id: Optional[str] = None,
        version: Optional[int] = None,
    ) -> dict:
        """List imported purchase-order wire versions.

        Args:
            purchase_order_id: PO business ID to filter; omit for all POs.
            version: Exact PO version to filter; omit for all versions.

        Returns:
            An items array of full PO wire records sorted by purchase_order_id and version, including CANCELLED and CLOSED versions.
        """
        try:
            if purchase_order_id is not None:
                _require_str(purchase_order_id, "purchase_order_id")
            if version is not None:
                _require_int(version, "version", positive=True)
            rows = list(self.config.purchase_orders.values())
            if purchase_order_id is not None:
                rows = [row for row in rows if row.purchase_order_id == purchase_order_id]
            if version is not None:
                rows = [row for row in rows if row.version == version]
            rows.sort(key=lambda row: (row.purchase_order_id, row.version))
            return {"items": [row.model_dump() for row in rows]}
        except _ToolError as exc:
            return exc.to_dict()

    @tool
    def save_shipment_draft(
        self,
        draft_id: Optional[str] = None,
        shipment_id: Optional[str] = None,
        purchase_order_id: Optional[str] = None,
        carrier: Optional[str] = None,
        tracking_number: Optional[str] = None,
        shipped_at: Optional[DateTimeStr] = None,
        estimated_delivery: Optional[DateStr] = None,
        package_count: Optional[int] = None,
        total_weight_lb: Optional[float] = None,
        quantity_shipped: Optional[float] = None,
    ) -> dict:
        """Create or update an unsent shipment-confirmation draft.

        Args:
            draft_id: Existing SHIPMENT_CONFIRMATION draft to update; omit to create a draft.
            shipment_id: Existing shipment business ID for a correction; omit for a new shipment.
            purchase_order_id: PO to ship against; required for a new draft and immutable for an existing shipment.
            carrier: Carrier name; required for a new draft.
            tracking_number: Tracking number, nullable until assigned.
            shipped_at: Dispatch instant; defaults to current_time for a new draft.
            estimated_delivery: Calendar date YYYY-MM-DD, on or after the local shipped date.
            package_count: Positive integer package count.
            total_weight_lb: Positive decimal pounds.
            quantity_shipped: Positive decimal quantity in this shipment.

        Returns:
            The local draft with draft_id, business_id (null when no shipment id is reserved yet; export then assigns the next SHIP-KEY id), base_version, payload, and timestamps; invalid input returns an error envelope.
        """
        try:
            if draft_id is not None:
                _require_str(draft_id, "draft_id")
            if shipment_id is not None:
                _require_str(shipment_id, "shipment_id")
            if purchase_order_id is not None:
                _require_nonempty_str(purchase_order_id, "purchase_order_id")
            if carrier is not None:
                _require_nonempty_str(carrier, "carrier")
            if tracking_number is not None:
                _require_nonempty_str(tracking_number, "tracking_number")
            if shipped_at is not None:
                _parse_dt(shipped_at, "shipped_at")
            if estimated_delivery is not None:
                _parse_calendar_date(estimated_delivery, "estimated_delivery")
            if package_count is not None:
                _require_int(package_count, "package_count", positive=True)
            if total_weight_lb is not None:
                _require_number(total_weight_lb, "total_weight_lb", positive=True)
            if quantity_shipped is not None:
                _require_number(quantity_shipped, "quantity_shipped", positive=True)

            candidate = self.config.model_copy(deep=True)
            draft: Optional[LocalDraft] = None
            if draft_id is not None:
                _, draft = self._draft(candidate, draft_id)
                if draft.draft_type != "SHIPMENT_CONFIRMATION":
                    raise _ToolError("draft_type_mismatch", f"Draft {draft_id} is not a SHIPMENT_CONFIRMATION draft.", "draft_id")
                if shipment_id is not None and shipment_id != draft.business_id:
                    raise _ToolError(
                        "draft_target_conflict",
                        f"Draft {draft_id} targets {draft.business_id}, not {shipment_id}.",
                        "shipment_id",
                    )

            existing: Optional[ShipmentConfirmation] = None
            if draft is not None:
                target_business_id = draft.business_id
                base_version = draft.base_version
                if base_version is None:
                    if target_business_id and _matching(candidate.shipments, "shipment_id", target_business_id):
                        raise _ToolError(
                            "stale_draft",
                            f"Draft {draft.draft_id} reserved {target_business_id}, which now has sent versions.",
                            "draft_id",
                        )
                else:
                    if not target_business_id:
                        raise _ToolError("missing_business_id", f"Draft {draft.draft_id} has no shipment_id.", "draft_id")
                    existing = _current_record(candidate.shipments, "shipment_id", target_business_id)
                    if existing is None:
                        raise _ToolError("shipment_not_found", f"Shipment {target_business_id} does not exist.", "shipment_id")
                    if existing.status == "CANCELLED":
                        raise _ToolError("terminal_record", f"Shipment {target_business_id} is CANCELLED.", "shipment_id")
                    if existing.version != base_version:
                        raise _ToolError(
                            "stale_draft",
                            f"Draft {draft.draft_id} is based on version {base_version}; {target_business_id} is now version {existing.version}.",
                            "draft_id",
                        )
            elif shipment_id is not None:
                existing = _current_record(candidate.shipments, "shipment_id", shipment_id)
                if existing is None:
                    raise _ToolError("shipment_not_found", f"Shipment {shipment_id} does not exist.", "shipment_id")
                if existing.status == "CANCELLED":
                    raise _ToolError("terminal_record", f"Shipment {shipment_id} is CANCELLED.", "shipment_id")
                target_business_id = shipment_id
                base_version = existing.version
            else:
                target_business_id = _next_shipment_id(candidate)
                base_version = None

            defaults = draft.payload if draft is not None else None
            if existing is not None:
                if purchase_order_id is not None and purchase_order_id != existing.purchase_order_id:
                    raise _ToolError(
                        "subject_key_change",
                        f"Shipment {existing.shipment_id} cites {existing.purchase_order_id}; changing the PO requires a new shipment_id and cancellation of the old shipment.",
                        "purchase_order_id",
                    )
                po_id = existing.purchase_order_id
                po_version = existing.purchase_order_version
                default_purchase_order_id = existing.purchase_order_id
                default_purchase_order_version = existing.purchase_order_version
                default_carrier = existing.carrier
                default_tracking = existing.tracking_number
                default_shipped_at = existing.shipped_at
                default_estimated = existing.estimated_delivery
                default_package_count = existing.package_count
                default_weight = existing.total_weight_lb
                default_quantity = existing.quantity_shipped
                default_unit = existing.unit
                default_vendor_id = existing.vendor_id
                if defaults is not None:
                    default_carrier = defaults.carrier if defaults.carrier is not None else default_carrier
                    default_tracking = defaults.tracking_number
                    default_shipped_at = defaults.shipped_at if defaults.shipped_at is not None else default_shipped_at
                    default_estimated = defaults.estimated_delivery if defaults.estimated_delivery is not None else default_estimated
                    default_package_count = defaults.package_count if defaults.package_count is not None else default_package_count
                    default_weight = defaults.total_weight_lb if defaults.total_weight_lb is not None else default_weight
                    default_quantity = defaults.quantity_shipped if defaults.quantity_shipped is not None else default_quantity
            else:
                po_id = purchase_order_id if purchase_order_id is not None else (defaults.purchase_order_id if defaults else None)
                if not po_id:
                    raise _ToolError("missing_argument", "purchase_order_id is required for a new shipment draft.", "purchase_order_id")
                current_po = _current_record(candidate.purchase_orders, "purchase_order_id", po_id)
                if current_po is None:
                    raise _ToolError("unknown_purchase_order", f"Purchase order {po_id} has not been imported.", "purchase_order_id")
                if current_po.status not in ("ISSUED", "CORRECTED"):
                    raise _ToolError(
                        "purchase_order_not_active",
                        f"Purchase order {po_id} current status is {current_po.status}; a new shipment requires ISSUED or CORRECTED.",
                        "purchase_order_id",
                    )
                po_version = current_po.version
                default_purchase_order_id = po_id
                default_purchase_order_version = current_po.version
                default_carrier = None
                default_tracking = None
                default_shipped_at = candidate.current_time
                default_estimated = None
                default_package_count = None
                default_weight = None
                default_quantity = None
                default_unit = current_po.unit
                default_vendor_id = VENDOR_ID
                if defaults is not None:
                    default_carrier = defaults.carrier
                    default_tracking = defaults.tracking_number
                    default_shipped_at = defaults.shipped_at if defaults.shipped_at is not None else default_shipped_at
                    default_estimated = defaults.estimated_delivery
                    default_package_count = defaults.package_count
                    default_weight = defaults.total_weight_lb
                    default_quantity = defaults.quantity_shipped

            effective_carrier = carrier if carrier is not None else default_carrier
            effective_tracking = tracking_number if tracking_number is not None else default_tracking
            effective_shipped_at = shipped_at if shipped_at is not None else default_shipped_at
            effective_estimated = estimated_delivery if estimated_delivery is not None else default_estimated
            effective_package_count = package_count if package_count is not None else default_package_count
            effective_weight = total_weight_lb if total_weight_lb is not None else default_weight
            effective_quantity = quantity_shipped if quantity_shipped is not None else default_quantity

            _validate_shipment_values(
                candidate,
                default_purchase_order_id,
                default_purchase_order_version,
                default_unit,
                effective_carrier,
                effective_tracking,
                effective_shipped_at,
                effective_estimated,
                effective_package_count,
                effective_weight,
                effective_quantity,
                enforce_current_active_po=existing is None,
                check_cumulative=existing is None,
                exclude_shipment_id=None,
            )

            payload = DraftPayload(
                vendor_id=default_vendor_id,
                purchase_order_id=default_purchase_order_id,
                purchase_order_version=default_purchase_order_version,
                carrier=effective_carrier,
                tracking_number=effective_tracking,
                shipped_at=effective_shipped_at,
                estimated_delivery=effective_estimated,
                package_count=effective_package_count,
                total_weight_lb=effective_weight,
                quantity_shipped=effective_quantity,
                unit=default_unit,
            )
            now = candidate.current_time
            if draft is None:
                new_id = _next_draft_id(candidate)
                draft = LocalDraft(
                    draft_id=new_id,
                    draft_type="SHIPMENT_CONFIRMATION",
                    business_id=target_business_id,
                    base_version=base_version,
                    payload=payload,
                    created_at=now,
                    updated_at=now,
                    local_visit_id=None,
                )
                candidate.drafts[new_id] = draft
            else:
                draft.business_id = target_business_id
                draft.base_version = base_version
                draft.payload = payload
                draft.updated_at = now
                candidate.drafts[draft.draft_id] = draft
            result = _draft_public(draft)
            self._commit(candidate)
            return result
        except _ToolError as exc:
            return exc.to_dict()
        except ValidationError as exc:
            return _pydantic_error(exc)

    @tool
    def export_shipment_confirmation(
        self,
        draft_id: str,
        status: Literal["SHIPPED", "CORRECTED", "CANCELLED"],
    ) -> dict:
        """Export a shipment draft to PurchasingDesk as a versioned shipment confirmation.

        A SHIPPED export of a draft without a shipment_id assigns the next SHIP-KEY-NNNNN identifier.

        Args:
            draft_id: SHIPMENT_CONFIRMATION draft ID from save_shipment_draft or list_drafts.
            status: Exact export status SHIPPED, CORRECTED, or CANCELLED.

        Returns:
            The exact shipment wire object with shipment_id (assigned when the draft has none), version, status, PO citation, and dispatch evidence; refused requests return an error envelope.
        """
        try:
            _require_str(draft_id, "draft_id")
            _require_str(status, "status")
            if status not in ("SHIPPED", "CORRECTED", "CANCELLED"):
                raise _ToolError("invalid_status", "status must be SHIPPED, CORRECTED, or CANCELLED.", "status")
            candidate = self.config.model_copy(deep=True)
            key, draft = self._draft(candidate, draft_id)
            if draft.draft_type != "SHIPMENT_CONFIRMATION":
                raise _ToolError("draft_type_mismatch", f"Draft {draft_id} is not a SHIPMENT_CONFIRMATION draft.", "draft_id")
            target_business_id = draft.business_id
            current: Optional[ShipmentConfirmation] = None
            if target_business_id:
                current = _current_record(candidate.shipments, "shipment_id", target_business_id)

            if status == "SHIPPED":
                if draft.base_version is not None:
                    raise _ToolError("wrong_target", "SHIPPED requires a new shipment draft with no base version.", "status")
                version = 1
                supersedes: Optional[int] = None
                wire_status: ShipmentStatus = "SHIPPED"
                values = draft.payload
                _validate_shipment_values(
                    candidate,
                    values.purchase_order_id,
                    values.purchase_order_version,
                    values.unit,
                    values.carrier,
                    values.tracking_number,
                    values.shipped_at,
                    values.estimated_delivery,
                    values.package_count,
                    values.total_weight_lb,
                    values.quantity_shipped,
                    enforce_current_active_po=True,
                    check_cumulative=True,
                    exclude_shipment_id=None,
                )
                if target_business_id:
                    if _matching(candidate.shipments, "shipment_id", target_business_id):
                        raise _ToolError(
                            "wrong_target",
                            f"Shipment {target_business_id} already has versions.",
                            "shipment_id",
                        )
                else:
                    target_business_id = _next_shipment_id(candidate)
            elif status == "CORRECTED":
                if draft.base_version is None or not target_business_id:
                    raise _ToolError("wrong_target", "CORRECTED requires an existing shipment draft.", "status")
                if current is None:
                    raise _ToolError("shipment_not_found", f"Shipment {target_business_id} does not exist.", "shipment_id")
                if current.status == "CANCELLED":
                    raise _ToolError("terminal_record", f"Shipment {target_business_id} is CANCELLED.", "shipment_id")
                if current.version != draft.base_version:
                    raise _ToolError("stale_draft", f"Draft {draft_id} is based on version {draft.base_version}; current is {current.version}.", "draft_id")
                values = draft.payload
                if values.purchase_order_id != current.purchase_order_id or values.purchase_order_version != current.purchase_order_version:
                    raise _ToolError(
                        "subject_key_change",
                        "A shipment correction must preserve purchase_order_id and purchase_order_version.",
                        "purchase_order_id",
                    )
                version = current.version + 1
                supersedes = current.version
                wire_status = "CORRECTED"
                _validate_shipment_values(
                    candidate,
                    values.purchase_order_id,
                    values.purchase_order_version,
                    values.unit,
                    values.carrier,
                    values.tracking_number,
                    values.shipped_at,
                    values.estimated_delivery,
                    values.package_count,
                    values.total_weight_lb,
                    values.quantity_shipped,
                    enforce_current_active_po=False,
                    check_cumulative=True,
                    exclude_shipment_id=current.shipment_id,
                )
            else:
                if draft.base_version is None or not target_business_id:
                    raise _ToolError("wrong_target", "CANCELLED requires an existing shipment draft.", "status")
                if current is None:
                    raise _ToolError("shipment_not_found", f"Shipment {target_business_id} does not exist.", "shipment_id")
                if current.status == "CANCELLED":
                    raise _ToolError("terminal_record", f"Shipment {target_business_id} is already CANCELLED.", "shipment_id")
                if current.version != draft.base_version:
                    raise _ToolError("stale_draft", f"Draft {draft_id} is based on version {draft.base_version}; current is {current.version}.", "draft_id")
                version = current.version + 1
                supersedes = current.version
                wire_status = "CANCELLED"
                values = DraftPayload(
                    vendor_id=current.vendor_id,
                    purchase_order_id=current.purchase_order_id,
                    purchase_order_version=current.purchase_order_version,
                    carrier=current.carrier,
                    tracking_number=current.tracking_number,
                    shipped_at=current.shipped_at,
                    estimated_delivery=current.estimated_delivery,
                    package_count=current.package_count,
                    total_weight_lb=current.total_weight_lb,
                    quantity_shipped=current.quantity_shipped,
                    unit=current.unit,
                )

            if not target_business_id:
                raise _ToolError(
                    "missing_business_id",
                    f"Draft {draft_id} has no shipment_id and none could be allocated.",
                    "draft_id",
                )
            record = ShipmentConfirmation(
                shipment_id=target_business_id,
                version=version,
                supersedes_version=supersedes,
                purchase_order_id=values.purchase_order_id,
                purchase_order_version=values.purchase_order_version,
                vendor_id=values.vendor_id,
                carrier=values.carrier,
                tracking_number=values.tracking_number,
                shipped_at=values.shipped_at,
                estimated_delivery=values.estimated_delivery,
                package_count=values.package_count,
                total_weight_lb=values.total_weight_lb,
                quantity_shipped=values.quantity_shipped,
                unit=values.unit,
                status=wire_status,
            )
            record_key = _ver_key(target_business_id, version)
            if record_key in candidate.shipments:
                raise _ToolError("version_conflict", f"Shipment {target_business_id} version {version} already exists.", "version")
            candidate.shipments[record_key] = record
            del candidate.drafts[key]
            result = record.model_dump()
            self._commit(candidate)
            return result
        except _ToolError as exc:
            return exc.to_dict()
        except ValidationError as exc:
            return _pydantic_error(exc)

    @tool
    def list_shipments(
        self,
        shipment_id: Optional[str] = None,
        purchase_order_id: Optional[str] = None,
        version: Optional[int] = None,
    ) -> dict:
        """List stored shipment-confirmation wire versions.

        Args:
            shipment_id: Shipment business ID to filter; omit for all shipments.
            purchase_order_id: PO business ID to filter shipments; omit for all POs.
            version: Exact shipment version to filter; omit for all versions.

        Returns:
            An items array of full shipment wire records sorted by shipment_id and version, including CANCELLED versions.
        """
        try:
            if shipment_id is not None:
                _require_str(shipment_id, "shipment_id")
            if purchase_order_id is not None:
                _require_str(purchase_order_id, "purchase_order_id")
            if version is not None:
                _require_int(version, "version", positive=True)
            rows = list(self.config.shipments.values())
            if shipment_id is not None:
                rows = [row for row in rows if row.shipment_id == shipment_id]
            if purchase_order_id is not None:
                rows = [row for row in rows if row.purchase_order_id == purchase_order_id]
            if version is not None:
                rows = [row for row in rows if row.version == version]
            rows.sort(key=lambda row: (row.shipment_id, row.version))
            return {"items": [row.model_dump() for row in rows]}
        except _ToolError as exc:
            return exc.to_dict()

    @tool
    def import_service_request(
        self,
        service_request_id: str,
        version: int,
        supersedes_version: Optional[int],
        project_id: str,
        site_id: str,
        asset_id: str,
        vendor_id: str,
        approval_id: str,
        approval_version: int,
        problem_description: str,
        requested_start: DateTimeStr,
        requested_end: DateTimeStr,
        priority: str,
        status: Literal["SUBMITTED", "CORRECTED", "CANCELLED"],
        submitted_at: DateTimeStr,
    ) -> dict:
        """Import a service-request version from ShopOffice.

        Args:
            service_request_id: SR business ID.
            version: Positive integer version being imported.
            supersedes_version: Null on version 1; otherwise the immediately prior integer version.
            project_id: Shared project code, preserved as received.
            site_id: Must be SITE-SAU-01.
            asset_id: Received asset text; no local asset master is required.
            vendor_id: Must be VND-KEY-014.
            approval_id: Opaque cited approval ID, preserved without validation.
            approval_version: Opaque cited approval version.
            problem_description: Reported problem description.
            requested_start: Requested service-window start instant.
            requested_end: Requested service-window end instant.
            priority: Producer-supplied priority, preserved as received.
            status: SUBMITTED, CORRECTED, or CANCELLED.
            submitted_at: Timezone-aware SR submission instant.

        Returns:
            The stored SR wire record with every received value preserved; exact duplicates return duplicate_import without a write.
        """
        try:
            sr_id = _require_nonempty_str(service_request_id, "service_request_id")
            version_value = _require_int(version, "version", positive=True)
            if supersedes_version is not None:
                _require_int(supersedes_version, "supersedes_version", positive=True)
            _require_str(project_id, "project_id")
            _require_str(site_id, "site_id")
            _require_str(asset_id, "asset_id")
            _require_str(vendor_id, "vendor_id")
            _require_str(approval_id, "approval_id")
            _require_int(approval_version, "approval_version", positive=True)
            _require_str(problem_description, "problem_description")
            _parse_dt(requested_start, "requested_start")
            _parse_dt(requested_end, "requested_end")
            _require_str(priority, "priority")
            _require_str(status, "status")
            if status not in ("SUBMITTED", "CORRECTED", "CANCELLED"):
                raise _ToolError("invalid_status", "status must be SUBMITTED, CORRECTED, or CANCELLED.", "status")
            _parse_dt(submitted_at, "submitted_at")
            if site_id != SITE_ID:
                raise _ToolError("invalid_site", f"site_id must be {SITE_ID}.", "site_id")
            if vendor_id != VENDOR_ID:
                raise _ToolError("invalid_vendor", f"vendor_id must be {VENDOR_ID}.", "vendor_id")

            record = ServiceRequest(
                service_request_id=sr_id,
                version=version_value,
                supersedes_version=supersedes_version,
                project_id=project_id,
                site_id=site_id,
                asset_id=asset_id,
                vendor_id=vendor_id,
                approval_id=approval_id,
                approval_version=approval_version,
                problem_description=problem_description,
                requested_start=requested_start,
                requested_end=requested_end,
                priority=priority,
                status=status,
                submitted_at=submitted_at,
            )
            candidate = self.config.model_copy(deep=True)
            record_key = _ver_key(sr_id, version_value)
            existing = candidate.service_requests.get(record_key)
            if existing is not None:
                if existing.model_dump() == record.model_dump():
                    raise _ToolError(
                        "duplicate_import",
                        f"Service request {sr_id} version {version_value} was already imported.",
                        "service_request_id",
                    )
                raise _ToolError(
                    "version_conflict",
                    f"Service request {sr_id} version {version_value} already exists with different values.",
                    "version",
                )
            if version_value == 1:
                if supersedes_version is not None:
                    raise _ToolError("invalid_version", "Version 1 supersedes_version must be null.", "supersedes_version")
                if _matching(candidate.service_requests, "service_request_id", sr_id):
                    raise _ToolError("version_conflict", f"Service request {sr_id} already has a later version.", "version")
            else:
                if supersedes_version != version_value - 1:
                    raise _ToolError(
                        "invalid_predecessor",
                        f"Version {version_value} supersedes_version must be {version_value - 1}.",
                        "supersedes_version",
                    )
                current = _current_record(candidate.service_requests, "service_request_id", sr_id)
                if current is None or current.version != version_value - 1:
                    current_version = None if current is None else current.version
                    raise _ToolError(
                        "predecessor_not_current",
                        f"Service request {sr_id} version {version_value} requires current version {version_value - 1}; current is {current_version}.",
                        "supersedes_version",
                    )
            candidate.service_requests[record_key] = record
            result = record.model_dump()
            self._commit(candidate)
            return result
        except _ToolError as exc:
            return exc.to_dict()
        except ValidationError as exc:
            return _pydantic_error(exc)

    @tool
    def list_service_requests(
        self,
        service_request_id: Optional[str] = None,
        version: Optional[int] = None,
    ) -> dict:
        """List imported service-request wire versions.

        Args:
            service_request_id: SR business ID to filter; omit for all service requests.
            version: Exact SR version to filter; omit for all versions.

        Returns:
            An items array of full SR wire records sorted by service_request_id and version, including CANCELLED versions.
        """
        try:
            if service_request_id is not None:
                _require_str(service_request_id, "service_request_id")
            if version is not None:
                _require_int(version, "version", positive=True)
            rows = list(self.config.service_requests.values())
            if service_request_id is not None:
                rows = [row for row in rows if row.service_request_id == service_request_id]
            if version is not None:
                rows = [row for row in rows if row.version == version]
            rows.sort(key=lambda row: (row.service_request_id, row.version))
            return {"items": [row.model_dump() for row in rows]}
        except _ToolError as exc:
            return exc.to_dict()

    @tool
    def list_technicians(self) -> dict:
        """List local technician reference records for visit assignment.

        Returns:
            An items array with technician_id, name, skills, and active; use technician_id in create_service_visit.
        """
        rows = sorted(self.config.technicians.values(), key=lambda row: row.technician_id)
        return {"items": [row.model_dump() for row in rows]}

    @tool
    def create_service_visit(
        self,
        service_request_id: str,
        technician_id: str,
        scheduled_start: DateTimeStr,
        scheduled_end: DateTimeStr,
    ) -> dict:
        """Schedule an active technician visit against the current service-request version.

        Args:
            service_request_id: Current SR business ID from list_service_requests.
            technician_id: Active technician ID from list_technicians.
            scheduled_start: Scheduled start instant, not before current_time.
            scheduled_end: Scheduled end instant, after scheduled_start.

        Returns:
            The SCHEDULED ServiceVisit with visit_id, cited SR version, technician, and schedule; cancelled or stale requests and invalid windows return an error envelope.
        """
        try:
            sr_id = _require_nonempty_str(service_request_id, "service_request_id")
            tech_id = _require_nonempty_str(technician_id, "technician_id")
            start = _parse_dt(scheduled_start, "scheduled_start")
            end = _parse_dt(scheduled_end, "scheduled_end")
            candidate = self.config.model_copy(deep=True)
            current_sr = _current_record(candidate.service_requests, "service_request_id", sr_id)
            if current_sr is None:
                raise _ToolError("service_request_not_found", f"Service request {sr_id} does not exist.", "service_request_id")
            all_versions = _matching(candidate.service_requests, "service_request_id", sr_id)
            if any(row.status == "CANCELLED" for row in all_versions):
                raise _ToolError(
                    "service_request_cancelled",
                    f"Service request {sr_id} has a CANCELLED version and cannot support a new visit.",
                    "service_request_id",
                )
            if current_sr.status not in ("SUBMITTED", "CORRECTED"):
                raise _ToolError(
                    "service_request_not_dispatchable",
                    f"Service request {sr_id} current status is {current_sr.status}; new dispatch requires SUBMITTED or CORRECTED.",
                    "service_request_id",
                )
            technician = candidate.technicians.get(tech_id)
            if technician is None:
                for candidate_technician in candidate.technicians.values():
                    if candidate_technician.technician_id == tech_id:
                        technician = candidate_technician
                        break
            if technician is None or not technician.active:
                raise _ToolError("inactive_technician", f"Technician {tech_id} does not exist or is not active.", "technician_id")
            now = _state_now(candidate)
            if start < now:
                raise _ToolError("past_schedule", f"scheduled_start {scheduled_start} is before current_time {candidate.current_time}.", "scheduled_start")
            if end <= start:
                raise _ToolError("invalid_schedule", "scheduled_end must be after scheduled_start.", "scheduled_end")
            requested_start = _parse_dt(current_sr.requested_start, "requested_start")
            requested_end = _parse_dt(current_sr.requested_end, "requested_end")
            if requested_end >= now:
                if start < requested_start or end > requested_end:
                    raise _ToolError(
                        "outside_requested_window",
                        f"The scheduled window must fall within {current_sr.requested_start} to {current_sr.requested_end}.",
                        "scheduled_start",
                    )
            visit = ServiceVisit(
                visit_id=_next_visit_id(candidate),
                service_request_id=sr_id,
                service_request_version=current_sr.version,
                technician_id=tech_id,
                scheduled_start=scheduled_start,
                scheduled_end=scheduled_end,
                arrived_at=None,
                completed_at=None,
                status="SCHEDULED",
                cancellation_reason=None,
                cancelled_at=None,
            )
            candidate.service_visits[visit.visit_id] = visit
            result = visit.model_dump()
            self._commit(candidate)
            return result
        except _ToolError as exc:
            return exc.to_dict()
        except ValidationError as exc:
            return _pydantic_error(exc)

    @tool
    def record_service_visit_event(
        self,
        visit_id: str,
        event: Literal["ARRIVED", "COMPLETE"],
        occurred_at: DateTimeStr,
    ) -> dict:
        """Record actual arrival or completion evidence on a dispatched visit.

        Args:
            visit_id: Local visit ID from create_service_visit or list_service_visits.
            event: Exact event ARRIVED or COMPLETE.
            occurred_at: Actual event instant, not after current_time.

        Returns:
            The updated ServiceVisit with arrived_at or completed_at and its new status; invalid transitions return an error envelope.
        """
        try:
            visit_key = _require_nonempty_str(visit_id, "visit_id")
            _require_str(event, "event")
            if event not in ("ARRIVED", "COMPLETE"):
                raise _ToolError("invalid_event", "event must be ARRIVED or COMPLETE.", "event")
            occurred = _parse_dt(occurred_at, "occurred_at")
            candidate = self.config.model_copy(deep=True)
            visit = candidate.service_visits.get(visit_key)
            if visit is None:
                for candidate_visit in candidate.service_visits.values():
                    if candidate_visit.visit_id == visit_key:
                        visit = candidate_visit
                        break
            if visit is None:
                raise _ToolError("visit_not_found", f"Service visit {visit_id} does not exist.", "visit_id")
            now = _state_now(candidate)
            if occurred > now:
                raise _ToolError("future_event", f"occurred_at {occurred_at} is after current_time {candidate.current_time}.", "occurred_at")

            if event == "ARRIVED":
                if visit.status != "SCHEDULED":
                    raise _ToolError("invalid_transition", f"ARRIVED requires SCHEDULED; visit {visit_id} is {visit.status}.", "event")
                current_sr = _current_record(candidate.service_requests, "service_request_id", visit.service_request_id)
                if current_sr is None:
                    raise _ToolError("service_request_not_found", f"Service request {visit.service_request_id} does not exist.", "service_request_id")
                if current_sr.version != visit.service_request_version:
                    raise _ToolError(
                        "stale_service_request",
                        f"Visit {visit_id} cites version {visit.service_request_version}; current version is {current_sr.version}. Cancel and recreate the visit.",
                        "visit_id",
                    )
                all_versions = _matching(candidate.service_requests, "service_request_id", visit.service_request_id)
                if current_sr.status == "CANCELLED" or any(row.status == "CANCELLED" for row in all_versions):
                    raise _ToolError("service_request_cancelled", f"Service request {visit.service_request_id} is cancelled.", "visit_id")
                sr_submitted = _parse_dt(current_sr.submitted_at, "submitted_at")
                if occurred < sr_submitted:
                    raise _ToolError(
                        "invalid_event_time",
                        f"occurred_at {occurred_at} is before the cited SR submitted_at {current_sr.submitted_at}.",
                        "occurred_at",
                    )
                visit.arrived_at = occurred_at
                visit.status = "IN_PROGRESS"
            else:
                if visit.status != "IN_PROGRESS":
                    raise _ToolError("invalid_transition", f"COMPLETE requires IN_PROGRESS; visit {visit_id} is {visit.status}.", "event")
                if visit.arrived_at is None:
                    raise _ToolError("missing_arrival", f"Visit {visit_id} has no arrival evidence.", "visit_id")
                arrived = _parse_dt(visit.arrived_at, "arrived_at")
                if occurred < arrived:
                    raise _ToolError(
                        "invalid_event_time",
                        f"occurred_at {occurred_at} is before arrived_at {visit.arrived_at}.",
                        "occurred_at",
                    )
                visit.completed_at = occurred_at
                visit.status = "COMPLETE"
            candidate.service_visits[visit.visit_id] = visit
            result = visit.model_dump()
            self._commit(candidate)
            return result
        except _ToolError as exc:
            return exc.to_dict()
        except ValidationError as exc:
            return _pydantic_error(exc)

    @tool
    def cancel_service_visit(
        self,
        visit_id: str,
        cancellation_reason: str,
    ) -> dict:
        """Cancel a scheduled or in-progress local service visit.

        Args:
            visit_id: Local visit ID from create_service_visit or list_service_visits.
            cancellation_reason: Non-empty local reason retained on the visit.

        Returns:
            The updated CANCELLED ServiceVisit with cancellation_reason and cancelled_at; COMPLETE or already-cancelled visits return an error envelope.
        """
        try:
            visit_key = _require_nonempty_str(visit_id, "visit_id")
            reason = _require_nonempty_str(cancellation_reason, "cancellation_reason")
            candidate = self.config.model_copy(deep=True)
            visit = candidate.service_visits.get(visit_key)
            if visit is None:
                for candidate_visit in candidate.service_visits.values():
                    if candidate_visit.visit_id == visit_key:
                        visit = candidate_visit
                        break
            if visit is None:
                raise _ToolError("visit_not_found", f"Service visit {visit_id} does not exist.", "visit_id")
            if visit.status not in ("SCHEDULED", "IN_PROGRESS"):
                raise _ToolError("invalid_transition", f"Only SCHEDULED or IN_PROGRESS visits can be cancelled; visit {visit_id} is {visit.status}.", "visit_id")
            visit.status = "CANCELLED"
            visit.cancellation_reason = reason
            visit.cancelled_at = candidate.current_time
            candidate.service_visits[visit.visit_id] = visit
            result = visit.model_dump()
            self._commit(candidate)
            return result
        except _ToolError as exc:
            return exc.to_dict()
        except ValidationError as exc:
            return _pydantic_error(exc)

    @tool
    def list_service_visits(
        self,
        visit_id: Optional[str] = None,
        service_request_id: Optional[str] = None,
        status: Optional[Literal["SCHEDULED", "IN_PROGRESS", "COMPLETE", "CANCELLED"]] = None,
    ) -> dict:
        """List local service visits and their dispatch evidence.

        Args:
            visit_id: Local visit ID to filter; omit for all visits.
            service_request_id: SR business ID to filter visits; omit for all service requests.
            status: Local status SCHEDULED, IN_PROGRESS, COMPLETE, or CANCELLED.

        Returns:
            An items array of ServiceVisit records sorted by visit_id, including arrival, completion, and cancellation fields.
        """
        try:
            if visit_id is not None:
                _require_str(visit_id, "visit_id")
            if service_request_id is not None:
                _require_str(service_request_id, "service_request_id")
            if status is not None:
                _require_str(status, "status")
                if status not in ("SCHEDULED", "IN_PROGRESS", "COMPLETE", "CANCELLED"):
                    raise _ToolError("invalid_status", "status must be SCHEDULED, IN_PROGRESS, COMPLETE, or CANCELLED.", "status")
            rows = list(self.config.service_visits.values())
            if visit_id is not None:
                rows = [row for row in rows if row.visit_id == visit_id]
            if service_request_id is not None:
                rows = [row for row in rows if row.service_request_id == service_request_id]
            if status is not None:
                rows = [row for row in rows if row.status == status]
            rows.sort(key=lambda row: row.visit_id)
            return {"items": [row.model_dump() for row in rows]}
        except _ToolError as exc:
            return exc.to_dict()

    @tool
    def save_service_report_draft(
        self,
        draft_id: Optional[str] = None,
        service_report_id: Optional[str] = None,
        visit_id: Optional[str] = None,
        technician_id: Optional[str] = None,
        work_performed: Optional[str] = None,
        labor_hours: Optional[float] = None,
        parts_amount: Optional[float] = None,
        next_service_due: Optional[DateStr] = None,
        arrived_at: Optional[DateTimeStr] = None,
        completed_at: Optional[DateTimeStr] = None,
    ) -> dict:
        """Create or update an unsent service-report draft from a completed visit.

        Args:
            draft_id: Existing SERVICE_REPORT draft to update; omit to create a draft.
            service_report_id: Existing report business ID for a correction or void; omit for a new report.
            visit_id: COMPLETE ServiceVisit ID for a new report; must match an existing report's local visit link.
            technician_id: Active technician ID used to derive technician_name; defaults to the visit or report value.
            work_performed: Non-empty work narrative.
            labor_hours: Non-negative decimal actual labor hours.
            parts_amount: Non-negative decimal USD parts amount.
            next_service_due: Calendar date YYYY-MM-DD on or after the local completion date.
            arrived_at: Arrival instant; defaults to the visit or report value.
            completed_at: Completion instant; defaults to the visit or report value.

        Returns:
            The local service-report draft with draft_id, business_id, base_version, payload, and timestamps; invalid input returns an error envelope.
        """
        try:
            if draft_id is not None:
                _require_str(draft_id, "draft_id")
            if service_report_id is not None:
                _require_str(service_report_id, "service_report_id")
            if visit_id is not None:
                _require_nonempty_str(visit_id, "visit_id")
            if technician_id is not None:
                _require_nonempty_str(technician_id, "technician_id")
            if work_performed is not None:
                _require_nonempty_str(work_performed, "work_performed")
            if labor_hours is not None:
                _require_number(labor_hours, "labor_hours", non_negative=True)
            if parts_amount is not None:
                _require_number(parts_amount, "parts_amount", non_negative=True)
            if next_service_due is not None:
                _parse_calendar_date(next_service_due, "next_service_due")
            if arrived_at is not None:
                _parse_dt(arrived_at, "arrived_at")
            if completed_at is not None:
                _parse_dt(completed_at, "completed_at")

            candidate = self.config.model_copy(deep=True)
            draft: Optional[LocalDraft] = None
            if draft_id is not None:
                _, draft = self._draft(candidate, draft_id)
                if draft.draft_type != "SERVICE_REPORT":
                    raise _ToolError("draft_type_mismatch", f"Draft {draft_id} is not a SERVICE_REPORT draft.", "draft_id")
                if service_report_id is not None and service_report_id != draft.business_id:
                    raise _ToolError(
                        "draft_target_conflict",
                        f"Draft {draft_id} targets {draft.business_id}, not {service_report_id}.",
                        "service_report_id",
                    )

            existing: Optional[ServiceReport] = None
            if draft is not None:
                target_business_id = draft.business_id
                base_version = draft.base_version
                if base_version is None:
                    if target_business_id and _matching(candidate.service_reports, "service_report_id", target_business_id):
                        raise _ToolError(
                            "stale_draft",
                            f"Draft {draft.draft_id} reserved {target_business_id}, which now has sent versions.",
                            "draft_id",
                        )
                else:
                    if not target_business_id:
                        raise _ToolError("missing_business_id", f"Draft {draft.draft_id} has no service_report_id.", "draft_id")
                    existing = _current_record(candidate.service_reports, "service_report_id", target_business_id)
                    if existing is None:
                        raise _ToolError("service_report_not_found", f"Service report {target_business_id} does not exist.", "service_report_id")
                    if existing.status == "VOID":
                        raise _ToolError("terminal_record", f"Service report {target_business_id} is VOID.", "service_report_id")
                    if existing.version != base_version:
                        raise _ToolError(
                            "stale_draft",
                            f"Draft {draft.draft_id} is based on version {base_version}; {target_business_id} is now version {existing.version}.",
                            "draft_id",
                        )
            elif service_report_id is not None:
                existing = _current_record(candidate.service_reports, "service_report_id", service_report_id)
                if existing is None:
                    raise _ToolError("service_report_not_found", f"Service report {service_report_id} does not exist.", "service_report_id")
                if existing.status == "VOID":
                    raise _ToolError("terminal_record", f"Service report {service_report_id} is VOID.", "service_report_id")
                target_business_id = service_report_id
                base_version = existing.version
            else:
                target_business_id = _next_report_id(candidate)
                base_version = None

            if not target_business_id:
                raise _ToolError("missing_business_id", "A service-report draft must have a service_report_id.")

            defaults = draft.payload if draft is not None else None
            if existing is not None:
                local_visit_id = existing.local_visit_id
                if visit_id is not None and visit_id != local_visit_id:
                    raise _ToolError(
                        "subject_key_change",
                        f"Service report {existing.service_report_id} is linked to visit {local_visit_id}; changing the visit requires a new report and voiding the old one.",
                        "visit_id",
                    )
                sr_id = existing.service_request_id
                sr_version = existing.service_request_version
                asset_id = existing.asset_id
                default_technician_name = existing.technician_name
                default_arrived = existing.arrived_at
                default_completed = existing.completed_at
                default_work = existing.work_performed
                default_labor = existing.labor_hours
                default_parts = existing.parts_amount
                default_next_due = existing.next_service_due
                if defaults is not None:
                    default_technician_name = defaults.technician_name if defaults.technician_name is not None else default_technician_name
                    default_arrived = defaults.arrived_at if defaults.arrived_at is not None else default_arrived
                    default_completed = defaults.completed_at if defaults.completed_at is not None else default_completed
                    default_work = defaults.work_performed if defaults.work_performed is not None else default_work
                    default_labor = defaults.labor_hours if defaults.labor_hours is not None else default_labor
                    default_parts = defaults.parts_amount if defaults.parts_amount is not None else default_parts
                    default_next_due = defaults.next_service_due if defaults.next_service_due is not None else default_next_due
            else:
                candidate_visit_id = visit_id if visit_id is not None else (draft.local_visit_id if draft is not None else None)
                if not candidate_visit_id:
                    raise _ToolError("missing_argument", "visit_id is required for a new service-report draft.", "visit_id")
                visit = candidate.service_visits.get(candidate_visit_id)
                if visit is None:
                    for candidate_visit in candidate.service_visits.values():
                        if candidate_visit.visit_id == candidate_visit_id:
                            visit = candidate_visit
                            break
                if visit is None:
                    raise _ToolError("visit_not_found", f"Service visit {candidate_visit_id} does not exist.", "visit_id")
                if visit.status != "COMPLETE":
                    raise _ToolError("visit_not_complete", f"Service visit {candidate_visit_id} is {visit.status}; a report requires COMPLETE.", "visit_id")
                local_visit_id = candidate_visit_id
                sr_id = visit.service_request_id
                sr_version = visit.service_request_version
                cited_sr = _record_at(candidate.service_requests, "service_request_id", sr_id, sr_version)
                if cited_sr is None:
                    raise _ToolError(
                        "unknown_service_request",
                        f"Service visit {candidate_visit_id} cites missing service_request_id {sr_id} version {sr_version}.",
                        "visit_id",
                    )
                asset_id = cited_sr.asset_id
                if _active_report_for_visit(candidate, local_visit_id):
                    raise _ToolError(
                        "duplicate_active_report",
                        f"Service visit {local_visit_id} already has a current COMPLETE or CORRECTED report.",
                        "visit_id",
                    )
                visit_technician = candidate.technicians.get(visit.technician_id)
                if visit_technician is None:
                    for candidate_technician in candidate.technicians.values():
                        if candidate_technician.technician_id == visit.technician_id:
                            visit_technician = candidate_technician
                            break
                default_technician_name = visit_technician.name if visit_technician is not None else None
                default_arrived = visit.arrived_at
                default_completed = visit.completed_at
                default_work = None
                default_labor = None
                default_parts = None
                default_next_due = None
                if defaults is not None and draft is not None and draft.local_visit_id == candidate_visit_id:
                    default_technician_name = defaults.technician_name if defaults.technician_name is not None else default_technician_name
                    default_arrived = defaults.arrived_at if defaults.arrived_at is not None else default_arrived
                    default_completed = defaults.completed_at if defaults.completed_at is not None else default_completed
                    default_work = defaults.work_performed if defaults.work_performed is not None else default_work
                    default_labor = defaults.labor_hours if defaults.labor_hours is not None else default_labor
                    default_parts = defaults.parts_amount if defaults.parts_amount is not None else default_parts
                    default_next_due = defaults.next_service_due if defaults.next_service_due is not None else default_next_due

            selected_technician_name = default_technician_name
            if technician_id is not None:
                selected_technician = candidate.technicians.get(technician_id)
                if selected_technician is None:
                    for candidate_technician in candidate.technicians.values():
                        if candidate_technician.technician_id == technician_id:
                            selected_technician = candidate_technician
                            break
                if selected_technician is None or not selected_technician.active:
                    raise _ToolError("inactive_technician", f"Technician {technician_id} does not exist or is not active.", "technician_id")
                selected_technician_name = selected_technician.name

            effective_work = work_performed if work_performed is not None else default_work
            effective_labor = labor_hours if labor_hours is not None else default_labor
            effective_parts = parts_amount if parts_amount is not None else default_parts
            effective_next_due = next_service_due if next_service_due is not None else default_next_due
            effective_arrived = arrived_at if arrived_at is not None else default_arrived
            effective_completed = completed_at if completed_at is not None else default_completed

            if effective_work is None:
                raise _ToolError("missing_argument", "work_performed is required for a service report.", "work_performed")
            if effective_labor is None:
                raise _ToolError("missing_argument", "labor_hours is required for a service report.", "labor_hours")
            if effective_parts is None:
                raise _ToolError("missing_argument", "parts_amount is required for a service report.", "parts_amount")
            if effective_next_due is None:
                raise _ToolError("missing_argument", "next_service_due is required for a service report.", "next_service_due")
            if effective_arrived is None:
                raise _ToolError("missing_argument", "arrived_at is required for a service report.", "arrived_at")
            if effective_completed is None:
                raise _ToolError("missing_argument", "completed_at is required for a service report.", "completed_at")
            if selected_technician_name is None:
                raise _ToolError("missing_technician", "A technician_name could not be derived for the service report.", "technician_id")

            _validate_report_values(
                candidate,
                sr_id,
                sr_version,
                asset_id,
                selected_technician_name,
                effective_arrived,
                effective_completed,
                effective_work,
                effective_labor,
                effective_parts,
                "USD",
                effective_next_due,
                local_visit_id,
            )

            payload = DraftPayload(
                service_request_id=sr_id,
                service_request_version=sr_version,
                asset_id=asset_id,
                technician_name=selected_technician_name,
                arrived_at=effective_arrived,
                completed_at=effective_completed,
                work_performed=effective_work,
                labor_hours=effective_labor,
                parts_amount=effective_parts,
                currency="USD",
                next_service_due=effective_next_due,
            )
            now = candidate.current_time
            if draft is None:
                new_id = _next_draft_id(candidate)
                draft = LocalDraft(
                    draft_id=new_id,
                    draft_type="SERVICE_REPORT",
                    business_id=target_business_id,
                    base_version=base_version,
                    payload=payload,
                    created_at=now,
                    updated_at=now,
                    local_visit_id=local_visit_id,
                )
                candidate.drafts[new_id] = draft
            else:
                draft.business_id = target_business_id
                draft.base_version = base_version
                draft.payload = payload
                draft.updated_at = now
                draft.local_visit_id = local_visit_id
                candidate.drafts[draft.draft_id] = draft
            result = _draft_public(draft)
            self._commit(candidate)
            return result
        except _ToolError as exc:
            return exc.to_dict()
        except ValidationError as exc:
            return _pydantic_error(exc)

    @tool
    def export_service_report(
        self,
        draft_id: str,
        status: Literal["COMPLETE", "CORRECTED", "VOID"],
    ) -> dict:
        """Export a service-report draft to ShopOffice as a versioned field-service report.

        Args:
            draft_id: SERVICE_REPORT draft ID from save_service_report_draft or list_drafts.
            status: Exact export status COMPLETE, CORRECTED, or VOID.

        Returns:
            The exact service-report wire object with report ID, version, cited SR version, labor, parts, and next-service date; invalid targets return an error envelope.
        """
        try:
            _require_str(draft_id, "draft_id")
            _require_str(status, "status")
            if status not in ("COMPLETE", "CORRECTED", "VOID"):
                raise _ToolError("invalid_status", "status must be COMPLETE, CORRECTED, or VOID.", "status")
            candidate = self.config.model_copy(deep=True)
            key, draft = self._draft(candidate, draft_id)
            if draft.draft_type != "SERVICE_REPORT":
                raise _ToolError("draft_type_mismatch", f"Draft {draft_id} is not a SERVICE_REPORT draft.", "draft_id")
            target_business_id = draft.business_id
            if not target_business_id:
                raise _ToolError("missing_business_id", f"Draft {draft_id} has no service_report_id.", "draft_id")
            current = _current_record(candidate.service_reports, "service_report_id", target_business_id)

            if status == "COMPLETE":
                if draft.base_version is not None:
                    raise _ToolError("wrong_target", "COMPLETE requires a new service-report draft with no base version.", "status")
                if _matching(candidate.service_reports, "service_report_id", target_business_id):
                    raise _ToolError("wrong_target", f"Service report {target_business_id} already has versions.", "service_report_id")
                if not draft.local_visit_id:
                    raise _ToolError("missing_visit_link", f"Draft {draft_id} has no local visit link.", "draft_id")
                if _active_report_for_visit(candidate, draft.local_visit_id):
                    raise _ToolError(
                        "duplicate_active_report",
                        f"Service visit {draft.local_visit_id} already has a current COMPLETE or CORRECTED report.",
                        "draft_id",
                    )
                version = 1
                supersedes: Optional[int] = None
                wire_status: ReportStatus = "COMPLETE"
                values = draft.payload
                local_visit_id = draft.local_visit_id
            elif status == "CORRECTED":
                if draft.base_version is None:
                    raise _ToolError("wrong_target", "CORRECTED requires an existing service-report draft.", "status")
                if current is None:
                    raise _ToolError("service_report_not_found", f"Service report {target_business_id} does not exist.", "service_report_id")
                if current.status == "VOID":
                    raise _ToolError("terminal_record", f"Service report {target_business_id} is VOID.", "service_report_id")
                if current.version != draft.base_version:
                    raise _ToolError("stale_draft", f"Draft {draft_id} is based on version {draft.base_version}; current is {current.version}.", "draft_id")
                values = draft.payload
                if (
                    values.service_request_id != current.service_request_id
                    or values.service_request_version != current.service_request_version
                    or values.asset_id != current.asset_id
                    or draft.local_visit_id != current.local_visit_id
                ):
                    raise _ToolError(
                        "subject_key_change",
                        "A service-report correction must preserve the service request, cited version, asset, and visit link.",
                        "service_report_id",
                    )
                version = current.version + 1
                supersedes = current.version
                wire_status = "CORRECTED"
                local_visit_id = current.local_visit_id
            else:
                if draft.base_version is None:
                    raise _ToolError("wrong_target", "VOID requires an existing service-report draft.", "status")
                if current is None:
                    raise _ToolError("service_report_not_found", f"Service report {target_business_id} does not exist.", "service_report_id")
                if current.status == "VOID":
                    raise _ToolError("terminal_record", f"Service report {target_business_id} is already VOID.", "service_report_id")
                if current.version != draft.base_version:
                    raise _ToolError("stale_draft", f"Draft {draft_id} is based on version {draft.base_version}; current is {current.version}.", "draft_id")
                version = current.version + 1
                supersedes = current.version
                wire_status = "VOID"
                local_visit_id = current.local_visit_id
                values = DraftPayload(
                    service_request_id=current.service_request_id,
                    service_request_version=current.service_request_version,
                    asset_id=current.asset_id,
                    technician_name=current.technician_name,
                    arrived_at=current.arrived_at,
                    completed_at=current.completed_at,
                    work_performed=current.work_performed,
                    labor_hours=current.labor_hours,
                    parts_amount=current.parts_amount,
                    currency=current.currency,
                    next_service_due=current.next_service_due,
                )

            _validate_report_values(
                candidate,
                values.service_request_id,
                values.service_request_version,
                values.asset_id,
                values.technician_name,
                values.arrived_at,
                values.completed_at,
                values.work_performed,
                values.labor_hours,
                values.parts_amount,
                values.currency,
                values.next_service_due,
                local_visit_id,
            )

            record = ServiceReport(
                service_report_id=target_business_id,
                version=version,
                supersedes_version=supersedes,
                service_request_id=values.service_request_id,
                service_request_version=values.service_request_version,
                asset_id=values.asset_id,
                technician_name=values.technician_name,
                arrived_at=values.arrived_at,
                completed_at=values.completed_at,
                work_performed=values.work_performed,
                labor_hours=values.labor_hours,
                parts_amount=values.parts_amount,
                currency=values.currency,
                status=wire_status,
                next_service_due=values.next_service_due,
                local_visit_id=local_visit_id,
            )
            record_key = _ver_key(target_business_id, version)
            if record_key in candidate.service_reports:
                raise _ToolError("version_conflict", f"Service report {target_business_id} version {version} already exists.", "version")
            candidate.service_reports[record_key] = record
            del candidate.drafts[key]
            result = _report_public(record)
            self._commit(candidate)
            return result
        except _ToolError as exc:
            return exc.to_dict()
        except ValidationError as exc:
            return _pydantic_error(exc)

    @tool
    def list_service_reports(
        self,
        service_report_id: Optional[str] = None,
        service_request_id: Optional[str] = None,
        version: Optional[int] = None,
    ) -> dict:
        """List stored service-report wire versions.

        Args:
            service_report_id: Report business ID to filter; omit for all reports.
            service_request_id: SR business ID to filter reports; omit for all service requests.
            version: Exact report version to filter; omit for all versions.

        Returns:
            An items array of full service-report wire records sorted by service_report_id and version, including VOID versions but not the local visit link.
        """
        try:
            if service_report_id is not None:
                _require_str(service_report_id, "service_report_id")
            if service_request_id is not None:
                _require_str(service_request_id, "service_request_id")
            if version is not None:
                _require_int(version, "version", positive=True)
            rows = list(self.config.service_reports.values())
            if service_report_id is not None:
                rows = [row for row in rows if row.service_report_id == service_report_id]
            if service_request_id is not None:
                rows = [row for row in rows if row.service_request_id == service_request_id]
            if version is not None:
                rows = [row for row in rows if row.version == version]
            rows.sort(key=lambda row: (row.service_report_id, row.version))
            return {"items": [_report_public(row) for row in rows]}
        except _ToolError as exc:
            return exc.to_dict()

    @tool
    def discard_draft(self, draft_id: str) -> dict:
        """Delete one unsent local draft without touching sent records.

        Args:
            draft_id: Local draft ID from a save tool or list_drafts.

        Returns:
            An object with draft_id and discarded true; a missing draft returns an error envelope without writing.
        """
        try:
            _require_nonempty_str(draft_id, "draft_id")
            candidate = self.config.model_copy(deep=True)
            key, draft = self._draft(candidate, draft_id)
            del candidate.drafts[key]
            result = {"draft_id": draft.draft_id, "discarded": True}
            self._commit(candidate)
            return result
        except _ToolError as exc:
            return exc.to_dict()

    @tool
    def list_drafts(
        self,
        draft_id: Optional[str] = None,
        draft_type: Optional[Literal["VENDOR_APPLICATION", "SHIPMENT_CONFIRMATION", "SERVICE_REPORT"]] = None,
    ) -> dict:
        """List unsent local drafts.

        Args:
            draft_id: Local draft ID to filter; omit for all drafts.
            draft_type: VENDOR_APPLICATION, SHIPMENT_CONFIRMATION, or SERVICE_REPORT.

        Returns:
            An items array of LocalDraft records sorted by draft_id, each with business_id, base_version, and a draft-type-specific payload.
        """
        try:
            if draft_id is not None:
                _require_str(draft_id, "draft_id")
            if draft_type is not None:
                _require_str(draft_type, "draft_type")
                if draft_type not in ("VENDOR_APPLICATION", "SHIPMENT_CONFIRMATION", "SERVICE_REPORT"):
                    raise _ToolError(
                        "invalid_draft_type",
                        "draft_type must be VENDOR_APPLICATION, SHIPMENT_CONFIRMATION, or SERVICE_REPORT.",
                        "draft_type",
                    )
            rows = list(self.config.drafts.values())
            if draft_id is not None:
                rows = [row for row in rows if row.draft_id == draft_id]
            if draft_type is not None:
                rows = [row for row in rows if row.draft_type == draft_type]
            rows.sort(key=lambda row: row.draft_id)
            return {"items": [_draft_public(row) for row in rows]}
        except _ToolError as exc:
            return exc.to_dict()


TOOL_CLASS = KeystoneMachineWorks
