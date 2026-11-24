"""ReedyRiverHauling — City of Greenville commercial organics dispatch and custody console."""

import math
import re
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


FACILITY_ID = "FAC-BCC-01"
HAULER_ID = "RRH-2026"
DESTINATION_FACILITY_ID = FACILITY_ID

DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]
DateStr = Annotated[str, Field(json_schema_extra={"format": "date"})]

ContainerTypeCode = Literal["64G_TOTER", "96G_TOTER", "2YD_BIN"]
RequestStatus = Literal["REQUESTED", "RESCHEDULED", "CANCELLED"]
AssignmentStatus = Literal["planned", "active", "cancelled", "completed"]
IntakeOutcome = Literal["ACCEPTED", "DOWNGRADED", "REJECTED"]
IntakeReasonCode = Literal[
    "CONTAMINATION_OVER_LIMIT",
    "PROHIBITED_MATERIAL",
    "OVER_CAPACITY",
    "WEIGHT_OUT_OF_TOLERANCE",
]
ReferenceKind = Literal[
    "PARTICIPANT",
    "SITE",
    "FACILITY",
    "CONTRACT",
    "TRUCK",
    "DRIVER",
    "ROUTE",
    "SCALE",
    "CONTAINER_TYPE",
    "PROGRAM_PERIOD",
]

CONTAINER_CODES = ("64G_TOTER", "96G_TOTER", "2YD_BIN")
REQUEST_STATUSES = ("REQUESTED", "RESCHEDULED", "CANCELLED")
ASSIGNMENT_STATUSES = ("planned", "active", "cancelled", "completed")
INTAKE_OUTCOMES = ("ACCEPTED", "DOWNGRADED", "REJECTED")
INTAKE_REASON_CODES = (
    "CONTAMINATION_OVER_LIMIT",
    "PROHIBITED_MATERIAL",
    "OVER_CAPACITY",
    "WEIGHT_OUT_OF_TOLERANCE",
)
REFERENCE_KINDS = (
    "PARTICIPANT",
    "SITE",
    "FACILITY",
    "CONTRACT",
    "TRUCK",
    "DRIVER",
    "ROUTE",
    "SCALE",
    "CONTAINER_TYPE",
    "PROGRAM_PERIOD",
)


# --------------------------------------------------------------------------- #
# Refusals and argument validation
# --------------------------------------------------------------------------- #


class ToolRefusal(Exception):
    """A controlled, native error-envelope refusal."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self):
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"error": error}


def _describe(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean %s" % value
    if isinstance(value, (int, float)):
        return "%s %s" % (type(value).__name__, value)
    if isinstance(value, str):
        shown = value if len(value) <= 40 else value[:37] + "..."
        return "string %r" % shown
    return type(value).__name__


def _v_str(value, field):
    if not isinstance(value, str) or value == "":
        raise ToolRefusal(
            "INVALID_ARGUMENT",
            "%s must be a non-empty string; received %s." % (field, _describe(value)),
            field,
        )
    return value


def _v_opt_str(value, field):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ToolRefusal(
            "INVALID_ARGUMENT",
            "%s must be a string or null; received %s." % (field, _describe(value)),
            field,
        )
    return value


def _v_int(value, field, minimum=None, maximum=None):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolRefusal(
            "INVALID_ARGUMENT",
            "%s must be an integer (JSON number without a fractional part); received %s."
            % (field, _describe(value)),
            field,
        )
    if minimum is not None and value < minimum:
        raise ToolRefusal(
            "INVALID_ARGUMENT",
            "%s must be at least %d; received %d." % (field, minimum, value),
            field,
        )
    if maximum is not None and value > maximum:
        raise ToolRefusal(
            "INVALID_ARGUMENT",
            "%s must be at most %d; received %d." % (field, maximum, value),
            field,
        )
    return value


def _v_opt_int(value, field, minimum=None, maximum=None):
    if value is None:
        return None
    return _v_int(value, field, minimum=minimum, maximum=maximum)


def _v_bool(value, field):
    if not isinstance(value, bool):
        raise ToolRefusal(
            "INVALID_ARGUMENT",
            "%s must be true or false; received %s." % (field, _describe(value)),
            field,
        )
    return value


def _v_pct(value, field):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ToolRefusal(
            "INVALID_ARGUMENT",
            "%s must be a number between 0.0 and 100.0 with at most one decimal; received %s."
            % (field, _describe(value)),
            field,
        )
    if isinstance(value, float) and not math.isfinite(value):
        raise ToolRefusal(
            "INVALID_ARGUMENT",
            "%s must be a finite number between 0.0 and 100.0." % field,
            field,
        )
    try:
        dec = Decimal(str(value))
        if dec != dec.quantize(Decimal("0.1")):
            raise ToolRefusal(
                "INVALID_ARGUMENT",
                "%s must carry at most one decimal place; received %s." % (field, value),
                field,
            )
        if dec < Decimal("0") or dec > Decimal("100"):
            raise ToolRefusal(
                "INVALID_ARGUMENT",
                "%s must be between 0.0 and 100.0; received %s." % (field, value),
                field,
            )
    except InvalidOperation:
        raise ToolRefusal(
            "INVALID_ARGUMENT",
            "%s must be a number between 0.0 and 100.0 with at most one decimal." % field,
            field,
        )
    return float(dec)


def _v_instant(value, field):
    if not isinstance(value, str):
        raise ToolRefusal(
            "INVALID_TIMESTAMP",
            "%s must be a timezone-aware ISO-8601 instant such as 2026-07-22T14:35:00Z; received %s."
            % (field, _describe(value)),
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ToolRefusal(
            "INVALID_TIMESTAMP",
            "%s must be a timezone-aware ISO-8601 instant such as 2026-07-22T14:35:00Z; received %r."
            % (field, value),
            field,
        )
    if parsed.tzinfo is None:
        raise ToolRefusal(
            "INVALID_TIMESTAMP",
            "%s must include a timezone offset, e.g. 2026-07-22T14:35:00Z." % field,
            field,
        )
    return parsed


def _v_date(value, field):
    if not isinstance(value, str):
        raise ToolRefusal(
            "INVALID_ARGUMENT",
            "%s must be a calendar date in YYYY-MM-DD form; received %s."
            % (field, _describe(value)),
            field,
        )
    text = value.strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        raise ToolRefusal(
            "INVALID_ARGUMENT",
            "%s must be a calendar date in YYYY-MM-DD form; received %r." % (field, value),
            field,
        )
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ToolRefusal(
            "INVALID_ARGUMENT",
            "%s is not a real calendar date; received %r." % (field, value),
            field,
        )


def _parse_instant_or_none(value):
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _inst_eq(left, right) -> bool:
    a = _parse_instant_or_none(left)
    b = _parse_instant_or_none(right)
    if a is None or b is None:
        return left == right
    return a == b


def _num_eq(left, right) -> bool:
    try:
        return Decimal(str(left)) == Decimal(str(right))
    except InvalidOperation:
        return left == right


# --------------------------------------------------------------------------- #
# Time zone: America/New_York calendar dates derived deterministically
# --------------------------------------------------------------------------- #


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _eastern_offset_hours(instant: datetime) -> int:
    utc = instant.astimezone(timezone.utc)
    start = datetime.combine(_nth_sunday(utc.year, 3, 2), time(7, 0), tzinfo=timezone.utc)
    end = datetime.combine(_nth_sunday(utc.year, 11, 1), time(6, 0), tzinfo=timezone.utc)
    return -4 if start <= utc < end else -5


def _eastern_date_of(instant_text):
    parsed = _parse_instant_or_none(instant_text)
    if parsed is None:
        return None
    utc = parsed.astimezone(timezone.utc)
    return (utc + timedelta(hours=_eastern_offset_hours(utc))).date()


# --------------------------------------------------------------------------- #
# State models
# --------------------------------------------------------------------------- #


class ReceivedCollectionRequestVersion(BaseModel):
    """One verbatim received Bellwood Grocers collection-request wire version."""

    record_key: str = Field(description="Local row key '<collection_request_id>#v<version>'.")
    collection_request_id: str = Field(description="Store collection-request business ID.")
    version: int = Field(ge=1, description="Wire version, starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately preceding version; null at version 1."
    )
    participant_id: str = Field(description="Program participant ID.")
    site_id: str = Field(description="Bellwood site ID.")
    requested_window_start: str = Field(description="Timezone-aware start instant of the window.")
    requested_window_end: str = Field(description="Timezone-aware end instant of the window.")
    container_type: ContainerTypeCode = Field(description="Container code from the container catalog.")
    container_count: int = Field(ge=1, description="Number of containers requested.")
    estimated_weight_lb: int = Field(ge=0, description="Estimated net pounds.")
    notes: Optional[str] = Field(default=None, description="Store remark; null when none.")
    request_status: RequestStatus = Field(description="REQUESTED, RESCHEDULED or CANCELLED.")
    received_at: str = Field(description="Local receipt instant; outside the wire.")
    is_current: bool = Field(default=True, description="True only for the highest received version.")


class RouteAssignment(BaseModel):
    """Local dispatch plan binding one current request version to route, truck and driver."""

    assignment_id: str = Field(description="Local plan ID minted by assign_route.")
    collection_request_id: str = Field(description="Request business ID.")
    collection_request_version: int = Field(ge=1, description="Exact received request version bound.")
    route_id: str = Field(description="Route reference ID.")
    truck_id: str = Field(description="Truck reference ID.")
    driver_id: str = Field(description="Driver reference ID.")
    assigned_at: str = Field(description="Instant the plan was created.")
    status: AssignmentStatus = Field(default="planned", description="planned, active, cancelled or completed.")
    cancelled_at: Optional[str] = Field(default=None, description="Cancellation instant; null unless cancelled.")
    cancellation_reason: Optional[str] = Field(default=None, description="Reason supplied to cancel_assignment.")
    is_stale: bool = Field(default=False, description="True when a later request version has arrived.")


class PickupCustody(BaseModel):
    """The hauler's truck-scale weighed and sealed pickup evidence, one row per version."""

    record_key: str = Field(description="Local row key '<pickup_id>#v<version>'.")
    pickup_id: str = Field(description="Local pickup ID minted by record_pickup.")
    version: int = Field(ge=1, description="Pickup version, starting at 1.")
    supersedes_version: Optional[int] = Field(default=None, description="Immediately preceding version.")
    assignment_id: str = Field(description="RouteAssignment that authorized the pickup.")
    collection_request_id: str = Field(description="Serviced request business ID.")
    collection_request_version: int = Field(ge=1, description="Exact request version serviced.")
    pickup_at: str = Field(description="Instant custody began.")
    containers_picked_up: int = Field(ge=1, description="Containers picked up.")
    gross_weight_lb: int = Field(ge=1, description="Truck-scale gross pounds.")
    tare_weight_lb: int = Field(ge=1, description="Truck tare pounds.")
    net_weight_lb: int = Field(ge=1, description="gross minus tare, integer pounds.")
    scale_id: str = Field(description="Truck-scale reference ID.")
    scale_ticket_no: str = Field(description="Scale ticket minted by record_pickup.")
    seal_no: str = Field(description="Physical seal number, unique across pickups.")
    truck_id: str = Field(description="Truck used.")
    driver_id: str = Field(description="Driver used.")
    hauler_contamination_pct: float = Field(description="Visual contamination estimate, 0.0-100.0.")
    released_by_name: str = Field(description="Hauler personnel releasing the load.")
    window_exception_reason: Optional[str] = Field(
        default=None, description="Local reason when pickup_at falls outside the requested window."
    )
    arrived_at: Optional[str] = Field(default=None, description="Local arrival instant at FAC-BCC-01.")
    is_current: bool = Field(default=True, description="True for the highest non-discarded version.")
    is_discarded: bool = Field(default=False, description="True when discard_pickup retired the custody.")
    created_at: str = Field(description="Instant this pickup version was recorded.")
    discarded_at: Optional[str] = Field(default=None, description="Instant discard_pickup ran; null otherwise.")


class ServiceConfirmationVersion(BaseModel):
    """Outbound versioned service-confirmation wire to Bellwood Grocers."""

    record_key: str = Field(description="Local row key '<service_confirmation_id>#v<version>'.")
    service_confirmation_id: str = Field(description="Business ID, stable across corrections.")
    version: int = Field(ge=1, description="Wire version, starting at 1.")
    supersedes_version: Optional[int] = Field(default=None, description="Immediately preceding version.")
    collection_request_id: str = Field(description="Serviced request business ID.")
    collection_request_version: int = Field(ge=1, description="Exact request version serviced.")
    site_id: str = Field(description="Bellwood site ID.")
    pickup_at: str = Field(description="Pickup instant mirrored from the current pickup.")
    containers_picked_up: int = Field(ge=1, description="Container count mirrored from the current pickup.")
    net_weight_lb: int = Field(ge=1, description="Truck-scale net pounds.")
    contamination_pct: float = Field(description="Hauler visual estimate mirrored from the current pickup.")
    destination_facility_id: str = Field(description="FAC-BCC-01.")
    intake_outcome: Optional[IntakeOutcome] = Field(default=None, description="Null until a decision applies.")
    intake_reason_code: Optional[IntakeReasonCode] = Field(
        default=None, description="Null for ACCEPTED or while no decision applies."
    )
    pickup_id: str = Field(description="Local link to the pickup that produced this wire.")
    is_current: bool = Field(default=True, description="True for the highest exported version.")


class LoadDeliveryVersion(BaseModel):
    """Outbound versioned load-delivery wire to Brushy Creek Compost Facility."""

    record_key: str = Field(description="Local row key '<delivery_id>#v<version>'.")
    delivery_id: str = Field(description="Business ID, stable across corrections.")
    version: int = Field(ge=1, description="Wire version, starting at 1.")
    supersedes_version: Optional[int] = Field(default=None, description="Immediately preceding version.")
    collection_request_id: str = Field(description="Serviced request business ID.")
    service_confirmation_id: str = Field(description="Service-confirmation business ID for the same pickup.")
    participant_id: str = Field(description="Program participant ID from the request version.")
    site_id: str = Field(description="Bellwood site ID from the request version.")
    facility_id: str = Field(description="FAC-BCC-01.")
    truck_id: str = Field(description="Truck ID from the current pickup.")
    scale_ticket_no: str = Field(description="Truck-scale ticket from the current pickup.")
    arrived_at: str = Field(description="Arrival instant at FAC-BCC-01.")
    net_weight_lb: int = Field(ge=1, description="Truck-scale net pounds from the current pickup.")
    container_count: int = Field(ge=1, description="Container count from the current pickup.")
    hauler_contamination_pct: float = Field(description="Hauler visual estimate from the current pickup.")
    pickup_id: str = Field(description="Local link to the pickup that produced this wire.")
    is_current: bool = Field(default=True, description="True for the highest exported version.")


class ReceivedIntakeDecisionVersion(BaseModel):
    """One verbatim received Brushy Creek Compost intake-decision wire version."""

    record_key: str = Field(description="Local row key '<intake_decision_id>#v<version>'.")
    intake_decision_id: str = Field(description="Facility decision business ID.")
    version: int = Field(ge=1, description="Wire version, starting at 1.")
    supersedes_version: Optional[int] = Field(default=None, description="Immediately preceding version.")
    delivery_id: str = Field(description="Load-delivery business ID acted on.")
    delivery_version: int = Field(ge=1, description="Exact received delivery version acted on.")
    facility_id: str = Field(description="FAC-BCC-01.")
    decided_at: str = Field(description="Facility decision instant.")
    intake_weight_lb: int = Field(ge=0, description="Facility platform-scale pounds.")
    contamination_pct: float = Field(description="Facility governing contamination measurement.")
    outcome: IntakeOutcome = Field(description="ACCEPTED, DOWNGRADED or REJECTED.")
    reason_code: Optional[IntakeReasonCode] = Field(
        default=None, description="Null for ACCEPTED; otherwise a fixed reason code."
    )
    batch_id: Optional[str] = Field(default=None, description="Assigned windrow; null when REJECTED.")
    received_at: str = Field(description="Local receipt instant; outside the wire.")
    is_current: bool = Field(default=True, description="True for the highest received version.")
    is_applied: bool = Field(default=False, description="True when it governs the current delivered load.")


class TonnageReportVersion(BaseModel):
    """Outbound versioned monthly per-site tonnage wire to GreenvilleOrganics."""

    record_key: str = Field(description="Local row key '<tonnage_report_id>#v<version>'.")
    tonnage_report_id: str = Field(description="Business ID TR-RRH-<site suffix>-YYYY-MM.")
    version: int = Field(ge=1, description="Wire version, starting at 1.")
    supersedes_version: Optional[int] = Field(default=None, description="Immediately preceding version.")
    hauler_id: str = Field(description="RRH-2026.")
    participant_id: str = Field(description="Participant owning the site.")
    site_id: str = Field(description="Bellwood site ID.")
    period_start: str = Field(description="First America/New_York calendar date of the program month.")
    period_end: str = Field(description="Last America/New_York calendar date of the program month.")
    delivered_weight_lb: int = Field(ge=0, description="Facility intake pounds admitted for composting.")
    rejected_weight_lb: int = Field(ge=0, description="Facility intake pounds on rejected loads.")
    delivery_count: int = Field(ge=0, description="Current delivered loads in the period, rejected included.")
    destination_facility_id: str = Field(description="FAC-BCC-01.")
    is_current: bool = Field(default=True, description="True for the highest exported version.")


class DispatchReference(BaseModel):
    """A local or shared lookup row; reference rows authorize nothing by themselves."""

    record_key: str = Field(description="Local row key '<reference_type>:<reference_id>'.")
    reference_type: ReferenceKind = Field(description="Reference kind.")
    reference_id: str = Field(description="Business or local reference ID.")
    display_name: str = Field(description="Human-readable name.")
    active: bool = Field(default=True, description="Whether a resource may be assigned.")
    participant_id: Optional[str] = Field(default=None, description="For SITE rows, the owning participant.")
    site_id: Optional[str] = Field(default=None, description="For ROUTE rows, the served site.")
    container_code: Optional[str] = Field(default=None, description="For CONTAINER_TYPE rows.")
    container_volume_gal: Optional[int] = Field(default=None, description="For CONTAINER_TYPE rows.")
    truck_tare_weight_lb: Optional[int] = Field(default=None, description="For TRUCK rows.")
    truck_payload_capacity_lb: Optional[int] = Field(default=None, description="For TRUCK rows.")
    driver_cdl_class: Optional[str] = Field(default=None, description="For DRIVER rows.")
    driver_organics_trained: Optional[bool] = Field(default=None, description="For DRIVER rows.")
    route_service_day: Optional[str] = Field(default=None, description="For ROUTE rows.")
    route_service_window: Optional[str] = Field(default=None, description="For ROUTE rows.")
    scale_ticket_prefix: Optional[str] = Field(default=None, description="For SCALE rows.")
    scale_tolerance_basis: Optional[str] = Field(default=None, description="For SCALE rows; reference text only.")
    period_start: Optional[str] = Field(default=None, description="For PROGRAM_PERIOD rows.")
    period_end: Optional[str] = Field(default=None, description="For PROGRAM_PERIOD rows.")
    due_date: Optional[str] = Field(default=None, description="For PROGRAM_PERIOD rows.")


# --------------------------------------------------------------------------- #
# Opening fixtures
# --------------------------------------------------------------------------- #


def _seed_references() -> Dict[str, DispatchReference]:
    rows = []

    def add(reference_type, reference_id, display_name, active=True, **extra):
        rows.append(
            DispatchReference(
                record_key="%s:%s" % (reference_type, reference_id),
                reference_type=reference_type,
                reference_id=reference_id,
                display_name=display_name,
                active=active,
                **extra,
            )
        )

    add("PARTICIPANT", "BG-0142", "Bellwood Grocers")
    add("CONTRACT", "RRH-2026", "City of Greenville organics hauling contract RRH-2026")
    add("SITE", "SITE-BG-0142", "Bellwood Haywood Road", participant_id="BG-0142")
    add("SITE", "SITE-BG-0207", "Bellwood Wade Hampton", participant_id="BG-0142")
    add("FACILITY", FACILITY_ID, "Brushy Creek Compost Facility")
    add(
        "TRUCK",
        "RRH-114",
        "ReedyRiver organics rear-loader 114",
        truck_tare_weight_lb=31240,
        truck_payload_capacity_lb=12000,
    )
    add(
        "TRUCK",
        "RRH-118",
        "ReedyRiver organics rear-loader 118",
        truck_tare_weight_lb=29880,
        truck_payload_capacity_lb=12000,
    )
    add(
        "TRUCK",
        "RRH-121",
        "ReedyRiver organics rear-loader 121",
        truck_tare_weight_lb=33010,
        truck_payload_capacity_lb=10500,
    )
    add("DRIVER", "DRV-208", "M. Alvarez", driver_cdl_class="CDL B", driver_organics_trained=True)
    add("DRIVER", "DRV-214", "R. Okafor", driver_cdl_class="CDL B", driver_organics_trained=False)
    add("DRIVER", "DRV-221", "T. Lindqvist", driver_cdl_class="CDL B", driver_organics_trained=False)
    add(
        "ROUTE",
        "RRH-R2",
        "Haywood Road (Tuesday A.M.)",
        site_id="SITE-BG-0142",
        route_service_day="Tuesday",
        route_service_window="A.M.",
    )
    add(
        "ROUTE",
        "RRH-R3",
        "Wade Hampton (Wednesday A.M.)",
        site_id="SITE-BG-0207",
        route_service_day="Wednesday",
        route_service_window="A.M.",
    )
    add("ROUTE", "RRH-R5", "Overflow / on-call", route_service_day=None, route_service_window=None)
    add(
        "SCALE",
        "RRH-SCALE-01",
        "ReedyRiver legal-for-trade vehicle scale",
        scale_ticket_prefix="WT-2026",
        scale_tolerance_basis="NIST HB44 vehicle-scale maintenance tolerance ~0.1-0.2% of test load",
    )
    add("CONTAINER_TYPE", "64G_TOTER", "64 gallon toter", container_code="64G_TOTER", container_volume_gal=64)
    add("CONTAINER_TYPE", "96G_TOTER", "96 gallon toter", container_code="96G_TOTER", container_volume_gal=96)
    add("CONTAINER_TYPE", "2YD_BIN", "2 cubic yard bin", container_code="2YD_BIN", container_volume_gal=403)
    periods = [
        ("PP-2026-07", "2026-07-01", "2026-07-31", "2026-08-14"),
        ("PP-2026-08", "2026-08-01", "2026-08-31", "2026-09-14"),
        ("PP-2026-09", "2026-09-01", "2026-09-30", "2026-10-14"),
        ("PP-2026-10", "2026-10-01", "2026-10-31", "2026-11-14"),
        ("PP-2026-11", "2026-11-01", "2026-11-30", "2026-12-14"),
        ("PP-2026-12", "2026-12-01", "2026-12-31", "2027-01-14"),
        ("PP-2027-01", "2027-01-01", "2027-01-31", "2027-02-14"),
        ("PP-2027-02", "2027-02-01", "2027-02-28", "2027-03-14"),
        ("PP-2027-03", "2027-03-01", "2027-03-31", "2027-04-14"),
        ("PP-2027-04", "2027-04-01", "2027-04-30", "2027-05-14"),
        ("PP-2027-05", "2027-05-01", "2027-05-31", "2027-06-14"),
        ("PP-2027-06", "2027-06-01", "2027-06-30", "2027-07-14"),
    ]
    for reference_id, start, end, due in periods:
        add(
            "PROGRAM_PERIOD",
            reference_id,
            "%s program month" % start[:7],
            period_start=start,
            period_end=end,
            due_date=due,
        )
    return {row.record_key: row for row in rows}


def _seed_collection_requests() -> Dict[str, ReceivedCollectionRequestVersion]:
    row = ReceivedCollectionRequestVersion(
        record_key="CR-2026-0031#v1",
        collection_request_id="CR-2026-0031",
        version=1,
        supersedes_version=None,
        participant_id="BG-0142",
        site_id="SITE-BG-0142",
        requested_window_start="2026-07-22T13:00:00Z",
        requested_window_end="2026-07-22T17:00:00Z",
        container_type="64G_TOTER",
        container_count=6,
        estimated_weight_lb=940,
        notes=None,
        request_status="REQUESTED",
        received_at="2026-07-20T12:40:00Z",
        is_current=True,
    )
    return {row.record_key: row}


class ReedyRiverHaulingState(BaseModel):
    """Complete local state of the ReedyRiver Hauling dispatch console."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Runtime-owned clock instant.")
    references: Dict[str, DispatchReference] = Field(
        default_factory=_seed_references, description="Lookup rows for dispatch and filing."
    )
    collection_requests: Dict[str, ReceivedCollectionRequestVersion] = Field(
        default_factory=_seed_collection_requests, description="Received collection-request versions."
    )
    route_assignments: Dict[str, RouteAssignment] = Field(
        default_factory=dict, description="Local dispatch plans."
    )
    pickups: Dict[str, PickupCustody] = Field(default_factory=dict, description="Pickup custody versions.")
    service_confirmations: Dict[str, ServiceConfirmationVersion] = Field(
        default_factory=dict, description="Exported service-confirmation versions."
    )
    load_deliveries: Dict[str, LoadDeliveryVersion] = Field(
        default_factory=dict, description="Exported load-delivery versions."
    )
    intake_decisions: Dict[str, ReceivedIntakeDecisionVersion] = Field(
        default_factory=dict, description="Received intake-decision versions."
    )
    tonnage_reports: Dict[str, TonnageReportVersion] = Field(
        default_factory=dict, description="Filed tonnage-report versions."
    )
    assignment_seq: int = Field(default=0, description="Last issued route-assignment number.")
    pickup_seq: int = Field(default=43, description="Last issued pickup number.")
    scale_ticket_seq: int = Field(default=450, description="Last issued scale-ticket number.")
    service_confirmation_seq: int = Field(default=117, description="Last issued service-confirmation number.")
    delivery_seq: int = Field(default=216, description="Last issued load-delivery number.")


DATABASE_SCHEMA = [
    ReceivedCollectionRequestVersion,
    RouteAssignment,
    PickupCustody,
    ServiceConfirmationVersion,
    LoadDeliveryVersion,
    ReceivedIntakeDecisionVersion,
    TonnageReportVersion,
    DispatchReference,
    ReedyRiverHaulingState,
]


AUTHORING_POLICY = {
    "seed": [
        "/references",
        "/collection_requests",
        "/intake_decisions",
        "/route_assignments",
        "/pickups",
        "/service_confirmations",
        "/load_deliveries",
        "/tonnage_reports",
    ],
    "advance": [
        "/collection_requests",
        "/intake_decisions",
    ],
    "protected": [],
    "collections": {
        "/references": {"key": "record_key"},
        "/collection_requests": {"key": "record_key"},
        "/intake_decisions": {"key": "record_key"},
        "/route_assignments": {"key": "assignment_id"},
        "/pickups": {"key": "record_key"},
        "/service_confirmations": {"key": "record_key"},
        "/load_deliveries": {"key": "record_key"},
        "/tonnage_reports": {"key": "record_key"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants an authored world must satisfy before it is installed."""

    references = after.get("references") or {}

    def rows_of(reference_type):
        out = {}
        for row in references.values():
            if row.get("reference_type") == reference_type:
                out[row.get("reference_id")] = row
        return out

    sites = rows_of("SITE")

    chains = (
        ("collection_requests", "collection_request_id", "collection request"),
        ("pickups", "pickup_id", "pickup"),
        ("service_confirmations", "service_confirmation_id", "service confirmation"),
        ("load_deliveries", "delivery_id", "load delivery"),
        ("intake_decisions", "intake_decision_id", "intake decision"),
        ("tonnage_reports", "tonnage_report_id", "tonnage report"),
    )
    for collection_field, id_field, label in chains:
        groups = {}
        for row in (after.get(collection_field) or {}).values():
            groups.setdefault(row.get(id_field), []).append(row)
        for business_id, rows in groups.items():
            rows.sort(key=lambda row: row.get("version") or 0)
            expected = 1
            for row in rows:
                if row.get("version") != expected:
                    raise ValueError(
                        "%s %s has version %s but the next acceptable version is %d; versions must run 1..n without gaps."
                        % (label, business_id, row.get("version"), expected)
                    )
                want = None if row.get("version") == 1 else row.get("version") - 1
                if row.get("supersedes_version") != want:
                    raise ValueError(
                        "%s %s version %s must carry supersedes_version %s; received %s."
                        % (label, business_id, row.get("version"), want, row.get("supersedes_version"))
                    )
                expected += 1

    request_keys = set()
    for row in (after.get("collection_requests") or {}).values():
        request_keys.add((row.get("collection_request_id"), row.get("version")))

    assignments = after.get("route_assignments") or {}
    assignment_ids = set()
    for row in assignments.values():
        assignment_ids.add(row.get("assignment_id"))
        bound = (row.get("collection_request_id"), row.get("collection_request_version"))
        if bound not in request_keys:
            raise ValueError(
                "route assignment %s binds collection request %s version %s, which is not stored; seed that received request version first."
                % (row.get("assignment_id"), bound[0], bound[1])
            )

    pickups = after.get("pickups") or {}
    pickup_ids = set()
    for row in pickups.values():
        pickup_ids.add(row.get("pickup_id"))
        if row.get("assignment_id") not in assignment_ids:
            raise ValueError(
                "pickup %s version %s references route assignment %s, which is not stored; add that assignment row first."
                % (row.get("pickup_id"), row.get("version"), row.get("assignment_id"))
            )

    confirmation_ids = set()
    for row in (after.get("service_confirmations") or {}).values():
        confirmation_ids.add(row.get("service_confirmation_id"))
        if row.get("pickup_id") not in pickup_ids:
            raise ValueError(
                "service confirmation %s version %s references pickup %s, which is not stored; add that pickup row first."
                % (row.get("service_confirmation_id"), row.get("version"), row.get("pickup_id"))
            )

    delivery_ids = set()
    for row in (after.get("load_deliveries") or {}).values():
        delivery_ids.add(row.get("delivery_id"))
        if row.get("pickup_id") not in pickup_ids:
            raise ValueError(
                "load delivery %s version %s references pickup %s, which is not stored; add that pickup row first."
                % (row.get("delivery_id"), row.get("version"), row.get("pickup_id"))
            )
        if row.get("service_confirmation_id") not in confirmation_ids:
            raise ValueError(
                "load delivery %s version %s references service confirmation %s, which is not stored; export the confirmation first."
                % (row.get("delivery_id"), row.get("version"), row.get("service_confirmation_id"))
            )

    for row in (after.get("intake_decisions") or {}).values():
        if row.get("facility_id") != FACILITY_ID:
            raise ValueError(
                "intake decision %s version %s names facility %s; the only accepted facility is %s."
                % (row.get("intake_decision_id"), row.get("version"), row.get("facility_id"), FACILITY_ID)
            )
        if row.get("delivery_id") not in delivery_ids:
            raise ValueError(
                "intake decision %s version %s names delivery %s, which is not stored; export that load delivery first."
                % (row.get("intake_decision_id"), row.get("version"), row.get("delivery_id"))
            )

    for row in (after.get("tonnage_reports") or {}).values():
        site = sites.get(row.get("site_id"))
        if site is None:
            raise ValueError(
                "tonnage report %s version %s names site %s, which is not a SITE reference row; seed that site row first."
                % (row.get("tonnage_report_id"), row.get("version"), row.get("site_id"))
            )
        if site.get("participant_id") != row.get("participant_id"):
            raise ValueError(
                "tonnage report %s version %s reports participant %s but site %s belongs to participant %s."
                % (
                    row.get("tonnage_report_id"),
                    row.get("version"),
                    row.get("participant_id"),
                    row.get("site_id"),
                    site.get("participant_id"),
                )
            )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #


class ReedyRiverHauling:
    """Dispatch and custody console for ReedyRiver Hauling under city contract RRH-2026."""

    def __init__(self, config: dict):
        self.config = ReedyRiverHaulingState(**config)

    # ------------------------------------------------------------------ #
    # internal helpers
    # ------------------------------------------------------------------ #

    def _fail(self, code, message, field=None):
        raise ToolRefusal(code, message, field)

    def _now(self):
        return self.config.current_time

    def _now_dt(self):
        parsed = _parse_instant_or_none(self.config.current_time)
        if parsed is None:
            raise ToolRefusal("CONFIGURATION_ERROR", "current_time is not a valid instant.")
        return parsed

    def _refs_of_type(self, reference_type):
        return sorted(
            [row for row in self.config.references.values() if row.reference_type == reference_type],
            key=lambda row: row.reference_id,
        )

    def _ref(self, reference_type, reference_id):
        return self.config.references.get("%s:%s" % (reference_type, reference_id))

    def _requests_of(self, collection_request_id):
        return sorted(
            [
                row
                for row in self.config.collection_requests.values()
                if row.collection_request_id == collection_request_id
            ],
            key=lambda row: row.version,
        )

    def _request_version(self, collection_request_id, version):
        for row in self._requests_of(collection_request_id):
            if row.version == version:
                return row
        return None

    def _current_requests(self):
        out = {}
        for row in self.config.collection_requests.values():
            current = out.get(row.collection_request_id)
            if current is None or row.version > current.version:
                out[row.collection_request_id] = row
        return out

    def _current_pickups(self):
        out = {}
        for row in self.config.pickups.values():
            if row.is_discarded:
                continue
            current = out.get(row.pickup_id)
            if current is None or row.version > current.version:
                out[row.pickup_id] = row
        return out

    def _current_by(self, rows, id_field):
        out = {}
        for row in rows:
            key = getattr(row, id_field)
            current = out.get(key)
            if current is None or row.version > current.version:
                out[key] = row
        return out

    def _current_confirmations(self):
        return self._current_by(self.config.service_confirmations.values(), "service_confirmation_id")

    def _current_deliveries(self):
        return self._current_by(self.config.load_deliveries.values(), "delivery_id")

    def _current_decisions(self):
        return self._current_by(self.config.intake_decisions.values(), "intake_decision_id")

    def _current_tonnage(self):
        return self._current_by(self.config.tonnage_reports.values(), "tonnage_report_id")

    def _flag(self, row, currents, id_field):
        current = currents.get(getattr(row, id_field))
        return current is not None and current.record_key == row.record_key

    def _pickups_of_request(self, collection_request_id):
        return sorted(
            [
                row
                for row in self.config.pickups.values()
                if row.collection_request_id == collection_request_id
            ],
            key=lambda row: (row.pickup_id, row.version),
        )

    def _assignments_of_request(self, collection_request_id):
        return sorted(
            [
                row
                for row in self.config.route_assignments.values()
                if row.collection_request_id == collection_request_id
            ],
            key=lambda row: row.assignment_id,
        )

    def _confirmation_for_pickup(self, pickup_id):
        rows = [row for row in self.config.service_confirmations.values() if row.pickup_id == pickup_id]
        if not rows:
            return None
        return sorted(rows, key=lambda row: (row.service_confirmation_id, row.version))[-1]

    def _delivery_for_pickup(self, pickup_id):
        rows = [row for row in self.config.load_deliveries.values() if row.pickup_id == pickup_id]
        if not rows:
            return None
        return sorted(rows, key=lambda row: (row.delivery_id, row.version))[-1]

    def _delivery_matches_pickup(self, delivery, pickup):
        if pickup is None:
            return False
        return (
            delivery.pickup_id == pickup.pickup_id
            and delivery.net_weight_lb == pickup.net_weight_lb
            and delivery.container_count == pickup.containers_picked_up
            and _num_eq(delivery.hauler_contamination_pct, pickup.hauler_contamination_pct)
            and _inst_eq(delivery.arrived_at, pickup.arrived_at)
            and delivery.truck_id == pickup.truck_id
            and delivery.scale_ticket_no == pickup.scale_ticket_no
        )

    def _applicable_decision(self, delivery):
        if delivery is None:
            return None
        pickup = self._current_pickups().get(delivery.pickup_id)
        if pickup is None or not self._delivery_matches_pickup(delivery, pickup):
            return None
        candidates = [
            row
            for row in self._current_decisions().values()
            if row.delivery_id == delivery.delivery_id and row.delivery_version == delivery.version
        ]
        if not candidates:
            return None
        candidates.sort(
            key=lambda row: (
                _parse_instant_or_none(row.received_at) or self._now_dt(),
                row.intake_decision_id,
                row.version,
            )
        )
        return candidates[-1]

    def _assignment_window(self, assignment):
        request = self._request_version(
            assignment.collection_request_id, assignment.collection_request_version
        )
        if request is None:
            return None
        start = _parse_instant_or_none(request.requested_window_start)
        end = _parse_instant_or_none(request.requested_window_end)
        if start is None or end is None:
            return None
        return (start, end)

    def _resource_conflict(self, window, truck_id, driver_id, ignore_assignment_ids):
        for other in self.config.route_assignments.values():
            if other.assignment_id in ignore_assignment_ids:
                continue
            if other.status not in ("planned", "active"):
                continue
            other_window = self._assignment_window(other)
            if other_window is None:
                continue
            if not (window[0] < other_window[1] and other_window[0] < window[1]):
                continue
            if other.truck_id == truck_id:
                return "truck %s is already committed to assignment %s in an overlapping service window" % (
                    truck_id,
                    other.assignment_id,
                )
            if other.driver_id == driver_id:
                return "driver %s is already committed to assignment %s in an overlapping service window" % (
                    driver_id,
                    other.assignment_id,
                )
        return None

    def _next_assignment_id(self):
        while True:
            self.config.assignment_seq += 1
            candidate = "AS-2026-%04d" % self.config.assignment_seq
            if candidate not in self.config.route_assignments:
                return candidate

    def _next_pickup_id(self):
        taken = {row.pickup_id for row in self.config.pickups.values()}
        while True:
            self.config.pickup_seq += 1
            candidate = "PU-2026-%04d" % self.config.pickup_seq
            if candidate not in taken:
                return candidate

    def _next_scale_ticket(self, prefix):
        taken = {row.scale_ticket_no for row in self.config.pickups.values()}
        while True:
            self.config.scale_ticket_seq += 1
            candidate = "%s-%04d" % (prefix, self.config.scale_ticket_seq)
            if candidate not in taken:
                return candidate

    def _next_confirmation_id(self):
        taken = {row.service_confirmation_id for row in self.config.service_confirmations.values()}
        while True:
            self.config.service_confirmation_seq += 1
            candidate = "SC-2026-%04d" % self.config.service_confirmation_seq
            if candidate not in taken:
                return candidate

    def _next_delivery_id(self):
        taken = {row.delivery_id for row in self.config.load_deliveries.values()}
        while True:
            self.config.delivery_seq += 1
            candidate = "LDL-2026-%04d" % self.config.delivery_seq
            if candidate not in taken:
                return candidate

    def _refresh_flags(self):
        cfg = self.config
        current_requests = self._current_requests()
        for row in cfg.collection_requests.values():
            row.is_current = self._flag(row, current_requests, "collection_request_id")
        for row in cfg.route_assignments.values():
            current = current_requests.get(row.collection_request_id)
            row.is_stale = bool(
                current is not None
                and current.version != row.collection_request_version
                and row.status in ("planned", "active")
            )
        current_pickups = self._current_pickups()
        for row in cfg.pickups.values():
            row.is_current = self._flag(row, current_pickups, "pickup_id")
        current_confirmations = self._current_confirmations()
        for row in cfg.service_confirmations.values():
            row.is_current = self._flag(row, current_confirmations, "service_confirmation_id")
        current_deliveries = self._current_deliveries()
        for row in cfg.load_deliveries.values():
            row.is_current = self._flag(row, current_deliveries, "delivery_id")
        current_decisions = self._current_decisions()
        for row in cfg.intake_decisions.values():
            row.is_current = self._flag(row, current_decisions, "intake_decision_id")
            row.is_applied = False
        for delivery in current_deliveries.values():
            applied = self._applicable_decision(delivery)
            if applied is not None:
                applied.is_applied = True
        current_tonnage = self._current_tonnage()
        for row in cfg.tonnage_reports.values():
            row.is_current = self._flag(row, current_tonnage, "tonnage_report_id")

    # ------------------------------------------------------------------ #
    # serializers
    # ------------------------------------------------------------------ #

    def _wire_request(self, row):
        return {
            "collection_request_id": row.collection_request_id,
            "version": row.version,
            "supersedes_version": row.supersedes_version,
            "participant_id": row.participant_id,
            "site_id": row.site_id,
            "requested_window_start": row.requested_window_start,
            "requested_window_end": row.requested_window_end,
            "container_type": row.container_type,
            "container_count": row.container_count,
            "estimated_weight_lb": row.estimated_weight_lb,
            "notes": row.notes,
            "request_status": row.request_status,
        }

    def _ser_request(self, row, is_current):
        out = self._wire_request(row)
        out["received_at"] = row.received_at
        out["is_current"] = is_current
        return out

    def _ser_assignment(self, row, is_stale):
        return {
            "assignment_id": row.assignment_id,
            "collection_request_id": row.collection_request_id,
            "collection_request_version": row.collection_request_version,
            "route_id": row.route_id,
            "truck_id": row.truck_id,
            "driver_id": row.driver_id,
            "assigned_at": row.assigned_at,
            "status": row.status,
            "cancelled_at": row.cancelled_at,
            "cancellation_reason": row.cancellation_reason,
            "is_stale": is_stale,
        }

    def _ser_pickup(self, row, is_current):
        return {
            "pickup_id": row.pickup_id,
            "version": row.version,
            "supersedes_version": row.supersedes_version,
            "assignment_id": row.assignment_id,
            "collection_request_id": row.collection_request_id,
            "collection_request_version": row.collection_request_version,
            "pickup_at": row.pickup_at,
            "containers_picked_up": row.containers_picked_up,
            "gross_weight_lb": row.gross_weight_lb,
            "tare_weight_lb": row.tare_weight_lb,
            "net_weight_lb": row.net_weight_lb,
            "scale_id": row.scale_id,
            "scale_ticket_no": row.scale_ticket_no,
            "seal_no": row.seal_no,
            "truck_id": row.truck_id,
            "driver_id": row.driver_id,
            "hauler_contamination_pct": row.hauler_contamination_pct,
            "released_by_name": row.released_by_name,
            "window_exception_reason": row.window_exception_reason,
            "arrived_at": row.arrived_at,
            "is_current": is_current,
            "is_discarded": row.is_discarded,
            "created_at": row.created_at,
            "discarded_at": row.discarded_at,
        }

    def _wire_confirmation(self, row):
        return {
            "service_confirmation_id": row.service_confirmation_id,
            "version": row.version,
            "supersedes_version": row.supersedes_version,
            "collection_request_id": row.collection_request_id,
            "collection_request_version": row.collection_request_version,
            "site_id": row.site_id,
            "pickup_at": row.pickup_at,
            "containers_picked_up": row.containers_picked_up,
            "net_weight_lb": row.net_weight_lb,
            "contamination_pct": row.contamination_pct,
            "destination_facility_id": row.destination_facility_id,
            "intake_outcome": row.intake_outcome,
            "intake_reason_code": row.intake_reason_code,
        }

    def _ser_confirmation(self, row, is_current):
        out = self._wire_confirmation(row)
        out["pickup_id"] = row.pickup_id
        out["is_current"] = is_current
        return out

    def _wire_delivery(self, row):
        return {
            "delivery_id": row.delivery_id,
            "version": row.version,
            "supersedes_version": row.supersedes_version,
            "collection_request_id": row.collection_request_id,
            "service_confirmation_id": row.service_confirmation_id,
            "participant_id": row.participant_id,
            "site_id": row.site_id,
            "facility_id": row.facility_id,
            "truck_id": row.truck_id,
            "scale_ticket_no": row.scale_ticket_no,
            "arrived_at": row.arrived_at,
            "net_weight_lb": row.net_weight_lb,
            "container_count": row.container_count,
            "hauler_contamination_pct": row.hauler_contamination_pct,
        }

    def _ser_delivery(self, row, is_current):
        out = self._wire_delivery(row)
        out["pickup_id"] = row.pickup_id
        out["is_current"] = is_current
        return out

    def _wire_decision(self, row):
        return {
            "intake_decision_id": row.intake_decision_id,
            "version": row.version,
            "supersedes_version": row.supersedes_version,
            "delivery_id": row.delivery_id,
            "delivery_version": row.delivery_version,
            "facility_id": row.facility_id,
            "decided_at": row.decided_at,
            "intake_weight_lb": row.intake_weight_lb,
            "contamination_pct": row.contamination_pct,
            "outcome": row.outcome,
            "reason_code": row.reason_code,
            "batch_id": row.batch_id,
        }

    def _ser_decision(self, row, is_current, is_applied):
        out = self._wire_decision(row)
        out["received_at"] = row.received_at
        out["is_current"] = is_current
        out["is_applied"] = is_applied
        return out

    def _wire_tonnage(self, row):
        return {
            "tonnage_report_id": row.tonnage_report_id,
            "version": row.version,
            "supersedes_version": row.supersedes_version,
            "hauler_id": row.hauler_id,
            "participant_id": row.participant_id,
            "site_id": row.site_id,
            "period_start": row.period_start,
            "period_end": row.period_end,
            "delivered_weight_lb": row.delivered_weight_lb,
            "rejected_weight_lb": row.rejected_weight_lb,
            "delivery_count": row.delivery_count,
            "destination_facility_id": row.destination_facility_id,
        }

    def _ser_tonnage(self, row, is_current):
        out = self._wire_tonnage(row)
        out["is_current"] = is_current
        return out

    def _ser_reference(self, row):
        return {
            "reference_type": row.reference_type,
            "reference_id": row.reference_id,
            "display_name": row.display_name,
            "active": row.active,
            "participant_id": row.participant_id,
            "site_id": row.site_id,
            "container_code": row.container_code,
            "container_volume_gal": row.container_volume_gal,
            "truck_tare_weight_lb": row.truck_tare_weight_lb,
            "truck_payload_capacity_lb": row.truck_payload_capacity_lb,
            "driver_cdl_class": row.driver_cdl_class,
            "driver_organics_trained": row.driver_organics_trained,
            "route_service_day": row.route_service_day,
            "route_service_window": row.route_service_window,
            "scale_ticket_prefix": row.scale_ticket_prefix,
            "scale_tolerance_basis": row.scale_tolerance_basis,
            "period_start": row.period_start,
            "period_end": row.period_end,
            "due_date": row.due_date,
        }

    # ------------------------------------------------------------------ #
    # tonnage computation
    # ------------------------------------------------------------------ #

    def _period_row(self, start_iso, end_iso):
        for row in self._refs_of_type("PROGRAM_PERIOD"):
            if row.period_start == start_iso and row.period_end == end_iso:
                return row
        return None

    def _tonnage_id(self, site_id, period_start_iso):
        suffix = site_id[5:] if site_id.startswith("SITE-") else site_id
        suffix = suffix.replace("-", "")
        return "TR-RRH-%s-%s" % (suffix, period_start_iso[:7])

    def _tonnage_blockers(self, site_id, period_start_iso, period_end_iso, start_d, end_d):
        blockers = []
        period = self._period_row(period_start_iso, period_end_iso)
        if period is None:
            blockers.append({"code": "PERIOD_NOT_A_PROGRAM_MONTH", "delivery_id": None})
        today = _eastern_date_of(self.config.current_time)
        if today is None:
            raise ToolRefusal("CONFIGURATION_ERROR", "current_time is not a valid instant.")
        if period is not None and not end_d < today:
            blockers.append({"code": "PERIOD_NOT_CLOSED", "delivery_id": None})

        deliveries = []
        for row in self._current_deliveries().values():
            if row.site_id != site_id or row.arrived_at is None:
                continue
            local_date = _eastern_date_of(row.arrived_at)
            if local_date is None:
                continue
            if start_d <= local_date <= end_d:
                deliveries.append(row)
        deliveries.sort(key=lambda row: (row.delivery_id, row.version))

        delivered = 0
        rejected = 0
        for row in deliveries:
            decision = self._applicable_decision(row)
            if decision is None:
                blockers.append({"code": "MISSING_INTAKE_DECISION", "delivery_id": row.delivery_id})
                continue
            if decision.outcome == "REJECTED":
                rejected += decision.intake_weight_lb
            else:
                delivered += decision.intake_weight_lb
        if not deliveries:
            blockers.append({"code": "NO_DELIVERIES", "delivery_id": None})
        return deliveries, delivered, rejected, blockers

    # ------------------------------------------------------------------ #
    # inbound wires
    # ------------------------------------------------------------------ #

    @tool
    def import_collection_request(
        self,
        collection_request_id: str,
        version: int,
        supersedes_version: Optional[int],
        participant_id: str,
        site_id: str,
        requested_window_start: DateTimeStr,
        requested_window_end: DateTimeStr,
        container_type: ContainerTypeCode,
        container_count: int,
        estimated_weight_lb: int,
        notes: Optional[str],
        request_status: RequestStatus,
    ):
        """Import one Bellwood Grocers collection-request wire version verbatim.

        Stores the flat wire exactly as received, makes it the current version of that
        collection_request_id, and marks any older non-cancelled assignment stale. An exact
        duplicate and a conflicting same-version resend are refused atomically.

        Args:
            collection_request_id: Store collection-request business ID, e.g. CR-2026-0031.
            version: Wire version, an integer starting at 1 and incrementing by 1 per correction.
            supersedes_version: Null at version 1; otherwise exactly the preceding version number.
            participant_id: Program participant ID, e.g. BG-0142; unchanged within a correction.
            site_id: Bellwood site ID that exists in list_reference_data SITE rows.
            requested_window_start: Timezone-aware requested window start instant.
            requested_window_end: Timezone-aware requested window end instant, after the start.
            container_type: Container code from the catalog: 64G_TOTER, 96G_TOTER or 2YD_BIN.
            container_count: Positive integer number of containers requested.
            estimated_weight_lb: Estimated net pounds, integer 0 or more.
            notes: Store remark string or null when no remark applies.
            request_status: REQUESTED, RESCHEDULED or CANCELLED.

        Returns:
            The stored flat collection-request wire, or an error object with code
            DUPLICATE_IMPORT, CONFLICTING_VERSION, VERSION_GAP or IDENTITY_CHANGED.
        """
        try:
            crid = _v_str(collection_request_id, "collection_request_id")
            ver = _v_int(version, "version", minimum=1)
            sup = _v_opt_int(supersedes_version, "supersedes_version", minimum=1)
            pid = _v_str(participant_id, "participant_id")
            sid = _v_str(site_id, "site_id")
            start_dt = _v_instant(requested_window_start, "requested_window_start")
            end_dt = _v_instant(requested_window_end, "requested_window_end")
            if end_dt <= start_dt:
                self._fail(
                    "INVALID_ARGUMENT",
                    "requested_window_end (%s) must be after requested_window_start (%s)."
                    % (requested_window_end, requested_window_start),
                    "requested_window_end",
                )
            ctype = _v_str(container_type, "container_type")
            if ctype not in CONTAINER_CODES:
                self._fail(
                    "UNKNOWN_CONTAINER_TYPE",
                    "container_type %r is not in the container catalog; use one of %s."
                    % (ctype, ", ".join(CONTAINER_CODES)),
                    "container_type",
                )
            count = _v_int(container_count, "container_count", minimum=1)
            estimate = _v_int(estimated_weight_lb, "estimated_weight_lb", minimum=0)
            note_text = _v_opt_str(notes, "notes")
            status = _v_str(request_status, "request_status")
            if status not in REQUEST_STATUSES:
                self._fail(
                    "INVALID_ARGUMENT",
                    "request_status %r is not supported; use one of %s."
                    % (status, ", ".join(REQUEST_STATUSES)),
                    "request_status",
                )

            existing = self._requests_of(crid)
            latest = existing[-1] if existing else None
            if latest is not None:
                same_version = [row for row in existing if row.version == ver]
                if same_version:
                    row = same_version[0]
                    identical = (
                        row.supersedes_version == sup
                        and row.participant_id == pid
                        and row.site_id == sid
                        and _inst_eq(row.requested_window_start, requested_window_start)
                        and _inst_eq(row.requested_window_end, requested_window_end)
                        and row.container_type == ctype
                        and row.container_count == count
                        and row.estimated_weight_lb == estimate
                        and row.notes == note_text
                        and row.request_status == status
                    )
                    if identical:
                        self._fail(
                            "DUPLICATE_IMPORT",
                            "Collection request %s version %d has already been received with identical values; nothing was written."
                            % (crid, ver),
                            "version",
                        )
                    self._fail(
                        "CONFLICTING_VERSION",
                        "Collection request %s version %d is already stored with different values; a correction must be sent as version %d with supersedes_version %d."
                        % (crid, ver, latest.version + 1, latest.version),
                        "version",
                    )
                if ver != latest.version + 1 or sup != latest.version:
                    self._fail(
                        "VERSION_GAP",
                        "Collection request %s has version %d stored; the next acceptable version is %d with supersedes_version %d (received version %d with supersedes_version %s)."
                        % (crid, latest.version, latest.version + 1, latest.version, ver, sup),
                        "version",
                    )
                if pid != latest.participant_id or sid != latest.site_id:
                    self._fail(
                        "IDENTITY_CHANGED",
                        "Collection request %s version %d keeps participant %s and site %s; received participant %s and site %s."
                        % (crid, ver, latest.participant_id, latest.site_id, pid, sid),
                        "site_id",
                    )
            else:
                if ver != 1 or sup is not None:
                    self._fail(
                        "VERSION_GAP",
                        "Collection request %s has no stored version; version 1 with supersedes_version null is required (received version %d with supersedes_version %s)."
                        % (crid, ver, sup),
                        "version",
                    )

            site_row = self._ref("SITE", sid)
            if site_row is None:
                self._fail(
                    "UNKNOWN_SITE",
                    "site_id %r is not a SITE reference row; use one returned by list_reference_data." % sid,
                    "site_id",
                )
            if site_row.participant_id is not None and site_row.participant_id != pid:
                self._fail(
                    "PARTICIPANT_SITE_MISMATCH",
                    "site %s belongs to participant %s, not %s."
                    % (sid, site_row.participant_id, pid),
                    "participant_id",
                )

            row = ReceivedCollectionRequestVersion(
                record_key="%s#v%d" % (crid, ver),
                collection_request_id=crid,
                version=ver,
                supersedes_version=sup,
                participant_id=pid,
                site_id=sid,
                requested_window_start=requested_window_start,
                requested_window_end=requested_window_end,
                container_type=ctype,
                container_count=count,
                estimated_weight_lb=estimate,
                notes=note_text,
                request_status=status,
                received_at=self._now(),
                is_current=True,
            )
            self.config.collection_requests[row.record_key] = row
            self._refresh_flags()
            return self._wire_request(row)
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {"error": {"code": "INVALID_ARGUMENT", "message": str(exc)}}

    @tool
    def import_intake_decision(
        self,
        intake_decision_id: str,
        version: int,
        supersedes_version: Optional[int],
        delivery_id: str,
        delivery_version: int,
        facility_id: str,
        decided_at: DateTimeStr,
        intake_weight_lb: int,
        contamination_pct: float,
        outcome: IntakeOutcome,
        reason_code: Optional[IntakeReasonCode],
        batch_id: Optional[str],
    ):
        """Receive one Brushy Creek Compost intake-decision wire version verbatim.

        Every version is retained; the highest version of the ID is current. The version is
        marked applied only when it names the current load-delivery version and that delivery
        still matches the current pickup. Importing does not re-export the store confirmation.

        Args:
            intake_decision_id: Facility decision business ID, e.g. ID-2026-0188.
            version: Wire version, an integer starting at 1.
            supersedes_version: Null at version 1; otherwise exactly the preceding version number.
            delivery_id: Load-delivery business ID this decision acts on.
            delivery_version: Exact exported delivery version acted on.
            facility_id: Must be FAC-BCC-01.
            decided_at: Zone-aware facility decision instant, not before the delivery arrived_at.
            intake_weight_lb: Facility platform-scale pounds; governs intake and tonnage.
            contamination_pct: Facility governing contamination percentage, 0.0-100.0 one decimal.
            outcome: ACCEPTED, DOWNGRADED or REJECTED.
            reason_code: Null for ACCEPTED; otherwise CONTAMINATION_OVER_LIMIT, PROHIBITED_MATERIAL, OVER_CAPACITY or WEIGHT_OUT_OF_TOLERANCE.
            batch_id: Assigned windrow, required unless the outcome is REJECTED.

        Returns:
            The stored flat intake-decision wire, or an error object with code
            DUPLICATE_IMPORT, CONFLICTING_VERSION, VERSION_GAP, UNKNOWN_DELIVERY,
            UNKNOWN_DELIVERY_VERSION, FACILITY_MISMATCH, DECISION_ORDER or DECISION_INVALID.
        """
        try:
            did = _v_str(intake_decision_id, "intake_decision_id")
            ver = _v_int(version, "version", minimum=1)
            sup = _v_opt_int(supersedes_version, "supersedes_version", minimum=1)
            deliv_id = _v_str(delivery_id, "delivery_id")
            deliv_ver = _v_int(delivery_version, "delivery_version", minimum=1)
            fac = _v_str(facility_id, "facility_id")
            decided = _v_instant(decided_at, "decided_at")
            weight = _v_int(intake_weight_lb, "intake_weight_lb", minimum=0)
            contam = _v_pct(contamination_pct, "contamination_pct")
            result = _v_str(outcome, "outcome")
            reason = _v_opt_str(reason_code, "reason_code")
            batch = _v_opt_str(batch_id, "batch_id")

            if fac != FACILITY_ID:
                self._fail(
                    "FACILITY_MISMATCH",
                    "facility_id %r is not the destination facility; only %s is accepted." % (fac, FACILITY_ID),
                    "facility_id",
                )
            if result not in INTAKE_OUTCOMES:
                self._fail(
                    "DECISION_INVALID",
                    "outcome %r is not supported; use one of %s." % (result, ", ".join(INTAKE_OUTCOMES)),
                    "outcome",
                )
            if result == "ACCEPTED":
                if reason is not None:
                    self._fail(
                        "DECISION_INVALID",
                        "reason_code must be null for outcome ACCEPTED; received %r." % reason,
                        "reason_code",
                    )
            else:
                if reason is None:
                    self._fail(
                        "DECISION_INVALID",
                        "reason_code is required for outcome %s; use one of %s."
                        % (result, ", ".join(INTAKE_REASON_CODES)),
                        "reason_code",
                    )
                if reason not in INTAKE_REASON_CODES:
                    self._fail(
                        "DECISION_INVALID",
                        "reason_code %r is not supported; use one of %s."
                        % (reason, ", ".join(INTAKE_REASON_CODES)),
                        "reason_code",
                    )
            if result == "REJECTED":
                if batch is not None:
                    self._fail(
                        "DECISION_INVALID",
                        "batch_id must be null when outcome is REJECTED; received %r." % batch,
                        "batch_id",
                    )
            elif batch is None or batch == "":
                self._fail(
                    "DECISION_INVALID",
                    "batch_id is required when outcome is %s (null only for REJECTED)." % result,
                    "batch_id",
                )

            deliveries = [
                row for row in self.config.load_deliveries.values() if row.delivery_id == deliv_id
            ]
            if not deliveries:
                self._fail(
                    "UNKNOWN_DELIVERY",
                    "delivery_id %r has not been exported; call export_load_delivery first." % deliv_id,
                    "delivery_id",
                )
            named = [row for row in deliveries if row.version == deliv_ver]
            if not named:
                available = ", ".join(str(row.version) for row in sorted(deliveries, key=lambda r: r.version))
                self._fail(
                    "UNKNOWN_DELIVERY_VERSION",
                    "delivery %s has exported versions %s; version %d has not been received."
                    % (deliv_id, available, deliv_ver),
                    "delivery_version",
                )
            delivered = named[0]
            arrived = _parse_instant_or_none(delivered.arrived_at)
            if arrived is not None and decided < arrived:
                self._fail(
                    "DECISION_ORDER",
                    "decided_at %s precedes the arrival of delivery %s version %d at %s."
                    % (decided_at, deliv_id, deliv_ver, delivered.arrived_at),
                    "decided_at",
                )

            existing = sorted(
                [row for row in self.config.intake_decisions.values() if row.intake_decision_id == did],
                key=lambda row: row.version,
            )
            latest = existing[-1] if existing else None
            if latest is not None:
                same_version = [row for row in existing if row.version == ver]
                if same_version:
                    row = same_version[0]
                    identical = (
                        row.supersedes_version == sup
                        and row.delivery_id == deliv_id
                        and row.delivery_version == deliv_ver
                        and row.facility_id == fac
                        and _inst_eq(row.decided_at, decided_at)
                        and row.intake_weight_lb == weight
                        and _num_eq(row.contamination_pct, contam)
                        and row.outcome == result
                        and row.reason_code == reason
                        and row.batch_id == batch
                    )
                    if identical:
                        self._fail(
                            "DUPLICATE_IMPORT",
                            "Intake decision %s version %d has already been received with identical values; nothing was written."
                            % (did, ver),
                            "version",
                        )
                    self._fail(
                        "CONFLICTING_VERSION",
                        "Intake decision %s version %d is already stored with different values; a correction must be sent as version %d with supersedes_version %d."
                        % (did, ver, latest.version + 1, latest.version),
                        "version",
                    )
                if ver != latest.version + 1 or sup != latest.version:
                    self._fail(
                        "VERSION_GAP",
                        "Intake decision %s has version %d stored; the next acceptable version is %d with supersedes_version %d (received version %d with supersedes_version %s)."
                        % (did, latest.version, latest.version + 1, latest.version, ver, sup),
                        "version",
                    )
                if deliv_id != latest.delivery_id or fac != latest.facility_id:
                    self._fail(
                        "IDENTITY_CHANGED",
                        "Intake decision %s version %d keeps delivery %s and facility %s; received delivery %s and facility %s."
                        % (did, ver, latest.delivery_id, latest.facility_id, deliv_id, fac),
                        "delivery_id",
                    )
                changed_measure = (
                    latest.intake_weight_lb != weight
                    or not _num_eq(latest.contamination_pct, contam)
                    or latest.outcome != result
                    or latest.reason_code != reason
                    or latest.batch_id != batch
                )
                if changed_measure and not _inst_eq(latest.decided_at, decided_at):
                    self._fail(
                        "DECISION_ORDER",
                        "Intake decision %s version %d corrects the measurement, so decided_at must stay %s; a wrong event instant needs its own superseding version."
                        % (did, ver, latest.decided_at),
                        "decided_at",
                    )
            else:
                if ver != 1 or sup is not None:
                    self._fail(
                        "VERSION_GAP",
                        "Intake decision %s has no stored version; version 1 with supersedes_version null is required (received version %d with supersedes_version %s)."
                        % (did, ver, sup),
                        "version",
                    )

            row = ReceivedIntakeDecisionVersion(
                record_key="%s#v%d" % (did, ver),
                intake_decision_id=did,
                version=ver,
                supersedes_version=sup,
                delivery_id=deliv_id,
                delivery_version=deliv_ver,
                facility_id=fac,
                decided_at=decided_at,
                intake_weight_lb=weight,
                contamination_pct=contam,
                outcome=result,
                reason_code=reason,
                batch_id=batch,
                received_at=self._now(),
                is_current=True,
                is_applied=False,
            )
            self.config.intake_decisions[row.record_key] = row
            self._refresh_flags()
            return self._wire_decision(row)
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {"error": {"code": "INVALID_ARGUMENT", "message": str(exc)}}

    # ------------------------------------------------------------------ #
    # dispatch
    # ------------------------------------------------------------------ #

    @tool
    def assign_route(
        self,
        collection_request_id: str,
        collection_request_version: int,
        route_id: str,
        truck_id: str,
        driver_id: str,
    ):
        """Plan a route, truck and driver for the current received request version.

        The named version must be the highest received version and still be REQUESTED or
        RESCHEDULED. A truck or driver committed to another open assignment in an overlapping
        window is refused. An existing planned or active plan for the same request is cancelled
        with reason REPLANNED. The plan authorizes pickup only; it transfers no custody.

        Args:
            collection_request_id: Current received request business ID, e.g. CR-2026-0031.
            collection_request_version: Exact current received request version, e.g. 1.
            route_id: Active ROUTE reference ID such as RRH-R2 from list_reference_data.
            truck_id: Active TRUCK reference ID such as RRH-114.
            driver_id: Active DRIVER reference ID with a CDL class, e.g. DRV-208.

        Returns:
            The new RouteAssignment with assignment_id, status planned and is_stale false, or an
            error object with code SUPERSEDED_VERSION, REQUEST_CANCELLED, RESOURCE_CONFLICT,
            INACTIVE_RESOURCE or PICKUP_EXISTS.
        """
        try:
            crid = _v_str(collection_request_id, "collection_request_id")
            ver = _v_int(collection_request_version, "collection_request_version", minimum=1)
            rid = _v_str(route_id, "route_id")
            tid = _v_str(truck_id, "truck_id")
            drid = _v_str(driver_id, "driver_id")

            request = self._request_version(crid, ver)
            if request is None:
                self._fail(
                    "UNKNOWN_REQUEST_VERSION",
                    "Collection request %s version %d has not been received; import it first." % (crid, ver),
                    "collection_request_version",
                )
            current = self._current_requests().get(crid)
            if current is None or current.version != ver:
                self._fail(
                    "SUPERSEDED_VERSION",
                    "Collection request %s version %d is not current; the current received version is %d. Assign that version instead."
                    % (crid, ver, current.version if current is not None else 0),
                    "collection_request_version",
                )
            if request.request_status == "CANCELLED":
                self._fail(
                    "REQUEST_CANCELLED",
                    "Collection request %s version %d is CANCELLED; no route may be assigned."
                    % (crid, ver),
                    "collection_request_version",
                )

            route = self._ref("ROUTE", rid)
            if route is None:
                self._fail(
                    "UNKNOWN_ROUTE",
                    "route_id %r is not a ROUTE reference row; use one returned by list_reference_data." % rid,
                    "route_id",
                )
            truck = self._ref("TRUCK", tid)
            if truck is None:
                self._fail(
                    "UNKNOWN_TRUCK",
                    "truck_id %r is not a TRUCK reference row; use one returned by list_reference_data." % tid,
                    "truck_id",
                )
            driver = self._ref("DRIVER", drid)
            if driver is None:
                self._fail(
                    "UNKNOWN_DRIVER",
                    "driver_id %r is not a DRIVER reference row; use one returned by list_reference_data." % drid,
                    "driver_id",
                )
            for row, field in ((route, "route_id"), (truck, "truck_id"), (driver, "driver_id")):
                if not row.active:
                    self._fail(
                        "INACTIVE_RESOURCE",
                        "%s %s is not active and cannot be assigned." % (field, row.reference_id),
                        field,
                    )
            if not driver.driver_cdl_class:
                self._fail(
                    "INACTIVE_RESOURCE",
                    "driver %s has no CDL class on file and cannot be assigned." % drid,
                    "driver_id",
                )

            for pickup in self._current_pickups().values():
                if pickup.collection_request_id == crid:
                    self._fail(
                        "PICKUP_EXISTS",
                        "Collection request %s already has current pickup %s version %d; use correct_pickup instead of reassigning."
                        % (crid, pickup.pickup_id, pickup.version),
                        "collection_request_id",
                    )

            window = (
                _parse_instant_or_none(request.requested_window_start),
                _parse_instant_or_none(request.requested_window_end),
            )
            if window[0] is None or window[1] is None:
                self._fail(
                    "UNKNOWN_REQUEST_VERSION",
                    "Collection request %s version %d has unreadable window instants." % (crid, ver),
                    "collection_request_version",
                )
            replanned = [
                row
                for row in self.config.route_assignments.values()
                if row.collection_request_id == crid and row.status in ("planned", "active")
            ]
            conflict = self._resource_conflict(
                window, tid, drid, {row.assignment_id for row in replanned}
            )
            if conflict is not None:
                self._fail(
                    "RESOURCE_CONFLICT",
                    "%s; choose a different truck or driver or another service window." % conflict,
                    "truck_id",
                )

            for row in replanned:
                row.status = "cancelled"
                row.cancelled_at = self._now()
                row.cancellation_reason = "REPLANNED"

            assignment = RouteAssignment(
                assignment_id=self._next_assignment_id(),
                collection_request_id=crid,
                collection_request_version=ver,
                route_id=rid,
                truck_id=tid,
                driver_id=drid,
                assigned_at=self._now(),
                status="planned",
                cancelled_at=None,
                cancellation_reason=None,
                is_stale=False,
            )
            self.config.route_assignments[assignment.assignment_id] = assignment
            self._refresh_flags()
            return self._ser_assignment(assignment, False)
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {"error": {"code": "INVALID_ARGUMENT", "message": str(exc)}}

    @tool
    def cancel_assignment(self, assignment_id: str, cancellation_reason: str):
        """Release a planned or active assignment before any pickup custody exists.

        Sets the plan to cancelled, stamps the current time and records the supplied reason,
        which frees the truck, driver and route for other plans. No wire is produced.

        Args:
            assignment_id: RouteAssignment ID from assign_route or get_collection_status.
            cancellation_reason: Non-empty reason for releasing the plan before pickup.

        Returns:
            The updated RouteAssignment with status cancelled, cancelled_at and
            cancellation_reason, or an error object with code UNKNOWN_ASSIGNMENT,
            ASSIGNMENT_CANCELLED, ASSIGNMENT_COMPLETED or PICKUP_EXISTS.
        """
        try:
            aid = _v_str(assignment_id, "assignment_id")
            reason = _v_str(cancellation_reason, "cancellation_reason")
            assignment = self.config.route_assignments.get(aid)
            if assignment is None:
                self._fail(
                    "UNKNOWN_ASSIGNMENT",
                    "No route assignment %r exists; use get_collection_status to obtain an assignment_id."
                    % aid,
                    "assignment_id",
                )
            if assignment.status == "cancelled":
                self._fail(
                    "ASSIGNMENT_CANCELLED",
                    "Route assignment %s is already cancelled at %s." % (aid, assignment.cancelled_at),
                    "assignment_id",
                )
            if assignment.status == "completed":
                self._fail(
                    "ASSIGNMENT_COMPLETED",
                    "Route assignment %s is completed; its custody already exists and cannot be cancelled." % aid,
                    "assignment_id",
                )
            for pickup in self._current_pickups().values():
                if pickup.assignment_id == aid:
                    self._fail(
                        "PICKUP_EXISTS",
                        "Route assignment %s already has current pickup %s version %d; use correct_pickup or discard_pickup instead."
                        % (aid, pickup.pickup_id, pickup.version),
                        "assignment_id",
                    )
            assignment.status = "cancelled"
            assignment.cancelled_at = self._now()
            assignment.cancellation_reason = reason
            assignment.is_stale = False
            self._refresh_flags()
            return self._ser_assignment(assignment, assignment.is_stale)
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {"error": {"code": "INVALID_ARGUMENT", "message": str(exc)}}

    # ------------------------------------------------------------------ #
    # custody
    # ------------------------------------------------------------------ #

    def _validate_custody(
        self,
        request,
        truck,
        pickup_at_dt,
        pickup_at_text,
        containers,
        gross,
        tare,
        seal_no,
        contamination,
        window_reason,
        exclude_pickup_id,
    ):
        if pickup_at_dt > self._now_dt():
            self._fail(
                "EVENT_IN_FUTURE",
                "pickup_at %s is later than current_time %s; record custody when the pickup has happened."
                % (pickup_at_text, self._now()),
                "pickup_at",
            )
        if containers > request.container_count:
            self._fail(
                "CONTAINER_COUNT_INVALID",
                "containers_picked_up %d exceeds the %d containers on collection request %s version %d; a larger set needs a new store request."
                % (containers, request.container_count, request.collection_request_id, request.version),
                "containers_picked_up",
            )
        net = gross - tare
        if net <= 0:
            self._fail(
                "WEIGHT_INVALID",
                "gross_weight_lb %d must exceed tare_weight_lb %d so net pounds stay positive."
                % (gross, tare),
                "gross_weight_lb",
            )
        if truck.truck_payload_capacity_lb is not None and net > truck.truck_payload_capacity_lb:
            self._fail(
                "PAYLOAD_EXCEEDED",
                "net_weight_lb %d exceeds the %d lb payload of truck %s."
                % (net, truck.truck_payload_capacity_lb, truck.reference_id),
                "gross_weight_lb",
            )
        for other in self.config.pickups.values():
            if exclude_pickup_id is not None and other.pickup_id == exclude_pickup_id:
                continue
            if other.seal_no == seal_no:
                self._fail(
                    "DUPLICATE_SEAL",
                    "seal_no %r is already recorded on pickup %s; use an unused seal." % (seal_no, other.pickup_id),
                    "seal_no",
                )
        start = _parse_instant_or_none(request.requested_window_start)
        end = _parse_instant_or_none(request.requested_window_end)
        if start is None or end is None:
            self._fail(
                "UNKNOWN_REQUEST_VERSION",
                "Collection request %s version %d has unreadable window instants."
                % (request.collection_request_id, request.version),
                "collection_request_id",
            )
        outside = pickup_at_dt < start or pickup_at_dt > end
        if outside and (window_reason is None or window_reason.strip() == ""):
            self._fail(
                "WINDOW_EXCEPTION_REQUIRED",
                "pickup_at %s falls outside the requested window %s to %s; supply window_exception_reason."
                % (pickup_at_text, request.requested_window_start, request.requested_window_end),
                "window_exception_reason",
            )
        return net

    @tool
    def record_pickup(
        self,
        assignment_id: str,
        pickup_at: DateTimeStr,
        containers_picked_up: int,
        gross_weight_lb: int,
        tare_weight_lb: int,
        seal_no: str,
        hauler_contamination_pct: float,
        released_by_name: str,
        window_exception_reason: Optional[str] = None,
    ):
        """Record weighed and sealed truck-scale custody for an assigned request.

        Requires a planned or active, non-stale assignment whose bound request version is still
        current and not CANCELLED. Mints pickup_id, scale_ticket_no and net_weight_lb
        (gross minus tare) and marks the assignment active. No wire is produced yet.

        Args:
            assignment_id: Planned or active RouteAssignment ID from assign_route.
            pickup_at: Zone-aware custody start instant, at or after assigned_at and no later than current_time.
            containers_picked_up: Positive count not exceeding the request's container_count.
            gross_weight_lb: Truck-scale gross pounds, a positive integer above tare.
            tare_weight_lb: Truck tare pounds, a positive integer below gross.
            seal_no: Physical seal number, unique across every pickup record.
            hauler_contamination_pct: Visual contamination estimate 0.0-100.0, at most one decimal.
            released_by_name: Name of the hauler personnel releasing the load.
            window_exception_reason: Required when pickup_at falls outside the requested window; default null.

        Returns:
            The full PickupCustody record including pickup_id, scale_ticket_no and net_weight_lb,
            or an error object with code STALE_ASSIGNMENT, PICKUP_EXISTS, WEIGHT_INVALID,
            PAYLOAD_EXCEEDED, DUPLICATE_SEAL, WINDOW_EXCEPTION_REQUIRED or EVENT_IN_FUTURE.
        """
        try:
            aid = _v_str(assignment_id, "assignment_id")
            pickup_dt = _v_instant(pickup_at, "pickup_at")
            containers = _v_int(containers_picked_up, "containers_picked_up", minimum=1)
            gross = _v_int(gross_weight_lb, "gross_weight_lb", minimum=1)
            tare = _v_int(tare_weight_lb, "tare_weight_lb", minimum=1)
            seal = _v_str(seal_no, "seal_no")
            contam = _v_pct(hauler_contamination_pct, "hauler_contamination_pct")
            released = _v_str(released_by_name, "released_by_name")
            reason = _v_opt_str(window_exception_reason, "window_exception_reason")

            assignment = self.config.route_assignments.get(aid)
            if assignment is None:
                self._fail(
                    "UNKNOWN_ASSIGNMENT",
                    "No route assignment %r exists; use assign_route or get_collection_status." % aid,
                    "assignment_id",
                )
            if assignment.status not in ("planned", "active"):
                self._fail(
                    "ASSIGNMENT_NOT_OPEN",
                    "Route assignment %s is %s; only a planned or active assignment can record custody."
                    % (aid, assignment.status),
                    "assignment_id",
                )
            current_request = self._current_requests().get(assignment.collection_request_id)
            if (
                current_request is None
                or current_request.version != assignment.collection_request_version
            ):
                self._fail(
                    "STALE_ASSIGNMENT",
                    "Route assignment %s binds collection request version %d but the current received version is %s; replan with assign_route."
                    % (
                        aid,
                        assignment.collection_request_version,
                        current_request.version if current_request is not None else "missing",
                    ),
                    "assignment_id",
                )
            request = self._request_version(
                assignment.collection_request_id, assignment.collection_request_version
            )
            if request is None:
                self._fail(
                    "UNKNOWN_REQUEST_VERSION",
                    "Collection request %s version %d is not stored."
                    % (assignment.collection_request_id, assignment.collection_request_version),
                    "collection_request_id",
                )
            if request.request_status == "CANCELLED":
                self._fail(
                    "REQUEST_CANCELLED",
                    "Collection request %s version %d is CANCELLED; custody cannot be recorded."
                    % (request.collection_request_id, request.version),
                    "collection_request_version",
                )
            for pickup in self._current_pickups().values():
                if pickup.assignment_id == aid:
                    self._fail(
                        "PICKUP_EXISTS",
                        "Route assignment %s already has current pickup %s version %d; use correct_pickup."
                        % (aid, pickup.pickup_id, pickup.version),
                        "assignment_id",
                    )
            assigned_dt = _parse_instant_or_none(assignment.assigned_at)
            if assigned_dt is not None and pickup_dt < assigned_dt:
                self._fail(
                    "EVENT_BEFORE_ASSIGNMENT",
                    "pickup_at %s precedes the assignment instant %s." % (pickup_at, assignment.assigned_at),
                    "pickup_at",
                )
            truck = self._ref("TRUCK", assignment.truck_id)
            if truck is None:
                self._fail(
                    "UNKNOWN_TRUCK",
                    "Truck %s of assignment %s is not a TRUCK reference row."
                    % (assignment.truck_id, aid),
                    "assignment_id",
                )
            net = self._validate_custody(
                request,
                truck,
                pickup_dt,
                pickup_at,
                containers,
                gross,
                tare,
                seal,
                contam,
                reason,
                None,
            )
            scales = [row for row in self._refs_of_type("SCALE") if row.active]
            if not scales:
                self._fail("CONFIGURATION_ERROR", "No active SCALE reference row is available.")
            scale = scales[0]

            pickup_id = self._next_pickup_id()
            ticket_no = self._next_scale_ticket(scale.scale_ticket_prefix or "WT-2026")
            pickup = PickupCustody(
                record_key="%s#v1" % pickup_id,
                pickup_id=pickup_id,
                version=1,
                supersedes_version=None,
                assignment_id=aid,
                collection_request_id=request.collection_request_id,
                collection_request_version=request.version,
                pickup_at=pickup_at,
                containers_picked_up=containers,
                gross_weight_lb=gross,
                tare_weight_lb=tare,
                net_weight_lb=net,
                scale_id=scale.reference_id,
                scale_ticket_no=ticket_no,
                seal_no=seal,
                truck_id=assignment.truck_id,
                driver_id=assignment.driver_id,
                hauler_contamination_pct=contam,
                released_by_name=released,
                window_exception_reason=reason,
                arrived_at=None,
                is_current=True,
                is_discarded=False,
                created_at=self._now(),
                discarded_at=None,
            )
            self.config.pickups[pickup.record_key] = pickup
            assignment.status = "active"
            self._refresh_flags()
            return self._ser_pickup(pickup, True)
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {"error": {"code": "INVALID_ARGUMENT", "message": str(exc)}}

    @tool
    def correct_pickup(
        self,
        pickup_id: str,
        pickup_at: Optional[DateTimeStr] = None,
        containers_picked_up: Optional[int] = None,
        gross_weight_lb: Optional[int] = None,
        tare_weight_lb: Optional[int] = None,
        seal_no: Optional[str] = None,
        hauler_contamination_pct: Optional[float] = None,
        released_by_name: Optional[str] = None,
        window_exception_reason: Optional[str] = None,
        truck_id: Optional[str] = None,
        driver_id: Optional[str] = None,
    ):
        """Append a corrected pickup version, preserving every earlier version.

        Omitted arguments keep their previous values. Net pounds are recomputed from gross minus
        tare and the payload, container, seal, instant and window rules are revalidated. A mass,
        container or contamination correction must keep the original pickup_at. This tool sends
        no wire: after a correction call export_load_delivery, then export_service_confirmation.

        Args:
            pickup_id: Current, non-discarded pickup ID from record_pickup.
            pickup_at: Corrected zone-aware custody instant; omit to keep the previous one.
            containers_picked_up: Corrected positive container count; omit to keep the previous one.
            gross_weight_lb: Corrected truck-scale gross pounds; omit to keep the previous value.
            tare_weight_lb: Corrected truck tare pounds; omit to keep the previous value.
            seal_no: Corrected seal number unique across other pickups; omit to keep the previous one.
            hauler_contamination_pct: Corrected visual estimate 0.0-100.0 one decimal; omit to keep it.
            released_by_name: Corrected releasing personnel name; omit to keep the previous one.
            window_exception_reason: Local window exception reason; omit to keep it, pass "" to clear it.
            truck_id: Corrected active truck ID; omit to keep the previous one.
            driver_id: Corrected active driver ID; omit to keep the previous one.

        Returns:
            The new PickupCustody version with version, supersedes_version and recomputed
            net_weight_lb, or an error object naming the refused field and accepted values.
        """
        try:
            pid = _v_str(pickup_id, "pickup_id")
            pickup = self._current_pickups().get(pid)
            if pickup is None:
                self._fail(
                    "UNKNOWN_PICKUP",
                    "No current pickup %r exists; record_pickup first or use get_collection_status." % pid,
                    "pickup_id",
                )
            request = self._request_version(
                pickup.collection_request_id, pickup.collection_request_version
            )
            if request is None:
                self._fail(
                    "UNKNOWN_REQUEST_VERSION",
                    "Collection request %s version %d is not stored."
                    % (pickup.collection_request_id, pickup.collection_request_version),
                    "collection_request_id",
                )

            new_pickup_at = pickup.pickup_at
            if pickup_at is not None:
                _v_instant(pickup_at, "pickup_at")
                new_pickup_at = pickup_at
            new_containers = pickup.containers_picked_up
            if containers_picked_up is not None:
                new_containers = _v_int(containers_picked_up, "containers_picked_up", minimum=1)
            new_gross = pickup.gross_weight_lb
            if gross_weight_lb is not None:
                new_gross = _v_int(gross_weight_lb, "gross_weight_lb", minimum=1)
            new_tare = pickup.tare_weight_lb
            if tare_weight_lb is not None:
                new_tare = _v_int(tare_weight_lb, "tare_weight_lb", minimum=1)
            new_seal = pickup.seal_no
            if seal_no is not None:
                new_seal = _v_str(seal_no, "seal_no")
            new_contam = pickup.hauler_contamination_pct
            if hauler_contamination_pct is not None:
                new_contam = _v_pct(hauler_contamination_pct, "hauler_contamination_pct")
            new_released = pickup.released_by_name
            if released_by_name is not None:
                new_released = _v_str(released_by_name, "released_by_name")
            new_reason = pickup.window_exception_reason
            if window_exception_reason is not None:
                new_reason = None if window_exception_reason.strip() == "" else window_exception_reason
            new_truck_id = pickup.truck_id
            if truck_id is not None:
                new_truck_id = _v_str(truck_id, "truck_id")
            new_driver_id = pickup.driver_id
            if driver_id is not None:
                new_driver_id = _v_str(driver_id, "driver_id")

            measure_changed = (
                new_gross != pickup.gross_weight_lb
                or new_tare != pickup.tare_weight_lb
                or new_containers != pickup.containers_picked_up
                or not _num_eq(new_contam, pickup.hauler_contamination_pct)
            )
            if (
                pickup_at is not None
                and measure_changed
                and not _inst_eq(pickup_at, pickup.pickup_at)
            ):
                self._fail(
                    "EVENT_INSTANT_CHANGED",
                    "A corrected mass, container count or contamination estimate keeps the original pickup_at %s; correct the event instant in its own version."
                    % pickup.pickup_at,
                    "pickup_at",
                )

            truck = self._ref("TRUCK", new_truck_id)
            if truck is None:
                self._fail(
                    "UNKNOWN_TRUCK",
                    "truck_id %r is not a TRUCK reference row; use one returned by list_reference_data."
                    % new_truck_id,
                    "truck_id",
                )
            if not truck.active:
                self._fail(
                    "INACTIVE_RESOURCE",
                    "truck %s is not active and cannot be recorded on custody." % new_truck_id,
                    "truck_id",
                )
            driver = self._ref("DRIVER", new_driver_id)
            if driver is None:
                self._fail(
                    "UNKNOWN_DRIVER",
                    "driver_id %r is not a DRIVER reference row; use one returned by list_reference_data."
                    % new_driver_id,
                    "driver_id",
                )
            if not driver.active or not driver.driver_cdl_class:
                self._fail(
                    "INACTIVE_RESOURCE",
                    "driver %s is not an active CDL driver and cannot be recorded on custody."
                    % new_driver_id,
                    "driver_id",
                )
            if new_truck_id != pickup.truck_id or new_driver_id != pickup.driver_id:
                window = (
                    _parse_instant_or_none(request.requested_window_start),
                    _parse_instant_or_none(request.requested_window_end),
                )
                if window[0] is not None and window[1] is not None:
                    conflict = self._resource_conflict(
                        window, new_truck_id, new_driver_id, {pickup.assignment_id}
                    )
                    if conflict is not None:
                        self._fail(
                            "RESOURCE_CONFLICT",
                            "%s; choose another truck or driver." % conflict,
                            "truck_id",
                        )

            pickup_dt = _v_instant(new_pickup_at, "pickup_at")
            assigned = self.config.route_assignments.get(pickup.assignment_id)
            if assigned is not None:
                assigned_dt = _parse_instant_or_none(assigned.assigned_at)
                if assigned_dt is not None and pickup_dt < assigned_dt:
                    self._fail(
                        "EVENT_BEFORE_ASSIGNMENT",
                        "pickup_at %s precedes the assignment instant %s."
                        % (new_pickup_at, assigned.assigned_at),
                        "pickup_at",
                    )
            if pickup.arrived_at is not None:
                arrived_dt = _parse_instant_or_none(pickup.arrived_at)
                if arrived_dt is not None and pickup_dt > arrived_dt:
                    self._fail(
                        "EVENT_ORDER",
                        "Corrected pickup_at %s is later than the recorded arrival %s; re-record the arrival after the correction."
                        % (new_pickup_at, pickup.arrived_at),
                        "pickup_at",
                    )

            net = self._validate_custody(
                request,
                truck,
                pickup_dt,
                new_pickup_at,
                new_containers,
                new_gross,
                new_tare,
                new_seal,
                new_contam,
                new_reason,
                pid,
            )

            row = PickupCustody(
                record_key="%s#v%d" % (pid, pickup.version + 1),
                pickup_id=pid,
                version=pickup.version + 1,
                supersedes_version=pickup.version,
                assignment_id=pickup.assignment_id,
                collection_request_id=pickup.collection_request_id,
                collection_request_version=pickup.collection_request_version,
                pickup_at=new_pickup_at,
                containers_picked_up=new_containers,
                gross_weight_lb=new_gross,
                tare_weight_lb=new_tare,
                net_weight_lb=net,
                scale_id=pickup.scale_id,
                scale_ticket_no=pickup.scale_ticket_no,
                seal_no=new_seal,
                truck_id=new_truck_id,
                driver_id=new_driver_id,
                hauler_contamination_pct=new_contam,
                released_by_name=new_released,
                window_exception_reason=new_reason,
                arrived_at=pickup.arrived_at,
                is_current=True,
                is_discarded=False,
                created_at=self._now(),
                discarded_at=None,
            )
            self.config.pickups[row.record_key] = row
            if assigned is not None:
                if assigned.status in ("planned", "active"):
                    assigned.truck_id = new_truck_id
                    assigned.driver_id = new_driver_id
            self._refresh_flags()
            return self._ser_pickup(row, True)
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {"error": {"code": "INVALID_ARGUMENT", "message": str(exc)}}

    @tool
    def discard_pickup(self, pickup_id: str):
        """Retire a mistaken, unsent pickup before either outbound wire references it.

        Marks the current pickup discarded, keeps its seal and scale ticket reserved, returns the
        linked assignment to planned and sends no wire or tombstone. Once a service confirmation
        or load delivery exists, use correct_pickup with superseding exports instead.

        Args:
            pickup_id: Current unsent pickup ID from record_pickup or get_collection_status.

        Returns:
            A summary with pickup_id, is_current false, is_discarded true, discarded_at,
            assignment_id and assignment_status, or an error object with code UNKNOWN_PICKUP
            or WIRE_EXISTS.
        """
        try:
            pid = _v_str(pickup_id, "pickup_id")
            pickup = self._current_pickups().get(pid)
            if pickup is None:
                self._fail(
                    "UNKNOWN_PICKUP",
                    "No current pickup %r exists; use get_collection_status to list pickups." % pid,
                    "pickup_id",
                )
            confirmation = self._confirmation_for_pickup(pid)
            delivery = self._delivery_for_pickup(pid)
            if confirmation is not None or delivery is not None:
                self._fail(
                    "WIRE_EXISTS",
                    "Pickup %s already feeds %s; use correct_pickup and superseding exports instead of discarding."
                    % (
                        pid,
                        "service confirmation %s" % confirmation.service_confirmation_id
                        if confirmation is not None
                        else "load delivery %s" % delivery.delivery_id,
                    ),
                    "pickup_id",
                )
            pickup.is_current = False
            pickup.is_discarded = True
            pickup.discarded_at = self._now()
            assignment = self.config.route_assignments.get(pickup.assignment_id)
            if assignment is not None and assignment.status in ("active", "completed"):
                assignment.status = "planned"
            self._refresh_flags()
            return {
                "pickup_id": pid,
                "is_current": False,
                "is_discarded": True,
                "discarded_at": pickup.discarded_at,
                "assignment_id": pickup.assignment_id,
                "assignment_status": assignment.status if assignment is not None else None,
            }
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {"error": {"code": "INVALID_ARGUMENT", "message": str(exc)}}

    @tool
    def record_delivery_arrival(self, pickup_id: str, arrived_at: DateTimeStr):
        """Record or replace the local arrival instant of a weighed pickup at FAC-BCC-01.

        The arrival must be at or after pickup_at and no later than current_time. The linked
        assignment becomes completed. No wire is exported: an existing load delivery becomes
        stale until export_load_delivery is called again.

        Args:
            pickup_id: Current, non-discarded pickup ID from record_pickup or correct_pickup.
            arrived_at: Zone-aware arrival instant at FAC-BCC-01.

        Returns:
            pickup_id, the stored arrived_at and current_delivery_version (null until a load
            delivery exists), or an error object with code UNKNOWN_PICKUP or EVENT_ORDER.
        """
        try:
            pid = _v_str(pickup_id, "pickup_id")
            arrived_text = _v_instant(arrived_at, "arrived_at")
            pickup = self._current_pickups().get(pid)
            if pickup is None:
                self._fail(
                    "UNKNOWN_PICKUP",
                    "No current pickup %r exists; record_pickup first." % pid,
                    "pickup_id",
                )
            pickup_dt = _parse_instant_or_none(pickup.pickup_at)
            if pickup_dt is not None and arrived_text < pickup_dt:
                self._fail(
                    "EVENT_ORDER",
                    "arrived_at %s precedes pickup_at %s." % (arrived_at, pickup.pickup_at),
                    "arrived_at",
                )
            if arrived_text > self._now_dt():
                self._fail(
                    "EVENT_IN_FUTURE",
                    "arrived_at %s is later than current_time %s." % (arrived_at, self._now()),
                    "arrived_at",
                )
            pickup.arrived_at = arrived_at
            assignment = self.config.route_assignments.get(pickup.assignment_id)
            if assignment is not None and assignment.status in ("planned", "active"):
                assignment.status = "completed"
            delivery = self._delivery_for_pickup(pid)
            self._refresh_flags()
            return {
                "pickup_id": pid,
                "arrived_at": pickup.arrived_at,
                "current_delivery_version": delivery.version if delivery is not None else None,
            }
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {"error": {"code": "INVALID_ARGUMENT", "message": str(exc)}}

    # ------------------------------------------------------------------ #
    # outbound wires
    # ------------------------------------------------------------------ #

    @tool
    def export_service_confirmation(self, pickup_id: str):
        """Export or correct the flat service-confirmation wire to Bellwood Grocers.

        Built from the current weighed pickup. The facility's intake outcome and reason are
        carried only when a current intake decision names the current load-delivery version and
        that delivery still matches the pickup; otherwise both are null. If a load delivery
        exists but no longer matches the pickup, export_load_delivery must run first. Identity
        fields are fixed by the pickup, so correcting them needs a pickup correction.

        Args:
            pickup_id: Current, non-discarded pickup ID whose confirmation is exported.

        Returns:
            The flat service-confirmation wire with service_confirmation_id, version,
            supersedes_version, mirrored pickup values and intake fields, or an error object with
            code UNKNOWN_PICKUP or WIRE_OUT_OF_ORDER.
        """
        try:
            pid = _v_str(pickup_id, "pickup_id")
            pickup = self._current_pickups().get(pid)
            if pickup is None:
                self._fail(
                    "UNKNOWN_PICKUP",
                    "No current pickup %r exists; record_pickup or correct_pickup first." % pid,
                    "pickup_id",
                )
            request = self._request_version(
                pickup.collection_request_id, pickup.collection_request_version
            )
            if request is None:
                self._fail(
                    "UNKNOWN_REQUEST_VERSION",
                    "Collection request %s version %d is not stored."
                    % (pickup.collection_request_id, pickup.collection_request_version),
                    "collection_request_id",
                )
            delivery = self._delivery_for_pickup(pid)
            if delivery is not None and not self._delivery_matches_pickup(delivery, pickup):
                self._fail(
                    "WIRE_OUT_OF_ORDER",
                    "Load delivery %s version %d predates the current pickup %s version %d; call export_load_delivery first so the facility wire carries the corrected measurement."
                    % (delivery.delivery_id, delivery.version, pid, pickup.version),
                    "pickup_id",
                )
            decision = self._applicable_decision(delivery) if delivery is not None else None
            payload = {
                "collection_request_id": request.collection_request_id,
                "collection_request_version": request.version,
                "site_id": request.site_id,
                "pickup_at": pickup.pickup_at,
                "containers_picked_up": pickup.containers_picked_up,
                "net_weight_lb": pickup.net_weight_lb,
                "contamination_pct": pickup.hauler_contamination_pct,
                "destination_facility_id": DESTINATION_FACILITY_ID,
                "intake_outcome": decision.outcome if decision is not None else None,
                "intake_reason_code": decision.reason_code if decision is not None else None,
            }
            existing = self._confirmation_for_pickup(pid)
            if existing is not None and self._confirmation_matches(existing, payload):
                return self._wire_confirmation(existing)

            if existing is not None:
                sc_id = existing.service_confirmation_id
                new_version = existing.version + 1
                previous = existing.version
            else:
                sc_id = self._next_confirmation_id()
                new_version = 1
                previous = None
            row = ServiceConfirmationVersion(
                record_key="%s#v%d" % (sc_id, new_version),
                service_confirmation_id=sc_id,
                version=new_version,
                supersedes_version=previous,
                pickup_id=pid,
                is_current=True,
                **payload,
            )
            self.config.service_confirmations[row.record_key] = row
            self._refresh_flags()
            return self._wire_confirmation(row)
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {"error": {"code": "INVALID_ARGUMENT", "message": str(exc)}}

    def _confirmation_matches(self, row, payload):
        return (
            row.collection_request_id == payload["collection_request_id"]
            and row.collection_request_version == payload["collection_request_version"]
            and row.site_id == payload["site_id"]
            and _inst_eq(row.pickup_at, payload["pickup_at"])
            and row.containers_picked_up == payload["containers_picked_up"]
            and row.net_weight_lb == payload["net_weight_lb"]
            and _num_eq(row.contamination_pct, payload["contamination_pct"])
            and row.destination_facility_id == payload["destination_facility_id"]
            and row.intake_outcome == payload["intake_outcome"]
            and row.intake_reason_code == payload["intake_reason_code"]
        )

    @tool
    def export_load_delivery(self, pickup_id: str):
        """Export or correct the flat load-delivery wire to Brushy Creek Compost Facility.

        Requires the current weighed pickup, a recorded arrival and an existing service
        confirmation for that pickup. Participant and site come from the serviced request
        version; truck, ticket, net pounds, container count and the hauler's visual contamination
        estimate come from the current pickup. Re-export after any pickup or arrival correction.

        Args:
            pickup_id: Current, non-discarded pickup ID with an arrival and a service confirmation.

        Returns:
            The flat load-delivery wire with delivery_id, version, supersedes_version and the
            mirrored pickup values, or an error object with code UNKNOWN_PICKUP,
            ARRIVAL_REQUIRED, CONFIRMATION_REQUIRED or EVENT_ORDER.
        """
        try:
            pid = _v_str(pickup_id, "pickup_id")
            pickup = self._current_pickups().get(pid)
            if pickup is None:
                self._fail(
                    "UNKNOWN_PICKUP",
                    "No current pickup %r exists; record_pickup or correct_pickup first." % pid,
                    "pickup_id",
                )
            if pickup.arrived_at is None:
                self._fail(
                    "ARRIVAL_REQUIRED",
                    "Pickup %s has no recorded arrival; call record_delivery_arrival first." % pid,
                    "pickup_id",
                )
            confirmation = self._confirmation_for_pickup(pid)
            if confirmation is None:
                self._fail(
                    "CONFIRMATION_REQUIRED",
                    "Pickup %s has no service confirmation; call export_service_confirmation first."
                    % pid,
                    "pickup_id",
                )
            request = self._request_version(
                pickup.collection_request_id, pickup.collection_request_version
            )
            if request is None:
                self._fail(
                    "UNKNOWN_REQUEST_VERSION",
                    "Collection request %s version %d is not stored."
                    % (pickup.collection_request_id, pickup.collection_request_version),
                    "collection_request_id",
                )
            pickup_dt = _parse_instant_or_none(pickup.pickup_at)
            arrived_dt = _parse_instant_or_none(pickup.arrived_at)
            if pickup_dt is not None and arrived_dt is not None and arrived_dt < pickup_dt:
                self._fail(
                    "EVENT_ORDER",
                    "arrived_at %s precedes pickup_at %s." % (pickup.arrived_at, pickup.pickup_at),
                    "pickup_id",
                )
            payload = {
                "collection_request_id": request.collection_request_id,
                "service_confirmation_id": confirmation.service_confirmation_id,
                "participant_id": request.participant_id,
                "site_id": request.site_id,
                "facility_id": FACILITY_ID,
                "truck_id": pickup.truck_id,
                "scale_ticket_no": pickup.scale_ticket_no,
                "arrived_at": pickup.arrived_at,
                "net_weight_lb": pickup.net_weight_lb,
                "container_count": pickup.containers_picked_up,
                "hauler_contamination_pct": pickup.hauler_contamination_pct,
            }
            existing = self._delivery_for_pickup(pid)
            if existing is not None and self._delivery_matches_row(existing, payload):
                return self._wire_delivery(existing)

            if existing is not None:
                del_id = existing.delivery_id
                new_version = existing.version + 1
                previous = existing.version
            else:
                del_id = self._next_delivery_id()
                new_version = 1
                previous = None
            row = LoadDeliveryVersion(
                record_key="%s#v%d" % (del_id, new_version),
                delivery_id=del_id,
                version=new_version,
                supersedes_version=previous,
                pickup_id=pid,
                is_current=True,
                **payload,
            )
            self.config.load_deliveries[row.record_key] = row
            self._refresh_flags()
            return self._wire_delivery(row)
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {"error": {"code": "INVALID_ARGUMENT", "message": str(exc)}}

    def _delivery_matches_row(self, row, payload):
        return (
            row.collection_request_id == payload["collection_request_id"]
            and row.service_confirmation_id == payload["service_confirmation_id"]
            and row.participant_id == payload["participant_id"]
            and row.site_id == payload["site_id"]
            and row.facility_id == payload["facility_id"]
            and row.truck_id == payload["truck_id"]
            and row.scale_ticket_no == payload["scale_ticket_no"]
            and _inst_eq(row.arrived_at, payload["arrived_at"])
            and row.net_weight_lb == payload["net_weight_lb"]
            and row.container_count == payload["container_count"]
            and _num_eq(row.hauler_contamination_pct, payload["hauler_contamination_pct"])
        )

    @tool
    def export_tonnage_report(self, site_id: str, period_start: DateStr, period_end: DateStr):
        """File or re-file one monthly per-site tonnage wire to GreenvilleOrganics.

        The period must be a closed America/New_York program month holding at least one current
        delivered load, and every in-period load must have a current applied intake decision.
        Delivered and rejected pounds are the facility's intake_weight_lb (ACCEPTED and
        DOWNGRADED counted as delivered); delivery_count includes rejected loads. Identity is
        hauler + site + period, so a re-file supersedes the previous version.

        Args:
            site_id: Bellwood site ID with a participant reference, e.g. SITE-BG-0142.
            period_start: First date of the program month, e.g. 2026-07-01.
            period_end: Last date of the same program month, e.g. 2026-07-31.

        Returns:
            The flat tonnage-report wire with tonnage_report_id, version, supersedes_version and
            the computed totals, or an error object with code INVALID_PERIOD, PERIOD_OPEN,
            NO_DELIVERIES or MISSING_INTAKE_DECISION.
        """
        try:
            sid = _v_str(site_id, "site_id")
            start_d = _v_date(period_start, "period_start")
            end_d = _v_date(period_end, "period_end")
            if end_d < start_d:
                self._fail(
                    "INVALID_ARGUMENT",
                    "period_end %s must not precede period_start %s." % (period_end, period_start),
                    "period_end",
                )
            site = self._ref("SITE", sid)
            if site is None:
                self._fail(
                    "UNKNOWN_SITE",
                    "site_id %r is not a SITE reference row; use one returned by list_reference_data." % sid,
                    "site_id",
                )
            if site.participant_id is None:
                self._fail(
                    "UNKNOWN_SITE",
                    "site %s has no participant reference, so no tonnage report may be filed for it." % sid,
                    "site_id",
                )
            start_iso = start_d.isoformat()
            end_iso = end_d.isoformat()
            deliveries, delivered, rejected, blockers = self._tonnage_blockers(
                sid, start_iso, end_iso, start_d, end_d
            )
            if blockers:
                first = blockers[0]
                code = first["code"]
                if code == "PERIOD_NOT_A_PROGRAM_MONTH":
                    self._fail(
                        "INVALID_PERIOD",
                        "Period %s to %s is not a program month; use a PROGRAM_PERIOD row from list_reference_data."
                        % (start_iso, end_iso),
                        "period_start",
                    )
                if code == "PERIOD_NOT_CLOSED":
                    self._fail(
                        "PERIOD_OPEN",
                        "Program period %s to %s is still open at current_time %s; file it after the month closes in America/New_York."
                        % (start_iso, end_iso, self._now()),
                        "period_end",
                    )
                if code == "NO_DELIVERIES":
                    self._fail(
                        "NO_DELIVERIES",
                        "No current load delivery for site %s arrived in %s to %s; an empty report is not a report."
                        % (sid, start_iso, end_iso),
                        "period_start",
                    )
                pending = [item["delivery_id"] for item in blockers if item["code"] == "MISSING_INTAKE_DECISION"]
                self._fail(
                    "MISSING_INTAKE_DECISION",
                    "Load deliveries %s arrived in the period without a current applied intake decision for their current version; import_intake_decision first."
                    % ", ".join(pending),
                    "period_start",
                )

            report_id = self._tonnage_id(sid, start_iso)
            payload = {
                "hauler_id": HAULER_ID,
                "participant_id": site.participant_id,
                "site_id": sid,
                "period_start": start_iso,
                "period_end": end_iso,
                "delivered_weight_lb": delivered,
                "rejected_weight_lb": rejected,
                "delivery_count": len(deliveries),
                "destination_facility_id": DESTINATION_FACILITY_ID,
            }
            existing = self._current_tonnage().get(report_id)
            if existing is not None and self._tonnage_matches(existing, payload):
                return self._wire_tonnage(existing)
            if existing is not None:
                new_version = existing.version + 1
                previous = existing.version
            else:
                new_version = 1
                previous = None
            row = TonnageReportVersion(
                record_key="%s#v%d" % (report_id, new_version),
                tonnage_report_id=report_id,
                version=new_version,
                supersedes_version=previous,
                is_current=True,
                **payload,
            )
            self.config.tonnage_reports[row.record_key] = row
            self._refresh_flags()
            return self._wire_tonnage(row)
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {"error": {"code": "INVALID_ARGUMENT", "message": str(exc)}}

    def _tonnage_matches(self, row, payload):
        return (
            row.hauler_id == payload["hauler_id"]
            and row.participant_id == payload["participant_id"]
            and row.site_id == payload["site_id"]
            and row.period_start == payload["period_start"]
            and row.period_end == payload["period_end"]
            and row.delivered_weight_lb == payload["delivered_weight_lb"]
            and row.rejected_weight_lb == payload["rejected_weight_lb"]
            and row.delivery_count == payload["delivery_count"]
            and row.destination_facility_id == payload["destination_facility_id"]
        )

    @tool
    def preview_tonnage_report(self, site_id: str, period_start: DateStr, period_end: DateStr):
        """Read the per-site monthly totals and blockers export_tonnage_report would use.

        A read-only view that may be called for an open, empty or decision-incomplete period, so
        known-wrong totals are never transmitted. Uses the same site, period, currentness, intake
        decision, facility-weight and ID rules as the export.

        Args:
            site_id: Bellwood site ID to preview, e.g. SITE-BG-0142.
            period_start: First date of the program month, e.g. 2026-07-01.
            period_end: Last date of the same program month, e.g. 2026-07-31.

        Returns:
            tonnage_report_id, period dates, delivered_weight_lb, rejected_weight_lb,
            delivery_count, destination_facility_id, fileable and blockers list of
            {code, delivery_id}; nothing is written.
        """
        try:
            sid = _v_str(site_id, "site_id")
            start_d = _v_date(period_start, "period_start")
            end_d = _v_date(period_end, "period_end")
            start_iso = start_d.isoformat()
            end_iso = end_d.isoformat()
            blockers = []
            if end_d < start_d:
                blockers.append({"code": "INVALID_PERIOD_RANGE", "delivery_id": None})
            site = self._ref("SITE", sid)
            if site is None or site.participant_id is None:
                blockers.append({"code": "UNKNOWN_SITE", "delivery_id": None})
            deliveries, delivered, rejected, computed_blockers = self._tonnage_blockers(
                sid, start_iso, end_iso, start_d, end_d
            )
            blockers.extend(computed_blockers)
            return {
                "tonnage_report_id": self._tonnage_id(sid, start_iso),
                "site_id": sid,
                "period_start": start_iso,
                "period_end": end_iso,
                "delivered_weight_lb": delivered,
                "rejected_weight_lb": rejected,
                "delivery_count": len(deliveries),
                "destination_facility_id": DESTINATION_FACILITY_ID,
                "fileable": not blockers,
                "blockers": blockers,
            }
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {"error": {"code": "INVALID_ARGUMENT", "message": str(exc)}}

    # ------------------------------------------------------------------ #
    # readbacks
    # ------------------------------------------------------------------ #

    @tool
    def get_collection_status(self, collection_request_id: str):
        """Read the whole local dispatch, custody, wire and decision picture for one request.

        Read-only. Returns every received request version, every assignment and pickup version,
        every exported confirmation and delivery version, and every received intake decision
        with its currentness and applicability for the request you name.

        Args:
            collection_request_id: Request business ID to inspect, e.g. CR-2026-0031.

        Returns:
            An object with request_versions, assignments, pickups, service_confirmations,
            load_deliveries, intake_decisions, current_store_outcome and
            current_delivery_has_applicable_decision, or an error object with code
            UNKNOWN_REQUEST.
        """
        try:
            crid = _v_str(collection_request_id, "collection_request_id")
            requests = self._requests_of(crid)
            if not requests:
                self._fail(
                    "UNKNOWN_REQUEST",
                    "Collection request %r has not been received; use list_collection_requests." % crid,
                    "collection_request_id",
                )
            current_requests = self._current_requests()
            current_pickups = self._current_pickups()
            current_confirmations = self._current_confirmations()
            current_deliveries = self._current_deliveries()
            current_decisions = self._current_decisions()
            pickups = self._pickups_of_request(crid)
            pickup_ids = {row.pickup_id for row in pickups}
            confirmations = sorted(
                [
                    row
                    for row in self.config.service_confirmations.values()
                    if row.pickup_id in pickup_ids
                ],
                key=lambda row: (row.service_confirmation_id, row.version),
            )
            deliveries = sorted(
                [row for row in self.config.load_deliveries.values() if row.pickup_id in pickup_ids],
                key=lambda row: (row.delivery_id, row.version),
            )
            delivery_ids = {row.delivery_id for row in deliveries}
            decisions = sorted(
                [
                    row
                    for row in self.config.intake_decisions.values()
                    if row.delivery_id in delivery_ids
                ],
                key=lambda row: (row.intake_decision_id, row.version),
            )
            applicable = set()
            for delivery in current_deliveries.values():
                applied = self._applicable_decision(delivery)
                if applied is not None:
                    applicable.add(applied.record_key)
            latest_confirmation = None
            for row in confirmations:
                if current_confirmations.get(row.service_confirmation_id) is row:
                    latest_confirmation = row
            latest_delivery_current = None
            for row in deliveries:
                if current_deliveries.get(row.delivery_id) is row:
                    latest_delivery_current = row
            return {
                "collection_request_id": crid,
                "request_versions": [
                    self._ser_request(
                        row, self._flag(row, current_requests, "collection_request_id")
                    )
                    for row in requests
                ],
                "assignments": [
                    self._ser_assignment(
                        row,
                        bool(
                            current_requests.get(row.collection_request_id) is not None
                            and current_requests[row.collection_request_id].version
                            != row.collection_request_version
                            and row.status in ("planned", "active")
                        ),
                    )
                    for row in self._assignments_of_request(crid)
                ],
                "pickups": [
                    self._ser_pickup(row, self._flag(row, current_pickups, "pickup_id"))
                    for row in pickups
                ],
                "service_confirmations": [
                    self._ser_confirmation(
                        row, self._flag(row, current_confirmations, "service_confirmation_id")
                    )
                    for row in confirmations
                ],
                "load_deliveries": [
                    self._ser_delivery(row, self._flag(row, current_deliveries, "delivery_id"))
                    for row in deliveries
                ],
                "intake_decisions": [
                    self._ser_decision(
                        row,
                        self._flag(row, current_decisions, "intake_decision_id"),
                        row.record_key in applicable,
                    )
                    for row in decisions
                ],
                "current_store_outcome": latest_confirmation.intake_outcome
                if latest_confirmation is not None
                else None,
                "current_delivery_has_applicable_decision": bool(
                    latest_delivery_current is not None
                    and self._applicable_decision(latest_delivery_current) is not None
                ),
            }
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {"error": {"code": "INVALID_ARGUMENT", "message": str(exc)}}

    @tool
    def list_collection_requests(
        self,
        collection_request_id: Optional[str] = None,
        site_id: Optional[str] = None,
        current_only: Optional[bool] = None,
    ):
        """List received collection-request versions for discovery and wire readback.

        Read-only. Every stored version is returned with its receipt instant and currentness, so
        corrections remain visible after they are superseded.

        Args:
            collection_request_id: Optional request business ID filter; null lists all requests.
            site_id: Optional Bellwood site ID filter.
            current_only: When true return only the highest received version per request ID; default false.

        Returns:
            An array of stored collection-request wires each with received_at and is_current,
            ordered by request ID and version.
        """
        try:
            crid = None if collection_request_id is None else _v_str(collection_request_id, "collection_request_id")
            sid = None if site_id is None else _v_str(site_id, "site_id")
            only_current = False if current_only is None else _v_bool(current_only, "current_only")
            currents = self._current_requests()
            rows = sorted(
                self.config.collection_requests.values(),
                key=lambda row: (row.collection_request_id, row.version),
            )
            out = []
            for row in rows:
                if crid is not None and row.collection_request_id != crid:
                    continue
                if sid is not None and row.site_id != sid:
                    continue
                is_current = self._flag(row, currents, "collection_request_id")
                if only_current and not is_current:
                    continue
                out.append(self._ser_request(row, is_current))
            return out
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {"error": {"code": "INVALID_ARGUMENT", "message": str(exc)}}

    @tool
    def list_service_confirmations(
        self,
        service_confirmation_id: Optional[str] = None,
        collection_request_id: Optional[str] = None,
        current_only: Optional[bool] = None,
    ):
        """List exported service-confirmation versions and their currentness.

        Read-only. Each row carries the full wire plus the local pickup_id and is_current so the
        store-facing outcome history stays readable after corrections.

        Args:
            service_confirmation_id: Optional confirmation business ID filter.
            collection_request_id: Optional request business ID filter.
            current_only: When true return only the highest version per confirmation ID; default false.

        Returns:
            An array of service-confirmation wires with pickup_id and is_current, ordered by ID
            and version.
        """
        try:
            scid = None if service_confirmation_id is None else _v_str(service_confirmation_id, "service_confirmation_id")
            crid = None if collection_request_id is None else _v_str(collection_request_id, "collection_request_id")
            only_current = False if current_only is None else _v_bool(current_only, "current_only")
            currents = self._current_confirmations()
            rows = sorted(
                self.config.service_confirmations.values(),
                key=lambda row: (row.service_confirmation_id, row.version),
            )
            out = []
            for row in rows:
                if scid is not None and row.service_confirmation_id != scid:
                    continue
                if crid is not None and row.collection_request_id != crid:
                    continue
                is_current = self._flag(row, currents, "service_confirmation_id")
                if only_current and not is_current:
                    continue
                out.append(self._ser_confirmation(row, is_current))
            return out
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {"error": {"code": "INVALID_ARGUMENT", "message": str(exc)}}

    @tool
    def list_load_deliveries(
        self,
        delivery_id: Optional[str] = None,
        collection_request_id: Optional[str] = None,
        current_only: Optional[bool] = None,
    ):
        """List exported load-delivery versions and their currentness.

        Read-only. Each row carries the full facility wire plus the local pickup_id and
        is_current, so the facility-facing weight and arrival history stays readable.

        Args:
            delivery_id: Optional delivery business ID filter, e.g. LDL-2026-0217.
            collection_request_id: Optional request business ID filter.
            current_only: When true return only the highest version per delivery ID; default false.

        Returns:
            An array of load-delivery wires with pickup_id and is_current, ordered by ID and
            version.
        """
        try:
            did = None if delivery_id is None else _v_str(delivery_id, "delivery_id")
            crid = None if collection_request_id is None else _v_str(collection_request_id, "collection_request_id")
            only_current = False if current_only is None else _v_bool(current_only, "current_only")
            currents = self._current_deliveries()
            rows = sorted(
                self.config.load_deliveries.values(),
                key=lambda row: (row.delivery_id, row.version),
            )
            out = []
            for row in rows:
                if did is not None and row.delivery_id != did:
                    continue
                if crid is not None and row.collection_request_id != crid:
                    continue
                is_current = self._flag(row, currents, "delivery_id")
                if only_current and not is_current:
                    continue
                out.append(self._ser_delivery(row, is_current))
            return out
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {"error": {"code": "INVALID_ARGUMENT", "message": str(exc)}}

    @tool
    def list_intake_decisions(
        self,
        intake_decision_id: Optional[str] = None,
        delivery_id: Optional[str] = None,
        current_only: Optional[bool] = None,
    ):
        """List received intake-decision versions with currentness and applicability.

        Read-only. A decision is applied only when its version is current, it names the current
        load-delivery version and that delivery still matches the current pickup, so a decision
        made stale by a delivery correction shows is_applied false.

        Args:
            intake_decision_id: Optional decision business ID filter.
            delivery_id: Optional delivery business ID filter.
            current_only: When true return only the highest version per decision ID; default false.

        Returns:
            An array of intake-decision wires with received_at, is_current and is_applied,
            ordered by decision ID and version.
        """
        try:
            did = None if intake_decision_id is None else _v_str(intake_decision_id, "intake_decision_id")
            delid = None if delivery_id is None else _v_str(delivery_id, "delivery_id")
            only_current = False if current_only is None else _v_bool(current_only, "current_only")
            currents = self._current_decisions()
            applicable = set()
            for delivery in self._current_deliveries().values():
                applied = self._applicable_decision(delivery)
                if applied is not None:
                    applicable.add(applied.record_key)
            rows = sorted(
                self.config.intake_decisions.values(),
                key=lambda row: (row.intake_decision_id, row.version),
            )
            out = []
            for row in rows:
                if did is not None and row.intake_decision_id != did:
                    continue
                if delid is not None and row.delivery_id != delid:
                    continue
                is_current = self._flag(row, currents, "intake_decision_id")
                if only_current and not is_current:
                    continue
                out.append(self._ser_decision(row, is_current, row.record_key in applicable))
            return out
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {"error": {"code": "INVALID_ARGUMENT", "message": str(exc)}}

    @tool
    def list_tonnage_reports(
        self,
        tonnage_report_id: Optional[str] = None,
        site_id: Optional[str] = None,
        current_only: Optional[bool] = None,
    ):
        """List filed monthly tonnage-report versions and their currentness.

        Read-only. Every filed version is returned, so superseded filings remain visible to the
        city desk while only the highest version per report ID is current.

        Args:
            tonnage_report_id: Optional report business ID filter, e.g. TR-RRH-BG0142-2026-07.
            site_id: Optional Bellwood site ID filter.
            current_only: When true return only the highest version per report ID; default false.

        Returns:
            An array of tonnage-report wires with is_current, ordered by report ID and version.
        """
        try:
            trid = None if tonnage_report_id is None else _v_str(tonnage_report_id, "tonnage_report_id")
            sid = None if site_id is None else _v_str(site_id, "site_id")
            only_current = False if current_only is None else _v_bool(current_only, "current_only")
            currents = self._current_tonnage()
            rows = sorted(
                self.config.tonnage_reports.values(),
                key=lambda row: (row.tonnage_report_id, row.version),
            )
            out = []
            for row in rows:
                if trid is not None and row.tonnage_report_id != trid:
                    continue
                if sid is not None and row.site_id != sid:
                    continue
                is_current = self._flag(row, currents, "tonnage_report_id")
                if only_current and not is_current:
                    continue
                out.append(self._ser_tonnage(row, is_current))
            return out
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {"error": {"code": "INVALID_ARGUMENT", "message": str(exc)}}

    @tool
    def list_reference_data(
        self,
        reference_type: Optional[ReferenceKind] = None,
        active_only: Optional[bool] = None,
    ):
        """List lookup rows for dispatch resources, shared records and program periods.

        Read-only. Returns trucks, drivers, routes, the truck scale, container codes, the shared
        participant, site, facility and contract rows, and every program month with its due date.
        Reference rows authorize nothing without the other tool preconditions.

        Args:
            reference_type: Optional filter: PARTICIPANT, SITE, FACILITY, CONTRACT, TRUCK, DRIVER,
                ROUTE, SCALE, CONTAINER_TYPE or PROGRAM_PERIOD; null lists every type.
            active_only: When true return only active rows; default false.

        Returns:
            An array of reference rows with reference_type, reference_id, display_name, active
            and the type-specific fields, ordered by type and reference ID.
        """
        try:
            rtype = None
            if reference_type is not None:
                rtype = _v_str(reference_type, "reference_type")
                if rtype not in REFERENCE_KINDS:
                    self._fail(
                        "UNKNOWN_REFERENCE_TYPE",
                        "reference_type %r is not supported; use one of %s."
                        % (rtype, ", ".join(REFERENCE_KINDS)),
                        "reference_type",
                    )
            only_active = False if active_only is None else _v_bool(active_only, "active_only")
            rows = sorted(
                self.config.references.values(),
                key=lambda row: (row.reference_type, row.reference_id),
            )
            out = []
            for row in rows:
                if rtype is not None and row.reference_type != rtype:
                    continue
                if only_active and not row.active:
                    continue
                out.append(self._ser_reference(row))
            return out
        except ToolRefusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {"error": {"code": "INVALID_ARGUMENT", "message": str(exc)}}


TOOL_CLASS = ReedyRiverHauling
