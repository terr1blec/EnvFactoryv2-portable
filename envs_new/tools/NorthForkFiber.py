"""NorthForkFiber: the fiber-to-the-home subsidiary of North Fork Electric Cooperative.

The network operations coordinator owns subscriber service orders, address eligibility,
activation, and the member's records of work orders, pole-attachment applications,
right-of-way permit applications and wholesale transport orders.  It exports those wires,
imports contractor as-builts, pole-owner make-ready responses, county permit decisions and
carrier circuit activations, and corrects or retires its own records without editing peer
records.
"""

import math
import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------------------
# Shared helpers
# --------------------------------------------------------------------------------------


class _Refusal(Exception):
    """Internal refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


def _require_id(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a string.", field)
    if not value.strip():
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a non-empty string.", field)
    return value


def _require_text(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a string.", field)
    if not value.strip():
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a non-empty string.", field)
    return value


def _require_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be >= {minimum}.", field)
    return value


def _require_optional_int(value, field: str, minimum: Optional[int] = None) -> Optional[int]:
    if value is None:
        return None
    return _require_int(value, field, minimum)


def _require_number(value, field: str, above: Optional[float] = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a number.", field)
    try:
        number = float(value)
    except (OverflowError, ValueError):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a finite number.", field)
    if not math.isfinite(number):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a finite number.", field)
    if above is not None and not number > above:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be greater than {above}.", field)
    return number


def _require_optional_text(value, field: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a string or null.", field)
    return value


_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _parse_ts(value, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("INVALID_TIMESTAMP", f"{field} must be an ISO 8601 timestamp string.", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal("INVALID_TIMESTAMP", f"{field} must be an ISO 8601 timestamp with a UTC offset.", field)
    if parsed.tzinfo is None:
        raise _Refusal("INVALID_TIMESTAMP", f"{field} must carry an explicit UTC offset.", field)
    return parsed.astimezone(timezone.utc)


def _parse_date(value, field: str) -> str:
    if not isinstance(value, str) or not _DATE_RE.match(value.strip()):
        raise _Refusal("INVALID_DATE", f"{field} must be a calendar date in YYYY-MM-DD form.", field)
    text = value.strip()
    try:
        date.fromisoformat(text)
    except ValueError:
        raise _Refusal("INVALID_DATE", f"{field} is not a real calendar date.", field)
    return text


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    first_sunday = first + timedelta(days=(6 - first.weekday()) % 7)
    return first_sunday + timedelta(days=7 * (n - 1))


def _chicago_date(moment: datetime) -> date:
    """America/Chicago calendar date for a UTC instant."""
    try:
        from zoneinfo import ZoneInfo  # noqa: PLC0415 - optional runtime dependency

        return moment.astimezone(ZoneInfo("America/Chicago")).date()
    except Exception:  # pragma: no cover - tzdata may be absent in a minimal runtime
        dst_start = datetime.combine(_nth_sunday(moment.year, 3, 2), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=8)
        dst_end = datetime.combine(_nth_sunday(moment.year, 11, 1), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=7)
        offset_hours = -5 if dst_start <= moment < dst_end else -6
        return (moment + timedelta(hours=offset_hours)).date()


def _current_version(versions) -> Optional[object]:
    if not versions:
        return None
    return max(versions, key=lambda record: record.version)


# --------------------------------------------------------------------------------------
# Closed vocabularies
# --------------------------------------------------------------------------------------

ServiceOrderStatus = Literal["SOLD", "CANCELLED"]
ActivationStatus = Literal["ACTIVE", "FAILED"]
WorkType = Literal["DROP", "SPLICE", "TRENCH"]
PermitWorkType = Literal["BORE"]
AttachmentType = Literal["FIBER_STRAND"]
WorkOrderStatus = Literal["ISSUED", "CORRECTED", "WITHDRAWN"]
ApplicationStatus = Literal["SUBMITTED", "CORRECTED", "WITHDRAWN"]
CircuitOrderStatus = Literal["ORDERED", "CORRECTED", "WITHDRAWN"]
PeerWireStatus = Literal["COMPLETE", "CORRECTED", "WITHDRAWN"]
PermitDecisionStatus = Literal["ACTIVE", "CORRECTED", "WITHDRAWN"]
TestResult = Literal["PASS", "FAIL"]
MakeReadyDecision = Literal["APPROVED", "DENIED", "CONDITIONAL"]
PermitDecision = Literal["ISSUED", "DENIED", "CONDITIONAL"]

# Wire families exposed by get_service_order and the business-ID field each one is keyed by.
WIRE_FAMILY_ID_FIELDS: Dict[str, str] = {
    "work_orders": "work_order_id",
    "make_ready_applications": "make_ready_id",
    "permit_applications": "permit_application_id",
    "circuit_orders": "circuit_order_id",
    "as_builts": "work_order_id",
    "make_ready_responses": "make_ready_id",
    "permit_decisions": "permit_application_id",
    "circuit_activations": "circuit_order_id",
}


# --------------------------------------------------------------------------------------
# Reference / topology records
# --------------------------------------------------------------------------------------


class PoleRef(BaseModel):
    pole_id: str = Field(description="Shared pole identifier, e.g. POL-4417.")
    display_name: str = Field(default="", description="Pole display name, e.g. Willow Lane pole 4417.")


class RoadSegmentRef(BaseModel):
    road_segment_id: str = Field(description="Shared road-segment identifier, e.g. RD-31.")
    display_name: str = Field(default="", description="Road segment display name, e.g. Mill Road.")


class PopRef(BaseModel):
    pop_id: str = Field(description="Shared point-of-presence identifier, e.g. POP-NF-02.")
    display_name: str = Field(default="", description="POP display name, e.g. North Fork POP 2.")


class ServiceAddress(BaseModel):
    """Local licensed-area eligibility and outside-plant topology for one address."""

    service_address_id: str = Field(description="Stable address ID: ADDR-1042, ADDR-1051 or ADDR-1063.")
    display_name: str = Field(default="", description="Address display name.")
    licensed_area: bool = Field(default=False, description="True when the address is inside NorthForkFiber's licensed North Fork service area.")
    eligible: bool = Field(default=False, description="True when the address is technically eligible for new service.")
    eligibility_reason: Optional[str] = Field(default=None, description="Reason when ineligible; null when eligible.")
    poles: List[PoleRef] = Field(default_factory=list, description="Attachment poles the address's drop depends on.")
    road_segments: List[RoadSegmentRef] = Field(default_factory=list, description="County road segments the address's construction crosses.")
    pop: Optional[PopRef] = Field(default=None, description="Serving point of presence for the address.")


# --------------------------------------------------------------------------------------
# Operator-owned records
# --------------------------------------------------------------------------------------


class MakeReadyEvidenceRef(BaseModel):
    make_ready_id: Optional[str] = Field(default=None, description="Make-ready application relied on for a pole.")
    application_version: Optional[int] = Field(default=None, description="Application version current at attempt time.")
    response_version: Optional[int] = Field(default=None, description="Imported response version relied on, null when none.")


class PermitEvidenceRef(BaseModel):
    permit_application_id: Optional[str] = Field(default=None, description="Permit application relied on for a road segment.")
    application_version: Optional[int] = Field(default=None, description="Application version current at attempt time.")
    decision_version: Optional[int] = Field(default=None, description="Imported decision version relied on, null when none.")


class CircuitEvidenceRef(BaseModel):
    circuit_order_id: Optional[str] = Field(default=None, description="Circuit order relied on for the address POP.")
    order_version: Optional[int] = Field(default=None, description="Order version current at attempt time.")
    activation_version: Optional[int] = Field(default=None, description="Imported activation version relied on, null when none.")


class EvidenceVersions(BaseModel):
    work_order_id: Optional[str] = Field(default=None, description="Work order evaluated for the as-built evidence.")
    work_order_version: Optional[int] = Field(default=None, description="Current work-order version at attempt time.")
    make_ready: List[MakeReadyEvidenceRef] = Field(default_factory=list, description="Per-pole make-ready evidence versions.")
    permit: List[PermitEvidenceRef] = Field(default_factory=list, description="Per-road-segment permit evidence versions.")
    circuit: CircuitEvidenceRef = Field(default_factory=CircuitEvidenceRef, description="Circuit evidence versions.")


class ActivationAttempt(BaseModel):
    activation_status: ActivationStatus = Field(description="Outcome of this attempt: ACTIVE or FAILED.")
    recorded_at: str = Field(description="ISO 8601 UTC time the attempt was recorded.")
    evidence_versions: EvidenceVersions = Field(default_factory=EvidenceVersions, description="Wire versions relied on.")
    blocking_reasons: List[str] = Field(default_factory=list, description="Gate reasons that blocked ACTIVE, empty when ACTIVE.")


class ServiceOrder(BaseModel):
    """Sold subscriber order that anchors activation."""

    service_order_id: str = Field(description="Business ID supplied at create, e.g. SO-2026-0018.")
    service_address_id: str = Field(description="Service address; immutable after creation.")
    subscriber_name: str = Field(default="", description="Subscriber name; editable while SOLD and not ACTIVE.")
    subscriber_contact: str = Field(default="", description="Subscriber phone or email; editable while SOLD and not ACTIVE.")
    ordered_capacity_mbps: int = Field(default=1, ge=1, description="Retail capacity ordered in Mbps.")
    status: ServiceOrderStatus = Field(default="SOLD", description="SOLD or CANCELLED.")
    activation_status: Optional[ActivationStatus] = Field(default=None, description="Latest activation outcome; null before any attempt.")
    activation_recorded_at: Optional[str] = Field(default=None, description="UTC timestamp of the latest activation attempt.")
    activation_attempts: List[ActivationAttempt] = Field(default_factory=list, description="Ordered activation attempt history.")


class WorkOrder(BaseModel):
    """Outbound service-drop work-order wire version."""

    work_order_id: str = Field(description="Business ID of the work order.")
    service_order_id: str = Field(default="", description="Linked service order; fixed under correction.")
    service_address_id: str = Field(default="", description="Address from the service order; fixed under correction.")
    work_type: WorkType = Field(default="DROP", description="DROP, SPLICE or TRENCH; fixed under correction.")
    fiber_count: int = Field(default=1, ge=1, description="Whole fiber count placed or ordered.")
    strand_length_m: int = Field(default=1, ge=1, description="Whole meters of strand.")
    scheduled_date: str = Field(default="1970-01-01", description="America/Chicago calendar date for the crew.")
    version: int = Field(default=1, ge=1, description="Positive version; the highest version is current.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="null for the original version, else the immediately prior version.")
    status: WorkOrderStatus = Field(default="ISSUED", description="ISSUED, CORRECTED or WITHDRAWN.")
    issued_at: str = Field(default="", description="ISO 8601 UTC timestamp for this version.")


class MakeReadyApplication(BaseModel):
    """Outbound pole-attachment make-ready application wire version."""

    make_ready_id: str = Field(description="Business ID of the make-ready application.")
    service_address_id: str = Field(default="", description="Address; fixed under correction.")
    pole_id: str = Field(default="", description="Pole from the address topology; fixed under correction.")
    attachment_type: AttachmentType = Field(default="FIBER_STRAND", description="FIBER_STRAND only.")
    requested_height_m: float = Field(default=1.0, gt=0, description="Requested attachment height in decimal meters.")
    version: int = Field(default=1, ge=1, description="Positive version; the highest version is current.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="null for the original version, else the immediately prior version.")
    status: ApplicationStatus = Field(default="SUBMITTED", description="SUBMITTED, CORRECTED or WITHDRAWN.")
    submitted_at: str = Field(default="", description="ISO 8601 UTC timestamp for this version.")


class PermitApplication(BaseModel):
    """Outbound county right-of-way permit application wire version."""

    permit_application_id: str = Field(description="Business ID of the permit application.")
    service_address_id: str = Field(default="", description="Address; fixed under correction.")
    road_segment_id: str = Field(default="", description="Road segment from the address topology; fixed under correction.")
    work_type: PermitWorkType = Field(default="BORE", description="Permit right-of-way work vocabulary: BORE.")
    length_m: int = Field(default=1, ge=1, description="Whole meters of right-of-way work.")
    version: int = Field(default=1, ge=1, description="Positive version; the highest version is current.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="null for the original version, else the immediately prior version.")
    status: ApplicationStatus = Field(default="SUBMITTED", description="SUBMITTED, CORRECTED or WITHDRAWN.")
    submitted_at: str = Field(default="", description="ISO 8601 UTC timestamp for this version.")


class CircuitOrder(BaseModel):
    """Outbound wholesale transport circuit-order wire version."""

    circuit_order_id: str = Field(description="Business ID of the circuit order.")
    pop_id: str = Field(default="", description="Serving POP; fixed under correction.")
    service_address_id: str = Field(default="", description="Address; fixed under correction.")
    capacity_mbps: int = Field(default=1, ge=1, description="Ordered wholesale capacity in Mbps.")
    version: int = Field(default=1, ge=1, description="Positive version; the highest version is current.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="null for the original version, else the immediately prior version.")
    status: CircuitOrderStatus = Field(default="ORDERED", description="ORDERED, CORRECTED or WITHDRAWN.")
    ordered_at: str = Field(default="", description="ISO 8601 UTC timestamp for this version.")


# --------------------------------------------------------------------------------------
# Peer-origin records (imported verbatim, read-only)
# --------------------------------------------------------------------------------------


class AsBuilt(BaseModel):
    """Imported contractor as-built and test wire version."""

    work_order_id: str = Field(description="Business ID of the work order this as-built authorizes.")
    work_order_version: int = Field(default=1, ge=1, description="Upstream work-order version this as-built authorizes.")
    service_address_id: str = Field(default="", description="Address; must match the work order address.")
    fiber_count: int = Field(default=0, description="Installed fiber count as reported by the contractor.")
    strand_length_m: int = Field(default=0, description="Installed strand length in whole meters.")
    splice_loss_db: float = Field(default=0.0, description="Splice loss in decimal dB, stored exactly as received.")
    test_result: TestResult = Field(default="FAIL", description="PASS or FAIL; only PASS can satisfy activation.")
    version: int = Field(default=1, ge=1, description="Positive version; the highest version is current.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="null for the original version, else the immediately prior version.")
    status: PeerWireStatus = Field(default="COMPLETE", description="COMPLETE, CORRECTED or WITHDRAWN.")
    completed_at: str = Field(default="", description="ISO 8601 UTC contractor splice/test event time.")


class MakeReadyResponse(BaseModel):
    """Imported pole-owner decision wire version."""

    make_ready_id: str = Field(description="Business ID of the make-ready application this response answers.")
    application_version: int = Field(default=1, ge=1, description="Upstream make-ready application version this response authorizes.")
    pole_id: str = Field(default="", description="Pole; must match the application pole.")
    decision: MakeReadyDecision = Field(default="DENIED", description="APPROVED, DENIED or CONDITIONAL.")
    conditions: Optional[str] = Field(default=None, description="Attachment conditions; null means no conditions.")
    version: int = Field(default=1, ge=1, description="Positive version; the highest version is current.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="null for the original version, else the immediately prior version.")
    status: PeerWireStatus = Field(default="COMPLETE", description="COMPLETE, CORRECTED or WITHDRAWN.")
    completed_at: str = Field(default="", description="ISO 8601 UTC decision time.")


class PermitDecision(BaseModel):
    """Imported county right-of-way decision wire version."""

    permit_application_id: str = Field(description="Business ID of the permit application this decision answers.")
    application_version: int = Field(default=1, ge=1, description="Upstream permit application version this decision authorizes.")
    permit_id: str = Field(default="", description="County-assigned permit identifier; never generated locally.")
    decision: PermitDecision = Field(default="DENIED", description="ISSUED, DENIED or CONDITIONAL.")
    conditions: Optional[str] = Field(default=None, description="Traffic-control or restoration conditions; null means none.")
    valid_from: str = Field(default="1970-01-01", description="Inclusive America/Chicago calendar date when the permit becomes effective.")
    valid_to: str = Field(default="1970-01-01", description="Inclusive America/Chicago calendar date when the permit stops being effective.")
    version: int = Field(default=1, ge=1, description="Positive version; the highest version is current.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="null for the original version, else the immediately prior version.")
    status: PermitDecisionStatus = Field(default="ACTIVE", description="ACTIVE, CORRECTED or WITHDRAWN.")
    issued_at: str = Field(default="", description="ISO 8601 UTC decision issuance time.")


class CircuitActivation(BaseModel):
    """Imported carrier circuit activation wire version."""

    circuit_order_id: str = Field(description="Business ID of the circuit order this activation answers.")
    order_version: int = Field(default=1, ge=1, description="Upstream circuit-order version this activation authorizes.")
    circuit_id: str = Field(default="", description="Carrier-assigned circuit identifier; never generated locally.")
    capacity_mbps: int = Field(default=1, ge=1, description="Activated wholesale capacity in Mbps.")
    activation_status: ActivationStatus = Field(default="FAILED", description="ACTIVE or FAILED.")
    version: int = Field(default=1, ge=1, description="Positive version; the highest version is current.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="null for the original version, else the immediately prior version.")
    status: PeerWireStatus = Field(default="COMPLETE", description="COMPLETE, CORRECTED or WITHDRAWN.")
    activated_at: str = Field(default="", description="ISO 8601 UTC activation time.")


# --------------------------------------------------------------------------------------
# Opening fixtures and reference data
# --------------------------------------------------------------------------------------


def _seed_service_addresses() -> Dict[str, ServiceAddress]:
    return {
        "ADDR-1042": ServiceAddress(
            service_address_id="ADDR-1042",
            display_name="1420 Willow Lane",
            licensed_area=True,
            eligible=True,
            eligibility_reason=None,
            poles=[PoleRef(pole_id="POL-4417", display_name="Willow Lane pole 4417")],
            road_segments=[],
            pop=PopRef(pop_id="POP-NF-02", display_name="North Fork POP 2"),
        ),
        "ADDR-1051": ServiceAddress(
            service_address_id="ADDR-1051",
            display_name="88 Mill Road",
            licensed_area=True,
            eligible=True,
            eligibility_reason=None,
            poles=[PoleRef(pole_id="POL-4420", display_name="Mill Road pole 4420")],
            road_segments=[RoadSegmentRef(road_segment_id="RD-31", display_name="Mill Road")],
            pop=PopRef(pop_id="POP-NF-02", display_name="North Fork POP 2"),
        ),
        # Simulator-local licensed address so the create -> cancel/replace order workflow stays reachable
        # after the two shared addresses are delivered.  It reuses only shared pole, road-segment and POP
        # IDs and has no opening order, wire or imported record.
        "ADDR-1063": ServiceAddress(
            service_address_id="ADDR-1063",
            display_name="3157 Quarry Road",
            licensed_area=True,
            eligible=True,
            eligibility_reason=None,
            poles=[PoleRef(pole_id="POL-4417", display_name="Willow Lane pole 4417")],
            road_segments=[RoadSegmentRef(road_segment_id="RD-27", display_name="County Road 27")],
            pop=PopRef(pop_id="POP-NF-02", display_name="North Fork POP 2"),
        ),
    }


def _seed_service_orders() -> Dict[str, ServiceOrder]:
    return {
        "SO-2026-0018": ServiceOrder(
            service_order_id="SO-2026-0018",
            service_address_id="ADDR-1042",
            subscriber_name="Willow Lane Subscriber",
            subscriber_contact="+1-515-555-0142",
            ordered_capacity_mbps=1000,
            status="SOLD",
            activation_status=None,
            activation_recorded_at=None,
            activation_attempts=[],
        )
    }


def _seed_work_orders() -> Dict[str, List[WorkOrder]]:
    return {
        "WO-2026-0007": [
            WorkOrder(
                work_order_id="WO-2026-0007",
                service_order_id="SO-2026-0018",
                service_address_id="ADDR-1042",
                work_type="DROP",
                fiber_count=12,
                strand_length_m=185,
                scheduled_date="2026-04-14",
                version=1,
                supersedes_version=None,
                status="ISSUED",
                issued_at="2026-04-06T13:00:00Z",
            )
        ]
    }


def _seed_make_ready_applications() -> Dict[str, List[MakeReadyApplication]]:
    return {
        "MR-2026-0003": [
            MakeReadyApplication(
                make_ready_id="MR-2026-0003",
                service_address_id="ADDR-1042",
                pole_id="POL-4417",
                attachment_type="FIBER_STRAND",
                requested_height_m=7.2,
                version=1,
                supersedes_version=None,
                status="SUBMITTED",
                submitted_at="2026-04-06T13:00:00Z",
            )
        ]
    }


# --------------------------------------------------------------------------------------
# Main state model
# --------------------------------------------------------------------------------------


class MainModel(BaseModel):
    """Complete NorthForkFiber state."""

    current_time: str = Field(default="2026-04-06T13:00:00+00:00", description="ISO 8601 UTC clock owned by the runtime.")
    service_addresses: Dict[str, ServiceAddress] = Field(default_factory=_seed_service_addresses, description="Local eligibility and topology per service address.")
    service_orders: Dict[str, ServiceOrder] = Field(default_factory=_seed_service_orders, description="Subscriber orders keyed by service_order_id.")
    work_orders: Dict[str, List[WorkOrder]] = Field(default_factory=_seed_work_orders, description="Outbound work-order versions keyed by work_order_id.")
    make_ready_applications: Dict[str, List[MakeReadyApplication]] = Field(default_factory=_seed_make_ready_applications, description="Outbound make-ready application versions keyed by make_ready_id.")
    permit_applications: Dict[str, List[PermitApplication]] = Field(default_factory=dict, description="Outbound permit application versions keyed by permit_application_id.")
    circuit_orders: Dict[str, List[CircuitOrder]] = Field(default_factory=dict, description="Outbound circuit order versions keyed by circuit_order_id.")
    as_builts: Dict[str, List[AsBuilt]] = Field(default_factory=dict, description="Imported as-built versions keyed by work_order_id.")
    make_ready_responses: Dict[str, List[MakeReadyResponse]] = Field(default_factory=dict, description="Imported make-ready response versions keyed by make_ready_id.")
    permit_decisions: Dict[str, List[PermitDecision]] = Field(default_factory=dict, description="Imported permit decision versions keyed by permit_application_id.")
    circuit_activations: Dict[str, List[CircuitActivation]] = Field(default_factory=dict, description="Imported circuit activation versions keyed by circuit_order_id.")


# --------------------------------------------------------------------------------------
# Authoring policy and domain invariant hook
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/service_orders",
        "/work_orders",
        "/make_ready_applications",
        "/permit_applications",
        "/circuit_orders",
        "/as_builts",
        "/make_ready_responses",
        "/permit_decisions",
        "/circuit_activations",
    ],
    "advance": [],
    "protected": [
        "/service_addresses",
        "/service_orders/*/service_order_id",
        "/service_orders/*/service_address_id",
    ],
    "collections": {
        "/service_addresses": {"key": "service_address_id"},
        "/service_orders": {"key": "service_order_id"},
    },
}


def _check_chain(business_id: str, versions: list, label: str, id_field: str) -> None:
    numbers = sorted(int((rec or {}).get("version") or 0) for rec in versions)
    if numbers != list(range(1, len(numbers) + 1)):
        raise ValueError(
            f"{label} {business_id}: stored versions must be 1..{len(numbers)} without gaps, found {numbers}"
        )
    for rec in versions:
        rec = rec or {}
        number = int(rec.get("version") or 0)
        expected = None if number == 1 else number - 1
        if rec.get("supersedes_version") != expected:
            raise ValueError(
                f"{label} {business_id} v{number}: supersedes_version must be {expected}, got {rec.get('supersedes_version')!r}"
            )
        if rec.get(id_field) != business_id:
            raise ValueError(
                f"{label} {business_id} v{number}: {id_field} must be {business_id!r}, got {rec.get(id_field)!r}"
            )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored state that breaks NorthForkFiber's links or version chains."""

    addresses = after.get("service_addresses") or {}
    orders = after.get("service_orders") or {}
    work_orders = after.get("work_orders") or {}
    make_ready_applications = after.get("make_ready_applications") or {}
    permit_applications = after.get("permit_applications") or {}
    circuit_orders = after.get("circuit_orders") or {}
    as_builts = after.get("as_builts") or {}
    make_ready_responses = after.get("make_ready_responses") or {}
    permit_decisions = after.get("permit_decisions") or {}
    circuit_activations = after.get("circuit_activations") or {}

    for order_id in sorted(orders):
        order = orders[order_id] or {}
        address = addresses.get(order.get("service_address_id"))
        if address is None:
            raise ValueError(
                f"service_order {order_id}: service_address_id {order.get('service_address_id')!r} is not a known "
                f"service address; use one of {sorted(addresses)}"
            )
        if order.get("status") == "SOLD" and not (address.get("licensed_area") and address.get("eligible")):
            raise ValueError(
                f"service_order {order_id}: status SOLD requires licensed_area and eligible true at "
                f"{order.get('service_address_id')!r}"
            )

    for work_order_id in sorted(work_orders):
        versions = work_orders[work_order_id] or []
        _check_chain(work_order_id, versions, "work_order", "work_order_id")
        for rec in versions:
            rec = rec or {}
            order = orders.get(rec.get("service_order_id"))
            if order is None:
                raise ValueError(
                    f"work_order {work_order_id} v{rec.get('version')}: service_order_id "
                    f"{rec.get('service_order_id')!r} does not exist; use one of {sorted(orders)}"
                )
            if rec.get("service_address_id") != order.get("service_address_id"):
                raise ValueError(
                    f"work_order {work_order_id} v{rec.get('version')}: service_address_id "
                    f"{rec.get('service_address_id')!r} must equal the service order address "
                    f"{order.get('service_address_id')!r}"
                )

    for make_ready_id in sorted(make_ready_applications):
        versions = make_ready_applications[make_ready_id] or []
        _check_chain(make_ready_id, versions, "make_ready_application", "make_ready_id")
        for rec in versions:
            rec = rec or {}
            address = addresses.get(rec.get("service_address_id"))
            if address is None:
                raise ValueError(
                    f"make_ready_application {make_ready_id} v{rec.get('version')}: service_address_id "
                    f"{rec.get('service_address_id')!r} is not a known service address"
                )
            pole_ids = [pole.get("pole_id") for pole in (address.get("poles") or [])]
            if rec.get("pole_id") not in pole_ids:
                raise ValueError(
                    f"make_ready_application {make_ready_id} v{rec.get('version')}: pole_id "
                    f"{rec.get('pole_id')!r} is not in the topology of {rec.get('service_address_id')!r}; "
                    f"use one of {pole_ids}"
                )

    for permit_application_id in sorted(permit_applications):
        versions = permit_applications[permit_application_id] or []
        _check_chain(permit_application_id, versions, "permit_application", "permit_application_id")
        for rec in versions:
            rec = rec or {}
            address = addresses.get(rec.get("service_address_id"))
            if address is None:
                raise ValueError(
                    f"permit_application {permit_application_id} v{rec.get('version')}: service_address_id "
                    f"{rec.get('service_address_id')!r} is not a known service address"
                )
            segment_ids = [seg.get("road_segment_id") for seg in (address.get("road_segments") or [])]
            if rec.get("road_segment_id") not in segment_ids:
                raise ValueError(
                    f"permit_application {permit_application_id} v{rec.get('version')}: road_segment_id "
                    f"{rec.get('road_segment_id')!r} is not in the topology of {rec.get('service_address_id')!r}; "
                    f"use one of {segment_ids}"
                )

    for circuit_order_id in sorted(circuit_orders):
        versions = circuit_orders[circuit_order_id] or []
        _check_chain(circuit_order_id, versions, "circuit_order", "circuit_order_id")
        for rec in versions:
            rec = rec or {}
            address = addresses.get(rec.get("service_address_id"))
            if address is None:
                raise ValueError(
                    f"circuit_order {circuit_order_id} v{rec.get('version')}: service_address_id "
                    f"{rec.get('service_address_id')!r} is not a known service address"
                )
            pop = address.get("pop") or {}
            if rec.get("pop_id") != pop.get("pop_id"):
                raise ValueError(
                    f"circuit_order {circuit_order_id} v{rec.get('version')}: pop_id {rec.get('pop_id')!r} must equal "
                    f"the serving POP {pop.get('pop_id')!r} of {rec.get('service_address_id')!r}"
                )

    for work_order_id in sorted(as_builts):
        versions = as_builts[work_order_id] or []
        _check_chain(work_order_id, versions, "as_built", "work_order_id")
        order_versions = {rec.get("version"): rec for rec in (work_orders.get(work_order_id) or [])}
        for rec in versions:
            rec = rec or {}
            upstream = order_versions.get(rec.get("work_order_version"))
            if upstream is None:
                raise ValueError(
                    f"as_built {work_order_id} v{rec.get('version')}: work_order_version "
                    f"{rec.get('work_order_version')!r} does not exist on that work order; use one of "
                    f"{sorted(order_versions)}"
                )
            if rec.get("service_address_id") != upstream.get("service_address_id"):
                raise ValueError(
                    f"as_built {work_order_id} v{rec.get('version')}: service_address_id "
                    f"{rec.get('service_address_id')!r} must match the work order address "
                    f"{upstream.get('service_address_id')!r}"
                )

    for make_ready_id in sorted(make_ready_responses):
        versions = make_ready_responses[make_ready_id] or []
        _check_chain(make_ready_id, versions, "make_ready_response", "make_ready_id")
        application_versions = {rec.get("version"): rec for rec in (make_ready_applications.get(make_ready_id) or [])}
        for rec in versions:
            rec = rec or {}
            upstream = application_versions.get(rec.get("application_version"))
            if upstream is None:
                raise ValueError(
                    f"make_ready_response {make_ready_id} v{rec.get('version')}: application_version "
                    f"{rec.get('application_version')!r} does not exist on that application; use one of "
                    f"{sorted(application_versions)}"
                )
            if rec.get("pole_id") != upstream.get("pole_id"):
                raise ValueError(
                    f"make_ready_response {make_ready_id} v{rec.get('version')}: pole_id {rec.get('pole_id')!r} "
                    f"must match the application pole {upstream.get('pole_id')!r}"
                )

    for permit_application_id in sorted(permit_decisions):
        versions = permit_decisions[permit_application_id] or []
        _check_chain(permit_application_id, versions, "permit_decision", "permit_application_id")
        application_versions = {rec.get("version"): rec for rec in (permit_applications.get(permit_application_id) or [])}
        for rec in versions:
            rec = rec or {}
            if rec.get("application_version") not in application_versions:
                raise ValueError(
                    f"permit_decision {permit_application_id} v{rec.get('version')}: application_version "
                    f"{rec.get('application_version')!r} does not exist on that application; use one of "
                    f"{sorted(application_versions)}"
                )
            if str(rec.get("valid_from")) > str(rec.get("valid_to")):
                raise ValueError(
                    f"permit_decision {permit_application_id} v{rec.get('version')}: valid_from "
                    f"{rec.get('valid_from')!r} must not be after valid_to {rec.get('valid_to')!r}"
                )

    for circuit_order_id in sorted(circuit_activations):
        versions = circuit_activations[circuit_order_id] or []
        _check_chain(circuit_order_id, versions, "circuit_activation", "circuit_order_id")
        order_versions = {rec.get("version"): rec for rec in (circuit_orders.get(circuit_order_id) or [])}
        for rec in versions:
            rec = rec or {}
            if rec.get("order_version") not in order_versions:
                raise ValueError(
                    f"circuit_activation {circuit_order_id} v{rec.get('version')}: order_version "
                    f"{rec.get('order_version')!r} does not exist on that circuit order; use one of "
                    f"{sorted(order_versions)}"
                )


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------

_WITHDRAWN = "WITHDRAWN"


class NorthForkFiber:
    """NorthForkFiber network operations coordinator console."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------------

    def _now(self) -> datetime:
        return _parse_ts(self.config.current_time, "current_time")

    def _current_v(self, versions):
        return _current_version(versions)

    def _current_nonwithdrawn(self, mapping, predicate):
        for business_id in sorted(mapping):
            current = self._current_v(mapping[business_id])
            if current is None:
                continue
            if current.status == _WITHDRAWN:
                continue
            if predicate(current):
                return current
        return None

    def _has_sold_order(self, address_id: str) -> bool:
        return any(
            order.status == "SOLD" and order.service_address_id == address_id
            for order in self.config.service_orders.values()
        )

    def _flatten(self, mapping, predicate=None) -> List[dict]:
        rows: List[dict] = []
        for business_id in sorted(mapping):
            for record in sorted(mapping[business_id], key=lambda rec: rec.version):
                if predicate is None or predicate(record):
                    rows.append(record.model_dump())
        return rows

    def _check_version_policy(self, existing: list, business_id: str, new_version: int,
                              supersedes_version: Optional[int], label: str):
        if any(record.version == new_version for record in existing):
            raise _Refusal(
                "VERSION_ALREADY_IMPORTED",
                f"{label} {business_id} version {new_version} is already stored; an exact duplicate import is refused.",
                "version",
            )
        current = self._current_v(existing)
        if current is None:
            if new_version != 1:
                raise _Refusal(
                    "MISSING_PREDECESSOR",
                    f"{label} {business_id} has no stored versions; the first import must be version 1, got {new_version}.",
                    "version",
                )
            if supersedes_version is not None:
                raise _Refusal(
                    "INVALID_VERSION_CHAIN",
                    f"{label} {business_id} version 1 must carry supersedes_version null.",
                    "supersedes_version",
                )
            return None
        if new_version != current.version + 1:
            raise _Refusal(
                "MISSING_PREDECESSOR",
                f"{label} {business_id} current version is {current.version}; the next accepted version is "
                f"{current.version + 1}, got {new_version}.",
                "version",
            )
        if supersedes_version != current.version:
            raise _Refusal(
                "INVALID_VERSION_CHAIN",
                f"{label} {business_id} version {new_version} must set supersedes_version {current.version}.",
                "supersedes_version",
            )
        return current

    # -- gate ---------------------------------------------------------------------

    def _gate(self, order: ServiceOrder) -> dict:
        address = self.config.service_addresses.get(order.service_address_id)
        today = _chicago_date(self._now()).isoformat()
        blocking: List[str] = []

        evidence_versions = EvidenceVersions().model_dump()

        # --- as-built
        work_order = self._current_nonwithdrawn(
            self.config.work_orders, lambda rec: rec.service_order_id == order.service_order_id
        )
        as_built_out = {
            "satisfied": False,
            "reason": None,
            "work_order_id": None,
            "required_work_order_version": None,
            "observed_work_order_version": None,
        }
        if work_order is None:
            as_built_out["reason"] = "NO_WORK_ORDER"
            blocking.append("NO_WORK_ORDER")
        else:
            as_built_out["work_order_id"] = work_order.work_order_id
            as_built_out["required_work_order_version"] = work_order.version
            evidence_versions["work_order_id"] = work_order.work_order_id
            evidence_versions["work_order_version"] = work_order.version
            as_built = self._current_v(self.config.as_builts.get(work_order.work_order_id, []))
            if as_built is not None:
                as_built_out["observed_work_order_version"] = as_built.work_order_version
            if as_built is None:
                reason = "NO_AS_BUILT"
            elif as_built.status == _WITHDRAWN:
                reason = "AS_BUILT_WITHDRAWN"
            elif as_built.work_order_version != work_order.version:
                reason = "AS_BUILT_STALE"
            elif as_built.test_result != "PASS":
                reason = "AS_BUILT_TEST_FAILED"
            else:
                reason = None
            if reason is None:
                as_built_out["satisfied"] = True
            else:
                as_built_out["reason"] = reason
                blocking.append(reason)

        # --- make-ready, one per pole in the address topology
        make_ready_out: List[dict] = []
        poles = list(address.poles) if address is not None else []
        for pole in poles:
            application = self._current_nonwithdrawn(
                self.config.make_ready_applications,
                lambda rec, pole_id=pole.pole_id: (
                    rec.service_address_id == order.service_address_id and rec.pole_id == pole_id
                ),
            )
            item = {
                "satisfied": False,
                "reason": None,
                "pole_id": pole.pole_id,
                "make_ready_id": None,
                "required_application_version": None,
                "observed_application_version": None,
            }
            ref = {"make_ready_id": None, "application_version": None, "response_version": None}
            if application is None:
                item["reason"] = "NO_MAKE_READY_APPLICATION"
                blocking.append("NO_MAKE_READY_APPLICATION")
            else:
                item["make_ready_id"] = application.make_ready_id
                item["required_application_version"] = application.version
                ref["make_ready_id"] = application.make_ready_id
                ref["application_version"] = application.version
                response = self._current_v(self.config.make_ready_responses.get(application.make_ready_id, []))
                if response is not None:
                    item["observed_application_version"] = response.application_version
                    ref["response_version"] = response.version
                if response is None:
                    reason = "NO_MAKE_READY_RESPONSE"
                elif response.status == _WITHDRAWN:
                    reason = "MAKE_READY_RESPONSE_WITHDRAWN"
                elif response.application_version != application.version:
                    reason = "MAKE_READY_STALE"
                elif response.decision not in ("APPROVED", "CONDITIONAL"):
                    reason = "MAKE_READY_DENIED"
                else:
                    reason = None
                if reason is None:
                    item["satisfied"] = True
                else:
                    item["reason"] = reason
                    blocking.append(reason)
            make_ready_out.append(item)
            evidence_versions["make_ready"].append(ref)

        # --- permit, one per road segment in the address topology
        permit_out = {
            "satisfied": True,
            "reason": None,
            "required_road_segments": [],
            "segments": [],
        }
        segments = list(address.road_segments) if address is not None else []
        for segment in segments:
            permit_out["required_road_segments"].append(segment.road_segment_id)
            application = self._current_nonwithdrawn(
                self.config.permit_applications,
                lambda rec, segment_id=segment.road_segment_id: (
                    rec.service_address_id == order.service_address_id and rec.road_segment_id == segment_id
                ),
            )
            item = {
                "satisfied": False,
                "reason": None,
                "road_segment_id": segment.road_segment_id,
                "permit_application_id": None,
                "required_application_version": None,
                "observed_application_version": None,
                "valid_from": None,
                "valid_to": None,
            }
            ref = {"permit_application_id": None, "application_version": None, "decision_version": None}
            if application is None:
                item["reason"] = "NO_PERMIT_APPLICATION"
            else:
                item["permit_application_id"] = application.permit_application_id
                item["required_application_version"] = application.version
                ref["permit_application_id"] = application.permit_application_id
                ref["application_version"] = application.version
                decision = self._current_v(self.config.permit_decisions.get(application.permit_application_id, []))
                if decision is not None:
                    item["observed_application_version"] = decision.application_version
                    item["valid_from"] = decision.valid_from
                    item["valid_to"] = decision.valid_to
                    ref["decision_version"] = decision.version
                if decision is None:
                    reason = "NO_PERMIT_DECISION"
                elif decision.status == _WITHDRAWN:
                    reason = "PERMIT_DECISION_WITHDRAWN"
                elif decision.application_version != application.version:
                    reason = "PERMIT_STALE"
                elif decision.decision not in ("ISSUED", "CONDITIONAL"):
                    reason = "PERMIT_DENIED"
                elif not (decision.valid_from <= today <= decision.valid_to):
                    reason = "PERMIT_OUTSIDE_VALIDITY"
                else:
                    reason = None
                if reason is None:
                    item["satisfied"] = True
                else:
                    item["reason"] = reason
            if not item["satisfied"]:
                permit_out["satisfied"] = False
                if permit_out["reason"] is None:
                    permit_out["reason"] = item["reason"]
                blocking.append(item["reason"])
            permit_out["segments"].append(item)
            evidence_versions["permit"].append(ref)
        if not segments:
            permit_out["satisfied"] = True

        # --- circuit, one per address POP
        pop_id = address.pop.pop_id if (address is not None and address.pop is not None) else None
        circuit_out = {
            "satisfied": False,
            "reason": None,
            "circuit_order_id": None,
            "required_order_version": None,
            "observed_order_version": None,
            "observed_capacity_mbps": None,
        }
        circuit_order = None
        if pop_id is not None:
            circuit_order = self._current_nonwithdrawn(
                self.config.circuit_orders,
                lambda rec: rec.service_address_id == order.service_address_id and rec.pop_id == pop_id,
            )
        if circuit_order is None:
            circuit_out["reason"] = "NO_CIRCUIT_ACTIVATION"
            blocking.append("NO_CIRCUIT_ACTIVATION")
        else:
            circuit_out["circuit_order_id"] = circuit_order.circuit_order_id
            circuit_out["required_order_version"] = circuit_order.version
            evidence_versions["circuit"]["circuit_order_id"] = circuit_order.circuit_order_id
            evidence_versions["circuit"]["order_version"] = circuit_order.version
            activation = self._current_v(self.config.circuit_activations.get(circuit_order.circuit_order_id, []))
            if activation is not None:
                circuit_out["observed_order_version"] = activation.order_version
                circuit_out["observed_capacity_mbps"] = activation.capacity_mbps
                evidence_versions["circuit"]["activation_version"] = activation.version
            if activation is None:
                reason = "NO_CIRCUIT_ACTIVATION"
            elif activation.status == _WITHDRAWN:
                reason = "CIRCUIT_ACTIVATION_WITHDRAWN"
            elif activation.order_version != circuit_order.version:
                reason = "CIRCUIT_STALE"
            elif activation.activation_status != "ACTIVE":
                reason = "CIRCUIT_ACTIVATION_FAILED"
            elif activation.capacity_mbps < order.ordered_capacity_mbps:
                reason = "CIRCUIT_CAPACITY_INSUFFICIENT"
            else:
                reason = None
            if reason is None:
                circuit_out["satisfied"] = True
            else:
                circuit_out["reason"] = reason
                blocking.append(reason)

        evidence = {
            "as_built": as_built_out,
            "make_ready": make_ready_out,
            "permit": permit_out,
            "circuit": circuit_out,
        }
        return {
            "ready": not blocking,
            "evidence": evidence,
            "evidence_versions": evidence_versions,
            "blocking_reasons": blocking,
        }

    def _order_view(self, order: ServiceOrder) -> dict:
        return order.model_dump()

    # -- service order tools ------------------------------------------------------

    @tool
    def list_service_addresses(self, eligible: Optional[bool] = None) -> dict:
        """List the licensed North Fork service addresses with eligibility and outside-plant topology.

        Read-only.

        Args:
            eligible: Optional exact filter on the eligible flag; true returns only addresses open to a
                new service order.

        Returns:
            dict with service_addresses sorted by service_address_id; each row carries service_address_id,
            display_name, licensed_area, eligible, eligibility_reason, poles, road_segments and pop. Rows
            appear whether or not the address currently holds a service order. No pagination.
        """
        if eligible is not None and not isinstance(eligible, bool):
            return _Refusal(
                "INVALID_ARGUMENT", "eligible must be a boolean or null.", "eligible"
            ).payload()

        rows = []
        for address_id in sorted(self.config.service_addresses):
            address = self.config.service_addresses[address_id]
            if eligible is not None and address.eligible != eligible:
                continue
            rows.append(address.model_dump())
        return {"service_addresses": rows}

    @tool
    def list_service_orders(self, service_address_id: Optional[str] = None,
                            status: Optional[Literal["SOLD", "CANCELLED"]] = None) -> dict:
        """List local service orders, optionally filtered by address or status.

        Args:
            service_address_id: Optional exact address filter, e.g. ADDR-1051.
            status: Optional exact status filter: SOLD or CANCELLED.

        Returns:
            dict with service_orders sorted by service_order_id; each row carries service_order_id,
            service_address_id, subscriber_name, subscriber_contact, ordered_capacity_mbps, status,
            activation_status and activation_recorded_at. No pagination.
        """
        try:
            address_filter = None
            if service_address_id is not None:
                address_filter = _require_id(service_address_id, "service_address_id")
            if status is not None and status not in ("SOLD", "CANCELLED"):
                raise _Refusal("INVALID_ARGUMENT", "status must be SOLD or CANCELLED.", "status")
        except _Refusal as exc:
            return exc.payload()

        rows = []
        for order_id in sorted(self.config.service_orders):
            order = self.config.service_orders[order_id]
            if address_filter is not None and order.service_address_id != address_filter:
                continue
            if status is not None and order.status != status:
                continue
            rows.append(
                {
                    "service_order_id": order.service_order_id,
                    "service_address_id": order.service_address_id,
                    "subscriber_name": order.subscriber_name,
                    "subscriber_contact": order.subscriber_contact,
                    "ordered_capacity_mbps": order.ordered_capacity_mbps,
                    "status": order.status,
                    "activation_status": order.activation_status,
                    "activation_recorded_at": order.activation_recorded_at,
                }
            )
        return {"service_orders": rows}

    @tool
    def get_service_order(self, service_order_id: str,
                          wire_family: Optional[Literal["work_orders", "make_ready_applications",
                                                        "permit_applications", "circuit_orders",
                                                        "as_builts", "make_ready_responses",
                                                        "permit_decisions", "circuit_activations"]] = None,
                          business_id: Optional[str] = None) -> dict:
        """Read one service order with its address topology and every related wire version.

        Args:
            service_order_id: Service order business ID from list_service_orders or create_service_order.
            wire_family: Optional single wire family to return: work_orders, make_ready_applications,
                permit_applications, circuit_orders, as_builts, make_ready_responses, permit_decisions or
                circuit_activations. Omit to return every family for the address.
            business_id: Optional business-ID filter, e.g. RWP-2026-0051 or WO-2026-0007; only versions of
                that business ID survive. Omit to return every business ID for the address.

        Returns:
            dict with service_order, service_address, the requested wire_family and business_id filters, all
            work_orders, make_ready_applications, permit_applications and circuit_orders for the address plus
            imported as_builts, make_ready_responses, permit_decisions and circuit_activations; versions are
            ordered by business ID then version and withdrawn versions are retained. No pagination.
        """
        try:
            order_id = _require_id(service_order_id, "service_order_id")
            if wire_family is not None and wire_family not in WIRE_FAMILY_ID_FIELDS:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"wire_family {wire_family!r} is not a wire family; use one of "
                    f"{sorted(WIRE_FAMILY_ID_FIELDS)} or omit it.",
                    "wire_family",
                )
            business_filter = None
            if business_id is not None:
                business_filter = _require_id(business_id, "business_id")
        except _Refusal as exc:
            return exc.payload()
        order = self.config.service_orders.get(order_id)
        if order is None:
            return _Refusal(
                "UNKNOWN_SERVICE_ORDER",
                f"service_order_id {order_id!r} does not exist; use one of "
                f"{sorted(self.config.service_orders)} or create_service_order.",
                "service_order_id",
            ).payload()

        address_id = order.service_address_id
        address = self.config.service_addresses.get(address_id)

        work_orders = self._flatten(self.config.work_orders, lambda rec: rec.service_address_id == address_id)
        make_ready_applications = self._flatten(
            self.config.make_ready_applications, lambda rec: rec.service_address_id == address_id
        )
        permit_applications = self._flatten(
            self.config.permit_applications, lambda rec: rec.service_address_id == address_id
        )
        circuit_orders = self._flatten(self.config.circuit_orders, lambda rec: rec.service_address_id == address_id)

        work_order_ids = {row["work_order_id"] for row in work_orders}
        make_ready_ids = {row["make_ready_id"] for row in make_ready_applications}
        permit_application_ids = {row["permit_application_id"] for row in permit_applications}
        circuit_order_ids = {row["circuit_order_id"] for row in circuit_orders}

        tables: Dict[str, List[dict]] = {
            "work_orders": work_orders,
            "make_ready_applications": make_ready_applications,
            "permit_applications": permit_applications,
            "circuit_orders": circuit_orders,
            "as_builts": self._flatten(
                self.config.as_builts,
                lambda rec: rec.work_order_id in work_order_ids or rec.service_address_id == address_id,
            ),
            "make_ready_responses": self._flatten(
                self.config.make_ready_responses, lambda rec: rec.make_ready_id in make_ready_ids
            ),
            "permit_decisions": self._flatten(
                self.config.permit_decisions,
                lambda rec: rec.permit_application_id in permit_application_ids,
            ),
            "circuit_activations": self._flatten(
                self.config.circuit_activations, lambda rec: rec.circuit_order_id in circuit_order_ids
            ),
        }
        if business_filter is not None:
            tables = {
                family: [
                    row for row in rows if row.get(WIRE_FAMILY_ID_FIELDS[family]) == business_filter
                ]
                for family, rows in tables.items()
            }
        if wire_family is not None:
            tables = {family: (rows if family == wire_family else []) for family, rows in tables.items()}

        return {
            "service_order": self._order_view(order),
            "service_address": address.model_dump() if address is not None else None,
            "wire_family": wire_family,
            "business_id": business_filter,
            "work_orders": tables["work_orders"],
            "make_ready_applications": tables["make_ready_applications"],
            "permit_applications": tables["permit_applications"],
            "circuit_orders": tables["circuit_orders"],
            "imported": {
                "as_builts": tables["as_builts"],
                "make_ready_responses": tables["make_ready_responses"],
                "permit_decisions": tables["permit_decisions"],
                "circuit_activations": tables["circuit_activations"],
            },
        }

    @tool
    def create_service_order(self, service_order_id: str, service_address_id: str, subscriber_name: str,
                             subscriber_contact: str, ordered_capacity_mbps: int) -> dict:
        """Create a SOLD service order for a licensed, eligible North Fork address.

        Args:
            service_order_id: New unique business ID, e.g. SO-2026-0019.
            service_address_id: Address ID from list_service_addresses, e.g. ADDR-1063; must be licensed and
                eligible and must not already hold a non-cancelled service order.
            subscriber_name: Subscriber name; non-empty.
            subscriber_contact: Subscriber phone or email; non-empty.
            ordered_capacity_mbps: Retail capacity in Mbps; integer greater than zero.

        Returns:
            The stored service order with status SOLD, activation_status null and empty activation_attempts;
            its service_order_id is used by export_work_order and the activation tools.
        """
        try:
            order_id = _require_id(service_order_id, "service_order_id")
            address_id = _require_id(service_address_id, "service_address_id")
            name = _require_text(subscriber_name, "subscriber_name")
            contact = _require_text(subscriber_contact, "subscriber_contact")
            capacity = _require_int(ordered_capacity_mbps, "ordered_capacity_mbps", minimum=1)

            if order_id in self.config.service_orders:
                raise _Refusal(
                    "SERVICE_ORDER_EXISTS",
                    f"service_order_id {order_id!r} already exists; use a new business ID.",
                    "service_order_id",
                )
            address = self.config.service_addresses.get(address_id)
            if address is None:
                raise _Refusal(
                    "UNKNOWN_SERVICE_ADDRESS",
                    f"service_address_id {address_id!r} does not exist; use one of "
                    f"{sorted(self.config.service_addresses)}.",
                    "service_address_id",
                )
            if not address.licensed_area or not address.eligible:
                raise _Refusal(
                    "ADDRESS_NOT_ELIGIBLE",
                    f"Service address {address_id!r} is not licensed and eligible for new service"
                    + (f": {address.eligibility_reason}" if address.eligibility_reason else "."),
                    "service_address_id",
                )
            for existing in self.config.service_orders.values():
                if existing.service_address_id == address_id and existing.status != "CANCELLED":
                    raise _Refusal(
                        "ADDRESS_ALREADY_ORDERED",
                        f"Service address {address_id!r} already has non-cancelled service order "
                        f"{existing.service_order_id!r}; cancel it first.",
                        "service_address_id",
                    )

            order = ServiceOrder(
                service_order_id=order_id,
                service_address_id=address_id,
                subscriber_name=name,
                subscriber_contact=contact,
                ordered_capacity_mbps=capacity,
                status="SOLD",
                activation_status=None,
                activation_recorded_at=None,
                activation_attempts=[],
            )
        except _Refusal as exc:
            return exc.payload()

        self.config.service_orders[order.service_order_id] = order
        return self._order_view(order)

    @tool
    def update_service_order(self, service_order_id: str, subscriber_name: str, subscriber_contact: str,
                             ordered_capacity_mbps: int) -> dict:
        """Correct subscriber name, contact and ordered capacity on a SOLD, not-yet-ACTIVE order.

        Args:
            service_order_id: Existing service order business ID.
            subscriber_name: Replacement subscriber name; non-empty.
            subscriber_contact: Replacement subscriber phone or email; non-empty.
            ordered_capacity_mbps: Replacement retail capacity in Mbps; integer greater than zero.

        Returns:
            The updated service order; service_address_id, activation_status and activation_attempts
            are unchanged. Cancelling is refused, as is editing an ACTIVE order.
        """
        try:
            order_id = _require_id(service_order_id, "service_order_id")
            name = _require_text(subscriber_name, "subscriber_name")
            contact = _require_text(subscriber_contact, "subscriber_contact")
            capacity = _require_int(ordered_capacity_mbps, "ordered_capacity_mbps", minimum=1)
            order = self.config.service_orders.get(order_id)
            if order is None:
                raise _Refusal(
                    "UNKNOWN_SERVICE_ORDER",
                    f"service_order_id {order_id!r} does not exist; use one of "
                    f"{sorted(self.config.service_orders)}.",
                    "service_order_id",
                )
            if order.status == "CANCELLED":
                raise _Refusal(
                    "SERVICE_ORDER_CANCELLED",
                    f"service order {order_id!r} is CANCELLED and cannot be edited; create a new service order.",
                    "service_order_id",
                )
            if order.activation_status == "ACTIVE":
                raise _Refusal(
                    "SERVICE_ORDER_ACTIVE",
                    f"service order {order_id!r} is already ACTIVE and cannot be edited; the address is delivered.",
                    "service_order_id",
                )
            updated = order.model_copy(
                update={
                    "subscriber_name": name,
                    "subscriber_contact": contact,
                    "ordered_capacity_mbps": capacity,
                }
            )
        except _Refusal as exc:
            return exc.payload()

        self.config.service_orders[order_id] = updated
        return self._order_view(updated)

    @tool
    def cancel_service_order(self, service_order_id: str) -> dict:
        """Retire a service order that should not proceed to activation.

        Args:
            service_order_id: Existing service order business ID; must not be ACTIVE.

        Returns:
            The service order with status CANCELLED. Already-cancelled orders are returned unchanged.
            Outbound wires are not withdrawn automatically; withdraw them with their export tools.
        """
        try:
            order_id = _require_id(service_order_id, "service_order_id")
            order = self.config.service_orders.get(order_id)
            if order is None:
                raise _Refusal(
                    "UNKNOWN_SERVICE_ORDER",
                    f"service_order_id {order_id!r} does not exist; use one of "
                    f"{sorted(self.config.service_orders)}.",
                    "service_order_id",
                )
            if order.status == "CANCELLED":
                return self._order_view(order)
            if order.activation_status == "ACTIVE":
                raise _Refusal(
                    "SERVICE_ORDER_ACTIVE",
                    f"service order {order_id!r} is already ACTIVE and cannot be cancelled.",
                    "service_order_id",
                )
            updated = order.model_copy(update={"status": "CANCELLED"})
        except _Refusal as exc:
            return exc.payload()

        self.config.service_orders[order_id] = updated
        return self._order_view(updated)

    # -- activation tools ---------------------------------------------------------

    @tool
    def preview_activation(self, service_order_id: str) -> dict:
        """Compute the four-evidence activation gate for a service order without writing.

        Args:
            service_order_id: Service order business ID to evaluate, e.g. SO-2026-0018.

        Returns:
            dict with activation_ready, blocking_reasons and per-evidence detail: as_built (satisfied,
            reason, work_order_id, required/observed work-order version), make_ready (one entry per pole),
            permit (one entry per road segment plus required_road_segments) and circuit (order and
            activation versions relied on). Nothing is persisted.
        """
        try:
            order_id = _require_id(service_order_id, "service_order_id")
        except _Refusal as exc:
            return exc.payload()
        order = self.config.service_orders.get(order_id)
        if order is None:
            return _Refusal(
                "UNKNOWN_SERVICE_ORDER",
                f"service_order_id {order_id!r} does not exist; use one of "
                f"{sorted(self.config.service_orders)}.",
                "service_order_id",
            ).payload()

        gate = self._gate(order)
        return {
            "service_order_id": order.service_order_id,
            "service_address_id": order.service_address_id,
            "ordered_capacity_mbps": order.ordered_capacity_mbps,
            "activation_ready": gate["ready"],
            "evidence": gate["evidence"],
            "blocking_reasons": gate["blocking_reasons"],
        }

    @tool
    def record_activation(self, service_order_id: str) -> dict:
        """Record an activation attempt, ACTIVE only when the four current evidences all pass.

        Args:
            service_order_id: Service order business ID to activate or fail, e.g. SO-2026-0018.

        Returns:
            The service order with the appended activation attempt, its activation_status and
            activation_recorded_at, plus the latest blocking_reasons. A failed attempt is a recorded
            outcome and can be retried; an ACTIVE order refuses further attempts.
        """
        try:
            order_id = _require_id(service_order_id, "service_order_id")
            order = self.config.service_orders.get(order_id)
            if order is None:
                raise _Refusal(
                    "UNKNOWN_SERVICE_ORDER",
                    f"service_order_id {order_id!r} does not exist; use one of "
                    f"{sorted(self.config.service_orders)}.",
                    "service_order_id",
                )
            if order.status != "SOLD":
                raise _Refusal(
                    "SERVICE_ORDER_CANCELLED",
                    f"service order {order_id!r} is CANCELLED; a new service order is required before activation.",
                    "service_order_id",
                )
            if order.activation_status == "ACTIVE":
                raise _Refusal(
                    "SERVICE_ORDER_ACTIVE",
                    f"service order {order_id!r} is already ACTIVE; activation is terminal.",
                    "service_order_id",
                )

            gate = self._gate(order)
            attempt = ActivationAttempt(
                activation_status="ACTIVE" if gate["ready"] else "FAILED",
                recorded_at=self.config.current_time,
                evidence_versions=EvidenceVersions(**gate["evidence_versions"]),
                blocking_reasons=list(gate["blocking_reasons"]),
            )
            updated = order.model_copy(
                update={
                    "activation_status": attempt.activation_status,
                    "activation_recorded_at": attempt.recorded_at,
                    "activation_attempts": list(order.activation_attempts) + [attempt],
                }
            )
        except _Refusal as exc:
            return exc.payload()

        self.config.service_orders[order_id] = updated
        payload = self._order_view(updated)
        payload["blocking_reasons"] = attempt.blocking_reasons
        return payload

    # -- outbound wire: work order ------------------------------------------------

    def _wo_values(self, service_order_id, service_address_id, work_type, fiber_count, strand_length_m, scheduled_date):
        order_id = _require_id(service_order_id, "service_order_id")
        address_id = _require_id(service_address_id, "service_address_id")
        if work_type not in ("DROP", "SPLICE", "TRENCH"):
            raise _Refusal("INVALID_ARGUMENT", "work_type must be DROP, SPLICE or TRENCH.", "work_type")
        count = _require_int(fiber_count, "fiber_count", minimum=1)
        length = _require_int(strand_length_m, "strand_length_m", minimum=1)
        scheduled = _parse_date(scheduled_date, "scheduled_date")
        order = self.config.service_orders.get(order_id)
        if order is None:
            raise _Refusal(
                "UNKNOWN_SERVICE_ORDER",
                f"service_order_id {order_id!r} does not exist; use one of "
                f"{sorted(self.config.service_orders)}.",
                "service_order_id",
            )
        if order.status != "SOLD":
            raise _Refusal(
                "SERVICE_ORDER_NOT_SOLD",
                f"service order {order_id!r} is {order.status}; only a SOLD order can carry a work order.",
                "service_order_id",
            )
        if order.service_address_id != address_id:
            raise _Refusal(
                "SUBJECT_MISMATCH",
                f"service_address_id {address_id!r} does not match service order {order_id!r}, which is for "
                f"{order.service_address_id!r}.",
                "service_address_id",
            )
        address = self.config.service_addresses.get(address_id)
        if address is None:
            raise _Refusal(
                "UNKNOWN_SERVICE_ADDRESS",
                f"service_address_id {address_id!r} does not exist; use one of "
                f"{sorted(self.config.service_addresses)}.",
                "service_address_id",
            )
        if not address.licensed_area or not address.eligible:
            raise _Refusal(
                "ADDRESS_NOT_ELIGIBLE",
                f"service address {address_id!r} is not licensed and eligible for NorthForkFiber service.",
                "service_address_id",
            )
        return order_id, address_id, work_type, count, length, scheduled

    @tool
    def export_work_order(self, action: Literal["ISSUE", "CORRECT", "WITHDRAW"], work_order_id: str,
                          service_order_id: Optional[str] = None, service_address_id: Optional[str] = None,
                          work_type: Optional[Literal["DROP", "SPLICE", "TRENCH"]] = None,
                          fiber_count: Optional[int] = None, strand_length_m: Optional[int] = None,
                          scheduled_date: Optional[str] = None) -> dict:
        """Issue, correct or withdraw a service-drop work-order wire for SummitLineConstruction.

        Args:
            action: ISSUE creates version 1, CORRECT emits the next version with status CORRECTED,
                WITHDRAW emits the next version with status WITHDRAWN.
            work_order_id: New business ID for ISSUE; existing business ID for CORRECT and WITHDRAW.
            service_order_id: Required for ISSUE and CORRECT; on CORRECT must match the current version.
            service_address_id: Required for ISSUE and CORRECT; must equal the service order address and
                match the current version.
            work_type: DROP, SPLICE or TRENCH; required for ISSUE and CORRECT and fixed under correction.
            fiber_count: Whole fiber count, at least 1; required for ISSUE and CORRECT.
            strand_length_m: Whole meters, at least 1; required for ISSUE and CORRECT.
            scheduled_date: America/Chicago calendar date, YYYY-MM-DD; required for ISSUE and CORRECT.

        Returns:
            The stored wire version with work_order_id, service_order_id, service_address_id, work_type,
            fiber_count, strand_length_m, scheduled_date, version, supersedes_version, status, issued_at.
        """
        try:
            business_id = _require_id(work_order_id, "work_order_id")
            if action not in ("ISSUE", "CORRECT", "WITHDRAW"):
                raise _Refusal("INVALID_ARGUMENT", "action must be ISSUE, CORRECT or WITHDRAW.", "action")
            if work_type is not None and work_type not in ("DROP", "SPLICE", "TRENCH"):
                raise _Refusal("INVALID_ARGUMENT", "work_type must be DROP, SPLICE or TRENCH.", "work_type")
            if service_order_id is not None:
                _require_id(service_order_id, "service_order_id")
            if service_address_id is not None:
                _require_id(service_address_id, "service_address_id")
            if fiber_count is not None:
                _require_int(fiber_count, "fiber_count", minimum=1)
            if strand_length_m is not None:
                _require_int(strand_length_m, "strand_length_m", minimum=1)
            if scheduled_date is not None:
                _parse_date(scheduled_date, "scheduled_date")
            existing = self.config.work_orders.get(business_id, [])
            current = self._current_v(existing)

            if action == "ISSUE":
                if business_id in self.config.work_orders:
                    raise _Refusal(
                        "BUSINESS_ID_EXISTS",
                        f"work_order_id {business_id!r} already exists; use CORRECT to revise it or a new "
                        f"business ID for a different subject.",
                        "work_order_id",
                    )
                order_id, address_id, work, count, length, scheduled = self._wo_values(
                    service_order_id, service_address_id, work_type, fiber_count, strand_length_m, scheduled_date
                )
                clash = self._current_nonwithdrawn(
                    self.config.work_orders, lambda rec: rec.service_order_id == order_id
                )
                if clash is not None:
                    raise _Refusal(
                        "SUBJECT_ALREADY_TARGETED",
                        f"service order {order_id!r} already has non-withdrawn work order "
                        f"{clash.work_order_id!r}; withdraw it before issuing another.",
                        "service_order_id",
                    )
                record = WorkOrder(
                    work_order_id=business_id,
                    service_order_id=order_id,
                    service_address_id=address_id,
                    work_type=work,
                    fiber_count=count,
                    strand_length_m=length,
                    scheduled_date=scheduled,
                    version=1,
                    supersedes_version=None,
                    status="ISSUED",
                    issued_at=self.config.current_time,
                )
            elif action in ("CORRECT", "WITHDRAW"):
                if current is None:
                    raise _Refusal(
                        "UNKNOWN_WORK_ORDER",
                        f"work_order_id {business_id!r} does not exist; use one of "
                        f"{sorted(self.config.work_orders)}.",
                        "work_order_id",
                    )
                if current.status == _WITHDRAWN:
                    raise _Refusal(
                        "ALREADY_WITHDRAWN",
                        f"work order {business_id!r} version {current.version} is WITHDRAWN; issue a new business ID.",
                        "work_order_id",
                    )
                if action == "CORRECT":
                    order_id, address_id, work, count, length, scheduled = self._wo_values(
                        service_order_id, service_address_id, work_type, fiber_count, strand_length_m, scheduled_date
                    )
                    for field_name, supplied, held in (
                        ("service_order_id", order_id, current.service_order_id),
                        ("service_address_id", address_id, current.service_address_id),
                        ("work_type", work, current.work_type),
                    ):
                        if supplied != held:
                            raise _Refusal(
                                "FIXED_FIELD_CHANGED",
                                f"{field_name} is fixed under correction of work order {business_id!r}: stored "
                                f"{held!r}, supplied {supplied!r}. Withdraw {business_id!r} and issue a new "
                                f"work_order_id instead.",
                                field_name,
                            )
                    record = WorkOrder(
                        work_order_id=business_id,
                        service_order_id=current.service_order_id,
                        service_address_id=current.service_address_id,
                        work_type=current.work_type,
                        fiber_count=count,
                        strand_length_m=length,
                        scheduled_date=scheduled,
                        version=current.version + 1,
                        supersedes_version=current.version,
                        status="CORRECTED",
                        issued_at=self.config.current_time,
                    )
                else:
                    record = current.model_copy(
                        update={
                            "version": current.version + 1,
                            "supersedes_version": current.version,
                            "status": "WITHDRAWN",
                            "issued_at": self.config.current_time,
                        }
                    )
            else:
                raise _Refusal("INVALID_ARGUMENT", "action must be ISSUE, CORRECT or WITHDRAW.", "action")
        except _Refusal as exc:
            return exc.payload()

        self.config.work_orders.setdefault(business_id, []).append(record)
        return record.model_dump()

    # -- outbound wire: make-ready application ------------------------------------

    @tool
    def export_make_ready_application(self, action: Literal["ISSUE", "CORRECT", "WITHDRAW"], make_ready_id: str,
                                      service_address_id: Optional[str] = None, pole_id: Optional[str] = None,
                                      attachment_type: Optional[Literal["FIBER_STRAND"]] = None,
                                      requested_height_m: Optional[float] = None) -> dict:
        """Issue, correct or withdraw a pole-attachment make-ready application for RidgelineElectric.

        Args:
            action: ISSUE creates version 1, CORRECT emits the next version with status CORRECTED,
                WITHDRAW emits the next version with status WITHDRAWN.
            make_ready_id: New business ID for ISSUE; existing business ID for CORRECT and WITHDRAW.
            service_address_id: Required for ISSUE and CORRECT; must be an eligible address that has a
                SOLD service order and match the current version.
            pole_id: Required for ISSUE and CORRECT; must be a pole in the address topology and match the
                current version.
            attachment_type: FIBER_STRAND only; required for ISSUE and CORRECT.
            requested_height_m: Decimal attachment height in meters, greater than zero; required for
                ISSUE and CORRECT.

        Returns:
            The stored wire version with make_ready_id, service_address_id, pole_id, attachment_type,
            requested_height_m, version, supersedes_version, status and submitted_at.
        """
        try:
            business_id = _require_id(make_ready_id, "make_ready_id")
            if action not in ("ISSUE", "CORRECT", "WITHDRAW"):
                raise _Refusal("INVALID_ARGUMENT", "action must be ISSUE, CORRECT or WITHDRAW.", "action")
            if attachment_type is not None and attachment_type != "FIBER_STRAND":
                raise _Refusal(
                    "INVALID_ARGUMENT", "attachment_type must be FIBER_STRAND.", "attachment_type"
                )
            if requested_height_m is not None:
                _require_number(requested_height_m, "requested_height_m", above=0)
            if service_address_id is not None:
                _require_id(service_address_id, "service_address_id")
            if pole_id is not None:
                _require_id(pole_id, "pole_id")
            current = self._current_v(self.config.make_ready_applications.get(business_id, []))

            if action == "ISSUE":
                if business_id in self.config.make_ready_applications:
                    raise _Refusal(
                        "BUSINESS_ID_EXISTS",
                        f"make_ready_id {business_id!r} already exists; use CORRECT to revise it or a new "
                        f"business ID for a different pole.",
                        "make_ready_id",
                    )
                address_id = _require_id(service_address_id, "service_address_id")
                pole = _require_id(pole_id, "pole_id")
                if attachment_type != "FIBER_STRAND":
                    raise _Refusal("INVALID_ARGUMENT", "attachment_type must be FIBER_STRAND.", "attachment_type")
                height = _require_number(requested_height_m, "requested_height_m", above=0)
                address = self.config.service_addresses.get(address_id)
                if address is None:
                    raise _Refusal(
                        "UNKNOWN_SERVICE_ADDRESS",
                        f"service_address_id {address_id!r} does not exist; use one of "
                        f"{sorted(self.config.service_addresses)}.",
                        "service_address_id",
                    )
                if not address.licensed_area or not address.eligible:
                    raise _Refusal(
                        "ADDRESS_NOT_ELIGIBLE",
                        f"service address {address_id!r} is not licensed and eligible for NorthForkFiber service.",
                        "service_address_id",
                    )
                pole_ids = [item.pole_id for item in address.poles]
                if pole not in pole_ids:
                    raise _Refusal(
                        "UNKNOWN_POLE",
                        f"pole_id {pole!r} is not in the topology of {address_id!r}; use one of {pole_ids}.",
                        "pole_id",
                    )
                if not self._has_sold_order(address_id):
                    raise _Refusal(
                        "NO_SOLD_SERVICE_ORDER",
                        f"service address {address_id!r} has no SOLD service order; create one first.",
                        "service_address_id",
                    )
                clash = self._current_nonwithdrawn(
                    self.config.make_ready_applications,
                    lambda rec: rec.service_address_id == address_id and rec.pole_id == pole,
                )
                if clash is not None:
                    raise _Refusal(
                        "SUBJECT_ALREADY_TARGETED",
                        f"make-ready application {clash.make_ready_id!r} already targets {address_id!r} pole "
                        f"{pole!r}; withdraw it before issuing another.",
                        "pole_id",
                    )
                record = MakeReadyApplication(
                    make_ready_id=business_id,
                    service_address_id=address_id,
                    pole_id=pole,
                    attachment_type="FIBER_STRAND",
                    requested_height_m=height,
                    version=1,
                    supersedes_version=None,
                    status="SUBMITTED",
                    submitted_at=self.config.current_time,
                )
            elif action in ("CORRECT", "WITHDRAW"):
                if current is None:
                    raise _Refusal(
                        "UNKNOWN_MAKE_READY_APPLICATION",
                        f"make_ready_id {business_id!r} does not exist; use one of "
                        f"{sorted(self.config.make_ready_applications)}.",
                        "make_ready_id",
                    )
                if current.status == _WITHDRAWN:
                    raise _Refusal(
                        "ALREADY_WITHDRAWN",
                        f"make-ready application {business_id!r} version {current.version} is WITHDRAWN; issue a "
                        f"new business ID.",
                        "make_ready_id",
                    )
                if action == "CORRECT":
                    address_id = _require_id(service_address_id, "service_address_id")
                    pole = _require_id(pole_id, "pole_id")
                    if attachment_type != "FIBER_STRAND":
                        raise _Refusal("INVALID_ARGUMENT", "attachment_type must be FIBER_STRAND.", "attachment_type")
                    height = _require_number(requested_height_m, "requested_height_m", above=0)
                    for field_name, supplied, held in (
                        ("service_address_id", address_id, current.service_address_id),
                        ("pole_id", pole, current.pole_id),
                    ):
                        if supplied != held:
                            raise _Refusal(
                                "FIXED_FIELD_CHANGED",
                                f"{field_name} is fixed under correction of make-ready application "
                                f"{business_id!r}: stored {held!r}, supplied {supplied!r}. Withdraw "
                                f"{business_id!r} and issue a new make_ready_id instead.",
                                field_name,
                            )
                    record = MakeReadyApplication(
                        make_ready_id=business_id,
                        service_address_id=current.service_address_id,
                        pole_id=current.pole_id,
                        attachment_type="FIBER_STRAND",
                        requested_height_m=height,
                        version=current.version + 1,
                        supersedes_version=current.version,
                        status="CORRECTED",
                        submitted_at=self.config.current_time,
                    )
                else:
                    record = current.model_copy(
                        update={
                            "version": current.version + 1,
                            "supersedes_version": current.version,
                            "status": "WITHDRAWN",
                            "submitted_at": self.config.current_time,
                        }
                    )
            else:
                raise _Refusal("INVALID_ARGUMENT", "action must be ISSUE, CORRECT or WITHDRAW.", "action")
        except _Refusal as exc:
            return exc.payload()

        self.config.make_ready_applications.setdefault(business_id, []).append(record)
        return record.model_dump()

    # -- outbound wire: permit application ----------------------------------------

    @tool
    def export_permit_application(self, action: Literal["ISSUE", "CORRECT", "WITHDRAW"],
                                  permit_application_id: str,
                                  service_address_id: Optional[str] = None,
                                  road_segment_id: Optional[str] = None,
                                  work_type: Optional[Literal["BORE"]] = None,
                                  length_m: Optional[int] = None) -> dict:
        """Issue, correct or withdraw a county right-of-way permit application for NorthForkPublicWorks.

        Args:
            action: ISSUE creates version 1, CORRECT emits the next version with status CORRECTED,
                WITHDRAW emits the next version with status WITHDRAWN.
            permit_application_id: New business ID for ISSUE; existing business ID for CORRECT and WITHDRAW.
            service_address_id: Required for ISSUE and CORRECT; must be an eligible address that has a
                SOLD service order and match the current version.
            road_segment_id: Required for ISSUE and CORRECT; must be a road segment in the address
                topology and match the current version.
            work_type: Permit right-of-way vocabulary, BORE only; required for ISSUE and CORRECT.
            length_m: Whole meters of right-of-way work, at least 1; required for ISSUE and CORRECT.

        Returns:
            The stored wire version with permit_application_id, service_address_id, road_segment_id,
            work_type, length_m, version, supersedes_version, status and submitted_at.
        """
        try:
            business_id = _require_id(permit_application_id, "permit_application_id")
            if action not in ("ISSUE", "CORRECT", "WITHDRAW"):
                raise _Refusal("INVALID_ARGUMENT", "action must be ISSUE, CORRECT or WITHDRAW.", "action")
            if work_type is not None and work_type != "BORE":
                raise _Refusal("INVALID_ARGUMENT", "work_type must be BORE for right-of-way work.", "work_type")
            if length_m is not None:
                _require_int(length_m, "length_m", minimum=1)
            if service_address_id is not None:
                _require_id(service_address_id, "service_address_id")
            if road_segment_id is not None:
                _require_id(road_segment_id, "road_segment_id")
            current = self._current_v(self.config.permit_applications.get(business_id, []))

            if action == "ISSUE":
                if business_id in self.config.permit_applications:
                    raise _Refusal(
                        "BUSINESS_ID_EXISTS",
                        f"permit_application_id {business_id!r} already exists; use CORRECT to revise it or a new "
                        f"business ID for a different road segment.",
                        "permit_application_id",
                    )
                address_id = _require_id(service_address_id, "service_address_id")
                segment = _require_id(road_segment_id, "road_segment_id")
                if work_type != "BORE":
                    raise _Refusal("INVALID_ARGUMENT", "work_type must be BORE for right-of-way work.", "work_type")
                length = _require_int(length_m, "length_m", minimum=1)
                address = self.config.service_addresses.get(address_id)
                if address is None:
                    raise _Refusal(
                        "UNKNOWN_SERVICE_ADDRESS",
                        f"service_address_id {address_id!r} does not exist; use one of "
                        f"{sorted(self.config.service_addresses)}.",
                        "service_address_id",
                    )
                if not address.licensed_area or not address.eligible:
                    raise _Refusal(
                        "ADDRESS_NOT_ELIGIBLE",
                        f"service address {address_id!r} is not licensed and eligible for NorthForkFiber service.",
                        "service_address_id",
                    )
                segment_ids = [item.road_segment_id for item in address.road_segments]
                if segment not in segment_ids:
                    raise _Refusal(
                        "UNKNOWN_ROAD_SEGMENT",
                        f"road_segment_id {segment!r} is not crossed by {address_id!r}; use one of {segment_ids}.",
                        "road_segment_id",
                    )
                if not self._has_sold_order(address_id):
                    raise _Refusal(
                        "NO_SOLD_SERVICE_ORDER",
                        f"service address {address_id!r} has no SOLD service order; create one first.",
                        "service_address_id",
                    )
                clash = self._current_nonwithdrawn(
                    self.config.permit_applications,
                    lambda rec: rec.service_address_id == address_id and rec.road_segment_id == segment,
                )
                if clash is not None:
                    raise _Refusal(
                        "SUBJECT_ALREADY_TARGETED",
                        f"permit application {clash.permit_application_id!r} already targets {address_id!r} "
                        f"segment {segment!r}; withdraw it before issuing another.",
                        "road_segment_id",
                    )
                record = PermitApplication(
                    permit_application_id=business_id,
                    service_address_id=address_id,
                    road_segment_id=segment,
                    work_type="BORE",
                    length_m=length,
                    version=1,
                    supersedes_version=None,
                    status="SUBMITTED",
                    submitted_at=self.config.current_time,
                )
            elif action in ("CORRECT", "WITHDRAW"):
                if current is None:
                    raise _Refusal(
                        "UNKNOWN_PERMIT_APPLICATION",
                        f"permit_application_id {business_id!r} does not exist; use one of "
                        f"{sorted(self.config.permit_applications)}.",
                        "permit_application_id",
                    )
                if current.status == _WITHDRAWN:
                    raise _Refusal(
                        "ALREADY_WITHDRAWN",
                        f"permit application {business_id!r} version {current.version} is WITHDRAWN; issue a new "
                        f"business ID.",
                        "permit_application_id",
                    )
                if action == "CORRECT":
                    address_id = _require_id(service_address_id, "service_address_id")
                    segment = _require_id(road_segment_id, "road_segment_id")
                    if work_type != "BORE":
                        raise _Refusal("INVALID_ARGUMENT", "work_type must be BORE for right-of-way work.", "work_type")
                    length = _require_int(length_m, "length_m", minimum=1)
                    for field_name, supplied, held in (
                        ("service_address_id", address_id, current.service_address_id),
                        ("road_segment_id", segment, current.road_segment_id),
                    ):
                        if supplied != held:
                            raise _Refusal(
                                "FIXED_FIELD_CHANGED",
                                f"{field_name} is fixed under correction of permit application {business_id!r}: "
                                f"stored {held!r}, supplied {supplied!r}. Withdraw {business_id!r} and issue a new "
                                f"permit_application_id instead.",
                                field_name,
                            )
                    record = PermitApplication(
                        permit_application_id=business_id,
                        service_address_id=current.service_address_id,
                        road_segment_id=current.road_segment_id,
                        work_type="BORE",
                        length_m=length,
                        version=current.version + 1,
                        supersedes_version=current.version,
                        status="CORRECTED",
                        submitted_at=self.config.current_time,
                    )
                else:
                    record = current.model_copy(
                        update={
                            "version": current.version + 1,
                            "supersedes_version": current.version,
                            "status": "WITHDRAWN",
                            "submitted_at": self.config.current_time,
                        }
                    )
            else:
                raise _Refusal("INVALID_ARGUMENT", "action must be ISSUE, CORRECT or WITHDRAW.", "action")
        except _Refusal as exc:
            return exc.payload()

        self.config.permit_applications.setdefault(business_id, []).append(record)
        return record.model_dump()

    # -- outbound wire: circuit order ---------------------------------------------

    @tool
    def export_circuit_order(self, action: Literal["ISSUE", "CORRECT", "WITHDRAW"], circuit_order_id: str,
                             pop_id: Optional[str] = None, service_address_id: Optional[str] = None,
                             capacity_mbps: Optional[int] = None) -> dict:
        """Issue, correct or withdraw a wholesale transport circuit order for PrairieBackbone.

        Args:
            action: ISSUE creates version 1, CORRECT emits the next version with status CORRECTED,
                WITHDRAW emits the next version with status WITHDRAWN.
            circuit_order_id: New business ID for ISSUE; existing business ID for CORRECT and WITHDRAW.
            pop_id: Required for ISSUE and CORRECT; must equal the serving POP of the address and match
                the current version.
            service_address_id: Required for ISSUE and CORRECT; must be an eligible address that has a
                SOLD service order and match the current version.
            capacity_mbps: Whole Mbps, at least 1; required for ISSUE and CORRECT.

        Returns:
            The stored wire version with circuit_order_id, pop_id, service_address_id, capacity_mbps,
            version, supersedes_version, status and ordered_at.
        """
        try:
            business_id = _require_id(circuit_order_id, "circuit_order_id")
            if action not in ("ISSUE", "CORRECT", "WITHDRAW"):
                raise _Refusal("INVALID_ARGUMENT", "action must be ISSUE, CORRECT or WITHDRAW.", "action")
            if capacity_mbps is not None:
                _require_int(capacity_mbps, "capacity_mbps", minimum=1)
            if pop_id is not None:
                _require_id(pop_id, "pop_id")
            if service_address_id is not None:
                _require_id(service_address_id, "service_address_id")
            current = self._current_v(self.config.circuit_orders.get(business_id, []))

            if action == "ISSUE":
                if business_id in self.config.circuit_orders:
                    raise _Refusal(
                        "BUSINESS_ID_EXISTS",
                        f"circuit_order_id {business_id!r} already exists; use CORRECT to revise it or a new "
                        f"business ID for a different subject.",
                        "circuit_order_id",
                    )
                pop = _require_id(pop_id, "pop_id")
                address_id = _require_id(service_address_id, "service_address_id")
                capacity = _require_int(capacity_mbps, "capacity_mbps", minimum=1)
                address = self.config.service_addresses.get(address_id)
                if address is None:
                    raise _Refusal(
                        "UNKNOWN_SERVICE_ADDRESS",
                        f"service_address_id {address_id!r} does not exist; use one of "
                        f"{sorted(self.config.service_addresses)}.",
                        "service_address_id",
                    )
                if not address.licensed_area or not address.eligible:
                    raise _Refusal(
                        "ADDRESS_NOT_ELIGIBLE",
                        f"service address {address_id!r} is not licensed and eligible for NorthForkFiber service.",
                        "service_address_id",
                    )
                serving_pop = address.pop.pop_id if address.pop is not None else None
                if pop != serving_pop:
                    raise _Refusal(
                        "POP_MISMATCH",
                        f"pop_id {pop!r} is not the serving POP of {address_id!r}, which is {serving_pop!r}.",
                        "pop_id",
                    )
                if not self._has_sold_order(address_id):
                    raise _Refusal(
                        "NO_SOLD_SERVICE_ORDER",
                        f"service address {address_id!r} has no SOLD service order; create one first.",
                        "service_address_id",
                    )
                clash = self._current_nonwithdrawn(
                    self.config.circuit_orders,
                    lambda rec: rec.service_address_id == address_id and rec.pop_id == pop,
                )
                if clash is not None:
                    raise _Refusal(
                        "SUBJECT_ALREADY_TARGETED",
                        f"circuit order {clash.circuit_order_id!r} already targets {address_id!r} POP {pop!r}; "
                        f"withdraw it before issuing another.",
                        "pop_id",
                    )
                record = CircuitOrder(
                    circuit_order_id=business_id,
                    pop_id=pop,
                    service_address_id=address_id,
                    capacity_mbps=capacity,
                    version=1,
                    supersedes_version=None,
                    status="ORDERED",
                    ordered_at=self.config.current_time,
                )
            elif action in ("CORRECT", "WITHDRAW"):
                if current is None:
                    raise _Refusal(
                        "UNKNOWN_CIRCUIT_ORDER",
                        f"circuit_order_id {business_id!r} does not exist; use one of "
                        f"{sorted(self.config.circuit_orders)}.",
                        "circuit_order_id",
                    )
                if current.status == _WITHDRAWN:
                    raise _Refusal(
                        "ALREADY_WITHDRAWN",
                        f"circuit order {business_id!r} version {current.version} is WITHDRAWN; issue a new "
                        f"business ID.",
                        "circuit_order_id",
                    )
                if action == "CORRECT":
                    pop = _require_id(pop_id, "pop_id")
                    address_id = _require_id(service_address_id, "service_address_id")
                    capacity = _require_int(capacity_mbps, "capacity_mbps", minimum=1)
                    for field_name, supplied, held in (
                        ("pop_id", pop, current.pop_id),
                        ("service_address_id", address_id, current.service_address_id),
                    ):
                        if supplied != held:
                            raise _Refusal(
                                "FIXED_FIELD_CHANGED",
                                f"{field_name} is fixed under correction of circuit order {business_id!r}: stored "
                                f"{held!r}, supplied {supplied!r}. Withdraw {business_id!r} and issue a new "
                                f"circuit_order_id instead.",
                                field_name,
                            )
                    record = CircuitOrder(
                        circuit_order_id=business_id,
                        pop_id=current.pop_id,
                        service_address_id=current.service_address_id,
                        capacity_mbps=capacity,
                        version=current.version + 1,
                        supersedes_version=current.version,
                        status="CORRECTED",
                        ordered_at=self.config.current_time,
                    )
                else:
                    record = current.model_copy(
                        update={
                            "version": current.version + 1,
                            "supersedes_version": current.version,
                            "status": "WITHDRAWN",
                            "ordered_at": self.config.current_time,
                        }
                    )
            else:
                raise _Refusal("INVALID_ARGUMENT", "action must be ISSUE, CORRECT or WITHDRAW.", "action")
        except _Refusal as exc:
            return exc.payload()

        self.config.circuit_orders.setdefault(business_id, []).append(record)
        return record.model_dump()

    # -- inbound wires ------------------------------------------------------------

    @tool
    def import_as_built(self, work_order_id: str, work_order_version: int, service_address_id: str,
                        fiber_count: int, strand_length_m: int, splice_loss_db: float,
                        test_result: Literal["PASS", "FAIL"], version: int,
                        supersedes_version: Optional[int],
                        status: Literal["COMPLETE", "CORRECTED", "WITHDRAWN"], completed_at: str) -> dict:
        """Import a SummitLineConstruction as-built and test wire verbatim.

        Args:
            work_order_id: Business ID of an existing work order.
            work_order_version: Existing version of that work order that this as-built authorizes.
            service_address_id: Address ID; must match the work order service_address_id.
            fiber_count: Installed fiber count as reported.
            strand_length_m: Installed strand length in whole meters.
            splice_loss_db: Splice loss in decimal dB, stored exactly as received.
            test_result: PASS or FAIL; only PASS can satisfy activation.
            version: Positive version; the highest version is current regardless of timestamp.
            supersedes_version: null for version 1, otherwise the immediately prior version.
            status: COMPLETE, CORRECTED or WITHDRAWN.
            completed_at: ISO 8601 UTC contractor splice/test event time; it must not precede the work
                order's first issuance and must not be after current_time. It is preserved when a later
                version re-authorizes a corrected work-order version.

        Returns:
            The stored as-built wire. A duplicate version is refused; splice_loss_db and strand_length_m may
            change only while completed_at is preserved, and a changed completed_at needs a WITHDRAWN
            version first, then a COMPLETE replacement.
        """
        try:
            business_id = _require_id(work_order_id, "work_order_id")
            versions = self.config.work_orders.get(business_id)
            if not versions:
                raise _Refusal(
                    "UNKNOWN_WORK_ORDER",
                    f"work_order_id {business_id!r} does not exist; import requires a work order previously "
                    f"exported from {sorted(self.config.work_orders)}.",
                    "work_order_id",
                )
            upstream_version = _require_int(work_order_version, "work_order_version", minimum=1)
            upstream = next((rec for rec in versions if rec.version == upstream_version), None)
            if upstream is None:
                raise _Refusal(
                    "UNKNOWN_WORK_ORDER_VERSION",
                    f"work order {business_id!r} has no version {upstream_version}; use one of "
                    f"{sorted(rec.version for rec in versions)}.",
                    "work_order_version",
                )
            address_id = _require_id(service_address_id, "service_address_id")
            count = _require_int(fiber_count, "fiber_count", minimum=0)
            length = _require_int(strand_length_m, "strand_length_m", minimum=0)
            loss = _require_number(splice_loss_db, "splice_loss_db")
            if test_result not in ("PASS", "FAIL"):
                raise _Refusal("INVALID_ARGUMENT", "test_result must be PASS or FAIL.", "test_result")
            if status not in ("COMPLETE", "CORRECTED", "WITHDRAWN"):
                raise _Refusal("INVALID_ARGUMENT", "status must be COMPLETE, CORRECTED or WITHDRAWN.", "status")
            new_version = _require_int(version, "version", minimum=1)
            supersedes = _require_optional_int(supersedes_version, "supersedes_version", minimum=1)
            completed = _parse_ts(completed_at, "completed_at")

            existing = self.config.as_builts.get(business_id, [])
            current = self._check_version_policy(existing, business_id, new_version, supersedes, "as_built")

            if address_id != upstream.service_address_id:
                raise _Refusal(
                    "SUBJECT_MISMATCH",
                    f"service_address_id {address_id!r} does not match work order {business_id!r} v{upstream_version}, "
                    f"which is for {upstream.service_address_id!r}.",
                    "service_address_id",
                )
            first_issued = min(_parse_ts(rec.issued_at, "issued_at") for rec in versions)
            if completed < first_issued:
                raise _Refusal(
                    "EVENT_BEFORE_UPSTREAM",
                    f"completed_at {completed_at!r} is before work order {business_id!r} was first issued at "
                    f"{first_issued.isoformat()}; the splice/test event cannot precede the order that "
                    f"authorized it.",
                    "completed_at",
                )
            if completed > self._now():
                raise _Refusal(
                    "FUTURE_EVENT",
                    f"completed_at {completed_at!r} is later than current_time {self.config.current_time!r}.",
                    "completed_at",
                )
            if current is not None and current.status != _WITHDRAWN:
                if _parse_ts(current.completed_at, "completed_at") != completed:
                    raise _Refusal(
                        "COMPLETED_AT_LOCKED",
                        f"as-built {business_id!r} v{current.version} has completed_at {current.completed_at!r}; "
                        f"import a WITHDRAWN version first, then a COMPLETE replacement with the corrected "
                        f"completed_at.",
                        "completed_at",
                    )

            record = AsBuilt(
                work_order_id=business_id,
                work_order_version=upstream_version,
                service_address_id=address_id,
                fiber_count=count,
                strand_length_m=length,
                splice_loss_db=loss,
                test_result=test_result,
                version=new_version,
                supersedes_version=supersedes,
                status=status,
                completed_at=completed_at,
            )
        except _Refusal as exc:
            return exc.payload()

        self.config.as_builts.setdefault(business_id, []).append(record)
        return record.model_dump()

    @tool
    def import_make_ready_response(self, make_ready_id: str, application_version: int, pole_id: str,
                                   decision: Literal["APPROVED", "DENIED", "CONDITIONAL"],
                                   conditions: Optional[str], version: int, supersedes_version: Optional[int],
                                   status: Literal["COMPLETE", "CORRECTED", "WITHDRAWN"],
                                   completed_at: str) -> dict:
        """Import a RidgelineElectric make-ready decision wire verbatim for a received application.

        Args:
            make_ready_id: Business ID of an existing make-ready application.
            application_version: Existing application version that this response authorizes.
            pole_id: Pole ID; must match the application pole_id.
            decision: APPROVED, DENIED or CONDITIONAL; only APPROVED and CONDITIONAL authorize attachment.
            conditions: Attachment conditions; null means no conditions.
            version: Positive version; the highest version is current regardless of timestamp.
            supersedes_version: null for version 1, otherwise the immediately prior version.
            status: COMPLETE, CORRECTED or WITHDRAWN.
            completed_at: ISO 8601 UTC decision time, not before the named application version's
                submitted_at and not after current_time.

        Returns:
            The stored response wire with make_ready_id, application_version, pole_id, decision,
            conditions, version, supersedes_version, status and completed_at.
        """
        try:
            business_id = _require_id(make_ready_id, "make_ready_id")
            versions = self.config.make_ready_applications.get(business_id)
            if not versions:
                raise _Refusal(
                    "UNKNOWN_MAKE_READY_APPLICATION",
                    f"make_ready_id {business_id!r} does not exist; import requires an application previously "
                    f"exported from {sorted(self.config.make_ready_applications)}.",
                    "make_ready_id",
                )
            upstream_version = _require_int(application_version, "application_version", minimum=1)
            upstream = next((rec for rec in versions if rec.version == upstream_version), None)
            if upstream is None:
                raise _Refusal(
                    "UNKNOWN_APPLICATION_VERSION",
                    f"make-ready application {business_id!r} has no version {upstream_version}; use one of "
                    f"{sorted(rec.version for rec in versions)}.",
                    "application_version",
                )
            pole = _require_id(pole_id, "pole_id")
            if decision not in ("APPROVED", "DENIED", "CONDITIONAL"):
                raise _Refusal(
                    "INVALID_ARGUMENT", "decision must be APPROVED, DENIED or CONDITIONAL.", "decision"
                )
            note = _require_optional_text(conditions, "conditions")
            if status not in ("COMPLETE", "CORRECTED", "WITHDRAWN"):
                raise _Refusal("INVALID_ARGUMENT", "status must be COMPLETE, CORRECTED or WITHDRAWN.", "status")
            new_version = _require_int(version, "version", minimum=1)
            supersedes = _require_optional_int(supersedes_version, "supersedes_version", minimum=1)
            completed = _parse_ts(completed_at, "completed_at")

            self._check_version_policy(
                self.config.make_ready_responses.get(business_id, []), business_id, new_version, supersedes,
                "make_ready_response",
            )

            if pole != upstream.pole_id:
                raise _Refusal(
                    "SUBJECT_MISMATCH",
                    f"pole_id {pole!r} does not match make-ready application {business_id!r} v{upstream_version}, "
                    f"which is for pole {upstream.pole_id!r}.",
                    "pole_id",
                )
            submitted = _parse_ts(upstream.submitted_at, "submitted_at")
            if completed < submitted:
                raise _Refusal(
                    "EVENT_BEFORE_UPSTREAM",
                    f"completed_at {completed_at!r} is before application {business_id!r} v{upstream_version} "
                    f"submitted_at {upstream.submitted_at!r}.",
                    "completed_at",
                )
            if completed > self._now():
                raise _Refusal(
                    "FUTURE_EVENT",
                    f"completed_at {completed_at!r} is later than current_time {self.config.current_time!r}.",
                    "completed_at",
                )

            record = MakeReadyResponse(
                make_ready_id=business_id,
                application_version=upstream_version,
                pole_id=pole,
                decision=decision,
                conditions=note,
                version=new_version,
                supersedes_version=supersedes,
                status=status,
                completed_at=completed_at,
            )
        except _Refusal as exc:
            return exc.payload()

        self.config.make_ready_responses.setdefault(business_id, []).append(record)
        return record.model_dump()

    @tool
    def import_permit_decision(self, permit_application_id: str, application_version: int, permit_id: str,
                               decision: Literal["ISSUED", "DENIED", "CONDITIONAL"],
                               conditions: Optional[str], valid_from: str, valid_to: str, version: int,
                               supersedes_version: Optional[int],
                               status: Literal["ACTIVE", "CORRECTED", "WITHDRAWN"], issued_at: str) -> dict:
        """Import a NorthForkPublicWorks permit decision wire verbatim for a received application.

        Args:
            permit_application_id: Business ID of an existing permit application.
            application_version: Existing application version that this decision authorizes.
            permit_id: County-assigned permit identifier; never generated locally.
            decision: ISSUED, DENIED or CONDITIONAL.
            conditions: Traffic-control or restoration conditions; null means none.
            valid_from: Inclusive America/Chicago calendar date, YYYY-MM-DD.
            valid_to: Inclusive America/Chicago calendar date, YYYY-MM-DD; not before valid_from.
            version: Positive version; the highest version is current regardless of timestamp.
            supersedes_version: null for version 1, otherwise the immediately prior version.
            status: ACTIVE, CORRECTED or WITHDRAWN.
            issued_at: ISO 8601 UTC decision issuance time, not before the named application version's
                submitted_at and not after current_time.

        Returns:
            The stored decision wire with permit_application_id, application_version, permit_id, decision,
            conditions, valid_from, valid_to, version, supersedes_version, status and issued_at.
        """
        try:
            business_id = _require_id(permit_application_id, "permit_application_id")
            versions = self.config.permit_applications.get(business_id)
            if not versions:
                raise _Refusal(
                    "UNKNOWN_PERMIT_APPLICATION",
                    f"permit_application_id {business_id!r} does not exist; import requires an application "
                    f"previously exported from {sorted(self.config.permit_applications)}.",
                    "permit_application_id",
                )
            upstream_version = _require_int(application_version, "application_version", minimum=1)
            upstream = next((rec for rec in versions if rec.version == upstream_version), None)
            if upstream is None:
                raise _Refusal(
                    "UNKNOWN_APPLICATION_VERSION",
                    f"permit application {business_id!r} has no version {upstream_version}; use one of "
                    f"{sorted(rec.version for rec in versions)}.",
                    "application_version",
                )
            county_permit = _require_id(permit_id, "permit_id")
            if decision not in ("ISSUED", "DENIED", "CONDITIONAL"):
                raise _Refusal("INVALID_ARGUMENT", "decision must be ISSUED, DENIED or CONDITIONAL.", "decision")
            note = _require_optional_text(conditions, "conditions")
            start = _parse_date(valid_from, "valid_from")
            end = _parse_date(valid_to, "valid_to")
            if start > end:
                raise _Refusal(
                    "INVALID_VALIDITY_WINDOW",
                    f"valid_from {start!r} is after valid_to {end!r}; the window must be inclusive and ordered.",
                    "valid_from",
                )
            if status not in ("ACTIVE", "CORRECTED", "WITHDRAWN"):
                raise _Refusal("INVALID_ARGUMENT", "status must be ACTIVE, CORRECTED or WITHDRAWN.", "status")
            new_version = _require_int(version, "version", minimum=1)
            supersedes = _require_optional_int(supersedes_version, "supersedes_version", minimum=1)
            issued = _parse_ts(issued_at, "issued_at")

            self._check_version_policy(
                self.config.permit_decisions.get(business_id, []), business_id, new_version, supersedes,
                "permit_decision",
            )

            submitted = _parse_ts(upstream.submitted_at, "submitted_at")
            if issued < submitted:
                raise _Refusal(
                    "EVENT_BEFORE_UPSTREAM",
                    f"issued_at {issued_at!r} is before application {business_id!r} v{upstream_version} "
                    f"submitted_at {upstream.submitted_at!r}.",
                    "issued_at",
                )
            if issued > self._now():
                raise _Refusal(
                    "FUTURE_EVENT",
                    f"issued_at {issued_at!r} is later than current_time {self.config.current_time!r}.",
                    "issued_at",
                )

            record = PermitDecision(
                permit_application_id=business_id,
                application_version=upstream_version,
                permit_id=county_permit,
                decision=decision,
                conditions=note,
                valid_from=start,
                valid_to=end,
                version=new_version,
                supersedes_version=supersedes,
                status=status,
                issued_at=issued_at,
            )
        except _Refusal as exc:
            return exc.payload()

        self.config.permit_decisions.setdefault(business_id, []).append(record)
        return record.model_dump()

    @tool
    def import_circuit_activation(self, circuit_order_id: str, order_version: int, circuit_id: str,
                                  capacity_mbps: int,
                                  activation_status: Literal["ACTIVE", "FAILED"], version: int,
                                  supersedes_version: Optional[int],
                                  status: Literal["COMPLETE", "CORRECTED", "WITHDRAWN"],
                                  activated_at: str) -> dict:
        """Import a PrairieBackbone circuit activation wire verbatim for a received circuit order.

        Args:
            circuit_order_id: Business ID of an existing circuit order.
            order_version: Existing circuit-order version that this activation authorizes.
            circuit_id: Carrier-assigned circuit identifier; never generated locally.
            capacity_mbps: Activated wholesale capacity in whole Mbps, greater than zero.
            activation_status: ACTIVE or FAILED; FAILED does not satisfy activation.
            version: Positive version; the highest version is current regardless of timestamp.
            supersedes_version: null for version 1, otherwise the immediately prior version.
            status: COMPLETE, CORRECTED or WITHDRAWN.
            activated_at: ISO 8601 UTC activation time, not before the named order version's ordered_at and
                not after current_time.

        Returns:
            The stored activation wire with circuit_order_id, order_version, circuit_id, capacity_mbps,
            activation_status, version, supersedes_version, status and activated_at.
        """
        try:
            business_id = _require_id(circuit_order_id, "circuit_order_id")
            versions = self.config.circuit_orders.get(business_id)
            if not versions:
                raise _Refusal(
                    "UNKNOWN_CIRCUIT_ORDER",
                    f"circuit_order_id {business_id!r} does not exist; import requires an order previously "
                    f"exported from {sorted(self.config.circuit_orders)}.",
                    "circuit_order_id",
                )
            upstream_version = _require_int(order_version, "order_version", minimum=1)
            upstream = next((rec for rec in versions if rec.version == upstream_version), None)
            if upstream is None:
                raise _Refusal(
                    "UNKNOWN_ORDER_VERSION",
                    f"circuit order {business_id!r} has no version {upstream_version}; use one of "
                    f"{sorted(rec.version for rec in versions)}.",
                    "order_version",
                )
            carrier_circuit = _require_id(circuit_id, "circuit_id")
            capacity = _require_int(capacity_mbps, "capacity_mbps", minimum=1)
            if activation_status not in ("ACTIVE", "FAILED"):
                raise _Refusal("INVALID_ARGUMENT", "activation_status must be ACTIVE or FAILED.", "activation_status")
            if status not in ("COMPLETE", "CORRECTED", "WITHDRAWN"):
                raise _Refusal("INVALID_ARGUMENT", "status must be COMPLETE, CORRECTED or WITHDRAWN.", "status")
            new_version = _require_int(version, "version", minimum=1)
            supersedes = _require_optional_int(supersedes_version, "supersedes_version", minimum=1)
            activated = _parse_ts(activated_at, "activated_at")

            self._check_version_policy(
                self.config.circuit_activations.get(business_id, []), business_id, new_version, supersedes,
                "circuit_activation",
            )

            ordered = _parse_ts(upstream.ordered_at, "ordered_at")
            if activated < ordered:
                raise _Refusal(
                    "EVENT_BEFORE_UPSTREAM",
                    f"activated_at {activated_at!r} is before circuit order {business_id!r} v{upstream_version} "
                    f"ordered_at {upstream.ordered_at!r}.",
                    "activated_at",
                )
            if activated > self._now():
                raise _Refusal(
                    "FUTURE_EVENT",
                    f"activated_at {activated_at!r} is later than current_time {self.config.current_time!r}.",
                    "activated_at",
                )

            record = CircuitActivation(
                circuit_order_id=business_id,
                order_version=upstream_version,
                circuit_id=carrier_circuit,
                capacity_mbps=capacity,
                activation_status=activation_status,
                version=new_version,
                supersedes_version=supersedes,
                status=status,
                activated_at=activated_at,
            )
        except _Refusal as exc:
            return exc.payload()

        self.config.circuit_activations.setdefault(business_id, []).append(record)
        return record.model_dump()


DATABASE_SCHEMA = [
    PoleRef,
    RoadSegmentRef,
    PopRef,
    ServiceAddress,
    MakeReadyEvidenceRef,
    PermitEvidenceRef,
    CircuitEvidenceRef,
    EvidenceVersions,
    ActivationAttempt,
    ServiceOrder,
    WorkOrder,
    MakeReadyApplication,
    PermitApplication,
    CircuitOrder,
    AsBuilt,
    MakeReadyResponse,
    PermitDecision,
    CircuitActivation,
    MainModel,
]

TOOL_CLASS = NorthForkFiber
