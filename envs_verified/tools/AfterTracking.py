"""AfterTracking — read-only Northline Parcel carrier-scan console for Pine & Parcel.

The logistics analyst searches shipments by order reference, tracking number or
recipient name, reads the chronological scan history, the signed delivery proof and
the carrier exception history. Nothing on this console can be written: scans and
exceptions are append-only carrier evidence, so downstream members re-read them to
prove the evidence did not change before and after their own writes.
"""

from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Closed vocabularies
# ---------------------------------------------------------------------------

ScanStatus = Literal[
    "PRE_TRANSIT",
    "IN_TRANSIT",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
    "EXCEPTION",
    "RETURN_TO_SENDER",
]

SHIPMENT_STATUSES = (
    "PRE_TRANSIT",
    "IN_TRANSIT",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
    "EXCEPTION",
    "RETURN_TO_SENDER",
)

ExceptionCode = Literal[
    "LOST_IN_TRANSIT",
    "DAMAGED_IN_TRANSIT",
    "REFUSED_RETURNED_TO_SENDER",
    "DELIVERY_ATTEMPT_FAILED",
    "RECIPIENT_NOT_AVAILABLE",
    "ADDRESS_INFORMATION_REQUIRED",
    "WEATHER_DELAY",
    "MECHANICAL_DELAY",
]

ExceptionCategory = Literal["CARRIER_LIABILITY", "TRANSIT_DELAY", "ADDRESS", "RECIPIENT"]

ResponsibleParty = Literal["CARRIER", "RECIPIENT", "SHIPPER", "UNKNOWN"]

ScanSource = Literal["CARRIER_SCAN", "EDI_FEED", "LOCAL_ADAPTATION"]

PodState = Literal["AVAILABLE", "NOT_CAPTURED", "WITHDRAWN"]

EXCEPTION_FILTERS = ("OPEN", "RESOLVED", "ALL")


# ---------------------------------------------------------------------------
# Calendar / clock helpers (America/New_York rendering is display-only)
# ---------------------------------------------------------------------------


def _parse_instant(value: str) -> datetime:
    """Parse an ISO-8601 instant into an aware UTC datetime."""
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _first_sunday(year: int, month: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(6 - first.weekday()) % 7)


def _second_sunday(year: int, month: int) -> date:
    return _first_sunday(year, month) + timedelta(days=7)


def _ny_offset(dt_utc: datetime) -> timedelta:
    """US Eastern offset for an aware UTC instant (EDT -4, EST -5)."""
    year = dt_utc.year
    dst_start = datetime.combine(_second_sunday(year, 3), time(7, 0), tzinfo=timezone.utc)
    dst_end = datetime.combine(_first_sunday(year, 11), time(6, 0), tzinfo=timezone.utc)
    if dst_start <= dt_utc < dst_end:
        return timedelta(hours=-4)
    return timedelta(hours=-5)


def _local_iso(dt_utc: datetime) -> str:
    offset = _ny_offset(dt_utc)
    local = dt_utc + offset
    sign = "+" if offset >= timedelta(0) else "-"
    minutes = int(abs(offset).total_seconds()) // 60
    return local.strftime("%Y-%m-%dT%H:%M:%S") + f"{sign}{minutes // 60:02d}:{minutes % 60:02d}"


def _local_date(dt_utc: datetime) -> date:
    return (dt_utc + _ny_offset(dt_utc)).date()


# ---------------------------------------------------------------------------
# Refusals
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _refusal(exc: _Refusal) -> Dict[str, object]:
    error: Dict[str, object] = {"code": exc.code, "message": exc.message}
    if exc.field:
        error["field"] = exc.field
    return {"error": error}


def _require_str(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a string.", field)
    return value


def _instant_arg(value: object, field: str) -> datetime:
    text = _require_str(value, field)
    try:
        return _parse_instant(text)
    except ValueError:
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be an ISO-8601 instant such as 2026-07-06T18:47:00Z.",
            field,
        )


def _date_arg(value: object, field: str) -> date:
    text = _require_str(value, field)
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        parsed = None
    if parsed is None or parsed.isoformat() != text:
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be a calendar date in YYYY-MM-DD form, e.g. 2026-07-06.",
            field,
        )
    return parsed


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class PostalAddress(BaseModel):
    name: str = Field(description="Recipient name recorded on the shipment label.")
    city: str = Field(description="Destination city.")
    state: str = Field(description="Two-letter state code, e.g. NC.")
    postal_code: str = Field(description="Postal code used to separate same-name recipients.")
    country_code: str = Field(default="US", description="ISO country code.")


class ScanLocation(BaseModel):
    city: str = Field(description="Scan city.")
    state: str = Field(description="Two-letter state code.")
    postal_code: str = Field(description="Scan postal code.")
    country_code: str = Field(default="US", description="ISO country code.")


class Shipment(BaseModel):
    tracking_number: str = Field(description="Northline Parcel tracking number; primary key.")
    carrier_code: Literal["NORTHLINE"] = Field(default="NORTHLINE", description="Carrier code.")
    carrier_name: Literal["Northline Parcel"] = Field(
        default="Northline Parcel", description="Carrier display name."
    )
    service_level: str = Field(description="Carrier service level.")
    order_reference: str = Field(description="Pine & Parcel order reference, e.g. PP-104882.")
    ship_to: PostalAddress = Field(description="Recipient address summary.")
    shipped_at: str = Field(description="UTC instant of the first (label created) scan.")
    estimated_delivery_date: Optional[str] = Field(
        default=None, description="Carrier estimate (YYYY-MM-DD); never evidence of delivery."
    )
    package_count: int = Field(ge=1, description="Packages in the shipment.")


class ScanEvent(BaseModel):
    event_id: str = Field(description="Stable carrier scan identifier; never reused.")
    tracking_number: str = Field(description="Shipment this scan belongs to.")
    sequence: int = Field(ge=1, description="Monotonic scan number within the shipment.")
    occurred_at: str = Field(description="UTC instant the scan occurred.")
    status: ScanStatus = Field(description="Closed scan status vocabulary.")
    carrier_event_code: str = Field(description="Northline's own short code, e.g. DL.")
    description: str = Field(description="Carrier wording for the scan.")
    location: ScanLocation = Field(description="Where the scan was recorded.")
    source: ScanSource = Field(default="CARRIER_SCAN", description="Feed that produced the scan.")
    signed_by: Optional[str] = Field(
        default=None, description="Carrier-captured acceptance name on a delivery scan."
    )
    pod_reference: Optional[str] = Field(
        default=None, description="Local proof-of-delivery capture reference."
    )
    delivery_location_text: Optional[str] = Field(
        default=None, description="Free-text delivery location, e.g. Front door."
    )
    corrects_event_id: Optional[str] = Field(
        default=None, description="Prior event this scan corrects, when the carrier re-issues."
    )


class ShipmentException(BaseModel):
    exception_id: str = Field(description="Stable exception identifier.")
    tracking_number: str = Field(description="Shipment this exception belongs to.")
    code: ExceptionCode = Field(description="Closed exception code catalog.")
    category: ExceptionCategory = Field(description="Closed exception category catalog.")
    description: str = Field(description="Carrier wording for the exception.")
    opened_at: str = Field(description="UTC instant the exception was raised.")
    resolved_at: Optional[str] = Field(default=None, description="UTC instant it was resolved.")
    resolution: Optional[str] = Field(default=None, description="Free-text resolution note.")
    responsible_party: ResponsibleParty = Field(description="Party the carrier holds responsible.")
    related_event_id: Optional[str] = Field(
        default=None, description="Scan that raised the exception."
    )


# ---------------------------------------------------------------------------
# Opening fixtures (all scans strictly before 2026-07-20T14:00:00Z)
# ---------------------------------------------------------------------------


def _scan(
    tracking: str,
    seq: int,
    occurred_at: str,
    status: str,
    code: str,
    description: str,
    city: str,
    postal: str,
    source: str = "CARRIER_SCAN",
    signed_by: Optional[str] = None,
    pod_reference: Optional[str] = None,
    delivery_location_text: Optional[str] = None,
) -> dict:
    return {
        "event_id": f"EVT-{tracking}-{seq:02d}",
        "tracking_number": tracking,
        "sequence": seq,
        "occurred_at": occurred_at,
        "status": status,
        "carrier_event_code": code,
        "description": description,
        "location": {"city": city, "state": "NC", "postal_code": postal, "country_code": "US"},
        "source": source,
        "signed_by": signed_by,
        "pod_reference": pod_reference,
        "delivery_location_text": delivery_location_text,
        "corrects_event_id": None,
    }


_SHIPMENT_FIXTURES: List[dict] = [
    {
        "tracking_number": "NP-4468-2210",
        "carrier_code": "NORTHLINE",
        "carrier_name": "Northline Parcel",
        "service_level": "Northline Ground",
        "order_reference": "PP-104761",
        "ship_to": {
            "name": "Daniel Okafor",
            "city": "Raleigh",
            "state": "NC",
            "postal_code": "27606",
            "country_code": "US",
        },
        "shipped_at": "2026-07-07T20:10:00Z",
        "estimated_delivery_date": "2026-07-10",
        "package_count": 1,
    },
    {
        "tracking_number": "NP-4470-7731",
        "carrier_code": "NORTHLINE",
        "carrier_name": "Northline Parcel",
        "service_level": "Northline Ground",
        "order_reference": "PP-104902",
        "ship_to": {
            "name": "Priya Raman",
            "city": "Raleigh",
            "state": "NC",
            "postal_code": "27605",
            "country_code": "US",
        },
        "shipped_at": "2026-07-10T14:20:00Z",
        "estimated_delivery_date": "2026-07-14",
        "package_count": 1,
    },
    {
        "tracking_number": "NP-4471-8802",
        "carrier_code": "NORTHLINE",
        "carrier_name": "Northline Parcel",
        "service_level": "Northline Ground",
        "order_reference": "PP-104882",
        "ship_to": {
            "name": "Maya Chen",
            "city": "Raleigh",
            "state": "NC",
            "postal_code": "27604",
            "country_code": "US",
        },
        "shipped_at": "2026-07-02T19:12:00Z",
        "estimated_delivery_date": "2026-07-06",
        "package_count": 1,
    },
    {
        "tracking_number": "NP-4471-9043",
        "carrier_code": "NORTHLINE",
        "carrier_name": "Northline Parcel",
        "service_level": "Northline Ground",
        "order_reference": "PP-105113",
        "ship_to": {
            "name": "Maya Chen",
            "city": "Raleigh",
            "state": "NC",
            "postal_code": "27609",
            "country_code": "US",
        },
        "shipped_at": "2026-07-05T15:30:00Z",
        "estimated_delivery_date": "2026-07-08",
        "package_count": 1,
    },
    {
        "tracking_number": "NP-4472-1188",
        "carrier_code": "NORTHLINE",
        "carrier_name": "Northline Parcel",
        "service_level": "Northline Ground",
        "order_reference": "PP-104955",
        "ship_to": {
            "name": "Alex Duarte",
            "city": "Raleigh",
            "state": "NC",
            "postal_code": "27615",
            "country_code": "US",
        },
        "shipped_at": "2026-07-15T16:40:00Z",
        "estimated_delivery_date": "2026-07-17",
        "package_count": 1,
    },
]

_SCAN_FIXTURES: List[dict] = [
    # NP-4468-2210 — failed first attempt mid-history, then delivered (read the whole list).
    _scan("NP-4468-2210", 1, "2026-07-07T20:10:00Z", "PRE_TRANSIT", "M",
          "Label created, shipment information received", "Durham", "27701", "EDI_FEED"),
    _scan("NP-4468-2210", 2, "2026-07-08T03:22:00Z", "IN_TRANSIT", "I",
          "Departed Northline facility, Durham NC", "Durham", "27701"),
    _scan("NP-4468-2210", 3, "2026-07-09T12:05:00Z", "OUT_FOR_DELIVERY", "OD",
          "Out for delivery", "Raleigh", "27606"),
    _scan("NP-4468-2210", 4, "2026-07-09T22:15:00Z", "EXCEPTION", "DE",
          "Delivery attempt failed, recipient not available", "Raleigh", "27606"),
    _scan("NP-4468-2210", 5, "2026-07-11T11:48:00Z", "OUT_FOR_DELIVERY", "OD",
          "Out for delivery, second attempt", "Raleigh", "27606"),
    _scan("NP-4468-2210", 6, "2026-07-11T16:02:00Z", "DELIVERED", "DL",
          "Delivered, mail room", "Raleigh", "27606", "CARRIER_SCAN",
          "D. Okafor", "POD-NP44682210-01", "Mail room"),
    # NP-4470-7731 — carrier liability: damaged in transit, returned to sender, never delivered.
    _scan("NP-4470-7731", 1, "2026-07-10T14:20:00Z", "PRE_TRANSIT", "M",
          "Label created, shipment information received", "Durham", "27701", "EDI_FEED"),
    _scan("NP-4470-7731", 2, "2026-07-11T01:35:00Z", "IN_TRANSIT", "I",
          "Departed Northline facility, Durham NC", "Durham", "27701"),
    _scan("NP-4470-7731", 3, "2026-07-12T08:30:00Z", "EXCEPTION", "DE",
          "Carton crushed in transit; contents damaged", "Durham", "27701"),
    _scan("NP-4470-7731", 4, "2026-07-12T19:05:00Z", "RETURN_TO_SENDER", "RS",
          "Return to sender, damaged in transit", "Durham", "27701"),
    # NP-4471-8802 — the primary case for PP-104882 line 2.
    _scan("NP-4471-8802", 1, "2026-07-02T19:12:00Z", "PRE_TRANSIT", "M",
          "Label created, shipment information received", "Durham", "27701", "EDI_FEED"),
    _scan("NP-4471-8802", 2, "2026-07-03T02:41:00Z", "IN_TRANSIT", "I",
          "Departed Northline facility, Durham NC", "Durham", "27701"),
    _scan("NP-4471-8802", 3, "2026-07-04T09:05:00Z", "IN_TRANSIT", "I",
          "Arrived at Northline facility, Raleigh NC", "Raleigh", "27604"),
    _scan("NP-4471-8802", 4, "2026-07-06T13:22:00Z", "OUT_FOR_DELIVERY", "OD",
          "Out for delivery", "Raleigh", "27604"),
    _scan("NP-4471-8802", 5, "2026-07-06T18:47:00Z", "DELIVERED", "DL",
          "Delivered, front door", "Raleigh", "27604", "CARRIER_SCAN",
          "M. Chen", "POD-NP44718802-01", "Front door"),
    # NP-4471-9043 — same-name decoy on a different order (postal 27609).
    _scan("NP-4471-9043", 1, "2026-07-05T15:30:00Z", "PRE_TRANSIT", "M",
          "Label created, shipment information received", "Durham", "27701", "EDI_FEED"),
    _scan("NP-4471-9043", 2, "2026-07-06T04:12:00Z", "IN_TRANSIT", "I",
          "Departed Northline facility, Durham NC", "Durham", "27701"),
    _scan("NP-4471-9043", 3, "2026-07-08T12:40:00Z", "OUT_FOR_DELIVERY", "OD",
          "Out for delivery", "Raleigh", "27609"),
    _scan("NP-4471-9043", 4, "2026-07-08T15:10:00Z", "DELIVERED", "DL",
          "Delivered, reception", "Raleigh", "27609", "CARRIER_SCAN",
          "M Chen", "POD-NP44719043-01", "Reception"),
    # NP-4472-1188 — unrelated delivered case that must stay untouched.
    _scan("NP-4472-1188", 1, "2026-07-15T16:40:00Z", "PRE_TRANSIT", "M",
          "Label created, shipment information received", "Durham", "27701", "EDI_FEED"),
    _scan("NP-4472-1188", 2, "2026-07-16T05:12:00Z", "IN_TRANSIT", "I",
          "Departed Northline facility, Durham NC", "Durham", "27701"),
    _scan("NP-4472-1188", 3, "2026-07-17T13:10:00Z", "OUT_FOR_DELIVERY", "OD",
          "Out for delivery", "Raleigh", "27615"),
    _scan("NP-4472-1188", 4, "2026-07-17T20:31:00Z", "DELIVERED", "DL",
          "Delivered, left with neighbour", "Raleigh", "27615", "CARRIER_SCAN",
          "A. Duarte", "POD-NP44721188-01", "Left with neighbour"),
]

_EXCEPTION_FIXTURES: List[dict] = [
    {
        "exception_id": "EXC-NP44682210-01",
        "tracking_number": "NP-4468-2210",
        "code": "DELIVERY_ATTEMPT_FAILED",
        "category": "RECIPIENT",
        "description": "Delivery attempt failed, recipient not available",
        "opened_at": "2026-07-09T22:15:00Z",
        "resolved_at": "2026-07-11T16:02:00Z",
        "resolution": "Delivered on the second attempt to the mail room",
        "responsible_party": "RECIPIENT",
        "related_event_id": "EVT-NP-4468-2210-04",
    },
    {
        "exception_id": "EXC-NP44707731-01",
        "tracking_number": "NP-4470-7731",
        "code": "DAMAGED_IN_TRANSIT",
        "category": "CARRIER_LIABILITY",
        "description": "Carton crushed in transit; contents damaged",
        "opened_at": "2026-07-12T08:30:00Z",
        "resolved_at": None,
        "resolution": None,
        "responsible_party": "CARRIER",
        "related_event_id": "EVT-NP-4470-7731-03",
    },
]


def _seed_shipments() -> Dict[str, "Shipment"]:
    rows = sorted(_SHIPMENT_FIXTURES, key=lambda row: row["tracking_number"])
    return {row["tracking_number"]: Shipment(**row) for row in rows}


def _seed_scan_events() -> Dict[str, "ScanEvent"]:
    rows = sorted(_SCAN_FIXTURES, key=lambda row: row["event_id"])
    return {row["event_id"]: ScanEvent(**row) for row in rows}


def _seed_exceptions() -> Dict[str, "ShipmentException"]:
    rows = sorted(_EXCEPTION_FIXTURES, key=lambda row: row["exception_id"])
    return {row["exception_id"]: ShipmentException(**row) for row in rows}


class AfterTrackingState(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Opening instant of the shared post-sale workflow (10:00 EDT).",
    )
    shipments: Dict[str, Shipment] = Field(
        default_factory=_seed_shipments,
        description="Northline Parcel shipments keyed by tracking number.",
    )
    scan_events: Dict[str, ScanEvent] = Field(
        default_factory=_seed_scan_events,
        description="Append-only carrier scans keyed by event id.",
    )
    exceptions: Dict[str, ShipmentException] = Field(
        default_factory=_seed_exceptions,
        description="Append-only carrier exceptions keyed by exception id.",
    )


DATABASE_SCHEMA = [
    PostalAddress,
    ScanLocation,
    Shipment,
    ScanEvent,
    ShipmentException,
    AfterTrackingState,
]

AUTHORING_POLICY = {
    "seed": ["/shipments", "/scan_events", "/exceptions"],
    "advance": [],
    "protected": ["/current_time"],
    "collections": {
        "/shipments": {"key": "tracking_number"},
        "/scan_events": {"key": "event_id"},
        "/exceptions": {"key": "exception_id"},
    },
}


# ---------------------------------------------------------------------------
# Authoring invariants (domain only; the host owns paths, clocks and counters)
# ---------------------------------------------------------------------------


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate carrier evidence links, key identity and append-only history."""
    shipments = after.get("shipments") or {}
    scans = after.get("scan_events") or {}
    exceptions = after.get("exceptions") or {}

    for key, row in shipments.items():
        if row.get("tracking_number") != key:
            raise ValueError(
                f"shipments[{key}].tracking_number is {row.get('tracking_number')!r}; a shipment "
                f"must be stored under its tracking number, so the accepted value is {key!r}."
            )
        try:
            _parse_instant(row.get("shipped_at") or "")
        except ValueError:
            raise ValueError(
                f"shipments[{key}].shipped_at must be an ISO-8601 UTC instant such as "
                f"2026-07-02T19:12:00Z, not {row.get('shipped_at')!r}."
            )

    for key, row in scans.items():
        if row.get("event_id") != key:
            raise ValueError(
                f"scan_events[{key}].event_id is {row.get('event_id')!r}; a scan must be stored "
                f"under its event id, so the accepted value is {key!r}."
            )
        if row.get("tracking_number") not in shipments:
            raise ValueError(
                f"scan_events[{key}].tracking_number is {row.get('tracking_number')!r}, which is "
                f"not a shipment; use one of {sorted(shipments)}."
            )
        try:
            _parse_instant(row.get("occurred_at") or "")
        except ValueError:
            raise ValueError(
                f"scan_events[{key}].occurred_at must be an ISO-8601 UTC instant such as "
                f"2026-07-06T18:47:00Z, not {row.get('occurred_at')!r}."
            )

    sequences: Dict[tuple, str] = {}
    per_shipment: Dict[str, int] = {}
    for key, row in scans.items():
        slot = (row.get("tracking_number"), row.get("sequence"))
        if slot in sequences:
            raise ValueError(
                f"scan_events[{key}].sequence {row.get('sequence')!r} is already used by "
                f"{sequences[slot]} on shipment {slot[0]!r}; sequences must be unique and "
                f"monotonic within a shipment."
            )
        sequences[slot] = key
        per_shipment[slot[0]] = per_shipment.get(slot[0], 0) + 1

    for key in shipments:
        if per_shipment.get(key, 0) == 0:
            raise ValueError(
                f"shipments[{key}] has no scan events; every shipment needs at least its label-"
                f"created scan so its status can be derived from the scan stream."
            )

    for key, row in exceptions.items():
        if row.get("exception_id") != key:
            raise ValueError(
                f"exceptions[{key}].exception_id is {row.get('exception_id')!r}; an exception must "
                f"be stored under its exception id, so the accepted value is {key!r}."
            )
        if row.get("tracking_number") not in shipments:
            raise ValueError(
                f"exceptions[{key}].tracking_number is {row.get('tracking_number')!r}, which is "
                f"not a shipment; use one of {sorted(shipments)}."
            )
        related = row.get("related_event_id")
        if related is not None:
            event = scans.get(related)
            if event is None:
                raise ValueError(
                    f"exceptions[{key}].related_event_id is {related!r}, which is not a scan; use "
                    f"an event id of shipment {row.get('tracking_number')!r}."
                )
            if event.get("tracking_number") != row.get("tracking_number"):
                raise ValueError(
                    f"exceptions[{key}].related_event_id {related!r} belongs to shipment "
                    f"{event.get('tracking_number')!r}, not {row.get('tracking_number')!r}."
                )
        if row.get("resolved_at") is not None:
            try:
                _parse_instant(row.get("resolved_at") or "")
            except ValueError:
                raise ValueError(
                    f"exceptions[{key}].resolved_at must be null or an ISO-8601 UTC instant such "
                    f"as 2026-07-11T16:02:00Z, not {row.get('resolved_at')!r}."
                )

    before_scans = before.get("scan_events") or {}
    for key, row in before_scans.items():
        if scans.get(key) != row:
            raise ValueError(
                f"scan_events[{key}] is append-only carrier evidence and cannot be edited, "
                f"withdrawn or re-keyed; add a new scan carrying corrects_event_id instead."
            )

    before_exceptions = before.get("exceptions") or {}
    for key, row in before_exceptions.items():
        if exceptions.get(key) != row:
            raise ValueError(
                f"exceptions[{key}] is append-only carrier evidence and cannot be edited or "
                f"removed; record a resolution as a new version instead."
            )

    before_shipments = before.get("shipments") or {}
    for key in before_shipments:
        if key not in shipments:
            raise ValueError(
                f"shipments[{key}] cannot be removed; the console only appends evidence, so keep "
                f"tracking number {key!r} and add a new shipment instead."
            )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class AfterTracking:
    """Read-only Northline Parcel carrier-scan console."""

    def __init__(self, config: dict) -> None:
        self.config = AfterTrackingState(**config)

    # -- internal helpers ---------------------------------------------------

    def _events(self, tracking_number: str) -> List[ScanEvent]:
        rows = [e for e in self.config.scan_events.values() if e.tracking_number == tracking_number]
        rows.sort(key=lambda e: (_parse_instant(e.occurred_at), e.sequence))
        return rows

    def _exceptions(self, tracking_number: str) -> List[ShipmentException]:
        rows = [
            x for x in self.config.exceptions.values() if x.tracking_number == tracking_number
        ]
        rows.sort(key=lambda x: (_parse_instant(x.opened_at), x.exception_id))
        return rows

    def _derived(self, shipment: Shipment) -> dict:
        events = self._events(shipment.tracking_number)
        latest = events[-1] if events else None
        delivered = None
        for event in events:
            if event.status == "DELIVERED":
                delivered = event
        exceptions = self._exceptions(shipment.tracking_number)
        open_count = sum(1 for x in exceptions if x.resolved_at is None)
        return {
            "current_status": latest.status if latest else None,
            "last_scan_at": latest.occurred_at if latest else None,
            "delivered_event": delivered,
            "delivered_at": delivered.occurred_at if delivered else None,
            "event_count": len(events),
            "exception_count": len(exceptions),
            "open_exception_count": open_count,
        }

    def _summary(self, shipment: Shipment) -> dict:
        derived = self._derived(shipment)
        return {
            "tracking_number": shipment.tracking_number,
            "carrier_code": shipment.carrier_code,
            "carrier_name": shipment.carrier_name,
            "order_reference": shipment.order_reference,
            "ship_to": {
                "name": shipment.ship_to.name,
                "city": shipment.ship_to.city,
                "state": shipment.ship_to.state,
                "postal_code": shipment.ship_to.postal_code,
            },
            "current_status": derived["current_status"],
            "delivered_at": derived["delivered_at"],
            "estimated_delivery_date": shipment.estimated_delivery_date,
            "exception_count": derived["exception_count"],
            "open_exception_count": derived["open_exception_count"],
            "last_scan_at": derived["last_scan_at"],
        }

    def _detail(self, shipment: Shipment) -> dict:
        derived = self._derived(shipment)
        return {
            "tracking_number": shipment.tracking_number,
            "carrier_code": shipment.carrier_code,
            "carrier_name": shipment.carrier_name,
            "service_level": shipment.service_level,
            "order_reference": shipment.order_reference,
            "ship_to": {
                "name": shipment.ship_to.name,
                "city": shipment.ship_to.city,
                "state": shipment.ship_to.state,
                "postal_code": shipment.ship_to.postal_code,
                "country_code": shipment.ship_to.country_code,
            },
            "shipped_at": shipment.shipped_at,
            "estimated_delivery_date": shipment.estimated_delivery_date,
            "delivered_at": derived["delivered_at"],
            "current_status": derived["current_status"],
            "package_count": shipment.package_count,
            "last_scan_at": derived["last_scan_at"],
            "exception_count": derived["exception_count"],
            "open_exception_count": derived["open_exception_count"],
        }

    def _scan_payload(self, event: ScanEvent) -> dict:
        occurred = _parse_instant(event.occurred_at)
        return {
            "event_id": event.event_id,
            "tracking_number": event.tracking_number,
            "sequence": event.sequence,
            "occurred_at": event.occurred_at,
            "occurred_local": _local_iso(occurred),
            "status": event.status,
            "carrier_event_code": event.carrier_event_code,
            "description": event.description,
            "location": {
                "city": event.location.city,
                "state": event.location.state,
                "postal_code": event.location.postal_code,
                "country_code": event.location.country_code,
            },
            "source": event.source,
            "signed_by": event.signed_by,
            "pod_reference": event.pod_reference,
            "delivery_location_text": event.delivery_location_text,
            "corrects_event_id": event.corrects_event_id,
        }

    def _exception_payload(self, exception: ShipmentException) -> dict:
        return {
            "exception_id": exception.exception_id,
            "tracking_number": exception.tracking_number,
            "code": exception.code,
            "category": exception.category,
            "description": exception.description,
            "opened_at": exception.opened_at,
            "resolved_at": exception.resolved_at,
            "resolution": exception.resolution,
            "responsible_party": exception.responsible_party,
            "related_event_id": exception.related_event_id,
            "status": "OPEN" if exception.resolved_at is None else "RESOLVED",
        }

    def _find(self, tracking_number: object) -> Shipment:
        text = _require_str(tracking_number, "tracking_number")
        for shipment in self.config.shipments.values():
            if shipment.tracking_number.lower() == text.lower():
                return shipment
        raise _Refusal(
            "NOT_FOUND",
            f"No shipment found for tracking number {text}.",
            "tracking_number",
        )

    # -- public tools -------------------------------------------------------

    @tool
    def search_shipments(
        self,
        order_reference: Optional[str] = None,
        tracking_number: Optional[str] = None,
        recipient_name: Optional[str] = None,
        status: Optional[str] = None,
        delivered_from: Optional[str] = None,
        delivered_to: Optional[str] = None,
    ) -> dict:
        """Search Northline Parcel shipments; supplies are AND-combined and nothing is written.

        Args:
            order_reference: Pine & Parcel order reference from AfterOrders, e.g. PP-104882;
                exact match. This is the authoritative key handed over by AfterOrders.
            tracking_number: Northline tracking number, e.g. NP-4471-8802; case-insensitive
                exact match.
            recipient_name: Ship-to name substring, case-insensitive, e.g. Maya Chen; several
                distinct shipments may match, so compare order_reference and postal_code.
            status: Derived shipment status, exactly one of PRE_TRANSIT, IN_TRANSIT,
                OUT_FOR_DELIVERY, DELIVERED, EXCEPTION or RETURN_TO_SENDER.
            delivered_from: Inclusive lower bound (YYYY-MM-DD) on the America/New_York
                calendar date of delivered_at; shipments with no delivery scan are excluded.
            delivered_to: Inclusive upper bound (YYYY-MM-DD) on that same local date.

        Returns:
            {"shipments": [summaries with tracking_number, order_reference, ship_to, status,
            delivered_at, exception counts, last_scan_at], "total": n}, ordered by delivered_at
            descending then tracking_number. Unknown keys return an empty list.
        """
        try:
            order = (
                _require_str(order_reference, "order_reference")
                if order_reference is not None
                else None
            )
            tracking = (
                _require_str(tracking_number, "tracking_number")
                if tracking_number is not None
                else None
            )
            recipient = (
                _require_str(recipient_name, "recipient_name")
                if recipient_name is not None
                else None
            )
            status_text = _require_str(status, "status") if status is not None else None
            if status_text is not None and status_text not in SHIPMENT_STATUSES:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "status must be one of " + ", ".join(SHIPMENT_STATUSES) + ".",
                    "status",
                )
            lower = (
                _date_arg(delivered_from, "delivered_from")
                if delivered_from is not None
                else None
            )
            upper = (
                _date_arg(delivered_to, "delivered_to") if delivered_to is not None else None
            )
            if lower is not None and upper is not None and lower > upper:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"delivered_from {lower.isoformat()} is later than delivered_to "
                    f"{upper.isoformat()}; pass an inclusive window such as "
                    f"delivered_from 2026-07-06 and delivered_to 2026-07-19.",
                    "delivered_from",
                )
        except _Refusal as exc:
            return _refusal(exc)

        matches: list = []
        for shipment in self.config.shipments.values():
            derived = self._derived(shipment)
            if order is not None and shipment.order_reference != order:
                continue
            if tracking is not None and shipment.tracking_number.lower() != tracking.lower():
                continue
            if recipient is not None and recipient.lower() not in shipment.ship_to.name.lower():
                continue
            if status_text is not None and derived["current_status"] != status_text:
                continue
            if lower is not None or upper is not None:
                if derived["delivered_at"] is None:
                    continue
                day = _local_date(_parse_instant(derived["delivered_at"]))
                if lower is not None and day < lower:
                    continue
                if upper is not None and day > upper:
                    continue
            matches.append((shipment, derived))

        delivered_rows = [pair for pair in matches if pair[1]["delivered_at"] is not None]
        undelivered_rows = [pair for pair in matches if pair[1]["delivered_at"] is None]
        delivered_rows.sort(key=lambda pair: pair[0].tracking_number)
        delivered_rows.sort(
            key=lambda pair: _parse_instant(pair[1]["delivered_at"]), reverse=True
        )
        undelivered_rows.sort(key=lambda pair: pair[0].tracking_number)
        ordered = delivered_rows + undelivered_rows
        return {
            "shipments": [self._summary(pair[0]) for pair in ordered],
            "total": len(ordered),
        }

    @tool
    def get_shipment(self, tracking_number: str) -> dict:
        """Read one shipment header to confirm the tracking number belongs to the order under review.

        Args:
            tracking_number: Northline tracking number taken from AfterOrders' fulfillment
                record or from search_shipments, e.g. NP-4471-8802 (case-insensitive).

        Returns:
            The shipment with carrier, service_level, order_reference, ship_to, shipped_at,
            estimated_delivery_date, delivered_at, current_status, package_count,
            last_scan_at and exception counts; unknown tracking numbers are refused NOT_FOUND.
        """
        try:
            shipment = self._find(tracking_number)
        except _Refusal as exc:
            return _refusal(exc)
        return self._detail(shipment)

    @tool
    def list_scan_events(
        self,
        tracking_number: str,
        since: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        until: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> dict:
        """Full chronological carrier scan history for one shipment; nothing is written.

        Args:
            tracking_number: Northline tracking number, e.g. NP-4471-8802 (case-insensitive).
            since: Inclusive UTC ISO-8601 lower bound on occurred_at, e.g. 2026-07-06T00:00:00Z;
                omit to start at the first scan.
            until: Inclusive UTC ISO-8601 upper bound on occurred_at; omit to read through the
                latest scan.

        Returns:
            {tracking_number, order_reference, current_status, event_count, events} with events
            ascending by occurred_at then sequence, each carrying event_id, status,
            occurred_at, occurred_local, signed_by and pod_reference. Empty window gives 0.
        """
        try:
            shipment = self._find(tracking_number)
            lower = _instant_arg(since, "since") if since is not None else None
            upper = _instant_arg(until, "until") if until is not None else None
            if lower is not None and upper is not None and lower > upper:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"since {since} is later than until {until}; pass an inclusive UTC window.",
                    "since",
                )
        except _Refusal as exc:
            return _refusal(exc)

        events = self._events(shipment.tracking_number)
        if lower is not None:
            events = [e for e in events if _parse_instant(e.occurred_at) >= lower]
        if upper is not None:
            events = [e for e in events if _parse_instant(e.occurred_at) <= upper]
        derived = self._derived(shipment)
        return {
            "tracking_number": shipment.tracking_number,
            "order_reference": shipment.order_reference,
            "current_status": derived["current_status"],
            "event_count": len(events),
            "events": [self._scan_payload(event) for event in events],
        }

    @tool
    def get_delivery_proof(self, tracking_number: str) -> dict:
        """Signed-delivery proof for one shipment, derived from its DELIVERED scan only.

        Args:
            tracking_number: Northline tracking number, e.g. NP-4471-8802 (case-insensitive).

        Returns:
            tracking_number, delivered, delivered_at (UTC), delivered_at_local,
            signed_by_name, delivery_location_text, pod_state and pod_reference. A shipment with
            no DELIVERED scan returns delivered false with null proof fields, never an error.
        """
        try:
            shipment = self._find(tracking_number)
        except _Refusal as exc:
            return _refusal(exc)

        derived = self._derived(shipment)
        delivered = derived["delivered_event"]
        if delivered is None:
            return {
                "tracking_number": shipment.tracking_number,
                "delivered": False,
                "delivered_at": None,
                "delivered_at_local": None,
                "signed_by_name": None,
                "delivery_location_text": None,
                "pod_state": "NOT_CAPTURED",
                "pod_reference": None,
            }
        occurred = _parse_instant(delivered.occurred_at)
        pod_state = "AVAILABLE" if delivered.pod_reference else "NOT_CAPTURED"
        return {
            "tracking_number": shipment.tracking_number,
            "delivered": True,
            "delivered_at": delivered.occurred_at,
            "delivered_at_local": _local_iso(occurred),
            "signed_by_name": delivered.signed_by,
            "delivery_location_text": delivered.delivery_location_text,
            "pod_state": pod_state,
            "pod_reference": delivered.pod_reference,
        }

    @tool
    def list_shipment_exceptions(self, tracking_number: str, status: Optional[str] = None) -> dict:
        """Exception history for one shipment, so absence of carrier liability is proved explicitly.

        Args:
            tracking_number: Northline tracking number, e.g. NP-4470-7731 (case-insensitive).
            status: Which rows to return: OPEN, RESOLVED or ALL (default ALL, covering the whole
                append-only history); the counts always describe the whole history.

        Returns:
            {tracking_number, order_reference, exception_count, open_exception_count,
            exceptions} with each exception's code, category, dates, responsible_party and
            derived OPEN/RESOLVED status. A clean shipment returns an empty array with counts 0.
        """
        try:
            shipment = self._find(tracking_number)
            status_text = _require_str(status, "status") if status is not None else "ALL"
            if status_text not in EXCEPTION_FILTERS:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "status must be one of " + ", ".join(EXCEPTION_FILTERS) + ".",
                    "status",
                )
        except _Refusal as exc:
            return _refusal(exc)

        history = self._exceptions(shipment.tracking_number)
        payload = [self._exception_payload(row) for row in history]
        if status_text == "OPEN":
            payload = [row for row in payload if row["status"] == "OPEN"]
        elif status_text == "RESOLVED":
            payload = [row for row in payload if row["status"] == "RESOLVED"]
        return {
            "tracking_number": shipment.tracking_number,
            "order_reference": shipment.order_reference,
            "exception_count": len(history),
            "open_exception_count": sum(1 for row in history if row.resolved_at is None),
            "exceptions": payload,
        }


TOOL_CLASS = AfterTracking
