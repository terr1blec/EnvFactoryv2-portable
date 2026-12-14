from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


LOCAL_TZ = timezone(timedelta(hours=-5))
LOCAL_TZ_NAME = "America/Chicago"


# ---------------------------------------------------------------- helpers

def _parse_dt(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("timestamp must carry an offset")
    return parsed


def _parse_date(value: str) -> date:
    parsed = date.fromisoformat(value.strip())
    if parsed.isoformat() != value.strip():
        raise ValueError("date must be YYYY-MM-DD")
    return parsed


def _parse_hhmm(value: str) -> int:
    text = value.strip()
    if len(text) != 5 or text[2] != ":":
        raise ValueError("time must be HH:MM")
    hour = int(text[0:2])
    minute = int(text[3:5])
    if hour > 23 or minute > 59:
        raise ValueError("time must be HH:MM")
    return hour * 60 + minute


def _fmt_hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _money(value: Decimal) -> float:
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _dec(value: float) -> Decimal:
    return Decimal(str(value))


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


# ---------------------------------------------------------------- state

class KeyReleaseCorrection(BaseModel):
    corrected_at: str
    reason: str
    prior_values: Dict[str, Optional[str]] = Field(default_factory=dict)
    new_values: Dict[str, Optional[str]] = Field(default_factory=dict)


class PriorWindow(BaseModel):
    local_date: str
    window_start_local: str
    window_end_local: str


class KeyReleaseMirror(BaseModel):
    key_release_reference: str
    tenancy_reference: str
    offer_version_cited: int
    status: Literal["scheduled", "confirmed", "delayed", "revised", "withdrawn"]
    local_date: str
    window_start_local: str
    window_end_local: str
    unit_label: str
    building_label: str
    access_note: Optional[str] = None
    delay_reason_code: Optional[str] = None
    prior_window: Optional[PriorWindow] = None
    reported_at: str
    supersedes_key_release_reference: Optional[str] = None
    superseded_by_key_release_reference: Optional[str] = None
    corrections: List[KeyReleaseCorrection] = Field(default_factory=list)
    recorded_at: str


class ArrivalWindow(BaseModel):
    start: str
    end: str


class MoveBooking(BaseModel):
    booking_reference: str
    household_display_name: str
    contact_name: str
    origin_address: str
    destination_building: str
    destination_unit_label: str
    requested_move_date_local: str
    arrival_window_local: ArrivalWindow
    crew_size: int
    vehicle_class_code: Literal["van_12ft", "van_16ft", "truck_26ft"]
    key_release_reference: str
    booking_status: Literal["open", "reserved", "confirmed", "cancelled"]
    current_confirmation_version: int = 0
    date_change_count: int = 0
    created_at: str
    updated_at: str
    cancelled_at: Optional[str] = None
    cancel_reason_code: Optional[str] = None


class Reservation(BaseModel):
    reservation_reference: str
    booking_reference: str
    crew_team_reference: str
    crew_lead: str
    crew_size: int
    vehicle_reference: str
    vehicle_class_code: Literal["van_12ft", "van_16ft", "truck_26ft"]
    blocked_date_local: str
    state: Literal["held", "released"]
    held_at: str
    released_at: Optional[str] = None


class CrewTeam(BaseModel):
    crew_team_reference: str
    crew_size: int
    crew_lead: str


class FleetVehicle(BaseModel):
    vehicle_reference: str
    vehicle_class_code: Literal["van_12ft", "van_16ft", "truck_26ft"]
    label: str


class VehicleClass(BaseModel):
    vehicle_class_code: Literal["van_12ft", "van_16ft", "truck_26ft"]
    label: str
    capacity_cu_ft: int
    crew_size_min: int
    crew_size_max: int


class StorageHold(BaseModel):
    hold_start_date: str
    hold_end_date: str
    nights: int
    facility_code: str
    per_night_usd: float
    total_usd: float


class MoveQuote(BaseModel):
    quote_reference: str
    booking_reference: str
    estimated_hours: float
    billed_hours: float
    labor_rate_usd_per_hour: float
    labor_total_usd: float
    vehicle_fee_usd: float
    included_miles: int
    billable_miles: float
    mileage_total_usd: float
    long_carry_surcharge_usd: float
    storage_nights: int
    storage_per_night_usd: float
    storage_total_usd: float
    move_cost_usd: float
    date_change_fee_usd: float
    booking_deposit_usd: float
    quoted_total_usd: float
    quote_valid_through_date: str
    quote_status: Literal["active", "superseded"]
    computed_at: str
    priced_move_date_local: str
    priced_crew_size: int
    priced_vehicle_class_code: Literal["van_12ft", "van_16ft", "truck_26ft"]
    priced_date_change_count: int
    long_carry_applies: bool
    booking_confirmation_reference: Optional[str] = None


class BookingConfirmationVersion(BaseModel):
    booking_confirmation_reference: str
    booking_reference: str
    version: int
    status: Literal["issued", "superseded", "cancelled"]
    move_date_local: str
    arrival_window_local: ArrivalWindow
    crew_size: int
    vehicle_class_code: Literal["van_12ft", "van_16ft", "truck_26ft"]
    storage_hold: Optional[StorageHold] = None
    booking_deposit_usd: float
    quoted_total_usd: float
    supersedes_version: Optional[int] = None
    change_reason_code: Optional[str] = None
    issued_at: str
    superseded_at: Optional[str] = None
    cancelled_at: Optional[str] = None


class BookingEvent(BaseModel):
    event_reference: str
    booking_reference: str
    event_type: str
    occurred_at: str
    detail: Dict[str, str] = Field(default_factory=dict)


class RateCard(BaseModel):
    labor_rate_usd_per_hour_by_crew_size: Dict[str, float] = Field(default_factory=dict)
    minimum_hours: int = 2
    included_miles: int = 15
    mileage_rate_usd_per_mile: float = 3.25
    long_carry_surcharge_usd: float = 75.0
    vehicle_fee_usd: Dict[str, float] = Field(default_factory=dict)


class DepositPolicy(BaseModel):
    base_booking_deposit_usd: float = 300.0
    date_change_fee_usd: float = 75.0


class StoragePolicy(BaseModel):
    per_night_usd: float = 45.0
    facility_code: str = "MAD-CENTRAL"


class ReasonCodes(BaseModel):
    change: List[str] = Field(default_factory=list)
    cancel: List[str] = Field(default_factory=list)
    conflict: List[str] = Field(default_factory=list)


class MainModel(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    timezone: str = LOCAL_TZ_NAME
    currency: str = "USD"
    desk_open_local: str = "08:30"
    desk_close_local: str = "17:30"
    desk_weekdays: List[int] = Field(default_factory=lambda: [1, 2, 3, 4, 5])
    quote_validity_days: int = 14
    vehicle_classes: Dict[str, VehicleClass] = Field(default_factory=dict)
    crew_teams: Dict[str, CrewTeam] = Field(default_factory=dict)
    fleet: Dict[str, FleetVehicle] = Field(default_factory=dict)
    rate_card: RateCard = Field(default_factory=RateCard)
    deposit_policy: DepositPolicy = Field(default_factory=DepositPolicy)
    storage_policy: StoragePolicy = Field(default_factory=StoragePolicy)
    reason_codes: ReasonCodes = Field(default_factory=ReasonCodes)
    key_release_statuses: List[str] = Field(default_factory=list)
    key_releases: Dict[str, KeyReleaseMirror] = Field(default_factory=dict)
    bookings: Dict[str, MoveBooking] = Field(default_factory=dict)
    reservations: Dict[str, Reservation] = Field(default_factory=dict)
    quotes: Dict[str, MoveQuote] = Field(default_factory=dict)
    storage_holds: Dict[str, StorageHold] = Field(default_factory=dict)
    confirmations: Dict[str, BookingConfirmationVersion] = Field(default_factory=dict)
    events: Dict[str, BookingEvent] = Field(default_factory=dict)
    booking_seq: int = 0
    reservation_seq: int = 0
    quote_seq: int = 0
    confirmation_seq: int = 0
    event_seq: int = 0


def _opening_state() -> MainModel:
    classes = {
        "van_12ft": VehicleClass(
            vehicle_class_code="van_12ft", label="12-foot van", capacity_cu_ft=450,
            crew_size_min=2, crew_size_max=2),
        "van_16ft": VehicleClass(
            vehicle_class_code="van_16ft", label="16-foot van", capacity_cu_ft=850,
            crew_size_min=2, crew_size_max=3),
        "truck_26ft": VehicleClass(
            vehicle_class_code="truck_26ft", label="26-foot truck", capacity_cu_ft=1700,
            crew_size_min=3, crew_size_max=4),
    }
    crews = {
        "CREW-A": CrewTeam(crew_team_reference="CREW-A", crew_size=3, crew_lead="Dante Ruiz"),
        "CREW-B": CrewTeam(crew_team_reference="CREW-B", crew_size=2, crew_lead="Opal Whitfield"),
        "CREW-C": CrewTeam(crew_team_reference="CREW-C", crew_size=4, crew_lead="Hector Salinas"),
    }
    fleet = {
        "VEH-12-01": FleetVehicle(vehicle_reference="VEH-12-01",
                                  vehicle_class_code="van_12ft", label="12-foot van"),
        "VEH-16-02": FleetVehicle(vehicle_reference="VEH-16-02",
                                  vehicle_class_code="van_16ft", label="16-foot van"),
        "VEH-26-01": FleetVehicle(vehicle_reference="VEH-26-01",
                                  vehicle_class_code="truck_26ft", label="26-foot truck"),
    }
    return MainModel(
        vehicle_classes=classes,
        crew_teams=crews,
        fleet=fleet,
        rate_card=RateCard(
            labor_rate_usd_per_hour_by_crew_size={"2": 149.0, "3": 189.0, "4": 229.0},
            minimum_hours=2, included_miles=15, mileage_rate_usd_per_mile=3.25,
            long_carry_surcharge_usd=75.0,
            vehicle_fee_usd={"van_12ft": 90.0, "van_16ft": 120.0, "truck_26ft": 180.0},
        ),
        deposit_policy=DepositPolicy(base_booking_deposit_usd=300.0, date_change_fee_usd=75.0),
        storage_policy=StoragePolicy(per_night_usd=45.0, facility_code="MAD-CENTRAL"),
        reason_codes=ReasonCodes(
            change=["key_release_delayed", "key_release_window_changed",
                    "household_request", "crew_unavailable", "vehicle_unavailable"],
            cancel=["household_cancelled", "key_release_withdrawn", "unit_unavailable"],
            conflict=["vehicle_blocked", "crew_short_handed", "outside_desk_coverage"],
        ),
        key_release_statuses=["scheduled", "confirmed", "delayed", "revised", "withdrawn"],
    )


AUTHORING_POLICY = {
    "seed": [
        "/key_releases",
        "/crew_teams",
        "/fleet",
        "/vehicle_classes",
        "/rate_card",
        "/deposit_policy",
        "/storage_policy",
        "/reason_codes",
        "/key_release_statuses",
        "/bookings",
    ],
    "advance": [
        "/key_releases",
    ],
    "protected": [
        "/reservations",
        "/quotes",
        "/confirmations",
        "/events",
        "/storage_holds",
        "/booking_seq",
        "/reservation_seq",
        "/quote_seq",
        "/confirmation_seq",
        "/event_seq",
        "/bookings/*/booking_reference",
        "/bookings/*/booking_status",
        "/bookings/*/current_confirmation_version",
    ],
    "collections": {
        "/key_releases": {"key": "key_release_reference"},
        "/bookings": {"key": "booking_reference"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    mirrors = after.get("key_releases") or {}
    for ref, mirror in mirrors.items():
        if mirror.get("key_release_reference") != ref:
            raise ValueError(
                f"key_releases[{ref}].key_release_reference must equal {ref!r}")
        sup = mirror.get("superseded_by_key_release_reference")
        if sup is not None and sup not in mirrors:
            raise ValueError(
                f"key_releases[{ref}].superseded_by_key_release_reference {sup!r} is not a recorded mirror")
        if sup is not None and sup == ref:
            raise ValueError(f"key_releases[{ref}] cannot supersede itself")
        if mirror.get("status") == "delayed" and not mirror.get("delay_reason_code"):
            raise ValueError(
                f"key_releases[{ref}].delay_reason_code is required when status is delayed")
        try:
            start = _parse_hhmm(mirror.get("window_start_local") or "")
            end = _parse_hhmm(mirror.get("window_end_local") or "")
        except ValueError:
            raise ValueError(f"key_releases[{ref}] window times must be HH:MM")
        if end <= start:
            raise ValueError(
                f"key_releases[{ref}].window_end_local must be later than window_start_local")

    old_mirrors = before.get("key_releases") or {}
    for ref, old in old_mirrors.items():
        if ref not in mirrors:
            raise ValueError(f"key_releases[{ref}] is a recorded mirror and cannot be removed")
        new = mirrors[ref]
        if old.get("recorded_at") != new.get("recorded_at"):
            raise ValueError(f"key_releases[{ref}].recorded_at is immutable")

    bookings = after.get("bookings") or {}
    for ref, booking in bookings.items():
        if booking.get("booking_reference") != ref:
            raise ValueError(f"bookings[{ref}].booking_reference must equal {ref!r}")
        kr = booking.get("key_release_reference")
        if kr not in mirrors:
            raise ValueError(
                f"bookings[{ref}].key_release_reference {kr!r} is not a recorded mirror")
        cls = (after.get("vehicle_classes") or {}).get(booking.get("vehicle_class_code"))
        if cls is None:
            raise ValueError(
                f"bookings[{ref}].vehicle_class_code {booking.get('vehicle_class_code')!r} is not a known class")
        size = booking.get("crew_size")
        if not isinstance(size, int) or not (cls.get("crew_size_min") <= size <= cls.get("crew_size_max")):
            raise ValueError(
                f"bookings[{ref}].crew_size {size!r} is outside the band for {cls.get('vehicle_class_code')}")

    old_bookings = before.get("bookings") or {}
    for ref, old in old_bookings.items():
        if ref not in bookings:
            raise ValueError(f"bookings[{ref}] is a recorded booking and cannot be removed")
        new = bookings[ref]
        for field in ("booking_reference", "created_at", "booking_status",
                      "current_confirmation_version", "date_change_count"):
            if old.get(field) != new.get(field):
                raise ValueError(f"bookings[{ref}].{field} is not writable by authoring")


DATABASE_SCHEMA = [
    KeyReleaseCorrection, PriorWindow, KeyReleaseMirror, ArrivalWindow, MoveBooking,
    Reservation, CrewTeam, FleetVehicle, VehicleClass, StorageHold, MoveQuote,
    BookingConfirmationVersion, BookingEvent, RateCard, DepositPolicy, StoragePolicy,
    ReasonCodes, MainModel,
]


# ---------------------------------------------------------------- environment

class MoveDesk:
    """Two Lakes Moving's dispatch desk in Madison, Wisconsin."""

    def __init__(self, config: dict):
        if not config:
            self.config = _opening_state()
        else:
            self.config = MainModel(**config)

    # ---------------- internal helpers

    def _now(self) -> datetime:
        return _parse_dt(self.config.current_time)

    def _now_local(self) -> datetime:
        return self._now().astimezone(LOCAL_TZ)

    def _today_local(self) -> date:
        return self._now_local().date()

    def _local_time_str(self) -> str:
        return self._now_local().isoformat()

    def _within_desk_hours(self) -> bool:
        local = self._now_local()
        if local.isoweekday() not in self.config.desk_weekdays:
            return False
        minutes = local.hour * 60 + local.minute
        return _parse_hhmm(self.config.desk_open_local) <= minutes <= _parse_hhmm(self.config.desk_close_local)

    def _class_for(self, code: str) -> Optional[VehicleClass]:
        return self.config.vehicle_classes.get(code)

    def _band_ok(self, crew_size: int, vehicle_class_code: str) -> bool:
        cls = self._class_for(vehicle_class_code)
        if cls is None:
            return False
        return cls.crew_size_min <= crew_size <= cls.crew_size_max

    def _live_reservation(self, booking_reference: str) -> Optional[Reservation]:
        for res in self.config.reservations.values():
            if res.booking_reference == booking_reference and res.state == "held":
                return res
        return None

    def _booking_reservations(self, booking_reference: str) -> List[Reservation]:
        rows = [r for r in self.config.reservations.values() if r.booking_reference == booking_reference]
        rows.sort(key=lambda r: r.reservation_reference)
        return rows

    def _booking_quotes(self, booking_reference: str) -> List[MoveQuote]:
        rows = [q for q in self.config.quotes.values() if q.booking_reference == booking_reference]
        rows.sort(key=lambda q: q.quote_reference)
        return rows

    def _active_quote(self, booking_reference: str) -> Optional[MoveQuote]:
        for q in self._booking_quotes(booking_reference):
            if q.quote_status == "active":
                return q
        return None

    def _booking_versions(self, booking_reference: str) -> List[BookingConfirmationVersion]:
        rows = [v for v in self.config.confirmations.values() if v.booking_reference == booking_reference]
        rows.sort(key=lambda v: v.version)
        return rows

    def _current_version(self, booking: MoveBooking) -> Optional[BookingConfirmationVersion]:
        if booking.current_confirmation_version <= 0:
            return None
        for v in self._booking_versions(booking.booking_reference):
            if v.version == booking.current_confirmation_version:
                return v
        return None

    def _event(self, booking_reference: str, event_type: str, detail: Optional[Dict[str, str]] = None) -> BookingEvent:
        self.config.event_seq += 1
        reference = f"EV-2026-{self.config.event_seq:04d}"
        while reference in self.config.events:
            self.config.event_seq += 1
            reference = f"EV-2026-{self.config.event_seq:04d}"
        event = BookingEvent(
            event_reference=reference,
            booking_reference=booking_reference,
            event_type=event_type,
            occurred_at=self.config.current_time,
            detail=detail or {},
        )
        self.config.events[reference] = event
        return event

    def _next_booking_reference(self) -> str:
        year = self._today_local().year
        while True:
            self.config.booking_seq += 1
            candidate = f"MD-{year}-{self.config.booking_seq:04d}"
            if candidate not in self.config.bookings:
                return candidate

    def _next_reservation_reference(self) -> str:
        year = self._today_local().year
        while True:
            self.config.reservation_seq += 1
            candidate = f"RES-{year}-{self.config.reservation_seq:04d}"
            if candidate not in self.config.reservations:
                return candidate

    def _next_quote_reference(self) -> str:
        year = self._today_local().year
        while True:
            self.config.quote_seq += 1
            candidate = f"Q-{year}-{self.config.quote_seq:04d}"
            if candidate not in self.config.quotes:
                return candidate

    def _next_confirmation_reference(self) -> str:
        year = self._today_local().year
        while True:
            self.config.confirmation_seq += 1
            candidate = f"BC-{year}-{self.config.confirmation_seq:04d}"
            if candidate not in self.config.confirmations:
                return candidate

    def _hold_free(self, date_local: str, crew_size: int, vehicle_class_code: str,
                   exclude_booking_reference: Optional[str] = None) -> tuple:
        """Return (crew_team, vehicle, conflict_code)."""
        held_crews = set()
        held_vehicles = set()
        for res in self.config.reservations.values():
            if res.state != "held" or res.blocked_date_local != date_local:
                continue
            if exclude_booking_reference and res.booking_reference == exclude_booking_reference:
                continue
            held_crews.add(res.crew_team_reference)
            held_vehicles.add(res.vehicle_reference)
        crew = None
        for ref in sorted(self.config.crew_teams):
            team = self.config.crew_teams[ref]
            if team.crew_size != crew_size:
                continue
            if ref in held_crews:
                continue
            crew = team
            break
        vehicle = None
        for ref in sorted(self.config.fleet):
            veh = self.config.fleet[ref]
            if veh.vehicle_class_code != vehicle_class_code:
                continue
            if ref in held_vehicles:
                continue
            vehicle = veh
            break
        if crew is None:
            return (None, vehicle, "crew_short_handed")
        if vehicle is None:
            return (crew, None, "vehicle_blocked")
        return (crew, vehicle, None)

    def _mirror_gate_error(self, mirror: Optional[KeyReleaseMirror], field: str = "key_release_reference") -> Optional[dict]:
        if mirror is None:
            return _err("key_release_unknown",
                        "No mirrored key release with that reference.", field)
        if mirror.superseded_by_key_release_reference:
            return _err("key_release_superseded",
                        f"Key release {mirror.key_release_reference} was replaced by "
                        f"{mirror.superseded_by_key_release_reference} and no longer gates work.",
                        field)
        if mirror.status != "confirmed":
            return _err("key_release_not_confirmed",
                        f"Key release {mirror.key_release_reference} is {mirror.status}, not confirmed; "
                        "a booking may cite only a confirmed key release.", field)
        return None

    def _mismatch(self, booking: MoveBooking) -> tuple:
        mirror = self.config.key_releases.get(booking.key_release_reference)
        if mirror is None:
            return (False, "key_release_unknown")
        if mirror.superseded_by_key_release_reference:
            return (False, "key_release_superseded")
        if mirror.status != "confirmed":
            return (False, "key_release_not_confirmed")
        version = self._current_version(booking)
        if version is None:
            return (True, None)
        if version.move_date_local != mirror.local_date:
            return (False, "date_changed")
        if (version.arrival_window_local.start != mirror.window_start_local
                or version.arrival_window_local.end != mirror.window_end_local):
            return (False, "window_changed")
        return (True, None)

    def _mirror_public(self, mirror: KeyReleaseMirror, full: bool = True) -> dict:
        body = {
            "key_release_reference": mirror.key_release_reference,
            "tenancy_reference": mirror.tenancy_reference,
            "offer_version_cited": mirror.offer_version_cited,
            "status": mirror.status,
            "local_date": mirror.local_date,
            "window_start_local": mirror.window_start_local,
            "window_end_local": mirror.window_end_local,
            "unit_label": mirror.unit_label,
            "building_label": mirror.building_label,
            "access_note": mirror.access_note,
            "delay_reason_code": mirror.delay_reason_code,
            "prior_window": (mirror.prior_window.model_dump() if mirror.prior_window else None),
            "reported_at": mirror.reported_at,
            "supersedes_key_release_reference": mirror.supersedes_key_release_reference,
            "superseded_by_key_release_reference": mirror.superseded_by_key_release_reference,
        }
        if full:
            body["corrections"] = [c.model_dump() for c in mirror.corrections]
            body["recorded_at"] = mirror.recorded_at
        return body

    def _version_public(self, version: BookingConfirmationVersion) -> dict:
        return {
            "booking_confirmation_reference": version.booking_confirmation_reference,
            "booking_reference": version.booking_reference,
            "version": version.version,
            "status": version.status,
            "move_date_local": version.move_date_local,
            "arrival_window_local": version.arrival_window_local.model_dump(),
            "crew_size": version.crew_size,
            "vehicle_class_code": version.vehicle_class_code,
            "storage_hold": (version.storage_hold.model_dump() if version.storage_hold else None),
            "booking_deposit_usd": version.booking_deposit_usd,
            "quoted_total_usd": version.quoted_total_usd,
            "supersedes_version": version.supersedes_version,
            "change_reason_code": version.change_reason_code,
            "issued_at": version.issued_at,
            "superseded_at": version.superseded_at,
            "cancelled_at": version.cancelled_at,
        }

    def _reservation_public(self, res: Reservation) -> dict:
        return res.model_dump()

    def _quote_public(self, quote: MoveQuote) -> dict:
        return {
            "quote_reference": quote.quote_reference,
            "booking_reference": quote.booking_reference,
            "estimated_hours": quote.estimated_hours,
            "billed_hours": quote.billed_hours,
            "labor_rate_usd_per_hour": quote.labor_rate_usd_per_hour,
            "labor_total_usd": quote.labor_total_usd,
            "vehicle_fee_usd": quote.vehicle_fee_usd,
            "included_miles": quote.included_miles,
            "billable_miles": quote.billable_miles,
            "mileage_total_usd": quote.mileage_total_usd,
            "long_carry_surcharge_usd": quote.long_carry_surcharge_usd,
            "storage_nights": quote.storage_nights,
            "storage_per_night_usd": quote.storage_per_night_usd,
            "storage_total_usd": quote.storage_total_usd,
            "move_cost_usd": quote.move_cost_usd,
            "date_change_fee_usd": quote.date_change_fee_usd,
            "booking_deposit_usd": quote.booking_deposit_usd,
            "quoted_total_usd": quote.quoted_total_usd,
            "quote_valid_through_date": quote.quote_valid_through_date,
            "quote_status": quote.quote_status,
            "computed_at": quote.computed_at,
        }

    def _booking_public(self, booking: MoveBooking) -> dict:
        return {
            "booking_reference": booking.booking_reference,
            "household_display_name": booking.household_display_name,
            "contact_name": booking.contact_name,
            "origin_address": booking.origin_address,
            "destination_building": booking.destination_building,
            "destination_unit_label": booking.destination_unit_label,
            "requested_move_date_local": booking.requested_move_date_local,
            "arrival_window_local": booking.arrival_window_local.model_dump(),
            "crew_size": booking.crew_size,
            "vehicle_class_code": booking.vehicle_class_code,
            "key_release_reference": booking.key_release_reference,
            "booking_status": booking.booking_status,
            "current_confirmation_version": booking.current_confirmation_version,
            "date_change_count": booking.date_change_count,
            "created_at": booking.created_at,
            "updated_at": booking.updated_at,
            "cancelled_at": booking.cancelled_at,
            "cancel_reason_code": booking.cancel_reason_code,
        }

    def _booking_row(self, booking: MoveBooking) -> dict:
        match, reason = self._mismatch(booking)
        return {
            "booking_reference": booking.booking_reference,
            "household_display_name": booking.household_display_name,
            "requested_move_date_local": booking.requested_move_date_local,
            "crew_size": booking.crew_size,
            "vehicle_class_code": booking.vehicle_class_code,
            "key_release_reference": booking.key_release_reference,
            "booking_status": booking.booking_status,
            "current_confirmation_version": booking.current_confirmation_version,
            "key_release_match": match,
        }

    def _window_or_error(self, value) -> tuple:
        if not isinstance(value, dict):
            return (None, _err("invalid_window",
                               "arrival_window_local must be an object with start and end HH:MM strings.",
                               "arrival_window_local"))
        start_raw = value.get("start")
        end_raw = value.get("end")
        if not isinstance(start_raw, str) or not isinstance(end_raw, str):
            return (None, _err("invalid_window",
                               "arrival_window_local.start and .end must be HH:MM strings.",
                               "arrival_window_local"))
        try:
            start = _parse_hhmm(start_raw)
            end = _parse_hhmm(end_raw)
        except ValueError:
            return (None, _err("invalid_window",
                               "arrival_window_local.start and .end must be HH:MM strings.",
                               "arrival_window_local"))
        if end <= start:
            return (None, _err("invalid_window",
                               "arrival_window_local.end must be later than .start.",
                               "arrival_window_local"))
        if end - start != 120:
            return (None, _err("invalid_window",
                               "arrival_window_local must be a two-hour window: end minus start "
                               "must be 120 minutes.",
                               "arrival_window_local"))
        return (ArrivalWindow(start=_fmt_hhmm(start), end=_fmt_hhmm(end)), None)

    def _prior_window_or_error(self, value) -> tuple:
        if value is None:
            return (None, None)
        if not isinstance(value, dict):
            return (None, _err("invalid_prior_window",
                               "prior_window must be {local_date, window_start_local, window_end_local}.",
                               "prior_window"))
        try:
            local_date = _parse_date(str(value.get("local_date")))
            start = _fmt_hhmm(_parse_hhmm(str(value.get("window_start_local"))))
            end = _fmt_hhmm(_parse_hhmm(str(value.get("window_end_local"))))
        except (ValueError, TypeError):
            return (None, _err("invalid_prior_window",
                               "prior_window needs a YYYY-MM-DD local_date and HH:MM window times.",
                               "prior_window"))
        if _parse_hhmm(end) <= _parse_hhmm(start):
            return (None, _err("invalid_prior_window",
                               "prior_window.window_end_local must be later than window_start_local.",
                               "prior_window"))
        return (PriorWindow(local_date=local_date.isoformat(),
                            window_start_local=start,
                            window_end_local=end), None)

    def _validate_mirror_state(self, status: str, tenancy_reference: str,
                               start: str, end: str, delay_reason_code: Optional[str]) -> Optional[dict]:
        if status not in self.config.key_release_statuses:
            return _err("invalid_status", "status must be one of " +
                        ", ".join(self.config.key_release_statuses) + ".", "status")
        if _parse_hhmm(end) <= _parse_hhmm(start):
            return _err("invalid_window",
                        "window_end_local must be later than window_start_local.", "window_end_local")
        if _parse_hhmm(end) - _parse_hhmm(start) != 120:
            return _err("invalid_window",
                        "A key-release window is two hours: window_end_local minus "
                        "window_start_local must be 120 minutes.", "window_end_local")
        if status == "delayed" and not (delay_reason_code or "").strip():
            return _err("delay_reason_code_required",
                        "A delayed key release needs the building manager's delay_reason_code.",
                        "delay_reason_code")
        if status == "confirmed" and not (tenancy_reference or "").strip():
            return _err("tenancy_reference_required",
                        "A confirmed key release needs a non-empty tenancy_reference.",
                        "tenancy_reference")
        return None

    def _price(self, booking: MoveBooking, estimated_hours: float, billable_miles: float,
               long_carry: bool, storage_nights: int) -> MoveQuote:
        card = self.config.rate_card
        billed_hours = max(_dec(estimated_hours), _dec(card.minimum_hours))
        rate = _dec(card.labor_rate_usd_per_hour_by_crew_size[str(booking.crew_size)])
        labor = billed_hours * rate
        vehicle_fee = _dec(card.vehicle_fee_usd[booking.vehicle_class_code])
        mileage = _dec(billable_miles) * _dec(card.mileage_rate_usd_per_mile)
        surcharge = _dec(card.long_carry_surcharge_usd) if long_carry else Decimal("0")
        storage_total = _dec(storage_nights) * _dec(self.config.storage_policy.per_night_usd)
        move_cost = labor + vehicle_fee + mileage + surcharge + storage_total
        fee = _dec(self.config.deposit_policy.date_change_fee_usd) * _dec(booking.date_change_count)
        deposit = _dec(self.config.deposit_policy.base_booking_deposit_usd) + fee
        total = move_cost + deposit
        valid_through = self._today_local() + timedelta(days=self.config.quote_validity_days)
        self.config.quote_seq += 1
        reference = f"Q-{self._today_local().year}-{self.config.quote_seq:04d}"
        while reference in self.config.quotes:
            self.config.quote_seq += 1
            reference = f"Q-{self._today_local().year}-{self.config.quote_seq:04d}"
        quote = MoveQuote(
            quote_reference=reference,
            booking_reference=booking.booking_reference,
            estimated_hours=float(_dec(estimated_hours)),
            billed_hours=_money(billed_hours),
            labor_rate_usd_per_hour=_money(rate),
            labor_total_usd=_money(labor),
            vehicle_fee_usd=_money(vehicle_fee),
            included_miles=card.included_miles,
            billable_miles=float(_dec(billable_miles)),
            mileage_total_usd=_money(mileage),
            long_carry_surcharge_usd=_money(surcharge),
            storage_nights=storage_nights,
            storage_per_night_usd=_money(_dec(self.config.storage_policy.per_night_usd)),
            storage_total_usd=_money(storage_total),
            move_cost_usd=_money(move_cost),
            date_change_fee_usd=_money(fee),
            booking_deposit_usd=_money(deposit),
            quoted_total_usd=_money(total),
            quote_valid_through_date=valid_through.isoformat(),
            quote_status="active",
            computed_at=self.config.current_time,
            priced_move_date_local=booking.requested_move_date_local,
            priced_crew_size=booking.crew_size,
            priced_vehicle_class_code=booking.vehicle_class_code,
            priced_date_change_count=booking.date_change_count,
            long_carry_applies=long_carry,
        )
        self.config.quotes[reference] = quote
        return quote

    # ---------------- catalogue

    @tool
    def get_catalog(self) -> dict:
        """Read Two Lakes Moving's dispatch vocabularies and money policy.

        Returns the vehicle classes with their crew-size bands, the seeded crew teams and
        fleet, the rate card, deposit and date-change-fee policy, storage rate, the closed
        status and reason code sets, desk hours and the desk's current local time. Call this
        before quoting, reserving or confirming anything.

        Returns:
            dict: timezone, currency, current_local_time, desk_hours, quote_validity_days,
            vehicle_classes, crew_teams, fleet, rate_card, deposit_policy, storage_policy,
            key_release_statuses and reason_codes.
        """
        card = self.config.rate_card
        return {
            "timezone": self.config.timezone,
            "currency": self.config.currency,
            "current_local_time": self._local_time_str(),
            "desk_hours": {
                "open": self.config.desk_open_local,
                "close": self.config.desk_close_local,
                "weekdays": list(self.config.desk_weekdays),
            },
            "quote_validity_days": self.config.quote_validity_days,
            "vehicle_classes": [
                self.config.vehicle_classes[code].model_dump()
                for code in sorted(self.config.vehicle_classes)
            ],
            "crew_teams": [
                self.config.crew_teams[ref].model_dump() for ref in sorted(self.config.crew_teams)
            ],
            "fleet": [
                self.config.fleet[ref].model_dump() for ref in sorted(self.config.fleet)
            ],
            "rate_card": {
                "labor_rate_usd_per_hour_by_crew_size": dict(card.labor_rate_usd_per_hour_by_crew_size),
                "minimum_hours": card.minimum_hours,
                "included_miles": card.included_miles,
                "mileage_rate_usd_per_mile": card.mileage_rate_usd_per_mile,
                "long_carry_surcharge_usd": card.long_carry_surcharge_usd,
                "vehicle_fee_usd": dict(card.vehicle_fee_usd),
            },
            "deposit_policy": self.config.deposit_policy.model_dump(),
            "storage_policy": self.config.storage_policy.model_dump(),
            "key_release_statuses": list(self.config.key_release_statuses),
            "reason_codes": self.config.reason_codes.model_dump(),
        }

    # ---------------- key-release mirrors

    @tool
    def record_key_release_reference(
        self,
        key_release_reference: str,
        tenancy_reference: str,
        offer_version_cited: int,
        status: str,
        local_date: str,
        window_start_local: str,
        window_end_local: str,
        unit_label: str,
        building_label: str,
        reported_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        access_note: Optional[str] = None,
        delay_reason_code: Optional[str] = None,
        prior_window: Optional[Dict[str, str]] = None,
        supersedes_key_release_reference: Optional[str] = None,
    ) -> dict:
        """Mirror a key-release notice the building manager's handover desk already issued.

        The mirror is the only gate for reserving a crew and vehicle: only status 'confirmed'
        with no supersession pointer qualifies. Nothing about the key release is authored here;
        status, window and delay code are recorded exactly as reported. A confirmed notice
        needs a non-empty tenancy reference; a delayed notice needs a delay_reason_code.

        Args:
            key_release_reference: Opaque reference minted by the handover desk, e.g. 'KR-2026-0814-01'.
            tenancy_reference: Tenancy reference issued with the accepted offer.
            offer_version_cited: Numbered accepted-offer version the notice cites.
            status: scheduled, confirmed, delayed, revised or withdrawn.
            local_date: America/Chicago local date of the window, YYYY-MM-DD.
            window_start_local: Local window start, HH:MM 24-hour.
            window_end_local: Local window end, HH:MM; must be later than the start.
            unit_label: Destination unit, e.g. 'Unit 4C'.
            building_label: Destination building, e.g. 'Marquette Lofts'.
            reported_at: ISO 8601 instant the building manager reported this state, with offset;
                cannot be later than the desk's current time.
            access_note: Building access instructions reported by the building manager.
            delay_reason_code: Building manager's delay code; required when status is delayed.
            prior_window: {local_date, window_start_local, window_end_local} before a delay.
            supersedes_key_release_reference: Earlier mirror this reissued notice replaces.

        Returns:
            dict: the mirror record with corrections [] and recorded_at, or an error envelope
            with code key_release_already_recorded, key_release_unknown, invalid_status,
            invalid_window, delay_reason_code_required or tenancy_reference_required.
        """
        if not isinstance(key_release_reference, str) or not key_release_reference.strip():
            return _err("invalid_field", "key_release_reference must be a non-empty string.",
                        "key_release_reference")
        if key_release_reference in self.config.key_releases:
            return _err("key_release_already_recorded",
                        f"Key release {key_release_reference} is already on the desk; correct it "
                        "or record the reissued reference.", "key_release_reference")
        if not isinstance(status, str):
            return _err("invalid_status", "status must be a string.", "status")
        if status not in self.config.key_release_statuses:
            return _err("invalid_status", "status must be one of " +
                        ", ".join(self.config.key_release_statuses) + ".", "status")
        if not isinstance(offer_version_cited, int) or isinstance(offer_version_cited, bool) \
                or offer_version_cited < 1:
            return _err("invalid_field", "offer_version_cited must be a positive integer.",
                        "offer_version_cited")
        try:
            parsed_date = _parse_date(local_date)
        except (ValueError, TypeError):
            return _err("invalid_date", "local_date must be a YYYY-MM-DD calendar date.",
                        "local_date")
        try:
            start_minutes = _parse_hhmm(window_start_local)
            end_minutes = _parse_hhmm(window_end_local)
        except (ValueError, TypeError):
            return _err("invalid_window", "window times must be HH:MM 24-hour.",
                        "window_start_local")
        try:
            reported = _parse_dt(reported_at)
        except (ValueError, TypeError):
            return _err("invalid_reported_at",
                        "reported_at must be an ISO 8601 instant with an offset.", "reported_at")
        if reported > self._now():
            return _err("invalid_reported_at",
                        f"reported_at {reported_at} is later than the desk's current time "
                        f"{self.config.current_time}.", "reported_at")
        if not isinstance(unit_label, str) or not unit_label.strip():
            return _err("invalid_field", "unit_label must be a non-empty string.", "unit_label")
        if not isinstance(building_label, str) or not building_label.strip():
            return _err("invalid_field", "building_label must be a non-empty string.",
                        "building_label")
        if not isinstance(tenancy_reference, str):
            return _err("invalid_field", "tenancy_reference must be a string.", "tenancy_reference")
        if delay_reason_code is not None and not isinstance(delay_reason_code, str):
            return _err("invalid_field", "delay_reason_code must be a string.",
                        "delay_reason_code")
        if access_note is not None and not isinstance(access_note, str):
            return _err("invalid_field", "access_note must be a string.", "access_note")

        start_text = _fmt_hhmm(start_minutes)
        end_text = _fmt_hhmm(end_minutes)
        problem = self._validate_mirror_state(status, tenancy_reference, start_text, end_text,
                                             delay_reason_code)
        if problem is not None:
            return problem
        prior, prior_error = self._prior_window_or_error(prior_window)
        if prior_error is not None:
            return prior_error
        if supersedes_key_release_reference is not None:
            if not isinstance(supersedes_key_release_reference, str):
                return _err("invalid_field",
                            "supersedes_key_release_reference must be a string.",
                            "supersedes_key_release_reference")
            earlier = self.config.key_releases.get(supersedes_key_release_reference)
            if earlier is None:
                return _err("key_release_unknown",
                            f"No mirrored key release with reference "
                            f"{supersedes_key_release_reference} to supersede.",
                            "supersedes_key_release_reference")
            if earlier.tenancy_reference != tenancy_reference:
                return _err("tenancy_mismatch",
                            f"Key release {earlier.key_release_reference} cites tenancy "
                            f"{earlier.tenancy_reference}, not {tenancy_reference}.",
                            "tenancy_reference")

        mirror = KeyReleaseMirror(
            key_release_reference=key_release_reference,
            tenancy_reference=tenancy_reference,
            offer_version_cited=offer_version_cited,
            status=status,
            local_date=parsed_date.isoformat(),
            window_start_local=start_text,
            window_end_local=end_text,
            unit_label=unit_label,
            building_label=building_label,
            access_note=access_note,
            delay_reason_code=delay_reason_code,
            prior_window=prior,
            reported_at=reported_at,
            supersedes_key_release_reference=supersedes_key_release_reference,
            superseded_by_key_release_reference=None,
            corrections=[],
            recorded_at=self.config.current_time,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.key_releases[key_release_reference] = mirror
        if supersedes_key_release_reference is not None:
            candidate.key_releases[supersedes_key_release_reference].superseded_by_key_release_reference = \
                key_release_reference
        try:
            MainModel(**candidate.model_dump())
        except Exception as exc:  # pragma: no cover - defensive
            return _err("invalid_field", f"The key release could not be recorded: {exc}")
        self.config = candidate
        return self._mirror_public(self.config.key_releases[key_release_reference])

    @tool
    def correct_key_release_reference(
        self,
        key_release_reference: str,
        reason: str,
        status: Optional[str] = None,
        local_date: Optional[str] = None,
        window_start_local: Optional[str] = None,
        window_end_local: Optional[str] = None,
        unit_label: Optional[str] = None,
        building_label: Optional[str] = None,
        access_note: Optional[str] = None,
        tenancy_reference: Optional[str] = None,
        offer_version_cited: Optional[int] = None,
        delay_reason_code: Optional[str] = None,
        prior_window: Optional[Dict[str, str]] = None,
        reported_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> dict:
        """Repair a mirrored key-release notice, keeping the earlier values readable.

        Use for a mistyped window, unit, access note or a status the building manager has since
        reported under the same reference. Each correction appends an audit entry with its
        reason, prior and new values. Holds and confirmation versions already issued are
        untouched, so a corrected window leaves the current version mismatched until
        reschedule_move reissues it.

        Args:
            key_release_reference: The mirror to correct, from record_key_release_reference or
                list_key_release_references.
            reason: Why the mirror is being corrected; retained in the audit history.
            status: Corrected reported status: scheduled, confirmed, delayed, revised or withdrawn.
            local_date: Corrected local date, YYYY-MM-DD.
            window_start_local: Corrected window start, HH:MM 24-hour.
            window_end_local: Corrected window end, HH:MM 24-hour.
            unit_label: Corrected destination unit label.
            building_label: Corrected destination building label.
            access_note: Corrected building access note.
            tenancy_reference: Corrected tenancy reference.
            offer_version_cited: Corrected accepted-offer version cited.
            delay_reason_code: Corrected delay code; required when the resulting status is delayed.
            prior_window: Corrected prior window {local_date, window_start_local, window_end_local}.
            reported_at: Corrected ISO 8601 instant the building manager reported this state.

        Returns:
            dict: the updated mirror with its corrections history, or an error envelope with code
            key_release_unknown, key_release_superseded, invalid_field, invalid_status,
            invalid_window, invalid_date or delay_reason_code_required.
        """
        mirror = self.config.key_releases.get(key_release_reference)
        if mirror is None:
            return _err("key_release_unknown",
                        f"No mirrored key release with reference {key_release_reference}.",
                        "key_release_reference")
        if mirror.superseded_by_key_release_reference:
            return _err("key_release_superseded",
                        f"Key release {key_release_reference} was replaced by "
                        f"{mirror.superseded_by_key_release_reference} and can no longer be "
                        "corrected; record the reissued reference instead.",
                        "key_release_reference")
        if not isinstance(reason, str) or not reason.strip():
            return _err("invalid_field", "reason must be a non-empty string.", "reason")

        updates: Dict[str, Optional[str]] = {}
        if status is not None:
            if not isinstance(status, str) or status not in self.config.key_release_statuses:
                return _err("invalid_status", "status must be one of " +
                            ", ".join(self.config.key_release_statuses) + ".", "status")
            updates["status"] = status
        if local_date is not None:
            try:
                updates["local_date"] = _parse_date(local_date).isoformat()
            except (ValueError, TypeError):
                return _err("invalid_date", "local_date must be a YYYY-MM-DD calendar date.",
                            "local_date")
        for field, value in (("window_start_local", window_start_local),
                             ("window_end_local", window_end_local)):
            if value is not None:
                try:
                    updates[field] = _fmt_hhmm(_parse_hhmm(value))
                except (ValueError, TypeError):
                    return _err("invalid_window", f"{field} must be HH:MM 24-hour.", field)
        for field, value in (("unit_label", unit_label), ("building_label", building_label)):
            if value is not None:
                if not isinstance(value, str) or not value.strip():
                    return _err("invalid_field", f"{field} must be a non-empty string.", field)
                updates[field] = value
        if access_note is not None:
            if not isinstance(access_note, str):
                return _err("invalid_field", "access_note must be a string.", "access_note")
            updates["access_note"] = access_note
        if tenancy_reference is not None:
            if not isinstance(tenancy_reference, str):
                return _err("invalid_field", "tenancy_reference must be a string.",
                            "tenancy_reference")
            updates["tenancy_reference"] = tenancy_reference
        if offer_version_cited is not None:
            if not isinstance(offer_version_cited, int) or isinstance(offer_version_cited, bool) \
                    or offer_version_cited < 1:
                return _err("invalid_field", "offer_version_cited must be a positive integer.",
                            "offer_version_cited")
            updates["offer_version_cited"] = str(offer_version_cited)
        if delay_reason_code is not None:
            if not isinstance(delay_reason_code, str):
                return _err("invalid_field", "delay_reason_code must be a string.",
                            "delay_reason_code")
            updates["delay_reason_code"] = delay_reason_code
        if reported_at is not None:
            try:
                reported = _parse_dt(reported_at)
            except (ValueError, TypeError):
                return _err("invalid_reported_at",
                            "reported_at must be an ISO 8601 instant with an offset.",
                            "reported_at")
            if reported > self._now():
                return _err("invalid_reported_at",
                            f"reported_at {reported_at} is later than the desk's current time "
                            f"{self.config.current_time}.", "reported_at")
            updates["reported_at"] = reported_at
        prior, prior_error = self._prior_window_or_error(prior_window)
        if prior_error is not None:
            return prior_error
        if prior is not None:
            updates["prior_window"] = None  # handled below
        if not updates and prior is None:
            return _err("invalid_field",
                        "Supply at least one field to correct (for example window_start_local, "
                        "unit_label or status).", "reason")

        candidate = self.config.model_copy(deep=True)
        target = candidate.key_releases[key_release_reference]
        prior_values: Dict[str, Optional[str]] = {}
        new_values: Dict[str, Optional[str]] = {}
        for field, value in updates.items():
            if field == "prior_window":
                continue
            old = getattr(target, field)
            prior_values[field] = None if old is None else str(old)
            new_values[field] = None if value is None else str(value)
            if field == "offer_version_cited":
                setattr(target, field, int(str(value)))
            else:
                setattr(target, field, value)
        if prior is not None:
            old_prior = target.prior_window.model_dump() if target.prior_window else None
            prior_values["prior_window"] = (
                None if old_prior is None
                else f"{old_prior['local_date']} {old_prior['window_start_local']}-"
                     f"{old_prior['window_end_local']}")
            new_values["prior_window"] = (
                f"{prior.local_date} {prior.window_start_local}-{prior.window_end_local}")
            target.prior_window = prior

        problem = self._validate_mirror_state(target.status, target.tenancy_reference,
                                              target.window_start_local, target.window_end_local,
                                              target.delay_reason_code)
        if problem is not None:
            return problem
        target.corrections.append(KeyReleaseCorrection(
            corrected_at=self.config.current_time,
            reason=reason,
            prior_values=prior_values,
            new_values=new_values,
        ))
        try:
            MainModel(**candidate.model_dump())
        except Exception as exc:  # pragma: no cover - defensive
            return _err("invalid_field", f"The correction could not be applied: {exc}")
        self.config = candidate
        return self._mirror_public(self.config.key_releases[key_release_reference])

    @tool
    def get_key_release_reference(self, key_release_reference: str) -> dict:
        """Read one mirrored key-release notice in full.

        Returns the status, date, window, unit, access note, delay code, prior window,
        supersession pointer and correction history, so the coordinator can see whether it
        currently gates a reservation. Reading changes nothing.

        Args:
            key_release_reference: The mirrored reference to read, e.g. 'KR-2026-0814-01'.

        Returns:
            dict: the complete mirror record, or an error envelope with code key_release_unknown.
        """
        mirror = self.config.key_releases.get(key_release_reference)
        if mirror is None:
            return _err("key_release_unknown",
                        f"No mirrored key release with reference {key_release_reference}.",
                        "key_release_reference")
        return self._mirror_public(mirror)

    @tool
    def list_key_release_references(
        self,
        status: Optional[str] = None,
        include_superseded: bool = False,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List the key-release notices already mirrored on the desk.

        Newest reported notice first, so a coordinator can pick the confirmed reference a new
        move booking should cite.

        Args:
            status: Return only mirrors in this reported status: scheduled, confirmed, delayed,
                revised or withdrawn.
            include_superseded: Include mirrors already replaced by a reissued reference;
                default false.
            limit: Page size, default 20, maximum 100.
            offset: Number of rows to skip, default 0.

        Returns:
            dict: items (reference, tenancy, offer version, status, date, window, unit, building,
            delay code, supersession pointer) plus total, limit, offset and has_more.
        """
        if status is not None and status not in self.config.key_release_statuses:
            return _err("invalid_status", "status must be one of " +
                        ", ".join(self.config.key_release_statuses) + ".", "status")
        if not isinstance(include_superseded, bool):
            return _err("invalid_field", "include_superseded must be a boolean.",
                        "include_superseded")
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 100:
            return _err("invalid_field", "limit must be an integer between 1 and 100.", "limit")
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return _err("invalid_field", "offset must be a non-negative integer.", "offset")
        rows = list(self.config.key_releases.values())
        if status is not None:
            rows = [m for m in rows if m.status == status]
        if not include_superseded:
            rows = [m for m in rows if not m.superseded_by_key_release_reference]
        rows.sort(key=lambda m: (_parse_dt(m.reported_at), m.key_release_reference), reverse=True)
        total = len(rows)
        page = rows[offset:offset + limit]
        items = []
        for mirror in page:
            body = self._mirror_public(mirror, full=False)
            body.pop("supersedes_key_release_reference", None)
            items.append(body)
        return {
            "items": items,
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": offset + limit < total,
        }

    def _storage_hold_for(self, move_date_local: str, nights: int) -> Optional[StorageHold]:
        if nights <= 0:
            return None
        end = _parse_date(move_date_local)
        start = end - timedelta(days=nights)
        per_night = _dec(self.config.storage_policy.per_night_usd)
        return StorageHold(
            hold_start_date=start.isoformat(),
            hold_end_date=end.isoformat(),
            nights=nights,
            facility_code=self.config.storage_policy.facility_code,
            per_night_usd=_money(per_night),
            total_usd=_money(per_night * _dec(nights)),
        )

    # ---------------- bookings

    @tool
    def create_move_booking(
        self,
        key_release_reference: str,
        household_display_name: str,
        contact_name: str,
        origin_address: str,
        requested_move_date_local: str,
        arrival_window_local: Dict[str, str],
        crew_size: int,
        vehicle_class_code: str,
    ) -> dict:
        """Open Two Lakes Moving's case for a household against a confirmed key-release reference.

        The destination building and unit are copied from the cited notice, not supplied by the
        caller. The booking must be quoted and reserved before a confirmation can be issued.

        Args:
            key_release_reference: Confirmed key-release mirror to cite, from
                list_key_release_references or get_key_release_reference.
            household_display_name: Household-safe label used in every read and confirmation,
                e.g. 'Alvarado household'.
            contact_name: Named contact at the origin, e.g. 'Marisol Alvarado'.
            origin_address: Current Madison residence the crew loads at.
            requested_move_date_local: America/Chicago local load date, YYYY-MM-DD; a weekday, not
                before today and not before the key-release date.
            arrival_window_local: Two-hour local arrival window {start, end} as HH:MM 24-hour
                strings, e.g. {"start": "10:00", "end": "12:00"}.
            crew_size: Movers requested: 2, 3 or 4, within the band of the vehicle class.
            vehicle_class_code: Vehicle class requested: van_12ft, van_16ft or truck_26ft.

        Returns:
            dict: the full booking with booking_reference, destination copied from the notice,
            booking_status open, current_confirmation_version 0 and date_change_count 0, or an
            error envelope (key_release_not_confirmed, key_release_superseded,
            crew_size_band_mismatch, move_date_before_key_release, outside_desk_coverage,
            invalid_window).
        """
        for field, value in (("household_display_name", household_display_name),
                             ("contact_name", contact_name),
                             ("origin_address", origin_address)):
            if not isinstance(value, str) or not value.strip():
                return _err("invalid_field", f"{field} must be a non-empty string.", field)
        if not isinstance(key_release_reference, str):
            return _err("invalid_field", "key_release_reference must be a string.",
                        "key_release_reference")
        mirror = self.config.key_releases.get(key_release_reference)
        gate = self._mirror_gate_error(mirror)
        if gate is not None:
            return gate
        if not isinstance(vehicle_class_code, str) or self._class_for(vehicle_class_code) is None:
            return _err("invalid_field",
                        "vehicle_class_code must be one of " +
                        ", ".join(sorted(self.config.vehicle_classes)) + ".",
                        "vehicle_class_code")
        if not isinstance(crew_size, int) or isinstance(crew_size, bool):
            return _err("invalid_field", "crew_size must be an integer.", "crew_size")
        if not self._band_ok(crew_size, vehicle_class_code):
            cls = self._class_for(vehicle_class_code)
            return _err("crew_size_band_mismatch",
                        f"crew_size {crew_size} is outside the "
                        f"{cls.crew_size_min}-{cls.crew_size_max} band for {vehicle_class_code}.",
                        "crew_size")
        try:
            move_date = _parse_date(requested_move_date_local)
        except (ValueError, TypeError):
            return _err("invalid_date",
                        "requested_move_date_local must be a YYYY-MM-DD calendar date.",
                        "requested_move_date_local")
        if move_date.isoweekday() not in self.config.desk_weekdays:
            return _err("outside_desk_coverage",
                        f"{move_date.isoformat()} is a weekend; holds and confirmations cover "
                        "Monday-Friday dates only.", "requested_move_date_local")
        if move_date < self._today_local():
            return _err("outside_desk_coverage",
                        f"{move_date.isoformat()} is before today's local date "
                        f"{self._today_local().isoformat()}.", "requested_move_date_local")
        if move_date < _parse_date(mirror.local_date):
            return _err("move_date_before_key_release",
                        f"The move date {move_date.isoformat()} is before the cited key release "
                        f"date {mirror.local_date}; keys must arrive first.",
                        "requested_move_date_local")
        window, window_error = self._window_or_error(arrival_window_local)
        if window_error is not None:
            return window_error

        candidate = self.config.model_copy(deep=True)
        previous = self.config
        self.config = candidate
        reference = self._next_booking_reference()
        now = self.config.current_time
        booking = MoveBooking(
            booking_reference=reference,
            household_display_name=household_display_name,
            contact_name=contact_name,
            origin_address=origin_address,
            destination_building=mirror.building_label,
            destination_unit_label=mirror.unit_label,
            requested_move_date_local=move_date.isoformat(),
            arrival_window_local=window,
            crew_size=crew_size,
            vehicle_class_code=vehicle_class_code,
            key_release_reference=key_release_reference,
            booking_status="open",
            current_confirmation_version=0,
            date_change_count=0,
            created_at=now,
            updated_at=now,
            cancelled_at=None,
            cancel_reason_code=None,
        )
        candidate.bookings[reference] = booking
        try:
            MainModel(**candidate.model_dump())
        except Exception as exc:  # pragma: no cover - defensive
            self.config = previous
            return _err("invalid_field", f"The booking could not be created: {exc}")
        self.config = candidate
        self._event(reference, "booking_created", {
            "key_release_reference": key_release_reference,
            "move_date_local": move_date.isoformat(),
        })
        return self._booking_public(self.config.bookings[reference])

    @tool
    def check_availability(
        self,
        date_local: str,
        crew_size: int,
        vehicle_class_code: str,
        exclude_booking_reference: Optional[str] = None,
    ) -> dict:
        """Test whether a crew team and a vehicle are free on a local date before holding anything.

        Pure read: reserves nothing and records nothing. A coded conflict is a successful read of
        the constraint, not a refusal; the desk never substitutes a smaller crew or another
        vehicle class.

        Args:
            date_local: America/Chicago local date to test, YYYY-MM-DD.
            crew_size: Movers needed: 2, 3 or 4, within the band of the vehicle class.
            vehicle_class_code: Vehicle class needed: van_12ft, van_16ft or truck_26ft.
            exclude_booking_reference: Booking whose own live hold should not count against this
                date, used before rescheduling it.

        Returns:
            dict: date_local, crew_size, vehicle_class_code, available, the crew_team_reference
            and vehicle_reference that would be held, conflict_code (vehicle_blocked,
            crew_short_handed or outside_desk_coverage) and checked_at.
        """
        if not isinstance(vehicle_class_code, str) or self._class_for(vehicle_class_code) is None:
            return _err("invalid_field",
                        "vehicle_class_code must be one of " +
                        ", ".join(sorted(self.config.vehicle_classes)) + ".",
                        "vehicle_class_code")
        if not isinstance(crew_size, int) or isinstance(crew_size, bool):
            return _err("invalid_field", "crew_size must be an integer.", "crew_size")
        if not self._band_ok(crew_size, vehicle_class_code):
            cls = self._class_for(vehicle_class_code)
            return _err("crew_size_band_mismatch",
                        f"crew_size {crew_size} is outside the "
                        f"{cls.crew_size_min}-{cls.crew_size_max} band for {vehicle_class_code}.",
                        "crew_size")
        try:
            target = _parse_date(date_local)
        except (ValueError, TypeError):
            return _err("invalid_date", "date_local must be a YYYY-MM-DD calendar date.",
                        "date_local")
        if exclude_booking_reference is not None and not isinstance(exclude_booking_reference, str):
            return _err("invalid_field",
                        "exclude_booking_reference must be a string.",
                        "exclude_booking_reference")
        if target.isoweekday() not in self.config.desk_weekdays or target < self._today_local():
            return {
                "date_local": target.isoformat(),
                "crew_size": crew_size,
                "vehicle_class_code": vehicle_class_code,
                "available": False,
                "crew_team_reference": None,
                "vehicle_reference": None,
                "conflict_code": "outside_desk_coverage",
                "checked_at": self.config.current_time,
            }
        crew, vehicle, conflict = self._hold_free(
            target.isoformat(), crew_size, vehicle_class_code, exclude_booking_reference)
        return {
            "date_local": target.isoformat(),
            "crew_size": crew_size,
            "vehicle_class_code": vehicle_class_code,
            "available": conflict is None,
            "crew_team_reference": crew.crew_team_reference if crew else None,
            "vehicle_reference": vehicle.vehicle_reference if vehicle else None,
            "conflict_code": conflict,
            "checked_at": self.config.current_time,
        }

    @tool
    def quote_move(
        self,
        booking_reference: str,
        estimated_hours: float,
        billable_miles: Optional[float] = None,
        long_carry_surcharge_applies: Optional[bool] = None,
        storage_nights: Optional[int] = None,
    ) -> dict:
        """Price a booking from the published rate card before holding a crew.

        Labour is billed at the crew-size hourly rate with the two-hour floor, plus the vehicle
        fee, mileage beyond the included radius, any long-carry surcharge and storage nights. The
        booking deposit is USD 300 plus USD 75 for each confirmed move-date change already
        recorded. Refused once a confirmation version exists, because issued totals are then
        restated only by reschedule_move.

        Args:
            booking_reference: The booking to price, from create_move_booking or
                list_move_bookings.
            estimated_hours: Estimated load-and-unload hours, greater than 0; billed at the
                two-hour minimum when below it.
            billable_miles: Miles beyond the 15 included, charged at USD 3.25 per mile; default 0.
            long_carry_surcharge_applies: Whether the USD 75 stair or long-carry surcharge
                applies; default false.
            storage_nights: Nights of storage to hold and price, 0-14; default 0 means no hold.

        Returns:
            dict: the quote with quote_reference, its cost lines, booking_deposit_usd,
            quoted_total_usd, quote_valid_through_date and quote_status active, or an error
            envelope (booking_unknown, booking_cancelled, booking_already_confirmed).
        """
        booking = self.config.bookings.get(booking_reference)
        if booking is None:
            return _err("booking_unknown", f"No booking with reference {booking_reference}.",
                        "booking_reference")
        if booking.booking_status == "cancelled":
            return _err("booking_cancelled",
                        f"Booking {booking_reference} is cancelled; a later move needs a new "
                        "booking.", "booking_reference")
        if booking.current_confirmation_version > 0:
            return _err("booking_already_confirmed",
                        f"Booking {booking_reference} has issued confirmation version "
                        f"{booking.current_confirmation_version}; its totals are restated only by "
                        "reschedule_move.", "booking_reference")
        if not isinstance(estimated_hours, (int, float)) or isinstance(estimated_hours, bool):
            return _err("invalid_field", "estimated_hours must be a number.", "estimated_hours")
        if estimated_hours != estimated_hours or estimated_hours in (float("inf"), float("-inf")):
            return _err("invalid_field", "estimated_hours must be finite.", "estimated_hours")
        if estimated_hours <= 0:
            return _err("invalid_field", "estimated_hours must be greater than 0.",
                        "estimated_hours")
        miles = 0.0 if billable_miles is None else billable_miles
        if not isinstance(miles, (int, float)) or isinstance(miles, bool):
            return _err("invalid_field", "billable_miles must be a number.", "billable_miles")
        if miles != miles or miles in (float("inf"), float("-inf")) or miles < 0:
            return _err("invalid_field", "billable_miles must be a finite number of 0 or more.",
                        "billable_miles")
        long_carry = False if long_carry_surcharge_applies is None else long_carry_surcharge_applies
        if not isinstance(long_carry, bool):
            return _err("invalid_field", "long_carry_surcharge_applies must be a boolean.",
                        "long_carry_surcharge_applies")
        nights = 0 if storage_nights is None else storage_nights
        if not isinstance(nights, int) or isinstance(nights, bool) or nights < 0 or nights > 14:
            return _err("invalid_field", "storage_nights must be an integer between 0 and 14.",
                        "storage_nights")

        previous = self.config
        candidate = self.config.model_copy(deep=True)
        self.config = candidate
        try:
            for other in candidate.quotes.values():
                if other.booking_reference == booking_reference and other.quote_status == "active":
                    other.quote_status = "superseded"
            quote = self._price(candidate.bookings[booking_reference], float(estimated_hours),
                                float(miles), long_carry, nights)
            hold = self._storage_hold_for(candidate.bookings[booking_reference]
                                          .requested_move_date_local, nights)
            if hold is None:
                candidate.storage_holds.pop(booking_reference, None)
            else:
                candidate.storage_holds[booking_reference] = hold
            MainModel(**candidate.model_dump())
        except Exception as exc:
            self.config = previous
            return _err("invalid_field", f"The quote could not be computed: {exc}")
        self._event(booking_reference, "quote_computed", {
            "quote_reference": quote.quote_reference,
            "quoted_total_usd": f"{quote.quoted_total_usd:.2f}",
        })
        return self._quote_public(quote)

    @tool
    def update_move_booking(
        self,
        booking_reference: str,
        reason: str,
        household_display_name: Optional[str] = None,
        contact_name: Optional[str] = None,
        origin_address: Optional[str] = None,
        requested_move_date_local: Optional[str] = None,
        arrival_window_local: Optional[Dict[str, str]] = None,
        crew_size: Optional[int] = None,
        vehicle_class_code: Optional[str] = None,
        key_release_reference: Optional[str] = None,
    ) -> dict:
        """Correct a booking's own header, including a typo fix on a confirmed booking.

        Before any confirmation version exists, a change of move date, crew size, vehicle class
        or cited key release releases the live crew and vehicle hold and returns the booking to
        open, so it must be re-quoted and re-reserved; a change of household label, contact name,
        origin or arrival window keeps the hold. Once a version is issued, only the household
        label, contact name and origin may still be corrected: that non-priced typo fix appends an
        audit event and issues no new version, while any consequential change is refused and must
        go through reschedule_move. Any active quote whose priced terms no longer match is marked
        superseded.

        Args:
            booking_reference: The booking to correct.
            reason: Why the header is being corrected; retained in the audit trail.
            household_display_name: Corrected household-safe label.
            contact_name: Corrected named contact at the origin.
            origin_address: Corrected origin address.
            requested_move_date_local: Corrected local load date, YYYY-MM-DD; releases the hold.
            arrival_window_local: Corrected arrival window {start, end} as HH:MM strings.
            crew_size: Corrected crew size 2, 3 or 4 within the vehicle class band; releases the
                hold.
            vehicle_class_code: Corrected vehicle class: van_12ft, van_16ft or truck_26ft;
                releases the hold.
            key_release_reference: Corrected confirmed key-release mirror to cite; releases the
                hold.

        Returns:
            dict: the updated booking plus active_quote, or an error envelope (booking_unknown,
            booking_already_confirmed, booking_cancelled, invalid_field, crew_size_band_mismatch,
            outside_desk_coverage, move_date_before_key_release, key_release_not_confirmed,
            key_release_superseded, invalid_window).
        """
        booking = self.config.bookings.get(booking_reference)
        if booking is None:
            return _err("booking_unknown", f"No booking with reference {booking_reference}.",
                        "booking_reference")
        if booking.booking_status == "cancelled":
            return _err("booking_cancelled",
                        f"Booking {booking_reference} is cancelled; a later move needs a new "
                        "booking.", "booking_reference")
        if not isinstance(reason, str) or not reason.strip():
            return _err("invalid_field", "reason must be a non-empty string.", "reason")
        descriptive_only = (requested_move_date_local is None
                            and arrival_window_local is None
                            and crew_size is None
                            and vehicle_class_code is None
                            and key_release_reference is None)
        if booking.current_confirmation_version > 0 and not descriptive_only:
            return _err("booking_already_confirmed",
                        f"Booking {booking_reference} has confirmation version "
                        f"{booking.current_confirmation_version}; only the household label, "
                        "contact name and origin may still be corrected here — a consequential "
                        "change must be rescheduled.", "booking_reference")

        candidate = self.config.model_copy(deep=True)
        target = candidate.bookings[booking_reference]
        prior: Dict[str, str] = {}
        supplied = False

        for field, value in (("household_display_name", household_display_name),
                             ("contact_name", contact_name),
                             ("origin_address", origin_address)):
            if value is None:
                continue
            if not isinstance(value, str) or not value.strip():
                return _err("invalid_field", f"{field} must be a non-empty string.", field)
            prior[field] = str(getattr(target, field))
            setattr(target, field, value)
            supplied = True

        if arrival_window_local is not None:
            window, window_error = self._window_or_error(arrival_window_local)
            if window_error is not None:
                return window_error
            prior["arrival_window_local"] = (
                f"{target.arrival_window_local.start}-{target.arrival_window_local.end}")
            target.arrival_window_local = window
            supplied = True

        release_hold = False
        new_class = vehicle_class_code if vehicle_class_code is not None else target.vehicle_class_code
        new_crew = crew_size if crew_size is not None else target.crew_size
        new_date_text = (requested_move_date_local if requested_move_date_local is not None
                         else target.requested_move_date_local)
        new_key_reference = (key_release_reference if key_release_reference is not None
                             else target.key_release_reference)

        if vehicle_class_code is not None:
            if not isinstance(vehicle_class_code, str) or self._class_for(vehicle_class_code) is None:
                return _err("invalid_field",
                            "vehicle_class_code must be one of " +
                            ", ".join(sorted(self.config.vehicle_classes)) + ".",
                            "vehicle_class_code")
        if crew_size is not None:
            if not isinstance(crew_size, int) or isinstance(crew_size, bool):
                return _err("invalid_field", "crew_size must be an integer.", "crew_size")
        if not self._band_ok(new_crew, new_class):
            cls = self._class_for(new_class)
            return _err("crew_size_band_mismatch",
                        f"crew_size {new_crew} is outside the "
                        f"{cls.crew_size_min}-{cls.crew_size_max} band for {new_class}.",
                        "crew_size")

        date_changed = new_date_text != target.requested_move_date_local
        key_changed = new_key_reference != target.key_release_reference
        mirror = self.config.key_releases.get(new_key_reference)
        if key_changed or target.current_confirmation_version == 0:
            gate = self._mirror_gate_error(mirror)
            if gate is not None:
                return gate
        elif mirror is None:
            return _err("key_release_unknown",
                        f"No mirrored key release with reference {new_key_reference}.",
                        "key_release_reference")
        if date_changed:
            try:
                move_date = _parse_date(new_date_text)
            except (ValueError, TypeError):
                return _err("invalid_date",
                            "requested_move_date_local must be a YYYY-MM-DD calendar date.",
                            "requested_move_date_local")
            if move_date.isoweekday() not in self.config.desk_weekdays:
                return _err("outside_desk_coverage",
                            f"{move_date.isoformat()} is a weekend; holds and confirmations cover "
                            "Monday-Friday dates only.", "requested_move_date_local")
            if move_date < self._today_local():
                return _err("outside_desk_coverage",
                            f"{move_date.isoformat()} is before today's local date "
                            f"{self._today_local().isoformat()}.", "requested_move_date_local")
            if move_date < _parse_date(mirror.local_date):
                return _err("move_date_before_key_release",
                            f"The move date {move_date.isoformat()} is before the cited key "
                            f"release date {mirror.local_date}; keys must arrive first.",
                            "requested_move_date_local")

        if date_changed:
            prior["requested_move_date_local"] = target.requested_move_date_local
            target.requested_move_date_local = move_date.isoformat()
            release_hold = True
            supplied = True
        if crew_size is not None and crew_size != target.crew_size:
            prior["crew_size"] = str(target.crew_size)
            target.crew_size = crew_size
            release_hold = True
            supplied = True
        if vehicle_class_code is not None and vehicle_class_code != target.vehicle_class_code:
            prior["vehicle_class_code"] = target.vehicle_class_code
            target.vehicle_class_code = vehicle_class_code
            release_hold = True
            supplied = True
        if key_changed:
            prior["key_release_reference"] = target.key_release_reference
            target.key_release_reference = new_key_reference
            target.destination_building = mirror.building_label
            target.destination_unit_label = mirror.unit_label
            release_hold = True
            supplied = True

        if not supplied:
            return _err("invalid_field",
                        "Supply at least one field to correct (for example contact_name, "
                        "arrival_window_local or crew_size).", "reason")

        now = self.config.current_time
        target.updated_at = now
        if release_hold:
            for res in candidate.reservations.values():
                if res.booking_reference == booking_reference and res.state == "held":
                    res.state = "released"
                    res.released_at = now
            if target.booking_status == "reserved":
                target.booking_status = "open"
        for quote in candidate.quotes.values():
            if quote.booking_reference != booking_reference or quote.quote_status != "active":
                continue
            if (quote.priced_move_date_local != target.requested_move_date_local
                    or quote.priced_crew_size != target.crew_size
                    or quote.priced_vehicle_class_code != target.vehicle_class_code
                    or quote.priced_date_change_count != target.date_change_count):
                quote.quote_status = "superseded"
        try:
            MainModel(**candidate.model_dump())
        except Exception as exc:  # pragma: no cover - defensive
            return _err("invalid_field", f"The correction could not be applied: {exc}")
        self.config = candidate
        detail = {"reason": reason}
        for key in sorted(prior):
            detail[f"prior_{key}"] = prior[key]
        self._event(booking_reference, "booking_corrected", detail)
        body = self._booking_public(self.config.bookings[booking_reference])
        quote = self._active_quote(booking_reference)
        body["active_quote"] = self._quote_public(quote) if quote else None
        return body

    def _quote_matches(self, quote: MoveQuote, booking: MoveBooking) -> bool:
        hold = self.config.storage_holds.get(booking.booking_reference)
        nights = hold.nights if hold else 0
        return (quote.priced_move_date_local == booking.requested_move_date_local
                and quote.priced_crew_size == booking.crew_size
                and quote.priced_vehicle_class_code == booking.vehicle_class_code
                and quote.priced_date_change_count == booking.date_change_count
                and quote.storage_nights == nights)

    def _confirmation_key(self, series: str, version: int) -> str:
        return f"{series}:v{version}"

    def _series_for(self, booking_reference: str) -> Optional[str]:
        versions = self._booking_versions(booking_reference)
        if not versions:
            return None
        return versions[0].booking_confirmation_reference

    @tool
    def reserve_crew_and_vehicle(self, booking_reference: str) -> dict:
        """Hold one crew team and one vehicle for the booking's move date.

        Re-checks the key-release gate, requires an unexpired active quote that matches the
        booking's current date, crew size, vehicle class, storage nights and date-change count,
        and refuses with a coded conflict rather than substituting a smaller crew or another
        vehicle class. Holding is the step that makes a confirmation possible.

        Args:
            booking_reference: The booking to hold resources for, from create_move_booking or
                list_move_bookings.

        Returns:
            dict: booking, reservation (crew team, crew lead, crew size, vehicle, blocked date,
            state held) and active_quote, or an error envelope (booking_unknown, booking_cancelled,
            booking_already_confirmed, key_release_not_confirmed, key_release_superseded,
            quote_missing, quote_stale, outside_desk_coverage, crew_short_handed,
            vehicle_blocked).
        """
        booking = self.config.bookings.get(booking_reference)
        if booking is None:
            return _err("booking_unknown", f"No booking with reference {booking_reference}.",
                        "booking_reference")
        if booking.booking_status == "cancelled":
            return _err("booking_cancelled",
                        f"Booking {booking_reference} is cancelled; a later move needs a new "
                        "booking.", "booking_reference")
        if booking.current_confirmation_version > 0:
            return _err("booking_already_confirmed",
                        f"Booking {booking_reference} has confirmation version "
                        f"{booking.current_confirmation_version}; its live hold is already in "
                        "place and changes go through reschedule_move.", "booking_reference")
        gate = self._mirror_gate_error(
            self.config.key_releases.get(booking.key_release_reference))
        if gate is not None:
            return gate
        quote = self._active_quote(booking_reference)
        if quote is None:
            return _err("quote_missing",
                        f"Booking {booking_reference} has no active quote; compute one with "
                        "quote_move before reserving.", "booking_reference")
        if quote.quote_valid_through_date < self._today_local().isoformat():
            return _err("quote_stale",
                        f"Quote {quote.quote_reference} expired on "
                        f"{quote.quote_valid_through_date}; recompute it with quote_move.",
                        "booking_reference")
        if not self._quote_matches(quote, booking):
            return _err("quote_stale",
                        f"Quote {quote.quote_reference} prices different terms than the booking's "
                        "current date, crew size, vehicle class or storage; recompute it with "
                        "quote_move.", "booking_reference")
        try:
            move_date = _parse_date(booking.requested_move_date_local)
        except ValueError:
            return _err("outside_desk_coverage",
                        f"Move date {booking.requested_move_date_local} is not a calendar date.",
                        "booking_reference")
        if move_date.isoweekday() not in self.config.desk_weekdays or move_date < self._today_local():
            return _err("outside_desk_coverage",
                        f"{move_date.isoformat()} is a weekend or in the past; holds cover "
                        "Monday-Friday dates only.", "booking_reference")

        candidate = self.config.model_copy(deep=True)
        previous = self.config
        self.config = candidate
        try:
            crew, vehicle, conflict = self._hold_free(
                move_date.isoformat(), booking.crew_size, booking.vehicle_class_code,
                booking_reference)
            if conflict is not None:
                self.config = previous
                if conflict == "crew_short_handed":
                    return _err("crew_short_handed",
                                f"No free {booking.crew_size}-mover crew team on "
                                f"{move_date.isoformat()}; the desk does not substitute a "
                                "smaller crew.", "booking_reference")
                return _err("vehicle_blocked",
                            f"No free {booking.vehicle_class_code} vehicle on "
                            f"{move_date.isoformat()}; the desk does not substitute another "
                            "vehicle class.", "booking_reference")
            existing = self._live_reservation(booking_reference)
            if (existing is not None and existing.blocked_date_local == move_date.isoformat()
                    and existing.crew_size == booking.crew_size
                    and existing.vehicle_class_code == booking.vehicle_class_code):
                self.config = previous
                return {
                    "booking": self._booking_public(self.config.bookings[booking_reference]),
                    "reservation": self._reservation_public(existing),
                    "active_quote": self._quote_public(quote),
                }
            now = candidate.current_time
            for res in candidate.reservations.values():
                if res.booking_reference == booking_reference and res.state == "held":
                    res.state = "released"
                    res.released_at = now
            reference = self._next_reservation_reference()
            reservation = Reservation(
                reservation_reference=reference,
                booking_reference=booking_reference,
                crew_team_reference=crew.crew_team_reference,
                crew_lead=crew.crew_lead,
                crew_size=crew.crew_size,
                vehicle_reference=vehicle.vehicle_reference,
                vehicle_class_code=vehicle.vehicle_class_code,
                blocked_date_local=move_date.isoformat(),
                state="held",
                held_at=now,
                released_at=None,
            )
            candidate.reservations[reference] = reservation
            target = candidate.bookings[booking_reference]
            target.booking_status = "reserved"
            target.updated_at = now
            MainModel(**candidate.model_dump())
        except Exception as exc:  # pragma: no cover - defensive
            self.config = previous
            return _err("invalid_field", f"The reservation could not be held: {exc}")
        self._event(booking_reference, "reservation_held", {
            "reservation_reference": reference,
            "blocked_date_local": move_date.isoformat(),
            "crew_team_reference": crew.crew_team_reference,
            "vehicle_reference": vehicle.vehicle_reference,
        })
        return {
            "booking": self._booking_public(self.config.bookings[booking_reference]),
            "reservation": self._reservation_public(reservation),
            "active_quote": self._quote_public(self.config.quotes[quote.quote_reference]),
        }

    @tool
    def issue_booking_confirmation(self, booking_reference: str) -> dict:
        """Issue booking confirmation version 1, the household-safe numbered summary.

        Requires a reserved booking with no version yet, a live crew and vehicle hold matching the
        booking, an unexpired matching quote and a still-confirmed, unsuperseded key-release
        mirror. Issuing is only possible during desk hours 08:30-17:30 Monday-Friday local.

        Args:
            booking_reference: The reserved booking to confirm, from reserve_crew_and_vehicle.

        Returns:
            dict: booking (status confirmed, current_confirmation_version 1) and confirmation
            (booking_confirmation_reference, version, move date, window, crew size, vehicle class,
            storage hold, booking deposit, quoted total, issued_at), or an error envelope
            (booking_unknown, booking_cancelled, booking_not_reserved, confirmation_already_issued,
            key_release_not_confirmed, key_release_superseded, quote_stale,
            outside_desk_coverage).
        """
        booking = self.config.bookings.get(booking_reference)
        if booking is None:
            return _err("booking_unknown", f"No booking with reference {booking_reference}.",
                        "booking_reference")
        if booking.booking_status == "cancelled":
            return _err("booking_cancelled",
                        f"Booking {booking_reference} is cancelled; a later move needs a new "
                        "booking.", "booking_reference")
        if booking.current_confirmation_version > 0:
            return _err("confirmation_already_issued",
                        f"Booking {booking_reference} already has confirmation version "
                        f"{booking.current_confirmation_version}; use reschedule_move to reissue.",
                        "booking_reference")
        reservation = self._live_reservation(booking_reference)
        if booking.booking_status != "reserved" or reservation is None:
            return _err("booking_not_reserved",
                        f"Booking {booking_reference} holds no crew and vehicle; reserve before "
                        "issuing a confirmation.", "booking_reference")
        if not self._within_desk_hours():
            return _err("outside_desk_coverage",
                        "Confirmations may be issued only 08:30-17:30 America/Chicago, "
                        "Monday-Friday.", "booking_reference")
        gate = self._mirror_gate_error(
            self.config.key_releases.get(booking.key_release_reference))
        if gate is not None:
            return gate
        if (reservation.blocked_date_local != booking.requested_move_date_local
                or reservation.crew_size != booking.crew_size
                or reservation.vehicle_class_code != booking.vehicle_class_code):
            return _err("booking_not_reserved",
                        f"The live hold {reservation.reservation_reference} does not match the "
                        "booking's date, crew size and vehicle class; reserve again.",
                        "booking_reference")
        quote = self._active_quote(booking_reference)
        if quote is None or quote.quote_valid_through_date < self._today_local().isoformat() \
                or not self._quote_matches(quote, booking):
            return _err("quote_stale",
                        f"Booking {booking_reference} needs a current quote for its exact terms; "
                        "recompute it with quote_move.", "booking_reference")

        candidate = self.config.model_copy(deep=True)
        previous = self.config
        self.config = candidate
        try:
            series = self._next_confirmation_reference()
            hold = candidate.storage_holds.get(booking_reference)
            version = BookingConfirmationVersion(
                booking_confirmation_reference=series,
                booking_reference=booking_reference,
                version=1,
                status="issued",
                move_date_local=booking.requested_move_date_local,
                arrival_window_local=booking.arrival_window_local,
                crew_size=booking.crew_size,
                vehicle_class_code=booking.vehicle_class_code,
                storage_hold=hold,
                booking_deposit_usd=quote.booking_deposit_usd,
                quoted_total_usd=quote.quoted_total_usd,
                supersedes_version=None,
                change_reason_code=None,
                issued_at=candidate.current_time,
                superseded_at=None,
                cancelled_at=None,
            )
            candidate.confirmations[self._confirmation_key(series, 1)] = version
            target = candidate.bookings[booking_reference]
            target.current_confirmation_version = 1
            target.booking_status = "confirmed"
            target.updated_at = candidate.current_time
            MainModel(**candidate.model_dump())
        except Exception as exc:  # pragma: no cover - defensive
            self.config = previous
            return _err("invalid_field", f"The confirmation could not be issued: {exc}")
        self.config = candidate
        self._event(booking_reference, "confirmation_issued", {
            "booking_confirmation_reference": series,
            "version": "1",
        })
        return {
            "booking": self._booking_public(self.config.bookings[booking_reference]),
            "confirmation": self._version_public(version),
        }

    @tool
    def reschedule_move(
        self,
        booking_reference: str,
        key_release_reference: str,
        change_reason_code: str,
        storage_nights: Optional[int] = None,
        estimated_hours: Optional[float] = None,
        billable_miles: Optional[float] = None,
        long_carry_surcharge_applies: Optional[bool] = None,
    ) -> dict:
        """Move a confirmed booking onto the building manager's reissued confirmed key release.

        The booking takes the new notice's date and window, the old crew and vehicle hold is
        released and a new one taken for the new date, the quote is restated, and the next
        numbered confirmation is issued while the earlier version stays readable as superseded.
        The USD 75 date-change fee is added only when the move date itself changes. Availability
        for the new date is verified before anything is released, so a conflict leaves the
        existing plan intact.

        Args:
            booking_reference: The confirmed booking to move, from issue_booking_confirmation.
            key_release_reference: The reissued confirmed key-release mirror carrying the new date
                and window; it must cite the same tenancy as the mirror the booking cites.
            change_reason_code: key_release_delayed, key_release_window_changed,
                household_request, crew_unavailable or vehicle_unavailable.
            storage_nights: Nights of storage to hold back from the move date, 0-14; omit to keep
                the nights already held.
            estimated_hours: Revised estimated hours; omit to keep the previous quote's estimate.
            billable_miles: Revised miles beyond the 15 included; omit to keep the previous value.
            long_carry_surcharge_applies: Whether the USD 75 surcharge applies; omit to keep the
                previous value.

        Returns:
            dict: booking, reservation, storage_hold, quote and the new confirmation version, or
            an error envelope (booking_unknown, booking_cancelled, booking_not_confirmed,
            outside_desk_coverage, key_release_not_confirmed, key_release_superseded,
            tenancy_mismatch, nothing_to_reschedule, vehicle_blocked, crew_short_handed,
            invalid_reason_code).
        """
        booking = self.config.bookings.get(booking_reference)
        if booking is None:
            return _err("booking_unknown", f"No booking with reference {booking_reference}.",
                        "booking_reference")
        if booking.booking_status == "cancelled":
            return _err("booking_cancelled",
                        f"Booking {booking_reference} is cancelled; a later move needs a new "
                        "booking.", "booking_reference")
        if booking.current_confirmation_version <= 0:
            return _err("booking_not_confirmed",
                        f"Booking {booking_reference} has no confirmation version; correct it with "
                        "update_move_booking before it is confirmed.", "booking_reference")
        if not isinstance(change_reason_code, str) or \
                change_reason_code not in self.config.reason_codes.change:
            return _err("invalid_reason_code",
                        "change_reason_code must be one of " +
                        ", ".join(self.config.reason_codes.change) + ".", "change_reason_code")
        if not self._within_desk_hours():
            return _err("outside_desk_coverage",
                        "Reschedules happen only 08:30-17:30 America/Chicago, Monday-Friday.",
                        "booking_reference")
        if not isinstance(key_release_reference, str):
            return _err("invalid_field", "key_release_reference must be a string.",
                        "key_release_reference")
        new_mirror = self.config.key_releases.get(key_release_reference)
        gate = self._mirror_gate_error(new_mirror)
        if gate is not None:
            return gate
        current_mirror = self.config.key_releases.get(booking.key_release_reference)
        current_tenancy = current_mirror.tenancy_reference if current_mirror else None
        if new_mirror.tenancy_reference != current_tenancy:
            return _err("tenancy_mismatch",
                        f"Key release {key_release_reference} cites tenancy "
                        f"{new_mirror.tenancy_reference}, not the tenancy on this booking "
                        f"({current_tenancy}).", "key_release_reference")
        current_version = self._current_version(booking)
        if current_version is None:
            return _err("booking_not_confirmed",
                        f"Booking {booking_reference} has no readable current version.",
                        "booking_reference")
        if (_parse_hhmm(new_mirror.window_end_local)
                - _parse_hhmm(new_mirror.window_start_local)) != 120:
            return _err("invalid_window",
                        "The reissued key-release window must be a two-hour window.",
                        "key_release_reference")
        new_window = ArrivalWindow(start=new_mirror.window_start_local,
                                   end=new_mirror.window_end_local)
        date_changed = current_version.move_date_local != new_mirror.local_date
        window_changed = (current_version.arrival_window_local.start != new_window.start
                          or current_version.arrival_window_local.end != new_window.end)
        if not date_changed and not window_changed:
            return _err("nothing_to_reschedule",
                        f"Key release {key_release_reference} carries the same date and window as "
                        f"confirmation version {current_version.version}; nothing changes.",
                        "key_release_reference")
        try:
            new_date = _parse_date(new_mirror.local_date)
        except ValueError:
            return _err("outside_desk_coverage",
                        f"Key release date {new_mirror.local_date} is not a calendar date.",
                        "key_release_reference")
        if new_date.isoweekday() not in self.config.desk_weekdays or new_date < self._today_local():
            return _err("outside_desk_coverage",
                        f"{new_date.isoformat()} is a weekend or in the past; holds cover "
                        "Monday-Friday dates only.", "key_release_reference")

        previous_quote = self._active_quote(booking_reference)
        if previous_quote is None:
            quotes = self._booking_quotes(booking_reference)
            previous_quote = quotes[-1] if quotes else None
        hours = estimated_hours if estimated_hours is not None else (
            previous_quote.estimated_hours if previous_quote else None)
        if hours is None:
            return _err("invalid_field",
                        "estimated_hours is required because the booking has no previous quote.",
                        "estimated_hours")
        miles = billable_miles if billable_miles is not None else (
            previous_quote.billable_miles if previous_quote else 0.0)
        surcharge = long_carry_surcharge_applies if long_carry_surcharge_applies is not None else (
            previous_quote.long_carry_applies if previous_quote else False)
        nights = storage_nights
        if nights is None:
            existing_hold = self.config.storage_holds.get(booking_reference)
            nights = existing_hold.nights if existing_hold else 0
        if not isinstance(hours, (int, float)) or isinstance(hours, bool) or hours <= 0 \
                or hours != hours or hours in (float("inf"), float("-inf")):
            return _err("invalid_field", "estimated_hours must be a finite number greater than 0.",
                        "estimated_hours")
        if not isinstance(miles, (int, float)) or isinstance(miles, bool) or miles < 0 \
                or miles != miles or miles in (float("inf"), float("-inf")):
            return _err("invalid_field", "billable_miles must be a finite number of 0 or more.",
                        "billable_miles")
        if not isinstance(surcharge, bool):
            return _err("invalid_field", "long_carry_surcharge_applies must be a boolean.",
                        "long_carry_surcharge_applies")
        if not isinstance(nights, int) or isinstance(nights, bool) or nights < 0 or nights > 14:
            return _err("invalid_field", "storage_nights must be an integer between 0 and 14.",
                        "storage_nights")

        crew, vehicle, conflict = self._hold_free(
            new_date.isoformat(), booking.crew_size, booking.vehicle_class_code, booking_reference)
        if conflict is not None:
            if conflict == "crew_short_handed":
                return _err("crew_short_handed",
                            f"No free {booking.crew_size}-mover crew team on "
                            f"{new_date.isoformat()}; the existing plan and hold are unchanged.",
                            "key_release_reference")
            return _err("vehicle_blocked",
                        f"No free {booking.vehicle_class_code} vehicle on "
                        f"{new_date.isoformat()}; the existing plan and hold are unchanged.",
                        "key_release_reference")

        candidate = self.config.model_copy(deep=True)
        previous = self.config
        self.config = candidate
        try:
            now = candidate.current_time
            target = candidate.bookings[booking_reference]
            for res in candidate.reservations.values():
                if res.booking_reference == booking_reference and res.state == "held":
                    res.state = "released"
                    res.released_at = now
            reference = self._next_reservation_reference()
            reservation = Reservation(
                reservation_reference=reference,
                booking_reference=booking_reference,
                crew_team_reference=crew.crew_team_reference,
                crew_lead=crew.crew_lead,
                crew_size=crew.crew_size,
                vehicle_reference=vehicle.vehicle_reference,
                vehicle_class_code=vehicle.vehicle_class_code,
                blocked_date_local=new_date.isoformat(),
                state="held",
                held_at=now,
                released_at=None,
            )
            candidate.reservations[reference] = reservation
            target.requested_move_date_local = new_date.isoformat()
            target.arrival_window_local = new_window
            target.key_release_reference = key_release_reference
            target.destination_building = new_mirror.building_label
            target.destination_unit_label = new_mirror.unit_label
            if date_changed:
                target.date_change_count = booking.date_change_count + 1
            target.updated_at = now
            for other in candidate.quotes.values():
                if other.booking_reference == booking_reference and other.quote_status == "active":
                    other.quote_status = "superseded"
            quote = self._price(target, float(hours), float(miles), surcharge, nights)
            hold = self._storage_hold_for(target.requested_move_date_local, nights)
            if hold is None:
                candidate.storage_holds.pop(booking_reference, None)
            else:
                candidate.storage_holds[booking_reference] = hold
            series = current_version.booking_confirmation_reference
            old = candidate.confirmations.get(
                self._confirmation_key(series, current_version.version))
            if old is None:
                self.config = previous
                return _err("booking_not_confirmed",
                            f"Confirmation version {current_version.version} is not readable.",
                            "booking_reference")
            old.status = "superseded"
            old.superseded_at = now
            version_number = current_version.version + 1
            version = BookingConfirmationVersion(
                booking_confirmation_reference=series,
                booking_reference=booking_reference,
                version=version_number,
                status="issued",
                move_date_local=target.requested_move_date_local,
                arrival_window_local=target.arrival_window_local,
                crew_size=target.crew_size,
                vehicle_class_code=target.vehicle_class_code,
                storage_hold=hold,
                booking_deposit_usd=quote.booking_deposit_usd,
                quoted_total_usd=quote.quoted_total_usd,
                supersedes_version=current_version.version,
                change_reason_code=change_reason_code,
                issued_at=now,
                superseded_at=None,
                cancelled_at=None,
            )
            candidate.confirmations[self._confirmation_key(series, version_number)] = version
            target.current_confirmation_version = version_number
            target.booking_status = "confirmed"
            MainModel(**candidate.model_dump())
        except Exception as exc:  # pragma: no cover - defensive
            self.config = previous
            return _err("invalid_field", f"The reschedule could not be applied: {exc}")
        self._event(booking_reference, "reservation_released", {
            "key_release_reference": booking.key_release_reference,
        })
        self._event(booking_reference, "reservation_held", {
            "reservation_reference": reference,
            "blocked_date_local": new_date.isoformat(),
        })
        if hold is not None:
            self._event(booking_reference, "storage_hold_added", {
                "hold_start_date": hold.hold_start_date,
                "hold_end_date": hold.hold_end_date,
                "nights": str(hold.nights),
            })
        self._event(booking_reference, "quote_computed", {
            "quote_reference": quote.quote_reference,
            "quoted_total_usd": f"{quote.quoted_total_usd:.2f}",
        })
        self._event(booking_reference, "booking_rescheduled", {
            "change_reason_code": change_reason_code,
            "version": str(version.version),
        })
        return {
            "booking": self._booking_public(self.config.bookings[booking_reference]),
            "reservation": self._reservation_public(reservation),
            "storage_hold": (hold.model_dump() if hold else None),
            "quote": self._quote_public(quote),
            "confirmation": self._version_public(version),
        }

    @tool
    def cancel_move_booking(self, booking_reference: str, reason_code: str) -> dict:
        """Cancel a household's move, release the hold and mark the current version cancelled.

        The booking reference is retired: a later move for the same household needs a new booking
        that is quoted, reserved and confirmed again. Every version, quote and event stays
        readable.

        Args:
            booking_reference: The booking to cancel.
            reason_code: household_cancelled, key_release_withdrawn or unit_unavailable.

        Returns:
            dict: booking (status cancelled with cancelled_at and cancel_reason_code),
            released_reservation (or null) and confirmation (the affected version, or null), or an
            error envelope (booking_unknown, booking_cancelled, invalid_reason_code).
        """
        booking = self.config.bookings.get(booking_reference)
        if booking is None:
            return _err("booking_unknown", f"No booking with reference {booking_reference}.",
                        "booking_reference")
        if booking.booking_status == "cancelled":
            return _err("booking_cancelled",
                        f"Booking {booking_reference} is already cancelled.", "booking_reference")
        if not isinstance(reason_code, str) or reason_code not in self.config.reason_codes.cancel:
            return _err("invalid_reason_code",
                        "reason_code must be one of " +
                        ", ".join(self.config.reason_codes.cancel) + ".", "reason_code")

        candidate = self.config.model_copy(deep=True)
        now = candidate.current_time
        released = None
        for res in candidate.reservations.values():
            if res.booking_reference == booking_reference and res.state == "held":
                res.state = "released"
                res.released_at = now
                released = res
        target = candidate.bookings[booking_reference]
        target.booking_status = "cancelled"
        target.cancelled_at = now
        target.cancel_reason_code = reason_code
        target.updated_at = now
        version = None
        if target.current_confirmation_version > 0:
            series = self._series_for(booking_reference)
            if series:
                version = candidate.confirmations.get(
                    self._confirmation_key(series, target.current_confirmation_version))
                if version is not None and version.status == "issued":
                    version.status = "cancelled"
                    version.cancelled_at = now
        candidate.storage_holds.pop(booking_reference, None)
        for quote in candidate.quotes.values():
            if quote.booking_reference == booking_reference and quote.quote_status == "active":
                quote.quote_status = "superseded"
        try:
            MainModel(**candidate.model_dump())
        except Exception as exc:  # pragma: no cover - defensive
            return _err("invalid_field", f"The cancellation could not be applied: {exc}")
        self.config = candidate
        self._event(booking_reference, "booking_cancelled", {"reason_code": reason_code})
        return {
            "booking": self._booking_public(self.config.bookings[booking_reference]),
            "released_reservation": (self._reservation_public(released) if released else None),
            "confirmation": (self._version_public(version) if version else None),
        }

    # ---------------- reads

    @tool
    def get_move_booking(self, booking_reference: str) -> dict:
        """Read one booking in full: header, cited key release, hold, quote, versions and events.

        Shows what the household was told and whether it still matches the building manager's
        key release. A changed, superseded or withdrawn notice sets key_release_match false with
        a mismatch_reason while the issued plan, hold and current version stay as issued, so the
        coordinator knows a reschedule is required. Reading changes nothing.

        Args:
            booking_reference: The booking to read, e.g. 'MD-2026-0001'.

        Returns:
            dict: booking, cited_key_release, reservation (or null), active_quote (or null),
            storage_hold (or null), versions newest first, key_release_match, mismatch_reason and
            events oldest first, or an error envelope with code booking_unknown.
        """
        booking = self.config.bookings.get(booking_reference)
        if booking is None:
            return _err("booking_unknown", f"No booking with reference {booking_reference}.",
                        "booking_reference")
        match, reason = self._mismatch(booking)
        mirror = self.config.key_releases.get(booking.key_release_reference)
        reservation = self._live_reservation(booking_reference)
        quote = self._active_quote(booking_reference)
        hold = self.config.storage_holds.get(booking_reference)
        versions = list(reversed(self._booking_versions(booking_reference)))
        events = [e for e in self.config.events.values()
                  if e.booking_reference == booking_reference]
        events.sort(key=lambda e: (_parse_dt(e.occurred_at), e.event_reference))
        cited = None
        if mirror is not None:
            cited = {
                "key_release_reference": mirror.key_release_reference,
                "tenancy_reference": mirror.tenancy_reference,
                "offer_version_cited": mirror.offer_version_cited,
                "status": mirror.status,
                "local_date": mirror.local_date,
                "window_start_local": mirror.window_start_local,
                "window_end_local": mirror.window_end_local,
                "unit_label": mirror.unit_label,
                "building_label": mirror.building_label,
                "delay_reason_code": mirror.delay_reason_code,
                "superseded_by_key_release_reference":
                    mirror.superseded_by_key_release_reference,
            }
        return {
            "booking": self._booking_public(booking),
            "cited_key_release": cited,
            "reservation": (self._reservation_public(reservation) if reservation else None),
            "active_quote": (self._quote_public(quote) if quote else None),
            "storage_hold": (hold.model_dump() if hold else None),
            "versions": [self._version_public(v) for v in versions],
            "key_release_match": match,
            "mismatch_reason": reason,
            "events": [
                {
                    "event_reference": e.event_reference,
                    "event_type": e.event_type,
                    "occurred_at": e.occurred_at,
                    "detail": dict(e.detail),
                }
                for e in events
            ],
        }

    @tool
    def get_move_standing(self, booking_reference: str) -> dict:
        """Read the household-safe standing the relocation adviser mirrors into the client file.

        Returns only household-safe fields: current confirmation version, status, crew size,
        vehicle class, move date, arrival window, booking deposit, storage hold, and whether the
        plan still matches the cited key release. Before any confirmation exists the version
        fields are null and standing is 'not_confirmed'. Reading changes nothing.

        Args:
            booking_reference: The booking whose household-safe summary is needed.

        Returns:
            dict: booking_reference, household_display_name, booking_status, standing,
            booking_confirmation_reference, version, move_date_local, arrival_window_local,
            crew_size, vehicle_class_code, storage_hold, booking_deposit_usd,
            key_release_reference, key_release_match and mismatch_reason, or an error envelope
            with code booking_unknown.
        """
        booking = self.config.bookings.get(booking_reference)
        if booking is None:
            return _err("booking_unknown", f"No booking with reference {booking_reference}.",
                        "booking_reference")
        match, reason = self._mismatch(booking)
        version = self._current_version(booking)
        if booking.booking_status == "cancelled":
            standing = "cancelled"
        elif version is None:
            standing = "not_confirmed"
        else:
            standing = "confirmed"
        hold = version.storage_hold if version is not None else None
        return {
            "booking_reference": booking.booking_reference,
            "household_display_name": booking.household_display_name,
            "booking_status": booking.booking_status,
            "standing": standing,
            "booking_confirmation_reference": (version.booking_confirmation_reference
                                               if version else None),
            "version": (version.version if version else None),
            "move_date_local": (version.move_date_local if version
                                else booking.requested_move_date_local),
            "arrival_window_local": ((version.arrival_window_local.model_dump() if version
                                      else booking.arrival_window_local.model_dump())),
            "crew_size": (version.crew_size if version else booking.crew_size),
            "vehicle_class_code": (version.vehicle_class_code if version
                                   else booking.vehicle_class_code),
            "storage_hold": (hold.model_dump() if hold else None),
            "booking_deposit_usd": (version.booking_deposit_usd if version else None),
            "key_release_reference": booking.key_release_reference,
            "key_release_match": match,
            "mismatch_reason": reason,
        }

    @tool
    def list_move_bookings(
        self,
        booking_status: Optional[str] = None,
        key_release_reference: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List the desk's bookings, newest created first.

        Use to find the household to quote, reserve, reschedule or cancel.

        Args:
            booking_status: Return only bookings in this status: open, reserved, confirmed or
                cancelled.
            key_release_reference: Return only bookings citing this key-release reference.
            limit: Page size, default 20, maximum 100.
            offset: Number of rows to skip, default 0.

        Returns:
            dict: items (booking reference, household, move date, crew size, vehicle class, cited
            key release, status, current confirmation version, key_release_match) plus total,
            limit, offset and has_more.
        """
        if booking_status is not None and booking_status not in (
                "open", "reserved", "confirmed", "cancelled"):
            return _err("invalid_field",
                        "booking_status must be open, reserved, confirmed or cancelled.",
                        "booking_status")
        if key_release_reference is not None and not isinstance(key_release_reference, str):
            return _err("invalid_field", "key_release_reference must be a string.",
                        "key_release_reference")
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 100:
            return _err("invalid_field", "limit must be an integer between 1 and 100.", "limit")
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return _err("invalid_field", "offset must be a non-negative integer.", "offset")
        rows = list(self.config.bookings.values())
        if booking_status is not None:
            rows = [b for b in rows if b.booking_status == booking_status]
        if key_release_reference is not None:
            rows = [b for b in rows if b.key_release_reference == key_release_reference]
        rows.sort(key=lambda b: (_parse_dt(b.created_at), b.booking_reference), reverse=True)
        total = len(rows)
        page = rows[offset:offset + limit]
        return {
            "items": [self._booking_row(b) for b in page],
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": offset + limit < total,
        }

    @tool
    def list_confirmation_versions(self, booking_reference: str,
                                   status: Optional[str] = None) -> dict:
        """Read the numbered confirmation versions issued for a booking, newest first.

        Superseded and cancelled versions stay readable, so the adviser can show the household
        what changed and what it replaced.

        Args:
            booking_reference: The booking whose confirmation versions are wanted.
            status: Return only versions in this status: issued, superseded or cancelled.

        Returns:
            dict: booking_reference, booking_confirmation_reference and versions (version,
            status, move date, arrival window, crew size, vehicle class, storage hold, booking
            deposit, quoted total, supersedes_version, change_reason_code, issued_at,
            superseded_at, cancelled_at) plus total, or an error envelope with booking_unknown or
            invalid_field.
        """
        booking = self.config.bookings.get(booking_reference)
        if booking is None:
            return _err("booking_unknown", f"No booking with reference {booking_reference}.",
                        "booking_reference")
        if status is not None and status not in ("issued", "superseded", "cancelled"):
            return _err("invalid_field",
                        "status must be issued, superseded or cancelled.", "status")
        versions = list(reversed(self._booking_versions(booking_reference)))
        if status is not None:
            versions = [v for v in versions if v.status == status]
        return {
            "booking_reference": booking_reference,
            "booking_confirmation_reference": self._series_for(booking_reference),
            "versions": [self._version_public(v) for v in versions],
            "total": len(versions),
        }


TOOL_CLASS = MoveDesk
