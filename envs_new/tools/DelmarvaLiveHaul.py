"""Delmarva Live Haul dispatcher console: catching-and-live-haul custody evidence.

State module plus agent tools for the Delmarva Live Haul carrier serving Nanticoke
Poultry's Nanticoke Complex. The carrier receives versioned live-haul releases,
plans crews and equipment, records pickup and plant-scale receipt custody, and
issues or repairs delivery confirmations to Broadkill Processing.
"""

import math
from datetime import date, datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional, Tuple, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

NY = ZoneInfo("America/New_York")

DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]
DateStr = Annotated[str, Field(json_schema_extra={"format": "date"})]

JsonValue = Union[str, int, float, bool, None]
Record = Dict[str, Union[JsonValue, List[str]]]
Payload = Dict[str, Union[JsonValue, List[str], Record, List[Record]]]


# ---------------------------------------------------------------------------
# input validation helpers
# ---------------------------------------------------------------------------
class InvalidInput(Exception):
    """A refused request that must leave the state unchanged."""

    def __init__(self, code: str, message: str, field: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _refusal(exc: InvalidInput) -> Payload:
    return {"error": exc.code, "message": exc.message, "field": exc.field}


def _parse_instant(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise InvalidInput(
            "INVALID_DATETIME",
            f"{field} must be a timezone-aware ISO 8601 instant such as 2026-10-19T13:42:00Z.",
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise InvalidInput(
            "INVALID_DATETIME",
            f"{field} must be a timezone-aware ISO 8601 instant such as 2026-10-19T13:42:00Z.",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise InvalidInput("INVALID_DATETIME", f"{field} must include a timezone offset.", field)
    return parsed


def _parse_calendar_date(value: object, field: str) -> date:
    if not isinstance(value, str):
        raise InvalidInput("INVALID_DATE", f"{field} must be a YYYY-MM-DD calendar date.", field)
    text = value.strip()
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        raise InvalidInput("INVALID_DATE", f"{field} must be a valid YYYY-MM-DD calendar date.", field)
    if parsed.isoformat() != text:
        raise InvalidInput("INVALID_DATE", f"{field} must be written as {parsed.isoformat()}.", field)
    return parsed


def _ny_local_date(instant: datetime) -> date:
    return instant.astimezone(NY).date()


def _instant_sort_key(value: str) -> datetime:
    try:
        return _parse_instant(value, "instant")
    except InvalidInput:
        return datetime.min.replace(tzinfo=timezone.utc)


def _same_instant(left: str, right: str) -> bool:
    try:
        return _parse_instant(left, "instant") == _parse_instant(right, "instant")
    except InvalidInput:
        return left == right


def _as_int(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise InvalidInput("INVALID_TYPE", f"{field} must be an integer.", field)
    return value


def _as_number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InvalidInput("INVALID_TYPE", f"{field} must be a finite decimal number, not text.", field)
    try:
        number = float(value)
    except (OverflowError, ValueError):
        raise InvalidInput("INVALID_NUMBER", f"{field} must be a finite number.", field)
    if not math.isfinite(number):
        raise InvalidInput("INVALID_NUMBER", f"{field} must be a finite number.", field)
    return number


def _as_text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InvalidInput("INVALID_TYPE", f"{field} must be a non-empty string.", field)
    return value


def _next_free_id(prefix: str, last_seq: int, taken: set) -> Tuple[str, int]:
    seq = last_seq + 1
    while f"{prefix}-{seq:04d}" in taken:
        seq += 1
    return f"{prefix}-{seq:04d}", seq


# ---------------------------------------------------------------------------
# reference records
# ---------------------------------------------------------------------------
class Trailer(BaseModel):
    trailer_id: str = Field(description="Carrier trailer identifier.")
    trailer_type: str = Field(description="Trailer type; must match the live-haul request trailer_type.")
    capacity_head: int = Field(ge=0, description="Maximum bird capacity in integer head.")
    plate: str = Field(description="Trailer plate.")
    active: bool = Field(description="Whether the trailer may be assigned to a dispatch.")


class CatchingCrew(BaseModel):
    crew_id: str = Field(description="Carrier catching crew identifier.")
    name: str = Field(description="Crew display name.")
    member_count: int = Field(ge=0, description="Number of crew members.")
    active: bool = Field(description="Whether the crew may be assigned to a dispatch.")


class Driver(BaseModel):
    driver_id: str = Field(description="Carrier driver identifier.")
    name: str = Field(description="Driver display name.")
    cdl_class: str = Field(description="Commercial driver licence class.")
    cdl_expiry: str = Field(description="CDL expiry calendar date (YYYY-MM-DD).")
    active: bool = Field(description="Whether the driver may be assigned to a dispatch.")


class Truck(BaseModel):
    truck_id: str = Field(description="Carrier tractor identifier.")
    plate: str = Field(description="Tractor plate.")
    active: bool = Field(description="Whether the tractor may be assigned to a dispatch.")


class ReferenceRecord(BaseModel):
    catalog: Literal["GROWER", "HOUSE", "FLOCK", "COMPLEX", "ESTABLISHMENT", "TRAILER_TYPE"] = Field(
        description="Reference catalog the row belongs to."
    )
    ref_id: str = Field(description="Shared reference identifier.")
    display_name: str = Field(description="Human-readable reference name.")
    parent_ref_id: Optional[str] = Field(description="Parent reference identifier for houses and flocks; null otherwise.")
    active: bool = Field(description="Whether the reference row is active.")


# ---------------------------------------------------------------------------
# received wire record
# ---------------------------------------------------------------------------
class LiveHaulRequest(BaseModel):
    request_id: str = Field(description="Producer-assigned live-haul request identifier.")
    request_version: int = Field(ge=1, description="Integer version; the highest version is current.")
    status: Literal["OPEN", "CANCELLED"] = Field(description="OPEN or CANCELLED; CANCELLED is terminal.")
    supersedes_version: Optional[int] = Field(description="Prior version named by a superseding version; null for version 1.")
    flock_id: str = Field(description="Flock identifier copied from the release.")
    grower_id: str = Field(description="Grower identifier copied from the release.")
    house_ids: List[str] = Field(description="House identifiers for crew staging, copied verbatim.")
    plant_establishment: str = Field(description="Receiving plant establishment number.")
    requested_catch_date: str = Field(description="America/New_York calendar date requested for catching.")
    catch_window_start: str = Field(description="Start instant of the requested catch window.")
    catch_window_end: str = Field(description="End instant of the requested catch window.")
    bird_count: int = Field(ge=0, description="Integer head planned for catching.")
    projected_live_weight_lb: float = Field(description="Projected live weight in decimal lb; never used as scale weight.")
    withdrawal_clear_date: Optional[str] = Field(description="Calendar date copied from the release; null when no medicated feed applies.")
    basis_status_report_id: str = Field(description="Peer flock status report identifier pinned by the release.")
    basis_status_report_version: int = Field(description="Peer flock status report version pinned by the release.")
    basis_feed_report_id: str = Field(description="Peer feed delivery report identifier pinned by the release.")
    basis_feed_report_version: int = Field(description="Peer feed delivery report version pinned by the release.")
    trailer_type: str = Field(description="Requested trailer type, e.g. LIVE_HAUL_MODULE.")
    issued_at: str = Field(description="Producer issue instant.")
    received_at: str = Field(description="Local receipt instant set by import_live_haul_request.")


# ---------------------------------------------------------------------------
# local records
# ---------------------------------------------------------------------------
class DispatchAssignment(BaseModel):
    assignment_id: str = Field(description="Carrier-generated assignment identifier.")
    request_id: str = Field(description="Request identifier being planned.")
    request_version: int = Field(description="Exact request version planned.")
    crew_id: str = Field(description="Assigned catching crew.")
    trailer_id: str = Field(description="Assigned trailer.")
    driver_id: str = Field(description="Assigned driver.")
    truck_id: str = Field(description="Assigned tractor.")
    planned_catch_start: str = Field(description="Planned catch start instant.")
    planned_catch_end: str = Field(description="Planned catch end instant.")
    status: Literal["PLANNED", "SUPERSEDED", "CANCELLED", "USED"] = Field(description="Assignment lifecycle status.")
    created_at: str = Field(description="Instant the assignment was created.")
    superseded_by_assignment_id: Optional[str] = Field(description="Replacement assignment identifier when superseded; null otherwise.")


class PickupCustody(BaseModel):
    pickup_id: str = Field(description="Carrier-generated pickup identifier, stable across versions.")
    pickup_version: int = Field(ge=1, description="Integer version; highest non-VOID is current.")
    status: Literal["RECORDED", "CORRECTED", "VOID"] = Field(description="Pickup lifecycle status.")
    supersedes_version: Optional[int] = Field(description="Prior pickup version superseded by this one; null for version 1.")
    void_reason: Optional[str] = Field(description="Reason a pickup version was voided; null otherwise.")
    assignment_id: str = Field(description="Assignment used for the load.")
    request_id: str = Field(description="Authorizing request identifier.")
    request_version: int = Field(description="Frozen authorizing request version.")
    catch_date: str = Field(description="America/New_York calendar date of pickup_at.")
    pickup_at: str = Field(description="Instant the catching crew recorded pickup.")
    birds_loaded: int = Field(ge=0, description="Integer head loaded.")
    trailer_id: str = Field(description="Trailer actually used for the load.")
    seal_number: str = Field(description="Seal number recorded at pickup.")
    driver_id: str = Field(description="Driver for the load.")
    crew_id: str = Field(description="Crew that loaded the birds.")
    truck_id: str = Field(description="Tractor for the load.")
    recorded_at: str = Field(description="Instant the pickup record version was created.")


class PlantReceipt(BaseModel):
    receipt_id: str = Field(description="Carrier-generated plant receipt identifier, stable across versions.")
    receipt_version: int = Field(ge=1, description="Integer version; highest non-VOID is current.")
    status: Literal["RECORDED", "CORRECTED", "VOID"] = Field(description="Receipt lifecycle status.")
    supersedes_version: Optional[int] = Field(description="Prior receipt version superseded by this one; null for version 1.")
    void_reason: Optional[str] = Field(description="Reason a receipt version was voided; null otherwise.")
    pickup_id: str = Field(description="Pickup this receipt belongs to.")
    request_id: str = Field(description="Authorizing request identifier copied from the pickup.")
    request_version: int = Field(description="Authorizing request version copied from the pickup.")
    arrived_at: str = Field(description="Plant arrival instant.")
    birds_delivered: int = Field(ge=0, description="Integer head delivered at the plant scale.")
    doa_count: int = Field(ge=0, description="birds_loaded minus birds_delivered.")
    live_weight_lb: float = Field(description="Plant certified-scale live weight in decimal lb.")
    scale_ticket_number: str = Field(description="Plant scale ticket number.")
    recorded_at: str = Field(description="Instant the receipt record version was created.")


class DeliveryConfirmation(BaseModel):
    confirmation_id: str = Field(description="Carrier-assigned confirmation identifier.")
    confirmation_version: int = Field(ge=1, description="Integer version; highest non-VOID is current.")
    status: Literal["DELIVERED", "CORRECTED", "VOID"] = Field(description="DELIVERED, CORRECTED or VOID.")
    supersedes_version: Optional[int] = Field(description="Prior confirmation version for CORRECT or VOID; null for a first or replacement version.")
    replaces_confirmation_id: Optional[str] = Field(description="Voided confirmation identifier named by a replacement; null otherwise.")
    void_reason: Optional[str] = Field(description="Reason for a VOID version; null otherwise.")
    request_id: str = Field(description="Authorizing request identifier.")
    request_version: int = Field(description="Frozen authorizing request version.")
    flock_id: str = Field(description="Flock identifier copied from the request.")
    grower_id: str = Field(description="Grower identifier copied from the request.")
    plant_establishment: str = Field(description="Receiving plant establishment copied from the request.")
    catch_date: str = Field(description="America/New_York calendar date of pickup; preserved on CORRECT.")
    birds_loaded: int = Field(ge=0, description="Integer head loaded from pickup.")
    birds_delivered: int = Field(ge=0, description="Integer head delivered from plant receipt.")
    doa_count: int = Field(ge=0, description="birds_loaded minus birds_delivered.")
    live_weight_lb: float = Field(description="Plant certified-scale live weight in decimal lb.")
    scale_ticket_number: str = Field(description="Plant scale ticket number from receipt.")
    trailer_id: str = Field(description="Trailer used, copied from pickup.")
    seal_number: str = Field(description="Seal number copied from pickup.")
    arrived_at: str = Field(description="Plant arrival instant from receipt; preserved on CORRECT.")
    issued_at: str = Field(description="Instant the confirmation version was exported.")


# ---------------------------------------------------------------------------
# opening reference data
# ---------------------------------------------------------------------------
def _default_trailers() -> Dict[str, Trailer]:
    rows = [
        Trailer(trailer_id="TRL-2214", trailer_type="LIVE_HAUL_MODULE", capacity_head=48000, plate="DE-2214", active=True),
        Trailer(trailer_id="TRL-2215", trailer_type="LIVE_HAUL_MODULE", capacity_head=47500, plate="DE-2215", active=True),
        Trailer(trailer_id="TRL-2216", trailer_type="LIVE_HAUL_MODULE", capacity_head=43000, plate="DE-2216", active=True),
        Trailer(trailer_id="TRL-2217", trailer_type="LIVE_HAUL_MODULE", capacity_head=48000, plate="DE-2217", active=False),
        Trailer(trailer_id="TRL-2218", trailer_type="LIVE_HAUL_MODULE", capacity_head=47500, plate="DE-2218", active=True),
    ]
    return {row.trailer_id: row for row in rows}


def _default_crews() -> Dict[str, CatchingCrew]:
    rows = [
        CatchingCrew(crew_id="CREW-07", name="Crew 07 - Laurel", member_count=7, active=True),
        CatchingCrew(crew_id="CREW-08", name="Crew 08 - Seaford", member_count=6, active=True),
        CatchingCrew(crew_id="CREW-09", name="Crew 09 - Georgetown", member_count=8, active=False),
    ]
    return {row.crew_id: row for row in rows}


def _default_drivers() -> Dict[str, Driver]:
    rows = [
        Driver(driver_id="DRV-3301", name="J. Alvarez", cdl_class="A", cdl_expiry="2027-05-31", active=True),
        Driver(driver_id="DRV-3302", name="M. Okafor", cdl_class="A", cdl_expiry="2027-02-28", active=True),
        Driver(driver_id="DRV-3303", name="T. Brandt", cdl_class="A", cdl_expiry="2026-08-31", active=True),
        Driver(driver_id="DRV-3304", name="R. Whitfield", cdl_class="B", cdl_expiry="2027-09-30", active=False),
    ]
    return {row.driver_id: row for row in rows}


def _default_trucks() -> Dict[str, Truck]:
    rows = [
        Truck(truck_id="TRK-4410", plate="DE-4410", active=True),
        Truck(truck_id="TRK-4411", plate="DE-4411", active=True),
        Truck(truck_id="TRK-4412", plate="DE-4412", active=False),
    ]
    return {row.truck_id: row for row in rows}


def _default_reference_records() -> Dict[str, ReferenceRecord]:
    rows = [
        ReferenceRecord(
            catalog="GROWER",
            ref_id="GROWER-0142",
            display_name="Willow Bend Farm",
            parent_ref_id=None,
            active=True,
        ),
        ReferenceRecord(
            catalog="HOUSE",
            ref_id="HOUSE-1",
            display_name="Willow Bend Farm House 1",
            parent_ref_id="GROWER-0142",
            active=True,
        ),
        ReferenceRecord(
            catalog="HOUSE",
            ref_id="HOUSE-2",
            display_name="Willow Bend Farm House 2",
            parent_ref_id="GROWER-0142",
            active=True,
        ),
        ReferenceRecord(
            catalog="HOUSE",
            ref_id="HOUSE-3",
            display_name="Willow Bend Farm House 3",
            parent_ref_id="GROWER-0142",
            active=True,
        ),
        ReferenceRecord(
            catalog="HOUSE",
            ref_id="HOUSE-4",
            display_name="Willow Bend Farm House 4",
            parent_ref_id="GROWER-0142",
            active=True,
        ),
        ReferenceRecord(
            catalog="FLOCK",
            ref_id="FLK-2026-0142",
            display_name="Flock FLK-2026-0142",
            parent_ref_id="GROWER-0142",
            active=True,
        ),
        ReferenceRecord(
            catalog="COMPLEX",
            ref_id="NTK-04",
            display_name="Nanticoke Complex",
            parent_ref_id=None,
            active=True,
        ),
        ReferenceRecord(
            catalog="ESTABLISHMENT",
            ref_id="P-0142",
            display_name="Broadkill Processing",
            parent_ref_id=None,
            active=True,
        ),
        ReferenceRecord(
            catalog="TRAILER_TYPE",
            ref_id="LIVE_HAUL_MODULE",
            display_name="Live-haul module trailer",
            parent_ref_id=None,
            active=True,
        ),
    ]
    return {f"{row.catalog}:{row.ref_id}": row for row in rows}


# ---------------------------------------------------------------------------
# main state model
# ---------------------------------------------------------------------------
class LiveHaulDatabase(BaseModel):
    """Complete Delmarva Live Haul dispatcher state."""

    current_time: str = Field(
        default="2026-09-07T13:00:00+00:00",
        description="Console clock as a timezone-aware ISO 8601 instant; runtime-owned.",
    )
    live_haul_requests: Dict[str, LiveHaulRequest] = Field(
        default_factory=dict,
        description="Received live-haul request versions keyed by '<request_id>#<request_version>'.",
    )
    dispatch_assignments: Dict[str, DispatchAssignment] = Field(
        default_factory=dict,
        description="Local dispatch plans keyed by assignment_id.",
    )
    pickups: Dict[str, PickupCustody] = Field(
        default_factory=dict,
        description="Local pickup custody versions keyed by '<pickup_id>#<pickup_version>'.",
    )
    plant_receipts: Dict[str, PlantReceipt] = Field(
        default_factory=dict,
        description="Local plant receipt versions keyed by '<receipt_id>#<receipt_version>'.",
    )
    delivery_confirmations: Dict[str, DeliveryConfirmation] = Field(
        default_factory=dict,
        description="Outbound delivery confirmation versions keyed by '<confirmation_id>#<confirmation_version>'.",
    )
    trailers: Dict[str, Trailer] = Field(default_factory=_default_trailers, description="Carrier trailer fleet.")
    crews: Dict[str, CatchingCrew] = Field(default_factory=_default_crews, description="Carrier catching crews.")
    drivers: Dict[str, Driver] = Field(default_factory=_default_drivers, description="Carrier drivers.")
    trucks: Dict[str, Truck] = Field(default_factory=_default_trucks, description="Carrier tractors.")
    reference_records: Dict[str, ReferenceRecord] = Field(
        default_factory=_default_reference_records,
        description="Shared grower, house, flock, complex, establishment and trailer-type rows keyed by '<catalog>:<ref_id>'.",
    )
    assignment_seq: int = Field(default=0, ge=0, description="Last assignment identifier sequence issued.")
    pickup_seq: int = Field(default=0, ge=0, description="Last pickup identifier sequence issued.")
    receipt_seq: int = Field(default=0, ge=0, description="Last plant receipt identifier sequence issued.")
    confirmation_seq: int = Field(default=0, ge=0, description="Last delivery confirmation identifier sequence issued.")


AUTHORING_POLICY = {
    "seed": ["/trailers", "/crews", "/drivers", "/trucks", "/reference_records"],
    "advance": [],
    "protected": [
        "/current_time",
        "/live_haul_requests",
        "/dispatch_assignments",
        "/pickups",
        "/plant_receipts",
        "/delivery_confirmations",
    ],
    "collections": {
        "/trailers": {"key": "trailer_id"},
        "/crews": {"key": "crew_id"},
        "/drivers": {"key": "driver_id"},
        "/trucks": {"key": "truck_id"},
    },
}

_CATALOGS = ("GROWER", "HOUSE", "FLOCK", "COMPLEX", "ESTABLISHMENT", "TRAILER_TYPE")


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance writes. Pure: never mutates its inputs."""
    if mode not in ("seed", "advance"):
        return

    for name in (
        "live_haul_requests",
        "dispatch_assignments",
        "pickups",
        "plant_receipts",
        "delivery_confirmations",
    ):
        if before.get(name) != after.get(name):
            raise ValueError(
                f"{name} holds received wire records or custody evidence; {mode} may not add, change or remove them."
            )

    refs = after.get("reference_records") or {}
    known_ids = {row.get("ref_id") for row in refs.values() if isinstance(row, dict)}
    trailer_types = {
        row.get("ref_id")
        for row in refs.values()
        if isinstance(row, dict) and row.get("catalog") == "TRAILER_TYPE"
    }
    for key, row in refs.items():
        if not isinstance(row, dict):
            raise ValueError(f"reference_records[{key}] must be an object.")
        catalog = row.get("catalog")
        if catalog not in _CATALOGS:
            raise ValueError(
                f"reference_records[{key}].catalog {catalog!r} is not one of {', '.join(_CATALOGS)}."
            )
        ref_id = row.get("ref_id")
        if key != f"{catalog}:{ref_id}":
            raise ValueError(
                f"reference_records[{key}] must be keyed by '{catalog}:{ref_id}'."
            )
        parent = row.get("parent_ref_id")
        if parent is not None:
            if parent not in known_ids:
                raise ValueError(
                    f"reference_records[{key}].parent_ref_id {parent!r} does not resolve; add the parent catalog row first."
                )
            if catalog in ("HOUSE", "FLOCK"):
                parent_row = next(
                    (r for r in refs.values() if isinstance(r, dict) and r.get("ref_id") == parent),
                    None,
                )
                if parent_row is not None and parent_row.get("catalog") != "GROWER":
                    raise ValueError(
                        f"reference_records[{key}].parent_ref_id {parent!r} must name a GROWER row."
                    )

    for key, row in (after.get("trailers") or {}).items():
        if key != row.get("trailer_id"):
            raise ValueError(f"trailers[{key}].trailer_id must equal the collection key {key!r}.")
        capacity = row.get("capacity_head")
        if not isinstance(capacity, int) or isinstance(capacity, bool) or capacity < 0:
            raise ValueError(f"trailers[{key}].capacity_head must be a non-negative integer head count.")
        if row.get("trailer_type") not in trailer_types:
            raise ValueError(
                f"trailers[{key}].trailer_type {row.get('trailer_type')!r} is not a TRAILER_TYPE reference row; add that catalog row first."
            )

    for key, row in (after.get("crews") or {}).items():
        if key != row.get("crew_id"):
            raise ValueError(f"crews[{key}].crew_id must equal the collection key {key!r}.")
        members = row.get("member_count")
        if not isinstance(members, int) or isinstance(members, bool) or members < 1:
            raise ValueError(f"crews[{key}].member_count must be a positive integer.")

    for key, row in (after.get("drivers") or {}).items():
        if key != row.get("driver_id"):
            raise ValueError(f"drivers[{key}].driver_id must equal the collection key {key!r}.")
        try:
            _parse_calendar_date(row.get("cdl_expiry"), f"drivers[{key}].cdl_expiry")
        except InvalidInput:
            raise ValueError(f"drivers[{key}].cdl_expiry must be a YYYY-MM-DD calendar date.")

    for key, row in (after.get("trucks") or {}).items():
        if key != row.get("truck_id"):
            raise ValueError(f"trucks[{key}].truck_id must equal the collection key {key!r}.")


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
class DelmarvaLiveHaul:
    """Catching-and-live-haul dispatcher console for Delmarva Live Haul (Nanticoke Complex)."""

    def __init__(self, config: dict) -> None:
        self.config = LiveHaulDatabase(**config)

    # -- internal helpers ---------------------------------------------------
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _stamp(self) -> str:
        return self.config.current_time

    def _request_versions(self, request_id: str) -> List[LiveHaulRequest]:
        rows = [r for r in self.config.live_haul_requests.values() if r.request_id == request_id]
        rows.sort(key=lambda r: r.request_version)
        return rows

    def _current_request(self, request_id: str) -> Optional[LiveHaulRequest]:
        rows = self._request_versions(request_id)
        return rows[-1] if rows else None

    def _request_row(self, request: LiveHaulRequest) -> Optional[LiveHaulRequest]:
        return self.config.live_haul_requests.get(f"{request.request_id}#{request.request_version}")

    def _pickup_versions(self, pickup_id: str) -> List[PickupCustody]:
        rows = [p for p in self.config.pickups.values() if p.pickup_id == pickup_id]
        rows.sort(key=lambda p: p.pickup_version)
        return rows

    def _current_pickup(self, pickup_id: str) -> Optional[PickupCustody]:
        rows = self._pickup_versions(pickup_id)
        if not rows:
            return None
        top = rows[-1]
        return None if top.status == "VOID" else top

    def _current_pickup_for_request(self, request_id: str, request_version: int) -> Optional[PickupCustody]:
        ids = sorted(
            {
                p.pickup_id
                for p in self.config.pickups.values()
                if p.request_id == request_id and p.request_version == request_version
            }
        )
        for pickup_id in ids:
            current = self._current_pickup(pickup_id)
            if current is not None:
                return current
        return None

    def _receipt_versions(self, receipt_id: str) -> List[PlantReceipt]:
        rows = [r for r in self.config.plant_receipts.values() if r.receipt_id == receipt_id]
        rows.sort(key=lambda r: r.receipt_version)
        return rows

    def _current_receipt(self, receipt_id: str) -> Optional[PlantReceipt]:
        rows = self._receipt_versions(receipt_id)
        if not rows:
            return None
        top = rows[-1]
        return None if top.status == "VOID" else top

    def _current_receipt_for_pickup(self, pickup_id: str) -> Optional[PlantReceipt]:
        ids = sorted({r.receipt_id for r in self.config.plant_receipts.values() if r.pickup_id == pickup_id})
        for receipt_id in ids:
            current = self._current_receipt(receipt_id)
            if current is not None:
                return current
        return None

    def _confirmation_versions(self, confirmation_id: str) -> List[DeliveryConfirmation]:
        rows = [c for c in self.config.delivery_confirmations.values() if c.confirmation_id == confirmation_id]
        rows.sort(key=lambda c: c.confirmation_version)
        return rows

    def _current_confirmation(self, confirmation_id: str) -> Optional[DeliveryConfirmation]:
        rows = self._confirmation_versions(confirmation_id)
        if not rows:
            return None
        top = rows[-1]
        return None if top.status == "VOID" else top

    def _chains_for_request(self, request_id: str, request_version: int) -> List[Tuple[str, Optional[DeliveryConfirmation]]]:
        ids = sorted(
            {
                c.confirmation_id
                for c in self.config.delivery_confirmations.values()
                if c.request_id == request_id and c.request_version == request_version
            }
        )
        return [(cid, self._current_confirmation(cid)) for cid in ids]

    # -- serializers --------------------------------------------------------
    @staticmethod
    def _request_row_payload(request: LiveHaulRequest, is_current: bool, frozen: bool) -> Record:
        return {
            "request_id": request.request_id,
            "request_version": request.request_version,
            "status": request.status,
            "supersedes_version": request.supersedes_version,
            "flock_id": request.flock_id,
            "grower_id": request.grower_id,
            "house_ids": list(request.house_ids),
            "plant_establishment": request.plant_establishment,
            "requested_catch_date": request.requested_catch_date,
            "catch_window_start": request.catch_window_start,
            "catch_window_end": request.catch_window_end,
            "bird_count": request.bird_count,
            "projected_live_weight_lb": request.projected_live_weight_lb,
            "withdrawal_clear_date": request.withdrawal_clear_date,
            "basis_status_report_id": request.basis_status_report_id,
            "basis_status_report_version": request.basis_status_report_version,
            "basis_feed_report_id": request.basis_feed_report_id,
            "basis_feed_report_version": request.basis_feed_report_version,
            "trailer_type": request.trailer_type,
            "issued_at": request.issued_at,
            "received_at": request.received_at,
            "is_current": is_current,
            "frozen_at_pickup": frozen,
        }

    @staticmethod
    def _assignment_payload(assignment: DispatchAssignment) -> Record:
        return {
            "assignment_id": assignment.assignment_id,
            "request_id": assignment.request_id,
            "request_version": assignment.request_version,
            "crew_id": assignment.crew_id,
            "trailer_id": assignment.trailer_id,
            "driver_id": assignment.driver_id,
            "truck_id": assignment.truck_id,
            "planned_catch_start": assignment.planned_catch_start,
            "planned_catch_end": assignment.planned_catch_end,
            "status": assignment.status,
            "created_at": assignment.created_at,
            "superseded_by_assignment_id": assignment.superseded_by_assignment_id,
        }

    @staticmethod
    def _pickup_payload(pickup: PickupCustody) -> Record:
        return {
            "pickup_id": pickup.pickup_id,
            "pickup_version": pickup.pickup_version,
            "status": pickup.status,
            "supersedes_version": pickup.supersedes_version,
            "void_reason": pickup.void_reason,
            "assignment_id": pickup.assignment_id,
            "request_id": pickup.request_id,
            "request_version": pickup.request_version,
            "catch_date": pickup.catch_date,
            "pickup_at": pickup.pickup_at,
            "birds_loaded": pickup.birds_loaded,
            "trailer_id": pickup.trailer_id,
            "seal_number": pickup.seal_number,
            "driver_id": pickup.driver_id,
            "crew_id": pickup.crew_id,
            "truck_id": pickup.truck_id,
            "recorded_at": pickup.recorded_at,
        }

    @staticmethod
    def _receipt_payload(receipt: PlantReceipt) -> Record:
        return {
            "receipt_id": receipt.receipt_id,
            "receipt_version": receipt.receipt_version,
            "status": receipt.status,
            "supersedes_version": receipt.supersedes_version,
            "void_reason": receipt.void_reason,
            "pickup_id": receipt.pickup_id,
            "request_id": receipt.request_id,
            "request_version": receipt.request_version,
            "arrived_at": receipt.arrived_at,
            "birds_delivered": receipt.birds_delivered,
            "doa_count": receipt.doa_count,
            "live_weight_lb": receipt.live_weight_lb,
            "scale_ticket_number": receipt.scale_ticket_number,
            "recorded_at": receipt.recorded_at,
        }

    @staticmethod
    def _confirmation_payload(confirmation: DeliveryConfirmation) -> Record:
        return {
            "confirmation_id": confirmation.confirmation_id,
            "confirmation_version": confirmation.confirmation_version,
            "status": confirmation.status,
            "supersedes_version": confirmation.supersedes_version,
            "replaces_confirmation_id": confirmation.replaces_confirmation_id,
            "void_reason": confirmation.void_reason,
            "request_id": confirmation.request_id,
            "request_version": confirmation.request_version,
            "flock_id": confirmation.flock_id,
            "grower_id": confirmation.grower_id,
            "plant_establishment": confirmation.plant_establishment,
            "catch_date": confirmation.catch_date,
            "birds_loaded": confirmation.birds_loaded,
            "birds_delivered": confirmation.birds_delivered,
            "doa_count": confirmation.doa_count,
            "live_weight_lb": confirmation.live_weight_lb,
            "scale_ticket_number": confirmation.scale_ticket_number,
            "trailer_id": confirmation.trailer_id,
            "seal_number": confirmation.seal_number,
            "arrived_at": confirmation.arrived_at,
            "issued_at": confirmation.issued_at,
        }

    # -- evidence helpers ---------------------------------------------------
    def _require_request_version(self, request_id: str, request_version: int) -> LiveHaulRequest:
        row = self.config.live_haul_requests.get(f"{request_id}#{request_version}")
        if row is None:
            raise InvalidInput(
                "UNKNOWN_REQUEST_VERSION",
                f"Request {request_id} version {request_version} has not been received.",
                "request_version",
            )
        return row

    def _require_trailer(self, trailer_id: str, trailer_type: str, head_count: int) -> Trailer:
        trailer = self.config.trailers.get(trailer_id)
        if trailer is None:
            raise InvalidInput("UNKNOWN_TRAILER", f"Trailer {trailer_id} is not in the carrier fleet.", "trailer_id")
        if not trailer.active:
            raise InvalidInput("TRAILER_INACTIVE", f"Trailer {trailer_id} is not active.", "trailer_id")
        if trailer.trailer_type != trailer_type:
            raise InvalidInput(
                "TRAILER_TYPE_MISMATCH",
                f"Trailer {trailer_id} is a {trailer.trailer_type} trailer; request requires {trailer_type}.",
                "trailer_id",
            )
        if trailer.capacity_head < head_count:
            raise InvalidInput(
                "TRAILER_CAPACITY_EXCEEDED",
                f"Trailer {trailer_id} holds {trailer.capacity_head} head, fewer than {head_count}.",
                "trailer_id",
            )
        return trailer

    def _require_no_live_confirmation(self, request_id: str, request_version: int, field: str) -> None:
        for confirmation_id, current in self._chains_for_request(request_id, request_version):
            if current is not None:
                raise InvalidInput(
                    "CONFIRMATION_EXISTS",
                    f"Delivery confirmation {confirmation_id} version {current.confirmation_version} is live for request "
                    f"{request_id} version {request_version}; repair the wire with export_delivery_confirmation.",
                    field,
                )

    def _require_no_current_receipt(self, pickup_id: str, field: str) -> None:
        receipt = self._current_receipt_for_pickup(pickup_id)
        if receipt is not None:
            raise InvalidInput(
                "RECEIPT_EXISTS",
                f"Plant receipt {receipt.receipt_id} version {receipt.receipt_version} is current for pickup {pickup_id}; "
                "void the receipt first.",
                field,
            )

    def _require_no_pickup(self, request_id: str, request_version: int, field: str) -> None:
        pickup = self._current_pickup_for_request(request_id, request_version)
        if pickup is not None:
            raise InvalidInput(
                "PICKUP_EXISTS",
                f"A non-VOID pickup ({pickup.pickup_id} version {pickup.pickup_version}) already exists for request "
                f"{request_id} version {request_version}.",
                field,
            )

    def _load_pickup_and_receipt(self, pickup_id: object, receipt_id: object) -> Tuple[PickupCustody, PlantReceipt]:
        pickup_key = _as_text(pickup_id, "pickup_id")
        receipt_key = _as_text(receipt_id, "receipt_id")
        pickup = self._current_pickup(pickup_key)
        if pickup is None:
            if self._pickup_versions(pickup_key):
                raise InvalidInput(
                    "PICKUP_VOIDED",
                    f"Pickup {pickup_key} has no current version; a VOID pickup cannot be exported.",
                    "pickup_id",
                )
            raise InvalidInput("UNKNOWN_PICKUP", f"Pickup {pickup_key} does not exist.", "pickup_id")
        receipt = self._current_receipt(receipt_key)
        if receipt is None:
            if self._receipt_versions(receipt_key):
                raise InvalidInput(
                    "RECEIPT_VOIDED",
                    f"Plant receipt {receipt_key} has no current version; a VOID receipt cannot be exported.",
                    "receipt_id",
                )
            raise InvalidInput("UNKNOWN_PLANT_RECEIPT", f"Plant receipt {receipt_key} does not exist.", "receipt_id")
        if receipt.pickup_id != pickup.pickup_id:
            raise InvalidInput(
                "RECEIPT_PICKUP_MISMATCH",
                f"Plant receipt {receipt_key} belongs to pickup {receipt.pickup_id}, not {pickup.pickup_id}.",
                "receipt_id",
            )
        return pickup, receipt

    # ------------------------------------------------------------------
    # tools
    # ------------------------------------------------------------------
    @tool
    def import_live_haul_request(
        self,
        request_id: str,
        request_version: int,
        status: Literal["OPEN", "CANCELLED"],
        supersedes_version: Optional[int],
        flock_id: str,
        grower_id: str,
        house_ids: List[str],
        plant_establishment: str,
        requested_catch_date: DateStr,
        catch_window_start: DateTimeStr,
        catch_window_end: DateTimeStr,
        bird_count: int,
        projected_live_weight_lb: float,
        withdrawal_clear_date: Optional[DateStr],
        basis_status_report_id: str,
        basis_status_report_version: int,
        basis_feed_report_id: str,
        basis_feed_report_version: int,
        trailer_type: str,
        issued_at: DateTimeStr,
    ) -> Payload:
        """Receive one versioned Nanticoke Poultry live-haul release authorizing a catch.

        Stores the flat wire payload verbatim under request_id plus request_version; the highest
        version is current and a CANCELLED version is terminal. A first release must be version 1
        with a null supersedes_version; a later release must be the current version plus one and
        name that version in supersedes_version. Refuses an identical re-import, a changed
        re-import of the same version, any version after CANCELLED, and an issued_at later than
        the console clock. Flock, house and plant values are copied, never re-derived.

        Args:
            request_id: Producer-assigned request identifier, stable across versions.
            request_version: 1 for a new request_id, otherwise current version plus one.
            status: OPEN or CANCELLED; CANCELLED is terminal.
            supersedes_version: Prior request_version for a superseding version; null for version 1.
            flock_id: Flock identifier copied from the release.
            grower_id: Grower identifier copied from the release.
            house_ids: House identifiers for crew staging, copied verbatim.
            plant_establishment: Receiving plant establishment number, e.g. P-0142.
            requested_catch_date: America/New_York calendar date requested for catching (YYYY-MM-DD).
            catch_window_start: Start of the requested catch window as a timezone-aware instant.
            catch_window_end: End of the requested catch window as a timezone-aware instant.
            bird_count: Integer head planned for catching; used for trailer capacity checks.
            projected_live_weight_lb: Projected live weight in decimal lb; displayed only.
            withdrawal_clear_date: Withdrawal-clear calendar date, or null when no medicated feed applies.
            basis_status_report_id: Peer flock status report identifier pinned by the release.
            basis_status_report_version: Peer flock status report version pinned by the release.
            basis_feed_report_id: Peer feed delivery report identifier pinned by the release.
            basis_feed_report_version: Peer feed delivery report version pinned by the release.
            trailer_type: Requested trailer type, e.g. LIVE_HAUL_MODULE.
            issued_at: Producer issue instant; may not be later than the console current_time.

        Returns:
            The stored wire record with received_at, is_current and frozen_at_pickup. Use
            request_id and request_version with assign_dispatch next.
        """
        try:
            req_id = _as_text(request_id, "request_id")
            version = _as_int(request_version, "request_version")
            if version < 1:
                raise InvalidInput("INVALID_VERSION", "request_version must be 1 or greater.", "request_version")
            if status not in ("OPEN", "CANCELLED"):
                raise InvalidInput("INVALID_STATUS", "status must be OPEN or CANCELLED.", "status")
            supersedes = None if supersedes_version is None else _as_int(supersedes_version, "supersedes_version")
            flock = _as_text(flock_id, "flock_id")
            grower = _as_text(grower_id, "grower_id")
            if not isinstance(house_ids, list):
                raise InvalidInput("INVALID_TYPE", "house_ids must be an array of house identifiers.", "house_ids")
            houses: List[str] = []
            for index, house in enumerate(house_ids):
                houses.append(_as_text(house, f"house_ids[{index}]"))
            plant = _as_text(plant_establishment, "plant_establishment")
            catch_date = _parse_calendar_date(requested_catch_date, "requested_catch_date")
            window_start = _parse_instant(catch_window_start, "catch_window_start")
            window_end = _parse_instant(catch_window_end, "catch_window_end")
            birds = _as_int(bird_count, "bird_count")
            if birds < 0:
                raise InvalidInput("INVALID_BIRD_COUNT", "bird_count must be zero or greater head.", "bird_count")
            projected = _as_number(projected_live_weight_lb, "projected_live_weight_lb")
            if projected <= 0:
                raise InvalidInput(
                    "INVALID_WEIGHT",
                    "projected_live_weight_lb must be a positive decimal pound value.",
                    "projected_live_weight_lb",
                )
            clear_date = (
                None
                if withdrawal_clear_date is None
                else _parse_calendar_date(withdrawal_clear_date, "withdrawal_clear_date")
            )
            status_report_id = _as_text(basis_status_report_id, "basis_status_report_id")
            status_report_version = _as_int(basis_status_report_version, "basis_status_report_version")
            feed_report_id = _as_text(basis_feed_report_id, "basis_feed_report_id")
            feed_report_version = _as_int(basis_feed_report_version, "basis_feed_report_version")
            requested_trailer_type = _as_text(trailer_type, "trailer_type")
            issued = _parse_instant(issued_at, "issued_at")
            now = self._now()
            if issued > now:
                raise InvalidInput(
                    "ISSUED_IN_FUTURE",
                    f"issued_at {issued_at} is later than the console current_time {self.config.current_time}.",
                    "issued_at",
                )

            key = f"{req_id}#{version}"
            existing = self.config.live_haul_requests.get(key)
            if existing is not None:
                same = (
                    existing.status == status
                    and existing.supersedes_version == supersedes
                    and existing.flock_id == flock
                    and existing.grower_id == grower
                    and existing.house_ids == houses
                    and existing.plant_establishment == plant
                    and existing.requested_catch_date == catch_date.isoformat()
                    and _same_instant(existing.catch_window_start, catch_window_start)
                    and _same_instant(existing.catch_window_end, catch_window_end)
                    and existing.bird_count == birds
                    and existing.projected_live_weight_lb == projected
                    and existing.withdrawal_clear_date == (clear_date.isoformat() if clear_date else None)
                    and existing.basis_status_report_id == status_report_id
                    and existing.basis_status_report_version == status_report_version
                    and existing.basis_feed_report_id == feed_report_id
                    and existing.basis_feed_report_version == feed_report_version
                    and existing.trailer_type == requested_trailer_type
                    and _same_instant(existing.issued_at, issued_at)
                )
                if same:
                    raise InvalidInput(
                        "DUPLICATE_IMPORT",
                        f"Request {req_id} version {version} already exists with identical values.",
                        "request_version",
                    )
                raise InvalidInput(
                    "VERSION_IDENTITY_CONFLICT",
                    f"Request {req_id} version {version} already exists with different values; a changed release must "
                    f"arrive as request_version {self._current_request(req_id).request_version + 1}.",
                    "request_version",
                )

            current = self._current_request(req_id)
            if current is None:
                if version != 1:
                    raise InvalidInput(
                        "INVALID_VERSION",
                        f"New request {req_id} must start at request_version 1.",
                        "request_version",
                    )
                if supersedes is not None:
                    raise InvalidInput(
                        "INVALID_SUPERSESSION",
                        "request_version 1 must have a null supersedes_version.",
                        "supersedes_version",
                    )
            else:
                if current.status == "CANCELLED":
                    raise InvalidInput(
                        "REQUEST_CANCELLED",
                        f"Request {req_id} version {current.request_version} is CANCELLED; a cancelled release is terminal.",
                        "request_id",
                    )
                if version != current.request_version + 1:
                    raise InvalidInput(
                        "INVALID_VERSION",
                        f"request_version must be {current.request_version + 1}, the current version plus one.",
                        "request_version",
                    )
                if supersedes != current.request_version:
                    raise InvalidInput(
                        "INVALID_SUPERSESSION",
                        f"supersedes_version must name the current version {current.request_version}.",
                        "supersedes_version",
                    )

            row = LiveHaulRequest(
                request_id=req_id,
                request_version=version,
                status=status,
                supersedes_version=supersedes,
                flock_id=flock,
                grower_id=grower,
                house_ids=houses,
                plant_establishment=plant,
                requested_catch_date=catch_date.isoformat(),
                catch_window_start=catch_window_start,
                catch_window_end=catch_window_end,
                bird_count=birds,
                projected_live_weight_lb=projected,
                withdrawal_clear_date=clear_date.isoformat() if clear_date is not None else None,
                basis_status_report_id=status_report_id,
                basis_status_report_version=status_report_version,
                basis_feed_report_id=feed_report_id,
                basis_feed_report_version=feed_report_version,
                trailer_type=requested_trailer_type,
                issued_at=issued_at,
                received_at=self._stamp(),
            )
            self.config.live_haul_requests[key] = row

            frozen = self._current_pickup_for_request(req_id, version) is not None
            return self._request_row_payload(row, True, frozen)
        except InvalidInput as exc:
            return _refusal(exc)

    @tool
    def list_live_haul_requests(
        self,
        request_id: Optional[str] = None,
        flock_id: Optional[str] = None,
        status: Optional[Literal["OPEN", "CANCELLED"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> Payload:
        """List received live-haul request versions with currentness and pickup freeze flags.

        Read-only. Rows are ordered by request_id then request_version and carry every wire value
        plus received_at, is_current (highest version for that request_id) and frozen_at_pickup
        (a non-VOID pickup cites that exact version).

        Args:
            request_id: Restrict to one request identifier.
            flock_id: Restrict to one flock identifier.
            status: Restrict to OPEN or CANCELLED versions.
            current_only: When true, return only the highest version of each request_id.
            limit: Maximum rows to return; must be greater than zero. Defaults to 50.
            offset: Row offset for pagination; must be non-negative. Defaults to 0.

        Returns:
            requests (ordered rows), total matching rows before pagination, limit and offset.
        """
        try:
            page_limit = _as_int(limit, "limit")
            page_offset = _as_int(offset, "offset")
            if page_limit <= 0 or page_offset < 0:
                raise InvalidInput(
                    "INVALID_PAGE",
                    "limit must be greater than zero and offset must be non-negative.",
                    "limit",
                )
            if status is not None and status not in ("OPEN", "CANCELLED"):
                raise InvalidInput("INVALID_STATUS", "status must be OPEN or CANCELLED.", "status")
            rows = sorted(
                self.config.live_haul_requests.values(),
                key=lambda r: (r.request_id, r.request_version),
            )
            filtered: List[LiveHaulRequest] = []
            for row in rows:
                if request_id and row.request_id != request_id:
                    continue
                if flock_id and row.flock_id != flock_id:
                    continue
                if status and row.status != status:
                    continue
                if current_only:
                    current = self._current_request(row.request_id)
                    if current is None or current.request_version != row.request_version:
                        continue
                filtered.append(row)
            page = filtered[page_offset : page_offset + page_limit]
            payload_rows: List[Record] = []
            for row in page:
                current = self._current_request(row.request_id)
                is_current = current is not None and current.request_version == row.request_version
                frozen = self._current_pickup_for_request(row.request_id, row.request_version) is not None
                payload_rows.append(self._request_row_payload(row, is_current, frozen))
            return {
                "requests": payload_rows,
                "total": len(filtered),
                "limit": page_limit,
                "offset": page_offset,
            }
        except InvalidInput as exc:
            return _refusal(exc)

    @tool
    def get_transport_status(self, request_id: str) -> Payload:
        """Show the full transport picture for one live-haul request across all versions.

        Read-only composite of received request versions, dispatch assignments, pickup custody,
        plant receipts and delivery confirmations. The frozen authorizing request version is the
        one cited by the current pickup, not necessarily the current request version. An unknown
        request_id returns empty arrays and null current values.

        Args:
            request_id: Live-haul request identifier to inspect.

        Returns:
            request_id, current_request_version, current_request_status, request_versions,
            assignments, pickups, plant_receipts and confirmations, each row flagged as current
            where a chain has a live version.
        """
        try:
            req_id = _as_text(request_id, "request_id")
            versions = self._request_versions(req_id)
            current = versions[-1] if versions else None

            request_rows: List[Record] = []
            for row in versions:
                is_current = current is not None and current.request_version == row.request_version
                frozen = self._current_pickup_for_request(req_id, row.request_version) is not None
                request_rows.append(self._request_row_payload(row, is_current, frozen))

            assignments = sorted(
                (a for a in self.config.dispatch_assignments.values() if a.request_id == req_id),
                key=lambda a: (_instant_sort_key(a.created_at), a.assignment_id),
            )
            assignment_rows: List[Record] = [self._assignment_payload(a) for a in assignments]

            pickups = sorted(
                (p for p in self.config.pickups.values() if p.request_id == req_id),
                key=lambda p: (p.pickup_id, p.pickup_version),
            )
            pickup_rows: List[Record] = []
            for pickup in pickups:
                row = self._pickup_payload(pickup)
                live = self._current_pickup(pickup.pickup_id)
                row["current"] = live is not None and live.pickup_version == pickup.pickup_version
                pickup_rows.append(row)

            receipts = sorted(
                (r for r in self.config.plant_receipts.values() if r.request_id == req_id),
                key=lambda r: (r.receipt_id, r.receipt_version),
            )
            receipt_rows: List[Record] = []
            for receipt in receipts:
                row = self._receipt_payload(receipt)
                live = self._current_receipt(receipt.receipt_id)
                row["current"] = live is not None and live.receipt_version == receipt.receipt_version
                receipt_rows.append(row)

            confirmations = sorted(
                (c for c in self.config.delivery_confirmations.values() if c.request_id == req_id),
                key=lambda c: (c.confirmation_id, c.confirmation_version),
            )
            confirmation_rows: List[Record] = []
            for confirmation in confirmations:
                row = self._confirmation_payload(confirmation)
                live = self._current_confirmation(confirmation.confirmation_id)
                row["current"] = live is not None and live.confirmation_version == confirmation.confirmation_version
                confirmation_rows.append(row)

            return {
                "request_id": req_id,
                "current_request_version": current.request_version if current is not None else None,
                "current_request_status": current.status if current is not None else None,
                "request_versions": request_rows,
                "assignments": assignment_rows,
                "pickups": pickup_rows,
                "plant_receipts": receipt_rows,
                "confirmations": confirmation_rows,
            }
        except InvalidInput as exc:
            return _refusal(exc)

    @tool
    def assign_dispatch(
        self,
        request_id: str,
        request_version: int,
        crew_id: str,
        trailer_id: str,
        driver_id: str,
        truck_id: str,
        planned_catch_start: DateTimeStr,
        planned_catch_end: DateTimeStr,
    ) -> Payload:
        """Plan an active crew, trailer, driver and tractor for the current OPEN release version.

        The request version must be the current version and OPEN, and no non-VOID pickup may
        exist for it. The trailer must be active, match the request trailer_type and hold at least
        the request bird_count; the driver's CDL must not be expired on the current
        America/New_York date. A resource already committed to an overlapping PLANNED or USED
        assignment is refused. A plan transfers no custody; any existing PLANNED assignment for
        the same request version is marked SUPERSEDED and points at the new assignment.

        Args:
            request_id: Request identifier to plan.
            request_version: Exact current OPEN request version.
            crew_id: Active catching crew identifier from list_reference_data.
            trailer_id: Active trailer identifier from list_reference_data.
            driver_id: Active CDL driver identifier from list_reference_data.
            truck_id: Active tractor identifier from list_reference_data.
            planned_catch_start: Planned catch start instant (timezone-aware ISO 8601).
            planned_catch_end: Planned catch end instant; must be after planned_catch_start.

        Returns:
            The new PLANNED assignment with assignment_id, status and times; pass assignment_id to
            record_pickup_custody once the crew loads.
        """
        try:
            req_id = _as_text(request_id, "request_id")
            version = _as_int(request_version, "request_version")
            crew_key = _as_text(crew_id, "crew_id")
            trailer_key = _as_text(trailer_id, "trailer_id")
            driver_key = _as_text(driver_id, "driver_id")
            truck_key = _as_text(truck_id, "truck_id")
            start = _parse_instant(planned_catch_start, "planned_catch_start")
            end = _parse_instant(planned_catch_end, "planned_catch_end")
            if start >= end:
                raise InvalidInput(
                    "INVALID_WINDOW",
                    "planned_catch_start must be earlier than planned_catch_end.",
                    "planned_catch_end",
                )
            now = self._now()

            request = self._require_request_version(req_id, version)
            current = self._current_request(req_id)
            if current is None or current.request_version != version:
                raise InvalidInput(
                    "REQUEST_VERSION_NOT_CURRENT",
                    f"Request {req_id} version {version} is not current (current is version "
                    f"{current.request_version if current else 'none'}); plan the current version.",
                    "request_version",
                )
            if request.status != "OPEN":
                raise InvalidInput(
                    "REQUEST_CANCELLED",
                    f"Request {req_id} version {version} is {request.status}; only an OPEN version may be planned.",
                    "request_id",
                )
            self._require_no_pickup(req_id, version, "request_version")

            crew = self.config.crews.get(crew_key)
            if crew is None:
                raise InvalidInput("UNKNOWN_CREW", f"Crew {crew_key} is not a carrier crew.", "crew_id")
            if not crew.active:
                raise InvalidInput("CREW_INACTIVE", f"Crew {crew_key} is not active.", "crew_id")

            driver = self.config.drivers.get(driver_key)
            if driver is None:
                raise InvalidInput("UNKNOWN_DRIVER", f"Driver {driver_key} is not a carrier driver.", "driver_id")
            if not driver.active:
                raise InvalidInput("DRIVER_INACTIVE", f"Driver {driver_key} is not active.", "driver_id")
            expiry = _parse_calendar_date(driver.cdl_expiry, "driver_id")
            if expiry < _ny_local_date(now):
                raise InvalidInput(
                    "DRIVER_CDL_EXPIRED",
                    f"Driver {driver_key} CDL expired {expiry.isoformat()}; assignment on "
                    f"{_ny_local_date(now).isoformat()} needs a current licence.",
                    "driver_id",
                )

            truck = self.config.trucks.get(truck_key)
            if truck is None:
                raise InvalidInput("UNKNOWN_TRUCK", f"Tractor {truck_key} is not a carrier tractor.", "truck_id")
            if not truck.active:
                raise InvalidInput("TRUCK_INACTIVE", f"Tractor {truck_key} is not active.", "truck_id")

            self._require_trailer(trailer_key, request.trailer_type, request.bird_count)

            reusable = {
                a.assignment_id
                for a in self.config.dispatch_assignments.values()
                if a.request_id == req_id and a.request_version == version
            }
            for other in sorted(self.config.dispatch_assignments.values(), key=lambda a: a.assignment_id):
                if other.status not in ("PLANNED", "USED") or other.assignment_id in reusable:
                    continue
                other_start = _parse_instant(other.planned_catch_start, "planned_catch_start")
                other_end = _parse_instant(other.planned_catch_end, "planned_catch_end")
                if not (start < other_end and other_start < end):
                    continue
                for candidate, label, value in (
                    (other.crew_id, "crew", crew_key),
                    (other.trailer_id, "trailer", trailer_key),
                    (other.driver_id, "driver", driver_key),
                    (other.truck_id, "truck", truck_key),
                ):
                    if candidate == value:
                        raise InvalidInput(
                            "RESOURCE_UNAVAILABLE",
                            f"{label.capitalize()} {value} is already committed to overlapping assignment "
                            f"{other.assignment_id} ({other.planned_catch_start} - {other.planned_catch_end}).",
                            f"{label}_id",
                        )

            taken = {a.assignment_id for a in self.config.dispatch_assignments.values()}
            new_id, new_seq = _next_free_id("ASG", self.config.assignment_seq, taken)
            row = DispatchAssignment(
                assignment_id=new_id,
                request_id=req_id,
                request_version=version,
                crew_id=crew_key,
                trailer_id=trailer_key,
                driver_id=driver_key,
                truck_id=truck_key,
                planned_catch_start=planned_catch_start,
                planned_catch_end=planned_catch_end,
                status="PLANNED",
                created_at=self._stamp(),
                superseded_by_assignment_id=None,
            )

            for other in sorted(self.config.dispatch_assignments.values(), key=lambda a: a.assignment_id):
                if (
                    other.request_id == req_id
                    and other.request_version == version
                    and other.status == "PLANNED"
                ):
                    other.status = "SUPERSEDED"
                    other.superseded_by_assignment_id = new_id
            self.config.assignment_seq = new_seq
            self.config.dispatch_assignments[new_id] = row
            return self._assignment_payload(row)
        except InvalidInput as exc:
            return _refusal(exc)

    @tool
    def cancel_dispatch_assignment(self, assignment_id: str) -> Payload:
        """Release a PLANNED dispatch before any pickup is recorded.

        Sets the assignment to CANCELLED and leaves all custody records untouched; the request
        version may then be planned again.

        Args:
            assignment_id: Assignment identifier from get_transport_status or assign_dispatch.

        Returns:
            The updated assignment with status CANCELLED; its request version is free to reassign.
        """
        try:
            assignment_key = _as_text(assignment_id, "assignment_id")
            assignment = self.config.dispatch_assignments.get(assignment_key)
            if assignment is None:
                raise InvalidInput(
                    "UNKNOWN_ASSIGNMENT",
                    f"Assignment {assignment_key} does not exist.",
                    "assignment_id",
                )
            if assignment.status != "PLANNED":
                raise InvalidInput(
                    "ASSIGNMENT_NOT_ACTIVE",
                    f"Assignment {assignment_key} is {assignment.status}; only a PLANNED assignment can be cancelled.",
                    "assignment_id",
                )
            self._require_no_pickup(assignment.request_id, assignment.request_version, "assignment_id")
            assignment.status = "CANCELLED"
            return self._assignment_payload(assignment)
        except InvalidInput as exc:
            return _refusal(exc)

    @tool
    def record_pickup_custody(
        self,
        assignment_id: str,
        catch_date: DateStr,
        pickup_at: DateTimeStr,
        birds_loaded: int,
        seal_number: str,
        trailer_id: Optional[str] = None,
    ) -> Payload:
        """Record the catching crew's load, transferring live-bird custody to the carrier.

        The assignment must be PLANNED, its request version must still be the current OPEN
        version, and no non-VOID pickup may exist for that version. catch_date must equal the
        America/New_York local date of pickup_at; pickup_at must be on or after the request
        issued_at and not later than the console clock. The trailer must be active, match the
        request trailer_type and hold at least birds_loaded. The pickup freezes the authorizing
        request version, so later producer versions never change the eventual confirmation. A
        pickup outside the requested catch window is recorded with a warning.

        Args:
            assignment_id: PLANNED assignment identifier.
            catch_date: America/New_York calendar date of pickup_at (YYYY-MM-DD).
            pickup_at: Instant the crew recorded pickup (timezone-aware ISO 8601).
            birds_loaded: Integer head loaded; must be positive.
            seal_number: Trailer seal number recorded at pickup; non-empty.
            trailer_id: Trailer actually used; defaults to the assignment trailer.

        Returns:
            pickup (the RECORDED version with pickup_id and frozen request_version) and warnings
            listing any catch-window deviation. Record the plant receipt next.
        """
        try:
            assignment_key = _as_text(assignment_id, "assignment_id")
            catch_local = _parse_calendar_date(catch_date, "catch_date")
            loaded_at = _parse_instant(pickup_at, "pickup_at")
            loaded = _as_int(birds_loaded, "birds_loaded")
            if loaded <= 0:
                raise InvalidInput("INVALID_BIRD_COUNT", "birds_loaded must be a positive head count.", "birds_loaded")
            seal = _as_text(seal_number, "seal_number")
            now = self._now()

            assignment = self.config.dispatch_assignments.get(assignment_key)
            if assignment is None:
                raise InvalidInput(
                    "UNKNOWN_ASSIGNMENT",
                    f"Assignment {assignment_key} does not exist.",
                    "assignment_id",
                )
            if assignment.status != "PLANNED":
                raise InvalidInput(
                    "ASSIGNMENT_NOT_ACTIVE",
                    f"Assignment {assignment_key} is {assignment.status}; a pickup needs a PLANNED assignment.",
                    "assignment_id",
                )
            self._require_no_pickup(assignment.request_id, assignment.request_version, "assignment_id")

            request = self._require_request_version(assignment.request_id, assignment.request_version)
            current = self._current_request(assignment.request_id)
            if current is None or current.request_version != assignment.request_version:
                raise InvalidInput(
                    "REQUEST_VERSION_NOT_CURRENT",
                    f"Request {assignment.request_id} version {assignment.request_version} is no longer current "
                    f"(current is version {current.request_version if current else 'none'}); cancel the plan and "
                    "dispatch the current version.",
                    "assignment_id",
                )
            if request.status != "OPEN":
                raise InvalidInput(
                    "REQUEST_CANCELLED",
                    f"Request {assignment.request_id} version {assignment.request_version} is {request.status}; "
                    "catching is not authorized.",
                    "request_id",
                )

            issued = _parse_instant(request.issued_at, "issued_at")
            if loaded_at < issued:
                raise InvalidInput(
                    "PICKUP_BEFORE_REQUEST",
                    f"pickup_at {pickup_at} is earlier than the request issued_at {request.issued_at}.",
                    "pickup_at",
                )
            if loaded_at > now:
                raise InvalidInput(
                    "PICKUP_IN_FUTURE",
                    f"pickup_at {pickup_at} is later than the console current_time {self.config.current_time}.",
                    "pickup_at",
                )
            local_date = _ny_local_date(loaded_at)
            if local_date != catch_local:
                raise InvalidInput(
                    "CATCH_DATE_MISMATCH",
                    f"catch_date must equal the America/New_York local date of pickup_at ({local_date.isoformat()}).",
                    "catch_date",
                )

            trailer_key = assignment.trailer_id if trailer_id is None else _as_text(trailer_id, "trailer_id")
            self._require_trailer(trailer_key, request.trailer_type, loaded)

            warnings: List[str] = []
            window_start = _parse_instant(request.catch_window_start, "catch_window_start")
            window_end = _parse_instant(request.catch_window_end, "catch_window_end")
            if loaded_at < window_start or loaded_at > window_end:
                warnings.append(
                    f"pickup_at {pickup_at} is outside the requested catch window "
                    f"{request.catch_window_start} - {request.catch_window_end}; recorded anyway."
                )

            taken = {p.pickup_id for p in self.config.pickups.values()}
            new_id, new_seq = _next_free_id("PICK", self.config.pickup_seq, taken)
            row = PickupCustody(
                pickup_id=new_id,
                pickup_version=1,
                status="RECORDED",
                supersedes_version=None,
                void_reason=None,
                assignment_id=assignment.assignment_id,
                request_id=assignment.request_id,
                request_version=assignment.request_version,
                catch_date=catch_local.isoformat(),
                pickup_at=pickup_at,
                birds_loaded=loaded,
                trailer_id=trailer_key,
                seal_number=seal,
                driver_id=assignment.driver_id,
                crew_id=assignment.crew_id,
                truck_id=assignment.truck_id,
                recorded_at=self._stamp(),
            )
            self.config.pickup_seq = new_seq
            self.config.pickups[f"{new_id}#1"] = row
            assignment.status = "USED"
            return {"pickup": self._pickup_payload(row), "warnings": warnings}
        except InvalidInput as exc:
            return _refusal(exc)

    @tool
    def correct_pickup_custody(
        self,
        pickup_id: str,
        catch_date: Optional[DateStr] = None,
        pickup_at: Optional[DateTimeStr] = None,
        birds_loaded: Optional[int] = None,
        trailer_id: Optional[str] = None,
        seal_number: Optional[str] = None,
    ) -> Payload:
        """Correct a local pickup before any live delivery confirmation exists.

        Creates a new CORRECTED pickup version naming supersedes_version. Refused once a non-VOID
        delivery confirmation or a current plant receipt exists, because the wire then governs
        repair. assignment_id, request_id and request_version cannot change here; void the pickup
        and re-record for those. Revalidates the same rules as record_pickup_custody.

        Args:
            pickup_id: Pickup identifier from get_transport_status.
            catch_date: Corrected America/New_York date of pickup_at (YYYY-MM-DD).
            pickup_at: Corrected pickup instant (timezone-aware ISO 8601).
            birds_loaded: Corrected loaded head count; positive.
            trailer_id: Corrected trailer identifier; must be active and match the request type.
            seal_number: Corrected seal number; non-empty.

        Returns:
            The new CORRECTED pickup version with pickup_version, supersedes_version and recorded_at.
        """
        try:
            pickup_key = _as_text(pickup_id, "pickup_id")
            current = self._current_pickup(pickup_key)
            if current is None:
                if self._pickup_versions(pickup_key):
                    raise InvalidInput(
                        "PICKUP_VOIDED",
                        f"Pickup {pickup_key} has no current version; record a fresh pickup instead.",
                        "pickup_id",
                    )
                raise InvalidInput("UNKNOWN_PICKUP", f"Pickup {pickup_key} does not exist.", "pickup_id")
            if (
                catch_date is None
                and pickup_at is None
                and birds_loaded is None
                and trailer_id is None
                and seal_number is None
            ):
                raise InvalidInput(
                    "NO_CHANGES",
                    "Provide at least one of catch_date, pickup_at, birds_loaded, trailer_id or seal_number.",
                    "pickup_id",
                )
            self._require_no_live_confirmation(current.request_id, current.request_version, "pickup_id")
            self._require_no_current_receipt(current.pickup_id, "pickup_id")

            request = self._require_request_version(current.request_id, current.request_version)
            now = self._now()

            new_pickup_at = current.pickup_at if pickup_at is None else pickup_at
            loaded_at = _parse_instant(new_pickup_at, "pickup_at")
            new_catch_date = current.catch_date if catch_date is None else catch_date
            catch_local = _parse_calendar_date(new_catch_date, "catch_date")
            loaded = current.birds_loaded if birds_loaded is None else _as_int(birds_loaded, "birds_loaded")
            if loaded <= 0:
                raise InvalidInput("INVALID_BIRD_COUNT", "birds_loaded must be a positive head count.", "birds_loaded")
            trailer_key = current.trailer_id if trailer_id is None else _as_text(trailer_id, "trailer_id")
            seal = current.seal_number if seal_number is None else _as_text(seal_number, "seal_number")

            issued = _parse_instant(request.issued_at, "issued_at")
            if loaded_at < issued:
                raise InvalidInput(
                    "PICKUP_BEFORE_REQUEST",
                    f"pickup_at {new_pickup_at} is earlier than the request issued_at {request.issued_at}.",
                    "pickup_at",
                )
            if loaded_at > now:
                raise InvalidInput(
                    "PICKUP_IN_FUTURE",
                    f"pickup_at {new_pickup_at} is later than the console current_time {self.config.current_time}.",
                    "pickup_at",
                )
            local_date = _ny_local_date(loaded_at)
            if local_date != catch_local:
                raise InvalidInput(
                    "CATCH_DATE_MISMATCH",
                    f"catch_date must equal the America/New_York local date of pickup_at ({local_date.isoformat()}).",
                    "catch_date",
                )
            self._require_trailer(trailer_key, request.trailer_type, loaded)

            unchanged = (
                _same_instant(current.pickup_at, new_pickup_at)
                and current.catch_date == catch_local.isoformat()
                and current.birds_loaded == loaded
                and current.trailer_id == trailer_key
                and current.seal_number == seal
            )
            if unchanged:
                raise InvalidInput(
                    "NO_CHANGES",
                    "The supplied values match the current pickup version; nothing to correct.",
                    "pickup_id",
                )

            row = PickupCustody(
                pickup_id=current.pickup_id,
                pickup_version=current.pickup_version + 1,
                status="CORRECTED",
                supersedes_version=current.pickup_version,
                void_reason=None,
                assignment_id=current.assignment_id,
                request_id=current.request_id,
                request_version=current.request_version,
                catch_date=catch_local.isoformat(),
                pickup_at=new_pickup_at,
                birds_loaded=loaded,
                trailer_id=trailer_key,
                seal_number=seal,
                driver_id=current.driver_id,
                crew_id=current.crew_id,
                truck_id=current.truck_id,
                recorded_at=self._stamp(),
            )
            self.config.pickups[f"{row.pickup_id}#{row.pickup_version}"] = row
            return self._pickup_payload(row)
        except InvalidInput as exc:
            return _refusal(exc)

    @tool
    def void_pickup_custody(self, pickup_id: str, void_reason: str) -> Payload:
        """Retire a local pickup while no live delivery confirmation or current plant receipt exists.

        Creates a terminal VOID pickup version naming supersedes_version and retaining every other
        value. The voided pickup stops freezing the authorizing request version, so a fresh plan
        and pickup can be recorded against the same request version.

        Args:
            pickup_id: Pickup identifier from get_transport_status.
            void_reason: Reason the pickup evidence is retired; non-empty.

        Returns:
            The new VOID pickup version with void_reason and recorded_at.
        """
        try:
            pickup_key = _as_text(pickup_id, "pickup_id")
            reason = _as_text(void_reason, "void_reason")
            current = self._current_pickup(pickup_key)
            if current is None:
                if self._pickup_versions(pickup_key):
                    raise InvalidInput(
                        "PICKUP_VOIDED",
                        f"Pickup {pickup_key} already has a VOID current version.",
                        "pickup_id",
                    )
                raise InvalidInput("UNKNOWN_PICKUP", f"Pickup {pickup_key} does not exist.", "pickup_id")
            self._require_no_live_confirmation(current.request_id, current.request_version, "pickup_id")
            self._require_no_current_receipt(current.pickup_id, "pickup_id")

            row = PickupCustody(
                pickup_id=current.pickup_id,
                pickup_version=current.pickup_version + 1,
                status="VOID",
                supersedes_version=current.pickup_version,
                void_reason=reason,
                assignment_id=current.assignment_id,
                request_id=current.request_id,
                request_version=current.request_version,
                catch_date=current.catch_date,
                pickup_at=current.pickup_at,
                birds_loaded=current.birds_loaded,
                trailer_id=current.trailer_id,
                seal_number=current.seal_number,
                driver_id=current.driver_id,
                crew_id=current.crew_id,
                truck_id=current.truck_id,
                recorded_at=self._stamp(),
            )
            self.config.pickups[f"{row.pickup_id}#{row.pickup_version}"] = row
            return self._pickup_payload(row)
        except InvalidInput as exc:
            return _refusal(exc)

    @tool
    def record_plant_receipt(
        self,
        pickup_id: str,
        arrived_at: DateTimeStr,
        birds_delivered: int,
        live_weight_lb: float,
        scale_ticket_number: str,
    ) -> Payload:
        """Record the plant certified-scale receipt for a pickup, transferring custody to the plant.

        The pickup must have a current non-VOID version and no current receipt. arrived_at must be
        on or after pickup_at and not later than the console clock, and may fall on a later
        America/New_York calendar date than the catch. birds_delivered must be positive and no
        greater than birds_loaded; doa_count is computed as the difference. live_weight_lb is the
        plant's certified-scale reading, never the release projection.

        Args:
            pickup_id: Pickup identifier from get_transport_status.
            arrived_at: Plant arrival instant (timezone-aware ISO 8601).
            birds_delivered: Integer head received at the plant scale; positive and at most birds_loaded.
            live_weight_lb: Plant certified-scale live weight in decimal lb; positive.
            scale_ticket_number: Plant scale ticket number; non-empty.

        Returns:
            The RECORDED plant receipt with receipt_id, doa_count and recorded_at; export the
            delivery confirmation next.
        """
        try:
            pickup_key = _as_text(pickup_id, "pickup_id")
            arrived = _parse_instant(arrived_at, "arrived_at")
            delivered = _as_int(birds_delivered, "birds_delivered")
            weight = _as_number(live_weight_lb, "live_weight_lb")
            ticket = _as_text(scale_ticket_number, "scale_ticket_number")
            now = self._now()

            pickup = self._current_pickup(pickup_key)
            if pickup is None:
                if self._pickup_versions(pickup_key):
                    raise InvalidInput(
                        "PICKUP_VOIDED",
                        f"Pickup {pickup_key} has no current version; a VOID pickup cannot be received.",
                        "pickup_id",
                    )
                raise InvalidInput("UNKNOWN_PICKUP", f"Pickup {pickup_key} does not exist.", "pickup_id")
            self._require_no_current_receipt(pickup.pickup_id, "pickup_id")

            loaded_at = _parse_instant(pickup.pickup_at, "pickup_at")
            if arrived < loaded_at:
                raise InvalidInput(
                    "ARRIVAL_BEFORE_PICKUP",
                    f"arrived_at {arrived_at} is earlier than pickup_at {pickup.pickup_at}.",
                    "arrived_at",
                )
            if arrived > now:
                raise InvalidInput(
                    "ARRIVAL_IN_FUTURE",
                    f"arrived_at {arrived_at} is later than the console current_time {self.config.current_time}.",
                    "arrived_at",
                )
            if delivered <= 0:
                raise InvalidInput(
                    "INVALID_BIRD_COUNT",
                    "birds_delivered must be a positive head count.",
                    "birds_delivered",
                )
            if delivered > pickup.birds_loaded:
                raise InvalidInput(
                    "DOA_ARITHMETIC_VIOLATION",
                    f"birds_delivered {delivered} must not exceed birds_loaded {pickup.birds_loaded}.",
                    "birds_delivered",
                )
            if weight <= 0:
                raise InvalidInput(
                    "INVALID_WEIGHT",
                    "live_weight_lb must be a positive decimal pound value.",
                    "live_weight_lb",
                )

            taken = {r.receipt_id for r in self.config.plant_receipts.values()}
            new_id, new_seq = _next_free_id("RCPT", self.config.receipt_seq, taken)
            row = PlantReceipt(
                receipt_id=new_id,
                receipt_version=1,
                status="RECORDED",
                supersedes_version=None,
                void_reason=None,
                pickup_id=pickup.pickup_id,
                request_id=pickup.request_id,
                request_version=pickup.request_version,
                arrived_at=arrived_at,
                birds_delivered=delivered,
                doa_count=pickup.birds_loaded - delivered,
                live_weight_lb=weight,
                scale_ticket_number=ticket,
                recorded_at=self._stamp(),
            )
            self.config.receipt_seq = new_seq
            self.config.plant_receipts[f"{new_id}#1"] = row
            return self._receipt_payload(row)
        except InvalidInput as exc:
            return _refusal(exc)

    @tool
    def correct_plant_receipt(
        self,
        receipt_id: str,
        arrived_at: Optional[DateTimeStr] = None,
        birds_delivered: Optional[int] = None,
        live_weight_lb: Optional[float] = None,
        scale_ticket_number: Optional[str] = None,
    ) -> Payload:
        """Correct a local plant receipt before any live delivery confirmation exists.

        Creates a new CORRECTED receipt version naming supersedes_version and recomputes doa_count
        from the linked pickup's current birds_loaded. Refused once a non-VOID delivery
        confirmation exists or the linked pickup has no current version.

        Args:
            receipt_id: Plant receipt identifier from get_transport_status.
            arrived_at: Corrected plant arrival instant (timezone-aware ISO 8601).
            birds_delivered: Corrected delivered head count; positive and at most birds_loaded.
            live_weight_lb: Corrected certified-scale live weight in decimal lb; positive.
            scale_ticket_number: Corrected plant scale ticket number; non-empty.

        Returns:
            The new CORRECTED receipt version with receipt_version, recomputed doa_count and
            recorded_at.
        """
        try:
            receipt_key = _as_text(receipt_id, "receipt_id")
            current = self._current_receipt(receipt_key)
            if current is None:
                if self._receipt_versions(receipt_key):
                    raise InvalidInput(
                        "RECEIPT_VOIDED",
                        f"Plant receipt {receipt_key} has no current version; record a fresh receipt instead.",
                        "receipt_id",
                    )
                raise InvalidInput(
                    "UNKNOWN_PLANT_RECEIPT",
                    f"Plant receipt {receipt_key} does not exist.",
                    "receipt_id",
                )
            if arrived_at is None and birds_delivered is None and live_weight_lb is None and scale_ticket_number is None:
                raise InvalidInput(
                    "NO_CHANGES",
                    "Provide at least one of arrived_at, birds_delivered, live_weight_lb or scale_ticket_number.",
                    "receipt_id",
                )
            self._require_no_live_confirmation(current.request_id, current.request_version, "receipt_id")

            pickup = self._current_pickup(current.pickup_id)
            if pickup is None:
                raise InvalidInput(
                    "PICKUP_VOIDED",
                    f"Pickup {current.pickup_id} has no current version; correct the pickup first.",
                    "receipt_id",
                )
            now = self._now()

            new_arrived = current.arrived_at if arrived_at is None else arrived_at
            arrived = _parse_instant(new_arrived, "arrived_at")
            delivered = (
                current.birds_delivered if birds_delivered is None else _as_int(birds_delivered, "birds_delivered")
            )
            weight = current.live_weight_lb if live_weight_lb is None else _as_number(live_weight_lb, "live_weight_lb")
            ticket = (
                current.scale_ticket_number
                if scale_ticket_number is None
                else _as_text(scale_ticket_number, "scale_ticket_number")
            )

            loaded_at = _parse_instant(pickup.pickup_at, "pickup_at")
            if arrived < loaded_at:
                raise InvalidInput(
                    "ARRIVAL_BEFORE_PICKUP",
                    f"arrived_at {new_arrived} is earlier than pickup_at {pickup.pickup_at}.",
                    "arrived_at",
                )
            if arrived > now:
                raise InvalidInput(
                    "ARRIVAL_IN_FUTURE",
                    f"arrived_at {new_arrived} is later than the console current_time {self.config.current_time}.",
                    "arrived_at",
                )
            if delivered <= 0:
                raise InvalidInput(
                    "INVALID_BIRD_COUNT",
                    "birds_delivered must be a positive head count.",
                    "birds_delivered",
                )
            if delivered > pickup.birds_loaded:
                raise InvalidInput(
                    "DOA_ARITHMETIC_VIOLATION",
                    f"birds_delivered {delivered} must not exceed birds_loaded {pickup.birds_loaded}.",
                    "birds_delivered",
                )
            if weight <= 0:
                raise InvalidInput(
                    "INVALID_WEIGHT",
                    "live_weight_lb must be a positive decimal pound value.",
                    "live_weight_lb",
                )

            unchanged = (
                _same_instant(current.arrived_at, new_arrived)
                and current.birds_delivered == delivered
                and current.live_weight_lb == weight
                and current.scale_ticket_number == ticket
            )
            if unchanged:
                raise InvalidInput(
                    "NO_CHANGES",
                    "The supplied values match the current receipt version; nothing to correct.",
                    "receipt_id",
                )

            row = PlantReceipt(
                receipt_id=current.receipt_id,
                receipt_version=current.receipt_version + 1,
                status="CORRECTED",
                supersedes_version=current.receipt_version,
                void_reason=None,
                pickup_id=current.pickup_id,
                request_id=current.request_id,
                request_version=current.request_version,
                arrived_at=new_arrived,
                birds_delivered=delivered,
                doa_count=pickup.birds_loaded - delivered,
                live_weight_lb=weight,
                scale_ticket_number=ticket,
                recorded_at=self._stamp(),
            )
            self.config.plant_receipts[f"{row.receipt_id}#{row.receipt_version}"] = row
            return self._receipt_payload(row)
        except InvalidInput as exc:
            return _refusal(exc)

    @tool
    def void_plant_receipt(self, receipt_id: str, void_reason: str) -> Payload:
        """Retire a local plant receipt while no live delivery confirmation exists.

        Creates a terminal VOID receipt version naming supersedes_version and retaining every
        other value, which frees the pickup for correction or a fresh receipt.

        Args:
            receipt_id: Plant receipt identifier from get_transport_status.
            void_reason: Reason the receipt evidence is retired; non-empty.

        Returns:
            The new VOID receipt version with void_reason and recorded_at.
        """
        try:
            receipt_key = _as_text(receipt_id, "receipt_id")
            reason = _as_text(void_reason, "void_reason")
            current = self._current_receipt(receipt_key)
            if current is None:
                if self._receipt_versions(receipt_key):
                    raise InvalidInput(
                        "RECEIPT_VOIDED",
                        f"Plant receipt {receipt_key} already has a VOID current version.",
                        "receipt_id",
                    )
                raise InvalidInput(
                    "UNKNOWN_PLANT_RECEIPT",
                    f"Plant receipt {receipt_key} does not exist.",
                    "receipt_id",
                )
            self._require_no_live_confirmation(current.request_id, current.request_version, "receipt_id")

            row = PlantReceipt(
                receipt_id=current.receipt_id,
                receipt_version=current.receipt_version + 1,
                status="VOID",
                supersedes_version=current.receipt_version,
                void_reason=reason,
                pickup_id=current.pickup_id,
                request_id=current.request_id,
                request_version=current.request_version,
                arrived_at=current.arrived_at,
                birds_delivered=current.birds_delivered,
                doa_count=current.doa_count,
                live_weight_lb=current.live_weight_lb,
                scale_ticket_number=current.scale_ticket_number,
                recorded_at=self._stamp(),
            )
            self.config.plant_receipts[f"{row.receipt_id}#{row.receipt_version}"] = row
            return self._receipt_payload(row)
        except InvalidInput as exc:
            return _refusal(exc)

    @tool
    def export_delivery_confirmation(
        self,
        mode: Literal["NEW", "CORRECT", "VOID", "REPLACE"],
        confirmation_id: Optional[str] = None,
        pickup_id: Optional[str] = None,
        receipt_id: Optional[str] = None,
        replaces_confirmation_id: Optional[str] = None,
        void_reason: Optional[str] = None,
        birds_loaded: Optional[int] = None,
        birds_delivered: Optional[int] = None,
        live_weight_lb: Optional[float] = None,
        scale_ticket_number: Optional[str] = None,
        trailer_id: Optional[str] = None,
        seal_number: Optional[str] = None,
    ) -> Payload:
        """Emit, correct, void or replace the delivery_confirmation wire sent to Broadkill Processing.

        NEW emits the first DELIVERED version for a confirmation_id from the current pickup and
        its current plant receipt. CORRECT emits a CORRECTED version naming supersedes_version
        while preserving catch_date and arrived_at. VOID emits a terminal VOID version with
        void_reason. REPLACE emits a new confirmation_id (version 1, DELIVERED) whose
        replaces_confirmation_id names a confirmation whose current version is VOID, for a wrong
        plant, flock or arrival instant discovered after an earlier replacement. Only a live
        non-VOID confirmation blocks NEW or REPLACE, so repeated VOID-then-new-identifier cycles
        stay possible. Counts, weights, scale ticket, trailer, seal and times come from custody
        evidence; the release projection is never used as live weight. doa_count is always
        birds_loaded minus birds_delivered. Count and weight overrides are accepted only with
        mode CORRECT and must be finite.

        Args:
            mode: NEW, CORRECT, VOID or REPLACE.
            confirmation_id: Existing identifier for CORRECT or VOID; optional new identifier for NEW or REPLACE (generated when omitted).
            pickup_id: Current non-VOID pickup identifier; required for NEW and REPLACE.
            receipt_id: Current non-VOID plant receipt identifier belonging to pickup_id; required for NEW and REPLACE.
            replaces_confirmation_id: Confirmation identifier whose current version is VOID; required for REPLACE.
            void_reason: Reason for a VOID version; required for VOID and null otherwise.
            birds_loaded: CORRECT override for the loaded head count.
            birds_delivered: CORRECT override for the delivered head count (0 to birds_loaded).
            live_weight_lb: CORRECT override for the certified-scale live weight in decimal lb; positive.
            scale_ticket_number: CORRECT override for the plant scale ticket number.
            trailer_id: CORRECT override for the trailer identifier.
            seal_number: CORRECT override for the seal number.

        Returns:
            The exact flat delivery_confirmation wire object (21 keys, no local fields) that
            Broadkill Processing receives, including confirmation_version and issued_at.
        """
        try:
            if mode not in ("NEW", "CORRECT", "VOID", "REPLACE"):
                raise InvalidInput("INVALID_MODE", "mode must be NEW, CORRECT, VOID or REPLACE.", "mode")

            # Validate every supplied numeric override before any branch uses or ignores it,
            # so a non-finite or mistyped value is refused rather than silently dropped.
            checked_loaded = None if birds_loaded is None else _as_int(birds_loaded, "birds_loaded")
            checked_delivered = None if birds_delivered is None else _as_int(birds_delivered, "birds_delivered")
            checked_weight = None if live_weight_lb is None else _as_number(live_weight_lb, "live_weight_lb")
            if mode in ("NEW", "REPLACE", "VOID"):
                for label, supplied in (
                    ("birds_loaded", checked_loaded),
                    ("birds_delivered", checked_delivered),
                    ("live_weight_lb", checked_weight),
                    ("scale_ticket_number", scale_ticket_number),
                    ("trailer_id", trailer_id),
                    ("seal_number", seal_number),
                ):
                    if supplied is not None:
                        raise InvalidInput(
                            "OVERRIDE_NOT_ALLOWED",
                            f"{label} is only accepted with mode CORRECT; {mode} reads custody evidence unchanged.",
                            label,
                        )

            if mode in ("NEW", "REPLACE"):
                pickup, receipt = self._load_pickup_and_receipt(pickup_id, receipt_id)
                request = self._require_request_version(pickup.request_id, pickup.request_version)
                self._require_no_live_confirmation(pickup.request_id, pickup.request_version, "pickup_id")
                if mode == "NEW":
                    # Retired (VOID) chains never block a fresh confirmation; a live one already
                    # tripped _require_no_live_confirmation above.
                    replaces: Optional[str] = None
                    reason: Optional[str] = None
                    if void_reason is not None:
                        raise InvalidInput(
                            "VOID_REASON_NOT_ALLOWED",
                            "void_reason is only accepted with mode VOID.",
                            "void_reason",
                        )
                    if replaces_confirmation_id is not None:
                        raise InvalidInput(
                            "REPLACEMENT_NOT_ALLOWED",
                            "replaces_confirmation_id is only accepted with mode REPLACE.",
                            "replaces_confirmation_id",
                        )
                else:
                    target_id = _as_text(replaces_confirmation_id, "replaces_confirmation_id")
                    target_rows = self._confirmation_versions(target_id)
                    if not target_rows:
                        raise InvalidInput(
                            "UNKNOWN_CONFIRMATION",
                            f"Confirmation {target_id} does not exist.",
                            "replaces_confirmation_id",
                        )
                    if target_rows[-1].status != "VOID":
                        raise InvalidInput(
                            "REPLACEMENT_NOT_VOIDED",
                            f"Confirmation {target_id} current version {target_rows[-1].confirmation_version} is "
                            f"{target_rows[-1].status}; VOID it before issuing a replacement.",
                            "replaces_confirmation_id",
                        )
                    for existing_id, live in self._chains_for_request(
                        pickup.request_id, pickup.request_version
                    ):
                        if live is None or existing_id == target_id:
                            continue
                        raise InvalidInput(
                            "CONFIRMATION_REPLACEMENT_REQUIRED",
                            f"Request {pickup.request_id} version {pickup.request_version} already carries delivery "
                            f"confirmation {existing_id} version {live.confirmation_version} ({live.status}); correct "
                            "or void it before issuing a replacement.",
                            "pickup_id",
                        )
                    replaces = target_id
                    reason = None

                new_id, new_seq = self._reserve_confirmation_id(confirmation_id)
                loaded = pickup.birds_loaded
                delivered = receipt.birds_delivered
                weight = receipt.live_weight_lb
                ticket = receipt.scale_ticket_number
                if delivered < 0 or delivered > loaded:
                    raise InvalidInput(
                        "DOA_ARITHMETIC_VIOLATION",
                        f"birds_delivered {delivered} must be between 0 and birds_loaded {loaded}.",
                        "receipt_id",
                    )
                row = DeliveryConfirmation(
                    confirmation_id=new_id,
                    confirmation_version=1,
                    status="DELIVERED",
                    supersedes_version=None,
                    replaces_confirmation_id=replaces,
                    void_reason=reason,
                    request_id=request.request_id,
                    request_version=request.request_version,
                    flock_id=request.flock_id,
                    grower_id=request.grower_id,
                    plant_establishment=request.plant_establishment,
                    catch_date=pickup.catch_date,
                    birds_loaded=loaded,
                    birds_delivered=delivered,
                    doa_count=loaded - delivered,
                    live_weight_lb=weight,
                    scale_ticket_number=ticket,
                    trailer_id=pickup.trailer_id,
                    seal_number=pickup.seal_number,
                    arrived_at=receipt.arrived_at,
                    issued_at=self._stamp(),
                )
                self.config.confirmation_seq = new_seq
                self.config.delivery_confirmations[f"{new_id}#1"] = row
                return self._confirmation_payload(row)

            if mode == "CORRECT":
                cid = _as_text(confirmation_id, "confirmation_id")
                rows = self._confirmation_versions(cid)
                if not rows:
                    raise InvalidInput(
                        "UNKNOWN_CONFIRMATION",
                        f"Confirmation {cid} does not exist.",
                        "confirmation_id",
                    )
                current = self._current_confirmation(cid)
                if current is None:
                    raise InvalidInput(
                        "CONFIRMATION_VOIDED",
                        f"Confirmation {cid} current version {rows[-1].confirmation_version} is VOID; a voided chain "
                        "cannot be corrected, use mode REPLACE with a new confirmation_id.",
                        "confirmation_id",
                    )
                loaded = current.birds_loaded if birds_loaded is None else _as_int(birds_loaded, "birds_loaded")
                delivered = (
                    current.birds_delivered
                    if birds_delivered is None
                    else _as_int(birds_delivered, "birds_delivered")
                )
                weight = (
                    current.live_weight_lb if live_weight_lb is None else _as_number(live_weight_lb, "live_weight_lb")
                )
                ticket = (
                    current.scale_ticket_number
                    if scale_ticket_number is None
                    else _as_text(scale_ticket_number, "scale_ticket_number")
                )
                trailer_key = current.trailer_id if trailer_id is None else _as_text(trailer_id, "trailer_id")
                seal = current.seal_number if seal_number is None else _as_text(seal_number, "seal_number")

                if loaded <= 0:
                    raise InvalidInput(
                        "INVALID_BIRD_COUNT",
                        "birds_loaded must be a positive head count.",
                        "birds_loaded",
                    )
                if delivered < 0 or delivered > loaded:
                    raise InvalidInput(
                        "DOA_ARITHMETIC_VIOLATION",
                        f"birds_delivered {delivered} must be between 0 and birds_loaded {loaded}.",
                        "birds_delivered",
                    )
                if weight <= 0:
                    raise InvalidInput(
                        "INVALID_WEIGHT",
                        "live_weight_lb must be a positive decimal pound value.",
                        "live_weight_lb",
                    )
                unchanged = (
                    current.birds_loaded == loaded
                    and current.birds_delivered == delivered
                    and current.live_weight_lb == weight
                    and current.scale_ticket_number == ticket
                    and current.trailer_id == trailer_key
                    and current.seal_number == seal
                )
                if unchanged:
                    raise InvalidInput(
                        "NO_CHANGES",
                        "At least one of birds_loaded, birds_delivered, live_weight_lb, scale_ticket_number, "
                        "trailer_id or seal_number must change.",
                        "confirmation_id",
                    )
                row = DeliveryConfirmation(
                    confirmation_id=current.confirmation_id,
                    confirmation_version=current.confirmation_version + 1,
                    status="CORRECTED",
                    supersedes_version=current.confirmation_version,
                    replaces_confirmation_id=None,
                    void_reason=None,
                    request_id=current.request_id,
                    request_version=current.request_version,
                    flock_id=current.flock_id,
                    grower_id=current.grower_id,
                    plant_establishment=current.plant_establishment,
                    catch_date=current.catch_date,
                    birds_loaded=loaded,
                    birds_delivered=delivered,
                    doa_count=loaded - delivered,
                    live_weight_lb=weight,
                    scale_ticket_number=ticket,
                    trailer_id=trailer_key,
                    seal_number=seal,
                    arrived_at=current.arrived_at,
                    issued_at=self._stamp(),
                )
                self.config.delivery_confirmations[f"{row.confirmation_id}#{row.confirmation_version}"] = row
                return self._confirmation_payload(row)

            # mode == "VOID"
            cid = _as_text(confirmation_id, "confirmation_id")
            reason = _as_text(void_reason, "void_reason")
            rows = self._confirmation_versions(cid)
            if not rows:
                raise InvalidInput("UNKNOWN_CONFIRMATION", f"Confirmation {cid} does not exist.", "confirmation_id")
            current = self._current_confirmation(cid)
            if current is None:
                raise InvalidInput(
                    "CONFIRMATION_VOIDED",
                    f"Confirmation {cid} current version {rows[-1].confirmation_version} is already VOID.",
                    "confirmation_id",
                )
            row = DeliveryConfirmation(
                confirmation_id=current.confirmation_id,
                confirmation_version=current.confirmation_version + 1,
                status="VOID",
                supersedes_version=current.confirmation_version,
                replaces_confirmation_id=None,
                void_reason=reason,
                request_id=current.request_id,
                request_version=current.request_version,
                flock_id=current.flock_id,
                grower_id=current.grower_id,
                plant_establishment=current.plant_establishment,
                catch_date=current.catch_date,
                birds_loaded=current.birds_loaded,
                birds_delivered=current.birds_delivered,
                doa_count=current.doa_count,
                live_weight_lb=current.live_weight_lb,
                scale_ticket_number=current.scale_ticket_number,
                trailer_id=current.trailer_id,
                seal_number=current.seal_number,
                arrived_at=current.arrived_at,
                issued_at=self._stamp(),
            )
            self.config.delivery_confirmations[f"{row.confirmation_id}#{row.confirmation_version}"] = row
            return self._confirmation_payload(row)
        except InvalidInput as exc:
            return _refusal(exc)

    def _reserve_confirmation_id(self, confirmation_id: Optional[str]) -> Tuple[str, int]:
        """Return a usable confirmation identifier and the counter value to store with it."""
        taken = {c.confirmation_id for c in self.config.delivery_confirmations.values()}
        if confirmation_id is not None:
            supplied = _as_text(confirmation_id, "confirmation_id")
            if supplied in taken:
                raise InvalidInput(
                    "CONFIRMATION_ID_EXISTS",
                    f"Confirmation {supplied} already exists; a replacement needs a new confirmation_id.",
                    "confirmation_id",
                )
            return supplied, self.config.confirmation_seq
        return _next_free_id("DC", self.config.confirmation_seq, taken)

    @tool
    def list_delivery_confirmations(
        self,
        confirmation_id: Optional[str] = None,
        request_id: Optional[str] = None,
        flock_id: Optional[str] = None,
        status: Optional[Literal["DELIVERED", "CORRECTED", "VOID"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> Payload:
        """List delivery confirmation versions with every wire value, chain links and current flag.

        Read-only. Rows are ordered by confirmation_id then confirmation_version. current is true
        only for the highest version of a chain whose status is not VOID, so a VOID chain has no
        current version and needs a replacement confirmation_id.

        Args:
            confirmation_id: Restrict to one confirmation identifier.
            request_id: Restrict to one authorizing request identifier.
            flock_id: Restrict to one flock identifier.
            status: Restrict to DELIVERED, CORRECTED or VOID versions.
            current_only: When true, return only current rows.
            limit: Maximum rows to return; must be greater than zero. Defaults to 50.
            offset: Row offset for pagination; must be non-negative. Defaults to 0.

        Returns:
            confirmations (ordered rows with a current flag), total matching rows before
            pagination, limit and offset.
        """
        try:
            page_limit = _as_int(limit, "limit")
            page_offset = _as_int(offset, "offset")
            if page_limit <= 0 or page_offset < 0:
                raise InvalidInput(
                    "INVALID_PAGE",
                    "limit must be greater than zero and offset must be non-negative.",
                    "limit",
                )
            if status is not None and status not in ("DELIVERED", "CORRECTED", "VOID"):
                raise InvalidInput(
                    "INVALID_STATUS",
                    "status must be DELIVERED, CORRECTED or VOID.",
                    "status",
                )
            rows = sorted(
                self.config.delivery_confirmations.values(),
                key=lambda c: (c.confirmation_id, c.confirmation_version),
            )
            filtered: List[Record] = []
            for row in rows:
                if confirmation_id and row.confirmation_id != confirmation_id:
                    continue
                if request_id and row.request_id != request_id:
                    continue
                if flock_id and row.flock_id != flock_id:
                    continue
                if status and row.status != status:
                    continue
                live = self._current_confirmation(row.confirmation_id)
                is_current = live is not None and live.confirmation_version == row.confirmation_version
                if current_only and not is_current:
                    continue
                payload = self._confirmation_payload(row)
                payload["current"] = is_current
                filtered.append(payload)
            page = filtered[page_offset : page_offset + page_limit]
            return {
                "confirmations": page,
                "total": len(filtered),
                "limit": page_limit,
                "offset": page_offset,
            }
        except InvalidInput as exc:
            return _refusal(exc)

    @tool
    def list_reference_data(self) -> Payload:
        """Show the carrier fleet and the shared reference rows used by dispatch validation.

        Read-only. Inactive trailers, crews, drivers and trucks and expired CDLs stay visible so
        the dispatcher can see why an assignment is refused. Imported wire identifiers never add
        reference rows.

        Returns:
            trailers, crews, drivers, trucks and reference_records (grower, houses, flock, complex,
            establishment, trailer type), each ordered by identifier.
        """
        return {
            "trailers": [row.model_dump() for _, row in sorted(self.config.trailers.items())],
            "crews": [row.model_dump() for _, row in sorted(self.config.crews.items())],
            "drivers": [row.model_dump() for _, row in sorted(self.config.drivers.items())],
            "trucks": [row.model_dump() for _, row in sorted(self.config.trucks.items())],
            "reference_records": [
                row.model_dump()
                for _, row in sorted(
                    self.config.reference_records.items(),
                    key=lambda item: (item[1].catalog, item[1].ref_id),
                )
            ],
        }


DATABASE_SCHEMA = [
    Trailer,
    CatchingCrew,
    Driver,
    Truck,
    ReferenceRecord,
    LiveHaulRequest,
    DispatchAssignment,
    PickupCustody,
    PlantReceipt,
    DeliveryConfirmation,
    LiveHaulDatabase,
]

TOOL_CLASS = DelmarvaLiveHaul
