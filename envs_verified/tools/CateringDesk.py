"""CateringDesk: the caterer's order desk for Kettler Hall deliveries at the 2026
Watershed Practice Forum.

The order coordinator records reads of the venue's room booking, the registration
desk's headcount confirmation and the speaker's visit, then records, checks,
accepts, declines, revises, withdraws and delivers numbered catering orders for the
Room 214 roundtable lunch.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

TIME_ZONE = "America/Indiana/Indianapolis"
LOCAL_OFFSET = timezone(timedelta(hours=-4))
FORUM_NAME = "2026 Watershed Practice Forum"
FORUM_VENUE = "Kettler Hall, Bloomington, Indiana, USA"
LEAD_TIME_HOURS = 48
DELIVERY_TOLERANCE_MINUTES = 15

DIETARY_CODES = ["NONE", "VEGETARIAN", "VEGAN", "GLUTEN_FREE", "NUT_FREE"]
ACCESSIBILITY_CODES = ["NONE", "STEP_FREE", "WHEELCHAIR_SPACE", "SIGN_INTERPRETER"]
MEETING_KINDS = ["KEYNOTE", "ROUNDTABLE", "BRIEFING"]
PARTICIPANT_ROLES = ["SPEAKER", "PANELIST", "INVITEE", "STAFF", "PRESS"]
ORDER_STATUSES = ["RECORDED", "CONFIRMED", "DECLINED", "WITHDRAWN", "DELIVERED"]
DECLINE_REASON_CODES = [
    "COUNT_MISMATCH",
    "SERVICE_TIME_OUTSIDE_WINDOW",
    "ADDRESS_MISMATCH",
    "ROOM_NOT_CONFIRMED",
    "HEADCOUNT_NOT_CONFIRMED",
    "LEAD_TIME_INSUFFICIENT",
    "CAPACITY_EXCEEDED",
    "MENU_UNAVAILABLE",
    "DIETARY_UNSUPPORTED",
    "DUPLICATE_ORDER",
    "WRONG_REFERENCE",
]
REVISION_REASON_CODES = [
    "HEADCOUNT_REVISED",
    "DIETARY_CHANGED",
    "SPEAKER_REQUIREMENT_CHANGED",
    "SERVICE_TIME_CHANGED",
    "ADDRESS_CORRECTION",
    "MENU_CHANGED",
    "ROOM_CHANGED",
]
WITHDRAW_REASON_CODES = [
    "ROOM_RELEASED",
    "SESSION_CANCELLED",
    "WRONG_REFERENCE",
    "SUPERSEDED_BY_REPLACEMENT",
    "ORDER_NO_LONGER_REQUIRED",
]
DISCREPANCY_CODES = [
    "SHORT_MEALS",
    "EXTRA_MEALS",
    "LATE_DELIVERY",
    "EARLY_DELIVERY",
    "WRONG_ROOM",
    "WRONG_ADDRESS",
    "MISSING_DIETARY_LINE",
    "CONDITION_ISSUE",
]
READ_VOID_REASON_CODES = [
    "WRONG_REFERENCE",
    "WRONG_RECORD",
    "MISKEYED_VALUES",
    "DUPLICATE_READ",
]
DELIVERY_VOID_REASON_CODES = [
    "WRONG_ORDER",
    "WRONG_DAY",
    "DUPLICATE_RECORD",
    "MISKEYED_VALUES",
]
AGREEMENT_FINDING_CODES = [
    "ROOM_BOOKING_MISSING",
    "ROOM_NOT_CONFIRMED",
    "HEADCOUNT_MISSING",
    "HEADCOUNT_NOT_CONFIRMED",
    "SPEAKER_VISIT_MISSING",
    "SESSION_MISMATCH",
    "COUNT_MISMATCH",
    "SERVICE_TIME_OUTSIDE_WINDOW",
    "ADDRESS_MISMATCH",
    "ROOM_MISMATCH",
    "CAPACITY_EXCEEDED",
    "LEAD_TIME_INSUFFICIENT",
    "DIETARY_COVERAGE_MISSING",
    "DIETARY_OVERCOUNT",
]
EVENT_KINDS = [
    "MIRROR_RECORDED",
    "MIRROR_VOIDED",
    "ORDER_RECORDED",
    "ORDER_CHECKED",
    "ORDER_ACCEPTED",
    "ORDER_DECLINED",
    "ORDER_REVISED",
    "ORDER_WITHDRAWN",
    "DELIVERY_RECORDED",
    "DELIVERY_CORRECTED",
    "DELIVERY_VOIDED",
]
REFERENCE_TYPES = ["ROOM_BOOKING", "HEADCOUNT_CONFIRMATION", "SPEAKER_VISIT"]

DietaryCode = Literal["NONE", "VEGETARIAN", "VEGAN", "GLUTEN_FREE", "NUT_FREE"]
AccessibilityCode = Literal["NONE", "STEP_FREE", "WHEELCHAIR_SPACE", "SIGN_INTERPRETER"]
MeetingKind = Literal["KEYNOTE", "ROUNDTABLE", "BRIEFING"]
ParticipantRole = Literal["SPEAKER", "PANELIST", "INVITEE", "STAFF", "PRESS"]
OrderStatus = Literal["RECORDED", "CONFIRMED", "DECLINED", "WITHDRAWN", "DELIVERED"]
BookingStatus = Literal["CONFIRMED", "REVISED", "RELEASED"]
ConfirmationStatus = Literal["CURRENT", "SUPERSEDED"]
DeliveryStatus = Literal["RECORDED", "CORRECTED", "VOIDED"]
CheckTrigger = Literal["RECORDED", "ACCEPT", "DECLINE", "REVISION"]
CheckResult = Literal["AGREE", "DISAGREE"]
ReferenceType = Literal["ROOM_BOOKING", "HEADCOUNT_CONFIRMATION", "SPEAKER_VISIT"]
EventKind = Literal[
    "MIRROR_RECORDED",
    "MIRROR_VOIDED",
    "ORDER_RECORDED",
    "ORDER_CHECKED",
    "ORDER_ACCEPTED",
    "ORDER_DECLINED",
    "ORDER_REVISED",
    "ORDER_WITHDRAWN",
    "DELIVERY_RECORDED",
    "DELIVERY_CORRECTED",
    "DELIVERY_VOIDED",
]


class BookingWindow(BaseModel):
    local_date: str = Field(description="Local service date, YYYY-MM-DD.")
    start_local_time: str = Field(description="Window start, 24-hour HH:MM.")
    end_local_time: str = Field(description="Window end, 24-hour HH:MM.")
    quantity: int = Field(ge=1, description="Places held on this window line.")


class Participant(BaseModel):
    participant_reference: str = Field(description="Participant row identifier.")
    display_name: str = Field(description="Participant display name.")
    role: ParticipantRole = Field(description="Participant role.")
    dietary_code: DietaryCode = Field(description="Participant dietary code.")
    accessibility_code: AccessibilityCode = Field(description="Participant accessibility code.")


class DietaryLine(BaseModel):
    dietary_code: DietaryCode = Field(description="Dietary code for the meal line.")
    quantity: int = Field(ge=0, description="Meals on this line.")


class Finding(BaseModel):
    code: str = Field(description="Agreement finding code.")
    blocking: bool = Field(description="True when the finding blocks acceptance and delivery.")
    detail: str = Field(description="Human readable explanation.")


class RoomBookingMirror(BaseModel):
    mirror_read_id: str
    booking_reference: str
    booking_version_number: int
    booking_status: BookingStatus
    room_code: str
    room_name: str
    delivery_address: str
    capacity: int = Field(ge=0)
    windows: List[BookingWindow] = Field(default_factory=list)
    time_zone: str = TIME_ZONE
    received_at: str
    superseded_by: Optional[str] = None
    is_voided: bool = False
    void_reason_code: Optional[str] = None
    void_note: Optional[str] = None
    voided_at: Optional[str] = None


class HeadcountMirror(BaseModel):
    mirror_read_id: str
    headcount_confirmation_reference: str
    session_reference: str
    meeting_kind: MeetingKind
    confirmed_count: int = Field(ge=0)
    as_of_local: str
    participants: List[Participant] = Field(default_factory=list)
    received_at: str
    status: ConfirmationStatus = "CURRENT"
    superseded_by: Optional[str] = None
    is_voided: bool = False
    void_reason_code: Optional[str] = None
    void_note: Optional[str] = None
    voided_at: Optional[str] = None


class SpeakerVisitMirror(BaseModel):
    mirror_read_id: str
    visit_reference: str
    version_number: int
    speaker_display_name: str
    dietary_code: DietaryCode
    accessibility_code: AccessibilityCode
    meeting_kinds: List[MeetingKind] = Field(default_factory=list)
    received_at: str
    superseded_by: Optional[str] = None
    is_voided: bool = False
    void_reason_code: Optional[str] = None
    void_note: Optional[str] = None
    voided_at: Optional[str] = None


class CateringOrderVersion(BaseModel):
    version_key: str
    catering_order_reference: str
    version_number: int
    supersedes_version_number: Optional[int] = None
    recorded_at: str
    service_local_date: str
    service_local_time: str
    delivery_room_code: str
    delivery_address: str
    lunch_count: int = Field(ge=1)
    dietary_lines: List[DietaryLine] = Field(default_factory=list)
    menu_title: Optional[str] = None
    note: Optional[str] = None
    change_reason_code: Optional[str] = None
    checked_booking_version_number: Optional[int] = None
    checked_headcount_confirmation_reference: Optional[str] = None
    checked_visit_version_number: Optional[int] = None


class OrderCheck(BaseModel):
    check_id: str
    catering_order_reference: str
    version_number: int
    check_trigger: CheckTrigger
    checked_at: str
    booking_version_number: Optional[int] = None
    headcount_confirmation_reference: Optional[str] = None
    visit_version_number: Optional[int] = None
    findings: List[Finding] = Field(default_factory=list)
    result: CheckResult


class DeliveryRecord(BaseModel):
    delivery_reference: str
    catering_order_reference: str
    order_version_number: int
    service_local_date: str
    delivered_local_time: str
    delivered_count: int = Field(ge=0)
    delivered_dietary_lines: List[DietaryLine] = Field(default_factory=list)
    received_by_name: str
    discrepancy_codes: List[str] = Field(default_factory=list)
    condition_note: Optional[str] = None
    status: DeliveryStatus = "RECORDED"
    corrects_delivery_reference: Optional[str] = None
    superseded_by: Optional[str] = None
    recorded_at: str
    void_reason_code: Optional[str] = None
    void_note: Optional[str] = None
    voided_at: Optional[str] = None


class CateringOrder(BaseModel):
    catering_order_reference: str
    booking_reference: str
    headcount_confirmation_reference: str
    speaker_visit_reference: str
    session_reference: str
    meeting_kind: MeetingKind
    order_status: OrderStatus
    current_version_number: int = 1
    created_at: str
    decided_at: Optional[str] = None
    decline_reason_codes: List[str] = Field(default_factory=list)
    decline_note: Optional[str] = None
    withdrawn_reason_code: Optional[str] = None
    withdrawn_at: Optional[str] = None
    withdrawn_note: Optional[str] = None
    delivery_reference: Optional[str] = None
    replaces_order_reference: Optional[str] = None


class OrderEvent(BaseModel):
    event_id: str
    event_kind: EventKind
    catering_order_reference: Optional[str] = None
    mirror_read_id: Optional[str] = None
    reference: Optional[str] = None
    version_number: Optional[int] = None
    reason_code: Optional[str] = None
    note: Optional[str] = None
    changed_fields: List[str] = Field(default_factory=list)
    occurred_at: str


class CateringDeskState(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    room_booking_seq: int = 0
    headcount_seq: int = 0
    visit_seq: int = 0
    order_seq: int = 0
    check_seq: int = 0
    delivery_seq: int = 0
    event_seq: int = 0
    room_bookings: Dict[str, RoomBookingMirror] = Field(default_factory=dict)
    headcounts: Dict[str, HeadcountMirror] = Field(default_factory=dict)
    visits: Dict[str, SpeakerVisitMirror] = Field(default_factory=dict)
    orders: Dict[str, CateringOrder] = Field(default_factory=dict)
    order_versions: Dict[str, CateringOrderVersion] = Field(default_factory=dict)
    checks: Dict[str, OrderCheck] = Field(default_factory=dict)
    deliveries: Dict[str, DeliveryRecord] = Field(default_factory=dict)
    events: Dict[str, OrderEvent] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    BookingWindow,
    Participant,
    DietaryLine,
    Finding,
    RoomBookingMirror,
    HeadcountMirror,
    SpeakerVisitMirror,
    CateringOrderVersion,
    OrderCheck,
    DeliveryRecord,
    CateringOrder,
    OrderEvent,
    CateringDeskState,
]

AUTHORING_POLICY = {
    "seed": [
        "/room_bookings",
        "/headcounts",
        "/visits",
        "/orders",
        "/order_versions",
        "/checks",
        "/deliveries",
        "/events",
    ],
    "advance": [
        "/deliveries",
    ],
    "protected": [
        "/orders/*/catering_order_reference",
        "/order_versions/*/version_number",
        "/checks/*/check_id",
        "/deliveries/*/delivery_reference",
        "/events/*/event_id",
    ],
    "collections": {
        "/room_bookings": {
            "key": "mirror_read_id",
            "counter": "/room_booking_seq",
            "counter_prefix": "RBR-",
        },
        "/headcounts": {
            "key": "mirror_read_id",
            "counter": "/headcount_seq",
            "counter_prefix": "HCR-",
        },
        "/visits": {
            "key": "mirror_read_id",
            "counter": "/visit_seq",
            "counter_prefix": "SVR-",
        },
        "/orders": {
            "key": "catering_order_reference",
            "counter": "/order_seq",
            "counter_prefix": "CAT-2026-",
        },
        "/order_versions": {"key": "version_key"},
        "/checks": {
            "key": "check_id",
            "counter": "/check_seq",
            "counter_prefix": "CHK-",
        },
        "/deliveries": {
            "key": "delivery_reference",
            "counter": "/delivery_seq",
            "counter_prefix": "DLV-2026-",
        },
        "/events": {
            "key": "event_id",
            "counter": "/event_seq",
            "counter_prefix": "EVT-",
        },
    },
}


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------


def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("timestamp must carry an offset")
    return parsed


def _local_wall(instant: datetime) -> datetime:
    return instant.astimezone(LOCAL_OFFSET)


def _local_iso(instant: datetime) -> str:
    return _local_wall(instant).isoformat()


def _utc_iso(instant: datetime) -> str:
    return instant.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _iso_date(value: str) -> date:
    if not isinstance(value, str):
        raise ValueError("date must be a string in YYYY-MM-DD form")
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("date must be YYYY-MM-DD")
    return parsed


def _clock_time(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("time must be a string in HH:MM form")
    parts = value.split(":")
    if len(parts) != 2 or len(parts[0]) != 2 or len(parts[1]) != 2:
        raise ValueError("time must be HH:MM")
    if not (parts[0].isdigit() and parts[1].isdigit()):
        raise ValueError("time must be HH:MM")
    hour, minute = int(parts[0]), int(parts[1])
    if hour > 23 or minute > 59:
        raise ValueError("time must be a valid 24-hour clock time")
    return f"{hour:02d}:{minute:02d}"


def _local_instant(local_date: str, local_time: str) -> datetime:
    parsed_date = _iso_date(local_date)
    clock = _clock_time(local_time)
    hour, minute = int(clock[0:2]), int(clock[3:5])
    return datetime(
        parsed_date.year, parsed_date.month, parsed_date.day, hour, minute, tzinfo=LOCAL_OFFSET
    )


def _normalize_address(value: str) -> str:
    return " ".join(value.split())


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits."""
    before_orders = before.get("orders", {}) or {}
    after_orders = after.get("orders", {}) or {}
    after_versions = after.get("order_versions", {}) or {}
    after_checks = after.get("checks", {}) or {}
    after_deliveries = after.get("deliveries", {}) or {}
    after_bookings = after.get("room_bookings", {}) or {}
    after_headcounts = after.get("headcounts", {}) or {}

    for reference, order in after_orders.items():
        if order.get("catering_order_reference") != reference:
            raise ValueError(
                f"order {reference}: field catering_order_reference must equal the row key"
            )
        if reference in before_orders and mode == "advance":
            old = before_orders[reference]
            for field in (
                "booking_reference",
                "headcount_confirmation_reference",
                "session_reference",
                "meeting_kind",
                "created_at",
            ):
                if old.get(field) != order.get(field):
                    raise ValueError(
                        f"order {reference}: field {field} is immutable; accepted value "
                        f"{old.get(field)!r}"
                    )

    for key, version in after_versions.items():
        if version.get("version_key") != key:
            raise ValueError(
                f"order version {key}: field version_key must equal the row key"
            )
        owner = after_orders.get(version.get("catering_order_reference"))
        if owner is None:
            raise ValueError(
                f"order version {key}: field catering_order_reference "
                f"{version.get('catering_order_reference')!r} names no order; accepted values are "
                f"{sorted(after_orders)}"
            )
        if version.get("checked_headcount_confirmation_reference"):
            reference = version["checked_headcount_confirmation_reference"]
            if not any(
                row.get("headcount_confirmation_reference") == reference
                for row in after_headcounts.values()
            ):
                raise ValueError(
                    f"order version {key}: field checked_headcount_confirmation_reference "
                    f"{reference!r} names no recorded headcount read; record the read first"
                )

    for key, check in after_checks.items():
        if check.get("catering_order_reference") not in after_orders:
            raise ValueError(
                f"order check {key}: field catering_order_reference "
                f"{check.get('catering_order_reference')!r} names no order"
            )

    for key, delivery in after_deliveries.items():
        order = after_orders.get(delivery.get("catering_order_reference"))
        if order is None:
            raise ValueError(
                f"delivery {key}: field catering_order_reference "
                f"{delivery.get('catering_order_reference')!r} names no order"
            )
        if delivery.get("service_local_date") is None:
            raise ValueError(f"delivery {key}: field service_local_date is required")

    for reference, booking in after_bookings.items():
        if not booking.get("windows"):
            raise ValueError(
                f"room booking read {reference}: field windows must contain at least one line"
            )


class CateringDesk:
    def __init__(self, config: dict):
        self.config = CateringDeskState(**config)

    # ------------------------------------------------------------------
    # internal helpers
    # ------------------------------------------------------------------

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _now_utc(self) -> str:
        return _utc_iso(self._now())

    def _log(
        self,
        event_kind: str,
        catering_order_reference: Optional[str] = None,
        mirror_read_id: Optional[str] = None,
        reference: Optional[str] = None,
        version_number: Optional[int] = None,
        reason_code: Optional[str] = None,
        note: Optional[str] = None,
        changed_fields: Optional[List[str]] = None,
    ) -> None:
        seq = self.config.event_seq + 1
        event_id = f"EVT-{seq:04d}"
        self.config.event_seq = seq
        self.config.events[event_id] = OrderEvent(
            event_id=event_id,
            event_kind=event_kind,
            catering_order_reference=catering_order_reference,
            mirror_read_id=mirror_read_id,
            reference=reference,
            version_number=version_number,
            reason_code=reason_code,
            note=note,
            changed_fields=changed_fields or [],
            occurred_at=self._now_utc(),
        )

    def _current_booking(self, booking_reference: str) -> Optional[RoomBookingMirror]:
        latest: Optional[RoomBookingMirror] = None
        for read in self.config.room_bookings.values():
            if read.booking_reference != booking_reference:
                continue
            if read.is_voided or read.superseded_by is not None:
                continue
            if latest is None or read.booking_version_number > latest.booking_version_number:
                latest = read
        return latest

    def _current_confirmation(self, session_reference: str) -> Optional[HeadcountMirror]:
        latest: Optional[HeadcountMirror] = None
        for read in self.config.headcounts.values():
            if read.session_reference != session_reference:
                continue
            if read.is_voided or read.status != "CURRENT" or read.superseded_by is not None:
                continue
            if latest is None or read.mirror_read_id > latest.mirror_read_id:
                latest = read
        return latest

    def _confirmation_by_reference(self, reference: str) -> Optional[HeadcountMirror]:
        latest: Optional[HeadcountMirror] = None
        for read in self.config.headcounts.values():
            if read.headcount_confirmation_reference != reference:
                continue
            if read.is_voided or read.status != "CURRENT" or read.superseded_by is not None:
                continue
            if latest is None or read.mirror_read_id > latest.mirror_read_id:
                latest = read
        return latest

    def _current_visit(self, visit_reference: str) -> Optional[SpeakerVisitMirror]:
        latest: Optional[SpeakerVisitMirror] = None
        for read in self.config.visits.values():
            if read.visit_reference != visit_reference:
                continue
            if read.is_voided or read.superseded_by is not None:
                continue
            if latest is None or read.version_number > latest.version_number:
                latest = read
        return latest

    def _version(self, reference: str, number: int) -> Optional[CateringOrderVersion]:
        return self.config.order_versions.get(f"{reference}#{number}")

    def _current_version(self, order: CateringOrder) -> CateringOrderVersion:
        version = self._version(order.catering_order_reference, order.current_version_number)
        assert version is not None
        return version

    def _order_versions(self, reference: str) -> List[CateringOrderVersion]:
        rows = [v for v in self.config.order_versions.values() if v.catering_order_reference == reference]
        rows.sort(key=lambda v: v.version_number, reverse=True)
        return rows

    def _order_checks(self, reference: str) -> List[OrderCheck]:
        rows = [c for c in self.config.checks.values() if c.catering_order_reference == reference]
        rows.sort(key=lambda c: c.check_id)
        return rows

    def _order_deliveries(self, reference: str) -> List[DeliveryRecord]:
        rows = [d for d in self.config.deliveries.values() if d.catering_order_reference == reference]
        rows.sort(key=lambda d: d.delivery_reference)
        return rows

    def _competing_orders(
        self, booking_reference: str, service_local_date: str, exclude_reference: str
    ) -> List[tuple[str, int]]:
        """Other live orders holding meals on the same booking and service date."""
        rows: List[tuple[str, int]] = []
        for order in self.config.orders.values():
            if order.booking_reference != booking_reference:
                continue
            if order.catering_order_reference == exclude_reference:
                continue
            if order.order_status not in ("RECORDED", "CONFIRMED"):
                continue
            version = self._version(order.catering_order_reference, order.current_version_number)
            if version is None:
                continue
            if version.service_local_date != service_local_date:
                continue
            rows.append((order.catering_order_reference, version.lunch_count))
        rows.sort()
        return rows

    # ------------------------------------------------------------------
    # agreement evaluation
    # ------------------------------------------------------------------

    def _evaluate(
        self,
        order: CateringOrder,
        version: CateringOrderVersion,
        trigger: str,
        enforce_lead_time: bool = True,
    ) -> tuple[List[Finding], Optional[RoomBookingMirror], Optional[HeadcountMirror], Optional[SpeakerVisitMirror]]:
        findings: List[Finding] = []
        booking = self._current_booking(order.booking_reference)
        confirmation = self._current_confirmation(order.session_reference)
        visit = self._current_visit(order.speaker_visit_reference)

        if booking is None:
            findings.append(
                Finding(
                    code="ROOM_BOOKING_MISSING",
                    blocking=True,
                    detail=f"No live room booking read for {order.booking_reference}.",
                )
            )
        else:
            if booking.booking_status != "CONFIRMED":
                findings.append(
                    Finding(
                        code="ROOM_NOT_CONFIRMED",
                        blocking=True,
                        detail=(
                            f"Room booking {booking.booking_reference} v{booking.booking_version_number} "
                            f"is {booking.booking_status}; only CONFIRMED supports an order."
                        ),
                    )
                )
            matched = None
            for window in booking.windows:
                if window.local_date == version.service_local_date:
                    matched = window
                    break
            if matched is None:
                findings.append(
                    Finding(
                        code="SERVICE_TIME_OUTSIDE_WINDOW",
                        blocking=True,
                        detail=(
                            f"No booked window on {version.service_local_date} for "
                            f"{booking.booking_reference}; the service date must equal a booked date."
                        ),
                    )
                )
            else:
                if not (matched.start_local_time <= version.service_local_time <= matched.end_local_time):
                    findings.append(
                        Finding(
                            code="SERVICE_TIME_OUTSIDE_WINDOW",
                            blocking=True,
                            detail=(
                                f"Service {version.service_local_date} {version.service_local_time} is outside "
                                f"the booked window {matched.start_local_time}-{matched.end_local_time}."
                            ),
                        )
                    )
                # The order under evaluation is always excluded here, so its own meals are
                # counted exactly once (as the candidate version's lunch_count below).
                competing = self._competing_orders(
                    order.booking_reference,
                    version.service_local_date,
                    order.catering_order_reference,
                )
                committed = sum(count for _reference, count in competing)
                if committed + version.lunch_count > matched.quantity:
                    others = (
                        ", ".join(f"{reference} ({count})" for reference, count in competing)
                        or "no other live orders"
                    )
                    findings.append(
                        Finding(
                            code="CAPACITY_EXCEEDED",
                            blocking=True,
                            detail=(
                                f"{version.lunch_count} meals for this order plus {committed} meals "
                                f"committed by {others} exceed the {matched.quantity} places held on "
                                f"{version.service_local_date}."
                            ),
                        )
                    )
            if _normalize_address(version.delivery_address) != _normalize_address(booking.delivery_address):
                findings.append(
                    Finding(
                        code="ADDRESS_MISMATCH",
                        blocking=True,
                        detail=(
                            f"Order address {version.delivery_address!r} does not match the booked address "
                            f"{booking.delivery_address!r}."
                        ),
                    )
                )
            if version.delivery_room_code != booking.room_code:
                findings.append(
                    Finding(
                        code="ROOM_MISMATCH",
                        blocking=True,
                        detail=(
                            f"Order room {version.delivery_room_code!r} does not match the booked room "
                            f"{booking.room_code!r}."
                        ),
                    )
                )

        if confirmation is None:
            findings.append(
                Finding(
                    code="HEADCOUNT_MISSING",
                    blocking=True,
                    detail=(
                        f"No CURRENT headcount confirmation for {order.session_reference}; "
                        f"the caterer orders against no other number."
                    ),
                )
            )
        else:
            if (
                confirmation.session_reference != order.session_reference
                or confirmation.meeting_kind != order.meeting_kind
            ):
                findings.append(
                    Finding(
                        code="SESSION_MISMATCH",
                        blocking=True,
                        detail=(
                            f"Confirmation {confirmation.headcount_confirmation_reference} covers "
                            f"{confirmation.session_reference}/{confirmation.meeting_kind}, not "
                            f"{order.session_reference}/{order.meeting_kind}."
                        ),
                    )
                )
            if version.lunch_count != confirmation.confirmed_count:
                findings.append(
                    Finding(
                        code="COUNT_MISMATCH",
                        blocking=True,
                        detail=(
                            f"Order lunch_count {version.lunch_count} does not equal confirmed_count "
                            f"{confirmation.confirmed_count}."
                        ),
                    )
                )

        if visit is None:
            findings.append(
                Finding(
                    code="SPEAKER_VISIT_MISSING",
                    blocking=True,
                    detail=f"No live speaker visit read for {order.speaker_visit_reference}.",
                )
            )

        # dietary coverage
        needed: List[str] = []
        if confirmation is not None:
            for row in confirmation.participants:
                if row.dietary_code != "NONE" and row.dietary_code not in needed:
                    needed.append(row.dietary_code)
        if visit is not None and visit.dietary_code != "NONE" and visit.dietary_code not in needed:
            needed.append(visit.dietary_code)
        supplied = {line.dietary_code: line.quantity for line in version.dietary_lines}
        for code in needed:
            if supplied.get(code, 0) < 1:
                findings.append(
                    Finding(
                        code="DIETARY_COVERAGE_MISSING",
                        blocking=True,
                        detail=f"Dietary code {code} is needed but no line carries at least 1 meal.",
                    )
                )
        total_lines = sum(line.quantity for line in version.dietary_lines)
        if total_lines > version.lunch_count:
            findings.append(
                Finding(
                    code="DIETARY_OVERCOUNT",
                    blocking=True,
                    detail=(
                        f"Dietary line quantities total {total_lines}, above lunch_count "
                        f"{version.lunch_count}."
                    ),
                )
            )

        # temporal: lead time (skipped when recording what already happened)
        try:
            service = _local_instant(version.service_local_date, version.service_local_time)
        except ValueError:
            service = None
        if service is not None and enforce_lead_time:
            now = self._now()
            if service <= now:
                findings.append(
                    Finding(
                        code="LEAD_TIME_INSUFFICIENT",
                        blocking=True,
                        detail=(
                            f"Service instant {version.service_local_date} {version.service_local_time} "
                            f"is not after the current instant {_local_iso(now)}."
                        ),
                    )
                )
            elif service - now < timedelta(hours=LEAD_TIME_HOURS):
                findings.append(
                    Finding(
                        code="LEAD_TIME_INSUFFICIENT",
                        blocking=True,
                        detail=(
                            f"Service instant is less than the {LEAD_TIME_HOURS}-hour lead time before "
                            f"service (now {_local_iso(now)})."
                        ),
                    )
                )

        # stale basis
        if booking is not None and version.checked_booking_version_number is not None:
            if booking.booking_version_number != version.checked_booking_version_number:
                findings.append(
                    Finding(
                        code="ROOM_NOT_CONFIRMED",
                        blocking=True,
                        detail=(
                            f"Basis stale: order was checked against booking "
                            f"{order.booking_reference} v{version.checked_booking_version_number}; "
                            f"the current read is v{booking.booking_version_number}. Re-check, revise or "
                            f"withdraw."
                        ),
                    )
                )
        if confirmation is not None and version.checked_headcount_confirmation_reference is not None:
            if (
                confirmation.headcount_confirmation_reference
                != version.checked_headcount_confirmation_reference
            ):
                findings.append(
                    Finding(
                        code="HEADCOUNT_NOT_CONFIRMED",
                        blocking=True,
                        detail=(
                            f"Basis stale: order was checked against "
                            f"{version.checked_headcount_confirmation_reference}; the current confirmation for "
                            f"{order.session_reference} is "
                            f"{confirmation.headcount_confirmation_reference}."
                        ),
                    )
                )
        if visit is not None and version.checked_visit_version_number is not None:
            checked_visit = None
            for read in self.config.visits.values():
                if (
                    read.visit_reference == order.speaker_visit_reference
                    and read.version_number == version.checked_visit_version_number
                ):
                    checked_visit = read
                    break
            checked_dietary = checked_visit.dietary_code if checked_visit is not None else None
            if visit.version_number != version.checked_visit_version_number and (
                checked_dietary is None or checked_dietary != visit.dietary_code
            ):
                findings.append(
                    Finding(
                        code="SPEAKER_VISIT_MISSING",
                        blocking=True,
                        detail=(
                            f"Basis stale: the speaker visit {order.speaker_visit_reference} moved to "
                            f"v{visit.version_number} with dietary_code {visit.dietary_code}, different from "
                            f"the checked v{version.checked_visit_version_number} ({checked_dietary})."
                        ),
                    )
                )
        return findings, booking, confirmation, visit

    def _store_check(
        self,
        order: CateringOrder,
        version: CateringOrderVersion,
        trigger: str,
        findings: List[Finding],
        booking: Optional[RoomBookingMirror],
        confirmation: Optional[HeadcountMirror],
        visit: Optional[SpeakerVisitMirror],
    ) -> OrderCheck:
        seq = self.config.check_seq + 1
        check_id = f"CHK-{seq:04d}"
        self.config.check_seq = seq
        check = OrderCheck(
            check_id=check_id,
            catering_order_reference=order.catering_order_reference,
            version_number=version.version_number,
            check_trigger=trigger,
            checked_at=self._now_utc(),
            booking_version_number=booking.booking_version_number if booking else None,
            headcount_confirmation_reference=(
                confirmation.headcount_confirmation_reference if confirmation else None
            ),
            visit_version_number=visit.version_number if visit else None,
            findings=findings,
            result="AGREE" if not any(f.blocking for f in findings) else "DISAGREE",
        )
        self.config.checks[check_id] = check
        self._log(
            "ORDER_CHECKED",
            catering_order_reference=order.catering_order_reference,
            version_number=version.version_number,
            reason_code=trigger,
            changed_fields=["checks"],
        )
        return check

    # ------------------------------------------------------------------
    # reference data and discovery
    # ------------------------------------------------------------------

    @tool
    def get_reference_data(self) -> dict:
        """Return the closed code sets, forum context, local clock and agreement constants.

        Read-only. Call this before recording any read, order or delivery so no value is
        keyed from a guessed code.

        Returns:
            dict: the local time zone and current instant in local and UTC form, the forum
            context, every closed code catalogue, the agreement finding codes, and the
            lead-time policy constant in hours.
        """
        now = self._now()
        return {
            "time_zone": TIME_ZONE,
            "current_time": _local_iso(now),
            "current_time_utc": _utc_iso(now),
            "forum": {
                "name": FORUM_NAME,
                "venue": FORUM_VENUE,
                "dates": ["2026-08-06", "2026-08-07"],
                "currency": "USD",
            },
            "dietary_codes": DIETARY_CODES,
            "accessibility_codes": ACCESSIBILITY_CODES,
            "meeting_kinds": MEETING_KINDS,
            "participant_roles": PARTICIPANT_ROLES,
            "order_statuses": ORDER_STATUSES,
            "decline_reason_codes": DECLINE_REASON_CODES,
            "revision_reason_codes": REVISION_REASON_CODES,
            "withdraw_reason_codes": WITHDRAW_REASON_CODES,
            "discrepancy_codes": DISCREPANCY_CODES,
            "read_void_reason_codes": READ_VOID_REASON_CODES,
            "delivery_void_reason_codes": DELIVERY_VOID_REASON_CODES,
            "agreement_finding_codes": AGREEMENT_FINDING_CODES,
            "event_kinds": EVENT_KINDS,
            "reference_types": REFERENCE_TYPES,
            "lead_time_hours": LEAD_TIME_HOURS,
            "lead_time_source": "SIMULATOR_POLICY",
        }

    @tool
    def list_peer_references(
        self,
        reference_type: str,
        reference: Optional[str] = None,
        include_voided: Optional[bool] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """List the upstream reads this desk holds, newest first.

        Read-only discovery: find the room booking read, headcount confirmation read or
        speaker visit read by cited reference before recording or checking an order.
        Superseded reads are returned with superseded_by set unless voided.

        Args:
            reference_type: ROOM_BOOKING, HEADCOUNT_CONFIRMATION or SPEAKER_VISIT.
            reference: Optional exact cited reference to narrow the list.
            include_voided: Also return reads retired by void_peer_reference; default false.
            page: 1-based page number; default 1.
            page_size: Rows per page, 1-100; default 25.

        Returns:
            dict: page, page_size, total and items, each item naming mirror_read_id,
            reference, version_number, status, is_current, superseded_by, is_voided and
            received_at.
        """
        if not isinstance(reference_type, str) or reference_type not in REFERENCE_TYPES:
            return _error(
                "VALIDATION_ERROR",
                "reference_type must be ROOM_BOOKING, HEADCOUNT_CONFIRMATION or SPEAKER_VISIT.",
                "reference_type",
            )
        if reference is not None and not isinstance(reference, str):
            return _error("VALIDATION_ERROR", "reference must be a string.", "reference")
        if include_voided is not None and not isinstance(include_voided, bool):
            return _error("VALIDATION_ERROR", "include_voided must be a boolean.", "include_voided")
        if page is None:
            page = 1
        if page_size is None:
            page_size = 25
        if not _is_int(page) or page < 1:
            return _error("VALIDATION_ERROR", "page must be an integer of at least 1.", "page")
        if not _is_int(page_size) or page_size < 1 or page_size > 100:
            return _error(
                "VALIDATION_ERROR", "page_size must be an integer between 1 and 100.", "page_size"
            )

        rows: List[dict] = []
        if reference_type == "ROOM_BOOKING":
            source = list(self.config.room_bookings.values())
            source.sort(key=lambda r: r.mirror_read_id, reverse=True)
            for read in source:
                if reference is not None and read.booking_reference != reference:
                    continue
                if read.is_voided and not include_voided:
                    continue
                rows.append(
                    {
                        "mirror_read_id": read.mirror_read_id,
                        "reference": read.booking_reference,
                        "version_number": read.booking_version_number,
                        "status": read.booking_status,
                        "is_current": not read.is_voided and read.superseded_by is None,
                        "superseded_by": read.superseded_by,
                        "is_voided": read.is_voided,
                        "void_reason_code": read.void_reason_code,
                        "received_at": read.received_at,
                    }
                )
        elif reference_type == "HEADCOUNT_CONFIRMATION":
            source = list(self.config.headcounts.values())
            source.sort(key=lambda r: r.mirror_read_id, reverse=True)
            for read in source:
                if reference is not None and read.headcount_confirmation_reference != reference:
                    continue
                if read.is_voided and not include_voided:
                    continue
                rows.append(
                    {
                        "mirror_read_id": read.mirror_read_id,
                        "reference": read.headcount_confirmation_reference,
                        "version_number": None,
                        "session_reference": read.session_reference,
                        "status": read.status,
                        "confirmed_count": read.confirmed_count,
                        "is_current": (
                            not read.is_voided
                            and read.superseded_by is None
                            and read.status == "CURRENT"
                        ),
                        "superseded_by": read.superseded_by,
                        "is_voided": read.is_voided,
                        "void_reason_code": read.void_reason_code,
                        "received_at": read.received_at,
                    }
                )
        else:
            source = list(self.config.visits.values())
            source.sort(key=lambda r: r.mirror_read_id, reverse=True)
            for read in source:
                if reference is not None and read.visit_reference != reference:
                    continue
                if read.is_voided and not include_voided:
                    continue
                rows.append(
                    {
                        "mirror_read_id": read.mirror_read_id,
                        "reference": read.visit_reference,
                        "version_number": read.version_number,
                        "status": None,
                        "dietary_code": read.dietary_code,
                        "is_current": not read.is_voided and read.superseded_by is None,
                        "superseded_by": read.superseded_by,
                        "is_voided": read.is_voided,
                        "void_reason_code": read.void_reason_code,
                        "received_at": read.received_at,
                    }
                )
        start = (page - 1) * page_size
        return {
            "page": page,
            "page_size": page_size,
            "total": len(rows),
            "items": rows[start : start + page_size],
        }

    @tool
    def record_room_booking(
        self,
        booking_reference: str,
        booking_version_number: int,
        booking_status: str,
        room_code: str,
        room_name: str,
        delivery_address: str,
        capacity: int,
        windows: List[Dict[str, str | int]],
    ) -> dict:
        """Record the venue coordinator's room booking read exactly as given.

        The read fixes the delivery address, room code, booked windows and held places every
        order for that room is tested against. An inconsistent read is stored as read and
        surfaces later as a coded finding.

        Args:
            booking_reference: VenueBook room booking reference being read, e.g. VB-214-0807.
            booking_version_number: The booking's own version; must exceed any live read of
                the same reference.
            booking_status: CONFIRMED, REVISED or RELEASED; only CONFIRMED supports an order.
            room_code: Room identifier as read, e.g. 214.
            room_name: Room display name as read, e.g. Room 214.
            delivery_address: Single-line address exactly as the venue states it.
            capacity: Seats the room holds; informational only.
            windows: Booked window lines, each with local_date (YYYY-MM-DD),
                start_local_time and end_local_time (HH:MM) and quantity (places held).

        Returns:
            dict: the stored read with mirror_read_id, every field as read, received_at,
            superseded_mirror_read_id and is_current.
        """
        if not isinstance(booking_reference, str):
            return _error("VALIDATION_ERROR", "booking_reference must be a string.", "booking_reference")
        if not _is_int(booking_version_number) or booking_version_number < 1:
            return _error(
                "VALIDATION_ERROR",
                "booking_version_number must be an integer of at least 1.",
                "booking_version_number",
            )
        if not isinstance(booking_status, str) or booking_status not in (
            "CONFIRMED",
            "REVISED",
            "RELEASED",
        ):
            return _error(
                "VALIDATION_ERROR",
                "booking_status must be CONFIRMED, REVISED or RELEASED.",
                "booking_status",
            )
        if not isinstance(room_code, str):
            return _error("VALIDATION_ERROR", "room_code must be a string.", "room_code")
        if not isinstance(room_name, str):
            return _error("VALIDATION_ERROR", "room_name must be a string.", "room_name")
        if not isinstance(delivery_address, str):
            return _error("VALIDATION_ERROR", "delivery_address must be a string.", "delivery_address")
        if not _is_int(capacity) or capacity < 0:
            return _error("VALIDATION_ERROR", "capacity must be an integer of at least 0.", "capacity")
        if not isinstance(windows, list) or not windows:
            return _error("VALIDATION_ERROR", "windows must contain at least one line.", "windows")
        parsed_windows: List[BookingWindow] = []
        for index, row in enumerate(windows):
            if not isinstance(row, dict):
                return _error(
                    "VALIDATION_ERROR", f"windows[{index}] must be an object.", "windows"
                )
            local_date = row.get("local_date")
            start = row.get("start_local_time")
            end = row.get("end_local_time")
            quantity = row.get("quantity")
            if not isinstance(local_date, str):
                return _error(
                    "VALIDATION_ERROR", f"windows[{index}].local_date must be YYYY-MM-DD.", "windows"
                )
            try:
                _iso_date(local_date)
            except ValueError:
                return _error(
                    "VALIDATION_ERROR", f"windows[{index}].local_date must be YYYY-MM-DD.", "windows"
                )
            try:
                start_norm = _clock_time(start)
                end_norm = _clock_time(end)
            except ValueError:
                return _error(
                    "VALIDATION_ERROR",
                    f"windows[{index}] times must be 24-hour HH:MM.",
                    "windows",
                )
            if start_norm >= end_norm:
                return _error(
                    "VALIDATION_ERROR",
                    f"windows[{index}].start_local_time must be earlier than end_local_time.",
                    "windows",
                )
            if not _is_int(quantity) or quantity < 1:
                return _error(
                    "VALIDATION_ERROR",
                    f"windows[{index}].quantity must be an integer of at least 1.",
                    "windows",
                )
            parsed_windows.append(
                BookingWindow(
                    local_date=local_date,
                    start_local_time=start_norm,
                    end_local_time=end_norm,
                    quantity=quantity,
                )
            )

        newest = 0
        for read in self.config.room_bookings.values():
            if read.booking_reference != booking_reference or read.is_voided:
                continue
            newest = max(newest, read.booking_version_number)
        if booking_version_number <= newest:
            return _error(
                "VERSION_CONFLICT",
                f"A live read of {booking_reference} already exists at version {newest}; record a "
                f"higher booking version or void the earlier read first.",
                "booking_version_number",
            )

        seq = self.config.room_booking_seq
        mirror_read_id = ""
        while True:
            seq += 1
            candidate = f"RBR-{seq:04d}"
            if candidate not in self.config.room_bookings:
                mirror_read_id = candidate
                break
        superseded: List[str] = []
        for read in self.config.room_bookings.values():
            if read.booking_reference != booking_reference:
                continue
            if read.is_voided or read.superseded_by is not None:
                continue
            read.superseded_by = mirror_read_id
            superseded.append(read.mirror_read_id)

        read_model = RoomBookingMirror(
            mirror_read_id=mirror_read_id,
            booking_reference=booking_reference,
            booking_version_number=booking_version_number,
            booking_status=booking_status,
            room_code=room_code,
            room_name=room_name,
            delivery_address=delivery_address,
            capacity=capacity,
            windows=parsed_windows,
            time_zone=TIME_ZONE,
            received_at=self._now_utc(),
        )
        self.config.room_booking_seq = seq
        self.config.room_bookings[mirror_read_id] = read_model
        self._log(
            "MIRROR_RECORDED",
            mirror_read_id=mirror_read_id,
            reference=booking_reference,
            version_number=booking_version_number,
            changed_fields=["room_bookings"],
        )
        return {
            "mirror_read_id": mirror_read_id,
            "booking_reference": read_model.booking_reference,
            "booking_version_number": read_model.booking_version_number,
            "booking_status": read_model.booking_status,
            "room_code": read_model.room_code,
            "room_name": read_model.room_name,
            "delivery_address": read_model.delivery_address,
            "capacity": read_model.capacity,
            "windows": [w.model_dump() for w in read_model.windows],
            "time_zone": read_model.time_zone,
            "received_at": read_model.received_at,
            "superseded_mirror_read_id": superseded[-1] if superseded else None,
            "superseded_mirror_read_ids": superseded,
            "is_current": True,
        }

    @tool
    def record_headcount_confirmation(
        self,
        headcount_confirmation_reference: str,
        session_reference: str,
        meeting_kind: str,
        confirmed_count: int,
        as_of_local: str,
        participants: List[Dict[str, str]],
    ) -> dict:
        """Record the registration coordinator's headcount confirmation as read.

        Supplies the only count the caterer orders against and the participant rows whose
        dietary and accessibility codes the order's dietary lines must cover. Recording a
        new confirmation for the same session supersedes the previous CURRENT one.

        Args:
            headcount_confirmation_reference: GuestList confirmation reference being read.
            session_reference: Shared session reference the confirmation covers.
            meeting_kind: KEYNOTE, ROUNDTABLE or BRIEFING.
            confirmed_count: Participants confirmed as of the cut-off; at least 0.
            as_of_local: Confirmation cut-off, ISO 8601 with offset.
            participants: Rows of participant_reference, display_name, role, dietary_code and
                accessibility_code.

        Returns:
            dict: the stored read with mirror_read_id, participant_count, status,
            received_at and the ids of the reads it superseded.
        """
        if not isinstance(headcount_confirmation_reference, str):
            return _error(
                "VALIDATION_ERROR",
                "headcount_confirmation_reference must be a string.",
                "headcount_confirmation_reference",
            )
        if not isinstance(session_reference, str):
            return _error("VALIDATION_ERROR", "session_reference must be a string.", "session_reference")
        if not isinstance(meeting_kind, str) or meeting_kind not in MEETING_KINDS:
            return _error(
                "VALIDATION_ERROR",
                "meeting_kind must be KEYNOTE, ROUNDTABLE or BRIEFING.",
                "meeting_kind",
            )
        if not _is_int(confirmed_count) or confirmed_count < 0:
            return _error(
                "VALIDATION_ERROR",
                "confirmed_count must be an integer of at least 0.",
                "confirmed_count",
            )
        if not isinstance(as_of_local, str):
            return _error("VALIDATION_ERROR", "as_of_local must be an ISO 8601 string.", "as_of_local")
        try:
            _parse_instant(as_of_local)
        except ValueError:
            return _error(
                "VALIDATION_ERROR",
                "as_of_local must be an ISO 8601 timestamp carrying an offset.",
                "as_of_local",
            )
        if not isinstance(participants, list):
            return _error("VALIDATION_ERROR", "participants must be an array.", "participants")
        parsed_participants: List[Participant] = []
        for index, row in enumerate(participants):
            if not isinstance(row, dict):
                return _error(
                    "VALIDATION_ERROR", f"participants[{index}] must be an object.", "participants"
                )
            for key in (
                "participant_reference",
                "display_name",
                "role",
                "dietary_code",
                "accessibility_code",
            ):
                if not isinstance(row.get(key), str):
                    return _error(
                        "VALIDATION_ERROR",
                        f"participants[{index}].{key} must be a string.",
                        "participants",
                    )
            if row["role"] not in PARTICIPANT_ROLES:
                return _error(
                    "VALIDATION_ERROR",
                    f"participants[{index}].role must be one of {', '.join(PARTICIPANT_ROLES)}.",
                    "participants",
                )
            if row["dietary_code"] not in DIETARY_CODES:
                return _error(
                    "VALIDATION_ERROR",
                    f"participants[{index}].dietary_code must be one of {', '.join(DIETARY_CODES)}.",
                    "participants",
                )
            if row["accessibility_code"] not in ACCESSIBILITY_CODES:
                return _error(
                    "VALIDATION_ERROR",
                    f"participants[{index}].accessibility_code must be one of "
                    f"{', '.join(ACCESSIBILITY_CODES)}.",
                    "participants",
                )
            parsed_participants.append(
                Participant(
                    participant_reference=row["participant_reference"],
                    display_name=row["display_name"],
                    role=row["role"],
                    dietary_code=row["dietary_code"],
                    accessibility_code=row["accessibility_code"],
                )
            )

        seq = self.config.headcount_seq
        mirror_read_id = ""
        while True:
            seq += 1
            candidate = f"HCR-{seq:04d}"
            if candidate not in self.config.headcounts:
                mirror_read_id = candidate
                break
        superseded: List[str] = []
        for read in self.config.headcounts.values():
            if read.is_voided:
                continue
            same_reference = (
                read.headcount_confirmation_reference == headcount_confirmation_reference
            )
            same_session = read.session_reference == session_reference
            if not (same_reference or same_session):
                continue
            if read.status == "CURRENT" or read.superseded_by is None:
                read.status = "SUPERSEDED"
                read.superseded_by = mirror_read_id
                superseded.append(read.mirror_read_id)

        read_model = HeadcountMirror(
            mirror_read_id=mirror_read_id,
            headcount_confirmation_reference=headcount_confirmation_reference,
            session_reference=session_reference,
            meeting_kind=meeting_kind,
            confirmed_count=confirmed_count,
            as_of_local=as_of_local,
            participants=parsed_participants,
            received_at=self._now_utc(),
            status="CURRENT",
        )
        self.config.headcount_seq = seq
        self.config.headcounts[mirror_read_id] = read_model
        self._log(
            "MIRROR_RECORDED",
            mirror_read_id=mirror_read_id,
            reference=headcount_confirmation_reference,
            changed_fields=["headcounts"],
        )
        return {
            "mirror_read_id": mirror_read_id,
            "headcount_confirmation_reference": read_model.headcount_confirmation_reference,
            "session_reference": read_model.session_reference,
            "meeting_kind": read_model.meeting_kind,
            "confirmed_count": read_model.confirmed_count,
            "as_of_local": read_model.as_of_local,
            "participant_count": len(read_model.participants),
            "participants": [p.model_dump() for p in read_model.participants],
            "status": read_model.status,
            "received_at": read_model.received_at,
            "superseded_mirror_read_ids": superseded,
        }

    @tool
    def record_speaker_visit(
        self,
        visit_reference: str,
        version_number: int,
        speaker_display_name: str,
        dietary_code: str,
        accessibility_code: str,
        meeting_kinds: List[str],
    ) -> dict:
        """Record a SpeakerDesk visit version as read.

        Supplies the speaker's dietary code so the order can carry the speaker's line. The
        read is not a lock: only a version whose dietary_code differs makes an order basis
        stale.

        Args:
            visit_reference: SpeakerDesk visit reference being read, e.g. SD-VISIT-KOWALSKI.
            version_number: The visit version read; must exceed any live read of this visit.
            speaker_display_name: Speaker name as the visit states it.
            dietary_code: NONE, VEGETARIAN, VEGAN, GLUTEN_FREE or NUT_FREE.
            accessibility_code: NONE, STEP_FREE, WHEELCHAIR_SPACE or SIGN_INTERPRETER.
            meeting_kinds: Meeting kinds the visit covers, e.g. ["KEYNOTE", "ROUNDTABLE"].

        Returns:
            dict: the stored read with mirror_read_id, every field as read, received_at and
            superseded_mirror_read_id.
        """
        if not isinstance(visit_reference, str):
            return _error("VALIDATION_ERROR", "visit_reference must be a string.", "visit_reference")
        if not _is_int(version_number) or version_number < 1:
            return _error(
                "VALIDATION_ERROR",
                "version_number must be an integer of at least 1.",
                "version_number",
            )
        if not isinstance(speaker_display_name, str):
            return _error(
                "VALIDATION_ERROR", "speaker_display_name must be a string.", "speaker_display_name"
            )
        if not isinstance(dietary_code, str) or dietary_code not in DIETARY_CODES:
            return _error(
                "VALIDATION_ERROR",
                f"dietary_code must be one of {', '.join(DIETARY_CODES)}.",
                "dietary_code",
            )
        if not isinstance(accessibility_code, str) or accessibility_code not in ACCESSIBILITY_CODES:
            return _error(
                "VALIDATION_ERROR",
                f"accessibility_code must be one of {', '.join(ACCESSIBILITY_CODES)}.",
                "accessibility_code",
            )
        if not isinstance(meeting_kinds, list) or not meeting_kinds:
            return _error(
                "VALIDATION_ERROR", "meeting_kinds must contain at least one meeting kind.", "meeting_kinds"
            )
        kinds: List[str] = []
        for index, kind in enumerate(meeting_kinds):
            if not isinstance(kind, str) or kind not in MEETING_KINDS:
                return _error(
                    "VALIDATION_ERROR",
                    f"meeting_kinds[{index}] must be one of {', '.join(MEETING_KINDS)}.",
                    "meeting_kinds",
                )
            if kind not in kinds:
                kinds.append(kind)

        newest = 0
        for read in self.config.visits.values():
            if read.visit_reference != visit_reference or read.is_voided:
                continue
            newest = max(newest, read.version_number)
        if version_number <= newest:
            return _error(
                "VERSION_CONFLICT",
                f"A live read of {visit_reference} already exists at version {newest}; record a "
                f"higher visit version or void the earlier read first.",
                "version_number",
            )

        seq = self.config.visit_seq
        mirror_read_id = ""
        while True:
            seq += 1
            candidate = f"SVR-{seq:04d}"
            if candidate not in self.config.visits:
                mirror_read_id = candidate
                break
        superseded: List[str] = []
        for read in self.config.visits.values():
            if read.visit_reference != visit_reference:
                continue
            if read.is_voided or read.superseded_by is not None:
                continue
            read.superseded_by = mirror_read_id
            superseded.append(read.mirror_read_id)

        read_model = SpeakerVisitMirror(
            mirror_read_id=mirror_read_id,
            visit_reference=visit_reference,
            version_number=version_number,
            speaker_display_name=speaker_display_name,
            dietary_code=dietary_code,
            accessibility_code=accessibility_code,
            meeting_kinds=kinds,
            received_at=self._now_utc(),
        )
        self.config.visit_seq = seq
        self.config.visits[mirror_read_id] = read_model
        self._log(
            "MIRROR_RECORDED",
            mirror_read_id=mirror_read_id,
            reference=visit_reference,
            version_number=version_number,
            changed_fields=["visits"],
        )
        return {
            "mirror_read_id": mirror_read_id,
            "visit_reference": read_model.visit_reference,
            "version_number": read_model.version_number,
            "speaker_display_name": read_model.speaker_display_name,
            "dietary_code": read_model.dietary_code,
            "accessibility_code": read_model.accessibility_code,
            "meeting_kinds": list(read_model.meeting_kinds),
            "received_at": read_model.received_at,
            "superseded_mirror_read_id": superseded[-1] if superseded else None,
            "superseded_mirror_read_ids": superseded,
        }

    @tool
    def void_peer_reference(
        self,
        mirror_read_id: str,
        void_reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Retire a mis-keyed upstream read so a corrected read can be recorded.

        The read is never deleted; it stays readable through list_peer_references with
        include_voided and contributes no facts. Stored order versions and statuses are
        untouched, but orders resting on the retired read lose their current basis.

        Args:
            mirror_read_id: Local read identifier to retire, e.g. HCR-0001.
            void_reason_code: WRONG_REFERENCE, WRONG_RECORD, MISKEYED_VALUES or DUPLICATE_READ.
            note: Optional short explanation of the mis-keying.

        Returns:
            dict: the retired read with its reason and time, the affected session and whether
            it still has a current confirmation, and the orders that rested on the read.
        """
        if not isinstance(mirror_read_id, str):
            return _error("VALIDATION_ERROR", "mirror_read_id must be a string.", "mirror_read_id")
        if not isinstance(void_reason_code, str) or void_reason_code not in READ_VOID_REASON_CODES:
            return _error(
                "VALIDATION_ERROR",
                f"void_reason_code must be one of {', '.join(READ_VOID_REASON_CODES)}.",
                "void_reason_code",
            )
        if note is not None and not isinstance(note, str):
            return _error("VALIDATION_ERROR", "note must be a string.", "note")

        reference_type = ""
        reference = ""
        affected_session: Optional[str] = None
        target: Optional[RoomBookingMirror | HeadcountMirror | SpeakerVisitMirror] = None
        if mirror_read_id in self.config.room_bookings:
            target = self.config.room_bookings[mirror_read_id]
            reference_type = "ROOM_BOOKING"
            reference = target.booking_reference
        elif mirror_read_id in self.config.headcounts:
            target = self.config.headcounts[mirror_read_id]
            reference_type = "HEADCOUNT_CONFIRMATION"
            reference = target.headcount_confirmation_reference
            affected_session = target.session_reference
        elif mirror_read_id in self.config.visits:
            target = self.config.visits[mirror_read_id]
            reference_type = "SPEAKER_VISIT"
            reference = target.visit_reference
        if target is None:
            return _error(
                "NOT_FOUND",
                f"No mirror read {mirror_read_id}; see list_peer_references for the reads held.",
                "mirror_read_id",
            )
        if target.is_voided:
            return _error(
                "ALREADY_VOIDED", f"Read {mirror_read_id} is already voided.", "mirror_read_id"
            )

        target.is_voided = True
        target.void_reason_code = void_reason_code
        target.void_note = note
        target.voided_at = self._now_utc()
        if isinstance(target, HeadcountMirror):
            target.status = "SUPERSEDED"

        relying: List[str] = []
        for order in self.config.orders.values():
            if reference_type == "ROOM_BOOKING" and order.booking_reference == reference:
                relying.append(order.catering_order_reference)
            elif reference_type == "HEADCOUNT_CONFIRMATION" and affected_session == order.session_reference:
                relying.append(order.catering_order_reference)
            elif reference_type == "SPEAKER_VISIT" and order.speaker_visit_reference == reference:
                relying.append(order.catering_order_reference)
        relying.sort()

        session_current = True
        if affected_session is not None:
            session_current = self._current_confirmation(affected_session) is not None

        self._log(
            "MIRROR_VOIDED",
            mirror_read_id=mirror_read_id,
            reference=reference,
            reason_code=void_reason_code,
            note=note,
            changed_fields=["is_voided", "void_reason_code"],
        )
        return {
            "mirror_read_id": mirror_read_id,
            "reference_type": reference_type,
            "reference": reference,
            "is_voided": True,
            "void_reason_code": void_reason_code,
            "voided_at": target.voided_at,
            "affected_session_reference": affected_session,
            "session_has_current_confirmation": session_current,
            "orders_relying_on_read": relying,
        }

    # ------------------------------------------------------------------
    # serializers
    # ------------------------------------------------------------------

    def _serialize_version(self, version: CateringOrderVersion) -> dict:
        return {
            "version_number": version.version_number,
            "supersedes_version_number": version.supersedes_version_number,
            "recorded_at": version.recorded_at,
            "service_local_date": version.service_local_date,
            "service_local_time": version.service_local_time,
            "delivery_room_code": version.delivery_room_code,
            "delivery_address": version.delivery_address,
            "lunch_count": version.lunch_count,
            "dietary_lines": [line.model_dump() for line in version.dietary_lines],
            "menu_title": version.menu_title,
            "note": version.note,
            "change_reason_code": version.change_reason_code,
            "checked_booking_version_number": version.checked_booking_version_number,
            "checked_headcount_confirmation_reference": version.checked_headcount_confirmation_reference,
            "checked_visit_version_number": version.checked_visit_version_number,
        }

    def _serialize_check(self, check: OrderCheck) -> dict:
        return {
            "check_id": check.check_id,
            "version_number": check.version_number,
            "check_trigger": check.check_trigger,
            "result": check.result,
            "checked_at": check.checked_at,
            "booking_version_number": check.booking_version_number,
            "headcount_confirmation_reference": check.headcount_confirmation_reference,
            "visit_version_number": check.visit_version_number,
            "findings": [f.model_dump() for f in check.findings],
        }

    def _serialize_delivery(self, record: DeliveryRecord) -> dict:
        return {
            "delivery_reference": record.delivery_reference,
            "catering_order_reference": record.catering_order_reference,
            "order_version_number": record.order_version_number,
            "service_local_date": record.service_local_date,
            "delivered_local_time": record.delivered_local_time,
            "delivered_count": record.delivered_count,
            "delivered_dietary_lines": [l.model_dump() for l in record.delivered_dietary_lines],
            "received_by_name": record.received_by_name,
            "discrepancy_codes": list(record.discrepancy_codes),
            "condition_note": record.condition_note,
            "status": record.status,
            "corrects_delivery_reference": record.corrects_delivery_reference,
            "superseded_by": record.superseded_by,
            "recorded_at": record.recorded_at,
            "void_reason_code": record.void_reason_code,
            "voided_at": record.voided_at,
        }

    def _serialize_order(self, order: CateringOrder) -> dict:
        return {
            "catering_order_reference": order.catering_order_reference,
            "order_status": order.order_status,
            "current_version_number": order.current_version_number,
            "booking_reference": order.booking_reference,
            "headcount_confirmation_reference": order.headcount_confirmation_reference,
            "speaker_visit_reference": order.speaker_visit_reference,
            "session_reference": order.session_reference,
            "meeting_kind": order.meeting_kind,
            "created_at": order.created_at,
            "decided_at": order.decided_at,
            "decline_reason_codes": list(order.decline_reason_codes),
            "decline_note": order.decline_note,
            "withdrawn_reason_code": order.withdrawn_reason_code,
            "withdrawn_at": order.withdrawn_at,
            "delivery_reference": order.delivery_reference,
            "replaces_order_reference": order.replaces_order_reference,
        }

    def _serialize_summary(self, order: CateringOrder) -> dict:
        version = self._version(order.catering_order_reference, order.current_version_number)
        return {
            "catering_order_reference": order.catering_order_reference,
            "order_status": order.order_status,
            "current_version_number": order.current_version_number,
            "booking_reference": order.booking_reference,
            "meeting_kind": order.meeting_kind,
            "service_local_date": version.service_local_date if version else None,
            "service_local_time": version.service_local_time if version else None,
            "delivery_room_code": version.delivery_room_code if version else None,
            "lunch_count": version.lunch_count if version else None,
            "delivery_reference": order.delivery_reference,
            "created_at": order.created_at,
        }

    def _parse_dietary_lines(
        self, dietary_lines: List[Dict[str, str | int]]
    ) -> tuple[Optional[List[DietaryLine]], Optional[dict]]:
        if not isinstance(dietary_lines, list):
            return None, _error("VALIDATION_ERROR", "dietary_lines must be an array.", "dietary_lines")
        parsed: List[DietaryLine] = []
        for index, row in enumerate(dietary_lines):
            if not isinstance(row, dict):
                return None, _error(
                    "VALIDATION_ERROR", f"dietary_lines[{index}] must be an object.", "dietary_lines"
                )
            code = row.get("dietary_code")
            quantity = row.get("quantity")
            if not isinstance(code, str) or code not in DIETARY_CODES:
                return None, _error(
                    "VALIDATION_ERROR",
                    f"dietary_lines[{index}].dietary_code must be one of {', '.join(DIETARY_CODES)}.",
                    "dietary_lines",
                )
            if not _is_int(quantity) or quantity < 0:
                return None, _error(
                    "VALIDATION_ERROR",
                    f"dietary_lines[{index}].quantity must be an integer of at least 0.",
                    "dietary_lines",
                )
            parsed.append(DietaryLine(dietary_code=code, quantity=quantity))
        return parsed, None

    # ------------------------------------------------------------------
    # order intake
    # ------------------------------------------------------------------

    @tool
    def record_catering_order(
        self,
        booking_reference: str,
        headcount_confirmation_reference: str,
        speaker_visit_reference: str,
        service_local_date: str,
        service_local_time: str,
        delivery_room_code: str,
        delivery_address: str,
        lunch_count: int,
        dietary_lines: List[Dict[str, str | int]],
        menu_title: Optional[str] = None,
        replaces_order_reference: Optional[str] = None,
    ) -> dict:
        """Mint a numbered catering order (version 1) against the mirrored peer facts.

        Requires a live room booking read for the booking reference and a CURRENT headcount
        confirmation read for the confirmation reference; session_reference and meeting_kind
        are copied from that confirmation, never from the caller. A missing speaker visit read
        is reported as a SPEAKER_VISIT_MISSING finding rather than refused. A disagreeing order is
        still recorded as RECORDED with its coded findings and cannot be accepted until the
        disagreement clears.

        Args:
            booking_reference: Room booking reference to test against, from record_room_booking.
            headcount_confirmation_reference: Confirmation to order against, from
                record_headcount_confirmation; the caterer orders against no other number.
            speaker_visit_reference: Visit whose dietary code must be covered, from
                record_speaker_visit.
            service_local_date: Local service date YYYY-MM-DD.
            service_local_time: Local delivery time HH:MM, inside the booked window.
            delivery_room_code: Room the meals go to; must equal the booked room code.
            delivery_address: Single-line delivery address; must match the booked address.
            lunch_count: Meals ordered, at least 1; must equal the confirmed count.
            dietary_lines: Rows of dietary_code and quantity (at least 0).
            menu_title: Optional menu served, read back on the version.
            replaces_order_reference: Optional DECLINED or WITHDRAWN order this one replaces.

        Returns:
            dict: the new order identity and status, its version 1 detail, and the stored
            RECORDED check with result and findings.
        """
        if not isinstance(booking_reference, str):
            return _error("VALIDATION_ERROR", "booking_reference must be a string.", "booking_reference")
        if not isinstance(headcount_confirmation_reference, str):
            return _error(
                "VALIDATION_ERROR",
                "headcount_confirmation_reference must be a string.",
                "headcount_confirmation_reference",
            )
        if not isinstance(speaker_visit_reference, str):
            return _error(
                "VALIDATION_ERROR", "speaker_visit_reference must be a string.", "speaker_visit_reference"
            )
        try:
            _iso_date(service_local_date)
        except ValueError:
            return _error(
                "VALIDATION_ERROR", "service_local_date must be YYYY-MM-DD.", "service_local_date"
            )
        try:
            clock = _clock_time(service_local_time)
        except ValueError:
            return _error("VALIDATION_ERROR", "service_local_time must be HH:MM.", "service_local_time")
        if not isinstance(delivery_room_code, str):
            return _error("VALIDATION_ERROR", "delivery_room_code must be a string.", "delivery_room_code")
        if not isinstance(delivery_address, str):
            return _error("VALIDATION_ERROR", "delivery_address must be a string.", "delivery_address")
        if not _is_int(lunch_count) or lunch_count < 1:
            return _error("VALIDATION_ERROR", "lunch_count must be an integer of at least 1.", "lunch_count")
        lines, failure = self._parse_dietary_lines(dietary_lines)
        if failure is not None:
            return failure
        if menu_title is not None and not isinstance(menu_title, str):
            return _error("VALIDATION_ERROR", "menu_title must be a string.", "menu_title")
        if replaces_order_reference is not None:
            if not isinstance(replaces_order_reference, str):
                return _error(
                    "VALIDATION_ERROR",
                    "replaces_order_reference must be a string.",
                    "replaces_order_reference",
                )
            replaced = self.config.orders.get(replaces_order_reference)
            if replaced is None:
                return _error(
                    "NOT_FOUND",
                    f"No order {replaces_order_reference}; only an existing DECLINED or WITHDRAWN "
                    f"order can be replaced.",
                    "replaces_order_reference",
                )
            if replaced.order_status not in ("DECLINED", "WITHDRAWN"):
                return _error(
                    "INVALID_STATUS",
                    f"Order {replaces_order_reference} is {replaced.order_status}; only a DECLINED or "
                    f"WITHDRAWN order can be named as replaced.",
                    "replaces_order_reference",
                )

        booking = self._current_booking(booking_reference)
        if booking is None:
            return _error(
                "NOT_FOUND",
                f"No live room booking read for {booking_reference}; record the venue's read first.",
                "booking_reference",
            )
        confirmation = self._confirmation_by_reference(headcount_confirmation_reference)
        if confirmation is None:
            return _error(
                "NOT_FOUND",
                f"No current headcount confirmation read exists for "
                f"{headcount_confirmation_reference}; record the confirmation first.",
                "headcount_confirmation_reference",
            )
        visit = self._current_visit(speaker_visit_reference)

        seq = self.config.order_seq
        reference = ""
        while True:
            seq += 1
            candidate = f"CAT-2026-{seq:04d}"
            if candidate not in self.config.orders:
                reference = candidate
                break

        order = CateringOrder(
            catering_order_reference=reference,
            booking_reference=booking_reference,
            headcount_confirmation_reference=headcount_confirmation_reference,
            speaker_visit_reference=speaker_visit_reference,
            session_reference=confirmation.session_reference,
            meeting_kind=confirmation.meeting_kind,
            order_status="RECORDED",
            current_version_number=1,
            created_at=self._now_utc(),
            replaces_order_reference=replaces_order_reference,
        )
        version = CateringOrderVersion(
            version_key=f"{reference}#1",
            catering_order_reference=reference,
            version_number=1,
            supersedes_version_number=None,
            recorded_at=self._now_utc(),
            service_local_date=service_local_date,
            service_local_time=clock,
            delivery_room_code=delivery_room_code,
            delivery_address=delivery_address,
            lunch_count=lunch_count,
            dietary_lines=lines or [],
            menu_title=menu_title,
            change_reason_code=None,
            checked_booking_version_number=booking.booking_version_number,
            checked_headcount_confirmation_reference=headcount_confirmation_reference,
            checked_visit_version_number=visit.version_number if visit else None,
        )
        findings, _b, _c, _v = self._evaluate(order, version, "RECORDED")

        self.config.order_seq = seq
        self.config.orders[reference] = order
        self.config.order_versions[version.version_key] = version
        check = self._store_check(order, version, "RECORDED", findings, booking, confirmation, visit)
        self._log(
            "ORDER_RECORDED",
            catering_order_reference=reference,
            version_number=1,
            changed_fields=["catering_order_reference", "current_version_number"],
        )
        response = self._serialize_order(order)
        response["version"] = self._serialize_version(version)
        response["check"] = self._serialize_check(check)
        return response

    @tool
    def check_order_agreement(
        self, catering_order_reference: str, version_number: Optional[int] = None
    ) -> dict:
        """Re-evaluate an order version against the current peer reads.

        Read-only: stores nothing and consumes no version number. Reports AGREE with an empty
        findings list, or DISAGREE with coded findings and the mirror versions read, including
        a stale basis when a peer reference has moved since the version was checked.

        Args:
            catering_order_reference: Order to evaluate, e.g. CAT-2026-0001.
            version_number: Order version to evaluate; defaults to the current version.

        Returns:
            dict: the order status, the evaluated version number, result, checked_at, the
            basis versions read and the coded findings.
        """
        if not isinstance(catering_order_reference, str):
            return _error(
                "VALIDATION_ERROR",
                "catering_order_reference must be a string.",
                "catering_order_reference",
            )
        order = self.config.orders.get(catering_order_reference)
        if order is None:
            return _error(
                "NOT_FOUND", f"No order {catering_order_reference}.", "catering_order_reference"
            )
        if version_number is None:
            version_number = order.current_version_number
        if not _is_int(version_number) or version_number < 1:
            return _error(
                "VALIDATION_ERROR", "version_number must be an integer of at least 1.", "version_number"
            )
        version = self._version(catering_order_reference, version_number)
        if version is None:
            return _error(
                "NOT_FOUND",
                f"Order {catering_order_reference} has no version {version_number}.",
                "version_number",
            )
        findings, booking, confirmation, visit = self._evaluate(order, version, "CHECK")
        return {
            "catering_order_reference": order.catering_order_reference,
            "order_status": order.order_status,
            "version_number": version.version_number,
            "result": "AGREE" if not any(f.blocking for f in findings) else "DISAGREE",
            "checked_at": self._now_utc(),
            "basis": {
                "booking_version_number": booking.booking_version_number if booking else None,
                "headcount_confirmation_reference": (
                    confirmation.headcount_confirmation_reference if confirmation else None
                ),
                "visit_version_number": visit.version_number if visit else None,
            },
            "findings": [f.model_dump() for f in findings],
        }

    @tool
    def accept_catering_order(self, catering_order_reference: str) -> dict:
        """Confirm the order the caterer has committed to.

        Runs a fresh agreement evaluation of the current version against the live peer reads
        and stores it as the ACCEPT check. The order must be RECORDED; any blocking finding
        refuses the call and leaves the order RECORDED and unchanged.

        Args:
            catering_order_reference: Order to confirm, e.g. CAT-2026-0001.

        Returns:
            dict: the confirmed order identity, status, current version detail and the stored
            ACCEPT check; on refusal an error naming the blocking findings and the basis read.
        """
        if not isinstance(catering_order_reference, str):
            return _error(
                "VALIDATION_ERROR",
                "catering_order_reference must be a string.",
                "catering_order_reference",
            )
        order = self.config.orders.get(catering_order_reference)
        if order is None:
            return _error(
                "NOT_FOUND", f"No order {catering_order_reference}.", "catering_order_reference"
            )
        if order.order_status != "RECORDED":
            return _error(
                "INVALID_STATUS",
                f"Order {catering_order_reference} is {order.order_status}; only a RECORDED order can "
                f"be accepted.",
                "catering_order_reference",
            )
        version = self._current_version(order)
        findings, booking, confirmation, visit = self._evaluate(order, version, "ACCEPT")
        blocking = [f for f in findings if f.blocking]
        if blocking:
            codes = ", ".join(f"{f.code} ({f.detail})" for f in blocking)
            basis = (
                f"booking {order.booking_reference} "
                f"v{booking.booking_version_number if booking else 'none'}, "
                f"confirmation "
                f"{confirmation.headcount_confirmation_reference if confirmation else 'none'}"
            )
            return _error(
                "AGREEMENT_FAILED",
                f"Order {catering_order_reference} cannot be accepted: {codes} against {basis}.",
                "catering_order_reference",
            )
        check = self._store_check(order, version, "ACCEPT", findings, booking, confirmation, visit)
        order.order_status = "CONFIRMED"
        order.decided_at = self._now_utc()
        self._log(
            "ORDER_ACCEPTED",
            catering_order_reference=order.catering_order_reference,
            version_number=version.version_number,
            changed_fields=["order_status", "decided_at"],
        )
        response = self._serialize_order(order)
        response["version"] = self._serialize_version(version)
        response["check"] = self._serialize_check(check)
        return response

    @tool
    def decline_catering_order(
        self,
        catering_order_reference: str,
        decline_reason_codes: List[str],
        note: Optional[str] = None,
    ) -> dict:
        """Decline a recorded order with coded commercial reasons.

        The order must be RECORDED. At least one code from the decline catalogue is required.
        A fresh agreement evaluation is stored as the DECLINE check so the decline shows the
        facts it rested on. DECLINED is terminal: recovery is a new order whose
        replaces_order_reference names this one.

        Args:
            catering_order_reference: Order to decline, e.g. CAT-2026-0001.
            decline_reason_codes: One or more codes from the decline catalogue.
            note: Optional short explanation stored with the decline.

        Returns:
            dict: the declined order identity, status, decided_at, the decline codes and the
            stored DECLINE check.
        """
        if not isinstance(catering_order_reference, str):
            return _error(
                "VALIDATION_ERROR",
                "catering_order_reference must be a string.",
                "catering_order_reference",
            )
        if not isinstance(decline_reason_codes, list) or not decline_reason_codes:
            return _error(
                "VALIDATION_ERROR",
                "decline_reason_codes must contain at least one code from the decline catalogue.",
                "decline_reason_codes",
            )
        codes: List[str] = []
        for index, code in enumerate(decline_reason_codes):
            if not isinstance(code, str) or code not in DECLINE_REASON_CODES:
                return _error(
                    "VALIDATION_ERROR",
                    f"decline_reason_codes[{index}] must be one of {', '.join(DECLINE_REASON_CODES)}.",
                    "decline_reason_codes",
                )
            if code not in codes:
                codes.append(code)
        if note is not None and not isinstance(note, str):
            return _error("VALIDATION_ERROR", "note must be a string.", "note")
        order = self.config.orders.get(catering_order_reference)
        if order is None:
            return _error(
                "NOT_FOUND", f"No order {catering_order_reference}.", "catering_order_reference"
            )
        if order.order_status != "RECORDED":
            return _error(
                "INVALID_STATUS",
                f"Order {catering_order_reference} is {order.order_status}; only a RECORDED order can "
                f"be declined.",
                "catering_order_reference",
            )
        version = self._current_version(order)
        findings, booking, confirmation, visit = self._evaluate(order, version, "DECLINE")
        check = self._store_check(order, version, "DECLINE", findings, booking, confirmation, visit)
        order.order_status = "DECLINED"
        order.decided_at = self._now_utc()
        order.decline_reason_codes = codes
        order.decline_note = note
        self._log(
            "ORDER_DECLINED",
            catering_order_reference=order.catering_order_reference,
            version_number=version.version_number,
            reason_code=codes[0],
            note=note,
            changed_fields=["order_status", "decided_at", "decline_reason_codes"],
        )
        response = self._serialize_order(order)
        response["version"] = self._serialize_version(version)
        response["check"] = self._serialize_check(check)
        return response

    @tool
    def revise_catering_order(
        self,
        catering_order_reference: str,
        expected_version_number: int,
        change_reason_code: str,
        service_local_date: Optional[str] = None,
        service_local_time: Optional[str] = None,
        delivery_room_code: Optional[str] = None,
        delivery_address: Optional[str] = None,
        lunch_count: Optional[int] = None,
        dietary_lines: Optional[List[Dict[str, str | int]]] = None,
        menu_title: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Append a numbered replacement version, leaving the earlier version untouched.

        The order must be RECORDED or CONFIRMED and expected_version_number must match its
        current version. Omitted detail is retained from the superseded version. If the new
        version has any blocking finding the call is refused, nothing is stored and the order
        stays at its current version with the standing disagreement visible.

        Args:
            catering_order_reference: Order to revise, e.g. CAT-2026-0001.
            expected_version_number: The version the coordinator believes is current.
            change_reason_code: HEADCOUNT_REVISED, DIETARY_CHANGED, SPEAKER_REQUIREMENT_CHANGED,
                SERVICE_TIME_CHANGED, ADDRESS_CORRECTION, MENU_CHANGED or ROOM_CHANGED.
            service_local_date: Replacement local service date YYYY-MM-DD; omit to keep.
            service_local_time: Replacement local delivery time HH:MM; omit to keep.
            delivery_room_code: Replacement room code; omit to keep.
            delivery_address: Replacement single-line address; omit to keep.
            lunch_count: Replacement meal count, at least 1; omit to keep.
            dietary_lines: Replacement rows of dietary_code and quantity; omit to keep.
            menu_title: Replacement menu title; omit to keep.
            note: Optional note stored on the new version.

        Returns:
            dict: the order identity and unchanged status, the new version detail with its
            supersession link, and the stored REVISION check.
        """
        if not isinstance(catering_order_reference, str):
            return _error(
                "VALIDATION_ERROR",
                "catering_order_reference must be a string.",
                "catering_order_reference",
            )
        order = self.config.orders.get(catering_order_reference)
        if order is None:
            return _error(
                "NOT_FOUND", f"No order {catering_order_reference}.", "catering_order_reference"
            )
        if order.order_status not in ("RECORDED", "CONFIRMED"):
            return _error(
                "INVALID_STATUS",
                f"Order {catering_order_reference} is {order.order_status} and cannot be revised.",
                "catering_order_reference",
            )
        if not _is_int(expected_version_number):
            return _error(
                "VALIDATION_ERROR",
                "expected_version_number must be an integer.",
                "expected_version_number",
            )
        if expected_version_number != order.current_version_number:
            return _error(
                "VERSION_CONFLICT",
                f"Order {catering_order_reference} is at version {order.current_version_number}, not "
                f"the expected {expected_version_number}.",
                "expected_version_number",
            )
        if not isinstance(change_reason_code, str) or change_reason_code not in REVISION_REASON_CODES:
            return _error(
                "VALIDATION_ERROR",
                f"change_reason_code must be one of {', '.join(REVISION_REASON_CODES)}.",
                "change_reason_code",
            )
        current = self._current_version(order)
        new_date = current.service_local_date
        new_time = current.service_local_time
        new_room = current.delivery_room_code
        new_address = current.delivery_address
        new_count = current.lunch_count
        new_lines = [DietaryLine(dietary_code=l.dietary_code, quantity=l.quantity) for l in current.dietary_lines]
        new_menu = current.menu_title
        if service_local_date is not None:
            try:
                _iso_date(service_local_date)
            except ValueError:
                return _error(
                    "VALIDATION_ERROR", "service_local_date must be YYYY-MM-DD.", "service_local_date"
                )
            new_date = service_local_date
        if service_local_time is not None:
            try:
                new_time = _clock_time(service_local_time)
            except ValueError:
                return _error(
                    "VALIDATION_ERROR", "service_local_time must be HH:MM.", "service_local_time"
                )
        if delivery_room_code is not None:
            if not isinstance(delivery_room_code, str):
                return _error(
                    "VALIDATION_ERROR", "delivery_room_code must be a string.", "delivery_room_code"
                )
            new_room = delivery_room_code
        if delivery_address is not None:
            if not isinstance(delivery_address, str):
                return _error(
                    "VALIDATION_ERROR", "delivery_address must be a string.", "delivery_address"
                )
            new_address = delivery_address
        if lunch_count is not None:
            if not _is_int(lunch_count) or lunch_count < 1:
                return _error(
                    "VALIDATION_ERROR", "lunch_count must be an integer of at least 1.", "lunch_count"
                )
            new_count = lunch_count
        if dietary_lines is not None:
            parsed, failure = self._parse_dietary_lines(dietary_lines)
            if failure is not None:
                return failure
            new_lines = parsed or []
        if menu_title is not None:
            if not isinstance(menu_title, str):
                return _error("VALIDATION_ERROR", "menu_title must be a string.", "menu_title")
            new_menu = menu_title
        if note is not None and not isinstance(note, str):
            return _error("VALIDATION_ERROR", "note must be a string.", "note")

        booking = self._current_booking(order.booking_reference)
        confirmation = self._current_confirmation(order.session_reference)
        visit = self._current_visit(order.speaker_visit_reference)
        number = order.current_version_number + 1
        version = CateringOrderVersion(
            version_key=f"{order.catering_order_reference}#{number}",
            catering_order_reference=order.catering_order_reference,
            version_number=number,
            supersedes_version_number=order.current_version_number,
            recorded_at=self._now_utc(),
            service_local_date=new_date,
            service_local_time=new_time,
            delivery_room_code=new_room,
            delivery_address=new_address,
            lunch_count=new_count,
            dietary_lines=new_lines,
            menu_title=new_menu,
            note=note,
            change_reason_code=change_reason_code,
            checked_booking_version_number=(
                booking.booking_version_number if booking else current.checked_booking_version_number
            ),
            checked_headcount_confirmation_reference=(
                confirmation.headcount_confirmation_reference
                if confirmation
                else current.checked_headcount_confirmation_reference
            ),
            checked_visit_version_number=(
                visit.version_number if visit else current.checked_visit_version_number
            ),
        )
        findings, _b, _c, _v = self._evaluate(order, version, "REVISION")
        blocking = [f for f in findings if f.blocking]
        if blocking:
            codes = ", ".join(f"{f.code} ({f.detail})" for f in blocking)
            return _error(
                "AGREEMENT_FAILED",
                f"Revision of {catering_order_reference} refused at version {number}: {codes}. The "
                f"order stays at version {order.current_version_number}.",
                "catering_order_reference",
            )
        self.config.order_versions[version.version_key] = version
        order.current_version_number = number
        check = self._store_check(order, version, "REVISION", findings, booking, confirmation, visit)
        self._log(
            "ORDER_REVISED",
            catering_order_reference=order.catering_order_reference,
            version_number=number,
            reason_code=change_reason_code,
            note=note,
            changed_fields=["current_version_number"],
        )
        response = self._serialize_order(order)
        response["version"] = self._serialize_version(version)
        response["check"] = self._serialize_check(check)
        return response

    @tool
    def withdraw_catering_order(
        self,
        catering_order_reference: str,
        withdraw_reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """End a recorded or confirmed order, releasing the places it held.

        A released room, a cancelled session or a wrong reference ends the order. WITHDRAWN is
        terminal: versions stay readable and recovery is a new order whose
        replaces_order_reference names this one.

        Args:
            catering_order_reference: Order to withdraw, e.g. CAT-2026-0001.
            withdraw_reason_code: ROOM_RELEASED, SESSION_CANCELLED, WRONG_REFERENCE,
                SUPERSEDED_BY_REPLACEMENT or ORDER_NO_LONGER_REQUIRED.
            note: Optional short explanation stored with the withdrawal.

        Returns:
            dict: the withdrawn order identity and status, withdrawn_at, the reason, the meal
            count released and the booking and service date it freed.
        """
        if not isinstance(catering_order_reference, str):
            return _error(
                "VALIDATION_ERROR",
                "catering_order_reference must be a string.",
                "catering_order_reference",
            )
        if not isinstance(withdraw_reason_code, str) or withdraw_reason_code not in WITHDRAW_REASON_CODES:
            return _error(
                "VALIDATION_ERROR",
                f"withdraw_reason_code must be one of {', '.join(WITHDRAW_REASON_CODES)}.",
                "withdraw_reason_code",
            )
        if note is not None and not isinstance(note, str):
            return _error("VALIDATION_ERROR", "note must be a string.", "note")
        order = self.config.orders.get(catering_order_reference)
        if order is None:
            return _error(
                "NOT_FOUND", f"No order {catering_order_reference}.", "catering_order_reference"
            )
        if order.order_status not in ("RECORDED", "CONFIRMED"):
            return _error(
                "INVALID_STATUS",
                f"Order {catering_order_reference} is {order.order_status} and cannot be withdrawn.",
                "catering_order_reference",
            )
        version = self._current_version(order)
        order.order_status = "WITHDRAWN"
        order.withdrawn_reason_code = withdraw_reason_code
        order.withdrawn_at = self._now_utc()
        order.withdrawn_note = note
        self._log(
            "ORDER_WITHDRAWN",
            catering_order_reference=order.catering_order_reference,
            version_number=version.version_number,
            reason_code=withdraw_reason_code,
            note=note,
            changed_fields=["order_status", "withdrawn_reason_code", "withdrawn_at"],
        )
        return {
            "catering_order_reference": order.catering_order_reference,
            "order_status": order.order_status,
            "current_version_number": order.current_version_number,
            "withdrawn_at": order.withdrawn_at,
            "withdrawn_reason_code": order.withdrawn_reason_code,
            "released_lunch_count": version.lunch_count,
            "booking_reference": order.booking_reference,
            "service_local_date": version.service_local_date,
        }

    # ------------------------------------------------------------------
    # delivery
    # ------------------------------------------------------------------

    def _validate_delivery(
        self,
        version: CateringOrderVersion,
        delivered_local_time: str,
        delivered_count: int,
        discrepancy_codes: List[str],
    ) -> tuple[Optional[str], Optional[dict]]:
        try:
            clock = _clock_time(delivered_local_time)
        except ValueError:
            return None, _error(
                "VALIDATION_ERROR", "delivered_local_time must be HH:MM.", "delivered_local_time"
            )
        if not _is_int(delivered_count) or delivered_count < 0:
            return None, _error(
                "VALIDATION_ERROR", "delivered_count must be an integer of at least 0.", "delivered_count"
            )
        codes: List[str] = []
        for index, code in enumerate(discrepancy_codes):
            if not isinstance(code, str) or code not in DISCREPANCY_CODES:
                return None, _error(
                    "VALIDATION_ERROR",
                    f"discrepancy_codes[{index}] must be one of {', '.join(DISCREPANCY_CODES)}.",
                    "discrepancy_codes",
                )
            if code not in codes:
                codes.append(code)
        instant = _local_instant(version.service_local_date, clock)
        now = self._now()
        if instant > now:
            return None, _error(
                "VALIDATION_ERROR",
                f"delivered_local_time {clock} on {version.service_local_date} is later than the current "
                f"instant {_local_iso(now)}.",
                "delivered_local_time",
            )
        if delivered_count != version.lunch_count and not codes:
            return None, _error(
                "VALIDATION_ERROR",
                f"delivered_count {delivered_count} differs from the ordered lunch_count "
                f"{version.lunch_count}; supply at least one discrepancy code.",
                "discrepancy_codes",
            )
        service = _local_instant(version.service_local_date, version.service_local_time)
        delta_minutes = (instant - service).total_seconds() / 60.0
        if delta_minutes > DELIVERY_TOLERANCE_MINUTES and "LATE_DELIVERY" not in codes:
            return None, _error(
                "VALIDATION_ERROR",
                f"The delivery is more than {DELIVERY_TOLERANCE_MINUTES} minutes after the ordered "
                f"{version.service_local_time}; add LATE_DELIVERY to discrepancy_codes.",
                "discrepancy_codes",
            )
        if delta_minutes < -DELIVERY_TOLERANCE_MINUTES and "EARLY_DELIVERY" not in codes:
            return None, _error(
                "VALIDATION_ERROR",
                f"The delivery is more than {DELIVERY_TOLERANCE_MINUTES} minutes before the ordered "
                f"{version.service_local_time}; add EARLY_DELIVERY to discrepancy_codes.",
                "discrepancy_codes",
            )
        return clock, None

    def _next_delivery_reference(self) -> tuple[str, int]:
        seq = self.config.delivery_seq
        while True:
            seq += 1
            candidate = f"DLV-2026-{seq:04d}"
            if candidate not in self.config.deliveries:
                return candidate, seq

    @tool
    def record_delivery(
        self,
        catering_order_reference: str,
        delivered_local_time: str,
        delivered_count: int,
        received_by_name: str,
        delivered_dietary_lines: Optional[List[Dict[str, str | int]]] = None,
        discrepancy_codes: Optional[List[str]] = None,
        condition_note: Optional[str] = None,
    ) -> dict:
        """Record the delivery that actually happened against a confirmed order version.

        The order must be CONFIRMED and its current version must still agree with the live peer
        reads; a stale basis refuses the call and nothing is stored. The delivery time must fall
        on the order's service date and not be in the future. A count differing from the ordered
        count needs a discrepancy code, and a time more than 15 minutes off needs EARLY_DELIVERY
        or LATE_DELIVERY.

        Args:
            catering_order_reference: Confirmed order being delivered against.
            delivered_local_time: Local time the delivery arrived, HH:MM, e.g. 12:10.
            delivered_count: Meals actually delivered, at least 0.
            received_by_name: Name of the person at Kettler Hall who received the delivery.
            delivered_dietary_lines: Optional observed rows of dietary_code and quantity.
            discrepancy_codes: Any of SHORT_MEALS, EXTRA_MEALS, LATE_DELIVERY, EARLY_DELIVERY,
                WRONG_ROOM, WRONG_ADDRESS, MISSING_DIETARY_LINE, CONDITION_ISSUE.
            condition_note: Optional short note on the food or the service.

        Returns:
            dict: the delivery record with its reference, the order status DELIVERED, the
            ordered count for comparison and the recorded codes.
        """
        if not isinstance(catering_order_reference, str):
            return _error(
                "VALIDATION_ERROR",
                "catering_order_reference must be a string.",
                "catering_order_reference",
            )
        if not isinstance(received_by_name, str):
            return _error("VALIDATION_ERROR", "received_by_name must be a string.", "received_by_name")
        if condition_note is not None and not isinstance(condition_note, str):
            return _error("VALIDATION_ERROR", "condition_note must be a string.", "condition_note")
        if discrepancy_codes is None:
            discrepancy_codes = []
        if not isinstance(discrepancy_codes, list):
            return _error("VALIDATION_ERROR", "discrepancy_codes must be an array.", "discrepancy_codes")
        if delivered_dietary_lines is not None:
            observed, failure = self._parse_dietary_lines(delivered_dietary_lines)
            if failure is not None:
                return failure
        else:
            observed = []
        order = self.config.orders.get(catering_order_reference)
        if order is None:
            return _error(
                "NOT_FOUND", f"No order {catering_order_reference}.", "catering_order_reference"
            )
        if order.order_status != "CONFIRMED":
            return _error(
                "INVALID_STATUS",
                f"Order {catering_order_reference} is {order.order_status}; only a CONFIRMED order can "
                f"be delivered.",
                "catering_order_reference",
            )
        version = self._current_version(order)
        findings, _b, _c, _v = self._evaluate(
            order, version, "DELIVERY", enforce_lead_time=False
        )
        blocking = [f for f in findings if f.blocking]
        if blocking:
            codes_text = "; ".join(f"{f.code} ({f.detail})" for f in blocking)
            return _error(
                "AGREEMENT_FAILED",
                f"Delivery cannot be recorded: the order's basis no longer agrees — {codes_text}. "
                f"Re-check, revise or withdraw the order first.",
                "catering_order_reference",
            )
        clock, failure = self._validate_delivery(
            version, delivered_local_time, delivered_count, discrepancy_codes
        )
        if failure is not None:
            return failure
        codes: List[str] = []
        for code in discrepancy_codes:
            if code not in codes:
                codes.append(code)
        reference, seq = self._next_delivery_reference()
        record = DeliveryRecord(
            delivery_reference=reference,
            catering_order_reference=order.catering_order_reference,
            order_version_number=version.version_number,
            service_local_date=version.service_local_date,
            delivered_local_time=clock or version.service_local_time,
            delivered_count=delivered_count,
            delivered_dietary_lines=observed or [],
            received_by_name=received_by_name,
            discrepancy_codes=codes,
            condition_note=condition_note,
            status="RECORDED",
            recorded_at=self._now_utc(),
        )
        self.config.delivery_seq = seq
        self.config.deliveries[reference] = record
        order.delivery_reference = reference
        order.order_status = "DELIVERED"
        self._log(
            "DELIVERY_RECORDED",
            catering_order_reference=order.catering_order_reference,
            version_number=version.version_number,
            reason_code=codes[0] if codes else None,
            note=condition_note,
            changed_fields=["delivery_reference", "order_status"],
        )
        response = self._serialize_delivery(record)
        response["order_status"] = order.order_status
        response["ordered_lunch_count"] = version.lunch_count
        return response

    @tool
    def correct_delivery(
        self,
        delivery_reference: str,
        delivered_local_time: Optional[str] = None,
        delivered_count: Optional[int] = None,
        received_by_name: Optional[str] = None,
        delivered_dietary_lines: Optional[List[Dict[str, str | int]]] = None,
        discrepancy_codes: Optional[List[str]] = None,
        condition_note: Optional[str] = None,
    ) -> dict:
        """Replace a mis-keyed delivery record with a corrected one.

        Only the order's current RECORDED delivery can be corrected. Omitted fields are retained
        from the record being corrected. The earlier record becomes CORRECTED and stays readable;
        the order stays DELIVERED and points at the new record. The same count and time
        discrepancy rules apply to the corrected values.

        Args:
            delivery_reference: Current delivery record to correct, e.g. DLV-2026-0001.
            delivered_local_time: Corrected local time HH:MM; omit to keep the earlier value.
            delivered_count: Corrected delivered count, at least 0; omit to keep.
            received_by_name: Corrected receiving name; omit to keep.
            delivered_dietary_lines: Corrected observed rows; omit to keep.
            discrepancy_codes: Corrected codes; omit to keep.
            condition_note: Corrected note; omit to keep.

        Returns:
            dict: the new delivery record, the earlier record's status CORRECTED and the order
            status DELIVERED.
        """
        if not isinstance(delivery_reference, str):
            return _error("VALIDATION_ERROR", "delivery_reference must be a string.", "delivery_reference")
        record = self.config.deliveries.get(delivery_reference)
        if record is None:
            return _error(
                "NOT_FOUND", f"No delivery record {delivery_reference}.", "delivery_reference"
            )
        order = self.config.orders.get(record.catering_order_reference)
        if order is None:
            return _error(
                "NOT_FOUND",
                f"Delivery {delivery_reference} names no order {record.catering_order_reference}.",
                "delivery_reference",
            )
        if order.delivery_reference != delivery_reference or record.status != "RECORDED":
            current = order.delivery_reference or "none"
            return _error(
                "INVALID_STATUS",
                f"Delivery {delivery_reference} is {record.status} and is not the order's current "
                f"delivery ({current}); correct the current record instead.",
                "delivery_reference",
            )
        version = self._version(order.catering_order_reference, record.order_version_number)
        if version is None:
            return _error(
                "NOT_FOUND",
                f"Order {order.catering_order_reference} has no version {record.order_version_number}.",
                "delivery_reference",
            )
        new_time = record.delivered_local_time
        new_count = record.delivered_count
        new_receiver = record.received_by_name
        new_lines = [DietaryLine(dietary_code=l.dietary_code, quantity=l.quantity) for l in record.delivered_dietary_lines]
        new_codes = list(record.discrepancy_codes)
        new_note = record.condition_note
        if delivered_local_time is not None:
            new_time = delivered_local_time
        if delivered_count is not None:
            new_count = delivered_count
        if received_by_name is not None:
            if not isinstance(received_by_name, str):
                return _error("VALIDATION_ERROR", "received_by_name must be a string.", "received_by_name")
            new_receiver = received_by_name
        if delivered_dietary_lines is not None:
            parsed, failure = self._parse_dietary_lines(delivered_dietary_lines)
            if failure is not None:
                return failure
            new_lines = parsed or []
        if discrepancy_codes is not None:
            if not isinstance(discrepancy_codes, list):
                return _error(
                    "VALIDATION_ERROR", "discrepancy_codes must be an array.", "discrepancy_codes"
                )
            new_codes = list(discrepancy_codes)
        if condition_note is not None:
            if not isinstance(condition_note, str):
                return _error("VALIDATION_ERROR", "condition_note must be a string.", "condition_note")
            new_note = condition_note
        clock, failure = self._validate_delivery(version, new_time, new_count, new_codes)
        if failure is not None:
            return failure
        codes: List[str] = []
        for code in new_codes:
            if code not in codes:
                codes.append(code)
        reference, seq = self._next_delivery_reference()
        corrected = DeliveryRecord(
            delivery_reference=reference,
            catering_order_reference=order.catering_order_reference,
            order_version_number=version.version_number,
            service_local_date=version.service_local_date,
            delivered_local_time=clock or new_time,
            delivered_count=new_count,
            delivered_dietary_lines=new_lines,
            received_by_name=new_receiver,
            discrepancy_codes=codes,
            condition_note=new_note,
            status="RECORDED",
            corrects_delivery_reference=record.delivery_reference,
            recorded_at=self._now_utc(),
        )
        self.config.delivery_seq = seq
        self.config.deliveries[reference] = corrected
        record.status = "CORRECTED"
        record.superseded_by = reference
        order.delivery_reference = reference
        self._log(
            "DELIVERY_CORRECTED",
            catering_order_reference=order.catering_order_reference,
            version_number=version.version_number,
            reason_code=codes[0] if codes else None,
            note=new_note,
            changed_fields=["delivery_reference"],
        )
        response = self._serialize_delivery(corrected)
        response["order_status"] = order.order_status
        response["corrected_record_status"] = record.status
        return response

    @tool
    def void_delivery(
        self,
        delivery_reference: str,
        void_reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Retire a delivery recorded against the wrong order or day.

        Only the order's current RECORDED delivery can be voided. The record is marked VOIDED and
        stays readable, the order's delivery_reference is cleared and its status returns to
        CONFIRMED so a delivery can be recorded again.

        Args:
            delivery_reference: Current delivery record to retire, e.g. DLV-2026-0001.
            void_reason_code: WRONG_ORDER, WRONG_DAY, DUPLICATE_RECORD or MISKEYED_VALUES.
            note: Optional short explanation stored with the void.

        Returns:
            dict: the voided record, the order status CONFIRMED and the cleared delivery
            reference.
        """
        if not isinstance(delivery_reference, str):
            return _error("VALIDATION_ERROR", "delivery_reference must be a string.", "delivery_reference")
        if not isinstance(void_reason_code, str) or void_reason_code not in DELIVERY_VOID_REASON_CODES:
            return _error(
                "VALIDATION_ERROR",
                f"void_reason_code must be one of {', '.join(DELIVERY_VOID_REASON_CODES)}.",
                "void_reason_code",
            )
        if note is not None and not isinstance(note, str):
            return _error("VALIDATION_ERROR", "note must be a string.", "note")
        record = self.config.deliveries.get(delivery_reference)
        if record is None:
            return _error(
                "NOT_FOUND", f"No delivery record {delivery_reference}.", "delivery_reference"
            )
        order = self.config.orders.get(record.catering_order_reference)
        if order is None:
            return _error(
                "NOT_FOUND",
                f"Delivery {delivery_reference} names no order {record.catering_order_reference}.",
                "delivery_reference",
            )
        if order.delivery_reference != delivery_reference or record.status != "RECORDED":
            return _error(
                "INVALID_STATUS",
                f"Delivery {delivery_reference} is {record.status} and is not the order's current "
                f"delivery ({order.delivery_reference or 'none'}).",
                "delivery_reference",
            )
        record.status = "VOIDED"
        record.void_reason_code = void_reason_code
        record.void_note = note
        record.voided_at = self._now_utc()
        order.delivery_reference = None
        order.order_status = "CONFIRMED"
        self._log(
            "DELIVERY_VOIDED",
            catering_order_reference=order.catering_order_reference,
            version_number=record.order_version_number,
            reason_code=void_reason_code,
            note=note,
            changed_fields=["delivery_reference", "order_status"],
        )
        return {
            "delivery_reference": record.delivery_reference,
            "catering_order_reference": record.catering_order_reference,
            "status": record.status,
            "void_reason_code": record.void_reason_code,
            "voided_at": record.voided_at,
            "order_status": order.order_status,
            "order_delivery_reference": order.delivery_reference,
        }

    # ------------------------------------------------------------------
    # reads
    # ------------------------------------------------------------------

    @tool
    def get_catering_order(
        self,
        catering_order_reference: Optional[str] = None,
        booking_reference: Optional[str] = None,
    ) -> dict:
        """Read one order back in full, by order reference or by room booking reference.

        Read-only. Supply exactly one lookup key. When a booking reference matches several
        orders, the most recently created live one is returned and the others are listed in
        related_order_references with their statuses, so a declined or withdrawn reference stays
        readable by supplying it directly.

        Args:
            catering_order_reference: Order to read, e.g. CAT-2026-0001.
            booking_reference: Room booking reference to read orders for, e.g. VB-214-0807.

        Returns:
            dict: the order identity, status and terminal codes, its current version detail,
            every version newest first, the stored checks, the delivery records and the peer
            reads it currently rests on.
        """
        if catering_order_reference is not None and not isinstance(catering_order_reference, str):
            return _error(
                "VALIDATION_ERROR",
                "catering_order_reference must be a string.",
                "catering_order_reference",
            )
        if booking_reference is not None and not isinstance(booking_reference, str):
            return _error("VALIDATION_ERROR", "booking_reference must be a string.", "booking_reference")
        if catering_order_reference is None and booking_reference is None:
            return _error(
                "VALIDATION_ERROR",
                "Supply catering_order_reference or booking_reference.",
                "catering_order_reference",
            )

        related: List[dict] = []
        order: Optional[CateringOrder] = None
        if catering_order_reference is not None:
            order = self.config.orders.get(catering_order_reference)
            if order is None:
                return _error(
                    "NOT_FOUND",
                    f"No catering order {catering_order_reference}.",
                    "catering_order_reference",
                )
            for other in self.config.orders.values():
                if other.booking_reference == order.booking_reference and (
                    other.catering_order_reference != order.catering_order_reference
                ):
                    related.append(
                        {
                            "catering_order_reference": other.catering_order_reference,
                            "order_status": other.order_status,
                        }
                    )
        else:
            matches = [
                o
                for o in self.config.orders.values()
                if o.booking_reference == booking_reference
            ]
            if not matches:
                return _error(
                    "NOT_FOUND",
                    f"No catering order for booking {booking_reference}.",
                    "booking_reference",
                )
            matches.sort(key=lambda o: (o.created_at, o.catering_order_reference))
            live = [o for o in matches if o.order_status not in ("DECLINED", "WITHDRAWN")]
            order = (live or matches)[-1]
            for other in matches:
                if other.catering_order_reference != order.catering_order_reference:
                    related.append(
                        {
                            "catering_order_reference": other.catering_order_reference,
                            "order_status": other.order_status,
                        }
                    )

        related.sort(key=lambda r: r["catering_order_reference"])
        version = self._version(order.catering_order_reference, order.current_version_number)
        booking = self._current_booking(order.booking_reference)
        confirmation = self._current_confirmation(order.session_reference)
        visit = self._current_visit(order.speaker_visit_reference)
        response = self._serialize_order(order)
        response["related_order_references"] = related
        response["current_version"] = self._serialize_version(version) if version else None
        response["versions"] = [
            self._serialize_version(v) for v in self._order_versions(order.catering_order_reference)
        ]
        response["checks"] = [
            self._serialize_check(c) for c in self._order_checks(order.catering_order_reference)
        ]
        response["deliveries"] = [
            self._serialize_delivery(d)
            for d in self._order_deliveries(order.catering_order_reference)
        ]
        response["basis_reads"] = {
            "room_booking": (
                {
                    "mirror_read_id": booking.mirror_read_id,
                    "booking_reference": booking.booking_reference,
                    "booking_version_number": booking.booking_version_number,
                    "booking_status": booking.booking_status,
                    "is_current": True,
                }
                if booking
                else None
            ),
            "headcount_confirmation": (
                {
                    "mirror_read_id": confirmation.mirror_read_id,
                    "headcount_confirmation_reference": confirmation.headcount_confirmation_reference,
                    "status": confirmation.status,
                    "confirmed_count": confirmation.confirmed_count,
                    "is_current": True,
                }
                if confirmation
                else None
            ),
            "speaker_visit": (
                {
                    "mirror_read_id": visit.mirror_read_id,
                    "visit_reference": visit.visit_reference,
                    "version_number": visit.version_number,
                    "dietary_code": visit.dietary_code,
                    "is_current": True,
                }
                if visit
                else None
            ),
        }
        return response

    @tool
    def list_catering_orders(
        self,
        booking_reference: Optional[str] = None,
        order_status: Optional[str] = None,
        service_local_date: Optional[str] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """List orders newest first, with combinable filters.

        Read-only discovery before checking, revising, accepting or reading an order back.
        Terminal orders are included and labelled with their status.

        Args:
            booking_reference: Restrict to orders tested against this room booking reference.
            order_status: RECORDED, CONFIRMED, DECLINED, WITHDRAWN or DELIVERED.
            service_local_date: Restrict to the current version's service date, YYYY-MM-DD.
            page: 1-based page number; default 1.
            page_size: Rows per page, 1-100; default 25.

        Returns:
            dict: page, page_size, total and items, each naming the order reference, status,
            version number, meeting kind, service date and time, room, count and delivery
            reference.
        """
        if booking_reference is not None and not isinstance(booking_reference, str):
            return _error("VALIDATION_ERROR", "booking_reference must be a string.", "booking_reference")
        if order_status is not None and (
            not isinstance(order_status, str) or order_status not in ORDER_STATUSES
        ):
            return _error(
                "VALIDATION_ERROR",
                f"order_status must be one of {', '.join(ORDER_STATUSES)}.",
                "order_status",
            )
        if service_local_date is not None:
            try:
                _iso_date(service_local_date)
            except ValueError:
                return _error(
                    "VALIDATION_ERROR", "service_local_date must be YYYY-MM-DD.", "service_local_date"
                )
        if page is None:
            page = 1
        if page_size is None:
            page_size = 25
        if not _is_int(page) or page < 1:
            return _error("VALIDATION_ERROR", "page must be an integer of at least 1.", "page")
        if not _is_int(page_size) or page_size < 1 or page_size > 100:
            return _error(
                "VALIDATION_ERROR", "page_size must be an integer between 1 and 100.", "page_size"
            )
        rows: List[dict] = []
        candidates = sorted(
            self.config.orders.values(),
            key=lambda o: (o.created_at, o.catering_order_reference),
            reverse=True,
        )
        for order in candidates:
            if booking_reference is not None and order.booking_reference != booking_reference:
                continue
            if order_status is not None and order.order_status != order_status:
                continue
            if service_local_date is not None:
                version = self._version(
                    order.catering_order_reference, order.current_version_number
                )
                if version is None or version.service_local_date != service_local_date:
                    continue
            rows.append(self._serialize_summary(order))
        start = (page - 1) * page_size
        return {
            "page": page,
            "page_size": page_size,
            "total": len(rows),
            "items": rows[start : start + page_size],
        }

    @tool
    def list_order_events(
        self,
        catering_order_reference: Optional[str] = None,
        mirror_read_id: Optional[str] = None,
        event_kind: Optional[str] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """List the append-only audit log newest first.

        Read-only. Every mirror read, void, order record, check, revision, status change and
        delivery write appears once and is never edited.

        Args:
            catering_order_reference: Restrict to events about one order.
            mirror_read_id: Restrict to events about one mirror read.
            event_kind: One of MIRROR_RECORDED, MIRROR_VOIDED, ORDER_RECORDED, ORDER_CHECKED,
                ORDER_ACCEPTED, ORDER_DECLINED, ORDER_REVISED, ORDER_WITHDRAWN,
                DELIVERY_RECORDED, DELIVERY_CORRECTED, DELIVERY_VOIDED.
            page: 1-based page number; default 1.
            page_size: Rows per page, 1-100; default 25.

        Returns:
            dict: page, page_size, total and items, each naming event_id, event_kind, the order
            or read it concerns, version number, reason code, changed fields and occurred_at.
        """
        if catering_order_reference is not None and not isinstance(catering_order_reference, str):
            return _error(
                "VALIDATION_ERROR",
                "catering_order_reference must be a string.",
                "catering_order_reference",
            )
        if mirror_read_id is not None and not isinstance(mirror_read_id, str):
            return _error("VALIDATION_ERROR", "mirror_read_id must be a string.", "mirror_read_id")
        if event_kind is not None and (
            not isinstance(event_kind, str) or event_kind not in EVENT_KINDS
        ):
            return _error(
                "VALIDATION_ERROR",
                f"event_kind must be one of {', '.join(EVENT_KINDS)}.",
                "event_kind",
            )
        if page is None:
            page = 1
        if page_size is None:
            page_size = 25
        if not _is_int(page) or page < 1:
            return _error("VALIDATION_ERROR", "page must be an integer of at least 1.", "page")
        if not _is_int(page_size) or page_size < 1 or page_size > 100:
            return _error(
                "VALIDATION_ERROR", "page_size must be an integer between 1 and 100.", "page_size"
            )
        rows: List[dict] = []
        candidates = sorted(
            self.config.events.values(), key=lambda e: e.event_id, reverse=True
        )
        for event in candidates:
            if (
                catering_order_reference is not None
                and event.catering_order_reference != catering_order_reference
            ):
                continue
            if mirror_read_id is not None and event.mirror_read_id != mirror_read_id:
                continue
            if event_kind is not None and event.event_kind != event_kind:
                continue
            rows.append(
                {
                    "event_id": event.event_id,
                    "event_kind": event.event_kind,
                    "catering_order_reference": event.catering_order_reference,
                    "mirror_read_id": event.mirror_read_id,
                    "reference": event.reference,
                    "version_number": event.version_number,
                    "reason_code": event.reason_code,
                    "note": event.note,
                    "changed_fields": list(event.changed_fields),
                    "occurred_at": event.occurred_at,
                }
            )
        start = (page - 1) * page_size
        return {
            "page": page,
            "page_size": page_size,
            "total": len(rows),
            "items": rows[start : start + page_size],
        }


TOOL_CLASS = CateringDesk
