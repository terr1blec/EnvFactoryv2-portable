"""AppointmentDesk - Millbrook Community Advice appointment desk.

Scheduler-owned slot inventory plus the booking, reschedule and cancellation
record.  Bookings are authorised only by an active CaseLink referral snapshot and
use only the current PreferenceBook versions recorded through this desk's intake.
"""

from __future__ import annotations

from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------- #
# Closed catalogues and reference data
# --------------------------------------------------------------------------- #

TIME_ZONE = "Europe/London"
SCHEDULER_ID = "SCHED-01"
DEFAULT_OFFICE = "MILLBROOK_TOWN_CENTRE"

ReferralStatus = Literal["active", "withdrawn", "unresolved"]
AppointmentMode = Literal["telephone", "in_person"]
SlotStatus = Literal["open", "booked", "blocked", "withdrawn"]
AppointmentStatus = Literal["booked", "rescheduled", "cancelled"]
PreferenceKey = Literal[
    "contact_method",
    "accessibility",
    "callback_window",
    "language",
    "message_handling",
]
AccessibilityFeature = Literal[
    "step_free_access",
    "hearing_loop",
    "bsl_interpreter_available",
    "private_room",
    "quiet_room",
]
CancellationReasonCode = Literal[
    "REFERRAL_WITHDRAWN",
    "CALLER_REQUEST",
    "WRONG_REFERENCE",
    "ADVISER_UNAVAILABLE",
    "DUPLICATE_BOOKING",
    "OTHER",
]
SubjectType = Literal["appointment", "slot", "referral", "preference"]
EventType = Literal[
    "slot_opened",
    "slot_blocked",
    "slot_withdrawn",
    "booked",
    "rescheduled_out",
    "rescheduled_in",
    "cancelled",
    "corrected",
    "referral_update_recorded",
    "preference_versions_recorded",
]

REFERRAL_STATUSES = ("active", "withdrawn", "unresolved")
APPOINTMENT_MODES = ("telephone", "in_person")
SLOT_STATUSES = ("open", "booked", "blocked", "withdrawn")
APPOINTMENT_STATUSES = ("booked", "rescheduled", "cancelled")
DURATION_MINUTES = (30, 45, 60)
ACCESSIBILITY_FEATURES = (
    "step_free_access",
    "hearing_loop",
    "bsl_interpreter_available",
    "private_room",
    "quiet_room",
)
PREFERENCE_KEYS = (
    "contact_method",
    "accessibility",
    "callback_window",
    "language",
    "message_handling",
)
GATING_PREFERENCE_KEYS = ("contact_method", "accessibility", "callback_window")
CONTACT_METHODS = ("telephone", "email", "sms", "post")
CANCELLATION_REASON_CODES = (
    "REFERRAL_WITHDRAWN",
    "CALLER_REQUEST",
    "WRONG_REFERENCE",
    "ADVISER_UNAVAILABLE",
    "DUPLICATE_BOOKING",
    "OTHER",
)
ADVICE_LINE_OPENS = dtime(9, 0)
ADVICE_LINE_CLOSES = dtime(17, 0)

ADVISERS = [
    {"adviser_id": "ADV-01", "label": "Generalist adviser 1"},
    {"adviser_id": "ADV-02", "label": "Generalist adviser 2"},
    {"adviser_id": "ADV-03", "label": "Generalist adviser 3"},
    {"adviser_id": "ADV-04", "label": "Specialist housing adviser"},
    {"adviser_id": "ADV-05", "label": "Specialist debt adviser"},
    {"adviser_id": "ADV-06", "label": "Volunteer adviser 1"},
]
ADVISER_IDS = tuple(a["adviser_id"] for a in ADVISERS)

OFFICES = {
    DEFAULT_OFFICE: [
        {
            "room_or_line_code": "ROOM_1",
            "appointment_mode": "in_person",
            "accessibility_features": [
                "step_free_access",
                "hearing_loop",
                "bsl_interpreter_available",
                "private_room",
            ],
        },
        {
            "room_or_line_code": "ROOM_2",
            "appointment_mode": "in_person",
            "accessibility_features": [
                "step_free_access",
                "quiet_room",
                "private_room",
            ],
        },
        {
            "room_or_line_code": "PHONE_LINE_A",
            "appointment_mode": "telephone",
            "accessibility_features": [],
        },
        {
            "room_or_line_code": "PHONE_LINE_B",
            "appointment_mode": "telephone",
            "accessibility_features": [],
        },
    ]
}
RESOURCE_MODES = {
    r["room_or_line_code"]: r["appointment_mode"]
    for resources in OFFICES.values()
    for r in resources
}

# --------------------------------------------------------------------------- #
# Deterministic Europe/London offset arithmetic (IANA rules, no tzdata lookup)
# --------------------------------------------------------------------------- #

_UTC = timezone.utc


def _last_sunday(year: int, month: int) -> date:
    if month == 12:
        nxt = date(year + 1, 1, 1)
    else:
        nxt = date(year, month + 1, 1)
    day = nxt - timedelta(days=1)
    while day.weekday() != 6:
        day -= timedelta(days=1)
    return day


def _london_offset(utc_dt: datetime) -> timedelta:
    utc_dt = utc_dt.astimezone(_UTC)
    year = utc_dt.year
    start = datetime.combine(_last_sunday(year, 3), dtime(1, 0), tzinfo=_UTC)
    end = datetime.combine(_last_sunday(year, 10), dtime(1, 0), tzinfo=_UTC)
    return timedelta(hours=1) if start <= utc_dt < end else timedelta(0)


def _offset_for_local(naive_local: datetime) -> timedelta:
    for off in (timedelta(hours=1), timedelta(0)):
        candidate = (naive_local - off).replace(tzinfo=_UTC)
        if _london_offset(candidate) == off:
            return off
    return timedelta(0)


def _to_utc(naive_local: datetime) -> datetime:
    return (naive_local - _offset_for_local(naive_local)).replace(tzinfo=_UTC)


def _to_local(utc_dt: datetime) -> datetime:
    utc_dt = utc_dt.astimezone(_UTC)
    off = _london_offset(utc_dt)
    return (utc_dt + off).replace(tzinfo=timezone(off))


def _fmt_utc(value: datetime) -> str:
    return value.astimezone(_UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fmt_local(value: datetime) -> str:
    return value.isoformat(timespec="seconds")


def _offset_text(off: timedelta) -> str:
    sign = "+" if off >= timedelta(0) else "-"
    total = int(abs(off).total_seconds()) // 60
    return f"{sign}{total // 60:02d}:{total % 60:02d}"


# --------------------------------------------------------------------------- #
# Parsing helpers
# --------------------------------------------------------------------------- #


def _parse_instant(value: str) -> datetime:
    if not isinstance(value, str) or value.strip() == "":
        raise ValueError("instant must be a non-empty ISO 8601 date-time string")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_UTC)
    return parsed.astimezone(_UTC)


def _parse_local_date(value: str) -> date:
    if not isinstance(value, str) or value.strip() == "":
        raise ValueError("date must be a YYYY-MM-DD string")
    text = value.strip()
    parsed = date.fromisoformat(text)
    if parsed.isoformat() != text:
        raise ValueError("date must be zero-padded YYYY-MM-DD")
    return parsed


def _parse_hhmm(value: str) -> dtime:
    if not isinstance(value, str):
        raise ValueError("time must be an HH:MM string")
    text = value.strip()
    parts = text.split(":")
    if len(parts) != 2 or len(parts[0]) != 2 or len(parts[1]) != 2:
        raise ValueError("time must be zero-padded HH:MM")
    if not parts[0].isdigit() or not parts[1].isdigit():
        raise ValueError("time must be zero-padded HH:MM")
    hour, minute = int(parts[0]), int(parts[1])
    if hour > 23 or minute > 59:
        raise ValueError("time is out of range")
    return dtime(hour, minute)


def _parse_window(value: str):
    if not isinstance(value, str):
        raise ValueError("callback window must be HH:MM-HH:MM")
    parts = value.split("-")
    if len(parts) != 2:
        raise ValueError("callback window must be HH:MM-HH:MM")
    start = _parse_hhmm(parts[0])
    end = _parse_hhmm(parts[1])
    return start, end


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _nonblank(value) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _str_list(value):
    if not isinstance(value, list):
        return None
    out: List[str] = []
    for item in value:
        if not isinstance(item, str):
            return None
        out.append(item)
    return out


def _split_features(value: str) -> List[str]:
    if not isinstance(value, str):
        return []
    return [part.strip() for part in value.split(",") if part.strip() != ""]


def _display_value(key: str, value: str) -> str:
    if key == "contact_method":
        return value.strip().capitalize() if value.strip() else ""
    if key == "callback_window":
        return f"{value} local"
    if key == "accessibility":
        feats = _split_features(value)
        return ", ".join(f.replace("_", " ").capitalize() for f in feats)
    return value


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


# --------------------------------------------------------------------------- #
# State models
# --------------------------------------------------------------------------- #


class ReferralStatusEntry(BaseModel):
    referral_status: ReferralStatus
    status_changed_at: str = Field(description="ISO 8601 instant CaseLink changed the status.")
    recorded_at: str = Field(description="ISO 8601 UTC instant this desk received it.")
    source_reference: str = Field(description="Peer operation or message that delivered it.")


class ReferralSnapshot(BaseModel):
    referral_reference: str = Field(description="Shared CaseLink referral key.")
    person_reference: str = Field(description="CaseLink person reference.")
    household_reference: str = Field(description="CaseLink household reference.")
    referral_status: ReferralStatus = Field(description="active, withdrawn or unresolved.")
    referral_type: str = Field(default="", description="CaseLink referral type, display only.")
    issue_code: str = Field(default="", description="CaseLink issue code, display only.")
    status_changed_at: str = Field(description="Peer instant of the current status.")
    recorded_at: str = Field(description="When this desk received the current status.")
    snapshot_source: str = Field(description="Peer operation that delivered the status.")
    status_history: List[ReferralStatusEntry] = Field(default_factory=list)
    live_appointment_reference: Optional[str] = None


class PreferenceSnapshot(BaseModel):
    row_key: str = Field(description="Internal row key: person|key|version id.")
    person_reference: str = Field(description="CaseLink person reference.")
    preference_key: PreferenceKey = Field(description="Explicit PreferenceBook key.")
    preference_version_id: str = Field(description="PreferenceBook version id.")
    version_number: int = Field(ge=1, description="Monotonic version number per person and key.")
    value: str = Field(description="Raw peer value.")
    value_display: str = Field(default="", description="Human-readable rendering.")
    recorded_at: str = Field(description="Peer instant the version was recorded.")
    received_at: str = Field(description="When this desk received the version.")
    superseded_by_version_id: Optional[str] = Field(
        default=None, description="Replacing version id, RETRACTED, or null while current."
    )


class AppointmentSlot(BaseModel):
    slot_id: str = Field(description="SLOT-YYYYMMDD-HHMM-NN.")
    starts_at_local: str = Field(description="Local start with Europe/London offset.")
    starts_at_utc: str = Field(description="Same instant in UTC.")
    duration_minutes: int = Field(description="30, 45 or 60.")
    ends_at_local: str = Field(description="Derived local end.")
    ends_at_utc: str = Field(description="Derived UTC end.")
    appointment_mode: AppointmentMode = Field(description="telephone or in_person.")
    office_code: str = Field(description="Venue code.")
    room_or_line_code: str = Field(description="Concrete room or phone line.")
    adviser_id: str = Field(description="Staff resource holding the slot.")
    accessibility_features: List[AccessibilityFeature] = Field(default_factory=list)
    slot_status: SlotStatus = Field(default="open")
    source_note: str = Field(default="")
    created_at: str = Field(description="When the slot was published.")
    withdrawn_at: Optional[str] = None
    withdrawal_reason: Optional[str] = None
    block_reason: Optional[str] = None
    current_appointment_reference: Optional[str] = None


class PreferenceBasisItem(BaseModel):
    preference_key: str = Field(description="Preference key cited.")
    preference_version_id: str = Field(description="Version id relied on.")
    version_number: int = Field(description="Version number relied on.")
    value: str = Field(description="Value relied on.")


class CorrectionEntry(BaseModel):
    corrected_at: str = Field(description="When the correction was applied.")
    reason: str = Field(description="Why the correction was needed.")
    changed_fields: List[str] = Field(default_factory=list)
    prior_values: Dict[str, Optional[str]] = Field(default_factory=dict)
    new_values: Dict[str, Optional[str]] = Field(default_factory=dict)


class Appointment(BaseModel):
    appointment_reference: str = Field(description="APT-YYYY-NNNNNN.")
    sequence: int = Field(default=0, description="Revision counter, 0 on first booking.")
    referral_reference: str = Field(description="CaseLink referral cited.")
    person_reference: str = Field(description="CaseLink person reference.")
    household_reference: str = Field(description="CaseLink household reference.")
    referral_status_at_booking: ReferralStatus = Field(default="active")
    slot_id: str = Field(description="Slot occupied.")
    appointment_mode: AppointmentMode = Field(description="Mode copied from the slot.")
    starts_at_local: str = Field(description="Local start with offset.")
    starts_at_utc: str = Field(description="Start instant in UTC.")
    ends_at_local: str = Field(description="Derived local end.")
    duration_minutes: int = Field(description="Slot duration in minutes.")
    time_zone: str = Field(default=TIME_ZONE)
    office_code: str = Field(description="Venue code copied from the slot.")
    room_or_line_code: str = Field(description="Room or line copied from the slot.")
    adviser_id: str = Field(description="Adviser holding the slot.")
    status: AppointmentStatus = Field(default="booked")
    preference_basis: List[PreferenceBasisItem] = Field(default_factory=list)
    basis_read_at: str = Field(description="When the basis was read.")
    contact_channel_used: Optional[str] = None
    callback_window_applied: Optional[str] = None
    accessibility_required: Optional[str] = None
    requires_scheduler_action: bool = Field(default=False)
    action_required_reason: Optional[str] = None
    booking_note: Optional[str] = None
    booked_by: str = Field(default=SCHEDULER_ID)
    booked_at: str = Field(description="When the booking was made.")
    replaces_appointment_reference: Optional[str] = None
    replaced_by_appointment_reference: Optional[str] = None
    cancelled_at: Optional[str] = None
    cancelled_by: Optional[str] = None
    cancellation_reason_code: Optional[CancellationReasonCode] = None
    cancellation_note: Optional[str] = None
    corrections: List[CorrectionEntry] = Field(default_factory=list)
    correction_count: int = Field(default=0)
    corrected_at: Optional[str] = None


class AppointmentEvent(BaseModel):
    event_id: str = Field(description="EVT-YYYY-NNNNNN.")
    subject_type: SubjectType = Field(description="appointment, slot, referral or preference.")
    subject_reference: str = Field(description="Reference the event concerns.")
    event_type: EventType = Field(description="Transition recorded.")
    occurred_at: str = Field(description="When the transition happened.")
    actor_id: str = Field(description="Scheduler identity or peer source.")
    reason_code: Optional[str] = None
    note: Optional[str] = None
    changed_fields: List[str] = Field(default_factory=list)
    prior_values: Dict[str, Optional[str]] = Field(default_factory=dict)
    new_values: Dict[str, Optional[str]] = Field(default_factory=dict)


# --------------------------------------------------------------------------- #
# Opening world
# --------------------------------------------------------------------------- #


def _seed_referrals() -> Dict[str, ReferralSnapshot]:
    rows = [
        ReferralSnapshot(
            referral_reference="RF-2026-0439",
            person_reference="PR-2026-0155",
            household_reference="HH-2026-0059",
            referral_status="unresolved",
            referral_type="benefits",
            issue_code="BENEFIT_APPEAL",
            status_changed_at="2026-07-20T10:05:00Z",
            recorded_at="2026-07-20T10:15:00Z",
            snapshot_source="caselink.referral.status_changed",
            status_history=[
                ReferralStatusEntry(
                    referral_status="unresolved",
                    status_changed_at="2026-07-20T10:05:00Z",
                    recorded_at="2026-07-20T10:15:00Z",
                    source_reference="caselink.referral.status_changed",
                )
            ],
        ),
        ReferralSnapshot(
            referral_reference="RF-2026-0448",
            person_reference="PR-2026-0171",
            household_reference="HH-2026-0065",
            referral_status="withdrawn",
            referral_type="housing",
            issue_code="HOUSING_EVICTION",
            status_changed_at="2026-07-20T11:20:00Z",
            recorded_at="2026-07-20T11:30:00Z",
            snapshot_source="caselink.referral.status_changed",
            status_history=[
                ReferralStatusEntry(
                    referral_status="active",
                    status_changed_at="2026-07-20T09:05:00Z",
                    recorded_at="2026-07-20T09:10:00Z",
                    source_reference="caselink.referral.status_changed",
                ),
                ReferralStatusEntry(
                    referral_status="withdrawn",
                    status_changed_at="2026-07-20T11:20:00Z",
                    recorded_at="2026-07-20T11:30:00Z",
                    source_reference="caselink.referral.status_changed",
                ),
            ],
        ),
        ReferralSnapshot(
            referral_reference="RF-2026-0451",
            person_reference="PR-2026-0184",
            household_reference="HH-2026-0072",
            referral_status="active",
            referral_type="housing",
            issue_code="HOUSING_REPAIR",
            status_changed_at="2026-07-20T09:12:00Z",
            recorded_at="2026-07-20T13:40:00Z",
            snapshot_source="caselink.referral.status_changed",
            status_history=[
                ReferralStatusEntry(
                    referral_status="active",
                    status_changed_at="2026-07-20T09:12:00Z",
                    recorded_at="2026-07-20T13:40:00Z",
                    source_reference="caselink.referral.status_changed",
                )
            ],
        ),
        ReferralSnapshot(
            referral_reference="RF-2026-0455",
            person_reference="PR-2026-0190",
            household_reference="HH-2026-0078",
            referral_status="active",
            referral_type="debt",
            issue_code="DEBT_ADVICE",
            status_changed_at="2026-07-20T09:40:00Z",
            recorded_at="2026-07-20T13:42:00Z",
            snapshot_source="caselink.referral.status_changed",
            status_history=[
                ReferralStatusEntry(
                    referral_status="active",
                    status_changed_at="2026-07-20T09:40:00Z",
                    recorded_at="2026-07-20T13:42:00Z",
                    source_reference="caselink.referral.status_changed",
                )
            ],
        ),
    ]
    return {row.referral_reference: row for row in rows}


def _seed_preferences() -> Dict[str, PreferenceSnapshot]:
    raw = [
        ("PR-2026-0184", "contact_method", "PV-2026-0912", 3, "telephone",
         "2026-07-20T10:05:00Z", "2026-07-20T13:45:00Z"),
        ("PR-2026-0184", "accessibility", "PV-2026-0913", 1,
         "", "2026-07-20T10:05:00Z", "2026-07-20T13:45:00Z"),
        ("PR-2026-0184", "callback_window", "PV-2026-0915", 2, "13:00-16:00",
         "2026-07-20T10:05:00Z", "2026-07-20T13:45:00Z"),
        ("PR-2026-0184", "language", "PV-2026-0916", 1, "English",
         "2026-07-20T10:05:00Z", "2026-07-20T13:45:00Z"),
        ("PR-2026-0190", "contact_method", "PV-2026-0931", 1, "telephone",
         "2026-07-20T10:20:00Z", "2026-07-20T13:50:00Z"),
        ("PR-2026-0190", "accessibility", "PV-2026-0932", 1, "step_free_access",
         "2026-07-20T10:20:00Z", "2026-07-20T13:50:00Z"),
        ("PR-2026-0190", "callback_window", "PV-2026-0933", 1, "10:00-17:00",
         "2026-07-20T10:20:00Z", "2026-07-20T13:50:00Z"),
        ("PR-2026-0190", "language", "PV-2026-0934", 1, "Polish",
         "2026-07-20T10:20:00Z", "2026-07-20T13:50:00Z"),
        ("PR-2026-0190", "message_handling", "PV-2026-0935", 1, "Voicemail acceptable",
         "2026-07-20T10:20:00Z", "2026-07-20T13:50:00Z"),
    ]
    out: Dict[str, PreferenceSnapshot] = {}
    for person, key, version_id, number, value, recorded, received in raw:
        row = PreferenceSnapshot(
            row_key=f"{person}|{key}|{version_id}",
            person_reference=person,
            preference_key=key,
            preference_version_id=version_id,
            version_number=number,
            value=value,
            value_display=_display_value(key, value),
            recorded_at=recorded,
            received_at=received,
        )
        out[row.row_key] = row
    return out


def _seed_slots() -> Dict[str, AppointmentSlot]:
    raw = [
        # slot_id, naive local start, duration, mode, resource, adviser, features, note, created_at
        ("SLOT-20260720-1530-01", "2026-07-20T15:30:00", 30, "telephone", "PHONE_LINE_A",
         "ADV-02", [], "Afternoon line cover", "2026-07-20T13:30:00Z"),
        ("SLOT-20260720-1600-01", "2026-07-20T16:00:00", 30, "in_person", "ROOM_1",
         "ADV-03", ["step_free_access", "hearing_loop", "private_room"],
         "Afternoon room cover", "2026-07-20T13:30:00Z"),
        ("SLOT-20260720-1600-02", "2026-07-20T16:00:00", 45, "telephone", "PHONE_LINE_B",
         "ADV-05", [], "Second afternoon line", "2026-07-20T13:30:00Z"),
        ("SLOT-20260720-1630-01", "2026-07-20T16:30:00", 30, "telephone", "PHONE_LINE_A",
         "ADV-02", [], "Late afternoon line", "2026-07-20T13:30:00Z"),
        ("SLOT-20260721-1000-01", "2026-07-21T10:00:00", 30, "telephone", "PHONE_LINE_A",
         "ADV-01", [], "Tuesday morning line", "2026-07-20T13:35:00Z"),
        ("SLOT-20260721-1400-01", "2026-07-21T14:00:00", 60, "in_person", "ROOM_2",
         "ADV-04", ["step_free_access", "quiet_room", "private_room"],
         "Tuesday afternoon room", "2026-07-20T13:35:00Z"),
        ("SLOT-20260722-1030-01", "2026-07-22T10:30:00", 45, "telephone", "PHONE_LINE_B",
         "ADV-06", [], "Wednesday morning line", "2026-07-20T13:35:00Z"),
        ("SLOT-20260722-1500-01", "2026-07-22T15:00:00", 45, "in_person", "ROOM_1",
         "ADV-02",
         ["step_free_access", "hearing_loop", "bsl_interpreter_available", "private_room"],
         "Wednesday accessible room", "2026-07-20T13:35:00Z"),
    ]
    out: Dict[str, AppointmentSlot] = {}
    for slot_id, naive, duration, mode, resource, adviser, features, note, created in raw:
        start_utc = _to_utc(datetime.fromisoformat(naive))
        start_local = _to_local(start_utc)
        end_utc = start_utc + timedelta(minutes=duration)
        end_local = start_local + timedelta(minutes=duration)
        slot = AppointmentSlot(
            slot_id=slot_id,
            starts_at_local=_fmt_local(start_local),
            starts_at_utc=_fmt_utc(start_utc),
            duration_minutes=duration,
            ends_at_local=_fmt_local(end_local),
            ends_at_utc=_fmt_utc(end_utc),
            appointment_mode=mode,
            office_code=DEFAULT_OFFICE,
            room_or_line_code=resource,
            adviser_id=adviser,
            accessibility_features=features,
            slot_status="open",
            source_note=note,
            created_at=created,
        )
        out[slot.slot_id] = slot
    return out


class MainModel(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00")
    scheduler_id: str = Field(default=SCHEDULER_ID)
    appointment_seq: int = Field(default=0)
    event_seq: int = Field(default=0)
    referrals: Dict[str, ReferralSnapshot] = Field(default_factory=_seed_referrals)
    preferences: Dict[str, PreferenceSnapshot] = Field(default_factory=_seed_preferences)
    slots: Dict[str, AppointmentSlot] = Field(default_factory=_seed_slots)
    appointments: Dict[str, Appointment] = Field(default_factory=dict)
    events: Dict[str, AppointmentEvent] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    ReferralStatusEntry,
    ReferralSnapshot,
    PreferenceSnapshot,
    AppointmentSlot,
    PreferenceBasisItem,
    CorrectionEntry,
    Appointment,
    AppointmentEvent,
    MainModel,
]

# --------------------------------------------------------------------------- #
# Authoring policy
# --------------------------------------------------------------------------- #

AUTHORING_POLICY = {
    "seed": [
        "/referrals",
        "/preferences",
        "/slots",
        "/appointments",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/scheduler_id",
        "/appointment_seq",
        "/event_seq",
        "/events",
        "/referrals/*/status_history",
        "/referrals/*/live_appointment_reference",
    ],
    "collections": {
        "/referrals": {"key": "referral_reference"},
        "/preferences": {"key": "row_key"},
        "/slots": {"key": "slot_id"},
        "/appointments": {
            "key": "appointment_reference",
            "counter": "/appointment_seq",
            "counter_prefix": "APT-2026-",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored fixtures (host owns permissions/clock)."""
    referrals = after.get("referrals") or {}
    preferences = after.get("preferences") or {}
    slots = after.get("slots") or {}
    appointments = after.get("appointments") or {}

    for ref, row in referrals.items():
        if row.get("referral_reference") != ref:
            raise ValueError(
                f"referral {ref}: referral_reference must equal its key, got "
                f"{row.get('referral_reference')!r}"
            )
        if not _nonblank(row.get("person_reference")) or not _nonblank(
            row.get("household_reference")
        ):
            raise ValueError(
                f"referral {ref}: person_reference and household_reference must be non-empty "
                f"CaseLink references, got {row.get('person_reference')!r} / "
                f"{row.get('household_reference')!r}"
            )
        old = (before.get("referrals") or {}).get(ref)
        if old is not None and old.get("person_reference") != row.get("person_reference"):
            raise ValueError(
                f"referral {ref}: person_reference is immutable; keep "
                f"{old.get('person_reference')!r} instead of {row.get('person_reference')!r}"
            )

    grouped: Dict[tuple, List[dict]] = {}
    for key, row in preferences.items():
        if row.get("row_key") != key:
            raise ValueError(
                f"preference row {key}: row_key must equal its key, got {row.get('row_key')!r}"
            )
        grouped.setdefault(
            (row.get("person_reference"), row.get("preference_key")), []
        ).append(row)

    for (person, pref_key), rows in grouped.items():
        numbers = [r.get("version_number") for r in rows]
        if len(set(numbers)) != len(numbers):
            raise ValueError(
                f"preference {person}/{pref_key}: version_number values must be unique, got {numbers}"
            )
        current = [r for r in rows if r.get("superseded_by_version_id") is None]
        if len(current) > 1:
            raise ValueError(
                f"preference {person}/{pref_key}: at most one current version allowed, "
                f"found {[r.get('preference_version_id') for r in current]}"
            )
        ids = {r.get("preference_version_id") for r in rows}
        for r in rows:
            sup = r.get("superseded_by_version_id")
            if sup and sup != "RETRACTED" and sup not in ids:
                raise ValueError(
                    f"preference {person}/{pref_key}: superseded_by_version_id {sup!r} must name "
                    f"another recorded version of the same key, e.g. one of {sorted(ids)}"
                )

    live_by_referral: Dict[str, str] = {}
    for ref, row in appointments.items():
        if row.get("appointment_reference") != ref:
            raise ValueError(
                f"appointment {ref}: appointment_reference must equal its key, got "
                f"{row.get('appointment_reference')!r}"
            )
        slot = slots.get(row.get("slot_id"))
        if slot is None:
            raise ValueError(
                f"appointment {ref}: slot_id {row.get('slot_id')!r} is not in slot inventory; "
                f"use an existing slot id such as {sorted(slots)[:1]}"
            )
        if row.get("status") == "booked":
            if (
                slot.get("slot_status") != "booked"
                or slot.get("current_appointment_reference") != ref
            ):
                raise ValueError(
                    f"appointment {ref}: live booking requires slot {row.get('slot_id')} to be "
                    f"booked and to point back at {ref}"
                )
            if row.get("referral_reference") in live_by_referral:
                raise ValueError(
                    f"appointment {ref}: referral {row.get('referral_reference')} already holds "
                    f"live booking {live_by_referral[row.get('referral_reference')]}; only one live "
                    f"booking per referral is allowed"
                )
            live_by_referral[row.get("referral_reference")] = ref
        old = (before.get("appointments") or {}).get(ref)
        if old is not None and old.get("status") != "booked":
            frozen = (
                "status",
                "slot_id",
                "referral_reference",
                "starts_at_utc",
                "duration_minutes",
                "preference_basis",
            )
            changed = [f for f in frozen if old.get(f) != row.get(f)]
            if changed:
                raise ValueError(
                    f"appointment {ref}: {old.get('status')} appointments are terminal; cannot "
                    f"change {changed}"
                )

    for slot_id, slot in slots.items():
        holder = slot.get("current_appointment_reference")
        if holder:
            booking = appointments.get(holder)
            if (
                booking is None
                or booking.get("status") != "booked"
                or booking.get("slot_id") != slot_id
            ):
                raise ValueError(
                    f"slot {slot_id}: current_appointment_reference {holder!r} must name a booked "
                    f"appointment occupying this slot"
                )

    for ref, row in referrals.items():
        expected = live_by_referral.get(ref)
        stored = row.get("live_appointment_reference") or None
        if stored is not None and stored != expected:
            raise ValueError(
                f"referral {ref}: live_appointment_reference must be {expected!r} to match its "
                f"live booking, got {stored!r}"
            )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #


class AppointmentDesk:
    """Millbrook Community Advice appointment desk."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- clock ------------------------------------------------------------- #
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _now_iso(self) -> str:
        return _fmt_utc(self._now())

    def _current_local_date(self) -> date:
        return _to_local(self._now()).date()

    # -- lookups ----------------------------------------------------------- #
    def _live_appointment(self, referral_reference: str) -> Optional[str]:
        for ref in sorted(self.config.appointments):
            appt = self.config.appointments[ref]
            if (
                appt.referral_reference == referral_reference
                and appt.status == "booked"
            ):
                return appt.appointment_reference
        return None

    def _current_rows(self, person_reference: str) -> Dict[str, PreferenceSnapshot]:
        rows: Dict[str, PreferenceSnapshot] = {}
        for row in self.config.preferences.values():
            if (
                row.person_reference == person_reference
                and row.superseded_by_version_id is None
            ):
                rows[row.preference_key] = row
        return rows

    def _max_version(self, person_reference: str, preference_key: str) -> int:
        best = 0
        for row in self.config.preferences.values():
            if (
                row.person_reference == person_reference
                and row.preference_key == preference_key
            ):
                best = max(best, row.version_number)
        return best

    # -- identifiers ------------------------------------------------------- #
    def _next_appointment_reference(self) -> str:
        seq = self.config.appointment_seq
        year = self._now().year
        while True:
            seq += 1
            candidate = f"APT-{year}-{seq:06d}"
            if candidate not in self.config.appointments:
                break
        self.config.appointment_seq = seq
        return candidate

    def _next_event_id(self) -> str:
        seq = self.config.event_seq
        year = self._now().year
        while True:
            seq += 1
            candidate = f"EVT-{year}-{seq:06d}"
            if candidate not in self.config.events:
                break
        self.config.event_seq = seq
        return candidate

    def _add_event(
        self,
        subject_type: str,
        subject_reference: str,
        event_type: str,
        actor_id: str,
        reason_code: Optional[str] = None,
        note: Optional[str] = None,
        changed_fields: Optional[List[str]] = None,
        prior_values: Optional[Dict[str, Optional[str]]] = None,
        new_values: Optional[Dict[str, Optional[str]]] = None,
    ) -> AppointmentEvent:
        event = AppointmentEvent(
            event_id=self._next_event_id(),
            subject_type=subject_type,
            subject_reference=subject_reference,
            event_type=event_type,
            occurred_at=self._now_iso(),
            actor_id=actor_id,
            reason_code=reason_code,
            note=note,
            changed_fields=list(changed_fields or []),
            prior_values=dict(prior_values or {}),
            new_values=dict(new_values or {}),
        )
        self.config.events[event.event_id] = event
        return event

    # -- serializers ------------------------------------------------------- #
    def _referral_dict(self, ref: ReferralSnapshot) -> dict:
        data = ref.model_dump()
        data["live_appointment_reference"] = self._live_appointment(ref.referral_reference)
        return data

    @staticmethod
    def _slot_dict(slot: AppointmentSlot) -> dict:
        return slot.model_dump()

    def _appointment_dict(self, appt: Appointment) -> dict:
        return appt.model_dump()

    def _preference_dict(self, row: PreferenceSnapshot) -> dict:
        return {
            "preference_key": row.preference_key,
            "preference_version_id": row.preference_version_id,
            "version_number": row.version_number,
            "value": row.value,
            "value_display": row.value_display,
            "recorded_at": row.recorded_at,
            "received_at": row.received_at,
        }

    @staticmethod
    def _ordered_current(rows: Dict[str, PreferenceSnapshot]) -> List[dict]:
        out: List[dict] = []
        for key in PREFERENCE_KEYS:
            row = rows.get(key)
            if row is not None:
                out.append(
                    {
                        "preference_key": row.preference_key,
                        "preference_version_id": row.preference_version_id,
                        "version_number": row.version_number,
                        "value": row.value,
                        "value_display": row.value_display,
                        "recorded_at": row.recorded_at,
                        "received_at": row.received_at,
                    }
                )
        return out

    # -- booking basis ----------------------------------------------------- #
    def _basis_for(self, person_reference: str):
        rows = self._current_rows(person_reference)
        basis = [
            PreferenceBasisItem(
                preference_key=key,
                preference_version_id=rows[key].preference_version_id,
                version_number=rows[key].version_number,
                value=rows[key].value,
            )
            for key in GATING_PREFERENCE_KEYS
            if key in rows
        ]
        return rows, basis

    @staticmethod
    def _basis_error(rows: Dict[str, PreferenceSnapshot], slot: AppointmentSlot, person: str):
        contact = rows.get("contact_method")
        if contact is None:
            return _err(
                "missing_contact_method",
                f"No current contact_method version is recorded for {person}; record the "
                f"PreferenceBook current versions before booking.",
                "referral_reference",
            )
        accessibility = rows.get("accessibility")
        required = _split_features(accessibility.value) if accessibility is not None else []
        missing = [f for f in required if f not in slot.accessibility_features]
        if missing:
            return _err(
                "accessibility_not_available",
                f"Slot {slot.slot_id} does not provide {', '.join(missing)} required by the "
                f"current accessibility version for {person}; search again for a slot carrying "
                f"every required feature.",
                "slot_id",
            )
        if slot.appointment_mode == "telephone":
            window = rows.get("callback_window")
            if window is None:
                return _err(
                    "missing_callback_window",
                    f"No current callback_window version is recorded for {person}; a telephone "
                    f"appointment needs a current callback window.",
                    "slot_id",
                )
            try:
                start, end = _parse_window(window.value)
            except ValueError:
                return _err(
                    "missing_callback_window",
                    f"The recorded callback_window {window.value!r} for {person} is not usable.",
                    "slot_id",
                )
            slot_local = datetime.fromisoformat(slot.starts_at_local).time()
            if not (start <= slot_local < end):
                return _err(
                    "outside_callback_window",
                    f"Slot {slot.slot_id} starts {slot_local.strftime('%H:%M')} local, outside the "
                    f"current callback window {window.value} for {person}.",
                    "slot_id",
                )
        return None

    # -- slot helpers ------------------------------------------------------ #
    def _overlaps(
        self,
        adviser_id: str,
        resource: str,
        start_utc: datetime,
        end_utc: datetime,
        pending: List[tuple],
        ignore_slot_id: Optional[str] = None,
    ) -> Optional[str]:
        for slot in self.config.slots.values():
            if slot.slot_status == "withdrawn":
                continue
            if ignore_slot_id is not None and slot.slot_id == ignore_slot_id:
                continue
            if slot.adviser_id != adviser_id and slot.room_or_line_code != resource:
                continue
            other_start = _parse_instant(slot.starts_at_utc)
            other_end = _parse_instant(slot.ends_at_utc)
            if start_utc < other_end and other_start < end_utc:
                return slot.slot_id
        for p_adviser, p_resource, p_start, p_end, p_id in pending:
            if p_adviser != adviser_id and p_resource != resource:
                continue
            if start_utc < p_end and p_start < end_utc:
                return p_id
        return None

    def _next_slot_id(self, local_start: datetime) -> str:
        prefix = f"SLOT-{local_start.strftime('%Y%m%d-%H%M')}-"
        used = 0
        for slot_id in self.config.slots:
            if slot_id.startswith(prefix):
                used += 1
        counter = used + 1
        while f"{prefix}{counter:02d}" in self.config.slots:
            counter += 1
        return f"{prefix}{counter:02d}"

    # -- pagination -------------------------------------------------------- #
    @staticmethod
    def _page(items: List[dict], page, page_size):
        if not _is_int(page) or page < 1:
            return _err("invalid_page", "page must be an integer of at least 1.", "page")
        if not _is_int(page_size) or page_size < 1 or page_size > 100:
            return _err(
                "invalid_page_size",
                "page_size must be an integer between 1 and 100.",
                "page_size",
            )
        start = (page - 1) * page_size
        return items[start:start + page_size], len(items), page, page_size

    # ------------------------------------------------------------------ #
    # Reference and discovery reads
    # ------------------------------------------------------------------ #
    @tool
    def get_reference_data(self) -> dict:
        """Read the desk identity, clock, opening hours and every closed catalog.

        Call this before publishing capacity or booking so mode, duration, feature,
        resource, adviser, reason and status codes are never guessed.

        Returns:
            dict: scheduler identity and role, current_time, time_zone with the offset in
            force now, advice-line hours, and the closed catalogs for modes, durations,
            accessibility features, offices and their room or line resources, advisers,
            cancellation reason codes, referral, slot and appointment statuses and the
            preference keys used at booking.
        """
        now = self._now()
        return {
            "scheduler_id": self.config.scheduler_id,
            "role": "appointment_scheduler",
            "current_time": self._now_iso(),
            "current_local_time": _fmt_local(_to_local(now)),
            "time_zone": TIME_ZONE,
            "utc_offset_now": _offset_text(_london_offset(now)),
            "advice_line_hours_local": {
                "opens": ADVICE_LINE_OPENS.strftime("%H:%M"),
                "closes": ADVICE_LINE_CLOSES.strftime("%H:%M"),
            },
            "appointment_modes": list(APPOINTMENT_MODES),
            "duration_minutes": list(DURATION_MINUTES),
            "accessibility_features": list(ACCESSIBILITY_FEATURES),
            "offices": [
                {"office_code": code, "room_or_line_codes": resources}
                for code, resources in OFFICES.items()
            ],
            "advisers": list(ADVISERS),
            "cancellation_reason_codes": list(CANCELLATION_REASON_CODES),
            "referral_statuses": list(REFERRAL_STATUSES),
            "slot_statuses": list(SLOT_STATUSES),
            "appointment_statuses": list(APPOINTMENT_STATUSES),
            "preference_keys_used_at_booking": list(GATING_PREFERENCE_KEYS),
        }

    @tool
    def list_referrals(
        self,
        referral_reference: Optional[str] = None,
        person_reference: Optional[str] = None,
        household_reference: Optional[str] = None,
        referral_status: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Find the CaseLink referral snapshot that authorises a booking.

        Filters are optional and combined with AND. Only a snapshot whose referral_status
        is active authorises booking; the recorded status is peer-owned and changes only
        through apply_referral_update.

        Args:
            referral_reference: CaseLink referral key supplied by the handling adviser,
                e.g. RF-2026-0451.
            person_reference: CaseLink person reference, e.g. PR-2026-0184.
            household_reference: CaseLink household reference, e.g. HH-2026-0072.
            referral_status: One of active, withdrawn or unresolved.
            page: 1-based page number; default 1.
            page_size: Items per page, 1-100; default 20.

        Returns:
            dict: items sorted by referral_reference, each with person and household
            references, status, status_changed_at, recorded_at, snapshot_source and
            live_appointment_reference, plus page, page_size and total.
        """
        for name, value in (
            ("referral_reference", referral_reference),
            ("person_reference", person_reference),
            ("household_reference", household_reference),
        ):
            if value is not None and not isinstance(value, str):
                return _err("invalid_argument", f"{name} must be a string.", name)
        if referral_status is not None:
            if not isinstance(referral_status, str):
                return _err(
                    "invalid_argument", "referral_status must be a string.", "referral_status"
                )
            if referral_status not in REFERRAL_STATUSES:
                return _err(
                    "invalid_referral_status",
                    f"Unknown referral_status {referral_status!r}; expected one of "
                    f"{', '.join(REFERRAL_STATUSES)}.",
                    "referral_status",
                )

        rows = []
        for ref in sorted(self.config.referrals):
            snapshot = self.config.referrals[ref]
            if referral_reference is not None and snapshot.referral_reference != referral_reference:
                continue
            if person_reference is not None and snapshot.person_reference != person_reference:
                continue
            if (
                household_reference is not None
                and snapshot.household_reference != household_reference
            ):
                continue
            if referral_status is not None and snapshot.referral_status != referral_status:
                continue
            data = self._referral_dict(snapshot)
            data.pop("status_history", None)
            rows.append(data)

        paged = self._page(rows, page if page is not None else 1, page_size if page_size is not None else 20)
        if isinstance(paged, dict):
            return paged
        items, total, page_no, size = paged
        return {"items": items, "page": page_no, "page_size": size, "total": total}

    @tool
    def get_referral(self, referral_reference: str) -> dict:
        """Read one referral snapshot in full, including the status history received.

        Args:
            referral_reference: CaseLink referral key, e.g. RF-2026-0451.

        Returns:
            dict: the snapshot with person and household references, current status,
            status_changed_at, recorded_at, snapshot_source, live_appointment_reference and
            status_history in receipt order, or an error with code referral_not_found.
        """
        if not isinstance(referral_reference, str):
            return _err(
                "invalid_argument", "referral_reference must be a string.", "referral_reference"
            )
        snapshot = self.config.referrals.get(referral_reference)
        if snapshot is None:
            return _err(
                "referral_not_found",
                f"No referral snapshot recorded for reference {referral_reference}.",
                "referral_reference",
            )
        return self._referral_dict(snapshot)

    @tool
    def apply_referral_update(
        self,
        referral_reference: str,
        referral_status: str,
        person_reference: str,
        household_reference: str,
        status_changed_at: str,
        source_reference: str,
        referral_type: Optional[str] = None,
        issue_code: Optional[str] = None,
    ) -> dict:
        """Record the referral status and references delivered by CaseLink.

        This is the only route by which a referral becomes bookable or is recorded as
        withdrawn. It creates the snapshot the first time a reference arrives and refreshes
        it thereafter. A blank person_reference or household_reference is refused as
        invalid_reference, a different person_reference for an existing referral is refused
        as person_reference_mismatch, a status_changed_at earlier than the recorded one (or
        an equal instant carrying a different status) is refused as status_out_of_order, and
        a status_changed_at later than the desk clock is refused as
        status_not_effective_yet, so a peer status is never enacted before it happens.
        Recording withdrawn or unresolved flags any live booking so the scheduler must
        cancel it; this desk never cancels or changes status by itself.

        Args:
            referral_reference: CaseLink referral key, e.g. RF-2026-0451.
            referral_status: active, withdrawn or unresolved.
            person_reference: CaseLink person reference the referral points at.
            household_reference: CaseLink household reference the referral points at.
            status_changed_at: ISO 8601 instant when CaseLink changed the status.
            source_reference: Identifier of the peer operation or message that delivered it.
            referral_type: CaseLink referral type for display, e.g. housing.
            issue_code: CaseLink issue code for display, e.g. HOUSING_REPAIR.

        Returns:
            dict: the refreshed referral snapshot and flagged_appointment, which carries the
            appointment_reference, requires_scheduler_action and action_required_reason of a
            live booking invalidated by this status, or null.
        """
        for name, value in (
            ("referral_reference", referral_reference),
            ("referral_status", referral_status),
            ("person_reference", person_reference),
            ("household_reference", household_reference),
            ("status_changed_at", status_changed_at),
            ("source_reference", source_reference),
        ):
            if not isinstance(value, str):
                return _err("invalid_argument", f"{name} must be a string.", name)
        for name, value in (("referral_type", referral_type), ("issue_code", issue_code)):
            if value is not None and not isinstance(value, str):
                return _err("invalid_argument", f"{name} must be a string.", name)
        for name, value in (
            ("person_reference", person_reference),
            ("household_reference", household_reference),
        ):
            if value.strip() == "":
                return _err(
                    "invalid_reference",
                    f"{name} must be a non-empty CaseLink reference such as "
                    f"{'PR-2026-0184' if name == 'person_reference' else 'HH-2026-0072'}; "
                    f"got {value!r}.",
                    name,
                )
        if referral_status not in REFERRAL_STATUSES:
            return _err(
                "invalid_referral_status",
                f"Unknown referral_status {referral_status!r}; expected one of "
                f"{', '.join(REFERRAL_STATUSES)}.",
                "referral_status",
            )
        try:
            changed_at = _parse_instant(status_changed_at)
        except (ValueError, TypeError):
            return _err(
                "invalid_status_changed_at",
                f"status_changed_at {status_changed_at!r} is not an ISO 8601 date-time.",
                "status_changed_at",
            )
        now_instant = self._now()
        if changed_at > now_instant:
            return _err(
                "status_not_effective_yet",
                f"status_changed_at {_fmt_utc(changed_at)} is later than the desk clock "
                f"{_fmt_utc(now_instant)}; a peer status that has not taken effect yet cannot "
                f"be recorded now. Deliver it once the instant has passed.",
                "status_changed_at",
            )

        existing = self.config.referrals.get(referral_reference)
        if existing is not None:
            if existing.person_reference != person_reference:
                return _err(
                    "person_reference_mismatch",
                    f"Referral {referral_reference} is recorded against person "
                    f"{existing.person_reference}; a different person is a different referral "
                    f"reference, so {person_reference!r} cannot be applied.",
                    "person_reference",
                )
            recorded_at_instant = _parse_instant(existing.status_changed_at)
            if changed_at < recorded_at_instant:
                return _err(
                    "status_out_of_order",
                    f"status_changed_at {_fmt_utc(changed_at)} precedes the recorded "
                    f"{_fmt_utc(recorded_at_instant)} for referral {referral_reference}.",
                    "status_changed_at",
                )
            if (
                changed_at == recorded_at_instant
                and existing.referral_status != referral_status
            ):
                return _err(
                    "status_out_of_order",
                    f"status_changed_at {_fmt_utc(changed_at)} is already recorded for referral "
                    f"{referral_reference} with status {existing.referral_status}; a different "
                    f"status needs a later instant.",
                    "status_changed_at",
                )

        now_iso = self._now_iso()
        entry = ReferralStatusEntry(
            referral_status=referral_status,
            status_changed_at=_fmt_utc(changed_at),
            recorded_at=now_iso,
            source_reference=source_reference,
        )
        if existing is None:
            snapshot = ReferralSnapshot(
                referral_reference=referral_reference,
                person_reference=person_reference,
                household_reference=household_reference,
                referral_status=referral_status,
                referral_type=referral_type or "",
                issue_code=issue_code or "",
                status_changed_at=_fmt_utc(changed_at),
                recorded_at=now_iso,
                snapshot_source=source_reference,
                status_history=[entry],
            )
        else:
            snapshot = existing.model_copy(deep=True)
            snapshot.household_reference = household_reference
            snapshot.referral_status = referral_status
            snapshot.status_changed_at = _fmt_utc(changed_at)
            snapshot.recorded_at = now_iso
            snapshot.snapshot_source = source_reference
            if referral_type is not None:
                snapshot.referral_type = referral_type
            if issue_code is not None:
                snapshot.issue_code = issue_code
            snapshot.status_history.append(entry)

        flagged = None
        updated_appointments: Dict[str, Appointment] = {}
        if referral_status in ("withdrawn", "unresolved"):
            reason = (
                f"Referral {referral_reference} recorded as {referral_status} at "
                f"{_fmt_utc(changed_at)}; cancel the booking with a reason code."
            )
            for ref in sorted(self.config.appointments):
                appt = self.config.appointments[ref]
                if (
                    appt.referral_reference == referral_reference
                    and appt.status == "booked"
                ):
                    updated = appt.model_copy(deep=True)
                    updated.requires_scheduler_action = True
                    updated.action_required_reason = reason
                    updated_appointments[ref] = updated
                    if flagged is None:
                        flagged = {
                            "appointment_reference": updated.appointment_reference,
                            "requires_scheduler_action": True,
                            "action_required_reason": reason,
                        }

        prior = {
            "referral_status": existing.referral_status if existing else None,
            "household_reference": existing.household_reference if existing else None,
        }
        self.config.referrals[referral_reference] = snapshot
        for ref, updated in updated_appointments.items():
            self.config.appointments[ref] = updated
        self._add_event(
            "referral",
            referral_reference,
            "referral_update_recorded",
            source_reference,
            note=source_reference,
            changed_fields=["referral_status", "status_changed_at", "recorded_at"],
            prior_values=prior,
            new_values={
                "referral_status": referral_status,
                "status_changed_at": _fmt_utc(changed_at),
                "recorded_at": now_iso,
            },
        )
        return {"referral": self._referral_dict(snapshot), "flagged_appointment": flagged}

    @tool
    def apply_preference_versions(
        self,
        person_reference: str,
        versions: List[dict],
        source_reference: str,
        absent_keys: Optional[List[str]] = None,
    ) -> dict:
        """Record the current PreferenceBook versions read for one person.

        Raw peer payloads are accepted and rendered with this desk's own closed codes: a
        contact_method of 'phone' is recorded as 'telephone'; an accessibility list such as
        ['step_free_access', 'hearing_loop'] is recorded as 'step_free_access,hearing_loop';
        and a callback_window object such as {days: [1, 2, 3, 4, 5], start: '14:00',
        end: '17:00'} is recorded as value '14:00-17:00' with value_display
        'Weekdays 14:00-17:00'. Scalar language and message_handling values are stored as read.
        Each supplied version becomes the current row for its key and retires the previous
        row, so a superseded value can never be used again. Keys listed in absent_keys have
        their current row retired as RETRACTED. The call is atomic: any refusal records
        nothing. A version_number not strictly higher than the recorded one for that key is
        refused as stale_preference_version, a recorded_at later than the desk clock is
        refused as preference_not_effective_yet so future-dated evidence never becomes current
        early, unknown contact-method or accessibility codes are refused as
        invalid_preference_value, and existing appointments keep their frozen preference basis.

        Args:
            person_reference: CaseLink person reference, e.g. PR-2026-0184.
            versions: Current versions from PreferenceBook; each item needs
                preference_key, preference_version_id, version_number, value and
                recorded_at. May be empty.
            source_reference: Identifier of the PreferenceBook read that delivered them.
            absent_keys: Preference keys PreferenceBook reported as having no current
                version; their current rows are retired.

        Returns:
            dict: person_reference, current_versions (one row per key with version id,
            number, value, value_display and received_at) and superseded_version_ids.
        """
        if not isinstance(person_reference, str) or person_reference.strip() == "":
            return _err(
                "invalid_argument", "person_reference must be a non-empty string.",
                "person_reference",
            )
        if not isinstance(source_reference, str) or source_reference.strip() == "":
            return _err(
                "invalid_argument", "source_reference must be a non-empty string.",
                "source_reference",
            )
        if not isinstance(versions, list):
            return _err("invalid_argument", "versions must be a list of version objects.", "versions")
        if absent_keys is None:
            absent_list: List[str] = []
        else:
            parsed_absent = _str_list(absent_keys)
            if parsed_absent is None:
                return _err(
                    "invalid_argument", "absent_keys must be a list of preference keys.",
                    "absent_keys",
                )
            absent_list = parsed_absent

        for key in absent_list:
            if key not in PREFERENCE_KEYS:
                return _err(
                    "invalid_preference_key",
                    f"Unknown preference_key {key!r}; expected one of {', '.join(PREFERENCE_KEYS)}.",
                    "absent_keys",
                )

        # Raw peer PreferenceBook codes rendered onto this desk's own closed catalogues.
        # These helpers live with the intake they serve, so no other binding changes.
        peer_contact_aliases = {
            "phone": "telephone",
            "telephone": "telephone",
            "email": "email",
            "sms": "sms",
            "post": "post",
        }
        day_numbers = {
            "monday": 1,
            "mon": 1,
            "tuesday": 2,
            "tue": 2,
            "tues": 2,
            "wednesday": 3,
            "wed": 3,
            "thursday": 4,
            "thu": 4,
            "thur": 4,
            "thurs": 4,
            "friday": 5,
            "fri": 5,
            "saturday": 6,
            "sat": 6,
            "sunday": 7,
            "sun": 7,
        }
        day_abbreviations = {
            1: "Mon",
            2: "Tue",
            3: "Wed",
            4: "Thu",
            5: "Fri",
            6: "Sat",
            7: "Sun",
        }

        def render_contact_method(raw):
            """Map a peer contact-method code onto the desk's closed catalog."""
            if not isinstance(raw, str):
                raise ValueError(
                    "contact_method value must be a scalar peer code such as 'phone' or "
                    "'telephone'."
                )
            code = peer_contact_aliases.get(raw.strip().lower())
            if code is None or code not in CONTACT_METHODS:
                raise ValueError(
                    f"contact_method {raw!r} does not render onto a desk contact method; "
                    f"expected one of {', '.join(CONTACT_METHODS)} (peer 'phone' renders as "
                    f"'telephone')."
                )
            return code, code.capitalize()

        def render_accessibility(raw):
            """Join peer accessibility codes into the desk's comma-separated rendering."""
            if isinstance(raw, str):
                parts = _split_features(raw)
            elif isinstance(raw, list):
                parts = []
                for entry in raw:
                    if not isinstance(entry, str):
                        raise ValueError(
                            "accessibility list items must be accessibility feature codes."
                        )
                    parts.extend(_split_features(entry))
            else:
                raise ValueError(
                    "accessibility value must be a list of feature codes or a comma-separated "
                    "string."
                )
            codes = []
            for part in parts:
                code = part.strip().lower().replace("-", "_").replace(" ", "_")
                while "__" in code:
                    code = code.replace("__", "_")
                if code not in ACCESSIBILITY_FEATURES:
                    raise ValueError(
                        f"accessibility code {part!r} is not one of "
                        f"{', '.join(ACCESSIBILITY_FEATURES)}."
                    )
                if code not in codes:
                    codes.append(code)
            joined = ",".join(codes)
            display = ", ".join(code.replace("_", " ").capitalize() for code in codes)
            return joined, display

        def render_callback_window(raw):
            """Render a peer callback window (text or object) as 'HH:MM-HH:MM' plus display."""

            def window_text(start, end, shown):
                if not (ADVICE_LINE_OPENS <= start < end <= ADVICE_LINE_CLOSES):
                    raise ValueError(
                        f"callback_window {shown!r} must start before it ends and stay within "
                        f"09:00-17:00 local."
                    )
                return f"{start.strftime('%H:%M')}-{end.strftime('%H:%M')}"

            def weekday_numbers(days):
                if not isinstance(days, list) or not days:
                    raise ValueError(
                        "callback_window days must be a non-empty list of weekday numbers 1 "
                        "(Monday) to 7 (Sunday)."
                    )
                numbers = []
                for entry in days:
                    day = None
                    if _is_int(entry):
                        day = entry
                    elif isinstance(entry, str):
                        day = day_numbers.get(entry.strip().lower())
                    if day is None or day < 1 or day > 7:
                        raise ValueError(
                            f"callback_window day {entry!r} is not a weekday number 1-7 or a "
                            f"day name."
                        )
                    if day not in numbers:
                        numbers.append(day)
                numbers.sort()
                return numbers

            def days_label(numbers):
                if not numbers:
                    return ""
                if numbers == [1, 2, 3, 4, 5]:
                    return "Weekdays"
                if numbers == [6, 7]:
                    return "Weekends"
                if numbers == [1, 2, 3, 4, 5, 6, 7]:
                    return "Every day"
                return ", ".join(day_abbreviations[day] for day in numbers)

            if isinstance(raw, str):
                try:
                    start, end = _parse_window(raw.strip())
                except ValueError:
                    raise ValueError(
                        f"callback_window {raw!r} must be HH:MM-HH:MM local time."
                    )
                text = window_text(start, end, raw.strip())
                return text, f"{text} local"
            if isinstance(raw, dict):
                start_raw = raw.get("start")
                end_raw = raw.get("end")
                if not isinstance(start_raw, str) or not isinstance(end_raw, str):
                    raise ValueError(
                        "callback_window object needs start and end as HH:MM local times."
                    )
                try:
                    start = _parse_hhmm(start_raw)
                    end = _parse_hhmm(end_raw)
                except ValueError:
                    raise ValueError(
                        f"callback_window start {start_raw!r} and end {end_raw!r} must be "
                        f"HH:MM local times."
                    )
                text = window_text(start, end, f"{start_raw}-{end_raw}")
                label = ""
                if raw.get("days") is not None:
                    label = days_label(weekday_numbers(raw.get("days")))
                return text, (f"{label} {text}" if label else f"{text} local")
            raise ValueError(
                "callback_window value must be an HH:MM-HH:MM string or an object with start, "
                "end and optional days."
            )

        def render_preference_value(key, raw):
            """Return (desk value, value_display) for a peer value, or raise ValueError."""
            if key == "contact_method":
                return render_contact_method(raw)
            if key == "accessibility":
                return render_accessibility(raw)
            if key == "callback_window":
                return render_callback_window(raw)
            if not isinstance(raw, str):
                raise ValueError(f"{key} value must be a scalar string.")
            return raw, raw

        parsed_versions = []
        seen_keys: List[str] = []
        for index, item in enumerate(versions):
            if not isinstance(item, dict):
                return _err(
                    "invalid_argument", f"versions[{index}] must be an object.", "versions"
                )
            for name in (
                "preference_key",
                "preference_version_id",
                "version_number",
                "value",
                "recorded_at",
            ):
                if name not in item:
                    return _err(
                        "invalid_argument",
                        f"versions[{index}] is missing required key {name}.",
                        "versions",
                    )
            key = item["preference_key"]
            version_id = item["preference_version_id"]
            number = item["version_number"]
            value = item["value"]
            recorded_at = item["recorded_at"]
            if not isinstance(key, str):
                return _err(
                    "invalid_argument", f"versions[{index}].preference_key must be a string.",
                    "versions",
                )
            if key not in PREFERENCE_KEYS:
                return _err(
                    "invalid_preference_key",
                    f"Unknown preference_key {key!r}; expected one of {', '.join(PREFERENCE_KEYS)}.",
                    "versions",
                )
            if key in seen_keys:
                return _err(
                    "duplicate_preference_key",
                    f"preference_key {key} appears more than once in versions.",
                    "versions",
                )
            if key in absent_list:
                return _err(
                    "conflicting_preference_key",
                    f"preference_key {key} cannot be both supplied and listed in absent_keys.",
                    "absent_keys",
                )
            seen_keys.append(key)
            if not isinstance(version_id, str) or version_id.strip() == "":
                return _err(
                    "invalid_argument",
                    f"versions[{index}].preference_version_id must be a non-empty string.",
                    "versions",
                )
            if not _is_int(number) or number < 1:
                return _err(
                    "invalid_argument",
                    f"versions[{index}].version_number must be an integer of at least 1.",
                    "versions",
                )
            try:
                norm_value, value_display = render_preference_value(key, value)
            except ValueError as exc:
                return _err(
                    "invalid_preference_value",
                    f"versions[{index}].value is not usable: {exc}",
                    "versions",
                )
            try:
                recorded_instant = _parse_instant(recorded_at)
            except (ValueError, TypeError):
                return _err(
                    "invalid_argument",
                    f"versions[{index}].recorded_at must be an ISO 8601 date-time.",
                    "versions",
                )
            now_instant = self._now()
            if recorded_instant > now_instant:
                return _err(
                    "preference_not_effective_yet",
                    f"versions[{index}].recorded_at {_fmt_utc(recorded_instant)} is later than "
                    f"the desk clock {_fmt_utc(now_instant)}; a version recorded in the future "
                    f"cannot become current now. Record it once that instant has passed.",
                    "versions",
                )
            current_number = self._max_version(person_reference, key)
            if number <= current_number:
                return _err(
                    "stale_preference_version",
                    f"Version {number} of {key} for {person_reference} is not newer than the "
                    f"recorded version {current_number}.",
                    "versions",
                )
            parsed_versions.append(
                (key, version_id, number, norm_value, value_display, recorded_at)
            )

        now_iso = self._now_iso()
        new_rows: Dict[str, PreferenceSnapshot] = {}
        superseded: List[str] = []
        for (
            key,
            version_id,
            number,
            norm_value,
            norm_display,
            recorded_at,
        ) in parsed_versions:
            for row in list(self.config.preferences.values()):
                if (
                    row.person_reference == person_reference
                    and row.preference_key == key
                    and row.superseded_by_version_id is None
                ):
                    retired = row.model_copy(deep=True)
                    retired.superseded_by_version_id = version_id
                    new_rows[retired.row_key] = retired
                    superseded.append(row.preference_version_id)
            row_key = f"{person_reference}|{key}|{version_id}"
            if row_key in self.config.preferences or row_key in new_rows:
                row_key = f"{row_key}#{number}"
            new_rows[row_key] = PreferenceSnapshot(
                row_key=row_key,
                person_reference=person_reference,
                preference_key=key,
                preference_version_id=version_id,
                version_number=number,
                value=norm_value,
                value_display=norm_display,
                recorded_at=_fmt_utc(_parse_instant(recorded_at)),
                received_at=now_iso,
            )
        for key in absent_list:
            for row in list(self.config.preferences.values()):
                if (
                    row.person_reference == person_reference
                    and row.preference_key == key
                    and row.superseded_by_version_id is None
                ):
                    retired = row.model_copy(deep=True)
                    retired.superseded_by_version_id = "RETRACTED"
                    new_rows[retired.row_key] = retired
                    superseded.append(row.preference_version_id)

        for row_key, row in new_rows.items():
            self.config.preferences[row_key] = row

        self._add_event(
            "preference",
            person_reference,
            "preference_versions_recorded",
            source_reference,
            note=source_reference,
            changed_fields=[f"{key}.version_number" for key, *_ in parsed_versions],
            prior_values={},
            new_values={
                key: str(number) for key, _v, number, _val, _disp, _r in parsed_versions
            },
        )
        current = self._ordered_current(self._current_rows(person_reference))
        return {
            "person_reference": person_reference,
            "current_versions": current,
            "superseded_version_ids": superseded,
        }

    @tool
    def get_case_preferences(self, person_reference: str) -> dict:
        """Read the current PreferenceBook version per key for a person.

        Superseded and retracted versions are never returned. This is the pre-booking
        readback for contact method, accessibility and callback window.

        Args:
            person_reference: CaseLink person reference, e.g. PR-2026-0184.

        Returns:
            dict: person_reference, current_versions (one row per key with version id,
            number, value, value_display, recorded_at and received_at), absent_keys for keys
            with no current version, and basis_read_at.
        """
        if not isinstance(person_reference, str) or person_reference.strip() == "":
            return _err(
                "invalid_argument", "person_reference must be a non-empty string.",
                "person_reference",
            )
        current = self._current_rows(person_reference)
        absent = [key for key in PREFERENCE_KEYS if key not in current]
        return {
            "person_reference": person_reference,
            "current_versions": self._ordered_current(current),
            "absent_keys": absent,
            "basis_read_at": self._now_iso(),
        }

    @tool
    def create_slots(
        self,
        local_date: str,
        start_local_time: str,
        duration_minutes: int,
        appointment_mode: str,
        room_or_line_code: str,
        adviser_id: str,
        accessibility_features: Optional[List[str]] = None,
        repeat_count: Optional[int] = None,
        interval_minutes: Optional[int] = None,
        office_code: Optional[str] = None,
        source_note: Optional[str] = None,
    ) -> dict:
        """Publish open bookable capacity on a local date in the desk's own inventory.

        Every slot is created open and must sit inside the 09:00-17:00 local advice line and
        start after the desk clock; a run must not overlap another non-withdrawn slot for the
        same adviser or the same room or line. The whole call is atomic.

        Args:
            local_date: Local calendar date in Europe/London, YYYY-MM-DD.
            start_local_time: Local start wall time HH:MM, e.g. 15:30.
            duration_minutes: 30, 45 or 60.
            appointment_mode: telephone or in_person.
            room_or_line_code: ROOM_1 or ROOM_2 for in_person; PHONE_LINE_A or PHONE_LINE_B
                for telephone.
            adviser_id: ADV-01 to ADV-06.
            accessibility_features: Features the resource provides, from step_free_access,
                hearing_loop, bsl_interpreter_available, private_room, quiet_room.
            repeat_count: How many slots to publish, 1-20; default 1.
            interval_minutes: Minutes between consecutive starts when repeat_count is above
                1; must be at least duration_minutes. Default 0 for a single slot.
            office_code: Venue code; default MILLBROOK_TOWN_CENTRE.
            source_note: Free text describing the capacity run, stored on each slot.

        Returns:
            dict: slots created with slot_id, local and UTC start and end instants, duration,
            mode, resources, features, slot_status open and current_appointment_reference,
            plus created_count.
        """
        if not isinstance(local_date, str):
            return _err("invalid_argument", "local_date must be a string.", "local_date")
        try:
            day = _parse_local_date(local_date)
        except (ValueError, TypeError):
            return _err(
                "invalid_local_date",
                f"local_date {local_date!r} must be a zero-padded YYYY-MM-DD local date.",
                "local_date",
            )
        if not isinstance(start_local_time, str):
            return _err(
                "invalid_argument", "start_local_time must be a string.", "start_local_time"
            )
        try:
            start_time = _parse_hhmm(start_local_time)
        except (ValueError, TypeError):
            return _err(
                "invalid_start_local_time",
                f"start_local_time {start_local_time!r} must be a zero-padded HH:MM local time.",
                "start_local_time",
            )
        if not _is_int(duration_minutes) or duration_minutes not in DURATION_MINUTES:
            return _err(
                "invalid_duration",
                f"duration_minutes must be one of {', '.join(str(d) for d in DURATION_MINUTES)}.",
                "duration_minutes",
            )
        if not isinstance(appointment_mode, str) or appointment_mode not in APPOINTMENT_MODES:
            return _err(
                "invalid_mode",
                f"appointment_mode must be one of {', '.join(APPOINTMENT_MODES)}.",
                "appointment_mode",
            )
        office = DEFAULT_OFFICE if office_code is None else office_code
        if not isinstance(office, str) or office not in OFFICES:
            return _err(
                "unknown_office",
                f"Unknown office_code {office!r}; expected one of {', '.join(OFFICES)}.",
                "office_code",
            )
        resources = {r["room_or_line_code"]: r for r in OFFICES[office]}
        if not isinstance(room_or_line_code, str) or room_or_line_code not in resources:
            return _err(
                "incompatible_resource",
                f"Unknown room_or_line_code {room_or_line_code!r} for office {office}; expected "
                f"one of {', '.join(sorted(resources))}.",
                "room_or_line_code",
            )
        if resources[room_or_line_code]["appointment_mode"] != appointment_mode:
            return _err(
                "incompatible_resource",
                f"{room_or_line_code} is a "
                f"{resources[room_or_line_code]['appointment_mode']} resource and cannot host a "
                f"{appointment_mode} slot; pick a resource of the matching mode.",
                "room_or_line_code",
            )
        if not isinstance(adviser_id, str) or adviser_id not in ADVISER_IDS:
            return _err(
                "unknown_adviser",
                f"Unknown adviser_id {adviser_id!r}; expected one of {', '.join(ADVISER_IDS)}.",
                "adviser_id",
            )
        if accessibility_features is None:
            features: List[str] = []
        else:
            parsed_features = _str_list(accessibility_features)
            if parsed_features is None:
                return _err(
                    "invalid_accessibility_feature",
                    "accessibility_features must be a list of feature codes.",
                    "accessibility_features",
                )
            bad = [f for f in parsed_features if f not in ACCESSIBILITY_FEATURES]
            if bad:
                return _err(
                    "invalid_accessibility_feature",
                    f"Unknown accessibility feature(s) {', '.join(bad)}; expected only "
                    f"{', '.join(ACCESSIBILITY_FEATURES)}.",
                    "accessibility_features",
                )
            features = []
            for f in parsed_features:
                if f not in features:
                    features.append(f)
        count = 1 if repeat_count is None else repeat_count
        if not _is_int(count) or count < 1 or count > 20:
            return _err(
                "invalid_repeat_count", "repeat_count must be an integer between 1 and 20.",
                "repeat_count",
            )
        interval = 0 if interval_minutes is None else interval_minutes
        if not _is_int(interval) or interval < 0:
            return _err(
                "invalid_interval", "interval_minutes must be a non-negative integer.",
                "interval_minutes",
            )
        if count > 1 and interval < duration_minutes:
            return _err(
                "invalid_interval",
                f"interval_minutes {interval} is shorter than duration_minutes "
                f"{duration_minutes}; consecutive slots of the same resource would overlap.",
                "interval_minutes",
            )
        if source_note is not None and not isinstance(source_note, str):
            return _err("invalid_argument", "source_note must be a string.", "source_note")

        now = self._now()
        now_iso = self._now_iso()
        planned: List[dict] = []
        pending: List[tuple] = []
        for index in range(count):
            naive_start = datetime.combine(day, start_time) + timedelta(
                minutes=interval * index
            )
            naive_end = naive_start + timedelta(minutes=duration_minutes)
            if (
                naive_start.time() < ADVICE_LINE_OPENS
                or naive_end.time() > ADVICE_LINE_CLOSES
                or naive_end.date() != naive_start.date()
            ):
                return _err(
                    "outside_advice_hours",
                    f"A {duration_minutes} minute slot starting "
                    f"{naive_start.strftime('%H:%M')} local ends "
                    f"{naive_end.strftime('%H:%M')}, outside the 09:00-17:00 local advice line.",
                    "start_local_time",
                )
            start_utc = _to_utc(naive_start)
            end_utc = _to_utc(naive_end)
            if start_utc <= now:
                return _err(
                    "slot_in_past",
                    f"Slot starting {naive_start.strftime('%Y-%m-%d %H:%M')} local is not in the "
                    f"future relative to the desk clock {now_iso}.",
                    "start_local_time",
                )
            slot_id = self._next_slot_id(naive_start)
            clash = self._overlaps(
                adviser_id, room_or_line_code, start_utc, end_utc, pending
            )
            if clash is not None:
                return _err(
                    "slot_overlap",
                    f"Slot starting {naive_start.strftime('%Y-%m-%d %H:%M')} local overlaps "
                    f"existing slot {clash} for adviser {adviser_id} or resource "
                    f"{room_or_line_code}.",
                    "start_local_time",
                )
            pending.append((adviser_id, room_or_line_code, start_utc, end_utc, slot_id))
            planned.append(
                {
                    "slot_id": slot_id,
                    "start_local": _fmt_local(_to_local(start_utc)),
                    "end_local": _fmt_local(_to_local(start_utc) + timedelta(minutes=duration_minutes)),
                    "start_utc": _fmt_utc(start_utc),
                    "end_utc": _fmt_utc(end_utc),
                }
            )

        created: List[dict] = []
        for item in planned:
            slot = AppointmentSlot(
                slot_id=item["slot_id"],
                starts_at_local=item["start_local"],
                starts_at_utc=item["start_utc"],
                duration_minutes=duration_minutes,
                ends_at_local=item["end_local"],
                ends_at_utc=item["end_utc"],
                appointment_mode=appointment_mode,
                office_code=office,
                room_or_line_code=room_or_line_code,
                adviser_id=adviser_id,
                accessibility_features=features,
                slot_status="open",
                source_note=source_note or "",
                created_at=now_iso,
            )
            self.config.slots[slot.slot_id] = slot
            self._add_event(
                "slot",
                slot.slot_id,
                "slot_opened",
                self.config.scheduler_id,
                note=source_note,
                changed_fields=["slot_status"],
                prior_values={"slot_status": None},
                new_values={"slot_status": "open"},
            )
            created.append(self._slot_dict(slot))
        return {"slots": created, "created_count": len(created)}

    @tool
    def search_slots(
        self,
        from_local_date: Optional[str] = None,
        to_local_date: Optional[str] = None,
        appointment_mode: Optional[str] = None,
        office_code: Optional[str] = None,
        adviser_id: Optional[str] = None,
        accessibility_features: Optional[List[str]] = None,
        min_duration_minutes: Optional[int] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Search open, still-future capacity matching the caller's needs.

        Only slots whose slot_status is open and whose start is after the desk clock are
        returned. Filters are optional and combined with AND; accessibility_features must all
        be present on a slot.

        Args:
            from_local_date: Earliest local start date, YYYY-MM-DD; defaults to the desk's
                current local date.
            to_local_date: Latest local start date, YYYY-MM-DD; defaults to from_local_date.
            appointment_mode: telephone or in_person.
            office_code: Venue code, e.g. MILLBROOK_TOWN_CENTRE.
            adviser_id: ADV-01 to ADV-06.
            accessibility_features: Features the slot must provide all of.
            min_duration_minutes: Minimum slot duration in minutes.
            page: 1-based page number; default 1.
            page_size: Items per page, 1-100; default 20.

        Returns:
            dict: items sorted by starts_at_utc then slot_id, each with slot_id, local and UTC
            instants, duration, mode, resources, features and slot_status, plus page,
            page_size and total.
        """
        today = self._current_local_date()
        if from_local_date is None:
            first = today
        else:
            if not isinstance(from_local_date, str):
                return _err(
                    "invalid_argument", "from_local_date must be a string.", "from_local_date"
                )
            try:
                first = _parse_local_date(from_local_date)
            except (ValueError, TypeError):
                return _err(
                    "invalid_local_date",
                    f"from_local_date {from_local_date!r} must be a zero-padded YYYY-MM-DD date.",
                    "from_local_date",
                )
        if to_local_date is None:
            last = first
        else:
            if not isinstance(to_local_date, str):
                return _err(
                    "invalid_argument", "to_local_date must be a string.", "to_local_date"
                )
            try:
                last = _parse_local_date(to_local_date)
            except (ValueError, TypeError):
                return _err(
                    "invalid_local_date",
                    f"to_local_date {to_local_date!r} must be a zero-padded YYYY-MM-DD date.",
                    "to_local_date",
                )
        if appointment_mode is not None and (
            not isinstance(appointment_mode, str)
            or appointment_mode not in APPOINTMENT_MODES
        ):
            return _err(
                "invalid_mode",
                f"appointment_mode must be one of {', '.join(APPOINTMENT_MODES)}.",
                "appointment_mode",
            )
        if office_code is not None and (
            not isinstance(office_code, str) or office_code not in OFFICES
        ):
            return _err(
                "unknown_office",
                f"Unknown office_code {office_code!r}; expected one of {', '.join(OFFICES)}.",
                "office_code",
            )
        if adviser_id is not None and (
            not isinstance(adviser_id, str) or adviser_id not in ADVISER_IDS
        ):
            return _err(
                "unknown_adviser",
                f"Unknown adviser_id {adviser_id!r}; expected one of {', '.join(ADVISER_IDS)}.",
                "adviser_id",
            )
        if accessibility_features is None:
            required: List[str] = []
        else:
            parsed_required = _str_list(accessibility_features)
            if parsed_required is None:
                return _err(
                    "invalid_accessibility_feature",
                    "accessibility_features must be a list of feature codes.",
                    "accessibility_features",
                )
            bad = [f for f in parsed_required if f not in ACCESSIBILITY_FEATURES]
            if bad:
                return _err(
                    "invalid_accessibility_feature",
                    f"Unknown accessibility feature(s) {', '.join(bad)}; expected only "
                    f"{', '.join(ACCESSIBILITY_FEATURES)}.",
                    "accessibility_features",
                )
            required = parsed_required
        if min_duration_minutes is not None and (
            not _is_int(min_duration_minutes) or min_duration_minutes < 1
        ):
            return _err(
                "invalid_duration",
                "min_duration_minutes must be a positive integer.",
                "min_duration_minutes",
            )

        now = self._now()
        rows: List[tuple] = []
        for slot in self.config.slots.values():
            if slot.slot_status != "open":
                continue
            start_utc = _parse_instant(slot.starts_at_utc)
            if start_utc <= now:
                continue
            local_day = _to_local(start_utc).date()
            if local_day < first or local_day > last:
                continue
            if appointment_mode is not None and slot.appointment_mode != appointment_mode:
                continue
            if office_code is not None and slot.office_code != office_code:
                continue
            if adviser_id is not None and slot.adviser_id != adviser_id:
                continue
            if any(f not in slot.accessibility_features for f in required):
                continue
            if (
                min_duration_minutes is not None
                and slot.duration_minutes < min_duration_minutes
            ):
                continue
            rows.append((start_utc, slot.slot_id, self._slot_dict(slot)))
        rows.sort(key=lambda row: (row[0], row[1]))
        items = [row[2] for row in rows]
        paged = self._page(items, page if page is not None else 1, page_size if page_size is not None else 20)
        if isinstance(paged, dict):
            return paged
        page_items, total, page_no, size = paged
        return {"items": page_items, "page": page_no, "page_size": size, "total": total}

    @tool
    def get_slot(self, slot_id: str) -> dict:
        """Read one slot in full, including the booking that occupies it.

        Args:
            slot_id: Desk slot identifier, e.g. SLOT-20260720-1530-01.

        Returns:
            dict: every slot field with local and UTC instants, resources, features,
            slot_status, block or withdrawal reason and current_appointment_reference, or an
            error with code slot_not_found.
        """
        if not isinstance(slot_id, str):
            return _err("invalid_argument", "slot_id must be a string.", "slot_id")
        slot = self.config.slots.get(slot_id)
        if slot is None:
            return _err(
                "slot_not_found",
                f"No slot with id {slot_id}.",
                "slot_id",
            )
        return self._slot_dict(slot)

    @tool
    def block_slot(self, slot_id: str, reason: str) -> dict:
        """Take open capacity out of use when an adviser becomes unavailable.

        The slot becomes blocked and stays readable. A booked slot is refused so a caller is
        never silently un-booked: reschedule or cancel the booking first.

        Args:
            slot_id: Slot to take out of use, e.g. SLOT-20260720-1600-01.
            reason: Why the capacity is unavailable, e.g. adviser sickness.

        Returns:
            dict: slot_id, slot_status blocked, block_reason, current_appointment_reference,
            the slot instants and resources, and the event_id recorded.
        """
        if not isinstance(slot_id, str):
            return _err("invalid_argument", "slot_id must be a string.", "slot_id")
        if not _nonblank(reason):
            return _err("reason_required", "A non-empty reason is required.", "reason")
        slot = self.config.slots.get(slot_id)
        if slot is None:
            return _err("slot_not_found", f"No slot with id {slot_id}.", "slot_id")
        if slot.slot_status == "booked":
            return _err(
                "slot_booked",
                f"Slot {slot_id} holds booking {slot.current_appointment_reference}; reschedule "
                f"or cancel it before blocking.",
                "slot_id",
            )
        if slot.slot_status != "open":
            return _err(
                "slot_not_available",
                f"Slot {slot_id} is {slot.slot_status}; only an open slot can be blocked.",
                "slot_id",
            )
        if _parse_instant(slot.starts_at_utc) <= self._now():
            return _err(
                "slot_in_past",
                f"Slot {slot_id} starts at or before the desk clock; only future capacity can be "
                f"blocked.",
                "slot_id",
            )
        updated = slot.model_copy(deep=True)
        updated.slot_status = "blocked"
        updated.block_reason = reason
        event = self._add_event(
            "slot",
            slot_id,
            "slot_blocked",
            self.config.scheduler_id,
            note=reason,
            changed_fields=["slot_status", "block_reason"],
            prior_values={"slot_status": slot.slot_status, "block_reason": slot.block_reason},
            new_values={"slot_status": "blocked", "block_reason": reason},
        )
        self.config.slots[slot_id] = updated
        return {
            "slot_id": updated.slot_id,
            "slot_status": updated.slot_status,
            "block_reason": updated.block_reason,
            "current_appointment_reference": updated.current_appointment_reference,
            "starts_at_local": updated.starts_at_local,
            "starts_at_utc": updated.starts_at_utc,
            "duration_minutes": updated.duration_minutes,
            "appointment_mode": updated.appointment_mode,
            "room_or_line_code": updated.room_or_line_code,
            "adviser_id": updated.adviser_id,
            "event_id": event.event_id,
        }

    @tool
    def withdraw_slot(self, slot_id: str, reason: str) -> dict:
        """Retire a slot published with a wrong time, mode or resource.

        The slot becomes withdrawn, keeps its evidence readable and never returns to open.
        A booked slot is refused: reschedule or cancel the booking first.

        Args:
            slot_id: Slot to retire, e.g. SLOT-20260720-1530-01.
            reason: Why the slot is withdrawn, e.g. wrong room published.

        Returns:
            dict: slot_id, slot_status withdrawn, withdrawn_at, withdrawal_reason,
            current_appointment_reference, the slot start, and the event_id recorded.
        """
        if not isinstance(slot_id, str):
            return _err("invalid_argument", "slot_id must be a string.", "slot_id")
        if not _nonblank(reason):
            return _err("reason_required", "A non-empty reason is required.", "reason")
        slot = self.config.slots.get(slot_id)
        if slot is None:
            return _err("slot_not_found", f"No slot with id {slot_id}.", "slot_id")
        if slot.slot_status == "booked":
            return _err(
                "slot_booked",
                f"Slot {slot_id} holds booking {slot.current_appointment_reference}; reschedule "
                f"or cancel it before withdrawing.",
                "slot_id",
            )
        if slot.slot_status == "withdrawn":
            return _err(
                "slot_not_available",
                f"Slot {slot_id} is already withdrawn.",
                "slot_id",
            )
        now_iso = self._now_iso()
        updated = slot.model_copy(deep=True)
        updated.slot_status = "withdrawn"
        updated.withdrawn_at = now_iso
        updated.withdrawal_reason = reason
        event = self._add_event(
            "slot",
            slot_id,
            "slot_withdrawn",
            self.config.scheduler_id,
            note=reason,
            changed_fields=["slot_status", "withdrawn_at", "withdrawal_reason"],
            prior_values={"slot_status": slot.slot_status, "withdrawal_reason": None},
            new_values={"slot_status": "withdrawn", "withdrawal_reason": reason},
        )
        self.config.slots[slot_id] = updated
        return {
            "slot_id": updated.slot_id,
            "slot_status": updated.slot_status,
            "withdrawn_at": updated.withdrawn_at,
            "withdrawal_reason": updated.withdrawal_reason,
            "current_appointment_reference": updated.current_appointment_reference,
            "starts_at_local": updated.starts_at_local,
            "event_id": event.event_id,
        }

    @tool
    def book_appointment(
        self,
        referral_reference: str,
        slot_id: str,
        booking_note: Optional[str] = None,
        expected_preference_basis: Optional[List[dict]] = None,
    ) -> dict:
        """Book an open future slot for an active CaseLink referral.

        The referral snapshot must be recorded and exactly active, the slot open and in the
        future, the referral must hold no other live booking, and a current contact_method
        version must exist. Every current accessibility feature must be on the slot, and a
        telephone slot must fall inside the current callback_window. The current versions are
        frozen onto the booking, so a later preference change is never retroactive. Nothing is
        sent by this tool; ContactHub uses the returned appointment_reference.

        Args:
            referral_reference: Active CaseLink referral key, e.g. RF-2026-0451.
            slot_id: Open future slot from search_slots, e.g. SLOT-20260720-1530-01.
            booking_note: Optional note stored on the booking.
            expected_preference_basis: Optional optimistic check; items with
                preference_key and preference_version_id that must still be current.

        Returns:
            dict: the booking with appointment_reference, sequence, referral and person
            references, slot instants, mode, status booked, contact_channel_used,
            callback_window_applied, accessibility_required and the frozen
            preference_basis; read it back with get_appointment.
        """
        if not isinstance(referral_reference, str) or referral_reference.strip() == "":
            return _err(
                "invalid_argument", "referral_reference must be a non-empty string.",
                "referral_reference",
            )
        if not isinstance(slot_id, str) or slot_id.strip() == "":
            return _err("invalid_argument", "slot_id must be a non-empty string.", "slot_id")
        if booking_note is not None and not isinstance(booking_note, str):
            return _err("invalid_argument", "booking_note must be a string.", "booking_note")
        expected: List[dict] = []
        if expected_preference_basis is not None:
            if not isinstance(expected_preference_basis, list):
                return _err(
                    "invalid_argument",
                    "expected_preference_basis must be a list of objects.",
                    "expected_preference_basis",
                )
            for index, item in enumerate(expected_preference_basis):
                if not isinstance(item, dict):
                    return _err(
                        "invalid_argument",
                        f"expected_preference_basis[{index}] must be an object.",
                        "expected_preference_basis",
                    )
                key = item.get("preference_key")
                version_id = item.get("preference_version_id")
                if not isinstance(key, str) or key not in PREFERENCE_KEYS:
                    return _err(
                        "invalid_preference_key",
                        f"expected_preference_basis[{index}].preference_key {key!r} is not a "
                        f"known preference key.",
                        "expected_preference_basis",
                    )
                if not isinstance(version_id, str) or version_id.strip() == "":
                    return _err(
                        "invalid_argument",
                        f"expected_preference_basis[{index}].preference_version_id must be a "
                        f"non-empty string.",
                        "expected_preference_basis",
                    )
                expected.append({"preference_key": key, "preference_version_id": version_id})

        referral = self.config.referrals.get(referral_reference)
        if referral is None:
            return _err(
                "referral_not_found",
                f"No referral snapshot recorded for reference {referral_reference}; record the "
                f"CaseLink referral first with apply_referral_update.",
                "referral_reference",
            )
        if referral.referral_status != "active":
            return _err(
                "referral_not_active",
                f"Referral {referral_reference} is recorded as {referral.referral_status} at "
                f"{referral.status_changed_at}; only an active referral authorises a booking.",
                "referral_reference",
            )
        slot = self.config.slots.get(slot_id)
        if slot is None:
            return _err("slot_not_found", f"No slot with id {slot_id}.", "slot_id")
        if slot.slot_status != "open":
            return _err(
                "slot_not_open",
                f"Slot {slot_id} is {slot.slot_status}; only an open slot can be booked.",
                "slot_id",
            )
        if _parse_instant(slot.starts_at_utc) <= self._now():
            return _err(
                "slot_in_past",
                f"Slot {slot_id} starts at or before the desk clock and can no longer be booked.",
                "slot_id",
            )
        existing_live = self._live_appointment(referral_reference)
        if existing_live is not None:
            return _err(
                "live_booking_exists",
                f"Referral {referral_reference} already holds live booking {existing_live}; "
                f"reschedule or cancel it instead of double-slotting the case.",
                "referral_reference",
            )

        rows, basis = self._basis_for(referral.person_reference)
        if not basis:
            return _err(
                "missing_contact_method",
                f"No current PreferenceBook versions are recorded for {referral.person_reference}; "
                f"record them with apply_preference_versions before booking.",
                "referral_reference",
            )
        basis_error = self._basis_error(rows, slot, referral.person_reference)
        if basis_error is not None:
            return basis_error
        for item in expected:
            current_row = rows.get(item["preference_key"])
            if current_row is None or current_row.preference_version_id != item[
                "preference_version_id"
            ]:
                actual = current_row.preference_version_id if current_row else None
                return _err(
                    "preference_basis_stale",
                    f"{item['preference_key']} is now at version {actual} for "
                    f"{referral.person_reference}, not {item['preference_version_id']}; re-read "
                    f"get_case_preferences before booking.",
                    "expected_preference_basis",
                )

        now_iso = self._now_iso()
        appointment = Appointment(
            appointment_reference=self._next_appointment_reference(),
            sequence=0,
            referral_reference=referral.referral_reference,
            person_reference=referral.person_reference,
            household_reference=referral.household_reference,
            referral_status_at_booking=referral.referral_status,
            slot_id=slot.slot_id,
            appointment_mode=slot.appointment_mode,
            starts_at_local=slot.starts_at_local,
            starts_at_utc=slot.starts_at_utc,
            ends_at_local=slot.ends_at_local,
            duration_minutes=slot.duration_minutes,
            office_code=slot.office_code,
            room_or_line_code=slot.room_or_line_code,
            adviser_id=slot.adviser_id,
            status="booked",
            preference_basis=basis,
            basis_read_at=now_iso,
            contact_channel_used=rows["contact_method"].value,
            callback_window_applied=(
                rows["callback_window"].value if "callback_window" in rows else None
            ),
            accessibility_required=(
                rows["accessibility"].value if "accessibility" in rows else None
            ),
            booking_note=booking_note,
            booked_by=self.config.scheduler_id,
            booked_at=now_iso,
        )
        updated_slot = slot.model_copy(deep=True)
        updated_slot.slot_status = "booked"
        updated_slot.current_appointment_reference = appointment.appointment_reference
        self.config.appointments[appointment.appointment_reference] = appointment
        self.config.slots[slot_id] = updated_slot
        self._add_event(
            "appointment",
            appointment.appointment_reference,
            "booked",
            self.config.scheduler_id,
            note=booking_note,
            changed_fields=["status", "slot_id"],
            prior_values={"status": None, "slot_id": None},
            new_values={"status": "booked", "slot_id": slot_id},
        )
        return self._appointment_dict(appointment)

    @tool
    def reschedule_appointment(
        self,
        appointment_reference: str,
        new_slot_id: str,
        reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Move a live booking to another open future slot.

        The referral must still be active and not flagged for scheduler action, and current
        PreferenceBook versions are re-read, so a changed callback window or accessibility need
        applies to the new appointment and the old basis is never reused. The original booking
        becomes rescheduled and terminal, its slot returns to open, and a new appointment
        reference with sequence incremented by one replaces it.

        Args:
            appointment_reference: The live booking to move, e.g. APT-2026-000123.
            new_slot_id: Open future slot to move to, e.g. SLOT-20260721-1000-01.
            reason_code: REFERRAL_WITHDRAWN, CALLER_REQUEST, WRONG_REFERENCE,
                ADVISER_UNAVAILABLE, DUPLICATE_BOOKING or OTHER.
            note: Optional free text stored on the reschedule events.

        Returns:
            dict: appointment (the new booking with its reference, sequence, new slot instants
            and freshly frozen preference_basis) and superseded_appointment (the predecessor
            now rescheduled, with replaced_by_appointment_reference and its freed slot).
        """
        if not isinstance(appointment_reference, str) or appointment_reference.strip() == "":
            return _err(
                "invalid_argument", "appointment_reference must be a non-empty string.",
                "appointment_reference",
            )
        if not isinstance(new_slot_id, str) or new_slot_id.strip() == "":
            return _err(
                "invalid_argument", "new_slot_id must be a non-empty string.", "new_slot_id"
            )
        if not isinstance(reason_code, str) or reason_code not in CANCELLATION_REASON_CODES:
            return _err(
                "invalid_cancellation_reason",
                f"reason_code must be one of {', '.join(CANCELLATION_REASON_CODES)}.",
                "reason_code",
            )
        if note is not None and not isinstance(note, str):
            return _err("invalid_argument", "note must be a string.", "note")
        appointment = self.config.appointments.get(appointment_reference)
        if appointment is None:
            return _err(
                "appointment_not_found",
                f"No appointment with reference {appointment_reference}.",
                "appointment_reference",
            )
        if appointment.status != "booked":
            return _err(
                "appointment_terminal",
                f"Appointment {appointment_reference} is already {appointment.status}; only a "
                f"booked appointment can be rescheduled.",
                "appointment_reference",
            )
        if appointment.requires_scheduler_action:
            return _err(
                "scheduler_action_required",
                f"Appointment {appointment_reference} must be cancelled: "
                f"{appointment.action_required_reason}",
                "appointment_reference",
            )
        referral = self.config.referrals.get(appointment.referral_reference)
        if referral is None or referral.referral_status != "active":
            status = referral.referral_status if referral is not None else "unrecorded"
            changed = referral.status_changed_at if referral is not None else "unknown"
            return _err(
                "referral_not_active",
                f"Referral {appointment.referral_reference} is recorded as {status} at "
                f"{changed}; it must be reactivated in CaseLink before a new slot can be booked.",
                "appointment_reference",
            )
        if new_slot_id == appointment.slot_id:
            return _err(
                "same_slot",
                f"Appointment {appointment_reference} already occupies slot {new_slot_id}; choose a "
                f"different open slot.",
                "new_slot_id",
            )
        slot = self.config.slots.get(new_slot_id)
        if slot is None:
            return _err("slot_not_found", f"No slot with id {new_slot_id}.", "new_slot_id")
        if slot.slot_status != "open":
            return _err(
                "slot_not_open",
                f"Slot {new_slot_id} is {slot.slot_status}; only an open slot can be booked.",
                "new_slot_id",
            )
        if _parse_instant(slot.starts_at_utc) <= self._now():
            return _err(
                "slot_in_past",
                f"Slot {new_slot_id} starts at or before the desk clock and cannot be booked.",
                "new_slot_id",
            )

        rows, basis = self._basis_for(appointment.person_reference)
        if not basis:
            return _err(
                "missing_contact_method",
                f"No current PreferenceBook versions are recorded for "
                f"{appointment.person_reference}; record them before rescheduling.",
                "appointment_reference",
            )
        basis_error = self._basis_error(rows, slot, appointment.person_reference)
        if basis_error is not None:
            return basis_error

        now_iso = self._now_iso()
        replacement = Appointment(
            appointment_reference=self._next_appointment_reference(),
            sequence=appointment.sequence + 1,
            referral_reference=referral.referral_reference,
            person_reference=referral.person_reference,
            household_reference=referral.household_reference,
            referral_status_at_booking=referral.referral_status,
            slot_id=slot.slot_id,
            appointment_mode=slot.appointment_mode,
            starts_at_local=slot.starts_at_local,
            starts_at_utc=slot.starts_at_utc,
            ends_at_local=slot.ends_at_local,
            duration_minutes=slot.duration_minutes,
            office_code=slot.office_code,
            room_or_line_code=slot.room_or_line_code,
            adviser_id=slot.adviser_id,
            status="booked",
            preference_basis=basis,
            basis_read_at=now_iso,
            contact_channel_used=rows["contact_method"].value,
            callback_window_applied=(
                rows["callback_window"].value if "callback_window" in rows else None
            ),
            accessibility_required=(
                rows["accessibility"].value if "accessibility" in rows else None
            ),
            booking_note=appointment.booking_note,
            booked_by=self.config.scheduler_id,
            booked_at=now_iso,
            replaces_appointment_reference=appointment.appointment_reference,
        )
        superseded = appointment.model_copy(deep=True)
        superseded.status = "rescheduled"
        superseded.replaced_by_appointment_reference = replacement.appointment_reference

        old_slot = self.config.slots.get(appointment.slot_id)
        old_slot_state = "unavailable"
        if old_slot is not None:
            freed = old_slot.model_copy(deep=True)
            if freed.current_appointment_reference == appointment.appointment_reference:
                freed.current_appointment_reference = None
                if freed.slot_status == "booked":
                    freed.slot_status = "open"
                old_slot_state = freed.slot_status
            else:
                old_slot_state = freed.slot_status
            self.config.slots[old_slot.slot_id] = freed

        booked_slot = slot.model_copy(deep=True)
        booked_slot.slot_status = "booked"
        booked_slot.current_appointment_reference = replacement.appointment_reference

        self.config.appointments[appointment.appointment_reference] = superseded
        self.config.appointments[replacement.appointment_reference] = replacement
        self.config.slots[slot.slot_id] = booked_slot

        self._add_event(
            "appointment",
            appointment.appointment_reference,
            "rescheduled_out",
            self.config.scheduler_id,
            reason_code=reason_code,
            note=note,
            changed_fields=["status", "replaced_by_appointment_reference"],
            prior_values={"status": "booked", "replaced_by_appointment_reference": None},
            new_values={
                "status": "rescheduled",
                "replaced_by_appointment_reference": replacement.appointment_reference,
            },
        )
        self._add_event(
            "appointment",
            replacement.appointment_reference,
            "rescheduled_in",
            self.config.scheduler_id,
            reason_code=reason_code,
            note=note,
            changed_fields=["status", "slot_id", "replaces_appointment_reference"],
            prior_values={"status": None, "slot_id": None},
            new_values={
                "status": "booked",
                "slot_id": slot.slot_id,
                "replaces_appointment_reference": appointment.appointment_reference,
            },
        )
        return {
            "appointment": self._appointment_dict(replacement),
            "superseded_appointment": {
                "appointment_reference": superseded.appointment_reference,
                "status": superseded.status,
                "replaced_by_appointment_reference": (
                    superseded.replaced_by_appointment_reference
                ),
                "slot_id": superseded.slot_id,
                "slot_returned_to": old_slot_state,
            },
        }

    @tool
    def cancel_appointment(
        self,
        appointment_reference: str,
        cancellation_reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Cancel a live booking with a reason code and free its slot.

        This is the recovery path for a recorded referral withdrawal, a caller request, a wrong
        reference or a duplicate booking. The cancelled appointment and its frozen preference
        basis stay readable; the referral status and preferences are untouched.

        Args:
            appointment_reference: The live booking to cancel, e.g. APT-2026-000123.
            cancellation_reason_code: REFERRAL_WITHDRAWN, CALLER_REQUEST, WRONG_REFERENCE,
                ADVISER_UNAVAILABLE, DUPLICATE_BOOKING or OTHER.
            note: Optional free text stored as cancellation_note.

        Returns:
            dict: appointment_reference, status cancelled, cancelled_at and cancelled_by, the
            reason code and note, the referral and slot references, slot_status_after and the
            cleared requires_scheduler_action flag.
        """
        if not isinstance(appointment_reference, str) or appointment_reference.strip() == "":
            return _err(
                "invalid_argument", "appointment_reference must be a non-empty string.",
                "appointment_reference",
            )
        if (
            not isinstance(cancellation_reason_code, str)
            or cancellation_reason_code not in CANCELLATION_REASON_CODES
        ):
            return _err(
                "invalid_cancellation_reason",
                "cancellation_reason_code must be one of "
                f"{', '.join(CANCELLATION_REASON_CODES)}.",
                "cancellation_reason_code",
            )
        if note is not None and not isinstance(note, str):
            return _err("invalid_argument", "note must be a string.", "note")
        appointment = self.config.appointments.get(appointment_reference)
        if appointment is None:
            return _err(
                "appointment_not_found",
                f"No appointment with reference {appointment_reference}.",
                "appointment_reference",
            )
        if appointment.status != "booked":
            return _err(
                "appointment_terminal",
                f"Appointment {appointment_reference} is already {appointment.status}; only a "
                f"booked appointment can be cancelled.",
                "appointment_reference",
            )
        if cancellation_reason_code == "REFERRAL_WITHDRAWN":
            referral = self.config.referrals.get(appointment.referral_reference)
            if referral is None or referral.referral_status == "active":
                status = referral.referral_status if referral is not None else "unrecorded"
                return _err(
                    "reason_not_supported_by_record",
                    f"Referral {appointment.referral_reference} is recorded as {status}; "
                    f"REFERRAL_WITHDRAWN needs a recorded withdrawn or unresolved status from "
                    f"apply_referral_update.",
                    "cancellation_reason_code",
                )

        now_iso = self._now_iso()
        cancelled = appointment.model_copy(deep=True)
        cancelled.status = "cancelled"
        cancelled.cancelled_at = now_iso
        cancelled.cancelled_by = self.config.scheduler_id
        cancelled.cancellation_reason_code = cancellation_reason_code
        cancelled.cancellation_note = note
        cancelled.requires_scheduler_action = False
        cancelled.action_required_reason = None

        slot_after = "unavailable"
        slot = self.config.slots.get(appointment.slot_id)
        if slot is not None:
            freed = slot.model_copy(deep=True)
            if freed.current_appointment_reference == appointment_reference:
                freed.current_appointment_reference = None
                if freed.slot_status == "booked":
                    freed.slot_status = "open"
            slot_after = freed.slot_status
            self.config.slots[slot.slot_id] = freed

        self.config.appointments[appointment_reference] = cancelled
        self._add_event(
            "appointment",
            appointment_reference,
            "cancelled",
            self.config.scheduler_id,
            reason_code=cancellation_reason_code,
            note=note,
            changed_fields=["status", "cancelled_at", "cancellation_reason_code"],
            prior_values={"status": "booked", "cancelled_at": None},
            new_values={
                "status": "cancelled",
                "cancelled_at": now_iso,
                "cancellation_reason_code": cancellation_reason_code,
            },
        )
        return {
            "appointment_reference": cancelled.appointment_reference,
            "status": cancelled.status,
            "cancelled_at": cancelled.cancelled_at,
            "cancelled_by": cancelled.cancelled_by,
            "cancellation_reason_code": cancelled.cancellation_reason_code,
            "cancellation_note": cancelled.cancellation_note,
            "referral_reference": cancelled.referral_reference,
            "slot_id": cancelled.slot_id,
            "slot_status_after": slot_after,
            "requires_scheduler_action": cancelled.requires_scheduler_action,
        }

    @tool
    def correct_appointment(
        self,
        appointment_reference: str,
        reason: str,
        referral_reference: Optional[str] = None,
        appointment_mode: Optional[str] = None,
        booking_note: Optional[str] = None,
    ) -> dict:
        """Fix a mistaken referral, appointment mode or note on a live booking.

        At least one of referral_reference, appointment_mode or booking_note must be supplied.
        A replacement referral must be recorded and active with no other live booking, and its
        person and household references are copied onto the booking; the preference basis is
        then re-read for that person. A corrected mode must equal the booked slot's own mode. The
        appointment reference, slot, start time and duration are never changed here: a
        different time needs reschedule_appointment. Prior values are kept in corrections.

        Args:
            appointment_reference: The live booking to correct, e.g. APT-2026-000123.
            reason: Why the correction is needed, e.g. wrong referral key taken from the call
                record.
            referral_reference: Replacement active CaseLink referral key.
            appointment_mode: Corrected mode, telephone or in_person; must match the booked
                slot's mode.
            booking_note: Replacement booking note.

        Returns:
            dict: appointment_reference, status, the current referral, person, household and
            mode, the note, correction_count, corrected_at, the corrections list and the
            preference_basis now in force; re-read with get_appointment.
        """
        if not isinstance(appointment_reference, str) or appointment_reference.strip() == "":
            return _err(
                "invalid_argument", "appointment_reference must be a non-empty string.",
                "appointment_reference",
            )
        if not _nonblank(reason):
            return _err("reason_required", "A non-empty reason is required.", "reason")
        if referral_reference is not None and (
            not isinstance(referral_reference, str) or referral_reference.strip() == ""
        ):
            return _err(
                "invalid_argument", "referral_reference must be a non-empty string.",
                "referral_reference",
            )
        if appointment_mode is not None and (
            not isinstance(appointment_mode, str)
            or appointment_mode not in APPOINTMENT_MODES
        ):
            return _err(
                "invalid_mode",
                f"appointment_mode must be one of {', '.join(APPOINTMENT_MODES)}.",
                "appointment_mode",
            )
        if booking_note is not None and not isinstance(booking_note, str):
            return _err("invalid_argument", "booking_note must be a string.", "booking_note")
        if referral_reference is None and appointment_mode is None and booking_note is None:
            return _err(
                "nothing_to_correct",
                "Supply at least one of referral_reference, appointment_mode or booking_note; a "
                "different slot or time is a reschedule, not a correction.",
                None,
            )
        appointment = self.config.appointments.get(appointment_reference)
        if appointment is None:
            return _err(
                "appointment_not_found",
                f"No appointment with reference {appointment_reference}.",
                "appointment_reference",
            )
        if appointment.status != "booked":
            return _err(
                "appointment_terminal",
                f"Appointment {appointment_reference} is already {appointment.status}; only a "
                f"booked appointment can be corrected.",
                "appointment_reference",
            )
        if appointment.requires_scheduler_action:
            return _err(
                "scheduler_action_required",
                f"Appointment {appointment_reference} must be cancelled, not corrected: "
                f"{appointment.action_required_reason}",
                "appointment_reference",
            )
        slot = self.config.slots.get(appointment.slot_id)
        if slot is None:
            return _err(
                "slot_not_found",
                f"Slot {appointment.slot_id} for appointment {appointment_reference} is missing "
                f"from inventory.",
                "appointment_reference",
            )

        changed_fields: List[str] = []
        prior_values: Dict[str, Optional[str]] = {}
        new_values: Dict[str, Optional[str]] = {}
        updated = appointment.model_copy(deep=True)
        rebasis = False

        if referral_reference is not None and referral_reference != appointment.referral_reference:
            referral = self.config.referrals.get(referral_reference)
            if referral is None:
                return _err(
                    "referral_not_found",
                    f"No referral snapshot recorded for reference {referral_reference}.",
                    "referral_reference",
                )
            if referral.referral_status != "active":
                return _err(
                    "referral_not_active",
                    f"Referral {referral_reference} is recorded as {referral.referral_status} at "
                    f"{referral.status_changed_at}; a correction cannot launder a non-active "
                    f"referral into a booking.",
                    "referral_reference",
                )
            other_live = self._live_appointment(referral_reference)
            if other_live is not None and other_live != appointment_reference:
                return _err(
                    "live_booking_exists",
                    f"Referral {referral_reference} already holds live booking {other_live}; "
                    f"cancel or reschedule it first.",
                    "referral_reference",
                )
            prior_values["referral_reference"] = appointment.referral_reference
            prior_values["person_reference"] = appointment.person_reference
            prior_values["household_reference"] = appointment.household_reference
            updated.referral_reference = referral.referral_reference
            updated.person_reference = referral.person_reference
            updated.household_reference = referral.household_reference
            updated.referral_status_at_booking = referral.referral_status
            new_values["referral_reference"] = referral.referral_reference
            new_values["person_reference"] = referral.person_reference
            new_values["household_reference"] = referral.household_reference
            changed_fields.extend(
                ["referral_reference", "person_reference", "household_reference"]
            )
            rebasis = True

        if appointment_mode is not None and appointment_mode != appointment.appointment_mode:
            if appointment_mode != slot.appointment_mode:
                return _err(
                    "slot_mode_incompatible",
                    f"Slot {slot.slot_id} is a {slot.appointment_mode} slot; reschedule into an "
                    f"{appointment_mode} slot instead of correcting the mode.",
                    "appointment_mode",
                )
            prior_values["appointment_mode"] = appointment.appointment_mode
            updated.appointment_mode = appointment_mode
            new_values["appointment_mode"] = appointment_mode
            changed_fields.append("appointment_mode")

        if booking_note is not None and booking_note != appointment.booking_note:
            prior_values["booking_note"] = appointment.booking_note
            updated.booking_note = booking_note
            new_values["booking_note"] = booking_note
            changed_fields.append("booking_note")

        if not changed_fields:
            return _err(
                "nothing_to_correct",
                f"The supplied values already match appointment {appointment_reference}; nothing "
                f"would change.",
                None,
            )

        rows = self._current_rows(updated.person_reference)
        if rebasis:
            basis_error = self._basis_error(rows, slot, updated.person_reference)
            if basis_error is not None:
                return basis_error
            _, basis = self._basis_for(updated.person_reference)
            if not basis:
                return _err(
                    "missing_contact_method",
                    f"No current PreferenceBook versions are recorded for "
                    f"{updated.person_reference}; record them before re-pointing the booking.",
                    "referral_reference",
                )
            updated.preference_basis = basis
            updated.basis_read_at = self._now_iso()
            updated.contact_channel_used = rows["contact_method"].value
            updated.callback_window_applied = (
                rows["callback_window"].value if "callback_window" in rows else None
            )
            updated.accessibility_required = (
                rows["accessibility"].value if "accessibility" in rows else None
            )
        elif updated.appointment_mode == "telephone":
            window = rows.get("callback_window")
            if window is None:
                return _err(
                    "missing_callback_window",
                    f"No current callback_window version is recorded for "
                    f"{updated.person_reference}; a telephone appointment needs a current "
                    f"callback window.",
                    "appointment_mode",
                )
            try:
                window_start, window_end = _parse_window(window.value)
            except ValueError:
                return _err(
                    "missing_callback_window",
                    f"The recorded callback_window {window.value!r} is not usable.",
                    "appointment_mode",
                )
            slot_time = datetime.fromisoformat(slot.starts_at_local).time()
            if not (window_start <= slot_time < window_end):
                return _err(
                    "outside_callback_window",
                    f"Slot {slot.slot_id} starts {slot_time.strftime('%H:%M')} local, outside the "
                    f"current callback window {window.value} for {updated.person_reference}.",
                    "appointment_mode",
                )

        now_iso = self._now_iso()
        updated.corrections.append(
            CorrectionEntry(
                corrected_at=now_iso,
                reason=reason,
                changed_fields=changed_fields,
                prior_values=prior_values,
                new_values=new_values,
            )
        )
        updated.correction_count = updated.correction_count + 1
        updated.corrected_at = now_iso
        self.config.appointments[appointment_reference] = updated
        self._add_event(
            "appointment",
            appointment_reference,
            "corrected",
            self.config.scheduler_id,
            note=reason,
            changed_fields=changed_fields,
            prior_values=prior_values,
            new_values=new_values,
        )
        return {
            "appointment_reference": updated.appointment_reference,
            "status": updated.status,
            "referral_reference": updated.referral_reference,
            "person_reference": updated.person_reference,
            "household_reference": updated.household_reference,
            "appointment_mode": updated.appointment_mode,
            "booking_note": updated.booking_note,
            "correction_count": updated.correction_count,
            "corrected_at": updated.corrected_at,
            "corrections": [c.model_dump() for c in updated.corrections],
            "preference_basis": [b.model_dump() for b in updated.preference_basis],
            "basis_read_at": updated.basis_read_at,
        }

    @tool
    def get_appointment(self, appointment_reference: str) -> dict:
        """Read one booking in full, the record the handling adviser and shift lead cite.

        Args:
            appointment_reference: Desk booking reference, e.g. APT-2026-000123.

        Returns:
            dict: the complete booking with sequence, referral, person and household
            references, slot instants, mode, status, the frozen preference_basis,
            requires_scheduler_action, reschedule links, cancellation fields and the
            corrections list, or an error with code appointment_not_found.
        """
        if not isinstance(appointment_reference, str):
            return _err(
                "invalid_argument", "appointment_reference must be a string.",
                "appointment_reference",
            )
        appointment = self.config.appointments.get(appointment_reference)
        if appointment is None:
            return _err(
                "appointment_not_found",
                f"No appointment with reference {appointment_reference}.",
                "appointment_reference",
            )
        return self._appointment_dict(appointment)

    @tool
    def list_appointments(
        self,
        referral_reference: Optional[str] = None,
        person_reference: Optional[str] = None,
        status: Optional[str] = None,
        from_local_date: Optional[str] = None,
        to_local_date: Optional[str] = None,
        appointment_mode: Optional[str] = None,
        adviser_id: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List bookings for the desk queue and for shift handover.

        Filters are optional and combined with AND; dates are inclusive local dates on the
        appointment's own start date.

        Args:
            referral_reference: CaseLink referral key, e.g. RF-2026-0451.
            person_reference: CaseLink person reference, e.g. PR-2026-0184.
            status: booked, rescheduled or cancelled.
            from_local_date: Earliest local appointment date, YYYY-MM-DD.
            to_local_date: Latest local appointment date, YYYY-MM-DD.
            appointment_mode: telephone or in_person.
            adviser_id: ADV-01 to ADV-06.
            page: 1-based page number; default 1.
            page_size: Items per page, 1-100; default 20.

        Returns:
            dict: items sorted by starts_at_utc then appointment_reference, each a summary with
            the appointment reference, status, slot instants, frozen callback_window_applied
            and accessibility_required, reschedule links and requires_scheduler_action, plus
            page, page_size and total.
        """
        for name, value in (
            ("referral_reference", referral_reference),
            ("person_reference", person_reference),
        ):
            if value is not None and not isinstance(value, str):
                return _err("invalid_argument", f"{name} must be a string.", name)
        if status is not None:
            if not isinstance(status, str) or status not in APPOINTMENT_STATUSES:
                return _err(
                    "invalid_status",
                    f"status must be one of {', '.join(APPOINTMENT_STATUSES)}.",
                    "status",
                )
        if appointment_mode is not None and (
            not isinstance(appointment_mode, str)
            or appointment_mode not in APPOINTMENT_MODES
        ):
            return _err(
                "invalid_mode",
                f"appointment_mode must be one of {', '.join(APPOINTMENT_MODES)}.",
                "appointment_mode",
            )
        if adviser_id is not None and (
            not isinstance(adviser_id, str) or adviser_id not in ADVISER_IDS
        ):
            return _err(
                "unknown_adviser",
                f"Unknown adviser_id {adviser_id!r}; expected one of {', '.join(ADVISER_IDS)}.",
                "adviser_id",
            )
        first: Optional[date] = None
        last: Optional[date] = None
        for name, value in (
            ("from_local_date", from_local_date),
            ("to_local_date", to_local_date),
        ):
            if value is None:
                continue
            if not isinstance(value, str):
                return _err("invalid_argument", f"{name} must be a string.", name)
            try:
                parsed_day = _parse_local_date(value)
            except (ValueError, TypeError):
                return _err(
                    "invalid_local_date",
                    f"{name} {value!r} must be a zero-padded YYYY-MM-DD date.",
                    name,
                )
            if name == "from_local_date":
                first = parsed_day
            else:
                last = parsed_day

        rows: List[tuple] = []
        for appt in self.config.appointments.values():
            if referral_reference is not None and appt.referral_reference != referral_reference:
                continue
            if person_reference is not None and appt.person_reference != person_reference:
                continue
            if status is not None and appt.status != status:
                continue
            if appointment_mode is not None and appt.appointment_mode != appointment_mode:
                continue
            if adviser_id is not None and appt.adviser_id != adviser_id:
                continue
            start_utc = _parse_instant(appt.starts_at_utc)
            local_day = _to_local(start_utc).date()
            if first is not None and local_day < first:
                continue
            if last is not None and local_day > last:
                continue
            rows.append(
                (
                    start_utc,
                    appt.appointment_reference,
                    {
                        "appointment_reference": appt.appointment_reference,
                        "sequence": appt.sequence,
                        "referral_reference": appt.referral_reference,
                        "person_reference": appt.person_reference,
                        "household_reference": appt.household_reference,
                        "slot_id": appt.slot_id,
                        "appointment_mode": appt.appointment_mode,
                        "starts_at_local": appt.starts_at_local,
                        "starts_at_utc": appt.starts_at_utc,
                        "ends_at_local": appt.ends_at_local,
                        "duration_minutes": appt.duration_minutes,
                        "time_zone": appt.time_zone,
                        "adviser_id": appt.adviser_id,
                        "status": appt.status,
                        "callback_window_applied": appt.callback_window_applied,
                        "accessibility_required": appt.accessibility_required,
                        "requires_scheduler_action": appt.requires_scheduler_action,
                        "replaces_appointment_reference": (
                            appt.replaces_appointment_reference
                        ),
                        "replaced_by_appointment_reference": (
                            appt.replaced_by_appointment_reference
                        ),
                        "cancellation_reason_code": appt.cancellation_reason_code,
                        "correction_count": appt.correction_count,
                    },
                )
            )
        rows.sort(key=lambda row: (row[0], row[1]))
        items = [row[2] for row in rows]
        paged = self._page(
            items,
            page if page is not None else 1,
            page_size if page_size is not None else 20,
        )
        if isinstance(paged, dict):
            return paged
        page_items, total, page_no, size = paged
        return {"items": page_items, "page": page_no, "page_size": size, "total": total}

    @tool
    def list_appointment_events(
        self,
        appointment_reference: Optional[str] = None,
        slot_id: Optional[str] = None,
        referral_reference: Optional[str] = None,
        person_reference: Optional[str] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> dict:
        """Read the append-only audit trail for one appointment, slot, referral or person.

        Supply exactly one subject. An unknown subject yields an empty items array.

        Args:
            appointment_reference: Booking whose events to read, e.g. APT-2026-000123.
            slot_id: Slot whose inventory events to read, e.g. SLOT-20260720-1530-01.
            referral_reference: Referral whose recorded peer status updates to read.
            person_reference: Person whose recorded preference-version intakes to read.
            page: 1-based page number; default 1.
            page_size: Items per page, 1-100; default 50.

        Returns:
            dict: items in append order with event_id, event_type, occurred_at, actor_id,
            reason_code, note, changed_fields, prior_values and new_values, plus page,
            page_size and total.
        """
        supplied = []
        for subject_type, value in (
            ("appointment", appointment_reference),
            ("slot", slot_id),
            ("referral", referral_reference),
            ("preference", person_reference),
        ):
            if value is None:
                continue
            if not isinstance(value, str):
                return _err(
                    "invalid_argument", f"{subject_type}_reference must be a string.", None
                )
            supplied.append((subject_type, value))
        if not supplied:
            return _err(
                "subject_required",
                "Supply one of appointment_reference, slot_id, referral_reference or "
                "person_reference.",
                None,
            )
        if len(supplied) > 1:
            return _err(
                "subject_ambiguous",
                "Supply only one subject: appointment_reference, slot_id, referral_reference or "
                "person_reference.",
                None,
            )
        subject_type, subject_reference = supplied[0]
        rows: List[tuple] = []
        for event in self.config.events.values():
            if (
                event.subject_type != subject_type
                or event.subject_reference != subject_reference
            ):
                continue
            rows.append((event.event_id, event.model_dump()))
        rows.sort(key=lambda row: row[0])
        items = [row[1] for row in rows]
        paged = self._page(
            items,
            page if page is not None else 1,
            page_size if page_size is not None else 50,
        )
        if isinstance(paged, dict):
            return paged
        page_items, total, page_no, size = paged
        return {"items": page_items, "page": page_no, "page_size": size, "total": total}


TOOL_CLASS = AppointmentDesk
