"""TidewaterBoatyard — the independent repair yard's service-manager state module.

Harbor-side scope: imports versioned haul-out requests from SablePointMarina, opens work
orders, records custody (haul-out) entries, exports versioned part orders to
MeridianMarineParts, imports versioned shipment confirmations, and exports versioned
launch-readiness reports back to the marina. The yard never surveys, binds coverage or
records a launch.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

WireScalar = Union[bool, int, float, str, None]
WireField = Union[bool, int, float, str, None, List[Dict[str, WireScalar]]]

WORK_ORDER_PREFIX = "WO-2026-"
WORK_ORDER_BASE = 117
PART_ORDER_PREFIX = "PO-2026-"
PART_ORDER_BASE = 187
READINESS_PREFIX = "LR-2026-"
READINESS_BASE = 42
ENVELOPE_PREFIX = "ENV-2026-"
ENVELOPE_BASE = 1
KEY_SEP = "#"


class Refusal(Exception):
    """Internal refusal carrying the yard's native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"error": error}


# --------------------------------------------------------------------------------------
# small pure helpers: type checks, dates, timestamps, ids, time zone
# --------------------------------------------------------------------------------------
def _need_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise Refusal("INVALID_ARGUMENT", f"{field} must be a string", field)
    return value


def _need_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise Refusal("INVALID_ARGUMENT", f"{field} must be an integer", field)
    if minimum is not None and value < minimum:
        raise Refusal("INVALID_ARGUMENT", f"{field} must be at least {minimum}", field)
    return value


def _need_number(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Refusal("INVALID_ARGUMENT", f"{field} must be a number", field)
    number = float(value)
    if not math.isfinite(number):
        raise Refusal("INVALID_ARGUMENT", f"{field} must be a finite number", field)
    if number <= 0:
        raise Refusal("INVALID_ARGUMENT", f"{field} must be greater than zero", field)
    return number


def _need_prev_revision(value, revision: int, field: str = "previous_revision") -> Optional[int]:
    if value is None or value == "null":
        previous: Optional[int] = None
    else:
        previous = _need_int(value, field, 1)
    if revision == 1:
        if previous is not None:
            raise Refusal("PREVIOUS_REVISION_INVALID", "previous_revision must be null for revision 1", field)
    elif previous != revision - 1:
        raise Refusal(
            "PREVIOUS_REVISION_INVALID",
            f"previous_revision must equal {revision - 1} for revision {revision}",
            field,
        )
    return previous


def _need_date(value, field: str) -> date:
    message = f"{field} must be a real calendar date in YYYY-MM-DD form"
    if not isinstance(value, str):
        raise Refusal("INVALID_DATE", message, field)
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise Refusal("INVALID_DATE", f"{message}, got {value!r}", field)
    if parsed.isoformat() != value:
        raise Refusal("INVALID_DATE", f"{message}, got {value!r}", field)
    return parsed


def _need_wire_ts(value, field: str) -> datetime:
    message = f"{field} must be an ISO 8601 UTC timestamp ending in Z"
    if not isinstance(value, str) or not value.endswith("Z"):
        raise Refusal("INVALID_TIMESTAMP", message, field)
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        raise Refusal("INVALID_TIMESTAMP", f"{message}, got {value!r}", field)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _need_str_list(value, field: str) -> List[str]:
    if not isinstance(value, list):
        raise Refusal("INVALID_ARGUMENT", f"{field} must be an array of short strings", field)
    out: List[str] = []
    for item in value:
        if not isinstance(item, str):
            raise Refusal("INVALID_ARGUMENT", f"{field} must contain only strings", field)
        out.append(item)
    return out


def _lenient_ts(value) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _fmt_z(moment: datetime) -> str:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return date(year, month, 1 + offset + 7 * (n - 1))


def _eastern_offset(moment: datetime) -> timedelta:
    """America/New_York offset (EST = UTC-5, EDT = UTC-4) for a UTC instant."""
    utc = moment.astimezone(timezone.utc)
    start = datetime.combine(_nth_sunday(utc.year, 3, 2), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=7)
    end = datetime.combine(_nth_sunday(utc.year, 11, 1), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=6)
    return timedelta(hours=-4) if start <= utc < end else timedelta(hours=-5)


def _ny_local_date(moment: datetime) -> date:
    return (moment.astimezone(timezone.utc) + _eastern_offset(moment)).date()


def _vkey(business_id: str, revision: int) -> str:
    return f"{business_id}{KEY_SEP}{revision}"


def _business_id_from_key(key: str) -> str:
    return key.split(KEY_SEP, 1)[0]


def _suffix_number(value: str, prefix: str) -> Optional[int]:
    if not isinstance(value, str) or not value.startswith(prefix):
        return None
    tail = value[len(prefix):]
    if not tail.isdigit():
        return None
    return int(tail)


def _latest(versions):
    best = None
    for version in versions:
        if best is None or version.revision > best.revision:
            best = version
    return best


def _gaps(versions) -> List[int]:
    if not versions:
        return []
    top = max(version.revision for version in versions)
    held = {version.revision for version in versions}
    return [number for number in range(1, top) if number not in held]


# --------------------------------------------------------------------------------------
# database schema
# --------------------------------------------------------------------------------------
class Vessel(BaseModel):
    vessel_id: str = Field(description="Shared-register vessel ID such as VSL-0107.")
    owner_id: str = Field(description="Shared-register owner ID such as OWN-0231.")
    name: str = Field(description="Vessel name such as Aster.")
    vessel_length_ft: float = Field(description="Registered vessel length in decimal feet.")
    home_slip_code: str = Field(description="Registered home slip code such as B-14.")


class PartCatalogEntry(BaseModel):
    part_number: str = Field(description="Distributor part number such as PSS-SEAL-200.")
    description: str = Field(description="Catalog description such as PSS shaft seal, 2 in.")
    unit: Literal["ea"] = Field(default="ea", description="Unit of measure; always ea.")


class ReceivedHauloutRequestVersion(BaseModel):
    haulout_request_id: str = Field(description="Opaque business ID fixed across revisions, such as HO-2026-0019.")
    revision: int = Field(ge=1, description="Integer revision starting at 1; the highest held revision is current.")
    previous_revision: Optional[int] = Field(default=None, description="Immediate predecessor revision of the same ID; null only for revision 1.")
    vessel_id: str = Field(description="Shared-register vessel ID such as VSL-0107.")
    owner_id: str = Field(description="Shared-register owner ID such as OWN-0231.")
    slip_code: str = Field(description="Marina slip code such as B-14.")
    vessel_length_ft: float = Field(description="Vessel length in decimal feet.")
    requested_haul_date: str = Field(description="Requested haul-out calendar date evaluated in America/New_York.")
    work_summary: str = Field(description="Free-text description of the requested yard work.")
    submitted_at: str = Field(description="ISO 8601 UTC timestamp ending in Z when the marina submitted the request.")


class WorkOrder(BaseModel):
    work_order_id: str = Field(description="Yard-allocated work-order ID in the WO-2026-#### sequence.")
    haulout_request_id: str = Field(description="Sourcing haul-out-request business ID; fixed for the work order.")
    haulout_request_revision: int = Field(ge=1, description="Received haul-out revision absorbed into the work order.")
    vessel_id: str = Field(description="Vessel ID copied from the haul-out request.")
    owner_id: str = Field(description="Owner ID copied from the haul-out request.")
    slip_code: str = Field(description="Slip code copied from the haul-out request.")
    vessel_length_ft: float = Field(description="Vessel length copied from the haul-out request.")
    requested_haul_date: str = Field(description="Current requested haul-out calendar date in America/New_York.")
    work_summary: str = Field(description="Current work summary.")
    opened_at: str = Field(description="ISO 8601 UTC timestamp ending in Z when the work order was created.")
    amended_at: Optional[str] = Field(default=None, description="ISO 8601 UTC timestamp ending in Z of the latest local amendment, or null.")


class CustodyEntry(BaseModel):
    work_order_id: str = Field(description="Work order that took custody of the vessel.")
    revision: int = Field(ge=1, description="Local custody revision starting at 1; the highest held revision is current.")
    previous_revision: Optional[int] = Field(default=None, description="Immediate predecessor custody revision for the same work order; null only for revision 1.")
    hauled_at: str = Field(description="ISO 8601 UTC timestamp ending in Z of the physical haul-out.")
    yard_location: str = Field(description="Yard block or bay where the vessel is stored on the hard.")
    recorded_at: str = Field(description="ISO 8601 UTC timestamp ending in Z when this custody revision was recorded.")
    status: Literal["ACTIVE", "VOIDED"] = Field(default="ACTIVE", description="ACTIVE or VOIDED; a VOIDED revision is terminal for that revision.")


class PartOrderLine(BaseModel):
    line_no: int = Field(ge=1, description="Positive line number, unique within the order.")
    part_number: str = Field(description="Distributor part number from the yard parts lookup.")
    description: str = Field(description="Catalog description derived from the parts lookup.")
    quantity: int = Field(ge=1, description="Ordered quantity as an integer count of units.")
    unit: Literal["ea"] = Field(default="ea", description="Unit of measure; always ea.")


class PartOrder(BaseModel):
    part_order_id: str = Field(description="Yard-allocated business ID in the PO-2026-#### sequence.")
    revision: int = Field(ge=1, description="Integer revision starting at 1; the highest held revision is current.")
    previous_revision: Optional[int] = Field(default=None, description="Immediate predecessor revision of the same part_order_id; null only for revision 1.")
    work_order_id: str = Field(description="Work order that requested the parts; fixed across revisions.")
    vessel_id: str = Field(description="Vessel ID copied from the work order; fixed across revisions.")
    lines: List[PartOrderLine] = Field(description="Order lines derived from the yard parts lookup.")
    requested_ship_date: str = Field(description="Requested shipment calendar date evaluated in America/New_York.")
    ordered_at: str = Field(description="ISO 8601 UTC timestamp ending in Z when revision 1 was exported; retained across corrections.")
    local_status: Literal["ACTIVE", "VOIDED"] = Field(default="ACTIVE", description="Yard-local ACTIVE or VOIDED; never part of the exported wire.")
    voided_at: Optional[str] = Field(default=None, description="ISO 8601 UTC timestamp ending in Z of the local void, or null while ACTIVE.")


class ShipmentLine(BaseModel):
    line_no: int = Field(ge=1, description="Line number matching the fulfilled part-order revision.")
    part_number: str = Field(description="Part number matching the fulfilled part-order revision.")
    quantity_shipped: int = Field(ge=0, description="Quantity actually dispatched, integer count of units.")
    quantity_backordered: int = Field(ge=0, description="Quantity still on backorder, integer count of units.")
    unit: Literal["ea"] = Field(default="ea", description="Unit of measure; always ea.")


class ReceivedShipmentConfirmation(BaseModel):
    shipment_id: str = Field(description="Business ID fixed across revisions, such as SHP-2026-0331.")
    revision: int = Field(ge=1, description="Integer revision starting at 1; the highest held revision is current.")
    previous_revision: Optional[int] = Field(default=None, description="Immediate predecessor revision of the same shipment_id; null only for revision 1.")
    part_order_id: str = Field(description="Part-order business ID fulfilled by this shipment; fixed across revisions.")
    part_order_revision: int = Field(ge=1, description="Part-order revision fulfilled; may be older than the order's current revision.")
    carrier: str = Field(description="Carrier name, such as UPS.")
    tracking_number: str = Field(description="Carrier tracking number exactly as supplied.")
    status: Literal["SHIPPED", "PARTIAL", "VOIDED"] = Field(description="One of SHIPPED, PARTIAL or VOIDED.")
    shipped_at: str = Field(description="ISO 8601 UTC timestamp ending in Z of dispatch.")
    lines: List[ShipmentLine] = Field(description="Shipment lines matching the fulfilled part-order revision.")


class LaunchReadinessReport(BaseModel):
    launch_readiness_id: str = Field(description="Yard-allocated business ID in the LR-2026-#### sequence.")
    revision: int = Field(ge=1, description="Integer revision starting at 1; the highest held revision is current.")
    previous_revision: Optional[int] = Field(default=None, description="Immediate predecessor revision of the same launch_readiness_id; null only for revision 1.")
    vessel_id: str = Field(description="Vessel ID derived from the work order; fixed across revisions.")
    haulout_request_id: str = Field(description="Sourcing haul-out-request ID derived from the work order; fixed across revisions.")
    work_order_id: str = Field(description="Work order the readiness judgment covers; fixed across revisions.")
    readiness: Literal["READY", "NOT_READY", "WITHDRAWN"] = Field(description="One of READY, NOT_READY or WITHDRAWN.")
    launch_date: str = Field(description="Target launch calendar date in America/New_York; never null.")
    outstanding_items: List[str] = Field(description="Short strings describing blocking work items; empty for READY.")
    inspected_at: str = Field(description="ISO 8601 UTC timestamp ending in Z of the yard's inspection.")


class InboxEnvelope(BaseModel):
    envelope_id: str = Field(description="Local routing identifier such as ENV-2026-0001.")
    message_type: Literal["HAULOUT_REQUEST", "SHIPMENT_CONFIRMATION"] = Field(description="Which peer wire the payload carries.")
    payload: Dict[str, WireField] = Field(description="Exact received wire object, preserved verbatim.")
    processed: bool = Field(description="True once the payload has been stored as a business record.")
    received_at: str = Field(description="ISO 8601 UTC timestamp ending in Z when the yard received the payload.")


def _seed_vessels() -> Dict[str, Vessel]:
    rows = [
        Vessel(vessel_id="VSL-0107", owner_id="OWN-0231", name="Aster", vessel_length_ft=32.5, home_slip_code="B-14"),
        Vessel(vessel_id="VSL-0114", owner_id="OWN-0288", name="Gull", vessel_length_ft=27.0, home_slip_code="C-06"),
    ]
    return {row.vessel_id: row for row in rows}


def _seed_parts() -> Dict[str, PartCatalogEntry]:
    rows = [
        PartCatalogEntry(part_number="PSS-SEAL-200", description="PSS shaft seal, 2 in", unit="ea"),
        PartCatalogEntry(part_number="IMP-855-001", description="Raw-water impeller kit", unit="ea"),
    ]
    return {row.part_number: row for row in rows}


def _seed_envelopes() -> Dict[str, InboxEnvelope]:
    payload: Dict[str, WireField] = {
        "haulout_request_id": "HO-2026-0019",
        "revision": 1,
        "previous_revision": None,
        "vessel_id": "VSL-0107",
        "owner_id": "OWN-0231",
        "slip_code": "B-14",
        "vessel_length_ft": 32.5,
        "requested_haul_date": "2026-04-14",
        "work_summary": "Annual haul-out: bottom paint, shaft log hose and seal replacement, engine 500-hour service",
        "submitted_at": "2026-04-05T13:20:00Z",
    }
    envelope = InboxEnvelope(
        envelope_id="ENV-2026-0001",
        message_type="HAULOUT_REQUEST",
        payload=payload,
        processed=False,
        received_at="2026-04-05T13:25:00Z",
    )
    return {envelope.envelope_id: envelope}


class TidewaterBoatyardState(BaseModel):
    """Complete yard state: shared reference rows plus every yard-owned and received record."""

    current_time: str = Field(
        default="2026-04-06T12:00:00+00:00",
        description="Current instant of the simulated world as an ISO 8601 timestamp; the runtime advances it.",
    )
    vessels: Dict[str, Vessel] = Field(
        default_factory=_seed_vessels,
        description="Read-only shared vessel-register rows keyed by vessel_id.",
    )
    parts_catalog: Dict[str, PartCatalogEntry] = Field(
        default_factory=_seed_parts,
        description="Read-only yard parts lookup keyed by part_number.",
    )
    received_haulout_requests: Dict[str, ReceivedHauloutRequestVersion] = Field(
        default_factory=dict,
        description="Stored haul-out-request revisions keyed by '<haulout_request_id>#<revision>'.",
    )
    work_orders: Dict[str, WorkOrder] = Field(
        default_factory=dict,
        description="Yard work orders keyed by work_order_id.",
    )
    custody_entries: Dict[str, CustodyEntry] = Field(
        default_factory=dict,
        description="Yard haul-out custody entries keyed by work_order_id.",
    )
    part_orders: Dict[str, PartOrder] = Field(
        default_factory=dict,
        description="Exported part-order revisions keyed by '<part_order_id>#<revision>'.",
    )
    received_shipment_confirmations: Dict[str, ReceivedShipmentConfirmation] = Field(
        default_factory=dict,
        description="Stored shipment-confirmation revisions keyed by '<shipment_id>#<revision>'.",
    )
    launch_readiness_reports: Dict[str, LaunchReadinessReport] = Field(
        default_factory=dict,
        description="Exported launch-readiness revisions keyed by '<launch_readiness_id>#<revision>'.",
    )
    inbox_envelopes: Dict[str, InboxEnvelope] = Field(
        default_factory=_seed_envelopes,
        description="Routing envelopes for received peer payloads keyed by envelope_id.",
    )


DATABASE_SCHEMA = [
    Vessel,
    PartCatalogEntry,
    ReceivedHauloutRequestVersion,
    WorkOrder,
    CustodyEntry,
    PartOrderLine,
    PartOrder,
    ShipmentLine,
    ReceivedShipmentConfirmation,
    LaunchReadinessReport,
    InboxEnvelope,
    TidewaterBoatyardState,
]


AUTHORING_POLICY = {
    "seed": [
        "/vessels",
        "/parts_catalog",
        "/inbox_envelopes",
        "/received_haulout_requests",
        "/work_orders",
        "/custody_entries",
        "/part_orders",
        "/received_shipment_confirmations",
        "/launch_readiness_reports",
    ],
    "advance": [
        "/received_haulout_requests",
        "/received_shipment_confirmations",
        "/inbox_envelopes",
    ],
    "protected": [
        "/vessels/*/vessel_id",
        "/received_haulout_requests/*/haulout_request_id",
        "/received_haulout_requests/*/revision",
        "/received_shipment_confirmations/*/shipment_id",
        "/received_shipment_confirmations/*/revision",
        "/work_orders/*/work_order_id",
        "/custody_entries/*/work_order_id",
        "/custody_entries/*/revision",
        "/part_orders/*/part_order_id",
        "/launch_readiness_reports/*/launch_readiness_id",
    ],
    "collections": {
        "/vessels": {"key": "vessel_id"},
        "/parts_catalog": {"key": "part_number"},
        "/work_orders": {"key": "work_order_id"},
        "/inbox_envelopes": {"key": "envelope_id"},
    },
}


def _check_revision_pair(where: str, revision, previous) -> None:
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
        raise ValueError(f"{where}.revision must be an integer >= 1, got {revision!r}")
    if revision == 1:
        if previous is not None:
            raise ValueError(f"{where}.previous_revision must be null for revision 1, got {previous!r}")
    elif previous != revision - 1:
        raise ValueError(f"{where}.previous_revision must be {revision - 1} for revision {revision}, got {previous!r}")


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate cross-record links and committed history for an authored edit (pure)."""
    if mode == "advance":
        for collection in ("received_haulout_requests", "received_shipment_confirmations", "inbox_envelopes"):
            earlier = before.get(collection) or {}
            later = after.get(collection) or {}
            for key, row in earlier.items():
                if later.get(key) != row:
                    raise ValueError(
                        f"{collection}[{key!r}] is an already-received peer record; advance may add new revisions "
                        "but must not change a stored one"
                    )

    vessels = after.get("vessels") or {}
    catalog = after.get("parts_catalog") or {}
    haulouts = after.get("received_haulout_requests") or {}
    work_orders = after.get("work_orders") or {}
    custody_entries = after.get("custody_entries") or {}
    part_orders = after.get("part_orders") or {}
    shipments = after.get("received_shipment_confirmations") or {}
    readiness = after.get("launch_readiness_reports") or {}

    for key, row in haulouts.items():
        _check_revision_pair(f"received_haulout_requests[{key!r}]", row.get("revision"), row.get("previous_revision"))

    for work_order_id, work_order in work_orders.items():
        vessel = vessels.get(work_order.get("vessel_id"))
        if vessel is None:
            raise ValueError(
                f"work_orders[{work_order_id!r}].vessel_id {work_order.get('vessel_id')!r} is not in the vessel "
                "register; use a registered vessel such as VSL-0107 or VSL-0114"
            )
        if vessel.get("owner_id") != work_order.get("owner_id"):
            raise ValueError(
                f"work_orders[{work_order_id!r}].owner_id {work_order.get('owner_id')!r} does not match the "
                f"register owner {vessel.get('owner_id')!r} of {work_order.get('vessel_id')!r}"
            )
        source_key = _vkey(str(work_order.get("haulout_request_id")), int(work_order.get("haulout_request_revision") or 0))
        source = haulouts.get(source_key)
        if source is None:
            raise ValueError(
                f"work_orders[{work_order_id!r}] cites haul-out request {source_key!r}, which is not held; store "
                "that revision ascending before opening the work order"
            )
        for field in ("vessel_id", "owner_id", "slip_code", "vessel_length_ft"):
            if source.get(field) != work_order.get(field):
                raise ValueError(
                    f"work_orders[{work_order_id!r}].{field} {work_order.get(field)!r} must equal the haul-out "
                    f"revision value {source.get(field)!r}"
                )

    for key, entry in custody_entries.items():
        work_order = work_orders.get(entry.get("work_order_id"))
        if work_order is None:
            raise ValueError(
                f"custody_entries[{key!r}] references work order {entry.get('work_order_id')!r}, which does not exist"
            )
        _check_revision_pair(f"custody_entries[{key!r}]", entry.get("revision"), entry.get("previous_revision"))
        if entry.get("status") not in ("ACTIVE", "VOIDED"):
            raise ValueError(
                f"custody_entries[{key!r}].status must be ACTIVE or VOIDED, got {entry.get('status')!r}"
            )
        hauled = _lenient_ts(entry.get("hauled_at"))
        opened = _lenient_ts(work_order.get("opened_at"))
        if hauled and opened and hauled < opened:
            raise ValueError(
                f"custody_entries[{key!r}].hauled_at {entry.get('hauled_at')!r} precedes the work order "
                f"opened_at {work_order.get('opened_at')!r}"
            )

    for key, order in part_orders.items():
        _check_revision_pair(f"part_orders[{key!r}]", order.get("revision"), order.get("previous_revision"))
        work_order_id = order.get("work_order_id")
        if work_order_id not in work_orders:
            raise ValueError(f"part_orders[{key!r}] references work order {work_order_id!r}, which does not exist")
        if order.get("local_status") not in ("ACTIVE", "VOIDED"):
            raise ValueError(
                f"part_orders[{key!r}].local_status must be ACTIVE or VOIDED, got {order.get('local_status')!r}"
            )
        if (order.get("local_status") == "VOIDED") != (order.get("voided_at") is not None):
            raise ValueError(
                f"part_orders[{key!r}] must carry voided_at exactly when local_status is VOIDED, got "
                f"local_status {order.get('local_status')!r} and voided_at {order.get('voided_at')!r}"
            )
        for line in order.get("lines") or []:
            entry = catalog.get(line.get("part_number"))
            if entry is None:
                raise ValueError(
                    f"part_orders[{key!r}] line {line.get('line_no')!r} part_number "
                    f"{line.get('part_number')!r} is not in the yard parts lookup"
                )
            if line.get("description") != entry.get("description") or line.get("unit") != entry.get("unit"):
                raise ValueError(
                    f"part_orders[{key!r}] line {line.get('line_no')!r} must carry the catalog description "
                    f"{entry.get('description')!r} and unit {entry.get('unit')!r}"
                )

    for key, shipment in shipments.items():
        _check_revision_pair(f"received_shipment_confirmations[{key!r}]", shipment.get("revision"), shipment.get("previous_revision"))
        order_key = _vkey(str(shipment.get("part_order_id")), int(shipment.get("part_order_revision") or 0))
        if order_key not in part_orders:
            raise ValueError(
                f"received_shipment_confirmations[{key!r}] fulfils part order revision {order_key!r}, "
                "which the yard has not exported"
            )

    for key, report in readiness.items():
        _check_revision_pair(f"launch_readiness_reports[{key!r}]", report.get("revision"), report.get("previous_revision"))
        work_order_id = report.get("work_order_id")
        work_order = work_orders.get(work_order_id)
        if work_order is None:
            raise ValueError(
                f"launch_readiness_reports[{key!r}] references work order {work_order_id!r}, which does not exist"
            )
        if report.get("vessel_id") != work_order.get("vessel_id") or report.get("haulout_request_id") != work_order.get("haulout_request_id"):
            raise ValueError(
                f"launch_readiness_reports[{key!r}] must carry the work order's vessel_id "
                f"{work_order.get('vessel_id')!r} and haulout_request_id {work_order.get('haulout_request_id')!r}"
            )


# --------------------------------------------------------------------------------------
# wire serializers
# --------------------------------------------------------------------------------------
def _haulout_wire(row: ReceivedHauloutRequestVersion) -> dict:
    return {
        "haulout_request_id": row.haulout_request_id,
        "revision": row.revision,
        "previous_revision": row.previous_revision,
        "vessel_id": row.vessel_id,
        "owner_id": row.owner_id,
        "slip_code": row.slip_code,
        "vessel_length_ft": row.vessel_length_ft,
        "requested_haul_date": row.requested_haul_date,
        "work_summary": row.work_summary,
        "submitted_at": row.submitted_at,
    }


def _part_order_wire(row: PartOrder) -> dict:
    return {
        "part_order_id": row.part_order_id,
        "revision": row.revision,
        "previous_revision": row.previous_revision,
        "work_order_id": row.work_order_id,
        "vessel_id": row.vessel_id,
        "lines": [
            {
                "line_no": line.line_no,
                "part_number": line.part_number,
                "description": line.description,
                "quantity": line.quantity,
                "unit": line.unit,
            }
            for line in row.lines
        ],
        "requested_ship_date": row.requested_ship_date,
        "ordered_at": row.ordered_at,
    }


def _shipment_wire(row: ReceivedShipmentConfirmation) -> dict:
    return {
        "shipment_id": row.shipment_id,
        "revision": row.revision,
        "previous_revision": row.previous_revision,
        "part_order_id": row.part_order_id,
        "part_order_revision": row.part_order_revision,
        "carrier": row.carrier,
        "tracking_number": row.tracking_number,
        "status": row.status,
        "shipped_at": row.shipped_at,
        "lines": [
            {
                "line_no": line.line_no,
                "part_number": line.part_number,
                "quantity_shipped": line.quantity_shipped,
                "quantity_backordered": line.quantity_backordered,
                "unit": line.unit,
            }
            for line in row.lines
        ],
    }


def _readiness_wire(row: LaunchReadinessReport) -> dict:
    return {
        "launch_readiness_id": row.launch_readiness_id,
        "revision": row.revision,
        "previous_revision": row.previous_revision,
        "vessel_id": row.vessel_id,
        "haulout_request_id": row.haulout_request_id,
        "work_order_id": row.work_order_id,
        "readiness": row.readiness,
        "launch_date": row.launch_date,
        "outstanding_items": list(row.outstanding_items),
        "inspected_at": row.inspected_at,
    }


def _custody_wire(row: CustodyEntry) -> dict:
    return {
        "work_order_id": row.work_order_id,
        "revision": row.revision,
        "previous_revision": row.previous_revision,
        "hauled_at": row.hauled_at,
        "yard_location": row.yard_location,
        "recorded_at": row.recorded_at,
        "status": row.status,
    }


# --------------------------------------------------------------------------------------
# environment
# --------------------------------------------------------------------------------------
class TidewaterBoatyard:
    """TidewaterBoatyard service-manager workspace for the 2026 spring commissioning."""

    def __init__(self, config: dict) -> None:
        self.config = TidewaterBoatyardState(**config)

    # ---------------------------------------------------------------- internal helpers
    def _now(self) -> datetime:
        moment = _lenient_ts(self.config.current_time)
        if moment is None:
            raise Refusal("CLOCK_INVALID", "current_time is not a valid ISO 8601 timestamp", "current_time")
        return moment

    def _haulout_versions(self, haulout_request_id: str) -> List[ReceivedHauloutRequestVersion]:
        rows = [
            row
            for row in self.config.received_haulout_requests.values()
            if row.haulout_request_id == haulout_request_id
        ]
        rows.sort(key=lambda row: row.revision)
        return rows

    def _part_order_versions(self, part_order_id: str) -> List[PartOrder]:
        rows = [row for row in self.config.part_orders.values() if row.part_order_id == part_order_id]
        rows.sort(key=lambda row: row.revision)
        return rows

    def _shipment_versions(self, shipment_id: str) -> List[ReceivedShipmentConfirmation]:
        rows = [
            row
            for row in self.config.received_shipment_confirmations.values()
            if row.shipment_id == shipment_id
        ]
        rows.sort(key=lambda row: row.revision)
        return rows

    def _readiness_versions(self, launch_readiness_id: str) -> List[LaunchReadinessReport]:
        rows = [
            row
            for row in self.config.launch_readiness_reports.values()
            if row.launch_readiness_id == launch_readiness_id
        ]
        rows.sort(key=lambda row: row.revision)
        return rows

    def _custody_versions(self, work_order_id: str) -> List[CustodyEntry]:
        rows = [row for row in self.config.custody_entries.values() if row.work_order_id == work_order_id]
        rows.sort(key=lambda row: row.revision)
        return rows

    def _current_custody(self, work_order_id: str) -> Optional[CustodyEntry]:
        return _latest(self._custody_versions(work_order_id))

    def _require_active_custody(self, work_order_id: str) -> CustodyEntry:
        current = self._current_custody(work_order_id)
        if current is None or current.status != "ACTIVE":
            raise Refusal(
                "CUSTODY_NOT_ACTIVE",
                f"work order {work_order_id!r} has no current ACTIVE custody entry; call record_haulout first",
                "work_order_id",
            )
        return current

    def _current_part_order(self, part_order_id: str) -> Optional[PartOrder]:
        return _latest(self._part_order_versions(part_order_id))

    def _live_part_order_ids(self, work_order_id: str) -> List[str]:
        """Part-order IDs under the work order whose current local revision is not voided."""
        live: List[str] = []
        for part_order_id in self._work_order_part_order_ids(work_order_id):
            current = self._current_part_order(part_order_id)
            if current is not None and current.local_status != "VOIDED":
                live.append(part_order_id)
        return live

    def _current_shipments(self) -> Dict[str, ReceivedShipmentConfirmation]:
        current: Dict[str, ReceivedShipmentConfirmation] = {}
        for row in self.config.received_shipment_confirmations.values():
            best = current.get(row.shipment_id)
            if best is None or row.revision > best.revision:
                current[row.shipment_id] = row
        return current

    def _work_order_part_order_ids(self, work_order_id: str) -> List[str]:
        found: List[str] = []
        for row in sorted(self.config.part_orders.values(), key=lambda item: (item.part_order_id, item.revision)):
            if row.work_order_id == work_order_id and row.part_order_id not in found:
                found.append(row.part_order_id)
        return found

    def _has_open_backorder(self, work_order_id: str) -> bool:
        """True when a current shipment for a live part order is PARTIAL or still backordered."""
        order_ids = set(self._live_part_order_ids(work_order_id))
        if not order_ids:
            return False
        for shipment in self._current_shipments().values():
            if shipment.part_order_id not in order_ids:
                continue
            if shipment.status == "VOIDED":
                continue
            if shipment.status == "PARTIAL":
                return True
            if any(line.quantity_backordered > 0 for line in shipment.lines):
                return True
        return False

    def _stale_reason(self, report: LaunchReadinessReport) -> Optional[str]:
        if report.readiness != "READY":
            return None
        reasons: List[str] = []
        if self._has_open_backorder(report.work_order_id):
            reasons.append("BACKORDER_OUTSTANDING")
        work_order = self.config.work_orders.get(report.work_order_id)
        inspected = _lenient_ts(report.inspected_at)
        amended = _lenient_ts(work_order.amended_at) if work_order is not None else None
        if inspected is not None and amended is not None and amended > inspected:
            reasons.append("WORK_ORDER_AMENDED")
        custody = self._current_custody(report.work_order_id)
        if custody is None or custody.status != "ACTIVE":
            reasons.append("CUSTODY_NOT_ACTIVE")
        else:
            hauled = _lenient_ts(custody.hauled_at)
            if inspected is not None and hauled is not None and inspected < hauled:
                reasons.append("INSPECTION_BEFORE_HAULOUT")
        return ",".join(reasons) if reasons else None

    def _taken_work_order_numbers(self) -> set:
        numbers = set()
        for work_order_id in self.config.work_orders:
            numbers.add(_suffix_number(work_order_id, WORK_ORDER_PREFIX))
        for entry in self.config.custody_entries.values():
            numbers.add(_suffix_number(entry.work_order_id, WORK_ORDER_PREFIX))
        for order in self.config.part_orders.values():
            numbers.add(_suffix_number(order.work_order_id, WORK_ORDER_PREFIX))
        for report in self.config.launch_readiness_reports.values():
            numbers.add(_suffix_number(report.work_order_id, WORK_ORDER_PREFIX))
        numbers.discard(None)
        return numbers

    def _taken_part_order_numbers(self) -> set:
        numbers = set()
        for key in self.config.part_orders:
            numbers.add(_suffix_number(_business_id_from_key(key), PART_ORDER_PREFIX))
        for shipment in self.config.received_shipment_confirmations.values():
            numbers.add(_suffix_number(shipment.part_order_id, PART_ORDER_PREFIX))
        numbers.discard(None)
        return numbers

    def _taken_readiness_numbers(self) -> set:
        numbers = set()
        for key in self.config.launch_readiness_reports:
            numbers.add(_suffix_number(_business_id_from_key(key), READINESS_PREFIX))
        numbers.discard(None)
        return numbers

    def _taken_envelope_numbers(self) -> set:
        numbers = {_suffix_number(key, ENVELOPE_PREFIX) for key in self.config.inbox_envelopes}
        numbers.discard(None)
        return numbers

    @staticmethod
    def _allocate(prefix: str, base: int, taken: set) -> str:
        number = base
        while number in taken:
            number += 1
        return f"{prefix}{number:04d}"

    def _normalise_part_lines(self, lines) -> List[PartOrderLine]:
        if not isinstance(lines, list) or not lines:
            raise Refusal("INVALID_LINES", "lines must be a non-empty array of line objects", "lines")
        seen: List[int] = []
        normalised: List[PartOrderLine] = []
        for index, raw in enumerate(lines):
            where = f"lines[{index}]"
            if not isinstance(raw, dict):
                raise Refusal("INVALID_LINES", f"{where} must be an object", "lines")
            line_no = _need_int(raw.get("line_no"), f"{where}.line_no", 1)
            if line_no in seen:
                raise Refusal("DUPLICATE_LINE_NO", f"{where}.line_no {line_no} appears more than once", "lines")
            seen.append(line_no)
            part_number = _need_str(raw.get("part_number"), f"{where}.part_number")
            entry = self.config.parts_catalog.get(part_number)
            if entry is None:
                raise Refusal(
                    "UNKNOWN_PART_NUMBER",
                    f"{where}.part_number {part_number!r} is not in the yard parts lookup",
                    "lines",
                )
            quantity = _need_int(raw.get("quantity"), f"{where}.quantity", 1)
            unit = raw.get("unit")
            if not isinstance(unit, str) or unit != entry.unit:
                raise Refusal(
                    "INVALID_UNIT",
                    f"{where}.unit must be {entry.unit!r} for part {part_number!r}",
                    "lines",
                )
            if "description" in raw and raw.get("description") != entry.description:
                raise Refusal(
                    "DESCRIPTION_NOT_ALLOWED",
                    f"{where}.description is derived from the parts lookup ({entry.description!r}) and cannot be supplied",
                    "lines",
                )
            normalised.append(
                PartOrderLine(
                    line_no=line_no,
                    part_number=part_number,
                    description=entry.description,
                    quantity=quantity,
                    unit=entry.unit,
                )
            )
        normalised.sort(key=lambda line: line.line_no)
        return normalised

    def _work_order_row(self, work_order: WorkOrder) -> dict:
        row = {
            "work_order_id": work_order.work_order_id,
            "haulout_request_id": work_order.haulout_request_id,
            "haulout_request_revision": work_order.haulout_request_revision,
            "vessel_id": work_order.vessel_id,
            "owner_id": work_order.owner_id,
            "slip_code": work_order.slip_code,
            "vessel_length_ft": work_order.vessel_length_ft,
            "requested_haul_date": work_order.requested_haul_date,
            "work_summary": work_order.work_summary,
            "opened_at": work_order.opened_at,
            "amended_at": work_order.amended_at,
        }
        history = self._custody_versions(work_order.work_order_id)
        current = history[-1] if history else None
        row["custody_entry"] = None if current is None else _custody_wire(current)
        row["custody_history"] = [_custody_wire(entry) for entry in history]
        return row

    def _get_work_order(self, work_order_id: str) -> WorkOrder:
        work_order = self.config.work_orders.get(work_order_id)
        if work_order is None:
            raise Refusal(
                "WORK_ORDER_NOT_FOUND",
                f"work order {work_order_id!r} is not held by the yard",
                "work_order_id",
            )
        return work_order

    def _mark_haulout_envelope_processed(self, wire: dict) -> None:
        for envelope in self.config.inbox_envelopes.values():
            if envelope.message_type != "HAULOUT_REQUEST" or envelope.processed:
                continue
            if dict(envelope.payload) == wire:
                envelope.processed = True
                return

    def _record_shipment_envelope(self, wire: dict) -> None:
        envelope_id = self._allocate(ENVELOPE_PREFIX, ENVELOPE_BASE, self._taken_envelope_numbers())
        self.config.inbox_envelopes[envelope_id] = InboxEnvelope(
            envelope_id=envelope_id,
            message_type="SHIPMENT_CONFIRMATION",
            payload=dict(wire),
            processed=True,
            received_at=_fmt_z(self._now()),
        )

    # ------------------------------------------------------------------------- tools
    @tool
    def import_haulout_request(
        self,
        haulout_request_id: str,
        revision: int,
        previous_revision: Optional[int],
        vessel_id: str,
        owner_id: str,
        slip_code: str,
        vessel_length_ft: float,
        requested_haul_date: str,
        work_summary: str,
        submitted_at: str,
    ) -> dict:
        """Import SablePointMarina's versioned haul-out request into the yard inbox.

        Args:
            haulout_request_id: Marina business ID fixed across revisions, e.g. HO-2026-0019.
            revision: Integer revision starting at 1; the highest held revision is current.
            previous_revision: Predecessor revision of the same ID; null only for revision 1.
            vessel_id: Shared-register vessel ID such as VSL-0107.
            owner_id: Shared-register owner ID registered to that vessel.
            slip_code: Marina slip code such as B-14.
            vessel_length_ft: Vessel length in decimal feet, greater than zero.
            requested_haul_date: Requested haul-out date, YYYY-MM-DD, evaluated in America/New_York.
            work_summary: Free-text description of the requested yard work.
            submitted_at: ISO 8601 UTC timestamp ending in Z, not later than current_time.

        Returns:
            The stored wire record with all ten wire keys, verbatim. An already-held revision
            returns DUPLICATE_IMPORT (identical) or REVISION_CONFLICT (different content).
        """
        try:
            hid = _need_str(haulout_request_id, "haulout_request_id")
            rev = _need_int(revision, "revision", 1)
            previous = _need_prev_revision(previous_revision, rev)
            vid = _need_str(vessel_id, "vessel_id")
            oid = _need_str(owner_id, "owner_id")
            slip = _need_str(slip_code, "slip_code")
            length = _need_number(vessel_length_ft, "vessel_length_ft")
            haul_date = _need_date(requested_haul_date, "requested_haul_date")
            summary = _need_str(work_summary, "work_summary")
            submitted = _need_wire_ts(submitted_at, "submitted_at")

            now = self._now()
            if submitted > now:
                raise Refusal(
                    "INVALID_TIMESTAMP",
                    f"submitted_at {submitted_at!r} is later than current_time {self.config.current_time!r}",
                    "submitted_at",
                )
            local_date = _ny_local_date(submitted)
            if haul_date < local_date:
                raise Refusal(
                    "INVALID_DATE",
                    f"requested_haul_date {haul_date.isoformat()} is before the America/New_York date "
                    f"{local_date.isoformat()} of submitted_at",
                    "requested_haul_date",
                )

            vessel = self.config.vessels.get(vid)
            if vessel is None:
                raise Refusal(
                    "UNKNOWN_VESSEL",
                    f"vessel_id {vid!r} is not in the shared vessel register",
                    "vessel_id",
                )
            if vessel.owner_id != oid:
                raise Refusal(
                    "OWNER_MISMATCH",
                    f"owner_id {oid!r} does not own vessel {vid!r}; the register owner is {vessel.owner_id!r}",
                    "owner_id",
                )

            wire = {
                "haulout_request_id": hid,
                "revision": rev,
                "previous_revision": previous,
                "vessel_id": vid,
                "owner_id": oid,
                "slip_code": slip,
                "vessel_length_ft": length,
                "requested_haul_date": haul_date.isoformat(),
                "work_summary": summary,
                "submitted_at": submitted_at,
            }

            held = self._haulout_versions(hid)
            by_revision = {row.revision: row for row in held}
            if rev in by_revision:
                if _haulout_wire(by_revision[rev]) == wire:
                    raise Refusal(
                        "DUPLICATE_IMPORT",
                        f"Haulout request {hid} revision {rev} is already held",
                        "haulout_request_id",
                    )
                raise Refusal(
                    "REVISION_CONFLICT",
                    f"Haulout request {hid} revision {rev} is already held with different content",
                    "haulout_request_id",
                )
            for row in held:
                for field in ("vessel_id", "owner_id", "slip_code", "vessel_length_ft"):
                    if getattr(row, field) != wire[field]:
                        raise Refusal(
                            "REFERENCE_CHANGE_NOT_ALLOWED",
                            f"haulout request {hid} fixes {field} at {getattr(row, field)!r} across revisions; "
                            f"revision {rev} carries {wire[field]!r}",
                            field,
                        )

            record = ReceivedHauloutRequestVersion(
                haulout_request_id=hid,
                revision=rev,
                previous_revision=previous,
                vessel_id=vid,
                owner_id=oid,
                slip_code=slip,
                vessel_length_ft=length,
                requested_haul_date=haul_date.isoformat(),
                work_summary=summary,
                submitted_at=submitted_at,
            )
            self.config.received_haulout_requests[_vkey(hid, rev)] = record
            self._mark_haulout_envelope_processed(_haulout_wire(record))
            return _haulout_wire(record)
        except Refusal as refusal:
            return refusal.payload()

    @tool
    def list_received_haulout_requests(
        self,
        haulout_request_id: Optional[str] = None,
        revision: Optional[int] = None,
    ) -> dict:
        """List stored haul-out-request revisions with currentness and chain gaps.

        Args:
            haulout_request_id: Business ID to read; omit to list the current revision of every held ID.
            revision: Specific revision to read; requires haulout_request_id.

        Returns:
            items: each row carries every wire key plus is_current (highest held revision of that ID)
            and missing_revisions (revision numbers absent below the highest held one).
        """
        try:
            selected = None
            if revision is not None:
                selected = _need_int(revision, "revision", 1)
                if haulout_request_id is None:
                    raise Refusal(
                        "INVALID_ARGUMENT",
                        "revision may be supplied only together with haulout_request_id",
                        "revision",
                    )
            rows: List[ReceivedHauloutRequestVersion] = []
            if haulout_request_id is not None:
                hid = _need_str(haulout_request_id, "haulout_request_id")
                rows = self._haulout_versions(hid)
                if selected is not None:
                    rows = [row for row in rows if row.revision == selected]
            else:
                for hid in sorted({row.haulout_request_id for row in self.config.received_haulout_requests.values()}):
                    current = _latest(self._haulout_versions(hid))
                    if current is not None:
                        rows.append(current)
            items = []
            for row in rows:
                all_versions = self._haulout_versions(row.haulout_request_id)
                current = _latest(all_versions)
                item = _haulout_wire(row)
                item["is_current"] = current is not None and current.revision == row.revision
                item["missing_revisions"] = _gaps(all_versions)
                items.append(item)
            return {"items": items}
        except Refusal as refusal:
            return refusal.payload()

    @tool
    def open_work_order(self, haulout_request_id: str, haulout_request_revision: int) -> dict:
        """Open the yard's work order from the current received haul-out revision.

        Args:
            haulout_request_id: Business ID of the received haul-out request, e.g. HO-2026-0019.
            haulout_request_revision: Exact revision to open from; it must be the current highest held revision.

        Returns:
            The new work order row: work_order_id (next WO-2026-####), copied vessel, owner, slip,
            length, haul date and work summary, opened_at stamped from current_time, amended_at null
            and custody_entry null. Refuses a stale revision or a second work order for the same request.
        """
        try:
            hid = _need_str(haulout_request_id, "haulout_request_id")
            rev = _need_int(haulout_request_revision, "haulout_request_revision", 1)
            held = self._haulout_versions(hid)
            if not held:
                raise Refusal(
                    "HAULOUT_REQUEST_NOT_FOUND",
                    f"haulout request {hid!r} is not held; import it before opening a work order",
                    "haulout_request_id",
                )
            source = next((row for row in held if row.revision == rev), None)
            if source is None:
                raise Refusal(
                    "HAULOUT_REQUEST_REVISION_NOT_FOUND",
                    f"haulout request {hid} revision {rev} is not held",
                    "haulout_request_revision",
                )
            current = _latest(held)
            if rev != current.revision:
                raise Refusal(
                    "STALE_REVISION",
                    f"haulout request {hid} revision {rev} is not current; the current revision is {current.revision}",
                    "haulout_request_revision",
                )
            for work_order in self.config.work_orders.values():
                if work_order.haulout_request_id == hid:
                    raise Refusal(
                        "WORK_ORDER_EXISTS",
                        f"haulout request {hid} already has work order {work_order.work_order_id}",
                        "haulout_request_id",
                    )
            work_order_id = self._allocate(WORK_ORDER_PREFIX, WORK_ORDER_BASE, self._taken_work_order_numbers())
            work_order = WorkOrder(
                work_order_id=work_order_id,
                haulout_request_id=hid,
                haulout_request_revision=rev,
                vessel_id=source.vessel_id,
                owner_id=source.owner_id,
                slip_code=source.slip_code,
                vessel_length_ft=source.vessel_length_ft,
                requested_haul_date=source.requested_haul_date,
                work_summary=source.work_summary,
                opened_at=_fmt_z(self._now()),
                amended_at=None,
            )
            self.config.work_orders[work_order_id] = work_order
            return self._work_order_row(work_order)
        except Refusal as refusal:
            return refusal.payload()

    @tool
    def amend_work_order_from_haulout(
        self,
        work_order_id: str,
        haulout_request_id: str,
        haulout_request_revision: int,
    ) -> dict:
        """Absorb a later marina haul-out revision as a local work-order amendment.

        Args:
            work_order_id: Yard work order to amend, e.g. WO-2026-0117.
            haulout_request_id: Business ID that must match the work order's source request.
            haulout_request_revision: Newer current received revision to absorb.

        Returns:
            The updated work order row with haulout_request_revision, requested_haul_date and
            work_summary refreshed, amended_at stamped from current_time and its custody_entry.
            Re-submitting the revision already absorbed returns the work order unchanged.
        """
        try:
            wid = _need_str(work_order_id, "work_order_id")
            hid = _need_str(haulout_request_id, "haulout_request_id")
            rev = _need_int(haulout_request_revision, "haulout_request_revision", 1)
            work_order = self._get_work_order(wid)
            if work_order.haulout_request_id != hid:
                raise Refusal(
                    "HAULOUT_REQUEST_MISMATCH",
                    f"work order {wid} was opened from haulout request {work_order.haulout_request_id!r}, "
                    f"not {hid!r}",
                    "haulout_request_id",
                )
            held = self._haulout_versions(hid)
            source = next((row for row in held if row.revision == rev), None)
            if source is None:
                raise Refusal(
                    "HAULOUT_REQUEST_REVISION_NOT_FOUND",
                    f"haulout request {hid} revision {rev} is not held",
                    "haulout_request_revision",
                )
            if rev == work_order.haulout_request_revision:
                return self._work_order_row(work_order)
            if rev < work_order.haulout_request_revision:
                raise Refusal(
                    "STALE_REVISION",
                    f"haulout request {hid} revision {rev} is older than the absorbed revision "
                    f"{work_order.haulout_request_revision}",
                    "haulout_request_revision",
                )
            current = _latest(held)
            if rev != current.revision:
                raise Refusal(
                    "STALE_REVISION",
                    f"haulout request {hid} revision {rev} is not current; the current revision is {current.revision}",
                    "haulout_request_revision",
                )
            for field in ("vessel_id", "owner_id", "slip_code", "vessel_length_ft"):
                if getattr(source, field) != getattr(work_order, field):
                    raise Refusal(
                        "REFERENCE_CHANGE_NOT_ALLOWED",
                        f"haulout request {hid} revision {rev} changes {field} to {getattr(source, field)!r}; "
                        f"the work order fixes it at {getattr(work_order, field)!r}",
                        field,
                    )
            work_order.haulout_request_revision = rev
            work_order.requested_haul_date = source.requested_haul_date
            work_order.work_summary = source.work_summary
            work_order.amended_at = _fmt_z(self._now())
            return self._work_order_row(work_order)
        except Refusal as refusal:
            return refusal.payload()

    @tool
    def record_haulout(self, work_order_id: str, hauled_at: str, yard_location: str) -> dict:
        """Record the yard's physical haul-out and custody of the vessel on the hard.

        Args:
            work_order_id: Work order taking custody, e.g. WO-2026-0117.
            hauled_at: ISO 8601 UTC timestamp ending in Z of the physical haul-out; not later than
                current_time and not earlier than the work order's opened_at.
            yard_location: Yard block or bay where the vessel is stored on the hard.

        Returns:
            The new ACTIVE custody revision: work_order_id, revision, previous_revision, hauled_at,
            yard_location, recorded_at (stamped from current_time) and status. Recording again while the
            current revision is ACTIVE is refused with HAULOUT_ALREADY_RECORDED; a VOIDED revision permits
            a later ACTIVE revision at the next revision number.
        """
        try:
            wid = _need_str(work_order_id, "work_order_id")
            hauled = _need_wire_ts(hauled_at, "hauled_at")
            location = _need_str(yard_location, "yard_location")
            work_order = self._get_work_order(wid)
            current = self._current_custody(wid)
            if current is not None and current.status == "ACTIVE":
                raise Refusal(
                    "HAULOUT_ALREADY_RECORDED",
                    f"work order {wid} already has a current ACTIVE custody entry at revision "
                    f"{current.revision} recorded {current.recorded_at}; use amend_custody_entry to correct "
                    "it or void_custody_entry before recording a new one",
                    "work_order_id",
                )
            now = self._now()
            if hauled > now:
                raise Refusal(
                    "INVALID_TIMESTAMP",
                    f"hauled_at {hauled_at!r} is later than current_time {self.config.current_time!r}",
                    "hauled_at",
                )
            opened = _lenient_ts(work_order.opened_at)
            if opened is not None and hauled < opened:
                raise Refusal(
                    "INVALID_TIMESTAMP",
                    f"hauled_at {hauled_at!r} is earlier than the work order opened_at {work_order.opened_at!r}",
                    "hauled_at",
                )
            revision = 1 if current is None else current.revision + 1
            previous: Optional[int] = None if current is None else current.revision
            entry = CustodyEntry(
                work_order_id=wid,
                revision=revision,
                previous_revision=previous,
                hauled_at=hauled_at,
                yard_location=location,
                recorded_at=_fmt_z(now),
                status="ACTIVE",
            )
            self.config.custody_entries[_vkey(wid, revision)] = entry
            return _custody_wire(entry)
        except Refusal as refusal:
            return refusal.payload()

    @tool
    def amend_custody_entry(self, work_order_id: str, hauled_at: str, yard_location: str) -> dict:
        """Correct the yard's custody event time or storage location, preserving the earlier revision.

        Args:
            work_order_id: Work order whose current ACTIVE custody revision is corrected.
            hauled_at: Corrected ISO 8601 UTC timestamp ending in Z of the physical haul-out; not later
                than current_time and not earlier than the work order's opened_at.
            yard_location: Corrected yard block or bay where the vessel is stored on the hard.

        Returns:
            The new ACTIVE custody revision with previous_revision naming the superseded revision. Values
            identical to the current revision return it unchanged as a no-op; list_work_orders shows the
            full custody history. Refuses CUSTODY_NOT_ACTIVE when no current ACTIVE entry exists.
        """
        try:
            wid = _need_str(work_order_id, "work_order_id")
            hauled = _need_wire_ts(hauled_at, "hauled_at")
            location = _need_str(yard_location, "yard_location")
            work_order = self._get_work_order(wid)
            current = self._current_custody(wid)
            if current is None or current.status != "ACTIVE":
                raise Refusal(
                    "CUSTODY_NOT_ACTIVE",
                    f"work order {wid!r} has no current ACTIVE custody entry to correct; record the "
                    "haul-out first or use record_haulout after a void",
                    "work_order_id",
                )
            if current.hauled_at == hauled_at and current.yard_location == location:
                return _custody_wire(current)
            now = self._now()
            if hauled > now:
                raise Refusal(
                    "INVALID_TIMESTAMP",
                    f"hauled_at {hauled_at!r} is later than current_time {self.config.current_time!r}",
                    "hauled_at",
                )
            opened = _lenient_ts(work_order.opened_at)
            if opened is not None and hauled < opened:
                raise Refusal(
                    "INVALID_TIMESTAMP",
                    f"hauled_at {hauled_at!r} is earlier than the work order opened_at {work_order.opened_at!r}",
                    "hauled_at",
                )
            revision = current.revision + 1
            entry = CustodyEntry(
                work_order_id=wid,
                revision=revision,
                previous_revision=current.revision,
                hauled_at=hauled_at,
                yard_location=location,
                recorded_at=_fmt_z(now),
                status="ACTIVE",
            )
            self.config.custody_entries[_vkey(wid, revision)] = entry
            return _custody_wire(entry)
        except Refusal as refusal:
            return refusal.payload()

    @tool
    def void_custody_entry(self, work_order_id: str) -> dict:
        """Void the current custody revision, preserving it so a fresh haul-out can be recorded later.

        Args:
            work_order_id: Work order whose current ACTIVE custody revision is voided.

        Returns:
            The new VOIDED custody revision carrying the superseded hauled_at and yard_location and a
            recorded_at stamped from current_time. Earlier revisions stay readable in list_work_orders, a
            later record_haulout may create a new ACTIVE revision, and current READY reports become stale.
            Refuses CUSTODY_NOT_ACTIVE when no current ACTIVE entry exists.
        """
        try:
            wid = _need_str(work_order_id, "work_order_id")
            self._get_work_order(wid)
            current = self._current_custody(wid)
            if current is None or current.status != "ACTIVE":
                raise Refusal(
                    "CUSTODY_NOT_ACTIVE",
                    f"work order {wid!r} has no current ACTIVE custody entry to void",
                    "work_order_id",
                )
            revision = current.revision + 1
            entry = CustodyEntry(
                work_order_id=wid,
                revision=revision,
                previous_revision=current.revision,
                hauled_at=current.hauled_at,
                yard_location=current.yard_location,
                recorded_at=_fmt_z(self._now()),
                status="VOIDED",
            )
            self.config.custody_entries[_vkey(wid, revision)] = entry
            return _custody_wire(entry)
        except Refusal as refusal:
            return refusal.payload()

    @tool
    def list_work_orders(
        self,
        work_order_id: Optional[str] = None,
        vessel_id: Optional[str] = None,
        haulout_request_id: Optional[str] = None,
    ) -> dict:
        """List yard work orders with their source revision and custody state.

        Args:
            work_order_id: Work-order ID to read; omit to include all work orders.
            vessel_id: Filter by vessel ID, e.g. VSL-0107.
            haulout_request_id: Filter by sourcing haul-out-request ID, e.g. HO-2026-0019.

        Returns:
            items: each row carries work_order_id, haulout_request_id and the absorbed
            haulout_request_revision, copied vessel/owner/slip/length, dates and summary, opened_at,
            amended_at, custody_entry (the current highest custody revision, or null) and custody_history
            (every custody revision ascending, each with revision, previous_revision, hauled_at,
            yard_location, recorded_at and status ACTIVE or VOIDED).
        """
        try:
            wid = _need_str(work_order_id, "work_order_id") if work_order_id is not None else None
            vid = _need_str(vessel_id, "vessel_id") if vessel_id is not None else None
            hid = _need_str(haulout_request_id, "haulout_request_id") if haulout_request_id is not None else None
            items = []
            for work_order in sorted(self.config.work_orders.values(), key=lambda row: row.work_order_id):
                if wid is not None and work_order.work_order_id != wid:
                    continue
                if vid is not None and work_order.vessel_id != vid:
                    continue
                if hid is not None and work_order.haulout_request_id != hid:
                    continue
                items.append(self._work_order_row(work_order))
            return {"items": items}
        except Refusal as refusal:
            return refusal.payload()

    @tool
    def export_part_order(
        self,
        work_order_id: str,
        lines: list,
        requested_ship_date: str,
        part_order_id: Optional[str] = None,
    ) -> dict:
        """Export a versioned part-order wire to MeridianMarineParts for a hauled-out work order.

        Args:
            work_order_id: Work order requesting the parts; it must already have a custody entry.
            lines: Non-empty array of objects, each with line_no (unique positive integer),
                part_number from list_parts, quantity (integer >= 1) and unit "ea". Descriptions
                are derived from the yard parts lookup.
            requested_ship_date: Requested shipment date, YYYY-MM-DD, in America/New_York.
            part_order_id: Existing part-order ID to correct; omit to allocate the next PO-2026-####
                as revision 1 with previous_revision null. A locally voided part order accepts no further
                revisions; export a new part_order_id under the correct work order instead.

        Returns:
            The exact part-order wire record (lines sorted by line_no, ordered_at retained across
            corrections). An identical correction returns the current record unchanged.
        """
        try:
            wid = _need_str(work_order_id, "work_order_id")
            requested = _need_date(requested_ship_date, "requested_ship_date").isoformat()
            work_order = self._get_work_order(wid)
            self._require_active_custody(wid)
            normalised = self._normalise_part_lines(lines)

            if part_order_id is None:
                ordered_at = _fmt_z(self._now())
                poid = self._allocate(PART_ORDER_PREFIX, PART_ORDER_BASE, self._taken_part_order_numbers())
                revision = 1
                previous: Optional[int] = None
            else:
                poid = _need_str(part_order_id, "part_order_id")
                versions = self._part_order_versions(poid)
                if not versions:
                    raise Refusal(
                        "PART_ORDER_NOT_FOUND",
                        f"part order {poid!r} is not held; omit part_order_id to create a new order",
                        "part_order_id",
                    )
                current = _latest(versions)
                if current.local_status == "VOIDED":
                    raise Refusal(
                        "PART_ORDER_VOIDED",
                        f"part order {poid} was locally voided at {current.voided_at}; export a corrected "
                        "order under a new part_order_id for the correct work order",
                        "part_order_id",
                    )
                if current.work_order_id != wid:
                    raise Refusal(
                        "WORK_ORDER_MISMATCH",
                        f"part order {poid} belongs to work order {current.work_order_id!r}, not {wid!r}",
                        "work_order_id",
                    )
                if [line.model_dump() for line in current.lines] == [line.model_dump() for line in normalised] and current.requested_ship_date == requested:
                    return _part_order_wire(current)
                ordered_at = current.ordered_at
                revision = current.revision + 1
                previous = current.revision

            ordered = _lenient_ts(ordered_at)
            if ordered is not None:
                local_date = _ny_local_date(ordered)
                if _need_date(requested, "requested_ship_date") < local_date:
                    raise Refusal(
                        "INVALID_DATE",
                        f"requested_ship_date {requested} is before the America/New_York date "
                        f"{local_date.isoformat()} of ordered_at",
                        "requested_ship_date",
                    )

            record = PartOrder(
                part_order_id=poid,
                revision=revision,
                previous_revision=previous,
                work_order_id=wid,
                vessel_id=work_order.vessel_id,
                lines=normalised,
                requested_ship_date=requested,
                ordered_at=ordered_at,
            )
            self.config.part_orders[_vkey(poid, revision)] = record
            return _part_order_wire(record)
        except Refusal as refusal:
            return refusal.payload()

    @tool
    def list_part_orders(
        self,
        part_order_id: Optional[str] = None,
        work_order_id: Optional[str] = None,
        revision: Optional[int] = None,
    ) -> dict:
        """List exported part-order revisions with currentness.

        Args:
            part_order_id: Business ID to read, e.g. PO-2026-0187; omit to list current orders.
            work_order_id: Filter by the work order that requested the parts.
            revision: Specific revision to read; requires part_order_id.

        Returns:
            items: each row carries every wire key (part_order_id, revision, previous_revision,
            work_order_id, vessel_id, lines, requested_ship_date, ordered_at) plus is_current, true only
            for the highest held revision of that ID, and the yard-local local_status (ACTIVE or VOIDED)
            with voided_at or null.
        """
        try:
            selected = None
            if revision is not None:
                selected = _need_int(revision, "revision", 1)
                if part_order_id is None:
                    raise Refusal(
                        "INVALID_ARGUMENT",
                        "revision may be supplied only together with part_order_id",
                        "revision",
                    )
            wid = _need_str(work_order_id, "work_order_id") if work_order_id is not None else None
            rows: List[PartOrder] = []
            if part_order_id is not None:
                poid = _need_str(part_order_id, "part_order_id")
                rows = self._part_order_versions(poid)
                if selected is not None:
                    rows = [row for row in rows if row.revision == selected]
            else:
                for poid in sorted({row.part_order_id for row in self.config.part_orders.values()}):
                    current = _latest(self._part_order_versions(poid))
                    if current is not None:
                        rows.append(current)
            items = []
            for row in rows:
                if wid is not None and row.work_order_id != wid:
                    continue
                current = _latest(self._part_order_versions(row.part_order_id))
                item = _part_order_wire(row)
                item["is_current"] = current is not None and current.revision == row.revision
                item["local_status"] = current.local_status if current is not None else row.local_status
                item["voided_at"] = current.voided_at if current is not None else row.voided_at
                items.append(item)
            return {"items": items}
        except Refusal as refusal:
            return refusal.payload()

    @tool
    def void_part_order(self, part_order_id: str) -> dict:
        """Retire a part order locally without changing the exported wire or inventing a status field.

        Args:
            part_order_id: Part-order ID to retire, e.g. PO-2026-0187; typically an order sent against
                the wrong work order.

        Returns:
            The local part-order record: every wire field of its current revision plus local_status
            VOIDED and voided_at stamped from current_time. An already-voided order returns unchanged as a
            successful no-op. The voided order stays readable and is excluded from readiness backorder
            checks; further revisions of that ID are refused with PART_ORDER_VOIDED.
        """
        try:
            poid = _need_str(part_order_id, "part_order_id")
            versions = self._part_order_versions(poid)
            if not versions:
                raise Refusal(
                    "PART_ORDER_NOT_FOUND",
                    f"part order {poid!r} is not held by the yard",
                    "part_order_id",
                )
            current = _latest(versions)
            if current.local_status != "VOIDED":
                current.local_status = "VOIDED"
                current.voided_at = _fmt_z(self._now())
                self.config.part_orders[_vkey(poid, current.revision)] = current
            item = _part_order_wire(current)
            item["local_status"] = current.local_status
            item["voided_at"] = current.voided_at
            return item
        except Refusal as refusal:
            return refusal.payload()

    @tool
    def import_shipment_confirmation(
        self,
        shipment_id: str,
        revision: int,
        previous_revision: Optional[int],
        part_order_id: str,
        part_order_revision: int,
        carrier: str,
        tracking_number: str,
        status: Literal["SHIPPED", "PARTIAL", "VOIDED"],
        shipped_at: str,
        lines: list,
    ) -> dict:
        """Import MeridianMarineParts' versioned shipment confirmation with dispatch and backorder values.

        Args:
            shipment_id: Business ID fixed across revisions, e.g. SHP-2026-0331.
            revision: Integer revision starting at 1.
            previous_revision: Predecessor revision of the same shipment_id; null only for revision 1.
            part_order_id: Part-order business ID this shipment fulfils.
            part_order_revision: Held part-order revision fulfilled; may be older than the current one.
            carrier: Carrier name exactly as supplied, such as UPS.
            tracking_number: Carrier tracking number exactly as supplied.
            status: SHIPPED, PARTIAL or VOIDED. VOIDED is terminal for that revision only.
            shipped_at: ISO 8601 UTC timestamp ending in Z, not later than current_time and not
                earlier than the fulfilled order revision's ordered_at.
            lines: Array of objects with line_no, part_number (both matching the fulfilled order
                revision), quantity_shipped (>= 0), quantity_backordered (>= 0) and unit "ea".
                SHIPPED requires all backorders zero; PARTIAL requires at least one positive
                backorder; VOIDED may send an empty array.

        Returns:
            The stored wire record with all ten wire keys, verbatim. An already-held revision
            returns DUPLICATE_IMPORT (identical) or REVISION_CONFLICT (different content).
        """
        try:
            sid = _need_str(shipment_id, "shipment_id")
            rev = _need_int(revision, "revision", 1)
            previous = _need_prev_revision(previous_revision, rev)
            poid = _need_str(part_order_id, "part_order_id")
            porev = _need_int(part_order_revision, "part_order_revision", 1)
            carrier_name = _need_str(carrier, "carrier")
            tracking = _need_str(tracking_number, "tracking_number")
            if status not in ("SHIPPED", "PARTIAL", "VOIDED"):
                raise Refusal(
                    "INVALID_STATUS",
                    "status must be SHIPPED, PARTIAL or VOIDED",
                    "status",
                )
            shipped = _need_wire_ts(shipped_at, "shipped_at")

            order_versions = self._part_order_versions(poid)
            if not order_versions:
                raise Refusal(
                    "PART_ORDER_NOT_FOUND",
                    f"part order {poid!r} is not held; the yard must export it before a shipment can fulfil it",
                    "part_order_id",
                )
            order = next((row for row in order_versions if row.revision == porev), None)
            if order is None:
                raise Refusal(
                    "PART_ORDER_REVISION_NOT_FOUND",
                    f"part order {poid} revision {porev} is not held",
                    "part_order_revision",
                )
            now = self._now()
            if shipped > now:
                raise Refusal(
                    "INVALID_TIMESTAMP",
                    f"shipped_at {shipped_at!r} is later than current_time {self.config.current_time!r}",
                    "shipped_at",
                )
            ordered = _lenient_ts(order.ordered_at)
            if ordered is not None and shipped < ordered:
                raise Refusal(
                    "INVALID_TIMESTAMP",
                    f"shipped_at {shipped_at!r} is earlier than the fulfilled order revision ordered_at "
                    f"{order.ordered_at!r}",
                    "shipped_at",
                )

            if not isinstance(lines, list):
                raise Refusal("INVALID_LINES", "lines must be an array of line objects", "lines")
            order_lines = {line.line_no: line for line in order.lines}
            shipment_lines: List[ShipmentLine] = []
            seen: List[int] = []
            for index, raw in enumerate(lines):
                where = f"lines[{index}]"
                if not isinstance(raw, dict):
                    raise Refusal("INVALID_LINES", f"{where} must be an object", "lines")
                line_no = _need_int(raw.get("line_no"), f"{where}.line_no", 1)
                if line_no in seen:
                    raise Refusal("DUPLICATE_LINE_NO", f"{where}.line_no {line_no} appears more than once", "lines")
                seen.append(line_no)
                source_line = order_lines.get(line_no)
                if source_line is None:
                    raise Refusal(
                        "LINE_MISMATCH",
                        f"{where}.line_no {line_no} is not on part order {poid} revision {porev}",
                        "lines",
                    )
                part_number = _need_str(raw.get("part_number"), f"{where}.part_number")
                if part_number != source_line.part_number:
                    raise Refusal(
                        "LINE_MISMATCH",
                        f"{where}.part_number {part_number!r} does not match part order line {line_no} "
                        f"({source_line.part_number!r})",
                        "lines",
                    )
                unit = raw.get("unit")
                if not isinstance(unit, str) or unit != source_line.unit:
                    raise Refusal(
                        "INVALID_UNIT",
                        f"{where}.unit must be {source_line.unit!r}",
                        "lines",
                    )
                shipped_qty = _need_int(raw.get("quantity_shipped"), f"{where}.quantity_shipped", 0)
                backordered_qty = _need_int(raw.get("quantity_backordered"), f"{where}.quantity_backordered", 0)
                shipment_lines.append(
                    ShipmentLine(
                        line_no=line_no,
                        part_number=part_number,
                        quantity_shipped=shipped_qty,
                        quantity_backordered=backordered_qty,
                        unit=source_line.unit,
                    )
                )
            shipment_lines.sort(key=lambda line: line.line_no)

            if status == "VOIDED":
                pass
            else:
                if not shipment_lines:
                    raise Refusal(
                        "INVALID_LINES",
                        f"status {status} requires at least one shipment line",
                        "lines",
                    )
                if status == "SHIPPED" and any(line.quantity_backordered > 0 for line in shipment_lines):
                    raise Refusal(
                        "INVALID_LINE_STATUS",
                        "status SHIPPED requires every quantity_backordered to be 0",
                        "lines",
                    )
                if status == "PARTIAL" and not any(line.quantity_backordered > 0 for line in shipment_lines):
                    raise Refusal(
                        "INVALID_LINE_STATUS",
                        "status PARTIAL requires at least one line with quantity_backordered greater than 0",
                        "lines",
                    )

            wire = {
                "shipment_id": sid,
                "revision": rev,
                "previous_revision": previous,
                "part_order_id": poid,
                "part_order_revision": porev,
                "carrier": carrier_name,
                "tracking_number": tracking,
                "status": status,
                "shipped_at": shipped_at,
                "lines": [
                    {
                        "line_no": line.line_no,
                        "part_number": line.part_number,
                        "quantity_shipped": line.quantity_shipped,
                        "quantity_backordered": line.quantity_backordered,
                        "unit": line.unit,
                    }
                    for line in shipment_lines
                ],
            }

            held = self._shipment_versions(sid)
            by_revision = {row.revision: row for row in held}
            if rev in by_revision:
                if _shipment_wire(by_revision[rev]) == wire:
                    raise Refusal(
                        "DUPLICATE_IMPORT",
                        f"Shipment {sid} revision {rev} is already held",
                        "shipment_id",
                    )
                raise Refusal(
                    "REVISION_CONFLICT",
                    f"Shipment {sid} revision {rev} is already held with different content",
                    "shipment_id",
                )
            for row in held:
                for field in ("part_order_id", "part_order_revision"):
                    if getattr(row, field) != wire[field]:
                        raise Refusal(
                            "REFERENCE_CHANGE_NOT_ALLOWED",
                            f"shipment {sid} fixes {field} at {getattr(row, field)!r} across revisions; "
                            f"revision {rev} carries {wire[field]!r}",
                            field,
                        )

            record = ReceivedShipmentConfirmation(
                shipment_id=sid,
                revision=rev,
                previous_revision=previous,
                part_order_id=poid,
                part_order_revision=porev,
                carrier=carrier_name,
                tracking_number=tracking,
                status=status,
                shipped_at=shipped_at,
                lines=shipment_lines,
            )
            self.config.received_shipment_confirmations[_vkey(sid, rev)] = record
            self._record_shipment_envelope(_shipment_wire(record))
            return _shipment_wire(record)
        except Refusal as refusal:
            return refusal.payload()

    @tool
    def list_shipment_confirmations(
        self,
        shipment_id: Optional[str] = None,
        part_order_id: Optional[str] = None,
        revision: Optional[int] = None,
    ) -> dict:
        """List stored shipment confirmations with currentness and chain gaps.

        Args:
            shipment_id: Business ID to read, e.g. SHP-2026-0331; omit to list current shipments.
            part_order_id: Filter by the part order the shipment fulfils.
            revision: Specific revision to read; requires shipment_id.

        Returns:
            items: each row carries every wire key (including part_order_revision, carrier,
            tracking_number, status and per-line shipped/backordered quantities) plus is_current
            and missing_revisions, the revision numbers absent below the highest held one.
        """
        try:
            selected = None
            if revision is not None:
                selected = _need_int(revision, "revision", 1)
                if shipment_id is None:
                    raise Refusal(
                        "INVALID_ARGUMENT",
                        "revision may be supplied only together with shipment_id",
                        "revision",
                    )
            poid = _need_str(part_order_id, "part_order_id") if part_order_id is not None else None
            rows: List[ReceivedShipmentConfirmation] = []
            if shipment_id is not None:
                sid = _need_str(shipment_id, "shipment_id")
                rows = self._shipment_versions(sid)
                if selected is not None:
                    rows = [row for row in rows if row.revision == selected]
            else:
                for sid in sorted(
                    {row.shipment_id for row in self.config.received_shipment_confirmations.values()}
                ):
                    current = _latest(self._shipment_versions(sid))
                    if current is not None:
                        rows.append(current)
            items = []
            for row in rows:
                if poid is not None and row.part_order_id != poid:
                    continue
                all_versions = self._shipment_versions(row.shipment_id)
                current = _latest(all_versions)
                item = _shipment_wire(row)
                item["is_current"] = current is not None and current.revision == row.revision
                item["missing_revisions"] = _gaps(all_versions)
                items.append(item)
            return {"items": items}
        except Refusal as refusal:
            return refusal.payload()

    @tool
    def export_launch_readiness(
        self,
        work_order_id: str,
        readiness: Literal["READY", "NOT_READY", "WITHDRAWN"],
        launch_date: str,
        outstanding_items: List[str],
        inspected_at: str,
        launch_readiness_id: Optional[str] = None,
    ) -> dict:
        """Export the yard's versioned launch-readiness judgment to SablePointMarina.

        Args:
            work_order_id: Work order the judgment covers; READY and NOT_READY require a current ACTIVE
                custody entry, WITHDRAWN does not.
            readiness: READY, NOT_READY or WITHDRAWN. READY needs no outstanding items and no open
                backorder; NOT_READY needs at least one outstanding item; WITHDRAWN is allowed only
                on revisions after revision 1 and is terminal for that revision only.
            launch_date: Target launch date, YYYY-MM-DD, in America/New_York; never null. Changing it
                requires the immediately prior revision to be WITHDRAWN.
            outstanding_items: Array of short strings describing blocking work items; empty for READY.
            inspected_at: ISO 8601 UTC timestamp ending in Z, not later than current_time, not earlier
                than the custody hauled_at nor the prior revision's inspected_at.
            launch_readiness_id: Existing report ID to correct or withdraw; omit to allocate the next
                LR-2026-#### as revision 1 with previous_revision null.

        Returns:
            The exact launch-readiness wire record (vessel_id and haulout_request_id derived from the
            work order). An identical correction returns the current record unchanged.
        """
        try:
            wid = _need_str(work_order_id, "work_order_id")
            if readiness not in ("READY", "NOT_READY", "WITHDRAWN"):
                raise Refusal("INVALID_READINESS", "readiness must be READY, NOT_READY or WITHDRAWN", "readiness")
            launch = _need_date(launch_date, "launch_date").isoformat()
            items = _need_str_list(outstanding_items, "outstanding_items")
            inspected = _need_wire_ts(inspected_at, "inspected_at")
            work_order = self._get_work_order(wid)
            now = self._now()
            if inspected > now:
                raise Refusal(
                    "INVALID_TIMESTAMP",
                    f"inspected_at {inspected_at!r} is later than current_time {self.config.current_time!r}",
                    "inspected_at",
                )
            if readiness != "WITHDRAWN":
                custody = self._require_active_custody(wid)
                hauled = _lenient_ts(custody.hauled_at)
                if hauled is not None and inspected < hauled:
                    raise Refusal(
                        "INSPECTION_BEFORE_HAULOUT",
                        f"inspected_at {inspected_at!r} is earlier than the current ACTIVE custody hauled_at "
                        f"{custody.hauled_at!r}",
                        "inspected_at",
                    )

            if launch_readiness_id is None:
                if readiness == "WITHDRAWN":
                    raise Refusal(
                        "WITHDRAWAL_NOT_ALLOWED",
                        "a new launch-readiness report cannot be WITHDRAWN; export NOT_READY or READY first",
                        "readiness",
                    )
                lid = self._allocate(READINESS_PREFIX, READINESS_BASE, self._taken_readiness_numbers())
                revision = 1
                previous: Optional[int] = None
            else:
                lid = _need_str(launch_readiness_id, "launch_readiness_id")
                versions = self._readiness_versions(lid)
                if not versions:
                    raise Refusal(
                        "LAUNCH_READINESS_NOT_FOUND",
                        f"launch-readiness report {lid!r} is not held; omit launch_readiness_id to create one",
                        "launch_readiness_id",
                    )
                current = _latest(versions)
                if current.work_order_id != wid:
                    raise Refusal(
                        "WORK_ORDER_MISMATCH",
                        f"launch-readiness report {lid} covers work order {current.work_order_id!r}, not {wid!r}",
                        "work_order_id",
                    )
                prior_inspected = _lenient_ts(current.inspected_at)
                if prior_inspected is not None and inspected < prior_inspected:
                    raise Refusal(
                        "INVALID_TIMESTAMP",
                        f"inspected_at {inspected_at!r} is earlier than revision {current.revision} "
                        f"inspected_at {current.inspected_at!r}",
                        "inspected_at",
                    )
                if (
                    current.readiness == readiness
                    and current.launch_date == launch
                    and list(current.outstanding_items) == items
                    and current.inspected_at == inspected_at
                ):
                    return _readiness_wire(current)
                if launch != current.launch_date and current.readiness != "WITHDRAWN":
                    raise Refusal(
                        "DATE_CORRECTION_REQUIRES_WITHDRAWAL",
                        f"launch_date can change to {launch} only after revision {current.revision} is "
                        f"WITHDRAWN; export WITHDRAWN first",
                        "launch_date",
                    )
                if current.readiness == "READY" and readiness == "NOT_READY":
                    raise Refusal(
                        "WITHDRAWAL_REQUIRED",
                        f"revision {current.revision} is READY; export WITHDRAWN before reporting NOT_READY",
                        "readiness",
                    )
                revision = current.revision + 1
                previous = current.revision

            if readiness == "READY":
                if items:
                    raise Refusal(
                        "OUTSTANDING_ITEMS",
                        f"READY requires outstanding_items to be empty; received {items}",
                        "outstanding_items",
                    )
                if self._has_open_backorder(wid):
                    raise Refusal(
                        "BACKORDER_OUTSTANDING",
                        f"work order {wid} still has a current shipment confirmation with a PARTIAL status "
                        "or a positive backordered quantity",
                        "work_order_id",
                    )
            elif readiness == "NOT_READY" and not items:
                raise Refusal(
                    "OUTSTANDING_ITEMS_REQUIRED",
                    "NOT_READY requires at least one outstanding item describing the blocking work",
                    "outstanding_items",
                )

            record = LaunchReadinessReport(
                launch_readiness_id=lid,
                revision=revision,
                previous_revision=previous,
                vessel_id=work_order.vessel_id,
                haulout_request_id=work_order.haulout_request_id,
                work_order_id=wid,
                readiness=readiness,
                launch_date=launch,
                outstanding_items=items,
                inspected_at=inspected_at,
            )
            self.config.launch_readiness_reports[_vkey(lid, revision)] = record
            return _readiness_wire(record)
        except Refusal as refusal:
            return refusal.payload()

    @tool
    def list_launch_readiness_reports(
        self,
        launch_readiness_id: Optional[str] = None,
        work_order_id: Optional[str] = None,
        revision: Optional[int] = None,
    ) -> dict:
        """List the yard's launch-readiness revisions with currentness and staleness.

        Args:
            launch_readiness_id: Business ID to read, e.g. LR-2026-0042; omit to list current reports.
            work_order_id: Filter by the work order the report covers.
            revision: Specific revision to read; requires launch_readiness_id.

        Returns:
            items: each row carries every wire key plus is_current and is_stale. A current READY report is
            stale when a live part order still has an open backorder, the work order was amended after its
            inspected_at, or custody is not currently ACTIVE / was hauled after its inspected_at.
            stale_reason lists those marker causes comma-separated, or null when nothing is stale.
        """
        try:
            selected = None
            if revision is not None:
                selected = _need_int(revision, "revision", 1)
                if launch_readiness_id is None:
                    raise Refusal(
                        "INVALID_ARGUMENT",
                        "revision may be supplied only together with launch_readiness_id",
                        "revision",
                    )
            wid = _need_str(work_order_id, "work_order_id") if work_order_id is not None else None
            rows: List[LaunchReadinessReport] = []
            if launch_readiness_id is not None:
                lid = _need_str(launch_readiness_id, "launch_readiness_id")
                rows = self._readiness_versions(lid)
                if selected is not None:
                    rows = [row for row in rows if row.revision == selected]
            else:
                for lid in sorted(
                    {row.launch_readiness_id for row in self.config.launch_readiness_reports.values()}
                ):
                    current = _latest(self._readiness_versions(lid))
                    if current is not None:
                        rows.append(current)
            items = []
            for row in rows:
                if wid is not None and row.work_order_id != wid:
                    continue
                current = _latest(self._readiness_versions(row.launch_readiness_id))
                is_current = current is not None and current.revision == row.revision
                reason = self._stale_reason(row) if is_current else None
                item = _readiness_wire(row)
                item["is_current"] = is_current
                item["is_stale"] = reason is not None
                item["stale_reason"] = reason
                items.append(item)
            return {"items": items}
        except Refusal as refusal:
            return refusal.payload()

    @tool
    def list_parts(self, query: Optional[str] = None) -> dict:
        """List the yard's part-number lookup used to build part-order lines.

        Args:
            query: Optional case-insensitive text matched against part_number or description;
                omit to return the whole lookup.

        Returns:
            items: each entry carries part_number, description and unit ("ea"). This is a lookup
            of the distributor's catalog, not stock and not an eligibility list.
        """
        try:
            needle = None
            if query is not None:
                needle = _need_str(query, "query").lower()
            items = []
            for part_number in sorted(self.config.parts_catalog):
                entry = self.config.parts_catalog[part_number]
                if needle is not None and needle not in part_number.lower() and needle not in entry.description.lower():
                    continue
                items.append(
                    {
                        "part_number": entry.part_number,
                        "description": entry.description,
                        "unit": entry.unit,
                    }
                )
            return {"items": items}
        except Refusal as refusal:
            return refusal.payload()


TOOL_CLASS = TidewaterBoatyard
