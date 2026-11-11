"""ApexLiftService: service coordinator console for a licensed elevator maintenance contractor.

Times are ISO 8601 UTC; calendar dates (needed_by, requested_date) are read in
America/New_York; part quantities are integer counts of unit 'each'.
"""

from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo is stdlib on supported runtimes
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None


# ---------------------------------------------------------------------------
# Closed vocabularies (shared KestrelLift lookup codes)
# ---------------------------------------------------------------------------
PriorityLevel = Literal["LOW", "NORMAL", "HIGH", "EMERGENCY"]
SymptomCode = Literal["DOOR_REVERSAL", "LEVELING", "CONTROLLER_FAULT", "ENTRAPMENT", "OTHER"]
ServiceRequestStatus = Literal["SUBMITTED", "WITHDRAWN", "RETIRED"]
PartOrderStatus = Literal["ORDERED", "CANCELLED", "RETIRED"]
ShipmentStatus = Literal["SHIPPED", "RETIRED"]
InspectionRequestStatus = Literal["REQUESTED", "WITHDRAWN", "RETIRED"]
InspectionType = Literal["REINSPECTION", "ANNUAL"]
WorkOrderStatus = Literal["OPEN", "ASSIGNED", "REPAIR_COMPLETE", "REINSPECTION_REQUESTED", "CANCELLED"]
MechanicStatus = Literal["ACTIVE", "INACTIVE"]
RepairRecordStatus = Literal["ACTIVE", "STALE"]
InboxRecordType = Literal["SERVICE_REQUEST", "SHIPMENT"]
RetirementRecordType = Literal["PART_ORDER", "INSPECTION_REQUEST"]
RetirementCause = Literal[
    "WRONG_SITE_ID",
    "WRONG_UNIT_ID",
    "WRONG_PART_NUMBER",
    "WRONG_WORK_ORDER",
    "WRONG_REPAIR_COMPLETED_AT",
]
PartNumber = Literal["DR-4471"]
EachUnit = Literal["each"]

PRIORITY_LEVELS = ("LOW", "NORMAL", "HIGH", "EMERGENCY")
SYMPTOM_CODES = ("DOOR_REVERSAL", "LEVELING", "CONTROLLER_FAULT", "ENTRAPMENT", "OTHER")
SERVICE_REQUEST_STATUSES = ("SUBMITTED", "WITHDRAWN", "RETIRED")
PART_ORDER_STATUSES = ("ORDERED", "CANCELLED", "RETIRED")
SHIPMENT_STATUSES = ("SHIPPED", "RETIRED")
INSPECTION_REQUEST_STATUSES = ("REQUESTED", "WITHDRAWN", "RETIRED")
INSPECTION_TYPES = ("REINSPECTION", "ANNUAL")
WORK_ORDER_STATUSES = ("OPEN", "ASSIGNED", "REPAIR_COMPLETE", "REINSPECTION_REQUESTED", "CANCELLED")
PART_ORDER_RETIREMENT_CAUSES = ("WRONG_SITE_ID", "WRONG_UNIT_ID", "WRONG_PART_NUMBER", "WRONG_WORK_ORDER")
INSPECTION_REQUEST_RETIREMENT_CAUSES = (
    "WRONG_SITE_ID",
    "WRONG_UNIT_ID",
    "WRONG_WORK_ORDER",
    "WRONG_REPAIR_COMPLETED_AT",
)

INSTALLED_SHIPMENT_KEYS = ("order_id", "shipment_id", "shipment_version", "quantity")

PART_ORDER_WIRE_KEYS = (
    "order_id",
    "order_version",
    "supersedes_version",
    "work_order_id",
    "site_id",
    "unit_id",
    "part_number",
    "quantity",
    "unit",
    "needed_by",
    "ship_to",
    "status",
)

OPENING_SERVICE_REQUEST_PAYLOAD = {
    "request_id": "SR-2026-0017",
    "request_version": 1,
    "supersedes_version": None,
    "site_id": "S-0187",
    "unit_id": "K-4412",
    "reported_at": "2026-07-20T13:40:00Z",
    "priority": "HIGH",
    "symptom_code": "DOOR_REVERSAL",
    "description": "Car 2 door reverses repeatedly at the lobby landing.",
    "access_contact": "Morrow Property building manager on duty",
    "status": "SUBMITTED",
}


# ---------------------------------------------------------------------------
# Refusals and small pure helpers
# ---------------------------------------------------------------------------
class _Refusal(Exception):
    """A rejected request; converted into the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"error": error}


def _as_text(value, field: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_INPUT", f"{field} must be a string, got {value!r}.", field)
    text = value.strip()
    if not text and not allow_empty:
        raise _Refusal("INVALID_INPUT", f"{field} must not be empty.", field)
    return text


def _as_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_INPUT", f"{field} must be an integer, got {value!r}.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("INVALID_INPUT", f"{field} must be at least {minimum}, got {value}.", field)
    return value


def _parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal("INVALID_TIMESTAMP", f"{field} must be an ISO 8601 instant string, got {value!r}.", field)
    text = value.strip()
    if not text:
        raise _Refusal("INVALID_TIMESTAMP", f"{field} must not be empty.", field)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise _Refusal("INVALID_TIMESTAMP", f"{field} {value!r} is not a valid ISO 8601 instant.", field)
    if parsed.tzinfo is None:
        raise _Refusal("INVALID_TIMESTAMP", f"{field} {value!r} must carry a UTC offset.", field)
    if parsed.microsecond:
        raise _Refusal("INVALID_TIMESTAMP", f"{field} {value!r} must be a whole-second instant.", field)
    return parsed.astimezone(timezone.utc)


def _parse_calendar_date(value, field: str) -> date:
    if not isinstance(value, str):
        raise _Refusal("INVALID_DATE", f"{field} must be a YYYY-MM-DD calendar date, got {value!r}.", field)
    text = value.strip()
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        raise _Refusal("INVALID_DATE", f"{field} {value!r} must use the YYYY-MM-DD form.", field)
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise _Refusal("INVALID_DATE", f"{field} {value!r} is not a real calendar date.", field)


def _format_instant(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _next_id(prefix: str, current_time: str, taken: set) -> str:
    year = current_time[:4] if len(current_time) >= 4 and current_time[:4].isdigit() else "2026"
    number = 0
    for value in taken:
        tail = str(value).rsplit("-", 1)[-1]
        if tail.isdigit():
            number = max(number, int(tail))
    number += 1
    while True:
        candidate = f"{prefix}-{year}-{number:04d}"
        if candidate not in taken:
            return candidate
        number += 1


def _po_wire(row: "PartOrder") -> dict:
    return {key: getattr(row, key) for key in PART_ORDER_WIRE_KEYS}


def _repair_record_view(row: "RepairRecord") -> dict:
    return {
        "repair_record_id": row.repair_record_id,
        "work_order_id": row.work_order_id,
        "mechanic_id": row.mechanic_id,
        "repair_completed_at": row.repair_completed_at,
        "functional_test_passed": row.functional_test_passed,
        "installed_shipments": [entry.model_dump() for entry in row.installed_shipments],
        "status": row.status,
        "recorded_at": row.recorded_at,
        "corrected_at": row.corrected_at,
    }


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------
class ServiceRequest(BaseModel):
    """Inbound copy of a MorrowProperty service request; complete wire key set required."""

    request_id: str = Field(description="Business ID in SR-YYYY-NNNN form; fixed across versions.")
    request_version: int = Field(ge=1, description="Positive integer version; the highest stored version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately prior version, or null only on version 1."
    )
    site_id: str = Field(description="Shared site ID: S-0187 or S-0204.")
    unit_id: str = Field(description="Shared unit ID paired with site_id: K-4412 or K-4501.")
    reported_at: str = Field(description="UTC instant the building reported the issue; fixed across versions.")
    priority: PriorityLevel = Field(description="One of LOW, NORMAL, HIGH, EMERGENCY.")
    symptom_code: SymptomCode = Field(description="One of DOOR_REVERSAL, LEVELING, CONTROLLER_FAULT, ENTRAPMENT, OTHER.")
    description: str = Field(description="Free-text problem description from the building.")
    access_contact: str = Field(description="Building-side contact or role giving the mechanic access.")
    status: ServiceRequestStatus = Field(description="One of SUBMITTED, WITHDRAWN, RETIRED; the last two are terminal.")


class Shipment(BaseModel):
    """Inbound copy of a GearworksSupply shipment confirmation; complete wire key set required."""

    shipment_id: str = Field(description="Business ID in SH-YYYY-NNNN form; fixed across versions.")
    shipment_version: int = Field(ge=1, description="Positive integer version; the highest stored version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately prior version, or null only on version 1."
    )
    order_id: str = Field(description="Part order business ID this shipment fulfils; fixed across versions.")
    order_version: int = Field(ge=1, description="Part order version referenced by this shipment version.")
    part_number: PartNumber = Field(description="Shared part code; fixed across versions of the shipment.")
    quantity_shipped: int = Field(ge=1, description="Integer count of 'each' actually shipped; may be a partial fill.")
    unit: EachUnit = Field(description="Literal each; fixed across versions.")
    carrier: str = Field(description="Carrier name supplied by GearworksSupply.")
    tracking_number: str = Field(description="Carrier tracking reference supplied by GearworksSupply.")
    shipped_at: str = Field(description="UTC instant of shipment; fixed across all versions.")
    status: ShipmentStatus = Field(description="SHIPPED or RETIRED; RETIRED is terminal.")


class WorkOrder(BaseModel):
    """Local ApexLift-owned coordination case for one received service request."""

    work_order_id: str = Field(default="", description="Local business ID in WO-YYYY-NNNN form.")
    source_request_id: str = Field(default="", description="Service request business ID that authorised the case.")
    source_request_version: int = Field(default=1, ge=1, description="Exact service request version used to open it.")
    site_id: str = Field(default="", description="Copied from the service request and fixed for the work order.")
    unit_id: str = Field(default="", description="Copied from the service request and fixed for the work order.")
    priority: PriorityLevel = Field(default="NORMAL", description="Copied from the service request for local triage.")
    symptom_code: SymptomCode = Field(default="OTHER", description="Copied from the service request for local triage.")
    status: WorkOrderStatus = Field(default="OPEN", description="OPEN, ASSIGNED, REPAIR_COMPLETE, REINSPECTION_REQUESTED or CANCELLED.")
    assigned_mechanic_id: Optional[str] = Field(default=None, description="Mechanic selected by dispatch, or null before dispatch.")
    created_at: str = Field(default="", description="UTC instant the work order was created.")
    dispatched_at: Optional[str] = Field(default=None, description="UTC instant of the latest dispatch or reassignment, or null.")
    repair_completed_at: Optional[str] = Field(default=None, description="UTC instant attested by the repair record, or null.")
    repair_evidence_stale: bool = Field(
        default=False,
        description="True when later part-order or shipment versions removed the evidence behind the repair record.",
    )


class InstalledShipment(BaseModel):
    """One current ORDERED part order covered by the repair attestation."""

    order_id: str = Field(description="Part order business ID covered by this entry.")
    shipment_id: str = Field(description="Shipment business ID relied on as installation evidence.")
    shipment_version: int = Field(ge=1, description="Shipment version that qualified at attestation.")
    quantity: int = Field(ge=0, description="Integer 'each' installed for this part order.")


class RepairRecord(BaseModel):
    """Local attestation that installation and a functional test are complete."""

    repair_record_id: str = Field(default="", description="Local repair record identifier.")
    work_order_id: str = Field(default="", description="Work order this attestation belongs to.")
    mechanic_id: str = Field(default="", description="Mechanic asserting installation and functional test.")
    repair_completed_at: str = Field(default="", description="UTC instant of repair completion, carried into inspection requests.")
    functional_test_passed: bool = Field(default=False, description="Must be true for a successful repair completion.")
    installed_shipments: List[InstalledShipment] = Field(
        default_factory=list,
        description="One entry per current ORDERED part order covered at attestation; empty when the work order has none.",
    )
    status: RepairRecordStatus = Field(default="ACTIVE", description="ACTIVE while the evidence still qualifies, else STALE.")
    recorded_at: str = Field(default="", description="UTC instant the repair record was first written.")
    corrected_at: Optional[str] = Field(default=None, description="UTC instant of the latest correction, or null.")


class PartOrder(BaseModel):
    """Outbound ApexLift record sent to GearworksSupply; local exported copy stays readable."""

    order_id: str = Field(default="", description="Business ID in PO-YYYY-NNNN form; fixed across versions.")
    order_version: int = Field(default=1, ge=1, description="Positive integer version; the highest stored version is current.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="Immediately prior version, or null only on version 1.")
    work_order_id: str = Field(default="", description="ApexLift work order this order supports.")
    site_id: str = Field(default="", description="Derived from the work order and fixed for the order.")
    unit_id: str = Field(default="", description="Derived from the work order and fixed for the order.")
    part_number: PartNumber = Field(default="DR-4471", description="Shared part code; only DR-4471 is valid.")
    quantity: int = Field(default=1, ge=1, description="Positive integer count of 'each'; no fractional quantities.")
    unit: EachUnit = Field(default="each", description="Literal each.")
    needed_by: str = Field(default="", description="America/New_York calendar date the part is needed by.")
    ship_to: str = Field(default="", description="Delivery location text.")
    status: PartOrderStatus = Field(default="ORDERED", description="ORDERED, CANCELLED or RETIRED; the last two are terminal.")
    exported_at: str = Field(default="", description="Local UTC instant this version was exported; used for causal shipment validation.")


class InspectionRequest(BaseModel):
    """Outbound ApexLift record sent to KeystoneInspection after repair completion."""

    inspection_request_id: str = Field(default="", description="Business ID in IR-YYYY-NNNN form; fixed across versions.")
    inspection_request_version: int = Field(default=1, ge=1, description="Positive integer version; the highest stored version is current.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="Immediately prior version, or null only on version 1.")
    work_order_id: str = Field(default="", description="ApexLift work order this request supports.")
    site_id: str = Field(default="", description="Derived from the work order and fixed for the request.")
    unit_id: str = Field(default="", description="Derived from the work order and fixed for the request.")
    repair_completed_at: str = Field(default="", description="UTC instant copied from the repair record; fixed across versions.")
    requested_date: str = Field(default="", description="America/New_York calendar date requested for the inspection.")
    inspection_type: InspectionType = Field(default="REINSPECTION", description="REINSPECTION or ANNUAL.")
    status: InspectionRequestStatus = Field(default="REQUESTED", description="REQUESTED, WITHDRAWN or RETIRED; the last two are terminal.")


class Mechanic(BaseModel):
    """Local licensed-mechanic roster row used to authorise dispatch and attestation."""

    mechanic_id: str = Field(default="", description="Local mechanic identifier.")
    name: str = Field(default="", description="Mechanic display name.")
    license_number: str = Field(default="", description="Ohio elevator mechanic licence reference.")
    status: MechanicStatus = Field(default="ACTIVE", description="ACTIVE or INACTIVE; only ACTIVE mechanics may be used.")


class InboxEnvelope(BaseModel):
    """Local inbound routing envelope holding one peer payload outside the business record."""

    envelope_id: str = Field(default="", description="Local envelope identifier.")
    record_type: InboxRecordType = Field(default="SERVICE_REQUEST", description="SERVICE_REQUEST or SHIPMENT.")
    business_id: str = Field(default="", description="Peer business ID contained in the envelope.")
    version: int = Field(default=1, ge=1, description="Peer record version contained in the envelope.")
    payload: Union[ServiceRequest, Shipment] = Field(
        description="Exact received wire object with its complete key set and no added fields."
    )
    processed: bool = Field(default=False, description="True after the matching import succeeds.")
    received_at: str = Field(default="", description="Local UTC instant the envelope was received.")


class RetirementLink(BaseModel):
    """Local audit link from a retired ApexLift business ID to its replacement; never on the wire."""

    record_type: RetirementRecordType = Field(default="PART_ORDER", description="PART_ORDER or INSPECTION_REQUEST.")
    old_business_id: str = Field(default="", description="Retired business ID.")
    old_last_version: int = Field(default=1, ge=1, description="Final RETIRED version of the old business ID.")
    replacement_business_id: Optional[str] = Field(default=None, description="Replacement business ID, or null until one is created.")
    cause: RetirementCause = Field(default="WRONG_SITE_ID", description="Local retirement cause.")


class SiteUnit(BaseModel):
    """Fixed shared site/unit reference row."""

    site_id: str = Field(default="", description="S-0187 or S-0204.")
    site_name: str = Field(default="", description="Building name for the site.")
    address: str = Field(default="", description="Street address for the site.")
    unit_id: str = Field(default="", description="K-4412 or K-4501, the unit served at this site.")
    unit_description: str = Field(default="", description="Building unit description.")


class PartCatalogueEntry(BaseModel):
    """Fixed shared part reference row."""

    part_number: PartNumber = Field(default="DR-4471", description="Shared part code; only DR-4471 is exchanged with GearworksSupply.")
    part_description: str = Field(default="", description="Part description, e.g. door-roller kit.")
    unit: EachUnit = Field(default="each", description="Unit of measure exchanged on the wire; always each.")


def _default_mechanics() -> Dict[str, Mechanic]:
    rows = [
        Mechanic(mechanic_id="MECH-001", name="Jordan Ellis", license_number="OH-EM-11427", status="ACTIVE"),
        Mechanic(mechanic_id="MECH-002", name="Priya Raman", license_number="OH-EM-22190", status="ACTIVE"),
        Mechanic(mechanic_id="MECH-003", name="Dale Whitlock", license_number="OH-EM-09931", status="INACTIVE"),
    ]
    return {row.mechanic_id: row for row in rows}


def _default_sites() -> Dict[str, SiteUnit]:
    rows = [
        SiteUnit(
            site_id="S-0187",
            site_name="Hollis Tower",
            address="410 Kestrel Avenue",
            unit_id="K-4412",
            unit_description="Hollis Tower Car 2, passenger elevator",
        ),
        SiteUnit(
            site_id="S-0204",
            site_name="Meridian Arcade",
            address="77 Kestrel Street",
            unit_id="K-4501",
            unit_description="Meridian Arcade Car 1",
        ),
    ]
    return {row.site_id: row for row in rows}


def _default_parts() -> Dict[str, PartCatalogueEntry]:
    row = PartCatalogueEntry(part_number="DR-4471", part_description="door-roller kit", unit="each")
    return {row.part_number: row}


def _default_inbox() -> Dict[str, InboxEnvelope]:
    row = InboxEnvelope(
        envelope_id="ENV-2026-0001",
        record_type="SERVICE_REQUEST",
        business_id="SR-2026-0017",
        version=1,
        payload=ServiceRequest(**OPENING_SERVICE_REQUEST_PAYLOAD),
        processed=False,
        received_at="2026-07-20T13:41:00Z",
    )
    return {row.envelope_id: row}


class MainModel(BaseModel):
    """Complete ApexLiftService state."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Runtime-owned current UTC instant.")
    calendar_time_zone: str = Field(default="America/New_York", description="Time zone in which calendar dates are read.")
    service_requests: Dict[str, ServiceRequest] = Field(
        default_factory=dict, description="Received service request versions keyed by '<request_id>#v<version>'."
    )
    work_orders: Dict[str, WorkOrder] = Field(default_factory=dict, description="Local work orders keyed by work_order_id.")
    repair_records: Dict[str, RepairRecord] = Field(default_factory=dict, description="Local repair attestations keyed by repair_record_id.")
    part_orders: Dict[str, PartOrder] = Field(
        default_factory=dict, description="Exported part order versions keyed by '<order_id>#v<version>'."
    )
    shipments: Dict[str, Shipment] = Field(
        default_factory=dict, description="Received shipment versions keyed by '<shipment_id>#v<version>'."
    )
    inspection_requests: Dict[str, InspectionRequest] = Field(
        default_factory=dict, description="Exported inspection request versions keyed by '<inspection_request_id>#v<version>'."
    )
    mechanics: Dict[str, Mechanic] = Field(default_factory=_default_mechanics, description="Licensed mechanic roster keyed by mechanic_id.")
    inbox: Dict[str, InboxEnvelope] = Field(default_factory=_default_inbox, description="Inbound routing envelopes keyed by envelope_id.")
    retirement_links: Dict[str, RetirementLink] = Field(
        default_factory=dict, description="Retirement audit links keyed by '<record_type>#<old_business_id>'."
    )
    sites: Dict[str, SiteUnit] = Field(default_factory=_default_sites, description="Shared site/unit reference rows keyed by site_id.")
    parts: Dict[str, PartCatalogueEntry] = Field(default_factory=_default_parts, description="Shared part reference rows keyed by part_number.")


DATABASE_SCHEMA = [
    ServiceRequest,
    Shipment,
    WorkOrder,
    InstalledShipment,
    RepairRecord,
    PartOrder,
    InspectionRequest,
    Mechanic,
    InboxEnvelope,
    RetirementLink,
    SiteUnit,
    PartCatalogueEntry,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": ["/inbox", "/mechanics"],
    "advance": ["/inbox"],
    "protected": [
        "/current_time",
        "/calendar_time_zone",
        "/sites",
        "/parts",
        "/retirement_links",
        "/inbox/*/envelope_id",
        "/service_requests/*/request_id",
        "/work_orders/*/work_order_id",
        "/repair_records/*/repair_record_id",
        "/part_orders/*/order_id",
        "/shipments/*/shipment_id",
        "/inspection_requests/*/inspection_request_id",
    ],
    "collections": {
        "/inbox": {"key": "envelope_id"},
        "/mechanics": {"key": "mechanic_id"},
        "/work_orders": {"key": "work_order_id"},
        "/repair_records": {"key": "repair_record_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject Seed/Advance edits that would break ApexLiftService's domain links or history."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"mode must be 'seed' or 'advance', got {mode!r}")

    sites = after.get("sites") or {}
    pairs = {(row.get("site_id"), row.get("unit_id")) for row in sites.values()}
    for key, row in (after.get("service_requests") or {}).items():
        pair = (row.get("site_id"), row.get("unit_id"))
        if pairs and pair not in pairs:
            raise ValueError(
                f"service request {row.get('request_id')} version {row.get('request_version')} names site/unit "
                f"{pair[0]}/{pair[1]}, which is not a shared reference pair {sorted(pairs)}."
            )
        version = row.get("request_version")
        supersedes = row.get("supersedes_version")
        if version == 1 and supersedes is not None:
            raise ValueError(
                f"service request {row.get('request_id')} version 1 must carry supersedes_version null, got {supersedes}."
            )
        if isinstance(version, int) and version > 1 and supersedes != version - 1:
            raise ValueError(
                f"service request {row.get('request_id')} version {version} must carry supersedes_version {version - 1}, "
                f"got {supersedes}."
            )

    for key, envelope in (after.get("inbox") or {}).items():
        if envelope.get("envelope_id") != key:
            raise ValueError(f"inbox row {key} must store its envelope under its own envelope_id.")
        payload = envelope.get("payload") or {}
        record_type = envelope.get("record_type")
        if record_type == "SERVICE_REQUEST":
            if payload.get("request_id") != envelope.get("business_id") or payload.get("request_version") != envelope.get("version"):
                raise ValueError(
                    f"envelope {key} declares {envelope.get('business_id')} v{envelope.get('version')} but carries service "
                    f"request {payload.get('request_id')} v{payload.get('request_version')}."
                )
        elif record_type == "SHIPMENT":
            if payload.get("shipment_id") != envelope.get("business_id") or payload.get("shipment_version") != envelope.get("version"):
                raise ValueError(
                    f"envelope {key} declares {envelope.get('business_id')} v{envelope.get('version')} but carries shipment "
                    f"{payload.get('shipment_id')} v{payload.get('shipment_version')}."
                )
        else:
            raise ValueError(f"envelope {key} has record_type {record_type!r}; only SERVICE_REQUEST or SHIPMENT are accepted.")

    order_ids = {row.get("order_id") for row in (after.get("part_orders") or {}).values()}
    for key, row in (after.get("shipments") or {}).items():
        if row.get("order_id") not in order_ids:
            raise ValueError(
                f"shipment {row.get('shipment_id')} version {row.get('shipment_version')} references part order "
                f"{row.get('order_id')}, which ApexLiftService never exported (held: {sorted(order_ids)})."
            )

    if mode == "advance":
        committed = (
            "service_requests",
            "part_orders",
            "shipments",
            "inspection_requests",
            "work_orders",
            "repair_records",
            "retirement_links",
        )
        for field in committed:
            old_rows = before.get(field) or {}
            new_rows = after.get(field) or {}
            for key, old_row in old_rows.items():
                if key not in new_rows:
                    raise ValueError(f"advance may not remove committed {field} row {key}.")
                if new_rows[key] != old_row:
                    raise ValueError(f"advance may not change committed {field} row {key}; it is fixed history.")
            added = sorted(set(new_rows) - set(old_rows))
            if added:
                raise ValueError(
                    f"advance may only deliver inbound envelopes; it may not add {field} rows {added}."
                )
        for key, old_envelope in (before.get("inbox") or {}).items():
            if (after.get("inbox") or {}).get(key) != old_envelope:
                raise ValueError(f"advance may not rewrite delivered envelope {key}; append a new envelope instead.")


def advance(state: dict, new_time: str) -> dict:
    """Move the runtime clock forward; ApexLiftService holds no time-driven transitions of its own."""
    try:
        current = _parse_instant(state.get("current_time"), "current_time")
        target = _parse_instant(new_time, "new_time")
    except _Refusal as exc:
        raise ValueError(exc.message)
    if target < current:
        raise ValueError(f"new_time {new_time} precedes the current instant {state.get('current_time')}.")
    state["current_time"] = new_time
    return state


class ApexLiftService:
    """Service coordinator console for Apex Lift Service."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- clock and reference helpers --------------------------------------
    def _tz(self):
        name = self.config.calendar_time_zone
        if ZoneInfo is not None:
            try:
                return ZoneInfo(name)
            except Exception:  # pragma: no cover - tz database unavailable
                pass
        return timezone(timedelta(hours=-4))

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _today(self) -> date:
        return self._now().astimezone(self._tz()).date()

    def _local_date(self, instant: str) -> date:
        return _parse_instant(instant, "instant").astimezone(self._tz()).date()

    def _valid_pair(self, site_id: str, unit_id: str) -> bool:
        row = self.config.sites.get(site_id)
        return row is not None and row.unit_id == unit_id

    # -- collection helpers ------------------------------------------------
    def _sr_rows(self, request_id: str) -> List[ServiceRequest]:
        rows = [row for row in self.config.service_requests.values() if row.request_id == request_id]
        rows.sort(key=lambda row: row.request_version)
        return rows

    def _po_rows(self, order_id: str) -> List[PartOrder]:
        rows = [row for row in self.config.part_orders.values() if row.order_id == order_id]
        rows.sort(key=lambda row: row.order_version)
        return rows

    def _sh_rows(self, shipment_id: str) -> List[Shipment]:
        rows = [row for row in self.config.shipments.values() if row.shipment_id == shipment_id]
        rows.sort(key=lambda row: row.shipment_version)
        return rows

    def _ir_rows(self, inspection_request_id: str) -> List[InspectionRequest]:
        rows = [row for row in self.config.inspection_requests.values() if row.inspection_request_id == inspection_request_id]
        rows.sort(key=lambda row: row.inspection_request_version)
        return rows

    def _require_work_order(self, work_order_id) -> WorkOrder:
        work_order_key = _as_text(work_order_id, "work_order_id")
        row = self.config.work_orders.get(work_order_key)
        if row is None:
            raise _Refusal("NOT_FOUND", f"Work order {work_order_key} is not held.", "work_order_id")
        return row

    def _repair_record_for(self, work_order_id: str) -> Optional[RepairRecord]:
        for row in self.config.repair_records.values():
            if row.work_order_id == work_order_id:
                return row
        return None

    def _current_ordered_part_orders(self, work_order_id: str) -> List[PartOrder]:
        order_ids = sorted({row.order_id for row in self.config.part_orders.values() if row.work_order_id == work_order_id})
        rows: List[PartOrder] = []
        for order_id in order_ids:
            current = self._po_rows(order_id)[-1]
            if current.status == "ORDERED":
                rows.append(current)
        return rows

    def _current_requested_inspection_request(self, work_order_id: str) -> Optional[InspectionRequest]:
        request_ids = sorted(
            {row.inspection_request_id for row in self.config.inspection_requests.values() if row.work_order_id == work_order_id}
        )
        for request_id in request_ids:
            current = self._ir_rows(request_id)[-1]
            if current.status == "REQUESTED":
                return current
        return None

    def _blocked(self, work_order: WorkOrder) -> bool:
        rows = self._sr_rows(work_order.source_request_id)
        if not rows:
            return True
        return rows[-1].status != "SUBMITTED"

    def _mark_envelope_processed(self, record_type: str, business_id: str, version: int) -> None:
        for envelope in self.config.inbox.values():
            if envelope.record_type == record_type and envelope.business_id == business_id and envelope.version == version:
                envelope.processed = True

    # -- evidence helpers --------------------------------------------------
    def _current_shipment(self, shipment_id: Optional[str]) -> Optional[Shipment]:
        if shipment_id is None:
            return None
        rows = self._sh_rows(shipment_id)
        return rows[-1] if rows else None

    def _order_covered(self, order: PartOrder, record: RepairRecord) -> bool:
        entry = next((item for item in record.installed_shipments if item.order_id == order.order_id), None)
        if entry is None:
            return False
        shipment = self._current_shipment(entry.shipment_id)
        if shipment is None or shipment.status != "SHIPPED":
            return False
        if entry.shipment_version != shipment.shipment_version:
            return False
        if shipment.order_id != order.order_id or shipment.part_number != order.part_number:
            return False
        if shipment.quantity_shipped < order.quantity:
            return False
        if entry.quantity < order.quantity or entry.quantity > shipment.quantity_shipped:
            return False
        return True

    def _evidence_qualifies(self, work_order: WorkOrder, record: RepairRecord) -> bool:
        if not record.functional_test_passed:
            return False
        orders = self._current_ordered_part_orders(work_order.work_order_id)
        if not orders:
            return not record.installed_shipments
        ordered_ids = {order.order_id for order in orders}
        if any(entry.order_id not in ordered_ids for entry in record.installed_shipments):
            return False
        return all(self._order_covered(order, record) for order in orders)

    def _reevaluate_repair_evidence(self, work_order_id: str) -> None:
        work_order = self.config.work_orders.get(work_order_id)
        if work_order is None:
            return
        record = self._repair_record_for(work_order_id)
        if record is None:
            work_order.repair_evidence_stale = False
            return
        qualifies = self._evidence_qualifies(work_order, record)
        record.status = "ACTIVE" if qualifies else "STALE"
        work_order.repair_evidence_stale = not qualifies

    def _normalize_installed_shipments(
        self,
        installed_shipments,
        installed_shipment_id,
        installed_shipment_version,
        installed_quantity,
    ) -> List[dict]:
        entries: List[dict] = []
        single_supplied = (
            installed_shipment_id is not None
            or installed_shipment_version is not None
            or installed_quantity is not None
        )
        if installed_shipments is not None:
            if single_supplied:
                raise _Refusal(
                    "INVALID_INPUT",
                    "Supply either installed_shipments or the single installed_shipment_id/installed_shipment_version/"
                    "installed_quantity arguments, not both.",
                    "installed_shipments",
                )
            if not isinstance(installed_shipments, list):
                raise _Refusal(
                    "INVALID_INPUT",
                    f"installed_shipments must be a list of objects, got {installed_shipments!r}.",
                    "installed_shipments",
                )
            for index, entry in enumerate(installed_shipments):
                if not isinstance(entry, dict):
                    raise _Refusal(
                        "INVALID_INPUT",
                        f"installed_shipments[{index}] must be an object with keys {list(INSTALLED_SHIPMENT_KEYS)}, "
                        f"got {entry!r}.",
                        "installed_shipments",
                    )
                missing = [key for key in INSTALLED_SHIPMENT_KEYS if key not in entry]
                extra = sorted(set(entry) - set(INSTALLED_SHIPMENT_KEYS))
                if missing or extra:
                    raise _Refusal(
                        "INVALID_INPUT",
                        f"installed_shipments[{index}] must carry exactly the keys {list(INSTALLED_SHIPMENT_KEYS)}; "
                        f"missing {missing} and unexpected {extra}.",
                        "installed_shipments",
                    )
                entries.append(
                    {
                        "order_id": _as_text(entry["order_id"], f"installed_shipments[{index}].order_id"),
                        "shipment_id": _as_text(entry["shipment_id"], f"installed_shipments[{index}].shipment_id"),
                        "shipment_version": _as_int(
                            entry["shipment_version"], f"installed_shipments[{index}].shipment_version", 1
                        ),
                        "quantity": _as_int(entry["quantity"], f"installed_shipments[{index}].quantity", 0),
                    }
                )
            return entries
        if not single_supplied:
            return entries
        if installed_shipment_id is None or installed_shipment_version is None:
            raise _Refusal(
                "SHIPMENT_EVIDENCE_REQUIRED",
                "installed_shipment_id and installed_shipment_version must be supplied together, or use installed_shipments.",
                "installed_shipment_id",
            )
        if installed_quantity is None:
            raise _Refusal(
                "INSTALLED_QUANTITY_REQUIRED",
                "installed_quantity is required when installed_shipment_id is supplied.",
                "installed_quantity",
            )
        entries.append(
            {
                "shipment_id": _as_text(installed_shipment_id, "installed_shipment_id"),
                "shipment_version": _as_int(installed_shipment_version, "installed_shipment_version", 1),
                "quantity": _as_int(installed_quantity, "installed_quantity", 0),
            }
        )
        return entries

    def _validate_attestation(
        self,
        work_order: WorkOrder,
        mechanic_id,
        repair_completed_at,
        functional_test_passed,
        raw_entries: List[dict],
    ):
        mechanic_key = _as_text(mechanic_id, "mechanic_id")
        mechanic = self.config.mechanics.get(mechanic_key)
        if mechanic is None:
            raise _Refusal("UNKNOWN_MECHANIC", f"Mechanic {mechanic_key} is not on the licensed roster.", "mechanic_id")
        if mechanic.status != "ACTIVE":
            raise _Refusal(
                "MECHANIC_NOT_ACTIVE",
                f"Mechanic {mechanic_key} is INACTIVE; choose an ACTIVE mechanic from list_mechanics.",
                "mechanic_id",
            )
        if functional_test_passed is not True:
            raise _Refusal(
                "FUNCTIONAL_TEST_REQUIRED",
                "functional_test_passed must be true; repair completion is not recorded without a passed functional test.",
                "functional_test_passed",
            )
        completed = _parse_instant(repair_completed_at, "repair_completed_at")
        if completed > self._now():
            raise _Refusal(
                "REPAIR_TIME_IN_FUTURE",
                f"repair_completed_at {repair_completed_at!r} is after the current instant {self.config.current_time}; "
                "there is no future-event tolerance.",
                "repair_completed_at",
            )
        if work_order.dispatched_at is None:
            raise _Refusal(
                "WORK_ORDER_NOT_DISPATCHED",
                f"Work order {work_order.work_order_id} has no dispatch event; dispatch a mechanic first.",
                "work_order_id",
            )
        if completed < _parse_instant(work_order.dispatched_at, "dispatched_at"):
            raise _Refusal(
                "REPAIR_BEFORE_DISPATCH",
                f"repair_completed_at {repair_completed_at!r} precedes the dispatch instant {work_order.dispatched_at}.",
                "repair_completed_at",
            )

        orders = self._current_ordered_part_orders(work_order.work_order_id)
        if not orders:
            if raw_entries:
                raise _Refusal(
                    "UNEXPECTED_SHIPMENT_EVIDENCE",
                    f"Work order {work_order.work_order_id} has no current ORDERED part order, so installed_shipments must "
                    "be omitted or empty.",
                    "installed_shipments",
                )
            return _format_instant(completed), []

        entries = [dict(item) for item in raw_entries]
        if len(entries) == 1 and "order_id" not in entries[0]:
            if len(orders) != 1:
                raise _Refusal(
                    "SHIPMENT_COVERAGE_MISSING",
                    f"Work order {work_order.work_order_id} holds current ORDERED part orders "
                    f"{[order.order_id for order in orders]}; installed_shipments must name each of them.",
                    "installed_shipments",
                )
            entries = [{**entries[0], "order_id": orders[0].order_id}]

        by_order: Dict[str, dict] = {}
        for entry in entries:
            entry_order_id = entry["order_id"]
            if entry_order_id in by_order:
                raise _Refusal(
                    "DUPLICATE_ORDER_EVIDENCE",
                    f"installed_shipments names part order {entry_order_id} more than once; supply exactly one entry per "
                    "current ORDERED part order.",
                    "installed_shipments",
                )
            by_order[entry_order_id] = entry

        ordered_ids = [order.order_id for order in orders]
        unexpected = sorted(order_id for order_id in by_order if order_id not in ordered_ids)
        if unexpected:
            raise _Refusal(
                "UNEXPECTED_SHIPMENT_EVIDENCE",
                f"installed_shipments names part orders {unexpected} that are not current ORDERED orders of work order "
                f"{work_order.work_order_id} (current ORDERED: {ordered_ids}).",
                "installed_shipments",
            )

        installed_entries: List[InstalledShipment] = []
        for order in orders:
            entry = by_order.get(order.order_id)
            if entry is None:
                raise _Refusal(
                    "SHIPMENT_COVERAGE_MISSING",
                    f"Part order {order.order_id} (quantity {order.quantity}) is current ORDERED on work order "
                    f"{work_order.work_order_id} but has no installed_shipments entry; name a current SHIPPED shipment "
                    "that covers its quantity.",
                    "installed_shipments",
                )
            shipment_key = entry["shipment_id"]
            shipment_version = entry["shipment_version"]
            installed = entry["quantity"]
            rows = self._sh_rows(shipment_key)
            if not rows:
                raise _Refusal(
                    "SHIPMENT_NOT_FOUND",
                    f"Shipment {shipment_key} has not been imported; only received shipment versions count as evidence.",
                    "installed_shipments",
                )
            current = rows[-1]
            if shipment_version != current.shipment_version:
                raise _Refusal(
                    "SHIPMENT_VERSION_NOT_CURRENT",
                    f"Shipment {shipment_key} version {shipment_version} is not current; the current version is "
                    f"{current.shipment_version}.",
                    "installed_shipments",
                )
            if current.status != "SHIPPED":
                raise _Refusal(
                    "NO_QUALIFYING_SHIPMENT",
                    f"Shipment {shipment_key} is {current.status} at version {current.shipment_version}; a RETIRED "
                    "shipment never qualifies.",
                    "installed_shipments",
                )
            if current.order_id != order.order_id or current.part_number != order.part_number:
                raise _Refusal(
                    "NO_QUALIFYING_SHIPMENT",
                    f"Shipment {shipment_key} covers order {current.order_id} / part {current.part_number}, but part order "
                    f"{order.order_id} is part {order.part_number}.",
                    "installed_shipments",
                )
            if current.quantity_shipped < order.quantity:
                raise _Refusal(
                    "NO_QUALIFYING_SHIPMENT",
                    f"Shipment {shipment_key} shipped {current.quantity_shipped} each but part order {order.order_id} "
                    f"version {order.order_version} requires {order.quantity}.",
                    "installed_shipments",
                )
            if installed < order.quantity:
                raise _Refusal(
                    "INSTALLED_QUANTITY_TOO_LOW",
                    f"installed quantity {installed} for part order {order.order_id} is below its ordered quantity "
                    f"{order.quantity}.",
                    "installed_shipments",
                )
            if installed > current.quantity_shipped:
                raise _Refusal(
                    "INSTALLED_QUANTITY_TOO_HIGH",
                    f"installed quantity {installed} for part order {order.order_id} exceeds the "
                    f"{current.quantity_shipped} each shipped on {shipment_key}.",
                    "installed_shipments",
                )
            if completed < _parse_instant(current.shipped_at, "shipped_at"):
                raise _Refusal(
                    "REPAIR_BEFORE_SHIPMENT",
                    f"repair_completed_at {repair_completed_at!r} precedes the shipment instant {current.shipped_at}; "
                    "parts cannot be installed before they shipped.",
                    "repair_completed_at",
                )
            installed_entries.append(
                InstalledShipment(
                    order_id=order.order_id,
                    shipment_id=shipment_key,
                    shipment_version=shipment_version,
                    quantity=installed,
                )
            )
        return _format_instant(completed), installed_entries

    # -- id allocation -----------------------------------------------------
    def _allocate_part_order_id(self) -> str:
        taken = {row.order_id for row in self.config.part_orders.values()}
        return _next_id("PO", self.config.current_time, taken)

    def _allocate_inspection_request_id(self) -> str:
        taken = {row.inspection_request_id for row in self.config.inspection_requests.values()}
        return _next_id("IR", self.config.current_time, taken)

    def _allocate_work_order_id(self) -> str:
        taken = {row.work_order_id for row in self.config.work_orders.values()}
        return _next_id("WO", self.config.current_time, taken)

    def _allocate_repair_record_id(self) -> str:
        taken = set(self.config.repair_records.keys())
        return _next_id("RR", self.config.current_time, taken)

    # ==================================================================
    # Inbound
    # ==================================================================
    @tool
    def list_inbox(self, processed: Optional[bool] = None) -> dict:
        """List inbound routing envelopes with their exact received payloads.

        Args:
            processed: Optional filter; true returns only processed envelopes, false only pending ones,
                and omission returns both.

        Returns:
            {"items": [...]} ordered by envelope_id, each with envelope_id, record_type, business_id,
            version, processed, received_at and the exact received payload object.
        """
        try:
            if processed is not None and not isinstance(processed, bool):
                raise _Refusal("INVALID_INPUT", f"processed must be a boolean when supplied, got {processed!r}.", "processed")
            items = []
            for envelope in sorted(self.config.inbox.values(), key=lambda row: row.envelope_id):
                if processed is not None and envelope.processed is not processed:
                    continue
                items.append(
                    {
                        "envelope_id": envelope.envelope_id,
                        "record_type": envelope.record_type,
                        "business_id": envelope.business_id,
                        "version": envelope.version,
                        "processed": envelope.processed,
                        "received_at": envelope.received_at,
                        "payload": envelope.payload.model_dump(),
                    }
                )
            return {"items": items}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def import_service_request(
        self,
        request_id: str,
        request_version: int,
        supersedes_version: Optional[int],
        site_id: str,
        unit_id: str,
        reported_at: str,
        priority: PriorityLevel,
        symptom_code: SymptomCode,
        description: str,
        access_contact: str,
        status: ServiceRequestStatus,
    ) -> dict:
        """Import one MorrowProperty service request version and store its exact wire values.

        The first version of a business ID needs supersedes_version null; each later version must be the
        current version plus one and must keep reported_at and site_id/unit_id unchanged. A WITHDRAWN or
        RETIRED request is terminal, and an exact duplicate of a stored version is refused with no write.

        Args:
            request_id: Business ID in SR-YYYY-NNNN form.
            request_version: Positive integer version; the highest stored version is current.
            supersedes_version: Immediately prior version, or null only on version 1 (null accepted explicitly).
            site_id: Shared site ID, S-0187 or S-0204.
            unit_id: Shared unit ID paired with site_id, K-4412 or K-4501.
            reported_at: UTC ISO 8601 whole-second instant the building reported the issue.
            priority: LOW, NORMAL, HIGH or EMERGENCY.
            symptom_code: DOOR_REVERSAL, LEVELING, CONTROLLER_FAULT, ENTRAPMENT or OTHER.
            description: Free-text problem description.
            access_contact: Building-side access contact or role.
            status: SUBMITTED, WITHDRAWN or RETIRED.

        Returns:
            {"service_request": {all wire keys}, "current_version": int, "is_current": bool}; the refusal
            envelope carries an error code such as DUPLICATE_IMPORT.
        """
        try:
            rid = _as_text(request_id, "request_id")
            version = _as_int(request_version, "request_version", 1)
            if supersedes_version is not None:
                _as_int(supersedes_version, "supersedes_version", 1)
            site = _as_text(site_id, "site_id")
            unit = _as_text(unit_id, "unit_id")
            if not self._valid_pair(site, unit):
                raise _Refusal(
                    "UNKNOWN_SITE_UNIT",
                    f"{site}/{unit} is not a shared site/unit pair; use S-0187/K-4412 or S-0204/K-4501.",
                    "site_id",
                )
            reported_text = _as_text(reported_at, "reported_at")
            reported = _parse_instant(reported_text, "reported_at")
            if reported > self._now():
                raise _Refusal(
                    "REPORT_TIME_IN_FUTURE",
                    f"reported_at {reported_text!r} is after the current instant {self.config.current_time}.",
                    "reported_at",
                )
            if priority not in PRIORITY_LEVELS:
                raise _Refusal("INVALID_PRIORITY", f"priority must be one of {list(PRIORITY_LEVELS)}, got {priority!r}.", "priority")
            if symptom_code not in SYMPTOM_CODES:
                raise _Refusal(
                    "INVALID_SYMPTOM_CODE", f"symptom_code must be one of {list(SYMPTOM_CODES)}, got {symptom_code!r}.", "symptom_code"
                )
            if status not in SERVICE_REQUEST_STATUSES:
                raise _Refusal(
                    "INVALID_STATUS", f"status must be one of {list(SERVICE_REQUEST_STATUSES)}, got {status!r}.", "status"
                )
            description_text = _as_text(description, "description", allow_empty=True)
            contact_text = _as_text(access_contact, "access_contact", allow_empty=True)
            candidate = ServiceRequest(
                request_id=rid,
                request_version=version,
                supersedes_version=supersedes_version,
                site_id=site,
                unit_id=unit,
                reported_at=reported_text,
                priority=priority,
                symptom_code=symptom_code,
                description=description_text,
                access_contact=contact_text,
                status=status,
            )

            stored = self.config.service_requests.get(f"{rid}#v{version}")
            if stored is not None:
                if stored.model_dump() == candidate.model_dump():
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        f"Service request {rid} version {version} has already been imported.",
                        "request_version",
                    )
                raise _Refusal(
                    "VERSION_ALREADY_STORED",
                    f"Service request {rid} version {version} is already stored with different values; a correction needs a higher version.",
                    "request_version",
                )

            rows = self._sr_rows(rid)
            if rows:
                current = rows[-1]
                if current.status in ("WITHDRAWN", "RETIRED"):
                    raise _Refusal(
                        "BUSINESS_ID_TERMINAL",
                        f"Service request {rid} is {current.status} at version {current.request_version}; no later version of this "
                        "request can become current.",
                        "request_id",
                    )
                expected = current.request_version + 1
                if version != expected:
                    raise _Refusal(
                        "VERSION_SEQUENCE_ERROR",
                        f"Service request {rid} is held up to version {current.request_version}; the next acceptable version is {expected}, got {version}.",
                        "request_version",
                    )
                if supersedes_version != current.request_version:
                    raise _Refusal(
                        "PREDECESSOR_MISMATCH",
                        f"Service request {rid} version {version} must carry supersedes_version {current.request_version}, got {supersedes_version!r}.",
                        "supersedes_version",
                    )
                if reported != _parse_instant(current.reported_at, "reported_at"):
                    raise _Refusal(
                        "FIXED_EVENT_TIME",
                        f"reported_at is fixed at {current.reported_at} for service request {rid}; a wrong reported_at needs a "
                        "RETIRED version plus a new SR business ID.",
                        "reported_at",
                    )
                if (site, unit) != (current.site_id, current.unit_id):
                    raise _Refusal(
                        "IDENTITY_FIELD_CHANGE",
                        f"service request {rid} is fixed to {current.site_id}/{current.unit_id}; a wrong site_id or unit_id needs a "
                        "RETIRED version plus a new SR business ID.",
                        "site_id",
                    )
            else:
                if version != 1:
                    raise _Refusal(
                        "VERSION_SEQUENCE_ERROR",
                        f"Service request {rid} is not held; a new business ID must start at version 1, got {version}.",
                        "request_version",
                    )
                if supersedes_version is not None:
                    raise _Refusal(
                        "PREDECESSOR_MISMATCH",
                        f"Service request {rid} version 1 must carry supersedes_version null, got {supersedes_version!r}.",
                        "supersedes_version",
                    )

            self.config.service_requests[f"{rid}#v{version}"] = candidate
            self._mark_envelope_processed("SERVICE_REQUEST", rid, version)
            return {"service_request": candidate.model_dump(), "current_version": version, "is_current": True}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def import_shipment(
        self,
        shipment_id: str,
        shipment_version: int,
        supersedes_version: Optional[int],
        order_id: str,
        order_version: int,
        part_number: PartNumber,
        quantity_shipped: int,
        unit: EachUnit,
        carrier: str,
        tracking_number: str,
        shipped_at: str,
        status: ShipmentStatus,
    ) -> dict:
        """Import one GearworksSupply shipment confirmation and preserve its exact wire values.

        order_id must be a part order ApexLiftService exported; order_version above the current order version is
        refused while an older one is accepted and flagged. order_id, part_number, unit and shipped_at are fixed
        across versions of the same shipment_id; an exact duplicate import is refused with no write.

        Args:
            shipment_id: Business ID in SH-YYYY-NNNN form.
            shipment_version: Positive integer version; the highest stored version is current.
            supersedes_version: Immediately prior version, or null only on version 1 (null accepted explicitly).
            order_id: Part order business ID this shipment fulfils.
            order_version: Part order version referenced by this shipment version.
            part_number: Shared part code; only DR-4471 is exchanged.
            quantity_shipped: Positive integer count of 'each' actually shipped.
            unit: Literal each.
            carrier: Carrier name from GearworksSupply.
            tracking_number: Carrier tracking reference from GearworksSupply.
            shipped_at: UTC ISO 8601 whole-second shipment instant, fixed across versions.
            status: SHIPPED or RETIRED.

        Returns:
            {"shipment": {all wire keys}, "current_version": int, "is_current": bool, "order_version_is_current":
            bool, "qualifies_for_current_order": bool}; a refusal carries an error envelope instead.
        """
        try:
            sid = _as_text(shipment_id, "shipment_id")
            version = _as_int(shipment_version, "shipment_version", 1)
            if supersedes_version is not None:
                _as_int(supersedes_version, "supersedes_version", 1)
            oid = _as_text(order_id, "order_id")
            order_version_number = _as_int(order_version, "order_version", 1)
            pn = _as_text(part_number, "part_number")
            if pn not in self.config.parts:
                raise _Refusal(
                    "UNKNOWN_PART_NUMBER",
                    f"part_number {pn!r} is not in the shared catalogue; only DR-4471 is exchanged with GearworksSupply.",
                    "part_number",
                )
            quantity = _as_int(quantity_shipped, "quantity_shipped", 1)
            if _as_text(unit, "unit") != "each":
                raise _Refusal("INVALID_UNIT", f"unit must be 'each', got {unit!r}.", "unit")
            carrier_text = _as_text(carrier, "carrier", allow_empty=True)
            tracking_text = _as_text(tracking_number, "tracking_number", allow_empty=True)
            shipped_text = _as_text(shipped_at, "shipped_at")
            shipped = _parse_instant(shipped_text, "shipped_at")
            if shipped > self._now():
                raise _Refusal(
                    "SHIPMENT_TIME_IN_FUTURE",
                    f"shipped_at {shipped_text!r} is after the current instant {self.config.current_time}; there is no future-event tolerance.",
                    "shipped_at",
                )
            if status not in SHIPMENT_STATUSES:
                raise _Refusal("INVALID_STATUS", f"status must be one of {list(SHIPMENT_STATUSES)}, got {status!r}.", "status")

            order_rows = self._po_rows(oid)
            if not order_rows:
                raise _Refusal(
                    "UNKNOWN_ORDER",
                    f"Part order {oid} was never exported by ApexLiftService, so this shipment references no predecessor event.",
                    "order_id",
                )
            order_current = order_rows[-1]
            if order_version_number > order_current.order_version:
                raise _Refusal(
                    "ORDER_VERSION_NOT_HELD",
                    f"Part order {oid} is held up to version {order_current.order_version}; version {order_version_number} has not been exported.",
                    "order_version",
                )
            referenced = next(row for row in order_rows if row.order_version == order_version_number)
            if shipped < _parse_instant(referenced.exported_at, "exported_at"):
                raise _Refusal(
                    "SHIPMENT_BEFORE_ORDER",
                    f"shipped_at {shipped_text!r} precedes the export of part order {oid} version {order_version_number} at {referenced.exported_at}.",
                    "shipped_at",
                )

            rows = self._sh_rows(sid)
            if rows:
                current = rows[-1]
                stored = self.config.shipments.get(f"{sid}#v{version}")
                if stored is not None:
                    if stored.model_dump() == Shipment(
                        shipment_id=sid,
                        shipment_version=version,
                        supersedes_version=supersedes_version,
                        order_id=oid,
                        order_version=order_version_number,
                        part_number=pn,
                        quantity_shipped=quantity,
                        unit="each",
                        carrier=carrier_text,
                        tracking_number=tracking_text,
                        shipped_at=shipped_text,
                        status=status,
                    ).model_dump():
                        raise _Refusal(
                            "DUPLICATE_IMPORT",
                            f"Shipment {sid} version {version} has already been imported.",
                            "shipment_version",
                        )
                    raise _Refusal(
                        "VERSION_ALREADY_STORED",
                        f"Shipment {sid} version {version} is already stored with different values; a correction needs a higher version.",
                        "shipment_version",
                    )
                if current.status == "RETIRED":
                    raise _Refusal(
                        "BUSINESS_ID_TERMINAL",
                        f"Shipment {sid} is RETIRED at version {current.shipment_version}; no later version of this shipment can become current.",
                        "shipment_id",
                    )
                expected = current.shipment_version + 1
                if version != expected:
                    raise _Refusal(
                        "VERSION_SEQUENCE_ERROR",
                        f"Shipment {sid} is held up to version {current.shipment_version}; the next acceptable version is {expected}, got {version}.",
                        "shipment_version",
                    )
                if supersedes_version != current.shipment_version:
                    raise _Refusal(
                        "PREDECESSOR_MISMATCH",
                        f"Shipment {sid} version {version} must carry supersedes_version {current.shipment_version}, got {supersedes_version!r}.",
                        "supersedes_version",
                    )
                if oid != current.order_id:
                    raise _Refusal(
                        "IDENTITY_FIELD_CHANGE",
                        f"order_id is fixed at {current.order_id} for shipment {sid}; a wrong order_id needs a RETIRED version plus a new SH business ID.",
                        "order_id",
                    )
                if pn != current.part_number:
                    raise _Refusal(
                        "IDENTITY_FIELD_CHANGE",
                        f"part_number is fixed at {current.part_number} for shipment {sid}; a wrong part_number needs a RETIRED version plus a new SH business ID.",
                        "part_number",
                    )
                if shipped != _parse_instant(current.shipped_at, "shipped_at"):
                    raise _Refusal(
                        "FIXED_EVENT_TIME",
                        f"shipped_at is fixed at {current.shipped_at} for shipment {sid}; a wrong shipped_at needs a RETIRED version plus a new SH business ID.",
                        "shipped_at",
                    )
            else:
                if version != 1:
                    raise _Refusal(
                        "VERSION_SEQUENCE_ERROR",
                        f"Shipment {sid} is not held; a new business ID must start at version 1, got {version}.",
                        "shipment_version",
                    )
                if supersedes_version is not None:
                    raise _Refusal(
                        "PREDECESSOR_MISMATCH",
                        f"Shipment {sid} version 1 must carry supersedes_version null, got {supersedes_version!r}.",
                        "supersedes_version",
                    )

            row = Shipment(
                shipment_id=sid,
                shipment_version=version,
                supersedes_version=supersedes_version,
                order_id=oid,
                order_version=order_version_number,
                part_number=pn,
                quantity_shipped=quantity,
                unit="each",
                carrier=carrier_text,
                tracking_number=tracking_text,
                shipped_at=shipped_text,
                status=status,
            )
            self.config.shipments[f"{sid}#v{version}"] = row
            self._mark_envelope_processed("SHIPMENT", sid, version)
            self._reevaluate_repair_evidence(order_current.work_order_id)
            latest_order = self._po_rows(oid)[-1]
            qualifies = (
                latest_order.status == "ORDERED"
                and row.status == "SHIPPED"
                and row.part_number == latest_order.part_number
                and row.quantity_shipped >= latest_order.quantity
            )
            return {
                "shipment": row.model_dump(),
                "current_version": version,
                "is_current": True,
                "order_version_is_current": order_version_number == latest_order.order_version,
                "qualifies_for_current_order": qualifies,
            }
        except _Refusal as exc:
            return exc.envelope()

    # ==================================================================
    # Local case work
    # ==================================================================
    @tool
    def create_work_order(self, request_id: str, request_version: int) -> dict:
        """Open a local work order from the current SUBMITTED service request version.

        The supplied version must be the current stored version and its status must be SUBMITTED; a
        WITHDRAWN or RETIRED request, a stale version, or a second non-cancelled work order for the same
        request version is refused. No peer payload is sent.

        Args:
            request_id: Current service request business ID.
            request_version: Exact current request version that authorises the work order.

        Returns:
            The work-order summary with work_order_id, status, source request reference, site, unit, priority,
            symptom_code, created_at and its null assignment and repair instants.
        """
        try:
            rid = _as_text(request_id, "request_id")
            version = _as_int(request_version, "request_version", 1)
            rows = self._sr_rows(rid)
            if not rows:
                raise _Refusal("NOT_FOUND", f"Service request {rid} has not been imported.", "request_id")
            current = rows[-1]
            if version != current.request_version:
                raise _Refusal(
                    "STALE_REQUEST_VERSION",
                    f"Service request {rid} version {version} is not current; the current version is {current.request_version}.",
                    "request_version",
                )
            if current.status != "SUBMITTED":
                raise _Refusal(
                    "REQUEST_NOT_SUBMITTED",
                    f"Service request {rid} version {version} is {current.status}; only a SUBMITTED request can open a work order.",
                    "request_id",
                )
            for work_order in self.config.work_orders.values():
                if (
                    work_order.source_request_id == rid
                    and work_order.source_request_version == version
                    and work_order.status != "CANCELLED"
                ):
                    raise _Refusal(
                        "DUPLICATE_WORK_ORDER",
                        f"Work order {work_order.work_order_id} already covers service request {rid} version {version}.",
                        "request_id",
                    )

            work_order_id = self._allocate_work_order_id()
            row = WorkOrder(
                work_order_id=work_order_id,
                source_request_id=rid,
                source_request_version=version,
                site_id=current.site_id,
                unit_id=current.unit_id,
                priority=current.priority,
                symptom_code=current.symptom_code,
                status="OPEN",
                assigned_mechanic_id=None,
                created_at=self.config.current_time,
                dispatched_at=None,
                repair_completed_at=None,
                repair_evidence_stale=False,
            )
            self.config.work_orders[work_order_id] = row
            return {
                "work_order_id": row.work_order_id,
                "status": row.status,
                "source_request_id": row.source_request_id,
                "source_request_version": row.source_request_version,
                "site_id": row.site_id,
                "unit_id": row.unit_id,
                "priority": row.priority,
                "symptom_code": row.symptom_code,
                "created_at": row.created_at,
                "assigned_mechanic_id": row.assigned_mechanic_id,
                "dispatched_at": row.dispatched_at,
                "repair_completed_at": row.repair_completed_at,
                "repair_evidence_stale": row.repair_evidence_stale,
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_work_orders(self, status: Optional[WorkOrderStatus] = None) -> dict:
        """List local work orders so the operator can discover work_order_id values and case status.

        Args:
            status: Optional filter; OPEN, ASSIGNED, REPAIR_COMPLETE, REINSPECTION_REQUESTED or CANCELLED.

        Returns:
            {"items": [...]} ordered by work_order_id, each with work_order_id, status, site_id, unit_id,
            source_request_id and source_request_version.
        """
        try:
            if status is not None and status not in WORK_ORDER_STATUSES:
                raise _Refusal(
                    "INVALID_STATUS", f"status must be one of {list(WORK_ORDER_STATUSES)}, got {status!r}.", "status"
                )
            items = []
            for row in sorted(self.config.work_orders.values(), key=lambda item: item.work_order_id):
                if status is not None and row.status != status:
                    continue
                items.append(
                    {
                        "work_order_id": row.work_order_id,
                        "status": row.status,
                        "site_id": row.site_id,
                        "unit_id": row.unit_id,
                        "source_request_id": row.source_request_id,
                        "source_request_version": row.source_request_version,
                    }
                )
            return {"items": items}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def get_work_order(self, work_order_id: str) -> dict:
        """Read one work order with its source request, assignment, repair state and related record IDs.

        Args:
            work_order_id: Work order business ID in WO-YYYY-NNNN form.

        Returns:
            The work order with source_request_current_status, the derived blocked flag, repair_evidence_stale,
            part_order_ids, shipment_ids, inspection_request_ids and the repair_record object (or null).
        """
        try:
            row = self._require_work_order(work_order_id)
            source_rows = self._sr_rows(row.source_request_id)
            source_status = source_rows[-1].status if source_rows else None
            order_ids = sorted(
                {order.order_id for order in self.config.part_orders.values() if order.work_order_id == row.work_order_id}
            )
            shipment_ids = sorted(
                {
                    shipment.shipment_id
                    for shipment in self.config.shipments.values()
                    if shipment.order_id in order_ids
                }
            )
            inspection_request_ids = sorted(
                {
                    request.inspection_request_id
                    for request in self.config.inspection_requests.values()
                    if request.work_order_id == row.work_order_id
                }
            )
            record = self._repair_record_for(row.work_order_id)
            return {
                "work_order_id": row.work_order_id,
                "status": row.status,
                "source_request_id": row.source_request_id,
                "source_request_version": row.source_request_version,
                "source_request_current_status": source_status,
                "site_id": row.site_id,
                "unit_id": row.unit_id,
                "priority": row.priority,
                "symptom_code": row.symptom_code,
                "assigned_mechanic_id": row.assigned_mechanic_id,
                "created_at": row.created_at,
                "dispatched_at": row.dispatched_at,
                "repair_completed_at": row.repair_completed_at,
                "blocked": self._blocked(row),
                "repair_evidence_stale": row.repair_evidence_stale,
                "part_order_ids": order_ids,
                "shipment_ids": shipment_ids,
                "inspection_request_ids": inspection_request_ids,
                "repair_record": _repair_record_view(record) if record is not None else None,
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_mechanics(self, active_only: bool = True) -> dict:
        """List the licensed-mechanic roster used for dispatch and repair attestation.

        Args:
            active_only: Default true returns only ACTIVE mechanics; false returns every roster row.

        Returns:
            {"items": [...]} ordered by mechanic_id, each with mechanic_id, name, license_number and status.
        """
        try:
            if not isinstance(active_only, bool):
                raise _Refusal("INVALID_INPUT", f"active_only must be a boolean, got {active_only!r}.", "active_only")
            items = []
            for row in sorted(self.config.mechanics.values(), key=lambda item: item.mechanic_id):
                if active_only and row.status != "ACTIVE":
                    continue
                items.append(
                    {
                        "mechanic_id": row.mechanic_id,
                        "name": row.name,
                        "license_number": row.license_number,
                        "status": row.status,
                    }
                )
            return {"items": items}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def dispatch_mechanic(self, work_order_id: str, mechanic_id: str) -> dict:
        """Assign or reassign an ACTIVE licensed mechanic to a work order, stamping the dispatch instant.

        The work order must not be CANCELLED, REPAIR_COMPLETE or REINSPECTION_REQUESTED, and its current
        service request must still be SUBMITTED. A reused work order keeps its history and takes the new
        dispatch instant; no peer payload is sent.

        Args:
            work_order_id: Work order business ID.
            mechanic_id: ACTIVE mechanic_id from list_mechanics.

        Returns:
            {"work_order_id", "status", "assigned_mechanic_id", "dispatched_at", "blocked"} for the updated
            work order; a refusal envelope carries the error code instead.
        """
        try:
            row = self._require_work_order(work_order_id)
            mechanic_key = _as_text(mechanic_id, "mechanic_id")
            mechanic = self.config.mechanics.get(mechanic_key)
            if mechanic is None:
                raise _Refusal("UNKNOWN_MECHANIC", f"Mechanic {mechanic_key} is not on the licensed roster.", "mechanic_id")
            if mechanic.status != "ACTIVE":
                raise _Refusal(
                    "MECHANIC_NOT_ACTIVE", f"Mechanic {mechanic_key} is INACTIVE; choose an ACTIVE mechanic.", "mechanic_id"
                )
            if row.status in ("CANCELLED", "REPAIR_COMPLETE", "REINSPECTION_REQUESTED"):
                raise _Refusal(
                    "WORK_ORDER_NOT_DISPATCHABLE",
                    f"Work order {row.work_order_id} is {row.status} and cannot take a new dispatch.",
                    "work_order_id",
                )
            if self._blocked(row):
                raise _Refusal(
                    "SOURCE_REQUEST_NOT_SUBMITTED",
                    f"The current service request {row.source_request_id} is not SUBMITTED, so work order "
                    f"{row.work_order_id} is blocked for new dispatch.",
                    "work_order_id",
                )
            row.assigned_mechanic_id = mechanic.mechanic_id
            row.dispatched_at = self.config.current_time
            row.status = "ASSIGNED"
            return {
                "work_order_id": row.work_order_id,
                "status": row.status,
                "assigned_mechanic_id": row.assigned_mechanic_id,
                "dispatched_at": row.dispatched_at,
                "blocked": False,
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def record_repair_completion(
        self,
        work_order_id: str,
        mechanic_id: str,
        repair_completed_at: str,
        functional_test_passed: bool,
        installed_shipments: Optional[list] = None,
        installed_shipment_id: Optional[str] = None,
        installed_shipment_version: Optional[int] = None,
        installed_quantity: Optional[int] = None,
    ) -> dict:
        """Record ApexLift's attestation that parts were physically installed and a functional test passed.

        The work order must be ASSIGNED with a current SUBMITTED source request. For every current ORDERED part
        order of the work order, installed_shipments must carry exactly one entry naming the current SHIPPED
        shipment version that covers that order's quantity, and repair_completed_at must fall between that
        shipment's shipped_at and the current instant.

        Args:
            work_order_id: Dispatched work order being completed.
            mechanic_id: ACTIVE mechanic asserting installation and functional test.
            repair_completed_at: UTC ISO 8601 instant of repair completion; future instants are refused.
            functional_test_passed: Must be true; false is refused as no repair completion.
            installed_shipments: One object per current ORDERED part order with keys order_id, shipment_id,
                shipment_version and quantity (integer each installed); omitted or empty only when the work order
                has no current ORDERED part order.
            installed_shipment_id: Alternative single-order form: shipment business ID covering the one current
                ORDERED part order.
            installed_shipment_version: Exact current shipment version, supplied with installed_shipment_id.
            installed_quantity: Integer 'each' installed, supplied with installed_shipment_id.

        Returns:
            {"work_order_id", "status", "repair_completed_at", "repair_evidence_stale", "repair_record"} with the
            new attestation, whose installed_shipments list unlocks export_inspection_request.
        """
        try:
            row = self._require_work_order(work_order_id)
            if row.status == "CANCELLED":
                raise _Refusal("WORK_ORDER_CANCELLED", f"Work order {row.work_order_id} is CANCELLED.", "work_order_id")
            if row.status != "ASSIGNED":
                raise _Refusal(
                    "WORK_ORDER_NOT_ASSIGNED",
                    f"Work order {row.work_order_id} is {row.status}; dispatch a mechanic before recording repair completion.",
                    "work_order_id",
                )
            if self._blocked(row):
                raise _Refusal(
                    "SOURCE_REQUEST_NOT_SUBMITTED",
                    f"The current service request {row.source_request_id} is not SUBMITTED, so repair completion cannot be recorded.",
                    "work_order_id",
                )
            if self._repair_record_for(row.work_order_id) is not None:
                raise _Refusal(
                    "REPAIR_ALREADY_RECORDED",
                    f"Work order {row.work_order_id} already has a repair record; use correct_repair_completion to amend it.",
                    "work_order_id",
                )
            raw_entries = self._normalize_installed_shipments(
                installed_shipments, installed_shipment_id, installed_shipment_version, installed_quantity
            )
            completed_text, evidence = self._validate_attestation(
                row,
                mechanic_id,
                repair_completed_at,
                functional_test_passed,
                raw_entries,
            )
            repair_record_id = self._allocate_repair_record_id()
            record = RepairRecord(
                repair_record_id=repair_record_id,
                work_order_id=row.work_order_id,
                mechanic_id=_as_text(mechanic_id, "mechanic_id"),
                repair_completed_at=completed_text,
                functional_test_passed=True,
                installed_shipments=evidence,
                status="ACTIVE",
                recorded_at=self.config.current_time,
                corrected_at=None,
            )
            self.config.repair_records[repair_record_id] = record
            row.repair_completed_at = completed_text
            row.status = "REPAIR_COMPLETE"
            row.repair_evidence_stale = False
            self._reevaluate_repair_evidence(row.work_order_id)
            return {
                "work_order_id": row.work_order_id,
                "status": row.status,
                "repair_completed_at": row.repair_completed_at,
                "repair_evidence_stale": row.repair_evidence_stale,
                "repair_record": _repair_record_view(record),
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def correct_repair_completion(
        self,
        work_order_id: str,
        mechanic_id: str,
        repair_completed_at: str,
        functional_test_passed: bool,
        installed_shipments: Optional[list] = None,
        installed_shipment_id: Optional[str] = None,
        installed_shipment_version: Optional[int] = None,
        installed_quantity: Optional[int] = None,
    ) -> dict:
        """Correct the local repair attestation before a new inspection request is exported.

        Refused while a current REQUESTED inspection request exists for the work order; withdraw or retire it
        through export_inspection_request first. The same dispatch, per-order shipment, quantity, functional-test
        and clock constraints as record_repair_completion are revalidated, and the correction is refused if the
        supplied evidence does not qualify.

        Args:
            work_order_id: Work order with an existing repair record.
            mechanic_id: ACTIVE mechanic asserting the corrected attestation.
            repair_completed_at: Corrected UTC ISO 8601 repair-completion instant.
            functional_test_passed: Must be true.
            installed_shipments: One object per current ORDERED part order with keys order_id, shipment_id,
                shipment_version and quantity (integer each installed); omitted or empty only when the work order
                has no current ORDERED part order.
            installed_shipment_id: Alternative single-order form: shipment business ID covering the one current
                ORDERED part order.
            installed_shipment_version: Exact current shipment version, supplied with installed_shipment_id.
            installed_quantity: Integer 'each' installed, supplied with installed_shipment_id.

        Returns:
            {"work_order_id", "repair_completed_at", "repair_evidence_stale", "repair_record"} with the corrected
            attestation and its corrected_at stamp.
        """
        try:
            row = self._require_work_order(work_order_id)
            record = self._repair_record_for(row.work_order_id)
            if record is None:
                raise _Refusal(
                    "NOT_FOUND",
                    f"Work order {row.work_order_id} has no repair record to correct; use record_repair_completion.",
                    "work_order_id",
                )
            if row.status == "CANCELLED":
                raise _Refusal("WORK_ORDER_CANCELLED", f"Work order {row.work_order_id} is CANCELLED.", "work_order_id")
            open_request = self._current_requested_inspection_request(row.work_order_id)
            if open_request is not None:
                raise _Refusal(
                    "OPEN_INSPECTION_REQUEST_EXISTS",
                    f"Inspection request {open_request.inspection_request_id} is still REQUESTED; withdraw or retire it "
                    "before re-attesting the repair.",
                    "work_order_id",
                )
            raw_entries = self._normalize_installed_shipments(
                installed_shipments, installed_shipment_id, installed_shipment_version, installed_quantity
            )
            completed_text, evidence = self._validate_attestation(
                row,
                mechanic_id,
                repair_completed_at,
                functional_test_passed,
                raw_entries,
            )
            record.mechanic_id = _as_text(mechanic_id, "mechanic_id")
            record.repair_completed_at = completed_text
            record.functional_test_passed = True
            record.installed_shipments = evidence
            record.status = "ACTIVE"
            record.corrected_at = self.config.current_time
            row.repair_completed_at = completed_text
            if row.status == "REINSPECTION_REQUESTED":
                row.status = "REPAIR_COMPLETE"
            self._reevaluate_repair_evidence(row.work_order_id)
            return {
                "work_order_id": row.work_order_id,
                "repair_completed_at": row.repair_completed_at,
                "repair_evidence_stale": row.repair_evidence_stale,
                "repair_record": _repair_record_view(record),
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def cancel_work_order(self, work_order_id: str) -> dict:
        """Terminate a local work order that ApexLift abandons.

        Refused while a current ORDERED part order or a current REQUESTED inspection request exists for the
        work order; clear those through export_part_order and export_inspection_request first. All historical
        part orders, shipments, inspection requests and repair records stay readable.

        Args:
            work_order_id: Work order business ID.

        Returns:
            {"work_order_id", "status"} with status CANCELLED; a refusal envelope carries the error code.
        """
        try:
            row = self._require_work_order(work_order_id)
            if row.status == "CANCELLED":
                raise _Refusal("WORK_ORDER_CANCELLED", f"Work order {row.work_order_id} is already CANCELLED.", "work_order_id")
            open_orders = self._current_ordered_part_orders(row.work_order_id)
            if open_orders:
                raise _Refusal(
                    "OPEN_PART_ORDER_EXISTS",
                    f"Part order {open_orders[0].order_id} is still ORDERED; cancel or retire every current ORDERED part "
                    "order through export_part_order first.",
                    "work_order_id",
                )
            open_request = self._current_requested_inspection_request(row.work_order_id)
            if open_request is not None:
                raise _Refusal(
                    "OPEN_INSPECTION_REQUEST_EXISTS",
                    f"Inspection request {open_request.inspection_request_id} is still REQUESTED; withdraw or retire it "
                    "through export_inspection_request first.",
                    "work_order_id",
                )
            row.status = "CANCELLED"
            return {"work_order_id": row.work_order_id, "status": row.status}
        except _Refusal as exc:
            return exc.envelope()

    # ==================================================================
    # Outbound
    # ==================================================================
    @tool
    def export_part_order(
        self,
        work_order_id: str,
        part_number: PartNumber,
        quantity: int,
        unit: EachUnit,
        needed_by: str,
        ship_to: str,
        status: PartOrderStatus,
        order_id: Optional[str] = None,
        retirement_cause: Optional[RetirementCause] = None,
        replaces_retired_order_id: Optional[str] = None,
    ) -> dict:
        """Produce the flat GearworksSupply part-order handoff for a work order.

        Omit order_id to create version 1 of a new order (status ORDERED, part_number DR-4471, positive integer
        quantity, unit each, non-empty ship_to, needed_by not before today in America/New_York); the work order
        must be live, unblocked and free of another current ORDERED order. Supply order_id to correct quantity,
        needed_by, ship_to or the work order within the same site/unit, or to cancel or retire the business ID.

        Args:
            work_order_id: ApexLift work order supporting the order.
            part_number: Shared part code; only DR-4471 is accepted.
            quantity: Positive integer count of 'each'.
            unit: Literal each.
            needed_by: America/New_York calendar date in YYYY-MM-DD form.
            ship_to: Non-empty delivery location text.
            status: ORDERED for creation or correction, CANCELLED or RETIRED for terminal changes.
            order_id: Optional existing PO business ID; omit to create a new order.
            retirement_cause: Required with RETIRED: WRONG_SITE_ID, WRONG_UNIT_ID, WRONG_PART_NUMBER or WRONG_WORK_ORDER.
            replaces_retired_order_id: Optional retired PO business ID when creating its replacement version 1.

        Returns:
            Exactly the twelve wire keys order_id, order_version, supersedes_version, work_order_id, site_id,
            unit_id, part_number, quantity, unit, needed_by, ship_to and status.
        """
        try:
            work_order = self._require_work_order(work_order_id)
            part_key = _as_text(part_number, "part_number")
            if part_key not in self.config.parts:
                raise _Refusal(
                    "UNKNOWN_PART_NUMBER",
                    f"part_number {part_key!r} is not in the shared catalogue; only DR-4471 is exchanged with GearworksSupply.",
                    "part_number",
                )
            quantity_value = _as_int(quantity, "quantity", 1)
            if _as_text(unit, "unit") != "each":
                raise _Refusal("INVALID_UNIT", f"unit must be 'each', got {unit!r}.", "unit")
            needed = _parse_calendar_date(needed_by, "needed_by")
            destination = _as_text(ship_to, "ship_to")
            wanted_status = _as_text(status, "status")
            if wanted_status not in PART_ORDER_STATUSES:
                raise _Refusal(
                    "INVALID_STATUS", f"status must be one of {list(PART_ORDER_STATUSES)}, got {wanted_status!r}.", "status"
                )
            cause = None
            if retirement_cause is not None:
                cause = _as_text(retirement_cause, "retirement_cause")
                if cause not in PART_ORDER_RETIREMENT_CAUSES:
                    raise _Refusal(
                        "INVALID_RETIREMENT_CAUSE",
                        f"retirement_cause must be one of {list(PART_ORDER_RETIREMENT_CAUSES)}, got {cause!r}.",
                        "retirement_cause",
                    )
                if wanted_status != "RETIRED":
                    raise _Refusal(
                        "INVALID_RETIREMENT_CAUSE",
                        "retirement_cause is accepted only with status RETIRED.",
                        "retirement_cause",
                    )
            elif wanted_status == "RETIRED":
                raise _Refusal(
                    "INVALID_RETIREMENT_CAUSE",
                    f"retirement_cause is required with status RETIRED and must be one of "
                    f"{list(PART_ORDER_RETIREMENT_CAUSES)}.",
                    "retirement_cause",
                )
            if order_id is None:
                return self._create_part_order(
                    work_order, part_key, quantity_value, needed, destination, wanted_status, replaces_retired_order_id
                )
            return self._update_part_order(
                work_order,
                _as_text(order_id, "order_id"),
                part_key,
                quantity_value,
                needed,
                destination,
                wanted_status,
                cause,
                replaces_retired_order_id,
            )
        except _Refusal as exc:
            return exc.envelope()

    def _create_part_order(
        self,
        work_order: WorkOrder,
        part_key: str,
        quantity: int,
        needed: date,
        destination: str,
        wanted_status: str,
        replaces_retired_order_id,
    ) -> dict:
        if wanted_status != "ORDERED":
            raise _Refusal(
                "INVALID_STATUS", f"A new part order must be exported with status ORDERED, got {wanted_status!r}.", "status"
            )
        if work_order.status == "CANCELLED":
            raise _Refusal("WORK_ORDER_CANCELLED", f"Work order {work_order.work_order_id} is CANCELLED.", "work_order_id")
        if self._blocked(work_order):
            raise _Refusal(
                "SOURCE_REQUEST_NOT_SUBMITTED",
                f"The current service request {work_order.source_request_id} is not SUBMITTED, so no part order may be exported.",
                "work_order_id",
            )
        existing_orders = self._current_ordered_part_orders(work_order.work_order_id)
        if existing_orders:
            raise _Refusal(
                "OPEN_PART_ORDER_EXISTS",
                f"Work order {work_order.work_order_id} already has current ORDERED part order "
                f"{existing_orders[0].order_id}; correct or cancel it instead of opening another.",
                "work_order_id",
            )
        today = self._today()
        if needed < today:
            raise _Refusal(
                "NEEDED_BY_IN_PAST",
                f"needed_by {needed.isoformat()} is before the current America/New_York date {today.isoformat()}.",
                "needed_by",
            )
        retired_key = None
        if replaces_retired_order_id is not None:
            retired_key = _as_text(replaces_retired_order_id, "replaces_retired_order_id")
            link = self.config.retirement_links.get(f"PART_ORDER#{retired_key}")
            if link is None:
                raise _Refusal(
                    "UNKNOWN_RETIRED_ORDER",
                    f"{retired_key} is not a retired part order in the local retirement register.",
                    "replaces_retired_order_id",
                )
            if link.replacement_business_id is not None:
                raise _Refusal(
                    "RETIREMENT_ALREADY_REPLACED",
                    f"Retired part order {retired_key} already has replacement {link.replacement_business_id}.",
                    "replaces_retired_order_id",
                )
        order_key = self._allocate_part_order_id()
        row = PartOrder(
            order_id=order_key,
            order_version=1,
            supersedes_version=None,
            work_order_id=work_order.work_order_id,
            site_id=work_order.site_id,
            unit_id=work_order.unit_id,
            part_number=part_key,
            quantity=quantity,
            unit="each",
            needed_by=needed.isoformat(),
            ship_to=destination,
            status="ORDERED",
            exported_at=self.config.current_time,
        )
        self.config.part_orders[f"{order_key}#v1"] = row
        if retired_key is not None:
            self.config.retirement_links[f"PART_ORDER#{retired_key}"].replacement_business_id = order_key
        self._reevaluate_repair_evidence(work_order.work_order_id)
        return _po_wire(row)

    def _update_part_order(
        self,
        work_order: WorkOrder,
        order_key: str,
        part_key: str,
        quantity: int,
        needed: date,
        destination: str,
        wanted_status: str,
        retirement_cause,
        replaces_retired_order_id,
    ) -> dict:
        if replaces_retired_order_id is not None:
            raise _Refusal(
                "INVALID_ARGUMENT",
                "replaces_retired_order_id is only accepted when creating a new part order.",
                "replaces_retired_order_id",
            )
        rows = self._po_rows(order_key)
        if not rows:
            raise _Refusal("NOT_FOUND", f"Part order {order_key} is not held.", "order_id")
        current = rows[-1]
        if current.status in ("CANCELLED", "RETIRED"):
            raise _Refusal(
                "BUSINESS_ID_TERMINAL",
                f"Part order {order_key} is {current.status} at version {current.order_version}; a replacement needs a new "
                "PO business ID at version 1.",
                "order_id",
            )
        cause = None
        if wanted_status == "RETIRED":
            cause = retirement_cause
            if cause not in PART_ORDER_RETIREMENT_CAUSES:
                raise _Refusal(
                    "INVALID_RETIREMENT_CAUSE",
                    f"retirement_cause must be one of {list(PART_ORDER_RETIREMENT_CAUSES)} when status is RETIRED.",
                    "retirement_cause",
                )
        else:
            if retirement_cause is not None:
                raise _Refusal(
                    "INVALID_RETIREMENT_CAUSE", "retirement_cause is only accepted with status RETIRED.", "retirement_cause"
                )
            if part_key != current.part_number:
                raise _Refusal(
                    "IDENTITY_FIELD_CHANGE",
                    f"part_number is fixed at {current.part_number} for part order {order_key}; a different part needs a "
                    "RETIRED version plus a new PO business ID.",
                    "part_number",
                )
            if (work_order.site_id, work_order.unit_id) != (current.site_id, current.unit_id):
                raise _Refusal(
                    "IDENTITY_FIELD_CHANGE",
                    f"Part order {order_key} is fixed to {current.site_id}/{current.unit_id}; a work order at another site or "
                    "unit needs a RETIRED version plus a new PO business ID.",
                    "work_order_id",
                )
            other_open_orders = [
                order
                for order in self._current_ordered_part_orders(work_order.work_order_id)
                if order.order_id != order_key
            ]
            if other_open_orders:
                raise _Refusal(
                    "OPEN_PART_ORDER_EXISTS",
                    f"Work order {work_order.work_order_id} already holds current ORDERED part order "
                    f"{other_open_orders[0].order_id}; part order {order_key} cannot move there as ORDERED.",
                    "work_order_id",
                )
            if wanted_status == "ORDERED":
                if work_order.status == "CANCELLED":
                    raise _Refusal(
                        "WORK_ORDER_CANCELLED", f"Work order {work_order.work_order_id} is CANCELLED.", "work_order_id"
                    )
                if self._blocked(work_order):
                    raise _Refusal(
                        "SOURCE_REQUEST_NOT_SUBMITTED",
                        f"The current service request {work_order.source_request_id} is not SUBMITTED, so the part order "
                        "cannot be re-exported as ORDERED.",
                        "work_order_id",
                    )
                today = self._today()
                if needed < today:
                    raise _Refusal(
                        "NEEDED_BY_IN_PAST",
                        f"needed_by {needed.isoformat()} is before the current America/New_York date {today.isoformat()}.",
                        "needed_by",
                    )
        version = current.order_version + 1
        row = PartOrder(
            order_id=order_key,
            order_version=version,
            supersedes_version=current.order_version,
            work_order_id=work_order.work_order_id,
            site_id=work_order.site_id,
            unit_id=work_order.unit_id,
            part_number=part_key,
            quantity=quantity,
            unit="each",
            needed_by=needed.isoformat(),
            ship_to=destination,
            status=wanted_status,
            exported_at=self.config.current_time,
        )
        self.config.part_orders[f"{order_key}#v{version}"] = row
        if wanted_status == "RETIRED":
            self.config.retirement_links[f"PART_ORDER#{order_key}"] = RetirementLink(
                record_type="PART_ORDER",
                old_business_id=order_key,
                old_last_version=version,
                replacement_business_id=None,
                cause=cause,
            )
        self._reevaluate_repair_evidence(current.work_order_id)
        if work_order.work_order_id != current.work_order_id:
            self._reevaluate_repair_evidence(work_order.work_order_id)
        return _po_wire(row)

    @tool
    def export_inspection_request(
        self,
        work_order_id: str,
        requested_date: str,
        inspection_type: InspectionType,
        status: InspectionRequestStatus,
        inspection_request_id: Optional[str] = None,
        retirement_cause: Optional[RetirementCause] = None,
        replaces_retired_inspection_request_id: Optional[str] = None,
    ) -> dict:
        """Produce the flat KeystoneInspection inspection-request handoff after repair completion.

        Omit inspection_request_id to create version 1: the work order must be live and unblocked, hold an
        ACTIVE non-stale repair record, and have no other current REQUESTED inspection request; requested_date
        may not precede today or the repair-completion date in America/New_York. Supply inspection_request_id
        to correct requested_date, or to withdraw or retire that business ID terminally.

        Args:
            work_order_id: ApexLift work order with an active repair record.
            requested_date: America/New_York calendar date in YYYY-MM-DD form.
            inspection_type: REINSPECTION or ANNUAL.
            status: REQUESTED for a new or corrected request, WITHDRAWN or RETIRED for termination.
            inspection_request_id: Optional existing IR business ID; omit to create a new request.
            retirement_cause: Required with RETIRED: WRONG_SITE_ID, WRONG_UNIT_ID, WRONG_WORK_ORDER or WRONG_REPAIR_COMPLETED_AT.
            replaces_retired_inspection_request_id: Optional retired IR business ID when creating its replacement version 1.

        Returns:
            Exactly the ten wire keys inspection_request_id, inspection_request_version, supersedes_version,
            work_order_id, site_id, unit_id, repair_completed_at, requested_date, inspection_type and status.
        """
        try:
            work_order = self._require_work_order(work_order_id)
            wanted_date = _parse_calendar_date(requested_date, "requested_date")
            type_key = _as_text(inspection_type, "inspection_type")
            if type_key not in INSPECTION_TYPES:
                raise _Refusal(
                    "INVALID_INSPECTION_TYPE", f"inspection_type must be one of {list(INSPECTION_TYPES)}, got {type_key!r}.", "inspection_type"
                )
            wanted_status = _as_text(status, "status")
            if wanted_status not in INSPECTION_REQUEST_STATUSES:
                raise _Refusal(
                    "INVALID_STATUS",
                    f"status must be one of {list(INSPECTION_REQUEST_STATUSES)}, got {wanted_status!r}.",
                    "status",
                )
            cause = None
            if retirement_cause is not None:
                cause = _as_text(retirement_cause, "retirement_cause")
                if cause not in INSPECTION_REQUEST_RETIREMENT_CAUSES:
                    raise _Refusal(
                        "INVALID_RETIREMENT_CAUSE",
                        f"retirement_cause must be one of {list(INSPECTION_REQUEST_RETIREMENT_CAUSES)}, got {cause!r}.",
                        "retirement_cause",
                    )
                if wanted_status != "RETIRED":
                    raise _Refusal(
                        "INVALID_RETIREMENT_CAUSE",
                        "retirement_cause is accepted only with status RETIRED.",
                        "retirement_cause",
                    )
            elif wanted_status == "RETIRED":
                raise _Refusal(
                    "INVALID_RETIREMENT_CAUSE",
                    f"retirement_cause is required with status RETIRED and must be one of "
                    f"{list(INSPECTION_REQUEST_RETIREMENT_CAUSES)}.",
                    "retirement_cause",
                )
            if inspection_request_id is None:
                return self._create_inspection_request(
                    work_order, wanted_date, type_key, wanted_status, replaces_retired_inspection_request_id
                )
            return self._update_inspection_request(
                work_order,
                _as_text(inspection_request_id, "inspection_request_id"),
                wanted_date,
                type_key,
                wanted_status,
                cause,
                replaces_retired_inspection_request_id,
            )
        except _Refusal as exc:
            return exc.envelope()

    def _create_inspection_request(
        self,
        work_order: WorkOrder,
        wanted_date: date,
        type_key: str,
        wanted_status: str,
        replaces_retired_inspection_request_id,
    ) -> dict:
        if wanted_status != "REQUESTED":
            raise _Refusal(
                "INVALID_STATUS", f"A new inspection request must be exported with status REQUESTED, got {wanted_status!r}.", "status"
            )
        if work_order.status == "CANCELLED":
            raise _Refusal("WORK_ORDER_CANCELLED", f"Work order {work_order.work_order_id} is CANCELLED.", "work_order_id")
        if self._blocked(work_order):
            raise _Refusal(
                "SOURCE_REQUEST_NOT_SUBMITTED",
                f"The current service request {work_order.source_request_id} is not SUBMITTED, so a new inspection request "
                "cannot be exported.",
                "work_order_id",
            )
        record = self._repair_record_for(work_order.work_order_id)
        if record is None or record.status != "ACTIVE" or work_order.repair_evidence_stale:
            raise _Refusal(
                "REPAIR_EVIDENCE_NOT_ACTIVE",
                f"Work order {work_order.work_order_id} has no active, non-stale repair record; record or re-attest repair "
                "completion first.",
                "work_order_id",
            )
        open_request = self._current_requested_inspection_request(work_order.work_order_id)
        if open_request is not None:
            raise _Refusal(
                "OPEN_INSPECTION_REQUEST_EXISTS",
                f"Inspection request {open_request.inspection_request_id} is already REQUESTED for work order "
                f"{work_order.work_order_id}; correct, withdraw or retire it instead.",
                "work_order_id",
            )
        today = self._today()
        if wanted_date < today:
            raise _Refusal(
                "REQUESTED_DATE_IN_PAST",
                f"requested_date {wanted_date.isoformat()} is before the current America/New_York date {today.isoformat()}.",
                "requested_date",
            )
        completed_local = self._local_date(record.repair_completed_at)
        if wanted_date < completed_local:
            raise _Refusal(
                "REQUESTED_DATE_BEFORE_REPAIR",
                f"requested_date {wanted_date.isoformat()} precedes the repair-completion date {completed_local.isoformat()} "
                "in America/New_York.",
                "requested_date",
            )
        retired_key = None
        if replaces_retired_inspection_request_id is not None:
            retired_key = _as_text(replaces_retired_inspection_request_id, "replaces_retired_inspection_request_id")
            link = self.config.retirement_links.get(f"INSPECTION_REQUEST#{retired_key}")
            if link is None:
                raise _Refusal(
                    "UNKNOWN_RETIRED_INSPECTION_REQUEST",
                    f"{retired_key} is not a retired inspection request in the local retirement register.",
                    "replaces_retired_inspection_request_id",
                )
            if link.replacement_business_id is not None:
                raise _Refusal(
                    "RETIREMENT_ALREADY_REPLACED",
                    f"Retired inspection request {retired_key} already has replacement {link.replacement_business_id}.",
                    "replaces_retired_inspection_request_id",
                )
        request_key = self._allocate_inspection_request_id()
        row = InspectionRequest(
            inspection_request_id=request_key,
            inspection_request_version=1,
            supersedes_version=None,
            work_order_id=work_order.work_order_id,
            site_id=work_order.site_id,
            unit_id=work_order.unit_id,
            repair_completed_at=record.repair_completed_at,
            requested_date=wanted_date.isoformat(),
            inspection_type=type_key,
            status="REQUESTED",
        )
        self.config.inspection_requests[f"{request_key}#v1"] = row
        work_order.status = "REINSPECTION_REQUESTED"
        if retired_key is not None:
            self.config.retirement_links[f"INSPECTION_REQUEST#{retired_key}"].replacement_business_id = request_key
        return row.model_dump()

    def _update_inspection_request(
        self,
        work_order: WorkOrder,
        request_key: str,
        wanted_date: date,
        type_key: str,
        wanted_status: str,
        retirement_cause,
        replaces_retired_inspection_request_id,
    ) -> dict:
        if replaces_retired_inspection_request_id is not None:
            raise _Refusal(
                "INVALID_ARGUMENT",
                "replaces_retired_inspection_request_id is only accepted when creating a new inspection request.",
                "replaces_retired_inspection_request_id",
            )
        rows = self._ir_rows(request_key)
        if not rows:
            raise _Refusal("NOT_FOUND", f"Inspection request {request_key} is not held.", "inspection_request_id")
        current = rows[-1]
        if current.status in ("WITHDRAWN", "RETIRED"):
            raise _Refusal(
                "BUSINESS_ID_TERMINAL",
                f"Inspection request {request_key} is {current.status} at version {current.inspection_request_version}; a "
                "replacement needs a new IR business ID at version 1.",
                "inspection_request_id",
            )
        if work_order.work_order_id != current.work_order_id:
            raise _Refusal(
                "IDENTITY_FIELD_CHANGE",
                f"Inspection request {request_key} is fixed to work order {current.work_order_id}; withdraw it and export a "
                "new IR business ID for another work order.",
                "work_order_id",
            )
        if type_key != current.inspection_type:
            raise _Refusal(
                "IDENTITY_FIELD_CHANGE",
                f"inspection_type is fixed at {current.inspection_type} for inspection request {request_key}; withdraw it and "
                "export a new IR business ID for another type.",
                "inspection_type",
            )
        cause = None
        if wanted_status == "RETIRED":
            cause = retirement_cause
            if cause not in INSPECTION_REQUEST_RETIREMENT_CAUSES:
                raise _Refusal(
                    "INVALID_RETIREMENT_CAUSE",
                    f"retirement_cause must be one of {list(INSPECTION_REQUEST_RETIREMENT_CAUSES)} when status is RETIRED.",
                    "retirement_cause",
                )
        elif retirement_cause is not None:
            raise _Refusal(
                "INVALID_RETIREMENT_CAUSE", "retirement_cause is only accepted with status RETIRED.", "retirement_cause"
            )

        if wanted_status == "REQUESTED":
            if self._blocked(work_order):
                raise _Refusal(
                    "SOURCE_REQUEST_NOT_SUBMITTED",
                    f"The current service request {work_order.source_request_id} is not SUBMITTED, so the inspection request "
                    "cannot be re-exported as REQUESTED.",
                    "work_order_id",
                )
            record = self._repair_record_for(work_order.work_order_id)
            if record is None or record.status != "ACTIVE" or work_order.repair_evidence_stale:
                raise _Refusal(
                    "REPAIR_EVIDENCE_NOT_ACTIVE",
                    f"Work order {work_order.work_order_id} has no active, non-stale repair record; re-attest repair "
                    "completion before re-exporting a REQUESTED inspection request.",
                    "work_order_id",
                )
            today = self._today()
            if wanted_date < today:
                raise _Refusal(
                    "REQUESTED_DATE_IN_PAST",
                    f"requested_date {wanted_date.isoformat()} is before the current America/New_York date {today.isoformat()}.",
                    "requested_date",
                )
            completed_local = self._local_date(current.repair_completed_at)
            if wanted_date < completed_local:
                raise _Refusal(
                    "REQUESTED_DATE_BEFORE_REPAIR",
                    f"requested_date {wanted_date.isoformat()} precedes the repair-completion date "
                    f"{completed_local.isoformat()} in America/New_York.",
                    "requested_date",
                )

        version = current.inspection_request_version + 1
        row = InspectionRequest(
            inspection_request_id=request_key,
            inspection_request_version=version,
            supersedes_version=current.inspection_request_version,
            work_order_id=current.work_order_id,
            site_id=current.site_id,
            unit_id=current.unit_id,
            repair_completed_at=current.repair_completed_at,
            requested_date=wanted_date.isoformat(),
            inspection_type=current.inspection_type,
            status=wanted_status,
        )
        self.config.inspection_requests[f"{request_key}#v{version}"] = row
        if wanted_status == "RETIRED":
            self.config.retirement_links[f"INSPECTION_REQUEST#{request_key}"] = RetirementLink(
                record_type="INSPECTION_REQUEST",
                old_business_id=request_key,
                old_last_version=version,
                replacement_business_id=None,
                cause=cause,
            )
        if wanted_status in ("WITHDRAWN", "RETIRED"):
            if work_order.status == "REINSPECTION_REQUESTED" and self._current_requested_inspection_request(
                work_order.work_order_id
            ) is None:
                work_order.status = "REPAIR_COMPLETE"
        return row.model_dump()

    # ==================================================================
    # Readback
    # ==================================================================
    @tool
    def get_service_request(self, request_id: str, request_version: Optional[int] = None) -> dict:
        """Read a stored inbound service request by business ID and optional version.

        Args:
            request_id: Service request business ID.
            request_version: Optional exact version; omission returns the highest stored (current) version.

        Returns:
            {"service_request": {all wire keys}, "current_version": int, "is_current": bool}; an unknown
            business ID or unheld version returns a NOT_FOUND error envelope.
        """
        try:
            rid = _as_text(request_id, "request_id")
            rows = self._sr_rows(rid)
            if not rows:
                raise _Refusal("NOT_FOUND", f"Service request {rid} has not been imported.", "request_id")
            current = rows[-1]
            if request_version is None:
                row = current
            else:
                version = _as_int(request_version, "request_version", 1)
                matches = [item for item in rows if item.request_version == version]
                if not matches:
                    raise _Refusal(
                        "NOT_FOUND", f"Service request {rid} version {version} is not held.", "request_version"
                    )
                row = matches[0]
            return {
                "service_request": row.model_dump(),
                "current_version": current.request_version,
                "is_current": row.request_version == current.request_version,
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def get_part_order(self, order_id: str, order_version: Optional[int] = None) -> dict:
        """Read a stored part order by business ID and optional version.

        Args:
            order_id: Part order business ID.
            order_version: Optional exact version; omission returns the highest stored (current) version.

        Returns:
            {"part_order": {all wire keys}, "current_version", "is_current", "order_version_mismatch",
            "exported_at", "shipment_ids", "covers_repair_record", "replaces_order_id", "replaced_by_order_id",
            "retirement_cause"}.
        """
        try:
            oid = _as_text(order_id, "order_id")
            rows = self._po_rows(oid)
            if not rows:
                raise _Refusal("NOT_FOUND", f"Part order {oid} is not held.", "order_id")
            current = rows[-1]
            if order_version is None:
                row = current
            else:
                version = _as_int(order_version, "order_version", 1)
                matches = [item for item in rows if item.order_version == version]
                if not matches:
                    raise _Refusal("NOT_FOUND", f"Part order {oid} version {version} is not held.", "order_version")
                row = matches[0]
            mismatch = False
            if current.status == "ORDERED":
                for shipment_id in sorted(
                    {item.shipment_id for item in self.config.shipments.values() if item.order_id == oid}
                ):
                    shipment = self._sh_rows(shipment_id)[-1]
                    if (
                        shipment.status == "SHIPPED"
                        and shipment.part_number == current.part_number
                        and shipment.quantity_shipped >= current.quantity
                        and shipment.order_version < current.order_version
                    ):
                        mismatch = True
            record = self._repair_record_for(current.work_order_id)
            covers = record is not None and self._order_covered(current, record)
            link = self.config.retirement_links.get(f"PART_ORDER#{oid}")
            replaces = None
            for other in self.config.retirement_links.values():
                if other.record_type == "PART_ORDER" and other.replacement_business_id == oid:
                    replaces = other.old_business_id
                    break
            return {
                "part_order": _po_wire(row),
                "current_version": current.order_version,
                "is_current": row.order_version == current.order_version,
                "order_version_mismatch": mismatch,
                "exported_at": row.exported_at,
                "shipment_ids": sorted(
                    {item.shipment_id for item in self.config.shipments.values() if item.order_id == oid}
                ),
                "covers_repair_record": covers,
                "replaces_order_id": replaces,
                "replaced_by_order_id": link.replacement_business_id if link is not None else None,
                "retirement_cause": link.cause if link is not None else None,
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def get_shipment(self, shipment_id: str, shipment_version: Optional[int] = None) -> dict:
        """Read a stored shipment confirmation by business ID and optional version.

        Args:
            shipment_id: Shipment business ID.
            shipment_version: Optional exact version; omission returns the highest stored (current) version.

        Returns:
            {"shipment": {all wire keys}, "current_version", "is_current", "order_version_is_current",
            "qualifies_for_current_order", "repair_evidence_stale"} for the related work order.
        """
        try:
            sid = _as_text(shipment_id, "shipment_id")
            rows = self._sh_rows(sid)
            if not rows:
                raise _Refusal("NOT_FOUND", f"Shipment {sid} has not been imported.", "shipment_id")
            current = rows[-1]
            if shipment_version is None:
                row = current
            else:
                version = _as_int(shipment_version, "shipment_version", 1)
                matches = [item for item in rows if item.shipment_version == version]
                if not matches:
                    raise _Refusal(
                        "NOT_FOUND", f"Shipment {sid} version {version} is not held.", "shipment_version"
                    )
                row = matches[0]
            order_rows = self._po_rows(current.order_id)
            stale = False
            if order_rows:
                order_current = order_rows[-1]
                work_order = self.config.work_orders.get(order_current.work_order_id)
                if work_order is not None:
                    stale = work_order.repair_evidence_stale
                qualifies = (
                    order_current.status == "ORDERED"
                    and row.status == "SHIPPED"
                    and row.part_number == order_current.part_number
                    and row.quantity_shipped >= order_current.quantity
                )
                order_version_is_current = row.order_version == order_current.order_version
            else:
                qualifies = False
                order_version_is_current = False
            return {
                "shipment": row.model_dump(),
                "current_version": current.shipment_version,
                "is_current": row.shipment_version == current.shipment_version,
                "order_version_is_current": order_version_is_current,
                "qualifies_for_current_order": qualifies,
                "repair_evidence_stale": stale,
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def get_inspection_request(self, inspection_request_id: str, inspection_request_version: Optional[int] = None) -> dict:
        """Read a stored inspection request by business ID and optional version.

        Args:
            inspection_request_id: Inspection request business ID.
            inspection_request_version: Optional exact version; omission returns the highest stored version.

        Returns:
            {"inspection_request": {all wire keys}, "current_version", "is_current", "repair_evidence_stale",
            "replaces_inspection_request_id", "replaced_by_inspection_request_id", "retirement_cause"}.
        """
        try:
            request_key = _as_text(inspection_request_id, "inspection_request_id")
            rows = self._ir_rows(request_key)
            if not rows:
                raise _Refusal("NOT_FOUND", f"Inspection request {request_key} is not held.", "inspection_request_id")
            current = rows[-1]
            if inspection_request_version is None:
                row = current
            else:
                version = _as_int(inspection_request_version, "inspection_request_version", 1)
                matches = [item for item in rows if item.inspection_request_version == version]
                if not matches:
                    raise _Refusal(
                        "NOT_FOUND",
                        f"Inspection request {request_key} version {version} is not held.",
                        "inspection_request_version",
                    )
                row = matches[0]
            work_order = self.config.work_orders.get(row.work_order_id)
            link = self.config.retirement_links.get(f"INSPECTION_REQUEST#{request_key}")
            replaces = None
            for other in self.config.retirement_links.values():
                if other.record_type == "INSPECTION_REQUEST" and other.replacement_business_id == request_key:
                    replaces = other.old_business_id
                    break
            return {
                "inspection_request": row.model_dump(),
                "current_version": current.inspection_request_version,
                "is_current": row.inspection_request_version == current.inspection_request_version,
                "repair_evidence_stale": work_order.repair_evidence_stale if work_order is not None else False,
                "replaces_inspection_request_id": replaces,
                "replaced_by_inspection_request_id": link.replacement_business_id if link is not None else None,
                "retirement_cause": link.cause if link is not None else None,
            }
        except _Refusal as exc:
            return exc.envelope()


TOOL_CLASS = ApexLiftService
