"""DemoCalendar: the appointment coordinator's demo-scheduling desk for Marlow Equipment.

Local adaptations of Calendly API v2 semantics (scheduled event + invitee, event type,
cancellation object, no-show marking, reschedule linkage) are marked in comments.
Local-only concepts (opportunity/contact binding, operator-published window inventory,
attendance-citable standing) have no public source counterpart.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

DESK_TIME_ZONE = "America/Los_Angeles"
DESK_ZONE = ZoneInfo(DESK_TIME_ZONE)
UTC = timezone.utc

OFFICE_OPEN = (8, 0)
OFFICE_CLOSE = (17, 30)

LOCATION_KINDS = ["physical", "custom"]
APPOINTMENT_STATUSES = ["scheduled", "rescheduled", "cancelled"]
WINDOW_STATUSES = ["open", "booked", "withdrawn"]
CONFIRMATION_CHANNELS = ["email", "phone"]
CANCELLER_TYPES = ["host", "contact"]
CANCELLATION_REASON_CODES = [
    "contact_requested",
    "host_unavailable",
    "duplicate_booking",
    "wrong_reference",
    "opportunity_lost",
    "other",
]
RESCHEDULE_REASON_CODES = [
    "contact_requested",
    "host_unavailable",
    "wrong_slot_published",
    "opportunity_timing_changed",
    "other",
]
ATTENDANCE_CODES = ["attended", "no_show", "not_held"]
NOT_CITABLE_REASONS = [
    "cancelled",
    "rescheduled_superseded",
    "no_show",
    "not_held",
    "attendance_not_recorded",
    "unknown_reference",
]

HOST_CATALOG = [
    {
        "host_reference": "host_dana_whitfield",
        "host_name": "Dana Whitfield",
        "host_email": "dana.whitfield@marloweq.example",
    },
    {
        "host_reference": "host_luis_reyes",
        "host_name": "Luis Reyes",
        "host_email": "luis.reyes@marloweq.example",
    },
    {
        "host_reference": "host_priya_nandakumar",
        "host_name": "Priya Nandakumar",
        "host_email": "priya.nandakumar@marloweq.example",
    },
]
HOSTS_BY_REFERENCE = {h["host_reference"]: h for h in HOST_CATALOG}

SHOWROOM_LOCATION = "Marlow Equipment showroom, 4208 E Sprague Ave, Spokane, WA 99202"
VIRTUAL_LOCATION = "Join link issued locally at booking time"
SURVEY_LOCATION = "Customer site — address confirmed with the contact before the visit"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def parse_instant(value: str) -> datetime:
    """Parse an ISO-8601 instant (with offset, or Z) into an aware UTC datetime."""
    if not isinstance(value, str):
        raise ValueError("instant must be an ISO-8601 string")
    text = value.strip()
    if not text:
        raise ValueError("instant must not be empty")
    candidate = text
    if candidate.endswith("Z") or candidate.endswith("z"):
        candidate = candidate[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise ValueError(f"invalid ISO-8601 instant {value!r}") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"instant {value!r} must carry an offset")
    return parsed.astimezone(UTC)


def utc_text(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def local_text(moment: datetime) -> str:
    return moment.astimezone(DESK_ZONE).isoformat()


def local_date_text(moment: datetime) -> str:
    return moment.astimezone(DESK_ZONE).date().isoformat()


def parse_local_date(value: str) -> "datetime.date":
    text = value.strip() if isinstance(value, str) else ""
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError as exc:
        raise ValueError(f"date {value!r} is not YYYY-MM-DD") from exc
    if parsed.isoformat() != text:
        raise ValueError(f"date {value!r} is not YYYY-MM-DD")
    return parsed


def refusal(code: str, message: str, field: Optional[str] = None) -> Dict[str, object]:
    error: Dict[str, object] = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error}


def json_safe(value: object) -> object:
    if isinstance(value, Decimal):
        return float(value)
    return value


# ---------------------------------------------------------------------------
# models
# ---------------------------------------------------------------------------


class Host(BaseModel):
    host_reference: str = Field(description="Stable host id from the desk host catalog.")
    host_name: str = Field(description="Display name.")
    host_email: str = Field(description="Email address used on bookings.")


class AppointmentType(BaseModel):
    appointment_type_reference: str = Field(description="Local stable id such as aptype_showroom_demo.")
    name: str = Field(description="Display name, unique among active types.")
    duration_minutes: int = Field(description="Fixed length in minutes, a positive multiple of 15.")
    location_kind: Literal["physical", "custom"] = Field(description="Closed set.")
    location_detail: str = Field(description="Default location text copied onto new windows.")
    description: Optional[str] = Field(default=None, description="Plain-text description.")
    default_host_reference: str = Field(description="Host used when a window omits host_reference.")
    time_zone: str = Field(default=DESK_TIME_ZONE, description="Always America/Los_Angeles.")
    active: bool = Field(default=True, description="True while bookable.")
    published_at: str = Field(description="UTC instant the type was published.")
    retired_at: Optional[str] = Field(default=None, description="UTC instant of retirement.")
    retirement_reason: Optional[str] = Field(default=None, description="Reason recorded at retirement.")


class AvailabilityWindow(BaseModel):
    window_reference: str = Field(description="Local id such as win_20260721_1000_aptype_showroom_demo.")
    appointment_type_reference: str = Field(description="Type whose duration and location are inherited.")
    start_time: str = Field(description="UTC start instant.")
    end_time: str = Field(description="UTC end instant.")
    starts_at_local: str = Field(description="America/Los_Angeles start with offset.")
    ends_at_local: str = Field(description="America/Los_Angeles end with offset.")
    local_date: str = Field(description="Local calendar date YYYY-MM-DD.")
    time_zone: str = Field(default=DESK_TIME_ZONE, description="Always America/Los_Angeles.")
    duration_minutes: int = Field(description="Frozen copy of the type duration.")
    location_kind: Literal["physical", "custom"] = Field(description="Copied from the type.")
    location_detail: str = Field(description="Room or site text for this window.")
    host_reference: str = Field(description="Host who runs the demo.")
    host_email: str = Field(description="Copied from the host catalog.")
    host_name: str = Field(description="Copied from the host catalog.")
    window_status: Literal["open", "booked", "withdrawn"] = Field(description="Closed set.")
    booking_reference: Optional[str] = Field(default=None, description="Occupying appointment while booked.")
    published_at: str = Field(description="UTC instant the window was published.")
    withdrawn_at: Optional[str] = Field(default=None, description="UTC instant of withdrawal.")
    withdrawal_reason: Optional[str] = Field(default=None, description="Reason for withdrawal.")


class AppointmentLocation(BaseModel):
    type: Literal["physical", "custom"] = Field(description="Location kind.")
    location: str = Field(description="Room, site or locally issued join detail.")


class Cancellation(BaseModel):
    canceled_at: str = Field(description="UTC instant of cancellation.")
    canceled_by: str = Field(description="Display name of who cancelled.")
    canceller_type: Literal["host", "contact"] = Field(description="Who cancelled.")
    reason_code: Literal[
        "contact_requested",
        "host_unavailable",
        "duplicate_booking",
        "wrong_reference",
        "opportunity_lost",
        "other",
    ] = Field(description="Closed reason code.")
    reason: str = Field(description="Free-text explanation.")


class AttendanceHistoryEntry(BaseModel):
    attendance_code: Literal["attended", "no_show", "not_held"] = Field(description="Superseded code.")
    attendance_recorded_at: str = Field(description="When the superseded code was recorded.")
    note: Optional[str] = Field(default=None, description="Note stored with the superseded code.")
    correction_reason: Optional[str] = Field(default=None, description="Why the code was replaced.")
    replaced_at: str = Field(description="UTC instant the code was replaced.")


class CorrectionEntry(BaseModel):
    corrected_at: str = Field(description="UTC instant of the correction.")
    reason: str = Field(description="Why the correction was made.")
    changed_fields: List[str] = Field(description="Field names changed.")
    prior_values: Dict[str, Optional[str]] = Field(description="Values before the correction.")
    new_values: Dict[str, Optional[str]] = Field(description="Values after the correction.")


class DemoAppointment(BaseModel):
    appointment_reference: str = Field(description="Local id such as appt_9c4f1e77a2.")
    appointment_type_reference: str = Field(description="Demo product booked.")
    appointment_type_name: str = Field(description="Frozen copy of the type name.")
    window_reference: str = Field(description="Window this appointment occupies.")
    opportunity_reference: str = Field(description="AccountBook opportunity; frozen at booking.")
    opportunity_version: int = Field(description="Version seen on the opportunity mirror at booking.")
    contact_reference: str = Field(description="Contact the demo is for.")
    organization_reference: str = Field(description="Organization carried from the mirror.")
    host_reference: str = Field(description="Host copied from the window.")
    host_email: str = Field(description="Host email copied from the window.")
    host_name: str = Field(description="Host name copied from the window.")
    status: Literal["scheduled", "rescheduled", "cancelled"] = Field(description="Closed set.")
    start_time: str = Field(description="UTC start instant.")
    end_time: str = Field(description="UTC end instant.")
    starts_at_local: str = Field(description="America/Los_Angeles start with offset.")
    ends_at_local: str = Field(description="America/Los_Angeles end with offset.")
    time_zone: str = Field(default=DESK_TIME_ZONE, description="Always America/Los_Angeles.")
    duration_minutes: int = Field(description="Length in minutes copied from the window.")
    location: AppointmentLocation = Field(description="Object {type, location}.")
    confirmation_channel: Literal["email", "phone"] = Field(description="Frozen confirmation channel.")
    contactability_read_reference: str = Field(description="Read the channel was derived from.")
    contactability_read_at: str = Field(description="read_at instant of that frozen read.")
    contactable_channels_at_booking: List[str] = Field(description="Usable channels in that frozen read.")
    rescheduled: bool = Field(default=False, description="True once superseded by a replacement.")
    supersedes_appointment_reference: Optional[str] = Field(
        default=None, description="Earlier appointment this one replaced."
    )
    replaced_by_appointment_reference: Optional[str] = Field(
        default=None, description="Live appointment that replaced this one."
    )
    cancellation: Optional[Cancellation] = Field(default=None, description="Null until cancelled.")
    attendance_code: Optional[Literal["attended", "no_show", "not_held"]] = Field(
        default=None, description="Null until recorded."
    )
    attendance_recorded_at: Optional[str] = Field(default=None, description="UTC instant of latest record.")
    attendance_note: Optional[str] = Field(default=None, description="Note stored with the current code.")
    attendance_history: List[AttendanceHistoryEntry] = Field(
        default_factory=list, description="Prior attendance records pushed here on correction."
    )
    meeting_note: Optional[str] = Field(default=None, description="Free-text note.")
    correction_history: List[CorrectionEntry] = Field(
        default_factory=list, description="Append-only correction entries."
    )
    created_at: str = Field(description="UTC instant the appointment was created.")
    updated_at: str = Field(description="UTC instant of the last change.")


class OpportunityMirror(BaseModel):
    opportunity_reference: str = Field(description="AccountBook opportunity id.")
    opportunity_version: int = Field(description="Version number seen in AccountBook.")
    organization_reference: str = Field(description="Organization id carried from AccountBook.")
    contact_reference: str = Field(description="Contact AccountBook reports for the opportunity.")
    contact_email: Optional[str] = Field(default=None, description="Contact email as reported.")
    stage: str = Field(description="Opportunity stage as reported.")
    owner: Optional[str] = Field(default=None, description="Opportunity owner as reported.")
    estimate_usd: float = Field(description="USD estimate as reported; informational only.")
    source_reference: Optional[str] = Field(default=None, description="Upstream reference the rep cites.")
    recorded_at: str = Field(description="UTC instant this row was recorded.")
    superseded_by: Optional[str] = Field(default=None, description="recorded_at of the replacing row.")


class ContactabilityRead(BaseModel):
    contactability_read_reference: str = Field(description="Local id of this read row.")
    contact_reference: str = Field(description="CampaignRoster contact id the read describes.")
    usable_channels: List[str] = Field(description="Subset of email, phone.")
    email_consent: bool = Field(description="Email consent flag as received.")
    phone_consent: bool = Field(description="Phone consent flag as received.")
    suppression_reasons: List[str] = Field(description="Suppression reasons as reported.")
    contact_email: Optional[str] = Field(default=None, description="Destination email reported.")
    contact_phone: Optional[str] = Field(default=None, description="Destination phone reported.")
    source_reference: str = Field(description="Campaign source code or reference.")
    read_at: str = Field(description="UTC instant the marketing read was taken.")
    superseded_by: Optional[str] = Field(default=None, description="Reference of the replacing row.")


class AppointmentEvent(BaseModel):
    event_reference: str = Field(description="Sequential local id such as evt_000123.")
    entity_kind: Literal["appointment", "window", "appointment_type"] = Field(description="Target kind.")
    entity_reference: str = Field(description="Reference of the target record.")
    event_type: Literal[
        "type_published",
        "type_retired",
        "window_published",
        "window_withdrawn",
        "demo_booked",
        "demo_rescheduled",
        "demo_cancelled",
        "attendance_recorded",
        "appointment_corrected",
        "opportunity_reference_recorded",
        "contactability_read_recorded",
    ] = Field(description="Event kind.")
    occurred_at: str = Field(description="UTC instant of the event.")
    occurred_at_local: str = Field(description="Same instant in America/Los_Angeles with offset.")
    reason_code: Optional[str] = Field(default=None, description="Reason code where required.")
    note: Optional[str] = Field(default=None, description="Free text supplied with the operation.")
    changed_fields: List[str] = Field(default_factory=list, description="Field names this event changed.")


class MainModel(BaseModel):
    desk_name: str = "DemoCalendar"
    office_city: str = "Spokane"
    office_state: str = "WA"
    office_address: str = "4208 E Sprague Ave, Spokane, WA 99202"
    time_zone: str = DESK_TIME_ZONE
    current_time: str = "2026-07-20T16:00:00+00:00"
    hosts: List[Host] = Field(default_factory=lambda: [Host(**h) for h in HOST_CATALOG])
    appointment_types: Dict[str, AppointmentType] = Field(default_factory=dict)
    availability_windows: Dict[str, AvailabilityWindow] = Field(default_factory=dict)
    appointments: Dict[str, DemoAppointment] = Field(default_factory=dict)
    opportunity_mirrors: List[OpportunityMirror] = Field(default_factory=list)
    contactability_reads: List[ContactabilityRead] = Field(default_factory=list)
    appointment_events: List[AppointmentEvent] = Field(default_factory=list)
    appointment_seq: int = 0
    read_seq: int = 0
    event_seq: int = 0


DATABASE_SCHEMA = [
    Host,
    AppointmentType,
    AvailabilityWindow,
    AppointmentLocation,
    Cancellation,
    AttendanceHistoryEntry,
    CorrectionEntry,
    DemoAppointment,
    OpportunityMirror,
    ContactabilityRead,
    AppointmentEvent,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/appointment_types",
        "/availability_windows",
    ],
    "advance": [],
    "protected": [
        "/appointment_types/*/appointment_type_reference",
        "/availability_windows/*/window_reference",
        "/availability_windows/*/appointment_type_reference",
        "/appointments",
        "/opportunity_mirrors",
        "/contactability_reads",
        "/appointment_events",
    ],
    "collections": {
        "/appointment_types": {"key": "appointment_type_reference"},
        "/availability_windows": {"key": "window_reference"},
    },
}


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------

OPENING_TYPES = [
    {
        "appointment_type_reference": "aptype_showroom_demo",
        "name": "Showroom demo",
        "duration_minutes": 60,
        "location_kind": "physical",
        "location_detail": SHOWROOM_LOCATION,
        "description": "60-minute showroom demo of combi ovens and laundry lines.",
        "default_host_reference": "host_dana_whitfield",
        "published_at": "2026-07-06T18:12:44Z",
    },
    {
        "appointment_type_reference": "aptype_virtual_demo",
        "name": "Virtual demo",
        "duration_minutes": 30,
        "location_kind": "custom",
        "location_detail": VIRTUAL_LOCATION,
        "description": "30-minute virtual walkthrough; a join detail is issued locally at booking.",
        "default_host_reference": "host_luis_reyes",
        "published_at": "2026-07-06T18:13:10Z",
    },
    {
        "appointment_type_reference": "aptype_site_survey",
        "name": "Site survey",
        "duration_minutes": 90,
        "location_kind": "physical",
        "location_detail": SURVEY_LOCATION,
        "default_host_reference": "host_priya_nandakumar",
        "published_at": "2026-07-06T18:14:02Z",
    },
]

# (local date, local start time, type reference, host reference)
OPENING_WINDOW_SPECS = []
for _day in ("2026-07-20",):
    for _time in ("13:00", "15:00"):
        OPENING_WINDOW_SPECS.append((_day, _time, "aptype_showroom_demo", "host_dana_whitfield"))
for _day in ("2026-07-21", "2026-07-22", "2026-07-23", "2026-07-24"):
    for _time in ("10:00", "13:00", "15:00"):
        OPENING_WINDOW_SPECS.append((_day, _time, "aptype_showroom_demo", "host_dana_whitfield"))
for _day in ("2026-07-21", "2026-07-22", "2026-07-23"):
    for _time in ("09:00", "09:30", "10:00", "10:30"):
        OPENING_WINDOW_SPECS.append((_day, _time, "aptype_virtual_demo", "host_luis_reyes"))
OPENING_WINDOW_SPECS.append(("2026-07-23", "14:00", "aptype_site_survey", "host_priya_nandakumar"))


def _opening_window_reference(local_date: str, start_local_time: str, type_ref: str) -> str:
    return f"win_{local_date.replace('-', '')}_{start_local_time.replace(':', '')}_{type_ref}"


def build_opening_state() -> Dict[str, object]:
    types: Dict[str, AppointmentType] = {}
    for spec in OPENING_TYPES:
        record = AppointmentType(**spec)
        types[record.appointment_type_reference] = record

    windows: Dict[str, AvailabilityWindow] = {}
    for local_date, start_local_time, type_ref, host_ref in OPENING_WINDOW_SPECS:
        aptype = types[type_ref]
        host = HOSTS_BY_REFERENCE[host_ref]
        hour, minute = (int(part) for part in start_local_time.split(":"))
        year, month, day = (int(part) for part in local_date.split("-"))
        start_local = datetime(year, month, day, hour, minute, tzinfo=DESK_ZONE)
        end_local = start_local + timedelta(minutes=aptype.duration_minutes)
        reference = _opening_window_reference(local_date, start_local_time, type_ref)
        windows[reference] = AvailabilityWindow(
            window_reference=reference,
            appointment_type_reference=type_ref,
            start_time=utc_text(start_local),
            end_time=utc_text(end_local),
            starts_at_local=local_text(start_local),
            ends_at_local=local_text(end_local),
            local_date=local_date,
            duration_minutes=aptype.duration_minutes,
            location_kind=aptype.location_kind,
            location_detail=aptype.location_detail,
            host_reference=host_ref,
            host_email=host["host_email"],
            host_name=host["host_name"],
            window_status="open",
            published_at="2026-07-13T15:00:00Z",
        )
    return {
        "appointment_types": types,
        "availability_windows": windows,
        "current_time": "2026-07-20T16:00:00+00:00",
    }


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the host cannot check: window/type links and one live booking per window."""
    after_types = after.get("appointment_types") or {}
    after_windows = after.get("availability_windows") or {}
    before_types = before.get("appointment_types") or {}
    before_windows = before.get("availability_windows") or {}

    for reference, record in after_types.items():
        if not isinstance(record, dict):
            continue
        if record.get("appointment_type_reference") != reference:
            raise ValueError(
                f"appointment type key {reference!r} must equal its appointment_type_reference "
                f"{record.get('appointment_type_reference')!r}"
            )
        duration = record.get("duration_minutes")
        if not isinstance(duration, int) or duration <= 0 or duration % 15 != 0:
            raise ValueError(
                f"appointment type {reference!r} duration_minutes must be a positive multiple of 15; "
                f"got {duration!r}"
            )
        if record.get("location_kind") not in LOCATION_KINDS:
            raise ValueError(
                f"appointment type {reference!r} location_kind must be one of {LOCATION_KINDS}; "
                f"got {record.get('location_kind')!r}"
            )
        if record.get("default_host_reference") not in HOSTS_BY_REFERENCE:
            raise ValueError(
                f"appointment type {reference!r} default_host_reference must be one of "
                f"{sorted(HOSTS_BY_REFERENCE)}; got {record.get('default_host_reference')!r}"
            )
        prior = before_types.get(reference)
        if isinstance(prior, dict):
            if prior.get("duration_minutes") != duration:
                raise ValueError(
                    f"appointment type {reference!r} duration_minutes is never edited in place; "
                    f"publish a new type instead"
                )
            if prior.get("location_kind") != record.get("location_kind"):
                raise ValueError(
                    f"appointment type {reference!r} location_kind is never edited in place"
                )

    for reference, record in after_windows.items():
        if not isinstance(record, dict):
            continue
        if record.get("window_reference") != reference:
            raise ValueError(
                f"window key {reference!r} must equal its window_reference "
                f"{record.get('window_reference')!r}"
            )
        type_ref = record.get("appointment_type_reference")
        if type_ref not in after_types:
            raise ValueError(
                f"window {reference!r} references unknown appointment type {type_ref!r}; "
                f"known types are {sorted(after_types)}"
            )
        if record.get("window_status") not in WINDOW_STATUSES:
            raise ValueError(
                f"window {reference!r} window_status must be one of {WINDOW_STATUSES}; "
                f"got {record.get('window_status')!r}"
            )
        if record.get("host_reference") not in HOSTS_BY_REFERENCE:
            raise ValueError(
                f"window {reference!r} host_reference must be one of {sorted(HOSTS_BY_REFERENCE)}; "
                f"got {record.get('host_reference')!r}"
            )
        prior = before_windows.get(reference)
        if isinstance(prior, dict):
            if prior.get("appointment_type_reference") != type_ref:
                raise ValueError(
                    f"window {reference!r} appointment_type_reference is immutable; withdraw the window "
                    f"and publish a new one"
                )
            if prior.get("start_time") != record.get("start_time"):
                raise ValueError(
                    f"window {reference!r} start_time is immutable; withdraw the window and publish a new one"
                )
            if prior.get("window_status") == "withdrawn" and record.get("window_status") != "withdrawn":
                raise ValueError(
                    f"window {reference!r} is withdrawn and never reopens; publish a new window instead"
                )
    return None


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class DemoCalendar:
    """The appointment coordinator's demo-scheduling desk."""

    def __init__(self, config: dict):
        if not config:
            config = build_opening_state()
        self.config = MainModel(**config)

    # -- clock ------------------------------------------------------------

    def _now(self) -> datetime:
        return parse_instant(self.config.current_time)

    def _now_utc(self) -> str:
        return utc_text(self._now())

    # -- identifiers ------------------------------------------------------

    def _next_appointment_reference(self) -> str:
        taken = set(self.config.appointments)
        seq = self.config.appointment_seq
        while True:
            seq += 1
            candidate = f"appt_{seq:010d}"
            if candidate not in taken:
                self.config.appointment_seq = seq
                return candidate

    def _next_read_reference(self) -> str:
        taken = {row.contactability_read_reference for row in self.config.contactability_reads}
        seq = self.config.read_seq
        while True:
            seq += 1
            candidate = f"cread_{seq:04d}"
            if candidate not in taken:
                self.config.read_seq = seq
                return candidate

    def _next_event_reference(self) -> str:
        taken = {row.event_reference for row in self.config.appointment_events}
        seq = self.config.event_seq
        while True:
            seq += 1
            candidate = f"evt_{seq:06d}"
            if candidate not in taken:
                self.config.event_seq = seq
                return candidate

    def _append_event(
        self,
        entity_kind: str,
        entity_reference: str,
        event_type: str,
        reason_code: Optional[str] = None,
        note: Optional[str] = None,
        changed_fields: Optional[List[str]] = None,
    ) -> AppointmentEvent:
        now = self._now()
        event = AppointmentEvent(
            event_reference=self._next_event_reference(),
            entity_kind=entity_kind,
            entity_reference=entity_reference,
            event_type=event_type,
            occurred_at=utc_text(now),
            occurred_at_local=local_text(now),
            reason_code=reason_code,
            note=note,
            changed_fields=list(changed_fields or []),
        )
        self.config.appointment_events.append(event)
        return event

    # -- upstream mirrors -------------------------------------------------

    def _current_opportunity(self, opportunity_reference: str) -> Optional[OpportunityMirror]:
        current: Optional[OpportunityMirror] = None
        for row in self.config.opportunity_mirrors:
            if row.opportunity_reference != opportunity_reference:
                continue
            if row.superseded_by is not None:
                continue
            if current is None or row.opportunity_version > current.opportunity_version:
                current = row
        return current

    def _opportunity_rows(self, opportunity_reference: str) -> List[OpportunityMirror]:
        return [
            row
            for row in self.config.opportunity_mirrors
            if row.opportunity_reference == opportunity_reference
        ]

    def _current_read(self, contact_reference: str) -> Optional[ContactabilityRead]:
        current: Optional[ContactabilityRead] = None
        for row in self.config.contactability_reads:
            if row.contact_reference != contact_reference:
                continue
            if row.superseded_by is not None:
                continue
            current = row
        return current

    def _read_history(self, contact_reference: str) -> List[ContactabilityRead]:
        rows = [
            row
            for row in self.config.contactability_reads
            if row.contact_reference == contact_reference and row.superseded_by is not None
        ]
        rows.sort(key=lambda row: parse_instant(row.read_at), reverse=True)
        return rows

    @staticmethod
    def _derive_channel(read: ContactabilityRead) -> Optional[str]:
        if "email" in read.usable_channels:
            return "email"
        if "phone" in read.usable_channels:
            return "phone"
        return None

    # -- standing ---------------------------------------------------------

    @staticmethod
    def _standing(appointment: DemoAppointment) -> Dict[str, object]:
        if appointment.status == "rescheduled" or appointment.replaced_by_appointment_reference:
            return {"citable_as_attended_demo": False, "not_citable_reason": "rescheduled_superseded"}
        if appointment.status == "cancelled":
            return {"citable_as_attended_demo": False, "not_citable_reason": "cancelled"}
        if appointment.attendance_code == "no_show":
            return {"citable_as_attended_demo": False, "not_citable_reason": "no_show"}
        if appointment.attendance_code == "not_held":
            return {"citable_as_attended_demo": False, "not_citable_reason": "not_held"}
        if appointment.attendance_code == "attended":
            return {"citable_as_attended_demo": True, "not_citable_reason": None}
        return {"citable_as_attended_demo": False, "not_citable_reason": "attendance_not_recorded"}

    # -- serializers ------------------------------------------------------

    @staticmethod
    def _type_payload(record: AppointmentType) -> Dict[str, object]:
        return record.model_dump()

    @staticmethod
    def _window_payload(record: AvailabilityWindow) -> Dict[str, object]:
        return record.model_dump()

    @staticmethod
    def _appointment_payload(record: DemoAppointment) -> Dict[str, object]:
        return record.model_dump()

    @staticmethod
    def _event_payload(record: AppointmentEvent) -> Dict[str, object]:
        return record.model_dump()

    @staticmethod
    def _mirror_payload(record: OpportunityMirror) -> Dict[str, object]:
        return record.model_dump()

    @staticmethod
    def _read_payload(record: ContactabilityRead) -> Dict[str, object]:
        return record.model_dump()

    # -- shared validators ------------------------------------------------

    def _host(self, host_reference: str) -> Optional[Dict[str, str]]:
        for host in self.config.hosts:
            if host.host_reference == host_reference:
                return {
                    "host_reference": host.host_reference,
                    "host_name": host.host_name,
                    "host_email": host.host_email,
                }
        return None

    def _window_conflict(
        self,
        start_utc: datetime,
        end_utc: datetime,
        host_reference: str,
        location_kind: str,
        location_detail: str,
    ) -> Optional[AvailabilityWindow]:
        for window in self.config.availability_windows.values():
            if window.window_status == "withdrawn":
                continue
            other_start = parse_instant(window.start_time)
            other_end = parse_instant(window.end_time)
            if other_start >= end_utc or other_end <= start_utc:
                continue
            if window.host_reference == host_reference:
                return window
            if (
                location_kind == "physical"
                and window.location_kind == "physical"
                and window.location_detail == location_detail
            ):
                return window
        return None

    def _host_busy(self, host_reference: str, start_utc: datetime, end_utc: datetime) -> Optional[str]:
        for window in self.config.availability_windows.values():
            if window.window_status == "withdrawn" or window.host_reference != host_reference:
                continue
            if parse_instant(window.start_time) < end_utc and parse_instant(window.end_time) > start_utc:
                return window.window_reference
        return None

    # ==================================================================
    # discovery / configuration
    # ==================================================================

    @tool
    def get_reference_data(self) -> dict:
        """Read the desk identity, desk clock, time zone, office hours, host catalog and closed catalogs.

        Pure read taken before publishing or booking anything.

        Returns:
            The desk identity and office, current_time (UTC) and current_time_local
            (America/Los_Angeles), office_hours, hosts, every closed catalog and every
            appointment type including retired ones.
        """
        now = self._now()
        types = sorted(
            self.config.appointment_types.values(), key=lambda item: item.appointment_type_reference
        )
        return {
            "desk_name": self.config.desk_name,
            "office": {
                "city": self.config.office_city,
                "state": self.config.office_state,
                "address": self.config.office_address,
            },
            "current_time": self.config.current_time,
            "current_time_local": local_text(now),
            "time_zone": self.config.time_zone,
            "office_hours": {
                "open_local": "08:00",
                "close_local": "17:30",
                "business_days": [1, 2, 3, 4, 5],
                "label": "08:00\u201317:30 local, Monday\u2013Friday",
            },
            "hosts": [host.model_dump() for host in self.config.hosts],
            "catalogs": {
                "location_kind": list(LOCATION_KINDS),
                "appointment_status": list(APPOINTMENT_STATUSES),
                "window_status": list(WINDOW_STATUSES),
                "confirmation_channel": list(CONFIRMATION_CHANNELS),
                "canceller_type": list(CANCELLER_TYPES),
                "cancellation_reason_code": list(CANCELLATION_REASON_CODES),
                "reschedule_reason_code": list(RESCHEDULE_REASON_CODES),
                "attendance_code": list(ATTENDANCE_CODES),
                "not_citable_reason": list(NOT_CITABLE_REASONS),
            },
            "appointment_types": [self._type_payload(item) for item in types],
        }

    @tool
    def list_appointment_types(self, active_only: Optional[bool] = None) -> dict:
        """List the published demo products with duration, location kind and location detail.

        Pure read; the rep reads this before booking so the booking names the right product.

        Args:
            active_only: When true, only currently bookable types are returned; false or omitted
                returns active and retired types so past bookings stay explainable.

        Returns:
            collection of full appointment type records (reference, name, duration_minutes,
            location_kind, location_detail, active, published_at, retired_at) plus
            pagination.count. An empty collection is returned when nothing matches.
        """
        rows = sorted(
            self.config.appointment_types.values(), key=lambda item: item.appointment_type_reference
        )
        if active_only is True:
            rows = [row for row in rows if row.active]
        return {
            "collection": [self._type_payload(row) for row in rows],
            "pagination": {"count": len(rows)},
        }

    @tool
    def publish_appointment_type(
        self,
        name: str,
        duration_minutes: int,
        location_kind: Literal["physical", "custom"],
        location_detail: str,
        default_host_reference: str,
        description: Optional[str] = None,
    ) -> dict:
        """Publish a demo product whose duration and location every later window and booking inherits.

        Args:
            name: Display name of the demo product, unique among active types.
            duration_minutes: Fixed length in minutes, a positive multiple of 15.
            location_kind: physical or custom; custom means a join detail is issued locally.
            location_detail: Default location text copied onto new windows.
            default_host_reference: Host from get_reference_data used when a window omits a host.
            description: Plain-text description; omit for null.

        Returns:
            The new appointment type record (appointment_type_reference, duration_minutes,
            location_kind, active, published_at) that publish_availability_window names.
        """
        if not isinstance(name, str) or not name.strip():
            return refusal("invalid_name", "name must be a non-blank string.", "name")
        if not isinstance(duration_minutes, int) or isinstance(duration_minutes, bool):
            return refusal("invalid_duration", "duration_minutes must be an integer.", "duration_minutes")
        if duration_minutes <= 0 or duration_minutes % 15 != 0:
            return refusal(
                "invalid_duration",
                f"duration_minutes must be a positive multiple of 15; got {duration_minutes}.",
                "duration_minutes",
            )
        if location_kind not in LOCATION_KINDS:
            return refusal(
                "unknown_location_kind",
                f"location_kind must be one of {', '.join(LOCATION_KINDS)}.",
                "location_kind",
            )
        if not isinstance(location_detail, str) or not location_detail.strip():
            return refusal(
                "invalid_location_detail",
                "location_detail must be a non-blank string.",
                "location_detail",
            )
        host = self._host(default_host_reference) if isinstance(default_host_reference, str) else None
        if host is None:
            return refusal(
                "unknown_host",
                f"default_host_reference must be one of {', '.join(sorted(HOSTS_BY_REFERENCE))}.",
                "default_host_reference",
            )
        if description is not None and not isinstance(description, str):
            return refusal("invalid_description", "description must be a string or omitted.", "description")

        wanted = name.strip().casefold()
        for existing in self.config.appointment_types.values():
            if existing.active and existing.name.strip().casefold() == wanted:
                return refusal(
                    "duplicate_type_name",
                    f"An active appointment type named '{existing.name}' already exists.",
                    "name",
                )

        slug = "".join(ch if ch.isalnum() else "_" for ch in name.strip().lower())
        while "__" in slug:
            slug = slug.replace("__", "_")
        slug = slug.strip("_") or "demo"
        base = f"aptype_{slug}"
        reference = base
        suffix = 1
        while reference in self.config.appointment_types:
            suffix += 1
            reference = f"{base}_{suffix}"

        record = AppointmentType(
            appointment_type_reference=reference,
            name=name.strip(),
            duration_minutes=duration_minutes,
            location_kind=location_kind,
            location_detail=location_detail.strip(),
            description=description,
            default_host_reference=default_host_reference,
            time_zone=DESK_TIME_ZONE,
            active=True,
            published_at=self._now_utc(),
        )
        self.config.appointment_types[reference] = record
        self._append_event("appointment_type", reference, "type_published")
        return self._type_payload(record)

    @tool
    def publish_availability_window(
        self,
        appointment_type_reference: str,
        local_date: str,
        start_local_time: str,
        host_reference: Optional[str] = None,
        location_detail: Optional[str] = None,
        repeat_count: Optional[int] = None,
        repeat_interval_days: Optional[int] = None,
    ) -> dict:
        """Publish bookable capacity for one appointment type on a Spokane local date and start time.

        Windows must be a Monday-Friday business day, start on a 15-minute boundary at or after
        08:00 local, end by 17:30 local, start after the desk clock, and not overlap another
        window for the same host (or the same physical location). Any failing repetition refuses
        the whole request.

        Args:
            appointment_type_reference: Type from list_appointment_types whose duration and
                location the windows inherit.
            local_date: Spokane local start date in YYYY-MM-DD, a weekday, e.g. 2026-07-21.
            start_local_time: Spokane local start time in HH:MM on a 15-minute boundary within
                office hours, e.g. 10:00.
            host_reference: Host from get_reference_data; omit to use the type's default host.
            location_detail: Room or site text; omit to use the type's location detail.
            repeat_count: Number of windows to create, 1 when omitted, at most 10.
            repeat_interval_days: Calendar days between repetitions; 1 when omitted.

        Returns:
            collection of the created window records (window_reference, start_time, end_time,
            starts_at_local, ends_at_local, host, window_status) plus pagination.count; search_open_slots
            lists them for booking.
        """
        aptype = (
            self.config.appointment_types.get(appointment_type_reference)
            if isinstance(appointment_type_reference, str)
            else None
        )
        if aptype is None:
            return refusal(
                "unknown_type",
                f"No appointment type {appointment_type_reference!r}; see list_appointment_types.",
                "appointment_type_reference",
            )
        if not aptype.active:
            return refusal(
                "type_retired",
                f"Appointment type {aptype.appointment_type_reference} was retired at {aptype.retired_at}.",
                "appointment_type_reference",
            )

        try:
            day = parse_local_date(local_date)
        except ValueError as exc:
            return refusal("invalid_local_date", str(exc), "local_date")
        if not isinstance(start_local_time, str):
            return refusal("invalid_start_local_time", "start_local_time must be HH:MM.", "start_local_time")
        text_time = start_local_time.strip()
        try:
            hour_text, minute_text = text_time.split(":")
            hour, minute = int(hour_text), int(minute_text)
        except (ValueError, AttributeError):
            return refusal(
                "invalid_start_local_time",
                f"start_local_time {start_local_time!r} must be HH:MM.",
                "start_local_time",
            )
        if not (0 <= hour <= 23 and 0 <= minute <= 59) or len(hour_text) != 2 or len(minute_text) != 2:
            return refusal(
                "invalid_start_local_time",
                f"start_local_time {start_local_time!r} must be HH:MM.",
                "start_local_time",
            )
        if minute % 15 != 0:
            return refusal(
                "start_time_not_aligned",
                f"start_local_time {text_time} is not on a 15-minute boundary.",
                "start_local_time",
            )

        if host_reference is None:
            host_ref = aptype.default_host_reference
        elif isinstance(host_reference, str) and self._host(host_reference) is not None:
            host_ref = host_reference
        else:
            return refusal(
                "unknown_host",
                f"host_reference must be one of {', '.join(sorted(HOSTS_BY_REFERENCE))}.",
                "host_reference",
            )
        host = self._host(host_ref) or {}

        if location_detail is None:
            detail = aptype.location_detail
        elif isinstance(location_detail, str) and location_detail.strip():
            detail = location_detail.strip()
        else:
            return refusal(
                "invalid_location_detail",
                "location_detail must be a non-blank string or omitted.",
                "location_detail",
            )

        if repeat_count is None:
            count = 1
        elif isinstance(repeat_count, int) and not isinstance(repeat_count, bool) and 1 <= repeat_count <= 10:
            count = repeat_count
        else:
            return refusal(
                "invalid_repeat_count", "repeat_count must be an integer from 1 to 10.", "repeat_count"
            )
        if repeat_interval_days is None:
            interval = 1
        elif (
            isinstance(repeat_interval_days, int)
            and not isinstance(repeat_interval_days, bool)
            and repeat_interval_days >= 1
        ):
            interval = repeat_interval_days
        else:
            return refusal(
                "invalid_repeat_interval_days",
                "repeat_interval_days must be a positive integer.",
                "repeat_interval_days",
            )

        now = self._now()
        candidates = []
        seen_references = set(self.config.availability_windows)
        for index in range(count):
            day_i = day + timedelta(days=index * interval)
            if day_i.weekday() > 4:
                return refusal(
                    "not_business_day",
                    f"{day_i.isoformat()} is not a Monday-Friday business day.",
                    "local_date",
                )
            start_local = datetime(day_i.year, day_i.month, day_i.day, hour, minute, tzinfo=DESK_ZONE)
            end_local = start_local + timedelta(minutes=aptype.duration_minutes)
            open_local = start_local.replace(hour=OFFICE_OPEN[0], minute=OFFICE_OPEN[1])
            close_local = start_local.replace(hour=OFFICE_CLOSE[0], minute=OFFICE_CLOSE[1])
            if start_local < open_local or end_local > close_local:
                return refusal(
                    "outside_office_hours",
                    f"A {aptype.duration_minutes}-minute window starting {text_time} local on "
                    f"{day_i.isoformat()} would run outside 08:00-17:30 local.",
                    "start_local_time",
                )
            start_utc = start_local.astimezone(UTC)
            end_utc = end_local.astimezone(UTC)
            if start_utc <= now:
                return refusal(
                    "window_in_past",
                    f"Window start {utc_text(start_utc)} is not after the desk clock {self.config.current_time}.",
                    "local_date",
                )
            conflict = self._window_conflict(
                start_utc, end_utc, host_ref, aptype.location_kind, detail
            )
            if conflict is not None:
                return refusal(
                    "window_overlap",
                    f"Window {utc_text(start_utc)} overlaps existing window "
                    f"{conflict.window_reference} ({conflict.host_reference} / {conflict.location_detail}).",
                    "start_local_time",
                )
            base_ref = _opening_window_reference(day_i.isoformat(), text_time, aptype.appointment_type_reference)
            window_ref = base_ref
            suffix = 1
            while window_ref in seen_references:
                suffix += 1
                window_ref = f"{base_ref}_{suffix}"
            seen_references.add(window_ref)
            candidates.append(
                AvailabilityWindow(
                    window_reference=window_ref,
                    appointment_type_reference=aptype.appointment_type_reference,
                    start_time=utc_text(start_utc),
                    end_time=utc_text(end_utc),
                    starts_at_local=local_text(start_local),
                    ends_at_local=local_text(end_local),
                    local_date=day_i.isoformat(),
                    duration_minutes=aptype.duration_minutes,
                    location_kind=aptype.location_kind,
                    location_detail=detail,
                    host_reference=host_ref,
                    host_email=host.get("host_email", ""),
                    host_name=host.get("host_name", ""),
                    window_status="open",
                    published_at=utc_text(now),
                )
            )

        for record in candidates:
            self.config.availability_windows[record.window_reference] = record
        for record in candidates:
            self._append_event("window", record.window_reference, "window_published")
        return {
            "collection": [self._window_payload(record) for record in candidates],
            "pagination": {"count": len(candidates)},
        }

    @tool
    def search_open_slots(
        self,
        local_date_from: Optional[str] = None,
        local_date_to: Optional[str] = None,
        appointment_type_reference: Optional[str] = None,
        location_kind: Optional[str] = None,
        host_reference: Optional[str] = None,
    ) -> dict:
        """List open, still-future availability windows the rep can book, with local and UTC times.

        Pure read. Booked, withdrawn and past windows are excluded. The local date range defaults
        to the desk's next seven local calendar days.

        Args:
            local_date_from: Earliest Spokane local date (YYYY-MM-DD); defaults to today local.
            local_date_to: Latest Spokane local date (YYYY-MM-DD); defaults to six days after today.
            appointment_type_reference: Restrict to one appointment type.
            location_kind: Restrict to physical or custom windows.
            host_reference: Restrict to one host from the host catalog.

        Returns:
            collection of bookable slots (window_reference, start_time, end_time, starts_at_local,
            ends_at_local, duration_minutes, host) each with status "available" and
            invitees_remaining 1, plus pagination.count.
        """
        today_local = self._now().astimezone(DESK_ZONE).date()
        try:
            date_from = parse_local_date(local_date_from) if local_date_from is not None else today_local
            date_to = (
                parse_local_date(local_date_to)
                if local_date_to is not None
                else today_local + timedelta(days=6)
            )
        except ValueError as exc:
            return refusal("invalid_date", str(exc), "local_date_from")
        if date_to < date_from:
            return refusal(
                "invalid_date_range",
                f"local_date_to {date_to.isoformat()} precedes local_date_from {date_from.isoformat()}.",
                "local_date_to",
            )
        if location_kind is not None and location_kind not in LOCATION_KINDS:
            return refusal(
                "unknown_location_kind",
                f"location_kind must be one of {', '.join(LOCATION_KINDS)}.",
                "location_kind",
            )
        now = self._now()
        rows = []
        for window in self.config.availability_windows.values():
            if window.window_status != "open":
                continue
            if parse_instant(window.start_time) <= now:
                continue
            window_date = parse_local_date(window.local_date)
            if window_date < date_from or window_date > date_to:
                continue
            if (
                appointment_type_reference is not None
                and window.appointment_type_reference != appointment_type_reference
            ):
                continue
            if location_kind is not None and window.location_kind != location_kind:
                continue
            if host_reference is not None and window.host_reference != host_reference:
                continue
            aptype = self.config.appointment_types.get(window.appointment_type_reference)
            rows.append((parse_instant(window.start_time), window, aptype))
        rows.sort(key=lambda item: (item[0], item[1].window_reference))
        collection = []
        for _, window, aptype in rows:
            collection.append(
                {
                    "window_reference": window.window_reference,
                    "appointment_type_reference": window.appointment_type_reference,
                    "appointment_type_name": aptype.name if aptype is not None else None,
                    "status": "available",
                    "invitees_remaining": 1,
                    "start_time": window.start_time,
                    "end_time": window.end_time,
                    "starts_at_local": window.starts_at_local,
                    "ends_at_local": window.ends_at_local,
                    "local_date": window.local_date,
                    "time_zone": window.time_zone,
                    "duration_minutes": window.duration_minutes,
                    "location_kind": window.location_kind,
                    "location_detail": window.location_detail,
                    "host_reference": window.host_reference,
                    "host_name": window.host_name,
                }
            )
        return {"collection": collection, "pagination": {"count": len(collection)}}

    @tool
    def list_availability_windows(
        self,
        local_date_from: Optional[str] = None,
        local_date_to: Optional[str] = None,
        appointment_type_reference: Optional[str] = None,
        window_status: Optional[str] = None,
        host_reference: Optional[str] = None,
    ) -> dict:
        """Inspect every published window in any state so a mis-published, consumed or withdrawn slot stays readable.

        Pure read. Past windows are included; newest local date first.

        Args:
            local_date_from: Earliest Spokane local date (YYYY-MM-DD) to include.
            local_date_to: Latest Spokane local date (YYYY-MM-DD) to include.
            appointment_type_reference: Restrict to one appointment type.
            window_status: Restrict to open, booked or withdrawn.
            host_reference: Restrict to one host from the host catalog.

        Returns:
            collection of full window records (window_reference, timing, host, window_status,
            booking_reference, withdrawn_at, withdrawal_reason) plus pagination.count.
        """
        try:
            date_from = parse_local_date(local_date_from) if local_date_from is not None else None
            date_to = parse_local_date(local_date_to) if local_date_to is not None else None
        except ValueError as exc:
            return refusal("invalid_date", str(exc), "local_date_from")
        if window_status is not None and window_status not in WINDOW_STATUSES:
            return refusal(
                "unknown_window_status",
                f"window_status must be one of {', '.join(WINDOW_STATUSES)}.",
                "window_status",
            )
        rows = []
        for window in self.config.availability_windows.values():
            window_date = parse_local_date(window.local_date)
            if date_from is not None and window_date < date_from:
                continue
            if date_to is not None and window_date > date_to:
                continue
            if (
                appointment_type_reference is not None
                and window.appointment_type_reference != appointment_type_reference
            ):
                continue
            if window_status is not None and window.window_status != window_status:
                continue
            if host_reference is not None and window.host_reference != host_reference:
                continue
            rows.append(window)
        rows.sort(key=lambda item: (parse_instant(item.start_time), item.window_reference), reverse=True)
        return {
            "collection": [self._window_payload(row) for row in rows],
            "pagination": {"count": len(rows)},
        }

    @tool
    def withdraw_availability_window(self, window_reference: str, reason: str) -> dict:
        """Retire a window published with a wrong time, type, host or room, keeping it readable as withdrawn.

        A booked window must first have its appointment rescheduled or cancelled, which returns the
        window to open; a withdrawn window never reopens.

        Args:
            window_reference: Window to retire, from search_open_slots or list_availability_windows.
            reason: Why the slot is being retired.

        Returns:
            The withdrawn window record (window_reference, local_date, starts_at_local, window_status,
            withdrawn_at, withdrawal_reason) the coordinator can confirm in list_availability_windows.
        """
        window = (
            self.config.availability_windows.get(window_reference)
            if isinstance(window_reference, str)
            else None
        )
        if window is None:
            return refusal(
                "window_not_found",
                f"No availability window with reference {window_reference!r}.",
                "window_reference",
            )
        if window.window_status == "booked":
            return refusal(
                "window_booked",
                f"Window {window.window_reference} is occupied by {window.booking_reference}; "
                f"reschedule or cancel that appointment first.",
                "window_reference",
            )
        if window.window_status == "withdrawn":
            return refusal(
                "window_already_withdrawn",
                f"Window {window.window_reference} was withdrawn at {window.withdrawn_at}.",
                "window_reference",
            )
        if not isinstance(reason, str) or not reason.strip():
            return refusal("invalid_reason", "reason must be a non-blank string.", "reason")
        now_utc = self._now_utc()
        window.window_status = "withdrawn"
        window.withdrawn_at = now_utc
        window.withdrawal_reason = reason.strip()
        window.booking_reference = None
        self._append_event(
            "window", window.window_reference, "window_withdrawn", note=reason.strip(), changed_fields=["window_status"]
        )
        return {
            "window_reference": window.window_reference,
            "appointment_type_reference": window.appointment_type_reference,
            "local_date": window.local_date,
            "starts_at_local": window.starts_at_local,
            "window_status": window.window_status,
            "booking_reference": window.booking_reference,
            "withdrawn_at": window.withdrawn_at,
            "withdrawal_reason": window.withdrawal_reason,
        }

    @tool
    def retire_appointment_type(self, appointment_type_reference: str, reason: str) -> dict:
        """Stop offering a demo product, withdrawing its still-open windows while past bookings stay readable.

        Args:
            appointment_type_reference: Type to retire, from list_appointment_types.
            reason: Why the product is retired.

        Returns:
            The retired type record with retired_at, retirement_reason and windows_withdrawn;
            book_demo then refuses this type with type_retired.
        """
        aptype = (
            self.config.appointment_types.get(appointment_type_reference)
            if isinstance(appointment_type_reference, str)
            else None
        )
        if aptype is None:
            return refusal(
                "unknown_type",
                f"No appointment type {appointment_type_reference!r}; see list_appointment_types.",
                "appointment_type_reference",
            )
        if not aptype.active:
            return refusal(
                "type_already_retired",
                f"Appointment type {aptype.appointment_type_reference} was retired at {aptype.retired_at}.",
                "appointment_type_reference",
            )
        if not isinstance(reason, str) or not reason.strip():
            return refusal("invalid_reason", "reason must be a non-blank string.", "reason")
        now_utc = self._now_utc()
        aptype.active = False
        aptype.retired_at = now_utc
        aptype.retirement_reason = reason.strip()
        withdrawn = 0
        for window in self.config.availability_windows.values():
            if window.appointment_type_reference != aptype.appointment_type_reference:
                continue
            if window.window_status != "open":
                continue
            window.window_status = "withdrawn"
            window.withdrawn_at = now_utc
            window.withdrawal_reason = (
                f"Appointment type {aptype.appointment_type_reference} retired: {reason.strip()}"
            )
            window.booking_reference = None
            withdrawn += 1
            self._append_event(
                "window",
                window.window_reference,
                "window_withdrawn",
                note=window.withdrawal_reason,
                changed_fields=["window_status"],
            )
        self._append_event(
            "appointment_type",
            aptype.appointment_type_reference,
            "type_retired",
            note=reason.strip(),
            changed_fields=["active"],
        )
        payload = self._type_payload(aptype)
        payload["windows_withdrawn"] = withdrawn
        return payload

    # ==================================================================
    # upstream handoffs (received, not authored here)
    # ==================================================================

    def _unique_recorded_at(self) -> str:
        base = self._now_utc()
        taken = {row.recorded_at for row in self.config.opportunity_mirrors}
        if base not in taken:
            return base
        for index in range(1, 1000):
            candidate = base[:-1] + f".{index:03d}Z"
            if candidate not in taken:
                return candidate
        raise ValueError("cannot allocate a unique recorded_at")

    @tool
    def record_opportunity_reference(
        self,
        opportunity_reference: str,
        opportunity_version: int,
        organization_reference: str,
        contact_reference: str,
        stage: str,
        estimate_usd: float,
        contact_email: Optional[str] = None,
        owner: Optional[str] = None,
        source_reference: Optional[str] = None,
    ) -> dict:
        """Record the AccountBook opportunity, contact and version facts a demo will be booked against.

        A higher version supersedes the current row; a lower version is refused as stale and an
        equal version can never change the contact.

        Args:
            opportunity_reference: Opportunity id from AccountBook, e.g. opp_4a91c2.
            opportunity_version: Version number read from AccountBook for that opportunity.
            organization_reference: Organization id AccountBook reports; copied onto bookings.
            contact_reference: Contact AccountBook reports; a booking naming any other contact is refused.
            stage: Opportunity stage as reported, e.g. qualified; informational only.
            estimate_usd: USD estimate from AccountBook; informational, this desk prices nothing.
            contact_email: Contact email from AccountBook, informational; omit for null.
            owner: Opportunity owner (rep) as reported; omit for null.
            source_reference: Upstream reference the rep cites, e.g. the qualified lead reference.

        Returns:
            The stored mirror row (opportunity_version, contact_reference, recorded_at,
            superseded_by) plus previous_version, so book_demo can bind a demo to that version.
        """
        for label, value in (
            ("opportunity_reference", opportunity_reference),
            ("organization_reference", organization_reference),
            ("contact_reference", contact_reference),
            ("stage", stage),
        ):
            if not isinstance(value, str) or not value.strip():
                return refusal(f"invalid_{label}", f"{label} must be a non-blank string.", label)
        if not isinstance(opportunity_version, int) or isinstance(opportunity_version, bool) or opportunity_version < 1:
            return refusal(
                "invalid_opportunity_version",
                "opportunity_version must be a positive integer.",
                "opportunity_version",
            )
        if isinstance(estimate_usd, bool) or not isinstance(estimate_usd, (int, float)):
            return refusal(
                "invalid_estimate_usd", "estimate_usd must be a number.", "estimate_usd"
            )
        if estimate_usd != estimate_usd or estimate_usd in (float("inf"), float("-inf")):
            return refusal("invalid_estimate_usd", "estimate_usd must be finite.", "estimate_usd")
        for label, value in (
            ("contact_email", contact_email),
            ("owner", owner),
            ("source_reference", source_reference),
        ):
            if value is not None and not isinstance(value, str):
                return refusal(f"invalid_{label}", f"{label} must be a string or omitted.", label)

        current = self._current_opportunity(opportunity_reference)
        if current is not None:
            if opportunity_version < current.opportunity_version:
                return refusal(
                    "stale_opportunity_version",
                    f"Opportunity {opportunity_reference} already has version "
                    f"{current.opportunity_version} recorded; version {opportunity_version} cannot replace it.",
                    "opportunity_version",
                )
            if opportunity_version == current.opportunity_version:
                if current.contact_reference != contact_reference:
                    return refusal(
                        "conflicting_contact_for_version",
                        f"Opportunity {opportunity_reference} version {opportunity_version} is recorded for "
                        f"contact {current.contact_reference}, not {contact_reference}.",
                        "contact_reference",
                    )
                if (
                    current.organization_reference == organization_reference
                    and current.contact_email == contact_email
                    and current.stage == stage
                    and current.owner == owner
                    and float(current.estimate_usd) == float(estimate_usd)
                    and current.source_reference == source_reference
                ):
                    return refusal(
                        "duplicate_opportunity_reference",
                        f"Opportunity {opportunity_reference} version {opportunity_version} is already recorded "
                        f"with these facts at {current.recorded_at}.",
                        "opportunity_version",
                    )

        previous_version = current.opportunity_version if current is not None else None
        recorded_at = self._unique_recorded_at()
        row = OpportunityMirror(
            opportunity_reference=opportunity_reference,
            opportunity_version=opportunity_version,
            organization_reference=organization_reference,
            contact_reference=contact_reference,
            contact_email=contact_email,
            stage=stage,
            owner=owner,
            estimate_usd=float(estimate_usd),
            source_reference=source_reference,
            recorded_at=recorded_at,
            superseded_by=None,
        )
        if current is not None:
            current.superseded_by = recorded_at
        self.config.opportunity_mirrors.append(row)
        self._append_event(
            "appointment",
            opportunity_reference,
            "opportunity_reference_recorded",
            note=f"version {opportunity_version}",
            changed_fields=["opportunity_version"],
        )
        payload = self._mirror_payload(row)
        payload["previous_version"] = previous_version
        return payload

    @tool
    def get_opportunity_reference(self, opportunity_reference: str) -> dict:
        """Read the current opportunity mirror row plus the versions it superseded.

        Pure read; the coordinator confirms the contact and version a demo will be bound to.

        Args:
            opportunity_reference: Opportunity id to look up, e.g. opp_4a91c2.

        Returns:
            current (the row with superseded_by null: contact_reference, opportunity_version,
            organization_reference, recorded_at) plus superseded rows newest first.
        """
        rows = self._opportunity_rows(opportunity_reference) if isinstance(opportunity_reference, str) else []
        if not rows:
            return refusal(
                "opportunity_not_recorded",
                f"No opportunity reference recorded for {opportunity_reference!r}.",
                "opportunity_reference",
            )
        current = self._current_opportunity(opportunity_reference)
        superseded = [row for row in rows if row is not current]
        superseded.sort(key=lambda row: parse_instant(row.recorded_at), reverse=True)
        return {
            "current": self._mirror_payload(current) if current is not None else None,
            "superseded": [self._mirror_payload(row) for row in superseded],
        }

    @tool
    def record_contactability_read(
        self,
        contact_reference: str,
        usable_channels: List[str],
        email_consent: bool,
        phone_consent: bool,
        suppression_reasons: List[str],
        source_reference: str,
        read_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        contact_email: Optional[str] = None,
        contact_phone: Optional[str] = None,
    ) -> dict:
        """Store CampaignRoster's contactability read for one contact; consent is never authored here.

        The row with the latest read_at is current per contact; an out-of-order read is stored as a
        superseded historical row. Booking freezes the read it used, so a later read never changes an
        existing appointment.

        Args:
            contact_reference: CampaignRoster contact id the read describes.
            usable_channels: Subset of ["email","phone"]; empty means neither channel is usable.
            email_consent: Email consent flag as reported; stored verbatim.
            phone_consent: Phone consent flag as reported; stored verbatim.
            suppression_reasons: Reasons such as opted_out, do_not_contact, missing_destination.
            source_reference: Campaign source code or reference, e.g. expo-2026.
            read_at: ISO 8601 instant with offset when CampaignRoster took the read; the currency key.
            contact_email: Destination email reported; omit for null.
            contact_phone: Destination phone reported; omit for null.

        Returns:
            The stored read (contactability_read_reference, usable_channels, read_at, superseded_by)
            with current and current_read_reference, which book_demo then freezes on the booking.
        """
        if not isinstance(contact_reference, str) or not contact_reference.strip():
            return refusal(
                "invalid_contact_reference",
                "contact_reference must be a non-blank string.",
                "contact_reference",
            )
        if not isinstance(source_reference, str) or not source_reference.strip():
            return refusal(
                "invalid_source_reference",
                "source_reference must be a non-blank string.",
                "source_reference",
            )
        for label, value in (("email_consent", email_consent), ("phone_consent", phone_consent)):
            if not isinstance(value, bool):
                return refusal(f"invalid_{label}", f"{label} must be a boolean.", label)
        for label, value in (
            ("usable_channels", usable_channels),
            ("suppression_reasons", suppression_reasons),
        ):
            if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
                return refusal(f"invalid_{label}", f"{label} must be an array of strings.", label)
        for channel in usable_channels:
            if channel not in CONFIRMATION_CHANNELS:
                return refusal(
                    "unknown_usable_channel",
                    f"usable_channels entries must be one of {', '.join(CONFIRMATION_CHANNELS)}; "
                    f"got {channel!r}.",
                    "usable_channels",
                )
        channels: List[str] = []
        for channel in usable_channels:
            if channel not in channels:
                channels.append(channel)
        reasons: List[str] = []
        for reason in suppression_reasons:
            if reason not in reasons:
                reasons.append(reason)
        for label, value in (("contact_email", contact_email), ("contact_phone", contact_phone)):
            if value is not None and not isinstance(value, str):
                return refusal(f"invalid_{label}", f"{label} must be a string or omitted.", label)
        try:
            read_instant = parse_instant(read_at)
        except ValueError as exc:
            return refusal("invalid_read_at", str(exc), "read_at")

        current = self._current_read(contact_reference)
        if current is not None:
            current_instant = parse_instant(current.read_at)
            if current_instant == read_instant:
                identical = (
                    current.usable_channels == channels
                    and current.email_consent is email_consent
                    and current.phone_consent is phone_consent
                    and current.suppression_reasons == reasons
                    and current.contact_email == contact_email
                    and current.contact_phone == contact_phone
                    and current.source_reference == source_reference
                )
                if identical:
                    return refusal(
                        "duplicate_contactability_read",
                        f"An identical read for {contact_reference} already exists at {current.read_at}.",
                        "read_at",
                    )
                return refusal(
                    "conflicting_contactability_read_at",
                    f"A different read for {contact_reference} already exists at {current.read_at}.",
                    "read_at",
                )

        reference = self._next_read_reference()
        becomes_current = current is None or read_instant > parse_instant(current.read_at)
        row = ContactabilityRead(
            contactability_read_reference=reference,
            contact_reference=contact_reference,
            usable_channels=channels,
            email_consent=email_consent,
            phone_consent=phone_consent,
            suppression_reasons=reasons,
            contact_email=contact_email,
            contact_phone=contact_phone,
            source_reference=source_reference,
            read_at=utc_text(read_instant),
            superseded_by=None,
        )
        if becomes_current and current is not None:
            current.superseded_by = reference
        if not becomes_current and current is not None:
            row.superseded_by = current.contactability_read_reference
        self.config.contactability_reads.append(row)
        self._append_event(
            "appointment",
            contact_reference,
            "contactability_read_recorded",
            note=f"read {reference}",
            changed_fields=["usable_channels"],
        )
        payload = self._read_payload(row)
        payload["current"] = becomes_current
        payload["current_read_reference"] = self._current_read(contact_reference).contactability_read_reference
        return payload

    @tool
    def get_contactability_read(self, contact_reference: str) -> dict:
        """Read the current contactability mirror for a contact and the channel a confirmation would use.

        Pure read. CampaignRoster owns consent; this desk only stores what it was told.

        Args:
            contact_reference: Contact reference whose current read is wanted.

        Returns:
            current (the read row with consent flags, usable_channels, destinations, read_at),
            would_use_channel (email, phone or null) and history of earlier reads newest first.
        """
        current = self._current_read(contact_reference) if isinstance(contact_reference, str) else None
        if current is None:
            return refusal(
                "contactability_unknown",
                f"No contactability read recorded for {contact_reference!r}.",
                "contact_reference",
            )
        return {
            "current": self._read_payload(current),
            "would_use_channel": self._derive_channel(current),
            "history": [self._read_payload(row) for row in self._read_history(contact_reference)],
        }

    # ==================================================================
    # booking lifecycle
    # ==================================================================

    def _window_location(self, window: AvailabilityWindow, appointment_reference: str) -> AppointmentLocation:
        if window.location_kind == "custom":
            return AppointmentLocation(
                type="custom",
                location=f"{window.location_detail} (join code {appointment_reference})",
            )
        return AppointmentLocation(type="physical", location=window.location_detail)

    @tool
    def book_demo(
        self,
        window_reference: str,
        opportunity_reference: str,
        contact_reference: str,
        meeting_note: Optional[str] = None,
    ) -> dict:
        """Book one open window as the appointment of record for an opportunity and a contact.

        The window must be open and in the future, its type active, the recorded opportunity mirror
        must name this contact, and the current contactability read must have a usable channel. The
        confirmation channel and the read it came from are frozen on the booking.

        Args:
            window_reference: Open window from search_open_slots that the demo occupies.
            opportunity_reference: Opportunity previously recorded by record_opportunity_reference.
            contact_reference: Contact to invite; must match the contact on the opportunity mirror.
            meeting_note: Free-text note for the demo; omit for null.

        Returns:
            The full appointment record (appointment_reference, window_reference, timing, binding,
            confirmation_channel, status scheduled) that record_attendance and
            get_appointment_standing later name.
        """
        window = (
            self.config.availability_windows.get(window_reference)
            if isinstance(window_reference, str)
            else None
        )
        if window is None:
            return refusal(
                "window_not_found",
                f"No availability window with reference {window_reference!r}.",
                "window_reference",
            )
        if window.window_status != "open":
            return refusal(
                "window_not_open",
                f"Window {window.window_reference} is {window.window_status}"
                + (
                    f" (occupied by {window.booking_reference})" if window.booking_reference else ""
                )
                + "; choose another slot from search_open_slots.",
                "window_reference",
            )
        if parse_instant(window.start_time) <= self._now():
            return refusal(
                "window_in_past",
                f"Window {window.window_reference} starts {window.start_time}, not after the desk clock "
                f"{self.config.current_time}.",
                "window_reference",
            )
        aptype = self.config.appointment_types.get(window.appointment_type_reference)
        if aptype is None or not aptype.active:
            return refusal(
                "type_retired",
                f"Appointment type {window.appointment_type_reference} is no longer bookable.",
                "window_reference",
            )
        if not isinstance(opportunity_reference, str) or not opportunity_reference.strip():
            return refusal(
                "invalid_opportunity_reference",
                "opportunity_reference must be a non-blank string.",
                "opportunity_reference",
            )
        mirror = self._current_opportunity(opportunity_reference)
        if mirror is None:
            return refusal(
                "opportunity_not_recorded",
                f"No current opportunity reference for {opportunity_reference}; record it first.",
                "opportunity_reference",
            )
        if not isinstance(contact_reference, str) or not contact_reference.strip():
            return refusal(
                "invalid_contact_reference",
                "contact_reference must be a non-blank string.",
                "contact_reference",
            )
        if mirror.contact_reference != contact_reference:
            return refusal(
                "contact_not_on_opportunity",
                f"Opportunity {opportunity_reference} is recorded for contact {mirror.contact_reference}, "
                f"not {contact_reference}.",
                "contact_reference",
            )
        read = self._current_read(contact_reference)
        if read is None:
            return refusal(
                "contactability_unknown",
                f"No current contactability read for {contact_reference}; marketing must record one first.",
                "contact_reference",
            )
        channel = self._derive_channel(read)
        if channel is None:
            return refusal(
                "no_usable_confirmation_channel",
                f"Contact {contact_reference} has no usable email or phone channel in read "
                f"{read.contactability_read_reference}.",
                "contact_reference",
            )
        if meeting_note is not None and not isinstance(meeting_note, str):
            return refusal("invalid_meeting_note", "meeting_note must be a string or omitted.", "meeting_note")

        now_utc = self._now_utc()
        reference = self._next_appointment_reference()
        appointment = DemoAppointment(
            appointment_reference=reference,
            appointment_type_reference=window.appointment_type_reference,
            appointment_type_name=aptype.name,
            window_reference=window.window_reference,
            opportunity_reference=mirror.opportunity_reference,
            opportunity_version=mirror.opportunity_version,
            contact_reference=contact_reference,
            organization_reference=mirror.organization_reference,
            host_reference=window.host_reference,
            host_email=window.host_email,
            host_name=window.host_name,
            status="scheduled",
            start_time=window.start_time,
            end_time=window.end_time,
            starts_at_local=window.starts_at_local,
            ends_at_local=window.ends_at_local,
            duration_minutes=window.duration_minutes,
            location=self._window_location(window, reference),
            confirmation_channel=channel,
            contactability_read_reference=read.contactability_read_reference,
            contactability_read_at=read.read_at,
            contactable_channels_at_booking=list(read.usable_channels),
            meeting_note=meeting_note,
            created_at=now_utc,
            updated_at=now_utc,
        )
        self.config.appointments[reference] = appointment
        window.window_status = "booked"
        window.booking_reference = reference
        self._append_event(
            "appointment", reference, "demo_booked", note=meeting_note, changed_fields=[]
        )
        return self._appointment_payload(appointment)

    @tool
    def reschedule_demo(
        self,
        appointment_reference: str,
        new_window_reference: str,
        reason_code: Literal[
            "contact_requested",
            "host_unavailable",
            "wrong_slot_published",
            "opportunity_timing_changed",
            "other",
        ],
        note: Optional[str] = None,
    ) -> dict:
        """Move a scheduled demo to another open future window of the same type, superseding the original.

        The original becomes rescheduled and its window returns to open; the new appointment carries
        supersedes_appointment_reference and re-derives the confirmation channel from the current
        contactability read.

        Args:
            appointment_reference: Scheduled appointment being moved.
            new_window_reference: Open future window of the same appointment type from search_open_slots.
            reason_code: contact_requested, host_unavailable, wrong_slot_published,
                opportunity_timing_changed or other.
            note: Free-text detail recorded with the reschedule event; omit for null.

        Returns:
            appointment (the live replacement: appointment_reference, window_reference, timing,
            confirmation_channel, supersedes_appointment_reference) and superseded (the original now
            rescheduled, with replaced_by_appointment_reference).
        """
        original = (
            self.config.appointments.get(appointment_reference)
            if isinstance(appointment_reference, str)
            else None
        )
        if original is None:
            return refusal(
                "appointment_not_found",
                f"No appointment with reference {appointment_reference!r}.",
                "appointment_reference",
            )
        if original.status != "scheduled":
            return refusal(
                "appointment_not_scheduled",
                f"{original.appointment_reference} is {original.status} and cannot be rescheduled.",
                "appointment_reference",
            )
        if original.attendance_code is not None:
            return refusal(
                "attendance_already_recorded",
                f"Attendance {original.attendance_code} is already recorded on "
                f"{original.appointment_reference}; cancel it and book a new demo instead.",
                "appointment_reference",
            )
        if reason_code not in RESCHEDULE_REASON_CODES:
            return refusal(
                "unknown_reason_code",
                f"reason_code must be one of {', '.join(RESCHEDULE_REASON_CODES)}.",
                "reason_code",
            )
        if note is not None and not isinstance(note, str):
            return refusal("invalid_note", "note must be a string or omitted.", "note")
        target = (
            self.config.availability_windows.get(new_window_reference)
            if isinstance(new_window_reference, str)
            else None
        )
        if target is None:
            return refusal(
                "target_window_not_open",
                f"No availability window with reference {new_window_reference!r}.",
                "new_window_reference",
            )
        if target.window_status != "open" or parse_instant(target.start_time) <= self._now():
            return refusal(
                "target_window_not_open",
                f"Window {target.window_reference} is {target.window_status} and must start after the desk "
                f"clock {self.config.current_time}.",
                "new_window_reference",
            )
        if target.appointment_type_reference != original.appointment_type_reference:
            return refusal(
                "type_mismatch",
                f"Window {target.window_reference} is for {target.appointment_type_reference}, but "
                f"{original.appointment_reference} is {original.appointment_type_reference}; "
                f"a reschedule must keep the same appointment type.",
                "new_window_reference",
            )
        if target.window_reference == original.window_reference:
            return refusal(
                "target_window_not_open",
                f"Window {target.window_reference} already holds {original.appointment_reference}.",
                "new_window_reference",
            )

        read = self._current_read(original.contact_reference)
        if read is None:
            channel = original.confirmation_channel
            read_reference = original.contactability_read_reference
            read_at = original.contactability_read_at
            channels = list(original.contactable_channels_at_booking)
        else:
            derived = self._derive_channel(read)
            if derived is None:
                return refusal(
                    "no_usable_confirmation_channel",
                    f"Contact {original.contact_reference} has no usable channel in current read "
                    f"{read.contactability_read_reference}; the reschedule cannot be confirmed.",
                    "appointment_reference",
                )
            channel = derived
            read_reference = read.contactability_read_reference
            read_at = read.read_at
            channels = list(read.usable_channels)

        mirror = self._current_opportunity(original.opportunity_reference)
        opportunity_version = original.opportunity_version
        if mirror is not None and mirror.contact_reference == original.contact_reference:
            opportunity_version = mirror.opportunity_version

        aptype = self.config.appointment_types.get(original.appointment_type_reference)
        now_utc = self._now_utc()
        reference = self._next_appointment_reference()
        replacement = DemoAppointment(
            appointment_reference=reference,
            appointment_type_reference=original.appointment_type_reference,
            appointment_type_name=original.appointment_type_name,
            window_reference=target.window_reference,
            opportunity_reference=original.opportunity_reference,
            opportunity_version=opportunity_version,
            contact_reference=original.contact_reference,
            organization_reference=original.organization_reference,
            host_reference=target.host_reference,
            host_email=target.host_email,
            host_name=target.host_name,
            status="scheduled",
            start_time=target.start_time,
            end_time=target.end_time,
            starts_at_local=target.starts_at_local,
            ends_at_local=target.ends_at_local,
            duration_minutes=target.duration_minutes,
            location=self._window_location(target, reference),
            confirmation_channel=channel,
            contactability_read_reference=read_reference,
            contactability_read_at=read_at,
            contactable_channels_at_booking=channels,
            rescheduled=False,
            supersedes_appointment_reference=original.appointment_reference,
            meeting_note=original.meeting_note,
            created_at=now_utc,
            updated_at=now_utc,
        )
        old_window = self.config.availability_windows.get(original.window_reference)
        self.config.appointments[reference] = replacement
        original.status = "rescheduled"
        original.rescheduled = True
        original.replaced_by_appointment_reference = reference
        original.updated_at = now_utc
        if old_window is not None and old_window.booking_reference == original.appointment_reference:
            old_window.window_status = "open"
            old_window.booking_reference = None
        target.window_status = "booked"
        target.booking_reference = reference
        self._append_event(
            "appointment",
            reference,
            "demo_rescheduled",
            reason_code=reason_code,
            note=note,
            changed_fields=["window_reference", "start_time", "end_time"],
        )
        self._append_event(
            "appointment",
            original.appointment_reference,
            "demo_rescheduled",
            reason_code=reason_code,
            note=note,
            changed_fields=["status", "replaced_by_appointment_reference"],
        )
        return {
            "appointment": self._appointment_payload(replacement),
            "superseded": {
                "appointment_reference": original.appointment_reference,
                "status": original.status,
                "rescheduled": original.rescheduled,
                "replaced_by_appointment_reference": original.replaced_by_appointment_reference,
                "window_reference": original.window_reference,
                "appointment_type_name": aptype.name if aptype is not None else original.appointment_type_name,
            },
        }

    @tool
    def cancel_demo(
        self,
        appointment_reference: str,
        canceller_type: Literal["host", "contact"],
        cancelled_by: str,
        reason_code: Literal[
            "contact_requested",
            "host_unavailable",
            "duplicate_booking",
            "wrong_reference",
            "opportunity_lost",
            "other",
        ],
        reason: str,
    ) -> dict:
        """Cancel a scheduled demo with a reason and who cancelled, releasing its window back to open.

        Attendance already recorded blocks cancellation. The cancelled appointment stays readable
        forever and is never reactivated; a wrong opportunity or contact is fixed by cancelling with
        reason wrong_reference and booking again.

        Args:
            appointment_reference: Scheduled appointment to cancel.
            canceller_type: host or contact - who cancelled.
            cancelled_by: Display name of the person who cancelled.
            reason_code: contact_requested, host_unavailable, duplicate_booking, wrong_reference,
                opportunity_lost or other.
            reason: Free-text explanation.

        Returns:
            The cancelled appointment record (status, cancellation object, window_reference now
            released) that get_appointment and get_appointment_standing read back.
        """
        appointment = (
            self.config.appointments.get(appointment_reference)
            if isinstance(appointment_reference, str)
            else None
        )
        if appointment is None:
            return refusal(
                "appointment_not_found",
                f"No appointment with reference {appointment_reference!r}.",
                "appointment_reference",
            )
        if appointment.status != "scheduled":
            return refusal(
                "appointment_not_scheduled",
                f"{appointment.appointment_reference} is {appointment.status} and cannot be cancelled again.",
                "appointment_reference",
            )
        if appointment.attendance_code is not None:
            return refusal(
                "attendance_already_recorded",
                f"Attendance {appointment.attendance_code} is already recorded on "
                f"{appointment.appointment_reference}; the demo was held and cannot be cancelled.",
                "appointment_reference",
            )
        if canceller_type not in CANCELLER_TYPES:
            return refusal(
                "unknown_canceller_type",
                f"canceller_type must be one of {', '.join(CANCELLER_TYPES)}.",
                "canceller_type",
            )
        if reason_code not in CANCELLATION_REASON_CODES:
            return refusal(
                "unknown_reason_code",
                f"reason_code must be one of {', '.join(CANCELLATION_REASON_CODES)}.",
                "reason_code",
            )
        for label, value in (("cancelled_by", cancelled_by), ("reason", reason)):
            if not isinstance(value, str) or not value.strip():
                return refusal(f"invalid_{label}", f"{label} must be a non-blank string.", label)

        now_utc = self._now_utc()
        appointment.status = "cancelled"
        appointment.cancellation = Cancellation(
            canceled_at=now_utc,
            canceled_by=cancelled_by.strip(),
            canceller_type=canceller_type,
            reason_code=reason_code,
            reason=reason.strip(),
        )
        appointment.updated_at = now_utc
        window = self.config.availability_windows.get(appointment.window_reference)
        if window is not None and window.booking_reference == appointment.appointment_reference:
            window.window_status = "open"
            window.booking_reference = None
        self._append_event(
            "appointment",
            appointment.appointment_reference,
            "demo_cancelled",
            reason_code=reason_code,
            note=reason.strip(),
            changed_fields=["status", "cancellation"],
        )
        return self._appointment_payload(appointment)

    @tool
    def record_attendance(
        self,
        appointment_reference: str,
        attendance_code: Literal["attended", "no_show", "not_held"],
        attendance_note: Optional[str] = None,
        correction_reason: Optional[str] = None,
    ) -> dict:
        """Record what actually happened at a started demo, or correct a mistaken code with a reason.

        Only a scheduled appointment at or after its start time takes attendance. A no_show or
        not_held outcome leaves the window booked because the capacity was consumed. Changing an
        already recorded code requires correction_reason and keeps the prior code in history.

        Args:
            appointment_reference: Scheduled appointment whose outcome is being recorded.
            attendance_code: attended, no_show or not_held.
            attendance_note: Optional operator note; omit for null.
            correction_reason: Mandatory only when an attendance code is already recorded and changes.

        Returns:
            The appointment's attendance block (attendance_code, attendance_recorded_at,
            attendance_note, attendance_history) with status and updated_at; the standing read then
            shows whether it is citable.
        """
        appointment = (
            self.config.appointments.get(appointment_reference)
            if isinstance(appointment_reference, str)
            else None
        )
        if appointment is None:
            return refusal(
                "appointment_not_found",
                f"No appointment with reference {appointment_reference!r}.",
                "appointment_reference",
            )
        if appointment.status != "scheduled":
            return refusal(
                "appointment_not_scheduled",
                f"{appointment.appointment_reference} is {appointment.status}; attendance is recorded only "
                f"on a scheduled appointment.",
                "appointment_reference",
            )
        if attendance_code not in ATTENDANCE_CODES:
            return refusal(
                "unknown_attendance_code",
                f"attendance_code must be one of {', '.join(ATTENDANCE_CODES)}.",
                "attendance_code",
            )
        if attendance_note is not None and not isinstance(attendance_note, str):
            return refusal(
                "invalid_attendance_note",
                "attendance_note must be a string or omitted.",
                "attendance_note",
            )
        now = self._now()
        start = parse_instant(appointment.start_time)
        if now < start:
            return refusal(
                "appointment_not_started",
                f"{appointment.appointment_reference} starts {appointment.start_time}, after the desk clock "
                f"{self.config.current_time}.",
                "appointment_reference",
            )
        if appointment.attendance_code is not None:
            if (
                appointment.attendance_code == attendance_code
                and attendance_note == appointment.attendance_note
            ):
                return refusal(
                    "attendance_unchanged",
                    f"{appointment.appointment_reference} already records {attendance_code} with this note.",
                    "attendance_code",
                )
            if not isinstance(correction_reason, str) or not correction_reason.strip():
                return refusal(
                    "correction_reason_required",
                    f"{appointment.appointment_reference} already records "
                    f"{appointment.attendance_code}; supply correction_reason to change it.",
                    "correction_reason",
                )
            now_utc = utc_text(now)
            appointment.attendance_history.append(
                AttendanceHistoryEntry(
                    attendance_code=appointment.attendance_code,
                    attendance_recorded_at=appointment.attendance_recorded_at or now_utc,
                    note=appointment.attendance_note,
                    correction_reason=correction_reason.strip(),
                    replaced_at=now_utc,
                )
            )
            appointment.attendance_code = attendance_code
            appointment.attendance_recorded_at = now_utc
            appointment.attendance_note = attendance_note
            appointment.updated_at = now_utc
            self._append_event(
                "appointment",
                appointment.appointment_reference,
                "attendance_recorded",
                note=attendance_note if attendance_note is not None else correction_reason.strip(),
                changed_fields=["attendance_code", "attendance_history"],
            )
        else:
            now_utc = utc_text(now)
            appointment.attendance_code = attendance_code
            appointment.attendance_recorded_at = now_utc
            appointment.attendance_note = attendance_note
            appointment.updated_at = now_utc
            self._append_event(
                "appointment",
                appointment.appointment_reference,
                "attendance_recorded",
                note=attendance_note,
                changed_fields=["attendance_code"],
            )
        return {
            "appointment_reference": appointment.appointment_reference,
            "status": appointment.status,
            "attendance_code": appointment.attendance_code,
            "attendance_recorded_at": appointment.attendance_recorded_at,
            "attendance_note": appointment.attendance_note,
            "attendance_history": [item.model_dump() for item in appointment.attendance_history],
            "updated_at": appointment.updated_at,
        }

    @tool
    def correct_appointment(
        self,
        appointment_reference: str,
        reason: str,
        meeting_note: Optional[str] = None,
        confirmation_channel: Optional[str] = None,
        host_reference: Optional[str] = None,
        location_detail: Optional[str] = None,
    ) -> dict:
        """Fix a mis-keyed meeting note, confirmation channel, host or location detail on a live appointment.

        Timing and duration changes go only through reschedule_demo; a wrong opportunity or contact is
        fixed by cancel_demo with reason wrong_reference and a fresh booking. A replacement host must be
        free at that time, and a channel must appear on the frozen contactability read.

        Args:
            appointment_reference: Live scheduled appointment to fix.
            reason: Why the correction is being made; stored on the correction history entry.
            meeting_note: Replacement meeting note.
            confirmation_channel: email or phone, one the frozen read listed as usable.
            host_reference: Replacement host from the host catalog; copied onto the appointment and window.
            location_detail: Replacement room or site text for the appointment and its window.

        Returns:
            The updated appointment record (changed fields, host, location, correction_history) that
            get_appointment reads back.
        """
        appointment = (
            self.config.appointments.get(appointment_reference)
            if isinstance(appointment_reference, str)
            else None
        )
        if appointment is None:
            return refusal(
                "appointment_not_found",
                f"No appointment with reference {appointment_reference!r}.",
                "appointment_reference",
            )
        if appointment.status != "scheduled":
            return refusal(
                "appointment_not_scheduled",
                f"{appointment.appointment_reference} is {appointment.status}; only a live scheduled "
                f"appointment can be corrected.",
                "appointment_reference",
            )
        if not isinstance(reason, str) or not reason.strip():
            return refusal("invalid_reason", "reason must be a non-blank string.", "reason")
        supplied = {
            "meeting_note": meeting_note,
            "confirmation_channel": confirmation_channel,
            "host_reference": host_reference,
            "location_detail": location_detail,
        }
        if all(value is None for value in supplied.values()):
            return refusal(
                "nothing_to_correct",
                "Supply at least one of meeting_note, confirmation_channel, host_reference or "
                "location_detail.",
                "meeting_note",
            )
        for label, value in supplied.items():
            if value is not None and not isinstance(value, str):
                return refusal(f"invalid_{label}", f"{label} must be a string or omitted.", label)
        if confirmation_channel is not None:
            if confirmation_channel not in CONFIRMATION_CHANNELS:
                return refusal(
                    "unknown_confirmation_channel",
                    f"confirmation_channel must be one of {', '.join(CONFIRMATION_CHANNELS)}.",
                    "confirmation_channel",
                )
            if confirmation_channel not in appointment.contactable_channels_at_booking:
                return refusal(
                    "channel_not_contactable",
                    f"Read {appointment.contactability_read_reference} listed "
                    f"{appointment.contactable_channels_at_booking or 'no usable channels'}; "
                    f"{confirmation_channel} is not one of them.",
                    "confirmation_channel",
                )
        new_host = None
        if host_reference is not None:
            new_host = self._host(host_reference)
            if new_host is None:
                return refusal(
                    "unknown_host",
                    f"host_reference must be one of {', '.join(sorted(HOSTS_BY_REFERENCE))}.",
                    "host_reference",
                )
            if host_reference != appointment.host_reference:
                busy = self._host_busy(
                    host_reference,
                    parse_instant(appointment.start_time),
                    parse_instant(appointment.end_time),
                )
                if busy is not None:
                    return refusal(
                        "host_unavailable",
                        f"Host {host_reference} already holds window {busy} overlapping "
                        f"{appointment.start_time}.",
                        "host_reference",
                    )
        if location_detail is not None and not location_detail.strip():
            return refusal(
                "invalid_location_detail",
                "location_detail must be a non-blank string or omitted.",
                "location_detail",
            )

        changed_fields: List[str] = []
        prior_values: Dict[str, Optional[str]] = {}
        new_values: Dict[str, Optional[str]] = {}
        if meeting_note is not None and meeting_note != appointment.meeting_note:
            changed_fields.append("meeting_note")
            prior_values["meeting_note"] = appointment.meeting_note
            new_values["meeting_note"] = meeting_note
            appointment.meeting_note = meeting_note
        if confirmation_channel is not None and confirmation_channel != appointment.confirmation_channel:
            changed_fields.append("confirmation_channel")
            prior_values["confirmation_channel"] = appointment.confirmation_channel
            new_values["confirmation_channel"] = confirmation_channel
            appointment.confirmation_channel = confirmation_channel
        if host_reference is not None and host_reference != appointment.host_reference:
            changed_fields.append("host_reference")
            prior_values["host_reference"] = appointment.host_reference
            new_values["host_reference"] = host_reference
            appointment.host_reference = host_reference
            appointment.host_name = (new_host or {}).get("host_name", "")
            appointment.host_email = (new_host or {}).get("host_email", "")
        if location_detail is not None and location_detail.strip() != appointment.location.location:
            changed_fields.append("location_detail")
            prior_values["location_detail"] = appointment.location.location
            new_values["location_detail"] = location_detail.strip()
            appointment.location = AppointmentLocation(
                type=appointment.location.type, location=location_detail.strip()
            )
        if not changed_fields:
            return refusal(
                "nothing_to_correct",
                "The supplied values already match the appointment; no correction was recorded.",
                "reason",
            )

        now_utc = self._now_utc()
        appointment.correction_history.append(
            CorrectionEntry(
                corrected_at=now_utc,
                reason=reason.strip(),
                changed_fields=changed_fields,
                prior_values=prior_values,
                new_values=new_values,
            )
        )
        appointment.updated_at = now_utc
        window = self.config.availability_windows.get(appointment.window_reference)
        if window is not None:
            if "host_reference" in changed_fields:
                window.host_reference = appointment.host_reference
                window.host_name = appointment.host_name
                window.host_email = appointment.host_email
            if "location_detail" in changed_fields:
                window.location_detail = appointment.location.location
        self._append_event(
            "appointment",
            appointment.appointment_reference,
            "appointment_corrected",
            note=reason.strip(),
            changed_fields=changed_fields,
        )
        return self._appointment_payload(appointment)

    # ==================================================================
    # readback / handoff
    # ==================================================================

    @tool
    def get_appointment(self, appointment_reference: str) -> dict:
        """Read one appointment in full, with the standing summary a deal would cite.

        Pure read. Cancelled and superseded appointments stay readable forever.

        Args:
            appointment_reference: Appointment to read, e.g. appt_0000000001.

        Returns:
            The complete appointment record (type, opportunity/contact binding, local and UTC times,
            location, frozen confirmation basis, cancellation, reschedule links, attendance history,
            corrections) plus standing.citable_as_attended_demo and not_citable_reason.
        """
        appointment = (
            self.config.appointments.get(appointment_reference)
            if isinstance(appointment_reference, str)
            else None
        )
        if appointment is None:
            return refusal(
                "appointment_not_found",
                f"No appointment with reference {appointment_reference!r}.",
                "appointment_reference",
            )
        payload = self._appointment_payload(appointment)
        payload["standing"] = self._standing(appointment)
        return payload

    @tool
    def list_appointments(
        self,
        opportunity_reference: Optional[str] = None,
        contact_reference: Optional[str] = None,
        status: Optional[str] = None,
        attendance_code: Optional[str] = None,
        appointment_type_reference: Optional[str] = None,
        host_reference: Optional[str] = None,
        local_date_from: Optional[str] = None,
        local_date_to: Optional[str] = None,
    ) -> dict:
        """List the demo queue and handover listing in any status, newest start first.

        Pure read; the local date range compares inclusively against each appointment's local start date.

        Args:
            opportunity_reference: Restrict to demos booked against one AccountBook opportunity.
            contact_reference: Restrict to demos for one contact.
            status: Restrict to scheduled, rescheduled or cancelled.
            attendance_code: Restrict to attended, no_show or not_held.
            appointment_type_reference: Restrict to one appointment type.
            host_reference: Restrict to one host from the host catalog.
            local_date_from: Earliest Spokane local start date (YYYY-MM-DD) to include.
            local_date_to: Latest Spokane local start date (YYYY-MM-DD) to include.

        Returns:
            collection of compact rows (appointment_reference, binding, starts_at_local, status,
            attendance_code, citable_as_attended_demo, reschedule links) plus pagination.count.
        """
        if status is not None and status not in APPOINTMENT_STATUSES:
            return refusal(
                "unknown_appointment_status",
                f"status must be one of {', '.join(APPOINTMENT_STATUSES)}.",
                "status",
            )
        if attendance_code is not None and attendance_code not in ATTENDANCE_CODES:
            return refusal(
                "unknown_attendance_code",
                f"attendance_code must be one of {', '.join(ATTENDANCE_CODES)}.",
                "attendance_code",
            )
        try:
            date_from = parse_local_date(local_date_from) if local_date_from is not None else None
            date_to = parse_local_date(local_date_to) if local_date_to is not None else None
        except ValueError as exc:
            return refusal("invalid_date", str(exc), "local_date_from")

        rows = []
        for appointment in self.config.appointments.values():
            if opportunity_reference is not None and appointment.opportunity_reference != opportunity_reference:
                continue
            if contact_reference is not None and appointment.contact_reference != contact_reference:
                continue
            if status is not None and appointment.status != status:
                continue
            if attendance_code is not None and appointment.attendance_code != attendance_code:
                continue
            if (
                appointment_type_reference is not None
                and appointment.appointment_type_reference != appointment_type_reference
            ):
                continue
            if host_reference is not None and appointment.host_reference != host_reference:
                continue
            appointment_date = parse_local_date(appointment.starts_at_local[:10])
            if date_from is not None and appointment_date < date_from:
                continue
            if date_to is not None and appointment_date > date_to:
                continue
            rows.append(appointment)
        rows.sort(
            key=lambda item: (parse_instant(item.start_time), item.appointment_reference), reverse=True
        )
        collection = []
        for appointment in rows:
            standing = self._standing(appointment)
            collection.append(
                {
                    "appointment_reference": appointment.appointment_reference,
                    "appointment_type_reference": appointment.appointment_type_reference,
                    "appointment_type_name": appointment.appointment_type_name,
                    "window_reference": appointment.window_reference,
                    "opportunity_reference": appointment.opportunity_reference,
                    "opportunity_version": appointment.opportunity_version,
                    "contact_reference": appointment.contact_reference,
                    "organization_reference": appointment.organization_reference,
                    "status": appointment.status,
                    "starts_at_local": appointment.starts_at_local,
                    "local_date": appointment.starts_at_local[:10],
                    "duration_minutes": appointment.duration_minutes,
                    "host_reference": appointment.host_reference,
                    "confirmation_channel": appointment.confirmation_channel,
                    "attendance_code": appointment.attendance_code,
                    "citable_as_attended_demo": standing["citable_as_attended_demo"],
                    "not_citable_reason": standing["not_citable_reason"],
                    "supersedes_appointment_reference": appointment.supersedes_appointment_reference,
                    "replaced_by_appointment_reference": appointment.replaced_by_appointment_reference,
                }
            )
        return {"collection": collection, "pagination": {"count": len(collection)}}

    @tool
    def get_appointment_standing(self, appointment_reference: str) -> dict:
        """Answer whether one exact appointment reference is citable as the attended demo a deal rests on.

        Pure read performed by DealDesk before it accepts terms or records a close. An unknown
        reference returns a completed negative read, not a refusal.

        Args:
            appointment_reference: The exact appointment reference the deal will cite.

        Returns:
            citable_as_attended_demo and not_citable_reason (cancelled, rescheduled_superseded,
            no_show, not_held, attendance_not_recorded or unknown_reference) plus the opportunity,
            contact, type, local start time and duration echoed for the deal to bind to.
        """
        appointment = (
            self.config.appointments.get(appointment_reference)
            if isinstance(appointment_reference, str)
            else None
        )
        if appointment is None:
            return {
                "appointment_reference": appointment_reference,
                "citable_as_attended_demo": False,
                "not_citable_reason": "unknown_reference",
                "status": None,
                "attendance_code": None,
                "opportunity_reference": None,
                "opportunity_version": None,
                "contact_reference": None,
                "organization_reference": None,
                "appointment_type_reference": None,
                "appointment_type_name": None,
                "starts_at_local": None,
                "start_time": None,
                "duration_minutes": None,
                "time_zone": self.config.time_zone,
            }
        standing = self._standing(appointment)
        return {
            "appointment_reference": appointment.appointment_reference,
            "citable_as_attended_demo": standing["citable_as_attended_demo"],
            "not_citable_reason": standing["not_citable_reason"],
            "status": appointment.status,
            "attendance_code": appointment.attendance_code,
            "opportunity_reference": appointment.opportunity_reference,
            "opportunity_version": appointment.opportunity_version,
            "contact_reference": appointment.contact_reference,
            "organization_reference": appointment.organization_reference,
            "appointment_type_reference": appointment.appointment_type_reference,
            "appointment_type_name": appointment.appointment_type_name,
            "starts_at_local": appointment.starts_at_local,
            "start_time": appointment.start_time,
            "duration_minutes": appointment.duration_minutes,
            "time_zone": appointment.time_zone,
        }

    @tool
    def list_appointment_events(
        self,
        appointment_reference: Optional[str] = None,
        window_reference: Optional[str] = None,
        appointment_type_reference: Optional[str] = None,
    ) -> dict:
        """Read the append-only trail for one appointment, window or appointment type, oldest first.

        Pure read. Supply exactly one target.

        Args:
            appointment_reference: Read the trail for one appointment.
            window_reference: Read the trail for one availability window.
            appointment_type_reference: Read the trail for one appointment type.

        Returns:
            collection of events (event_reference, entity_kind, entity_reference, event_type,
            occurred_at, occurred_at_local, reason_code, note, changed_fields) plus pagination.count;
            an unknown but well-formed reference yields an empty collection.
        """
        targets = [
            value
            for value in (appointment_reference, window_reference, appointment_type_reference)
            if value is not None
        ]
        if len(targets) != 1:
            return refusal(
                "one_target_required",
                "Supply exactly one of appointment_reference, window_reference or "
                "appointment_type_reference.",
                "appointment_reference",
            )
        target = targets[0]
        if not isinstance(target, str) or not target.strip():
            return refusal(
                "invalid_reference", "The reference must be a non-blank string.", "appointment_reference"
            )
        rows = [row for row in self.config.appointment_events if row.entity_reference == target]
        rows.sort(key=lambda row: (parse_instant(row.occurred_at), row.event_reference))
        return {
            "collection": [self._event_payload(row) for row in rows],
            "pagination": {"count": len(rows)},
        }


TOOL_CLASS = DemoCalendar
