"""VehicleYard - the Alder Commons car-sharing cooperative's yard console."""

import math
from datetime import datetime
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

PROPULSION_TYPES: List[str] = ["electric", "combustion", "hybrid", "plug-in_hybrid"]
AVAILABILITY_STATUSES: List[str] = ["available", "on_hold", "in_service", "away_from_yard", "in_use"]
YARD_STATUSES: List[str] = ["available", "in_service", "away_from_yard"]
REFUSAL_REASON_CODES: List[str] = [
    "fleet_number_mismatch",
    "vehicle_on_hold",
    "vehicle_in_use",
    "vehicle_unavailable",
    "vehicle_offline",
    "lock_unresponsive",
    "range_below_minimum",
    "door_or_lid_open",
]
COMMAND_TYPES: List[str] = [
    "lock",
    "unlock",
    "flash_lights",
    "climate_on",
    "climate_off",
    "set_climate_temperature",
]
HOLD_REASON_CATEGORIES: List[str] = [
    "mechanical_fault",
    "tire_damage",
    "body_damage",
    "charging_fault",
    "cleanliness",
    "safety_recall",
]
RELEASE_STATES: List[str] = ["open", "closed", "refused", "voided"]
MINIMUM_RELEASE_RANGE_MILES: int = 30
CLIMATE_MIN_C: float = 15.0
CLIMATE_MAX_C: float = 28.0
HOME_YARD_ID = "alder-commons-yard"
OVERFLOW_YARD_ID = "tideflats-overflow-lot"
OPENING_TIME = "2026-07-24T16:00:00-07:00"

PropulsionType = Literal["electric", "combustion", "hybrid", "plug-in_hybrid"]
AvailabilityStatus = Literal["available", "on_hold", "in_service", "away_from_yard", "in_use"]
YardStatus = Literal["available", "in_service", "away_from_yard"]
LockState = Literal["locked", "unlocked"]
TelemetryState = Literal["online", "asleep", "offline"]
RangeBasis = Literal["vehicle_reported_estimated", "derived_from_percent"]
RefusalReasonCode = Literal[
    "fleet_number_mismatch",
    "vehicle_on_hold",
    "vehicle_in_use",
    "vehicle_unavailable",
    "vehicle_offline",
    "lock_unresponsive",
    "range_below_minimum",
    "door_or_lid_open",
]
CommandType = Literal[
    "lock",
    "unlock",
    "flash_lights",
    "climate_on",
    "climate_off",
    "set_climate_temperature",
]
HoldReasonCategory = Literal[
    "mechanical_fault",
    "tire_damage",
    "body_damage",
    "charging_fault",
    "cleanliness",
    "safety_recall",
]
ReleaseState = Literal["open", "closed", "refused", "voided"]


def _error(code: str, message: str, field: str) -> dict:
    """Build the yard's native refusal envelope."""
    return {"error": {"code": code, "message": message, "field": field}}


def _is_text(value) -> bool:
    return isinstance(value, str)


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _normalize_local_date(value: str) -> Optional[str]:
    """Return the exact YYYY-MM-DD text when it is a real calendar date."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None
    if parsed.isoformat() != value:
        return None
    return parsed.isoformat()


def _sequence_of(identifier: str) -> int:
    """Numeric suffix of a yard-minted identifier, used only for ordering."""
    if not isinstance(identifier, str) or "-" not in identifier:
        return 0
    tail = identifier.rsplit("-", 1)[-1]
    return int(tail) if tail.isdigit() else 0


class Openings(BaseModel):
    """Lid signals this yard's telemetry exposes."""

    frunk: bool
    trunk: bool


class Yard(BaseModel):
    """Pickup location reference data."""

    yard_id: str
    name: str
    address: str
    timezone: str


class Vehicle(BaseModel):
    """The yard's live record for one cooperative car, keyed by fleet number."""

    fleet_number: str
    display_name: str
    make: str
    model: str
    year: int
    plate: str
    propulsion_type: PropulsionType
    home_yard_id: str
    current_yard_id: str
    yard_status: YardStatus
    availability_status: AvailabilityStatus
    lock_state: LockState
    telemetry_state: TelemetryState
    battery_percent: int = Field(ge=0, le=100)
    rated_range_miles: float = Field(ge=0)
    estimated_range_miles: float = Field(ge=0)
    range_basis: RangeBasis
    climate_on: bool
    climate_setpoint_c: Optional[float] = None
    openings: Openings
    last_reported: str
    open_release_id: Optional[str] = None
    active_hold_reference: Optional[str] = None


class PickupInspection(BaseModel):
    """One authoritative pre-release check of the vehicle in the bay."""

    inspection_id: str
    booking_reference: str
    booked_fleet_number: str
    fleet_number: str
    inspected_at: str
    observed_lock_state: LockState
    observed_telemetry_state: TelemetryState
    observed_battery_percent: int = Field(ge=0, le=100)
    observed_estimated_range_miles: float = Field(ge=0)
    observed_range_basis: RangeBasis
    observed_openings: Openings
    observed_availability_status: AvailabilityStatus
    observed_active_hold_reference: Optional[str] = None
    observed_open_release_id: Optional[str] = None
    minimum_release_range_miles: int
    result: Literal["passed", "failed"]
    failure_reason_codes: List[str] = Field(default_factory=list)
    status: Literal["current", "superseded"] = "current"
    superseded_by_inspection_id: Optional[str] = None


class LockOperation(BaseModel):
    """The lock attempt carried on a release or refusal record."""

    command_id: Optional[str] = None
    command_type: Literal["lock", "unlock", "none"]
    result: Literal["accepted", "rejected", "not_attempted"]
    reason: str
    observed_lock_state: LockState


class ReleaseRecord(BaseModel):
    """Append-only release or refusal outcome BookingBoard reads back."""

    release_id: str
    booking_reference: str
    fleet_number: str
    inspection_id: str
    result: Literal["released", "refused"]
    state: ReleaseState
    recorded_at: str
    lock_operation: LockOperation
    range_at_release_miles: float = Field(ge=0)
    refusal_reason_code: Optional[RefusalReasonCode] = None
    note: Optional[str] = None
    closed_at: Optional[str] = None
    lock_state_at_close: Optional[LockState] = None
    voided_at: Optional[str] = None
    void_reason: Optional[str] = None


class CommandParameters(BaseModel):
    """Arguments actually sent with a vehicle command."""

    setpoint_c: Optional[float] = None


class ObservedState(BaseModel):
    """Vehicle state observed immediately after a command attempt."""

    lock_state: LockState
    climate_on: bool
    climate_setpoint_c: Optional[float] = None
    telemetry_state: TelemetryState


class VehicleCommand(BaseModel):
    """One operator-initiated vehicle function call."""

    command_id: str
    fleet_number: str
    command_type: CommandType
    parameters: CommandParameters
    requested_at: str
    result: Literal["accepted", "rejected"]
    reason: str
    observed_state: ObservedState


class MaintenanceHold(BaseModel):
    """ServiceBay's hold as it reaches the yard."""

    hold_reference: str
    fleet_number: str
    reason_category: HoldReasonCategory
    note: Optional[str] = None
    recorded_at: str
    cleared_at: Optional[str] = None
    cleared_reason: Optional[str] = None
    status: Literal["active", "cleared"]


def _opening_yards() -> Dict[str, Yard]:
    rows = [
        Yard(
            yard_id=HOME_YARD_ID,
            name="Alder Commons Yard",
            address="1200 Alder Commons Way, Tacoma, WA 98402",
            timezone="America/Los_Angeles",
        ),
        Yard(
            yard_id=OVERFLOW_YARD_ID,
            name="Tideflats Overflow Lot",
            address="3502 Marine View Drive, Tacoma, WA 98422",
            timezone="America/Los_Angeles",
        ),
    ]
    return {row.yard_id: row for row in rows}


def _opening_vehicles() -> Dict[str, Vehicle]:
    rows = [
        Vehicle(
            fleet_number="AC-01",
            display_name="Alder Bolt",
            make="Chevrolet",
            model="Bolt EUV",
            year=2023,
            plate="BXR4401",
            propulsion_type="electric",
            home_yard_id=HOME_YARD_ID,
            current_yard_id=HOME_YARD_ID,
            yard_status="available",
            availability_status="available",
            lock_state="locked",
            telemetry_state="online",
            battery_percent=82,
            rated_range_miles=247.0,
            estimated_range_miles=168.4,
            range_basis="vehicle_reported_estimated",
            climate_on=False,
            climate_setpoint_c=None,
            openings=Openings(frunk=False, trunk=False),
            last_reported="2026-07-24T15:58:00-07:00",
            open_release_id=None,
            active_hold_reference=None,
        ),
        Vehicle(
            fleet_number="AC-02",
            display_name="Alder Leaf",
            make="Nissan",
            model="Leaf SV",
            year=2022,
            plate="BXR4402",
            propulsion_type="electric",
            home_yard_id=HOME_YARD_ID,
            current_yard_id=HOME_YARD_ID,
            yard_status="available",
            availability_status="available",
            lock_state="locked",
            telemetry_state="online",
            battery_percent=61,
            rated_range_miles=226.0,
            estimated_range_miles=137.9,
            range_basis="derived_from_percent",
            climate_on=False,
            climate_setpoint_c=None,
            openings=Openings(frunk=False, trunk=False),
            last_reported="2026-07-24T15:55:00-07:00",
            open_release_id=None,
            active_hold_reference=None,
        ),
        Vehicle(
            fleet_number="AC-03",
            display_name="Alder Niro",
            make="Kia",
            model="Niro",
            year=2021,
            plate="BXR4403",
            propulsion_type="hybrid",
            home_yard_id=HOME_YARD_ID,
            current_yard_id=HOME_YARD_ID,
            yard_status="available",
            availability_status="available",
            lock_state="locked",
            telemetry_state="online",
            battery_percent=12,
            rated_range_miles=178.0,
            estimated_range_miles=22.3,
            range_basis="vehicle_reported_estimated",
            climate_on=False,
            climate_setpoint_c=None,
            openings=Openings(frunk=False, trunk=False),
            last_reported="2026-07-24T15:52:00-07:00",
            open_release_id=None,
            active_hold_reference=None,
        ),
        Vehicle(
            fleet_number="AC-04",
            display_name="Alder Ioniq",
            make="Hyundai",
            model="Ioniq 5",
            year=2023,
            plate="BXR4417",
            propulsion_type="electric",
            home_yard_id=HOME_YARD_ID,
            current_yard_id=HOME_YARD_ID,
            yard_status="available",
            availability_status="on_hold",
            lock_state="locked",
            telemetry_state="online",
            battery_percent=69,
            rated_range_miles=256.0,
            estimated_range_miles=141.0,
            range_basis="vehicle_reported_estimated",
            climate_on=False,
            climate_setpoint_c=None,
            openings=Openings(frunk=False, trunk=False),
            last_reported="2026-07-24T15:57:00-07:00",
            open_release_id=None,
            active_hold_reference="SB-H-2026-0718",
        ),
        Vehicle(
            fleet_number="AC-05",
            display_name="Alder Escape",
            make="Ford",
            model="Escape",
            year=2022,
            plate="BXR4405",
            propulsion_type="combustion",
            home_yard_id=HOME_YARD_ID,
            current_yard_id=OVERFLOW_YARD_ID,
            yard_status="away_from_yard",
            availability_status="away_from_yard",
            lock_state="locked",
            telemetry_state="offline",
            battery_percent=88,
            rated_range_miles=237.5,
            estimated_range_miles=209.0,
            range_basis="derived_from_percent",
            climate_on=False,
            climate_setpoint_c=None,
            openings=Openings(frunk=False, trunk=False),
            last_reported="2026-07-24T15:30:00-07:00",
            open_release_id=None,
            active_hold_reference=None,
        ),
        Vehicle(
            fleet_number="AC-06",
            display_name="Alder Equinox",
            make="Chevrolet",
            model="Equinox EV",
            year=2024,
            plate="BXR4406",
            propulsion_type="electric",
            home_yard_id=HOME_YARD_ID,
            current_yard_id=HOME_YARD_ID,
            yard_status="available",
            availability_status="available",
            lock_state="locked",
            telemetry_state="online",
            battery_percent=74,
            rated_range_miles=285.0,
            estimated_range_miles=205.5,
            range_basis="vehicle_reported_estimated",
            climate_on=False,
            climate_setpoint_c=None,
            openings=Openings(frunk=False, trunk=True),
            last_reported="2026-07-24T15:50:00-07:00",
            open_release_id=None,
            active_hold_reference=None,
        ),
    ]
    return {row.fleet_number: row for row in rows}


def _opening_holds() -> Dict[str, MaintenanceHold]:
    hold = MaintenanceHold(
        hold_reference="SB-H-2026-0718",
        fleet_number="AC-04",
        reason_category="mechanical_fault",
        note="Brake pedal feel reported soft; do not release",
        recorded_at="2026-07-24T14:20:00-07:00",
        cleared_at=None,
        cleared_reason=None,
        status="active",
    )
    return {hold.hold_reference: hold}


AUTHORING_POLICY = {
    "seed": ["/vehicles", "/holds", "/yards"],
    "advance": ["/vehicles", "/holds"],
    "protected": [
        "/vehicles/*/fleet_number",
        "/vehicles/*/display_name",
        "/vehicles/*/make",
        "/vehicles/*/model",
        "/vehicles/*/year",
        "/vehicles/*/plate",
        "/vehicles/*/propulsion_type",
        "/vehicles/*/home_yard_id",
        "/holds/*/hold_reference",
        "/holds/*/fleet_number",
        "/holds/*/recorded_at",
        "/inspections",
        "/releases",
        "/commands",
    ],
    "collections": {
        "/vehicles": {"key": "fleet_number"},
        "/holds": {"key": "hold_reference"},
        "/yards": {"key": "yard_id"},
        "/inspections": {
            "key": "inspection_id",
            "counter": "/inspection_seq",
            "counter_prefix": "INS-",
            "counter_base": 10,
            "counter_offset": 0,
        },
        "/releases": {
            "key": "release_id",
            "counter": "/release_seq",
            "counter_prefix": "REL-",
            "counter_base": 10,
            "counter_offset": 0,
        },
        "/commands": {
            "key": "command_id",
            "counter": "/command_seq",
            "counter_prefix": "CMD-",
            "counter_base": 10,
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance writes to VehicleYard state."""
    vehicles = after.get("vehicles") or {}
    yards = after.get("yards") or {}
    holds = after.get("holds") or {}
    inspections = after.get("inspections") or {}
    releases = after.get("releases") or {}
    commands = after.get("commands") or {}
    yard_ids = sorted(yards)
    fleet_ids = sorted(vehicles)

    for fleet_number in fleet_ids:
        vehicle = vehicles[fleet_number]
        if vehicle.get("fleet_number") != fleet_number:
            raise ValueError(
                f"vehicles[{fleet_number}].fleet_number must be {fleet_number!r}, "
                f"got {vehicle.get('fleet_number')!r}"
            )
        home = vehicle.get("home_yard_id")
        if home not in yards:
            raise ValueError(
                f"vehicles[{fleet_number}].home_yard_id must be one of {yard_ids}, got {home!r}"
            )
        current = vehicle.get("current_yard_id")
        if current not in yards:
            raise ValueError(
                f"vehicles[{fleet_number}].current_yard_id must be one of {yard_ids}, got {current!r}"
            )
        if vehicle.get("yard_status") == "away_from_yard":
            if current == home:
                raise ValueError(
                    f"vehicles[{fleet_number}].current_yard_id must not be the home yard {home!r} "
                    f"while yard_status is away_from_yard"
                )
        elif current != home:
            raise ValueError(
                f"vehicles[{fleet_number}].current_yard_id must be home_yard_id {home!r} unless "
                f"yard_status is away_from_yard, got {current!r}"
            )
        hold_reference = vehicle.get("active_hold_reference")
        if hold_reference:
            hold = holds.get(hold_reference)
            if hold is None or hold.get("status") != "active" or hold.get("fleet_number") != fleet_number:
                raise ValueError(
                    f"vehicles[{fleet_number}].active_hold_reference must name an active hold recorded "
                    f"against {fleet_number}, got {hold_reference!r}"
                )
        release_id = vehicle.get("open_release_id")
        if release_id:
            release = releases.get(release_id)
            if release is None or release.get("state") != "open" or release.get("fleet_number") != fleet_number:
                raise ValueError(
                    f"vehicles[{fleet_number}].open_release_id must name an open release for "
                    f"{fleet_number}, got {release_id!r}"
                )

    for hold_reference in sorted(holds):
        hold = holds[hold_reference]
        if hold.get("hold_reference") != hold_reference:
            raise ValueError(
                f"holds[{hold_reference}].hold_reference must be {hold_reference!r}, "
                f"got {hold.get('hold_reference')!r}"
            )
        if hold.get("fleet_number") not in vehicles:
            raise ValueError(
                f"holds[{hold_reference}].fleet_number must be one of {fleet_ids}, "
                f"got {hold.get('fleet_number')!r}"
            )
        if hold.get("status") == "cleared" and not hold.get("cleared_at"):
            raise ValueError(
                f"holds[{hold_reference}].cleared_at must be a timestamp when status is 'cleared'"
            )
        if hold.get("status") == "active" and hold.get("cleared_at"):
            raise ValueError(
                f"holds[{hold_reference}].cleared_at must be null while status is 'active'"
            )

    for inspection_id in sorted(inspections):
        inspection = inspections[inspection_id]
        for field_name in ("fleet_number", "booked_fleet_number"):
            if inspection.get(field_name) not in vehicles:
                raise ValueError(
                    f"inspections[{inspection_id}].{field_name} must be one of {fleet_ids}, "
                    f"got {inspection.get(field_name)!r}"
                )

    for release_id in sorted(releases):
        release = releases[release_id]
        if release.get("fleet_number") not in vehicles:
            raise ValueError(
                f"releases[{release_id}].fleet_number must be one of {fleet_ids}, "
                f"got {release.get('fleet_number')!r}"
            )
        if release.get("inspection_id") not in inspections:
            raise ValueError(
                f"releases[{release_id}].inspection_id must be an existing inspection, "
                f"got {release.get('inspection_id')!r}"
            )

    for command_id in sorted(commands):
        command = commands[command_id]
        if command.get("fleet_number") not in vehicles:
            raise ValueError(
                f"commands[{command_id}].fleet_number must be one of {fleet_ids}, "
                f"got {command.get('fleet_number')!r}"
            )

    for fleet_number, old in sorted((before.get("vehicles") or {}).items()):
        new = vehicles.get(fleet_number)
        if new is None:
            raise ValueError(f"vehicles[{fleet_number}] may not be removed")
        for field_name in (
            "fleet_number",
            "display_name",
            "make",
            "model",
            "year",
            "plate",
            "propulsion_type",
            "home_yard_id",
        ):
            if old.get(field_name) != new.get(field_name):
                raise ValueError(
                    f"vehicles[{fleet_number}].{field_name} is immutable: expected "
                    f"{old.get(field_name)!r}, got {new.get(field_name)!r}"
                )

    for hold_reference, old in sorted((before.get("holds") or {}).items()):
        new = holds.get(hold_reference)
        if new is None:
            raise ValueError(f"holds[{hold_reference}] may not be removed")
        for field_name in ("hold_reference", "fleet_number", "reason_category", "recorded_at"):
            if old.get(field_name) != new.get(field_name):
                raise ValueError(
                    f"holds[{hold_reference}].{field_name} is immutable: expected "
                    f"{old.get(field_name)!r}, got {new.get(field_name)!r}"
                )
        if old.get("status") == "cleared" and new.get("status") != "cleared":
            raise ValueError(
                f"holds[{hold_reference}].status is already 'cleared' and cannot become "
                f"{new.get('status')!r}"
            )

    for name in ("inspections", "releases", "commands"):
        old_rows = before.get(name) or {}
        new_rows = after.get(name) or {}
        for key in sorted(old_rows):
            if new_rows.get(key) != old_rows[key]:
                raise ValueError(
                    f"{name}[{key}] is append-only history and may not be rewritten by {mode}"
                )


class VehicleYardState(BaseModel):
    """Complete VehicleYard state."""

    current_time: str = OPENING_TIME
    yards: Dict[str, Yard] = Field(default_factory=_opening_yards)
    vehicles: Dict[str, Vehicle] = Field(default_factory=_opening_vehicles)
    holds: Dict[str, MaintenanceHold] = Field(default_factory=_opening_holds)
    inspections: Dict[str, PickupInspection] = Field(default_factory=dict)
    releases: Dict[str, ReleaseRecord] = Field(default_factory=dict)
    commands: Dict[str, VehicleCommand] = Field(default_factory=dict)
    inspection_seq: int = 0
    release_seq: int = 0
    command_seq: int = 0


class VehicleYard:
    """The yard attendant's console for the Alder Commons fleet."""

    def __init__(self, config: dict):
        self.config = VehicleYardState(**config)

    # ------------------------------------------------------------- helpers
    def _availability(self, vehicle: Vehicle) -> str:
        if vehicle.active_hold_reference:
            return "on_hold"
        if vehicle.open_release_id:
            return "in_use"
        if vehicle.yard_status == "away_from_yard":
            return "away_from_yard"
        if vehicle.yard_status == "in_service":
            return "in_service"
        return "available"

    def _refresh_availability(self, vehicle: Vehicle) -> None:
        vehicle.availability_status = self._availability(vehicle)

    def _alloc_inspection_id(self) -> str:
        sequence = self.config.inspection_seq
        while True:
            sequence += 1
            candidate = f"INS-{sequence:04d}"
            if candidate not in self.config.inspections:
                break
        self.config.inspection_seq = sequence
        return candidate

    def _alloc_release_id(self) -> str:
        sequence = self.config.release_seq
        while True:
            sequence += 1
            candidate = f"REL-{sequence:04d}"
            if candidate not in self.config.releases:
                break
        self.config.release_seq = sequence
        return candidate

    def _alloc_command_id(self) -> str:
        sequence = self.config.command_seq
        while True:
            sequence += 1
            candidate = f"CMD-{sequence:04d}"
            if candidate not in self.config.commands:
                break
        self.config.command_seq = sequence
        return candidate

    def _wake(self, vehicle: Vehicle) -> Optional[str]:
        """Wake a sleeping vehicle once; return a rejection reason when unreachable."""
        if vehicle.telemetry_state == "offline":
            return "vehicle_offline"
        if vehicle.telemetry_state == "asleep":
            if vehicle.current_yard_id != vehicle.home_yard_id:
                return "could_not_wake_buses"
            vehicle.telemetry_state = "online"
        return None

    def _observed_state(self, vehicle: Vehicle) -> ObservedState:
        return ObservedState(
            lock_state=vehicle.lock_state,
            climate_on=vehicle.climate_on,
            climate_setpoint_c=vehicle.climate_setpoint_c,
            telemetry_state=vehicle.telemetry_state,
        )

    def _send_command(
        self,
        vehicle: Vehicle,
        command_type: str,
        parameters: Optional[CommandParameters] = None,
    ) -> VehicleCommand:
        now = self.config.current_time
        params = parameters if parameters is not None else CommandParameters()
        reason = self._wake(vehicle)
        accepted = reason is None
        if accepted:
            if command_type == "lock":
                vehicle.lock_state = "locked"
            elif command_type == "unlock":
                vehicle.lock_state = "unlocked"
            elif command_type == "climate_on":
                vehicle.climate_on = True
                vehicle.climate_setpoint_c = params.setpoint_c
            elif command_type == "climate_off":
                vehicle.climate_on = False
                vehicle.climate_setpoint_c = None
            elif command_type == "set_climate_temperature":
                vehicle.climate_on = True
                vehicle.climate_setpoint_c = params.setpoint_c
            if command_type != "flash_lights":
                vehicle.last_reported = now
        command_id = self._alloc_command_id()
        command = VehicleCommand(
            command_id=command_id,
            fleet_number=vehicle.fleet_number,
            command_type=command_type,
            parameters=params,
            requested_at=now,
            result="accepted" if accepted else "rejected",
            reason=reason or "",
            observed_state=self._observed_state(vehicle),
        )
        self.config.commands[command_id] = command
        self._refresh_availability(vehicle)
        return command

    def _live_release_for(self, booking_reference: str) -> Optional[ReleaseRecord]:
        matches = [
            record
            for record in self.config.releases.values()
            if record.booking_reference == booking_reference
            and record.result == "released"
            and record.state != "voided"
        ]
        matches.sort(key=lambda record: _sequence_of(record.release_id))
        return matches[0] if matches else None

    def _current_inspection_for(self, booking_reference: str) -> Optional[PickupInspection]:
        matches = [
            record
            for record in self.config.inspections.values()
            if record.booking_reference == booking_reference and record.status == "current"
        ]
        matches.sort(key=lambda record: _sequence_of(record.inspection_id))
        return matches[-1] if matches else None

    def _vehicle_payload(self, vehicle: Vehicle) -> dict:
        payload = vehicle.model_dump()
        payload["availability_status"] = self._availability(vehicle)
        return payload

    def _hold_payload(self, hold: MaintenanceHold) -> dict:
        return hold.model_dump()

    def _inspection_payload(self, inspection: PickupInspection) -> dict:
        return inspection.model_dump()

    def _release_payload(self, release: ReleaseRecord) -> dict:
        return release.model_dump()

    # ---------------------------------------------------------- public tools
    @tool
    def list_fleet(
        self,
        availability_status: Optional[
            Literal["available", "on_hold", "in_service", "away_from_yard", "in_use"]
        ] = None,
        propulsion_type: Optional[
            Literal["electric", "combustion", "hybrid", "plug-in_hybrid"]
        ] = None,
        yard_id: Optional[str] = None,
    ) -> dict:
        """Publish the advisory live fleet list the reservations coordinator browses.

        Args:
            availability_status: Optional derived-status filter: available, on_hold,
                in_service, away_from_yard or in_use.
            propulsion_type: Optional filter: electric, combustion, hybrid or
                plug-in_hybrid.
            yard_id: Optional home-yard filter, e.g. alder-commons-yard.

        Returns:
            A feed of last_updated, ttl and vehicles (fleet_number, display_name,
            propulsion_type, availability_status, estimated_range_miles, range_basis,
            home/current yard and last_reported) sorted by fleet number. Advisory only:
            only a pickup inspection authorises release.
        """
        if availability_status is not None:
            if not isinstance(availability_status, str) or availability_status not in AVAILABILITY_STATUSES:
                return _error(
                    "invalid_parameter",
                    "availability_status must be one of " + ", ".join(AVAILABILITY_STATUSES),
                    "availability_status",
                )
        if propulsion_type is not None:
            if not isinstance(propulsion_type, str) or propulsion_type not in PROPULSION_TYPES:
                return _error(
                    "invalid_parameter",
                    "propulsion_type must be one of " + ", ".join(PROPULSION_TYPES),
                    "propulsion_type",
                )
        if yard_id is not None and not isinstance(yard_id, str):
            return _error("invalid_parameter", "yard_id must be a yard identifier", "yard_id")

        rows = []
        for fleet_number in sorted(self.config.vehicles):
            vehicle = self.config.vehicles[fleet_number]
            derived = self._availability(vehicle)
            if availability_status is not None and derived != availability_status:
                continue
            if propulsion_type is not None and vehicle.propulsion_type != propulsion_type:
                continue
            if yard_id is not None and vehicle.home_yard_id != yard_id:
                continue
            rows.append(
                {
                    "fleet_number": vehicle.fleet_number,
                    "display_name": vehicle.display_name,
                    "make": vehicle.make,
                    "model": vehicle.model,
                    "year": vehicle.year,
                    "propulsion_type": vehicle.propulsion_type,
                    "availability_status": derived,
                    "is_reserved": vehicle.open_release_id is not None,
                    "is_disabled": derived in ("on_hold", "in_service", "away_from_yard"),
                    "estimated_range_miles": round(vehicle.estimated_range_miles, 1),
                    "range_basis": vehicle.range_basis,
                    "current_yard_id": vehicle.current_yard_id,
                    "home_yard_id": vehicle.home_yard_id,
                    "last_reported": vehicle.last_reported,
                }
            )
        return {"last_updated": self.config.current_time, "ttl": 60, "vehicles": rows}

    @tool
    def get_vehicle(self, fleet_number: str) -> dict:
        """Return one fleet number's full record, hold history, open release and commands.

        Args:
            fleet_number: Cooperative fleet number such as AC-01, from list_fleet or
                from the booking the attendant is serving.

        Returns:
            The vehicle with availability_status re-derived at read time, active_hold and
            holds (newest first), open_release (null when none) and recent_commands (latest
            five, newest first). Reading never wakes a vehicle or changes state.
        """
        if not isinstance(fleet_number, str):
            return _error("invalid_parameter", "fleet_number must be a string", "fleet_number")
        vehicle = self.config.vehicles.get(fleet_number)
        if vehicle is None:
            return _error(
                "fleet_not_found",
                f"No vehicle with fleet number {fleet_number}",
                "fleet_number",
            )
        payload = self._vehicle_payload(vehicle)

        holds = [
            hold
            for hold in self.config.holds.values()
            if hold.fleet_number == fleet_number
        ]
        holds.sort(key=lambda hold: (hold.recorded_at, hold.hold_reference), reverse=True)
        active_hold = None
        for hold in holds:
            if hold.status == "active":
                active_hold = self._hold_payload(hold)
                break
        payload["active_hold"] = active_hold
        payload["holds"] = [self._hold_payload(hold) for hold in holds]

        open_release = None
        if vehicle.open_release_id:
            record = self.config.releases.get(vehicle.open_release_id)
            if record is not None:
                open_release = self._release_payload(record)
        payload["open_release"] = open_release

        commands = [
            command
            for command in self.config.commands.values()
            if command.fleet_number == fleet_number
        ]
        commands.sort(key=lambda command: _sequence_of(command.command_id), reverse=True)
        payload["recent_commands"] = [command.model_dump() for command in commands[:5]]
        return payload

    @tool
    def get_range_estimate(self, fleet_number: str) -> dict:
        """Report a vehicle's range figures, their basis and the release range policy.

        Args:
            fleet_number: Cooperative fleet number, from list_fleet or get_vehicle.

        Returns:
            battery_percent, rated_range_miles, estimated_range_miles, range_basis,
            telemetry_state, as_of, the policy minimum_release_range_miles and
            meets_minimum_release_range. Unknown telemetry still reports the last stored
            values.
        """
        if not isinstance(fleet_number, str):
            return _error("invalid_parameter", "fleet_number must be a string", "fleet_number")
        vehicle = self.config.vehicles.get(fleet_number)
        if vehicle is None:
            return _error(
                "fleet_not_found",
                f"No vehicle with fleet number {fleet_number}",
                "fleet_number",
            )
        return {
            "fleet_number": vehicle.fleet_number,
            "as_of": vehicle.last_reported,
            "telemetry_state": vehicle.telemetry_state,
            "battery_percent": vehicle.battery_percent,
            "rated_range_miles": vehicle.rated_range_miles,
            "estimated_range_miles": round(vehicle.estimated_range_miles, 1),
            "range_basis": vehicle.range_basis,
            "minimum_release_range_miles": MINIMUM_RELEASE_RANGE_MILES,
            "meets_minimum_release_range": vehicle.estimated_range_miles
            >= MINIMUM_RELEASE_RANGE_MILES,
        }

    @tool
    def get_reference_data(self) -> dict:
        """Return the yard's fixed reference data, code catalogues and release policy.

        Returns:
            yards, availability_statuses, refusal_reason_codes, command_types,
            hold_reason_categories, units and policy (minimum_release_range_miles,
            climate_setpoint_celsius_range), each labelled a cooperative simulator policy.
        """
        yards = [self.config.yards[yard_id].model_dump() for yard_id in sorted(self.config.yards)]
        return {
            "yards": yards,
            "availability_statuses": list(AVAILABILITY_STATUSES),
            "refusal_reason_codes": list(REFUSAL_REASON_CODES),
            "command_types": list(COMMAND_TYPES),
            "hold_reason_categories": list(HOLD_REASON_CATEGORIES),
            "units": {
                "range": "miles",
                "battery_percent": "integer 0-100",
                "temperature": "celsius",
                "money": "USD",
            },
            "policy": {
                "minimum_release_range_miles": MINIMUM_RELEASE_RANGE_MILES,
                "climate_setpoint_celsius_range": {
                    "min": CLIMATE_MIN_C,
                    "max": CLIMATE_MAX_C,
                },
                "basis": "cooperative simulator policy, not a vendor rule",
            },
        }

    @tool
    def get_inspection(
        self,
        inspection_id: Optional[str] = None,
        booking_reference: Optional[str] = None,
    ) -> dict:
        """Return an inspection by id, or every inspection recorded for a booking reference.

        Args:
            inspection_id: Yard inspection identifier such as INS-0001; mutually
                exclusive with booking_reference.
            booking_reference: Opaque BookingBoard reference to list inspections for;
                mutually exclusive with inspection_id.

        Returns:
            An inspections array, newest first, each with status current or superseded,
            the observed facts and failure_reason_codes. A booking reference with no
            inspection returns an empty array.
        """
        if (inspection_id is None) == (booking_reference is None):
            return _error(
                "invalid_parameter",
                "Supply exactly one of inspection_id or booking_reference",
                "inspection_id" if inspection_id is None else "booking_reference",
            )
        if inspection_id is not None:
            if not isinstance(inspection_id, str):
                return _error("invalid_parameter", "inspection_id must be a string", "inspection_id")
            inspection = self.config.inspections.get(inspection_id)
            if inspection is None:
                return _error(
                    "inspection_not_found",
                    f"No inspection with id {inspection_id}",
                    "inspection_id",
                )
            return {"inspections": [self._inspection_payload(inspection)]}
        if not isinstance(booking_reference, str):
            return _error(
                "invalid_parameter", "booking_reference must be a string", "booking_reference"
            )
        rows = [
            inspection
            for inspection in self.config.inspections.values()
            if inspection.booking_reference == booking_reference
        ]
        rows.sort(key=lambda inspection: _sequence_of(inspection.inspection_id), reverse=True)
        return {"inspections": [self._inspection_payload(row) for row in rows]}

    @tool
    def inspect_vehicle_for_pickup(
        self,
        booking_reference: str,
        booked_fleet_number: str,
        fleet_number: str,
    ) -> dict:
        """Run the authoritative pre-release check of the vehicle actually in the bay.

        Args:
            booking_reference: Opaque BookingBoard reference, stored verbatim and echoed
                on the release; never parsed or validated.
            booked_fleet_number: The fleet number the booking states.
            fleet_number: Fleet number of the vehicle physically in the bay.

        Returns:
            The stored inspection with observed lock, telemetry, battery, range, openings
            and availability facts, result passed or failed, and the ordered
            failure_reason_codes. A passed inspection is what release_vehicle accepts;
            recording an inspection never changes vehicle state.
        """
        for value, name in (
            (booking_reference, "booking_reference"),
            (booked_fleet_number, "booked_fleet_number"),
            (fleet_number, "fleet_number"),
        ):
            if not isinstance(value, str) or not value.strip():
                return _error("invalid_parameter", f"{name} must be a non-blank string", name)

        if booked_fleet_number not in self.config.vehicles:
            return _error(
                "invalid_parameter",
                f"booked_fleet_number must be a known fleet number, got {booked_fleet_number}",
                "booked_fleet_number",
            )
        vehicle = self.config.vehicles.get(fleet_number)
        if vehicle is None:
            return _error(
                "invalid_parameter",
                f"fleet_number must be a known fleet number, got {fleet_number}",
                "fleet_number",
            )

        existing_release = self._live_release_for(booking_reference)
        if existing_release is not None:
            return _error(
                "release_exists",
                f"Booking {booking_reference} already has release {existing_release.release_id}",
                "booking_reference",
            )

        now = self.config.current_time
        wake_reason = self._wake(vehicle)

        codes: List[str] = []
        if booked_fleet_number != fleet_number:
            codes.append("fleet_number_mismatch")
        if wake_reason is not None:
            codes.append("vehicle_offline")
        availability = self._availability(vehicle)
        if vehicle.active_hold_reference:
            codes.append("vehicle_on_hold")
        if vehicle.open_release_id:
            codes.append("vehicle_in_use")
        if vehicle.yard_status in ("in_service", "away_from_yard"):
            codes.append("vehicle_unavailable")
        if vehicle.estimated_range_miles < MINIMUM_RELEASE_RANGE_MILES:
            codes.append("range_below_minimum")
        if vehicle.openings.frunk or vehicle.openings.trunk:
            codes.append("door_or_lid_open")

        inspection_id = self._alloc_inspection_id()
        previous = self._current_inspection_for(booking_reference)

        inspection = PickupInspection(
            inspection_id=inspection_id,
            booking_reference=booking_reference,
            booked_fleet_number=booked_fleet_number,
            fleet_number=fleet_number,
            inspected_at=now,
            observed_lock_state=vehicle.lock_state,
            observed_telemetry_state=vehicle.telemetry_state,
            observed_battery_percent=vehicle.battery_percent,
            observed_estimated_range_miles=vehicle.estimated_range_miles,
            observed_range_basis=vehicle.range_basis,
            observed_openings=Openings(
                frunk=vehicle.openings.frunk, trunk=vehicle.openings.trunk
            ),
            observed_availability_status=availability,
            observed_active_hold_reference=vehicle.active_hold_reference,
            observed_open_release_id=vehicle.open_release_id,
            minimum_release_range_miles=MINIMUM_RELEASE_RANGE_MILES,
            result="failed" if codes else "passed",
            failure_reason_codes=codes,
            status="current",
            superseded_by_inspection_id=None,
        )
        if previous is not None:
            previous.status = "superseded"
            previous.superseded_by_inspection_id = inspection_id
        self.config.inspections[inspection_id] = inspection
        self._refresh_availability(vehicle)
        return self._inspection_payload(inspection)

    @tool
    def get_release(
        self,
        booking_reference: Optional[str] = None,
        release_id: Optional[str] = None,
    ) -> dict:
        """Return the release or refusal record by booking reference or by release id.

        Args:
            booking_reference: Opaque booking reference to look up; mutually exclusive
                with release_id.
            release_id: Yard release identifier such as REL-0001; mutually exclusive with
                booking_reference.

        Returns:
            A releases array, newest first, including voided and refused records with their
            original result, recorded_at, refusal_reason_code, note and void markers. A
            booking reference with no record returns an empty array.
        """
        if (booking_reference is None) == (release_id is None):
            return _error(
                "invalid_parameter",
                "Supply exactly one of booking_reference or release_id",
                "release_id" if release_id is None else "booking_reference",
            )
        if release_id is not None:
            if not isinstance(release_id, str):
                return _error("invalid_parameter", "release_id must be a string", "release_id")
            record = self.config.releases.get(release_id)
            if record is None:
                return _error(
                    "release_not_found",
                    f"No release with id {release_id}",
                    "release_id",
                )
            return {"releases": [self._release_payload(record)]}
        if not isinstance(booking_reference, str):
            return _error(
                "invalid_parameter", "booking_reference must be a string", "booking_reference"
            )
        rows = [
            record
            for record in self.config.releases.values()
            if record.booking_reference == booking_reference
        ]
        rows.sort(key=lambda record: _sequence_of(record.release_id), reverse=True)
        return {"releases": [self._release_payload(record) for record in rows]}

    @tool
    def list_releases(
        self,
        fleet_number: Optional[str] = None,
        yard_date: Optional[str] = None,
        state: Optional[Literal["open", "closed", "refused", "voided"]] = None,
        page: Optional[int] = 1,
        per_page: Optional[int] = 20,
    ) -> dict:
        """List release and refusal records for a fleet number and yard date.

        Args:
            fleet_number: Optional fleet-number filter.
            yard_date: Optional local date YYYY-MM-DD matched against recorded_at;
                defaults to the yard date of current_time.
            state: Optional record state: open, closed, refused or voided.
            page: Page number, 1-based; defaults to 1.
            per_page: Records per page, 1-100; defaults to 20.

        Returns:
            page, per_page, total and releases (newest recorded_at first) with release_id,
            booking_reference, fleet_number, result, state, times and refusal code.
        """
        if fleet_number is not None and not isinstance(fleet_number, str):
            return _error("invalid_parameter", "fleet_number must be a string", "fleet_number")
        if state is not None:
            if not isinstance(state, str) or state not in RELEASE_STATES:
                return _error(
                    "invalid_parameter",
                    "state must be one of " + ", ".join(RELEASE_STATES),
                    "state",
                )
        if yard_date is None:
            day = _normalize_local_date(self.config.current_time[:10])
            if day is None:
                day = self.config.current_time[:10]
        else:
            day = _normalize_local_date(yard_date)
            if day is None:
                return _error(
                    "invalid_parameter",
                    "yard_date must be a calendar date formatted YYYY-MM-DD",
                    "yard_date",
                )
        if not _is_int(page) or page < 1:
            return _error("invalid_parameter", "page must be an integer of at least 1", "page")
        if not _is_int(per_page) or per_page < 1 or per_page > 100:
            return _error(
                "invalid_parameter", "per_page must be an integer between 1 and 100", "per_page"
            )

        rows = []
        for record in self.config.releases.values():
            if fleet_number is not None and record.fleet_number != fleet_number:
                continue
            if state is not None and record.state != state:
                continue
            if record.recorded_at[:10] != day:
                continue
            rows.append(record)
        rows.sort(
            key=lambda record: (record.recorded_at, _sequence_of(record.release_id)),
            reverse=True,
        )
        total = len(rows)
        start = (page - 1) * per_page
        window = rows[start : start + per_page]
        return {
            "page": page,
            "per_page": per_page,
            "total": total,
            "releases": [self._release_payload(record) for record in window],
        }

    def _inspection_for_release(self, inspection_id):
        """Resolve an inspection id to (inspection, refusal) for the release path."""
        if not isinstance(inspection_id, str) or not inspection_id.strip():
            return None, _error(
                "invalid_parameter", "inspection_id must be a non-blank string", "inspection_id"
            )
        inspection = self.config.inspections.get(inspection_id)
        if inspection is None:
            return None, _error(
                "inspection_missing",
                f"No inspection with id {inspection_id}",
                "inspection_id",
            )
        return inspection, None

    def _release_readback(self, release: ReleaseRecord) -> dict:
        payload = self._release_payload(release)
        vehicle = self.config.vehicles.get(release.fleet_number)
        payload["vehicle_availability_status"] = (
            self._availability(vehicle) if vehicle is not None else None
        )
        return payload

    @tool
    def release_vehicle(self, inspection_id: str) -> dict:
        """Operate the lock and record the release that lets the member take the car.

        Args:
            inspection_id: A current passed PickupInspection from
                inspect_vehicle_for_pickup.

        Returns:
            The released record with booking_reference, fleet_number, lock_operation,
            range_at_release_miles and vehicle_availability_status (in_use). Nothing is
            written when the inspection is stale, not passed, already released, or the
            vehicle does not confirm unlocked.
        """
        inspection, refusal = self._inspection_for_release(inspection_id)
        if refusal is not None:
            return refusal

        live = self._live_release_for(inspection.booking_reference)
        if live is not None:
            return _error(
                "release_exists",
                f"Booking {inspection.booking_reference} already has release {live.release_id}",
                "inspection_id",
            )
        if inspection.status != "current" or inspection.result != "passed":
            return _error(
                "inspection_not_passed",
                f"Inspection {inspection.inspection_id} is {inspection.status} and "
                f"{inspection.result}; only a current passed inspection authorises release",
                "inspection_id",
            )

        vehicle = self.config.vehicles[inspection.fleet_number]
        if vehicle.active_hold_reference:
            return _error(
                "inspection_stale",
                f"Vehicle {vehicle.fleet_number} now has active hold "
                f"{vehicle.active_hold_reference}; inspect again before release",
                "inspection_id",
            )
        if vehicle.yard_status in ("in_service", "away_from_yard"):
            return _error(
                "inspection_stale",
                f"Vehicle {vehicle.fleet_number} is now {vehicle.yard_status}; "
                f"inspect again before release",
                "inspection_id",
            )
        if vehicle.open_release_id:
            return _error(
                "inspection_stale",
                f"Vehicle {vehicle.fleet_number} already has open release "
                f"{vehicle.open_release_id}; inspect again before release",
                "inspection_id",
            )

        command = self._send_command(vehicle, "unlock")
        if command.result != "accepted" or vehicle.lock_state != "unlocked":
            return _error(
                "lock_unresponsive",
                f"Vehicle {vehicle.fleet_number} did not report unlocked; no release recorded",
                "inspection_id",
            )

        release_id = self._alloc_release_id()
        record = ReleaseRecord(
            release_id=release_id,
            booking_reference=inspection.booking_reference,
            fleet_number=inspection.fleet_number,
            inspection_id=inspection.inspection_id,
            result="released",
            state="open",
            recorded_at=self.config.current_time,
            lock_operation=LockOperation(
                command_id=command.command_id,
                command_type="unlock",
                result="accepted",
                reason=command.reason,
                observed_lock_state=vehicle.lock_state,
            ),
            range_at_release_miles=inspection.observed_estimated_range_miles,
            refusal_reason_code=None,
            note=None,
        )
        self.config.releases[release_id] = record
        vehicle.open_release_id = release_id
        self._refresh_availability(vehicle)
        return self._release_readback(record)

    @tool
    def refuse_release(
        self,
        inspection_id: str,
        reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Record the yard's refusal to hand the car over, carrying the observed facts.

        Args:
            inspection_id: The current PickupInspection the refusal is recorded against.
            reason_code: Closed-catalogue reason: fleet_number_mismatch, vehicle_on_hold,
                vehicle_in_use, vehicle_unavailable, vehicle_offline, lock_unresponsive,
                range_below_minimum or door_or_lid_open.
            note: Optional attendant note stored with the refusal.

        Returns:
            The refused record with fleet_number, range_at_release_miles,
            refusal_reason_code, note and vehicle_availability_status. No vehicle command
            is sent and vehicle state, holds and availability are unchanged.
        """
        inspection, refusal = self._inspection_for_release(inspection_id)
        if refusal is not None:
            return refusal
        if not isinstance(reason_code, str) or reason_code not in REFUSAL_REASON_CODES:
            return _error(
                "invalid_parameter",
                "reason_code must be one of " + ", ".join(REFUSAL_REASON_CODES),
                "reason_code",
            )
        if note is not None and not isinstance(note, str):
            return _error("invalid_parameter", "note must be a string", "note")
        if inspection.status != "current":
            return _error(
                "inspection_not_current",
                f"Inspection {inspection.inspection_id} was superseded by "
                f"{inspection.superseded_by_inspection_id}",
                "inspection_id",
            )
        live = self._live_release_for(inspection.booking_reference)
        if live is not None:
            return _error(
                "release_exists",
                f"Booking {inspection.booking_reference} already has release {live.release_id}",
                "inspection_id",
            )

        release_id = self._alloc_release_id()
        record = ReleaseRecord(
            release_id=release_id,
            booking_reference=inspection.booking_reference,
            fleet_number=inspection.fleet_number,
            inspection_id=inspection.inspection_id,
            result="refused",
            state="refused",
            recorded_at=self.config.current_time,
            lock_operation=LockOperation(
                command_id=None,
                command_type="none",
                result="not_attempted",
                reason="",
                observed_lock_state=inspection.observed_lock_state,
            ),
            range_at_release_miles=inspection.observed_estimated_range_miles,
            refusal_reason_code=reason_code,
            note=note,
        )
        self.config.releases[release_id] = record
        return self._release_readback(record)

    @tool
    def close_release(self, release_id: str, lock_vehicle: Optional[bool] = True) -> dict:
        """Close an open release when the car is back in the yard, optionally locking it.

        Args:
            release_id: Open release to close, from list_releases, get_release or
                release_vehicle.
            lock_vehicle: True to send a lock command as part of check-in; defaults to
                true. A rejected lock still closes the release.

        Returns:
            The closed record with closed_at, lock_state_at_close, lock_command and
            vehicle_availability_status. This is a yard-side event, not ReturnBay's
            return ticket.
        """
        if not isinstance(release_id, str) or not release_id.strip():
            return _error("invalid_parameter", "release_id must be a non-blank string", "release_id")
        if lock_vehicle is not None and not isinstance(lock_vehicle, bool):
            return _error("invalid_parameter", "lock_vehicle must be a boolean", "lock_vehicle")
        do_lock = True if lock_vehicle is None else lock_vehicle
        record = self.config.releases.get(release_id)
        if record is None:
            return _error("release_not_found", f"No release with id {release_id}", "release_id")
        if record.result != "released" or record.state != "open":
            return _error(
                "release_not_open",
                f"Release {release_id} is {record.state} and cannot be closed",
                "release_id",
            )

        vehicle = self.config.vehicles[record.fleet_number]
        lock_command = None
        if do_lock:
            command = self._send_command(vehicle, "lock")
            lock_command = {
                "command_id": command.command_id,
                "command_type": command.command_type,
                "result": command.result,
                "reason": command.reason,
            }
        record.state = "closed"
        record.closed_at = self.config.current_time
        record.lock_state_at_close = vehicle.lock_state
        vehicle.open_release_id = None
        self._refresh_availability(vehicle)
        payload = self._release_readback(record)
        payload["lock_command"] = lock_command
        return payload

    @tool
    def void_release(self, release_id: str, void_reason: str) -> dict:
        """Void a release or refusal recorded against the wrong booking or fleet number.

        Args:
            release_id: Release or refusal record to supersede, from get_release or
                list_releases.
            void_reason: Why the record is superseded, e.g. wrong booking reference;
                stored verbatim.

        Returns:
            The record now marked state voided with voided_at and void_reason, keeping its
            original result, recorded_at, refusal_reason_code and note, plus
            vehicle_availability_status. Voiding an open release frees the vehicle again.
        """
        if not isinstance(release_id, str) or not release_id.strip():
            return _error("invalid_parameter", "release_id must be a non-blank string", "release_id")
        if not isinstance(void_reason, str) or not void_reason.strip():
            return _error("invalid_parameter", "void_reason must be a non-blank string", "void_reason")
        record = self.config.releases.get(release_id)
        if record is None:
            return _error("release_not_found", f"No release with id {release_id}", "release_id")
        if record.state == "voided":
            return _error(
                "release_already_voided",
                f"Release {release_id} is already voided",
                "release_id",
            )

        was_open = record.state == "open"
        record.state = "voided"
        record.voided_at = self.config.current_time
        record.void_reason = void_reason
        vehicle = self.config.vehicles.get(record.fleet_number)
        if was_open and vehicle is not None and vehicle.open_release_id == release_id:
            vehicle.open_release_id = None
            self._refresh_availability(vehicle)
        return self._release_readback(record)

    def _vehicle_for_command(self, fleet_number: str):
        """Resolve a fleet number for a vehicle-function call."""
        if not isinstance(fleet_number, str):
            return None, _error("invalid_parameter", "fleet_number must be a string", "fleet_number")
        vehicle = self.config.vehicles.get(fleet_number)
        if vehicle is None:
            return None, _error(
                "fleet_not_found",
                f"No vehicle with fleet number {fleet_number}",
                "fleet_number",
            )
        return vehicle, None

    @tool
    def operate_lock(self, fleet_number: str, action: str) -> dict:
        """Lock or unlock a vehicle outside the release path and record the outcome.

        Args:
            fleet_number: Vehicle to operate, from list_fleet or get_vehicle.
            action: lock or unlock.

        Returns:
            The command record with command_id, command_type, requested_at, result
            accepted or rejected, reason and observed_state. A rejected command changes no
            state; operating the lock never creates, closes or voids a release.
        """
        vehicle, refusal = self._vehicle_for_command(fleet_number)
        if refusal is not None:
            return refusal
        if not isinstance(action, str) or action not in ("lock", "unlock"):
            return _error("invalid_parameter", "action must be lock or unlock", "action")
        command = self._send_command(vehicle, action)
        return command.model_dump()

    @tool
    def flash_lights(self, fleet_number: str) -> dict:
        """Flash a vehicle's lights so the attendant can locate it in the yard.

        Args:
            fleet_number: Vehicle to flash, from list_fleet or get_vehicle.

        Returns:
            The command record with command_id, requested_at, result accepted or rejected,
            reason and observed_state. Flashing never changes lock, climate, openings,
            holds, releases or availability.
        """
        vehicle, refusal = self._vehicle_for_command(fleet_number)
        if refusal is not None:
            return refusal
        command = self._send_command(vehicle, "flash_lights")
        return command.model_dump()

    @tool
    def set_climate(
        self,
        fleet_number: str,
        action: str,
        setpoint_c: Optional[float] = None,
    ) -> dict:
        """Turn a vehicle's climate on at a Celsius setpoint, or off.

        Args:
            fleet_number: Vehicle to adjust, from list_fleet or get_vehicle.
            action: climate_on, climate_off or set_climate_temperature.
            setpoint_c: Target cabin temperature in Celsius, 15 to 28 inclusive; required
                for climate_on and set_climate_temperature and must be omitted for
                climate_off.

        Returns:
            The command record with command_id, parameters, requested_at, result accepted
            or rejected, reason and observed_state. A rejected command changes no state and
            climate never affects availability, holds or releases.
        """
        vehicle, refusal = self._vehicle_for_command(fleet_number)
        if refusal is not None:
            return refusal
        if not isinstance(action, str) or action not in (
            "climate_on",
            "climate_off",
            "set_climate_temperature",
        ):
            return _error(
                "invalid_parameter",
                "action must be climate_on, climate_off or set_climate_temperature",
                "action",
            )
        if action == "climate_off":
            if setpoint_c is not None:
                return _error(
                    "invalid_parameter",
                    "setpoint_c must be omitted for climate_off",
                    "setpoint_c",
                )
            command = self._send_command(vehicle, "climate_off")
            return command.model_dump()

        if setpoint_c is None:
            return _error(
                "invalid_parameter",
                f"setpoint_c is required for {action}",
                "setpoint_c",
            )
        if not _is_number(setpoint_c):
            return _error("invalid_parameter", "setpoint_c must be a finite number", "setpoint_c")
        value = float(setpoint_c)
        if value < CLIMATE_MIN_C or value > CLIMATE_MAX_C:
            return _error(
                "invalid_parameter",
                "setpoint_c must be between 15 and 28 Celsius",
                "setpoint_c",
            )
        command = self._send_command(
            vehicle, action, CommandParameters(setpoint_c=value)
        )
        return command.model_dump()

    @tool
    def secure_vehicle(self, fleet_number: str, opening: str) -> dict:
        """Close the trunk or frunk found open so the vehicle can pass a fresh inspection.

        Args:
            fleet_number: Vehicle to secure, from list_fleet or get_vehicle.
            opening: Which lid to close: frunk or trunk.

        Returns:
            fleet_number, the resulting openings object, telemetry_state and last_reported.
            A vehicle reported offline or away from the yard is refused with
            vehicle_unreachable; lock, climate, holds and releases are untouched.
        """
        vehicle, refusal = self._vehicle_for_command(fleet_number)
        if refusal is not None:
            return refusal
        if not isinstance(opening, str) or opening not in ("frunk", "trunk"):
            return _error("invalid_parameter", "opening must be frunk or trunk", "opening")
        if vehicle.telemetry_state == "offline" or vehicle.yard_status == "away_from_yard":
            return _error(
                "vehicle_unreachable",
                f"Vehicle {vehicle.fleet_number} is away from the yard and offline"
                if vehicle.yard_status == "away_from_yard"
                else f"Vehicle {vehicle.fleet_number} is offline",
                "fleet_number",
            )
        if opening == "frunk":
            vehicle.openings.frunk = False
        else:
            vehicle.openings.trunk = False
        vehicle.last_reported = self.config.current_time
        self._refresh_availability(vehicle)
        return {
            "fleet_number": vehicle.fleet_number,
            "openings": {"frunk": vehicle.openings.frunk, "trunk": vehicle.openings.trunk},
            "telemetry_state": vehicle.telemetry_state,
            "last_reported": vehicle.last_reported,
        }

    @tool
    def update_vehicle_status(
        self,
        fleet_number: str,
        status: Literal["available", "in_service", "away_from_yard"],
    ) -> dict:
        """Move a vehicle between the yard's own states without touching any booking.

        Args:
            fleet_number: Vehicle to update, from list_fleet or get_vehicle.
            status: available, in_service or away_from_yard.

        Returns:
            fleet_number, yard_status, current_yard_id, home_yard_id, telemetry_state,
            availability_status and last_reported. Marking a vehicle in_service or
            away_from_yard while a release is open is refused with release_open.
        """
        vehicle, refusal = self._vehicle_for_command(fleet_number)
        if refusal is not None:
            return refusal
        if not isinstance(status, str) or status not in YARD_STATUSES:
            return _error(
                "invalid_parameter",
                "status must be one of " + ", ".join(YARD_STATUSES),
                "status",
            )
        if status in ("in_service", "away_from_yard") and vehicle.open_release_id:
            return _error(
                "release_open",
                f"Vehicle {vehicle.fleet_number} still has open release "
                f"{vehicle.open_release_id}",
                "status",
            )
        vehicle.yard_status = status
        if status == "available":
            vehicle.current_yard_id = vehicle.home_yard_id
            vehicle.telemetry_state = "online"
        elif status == "away_from_yard":
            vehicle.current_yard_id = OVERFLOW_YARD_ID
            vehicle.telemetry_state = "offline"
        else:
            vehicle.current_yard_id = vehicle.home_yard_id
        vehicle.last_reported = self.config.current_time
        self._refresh_availability(vehicle)
        return {
            "fleet_number": vehicle.fleet_number,
            "yard_status": vehicle.yard_status,
            "current_yard_id": vehicle.current_yard_id,
            "home_yard_id": vehicle.home_yard_id,
            "telemetry_state": vehicle.telemetry_state,
            "availability_status": self._availability(vehicle),
            "last_reported": vehicle.last_reported,
        }

    @tool
    def record_maintenance_hold(
        self,
        fleet_number: str,
        hold_reference: str,
        reason_category: str,
        note: Optional[str] = None,
    ) -> dict:
        """Record a ServiceBay hold so the vehicle shows unavailable and cannot be released.

        Args:
            fleet_number: Vehicle the hold applies to.
            hold_reference: ServiceBay's own hold reference, e.g. SB-H-2026-0719; stored
                verbatim and never minted here.
            reason_category: mechanical_fault, tire_damage, body_damage, charging_fault,
                cleanliness or safety_recall.
            note: Optional attendant note carried with the hold.

        Returns:
            The stored hold with recorded_at, status active and
            vehicle_availability_status on_hold. Any open release stays open and no booking
            is touched; only one hold may be active per fleet number.
        """
        vehicle, refusal = self._vehicle_for_command(fleet_number)
        if refusal is not None:
            return refusal
        if not isinstance(hold_reference, str) or not hold_reference.strip():
            return _error(
                "invalid_parameter", "hold_reference must be a non-blank string", "hold_reference"
            )
        if not isinstance(reason_category, str) or reason_category not in HOLD_REASON_CATEGORIES:
            return _error(
                "invalid_parameter",
                "reason_category must be one of " + ", ".join(HOLD_REASON_CATEGORIES),
                "reason_category",
            )
        if note is not None and not isinstance(note, str):
            return _error("invalid_parameter", "note must be a string", "note")
        if vehicle.active_hold_reference:
            return _error(
                "hold_already_active",
                f"Vehicle {vehicle.fleet_number} already has active hold "
                f"{vehicle.active_hold_reference}",
                "fleet_number",
            )
        if hold_reference in self.config.holds:
            return _error(
                "invalid_parameter",
                f"hold_reference {hold_reference} is already recorded",
                "hold_reference",
            )

        hold = MaintenanceHold(
            hold_reference=hold_reference,
            fleet_number=vehicle.fleet_number,
            reason_category=reason_category,
            note=note,
            recorded_at=self.config.current_time,
            cleared_at=None,
            cleared_reason=None,
            status="active",
        )
        self.config.holds[hold_reference] = hold
        vehicle.active_hold_reference = hold_reference
        self._refresh_availability(vehicle)
        payload = self._hold_payload(hold)
        payload["vehicle_availability_status"] = self._availability(vehicle)
        return payload

    @tool
    def clear_maintenance_hold(self, hold_reference: str, cleared_reason: str) -> dict:
        """Clear a ServiceBay hold so the vehicle's availability is re-derived.

        Args:
            hold_reference: ServiceBay hold reference to clear, as stored by
                record_maintenance_hold or shown in get_vehicle.active_hold.
            cleared_reason: Why the hold is cleared, e.g. repair completed and inspected;
                stored verbatim.

        Returns:
            The hold now cleared with cleared_at, cleared_reason and the re-derived
            vehicle_availability_status. The hold stays readable; availability is
            re-derived, so an open release still shows in_use.
        """
        if not isinstance(hold_reference, str) or not hold_reference.strip():
            return _error(
                "invalid_parameter", "hold_reference must be a non-blank string", "hold_reference"
            )
        if not isinstance(cleared_reason, str) or not cleared_reason.strip():
            return _error(
                "invalid_parameter", "cleared_reason must be a non-blank string", "cleared_reason"
            )
        hold = self.config.holds.get(hold_reference)
        if hold is None:
            return _error(
                "hold_not_found",
                f"No hold with reference {hold_reference}",
                "hold_reference",
            )
        if hold.status != "active":
            return _error(
                "hold_already_cleared",
                f"Hold {hold_reference} is already cleared",
                "hold_reference",
            )
        hold.status = "cleared"
        hold.cleared_at = self.config.current_time
        hold.cleared_reason = cleared_reason
        vehicle = self.config.vehicles.get(hold.fleet_number)
        if vehicle is not None:
            if vehicle.active_hold_reference == hold_reference:
                vehicle.active_hold_reference = None
            self._refresh_availability(vehicle)
        payload = self._hold_payload(hold)
        payload["vehicle_availability_status"] = (
            self._availability(vehicle) if vehicle is not None else None
        )
        return payload


DATABASE_SCHEMA = [
    Openings,
    Yard,
    Vehicle,
    PickupInspection,
    LockOperation,
    ReleaseRecord,
    CommandParameters,
    ObservedState,
    VehicleCommand,
    MaintenanceHold,
    VehicleYardState,
]

TOOL_CLASS = VehicleYard
