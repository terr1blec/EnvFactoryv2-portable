"""StarlineRides - ride-safety director console for the 2026 Sauk Valley RiverFest midway.

Owns ride units, assembly, maintenance and repair evidence; imports the festival site
permit, submits and withdraws versioned inspection requests, imports Illinois inspection
results, orders defect-driven repair parts, receives shipments and parts, and records
repairs. It never issues operating authority.
"""

import re
from datetime import date, datetime
from typing import Annotated, Dict, List, Literal, Optional, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

EVENT_ID = "FEST-SV-2026"
OPERATOR_ID = "OP-STAR-014"
MIDWAY_AREA = "MIDWAY-NORTH"
DEFAULT_TIME_ZONE = "America/Chicago"
DEFAULT_CURRENT_TIME = "2026-07-06T14:00:00+00:00"

_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# --------------------------------------------------------------------------------------
# input helpers / refusal envelope
# --------------------------------------------------------------------------------------
class _Refusal(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"error": error}


def _req_str(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("validation_error", f"{field} must be a non-empty string; received {value!r}", field)
    return value


def _opt_str(value, field: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise _Refusal("validation_error", f"{field} must be a string or null; received {value!r}", field)
    return value


def _req_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal(
            "validation_error",
            f"{field} must be a JSON integer (not a string or boolean); received {value!r}",
            field,
        )
    if minimum is not None and value < minimum:
        raise _Refusal("validation_error", f"{field} must be at least {minimum}; received {value!r}", field)
    return value


def _req_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("validation_error", f"{field} must be a boolean true/false; received {value!r}", field)
    return value


def _iso(value, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(
            "validation_error",
            f"{field} must be a timezone-aware ISO 8601 instant such as 2026-07-10T15:20:00Z; received {value!r}",
            field,
        )
    text = value.strip()
    candidate = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        moment = datetime.fromisoformat(candidate)
    except ValueError:
        raise _Refusal(
            "validation_error",
            f"{field} must be a timezone-aware ISO 8601 instant such as 2026-07-10T15:20:00Z; received {value!r}",
            field,
        )
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise _Refusal("validation_error", f"{field} must include a timezone offset; received {value!r}", field)
    return moment


def _cal_date(value, field: str) -> date:
    if not isinstance(value, str) or not _DATE_PATTERN.match(value):
        raise _Refusal(
            "validation_error",
            f"{field} must be a calendar date formatted YYYY-MM-DD; received {value!r}",
            field,
        )
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Refusal("validation_error", f"{field} is not a real calendar date; received {value!r}", field)


def _alloc_id(existing_keys, prefix: str) -> str:
    highest = 0
    for key in existing_keys:
        if key.startswith(prefix + "-"):
            suffix = key[len(prefix) + 1:]
            if suffix.isdigit():
                highest = max(highest, int(suffix))
    return f"{prefix}-{highest + 1:04d}"


# --------------------------------------------------------------------------------------
# database schema
# --------------------------------------------------------------------------------------
class RideUnit(BaseModel):
    ride_id: str = Field(default="", description="Stable ride identifier: RIDE-101, RIDE-102 or RIDE-103.")
    ride_name: str = Field(default="", description="Ride display name carried verbatim into the inspection-request wire.")
    manufacturer: str = Field(default="", description="Manufacturer name carried verbatim into the inspection request.")
    serial_number: str = Field(default="", description="Evidence-grade true serial number carried into the inspection request.")


class InspectionDefect(BaseModel):
    defect_code: str = Field(default="", description="Defect code exactly as issued by IllinoisRideSafety.")
    description: str = Field(default="", description="Defect description exactly as issued by IllinoisRideSafety.")
    severity: Literal["MINOR", "MAJOR", "CRITICAL"] = Field(default="MINOR", description="Authority defect severity.")


class SitePermitReceipt(BaseModel):
    site_permit_id: str = Field(default="", description="Site-permit business identifier, SVP-2026-0014 in the opening record.")
    version: int = Field(default=1, ge=1, strict=True, description="Site-permit version; highest version for the same id is current.")
    event_id: str = Field(default=EVENT_ID, description="Shared event identifier.")
    operator_id: str = Field(default=OPERATOR_ID, description="Shared operator identifier.")
    midway_area: str = Field(default=MIDWAY_AREA, description="Midway area identifier, MIDWAY-NORTH.")
    ride_ids: List[str] = Field(default_factory=list, description="Ride IDs covered by the site permit.")
    setup_start: str = Field(default="", description="Timezone-aware instant when permitted setup begins.")
    setup_end: str = Field(default="", description="Timezone-aware instant when permitted setup ends.")
    operating_start: str = Field(default="", description="Timezone-aware instant when the operating window begins.")
    operating_end: str = Field(default="", description="Timezone-aware instant when the operating window ends.")
    electrical_service: str = Field(default="", description="Descriptive electrical-service string.")
    status: Literal["ISSUED", "WITHDRAWN"] = Field(default="ISSUED", description="ISSUED or WITHDRAWN; WITHDRAWN is terminal.")
    issued_at: str = Field(default="", description="Timezone-aware instant when the festival issued this version.")
    received_at: str = Field(default=DEFAULT_CURRENT_TIME, description="Local receipt instant, equal to current_time on import.")


class RideAssembly(BaseModel):
    assembly_id: str = Field(default="", description="Local assembly identifier assigned by save_ride_assembly.")
    ride_id: str = Field(default="", description="Ride being assembled.")
    site_permit_id: str = Field(default="", description="Site permit under which assembly is recorded.")
    site_permit_version: int = Field(default=1, ge=1, strict=True, description="Site-permit version captured when assembly is recorded.")
    assembly_completed_at: str = Field(default="", description="Timezone-aware instant of completed assembly.")
    assembled_by: str = Field(default="", description="Assembling attendant or supervisor identifier.")
    manual_reference: str = Field(default="", description="Manufacturer construction-manual revision or written step-procedure reference.")
    parts_visually_inspected: bool = Field(default=False, strict=True, description="Confirmation that parts were visually inspected and worn parts rejected.")
    fasteners_rechecked: bool = Field(default=False, strict=True, description="Confirmation that fasteners were re-checked after assembly.")
    blocking_leveling_confirmed: bool = Field(default=False, strict=True, description="Confirmation that blocking, leveling and alignment were checked.")
    status: Literal["ACTIVE", "VOIDED"] = Field(default="ACTIVE", description="ACTIVE or VOIDED; a VOIDED assembly cannot support a request.")
    void_reason: Optional[str] = Field(default=None, description="Reason supplied when the assembly was voided; null while ACTIVE.")


class InspectionRequestVersion(BaseModel):
    request_id: str = Field(default="", description="Operational inspection-request identifier.")
    version: int = Field(default=0, ge=0, strict=True, description="0 for an unsent draft; 1 or higher for exported versions.")
    event_id: str = Field(default=EVENT_ID, description="Shared event identifier.")
    operator_id: str = Field(default=OPERATOR_ID, description="Shared operator identifier.")
    ride_id: str = Field(default="", description="Ride to be inspected.")
    ride_name: str = Field(default="", description="Ride name derived from the ride unit.")
    manufacturer: str = Field(default="", description="Manufacturer derived from the ride unit.")
    serial_number: str = Field(default="", description="True serial number derived from the ride unit.")
    assembly_completed_at: str = Field(default="", description="Assembly completion instant derived from the cited assembly.")
    requested_inspection_date: str = Field(default="", description="Calendar date in America/Chicago requested for inspection.")
    reason: Literal["INITIAL", "REINSPECTION"] = Field(default="INITIAL", description="INITIAL or REINSPECTION.")
    prior_inspection_id: Optional[str] = Field(default=None, description="Prior received inspection_id for REINSPECTION; null for INITIAL.")
    status: Literal["DRAFT", "SUBMITTED", "WITHDRAWN"] = Field(default="DRAFT", description="DRAFT locally, or SUBMITTED/WITHDRAWN on the wire.")
    submitted_at: Optional[str] = Field(default=None, description="Instant of the original submission; null for a draft.")
    source_assembly_id: str = Field(default="", description="Local assembly record supporting the request; not part of the wire.")


class InspectionResultReceipt(BaseModel):
    inspection_id: str = Field(default="", description="Authority inspection identifier; a correction keeps it.")
    permit_id: str = Field(default="", description="Stable operating-permit identifier supplied by IllinoisRideSafety.")
    permit_version: int = Field(default=1, ge=1, strict=True, description="Operating-permit version; highest for the permit_id is current.")
    event_id: str = Field(default=EVENT_ID, description="Shared event identifier.")
    operator_id: str = Field(default=OPERATOR_ID, description="Shared operator identifier.")
    ride_id: str = Field(default="", description="Ride covered by the result.")
    request_id: str = Field(default="", description="Inspection request cited by the result.")
    request_version: int = Field(default=1, ge=1, strict=True, description="Inspection request version cited by the result.")
    status: Literal["PASS", "FAIL", "VOID"] = Field(default="FAIL", description="Authority decision: PASS, FAIL or VOID.")
    defects: List[InspectionDefect] = Field(default_factory=list, description="Always an array; empty for PASS.")
    inspected_at: str = Field(default="", description="Timezone-aware instant of inspection.")
    permit_expires_at: Optional[str] = Field(default=None, description="Authority-set expiry instant for PASS; null for FAIL or VOID.")
    inspector_id: str = Field(default="", description="Illinois inspector identifier.")
    notes: Optional[str] = Field(default=None, description="Authority notes string or null.")
    received_at: str = Field(default=DEFAULT_CURRENT_TIME, description="Local receipt instant, equal to current_time.")
    request_was_current_at_receipt: bool = Field(default=False, strict=True, description="True when the cited request version was the highest stored version on receipt.")


class PartOrderVersion(BaseModel):
    order_id: str = Field(default="", description="Operational part-order identifier.")
    version: int = Field(default=0, ge=0, strict=True, description="0 for an unsent draft; 1 or higher for exported versions.")
    operator_id: str = Field(default=OPERATOR_ID, description="Shared operator identifier.")
    ride_id: str = Field(default="", description="Ride whose FAIL defect drives the order.")
    inspection_id: str = Field(default="", description="Received FAIL inspection cited by the order.")
    defect_code: str = Field(default="", description="Exact defect_code from the cited FAIL result.")
    part_number: str = Field(default="", description="Repair-part number supplied by the operator.")
    description: str = Field(default="", description="Part description supplied by the operator.")
    quantity: int = Field(default=1, ge=1, strict=True, description="Positive integer quantity ordered.")
    unit: Literal["each"] = Field(default="each", description="Always each.")
    requested_ship_date: str = Field(default="", description="Calendar date in America/Chicago requested for shipment.")
    status: Literal["DRAFT", "ORDERED", "CANCELLED"] = Field(default="DRAFT", description="DRAFT locally, or ORDERED/CANCELLED on the wire.")
    ordered_at: Optional[str] = Field(default=None, description="Instant of the original order; null for a draft.")


class ShipmentConfirmationReceipt(BaseModel):
    shipment_id: str = Field(default="", description="Supplier shipment identifier.")
    shipment_version: int = Field(default=1, ge=1, strict=True, description="Shipment version; highest for the shipment_id is current.")
    order_id: str = Field(default="", description="Part-order identifier the supplier acted on.")
    order_version: int = Field(default=1, ge=1, strict=True, description="Specific order version the supplier acted on.")
    operator_id: str = Field(default=OPERATOR_ID, description="Shared operator identifier.")
    part_number: str = Field(default="", description="Part number shipped; must match the cited order version.")
    quantity_shipped: int = Field(default=0, ge=0, strict=True, description="Non-negative integer; 0 for CANCELLED or VOID.")
    serial_lot: Optional[str] = Field(default=None, description="Serial or lot value, or null when the part is not serialized or lot-controlled.")
    carrier: Optional[str] = Field(default=None, description="Carrier for SHIPPED or PARTIAL; null for CANCELLED or VOID.")
    tracking_number: Optional[str] = Field(default=None, description="Tracking number for SHIPPED or PARTIAL; null for CANCELLED or VOID.")
    ship_date: Optional[str] = Field(default=None, description="Calendar date in America/Chicago for SHIPPED or PARTIAL; null otherwise.")
    estimated_delivery_date: Optional[str] = Field(default=None, description="Calendar date in America/Chicago for SHIPPED or PARTIAL; null otherwise.")
    status: Literal["SHIPPED", "PARTIAL", "CANCELLED", "VOID"] = Field(default="SHIPPED", description="Shipment status.")
    received_at: str = Field(default=DEFAULT_CURRENT_TIME, description="Local receipt instant, equal to current_time.")


class PartReceipt(BaseModel):
    receipt_id: str = Field(default="", description="Local receipt identifier assigned by record_part_receipt.")
    shipment_id: str = Field(default="", description="Shipment confirmation cited by the receipt.")
    shipment_version: int = Field(default=1, ge=1, strict=True, description="Specific shipment version received.")
    order_id: str = Field(default="", description="Part-order identifier behind the shipment.")
    part_number: str = Field(default="", description="Part number received, derived from the shipment confirmation.")
    quantity_received: int = Field(default=1, ge=1, strict=True, description="Positive quantity physically received.")
    serial_lot: Optional[str] = Field(default=None, description="Serial or lot value matching the shipment, or null.")
    received_at: str = Field(default="", description="Timezone-aware instant of physical receipt.")
    condition_notes: Optional[str] = Field(default=None, description="Optional condition note read back with the custody record.")
    status: Literal["ACTIVE", "VOIDED", "STALE"] = Field(
        default="ACTIVE",
        description="ACTIVE, VOIDED or STALE; only an ACTIVE receipt evidences custody a repair may consume.",
    )
    void_reason: Optional[str] = Field(default=None, description="Reason supplied when the receipt was voided; null while ACTIVE.")


class RepairPartUsage(BaseModel):
    receipt_id: str = Field(default="", description="Part receipt consumed by the repair.")
    part_number: str = Field(default="", description="Part number of the consumed receipt.")
    quantity: int = Field(default=1, ge=1, strict=True, description="Positive quantity consumed from that receipt.")


class RepairRecord(BaseModel):
    repair_id: str = Field(default="", description="Local repair identifier assigned by record_repair.")
    ride_id: str = Field(default="", description="Ride repaired.")
    inspection_id: str = Field(default="", description="Received FAIL or VOID inspection whose defects are being repaired.")
    defect_codes: List[str] = Field(default_factory=list, description="Defect codes covered by the repair.")
    description: str = Field(default="", description="Description of the repair performed.")
    parts_used: List[RepairPartUsage] = Field(default_factory=list, description="Receipts and quantities consumed by the repair.")
    started_at: str = Field(default="", description="Timezone-aware instant repair work started.")
    completed_at: str = Field(default="", description="Timezone-aware instant repair work completed.")
    performed_by: str = Field(default="", description="Repair technician or supervisor identifier.")
    procedure_reference: str = Field(default="", description="Manufacturer procedure or overhaul reference.")
    status: Literal["ACTIVE", "VOIDED", "STALE"] = Field(
        default="ACTIVE",
        description="ACTIVE, VOIDED or STALE; only an ACTIVE repair covers defects or supports a request.",
    )
    void_reason: Optional[str] = Field(default=None, description="Reason supplied when the repair was voided; null while ACTIVE.")


def _default_rides() -> Dict[str, RideUnit]:
    rides = [
        RideUnit(ride_id="RIDE-101", ride_name="Star Flyer", manufacturer="Starline Amusements", serial_number="SF-22-0142"),
        RideUnit(ride_id="RIDE-102", ride_name="Kiddie Carousel", manufacturer="Starline Amusements", serial_number="KC-19-0088"),
        RideUnit(ride_id="RIDE-103", ride_name="Drop Tower", manufacturer="Starline Amusements", serial_number="DT-21-0311"),
    ]
    return {ride.ride_id: ride for ride in rides}


def _default_site_permits() -> Dict[str, SitePermitReceipt]:
    permit = SitePermitReceipt(
        site_permit_id="SVP-2026-0014",
        version=1,
        event_id=EVENT_ID,
        operator_id=OPERATOR_ID,
        midway_area=MIDWAY_AREA,
        ride_ids=["RIDE-101", "RIDE-102", "RIDE-103"],
        setup_start="2026-07-08T13:00:00Z",
        setup_end="2026-07-14T04:00:00Z",
        operating_start="2026-07-14T15:00:00Z",
        operating_end="2026-07-20T04:00:00Z",
        electrical_service="480V 3-phase 200A",
        status="ISSUED",
        issued_at="2026-07-06T14:00:00Z",
        received_at=DEFAULT_CURRENT_TIME,
    )
    return {f"{permit.site_permit_id}@{permit.version}": permit}


class StarlineRidesState(BaseModel):
    current_time: str = Field(default=DEFAULT_CURRENT_TIME, description="Current instant of the simulation; only the runtime advances it.")
    time_zone: str = Field(default=DEFAULT_TIME_ZONE, description="IANA time zone used for every calendar date in this world.")
    event_id: str = Field(default=EVENT_ID, description="Shared event identifier for the 2026 Sauk Valley RiverFest.")
    operator_id: str = Field(default=OPERATOR_ID, description="Shared operator identifier for Starline Rides.")
    rides: Dict[str, RideUnit] = Field(default_factory=_default_rides, description="Operator-owned ride units keyed by ride_id.")
    site_permits: Dict[str, SitePermitReceipt] = Field(default_factory=_default_site_permits, description="Received site-permit versions keyed by site_permit_id@version.")
    assemblies: Dict[str, RideAssembly] = Field(default_factory=dict, description="Ride assembly evidence keyed by assembly_id.")
    inspection_requests: Dict[str, InspectionRequestVersion] = Field(default_factory=dict, description="Inspection request drafts and versions keyed by request_id@version.")
    inspection_results: Dict[str, InspectionResultReceipt] = Field(default_factory=dict, description="Received inspection results keyed by inspection_id@permit_version.")
    part_orders: Dict[str, PartOrderVersion] = Field(default_factory=dict, description="Part-order drafts and versions keyed by order_id@version.")
    shipments: Dict[str, ShipmentConfirmationReceipt] = Field(default_factory=dict, description="Received shipment confirmations keyed by shipment_id@shipment_version.")
    part_receipts: Dict[str, PartReceipt] = Field(default_factory=dict, description="Local part custody records keyed by receipt_id.")
    repairs: Dict[str, RepairRecord] = Field(default_factory=dict, description="Repair evidence keyed by repair_id.")


AUTHORING_POLICY = {
    "seed": [
        "/rides",
        "/site_permits",
        "/assemblies",
        "/inspection_requests",
        "/inspection_results",
        "/part_orders",
        "/shipments",
        "/part_receipts",
        "/repairs",
    ],
    "advance": [
        "/site_permits",
        "/inspection_results",
        "/shipments",
    ],
    "protected": [
        "/current_time",
        "/rides/*/ride_id",
        "/rides/*/serial_number",
    ],
    "collections": {
        "/rides": {"key": "ride_id"},
        "/assemblies": {"key": "assembly_id"},
        "/part_receipts": {"key": "receipt_id"},
        "/repairs": {"key": "repair_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants of an authored state. Pure; never mutates its inputs."""
    sections = (
        "rides",
        "site_permits",
        "assemblies",
        "inspection_requests",
        "inspection_results",
        "part_orders",
        "shipments",
        "part_receipts",
        "repairs",
    )
    if mode == "advance":
        for section in sections:
            old = before.get(section) or {}
            new = after.get(section) or {}
            for key, row in old.items():
                if key not in new:
                    raise ValueError(f"{section}[{key!r}] was removed in advance mode; committed records must be retained")
                if new[key] != row:
                    raise ValueError(f"{section}[{key!r}] was modified in advance mode; advance may only add received peer records")

    rides = after.get("rides") or {}
    permits = after.get("site_permits") or {}
    assemblies = after.get("assemblies") or {}
    requests = after.get("inspection_requests") or {}
    results = after.get("inspection_results") or {}
    orders = after.get("part_orders") or {}
    shipments = after.get("shipments") or {}
    receipts = after.get("part_receipts") or {}
    repairs = after.get("repairs") or {}

    ride_ids = sorted(r["ride_id"] for r in rides.values())
    permit_keys = {(p["site_permit_id"], p["version"]) for p in permits.values()}
    request_keys = {(r["request_id"], r["version"]) for r in requests.values()}
    order_keys = {(o["order_id"], o["version"]) for o in orders.values()}
    inspection_ids = {r["inspection_id"] for r in results.values()}

    for key, row in assemblies.items():
        if row["ride_id"] not in rides:
            raise ValueError(f"assembly {key} ride_id {row['ride_id']!r} is not a known ride; expected one of {ride_ids}")
        if (row["site_permit_id"], row["site_permit_version"]) not in permit_keys:
            raise ValueError(
                f"assembly {key} cites site permit {row['site_permit_id']!r} version {row['site_permit_version']} "
                "which was never received"
            )

    for key, row in requests.items():
        if row["ride_id"] not in rides:
            raise ValueError(f"inspection request {key} ride_id {row['ride_id']!r} is not a known ride; expected one of {ride_ids}")
        if row["source_assembly_id"] not in assemblies:
            raise ValueError(f"inspection request {key} cites source_assembly_id {row['source_assembly_id']!r} which does not exist")
        if row["version"] >= 1 and row["status"] not in ("SUBMITTED", "WITHDRAWN"):
            raise ValueError(f"inspection request {key} status {row['status']!r} must be SUBMITTED or WITHDRAWN once exported")
        if row["version"] == 0 and row["status"] != "DRAFT":
            raise ValueError(f"inspection request {key} version 0 status {row['status']!r} must be DRAFT")

    for key, row in results.items():
        if row["ride_id"] not in rides:
            raise ValueError(f"inspection result {key} ride_id {row['ride_id']!r} is not a known ride; expected one of {ride_ids}")
        if (row["request_id"], row["request_version"]) not in request_keys:
            raise ValueError(
                f"inspection result {key} cites request {row['request_id']!r} version {row['request_version']} "
                "which was never exported"
            )

    for key, row in orders.items():
        if row["ride_id"] not in rides:
            raise ValueError(f"part order {key} ride_id {row['ride_id']!r} is not a known ride; expected one of {ride_ids}")
        if row["version"] >= 1:
            if row["inspection_id"] not in inspection_ids:
                raise ValueError(f"part order {key} cites inspection_id {row['inspection_id']!r} which was never received")
            if row["quantity"] < 1:
                raise ValueError(f"part order {key} quantity {row['quantity']} must be a positive integer")
            if row["unit"] != "each":
                raise ValueError(f"part order {key} unit {row['unit']!r} must be 'each'")

    current_shipments: Dict[str, dict] = {}
    for key, row in shipments.items():
        if (row["order_id"], row["order_version"]) not in order_keys:
            raise ValueError(
                f"shipment {key} cites order {row['order_id']!r} version {row['order_version']} which was never exported"
            )
        cited = orders[f"{row['order_id']}@{row['order_version']}"]
        if cited["status"] != "ORDERED":
            raise ValueError(f"shipment {key} cites order version {row['order_version']} whose status is {cited['status']}")
        if row["part_number"] != cited["part_number"]:
            raise ValueError(
                f"shipment {key} part_number {row['part_number']!r} does not match order part_number {cited['part_number']!r}"
            )
        known = current_shipments.get(row["shipment_id"])
        if known is None or row["shipment_version"] > known["shipment_version"]:
            current_shipments[row["shipment_id"]] = row

    shipped_totals: Dict[tuple, int] = {}
    for row in current_shipments.values():
        if row["status"] in ("SHIPPED", "PARTIAL"):
            bucket = (row["order_id"], row["order_version"])
            shipped_totals[bucket] = shipped_totals.get(bucket, 0) + row["quantity_shipped"]
    for (order_id, order_version), total in shipped_totals.items():
        ordered = orders[f"{order_id}@{order_version}"]["quantity"]
        if total > ordered:
            raise ValueError(
                f"shipments for order {order_id} version {order_version} ship {total} units but only {ordered} were ordered"
            )

    received_totals: Dict[tuple, int] = {}
    for key, row in receipts.items():
        ship_key = f"{row['shipment_id']}@{row['shipment_version']}"
        ship = shipments.get(ship_key)
        if ship is None:
            raise ValueError(f"part receipt {key} cites shipment {ship_key} which was never received")
        if row["quantity_received"] < 1:
            raise ValueError(f"part receipt {key} quantity_received {row['quantity_received']} must be positive")
        if row["status"] == "ACTIVE":
            bucket = (row["shipment_id"], row["shipment_version"])
            received_totals[bucket] = received_totals.get(bucket, 0) + row["quantity_received"]
    for (shipment_id, shipment_version), total in received_totals.items():
        shipped = shipments[f"{shipment_id}@{shipment_version}"]["quantity_shipped"]
        if total > shipped:
            raise ValueError(
                f"active receipts for shipment {shipment_id} version {shipment_version} total {total} "
                f"but only {shipped} were shipped"
            )

    consumed: Dict[str, int] = {}
    for key, row in repairs.items():
        if row["ride_id"] not in rides:
            raise ValueError(f"repair {key} ride_id {row['ride_id']!r} is not a known ride; expected one of {ride_ids}")
        if row["inspection_id"] not in inspection_ids:
            raise ValueError(f"repair {key} cites inspection_id {row['inspection_id']!r} which was never received")
        for usage in row["parts_used"]:
            if usage["receipt_id"] not in receipts:
                raise ValueError(f"repair {key} consumes receipt {usage['receipt_id']!r} which does not exist")
            if row["status"] == "ACTIVE":
                consumed[usage["receipt_id"]] = consumed.get(usage["receipt_id"], 0) + usage["quantity"]
    for receipt_id, quantity in consumed.items():
        available = receipts[receipt_id]["quantity_received"]
        if quantity > available:
            raise ValueError(
                f"active repairs consume {quantity} units of receipt {receipt_id} but only {available} were received"
            )


# --------------------------------------------------------------------------------------
# environment
# --------------------------------------------------------------------------------------
class StarlineRides:
    """Ride-safety director console for Starline Rides at the 2026 Sauk Valley RiverFest."""

    def __init__(self, config: dict):
        self.config = StarlineRidesState(**(config or {}))

    # ---------------------------- internal helpers ----------------------------
    def _now(self) -> datetime:
        return _iso(self.config.current_time, "current_time")

    def _tz(self) -> ZoneInfo:
        return ZoneInfo(self.config.time_zone)

    def _local_date(self, moment: datetime) -> date:
        return moment.astimezone(self._tz()).date()

    def _today(self) -> date:
        return self._local_date(self._now())

    def _permit_versions(self, site_permit_id: str) -> List[SitePermitReceipt]:
        rows = [p for p in self.config.site_permits.values() if p.site_permit_id == site_permit_id]
        return sorted(rows, key=lambda p: p.version)

    def _current_permit(self, site_permit_id: str) -> Optional[SitePermitReceipt]:
        versions = self._permit_versions(_req_str(site_permit_id, "site_permit_id"))
        return versions[-1] if versions else None

    def _current_request(self, request_id: str) -> Optional[InspectionRequestVersion]:
        rows = [r for r in self.config.inspection_requests.values() if r.request_id == request_id and r.version >= 1]
        return max(rows, key=lambda r: r.version) if rows else None

    def _current_result_for_inspection(self, inspection_id: str) -> Optional[InspectionResultReceipt]:
        rows = [r for r in self.config.inspection_results.values() if r.inspection_id == inspection_id]
        return max(rows, key=lambda r: (r.permit_version, r.received_at, r.inspection_id)) if rows else None

    def _current_result_for_ride(self, ride_id: str) -> Optional[InspectionResultReceipt]:
        """Current operating-permit decision for a ride: the highest permit_version of its permit_id.

        A late-arriving lower permit_version stays audit only, so an older FAIL or VOID can never
        outrank the current decision, whatever its inspected_at instant.
        """
        rows = [r for r in self.config.inspection_results.values() if r.ride_id == ride_id]
        if not rows:
            return None

        def rank(row: InspectionResultReceipt):
            return (row.permit_version, row.received_at, row.inspection_id)

        best_by_permit: Dict[str, InspectionResultReceipt] = {}
        for row in rows:
            known = best_by_permit.get(row.permit_id)
            if known is None or rank(row) > rank(known):
                best_by_permit[row.permit_id] = row
        return max(best_by_permit.values(), key=rank)

    def _current_order(self, order_id: str) -> Optional[PartOrderVersion]:
        rows = [o for o in self.config.part_orders.values() if o.order_id == order_id]
        return max(rows, key=lambda o: o.version) if rows else None

    def _current_shipment(self, shipment_id: str) -> Optional[ShipmentConfirmationReceipt]:
        rows = [s for s in self.config.shipments.values() if s.shipment_id == shipment_id]
        return max(rows, key=lambda s: s.shipment_version) if rows else None

    def _request_is_cited(self, request_id: str, version: int) -> bool:
        return any(
            result.request_id == request_id and result.request_version == version
            for result in self.config.inspection_results.values()
        )

    def _request_is_open(self, record: InspectionRequestVersion) -> bool:
        """Open = highest version of its request_id, SUBMITTED, and no received result cites it."""
        if record.version < 1 or record.status != "SUBMITTED":
            return False
        current = self._current_request(record.request_id)
        if current is None or current.version != record.version:
            return False
        return not self._request_is_cited(record.request_id, record.version)

    def _open_submitted_for_assembly(self, assembly_id: str) -> List[InspectionRequestVersion]:
        rows = [
            request
            for request in self.config.inspection_requests.values()
            if request.source_assembly_id == assembly_id and self._request_is_open(request)
        ]
        return sorted(rows, key=lambda r: (r.request_id, r.version))

    def _covering_permit(self, ride_id: str) -> Optional[SitePermitReceipt]:
        candidates = []
        for permit in self.config.site_permits.values():
            current = self._current_permit(permit.site_permit_id)
            if current is None or current.version != permit.version:
                continue
            if current.status != "ISSUED" or ride_id not in current.ride_ids:
                continue
            candidates.append(current)
        if not candidates:
            return None
        return max(candidates, key=lambda p: (p.version, p.site_permit_id))

    def _request_wire(self, record: InspectionRequestVersion) -> dict:
        return {
            "request_id": record.request_id,
            "version": record.version,
            "event_id": record.event_id,
            "operator_id": record.operator_id,
            "ride_id": record.ride_id,
            "ride_name": record.ride_name,
            "manufacturer": record.manufacturer,
            "serial_number": record.serial_number,
            "assembly_completed_at": record.assembly_completed_at,
            "requested_inspection_date": record.requested_inspection_date,
            "reason": record.reason,
            "prior_inspection_id": record.prior_inspection_id,
            "status": record.status,
            "submitted_at": record.submitted_at,
        }

    def _order_wire(self, record: PartOrderVersion) -> dict:
        return {
            "order_id": record.order_id,
            "version": record.version,
            "operator_id": record.operator_id,
            "ride_id": record.ride_id,
            "inspection_id": record.inspection_id,
            "defect_code": record.defect_code,
            "part_number": record.part_number,
            "description": record.description,
            "quantity": record.quantity,
            "unit": record.unit,
            "requested_ship_date": record.requested_ship_date,
            "status": record.status,
            "ordered_at": record.ordered_at,
        }

    # ---------------------------- site permits ----------------------------
    @tool
    def import_midway_site_permit(
        self,
        site_permit_id: str,
        version: Union[int, str],
        event_id: str,
        operator_id: str,
        midway_area: str,
        ride_ids: list,
        setup_start: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        setup_end: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        operating_start: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        operating_end: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        electrical_service: str,
        status: Literal["ISSUED", "WITHDRAWN"],
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Store one version of the festival's midway site permit exactly as received.

        A site permit authorizes festival site access and electrical service only; it is never
        operating authority. An exact duplicate site_permit_id plus version is refused without
        writing; a new version (including WITHDRAWN or a late older version) is retained, and the
        highest version for the id becomes current.

        Args:
            site_permit_id: Site-permit business identifier, for example SVP-2026-0014.
            version: Site-permit version as a JSON integer of at least 1; a numeric string is
                refused and changes nothing.
            event_id: Shared event identifier; must be FEST-SV-2026.
            operator_id: Shared operator identifier; must be OP-STAR-014.
            midway_area: Midway area identifier, for example MIDWAY-NORTH.
            ride_ids: List of ride identifiers covered by the permit.
            setup_start: Timezone-aware ISO 8601 instant when permitted setup begins.
            setup_end: Timezone-aware ISO 8601 instant when permitted setup ends.
            operating_start: Timezone-aware ISO 8601 instant when the operating window begins.
            operating_end: Timezone-aware ISO 8601 instant when the operating window ends.
            electrical_service: Descriptive electrical-service string, e.g. "480V 3-phase 200A".
            status: ISSUED or WITHDRAWN; WITHDRAWN is terminal.
            issued_at: Timezone-aware ISO 8601 instant when the festival issued this version.

        Returns:
            The stored receipt with every wire value plus received_at and status; list_site_permits
            reads it back with currentness. Duplicates return an error envelope with code
            duplicate_import and change nothing.
        """
        try:
            _req_str(site_permit_id, "site_permit_id")
            _req_int(version, "version", minimum=1)
            _req_str(event_id, "event_id")
            _req_str(operator_id, "operator_id")
            _req_str(midway_area, "midway_area")
            _req_str(electrical_service, "electrical_service")
            if event_id != self.config.event_id:
                raise _Refusal("validation_error", f"event_id must be {self.config.event_id}; received {event_id!r}", "event_id")
            if operator_id != self.config.operator_id:
                raise _Refusal("validation_error", f"operator_id must be {self.config.operator_id}; received {operator_id!r}", "operator_id")
            if status not in ("ISSUED", "WITHDRAWN"):
                raise _Refusal("validation_error", f"status must be ISSUED or WITHDRAWN; received {status!r}", "status")
            if not isinstance(ride_ids, list) or not ride_ids:
                raise _Refusal("validation_error", "ride_ids must be a non-empty array of ride identifiers", "ride_ids")
            clean_ride_ids = []
            for index, ride_id in enumerate(ride_ids):
                if not isinstance(ride_id, str) or not ride_id.strip():
                    raise _Refusal("validation_error", f"ride_ids[{index}] must be a non-empty string; received {ride_id!r}", "ride_ids")
                clean_ride_ids.append(ride_id)
            start = _iso(setup_start, "setup_start")
            end = _iso(setup_end, "setup_end")
            if end <= start:
                raise _Refusal("validation_error", "setup_end must be after setup_start", "setup_end")
            op_start = _iso(operating_start, "operating_start")
            op_end = _iso(operating_end, "operating_end")
            if op_end <= op_start:
                raise _Refusal("validation_error", "operating_end must be after operating_start", "operating_end")
            _iso(issued_at, "issued_at")
            key = f"{site_permit_id}@{version}"
            if key in self.config.site_permits:
                raise _Refusal(
                    "duplicate_import",
                    f"site permit {site_permit_id} version {version} already received",
                    "version",
                )
            receipt = SitePermitReceipt(
                site_permit_id=site_permit_id,
                version=version,
                event_id=event_id,
                operator_id=operator_id,
                midway_area=midway_area,
                ride_ids=clean_ride_ids,
                setup_start=setup_start,
                setup_end=setup_end,
                operating_start=operating_start,
                operating_end=operating_end,
                electrical_service=electrical_service,
                status=status,
                issued_at=issued_at,
                received_at=self.config.current_time,
            )
            self.config.site_permits[key] = receipt
            return receipt.model_dump()
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return {"error": {"code": "validation_error", "message": str(exc)[:500]}}

    @tool
    def list_site_permits(self, site_permit_id: Optional[str] = None) -> dict:
        """List every received site-permit version, including withdrawn and superseded rows.

        This read reports site access and electrical service only; it never reports operating
        authority.

        Args:
            site_permit_id: Optional site-permit identifier filter; omit to list all permits.

        Returns:
            items: every matching version with all wire values plus received_at and is_current
            (highest version for that site_permit_id), ordered by site_permit_id then version.
        """
        try:
            if site_permit_id is not None:
                _req_str(site_permit_id, "site_permit_id")
            current = {}
            for permit in self.config.site_permits.values():
                current[permit.site_permit_id] = max(current.get(permit.site_permit_id, 0), permit.version)
            rows = [
                permit
                for permit in self.config.site_permits.values()
                if site_permit_id is None or permit.site_permit_id == site_permit_id
            ]
            items = []
            for permit in sorted(rows, key=lambda p: (p.site_permit_id, p.version)):
                item = permit.model_dump()
                item["is_current"] = current.get(permit.site_permit_id) == permit.version
                items.append(item)
            return {"items": items}
        except _Refusal as exc:
            return exc.envelope()

    # ---------------------------- ride assembly ----------------------------
    @tool
    def save_ride_assembly(
        self,
        ride_id: str,
        site_permit_id: str,
        assembly_completed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        assembled_by: str,
        manual_reference: str,
        parts_visually_inspected: Union[bool, str],
        fasteners_rechecked: Union[bool, str],
        blocking_leveling_confirmed: Union[bool, str],
        assembly_id: Optional[str] = None,
    ) -> dict:
        """Record or correct operator evidence that one ride was assembled under a site permit.

        The current version of site_permit_id must be ISSUED and list ride_id, and
        assembly_completed_at must fall between that permit's setup_start and operating_end and
        must not be after current_time. All three confirmations must be true. Omit assembly_id to
        create the ride's assembly record. Supply it to correct an existing ACTIVE assembly, which is
        refused only while an open SUBMITTED inspection request cites it: a superseded version, or a
        version already cited by a received result, does not block.

        Args:
            ride_id: Ride being assembled, one of RIDE-101, RIDE-102 or RIDE-103.
            site_permit_id: Site permit whose current issued version covers the ride.
            assembly_completed_at: Timezone-aware ISO 8601 instant of completed assembly.
            assembled_by: Assembling attendant or supervisor identifier.
            manual_reference: Manufacturer construction-manual revision or written step procedure.
            parts_visually_inspected: JSON boolean true; worn or damaged parts were rejected.
            fasteners_rechecked: JSON boolean true; fasteners were re-checked after assembly.
            blocking_leveling_confirmed: JSON boolean true; blocking, leveling and alignment were checked.
            assembly_id: Optional existing ACTIVE assembly to correct; omit to create a new one.

        Returns:
            The stored assembly with its assembly_id, site_permit_version, confirmations and
            status. Refusals return an error envelope naming the offending field.
        """
        try:
            _req_str(ride_id, "ride_id")
            _req_str(site_permit_id, "site_permit_id")
            _req_str(assembled_by, "assembled_by")
            _req_str(manual_reference, "manual_reference")
            ride = self.config.rides.get(ride_id)
            if ride is None:
                raise _Refusal(
                    "validation_error",
                    f"ride_id {ride_id!r} is not a known ride; known rides are {sorted(self.config.rides)}",
                    "ride_id",
                )
            permit = self._current_permit(site_permit_id)
            if permit is None:
                raise _Refusal("validation_error", f"site permit {site_permit_id!r} has not been received", "site_permit_id")
            if permit.status != "ISSUED":
                raise _Refusal(
                    "validation_error",
                    f"site permit {site_permit_id} version {permit.version} is {permit.status}; "
                    "assembly requires a current ISSUED site permit",
                    "site_permit_id",
                )
            if ride_id not in permit.ride_ids:
                raise _Refusal(
                    "validation_error",
                    f"site permit {site_permit_id} version {permit.version} does not cover ride {ride_id}; "
                    f"it covers {permit.ride_ids}",
                    "ride_id",
                )
            completed = _iso(assembly_completed_at, "assembly_completed_at")
            window_start = _iso(permit.setup_start, "setup_start")
            window_end = _iso(permit.operating_end, "operating_end")
            if completed < window_start or completed > window_end:
                raise _Refusal(
                    "validation_error",
                    f"assembly_completed_at {assembly_completed_at} is outside the site permit window "
                    f"{permit.setup_start} .. {permit.operating_end}",
                    "assembly_completed_at",
                )
            if completed > self._now():
                raise _Refusal(
                    "validation_error",
                    f"assembly_completed_at {assembly_completed_at} is after current_time {self.config.current_time}",
                    "assembly_completed_at",
                )
            if not _req_bool(parts_visually_inspected, "parts_visually_inspected"):
                raise _Refusal("validation_error", "parts_visually_inspected must be true; worn parts must be rejected before assembly is recorded", "parts_visually_inspected")
            if not _req_bool(fasteners_rechecked, "fasteners_rechecked"):
                raise _Refusal("validation_error", "fasteners_rechecked must be true; fasteners must be re-checked after assembly", "fasteners_rechecked")
            if not _req_bool(blocking_leveling_confirmed, "blocking_leveling_confirmed"):
                raise _Refusal("validation_error", "blocking_leveling_confirmed must be true; blocking, leveling and alignment must be confirmed", "blocking_leveling_confirmed")

            def duplicate_of(exclude: Optional[str]) -> Optional[RideAssembly]:
                for record in self.config.assemblies.values():
                    if record.assembly_id == exclude:
                        continue
                    if (
                        record.status == "ACTIVE"
                        and record.ride_id == ride_id
                        and record.site_permit_id == site_permit_id
                        and record.site_permit_version == permit.version
                    ):
                        return record
                return None

            if assembly_id is None:
                clash = duplicate_of(None)
                if clash is not None:
                    raise _Refusal(
                        "validation_error",
                        f"an ACTIVE assembly {clash.assembly_id} already exists for ride {ride_id} under site permit "
                        f"{site_permit_id} version {permit.version}; pass assembly_id to correct it or void it first",
                        "ride_id",
                    )
                new_id = _alloc_id(self.config.assemblies.keys(), "ASM")
                record = RideAssembly(
                    assembly_id=new_id,
                    ride_id=ride_id,
                    site_permit_id=site_permit_id,
                    site_permit_version=permit.version,
                    assembly_completed_at=assembly_completed_at,
                    assembled_by=assembled_by,
                    manual_reference=manual_reference,
                    parts_visually_inspected=True,
                    fasteners_rechecked=True,
                    blocking_leveling_confirmed=True,
                    status="ACTIVE",
                    void_reason=None,
                )
                self.config.assemblies[new_id] = record
                return record.model_dump()

            _req_str(assembly_id, "assembly_id")
            existing = self.config.assemblies.get(assembly_id)
            if existing is None:
                raise _Refusal("validation_error", f"assembly_id {assembly_id!r} does not exist", "assembly_id")
            if existing.status == "VOIDED":
                raise _Refusal(
                    "validation_error",
                    f"assembly {assembly_id} is VOIDED; only an ACTIVE assembly can be corrected",
                    "assembly_id",
                )
            blockers = self._open_submitted_for_assembly(assembly_id)
            if blockers:
                blocking = blockers[0]
                raise _Refusal(
                    "validation_error",
                    f"assembly {assembly_id} supports open SUBMITTED inspection request {blocking.request_id} "
                    f"version {blocking.version}; withdraw that request before correcting the assembly",
                    "assembly_id",
                )
            clash = duplicate_of(assembly_id)
            if clash is not None:
                raise _Refusal(
                    "validation_error",
                    f"an ACTIVE assembly {clash.assembly_id} already exists for ride {ride_id} under site permit "
                    f"{site_permit_id} version {permit.version}",
                    "ride_id",
                )
            updated = existing.model_copy(
                update={
                    "ride_id": ride_id,
                    "site_permit_id": site_permit_id,
                    "site_permit_version": permit.version,
                    "assembly_completed_at": assembly_completed_at,
                    "assembled_by": assembled_by,
                    "manual_reference": manual_reference,
                    "parts_visually_inspected": True,
                    "fasteners_rechecked": True,
                    "blocking_leveling_confirmed": True,
                }
            )
            self.config.assemblies[assembly_id] = updated
            return updated.model_dump()
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return {"error": {"code": "validation_error", "message": str(exc)[:500]}}

    @tool
    def void_ride_evidence(
        self,
        record_type: Literal["RIDE_ASSEMBLY", "PART_RECEIPT", "REPAIR"],
        record_id: str,
        void_reason: str,
    ) -> dict:
        """Void an operator-owned assembly, part receipt or repair while keeping it for audit.

        Voiding is refused while the evidence still supports live work: an assembly cited by an open
        SUBMITTED inspection request (highest version of its request_id and not yet cited by a
        received result), a receipt consumed by an ACTIVE repair, or a repair that an open SUBMITTED
        REINSPECTION depends on for a MAJOR or CRITICAL defect. ACTIVE and STALE records may be
        voided; voiding a receipt releases its quantity for later repairs.

        Args:
            record_type: RIDE_ASSEMBLY, PART_RECEIPT or REPAIR.
            record_id: The assembly_id, receipt_id or repair_id to void.
            void_reason: Reason for voiding; stored with the record.

        Returns:
            record_type and record with record_id, status VOIDED and void_reason. Refusals return an
            error envelope and leave state unchanged.
        """
        try:
            _req_str(record_id, "record_id")
            _req_str(void_reason, "void_reason")
            if record_type == "RIDE_ASSEMBLY":
                record = self.config.assemblies.get(record_id)
                if record is None:
                    raise _Refusal("validation_error", f"assembly_id {record_id!r} does not exist", "record_id")
                if record.status == "VOIDED":
                    raise _Refusal("validation_error", f"assembly {record_id} is already VOIDED", "record_id")
                blockers = self._open_submitted_for_assembly(record_id)
                if blockers:
                    blocking = blockers[0]
                    raise _Refusal(
                        "validation_error",
                        f"assembly {record_id} supports SUBMITTED inspection request {blocking.request_id} version "
                        f"{blocking.version}; withdraw that request before voiding the assembly",
                        "record_id",
                    )
                self.config.assemblies[record_id] = record.model_copy(update={"status": "VOIDED", "void_reason": void_reason})
            elif record_type == "PART_RECEIPT":
                record = self.config.part_receipts.get(record_id)
                if record is None:
                    raise _Refusal("validation_error", f"receipt_id {record_id!r} does not exist", "record_id")
                if record.status == "VOIDED":
                    raise _Refusal("validation_error", f"part receipt {record_id} is already VOIDED", "record_id")
                blockers = [
                    repair
                    for repair in self.config.repairs.values()
                    if repair.status == "ACTIVE" and any(usage.receipt_id == record_id for usage in repair.parts_used)
                ]
                if blockers:
                    blocking = sorted(blockers, key=lambda r: r.repair_id)[0]
                    raise _Refusal(
                        "validation_error",
                        f"part receipt {record_id} is consumed by ACTIVE repair {blocking.repair_id}; void that repair first",
                        "record_id",
                    )
                self.config.part_receipts[record_id] = record.model_copy(update={"status": "VOIDED", "void_reason": void_reason})
            elif record_type == "REPAIR":
                record = self.config.repairs.get(record_id)
                if record is None:
                    raise _Refusal("validation_error", f"repair_id {record_id!r} does not exist", "record_id")
                if record.status == "VOIDED":
                    raise _Refusal("validation_error", f"repair {record_id} is already VOIDED", "record_id")
                severity = {}
                current_result = self._current_result_for_inspection(record.inspection_id)
                if current_result is not None:
                    severity = {defect.defect_code: defect.severity for defect in current_result.defects}
                serious = [
                    code for code in record.defect_codes if severity.get(code) in ("MAJOR", "CRITICAL")
                ]
                dependents = [
                    request
                    for request in self.config.inspection_requests.values()
                    if self._request_is_open(request)
                    and request.reason == "REINSPECTION"
                    and request.prior_inspection_id == record.inspection_id
                ]
                if serious and dependents:
                    blocking = sorted(dependents, key=lambda r: (r.request_id, r.version))[0]
                    raise _Refusal(
                        "validation_error",
                        f"repair {record_id} covers {serious} for inspection {record.inspection_id} and SUBMITTED "
                        f"REINSPECTION request {blocking.request_id} version {blocking.version} depends on it; "
                        "withdraw that request first",
                        "record_id",
                    )
                self.config.repairs[record_id] = record.model_copy(update={"status": "VOIDED", "void_reason": void_reason})
            else:
                raise _Refusal(
                    "validation_error",
                    f"record_type must be RIDE_ASSEMBLY, PART_RECEIPT or REPAIR; received {record_type!r}",
                    "record_type",
                )
            return {
                "record_type": record_type,
                "record": {"record_id": record_id, "status": "VOIDED", "void_reason": void_reason},
            }
        except _Refusal as exc:
            return exc.envelope()

    # ---------------------------- inspection requests ----------------------------
    @tool
    def save_inspection_request_draft(
        self,
        request_id: str,
        ride_id: str,
        assembly_id: str,
        requested_inspection_date: str,
        reason: Literal["INITIAL", "REINSPECTION"],
        prior_inspection_id: Optional[str],
    ) -> dict:
        """Create or edit the unsent draft of an inspection request without contacting anyone.

        A draft exists only while request_id has no exported version. ride_id must be known and
        assembly_id must be an ACTIVE assembly of that ride; ride name, manufacturer, serial number
        and assembly_completed_at are derived here and re-derived at export. INITIAL requires a null
        prior_inspection_id; REINSPECTION requires a prior_inspection_id already received for the
        same ride.

        Args:
            request_id: Operational inspection-request identifier to draft.
            ride_id: Ride to be inspected, one of RIDE-101, RIDE-102 or RIDE-103.
            assembly_id: ACTIVE assembly record supporting the request.
            requested_inspection_date: Calendar date in America/Chicago, formatted YYYY-MM-DD.
            reason: INITIAL or REINSPECTION.
            prior_inspection_id: Received inspection_id for REINSPECTION; null for INITIAL.

        Returns:
            The draft with request_id, version 0, ride_id, source_assembly_id,
            requested_inspection_date, reason, prior_inspection_id and status DRAFT; export it with
            export_inspection_request.
        """
        try:
            _req_str(request_id, "request_id")
            _req_str(ride_id, "ride_id")
            _req_str(assembly_id, "assembly_id")
            exported = [
                request
                for request in self.config.inspection_requests.values()
                if request.request_id == request_id and request.version >= 1
            ]
            if exported:
                current = max(exported, key=lambda r: r.version)
                raise _Refusal(
                    "validation_error",
                    f"inspection request {request_id} already has exported version {current.version} "
                    f"({current.status}); exported versions are immutable - use a new request_id",
                    "request_id",
                )
            ride = self.config.rides.get(ride_id)
            if ride is None:
                raise _Refusal(
                    "validation_error",
                    f"ride_id {ride_id!r} is not a known ride; known rides are {sorted(self.config.rides)}",
                    "ride_id",
                )
            assembly = self.config.assemblies.get(assembly_id)
            if assembly is None:
                raise _Refusal("validation_error", f"assembly_id {assembly_id!r} does not exist", "assembly_id")
            if assembly.status != "ACTIVE":
                raise _Refusal(
                    "validation_error",
                    f"assembly {assembly_id} is {assembly.status}; only an ACTIVE assembly can support a request",
                    "assembly_id",
                )
            if assembly.ride_id != ride_id:
                raise _Refusal(
                    "validation_error",
                    f"assembly {assembly_id} records ride {assembly.ride_id}, not {ride_id}",
                    "assembly_id",
                )
            requested_date = _cal_date(requested_inspection_date, "requested_inspection_date")
            prior = _opt_str(prior_inspection_id, "prior_inspection_id")
            if reason not in ("INITIAL", "REINSPECTION"):
                raise _Refusal("validation_error", f"reason must be INITIAL or REINSPECTION; received {reason!r}", "reason")
            if reason == "INITIAL":
                if prior is not None:
                    raise _Refusal("validation_error", "prior_inspection_id must be null for an INITIAL request", "prior_inspection_id")
            else:
                if prior is None:
                    raise _Refusal("validation_error", "prior_inspection_id is required for a REINSPECTION request", "prior_inspection_id")
                current_result = self._current_result_for_inspection(prior)
                if current_result is None:
                    raise _Refusal(
                        "validation_error",
                        f"prior_inspection_id {prior!r} has not been received; a REINSPECTION must cite a received inspection",
                        "prior_inspection_id",
                    )
                if current_result.ride_id != ride_id:
                    raise _Refusal(
                        "validation_error",
                        f"prior_inspection_id {prior} covers ride {current_result.ride_id}, not {ride_id}",
                        "prior_inspection_id",
                    )
            record = InspectionRequestVersion(
                request_id=request_id,
                version=0,
                event_id=self.config.event_id,
                operator_id=self.config.operator_id,
                ride_id=ride_id,
                ride_name=ride.ride_name,
                manufacturer=ride.manufacturer,
                serial_number=ride.serial_number,
                assembly_completed_at=assembly.assembly_completed_at,
                requested_inspection_date=requested_date.isoformat(),
                reason=reason,
                prior_inspection_id=prior,
                status="DRAFT",
                submitted_at=None,
                source_assembly_id=assembly_id,
            )
            self.config.inspection_requests[f"{request_id}@0"] = record
            return {
                "request_id": record.request_id,
                "version": record.version,
                "ride_id": record.ride_id,
                "source_assembly_id": record.source_assembly_id,
                "requested_inspection_date": record.requested_inspection_date,
                "reason": record.reason,
                "prior_inspection_id": record.prior_inspection_id,
                "status": record.status,
            }
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return {"error": {"code": "validation_error", "message": str(exc)[:500]}}

    @tool
    def discard_inspection_request_draft(self, request_id: str) -> dict:
        """Delete an unsent inspection-request draft so the request_id can be reused.

        Args:
            request_id: Draft inspection-request identifier to delete.

        Returns:
            request_id and discarded true. Refused with an error envelope when no draft exists or
            when the request_id already has an exported version.
        """
        try:
            _req_str(request_id, "request_id")
            exported = [
                request
                for request in self.config.inspection_requests.values()
                if request.request_id == request_id and request.version >= 1
            ]
            if exported:
                current = max(exported, key=lambda r: r.version)
                raise _Refusal(
                    "validation_error",
                    f"inspection request {request_id} already has exported version {current.version}; "
                    "exported versions cannot be discarded",
                    "request_id",
                )
            key = f"{request_id}@0"
            if key not in self.config.inspection_requests:
                raise _Refusal("validation_error", f"no DRAFT inspection request exists for request_id {request_id!r}", "request_id")
            del self.config.inspection_requests[key]
            return {"request_id": request_id, "discarded": True}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def export_inspection_request(self, request_id: str, status: Literal["SUBMITTED", "WITHDRAWN"]) -> dict:
        """Export an inspection request version to IllinoisRideSafety as the handoff wire payload.

        status SUBMITTED turns the version 0 draft into version 1 SUBMITTED after checking that the
        source assembly is ACTIVE under the current ISSUED site permit that covers the ride, that
        the requested Chicago date lies inside the permit window and not before today, that INITIAL
        has no received result for the ride and REINSPECTION cites a received result whose MAJOR and
        CRITICAL defects are all covered by ACTIVE repairs, and that the ride has no other open
        SUBMITTED request; a request already cited by a received result is closed and does not block,
        so FAIL then repair then REINSPECTION needs no withdrawal. status WITHDRAWN appends the next
        version of a SUBMITTED request that no received result cites; WITHDRAWN is terminal and a
        fresh inspection needs a new request_id.

        Args:
            request_id: Inspection-request identifier to submit or withdraw.
            status: SUBMITTED to export the draft as version 1, or WITHDRAWN to append a withdrawal.

        Returns:
            The wire payload with request_id, version, event_id, operator_id, ride_id, ride_name,
            manufacturer, serial_number, assembly_completed_at, requested_inspection_date, reason,
            prior_inspection_id, status and submitted_at. Refusals return an error envelope.
        """
        try:
            _req_str(request_id, "request_id")
            now = self._now()
            today = self._today()
            if status == "SUBMITTED":
                draft_key = f"{request_id}@0"
                draft = self.config.inspection_requests.get(draft_key)
                if draft is None:
                    raise _Refusal("validation_error", f"no DRAFT inspection request exists for request_id {request_id!r}", "request_id")
                assembly = self.config.assemblies.get(draft.source_assembly_id)
                if assembly is None:
                    raise _Refusal("validation_error", f"source assembly {draft.source_assembly_id!r} does not exist", "request_id")
                if assembly.status != "ACTIVE":
                    raise _Refusal(
                        "validation_error",
                        f"source assembly {assembly.assembly_id} is {assembly.status}; a voided assembly cannot support an inspection request",
                        "request_id",
                    )
                permit = self._current_permit(assembly.site_permit_id)
                if permit is None:
                    raise _Refusal("validation_error", f"site permit {assembly.site_permit_id!r} has not been received", "request_id")
                if permit.status != "ISSUED":
                    raise _Refusal(
                        "validation_error",
                        f"site permit {permit.site_permit_id} version {permit.version} is {permit.status}; "
                        "assembly is not currently permitted",
                        "request_id",
                    )
                if permit.version != assembly.site_permit_version:
                    raise _Refusal(
                        "validation_error",
                        f"assembly {assembly.assembly_id} was recorded under site permit version "
                        f"{assembly.site_permit_version} but the current version is {permit.version}; record the assembly again",
                        "request_id",
                    )
                if assembly.ride_id != draft.ride_id:
                    raise _Refusal(
                        "validation_error",
                        f"assembly {assembly.assembly_id} records ride {assembly.ride_id}, not {draft.ride_id}",
                        "request_id",
                    )
                if draft.ride_id not in permit.ride_ids:
                    raise _Refusal(
                        "validation_error",
                        f"site permit {permit.site_permit_id} version {permit.version} does not cover ride {draft.ride_id}",
                        "request_id",
                    )
                requested_date = _cal_date(draft.requested_inspection_date, "requested_inspection_date")
                window_start = self._local_date(_iso(permit.setup_start, "setup_start"))
                window_end = self._local_date(_iso(permit.operating_end, "operating_end"))
                if requested_date < window_start or requested_date > window_end:
                    raise _Refusal(
                        "validation_error",
                        f"requested_inspection_date {requested_date.isoformat()} is outside the site permit window "
                        f"{window_start.isoformat()} .. {window_end.isoformat()} in {self.config.time_zone}",
                        "requested_inspection_date",
                    )
                if requested_date < today:
                    raise _Refusal(
                        "validation_error",
                        f"requested_inspection_date {requested_date.isoformat()} precedes the current calendar date "
                        f"{today.isoformat()} in {self.config.time_zone}",
                        "requested_inspection_date",
                    )
                ride_results = [r for r in self.config.inspection_results.values() if r.ride_id == draft.ride_id]
                if draft.reason == "INITIAL":
                    if draft.prior_inspection_id is not None:
                        raise _Refusal("validation_error", "prior_inspection_id must be null for an INITIAL request", "prior_inspection_id")
                    if ride_results:
                        latest = sorted(ride_results, key=lambda r: (r.inspected_at, r.inspection_id))[-1]
                        raise _Refusal(
                            "validation_error",
                            f"an INITIAL request is not allowed because inspection result {latest.inspection_id} "
                            f"({latest.status}) already exists for ride {draft.ride_id}; submit a REINSPECTION instead",
                            "reason",
                        )
                else:
                    if draft.prior_inspection_id is None:
                        raise _Refusal("validation_error", "prior_inspection_id is required for a REINSPECTION request", "prior_inspection_id")
                    prior = self._current_result_for_inspection(draft.prior_inspection_id)
                    if prior is None:
                        raise _Refusal(
                            "validation_error",
                            f"prior_inspection_id {draft.prior_inspection_id!r} has not been received",
                            "prior_inspection_id",
                        )
                    if prior.ride_id != draft.ride_id:
                        raise _Refusal(
                            "validation_error",
                            f"prior_inspection_id {prior.inspection_id} covers ride {prior.ride_id}, not {draft.ride_id}",
                            "prior_inspection_id",
                        )
                    covered = set()
                    for repair in self.config.repairs.values():
                        if repair.status == "ACTIVE" and repair.inspection_id == prior.inspection_id:
                            covered.update(repair.defect_codes)
                    missing = [
                        defect.defect_code
                        for defect in prior.defects
                        if defect.severity in ("MAJOR", "CRITICAL") and defect.defect_code not in covered
                    ]
                    if missing:
                        raise _Refusal(
                            "validation_error",
                            f"prior inspection {prior.inspection_id} still has unrepaired MAJOR or CRITICAL defects "
                            f"{missing}; record a completed ACTIVE repair for each before requesting reinspection",
                            "prior_inspection_id",
                        )
                for other in self.config.inspection_requests.values():
                    if other.ride_id != draft.ride_id or other.request_id == request_id:
                        continue
                    if not self._request_is_open(other):
                        continue
                    raise _Refusal(
                        "validation_error",
                        f"ride {draft.ride_id} already has open SUBMITTED inspection request {other.request_id} "
                        f"version {other.version}; withdraw it before submitting another",
                        "ride_id",
                    )
                record = draft.model_copy(
                    update={
                        "version": 1,
                        "status": "SUBMITTED",
                        "submitted_at": self.config.current_time,
                        "requested_inspection_date": draft.requested_inspection_date,
                    }
                )
                del self.config.inspection_requests[draft_key]
                self.config.inspection_requests[f"{request_id}@1"] = record
                return self._request_wire(record)

            if status == "WITHDRAWN":
                current = self._current_request(request_id)
                if current is None:
                    raise _Refusal("validation_error", f"no exported inspection request exists for request_id {request_id!r}", "request_id")
                if current.status != "SUBMITTED":
                    raise _Refusal(
                        "validation_error",
                        f"inspection request {request_id} version {current.version} is {current.status}; "
                        "only a SUBMITTED version can be withdrawn",
                        "request_id",
                    )
                cited = [
                    result
                    for result in self.config.inspection_results.values()
                    if result.request_id == request_id and result.request_version == current.version
                ]
                if cited:
                    cited_sorted = sorted(cited, key=lambda r: (r.inspection_id, r.permit_version))
                    raise _Refusal(
                        "validation_error",
                        f"inspection result {cited_sorted[0].inspection_id} already cites request {request_id} "
                        f"version {current.version}; the request can no longer be withdrawn",
                        "request_id",
                    )
                new_version = current.version + 1
                record = current.model_copy(update={"version": new_version, "status": "WITHDRAWN"})
                self.config.inspection_requests[f"{request_id}@{new_version}"] = record
                return self._request_wire(record)

            raise _Refusal("validation_error", f"status must be SUBMITTED or WITHDRAWN; received {status!r}", "status")
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return {"error": {"code": "validation_error", "message": str(exc)[:500]}}

    @tool
    def list_inspection_history(
        self,
        ride_id: Optional[str] = None,
        request_id: Optional[str] = None,
        inspection_id: Optional[str] = None,
    ) -> dict:
        """Read inspection-request drafts, every exported request version and every received result.

        Args:
            ride_id: Optional ride identifier filter applied to drafts, requests and results.
            request_id: Optional request identifier filter applied to drafts, requests and results.
            inspection_id: Optional inspection identifier filter applied to results.

        Returns:
            drafts (version 0 rows), requests (wire fields plus source_assembly_id, is_current for the
            highest version and is_open) and results (wire fields plus received_at,
            request_was_current_at_receipt and is_current_permit_version). Withdrawn, result-cited and
            superseded rows stay readable.
        """
        try:
            for name, value in (("ride_id", ride_id), ("request_id", request_id), ("inspection_id", inspection_id)):
                if value is not None:
                    _req_str(value, name)
            drafts = []
            for request in sorted(self.config.inspection_requests.values(), key=lambda r: (r.request_id, r.version)):
                if request.version != 0:
                    continue
                if ride_id is not None and request.ride_id != ride_id:
                    continue
                if request_id is not None and request.request_id != request_id:
                    continue
                drafts.append(
                    {
                        "request_id": request.request_id,
                        "version": request.version,
                        "ride_id": request.ride_id,
                        "source_assembly_id": request.source_assembly_id,
                        "requested_inspection_date": request.requested_inspection_date,
                        "reason": request.reason,
                        "prior_inspection_id": request.prior_inspection_id,
                        "status": request.status,
                    }
                )
            current_versions = {}
            for request in self.config.inspection_requests.values():
                if request.version >= 1:
                    current_versions[request.request_id] = max(current_versions.get(request.request_id, 0), request.version)
            requests = []
            for request in sorted(self.config.inspection_requests.values(), key=lambda r: (r.request_id, r.version)):
                if request.version < 1:
                    continue
                if ride_id is not None and request.ride_id != ride_id:
                    continue
                if request_id is not None and request.request_id != request_id:
                    continue
                row = self._request_wire(request)
                row["source_assembly_id"] = request.source_assembly_id
                row["is_current"] = current_versions.get(request.request_id) == request.version
                row["is_open"] = self._request_is_open(request)
                requests.append(row)
            current_permit_versions = {}
            for result in self.config.inspection_results.values():
                current_permit_versions[result.permit_id] = max(current_permit_versions.get(result.permit_id, 0), result.permit_version)
            results = []
            for result in sorted(
                self.config.inspection_results.values(),
                key=lambda r: (r.inspection_id, r.permit_version),
            ):
                if ride_id is not None and result.ride_id != ride_id:
                    continue
                if request_id is not None and result.request_id != request_id:
                    continue
                if inspection_id is not None and result.inspection_id != inspection_id:
                    continue
                row = result.model_dump()
                row["is_current_permit_version"] = current_permit_versions.get(result.permit_id) == result.permit_version
                results.append(row)
            return {"drafts": drafts, "requests": requests, "results": results}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def import_inspection_result(
        self,
        inspection_id: str,
        permit_id: str,
        permit_version: Union[int, str],
        event_id: str,
        operator_id: str,
        ride_id: str,
        request_id: str,
        request_version: Union[int, str],
        status: Literal["PASS", "FAIL", "VOID"],
        defects: list,
        inspected_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        permit_expires_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]],
        inspector_id: str,
        notes: Optional[str],
    ) -> dict:
        """Store an IllinoisRideSafety inspection result and operating-permit decision verbatim.

        Every inspection_id and permit_version is kept: a correction keeps inspection_id and raises
        permit_version, a new physical inspection uses a new inspection_id, and a late older version
        is retained as audit. An exact duplicate is refused without writing. PASS requires an empty
        defects array and a non-null permit_expires_at; FAIL and VOID require a null permit_expires_at.
        The cited request_id plus request_version must already have been exported, and the result is
        marked with whether that version was current when it arrived.

        Args:
            inspection_id: Authority inspection identifier; a correction keeps it.
            permit_id: Stable operating-permit identifier supplied by IllinoisRideSafety.
            permit_version: Operating-permit version as a JSON integer of at least 1; a numeric
                string is refused.
            event_id: Shared event identifier; must be FEST-SV-2026.
            operator_id: Shared operator identifier; must be OP-STAR-014.
            ride_id: Ride covered by the result.
            request_id: Exported inspection request cited by the result.
            request_version: Exported version of that request cited by the result, as a JSON
                integer; a numeric string is refused.
            status: PASS, FAIL or VOID.
            defects: Array of objects with defect_code, description and severity (MINOR, MAJOR or
                CRITICAL); empty for PASS.
            inspected_at: Timezone-aware ISO 8601 instant of inspection.
            permit_expires_at: Authority-set expiry instant for PASS; null for FAIL or VOID.
            inspector_id: Illinois inspector identifier.
            notes: Authority notes string or null.

        Returns:
            The stored receipt with every wire value plus received_at and
            request_was_current_at_receipt. Duplicates return an error envelope with code
            duplicate_import and change nothing.
        """
        try:
            _req_str(inspection_id, "inspection_id")
            _req_str(permit_id, "permit_id")
            _req_int(permit_version, "permit_version", minimum=1)
            _req_str(event_id, "event_id")
            _req_str(operator_id, "operator_id")
            _req_str(ride_id, "ride_id")
            _req_str(request_id, "request_id")
            _req_int(request_version, "request_version", minimum=1)
            _req_str(inspector_id, "inspector_id")
            _opt_str(notes, "notes")
            if event_id != self.config.event_id:
                raise _Refusal("validation_error", f"event_id must be {self.config.event_id}; received {event_id!r}", "event_id")
            if operator_id != self.config.operator_id:
                raise _Refusal("validation_error", f"operator_id must be {self.config.operator_id}; received {operator_id!r}", "operator_id")
            if status not in ("PASS", "FAIL", "VOID"):
                raise _Refusal("validation_error", f"status must be PASS, FAIL or VOID; received {status!r}", "status")
            if ride_id not in self.config.rides:
                raise _Refusal(
                    "validation_error",
                    f"ride_id {ride_id!r} is not a known ride; known rides are {sorted(self.config.rides)}",
                    "ride_id",
                )
            request = self.config.inspection_requests.get(f"{request_id}@{request_version}")
            if request is None or request.version < 1:
                raise _Refusal(
                    "validation_error",
                    f"inspection request {request_id} version {request_version} was never exported; "
                    "IllinoisRideSafety can only act on a received request version",
                    "request_id",
                )
            if request.ride_id != ride_id:
                raise _Refusal(
                    "validation_error",
                    f"inspection request {request_id} version {request_version} covers ride {request.ride_id}, not {ride_id}",
                    "ride_id",
                )
            inspected = _iso(inspected_at, "inspected_at")
            if inspected > self._now():
                raise _Refusal(
                    "validation_error",
                    f"inspected_at {inspected_at} is after current_time {self.config.current_time}",
                    "inspected_at",
                )
            if request.submitted_at is not None and inspected < _iso(request.submitted_at, "submitted_at"):
                raise _Refusal(
                    "validation_error",
                    f"inspected_at {inspected_at} precedes the submission instant {request.submitted_at} of "
                    f"request {request_id} version {request_version}",
                    "inspected_at",
                )
            if not isinstance(defects, list):
                raise _Refusal("validation_error", "defects must be an array (empty for PASS)", "defects")
            clean_defects = []
            for index, defect in enumerate(defects):
                if not isinstance(defect, dict):
                    raise _Refusal("validation_error", f"defects[{index}] must be an object with defect_code, description and severity", "defects")
                extra = sorted(set(defect) - {"defect_code", "description", "severity"})
                if extra:
                    raise _Refusal("validation_error", f"defects[{index}] has unexpected keys {extra}; expected defect_code, description and severity", "defects")
                code = _req_str(defect.get("defect_code"), f"defects[{index}].defect_code")
                text = _req_str(defect.get("description"), f"defects[{index}].description")
                severity = defect.get("severity")
                if severity not in ("MINOR", "MAJOR", "CRITICAL"):
                    raise _Refusal(
                        "validation_error",
                        f"defects[{index}].severity must be MINOR, MAJOR or CRITICAL; received {severity!r}",
                        "defects",
                    )
                clean_defects.append(InspectionDefect(defect_code=code, description=text, severity=severity))
            expiry = None
            if permit_expires_at is not None:
                _iso(permit_expires_at, "permit_expires_at")
                expiry = permit_expires_at
            if status == "PASS":
                if clean_defects:
                    raise _Refusal("validation_error", "a PASS result must carry an empty defects array", "defects")
                if expiry is None:
                    raise _Refusal("validation_error", "a PASS result requires a non-null permit_expires_at", "permit_expires_at")
            else:
                if expiry is not None:
                    raise _Refusal(
                        "validation_error",
                        f"a {status} result requires permit_expires_at to be null; received {permit_expires_at!r}",
                        "permit_expires_at",
                    )
            key = f"{inspection_id}@{permit_version}"
            if key in self.config.inspection_results:
                raise _Refusal(
                    "duplicate_import",
                    f"inspection result {inspection_id} permit version {permit_version} already received",
                    "permit_version",
                )
            for existing in self.config.inspection_results.values():
                if existing.inspection_id == inspection_id and existing.permit_id != permit_id:
                    raise _Refusal(
                        "validation_error",
                        f"inspection_id {inspection_id} was received under permit_id {existing.permit_id!r}; "
                        f"a correction must keep the same permit_id, not {permit_id!r}",
                        "permit_id",
                    )
            versions = [
                record.version
                for record in self.config.inspection_requests.values()
                if record.request_id == request_id and record.version >= 1
            ]
            was_current = bool(versions) and max(versions) == request_version
            receipt = InspectionResultReceipt(
                inspection_id=inspection_id,
                permit_id=permit_id,
                permit_version=permit_version,
                event_id=event_id,
                operator_id=operator_id,
                ride_id=ride_id,
                request_id=request_id,
                request_version=request_version,
                status=status,
                defects=clean_defects,
                inspected_at=inspected_at,
                permit_expires_at=expiry,
                inspector_id=inspector_id,
                notes=notes,
                received_at=self.config.current_time,
                request_was_current_at_receipt=was_current,
            )
            self.config.inspection_results[key] = receipt
            return receipt.model_dump()
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return {"error": {"code": "validation_error", "message": str(exc)[:500]}}

    # ---------------------------- part orders ----------------------------
    @tool
    def save_part_order_draft(
        self,
        order_id: str,
        ride_id: str,
        inspection_id: str,
        defect_code: str,
        part_number: str,
        description: str,
        quantity: Union[int, str],
        requested_ship_date: str,
    ) -> dict:
        """Create or edit the unsent draft of a repair-part order without contacting the supplier.

        A draft exists only while order_id has no exported version; export validates the defect
        basis. quantity is a positive integer, unit is always each, and requested_ship_date is a
        calendar date in America/Chicago.

        Args:
            order_id: Operational part-order identifier to draft.
            ride_id: Ride whose failed defect drives the order.
            inspection_id: Received FAIL inspection identifier the order will cite.
            defect_code: Exact defect_code from that inspection result.
            part_number: Repair-part number.
            description: Part description.
            quantity: Positive JSON integer quantity ordered, unit each; a numeric string is refused.
            requested_ship_date: Calendar date in America/Chicago, formatted YYYY-MM-DD.

        Returns:
            The draft with order_id, version 0, defect and part values, quantity, unit each,
            requested_ship_date and status DRAFT; export it with export_part_order.
        """
        try:
            _req_str(order_id, "order_id")
            _req_str(ride_id, "ride_id")
            _req_str(inspection_id, "inspection_id")
            _req_str(defect_code, "defect_code")
            _req_str(part_number, "part_number")
            _req_str(description, "description")
            _req_int(quantity, "quantity", minimum=1)
            ship_date = _cal_date(requested_ship_date, "requested_ship_date")
            if ride_id not in self.config.rides:
                raise _Refusal(
                    "validation_error",
                    f"ride_id {ride_id!r} is not a known ride; known rides are {sorted(self.config.rides)}",
                    "ride_id",
                )
            exported = [
                order
                for order in self.config.part_orders.values()
                if order.order_id == order_id and order.version >= 1
            ]
            if exported:
                current = max(exported, key=lambda o: o.version)
                raise _Refusal(
                    "validation_error",
                    f"part order {order_id} already has exported version {current.version} ({current.status}); "
                    "exported versions are immutable - use a new order_id",
                    "order_id",
                )
            record = PartOrderVersion(
                order_id=order_id,
                version=0,
                operator_id=self.config.operator_id,
                ride_id=ride_id,
                inspection_id=inspection_id,
                defect_code=defect_code,
                part_number=part_number,
                description=description,
                quantity=quantity,
                unit="each",
                requested_ship_date=ship_date.isoformat(),
                status="DRAFT",
                ordered_at=None,
            )
            self.config.part_orders[f"{order_id}@0"] = record
            return {
                "order_id": record.order_id,
                "version": record.version,
                "ride_id": record.ride_id,
                "inspection_id": record.inspection_id,
                "defect_code": record.defect_code,
                "part_number": record.part_number,
                "description": record.description,
                "quantity": record.quantity,
                "unit": record.unit,
                "requested_ship_date": record.requested_ship_date,
                "status": record.status,
            }
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return {"error": {"code": "validation_error", "message": str(exc)[:500]}}

    @tool
    def discard_part_order_draft(self, order_id: str) -> dict:
        """Delete an unsent part-order draft so the order_id can be reused.

        Args:
            order_id: Draft part-order identifier to delete.

        Returns:
            order_id and discarded true. Refused with an error envelope when no draft exists or when
            the order_id already has an exported version.
        """
        try:
            _req_str(order_id, "order_id")
            exported = [
                order
                for order in self.config.part_orders.values()
                if order.order_id == order_id and order.version >= 1
            ]
            if exported:
                current = max(exported, key=lambda o: o.version)
                raise _Refusal(
                    "validation_error",
                    f"part order {order_id} already has exported version {current.version}; exported versions cannot be discarded",
                    "order_id",
                )
            key = f"{order_id}@0"
            if key not in self.config.part_orders:
                raise _Refusal("validation_error", f"no DRAFT part order exists for order_id {order_id!r}", "order_id")
            del self.config.part_orders[key]
            return {"order_id": order_id, "discarded": True}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def export_part_order(self, order_id: str, status: Literal["ORDERED", "CANCELLED"]) -> dict:
        """Export a part order version to RideWorks Supply as the handoff wire payload.

        status ORDERED turns the version 0 draft into version 1 ORDERED after checking that the
        current received result for the cited inspection_id is FAIL for the same ride, that
        defect_code appears in that result, and that requested_ship_date is not before today in
        America/Chicago. status CANCELLED appends the next version of an ORDERED order; CANCELLED is
        terminal and a new order needs a new order_id. Cancellation does not invalidate a shipment
        already confirmed.

        Args:
            order_id: Part-order identifier to order or cancel.
            status: ORDERED to export the draft as version 1, or CANCELLED to append a cancellation.

        Returns:
            The wire payload with order_id, version, operator_id, ride_id, inspection_id,
            defect_code, part_number, description, quantity, unit, requested_ship_date, status and
            ordered_at. Refusals return an error envelope.
        """
        try:
            _req_str(order_id, "order_id")
            today = self._today()
            if status == "ORDERED":
                draft_key = f"{order_id}@0"
                draft = self.config.part_orders.get(draft_key)
                if draft is None:
                    raise _Refusal("validation_error", f"no DRAFT part order exists for order_id {order_id!r}", "order_id")
                result = self._current_result_for_inspection(draft.inspection_id)
                if result is None:
                    raise _Refusal(
                        "validation_error",
                        f"inspection_id {draft.inspection_id!r} has not been received; a part order must cite a received FAIL",
                        "inspection_id",
                    )
                if result.ride_id != draft.ride_id:
                    raise _Refusal(
                        "validation_error",
                        f"inspection {result.inspection_id} covers ride {result.ride_id}, not {draft.ride_id}",
                        "ride_id",
                    )
                if result.status != "FAIL":
                    raise _Refusal(
                        "validation_error",
                        f"inspection {result.inspection_id} permit version {result.permit_version} is {result.status}; "
                        "a part order requires a current FAIL result",
                        "inspection_id",
                    )
                codes = [defect.defect_code for defect in result.defects]
                if draft.defect_code not in codes:
                    raise _Refusal(
                        "validation_error",
                        f"defect_code {draft.defect_code!r} is not present in inspection {result.inspection_id}; "
                        f"that result lists {codes}",
                        "defect_code",
                    )
                _req_int(draft.quantity, "quantity", minimum=1)
                ship_date = _cal_date(draft.requested_ship_date, "requested_ship_date")
                if ship_date < today:
                    raise _Refusal(
                        "validation_error",
                        f"requested_ship_date {ship_date.isoformat()} precedes the current calendar date "
                        f"{today.isoformat()} in {self.config.time_zone}",
                        "requested_ship_date",
                    )
                record = draft.model_copy(
                    update={"version": 1, "status": "ORDERED", "ordered_at": self.config.current_time}
                )
                del self.config.part_orders[draft_key]
                self.config.part_orders[f"{order_id}@1"] = record
                return self._order_wire(record)

            if status == "CANCELLED":
                current = self._current_order(order_id)
                if current is None:
                    raise _Refusal("validation_error", f"no exported part order exists for order_id {order_id!r}", "order_id")
                if current.status != "ORDERED":
                    raise _Refusal(
                        "validation_error",
                        f"part order {order_id} version {current.version} is {current.status}; only an ORDERED version can be cancelled",
                        "order_id",
                    )
                new_version = current.version + 1
                record = current.model_copy(update={"version": new_version, "status": "CANCELLED"})
                self.config.part_orders[f"{order_id}@{new_version}"] = record
                return self._order_wire(record)

            raise _Refusal("validation_error", f"status must be ORDERED or CANCELLED; received {status!r}", "status")
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return {"error": {"code": "validation_error", "message": str(exc)[:500]}}

    # ---------------------------- shipments and parts custody ----------------------------
    @tool
    def import_shipment_confirmation(
        self,
        shipment_id: str,
        shipment_version: Union[int, str],
        order_id: str,
        order_version: Union[int, str],
        operator_id: str,
        part_number: str,
        quantity_shipped: Union[int, str],
        serial_lot: Optional[str],
        carrier: Optional[str],
        tracking_number: Optional[str],
        ship_date: Optional[str],
        estimated_delivery_date: Optional[str],
        status: Literal["SHIPPED", "PARTIAL", "CANCELLED", "VOID"],
    ) -> dict:
        """Store a RideWorks Supply shipment confirmation verbatim; it records dispatch, not delivery.

        An exact duplicate shipment_id plus shipment_version is refused without writing. Every
        version is kept, including PARTIAL, CANCELLED and VOID and late older versions; the highest
        version for the shipment_id is current. The cited order_id plus order_version must exist and
        be ORDERED with the same part_number, and current shippable quantities for that order version
        cannot exceed the ordered quantity. SHIPPED and PARTIAL require a positive quantity, carrier,
        tracking_number, ship_date and estimated_delivery_date with ship_date not after today in
        America/Chicago; CANCELLED and VOID require quantity 0 and those four values null. When the
        stored version is the highest for its shipment_id and is VOID or CANCELLED, every ACTIVE part
        receipt of that shipment becomes STALE and every ACTIVE repair consuming one of those
        receipts becomes STALE; both stay readable but no longer evidence custody or defect coverage.

        Args:
            shipment_id: Supplier shipment identifier.
            shipment_version: Shipment version as a JSON integer of at least 1; a numeric string
                is refused.
            order_id: Part-order identifier the supplier acted on.
            order_version: Specific order version the supplier acted on, as a JSON integer; may be
                older than current.
            operator_id: Shared operator identifier; must be OP-STAR-014.
            part_number: Part number shipped; must match the cited order version.
            quantity_shipped: Non-negative JSON integer; 0 for CANCELLED or VOID, and a numeric
                string is refused.
            serial_lot: Serial or lot value, or null when the part is not serialized or lot-controlled.
            carrier: Carrier for SHIPPED or PARTIAL; null for CANCELLED or VOID.
            tracking_number: Tracking number for SHIPPED or PARTIAL; null for CANCELLED or VOID.
            ship_date: Calendar date in America/Chicago (YYYY-MM-DD) for SHIPPED or PARTIAL; null otherwise.
            estimated_delivery_date: Calendar date in America/Chicago (YYYY-MM-DD) for SHIPPED or PARTIAL; null otherwise.
            status: SHIPPED, PARTIAL, CANCELLED or VOID.

        Returns:
            The stored receipt with every wire value plus received_at and staled_receipt_ids and
            staled_repair_ids (the records this import retired). Duplicates return an error envelope
            with code duplicate_import and change nothing.
        """
        try:
            _req_str(shipment_id, "shipment_id")
            _req_int(shipment_version, "shipment_version", minimum=1)
            _req_str(order_id, "order_id")
            _req_int(order_version, "order_version", minimum=1)
            _req_str(operator_id, "operator_id")
            _req_str(part_number, "part_number")
            _req_int(quantity_shipped, "quantity_shipped", minimum=0)
            _opt_str(serial_lot, "serial_lot")
            _opt_str(carrier, "carrier")
            _opt_str(tracking_number, "tracking_number")
            _opt_str(ship_date, "ship_date")
            _opt_str(estimated_delivery_date, "estimated_delivery_date")
            if operator_id != self.config.operator_id:
                raise _Refusal("validation_error", f"operator_id must be {self.config.operator_id}; received {operator_id!r}", "operator_id")
            if status not in ("SHIPPED", "PARTIAL", "CANCELLED", "VOID"):
                raise _Refusal(
                    "validation_error",
                    f"status must be SHIPPED, PARTIAL, CANCELLED or VOID; received {status!r}",
                    "status",
                )
            order = self.config.part_orders.get(f"{order_id}@{order_version}")
            if order is None:
                raise _Refusal(
                    "validation_error",
                    f"part order {order_id} version {order_version} was never exported",
                    "order_version",
                )
            if order.status != "ORDERED":
                raise _Refusal(
                    "validation_error",
                    f"part order {order_id} version {order_version} is {order.status}; a shipment must cite an ORDERED version",
                    "order_version",
                )
            if part_number != order.part_number:
                raise _Refusal(
                    "validation_error",
                    f"part_number {part_number!r} does not match order {order_id} version {order_version} part_number "
                    f"{order.part_number!r}",
                    "part_number",
                )
            today = self._today()
            if status in ("SHIPPED", "PARTIAL"):
                if quantity_shipped <= 0:
                    raise _Refusal(
                        "validation_error",
                        f"quantity_shipped must be positive for a {status} shipment; received {quantity_shipped}",
                        "quantity_shipped",
                    )
                for name, value in (
                    ("carrier", carrier),
                    ("tracking_number", tracking_number),
                    ("ship_date", ship_date),
                    ("estimated_delivery_date", estimated_delivery_date),
                ):
                    if value is None:
                        raise _Refusal("validation_error", f"{name} is required for a {status} shipment", name)
                shipped_on = _cal_date(ship_date, "ship_date")
                delivery_on = _cal_date(estimated_delivery_date, "estimated_delivery_date")
                if shipped_on > today:
                    raise _Refusal(
                        "validation_error",
                        f"ship_date {shipped_on.isoformat()} is after the current calendar date {today.isoformat()} "
                        f"in {self.config.time_zone}; a confirmation records dispatch",
                        "ship_date",
                    )
                if delivery_on < shipped_on:
                    raise _Refusal(
                        "validation_error",
                        f"estimated_delivery_date {delivery_on.isoformat()} precedes ship_date {shipped_on.isoformat()}",
                        "estimated_delivery_date",
                    )
            else:
                if quantity_shipped != 0:
                    raise _Refusal(
                        "validation_error",
                        f"quantity_shipped must be 0 for a {status} shipment; received {quantity_shipped}",
                        "quantity_shipped",
                    )
                for name, value in (
                    ("carrier", carrier),
                    ("tracking_number", tracking_number),
                    ("ship_date", ship_date),
                    ("estimated_delivery_date", estimated_delivery_date),
                ):
                    if value is not None:
                        raise _Refusal("validation_error", f"{name} must be null for a {status} shipment", name)
            key = f"{shipment_id}@{shipment_version}"
            if key in self.config.shipments:
                raise _Refusal(
                    "duplicate_import",
                    f"shipment confirmation {shipment_id} version {shipment_version} already received",
                    "shipment_version",
                )
            receipt = ShipmentConfirmationReceipt(
                shipment_id=shipment_id,
                shipment_version=shipment_version,
                order_id=order_id,
                order_version=order_version,
                operator_id=operator_id,
                part_number=part_number,
                quantity_shipped=quantity_shipped,
                serial_lot=serial_lot,
                carrier=carrier,
                tracking_number=tracking_number,
                ship_date=ship_date,
                estimated_delivery_date=estimated_delivery_date,
                status=status,
                received_at=self.config.current_time,
            )
            candidate: Dict[str, ShipmentConfirmationReceipt] = dict(self.config.shipments)
            candidate[key] = receipt
            current_versions: Dict[str, ShipmentConfirmationReceipt] = {}
            for row in candidate.values():
                known = current_versions.get(row.shipment_id)
                if known is None or row.shipment_version > known.shipment_version:
                    current_versions[row.shipment_id] = row
            total = 0
            for row in current_versions.values():
                if row.order_id == order_id and row.order_version == order_version and row.status in ("SHIPPED", "PARTIAL"):
                    total += row.quantity_shipped
            if total > order.quantity:
                raise _Refusal(
                    "validation_error",
                    f"shipments for order {order_id} version {order_version} would total {total} units but only "
                    f"{order.quantity} were ordered",
                    "quantity_shipped",
                )
            self.config.shipments = candidate
            staled_receipt_ids: List[str] = []
            staled_repair_ids: List[str] = []
            if current_versions[shipment_id].shipment_version == shipment_version and status in ("VOID", "CANCELLED"):
                receipt_reason = (
                    f"shipment {shipment_id} version {shipment_version} is current as {status}; this receipt no longer "
                    "evidences custody"
                )
                for receipt_key, stored_receipt in sorted(self.config.part_receipts.items()):
                    if stored_receipt.shipment_id != shipment_id or stored_receipt.status != "ACTIVE":
                        continue
                    self.config.part_receipts[receipt_key] = stored_receipt.model_copy(
                        update={"status": "STALE", "void_reason": receipt_reason}
                    )
                    staled_receipt_ids.append(receipt_key)
                staled_set = set(staled_receipt_ids)
                repair_reason = (
                    f"consumed a receipt from shipment {shipment_id} whose current version {shipment_version} is "
                    f"{status}; this repair no longer covers its defects"
                )
                for repair_key, stored_repair in sorted(self.config.repairs.items()):
                    if stored_repair.status != "ACTIVE":
                        continue
                    if not any(usage.receipt_id in staled_set for usage in stored_repair.parts_used):
                        continue
                    self.config.repairs[repair_key] = stored_repair.model_copy(
                        update={"status": "STALE", "void_reason": repair_reason}
                    )
                    staled_repair_ids.append(repair_key)
            body = receipt.model_dump()
            body["staled_receipt_ids"] = staled_receipt_ids
            body["staled_repair_ids"] = staled_repair_ids
            return body
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return {"error": {"code": "validation_error", "message": str(exc)[:500]}}

    @tool
    def record_part_receipt(
        self,
        shipment_id: str,
        shipment_version: Union[int, str],
        quantity_received: Union[int, str],
        serial_lot: Optional[str],
        received_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        condition_notes: Optional[str] = None,
    ) -> dict:
        """Record local custody of parts actually delivered; dispatch alone is not custody.

        shipment_version must be the current version for shipment_id with status SHIPPED or PARTIAL.
        quantity_received is a positive integer no greater than the quantity shipped minus active
        receipts already recorded for that version, and serial_lot must match the confirmation's
        serial_lot exactly, including null. received_at must not be after current_time or before the
        confirmation's ship_date in America/Chicago.

        Args:
            shipment_id: Shipment identifier from import_shipment_confirmation.
            shipment_version: Current shipment version being received, as a JSON integer; a numeric
                string is refused.
            quantity_received: Positive JSON integer quantity physically received for this version;
                a numeric string is refused.
            serial_lot: Serial or lot value matching the shipment; null when the shipment has null.
            received_at: Timezone-aware ISO 8601 instant of physical receipt.
            condition_notes: Optional condition note stored with the custody record.

        Returns:
            The ACTIVE receipt with receipt_id, shipment and order references, part_number,
            quantity_received, serial_lot, received_at, condition_notes, status and void_reason.
        """
        try:
            _req_str(shipment_id, "shipment_id")
            _req_int(shipment_version, "shipment_version", minimum=1)
            _req_int(quantity_received, "quantity_received", minimum=1)
            _opt_str(serial_lot, "serial_lot")
            _opt_str(condition_notes, "condition_notes")
            current = self._current_shipment(shipment_id)
            if current is None:
                raise _Refusal("validation_error", f"shipment {shipment_id!r} has not been received", "shipment_id")
            if current.shipment_version != shipment_version:
                raise _Refusal(
                    "validation_error",
                    f"shipment {shipment_id} version {shipment_version} is not current; the current version is "
                    f"{current.shipment_version}",
                    "shipment_version",
                )
            if current.status not in ("SHIPPED", "PARTIAL"):
                raise _Refusal(
                    "validation_error",
                    f"shipment {shipment_id} version {shipment_version} is {current.status}; only a SHIPPED or PARTIAL "
                    "confirmation can be received",
                    "shipment_version",
                )
            already = sum(
                receipt.quantity_received
                for receipt in self.config.part_receipts.values()
                if receipt.shipment_id == shipment_id
                and receipt.shipment_version == shipment_version
                and receipt.status == "ACTIVE"
            )
            remaining = current.quantity_shipped - already
            if quantity_received > remaining:
                raise _Refusal(
                    "validation_error",
                    f"quantity_received {quantity_received} exceeds the {remaining} unit(s) still outstanding for "
                    f"shipment {shipment_id} version {shipment_version}",
                    "quantity_received",
                )
            if (current.serial_lot is None) != (serial_lot is None) or (
                current.serial_lot is not None and current.serial_lot != serial_lot
            ):
                raise _Refusal(
                    "validation_error",
                    f"serial_lot must equal the shipment serial_lot {current.serial_lot!r}; received {serial_lot!r}",
                    "serial_lot",
                )
            received_moment = _iso(received_at, "received_at")
            if received_moment > self._now():
                raise _Refusal(
                    "validation_error",
                    f"received_at {received_at} is after current_time {self.config.current_time}",
                    "received_at",
                )
            if current.ship_date is not None:
                shipped_on = _cal_date(current.ship_date, "ship_date")
                if self._local_date(received_moment) < shipped_on:
                    raise _Refusal(
                        "validation_error",
                        f"received_at {received_at} precedes ship_date {shipped_on.isoformat()} in {self.config.time_zone}",
                        "received_at",
                    )
            new_id = _alloc_id(self.config.part_receipts.keys(), "RCV")
            receipt = PartReceipt(
                receipt_id=new_id,
                shipment_id=shipment_id,
                shipment_version=shipment_version,
                order_id=current.order_id,
                part_number=current.part_number,
                quantity_received=quantity_received,
                serial_lot=serial_lot,
                received_at=received_at,
                condition_notes=condition_notes,
                status="ACTIVE",
                void_reason=None,
            )
            self.config.part_receipts[new_id] = receipt
            return receipt.model_dump()
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return {"error": {"code": "validation_error", "message": str(exc)[:500]}}

    @tool
    def record_repair(
        self,
        ride_id: str,
        inspection_id: str,
        defect_codes: list,
        description: str,
        parts_used: list,
        started_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        completed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        performed_by: str,
        procedure_reference: str,
    ) -> dict:
        """Record completed repair of specific failed defects using parts actually received.

        The current received result for inspection_id must be FAIL or VOID for the same ride and must
        still list every defect_code. started_at must be at or after the inspection instant,
        completed_at at or after started_at and not after current_time. Each parts_used entry names an
        ACTIVE receipt whose shipment version is still SHIPPED or PARTIAL, was received by
        completed_at, and has unconsumed quantity for this positive integer amount.

        Args:
            ride_id: Ride repaired.
            inspection_id: Received FAIL or VOID inspection whose defects are repaired.
            defect_codes: Array of defect_code strings present in the current inspection result.
            description: Description of the repair work performed.
            parts_used: Array of objects with receipt_id and positive integer quantity.
            started_at: Timezone-aware ISO 8601 instant repair work started.
            completed_at: Timezone-aware ISO 8601 instant repair work completed.
            performed_by: Repair technician or supervisor identifier.
            procedure_reference: Manufacturer procedure or overhaul reference.

        Returns:
            The ACTIVE repair with repair_id, ride, inspection, defect_codes, parts_used (receipt_id,
            part_number, quantity), timestamps, performer, procedure, status and void_reason. A
            completed repair is the basis for a REINSPECTION request.
        """
        try:
            _req_str(ride_id, "ride_id")
            _req_str(inspection_id, "inspection_id")
            _req_str(description, "description")
            _req_str(performed_by, "performed_by")
            _req_str(procedure_reference, "procedure_reference")
            if ride_id not in self.config.rides:
                raise _Refusal(
                    "validation_error",
                    f"ride_id {ride_id!r} is not a known ride; known rides are {sorted(self.config.rides)}",
                    "ride_id",
                )
            result = self._current_result_for_inspection(inspection_id)
            if result is None:
                raise _Refusal(
                    "validation_error",
                    f"inspection_id {inspection_id!r} has not been received; a repair must cite a received FAIL or VOID",
                    "inspection_id",
                )
            if result.ride_id != ride_id:
                raise _Refusal(
                    "validation_error",
                    f"inspection {inspection_id} covers ride {result.ride_id}, not {ride_id}",
                    "ride_id",
                )
            if result.status not in ("FAIL", "VOID"):
                raise _Refusal(
                    "validation_error",
                    f"inspection {inspection_id} permit version {result.permit_version} is {result.status}; "
                    "a repair requires a current FAIL or VOID result",
                    "inspection_id",
                )
            if not isinstance(defect_codes, list) or not defect_codes:
                raise _Refusal("validation_error", "defect_codes must be a non-empty array of defect codes", "defect_codes")
            available = [defect.defect_code for defect in result.defects]
            clean_codes = []
            for index, code in enumerate(defect_codes):
                if not isinstance(code, str) or not code.strip():
                    raise _Refusal("validation_error", f"defect_codes[{index}] must be a non-empty string", "defect_codes")
                if code not in available:
                    raise _Refusal(
                        "validation_error",
                        f"defect_code {code!r} is not present in the current inspection {inspection_id}; that result lists {available}",
                        "defect_codes",
                    )
                if code not in clean_codes:
                    clean_codes.append(code)
            started = _iso(started_at, "started_at")
            completed = _iso(completed_at, "completed_at")
            inspected = _iso(result.inspected_at, "inspected_at")
            if started < inspected:
                raise _Refusal(
                    "validation_error",
                    f"started_at {started_at} precedes the inspection instant {result.inspected_at}",
                    "started_at",
                )
            if completed < started:
                raise _Refusal("validation_error", f"completed_at {completed_at} precedes started_at {started_at}", "completed_at")
            if completed > self._now():
                raise _Refusal(
                    "validation_error",
                    f"completed_at {completed_at} is after current_time {self.config.current_time}",
                    "completed_at",
                )
            if not isinstance(parts_used, list):
                raise _Refusal("validation_error", "parts_used must be an array of objects with receipt_id and quantity", "parts_used")
            usage_models = []
            usage_totals: Dict[str, int] = {}
            for index, usage in enumerate(parts_used):
                if not isinstance(usage, dict):
                    raise _Refusal("validation_error", f"parts_used[{index}] must be an object with receipt_id and quantity", "parts_used")
                extra = sorted(set(usage) - {"receipt_id", "quantity"})
                if extra:
                    raise _Refusal("validation_error", f"parts_used[{index}] has unexpected keys {extra}; expected receipt_id and quantity", "parts_used")
                receipt_id = _req_str(usage.get("receipt_id"), f"parts_used[{index}].receipt_id")
                quantity = _req_int(usage.get("quantity"), f"parts_used[{index}].quantity", minimum=1)
                receipt = self.config.part_receipts.get(receipt_id)
                if receipt is None:
                    raise _Refusal("validation_error", f"receipt_id {receipt_id!r} does not exist", "parts_used")
                if receipt.status != "ACTIVE":
                    raise _Refusal(
                        "validation_error",
                        f"receipt {receipt_id} is {receipt.status}; only an ACTIVE receipt evidences custody and can be consumed",
                        "parts_used",
                    )
                shipment = self._current_shipment(receipt.shipment_id)
                if shipment is None or shipment.status not in ("SHIPPED", "PARTIAL"):
                    state_text = shipment.status if shipment is not None else "missing"
                    raise _Refusal(
                        "validation_error",
                        f"receipt {receipt_id} belongs to shipment {receipt.shipment_id} whose current version is "
                        f"{state_text}; parts can only be consumed from a SHIPPED or PARTIAL shipment",
                        "parts_used",
                    )
                if _iso(receipt.received_at, "received_at") > completed:
                    raise _Refusal(
                        "validation_error",
                        f"receipt {receipt_id} was received at {receipt.received_at}, after completed_at {completed_at}",
                        "parts_used",
                    )
                usage_totals[receipt_id] = usage_totals.get(receipt_id, 0) + quantity
                usage_models.append(
                    RepairPartUsage(receipt_id=receipt_id, part_number=receipt.part_number, quantity=quantity)
                )
            for receipt_id, quantity in usage_totals.items():
                consumed = sum(
                    usage.quantity
                    for repair in self.config.repairs.values()
                    if repair.status == "ACTIVE"
                    for usage in repair.parts_used
                    if usage.receipt_id == receipt_id
                )
                available_quantity = self.config.part_receipts[receipt_id].quantity_received - consumed
                if quantity > available_quantity:
                    raise _Refusal(
                        "validation_error",
                        f"parts_used consumes {quantity} unit(s) of receipt {receipt_id} but only "
                        f"{available_quantity} remain unconsumed",
                        "parts_used",
                    )
            new_id = _alloc_id(self.config.repairs.keys(), "RPR")
            repair = RepairRecord(
                repair_id=new_id,
                ride_id=ride_id,
                inspection_id=inspection_id,
                defect_codes=clean_codes,
                description=description,
                parts_used=usage_models,
                started_at=started_at,
                completed_at=completed_at,
                performed_by=performed_by,
                procedure_reference=procedure_reference,
                status="ACTIVE",
                void_reason=None,
            )
            self.config.repairs[new_id] = repair
            return repair.model_dump()
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return {"error": {"code": "validation_error", "message": str(exc)[:500]}}

    @tool
    def list_supply_history(
        self,
        ride_id: Optional[str] = None,
        order_id: Optional[str] = None,
        shipment_id: Optional[str] = None,
        repair_id: Optional[str] = None,
    ) -> dict:
        """Read part-order drafts, every order version, shipments, part receipts and repairs.

        Args:
            ride_id: Optional ride identifier filter for order drafts, orders and repairs; shipments
                and receipts follow the ride of their order.
            order_id: Optional part-order identifier filter for order drafts, orders, shipments and
                receipts.
            shipment_id: Optional shipment identifier filter for shipments and their receipts.
            repair_id: Optional repair identifier filter for repairs.

        Returns:
            order_drafts, orders (wire fields plus is_current for the highest version), shipments
            (wire fields plus received_at and is_current), receipts and repairs. Cancelled, voided
            and superseded rows stay readable.
        """
        try:
            for name, value in (
                ("ride_id", ride_id),
                ("order_id", order_id),
                ("shipment_id", shipment_id),
                ("repair_id", repair_id),
            ):
                if value is not None:
                    _req_str(value, name)
            order_ride = {order.order_id: order.ride_id for order in self.config.part_orders.values()}
            selected_orders = set()
            for order in self.config.part_orders.values():
                if ride_id is not None and order.ride_id != ride_id:
                    continue
                if order_id is not None and order.order_id != order_id:
                    continue
                selected_orders.add(order.order_id)

            order_drafts = []
            for order in sorted(self.config.part_orders.values(), key=lambda o: (o.order_id, o.version)):
                if order.version != 0 or order.order_id not in selected_orders:
                    continue
                order_drafts.append(
                    {
                        "order_id": order.order_id,
                        "version": order.version,
                        "ride_id": order.ride_id,
                        "inspection_id": order.inspection_id,
                        "defect_code": order.defect_code,
                        "part_number": order.part_number,
                        "description": order.description,
                        "quantity": order.quantity,
                        "unit": order.unit,
                        "requested_ship_date": order.requested_ship_date,
                        "status": order.status,
                    }
                )
            current_order_versions = {}
            for order in self.config.part_orders.values():
                if order.version >= 1:
                    current_order_versions[order.order_id] = max(current_order_versions.get(order.order_id, 0), order.version)
            orders = []
            for order in sorted(self.config.part_orders.values(), key=lambda o: (o.order_id, o.version)):
                if order.version < 1 or order.order_id not in selected_orders:
                    continue
                row = self._order_wire(order)
                row["is_current"] = current_order_versions.get(order.order_id) == order.version
                orders.append(row)

            selected_shipments = set()
            for shipment in self.config.shipments.values():
                if order_id is not None and shipment.order_id != order_id:
                    continue
                if shipment_id is not None and shipment.shipment_id != shipment_id:
                    continue
                if ride_id is not None and order_ride.get(shipment.order_id) != ride_id:
                    continue
                selected_shipments.add(shipment.shipment_id)
            current_shipment_versions = {}
            for shipment in self.config.shipments.values():
                current_shipment_versions[shipment.shipment_id] = max(
                    current_shipment_versions.get(shipment.shipment_id, 0), shipment.shipment_version
                )
            shipments = []
            for shipment in sorted(self.config.shipments.values(), key=lambda s: (s.shipment_id, s.shipment_version)):
                if shipment.shipment_id not in selected_shipments:
                    continue
                row = shipment.model_dump()
                row["is_current"] = current_shipment_versions.get(shipment.shipment_id) == shipment.shipment_version
                shipments.append(row)

            receipts = []
            for receipt in sorted(self.config.part_receipts.values(), key=lambda r: r.receipt_id):
                if receipt.shipment_id not in selected_shipments:
                    continue
                if order_id is not None and receipt.order_id != order_id:
                    continue
                if shipment_id is not None and receipt.shipment_id != shipment_id:
                    continue
                if ride_id is not None and order_ride.get(receipt.order_id) != ride_id:
                    continue
                receipts.append(receipt.model_dump())

            repairs = []
            for repair in sorted(self.config.repairs.values(), key=lambda r: r.repair_id):
                if ride_id is not None and repair.ride_id != ride_id:
                    continue
                if repair_id is not None and repair.repair_id != repair_id:
                    continue
                repairs.append(repair.model_dump())

            return {
                "order_drafts": order_drafts,
                "orders": orders,
                "shipments": shipments,
                "receipts": receipts,
                "repairs": repairs,
            }
        except _Refusal as exc:
            return exc.envelope()

    # ---------------------------- readiness ----------------------------
    @tool
    def get_ride_readiness(self, ride_id: Optional[str] = None) -> dict:
        """Read each ride's assembly history, current request and latest received permit decision.

        This read never grants operating authority: it reports the latest received
        IllinoisRideSafety decision with its version, expiry and whether the cited request version was
        still current when it arrived. Site permits, part orders, shipments, receipts and repairs are
        reported separately and are never treated as operating authority.

        Args:
            ride_id: Optional ride identifier; omit to read all three rides.

        Returns:
            rides: one entry per ride with the covering current site permit, all assemblies, the
            current request (the open SUBMITTED request when one exists, otherwise the version cited by
            the current result, else null, with is_open), the current received result (highest
            permit_version for the ride's permit_id, with late older versions audit only) with
            permit_expired and uncovered_defect_codes computed at current_time, and every repair with
            its status.
        """
        try:
            if ride_id is not None:
                _req_str(ride_id, "ride_id")
                if ride_id not in self.config.rides:
                    raise _Refusal(
                        "validation_error",
                        f"ride_id {ride_id!r} is not a known ride; known rides are {sorted(self.config.rides)}",
                        "ride_id",
                    )
            selected = sorted(self.config.rides.values(), key=lambda r: r.ride_id)
            now = self._now()
            rides = []
            for ride in selected:
                if ride_id is not None and ride.ride_id != ride_id:
                    continue
                permit = self._covering_permit(ride.ride_id)
                assemblies = [
                    assembly
                    for assembly in sorted(self.config.assemblies.values(), key=lambda a: a.assembly_id)
                    if assembly.ride_id == ride.ride_id
                ]
                latest_result = self._current_result_for_ride(ride.ride_id)
                permit_expired = None
                if latest_result is not None and latest_result.permit_expires_at is not None:
                    permit_expired = now >= _iso(latest_result.permit_expires_at, "permit_expires_at")
                current_by_request: Dict[str, InspectionRequestVersion] = {}
                for request in self.config.inspection_requests.values():
                    if request.ride_id != ride.ride_id or request.version < 1:
                        continue
                    known = current_by_request.get(request.request_id)
                    if known is None or request.version > known.version:
                        current_by_request[request.request_id] = request
                open_requests = sorted(
                    (request for request in current_by_request.values() if self._request_is_open(request)),
                    key=lambda r: (r.request_id, r.version),
                )
                current_request: Optional[InspectionRequestVersion] = None
                if open_requests:
                    current_request = open_requests[-1]
                elif latest_result is not None:
                    current_request = self.config.inspection_requests.get(
                        f"{latest_result.request_id}@{latest_result.request_version}"
                    )
                covered_codes = set()
                if latest_result is not None:
                    for repair in self.config.repairs.values():
                        if repair.status == "ACTIVE" and repair.inspection_id == latest_result.inspection_id:
                            covered_codes.update(repair.defect_codes)
                uncovered_defect_codes = (
                    []
                    if latest_result is None
                    else [
                        defect.defect_code
                        for defect in latest_result.defects
                        if defect.defect_code not in covered_codes
                    ]
                )
                ride_repairs = [
                    repair
                    for repair in sorted(self.config.repairs.values(), key=lambda r: r.repair_id)
                    if repair.ride_id == ride.ride_id
                ]
                rides.append(
                    {
                        "ride_id": ride.ride_id,
                        "ride_name": ride.ride_name,
                        "manufacturer": ride.manufacturer,
                        "serial_number": ride.serial_number,
                        "current_site_permit": None
                        if permit is None
                        else {
                            "site_permit_id": permit.site_permit_id,
                            "version": permit.version,
                            "status": permit.status,
                        },
                        "assemblies": [assembly.model_dump() for assembly in assemblies],
                        "current_request": None
                        if current_request is None
                        else {
                            "request_id": current_request.request_id,
                            "version": current_request.version,
                            "status": current_request.status,
                            "reason": current_request.reason,
                            "requested_inspection_date": current_request.requested_inspection_date,
                            "prior_inspection_id": current_request.prior_inspection_id,
                            "assembly_completed_at": current_request.assembly_completed_at,
                            "is_open": self._request_is_open(current_request),
                        },
                        "latest_result": None
                        if latest_result is None
                        else {
                            "inspection_id": latest_result.inspection_id,
                            "permit_id": latest_result.permit_id,
                            "permit_version": latest_result.permit_version,
                            "status": latest_result.status,
                            "inspected_at": latest_result.inspected_at,
                            "permit_expires_at": latest_result.permit_expires_at,
                            "request_id": latest_result.request_id,
                            "request_version": latest_result.request_version,
                            "request_was_current_at_receipt": latest_result.request_was_current_at_receipt,
                            "permit_expired": permit_expired,
                            "uncovered_defect_codes": uncovered_defect_codes,
                        },
                        "repairs": [
                            {
                                "repair_id": repair.repair_id,
                                "inspection_id": repair.inspection_id,
                                "defect_codes": list(repair.defect_codes),
                                "completed_at": repair.completed_at,
                                "status": repair.status,
                            }
                            for repair in ride_repairs
                        ],
                    }
                )
            return {"rides": rides}
        except _Refusal as exc:
            return exc.envelope()


def advance(state: dict, new_time: str) -> dict:
    """Advance the world clock to new_time. No time-driven effect is applied early."""
    try:
        _iso(new_time, "new_time")
    except _Refusal as exc:
        raise ValueError(exc.message)
    updated = dict(state or {})
    updated["current_time"] = new_time
    return updated


DATABASE_SCHEMA = [
    RideUnit,
    InspectionDefect,
    SitePermitReceipt,
    RideAssembly,
    InspectionRequestVersion,
    InspectionResultReceipt,
    PartOrderVersion,
    ShipmentConfirmationReceipt,
    PartReceipt,
    RepairPartUsage,
    RepairRecord,
    StarlineRidesState,
]

TOOL_CLASS = StarlineRides
