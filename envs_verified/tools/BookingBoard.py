"""BookingBoard: the reservations desk of the Alder Commons car-sharing cooperative."""

import math
from datetime import date, datetime
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

OPENING_TIME = "2026-07-24T16:00:00-07:00"

BOOKING_STATUSES: List[str] = [
    "draft",
    "reserved",
    "released",
    "returned",
    "settled",
    "release_refused",
    "eligibility_hold",
    "cancelled",
    "discarded",
]

REFUSAL_REASON_CODES: List[str] = [
    "lock_fault",
    "lock_unresponsive",
    "range_insufficient",
    "vehicle_unavailable",
    "vehicle_disabled",
    "fleet_number_mismatch",
    "other",
]

CANCEL_REASON_CODES: List[str] = [
    "member_request",
    "member_ineligible",
    "vehicle_unavailable",
    "maintenance_hold",
    "release_refused",
    "duplicate_booking",
    "no_show",
    "other",
]

LOCK_STATES: List[str] = ["locked", "unlocked", "unresponsive"]
AVAILABILITY_STATES: List[str] = ["available", "unavailable"]

StatusLiteral = Literal[
    "draft",
    "reserved",
    "released",
    "returned",
    "settled",
    "release_refused",
    "eligibility_hold",
    "cancelled",
    "discarded",
]
RefusalCodeLiteral = Literal[
    "lock_fault",
    "lock_unresponsive",
    "range_insufficient",
    "vehicle_unavailable",
    "vehicle_disabled",
    "fleet_number_mismatch",
    "other",
]
CancelCodeLiteral = Literal[
    "member_request",
    "member_ineligible",
    "vehicle_unavailable",
    "maintenance_hold",
    "release_refused",
    "duplicate_booking",
    "no_show",
    "other",
]
EventTypeLiteral = Literal[
    "draft_created",
    "draft_updated",
    "draft_discarded",
    "confirmed",
    "rescheduled",
    "reassigned",
    "cancelled",
    "eligibility_result_recorded",
    "pickup_recorded",
    "return_recorded",
    "return_corrected",
    "charge_recorded",
    "charge_superseded",
    "hold_flagged",
    "hold_cleared",
]

ScalarValue = Union[str, int, float, bool]

_UNSET = "__unset__"


# ---------------------------------------------------------------------------
# pure validation helpers
# ---------------------------------------------------------------------------


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    """Build the shared refusal envelope."""
    payload: Dict[str, object] = {"code": code, "message": message}
    if field is not None:
        payload["field"] = field
    return {"error": payload}


def _parse_ts(value: str, field: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an RFC 3339 timestamp string with an explicit UTC offset")
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{field} is not a valid RFC 3339 timestamp: {value!r}")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(
            f"{field} must carry an explicit UTC offset such as -07:00: {value!r}"
        )
    return parsed


def _parse_day(value: str, field: str) -> date:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a YYYY-MM-DD date string")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{field} must be a YYYY-MM-DD date string: {value!r}")
    if parsed.isoformat() != value:
        raise ValueError(f"{field} must be a zero-padded YYYY-MM-DD date string: {value!r}")
    return parsed


def _require_str(value: str, field: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string")
    return value


def _require_text(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value


def _require_bool(value: bool, field: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{field} must be a boolean")
    return value


def _require_int(value: int, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field} must be an integer")
    return value


def _require_count(value: int, field: str) -> int:
    number = _require_int(value, field)
    if number < 0:
        raise ValueError(f"{field} must be zero or greater")
    return number


def _require_number(value: float, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{field} must be a finite number")
    if number < 0:
        raise ValueError(f"{field} must be zero or greater")
    return number


def _flatten(
    prefix: str, value: Union[dict, list, str, int, float, bool, None]
) -> Dict[str, Optional[ScalarValue]]:
    if isinstance(value, dict):
        flat: Dict[str, Optional[ScalarValue]] = {}
        for key in value:
            child = f"{prefix}.{key}" if prefix else str(key)
            flat.update(_flatten(child, value[key]))
        return flat
    if isinstance(value, list):
        return {prefix: len(value)}
    return {prefix: value}


def _diff(
    prior: Dict[str, Optional[ScalarValue]], new: Dict[str, Optional[ScalarValue]]
) -> List["FieldChange"]:
    changes: List["FieldChange"] = []
    keys = list(prior.keys()) + [key for key in new.keys() if key not in prior]
    for key in keys:
        before = prior.get(key)
        after = new.get(key)
        if before != after:
            changes.append(FieldChange(field=key, prior_value=before, new_value=after))
    return changes


def _change(field: str, prior_value: Optional[ScalarValue], new_value: Optional[ScalarValue]) -> "FieldChange":
    return FieldChange(field=field, prior_value=prior_value, new_value=new_value)


def _build_eligibility(raw: Dict[str, ScalarValue]) -> "EligibilitySnapshot":
    if not isinstance(raw, dict):
        raise ValueError("eligibility_snapshot must be an object")
    required = ("eligibility_reference", "outcome", "valid_through", "evaluated_at")
    missing = [key for key in required if key not in raw]
    if missing:
        raise ValueError("eligibility_snapshot is missing required keys: " + ", ".join(missing))
    reference = _require_text(raw["eligibility_reference"], "eligibility_snapshot.eligibility_reference")
    outcome = _require_str(raw["outcome"], "eligibility_snapshot.outcome")
    if outcome not in ("eligible", "ineligible"):
        raise ValueError("eligibility_snapshot.outcome must be \"eligible\" or \"ineligible\"")
    valid_through = _parse_day(raw["valid_through"], "eligibility_snapshot.valid_through")
    evaluated_at = _parse_ts(raw["evaluated_at"], "eligibility_snapshot.evaluated_at")
    return EligibilitySnapshot(
        eligibility_reference=reference,
        outcome=outcome,
        valid_through=valid_through.isoformat(),
        evaluated_at=raw["evaluated_at"],
    )


def _build_rate(raw: Dict[str, ScalarValue]) -> "RateSnapshot":
    if not isinstance(raw, dict):
        raise ValueError("rate_snapshot must be an object")
    required = (
        "rate_code",
        "rate_version",
        "currency",
        "hourly_price_cents",
        "minimum_hours",
        "included_miles_per_hour",
        "daily_mileage_cap_miles",
        "excess_mile_price_cents",
        "late_grace_minutes",
        "late_charge_basis",
        "late_flat_fee_cents",
        "cleaning_fee_cents",
        "fuel_return_policy",
    )
    missing = [key for key in required if key not in raw]
    if missing:
        raise ValueError("rate_snapshot is missing required keys: " + ", ".join(missing))
    currency = _require_str(raw["currency"], "rate_snapshot.currency")
    if currency != "USD":
        raise ValueError("rate_snapshot.currency must be \"USD\"")
    return RateSnapshot(
        rate_code=_require_text(raw["rate_code"], "rate_snapshot.rate_code"),
        rate_version=_require_count(raw["rate_version"], "rate_snapshot.rate_version"),
        currency="USD",
        hourly_price_cents=_require_count(raw["hourly_price_cents"], "rate_snapshot.hourly_price_cents"),
        minimum_hours=_require_number(raw["minimum_hours"], "rate_snapshot.minimum_hours"),
        included_miles_per_hour=_require_number(
            raw["included_miles_per_hour"], "rate_snapshot.included_miles_per_hour"
        ),
        daily_mileage_cap_miles=_require_number(
            raw["daily_mileage_cap_miles"], "rate_snapshot.daily_mileage_cap_miles"
        ),
        excess_mile_price_cents=_require_count(
            raw["excess_mile_price_cents"], "rate_snapshot.excess_mile_price_cents"
        ),
        late_grace_minutes=_require_count(raw["late_grace_minutes"], "rate_snapshot.late_grace_minutes"),
        late_charge_basis=_require_text(raw["late_charge_basis"], "rate_snapshot.late_charge_basis"),
        late_flat_fee_cents=_require_count(raw["late_flat_fee_cents"], "rate_snapshot.late_flat_fee_cents"),
        cleaning_fee_cents=_require_count(raw["cleaning_fee_cents"], "rate_snapshot.cleaning_fee_cents"),
        fuel_return_policy=_require_text(raw["fuel_return_policy"], "rate_snapshot.fuel_return_policy"),
    )


def _build_protection(raw: Dict[str, ScalarValue]) -> "ProtectionSnapshot":
    if not isinstance(raw, dict):
        raise ValueError("protection_snapshot must be an object or null")
    required = (
        "protection_option_code",
        "protection_version",
        "per_hour_price_cents",
        "deductible_cents",
    )
    missing = [key for key in required if key not in raw]
    if missing:
        raise ValueError("protection_snapshot is missing required keys: " + ", ".join(missing))
    summary = raw.get("coverage_summary")
    if summary is not None:
        summary = _require_str(summary, "protection_snapshot.coverage_summary")
    return ProtectionSnapshot(
        protection_option_code=_require_text(
            raw["protection_option_code"], "protection_snapshot.protection_option_code"
        ),
        protection_version=_require_count(
            raw["protection_version"], "protection_snapshot.protection_version"
        ),
        per_hour_price_cents=_require_count(
            raw["per_hour_price_cents"], "protection_snapshot.per_hour_price_cents"
        ),
        deductible_cents=_require_count(raw["deductible_cents"], "protection_snapshot.deductible_cents"),
        coverage_summary=summary,
    )


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------


class EligibilitySnapshot(BaseModel):
    """MemberDesk eligibility result copied into the booking."""

    eligibility_reference: str = Field(description="MemberDesk eligibility reference, stored verbatim.")
    outcome: Literal["eligible", "ineligible"] = Field(description="MemberDesk eligibility outcome.")
    valid_through: str = Field(description="Last calendar date the result covers, YYYY-MM-DD.")
    evaluated_at: str = Field(description="RFC 3339 timestamp of the MemberDesk evaluation.")


class RateSnapshot(BaseModel):
    """RateBoard quote terms mapped in by the coordinator and frozen at confirmation."""

    rate_code: str = Field(description="RateBoard rate code.")
    rate_version: int = Field(ge=0, description="RateBoard version of the code.")
    currency: Literal["USD"] = Field(description="Quote currency, always USD.")
    hourly_price_cents: int = Field(ge=0, description="Hourly price in integer USD cents.")
    minimum_hours: float = Field(ge=0, description="Minimum billed hours.")
    included_miles_per_hour: float = Field(ge=0, description="Miles included per rented hour.")
    daily_mileage_cap_miles: float = Field(ge=0, description="Daily mileage cap in miles.")
    excess_mile_price_cents: int = Field(ge=0, description="Excess mile price in integer USD cents.")
    late_grace_minutes: int = Field(ge=0, description="Late-return grace period in minutes.")
    late_charge_basis: str = Field(description="RateBoard late-charge basis label.")
    late_flat_fee_cents: int = Field(ge=0, description="Late flat fee in integer USD cents.")
    cleaning_fee_cents: int = Field(ge=0, description="Cleaning fee in integer USD cents.")
    fuel_return_policy: str = Field(description="RateBoard fuel return policy label.")


class ProtectionSnapshot(BaseModel):
    """The MemberDesk-elected protection option priced by RateBoard."""

    protection_option_code: str = Field(description="Protection option code.")
    protection_version: int = Field(ge=0, description="RateBoard version of the option.")
    per_hour_price_cents: int = Field(ge=0, description="Protection price per hour in USD cents.")
    deductible_cents: int = Field(ge=0, description="Deductible in USD cents.")
    coverage_summary: Optional[str] = Field(default=None, description="Member-readable coverage summary.")


class ReleaseRecord(BaseModel):
    """Mirror of VehicleYard's pickup inspection and release result."""

    result: Literal["released", "refused"] = Field(description="Release result reported by VehicleYard.")
    observed_at: str = Field(description="RFC 3339 time of the inspection.")
    lock_state: Literal["locked", "unlocked", "unresponsive"] = Field(description="Observed lock state.")
    lock_operated: bool = Field(description="Whether the attendant operated the lock.")
    estimated_range_miles: int = Field(ge=0, description="Estimated range in miles.")
    availability: Literal["available", "unavailable"] = Field(description="Availability observed.")
    refusal_reason_code: Optional[str] = Field(default=None, description="Refusal reason code when refused.")
    note: Optional[str] = Field(default=None, description="Attendant note passed through from VehicleYard.")
    recorded_at: str = Field(description="RFC 3339 time BookingBoard mirrored the result.")


class ReturnRecord(BaseModel):
    """Mirror of ReturnBay's return ticket."""

    return_ticket_reference: str = Field(description="ReturnBay-issued return ticket reference.")
    ticket_version: int = Field(ge=1, description="Version of this mirror, starting at 1.")
    returned_at: str = Field(description="RFC 3339 return time reported by ReturnBay.")
    odometer_miles: int = Field(ge=0, description="Odometer reading in miles.")
    condition_summary: str = Field(description="ReturnBay condition summary.")
    fault_reported: bool = Field(description="Whether ReturnBay reported a fault.")
    fault_summary: Optional[str] = Field(default=None, description="Observed fault text.")
    recorded_at: str = Field(description="RFC 3339 time BookingBoard mirrored this version.")
    supersedes: Optional[str] = Field(default=None, description="Prior ticket reference this version replaced.")
    superseded_by: Optional[str] = Field(default=None, description="Replacement ticket reference.")
    correction_reason: Optional[str] = Field(default=None, description="Reason for the correction.")


class ChargeRecord(BaseModel):
    """Mirror of ChargeSheet's settlement."""

    charge_reference: str = Field(description="ChargeSheet-issued charge reference.")
    amount_cents: int = Field(ge=0, description="Settled amount in integer USD cents.")
    currency: Literal["USD"] = Field(description="Charge currency, always USD.")
    settled_at: str = Field(description="RFC 3339 settlement timestamp from ChargeSheet.")
    recorded_at: str = Field(description="RFC 3339 time BookingBoard mirrored the settlement.")
    supersedes: Optional[str] = Field(default=None, description="Prior charge reference this record replaced.")


class MaintenanceHoldNotice(BaseModel):
    """Mirror of ServiceBay's hold report, keyed by fleet number."""

    notice_id: str = Field(description="BookingBoard-issued notice identifier.")
    hold_reference: str = Field(description="ServiceBay-issued hold reference.")
    fleet_number: str = Field(description="VehicleYard fleet number, stored verbatim.")
    notice_type: Literal["placed", "lifted"] = Field(description="placed or lifted.")
    severity: str = Field(description="ServiceBay severity text, stored verbatim.")
    effective_at: str = Field(description="RFC 3339 time the notice takes effect.")
    note: Optional[str] = Field(default=None, description="ServiceBay note.")
    recorded_at: str = Field(description="RFC 3339 time BookingBoard mirrored the notice.")
    affected_booking_references: List[str] = Field(
        default_factory=list, description="Booking references flagged or cleared by this notice."
    )


class FieldChange(BaseModel):
    """One field changed by an accepted write."""

    field: str = Field(description="Field path that changed.")
    prior_value: Optional[ScalarValue] = Field(default=None, description="Value before the write.")
    new_value: Optional[ScalarValue] = Field(default=None, description="Value after the write.")


class BookingEvent(BaseModel):
    """Append-only correction evidence trail entry."""

    event_reference: str = Field(description="BookingBoard-issued event identifier.")
    booking_reference: str = Field(description="Booking the event belongs to.")
    event_type: EventTypeLiteral = Field(description="Kind of accepted write.")
    occurred_at: str = Field(description="RFC 3339 time the event was recorded.")
    reason: Optional[str] = Field(default=None, description="Reason supplied for the change.")
    changed_fields: List[FieldChange] = Field(default_factory=list, description="Fields the write altered.")


class Booking(BaseModel):
    """The reservation of record."""

    booking_reference: str = Field(description="Immutable BookingBoard reference, BB-######.")
    status: StatusLiteral = Field(description="Booking status from the closed catalog.")
    membership_reference: str = Field(description="MemberDesk membership reference.")
    fleet_number: str = Field(description="VehicleYard fleet number, stored verbatim.")
    pickup_at: str = Field(description="RFC 3339 pickup timestamp.")
    return_at: str = Field(description="RFC 3339 return timestamp.")
    estimated_miles: Optional[float] = Field(default=None, description="Advisory mileage estimate in miles.")
    eligibility_snapshot: EligibilitySnapshot = Field(description="MemberDesk eligibility result.")
    rate_snapshot: RateSnapshot = Field(description="Frozen RateBoard quote terms.")
    protection_snapshot: Optional[ProtectionSnapshot] = Field(
        default=None, description="Frozen protection option, null when none was elected."
    )
    release: Optional[ReleaseRecord] = Field(default=None, description="VehicleYard pickup mirror.")
    superseded_releases: List[ReleaseRecord] = Field(
        default_factory=list,
        description="Prior release mirrors kept when reassignment replaces the current one.",
    )
    return_record: Optional[ReturnRecord] = Field(default=None, description="ReturnBay ticket mirror.")
    charge: Optional[ChargeRecord] = Field(default=None, description="ChargeSheet settlement mirror.")
    reassignment_required: bool = Field(default=False, description="Flagged for reassignment by a hold.")
    reassignment_reason: Optional[str] = Field(default=None, description="Cause of the reassignment flag.")
    cancelled_at: Optional[str] = Field(default=None, description="RFC 3339 cancellation time.")
    cancel_reason_code: Optional[str] = Field(default=None, description="Cancellation reason code.")
    cancel_note: Optional[str] = Field(default=None, description="Cancellation note.")
    created_at: str = Field(description="RFC 3339 time the draft was created.")
    confirmed_at: Optional[str] = Field(default=None, description="RFC 3339 time the booking became reserved.")
    updated_at: str = Field(description="RFC 3339 time of the most recent accepted write.")
    revision: int = Field(default=0, ge=0, description="Incremented on every accepted write.")


class BookingBoardState(BaseModel):
    """Complete BookingBoard state."""

    current_time: str = Field(default=OPENING_TIME, description="Current instant in Alder Commons local time.")
    bookings: Dict[str, Booking] = Field(default_factory=dict, description="Bookings keyed by booking_reference.")
    events: Dict[str, BookingEvent] = Field(default_factory=dict, description="Events keyed by event_reference.")
    hold_notices: Dict[str, MaintenanceHoldNotice] = Field(
        default_factory=dict, description="Hold notices keyed by notice_id."
    )
    booking_seq: int = Field(default=0, ge=0, description="Booking reference counter.")
    event_seq: int = Field(default=0, ge=0, description="Event reference counter.")
    hold_seq: int = Field(default=0, ge=0, description="Hold notice counter.")


DATABASE_SCHEMA = [
    EligibilitySnapshot,
    RateSnapshot,
    ProtectionSnapshot,
    ReleaseRecord,
    ReturnRecord,
    ChargeRecord,
    MaintenanceHoldNotice,
    FieldChange,
    BookingEvent,
    Booking,
    BookingBoardState,
]

AUTHORING_POLICY = {
    "seed": ["/bookings", "/events", "/hold_notices"],
    "advance": [],
    "protected": [
        "/bookings/*/booking_reference",
        "/events/*/event_reference",
        "/hold_notices/*/notice_id",
    ],
    "collections": {
        "/bookings": {"key": "booking_reference", "counter": "/booking_seq", "counter_prefix": "BB-"},
        "/events": {"key": "event_reference", "counter": "/event_seq", "counter_prefix": "EV-"},
        "/hold_notices": {"key": "notice_id", "counter": "/hold_seq", "counter_prefix": "HN-"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check BookingBoard's domain invariants for an authored Seed or Advance change."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"unknown authoring mode {mode!r}")
    after_bookings = after.get("bookings") or {}
    for ref, row in after_bookings.items():
        if row.get("booking_reference") != ref:
            raise ValueError(
                f"Booking row {ref} must be stored under its own booking_reference, "
                f"found {row.get('booking_reference')!r}"
            )
        if row.get("status") not in BOOKING_STATUSES:
            raise ValueError(
                f"Booking {ref} has status {row.get('status')!r}; accepted values are {BOOKING_STATUSES}"
            )
    for ref, event in (after.get("events") or {}).items():
        if event.get("booking_reference") not in after_bookings:
            raise ValueError(
                f"Event {ref} references unknown booking {event.get('booking_reference')!r}"
            )
    for notice_id, notice in (after.get("hold_notices") or {}).items():
        if notice.get("notice_id") != notice_id:
            raise ValueError(f"Hold notice row {notice_id} must be stored under its own notice_id")
        for ref in notice.get("affected_booking_references") or []:
            if ref not in after_bookings:
                raise ValueError(f"Hold notice {notice_id} lists unknown booking {ref!r}")
    before_bookings = before.get("bookings") or {}
    for ref, old in before_bookings.items():
        new = after_bookings.get(ref)
        if new is None:
            raise ValueError(
                f"Booking {ref} cannot be deleted; keep the record and change its status instead"
            )
        if int(new.get("revision") or 0) < int(old.get("revision") or 0):
            raise ValueError(
                f"Booking {ref} revision cannot decrease from {old.get('revision')} to {new.get('revision')}"
            )
        if old.get("confirmed_at") and (
            new.get("rate_snapshot") != old.get("rate_snapshot")
            or new.get("protection_snapshot") != old.get("protection_snapshot")
        ):
            raise ValueError(
                f"Booking {ref} rate_snapshot and protection_snapshot are frozen at confirmation; "
                "use reschedule_booking, reassign_booking or cancel_booking instead of editing them"
            )
    for ref, event in (before.get("events") or {}).items():
        if (after.get("events") or {}).get(ref) != event:
            raise ValueError(f"Event {ref} is append-only and cannot be edited or deleted")


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class BookingBoard:
    """Reservations coordinator desk of the Alder Commons car-sharing cooperative."""

    def __init__(self, config: dict) -> None:
        self.config = BookingBoardState(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        return _parse_ts(self.config.current_time, "current_time")

    def _stamp(self, booking: Booking) -> None:
        booking.updated_at = self.config.current_time
        booking.revision = booking.revision + 1

    def _commit(self, candidate: Booking) -> Booking:
        validated = Booking.model_validate(candidate.model_dump())
        self.config.bookings[validated.booking_reference] = validated
        return validated

    def _next_booking_reference(self) -> str:
        seq = self.config.booking_seq
        while True:
            seq += 1
            reference = f"BB-{seq:06d}"
            if reference not in self.config.bookings:
                break
        self.config.booking_seq = seq
        return reference

    def _next_notice_id(self) -> str:
        seq = self.config.hold_seq
        while True:
            seq += 1
            notice_id = f"HN-{seq:06d}"
            if notice_id not in self.config.hold_notices:
                break
        self.config.hold_seq = seq
        return notice_id

    def _append_event(
        self,
        booking_reference: str,
        event_type: EventTypeLiteral,
        reason: Optional[str],
        changes: List[FieldChange],
    ) -> BookingEvent:
        seq = self.config.event_seq
        while True:
            seq += 1
            reference = f"EV-{seq:06d}"
            if reference not in self.config.events:
                break
        self.config.event_seq = seq
        event = BookingEvent(
            event_reference=reference,
            booking_reference=booking_reference,
            event_type=event_type,
            occurred_at=self.config.current_time,
            reason=reason,
            changed_fields=changes,
        )
        self.config.events[reference] = event
        return event

    def _lifted_hold_references(self) -> List[str]:
        return [
            notice.hold_reference
            for notice in self.config.hold_notices.values()
            if notice.notice_type == "lifted"
        ]

    def _active_holds(self, fleet_number: str) -> List[MaintenanceHoldNotice]:
        lifted = set(self._lifted_hold_references())
        holds = [
            notice
            for notice in self.config.hold_notices.values()
            if notice.notice_type == "placed"
            and notice.fleet_number == fleet_number
            and notice.hold_reference not in lifted
        ]
        holds.sort(key=lambda notice: (_parse_ts(notice.effective_at, "effective_at"), notice.hold_reference))
        return holds

    def _covering_holds(self, fleet_number: str, pickup_at: str) -> List[MaintenanceHoldNotice]:
        pickup_dt = _parse_ts(pickup_at, "pickup_at")
        return [
            notice
            for notice in self._active_holds(fleet_number)
            if _parse_ts(notice.effective_at, "effective_at") <= pickup_dt
        ]

    def _flag_for(self, booking: Booking) -> Tuple[bool, Optional[str]]:
        holds = self._covering_holds(booking.fleet_number, booking.pickup_at)
        if not holds:
            return False, None
        references = ", ".join(notice.hold_reference for notice in holds)
        return True, f"Maintenance hold {references} on {booking.fleet_number}"

    def _apply_flag(self, candidate: Booking) -> None:
        required, reason = self._flag_for(candidate)
        candidate.reassignment_required = required
        candidate.reassignment_reason = reason

    def _conflicts(
        self,
        fleet_number: str,
        start: datetime,
        end: datetime,
        exclude: Optional[str] = None,
    ) -> List[Booking]:
        rows: List[Booking] = []
        for reference in sorted(self.config.bookings):
            booking = self.config.bookings[reference]
            if exclude is not None and reference == exclude:
                continue
            if booking.status in ("cancelled", "discarded"):
                continue
            if booking.fleet_number != fleet_number:
                continue
            row_start = _parse_ts(booking.pickup_at, "pickup_at")
            row_end = _parse_ts(booking.return_at, "return_at")
            if start < row_end and end > row_start:
                rows.append(booking)
        return rows

    def _eligibility_covers(self, snapshot: EligibilitySnapshot, pickup_at: str) -> bool:
        pickup_day = _parse_ts(pickup_at, "pickup_at").date()
        return snapshot.outcome == "eligible" and _parse_day(snapshot.valid_through, "valid_through") >= pickup_day

    def _booking_view(self, booking: Booking) -> dict:
        return booking.model_dump()

    def _event_view(self, event: BookingEvent) -> dict:
        return {
            "event_reference": event.event_reference,
            "event_type": event.event_type,
            "occurred_at": event.occurred_at,
            "reason": event.reason,
            "changed_fields": [change.model_dump() for change in event.changed_fields],
        }

    def _notice_view(self, notice: MaintenanceHoldNotice) -> dict:
        lifted = set(self._lifted_hold_references())
        return {
            "hold_reference": notice.hold_reference,
            "fleet_number": notice.fleet_number,
            "notice_type": notice.notice_type,
            "active": notice.notice_type == "placed" and notice.hold_reference not in lifted,
            "severity": notice.severity,
            "effective_at": notice.effective_at,
            "note": notice.note,
            "recorded_at": notice.recorded_at,
            "affected_booking_references": list(notice.affected_booking_references),
        }

    def _get(self, booking_reference: str) -> Union[Booking, dict]:
        if not isinstance(booking_reference, str):
            return _error("invalid_argument", "booking_reference must be a string", "booking_reference")
        booking = self.config.bookings.get(booking_reference)
        if booking is None:
            return _error(
                "not_found",
                f"No booking exists with reference {booking_reference}",
                "booking_reference",
            )
        return booking

    def _validate_window(self, pickup_at: str, return_at: str) -> Tuple[datetime, datetime]:
        pickup = _parse_ts(pickup_at, "pickup_at")
        back = _parse_ts(return_at, "return_at")
        if back <= pickup:
            raise ValueError("return_at must be strictly later than pickup_at")
        return pickup, back

    def _check_evaluated_at(self, snapshot: EligibilitySnapshot) -> None:
        if _parse_ts(snapshot.evaluated_at, "eligibility_snapshot.evaluated_at") > self._now():
            raise ValueError(
                "eligibility_snapshot.evaluated_at must not be later than the current clock "
                f"({self.config.current_time})"
            )

    # -- draft lifecycle ----------------------------------------------------

    @tool
    def create_booking_draft(
        self,
        membership_reference: str,
        eligibility_snapshot: Dict[str, Union[str, int, float, bool]],
        rate_snapshot: Dict[str, Union[str, int, float, bool]],
        protection_snapshot: Optional[Dict[str, Union[str, int, float, bool]]],
        fleet_number: str,
        pickup_at: str,
        return_at: str,
        estimated_miles: Optional[float] = None,
    ) -> dict:
        """Create a draft reservation from the MemberDesk eligibility result, the RateBoard quote terms, the elected protection price and a VehicleYard fleet number.

        Args:
            membership_reference: MemberDesk membership reference, e.g. "AC-M-4471".
            eligibility_snapshot: {eligibility_reference, outcome (eligible|ineligible), valid_through (YYYY-MM-DD), evaluated_at (RFC 3339, not after the current clock)}.
            rate_snapshot: RateBoard terms {rate_code, rate_version, currency ("USD"), hourly_price_cents, minimum_hours, included_miles_per_hour, daily_mileage_cap_miles, excess_mile_price_cents, late_grace_minutes, late_charge_basis, late_flat_fee_cents, cleaning_fee_cents, fuel_return_policy}.
            protection_snapshot: RateBoard-priced protection {protection_option_code, protection_version, per_hour_price_cents, deductible_cents, coverage_summary}; null when no protection was elected.
            fleet_number: Fleet number from VehicleYard's advisory list, stored verbatim.
            pickup_at: RFC 3339 pickup timestamp with explicit UTC offset.
            return_at: RFC 3339 return timestamp with explicit UTC offset, strictly later than pickup_at.
            estimated_miles: Optional advisory mileage estimate in miles; never used to settle a charge.

        Returns:
            The stored draft booking including booking_reference (BB-######), status "draft" and revision 1, or an error envelope when a timestamp lacks an offset, the window is impossible or a snapshot field is missing.
        """
        try:
            if not isinstance(membership_reference, str) or not membership_reference.strip():
                raise ValueError("membership_reference must be a non-empty string")
            if not isinstance(fleet_number, str) or not fleet_number.strip():
                raise ValueError("fleet_number must be a non-empty string")
            if not isinstance(eligibility_snapshot, dict):
                raise ValueError("eligibility_snapshot must be an object")
            if not isinstance(rate_snapshot, dict):
                raise ValueError("rate_snapshot must be an object")
            eligibility = _build_eligibility(eligibility_snapshot)
            rate = _build_rate(rate_snapshot)
            protection = None if protection_snapshot is None else _build_protection(protection_snapshot)
            self._validate_window(pickup_at, return_at)
            self._check_evaluated_at(eligibility)
            miles = None if estimated_miles is None else _require_number(estimated_miles, "estimated_miles")
        except ValueError as exc:
            return _error("invalid_argument", str(exc))

        reference = self._next_booking_reference()
        try:
            booking = Booking.model_validate(
                {
                    "booking_reference": reference,
                    "status": "draft",
                    "membership_reference": membership_reference,
                    "fleet_number": fleet_number,
                    "pickup_at": pickup_at,
                    "return_at": return_at,
                    "estimated_miles": miles,
                    "eligibility_snapshot": eligibility.model_dump(),
                    "rate_snapshot": rate.model_dump(),
                    "protection_snapshot": None if protection is None else protection.model_dump(),
                    "release": None,
                    "return_record": None,
                    "charge": None,
                    "reassignment_required": False,
                    "reassignment_reason": None,
                    "cancelled_at": None,
                    "cancel_reason_code": None,
                    "cancel_note": None,
                    "created_at": self.config.current_time,
                    "confirmed_at": None,
                    "updated_at": self.config.current_time,
                    "revision": 1,
                }
            )
        except Exception as exc:  # pragma: no cover - defensive schema guard
            return _error("invalid_argument", f"booking could not be built: {exc}")
        self.config.bookings[reference] = booking
        self._append_event(
            reference, "draft_created", None, [_change("status", None, "draft")]
        )
        return self._booking_view(self.config.bookings[reference])

    @tool
    def update_booking_draft(
        self,
        booking_reference: str,
        reason: str,
        membership_reference: Optional[str] = None,
        eligibility_snapshot: Optional[Dict[str, Union[str, int, float, bool]]] = None,
        rate_snapshot: Optional[Dict[str, Union[str, int, float, bool]]] = None,
        protection_snapshot: Optional[Dict[str, Union[str, int, float, bool]]] = _UNSET,  # type: ignore[assignment]
        fleet_number: Optional[str] = None,
        pickup_at: Optional[str] = None,
        return_at: Optional[str] = None,
        estimated_miles: Optional[float] = None,
        clear_protection: bool = False,
    ) -> dict:
        """Correct values on an unsent draft booking and log the change.

        Args:
            booking_reference: Reference of the draft to edit.
            reason: Why the draft changes; stored on the draft_updated event.
            membership_reference: Replacement MemberDesk membership reference.
            eligibility_snapshot: Replacement eligibility result with the same keys as create_booking_draft.
            rate_snapshot: Replacement RateBoard quote terms; the full object replaces the stored snapshot.
            protection_snapshot: Replacement protection snapshot; an explicit null clears protection to "none elected", while omitting the argument leaves the stored snapshot untouched.
            fleet_number: Replacement fleet number from VehicleYard's advisory list.
            pickup_at: Replacement RFC 3339 pickup timestamp with explicit offset.
            return_at: Replacement RFC 3339 return timestamp with explicit offset.
            estimated_miles: Replacement advisory mileage estimate in miles.
            clear_protection: Set true to clear protection to "none elected" without passing a snapshot.

        Returns:
            The updated booking summary plus the draft_updated event with its changed_fields, or an error envelope when the booking is not a draft or the resulting record fails validation.
        """
        booking = self._get(booking_reference)
        if isinstance(booking, dict):
            return booking
        if booking.status != "draft":
            return _error(
                "invalid_state",
                f"Booking {booking_reference} is {booking.status}; only a draft can be edited",
                "booking_reference",
            )
        try:
            if not isinstance(reason, str) or not reason.strip():
                raise ValueError("reason must be a non-empty string")
            if not isinstance(clear_protection, bool):
                raise ValueError("clear_protection must be a boolean")
        except ValueError as exc:
            return _error("invalid_argument", str(exc))

        prior = booking.model_dump()
        candidate = booking.model_copy(deep=True)
        try:
            touched = False
            if membership_reference is not None:
                if not isinstance(membership_reference, str) or not membership_reference.strip():
                    raise ValueError("membership_reference must be a non-empty string")
                candidate.membership_reference = membership_reference
                touched = True
            if eligibility_snapshot is not None:
                candidate.eligibility_snapshot = _build_eligibility(eligibility_snapshot)
                touched = True
            if rate_snapshot is not None:
                candidate.rate_snapshot = _build_rate(rate_snapshot)
                touched = True
            if protection_snapshot is not _UNSET:
                candidate.protection_snapshot = (
                    None if protection_snapshot is None else _build_protection(protection_snapshot)
                )
                touched = True
            elif clear_protection:
                candidate.protection_snapshot = None
                touched = True
            if fleet_number is not None:
                if not isinstance(fleet_number, str) or not fleet_number.strip():
                    raise ValueError("fleet_number must be a non-empty string")
                candidate.fleet_number = fleet_number
                touched = True
            if pickup_at is not None:
                if not isinstance(pickup_at, str):
                    raise ValueError("pickup_at must be a string")
                candidate.pickup_at = pickup_at
                touched = True
            if return_at is not None:
                if not isinstance(return_at, str):
                    raise ValueError("return_at must be a string")
                candidate.return_at = return_at
                touched = True
            if estimated_miles is not None:
                candidate.estimated_miles = _require_number(estimated_miles, "estimated_miles")
                touched = True
            if not touched:
                raise ValueError("supply at least one draft field to change")
            self._validate_window(candidate.pickup_at, candidate.return_at)
            self._check_evaluated_at(candidate.eligibility_snapshot)
        except ValueError as exc:
            return _error("invalid_argument", str(exc))

        changes = _diff(_flatten("", prior), _flatten("", candidate.model_dump()))
        self._stamp(candidate)
        stored = self._commit(candidate)
        event = self._append_event(booking_reference, "draft_updated", reason, changes)
        return {
            "booking": {
                "booking_reference": stored.booking_reference,
                "status": stored.status,
                "membership_reference": stored.membership_reference,
                "fleet_number": stored.fleet_number,
                "pickup_at": stored.pickup_at,
                "return_at": stored.return_at,
                "revision": stored.revision,
                "updated_at": stored.updated_at,
            },
            "event": self._event_view(event),
        }

    @tool
    def discard_booking_draft(self, booking_reference: str, reason: str) -> dict:
        """Abandon a draft that will never be confirmed, keeping its reference readable as discarded.

        Args:
            booking_reference: Reference of the draft to discard.
            reason: Why the draft is abandoned; stored on the draft_discarded event.

        Returns:
            The booking_reference, status "discarded", updated_at and revision, or an error envelope when the booking is not a draft.
        """
        booking = self._get(booking_reference)
        if isinstance(booking, dict):
            return booking
        if booking.status != "draft":
            return _error(
                "invalid_state",
                f"Booking {booking_reference} is {booking.status}; only a draft can be discarded",
                "booking_reference",
            )
        if not isinstance(reason, str) or not reason.strip():
            return _error("invalid_argument", "reason must be a non-empty string", "reason")
        candidate = booking.model_copy(deep=True)
        candidate.status = "discarded"
        self._stamp(candidate)
        stored = self._commit(candidate)
        self._append_event(
            booking_reference,
            "draft_discarded",
            reason,
            [_change("status", booking.status, stored.status)],
        )
        return {
            "booking_reference": stored.booking_reference,
            "status": stored.status,
            "updated_at": stored.updated_at,
            "revision": stored.revision,
        }

    # -- confirmation and reservation changes -------------------------------

    def _reservation_guards(
        self,
        candidate: Booking,
        require_future: bool,
        exclude: Optional[str] = None,
        check_holds: bool = True,
    ) -> None:
        """Validate the shared reservation guards and raise ValueError with a specific reason."""
        pickup, back = self._validate_window(candidate.pickup_at, candidate.return_at)
        if require_future and pickup <= self._now():
            raise ValueError(
                f"pickup_at must be later than the current clock ({self.config.current_time})"
            )
        conflicts = self._conflicts(candidate.fleet_number, pickup, back, exclude=exclude)
        if conflicts:
            other = conflicts[0]
            raise ValueError(
                f"fleet_overlap: Fleet number {candidate.fleet_number} already has a non-cancelled booking "
                f"overlapping {candidate.pickup_at} to {candidate.return_at} ({other.booking_reference})"
            )
        holds = self._covering_holds(candidate.fleet_number, candidate.pickup_at) if check_holds else []
        if holds:
            references = ", ".join(notice.hold_reference for notice in holds)
            raise ValueError(
                f"maintenance_hold: Fleet number {candidate.fleet_number} is under active maintenance hold "
                f"{references} effective at or before the pickup time"
            )

    @tool
    def confirm_booking(self, booking_reference: str) -> dict:
        """Confirm a draft into the reservation of record and the release authorization VehicleYard acts on at pickup.

        Refuses when the supplied eligibility result is not eligible for the pickup date, the pickup is not in the future, the window is impossible, another of this system's non-cancelled bookings overlaps the same fleet number and window, or an active ServiceBay hold covers that fleet number.

        Args:
            booking_reference: Reference of the draft to confirm.

        Returns:
            The confirmed booking with status "reserved", confirmed_at, revision and reassignment_required, or an error envelope with code fleet_overlap, maintenance_hold, invalid_state or invalid_argument; refusals leave the draft unchanged.
        """
        booking = self._get(booking_reference)
        if isinstance(booking, dict):
            return booking
        if booking.status != "draft":
            return _error(
                "invalid_state",
                f"Booking {booking_reference} is {booking.status}; only a draft can be confirmed",
                "booking_reference",
            )
        candidate = booking.model_copy(deep=True)
        if not self._eligibility_covers(candidate.eligibility_snapshot, candidate.pickup_at):
            return _error(
                "invalid_argument",
                f"Eligibility result {candidate.eligibility_snapshot.eligibility_reference} is "
                f"{candidate.eligibility_snapshot.outcome} with valid_through "
                f"{candidate.eligibility_snapshot.valid_through}; a reservation needs outcome eligible "
                f"covering the pickup date {candidate.pickup_at[:10]}",
                "eligibility_snapshot",
            )
        try:
            self._reservation_guards(candidate, require_future=True, exclude=booking_reference)
        except ValueError as exc:
            message = str(exc)
            code = "invalid_argument"
            if message.startswith("fleet_overlap"):
                code = "fleet_overlap"
                message = message.split(": ", 1)[1]
            elif message.startswith("maintenance_hold"):
                code = "maintenance_hold"
                message = message.split(": ", 1)[1]
            return _error(code, message)
        candidate.status = "reserved"
        candidate.confirmed_at = self.config.current_time
        self._apply_flag(candidate)
        self._stamp(candidate)
        stored = self._commit(candidate)
        self._append_event(
            booking_reference,
            "confirmed",
            None,
            [
                _change("status", booking.status, stored.status),
                _change("confirmed_at", None, stored.confirmed_at),
            ],
        )
        return self._booking_view(stored)

    @tool
    def reschedule_booking(
        self,
        booking_reference: str,
        pickup_at: str,
        return_at: str,
        reason: str,
    ) -> dict:
        """Move a confirmed, not-yet-released reservation to a new pickup and return window, keeping its fleet number and frozen snapshots.

        Args:
            booking_reference: Reference of the reservation to move.
            pickup_at: New RFC 3339 pickup timestamp with explicit offset, later than the current clock.
            return_at: New RFC 3339 return timestamp with explicit offset, strictly later than pickup_at.
            reason: Why the window changes; stored on the rescheduled event.

        Returns:
            The updated booking with its status (reserved when the current eligibility covers the new pickup date, otherwise eligibility_hold), the new window, the recomputed reassignment flag, revision and updated_at, or an error envelope.
        """
        booking = self._get(booking_reference)
        if isinstance(booking, dict):
            return booking
        if booking.status not in ("reserved", "eligibility_hold") or booking.release is not None:
            return _error(
                "invalid_state",
                f"Booking {booking_reference} is {booking.status}; only a confirmed, not-yet-released "
                "reservation can be rescheduled",
                "booking_reference",
            )
        if not isinstance(reason, str) or not reason.strip():
            return _error("invalid_argument", "reason must be a non-empty string", "reason")
        candidate = booking.model_copy(deep=True)
        candidate.pickup_at = pickup_at
        candidate.return_at = return_at
        try:
            self._reservation_guards(
                candidate, require_future=True, exclude=booking_reference, check_holds=False
            )
        except ValueError as exc:
            message = str(exc)
            code = "invalid_argument"
            if message.startswith("fleet_overlap"):
                code = "fleet_overlap"
                message = message.split(": ", 1)[1]
            elif message.startswith("maintenance_hold"):
                code = "maintenance_hold"
                message = message.split(": ", 1)[1]
            return _error(code, message)
        candidate.status = (
            "reserved" if self._eligibility_covers(candidate.eligibility_snapshot, candidate.pickup_at) else "eligibility_hold"
        )
        self._apply_flag(candidate)
        self._stamp(candidate)
        stored = self._commit(candidate)
        self._append_event(
            booking_reference,
            "rescheduled",
            reason,
            [
                _change("pickup_at", booking.pickup_at, stored.pickup_at),
                _change("return_at", booking.return_at, stored.return_at),
                _change("status", booking.status, stored.status),
                _change("reassignment_required", booking.reassignment_required, stored.reassignment_required),
            ],
        )
        return {
            "booking_reference": stored.booking_reference,
            "status": stored.status,
            "pickup_at": stored.pickup_at,
            "return_at": stored.return_at,
            "fleet_number": stored.fleet_number,
            "reassignment_required": stored.reassignment_required,
            "reassignment_reason": stored.reassignment_reason,
            "revision": stored.revision,
            "updated_at": stored.updated_at,
        }

    @tool
    def reassign_booking(self, booking_reference: str, fleet_number: str, reason: str) -> dict:
        """Move a reserved or release_refused reservation onto a different fleet number, clearing the reassignment flag and returning it to reserved.

        Args:
            booking_reference: Reference of the reservation to move.
            fleet_number: Target VehicleYard fleet number, stored verbatim; must differ from the current one.
            reason: Why the vehicle changes, e.g. the hold reference; stored on the reassigned event.

        Returns:
            The updated booking with status "reserved", the new fleet_number, the recomputed reassignment flag, superseded_releases holding any prior release mirror, revision and updated_at, or an error envelope with code fleet_overlap, maintenance_hold, invalid_state or invalid_argument.
        """
        booking = self._get(booking_reference)
        if isinstance(booking, dict):
            return booking
        if booking.status not in ("reserved", "release_refused"):
            return _error(
                "invalid_state",
                f"Booking {booking_reference} is {booking.status}; only a reserved or release_refused "
                "reservation can be reassigned",
                "booking_reference",
            )
        if not isinstance(fleet_number, str) or not fleet_number.strip():
            return _error("invalid_argument", "fleet_number must be a non-empty string", "fleet_number")
        if not isinstance(reason, str) or not reason.strip():
            return _error("invalid_argument", "reason must be a non-empty string", "reason")
        if fleet_number == booking.fleet_number:
            return _error(
                "invalid_argument",
                f"Booking {booking_reference} is already on fleet number {booking.fleet_number}; "
                "choose a different target vehicle",
                "fleet_number",
            )
        candidate = booking.model_copy(deep=True)
        prior_release = None if booking.release is None else booking.release.model_copy(deep=True)
        candidate.fleet_number = fleet_number
        try:
            self._reservation_guards(candidate, require_future=False, exclude=booking_reference)
        except ValueError as exc:
            message = str(exc)
            code = "invalid_argument"
            if message.startswith("fleet_overlap"):
                code = "fleet_overlap"
                message = message.split(": ", 1)[1]
            elif message.startswith("maintenance_hold"):
                code = "maintenance_hold"
                message = message.split(": ", 1)[1]
            return _error(code, message)
        candidate.status = "reserved"
        candidate.release = None
        if prior_release is not None:
            candidate.superseded_releases = list(candidate.superseded_releases) + [prior_release]
        self._apply_flag(candidate)
        self._stamp(candidate)
        stored = self._commit(candidate)
        reassigned_changes = [
            _change("fleet_number", booking.fleet_number, stored.fleet_number),
            _change("status", booking.status, stored.status),
        ]
        if prior_release is not None:
            reassigned_changes.extend(
                [
                    _change("release.result", prior_release.result, None),
                    _change("release.lock_state", prior_release.lock_state, None),
                    _change("release.refusal_reason_code", prior_release.refusal_reason_code, None),
                    _change(
                        "superseded_releases",
                        len(booking.superseded_releases),
                        len(stored.superseded_releases),
                    ),
                ]
            )
        self._append_event(booking_reference, "reassigned", reason, reassigned_changes)
        return {
            "booking_reference": stored.booking_reference,
            "status": stored.status,
            "fleet_number": stored.fleet_number,
            "pickup_at": stored.pickup_at,
            "return_at": stored.return_at,
            "reassignment_required": stored.reassignment_required,
            "reassignment_reason": stored.reassignment_reason,
            "superseded_releases": [
                record.model_dump() for record in stored.superseded_releases
            ],
            "revision": stored.revision,
            "updated_at": stored.updated_at,
        }

    @tool
    def cancel_booking(
        self,
        booking_reference: str,
        cancel_reason_code: CancelCodeLiteral,
        cancel_note: Optional[str] = None,
    ) -> dict:
        """Cancel a reserved, eligibility_hold or release_refused reservation and free its fleet number window.

        Args:
            booking_reference: Reference of the reservation to cancel.
            cancel_reason_code: One of member_request, member_ineligible, vehicle_unavailable, maintenance_hold, release_refused, duplicate_booking, no_show, other.
            cancel_note: Optional free-text note stored on the booking and readable later.

        Returns:
            The cancelled booking with status "cancelled", cancelled_at, cancel_reason_code, cancel_note, cleared reassignment flag and revision, or an error envelope when the booking cannot be cancelled.
        """
        booking = self._get(booking_reference)
        if isinstance(booking, dict):
            return booking
        if booking.status not in ("reserved", "eligibility_hold", "release_refused"):
            return _error(
                "invalid_state",
                f"Booking {booking_reference} is {booking.status}; only a reserved, eligibility_hold or "
                "release_refused reservation can be cancelled",
                "booking_reference",
            )
        if cancel_reason_code not in CANCEL_REASON_CODES:
            return _error(
                "invalid_argument",
                f"cancel_reason_code {cancel_reason_code!r} is not accepted; use one of "
                + ", ".join(CANCEL_REASON_CODES),
                "cancel_reason_code",
            )
        if cancel_note is not None and not isinstance(cancel_note, str):
            return _error("invalid_argument", "cancel_note must be a string", "cancel_note")
        candidate = booking.model_copy(deep=True)
        candidate.status = "cancelled"
        candidate.cancelled_at = self.config.current_time
        candidate.cancel_reason_code = cancel_reason_code
        candidate.cancel_note = cancel_note
        candidate.reassignment_required = False
        candidate.reassignment_reason = None
        self._stamp(candidate)
        stored = self._commit(candidate)
        self._append_event(
            booking_reference,
            "cancelled",
            cancel_reason_code if cancel_note is None else f"{cancel_reason_code}: {cancel_note}",
            [
                _change("status", booking.status, stored.status),
                _change("cancelled_at", None, stored.cancelled_at),
                _change("cancel_reason_code", None, stored.cancel_reason_code),
            ],
        )
        return {
            "booking_reference": stored.booking_reference,
            "status": stored.status,
            "cancelled_at": stored.cancelled_at,
            "cancel_reason_code": stored.cancel_reason_code,
            "cancel_note": stored.cancel_note,
            "reassignment_required": stored.reassignment_required,
            "revision": stored.revision,
        }

    # -- eligibility, pickup and return mirrors -----------------------------

    @tool
    def record_eligibility_result(
        self,
        booking_reference: str,
        eligibility_snapshot: Dict[str, Union[str, int, float, bool]],
        reason: str,
    ) -> dict:
        """Record a newer MemberDesk eligibility result against a confirmed, not-yet-released reservation.

        An eligible result covering the pickup date restores status "reserved"; an ineligible or short-covering result forces "eligibility_hold", which blocks any release until a later eligible result, a reschedule that re-covers the pickup date, or a cancellation.

        Args:
            booking_reference: Reference of the confirmed reservation.
            eligibility_snapshot: Newer MemberDesk result {eligibility_reference, outcome (eligible|ineligible), valid_through (YYYY-MM-DD), evaluated_at (RFC 3339, strictly later than the stored result and not after the current clock)}.
            reason: Why the result is being replaced; stored on the event.

        Returns:
            The updated booking with its new status, the stored eligibility_snapshot, the recomputed reassignment flag, revision and updated_at, or an error envelope.
        """
        booking = self._get(booking_reference)
        if isinstance(booking, dict):
            return booking
        if booking.status not in ("reserved", "eligibility_hold") or booking.release is not None:
            return _error(
                "invalid_state",
                f"Booking {booking_reference} is {booking.status}; a newer eligibility result can only be "
                "recorded on a confirmed, not-yet-released reservation",
                "booking_reference",
            )
        if not isinstance(reason, str) or not reason.strip():
            return _error("invalid_argument", "reason must be a non-empty string", "reason")
        try:
            snapshot = _build_eligibility(eligibility_snapshot)
            self._check_evaluated_at(snapshot)
            stored_dt = _parse_ts(booking.eligibility_snapshot.evaluated_at, "evaluated_at")
            new_dt = _parse_ts(snapshot.evaluated_at, "eligibility_snapshot.evaluated_at")
            if new_dt <= stored_dt:
                raise ValueError(
                    "eligibility_snapshot.evaluated_at must be strictly later than the stored result "
                    f"({booking.eligibility_snapshot.evaluated_at})"
                )
        except ValueError as exc:
            return _error("invalid_argument", str(exc), "eligibility_snapshot")
        candidate = booking.model_copy(deep=True)
        candidate.eligibility_snapshot = snapshot
        candidate.status = (
            "reserved" if self._eligibility_covers(snapshot, candidate.pickup_at) else "eligibility_hold"
        )
        self._apply_flag(candidate)
        self._stamp(candidate)
        stored = self._commit(candidate)
        self._append_event(
            booking_reference,
            "eligibility_result_recorded",
            reason,
            [
                _change("eligibility_snapshot.outcome", booking.eligibility_snapshot.outcome, stored.eligibility_snapshot.outcome),
                _change("eligibility_snapshot.eligibility_reference", booking.eligibility_snapshot.eligibility_reference, stored.eligibility_snapshot.eligibility_reference),
                _change("eligibility_snapshot.valid_through", booking.eligibility_snapshot.valid_through, stored.eligibility_snapshot.valid_through),
                _change("status", booking.status, stored.status),
            ],
        )
        return {
            "booking_reference": stored.booking_reference,
            "status": stored.status,
            "eligibility_snapshot": stored.eligibility_snapshot.model_dump(),
            "reassignment_required": stored.reassignment_required,
            "reassignment_reason": stored.reassignment_reason,
            "revision": stored.revision,
            "updated_at": stored.updated_at,
        }

    @tool
    def record_pickup_result(
        self,
        booking_reference: str,
        fleet_number: str,
        result: Literal["released", "refused"],
        observed_at: str,
        lock_state: Literal["locked", "unlocked", "unresponsive"],
        lock_operated: bool,
        estimated_range_miles: int,
        availability: Literal["available", "unavailable"],
        refusal_reason_code: Optional[RefusalCodeLiteral] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Mirror VehicleYard's pickup inspection, moving a reserved booking to released or release_refused.

        A released result requires availability "available" and lock_operated true; a refused result requires a refusal_reason_code and is stored as the completed outcome, leaving the reassignment or cancellation decision with this desk. A booking in eligibility_hold or flagged for reassignment cannot be released.

        Args:
            booking_reference: Reference of the reservation being collected.
            fleet_number: Fleet number the attendant inspected; must equal the booking's fleet number.
            result: "released" or "refused".
            observed_at: RFC 3339 inspection time with explicit offset; not after the current clock and not before the booking's confirmed_at.
            lock_state: "locked", "unlocked" or "unresponsive" as observed.
            lock_operated: Whether the attendant operated the lock.
            estimated_range_miles: Non-negative estimated range in miles.
            availability: "available" or "unavailable" as observed.
            refusal_reason_code: Required when refused: lock_fault, lock_unresponsive, range_insufficient, vehicle_unavailable, vehicle_disabled, fleet_number_mismatch, other.
            note: Optional attendant note stored on the release mirror.

        Returns:
            The booking with its new status, the stored release mirror, revision and updated_at, or an error envelope (code fleet_number_mismatch, not_releasable, invalid_state or invalid_argument) that stores nothing.
        """
        booking = self._get(booking_reference)
        if isinstance(booking, dict):
            return booking
        if booking.status == "eligibility_hold":
            return _error(
                "not_releasable",
                f"Booking {booking_reference} is in eligibility_hold; no vehicle may be released until "
                "MemberDesk reports an eligible result covering the pickup date",
                "booking_reference",
            )
        if booking.status != "reserved":
            return _error(
                "invalid_state",
                f"Booking {booking_reference} is {booking.status}; only a reserved booking can record a pickup",
                "booking_reference",
            )
        if not isinstance(fleet_number, str):
            return _error("invalid_argument", "fleet_number must be a string", "fleet_number")
        if fleet_number != booking.fleet_number:
            return _error(
                "fleet_number_mismatch",
                f"VehicleYard inspected {fleet_number} but booking {booking_reference} reserves "
                f"{booking.fleet_number}; nothing was recorded",
                "fleet_number",
            )
        if booking.reassignment_required or self._covering_holds(booking.fleet_number, booking.pickup_at):
            return _error(
                "not_releasable",
                f"Booking {booking_reference} is flagged for reassignment ({booking.reassignment_reason}); "
                "reassign_booking to a hold-free vehicle or cancel_booking before pickup",
                "booking_reference",
            )
        try:
            if result not in ("released", "refused"):
                raise ValueError("result must be \"released\" or \"refused\"")
            if lock_state not in LOCK_STATES:
                raise ValueError("lock_state must be one of " + ", ".join(LOCK_STATES))
            if availability not in AVAILABILITY_STATES:
                raise ValueError("availability must be one of " + ", ".join(AVAILABILITY_STATES))
            operated = _require_bool(lock_operated, "lock_operated")
            range_miles = _require_count(estimated_range_miles, "estimated_range_miles")
            observed = _parse_ts(observed_at, "observed_at")
            if observed > self._now():
                raise ValueError(
                    f"observed_at must not be later than the current clock ({self.config.current_time})"
                )
            if booking.confirmed_at is not None and observed < _parse_ts(booking.confirmed_at, "confirmed_at"):
                raise ValueError(
                    f"observed_at must not be earlier than the booking's confirmed_at ({booking.confirmed_at})"
                )
            if note is not None and not isinstance(note, str):
                raise ValueError("note must be a string")
            if result == "released":
                if availability != "available" or not operated:
                    raise ValueError(
                        "inconsistent_release_facts: a released result requires availability \"available\" "
                        "and lock_operated true"
                    )
                if refusal_reason_code is not None:
                    raise ValueError("refusal_reason_code is only accepted when result is refused")
            else:
                if refusal_reason_code is None:
                    raise ValueError("refusal_reason_code is required when result is refused")
                if refusal_reason_code not in REFUSAL_REASON_CODES:
                    raise ValueError(
                        "refusal_reason_code must be one of " + ", ".join(REFUSAL_REASON_CODES)
                    )
        except ValueError as exc:
            message = str(exc)
            code = "inconsistent_release_facts" if message.startswith("inconsistent_release_facts") else "invalid_argument"
            if message.startswith("inconsistent_release_facts"):
                message = message.split(": ", 1)[1]
            return _error(code, message)
        release = ReleaseRecord(
            result=result,
            observed_at=observed_at,
            lock_state=lock_state,
            lock_operated=operated,
            estimated_range_miles=range_miles,
            availability=availability,
            refusal_reason_code=refusal_reason_code,
            note=note,
            recorded_at=self.config.current_time,
        )
        candidate = booking.model_copy(deep=True)
        candidate.release = release
        candidate.status = "released" if result == "released" else "release_refused"
        self._stamp(candidate)
        stored = self._commit(candidate)
        self._append_event(
            booking_reference,
            "pickup_recorded",
            refusal_reason_code if result == "refused" else None,
            [
                _change("status", booking.status, stored.status),
                _change("release.result", None, stored.release.result),
                _change("release.observed_at", None, stored.release.observed_at),
                _change("release.lock_state", None, stored.release.lock_state),
                _change("release.lock_operated", None, stored.release.lock_operated),
                _change("release.estimated_range_miles", None, stored.release.estimated_range_miles),
                _change("release.availability", None, stored.release.availability),
                _change("release.refusal_reason_code", None, stored.release.refusal_reason_code),
                _change("release.note", None, stored.release.note),
            ],
        )
        return {
            "booking_reference": stored.booking_reference,
            "status": stored.status,
            "fleet_number": stored.fleet_number,
            "reassignment_required": stored.reassignment_required,
            "release": stored.release.model_dump(),
            "revision": stored.revision,
            "updated_at": stored.updated_at,
        }

    def _build_return_record(
        self,
        booking: Booking,
        return_ticket_reference: str,
        returned_at: str,
        odometer_miles: int,
        condition_summary: str,
        fault_reported: bool,
        fault_summary: Optional[str],
        version: int,
        supersedes: Optional[str],
        correction_reason: Optional[str],
    ) -> ReturnRecord:
        if not isinstance(return_ticket_reference, str) or not return_ticket_reference.strip():
            raise ValueError("return_ticket_reference must be a non-empty string")
        if not isinstance(condition_summary, str) or not condition_summary.strip():
            raise ValueError("condition_summary must be a non-empty string")
        fault = _require_bool(fault_reported, "fault_reported")
        odo = _require_count(odometer_miles, "odometer_miles")
        returned = _parse_ts(returned_at, "returned_at")
        if returned < _parse_ts(booking.pickup_at, "pickup_at"):
            raise ValueError(
                f"returned_at must not be earlier than the booking's pickup_at ({booking.pickup_at})"
            )
        if returned > self._now():
            raise ValueError(
                f"returned_at must not be later than the current clock ({self.config.current_time})"
            )
        if fault:
            if fault_summary is None or not isinstance(fault_summary, str) or not fault_summary.strip():
                raise ValueError("fault_summary is required when fault_reported is true")
        else:
            if fault_summary is not None and not isinstance(fault_summary, str):
                raise ValueError("fault_summary must be a string")
            fault_summary = None
        return ReturnRecord(
            return_ticket_reference=return_ticket_reference,
            ticket_version=version,
            returned_at=returned_at,
            odometer_miles=odo,
            condition_summary=condition_summary,
            fault_reported=fault,
            fault_summary=fault_summary,
            recorded_at=self.config.current_time,
            supersedes=supersedes,
            superseded_by=None,
            correction_reason=correction_reason,
        )

    @tool
    def record_return_ticket(
        self,
        booking_reference: str,
        return_ticket_reference: str,
        returned_at: str,
        odometer_miles: int,
        condition_summary: str,
        fault_reported: bool,
        fault_summary: Optional[str] = None,
    ) -> dict:
        """Mirror ReturnBay's return ticket, moving a released booking to returned.

        BookingBoard keeps a mirror only: it classifies no fault and places no hold. A wrong mirror is replaced with correct_return_ticket while no settlement exists.

        Args:
            booking_reference: Reference of the released booking being checked in.
            return_ticket_reference: ReturnBay-issued return ticket reference, stored verbatim.
            returned_at: RFC 3339 return time with explicit offset; not before the booking's pickup_at and not after the current clock.
            odometer_miles: Non-negative odometer reading in miles.
            condition_summary: ReturnBay's condition summary text.
            fault_reported: Whether ReturnBay observed a fault.
            fault_summary: Observed fault text; required when fault_reported is true.

        Returns:
            The booking with status "returned", the stored return_record mirror (ticket_version 1), charge null, revision and updated_at, or an error envelope that stores nothing.
        """
        booking = self._get(booking_reference)
        if isinstance(booking, dict):
            return booking
        if booking.status != "released" or booking.return_record is not None:
            return _error(
                "invalid_state",
                f"Booking {booking_reference} is {booking.status}; a return ticket can only be mirrored for a "
                "released booking without an existing mirror (correct an existing mirror with correct_return_ticket)",
                "booking_reference",
            )
        try:
            record = self._build_return_record(
                booking,
                return_ticket_reference,
                returned_at,
                odometer_miles,
                condition_summary,
                fault_reported,
                fault_summary,
                1,
                None,
                None,
            )
        except ValueError as exc:
            return _error("invalid_argument", str(exc))
        candidate = booking.model_copy(deep=True)
        candidate.return_record = record
        candidate.status = "returned"
        self._stamp(candidate)
        stored = self._commit(candidate)
        self._append_event(
            booking_reference,
            "return_recorded",
            "fault reported" if record.fault_reported else None,
            [
                _change("status", booking.status, stored.status),
                _change("return_record.return_ticket_reference", None, record.return_ticket_reference),
                _change("return_record.odometer_miles", None, record.odometer_miles),
            ],
        )
        return {
            "booking_reference": stored.booking_reference,
            "status": stored.status,
            "fleet_number": stored.fleet_number,
            "return_record": stored.return_record.model_dump(),
            "charge": None,
            "revision": stored.revision,
            "updated_at": stored.updated_at,
        }

    @tool
    def correct_return_ticket(
        self,
        booking_reference: str,
        superseded_ticket_reference: str,
        return_ticket_reference: str,
        returned_at: str,
        odometer_miles: int,
        condition_summary: str,
        fault_reported: bool,
        reason: str,
        fault_summary: Optional[str] = None,
    ) -> dict:
        """Replace a wrongly mirrored return ticket while no settlement exists, keeping the prior version in the event log.

        Args:
            booking_reference: Reference of the returned booking whose mirror is wrong.
            superseded_ticket_reference: The return_ticket_reference currently stored, which this correction replaces.
            return_ticket_reference: The corrected ReturnBay ticket reference to store as the current mirror.
            returned_at: Corrected RFC 3339 return time with explicit offset.
            odometer_miles: Corrected non-negative odometer reading in miles.
            condition_summary: Corrected condition summary.
            fault_reported: Corrected fault flag.
            reason: Why the mirror is corrected; stored as correction_reason and on the event.
            fault_summary: Corrected fault text; required when fault_reported is true.

        Returns:
            The booking with status "returned", the replacement return_record (ticket_version incremented, supersedes set) and revision, or an error envelope when a charge already exists, the current mirror differs or a fact is invalid.
        """
        booking = self._get(booking_reference)
        if isinstance(booking, dict):
            return booking
        if booking.status != "returned" or booking.return_record is None:
            return _error(
                "invalid_state",
                f"Booking {booking_reference} is {booking.status}; only a returned booking with a current "
                "return mirror can be corrected",
                "booking_reference",
            )
        if booking.charge is not None:
            return _error(
                "invalid_state",
                f"Booking {booking_reference} is already settled by charge "
                f"{booking.charge.charge_reference}; the return stands and a reissued ChargeSheet "
                "settlement must be mirrored with record_charge",
                "booking_reference",
            )
        if superseded_ticket_reference != booking.return_record.return_ticket_reference:
            return _error(
                "invalid_state",
                f"superseded_ticket_reference {superseded_ticket_reference!r} is not the current mirror "
                f"{booking.return_record.return_ticket_reference!r}",
                "superseded_ticket_reference",
            )
        if not isinstance(reason, str) or not reason.strip():
            return _error("invalid_argument", "reason must be a non-empty string", "reason")
        try:
            record = self._build_return_record(
                booking,
                return_ticket_reference,
                returned_at,
                odometer_miles,
                condition_summary,
                fault_reported,
                fault_summary,
                booking.return_record.ticket_version + 1,
                booking.return_record.return_ticket_reference,
                reason,
            )
        except ValueError as exc:
            return _error("invalid_argument", str(exc))
        candidate = booking.model_copy(deep=True)
        candidate.return_record = record
        self._stamp(candidate)
        stored = self._commit(candidate)
        prior = booking.return_record
        self._append_event(
            booking_reference,
            "return_corrected",
            reason,
            [
                _change("return_record.return_ticket_reference", prior.return_ticket_reference, record.return_ticket_reference),
                _change("return_record.ticket_version", prior.ticket_version, record.ticket_version),
                _change("return_record.returned_at", prior.returned_at, record.returned_at),
                _change("return_record.odometer_miles", prior.odometer_miles, record.odometer_miles),
                _change("return_record.condition_summary", prior.condition_summary, record.condition_summary),
                _change("return_record.fault_reported", prior.fault_reported, record.fault_reported),
                _change("return_record.fault_summary", prior.fault_summary, record.fault_summary),
            ],
        )
        return {
            "booking_reference": stored.booking_reference,
            "status": stored.status,
            "return_record": stored.return_record.model_dump(),
            "revision": stored.revision,
            "updated_at": stored.updated_at,
        }

    def _active_holds_map(
        self,
        notices: Dict[str, MaintenanceHoldNotice],
        fleet_number: str,
        pickup_at: str,
    ) -> List[MaintenanceHoldNotice]:
        """Placed, unlifted hold notices on a fleet number effective at or before the pickup."""
        lifted = {n.hold_reference for n in notices.values() if n.notice_type == "lifted"}
        pickup_dt = _parse_ts(pickup_at, "pickup_at")
        rows = [
            notice
            for notice in notices.values()
            if notice.notice_type == "placed"
            and notice.fleet_number == fleet_number
            and notice.hold_reference not in lifted
            and _parse_ts(notice.effective_at, "effective_at") <= pickup_dt
        ]
        rows.sort(key=lambda notice: (_parse_ts(notice.effective_at, "effective_at"), notice.hold_reference))
        return rows

    def _paging(self, limit: int, offset: int, default_limit: int) -> Union[dict, Tuple[int, int]]:
        if limit is None:
            limit = default_limit
        if offset is None:
            offset = 0
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 100:
            return _error("invalid_argument", "limit must be an integer from 1 to 100", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return _error("invalid_argument", "offset must be an integer of zero or greater", "offset")
        return limit, offset

    @tool
    def record_charge(
        self,
        booking_reference: str,
        charge_reference: str,
        amount_cents: int,
        currency: Literal["USD"],
        settled_at: str,
    ) -> dict:
        """Mirror ChargeSheet's settlement so the booking reads settled with its final USD amount.

        BookingBoard stores the posted amount and never recomputes it. A reissued settlement for an already settled trip with a different charge_reference is stored as a superseding mirror and the prior amount stays in the event log.

        Args:
            booking_reference: Reference of the returned booking being settled.
            charge_reference: ChargeSheet-issued charge reference, stored verbatim.
            amount_cents: Settled amount in integer USD cents as posted by ChargeSheet, e.g. 5325 for $53.25.
            currency: Must be "USD".
            settled_at: RFC 3339 settlement time from ChargeSheet; not before the mirrored return time and not after the current clock.

        Returns:
            The booking with status "settled", the stored charge mirror, the current return_record, revision and updated_at, or an error envelope that stores nothing.
        """
        booking = self._get(booking_reference)
        if isinstance(booking, dict):
            return booking
        if booking.status not in ("returned", "settled") or booking.return_record is None:
            return _error(
                "invalid_state",
                f"Booking {booking_reference} is {booking.status}; a charge can only be mirrored for a returned "
                "or already settled booking with a return mirror",
                "booking_reference",
            )
        if booking.charge is not None and charge_reference == booking.charge.charge_reference:
            return _error(
                "invalid_state",
                f"Charge {charge_reference} is already mirrored on booking {booking_reference}",
                "charge_reference",
            )
        try:
            if not isinstance(charge_reference, str) or not charge_reference.strip():
                raise ValueError("charge_reference must be a non-empty string")
            amount = _require_count(amount_cents, "amount_cents")
            if currency != "USD":
                raise ValueError("currency must be \"USD\"")
            settled = _parse_ts(settled_at, "settled_at")
            if settled < _parse_ts(booking.return_record.returned_at, "returned_at"):
                raise ValueError(
                    "settled_at must not be earlier than the mirrored return time "
                    f"({booking.return_record.returned_at})"
                )
            if settled > self._now():
                raise ValueError(
                    f"settled_at must not be later than the current clock ({self.config.current_time})"
                )
        except ValueError as exc:
            return _error("invalid_argument", str(exc))
        record = ChargeRecord(
            charge_reference=charge_reference,
            amount_cents=amount,
            currency="USD",
            settled_at=settled_at,
            recorded_at=self.config.current_time,
            supersedes=None if booking.charge is None else booking.charge.charge_reference,
        )
        candidate = booking.model_copy(deep=True)
        prior_charge = None if booking.charge is None else booking.charge.model_copy(deep=True)
        candidate.charge = record
        candidate.status = "settled"
        self._stamp(candidate)
        stored = self._commit(candidate)
        if prior_charge is not None:
            self._append_event(
                booking_reference,
                "charge_superseded",
                f"reissued settlement {charge_reference}",
                [
                    _change("charge.charge_reference", prior_charge.charge_reference, record.charge_reference),
                    _change("charge.amount_cents", prior_charge.amount_cents, record.amount_cents),
                ],
            )
        self._append_event(
            booking_reference,
            "charge_recorded",
            charge_reference,
            [
                _change("status", booking.status, stored.status),
                _change("charge.charge_reference", None if prior_charge is None else prior_charge.charge_reference, record.charge_reference),
                _change("charge.amount_cents", None if prior_charge is None else prior_charge.amount_cents, record.amount_cents),
            ],
        )
        return {
            "booking_reference": stored.booking_reference,
            "status": stored.status,
            "fleet_number": stored.fleet_number,
            "return_record": stored.return_record.model_dump(),
            "charge": stored.charge.model_dump(),
            "revision": stored.revision,
            "updated_at": stored.updated_at,
        }

    @tool
    def record_hold_notice(
        self,
        hold_reference: str,
        fleet_number: str,
        notice_type: Literal["placed", "lifted"],
        severity: str,
        effective_at: str,
        note: Optional[str] = None,
    ) -> dict:
        """Mirror ServiceBay's maintenance hold or lift against a fleet number and flag the reservations it displaces.

        Placement flags every reserved or eligibility_hold booking on that fleet number whose pickup_at is at or after effective_at; already released, returned and settled trips are never flagged. A lift clears a flag only where no other active hold covers the pickup. BookingBoard never cancels or reassigns on ServiceBay's behalf and never classifies severity.

        Args:
            hold_reference: ServiceBay-issued hold reference, e.g. "SB-H-0091"; the key used later to lift it.
            fleet_number: VehicleYard fleet number the hold applies to, stored verbatim.
            notice_type: "placed" to place the hold or "lifted" to clear it.
            severity: ServiceBay severity text, stored verbatim and never reclassified.
            effective_at: RFC 3339 time the notice takes effect, with explicit offset, not later than the current clock.
            note: Optional ServiceBay note stored on the notice.

        Returns:
            The notice with active state and affected_booking_references (flagged on placement, cleared on lift), or an error envelope for an unknown or already-lifted hold, a future effective_at or an invalid notice_type.
        """
        try:
            if notice_type not in ("placed", "lifted"):
                raise ValueError("notice_type must be \"placed\" or \"lifted\"")
            if not isinstance(hold_reference, str) or not hold_reference.strip():
                raise ValueError("hold_reference must be a non-empty string")
            if not isinstance(fleet_number, str) or not fleet_number.strip():
                raise ValueError("fleet_number must be a non-empty string")
            if not isinstance(severity, str) or not severity.strip():
                raise ValueError("severity must be a non-empty string")
            if note is not None and not isinstance(note, str):
                raise ValueError("note must be a string")
            effective = _parse_ts(effective_at, "effective_at")
            if effective > self._now():
                raise ValueError(
                    f"effective_at must not be later than the current clock ({self.config.current_time})"
                )
        except ValueError as exc:
            return _error("invalid_argument", str(exc))
        existing = list(self.config.hold_notices.values())
        same_ref = [notice for notice in existing if notice.hold_reference == hold_reference]
        if notice_type == "placed":
            if same_ref:
                return _error(
                    "invalid_state",
                    f"Hold {hold_reference} is already recorded on this desk; record a lifted notice to clear it",
                    "hold_reference",
                )
        else:
            placed = [
                notice
                for notice in same_ref
                if notice.notice_type == "placed" and notice.fleet_number == fleet_number
            ]
            if not placed:
                return _error(
                    "not_found",
                    f"No placed hold notice {hold_reference} exists on fleet number {fleet_number}",
                    "hold_reference",
                )
            if any(notice.notice_type == "lifted" for notice in same_ref):
                return _error(
                    "invalid_state",
                    f"Hold {hold_reference} has already been lifted",
                    "hold_reference",
                )
        notice = MaintenanceHoldNotice(
            notice_id=self._next_notice_id(),
            hold_reference=hold_reference,
            fleet_number=fleet_number,
            notice_type=notice_type,
            severity=severity,
            effective_at=effective_at,
            note=note,
            recorded_at=self.config.current_time,
            affected_booking_references=[],
        )
        notice_map = dict(self.config.hold_notices)
        notice_map[notice.notice_id] = notice
        candidates: Dict[str, Booking] = {}
        affected: List[str] = []
        for reference in sorted(self.config.bookings):
            booking = self.config.bookings[reference]
            if booking.fleet_number != fleet_number:
                continue
            if booking.status not in ("reserved", "eligibility_hold"):
                continue
            holds = self._active_holds_map(notice_map, fleet_number, booking.pickup_at)
            if notice_type == "placed":
                if not holds:
                    continue
                candidate = booking.model_copy(deep=True)
                candidate.reassignment_required = True
                candidate.reassignment_reason = (
                    "Maintenance hold "
                    + ", ".join(item.hold_reference for item in holds)
                    + f" on {fleet_number}"
                )
                candidates[reference] = candidate
                affected.append(reference)
                continue
            if not booking.reassignment_required:
                continue
            candidate = booking.model_copy(deep=True)
            still_flagged = bool(holds)
            reason = (
                "Maintenance hold "
                + ", ".join(item.hold_reference for item in holds)
                + f" on {fleet_number}"
            )
            candidate.reassignment_required = still_flagged
            candidate.reassignment_reason = reason if still_flagged else None
            if not still_flagged:
                affected.append(reference)
            candidates[reference] = candidate
        try:
            for candidate in candidates.values():
                Booking.model_validate(candidate.model_dump())
        except Exception as exc:  # pragma: no cover - defensive schema guard
            return _error("invalid_argument", f"affected booking could not be updated: {exc}")
        notice.affected_booking_references = sorted(affected)
        self.config.hold_notices[notice.notice_id] = notice
        for reference in sorted(candidates):
            candidate = candidates[reference]
            prior = self.config.bookings[reference]
            self._stamp(candidate)
            stored = self._commit(candidate)
            if notice_type == "placed":
                self._append_event(
                    reference,
                    "hold_flagged",
                    hold_reference,
                    [
                        _change("reassignment_required", prior.reassignment_required, stored.reassignment_required),
                        _change("reassignment_reason", prior.reassignment_reason, stored.reassignment_reason),
                    ],
                )
            else:
                self._append_event(
                    reference,
                    "hold_cleared",
                    hold_reference,
                    [
                        _change("reassignment_required", prior.reassignment_required, stored.reassignment_required),
                        _change("reassignment_reason", prior.reassignment_reason, stored.reassignment_reason),
                    ],
                )
        return self._notice_view(notice)

    @tool
    def list_bookings(
        self,
        membership_reference: Optional[str] = None,
        status: Optional[StatusLiteral] = None,
        fleet_number: Optional[str] = None,
        pickup_from: Optional[str] = None,
        pickup_to: Optional[str] = None,
        reassignment_required: Optional[bool] = None,
        limit: Optional[int] = 20,
        offset: Optional[int] = 0,
    ) -> dict:
        """List this desk's bookings newest pickup first, filtered by member, status, fleet number, pickup window or reassignment flag.

        Args:
            membership_reference: MemberDesk membership reference to filter by, e.g. "AC-M-4471".
            status: One of draft, reserved, released, returned, settled, release_refused, eligibility_hold, cancelled, discarded.
            fleet_number: VehicleYard fleet number, matched verbatim.
            pickup_from: RFC 3339 lower bound on pickup_at, inclusive.
            pickup_to: RFC 3339 upper bound on pickup_at, inclusive.
            reassignment_required: true returns only bookings flagged for reassignment by a maintenance hold.
            limit: Page size, 1-100; defaults to 20.
            offset: Number of rows to skip; defaults to 0.

        Returns:
            {bookings, total, limit, offset, has_more} where each row carries booking_reference, status, membership_reference, fleet_number, window, reassignment flag, charge_amount_cents, confirmed_at and updated_at; call get_booking for the full record.
        """
        paging = self._paging(limit, offset, 20)
        if isinstance(paging, dict):
            return paging
        page_size, start = paging
        try:
            if membership_reference is not None and not isinstance(membership_reference, str):
                raise ValueError("membership_reference must be a string")
            if fleet_number is not None and not isinstance(fleet_number, str):
                raise ValueError("fleet_number must be a string")
            if status is not None and status not in BOOKING_STATUSES:
                raise ValueError("status must be one of " + ", ".join(BOOKING_STATUSES))
            if reassignment_required is not None and not isinstance(reassignment_required, bool):
                raise ValueError("reassignment_required must be a boolean")
            lower = None if pickup_from is None else _parse_ts(pickup_from, "pickup_from")
            upper = None if pickup_to is None else _parse_ts(pickup_to, "pickup_to")
        except ValueError as exc:
            return _error("invalid_argument", str(exc))
        rows: List[Booking] = []
        for reference in self.config.bookings:
            booking = self.config.bookings[reference]
            if membership_reference is not None and booking.membership_reference != membership_reference:
                continue
            if status is not None and booking.status != status:
                continue
            if fleet_number is not None and booking.fleet_number != fleet_number:
                continue
            if reassignment_required is not None and booking.reassignment_required != reassignment_required:
                continue
            pickup = _parse_ts(booking.pickup_at, "pickup_at")
            if lower is not None and pickup < lower:
                continue
            if upper is not None and pickup > upper:
                continue
            rows.append(booking)
        rows.sort(
            key=lambda row: (_parse_ts(row.pickup_at, "pickup_at"), row.booking_reference),
            reverse=True,
        )
        total = len(rows)
        window = rows[start : start + page_size]
        return {
            "bookings": [
                {
                    "booking_reference": row.booking_reference,
                    "status": row.status,
                    "membership_reference": row.membership_reference,
                    "fleet_number": row.fleet_number,
                    "pickup_at": row.pickup_at,
                    "return_at": row.return_at,
                    "reassignment_required": row.reassignment_required,
                    "charge_amount_cents": None if row.charge is None else row.charge.amount_cents,
                    "confirmed_at": row.confirmed_at,
                    "updated_at": row.updated_at,
                }
                for row in window
            ],
            "total": total,
            "limit": page_size,
            "offset": start,
            "has_more": start + len(window) < total,
        }

    @tool
    def get_booking(self, booking_reference: str) -> dict:
        """Read one booking in full: status, window, fleet number, both frozen snapshots, release, return and charge mirrors and the reassignment flag.

        Args:
            booking_reference: BookingBoard reference, e.g. "BB-000104".

        Returns:
            The complete booking record including eligibility_snapshot, rate_snapshot, protection_snapshot (null when none was elected), release, superseded_releases (prior release mirrors retained after a reassignment), return_record, charge, cancellation fields and revision, or an error envelope with code not_found.
        """
        booking = self._get(booking_reference)
        if isinstance(booking, dict):
            return booking
        return self._booking_view(booking)

    @tool
    def check_fleet_window(
        self,
        fleet_number: str,
        pickup_at: str,
        return_at: str,
        exclude_booking_reference: Optional[str] = None,
    ) -> dict:
        """Probe this desk's own reservation calendar for overlaps on a fleet number and window before confirming, rescheduling or reassigning.

        Advisory about BookingBoard's reservations only; a clear result never proves the vehicle is physically present, unlocked or roadworthy.

        Args:
            fleet_number: VehicleYard fleet number to probe, matched verbatim.
            pickup_at: RFC 3339 start of the proposed window.
            return_at: RFC 3339 end of the proposed window; must be later than pickup_at.
            exclude_booking_reference: Booking to omit from the check, e.g. the reservation being moved.

        Returns:
            {fleet_number, pickup_at, return_at, available_in_booking_board, conflicts} where each conflict row carries booking_reference, status, membership_reference and its window; available_in_booking_board is true when conflicts is empty.
        """
        if not isinstance(fleet_number, str) or not fleet_number.strip():
            return _error("invalid_argument", "fleet_number must be a non-empty string", "fleet_number")
        if exclude_booking_reference is not None and not isinstance(exclude_booking_reference, str):
            return _error("invalid_argument", "exclude_booking_reference must be a string", "exclude_booking_reference")
        try:
            start, end = self._validate_window(pickup_at, return_at)
        except ValueError as exc:
            return _error("invalid_argument", str(exc))
        rows = self._conflicts(fleet_number, start, end, exclude=exclude_booking_reference)
        return {
            "fleet_number": fleet_number,
            "pickup_at": pickup_at,
            "return_at": return_at,
            "available_in_booking_board": not rows,
            "conflicts": [
                {
                    "booking_reference": row.booking_reference,
                    "status": row.status,
                    "membership_reference": row.membership_reference,
                    "pickup_at": row.pickup_at,
                    "return_at": row.return_at,
                }
                for row in rows
            ],
        }

    @tool
    def list_hold_notices(
        self,
        fleet_number: Optional[str] = None,
        notice_type: Optional[Literal["placed", "lifted"]] = None,
        limit: Optional[int] = 20,
        offset: Optional[int] = 0,
    ) -> dict:
        """List mirrored ServiceBay hold notices newest effective_at first, with the active state of each hold.

        Args:
            fleet_number: VehicleYard fleet number to filter by, matched verbatim.
            notice_type: "placed" or "lifted" to filter by notice type.
            limit: Page size, 1-100; defaults to 20.
            offset: Number of rows to skip; defaults to 0.

        Returns:
            {hold_notices, total, limit, offset, has_more}; each notice carries hold_reference, fleet_number, notice_type, active, severity, effective_at, note, recorded_at and affected_booking_references.
        """
        paging = self._paging(limit, offset, 20)
        if isinstance(paging, dict):
            return paging
        page_size, start = paging
        if fleet_number is not None and not isinstance(fleet_number, str):
            return _error("invalid_argument", "fleet_number must be a string", "fleet_number")
        if notice_type is not None and notice_type not in ("placed", "lifted"):
            return _error("invalid_argument", "notice_type must be \"placed\" or \"lifted\"", "notice_type")
        rows = [
            notice
            for notice in self.config.hold_notices.values()
            if (fleet_number is None or notice.fleet_number == fleet_number)
            and (notice_type is None or notice.notice_type == notice_type)
        ]
        rows.sort(
            key=lambda notice: (_parse_ts(notice.effective_at, "effective_at"), notice.notice_id),
            reverse=True,
        )
        total = len(rows)
        window = rows[start : start + page_size]
        return {
            "hold_notices": [self._notice_view(notice) for notice in window],
            "total": total,
            "limit": page_size,
            "offset": start,
            "has_more": start + len(window) < total,
        }

    @tool
    def list_booking_events(
        self,
        booking_reference: str,
        limit: Optional[int] = 50,
        offset: Optional[int] = 0,
    ) -> dict:
        """Read the append-only event log of one booking oldest first, including superseded fleet numbers, windows, eligibility results and corrected tickets.

        Args:
            booking_reference: BookingBoard reference whose log is read.
            limit: Page size, 1-100; defaults to 50.
            offset: Number of events to skip; defaults to 0.

        Returns:
            {booking_reference, events, total, limit, offset, has_more} where each event carries event_reference, event_type, occurred_at, reason and changed_fields entries of {field, prior_value, new_value}; an unknown reference returns an error envelope with code not_found.
        """
        booking = self._get(booking_reference)
        if isinstance(booking, dict):
            return booking
        paging = self._paging(limit, offset, 50)
        if isinstance(paging, dict):
            return paging
        page_size, start = paging
        rows = [
            event
            for event in self.config.events.values()
            if event.booking_reference == booking_reference
        ]
        rows.sort(key=lambda event: event.event_reference)
        total = len(rows)
        window = rows[start : start + page_size]
        return {
            "booking_reference": booking_reference,
            "events": [self._event_view(event) for event in window],
            "total": total,
            "limit": page_size,
            "offset": start,
            "has_more": start + len(window) < total,
        }


TOOL_CLASS = BookingBoard
