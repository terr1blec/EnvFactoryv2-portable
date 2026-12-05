"""TrailAccess — the county trailhead access coordinator's drive-time and access desk.

Publishes numbered access reads (drive-time band, arrival times, gate hours, day-use
parking, park-road access, day-use fee, verdict) for a registered origin, shared park
site code and dated local departure window, and corrects or retracts them.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo is present on supported runtimes
    from zoneinfo import ZoneInfo

    _EASTERN = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _EASTERN = timezone(timedelta(hours=-4))

TIME_ZONE = "America/New_York"
OPENING_INSTANT = "2026-07-20T13:00:00+00:00"

DAY_PARTS: List[str] = [
    "WEEKDAY_AM_PEAK",
    "WEEKDAY_MIDDAY",
    "SATURDAY_MORNING",
    "SUNDAY_MORNING",
    "OTHER",
]
PARKING_STATUSES: List[str] = ["AMPLE", "LIMITED", "FULL", "CLOSED", "UNKNOWN"]
PARK_ROAD_ACCESSES: List[str] = [
    "OPEN",
    "RESTRICTED_ONE_WAY",
    "RESTRICTED_CONSTRUCTION",
    "CLOSED",
]
SITE_KINDS: List[str] = ["TRAILHEAD", "CAMPGROUND_DAY_USE"]
ACCESS_VERDICTS: List[str] = ["USABLE", "USABLE_WITH_RESTRICTION", "NOT_USABLE"]
RESTRICTION_CODES: List[str] = ["PARKING_LIMITED", "PARK_ROAD_RESTRICTED"]
BLOCK_REASON_CODES: List[str] = [
    "GATE_CLOSED_AT_ARRIVAL",
    "PARK_ROAD_CLOSED",
    "PARKING_FULL",
    "SITE_CLOSED",
]
UNRESOLVED_REASON_CODES: List[str] = [
    "NO_ACTIVE_BAND",
    "NO_SITE_PROFILE",
    "PARKING_STATUS_UNKNOWN",
    "WINDOW_PASSED",
]
CORRECTION_REASON_CODES: List[str] = [
    "WRONG_SITE",
    "WRONG_ORIGIN",
    "WRONG_SERVICE_DATE",
    "WRONG_DEPARTURE_WINDOW",
    "WRONG_BAND_APPLIED",
    "TRANSCRIPTION_ERROR",
]
RETRACTION_REASON_CODES: List[str] = [
    "PARK_ROAD_CLOSED",
    "GATE_HOURS_CHANGED",
    "PARKING_FULL",
    "SITE_UNAVAILABLE",
    "ISSUED_IN_ERROR",
    "BAND_SUPERSEDED",
]
WEEKDAY_CODES: List[str] = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]

DayPart = Literal[
    "WEEKDAY_AM_PEAK",
    "WEEKDAY_MIDDAY",
    "SATURDAY_MORNING",
    "SUNDAY_MORNING",
    "OTHER",
]
ParkingStatus = Literal["AMPLE", "LIMITED", "FULL", "CLOSED", "UNKNOWN"]
ParkRoadAccess = Literal[
    "OPEN", "RESTRICTED_ONE_WAY", "RESTRICTED_CONSTRUCTION", "CLOSED"
]
SiteKind = Literal["TRAILHEAD", "CAMPGROUND_DAY_USE"]
AccessVerdict = Literal["USABLE", "USABLE_WITH_RESTRICTION", "NOT_USABLE"]
RestrictionCode = Literal["PARKING_LIMITED", "PARK_ROAD_RESTRICTED"]
BlockReasonCode = Literal[
    "GATE_CLOSED_AT_ARRIVAL", "PARK_ROAD_CLOSED", "PARKING_FULL", "SITE_CLOSED"
]
CorrectionReasonCode = Literal[
    "WRONG_SITE",
    "WRONG_ORIGIN",
    "WRONG_SERVICE_DATE",
    "WRONG_DEPARTURE_WINDOW",
    "WRONG_BAND_APPLIED",
    "TRANSCRIPTION_ERROR",
]
RetractionReasonCode = Literal[
    "PARK_ROAD_CLOSED",
    "GATE_HOURS_CHANGED",
    "PARKING_FULL",
    "SITE_UNAVAILABLE",
    "ISSUED_IN_ERROR",
    "BAND_SUPERSEDED",
]
ReadStatus = Literal["CURRENT", "SUPERSEDED", "RETRACTED"]
BandStatus = Literal["ACTIVE", "SUPERSEDED"]
EventKind = Literal["PUBLISHED", "CORRECTED", "RETRACTED"]


class Origin(BaseModel):
    """A registered departure point from which the county measures drive time."""

    origin_code: str = Field(description="Stable origin identifier.")
    name: str = Field(description="Human-readable departure-point name.")
    street_address: str = Field(description="Street address of the departure point.")
    municipality: str = Field(description="Municipality of the departure point.")
    state: str = Field(description="Two-letter state code.")
    time_zone: str = Field(description="IANA time zone; America/New_York for county origins.")
    active: bool = Field(default=True, description="Whether the origin may be used in new reads.")


class SiteAccessProfile(BaseModel):
    """One immutable version of a site's operating access record."""

    profile_id: str = Field(description="State key: site code plus version, e.g. SLATE_ROCK-V1.")
    site_code: str = Field(description="Shared park site code mirrored from TrailGuide.")
    site_name: str = Field(description="Site name for display.")
    site_kind: SiteKind = Field(description="TRAILHEAD or CAMPGROUND_DAY_USE.")
    gate_open_local: str = Field(description="Gate opening time as HH:MM local.")
    gate_close_local: str = Field(description="Gate closing time as HH:MM local.")
    gate_days: str = Field(description="ALL_DAYS or comma-separated MON..SUN codes.")
    day_use_parking_status: ParkingStatus = Field(description="Day-use parking status code.")
    day_use_parking_spaces: Optional[int] = Field(
        default=None, description="Known day-use parking space count, or null."
    )
    park_road_access: ParkRoadAccess = Field(description="Park-road access code.")
    day_use_fee_usd: Optional[float] = Field(
        default=None, description="Day-use fee in USD with cents; null means no fee."
    )
    fee_basis: Optional[str] = Field(default=None, description="Fee basis such as PER_VEHICLE.")
    profile_version: int = Field(ge=1, description="Monotonic version number for this site.")
    effective_from_date: str = Field(description="Local date from which this version may apply.")
    recorded_at_utc: str = Field(description="UTC instant at which this version was recorded.")
    supersedes_profile_version: Optional[int] = Field(
        default=None, description="Prior profile_version replaced by this one, or null."
    )
    change_reason: Optional[str] = Field(default=None, description="Reason recorded with the version.")
    is_current: bool = Field(default=True, description="True for the newest version of the site.")


class DriveTimeBand(BaseModel):
    """The coordinator's published drive-time band for one origin, site and day part."""

    band_id: str = Field(description="Desk-issued band identifier, e.g. DT-0001.")
    origin_code: str = Field(description="Registered origin for this band.")
    site_code: str = Field(description="Shared park site code for this band.")
    day_part: DayPart = Field(description="Day part the band applies to.")
    low_minutes: int = Field(ge=1, description="Optimistic drive duration in whole minutes.")
    high_minutes: int = Field(ge=1, description="Pessimistic drive duration in whole minutes.")
    distance_miles: Optional[float] = Field(
        default=None, description="Driving distance in miles, or null."
    )
    basis_note: Optional[str] = Field(default=None, description="Basis recorded with the band.")
    band_version: int = Field(ge=1, description="Monotonic version number for this key.")
    effective_from_date: str = Field(description="Local date from which this band may apply.")
    recorded_at_utc: str = Field(description="UTC instant at which this band was recorded.")
    status: BandStatus = Field(default="ACTIVE", description="ACTIVE or SUPERSEDED.")
    supersedes_band_id: Optional[str] = Field(
        default=None, description="Prior band_id replaced by this one, or null."
    )


class AccessRead(BaseModel):
    """A numbered, immutable access answer for one origin, site and departure window."""

    read_reference: str = Field(description="Desk-issued identifier, e.g. TA-0001.")
    origin_code: str = Field(description="Registered origin the drive time was measured from.")
    site_code: str = Field(description="Shared park site code the read answers for.")
    service_date: str = Field(description="Local service date (YYYY-MM-DD).")
    departure_window_start_local: str = Field(description="Local HH:MM window start.")
    departure_window_end_local: str = Field(description="Local HH:MM window end.")
    planned_departure_local: str = Field(description="Local HH:MM departure inside the window.")
    day_part: DayPart = Field(description="Day part used to select the frozen band.")
    band_id: str = Field(description="Band frozen into this read.")
    band_version: int = Field(description="Version of the frozen band.")
    drive_time_low_minutes: int = Field(description="Frozen optimistic drive time in minutes.")
    drive_time_high_minutes: int = Field(description="Frozen pessimistic drive time in minutes.")
    distance_miles: Optional[float] = Field(default=None, description="Frozen driving distance, or null.")
    earliest_arrival_local: str = Field(description="Planned departure plus low minutes, local HH:MM.")
    latest_arrival_local: str = Field(description="Planned departure plus high minutes, local HH:MM.")
    gate_open_local: str = Field(description="Gate opening frozen from the site profile.")
    gate_close_local: str = Field(description="Gate closing frozen from the site profile.")
    site_profile_version: int = Field(description="Site profile version frozen into this read.")
    day_use_parking_status: ParkingStatus = Field(description="Parking status frozen from the profile.")
    day_use_parking_spaces: Optional[int] = Field(
        default=None, description="Frozen parking space count, or null."
    )
    park_road_access: ParkRoadAccess = Field(description="Park-road access frozen from the profile.")
    day_use_fee_usd: Optional[float] = Field(default=None, description="Frozen day-use fee, or null.")
    fee_basis: Optional[str] = Field(default=None, description="Frozen fee basis, or null.")
    access_verdict: AccessVerdict = Field(description="USABLE, USABLE_WITH_RESTRICTION or NOT_USABLE.")
    restriction_codes: List[RestrictionCode] = Field(
        default_factory=list, description="Restriction codes carried into the organizer's notes."
    )
    block_reason_code: Optional[BlockReasonCode] = Field(
        default=None, description="Block reason code when NOT_USABLE, else null."
    )
    notice_reference: Optional[str] = Field(
        default=None, description="Opaque ranger notice reference recorded for traceability."
    )
    read_status: ReadStatus = Field(default="CURRENT", description="CURRENT, SUPERSEDED or RETRACTED.")
    revision: int = Field(ge=1, description="Revision number within the correction chain.")
    supersedes_read_reference: Optional[str] = Field(
        default=None, description="Read this revision corrected, or null."
    )
    superseded_by_read_reference: Optional[str] = Field(
        default=None, description="Later revision that replaced this read, or null."
    )
    issued_at_utc: str = Field(description="UTC instant of publication.")
    correction_reason_code: Optional[CorrectionReasonCode] = Field(
        default=None, description="Reason code carried by a correction revision, else null."
    )
    retraction_reason_code: Optional[RetractionReasonCode] = Field(
        default=None, description="Reason code recorded on retraction, else null."
    )
    retracted_at_utc: Optional[str] = Field(default=None, description="UTC instant of retraction, else null.")
    operator_note: Optional[str] = Field(default=None, description="Coordinator note retained on the read.")


class AccessReadEvent(BaseModel):
    """An append-only audit row for one publication, correction or retraction."""

    event_id: str = Field(description="Desk-issued event identifier, e.g. EV-0001.")
    read_reference: str = Field(description="Read the event applies to.")
    event_kind: EventKind = Field(description="PUBLISHED, CORRECTED or RETRACTED.")
    occurred_at_utc: str = Field(description="UTC instant of the event.")
    reason_code: Optional[str] = Field(default=None, description="Correction or retraction reason code.")
    note: Optional[str] = Field(default=None, description="Operator note carried on the event.")


def _seed_origins() -> Dict[str, Origin]:
    origin = Origin(
        origin_code="WEST_ASHEVILLE_PARK_AND_RIDE",
        name="West Asheville Park-and-Ride",
        street_address="West Asheville Park-and-Ride, West Asheville, NC",
        municipality="West Asheville",
        state="NC",
        time_zone=TIME_ZONE,
        active=True,
    )
    return {origin.origin_code: origin}


def _seed_profiles() -> Dict[str, SiteAccessProfile]:
    rows = [
        SiteAccessProfile(
            profile_id="SLATE_ROCK-V1",
            site_code="SLATE_ROCK",
            site_name="Slate Rock Trailhead",
            site_kind="TRAILHEAD",
            gate_open_local="07:00",
            gate_close_local="20:00",
            gate_days="ALL_DAYS",
            day_use_parking_status="AMPLE",
            day_use_parking_spaces=None,
            park_road_access="OPEN",
            day_use_fee_usd=None,
            fee_basis=None,
            profile_version=1,
            effective_from_date="2026-01-01",
            recorded_at_utc=OPENING_INSTANT,
            supersedes_profile_version=None,
            change_reason="Opening county access profile.",
            is_current=True,
        ),
        SiteAccessProfile(
            profile_id="TURKEY_CREEK-V1",
            site_code="TURKEY_CREEK",
            site_name="Turkey Creek Campground day-use area",
            site_kind="CAMPGROUND_DAY_USE",
            gate_open_local="07:00",
            gate_close_local="20:00",
            gate_days="ALL_DAYS",
            day_use_parking_status="LIMITED",
            day_use_parking_spaces=12,
            park_road_access="OPEN",
            day_use_fee_usd=5.0,
            fee_basis="PER_VEHICLE",
            profile_version=1,
            effective_from_date="2026-01-01",
            recorded_at_utc=OPENING_INSTANT,
            supersedes_profile_version=None,
            change_reason="Opening county access profile.",
            is_current=True,
        ),
    ]
    return {row.profile_id: row for row in rows}


def _seed_bands() -> Dict[str, DriveTimeBand]:
    rows = [
        DriveTimeBand(
            band_id="DT-0001",
            origin_code="WEST_ASHEVILLE_PARK_AND_RIDE",
            site_code="SLATE_ROCK",
            day_part="SATURDAY_MORNING",
            low_minutes=30,
            high_minutes=35,
            distance_miles=18.4,
            basis_note="County Saturday morning drive-time band, Slate Rock Trailhead.",
            band_version=1,
            effective_from_date="2026-01-01",
            recorded_at_utc=OPENING_INSTANT,
            status="ACTIVE",
            supersedes_band_id=None,
        ),
        DriveTimeBand(
            band_id="DT-0002",
            origin_code="WEST_ASHEVILLE_PARK_AND_RIDE",
            site_code="TURKEY_CREEK",
            day_part="SATURDAY_MORNING",
            low_minutes=20,
            high_minutes=25,
            distance_miles=12.6,
            basis_note="County Saturday morning drive-time band, Turkey Creek day-use area.",
            band_version=1,
            effective_from_date="2026-01-01",
            recorded_at_utc=OPENING_INSTANT,
            status="ACTIVE",
            supersedes_band_id=None,
        ),
    ]
    return {row.band_id: row for row in rows}


AUTHORING_POLICY = {
    "seed": ["/origins", "/site_profiles", "/drive_time_bands"],
    "advance": [],
    "protected": [
        "/current_time",
        "/band_seq",
        "/read_seq",
        "/event_seq",
        "/access_reads",
        "/access_read_events",
    ],
    "collections": {
        "/origins": {"key": "origin_code"},
        "/site_profiles": {"key": "profile_id"},
        "/drive_time_bands": {
            "key": "band_id",
            "counter": "/band_seq",
            "counter_prefix": "DT-",
            "counter_offset": 0,
        },
        "/access_reads": {
            "key": "read_reference",
            "counter": "/read_seq",
            "counter_prefix": "TA-",
            "counter_offset": 0,
        },
        "/access_read_events": {
            "key": "event_id",
            "counter": "/event_seq",
            "counter_prefix": "EV-",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored Seed/Advance edits (paths are the host's job)."""
    origins = after.get("origins") or {}
    profiles = after.get("site_profiles") or {}
    bands = after.get("drive_time_bands") or {}
    reads = after.get("access_reads") or {}
    events = after.get("access_read_events") or {}
    site_codes = {row.get("site_code") for row in profiles.values()}

    for key, row in origins.items():
        if key != row.get("origin_code"):
            raise ValueError(
                f"origin {key}: stored under origin_code {row.get('origin_code')!r}; the map key must equal origin_code"
            )
        if row.get("time_zone") != TIME_ZONE:
            raise ValueError(
                f"origin {key}: time_zone {row.get('time_zone')!r} is not accepted; use {TIME_ZONE}"
            )

    for key, row in profiles.items():
        if key != row.get("profile_id"):
            raise ValueError(
                f"site profile {key}: stored under profile_id {row.get('profile_id')!r}; the map key must equal profile_id"
            )
        opened, closed = row.get("gate_open_local"), row.get("gate_close_local")
        if opened and closed and closed <= opened:
            raise ValueError(
                f"site profile {key}: gate_close_local {closed} must be later than gate_open_local {opened}"
            )
        fee = row.get("day_use_fee_usd")
        if fee is not None and fee < 0:
            raise ValueError(f"site profile {key}: day_use_fee_usd {fee} must not be negative")

    for key, row in bands.items():
        if key != row.get("band_id"):
            raise ValueError(
                f"band {key}: stored under band_id {row.get('band_id')!r}; the map key must equal band_id"
            )
        if row.get("origin_code") not in origins:
            raise ValueError(
                f"band {key}: origin_code {row.get('origin_code')!r} is not a registered origin"
            )
        if row.get("site_code") not in site_codes:
            raise ValueError(
                f"band {key}: site_code {row.get('site_code')!r} has no site access profile"
            )
        low, high = row.get("low_minutes"), row.get("high_minutes")
        if low is None or high is None or low < 1 or high < low:
            raise ValueError(
                f"band {key}: low_minutes/high_minutes {low}/{high} must be positive with high >= low"
            )

    for key, row in reads.items():
        if key != row.get("read_reference"):
            raise ValueError(
                f"access read {key}: stored under read_reference {row.get('read_reference')!r}; the map key must equal read_reference"
            )
        if row.get("origin_code") not in origins:
            raise ValueError(
                f"access read {key}: origin_code {row.get('origin_code')!r} is not a registered origin"
            )
        if row.get("site_code") not in site_codes:
            raise ValueError(
                f"access read {key}: site_code {row.get('site_code')!r} has no site access profile"
            )
        if row.get("band_id") not in bands:
            raise ValueError(
                f"access read {key}: band_id {row.get('band_id')!r} is not a published band"
            )

    for key, row in events.items():
        if key != row.get("event_id"):
            raise ValueError(
                f"event {key}: stored under event_id {row.get('event_id')!r}; the map key must equal event_id"
            )
        if row.get("read_reference") not in reads:
            raise ValueError(
                f"event {key}: read_reference {row.get('read_reference')!r} has no access read"
            )


# --------------------------------------------------------------------------- helpers

_HHMM_RE = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _as_int(value: object) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _as_float(value: object) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(float(value)):
        return None
    return float(value)


def _parse_hhmm(value: object) -> Optional[int]:
    if not isinstance(value, str) or not _HHMM_RE.fullmatch(value):
        return None
    hours, minutes = value.split(":")
    return int(hours) * 60 + int(minutes)


def _fmt_hhmm(minutes: int) -> str:
    minutes %= 1440
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _parse_date(value: object) -> Optional[date]:
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.isoformat() == value else None


def _local_dt(service_date: date, minutes: int) -> datetime:
    return datetime(
        service_date.year, service_date.month, service_date.day,
        minutes // 60, minutes % 60, tzinfo=_EASTERN,
    )


def _derive_day_part(service_date: date, departure_minutes: int) -> str:
    weekday = service_date.weekday()
    if weekday == 5:
        return "SATURDAY_MORNING" if departure_minutes < 12 * 60 else "OTHER"
    if weekday == 6:
        return "SUNDAY_MORNING" if departure_minutes < 12 * 60 else "OTHER"
    if 6 * 60 <= departure_minutes < 10 * 60:
        return "WEEKDAY_AM_PEAK"
    if 10 * 60 <= departure_minutes < 16 * 60:
        return "WEEKDAY_MIDDAY"
    return "OTHER"


def _gate_operates(gate_days: str, service_date: date) -> bool:
    if gate_days == "ALL_DAYS":
        return True
    tokens = [token.strip() for token in gate_days.split(",") if token.strip()]
    return WEEKDAY_CODES[service_date.weekday()] in tokens


def _valid_gate_days(gate_days: object) -> bool:
    if not isinstance(gate_days, str) or not gate_days.strip():
        return False
    if gate_days == "ALL_DAYS":
        return True
    tokens = [token.strip() for token in gate_days.split(",")]
    if any(token not in WEEKDAY_CODES for token in tokens):
        return False
    return len(set(tokens)) == len(tokens)


class TrailAccess:
    """County trailhead access desk for Blue Ridge foothill park sites."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ clock
    def _now(self) -> datetime:
        return datetime.fromisoformat(self.config.current_time)

    def _now_local(self) -> datetime:
        return self._now().astimezone(_EASTERN)

    def _today_local(self) -> date:
        return self._now_local().date()

    # --------------------------------------------------------------- profiles
    def _profiles_for_site(self, site_code: str) -> List[SiteAccessProfile]:
        rows = [p for p in self.config.site_profiles.values() if p.site_code == site_code]
        rows.sort(key=lambda p: (p.profile_version, p.profile_id))
        return rows

    def _current_profile(self, site_code: str) -> Optional[SiteAccessProfile]:
        rows = [p for p in self._profiles_for_site(site_code) if p.is_current]
        rows.sort(key=lambda p: (p.effective_from_date, p.profile_version))
        return rows[-1] if rows else None

    def _profile_in_force(self, site_code: str, service_date: date) -> Optional[SiteAccessProfile]:
        stamp = service_date.isoformat()
        rows = [p for p in self._profiles_for_site(site_code) if p.effective_from_date <= stamp]
        rows.sort(key=lambda p: (p.effective_from_date, p.profile_version))
        return rows[-1] if rows else None

    # ------------------------------------------------------------------ bands
    def _active_bands(
        self,
        site_code: Optional[str] = None,
        origin_code: Optional[str] = None,
        day_part: Optional[str] = None,
    ) -> List[DriveTimeBand]:
        rows = [b for b in self.config.drive_time_bands.values() if b.status == "ACTIVE"]
        if site_code is not None:
            rows = [b for b in rows if b.site_code == site_code]
        if origin_code is not None:
            rows = [b for b in rows if b.origin_code == origin_code]
        if day_part is not None:
            rows = [b for b in rows if b.day_part == day_part]
        rows.sort(key=lambda b: (b.site_code, b.origin_code, b.day_part, b.band_id))
        return rows

    def _resolve_band(
        self, origin_code: str, site_code: str, day_part: str, service_date: date
    ) -> Optional[DriveTimeBand]:
        """Return the band version in force on ``service_date``.

        Resolution is by effective window, never by the ACTIVE/SUPERSEDED flag: the newest
        version whose effective_from_date falls on or before the service date wins, so a
        band that takes effect on a future date never removes the version that governs
        earlier service dates.
        """
        stamp = service_date.isoformat()
        rows = [
            b
            for b in self.config.drive_time_bands.values()
            if b.origin_code == origin_code
            and b.site_code == site_code
            and b.day_part == day_part
            and b.effective_from_date <= stamp
        ]
        rows.sort(key=lambda b: (b.effective_from_date, b.band_version, b.band_id))
        return rows[-1] if rows else None

    # ------------------------------------------------------------- identifiers
    def _peek_band_id(self) -> Tuple[str, int]:
        seq = self.config.band_seq
        while True:
            seq += 1
            candidate = f"DT-{seq:04d}"
            if candidate not in self.config.drive_time_bands:
                return candidate, seq

    def _peek_read_reference(self) -> Tuple[str, int]:
        seq = self.config.read_seq
        while True:
            seq += 1
            candidate = f"TA-{seq:04d}"
            if candidate not in self.config.access_reads:
                return candidate, seq

    def _peek_event_id(self) -> Tuple[str, int]:
        seq = self.config.event_seq
        while True:
            seq += 1
            candidate = f"EV-{seq:04d}"
            if candidate not in self.config.access_read_events:
                return candidate, seq

    # --------------------------------------------------------------- verdicts
    def _derive_verdict(
        self, profile: SiteAccessProfile, latest_minutes: int, service_date: date
    ) -> Tuple[str, List[str], Optional[str]]:
        gate_open = _parse_hhmm(profile.gate_open_local)
        gate_close = _parse_hhmm(profile.gate_close_local)
        if profile.day_use_parking_status == "CLOSED":
            return "NOT_USABLE", [], "SITE_CLOSED"
        if profile.park_road_access == "CLOSED":
            return "NOT_USABLE", [], "PARK_ROAD_CLOSED"
        if profile.day_use_parking_status == "FULL":
            return "NOT_USABLE", [], "PARKING_FULL"
        if (
            gate_open is None
            or gate_close is None
            or not _gate_operates(profile.gate_days, service_date)
            or latest_minutes < gate_open
            or latest_minutes >= gate_close
        ):
            return "NOT_USABLE", [], "GATE_CLOSED_AT_ARRIVAL"
        restrictions: List[str] = []
        if profile.day_use_parking_status == "LIMITED":
            restrictions.append("PARKING_LIMITED")
        if profile.park_road_access in ("RESTRICTED_ONE_WAY", "RESTRICTED_CONSTRUCTION"):
            restrictions.append("PARK_ROAD_RESTRICTED")
        if restrictions:
            return "USABLE_WITH_RESTRICTION", restrictions, None
        return "USABLE", [], None

    def _resolve_core(
        self, origin_code: str, site_code: str, service_date: date, planned_minutes: int
    ) -> dict:
        day_part = _derive_day_part(service_date, planned_minutes)
        band = self._resolve_band(origin_code, site_code, day_part, service_date)
        core = {
            "day_part": day_part,
            "band": band,
            "profile": None,
            "earliest": None,
            "latest": None,
            "verdict": None,
            "restrictions": [],
            "block": None,
            "unresolved": None,
        }
        if band is None:
            core["unresolved"] = "NO_ACTIVE_BAND"
            return core
        profile = self._profile_in_force(site_code, service_date)
        core["profile"] = profile
        if profile is None:
            core["unresolved"] = "NO_SITE_PROFILE"
            return core
        earliest = planned_minutes + band.low_minutes
        latest = planned_minutes + band.high_minutes
        core["earliest"] = earliest
        core["latest"] = latest
        if profile.day_use_parking_status == "UNKNOWN":
            core["unresolved"] = "PARKING_STATUS_UNKNOWN"
            return core
        verdict, restrictions, block = self._derive_verdict(profile, latest, service_date)
        core["verdict"] = verdict
        core["restrictions"] = restrictions
        core["block"] = block
        return core

    # --------------------------------------------------------------- windows
    def _check_window(
        self,
        origin_code: object,
        site_code: object,
        service_date_raw: object,
        start_raw: object,
        end_raw: object,
        planned_raw: object,
    ) -> Tuple[Optional[dict], Optional[dict]]:
        named = (
            ("origin_code", origin_code),
            ("site_code", site_code),
            ("service_date", service_date_raw),
            ("departure_window_start_local", start_raw),
            ("departure_window_end_local", end_raw),
            ("planned_departure_local", planned_raw),
        )
        for name, value in named:
            if not isinstance(value, str):
                return _error("INVALID_TYPE", f"{name} must be a string.", name), None
        origin = self.config.origins.get(origin_code)
        if origin is None:
            return _error(
                "ORIGIN_NOT_FOUND",
                f"No registered origin {origin_code}; register it with register_origin first.",
                "origin_code",
            ), None
        if not origin.active:
            return _error(
                "ORIGIN_INACTIVE",
                f"Origin {origin_code} is inactive and cannot be used in new access reads.",
                "origin_code",
            ), None
        if not self._profiles_for_site(site_code):
            return _error(
                "SITE_NOT_FOUND",
                f"No access profile exists for site_code {site_code}.",
                "site_code",
            ), None
        service_date = _parse_date(service_date_raw)
        if service_date is None:
            return _error(
                "INVALID_SERVICE_DATE",
                "service_date must be a real calendar date written exactly YYYY-MM-DD.",
                "service_date",
            ), None
        start = _parse_hhmm(start_raw)
        if start is None:
            return _error(
                "INVALID_TIME_FORMAT",
                "departure_window_start_local must be a 24-hour local time written HH:MM.",
                "departure_window_start_local",
            ), None
        end = _parse_hhmm(end_raw)
        if end is None:
            return _error(
                "INVALID_TIME_FORMAT",
                "departure_window_end_local must be a 24-hour local time written HH:MM.",
                "departure_window_end_local",
            ), None
        planned = _parse_hhmm(planned_raw)
        if planned is None:
            return _error(
                "INVALID_TIME_FORMAT",
                "planned_departure_local must be a 24-hour local time written HH:MM.",
                "planned_departure_local",
            ), None
        if start >= end:
            return _error(
                "INVALID_DEPARTURE_WINDOW",
                f"departure_window_start_local {start_raw} must be earlier than departure_window_end_local {end_raw}.",
                "departure_window_start_local",
            ), None
        if not (start <= planned <= end):
            return _error(
                "INVALID_DEPARTURE_WINDOW",
                f"planned_departure_local {planned_raw} is outside the departure window {start_raw}-{end_raw}.",
                "planned_departure_local",
            ), None
        today = self._today_local()
        if service_date < today:
            return _error(
                "RETROACTIVE_SERVICE_DATE",
                f"service_date {service_date_raw} is before the current local date {today.isoformat()}; access reads are never retroactive.",
                "service_date",
            ), None
        return None, {
            "service_date": service_date,
            "start": start,
            "end": end,
            "planned": planned,
        }

    def _window_passed(self, service_date: date, planned_minutes: int) -> bool:
        return _local_dt(service_date, planned_minutes) < self._now()

    def _find_current_read(
        self,
        origin_code: str,
        site_code: str,
        service_date: str,
        start_local: str,
        end_local: str,
        exclude: Optional[str] = None,
    ) -> Optional[AccessRead]:
        for reference in sorted(self.config.access_reads):
            row = self.config.access_reads[reference]
            if exclude is not None and reference == exclude:
                continue
            if row.read_status != "CURRENT":
                continue
            if (
                row.origin_code == origin_code
                and row.site_code == site_code
                and row.service_date == service_date
                and row.departure_window_start_local == start_local
                and row.departure_window_end_local == end_local
            ):
                return row
        return None

    # ------------------------------------------------------------- serializers
    def _profile_public(self, profile: SiteAccessProfile) -> dict:
        return {
            "site_code": profile.site_code,
            "site_name": profile.site_name,
            "site_kind": profile.site_kind,
            "gate_open_local": profile.gate_open_local,
            "gate_close_local": profile.gate_close_local,
            "gate_days": profile.gate_days,
            "day_use_parking_status": profile.day_use_parking_status,
            "day_use_parking_spaces": profile.day_use_parking_spaces,
            "park_road_access": profile.park_road_access,
            "day_use_fee_usd": profile.day_use_fee_usd,
            "fee_basis": profile.fee_basis,
            "profile_version": profile.profile_version,
            "effective_from_date": profile.effective_from_date,
            "recorded_at_utc": profile.recorded_at_utc,
            "supersedes_profile_version": profile.supersedes_profile_version,
            "change_reason": profile.change_reason,
        }

    def _band_public(self, band: DriveTimeBand) -> dict:
        return {
            "band_id": band.band_id,
            "origin_code": band.origin_code,
            "site_code": band.site_code,
            "day_part": band.day_part,
            "low_minutes": band.low_minutes,
            "high_minutes": band.high_minutes,
            "distance_miles": band.distance_miles,
            "band_version": band.band_version,
            "effective_from_date": band.effective_from_date,
            "recorded_at_utc": band.recorded_at_utc,
            "status": band.status,
            "supersedes_band_id": band.supersedes_band_id,
            "basis_note": band.basis_note,
        }

    def _origin_public(self, origin: Origin) -> dict:
        return {
            "origin_code": origin.origin_code,
            "name": origin.name,
            "street_address": origin.street_address,
            "municipality": origin.municipality,
            "state": origin.state,
            "time_zone": origin.time_zone,
            "active": origin.active,
        }

    def _event_public(self, event: AccessReadEvent) -> dict:
        return {
            "event_id": event.event_id,
            "event_kind": event.event_kind,
            "occurred_at_utc": event.occurred_at_utc,
            "reason_code": event.reason_code,
            "note": event.note,
        }

    def _read_events(self, read_reference: str) -> List[AccessReadEvent]:
        rows = [
            e for e in self.config.access_read_events.values() if e.read_reference == read_reference
        ]
        rows.sort(key=lambda e: (e.occurred_at_utc, e.event_id))
        return rows

    # ------------------------------------------------------------- reference
    @tool
    def get_reference_data(self) -> dict:
        """Return the closed catalogues and fixed rules the access desk applies.

        Lists registered origins, the mirrored shared site codes with their kinds, the
        day parts, parking-status, park-road-access, verdict, restriction, block-reason,
        correction and retraction reason vocabularies, the units, the time zone and the
        gate, parking, park-road, arrival and day-part rules.

        Returns:
            A dict with time_zone, units, origins, sites, the code catalogues and rules;
            every code returned here is accepted by the write tools.
        """
        origins = sorted(self.config.origins.values(), key=lambda o: o.origin_code)
        profiles = sorted(
            (p for p in self.config.site_profiles.values() if p.is_current),
            key=lambda p: p.site_code,
        )
        return {
            "time_zone": TIME_ZONE,
            "units": {"drive_time": "minutes", "distance": "miles", "fee": "USD"},
            "origins": [self._origin_public(o) for o in origins],
            "sites": [
                {
                    "site_code": p.site_code,
                    "site_name": p.site_name,
                    "site_kind": p.site_kind,
                }
                for p in profiles
            ],
            "day_parts": list(DAY_PARTS),
            "day_use_parking_statuses": list(PARKING_STATUSES),
            "park_road_accesses": list(PARK_ROAD_ACCESSES),
            "access_verdicts": list(ACCESS_VERDICTS),
            "restriction_codes": list(RESTRICTION_CODES),
            "block_reason_codes": list(BLOCK_REASON_CODES),
            "unresolved_reason_codes": list(UNRESOLVED_REASON_CODES),
            "correction_reason_codes": list(CORRECTION_REASON_CODES),
            "retraction_reason_codes": list(RETRACTION_REASON_CODES),
            "rules": {
                "arrival_rule": (
                    "earliest_arrival_local = planned_departure_local + low_minutes; "
                    "latest_arrival_local = planned_departure_local + high_minutes; "
                    "driving time only, never walking time."
                ),
                "gate_rule": (
                    "GATE_CLOSED_AT_ARRIVAL when the gate does not operate on the service "
                    "date weekday, when latest arrival precedes gate opening, or when latest "
                    "arrival is at or after gate closing."
                ),
                "parking_rule": (
                    "LIMITED -> USABLE_WITH_RESTRICTION [PARKING_LIMITED]; FULL -> NOT_USABLE "
                    "[PARKING_FULL]; CLOSED -> NOT_USABLE [SITE_CLOSED]; UNKNOWN -> no verdict, "
                    "request is unresolved."
                ),
                "park_road_rule": (
                    "RESTRICTED_* -> USABLE_WITH_RESTRICTION [PARK_ROAD_RESTRICTED]; CLOSED -> "
                    "NOT_USABLE [PARK_ROAD_CLOSED]. A trail closure is never an access verdict."
                ),
                "day_part_rule": (
                    "SATURDAY_MORNING for a Saturday departure before 12:00; SUNDAY_MORNING for a "
                    "Sunday departure before 12:00; WEEKDAY_AM_PEAK Monday-Friday 06:00-09:59; "
                    "WEEKDAY_MIDDAY Monday-Friday 10:00-15:59; OTHER otherwise."
                ),
                "band_effective_rule": (
                    "A band version governs only service dates on or after its "
                    "effective_from_date; among versions of one origin-site-day-part key the "
                    "newest effective_from_date on or before the service date wins, so a "
                    "future-effective version never changes an earlier service date."
                ),
                "block_precedence": (
                    "When several blocks apply the first wins: SITE_CLOSED, PARK_ROAD_CLOSED, "
                    "PARKING_FULL, GATE_CLOSED_AT_ARRIVAL."
                ),
                "read_lifecycle": (
                    "A read is citable only while read_status is CURRENT; correction mints a new "
                    "reference with revision+1 and supersedes the old one, retraction marks a read "
                    "RETRACTED, and every earlier read stays readable."
                ),
            },
        }
    # ------------------------------------------------------------ commit guard
    def _try_commit(self, overrides: dict) -> Optional[str]:
        payload = self.config.model_dump()
        payload.update(overrides)
        try:
            candidate = MainModel(**payload)
        except Exception as exc:  # pragma: no cover - defensive
            text = str(exc).strip().splitlines()
            return text[0] if text else "state validation failed"
        self.config = candidate
        return None

    def _require_str(self, name: str, value: object, field: str) -> Optional[dict]:
        if not isinstance(value, str):
            return _error("INVALID_TYPE", f"{name} must be a string.", field)
        return None

    # ----------------------------------------------------------- origin tools
    @tool
    def register_origin(
        self,
        origin_code: str,
        name: str,
        street_address: str,
        municipality: str,
        state: str,
        time_zone: str,
        active: Optional[bool] = None,
    ) -> dict:
        """Register or update a departure point that drive-time bands and reads measure from.

        Args:
            origin_code: Stable uppercase identifier, e.g. WEST_ASHEVILLE_PARK_AND_RIDE.
            name: Human-readable departure-point name.
            street_address: Street address of the departure point.
            municipality: Municipality of the departure point.
            state: Two-letter state code.
            time_zone: IANA zone; only America/New_York is accepted.
            active: Whether the origin may be used in new bands and reads; defaults to true
                on first registration and keeps the stored value on update.

        Returns:
            ``{"origin": {...}}`` with the stored origin record. An origin that still has an
            ACTIVE drive-time band cannot be deactivated.
        """
        for field_name, value in (
            ("origin_code", origin_code),
            ("name", name),
            ("street_address", street_address),
            ("municipality", municipality),
            ("state", state),
            ("time_zone", time_zone),
        ):
            failure = self._require_str(field_name, value, field_name)
            if failure:
                return failure
        if active is not None and not isinstance(active, bool):
            return _error("INVALID_TYPE", "active must be a boolean.", "active")
        if not origin_code.strip():
            return _error("INVALID_ORIGIN_CODE", "origin_code must not be empty.", "origin_code")
        if time_zone != TIME_ZONE:
            return _error(
                "INVALID_TIME_ZONE",
                f"Only {TIME_ZONE} is accepted for county origins.",
                "time_zone",
            )
        existing = self.config.origins.get(origin_code)
        resolved_active = True if active is None and existing is None else active
        if resolved_active is None:
            resolved_active = existing.active if existing is not None else True
        if resolved_active is False:
            blocking = [
                b.band_id
                for b in self._active_bands(origin_code=origin_code)
            ]
            if blocking:
                return _error(
                    "ORIGIN_HAS_ACTIVE_BANDS",
                    f"Origin {origin_code} still has ACTIVE drive-time band(s) "
                    f"{', '.join(sorted(blocking))}; supersede them before deactivating.",
                    "active",
                )
        origin = Origin(
            origin_code=origin_code,
            name=name,
            street_address=street_address,
            municipality=municipality,
            state=state,
            time_zone=time_zone,
            active=bool(resolved_active),
        )
        origins = dict(self.config.origins)
        origins[origin_code] = origin
        failure = self._try_commit({"origins": origins})
        if failure:
            return _error("INVALID_STATE", f"Origin could not be stored: {failure}", "origin_code")
        return {"origin": self._origin_public(origin)}

    # ------------------------------------------------------------- site reads
    @tool
    def list_sites(
        self,
        site_code: Optional[str] = None,
        site_kind: Optional[SiteKind] = None,
        day_use_parking_status: Optional[ParkingStatus] = None,
        park_road_access: Optional[ParkRoadAccess] = None,
    ) -> dict:
        """Browse the newest access profile of every mirrored park site code.

        Args:
            site_code: Filter to one shared site code, e.g. SLATE_ROCK or TURKEY_CREEK.
            site_kind: Filter by TRAILHEAD or CAMPGROUND_DAY_USE.
            day_use_parking_status: Filter by AMPLE, LIMITED, FULL, CLOSED or UNKNOWN.
            park_road_access: Filter by OPEN, RESTRICTED_ONE_WAY, RESTRICTED_CONSTRUCTION
                or CLOSED.

        Returns:
            ``{"sites": [...], "total": n}`` listing current profile versions with gate hours,
            parking, park-road access, fee and version metadata; empty when nothing matches.
        """
        checks = (
            ("site_kind", site_kind, SITE_KINDS),
            ("day_use_parking_status", day_use_parking_status, PARKING_STATUSES),
            ("park_road_access", park_road_access, PARK_ROAD_ACCESSES),
        )
        for name, value, allowed in checks:
            if value is None:
                continue
            if not isinstance(value, str) or value not in allowed:
                return _error(
                    "INVALID_FILTER_VALUE",
                    f"{name} must be one of {', '.join(allowed)}.",
                    name,
                )
        if site_code is not None and not isinstance(site_code, str):
            return _error("INVALID_FILTER_VALUE", "site_code must be a string.", "site_code")
        rows = sorted(
            (p for p in self.config.site_profiles.values() if p.is_current),
            key=lambda p: p.site_code,
        )
        if site_code is not None:
            rows = [p for p in rows if p.site_code == site_code]
        if site_kind is not None:
            rows = [p for p in rows if p.site_kind == site_kind]
        if day_use_parking_status is not None:
            rows = [p for p in rows if p.day_use_parking_status == day_use_parking_status]
        if park_road_access is not None:
            rows = [p for p in rows if p.park_road_access == park_road_access]
        return {"sites": [self._profile_public(p) for p in rows], "total": len(rows)}

    @tool
    def get_site_access(
        self,
        site_code: str,
        origin_code: Optional[str] = None,
        day_part: Optional[DayPart] = None,
    ) -> dict:
        """Show one site's current access profile, its version history and active bands.

        Args:
            site_code: Shared park site code to inspect, e.g. SLATE_ROCK or TURKEY_CREEK.
            origin_code: Narrow the returned bands to one registered origin code.
            day_part: Narrow the returned bands to WEEKDAY_AM_PEAK, WEEKDAY_MIDDAY,
                SATURDAY_MORNING, SUNDAY_MORNING or OTHER.

        Returns:
            ``{"site", "profile_history", "active_bands"}``; ``active_bands`` carries the ACTIVE
            version of each band key plus the version in force on the current local date, so a
            future-effective band and the version it will replace are both visible. It is empty
            when no band exists for the requested origin and day part.
        """
        if not isinstance(site_code, str):
            return _error("INVALID_TYPE", "site_code must be a string.", "site_code")
        current = self._current_profile(site_code)
        if current is None:
            return _error(
                "SITE_NOT_FOUND",
                f"No access profile exists for site_code {site_code}.",
                "site_code",
            )
        if origin_code is not None:
            if not isinstance(origin_code, str):
                return _error("INVALID_TYPE", "origin_code must be a string.", "origin_code")
            if origin_code not in self.config.origins:
                return _error(
                    "ORIGIN_NOT_FOUND",
                    f"No registered origin {origin_code}.",
                    "origin_code",
                )
        if day_part is not None:
            if not isinstance(day_part, str) or day_part not in DAY_PARTS:
                return _error(
                    "INVALID_FILTER_VALUE",
                    f"day_part must be one of {', '.join(DAY_PARTS)}.",
                    "day_part",
                )
        history = [
            {
                "profile_version": p.profile_version,
                "effective_from_date": p.effective_from_date,
                "recorded_at_utc": p.recorded_at_utc,
                "supersedes_profile_version": p.supersedes_profile_version,
                "is_current": p.is_current,
            }
            for p in self._profiles_for_site(site_code)
        ]
        today = self._today_local()
        scoped = [
            b
            for b in self.config.drive_time_bands.values()
            if b.site_code == site_code
            and (origin_code is None or b.origin_code == origin_code)
            and (day_part is None or b.day_part == day_part)
        ]
        selected: Dict[str, DriveTimeBand] = {}
        for band in scoped:
            if band.status == "ACTIVE":
                selected[band.band_id] = band
        keys = sorted({(b.origin_code, b.site_code, b.day_part) for b in scoped})
        for key_origin, key_site, key_day_part in keys:
            in_force = self._resolve_band(key_origin, key_site, key_day_part, today)
            if in_force is not None:
                selected[in_force.band_id] = in_force
        bands = sorted(
            selected.values(),
            key=lambda b: (
                b.site_code,
                b.origin_code,
                b.day_part,
                b.effective_from_date,
                b.band_version,
                b.band_id,
            ),
        )
        return {
            "site": self._profile_public(current),
            "profile_history": history,
            "active_bands": [self._band_public(b) for b in bands],
        }

    @tool
    def record_site_access(
        self,
        site_code: str,
        gate_open_local: str,
        gate_close_local: str,
        gate_days: str,
        day_use_parking_status: ParkingStatus,
        park_road_access: ParkRoadAccess,
        effective_from_date: str,
        change_reason: str,
        day_use_parking_spaces: Optional[int] = None,
        day_use_fee_usd: Optional[float] = None,
        fee_basis: Optional[str] = None,
    ) -> dict:
        """Publish a new immutable access profile version for a mirrored site code.

        Args:
            site_code: Shared site code already mirrored from TrailGuide; new codes are refused.
            gate_open_local: Gate opening local time as HH:MM.
            gate_close_local: Gate closing local time as HH:MM; must be later than opening.
            gate_days: ALL_DAYS or comma-separated MON,TUE,WED,THU,FRI,SAT,SUN.
            day_use_parking_status: AMPLE, LIMITED, FULL, CLOSED or UNKNOWN.
            park_road_access: OPEN, RESTRICTED_ONE_WAY, RESTRICTED_CONSTRUCTION or CLOSED.
            effective_from_date: Local date YYYY-MM-DD from which reads may apply this version.
            change_reason: Short reason recorded with the version, e.g. seasonal gate hours.
            day_use_parking_spaces: Known day-use parking space count; omit or null when uncounted.
            day_use_fee_usd: Day-use fee in USD with cents; omit or null for no fee.
            fee_basis: Fee basis such as PER_VEHICLE; required when a fee is set.

        Returns:
            ``{"site": {...}}`` with the new profile_version and superseded prior version; earlier
            reads keep their frozen values and may need retracting.
        """
        for name, value in (
            ("site_code", site_code),
            ("gate_open_local", gate_open_local),
            ("gate_close_local", gate_close_local),
            ("gate_days", gate_days),
            ("day_use_parking_status", day_use_parking_status),
            ("park_road_access", park_road_access),
            ("effective_from_date", effective_from_date),
            ("change_reason", change_reason),
        ):
            failure = self._require_str(name, value, name)
            if failure:
                return failure
        current = self._current_profile(site_code)
        if current is None:
            return _error(
                "SITE_NOT_FOUND",
                f"No access profile exists for site_code {site_code}; TrailAccess mirrors site codes, it never mints them.",
                "site_code",
            )
        opened = _parse_hhmm(gate_open_local)
        if opened is None:
            return _error(
                "INVALID_GATE_HOURS",
                "gate_open_local must be a 24-hour local time written HH:MM.",
                "gate_open_local",
            )
        closed = _parse_hhmm(gate_close_local)
        if closed is None:
            return _error(
                "INVALID_GATE_HOURS",
                "gate_close_local must be a 24-hour local time written HH:MM.",
                "gate_close_local",
            )
        if closed <= opened:
            return _error(
                "INVALID_GATE_HOURS",
                "gate_close_local must be later than gate_open_local.",
                "gate_close_local",
            )
        if not _valid_gate_days(gate_days):
            return _error(
                "INVALID_GATE_DAYS",
                "gate_days must be ALL_DAYS or a comma-separated list of MON,TUE,WED,THU,FRI,SAT,SUN.",
                "gate_days",
            )
        if day_use_parking_status not in PARKING_STATUSES:
            return _error(
                "INVALID_PARKING_STATUS",
                f"day_use_parking_status must be one of {', '.join(PARKING_STATUSES)}.",
                "day_use_parking_status",
            )
        if park_road_access not in PARK_ROAD_ACCESSES:
            return _error(
                "INVALID_PARK_ROAD_ACCESS",
                f"park_road_access must be one of {', '.join(PARK_ROAD_ACCESSES)}.",
                "park_road_access",
            )
        if day_use_parking_spaces is not None:
            spaces = _as_int(day_use_parking_spaces)
            if spaces is None or spaces < 0:
                return _error(
                    "INVALID_PARKING_SPACES",
                    "day_use_parking_spaces must be a non-negative integer, or null when uncounted.",
                    "day_use_parking_spaces",
                )
        fee: Optional[float] = None
        if day_use_fee_usd is not None:
            fee = _as_float(day_use_fee_usd)
            if fee is None or fee < 0:
                return _error(
                    "INVALID_FEE",
                    "day_use_fee_usd must be a finite non-negative amount in USD, or null for no fee.",
                    "day_use_fee_usd",
                )
        resolved_basis: Optional[str] = None
        if fee is not None:
            if not isinstance(fee_basis, str) or not fee_basis.strip():
                return _error(
                    "FEE_BASIS_REQUIRED",
                    "fee_basis such as PER_VEHICLE is required when a day-use fee is set.",
                    "fee_basis",
                )
            resolved_basis = fee_basis
        effective = _parse_date(effective_from_date)
        if effective is None:
            return _error(
                "INVALID_EFFECTIVE_DATE",
                "effective_from_date must be a real calendar date written exactly YYYY-MM-DD.",
                "effective_from_date",
            )
        newest = self._profiles_for_site(site_code)[-1]
        if effective.isoformat() < newest.effective_from_date:
            return _error(
                "BACKDATED_PROFILE",
                f"effective_from_date {effective.isoformat()} is earlier than the newest existing version's "
                f"{newest.effective_from_date}; publish a version on or after it.",
                "effective_from_date",
            )
        version = max(p.profile_version for p in self._profiles_for_site(site_code)) + 1
        profile = SiteAccessProfile(
            profile_id=f"{site_code}-V{version}",
            site_code=site_code,
            site_name=current.site_name,
            site_kind=current.site_kind,
            gate_open_local=gate_open_local,
            gate_close_local=gate_close_local,
            gate_days=gate_days,
            day_use_parking_status=day_use_parking_status,
            day_use_parking_spaces=day_use_parking_spaces,
            park_road_access=park_road_access,
            day_use_fee_usd=fee,
            fee_basis=resolved_basis,
            profile_version=version,
            effective_from_date=effective.isoformat(),
            recorded_at_utc=self.config.current_time,
            supersedes_profile_version=current.profile_version,
            change_reason=change_reason,
            is_current=True,
        )
        profiles = dict(self.config.site_profiles)
        for key, row in list(profiles.items()):
            if row.site_code == site_code:
                profiles[key] = row.model_copy(update={"is_current": False})
        profiles[profile.profile_id] = profile
        failure = self._try_commit({"site_profiles": profiles})
        if failure:
            return _error("INVALID_STATE", f"Profile could not be stored: {failure}", "site_code")
        return {"site": self._profile_public(profile)}
    def _read_public(self, row: AccessRead) -> dict:
        return {
            "read_reference": row.read_reference,
            "origin_code": row.origin_code,
            "site_code": row.site_code,
            "service_date": row.service_date,
            "departure_window_start_local": row.departure_window_start_local,
            "departure_window_end_local": row.departure_window_end_local,
            "planned_departure_local": row.planned_departure_local,
            "day_part": row.day_part,
            "band_id": row.band_id,
            "band_version": row.band_version,
            "drive_time_low_minutes": row.drive_time_low_minutes,
            "drive_time_high_minutes": row.drive_time_high_minutes,
            "distance_miles": row.distance_miles,
            "earliest_arrival_local": row.earliest_arrival_local,
            "latest_arrival_local": row.latest_arrival_local,
            "gate_open_local": row.gate_open_local,
            "gate_close_local": row.gate_close_local,
            "site_profile_version": row.site_profile_version,
            "day_use_parking_status": row.day_use_parking_status,
            "day_use_parking_spaces": row.day_use_parking_spaces,
            "park_road_access": row.park_road_access,
            "day_use_fee_usd": row.day_use_fee_usd,
            "fee_basis": row.fee_basis,
            "access_verdict": row.access_verdict,
            "restriction_codes": list(row.restriction_codes),
            "block_reason_code": row.block_reason_code,
            "notice_reference": row.notice_reference,
            "read_status": row.read_status,
            "revision": row.revision,
            "supersedes_read_reference": row.supersedes_read_reference,
            "superseded_by_read_reference": row.superseded_by_read_reference,
            "issued_at_utc": row.issued_at_utc,
            "correction_reason_code": row.correction_reason_code,
            "retraction_reason_code": row.retraction_reason_code,
            "retracted_at_utc": row.retracted_at_utc,
            "operator_note": row.operator_note,
        }

    def _compose_read(
        self,
        reference: str,
        origin_code: str,
        site_code: str,
        window: dict,
        core: dict,
        revision: int,
        supersedes: Optional[str],
        correction_reason: Optional[str],
        notice_reference: Optional[str],
        operator_note: Optional[str],
    ) -> AccessRead:
        band = core["band"]
        profile = core["profile"]
        return AccessRead(
            read_reference=reference,
            origin_code=origin_code,
            site_code=site_code,
            service_date=window["service_date"].isoformat(),
            departure_window_start_local=_fmt_hhmm(window["start"]),
            departure_window_end_local=_fmt_hhmm(window["end"]),
            planned_departure_local=_fmt_hhmm(window["planned"]),
            day_part=core["day_part"],
            band_id=band.band_id,
            band_version=band.band_version,
            drive_time_low_minutes=band.low_minutes,
            drive_time_high_minutes=band.high_minutes,
            distance_miles=band.distance_miles,
            earliest_arrival_local=_fmt_hhmm(core["earliest"]),
            latest_arrival_local=_fmt_hhmm(core["latest"]),
            gate_open_local=profile.gate_open_local,
            gate_close_local=profile.gate_close_local,
            site_profile_version=profile.profile_version,
            day_use_parking_status=profile.day_use_parking_status,
            day_use_parking_spaces=profile.day_use_parking_spaces,
            park_road_access=profile.park_road_access,
            day_use_fee_usd=profile.day_use_fee_usd,
            fee_basis=profile.fee_basis,
            access_verdict=core["verdict"],
            restriction_codes=core["restrictions"],
            block_reason_code=core["block"],
            notice_reference=notice_reference,
            read_status="CURRENT",
            revision=revision,
            supersedes_read_reference=supersedes,
            superseded_by_read_reference=None,
            issued_at_utc=self.config.current_time,
            correction_reason_code=correction_reason,
            retraction_reason_code=None,
            retracted_at_utc=None,
            operator_note=operator_note,
        )

    def _unresolved_error(self, code: str, site_code: str) -> dict:
        if code == "NO_ACTIVE_BAND":
            return _error(
                "NO_ACTIVE_BAND",
                f"No ACTIVE drive-time band is in force for this origin, site {site_code} and day part on "
                "the service date; publish a band with record_drive_time_band instead of guessing.",
                "service_date",
            )
        if code == "NO_SITE_PROFILE":
            return _error(
                "NO_SITE_PROFILE",
                f"No site access profile is in force for site_code {site_code} on the service date.",
                "service_date",
            )
        return _error(
            "PARKING_STATUS_UNKNOWN",
            f"Day-use parking status for site_code {site_code} is UNKNOWN, so no access verdict can be "
            "derived; record a known parking status with record_site_access.",
            "site_code",
        )

    # ------------------------------------------------------------ band tools
    @tool
    def record_drive_time_band(
        self,
        origin_code: str,
        site_code: str,
        day_part: DayPart,
        low_minutes: int,
        high_minutes: int,
        effective_from_date: str,
        basis_note: str,
        distance_miles: Optional[float] = None,
    ) -> dict:
        """Publish a new drive-time band version for an origin, site and day part.

        Use this when a park road closes, reopens or traffic conditions change. The prior
        ACTIVE band for the same origin, site and day part becomes SUPERSEDED and stays
        readable, and already issued access reads keep their frozen minutes. A version applies
        only from its effective_from_date, so service dates before that date keep resolving the
        prior version even though it is flagged SUPERSEDED.

        Args:
            origin_code: Registered origin code, e.g. WEST_ASHEVILLE_PARK_AND_RIDE.
            site_code: Shared park site code with an access profile, e.g. SLATE_ROCK.
            day_part: WEEKDAY_AM_PEAK, WEEKDAY_MIDDAY, SATURDAY_MORNING, SUNDAY_MORNING or OTHER.
            low_minutes: Optimistic drive duration in whole minutes; must be positive.
            high_minutes: Pessimistic drive duration in whole minutes; at least low_minutes.
            effective_from_date: Local date YYYY-MM-DD from which reads may apply this band.
            basis_note: Short basis, e.g. park road reopened or construction detour.
            distance_miles: Driving distance in miles; omit when not published.

        Returns:
            ``{"band": {...}}`` with the new band_id, band_version, ACTIVE status and the
            superseded prior band_id.
        """
        for name, value in (
            ("origin_code", origin_code),
            ("site_code", site_code),
            ("day_part", day_part),
            ("effective_from_date", effective_from_date),
            ("basis_note", basis_note),
        ):
            failure = self._require_str(name, value, name)
            if failure:
                return failure
        origin = self.config.origins.get(origin_code)
        if origin is None:
            return _error(
                "ORIGIN_NOT_FOUND",
                f"No registered origin {origin_code}; register it with register_origin first.",
                "origin_code",
            )
        if not origin.active:
            return _error(
                "ORIGIN_INACTIVE",
                f"Origin {origin_code} is inactive and cannot carry new drive-time bands.",
                "origin_code",
            )
        if self._current_profile(site_code) is None:
            return _error(
                "SITE_NOT_FOUND",
                f"No access profile exists for site_code {site_code}.",
                "site_code",
            )
        if day_part not in DAY_PARTS:
            return _error(
                "INVALID_DAY_PART",
                f"day_part must be one of {', '.join(DAY_PARTS)}.",
                "day_part",
            )
        low = _as_int(low_minutes)
        high = _as_int(high_minutes)
        if low is None or high is None:
            return _error(
                "INVALID_BAND_RANGE",
                "low_minutes and high_minutes must be whole numbers of minutes.",
                "low_minutes",
            )
        if low < 1 or high < 1:
            return _error(
                "INVALID_BAND_RANGE",
                "low_minutes and high_minutes must both be positive.",
                "low_minutes" if low < 1 else "high_minutes",
            )
        if high < low:
            return _error(
                "INVALID_BAND_RANGE",
                "high_minutes must be greater than or equal to low_minutes.",
                "high_minutes",
            )
        distance: Optional[float] = None
        if distance_miles is not None:
            distance = _as_float(distance_miles)
            if distance is None or distance < 0:
                return _error(
                    "INVALID_DISTANCE",
                    "distance_miles must be a finite non-negative number, or omitted.",
                    "distance_miles",
                )
        effective = _parse_date(effective_from_date)
        if effective is None:
            return _error(
                "INVALID_EFFECTIVE_DATE",
                "effective_from_date must be a real calendar date written exactly YYYY-MM-DD.",
                "effective_from_date",
            )
        key_rows = [
            b
            for b in self.config.drive_time_bands.values()
            if b.origin_code == origin_code
            and b.site_code == site_code
            and b.day_part == day_part
        ]
        key_rows.sort(key=lambda b: (b.effective_from_date, b.band_version, b.band_id))
        if key_rows and effective.isoformat() < key_rows[-1].effective_from_date:
            return _error(
                "BACKDATED_BAND",
                f"effective_from_date {effective.isoformat()} is earlier than the newest existing band's "
                f"{key_rows[-1].effective_from_date}; publish a band on or after it.",
                "effective_from_date",
            )
        prior = next((b for b in key_rows if b.status == "ACTIVE"), None)
        version = max((b.band_version for b in key_rows), default=0) + 1
        candidate_id, next_seq = self._peek_band_id()
        band = DriveTimeBand(
            band_id=candidate_id,
            origin_code=origin_code,
            site_code=site_code,
            day_part=day_part,
            low_minutes=low,
            high_minutes=high,
            distance_miles=distance,
            basis_note=basis_note,
            band_version=version,
            effective_from_date=effective.isoformat(),
            recorded_at_utc=self.config.current_time,
            status="ACTIVE",
            supersedes_band_id=prior.band_id if prior is not None else None,
        )
        bands = dict(self.config.drive_time_bands)
        for key, row in list(bands.items()):
            if (
                row.origin_code == origin_code
                and row.site_code == site_code
                and row.day_part == day_part
                and row.status == "ACTIVE"
            ):
                bands[key] = row.model_copy(update={"status": "SUPERSEDED"})
        bands[candidate_id] = band
        failure = self._try_commit({"drive_time_bands": bands, "band_seq": next_seq})
        if failure:
            return _error("INVALID_STATE", f"Band could not be stored: {failure}", "site_code")
        return {"band": self._band_public(band)}

    # --------------------------------------------------------- preview / issue
    @tool
    def preview_access_window(
        self,
        origin_code: str,
        site_code: str,
        service_date: str,
        departure_window_start_local: str,
        departure_window_end_local: str,
        planned_departure_local: str,
    ) -> dict:
        """Resolve a candidate origin, site and dated departure window without issuing anything.

        Issues no read reference and persists nothing, so a mistaken comparison never reaches
        the organizer's case. Resolves the ACTIVE band and the site profile in force on the
        service date and computes arrival times and the access verdict.

        Args:
            origin_code: Registered origin code, e.g. WEST_ASHEVILLE_PARK_AND_RIDE.
            site_code: Shared park site code, e.g. SLATE_ROCK or TURKEY_CREEK.
            service_date: Local service date as YYYY-MM-DD; today or later in America/New_York.
            departure_window_start_local: Local window start as HH:MM on the service date.
            departure_window_end_local: Local window end as HH:MM; later than the start.
            planned_departure_local: Local departure as HH:MM inside the window.

        Returns:
            ``{"resolved": true, ...}`` with the band, site profile, arrival times, verdict,
            restriction and block codes; or ``resolved: false`` with an unresolved_reason_code
            of NO_ACTIVE_BAND, NO_SITE_PROFILE, PARKING_STATUS_UNKNOWN or WINDOW_PASSED.
        """
        failure, window = self._check_window(
            origin_code,
            site_code,
            service_date,
            departure_window_start_local,
            departure_window_end_local,
            planned_departure_local,
        )
        if failure:
            return failure
        assert window is not None
        core = self._resolve_core(
            origin_code, site_code, window["service_date"], window["planned"]
        )
        result = {
            "resolved": False,
            "unresolved_reason_code": None,
            "origin_code": origin_code,
            "site_code": site_code,
            "service_date": window["service_date"].isoformat(),
            "departure_window_start_local": _fmt_hhmm(window["start"]),
            "departure_window_end_local": _fmt_hhmm(window["end"]),
            "planned_departure_local": _fmt_hhmm(window["planned"]),
            "day_part": core["day_part"],
            "band": None,
            "site_profile": None,
            "earliest_arrival_local": None,
            "latest_arrival_local": None,
            "access_verdict": None,
            "restriction_codes": [],
            "block_reason_code": None,
        }
        if core["unresolved"] is not None:
            result["unresolved_reason_code"] = core["unresolved"]
            return result
        if self._window_passed(window["service_date"], window["planned"]):
            result["unresolved_reason_code"] = "WINDOW_PASSED"
            return result
        band = core["band"]
        profile = core["profile"]
        result.update(
            {
                "resolved": True,
                "band": {
                    "band_id": band.band_id,
                    "band_version": band.band_version,
                    "low_minutes": band.low_minutes,
                    "high_minutes": band.high_minutes,
                    "distance_miles": band.distance_miles,
                },
                "site_profile": {
                    "profile_version": profile.profile_version,
                    "gate_open_local": profile.gate_open_local,
                    "gate_close_local": profile.gate_close_local,
                    "gate_days": profile.gate_days,
                    "day_use_parking_status": profile.day_use_parking_status,
                    "day_use_parking_spaces": profile.day_use_parking_spaces,
                    "park_road_access": profile.park_road_access,
                    "day_use_fee_usd": profile.day_use_fee_usd,
                    "fee_basis": profile.fee_basis,
                },
                "earliest_arrival_local": _fmt_hhmm(core["earliest"]),
                "latest_arrival_local": _fmt_hhmm(core["latest"]),
                "access_verdict": core["verdict"],
                "restriction_codes": list(core["restrictions"]),
                "block_reason_code": core["block"],
            }
        )
        return result

    @tool
    def publish_access_read(
        self,
        origin_code: str,
        site_code: str,
        service_date: str,
        departure_window_start_local: str,
        departure_window_end_local: str,
        planned_departure_local: str,
        notice_reference: Optional[str] = None,
        operator_note: Optional[str] = None,
    ) -> dict:
        """Issue the numbered access read the organizer cites for one dated departure window.

        Re-resolves the ACTIVE drive-time band and the site profile in force on the service
        date, freezes them into a new immutable read with revision 1 and CURRENT status,
        records a PUBLISHED event, and mints the read_reference. A NOT_USABLE verdict is a
        completed answer carrying its block_reason_code, not a refusal.

        Args:
            origin_code: Registered origin code the drive time is measured from.
            site_code: Shared park site code, e.g. SLATE_ROCK or TURKEY_CREEK.
            service_date: Local service date as YYYY-MM-DD; today or later.
            departure_window_start_local: Local window start as HH:MM on the service date.
            departure_window_end_local: Local window end as HH:MM; later than the start.
            planned_departure_local: Local departure as HH:MM inside the window.
            notice_reference: Opaque ranger notice reference recorded for traceability; omit when none.
            operator_note: Short coordinator note retained on the read, e.g. a parking caveat.

        Returns:
            The stored read with its read_reference, frozen band, arrival times, gate hours,
            parking, road access, fee, verdict and status. Refuses DUPLICATE_CURRENT_READ
            naming the existing read when the same window is already CURRENT.
        """
        failure, window = self._check_window(
            origin_code,
            site_code,
            service_date,
            departure_window_start_local,
            departure_window_end_local,
            planned_departure_local,
        )
        if failure:
            return failure
        assert window is not None
        if notice_reference is not None and not isinstance(notice_reference, str):
            return _error("INVALID_TYPE", "notice_reference must be a string or null.", "notice_reference")
        if operator_note is not None and not isinstance(operator_note, str):
            return _error("INVALID_TYPE", "operator_note must be a string or null.", "operator_note")
        stamp = window["service_date"].isoformat()
        start_text = _fmt_hhmm(window["start"])
        end_text = _fmt_hhmm(window["end"])
        existing = self._find_current_read(origin_code, site_code, stamp, start_text, end_text)
        if existing is not None:
            return _error(
                "DUPLICATE_CURRENT_READ",
                f"A CURRENT read {existing.read_reference} already exists for this origin, site, service "
                "date and window; correct or retract it instead.",
                "departure_window_start_local",
            )
        if self._window_passed(window["service_date"], window["planned"]):
            return _error(
                "WINDOW_PASSED",
                f"The planned departure {_fmt_hhmm(window['planned'])} on {stamp} has already passed; a read "
                "cannot be published for a window in the past.",
                "planned_departure_local",
            )
        core = self._resolve_core(origin_code, site_code, window["service_date"], window["planned"])
        if core["unresolved"] is not None:
            return self._unresolved_error(core["unresolved"], site_code)
        reference, next_read_seq = self._peek_read_reference()
        event_id, next_event_seq = self._peek_event_id()
        read = self._compose_read(
            reference,
            origin_code,
            site_code,
            window,
            core,
            1,
            None,
            None,
            notice_reference,
            operator_note,
        )
        event = AccessReadEvent(
            event_id=event_id,
            read_reference=reference,
            event_kind="PUBLISHED",
            occurred_at_utc=self.config.current_time,
            reason_code=None,
            note=operator_note,
        )
        reads = dict(self.config.access_reads)
        reads[reference] = read
        events = dict(self.config.access_read_events)
        events[event_id] = event
        failure = self._try_commit(
            {
                "access_reads": reads,
                "access_read_events": events,
                "read_seq": next_read_seq,
                "event_seq": next_event_seq,
            }
        )
        if failure:
            return _error("INVALID_STATE", f"Access read could not be stored: {failure}", "read_reference")
        return self._read_public(read)
    # ------------------------------------------------------- correct / retract
    @tool
    def correct_access_read(
        self,
        read_reference: str,
        correction_reason_code: CorrectionReasonCode,
        site_code: Optional[str] = None,
        origin_code: Optional[str] = None,
        service_date: Optional[str] = None,
        departure_window_start_local: Optional[str] = None,
        departure_window_end_local: Optional[str] = None,
        planned_departure_local: Optional[str] = None,
        notice_reference: Optional[str] = None,
        operator_note: Optional[str] = None,
    ) -> dict:
        """Issue the next numbered revision of a wrongly keyed or computed access read.

        The corrected key is built from any supplied overrides falling back to the existing
        read; the ACTIVE band and site profile in force are re-resolved and the verdict is
        always derived, never accepted from the caller. The new read gets revision+1 and
        CURRENT status, the earlier revision becomes SUPERSEDED with its superseded_by link,
        and a CORRECTED event is recorded. A RETRACTED read cannot be corrected.

        Args:
            read_reference: The read being corrected, e.g. TA-0007.
            correction_reason_code: WRONG_SITE, WRONG_ORIGIN, WRONG_SERVICE_DATE,
                WRONG_DEPARTURE_WINDOW, WRONG_BAND_APPLIED or TRANSCRIPTION_ERROR.
            site_code: Corrected shared site code; omit to keep the existing one.
            origin_code: Corrected registered origin code; omit to keep the existing one.
            service_date: Corrected local service date as YYYY-MM-DD; omit to keep the existing one.
            departure_window_start_local: Corrected local window start as HH:MM; omit to keep.
            departure_window_end_local: Corrected local window end as HH:MM; omit to keep.
            planned_departure_local: Corrected local planned departure inside the window; omit to keep.
            notice_reference: Replacement opaque ranger notice reference; omit to keep.
            operator_note: Replacement coordinator note; omit to keep.

        Returns:
            The new CURRENT read with its fresh read_reference, revision, supersedes link and
            derived verdict. Refuses RETRACTED_READ_NOT_CORRECTABLE, NO_CHANGE,
            DUPLICATE_CURRENT_READ and WINDOW_PASSED.
        """
        if not isinstance(read_reference, str):
            return _error("INVALID_TYPE", "read_reference must be a string.", "read_reference")
        old = self.config.access_reads.get(read_reference)
        if old is None:
            return _error(
                "READ_NOT_FOUND",
                f"No access read {read_reference} exists.",
                "read_reference",
            )
        if old.read_status == "RETRACTED":
            return _error(
                "RETRACTED_READ_NOT_CORRECTABLE",
                f"{read_reference} is RETRACTED and may not be corrected; publish a fresh read.",
                "read_reference",
            )
        if (
            not isinstance(correction_reason_code, str)
            or correction_reason_code not in CORRECTION_REASON_CODES
        ):
            return _error(
                "INVALID_CORRECTION_REASON",
                f"correction_reason_code must be one of {', '.join(CORRECTION_REASON_CODES)}.",
                "correction_reason_code",
            )
        for name, value in (
            ("notice_reference", notice_reference),
            ("operator_note", operator_note),
        ):
            if value is not None and not isinstance(value, str):
                return _error("INVALID_TYPE", f"{name} must be a string or null.", name)
        new_site = old.site_code if site_code is None else site_code
        new_origin = old.origin_code if origin_code is None else origin_code
        new_date = old.service_date if service_date is None else service_date
        new_start = (
            old.departure_window_start_local
            if departure_window_start_local is None
            else departure_window_start_local
        )
        new_end = (
            old.departure_window_end_local
            if departure_window_end_local is None
            else departure_window_end_local
        )
        new_planned = (
            old.planned_departure_local
            if planned_departure_local is None
            else planned_departure_local
        )
        failure, window = self._check_window(
            new_origin, new_site, new_date, new_start, new_end, new_planned
        )
        if failure:
            return failure
        assert window is not None
        resolved_note = old.operator_note if operator_note is None else operator_note
        resolved_notice = old.notice_reference if notice_reference is None else notice_reference
        stamp = window["service_date"].isoformat()
        start_text = _fmt_hhmm(window["start"])
        end_text = _fmt_hhmm(window["end"])
        planned_text = _fmt_hhmm(window["planned"])
        unchanged = (
            new_origin == old.origin_code
            and new_site == old.site_code
            and stamp == old.service_date
            and start_text == old.departure_window_start_local
            and end_text == old.departure_window_end_local
            and planned_text == old.planned_departure_local
            and resolved_notice == old.notice_reference
            and resolved_note == old.operator_note
        )
        if unchanged:
            return _error(
                "NO_CHANGE",
                f"The correction changes no field of {read_reference}; supply the corrected site, origin, "
                "service date, window, planned departure, notice reference or note.",
                "correction_reason_code",
            )
        existing = self._find_current_read(
            new_origin, new_site, stamp, start_text, end_text, exclude=read_reference
        )
        if existing is not None:
            return _error(
                "DUPLICATE_CURRENT_READ",
                f"A CURRENT read {existing.read_reference} already exists for this origin, site, service "
                "date and window; correct or retract that read instead.",
                "departure_window_start_local",
            )
        if self._window_passed(window["service_date"], window["planned"]):
            return _error(
                "WINDOW_PASSED",
                f"The corrected planned departure {planned_text} on {stamp} has already passed; retire the "
                f"read {read_reference} with retract_access_read instead.",
                "planned_departure_local",
            )
        core = self._resolve_core(new_origin, new_site, window["service_date"], window["planned"])
        if core["unresolved"] is not None:
            return self._unresolved_error(core["unresolved"], new_site)
        reference, next_read_seq = self._peek_read_reference()
        event_id, next_event_seq = self._peek_event_id()
        read = self._compose_read(
            reference,
            new_origin,
            new_site,
            window,
            core,
            old.revision + 1,
            read_reference,
            correction_reason_code,
            resolved_notice,
            resolved_note,
        )
        event = AccessReadEvent(
            event_id=event_id,
            read_reference=reference,
            event_kind="CORRECTED",
            occurred_at_utc=self.config.current_time,
            reason_code=correction_reason_code,
            note=resolved_note,
        )
        reads = dict(self.config.access_reads)
        reads[read_reference] = old.model_copy(
            update={
                "read_status": "SUPERSEDED",
                "superseded_by_read_reference": reference,
            }
        )
        reads[reference] = read
        events = dict(self.config.access_read_events)
        events[event_id] = event
        failure = self._try_commit(
            {
                "access_reads": reads,
                "access_read_events": events,
                "read_seq": next_read_seq,
                "event_seq": next_event_seq,
            }
        )
        if failure:
            return _error("INVALID_STATE", f"Correction could not be stored: {failure}", "read_reference")
        return self._read_public(read)

    @tool
    def retract_access_read(
        self,
        read_reference: str,
        retraction_reason_code: RetractionReasonCode,
        operator_note: Optional[str] = None,
    ) -> dict:
        """Withdraw a read whose access facts changed or which was issued in error.

        The read becomes RETRACTED and may no longer be cited, while its frozen band,
        arrivals, gate hours, parking, road access, verdict and supersession links stay
        readable. Retraction never changes the site profile or the band, and never states
        whether a trail is closed - that is the ranger's fact.

        Args:
            read_reference: The read being withdrawn, e.g. TA-0007.
            retraction_reason_code: PARK_ROAD_CLOSED, GATE_HOURS_CHANGED, PARKING_FULL,
                SITE_UNAVAILABLE, ISSUED_IN_ERROR or BAND_SUPERSEDED.
            operator_note: Short note explaining the withdrawal, stored on the read and event.

        Returns:
            The withdrawn read's reference, site, service date, RETRACTED status, revision,
            frozen verdict, retraction reason and UTC retraction instant.
        """
        if not isinstance(read_reference, str):
            return _error("INVALID_TYPE", "read_reference must be a string.", "read_reference")
        old = self.config.access_reads.get(read_reference)
        if old is None:
            return _error(
                "READ_NOT_FOUND",
                f"No access read {read_reference} exists.",
                "read_reference",
            )
        if old.read_status == "RETRACTED":
            return _error(
                "READ_ALREADY_RETRACTED",
                f"{read_reference} is already RETRACTED.",
                "read_reference",
            )
        if (
            not isinstance(retraction_reason_code, str)
            or retraction_reason_code not in RETRACTION_REASON_CODES
        ):
            return _error(
                "INVALID_RETRACTION_REASON",
                f"retraction_reason_code must be one of {', '.join(RETRACTION_REASON_CODES)}.",
                "retraction_reason_code",
            )
        if operator_note is not None and not isinstance(operator_note, str):
            return _error("INVALID_TYPE", "operator_note must be a string or null.", "operator_note")
        note = old.operator_note if operator_note is None else operator_note
        retracted = old.model_copy(
            update={
                "read_status": "RETRACTED",
                "retraction_reason_code": retraction_reason_code,
                "retracted_at_utc": self.config.current_time,
                "operator_note": note,
            }
        )
        event_id, next_event_seq = self._peek_event_id()
        event = AccessReadEvent(
            event_id=event_id,
            read_reference=read_reference,
            event_kind="RETRACTED",
            occurred_at_utc=self.config.current_time,
            reason_code=retraction_reason_code,
            note=note,
        )
        reads = dict(self.config.access_reads)
        reads[read_reference] = retracted
        events = dict(self.config.access_read_events)
        events[event_id] = event
        failure = self._try_commit(
            {
                "access_reads": reads,
                "access_read_events": events,
                "event_seq": next_event_seq,
            }
        )
        if failure:
            return _error("INVALID_STATE", f"Retraction could not be stored: {failure}", "read_reference")
        return {
            "read_reference": retracted.read_reference,
            "site_code": retracted.site_code,
            "service_date": retracted.service_date,
            "read_status": retracted.read_status,
            "revision": retracted.revision,
            "access_verdict": retracted.access_verdict,
            "block_reason_code": retracted.block_reason_code,
            "supersedes_read_reference": retracted.supersedes_read_reference,
            "superseded_by_read_reference": retracted.superseded_by_read_reference,
            "retraction_reason_code": retracted.retraction_reason_code,
            "retracted_at_utc": retracted.retracted_at_utc,
            "operator_note": retracted.operator_note,
        }

    # ------------------------------------------------------------- read tools
    @tool
    def get_access_read(self, read_reference: str) -> dict:
        """Read one issued access read back by its reference.

        Args:
            read_reference: Desk-issued read identifier, e.g. TA-0007.

        Returns:
            ``{"read": {...}, "events": [...]}`` with the frozen band and site profile values,
            arrivals, gate hours, parking, road access, fee, verdict, status, revision and
            supersession links, plus every PUBLISHED, CORRECTED and RETRACTED event of the read.
        """
        if not isinstance(read_reference, str):
            return _error("INVALID_TYPE", "read_reference must be a string.", "read_reference")
        row = self.config.access_reads.get(read_reference)
        if row is None:
            return _error(
                "READ_NOT_FOUND",
                f"No access read {read_reference} exists.",
                "read_reference",
            )
        return {
            "read": self._read_public(row),
            "events": [self._event_public(e) for e in self._read_events(read_reference)],
        }

    @tool
    def list_access_reads(
        self,
        site_code: Optional[str] = None,
        origin_code: Optional[str] = None,
        service_date_from: Optional[str] = None,
        service_date_to: Optional[str] = None,
        read_status: Optional[ReadStatus] = None,
        access_verdict: Optional[AccessVerdict] = None,
        include_events: Optional[bool] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List issued access reads newest first, with optional events, for history and comparison.

        Args:
            site_code: Filter to one shared site code.
            origin_code: Filter to one registered origin code.
            service_date_from: Inclusive lower bound on service_date as YYYY-MM-DD.
            service_date_to: Inclusive upper bound on service_date as YYYY-MM-DD.
            read_status: CURRENT, SUPERSEDED or RETRACTED.
            access_verdict: USABLE, USABLE_WITH_RESTRICTION or NOT_USABLE.
            include_events: Include each read's PUBLISHED, CORRECTED and RETRACTED events.
            limit: Page size 1-100; default 25.
            offset: Rows to skip; default 0.

        Returns:
            ``{"reads": [...], "total", "limit", "offset", "has_more"}``; each row carries its
            frozen band, arrivals, verdict, status and supersession links.
        """
        for name, value in (
            ("site_code", site_code),
            ("origin_code", origin_code),
        ):
            if value is not None and not isinstance(value, str):
                return _error("INVALID_FILTER_VALUE", f"{name} must be a string.", name)
        if read_status is not None and (
            not isinstance(read_status, str)
            or read_status not in ("CURRENT", "SUPERSEDED", "RETRACTED")
        ):
            return _error(
                "INVALID_FILTER_VALUE",
                "read_status must be CURRENT, SUPERSEDED or RETRACTED.",
                "read_status",
            )
        if access_verdict is not None and (
            not isinstance(access_verdict, str) or access_verdict not in ACCESS_VERDICTS
        ):
            return _error(
                "INVALID_FILTER_VALUE",
                f"access_verdict must be one of {', '.join(ACCESS_VERDICTS)}.",
                "access_verdict",
            )
        if include_events is not None and not isinstance(include_events, bool):
            return _error("INVALID_FILTER_VALUE", "include_events must be a boolean.", "include_events")
        lower: Optional[str] = None
        upper: Optional[str] = None
        if service_date_from is not None:
            parsed = _parse_date(service_date_from)
            if parsed is None:
                return _error(
                    "INVALID_DATE_RANGE",
                    "service_date_from must be a real calendar date written exactly YYYY-MM-DD.",
                    "service_date_from",
                )
            lower = parsed.isoformat()
        if service_date_to is not None:
            parsed = _parse_date(service_date_to)
            if parsed is None:
                return _error(
                    "INVALID_DATE_RANGE",
                    "service_date_to must be a real calendar date written exactly YYYY-MM-DD.",
                    "service_date_to",
                )
            upper = parsed.isoformat()
        if lower is not None and upper is not None and lower > upper:
            return _error(
                "INVALID_DATE_RANGE",
                "service_date_from must not be later than service_date_to.",
                "service_date_from",
            )
        page_limit = 25
        if limit is not None:
            parsed_limit = _as_int(limit)
            if parsed_limit is None or parsed_limit < 1 or parsed_limit > 100:
                return _error(
                    "INVALID_PAGE",
                    "limit must be a whole number between 1 and 100.",
                    "limit",
                )
            page_limit = parsed_limit
        page_offset = 0
        if offset is not None:
            parsed_offset = _as_int(offset)
            if parsed_offset is None or parsed_offset < 0:
                return _error(
                    "INVALID_PAGE",
                    "offset must be a non-negative whole number.",
                    "offset",
                )
            page_offset = parsed_offset
        rows = list(self.config.access_reads.values())
        if site_code is not None:
            rows = [r for r in rows if r.site_code == site_code]
        if origin_code is not None:
            rows = [r for r in rows if r.origin_code == origin_code]
        if lower is not None:
            rows = [r for r in rows if r.service_date >= lower]
        if upper is not None:
            rows = [r for r in rows if r.service_date <= upper]
        if read_status is not None:
            rows = [r for r in rows if r.read_status == read_status]
        if access_verdict is not None:
            rows = [r for r in rows if r.access_verdict == access_verdict]
        rows.sort(
            key=lambda r: (r.service_date, r.issued_at_utc, r.read_reference), reverse=True
        )
        total = len(rows)
        page = rows[page_offset : page_offset + page_limit]
        listed = []
        for row in page:
            item = self._read_public(row)
            if include_events:
                item["events"] = [self._event_public(e) for e in self._read_events(row.read_reference)]
            listed.append(item)
        return {
            "reads": listed,
            "total": total,
            "limit": page_limit,
            "offset": page_offset,
            "has_more": page_offset + len(page) < total,
        }


class MainModel(BaseModel):
    """Complete TrailAccess state."""

    current_time: str = Field(default=OPENING_INSTANT, description="Current UTC instant.")
    origins: Dict[str, Origin] = Field(
        default_factory=_seed_origins, description="Registered departure points by origin_code."
    )
    site_profiles: Dict[str, SiteAccessProfile] = Field(
        default_factory=_seed_profiles, description="Site access profile versions by profile_id."
    )
    drive_time_bands: Dict[str, DriveTimeBand] = Field(
        default_factory=_seed_bands, description="Drive-time band versions by band_id."
    )
    access_reads: Dict[str, AccessRead] = Field(
        default_factory=dict, description="Issued access reads by read_reference."
    )
    access_read_events: Dict[str, AccessReadEvent] = Field(
        default_factory=dict, description="Append-only read events by event_id."
    )
    band_seq: int = Field(default=2, description="Last issued drive-time band sequence number.")
    read_seq: int = Field(default=0, description="Last issued access read sequence number.")
    event_seq: int = Field(default=0, description="Last issued read event sequence number.")


DATABASE_SCHEMA = [
    Origin,
    SiteAccessProfile,
    DriveTimeBand,
    AccessRead,
    AccessReadEvent,
    MainModel,
]

TOOL_CLASS = TrailAccess
