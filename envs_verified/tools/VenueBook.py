"""VenueBook: the Kettler Hall venue coordinator's room-and-seat reservation desk.

It confirms auditorium seat blocks and meeting-room holds against a SpeakerDesk visit
reference, issues the citable room booking reference with versioned changes and release,
mirrors the published session, headcount and catering records, and answers a booking
workup with coded findings.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - depends on the host tz database
    from zoneinfo import ZoneInfo

    _LOCAL_TZ = ZoneInfo("America/Indiana/Indianapolis")
except Exception:  # pragma: no cover
    _LOCAL_TZ = None

TIME_ZONE = "America/Indiana/Indianapolis"
FORUM_CODE = "WPF-2026"
DEFAULT_TIME = "2026-07-20T14:00:00+00:00"

_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})$")

CHANGE_REASON_CODES = [
    "ROOM_CHANGE", "TIME_CHANGE", "QUANTITY_CHANGE", "SPEAKER_REQUIREMENT_CHANGE",
    "SESSION_RESCHEDULED", "CORRECTION", "LINE_ADDED", "LINE_RELEASED",
]
RELEASE_REASON_CODES = [
    "VISIT_WITHDRAWN", "SESSION_CANCELLED", "DUPLICATE_BOOKING",
    "ENTERED_IN_ERROR", "VENUE_UNAVAILABLE", "FORUM_CANCELLED",
]
VOID_REASON_CODES = ["CORRECTION", "DUPLICATE_RECORD", "WRONG_REFERENCE", "WRONG_BOOKING"]
FINDING_CODES = [
    "SESSION_ROOM_MISMATCH", "SESSION_TIME_OUTSIDE_HOLD", "SESSION_RECORD_MISSING",
    "HEADCOUNT_OVER_PLACES", "HEADCOUNT_MISSING", "CATERING_ADDRESS_MISMATCH",
    "CATERING_TIME_OUTSIDE_HOLD", "CATERING_COUNT_MISMATCH", "CATERING_ORDER_MISSING",
    "BOOKING_RELEASED",
]
REFUSAL_CODES = [
    "UNKNOWN_ROOM", "ROOM_NOT_RESERVABLE", "ROOM_KIND_MISMATCH", "INVALID_WINDOW",
    "PAST_WINDOW", "INVALID_QUANTITY", "CAPACITY_EXCEEDED", "ROOM_CONFLICT",
    "HOLD_NOT_PROVISIONAL", "UNKNOWN_HOLD", "VISIT_REFERENCE_REQUIRED",
    "VISIT_REFERENCE_MISMATCH", "ACCESSIBILITY_UNMET", "DELIVERY_ADDRESS_MISSING",
    "STALE_VERSION", "UNKNOWN_BOOKING", "UNKNOWN_LINE", "BOOKING_RELEASED",
    "NOTHING_TO_CHANGE", "UNKNOWN_MIRROR", "ORDER_TERMINAL", "INVALID_CODE",
    "INVALID_PARTICIPANTS",
]


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_str(value) -> bool:
    return isinstance(value, str)


def _eastern_offset(naive: datetime) -> int:
    """US Eastern offset for a naive local instant (EDT -4 / EST -5)."""
    year = naive.year
    march_first = datetime(year, 3, 1)
    first_sunday_march = 1 + (6 - march_first.weekday()) % 7
    dst_start = datetime(year, 3, first_sunday_march + 7, 2, 0)
    nov_first = datetime(year, 11, 1)
    first_sunday_nov = 1 + (6 - nov_first.weekday()) % 7
    dst_end = datetime(year, 11, first_sunday_nov, 2, 0)
    return -4 if dst_start <= naive < dst_end else -5


def _local_to_utc(day: date, hour: int, minute: int) -> datetime:
    naive = datetime(day.year, day.month, day.day, hour, minute)
    if _LOCAL_TZ is not None:
        return naive.replace(tzinfo=_LOCAL_TZ).astimezone(timezone.utc)
    offset = _eastern_offset(naive)
    return naive.replace(tzinfo=timezone.utc) - timedelta(hours=offset)


def _fmt_utc(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_instant(value: str) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def _parse_date(value: str) -> Optional[date]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    match = _DATE_RE.match(text)
    if not match:
        return None
    try:
        day = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None
    return day if day.isoformat() == text else None


def _parse_time(value: str) -> Optional[Tuple[int, int]]:
    if not isinstance(value, str):
        return None
    match = _TIME_RE.match(value.strip())
    if not match:
        return None
    hour, minute = int(match.group(1)), int(match.group(2))
    if hour > 23 or minute > 59:
        return None
    return hour, minute


def _fmt_time(pair: Tuple[int, int]) -> str:
    return f"{pair[0]:02d}:{pair[1]:02d}"


def _overlaps(a_start, a_end, b_start, b_end) -> bool:
    return a_start < b_end and b_start < a_end


def _peak_quantity(intervals) -> int:
    """Highest summed quantity held at any instant, half-open (an end frees its seats first)."""
    events = []
    for start, end, quantity in intervals:
        events.append((start, 1, quantity))
        events.append((end, 0, quantity))
    events.sort(key=lambda item: (item[0], item[1]))
    running = 0
    peak = 0
    for _, kind, quantity in events:
        if kind == 1:
            running += quantity
            peak = max(peak, running)
        else:
            running -= quantity
    return peak


RoomKind = Literal["AUDITORIUM", "MEETING_ROOM"]
HoldKind = Literal["SEAT_BLOCK", "ROOM_HOLD"]
HoldStatus = Literal["PROVISIONAL", "CONSUMED", "RELEASED"]
MeetingKind = Literal["KEYNOTE", "ROUNDTABLE", "BRIEFING"]
BookingStatus = Literal["CONFIRMED", "RELEASED"]
AccessibilityCode = Literal["NONE", "STEP_FREE", "WHEELCHAIR_SPACE", "SIGN_INTERPRETER"]
DietaryCode = Literal["NONE", "VEGETARIAN", "VEGAN", "GLUTEN_FREE", "NUT_FREE"]
ParticipantRole = Literal["SPEAKER", "PANELIST", "INVITEE", "STAFF", "PRESS"]
MirrorStatus = Literal["CURRENT", "SUPERSEDED", "VOIDED"]
OrderStatus = Literal["CONFIRMED", "DECLINED", "REVISED", "CANCELLED"]
ChangeType = Literal[
    "CONFIRMATION", "ROOM_CHANGE", "TIME_CHANGE", "QUANTITY_CHANGE", "CORRECTION",
    "SPEAKER_REQUIREMENT_CHANGE", "SESSION_RESCHEDULED", "LINE_ADDED",
    "LINE_RELEASED", "RELEASE",
]


class DeliveryAddress(BaseModel):
    """Structured Kettler Hall delivery address; `formatted` is the string a caterer matches."""

    building: str = ""
    room_label: str = ""
    street: str = ""
    city: str = ""
    region: str = ""
    postal_code: str = ""
    delivery_instructions: str = ""
    formatted: str = Field(description="Single-line address the caterer's stated address is compared against.")


class Room(BaseModel):
    """Static Kettler Hall room inventory."""

    room_code: str
    name: str
    room_kind: RoomKind
    capacity: int = Field(ge=1)
    step_free: bool
    wheelchair_spaces: int = Field(ge=0)
    interpreter_equipment: bool
    delivery_address: DeliveryAddress
    reservable: bool = True
    active: bool = True


class Hold(BaseModel):
    """Provisional seat-block or meeting-room reservation request."""

    hold_reference: str
    hold_kind: HoldKind
    room_code: str
    room_name: str
    local_date: str
    start_local_time: str
    end_local_time: str
    time_zone: str = TIME_ZONE
    start_at_utc: str
    end_at_utc: str
    quantity: int = Field(ge=1)
    meeting_kind: MeetingKind
    visit_reference: Optional[str] = None
    status: HoldStatus = "PROVISIONAL"
    last_reason_code: Optional[str] = None
    created_at: str
    updated_at: str


class BookingLine(BaseModel):
    """One reserved space inside an immutable booking version."""

    line_number: int
    line_kind: HoldKind
    room_code: str
    room_name: str
    local_date: str
    start_local_time: str
    end_local_time: str
    start_at_utc: str
    end_at_utc: str
    quantity: int
    meeting_kind: MeetingKind
    delivery_address: Optional[DeliveryAddress] = None
    step_free: bool
    wheelchair_spaces: int


class BookingVersion(BaseModel):
    """Immutable numbered snapshot of a booking's whole line set."""

    version_id: str
    booking_reference: str
    version_number: int
    change_type: ChangeType
    reason_code: Optional[str] = None
    supersedes_version_number: Optional[int] = None
    change_note: Optional[str] = None
    recorded_at: str
    lines: List[BookingLine] = Field(default_factory=list)


class Booking(BaseModel):
    """The citable room booking reference."""

    booking_reference: str
    visit_reference: str
    visit_version_number: int
    accessibility_code: AccessibilityCode
    booking_status: BookingStatus = "CONFIRMED"
    current_version_number: int
    created_at: str
    released_at: Optional[str] = None
    release_reason_code: Optional[str] = None


class Participant(BaseModel):
    """One GuestList participant row."""

    participant_reference: str
    role: ParticipantRole
    dietary_code: DietaryCode
    accessibility_code: AccessibilityCode
    display_name: Optional[str] = None


class DietaryLine(BaseModel):
    """One dietary line of a caterer's order."""

    dietary_code: DietaryCode
    count: int = Field(ge=0)


class SessionRecordMirror(BaseModel):
    """This desk's read-only copy of a SessionBoard published session."""

    mirror_id: str
    booking_reference: str
    session_reference: str
    schedule_version_number: int
    meeting_kind: MeetingKind
    local_date: str
    start_local_time: str
    end_local_time: str
    room_code: str
    room_name: str
    visit_reference: str
    title: str
    speaker_name: Optional[str] = None
    status: MirrorStatus = "CURRENT"
    superseded_by: Optional[str] = None
    recorded_at: str
    void_reason_code: Optional[str] = None
    voided_at: Optional[str] = None


class HeadcountMirror(BaseModel):
    """Copy of a GuestList headcount confirmation with its participant list."""

    mirror_id: str
    booking_reference: str
    meeting_kind: MeetingKind
    session_reference: str
    headcount_confirmation_reference: str
    confirmed_count: int = Field(ge=1)
    as_of_local: str
    participants: List[Participant] = Field(default_factory=list)
    status: MirrorStatus = "CURRENT"
    superseded_by: Optional[str] = None
    recorded_at: str
    void_reason_code: Optional[str] = None
    voided_at: Optional[str] = None


class CateringOrderMirror(BaseModel):
    """Copy of a CateringDesk order standing for the booking."""

    mirror_id: str
    booking_reference: str
    meeting_kind: MeetingKind
    catering_order_reference: str
    order_status: OrderStatus
    service_local_date: str
    service_local_time: str
    delivery_room_code: str
    delivery_address: str
    lunch_count: int = Field(ge=0)
    dietary_lines: List[DietaryLine] = Field(default_factory=list)
    status: MirrorStatus = "CURRENT"
    superseded_by: Optional[str] = None
    recorded_at: str
    void_reason_code: Optional[str] = None
    voided_at: Optional[str] = None


class BookingEvent(BaseModel):
    """Append-only audit row for every hold, booking, room and mirror write."""

    event_id: str
    event_type: str
    subject_reference: str
    reason_code: Optional[str] = None
    note: Optional[str] = None
    recorded_at: str


def _addr(label: str, formatted: str) -> DeliveryAddress:
    return DeliveryAddress(
        building="Kettler Hall",
        room_label=label,
        street="2000 N. Kettler Way",
        city="Bloomington",
        region="IN",
        postal_code="47405",
        delivery_instructions="Use the north service entrance; report to the venue desk.",
        formatted=formatted,
    )


def _default_rooms() -> Dict[str, Room]:
    specs = [
        ("AUD", "Kettler Auditorium", "AUDITORIUM", 240, True, 6, True, "Auditorium"),
        ("R214", "Room 214", "MEETING_ROOM", 24, True, 2, True, "Room 214"),
        ("R212", "Room 212", "MEETING_ROOM", 12, True, 1, True, "Room 212"),
        ("R216", "Room 216", "MEETING_ROOM", 16, True, 1, True, "Room 216"),
        ("R220", "Room 220", "MEETING_ROOM", 30, True, 2, True, "Room 220"),
        ("R301", "Room 301", "MEETING_ROOM", 30, False, 0, False, "Room 301"),
    ]
    rooms: Dict[str, Room] = {}
    for code, name, kind, capacity, step_free, chairs, equipment, label in specs:
        formatted = f"Kettler Hall, {label}, 2000 N. Kettler Way, Bloomington, IN 47405"
        rooms[code] = Room(
            room_code=code,
            name=name,
            room_kind=kind,
            capacity=capacity,
            step_free=step_free,
            wheelchair_spaces=chairs,
            interpreter_equipment=equipment,
            delivery_address=_addr(label, formatted),
        )
    return rooms


def _default_holds() -> Dict[str, Hold]:
    return {
        "HLD-2026-0001": Hold(
            hold_reference="HLD-2026-0001",
            hold_kind="SEAT_BLOCK",
            room_code="AUD",
            room_name="Kettler Auditorium",
            local_date="2026-08-07",
            start_local_time="09:00",
            end_local_time="10:00",
            start_at_utc="2026-08-07T13:00:00Z",
            end_at_utc="2026-08-07T14:00:00Z",
            quantity=40,
            meeting_kind="KEYNOTE",
            created_at=DEFAULT_TIME,
            updated_at=DEFAULT_TIME,
        ),
        "HLD-2026-0002": Hold(
            hold_reference="HLD-2026-0002",
            hold_kind="ROOM_HOLD",
            room_code="R214",
            room_name="Room 214",
            local_date="2026-08-07",
            start_local_time="12:00",
            end_local_time="14:00",
            start_at_utc="2026-08-07T16:00:00Z",
            end_at_utc="2026-08-07T18:00:00Z",
            quantity=20,
            meeting_kind="ROUNDTABLE",
            created_at=DEFAULT_TIME,
            updated_at=DEFAULT_TIME,
        ),
    }


class VenueBookState(BaseModel):
    """Complete VenueBook state."""

    current_time: str = DEFAULT_TIME
    time_zone: str = TIME_ZONE
    rooms: Dict[str, Room] = Field(default_factory=_default_rooms)
    holds: Dict[str, Hold] = Field(default_factory=_default_holds)
    bookings: Dict[str, Booking] = Field(default_factory=dict)
    booking_versions: Dict[str, BookingVersion] = Field(default_factory=dict)
    session_mirrors: Dict[str, SessionRecordMirror] = Field(default_factory=dict)
    headcount_mirrors: Dict[str, HeadcountMirror] = Field(default_factory=dict)
    catering_mirrors: Dict[str, CateringOrderMirror] = Field(default_factory=dict)
    booking_events: Dict[str, BookingEvent] = Field(default_factory=dict)
    hold_seq: int = 2
    booking_seq: int = 0
    session_mirror_seq: int = 0
    headcount_mirror_seq: int = 0
    catering_mirror_seq: int = 0
    event_seq: int = 0


AUTHORING_POLICY = {
    "seed": [
        "/rooms", "/holds", "/bookings", "/booking_versions",
        "/session_mirrors", "/headcount_mirrors", "/catering_mirrors",
    ],
    "advance": [
        "/session_mirrors", "/headcount_mirrors", "/catering_mirrors",
    ],
    "protected": [
        "/booking_events",
        "/rooms/*/room_code",
        "/holds/*/hold_reference",
        "/bookings/*/booking_reference",
        "/booking_versions/*/version_id",
        "/booking_versions/*/lines",
        "/session_mirrors/*/mirror_id",
        "/headcount_mirrors/*/mirror_id",
        "/catering_mirrors/*/mirror_id",
    ],
    "collections": {
        "/rooms": {"key": "room_code"},
        "/holds": {"key": "hold_reference", "counter": "/hold_seq", "counter_prefix": "HLD-2026-"},
        "/bookings": {"key": "booking_reference", "counter": "/booking_seq", "counter_prefix": "VBK-2026-"},
        "/booking_versions": {"key": "version_id"},
        "/session_mirrors": {"key": "mirror_id", "counter": "/session_mirror_seq", "counter_prefix": "SM-"},
        "/headcount_mirrors": {"key": "mirror_id", "counter": "/headcount_mirror_seq", "counter_prefix": "HM-"},
        "/catering_mirrors": {"key": "mirror_id", "counter": "/catering_mirror_seq", "counter_prefix": "CM-"},
        "/booking_events": {"key": "event_id", "counter": "/event_seq", "counter_prefix": "EVT-"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed and Advance edits of the VenueBook state."""
    rooms = after.get("rooms") or {}
    holds = after.get("holds") or {}
    bookings = after.get("bookings") or {}
    versions = after.get("booking_versions") or {}

    for key, hold in holds.items():
        if hold.get("hold_reference") != key:
            raise ValueError(
                f"Hold row {key}: hold_reference {hold.get('hold_reference')!r} must equal the row key; "
                f"store the hold under its hold_reference."
            )
        if hold.get("room_code") not in rooms:
            raise ValueError(
                f"Hold {key}: room_code {hold.get('room_code')!r} is not a Kettler Hall room; "
                f"use one of {sorted(rooms)}."
            )

    by_booking: Dict[str, List[dict]] = {}
    for key, version in versions.items():
        ref = version.get("booking_reference")
        if ref not in bookings:
            raise ValueError(
                f"Booking version {key}: booking_reference {ref!r} is not an existing booking; "
                f"record the booking first or use one of {sorted(bookings)}."
            )
        expected = f"{ref}-V{version.get('version_number')}"
        if key != expected:
            raise ValueError(
                f"Booking version {key}: version rows must be keyed {expected!r} for booking {ref} "
                f"version {version.get('version_number')}."
            )
        by_booking.setdefault(ref, []).append(version)

    for key, booking in bookings.items():
        if booking.get("booking_reference") != key:
            raise ValueError(
                f"Booking row {key}: booking_reference must equal the row key."
            )
        if not str(booking.get("visit_reference") or "").strip():
            raise ValueError(
                f"Booking {key}: visit_reference must name the SpeakerDesk visit reference the "
                f"room booking was confirmed against, e.g. VIS-2026-0042."
            )
        rows = by_booking.get(key, [])
        if not rows:
            raise ValueError(
                f"Booking {key}: needs version 1 (change_type CONFIRMATION) at "
                f"/booking_versions/{key}-V1."
            )
        numbers = sorted(int(row.get("version_number")) for row in rows)
        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError(
                f"Booking {key}: versions must be numbered 1..{len(numbers)} without gaps; found {numbers}."
            )
        if int(booking.get("current_version_number")) != max(numbers):
            raise ValueError(
                f"Booking {key}: current_version_number {booking.get('current_version_number')} must equal "
                f"the highest recorded version {max(numbers)}."
            )

    for collection, label in (
        ("session_mirrors", "session"), ("headcount_mirrors", "headcount"),
        ("catering_mirrors", "catering"),
    ):
        for key, row in (after.get(collection) or {}).items():
            if row.get("mirror_id") != key:
                raise ValueError(f"{label} mirror row {key}: mirror_id must equal the row key.")
            if row.get("booking_reference") not in bookings:
                raise ValueError(
                    f"{label} mirror {key}: booking_reference {row.get('booking_reference')!r} is not an "
                    f"existing booking; record it against one of {sorted(bookings)}."
                )

    for key, row in (after.get("headcount_mirrors") or {}).items():
        for index, participant in enumerate(row.get("participants") or [], start=1):
            if not str(participant.get("participant_reference") or "").strip():
                raise ValueError(
                    f"headcount mirror {key}: participant row {index} needs a participant_reference; "
                    f"every GuestList participant row must stay citable."
                )

    if mode == "advance":
        for key, version in (before.get("booking_versions") or {}).items():
            if (after.get("booking_versions") or {}).get(key) != version:
                raise ValueError(
                    f"Booking version {key}: recorded version history is immutable; append a new "
                    f"version instead of editing or removing {key}."
                )
        for key, booking in (before.get("bookings") or {}).items():
            current = (after.get("bookings") or {}).get(key)
            if booking.get("booking_status") == "RELEASED" and (
                current is None or current.get("booking_status") != "RELEASED"
            ):
                raise ValueError(
                    f"Booking {key}: a RELEASED booking is terminal and stays readable; it cannot be "
                    f"reopened or removed."
                )
        for key, hold in (before.get("holds") or {}).items():
            current = (after.get("holds") or {}).get(key)
            if current is None:
                raise ValueError(
                    f"Hold {key}: holds stay readable after release; do not remove the row."
                )
            if hold.get("status") != "PROVISIONAL" and current.get("status") != hold.get("status"):
                raise ValueError(
                    f"Hold {key}: a {hold.get('status')} hold is terminal; only PROVISIONAL holds move "
                    f"to CONSUMED or RELEASED."
                )


class VenueBook:
    """Kettler Hall venue coordinator's room-and-seat reservation desk."""

    def __init__(self, config: dict):
        self.config = VenueBookState(**config)

    # ------------------------------------------------------------------ helpers
    def _now_dt(self) -> datetime:
        return _parse_instant(self.config.current_time) or datetime(2026, 7, 20, 14, 0, tzinfo=timezone.utc)

    def _local_now(self) -> datetime:
        moment = self._now_dt()
        if _LOCAL_TZ is not None:
            return moment.astimezone(_LOCAL_TZ)
        naive = moment.astimezone(timezone.utc).replace(tzinfo=None)
        return naive + timedelta(hours=_eastern_offset(naive))

    def _current_version(self, booking_reference: str) -> Optional[BookingVersion]:
        booking = self.config.bookings.get(booking_reference)
        if booking is None:
            return None
        for version in self.config.booking_versions.values():
            if (
                version.booking_reference == booking_reference
                and version.version_number == booking.current_version_number
            ):
                return version
        return None

    def _current_lines(self, booking_reference: str) -> List[BookingLine]:
        version = self._current_version(booking_reference)
        return list(version.lines) if version else []

    def _live_reservations(self, exclude_holds=(), exclude_booking: Optional[str] = None) -> List[dict]:
        excluded = set(exclude_holds)
        live: List[dict] = []
        for reference, hold in self.config.holds.items():
            if hold.status != "PROVISIONAL" or reference in excluded:
                continue
            room = self.config.rooms.get(hold.room_code)
            live.append({
                "room_code": hold.room_code,
                "room_kind": room.room_kind if room else "MEETING_ROOM",
                "start": _parse_instant(hold.start_at_utc),
                "end": _parse_instant(hold.end_at_utc),
                "quantity": hold.quantity,
                "source": "HOLD",
                "reference": hold.hold_reference,
                "status": hold.status,
                "start_local_time": hold.start_local_time,
                "end_local_time": hold.end_local_time,
            })
        for reference, booking in self.config.bookings.items():
            if booking.booking_status != "CONFIRMED":
                continue
            if exclude_booking is not None and reference == exclude_booking:
                continue
            for line in self._current_lines(reference):
                live.append({
                    "room_code": line.room_code,
                    "room_kind": "AUDITORIUM" if line.line_kind == "SEAT_BLOCK" else "MEETING_ROOM",
                    "start": _parse_instant(line.start_at_utc),
                    "end": _parse_instant(line.end_at_utc),
                    "quantity": line.quantity,
                    "source": "BOOKING",
                    "reference": reference,
                    "status": "CONFIRMED",
                    "start_local_time": line.start_local_time,
                    "end_local_time": line.end_local_time,
                })
        return live

    def _conflict_error(
        self, room: Room, start_dt, end_dt, quantity: int,
        exclude_holds=(), exclude_booking: Optional[str] = None, siblings=(),
        field: str = "room_code",
    ) -> Optional[dict]:
        live = self._live_reservations(exclude_holds=exclude_holds, exclude_booking=exclude_booking)
        same_room = [
            row for row in live
            if row["room_code"] == room.room_code and row["start"] is not None and row["end"] is not None
        ]
        if room.room_kind == "MEETING_ROOM":
            for row in same_room:
                if _overlaps(start_dt, end_dt, row["start"], row["end"]):
                    return _err(
                        "ROOM_CONFLICT",
                        f"{room.name} is exclusive and already holds {row['source']} {row['reference']} "
                        f"from {row['start_local_time']} to {row['end_local_time']}; choose another room or window.",
                        field,
                    )
            for sibling_start, sibling_end, _quantity, label in siblings:
                if _overlaps(start_dt, end_dt, sibling_start, sibling_end):
                    return _err(
                        "ROOM_CONFLICT",
                        f"{room.name} is exclusive and would be reserved twice by {label} in the same window.",
                        field,
                    )
            return None
        intervals = [(start_dt, end_dt, quantity)]
        for row in same_room:
            intervals.append((row["start"], row["end"], row["quantity"]))
        for sibling_start, sibling_end, sibling_quantity, _label in siblings:
            intervals.append((sibling_start, sibling_end, sibling_quantity))
        peak = _peak_quantity(intervals)
        if peak > room.capacity:
            return _err(
                "CAPACITY_EXCEEDED",
                f"{room.name} seats {room.capacity}; overlapping reservations would need {peak} seats.",
                field,
            )
        return None

    def _accessibility_error(self, room: Room, code: str, field: str = "hold_references") -> Optional[dict]:
        if code == "NONE":
            return None
        if code in ("STEP_FREE", "WHEELCHAIR_SPACE"):
            if not room.step_free:
                return _err(
                    "ACCESSIBILITY_UNMET",
                    f"{room.name} is not step-free and cannot host a {code} booking; choose a step-free room.",
                    field,
                )
            if code == "WHEELCHAIR_SPACE" and room.wheelchair_spaces < 1:
                return _err(
                    "ACCESSIBILITY_UNMET",
                    f"{room.name} has no wheelchair space and cannot host a WHEELCHAIR_SPACE booking.",
                    field,
                )
            return None
        if code == "SIGN_INTERPRETER":
            if not room.interpreter_equipment:
                return _err(
                    "ACCESSIBILITY_UNMET",
                    f"{room.name} has no interpreter equipment and cannot host a SIGN_INTERPRETER booking.",
                    field,
                )
            return None
        return _err("INVALID_CODE", f"{code!r} is not an accessibility code.", field)

    def _validate_lines(
        self, lines: List[BookingLine], accessibility_code: str,
        exclude_holds=(), exclude_booking: Optional[str] = None, field: str = "hold_references",
    ) -> Optional[dict]:
        now = self._now_dt()
        for line in lines:
            room = self.config.rooms.get(line.room_code)
            if room is None:
                return _err("UNKNOWN_ROOM", f"Room {line.room_code} is not a Kettler Hall room.", field)
            if not room.active or not room.reservable:
                return _err(
                    "ROOM_NOT_RESERVABLE",
                    f"{room.name} is not open for reservations; choose an active reservable room.",
                    field,
                )
            expected_kind = "SEAT_BLOCK" if room.room_kind == "AUDITORIUM" else "ROOM_HOLD"
            if line.line_kind != expected_kind:
                return _err(
                    "ROOM_KIND_MISMATCH",
                    f"{room.name} is a {room.room_kind}; a {line.line_kind} line cannot target it.",
                    field,
                )
            if line.quantity < 1:
                return _err("INVALID_QUANTITY", "quantity must be at least 1.", field)
            if line.quantity > room.capacity:
                return _err(
                    "CAPACITY_EXCEEDED",
                    f"{room.name} holds {room.capacity}; line {line.line_number} asks for {line.quantity}.",
                    field,
                )
            access = self._accessibility_error(room, accessibility_code, field)
            if access:
                return access
            end_at = _parse_instant(line.end_at_utc)
            start_at = _parse_instant(line.start_at_utc)
            if start_at is None or end_at is None or end_at <= start_at:
                return _err(
                    "INVALID_WINDOW",
                    f"Line {line.line_number} has an invalid stored window; correct the hold first.",
                    field,
                )
            if end_at <= now:
                return _err(
                    "PAST_WINDOW",
                    f"Line {line.line_number} ends at {line.end_at_utc}, which is not after the current "
                    f"time {self.config.current_time}.",
                    field,
                )
            if room.room_kind == "MEETING_ROOM" and (
                line.delivery_address is None or not line.delivery_address.formatted.strip()
            ):
                return _err(
                    "DELIVERY_ADDRESS_MISSING",
                    f"{room.name} has no formatted delivery address; correct the room inventory first.",
                    field,
                )
        for line in lines:
            room = self.config.rooms[line.room_code]
            siblings = []
            for other in lines:
                if other.line_number == line.line_number or other.room_code != line.room_code:
                    continue
                other_start = _parse_instant(other.start_at_utc)
                other_end = _parse_instant(other.end_at_utc)
                if other_start is None or other_end is None:
                    return _err(
                        "INVALID_WINDOW",
                        f"Line {other.line_number} has an invalid stored window; correct the hold first.",
                        field,
                    )
                siblings.append((
                    other_start, other_end, other.quantity, f"line {other.line_number}",
                ))
            conflict = self._conflict_error(
                room, _parse_instant(line.start_at_utc), _parse_instant(line.end_at_utc),
                line.quantity, exclude_holds=exclude_holds, exclude_booking=exclude_booking,
                siblings=siblings, field=field,
            )
            if conflict:
                return conflict
        return None

    def _log_event(self, event_type: str, subject_reference: str,
                   reason_code: Optional[str] = None, note: Optional[str] = None) -> None:
        event_id, sequence = self._peek_id("event_seq", "EVT-", self.config.booking_events)
        self.config.event_seq = sequence
        self.config.booking_events[event_id] = BookingEvent(
            event_id=event_id,
            event_type=event_type,
            subject_reference=subject_reference,
            reason_code=reason_code,
            note=note,
            recorded_at=self.config.current_time,
        )

    def _peek_id(self, counter_name: str, prefix: str, taken) -> Tuple[str, int]:
        sequence = int(getattr(self.config, counter_name))
        while True:
            sequence += 1
            candidate = f"{prefix}{sequence:04d}"
            if candidate not in taken:
                return candidate, sequence

    # -------------------------------------------------------------------- tools
    @tool
    def get_reference_data(self) -> dict:
        """Returns the forum context, time zone, current instant, reservation rules and every closed code set.

        Call this before creating a hold, booking or mirror so no status, reason code, room kind or
        finding code is guessed. It reads state and changes nothing.

        Returns:
            The forum block (Watershed Practice Forum, Kettler Hall, 6-7 August 2026), the time zone,
            the current instant, the half-open interval and capacity rules, and all code sets.
        """
        return {
            "forum": {
                "forum_code": FORUM_CODE,
                "name": "Watershed Practice Forum",
                "venue": "Kettler Hall",
                "city": "Bloomington",
                "region": "IN",
                "start_date": "2026-08-06",
                "end_date": "2026-08-07",
            },
            "time_zone": TIME_ZONE,
            "utc_offset_note": "UTC-4 during 20 July and the forum (Eastern Daylight Time).",
            "current_time": self.config.current_time,
            "interval_rule": "Windows are half-open [start_local_time, end_local_time) on one local_date.",
            "capacity_rule": (
                "MEETING_ROOM is exclusive; overlapping AUDITORIUM seat blocks are allowed only while "
                "their summed quantities stay within capacity."
            ),
            "code_sets": {
                "room_kind": ["AUDITORIUM", "MEETING_ROOM"],
                "hold_kind": ["SEAT_BLOCK", "ROOM_HOLD"],
                "hold_status": ["PROVISIONAL", "CONSUMED", "RELEASED"],
                "booking_status": ["CONFIRMED", "RELEASED"],
                "change_type": [
                    "CONFIRMATION", "ROOM_CHANGE", "TIME_CHANGE", "QUANTITY_CHANGE",
                    "CORRECTION", "SPEAKER_REQUIREMENT_CHANGE", "SESSION_RESCHEDULED",
                    "LINE_ADDED", "LINE_RELEASED", "RELEASE",
                ],
                "change_reason_code": list(CHANGE_REASON_CODES),
                "release_reason_code": list(RELEASE_REASON_CODES),
                "void_reason_code": list(VOID_REASON_CODES),
                "finding_code": list(FINDING_CODES),
                "refusal_code": list(REFUSAL_CODES),
                "meeting_kind": ["KEYNOTE", "ROUNDTABLE", "BRIEFING"],
                "dietary_code": ["NONE", "VEGETARIAN", "VEGAN", "GLUTEN_FREE", "NUT_FREE"],
                "accessibility_code": [
                    "NONE", "STEP_FREE", "WHEELCHAIR_SPACE", "SIGN_INTERPRETER",
                ],
                "participant_role": ["SPEAKER", "PANELIST", "INVITEE", "STAFF", "PRESS"],
            },
        }

    @tool
    def list_rooms(
        self,
        room_kind: Optional[str] = None,
        min_capacity: Optional[int] = None,
        step_free: Optional[bool] = None,
        include_inactive: Optional[bool] = None,
    ) -> dict:
        """Lists Kettler Hall rooms with capacity, accessibility attributes and delivery address.

        Filters combine with AND; inactive rooms are hidden unless include_inactive is true. Use the
        returned room_code for holds, and read the delivery address here before it is snapshotted.

        Args:
            room_kind: AUDITORIUM or MEETING_ROOM; omit for both.
            min_capacity: Only rooms seating or placing at least this many.
            step_free: true returns only step-free rooms; false only rooms that are not step-free.
            include_inactive: Include rooms with active=false; default false.

        Returns:
            {rooms: [...], count} ordered by room_code, each room with its full record and address;
            an empty array when nothing matches.
        """
        if room_kind is not None:
            if not _is_str(room_kind) or room_kind not in ("AUDITORIUM", "MEETING_ROOM"):
                return _err("INVALID_CODE", "room_kind must be AUDITORIUM or MEETING_ROOM.", "room_kind")
        if min_capacity is not None:
            if not _is_int(min_capacity) or min_capacity < 0:
                return _err("INVALID_QUANTITY", "min_capacity must be a whole number of 0 or more.", "min_capacity")
        if step_free is not None and not isinstance(step_free, bool):
            return _err("INVALID_CODE", "step_free must be true or false.", "step_free")
        if include_inactive is not None and not isinstance(include_inactive, bool):
            return _err("INVALID_CODE", "include_inactive must be true or false.", "include_inactive")
        rows = []
        for code in sorted(self.config.rooms):
            room = self.config.rooms[code]
            if not include_inactive and not room.active:
                continue
            if room_kind is not None and room.room_kind != room_kind:
                continue
            if min_capacity is not None and room.capacity < min_capacity:
                continue
            if step_free is not None and room.step_free is not step_free:
                continue
            rows.append(self._room_out(room))
        return {"rooms": rows, "count": len(rows)}

    @tool
    def check_room_availability(
        self,
        local_date: str,
        start_local_time: str,
        end_local_time: str,
        room_codes: Optional[List[str]] = None,
        booking_reference: Optional[str] = None,
    ) -> dict:
        """Tests a local window against live holds and confirmed booking lines without reserving anything.

        A named booking_reference has its own current lines ignored, so planning a revision is not
        reported as a conflict with itself. Meeting rooms are exclusive; for auditoriums the
        remaining seats are capacity minus the overlapping quantities.

        Args:
            local_date: Local date, YYYY-MM-DD, e.g. 2026-08-07.
            start_local_time: Local start HH:MM (24-hour).
            end_local_time: Local end HH:MM, exclusive, later than the start.
            room_codes: Room codes to test; omit to test every active reservable room.
            booking_reference: A booking whose own current lines should be ignored.

        Returns:
            {local_date, start_local_time, end_local_time, time_zone, rooms: [...]} where each room
            carries available, remaining_seats and the blocking_reservations named by reference.
        """
        day = _parse_date(local_date)
        if day is None:
            return _err("INVALID_WINDOW", "local_date must be a real calendar date in YYYY-MM-DD form.", "local_date")
        start_pair = _parse_time(start_local_time)
        if start_pair is None:
            return _err("INVALID_WINDOW", "start_local_time must be HH:MM in 24-hour form.", "start_local_time")
        end_pair = _parse_time(end_local_time)
        if end_pair is None:
            return _err("INVALID_WINDOW", "end_local_time must be HH:MM in 24-hour form.", "end_local_time")
        if end_pair <= start_pair:
            return _err(
                "INVALID_WINDOW",
                "end_local_time must be later than start_local_time on the same local date.",
                "end_local_time",
            )
        local_now = self._local_now()
        if day < local_now.date():
            return _err(
                "PAST_WINDOW",
                f"{day.isoformat()} is before the current local date {local_now.date().isoformat()}.",
                "local_date",
            )
        if booking_reference is not None:
            if not _is_str(booking_reference) or booking_reference not in self.config.bookings:
                return _err(
                    "UNKNOWN_BOOKING",
                    f"No booking with reference {booking_reference!r} exists.",
                    "booking_reference",
                )
        if room_codes is None:
            targets = sorted(
                code for code, room in self.config.rooms.items() if room.active and room.reservable
            )
        else:
            if not isinstance(room_codes, list):
                return _err("UNKNOWN_ROOM", "room_codes must be an array of room codes.", "room_codes")
            targets = []
            for code in room_codes:
                if not _is_str(code) or code not in self.config.rooms:
                    return _err("UNKNOWN_ROOM", f"{code!r} is not a Kettler Hall room.", "room_codes")
                if code not in targets:
                    targets.append(code)
        start_dt = _local_to_utc(day, start_pair[0], start_pair[1])
        end_dt = _local_to_utc(day, end_pair[0], end_pair[1])
        live = self._live_reservations(exclude_booking=booking_reference)
        rows = []
        for code in targets:
            room = self.config.rooms[code]
            blocking = []
            intervals = []
            for row in live:
                if row["room_code"] != code:
                    continue
                if not _overlaps(start_dt, end_dt, row["start"], row["end"]):
                    continue
                blocking.append({
                    "source": row["source"],
                    "reference": row["reference"],
                    "start_local_time": row["start_local_time"],
                    "end_local_time": row["end_local_time"],
                    "quantity": row["quantity"],
                    "status": row["status"],
                })
                intervals.append((row["start"], row["end"], row["quantity"]))
            if room.room_kind == "MEETING_ROOM":
                remaining = room.capacity if not blocking else 0
                available = not blocking
            else:
                peak = _peak_quantity(intervals) if intervals else 0
                remaining = max(room.capacity - peak, 0)
                available = remaining > 0
            rows.append({
                "room_code": room.room_code,
                "room_name": room.name,
                "room_kind": room.room_kind,
                "capacity": room.capacity,
                "available": available,
                "remaining_seats": remaining,
                "blocking_reservations": blocking,
            })
        return {
            "local_date": day.isoformat(),
            "start_local_time": _fmt_time(start_pair),
            "end_local_time": _fmt_time(end_pair),
            "time_zone": TIME_ZONE,
            "rooms": rows,
        }

    @tool
    def list_holds(
        self,
        status: Optional[str] = None,
        room_code: Optional[str] = None,
        hold_kind: Optional[str] = None,
    ) -> dict:
        """Lists provisional, consumed and released holds so the coordinator can pick one to confirm.

        Filters combine with AND. The opening seat block HLD-2026-0001 (auditorium, 40 seats) and room
        hold HLD-2026-0002 (Room 214, 20 places) both start PROVISIONAL with no visit reference.

        Args:
            status: PROVISIONAL, CONSUMED or RELEASED.
            room_code: Restrict to holds targeting this room.
            hold_kind: SEAT_BLOCK or ROOM_HOLD.

        Returns:
            {holds: [...], count} ordered by creation time then hold_reference, each hold in full;
            an empty array when nothing matches.
        """
        if status is not None:
            if not _is_str(status) or status not in ("PROVISIONAL", "CONSUMED", "RELEASED"):
                return _err("INVALID_CODE", "status must be PROVISIONAL, CONSUMED or RELEASED.", "status")
        if hold_kind is not None:
            if not _is_str(hold_kind) or hold_kind not in ("SEAT_BLOCK", "ROOM_HOLD"):
                return _err("INVALID_CODE", "hold_kind must be SEAT_BLOCK or ROOM_HOLD.", "hold_kind")
        if room_code is not None and (not _is_str(room_code) or room_code not in self.config.rooms):
            return _err("UNKNOWN_ROOM", f"{room_code!r} is not a Kettler Hall room.", "room_code")
        rows = []
        for hold in self.config.holds.values():
            if status is not None and hold.status != status:
                continue
            if room_code is not None and hold.room_code != room_code:
                continue
            if hold_kind is not None and hold.hold_kind != hold_kind:
                continue
            rows.append(hold)
        rows.sort(key=lambda hold: (hold.created_at, hold.hold_reference))
        return {"holds": [self._hold_out(hold) for hold in rows], "count": len(rows)}

    def _hold_window_error(self, day: date, start_pair, end_pair) -> Optional[dict]:
        if end_pair <= start_pair:
            return _err(
                "INVALID_WINDOW",
                "end_local_time must be later than start_local_time on the same local date.",
                "end_local_time",
            )
        end_dt = _local_to_utc(day, end_pair[0], end_pair[1])
        if end_dt <= self._now_dt():
            return _err(
                "PAST_WINDOW",
                f"The window ends {day.isoformat()} {_fmt_time(end_pair)} local, which is not after the "
                f"current time {self.config.current_time}.",
                "local_date",
            )
        return None

    def _hold_target_error(
        self, hold_kind: str, room: Room, start_dt, end_dt, quantity: int,
        exclude_holds=(), field: str = "room_code",
    ) -> Optional[dict]:
        if not room.active:
            return _err("ROOM_NOT_RESERVABLE", f"{room.name} is out of service for new reservations.", field)
        if not room.reservable:
            return _err("ROOM_NOT_RESERVABLE", f"{room.name} is not reservable; choose another room.", field)
        expected = "SEAT_BLOCK" if room.room_kind == "AUDITORIUM" else "ROOM_HOLD"
        if hold_kind != expected:
            return _err(
                "ROOM_KIND_MISMATCH",
                f"{room.name} is a {room.room_kind}; use {expected} for it.",
                field,
            )
        if quantity < 1:
            return _err("INVALID_QUANTITY", "quantity must be at least 1.", "quantity")
        if quantity > room.capacity:
            return _err(
                "CAPACITY_EXCEEDED",
                f"{room.name} holds {room.capacity}; the request asks for {quantity}.",
                "quantity",
            )
        return self._conflict_error(
            room, start_dt, end_dt, quantity, exclude_holds=exclude_holds, field=field,
        )

    @tool
    def create_hold(
        self,
        hold_kind: str,
        room_code: str,
        local_date: str,
        start_local_time: str,
        end_local_time: str,
        quantity: int,
        meeting_kind: str,
        visit_reference: Optional[str] = None,
    ) -> dict:
        """Creates a provisional auditorium seat block or meeting-room hold for later confirmation.

        Refuses an unknown or non-reservable room, a kind/room mismatch, an impossible or already
        finished window, a quantity outside capacity, and any overlap with a live hold or confirmed
        booking line (meeting rooms are exclusive; auditorium seat blocks may share within capacity).
        A supplied visit_reference is stored as given and is not validated here.

        Args:
            hold_kind: SEAT_BLOCK for an auditorium or ROOM_HOLD for a meeting room.
            room_code: Target room from list_rooms, e.g. AUD or R220.
            local_date: Local date YYYY-MM-DD, e.g. 2026-08-07.
            start_local_time: Local start HH:MM, 24-hour, half-open interval start.
            end_local_time: Local end HH:MM, exclusive, later than the start.
            quantity: Seats for a SEAT_BLOCK or allotted places for a ROOM_HOLD; 1 or more.
            meeting_kind: KEYNOTE, ROUNDTABLE or BRIEFING.
            visit_reference: The SpeakerDesk visit reference if already issued; omit when not held yet.

        Returns:
            The created hold with hold_reference (HLD-2026-NNNN), UTC instants, status PROVISIONAL and
            last_reason_code null; cite the reference in update_hold, release_hold or confirm_booking.
        """
        if not _is_str(hold_kind) or hold_kind not in ("SEAT_BLOCK", "ROOM_HOLD"):
            return _err("INVALID_CODE", "hold_kind must be SEAT_BLOCK or ROOM_HOLD.", "hold_kind")
        if not _is_str(room_code) or room_code not in self.config.rooms:
            return _err("UNKNOWN_ROOM", f"{room_code!r} is not a Kettler Hall room.", "room_code")
        day = _parse_date(local_date)
        if day is None:
            return _err("INVALID_WINDOW", "local_date must be a real calendar date in YYYY-MM-DD form.", "local_date")
        start_pair = _parse_time(start_local_time)
        if start_pair is None:
            return _err("INVALID_WINDOW", "start_local_time must be HH:MM in 24-hour form.", "start_local_time")
        end_pair = _parse_time(end_local_time)
        if end_pair is None:
            return _err("INVALID_WINDOW", "end_local_time must be HH:MM in 24-hour form.", "end_local_time")
        if not _is_int(quantity):
            return _err("INVALID_QUANTITY", "quantity must be a whole number.", "quantity")
        if not _is_str(meeting_kind) or meeting_kind not in ("KEYNOTE", "ROUNDTABLE", "BRIEFING"):
            return _err("INVALID_CODE", "meeting_kind must be KEYNOTE, ROUNDTABLE or BRIEFING.", "meeting_kind")
        if visit_reference is not None and not _is_str(visit_reference):
            return _err("VISIT_REFERENCE_MISMATCH", "visit_reference must be a string or null.", "visit_reference")
        window_error = self._hold_window_error(day, start_pair, end_pair)
        if window_error:
            return window_error
        room = self.config.rooms[room_code]
        start_dt = _local_to_utc(day, start_pair[0], start_pair[1])
        end_dt = _local_to_utc(day, end_pair[0], end_pair[1])
        target_error = self._hold_target_error(hold_kind, room, start_dt, end_dt, quantity)
        if target_error:
            return target_error

        reference, sequence = self._peek_id("hold_seq", "HLD-2026-", self.config.holds)
        hold = Hold(
            hold_reference=reference,
            hold_kind=hold_kind,
            room_code=room.room_code,
            room_name=room.name,
            local_date=day.isoformat(),
            start_local_time=_fmt_time(start_pair),
            end_local_time=_fmt_time(end_pair),
            start_at_utc=_fmt_utc(start_dt),
            end_at_utc=_fmt_utc(end_dt),
            quantity=quantity,
            meeting_kind=meeting_kind,
            visit_reference=visit_reference,
            status="PROVISIONAL",
            created_at=self.config.current_time,
            updated_at=self.config.current_time,
        )
        self.config.holds[reference] = hold
        self.config.hold_seq = sequence
        self._log_event("HOLD_CREATED", reference, note=f"{hold_kind} in {room.room_code}")
        return self._hold_out(hold)

    @tool
    def update_hold(
        self,
        hold_reference: str,
        reason_code: str,
        room_code: Optional[str] = None,
        local_date: Optional[str] = None,
        start_local_time: Optional[str] = None,
        end_local_time: Optional[str] = None,
        quantity: Optional[int] = None,
        meeting_kind: Optional[str] = None,
        visit_reference: Optional[str] = None,
    ) -> dict:
        """Corrects a PROVISIONAL hold in place, re-running every creation check before it is saved.

        Use this for a mistyped room, date, window, quantity, kind or visit link so the error never
        reaches a room booking reference. A CONSUMED or RELEASED hold refuses and must instead be
        changed through revise_booking.

        Args:
            hold_reference: Hold to correct, from list_holds or create_hold.
            reason_code: ROOM_CHANGE, TIME_CHANGE, QUANTITY_CHANGE, SPEAKER_REQUIREMENT_CHANGE,
                SESSION_RESCHEDULED, CORRECTION, LINE_ADDED or LINE_RELEASED.
            room_code: Replacement room; omit to keep the current room.
            local_date: Replacement local date YYYY-MM-DD; omit to keep the current date.
            start_local_time: Replacement local start HH:MM; omit to keep the current start.
            end_local_time: Replacement local end HH:MM; omit to keep the current end.
            quantity: Replacement seats or places; omit to keep the current quantity.
            meeting_kind: Replacement KEYNOTE, ROUNDTABLE or BRIEFING; omit to keep the current kind.
            visit_reference: Visit reference to link or replace; omit to keep the current link.

        Returns:
            The updated hold with its new window, room, quantity, last_reason_code and updated_at;
            created_at and status PROVISIONAL are unchanged.
        """
        if not _is_str(hold_reference) or hold_reference not in self.config.holds:
            return _err("UNKNOWN_HOLD", f"No hold with reference {hold_reference!r} exists.", "hold_reference")
        if not _is_str(reason_code) or reason_code not in CHANGE_REASON_CODES:
            return _err("INVALID_CODE", "reason_code is not a change reason code.", "reason_code")
        hold = self.config.holds[hold_reference]
        if hold.status != "PROVISIONAL":
            return _err(
                "HOLD_NOT_PROVISIONAL",
                f"Hold {hold_reference} is {hold.status}; revise the booking instead.",
                "hold_reference",
            )
        supplied = [
            room_code, local_date, start_local_time, end_local_time,
            quantity, meeting_kind, visit_reference,
        ]
        if all(value is None for value in supplied):
            return _err("NOTHING_TO_CHANGE", "Supply at least one field to change on the hold.", "hold_reference")
        new_room_code = hold.room_code
        if room_code is not None:
            if not _is_str(room_code) or room_code not in self.config.rooms:
                return _err("UNKNOWN_ROOM", f"{room_code!r} is not a Kettler Hall room.", "room_code")
            new_room_code = room_code
        day = _parse_date(hold.local_date)
        if local_date is not None:
            day = _parse_date(local_date)
            if day is None:
                return _err("INVALID_WINDOW", "local_date must be a real calendar date in YYYY-MM-DD form.", "local_date")
        start_pair = _parse_time(hold.start_local_time)
        if start_local_time is not None:
            start_pair = _parse_time(start_local_time)
            if start_pair is None:
                return _err("INVALID_WINDOW", "start_local_time must be HH:MM in 24-hour form.", "start_local_time")
        end_pair = _parse_time(hold.end_local_time)
        if end_local_time is not None:
            end_pair = _parse_time(end_local_time)
            if end_pair is None:
                return _err("INVALID_WINDOW", "end_local_time must be HH:MM in 24-hour form.", "end_local_time")
        new_quantity = hold.quantity
        if quantity is not None:
            if not _is_int(quantity):
                return _err("INVALID_QUANTITY", "quantity must be a whole number.", "quantity")
            new_quantity = quantity
        new_kind = hold.meeting_kind
        if meeting_kind is not None:
            if not _is_str(meeting_kind) or meeting_kind not in ("KEYNOTE", "ROUNDTABLE", "BRIEFING"):
                return _err("INVALID_CODE", "meeting_kind must be KEYNOTE, ROUNDTABLE or BRIEFING.", "meeting_kind")
            new_kind = meeting_kind
        new_visit = hold.visit_reference
        if visit_reference is not None:
            if not _is_str(visit_reference):
                return _err("VISIT_REFERENCE_MISMATCH", "visit_reference must be a string.", "visit_reference")
            new_visit = visit_reference
        window_error = self._hold_window_error(day, start_pair, end_pair)
        if window_error:
            return window_error
        room = self.config.rooms[new_room_code]
        start_dt = _local_to_utc(day, start_pair[0], start_pair[1])
        end_dt = _local_to_utc(day, end_pair[0], end_pair[1])
        target_error = self._hold_target_error(
            hold.hold_kind, room, start_dt, end_dt, new_quantity, exclude_holds=(hold_reference,),
        )
        if target_error:
            return target_error

        hold.room_code = room.room_code
        hold.room_name = room.name
        hold.local_date = day.isoformat()
        hold.start_local_time = _fmt_time(start_pair)
        hold.end_local_time = _fmt_time(end_pair)
        hold.start_at_utc = _fmt_utc(start_dt)
        hold.end_at_utc = _fmt_utc(end_dt)
        hold.quantity = new_quantity
        hold.meeting_kind = new_kind
        hold.visit_reference = new_visit
        hold.last_reason_code = reason_code
        hold.updated_at = self.config.current_time
        self._log_event("HOLD_UPDATED", hold_reference, reason_code=reason_code)
        return self._hold_out(hold)

    @tool
    def release_hold(self, hold_reference: str, reason_code: str) -> dict:
        """Abandons a PROVISIONAL hold so its seats or places stop blocking the room.

        The hold becomes RELEASED and can never be edited, released or confirmed again; it stays
        readable through list_holds. A CONSUMED hold is refused here - release the booking instead.

        Args:
            hold_reference: The provisional hold to abandon, from list_holds or create_hold.
            reason_code: VISIT_WITHDRAWN, SESSION_CANCELLED, DUPLICATE_BOOKING, ENTERED_IN_ERROR,
                VENUE_UNAVAILABLE or FORUM_CANCELLED.

        Returns:
            The released hold with status RELEASED and last_reason_code set; its window and quantity
            stay as recorded.
        """
        if not _is_str(hold_reference) or hold_reference not in self.config.holds:
            return _err("UNKNOWN_HOLD", f"No hold with reference {hold_reference!r} exists.", "hold_reference")
        if not _is_str(reason_code) or reason_code not in RELEASE_REASON_CODES:
            return _err("INVALID_CODE", "reason_code is not a release reason code.", "reason_code")
        hold = self.config.holds[hold_reference]
        if hold.status != "PROVISIONAL":
            message = (
                f"Hold {hold_reference} is {hold.status}; release the booking instead."
                if hold.status == "CONSUMED"
                else f"Hold {hold_reference} is already RELEASED."
            )
            return _err("HOLD_NOT_PROVISIONAL", message, "hold_reference")
        hold.status = "RELEASED"
        hold.last_reason_code = reason_code
        hold.updated_at = self.config.current_time
        self._log_event("HOLD_RELEASED", hold_reference, reason_code=reason_code)
        return self._hold_out(hold)

    @tool
    def confirm_booking(
        self,
        hold_references: List[str],
        visit_reference: str,
        visit_version_number: int,
        accessibility_code: str,
    ) -> dict:
        """Consumes provisional holds into a room booking reference with immutable version 1.

        Every cited hold must be PROVISIONAL and agree with the visit reference. Accessibility is
        tested against the supplied code on every room, quantities against capacity, overlaps
        against other live reservations, and each meeting-room line must resolve a formatted
        delivery address. Room attributes and addresses are snapshotted onto the lines.

        Args:
            hold_references: Provisional hold references to consume, e.g. ["HLD-2026-0001",
                "HLD-2026-0002"]; their order sets line_number.
            visit_reference: The SpeakerDesk visit reference the schedule will also cite.
            visit_version_number: The visit version the coordinator read, recorded for traceability.
            accessibility_code: NONE, STEP_FREE, WHEELCHAIR_SPACE or SIGN_INTERPRETER from that visit
                version; STEP_FREE and WHEELCHAIR_SPACE need a step-free room.

        Returns:
            The CONFIRMED booking with booking_reference (VBK-2026-NNNN), current_version_number 1 and
            the version 1 lines; a refusal leaves every cited hold PROVISIONAL and mints no reference.
        """
        if not isinstance(hold_references, list) or not hold_references:
            return _err("UNKNOWN_HOLD", "hold_references must be a non-empty array of hold references.", "hold_references")
        if not _is_str(visit_reference) or not visit_reference.strip():
            return _err(
                "VISIT_REFERENCE_REQUIRED",
                "visit_reference is required: cite the SpeakerDesk visit reference issued for this visit.",
                "visit_reference",
            )
        if not _is_int(visit_version_number) or visit_version_number < 1:
            return _err("INVALID_QUANTITY", "visit_version_number must be a whole number of 1 or more.", "visit_version_number")
        if not _is_str(accessibility_code) or accessibility_code not in (
            "NONE", "STEP_FREE", "WHEELCHAIR_SPACE", "SIGN_INTERPRETER",
        ):
            return _err("INVALID_CODE", "accessibility_code is not an accessibility code.", "accessibility_code")
        ordered: List[str] = []
        for reference in hold_references:
            if not _is_str(reference):
                return _err("UNKNOWN_HOLD", "hold_references must contain hold reference strings.", "hold_references")
            if reference not in self.config.holds:
                return _err("UNKNOWN_HOLD", f"No hold with reference {reference!r} exists.", "hold_references")
            if reference in ordered:
                return _err("UNKNOWN_HOLD", f"Hold {reference} is cited twice; cite each hold once.", "hold_references")
            ordered.append(reference)
        for reference in ordered:
            hold = self.config.holds[reference]
            if hold.status != "PROVISIONAL":
                return _err(
                    "HOLD_NOT_PROVISIONAL",
                    f"Hold {reference} is {hold.status}; only PROVISIONAL holds can be confirmed.",
                    "hold_references",
                )
            if hold.visit_reference is not None and hold.visit_reference != visit_reference:
                return _err(
                    "VISIT_REFERENCE_MISMATCH",
                    f"Hold {reference} is linked to visit {hold.visit_reference!r}, not {visit_reference!r}; "
                    f"correct the hold first.",
                    "visit_reference",
                )
        lines: List[BookingLine] = []
        for index, reference in enumerate(ordered, start=1):
            hold = self.config.holds[reference]
            room = self.config.rooms.get(hold.room_code)
            if room is None:
                return _err("UNKNOWN_ROOM", f"Hold {reference} targets unknown room {hold.room_code!r}.", "hold_references")
            lines.append(BookingLine(
                line_number=index,
                line_kind=hold.hold_kind,
                room_code=room.room_code,
                room_name=room.name,
                local_date=hold.local_date,
                start_local_time=hold.start_local_time,
                end_local_time=hold.end_local_time,
                start_at_utc=hold.start_at_utc,
                end_at_utc=hold.end_at_utc,
                quantity=hold.quantity,
                meeting_kind=hold.meeting_kind,
                delivery_address=(
                    room.delivery_address.model_copy(deep=True)
                    if room.room_kind == "MEETING_ROOM" else None
                ),
                step_free=room.step_free,
                wheelchair_spaces=room.wheelchair_spaces,
            ))
        problem = self._validate_lines(
            lines, accessibility_code, exclude_holds=tuple(ordered), field="hold_references",
        )
        if problem:
            return problem

        reference, sequence = self._peek_id("booking_seq", "VBK-2026-", self.config.bookings)
        booking = Booking(
            booking_reference=reference,
            visit_reference=visit_reference,
            visit_version_number=visit_version_number,
            accessibility_code=accessibility_code,
            booking_status="CONFIRMED",
            current_version_number=1,
            created_at=self.config.current_time,
        )
        version = BookingVersion(
            version_id=f"{reference}-V1",
            booking_reference=reference,
            version_number=1,
            change_type="CONFIRMATION",
            reason_code=None,
            supersedes_version_number=None,
            change_note=None,
            recorded_at=self.config.current_time,
            lines=lines,
        )
        self.config.bookings[reference] = booking
        self.config.booking_versions[version.version_id] = version
        self.config.booking_seq = sequence
        for hold_reference in ordered:
            hold = self.config.holds[hold_reference]
            hold.status = "CONSUMED"
            hold.updated_at = self.config.current_time
        self._log_event(
            "BOOKING_CONFIRMED", reference, note=f"visit {visit_reference}, holds {', '.join(ordered)}",
        )
        payload = self._booking_out(booking)
        payload["version"] = self._version_out(version)
        return payload

    @tool
    def list_bookings(
        self,
        booking_status: Optional[str] = None,
        visit_reference: Optional[str] = None,
    ) -> dict:
        """Lists room booking summaries so the coordinator can find the reference the schedule pins.

        Filters combine with AND. Each summary carries the current version number, which is the
        expected_version_number to pass to revise_booking.

        Args:
            booking_status: CONFIRMED or RELEASED.
            visit_reference: Restrict to bookings confirmed against this SpeakerDesk visit reference.

        Returns:
            {bookings: [...], count} ordered by created_at descending, each with booking_reference,
            visit_reference, booking_status, current_version_number, created_at, meeting_kinds and
            room_codes; an empty array when nothing matches.
        """
        if booking_status is not None:
            if not _is_str(booking_status) or booking_status not in ("CONFIRMED", "RELEASED"):
                return _err("INVALID_CODE", "booking_status must be CONFIRMED or RELEASED.", "booking_status")
        if visit_reference is not None and not _is_str(visit_reference):
            return _err("INVALID_CODE", "visit_reference must be a string.", "visit_reference")
        rows = []
        for booking in self.config.bookings.values():
            if booking_status is not None and booking.booking_status != booking_status:
                continue
            if visit_reference is not None and booking.visit_reference != visit_reference:
                continue
            lines = self._current_lines(booking.booking_reference)
            meeting_kinds: List[str] = []
            room_codes: List[str] = []
            for line in lines:
                if line.meeting_kind not in meeting_kinds:
                    meeting_kinds.append(line.meeting_kind)
                if line.room_code not in room_codes:
                    room_codes.append(line.room_code)
            rows.append({
                "booking_reference": booking.booking_reference,
                "visit_reference": booking.visit_reference,
                "booking_status": booking.booking_status,
                "current_version_number": booking.current_version_number,
                "created_at": booking.created_at,
                "meeting_kinds": meeting_kinds,
                "room_codes": room_codes,
            })
        rows.sort(key=lambda row: (row["created_at"], row["booking_reference"]), reverse=True)
        return {"bookings": rows, "count": len(rows)}

    @tool
    def get_booking(self, booking_reference: str) -> dict:
        """Reads one room booking with its full immutable version history, newest version first.

        A RELEASED booking and every version stay readable, so the coordinator can see what was
        confirmed and each later change.

        Args:
            booking_reference: The room booking reference, e.g. VBK-2026-0001.

        Returns:
            The booking record plus versions in descending version_number, each with change_type,
            reason_code, supersedes_version_number and its snapshotted lines.
        """
        if not _is_str(booking_reference) or booking_reference not in self.config.bookings:
            return _err("UNKNOWN_BOOKING", f"No booking with reference {booking_reference!r} exists.", "booking_reference")
        booking = self.config.bookings[booking_reference]
        versions = [
            version for version in self.config.booking_versions.values()
            if version.booking_reference == booking_reference
        ]
        versions.sort(key=lambda version: version.version_number, reverse=True)
        payload = self._booking_out(booking)
        payload["versions"] = [self._version_out(version) for version in versions]
        return payload

    def _build_line(
        self, line_number: int, room: Room, day: date, start_pair, end_pair,
        quantity: int, meeting_kind: str,
    ) -> BookingLine:
        return BookingLine(
            line_number=line_number,
            line_kind="SEAT_BLOCK" if room.room_kind == "AUDITORIUM" else "ROOM_HOLD",
            room_code=room.room_code,
            room_name=room.name,
            local_date=day.isoformat(),
            start_local_time=_fmt_time(start_pair),
            end_local_time=_fmt_time(end_pair),
            start_at_utc=_fmt_utc(_local_to_utc(day, start_pair[0], start_pair[1])),
            end_at_utc=_fmt_utc(_local_to_utc(day, end_pair[0], end_pair[1])),
            quantity=quantity,
            meeting_kind=meeting_kind,
            delivery_address=(
                room.delivery_address.model_copy(deep=True)
                if room.room_kind == "MEETING_ROOM" else None
            ),
            step_free=room.step_free,
            wheelchair_spaces=room.wheelchair_spaces,
        )

    @tool
    def revise_booking(
        self,
        booking_reference: str,
        expected_version_number: int,
        reason_code: str,
        line_changes: Optional[List[Dict[str, Union[str, int]]]] = None,
        accessibility_code: Optional[str] = None,
        visit_version_number: Optional[int] = None,
        change_type: Optional[str] = None,
    ) -> dict:
        """Appends an immutable new version to a CONFIRMED booking, leaving the reference valid.

        Unchanged lines carry forward exactly; changed lines are re-snapshotted from current room
        inventory, so a room change also changes that line's delivery address. The whole resulting
        line set is re-validated for accessibility, capacity, conflicts and delivery addresses.
        Mirrored session, headcount and catering rows are never edited here.

        Args:
            booking_reference: The booking to revise, e.g. VBK-2026-0001.
            expected_version_number: The current_version_number last read; a mismatch refuses as
                STALE_VERSION.
            reason_code: ROOM_CHANGE, TIME_CHANGE, QUANTITY_CHANGE, SPEAKER_REQUIREMENT_CHANGE,
                SESSION_RESCHEDULED, CORRECTION, LINE_ADDED or LINE_RELEASED.
            line_changes: Change objects, each {action: UPDATE|ADD|RELEASE, line_number (for UPDATE and
                RELEASE), and for UPDATE/ADD any of room_code, local_date YYYY-MM-DD,
                start_local_time HH:MM, end_local_time HH:MM, quantity, meeting_kind}. ADD requires
                room_code, local_date, start_local_time, end_local_time, quantity and meeting_kind.
            accessibility_code: Replacement code re-read from the visit (NONE, STEP_FREE,
                WHEELCHAIR_SPACE, SIGN_INTERPRETER); omit to keep the confirmed code.
            visit_version_number: The visit version the replacement code came from; stored with it.
            change_type: Version label; omit to derive it from the changes made.

        Returns:
            The booking with its new current_version_number and the appended version, whose lines are
            the complete resulting set; a refusal appends nothing.
        """
        if not _is_str(booking_reference) or booking_reference not in self.config.bookings:
            return _err("UNKNOWN_BOOKING", f"No booking with reference {booking_reference!r} exists.", "booking_reference")
        booking = self.config.bookings[booking_reference]
        if booking.booking_status != "CONFIRMED":
            return _err(
                "BOOKING_RELEASED",
                f"Booking {booking_reference} is RELEASED; a replacement requires new holds and a new confirmation.",
                "booking_reference",
            )
        if not _is_int(expected_version_number):
            return _err("STALE_VERSION", "expected_version_number must be a whole number.", "expected_version_number")
        if expected_version_number != booking.current_version_number:
            return _err(
                "STALE_VERSION",
                f"expected_version_number {expected_version_number} is not the current version "
                f"{booking.current_version_number} of {booking_reference}.",
                "expected_version_number",
            )
        if not _is_str(reason_code) or reason_code not in CHANGE_REASON_CODES:
            return _err("INVALID_CODE", "reason_code is not a change reason code.", "reason_code")
        if change_type is not None and (
            not _is_str(change_type)
            or change_type not in (
                "ROOM_CHANGE", "TIME_CHANGE", "QUANTITY_CHANGE", "CORRECTION",
                "SPEAKER_REQUIREMENT_CHANGE", "SESSION_RESCHEDULED", "LINE_ADDED", "LINE_RELEASED",
            )
        ):
            return _err("INVALID_CODE", "change_type is not a revision change type.", "change_type")
        if accessibility_code is not None and (
            not _is_str(accessibility_code)
            or accessibility_code not in ("NONE", "STEP_FREE", "WHEELCHAIR_SPACE", "SIGN_INTERPRETER")
        ):
            return _err("INVALID_CODE", "accessibility_code is not an accessibility code.", "accessibility_code")
        if visit_version_number is not None and (
            not _is_int(visit_version_number) or visit_version_number < 1
        ):
            return _err("INVALID_QUANTITY", "visit_version_number must be a whole number of 1 or more.", "visit_version_number")
        if line_changes is not None and not isinstance(line_changes, list):
            return _err("INVALID_CODE", "line_changes must be an array of change objects.", "line_changes")
        if not line_changes and accessibility_code is None:
            return _err("NOTHING_TO_CHANGE", "Supply line_changes or a replacement accessibility_code.", "line_changes")

        current = self._current_lines(booking_reference)
        working: Dict[int, BookingLine] = {line.line_number: line.model_copy(deep=True) for line in current}
        next_number = max(working) if working else 0
        touched_rooms = False
        touched_time = False
        touched_quantity = False
        touched_add = False
        touched_release = False
        for index, change in enumerate(line_changes or [], start=1):
            if not isinstance(change, dict):
                return _err("INVALID_CODE", f"line_changes entry {index} must be an object.", "line_changes")
            action = change.get("action")
            if not _is_str(action) or action not in ("UPDATE", "ADD", "RELEASE"):
                return _err("INVALID_CODE", f"line_changes entry {index} needs action UPDATE, ADD or RELEASE.", "line_changes")
            line_number = change.get("line_number")
            if action in ("UPDATE", "RELEASE"):
                if not _is_int(line_number) or line_number not in working:
                    return _err(
                        "UNKNOWN_LINE",
                        f"Line {line_number!r} is not in the current version of {booking_reference}; "
                        f"current lines are {sorted(working)}.",
                        "line_changes",
                    )
            if action == "RELEASE":
                working.pop(line_number)
                touched_release = True
                continue
            if action == "ADD":
                next_number += 1
                line_number = next_number
                base = None
            else:
                base = working[line_number]
            room_code = change.get("room_code")
            if room_code is None and base is not None:
                room_code = base.room_code
            if not _is_str(room_code) or room_code not in self.config.rooms:
                return _err("UNKNOWN_ROOM", f"{room_code!r} is not a Kettler Hall room.", "line_changes")
            room = self.config.rooms[room_code]
            raw_date = change.get("local_date")
            if raw_date is None and base is not None:
                raw_date = base.local_date
            day = _parse_date(raw_date) if _is_str(raw_date) else None
            if day is None:
                return _err("INVALID_WINDOW", "local_date must be a real calendar date in YYYY-MM-DD form.", "line_changes")
            raw_start = change.get("start_local_time")
            if raw_start is None and base is not None:
                raw_start = base.start_local_time
            start_pair = _parse_time(raw_start) if _is_str(raw_start) else None
            if start_pair is None:
                return _err("INVALID_WINDOW", "start_local_time must be HH:MM in 24-hour form.", "line_changes")
            raw_end = change.get("end_local_time")
            if raw_end is None and base is not None:
                raw_end = base.end_local_time
            end_pair = _parse_time(raw_end) if _is_str(raw_end) else None
            if end_pair is None:
                return _err("INVALID_WINDOW", "end_local_time must be HH:MM in 24-hour form.", "line_changes")
            if end_pair <= start_pair:
                return _err(
                    "INVALID_WINDOW",
                    "end_local_time must be later than start_local_time on the same local date.",
                    "line_changes",
                )
            raw_quantity = change.get("quantity")
            if raw_quantity is None and base is not None:
                raw_quantity = base.quantity
            if not _is_int(raw_quantity):
                return _err("INVALID_QUANTITY", "quantity must be a whole number.", "line_changes")
            raw_kind = change.get("meeting_kind")
            if raw_kind is None and base is not None:
                raw_kind = base.meeting_kind
            if not _is_str(raw_kind) or raw_kind not in ("KEYNOTE", "ROUNDTABLE", "BRIEFING"):
                return _err(
                    "INVALID_CODE",
                    "meeting_kind must be KEYNOTE, ROUNDTABLE or BRIEFING"
                    + (" for an ADD change." if base is None else "."),
                    "line_changes",
                )
            if base is not None:
                if room_code != base.room_code:
                    touched_rooms = True
                if day.isoformat() != base.local_date or _fmt_time(start_pair) != base.start_local_time \
                        or _fmt_time(end_pair) != base.end_local_time:
                    touched_time = True
                if raw_quantity != base.quantity:
                    touched_quantity = True
            else:
                touched_add = True
            working[line_number] = self._build_line(
                line_number, room, day, start_pair, end_pair, raw_quantity, raw_kind,
            )
        if not working and line_changes:
            return _err(
                "NOTHING_TO_CHANGE",
                "Releasing every line releases the booking; call release_booking instead.",
                "line_changes",
            )
        new_accessibility = accessibility_code if accessibility_code is not None else booking.accessibility_code
        new_visit_version = (
            visit_version_number if visit_version_number is not None else booking.visit_version_number
        )
        ordered_lines = [working[number] for number in sorted(working)]
        problem = self._validate_lines(
            ordered_lines, new_accessibility, exclude_booking=booking_reference, field="line_changes",
        )
        if problem:
            return problem
        if change_type is None:
            if touched_release:
                derived = "LINE_RELEASED"
            elif touched_add:
                derived = "LINE_ADDED"
            elif touched_rooms:
                derived = "ROOM_CHANGE"
            elif touched_time:
                derived = "TIME_CHANGE"
            elif touched_quantity:
                derived = "QUANTITY_CHANGE"
            elif accessibility_code is not None:
                derived = "SPEAKER_REQUIREMENT_CHANGE"
            else:
                derived = "CORRECTION"
        else:
            derived = change_type
        new_number = booking.current_version_number + 1
        version = BookingVersion(
            version_id=f"{booking_reference}-V{new_number}",
            booking_reference=booking_reference,
            version_number=new_number,
            change_type=derived,
            reason_code=reason_code,
            supersedes_version_number=booking.current_version_number,
            change_note=None,
            recorded_at=self.config.current_time,
            lines=ordered_lines,
        )
        booking.current_version_number = new_number
        booking.accessibility_code = new_accessibility
        booking.visit_version_number = new_visit_version
        self.config.booking_versions[version.version_id] = version
        self._log_event("BOOKING_REVISED", booking_reference, reason_code=reason_code, note=derived)
        payload = self._booking_out(booking)
        payload["version"] = self._version_out(version)
        return payload

    @tool
    def release_booking(
        self,
        booking_reference: str,
        reason_code: str,
        line_number: Optional[int] = None,
    ) -> dict:
        """Releases a whole confirmed booking or one of its lines, freeing the space for others.

        A release appends a RELEASE or LINE_RELEASED version; the reference is never reused, further
        revisions refuse, and the booking, its versions and its mirrored peer rows stay readable.

        Args:
            booking_reference: The room booking reference to release.
            reason_code: VISIT_WITHDRAWN, SESSION_CANCELLED, DUPLICATE_BOOKING, ENTERED_IN_ERROR,
                VENUE_UNAVAILABLE or FORUM_CANCELLED.
            line_number: Release only this line of the current version instead of the whole booking;
                releasing the last remaining line releases the booking.

        Returns:
            The booking with its status, released_at and release_reason_code when the whole booking
            is released, plus the appended version and its surviving lines.
        """
        if not _is_str(booking_reference) or booking_reference not in self.config.bookings:
            return _err("UNKNOWN_BOOKING", f"No booking with reference {booking_reference!r} exists.", "booking_reference")
        booking = self.config.bookings[booking_reference]
        if booking.booking_status != "CONFIRMED":
            return _err(
                "BOOKING_RELEASED",
                f"Booking {booking_reference} is already RELEASED.",
                "booking_reference",
            )
        if not _is_str(reason_code) or reason_code not in RELEASE_REASON_CODES:
            return _err("INVALID_CODE", "reason_code is not a release reason code.", "reason_code")
        current = self._current_lines(booking_reference)
        new_number = booking.current_version_number + 1
        if line_number is not None:
            if not _is_int(line_number):
                return _err("UNKNOWN_LINE", "line_number must be a whole number.", "line_number")
            numbers = [line.line_number for line in current]
            if line_number not in numbers:
                return _err(
                    "UNKNOWN_LINE",
                    f"Line {line_number} is not in the current version of {booking_reference}; "
                    f"current lines are {numbers}.",
                    "line_number",
                )
            surviving = [line.model_copy(deep=True) for line in current if line.line_number != line_number]
            if surviving:
                version = BookingVersion(
                    version_id=f"{booking_reference}-V{new_number}",
                    booking_reference=booking_reference,
                    version_number=new_number,
                    change_type="LINE_RELEASED",
                    reason_code=reason_code,
                    supersedes_version_number=booking.current_version_number,
                    change_note=f"line {line_number} released",
                    recorded_at=self.config.current_time,
                    lines=surviving,
                )
                booking.current_version_number = new_number
                self.config.booking_versions[version.version_id] = version
                self._log_event(
                    "BOOKING_RELEASED", booking_reference, reason_code=reason_code, note=f"line {line_number}",
                )
                payload = self._booking_out(booking)
                payload["version"] = self._version_out(version)
                return payload
        version = BookingVersion(
            version_id=f"{booking_reference}-V{new_number}",
            booking_reference=booking_reference,
            version_number=new_number,
            change_type="RELEASE",
            reason_code=reason_code,
            supersedes_version_number=booking.current_version_number,
            change_note=None,
            recorded_at=self.config.current_time,
            lines=[],
        )
        booking.current_version_number = new_number
        booking.booking_status = "RELEASED"
        booking.released_at = self.config.current_time
        booking.release_reason_code = reason_code
        self.config.booking_versions[version.version_id] = version
        self._log_event("BOOKING_RELEASED", booking_reference, reason_code=reason_code)
        payload = self._booking_out(booking)
        payload["version"] = self._version_out(version)
        return payload

    @tool
    def update_room(
        self,
        room_code: str,
        capacity: Optional[int] = None,
        step_free: Optional[bool] = None,
        wheelchair_spaces: Optional[int] = None,
        interpreter_equipment: Optional[bool] = None,
        delivery_address: Optional[Dict[str, str]] = None,
        reservable: Optional[bool] = None,
        active: Optional[bool] = None,
    ) -> dict:
        """Corrects a room's capacity, accessibility attributes or delivery address for future use.

        Existing hold quantities, confirmed booking line snapshots and mirrored peer rows are left
        unchanged; only later holds, confirmations and revisions use the corrected values.

        Args:
            room_code: Room to correct, from list_rooms, e.g. R214.
            capacity: Replacement capacity in whole seats or places; at least 1.
            step_free: Replacement step-free flag.
            wheelchair_spaces: Replacement wheelchair-space count; 0 or more.
            interpreter_equipment: Replacement interpreter-equipment flag.
            delivery_address: Replacement address object with building, room_label, street, city,
                region, postal_code, delivery_instructions and the required formatted string.
            reservable: Replacement reservable flag; false blocks new holds in the room.
            active: Replacement active flag; false takes the room out of service for new holds.

        Returns:
            The corrected room with its current capacity, attributes and delivery address.
        """
        if not _is_str(room_code) or room_code not in self.config.rooms:
            return _err("UNKNOWN_ROOM", f"{room_code!r} is not a Kettler Hall room.", "room_code")
        supplied = [
            capacity, step_free, wheelchair_spaces, interpreter_equipment,
            delivery_address, reservable, active,
        ]
        if all(value is None for value in supplied):
            return _err("NOTHING_TO_CHANGE", "Supply at least one room field to correct.", "room_code")
        room = self.config.rooms[room_code]
        new_capacity = room.capacity
        if capacity is not None:
            if not _is_int(capacity) or capacity < 1:
                return _err("INVALID_QUANTITY", "capacity must be at least 1.", "capacity")
            new_capacity = capacity
        new_chairs = room.wheelchair_spaces
        if wheelchair_spaces is not None:
            if not _is_int(wheelchair_spaces) or wheelchair_spaces < 0:
                return _err("INVALID_QUANTITY", "wheelchair_spaces must be 0 or more.", "wheelchair_spaces")
            new_chairs = wheelchair_spaces
        for name, value in (("step_free", step_free), ("interpreter_equipment", interpreter_equipment)):
            if value is not None and not isinstance(value, bool):
                return _err("INVALID_CODE", f"{name} must be true or false.", name)
        for name, value in (("reservable", reservable), ("active", active)):
            if value is not None and not isinstance(value, bool):
                return _err("INVALID_CODE", f"{name} must be true or false.", name)
        new_address = room.delivery_address
        if delivery_address is not None:
            if not isinstance(delivery_address, dict):
                return _err("INVALID_CODE", "delivery_address must be an object.", "delivery_address")
            formatted = delivery_address.get("formatted")
            if not _is_str(formatted) or not formatted.strip():
                return _err(
                    "DELIVERY_ADDRESS_MISSING",
                    "delivery_address.formatted must be a non-empty single-line address.",
                    "delivery_address",
                )
            fields = {}
            for key in (
                "building", "room_label", "street", "city", "region", "postal_code",
                "delivery_instructions", "formatted",
            ):
                value = delivery_address.get(key)
                if value is None:
                    value = getattr(room.delivery_address, key)
                if not _is_str(value):
                    return _err("INVALID_CODE", f"delivery_address.{key} must be a string.", "delivery_address")
                fields[key] = value
            new_address = DeliveryAddress(**fields)
        room.capacity = new_capacity
        room.wheelchair_spaces = new_chairs
        if step_free is not None:
            room.step_free = step_free
        if interpreter_equipment is not None:
            room.interpreter_equipment = interpreter_equipment
        if reservable is not None:
            room.reservable = reservable
        if active is not None:
            room.active = active
        room.delivery_address = new_address
        self._log_event("ROOM_UPDATED", room_code)
        return self._room_out(room)

    @tool
    def record_session_record(
        self,
        booking_reference: str,
        session_reference: str,
        schedule_version_number: int,
        meeting_kind: str,
        local_date: str,
        start_local_time: str,
        end_local_time: str,
        room_code: str,
        visit_reference: str,
        title: str,
        speaker_name: Optional[str] = None,
    ) -> dict:
        """Mirrors a SessionBoard published session against a booking, exactly as the schedule states it.

        Only linkage errors refuse. A recorded room or window that disagrees with the booked line is
        accepted and reported later as a workup finding, because only the program manager moves a
        session. A higher schedule version for the same session reference supersedes the current row,
        which stays readable; an equal or lower version refuses as STALE_VERSION.

        Args:
            booking_reference: The room booking reference the session is pinned to.
            session_reference: SessionBoard's session reference, stored exactly as cited.
            schedule_version_number: The published schedule version carrying this session, e.g. 2.
            meeting_kind: KEYNOTE, ROUNDTABLE or BRIEFING; matched to the booking line of that kind.
            local_date: Local date the schedule names, YYYY-MM-DD.
            start_local_time: Published local start HH:MM.
            end_local_time: Published local end HH:MM, exclusive.
            room_code: The room the schedule names, from list_rooms.
            visit_reference: The visit reference the schedule pinned; must equal the booking's.
            title: Published session title.
            speaker_name: Speaker the schedule names, e.g. "Dr. Lena Kowalski"; omit if none.

        Returns:
            The recorded mirror row with mirror_id (SM-NNNN), status CURRENT, schedule version and
            superseded_by null; cite mirror_id in void_peer_mirror if it was mis-keyed.
        """
        if not _is_str(booking_reference) or booking_reference not in self.config.bookings:
            return _err("UNKNOWN_BOOKING", f"No booking with reference {booking_reference!r} exists.", "booking_reference")
        booking = self.config.bookings[booking_reference]
        if not _is_str(visit_reference) or visit_reference != booking.visit_reference:
            return _err(
                "VISIT_REFERENCE_MISMATCH",
                f"The schedule cites visit {visit_reference!r} but booking {booking_reference} was confirmed "
                f"against {booking.visit_reference!r}.",
                "visit_reference",
            )
        if not _is_str(session_reference) or not session_reference.strip():
            return _err("INVALID_CODE", "session_reference must be a non-empty string.", "session_reference")
        if not _is_str(meeting_kind) or meeting_kind not in ("KEYNOTE", "ROUNDTABLE", "BRIEFING"):
            return _err("INVALID_CODE", "meeting_kind must be KEYNOTE, ROUNDTABLE or BRIEFING.", "meeting_kind")
        if not _is_int(schedule_version_number) or schedule_version_number < 1:
            return _err("INVALID_QUANTITY", "schedule_version_number must be a whole number of 1 or more.", "schedule_version_number")
        day = _parse_date(local_date)
        if day is None:
            return _err("INVALID_WINDOW", "local_date must be a real calendar date in YYYY-MM-DD form.", "local_date")
        start_pair = _parse_time(start_local_time)
        if start_pair is None:
            return _err("INVALID_WINDOW", "start_local_time must be HH:MM in 24-hour form.", "start_local_time")
        end_pair = _parse_time(end_local_time)
        if end_pair is None:
            return _err("INVALID_WINDOW", "end_local_time must be HH:MM in 24-hour form.", "end_local_time")
        if end_pair <= start_pair:
            return _err("INVALID_WINDOW", "end_local_time must be later than start_local_time.", "end_local_time")
        if not _is_str(room_code) or room_code not in self.config.rooms:
            return _err("UNKNOWN_ROOM", f"{room_code!r} is not a Kettler Hall room.", "room_code")
        if not _is_str(title) or not title.strip():
            return _err("INVALID_CODE", "title must be a non-empty string.", "title")
        if speaker_name is not None and not _is_str(speaker_name):
            return _err("INVALID_CODE", "speaker_name must be a string or null.", "speaker_name")
        existing = [
            row for row in self.config.session_mirrors.values()
            if row.session_reference == session_reference and row.status == "CURRENT"
        ]
        for row in existing:
            if schedule_version_number <= row.schedule_version_number:
                return _err(
                    "STALE_VERSION",
                    f"Schedule version {schedule_version_number} does not supersede the current mirrored "
                    f"version {row.schedule_version_number} of {session_reference}.",
                    "schedule_version_number",
                )
        mirror_id, sequence = self._peek_id("session_mirror_seq", "SM-", self.config.session_mirrors)
        room = self.config.rooms[room_code]
        row = SessionRecordMirror(
            mirror_id=mirror_id,
            booking_reference=booking_reference,
            session_reference=session_reference,
            schedule_version_number=schedule_version_number,
            meeting_kind=meeting_kind,
            local_date=day.isoformat(),
            start_local_time=_fmt_time(start_pair),
            end_local_time=_fmt_time(end_pair),
            room_code=room.room_code,
            room_name=room.name,
            visit_reference=visit_reference,
            title=title,
            speaker_name=speaker_name,
            status="CURRENT",
            recorded_at=self.config.current_time,
        )
        self.config.session_mirrors[mirror_id] = row
        self.config.session_mirror_seq = sequence
        for previous in existing:
            previous.status = "SUPERSEDED"
            previous.superseded_by = mirror_id
        self._log_event("MIRROR_RECORDED", mirror_id, note=f"session {session_reference} v{schedule_version_number}")
        return self._session_mirror_out(row)

    @tool
    def record_headcount_confirmation(
        self,
        booking_reference: str,
        meeting_kind: str,
        session_reference: str,
        headcount_confirmation_reference: str,
        confirmed_count: int,
        as_of_local: str,
        participants: List[Dict[str, str]],
    ) -> dict:
        """Mirrors a GuestList headcount confirmation with its stated cut-off and participant list.

        Only linkage and shape errors refuse. The stated cut-off is stored verbatim and never compared
        with this desk's clock, and a count above the line's allotted places is accepted and reported
        as HEADCOUNT_OVER_PLACES. A later as_of_local for the same confirmation reference supersedes
        the current row, which stays readable; an equal or earlier cut-off refuses as STALE_VERSION.

        Args:
            booking_reference: The room booking reference the confirmation belongs to.
            meeting_kind: KEYNOTE, ROUNDTABLE or BRIEFING; matched to the booking line of that kind.
            session_reference: The published session reference the confirmation counts.
            headcount_confirmation_reference: GuestList's confirmation reference; the supersession key.
            confirmed_count: Confirmed participants at the cut-off, e.g. 18; at least 1.
            as_of_local: The local cut-off GuestList states, RFC 3339 with offset, e.g.
                2026-07-20T12:00:00-04:00; stored exactly as given.
            participants: Participant rows, each {participant_reference, role, dietary_code,
                accessibility_code, display_name (optional)} with role SPEAKER, PANELIST, INVITEE,
                STAFF or PRESS and dietary NONE, VEGETARIAN, VEGAN, GLUTEN_FREE or NUT_FREE.

        Returns:
            The recorded mirror row with mirror_id (HM-NNNN), the count, the cut-off as given, the
            participant rows and status CURRENT.
        """
        if not _is_str(booking_reference) or booking_reference not in self.config.bookings:
            return _err("UNKNOWN_BOOKING", f"No booking with reference {booking_reference!r} exists.", "booking_reference")
        if not _is_str(meeting_kind) or meeting_kind not in ("KEYNOTE", "ROUNDTABLE", "BRIEFING"):
            return _err("INVALID_CODE", "meeting_kind must be KEYNOTE, ROUNDTABLE or BRIEFING.", "meeting_kind")
        if not _is_str(session_reference) or not session_reference.strip():
            return _err("INVALID_CODE", "session_reference must be a non-empty string.", "session_reference")
        if not _is_str(headcount_confirmation_reference) or not headcount_confirmation_reference.strip():
            return _err(
                "INVALID_CODE",
                "headcount_confirmation_reference must be the reference GuestList issued.",
                "headcount_confirmation_reference",
            )
        if not _is_int(confirmed_count) or confirmed_count < 1:
            return _err("INVALID_QUANTITY", "confirmed_count must be a whole number of at least 1.", "confirmed_count")
        if not _is_str(as_of_local):
            return _err("INVALID_CODE", "as_of_local must be a string with a local offset.", "as_of_local")
        cut_off = _parse_instant(as_of_local)
        if cut_off is None:
            return _err(
                "INVALID_CODE",
                "as_of_local must be an RFC 3339 local timestamp such as 2026-07-20T12:00:00-04:00.",
                "as_of_local",
            )
        if not isinstance(participants, list):
            return _err("INVALID_PARTICIPANTS", "participants must be an array of participant rows.", "participants")
        rows: List[Participant] = []
        for index, participant in enumerate(participants, start=1):
            if not isinstance(participant, dict):
                return _err("INVALID_PARTICIPANTS", f"Participant row {index} must be an object.", "participants")
            reference = participant.get("participant_reference")
            if not _is_str(reference) or not reference.strip():
                return _err(
                    "INVALID_PARTICIPANTS",
                    f"Participant row {index} has no participant_reference; every row must stay citable.",
                    "participants",
                )
            role = participant.get("role")
            if not _is_str(role) or role not in ("SPEAKER", "PANELIST", "INVITEE", "STAFF", "PRESS"):
                return _err(
                    "INVALID_CODE",
                    f"Participant row {index} role {role!r} is not SPEAKER, PANELIST, INVITEE, STAFF or PRESS.",
                    "participants",
                )
            dietary = participant.get("dietary_code")
            if not _is_str(dietary) or dietary not in ("NONE", "VEGETARIAN", "VEGAN", "GLUTEN_FREE", "NUT_FREE"):
                return _err(
                    "INVALID_CODE",
                    f"Participant row {index} dietary_code {dietary!r} is not a dietary code.",
                    "participants",
                )
            access = participant.get("accessibility_code")
            if not _is_str(access) or access not in ("NONE", "STEP_FREE", "WHEELCHAIR_SPACE", "SIGN_INTERPRETER"):
                return _err(
                    "INVALID_CODE",
                    f"Participant row {index} accessibility_code {access!r} is not an accessibility code.",
                    "participants",
                )
            display = participant.get("display_name")
            if display is not None and not _is_str(display):
                return _err("INVALID_PARTICIPANTS", f"Participant row {index} display_name must be a string.", "participants")
            rows.append(Participant(
                participant_reference=reference,
                role=role,
                dietary_code=dietary,
                accessibility_code=access,
                display_name=display,
            ))
        existing = [
            row for row in self.config.headcount_mirrors.values()
            if row.headcount_confirmation_reference == headcount_confirmation_reference
            and row.status == "CURRENT"
        ]
        for row in existing:
            previous_cut_off = _parse_instant(row.as_of_local)
            if previous_cut_off is not None and cut_off <= previous_cut_off:
                return _err(
                    "STALE_VERSION",
                    f"Cut-off {as_of_local} does not supersede the current mirrored cut-off "
                    f"{row.as_of_local} of {headcount_confirmation_reference}.",
                    "as_of_local",
                )
        mirror_id, sequence = self._peek_id("headcount_mirror_seq", "HM-", self.config.headcount_mirrors)
        row = HeadcountMirror(
            mirror_id=mirror_id,
            booking_reference=booking_reference,
            meeting_kind=meeting_kind,
            session_reference=session_reference,
            headcount_confirmation_reference=headcount_confirmation_reference,
            confirmed_count=confirmed_count,
            as_of_local=as_of_local,
            participants=rows,
            status="CURRENT",
            recorded_at=self.config.current_time,
        )
        self.config.headcount_mirrors[mirror_id] = row
        self.config.headcount_mirror_seq = sequence
        for previous in existing:
            previous.status = "SUPERSEDED"
            previous.superseded_by = mirror_id
        self._log_event(
            "MIRROR_RECORDED", mirror_id, note=f"headcount {headcount_confirmation_reference} = {confirmed_count}",
        )
        return self._headcount_mirror_out(row)

    @tool
    def record_catering_order(
        self,
        booking_reference: str,
        meeting_kind: str,
        catering_order_reference: str,
        order_status: str,
        service_local_date: str,
        service_local_time: str,
        delivery_room_code: str,
        delivery_address: str,
        lunch_count: int,
        dietary_lines: List[Dict[str, Union[str, int]]],
    ) -> dict:
        """Mirrors a CateringDesk order standing for a booking without accepting or declining it.

        Only linkage errors refuse. Address, room, time and count disagreements are accepted and
        surfaced as workup findings, because the caterer alone accepts or declines. A new standing for
        the same order reference supersedes the current row, which stays readable; a further standing
        for a CANCELLED order refuses as ORDER_TERMINAL.

        Args:
            booking_reference: The room booking reference the order serves.
            meeting_kind: KEYNOTE, ROUNDTABLE or BRIEFING; matched to the booking line of that kind.
            catering_order_reference: CateringDesk's order reference; the supersession key.
            order_status: CONFIRMED, DECLINED, REVISED or CANCELLED as the caterer states it.
            service_local_date: Local service date YYYY-MM-DD, e.g. 2026-08-07.
            service_local_time: Local service time HH:MM, e.g. 12:00.
            delivery_room_code: Room the caterer will deliver to, from list_rooms.
            delivery_address: Address exactly as the caterer states it, e.g. "Kettler Hall, Room 214,
                2000 N. Kettler Way, Bloomington, IN 47405".
            lunch_count: Meals ordered, e.g. 18; compared with the confirmed headcount.
            dietary_lines: Dietary lines, each {dietary_code, count} with dietary NONE, VEGETARIAN,
                VEGAN, GLUTEN_FREE or NUT_FREE and count 0 or more.

        Returns:
            The recorded mirror row with mirror_id (CM-NNNN), the standing, service window, address,
            lunch count, dietary lines and status CURRENT.
        """
        if not _is_str(booking_reference) or booking_reference not in self.config.bookings:
            return _err("UNKNOWN_BOOKING", f"No booking with reference {booking_reference!r} exists.", "booking_reference")
        if not _is_str(meeting_kind) or meeting_kind not in ("KEYNOTE", "ROUNDTABLE", "BRIEFING"):
            return _err("INVALID_CODE", "meeting_kind must be KEYNOTE, ROUNDTABLE or BRIEFING.", "meeting_kind")
        if not _is_str(catering_order_reference) or not catering_order_reference.strip():
            return _err(
                "INVALID_CODE",
                "catering_order_reference must be the reference CateringDesk issued.",
                "catering_order_reference",
            )
        if not _is_str(order_status) or order_status not in ("CONFIRMED", "DECLINED", "REVISED", "CANCELLED"):
            return _err("INVALID_CODE", "order_status must be CONFIRMED, DECLINED, REVISED or CANCELLED.", "order_status")
        day = _parse_date(service_local_date)
        if day is None:
            return _err("INVALID_WINDOW", "service_local_date must be a real calendar date in YYYY-MM-DD form.", "service_local_date")
        service_pair = _parse_time(service_local_time)
        if service_pair is None:
            return _err("INVALID_WINDOW", "service_local_time must be HH:MM in 24-hour form.", "service_local_time")
        if not _is_str(delivery_room_code) or delivery_room_code not in self.config.rooms:
            return _err("UNKNOWN_ROOM", f"{delivery_room_code!r} is not a Kettler Hall room.", "delivery_room_code")
        if not _is_str(delivery_address) or not delivery_address.strip():
            return _err("INVALID_CODE", "delivery_address must be the address string the caterer states.", "delivery_address")
        if not _is_int(lunch_count) or lunch_count < 0:
            return _err("INVALID_QUANTITY", "lunch_count must be a whole number of 0 or more.", "lunch_count")
        if not isinstance(dietary_lines, list):
            return _err("INVALID_CODE", "dietary_lines must be an array of dietary lines.", "dietary_lines")
        lines: List[DietaryLine] = []
        for index, line in enumerate(dietary_lines, start=1):
            if not isinstance(line, dict):
                return _err("INVALID_CODE", f"Dietary line {index} must be an object.", "dietary_lines")
            code = line.get("dietary_code")
            if not _is_str(code) or code not in ("NONE", "VEGETARIAN", "VEGAN", "GLUTEN_FREE", "NUT_FREE"):
                return _err(
                    "INVALID_CODE",
                    f"Dietary line {index} dietary_code {code!r} is not a dietary code.",
                    "dietary_lines",
                )
            count = line.get("count")
            if not _is_int(count) or count < 0:
                return _err("INVALID_QUANTITY", f"Dietary line {index} count must be 0 or more.", "dietary_lines")
            lines.append(DietaryLine(dietary_code=code, count=count))
        existing = [
            row for row in self.config.catering_mirrors.values()
            if row.catering_order_reference == catering_order_reference and row.status == "CURRENT"
        ]
        for row in existing:
            if row.order_status == "CANCELLED":
                return _err(
                    "ORDER_TERMINAL",
                    f"Catering order {catering_order_reference} is CANCELLED; no further standing can be recorded.",
                    "catering_order_reference",
                )
        mirror_id, sequence = self._peek_id("catering_mirror_seq", "CM-", self.config.catering_mirrors)
        row = CateringOrderMirror(
            mirror_id=mirror_id,
            booking_reference=booking_reference,
            meeting_kind=meeting_kind,
            catering_order_reference=catering_order_reference,
            order_status=order_status,
            service_local_date=day.isoformat(),
            service_local_time=_fmt_time(service_pair),
            delivery_room_code=delivery_room_code,
            delivery_address=delivery_address,
            lunch_count=lunch_count,
            dietary_lines=lines,
            status="CURRENT",
            recorded_at=self.config.current_time,
        )
        self.config.catering_mirrors[mirror_id] = row
        self.config.catering_mirror_seq = sequence
        for previous in existing:
            previous.status = "SUPERSEDED"
            previous.superseded_by = mirror_id
        self._log_event(
            "MIRROR_RECORDED", mirror_id, note=f"catering {catering_order_reference} {order_status}",
        )
        return self._catering_mirror_out(row)

    @tool
    def void_peer_mirror(self, mirror_id: str, reason_code: str) -> dict:
        """Retires a mis-keyed CURRENT mirror row as VOIDED while keeping every field it held.

        Use it for a session, headcount or order recorded against the wrong reference or booking, then
        record the corrected fact. The row stops feeding workup findings; the peer desk's own record
        is untouched.

        Args:
            mirror_id: The mirror row to retire, in the form SM-NNNN, HM-NNNN or CM-NNNN.
            reason_code: CORRECTION, DUPLICATE_RECORD, WRONG_REFERENCE or WRONG_BOOKING.

        Returns:
            The voided row with mirror_id, mirror_type, booking_reference, peer_reference, status
            VOIDED, void_reason_code, recorded_at and voided_at; list_mirrors reads it back.
        """
        if not _is_str(mirror_id):
            return _err("UNKNOWN_MIRROR", "mirror_id must be a mirror row identifier.", "mirror_id")
        if not _is_str(reason_code) or reason_code not in VOID_REASON_CODES:
            return _err("INVALID_CODE", "reason_code is not a void reason code.", "reason_code")
        row = None
        mirror_type = ""
        peer_reference = ""
        if mirror_id in self.config.session_mirrors:
            row = self.config.session_mirrors[mirror_id]
            mirror_type = "SESSION_RECORD"
            peer_reference = row.session_reference
        elif mirror_id in self.config.headcount_mirrors:
            row = self.config.headcount_mirrors[mirror_id]
            mirror_type = "HEADCOUNT_CONFIRMATION"
            peer_reference = row.headcount_confirmation_reference
        elif mirror_id in self.config.catering_mirrors:
            row = self.config.catering_mirrors[mirror_id]
            mirror_type = "CATERING_ORDER"
            peer_reference = row.catering_order_reference
        if row is None:
            return _err("UNKNOWN_MIRROR", f"No mirror row with id {mirror_id} exists.", "mirror_id")
        if row.status != "CURRENT":
            return _err(
                "UNKNOWN_MIRROR",
                f"Mirror row {mirror_id} is {row.status}; only a CURRENT row can be voided.",
                "mirror_id",
            )
        row.status = "VOIDED"
        row.void_reason_code = reason_code
        row.voided_at = self.config.current_time
        self._log_event("MIRROR_VOIDED", mirror_id, reason_code=reason_code)
        return {
            "mirror_id": row.mirror_id,
            "mirror_type": mirror_type,
            "booking_reference": row.booking_reference,
            "peer_reference": peer_reference,
            "status": row.status,
            "void_reason_code": row.void_reason_code,
            "superseded_by": row.superseded_by,
            "recorded_at": row.recorded_at,
            "voided_at": row.voided_at,
        }

    @tool
    def list_mirrors(
        self,
        mirror_type: Optional[str] = None,
        booking_reference: Optional[str] = None,
        meeting_kind: Optional[str] = None,
        status: Optional[str] = None,
    ) -> dict:
        """Lists the session, headcount and catering mirror rows this desk holds, history included.

        Every row ever recorded stays readable: CURRENT rows feed get_booking_workup, SUPERSEDED rows
        name the row that replaced them, and VOIDED rows keep their void reason and voiding instant.
        Filters combine with AND and nothing is written.

        Args:
            mirror_type: SESSION_RECORD, HEADCOUNT_CONFIRMATION or CATERING_ORDER; omit for all.
            booking_reference: Restrict to rows mirrored against this room booking reference.
            meeting_kind: KEYNOTE, ROUNDTABLE or BRIEFING; omit for all.
            status: CURRENT, SUPERSEDED or VOIDED; omit for all.

        Returns:
            {mirrors: [...], count} ordered by recorded_at then mirror_id; each row carries its
            mirror_type, peer_reference, full peer fields, status, superseded_by, void_reason_code
            and voided_at, so an earlier schedule version, cut-off or voided row stays auditable.
        """
        if mirror_type is not None:
            if not _is_str(mirror_type) or mirror_type not in (
                "SESSION_RECORD", "HEADCOUNT_CONFIRMATION", "CATERING_ORDER",
            ):
                return _err(
                    "INVALID_CODE",
                    "mirror_type must be SESSION_RECORD, HEADCOUNT_CONFIRMATION or CATERING_ORDER.",
                    "mirror_type",
                )
        if status is not None:
            if not _is_str(status) or status not in ("CURRENT", "SUPERSEDED", "VOIDED"):
                return _err("INVALID_CODE", "status must be CURRENT, SUPERSEDED or VOIDED.", "status")
        if meeting_kind is not None:
            if not _is_str(meeting_kind) or meeting_kind not in ("KEYNOTE", "ROUNDTABLE", "BRIEFING"):
                return _err(
                    "INVALID_CODE", "meeting_kind must be KEYNOTE, ROUNDTABLE or BRIEFING.", "meeting_kind",
                )
        if booking_reference is not None:
            if not _is_str(booking_reference) or booking_reference not in self.config.bookings:
                return _err(
                    "UNKNOWN_BOOKING",
                    f"No booking with reference {booking_reference!r} exists.",
                    "booking_reference",
                )
        rows: List[dict] = []
        sources = (
            ("SESSION_RECORD", self.config.session_mirrors, self._session_mirror_out),
            ("HEADCOUNT_CONFIRMATION", self.config.headcount_mirrors, self._headcount_mirror_out),
            ("CATERING_ORDER", self.config.catering_mirrors, self._catering_mirror_out),
        )
        for kind, collection, serializer in sources:
            if mirror_type is not None and kind != mirror_type:
                continue
            for row in collection.values():
                if booking_reference is not None and row.booking_reference != booking_reference:
                    continue
                if meeting_kind is not None and row.meeting_kind != meeting_kind:
                    continue
                if status is not None and row.status != status:
                    continue
                payload = serializer(row)
                payload["mirror_type"] = kind
                payload["peer_reference"] = (
                    row.session_reference
                    if kind == "SESSION_RECORD"
                    else row.headcount_confirmation_reference
                    if kind == "HEADCOUNT_CONFIRMATION"
                    else row.catering_order_reference
                )
                rows.append(payload)
        rows.sort(key=lambda item: (item["recorded_at"], item["mirror_id"]))
        return {"mirrors": rows, "count": len(rows)}

    @tool
    def get_booking_workup(self, booking_reference: str) -> dict:
        """Answers the room question for one booking from the mirrored peer records.

        Returns the current version's lines with, for each line, the current session record, the
        current headcount confirmation with its participant list and tallies, and the current catering
        standing, plus every coded disagreement. Superseded and voided peer rows stay readable through
        list_mirrors. Nothing here authorizes the caterer to accept an order, and no peer fact is edited.

        Args:
            booking_reference: The room booking reference to work up, e.g. VBK-2026-0001.

        Returns:
            {booking, verdict (COMPLETE, INCOMPLETE or RELEASED), findings: [{meeting_kind,
            line_number, code, detail, ...peer values}], lines: [...]} with session_record, headcount
            and catering_order per line; a released booking stays fully readable.
        """
        if not _is_str(booking_reference) or booking_reference not in self.config.bookings:
            return _err("UNKNOWN_BOOKING", f"No booking with reference {booking_reference!r} exists.", "booking_reference")
        booking = self.config.bookings[booking_reference]
        lines = self._current_lines(booking_reference)
        findings: List[dict] = []
        if booking.booking_status == "RELEASED":
            findings.append({
                "code": "BOOKING_RELEASED",
                "meeting_kind": None,
                "line_number": None,
                "detail": (
                    f"Booking {booking_reference} was released at {booking.released_at} "
                    f"({booking.release_reason_code}); the reference no longer stands as a reservation."
                ),
                "booking_status": booking.booking_status,
            })
        line_payloads = []
        for line in lines:
            session = self._current_mirror(self.config.session_mirrors, booking_reference, line.meeting_kind)
            headcount = self._current_mirror(self.config.headcount_mirrors, booking_reference, line.meeting_kind)
            order = self._current_mirror(self.config.catering_mirrors, booking_reference, line.meeting_kind)
            base = {
                "code": None,
                "meeting_kind": line.meeting_kind,
                "line_number": line.line_number,
            }
            if session is None:
                findings.append({
                    **base,
                    "code": "SESSION_RECORD_MISSING",
                    "detail": (
                        f"No published session record is mirrored for the {line.meeting_kind} line in "
                        f"{line.room_name} on {line.local_date}."
                    ),
                    "room_code": line.room_code,
                })
            else:
                if session.room_code != line.room_code:
                    findings.append({
                        **base,
                        "code": "SESSION_ROOM_MISMATCH",
                        "detail": (
                            f"The published schedule names {session.room_name} but line {line.line_number} "
                            f"books {line.room_name}."
                        ),
                        "booked_room_code": line.room_code,
                        "session_room_code": session.room_code,
                    })
                outside = (
                    session.local_date != line.local_date
                    or session.start_local_time < line.start_local_time
                    or session.end_local_time > line.end_local_time
                )
                if outside:
                    findings.append({
                        **base,
                        "code": "SESSION_TIME_OUTSIDE_HOLD",
                        "detail": (
                            f"The published session runs {session.local_date} "
                            f"{session.start_local_time}-{session.end_local_time} but the booked window is "
                            f"{line.local_date} {line.start_local_time}-{line.end_local_time}."
                        ),
                        "booked_window": f"{line.local_date} {line.start_local_time}-{line.end_local_time}",
                        "session_window": (
                            f"{session.local_date} {session.start_local_time}-{session.end_local_time}"
                        ),
                    })
            headcount_payload = None
            if line.line_kind == "ROOM_HOLD":
                if headcount is None:
                    findings.append({
                        **base,
                        "code": "HEADCOUNT_MISSING",
                        "detail": (
                            f"No headcount confirmation is mirrored for the {line.meeting_kind} line in "
                            f"{line.room_name}."
                        ),
                        "allotted_places": line.quantity,
                    })
                else:
                    dietary_counts: Dict[str, int] = {}
                    access_counts: Dict[str, int] = {}
                    for participant in headcount.participants:
                        dietary_counts[participant.dietary_code] = dietary_counts.get(participant.dietary_code, 0) + 1
                        access_counts[participant.accessibility_code] = (
                            access_counts.get(participant.accessibility_code, 0) + 1
                        )
                    dietary_tally = [
                        {"dietary_code": code, "count": dietary_counts[code]}
                        for code in ("NONE", "VEGETARIAN", "VEGAN", "GLUTEN_FREE", "NUT_FREE")
                        if dietary_counts.get(code)
                    ]
                    access_tally = [
                        {"accessibility_code": code, "count": access_counts[code]}
                        for code in ("NONE", "STEP_FREE", "WHEELCHAIR_SPACE", "SIGN_INTERPRETER")
                        if access_counts.get(code)
                    ]
                    headcount_payload = {
                        "mirror_id": headcount.mirror_id,
                        "headcount_confirmation_reference": headcount.headcount_confirmation_reference,
                        "session_reference": headcount.session_reference,
                        "confirmed_count": headcount.confirmed_count,
                        "as_of_local": headcount.as_of_local,
                        "allotted_places": line.quantity,
                        "participants": [participant.model_dump() for participant in headcount.participants],
                        "dietary_tally": dietary_tally,
                        "accessibility_tally": access_tally,
                    }
                    if headcount.confirmed_count > line.quantity:
                        findings.append({
                            **base,
                            "code": "HEADCOUNT_OVER_PLACES",
                            "detail": (
                                f"The confirmed count {headcount.confirmed_count} exceeds the "
                                f"{line.quantity} places allotted on line {line.line_number}; resolve it with a "
                                f"QUANTITY_CHANGE revision, not by editing the peer count."
                            ),
                            "confirmed_count": headcount.confirmed_count,
                            "allotted_places": line.quantity,
                        })
                order_payload = None
                if order is None:
                    findings.append({
                        **base,
                        "code": "CATERING_ORDER_MISSING",
                        "detail": (
                            f"No catering order standing is mirrored for the {line.meeting_kind} line in "
                            f"{line.room_name}."
                        ),
                        "room_code": line.room_code,
                    })
                else:
                    order_payload = {
                        "mirror_id": order.mirror_id,
                        "catering_order_reference": order.catering_order_reference,
                        "order_status": order.order_status,
                        "service_local_date": order.service_local_date,
                        "service_local_time": order.service_local_time,
                        "delivery_room_code": order.delivery_room_code,
                        "delivery_address": order.delivery_address,
                        "lunch_count": order.lunch_count,
                        "dietary_lines": [item.model_dump() for item in order.dietary_lines],
                    }
                    booked_address = line.delivery_address.formatted if line.delivery_address else None
                    if order.delivery_room_code != line.room_code or order.delivery_address != booked_address:
                        findings.append({
                            **base,
                            "code": "CATERING_ADDRESS_MISMATCH",
                            "detail": (
                                f"The caterer states {order.delivery_address!r} in {order.delivery_room_code} "
                                f"but line {line.line_number} books {booked_address!r} in {line.room_code}."
                            ),
                            "booked_room_code": line.room_code,
                            "booked_address": booked_address,
                            "order_room_code": order.delivery_room_code,
                            "order_address": order.delivery_address,
                        })
                    time_outside = (
                        order.service_local_date != line.local_date
                        or order.service_local_time < line.start_local_time
                        or order.service_local_time > line.end_local_time
                    )
                    if time_outside:
                        findings.append({
                            **base,
                            "code": "CATERING_TIME_OUTSIDE_HOLD",
                            "detail": (
                                f"The caterer serves {order.service_local_date} {order.service_local_time} "
                                f"but the booked window is {line.local_date} "
                                f"{line.start_local_time}-{line.end_local_time}."
                            ),
                            "booked_window": f"{line.local_date} {line.start_local_time}-{line.end_local_time}",
                            "order_service": f"{order.service_local_date} {order.service_local_time}",
                        })
                    if headcount is not None and order.lunch_count != headcount.confirmed_count:
                        findings.append({
                            **base,
                            "code": "CATERING_COUNT_MISMATCH",
                            "detail": (
                                f"The caterer orders {order.lunch_count} lunches but the confirmed headcount "
                                f"is {headcount.confirmed_count}."
                            ),
                            "lunch_count": order.lunch_count,
                            "confirmed_count": headcount.confirmed_count,
                        })
            else:
                order_payload = None
            line_payloads.append({
                "line_number": line.line_number,
                "line_kind": line.line_kind,
                "room_code": line.room_code,
                "room_name": line.room_name,
                "local_date": line.local_date,
                "start_local_time": line.start_local_time,
                "end_local_time": line.end_local_time,
                "start_at_utc": line.start_at_utc,
                "end_at_utc": line.end_at_utc,
                "quantity": line.quantity,
                "meeting_kind": line.meeting_kind,
                "delivery_address": line.delivery_address.model_dump() if line.delivery_address else None,
                "step_free": line.step_free,
                "wheelchair_spaces": line.wheelchair_spaces,
                "session_record": (
                    {
                        "mirror_id": session.mirror_id,
                        "session_reference": session.session_reference,
                        "schedule_version_number": session.schedule_version_number,
                        "meeting_kind": session.meeting_kind,
                        "local_date": session.local_date,
                        "start_local_time": session.start_local_time,
                        "end_local_time": session.end_local_time,
                        "room_code": session.room_code,
                        "room_name": session.room_name,
                        "title": session.title,
                        "speaker_name": session.speaker_name,
                        "recorded_at": session.recorded_at,
                    } if session is not None else None
                ),
                "headcount": headcount_payload,
                "catering_order": order_payload,
            })
        if booking.booking_status == "RELEASED":
            verdict = "RELEASED"
        elif findings:
            verdict = "INCOMPLETE"
        else:
            verdict = "COMPLETE"
        return {
            "booking": self._booking_out(booking),
            "verdict": verdict,
            "findings": findings,
            "lines": line_payloads,
        }

    # -------------------------------------------------------------- serializers
    def _room_out(self, room: Room) -> dict:
        return {
            "room_code": room.room_code,
            "name": room.name,
            "room_kind": room.room_kind,
            "capacity": room.capacity,
            "step_free": room.step_free,
            "wheelchair_spaces": room.wheelchair_spaces,
            "interpreter_equipment": room.interpreter_equipment,
            "reservable": room.reservable,
            "active": room.active,
            "delivery_address": room.delivery_address.model_dump(),
        }

    def _hold_out(self, hold: Hold) -> dict:
        return {
            "hold_reference": hold.hold_reference,
            "hold_kind": hold.hold_kind,
            "room_code": hold.room_code,
            "room_name": hold.room_name,
            "local_date": hold.local_date,
            "start_local_time": hold.start_local_time,
            "end_local_time": hold.end_local_time,
            "time_zone": hold.time_zone,
            "start_at_utc": hold.start_at_utc,
            "end_at_utc": hold.end_at_utc,
            "quantity": hold.quantity,
            "meeting_kind": hold.meeting_kind,
            "visit_reference": hold.visit_reference,
            "status": hold.status,
            "last_reason_code": hold.last_reason_code,
            "created_at": hold.created_at,
            "updated_at": hold.updated_at,
        }

    def _line_out(self, line: BookingLine) -> dict:
        return {
            "line_number": line.line_number,
            "line_kind": line.line_kind,
            "room_code": line.room_code,
            "room_name": line.room_name,
            "local_date": line.local_date,
            "start_local_time": line.start_local_time,
            "end_local_time": line.end_local_time,
            "start_at_utc": line.start_at_utc,
            "end_at_utc": line.end_at_utc,
            "quantity": line.quantity,
            "meeting_kind": line.meeting_kind,
            "delivery_address": line.delivery_address.model_dump() if line.delivery_address else None,
            "step_free": line.step_free,
            "wheelchair_spaces": line.wheelchair_spaces,
        }

    def _version_out(self, version: BookingVersion) -> dict:
        return {
            "version_number": version.version_number,
            "change_type": version.change_type,
            "reason_code": version.reason_code,
            "supersedes_version_number": version.supersedes_version_number,
            "change_note": version.change_note,
            "recorded_at": version.recorded_at,
            "lines": [self._line_out(line) for line in version.lines],
        }

    def _booking_out(self, booking: Booking) -> dict:
        return {
            "booking_reference": booking.booking_reference,
            "visit_reference": booking.visit_reference,
            "visit_version_number": booking.visit_version_number,
            "accessibility_code": booking.accessibility_code,
            "booking_status": booking.booking_status,
            "current_version_number": booking.current_version_number,
            "created_at": booking.created_at,
            "released_at": booking.released_at,
            "release_reason_code": booking.release_reason_code,
        }

    def _session_mirror_out(self, row: SessionRecordMirror) -> dict:
        return {
            "mirror_id": row.mirror_id,
            "booking_reference": row.booking_reference,
            "session_reference": row.session_reference,
            "schedule_version_number": row.schedule_version_number,
            "meeting_kind": row.meeting_kind,
            "local_date": row.local_date,
            "start_local_time": row.start_local_time,
            "end_local_time": row.end_local_time,
            "room_code": row.room_code,
            "room_name": row.room_name,
            "visit_reference": row.visit_reference,
            "title": row.title,
            "speaker_name": row.speaker_name,
            "status": row.status,
            "superseded_by": row.superseded_by,
            "recorded_at": row.recorded_at,
            "void_reason_code": row.void_reason_code,
            "voided_at": row.voided_at,
        }

    def _headcount_mirror_out(self, row: HeadcountMirror) -> dict:
        return {
            "mirror_id": row.mirror_id,
            "booking_reference": row.booking_reference,
            "meeting_kind": row.meeting_kind,
            "session_reference": row.session_reference,
            "headcount_confirmation_reference": row.headcount_confirmation_reference,
            "confirmed_count": row.confirmed_count,
            "as_of_local": row.as_of_local,
            "participants": [participant.model_dump() for participant in row.participants],
            "status": row.status,
            "superseded_by": row.superseded_by,
            "recorded_at": row.recorded_at,
            "void_reason_code": row.void_reason_code,
            "voided_at": row.voided_at,
        }

    def _catering_mirror_out(self, row: CateringOrderMirror) -> dict:
        return {
            "mirror_id": row.mirror_id,
            "booking_reference": row.booking_reference,
            "meeting_kind": row.meeting_kind,
            "catering_order_reference": row.catering_order_reference,
            "order_status": row.order_status,
            "service_local_date": row.service_local_date,
            "service_local_time": row.service_local_time,
            "delivery_room_code": row.delivery_room_code,
            "delivery_address": row.delivery_address,
            "lunch_count": row.lunch_count,
            "dietary_lines": [line.model_dump() for line in row.dietary_lines],
            "status": row.status,
            "superseded_by": row.superseded_by,
            "recorded_at": row.recorded_at,
            "void_reason_code": row.void_reason_code,
            "voided_at": row.voided_at,
        }

    def _current_mirror(self, collection: dict, booking_reference: str, meeting_kind: str):
        """The most recently recorded CURRENT mirror for this booking and meeting kind."""
        current = None
        for row in collection.values():
            if (
                row.booking_reference == booking_reference
                and row.meeting_kind == meeting_kind
                and row.status == "CURRENT"
            ):
                current = row
        return current


DATABASE_SCHEMA = [
    DeliveryAddress,
    Room,
    Hold,
    BookingLine,
    BookingVersion,
    Booking,
    Participant,
    DietaryLine,
    SessionRecordMirror,
    HeadcountMirror,
    CateringOrderMirror,
    BookingEvent,
    VenueBookState,
]

TOOL_CLASS = VenueBook
