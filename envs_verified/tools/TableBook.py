"""TableBook: Bellwether Kitchen's reservations host desk, West Asheville.

Publishes table availability by service date, seating time, seating area and
party-size band, records a party's ask, and accepts or declines it.  A
reservation issued here fixes the headcount, the seating time and the seating
space only: it carries no price, menu version, allergen, dietary or voucher
field.
"""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


TIME_ZONE = "America/New_York"
OPENING_TIME = "2026-07-20T14:00:00+00:00"
OPENING_SERVICE_DATE = "2026-07-24"
CANCELLATION_REASONS = (
    "guest_cancelled",
    "venue_cancelled",
    "space_withdrawn",
    "host_corrected",
)

_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME_PATTERN = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")

_SPACE_NAMES = {
    "dining_room": "Dining Room",
    "private_room": "Private Room",
    "patio": "Patio",
}

# (space_code, seating_time, tables_total) published for the opening service date.
_OPENING_SLOTS = (
    ("private_room", "17:30", 1),
    ("private_room", "19:00", 1),
    ("private_room", "20:45", 1),
    ("dining_room", "17:30", 3),
    ("dining_room", "18:45", 2),
    ("dining_room", "19:00", 2),
    ("dining_room", "19:30", 2),
    ("patio", "18:00", 2),
)


class SeatingSpace(BaseModel):
    """A physical seating area that availability is published against."""

    space_code: Literal["dining_room", "private_room", "patio"] = Field(
        description="Stable seating-area identifier."
    )
    space_name: str = Field(description="Display name of the seating area.")
    min_party_size: int = Field(ge=1, description="Smallest party the area seats.")
    max_party_size: int = Field(ge=1, description="Largest party the area seats.")
    turn_minutes: int = Field(gt=0, description="Minutes a party holds the area.")


class AvailabilitySlot(BaseModel):
    """One published, bookable seating of one space on one service date."""

    slot_reference: str = Field(description="Host-issued slot identifier.")
    service_date: str = Field(description="Local calendar date of the service.")
    seating_time: str = Field(description="Local 24-hour seating time.")
    time_zone: Literal["America/New_York"] = Field(
        default=TIME_ZONE, description="Seating time zone."
    )
    space_code: Literal["dining_room", "private_room", "patio"] = Field(
        description="Seating area this seating belongs to."
    )
    space_name: str = Field(description="Display name copied from the space.")
    tables_total: int = Field(ge=1, le=20, description="Tables offered at publication.")
    tables_available: int = Field(ge=0, description="Tables still bookable.")
    status: Literal["open", "withdrawn"] = Field(
        default="open", description="open or withdrawn."
    )
    published_at: str = Field(description="ISO-8601 instant the slot was published.")
    withdrawn_at: Optional[str] = Field(
        default=None, description="ISO-8601 instant of withdrawal."
    )
    withdrawal_note: Optional[str] = Field(
        default=None, description="Host's reason for withdrawal."
    )


class ReservationRequest(BaseModel):
    """The party's ask, recorded by the host before any decision."""

    request_reference: str = Field(description="Host-issued request identifier.")
    dinner_case_reference: str = Field(
        description="Opaque coordinator-supplied dinner-case reference."
    )
    service_date: str = Field(description="Local date the party asks for.")
    requested_seating_time: str = Field(description="Local seating time asked for.")
    arrival_time: str = Field(description="Local arrival time stated by the party.")
    party_size: int = Field(ge=1, le=30, description="Headcount asked for.")
    preferred_space_code: Optional[
        Literal["dining_room", "private_room", "patio"]
    ] = Field(default=None, description="Preferred seating area, if any.")
    contact_name: str = Field(description="Contact recorded for the ask.")
    note: Optional[str] = Field(default=None, description="Free-text host note.")
    status: Literal["pending", "confirmed", "declined", "withdrawn"] = Field(
        default="pending", description="pending, confirmed, declined or withdrawn."
    )
    recorded_at: str = Field(description="ISO-8601 instant the ask was recorded.")
    decided_at: Optional[str] = Field(
        default=None, description="ISO-8601 instant the request left pending."
    )
    decline_reason_code: Optional[Literal["no_table_for_party"]] = Field(
        default=None, description="no_table_for_party when declined."
    )
    reservation_reference: Optional[str] = Field(
        default=None, description="Reservation issued on confirmation."
    )
    withdrawal_note: Optional[str] = Field(
        default=None, description="Why a pending ask was withdrawn."
    )


class Reservation(BaseModel):
    """The acceptance: fixed headcount, seating time and seating space."""

    reservation_reference: str = Field(description="Host-issued reservation id.")
    request_reference: str = Field(description="Request this reservation came from.")
    dinner_case_reference: str = Field(
        description="Opaque dinner-case reference carried from the request."
    )
    slot_reference: str = Field(description="Availability slot whose table is held.")
    service_date: str = Field(description="Local service date fixed at confirmation.")
    seating_time: str = Field(description="Local seating time fixed at confirmation.")
    time_zone: Literal["America/New_York"] = Field(
        default=TIME_ZONE, description="Seating time zone."
    )
    party_size: int = Field(ge=1, description="Headcount fixed at confirmation.")
    space_code: Literal["dining_room", "private_room", "patio"] = Field(
        description="Seating area fixed at confirmation."
    )
    space_name: str = Field(description="Display name of that seating area.")
    turn_minutes: int = Field(gt=0, description="Turn time copied from the space.")
    seating_ends_at: str = Field(
        description="Local wall-clock end of the turn, seating_time + turn_minutes."
    )
    arrival_time: str = Field(description="Local arrival time mirrored from the request.")
    contact_name: str = Field(description="Contact carried from the request.")
    note: Optional[str] = Field(default=None, description="Host note.")
    status: Literal["confirmed", "cancelled", "superseded"] = Field(
        default="confirmed", description="confirmed, cancelled or superseded."
    )
    issued_at: str = Field(description="ISO-8601 instant the reservation was issued.")
    cancelled_at: Optional[str] = Field(
        default=None, description="ISO-8601 instant of cancellation."
    )
    cancellation_reason_code: Optional[
        Literal["guest_cancelled", "venue_cancelled", "space_withdrawn", "host_corrected"]
    ] = Field(default=None, description="Local cancellation reason.")
    supersedes_reservation_reference: Optional[str] = Field(
        default=None, description="Reservation this one replaced through reschedule."
    )
    superseded_by_reservation_reference: Optional[str] = Field(
        default=None, description="Live replacement when rescheduled away."
    )


class ReservationEvent(BaseModel):
    """Append-only trail entry for a slot, request or reservation change."""

    event_reference: str = Field(description="Host-issued event id in append order.")
    subject_type: Literal["slot", "request", "reservation"] = Field(
        description="slot, request or reservation."
    )
    subject_reference: str = Field(description="Reference of the subject record.")
    event_type: Literal[
        "slot_published",
        "slot_withdrawn",
        "request_recorded",
        "request_corrected",
        "request_withdrawn",
        "request_confirmed",
        "request_declined",
        "reservation_details_corrected",
        "reservation_rescheduled",
        "reservation_cancelled",
    ] = Field(description="Kind of change recorded.")
    occurred_at: str = Field(description="ISO-8601 instant of the change.")
    detail: Dict[str, Union[str, int, List[str]]] = Field(
        default_factory=dict, description="Small change summary."
    )


def _default_spaces() -> Dict[str, SeatingSpace]:
    return {
        "dining_room": SeatingSpace(
            space_code="dining_room",
            space_name="Dining Room",
            min_party_size=2,
            max_party_size=6,
            turn_minutes=90,
        ),
        "patio": SeatingSpace(
            space_code="patio",
            space_name="Patio",
            min_party_size=2,
            max_party_size=4,
            turn_minutes=75,
        ),
        "private_room": SeatingSpace(
            space_code="private_room",
            space_name="Private Room",
            min_party_size=8,
            max_party_size=12,
            turn_minutes=120,
        ),
    }


def _default_slots() -> Dict[str, AvailabilitySlot]:
    slots: Dict[str, AvailabilitySlot] = {}
    for index, (space_code, seating_time, tables) in enumerate(_OPENING_SLOTS, start=1):
        reference = "slot_{:04d}".format(index)
        slots[reference] = AvailabilitySlot(
            slot_reference=reference,
            service_date=OPENING_SERVICE_DATE,
            seating_time=seating_time,
            space_code=space_code,
            space_name=_SPACE_NAMES[space_code],
            tables_total=tables,
            tables_available=tables,
            status="open",
            published_at=OPENING_TIME,
        )
    return slots


class TableBookState(BaseModel):
    """Complete TableBook state: spaces, availability, requests, reservations."""

    current_time: str = Field(
        default=OPENING_TIME, description="Current instant, ISO-8601."
    )
    spaces: Dict[str, SeatingSpace] = Field(default_factory=_default_spaces)
    slots: Dict[str, AvailabilitySlot] = Field(default_factory=_default_slots)
    requests: Dict[str, ReservationRequest] = Field(default_factory=dict)
    reservations: Dict[str, Reservation] = Field(default_factory=dict)
    events: Dict[str, ReservationEvent] = Field(default_factory=dict)
    slot_seq: int = Field(default=8, ge=0)
    request_seq: int = Field(default=0, ge=0)
    reservation_seq: int = Field(default=0, ge=0)
    event_seq: int = Field(default=0, ge=0)


AUTHORING_POLICY = {
    "seed": ["/spaces", "/slots"],
    "advance": [],
    "protected": [
        "/current_time",
        "/spaces/*/space_code",
        "/slots/*/slot_reference",
        "/requests/*/request_reference",
        "/reservations/*/reservation_reference",
        "/events/*/event_reference",
    ],
    "collections": {
        "/slots": {
            "key": "slot_reference",
            "counter": "/slot_seq",
            "counter_prefix": "slot_",
            "counter_offset": 0,
        },
        "/requests": {
            "key": "request_reference",
            "counter": "/request_seq",
            "counter_prefix": "req_",
            "counter_offset": 0,
        },
        "/reservations": {
            "key": "reservation_reference",
            "counter": "/reservation_seq",
            "counter_prefix": "res_",
            "counter_offset": 0,
        },
        "/events": {
            "key": "event_reference",
            "counter": "/event_seq",
            "counter_prefix": "evt_",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain invariants Seed/Advance must not break."""
    spaces = after.get("spaces") or {}
    slots = after.get("slots") or {}
    requests = after.get("requests") or {}
    reservations = after.get("reservations") or {}
    events = after.get("events") or {}

    for reference, slot in slots.items():
        space = spaces.get(slot.get("space_code"))
        if space is None:
            raise ValueError(
                "Slot {0} names space_code {1!r}; accepted space codes are {2}.".format(
                    reference, slot.get("space_code"), sorted(spaces)
                )
            )
        if slot.get("space_name") != space.get("space_name"):
            raise ValueError(
                "Slot {0} space_name {1!r} must equal the seating area name {2!r}.".format(
                    reference, slot.get("space_name"), space.get("space_name")
                )
            )
        if slot.get("tables_available", 0) > slot.get("tables_total", 0):
            raise ValueError(
                "Slot {0} tables_available {1} exceeds tables_total {2}; it must be "
                "between 0 and tables_total.".format(
                    reference,
                    slot.get("tables_available"),
                    slot.get("tables_total"),
                )
            )

    for reference, reservation in reservations.items():
        if reservation.get("request_reference") not in requests:
            raise ValueError(
                "Reservation {0} points at unknown request {1!r}; accepted request "
                "references are {2}.".format(
                    reference,
                    reservation.get("request_reference"),
                    sorted(requests),
                )
            )
        if reservation.get("slot_reference") not in slots:
            raise ValueError(
                "Reservation {0} points at unknown slot {1!r}; accepted slot "
                "references are {2}.".format(
                    reference, reservation.get("slot_reference"), sorted(slots)
                )
            )
        for field in (
            "supersedes_reservation_reference",
            "superseded_by_reservation_reference",
        ):
            linked = reservation.get(field)
            if linked is not None and linked not in reservations:
                raise ValueError(
                    "Reservation {0} {1} points at unknown reservation {2!r}; "
                    "accepted reservation references are {3}.".format(
                        reference, field, linked, sorted(reservations)
                    )
                )

    for reference, request in requests.items():
        issued = request.get("reservation_reference")
        if issued is not None and issued not in reservations:
            raise ValueError(
                "Request {0} reservation_reference {1!r} is not an issued "
                "reservation; accepted reservation references are {2}.".format(
                    reference, issued, sorted(reservations)
                )
            )

    previous_events = before.get("events") or {}
    for reference, event in previous_events.items():
        if events.get(reference) != event:
            raise ValueError(
                "Event {0} is append-only: {1} may add events but cannot change or "
                "remove one.".format(reference, mode)
            )

    previous_reservations = before.get("reservations") or {}
    for reference, reservation in previous_reservations.items():
        current = reservations.get(reference)
        if current is None:
            raise ValueError(
                "Reservation {0} must stay readable; {1} cannot delete it.".format(
                    reference, mode
                )
            )
        if reservation.get("status") in ("cancelled", "superseded") and current.get(
            "status"
        ) != reservation.get("status"):
            raise ValueError(
                "Reservation {0} is terminal ({1}); {2} cannot change that status.".format(
                    reference, reservation.get("status"), mode
                )
            )

    previous_requests = before.get("requests") or {}
    for reference, request in previous_requests.items():
        current = requests.get(reference)
        if current is None:
            raise ValueError(
                "Request {0} must stay readable; {1} cannot delete it.".format(
                    reference, mode
                )
            )
        if request.get("status") in ("declined", "withdrawn") and current.get(
            "status"
        ) != request.get("status"):
            raise ValueError(
                "Request {0} is terminal ({1}); {2} cannot change that status.".format(
                    reference, request.get("status"), mode
                )
            )


class TableBook:
    """Bellwether Kitchen's reservations host desk."""

    def __init__(self, config: dict):
        self.config = TableBookState(**config)

    # ---------------------------------------------------------------- helpers
    def _error(self, code: str, message: str, field: Optional[str] = None) -> dict:
        body: Dict[str, str] = {"code": code, "message": message}
        if field is not None:
            body["field"] = field
        return {"error": body}

    def _require_str(self, value, field: str) -> Optional[dict]:
        if value is None:
            return self._error("missing_field", "{0} is required.".format(field), field)
        if not isinstance(value, str):
            return self._error(
                "invalid_" + field, "{0} must be a string.".format(field), field
            )
        return None

    def _require_int(
        self, value, field: str, minimum: int, maximum: int
    ) -> Optional[dict]:
        if value is None:
            return self._error("missing_field", "{0} is required.".format(field), field)
        if isinstance(value, bool) or not isinstance(value, int):
            return self._error(
                "invalid_" + field, "{0} must be an integer.".format(field), field
            )
        if value < minimum or value > maximum:
            return self._error(
                "invalid_" + field,
                "{0} must be between {1} and {2}.".format(field, minimum, maximum),
                field,
            )
        return None

    def _valid_date(self, value) -> bool:
        if not isinstance(value, str) or not _DATE_PATTERN.match(value):
            return False
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            return False
        return parsed.isoformat() == value

    def _valid_time(self, value) -> bool:
        return isinstance(value, str) and bool(_TIME_PATTERN.match(value))

    def _now(self) -> datetime:
        parsed = datetime.fromisoformat(self.config.current_time)
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed

    def _nth_sunday(self, year: int, month: int, nth: int) -> datetime:
        first = date(year, month, 1)
        days_to_sunday = (6 - first.weekday()) % 7
        sunday = first + timedelta(days=days_to_sunday + 7 * (nth - 1))
        return datetime(sunday.year, sunday.month, sunday.day)

    def _ny_utc_offset(self, naive_local: datetime) -> timedelta:
        """Resolve America/New_York's UTC offset for a local wall-clock time.

        Daylight time (UTC-4) runs from 02:00 local on the second Sunday of March
        to 02:00 local on the first Sunday of November; standard time (UTC-5)
        otherwise. The offset is resolved for the seating's own date, never taken
        from current_time, which may sit in a different part of the year.
        """
        dst_start = self._nth_sunday(naive_local.year, 3, 2).replace(hour=2)
        dst_end = self._nth_sunday(naive_local.year, 11, 1).replace(hour=2)
        if dst_start <= naive_local < dst_end:
            return timedelta(hours=-4)
        return timedelta(hours=-5)

    def _local_instant(self, service_date: str, seating_time: str) -> datetime:
        day = date.fromisoformat(service_date)
        hour, minute = seating_time.split(":")
        naive = datetime(day.year, day.month, day.day, int(hour), int(minute))
        return naive.replace(tzinfo=timezone(self._ny_utc_offset(naive)))

    def _is_past(self, service_date: str, seating_time: str) -> bool:
        return self._local_instant(service_date, seating_time) <= self._now()

    def _seating_end(self, seating_time: str, turn_minutes: int) -> str:
        hour, minute = seating_time.split(":")
        total = (int(hour) * 60 + int(minute) + int(turn_minutes)) % (24 * 60)
        return "{:02d}:{:02d}".format(total // 60, total % 60)

    def _band_admits(self, st: TableBookState, party_size: int) -> bool:
        return any(
            space.min_party_size <= party_size <= space.max_party_size
            for space in st.spaces.values()
        )

    def _largest_party(self, st: TableBookState) -> int:
        if not st.spaces:
            return 0
        return max(space.max_party_size for space in st.spaces.values())

    def _next_id(
        self, st: TableBookState, collection: str, counter: str, prefix: str
    ) -> str:
        rows = getattr(st, collection)
        sequence = getattr(st, counter)
        while True:
            sequence += 1
            reference = "{0}{1:04d}".format(prefix, sequence)
            if reference not in rows:
                break
        setattr(st, counter, sequence)
        return reference

    def _append_event(
        self,
        st: TableBookState,
        subject_type: str,
        subject_reference: str,
        event_type: str,
        detail: Dict[str, Union[str, int, List[str]]],
    ) -> ReservationEvent:
        reference = self._next_id(st, "events", "event_seq", "evt_")
        event = ReservationEvent(
            event_reference=reference,
            subject_type=subject_type,
            subject_reference=subject_reference,
            event_type=event_type,
            occurred_at=st.current_time,
            detail=detail,
        )
        st.events[reference] = event
        return event

    def _commit(self, st: TableBookState) -> TableBookState:
        return TableBookState.model_validate(st.model_dump())

    # ------------------------------------------------------------ serializers
    def _space_dict(self, space: SeatingSpace) -> dict:
        return {
            "space_code": space.space_code,
            "space_name": space.space_name,
            "min_party_size": space.min_party_size,
            "max_party_size": space.max_party_size,
            "turn_minutes": space.turn_minutes,
        }

    def _slot_dict(self, slot: AvailabilitySlot) -> dict:
        return {
            "slot_reference": slot.slot_reference,
            "service_date": slot.service_date,
            "seating_time": slot.seating_time,
            "time_zone": slot.time_zone,
            "space_code": slot.space_code,
            "space_name": slot.space_name,
            "tables_total": slot.tables_total,
            "tables_available": slot.tables_available,
            "status": slot.status,
            "published_at": slot.published_at,
            "withdrawn_at": slot.withdrawn_at,
            "withdrawal_note": slot.withdrawal_note,
        }

    def _slot_summary(self, slot: AvailabilitySlot) -> dict:
        return {
            "slot_reference": slot.slot_reference,
            "tables_total": slot.tables_total,
            "tables_available": slot.tables_available,
            "status": slot.status,
        }

    def _request_dict(self, request: ReservationRequest) -> dict:
        return {
            "request_reference": request.request_reference,
            "dinner_case_reference": request.dinner_case_reference,
            "service_date": request.service_date,
            "requested_seating_time": request.requested_seating_time,
            "arrival_time": request.arrival_time,
            "party_size": request.party_size,
            "preferred_space_code": request.preferred_space_code,
            "contact_name": request.contact_name,
            "note": request.note,
            "status": request.status,
            "recorded_at": request.recorded_at,
            "decided_at": request.decided_at,
            "decline_reason_code": request.decline_reason_code,
            "reservation_reference": request.reservation_reference,
            "withdrawal_note": request.withdrawal_note,
        }

    def _request_summary(self, request: ReservationRequest) -> dict:
        return {
            "request_reference": request.request_reference,
            "dinner_case_reference": request.dinner_case_reference,
            "service_date": request.service_date,
            "requested_seating_time": request.requested_seating_time,
            "party_size": request.party_size,
            "status": request.status,
            "decline_reason_code": request.decline_reason_code,
            "reservation_reference": request.reservation_reference,
            "recorded_at": request.recorded_at,
            "decided_at": request.decided_at,
        }

    def _reservation_dict(self, reservation: Reservation) -> dict:
        return {
            "reservation_reference": reservation.reservation_reference,
            "request_reference": reservation.request_reference,
            "dinner_case_reference": reservation.dinner_case_reference,
            "slot_reference": reservation.slot_reference,
            "service_date": reservation.service_date,
            "seating_time": reservation.seating_time,
            "time_zone": reservation.time_zone,
            "party_size": reservation.party_size,
            "space_code": reservation.space_code,
            "space_name": reservation.space_name,
            "turn_minutes": reservation.turn_minutes,
            "seating_ends_at": reservation.seating_ends_at,
            "arrival_time": reservation.arrival_time,
            "contact_name": reservation.contact_name,
            "note": reservation.note,
            "status": reservation.status,
            "issued_at": reservation.issued_at,
            "cancelled_at": reservation.cancelled_at,
            "cancellation_reason_code": reservation.cancellation_reason_code,
            "supersedes_reservation_reference": (
                reservation.supersedes_reservation_reference
            ),
            "superseded_by_reservation_reference": (
                reservation.superseded_by_reservation_reference
            ),
        }

    def _reservation_summary(self, reservation: Reservation) -> dict:
        return {
            "reservation_reference": reservation.reservation_reference,
            "request_reference": reservation.request_reference,
            "dinner_case_reference": reservation.dinner_case_reference,
            "service_date": reservation.service_date,
            "seating_time": reservation.seating_time,
            "party_size": reservation.party_size,
            "space_code": reservation.space_code,
            "space_name": reservation.space_name,
            "seating_ends_at": reservation.seating_ends_at,
            "status": reservation.status,
            "issued_at": reservation.issued_at,
            "superseded_by_reservation_reference": (
                reservation.superseded_by_reservation_reference
            ),
        }

    def _event_dict(self, event: ReservationEvent) -> dict:
        return {
            "event_reference": event.event_reference,
            "subject_type": event.subject_type,
            "subject_reference": event.subject_reference,
            "event_type": event.event_type,
            "occurred_at": event.occurred_at,
            "detail": dict(event.detail),
        }

    # ----------------------------------------------------------------- tools
    @tool
    def list_seating_spaces(self) -> dict:
        """List the seating areas availability can be published against.

        Shows each area's party-size band and turn time, so a host can see which
        area can take the party at all before searching: the Private Room seats
        8-12, the Dining Room 2-6 and the Patio 2-4.

        Returns:
            Dict with `spaces` (space_code, space_name, min_party_size,
            max_party_size, turn_minutes) in space_code order and `count`.
        """
        spaces = [
            self._space_dict(space)
            for space in sorted(
                self.config.spaces.values(), key=lambda item: item.space_code
            )
        ]
        return {"spaces": spaces, "count": len(spaces)}

    @tool
    def publish_availability(
        self, service_date: str, slots: List[Dict[str, Union[str, int]]]
    ) -> dict:
        """Publish bookable seatings for one service date.

        Each slot names an existing seating area, a local 24-hour seating time and
        1-20 tables; every seating instant must still be in the future. A slot
        that duplicates an open seating for the same date, time and area is
        refused, and the call is atomic: if any line is invalid nothing is
        published.

        Args:
            service_date: Local America/New_York service date, YYYY-MM-DD, e.g.
                "2026-07-24"; applies to every slot in the call.
            slots: One or more objects with keys `space_code` (dining_room |
                private_room | patio), `seating_time` (local "HH:MM") and
                `tables_total` (integer 1-20).

        Returns:
            Dict with `slots` (each published slot: slot_reference, service_date,
            seating_time, time_zone, space_code, space_name, tables_total,
            tables_available, status, published_at, withdrawn_at,
            withdrawal_note) and `count`.
        """
        if not self._valid_date(service_date):
            return self._error(
                "invalid_service_date",
                "service_date must be a calendar date in YYYY-MM-DD form.",
                "service_date",
            )
        if not isinstance(slots, list) or not slots:
            return self._error(
                "invalid_slots",
                "slots must be a non-empty array of slot objects.",
                "slots",
            )

        st = self.config.model_copy(deep=True)
        prepared: List[Dict[str, Union[str, int]]] = []
        seen: List[Dict[str, str]] = []
        for index, item in enumerate(slots):
            field = "slots[{0}]".format(index)
            if not isinstance(item, dict):
                return self._error(
                    "invalid_slot",
                    "{0} must be an object with space_code, seating_time and "
                    "tables_total.".format(field),
                    field,
                )
            space_code = item.get("space_code")
            seating_time = item.get("seating_time")
            tables_total = item.get("tables_total")
            if not isinstance(space_code, str):
                return self._error(
                    "invalid_space_code",
                    "{0}.space_code must be a string.".format(field),
                    field + ".space_code",
                )
            space = st.spaces.get(space_code)
            if space is None:
                return self._error(
                    "invalid_space_code",
                    "{0}.space_code {1!r} is not a published seating area.".format(
                        field, space_code
                    ),
                    field + ".space_code",
                )
            if not self._valid_time(seating_time):
                return self._error(
                    "invalid_seating_time",
                    "{0}.seating_time must be a local 24-hour time 'HH:MM'.".format(
                        field
                    ),
                    field + ".seating_time",
                )
            if isinstance(tables_total, bool) or not isinstance(tables_total, int):
                return self._error(
                    "invalid_tables_total",
                    "{0}.tables_total must be an integer between 1 and 20.".format(
                        field
                    ),
                    field + ".tables_total",
                )
            if tables_total < 1 or tables_total > 20:
                return self._error(
                    "invalid_tables_total",
                    "{0}.tables_total must be between 1 and 20.".format(field),
                    field + ".tables_total",
                )
            combination = {
                "space_code": space_code,
                "seating_time": seating_time,
            }
            if combination in seen:
                return self._error(
                    "duplicate_slot",
                    "The call publishes {0} on {1} at {2} more than once.".format(
                        space_code, service_date, seating_time
                    ),
                    field,
                )
            seen.append(combination)
            for existing in st.slots.values():
                if (
                    existing.service_date == service_date
                    and existing.seating_time == seating_time
                    and existing.space_code == space_code
                    and existing.status == "open"
                ):
                    return self._error(
                        "duplicate_slot",
                        "An open slot already exists for {0} on {1} at {2}.".format(
                            space_code, service_date, seating_time
                        ),
                        field,
                    )
            if self._is_past(service_date, seating_time):
                return self._error(
                    "seating_in_past",
                    "{0} at {1} on {2} is not after the current time.".format(
                        space_code, seating_time, service_date
                    ),
                    field + ".seating_time",
                )
            prepared.append(
                {
                    "space_code": space_code,
                    "seating_time": seating_time,
                    "tables_total": tables_total,
                }
            )

        published: List[AvailabilitySlot] = []
        for line in prepared:
            space_code = str(line["space_code"])
            seating_time = str(line["seating_time"])
            tables_total = int(line["tables_total"])
            reference = self._next_id(st, "slots", "slot_seq", "slot_")
            slot = AvailabilitySlot(
                slot_reference=reference,
                service_date=service_date,
                seating_time=seating_time,
                space_code=space_code,
                space_name=_SPACE_NAMES[space_code],
                tables_total=tables_total,
                tables_available=tables_total,
                status="open",
                published_at=st.current_time,
            )
            st.slots[reference] = slot
            published.append(slot)
            self._append_event(
                st,
                "slot",
                reference,
                "slot_published",
                {
                    "space_code": space_code,
                    "seating_time": seating_time,
                    "tables_total": tables_total,
                },
            )

        self.config = self._commit(st)
        return {
            "slots": [self._slot_dict(slot) for slot in published],
            "count": len(published),
        }

    @tool
    def withdraw_availability_slot(self, slot_reference: str, withdrawal_note: str) -> dict:
        """Withdraw a published seating so it stops satisfying new requests.

        The slot stays readable and any reservation already issued in it is left
        untouched; recovery for that party is reschedule_reservation or
        cancel_reservation. Re-withdrawing an already withdrawn slot is refused.

        Args:
            slot_reference: Slot to retire, from search_availability or
                list_availability_slots.
            withdrawal_note: Host's reason, e.g. "private event"; stored on the
                slot and returned by every later slot read.

        Returns:
            Dict with `slot` (slot_reference, service_date, seating_time,
            space_code, tables_total, tables_available, status, withdrawn_at,
            withdrawal_note).
        """
        error = self._require_str(slot_reference, "slot_reference")
        if error:
            return error
        error = self._require_str(withdrawal_note, "withdrawal_note")
        if error:
            return error

        st = self.config.model_copy(deep=True)
        slot = st.slots.get(slot_reference)
        if slot is None:
            return self._error(
                "slot_not_found",
                "No availability slot with reference {0}.".format(slot_reference),
                "slot_reference",
            )
        if slot.status == "withdrawn":
            return self._error(
                "slot_already_withdrawn",
                "Slot {0} is already withdrawn.".format(slot_reference),
                "slot_reference",
            )
        slot.status = "withdrawn"
        slot.withdrawn_at = st.current_time
        slot.withdrawal_note = withdrawal_note
        self._append_event(
            st,
            "slot",
            slot.slot_reference,
            "slot_withdrawn",
            {
                "withdrawal_note": withdrawal_note,
                "tables_available": slot.tables_available,
            },
        )
        self.config = self._commit(st)
        return {"slot": self._slot_dict(slot)}

    @tool
    def list_availability_slots(
        self,
        service_date: Optional[str] = None,
        space_code: Optional[Literal["dining_room", "private_room", "patio"]] = None,
        status: Literal["open", "withdrawn", "all"] = "all",
    ) -> dict:
        """Read published availability, including withdrawn seatings.

        Filters combine; the default status "all" also returns withdrawn slots so
        a host can see what was offered and why a seating is no longer bookable.

        Args:
            service_date: Restrict to one local service date, YYYY-MM-DD. Omit for
                all dates.
            space_code: Restrict to dining_room | private_room | patio. Omit for
                all spaces.
            status: open | withdrawn | all; defaults to all.

        Returns:
            Dict with `slots` (full slot records) ordered by service_date,
            seating_time then space_code, and `count`.
        """
        if service_date is not None and not self._valid_date(service_date):
            return self._error(
                "invalid_service_date",
                "service_date must be a calendar date in YYYY-MM-DD form.",
                "service_date",
            )
        if space_code is not None and space_code not in self.config.spaces:
            return self._error(
                "invalid_space_code",
                "space_code must be one of dining_room, private_room, patio.",
                "space_code",
            )
        if status not in ("open", "withdrawn", "all"):
            return self._error(
                "invalid_status",
                "status must be one of open, withdrawn, all.",
                "status",
            )
        rows = []
        for slot in self.config.slots.values():
            if service_date is not None and slot.service_date != service_date:
                continue
            if space_code is not None and slot.space_code != space_code:
                continue
            if status != "all" and slot.status != status:
                continue
            rows.append(slot)
        rows.sort(key=lambda item: (item.service_date, item.seating_time, item.space_code))
        return {"slots": [self._slot_dict(slot) for slot in rows], "count": len(rows)}

    @tool
    def search_availability(
        self,
        service_date: str,
        party_size: int,
        earliest_seating_time: Optional[str] = None,
        latest_seating_time: Optional[str] = None,
        space_code: Optional[Literal["dining_room", "private_room", "patio"]] = None,
    ) -> dict:
        """Search open seatings that can take a party on one service date.

        Pure read: returns open slots with tables left whose seating area's party
        band admits the headcount and whose seating time falls inside the optional
        inclusive window. An empty result is a normal answer, not an error, and is
        what supports declining with no_table_for_party. Nothing is held.

        Args:
            service_date: Local service date to search, YYYY-MM-DD, e.g.
                "2026-07-24".
            party_size: Headcount to seat, 1-30; only areas whose band contains it
                are returned (12 returns the Private Room only).
            earliest_seating_time: Inclusive lower bound, local "HH:MM". Omit for
                no lower bound.
            latest_seating_time: Inclusive upper bound, local "HH:MM". Omit for no
                upper bound.
            space_code: Restrict to dining_room | private_room | patio. Omit for all
                spaces.

        Returns:
            Dict with `service_date`, `party_size`, `time_zone`, `slots` (each with
            slot_reference, seating_time, space_code, space_name,
            tables_available, turn_minutes) and `count`.
        """
        if not self._valid_date(service_date):
            return self._error(
                "invalid_service_date",
                "service_date must be a calendar date in YYYY-MM-DD form.",
                "service_date",
            )
        error = self._require_int(party_size, "party_size", 1, 30)
        if error:
            return error
        for field, value in (
            ("earliest_seating_time", earliest_seating_time),
            ("latest_seating_time", latest_seating_time),
        ):
            if value is not None and not self._valid_time(value):
                return self._error(
                    "invalid_seating_time",
                    "{0} must be a local 24-hour time 'HH:MM'.".format(field),
                    field,
                )
        if (
            earliest_seating_time is not None
            and latest_seating_time is not None
            and earliest_seating_time > latest_seating_time
        ):
            return self._error(
                "invalid_time_window",
                "earliest_seating_time must not be later than latest_seating_time.",
                "earliest_seating_time",
            )
        if space_code is not None and space_code not in self.config.spaces:
            return self._error(
                "invalid_space_code",
                "space_code must be one of dining_room, private_room, patio.",
                "space_code",
            )

        rows: List[dict] = []
        for slot in self.config.slots.values():
            if slot.service_date != service_date or slot.status != "open":
                continue
            if slot.tables_available < 1:
                continue
            if space_code is not None and slot.space_code != space_code:
                continue
            space = self.config.spaces.get(slot.space_code)
            if space is None:
                continue
            if not (space.min_party_size <= party_size <= space.max_party_size):
                continue
            if (
                earliest_seating_time is not None
                and slot.seating_time < earliest_seating_time
            ):
                continue
            if latest_seating_time is not None and slot.seating_time > latest_seating_time:
                continue
            rows.append(
                {
                    "slot_reference": slot.slot_reference,
                    "seating_time": slot.seating_time,
                    "space_code": slot.space_code,
                    "space_name": slot.space_name,
                    "tables_available": slot.tables_available,
                    "turn_minutes": space.turn_minutes,
                }
            )
        rows.sort(key=lambda item: (item["seating_time"], item["space_code"]))
        return {
            "service_date": service_date,
            "party_size": party_size,
            "time_zone": TIME_ZONE,
            "slots": rows,
            "count": len(rows),
        }

    def _live_duplicate(
        self,
        st: TableBookState,
        dinner_case_reference: str,
        service_date: str,
        requested_seating_time: str,
        party_size: int,
        skip: Optional[str] = None,
    ) -> Optional[ReservationRequest]:
        for request in st.requests.values():
            if request.request_reference == skip:
                continue
            if request.status != "pending":
                continue
            if (
                request.dinner_case_reference == dinner_case_reference
                and request.service_date == service_date
                and request.requested_seating_time == requested_seating_time
                and request.party_size == party_size
            ):
                return request
        return None

    @tool
    def create_reservation_request(
        self,
        dinner_case_reference: str,
        service_date: str,
        requested_seating_time: str,
        arrival_time: str,
        party_size: int,
        contact_name: str,
        preferred_space_code: Optional[
            Literal["dining_room", "private_room", "patio"]
        ] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Record a party's ask as a pending reservation request.

        The ask is recorded pending even when no seating could take it; it is
        refused only for input the desk cannot hold: a headcount outside every
        seating area's band, a seating instant at or before the current time, an
        unknown space code, or a live pending request already carrying the same
        dinner-case reference, date, seating time and headcount. The dinner-case
        reference is stored verbatim and never validated against another system.

        Args:
            dinner_case_reference: Opaque coordinator-supplied dinner-case
                reference, e.g. "HT-2026-07-24-dinner"; copied onto the reservation.
            service_date: Local service date asked for, YYYY-MM-DD.
            requested_seating_time: Local 24-hour seating time asked for, e.g.
                "19:00".
            arrival_time: Local 24-hour arrival time stated, e.g. "18:45".
            party_size: Headcount asked for, 1-30; 12 needs the Private Room.
            contact_name: Contact name recorded for the ask.
            preferred_space_code: Optional preferred area (dining_room |
                private_room | patio); a preference, not a guarantee.
            note: Optional free-text host note carried onto the reservation.

        Returns:
            Dict with `request`: request_reference, dinner_case_reference,
            service_date, requested_seating_time, arrival_time, party_size,
            preferred_space_code, contact_name, note, status, recorded_at,
            decided_at, decline_reason_code, reservation_reference,
            withdrawal_note.
        """
        error = self._require_str(dinner_case_reference, "dinner_case_reference")
        if error:
            return error
        if not self._valid_date(service_date):
            return self._error(
                "invalid_service_date",
                "service_date must be a calendar date in YYYY-MM-DD form.",
                "service_date",
            )
        if not self._valid_time(requested_seating_time):
            return self._error(
                "invalid_requested_seating_time",
                "requested_seating_time must be a local 24-hour time 'HH:MM'.",
                "requested_seating_time",
            )
        if not self._valid_time(arrival_time):
            return self._error(
                "invalid_arrival_time",
                "arrival_time must be a local 24-hour time 'HH:MM'.",
                "arrival_time",
            )
        error = self._require_int(party_size, "party_size", 1, 30)
        if error:
            return error
        error = self._require_str(contact_name, "contact_name")
        if error:
            return error
        if preferred_space_code is not None and preferred_space_code not in self.config.spaces:
            return self._error(
                "invalid_space_code",
                "preferred_space_code must be one of dining_room, private_room, patio.",
                "preferred_space_code",
            )
        if note is not None and not isinstance(note, str):
            return self._error("invalid_note", "note must be a string.", "note")

        st = self.config.model_copy(deep=True)
        if not self._band_admits(st, party_size):
            return self._error(
                "party_size_unseatable",
                "No seating space admits a party of {0}; the largest seats {1}.".format(
                    party_size, self._largest_party(st)
                ),
                "party_size",
            )
        if self._is_past(service_date, requested_seating_time):
            return self._error(
                "seating_in_past",
                "{0} on {1} is at or before the current time.".format(
                    requested_seating_time, service_date
                ),
                "requested_seating_time",
            )
        duplicate = self._live_duplicate(
            st,
            dinner_case_reference,
            service_date,
            requested_seating_time,
            party_size,
        )
        if duplicate is not None:
            return self._error(
                "duplicate_request",
                "Pending request {0} already asks for the same dinner case, date, "
                "seating time and headcount.".format(duplicate.request_reference),
                "dinner_case_reference",
            )

        reference = self._next_id(st, "requests", "request_seq", "req_")
        request = ReservationRequest(
            request_reference=reference,
            dinner_case_reference=dinner_case_reference,
            service_date=service_date,
            requested_seating_time=requested_seating_time,
            arrival_time=arrival_time,
            party_size=party_size,
            preferred_space_code=preferred_space_code,
            contact_name=contact_name,
            note=note,
            status="pending",
            recorded_at=st.current_time,
        )
        st.requests[reference] = request
        self._append_event(
            st,
            "request",
            reference,
            "request_recorded",
            {
                "service_date": service_date,
                "requested_seating_time": requested_seating_time,
                "party_size": party_size,
                "dinner_case_reference": dinner_case_reference,
            },
        )
        self.config = self._commit(st)
        return {"request": self._request_dict(request)}

    @tool
    def correct_reservation_request(
        self,
        request_reference: str,
        dinner_case_reference: Optional[str] = None,
        service_date: Optional[str] = None,
        requested_seating_time: Optional[str] = None,
        arrival_time: Optional[str] = None,
        party_size: Optional[int] = None,
        contact_name: Optional[str] = None,
        preferred_space_code: Optional[
            Literal["dining_room", "private_room", "patio"]
        ] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Correct a pending request before the host decides it.

        Supplied fields replace the stored ones and are re-validated exactly as on
        creation; the request stays pending with its recorded_at unchanged and a
        request_corrected event names the changed fields. A decided or withdrawn
        request is refused, and a reservation is never touched here.

        Args:
            request_reference: Pending request to amend.
            dinner_case_reference: Replacement opaque dinner-case reference.
            service_date: Replacement local service date, YYYY-MM-DD.
            requested_seating_time: Replacement local 24-hour seating time.
            arrival_time: Replacement local 24-hour arrival time.
            party_size: Replacement headcount, 1-30, constrained by the space bands.
            contact_name: Replacement contact name.
            preferred_space_code: Replacement preferred area (dining_room |
                private_room | patio).
            note: Replacement free-text host note.

        Returns:
            Dict with `request` (the full corrected request record) and
            `changed_fields`, the names of the fields actually replaced.
        """
        error = self._require_str(request_reference, "request_reference")
        if error:
            return error
        supplied = {
            "dinner_case_reference": dinner_case_reference,
            "service_date": service_date,
            "requested_seating_time": requested_seating_time,
            "arrival_time": arrival_time,
            "party_size": party_size,
            "contact_name": contact_name,
            "preferred_space_code": preferred_space_code,
            "note": note,
        }
        if all(value is None for value in supplied.values()):
            return self._error(
                "no_changes",
                "Supply at least one field to correct.",
                "request_reference",
            )

        st = self.config.model_copy(deep=True)
        request = st.requests.get(request_reference)
        if request is None:
            return self._error(
                "request_not_found",
                "No reservation request with reference {0}.".format(request_reference),
                "request_reference",
            )
        if request.status != "pending":
            return self._error(
                "request_already_decided",
                "Request {0} is {1}; pending-only corrections are no longer "
                "possible.".format(request_reference, request.status),
                "request_reference",
            )

        for field in ("dinner_case_reference", "contact_name"):
            value = supplied[field]
            if value is not None and not isinstance(value, str):
                return self._error(
                    "invalid_" + field, "{0} must be a string.".format(field), field
                )
        if note is not None and not isinstance(note, str):
            return self._error("invalid_note", "note must be a string.", "note")
        if service_date is not None and not self._valid_date(service_date):
            return self._error(
                "invalid_service_date",
                "service_date must be a calendar date in YYYY-MM-DD form.",
                "service_date",
            )
        for field in ("requested_seating_time", "arrival_time"):
            value = supplied[field]
            if value is not None and not self._valid_time(value):
                return self._error(
                    "invalid_" + field,
                    "{0} must be a local 24-hour time 'HH:MM'.".format(field),
                    field,
                )
        if party_size is not None:
            error = self._require_int(party_size, "party_size", 1, 30)
            if error:
                return error
        if preferred_space_code is not None and preferred_space_code not in st.spaces:
            return self._error(
                "invalid_space_code",
                "preferred_space_code must be one of dining_room, private_room, patio.",
                "preferred_space_code",
            )

        effective_party = party_size if party_size is not None else request.party_size
        effective_date = service_date if service_date is not None else request.service_date
        effective_time = (
            requested_seating_time
            if requested_seating_time is not None
            else request.requested_seating_time
        )
        effective_case = (
            dinner_case_reference
            if dinner_case_reference is not None
            else request.dinner_case_reference
        )
        if not self._band_admits(st, effective_party):
            return self._error(
                "party_size_unseatable",
                "No seating space admits a party of {0}; the largest seats {1}.".format(
                    effective_party, self._largest_party(st)
                ),
                "party_size",
            )
        if self._is_past(effective_date, effective_time):
            return self._error(
                "seating_in_past",
                "{0} on {1} is at or before the current time.".format(
                    effective_time, effective_date
                ),
                "requested_seating_time",
            )
        duplicate = self._live_duplicate(
            st,
            effective_case,
            effective_date,
            effective_time,
            effective_party,
            skip=request.request_reference,
        )
        if duplicate is not None:
            return self._error(
                "duplicate_request",
                "Pending request {0} already asks for the same dinner case, date, "
                "seating time and headcount.".format(duplicate.request_reference),
                "dinner_case_reference",
            )

        changed: List[str] = []
        for field, value in supplied.items():
            if value is None:
                continue
            if getattr(request, field) != value:
                setattr(request, field, value)
                changed.append(field)
        if not changed:
            return self._error(
                "no_changes",
                "Every supplied value already matches request {0}.".format(
                    request_reference
                ),
                "request_reference",
            )
        detail: Dict[str, Union[str, int, List[str]]] = {"changed_fields": changed}
        for field in changed:
            detail[field] = getattr(request, field)
        self._append_event(
            st, "request", request.request_reference, "request_corrected", detail
        )
        self.config = self._commit(st)
        return {
            "request": self._request_dict(st.requests[request.request_reference]),
            "changed_fields": changed,
        }

    @tool
    def withdraw_reservation_request(self, request_reference: str, withdrawal_note: str) -> dict:
        """Withdraw a pending ask before the host decides it.

        The request becomes withdrawn with a decided_at stamp and the note stored;
        no seat is consumed and no reservation exists. A confirmed, declined or
        already withdrawn request is refused as terminal - after confirmation the
        path is cancel_reservation.

        Args:
            request_reference: Pending request to withdraw.
            withdrawal_note: Why the ask is withdrawn, e.g. "coordinator switched to
                a delivery order"; stored and returned by later reads.

        Returns:
            Dict with `request`: the full withdrawn request record.
        """
        error = self._require_str(request_reference, "request_reference")
        if error:
            return error
        error = self._require_str(withdrawal_note, "withdrawal_note")
        if error:
            return error

        st = self.config.model_copy(deep=True)
        request = st.requests.get(request_reference)
        if request is None:
            return self._error(
                "request_not_found",
                "No reservation request with reference {0}.".format(request_reference),
                "request_reference",
            )
        if request.status != "pending":
            return self._error(
                "request_already_decided",
                "Request {0} is {1} and cannot be withdrawn.".format(
                    request_reference, request.status
                ),
                "request_reference",
            )
        request.status = "withdrawn"
        request.decided_at = st.current_time
        request.withdrawal_note = withdrawal_note
        self._append_event(
            st,
            "request",
            request.request_reference,
            "request_withdrawn",
            {"withdrawal_note": withdrawal_note},
        )
        self.config = self._commit(st)
        return {"request": self._request_dict(st.requests[request.request_reference])}

    @tool
    def confirm_reservation_request(self, request_reference: str, slot_reference: str) -> dict:
        """Accept a pending request into a published seating and issue a reservation.

        The request must still be pending and the slot must be open, on the
        request's service date, with at least one table left, in an area whose
        party band admits the headcount, and with a seating instant still in the
        future. One table is consumed and a reservation is issued that fixes the
        headcount, seating time and seating area; it carries no price, menu,
        allergen, dietary or voucher field. The slot's seating time may differ from
        the time asked for.

        Args:
            request_reference: Pending request being accepted.
            slot_reference: Published seating to seat the party in, from
                search_availability or list_availability_slots.

        Returns:
            Dict with `reservation` (reservation_reference, request_reference,
            dinner_case_reference, slot_reference, service_date, seating_time,
            time_zone, party_size, space_code, space_name, turn_minutes,
            seating_ends_at, arrival_time, contact_name, note, status, issued_at,
            cancellation fields and supersession links), plus `slot` and
            `request_status`.
        """
        error = self._require_str(request_reference, "request_reference")
        if error:
            return error
        error = self._require_str(slot_reference, "slot_reference")
        if error:
            return error

        st = self.config.model_copy(deep=True)
        request = st.requests.get(request_reference)
        if request is None:
            return self._error(
                "request_not_found",
                "No reservation request with reference {0}.".format(request_reference),
                "request_reference",
            )
        if request.status != "pending":
            return self._error(
                "request_already_decided",
                "Request {0} is {1}; only a pending request can be confirmed.".format(
                    request_reference, request.status
                ),
                "request_reference",
            )
        slot = st.slots.get(slot_reference)
        if slot is None:
            return self._error(
                "slot_not_found",
                "No availability slot with reference {0}.".format(slot_reference),
                "slot_reference",
            )
        if slot.status != "open":
            return self._error(
                "slot_withdrawn",
                "Slot {0} is withdrawn and cannot seat a party.".format(slot_reference),
                "slot_reference",
            )
        if slot.tables_available < 1:
            return self._error(
                "slot_not_available",
                "Slot {0} has no tables left.".format(slot_reference),
                "slot_reference",
            )
        if slot.service_date != request.service_date:
            return self._error(
                "slot_date_mismatch",
                "Slot {0} is on {1}; request {2} asks for {3}.".format(
                    slot_reference, slot.service_date, request_reference, request.service_date
                ),
                "slot_reference",
            )
        space = st.spaces.get(slot.space_code)
        if space is None:
            return self._error(
                "slot_not_available",
                "Slot {0} names an unknown seating area.".format(slot_reference),
                "slot_reference",
            )
        if not (space.min_party_size <= request.party_size <= space.max_party_size):
            return self._error(
                "party_size_mismatch",
                "{0} seats parties of {1}-{2}; the request is for {3}.".format(
                    space.space_name,
                    space.min_party_size,
                    space.max_party_size,
                    request.party_size,
                ),
                "slot_reference",
            )
        if self._is_past(slot.service_date, slot.seating_time):
            return self._error(
                "seating_in_past",
                "{0} on {1} is at or before the current time.".format(
                    slot.seating_time, slot.service_date
                ),
                "slot_reference",
            )

        slot.tables_available = slot.tables_available - 1
        reference = self._next_id(st, "reservations", "reservation_seq", "res_")
        reservation = Reservation(
            reservation_reference=reference,
            request_reference=request.request_reference,
            dinner_case_reference=request.dinner_case_reference,
            slot_reference=slot.slot_reference,
            service_date=slot.service_date,
            seating_time=slot.seating_time,
            party_size=request.party_size,
            space_code=slot.space_code,
            space_name=slot.space_name,
            turn_minutes=space.turn_minutes,
            seating_ends_at=self._seating_end(slot.seating_time, space.turn_minutes),
            arrival_time=request.arrival_time,
            contact_name=request.contact_name,
            note=request.note,
            status="confirmed",
            issued_at=st.current_time,
        )
        st.reservations[reference] = reservation
        request.status = "confirmed"
        request.decided_at = st.current_time
        request.reservation_reference = reference
        self._append_event(
            st,
            "request",
            request.request_reference,
            "request_confirmed",
            {
                "slot_reference": slot.slot_reference,
                "reservation_reference": reference,
                "party_size": reservation.party_size,
                "seating_time": reservation.seating_time,
                "space_code": reservation.space_code,
            },
        )
        self.config = self._commit(st)
        return {
            "reservation": self._reservation_dict(st.reservations[reference]),
            "slot": self._slot_summary(st.slots[slot.slot_reference]),
            "request_status": st.requests[request.request_reference].status,
        }

    @tool
    def decline_reservation_request(
        self,
        request_reference: str,
        decline_reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Decline a pending request because no table can take the party.

        This is the completed negative outcome the coordinator needs before falling
        back to delivery: the request is stored declined with the reason and a
        decision stamp, and no seat is consumed. Only no_table_for_party is issued
        here; the shared codes menu_unavailable, outside_delivery_window and
        over_budget belong to other desks and are refused.

        Args:
            request_reference: Pending request being declined.
            decline_reason_code: Must be "no_table_for_party".
            note: Optional host explanation, e.g. "private room withdrawn for a
                private event"; stored and returned by later reads.

        Returns:
            Dict with `request`: request_reference, dinner_case_reference,
            service_date, requested_seating_time, party_size, status,
            decided_at, decline_reason_code and reservation_reference.
        """
        error = self._require_str(request_reference, "request_reference")
        if error:
            return error
        error = self._require_str(decline_reason_code, "decline_reason_code")
        if error:
            return error
        if decline_reason_code != "no_table_for_party":
            return self._error(
                "invalid_decline_reason",
                "decline_reason_code must be no_table_for_party.",
                "decline_reason_code",
            )
        if note is not None and not isinstance(note, str):
            return self._error("invalid_note", "note must be a string.", "note")

        st = self.config.model_copy(deep=True)
        request = st.requests.get(request_reference)
        if request is None:
            return self._error(
                "request_not_found",
                "No reservation request with reference {0}.".format(request_reference),
                "request_reference",
            )
        if request.status != "pending":
            return self._error(
                "request_already_decided",
                "Request {0} is {1}; only a pending request can be declined.".format(
                    request_reference, request.status
                ),
                "request_reference",
            )
        request.status = "declined"
        request.decided_at = st.current_time
        request.decline_reason_code = "no_table_for_party"
        if note is not None:
            request.note = note
        detail: Dict[str, Union[str, int, List[str]]] = {
            "decline_reason_code": "no_table_for_party"
        }
        if note is not None:
            detail["note"] = note
        self._append_event(
            st, "request", request.request_reference, "request_declined", detail
        )
        self.config = self._commit(st)
        return {
            "request": {
                "request_reference": request.request_reference,
                "dinner_case_reference": request.dinner_case_reference,
                "service_date": request.service_date,
                "requested_seating_time": request.requested_seating_time,
                "party_size": request.party_size,
                "status": request.status,
                "decided_at": request.decided_at,
                "decline_reason_code": request.decline_reason_code,
                "reservation_reference": request.reservation_reference,
                "note": request.note,
            }
        }

    @tool
    def get_reservation_request(self, request_reference: str) -> dict:
        """Read one request and its standing.

        Pure read by reference: shows whether the ask is pending, was accepted with
        which reservation, was declined with no_table_for_party, or was withdrawn
        and why.

        Args:
            request_reference: Request to read, e.g. "req_0001".

        Returns:
            Dict with `request`: the complete stored request including
            dinner_case_reference, status, decline_reason_code,
            reservation_reference and withdrawal_note.
        """
        error = self._require_str(request_reference, "request_reference")
        if error:
            return error
        request = self.config.requests.get(request_reference)
        if request is None:
            return self._error(
                "request_not_found",
                "No reservation request with reference {0}.".format(request_reference),
                "request_reference",
            )
        return {"request": self._request_dict(request)}

    @tool
    def list_reservation_requests(
        self,
        dinner_case_reference: Optional[str] = None,
        service_date: Optional[str] = None,
        status: Literal["pending", "confirmed", "declined", "withdrawn", "all"] = "all",
        preferred_space_code: Optional[
            Literal["dining_room", "private_room", "patio"]
        ] = None,
    ) -> dict:
        """Find reservation requests by dinner case, date, status or preference.

        Pure read ordered by recorded_at then request_reference; filters combine and
        the default status "all" includes confirmed, declined and withdrawn asks.
        This is how the coordinator's dinner case is matched to the ask and its
        decision.

        Args:
            dinner_case_reference: Exact opaque dinner-case reference as supplied by
                the coordinator. Omit for all cases.
            service_date: Restrict to one local service date, YYYY-MM-DD.
            status: pending | confirmed | declined | withdrawn | all; defaults to
                all.
            preferred_space_code: Restrict to requests whose preferred area is
                dining_room | private_room | patio.

        Returns:
            Dict with `requests` (request_reference, dinner_case_reference,
            service_date, requested_seating_time, party_size, status,
            decline_reason_code, reservation_reference, recorded_at, decided_at)
            and `count`.
        """
        if dinner_case_reference is not None and not isinstance(dinner_case_reference, str):
            return self._error(
                "invalid_dinner_case_reference",
                "dinner_case_reference must be a string.",
                "dinner_case_reference",
            )
        if service_date is not None and not self._valid_date(service_date):
            return self._error(
                "invalid_service_date",
                "service_date must be a calendar date in YYYY-MM-DD form.",
                "service_date",
            )
        if status not in ("pending", "confirmed", "declined", "withdrawn", "all"):
            return self._error(
                "invalid_status",
                "status must be one of pending, confirmed, declined, withdrawn, all.",
                "status",
            )
        if (
            preferred_space_code is not None
            and preferred_space_code not in self.config.spaces
        ):
            return self._error(
                "invalid_space_code",
                "preferred_space_code must be one of dining_room, private_room, patio.",
                "preferred_space_code",
            )
        rows = []
        for request in self.config.requests.values():
            if (
                dinner_case_reference is not None
                and request.dinner_case_reference != dinner_case_reference
            ):
                continue
            if service_date is not None and request.service_date != service_date:
                continue
            if status != "all" and request.status != status:
                continue
            if (
                preferred_space_code is not None
                and request.preferred_space_code != preferred_space_code
            ):
                continue
            rows.append(request)
        rows.sort(key=lambda item: (item.recorded_at, item.request_reference))
        return {
            "requests": [self._request_summary(request) for request in rows],
            "count": len(rows),
        }

    @tool
    def get_reservation(self, reservation_reference: str) -> dict:
        """Read a reservation's standing by reference.

        Pure read: shows the fixed headcount, seating time and area, the turn and
        its end, and, when the reservation no longer stands, whether it was
        cancelled (with reason) or superseded (with the live replacement
        reference). No monetary, menu, allergen, dietary or voucher field is ever
        returned.

        Args:
            reservation_reference: Reservation to read, e.g. "res_0001".

        Returns:
            Dict with `reservation`: reservation_reference, request_reference,
            dinner_case_reference, slot_reference, service_date, seating_time,
            time_zone, party_size, space_code, space_name, turn_minutes,
            seating_ends_at, arrival_time, contact_name, note, status, issued_at,
            cancelled_at, cancellation_reason_code and both supersession links.
        """
        error = self._require_str(reservation_reference, "reservation_reference")
        if error:
            return error
        reservation = self.config.reservations.get(reservation_reference)
        if reservation is None:
            return self._error(
                "reservation_not_found",
                "No reservation with reference {0}.".format(reservation_reference),
                "reservation_reference",
            )
        return {"reservation": self._reservation_dict(reservation)}

    @tool
    def list_reservations(
        self,
        service_date: Optional[str] = None,
        status: Literal["confirmed", "cancelled", "superseded", "all"] = "all",
        space_code: Optional[Literal["dining_room", "private_room", "patio"]] = None,
        dinner_case_reference: Optional[str] = None,
    ) -> dict:
        """List issued reservations by date, status, area or dinner case.

        Pure read ordered by service_date, seating_time then reservation_reference;
        filters combine and the default status "all" includes cancelled and
        superseded records. Use it to find the live reference for a party.

        Args:
            service_date: Restrict to one local service date, YYYY-MM-DD.
            status: confirmed | cancelled | superseded | all; defaults to all.
            space_code: Restrict to dining_room | private_room | patio.
            dinner_case_reference: Restrict to reservations carrying this opaque
                dinner-case reference.

        Returns:
            Dict with `reservations` (reservation_reference, request_reference,
            dinner_case_reference, service_date, seating_time, party_size,
            space_code, space_name, seating_ends_at, status, issued_at,
            superseded_by_reservation_reference) and `count`.
        """
        if service_date is not None and not self._valid_date(service_date):
            return self._error(
                "invalid_service_date",
                "service_date must be a calendar date in YYYY-MM-DD form.",
                "service_date",
            )
        if status not in ("confirmed", "cancelled", "superseded", "all"):
            return self._error(
                "invalid_status",
                "status must be one of confirmed, cancelled, superseded, all.",
                "status",
            )
        if space_code is not None and space_code not in self.config.spaces:
            return self._error(
                "invalid_space_code",
                "space_code must be one of dining_room, private_room, patio.",
                "space_code",
            )
        if dinner_case_reference is not None and not isinstance(dinner_case_reference, str):
            return self._error(
                "invalid_dinner_case_reference",
                "dinner_case_reference must be a string.",
                "dinner_case_reference",
            )
        rows = []
        for reservation in self.config.reservations.values():
            if service_date is not None and reservation.service_date != service_date:
                continue
            if status != "all" and reservation.status != status:
                continue
            if space_code is not None and reservation.space_code != space_code:
                continue
            if (
                dinner_case_reference is not None
                and reservation.dinner_case_reference != dinner_case_reference
            ):
                continue
            rows.append(reservation)
        rows.sort(
            key=lambda item: (
                item.service_date,
                item.seating_time,
                item.reservation_reference,
            )
        )
        return {
            "reservations": [self._reservation_summary(item) for item in rows],
            "count": len(rows),
        }

    @tool
    def reschedule_reservation(self, reservation_reference: str, target_slot_reference: str) -> dict:
        """Move a confirmed reservation to another published seating.

        The headcount never changes here: a different headcount requires
        cancel_reservation plus a new request. The old slot's table is returned
        (capped at its total, even if that slot is withdrawn), the target slot's
        table is consumed, and a new reservation reference is issued that supersedes
        the old one; the old record stays readable and links to the live reference,
        and the request now points at the replacement.

        Args:
            reservation_reference: Currently confirmed reservation to move, e.g.
                "res_0001".
            target_slot_reference: Published seating to move the party into, from
                search_availability or list_availability_slots.

        Returns:
            Dict with `reservation` (the new live reservation record),
            `previous_reservation` (reservation_reference, status,
            superseded_by_reservation_reference), `released_slot` and
            `consumed_slot` (slot_reference and tables_available).
        """
        error = self._require_str(reservation_reference, "reservation_reference")
        if error:
            return error
        error = self._require_str(target_slot_reference, "target_slot_reference")
        if error:
            return error

        st = self.config.model_copy(deep=True)
        reservation = st.reservations.get(reservation_reference)
        if reservation is None:
            return self._error(
                "reservation_not_found",
                "No reservation with reference {0}.".format(reservation_reference),
                "reservation_reference",
            )
        if reservation.status != "confirmed":
            return self._error(
                "reservation_not_confirmed",
                "Reservation {0} is {1} and cannot be rescheduled.".format(
                    reservation_reference, reservation.status
                ),
                "reservation_reference",
            )
        target = st.slots.get(target_slot_reference)
        if target is None:
            return self._error(
                "slot_not_found",
                "No availability slot with reference {0}.".format(
                    target_slot_reference
                ),
                "target_slot_reference",
            )
        if target.slot_reference == reservation.slot_reference:
            return self._error(
                "slot_unchanged",
                "Reservation {0} already holds slot {1}; choose a different "
                "seating.".format(reservation_reference, target.slot_reference),
                "target_slot_reference",
            )
        if target.status != "open":
            return self._error(
                "slot_withdrawn",
                "Slot {0} is withdrawn and cannot seat a party.".format(
                    target_slot_reference
                ),
                "target_slot_reference",
            )
        if target.tables_available < 1:
            return self._error(
                "slot_not_available",
                "Slot {0} has no tables left.".format(target_slot_reference),
                "target_slot_reference",
            )
        space = st.spaces.get(target.space_code)
        if space is None:
            return self._error(
                "slot_not_available",
                "Slot {0} names an unknown seating area.".format(
                    target_slot_reference
                ),
                "target_slot_reference",
            )
        if not (space.min_party_size <= reservation.party_size <= space.max_party_size):
            return self._error(
                "party_size_mismatch",
                "{0} seats parties of {1}-{2}; the reservation is for {3}.".format(
                    space.space_name,
                    space.min_party_size,
                    space.max_party_size,
                    reservation.party_size,
                ),
                "target_slot_reference",
            )
        if self._is_past(target.service_date, target.seating_time):
            return self._error(
                "seating_in_past",
                "{0} on {1} is at or before the current time.".format(
                    target.seating_time, target.service_date
                ),
                "target_slot_reference",
            )

        released = st.slots[reservation.slot_reference]
        released.tables_available = min(
            released.tables_total, released.tables_available + 1
        )
        target.tables_available = target.tables_available - 1

        new_reference = self._next_id(st, "reservations", "reservation_seq", "res_")
        replacement = Reservation(
            reservation_reference=new_reference,
            request_reference=reservation.request_reference,
            dinner_case_reference=reservation.dinner_case_reference,
            slot_reference=target.slot_reference,
            service_date=target.service_date,
            seating_time=target.seating_time,
            party_size=reservation.party_size,
            space_code=target.space_code,
            space_name=target.space_name,
            turn_minutes=space.turn_minutes,
            seating_ends_at=self._seating_end(target.seating_time, space.turn_minutes),
            arrival_time=reservation.arrival_time,
            contact_name=reservation.contact_name,
            note=reservation.note,
            status="confirmed",
            issued_at=st.current_time,
            supersedes_reservation_reference=reservation.reservation_reference,
        )
        st.reservations[new_reference] = replacement
        reservation.status = "superseded"
        reservation.superseded_by_reservation_reference = new_reference
        request = st.requests.get(reservation.request_reference)
        if request is not None:
            request.reservation_reference = new_reference
        detail: Dict[str, Union[str, int, List[str]]] = {
            "previous_reservation_reference": reservation.reservation_reference,
            "reservation_reference": new_reference,
            "released_slot_reference": released.slot_reference,
            "target_slot_reference": target.slot_reference,
            "party_size": reservation.party_size,
            "seating_time": target.seating_time,
            "space_code": target.space_code,
        }
        self._append_event(
            st, "reservation", reservation.reservation_reference, "reservation_rescheduled", detail
        )
        self._append_event(
            st, "reservation", new_reference, "reservation_rescheduled", detail
        )
        self.config = self._commit(st)
        return {
            "reservation": self._reservation_dict(st.reservations[new_reference]),
            "previous_reservation": {
                "reservation_reference": reservation.reservation_reference,
                "status": st.reservations[reservation.reservation_reference].status,
                "superseded_by_reservation_reference": new_reference,
            },
            "released_slot": self._slot_summary(st.slots[released.slot_reference]),
            "consumed_slot": self._slot_summary(st.slots[target.slot_reference]),
        }

    @tool
    def cancel_reservation(
        self,
        reservation_reference: str,
        cancellation_reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Cancel a confirmed reservation and return its table to the seating.

        The reservation becomes cancelled with a decision stamp and the local
        reason, the held slot gains back one table (capped at its total, even if
        the slot is withdrawn), and both records stay readable. Cancelling a
        superseded or already cancelled reservation is refused; there is no fee,
        deposit, refund or voucher consequence here.

        Args:
            reservation_reference: Confirmed reservation to cancel, e.g.
                "res_0001".
            cancellation_reason_code: Local reason: guest_cancelled |
                venue_cancelled | space_withdrawn | host_corrected.
            note: Optional host note, e.g. "room needed for a private event".

        Returns:
            Dict with `reservation` (reservation_reference, request_reference,
            dinner_case_reference, slot_reference, service_date, seating_time,
            party_size, space_code, status, issued_at, cancelled_at,
            cancellation_reason_code, note, supersession links) and `slot`
            (slot_reference, tables_total, tables_available, status).
        """
        error = self._require_str(reservation_reference, "reservation_reference")
        if error:
            return error
        error = self._require_str(cancellation_reason_code, "cancellation_reason_code")
        if error:
            return error
        if cancellation_reason_code not in CANCELLATION_REASONS:
            return self._error(
                "invalid_cancellation_reason",
                "cancellation_reason_code must be one of guest_cancelled, "
                "venue_cancelled, space_withdrawn, host_corrected.",
                "cancellation_reason_code",
            )
        if note is not None and not isinstance(note, str):
            return self._error("invalid_note", "note must be a string.", "note")

        st = self.config.model_copy(deep=True)
        reservation = st.reservations.get(reservation_reference)
        if reservation is None:
            return self._error(
                "reservation_not_found",
                "No reservation with reference {0}.".format(reservation_reference),
                "reservation_reference",
            )
        if reservation.status == "cancelled":
            return self._error(
                "reservation_already_cancelled",
                "Reservation {0} is already cancelled.".format(reservation_reference),
                "reservation_reference",
            )
        if reservation.status == "superseded":
            return self._error(
                "reservation_not_confirmed",
                "Reservation {0} is superseded; cancel its live replacement "
                "{1}.".format(
                    reservation_reference,
                    reservation.superseded_by_reservation_reference,
                ),
                "reservation_reference",
            )
        slot = st.slots.get(reservation.slot_reference)
        if slot is None:
            return self._error(
                "slot_not_found",
                "Reservation {0} holds unknown slot {1}.".format(
                    reservation_reference, reservation.slot_reference
                ),
                "reservation_reference",
            )
        slot.tables_available = min(slot.tables_total, slot.tables_available + 1)
        reservation.status = "cancelled"
        reservation.cancelled_at = st.current_time
        reservation.cancellation_reason_code = cancellation_reason_code
        if note is not None:
            reservation.note = note
        detail: Dict[str, Union[str, int, List[str]]] = {
            "cancellation_reason_code": cancellation_reason_code,
            "slot_reference": slot.slot_reference,
            "tables_available": slot.tables_available,
        }
        if note is not None:
            detail["note"] = note
        self._append_event(
            st,
            "reservation",
            reservation.reservation_reference,
            "reservation_cancelled",
            detail,
        )
        self.config = self._commit(st)
        return {
            "reservation": self._reservation_dict(
                st.reservations[reservation.reservation_reference]
            ),
            "slot": self._slot_summary(st.slots[slot.slot_reference]),
        }

    @tool
    def correct_reservation_details(
        self,
        reservation_reference: str,
        dinner_case_reference: Optional[str] = None,
        arrival_time: Optional[str] = None,
        contact_name: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Correct a confirmed reservation's non-seating details.

        Only the dinner-case reference, arrival time, contact and note are
        amendable: headcount, seating time and seating area are fixed at acceptance
        and change only through reschedule_reservation (time or area) or
        cancel_reservation plus a new request (headcount). The reservation
        reference, seats and slot are unchanged; a reservation_details_corrected
        event names the changed fields. Cancelled and superseded reservations are
        refused.

        Args:
            reservation_reference: Confirmed reservation to amend, e.g. "res_0001".
            dinner_case_reference: Corrected opaque dinner-case reference when the
                coordinator mis-keyed it.
            arrival_time: Corrected local 24-hour arrival time, e.g. "18:45".
            contact_name: Corrected contact name.
            note: Corrected host note; free text, never interpreted as dietary or
                price information.

        Returns:
            Dict with `reservation` (the full corrected reservation record) and
            `changed_fields`, the names of the fields actually replaced.
        """
        error = self._require_str(reservation_reference, "reservation_reference")
        if error:
            return error
        supplied = {
            "dinner_case_reference": dinner_case_reference,
            "arrival_time": arrival_time,
            "contact_name": contact_name,
            "note": note,
        }
        if all(value is None for value in supplied.values()):
            return self._error(
                "no_changes",
                "Supply at least one of dinner_case_reference, arrival_time, "
                "contact_name or note.",
                "reservation_reference",
            )
        for field in ("dinner_case_reference", "contact_name", "note"):
            value = supplied[field]
            if value is not None and not isinstance(value, str):
                return self._error(
                    "invalid_" + field, "{0} must be a string.".format(field), field
                )
        if arrival_time is not None and not self._valid_time(arrival_time):
            return self._error(
                "invalid_arrival_time",
                "arrival_time must be a local 24-hour time 'HH:MM'.",
                "arrival_time",
            )

        st = self.config.model_copy(deep=True)
        reservation = st.reservations.get(reservation_reference)
        if reservation is None:
            return self._error(
                "reservation_not_found",
                "No reservation with reference {0}.".format(reservation_reference),
                "reservation_reference",
            )
        if reservation.status != "confirmed":
            return self._error(
                "reservation_not_confirmed",
                "Reservation {0} is {1}; only a confirmed reservation can be "
                "corrected.".format(reservation_reference, reservation.status),
                "reservation_reference",
            )

        changed: List[str] = []
        for field, value in supplied.items():
            if value is None:
                continue
            if getattr(reservation, field) != value:
                setattr(reservation, field, value)
                changed.append(field)
        if not changed:
            return self._error(
                "no_changes",
                "Every supplied value already matches reservation {0}.".format(
                    reservation_reference
                ),
                "reservation_reference",
            )
        detail: Dict[str, Union[str, int, List[str]]] = {"changed_fields": changed}
        for field in changed:
            detail[field] = getattr(reservation, field)
        self._append_event(
            st,
            "reservation",
            reservation.reservation_reference,
            "reservation_details_corrected",
            detail,
        )
        self.config = self._commit(st)
        return {
            "reservation": self._reservation_dict(
                st.reservations[reservation.reservation_reference]
            ),
            "changed_fields": changed,
        }

    @tool
    def list_reservation_events(
        self,
        request_reference: Optional[str] = None,
        reservation_reference: Optional[str] = None,
    ) -> dict:
        """Read the append-only audit trail for one request or reservation.

        Exactly one of the two identifiers must be supplied; events are returned in
        append order and are never edited or deleted. A reschedule chain is visible
        from the reservation side because the rescheduled event is recorded against
        both the old and the new reference.

        Args:
            request_reference: Request whose events to read, e.g. "req_0001".
            reservation_reference: Reservation whose events to read, e.g.
                "res_0001".

        Returns:
            Dict with `events` (event_reference, subject_type, subject_reference,
            event_type, occurred_at, detail) and `count`.
        """
        if (request_reference is None) == (reservation_reference is None):
            return self._error(
                "invalid_subject",
                "Supply exactly one of request_reference or reservation_reference.",
                "request_reference",
            )
        if request_reference is not None:
            error = self._require_str(request_reference, "request_reference")
            if error:
                return error
            if request_reference not in self.config.requests:
                return self._error(
                    "request_not_found",
                    "No reservation request with reference {0}.".format(
                        request_reference
                    ),
                    "request_reference",
                )
            subject_type = "request"
            subject_reference = request_reference
        else:
            error = self._require_str(reservation_reference, "reservation_reference")
            if error:
                return error
            if reservation_reference not in self.config.reservations:
                return self._error(
                    "reservation_not_found",
                    "No reservation with reference {0}.".format(
                        reservation_reference
                    ),
                    "reservation_reference",
                )
            subject_type = "reservation"
            subject_reference = reservation_reference

        rows = [
            event
            for event in self.config.events.values()
            if event.subject_type == subject_type
            and event.subject_reference == subject_reference
        ]
        rows.sort(key=lambda item: item.event_reference)
        return {"events": [self._event_dict(event) for event in rows], "count": len(rows)}


DATABASE_SCHEMA = [
    SeatingSpace,
    AvailabilitySlot,
    ReservationRequest,
    Reservation,
    ReservationEvent,
    TableBookState,
]

TOOL_CLASS = TableBook
