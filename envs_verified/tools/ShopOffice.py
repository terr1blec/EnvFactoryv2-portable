"""ShopOffice — FoundryWorks operations-coordinator console for the Saucon Mill."""

import math
from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import Annotated, ClassVar, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, ValidationError, model_validator

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# errors
# ---------------------------------------------------------------------------
class Refusal(Exception):
    """A controlled business refusal; never a state change."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _error_response(exc: Refusal) -> dict:
    error = {"code": exc.code, "message": exc.message}
    if exc.field:
        error["field"] = exc.field
    return {"success": False, "error": error}


# ---------------------------------------------------------------------------
# calendar / instant helpers (America/New_York, no wall clock, no tz database)
# ---------------------------------------------------------------------------
def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    shift = (6 - first.weekday()) % 7
    return first + timedelta(days=shift + 7 * (n - 1))


def _eastern_offset_hours(moment_utc: datetime) -> int:
    start = datetime.combine(_nth_sunday(moment_utc.year, 3, 2), dtime(7, 0), tzinfo=timezone.utc)
    end = datetime.combine(_nth_sunday(moment_utc.year, 11, 1), dtime(6, 0), tzinfo=timezone.utc)
    return -4 if start <= moment_utc < end else -5


def _eastern_local(moment: datetime) -> datetime:
    utc = moment.astimezone(timezone.utc)
    return utc + timedelta(hours=_eastern_offset_hours(utc))


def _eastern_date(moment: datetime) -> date:
    return _eastern_local(moment).date()


def _parse_instant(value: str, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise Refusal("INVALID_TIMESTAMP", "%s must be a timezone-aware ISO 8601 instant" % field, field)
    raw = value.strip()
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        raise Refusal(
            "INVALID_TIMESTAMP",
            "%s must be a timezone-aware ISO 8601 instant such as 2026-04-13T13:00:00Z" % field,
            field,
        ) from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise Refusal(
            "INVALID_TIMESTAMP",
            "%s must carry a UTC offset; the instant is stored as received" % field,
            field,
        )
    return parsed.astimezone(timezone.utc)


def _parse_date(value: str, field: str) -> date:
    if not isinstance(value, str) or len(value) != 10 or value[4] != "-" or value[7] != "-":
        raise Refusal("INVALID_DATE", "%s must be a YYYY-MM-DD calendar date" % field, field)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise Refusal("INVALID_DATE", "%s must be a real YYYY-MM-DD calendar date" % field, field) from None


def _check_version_fields(version: int, supersedes: Optional[int]) -> None:
    if version == 1:
        if supersedes is not None:
            raise ValueError("supersedes_version must be null on version 1")
    elif supersedes != version - 1:
        raise ValueError("supersedes_version must equal version - 1, the immediately prior version")


class WireRecord(BaseModel):
    """Base class validating temporal text every time a record enters state."""

    instant_fields: ClassVar[Tuple[str, ...]] = ()
    date_fields: ClassVar[Tuple[str, ...]] = ()

    @model_validator(mode="after")
    def _check_temporal_text(self):
        for name in self.instant_fields:
            value = getattr(self, name)
            if value is not None:
                try:
                    _parse_instant(value, name)
                except Refusal as exc:
                    raise ValueError(exc.message) from None
        for name in self.date_fields:
            value = getattr(self, name)
            if value is not None:
                try:
                    _parse_date(value, name)
                except Refusal as exc:
                    raise ValueError(exc.message) from None
        return self


_UNITS = ("EA", "SHEET", "KIT", "LB")


# ---------------------------------------------------------------------------
# entities
# ---------------------------------------------------------------------------
class ReferenceRow(BaseModel):
    """Read-only shared reference row used for validation and discovery."""

    ref_type: Literal["SITE", "PROJECT", "RESOURCE", "VENDOR", "COST_CENTER", "EMPLOYEE"] = Field(
        description="SITE, PROJECT, RESOURCE, VENDOR, COST_CENTER or EMPLOYEE."
    )
    ref_id: str = Field(description="Exact shared identifier, e.g. SITE-SAU-01 or EMP-3312.")
    name: str = Field(description="Display name of the site, project, resource, vendor, cost center or employee.")
    project_cost_center: Optional[str] = Field(
        default=None, description="Owning cost center for PROJECT rows; null otherwise."
    )
    vendor_category: Optional[str] = Field(
        default=None, description="Fixed category for VENDOR rows, e.g. MACHINE_TOOL_SERVICE; null otherwise."
    )
    vendor_status: Optional[Literal["PENDING", "APPROVED", "OUT_OF_SCOPE"]] = Field(
        default=None, description="Vendor standing for VENDOR rows; null otherwise."
    )
    employee_title: Optional[str] = Field(default=None, description="Job title for EMPLOYEE rows; null otherwise.")
    resource_kind: Optional[Literal["BAY", "BOOTH", "LAB", "DOCK"]] = Field(
        default=None, description="Kind of shop resource for RESOURCE rows; null otherwise."
    )
    site_address: Optional[str] = Field(default=None, description="Postal address for SITE rows; null otherwise.")
    site_time_zone: Optional[str] = Field(
        default=None, description="IANA time zone for SITE rows, America/New_York; null otherwise."
    )


class PurchaseRequest(WireRecord):
    """ShopOffice purchase request version; an estimate and commercial ask, not a PO or receipt."""

    request_id: str = Field(description="Business identifier such as PR-2026-0117.")
    version: int = Field(ge=1, description="Positive version; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null only on version 1; otherwise the immediately prior version."
    )
    project_id: str = Field(description="Reference project, FWP-2026-03 or FWP-2026-04.")
    site_id: str = Field(description="Reference site, SITE-SAU-01.")
    requested_by: str = Field(description="Employee who asked for the goods; fixed to EMP-3312.")
    cost_center: str = Field(description="Reference cost center funding the request.")
    line_description: str = Field(description="Description of the requested goods.")
    quantity: float = Field(gt=0, allow_inf_nan=False, description="Positive decimal quantity.")
    unit: Literal["EA", "SHEET", "KIT", "LB"] = Field(description="Unit of measure.")
    estimated_amount: float = Field(ge=0, allow_inf_nan=False, description="Decimal USD estimate; not a price.")
    currency: Literal["USD"] = Field(default="USD", description="Currency, always USD.")
    required_by: str = Field(description="Required-by calendar date, YYYY-MM-DD in America/New_York.")
    status: Optional[Literal["SUBMITTED", "CORRECTED", "WITHDRAWN"]] = Field(
        default=None, description="Null while unsent; otherwise SUBMITTED, CORRECTED or WITHDRAWN."
    )
    submitted_at: Optional[str] = Field(default=None, description="Null while unsent; otherwise the export instant.")

    instant_fields: ClassVar[Tuple[str, ...]] = ("submitted_at",)
    date_fields: ClassVar[Tuple[str, ...]] = ("required_by",)

    @model_validator(mode="after")
    def _check_record_rules(self):
        _check_version_fields(self.version, self.supersedes_version)
        if (self.status is None) != (self.submitted_at is None):
            raise ValueError("submitted_at must be null exactly when status is null")
        return self


class ResourceReservation(BaseModel):
    """Local scheduling claim on one shared shop resource; never safety or purchasing authority."""

    reservation_id: str = Field(description="Local identifier such as RSV-2026-0001.")
    resource_id: str = Field(description="Reference resource, RES-BAY3, RES-PAINT1, RES-METROLOGY or RES-LOAD2.")
    project_id: str = Field(description="Reference project the work belongs to.")
    employee_id: str = Field(description="Reference employee using the resource.")
    window_start: str = Field(description="Timezone-aware start instant of the half-open window.")
    window_end: str = Field(description="Timezone-aware end instant; the interval is [window_start, window_end).")
    purpose: str = Field(description="Short reason for the reservation.")
    status: Literal["ACTIVE", "CANCELLED"] = Field(description="ACTIVE or CANCELLED.")

    instant_fields: ClassVar[Tuple[str, ...]] = ("window_start", "window_end")

    @model_validator(mode="after")
    def _check_window(self):
        if _parse_instant(self.window_end, "window_end") <= _parse_instant(self.window_start, "window_start"):
            raise ValueError("window_end must be later than window_start")
        return self


class AuthorizedVendorNotice(WireRecord):
    """Received VendorGate authorized-vendor notice; ShopOffice's only vendor-authorization evidence."""

    notice_id: str = Field(description="AVN business identifier such as AVN-2026-0018.")
    version: int = Field(ge=1, description="Positive version; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null only on version 1; otherwise the immediately prior version."
    )
    vendor_id: str = Field(description="Reference vendor identifier.")
    vendor_name: str = Field(description="Vendor name exactly as received.")
    category: str = Field(description="Approved vendor category such as MACHINE_TOOL_SERVICE.")
    site_id: str = Field(description="Authorized site identifier.")
    approval_id: str = Field(description="Vendor approval identifier cited by service requests.")
    approval_version: int = Field(ge=1, description="Exact vendor approval version cited by service requests.")
    effective_start: str = Field(description="Inclusive YYYY-MM-DD start date in America/New_York.")
    effective_end: str = Field(description="Inclusive YYYY-MM-DD end date in America/New_York.")
    status: Literal["AUTHORIZED", "WITHDRAWN"] = Field(description="AUTHORIZED or WITHDRAWN.")
    issued_at: str = Field(description="Timezone-aware instant the notice was issued.")

    instant_fields: ClassVar[Tuple[str, ...]] = ("issued_at",)
    date_fields: ClassVar[Tuple[str, ...]] = ("effective_start", "effective_end")

    @model_validator(mode="after")
    def _check_notice(self):
        _check_version_fields(self.version, self.supersedes_version)
        if _parse_date(self.effective_start, "effective_start") > _parse_date(self.effective_end, "effective_end"):
            raise ValueError("effective_start must not be later than effective_end")
        return self


class InboundDeliveryNotice(WireRecord):
    """Received PurchasingDesk notice of expected freight; not custody."""

    delivery_notice_id: str = Field(description="IDN business identifier such as IDN-2026-0451.")
    version: int = Field(ge=1, description="Positive version; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null only on version 1; otherwise the immediately prior version."
    )
    purchase_order_id: str = Field(description="Referenced purchase order identifier.")
    purchase_order_version: int = Field(ge=1, description="Referenced purchase order version.")
    shipment_id: str = Field(description="Referenced shipment identifier.")
    shipment_version: int = Field(ge=1, description="Referenced shipment version.")
    vendor_id: str = Field(description="Reference vendor identifier.")
    ship_to_site_id: str = Field(description="Reference ship-to site identifier, SITE-SAU-01.")
    expected_delivery: str = Field(description="Expected delivery date, YYYY-MM-DD in America/New_York.")
    package_count: int = Field(ge=1, description="Expected package count.")
    total_weight_lb: float = Field(ge=0, allow_inf_nan=False, description="Expected total weight in pounds.")
    status: Literal["IN_TRANSIT", "ARRIVED", "CANCELLED"] = Field(description="IN_TRANSIT, ARRIVED or CANCELLED.")
    issued_at: str = Field(description="Timezone-aware instant the notice was issued.")

    instant_fields: ClassVar[Tuple[str, ...]] = ("issued_at",)
    date_fields: ClassVar[Tuple[str, ...]] = ("expected_delivery",)

    @model_validator(mode="after")
    def _check_notice(self):
        _check_version_fields(self.version, self.supersedes_version)
        return self


class GoodsReceipt(WireRecord):
    """ShopOffice physical-custody record exported to PurchasingDesk."""

    receipt_id: str = Field(description="GRC business identifier such as GRC-2026-0219.")
    version: int = Field(ge=1, description="Positive version; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null only on version 1; otherwise the immediately prior version."
    )
    purchase_order_id: str = Field(description="Purchase order cited by the inbound notice.")
    purchase_order_version: int = Field(ge=1, description="Purchase order version cited by the inbound notice.")
    delivery_notice_id: str = Field(description="Cited inbound-delivery notice identifier.")
    delivery_notice_version: int = Field(ge=1, description="Exact cited inbound-delivery notice version.")
    vendor_id: str = Field(description="Vendor derived from the cited inbound-delivery notice.")
    project_id: str = Field(description="Reference project receiving the goods.")
    received_at: str = Field(description="Timezone-aware instant physical custody was taken.")
    received_quantity: float = Field(gt=0, allow_inf_nan=False, description="Positive decimal quantity observed.")
    unit: Literal["EA", "SHEET", "KIT", "LB"] = Field(description="Unit of measure.")
    condition: Literal["ACCEPTED", "DAMAGED", "SHORT", "OVER", "WRONG_ITEM", "OTHER"] = Field(
        description="Observed condition of the delivery."
    )
    discrepancy_note: Optional[str] = Field(
        default=None, description="Null when the delivery matches expectation; otherwise the stated discrepancy."
    )
    received_by: str = Field(description="Employee who took custody; fixed to EMP-3312.")
    status: Literal["RECEIVED", "DISCREPANCY", "VOID"] = Field(description="RECEIVED, DISCREPANCY or VOID.")

    instant_fields: ClassVar[Tuple[str, ...]] = ("received_at",)

    @model_validator(mode="after")
    def _check_receipt(self):
        _check_version_fields(self.version, self.supersedes_version)
        if self.status == "RECEIVED":
            if self.condition != "ACCEPTED" or self.discrepancy_note is not None:
                raise ValueError("RECEIVED requires condition ACCEPTED and a null discrepancy_note")
        elif self.status == "DISCREPANCY":
            if self.condition == "ACCEPTED":
                raise ValueError("DISCREPANCY requires a condition other than ACCEPTED")
            if not (self.discrepancy_note or "").strip():
                raise ValueError("DISCREPANCY requires a non-null discrepancy_note")
        return self


class ServiceRequest(WireRecord):
    """ShopOffice outbound service request to an approved outside vendor."""

    service_request_id: str = Field(description="SR business identifier such as SR-2026-0084.")
    version: int = Field(ge=1, description="Positive version; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null only on version 1; otherwise the immediately prior version."
    )
    project_id: str = Field(description="Reference project the work belongs to.")
    site_id: str = Field(description="Reference site, SITE-SAU-01.")
    asset_id: str = Field(description="Shop asset string such as PRESS-BRAKE-03; local, not a reference row.")
    vendor_id: str = Field(description="Reference vendor identifier.")
    approval_id: str = Field(description="Vendor approval identifier cited from a received authorized-vendor notice.")
    approval_version: int = Field(ge=1, description="Exact vendor approval version cited from that notice.")
    problem_description: str = Field(description="Description of the service problem.")
    requested_start: str = Field(description="Timezone-aware requested start instant.")
    requested_end: str = Field(description="Timezone-aware requested end instant; must be later than start.")
    priority: Literal["LOW", "NORMAL", "HIGH"] = Field(description="LOW, NORMAL or HIGH.")
    status: Optional[Literal["SUBMITTED", "CORRECTED", "CANCELLED"]] = Field(
        default=None, description="Null while unsent; otherwise SUBMITTED, CORRECTED or CANCELLED."
    )
    submitted_at: Optional[str] = Field(default=None, description="Null while unsent; otherwise the export instant.")

    instant_fields: ClassVar[Tuple[str, ...]] = ("requested_start", "requested_end", "submitted_at")

    @model_validator(mode="after")
    def _check_request(self):
        _check_version_fields(self.version, self.supersedes_version)
        if (self.status is None) != (self.submitted_at is None):
            raise ValueError("submitted_at must be null exactly when status is null")
        if _parse_instant(self.requested_end, "requested_end") <= _parse_instant(self.requested_start, "requested_start"):
            raise ValueError("requested_end must be later than requested_start")
        return self


class ServiceReport(WireRecord):
    """Received KeystoneMachineWorks service report; work evidence, not a receipt or payment."""

    service_report_id: str = Field(description="SRP business identifier such as SRP-2026-0084.")
    version: int = Field(ge=1, description="Positive version; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null only on version 1; otherwise the immediately prior version."
    )
    service_request_id: str = Field(description="Cited service request identifier known to ShopOffice.")
    service_request_version: int = Field(ge=1, description="Cited service request version known to ShopOffice.")
    asset_id: str = Field(description="Must equal the cited service request version's asset_id.")
    technician_name: str = Field(description="Vendor technician name.")
    arrived_at: str = Field(description="Timezone-aware technician arrival instant.")
    completed_at: str = Field(description="Timezone-aware work completion instant.")
    work_performed: str = Field(description="Description of work performed.")
    labor_hours: float = Field(ge=0, allow_inf_nan=False, description="Decimal labor hours.")
    parts_amount: float = Field(ge=0, allow_inf_nan=False, description="Decimal USD parts amount.")
    currency: Literal["USD"] = Field(default="USD", description="Currency, always USD.")
    status: Literal["COMPLETE", "CORRECTED", "VOID"] = Field(description="COMPLETE, CORRECTED or VOID.")
    next_service_due: str = Field(description="Next-service date, YYYY-MM-DD in America/New_York.")

    instant_fields: ClassVar[Tuple[str, ...]] = ("arrived_at", "completed_at")
    date_fields: ClassVar[Tuple[str, ...]] = ("next_service_due",)

    @model_validator(mode="after")
    def _check_report(self):
        _check_version_fields(self.version, self.supersedes_version)
        arrived = _parse_instant(self.arrived_at, "arrived_at")
        completed = _parse_instant(self.completed_at, "completed_at")
        if arrived > completed:
            raise ValueError("arrived_at must not be later than completed_at")
        if _parse_date(self.next_service_due, "next_service_due") < _eastern_date(completed):
            raise ValueError("next_service_due must not be earlier than the completion date in America/New_York")
        return self


class SafetyExceptionRequest(WireRecord):
    """ShopOffice outbound after-hours/resource exception request to SafetyDesk."""

    exception_request_id: str = Field(description="EXC business identifier such as EXC-2026-0031.")
    version: int = Field(ge=1, description="Positive version; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null only on version 1; otherwise the immediately prior version."
    )
    project_id: str = Field(description="Reference project the work belongs to.")
    site_id: str = Field(description="Reference site, SITE-SAU-01.")
    resource_id: str = Field(description="Reference resource such as RES-BAY3.")
    employee_id: str = Field(description="Reference employee whose use is requested.")
    supervisor_id: str = Field(description="Reference shop supervisor.")
    exception_type: str = Field(description="Exception code such as AFTER_HOURS_OPERATION.")
    requested_start: str = Field(description="Timezone-aware requested start instant.")
    requested_end: str = Field(description="Timezone-aware requested end instant; must be later than start.")
    justification: str = Field(description="Business reason for the exception.")
    training_record_id: str = Field(description="Training record cited by the requester; SafetyDesk checks it.")
    status: Optional[Literal["SUBMITTED", "CORRECTED", "WITHDRAWN"]] = Field(
        default=None, description="Null while unsent; otherwise SUBMITTED, CORRECTED or WITHDRAWN."
    )
    submitted_at: Optional[str] = Field(default=None, description="Null while unsent; otherwise the export instant.")

    instant_fields: ClassVar[Tuple[str, ...]] = ("requested_start", "requested_end", "submitted_at")

    @model_validator(mode="after")
    def _check_request(self):
        _check_version_fields(self.version, self.supersedes_version)
        if (self.status is None) != (self.submitted_at is None):
            raise ValueError("submitted_at must be null exactly when status is null")
        if _parse_instant(self.requested_end, "requested_end") <= _parse_instant(self.requested_start, "requested_start"):
            raise ValueError("requested_end must be later than requested_start")
        return self


class SafetyExceptionDecision(WireRecord):
    """Received SafetyDesk exception decision; its own window and conditions govern."""

    exception_decision_id: str = Field(description="EXD business identifier such as EXD-2026-0031.")
    version: int = Field(ge=1, description="Positive version; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null only on version 1; otherwise the immediately prior version."
    )
    exception_request_id: str = Field(description="Cited exception request identifier.")
    exception_request_version: int = Field(ge=1, description="Cited exception request version.")
    resource_id: str = Field(description="Resource named by the decision; matches the cited request.")
    employee_id: str = Field(description="Employee named by the decision; matches the cited request.")
    training_record_id: str = Field(description="Training record cited by the decision; not validated here.")
    window_start: str = Field(description="Timezone-aware start of the decision's authoritative window.")
    window_end: str = Field(description="Timezone-aware end; the decision expires at this instant.")
    conditions: Optional[str] = Field(default=None, description="Null when no condition; otherwise the conditions.")
    decided_at: str = Field(description="Timezone-aware instant the decision was made.")
    status: Literal["APPROVED", "DENIED", "EXPIRED", "WITHDRAWN"] = Field(
        description="APPROVED, DENIED, EXPIRED or WITHDRAWN."
    )

    instant_fields: ClassVar[Tuple[str, ...]] = ("window_start", "window_end", "decided_at")

    @model_validator(mode="after")
    def _check_decision(self):
        _check_version_fields(self.version, self.supersedes_version)
        if _parse_instant(self.window_end, "window_end") <= _parse_instant(self.window_start, "window_start"):
            raise ValueError("window_end must be later than window_start")
        return self


# ---------------------------------------------------------------------------
# opening fixtures
# ---------------------------------------------------------------------------
def _default_reference_rows() -> Dict[str, ReferenceRow]:
    rows = [
        ReferenceRow(
            ref_type="SITE",
            ref_id="SITE-SAU-01",
            name="Saucon Mill",
            site_address="1401 Saucon Works Road, Bethlehem, Northampton County, Pennsylvania, United States",
            site_time_zone="America/New_York",
        ),
        ReferenceRow(
            ref_type="PROJECT",
            ref_id="FWP-2026-03",
            name="Cell 3 press-brake upgrade",
            project_cost_center="CC-SHOP-03",
        ),
        ReferenceRow(
            ref_type="PROJECT",
            ref_id="FWP-2026-04",
            name="Paint booth filtration retrofit",
            project_cost_center="CC-FAC-01",
        ),
        ReferenceRow(ref_type="RESOURCE", ref_id="RES-BAY3", name="Press-brake bay 3", resource_kind="BAY"),
        ReferenceRow(ref_type="RESOURCE", ref_id="RES-PAINT1", name="Paint booth 1", resource_kind="BOOTH"),
        ReferenceRow(ref_type="RESOURCE", ref_id="RES-METROLOGY", name="Metrology lab", resource_kind="LAB"),
        ReferenceRow(ref_type="RESOURCE", ref_id="RES-LOAD2", name="Receiving dock 2", resource_kind="DOCK"),
        ReferenceRow(
            ref_type="VENDOR",
            ref_id="VND-KEY-014",
            name="Keystone Machine Works LLC",
            vendor_category="MACHINE_TOOL_SERVICE",
            vendor_status="PENDING",
        ),
        ReferenceRow(
            ref_type="VENDOR",
            ref_id="VND-SAU-002",
            name="Saucon Abrasives",
            vendor_category="ABRASIVES",
            vendor_status="APPROVED",
        ),
        ReferenceRow(ref_type="COST_CENTER", ref_id="CC-SHOP-03", name="Shop capital"),
        ReferenceRow(ref_type="COST_CENTER", ref_id="CC-FAC-01", name="Facilities"),
        ReferenceRow(ref_type="EMPLOYEE", ref_id="EMP-3312", name="Jordan Reyes", employee_title="operations coordinator"),
        ReferenceRow(ref_type="EMPLOYEE", ref_id="EMP-2201", name="Priya Shah", employee_title="shop supervisor"),
        ReferenceRow(ref_type="EMPLOYEE", ref_id="EMP-4107", name="Malik Chen", employee_title="purchasing manager"),
        ReferenceRow(ref_type="EMPLOYEE", ref_id="EMP-5120", name="Dana Whitfield", employee_title="vendor compliance"),
        ReferenceRow(ref_type="EMPLOYEE", ref_id="EMP-6034", name="Rosa Jimenez", employee_title="EHS manager"),
    ]
    return {row.ref_id: row for row in rows}


def _default_purchase_requests() -> Dict[str, List[PurchaseRequest]]:
    return {
        "PR-2026-0117": [
            PurchaseRequest(
                request_id="PR-2026-0117",
                version=1,
                supersedes_version=None,
                project_id="FWP-2026-03",
                site_id="SITE-SAU-01",
                requested_by="EMP-3312",
                cost_center="CC-SHOP-03",
                line_description="LOTO isolation hasps and guarded tooling risers for Press Brake 3",
                quantity=6,
                unit="EA",
                estimated_amount=3450.0,
                currency="USD",
                required_by="2026-05-08",
                status=None,
                submitted_at=None,
            )
        ]
    }


def _default_exception_requests() -> Dict[str, List[SafetyExceptionRequest]]:
    return {
        "EXC-2026-0031": [
            SafetyExceptionRequest(
                exception_request_id="EXC-2026-0031",
                version=1,
                supersedes_version=None,
                project_id="FWP-2026-03",
                site_id="SITE-SAU-01",
                resource_id="RES-BAY3",
                employee_id="EMP-3312",
                supervisor_id="EMP-2201",
                exception_type="AFTER_HOURS_OPERATION",
                requested_start="2026-04-22T01:00:00Z",
                requested_end="2026-04-22T05:00:00Z",
                justification="Complete guarded enclosure fit-up before Friday customer run",
                training_record_id="TRN-2026-0091",
                status=None,
                submitted_at=None,
            )
        ]
    }


# ---------------------------------------------------------------------------
# state
# ---------------------------------------------------------------------------
class ShopOfficeState(BaseModel):
    """Complete ShopOffice state for site SITE-SAU-01."""

    current_time: str = Field(
        default="2026-04-13T13:00:00+00:00",
        description="The console's current instant, ISO 8601 with offset; the runtime owns it.",
    )
    reference_rows: Dict[str, ReferenceRow] = Field(
        default_factory=_default_reference_rows, description="Read-only shared reference rows keyed by ref_id."
    )
    purchase_requests: Dict[str, List[PurchaseRequest]] = Field(
        default_factory=_default_purchase_requests, description="Purchase request versions keyed by request_id."
    )
    service_requests: Dict[str, List[ServiceRequest]] = Field(
        default_factory=dict, description="Service request versions keyed by service_request_id."
    )
    exception_requests: Dict[str, List[SafetyExceptionRequest]] = Field(
        default_factory=_default_exception_requests,
        description="Safety exception request versions keyed by exception_request_id.",
    )
    authorized_vendor_notices: Dict[str, List[AuthorizedVendorNotice]] = Field(
        default_factory=dict, description="Received AVN versions keyed by notice_id."
    )
    inbound_deliveries: Dict[str, List[InboundDeliveryNotice]] = Field(
        default_factory=dict, description="Received IDN versions keyed by delivery_notice_id."
    )
    goods_receipts: Dict[str, List[GoodsReceipt]] = Field(
        default_factory=dict, description="Goods receipt versions keyed by receipt_id."
    )
    service_reports: Dict[str, List[ServiceReport]] = Field(
        default_factory=dict, description="Received service report versions keyed by service_report_id."
    )
    exception_decisions: Dict[str, List[SafetyExceptionDecision]] = Field(
        default_factory=dict, description="Received exception decision versions keyed by exception_decision_id."
    )
    reservations: Dict[str, ResourceReservation] = Field(
        default_factory=dict, description="Local resource reservations keyed by reservation_id."
    )
    next_purchase_request_seq: int = Field(default=117, ge=0, description="Last issued purchase request number.")
    next_service_request_seq: int = Field(default=0, ge=0, description="Last issued service request number.")
    next_exception_request_seq: int = Field(default=31, ge=0, description="Last issued exception request number.")
    next_goods_receipt_seq: int = Field(default=0, ge=0, description="Last issued goods receipt number.")
    next_reservation_seq: int = Field(default=0, ge=0, description="Last issued reservation number.")


DATABASE_SCHEMA = [
    ReferenceRow,
    PurchaseRequest,
    ResourceReservation,
    AuthorizedVendorNotice,
    InboundDeliveryNotice,
    GoodsReceipt,
    ServiceRequest,
    ServiceReport,
    SafetyExceptionRequest,
    SafetyExceptionDecision,
    ShopOfficeState,
]


# ---------------------------------------------------------------------------
# authoring policy
# ---------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": [
        "/reference_rows",
        "/purchase_requests",
        "/service_requests",
        "/exception_requests",
        "/authorized_vendor_notices",
        "/inbound_deliveries",
        "/goods_receipts",
        "/service_reports",
        "/exception_decisions",
        "/reservations",
        "/next_purchase_request_seq",
        "/next_service_request_seq",
        "/next_exception_request_seq",
        "/next_goods_receipt_seq",
        "/next_reservation_seq",
    ],
    "advance": [
        "/authorized_vendor_notices",
        "/inbound_deliveries",
        "/service_reports",
        "/exception_decisions",
    ],
    "protected": [
        "/current_time",
        "/reference_rows/*/ref_id",
        "/reference_rows/*/ref_type",
        "/purchase_requests/*/*/request_id",
        "/purchase_requests/*/*/version",
        "/purchase_requests/*/*/requested_by",
        "/service_requests/*/*/service_request_id",
        "/service_requests/*/*/version",
        "/exception_requests/*/*/exception_request_id",
        "/exception_requests/*/*/version",
        "/goods_receipts/*/*/receipt_id",
        "/goods_receipts/*/*/version",
        "/goods_receipts/*/*/received_by",
        "/authorized_vendor_notices/*/*/notice_id",
        "/authorized_vendor_notices/*/*/version",
        "/inbound_deliveries/*/*/delivery_notice_id",
        "/inbound_deliveries/*/*/version",
        "/service_reports/*/*/service_report_id",
        "/service_reports/*/*/version",
        "/exception_decisions/*/*/exception_decision_id",
        "/exception_decisions/*/*/version",
        "/reservations/*/reservation_id",
    ],
    "collections": {
        "/reference_rows": {"key": "ref_id"},
        "/reservations": {"key": "reservation_id", "counter": "/next_reservation_seq"},
    },
}

_DRAFT_COLLECTIONS = {
    "purchase_requests": "request_id",
    "service_requests": "service_request_id",
    "exception_requests": "exception_request_id",
}
_WIRE_COLLECTIONS = {
    "goods_receipts": "receipt_id",
    "authorized_vendor_notices": "notice_id",
    "inbound_deliveries": "delivery_notice_id",
    "service_reports": "service_report_id",
    "exception_decisions": "exception_decision_id",
}


def _as_rows(payload) -> List[dict]:
    if isinstance(payload, list):
        return [row for row in payload if isinstance(row, dict)]
    if isinstance(payload, dict):
        return [payload]
    return []


def _ref_row(refs: dict, ref_id, kind: str):
    row = refs.get(ref_id) if isinstance(refs, dict) else None
    if not isinstance(row, dict) or row.get("ref_type") != kind:
        raise ValueError(
            "%r is not a shared %s reference row; ShopOffice validates ids against the shared reference rows only"
            % (ref_id, kind)
        )
    return row


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain checks for host-authored Seed/Advance edits; never mutates its inputs."""
    if mode not in ("seed", "advance"):
        raise ValueError("authoring mode must be 'seed' or 'advance', got %r" % (mode,))
    before = before if isinstance(before, dict) else {}
    after = after if isinstance(after, dict) else {}

    before_refs = before.get("reference_rows") or {}
    after_refs = after.get("reference_rows") or {}
    if before_refs != after_refs:
        for ref_id in sorted(set(before_refs) | set(after_refs)):
            if before_refs.get(ref_id) != after_refs.get(ref_id):
                raise ValueError(
                    "reference_rows[%s] changed; shared reference rows are immutable and keep ref_id, ref_type and name"
                    % ref_id
                )

    for collection, id_field in dict(_DRAFT_COLLECTIONS, **_WIRE_COLLECTIONS).items():
        for key in sorted(after.get(collection) or {}):
            for row in _as_rows((after.get(collection) or {})[key]):
                if row.get(id_field) != key:
                    raise ValueError(
                        "%s[%s] stores %s=%r; every stored version must carry the collection key %r"
                        % (collection, key, id_field, row.get(id_field), key)
                    )
    for key in sorted(after.get("reservations") or {}):
        row = (after.get("reservations") or {})[key]
        if isinstance(row, dict) and row.get("reservation_id") != key:
            raise ValueError(
                "reservations[%s] stores reservation_id=%r; every reservation must carry the collection key %r"
                % (key, row.get("reservation_id"), key)
            )

    for collection in _WIRE_COLLECTIONS:
        for key in sorted(before.get(collection) or {}):
            stored = {row.get("version"): row for row in _as_rows((after.get(collection) or {}).get(key))}
            for row in _as_rows((before.get(collection) or {})[key]):
                version = row.get("version")
                if stored.get(version) != row:
                    raise ValueError(
                        "received %s %s version %s is committed history and cannot be changed or removed; "
                        "send a higher version instead" % (collection, key, version)
                    )
    for collection in _DRAFT_COLLECTIONS:
        for key in sorted(before.get(collection) or {}):
            stored = {row.get("version"): row for row in _as_rows((after.get(collection) or {}).get(key))}
            for row in _as_rows((before.get(collection) or {})[key]):
                if row.get("status") is None:
                    continue
                version = row.get("version")
                if stored.get(version) != row:
                    raise ValueError(
                        "sent %s %s version %s (status %s) is committed history and cannot be changed or removed"
                        % (collection, key, version, row.get("status"))
                    )

    for key in sorted(after.get("purchase_requests") or {}):
        for row in _as_rows((after.get("purchase_requests") or {})[key]):
            project = _ref_row(after_refs, row.get("project_id"), "PROJECT")
            _ref_row(after_refs, row.get("site_id"), "SITE")
            if project.get("project_cost_center") != row.get("cost_center"):
                raise ValueError(
                    "purchase_requests[%s] version %s uses cost_center=%r but project %s is funded by %r"
                    % (key, row.get("version"), row.get("cost_center"), row.get("project_id"),
                       project.get("project_cost_center"))
                )
    for key in sorted(after.get("service_requests") or {}):
        for row in _as_rows((after.get("service_requests") or {})[key]):
            _ref_row(after_refs, row.get("project_id"), "PROJECT")
            _ref_row(after_refs, row.get("site_id"), "SITE")
            _ref_row(after_refs, row.get("vendor_id"), "VENDOR")
    for key in sorted(after.get("exception_requests") or {}):
        for row in _as_rows((after.get("exception_requests") or {})[key]):
            _ref_row(after_refs, row.get("project_id"), "PROJECT")
            _ref_row(after_refs, row.get("site_id"), "SITE")
            _ref_row(after_refs, row.get("resource_id"), "RESOURCE")
            _ref_row(after_refs, row.get("employee_id"), "EMPLOYEE")
            _ref_row(after_refs, row.get("supervisor_id"), "EMPLOYEE")
    for key in sorted(after.get("authorized_vendor_notices") or {}):
        for row in _as_rows((after.get("authorized_vendor_notices") or {})[key]):
            vendor = _ref_row(after_refs, row.get("vendor_id"), "VENDOR")
            _ref_row(after_refs, row.get("site_id"), "SITE")
            if vendor.get("vendor_category") != row.get("category"):
                raise ValueError(
                    "authorized_vendor_notices[%s] version %s category=%r does not match vendor %s category %r"
                    % (key, row.get("version"), row.get("category"), row.get("vendor_id"),
                       vendor.get("vendor_category"))
                )
    for key in sorted(after.get("inbound_deliveries") or {}):
        for row in _as_rows((after.get("inbound_deliveries") or {})[key]):
            _ref_row(after_refs, row.get("vendor_id"), "VENDOR")
            _ref_row(after_refs, row.get("ship_to_site_id"), "SITE")
    notices = after.get("inbound_deliveries") or {}
    for key in sorted(after.get("goods_receipts") or {}):
        for row in _as_rows((after.get("goods_receipts") or {})[key]):
            cited = [item for item in _as_rows(notices.get(row.get("delivery_notice_id")))
                     if item.get("version") == row.get("delivery_notice_version")]
            if not cited:
                raise ValueError(
                    "goods_receipts[%s] version %s cites delivery notice %s version %s that is not stored; "
                    "import the inbound-delivery notice first"
                    % (key, row.get("version"), row.get("delivery_notice_id"), row.get("delivery_notice_version"))
                )
            if cited[0].get("vendor_id") != row.get("vendor_id"):
                raise ValueError(
                    "goods_receipts[%s] version %s vendor_id=%r must equal the cited notice vendor %r"
                    % (key, row.get("version"), row.get("vendor_id"), cited[0].get("vendor_id"))
                )
            _ref_row(after_refs, row.get("project_id"), "PROJECT")
            if row.get("status") == "DISCREPANCY" and not (row.get("discrepancy_note") or "").strip():
                raise ValueError(
                    "goods_receipts[%s] version %s is DISCREPANCY and requires a non-null discrepancy_note"
                    % (key, row.get("version"))
                )
    for key in sorted(after.get("service_reports") or {}):
        for row in _as_rows((after.get("service_reports") or {})[key]):
            cited = [item for item in _as_rows((after.get("service_requests") or {}).get(row.get("service_request_id")))
                     if item.get("version") == row.get("service_request_version")]
            if not cited:
                raise ValueError(
                    "service_reports[%s] version %s cites service request %s version %s that is not stored"
                    % (key, row.get("version"), row.get("service_request_id"), row.get("service_request_version"))
                )
            if cited[0].get("asset_id") != row.get("asset_id"):
                raise ValueError(
                    "service_reports[%s] version %s asset_id=%r must equal cited request asset_id %r"
                    % (key, row.get("version"), row.get("asset_id"), cited[0].get("asset_id"))
                )
    for key in sorted(after.get("exception_decisions") or {}):
        for row in _as_rows((after.get("exception_decisions") or {})[key]):
            cited = [item for item in _as_rows((after.get("exception_requests") or {}).get(row.get("exception_request_id")))
                     if item.get("version") == row.get("exception_request_version")]
            if not cited:
                raise ValueError(
                    "exception_decisions[%s] version %s cites exception request %s version %s that is not stored"
                    % (key, row.get("version"), row.get("exception_request_id"), row.get("exception_request_version"))
                )
            for field in ("resource_id", "employee_id"):
                if cited[0].get(field) != row.get(field):
                    raise ValueError(
                        "exception_decisions[%s] version %s %s=%r must equal cited request %s %r"
                        % (key, row.get("version"), field, row.get(field), field, cited[0].get(field))
                    )

    active: Dict[str, List[Tuple[datetime, datetime, str]]] = {}
    for key in sorted(after.get("reservations") or {}):
        row = (after.get("reservations") or {})[key]
        if not isinstance(row, dict):
            continue
        _ref_row(after_refs, row.get("resource_id"), "RESOURCE")
        _ref_row(after_refs, row.get("project_id"), "PROJECT")
        _ref_row(after_refs, row.get("employee_id"), "EMPLOYEE")
        if row.get("status") != "ACTIVE":
            continue
        try:
            start = _parse_instant(row.get("window_start"), "window_start")
            end = _parse_instant(row.get("window_end"), "window_end")
        except Refusal as exc:
            raise ValueError("%s: %s" % (key, exc.message)) from None
        for other_start, other_end, other_id in active.get(row.get("resource_id"), []):
            if start < other_end and end > other_start:
                raise ValueError(
                    "reservations[%s] %s..%s overlaps active reservation %s of resource %s; only one ACTIVE "
                    "reservation per resource window is allowed"
                    % (key, row.get("window_start"), row.get("window_end"), other_id, row.get("resource_id"))
                )
        active.setdefault(row.get("resource_id"), []).append((start, end, key))


# ---------------------------------------------------------------------------
# argument helpers
# ---------------------------------------------------------------------------
def _req_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise Refusal("INVALID_ARGUMENT", "%s must be a string" % field, field)
    if not value.strip():
        raise Refusal("INVALID_ARGUMENT", "%s must not be empty" % field, field)
    return value


def _req_number(value, field: str, minimum=None, exclusive_min=None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Refusal("INVALID_ARGUMENT", "%s must be a decimal JSON number" % field, field)
    number = float(value)
    if not math.isfinite(number):
        raise Refusal("INVALID_ARGUMENT", "%s must be a finite number" % field, field)
    if minimum is not None and number < minimum:
        raise Refusal("INVALID_ARGUMENT", "%s must be at least %s" % (field, minimum), field)
    if exclusive_min is not None and number <= exclusive_min:
        raise Refusal("INVALID_ARGUMENT", "%s must be greater than %s" % (field, exclusive_min), field)
    return number


def _req_int(value, field: str, minimum=None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise Refusal("INVALID_ARGUMENT", "%s must be an integer" % field, field)
    if minimum is not None and value < minimum:
        raise Refusal("INVALID_ARGUMENT", "%s must be at least %s" % (field, minimum), field)
    return value


def _req_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise Refusal("INVALID_ARGUMENT", "%s must be a boolean" % field, field)
    return value


def _req_instant(value, field: str) -> datetime:
    return _parse_instant(value, field)


def _req_date(value, field: str) -> date:
    return _parse_date(value, field)


def _build(model_cls, payload: dict, label: str):
    try:
        return model_cls(**payload)
    except ValidationError as exc:
        details = exc.errors()
        if details:
            loc = ".".join(str(part) for part in details[0].get("loc", ())) or label
            raise Refusal(
                "INVALID_VALUE", "%s is invalid at %s: %s" % (label, loc, details[0].get("msg", "invalid value"))
            ) from None
        raise Refusal("INVALID_VALUE", "%s is invalid" % label) from None


_RECORD_TYPES = (
    "PURCHASE_REQUEST",
    "SERVICE_REQUEST",
    "EXCEPTION_REQUEST",
    "AUTHORIZED_VENDOR_NOTICE",
    "INBOUND_DELIVERY",
    "GOODS_RECEIPT",
    "SERVICE_REPORT",
    "EXCEPTION_DECISION",
    "RESERVATION",
    "REFERENCE_ROW",
)
_COLLECTION_ATTR = {
    "PURCHASE_REQUEST": "purchase_requests",
    "SERVICE_REQUEST": "service_requests",
    "EXCEPTION_REQUEST": "exception_requests",
    "AUTHORIZED_VENDOR_NOTICE": "authorized_vendor_notices",
    "INBOUND_DELIVERY": "inbound_deliveries",
    "GOODS_RECEIPT": "goods_receipts",
    "SERVICE_REPORT": "service_reports",
    "EXCEPTION_DECISION": "exception_decisions",
}
_VERSIONED_TYPES = tuple(_COLLECTION_ATTR)
_TERMINAL_STATUS = {
    "purchase_requests": ("WITHDRAWN",),
    "service_requests": ("CANCELLED",),
    "exception_requests": ("WITHDRAWN",),
}
_SUBJECT_KEYS = {
    "purchase_requests": ("site_id",),
    "service_requests": ("vendor_id", "site_id", "asset_id"),
    "exception_requests": ("employee_id", "resource_id"),
}


# ---------------------------------------------------------------------------
# tools
# ---------------------------------------------------------------------------
class ShopOffice:
    """FoundryWorks operations-coordinator console for the Saucon Mill."""

    def __init__(self, config: dict) -> None:
        self.config = ShopOfficeState(**config)

    # -- helpers ----------------------------------------------------------
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _today(self) -> date:
        return _eastern_date(self._now())

    def _ref(self, kind: str, ref_id) -> ReferenceRow:
        row = self.config.reference_rows.get(ref_id) if isinstance(ref_id, str) else None
        if row is None or row.ref_type != kind:
            raise Refusal(
                "UNKNOWN_REFERENCE",
                "%r is not a shared %s reference row; read record_type=REFERENCE_ROW for the identifiers "
                "ShopOffice validates against" % (ref_id, kind),
                "ref_id",
            )
        return row

    def _versions(self, collection: dict, key: str) -> List:
        return sorted(collection.get(key, []), key=lambda row: row.version)

    def _current(self, collection: dict, key: str):
        rows = collection.get(key)
        return max(rows, key=lambda row: row.version) if rows else None

    def _alloc_id(self, prefix: str, existing, seq_field: str) -> str:
        year = self._today().year
        highest = 0
        for key in existing:
            tail = key.rsplit("-", 1)[-1]
            if tail.isdigit():
                highest = max(highest, int(tail))
        number = max(getattr(self.config, seq_field), highest) + 1
        while True:
            candidate = "%s-%d-%04d" % (prefix, year, number)
            if candidate not in existing:
                break
            number += 1
        setattr(self.config, seq_field, number)
        return candidate

    def _draft_slot(
        self, name: str, collection: dict, key: str, new_values: dict
    ) -> Tuple[Optional[BaseModel], int, Optional[int]]:
        versions = self._versions(collection, key)
        sent = [row for row in versions if row.status is not None]
        if sent:
            base = sent[-1]
            for field in _SUBJECT_KEYS[name]:
                if getattr(base, field) != new_values[field]:
                    raise Refusal(
                        "SUBJECT_KEY_REQUIRES_NEW_ID",
                        "%s version %s was already sent with %s=%r; changing it requires a new business identifier "
                        "plus a terminal withdrawal or cancellation of this one"
                        % (key, base.version, field, getattr(base, field)),
                        field,
                    )
        current = versions[-1]
        if current.status is None:
            return current, current.version, current.supersedes_version
        if current.status in _TERMINAL_STATUS[name]:
            raise Refusal(
                "TERMINAL_STATE",
                "%s version %s is %s, a terminal state; create a new business identifier instead of another draft"
                % (key, current.version, current.status),
            )
        return None, current.version + 1, current.version

    def _store_new_version(self, collection: dict, key: str, record, target) -> None:
        rows = collection.setdefault(key, [])
        if target is None:
            rows.append(record)
        else:
            for index, row in enumerate(rows):
                if row.version == record.version:
                    rows[index] = record
                    break
        rows.sort(key=lambda row: row.version)

    def _guard_duplicate(self, collection: dict, key: str, version: int, label: str) -> None:
        for row in collection.get(key, []):
            if row.version == version:
                raise Refusal(
                    "DUPLICATE_IMPORT",
                    "%s %s version %s was already imported; a producer correction must use a higher version"
                    % (label, key, version),
                )

    def _store_wire(self, collection: dict, key: str, record) -> None:
        rows = collection.setdefault(key, [])
        rows.append(record)
        rows.sort(key=lambda row: row.version)

    def _decision_usable(self, decision: SafetyExceptionDecision) -> bool:
        current = self._current(self.config.exception_decisions, decision.exception_decision_id)
        if current is None or current.version != decision.version or decision.status != "APPROVED":
            return False
        now = self._now()
        return _parse_instant(decision.window_start, "window_start") <= now < _parse_instant(
            decision.window_end, "window_end"
        )

    # -- reads ------------------------------------------------------------
    @tool
    def list_records(
        self,
        record_type: Literal[
            "PURCHASE_REQUEST",
            "SERVICE_REQUEST",
            "EXCEPTION_REQUEST",
            "AUTHORIZED_VENDOR_NOTICE",
            "INBOUND_DELIVERY",
            "GOODS_RECEIPT",
            "SERVICE_REPORT",
            "EXCEPTION_DECISION",
            "RESERVATION",
            "REFERENCE_ROW",
        ],
        record_id: Optional[str] = None,
        version: Optional[int] = None,
        include_history: bool = False,
    ) -> dict:
        """Read ShopOffice reference rows, drafts, reservations and every stored wire version.

        Args:
            record_type: PURCHASE_REQUEST, SERVICE_REQUEST, EXCEPTION_REQUEST, AUTHORIZED_VENDOR_NOTICE,
                INBOUND_DELIVERY, GOODS_RECEIPT, SERVICE_REPORT, EXCEPTION_DECISION, RESERVATION or
                REFERENCE_ROW.
            record_id: Exact business identifier such as PR-2026-0117, AVN-2026-0018 or RSV-2026-0001;
                for REFERENCE_ROW pass the shared ref_id such as RES-BAY3. Omit to list every identifier.
            version: Exact positive version to read; requires record_id and is refused for RESERVATION and
                REFERENCE_ROW, which carry no versions.
            include_history: When true return every stored version instead of only the highest (current)
                version per business identifier; defaults to false.

        Returns:
            A dict with record_type, count and records holding the retained fields; EXCEPTION_DECISION records
            add computed usable_now, true only for a current APPROVED decision whose window contains current_time.
        """
        try:
            if not isinstance(record_type, str) or record_type not in _RECORD_TYPES:
                raise Refusal(
                    "UNKNOWN_RECORD_TYPE",
                    "record_type must be one of %s" % ", ".join(_RECORD_TYPES),
                    "record_type",
                )
            key = None if record_id is None else _req_str(record_id, "record_id")
            ver = None
            if version is not None:
                ver = _req_int(version, "version", minimum=1)
                if key is None:
                    raise Refusal("INVALID_ARGUMENT", "version requires record_id", "version")
            history = False if include_history is None else _req_bool(include_history, "include_history")

            models: List = []
            if record_type == "REFERENCE_ROW":
                if ver is not None:
                    raise Refusal("VERSION_NOT_SUPPORTED", "REFERENCE_ROW records carry no versions", "version")
                if key is not None:
                    row = self.config.reference_rows.get(key)
                    if row is None:
                        raise Refusal("NOT_FOUND", "no shared reference row has ref_id %r" % key, "record_id")
                    models = [row]
                else:
                    models = [self.config.reference_rows[ref] for ref in sorted(self.config.reference_rows)]
            elif record_type == "RESERVATION":
                if ver is not None:
                    raise Refusal("VERSION_NOT_SUPPORTED", "reservations carry no versions", "version")
                if key is not None:
                    row = self.config.reservations.get(key)
                    if row is None:
                        raise Refusal("NOT_FOUND", "no reservation has reservation_id %r" % key, "record_id")
                    models = [row]
                else:
                    models = [self.config.reservations[ref] for ref in sorted(self.config.reservations)]
            else:
                collection = getattr(self.config, _COLLECTION_ATTR[record_type])
                if key is not None:
                    versions = self._versions(collection, key)
                    if not versions:
                        raise Refusal(
                            "NOT_FOUND",
                            "no %s record has identifier %r" % (record_type, key),
                            "record_id",
                        )
                    if ver is not None:
                        models = [row for row in versions if row.version == ver]
                        if not models:
                            raise Refusal(
                                "NOT_FOUND",
                                "%s %s has no stored version %s" % (record_type, key, ver),
                                "version",
                            )
                    elif history:
                        models = versions
                    else:
                        models = [versions[-1]]
                else:
                    for identifier in sorted(collection):
                        versions = self._versions(collection, identifier)
                        models.extend(versions if history else [versions[-1]])

            records = []
            for model in models:
                data = model.model_dump()
                if record_type == "EXCEPTION_DECISION":
                    data["usable_now"] = self._decision_usable(model)
                records.append(data)
            return {"record_type": record_type, "records": records, "count": len(records)}
        except Refusal as exc:
            return _error_response(exc)

    # -- purchase requests ------------------------------------------------
    @tool
    def save_purchase_request_draft(
        self,
        project_id: str,
        site_id: str,
        cost_center: str,
        line_description: str,
        quantity: float,
        unit: Literal["EA", "SHEET", "KIT", "LB"],
        estimated_amount: float,
        required_by: Annotated[str, Field(json_schema_extra={"format": "date"})],
        request_id: Optional[str] = None,
    ) -> dict:
        """Create or replace an unsent purchase request draft for later export to PurchasingDesk.

        Args:
            project_id: Reference project, FWP-2026-03 or FWP-2026-04.
            site_id: Reference site, SITE-SAU-01.
            cost_center: CC-SHOP-03 for FWP-2026-03 or CC-FAC-01 for FWP-2026-04; it must be the project's
                owning cost center.
            line_description: Non-empty description of the requested goods.
            quantity: Positive decimal quantity.
            unit: EA, SHEET, KIT or LB.
            estimated_amount: Decimal USD estimate, at least zero; not a PurchasingDesk price.
            required_by: YYYY-MM-DD required-by date in America/New_York.
            request_id: Existing PR identifier to edit; omit to create a new PR-2026-#### at version 1.

        Returns:
            The stored draft with status and submitted_at null. No wire is sent; a request that already has a
            sent version keeps it unless the site changed, which is refused.
        """
        try:
            project = self._ref("PROJECT", _req_str(project_id, "project_id"))
            self._ref("SITE", _req_str(site_id, "site_id"))
            center = self._ref("COST_CENTER", _req_str(cost_center, "cost_center"))
            self._ref("EMPLOYEE", "EMP-3312")
            description = _req_str(line_description, "line_description")
            amount_ordered = _req_number(quantity, "quantity", exclusive_min=0.0)
            if not isinstance(unit, str) or unit not in _UNITS:
                raise Refusal("INVALID_UNIT", "unit must be one of %s" % ", ".join(_UNITS), "unit")
            estimate = _req_number(estimated_amount, "estimated_amount", minimum=0.0)
            required_date = _req_date(required_by, "required_by")
            if project.project_cost_center != center.ref_id:
                raise Refusal(
                    "COST_CENTER_MISMATCH",
                    "project %s is funded by cost center %s; pass cost_center=%s"
                    % (project.ref_id, project.project_cost_center, project.project_cost_center),
                    "cost_center",
                )
            values = {
                "project_id": project.ref_id,
                "site_id": site_id,
                "cost_center": center.ref_id,
                "line_description": description,
                "quantity": amount_ordered,
                "unit": unit,
                "estimated_amount": estimate,
                "required_by": required_date.isoformat(),
            }
            if request_id is None:
                payload = dict(values)
                payload.update(
                    {
                        "request_id": "PENDING",
                        "version": 1,
                        "supersedes_version": None,
                        "requested_by": "EMP-3312",
                        "currency": "USD",
                        "status": None,
                        "submitted_at": None,
                    }
                )
                draft = _build(PurchaseRequest, payload, "purchase request draft")
                new_id = self._alloc_id(
                    "PR", self.config.purchase_requests.keys(), "next_purchase_request_seq"
                )
                draft.request_id = new_id
                self.config.purchase_requests[new_id] = [draft]
                return draft.model_dump()

            key = _req_str(request_id, "request_id")
            if key not in self.config.purchase_requests:
                raise Refusal("NOT_FOUND", "no purchase request has identifier %r" % key, "request_id")
            target, version, supersedes = self._draft_slot(
                "purchase_requests", self.config.purchase_requests, key, values
            )
            payload = dict(values)
            payload.update(
                {
                    "request_id": key,
                    "version": version,
                    "supersedes_version": supersedes,
                    "requested_by": "EMP-3312",
                    "currency": "USD",
                    "status": None,
                    "submitted_at": None,
                }
            )
            draft = _build(PurchaseRequest, payload, "purchase request %s version %s" % (key, version))
            self._store_new_version(self.config.purchase_requests, key, draft, target)
            return draft.model_dump()
        except Refusal as exc:
            return _error_response(exc)

    @tool
    def export_purchase_request(
        self,
        request_id: str,
        action: Literal["SUBMIT", "CORRECT", "WITHDRAW"],
    ) -> dict:
        """Send a purchase request, correction or withdrawal to PurchasingDesk.

        Args:
            request_id: Exact PR identifier already stored as a draft or sent request.
            action: SUBMIT sends the unsent version 1 draft, CORRECT sends the unsent draft above the last sent
                version, WITHDRAW retires the current sent version and discards any unsent draft.

        Returns:
            The PR wire object with its new version, supersedes_version, status and submitted_at stamped at
            current_time. SUBMIT and CORRECT refuse a required_by date earlier than today in America/New_York.
        """
        try:
            key = _req_str(request_id, "request_id")
            if not isinstance(action, str) or action not in ("SUBMIT", "CORRECT", "WITHDRAW"):
                raise Refusal("INVALID_ACTION", "action must be SUBMIT, CORRECT or WITHDRAW", "action")
            collection = self.config.purchase_requests
            versions = self._versions(collection, key)
            if not versions:
                raise Refusal("NOT_FOUND", "no purchase request has identifier %r" % key, "request_id")
            current = versions[-1]
            now_text = self.config.current_time

            if action == "SUBMIT":
                if current.version != 1 or current.status is not None or len(versions) != 1:
                    raise Refusal(
                        "INVALID_TRANSITION",
                        "SUBMIT requires a single unsent version 1 draft; %s version %s has status %s"
                        % (key, current.version, current.status),
                    )
                self._require_exportable_purchase_request(current)
                payload = dict(current.model_dump(), status="SUBMITTED", submitted_at=now_text)
                record = _build(PurchaseRequest, payload, "purchase request %s version %s" % (key, current.version))
                self._store_new_version(collection, key, record, current)
                return record.model_dump()

            if action == "CORRECT":
                if current.status is not None:
                    raise Refusal(
                        "NOT_A_DRAFT",
                        "%s version %s is already %s; save a corrected draft before exporting"
                        % (key, current.version, current.status),
                    )
                if current.version < 2:
                    raise Refusal(
                        "INVALID_TRANSITION", "CORRECT requires an unsent draft above a sent version", "action"
                    )
                prior = [row for row in versions if row.version == current.version - 1]
                if not prior or prior[0].status not in ("SUBMITTED", "CORRECTED"):
                    raise Refusal(
                        "INVALID_TRANSITION",
                        "CORRECT requires version %s to be a sent request; create a new business identifier instead"
                        % (current.version - 1),
                    )
                self._require_exportable_purchase_request(current)
                payload = dict(current.model_dump(), status="CORRECTED", submitted_at=now_text)
                record = _build(PurchaseRequest, payload, "purchase request %s version %s" % (key, current.version))
                self._store_new_version(collection, key, record, current)
                return record.model_dump()

            if current.status is None:
                versions = versions[:-1]
                if not versions:
                    raise Refusal(
                        "NOT_A_DRAFT", "%s has no sent version to withdraw" % key, "request_id"
                    )
                current = versions[-1]
            if current.status == "WITHDRAWN":
                raise Refusal(
                    "TERMINAL_STATE", "%s version %s is already WITHDRAWN" % (key, current.version)
                )
            payload = dict(
                current.model_dump(),
                version=current.version + 1,
                supersedes_version=current.version,
                status="WITHDRAWN",
                submitted_at=now_text,
            )
            record = _build(PurchaseRequest, payload, "purchase request %s version %s" % (key, current.version + 1))
            collection[key] = versions + [record]
            return record.model_dump()
        except Refusal as exc:
            return _error_response(exc)

    def _require_exportable_purchase_request(self, record: PurchaseRequest) -> None:
        required = _parse_date(record.required_by, "required_by")
        today = self._today()
        if required < today:
            raise Refusal(
                "REQUIRED_BY_IN_PAST",
                "required_by %s is earlier than the current America/New_York date %s; save a corrected draft "
                "with a date that can still be met before exporting" % (record.required_by, today.isoformat()),
                "required_by",
            )
        project = self._ref("PROJECT", record.project_id)
        self._ref("SITE", record.site_id)
        self._ref("COST_CENTER", record.cost_center)
        if project.project_cost_center != record.cost_center:
            raise Refusal(
                "COST_CENTER_MISMATCH",
                "project %s is funded by cost center %s; correct the draft to cost_center=%s"
                % (record.project_id, project.project_cost_center, project.project_cost_center),
                "cost_center",
            )

    @tool
    def discard_draft(
        self,
        record_type: Literal["PURCHASE_REQUEST", "SERVICE_REQUEST", "EXCEPTION_REQUEST"],
        record_id: str,
    ) -> dict:
        """Discard an unsent purchase request, service request or exception request draft.

        Args:
            record_type: PURCHASE_REQUEST, SERVICE_REQUEST or EXCEPTION_REQUEST.
            record_id: Exact business identifier whose highest stored version is an unsent draft.

        Returns:
            A dict with record_type, record_id, the discarded version and discarded true. No wire is produced;
            any lower sent version stays current and readable.
        """
        try:
            mapping = {
                "PURCHASE_REQUEST": "purchase_requests",
                "SERVICE_REQUEST": "service_requests",
                "EXCEPTION_REQUEST": "exception_requests",
            }
            if not isinstance(record_type, str) or record_type not in mapping:
                raise Refusal(
                    "UNKNOWN_RECORD_TYPE",
                    "record_type must be PURCHASE_REQUEST, SERVICE_REQUEST or EXCEPTION_REQUEST",
                    "record_type",
                )
            key = _req_str(record_id, "record_id")
            collection = getattr(self.config, mapping[record_type])
            versions = self._versions(collection, key)
            if not versions:
                raise Refusal("NOT_FOUND", "no %s record has identifier %r" % (record_type, key), "record_id")
            current = versions[-1]
            if current.status is not None:
                raise Refusal(
                    "NOT_A_DRAFT",
                    "%s version %s is %s, not an unsent draft; use the export action that retires it"
                    % (key, current.version, current.status),
                )
            remaining = versions[:-1]
            if remaining:
                collection[key] = remaining
            else:
                collection.pop(key, None)
            return {
                "record_type": record_type,
                "record_id": key,
                "version": current.version,
                "discarded": True,
            }
        except Refusal as exc:
            return _error_response(exc)

    # -- reservations -----------------------------------------------------
    @tool
    def save_reservation(
        self,
        resource_id: str,
        project_id: str,
        employee_id: str,
        window_start: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        window_end: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        purpose: str,
        reservation_id: Optional[str] = None,
    ) -> dict:
        """Create or reschedule a local shared-resource reservation after an overlap check.

        Args:
            resource_id: RES-BAY3, RES-PAINT1, RES-METROLOGY or RES-LOAD2.
            project_id: Reference project the work belongs to.
            employee_id: Reference employee using the resource.
            window_start: Timezone-aware start instant; the window is half-open [window_start, window_end).
            window_end: Timezone-aware end instant, later than window_start.
            purpose: Non-empty reason for the reservation.
            reservation_id: Existing ACTIVE reservation to reschedule; omit to create a new RSV-2026-####.

        Returns:
            The stored reservation. An ACTIVE window overlapping another ACTIVE reservation of the same
            resource is refused; a reservation is scheduling only and authorizes no after-hours work.
        """
        try:
            resource = self._ref("RESOURCE", _req_str(resource_id, "resource_id"))
            project = self._ref("PROJECT", _req_str(project_id, "project_id"))
            employee = self._ref("EMPLOYEE", _req_str(employee_id, "employee_id"))
            reason = _req_str(purpose, "purpose")
            start = _req_instant(window_start, "window_start")
            end = _req_instant(window_end, "window_end")
            if end <= start:
                raise Refusal(
                    "INVALID_WINDOW", "window_end must be later than window_start", "window_end"
                )
            key = None if reservation_id is None else _req_str(reservation_id, "reservation_id")
            if key is not None:
                existing = self.config.reservations.get(key)
                if existing is None:
                    raise Refusal("NOT_FOUND", "no reservation has reservation_id %r" % key, "reservation_id")
                if existing.status == "CANCELLED":
                    raise Refusal(
                        "TERMINAL_STATE",
                        "reservation %s is CANCELLED and releases its window; create a new reservation" % key,
                        "reservation_id",
                    )
            for other_key in sorted(self.config.reservations):
                if other_key == key:
                    continue
                other = self.config.reservations[other_key]
                if other.status != "ACTIVE" or other.resource_id != resource.ref_id:
                    continue
                other_start = _parse_instant(other.window_start, "window_start")
                other_end = _parse_instant(other.window_end, "window_end")
                if start < other_end and end > other_start:
                    raise Refusal(
                        "RESERVATION_CONFLICT",
                        "%s is already reserved by %s from %s to %s; choose a window that does not overlap"
                        % (resource.ref_id, other_key, other.window_start, other.window_end),
                        "window_start",
                    )
            payload = {
                "resource_id": resource.ref_id,
                "project_id": project.ref_id,
                "employee_id": employee.ref_id,
                "window_start": window_start,
                "window_end": window_end,
                "purpose": reason,
                "status": "ACTIVE",
            }
            if key is None:
                payload["reservation_id"] = "PENDING"
                record = _build(ResourceReservation, payload, "reservation")
                new_id = self._alloc_id("RSV", self.config.reservations.keys(), "next_reservation_seq")
                record.reservation_id = new_id
                self.config.reservations[new_id] = record
                return record.model_dump()
            payload["reservation_id"] = key
            record = _build(ResourceReservation, payload, "reservation %s" % key)
            self.config.reservations[key] = record
            return record.model_dump()
        except Refusal as exc:
            return _error_response(exc)

    @tool
    def cancel_reservation(self, reservation_id: str) -> dict:
        """Cancel a local resource reservation and release its time window immediately.

        Args:
            reservation_id: Exact local reservation identifier such as RSV-2026-0001.

        Returns:
            The reservation record with status CANCELLED. No peer record, vendor authorization or exception
            decision is changed and no release wire is sent.
        """
        try:
            key = _req_str(reservation_id, "reservation_id")
            record = self.config.reservations.get(key)
            if record is None:
                raise Refusal("NOT_FOUND", "no reservation has reservation_id %r" % key, "reservation_id")
            if record.status == "CANCELLED":
                raise Refusal("TERMINAL_STATE", "reservation %s is already CANCELLED" % key)
            payload = dict(record.model_dump(), status="CANCELLED")
            cancelled = _build(ResourceReservation, payload, "reservation %s" % key)
            self.config.reservations[key] = cancelled
            return cancelled.model_dump()
        except Refusal as exc:
            return _error_response(exc)

    # -- service requests -------------------------------------------------
    @tool
    def save_service_request_draft(
        self,
        project_id: str,
        site_id: str,
        asset_id: str,
        vendor_id: str,
        approval_id: str,
        approval_version: int,
        problem_description: str,
        requested_start: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        requested_end: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        priority: Literal["LOW", "NORMAL", "HIGH"],
        service_request_id: Optional[str] = None,
    ) -> dict:
        """Create or replace an unsent service request draft for later export to an approved vendor.

        Args:
            project_id: Reference project the work belongs to.
            site_id: Reference site, SITE-SAU-01.
            asset_id: Shop asset string such as PRESS-BRAKE-03; kept locally, not a shared reference row.
            vendor_id: Reference vendor identifier, such as VND-KEY-014.
            approval_id: Vendor approval identifier copied from a received authorized-vendor notice.
            approval_version: Positive vendor approval version copied from the same notice.
            problem_description: Non-empty description of the service problem.
            requested_start: Timezone-aware requested start instant.
            requested_end: Timezone-aware requested end instant, later than requested_start.
            priority: LOW, NORMAL or HIGH.
            service_request_id: Existing SR identifier to edit; omit to create a new SR-2026-#### at version 1.

        Returns:
            The stored draft with status and submitted_at null. The vendor authorization is verified only on
            export; changing vendor_id, site_id or asset_id after a send requires a new identifier.
        """
        try:
            self._ref("PROJECT", _req_str(project_id, "project_id"))
            self._ref("SITE", _req_str(site_id, "site_id"))
            asset = _req_str(asset_id, "asset_id")
            vendor = self._ref("VENDOR", _req_str(vendor_id, "vendor_id"))
            approval = _req_str(approval_id, "approval_id")
            approval_ver = _req_int(approval_version, "approval_version", minimum=1)
            problem = _req_str(problem_description, "problem_description")
            start = _req_instant(requested_start, "requested_start")
            end = _req_instant(requested_end, "requested_end")
            if end <= start:
                raise Refusal("INVALID_WINDOW", "requested_end must be later than requested_start", "requested_end")
            if not isinstance(priority, str) or priority not in ("LOW", "NORMAL", "HIGH"):
                raise Refusal("INVALID_PRIORITY", "priority must be LOW, NORMAL or HIGH", "priority")
            values = {
                "project_id": project_id,
                "site_id": site_id,
                "asset_id": asset,
                "vendor_id": vendor.ref_id,
                "approval_id": approval,
                "approval_version": approval_ver,
                "problem_description": problem,
                "requested_start": requested_start,
                "requested_end": requested_end,
                "priority": priority,
            }
            if service_request_id is None:
                payload = dict(values)
                payload.update(
                    {"service_request_id": "PENDING", "version": 1, "supersedes_version": None,
                     "status": None, "submitted_at": None}
                )
                draft = _build(ServiceRequest, payload, "service request draft")
                new_id = self._alloc_id(
                    "SR", self.config.service_requests.keys(), "next_service_request_seq"
                )
                draft.service_request_id = new_id
                self.config.service_requests[new_id] = [draft]
                return draft.model_dump()

            key = _req_str(service_request_id, "service_request_id")
            if key not in self.config.service_requests:
                raise Refusal("NOT_FOUND", "no service request has identifier %r" % key, "service_request_id")
            target, version, supersedes = self._draft_slot(
                "service_requests", self.config.service_requests, key, values
            )
            payload = dict(values)
            payload.update(
                {"service_request_id": key, "version": version, "supersedes_version": supersedes,
                 "status": None, "submitted_at": None}
            )
            draft = _build(ServiceRequest, payload, "service request %s version %s" % (key, version))
            self._store_new_version(self.config.service_requests, key, draft, target)
            return draft.model_dump()
        except Refusal as exc:
            return _error_response(exc)

    @tool
    def export_service_request(
        self,
        service_request_id: str,
        action: Literal["SUBMIT", "CORRECT", "CANCEL"],
    ) -> dict:
        """Send a service request, correction or cancellation to an approved outside vendor.

        Args:
            service_request_id: Exact SR identifier already stored as a draft or sent request.
            action: SUBMIT sends the unsent version 1 draft, CORRECT sends the unsent draft above the last sent
                version, CANCEL retires the current sent version and discards any unsent draft.

        Returns:
            The SR wire object with its new version, supersedes_version, status and submitted_at stamped at
            current_time. SUBMIT and CORRECT need a current AUTHORIZED notice matching the cited vendor, site,
            category and approval, covering both request dates; CANCEL needs no notice.
        """
        try:
            key = _req_str(service_request_id, "service_request_id")
            if not isinstance(action, str) or action not in ("SUBMIT", "CORRECT", "CANCEL"):
                raise Refusal("INVALID_ACTION", "action must be SUBMIT, CORRECT or CANCEL", "action")
            collection = self.config.service_requests
            versions = self._versions(collection, key)
            if not versions:
                raise Refusal("NOT_FOUND", "no service request has identifier %r" % key, "service_request_id")
            current = versions[-1]
            now_text = self.config.current_time

            if action in ("SUBMIT", "CORRECT"):
                if action == "SUBMIT":
                    if current.version != 1 or current.status is not None or len(versions) != 1:
                        raise Refusal(
                            "INVALID_TRANSITION",
                            "SUBMIT requires a single unsent version 1 draft; %s version %s has status %s"
                            % (key, current.version, current.status),
                        )
                    status = "SUBMITTED"
                else:
                    if current.status is not None:
                        raise Refusal(
                            "NOT_A_DRAFT",
                            "%s version %s is already %s; save a corrected draft before exporting"
                            % (key, current.version, current.status),
                        )
                    if current.version < 2:
                        raise Refusal(
                            "INVALID_TRANSITION",
                            "CORRECT requires an unsent draft above a sent version",
                            "action",
                        )
                    prior = [row for row in versions if row.version == current.version - 1]
                    if not prior or prior[0].status not in ("SUBMITTED", "CORRECTED"):
                        raise Refusal(
                            "INVALID_TRANSITION",
                            "CORRECT requires version %s to be a sent request; create a new identifier instead"
                            % (current.version - 1),
                        )
                    status = "CORRECTED"
                self._require_vendor_authorization(current)
                payload = dict(current.model_dump(), status=status, submitted_at=now_text)
                record = _build(ServiceRequest, payload, "service request %s version %s" % (key, current.version))
                self._store_new_version(collection, key, record, current)
                return record.model_dump()

            if current.status is None:
                versions = versions[:-1]
                if not versions:
                    raise Refusal("NOT_A_DRAFT", "%s has no sent version to cancel" % key, "service_request_id")
                current = versions[-1]
            if current.status == "CANCELLED":
                raise Refusal("TERMINAL_STATE", "%s version %s is already CANCELLED" % (key, current.version))
            payload = dict(
                current.model_dump(),
                version=current.version + 1,
                supersedes_version=current.version,
                status="CANCELLED",
                submitted_at=now_text,
            )
            record = _build(
                ServiceRequest, payload, "service request %s version %s" % (key, current.version + 1)
            )
            collection[key] = versions + [record]
            return record.model_dump()
        except Refusal as exc:
            return _error_response(exc)

    def _require_vendor_authorization(self, record: ServiceRequest) -> None:
        vendor = self._ref("VENDOR", record.vendor_id)
        self._ref("SITE", record.site_id)
        self._ref("PROJECT", record.project_id)
        start_date = _eastern_date(_parse_instant(record.requested_start, "requested_start"))
        end_date = _eastern_date(_parse_instant(record.requested_end, "requested_end"))
        matching = []
        for notice_id in sorted(self.config.authorized_vendor_notices):
            notice = self._current(self.config.authorized_vendor_notices, notice_id)
            if notice is None:
                continue
            if (
                notice.approval_id == record.approval_id
                and notice.approval_version == record.approval_version
                and notice.vendor_id == record.vendor_id
                and notice.site_id == record.site_id
            ):
                matching.append(notice)
        if not matching:
            raise Refusal(
                "VENDOR_AUTHORIZATION_REQUIRED",
                "no current authorized-vendor notice in ShopOffice cites approval %s version %s for vendor %s at "
                "%s; a service request can be sent only against a current AUTHORIZED notice"
                % (record.approval_id, record.approval_version, record.vendor_id, record.site_id),
                "approval_id",
            )
        authorized = [notice for notice in matching if notice.status == "AUTHORIZED"]
        if not authorized:
            withdrawn = matching[0]
            raise Refusal(
                "VENDOR_AUTHORIZATION_WITHDRAWN",
                "the current authorized-vendor notice %s version %s citing approval %s version %s is WITHDRAWN; "
                "new and corrected service requests stay blocked until a later AUTHORIZED version arrives"
                % (withdrawn.notice_id, withdrawn.version, record.approval_id, record.approval_version),
                "approval_id",
            )
        problem = None
        for notice in authorized:
            if notice.category != vendor.vendor_category:
                problem = (
                    "VENDOR_CATEGORY_MISMATCH",
                    "authorized-vendor notice %s version %s covers category %s but vendor %s is category %s"
                    % (notice.notice_id, notice.version, notice.category, record.vendor_id, vendor.vendor_category),
                    "vendor_id",
                )
                continue
            effective_start = _parse_date(notice.effective_start, "effective_start")
            effective_end = _parse_date(notice.effective_end, "effective_end")
            if start_date < effective_start or end_date > effective_end:
                problem = (
                    "APPROVAL_WINDOW_MISMATCH",
                    "the authorization runs %s through %s but the request covers %s through %s in "
                    "America/New_York; move the requested window inside the approved dates"
                    % (
                        notice.effective_start,
                        notice.effective_end,
                        start_date.isoformat(),
                        end_date.isoformat(),
                    ),
                    "requested_start",
                )
                continue
            return
        if problem is not None:
            raise Refusal(*problem)
        raise Refusal(
            "VENDOR_AUTHORIZATION_REQUIRED",
            "no current AUTHORIZED notice covers approval %s version %s for this vendor, site, category and window"
            % (record.approval_id, record.approval_version),
            "approval_id",
        )

    # -- exception requests ----------------------------------------------
    @tool
    def save_safety_exception_draft(
        self,
        project_id: str,
        site_id: str,
        resource_id: str,
        employee_id: str,
        supervisor_id: str,
        exception_type: str,
        requested_start: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        requested_end: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        justification: str,
        training_record_id: str,
        exception_request_id: Optional[str] = None,
    ) -> dict:
        """Create or replace an unsent after-hours or resource exception request draft for SafetyDesk.

        Args:
            project_id: Reference project the work belongs to.
            site_id: Reference site, SITE-SAU-01.
            resource_id: RES-BAY3, RES-PAINT1, RES-METROLOGY or RES-LOAD2.
            employee_id: Reference employee whose use is requested.
            supervisor_id: Reference shop supervisor, for example EMP-2201.
            exception_type: Non-empty exception code such as AFTER_HOURS_OPERATION.
            requested_start: Timezone-aware requested start instant.
            requested_end: Timezone-aware requested end instant, later than requested_start.
            justification: Non-empty business reason for the exception.
            training_record_id: Training record cited by the requester; SafetyDesk checks it, ShopOffice does not.
            exception_request_id: Existing EXC identifier to edit; omit to create a new EXC-2026-#### at version 1.

        Returns:
            The stored draft with status and submitted_at null. Changing employee_id or resource_id after a
            send requires a new identifier plus withdrawal of the old request.
        """
        try:
            self._ref("PROJECT", _req_str(project_id, "project_id"))
            self._ref("SITE", _req_str(site_id, "site_id"))
            resource = self._ref("RESOURCE", _req_str(resource_id, "resource_id"))
            employee = self._ref("EMPLOYEE", _req_str(employee_id, "employee_id"))
            supervisor = self._ref("EMPLOYEE", _req_str(supervisor_id, "supervisor_id"))
            kind = _req_str(exception_type, "exception_type")
            start = _req_instant(requested_start, "requested_start")
            end = _req_instant(requested_end, "requested_end")
            if end <= start:
                raise Refusal("INVALID_WINDOW", "requested_end must be later than requested_start", "requested_end")
            reason = _req_str(justification, "justification")
            training = _req_str(training_record_id, "training_record_id")
            values = {
                "project_id": project_id,
                "site_id": site_id,
                "resource_id": resource.ref_id,
                "employee_id": employee.ref_id,
                "supervisor_id": supervisor.ref_id,
                "exception_type": kind,
                "requested_start": requested_start,
                "requested_end": requested_end,
                "justification": reason,
                "training_record_id": training,
            }
            if exception_request_id is None:
                payload = dict(values)
                payload.update(
                    {"exception_request_id": "PENDING", "version": 1, "supersedes_version": None,
                     "status": None, "submitted_at": None}
                )
                draft = _build(SafetyExceptionRequest, payload, "exception request draft")
                new_id = self._alloc_id(
                    "EXC", self.config.exception_requests.keys(), "next_exception_request_seq"
                )
                draft.exception_request_id = new_id
                self.config.exception_requests[new_id] = [draft]
                return draft.model_dump()

            key = _req_str(exception_request_id, "exception_request_id")
            if key not in self.config.exception_requests:
                raise Refusal(
                    "NOT_FOUND", "no exception request has identifier %r" % key, "exception_request_id"
                )
            target, version, supersedes = self._draft_slot(
                "exception_requests", self.config.exception_requests, key, values
            )
            payload = dict(values)
            payload.update(
                {"exception_request_id": key, "version": version, "supersedes_version": supersedes,
                 "status": None, "submitted_at": None}
            )
            draft = _build(SafetyExceptionRequest, payload, "exception request %s version %s" % (key, version))
            self._store_new_version(self.config.exception_requests, key, draft, target)
            return draft.model_dump()
        except Refusal as exc:
            return _error_response(exc)

    @tool
    def export_exception_request(
        self,
        exception_request_id: str,
        action: Literal["SUBMIT", "CORRECT", "WITHDRAW"],
    ) -> dict:
        """Send an exception request, correction or withdrawal to SafetyDesk.

        Args:
            exception_request_id: Exact EXC identifier already stored as a draft or sent request.
            action: SUBMIT sends the unsent version 1 draft, CORRECT sends the unsent draft above the last sent
                version, WITHDRAW retires the current sent version and discards any unsent draft.

        Returns:
            The EXC wire object with its new version, supersedes_version, status and submitted_at stamped at
            current_time. SUBMIT and CORRECT refuse a window whose requested_end has already passed; WITHDRAW is
            always available and no safety decision is made here.
        """
        try:
            key = _req_str(exception_request_id, "exception_request_id")
            if not isinstance(action, str) or action not in ("SUBMIT", "CORRECT", "WITHDRAW"):
                raise Refusal("INVALID_ACTION", "action must be SUBMIT, CORRECT or WITHDRAW", "action")
            collection = self.config.exception_requests
            versions = self._versions(collection, key)
            if not versions:
                raise Refusal(
                    "NOT_FOUND", "no exception request has identifier %r" % key, "exception_request_id"
                )
            current = versions[-1]
            now_text = self.config.current_time

            if action in ("SUBMIT", "CORRECT"):
                if action == "SUBMIT":
                    if current.version != 1 or current.status is not None or len(versions) != 1:
                        raise Refusal(
                            "INVALID_TRANSITION",
                            "SUBMIT requires a single unsent version 1 draft; %s version %s has status %s"
                            % (key, current.version, current.status),
                        )
                    status = "SUBMITTED"
                else:
                    if current.status is not None:
                        raise Refusal(
                            "NOT_A_DRAFT",
                            "%s version %s is already %s; save a corrected draft before exporting"
                            % (key, current.version, current.status),
                        )
                    if current.version < 2:
                        raise Refusal(
                            "INVALID_TRANSITION",
                            "CORRECT requires an unsent draft above a sent version",
                            "action",
                        )
                    prior = [row for row in versions if row.version == current.version - 1]
                    if not prior or prior[0].status not in ("SUBMITTED", "CORRECTED"):
                        raise Refusal(
                            "INVALID_TRANSITION",
                            "CORRECT requires version %s to be a sent request; create a new identifier instead"
                            % (current.version - 1),
                        )
                    status = "CORRECTED"
                if _parse_instant(current.requested_end, "requested_end") <= self._now():
                    raise Refusal(
                        "EXCEPTION_WINDOW_PASSED",
                        "requested_end %s is not after current_time %s; submit a new exception request with a "
                        "future window or withdraw this one"
                        % (current.requested_end, self.config.current_time),
                        "requested_end",
                    )
                payload = dict(current.model_dump(), status=status, submitted_at=now_text)
                record = _build(
                    SafetyExceptionRequest, payload, "exception request %s version %s" % (key, current.version)
                )
                self._store_new_version(collection, key, record, current)
                return record.model_dump()

            if current.status is None:
                versions = versions[:-1]
                if not versions:
                    raise Refusal(
                        "NOT_A_DRAFT", "%s has no sent version to withdraw" % key, "exception_request_id"
                    )
                current = versions[-1]
            if current.status == "WITHDRAWN":
                raise Refusal("TERMINAL_STATE", "%s version %s is already WITHDRAWN" % (key, current.version))
            payload = dict(
                current.model_dump(),
                version=current.version + 1,
                supersedes_version=current.version,
                status="WITHDRAWN",
                submitted_at=now_text,
            )
            record = _build(
                SafetyExceptionRequest, payload, "exception request %s version %s" % (key, current.version + 1)
            )
            collection[key] = versions + [record]
            return record.model_dump()
        except Refusal as exc:
            return _error_response(exc)

    # -- inbound wires ----------------------------------------------------
    @tool
    def import_authorized_vendor_notice(
        self,
        notice_id: str,
        version: int,
        supersedes_version: Optional[int],
        vendor_id: str,
        vendor_name: str,
        category: str,
        site_id: str,
        approval_id: str,
        approval_version: int,
        effective_start: Annotated[str, Field(json_schema_extra={"format": "date"})],
        effective_end: Annotated[str, Field(json_schema_extra={"format": "date"})],
        status: Literal["AUTHORIZED", "WITHDRAWN"],
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Receive a VendorGate authorized-vendor notice verbatim as ShopOffice's vendor-authorization evidence.

        Args:
            notice_id: AVN business identifier, exact string.
            version: Positive version; the highest version per notice_id is current.
            supersedes_version: Null only on version 1; otherwise the immediately prior integer version.
            vendor_id: Reference vendor identifier.
            vendor_name: Vendor name exactly as sent.
            category: Approved category, which must equal the reference vendor's category.
            site_id: Reference authorized site, SITE-SAU-01.
            approval_id: Vendor approval identifier cited later by service requests.
            approval_version: Positive vendor approval version.
            effective_start: Inclusive YYYY-MM-DD start date in America/New_York.
            effective_end: Inclusive YYYY-MM-DD end date in America/New_York.
            status: AUTHORIZED or WITHDRAWN.
            issued_at: Timezone-aware issue instant, not after current_time.

        Returns:
            The stored AVN with every wire key unchanged. A repeated notice_id and version is refused with no
            write; a late lower version is kept for audit without changing currentness.
        """
        try:
            key = _req_str(notice_id, "notice_id")
            ver = _req_int(version, "version", minimum=1)
            supersedes = None if supersedes_version is None else _req_int(
                supersedes_version, "supersedes_version", minimum=1
            )
            vendor = self._ref("VENDOR", _req_str(vendor_id, "vendor_id"))
            name = _req_str(vendor_name, "vendor_name")
            kind = _req_str(category, "category")
            site = self._ref("SITE", _req_str(site_id, "site_id"))
            approval = _req_str(approval_id, "approval_id")
            approval_ver = _req_int(approval_version, "approval_version", minimum=1)
            start = _req_date(effective_start, "effective_start")
            end = _req_date(effective_end, "effective_end")
            if not isinstance(status, str) or status not in ("AUTHORIZED", "WITHDRAWN"):
                raise Refusal("INVALID_STATUS", "status must be AUTHORIZED or WITHDRAWN", "status")
            issued = _req_instant(issued_at, "issued_at")
            if issued > self._now():
                raise Refusal(
                    "INSTANT_IN_FUTURE",
                    "issued_at %s is after current_time %s; the notice cannot be received before it is issued"
                    % (issued_at, self.config.current_time),
                    "issued_at",
                )
            if start > end:
                raise Refusal(
                    "INVALID_DATE_RANGE", "effective_start must not be later than effective_end", "effective_start"
                )
            if vendor.vendor_category != kind:
                raise Refusal(
                    "VENDOR_CATEGORY_MISMATCH",
                    "vendor %s is category %s; the notice must carry that category"
                    % (vendor.ref_id, vendor.vendor_category),
                    "category",
                )
            self._guard_duplicate(self.config.authorized_vendor_notices, key, ver, "authorized vendor notice")
            payload = {
                "notice_id": key,
                "version": ver,
                "supersedes_version": supersedes,
                "vendor_id": vendor.ref_id,
                "vendor_name": name,
                "category": kind,
                "site_id": site.ref_id,
                "approval_id": approval,
                "approval_version": approval_ver,
                "effective_start": start.isoformat(),
                "effective_end": end.isoformat(),
                "status": status,
                "issued_at": issued_at,
            }
            record = _build(AuthorizedVendorNotice, payload, "authorized vendor notice %s version %s" % (key, ver))
            self._store_wire(self.config.authorized_vendor_notices, key, record)
            return record.model_dump()
        except Refusal as exc:
            return _error_response(exc)

    @tool
    def import_inbound_delivery(
        self,
        delivery_notice_id: str,
        version: int,
        supersedes_version: Optional[int],
        purchase_order_id: str,
        purchase_order_version: int,
        shipment_id: str,
        shipment_version: int,
        vendor_id: str,
        ship_to_site_id: str,
        expected_delivery: Annotated[str, Field(json_schema_extra={"format": "date"})],
        package_count: int,
        total_weight_lb: float,
        status: Literal["IN_TRANSIT", "ARRIVED", "CANCELLED"],
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Receive a PurchasingDesk inbound-delivery notice verbatim; it announces freight, not custody.

        Args:
            delivery_notice_id: IDN business identifier, exact string.
            version: Positive version; the highest version per delivery_notice_id is current.
            supersedes_version: Null only on version 1; otherwise the immediately prior integer version.
            purchase_order_id: Purchase order identifier the notice announces against.
            purchase_order_version: Positive purchase order version.
            shipment_id: Supplier shipment identifier the notice cites.
            shipment_version: Positive supplier shipment version.
            vendor_id: Reference vendor identifier.
            ship_to_site_id: Reference site, SITE-SAU-01.
            expected_delivery: YYYY-MM-DD expected delivery date in America/New_York.
            package_count: Expected package count, at least 1.
            total_weight_lb: Expected total weight in decimal pounds, at least zero.
            status: IN_TRANSIT, ARRIVED or CANCELLED.
            issued_at: Timezone-aware issue instant, not after current_time.

        Returns:
            The stored IDN with every wire key unchanged. A repeated delivery_notice_id and version is refused
            with no write; a CANCELLED notice cannot support a goods receipt.
        """
        try:
            key = _req_str(delivery_notice_id, "delivery_notice_id")
            ver = _req_int(version, "version", minimum=1)
            supersedes = None if supersedes_version is None else _req_int(
                supersedes_version, "supersedes_version", minimum=1
            )
            po_id = _req_str(purchase_order_id, "purchase_order_id")
            po_ver = _req_int(purchase_order_version, "purchase_order_version", minimum=1)
            ship_id = _req_str(shipment_id, "shipment_id")
            ship_ver = _req_int(shipment_version, "shipment_version", minimum=1)
            vendor = self._ref("VENDOR", _req_str(vendor_id, "vendor_id"))
            site = self._ref("SITE", _req_str(ship_to_site_id, "ship_to_site_id"))
            expected = _req_date(expected_delivery, "expected_delivery")
            packages = _req_int(package_count, "package_count", minimum=1)
            weight = _req_number(total_weight_lb, "total_weight_lb", minimum=0.0)
            if not isinstance(status, str) or status not in ("IN_TRANSIT", "ARRIVED", "CANCELLED"):
                raise Refusal("INVALID_STATUS", "status must be IN_TRANSIT, ARRIVED or CANCELLED", "status")
            issued = _req_instant(issued_at, "issued_at")
            if issued > self._now():
                raise Refusal(
                    "INSTANT_IN_FUTURE",
                    "issued_at %s is after current_time %s; the notice cannot be received before it is issued"
                    % (issued_at, self.config.current_time),
                    "issued_at",
                )
            self._guard_duplicate(self.config.inbound_deliveries, key, ver, "inbound delivery notice")
            payload = {
                "delivery_notice_id": key,
                "version": ver,
                "supersedes_version": supersedes,
                "purchase_order_id": po_id,
                "purchase_order_version": po_ver,
                "shipment_id": ship_id,
                "shipment_version": ship_ver,
                "vendor_id": vendor.ref_id,
                "ship_to_site_id": site.ref_id,
                "expected_delivery": expected.isoformat(),
                "package_count": packages,
                "total_weight_lb": weight,
                "status": status,
                "issued_at": issued_at,
            }
            record = _build(InboundDeliveryNotice, payload, "inbound delivery notice %s version %s" % (key, ver))
            self._store_wire(self.config.inbound_deliveries, key, record)
            return record.model_dump()
        except Refusal as exc:
            return _error_response(exc)

    @tool
    def import_service_report(
        self,
        service_report_id: str,
        version: int,
        supersedes_version: Optional[int],
        service_request_id: str,
        service_request_version: int,
        asset_id: str,
        technician_name: str,
        arrived_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        completed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        work_performed: str,
        labor_hours: float,
        parts_amount: float,
        currency: str,
        status: Literal["COMPLETE", "CORRECTED", "VOID"],
        next_service_due: Annotated[str, Field(json_schema_extra={"format": "date"})],
    ) -> dict:
        """Receive a KeystoneMachineWorks service report verbatim as work evidence, not a receipt or payment.

        Args:
            service_report_id: SRP business identifier, exact string.
            version: Positive version; the highest version per service_report_id is current.
            supersedes_version: Null only on version 1; otherwise the immediately prior integer version.
            service_request_id: Service request identifier already sent from ShopOffice.
            service_request_version: Exact version of that service request.
            asset_id: Must equal the cited service request version's asset_id.
            technician_name: Vendor technician name.
            arrived_at: Timezone-aware arrival instant, not before the cited request's submission.
            completed_at: Timezone-aware completion instant, not after current_time.
            work_performed: Description of work performed.
            labor_hours: Decimal labor hours, at least zero.
            parts_amount: Decimal USD parts amount, at least zero.
            currency: USD.
            status: COMPLETE, CORRECTED or VOID.
            next_service_due: YYYY-MM-DD next-service date, not earlier than the completion date.

        Returns:
            The stored SRP with every wire key unchanged. An unknown cited service request or version, or a
            mismatched asset, is refused with no write; a repeated id and version is refused.
        """
        try:
            key = _req_str(service_report_id, "service_report_id")
            ver = _req_int(version, "version", minimum=1)
            supersedes = None if supersedes_version is None else _req_int(
                supersedes_version, "supersedes_version", minimum=1
            )
            sr_key = _req_str(service_request_id, "service_request_id")
            sr_ver = _req_int(service_request_version, "service_request_version", minimum=1)
            asset = _req_str(asset_id, "asset_id")
            technician = _req_str(technician_name, "technician_name")
            arrived = _req_instant(arrived_at, "arrived_at")
            completed = _req_instant(completed_at, "completed_at")
            work = _req_str(work_performed, "work_performed")
            labor = _req_number(labor_hours, "labor_hours", minimum=0.0)
            parts = _req_number(parts_amount, "parts_amount", minimum=0.0)
            if not isinstance(currency, str) or currency != "USD":
                raise Refusal("INVALID_CURRENCY", "currency must be USD", "currency")
            if not isinstance(status, str) or status not in ("COMPLETE", "CORRECTED", "VOID"):
                raise Refusal("INVALID_STATUS", "status must be COMPLETE, CORRECTED or VOID", "status")
            due = _req_date(next_service_due, "next_service_due")

            cited = [row for row in self._versions(self.config.service_requests, sr_key) if row.version == sr_ver]
            if not cited:
                raise Refusal(
                    "UNKNOWN_SERVICE_REQUEST",
                    "service request %s version %s is not stored in ShopOffice; a report can cite only a request "
                    "this console has sent" % (sr_key, sr_ver),
                    "service_request_id",
                )
            request_row = cited[0]
            if request_row.status is None or request_row.submitted_at is None:
                raise Refusal(
                    "UNKNOWN_SERVICE_REQUEST",
                    "service request %s version %s is still an unsent draft; export it before work is reported"
                    % (sr_key, sr_ver),
                    "service_request_id",
                )
            if request_row.asset_id != asset:
                raise Refusal(
                    "ASSET_MISMATCH",
                    "asset_id %r does not match service request %s version %s asset_id %r"
                    % (asset, sr_key, sr_ver, request_row.asset_id),
                    "asset_id",
                )
            if arrived < _parse_instant(request_row.submitted_at, "submitted_at"):
                raise Refusal(
                    "INSTANT_BEFORE_REQUEST",
                    "arrived_at %s is before service request %s version %s was submitted at %s"
                    % (arrived_at, sr_key, sr_ver, request_row.submitted_at),
                    "arrived_at",
                )
            if arrived > completed:
                raise Refusal("INVALID_WINDOW", "arrived_at must not be later than completed_at", "completed_at")
            if completed > self._now():
                raise Refusal(
                    "INSTANT_IN_FUTURE",
                    "completed_at %s is after current_time %s; work cannot be reported as done in the future"
                    % (completed_at, self.config.current_time),
                    "completed_at",
                )
            if due < _eastern_date(completed):
                raise Refusal(
                    "INVALID_NEXT_SERVICE_DATE",
                    "next_service_due %s is earlier than the completion date %s in America/New_York"
                    % (next_service_due, _eastern_date(completed).isoformat()),
                    "next_service_due",
                )
            self._guard_duplicate(self.config.service_reports, key, ver, "service report")
            payload = {
                "service_report_id": key,
                "version": ver,
                "supersedes_version": supersedes,
                "service_request_id": sr_key,
                "service_request_version": sr_ver,
                "asset_id": asset,
                "technician_name": technician,
                "arrived_at": arrived_at,
                "completed_at": completed_at,
                "work_performed": work,
                "labor_hours": labor,
                "parts_amount": parts,
                "currency": "USD",
                "status": status,
                "next_service_due": due.isoformat(),
            }
            record = _build(ServiceReport, payload, "service report %s version %s" % (key, ver))
            self._store_wire(self.config.service_reports, key, record)
            return record.model_dump()
        except Refusal as exc:
            return _error_response(exc)

    @tool
    def import_exception_decision(
        self,
        exception_decision_id: str,
        version: int,
        supersedes_version: Optional[int],
        exception_request_id: str,
        exception_request_version: int,
        resource_id: str,
        employee_id: str,
        training_record_id: str,
        window_start: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        window_end: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        conditions: Optional[str],
        decided_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        status: Literal["APPROVED", "DENIED", "EXPIRED", "WITHDRAWN"],
    ) -> dict:
        """Receive a SafetyDesk exception decision verbatim; its own window and conditions govern.

        Args:
            exception_decision_id: EXD business identifier, exact string.
            version: Positive version; the highest version per exception_decision_id is current.
            supersedes_version: Null only on version 1; otherwise the immediately prior integer version.
            exception_request_id: Exception request identifier already sent from ShopOffice.
            exception_request_version: Exact version of that exception request.
            resource_id: Resource named by the decision; must match the cited request.
            employee_id: Employee named by the decision; must match the cited request.
            training_record_id: Training record cited by the decision; ShopOffice does not validate it.
            window_start: Timezone-aware start of the decision's authoritative window.
            window_end: Timezone-aware end of that window, later than the start; the decision expires here.
            conditions: Null when no condition, otherwise the conditions that travel with the decision.
            decided_at: Timezone-aware decision instant, not before the cited request and not after current_time.
            status: APPROVED, DENIED, EXPIRED or WITHDRAWN.

        Returns:
            The stored EXD with every wire key unchanged. An unknown cited request or version, or a decision that
            renames the employee or resource, is refused with no write; a repeated id and version is refused.
        """
        try:
            key = _req_str(exception_decision_id, "exception_decision_id")
            ver = _req_int(version, "version", minimum=1)
            supersedes = None if supersedes_version is None else _req_int(
                supersedes_version, "supersedes_version", minimum=1
            )
            exc_key = _req_str(exception_request_id, "exception_request_id")
            exc_ver = _req_int(exception_request_version, "exception_request_version", minimum=1)
            resource = self._ref("RESOURCE", _req_str(resource_id, "resource_id"))
            employee = self._ref("EMPLOYEE", _req_str(employee_id, "employee_id"))
            training = _req_str(training_record_id, "training_record_id")
            start = _req_instant(window_start, "window_start")
            end = _req_instant(window_end, "window_end")
            if end <= start:
                raise Refusal("INVALID_WINDOW", "window_end must be later than window_start", "window_end")
            note = None if conditions is None else _req_str(conditions, "conditions")
            decided = _req_instant(decided_at, "decided_at")
            if not isinstance(status, str) or status not in ("APPROVED", "DENIED", "EXPIRED", "WITHDRAWN"):
                raise Refusal(
                    "INVALID_STATUS", "status must be APPROVED, DENIED, EXPIRED or WITHDRAWN", "status"
                )

            cited = [row for row in self._versions(self.config.exception_requests, exc_key) if row.version == exc_ver]
            if not cited:
                raise Refusal(
                    "UNKNOWN_EXCEPTION_REQUEST",
                    "exception request %s version %s is not stored in ShopOffice; a decision can cite only a "
                    "request this console has sent" % (exc_key, exc_ver),
                    "exception_request_id",
                )
            request_row = cited[0]
            if request_row.status is None or request_row.submitted_at is None:
                raise Refusal(
                    "UNKNOWN_EXCEPTION_REQUEST",
                    "exception request %s version %s is still an unsent draft; export it before a decision is "
                    "issued" % (exc_key, exc_ver),
                    "exception_request_id",
                )
            if request_row.resource_id != resource.ref_id:
                raise Refusal(
                    "RESOURCE_MISMATCH",
                    "resource_id %s does not match exception request %s version %s resource_id %s"
                    % (resource.ref_id, exc_key, exc_ver, request_row.resource_id),
                    "resource_id",
                )
            if request_row.employee_id != employee.ref_id:
                raise Refusal(
                    "EMPLOYEE_MISMATCH",
                    "employee_id %s does not match exception request %s version %s employee_id %s"
                    % (employee.ref_id, exc_key, exc_ver, request_row.employee_id),
                    "employee_id",
                )
            if decided < _parse_instant(request_row.submitted_at, "submitted_at"):
                raise Refusal(
                    "INSTANT_BEFORE_REQUEST",
                    "decided_at %s is before exception request %s version %s was submitted at %s"
                    % (decided_at, exc_key, exc_ver, request_row.submitted_at),
                    "decided_at",
                )
            if decided > self._now():
                raise Refusal(
                    "INSTANT_IN_FUTURE",
                    "decided_at %s is after current_time %s; a decision cannot be received before it is made"
                    % (decided_at, self.config.current_time),
                    "decided_at",
                )
            self._guard_duplicate(self.config.exception_decisions, key, ver, "exception decision")
            payload = {
                "exception_decision_id": key,
                "version": ver,
                "supersedes_version": supersedes,
                "exception_request_id": exc_key,
                "exception_request_version": exc_ver,
                "resource_id": resource.ref_id,
                "employee_id": employee.ref_id,
                "training_record_id": training,
                "window_start": window_start,
                "window_end": window_end,
                "conditions": note,
                "decided_at": decided_at,
                "status": status,
            }
            record = _build(SafetyExceptionDecision, payload, "exception decision %s version %s" % (key, ver))
            self._store_wire(self.config.exception_decisions, key, record)
            return record.model_dump()
        except Refusal as exc:
            return _error_response(exc)

    # -- goods receipts ---------------------------------------------------
    @tool
    def export_goods_receipt(
        self,
        delivery_notice_id: str,
        delivery_notice_version: int,
        purchase_order_id: str,
        purchase_order_version: int,
        shipment_id: str,
        shipment_version: int,
        project_id: str,
        received_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        received_quantity: float,
        unit: Literal["EA", "SHEET", "KIT", "LB"],
        condition: Literal["ACCEPTED", "DAMAGED", "SHORT", "OVER", "WRONG_ITEM", "OTHER"],
        discrepancy_note: Optional[str],
        status: Literal["RECEIVED", "DISCREPANCY", "VOID"],
        receipt_id: Optional[str] = None,
    ) -> dict:
        """Record FoundryWorks physical custody against an imported inbound-delivery notice for PurchasingDesk.

        Args:
            delivery_notice_id: Inbound-delivery notice identifier already imported from PurchasingDesk.
            delivery_notice_version: Exact imported notice version being cited; it must not be CANCELLED.
            purchase_order_id: Purchase order identifier, which must match the cited notice.
            purchase_order_version: Purchase order version, which must match the cited notice.
            shipment_id: Supplier shipment identifier, which must match the cited notice.
            shipment_version: Supplier shipment version, which must match the cited notice.
            project_id: Reference project receiving the goods.
            received_at: Timezone-aware custody instant, not before the notice issued_at and not after current_time.
            received_quantity: Positive decimal quantity observed at the dock.
            unit: EA, SHEET, KIT or LB.
            condition: ACCEPTED, DAMAGED, SHORT, OVER, WRONG_ITEM or OTHER.
            discrepancy_note: Null when nothing is wrong; a non-null note is required for DISCREPANCY.
            status: RECEIVED (accepted), DISCREPANCY (stated variance) or VOID (retire a prior receipt).
            receipt_id: Existing GRC identifier to correct or void; omit to create a new GRC-2026-####.

        Returns:
            The GRC wire object with its new version, supersedes_version and vendor derived from the notice. A VOID
            changes no purchase order and un-receives nothing physically; prior versions stay readable.
        """
        try:
            idn_key = _req_str(delivery_notice_id, "delivery_notice_id")
            idn_ver = _req_int(delivery_notice_version, "delivery_notice_version", minimum=1)
            notices = self._versions(self.config.inbound_deliveries, idn_key)
            if not notices:
                raise Refusal(
                    "NOT_FOUND",
                    "inbound delivery notice %s is not stored in ShopOffice; import it before recording custody"
                    % idn_key,
                    "delivery_notice_id",
                )
            cited = [row for row in notices if row.version == idn_ver]
            if not cited:
                raise Refusal(
                    "NOT_FOUND",
                    "inbound delivery notice %s has no stored version %s" % (idn_key, idn_ver),
                    "delivery_notice_version",
                )
            notice = cited[0]
            if notice.status == "CANCELLED":
                raise Refusal(
                    "NOTICE_CANCELLED",
                    "inbound delivery notice %s version %s is CANCELLED; a cancelled notice cannot support a "
                    "goods receipt" % (idn_key, idn_ver),
                    "delivery_notice_id",
                )
            po_id = _req_str(purchase_order_id, "purchase_order_id")
            po_ver = _req_int(purchase_order_version, "purchase_order_version", minimum=1)
            ship_id = _req_str(shipment_id, "shipment_id")
            ship_ver = _req_int(shipment_version, "shipment_version", minimum=1)
            if po_id != notice.purchase_order_id or po_ver != notice.purchase_order_version:
                raise Refusal(
                    "NOTICE_MISMATCH",
                    "inbound delivery notice %s version %s cites purchase order %s version %s, not %s version %s"
                    % (idn_key, idn_ver, notice.purchase_order_id, notice.purchase_order_version, po_id, po_ver),
                    "purchase_order_id",
                )
            if ship_id != notice.shipment_id or ship_ver != notice.shipment_version:
                raise Refusal(
                    "NOTICE_MISMATCH",
                    "inbound delivery notice %s version %s cites shipment %s version %s, not %s version %s"
                    % (idn_key, idn_ver, notice.shipment_id, notice.shipment_version, ship_id, ship_ver),
                    "shipment_id",
                )
            project = self._ref("PROJECT", _req_str(project_id, "project_id"))
            custody = _req_instant(received_at, "received_at")
            if custody < _parse_instant(notice.issued_at, "issued_at"):
                raise Refusal(
                    "RECEIVED_BEFORE_NOTICE",
                    "received_at %s is before inbound delivery notice %s version %s was issued at %s"
                    % (received_at, idn_key, idn_ver, notice.issued_at),
                    "received_at",
                )
            if custody > self._now():
                raise Refusal(
                    "INSTANT_IN_FUTURE",
                    "received_at %s is after current_time %s; custody cannot be recorded in the future"
                    % (received_at, self.config.current_time),
                    "received_at",
                )
            quantity = _req_number(received_quantity, "received_quantity", exclusive_min=0.0)
            if not isinstance(unit, str) or unit not in _UNITS:
                raise Refusal("INVALID_UNIT", "unit must be one of %s" % ", ".join(_UNITS), "unit")
            if not isinstance(condition, str) or condition not in (
                "ACCEPTED",
                "DAMAGED",
                "SHORT",
                "OVER",
                "WRONG_ITEM",
                "OTHER",
            ):
                raise Refusal(
                    "INVALID_CONDITION",
                    "condition must be ACCEPTED, DAMAGED, SHORT, OVER, WRONG_ITEM or OTHER",
                    "condition",
                )
            if not isinstance(status, str) or status not in ("RECEIVED", "DISCREPANCY", "VOID"):
                raise Refusal("INVALID_STATUS", "status must be RECEIVED, DISCREPANCY or VOID", "status")
            note = None if discrepancy_note is None else _req_str(discrepancy_note, "discrepancy_note")
            if status == "RECEIVED":
                if condition != "ACCEPTED" or note is not None:
                    raise Refusal(
                        "INCONSISTENT_DISCREPANCY",
                        "status RECEIVED requires condition ACCEPTED and a null discrepancy_note; state the "
                        "variance with status DISCREPANCY instead",
                        "status",
                    )
            elif status == "DISCREPANCY":
                if condition == "ACCEPTED":
                    raise Refusal(
                        "INCONSISTENT_DISCREPANCY",
                        "status DISCREPANCY requires a condition other than ACCEPTED",
                        "condition",
                    )
                if note is None:
                    raise Refusal(
                        "INCONSISTENT_DISCREPANCY",
                        "status DISCREPANCY requires a discrepancy_note stating what arrived short, over, "
                        "damaged or wrong",
                        "discrepancy_note",
                    )

            payload = {
                "purchase_order_id": po_id,
                "purchase_order_version": po_ver,
                "delivery_notice_id": idn_key,
                "delivery_notice_version": idn_ver,
                "vendor_id": notice.vendor_id,
                "project_id": project.ref_id,
                "received_at": received_at,
                "received_quantity": quantity,
                "unit": unit,
                "condition": condition,
                "discrepancy_note": note,
                "received_by": "EMP-3312",
                "status": status,
            }
            if receipt_id is None:
                if status == "VOID":
                    raise Refusal(
                        "VOID_REQUIRES_EXISTING_RECEIPT",
                        "status VOID retires an existing receipt; pass the receipt_id of the receipt to void",
                        "receipt_id",
                    )
                payload["receipt_id"] = "PENDING"
                payload["version"] = 1
                payload["supersedes_version"] = None
                record = _build(GoodsReceipt, payload, "goods receipt")
                new_id = self._alloc_id("GRC", self.config.goods_receipts.keys(), "next_goods_receipt_seq")
                record.receipt_id = new_id
                self.config.goods_receipts[new_id] = [record]
                return record.model_dump()

            key = _req_str(receipt_id, "receipt_id")
            versions = self._versions(self.config.goods_receipts, key)
            if not versions:
                raise Refusal("NOT_FOUND", "no goods receipt has identifier %r" % key, "receipt_id")
            current = versions[-1]
            if current.status == "VOID":
                raise Refusal(
                    "TERMINAL_STATE",
                    "goods receipt %s version %s is VOID, a terminal state; record a new receipt instead"
                    % (key, current.version),
                )
            payload["receipt_id"] = key
            payload["version"] = current.version + 1
            payload["supersedes_version"] = current.version
            record = _build(GoodsReceipt, payload, "goods receipt %s version %s" % (key, current.version + 1))
            versions.append(record)
            versions.sort(key=lambda row: row.version)
            self.config.goods_receipts[key] = versions
            return record.model_dump()
        except Refusal as exc:
            return _error_response(exc)


TOOL_CLASS = ShopOffice
