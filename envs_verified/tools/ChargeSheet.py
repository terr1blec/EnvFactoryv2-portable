"""ChargeSheet: billing settlement desk for the Alder Commons car-sharing cooperative."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - depends on tzdata availability
    from zoneinfo import ZoneInfo

    LOCAL_TZ = ZoneInfo("America/Los_Angeles")
except Exception:  # pragma: no cover
    LOCAL_TZ = timezone(timedelta(hours=-7))

DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]

CURRENCY = "USD"
MINOR_UNIT = 2
ROUNDING = "half_up_per_line"
TIME_ZONE = "America/Los_Angeles"
DISTANCE_UNIT = "mile"
DURATION_UNIT = "hour"
MINIMUM_BILLED_HOURS = 1

LINE_TYPES = [
    "TIME_HOURLY",
    "MILEAGE_EXCESS",
    "LATE_RETURN",
    "PROTECTION_FEE",
    "ADJUSTMENT",
    "CREDIT",
]
SETTLEMENT_STATUSES = ["SETTLED", "SUPERSEDED", "VOIDED", "NO_CHARGE"]
EVENT_TYPES = [
    "SNAPSHOT_RECORDED",
    "SNAPSHOT_CORRECTED",
    "RETURN_FACTS_RECORDED",
    "RETURN_FACTS_CORRECTED",
    "CHARGE_SETTLED",
    "CHARGE_RESETTLED",
    "CHARGE_VOIDED",
    "NO_CHARGE_RECORDED",
]

OPENING_TIME = "2026-07-24T16:00:00-07:00"


class _Refusal(Exception):
    """Internal refusal carrying a native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        self.code = code
        self.message = message
        self.field = field
        super().__init__(message)

    def as_dict(self) -> dict:
        err: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field is not None:
            err["field"] = self.field
        return {"error": err}


def _money(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    value = abs(int(cents))
    return f"{sign}${value // 100}.{value % 100:02d}"


def _round_half_up(value: Decimal) -> int:
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _plural(word: str, count: int) -> str:
    return word if count == 1 else word + "s"


class ChargeLine(BaseModel):
    line_type: Literal[
        "TIME_HOURLY",
        "MILEAGE_EXCESS",
        "LATE_RETURN",
        "PROTECTION_FEE",
        "ADJUSTMENT",
        "CREDIT",
    ]
    description: str
    quantity: float
    unit: Literal["hour", "mile", "booking"]
    unit_rate_cents: int = Field(ge=0)
    amount_cents: int
    direction: Literal["charge", "credit"]


class BookingSnapshot(BaseModel):
    snapshot_id: str
    snapshot_version: int = Field(ge=1)
    status: Literal["CURRENT", "SUPERSEDED"] = "CURRENT"
    recorded_at: str
    booking_reference: str
    member_reference: str
    fleet_number: str
    scheduled_pickup_at: str
    scheduled_return_at: str
    hourly_rate_cents: int = Field(ge=1)
    included_miles: int = Field(ge=0)
    excess_mile_rate_cents: int = Field(ge=0)
    late_grace_minutes: int = Field(ge=0)
    late_fee_cents_per_hour: int = Field(ge=0)
    protection_option_label: str
    protection_fee_cents: int = Field(ge=0)
    pickup_odometer_miles: Optional[int] = Field(default=None, ge=0)
    released_at: Optional[str] = None
    supersedes_snapshot_version: Optional[int] = None
    correction_reason: Optional[str] = None


class ReturnFacts(BaseModel):
    return_facts_id: str
    return_ticket_reference: str
    version: int = Field(ge=1)
    status: Literal["CURRENT", "SUPERSEDED"] = "CURRENT"
    booking_reference: str
    fleet_number: str
    received_at: str
    returned_at: str
    odometer_in_miles: int = Field(ge=0)
    condition_summary: str
    fault_observed: bool
    faults: List[str] = Field(default_factory=list)
    supersedes_return_facts_id: Optional[str] = None
    correction_reason: Optional[str] = None


class Settlement(BaseModel):
    charge_reference: str
    booking_reference: str
    return_ticket_reference: Optional[str] = None
    return_facts_id: Optional[str] = None
    snapshot_id: str
    snapshot_version_used: int = Field(ge=1)
    member_reference: str
    fleet_number: str
    version: int = Field(ge=1)
    status: Literal["SETTLED", "SUPERSEDED", "VOIDED", "NO_CHARGE"]
    currency: Literal["USD"] = "USD"
    settled_at: str
    effective_pickup_at: Optional[str] = None
    billed_hours: int = Field(default=0, ge=0)
    miles_driven: int = Field(default=0, ge=0)
    included_miles: int = Field(default=0, ge=0)
    excess_miles: int = Field(default=0, ge=0)
    late_minutes: int = Field(default=0, ge=0)
    late_hours_charged: int = Field(default=0, ge=0)
    lines: List[ChargeLine] = Field(default_factory=list)
    subtotal_cents: int = 0
    total_cents: int = 0
    net_total_cents: int = 0
    supersedes_charge_reference: Optional[str] = None
    adjustment_of_charge_reference: Optional[str] = None
    correction_reason: Optional[str] = None
    voided_at: Optional[str] = None
    void_reason: Optional[str] = None
    void_credit_cents: int = 0
    no_charge_reason: Optional[str] = None


class ChargeEvent(BaseModel):
    event_id: str
    event_type: Literal[
        "SNAPSHOT_RECORDED",
        "SNAPSHOT_CORRECTED",
        "RETURN_FACTS_RECORDED",
        "RETURN_FACTS_CORRECTED",
        "CHARGE_SETTLED",
        "CHARGE_RESETTLED",
        "CHARGE_VOIDED",
        "NO_CHARGE_RECORDED",
    ]
    occurred_at: str
    booking_reference: str
    charge_reference: Optional[str] = None
    snapshot_id: Optional[str] = None
    return_facts_id: Optional[str] = None
    summary: str


class MainModel(BaseModel):
    current_time: str = OPENING_TIME
    snapshots: Dict[str, BookingSnapshot] = Field(default_factory=dict)
    return_facts: Dict[str, ReturnFacts] = Field(default_factory=dict)
    settlements: Dict[str, Settlement] = Field(default_factory=dict)
    events: Dict[str, ChargeEvent] = Field(default_factory=dict)
    snapshot_seq: int = 0
    return_facts_seq: int = 0
    charge_seq: int = 0
    event_seq: int = 0


DATABASE_SCHEMA = [BookingSnapshot, ReturnFacts, ChargeLine, Settlement, ChargeEvent, MainModel]

AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": [],
    "collections": {
        "/snapshots": {"key": "snapshot_id", "counter": "/snapshot_seq"},
        "/return_facts": {"key": "return_facts_id", "counter": "/return_facts_seq"},
        "/settlements": {"key": "charge_reference", "counter": "/charge_seq"},
        "/events": {"key": "event_id", "counter": "/event_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Preserve posted evidence, even when its historical pricing needs correction.

    A structurally valid old document is not a claim that its amount agrees with
    today's snapshot or return transcription. Repricing belongs to resettle_charge,
    which appends a delta rather than overwriting the disputed original.
    """
    for collection, key in (
        ("snapshots", "snapshot_id"),
        ("return_facts", "return_facts_id"),
        ("settlements", "charge_reference"),
        ("events", "event_id"),
    ):
        prior = before.get(collection) or {}
        later = after.get(collection) or {}
        for row_key, row in prior.items():
            if row_key not in later:
                raise ValueError(f"{collection}[{row_key}] cannot be removed; retire records instead")
            if row.get(key) != later[row_key].get(key):
                raise ValueError(
                    f"{collection}[{row_key}].{key} is immutable; a new row must carry a new {key}"
                )
    for row_key, row in (before.get("settlements") or {}).items():
        current = (after.get("settlements") or {}).get(row_key) or {}
        for frozen in ("lines", "subtotal_cents", "total_cents", "settled_at", "currency"):
            if row.get(frozen) != current.get(frozen):
                raise ValueError(
                    f"settlements[{row_key}].{frozen} is frozen at posting; post a superseding document instead"
                )


def advance(state: dict, new_time: str) -> dict:
    """Move the billing clock forward. ChargeSheet applies no time-driven effects of its own."""
    model = MainModel(**state)
    if not isinstance(new_time, str):
        raise ValueError("new_time must be an ISO 8601 date-time string")
    try:
        parsed = datetime.fromisoformat(new_time)
    except ValueError:
        raise ValueError("new_time must be an ISO 8601 date-time string")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("new_time must include a UTC offset")
    if parsed < datetime.fromisoformat(model.current_time):
        raise ValueError("new_time must not move the clock backwards")
    model.current_time = parsed.isoformat()
    return model.model_dump()


def _snapshot_out(s: BookingSnapshot) -> dict:
    return s.model_dump()


def _return_facts_out(r: ReturnFacts) -> dict:
    return r.model_dump()


def _settlement_out(s: Settlement) -> dict:
    return {
        "charge_reference": s.charge_reference,
        "booking_reference": s.booking_reference,
        "return_ticket_reference": s.return_ticket_reference,
        "return_facts_id": s.return_facts_id,
        "snapshot_id": s.snapshot_id,
        "snapshot_version_used": s.snapshot_version_used,
        "member_reference": s.member_reference,
        "fleet_number": s.fleet_number,
        "version": s.version,
        "status": s.status,
        "currency": s.currency,
        "settled_at": s.settled_at,
        "effective_pickup_at": s.effective_pickup_at,
        "billed_hours": s.billed_hours,
        "miles_driven": s.miles_driven,
        "included_miles": s.included_miles,
        "excess_miles": s.excess_miles,
        "late_minutes": s.late_minutes,
        "late_hours_charged": s.late_hours_charged,
        "lines": [line.model_dump() for line in s.lines],
        "subtotal_cents": s.subtotal_cents,
        "total_cents": s.total_cents,
        "net_total_cents": s.net_total_cents,
        "supersedes_charge_reference": s.supersedes_charge_reference,
        "adjustment_of_charge_reference": s.adjustment_of_charge_reference,
        "correction_reason": s.correction_reason,
        "voided_at": s.voided_at,
        "void_reason": s.void_reason,
        "void_credit_cents": s.void_credit_cents,
        "no_charge_reason": s.no_charge_reason,
    }


def _make_line(
    line_type: str,
    description: str,
    quantity: float,
    unit: str,
    unit_rate_cents: int,
    direction: str = "charge",
) -> ChargeLine:
    amount = _round_half_up(Decimal(str(quantity)) * Decimal(int(unit_rate_cents)))
    if direction == "credit":
        amount = -abs(amount)
    return ChargeLine(
        line_type=line_type,
        description=description,
        quantity=float(quantity),
        unit=unit,
        unit_rate_cents=int(unit_rate_cents),
        amount_cents=int(amount),
        direction=direction,
    )


class ChargeSheet:
    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers
    def _now(self) -> str:
        return self.config.current_time

    def _now_dt(self) -> datetime:
        return datetime.fromisoformat(self.config.current_time)

    def _instant(self, value: object, field_name: str) -> datetime:
        if not isinstance(value, str):
            raise _Refusal("validation_error", f"{field_name} must be an ISO 8601 date-time string", field_name)
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            raise _Refusal("validation_error", f"{field_name} is not a valid ISO 8601 date-time", field_name)
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise _Refusal("validation_error", f"{field_name} must include a UTC offset", field_name)
        return parsed

    def _local_date(self, instant: str) -> date:
        return datetime.fromisoformat(instant).astimezone(LOCAL_TZ).date()

    def _require_str(self, value: object, field_name: str) -> str:
        if not isinstance(value, str):
            raise _Refusal("validation_error", f"{field_name} must be a string", field_name)
        return value

    def _require_int(self, value: object, field_name: str, minimum: Optional[int] = None) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise _Refusal("validation_error", f"{field_name} must be an integer", field_name)
        if minimum is not None and value < minimum:
            raise _Refusal("validation_error", f"{field_name} must be at least {minimum}", field_name)
        return value

    def _require_bool(self, value: object, field_name: str) -> bool:
        if not isinstance(value, bool):
            raise _Refusal("validation_error", f"{field_name} must be a boolean", field_name)
        return value

    def _require_text(self, value: object, field_name: str, label: str) -> str:
        text = self._require_str(value, field_name)
        if not text.strip():
            raise _Refusal("validation_error", f"{label} is required", field_name)
        return text

    def _require_faults(self, value: object) -> List[str]:
        if not isinstance(value, list):
            raise _Refusal("validation_error", "faults must be a list of strings", "faults")
        for item in value:
            if not isinstance(item, str):
                raise _Refusal("validation_error", "faults must be a list of strings", "faults")
        return list(value)

    def _next_snapshot_id(self) -> str:
        n = self.config.snapshot_seq
        while True:
            n += 1
            candidate = f"SNP-{n:04d}"
            if candidate not in self.config.snapshots:
                break
        self.config.snapshot_seq = n
        return candidate

    def _next_return_facts_id(self) -> str:
        n = self.config.return_facts_seq
        while True:
            n += 1
            candidate = f"RF-{n:04d}"
            if candidate not in self.config.return_facts:
                break
        self.config.return_facts_seq = n
        return candidate

    def _next_charge_id(self) -> str:
        n = self.config.charge_seq
        while True:
            n += 1
            candidate = f"CHG-{n:04d}"
            if candidate not in self.config.settlements:
                break
        self.config.charge_seq = n
        return candidate

    def _next_event_id(self) -> str:
        n = self.config.event_seq
        while True:
            n += 1
            candidate = f"EV-{n:04d}"
            if candidate not in self.config.events:
                break
        self.config.event_seq = n
        return candidate

    def _append_event(
        self,
        event_type: str,
        booking_reference: str,
        summary: str,
        charge_reference: Optional[str] = None,
        snapshot_id: Optional[str] = None,
        return_facts_id: Optional[str] = None,
    ) -> ChargeEvent:
        event_id = self._next_event_id()
        event = ChargeEvent(
            event_id=event_id,
            event_type=event_type,
            occurred_at=self._now(),
            booking_reference=booking_reference,
            charge_reference=charge_reference,
            snapshot_id=snapshot_id,
            return_facts_id=return_facts_id,
            summary=summary,
        )
        self.config.events[event_id] = event
        return event

    def _current_snapshot(self, booking_reference: str) -> Optional[BookingSnapshot]:
        for snap in self.config.snapshots.values():
            if snap.booking_reference == booking_reference and snap.status == "CURRENT":
                return snap
        return None

    def _require_current_snapshot(self, booking_reference: str) -> BookingSnapshot:
        snap = self._current_snapshot(booking_reference)
        if snap is None:
            raise _Refusal(
                "prerequisite_missing",
                f"no CURRENT booking snapshot recorded for booking {booking_reference}",
                "booking_reference",
            )
        return snap

    def _current_return_facts(self, return_ticket_reference: str) -> Optional[ReturnFacts]:
        for facts in self.config.return_facts.values():
            if facts.return_ticket_reference == return_ticket_reference and facts.status == "CURRENT":
                return facts
        return None

    def _current_return_facts_for_booking(self, booking_reference: str) -> List[ReturnFacts]:
        rows = [
            facts
            for facts in self.config.return_facts.values()
            if facts.booking_reference == booking_reference and facts.status == "CURRENT"
        ]
        rows.sort(key=lambda f: f.return_facts_id)
        return rows

    def _documents_for(self, booking_reference: str) -> List[Settlement]:
        rows = [s for s in self.config.settlements.values() if s.booking_reference == booking_reference]
        rows.sort(key=lambda s: (s.version, s.charge_reference))
        return rows

    def _settled_charge(self, booking_reference: str) -> Optional[Settlement]:
        for doc in self._documents_for(booking_reference):
            if doc.status == "SETTLED":
                return doc
        return None

    def _effective_pickup(self, snap: BookingSnapshot) -> str:
        return snap.released_at if snap.released_at else snap.scheduled_pickup_at

    def _validate_snapshot_inputs(
        self,
        member_reference: object,
        fleet_number: object,
        scheduled_pickup_at: object,
        scheduled_return_at: object,
        hourly_rate_cents: object,
        included_miles: object,
        excess_mile_rate_cents: object,
        late_grace_minutes: object,
        late_fee_cents_per_hour: object,
        protection_option_label: object,
        protection_fee_cents: object,
        pickup_odometer_miles: object,
        released_at: object,
    ) -> dict:
        member = self._require_str(member_reference, "member_reference")
        fleet = self._require_str(fleet_number, "fleet_number")
        pickup_at = self._instant(scheduled_pickup_at, "scheduled_pickup_at")
        return_at = self._instant(scheduled_return_at, "scheduled_return_at")
        if return_at <= pickup_at:
            raise _Refusal(
                "validation_error",
                "scheduled_return_at must be after scheduled_pickup_at",
                "scheduled_return_at",
            )
        rate = self._require_int(hourly_rate_cents, "hourly_rate_cents")
        if rate <= 0:
            raise _Refusal("validation_error", "hourly_rate_cents must be greater than zero", "hourly_rate_cents")
        included = self._require_int(included_miles, "included_miles", 0)
        excess_rate = self._require_int(excess_mile_rate_cents, "excess_mile_rate_cents", 0)
        grace = self._require_int(late_grace_minutes, "late_grace_minutes", 0)
        late_fee = self._require_int(late_fee_cents_per_hour, "late_fee_cents_per_hour", 0)
        label = self._require_str(protection_option_label, "protection_option_label")
        protection_fee = self._require_int(protection_fee_cents, "protection_fee_cents", 0)
        pickup_odometer: Optional[int] = None
        if pickup_odometer_miles is not None:
            pickup_odometer = self._require_int(pickup_odometer_miles, "pickup_odometer_miles", 0)
        released: Optional[str] = None
        if released_at is not None:
            released_dt = self._instant(released_at, "released_at")
            if released_dt > self._now_dt():
                raise _Refusal(
                    "validation_error",
                    "released_at must not be later than the current time",
                    "released_at",
                )
            released = released_dt.isoformat()
        return {
            "member_reference": member,
            "fleet_number": fleet,
            "scheduled_pickup_at": pickup_at.isoformat(),
            "scheduled_return_at": return_at.isoformat(),
            "hourly_rate_cents": rate,
            "included_miles": included,
            "excess_mile_rate_cents": excess_rate,
            "late_grace_minutes": grace,
            "late_fee_cents_per_hour": late_fee,
            "protection_option_label": label,
            "protection_fee_cents": protection_fee,
            "pickup_odometer_miles": pickup_odometer,
            "released_at": released,
        }

    def _compute(self, snap: BookingSnapshot, facts: ReturnFacts) -> dict:
        pickup_instant = datetime.fromisoformat(self._effective_pickup(snap))
        return_instant = datetime.fromisoformat(facts.returned_at)
        scheduled_return = datetime.fromisoformat(snap.scheduled_return_at)
        used = return_instant - pickup_instant
        billed_hours = max(MINIMUM_BILLED_HOURS, -(-used // timedelta(hours=1)))
        late = max(timedelta(0), return_instant - scheduled_return)
        late_minutes = late // timedelta(minutes=1)
        beyond_grace = late - timedelta(minutes=snap.late_grace_minutes)
        late_hours = 0
        if beyond_grace > timedelta(0) and snap.late_fee_cents_per_hour > 0:
            late_hours = -(-beyond_grace // timedelta(hours=1))
        pickup_odometer = snap.pickup_odometer_miles if snap.pickup_odometer_miles is not None else 0
        miles_driven = facts.odometer_in_miles - pickup_odometer
        excess_miles = max(0, miles_driven - snap.included_miles)

        lines: List[ChargeLine] = [
            _make_line(
                "TIME_HOURLY",
                f"{billed_hours} {_plural('hour', billed_hours)} at {_money(snap.hourly_rate_cents)}/hour",
                billed_hours,
                "hour",
                snap.hourly_rate_cents,
            )
        ]
        if excess_miles > 0:
            lines.append(
                _make_line(
                    "MILEAGE_EXCESS",
                    f"{excess_miles} {_plural('excess mile', excess_miles)} at "
                    f"{_money(snap.excess_mile_rate_cents)}/mile "
                    f"(allowance {snap.included_miles} miles)",
                    excess_miles,
                    "mile",
                    snap.excess_mile_rate_cents,
                )
            )
        if late_hours > 0:
            lines.append(
                _make_line(
                    "LATE_RETURN",
                    f"{late_hours} late {_plural('hour', late_hours)} at "
                    f"{_money(snap.late_fee_cents_per_hour)}/hour after "
                    f"{snap.late_grace_minutes} minutes grace",
                    late_hours,
                    "hour",
                    snap.late_fee_cents_per_hour,
                )
            )
        if snap.protection_fee_cents > 0:
            lines.append(
                _make_line(
                    "PROTECTION_FEE",
                    f"{snap.protection_option_label} protection fee",
                    1,
                    "booking",
                    snap.protection_fee_cents,
                )
            )
        subtotal = sum(line.amount_cents for line in lines)
        return {
            "effective_pickup_at": self._effective_pickup(snap),
            "billed_hours": billed_hours,
            "miles_driven": miles_driven,
            "included_miles": snap.included_miles,
            "excess_miles": excess_miles,
            "late_minutes": late_minutes,
            "late_hours_charged": late_hours,
            "lines": lines,
            "subtotal_cents": subtotal,
            "total_cents": subtotal,
        }

    # -------------------------------------------------------------------- tools
    @tool
    def get_billing_reference(self) -> dict:
        """Read ChargeSheet's closed catalogs before recording or pricing.

        Returns the static simulator reference: currency and minor unit, rounding rule,
        distance/duration units, time zone, and the closed lists of line types,
        settlement statuses and audit event types. Never changes state.

        Returns:
            Reference object with currency, minor_unit, rounding, time_zone,
            distance_unit, duration_unit, minimum_billed_hours and the three catalogs.
        """
        return {
            "currency": CURRENCY,
            "minor_unit": MINOR_UNIT,
            "rounding": ROUNDING,
            "time_zone": TIME_ZONE,
            "distance_unit": DISTANCE_UNIT,
            "duration_unit": DURATION_UNIT,
            "minimum_billed_hours": MINIMUM_BILLED_HOURS,
            "line_types": list(LINE_TYPES),
            "settlement_statuses": list(SETTLEMENT_STATUSES),
            "event_types": list(EVENT_TYPES),
        }

    @tool
    def get_booking_snapshot(self, booking_reference: str, snapshot_version: Optional[int] = None) -> dict:
        """Read the pinned quote snapshot for a booking.

        With only booking_reference, returns the CURRENT version; with snapshot_version,
        returns that exact version whatever its status so a superseded quote stays readable.

        Args:
            booking_reference: BookingBoard booking reference whose snapshot is wanted.
            snapshot_version: Specific version number to read; omit for the CURRENT version.

        Returns:
            {"snapshot": {...}} with the pinned rate, allowance, late terms, protection,
            pickup odometer, release instant and lineage fields; otherwise an error envelope.
        """
        try:
            booking = self._require_str(booking_reference, "booking_reference")
            version: Optional[int] = None
            if snapshot_version is not None:
                version = self._require_int(snapshot_version, "snapshot_version", 1)
            rows = [s for s in self.config.snapshots.values() if s.booking_reference == booking]
            if not rows:
                raise _Refusal(
                    "not_found",
                    f"no booking snapshot recorded for booking {booking}",
                    "booking_reference",
                )
            if version is None:
                current = [s for s in rows if s.status == "CURRENT"]
                if not current:
                    raise _Refusal(
                        "not_found",
                        f"booking {booking} has no CURRENT snapshot version",
                        "booking_reference",
                    )
                chosen = current[0]
            else:
                matches = [s for s in rows if s.snapshot_version == version]
                if not matches:
                    raise _Refusal(
                        "not_found",
                        f"snapshot version {version} does not exist for booking {booking}",
                        "snapshot_version",
                    )
                chosen = matches[0]
            return {"snapshot": _snapshot_out(chosen)}
        except _Refusal as exc:
            return exc.as_dict()

    @tool
    def record_booking_snapshot(
        self,
        booking_reference: str,
        member_reference: str,
        fleet_number: str,
        scheduled_pickup_at: DateTimeStr,
        scheduled_return_at: DateTimeStr,
        hourly_rate_cents: int,
        included_miles: int,
        excess_mile_rate_cents: int,
        late_grace_minutes: int,
        late_fee_cents_per_hour: int,
        protection_option_label: str,
        protection_fee_cents: int,
        pickup_odometer_miles: Optional[int] = None,
        released_at: Optional[DateTimeStr] = None,
    ) -> dict:
        """Pin a booking's quoted terms as snapshot version 1 for later pricing.

        Transcribe the terms from BookingBoard's booking record (which mirrors RateBoard's
        offer). Refuses when a CURRENT snapshot already exists for the booking (use
        correct_booking_snapshot), when the hourly rate is not positive, when any mileage or
        fee field is negative, when scheduled_return_at is not after scheduled_pickup_at,
        when a date-time carries no UTC offset, or when released_at is later than now.
        pickup_odometer_miles and released_at may be omitted until pickup, but a booking
        without pickup_odometer_miles cannot be settled until a correction supplies it.

        Args:
            booking_reference: BookingBoard booking reference this snapshot prices.
            member_reference: MemberDesk member reference the booking was created for.
            fleet_number: VehicleYard fleet number reserved on the booking.
            scheduled_pickup_at: Reserved pickup instant, ISO 8601 with offset.
            scheduled_return_at: Reserved return instant, ISO 8601 with offset; after pickup.
            hourly_rate_cents: Quoted hourly rate in integer USD cents, greater than zero.
            included_miles: Whole miles included in the booking before excess billing.
            excess_mile_rate_cents: Quoted USD cents per excess mile.
            late_grace_minutes: Minutes of lateness tolerated before the late fee applies.
            late_fee_cents_per_hour: Quoted USD cents per late hour started; 0 disables it.
            protection_option_label: RateBoard protection/insurance label for the trip.
            protection_fee_cents: USD cents for protection, charged once; 0 means none.
            pickup_odometer_miles: Whole-mile odometer at release; omit until pickup.
            released_at: Release instant, ISO 8601 with offset; overrides scheduled pickup.

        Returns:
            {"snapshot": {...}} for the new CURRENT version 1, with its snapshot_id and
            recorded_at; otherwise an error envelope and unchanged state.
        """
        try:
            booking = self._require_str(booking_reference, "booking_reference")
            if self._current_snapshot(booking) is not None:
                raise _Refusal(
                    "conflict",
                    f"booking {booking} already has a CURRENT snapshot; use correct_booking_snapshot",
                    "booking_reference",
                )
            fields = self._validate_snapshot_inputs(
                member_reference,
                fleet_number,
                scheduled_pickup_at,
                scheduled_return_at,
                hourly_rate_cents,
                included_miles,
                excess_mile_rate_cents,
                late_grace_minutes,
                late_fee_cents_per_hour,
                protection_option_label,
                protection_fee_cents,
                pickup_odometer_miles,
                released_at,
            )
            snapshot_id = self._next_snapshot_id()
            snap = BookingSnapshot(
                snapshot_id=snapshot_id,
                snapshot_version=1,
                status="CURRENT",
                recorded_at=self._now(),
                booking_reference=booking,
                supersedes_snapshot_version=None,
                correction_reason=None,
                **fields,
            )
            MainModel(**self.config.model_dump())
            self.config.snapshots[snapshot_id] = snap
            self._append_event(
                "SNAPSHOT_RECORDED",
                booking,
                f"Snapshot version 1 recorded: {_money(snap.hourly_rate_cents)}/hour, "
                f"{snap.included_miles} miles included",
                snapshot_id=snapshot_id,
            )
            return {"snapshot": _snapshot_out(snap)}
        except _Refusal as exc:
            return exc.as_dict()

    @tool
    def correct_booking_snapshot(
        self,
        booking_reference: str,
        correction_reason: str,
        member_reference: str,
        fleet_number: str,
        scheduled_pickup_at: DateTimeStr,
        scheduled_return_at: DateTimeStr,
        hourly_rate_cents: int,
        included_miles: int,
        excess_mile_rate_cents: int,
        late_grace_minutes: int,
        late_fee_cents_per_hour: int,
        protection_option_label: str,
        protection_fee_cents: int,
        pickup_odometer_miles: Optional[int] = None,
        released_at: Optional[DateTimeStr] = None,
    ) -> dict:
        """Replace a booking's pinned terms with a new CURRENT snapshot version.

        Use when RateBoard or BookingBoard corrected the quote before settlement. The prior
        version is retired as SUPERSEDED and stays readable. Refuses when the booking has no
        CURRENT snapshot, when correction_reason is blank, when fleet_number differs from the
        CURRENT snapshot while CURRENT return facts exist for the booking, when the corrected
        effective pickup (released_at, else scheduled_pickup_at) would fall after a CURRENT
        return ticket's returned_at for the booking, and on the same field validations as
        record_booking_snapshot. A posted charge is never changed here; run resettle_charge to
        apply the corrected terms.

        Args:
            booking_reference: Booking whose snapshot is being replaced.
            correction_reason: Why the prior version is wrong; required and stored.
            member_reference: Corrected MemberDesk member reference.
            fleet_number: Corrected VehicleYard fleet number; cannot change after return facts.
            scheduled_pickup_at: Corrected reserved pickup instant, ISO 8601 with offset.
            scheduled_return_at: Corrected reserved return instant; after pickup.
            hourly_rate_cents: Corrected hourly rate in USD cents, greater than zero.
            included_miles: Corrected whole-mile allowance.
            excess_mile_rate_cents: Corrected USD cents per excess mile.
            late_grace_minutes: Corrected late grace in minutes.
            late_fee_cents_per_hour: Corrected late fee in USD cents per hour started.
            protection_option_label: Corrected protection option label.
            protection_fee_cents: Corrected protection fee in USD cents; 0 means none.
            pickup_odometer_miles: Pickup odometer in whole miles; required to price mileage.
            released_at: Release instant observed at pickup, ISO 8601 with offset.

        Returns:
            {"snapshot": {...}} for the new CURRENT version with supersedes_snapshot_version
            and correction_reason set; otherwise an error envelope and unchanged state.
        """
        try:
            booking = self._require_str(booking_reference, "booking_reference")
            reason = self._require_text(correction_reason, "correction_reason", "correction_reason")
            prior = self._require_current_snapshot(booking)
            fields = self._validate_snapshot_inputs(
                member_reference,
                fleet_number,
                scheduled_pickup_at,
                scheduled_return_at,
                hourly_rate_cents,
                included_miles,
                excess_mile_rate_cents,
                late_grace_minutes,
                late_fee_cents_per_hour,
                protection_option_label,
                protection_fee_cents,
                pickup_odometer_miles,
                released_at,
            )
            new_effective_pickup = datetime.fromisoformat(
                fields["released_at"] or fields["scheduled_pickup_at"]
            )
            for recorded in self._current_return_facts_for_booking(booking):
                if datetime.fromisoformat(recorded.returned_at) < new_effective_pickup:
                    raise _Refusal(
                        "conflict",
                        f"the corrected effective pickup {new_effective_pickup.isoformat()} would be "
                        f"after the recorded return {recorded.returned_at} on return ticket "
                        f"{recorded.return_ticket_reference}; the pickup must not postdate the return",
                        "released_at",
                    )
            if fields["fleet_number"] != prior.fleet_number:
                if self._current_return_facts_for_booking(booking):
                    raise _Refusal(
                        "conflict",
                        "fleet_number cannot change while CURRENT return facts exist for this booking",
                        "fleet_number",
                    )
            snapshot_id = self._next_snapshot_id()
            snap = BookingSnapshot(
                snapshot_id=snapshot_id,
                snapshot_version=prior.snapshot_version + 1,
                status="CURRENT",
                recorded_at=self._now(),
                booking_reference=booking,
                supersedes_snapshot_version=prior.snapshot_version,
                correction_reason=reason,
                **fields,
            )
            retired = prior.model_copy(update={"status": "SUPERSEDED"})
            self.config.snapshots[prior.snapshot_id] = retired
            self.config.snapshots[snapshot_id] = snap
            self._append_event(
                "SNAPSHOT_CORRECTED",
                booking,
                f"Snapshot version {snap.snapshot_version} recorded, replacing version "
                f"{prior.snapshot_version}: {_money(snap.hourly_rate_cents)}/hour, "
                f"{snap.included_miles} miles included",
                snapshot_id=snapshot_id,
            )
            return {"snapshot": _snapshot_out(snap)}
        except _Refusal as exc:
            return exc.as_dict()

    @tool
    def get_return_facts(
        self,
        return_ticket_reference: Optional[str] = None,
        booking_reference: Optional[str] = None,
    ) -> dict:
        """Read ChargeSheet's transcription of ReturnBay's return ticket.

        With return_ticket_reference alone, returns the CURRENT version for that ticket.
        With booking_reference alone, returns every version recorded for that booking,
        newest first. With both, returns the versions for that ticket on that booking.

        Args:
            return_ticket_reference: ReturnBay return ticket reference; omit to search by booking.
            booking_reference: BookingBoard booking reference; omit when reading a single ticket.

        Returns:
            {"return_facts": {...}} for a single ticket, or {"return_facts": [...]} newest
            first when filtering by booking; otherwise an error envelope.
        """
        try:
            ticket = None
            if return_ticket_reference is not None:
                ticket = self._require_str(return_ticket_reference, "return_ticket_reference")
            booking = None
            if booking_reference is not None:
                booking = self._require_str(booking_reference, "booking_reference")
            if ticket is None and booking is None:
                raise _Refusal(
                    "validation_error",
                    "provide return_ticket_reference, booking_reference, or both",
                    "return_ticket_reference",
                )
            rows = list(self.config.return_facts.values())
            if ticket is not None:
                rows = [r for r in rows if r.return_ticket_reference == ticket]
            if booking is not None:
                rows = [r for r in rows if r.booking_reference == booking]
            if not rows:
                raise _Refusal(
                    "not_found",
                    "no return facts match the supplied references",
                    "return_ticket_reference" if ticket is not None else "booking_reference",
                )
            if ticket is not None and booking is None:
                current = [r for r in rows if r.status == "CURRENT"]
                if not current:
                    raise _Refusal(
                        "not_found",
                        f"return ticket {ticket} has no CURRENT return facts",
                        "return_ticket_reference",
                    )
                return {"return_facts": _return_facts_out(current[0])}
            rows.sort(key=lambda r: (r.version, r.return_facts_id), reverse=True)
            return {"return_facts": [_return_facts_out(r) for r in rows]}
        except _Refusal as exc:
            return exc.as_dict()

    def _validate_return_inputs(
        self,
        snap: BookingSnapshot,
        returned_at: object,
        odometer_in_miles: object,
    ) -> dict:
        returned_dt = self._instant(returned_at, "returned_at")
        effective = datetime.fromisoformat(self._effective_pickup(snap))
        if returned_dt < effective:
            raise _Refusal(
                "validation_error",
                f"returned_at must not be before the effective pickup {self._effective_pickup(snap)}",
                "returned_at",
            )
        if returned_dt > self._now_dt():
            raise _Refusal(
                "validation_error",
                "returned_at must not be later than the current time",
                "returned_at",
            )
        odometer = self._require_int(odometer_in_miles, "odometer_in_miles", 0)
        if snap.pickup_odometer_miles is not None and odometer < snap.pickup_odometer_miles:
            raise _Refusal(
                "validation_error",
                f"odometer_in_miles must not be below the snapshot pickup odometer {snap.pickup_odometer_miles}",
                "odometer_in_miles",
            )
        return {"returned_at": returned_dt.isoformat(), "odometer_in_miles": odometer}

    def _prepare_settlement(self, booking_reference: object, return_ticket_reference: object) -> dict:
        booking = self._require_str(booking_reference, "booking_reference")
        ticket = self._require_str(return_ticket_reference, "return_ticket_reference")
        snap = self._require_current_snapshot(booking)
        facts = self._current_return_facts(ticket)
        if facts is None:
            raise _Refusal(
                "prerequisite_missing",
                f"no CURRENT return facts recorded for return ticket {ticket}",
                "return_ticket_reference",
            )
        if facts.booking_reference != booking:
            raise _Refusal(
                "identity_mismatch",
                f"return ticket {ticket} belongs to booking {facts.booking_reference}, not {booking}",
                "booking_reference",
            )
        if facts.fleet_number != snap.fleet_number:
            raise _Refusal(
                "identity_mismatch",
                f"return ticket {ticket} fleet_number {facts.fleet_number} does not match the CURRENT "
                f"snapshot fleet_number {snap.fleet_number}",
                "fleet_number",
            )
        if snap.pickup_odometer_miles is None:
            raise _Refusal(
                "prerequisite_missing",
                "pickup_odometer_miles is not recorded on the CURRENT snapshot for this booking",
                "booking_reference",
            )
        if facts.odometer_in_miles < snap.pickup_odometer_miles:
            raise _Refusal(
                "validation_error",
                f"return odometer {facts.odometer_in_miles} is below the pickup odometer "
                f"{snap.pickup_odometer_miles}",
                "return_ticket_reference",
            )
        effective_pickup_at = self._effective_pickup(snap)
        if datetime.fromisoformat(facts.returned_at) < datetime.fromisoformat(effective_pickup_at):
            raise _Refusal(
                "conflict",
                f"return ticket {ticket} returned {facts.returned_at}, before the effective pickup "
                f"{effective_pickup_at} of the CURRENT snapshot",
                "returned_at",
            )
        calc = self._compute(snap, facts)
        return {"booking_reference": booking, "return_ticket_reference": ticket, "snapshot": snap, "return_facts": facts, "calc": calc}

    @tool
    def record_return_facts(
        self,
        return_ticket_reference: str,
        booking_reference: str,
        fleet_number: str,
        returned_at: DateTimeStr,
        odometer_in_miles: int,
        condition_summary: str,
        fault_observed: bool,
        faults: List[str],
    ) -> dict:
        """Transcribe ReturnBay's return ticket as return-facts version 1.

        Requires a CURRENT booking snapshot for booking_reference whose fleet_number equals
        this ticket's fleet number. Refuses when returned_at is before the snapshot's effective
        pickup or after the current time, when the odometer is below the recorded pickup
        odometer, when a date-time carries no UTC offset, and when the ticket already has a
        CURRENT record (use correct_return_facts). Fault notes are stored descriptively and
        never change an amount or block settlement.

        Args:
            return_ticket_reference: ReturnBay return ticket reference being transcribed.
            booking_reference: BookingBoard booking reference the ticket belongs to.
            fleet_number: Fleet number on the return ticket; must match the snapshot.
            returned_at: Authoritative return instant, ISO 8601 with offset (PDT).
            odometer_in_miles: Whole-mile odometer reading at return.
            condition_summary: Return attendant's condition summary copied from the ticket.
            fault_observed: Whether the ticket reports a fault; descriptive only.
            faults: Free-text fault observations; empty list when none.

        Returns:
            {"return_facts": {...}} for the new CURRENT version 1 with its return_facts_id;
            otherwise an error envelope and unchanged state.
        """
        try:
            ticket = self._require_str(return_ticket_reference, "return_ticket_reference")
            booking = self._require_str(booking_reference, "booking_reference")
            fleet = self._require_str(fleet_number, "fleet_number")
            snap = self._require_current_snapshot(booking)
            if fleet != snap.fleet_number:
                raise _Refusal(
                    "identity_mismatch",
                    f"fleet_number {fleet} does not match the CURRENT snapshot fleet_number "
                    f"{snap.fleet_number} for booking {booking}",
                    "fleet_number",
                )
            if self._current_return_facts(ticket) is not None:
                raise _Refusal(
                    "conflict",
                    f"return ticket {ticket} already has CURRENT return facts; use correct_return_facts",
                    "return_ticket_reference",
                )
            values = self._validate_return_inputs(snap, returned_at, odometer_in_miles)
            summary = self._require_str(condition_summary, "condition_summary")
            fault_flag = self._require_bool(fault_observed, "fault_observed")
            fault_list = self._require_faults(faults)
            facts_id = self._next_return_facts_id()
            facts = ReturnFacts(
                return_facts_id=facts_id,
                return_ticket_reference=ticket,
                version=1,
                status="CURRENT",
                booking_reference=booking,
                fleet_number=fleet,
                received_at=self._now(),
                condition_summary=summary,
                fault_observed=fault_flag,
                faults=fault_list,
                supersedes_return_facts_id=None,
                correction_reason=None,
                **values,
            )
            self.config.return_facts[facts_id] = facts
            self._append_event(
                "RETURN_FACTS_RECORDED",
                booking,
                f"Return ticket {ticket} recorded: returned {facts.returned_at}, "
                f"odometer {facts.odometer_in_miles} miles",
                return_facts_id=facts_id,
            )
            return {"return_facts": _return_facts_out(facts)}
        except _Refusal as exc:
            return exc.as_dict()

    @tool
    def correct_return_facts(
        self,
        return_ticket_reference: str,
        correction_reason: str,
        returned_at: DateTimeStr,
        odometer_in_miles: int,
        condition_summary: str,
        fault_observed: bool,
        faults: List[str],
        corrected_return_ticket_reference: Optional[str] = None,
    ) -> dict:
        """Replace a return-facts transcription with a corrected CURRENT version.

        Use when ReturnBay corrected the ticket or it was transcribed wrongly. The prior version
        is retired as SUPERSEDED and stays readable; a posted charge changes only after
        resettle_charge runs. Refuses when no CURRENT version exists for the ticket, when
        correction_reason is blank, when returned_at is before the effective pickup or after the
        current time, and when the odometer is below the snapshot's pickup odometer.

        Args:
            return_ticket_reference: Return ticket reference of the CURRENT record to correct.
            correction_reason: Why the prior transcription was wrong; required and stored.
            returned_at: Corrected return instant, ISO 8601 with offset.
            odometer_in_miles: Corrected whole-mile odometer reading.
            condition_summary: Corrected condition summary.
            fault_observed: Corrected fault flag; descriptive only.
            faults: Corrected free-text fault observations.
            corrected_return_ticket_reference: Correct ReturnBay ticket reference when the
                original was mis-keyed; omit to keep the current reference.

        Returns:
            {"return_facts": {...}} for the new CURRENT version with
            supersedes_return_facts_id and correction_reason set; otherwise an error envelope.
        """
        try:
            ticket = self._require_str(return_ticket_reference, "return_ticket_reference")
            reason = self._require_text(correction_reason, "correction_reason", "correction_reason")
            prior = self._current_return_facts(ticket)
            if prior is None:
                raise _Refusal(
                    "not_found",
                    f"no CURRENT return facts recorded for return ticket {ticket}",
                    "return_ticket_reference",
                )
            snap = self._require_current_snapshot(prior.booking_reference)
            values = self._validate_return_inputs(snap, returned_at, odometer_in_miles)
            summary = self._require_str(condition_summary, "condition_summary")
            fault_flag = self._require_bool(fault_observed, "fault_observed")
            fault_list = self._require_faults(faults)
            new_ticket = ticket
            if corrected_return_ticket_reference is not None:
                new_ticket = self._require_str(
                    corrected_return_ticket_reference, "corrected_return_ticket_reference"
                )
                if new_ticket != ticket and self._current_return_facts(new_ticket) is not None:
                    raise _Refusal(
                        "conflict",
                        f"return ticket {new_ticket} already has CURRENT return facts",
                        "corrected_return_ticket_reference",
                    )
            facts_id = self._next_return_facts_id()
            facts = ReturnFacts(
                return_facts_id=facts_id,
                return_ticket_reference=new_ticket,
                version=prior.version + 1,
                status="CURRENT",
                booking_reference=prior.booking_reference,
                fleet_number=prior.fleet_number,
                received_at=self._now(),
                condition_summary=summary,
                fault_observed=fault_flag,
                faults=fault_list,
                supersedes_return_facts_id=prior.return_facts_id,
                correction_reason=reason,
                **values,
            )
            self.config.return_facts[prior.return_facts_id] = prior.model_copy(
                update={"status": "SUPERSEDED"}
            )
            self.config.return_facts[facts_id] = facts
            self._append_event(
                "RETURN_FACTS_CORRECTED",
                facts.booking_reference,
                f"Return facts version {facts.version} recorded for ticket {new_ticket}, replacing "
                f"{prior.return_facts_id}: returned {facts.returned_at}, odometer "
                f"{facts.odometer_in_miles} miles",
                return_facts_id=facts_id,
            )
            return {"return_facts": _return_facts_out(facts)}
        except _Refusal as exc:
            return exc.as_dict()

    @tool
    def preview_settlement(self, booking_reference: str, return_ticket_reference: str) -> dict:
        """Compute the full line breakdown and total without posting a charge.

        Reads only the CURRENT snapshot and CURRENT return facts. Refuses when the snapshot, the
        return facts or the snapshot's pickup_odometer_miles is missing, when the return facts
        contradict the booking or fleet number, when the return odometer is below the pickup
        odometer, and when the booking already carries a SETTLED charge (change it through
        resettle_charge). Prior VOIDED or SUPERSEDED documents are listed for context only.

        Time charges use max(1, ceil(actual elapsed hours)), starting at released_at when
        present, otherwise scheduled_pickup_at. Grace never subtracts from actual use:
        it only waives the late fee until scheduled_return_at plus late_grace_minutes.
        Each started hour beyond that instant incurs the quoted late fee, including
        fractional minutes or seconds. late_minutes reports completed late minutes.
        Mileage is max(0, return odometer - pickup odometer - included_miles); protection
        is the fixed quoted booking fee. Each line rounds half-up to integer USD cents.

        Args:
            booking_reference: BookingBoard booking reference to price.
            return_ticket_reference: ReturnBay return ticket reference supplying time and odometer.

        Returns:
            {"preview": {...}} with effective_pickup_at, billed_hours, miles_driven,
            excess_miles, late_minutes, late_hours_charged, ordered lines, subtotal_cents,
            total_cents and prior_charge_references; otherwise an error envelope.
        """
        try:
            prepared = self._prepare_settlement(booking_reference, return_ticket_reference)
            booking = prepared["booking_reference"]
            snap = prepared["snapshot"]
            facts = prepared["return_facts"]
            calc = prepared["calc"]
            if self._settled_charge(booking) is not None:
                raise _Refusal(
                    "conflict",
                    f"booking {booking} already carries a SETTLED charge; use resettle_charge",
                    "booking_reference",
                )
            prior_refs = [doc.charge_reference for doc in self._documents_for(booking)]
            return {
                "preview": {
                    "booking_reference": booking,
                    "return_ticket_reference": facts.return_ticket_reference,
                    "snapshot_id": snap.snapshot_id,
                    "snapshot_version_used": snap.snapshot_version,
                    "return_facts_id": facts.return_facts_id,
                    "member_reference": snap.member_reference,
                    "fleet_number": snap.fleet_number,
                    "currency": CURRENCY,
                    "effective_pickup_at": calc["effective_pickup_at"],
                    "billed_hours": calc["billed_hours"],
                    "miles_driven": calc["miles_driven"],
                    "included_miles": calc["included_miles"],
                    "excess_miles": calc["excess_miles"],
                    "late_minutes": calc["late_minutes"],
                    "late_hours_charged": calc["late_hours_charged"],
                    "lines": [line.model_dump() for line in calc["lines"]],
                    "subtotal_cents": calc["subtotal_cents"],
                    "total_cents": calc["total_cents"],
                    "prior_charge_references": prior_refs,
                }
            }
        except _Refusal as exc:
            return exc.as_dict()

    @tool
    def settle_charge(self, booking_reference: str, return_ticket_reference: str) -> dict:
        """Post the settled charge for one booking and one return ticket.

        Applies the same prerequisites and calculation as preview_settlement and freezes the
        lines and total on a version 1 SETTLED document whose net_total_cents equals its total.
        If a SETTLED charge already exists for the booking it is returned unchanged with
        already_settled true and nothing is written. After a voided document the next document
        takes version prior+1 and points supersedes_charge_reference at the voided one. Refuses
        when the booking's only document is a NO_CHARGE record.

        Args:
            booking_reference: BookingBoard booking reference to settle.
            return_ticket_reference: ReturnBay return ticket reference whose time and odometer
                price the trip.

        Returns:
            {"already_settled": bool, "charge": {...}} with the charge_reference, frozen lines
            and totals the reservations coordinator uses to close the booking out.
        """
        try:
            booking = self._require_str(booking_reference, "booking_reference")
            existing = self._settled_charge(booking)
            if existing is not None:
                return {"already_settled": True, "charge": _settlement_out(existing)}
            documents = self._documents_for(booking)
            if documents and all(doc.status == "NO_CHARGE" for doc in documents):
                raise _Refusal(
                    "invalid_state",
                    f"booking {booking} is closed with no-charge record "
                    f"{documents[-1].charge_reference}; void it first if it was wrong",
                    "booking_reference",
                )
            prepared = self._prepare_settlement(booking_reference, return_ticket_reference)
            snap = prepared["snapshot"]
            facts = prepared["return_facts"]
            calc = prepared["calc"]
            prior_version = max((doc.version for doc in documents), default=0)
            supersedes = None
            if documents:
                latest = documents[-1]
                if latest.status == "VOIDED":
                    supersedes = latest.charge_reference
            charge_id = self._next_charge_id()
            doc = Settlement(
                charge_reference=charge_id,
                booking_reference=booking,
                return_ticket_reference=facts.return_ticket_reference,
                return_facts_id=facts.return_facts_id,
                snapshot_id=snap.snapshot_id,
                snapshot_version_used=snap.snapshot_version,
                member_reference=snap.member_reference,
                fleet_number=snap.fleet_number,
                version=prior_version + 1,
                status="SETTLED",
                currency=CURRENCY,
                settled_at=self._now(),
                effective_pickup_at=calc["effective_pickup_at"],
                billed_hours=calc["billed_hours"],
                miles_driven=calc["miles_driven"],
                included_miles=calc["included_miles"],
                excess_miles=calc["excess_miles"],
                late_minutes=calc["late_minutes"],
                late_hours_charged=calc["late_hours_charged"],
                lines=calc["lines"],
                subtotal_cents=calc["subtotal_cents"],
                total_cents=calc["total_cents"],
                net_total_cents=calc["total_cents"],
                supersedes_charge_reference=supersedes,
                adjustment_of_charge_reference=None,
                correction_reason=None,
                voided_at=None,
                void_reason=None,
                void_credit_cents=0,
                no_charge_reason=None,
            )
            self.config.settlements[charge_id] = doc
            self._append_event(
                "CHARGE_SETTLED",
                booking,
                f"Charge {charge_id} posted for {doc.total_cents} cents {CURRENCY}",
                charge_reference=charge_id,
                snapshot_id=snap.snapshot_id,
                return_facts_id=facts.return_facts_id,
            )
            return {"already_settled": False, "charge": _settlement_out(doc)}
        except _Refusal as exc:
            return exc.as_dict()

    def _require_date(self, value: object, field_name: str) -> date:
        if not isinstance(value, str):
            raise _Refusal("validation_error", f"{field_name} must be a YYYY-MM-DD date string", field_name)
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            raise _Refusal("validation_error", f"{field_name} must be a YYYY-MM-DD date", field_name)
        if parsed.isoformat() != value:
            raise _Refusal("validation_error", f"{field_name} must be a YYYY-MM-DD date", field_name)
        return parsed

    def _sorted_settlements(self) -> List[Settlement]:
        rows = list(self.config.settlements.values())
        rows.sort(
            key=lambda s: (datetime.fromisoformat(s.settled_at), s.version, s.charge_reference),
            reverse=True,
        )
        return rows

    @tool
    def resettle_charge(self, booking_reference: str, correction_reason: str) -> dict:
        """Supersede a live charge and post only the signed difference as a delta document.

        Recomputes from the CURRENT snapshot and the CURRENT return facts of the booking's
        ticket, retires the prior SETTLED document as SUPERSEDED, and posts the next version
        with one ADJUSTMENT line when the amount rose or one CREDIT line when it fell. Refuses
        when the booking has no charge, when the live document is SUPERSEDED or VOIDED, when
        correction_reason is blank, and when the recomputed total equals the prior total.

        Args:
            booking_reference: Booking whose live charge is being superseded.
            correction_reason: Why the charge is being recomputed; required and stored.

        Returns:
            {"superseded_charge_reference": str, "charge": {...}} for the new SETTLED delta
            document with its signed total_cents and net_total_cents; otherwise an error envelope.
        """
        try:
            booking = self._require_str(booking_reference, "booking_reference")
            reason = self._require_text(correction_reason, "correction_reason", "correction_reason")
            documents = self._documents_for(booking)
            if not documents:
                raise _Refusal(
                    "prerequisite_missing",
                    f"booking {booking} has no posted charge to resettle",
                    "booking_reference",
                )
            prior = None
            for doc in documents:
                if doc.status == "SETTLED":
                    prior = doc
            if prior is None:
                latest = documents[-1]
                raise _Refusal(
                    "invalid_state",
                    f"charge {latest.charge_reference} is {latest.status} and cannot be resettled",
                    "booking_reference",
                )
            facts = self._current_return_facts(prior.return_ticket_reference or "")
            if facts is None:
                candidates = self._current_return_facts_for_booking(booking)
                if len(candidates) == 1:
                    facts = candidates[0]
            if facts is None:
                raise _Refusal(
                    "prerequisite_missing",
                    f"no CURRENT return facts recorded for booking {booking}",
                    "booking_reference",
                )
            prepared = self._prepare_settlement(booking, facts.return_ticket_reference)
            snap = prepared["snapshot"]
            facts = prepared["return_facts"]
            calc = prepared["calc"]
            new_total = calc["total_cents"]
            prior_net = prior.net_total_cents
            delta = new_total - prior_net
            if delta == 0:
                raise _Refusal(
                    "conflict",
                    "recomputed total equals the prior charge total; nothing to post",
                    "booking_reference",
                )
            if delta > 0:
                line = _make_line(
                    "ADJUSTMENT",
                    f"Correction: booking {booking} increased by {_money(delta)} "
                    f"over charge {prior.charge_reference}",
                    1,
                    "booking",
                    delta,
                    "charge",
                )
            else:
                line = _make_line(
                    "CREDIT",
                    f"Correction: booking {booking} reduced by {_money(-delta)} "
                    f"from charge {prior.charge_reference}",
                    1,
                    "booking",
                    -delta,
                    "credit",
                )
            charge_id = self._next_charge_id()
            doc = Settlement(
                charge_reference=charge_id,
                booking_reference=booking,
                return_ticket_reference=facts.return_ticket_reference,
                return_facts_id=facts.return_facts_id,
                snapshot_id=snap.snapshot_id,
                snapshot_version_used=snap.snapshot_version,
                member_reference=snap.member_reference,
                fleet_number=snap.fleet_number,
                version=prior.version + 1,
                status="SETTLED",
                currency=CURRENCY,
                settled_at=self._now(),
                effective_pickup_at=calc["effective_pickup_at"],
                billed_hours=calc["billed_hours"],
                miles_driven=calc["miles_driven"],
                included_miles=calc["included_miles"],
                excess_miles=calc["excess_miles"],
                late_minutes=calc["late_minutes"],
                late_hours_charged=calc["late_hours_charged"],
                lines=[line],
                subtotal_cents=delta,
                total_cents=delta,
                net_total_cents=new_total,
                supersedes_charge_reference=prior.charge_reference,
                adjustment_of_charge_reference=prior.charge_reference,
                correction_reason=reason,
                voided_at=None,
                void_reason=None,
                void_credit_cents=0,
                no_charge_reason=None,
            )
            self.config.settlements[prior.charge_reference] = prior.model_copy(
                update={"status": "SUPERSEDED"}
            )
            self.config.settlements[charge_id] = doc
            self._append_event(
                "CHARGE_RESETTLED",
                booking,
                f"Charge {prior.charge_reference} superseded by {charge_id}; delta {delta} cents",
                charge_reference=charge_id,
                snapshot_id=snap.snapshot_id,
                return_facts_id=facts.return_facts_id,
            )
            return {
                "superseded_charge_reference": prior.charge_reference,
                "charge": _settlement_out(doc),
            }
        except _Refusal as exc:
            return exc.as_dict()

    @tool
    def void_charge(self, charge_reference: str, void_reason: str) -> dict:
        """Retire a charge or no-charge record posted in error, keeping it readable.

        Sets status VOIDED, records voided_at from the current clock and the reason, sets
        void_credit_cents to the negated net_total_cents and net_total_cents to 0 while the
        frozen lines, subtotal_cents, total_cents and settled_at stay unchanged. The booking can
        then be settled or closed again at the next version. Refuses an unknown reference, a
        blank reason, an already VOIDED document, and a SUPERSEDED document.

        Args:
            charge_reference: ChargeSheet charge reference of the document to void.
            void_reason: Why it is voided (wrong booking, wrong member, duplicate, no-charge
                issued in error); required and stored.

        Returns:
            {"charge": {...}} for the voided document with voided_at, void_reason,
            void_credit_cents and net_total_cents 0; otherwise an error envelope.
        """
        try:
            reference = self._require_str(charge_reference, "charge_reference")
            reason = self._require_text(void_reason, "void_reason", "void_reason")
            doc = self.config.settlements.get(reference)
            if doc is None:
                raise _Refusal(
                    "not_found",
                    f"charge {reference} does not exist",
                    "charge_reference",
                )
            if doc.status == "VOIDED":
                raise _Refusal(
                    "invalid_state",
                    f"charge {reference} is already VOIDED",
                    "charge_reference",
                )
            if doc.status == "SUPERSEDED":
                raise _Refusal(
                    "invalid_state",
                    f"charge {reference} is SUPERSEDED and cannot be voided",
                    "charge_reference",
                )
            credit = -doc.net_total_cents
            voided = doc.model_copy(
                update={
                    "status": "VOIDED",
                    "voided_at": self._now(),
                    "void_reason": reason,
                    "void_credit_cents": credit,
                    "net_total_cents": 0,
                }
            )
            self.config.settlements[reference] = voided
            self._append_event(
                "CHARGE_VOIDED",
                doc.booking_reference,
                f"Charge {reference} voided; reversing credit {credit} cents",
                charge_reference=reference,
                snapshot_id=doc.snapshot_id,
                return_facts_id=doc.return_facts_id,
            )
            return {"charge": _settlement_out(voided)}
        except _Refusal as exc:
            return exc.as_dict()

    @tool
    def record_no_charge(self, booking_reference: str, no_charge_reason: str) -> dict:
        """Post a zero-total NO_CHARGE record for a booking with no billable usage.

        Use when VehicleYard refused release or the reservation was cancelled before pickup, so
        the reservations coordinator has a charge reference to close the booking out. Refuses
        when no CURRENT snapshot exists, when no_charge_reason is blank, when CURRENT return
        facts exist for the booking, when a SETTLED charge exists, and when a NO_CHARGE record
        already exists (void it first if it was wrong).

        Args:
            booking_reference: BookingBoard booking reference with no billable usage.
            no_charge_reason: Why nothing is billed; required and stored.

        Returns:
            {"charge": {...}} for the new NO_CHARGE document with total_cents 0, empty lines
            and the snapshot's member and fleet references; otherwise an error envelope.
        """
        try:
            booking = self._require_str(booking_reference, "booking_reference")
            reason = self._require_text(no_charge_reason, "no_charge_reason", "no_charge_reason")
            snap = self._require_current_snapshot(booking)
            if self._current_return_facts_for_booking(booking):
                raise _Refusal(
                    "conflict",
                    "CURRENT return facts exist for this booking; settle or void the usage instead",
                    "booking_reference",
                )
            documents = self._documents_for(booking)
            for doc in documents:
                if doc.status in ("SETTLED", "NO_CHARGE"):
                    raise _Refusal(
                        "conflict",
                        f"booking {booking} already carries {doc.status} document "
                        f"{doc.charge_reference}; void it first if it was wrong",
                        "booking_reference",
                    )
            prior_version = max((doc.version for doc in documents), default=0)
            supersedes = documents[-1].charge_reference if documents else None
            charge_id = self._next_charge_id()
            doc = Settlement(
                charge_reference=charge_id,
                booking_reference=booking,
                return_ticket_reference=None,
                return_facts_id=None,
                snapshot_id=snap.snapshot_id,
                snapshot_version_used=snap.snapshot_version,
                member_reference=snap.member_reference,
                fleet_number=snap.fleet_number,
                version=prior_version + 1,
                status="NO_CHARGE",
                currency=CURRENCY,
                settled_at=self._now(),
                effective_pickup_at=None,
                billed_hours=0,
                miles_driven=0,
                included_miles=snap.included_miles,
                excess_miles=0,
                late_minutes=0,
                late_hours_charged=0,
                lines=[],
                subtotal_cents=0,
                total_cents=0,
                net_total_cents=0,
                supersedes_charge_reference=supersedes,
                adjustment_of_charge_reference=None,
                correction_reason=None,
                voided_at=None,
                void_reason=None,
                void_credit_cents=0,
                no_charge_reason=reason,
            )
            self.config.settlements[charge_id] = doc
            self._append_event(
                "NO_CHARGE_RECORDED",
                booking,
                f"No-charge record {charge_id} posted: {reason}",
                charge_reference=charge_id,
                snapshot_id=snap.snapshot_id,
            )
            return {"charge": _settlement_out(doc)}
        except _Refusal as exc:
            return exc.as_dict()

    @tool
    def get_settlement(self, charge_reference: str) -> dict:
        """Read one posted charge document by its ChargeSheet reference.

        Returns the frozen lines and lineage for any status, including SUPERSEDED, VOIDED and
        NO_CHARGE, so the reservations coordinator can confirm the close-out amount.

        Args:
            charge_reference: ChargeSheet charge reference to read.

        Returns:
            {"charge": {...}} with status, currency, lines, total_cents, net_total_cents and
            supersession, void and no-charge fields; otherwise an error envelope.
        """
        try:
            reference = self._require_str(charge_reference, "charge_reference")
            doc = self.config.settlements.get(reference)
            if doc is None:
                raise _Refusal("not_found", f"charge {reference} does not exist", "charge_reference")
            return {"charge": _settlement_out(doc)}
        except _Refusal as exc:
            return exc.as_dict()

    @tool
    def list_settlements(
        self,
        booking_reference: Optional[str] = None,
        fleet_number: Optional[str] = None,
        member_reference: Optional[str] = None,
        status: Optional[Literal["SETTLED", "SUPERSEDED", "VOIDED", "NO_CHARGE"]] = None,
        settled_from: Optional[str] = None,
        settled_to: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Find charge documents by booking, vehicle, member, status or posting date.

        Filters combine with AND and all statuses are included; rows come newest settled_at
        first. Date bounds are inclusive local PDT days in YYYY-MM-DD form.

        Args:
            booking_reference: Restrict to documents for one booking.
            fleet_number: Restrict to documents for one vehicle.
            member_reference: Restrict to documents for one member.
            status: Restrict to SETTLED, SUPERSEDED, VOIDED or NO_CHARGE.
            settled_from: Inclusive earliest settled_at local date, YYYY-MM-DD.
            settled_to: Inclusive latest settled_at local date, YYYY-MM-DD.
            limit: Page size 1 to 100; default 20.
            offset: Rows to skip; default 0.

        Returns:
            {"total", "limit", "offset", "settlements"} where each row carries its charge
            reference, booking, fleet, member, version, status, settled_at, total_cents,
            net_total_cents and line_count; otherwise an error envelope.
        """
        try:
            page_limit = 20 if limit is None else self._require_int(limit, "limit", 1)
            if page_limit > 100:
                raise _Refusal("validation_error", "limit must be at most 100", "limit")
            page_offset = 0 if offset is None else self._require_int(offset, "offset", 0)
            if status is not None and status not in SETTLEMENT_STATUSES:
                raise _Refusal(
                    "validation_error",
                    "status must be one of SETTLED, SUPERSEDED, VOIDED, NO_CHARGE",
                    "status",
                )
            from_date = None if settled_from is None else self._require_date(settled_from, "settled_from")
            to_date = None if settled_to is None else self._require_date(settled_to, "settled_to")
            rows = self._sorted_settlements()
            if booking_reference is not None:
                booking = self._require_str(booking_reference, "booking_reference")
                rows = [s for s in rows if s.booking_reference == booking]
            if fleet_number is not None:
                fleet = self._require_str(fleet_number, "fleet_number")
                rows = [s for s in rows if s.fleet_number == fleet]
            if member_reference is not None:
                member = self._require_str(member_reference, "member_reference")
                rows = [s for s in rows if s.member_reference == member]
            if status is not None:
                rows = [s for s in rows if s.status == status]
            if from_date is not None:
                rows = [s for s in rows if self._local_date(s.settled_at) >= from_date]
            if to_date is not None:
                rows = [s for s in rows if self._local_date(s.settled_at) <= to_date]
            total = len(rows)
            page = rows[page_offset : page_offset + page_limit]
            return {
                "total": total,
                "limit": page_limit,
                "offset": page_offset,
                "settlements": [
                    {
                        "charge_reference": s.charge_reference,
                        "booking_reference": s.booking_reference,
                        "fleet_number": s.fleet_number,
                        "member_reference": s.member_reference,
                        "version": s.version,
                        "status": s.status,
                        "currency": s.currency,
                        "settled_at": s.settled_at,
                        "total_cents": s.total_cents,
                        "net_total_cents": s.net_total_cents,
                        "line_count": len(s.lines),
                    }
                    for s in page
                ],
            }
        except _Refusal as exc:
            return exc.as_dict()

    @tool
    def list_charge_events(
        self,
        booking_reference: Optional[str] = None,
        charge_reference: Optional[str] = None,
        event_type: Optional[
            Literal[
                "SNAPSHOT_RECORDED",
                "SNAPSHOT_CORRECTED",
                "RETURN_FACTS_RECORDED",
                "RETURN_FACTS_CORRECTED",
                "CHARGE_SETTLED",
                "CHARGE_RESETTLED",
                "CHARGE_VOIDED",
                "NO_CHARGE_RECORDED",
            ]
        ] = None,
        occurred_from: Optional[str] = None,
        occurred_to: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Read the append-only billing audit trail, oldest first.

        Filters combine with AND; date bounds are inclusive local PDT days in YYYY-MM-DD form.

        Args:
            booking_reference: Restrict to events for one booking.
            charge_reference: Restrict to events that produced or affected one charge.
            event_type: Restrict to one of the eight recorded event types.
            occurred_from: Inclusive earliest occurred_at local date, YYYY-MM-DD.
            occurred_to: Inclusive latest occurred_at local date, YYYY-MM-DD.
            limit: Page size 1 to 200; default 50.
            offset: Rows to skip; default 0.

        Returns:
            {"total", "limit", "offset", "events"} where each event carries its event_id,
            event_type, occurred_at, booking, charge, snapshot and return-facts references and
            a summary; otherwise an error envelope.
        """
        try:
            page_limit = 50 if limit is None else self._require_int(limit, "limit", 1)
            if page_limit > 200:
                raise _Refusal("validation_error", "limit must be at most 200", "limit")
            page_offset = 0 if offset is None else self._require_int(offset, "offset", 0)
            if event_type is not None and event_type not in EVENT_TYPES:
                raise _Refusal(
                    "validation_error",
                    "event_type is not a known billing event type",
                    "event_type",
                )
            from_date = None if occurred_from is None else self._require_date(occurred_from, "occurred_from")
            to_date = None if occurred_to is None else self._require_date(occurred_to, "occurred_to")
            rows = list(self.config.events.values())
            if booking_reference is not None:
                booking = self._require_str(booking_reference, "booking_reference")
                rows = [e for e in rows if e.booking_reference == booking]
            if charge_reference is not None:
                charge = self._require_str(charge_reference, "charge_reference")
                rows = [e for e in rows if e.charge_reference == charge]
            if event_type is not None:
                rows = [e for e in rows if e.event_type == event_type]
            if from_date is not None:
                rows = [e for e in rows if self._local_date(e.occurred_at) >= from_date]
            if to_date is not None:
                rows = [e for e in rows if self._local_date(e.occurred_at) <= to_date]
            rows.sort(key=lambda e: (datetime.fromisoformat(e.occurred_at), e.event_id))
            total = len(rows)
            page = rows[page_offset : page_offset + page_limit]
            return {
                "total": total,
                "limit": page_limit,
                "offset": page_offset,
                "events": [
                    {
                        "event_id": e.event_id,
                        "event_type": e.event_type,
                        "occurred_at": e.occurred_at,
                        "booking_reference": e.booking_reference,
                        "charge_reference": e.charge_reference,
                        "snapshot_id": e.snapshot_id,
                        "return_facts_id": e.return_facts_id,
                        "summary": e.summary,
                    }
                    for e in page
                ],
            }
        except _Refusal as exc:
            return exc.as_dict()


TOOL_CLASS = ChargeSheet
