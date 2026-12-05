"""HandoverDesk - the Marquette Lofts building manager's key-release desk."""

from __future__ import annotations

import math
import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------- #
# Closed catalogs and window rules
# --------------------------------------------------------------------------- #

PROPERTY_NAME = "Marquette Lofts"
LOCAL_TIMEZONE = "America/Chicago"
WINDOW_MINUTES = 120
OFFICE_OPEN = time(8, 30)
OFFICE_CLOSE = time(17, 30)
EARLIEST_DAYS_BEFORE_LEASE_START = 7
CASE_YEAR = 2026

MIRROR_STATUSES = [
    "current",
    "superseded-by-newer-accepted-version",
    "superseded-by-correction",
]
APPOINTMENT_STATUSES = ["scheduled", "confirmed", "delayed", "revised", "withdrawn"]
KEY_RELEASE_STATUSES = ["confirmed", "delayed", "superseded", "withdrawn", "voided"]
DELAY_STATUSES = ["recorded", "corrected", "withdrawn"]
DELAY_REASON_CODES = [
    "outgoing_tenant_not_vacated",
    "unit_turnover_incomplete",
    "repairs_outstanding",
    "cleaning_outstanding",
    "keys_not_cut_or_not_verified",
    "building_access_or_elevator_unavailable",
    "documentation_incomplete",
    "other_with_note",
]
READINESS_ITEMS = [
    "unit_vacated_and_turned",
    "cleaning_complete",
    "repairs_complete",
    "keys_cut_and_verified",
    "fobs_and_mailbox_keys_ready",
    "loading_and_elevator_access_confirmed",
    "utilities_transferred",
]
WITHDRAWAL_REASON_CODES = [
    "household_withdrew",
    "unit_off_market",
    "duplicate_appointment",
    "recorded_in_error",
]
KEY_RELEASE_VOID_REASONS = [
    "wrong_tenancy_reference",
    "wrong_offer_version",
    "wrong_unit",
    "readiness_withdrawn",
    "other_with_note",
]

AUTHORING_POLICY = {
    "seed": [
        "/tenancy_mirrors",
        "/readiness_records",
        "/appointments",
        "/delays",
        "/key_releases",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/appointment_seq",
        "/readiness_seq",
        "/delay_seq",
        "/key_release_seq",
    ],
    "collections": {},
}

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


# --------------------------------------------------------------------------- #
# Calendar / clock helpers (America/Chicago, no external tz database)
# --------------------------------------------------------------------------- #

def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _chicago_offset_hours(local_naive: datetime) -> int:
    year = local_naive.year
    dst_start = datetime.combine(_nth_weekday(year, 3, 6, 2), time(2, 0))
    dst_end = datetime.combine(_nth_weekday(year, 11, 6, 1), time(2, 0))
    return -5 if dst_start <= local_naive < dst_end else -6


def _local_to_utc(local_naive: datetime) -> datetime:
    """Convert a naive America/Chicago wall clock reading to naive UTC."""
    return local_naive - timedelta(hours=_chicago_offset_hours(local_naive))


def _fmt_instant(value: datetime) -> str:
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_instant(value: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("an RFC 3339 date-time string is required.")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError(f"{value!r} carries no UTC offset.")
    return parsed.astimezone(timezone.utc)


def _parse_date(value: str) -> date:
    if not isinstance(value, str) or not DATE_RE.match(value):
        raise ValueError(f"{value!r} is not a calendar date in YYYY-MM-DD form.")
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError(f"{value!r} is not a calendar date in YYYY-MM-DD form.")
    return parsed


def _parse_hhmm(value: str) -> time:
    if not isinstance(value, str) or not TIME_RE.match(value):
        raise ValueError(f"{value!r} is not a 24-hour HH:MM local time.")
    return time(int(value[:2]), int(value[3:]))


# --------------------------------------------------------------------------- #
# Refusal / argument helpers
# --------------------------------------------------------------------------- #

def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _need_str(value, field: str) -> Optional[dict]:
    if not isinstance(value, str):
        return _error("invalid_argument", f"{field} must be a string.", field)
    return None


def _need_int(value, field: str) -> Optional[dict]:
    if isinstance(value, bool) or not isinstance(value, int):
        return _error("invalid_argument", f"{field} must be an integer.", field)
    return None


def _need_number(value, field: str) -> Optional[dict]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return _error("invalid_argument", f"{field} must be a number.", field)
    if not math.isfinite(float(value)):
        return _error("invalid_argument", f"{field} must be a finite number.", field)
    return None


# --------------------------------------------------------------------------- #
# State models
# --------------------------------------------------------------------------- #

class TenancyMirror(BaseModel):
    """One revision of the lettings negotiator's accepted tenancy standing."""

    tenancy_reference: str = Field(description="Opaque tenancy reference minted by OfferDesk.")
    mirror_revision_number: int = Field(ge=1, description="1-based revision counter for this tenancy.")
    mirror_status: Literal[
        "current",
        "superseded-by-newer-accepted-version",
        "superseded-by-correction",
    ] = Field(description="Standing of this mirror revision.")
    offer_reference: str = Field(description="Offer reference the accepted version belongs to.")
    accepted_version_number: int = Field(ge=1, description="Accepted offer version mirrored.")
    lease_start_date: str = Field(description="Lease start date (YYYY-MM-DD local) from the accepted version.")
    lease_end_date: str = Field(description="Lease end date (YYYY-MM-DD local) from the accepted version.")
    monthly_rent_usd: float = Field(description="Monthly rent echoed for reference only.")
    deposit_usd: float = Field(description="Security deposit echoed for reference only.")
    unit_code: str = Field(description="Unit the tenancy covers.")
    property_name: str = Field(description="Building name.")
    standing_as_of_utc: str = Field(description="Instant the standing was read at OfferDesk.")
    mirrored_at_utc: str = Field(description="Instant this revision was recorded locally.")
    correction_note: Optional[str] = Field(default=None, description="Operator note for a correction revision.")


class ReadinessItemOutcomes(BaseModel):
    """The seven closed readiness items for a unit check."""

    unit_vacated_and_turned: bool
    cleaning_complete: bool
    repairs_complete: bool
    keys_cut_and_verified: bool
    fobs_and_mailbox_keys_ready: bool
    loading_and_elevator_access_confirmed: bool
    utilities_transferred: bool


class BuildingReadinessRecord(BaseModel):
    """Dated evidence that the unit is releasable, bound to one appointment version."""

    readiness_reference: str
    appointment_reference: str
    appointment_version_number: int
    unit_code: str
    item_outcomes: ReadinessItemOutcomes
    readiness_status: Literal["ready", "not_ready"]
    evidence_note: Optional[str] = None
    record_status: Literal["active", "voided"] = "active"
    void_reason: Optional[str] = None
    checked_at_utc: str
    recorded_at_utc: str


class HandoverAppointment(BaseModel):
    """One version of the building manager's key-handover appointment."""

    appointment_reference: str
    appointment_version_number: int = Field(ge=1)
    is_current_version: bool
    tenancy_reference: str
    offer_reference: str
    offer_version_number: int = Field(ge=1)
    lease_start_date: str
    property_name: str
    unit_code: str
    appointment_date_local: str
    window_start_local: str
    window_end_local: str
    timezone: str
    starts_at_utc: str
    ends_at_utc: str
    access_note: str
    appointment_status: Literal["scheduled", "confirmed", "delayed", "revised", "withdrawn"]
    readiness_reference: Optional[str] = None
    key_release_reference: Optional[str] = None
    key_release_version_number: Optional[int] = None
    superseded_by_appointment_version: Optional[int] = None
    withdrawal_reason_code: Optional[str] = None
    withdrawal_note: Optional[str] = None
    correction_note: Optional[str] = None
    created_at_utc: str
    updated_at_utc: str


class DelayRecord(BaseModel):
    """Coded evidence that a key release slipped, with the revised two-hour window."""

    delay_reference: str
    appointment_reference: str
    appointment_version_number: int
    reason_code: str
    revised_date_local: str
    revised_window_start_local: str
    revised_window_end_local: str
    evidence_note: Optional[str] = None
    correction_note: Optional[str] = None
    delay_status: Literal["recorded", "corrected", "withdrawn"] = "recorded"
    reported_by: str
    reported_at_utc: str
    supersedes_delay_reference: Optional[str] = None
    restored_appointment_status: Optional[str] = None
    withdrawal_note: Optional[str] = None


class KeyRelease(BaseModel):
    """One version of the citable key release the mover reserves against."""

    key_release_reference: str
    key_release_version_number: int = Field(ge=1)
    appointment_reference: str
    appointment_version_number: int
    tenancy_reference: str
    offer_version_number: int
    property_name: str
    unit_code: str
    release_date_local: str
    window_start_local: str
    window_end_local: str
    timezone: str
    starts_at_utc: str
    ends_at_utc: str
    access_note: str
    key_set_description: str
    release_status: Literal["confirmed", "delayed", "superseded", "withdrawn", "voided"]
    issued_at_utc: str
    supersedes_key_release_version: Optional[int] = None
    void_reason: Optional[str] = None
    void_reason_note: Optional[str] = None


class MainModel(BaseModel):
    """Complete HandoverDesk state."""

    current_time: str = "2026-07-20T14:00:00+00:00"
    appointment_seq: int = 0
    readiness_seq: int = 0
    delay_seq: int = 0
    key_release_seq: int = 0
    tenancy_mirrors: Dict[str, TenancyMirror] = Field(default_factory=dict)
    readiness_records: Dict[str, BuildingReadinessRecord] = Field(default_factory=dict)
    appointments: Dict[str, HandoverAppointment] = Field(default_factory=dict)
    delays: Dict[str, DelayRecord] = Field(default_factory=dict)
    key_releases: Dict[str, KeyRelease] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    TenancyMirror,
    ReadinessItemOutcomes,
    BuildingReadinessRecord,
    HandoverAppointment,
    DelayRecord,
    KeyRelease,
    MainModel,
]


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the host cannot check on its own."""
    state = MainModel(**after)

    current_mirrors: Dict[str, TenancyMirror] = {}
    for mirror in state.tenancy_mirrors.values():
        if mirror.mirror_status == "current":
            if mirror.tenancy_reference in current_mirrors:
                raise ValueError(
                    f"tenancy {mirror.tenancy_reference} has more than one current mirror revision "
                    f"({current_mirrors[mirror.tenancy_reference].mirror_revision_number} and "
                    f"{mirror.mirror_revision_number}); mark the older revision superseded"
                )
            current_mirrors[mirror.tenancy_reference] = mirror
        if mirror.property_name != PROPERTY_NAME:
            raise ValueError(
                f"tenancy mirror {mirror.tenancy_reference} revision {mirror.mirror_revision_number} names "
                f"property {mirror.property_name!r}; this desk only serves {PROPERTY_NAME!r}"
            )

    current_appointments: Dict[str, HandoverAppointment] = {}
    appointment_versions = set()
    for appt in state.appointments.values():
        appointment_versions.add((appt.appointment_reference, appt.appointment_version_number))
        if appt.is_current_version:
            if appt.appointment_reference in current_appointments:
                raise ValueError(
                    f"appointment {appt.appointment_reference} has more than one current version "
                    f"({current_appointments[appt.appointment_reference].appointment_version_number} and "
                    f"{appt.appointment_version_number})"
                )
            current_appointments[appt.appointment_reference] = appt

    mirrored_versions = {
        (mirror.tenancy_reference, mirror.accepted_version_number) for mirror in state.tenancy_mirrors.values()
    }
    for appt in state.appointments.values():
        if (appt.tenancy_reference, appt.offer_version_number) not in mirrored_versions:
            raise ValueError(
                f"appointment {appt.appointment_reference} version {appt.appointment_version_number} cites "
                f"tenancy {appt.tenancy_reference} offer version {appt.offer_version_number}, which no mirror "
                f"revision records; add the matching tenancy mirror revision"
            )

    for record in state.readiness_records.values():
        if (record.appointment_reference, record.appointment_version_number) not in appointment_versions:
            raise ValueError(
                f"readiness record {record.readiness_reference} supports appointment "
                f"{record.appointment_reference} version {record.appointment_version_number}, which does not exist"
            )
        expected = "ready" if all(getattr(record.item_outcomes, item) for item in READINESS_ITEMS) else "not_ready"
        if record.readiness_status != expected:
            raise ValueError(
                f"readiness record {record.readiness_reference} has readiness_status "
                f"{record.readiness_status!r} but its item outcomes imply {expected!r}"
            )

    for delay in state.delays.values():
        if (delay.appointment_reference, delay.appointment_version_number) not in appointment_versions:
            raise ValueError(
                f"delay {delay.delay_reference} names appointment {delay.appointment_reference} version "
                f"{delay.appointment_version_number}, which does not exist"
            )
        if delay.reason_code not in DELAY_REASON_CODES:
            raise ValueError(
                f"delay {delay.delay_reference} uses reason_code {delay.reason_code!r}; accepted values are "
                f"{', '.join(DELAY_REASON_CODES)}"
            )

    citable_by_tenancy: Dict[str, str] = {}
    for release in state.key_releases.values():
        if (release.appointment_reference, release.appointment_version_number) not in appointment_versions:
            raise ValueError(
                f"key release {release.key_release_reference} version {release.key_release_version_number} names "
                f"appointment {release.appointment_reference} version {release.appointment_version_number}, "
                f"which does not exist"
            )
        if release.release_status != "confirmed":
            continue
        mirror = current_mirrors.get(release.tenancy_reference)
        if mirror is None:
            continue
        if mirror.accepted_version_number != release.offer_version_number:
            continue
        if release.tenancy_reference in citable_by_tenancy:
            raise ValueError(
                f"tenancy {release.tenancy_reference} would have two citable key releases "
                f"({citable_by_tenancy[release.tenancy_reference]} and {release.key_release_reference} version "
                f"{release.key_release_version_number}); supersede or void the earlier one"
            )
        citable_by_tenancy[release.tenancy_reference] = (
            f"{release.key_release_reference} version {release.key_release_version_number}"
        )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #

class HandoverDesk:
    """The Marquette Lofts building manager's key-release desk."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------------------- clock ---------------------------- #

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _now_str(self) -> str:
        return _fmt_instant(self._now())

    # --------------------------- lookups --------------------------- #

    def _mirror_revisions(self, tenancy_reference: str) -> List[TenancyMirror]:
        rows = [m for m in self.config.tenancy_mirrors.values() if m.tenancy_reference == tenancy_reference]
        rows.sort(key=lambda m: m.mirror_revision_number)
        return rows

    def _current_mirror(self, tenancy_reference: str) -> Optional[TenancyMirror]:
        rows = [m for m in self._mirror_revisions(tenancy_reference) if m.mirror_status == "current"]
        return rows[-1] if rows else None

    def _appointment_versions(self, appointment_reference: str) -> List[HandoverAppointment]:
        rows = [a for a in self.config.appointments.values() if a.appointment_reference == appointment_reference]
        rows.sort(key=lambda a: a.appointment_version_number)
        return rows

    def _current_appointment(self, appointment_reference: str) -> Optional[HandoverAppointment]:
        rows = [a for a in self._appointment_versions(appointment_reference) if a.is_current_version]
        return rows[-1] if rows else None

    def _appointment_refs(self) -> List[str]:
        return sorted({a.appointment_reference for a in self.config.appointments.values()})

    def _release_versions(self, key_release_reference: str) -> List[KeyRelease]:
        rows = [r for r in self.config.key_releases.values() if r.key_release_reference == key_release_reference]
        rows.sort(key=lambda r: r.key_release_version_number)
        return rows

    def _releases_for_appointment(self, appointment_reference: str) -> List[KeyRelease]:
        rows = [r for r in self.config.key_releases.values() if r.appointment_reference == appointment_reference]
        rows.sort(key=lambda r: (r.key_release_reference, r.key_release_version_number))
        return rows

    def _not_citable_reason(self, release: KeyRelease) -> Optional[str]:
        if release.release_status != "confirmed":
            return release.release_status
        mirror = self._current_mirror(release.tenancy_reference)
        if mirror is None:
            return "mirror_missing"
        if mirror.accepted_version_number != release.offer_version_number:
            return "stale_offer_version"
        return None

    def _citable_release(self, tenancy_reference: str) -> Optional[KeyRelease]:
        rows = [r for r in self.config.key_releases.values() if r.tenancy_reference == tenancy_reference]
        rows.sort(key=lambda r: (r.key_release_reference, r.key_release_version_number))
        for release in rows:
            if self._not_citable_reason(release) is None:
                return release
        return None

    def _delays_for(self, appointment_reference: str, version_number: Optional[int] = None) -> List[DelayRecord]:
        rows = [
            d
            for d in self.config.delays.values()
            if d.appointment_reference == appointment_reference
            and (version_number is None or d.appointment_version_number == version_number)
        ]
        rows.sort(key=lambda d: d.delay_reference)
        return rows

    def _live_delay(self, appointment_reference: str, version_number: int) -> Optional[DelayRecord]:
        rows = [
            d
            for d in self._delays_for(appointment_reference, version_number)
            if d.delay_status in ("recorded", "corrected")
        ]
        replaced = {d.supersedes_delay_reference for d in rows if d.supersedes_delay_reference}
        live = [d for d in rows if d.delay_reference not in replaced]
        return live[-1] if live else None

    def _mint(self, prefix: str, counter_field: str, taken) -> str:
        number = getattr(self.config, counter_field)
        while True:
            number += 1
            reference = f"{prefix}-{CASE_YEAR}-{number:04d}"
            if reference not in taken:
                break
        setattr(self.config, counter_field, number)
        return reference

    # ------------------------- validation -------------------------- #

    def _resolve_window(
        self,
        date_value,
        start_value,
        end_value,
        date_field: str,
        start_field: str,
        end_field: str,
        lease_start: Optional[date] = None,
        lease_end: Optional[date] = None,
        must_end_after: Optional[datetime] = None,
    ):
        for value, field in ((date_value, date_field), (start_value, start_field), (end_value, end_field)):
            error = _need_str(value, field)
            if error:
                return None, error
        try:
            local_date = _parse_date(date_value)
        except ValueError as exc:
            return None, _error("invalid_date", str(exc), date_field)
        try:
            start = _parse_hhmm(start_value)
        except ValueError as exc:
            return None, _error("invalid_time", str(exc), start_field)
        try:
            end = _parse_hhmm(end_value)
        except ValueError as exc:
            return None, _error("invalid_time", str(exc), end_field)

        start_dt = datetime.combine(local_date, start)
        end_dt = datetime.combine(local_date, end)
        if end_dt - start_dt != timedelta(minutes=WINDOW_MINUTES):
            return None, _error(
                "window_not_two_hours",
                f"The handover window must be exactly two hours; {start_value}-{end_value} was supplied.",
                end_field,
            )
        if start < OFFICE_OPEN or end > OFFICE_CLOSE:
            return None, _error(
                "window_outside_office_hours",
                f"The handover window must lie inside 08:30-17:30 local; {start_value}-{end_value} was supplied.",
                end_field,
            )
        if local_date.weekday() > 4:
            return None, _error(
                "date_not_weekday",
                f"The handover date {local_date.isoformat()} falls on a weekend; handovers run Monday to Friday.",
                date_field,
            )
        if lease_start is not None:
            earliest = lease_start - timedelta(days=EARLIEST_DAYS_BEFORE_LEASE_START)
            if local_date < earliest:
                return None, _error(
                    "date_outside_lease_window",
                    f"The handover date {local_date.isoformat()} is before {earliest.isoformat()}, the earliest "
                    f"date allowed for a lease starting {lease_start.isoformat()}.",
                    date_field,
                )
        if lease_end is not None and local_date > lease_end:
            return None, _error(
                "date_outside_lease_window",
                f"The handover date {local_date.isoformat()} is after the lease end {lease_end.isoformat()}.",
                date_field,
            )
        starts_at = _local_to_utc(start_dt)
        ends_at = _local_to_utc(end_dt)
        if must_end_after is not None and ends_at <= must_end_after.replace(tzinfo=None):
            return None, _error(
                "window_passed",
                f"The handover window ends at {_fmt_instant(ends_at)}, which is not after the current clock "
                f"{self.config.current_time}.",
                end_field,
            )
        return {
            "date_local": local_date.isoformat(),
            "window_start_local": start_value,
            "window_end_local": end_value,
            "starts_at_utc": _fmt_instant(starts_at),
            "ends_at_utc": _fmt_instant(ends_at),
        }, None

    @staticmethod
    def _page(items: List[dict], limit: int, offset: int) -> dict:
        return {"total": len(items), "offset": offset, "limit": limit, "items": items[offset:offset + limit]}

    def _page_args(self, limit, offset):
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 200:
            return None, None, _error("invalid_limit", "limit must be between 1 and 200.", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return None, None, _error("invalid_offset", "offset must be 0 or greater.", "offset")
        return limit, offset, None

    # ------------------------- serializers ------------------------- #

    @staticmethod
    def _mirror_row(mirror: TenancyMirror) -> dict:
        return {
            "tenancy_reference": mirror.tenancy_reference,
            "mirror_revision_number": mirror.mirror_revision_number,
            "mirror_status": mirror.mirror_status,
            "is_current": mirror.mirror_status == "current",
            "offer_reference": mirror.offer_reference,
            "accepted_version_number": mirror.accepted_version_number,
            "lease_start_date": mirror.lease_start_date,
            "lease_end_date": mirror.lease_end_date,
            "monthly_rent_usd": mirror.monthly_rent_usd,
            "deposit_usd": mirror.deposit_usd,
            "unit_code": mirror.unit_code,
            "property_name": mirror.property_name,
            "standing_as_of_utc": mirror.standing_as_of_utc,
            "mirrored_at_utc": mirror.mirrored_at_utc,
            "correction_note": mirror.correction_note,
        }

    @staticmethod
    def _readiness_row(record: BuildingReadinessRecord) -> dict:
        return {
            "readiness_reference": record.readiness_reference,
            "appointment_reference": record.appointment_reference,
            "appointment_version_number": record.appointment_version_number,
            "unit_code": record.unit_code,
            "item_outcomes": record.item_outcomes.model_dump(),
            "readiness_status": record.readiness_status,
            "record_status": record.record_status,
            "evidence_note": record.evidence_note,
            "checked_at_utc": record.checked_at_utc,
            "recorded_at_utc": record.recorded_at_utc,
            "void_reason": record.void_reason,
        }

    @staticmethod
    def _delay_row(delay: DelayRecord) -> dict:
        return {
            "delay_reference": delay.delay_reference,
            "appointment_reference": delay.appointment_reference,
            "appointment_version_number": delay.appointment_version_number,
            "reason_code": delay.reason_code,
            "delay_status": delay.delay_status,
            "revised_date_local": delay.revised_date_local,
            "revised_window_start_local": delay.revised_window_start_local,
            "revised_window_end_local": delay.revised_window_end_local,
            "evidence_note": delay.evidence_note,
            "correction_note": delay.correction_note,
            "reported_by": delay.reported_by,
            "reported_at_utc": delay.reported_at_utc,
            "supersedes_delay_reference": delay.supersedes_delay_reference,
            "restored_appointment_status": delay.restored_appointment_status,
            "withdrawal_note": delay.withdrawal_note,
        }

    def _release_row(self, release: KeyRelease) -> dict:
        row = {
            "key_release_reference": release.key_release_reference,
            "key_release_version_number": release.key_release_version_number,
            "appointment_reference": release.appointment_reference,
            "appointment_version_number": release.appointment_version_number,
            "tenancy_reference": release.tenancy_reference,
            "offer_version_number": release.offer_version_number,
            "property_name": release.property_name,
            "unit_code": release.unit_code,
            "release_date_local": release.release_date_local,
            "window_start_local": release.window_start_local,
            "window_end_local": release.window_end_local,
            "timezone": release.timezone,
            "starts_at_utc": release.starts_at_utc,
            "ends_at_utc": release.ends_at_utc,
            "access_note": release.access_note,
            "key_set_description": release.key_set_description,
            "release_status": release.release_status,
            "issued_at_utc": release.issued_at_utc,
            "supersedes_key_release_version": release.supersedes_key_release_version,
            "void_reason": release.void_reason,
            "void_reason_note": release.void_reason_note,
        }
        reason = self._not_citable_reason(release)
        row["citable"] = reason is None
        row["not_citable_reason"] = reason
        return row

    # ============================ tools ============================ #

    @tool
    def mirror_tenancy_reference(
        self,
        tenancy_reference: str,
        offer_reference: str,
        accepted_version_number: int,
        lease_start_date: str,
        lease_end_date: str,
        monthly_rent_usd: float,
        deposit_usd: float,
        unit_code: str,
        property_name: str,
        standing_as_of_utc: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
    ) -> dict:
        """Record the lettings negotiator's accepted tenancy standing as a mirror revision.

        The desk gates every handover action on this mirror. The first call creates revision 1;
        a later call must carry a strictly greater accepted version, which becomes current while
        the earlier revision is kept as superseded. A confirmed key release stops being citable
        as soon as a newer accepted version is mirrored.

        Args:
            tenancy_reference: Opaque tenancy reference minted by OfferDesk.
            offer_reference: Offer reference the accepted version belongs to.
            accepted_version_number: Numbered accepted offer version being mirrored.
            lease_start_date: Lease start date, YYYY-MM-DD local.
            lease_end_date: Lease end date, YYYY-MM-DD local.
            monthly_rent_usd: Monthly rent echoed from the accepted version, in USD.
            deposit_usd: Security deposit echoed from the accepted version, in USD.
            unit_code: Unit the tenancy covers, e.g. "4C".
            property_name: Building name; must be "Marquette Lofts".
            standing_as_of_utc: RFC 3339 instant the standing was read at OfferDesk; defaults to
                the current clock and may not be later than it.

        Returns:
            The new mirror revision with tenancy_reference, mirror_revision_number, mirror_status,
            accepted_version_number, unit_code, lease dates and amounts; read it back with
            list_tenancy_mirrors. Refusals use an error envelope.
        """
        for value, field in (
            (tenancy_reference, "tenancy_reference"),
            (offer_reference, "offer_reference"),
            (lease_start_date, "lease_start_date"),
            (lease_end_date, "lease_end_date"),
            (unit_code, "unit_code"),
            (property_name, "property_name"),
        ):
            error = _need_str(value, field)
            if error:
                return error
        error = _need_int(accepted_version_number, "accepted_version_number")
        if error:
            return error
        for value, field in ((monthly_rent_usd, "monthly_rent_usd"), (deposit_usd, "deposit_usd")):
            error = _need_number(value, field)
            if error:
                return error
        if accepted_version_number < 1:
            return _error(
                "invalid_argument",
                "accepted_version_number must be 1 or greater.",
                "accepted_version_number",
            )
        if property_name != PROPERTY_NAME:
            return _error(
                "invalid_property_name",
                f"This desk serves {PROPERTY_NAME!r} only; {property_name!r} was supplied.",
                "property_name",
            )
        try:
            lease_start = _parse_date(lease_start_date)
        except ValueError as exc:
            return _error("invalid_date", str(exc), "lease_start_date")
        try:
            lease_end = _parse_date(lease_end_date)
        except ValueError as exc:
            return _error("invalid_date", str(exc), "lease_end_date")
        if lease_start >= lease_end:
            return _error(
                "invalid_lease_window",
                f"lease_start_date {lease_start_date} must be before lease_end_date {lease_end_date}.",
                "lease_start_date",
            )
        if float(monthly_rent_usd) <= 0:
            return _error("invalid_amount", "monthly_rent_usd must be positive.", "monthly_rent_usd")
        if float(deposit_usd) <= 0:
            return _error("invalid_amount", "deposit_usd must be positive.", "deposit_usd")

        now = self._now()
        if standing_as_of_utc is None:
            standing_as_of = _fmt_instant(now)
        else:
            error = _need_str(standing_as_of_utc, "standing_as_of_utc")
            if error:
                return error
            try:
                parsed = _parse_instant(standing_as_of_utc)
            except ValueError as exc:
                return _error("invalid_date_time", str(exc), "standing_as_of_utc")
            if parsed > now:
                return _error(
                    "standing_in_future",
                    f"standing_as_of_utc {standing_as_of_utc} is later than the current clock "
                    f"{self.config.current_time}.",
                    "standing_as_of_utc",
                )
            standing_as_of = _fmt_instant(parsed)

        revisions = self._mirror_revisions(tenancy_reference)
        if revisions:
            highest = max(m.accepted_version_number for m in revisions)
            if accepted_version_number <= highest:
                return _error(
                    "mirror_version_not_newer",
                    f"accepted_version_number {accepted_version_number} is not newer than the mirrored version "
                    f"{highest}; use correct_tenancy_mirror to fix a transcription error.",
                    "accepted_version_number",
                )
            revision_number = max(m.mirror_revision_number for m in revisions) + 1
        else:
            revision_number = 1

        record = TenancyMirror(
            tenancy_reference=tenancy_reference,
            mirror_revision_number=revision_number,
            mirror_status="current",
            offer_reference=offer_reference,
            accepted_version_number=accepted_version_number,
            lease_start_date=lease_start_date,
            lease_end_date=lease_end_date,
            monthly_rent_usd=float(monthly_rent_usd),
            deposit_usd=float(deposit_usd),
            unit_code=unit_code,
            property_name=property_name,
            standing_as_of_utc=standing_as_of,
            mirrored_at_utc=_fmt_instant(now),
            correction_note=None,
        )
        for prior in revisions:
            if prior.mirror_status == "current":
                prior.mirror_status = "superseded-by-newer-accepted-version"
        self.config.tenancy_mirrors[f"{tenancy_reference}#{revision_number}"] = record
        return self._mirror_row(record)

    @tool
    def correct_tenancy_mirror(
        self,
        tenancy_reference: str,
        offer_reference: str,
        accepted_version_number: int,
        lease_start_date: str,
        lease_end_date: str,
        monthly_rent_usd: float,
        deposit_usd: float,
        unit_code: str,
        correction_note: str,
    ) -> dict:
        """Append a corrected mirror revision for an operator transcription error.

        Refused while a key release for the tenancy is still citable; void it first. The prior
        revision stays readable as superseded-by-correction, and scheduled or revised appointment
        versions of the tenancy are refreshed to the corrected unit, property and lease dates. Any
        active readiness record bound to a refreshed version whose unit no longer matches the
        corrected unit is voided as superseded_by_mirror_correction, so a fresh readiness check is
        required before the handover can be confirmed.

        Args:
            tenancy_reference: Tenancy whose current mirror revision is being corrected.
            offer_reference: Corrected OfferDesk offer reference.
            accepted_version_number: The accepted version the corrected mirror should carry.
            lease_start_date: Corrected lease start date, YYYY-MM-DD local.
            lease_end_date: Corrected lease end date, YYYY-MM-DD local.
            monthly_rent_usd: Corrected monthly rent in USD as read from the accepted version.
            deposit_usd: Corrected deposit in USD as read from the accepted version.
            unit_code: Corrected unit code, e.g. "4C".
            correction_note: What was wrong and what was corrected; stored and readable.

        Returns:
            The new mirror revision plus superseded_revision_number; read it back with
            list_tenancy_mirrors. Refusals use an error envelope.
        """
        for value, field in (
            (tenancy_reference, "tenancy_reference"),
            (offer_reference, "offer_reference"),
            (lease_start_date, "lease_start_date"),
            (lease_end_date, "lease_end_date"),
            (unit_code, "unit_code"),
            (correction_note, "correction_note"),
        ):
            error = _need_str(value, field)
            if error:
                return error
        error = _need_int(accepted_version_number, "accepted_version_number")
        if error:
            return error
        for value, field in ((monthly_rent_usd, "monthly_rent_usd"), (deposit_usd, "deposit_usd")):
            error = _need_number(value, field)
            if error:
                return error
        if accepted_version_number < 1:
            return _error(
                "invalid_argument",
                "accepted_version_number must be 1 or greater.",
                "accepted_version_number",
            )
        try:
            lease_start = _parse_date(lease_start_date)
        except ValueError as exc:
            return _error("invalid_date", str(exc), "lease_start_date")
        try:
            lease_end = _parse_date(lease_end_date)
        except ValueError as exc:
            return _error("invalid_date", str(exc), "lease_end_date")
        if lease_start >= lease_end:
            return _error(
                "invalid_lease_window",
                f"lease_start_date {lease_start_date} must be before lease_end_date {lease_end_date}.",
                "lease_start_date",
            )
        if float(monthly_rent_usd) <= 0:
            return _error("invalid_amount", "monthly_rent_usd must be positive.", "monthly_rent_usd")
        if float(deposit_usd) <= 0:
            return _error("invalid_amount", "deposit_usd must be positive.", "deposit_usd")

        current = self._current_mirror(tenancy_reference)
        if current is None:
            return _error(
                "tenancy_not_mirrored",
                f"No current tenancy mirror for {tenancy_reference}; record it with mirror_tenancy_reference first.",
                "tenancy_reference",
            )
        citable = self._citable_release(tenancy_reference)
        if citable is not None:
            return _error(
                "citable_key_release_exists",
                f"Key release {citable.key_release_reference} version {citable.key_release_version_number} is "
                f"citable for this tenancy; void it before correcting the mirror.",
                "tenancy_reference",
            )
        unchanged = (
            offer_reference == current.offer_reference
            and accepted_version_number == current.accepted_version_number
            and lease_start_date == current.lease_start_date
            and lease_end_date == current.lease_end_date
            and float(monthly_rent_usd) == current.monthly_rent_usd
            and float(deposit_usd) == current.deposit_usd
            and unit_code == current.unit_code
        )
        if unchanged:
            return _error(
                "mirror_unchanged",
                f"The supplied values match tenancy mirror {tenancy_reference} revision "
                f"{current.mirror_revision_number}; nothing to correct.",
                "tenancy_reference",
            )

        now = self._now_str()
        revision_number = max(m.mirror_revision_number for m in self._mirror_revisions(tenancy_reference)) + 1
        record = TenancyMirror(
            tenancy_reference=tenancy_reference,
            mirror_revision_number=revision_number,
            mirror_status="current",
            offer_reference=offer_reference,
            accepted_version_number=accepted_version_number,
            lease_start_date=lease_start_date,
            lease_end_date=lease_end_date,
            monthly_rent_usd=float(monthly_rent_usd),
            deposit_usd=float(deposit_usd),
            unit_code=unit_code,
            property_name=current.property_name,
            standing_as_of_utc=current.standing_as_of_utc,
            mirrored_at_utc=now,
            correction_note=correction_note,
        )
        current.mirror_status = "superseded-by-correction"
        refreshed = 0
        voided_readiness: List[str] = []
        for appt in self._appointment_versions_of_tenancy(tenancy_reference):
            if not appt.is_current_version or appt.appointment_status not in ("scheduled", "revised"):
                continue
            appt.unit_code = unit_code
            appt.property_name = current.property_name
            appt.lease_start_date = lease_start_date
            appt.updated_at_utc = now
            refreshed += 1
            for readiness in self.config.readiness_records.values():
                if (
                    readiness.appointment_reference != appt.appointment_reference
                    or readiness.appointment_version_number != appt.appointment_version_number
                    or readiness.record_status != "active"
                    or readiness.unit_code == unit_code
                ):
                    continue
                readiness.record_status = "voided"
                readiness.void_reason = (
                    f"superseded_by_mirror_correction: mirror revision {revision_number} corrected the unit "
                    f"from {readiness.unit_code} to {unit_code}; record a fresh readiness check"
                )
                voided_readiness.append(readiness.readiness_reference)
            if appt.readiness_reference in voided_readiness:
                appt.readiness_reference = None
        self.config.tenancy_mirrors[f"{tenancy_reference}#{revision_number}"] = record
        row = self._mirror_row(record)
        row["superseded_revision_number"] = current.mirror_revision_number
        row["refreshed_appointment_versions"] = refreshed
        row["voided_readiness_references"] = voided_readiness
        return row

    def _appointment_versions_of_tenancy(self, tenancy_reference: str) -> List[HandoverAppointment]:
        rows = [a for a in self.config.appointments.values() if a.tenancy_reference == tenancy_reference]
        rows.sort(key=lambda a: (a.appointment_reference, a.appointment_version_number))
        return rows

    @tool
    def list_tenancy_mirrors(
        self,
        tenancy_reference: Optional[str] = None,
        mirror_status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List mirrored tenancy revisions, newest first, with paging.

        Args:
            tenancy_reference: Restrict to one tenancy's revisions; omit to list all.
            mirror_status: One of current, superseded-by-newer-accepted-version,
                superseded-by-correction; omit for every status.
            limit: Page size, default 50, maximum 200.
            offset: Rows to skip, default 0.

        Returns:
            An object with total, offset, limit and items; each item is a mirror revision with
            is_current and citable_key_release_reference for the tenancy.
        """
        if tenancy_reference is not None:
            error = _need_str(tenancy_reference, "tenancy_reference")
            if error:
                return error
        if mirror_status is not None:
            error = _need_str(mirror_status, "mirror_status")
            if error:
                return error
            if mirror_status not in MIRROR_STATUSES:
                return _error(
                    "invalid_mirror_status",
                    f"mirror_status must be one of {', '.join(MIRROR_STATUSES)}.",
                    "mirror_status",
                )
        limit, offset, error = self._page_args(limit, offset)
        if error:
            return error
        rows = list(self.config.tenancy_mirrors.values())
        if tenancy_reference is not None:
            rows = [m for m in rows if m.tenancy_reference == tenancy_reference]
        if mirror_status is not None:
            rows = [m for m in rows if m.mirror_status == mirror_status]
        rows.sort(key=lambda m: (m.mirrored_at_utc, m.tenancy_reference, m.mirror_revision_number), reverse=True)
        items = []
        for mirror in rows:
            row = self._mirror_row(mirror)
            citable = self._citable_release(mirror.tenancy_reference)
            row["citable_key_release_reference"] = citable.key_release_reference if citable else None
            items.append(row)
        return self._page(items, limit, offset)

    # ---------------------- appointment helpers ---------------------- #

    @staticmethod
    def _appointment_row(appt: HandoverAppointment) -> dict:
        return {
            "appointment_reference": appt.appointment_reference,
            "appointment_version_number": appt.appointment_version_number,
            "is_current_version": appt.is_current_version,
            "tenancy_reference": appt.tenancy_reference,
            "offer_reference": appt.offer_reference,
            "offer_version_number": appt.offer_version_number,
            "lease_start_date": appt.lease_start_date,
            "property_name": appt.property_name,
            "unit_code": appt.unit_code,
            "appointment_date_local": appt.appointment_date_local,
            "window_start_local": appt.window_start_local,
            "window_end_local": appt.window_end_local,
            "timezone": appt.timezone,
            "starts_at_utc": appt.starts_at_utc,
            "ends_at_utc": appt.ends_at_utc,
            "access_note": appt.access_note,
            "appointment_status": appt.appointment_status,
            "readiness_reference": appt.readiness_reference,
            "key_release_reference": appt.key_release_reference,
            "key_release_version_number": appt.key_release_version_number,
            "superseded_by_appointment_version": appt.superseded_by_appointment_version,
            "withdrawal_reason_code": appt.withdrawal_reason_code,
            "withdrawal_note": appt.withdrawal_note,
            "correction_note": appt.correction_note,
            "created_at_utc": appt.created_at_utc,
            "updated_at_utc": appt.updated_at_utc,
        }

    def _is_stale(self, appt: HandoverAppointment) -> bool:
        mirror = self._current_mirror(appt.tenancy_reference)
        if mirror is None:
            return True
        return mirror.accepted_version_number != appt.offer_version_number

    def _require_current_version(self, appointment_reference: str, version_number: int):
        appt = self.config.appointments.get(f"{appointment_reference}#{version_number}")
        if appt is None:
            return None, _error(
                "appointment_not_found",
                f"No handover appointment {appointment_reference} version {version_number}.",
                "appointment_version_number",
            )
        if not appt.is_current_version:
            return None, _error(
                "appointment_version_not_current",
                f"Appointment {appointment_reference} version {version_number} is not the current version; read it "
                f"with get_handover_appointment to find the current one.",
                "appointment_version_number",
            )
        return appt, None

    def _ready_record(self, appointment_reference: str, version_number: int) -> Optional[BuildingReadinessRecord]:
        rows = [
            r
            for r in self.config.readiness_records.values()
            if r.appointment_reference == appointment_reference
            and r.appointment_version_number == version_number
            and r.record_status == "active"
            and r.readiness_status == "ready"
        ]
        rows.sort(key=lambda r: r.readiness_reference)
        return rows[-1] if rows else None

    @tool
    def schedule_handover(
        self,
        tenancy_reference: str,
        appointment_date_local: str,
        window_start_local: str,
        window_end_local: str,
        access_note: str,
    ) -> dict:
        """Open a key-handover appointment version 1 for a mirrored tenancy.

        The desk copies the offer reference, accepted version, unit, property and lease start
        from the tenancy's current mirror revision; the manager cannot supply those. The window
        must be exactly two hours, both ends inside 08:30-17:30 local, on a Monday-Friday date
        from 7 days before the lease start through the lease end, ending after the current clock.

        Args:
            tenancy_reference: Mirrored tenancy reference from mirror_tenancy_reference.
            appointment_date_local: Local handover date, YYYY-MM-DD, America/Chicago.
            window_start_local: Local window start, 24-hour HH:MM, at or after 08:30.
            window_end_local: Local window end, 24-hour HH:MM, exactly two hours after the start.
            access_note: Gate, loading, parking or elevator instructions handed to the mover.

        Returns:
            The new appointment version with appointment_reference, appointment_version_number,
            appointment_status "scheduled" and the UTC window instants; read it back with
            get_handover_appointment. Refusals use an error envelope.
        """
        for value, field in (
            (tenancy_reference, "tenancy_reference"),
            (appointment_date_local, "appointment_date_local"),
            (window_start_local, "window_start_local"),
            (window_end_local, "window_end_local"),
            (access_note, "access_note"),
        ):
            error = _need_str(value, field)
            if error:
                return error
        if not access_note.strip():
            return _error("invalid_argument", "access_note must not be blank.", "access_note")

        mirror = self._current_mirror(tenancy_reference)
        if mirror is None:
            return _error(
                "tenancy_not_mirrored",
                f"No current tenancy mirror for {tenancy_reference}; record the accepted standing with "
                f"mirror_tenancy_reference first.",
                "tenancy_reference",
            )

        existing = self._appointment_versions_of_tenancy(tenancy_reference)
        live = [a for a in existing if a.is_current_version and a.appointment_status != "withdrawn"]
        if live:
            appt = live[0]
            return _error(
                "appointment_already_open",
                f"Appointment {appt.appointment_reference} version {appt.appointment_version_number} is already "
                f"{appt.appointment_status} for this tenancy; revise, confirm or withdraw it instead of "
                f"scheduling a second one.",
                "tenancy_reference",
            )

        window, error = self._resolve_window(
            appointment_date_local,
            window_start_local,
            window_end_local,
            "appointment_date_local",
            "window_start_local",
            "window_end_local",
            lease_start=_parse_date(mirror.lease_start_date),
            lease_end=_parse_date(mirror.lease_end_date),
            must_end_after=self._now(),
        )
        if error:
            return error

        now = self._now_str()
        reference = self._mint("HA", "appointment_seq", set(self._appointment_refs()))
        appt = HandoverAppointment(
            appointment_reference=reference,
            appointment_version_number=1,
            is_current_version=True,
            tenancy_reference=mirror.tenancy_reference,
            offer_reference=mirror.offer_reference,
            offer_version_number=mirror.accepted_version_number,
            lease_start_date=mirror.lease_start_date,
            property_name=mirror.property_name,
            unit_code=mirror.unit_code,
            appointment_date_local=window["date_local"],
            window_start_local=window["window_start_local"],
            window_end_local=window["window_end_local"],
            timezone=LOCAL_TIMEZONE,
            starts_at_utc=window["starts_at_utc"],
            ends_at_utc=window["ends_at_utc"],
            access_note=access_note,
            appointment_status="scheduled",
            readiness_reference=None,
            key_release_reference=None,
            key_release_version_number=None,
            superseded_by_appointment_version=None,
            withdrawal_reason_code=None,
            withdrawal_note=None,
            correction_note=None,
            created_at_utc=now,
            updated_at_utc=now,
        )
        self.config.appointments[f"{reference}#1"] = appt
        return self._appointment_row(appt)

    @tool
    def record_building_readiness(
        self,
        appointment_reference: str,
        appointment_version_number: int,
        item_outcomes: Dict[str, bool],
        evidence_note: Optional[str] = None,
    ) -> dict:
        """Record dated unit-readiness evidence bound to one exact appointment version.

        All seven catalog readiness items must be supplied as booleans; readiness_status is
        derived (ready only when every item is true). The record is bound to the version it
        supports, and any earlier active record for that same version is voided as
        superseded_by_newer_check. Only a scheduled or revised version accepts a new check.

        Args:
            appointment_reference: Appointment the evidence supports.
            appointment_version_number: The exact current version this check supports.
            item_outcomes: Boolean for each of unit_vacated_and_turned, cleaning_complete,
                repairs_complete, keys_cut_and_verified, fobs_and_mailbox_keys_ready,
                loading_and_elevator_access_confirmed, utilities_transferred.
            evidence_note: Optional note on what was observed; not used by any gate.

        Returns:
            The readiness record with readiness_reference, readiness_status, record_status and
            checked_at_utc; pass the reference on through confirm_handover. Refusals use an
            error envelope.
        """
        error = _need_str(appointment_reference, "appointment_reference")
        if error:
            return error
        error = _need_int(appointment_version_number, "appointment_version_number")
        if error:
            return error
        if evidence_note is not None:
            error = _need_str(evidence_note, "evidence_note")
            if error:
                return error
        if not isinstance(item_outcomes, dict):
            return _error("invalid_argument", "item_outcomes must be an object of booleans.", "item_outcomes")
        missing = [item for item in READINESS_ITEMS if item not in item_outcomes]
        if missing:
            return _error(
                "readiness_items_missing",
                f"item_outcomes is missing {', '.join(missing)}; all seven catalog items are required.",
                "item_outcomes",
            )
        extra = [key for key in item_outcomes if key not in READINESS_ITEMS]
        if extra:
            return _error(
                "readiness_item_unknown",
                f"item_outcomes contains {', '.join(sorted(extra))}, which is not in the readiness catalog.",
                "item_outcomes",
            )
        for item in READINESS_ITEMS:
            if not isinstance(item_outcomes[item], bool):
                return _error(
                    "invalid_argument",
                    f"item_outcomes.{item} must be true or false.",
                    f"item_outcomes.{item}",
                )

        appt, error = self._require_current_version(appointment_reference, appointment_version_number)
        if error:
            return error
        if appt.appointment_status not in ("scheduled", "revised"):
            return _error(
                "appointment_not_schedulable",
                f"Readiness can only be recorded against a scheduled or revised appointment version; "
                f"{appointment_reference} version {appointment_version_number} is {appt.appointment_status}.",
                "appointment_version_number",
            )

        now = self._now_str()
        for prior in self.config.readiness_records.values():
            if (
                prior.appointment_reference == appointment_reference
                and prior.appointment_version_number == appointment_version_number
                and prior.record_status == "active"
            ):
                prior.record_status = "voided"
                prior.void_reason = "superseded_by_newer_check"

        reference = self._mint("RDY", "readiness_seq", set(self.config.readiness_records.keys()))
        status = "ready" if all(item_outcomes[item] for item in READINESS_ITEMS) else "not_ready"
        record = BuildingReadinessRecord(
            readiness_reference=reference,
            appointment_reference=appointment_reference,
            appointment_version_number=appointment_version_number,
            unit_code=appt.unit_code,
            item_outcomes=ReadinessItemOutcomes(**{item: item_outcomes[item] for item in READINESS_ITEMS}),
            readiness_status=status,
            evidence_note=evidence_note,
            record_status="active",
            void_reason=None,
            checked_at_utc=now,
            recorded_at_utc=now,
        )
        self.config.readiness_records[reference] = record
        return self._readiness_row(record)

    @tool
    def void_readiness_record(self, readiness_reference: str, void_reason: str) -> dict:
        """Retire an active readiness record that no longer holds.

        Refused while the record authorized a citable key release; void that release first.
        The record stays readable with record_status "voided" and the supplied reason.

        Args:
            readiness_reference: Readiness record to retire, from record_building_readiness.
            void_reason: Why the evidence no longer holds; stored and readable.

        Returns:
            The voided record with readiness_reference, record_status, void_reason and its
            appointment binding. Refusals use an error envelope.
        """
        error = _need_str(readiness_reference, "readiness_reference")
        if error:
            return error
        error = _need_str(void_reason, "void_reason")
        if error:
            return error
        if not void_reason.strip():
            return _error("invalid_argument", "void_reason must not be blank.", "void_reason")
        record = self.config.readiness_records.get(readiness_reference)
        if record is None:
            return _error(
                "readiness_not_found",
                f"No readiness record {readiness_reference}.",
                "readiness_reference",
            )
        if record.record_status == "voided":
            return _error(
                "readiness_already_voided",
                f"Readiness record {readiness_reference} is already voided.",
                "readiness_reference",
            )
        appt = self.config.appointments.get(f"{record.appointment_reference}#{record.appointment_version_number}")
        if appt is not None and appt.readiness_reference == readiness_reference:
            citable = self._citable_release(appt.tenancy_reference)
            if citable is not None:
                return _error(
                    "readiness_supports_citable_release",
                    f"This readiness record authorized key release {citable.key_release_reference} version "
                    f"{citable.key_release_version_number}, which is still citable for {appt.tenancy_reference}; "
                    f"void the release first.",
                    "readiness_reference",
                )
        record.record_status = "voided"
        record.void_reason = void_reason
        return self._readiness_row(record)

    @tool
    def confirm_handover(
        self,
        appointment_reference: str,
        appointment_version_number: int,
        key_set_description: str,
    ) -> dict:
        """Confirm a handover window and issue the numbered key release the mover cites.

        Confirmation requires a current appointment version whose cited offer version still
        matches the tenancy's current mirror accepted version, an active ready readiness record
        bound to that exact version and covering the same unit, and a window that has not already
        ended. On success the
        desk issues the next key-release version for the appointment as confirmed and marks any
        earlier version superseded.

        Args:
            appointment_reference: Appointment to confirm.
            appointment_version_number: Current version being confirmed; a non-current version is refused.
            key_set_description: What the household receives, e.g. "2 unit keys, 1 mailbox key, 1 building fob".

        Returns:
            An object with appointment and key_release; key_release carries key_release_reference,
            key_release_version_number, the local date and two-hour window, unit and access note.
            Refusals use an error envelope.
        """
        error = _need_str(appointment_reference, "appointment_reference")
        if error:
            return error
        error = _need_int(appointment_version_number, "appointment_version_number")
        if error:
            return error
        error = _need_str(key_set_description, "key_set_description")
        if error:
            return error
        if not key_set_description.strip():
            return _error("invalid_argument", "key_set_description must not be blank.", "key_set_description")

        appt, error = self._require_current_version(appointment_reference, appointment_version_number)
        if error:
            return error
        if appt.appointment_status == "confirmed":
            return _error(
                "appointment_already_confirmed",
                f"Appointment {appointment_reference} version {appointment_version_number} is already confirmed.",
                "appointment_version_number",
            )
        if appt.appointment_status not in ("scheduled", "revised"):
            return _error(
                "appointment_not_confirmable",
                f"Appointment {appointment_reference} version {appointment_version_number} is "
                f"{appt.appointment_status}; only a scheduled or revised version can be confirmed.",
                "appointment_version_number",
            )

        mirror = self._current_mirror(appt.tenancy_reference)
        if mirror is None:
            return _error(
                "tenancy_not_mirrored",
                f"No current tenancy mirror for {appt.tenancy_reference}; record the accepted standing first.",
                "appointment_reference",
            )
        if mirror.accepted_version_number != appt.offer_version_number:
            return _error(
                "stale_offer_version",
                f"Appointment {appointment_reference} version {appointment_version_number} cites accepted offer "
                f"version {appt.offer_version_number} but the mirror now names version "
                f"{mirror.accepted_version_number}; revise the appointment first.",
                "appointment_version_number",
            )

        readiness = self._ready_record(appointment_reference, appointment_version_number)
        if readiness is None:
            return _error(
                "readiness_not_ready",
                f"No active ready readiness record is bound to appointment {appointment_reference} version "
                f"{appointment_version_number}.",
                "appointment_version_number",
            )
        if readiness.unit_code != appt.unit_code:
            return _error(
                "readiness_unit_mismatch",
                f"Readiness record {readiness.readiness_reference} covers unit {readiness.unit_code} but "
                f"appointment {appointment_reference} version {appointment_version_number} releases unit "
                f"{appt.unit_code}; record a fresh readiness check for the current unit.",
                "appointment_version_number",
            )

        now = self._now()
        if _parse_instant(appt.ends_at_utc) <= now:
            return _error(
                "window_passed",
                f"The handover window ended at {appt.ends_at_utc}; the current clock is {self.config.current_time}.",
                "appointment_version_number",
            )

        releases = self._releases_for_appointment(appointment_reference)
        if releases:
            release_reference = releases[0].key_release_reference
            next_version = max(r.key_release_version_number for r in releases) + 1
        else:
            taken = {r.key_release_reference for r in self.config.key_releases.values()}
            release_reference = self._mint("KR", "key_release_seq", taken)
            next_version = 1
        supersedes = next_version - 1 if next_version > 1 else None
        now_str = self._now_str()
        for prior in releases:
            if prior.release_status in ("confirmed", "delayed"):
                prior.release_status = "superseded"
        release = KeyRelease(
            key_release_reference=release_reference,
            key_release_version_number=next_version,
            appointment_reference=appt.appointment_reference,
            appointment_version_number=appt.appointment_version_number,
            tenancy_reference=appt.tenancy_reference,
            offer_version_number=appt.offer_version_number,
            property_name=appt.property_name,
            unit_code=appt.unit_code,
            release_date_local=appt.appointment_date_local,
            window_start_local=appt.window_start_local,
            window_end_local=appt.window_end_local,
            timezone=appt.timezone,
            starts_at_utc=appt.starts_at_utc,
            ends_at_utc=appt.ends_at_utc,
            access_note=appt.access_note,
            key_set_description=key_set_description,
            release_status="confirmed",
            issued_at_utc=now_str,
            supersedes_key_release_version=supersedes,
            void_reason=None,
            void_reason_note=None,
        )
        appt.appointment_status = "confirmed"
        appt.readiness_reference = readiness.readiness_reference
        appt.key_release_reference = release_reference
        appt.key_release_version_number = next_version
        appt.updated_at_utc = now_str
        self.config.key_releases[f"{release_reference}#{next_version}"] = release
        appointment_row = self._appointment_row(appt)
        return {"appointment": appointment_row, "key_release": self._release_row(release)}

    @tool
    def correct_handover_appointment(
        self,
        appointment_reference: str,
        appointment_version_number: int,
        correction_note: str,
        appointment_date_local: Optional[str] = None,
        window_start_local: Optional[str] = None,
        window_end_local: Optional[str] = None,
        access_note: Optional[str] = None,
    ) -> dict:
        """Correct a wrong date, window or access note on an unconfirmed handover.

        Only a current scheduled or revised version can be corrected; a confirmed handover must
        first have its key release voided. Omitted fields keep their current values. The same
        two-hour 08:30-17:30 Monday-Friday and lease-window rules apply, and at least one supplied
        value must differ. Unit and cited offer version are not correctable here.

        Args:
            appointment_reference: Appointment to correct.
            appointment_version_number: Current version being corrected.
            correction_note: What was wrong and what was corrected; stored and readable.
            appointment_date_local: Corrected local date YYYY-MM-DD; omit to keep the current date.
            window_start_local: Corrected local start HH:MM; omit to keep the current start.
            window_end_local: Corrected local end HH:MM, exactly two hours after the start.
            access_note: Corrected access instructions; omit to keep the current note.

        Returns:
            The corrected appointment version with its local date, window, UTC instants, access
            note and updated_at_utc. Refusals use an error envelope.
        """
        error = _need_str(appointment_reference, "appointment_reference")
        if error:
            return error
        error = _need_int(appointment_version_number, "appointment_version_number")
        if error:
            return error
        error = _need_str(correction_note, "correction_note")
        if error:
            return error
        if not correction_note.strip():
            return _error("invalid_argument", "correction_note must not be blank.", "correction_note")
        for value, field in (
            (appointment_date_local, "appointment_date_local"),
            (window_start_local, "window_start_local"),
            (window_end_local, "window_end_local"),
            (access_note, "access_note"),
        ):
            if value is not None:
                error = _need_str(value, field)
                if error:
                    return error

        appt, error = self._require_current_version(appointment_reference, appointment_version_number)
        if error:
            return error
        if appt.appointment_status not in ("scheduled", "revised"):
            return _error(
                "appointment_not_correctable",
                f"Appointment {appointment_reference} version {appointment_version_number} is "
                f"{appt.appointment_status}; only a scheduled or revised version can be corrected in place. "
                f"Void the key release first when a release is live.",
                "appointment_version_number",
            )

        new_date = appointment_date_local if appointment_date_local is not None else appt.appointment_date_local
        new_start = window_start_local if window_start_local is not None else appt.window_start_local
        new_end = window_end_local if window_end_local is not None else appt.window_end_local
        new_note = access_note if access_note is not None else appt.access_note
        if not new_note.strip():
            return _error("invalid_argument", "access_note must not be blank.", "access_note")
        if (
            new_date == appt.appointment_date_local
            and new_start == appt.window_start_local
            and new_end == appt.window_end_local
            and new_note == appt.access_note
        ):
            return _error(
                "nothing_to_correct",
                "The supplied values match the current appointment version; nothing to correct.",
                "appointment_reference",
            )

        mirror = self._current_mirror(appt.tenancy_reference)
        lease_start = _parse_date(appt.lease_start_date)
        lease_end = _parse_date(mirror.lease_end_date) if mirror else None
        window, error = self._resolve_window(
            new_date,
            new_start,
            new_end,
            "appointment_date_local",
            "window_start_local",
            "window_end_local",
            lease_start=lease_start,
            lease_end=lease_end,
            must_end_after=self._now(),
        )
        if error:
            return error

        appt.appointment_date_local = window["date_local"]
        appt.window_start_local = window["window_start_local"]
        appt.window_end_local = window["window_end_local"]
        appt.starts_at_utc = window["starts_at_utc"]
        appt.ends_at_utc = window["ends_at_utc"]
        appt.access_note = new_note
        appt.correction_note = correction_note
        appt.updated_at_utc = self._now_str()
        return self._appointment_row(appt)

    # --------------------------- delays --------------------------- #

    def _validate_delay_inputs(self, reason_code, revised_date, revised_start, revised_end, evidence_note):
        error = _need_str(reason_code, "reason_code")
        if error:
            return error
        if reason_code not in DELAY_REASON_CODES:
            return _error(
                "invalid_reason_code",
                f"reason_code {reason_code!r} is not in the delay catalog: {', '.join(DELAY_REASON_CODES)}.",
                "reason_code",
            )
        if evidence_note is not None:
            error = _need_str(evidence_note, "evidence_note")
            if error:
                return error
        if reason_code == "other_with_note" and not (evidence_note and evidence_note.strip()):
            return _error(
                "evidence_note_required",
                "evidence_note is required when reason_code is other_with_note.",
                "evidence_note",
            )
        window, error = self._resolve_window(
            revised_date,
            revised_start,
            revised_end,
            "revised_date_local",
            "revised_window_start_local",
            "revised_window_end_local",
            must_end_after=self._now(),
        )
        if error:
            return error
        return window

    @tool
    def record_handover_delay(
        self,
        appointment_reference: str,
        appointment_version_number: int,
        reason_code: str,
        revised_date_local: str,
        revised_window_start_local: str,
        revised_window_end_local: str,
        reported_by: str,
        evidence_note: Optional[str] = None,
    ) -> dict:
        """Record that a live key release slipped, with a coded reason and a revised window.

        Requires the current confirmed or revised version and a clock before that version's
        window end. The delay sets the appointment to delayed and its live release to delayed so
        the standing gate stops citing it, and changes no lease date, rent or deposit. The revised
        window obeys the two-hour 08:30-17:30 Monday-Friday rule and ends after the current clock.
        One live delay per version; correct rather than re-record.

        Args:
            appointment_reference: Appointment whose key release slipped.
            appointment_version_number: Current confirmed or revised version.
            reason_code: One of outgoing_tenant_not_vacated, unit_turnover_incomplete,
                repairs_outstanding, cleaning_outstanding, keys_not_cut_or_not_verified,
                building_access_or_elevator_unavailable, documentation_incomplete, other_with_note.
            revised_date_local: Revised local handover date, YYYY-MM-DD.
            revised_window_start_local: Revised local start, 24-hour HH:MM.
            revised_window_end_local: Revised local end, exactly two hours after the start.
            reported_by: Name of the building manager recording the delay.
            evidence_note: What the manager observed; required when reason_code is other_with_note.

        Returns:
            The delay record with delay_reference, reason_code, revised window, delay_status and the
            appointment's new delayed status plus the retired key-release status. Refusals use an
            error envelope.
        """
        for value, field in (
            (appointment_reference, "appointment_reference"),
            (reported_by, "reported_by"),
        ):
            error = _need_str(value, field)
            if error:
                return error
        error = _need_int(appointment_version_number, "appointment_version_number")
        if error:
            return error
        if not reported_by.strip():
            return _error("invalid_argument", "reported_by must not be blank.", "reported_by")
        window = self._validate_delay_inputs(
            reason_code,
            revised_date_local,
            revised_window_start_local,
            revised_window_end_local,
            evidence_note,
        )
        if isinstance(window, dict) and "error" in window:
            return window

        appt, error = self._require_current_version(appointment_reference, appointment_version_number)
        if error:
            return error
        if appt.appointment_status not in ("confirmed", "revised"):
            return _error(
                "appointment_not_delayable",
                f"A delay needs a confirmed or revised appointment version; {appointment_reference} version "
                f"{appointment_version_number} is {appt.appointment_status}.",
                "appointment_version_number",
            )
        now = self._now()
        if now >= _parse_instant(appt.ends_at_utc):
            return _error(
                "delay_window_passed",
                f"The handover window ended at {appt.ends_at_utc}; a delay cannot be recorded after it.",
                "appointment_version_number",
            )
        if self._live_delay(appointment_reference, appointment_version_number) is not None:
            return _error(
                "delay_already_recorded",
                f"Appointment {appointment_reference} version {appointment_version_number} already has a live "
                f"delay; use correct_handover_delay instead of recording a second one.",
                "appointment_version_number",
            )

        now_str = self._now_str()
        reference = self._mint("DLY", "delay_seq", set(self.config.delays.keys()))
        record = DelayRecord(
            delay_reference=reference,
            appointment_reference=appointment_reference,
            appointment_version_number=appointment_version_number,
            reason_code=reason_code,
            revised_date_local=window["date_local"],
            revised_window_start_local=window["window_start_local"],
            revised_window_end_local=window["window_end_local"],
            evidence_note=evidence_note,
            correction_note=None,
            delay_status="recorded",
            reported_by=reported_by,
            reported_at_utc=now_str,
            supersedes_delay_reference=None,
            restored_appointment_status=None,
            withdrawal_note=None,
        )
        appt.appointment_status = "delayed"
        appt.updated_at_utc = now_str
        release = None
        if appt.key_release_reference and appt.key_release_version_number:
            release = self.config.key_releases.get(
                f"{appt.key_release_reference}#{appt.key_release_version_number}"
            )
            if release is not None and release.release_status == "confirmed":
                release.release_status = "delayed"
        self.config.delays[reference] = record
        row = self._delay_row(record)
        row["appointment_status"] = appt.appointment_status
        row["key_release_reference"] = appt.key_release_reference
        row["key_release_version_number"] = appt.key_release_version_number
        row["key_release_status"] = release.release_status if release is not None else None
        return row

    @tool
    def correct_handover_delay(
        self,
        delay_reference: str,
        correction_note: str,
        reason_code: Optional[str] = None,
        revised_date_local: Optional[str] = None,
        revised_window_start_local: Optional[str] = None,
        revised_window_end_local: Optional[str] = None,
        evidence_note: Optional[str] = None,
    ) -> dict:
        """Correct a live delay's reason code, revised window or note, keeping the original readable.

        The live recorded or corrected delay stays readable as superseded by a new corrected
        record; the appointment stays delayed and the release stays non-citable. Omitted fields
        keep their current values, and the revised window keeps the two-hour 08:30-17:30
        Monday-Friday rule. No lease term changes.

        Args:
            delay_reference: The live delay record being corrected.
            correction_note: What was wrong and what was corrected; stored on the new record.
            reason_code: Corrected reason code from the delay catalog; omit to keep the current code.
            revised_date_local: Corrected revised local date YYYY-MM-DD; omit to keep the current date.
            revised_window_start_local: Corrected revised start HH:MM; omit to keep the current start.
            revised_window_end_local: Corrected revised end HH:MM; omit to keep the current end.
            evidence_note: Corrected observation note; required when the reason code is other_with_note.

        Returns:
            The new corrected delay record with delay_reference, supersedes_delay_reference, the
            revised window and the appointment's delayed status. Refusals use an error envelope.
        """
        error = _need_str(delay_reference, "delay_reference")
        if error:
            return error
        error = _need_str(correction_note, "correction_note")
        if error:
            return error
        if not correction_note.strip():
            return _error("invalid_argument", "correction_note must not be blank.", "correction_note")
        for value, field in (
            (reason_code, "reason_code"),
            (revised_date_local, "revised_date_local"),
            (revised_window_start_local, "revised_window_start_local"),
            (revised_window_end_local, "revised_window_end_local"),
            (evidence_note, "evidence_note"),
        ):
            if value is not None:
                error = _need_str(value, field)
                if error:
                    return error
        prior = self.config.delays.get(delay_reference)
        if prior is None:
            return _error("delay_not_found", f"No delay record {delay_reference}.", "delay_reference")
        if prior.delay_status == "withdrawn":
            return _error(
                "delay_not_correctable",
                f"Delay {delay_reference} is withdrawn and cannot be corrected.",
                "delay_reference",
            )
        live = self._live_delay(prior.appointment_reference, prior.appointment_version_number)
        if live is None or live.delay_reference != delay_reference:
            return _error(
                "delay_superseded",
                f"Delay {delay_reference} is no longer the live delay for appointment {prior.appointment_reference} "
                f"version {prior.appointment_version_number}; correct {live.delay_reference if live else 'nothing'} "
                f"instead.",
                "delay_reference",
            )
        prior_version = self.config.appointments.get(
            f"{prior.appointment_reference}#{prior.appointment_version_number}"
        )
        if prior_version is None or not prior_version.is_current_version:
            return _error(
                "appointment_version_not_current",
                f"Appointment {prior.appointment_reference} version {prior.appointment_version_number} is not the "
                f"current version; its delay can no longer be corrected.",
                "delay_reference",
            )

        new_reason = reason_code if reason_code is not None else prior.reason_code
        new_date = revised_date_local if revised_date_local is not None else prior.revised_date_local
        new_start = (
            revised_window_start_local
            if revised_window_start_local is not None
            else prior.revised_window_start_local
        )
        new_end = (
            revised_window_end_local
            if revised_window_end_local is not None
            else prior.revised_window_end_local
        )
        new_note = evidence_note if evidence_note is not None else prior.evidence_note
        if (
            new_reason == prior.reason_code
            and new_date == prior.revised_date_local
            and new_start == prior.revised_window_start_local
            and new_end == prior.revised_window_end_local
            and new_note == prior.evidence_note
        ):
            return _error(
                "nothing_to_correct",
                f"The supplied values match delay {delay_reference}; nothing to correct.",
                "delay_reference",
            )
        window = self._validate_delay_inputs(new_reason, new_date, new_start, new_end, new_note)
        if isinstance(window, dict) and "error" in window:
            return window

        now_str = self._now_str()
        reference = self._mint("DLY", "delay_seq", set(self.config.delays.keys()))
        record = DelayRecord(
            delay_reference=reference,
            appointment_reference=prior.appointment_reference,
            appointment_version_number=prior.appointment_version_number,
            reason_code=new_reason,
            revised_date_local=window["date_local"],
            revised_window_start_local=window["window_start_local"],
            revised_window_end_local=window["window_end_local"],
            evidence_note=new_note,
            correction_note=correction_note,
            delay_status="corrected",
            reported_by=prior.reported_by,
            reported_at_utc=now_str,
            supersedes_delay_reference=prior.delay_reference,
            restored_appointment_status=None,
            withdrawal_note=None,
        )
        self.config.delays[reference] = record
        row = self._delay_row(record)
        appt = self.config.appointments.get(
            f"{prior.appointment_reference}#{prior.appointment_version_number}"
        )
        row["appointment_status"] = appt.appointment_status if appt is not None else None
        release = None
        if appt is not None and appt.key_release_reference and appt.key_release_version_number:
            release = self.config.key_releases.get(
                f"{appt.key_release_reference}#{appt.key_release_version_number}"
            )
        row["key_release_status"] = release.release_status if release is not None else None
        return row

    @tool
    def withdraw_handover_delay(self, delay_reference: str, withdrawal_note: str) -> dict:
        """Retire a delay recorded in error and restore the appointment's earlier standing.

        Requires the live recorded or corrected delay and a clock still before the original
        appointment version's window end. The delay stays readable as withdrawn; a confirmed
        release it retired becomes citable again, and an appointment that was never confirmed
        returns to scheduled or revised.

        Args:
            delay_reference: Live delay record to retire.
            withdrawal_note: Why the delay was recorded in error; stored and readable.

        Returns:
            The withdrawn delay with restored_appointment_status plus the appointment's restored
            status and its key-release reference, version and citable flag. Refusals use an error
            envelope.
        """
        error = _need_str(delay_reference, "delay_reference")
        if error:
            return error
        error = _need_str(withdrawal_note, "withdrawal_note")
        if error:
            return error
        if not withdrawal_note.strip():
            return _error("invalid_argument", "withdrawal_note must not be blank.", "withdrawal_note")
        record = self.config.delays.get(delay_reference)
        if record is None:
            return _error("delay_not_found", f"No delay record {delay_reference}.", "delay_reference")
        if record.delay_status == "withdrawn":
            return _error(
                "delay_already_withdrawn",
                f"Delay {delay_reference} is already withdrawn.",
                "delay_reference",
            )
        live = self._live_delay(record.appointment_reference, record.appointment_version_number)
        if live is None or live.delay_reference != delay_reference:
            return _error(
                "delay_superseded",
                f"Delay {delay_reference} is not the live delay for appointment {record.appointment_reference} "
                f"version {record.appointment_version_number}.",
                "delay_reference",
            )
        appt = self.config.appointments.get(
            f"{record.appointment_reference}#{record.appointment_version_number}"
        )
        if appt is None:
            return _error(
                "appointment_not_found",
                f"Appointment {record.appointment_reference} version {record.appointment_version_number} is missing.",
                "delay_reference",
            )
        if not appt.is_current_version:
            return _error(
                "appointment_version_not_current",
                f"Appointment {record.appointment_reference} version {record.appointment_version_number} has been "
                f"superseded by a revision; its delay can no longer be withdrawn.",
                "delay_reference",
            )
        if self._now() >= _parse_instant(appt.ends_at_utc):
            return _error(
                "delay_window_passed",
                f"The original handover window ended at {appt.ends_at_utc}; a delay cannot be withdrawn after it.",
                "delay_reference",
            )

        now_str = self._now_str()
        release = None
        if appt.key_release_reference and appt.key_release_version_number:
            release = self.config.key_releases.get(
                f"{appt.key_release_reference}#{appt.key_release_version_number}"
            )
        if release is not None and release.release_status == "delayed":
            release.release_status = "confirmed"
            restored = "confirmed"
        elif appt.appointment_version_number > 1:
            restored = "revised"
        else:
            restored = "scheduled"
        appt.appointment_status = restored
        appt.updated_at_utc = now_str
        record.delay_status = "withdrawn"
        record.withdrawal_note = withdrawal_note
        record.restored_appointment_status = restored
        row = self._delay_row(record)
        row["appointment_reference"] = appt.appointment_reference
        row["appointment_version_number"] = appt.appointment_version_number
        row["appointment_status"] = appt.appointment_status
        row["key_release_reference"] = appt.key_release_reference
        row["key_release_version_number"] = appt.key_release_version_number
        row["key_release_status"] = release.release_status if release is not None else None
        row["citable"] = release is not None and self._not_citable_reason(release) is None
        return row

    @tool
    def revise_handover_appointment(
        self,
        appointment_reference: str,
        access_note: Optional[str] = None,
    ) -> dict:
        """Append a new appointment version citing a newer accepted offer version after a delay.

        Requires the current version to be delayed or confirmed and the tenancy's current mirror
        to name a strictly greater accepted version than the one the appointment cites. The new
        window comes from the live delay record, the prior version is marked superseded, any
        earlier release for the appointment is marked superseded, and readiness is not carried
        over, so nothing is citable until readiness is re-recorded and the handover re-confirmed.

        Args:
            appointment_reference: Appointment to revise.
            access_note: Access instructions for the new version; omit to carry the prior note.

        Returns:
            The new appointment version with appointment_version_number, offer_version_number,
            lease_start_date, the revised local window and UTC instants, plus earlier_key_release.
            Refusals use an error envelope.
        """
        error = _need_str(appointment_reference, "appointment_reference")
        if error:
            return error
        if access_note is not None:
            error = _need_str(access_note, "access_note")
            if error:
                return error
            if not access_note.strip():
                return _error("invalid_argument", "access_note must not be blank.", "access_note")

        versions = self._appointment_versions(appointment_reference)
        if not versions:
            return _error(
                "appointment_not_found",
                f"No handover appointment {appointment_reference}.",
                "appointment_reference",
            )
        current = self._current_appointment(appointment_reference)
        if current is None:
            return _error(
                "appointment_not_found",
                f"Appointment {appointment_reference} has no current version.",
                "appointment_reference",
            )
        if current.appointment_status not in ("delayed", "confirmed"):
            return _error(
                "appointment_not_revisable",
                f"Appointment {appointment_reference} version {current.appointment_version_number} is "
                f"{current.appointment_status}; only a delayed or confirmed version can be revised.",
                "appointment_reference",
            )
        mirror = self._current_mirror(current.tenancy_reference)
        if mirror is None:
            return _error(
                "tenancy_not_mirrored",
                f"No current tenancy mirror for {current.tenancy_reference}.",
                "appointment_reference",
            )
        if mirror.accepted_version_number <= current.offer_version_number:
            return _error(
                "same_offer_version",
                f"The current mirror still names accepted version {mirror.accepted_version_number}; a revision "
                f"must cite a newer accepted version than the {current.offer_version_number} this appointment "
                f"version cites.",
                "appointment_reference",
            )
        delay = self._live_delay(appointment_reference, current.appointment_version_number)
        if delay is None:
            return _error(
                "delay_required",
                f"Appointment {appointment_reference} version {current.appointment_version_number} has no live delay "
                f"record; the revised window comes from the delay recorded with record_handover_delay.",
                "appointment_reference",
            )
        window, error = self._resolve_window(
            delay.revised_date_local,
            delay.revised_window_start_local,
            delay.revised_window_end_local,
            "revised_date_local",
            "revised_window_start_local",
            "revised_window_end_local",
            lease_start=_parse_date(mirror.lease_start_date),
            lease_end=_parse_date(mirror.lease_end_date),
            must_end_after=self._now(),
        )
        if error:
            return error

        now_str = self._now_str()
        next_version = max(v.appointment_version_number for v in versions) + 1
        new_note = access_note if access_note is not None else current.access_note
        earlier_releases = []
        for release in self._releases_for_appointment(appointment_reference):
            if release.release_status in ("confirmed", "delayed"):
                release.release_status = "superseded"
            earlier_releases.append(
                {
                    "key_release_reference": release.key_release_reference,
                    "key_release_version_number": release.key_release_version_number,
                    "release_status": release.release_status,
                }
            )
        current.is_current_version = False
        current.superseded_by_appointment_version = next_version
        current.updated_at_utc = now_str
        appt = HandoverAppointment(
            appointment_reference=appointment_reference,
            appointment_version_number=next_version,
            is_current_version=True,
            tenancy_reference=mirror.tenancy_reference,
            offer_reference=mirror.offer_reference,
            offer_version_number=mirror.accepted_version_number,
            lease_start_date=mirror.lease_start_date,
            property_name=mirror.property_name,
            unit_code=mirror.unit_code,
            appointment_date_local=window["date_local"],
            window_start_local=window["window_start_local"],
            window_end_local=window["window_end_local"],
            timezone=LOCAL_TIMEZONE,
            starts_at_utc=window["starts_at_utc"],
            ends_at_utc=window["ends_at_utc"],
            access_note=new_note,
            appointment_status="revised",
            readiness_reference=None,
            key_release_reference=None,
            key_release_version_number=None,
            superseded_by_appointment_version=None,
            withdrawal_reason_code=None,
            withdrawal_note=None,
            correction_note=None,
            created_at_utc=now_str,
            updated_at_utc=now_str,
        )
        self.config.appointments[f"{appointment_reference}#{next_version}"] = appt
        row = self._appointment_row(appt)
        row["superseded_appointment_version"] = current.appointment_version_number
        row["earlier_key_release"] = earlier_releases[0] if earlier_releases else None
        row["delay_reference"] = delay.delay_reference
        return row

    @tool
    def void_key_release(
        self,
        key_release_reference: str,
        key_release_version_number: int,
        void_reason: str,
        void_reason_note: Optional[str] = None,
    ) -> dict:
        """Void a citable key release issued for the wrong tenancy, offer version or unit.

        Only a confirmed version can be voided. The voided release stays readable but is never
        citable, and the issuing appointment version returns to scheduled or revised so it can be
        corrected and reissued. Readiness is cleared only for readiness_withdrawn.

        Args:
            key_release_reference: Release reference from confirm_handover or a read tool.
            key_release_version_number: The citable version being voided.
            void_reason: One of wrong_tenancy_reference, wrong_offer_version, wrong_unit,
                readiness_withdrawn, other_with_note.
            void_reason_note: What was wrong; required when void_reason is other_with_note.

        Returns:
            The voided release with release_status "voided", void_reason, the issuing appointment's
            reference, version and restored status, and citable false. Refusals use an error
            envelope.
        """
        error = _need_str(key_release_reference, "key_release_reference")
        if error:
            return error
        error = _need_int(key_release_version_number, "key_release_version_number")
        if error:
            return error
        error = _need_str(void_reason, "void_reason")
        if error:
            return error
        if void_reason not in KEY_RELEASE_VOID_REASONS:
            return _error(
                "invalid_void_reason",
                f"void_reason must be one of {', '.join(KEY_RELEASE_VOID_REASONS)}.",
                "void_reason",
            )
        if void_reason_note is not None:
            error = _need_str(void_reason_note, "void_reason_note")
            if error:
                return error
        if void_reason == "other_with_note" and not (void_reason_note and void_reason_note.strip()):
            return _error(
                "void_reason_note_required",
                "void_reason_note is required when void_reason is other_with_note.",
                "void_reason_note",
            )
        release = self.config.key_releases.get(f"{key_release_reference}#{key_release_version_number}")
        if release is None:
            return _error(
                "key_release_not_found",
                f"No key release {key_release_reference} version {key_release_version_number}.",
                "key_release_reference",
            )
        if release.release_status != "confirmed":
            return _error(
                "release_not_voidable",
                f"Key release {key_release_reference} version {key_release_version_number} has status "
                f"{release.release_status}; only a confirmed release can be voided.",
                "key_release_version_number",
            )

        now_str = self._now_str()
        release.release_status = "voided"
        release.void_reason = void_reason
        release.void_reason_note = void_reason_note
        appt = self.config.appointments.get(
            f"{release.appointment_reference}#{release.appointment_version_number}"
        )
        appointment_status = None
        if appt is not None:
            restored = "revised" if appt.appointment_version_number > 1 else "scheduled"
            appt.appointment_status = restored
            if void_reason == "readiness_withdrawn":
                appt.readiness_reference = None
            appt.key_release_reference = None
            appt.key_release_version_number = None
            appt.updated_at_utc = now_str
            appointment_status = restored
        row = self._release_row(release)
        row["appointment_status"] = appointment_status
        row["readiness_reference"] = appt.readiness_reference if appt is not None else None
        return row

    @tool
    def withdraw_handover_appointment(
        self,
        appointment_reference: str,
        appointment_version_number: int,
        reason_code: str,
        withdrawal_note: Optional[str] = None,
    ) -> dict:
        """End a handover that will not happen and retire its live key release.

        Sets the current version to withdrawn with the coded reason. A confirmed or delayed
        release for the appointment becomes withdrawn so no mover can cite it; earlier superseded
        or voided versions keep their status. Readiness records and every version stay readable.

        Args:
            appointment_reference: Appointment to end.
            appointment_version_number: Current version being withdrawn.
            reason_code: One of household_withdrew, unit_off_market, duplicate_appointment,
                recorded_in_error.
            withdrawal_note: Optional operator note stored with the withdrawal.

        Returns:
            The withdrawn version with withdrawal_reason_code, retired_key_releases and
            updated_at_utc. Refusals use an error envelope.
        """
        error = _need_str(appointment_reference, "appointment_reference")
        if error:
            return error
        error = _need_int(appointment_version_number, "appointment_version_number")
        if error:
            return error
        error = _need_str(reason_code, "reason_code")
        if error:
            return error
        if reason_code not in WITHDRAWAL_REASON_CODES:
            return _error(
                "invalid_reason_code",
                f"reason_code must be one of {', '.join(WITHDRAWAL_REASON_CODES)}.",
                "reason_code",
            )
        if withdrawal_note is not None:
            error = _need_str(withdrawal_note, "withdrawal_note")
            if error:
                return error

        appt, error = self._require_current_version(appointment_reference, appointment_version_number)
        if error:
            return error
        if appt.appointment_status == "withdrawn":
            return _error(
                "appointment_already_withdrawn",
                f"Appointment {appointment_reference} version {appointment_version_number} is already withdrawn.",
                "appointment_version_number",
            )

        now_str = self._now_str()
        appt.appointment_status = "withdrawn"
        appt.withdrawal_reason_code = reason_code
        appt.withdrawal_note = withdrawal_note
        appt.updated_at_utc = now_str
        retired = []
        for release in self._releases_for_appointment(appointment_reference):
            if release.release_status in ("confirmed", "delayed"):
                release.release_status = "withdrawn"
            retired.append(
                {
                    "key_release_reference": release.key_release_reference,
                    "key_release_version_number": release.key_release_version_number,
                    "release_status": release.release_status,
                }
            )
        row = self._appointment_row(appt)
        row["retired_key_releases"] = retired
        return row

    # ---------------------------- reads ---------------------------- #

    @tool
    def get_handover_appointment(self, appointment_reference: str) -> dict:
        """Read one appointment in full: every version, readiness, delays and key releases.

        Pure read. Reports whether the current version is stale against the tenancy's current
        mirror accepted version, so the operator can see why a handover is delayed or no longer
        matches the lettings negotiator's standing.

        Args:
            appointment_reference: Appointment to read, from schedule_handover or
                list_handover_appointments.

        Returns:
            An object with appointment_reference, is_stale, current_version, versions (newest
            first), readiness_records, delay_records, key_releases and tenancy_mirror. Refusals
            use an error envelope.
        """
        error = _need_str(appointment_reference, "appointment_reference")
        if error:
            return error
        versions = self._appointment_versions(appointment_reference)
        if not versions:
            return _error(
                "appointment_not_found",
                f"No handover appointment {appointment_reference}.",
                "appointment_reference",
            )
        current = self._current_appointment(appointment_reference)
        ordered = list(reversed(versions))
        readiness_rows = [
            self._readiness_row(r)
            for r in sorted(self.config.readiness_records.values(), key=lambda r: r.readiness_reference)
            if r.appointment_reference == appointment_reference
        ]
        delay_rows = [self._delay_row(d) for d in self._delays_for(appointment_reference)]
        release_rows = [self._release_row(r) for r in self._releases_for_appointment(appointment_reference)]
        release_rows.sort(key=lambda r: (r["key_release_reference"], r["key_release_version_number"]), reverse=True)
        mirror = self._current_mirror(current.tenancy_reference) if current is not None else None
        return {
            "appointment_reference": appointment_reference,
            "is_stale": self._is_stale(current) if current is not None else True,
            "current_version": self._appointment_row(current) if current is not None else None,
            "versions": [self._appointment_row(v) for v in ordered],
            "readiness_records": readiness_rows,
            "delay_records": delay_rows,
            "key_releases": release_rows,
            "tenancy_mirror": self._mirror_row(mirror) if mirror is not None else None,
        }

    @tool
    def list_handover_appointments(
        self,
        tenancy_reference: Optional[str] = None,
        unit_code: Optional[str] = None,
        appointment_status: Optional[str] = None,
        appointment_date_local: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List current handover appointment versions, newest created first, with paging.

        Pure read over the current version of each appointment on the book.

        Args:
            tenancy_reference: Restrict to one tenancy; omit for all.
            unit_code: Restrict to one unit, e.g. "4C".
            appointment_status: One of scheduled, confirmed, delayed, revised, withdrawn.
            appointment_date_local: Exact local handover date YYYY-MM-DD.
            date_from: Earliest local handover date, inclusive, YYYY-MM-DD.
            date_to: Latest local handover date, inclusive, YYYY-MM-DD.
            limit: Page size, default 50, maximum 200.
            offset: Rows to skip, default 0.

        Returns:
            An object with total, offset, limit and items; each item is a current version summary
            with is_stale and its key-release and readiness pointers.
        """
        for value, field in (
            (tenancy_reference, "tenancy_reference"),
            (unit_code, "unit_code"),
            (appointment_status, "appointment_status"),
        ):
            if value is not None:
                error = _need_str(value, field)
                if error:
                    return error
        if appointment_status is not None and appointment_status not in APPOINTMENT_STATUSES:
            return _error(
                "invalid_status",
                f"appointment_status must be one of {', '.join(APPOINTMENT_STATUSES)}.",
                "appointment_status",
            )
        for value, field in (
            (appointment_date_local, "appointment_date_local"),
            (date_from, "date_from"),
            (date_to, "date_to"),
        ):
            if value is not None:
                error = _need_str(value, field)
                if error:
                    return error
                try:
                    _parse_date(value)
                except ValueError as exc:
                    return _error("invalid_date", str(exc), field)
        limit, offset, error = self._page_args(limit, offset)
        if error:
            return error

        rows = [a for a in self.config.appointments.values() if a.is_current_version]
        if tenancy_reference is not None:
            rows = [a for a in rows if a.tenancy_reference == tenancy_reference]
        if unit_code is not None:
            rows = [a for a in rows if a.unit_code == unit_code]
        if appointment_status is not None:
            rows = [a for a in rows if a.appointment_status == appointment_status]
        if appointment_date_local is not None:
            rows = [a for a in rows if a.appointment_date_local == appointment_date_local]
        if date_from is not None:
            rows = [a for a in rows if a.appointment_date_local >= date_from]
        if date_to is not None:
            rows = [a for a in rows if a.appointment_date_local <= date_to]
        rows.sort(key=lambda a: (a.created_at_utc, a.appointment_reference), reverse=True)
        items = []
        for appt in rows:
            items.append(
                {
                    "appointment_reference": appt.appointment_reference,
                    "appointment_version_number": appt.appointment_version_number,
                    "appointment_status": appt.appointment_status,
                    "is_stale": self._is_stale(appt),
                    "tenancy_reference": appt.tenancy_reference,
                    "offer_version_number": appt.offer_version_number,
                    "unit_code": appt.unit_code,
                    "appointment_date_local": appt.appointment_date_local,
                    "window_start_local": appt.window_start_local,
                    "window_end_local": appt.window_end_local,
                    "key_release_reference": appt.key_release_reference,
                    "readiness_reference": appt.readiness_reference,
                    "correction_note": appt.correction_note,
                }
            )
        return self._page(items, limit, offset)

    @tool
    def get_key_release(
        self,
        key_release_reference: str,
        key_release_version_number: Optional[int] = None,
    ) -> dict:
        """Read one key-release version, including superseded, delayed, voided and withdrawn ones.

        Pure read. Reports whether the version is currently citable and, when it is not, the
        reason a mover cannot reserve against it.

        Args:
            key_release_reference: Release reference, e.g. KR-2026-0001.
            key_release_version_number: Version to read; omit for the latest version.

        Returns:
            The release with its local date, two-hour window, UTC instants, unit, access note, key
            set, status, citable flag and not_citable_reason. Refusals use an error envelope.
        """
        error = _need_str(key_release_reference, "key_release_reference")
        if error:
            return error
        if key_release_version_number is not None:
            error = _need_int(key_release_version_number, "key_release_version_number")
            if error:
                return error
        versions = self._release_versions(key_release_reference)
        if not versions:
            return _error(
                "key_release_not_found",
                f"No key release {key_release_reference}.",
                "key_release_reference",
            )
        if key_release_version_number is None:
            release = versions[-1]
        else:
            matches = [r for r in versions if r.key_release_version_number == key_release_version_number]
            if not matches:
                return _error(
                    "key_release_not_found",
                    f"No key release {key_release_reference} version {key_release_version_number}.",
                    "key_release_version_number",
                )
            release = matches[0]
        return self._release_row(release)

    @tool
    def check_key_release_standing(
        self,
        key_release_reference: str,
        key_release_version_number: Optional[int] = None,
    ) -> dict:
        """Report whether a key release is currently citable, and hand back its window and unit.

        The gate a moving company calls before reserving a crew and vehicle. A release is citable
        only while it is confirmed and its cited offer version still matches the tenancy's current
        mirror accepted version. Never changes state.

        Args:
            key_release_reference: Release reference the mover holds, e.g. KR-2026-0001.
            key_release_version_number: Version to check; omit for the latest version.

        Returns:
            citable plus not_citable_reason, and the local date, two-hour window, UTC instants,
            unit, access note and key set to plan around, with the tenancy's current citable
            reference when one exists. Refusals use an error envelope.
        """
        error = _need_str(key_release_reference, "key_release_reference")
        if error:
            return error
        if key_release_version_number is not None:
            error = _need_int(key_release_version_number, "key_release_version_number")
            if error:
                return error
        versions = self._release_versions(key_release_reference)
        if not versions:
            return _error(
                "key_release_not_found",
                f"No key release {key_release_reference}.",
                "key_release_reference",
            )
        if key_release_version_number is None:
            release = versions[-1]
        else:
            matches = [r for r in versions if r.key_release_version_number == key_release_version_number]
            if not matches:
                return _error(
                    "key_release_not_found",
                    f"No key release {key_release_reference} version {key_release_version_number}.",
                    "key_release_version_number",
                )
            release = matches[0]
        reason = self._not_citable_reason(release)
        current = self._citable_release(release.tenancy_reference)
        return {
            "key_release_reference": release.key_release_reference,
            "key_release_version_number": release.key_release_version_number,
            "citable": reason is None,
            "not_citable_reason": reason,
            "tenancy_reference": release.tenancy_reference,
            "offer_version_number": release.offer_version_number,
            "property_name": release.property_name,
            "unit_code": release.unit_code,
            "release_date_local": release.release_date_local,
            "window_start_local": release.window_start_local,
            "window_end_local": release.window_end_local,
            "timezone": release.timezone,
            "starts_at_utc": release.starts_at_utc,
            "ends_at_utc": release.ends_at_utc,
            "access_note": release.access_note,
            "key_set_description": release.key_set_description,
            "release_status": release.release_status,
            "current_citable_release_reference": current.key_release_reference if current else None,
            "current_citable_version_number": current.key_release_version_number if current else None,
        }

    @tool
    def list_key_releases(
        self,
        tenancy_reference: Optional[str] = None,
        unit_code: Optional[str] = None,
        release_status: Optional[str] = None,
        release_date_local: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        citable_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List key-release versions this desk issued, newest issued first, with paging.

        Pure read over every version, including superseded, delayed, voided and withdrawn ones
        unless citable_only is set.

        Args:
            tenancy_reference: Restrict to one tenancy; omit for all.
            unit_code: Restrict to one unit, e.g. "4C".
            release_status: One of confirmed, delayed, superseded, withdrawn, voided.
            release_date_local: Exact local release date YYYY-MM-DD.
            date_from: Earliest local release date, inclusive, YYYY-MM-DD.
            date_to: Latest local release date, inclusive, YYYY-MM-DD.
            citable_only: When true return only versions the standing gate would cite.
            limit: Page size, default 50, maximum 200.
            offset: Rows to skip, default 0.

        Returns:
            An object with total, offset, limit and items; each item carries the reference, version,
            status, citable flag, cited offer version, local date, window and unit.
        """
        for value, field in (
            (tenancy_reference, "tenancy_reference"),
            (unit_code, "unit_code"),
            (release_status, "release_status"),
        ):
            if value is not None:
                error = _need_str(value, field)
                if error:
                    return error
        if release_status is not None and release_status not in KEY_RELEASE_STATUSES:
            return _error(
                "invalid_status",
                f"release_status must be one of {', '.join(KEY_RELEASE_STATUSES)}.",
                "release_status",
            )
        if not isinstance(citable_only, bool):
            return _error("invalid_argument", "citable_only must be true or false.", "citable_only")
        for value, field in (
            (release_date_local, "release_date_local"),
            (date_from, "date_from"),
            (date_to, "date_to"),
        ):
            if value is not None:
                error = _need_str(value, field)
                if error:
                    return error
                try:
                    _parse_date(value)
                except ValueError as exc:
                    return _error("invalid_date", str(exc), field)
        limit, offset, error = self._page_args(limit, offset)
        if error:
            return error

        rows = list(self.config.key_releases.values())
        if tenancy_reference is not None:
            rows = [r for r in rows if r.tenancy_reference == tenancy_reference]
        if unit_code is not None:
            rows = [r for r in rows if r.unit_code == unit_code]
        if release_status is not None:
            rows = [r for r in rows if r.release_status == release_status]
        if release_date_local is not None:
            rows = [r for r in rows if r.release_date_local == release_date_local]
        if date_from is not None:
            rows = [r for r in rows if r.release_date_local >= date_from]
        if date_to is not None:
            rows = [r for r in rows if r.release_date_local <= date_to]
        if citable_only:
            rows = [r for r in rows if self._not_citable_reason(r) is None]
        rows.sort(key=lambda r: (r.issued_at_utc, r.key_release_reference, r.key_release_version_number), reverse=True)
        items = []
        for release in rows:
            reason = self._not_citable_reason(release)
            items.append(
                {
                    "key_release_reference": release.key_release_reference,
                    "key_release_version_number": release.key_release_version_number,
                    "release_status": release.release_status,
                    "citable": reason is None,
                    "not_citable_reason": reason,
                    "tenancy_reference": release.tenancy_reference,
                    "offer_version_number": release.offer_version_number,
                    "unit_code": release.unit_code,
                    "release_date_local": release.release_date_local,
                    "window_start_local": release.window_start_local,
                    "window_end_local": release.window_end_local,
                    "issued_at_utc": release.issued_at_utc,
                }
            )
        return self._page(items, limit, offset)

    @tool
    def get_handover_reference_data(self) -> dict:
        """Read the closed catalogs and handover window rules this desk enforces.

        Pure read, no state change. Use it to code a delay, withdrawal, readiness check or void
        with a valid value and to see which windows the building office accepts.

        Returns:
            The delay reason codes, seven readiness items, appointment and key-release statuses,
            withdrawal and void reason codes, and the window rules (two-hour windows, 08:30-17:30
            local, weekdays, America/Chicago, Marquette Lofts, 7 days before lease start).
        """
        return {
            "delay_reason_codes": list(DELAY_REASON_CODES),
            "readiness_items": list(READINESS_ITEMS),
            "appointment_statuses": list(APPOINTMENT_STATUSES),
            "key_release_statuses": list(KEY_RELEASE_STATUSES),
            "mirror_statuses": list(MIRROR_STATUSES),
            "withdrawal_reason_codes": list(WITHDRAWAL_REASON_CODES),
            "key_release_void_reasons": list(KEY_RELEASE_VOID_REASONS),
            "window_rules": {
                "window_length_minutes": WINDOW_MINUTES,
                "office_hours_local": "08:30-17:30",
                "weekdays_only": True,
                "timezone": LOCAL_TIMEZONE,
                "property_name": PROPERTY_NAME,
                "earliest_release_days_before_lease_start": EARLIEST_DAYS_BEFORE_LEASE_START,
            },
        }


TOOL_CLASS = HandoverDesk
