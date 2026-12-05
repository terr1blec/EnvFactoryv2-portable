"""CarrierLink — the Linden Hill Dayton depot's collections-and-tracking console.

The depot books the Hollis Street parcel shop's collection against a printed
label's tracking number and publishes the dated scans that downstream delivery
change and claim desks read.  All state lives in ``CarrierLink.config``.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

try:  # named zone when tzdata is available, fixed EDT offset otherwise
    from zoneinfo import ZoneInfo

    LOCAL_TZ = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover - no tzdata on this runtime
    LOCAL_TZ = timezone(timedelta(hours=-4))

ServiceCode = Literal["UPS_GND", "UPS_3DS", "UPS_2DA", "UPS_NDA", "USPS_GA", "USPS_PM"]
WindowCode = Literal["MORNING", "AFTERNOON", "EVENING"]
EventTypeName = Literal["collected", "in_transit", "out_for_delivery", "delivered", "exception"]
ExceptionCode = Literal[
    "NO_ACCESS_FIRST_ATTEMPT",
    "NO_ACCESS_SECOND_ATTEMPT",
    "RECIPIENT_REFUSED",
    "WEATHER_DELAY",
    "MECHANICAL_DELAY",
    "ADDRESS_ISSUE",
    "DAMAGED_IN_NETWORK",
]
CancellationCode = Literal[
    "label_voided_by_shop", "label_replaced", "booking_error", "parcel_not_ready", "duplicate_booking"
]
CorrectionCode = Literal[
    "wrong_scan_time",
    "wrong_scan_location",
    "wrong_recipient_name",
    "wrong_reason_code",
    "wrong_revised_date",
    "wrong_tracking_number",
    "duplicate_scan",
    "scan_in_error",
]
CarrierCode = Literal["UPS", "USPS"]
ShipmentStatus = Literal[
    "awaiting_collection",
    "collected",
    "in_transit",
    "out_for_delivery",
    "delivered",
    "exception",
    "collection_cancelled",
]

WINDOW_ORDER = ["MORNING", "AFTERNOON", "EVENING"]
SERVICE_ORDER = ["UPS_GND", "UPS_3DS", "UPS_2DA", "UPS_NDA", "USPS_GA", "USPS_PM"]
EVENT_ORDER = ["collected", "in_transit", "out_for_delivery", "delivered", "exception"]
STATUS_CATALOG = [
    "awaiting_collection",
    "collected",
    "in_transit",
    "out_for_delivery",
    "delivered",
    "exception",
    "collection_cancelled",
]
SECTION_NAMES = [
    "depot_profile",
    "collection_windows",
    "service_transit_rules",
    "event_types",
    "exception_reasons",
    "cancellation_reasons",
    "correction_void_reasons",
    "status_catalog",
]

_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_TIME_RE = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]")
_TRACKING_RE = re.compile(r"[A-Z0-9]+")


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    payload = {"code": code, "message": message}
    if field is not None:
        payload["field"] = field
    return {"success": False, "error": payload}


def _parse_local_date(value) -> Optional[date]:
    if not isinstance(value, str) or _DATE_RE.fullmatch(value) is None:
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.isoformat() == value else None


def _parse_local_time(value) -> Optional[str]:
    if not isinstance(value, str):
        return None
    return value if _TIME_RE.fullmatch(value) else None


def _advance_service_days(start: date, days: int) -> date:
    """Advance over depot service days (Monday-Saturday), skipping Sundays."""
    current = start
    counted = 0
    while counted < days:
        current = current + timedelta(days=1)
        if current.weekday() != 6:
            counted += 1
    return current


class Address(BaseModel):
    city: str = Field(description="City, e.g. COLUMBUS.")
    state_province: str = Field(description="Two-letter state or province code, e.g. OH.")
    postal_code: str = Field(description="Five-digit postal code, e.g. 43215.")
    country_code: Literal["US"] = Field(default="US", description="Country code; the depot serves US only.")


class DepotProfile(BaseModel):
    depot_code: str = "LHD-DAYTON"
    depot_name: str = "Linden Hill Dayton Depot"
    service_address: str = "12 Hollis Street area, Linden Hill, Dayton, Ohio, USA"
    time_zone: str = "America/New_York"
    service_days: List[str] = Field(default_factory=lambda: ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"])
    open_local: str = "09:00"
    close_local: str = "18:00"
    same_day_cutoff_local: str = "13:30"
    tracking_number_min_length: int = 10
    tracking_number_max_length: int = 35
    facility_city: str = "DAYTON"
    facility_state_province: str = "OH"
    facility_postal_code: str = "45410"
    facility_country_code: Literal["US"] = "US"


class CollectionWindow(BaseModel):
    code: WindowCode
    label: str
    start_local: str
    end_local: str
    cutoff_local: str
    applies_to: Literal["shop", "standard"]


class ServiceTransitRule(BaseModel):
    service_code: ServiceCode
    carrier: CarrierCode
    service_name: str
    transit_days: int = Field(ge=1)
    delivers_sunday: bool = False


class EventTypeCatalog(BaseModel):
    event_type: EventTypeName
    display_label: str
    status_type_code: Literal["P", "I", "D", "X"]
    is_terminal: bool
    requires_recipient_name: bool
    requires_exception_reason: bool
    allows_revised_date: bool


class ExceptionReasonCode(BaseModel):
    code: ExceptionCode
    label: str
    counts_as_delivery_attempt: bool


class ReasonCode(BaseModel):
    category: Literal["cancellation", "correction_void"]
    code: str
    label: str


class FieldChange(BaseModel):
    field: str
    from_value: Optional[Union[str, int, float, Dict[str, str]]] = None
    to_value: Optional[Union[str, int, float, Dict[str, str]]] = None


class BookingCorrection(BaseModel):
    reason_code: str
    note: str
    changed_fields: List[FieldChange] = Field(default_factory=list)
    recorded_at: str


class CancellationRecord(BaseModel):
    reason_code: str
    note: Optional[str] = None
    cancelled_at: str


class CollectionBooking(BaseModel):
    collection_reference: str
    tracking_number: str
    carrier: CarrierCode
    service_code: ServiceCode
    collection_date: str
    window_code: WindowCode
    window_start_local: str
    window_end_local: str
    package_count: int = Field(ge=1)
    total_weight_lb: float = Field(gt=0)
    recipient_name: str
    destination: Address
    status: Literal["booked", "collected", "cancelled"] = "booked"
    correction_history: List[BookingCorrection] = Field(default_factory=list)
    cancellation: Optional[CancellationRecord] = None
    created_at: str
    updated_at: str


class PreviousValue(BaseModel):
    field: str
    value: Optional[Union[str, int, float, Dict[str, str]]] = None


class RevisionEntry(BaseModel):
    revision: int
    reason_code: str
    note: str
    previous: PreviousValue
    recorded_at: str


class VoidInfo(BaseModel):
    voided_at: str
    void_reason_code: str
    void_note: str


class TrackingEvent(BaseModel):
    event_id: str
    tracking_number: str
    sequence: int = Field(ge=1)
    event_type: EventTypeName
    status_type_code: Literal["P", "I", "D", "X"]
    event_local_date: str
    event_local_time: str
    event_local_timestamp: str
    location: Address
    recipient_name: Optional[str] = None
    exception_reason_code: Optional[ExceptionCode] = None
    revised_expected_local_delivery_date: Optional[str] = None
    revision: int = Field(ge=1, default=1)
    revision_history: List[RevisionEntry] = Field(default_factory=list)
    void: Optional[VoidInfo] = None
    recorded_at: str


class TrackingShipment(BaseModel):
    tracking_number: str
    carrier: CarrierCode
    service_code: ServiceCode
    collection_reference: str
    recipient_name: str
    destination: Address
    current_status: ShipmentStatus = "awaiting_collection"
    current_status_local_at: Optional[str] = None
    collected_local_at: Optional[str] = None
    expected_local_delivery_date: Optional[str] = None
    expected_source: Optional[Literal["collection_transit_days", "exception_revision"]] = None
    out_for_delivery_local_at: Optional[str] = None
    first_delivery_attempt_local_at: Optional[str] = None
    delivered_local_date: Optional[str] = None
    delivered_local_time: Optional[str] = None
    delivered_recipient_name: Optional[str] = None
    live_event_count: int = Field(ge=0, default=0)
    created_at: str
    updated_at: str


def _default_windows() -> Dict[str, CollectionWindow]:
    rows = [
        CollectionWindow(
            code="MORNING", label="Morning collection", start_local="09:30",
            end_local="11:30", cutoff_local="08:30", applies_to="standard",
        ),
        CollectionWindow(
            code="AFTERNOON", label="Afternoon collection", start_local="14:00",
            end_local="16:00", cutoff_local="13:30", applies_to="shop",
        ),
        CollectionWindow(
            code="EVENING", label="Evening collection", start_local="16:00",
            end_local="18:00", cutoff_local="15:30", applies_to="standard",
        ),
    ]
    return {row.code: row for row in rows}


def _default_services() -> Dict[str, ServiceTransitRule]:
    rows = [
        ServiceTransitRule(service_code="UPS_GND", carrier="UPS", service_name="UPS Ground", transit_days=1),
        ServiceTransitRule(service_code="UPS_3DS", carrier="UPS", service_name="UPS 3 Day Select", transit_days=3),
        ServiceTransitRule(service_code="UPS_2DA", carrier="UPS", service_name="UPS 2nd Day Air", transit_days=2),
        ServiceTransitRule(service_code="UPS_NDA", carrier="UPS", service_name="UPS Next Day Air", transit_days=1),
        ServiceTransitRule(service_code="USPS_GA", carrier="USPS", service_name="USPS Ground Advantage", transit_days=2),
        ServiceTransitRule(service_code="USPS_PM", carrier="USPS", service_name="USPS Priority Mail", transit_days=1),
    ]
    return {row.service_code: row for row in rows}


def _default_event_types() -> Dict[str, EventTypeCatalog]:
    rows = [
        EventTypeCatalog(
            event_type="collected", display_label="Collected", status_type_code="P",
            is_terminal=False, requires_recipient_name=False,
            requires_exception_reason=False, allows_revised_date=False,
        ),
        EventTypeCatalog(
            event_type="in_transit", display_label="In transit", status_type_code="I",
            is_terminal=False, requires_recipient_name=False,
            requires_exception_reason=False, allows_revised_date=False,
        ),
        EventTypeCatalog(
            event_type="out_for_delivery", display_label="Out for delivery", status_type_code="I",
            is_terminal=False, requires_recipient_name=False,
            requires_exception_reason=False, allows_revised_date=False,
        ),
        EventTypeCatalog(
            event_type="delivered", display_label="Delivered", status_type_code="D",
            is_terminal=True, requires_recipient_name=True,
            requires_exception_reason=False, allows_revised_date=False,
        ),
        EventTypeCatalog(
            event_type="exception", display_label="Exception", status_type_code="X",
            is_terminal=False, requires_recipient_name=False,
            requires_exception_reason=True, allows_revised_date=True,
        ),
    ]
    return {row.event_type: row for row in rows}


def _default_exception_reasons() -> Dict[str, ExceptionReasonCode]:
    rows = [
        ExceptionReasonCode(code="NO_ACCESS_FIRST_ATTEMPT", label="No access, first attempt", counts_as_delivery_attempt=True),
        ExceptionReasonCode(code="NO_ACCESS_SECOND_ATTEMPT", label="No access, second attempt", counts_as_delivery_attempt=True),
        ExceptionReasonCode(code="RECIPIENT_REFUSED", label="Recipient refused the parcel", counts_as_delivery_attempt=True),
        ExceptionReasonCode(code="WEATHER_DELAY", label="Weather delay", counts_as_delivery_attempt=False),
        ExceptionReasonCode(code="MECHANICAL_DELAY", label="Mechanical delay", counts_as_delivery_attempt=False),
        ExceptionReasonCode(code="ADDRESS_ISSUE", label="Address issue", counts_as_delivery_attempt=False),
        ExceptionReasonCode(code="DAMAGED_IN_NETWORK", label="Damaged in network", counts_as_delivery_attempt=False),
    ]
    return {row.code: row for row in rows}


def _default_reason_codes() -> Dict[str, ReasonCode]:
    rows = [
        ReasonCode(category="cancellation", code="label_voided_by_shop", label="Label voided by the shop"),
        ReasonCode(category="cancellation", code="label_replaced", label="Label replaced by shop"),
        ReasonCode(category="cancellation", code="booking_error", label="Booking keyed in error"),
        ReasonCode(category="cancellation", code="parcel_not_ready", label="Parcel not ready for collection"),
        ReasonCode(category="cancellation", code="duplicate_booking", label="Duplicate booking"),
        ReasonCode(category="correction_void", code="wrong_scan_time", label="Wrong scan time"),
        ReasonCode(category="correction_void", code="wrong_scan_location", label="Wrong scan location"),
        ReasonCode(category="correction_void", code="wrong_recipient_name", label="Wrong recipient name"),
        ReasonCode(category="correction_void", code="wrong_reason_code", label="Wrong exception reason code"),
        ReasonCode(category="correction_void", code="wrong_revised_date", label="Wrong revised delivery date"),
        ReasonCode(category="correction_void", code="wrong_tracking_number", label="Wrong tracking number"),
        ReasonCode(category="correction_void", code="duplicate_scan", label="Duplicate scan"),
        ReasonCode(category="correction_void", code="scan_in_error", label="Scan recorded in error"),
    ]
    return {row.code: row for row in rows}


class CarrierLinkState(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    depot_profile: DepotProfile = Field(default_factory=DepotProfile)
    collection_windows: Dict[str, CollectionWindow] = Field(default_factory=_default_windows)
    service_transit_rules: Dict[str, ServiceTransitRule] = Field(default_factory=_default_services)
    event_types: Dict[str, EventTypeCatalog] = Field(default_factory=_default_event_types)
    exception_reasons: Dict[str, ExceptionReasonCode] = Field(default_factory=_default_exception_reasons)
    reason_codes: Dict[str, ReasonCode] = Field(default_factory=_default_reason_codes)
    bookings: Dict[str, CollectionBooking] = Field(default_factory=dict)
    shipments: Dict[str, TrackingShipment] = Field(default_factory=dict)
    events: Dict[str, TrackingEvent] = Field(default_factory=dict)


AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": [
        "/current_time",
        "/bookings",
        "/shipments",
        "/events",
        "/depot_profile",
        "/collection_windows",
        "/service_transit_rules",
        "/event_types",
        "/exception_reasons",
        "/reason_codes",
    ],
    "collections": {
        "/bookings": {"key": "collection_reference"},
        "/shipments": {"key": "tracking_number"},
        "/events": {"key": "event_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring: links and derived booking status.

    One shipment exists per tracking number and points at the booking that currently
    owns it. A cancelled booking superseded by a re-booking of the same tracking number
    stays readable without owning that shipment.
    """
    state = CarrierLinkState(**after)
    live_collected = {
        event.tracking_number
        for event in state.events.values()
        if event.void is None and event.event_type == "collected"
    }
    for event_id, event in state.events.items():
        if event.tracking_number not in state.shipments:
            raise ValueError(
                f"event {event_id}: tracking_number {event.tracking_number} has no shipment; "
                "record scans only against a booked tracking number"
            )
    for tracking, shipment in state.shipments.items():
        owner = state.bookings.get(shipment.collection_reference)
        if owner is None:
            raise ValueError(
                f"shipment {tracking}: collection_reference {shipment.collection_reference} has no "
                "CollectionBooking; the shipment must point at the booking that owns it"
            )
        if owner.tracking_number != tracking:
            raise ValueError(
                f"shipment {tracking}: owning booking {owner.collection_reference} carries "
                f"tracking_number {owner.tracking_number}; the two must match"
            )
        if owner.status == "cancelled" and shipment.current_status != "collection_cancelled":
            raise ValueError(
                f"shipment {tracking}: current_status {shipment.current_status} conflicts with "
                f"cancelled booking {owner.collection_reference}; the accepted value is "
                "collection_cancelled"
            )
    for ref, booking in state.bookings.items():
        shipment = state.shipments.get(booking.tracking_number)
        if shipment is None:
            raise ValueError(
                f"booking {ref}: tracking_number {booking.tracking_number} has no TrackingShipment; "
                "every booking needs a shipment keyed by its tracking number"
            )
        if shipment.collection_reference != ref:
            if booking.status != "cancelled":
                raise ValueError(
                    f"booking {ref}: tracking_number {booking.tracking_number} is now owned by booking "
                    f"{shipment.collection_reference}; only a cancelled booking may be superseded, "
                    f"so status {booking.status} must be cancelled"
                )
            continue
        expected = "cancelled" if booking.status == "cancelled" else (
            "collected" if booking.tracking_number in live_collected else "booked"
        )
        if booking.status != expected:
            raise ValueError(
                f"booking {ref}: status {booking.status} conflicts with its live scans; "
                f"the accepted value is {expected}"
            )


class CarrierLink:
    """The Linden Hill Dayton depot's collections-and-tracking console."""

    def __init__(self, config: dict):
        self.config = CarrierLinkState(**config)

    # ------------------------------------------------------------------ clock
    def _now(self) -> datetime:
        raw = self.config.current_time
        try:
            parsed = datetime.fromisoformat(raw)
        except (TypeError, ValueError):
            parsed = datetime(2026, 7, 20, 14, 0, tzinfo=timezone.utc)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(LOCAL_TZ)

    def _now_iso(self) -> str:
        return self._now().isoformat()

    def _today(self) -> date:
        return self._now().date()

    def _local_ts(self, day: date, clock: str) -> str:
        hour, minute = clock.split(":")
        return datetime(day.year, day.month, day.day, int(hour), int(minute), tzinfo=LOCAL_TZ).isoformat()

    def _ts(self, value: str) -> datetime:
        return datetime.fromisoformat(value).astimezone(LOCAL_TZ)

    # ------------------------------------------------------------- validators
    def _weight(self, value):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        try:
            amount = Decimal(str(value))
        except Exception:
            return None
        if not amount.is_finite():
            return None
        amount = amount.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
        if amount <= 0:
            return None
        return float(amount)

    def _address(self, value, field: str = "destination"):
        if not isinstance(value, dict):
            return None, _err("invalid_destination", "destination must be an object with city, "
                              "state_province, postal_code and optional country_code.", field)
        unknown = sorted(set(value) - {"city", "state_province", "postal_code", "country_code"})
        if unknown:
            return None, _err("invalid_destination",
                              f"destination does not accept {', '.join(unknown)}; "
                              "accepted keys are city, state_province, postal_code, country_code.", field)
        city = value.get("city")
        state = value.get("state_province")
        postal = value.get("postal_code")
        country = value.get("country_code", "US")
        if not isinstance(city, str) or not city.strip() or len(city) > 60:
            return None, _err("invalid_destination",
                              "destination.city must be a non-blank city name of at most 60 characters.",
                              "destination.city")
        if not isinstance(state, str) or re.fullmatch(r"[A-Za-z]{2}", state) is None:
            return None, _err("invalid_destination",
                              "destination.state_province must be a two-letter code such as OH.",
                              "destination.state_province")
        if not isinstance(postal, str) or re.fullmatch(r"[0-9]{5}", postal) is None:
            return None, _err("invalid_destination",
                              "destination.postal_code must be a five-digit string such as 43215.",
                              "destination.postal_code")
        if country != "US":
            return None, _err("invalid_destination", "destination.country_code must be US.",
                              "destination.country_code")
        return Address(city=city, state_province=state, postal_code=postal, country_code="US"), None

    def _recipient(self, value, field: str = "recipient_name"):
        if not isinstance(value, str):
            return None, _err("invalid_recipient_name",
                              "recipient_name must be a string of 1 to 80 characters.", field)
        if not value.strip() or len(value) > 80:
            return None, _err("invalid_recipient_name",
                              "recipient_name must be a non-blank string of 1 to 80 characters.", field)
        return value, None

    def _tracking(self, value):
        if not isinstance(value, str):
            return None
        normalized = value.upper()
        profile = self.config.depot_profile
        if not (_TRACKING_RE.fullmatch(normalized) is not None
                and profile.tracking_number_min_length <= len(normalized)
                <= profile.tracking_number_max_length):
            return None
        return normalized

    def _next_id(self, prefix: str, existing: List[str]) -> str:
        stamp = self._today().strftime("%Y%m%d")
        head = f"{prefix}-{stamp}-"
        used = {value for value in existing if value.startswith(head)}
        number = 1
        while f"{head}{number:04d}" in used:
            number += 1
        return f"{head}{number:04d}"

    # --------------------------------------------------------------- lookups
    def _all_events(self, tracking_number: str) -> List[TrackingEvent]:
        rows = [e for e in self.config.events.values() if e.tracking_number == tracking_number]
        return sorted(rows, key=lambda e: (e.sequence, e.event_id))

    def _live_events(self, tracking_number: str) -> List[TrackingEvent]:
        return [e for e in self._all_events(tracking_number) if e.void is None]

    def _owner_booking(self, tracking_number: str) -> Optional[CollectionBooking]:
        shipment = self.config.shipments.get(tracking_number)
        if shipment is None:
            return None
        return self.config.bookings.get(shipment.collection_reference)

    def _event(self, tracking_number: str, event_id: str) -> Optional[TrackingEvent]:
        if not isinstance(event_id, str):
            return None
        row = self.config.events.get(event_id)
        if row is None or row.tracking_number != tracking_number:
            return None
        return row

    # ---------------------------------------------------------- serialisation
    def _booking_out(self, booking: CollectionBooking) -> dict:
        return {
            "collection_reference": booking.collection_reference,
            "tracking_number": booking.tracking_number,
            "carrier": booking.carrier,
            "service_code": booking.service_code,
            "collection_date": booking.collection_date,
            "window_code": booking.window_code,
            "window_start_local": booking.window_start_local,
            "window_end_local": booking.window_end_local,
            "package_count": booking.package_count,
            "total_weight_lb": booking.total_weight_lb,
            "recipient_name": booking.recipient_name,
            "destination": booking.destination.model_dump(),
            "status": booking.status,
            "correction_history": [
                {
                    "reason_code": entry.reason_code,
                    "note": entry.note,
                    "changed_fields": [
                        {"field": change.field, "from": change.from_value, "to": change.to_value}
                        for change in entry.changed_fields
                    ],
                    "recorded_at": entry.recorded_at,
                }
                for entry in booking.correction_history
            ],
            "cancellation": None if booking.cancellation is None else booking.cancellation.model_dump(),
            "created_at": booking.created_at,
            "updated_at": booking.updated_at,
        }

    def _shipment_out(self, shipment: TrackingShipment, include_events: bool = False) -> dict:
        payload = {
            "tracking_number": shipment.tracking_number,
            "carrier": shipment.carrier,
            "service_code": shipment.service_code,
            "collection_reference": shipment.collection_reference,
            "recipient_name": shipment.recipient_name,
            "destination": shipment.destination.model_dump(),
            "current_status": shipment.current_status,
            "current_status_local_at": shipment.current_status_local_at,
            "collected_local_at": shipment.collected_local_at,
            "expected_local_delivery_date": shipment.expected_local_delivery_date,
            "expected_source": shipment.expected_source,
            "out_for_delivery_local_at": shipment.out_for_delivery_local_at,
            "first_delivery_attempt_local_at": shipment.first_delivery_attempt_local_at,
            "delivered_local_date": shipment.delivered_local_date,
            "delivered_local_time": shipment.delivered_local_time,
            "delivered_recipient_name": shipment.delivered_recipient_name,
            "live_event_count": shipment.live_event_count,
            "created_at": shipment.created_at,
            "updated_at": shipment.updated_at,
        }
        if include_events:
            payload["events"] = [self._event_out(e) for e in self._live_events(shipment.tracking_number)]
        return payload

    def _booking_status(self, booking: CollectionBooking) -> Optional[str]:
        shipment = self.config.shipments.get(booking.tracking_number)
        if shipment is None:
            return None
        if booking.status == "cancelled":
            return "collection_cancelled"
        return shipment.current_status

    def _shipment_summary(self, shipment: TrackingShipment) -> dict:
        booking = self.config.bookings.get(shipment.collection_reference)
        return {
            "tracking_number": shipment.tracking_number,
            "carrier": shipment.carrier,
            "service_code": shipment.service_code,
            "collection_reference": shipment.collection_reference,
            "collection_date": None if booking is None else booking.collection_date,
            "destination_city": shipment.destination.city,
            "recipient_name": shipment.recipient_name,
            "current_status": shipment.current_status,
            "current_status_local_at": shipment.current_status_local_at,
            "expected_local_delivery_date": shipment.expected_local_delivery_date,
            "expected_source": shipment.expected_source,
            "delivered_local_date": shipment.delivered_local_date,
            "live_event_count": shipment.live_event_count,
        }

    def _event_out(self, event: TrackingEvent) -> dict:
        return {
            "event_id": event.event_id,
            "tracking_number": event.tracking_number,
            "sequence": event.sequence,
            "event_type": event.event_type,
            "status_type_code": event.status_type_code,
            "event_local_date": event.event_local_date,
            "event_local_time": event.event_local_time,
            "event_local_timestamp": event.event_local_timestamp,
            "location": event.location.model_dump(),
            "recipient_name": event.recipient_name,
            "exception_reason_code": event.exception_reason_code,
            "revised_expected_local_delivery_date": event.revised_expected_local_delivery_date,
            "revision": event.revision,
            "revision_history": [entry.model_dump() for entry in event.revision_history],
            "void": None if event.void is None else event.void.model_dump(),
            "recorded_at": event.recorded_at,
        }

    # ----------------------------------------------------------- derivation
    def _recompute(self, tracking_number: str) -> TrackingShipment:
        shipment = self.config.shipments[tracking_number]
        booking = self._owner_booking(tracking_number)
        live = self._live_events(tracking_number)
        stamp = self._now_iso()
        cancelled = booking is not None and booking.status == "cancelled"
        if cancelled:
            shipment.current_status = "collection_cancelled"
            shipment.current_status_local_at = None
        elif not live:
            shipment.current_status = "awaiting_collection"
            shipment.current_status_local_at = None
        else:
            shipment.current_status = live[-1].event_type
            shipment.current_status_local_at = live[-1].event_local_timestamp
        collected = next((e for e in live if e.event_type == "collected"), None)
        shipment.collected_local_at = None if collected is None else collected.event_local_timestamp
        out_for_delivery = next((e for e in live if e.event_type == "out_for_delivery"), None)
        shipment.out_for_delivery_local_at = (
            None if out_for_delivery is None else out_for_delivery.event_local_timestamp
        )
        delivered = next((e for e in live if e.event_type == "delivered"), None)
        if delivered is None:
            shipment.delivered_local_date = None
            shipment.delivered_local_time = None
            shipment.delivered_recipient_name = None
        else:
            shipment.delivered_local_date = delivered.event_local_date
            shipment.delivered_local_time = delivered.event_local_time
            shipment.delivered_recipient_name = delivered.recipient_name
        attempts = [
            e for e in live
            if e.event_type == "exception"
            and e.exception_reason_code is not None
            and self.config.exception_reasons[e.exception_reason_code].counts_as_delivery_attempt
        ]
        shipment.first_delivery_attempt_local_at = (
            None if not attempts else attempts[0].event_local_timestamp
        )
        revised = [
            e for e in live
            if e.event_type == "exception" and e.revised_expected_local_delivery_date is not None
        ]
        if revised:
            shipment.expected_local_delivery_date = revised[-1].revised_expected_local_delivery_date
            shipment.expected_source = "exception_revision"
        elif collected is not None:
            rule = self.config.service_transit_rules[shipment.service_code]
            start = _parse_local_date(collected.event_local_date)
            shipment.expected_local_delivery_date = _advance_service_days(start, rule.transit_days).isoformat()
            shipment.expected_source = "collection_transit_days"
        else:
            shipment.expected_local_delivery_date = None
            shipment.expected_source = None
        shipment.live_event_count = len(live)
        shipment.updated_at = stamp
        if booking is not None and booking.status != "cancelled":
            derived = "collected" if collected is not None else "booked"
            if booking.status != derived:
                booking.status = derived
                booking.updated_at = stamp
        return shipment

    # --------------------------------------------------------------- tools
    @tool
    def get_reference_data(self, sections: Optional[List[str]] = None) -> dict:
        """Read the depot's fixed reference tables and policy values.

        Args:
            sections: Optional subset of depot_profile, collection_windows,
                service_transit_rules, event_types, exception_reasons,
                cancellation_reasons, correction_void_reasons, status_catalog.
                Omit to return every section.

        Returns:
            A dict holding the requested sections; each section carries the
            values book_collection and the scan tools accept.
        """
        if sections is None:
            wanted = list(SECTION_NAMES)
        else:
            if not isinstance(sections, list) or any(not isinstance(s, str) for s in sections):
                return _err("invalid_section", "sections must be a list of section names.", "sections")
            wanted = []
            for name in sections:
                if name not in SECTION_NAMES:
                    return _err("invalid_section",
                                "Unknown reference section requested; accepted sections are "
                                + ", ".join(SECTION_NAMES) + ".", "sections")
                if name not in wanted:
                    wanted.append(name)
        payload: dict = {}
        for name in wanted:
            if name == "depot_profile":
                payload[name] = self.config.depot_profile.model_dump()
            elif name == "collection_windows":
                payload[name] = [self.config.collection_windows[c].model_dump() for c in WINDOW_ORDER]
            elif name == "service_transit_rules":
                payload[name] = [self.config.service_transit_rules[c].model_dump() for c in SERVICE_ORDER]
            elif name == "event_types":
                payload[name] = [self.config.event_types[c].model_dump() for c in EVENT_ORDER]
            elif name == "exception_reasons":
                payload[name] = [row.model_dump() for row in self.config.exception_reasons.values()]
            elif name == "cancellation_reasons":
                payload[name] = [
                    row.model_dump() for row in self.config.reason_codes.values()
                    if row.category == "cancellation"
                ]
            elif name == "correction_void_reasons":
                payload[name] = [
                    row.model_dump() for row in self.config.reason_codes.values()
                    if row.category == "correction_void"
                ]
            else:
                payload[name] = list(STATUS_CATALOG)
        return {"success": True, **payload}

    @tool
    def book_collection(
        self,
        tracking_number: str,
        service_code: ServiceCode,
        collection_date: str,
        package_count: int,
        total_weight_lb: float,
        recipient_name: str,
        destination: Dict[str, str],
        window_code: WindowCode = "AFTERNOON",
    ) -> dict:
        """Book the shop's parcel collection against a printed label's tracking number.

        Creates the depot booking and the tracking shipment. The tracking number
        must be 10-35 alphanumeric characters and not already held by a live
        booking; the carrier is derived from the service code. A same-day booking
        is refused once the selected window's cut-off has passed.

        Args:
            tracking_number: Carrier tracking number from the printed label.
            service_code: Label service from service_transit_rules.
            collection_date: Local collection date YYYY-MM-DD, today or later, Monday-Saturday.
            package_count: Parcels handed over, at least 1.
            total_weight_lb: Total weight in pounds, greater than 0, one decimal.
            recipient_name: Person receiving at the destination, 1-80 characters.
            destination: Object with city, state_province, postal_code and optional country_code (US).
            window_code: MORNING, AFTERNOON (default) or EVENING.

        Returns:
            The booking with its collection_reference, window times and a shipment
            summary in status awaiting_collection; refusals return an error object.
        """
        tracking = self._tracking(tracking_number)
        if tracking is None:
            profile = self.config.depot_profile
            return _err("invalid_tracking_number",
                        f"tracking_number must be {profile.tracking_number_min_length}-to-"
                        f"{profile.tracking_number_max_length} alphanumeric characters, "
                        "for example 1Z999AA10123456784.", "tracking_number")
        for booking in self.config.bookings.values():
            if booking.tracking_number == tracking and booking.status != "cancelled":
                return _err("tracking_number_in_use",
                            f"tracking_number {tracking} is already held by live booking "
                            f"{booking.collection_reference}; cancel that booking first.",
                            "tracking_number")
        if not isinstance(service_code, str) or service_code not in self.config.service_transit_rules:
            return _err("unknown_service_code",
                        "service_code is not in the depot transit table; supported codes are "
                        + ", ".join(SERVICE_ORDER) + ".", "service_code")
        rule = self.config.service_transit_rules[service_code]
        if not isinstance(window_code, str) or window_code not in self.config.collection_windows:
            return _err("unknown_window_code",
                        "window_code must be one of " + ", ".join(WINDOW_ORDER) + ".", "window_code")
        window = self.config.collection_windows[window_code]
        day = _parse_local_date(collection_date)
        if day is None:
            return _err("invalid_collection_date",
                        "collection_date must be a local YYYY-MM-DD date such as 2026-07-20.",
                        "collection_date")
        today = self._today()
        if day < today:
            return _err("collection_date_in_past",
                        f"collection_date {day.isoformat()} is before today's local date "
                        f"{today.isoformat()}.", "collection_date")
        if day.weekday() == 6:
            return _err("collection_date_not_service_day",
                        f"collection_date {day.isoformat()} is a Sunday; the depot collects Monday-Saturday.",
                        "collection_date")
        if day == today and self._now().strftime("%H:%M") > window.cutoff_local:
            return _err("past_window_cutoff",
                        f"The {window.code} window cut-off is {window.cutoff_local} local and the current "
                        "local time is later; book a later date or another window.", "window_code")
        if isinstance(package_count, bool) or not isinstance(package_count, int) or package_count < 1:
            return _err("invalid_package_count", "package_count must be an integer of at least 1.",
                        "package_count")
        weight = self._weight(total_weight_lb)
        if weight is None:
            return _err("invalid_total_weight",
                        "total_weight_lb must be a finite number greater than 0 with at most one decimal, "
                        "for example 6.0.", "total_weight_lb")
        recipient, problem = self._recipient(recipient_name)
        if problem is not None:
            return problem
        address, problem = self._address(destination)
        if problem is not None:
            return problem
        stamp = self._now_iso()
        reference = self._next_id("PU", list(self.config.bookings.keys()))
        try:
            booking = CollectionBooking(
                collection_reference=reference,
                tracking_number=tracking,
                carrier=rule.carrier,
                service_code=rule.service_code,
                collection_date=day.isoformat(),
                window_code=window.code,
                window_start_local=window.start_local,
                window_end_local=window.end_local,
                package_count=package_count,
                total_weight_lb=weight,
                recipient_name=recipient,
                destination=address,
                status="booked",
                created_at=stamp,
                updated_at=stamp,
            )
            shipment = TrackingShipment(
                tracking_number=tracking,
                carrier=rule.carrier,
                service_code=rule.service_code,
                collection_reference=reference,
                recipient_name=recipient,
                destination=address,
                current_status="awaiting_collection",
                live_event_count=0,
                created_at=stamp,
                updated_at=stamp,
            )
        except ValidationError:
            return _err("booking_rejected",
                        "The booking values could not be stored; check the tracking number, weight, "
                        "package count, recipient name and destination.")
        self.config.bookings[reference] = booking
        self.config.shipments[tracking] = shipment
        return {
            "success": True,
            **self._booking_out(booking),
            "shipment": {
                "tracking_number": shipment.tracking_number,
                "carrier": shipment.carrier,
                "service_code": shipment.service_code,
                "collection_reference": shipment.collection_reference,
                "current_status": shipment.current_status,
                "current_status_local_at": shipment.current_status_local_at,
                "expected_local_delivery_date": shipment.expected_local_delivery_date,
                "expected_source": shipment.expected_source,
                "live_event_count": shipment.live_event_count,
            },
        }

    @tool
    def get_collection(self, collection_reference: str) -> dict:
        """Read one depot booking by its collection reference.

        Args:
            collection_reference: Depot-issued identity PU-YYYYMMDD-NNNN returned by
                book_collection or list_collections.

        Returns:
            The booking with its window times, correction history, cancellation and a
            shipment summary (current status, expected local delivery date, live event
            count); cancelled bookings stay readable.
        """
        if not isinstance(collection_reference, str) or collection_reference not in self.config.bookings:
            return _err("unknown_collection_reference",
                        "No collection booking exists for that reference.", "collection_reference")
        booking = self.config.bookings[collection_reference]
        shipment = self.config.shipments.get(booking.tracking_number)
        summary = None
        if shipment is not None:
            owns = shipment.collection_reference == booking.collection_reference
            summary = {
                "tracking_number": shipment.tracking_number,
                "current_status": self._booking_status(booking),
                "current_status_local_at": shipment.current_status_local_at if owns else None,
                "expected_local_delivery_date": (
                    shipment.expected_local_delivery_date if owns else None
                ),
                "expected_source": shipment.expected_source if owns else None,
                "live_event_count": shipment.live_event_count if owns else 0,
            }
        return {"success": True, **self._booking_out(booking), "shipment": summary}

    @tool
    def list_collections(
        self,
        collection_date_from: Optional[str] = None,
        collection_date_to: Optional[str] = None,
        window_code: Optional[WindowCode] = None,
        status: Optional[Literal["booked", "collected", "cancelled"]] = None,
        carrier: Optional[CarrierCode] = None,
        destination_city: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Find depot bookings by date range, window, status, carrier or destination city.

        All filters are optional and combined with AND; unknown filter values simply
        match nothing. Cancelled bookings are included.

        Args:
            collection_date_from: Inclusive lower local collection date YYYY-MM-DD.
            collection_date_to: Inclusive upper local collection date YYYY-MM-DD.
            window_code: MORNING, AFTERNOON or EVENING.
            status: booked, collected or cancelled.
            carrier: UPS or USPS.
            destination_city: Destination city, matched case-insensitively.
            page: 1-based page number; defaults to 1.
            per_page: Rows per page, 1-100; defaults to 20.

        Returns:
            A page of booking summaries with pagination metadata (page, per_page, total,
            total_pages); each row carries its collection_reference and current_status.
        """
        bounds = {}
        for name, value in (("collection_date_from", collection_date_from),
                            ("collection_date_to", collection_date_to)):
            if value is None:
                continue
            parsed = _parse_local_date(value)
            if parsed is None:
                return _err("invalid_collection_date",
                            f"{name} must be a local YYYY-MM-DD date such as 2026-07-20.", name)
            bounds[name] = parsed.isoformat()
        if status is not None and status not in ("booked", "collected", "cancelled"):
            return _err("unknown_status",
                        "status must be booked, collected or cancelled.", "status")
        if carrier is not None and carrier not in ("UPS", "USPS"):
            return _err("unknown_carrier", "carrier must be UPS or USPS.", "carrier")
        window_filter = None
        if window_code is not None:
            if not isinstance(window_code, str):
                return _err("unknown_window_code",
                            "window_code must be one of " + ", ".join(WINDOW_ORDER) + ".", "window_code")
            window_filter = window_code
        city_filter = None
        if destination_city is not None:
            if not isinstance(destination_city, str):
                return _err("invalid_filter", "destination_city must be a string.", "destination_city")
            city_filter = destination_city.strip().upper()
        checked = self._page_args(page, per_page)
        if checked is None:
            return _err("invalid_pagination", "page must be at least 1 and per_page must be 1-100.")
        page_no, page_size = checked
        rows = []
        for booking in sorted(self.config.bookings.values(), key=lambda b: b.collection_reference):
            if "collection_date_from" in bounds and booking.collection_date < bounds["collection_date_from"]:
                continue
            if "collection_date_to" in bounds and booking.collection_date > bounds["collection_date_to"]:
                continue
            if window_filter is not None and booking.window_code != window_filter:
                continue
            if status is not None and booking.status != status:
                continue
            if carrier is not None and booking.carrier != carrier:
                continue
            if city_filter is not None and booking.destination.city.upper() != city_filter:
                continue
            shipment = self.config.shipments.get(booking.tracking_number)
            rows.append({
                "collection_reference": booking.collection_reference,
                "tracking_number": booking.tracking_number,
                "carrier": booking.carrier,
                "service_code": booking.service_code,
                "collection_date": booking.collection_date,
                "window_code": booking.window_code,
                "window_start_local": booking.window_start_local,
                "window_end_local": booking.window_end_local,
                "package_count": booking.package_count,
                "total_weight_lb": booking.total_weight_lb,
                "recipient_name": booking.recipient_name,
                "destination_city": booking.destination.city,
                "status": booking.status,
                "current_status": self._booking_status(booking),
            })
        total = len(rows)
        start = (page_no - 1) * page_size
        return {
            "success": True,
            "collections": rows[start:start + page_size],
            "pagination": {
                "page": page_no,
                "per_page": page_size,
                "total": total,
                "total_pages": (total + page_size - 1) // page_size,
            },
        }

    @tool
    def correct_collection(
        self,
        collection_reference: str,
        reason_code: CorrectionCode,
        note: str,
        collection_date: Optional[str] = None,
        window_code: Optional[WindowCode] = None,
        package_count: Optional[int] = None,
        total_weight_lb: Optional[float] = None,
        recipient_name: Optional[str] = None,
        destination: Optional[Dict[str, str]] = None,
    ) -> dict:
        """Amend a depot booking before the parcel is scanned, keeping a correction history.

        Allowed only while no live collected scan exists; the tracking number and the
        carrier cannot be changed, and a different label means cancelling and re-booking.
        Every changed field is appended with its previous and new value.

        Args:
            collection_reference: Depot-issued identity PU-YYYYMMDD-NNNN.
            reason_code: Correction reason from correction_void_reasons, e.g. booking_error.
            note: Explanation stored with the correction entry.
            collection_date: New local collection date YYYY-MM-DD, today or later, Monday-Saturday.
            window_code: New window code: MORNING, AFTERNOON or EVENING.
            package_count: New parcel count, at least 1.
            total_weight_lb: New total weight in pounds, greater than 0, one decimal.
            recipient_name: New destination recipient name, 1-80 characters.
            destination: New destination object; replaces the whole address.

        Returns:
            The amended booking with its correction history and the new updated_at;
            refusals return an error object.
        """
        if not isinstance(collection_reference, str) or collection_reference not in self.config.bookings:
            return _err("unknown_collection_reference",
                        "No collection booking exists for that reference.", "collection_reference")
        booking = self.config.bookings[collection_reference]
        if booking.status == "cancelled":
            return _err("collection_cancelled",
                        f"Booking {collection_reference} is cancelled and can no longer be amended; "
                        "book the parcel again under its label's tracking number.",
                        "collection_reference")
        if any(e.event_type == "collected" for e in self._live_events(booking.tracking_number)):
            return _err("collection_already_collected",
                        "The collection has a live collected scan and can no longer be amended; "
                        "correct the tracking event instead.", "collection_reference")
        if not isinstance(reason_code, str) or reason_code not in self.config.reason_codes:
            return _err("unknown_reason_code", "reason_code must be a catalogued correction reason.",
                        "reason_code")
        if self.config.reason_codes[reason_code].category != "correction_void":
            return _err("unknown_reason_code",
                        "reason_code must come from correction_void_reasons, not the cancellation catalog.",
                        "reason_code")
        if not isinstance(note, str) or not note.strip():
            return _err("invalid_note", "note is required and must be non-blank.", "note")
        changes = []
        new_date = booking.collection_date
        new_window = booking.window_code
        if collection_date is not None:
            parsed = _parse_local_date(collection_date)
            if parsed is None:
                return _err("invalid_collection_date",
                            "collection_date must be a local YYYY-MM-DD date such as 2026-07-20.",
                            "collection_date")
            today = self._today()
            if parsed < today:
                return _err("collection_date_in_past",
                            f"collection_date {parsed.isoformat()} is before today's local date "
                            f"{today.isoformat()}.", "collection_date")
            if parsed.weekday() == 6:
                return _err("collection_date_not_service_day",
                            f"collection_date {parsed.isoformat()} is a Sunday; the depot collects "
                            "Monday-Saturday.", "collection_date")
            new_date = parsed.isoformat()
            changes.append(("collection_date", booking.collection_date, new_date))
        if window_code is not None:
            if not isinstance(window_code, str) or window_code not in self.config.collection_windows:
                return _err("unknown_window_code",
                            "window_code must be one of " + ", ".join(WINDOW_ORDER) + ".",
                            "window_code")
            new_window = window_code
        window = self.config.collection_windows[new_window]
        if new_date == self._today().isoformat() and self._now().strftime("%H:%M") > window.cutoff_local:
            return _err("past_window_cutoff",
                        f"The {window.code} window cut-off is {window.cutoff_local} local and the current "
                        "local time is later; choose a later date or another window.", "window_code")
        if window_code is not None and window_code != booking.window_code:
            changes.append(("window_code", booking.window_code, window_code))
            changes.append(("window_start_local", booking.window_start_local, window.start_local))
            changes.append(("window_end_local", booking.window_end_local, window.end_local))
        new_count = booking.package_count
        if package_count is not None:
            if isinstance(package_count, bool) or not isinstance(package_count, int) or package_count < 1:
                return _err("invalid_package_count", "package_count must be an integer of at least 1.",
                            "package_count")
            new_count = package_count
            if package_count != booking.package_count:
                changes.append(("package_count", booking.package_count, package_count))
        new_weight = booking.total_weight_lb
        if total_weight_lb is not None:
            weight = self._weight(total_weight_lb)
            if weight is None:
                return _err("invalid_total_weight",
                            "total_weight_lb must be a finite number greater than 0 with at most one "
                            "decimal, for example 6.0.", "total_weight_lb")
            new_weight = weight
            if weight != booking.total_weight_lb:
                changes.append(("total_weight_lb", booking.total_weight_lb, weight))
        new_recipient = booking.recipient_name
        if recipient_name is not None:
            recipient, problem = self._recipient(recipient_name)
            if problem is not None:
                return problem
            new_recipient = recipient
            if recipient != booking.recipient_name:
                changes.append(("recipient_name", booking.recipient_name, recipient))
        new_address = booking.destination
        if destination is not None:
            address, problem = self._address(destination)
            if problem is not None:
                return problem
            new_address = address
            if address.model_dump() != booking.destination.model_dump():
                changes.append(("destination", booking.destination.model_dump(), address.model_dump()))
        if not changes:
            return _err("no_changes",
                        "No amendable field changed; supply at least one new value different from the "
                        "stored booking.")
        stamp = self._now_iso()
        updated = booking.model_copy(deep=True)
        updated.collection_date = new_date
        updated.window_code = window.code
        updated.window_start_local = window.start_local if window_code is not None else booking.window_start_local
        updated.window_end_local = window.end_local if window_code is not None else booking.window_end_local
        updated.package_count = new_count
        updated.total_weight_lb = new_weight
        updated.recipient_name = new_recipient
        updated.destination = new_address
        updated.updated_at = stamp
        updated.correction_history = list(booking.correction_history) + [
            BookingCorrection(
                reason_code=reason_code,
                note=note,
                changed_fields=[
                    FieldChange(field=name, from_value=old, to_value=new) for name, old, new in changes
                ],
                recorded_at=stamp,
            )
        ]
        shipment = self.config.shipments.get(booking.tracking_number)
        candidate_shipment = None if shipment is None else shipment.model_copy(deep=True)
        if candidate_shipment is not None:
            candidate_shipment.recipient_name = new_recipient
            candidate_shipment.destination = new_address
            candidate_shipment.updated_at = stamp
        self.config.bookings[collection_reference] = updated
        if candidate_shipment is not None:
            self.config.shipments[booking.tracking_number] = candidate_shipment
        return {"success": True, **self._booking_out(updated)}

    @tool
    def cancel_collection(
        self,
        collection_reference: str,
        reason_code: CancellationCode,
        note: Optional[str] = None,
    ) -> dict:
        """Cancel a depot booking that will not be handed over, keeping the record readable.

        Allowed only while no live collected scan exists. The shipment becomes
        collection_cancelled, further scans are refused, and the tracking number can be
        booked again.

        Args:
            collection_reference: Depot-issued identity PU-YYYYMMDD-NNNN.
            reason_code: label_voided_by_shop, label_replaced, booking_error, parcel_not_ready
                or duplicate_booking.
            note: Optional explanation stored on the cancellation.

        Returns:
            The cancelled booking summary with its cancellation entry and the shipment's
            new status; refusals return an error object.
        """
        if not isinstance(collection_reference, str) or collection_reference not in self.config.bookings:
            return _err("unknown_collection_reference",
                        "No collection booking exists for that reference.", "collection_reference")
        booking = self.config.bookings[collection_reference]
        if booking.status == "cancelled":
            return _err("collection_already_cancelled",
                        f"Booking {collection_reference} is already cancelled.", "collection_reference")
        if any(e.event_type == "collected" for e in self._live_events(booking.tracking_number)):
            return _err("collection_already_collected",
                        "A live collected scan exists; this booking cannot be cancelled.",
                        "collection_reference")
        if not isinstance(reason_code, str) or reason_code not in self.config.reason_codes:
            return _err("unknown_reason_code", "reason_code must be a catalogued cancellation reason.",
                        "reason_code")
        if self.config.reason_codes[reason_code].category != "cancellation":
            return _err("unknown_reason_code",
                        "reason_code must come from cancellation_reasons, not the correction catalog.",
                        "reason_code")
        if note is not None and not isinstance(note, str):
            return _err("invalid_note", "note must be a string when supplied.", "note")
        stamp = self._now_iso()
        updated = booking.model_copy(deep=True)
        updated.status = "cancelled"
        updated.cancellation = CancellationRecord(reason_code=reason_code, note=note, cancelled_at=stamp)
        updated.updated_at = stamp
        self.config.bookings[collection_reference] = updated
        shipment = self._recompute(booking.tracking_number)
        return {
            "success": True,
            "collection_reference": updated.collection_reference,
            "tracking_number": updated.tracking_number,
            "status": updated.status,
            "cancellation": updated.cancellation.model_dump(),
            "shipment": {
                "tracking_number": shipment.tracking_number,
                "current_status": shipment.current_status,
                "live_event_count": shipment.live_event_count,
            },
            "updated_at": updated.updated_at,
        }

    def _page_args(self, page, per_page):
        if isinstance(page, bool) or not isinstance(page, int) or page < 1:
            return None
        if isinstance(per_page, bool) or not isinstance(per_page, int) or not 1 <= per_page <= 100:
            return None
        return page, per_page

    def _default_location(self, event_type: str, shipment: TrackingShipment) -> Address:
        if event_type in ("out_for_delivery", "delivered"):
            return shipment.destination.model_copy(deep=True)
        profile = self.config.depot_profile
        return Address(
            city=profile.facility_city,
            state_province=profile.facility_state_province,
            postal_code=profile.facility_postal_code,
            country_code=profile.facility_country_code,
        )

    def _revised_date(self, value, event_date: str):
        if value is None:
            return None, None
        parsed = _parse_local_date(value)
        if parsed is None:
            return None, _err("invalid_revised_date",
                              "revised_expected_local_delivery_date must be a local YYYY-MM-DD date "
                              "such as 2026-07-23.", "revised_expected_local_delivery_date")
        if parsed.weekday() == 6:
            return None, _err("invalid_revised_date",
                              f"revised_expected_local_delivery_date {parsed.isoformat()} is a Sunday; "
                              "the depot delivers Monday-Saturday.", "revised_expected_local_delivery_date")
        if parsed.isoformat() < event_date:
            return None, _err("invalid_revised_date",
                              "revised_expected_local_delivery_date must be on or after the event's "
                              f"local date {event_date}.", "revised_expected_local_delivery_date")
        return parsed.isoformat(), None

    @tool
    def record_tracking_event(
        self,
        tracking_number: str,
        event_type: EventTypeName,
        event_local_date: str,
        event_local_time: str,
        location: Optional[Dict[str, str]] = None,
        recipient_name: Optional[str] = None,
        exception_reason_code: Optional[ExceptionCode] = None,
        revised_expected_local_delivery_date: Optional[str] = None,
    ) -> dict:
        """Publish one dated depot scan for a tracking number.

        This is how collection, movement, delivery and exception facts are created; the
        shipment's status, expected local delivery date and delivered facts are derived
        from the live scans. Each new scan must be strictly after the previous live scan
        and must satisfy its event type's prerequisites.

        Args:
            tracking_number: Tracking number of a booked, uncancelled collection.
            event_type: collected, in_transit, out_for_delivery, delivered or exception.
            event_local_date: Local scan date YYYY-MM-DD, Monday-Saturday.
            event_local_time: Local scan time HH:MM, 24-hour.
            location: Scan facility {city, state_province, postal_code, country_code}; defaults to
                the destination for out_for_delivery/delivered and to the depot otherwise.
            recipient_name: Person who took delivery, 1-80 characters; delivered only.
            exception_reason_code: Catalogued reason code; exception only.
            revised_expected_local_delivery_date: Replacement promise date YYYY-MM-DD, not a Sunday and
                not before the scan date; exception only and optional.

        Returns:
            The recorded event with its event_id and sequence plus the recomputed shipment
            summary (status, expected date and source, delivered facts); refusals return an
            error object.
        """
        tracking = self._tracking(tracking_number)
        if tracking is None:
            return _err("invalid_tracking_number",
                        "tracking_number must be the alphanumeric tracking number from the label.",
                        "tracking_number")
        shipment = self.config.shipments.get(tracking)
        if shipment is None:
            return _err("unknown_tracking_number",
                        "No shipment exists for that tracking number.", "tracking_number")
        booking = self._owner_booking(tracking)
        if booking is None or booking.status == "cancelled":
            return _err("collection_cancelled",
                        f"The collection for {tracking} is cancelled; no further scans are accepted. "
                        "Book the parcel again under a live label's tracking number.", "tracking_number")
        live = self._live_events(tracking)
        if any(e.event_type == "delivered" for e in live):
            return _err("already_delivered",
                        f"{tracking} already has a live delivered scan; correct or void it before "
                        "recording anything else.", "tracking_number")
        if not isinstance(event_type, str) or event_type not in self.config.event_types:
            return _err("unknown_event_type",
                        "event_type must be one of " + ", ".join(EVENT_ORDER) + ".", "event_type")
        catalog = self.config.event_types[event_type]
        day = _parse_local_date(event_local_date)
        if day is None:
            return _err("invalid_event_date",
                        "event_local_date must be a local YYYY-MM-DD date such as 2026-07-20.",
                        "event_local_date")
        if day.weekday() == 6:
            return _err("invalid_event_date",
                        f"event_local_date {day.isoformat()} is a Sunday; the depot scans Monday-Saturday.",
                        "event_local_date")
        clock = _parse_local_time(event_local_time)
        if clock is None:
            return _err("invalid_event_time",
                        "event_local_time must be a 24-hour HH:MM local time such as 14:12.",
                        "event_local_time")
        stamp_value = self._local_ts(day, clock)
        if live and self._ts(stamp_value) <= self._ts(live[-1].event_local_timestamp):
            return _err("chronology_conflict",
                        f"The scan {stamp_value} is not strictly after the latest live scan "
                        f"{live[-1].event_local_timestamp} for {tracking}.", "event_local_time")
        if location is None:
            scan_location = self._default_location(event_type, shipment)
        else:
            scan_location, problem = self._address(location, "location")
            if problem is not None:
                return problem
        if catalog.requires_recipient_name:
            if recipient_name is None:
                return _err("missing_recipient_name",
                            "A delivered scan requires recipient_name, the person who took delivery.",
                            "recipient_name")
            recipient, problem = self._recipient(recipient_name)
            if problem is not None:
                return problem
        else:
            if recipient_name is not None:
                return _err("unexpected_recipient_name",
                            "recipient_name is accepted only on a delivered scan.", "recipient_name")
            recipient = None
        if catalog.requires_exception_reason:
            if exception_reason_code is None:
                return _err("missing_exception_reason",
                            "An exception scan requires exception_reason_code from exception_reasons.",
                            "exception_reason_code")
            if (not isinstance(exception_reason_code, str)
                    or exception_reason_code not in self.config.exception_reasons):
                return _err("unknown_exception_reason",
                            "exception_reason_code must be one of "
                            + ", ".join(self.config.exception_reasons.keys()) + ".",
                            "exception_reason_code")
            revised, problem = self._revised_date(revised_expected_local_delivery_date, day.isoformat())
            if problem is not None:
                return problem
        else:
            if exception_reason_code is not None:
                return _err("unexpected_exception_reason",
                            "exception_reason_code is accepted only on an exception scan.",
                            "exception_reason_code")
            if revised_expected_local_delivery_date is not None:
                return _err("unexpected_revised_date",
                            "revised_expected_local_delivery_date is accepted only on an exception scan.",
                            "revised_expected_local_delivery_date")
            revised = None
        types_present = [e.event_type for e in live]
        if event_type == "collected":
            if types_present:
                if "collected" in types_present:
                    return _err("duplicate_event",
                                f"A live collected scan already exists for {tracking}.", "event_type")
                return _err("invalid_status_transition",
                            "A collected scan must be the first live scan for the tracking number.",
                            "event_type")
            if day.isoformat() < booking.collection_date:
                return _err("collection_before_booking_date",
                            f"The collected scan date {day.isoformat()} precedes the booked collection "
                            f"date {booking.collection_date}.", "event_local_date")
        else:
            if "collected" not in types_present:
                return _err("missing_collected_scan",
                            f"A live collected scan is required before an {event_type} scan.", "event_type")
            if event_type == "out_for_delivery" and "out_for_delivery" in types_present:
                return _err("duplicate_event",
                            f"A live out_for_delivery event already exists for {tracking}.", "event_type")
            if event_type == "delivered" and not ({"out_for_delivery", "in_transit"} & set(types_present)):
                return _err("invalid_status_transition",
                            "A delivered scan requires a live out_for_delivery or in_transit scan first.",
                            "event_type")
        sequence = max((e.sequence for e in self._all_events(tracking)), default=0) + 1
        stamp = self._now_iso()
        event = TrackingEvent(
            event_id=self._next_id("EV", list(self.config.events.keys())),
            tracking_number=tracking,
            sequence=sequence,
            event_type=event_type,
            status_type_code=catalog.status_type_code,
            event_local_date=day.isoformat(),
            event_local_time=clock,
            event_local_timestamp=stamp_value,
            location=scan_location,
            recipient_name=recipient,
            exception_reason_code=exception_reason_code if catalog.requires_exception_reason else None,
            revised_expected_local_delivery_date=revised,
            revision=1,
            recorded_at=stamp,
        )
        self.config.events[event.event_id] = event
        updated = self._recompute(tracking)
        return {"success": True, "event": self._event_out(event), "shipment": self._shipment_out(updated)}

    @tool
    def correct_tracking_event(
        self,
        tracking_number: str,
        event_id: str,
        reason_code: CorrectionCode,
        note: str,
        event_local_date: Optional[str] = None,
        event_local_time: Optional[str] = None,
        location: Optional[Dict[str, str]] = None,
        recipient_name: Optional[str] = None,
        exception_reason_code: Optional[ExceptionCode] = None,
        revised_expected_local_delivery_date: Optional[str] = None,
    ) -> dict:
        """Repair a mis-keyed scan as a new revision, keeping the earlier values readable.

        The event type never changes: void the scan and record it again for that. The
        corrected timestamp must stay strictly after the previous live scan and strictly
        before the next one, and the shipment is recomputed from its live scans.

        Args:
            tracking_number: Tracking number the event belongs to.
            event_id: Depot-issued event identity EV-YYYYMMDD-NNNN.
            reason_code: Correction reason from correction_void_reasons.
            note: Explanation stored with the revision.
            event_local_date: Corrected local scan date YYYY-MM-DD, Monday-Saturday.
            event_local_time: Corrected local scan time HH:MM.
            location: Corrected facility {city, state_province, postal_code, country_code}.
            recipient_name: Corrected recipient name, delivered events only, 1-80 characters.
            exception_reason_code: Corrected reason code, exception events only.
            revised_expected_local_delivery_date: Corrected promise date, exception events only.

        Returns:
            The revised event with its incremented revision and revision history plus the
            recomputed shipment summary; refusals return an error object.
        """
        tracking = self._tracking(tracking_number)
        if tracking is None or tracking not in self.config.shipments:
            return _err("unknown_tracking_number",
                        "No shipment exists for that tracking number.", "tracking_number")
        event = self._event(tracking, event_id)
        if event is None:
            return _err("unknown_event",
                        f"No scan with event_id {event_id} belongs to {tracking}; list the history with "
                        "list_tracking_events.", "event_id")
        if event.void is not None:
            return _err("event_voided",
                        f"Scan {event_id} is voided and can no longer be corrected; record a new scan instead.",
                        "event_id")
        if not isinstance(reason_code, str) or reason_code not in self.config.reason_codes:
            return _err("unknown_reason_code", "reason_code must be a catalogued correction reason.",
                        "reason_code")
        if self.config.reason_codes[reason_code].category != "correction_void":
            return _err("unknown_reason_code",
                        "reason_code must come from correction_void_reasons.", "reason_code")
        if not isinstance(note, str) or not note.strip():
            return _err("invalid_note", "note is required and must be non-blank.", "note")
        catalog = self.config.event_types[event.event_type]
        changes = []
        new_date = event.event_local_date
        new_time = event.event_local_time
        if event_local_date is not None:
            parsed = _parse_local_date(event_local_date)
            if parsed is None:
                return _err("invalid_event_date",
                            "event_local_date must be a local YYYY-MM-DD date such as 2026-07-20.",
                            "event_local_date")
            if parsed.weekday() == 6:
                return _err("invalid_event_date",
                            f"event_local_date {parsed.isoformat()} is a Sunday; the depot scans "
                            "Monday-Saturday.", "event_local_date")
            new_date = parsed.isoformat()
            if new_date != event.event_local_date:
                changes.append(("event_local_date", event.event_local_date, new_date))
        if event_local_time is not None:
            clock = _parse_local_time(event_local_time)
            if clock is None:
                return _err("invalid_event_time",
                            "event_local_time must be a 24-hour HH:MM local time such as 14:12.",
                            "event_local_time")
            new_time = clock
            if clock != event.event_local_time:
                changes.append(("event_local_time", event.event_local_time, clock))
        new_stamp = self._local_ts(_parse_local_date(new_date), new_time)
        if new_stamp != event.event_local_timestamp:
            ordered = self._live_events(tracking)
            previous = [e for e in ordered if e.sequence < event.sequence]
            following = [e for e in ordered if e.sequence > event.sequence]
            if previous and self._ts(new_stamp) <= self._ts(previous[-1].event_local_timestamp):
                return _err("chronology_conflict",
                            f"The corrected timestamp {new_stamp} is not after the previous live scan "
                            f"{previous[-1].event_local_timestamp} for {tracking}.", "event_local_time")
            if following and self._ts(new_stamp) >= self._ts(following[0].event_local_timestamp):
                return _err("chronology_conflict",
                            f"The corrected timestamp {new_stamp} is not before the next live scan "
                            f"{following[0].event_local_timestamp} for {tracking}.", "event_local_time")
            changes.append(("event_local_timestamp", event.event_local_timestamp, new_stamp))
        new_location = event.location
        if location is not None:
            address, problem = self._address(location, "location")
            if problem is not None:
                return problem
            new_location = address
            if address.model_dump() != event.location.model_dump():
                changes.append(("location", event.location.model_dump(), address.model_dump()))
        new_recipient = event.recipient_name
        if recipient_name is not None:
            if not catalog.requires_recipient_name:
                return _err("unexpected_recipient_name",
                            "recipient_name is accepted only on a delivered scan.", "recipient_name")
            recipient, problem = self._recipient(recipient_name)
            if problem is not None:
                return problem
            new_recipient = recipient
            if recipient != event.recipient_name:
                changes.append(("recipient_name", event.recipient_name, recipient))
        new_reason = event.exception_reason_code
        new_revised = event.revised_expected_local_delivery_date
        if exception_reason_code is not None or revised_expected_local_delivery_date is not None:
            if not catalog.requires_exception_reason:
                return _err("unexpected_exception_reason",
                            "exception_reason_code and revised_expected_local_delivery_date are accepted "
                            "only on an exception scan.", "exception_reason_code")
        if exception_reason_code is not None:
            if (not isinstance(exception_reason_code, str)
                    or exception_reason_code not in self.config.exception_reasons):
                return _err("unknown_exception_reason",
                            "exception_reason_code must be one of "
                            + ", ".join(self.config.exception_reasons.keys()) + ".",
                            "exception_reason_code")
            new_reason = exception_reason_code
            if exception_reason_code != event.exception_reason_code:
                changes.append(("exception_reason_code", event.exception_reason_code, exception_reason_code))
        if revised_expected_local_delivery_date is not None:
            revised, problem = self._revised_date(revised_expected_local_delivery_date, new_date)
            if problem is not None:
                return problem
            new_revised = revised
            if revised != event.revised_expected_local_delivery_date:
                changes.append(("revised_expected_local_delivery_date",
                                event.revised_expected_local_delivery_date, revised))
        elif new_revised is not None and new_revised < new_date:
            return _err("invalid_revised_date",
                        "The stored revised promise date would precede the corrected scan date "
                        f"{new_date}; supply a new revised_expected_local_delivery_date.",
                        "revised_expected_local_delivery_date")
        if not changes:
            return _err("no_changes",
                        "No amendable field changed; supply at least one new value different from the "
                        "stored scan.")
        stamp = self._now_iso()
        updated = event.model_copy(deep=True)
        updated.event_local_date = new_date
        updated.event_local_time = new_time
        updated.event_local_timestamp = new_stamp
        updated.location = new_location
        updated.recipient_name = new_recipient
        updated.exception_reason_code = new_reason
        updated.revised_expected_local_delivery_date = new_revised
        updated.revision = event.revision + 1
        updated.revision_history = list(event.revision_history) + [
            RevisionEntry(
                revision=event.revision + 1,
                reason_code=reason_code,
                note=note,
                previous=PreviousValue(field=name, value=old),
                recorded_at=stamp,
            )
            for name, old, _new in changes
        ]
        self.config.events[event.event_id] = updated
        recomputed = self._recompute(tracking)
        return {
            "success": True,
            "event": self._event_out(updated),
            "shipment": self._shipment_out(recomputed),
        }

    @tool
    def void_tracking_event(
        self,
        tracking_number: str,
        event_id: str,
        void_reason_code: CorrectionCode,
        void_note: str,
    ) -> dict:
        """Retract a mis-recorded scan without erasing it; only the latest live scan can be voided.

        The voided scan stops contributing to the shipment, which is recomputed from the
        remaining live scans, and the scan stays readable through list_tracking_events.
        A wrong mid-chain scan is repaired with correct_tracking_event instead.

        Args:
            tracking_number: Tracking number the event belongs to.
            event_id: Depot-issued event identity EV-YYYYMMDD-NNNN of the latest live scan.
            void_reason_code: Void reason from correction_void_reasons.
            void_note: Explanation stored with the void.

        Returns:
            The voided event with its void record plus the recomputed shipment summary;
            refusals return an error object.
        """
        tracking = self._tracking(tracking_number)
        if tracking is None or tracking not in self.config.shipments:
            return _err("unknown_tracking_number",
                        "No shipment exists for that tracking number.", "tracking_number")
        event = self._event(tracking, event_id)
        if event is None:
            return _err("unknown_event",
                        f"No scan with event_id {event_id} belongs to {tracking}; list the history with "
                        "list_tracking_events.", "event_id")
        if event.void is not None:
            return _err("event_already_voided",
                        f"Scan {event_id} is already voided.", "event_id")
        live = self._live_events(tracking)
        if not live or live[-1].event_id != event.event_id:
            return _err("not_latest_live_event",
                        "Only the latest live event for a tracking number can be voided; correct this "
                        "scan instead.", "event_id")
        if not isinstance(void_reason_code, str) or void_reason_code not in self.config.reason_codes:
            return _err("unknown_reason_code", "void_reason_code must be a catalogued void reason.",
                        "void_reason_code")
        if self.config.reason_codes[void_reason_code].category != "correction_void":
            return _err("unknown_reason_code",
                        "void_reason_code must come from correction_void_reasons.", "void_reason_code")
        if not isinstance(void_note, str) or not void_note.strip():
            return _err("invalid_void_note", "void_note is required and must be non-blank.", "void_note")
        stamp = self._now_iso()
        updated = event.model_copy(deep=True)
        updated.void = VoidInfo(voided_at=stamp, void_reason_code=void_reason_code, void_note=void_note)
        self.config.events[event.event_id] = updated
        recomputed = self._recompute(tracking)
        return {
            "success": True,
            "event": self._event_out(updated),
            "shipment": self._shipment_out(recomputed),
        }

    @tool
    def get_tracking_shipment(self, tracking_number: str, include_events: bool = True) -> dict:
        """Read a shipment by tracking number: current status, expectation and delivered facts.

        The status, expected local delivery date and delivered facts are always derived from
        the stored live scans, never accepted from the caller. A cancelled collection stays
        readable with current_status collection_cancelled.

        Args:
            tracking_number: The carrier tracking number printed on the shop's label.
            include_events: Whether to include the live scan list; defaults to true.

        Returns:
            The shipment with current_status and its timestamp, collected_local_at,
            expected_local_delivery_date with expected_source, out_for_delivery_local_at,
            first_delivery_attempt_local_at, delivered local date/time/recipient, destination
            and, when requested, the live events in sequence order.
        """
        tracking = self._tracking(tracking_number)
        if tracking is None or tracking not in self.config.shipments:
            return _err("unknown_tracking_number",
                        "No shipment exists for that tracking number.", "tracking_number")
        if not isinstance(include_events, bool):
            return _err("invalid_include_events",
                        "include_events must be true or false.", "include_events")
        shipment = self.config.shipments[tracking]
        return {"success": True, **self._shipment_out(shipment, include_events=include_events)}

    @tool
    def list_tracking_events(
        self,
        tracking_number: str,
        include_voided: bool = True,
        page: int = 1,
        per_page: int = 50,
    ) -> dict:
        """List the full dated scan history for one tracking number, including revisions and voids.

        Args:
            tracking_number: The carrier tracking number whose scans are listed.
            include_voided: Whether voided scans are included; defaults to true.
            page: 1-based page number; defaults to 1.
            per_page: Rows per page, 1-100; defaults to 50.

        Returns:
            A page of scans in sequence order, each with its event_id, sequence, event type,
            status type code, local timestamp, location, exception fields, revision history and
            void record, plus pagination metadata.
        """
        tracking = self._tracking(tracking_number)
        if tracking is None or tracking not in self.config.shipments:
            return _err("unknown_tracking_number",
                        "No shipment exists for that tracking number.", "tracking_number")
        if not isinstance(include_voided, bool):
            return _err("invalid_include_voided",
                        "include_voided must be true or false.", "include_voided")
        checked = self._page_args(page, per_page)
        if checked is None:
            return _err("invalid_pagination", "page must be at least 1 and per_page must be 1-100.")
        page_no, page_size = checked
        rows = [
            self._event_out(e)
            for e in self._all_events(tracking)
            if include_voided or e.void is None
        ]
        total = len(rows)
        start = (page_no - 1) * page_size
        return {
            "success": True,
            "tracking_number": tracking,
            "events": rows[start:start + page_size],
            "pagination": {
                "page": page_no,
                "per_page": page_size,
                "total": total,
                "total_pages": (total + page_size - 1) // page_size,
            },
        }

    @tool
    def list_tracking_shipments(
        self,
        status: Optional[ShipmentStatus] = None,
        expected_local_delivery_date_from: Optional[str] = None,
        expected_local_delivery_date_to: Optional[str] = None,
        collection_date: Optional[str] = None,
        carrier: Optional[CarrierCode] = None,
        destination_city: Optional[str] = None,
        recipient_name: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Find parcels in motion by status, expected date range, collection date, carrier or consignee.

        All filters are optional and combined with AND; filters that match nothing return an
        empty page. Cancelled collections are included.

        Args:
            status: awaiting_collection, collected, in_transit, out_for_delivery, delivered,
                exception or collection_cancelled.
            expected_local_delivery_date_from: Inclusive lower bound on the expected local date.
            expected_local_delivery_date_to: Inclusive upper bound on the expected local date.
            collection_date: Exact local collection date YYYY-MM-DD of the owning booking.
            carrier: UPS or USPS.
            destination_city: Destination city, matched case-insensitively.
            recipient_name: Destination recipient name, matched case-insensitively.
            page: 1-based page number; defaults to 1.
            per_page: Rows per page, 1-100; defaults to 20.

        Returns:
            A page of shipment summaries without scan lists, plus pagination metadata; each row
            carries tracking_number, collection_reference and current_status.
        """
        if status is not None and status not in STATUS_CATALOG:
            return _err("unknown_status",
                        "status must be one of " + ", ".join(STATUS_CATALOG) + ".", "status")
        if carrier is not None and carrier not in ("UPS", "USPS"):
            return _err("unknown_carrier", "carrier must be UPS or USPS.", "carrier")
        bounds = {}
        for name, value in (("from", expected_local_delivery_date_from),
                            ("to", expected_local_delivery_date_to),
                            ("collection", collection_date)):
            if value is None:
                continue
            parsed = _parse_local_date(value)
            if parsed is None:
                return _err("invalid_date_filter",
                            f"The {name} date filter must be a local YYYY-MM-DD date such as 2026-07-21.")
            bounds[name] = parsed.isoformat()
        city_filter = None
        if destination_city is not None:
            if not isinstance(destination_city, str):
                return _err("invalid_filter", "destination_city must be a string.", "destination_city")
            city_filter = destination_city.strip().upper()
        recipient_filter = None
        if recipient_name is not None:
            if not isinstance(recipient_name, str):
                return _err("invalid_filter", "recipient_name must be a string.", "recipient_name")
            recipient_filter = recipient_name.strip().upper()
        checked = self._page_args(page, per_page)
        if checked is None:
            return _err("invalid_pagination", "page must be at least 1 and per_page must be 1-100.")
        page_no, page_size = checked
        rows = []
        for shipment in sorted(self.config.shipments.values(), key=lambda s: s.tracking_number):
            if status is not None and shipment.current_status != status:
                continue
            if carrier is not None and shipment.carrier != carrier:
                continue
            if city_filter is not None and shipment.destination.city.upper() != city_filter:
                continue
            if recipient_filter is not None and shipment.recipient_name.upper() != recipient_filter:
                continue
            expected = shipment.expected_local_delivery_date
            if "from" in bounds or "to" in bounds:
                if expected is None:
                    continue
                if "from" in bounds and expected < bounds["from"]:
                    continue
                if "to" in bounds and expected > bounds["to"]:
                    continue
            booking = self.config.bookings.get(shipment.collection_reference)
            if "collection" in bounds:
                if booking is None or booking.collection_date != bounds["collection"]:
                    continue
            rows.append(self._shipment_summary(shipment))
        total = len(rows)
        start = (page_no - 1) * page_size
        return {
            "success": True,
            "shipments": rows[start:start + page_size],
            "pagination": {
                "page": page_no,
                "per_page": page_size,
                "total": total,
                "total_pages": (total + page_size - 1) // page_size,
            },
        }


DATABASE_SCHEMA = [
    Address,
    DepotProfile,
    CollectionWindow,
    ServiceTransitRule,
    EventTypeCatalog,
    ExceptionReasonCode,
    ReasonCode,
    FieldChange,
    BookingCorrection,
    CancellationRecord,
    CollectionBooking,
    PreviousValue,
    RevisionEntry,
    VoidInfo,
    TrackingEvent,
    TrackingShipment,
    CarrierLinkState,
]

TOOL_CLASS = CarrierLink
