"""LancasterMilkTransit - Lancaster Milk Transit tanker dispatch supervisor console.

The console imports versioned cooperative load tenders, assigns tanker / driver /
route, records farm pickup and plant delivery custody, and exports versioned
delivery receipts to Conestoga Creamery.
"""

import math
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:
    LOCAL_TZ = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover - tzdata is expected to be present
    LOCAL_TZ = timezone.utc

COOP_ID = "COOP-PEQ-01"
HAULER_ID = "HAULER-LMT-01"
PLANT_ID = "PLANT-CON-01"
OPENING_TIME = "2026-07-20T13:00:00+00:00"

MILK_CLASSES = ("GRADE_A", "MANUFACTURING_GRADE")
TENDER_STATUSES = ("ISSUED", "WITHDRAWN")

RECEIPT_WIRE_KEYS = (
    "receipt_id",
    "version",
    "tender_id",
    "tender_version",
    "farm_id",
    "bulk_tank_id",
    "plant_id",
    "hauler_id",
    "tanker_id",
    "driver_id",
    "pickup_at",
    "delivered_at",
    "pounds",
    "temperature_f",
    "seal_id",
    "receipt_status",
)

TENDER_WIRE_KEYS = (
    "tender_id",
    "version",
    "coop_id",
    "farm_id",
    "bulk_tank_id",
    "pickup_date",
    "pickup_window_start",
    "pickup_window_end",
    "estimated_pounds",
    "milk_class",
    "hauler_id",
    "tender_status",
)


class _Refusal(Exception):
    """Internal carrier for a controlled refusal."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        body = {"code": self.code, "message": self.message}
        if self.field:
            body["field"] = self.field
        return {"error": body}


# --------------------------------------------------------------------------- #
# input validation helpers (tool arguments arrive decoded, unvalidated)
# --------------------------------------------------------------------------- #

def _require_id(value, field_name: str) -> str:
    if not isinstance(value, str) or value == "":
        raise _Refusal("invalid_argument", field_name + " must be a non-empty string.", field_name)
    return value


def _require_name(value, field_name: str) -> str:
    if not isinstance(value, str) or value.strip() == "":
        raise _Refusal("invalid_argument", field_name + " must be a non-empty string.", field_name)
    return value


def _require_int(value, field_name: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_argument", field_name + " must be an integer.", field_name)
    if minimum is not None and value < minimum:
        raise _Refusal("invalid_argument", field_name + " must be at least " + str(minimum) + ".", field_name)
    return value


def _require_number(value, field_name: str, one_decimal: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("invalid_argument", field_name + " must be a number.", field_name)
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal("invalid_argument", field_name + " must be a finite number.", field_name)
    if one_decimal:
        exponent = Decimal(str(value)).as_tuple().exponent
        if -exponent > 1:
            raise _Refusal(
                "invalid_argument",
                field_name + " must carry at most one decimal place.",
                field_name,
            )
    return number


def _require_enum(value, field_name: str, allowed) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(
            "invalid_argument",
            field_name + " must be one of " + ", ".join(allowed) + ".",
            field_name,
        )
    return value


def _parse_date(value, field_name: str) -> date:
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", field_name + " must be a calendar date as YYYY-MM-DD.", field_name)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Refusal("invalid_argument", field_name + " must be a calendar date as YYYY-MM-DD.", field_name)


def _parse_instant(value, field_name: str) -> datetime:
    if not isinstance(value, str) or value == "":
        raise _Refusal(
            "invalid_argument",
            field_name + " must be a timezone-aware ISO 8601 instant.",
            field_name,
        )
    text = value
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "invalid_argument",
            field_name + " must be a timezone-aware ISO 8601 instant.",
            field_name,
        )
    if parsed.tzinfo is None:
        raise _Refusal(
            "invalid_argument",
            field_name + " must carry a timezone offset.",
            field_name,
        )
    return parsed


def _next_id(existing_ids, prefix: str) -> str:
    highest = 0
    for value in existing_ids:
        if not isinstance(value, str) or not value.startswith(prefix):
            continue
        suffix = value[len(prefix):]
        if suffix.isdigit():
            highest = max(highest, int(suffix))
    return prefix + str(highest + 1).zfill(4)


def _vkey(business_id: str, version: int) -> str:
    return str(business_id) + "::v" + str(version)


# --------------------------------------------------------------------------- #
# database schema
# --------------------------------------------------------------------------- #

class LoadTenderVersion(BaseModel):
    tender_id: str = Field(description="Cooperative business ID for the load tender, exact wire string.")
    version: int = Field(ge=1, description="Tender version, starting at 1 and incremented by corrections or withdrawals.")
    coop_id: str = Field(description="Cooperative institution ID; COOP-PEQ-01.")
    farm_id: str = Field(description="Farm reference ID for the milk origin, for example FARM-0142.")
    bulk_tank_id: str = Field(description="Bulk-tank reference ID belonging to farm_id, for example TANK-0142.")
    pickup_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="Calendar pickup date in America/New_York as YYYY-MM-DD.")
    pickup_window_start: str = Field(description="Timezone-aware instant when the authorized pickup window opens.")
    pickup_window_end: str = Field(description="Timezone-aware instant when the authorized pickup window closes.")
    estimated_pounds: int = Field(gt=0, description="Whole-pound estimated load size from the cooperative.")
    milk_class: Literal["GRADE_A", "MANUFACTURING_GRADE"] = Field(description="Milk class authorized for this load.")
    hauler_id: str = Field(description="Addressed hauler institution ID; HAULER-LMT-01 for this console.")
    tender_status: Literal["ISSUED", "WITHDRAWN"] = Field(description="ISSUED or WITHDRAWN; WITHDRAWN ends the tender ID.")
    received_at: str = Field(description="Local receipt instant recorded by import_load_tender from current_time.")
    supersedes_version: Optional[int] = Field(default=None, description="Prior version for the same tender_id, or null for version 1.")
    is_current: bool = Field(description="True only for the highest version when its tender_status is ISSUED.")


class DispatchAssignment(BaseModel):
    assignment_id: str = Field(description="Local dispatch-assignment identifier.")
    tender_id: str = Field(description="Tender business ID bound by the assignment.")
    tender_version: int = Field(ge=1, description="Exact tender version frozen at assignment time.")
    tanker_id: str = Field(description="Assigned tanker reference ID.")
    driver_id: str = Field(description="Assigned driver reference ID.")
    route_id: str = Field(description="Assigned local route ID.")
    assigned_at: str = Field(description="Instant the assignment was created from current_time.")
    status: Literal["ACTIVE", "CANCELLED"] = Field(description="ACTIVE or CANCELLED.")
    cancel_reason: Optional[str] = Field(default=None, description="Operator reason recorded on cancellation; null while ACTIVE.")


class PickupCustody(BaseModel):
    pickup_custody_id: str = Field(description="Local pickup-custody business identifier.")
    version: int = Field(ge=1, description="Custody version, starting at 1 and incremented by corrections or void.")
    supersedes_version: Optional[int] = Field(default=None, description="Prior version for the same pickup_custody_id, or null for version 1.")
    status: Literal["ACTIVE", "CORRECTED", "VOID"] = Field(description="ACTIVE, CORRECTED or the terminal VOID.")
    is_current: bool = Field(description="True for the highest non-void version.")
    assignment_id: str = Field(description="Dispatch assignment executed for this pickup.")
    tender_id: str = Field(description="Tender business ID copied from the assignment.")
    tender_version: int = Field(ge=1, description="Tender version in force at pickup and frozen for receipt export.")
    farm_id: str = Field(description="Farm reference copied from the tender.")
    bulk_tank_id: str = Field(description="Bulk-tank reference copied from the tender.")
    tanker_id: str = Field(description="Tanker that executed pickup; must equal the assignment tanker.")
    driver_id: str = Field(description="Driver that executed pickup; must equal the assignment driver.")
    pickup_at: str = Field(description="Timezone-aware pickup event instant inside the tender window; preserved by correction.")
    bulk_tank_temperature_f: float = Field(description="Bulk-tank milk temperature in degrees Fahrenheit with one decimal.")
    seal_id: str = Field(description="Applied numbered seal identifier.")
    pounds_picked_up: Optional[int] = Field(default=None, description="Optional operator estimate of whole pounds picked up; null when not estimated.")
    released_by_name: str = Field(description="Farm representative who released the milk.")
    recorded_at: str = Field(description="Instant this custody version was recorded from current_time.")
    void_reason: Optional[str] = Field(default=None, description="Operator void reason; null unless status is VOID.")


class DeliveryCustody(BaseModel):
    delivery_custody_id: str = Field(description="Local delivery-custody business identifier.")
    version: int = Field(ge=1, description="Custody version, starting at 1 and incremented by corrections or void.")
    supersedes_version: Optional[int] = Field(default=None, description="Prior version for the same delivery_custody_id, or null for version 1.")
    status: Literal["ACTIVE", "CORRECTED", "VOID"] = Field(description="ACTIVE, CORRECTED or the terminal VOID.")
    is_current: bool = Field(description="True for the highest non-void version.")
    pickup_custody_id: str = Field(description="Pickup custody identifier this delivery completes.")
    pickup_custody_version: int = Field(ge=1, description="Current pickup custody version cited by this delivery.")
    tender_id: str = Field(description="Tender business ID copied from the pickup custody.")
    tender_version: int = Field(ge=1, description="Tender version copied from the pickup custody and used on the receipt.")
    plant_id: str = Field(description="Receiving plant ID; must be PLANT-CON-01.")
    delivered_at: str = Field(description="Timezone-aware delivery event instant at or after pickup_at; preserved by correction.")
    pounds: int = Field(gt=0, description="Plant-scale whole pounds received.")
    temperature_f: float = Field(description="Milk temperature at delivery in degrees Fahrenheit with one decimal.")
    seal_id_observed: str = Field(description="Seal identifier observed at the plant; local observation only.")
    seal_intact: bool = Field(description="Local observation of whether the observed seal was intact; not a wire field.")
    received_by_name: str = Field(description="Plant representative who received the load.")
    recorded_at: str = Field(description="Instant this custody version was recorded from current_time.")
    void_reason: Optional[str] = Field(default=None, description="Operator void reason; null unless status is VOID.")


class DeliveryReceipt(BaseModel):
    receipt_id: str = Field(description="Hauler-owned receipt business ID used for the initial wire and all later versions.")
    version: int = Field(ge=1, description="Receipt version, starting at 1 and incremented by corrections or void.")
    tender_id: str = Field(description="Tender business ID copied from pickup custody.")
    tender_version: int = Field(ge=1, description="Tender version in force at pickup; never re-cited from a later tender version.")
    farm_id: str = Field(description="Farm reference copied from pickup custody.")
    bulk_tank_id: str = Field(description="Bulk-tank reference copied from pickup custody.")
    plant_id: str = Field(description="Receiving plant ID; must be PLANT-CON-01.")
    hauler_id: str = Field(description="Hauler institution ID; HAULER-LMT-01.")
    tanker_id: str = Field(description="Tanker copied from pickup custody.")
    driver_id: str = Field(description="Driver copied from pickup custody.")
    pickup_at: str = Field(description="Pickup event instant copied from pickup custody.")
    delivered_at: str = Field(description="Delivery event instant copied from delivery custody.")
    pounds: int = Field(gt=0, description="Plant-scale whole pounds copied from delivery custody.")
    temperature_f: float = Field(description="Delivery temperature in degrees Fahrenheit with one decimal copied from delivery custody.")
    seal_id: str = Field(description="Applied pickup seal copied from pickup custody.")
    receipt_status: Literal["DELIVERED", "CORRECTED", "VOID"] = Field(description="DELIVERED, CORRECTED or VOID; VOID is terminal.")
    supersedes_version: Optional[int] = Field(default=None, description="Prior receipt version for the same receipt_id, or null for version 1.")
    source_delivery_custody_id: str = Field(description="Local delivery custody that produced this receipt.")
    source_delivery_custody_version: int = Field(ge=1, description="Delivery custody version used to build this receipt.")
    exported_at: str = Field(description="Instant this receipt version was exported from current_time.")
    is_current: bool = Field(description="True for the highest non-void version.")
    void_reason: Optional[str] = Field(default=None, description="Local operator reason for a VOID receipt; null unless status is VOID.")


class Tanker(BaseModel):
    tanker_id: str = Field(description="Tanker reference ID, for example TRK-208.")
    description: str = Field(description="Human-readable tanker description.")
    capable_milk_classes: List[Literal["GRADE_A", "MANUFACTURING_GRADE"]] = Field(description="Non-empty list of milk classes the tanker may carry.")
    capacity_pounds: int = Field(gt=0, description="Maximum whole-pound load capacity.")
    active: bool = Field(description="Whether the tanker may be newly assigned.")


class Driver(BaseModel):
    driver_id: str = Field(description="Driver reference ID, for example DRV-114.")
    name: str = Field(description="Driver name.")
    cdl_class: str = Field(description="Commercial driver license class.")
    cdl_expiry_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="CDL expiry calendar date in America/New_York.")
    milk_hauler_credential_expiry_date: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Milk-hauler or sampler credential expiry calendar date in America/New_York.",
    )
    active: bool = Field(description="Whether the driver may be newly assigned.")


class Route(BaseModel):
    route_id: str = Field(description="Local route identifier.")
    name: str = Field(description="Human-readable route name.")
    farm_ids: List[str] = Field(description="Farm reference IDs served by the route.")
    plant_id: str = Field(description="Receiving plant reference ID; must be PLANT-CON-01 for assignment.")
    active: bool = Field(description="Whether the route may be newly assigned.")


class SharedReference(BaseModel):
    ref_type: Literal["COOP", "FARM", "BULK_TANK", "PLANT", "HAULER"] = Field(description="COOP, FARM, BULK_TANK, PLANT or HAULER.")
    ref_id: str = Field(description="Exact reference ID, for example FARM-0142 or TANK-0142.")
    name: str = Field(description="Human-readable reference name.")
    parent_ref_id: Optional[str] = Field(default=None, description="Owning farm ID for a BULK_TANK row; null for other reference types.")
    source: Literal["SHARED", "LOCAL_CATALOG"] = Field(description="SHARED for rows fixed by the shared catalog, or LOCAL_CATALOG for local additions.")


# --------------------------------------------------------------------------- #
# opening fixtures
# --------------------------------------------------------------------------- #

def _opening_shared_references() -> Dict[str, SharedReference]:
    rows = [
        SharedReference(ref_type="COOP", ref_id=COOP_ID, name="Pequea Milk Cooperative", parent_ref_id=None, source="SHARED"),
        SharedReference(ref_type="HAULER", ref_id=HAULER_ID, name="Lancaster Milk Transit", parent_ref_id=None, source="SHARED"),
        SharedReference(ref_type="PLANT", ref_id=PLANT_ID, name="Conestoga Creamery", parent_ref_id=None, source="SHARED"),
        SharedReference(ref_type="FARM", ref_id="FARM-0142", name="Pequea Valley Farm", parent_ref_id=None, source="SHARED"),
        SharedReference(
            ref_type="BULK_TANK",
            ref_id="TANK-0142",
            name="Pequea Valley Farm bulk tank 2",
            parent_ref_id="FARM-0142",
            source="SHARED",
        ),
        SharedReference(ref_type="FARM", ref_id="FARM-0151", name="Strasburg member farm", parent_ref_id=None, source="LOCAL_CATALOG"),
        SharedReference(
            ref_type="BULK_TANK",
            ref_id="TANK-0151",
            name="Strasburg member farm bulk tank 1",
            parent_ref_id="FARM-0151",
            source="LOCAL_CATALOG",
        ),
        SharedReference(ref_type="FARM", ref_id="FARM-0163", name="Gap member farm", parent_ref_id=None, source="LOCAL_CATALOG"),
        SharedReference(
            ref_type="BULK_TANK",
            ref_id="TANK-0163",
            name="Gap member farm bulk tank 1",
            parent_ref_id="FARM-0163",
            source="LOCAL_CATALOG",
        ),
    ]
    return {row.ref_id: row for row in rows}


def _opening_tankers() -> Dict[str, Tanker]:
    rows = [
        Tanker(
            tanker_id="TRK-208",
            description="Tanker 208",
            capable_milk_classes=["GRADE_A", "MANUFACTURING_GRADE"],
            capacity_pounds=50000,
            active=True,
        ),
        Tanker(
            tanker_id="TRK-211",
            description="Tanker 211 (manufacturing grade only)",
            capable_milk_classes=["MANUFACTURING_GRADE"],
            capacity_pounds=46000,
            active=True,
        ),
        Tanker(
            tanker_id="TRK-219",
            description="Tanker 219 (out of service)",
            capable_milk_classes=["GRADE_A"],
            capacity_pounds=44000,
            active=False,
        ),
    ]
    return {row.tanker_id: row for row in rows}


def _opening_drivers() -> Dict[str, Driver]:
    rows = [
        Driver(
            driver_id="DRV-114",
            name="Driver 114",
            cdl_class="A",
            cdl_expiry_date="2027-06-30",
            milk_hauler_credential_expiry_date="2027-06-30",
            active=True,
        ),
        Driver(
            driver_id="DRV-127",
            name="Driver 127",
            cdl_class="A",
            cdl_expiry_date="2027-12-31",
            milk_hauler_credential_expiry_date="2026-06-30",
            active=True,
        ),
        Driver(
            driver_id="DRV-132",
            name="Driver 132",
            cdl_class="B",
            cdl_expiry_date="2028-03-31",
            milk_hauler_credential_expiry_date="2028-03-31",
            active=False,
        ),
    ]
    return {row.driver_id: row for row in rows}


def _opening_routes() -> Dict[str, Route]:
    rows = [
        Route(
            route_id="ROUTE-PEQ-EAST",
            name="Pequea East",
            farm_ids=["FARM-0142"],
            plant_id=PLANT_ID,
            active=True,
        ),
        Route(
            route_id="ROUTE-PEQ-NORTH",
            name="Pequea North",
            farm_ids=["FARM-0151", "FARM-0163"],
            plant_id=PLANT_ID,
            active=True,
        ),
    ]
    return {row.route_id: row for row in rows}


def _opening_tenders() -> Dict[str, LoadTenderVersion]:
    row = LoadTenderVersion(
        tender_id="LT-2026-0719",
        version=1,
        coop_id=COOP_ID,
        farm_id="FARM-0142",
        bulk_tank_id="TANK-0142",
        pickup_date="2026-07-21",
        pickup_window_start="2026-07-21T05:30:00-04:00",
        pickup_window_end="2026-07-21T06:15:00-04:00",
        estimated_pounds=18400,
        milk_class="GRADE_A",
        hauler_id=HAULER_ID,
        tender_status="ISSUED",
        received_at="2026-07-20T12:45:00+00:00",
        supersedes_version=None,
        is_current=True,
    )
    return {_vkey(row.tender_id, row.version): row}


class MainModel(BaseModel):
    """Complete state of the Lancaster Milk Transit dispatch console."""

    current_time: str = Field(default=OPENING_TIME, description="Runtime-owned current instant; every tool stamps new records from it.")
    shared_references: Dict[str, SharedReference] = Field(
        default_factory=_opening_shared_references,
        description="Read-only shared catalog and local farm/tank additions, keyed by ref_id.",
    )
    tankers: Dict[str, Tanker] = Field(default_factory=_opening_tankers, description="Local tanker catalog keyed by tanker_id.")
    drivers: Dict[str, Driver] = Field(default_factory=_opening_drivers, description="Local driver catalog keyed by driver_id.")
    routes: Dict[str, Route] = Field(default_factory=_opening_routes, description="Local route catalog keyed by route_id.")
    tender_versions: Dict[str, LoadTenderVersion] = Field(
        default_factory=_opening_tenders,
        description="Received cooperative load-tender versions keyed by tender_id and version.",
    )
    assignments: Dict[str, DispatchAssignment] = Field(default_factory=dict, description="Local dispatch assignments keyed by assignment_id.")
    pickup_custodies: Dict[str, PickupCustody] = Field(
        default_factory=dict,
        description="Pickup custody versions keyed by pickup_custody_id and version.",
    )
    delivery_custodies: Dict[str, DeliveryCustody] = Field(
        default_factory=dict,
        description="Delivery custody versions keyed by delivery_custody_id and version.",
    )
    delivery_receipts: Dict[str, DeliveryReceipt] = Field(
        default_factory=dict,
        description="Exported delivery receipt versions keyed by receipt_id and version.",
    )


AUTHORING_POLICY = {
    "seed": [
        "/shared_references",
        "/tankers",
        "/drivers",
        "/routes",
        "/tender_versions",
    ],
    "advance": [
        "/tender_versions",
    ],
    "protected": [
        "/shared_references/*/ref_id",
        "/shared_references/*/source",
        "/tankers/*/tanker_id",
        "/drivers/*/driver_id",
        "/routes/*/route_id",
        "/tender_versions/*/tender_id",
        "/tender_versions/*/version",
        "/tender_versions/*/coop_id",
        "/tender_versions/*/hauler_id",
    ],
    "collections": {
        "/shared_references": {"key": "ref_id"},
        "/tankers": {"key": "tanker_id"},
        "/drivers": {"key": "driver_id"},
        "/routes": {"key": "route_id"},
    },
}

_MUTABLE_ROW_FIELDS = {
    "assignments": {"status", "cancel_reason"},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate authored Seed/Advance edits against the transport custody chain."""
    names = (
        "shared_references",
        "tankers",
        "drivers",
        "routes",
        "tender_versions",
        "assignments",
        "pickup_custodies",
        "delivery_custodies",
        "delivery_receipts",
    )
    for name in names:
        prior_rows = before.get(name) or {}
        new_rows = after.get(name) or {}
        mutable = set(_MUTABLE_ROW_FIELDS.get(name, ())) | {"is_current"}
        for key, prior in prior_rows.items():
            if key not in new_rows:
                raise ValueError(name + "[" + str(key) + "] was removed; committed transport history must be retained.")
            current = new_rows[key]
            for field, value in prior.items():
                if field in mutable:
                    continue
                if current.get(field) != value:
                    raise ValueError(
                        name + "[" + str(key) + "]." + str(field) + " changed from "
                        + repr(value) + " to " + repr(current.get(field))
                        + "; committed records may only be superseded by a new version."
                    )

    refs = after.get("shared_references") or {}
    tenders = after.get("tender_versions") or {}
    for key, tender in tenders.items():
        farm = refs.get(tender.get("farm_id"))
        if not farm or farm.get("ref_type") != "FARM":
            raise ValueError(
                "tender_versions[" + str(key) + "]: farm_id " + repr(tender.get("farm_id"))
                + " is not a known FARM reference row."
            )
        tank = refs.get(tender.get("bulk_tank_id"))
        if not tank or tank.get("ref_type") != "BULK_TANK" or tank.get("parent_ref_id") != tender.get("farm_id"):
            raise ValueError(
                "tender_versions[" + str(key) + "]: bulk_tank_id " + repr(tender.get("bulk_tank_id"))
                + " must be a BULK_TANK row whose parent_ref_id is " + repr(tender.get("farm_id")) + "."
            )
        if tender.get("hauler_id") != HAULER_ID:
            raise ValueError("tender_versions[" + str(key) + "]: hauler_id must be " + HAULER_ID + ".")

    assignments = after.get("assignments") or {}
    tankers = after.get("tankers") or {}
    drivers = after.get("drivers") or {}
    routes = after.get("routes") or {}
    for key, row in assignments.items():
        if _vkey(row.get("tender_id"), row.get("tender_version")) not in tenders:
            raise ValueError(
                "assignments[" + str(key) + "]: tender " + repr(row.get("tender_id"))
                + " version " + repr(row.get("tender_version")) + " is not stored."
            )
        if row.get("tanker_id") not in tankers:
            raise ValueError("assignments[" + str(key) + "]: tanker_id " + repr(row.get("tanker_id")) + " is not in the tanker catalog.")
        if row.get("driver_id") not in drivers:
            raise ValueError("assignments[" + str(key) + "]: driver_id " + repr(row.get("driver_id")) + " is not in the driver catalog.")
        if row.get("route_id") not in routes:
            raise ValueError("assignments[" + str(key) + "]: route_id " + repr(row.get("route_id")) + " is not in the route catalog.")

    pickups = after.get("pickup_custodies") or {}
    for key, row in pickups.items():
        assignment = assignments.get(row.get("assignment_id"))
        if assignment is None:
            raise ValueError(
                "pickup_custodies[" + str(key) + "]: assignment_id " + repr(row.get("assignment_id"))
                + " is not a stored dispatch assignment."
            )
        if (row.get("tanker_id"), row.get("driver_id")) != (assignment.get("tanker_id"), assignment.get("driver_id")):
            raise ValueError(
                "pickup_custodies[" + str(key) + "]: tanker_id " + repr(row.get("tanker_id"))
                + " / driver_id " + repr(row.get("driver_id"))
                + " must equal the assignment pair "
                + repr(assignment.get("tanker_id")) + " / " + repr(assignment.get("driver_id")) + "."
            )

    deliveries = after.get("delivery_custodies") or {}
    for key, row in deliveries.items():
        if _vkey(row.get("pickup_custody_id"), row.get("pickup_custody_version")) not in pickups:
            raise ValueError(
                "delivery_custodies[" + str(key) + "]: pickup custody " + repr(row.get("pickup_custody_id"))
                + " version " + repr(row.get("pickup_custody_version")) + " is not stored."
            )
        if row.get("plant_id") != PLANT_ID:
            raise ValueError("delivery_custodies[" + str(key) + "]: plant_id must be " + PLANT_ID + ".")

    for key, row in (after.get("delivery_receipts") or {}).items():
        source_key = _vkey(row.get("source_delivery_custody_id"), row.get("source_delivery_custody_version"))
        if source_key not in deliveries:
            raise ValueError(
                "delivery_receipts[" + str(key) + "]: source delivery custody "
                + repr(row.get("source_delivery_custody_id")) + " version "
                + repr(row.get("source_delivery_custody_version"))
                + " is not a stored delivery custody version; cite a stored delivery_custody_id and version."
            )


DATABASE_SCHEMA = [
    LoadTenderVersion,
    DispatchAssignment,
    PickupCustody,
    DeliveryCustody,
    DeliveryReceipt,
    Tanker,
    Driver,
    Route,
    SharedReference,
    MainModel,
]


# --------------------------------------------------------------------------- #
# state helpers
# --------------------------------------------------------------------------- #

def _tender_rows(state: MainModel, tender_id: str) -> List[LoadTenderVersion]:
    rows = [row for row in state.tender_versions.values() if row.tender_id == tender_id]
    return sorted(rows, key=lambda row: row.version)


def _current_tender_row(state: MainModel, tender_id: str) -> Optional[LoadTenderVersion]:
    rows = _tender_rows(state, tender_id)
    if not rows:
        return None
    top = rows[-1]
    if top.tender_status == "WITHDRAWN":
        return None
    return top


def _pickup_rows(state: MainModel, pickup_custody_id: str) -> List[PickupCustody]:
    rows = [row for row in state.pickup_custodies.values() if row.pickup_custody_id == pickup_custody_id]
    return sorted(rows, key=lambda row: row.version)


def _delivery_rows(state: MainModel, delivery_custody_id: str) -> List[DeliveryCustody]:
    rows = [row for row in state.delivery_custodies.values() if row.delivery_custody_id == delivery_custody_id]
    return sorted(rows, key=lambda row: row.version)


def _receipt_rows(state: MainModel, receipt_id: str) -> List[DeliveryReceipt]:
    rows = [row for row in state.delivery_receipts.values() if row.receipt_id == receipt_id]
    return sorted(rows, key=lambda row: row.version)


def _pickup_ids(state: MainModel) -> List[str]:
    return sorted({row.pickup_custody_id for row in state.pickup_custodies.values()})


def _delivery_ids(state: MainModel) -> List[str]:
    return sorted({row.delivery_custody_id for row in state.delivery_custodies.values()})


def _active_seal_holders(state: MainModel) -> Dict[str, str]:
    holders: Dict[str, str] = {}
    for custody_id in _pickup_ids(state):
        rows = _pickup_rows(state, custody_id)
        if not rows or rows[-1].status == "VOID":
            continue
        for row in rows:
            holders[row.seal_id] = custody_id
    return holders


def _tender_wire(row: LoadTenderVersion) -> dict:
    data = row.model_dump()
    return {key: data[key] for key in TENDER_WIRE_KEYS}


def _receipt_wire_of(row: DeliveryReceipt) -> dict:
    data = row.model_dump()
    return {key: data[key] for key in RECEIPT_WIRE_KEYS}


def _wire_body(wire: dict) -> dict:
    return {key: value for key, value in wire.items() if key not in ("version", "receipt_status")}


def _receipt_wire(state: MainModel, receipt_id: str, version: int, pickup: PickupCustody,
                  delivery: DeliveryCustody, status: str) -> dict:
    tender = state.tender_versions.get(_vkey(pickup.tender_id, pickup.tender_version))
    if tender is None:
        raise _Refusal(
            "invalid_state",
            "Pickup custody " + pickup.pickup_custody_id + " cites tender " + pickup.tender_id
            + " version " + str(pickup.tender_version) + " which is not stored.",
            "delivery_custody_id",
        )
    return {
        "receipt_id": receipt_id,
        "version": version,
        "tender_id": pickup.tender_id,
        "tender_version": pickup.tender_version,
        "farm_id": pickup.farm_id,
        "bulk_tank_id": pickup.bulk_tank_id,
        "plant_id": delivery.plant_id,
        "hauler_id": tender.hauler_id,
        "tanker_id": pickup.tanker_id,
        "driver_id": pickup.driver_id,
        "pickup_at": pickup.pickup_at,
        "delivered_at": delivery.delivered_at,
        "pounds": delivery.pounds,
        "temperature_f": delivery.temperature_f,
        "seal_id": pickup.seal_id,
        "receipt_status": status,
    }


def _exportable_custody(state: MainModel, delivery_custody_id: str):
    deliveries = _delivery_rows(state, delivery_custody_id)
    if not deliveries:
        raise _Refusal("not_found", "Delivery custody " + delivery_custody_id + " does not exist.", "delivery_custody_id")
    delivery = deliveries[-1]
    if delivery.status == "VOID":
        raise _Refusal(
            "invalid_state",
            "Delivery custody " + delivery_custody_id + " version " + str(delivery.version)
            + " is VOID; no delivery receipt can be built from it.",
            "delivery_custody_id",
        )
    pickups = _pickup_rows(state, delivery.pickup_custody_id)
    if not pickups:
        raise _Refusal(
            "not_found",
            "Pickup custody " + delivery.pickup_custody_id + " cited by delivery custody "
            + delivery_custody_id + " does not exist.",
            "pickup_custody_id",
        )
    pickup = pickups[-1]
    if pickup.status == "VOID":
        raise _Refusal(
            "invalid_state",
            "Pickup custody " + pickup.pickup_custody_id + " is VOID; the delivery evidence cannot be exported.",
            "delivery_custody_id",
        )
    if delivery.pickup_custody_version != pickup.version:
        raise _Refusal(
            "stale_delivery",
            "Delivery custody " + delivery_custody_id + " cites pickup custody version "
            + str(delivery.pickup_custody_version) + " but the current pickup version is "
            + str(pickup.version) + "; call correct_delivery_custody to relink it first.",
            "delivery_custody_id",
        )
    if delivery.plant_id != PLANT_ID:
        raise _Refusal("invalid_reference", "plant_id must be " + PLANT_ID + ".", "plant_id")
    return pickup, delivery


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #

class LancasterMilkTransit:
    """Lancaster Milk Transit tanker dispatch supervisor console."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers --------------------------------------------------- #

    def _clone(self) -> MainModel:
        return MainModel(**self.config.model_dump())

    def _commit(self, state: MainModel, payload: dict) -> dict:
        state.model_dump()
        self.config = state
        return payload

    # -- inbound cooperative handoff ---------------------------------------- #

    @tool
    def import_load_tender(
        self,
        tender_id: str,
        version: int,
        coop_id: str,
        farm_id: str,
        bulk_tank_id: str,
        pickup_date: str,
        pickup_window_start: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        pickup_window_end: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        estimated_pounds: int,
        milk_class: Literal["GRADE_A", "MANUFACTURING_GRADE"],
        hauler_id: str,
        tender_status: Literal["ISSUED", "WITHDRAWN"],
    ) -> dict:
        """Import one complete cooperative load-tender version addressed to Lancaster Milk Transit.

        The flat cooperative wire is stored verbatim. The version must be 1 for a new
        tender_id or exactly the next version for an existing one, no version may follow a
        WITHDRAWN version, and an exact duplicate is refused. Importing changes no
        assignment or custody record.

        Args:
            tender_id: Cooperative tender business ID, exact wire string.
            version: Tender version starting at 1; must be 1 or the next version for this tender_id.
            coop_id: Cooperative institution ID; must be COOP-PEQ-01.
            farm_id: Known farm reference ID for the milk origin.
            bulk_tank_id: Known bulk-tank reference ID belonging to farm_id.
            pickup_date: Calendar pickup date in America/New_York as YYYY-MM-DD.
            pickup_window_start: Timezone-aware ISO 8601 instant when the pickup window opens.
            pickup_window_end: Timezone-aware ISO 8601 instant when the pickup window closes.
            estimated_pounds: Whole-pound estimated load size; must be positive.
            milk_class: GRADE_A or MANUFACTURING_GRADE.
            hauler_id: Addressed hauler institution ID; must be HAULER-LMT-01.
            tender_status: ISSUED or WITHDRAWN.

        Returns:
            The stored LoadTenderVersion with every wire key plus received_at,
            supersedes_version and is_current, which list_load_tenders and
            get_transport_status also report.
        """
        try:
            state = self._clone()
            tid = _require_id(tender_id, "tender_id")
            ver = _require_int(version, "version", minimum=1)
            coop = _require_id(coop_id, "coop_id")
            farm = _require_id(farm_id, "farm_id")
            tank = _require_id(bulk_tank_id, "bulk_tank_id")
            window_start_text = pickup_window_start
            window_end_text = pickup_window_end
            pounds = _require_int(estimated_pounds, "estimated_pounds", minimum=1)
            milk_class_value = _require_enum(milk_class, "milk_class", MILK_CLASSES)
            hauler = _require_id(hauler_id, "hauler_id")
            status_value = _require_enum(tender_status, "tender_status", TENDER_STATUSES)

            if coop != COOP_ID:
                raise _Refusal("invalid_reference", "coop_id must be " + COOP_ID + " for this cooperative wire.", "coop_id")
            if hauler != HAULER_ID:
                raise _Refusal(
                    "invalid_reference",
                    "hauler_id must be " + HAULER_ID + "; this console only accepts tenders addressed to Lancaster Milk Transit.",
                    "hauler_id",
                )
            farm_row = state.shared_references.get(farm)
            if farm_row is None or farm_row.ref_type != "FARM":
                raise _Refusal("invalid_reference", "farm_id " + farm + " is not a known FARM reference row.", "farm_id")
            tank_row = state.shared_references.get(tank)
            if tank_row is None or tank_row.ref_type != "BULK_TANK":
                raise _Refusal("invalid_reference", "bulk_tank_id " + tank + " is not a known BULK_TANK reference row.", "bulk_tank_id")
            if tank_row.parent_ref_id != farm:
                raise _Refusal(
                    "invalid_reference",
                    "bulk_tank_id " + tank + " does not belong to farm_id " + farm
                    + "; expected a tank whose parent_ref_id is " + farm + ".",
                    "bulk_tank_id",
                )
            pickup_day = _parse_date(pickup_date, "pickup_date")
            start = _parse_instant(window_start_text, "pickup_window_start")
            end = _parse_instant(window_end_text, "pickup_window_end")
            if start >= end:
                raise _Refusal(
                    "invalid_window",
                    "pickup_window_start must be earlier than pickup_window_end.",
                    "pickup_window_start",
                )
            if start.astimezone(LOCAL_TZ).date() != pickup_day or end.astimezone(LOCAL_TZ).date() != pickup_day:
                raise _Refusal(
                    "invalid_window",
                    "pickup_window_start and pickup_window_end must both fall on pickup_date "
                    + pickup_date + " in America/New_York.",
                    "pickup_date",
                )

            wire = {
                "tender_id": tid,
                "version": ver,
                "coop_id": coop,
                "farm_id": farm,
                "bulk_tank_id": tank,
                "pickup_date": pickup_date,
                "pickup_window_start": window_start_text,
                "pickup_window_end": window_end_text,
                "estimated_pounds": pounds,
                "milk_class": milk_class_value,
                "hauler_id": hauler,
                "tender_status": status_value,
            }

            rows = _tender_rows(state, tid)
            key = _vkey(tid, ver)
            if key in state.tender_versions:
                stored = state.tender_versions[key]
                if _tender_wire(stored) == wire:
                    raise _Refusal(
                        "duplicate_import",
                        "This exact load-tender version is already stored.",
                        "version",
                    )
                raise _Refusal(
                    "version_conflict",
                    "Tender " + tid + " version " + str(ver)
                    + " is already stored with different values; send the correction as the next version.",
                    "version",
                )
            if not rows:
                if ver != 1:
                    raise _Refusal(
                        "invalid_version",
                        "The first version of tender " + tid + " must be 1; received " + str(ver) + ".",
                        "version",
                    )
                supersedes = None
            else:
                top = rows[-1]
                if top.tender_status == "WITHDRAWN":
                    raise _Refusal(
                        "terminal_tender",
                        "Tender " + tid + " version " + str(top.version)
                        + " is WITHDRAWN; the business ID is closed and no later version may be created.",
                        "tender_id",
                    )
                if ver != top.version + 1:
                    raise _Refusal(
                        "invalid_version",
                        "Version must be " + str(top.version + 1) + " for tender " + tid
                        + "; received " + str(ver) + ".",
                        "version",
                    )
                supersedes = top.version

            for row in state.tender_versions.values():
                if row.tender_id == tid:
                    row.is_current = False
            stored_row = LoadTenderVersion(
                received_at=state.current_time,
                supersedes_version=supersedes,
                is_current=(status_value == "ISSUED"),
                **wire
            )
            state.tender_versions[key] = stored_row
            return self._commit(state, stored_row.model_dump())
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_load_tenders(self, tender_id: Optional[str] = None, current_only: bool = False) -> dict:
        """List every retained cooperative load-tender version with wire values and currentness.

        Args:
            tender_id: Exact tender business ID to filter; omit to return every tender.
            current_only: When true, return only versions that are current ISSUED versions; defaults to false.

        Returns:
            An object with items (each carrying every wire key plus received_at,
            supersedes_version and is_current, sorted by tender_id then version) and total.
            An unknown tender_id yields an empty items list.
        """
        if tender_id is not None and not isinstance(tender_id, str):
            return _Refusal("invalid_argument", "tender_id must be a string.", "tender_id").payload()
        rows = [row for row in self.config.tender_versions.values()
                if tender_id is None or row.tender_id == tender_id]
        if current_only:
            rows = [row for row in rows if row.is_current]
        rows.sort(key=lambda row: (row.tender_id, row.version))
        items = [row.model_dump() for row in rows]
        return {"items": items, "total": len(items)}

    # -- dispatch assignment ------------------------------------------------ #

    @tool
    def assign_dispatch(self, tender_id: str, tender_version: int, tanker_id: str,
                        driver_id: str, route_id: str) -> dict:
        """Assign an active tanker, qualified driver and served route to one current ISSUED tender version.

        The tender version must be the current ISSUED version addressed to HAULER-LMT-01 and
        must have no other ACTIVE assignment. The tanker must be active, capable of the
        tender milk class and large enough; the driver must be active with a CDL and
        milk-hauler credential valid on the pickup date; the route must be active, serve the
        tender farm and deliver to PLANT-CON-01. Tanker and driver must be free of other
        ACTIVE assignments whose pickup windows overlap.

        Args:
            tender_id: Tender business ID from list_load_tenders or get_transport_status.
            tender_version: Exact current ISSUED tender version to bind.
            tanker_id: Active tanker reference ID from list_reference_data.
            driver_id: Active qualified driver reference ID from list_reference_data.
            route_id: Active route ID from list_reference_data that serves the tender farm and PLANT-CON-01.

        Returns:
            The created DispatchAssignment (assignment_id, tender_id, tender_version,
            tanker_id, driver_id, route_id, assigned_at, status, cancel_reason); its
            assignment_id feeds record_pickup_custody.
        """
        try:
            state = self._clone()
            tid = _require_id(tender_id, "tender_id")
            tver = _require_int(tender_version, "tender_version", minimum=1)
            tanker_key = _require_id(tanker_id, "tanker_id")
            driver_key = _require_id(driver_id, "driver_id")
            route_key = _require_id(route_id, "route_id")

            tender = state.tender_versions.get(_vkey(tid, tver))
            if tender is None:
                raise _Refusal(
                    "not_found",
                    "Tender " + tid + " version " + str(tver) + " has not been received.",
                    "tender_version",
                )
            current = _current_tender_row(state, tid)
            if current is None or current.version != tver or current.tender_status != "ISSUED":
                current_note = ("no current version" if current is None
                                else "current version is " + str(current.version) + " (" + current.tender_status + ")")
                raise _Refusal(
                    "tender_not_current",
                    "Tender " + tid + " version " + str(tver)
                    + " is not the current ISSUED version; " + current_note + ".",
                    "tender_version",
                )
            for existing in state.assignments.values():
                if existing.tender_id == tid and existing.status == "ACTIVE":
                    raise _Refusal(
                        "assignment_exists",
                        "Tender " + tid + " already has ACTIVE dispatch assignment "
                        + existing.assignment_id + "; cancel it before assigning again.",
                        "tender_id",
                    )

            tanker = state.tankers.get(tanker_key)
            if tanker is None:
                raise _Refusal("not_found", "Tanker " + tanker_key + " is not in the tanker catalog.", "tanker_id")
            if not tanker.active:
                raise _Refusal("tanker_unavailable", "Tanker " + tanker_key + " is not active.", "tanker_id")
            if tender.milk_class not in tanker.capable_milk_classes:
                raise _Refusal(
                    "tanker_class_mismatch",
                    "Tanker " + tanker_key + " cannot carry " + tender.milk_class
                    + "; it is capable of " + ", ".join(tanker.capable_milk_classes) + ".",
                    "tanker_id",
                )
            if tanker.capacity_pounds < tender.estimated_pounds:
                raise _Refusal(
                    "tanker_capacity",
                    "Tanker " + tanker_key + " capacity " + str(tanker.capacity_pounds)
                    + " lb is below the tender estimate " + str(tender.estimated_pounds) + " lb.",
                    "tanker_id",
                )

            driver = state.drivers.get(driver_key)
            if driver is None:
                raise _Refusal("not_found", "Driver " + driver_key + " is not in the driver catalog.", "driver_id")
            if not driver.active:
                raise _Refusal("driver_unavailable", "Driver " + driver_key + " is not active.", "driver_id")
            pickup_day = _parse_date(tender.pickup_date, "pickup_date")
            cdl_expiry = _parse_date(driver.cdl_expiry_date, "cdl_expiry_date")
            credential_expiry = _parse_date(driver.milk_hauler_credential_expiry_date,
                                            "milk_hauler_credential_expiry_date")
            if cdl_expiry < pickup_day:
                raise _Refusal(
                    "driver_unqualified",
                    "Driver " + driver_key + " CDL expired " + driver.cdl_expiry_date
                    + ", before the pickup date " + tender.pickup_date + ".",
                    "driver_id",
                )
            if credential_expiry < pickup_day:
                raise _Refusal(
                    "driver_unqualified",
                    "Driver " + driver_key + " milk-hauler credential expired "
                    + driver.milk_hauler_credential_expiry_date
                    + ", before the pickup date " + tender.pickup_date + ".",
                    "driver_id",
                )

            route = state.routes.get(route_key)
            if route is None:
                raise _Refusal("not_found", "Route " + route_key + " is not in the route catalog.", "route_id")
            if not route.active:
                raise _Refusal("route_unavailable", "Route " + route_key + " is not active.", "route_id")
            if tender.farm_id not in route.farm_ids:
                raise _Refusal(
                    "route_mismatch",
                    "Route " + route_key + " does not serve farm " + tender.farm_id + ".",
                    "route_id",
                )
            if route.plant_id != PLANT_ID:
                raise _Refusal(
                    "route_mismatch",
                    "Route " + route_key + " delivers to " + route.plant_id + ", not " + PLANT_ID + ".",
                    "route_id",
                )

            start = _parse_instant(tender.pickup_window_start, "pickup_window_start")
            end = _parse_instant(tender.pickup_window_end, "pickup_window_end")
            for existing in state.assignments.values():
                if existing.status != "ACTIVE":
                    continue
                other_tender = state.tender_versions.get(_vkey(existing.tender_id, existing.tender_version))
                if other_tender is None:
                    continue
                other_start = _parse_instant(other_tender.pickup_window_start, "pickup_window_start")
                other_end = _parse_instant(other_tender.pickup_window_end, "pickup_window_end")
                if start <= other_end and other_start <= end:
                    if existing.tanker_id == tanker_key:
                        raise _Refusal(
                            "tanker_committed",
                            "Tanker " + tanker_key + " is committed to ACTIVE assignment "
                            + existing.assignment_id + " for tender " + existing.tender_id
                            + " across an overlapping pickup window.",
                            "tanker_id",
                        )
                    if existing.driver_id == driver_key:
                        raise _Refusal(
                            "driver_committed",
                            "Driver " + driver_key + " is committed to ACTIVE assignment "
                            + existing.assignment_id + " for tender " + existing.tender_id
                            + " across an overlapping pickup window.",
                            "driver_id",
                        )

            assignment_id = _next_id(state.assignments.keys(), "DA-")
            row = DispatchAssignment(
                assignment_id=assignment_id,
                tender_id=tid,
                tender_version=tver,
                tanker_id=tanker_key,
                driver_id=driver_key,
                route_id=route_key,
                assigned_at=state.current_time,
                status="ACTIVE",
                cancel_reason=None,
            )
            state.assignments[assignment_id] = row
            return self._commit(state, row.model_dump())
        except _Refusal as exc:
            return exc.payload()

    @tool
    def cancel_dispatch_assignment(self, assignment_id: str, cancel_reason: str) -> dict:
        """Cancel an ACTIVE dispatch assignment so its tanker, driver and route are released.

        Cancellation is allowed only while no non-void pickup custody references the
        assignment, and produces no delivery-receipt wire.

        Args:
            assignment_id: Dispatch assignment ID to cancel, from assign_dispatch or get_transport_status.
            cancel_reason: Operator reason for cancellation, stored on the assignment.

        Returns:
            The updated DispatchAssignment with status CANCELLED and cancel_reason stored;
            the same assignment_id stays readable through get_transport_status.
        """
        try:
            state = self._clone()
            aid = _require_id(assignment_id, "assignment_id")
            reason = _require_name(cancel_reason, "cancel_reason")
            assignment = state.assignments.get(aid)
            if assignment is None:
                raise _Refusal("not_found", "Dispatch assignment " + aid + " does not exist.", "assignment_id")
            if assignment.status != "ACTIVE":
                raise _Refusal(
                    "invalid_transition",
                    "Dispatch assignment " + aid + " is already " + assignment.status + ".",
                    "assignment_id",
                )
            for custody_id in _pickup_ids(state):
                rows = _pickup_rows(state, custody_id)
                if not rows or rows[-1].status == "VOID":
                    continue
                if rows[-1].assignment_id == aid:
                    raise _Refusal(
                        "custody_exists",
                        "Pickup custody " + custody_id + " was recorded under assignment " + aid
                        + "; void that pickup custody before cancelling the assignment.",
                        "assignment_id",
                    )
            assignment.status = "CANCELLED"
            assignment.cancel_reason = reason
            return self._commit(state, assignment.model_dump())
        except _Refusal as exc:
            return exc.payload()

    # -- pickup custody ----------------------------------------------------- #

    @tool
    def record_pickup_custody(
        self,
        assignment_id: str,
        tanker_id: str,
        driver_id: str,
        pickup_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        bulk_tank_temperature_f: float,
        seal_id: str,
        released_by_name: str,
        pounds_picked_up: Optional[int] = None,
    ) -> dict:
        """Record farm bulk-tank pickup custody under an ACTIVE dispatch assignment.

        The assignment's frozen tender version must still be the current ISSUED version, the
        tanker and driver must equal the assignment pair, and pickup_at must be inside the
        tender pickup window and not later than current_time. The applied seal must not be
        held by another non-void pickup custody, and no non-void pickup custody may already
        exist for the assignment.

        Args:
            assignment_id: ACTIVE dispatch assignment ID authorizing this pickup.
            tanker_id: Tanker that actually executed pickup; must equal the assignment tanker.
            driver_id: Driver that actually executed pickup; must equal the assignment driver.
            pickup_at: Timezone-aware ISO 8601 pickup instant inside the tender window and not after current_time.
            bulk_tank_temperature_f: Bulk-tank milk temperature in degrees Fahrenheit, at most one decimal.
            seal_id: Applied numbered seal identifier, non-empty and not consumed by another non-void pickup.
            released_by_name: Farm representative who released the milk.
            pounds_picked_up: Optional whole-pound pickup estimate; omit when not estimated.

        Returns:
            The created v1 ACTIVE PickupCustody (pickup_custody_id, version, tender_id,
            tender_version, farm_id, bulk_tank_id, tanker_id, driver_id, pickup_at,
            bulk_tank_temperature_f, seal_id, pounds_picked_up, released_by_name); the
            pickup_custody_id feeds record_delivery_custody.
        """
        try:
            state = self._clone()
            aid = _require_id(assignment_id, "assignment_id")
            tanker_key = _require_id(tanker_id, "tanker_id")
            driver_key = _require_id(driver_id, "driver_id")
            pickup_text = pickup_at
            seal = _require_id(seal_id, "seal_id")
            released = _require_name(released_by_name, "released_by_name")

            assignment = state.assignments.get(aid)
            if assignment is None:
                raise _Refusal("not_found", "Dispatch assignment " + aid + " does not exist.", "assignment_id")
            if assignment.status != "ACTIVE":
                raise _Refusal(
                    "invalid_transition",
                    "Dispatch assignment " + aid + " is " + assignment.status
                    + "; only an ACTIVE assignment can record pickup.",
                    "assignment_id",
                )
            tender = state.tender_versions.get(_vkey(assignment.tender_id, assignment.tender_version))
            if tender is None:
                raise _Refusal(
                    "stale_assignment",
                    "The tender version bound by assignment " + aid + " is not stored.",
                    "assignment_id",
                )
            current = _current_tender_row(state, assignment.tender_id)
            if current is None or current.version != assignment.tender_version or current.tender_status != "ISSUED":
                raise _Refusal(
                    "stale_assignment",
                    "The tender version bound by assignment " + aid + " ("
                    + assignment.tender_id + " version " + str(assignment.tender_version)
                    + ") is no longer the current ISSUED version; assign a current tender version before pickup.",
                    "assignment_id",
                )
            for custody_id in _pickup_ids(state):
                rows = _pickup_rows(state, custody_id)
                if not rows or rows[-1].status == "VOID":
                    continue
                if rows[-1].assignment_id == aid:
                    raise _Refusal(
                        "custody_exists",
                        "Pickup custody " + custody_id + " is already recorded for assignment "
                        + aid + "; correct or void it instead.",
                        "assignment_id",
                    )
            if tanker_key != assignment.tanker_id:
                raise _Refusal(
                    "tanker_mismatch",
                    "Tanker " + tanker_key + " did not execute assignment " + aid
                    + "; the assigned tanker is " + assignment.tanker_id + ".",
                    "tanker_id",
                )
            if driver_key != assignment.driver_id:
                raise _Refusal(
                    "driver_mismatch",
                    "Driver " + driver_key + " did not execute assignment " + aid
                    + "; the assigned driver is " + assignment.driver_id + ".",
                    "driver_id",
                )
            pickup_dt = _parse_instant(pickup_text, "pickup_at")
            now = _parse_instant(state.current_time, "current_time")
            if pickup_dt > now:
                raise _Refusal(
                    "invalid_time",
                    "pickup_at " + str(pickup_text) + " is later than current_time "
                    + state.current_time + ".",
                    "pickup_at",
                )
            start = _parse_instant(tender.pickup_window_start, "pickup_window_start")
            end = _parse_instant(tender.pickup_window_end, "pickup_window_end")
            if pickup_dt < start or pickup_dt > end:
                raise _Refusal(
                    "outside_pickup_window",
                    "pickup_at " + str(pickup_text) + " is outside the authorized window "
                    + tender.pickup_window_start + " .. " + tender.pickup_window_end
                    + "; obtain a corrected tender from the cooperative.",
                    "pickup_at",
                )
            temperature = _require_number(bulk_tank_temperature_f, "bulk_tank_temperature_f", one_decimal=True)
            holders = _active_seal_holders(state)
            if seal in holders:
                raise _Refusal(
                    "seal_conflict",
                    "Seal " + seal + " is already applied to pickup custody " + holders[seal]
                    + "; use an unused numbered seal.",
                    "seal_id",
                )
            pounds = None
            if pounds_picked_up is not None:
                pounds = _require_int(pounds_picked_up, "pounds_picked_up", minimum=1)

            custody_id = _next_id(_pickup_ids(state), "PC-")
            row = PickupCustody(
                pickup_custody_id=custody_id,
                version=1,
                supersedes_version=None,
                status="ACTIVE",
                is_current=True,
                assignment_id=aid,
                tender_id=tender.tender_id,
                tender_version=tender.version,
                farm_id=tender.farm_id,
                bulk_tank_id=tender.bulk_tank_id,
                tanker_id=assignment.tanker_id,
                driver_id=assignment.driver_id,
                pickup_at=pickup_text,
                bulk_tank_temperature_f=temperature,
                seal_id=seal,
                pounds_picked_up=pounds,
                released_by_name=released,
                recorded_at=state.current_time,
                void_reason=None,
            )
            state.pickup_custodies[_vkey(custody_id, 1)] = row
            return self._commit(state, row.model_dump())
        except _Refusal as exc:
            return exc.payload()

    @tool
    def correct_pickup_custody(
        self,
        pickup_custody_id: str,
        bulk_tank_temperature_f: Optional[float] = None,
        seal_id: Optional[str] = None,
        pounds_picked_up: Optional[int] = None,
        released_by_name: Optional[str] = None,
    ) -> dict:
        """Append a corrected version of a current pickup custody without changing event time or load identity.

        Supply at least one of the correctable values. pickup_at, assignment, tender, farm,
        tank, tanker and driver are frozen: a wrong event time or load identity requires
        void_pickup_custody and a new pickup. A replacement seal must not be held by another
        non-void pickup custody; a replaced predecessor seal stays consumed.

        Args:
            pickup_custody_id: Pickup custody ID whose current version is corrected.
            bulk_tank_temperature_f: Corrected bulk-tank temperature in degrees Fahrenheit, at most one decimal; omit to retain.
            seal_id: Corrected applied seal identifier; omit to retain.
            pounds_picked_up: Corrected whole-pound pickup estimate; omit to retain.
            released_by_name: Corrected releasing representative name; omit to retain.

        Returns:
            The new PickupCustody version with status CORRECTED, supersedes_version set to the
            prior version and is_current true; earlier versions stay readable through
            get_transport_status.
        """
        try:
            state = self._clone()
            cid = _require_id(pickup_custody_id, "pickup_custody_id")
            rows = _pickup_rows(state, cid)
            if not rows:
                raise _Refusal("not_found", "Pickup custody " + cid + " does not exist.", "pickup_custody_id")
            current = rows[-1]
            if current.status == "VOID":
                raise _Refusal(
                    "terminal_custody",
                    "Pickup custody " + cid + " version " + str(current.version)
                    + " is VOID; a new pickup_custody_id must be recorded instead.",
                    "pickup_custody_id",
                )
            if (bulk_tank_temperature_f is None and seal_id is None
                    and pounds_picked_up is None and released_by_name is None):
                raise _Refusal(
                    "invalid_argument",
                    "Supply at least one of bulk_tank_temperature_f, seal_id, pounds_picked_up or released_by_name.",
                    "pickup_custody_id",
                )
            new_temperature = current.bulk_tank_temperature_f
            if bulk_tank_temperature_f is not None:
                new_temperature = _require_number(bulk_tank_temperature_f, "bulk_tank_temperature_f", one_decimal=True)
            new_seal = current.seal_id
            if seal_id is not None:
                new_seal = _require_id(seal_id, "seal_id")
                holders = _active_seal_holders(state)
                if new_seal in holders and holders[new_seal] != cid:
                    raise _Refusal(
                        "seal_conflict",
                        "Seal " + new_seal + " is already applied to pickup custody " + holders[new_seal] + ".",
                        "seal_id",
                    )
            new_pounds = current.pounds_picked_up
            if pounds_picked_up is not None:
                new_pounds = _require_int(pounds_picked_up, "pounds_picked_up", minimum=1)
            new_released = current.released_by_name
            if released_by_name is not None:
                new_released = _require_name(released_by_name, "released_by_name")

            current.is_current = False
            version = current.version + 1
            row = PickupCustody(
                pickup_custody_id=cid,
                version=version,
                supersedes_version=current.version,
                status="CORRECTED",
                is_current=True,
                assignment_id=current.assignment_id,
                tender_id=current.tender_id,
                tender_version=current.tender_version,
                farm_id=current.farm_id,
                bulk_tank_id=current.bulk_tank_id,
                tanker_id=current.tanker_id,
                driver_id=current.driver_id,
                pickup_at=current.pickup_at,
                bulk_tank_temperature_f=new_temperature,
                seal_id=new_seal,
                pounds_picked_up=new_pounds,
                released_by_name=new_released,
                recorded_at=state.current_time,
                void_reason=None,
            )
            state.pickup_custodies[_vkey(cid, version)] = row
            return self._commit(state, row.model_dump())
        except _Refusal as exc:
            return exc.payload()

    @tool
    def void_pickup_custody(self, pickup_custody_id: str, void_reason: str) -> dict:
        """Void a current pickup custody, releasing its seals and freeing the assignment.

        Any non-void delivery custody citing the pickup must be voided first. The void is
        terminal: afterwards only a new pickup_custody_id may be recorded.

        Args:
            pickup_custody_id: Pickup custody ID to void.
            void_reason: Operator reason stored on the terminal void version.

        Returns:
            The terminal PickupCustody version with status VOID, is_current false and
            void_reason stored; all prior versions remain readable through get_transport_status.
        """
        try:
            state = self._clone()
            cid = _require_id(pickup_custody_id, "pickup_custody_id")
            reason = _require_name(void_reason, "void_reason")
            rows = _pickup_rows(state, cid)
            if not rows:
                raise _Refusal("not_found", "Pickup custody " + cid + " does not exist.", "pickup_custody_id")
            current = rows[-1]
            if current.status == "VOID":
                raise _Refusal(
                    "terminal_custody",
                    "Pickup custody " + cid + " version " + str(current.version) + " is already VOID.",
                    "pickup_custody_id",
                )
            for delivery_id in _delivery_ids(state):
                drows = _delivery_rows(state, delivery_id)
                if not drows or drows[-1].status == "VOID":
                    continue
                if drows[-1].pickup_custody_id == cid:
                    raise _Refusal(
                        "delivery_exists",
                        "Delivery custody " + delivery_id + " cites pickup custody " + cid
                        + "; void that delivery custody before voiding the pickup.",
                        "pickup_custody_id",
                    )
            current.is_current = False
            version = current.version + 1
            row = PickupCustody(
                pickup_custody_id=cid,
                version=version,
                supersedes_version=current.version,
                status="VOID",
                is_current=False,
                assignment_id=current.assignment_id,
                tender_id=current.tender_id,
                tender_version=current.tender_version,
                farm_id=current.farm_id,
                bulk_tank_id=current.bulk_tank_id,
                tanker_id=current.tanker_id,
                driver_id=current.driver_id,
                pickup_at=current.pickup_at,
                bulk_tank_temperature_f=current.bulk_tank_temperature_f,
                seal_id=current.seal_id,
                pounds_picked_up=current.pounds_picked_up,
                released_by_name=current.released_by_name,
                recorded_at=state.current_time,
                void_reason=reason,
            )
            state.pickup_custodies[_vkey(cid, version)] = row
            return self._commit(state, row.model_dump())
        except _Refusal as exc:
            return exc.payload()

    # -- delivery custody --------------------------------------------------- #

    @tool
    def record_delivery_custody(
        self,
        pickup_custody_id: str,
        plant_id: str,
        delivered_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        pounds: int,
        temperature_f: float,
        seal_id_observed: str,
        seal_intact: bool,
        received_by_name: str,
    ) -> dict:
        """Record plant delivery custody against a current non-void pickup custody.

        The receiving plant must be PLANT-CON-01, delivered_at must be at or after the
        current pickup_at and not later than current_time, and no non-void delivery custody
        may already exist for the pickup. The observation values stay local evidence until
        export_delivery_receipt is called.

        Args:
            pickup_custody_id: Current non-void pickup custody ID that this delivery completes.
            plant_id: Receiving plant ID; must be PLANT-CON-01.
            delivered_at: Timezone-aware ISO 8601 delivery instant at or after pickup_at and not after current_time.
            pounds: Plant-scale whole pounds received; must be positive.
            temperature_f: Milk temperature at delivery in degrees Fahrenheit, at most one decimal.
            seal_id_observed: Seal identifier observed at the plant.
            seal_intact: Local observation of whether the observed seal was intact.
            received_by_name: Plant representative who received the load.

        Returns:
            The created v1 ACTIVE DeliveryCustody (delivery_custody_id, version,
            pickup_custody_id, pickup_custody_version, tender_id, tender_version, plant_id,
            delivered_at, pounds, temperature_f, seal_id_observed, seal_intact,
            received_by_name); the delivery_custody_id feeds export_delivery_receipt.
        """
        try:
            state = self._clone()
            cid = _require_id(pickup_custody_id, "pickup_custody_id")
            plant = _require_id(plant_id, "plant_id")
            delivered_text = delivered_at
            received = _require_name(received_by_name, "received_by_name")
            observed = _require_id(seal_id_observed, "seal_id_observed")
            if not isinstance(seal_intact, bool):
                raise _Refusal("invalid_argument", "seal_intact must be a boolean.", "seal_intact")

            rows = _pickup_rows(state, cid)
            if not rows:
                raise _Refusal("not_found", "Pickup custody " + cid + " does not exist.", "pickup_custody_id")
            pickup = rows[-1]
            if pickup.status == "VOID":
                raise _Refusal(
                    "invalid_state",
                    "Pickup custody " + cid + " version " + str(pickup.version)
                    + " is VOID; no delivery can be recorded against it.",
                    "pickup_custody_id",
                )
            if plant != PLANT_ID:
                raise _Refusal("invalid_reference", "plant_id must be " + PLANT_ID + ".", "plant_id")
            for delivery_id in _delivery_ids(state):
                drows = _delivery_rows(state, delivery_id)
                if not drows or drows[-1].status == "VOID":
                    continue
                if drows[-1].pickup_custody_id == cid:
                    raise _Refusal(
                        "custody_exists",
                        "Delivery custody " + delivery_id + " is already recorded for pickup custody "
                        + cid + "; correct or void it instead.",
                        "pickup_custody_id",
                    )
            delivered_dt = _parse_instant(delivered_text, "delivered_at")
            now = _parse_instant(state.current_time, "current_time")
            if delivered_dt > now:
                raise _Refusal(
                    "invalid_time",
                    "delivered_at " + str(delivered_text) + " is later than current_time "
                    + state.current_time + ".",
                    "delivered_at",
                )
            pickup_dt = _parse_instant(pickup.pickup_at, "pickup_at")
            if delivered_dt < pickup_dt:
                raise _Refusal(
                    "invalid_time",
                    "delivered_at " + str(delivered_text) + " is before the pickup instant "
                    + pickup.pickup_at + ".",
                    "delivered_at",
                )
            weight = _require_int(pounds, "pounds", minimum=1)
            temperature = _require_number(temperature_f, "temperature_f", one_decimal=True)

            delivery_id = _next_id(_delivery_ids(state), "DC-")
            row = DeliveryCustody(
                delivery_custody_id=delivery_id,
                version=1,
                supersedes_version=None,
                status="ACTIVE",
                is_current=True,
                pickup_custody_id=cid,
                pickup_custody_version=pickup.version,
                tender_id=pickup.tender_id,
                tender_version=pickup.tender_version,
                plant_id=plant,
                delivered_at=delivered_text,
                pounds=weight,
                temperature_f=temperature,
                seal_id_observed=observed,
                seal_intact=seal_intact,
                received_by_name=received,
                recorded_at=state.current_time,
                void_reason=None,
            )
            state.delivery_custodies[_vkey(delivery_id, 1)] = row
            return self._commit(state, row.model_dump())
        except _Refusal as exc:
            return exc.payload()

    @tool
    def correct_delivery_custody(
        self,
        delivery_custody_id: str,
        pounds: Optional[int] = None,
        temperature_f: Optional[float] = None,
        seal_id_observed: Optional[str] = None,
        seal_intact: Optional[bool] = None,
        received_by_name: Optional[str] = None,
    ) -> dict:
        """Append a corrected delivery custody version and relink it to the current pickup version.

        Supply at least one correctable value, or use it to relink a delivery that cites an
        older pickup_custody_version. delivered_at, pickup_custody_id, tender and plant are
        frozen; a wrong event time or identity requires void_delivery_custody and a new
        delivery. An already exported receipt is not rewritten automatically.

        Args:
            delivery_custody_id: Delivery custody ID whose current version is corrected.
            pounds: Corrected plant-scale whole pounds; omit to retain.
            temperature_f: Corrected delivery temperature in degrees Fahrenheit, at most one decimal; omit to retain.
            seal_id_observed: Corrected observed seal identifier; omit to retain.
            seal_intact: Corrected local seal-integrity observation; omit to retain.
            received_by_name: Corrected receiving representative name; omit to retain.

        Returns:
            The new DeliveryCustody version with status CORRECTED, pickup_custody_version set
            to the current pickup version and is_current true; export_delivery_receipt must be
            called again when the wire values change.
        """
        try:
            state = self._clone()
            did = _require_id(delivery_custody_id, "delivery_custody_id")
            rows = _delivery_rows(state, did)
            if not rows:
                raise _Refusal("not_found", "Delivery custody " + did + " does not exist.", "delivery_custody_id")
            current = rows[-1]
            if current.status == "VOID":
                raise _Refusal(
                    "terminal_custody",
                    "Delivery custody " + did + " version " + str(current.version)
                    + " is VOID; a new delivery_custody_id must be recorded instead.",
                    "delivery_custody_id",
                )
            pickups = _pickup_rows(state, current.pickup_custody_id)
            if not pickups or pickups[-1].status == "VOID":
                raise _Refusal(
                    "invalid_state",
                    "Pickup custody " + current.pickup_custody_id
                    + " has no current non-void version; void this delivery custody instead.",
                    "delivery_custody_id",
                )
            pickup = pickups[-1]
            supplied = (pounds is not None or temperature_f is not None or seal_id_observed is not None
                        or seal_intact is not None or received_by_name is not None)
            relink_needed = current.pickup_custody_version != pickup.version
            if not supplied and not relink_needed:
                raise _Refusal(
                    "invalid_argument",
                    "Supply at least one of pounds, temperature_f, seal_id_observed, seal_intact "
                    "or received_by_name; this delivery already cites the current pickup version "
                    + str(pickup.version) + ".",
                    "delivery_custody_id",
                )
            new_pounds = current.pounds
            if pounds is not None:
                new_pounds = _require_int(pounds, "pounds", minimum=1)
            new_temperature = current.temperature_f
            if temperature_f is not None:
                new_temperature = _require_number(temperature_f, "temperature_f", one_decimal=True)
            new_observed = current.seal_id_observed
            if seal_id_observed is not None:
                new_observed = _require_id(seal_id_observed, "seal_id_observed")
            new_intact = current.seal_intact
            if seal_intact is not None:
                if not isinstance(seal_intact, bool):
                    raise _Refusal("invalid_argument", "seal_intact must be a boolean.", "seal_intact")
                new_intact = seal_intact
            new_received = current.received_by_name
            if received_by_name is not None:
                new_received = _require_name(received_by_name, "received_by_name")

            current.is_current = False
            version = current.version + 1
            row = DeliveryCustody(
                delivery_custody_id=did,
                version=version,
                supersedes_version=current.version,
                status="CORRECTED",
                is_current=True,
                pickup_custody_id=current.pickup_custody_id,
                pickup_custody_version=pickup.version,
                tender_id=current.tender_id,
                tender_version=current.tender_version,
                plant_id=current.plant_id,
                delivered_at=current.delivered_at,
                pounds=new_pounds,
                temperature_f=new_temperature,
                seal_id_observed=new_observed,
                seal_intact=new_intact,
                received_by_name=new_received,
                recorded_at=state.current_time,
                void_reason=None,
            )
            state.delivery_custodies[_vkey(did, version)] = row
            return self._commit(state, row.model_dump())
        except _Refusal as exc:
            return exc.payload()

    @tool
    def void_delivery_custody(self, delivery_custody_id: str, void_reason: str) -> dict:
        """Void a current delivery custody; an existing receipt is retired afterwards by export.

        The void is terminal for this delivery_custody_id. When a delivery receipt already
        exists, call export_delivery_receipt with receipt_status VOID to emit the terminal
        receipt version.

        Args:
            delivery_custody_id: Delivery custody ID to void.
            void_reason: Operator reason stored on the terminal void version.

        Returns:
            The terminal DeliveryCustody version with status VOID, is_current false and
            void_reason stored; earlier versions stay readable through get_transport_status.
        """
        try:
            state = self._clone()
            did = _require_id(delivery_custody_id, "delivery_custody_id")
            reason = _require_name(void_reason, "void_reason")
            rows = _delivery_rows(state, did)
            if not rows:
                raise _Refusal("not_found", "Delivery custody " + did + " does not exist.", "delivery_custody_id")
            current = rows[-1]
            if current.status == "VOID":
                raise _Refusal(
                    "terminal_custody",
                    "Delivery custody " + did + " version " + str(current.version) + " is already VOID.",
                    "delivery_custody_id",
                )
            current.is_current = False
            version = current.version + 1
            row = DeliveryCustody(
                delivery_custody_id=did,
                version=version,
                supersedes_version=current.version,
                status="VOID",
                is_current=False,
                pickup_custody_id=current.pickup_custody_id,
                pickup_custody_version=current.pickup_custody_version,
                tender_id=current.tender_id,
                tender_version=current.tender_version,
                plant_id=current.plant_id,
                delivered_at=current.delivered_at,
                pounds=current.pounds,
                temperature_f=current.temperature_f,
                seal_id_observed=current.seal_id_observed,
                seal_intact=current.seal_intact,
                received_by_name=current.received_by_name,
                recorded_at=state.current_time,
                void_reason=reason,
            )
            state.delivery_custodies[_vkey(did, version)] = row
            return self._commit(state, row.model_dump())
        except _Refusal as exc:
            return exc.payload()

    # -- outbound creamery handoff ------------------------------------------ #

    @tool
    def export_delivery_receipt(
        self,
        receipt_id: str,
        delivery_custody_id: str,
        receipt_status: Literal["DELIVERED", "CORRECTED", "VOID"],
        void_reason: Optional[str] = None,
    ) -> dict:
        """Export the delivery-receipt wire to Conestoga Creamery from current pickup and delivery custody.

        A new receipt_id accepts only DELIVERED and requires current non-void pickup and
        delivery custody where the delivery cites the current pickup version. CORRECTED
        reuses the same receipt_id and is refused when every wire value is unchanged. VOID
        copies the last non-void wire values and requires the source delivery custody to be
        VOID first. No later version may follow a VOID receipt.

        Args:
            receipt_id: Receipt business ID; a new ID creates v1 DELIVERED and the same ID is reused for CORRECTED or VOID.
            delivery_custody_id: Delivery custody ID that sources this receipt; must match the receipt source on later versions.
            receipt_status: DELIVERED for a new receipt, CORRECTED for a wire correction, or VOID for the terminal withdrawal.
            void_reason: Required when receipt_status is VOID; stored locally and never sent on the wire.

        Returns:
            Exactly the delivered-receipt wire: receipt_id, version, tender_id, tender_version,
            farm_id, bulk_tank_id, plant_id, hauler_id, tanker_id, driver_id, pickup_at,
            delivered_at, pounds, temperature_f, seal_id and receipt_status.
        """
        try:
            state = self._clone()
            rid = _require_id(receipt_id, "receipt_id")
            did = _require_id(delivery_custody_id, "delivery_custody_id")
            status_value = _require_enum(receipt_status, "receipt_status", ("DELIVERED", "CORRECTED", "VOID"))

            rows = _receipt_rows(state, rid)
            if not rows:
                if status_value != "DELIVERED":
                    raise _Refusal(
                        "invalid_transition",
                        "Receipt " + rid + " does not exist yet; the first version must be DELIVERED.",
                        "receipt_status",
                    )
                pickup, delivery = _exportable_custody(state, did)
                wire = _receipt_wire(state, rid, 1, pickup, delivery, "DELIVERED")
                row = DeliveryReceipt(
                    supersedes_version=None,
                    source_delivery_custody_id=did,
                    source_delivery_custody_version=delivery.version,
                    exported_at=state.current_time,
                    is_current=True,
                    void_reason=None,
                    **wire
                )
                state.delivery_receipts[_vkey(rid, 1)] = row
                return self._commit(state, _receipt_wire_of(row))

            current = rows[-1]
            if current.receipt_status == "VOID":
                raise _Refusal(
                    "terminal_receipt",
                    "Receipt " + rid + " version " + str(current.version)
                    + " is VOID; the business ID is closed and no later version may be exported.",
                    "receipt_id",
                )
            if current.source_delivery_custody_id != did:
                raise _Refusal(
                    "source_mismatch",
                    "Receipt " + rid + " is sourced from delivery custody "
                    + current.source_delivery_custody_id + ", not " + did + ".",
                    "delivery_custody_id",
                )
            if status_value == "DELIVERED":
                raise _Refusal(
                    "invalid_transition",
                    "Receipt " + rid + " already exists at version " + str(current.version)
                    + "; use CORRECTED or VOID.",
                    "receipt_status",
                )

            if status_value == "CORRECTED":
                pickup, delivery = _exportable_custody(state, did)
                candidate = _receipt_wire(state, rid, current.version + 1, pickup, delivery, "CORRECTED")
                if _wire_body(candidate) == _wire_body(_receipt_wire_of(current)):
                    raise _Refusal(
                        "no_change",
                        "Every wire value equals the current receipt; a CORRECTED version is only emitted "
                        "when the custody evidence changes.",
                        "receipt_status",
                    )
                current.is_current = False
                row = DeliveryReceipt(
                    supersedes_version=current.version,
                    source_delivery_custody_id=did,
                    source_delivery_custody_version=delivery.version,
                    exported_at=state.current_time,
                    is_current=True,
                    void_reason=None,
                    **candidate
                )
                state.delivery_receipts[_vkey(rid, row.version)] = row
                return self._commit(state, _receipt_wire_of(row))

            reason = _require_name(void_reason, "void_reason")
            deliveries = _delivery_rows(state, did)
            if not deliveries or deliveries[-1].status != "VOID":
                raise _Refusal(
                    "invalid_transition",
                    "Delivery custody " + did + " is not VOID; call void_delivery_custody before exporting a VOID receipt.",
                    "delivery_custody_id",
                )
            wire = _receipt_wire_of(current)
            wire["version"] = current.version + 1
            wire["receipt_status"] = "VOID"
            current.is_current = False
            row = DeliveryReceipt(
                supersedes_version=current.version,
                source_delivery_custody_id=did,
                source_delivery_custody_version=current.source_delivery_custody_version,
                exported_at=state.current_time,
                is_current=False,
                void_reason=reason,
                **wire
            )
            state.delivery_receipts[_vkey(rid, row.version)] = row
            return self._commit(state, _receipt_wire_of(row))
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_delivery_receipts(self, receipt_id: Optional[str] = None, current_only: bool = False) -> dict:
        """List every retained delivery-receipt version with wire values and local metadata.

        Args:
            receipt_id: Exact receipt business ID to filter; omit to return every receipt.
            current_only: When true, return only current non-void versions; defaults to false.

        Returns:
            An object with items (each carrying every wire key plus supersedes_version,
            source_delivery_custody_id, source_delivery_custody_version, exported_at,
            is_current, void_reason and is_source_current, sorted by receipt_id then version)
            and total.
        """
        if receipt_id is not None and not isinstance(receipt_id, str):
            return _Refusal("invalid_argument", "receipt_id must be a string.", "receipt_id").payload()
        rows = [row for row in self.config.delivery_receipts.values()
                if receipt_id is None or row.receipt_id == receipt_id]
        if current_only:
            rows = [row for row in rows if row.is_current]
        rows.sort(key=lambda row: (row.receipt_id, row.version))
        items = []
        for row in rows:
            deliveries = _delivery_rows(self.config, row.source_delivery_custody_id)
            source_current = bool(deliveries) and deliveries[-1].status != "VOID" \
                and deliveries[-1].version == row.source_delivery_custody_version
            item = row.model_dump()
            item["is_source_current"] = source_current
            items.append(item)
        return {"items": items, "total": len(items)}

    # -- local readback ----------------------------------------------------- #

    @tool
    def get_transport_status(self, tender_id: str) -> dict:
        """Return one tender's whole local transport picture before dispatch, correction or export.

        Args:
            tender_id: Tender business ID whose received versions, assignment, pickup custody,
                delivery custody and receipt versions are requested.

        Returns:
            tender_id with tender_versions, assignments, pickup_custody_versions,
            delivery_custody_versions and delivery_receipt_versions (each item carrying all
            entity fields) plus tender_withdrawn_after_pickup. An unknown tender_id returns
            empty arrays and false.
        """
        tid = tender_id
        if not isinstance(tid, str) or tid == "":
            return _Refusal("invalid_argument", "tender_id must be a non-empty string.", "tender_id").payload()
        state = self.config
        tender_versions = [row.model_dump() for row in _tender_rows(state, tid)]
        assignments = [row.model_dump() for row in state.assignments.values() if row.tender_id == tid]
        assignments.sort(key=lambda item: (item["assigned_at"], item["assignment_id"]))
        pickups = [row.model_dump() for row in state.pickup_custodies.values() if row.tender_id == tid]
        pickups.sort(key=lambda item: (item["pickup_custody_id"], item["version"]))
        deliveries = [row.model_dump() for row in state.delivery_custodies.values() if row.tender_id == tid]
        deliveries.sort(key=lambda item: (item["delivery_custody_id"], item["version"]))
        receipts = [row.model_dump() for row in state.delivery_receipts.values() if row.tender_id == tid]
        receipts.sort(key=lambda item: (item["receipt_id"], item["version"]))

        withdrawn_after_pickup = False
        all_versions = _tender_rows(state, tid)
        top_status = all_versions[-1].tender_status if all_versions else None
        top_version = all_versions[-1].version if all_versions else 0
        for row in state.pickup_custodies.values():
            if row.tender_id != tid:
                continue
            versions = _pickup_rows(state, row.pickup_custody_id)
            if not versions or versions[-1].status == "VOID":
                continue
            if top_status == "WITHDRAWN" and top_version > versions[-1].tender_version:
                withdrawn_after_pickup = True
                break

        return {
            "tender_id": tid,
            "tender_versions": tender_versions,
            "assignments": assignments,
            "pickup_custody_versions": pickups,
            "delivery_custody_versions": deliveries,
            "delivery_receipt_versions": receipts,
            "tender_withdrawn_after_pickup": withdrawn_after_pickup,
        }

    @tool
    def list_reference_data(self, active_only: bool = True) -> dict:
        """List tankers, drivers, routes and shared or local-catalog references used to assign dispatch.

        Args:
            active_only: When true, return only active tankers, drivers and routes; defaults to true.

        Returns:
            shared_references (always complete), tankers, drivers and routes; each row carries
            its catalog fields so assign_dispatch and import_load_tender arguments can be
            chosen from real reference IDs.
        """
        state = self.config
        tankers = list(state.tankers.values())
        drivers = list(state.drivers.values())
        routes = list(state.routes.values())
        if active_only:
            tankers = [row for row in tankers if row.active]
            drivers = [row for row in drivers if row.active]
            routes = [row for row in routes if row.active]
        tankers.sort(key=lambda row: row.tanker_id)
        drivers.sort(key=lambda row: row.driver_id)
        routes.sort(key=lambda row: row.route_id)
        references = sorted(state.shared_references.values(), key=lambda row: (row.ref_type, row.ref_id))
        return {
            "shared_references": [row.model_dump() for row in references],
            "tankers": [row.model_dump() for row in tankers],
            "drivers": [row.model_dump() for row in drivers],
            "routes": [row.model_dump() for row in routes],
        }


TOOL_CLASS = LancasterMilkTransit
