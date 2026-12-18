"""PortPermit: offline scoped-airspace permission desk for Marlowe Ridge Geomatics' Felton Yard.

Coordinator June Alvarado's desk for the VOL-WESTBLUFF survey volume. It owns the offline
airspace brief, restriction notices and the scoped, withdrawable, expirable permissions that
the flight-control desk re-validates before dock unlock. It never touches dock or vehicle state.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

UTC = timezone.utc
DISPLAY_TIMEZONE = "America/Los_Angeles"
CURRENT_INSTANT = "2026-07-20T14:00:00Z"

try:  # zoneinfo ships with Python 3.9+; fall back to July's fixed PDT offset
    from zoneinfo import ZoneInfo

    _DISPLAY_TZ = ZoneInfo(DISPLAY_TIMEZONE)
except Exception:  # pragma: no cover - only when tzdata is unavailable
    _DISPLAY_TZ = timezone(timedelta(hours=-7))

InstantStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]


class Refusal(Exception):
    """A controlled business refusal: no state change, error envelope returned."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"success": False, "error": error}


def _refuse(code: str, message: str, field: Optional[str] = None) -> None:
    raise Refusal(code, message, field)


# ---------------------------------------------------------------------------
# instant / local-time helpers
# ---------------------------------------------------------------------------
def _parse_instant(value: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        _refuse("INVALID_INSTANT", "A UTC ISO-8601 instant string is required.", "at_instant")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        _refuse(
            "INVALID_INSTANT",
            f"{value!r} is not an ISO-8601 instant; supply a calendar date and time such as 2026-07-20T14:00:00Z.",
            "at_instant",
        )
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _fmt(instant: datetime) -> str:
    instant = instant.astimezone(UTC)
    if instant.microsecond:
        return instant.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return instant.strftime("%Y-%m-%dT%H:%M:%SZ")


def _norm_instant(value: str) -> str:
    return _fmt(_parse_instant(value))


def _local(instant: datetime) -> datetime:
    return instant.astimezone(_DISPLAY_TZ)


def _local_iso(value: str) -> str:
    return _parse_instant(value).astimezone(_DISPLAY_TZ).isoformat()


def _clock_minutes(clock: str) -> int:
    hours, _, minutes = clock.partition(":")
    return int(hours) * 60 + int(minutes)


def _local_window_text(start: str, end: str) -> str:
    local_start = _local(_parse_instant(start))
    local_end = _local(_parse_instant(end))
    zone_name = local_start.tzname() or "PDT"
    return f"{local_start.strftime('%Y-%m-%d %H:%M')}-{local_end.strftime('%H:%M')} {zone_name}"


def _window_local(start: str, end: str) -> dict:
    return {
        "start": _local_iso(start),
        "end": _local_iso(end),
        "timezone": DISPLAY_TIMEZONE,
    }


def _window_in_day_operations(volume: dict, window_start: str, window_end: str) -> bool:
    local_start = _local(_parse_instant(window_start))
    local_end = _local(_parse_instant(window_end))
    if local_start.date() != local_end.date():
        return False
    open_minutes = _clock_minutes(volume["day_operations_local_start"])
    close_minutes = _clock_minutes(volume["day_operations_local_end"])
    day = local_start.date()
    open_local = local_start.replace(
        year=day.year,
        month=day.month,
        day=day.day,
        hour=open_minutes // 60,
        minute=open_minutes % 60,
        second=0,
        microsecond=0,
    )
    close_local = local_start.replace(
        year=day.year,
        month=day.month,
        day=day.day,
        hour=close_minutes // 60,
        minute=close_minutes % 60,
        second=0,
        microsecond=0,
    )
    return open_local <= local_start and local_end <= close_local


def _scope_line(permission: dict, volume_id: str) -> str:
    start = _parse_instant(permission["window_start"])
    end = _parse_instant(permission["window_end"])
    local_start = _local(start)
    local_end = _local(end)
    zone_name = local_start.tzname() or "PDT"
    return (
        f"{permission['dock_id']} / {permission['vehicle_id']} / {permission['case_id']} / "
        f"{permission['mission_id']} - {volume_id} - {permission['altitude_ft_agl']} ft AGL - "
        f"{local_start.strftime('%Y-%m-%d %H:%M')}-{local_end.strftime('%H:%M')} {zone_name} "
        f"({start.strftime('%H:%M')}Z-{end.strftime('%H:%M')}Z)"
    )


def _validity(permission: dict, at_instant: str) -> tuple:
    status = permission.get("status")
    if status == "WITHDRAWN":
        return False, "WITHDRAWN"
    if status == "EXPIRED":
        return False, "EXPIRED"
    if status == "PENDING":
        return False, "NOT_GRANTED"
    at = _parse_instant(at_instant)
    if at < _parse_instant(permission["window_start"]):
        return False, "NOT_YET_IN_FORCE"
    if at >= _parse_instant(permission["window_end"]):
        return False, "WINDOW_ENDED"
    if status != "GRANTED":
        return False, "NOT_GRANTED"
    return True, None


def _notice_payload(notice: dict, at_instant: str) -> dict:
    at = _parse_instant(at_instant)
    cancelled_at = notice.get("cancelled_at")
    cancelled_at_observation = cancelled_at is not None and _parse_instant(cancelled_at) <= at
    if cancelled_at_observation:
        status = "CANCELLED"
    elif _parse_instant(notice["effective_start"]) > at:
        status = "SCHEDULED"
    else:
        status = "ACTIVE"
    in_force = (
        not cancelled_at_observation
        and _parse_instant(notice["effective_start"]) <= at < _parse_instant(notice["effective_end"])
    )
    return {
        "notice_id": notice["notice_id"],
        "volume_id": notice["volume_id"],
        "classification": notice["classification"],
        "altitude_lower_ft_agl": notice["altitude_lower_ft_agl"],
        "altitude_upper_ft_agl": notice["altitude_upper_ft_agl"],
        "effective_start": notice["effective_start"],
        "effective_end": notice["effective_end"],
        "effective_window_local": _window_local(notice["effective_start"], notice["effective_end"]),
        "issued_at": notice["issued_at"],
        "recorded_at": notice["recorded_at"],
        "status": status,
        "cancelled_at": cancelled_at,
        "summary": notice["summary"],
        "replaces_notice_id": notice.get("replaces_notice_id"),
        "in_force_at_instant": in_force,
    }


def _dock_suffix(dock_id: str) -> str:
    parts = [part for part in dock_id.split("-") if part]
    raw = parts[-1] if parts else dock_id
    cleaned = "".join(character for character in raw if character.isalnum()).upper()
    return cleaned or "D0"


def _next_permission_id(state: dict, dock_id: str, window_start: str) -> str:
    local_date = _local(_parse_instant(window_start)).strftime("%Y-%m%d")
    prefix = f"PERM-{local_date}-{_dock_suffix(dock_id)}-"
    highest = 0
    for permission_id in state["permissions"]:
        if permission_id.startswith(prefix):
            tail = permission_id[len(prefix):]
            if tail.isdigit():
                highest = max(highest, int(tail))
    candidate = highest + 1
    while f"{prefix}{candidate:02d}" in state["permissions"]:
        candidate += 1
    return f"{prefix}{candidate:02d}"


def _next_event_id(events: Dict[str, dict]) -> str:
    highest = 0
    for event_id in events:
        tail = event_id.rsplit("-", 1)[-1]
        if tail.isdigit():
            highest = max(highest, int(tail))
    candidate = highest + 1
    while f"PEV-{candidate:06d}" in events:
        candidate += 1
    return f"PEV-{candidate:06d}"


# ---------------------------------------------------------------------------
# argument validation helpers (ToolManager passes decoded JSON, so check types)
# ---------------------------------------------------------------------------
def _req_str(value, field: str, allow_blank: bool = False) -> str:
    if not isinstance(value, str):
        _refuse("INVALID_TYPE", f"{field} must be a text string; got {type(value).__name__}.", field)
    if not allow_blank and not value.strip():
        _refuse("MISSING_IDENTIFIER", f"{field} must be a non-empty identifier; nothing was changed.", field)
    return value


def _req_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        _refuse("INVALID_TYPE", f"{field} must be a whole number of whole units (integer); nothing was changed.", field)
    return value


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------
class AirspaceVolume(BaseModel):
    volume_id: str = Field(description="Stable volume identifier; VOL-WESTBLUFF at opening.")
    name: str = Field(description="Human-readable volume name.")
    site: str = Field(description="Site whose airspace the volume describes.")
    airspace_class: str = Field(description="Airspace class; G for this volume.")
    ceiling_ft_agl: int = Field(ge=0, description="Maximum permitted altitude in feet AGL.")
    day_operations_local_start: str = Field(description="Local clock start of day operations, inclusive.")
    day_operations_local_end: str = Field(description="Local clock end of day operations, exclusive.")
    timezone: str = Field(description="Business display time zone.")


class RestrictionNotice(BaseModel):
    notice_id: str = Field(description="Source notice identity; a replay with identical content is a no-op.")
    volume_id: str = Field(description="Volume the notice applies to.")
    classification: str = Field(description="PROHIBITED or AUTHORIZATION_REQUIRED.")
    altitude_lower_ft_agl: int = Field(ge=0, description="Inclusive lower altitude bound in feet AGL.")
    altitude_upper_ft_agl: int = Field(ge=0, description="Inclusive upper altitude bound in feet AGL.")
    effective_start: str = Field(description="Inclusive UTC start of the half-open effective window.")
    effective_end: str = Field(description="Exclusive UTC end of the half-open effective window.")
    issued_at: str = Field(description="Source issue instant in UTC.")
    recorded_at: str = Field(description="UTC instant the desk recorded the notice.")
    cancelled_at: Optional[str] = Field(default=None, description="UTC cancellation instant, or null.")
    summary: str = Field(description="Human-readable notice text.")
    replaces_notice_id: Optional[str] = Field(default=None, description="Earlier notice id for lineage only.")


class AirspacePermission(BaseModel):
    permission_id: str = Field(description="Stable permission identifier.")
    volume_id: str = Field(description="Airspace volume governed by the permission.")
    dock_id: str = Field(description="Opaque cross-desk dock identifier.")
    vehicle_id: str = Field(description="Opaque cross-desk vehicle identifier.")
    case_id: str = Field(description="Opaque cross-desk preparation case identifier.")
    mission_id: str = Field(description="Mission identifier whose endurance minimum governs the request.")
    altitude_ft_agl: int = Field(ge=0, description="Requested altitude in feet AGL.")
    window_start: str = Field(description="Inclusive UTC start of the permission window.")
    window_end: str = Field(description="Exclusive UTC end of the permission window.")
    declared_endurance_min: int = Field(ge=0, description="Caller's declared endurance in minutes.")
    status: str = Field(description="PENDING, GRANTED, WITHDRAWN or EXPIRED.")
    requested_at: str = Field(description="UTC instant the request was filed.")
    granted_at: Optional[str] = Field(default=None, description="UTC grant instant, or null.")
    withdrawn_at: Optional[str] = Field(default=None, description="UTC withdrawal instant, or null.")
    withdrawal_reason: Optional[str] = Field(default=None, description="Closed withdrawal reason code, or null.")
    restriction_notice_id: Optional[str] = Field(default=None, description="Notice cited for an AIRSPACE_RESTRICTION withdrawal.")
    expired_at: Optional[str] = Field(default=None, description="UTC instant expiry was materialized, or null.")
    scope: Optional[str] = Field(default=None, description="One-line readable restatement set on grant.")


class PermissionEvent(BaseModel):
    event_id: str = Field(description="Monotonic event identifier.")
    permission_id: Optional[str] = Field(default=None, description="Permission affected, or null for restriction events.")
    notice_id: Optional[str] = Field(default=None, description="Restriction notice affected, or null for permission events.")
    volume_id: str = Field(description="Volume associated with the event.")
    event_type: str = Field(description="REQUESTED, GRANTED, WITHDRAWN, EXPIRED, RESTRICTION_RECORDED or RESTRICTION_CANCELLED.")
    at_instant: str = Field(description="UTC instant of the successful mutation.")
    status_after: str = Field(description="Permission or restriction status after the event.")
    reason_code: Optional[str] = Field(default=None, description="Withdrawal reason for WITHDRAWN events, otherwise null.")
    restriction_notice_id: Optional[str] = Field(default=None, description="Notice cited by the event, otherwise null.")
    detail: str = Field(description="Human-readable summary of the mutation.")


class MissionRequirement(BaseModel):
    mission_id: str = Field(description="Mission identifier.")
    volume_id: str = Field(description="Volume the mission belongs to.")
    minimum_declared_endurance_min: int = Field(ge=0, description="Minimum declared endurance in minutes.")


_OPENING_VOLUMES = {
    "VOL-WESTBLUFF": {
        "volume_id": "VOL-WESTBLUFF",
        "name": "West Bluff survey volume",
        "site": "Felton Yard, Spokane, Washington, USA",
        "airspace_class": "G",
        "ceiling_ft_agl": 400,
        "day_operations_local_start": "06:00",
        "day_operations_local_end": "20:00",
        "timezone": DISPLAY_TIMEZONE,
    }
}

_OPENING_MISSIONS = {
    "MSN-2026-0720-11": {
        "mission_id": "MSN-2026-0720-11",
        "volume_id": "VOL-WESTBLUFF",
        "minimum_declared_endurance_min": 35,
    },
    "MSN-2026-0718-07": {
        "mission_id": "MSN-2026-0718-07",
        "volume_id": "VOL-WESTBLUFF",
        "minimum_declared_endurance_min": 35,
    },
}

_OPENING_PERMISSIONS = {
    "PERM-2026-0718-B2-07": {
        "permission_id": "PERM-2026-0718-B2-07",
        "volume_id": "VOL-WESTBLUFF",
        "dock_id": "DOCK-B2",
        "vehicle_id": "UAV-07",
        "case_id": "PREP-2026-0718-B2",
        "mission_id": "MSN-2026-0718-07",
        "altitude_ft_agl": 300,
        "window_start": "2026-07-18T14:00:00Z",
        "window_end": "2026-07-18T16:00:00Z",
        "declared_endurance_min": 40,
        "status": "EXPIRED",
        "requested_at": "2026-07-17T13:00:00Z",
        "granted_at": "2026-07-17T13:05:00Z",
        "withdrawn_at": None,
        "withdrawal_reason": None,
        "restriction_notice_id": None,
        "expired_at": "2026-07-18T16:00:00Z",
        "scope": (
            "DOCK-B2 / UAV-07 / PREP-2026-0718-B2 / MSN-2026-0718-07 - VOL-WESTBLUFF - 300 ft AGL - "
            "2026-07-18 07:00-09:00 PDT (14:00Z-16:00Z)"
        ),
    }
}

_OPENING_EVENTS = {
    "PEV-000001": {
        "event_id": "PEV-000001",
        "permission_id": "PERM-2026-0718-B2-07",
        "notice_id": None,
        "volume_id": "VOL-WESTBLUFF",
        "event_type": "REQUESTED",
        "at_instant": "2026-07-17T13:00:00Z",
        "status_after": "PENDING",
        "reason_code": None,
        "restriction_notice_id": None,
        "detail": "Requested 300 ft AGL for 2026-07-18 07:00-09:00 PDT.",
    },
    "PEV-000002": {
        "event_id": "PEV-000002",
        "permission_id": "PERM-2026-0718-B2-07",
        "notice_id": None,
        "volume_id": "VOL-WESTBLUFF",
        "event_type": "GRANTED",
        "at_instant": "2026-07-17T13:05:00Z",
        "status_after": "GRANTED",
        "reason_code": None,
        "restriction_notice_id": None,
        "detail": "Granted for 2026-07-18 07:00-09:00 PDT at 300 ft AGL.",
    },
    "PEV-000003": {
        "event_id": "PEV-000003",
        "permission_id": "PERM-2026-0718-B2-07",
        "notice_id": None,
        "volume_id": "VOL-WESTBLUFF",
        "event_type": "EXPIRED",
        "at_instant": "2026-07-18T16:00:00Z",
        "status_after": "EXPIRED",
        "reason_code": None,
        "restriction_notice_id": None,
        "detail": "Window ended at 2026-07-18 09:00 PDT; expiry materialized.",
    },
}


class PortPermitState(BaseModel):
    current_time: str = Field(default=CURRENT_INSTANT, description="Desk clock; every recorded instant reads from it.")
    volumes: Dict[str, AirspaceVolume] = Field(
        default_factory=lambda: {key: AirspaceVolume(**value) for key, value in _OPENING_VOLUMES.items()}
    )
    mission_requirements: Dict[str, MissionRequirement] = Field(
        default_factory=lambda: {key: MissionRequirement(**value) for key, value in _OPENING_MISSIONS.items()}
    )
    restriction_notices: Dict[str, RestrictionNotice] = Field(default_factory=dict)
    permissions: Dict[str, AirspacePermission] = Field(
        default_factory=lambda: {key: AirspacePermission(**value) for key, value in _OPENING_PERMISSIONS.items()}
    )
    events: Dict[str, PermissionEvent] = Field(
        default_factory=lambda: {key: PermissionEvent(**value) for key, value in _OPENING_EVENTS.items()}
    )


DATABASE_SCHEMA = [
    AirspaceVolume,
    RestrictionNotice,
    AirspacePermission,
    PermissionEvent,
    MissionRequirement,
    PortPermitState,
]

AUTHORING_POLICY = {
    "seed": ["/volumes", "/mission_requirements", "/permissions", "/restriction_notices"],
    "advance": [],
    "protected": [
        "/current_time",
        "/events",
        "/permissions/*/permission_id",
        "/permissions/*/requested_at",
    ],
    "collections": {
        "/volumes": {"key": "volume_id"},
        "/mission_requirements": {"key": "mission_id"},
        "/permissions": {"key": "permission_id"},
        "/restriction_notices": {"key": "notice_id"},
    },
}

_PERMISSION_IMMUTABLE_FIELDS = (
    "volume_id",
    "dock_id",
    "vehicle_id",
    "case_id",
    "mission_id",
    "altitude_ft_agl",
    "window_start",
    "window_end",
    "declared_endurance_min",
    "requested_at",
)

_TERMINAL_STATUSES = ("WITHDRAWN", "EXPIRED")
_PERMISSION_STATUSES = ("PENDING", "GRANTED", "WITHDRAWN", "EXPIRED")
_WITHDRAWAL_REASONS = ("AIRSPACE_RESTRICTION", "OPERATOR_REQUEST", "ENDURANCE_SHORTFALL")


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of this desk's state."""
    volumes = after.get("volumes", {})
    missions = after.get("mission_requirements", {})
    notices = after.get("restriction_notices", {})
    permissions = after.get("permissions", {})

    for notice_id, notice in notices.items():
        if notice.get("notice_id") != notice_id:
            raise ValueError(
                f"restriction notice {notice_id}: notice_id field is {notice.get('notice_id')!r}; "
                f"store each row under its own notice_id."
            )
        volume = volumes.get(notice.get("volume_id"))
        if volume is None:
            raise ValueError(
                f"restriction notice {notice_id}: volume_id {notice.get('volume_id')!r} is unknown; "
                f"accepted volumes are {sorted(volumes)}."
            )
        lower = notice.get("altitude_lower_ft_agl")
        upper = notice.get("altitude_upper_ft_agl")
        ceiling = volume.get("ceiling_ft_agl")
        if not (0 <= lower < upper <= ceiling):
            raise ValueError(
                f"restriction notice {notice_id}: altitude band {lower}-{upper} ft AGL is invalid; "
                f"accepted bands satisfy 0 <= lower < upper <= {ceiling}."
            )
        if _parse_instant(notice["effective_end"]) <= _parse_instant(notice["effective_start"]):
            raise ValueError(
                f"restriction notice {notice_id}: effective_end {notice['effective_end']} must be after "
                f"effective_start {notice['effective_start']}."
            )
        replaces = notice.get("replaces_notice_id")
        if replaces is not None and replaces not in notices:
            raise ValueError(
                f"restriction notice {notice_id}: replaces_notice_id {replaces!r} does not exist; "
                f"known notices are {sorted(notices)}."
            )

    for permission_id, permission in permissions.items():
        if permission.get("permission_id") != permission_id:
            raise ValueError(
                f"permission {permission_id}: permission_id field is {permission.get('permission_id')!r}; "
                f"store each row under its own permission_id."
            )
        volume = volumes.get(permission.get("volume_id"))
        if volume is None:
            raise ValueError(
                f"permission {permission_id}: volume_id {permission.get('volume_id')!r} is unknown; "
                f"accepted volumes are {sorted(volumes)}."
            )
        mission = missions.get(permission.get("mission_id"))
        if mission is None:
            raise ValueError(
                f"permission {permission_id}: mission_id {permission.get('mission_id')!r} is not registered; "
                f"known missions are {sorted(missions)}."
            )
        if mission.get("volume_id") != permission.get("volume_id"):
            raise ValueError(
                f"permission {permission_id}: mission {mission['mission_id']} belongs to volume "
                f"{mission.get('volume_id')}, not {permission.get('volume_id')}."
            )
        if permission.get("declared_endurance_min", 0) < mission.get("minimum_declared_endurance_min", 0):
            raise ValueError(
                f"permission {permission_id}: declared_endurance_min {permission.get('declared_endurance_min')} "
                f"is below the mission minimum {mission.get('minimum_declared_endurance_min')} for "
                f"{mission['mission_id']}."
            )
        if not (0 < permission.get("altitude_ft_agl", 0) <= volume.get("ceiling_ft_agl", 0)):
            raise ValueError(
                f"permission {permission_id}: altitude_ft_agl {permission.get('altitude_ft_agl')} must be above 0 "
                f"and at most {volume.get('ceiling_ft_agl')} for {volume['volume_id']}."
            )
        if _parse_instant(permission["window_end"]) <= _parse_instant(permission["window_start"]):
            raise ValueError(
                f"permission {permission_id}: window_end {permission['window_end']} must be after "
                f"window_start {permission['window_start']}."
            )
        status = permission.get("status")
        if status not in _PERMISSION_STATUSES:
            raise ValueError(
                f"permission {permission_id}: status {status!r} is unknown; accepted statuses are "
                f"{list(_PERMISSION_STATUSES)}."
            )
        if status == "GRANTED" and not permission.get("granted_at"):
            raise ValueError(f"permission {permission_id}: status GRANTED requires a granted_at instant.")
        if status == "WITHDRAWN":
            if not permission.get("withdrawn_at"):
                raise ValueError(f"permission {permission_id}: status WITHDRAWN requires a withdrawn_at instant.")
            reason = permission.get("withdrawal_reason")
            if reason not in _WITHDRAWAL_REASONS:
                raise ValueError(
                    f"permission {permission_id}: withdrawal_reason {reason!r} is unknown; accepted reasons are "
                    f"{list(_WITHDRAWAL_REASONS)}."
                )
            if reason == "AIRSPACE_RESTRICTION":
                cited = notices.get(permission.get("restriction_notice_id"))
                if cited is None or cited.get("volume_id") != permission.get("volume_id"):
                    raise ValueError(
                        f"permission {permission_id}: an AIRSPACE_RESTRICTION withdrawal must cite an existing "
                        f"notice for {permission.get('volume_id')}; cite one of the recorded notices for that volume."
                    )
        if status == "EXPIRED" and not permission.get("expired_at"):
            raise ValueError(f"permission {permission_id}: status EXPIRED requires an expired_at instant.")

        previous = None
        for label in ("requested_at", "granted_at", "withdrawn_at", "expired_at"):
            value = permission.get(label)
            if value is None:
                continue
            if previous is not None and _parse_instant(value) < _parse_instant(previous[1]):
                raise ValueError(
                    f"permission {permission_id}: {label} {value} is earlier than {previous[0]} {previous[1]}; "
                    f"applied instants must be non-decreasing."
                )
            previous = (label, value)

    for permission_id, previous_permission in before.get("permissions", {}).items():
        current = permissions.get(permission_id)
        if current is None:
            raise ValueError(
                f"permission {permission_id}: permission records are retained forever and cannot be removed; "
                f"file a new permission_id instead."
            )
        for field_name in _PERMISSION_IMMUTABLE_FIELDS:
            if current.get(field_name) != previous_permission.get(field_name):
                raise ValueError(
                    f"permission {permission_id}: {field_name} is immutable once filed "
                    f"({previous_permission.get(field_name)!r} -> {current.get(field_name)!r}); "
                    f"file a new permission_id instead."
                )

    for event_id, previous_event in before.get("events", {}).items():
        if after.get("events", {}).get(event_id) != previous_event:
            raise ValueError(
                f"event {event_id}: the permission event history is append-only and cannot be edited or removed."
            )


class PortPermit:
    """Scoped airspace permission desk for VOL-WESTBLUFF at Marlowe Ridge Geomatics' Felton Yard."""

    def __init__(self, config: dict):
        self.config = PortPermitState(**config)

    # ------------------------------------------------------------------
    # internal helpers (never exposed as tools)
    # ------------------------------------------------------------------
    def _now(self) -> str:
        return self.config.current_time

    def _install(self, state: dict) -> dict:
        try:
            self.config = PortPermitState(**state)
        except Exception as exc:  # defensive: never half-write
            _refuse("INVALID_STATE", f"The resulting desk state failed validation: {exc}")
        return self.config.model_dump()

    def _volume_record(self, volume_id: str) -> dict:
        record = self.config.volumes.get(volume_id)
        if record is None:
            _refuse(
                "UNKNOWN_VOLUME",
                f"No airspace volume is configured for volume_id {volume_id}.",
                "volume_id",
            )
        return record.model_dump()

    def _mission_record(self, mission_id: str, volume_id: str) -> dict:
        record = self.config.mission_requirements.get(mission_id)
        if record is None:
            _refuse(
                "UNKNOWN_MISSION",
                f"Mission {mission_id} is not registered for volume {volume_id}; "
                f"known missions are {sorted(self.config.mission_requirements)}.",
                "mission_id",
            )
        mission = record.model_dump()
        if mission["volume_id"] != volume_id:
            _refuse(
                "MISSION_VOLUME_MISMATCH",
                f"Mission {mission_id} belongs to volume {mission['volume_id']}, not {volume_id}.",
                "mission_id",
            )
        return mission

    def _permission_record(self, permission_id: str) -> dict:
        record = self.config.permissions.get(permission_id)
        if record is None:
            _refuse(
                "PERMISSION_NOT_FOUND",
                f"No permission exists for permission_id {permission_id}.",
                "permission_id",
            )
        return record.model_dump()

    def _notice_record(self, notice_id: str) -> dict:
        record = self.config.restriction_notices.get(notice_id)
        if record is None:
            _refuse(
                "NOTICE_NOT_FOUND",
                f"No restriction notice exists for notice_id {notice_id}.",
                "notice_id",
            )
        return record.model_dump()

    def _assert_now(self, at_instant: Optional[str]) -> str:
        now = self._now()
        if at_instant is None:
            return now
        _req_str(at_instant, "at_instant")
        if _parse_instant(at_instant) != _parse_instant(now):
            _refuse(
                "INSTANT_MISMATCH",
                f"at_instant {at_instant} must equal the desk's current instant {now}; "
                f"every recorded action is stamped with the desk instant.",
                "at_instant",
            )
        return now

    def _append_event(
        self,
        state: dict,
        *,
        volume_id: str,
        event_type: str,
        at_instant: str,
        status_after: str,
        detail: str,
        permission_id: Optional[str] = None,
        notice_id: Optional[str] = None,
        reason_code: Optional[str] = None,
        restriction_notice_id: Optional[str] = None,
    ) -> str:
        event_id = _next_event_id(state["events"])
        state["events"][event_id] = {
            "event_id": event_id,
            "permission_id": permission_id,
            "notice_id": notice_id,
            "volume_id": volume_id,
            "event_type": event_type,
            "at_instant": at_instant,
            "status_after": status_after,
            "reason_code": reason_code,
            "restriction_notice_id": restriction_notice_id,
            "detail": detail,
        }
        return event_id

    def _permission_payload(self, permission: dict, at_instant: str) -> dict:
        mission = self.config.mission_requirements.get(permission.get("mission_id") or "")
        valid, invalid_reason = _validity(permission, at_instant)
        return {
            "permission_id": permission["permission_id"],
            "volume_id": permission["volume_id"],
            "dock_id": permission["dock_id"],
            "vehicle_id": permission["vehicle_id"],
            "case_id": permission["case_id"],
            "mission_id": permission["mission_id"],
            "altitude_ft_agl": permission["altitude_ft_agl"],
            "window_start": permission["window_start"],
            "window_end": permission["window_end"],
            "window_local": _window_local(permission["window_start"], permission["window_end"]),
            "declared_endurance_min": permission["declared_endurance_min"],
            "mission_minimum_declared_endurance_min": (
                mission.minimum_declared_endurance_min if mission is not None else None
            ),
            "status": permission["status"],
            "requested_at": permission["requested_at"],
            "granted_at": permission.get("granted_at"),
            "withdrawn_at": permission.get("withdrawn_at"),
            "withdrawal_reason": permission.get("withdrawal_reason"),
            "restriction_notice_id": permission.get("restriction_notice_id"),
            "expired_at": permission.get("expired_at"),
            "scope": permission.get("scope"),
            "at_instant": _norm_instant(at_instant),
            "valid_at_instant": valid,
            "invalid_reason": invalid_reason,
        }

    def _blocking_notice(self, state: dict, volume_id: str, window_start: str, window_end: str, altitude: int) -> Optional[dict]:
        start = _parse_instant(window_start)
        end = _parse_instant(window_end)
        candidates = []
        for notice in state["restriction_notices"].values():
            if notice["volume_id"] != volume_id:
                continue
            if notice.get("cancelled_at") is not None:
                continue
            notice_start = _parse_instant(notice["effective_start"])
            notice_end = _parse_instant(notice["effective_end"])
            if not (notice_start < end and notice_end > start):
                continue
            if not (notice["altitude_lower_ft_agl"] <= altitude <= notice["altitude_upper_ft_agl"]):
                continue
            candidates.append((notice_start, notice["notice_id"], notice))
        if not candidates:
            return None
        candidates.sort(key=lambda item: (item[0], item[1]))
        return candidates[0][2]

    # ------------------------------------------------------------------
    # public tools
    # ------------------------------------------------------------------
    @tool
    def get_airspace_brief(self, volume_id: str = "VOL-WESTBLUFF", at_instant: Optional[InstantStr] = None) -> dict:
        """Read the airspace brief for a survey volume as it stands at an instant.

        Read-only: nothing is recorded. Use it to learn the ceiling, the day-operations
        window, the mission endurance minimums and every restriction notice that is known at
        the instant and still or yet to be effective, before filing or granting a permission.

        Args:
            volume_id: Volume to read; only VOL-WESTBLUFF is configured.
            at_instant: ISO-8601 instant for the what-if view; defaults to the desk clock.

        Returns:
            Dict with volume attributes, at_instant and at_instant_local, mission_requirements,
            and restriction_notices sorted by effective_start with status and
            in_force_at_instant evaluated at at_instant.
        """
        try:
            vol_id = _req_str(volume_id, "volume_id")
            volume = self._volume_record(vol_id)
            at = self._now() if at_instant is None else _norm_instant(_req_str(at_instant, "at_instant"))
            at_moment = _parse_instant(at)
            missions = [
                {
                    "mission_id": mission.mission_id,
                    "volume_id": mission.volume_id,
                    "minimum_declared_endurance_min": mission.minimum_declared_endurance_min,
                }
                for mission in self.config.mission_requirements.values()
                if mission.volume_id == vol_id
            ]
            missions.sort(key=lambda mission: mission["mission_id"])
            notices = []
            for record in self.config.restriction_notices.values():
                notice = record.model_dump()
                if notice["volume_id"] != vol_id:
                    continue
                if _parse_instant(notice["effective_end"]) <= at_moment:
                    continue
                if _parse_instant(notice["recorded_at"]) > at_moment:
                    continue
                notices.append((_parse_instant(notice["effective_start"]), notice["notice_id"], _notice_payload(notice, at)))
            notices.sort(key=lambda item: (item[0], item[1]))
            return {
                "volume": {
                    "volume_id": volume["volume_id"],
                    "name": volume["name"],
                    "site": volume["site"],
                    "airspace_class": volume["airspace_class"],
                    "ceiling_ft_agl": volume["ceiling_ft_agl"],
                    "day_operations_local": {
                        "start": volume["day_operations_local_start"],
                        "end": volume["day_operations_local_end"],
                    },
                    "timezone": volume["timezone"],
                },
                "at_instant": at,
                "at_instant_local": _local_iso(at),
                "mission_requirements": missions,
                "restriction_notices": [item[2] for item in notices],
            }
        except Refusal as exc:
            return exc.envelope()

    @tool
    def record_restriction_notice(
        self,
        notice_id: str,
        classification: Literal["PROHIBITED", "AUTHORIZATION_REQUIRED"],
        altitude_lower_ft_agl: int,
        altitude_upper_ft_agl: int,
        effective_start: InstantStr,
        effective_end: InstantStr,
        issued_at: InstantStr,
        summary: str,
        volume_id: str = "VOL-WESTBLUFF",
        replaces_notice_id: Optional[str] = None,
    ) -> dict:
        """Record an incoming offline restriction notice so later grants can be blocked.

        The notice is stored without touching any permission; an existing grant is not
        auto-withdrawn. Replaying the same notice_id with identical content is a no-op.

        Args:
            notice_id: Source notice identity; unique per notice.
            classification: PROHIBITED or AUTHORIZATION_REQUIRED; both block overlapping grants.
            altitude_lower_ft_agl: Inclusive lower bound in feet AGL, 0 or greater.
            altitude_upper_ft_agl: Inclusive upper bound in feet AGL, above the lower bound and at most 400.
            effective_start: Inclusive UTC start of the half-open effective window.
            effective_end: Exclusive UTC end of the effective window, after effective_start.
            issued_at: UTC source issue instant, at or before the desk clock.
            summary: Human-readable notice text.
            volume_id: Volume the notice applies to; defaults to VOL-WESTBLUFF.
            replaces_notice_id: Optional earlier notice for the same volume; lineage only.

        Returns:
            Dict with the stored notice (status, effective_window_local, in_force_at_instant) and
            created true for a new record or false for an identical replay.
        """
        try:
            notice_key = _req_str(notice_id, "notice_id")
            vol_id = _req_str(volume_id, "volume_id")
            volume = self._volume_record(vol_id)
            if classification not in ("PROHIBITED", "AUTHORIZATION_REQUIRED"):
                _refuse(
                    "INVALID_CLASSIFICATION",
                    f"classification {classification!r} is not a known restriction class; use PROHIBITED or AUTHORIZATION_REQUIRED.",
                    "classification",
                )
            lower = _req_int(altitude_lower_ft_agl, "altitude_lower_ft_agl")
            upper = _req_int(altitude_upper_ft_agl, "altitude_upper_ft_agl")
            ceiling = volume["ceiling_ft_agl"]
            if not (0 <= lower < upper <= ceiling):
                _refuse(
                    "ALTITUDE_BAND_OUT_OF_RANGE",
                    f"Altitude band {lower}-{upper} ft AGL is invalid for {vol_id}; accepted bands satisfy "
                    f"0 <= lower < upper <= {ceiling}.",
                    "altitude_upper_ft_agl",
                )
            start = _norm_instant(_req_str(effective_start, "effective_start"))
            end = _norm_instant(_req_str(effective_end, "effective_end"))
            if _parse_instant(end) <= _parse_instant(start):
                _refuse(
                    "EFFECTIVE_WINDOW_NOT_ORDERED",
                    f"effective_end {end} must be after effective_start {start}; no notice was recorded.",
                    "effective_end",
                )
            issued = _norm_instant(_req_str(issued_at, "issued_at"))
            now = self._now()
            if _parse_instant(issued) > _parse_instant(now):
                _refuse(
                    "ISSUED_IN_FUTURE",
                    f"issued_at {issued} is after the desk clock {now}; a notice cannot be issued in the future.",
                    "issued_at",
                )
            text = _req_str(summary, "summary", allow_blank=True)
            lineage = None
            if replaces_notice_id is not None:
                lineage = _req_str(replaces_notice_id, "replaces_notice_id")
                predecessor = self.config.restriction_notices.get(lineage)
                if predecessor is None:
                    _refuse(
                        "UNKNOWN_REPLACES_NOTICE",
                        f"replaces_notice_id {lineage} does not name a recorded notice for {vol_id}.",
                        "replaces_notice_id",
                    )
                if predecessor.volume_id != vol_id:
                    _refuse(
                        "REPLACES_VOLUME_MISMATCH",
                        f"replaces_notice_id {lineage} belongs to volume {predecessor.volume_id}, not {vol_id}.",
                        "replaces_notice_id",
                    )
            content = {
                "volume_id": vol_id,
                "classification": classification,
                "altitude_lower_ft_agl": lower,
                "altitude_upper_ft_agl": upper,
                "effective_start": start,
                "effective_end": end,
                "issued_at": issued,
                "summary": text,
                "replaces_notice_id": lineage,
            }
            existing = self.config.restriction_notices.get(notice_key)
            if existing is not None:
                current = existing.model_dump()
                identical = all(current[field_name] == content[field_name] for field_name in content)
                if not identical:
                    _refuse(
                        "DUPLICATE_NOTICE_ID",
                        f"notice_id {notice_key} already exists with different content; no notice was changed.",
                        "notice_id",
                    )
                return {"notice": _notice_payload(current, now), "created": False}
            state = self.config.model_dump()
            state["restriction_notices"][notice_key] = {
                "notice_id": notice_key,
                **content,
                "recorded_at": now,
                "cancelled_at": None,
            }
            status_after = _notice_payload(state["restriction_notices"][notice_key], now)["status"]
            self._append_event(
                state,
                volume_id=vol_id,
                event_type="RESTRICTION_RECORDED",
                at_instant=now,
                status_after=status_after,
                notice_id=notice_key,
                detail=(
                    f"Recorded {classification} restriction {notice_key} for {vol_id} "
                    f"{lower}-{upper} ft AGL over {_local_window_text(start, end)}."
                ),
            )
            committed = self._install(state)
            return {
                "notice": _notice_payload(committed["restriction_notices"][notice_key], now),
                "created": True,
            }
        except Refusal as exc:
            return exc.envelope()

    @tool
    def cancel_restriction_notice(self, notice_id: str, at_instant: Optional[InstantStr] = None) -> dict:
        """Cancel a recorded restriction notice so it stops blocking future grants.

        The notice is retained with status CANCELLED and can never be deleted; cancellation does
        not revive a permission already withdrawn or expired.

        Args:
            notice_id: Notice to cancel, from the airspace brief or a history read.
            at_instant: Optional assertion of the desk instant; if supplied it must equal it.

        Returns:
            Dict with the retained notice showing status CANCELLED, cancelled_at and
            in_force_at_instant false, plus changed true.
        """
        try:
            notice_key = _req_str(notice_id, "notice_id")
            notice = self._notice_record(notice_key)
            now = self._assert_now(at_instant)
            if notice.get("cancelled_at") is not None:
                _refuse(
                    "NOTICE_ALREADY_CANCELLED",
                    f"Restriction notice {notice_key} is already CANCELLED; no notice was changed.",
                    "notice_id",
                )
            state = self.config.model_dump()
            state["restriction_notices"][notice_key]["cancelled_at"] = now
            self._append_event(
                state,
                volume_id=notice["volume_id"],
                event_type="RESTRICTION_CANCELLED",
                at_instant=now,
                status_after="CANCELLED",
                notice_id=notice_key,
                detail=(
                    f"Cancelled restriction notice {notice_key} for {notice['volume_id']} "
                    f"covering {_local_window_text(notice['effective_start'], notice['effective_end'])}."
                ),
            )
            committed = self._install(state)
            return {
                "notice": _notice_payload(committed["restriction_notices"][notice_key], now),
                "changed": True,
            }
        except Refusal as exc:
            return exc.envelope()

    @tool
    def file_permission_request(
        self,
        dock_id: str,
        vehicle_id: str,
        case_id: str,
        mission_id: str,
        altitude_ft_agl: int,
        window_start: InstantStr,
        window_end: InstantStr,
        declared_endurance_min: int,
        volume_id: str = "VOL-WESTBLUFF",
    ) -> dict:
        """File a scoped PENDING airspace permission request for the VOL-WESTBLUFF volume.

        Records one permission binding dock, vehicle, case, mission, altitude, half-open window
        and the caller's declared endurance. Restrictions are not checked here; grant_permission
        decides. A refusal files nothing.

        Args:
            dock_id: Opaque cross-desk dock identifier, e.g. DOCK-B2.
            vehicle_id: Opaque cross-desk vehicle identifier, e.g. UAV-07.
            case_id: Opaque cross-desk preparation case identifier, e.g. PREP-2026-0720-B2.
            mission_id: Mission whose minimum declared endurance governs the request.
            altitude_ft_agl: Requested altitude in feet AGL, above 0 and at most the 400 ft ceiling.
            window_start: Inclusive UTC start of the requested half-open window.
            window_end: Exclusive UTC end of the window; after window_start and after the desk clock.
            declared_endurance_min: Declared endurance in whole minutes taken from charge telemetry.
            volume_id: Airspace volume; defaults to VOL-WESTBLUFF.

        Returns:
            Dict with the PENDING permission record, including permission_id, window_local,
            mission endurance minimum and valid_at_instant false with invalid_reason NOT_GRANTED.
        """
        try:
            dock = _req_str(dock_id, "dock_id")
            vehicle = _req_str(vehicle_id, "vehicle_id")
            case = _req_str(case_id, "case_id")
            mission_key = _req_str(mission_id, "mission_id")
            vol_id = _req_str(volume_id, "volume_id")
            volume = self._volume_record(vol_id)
            mission = self._mission_record(mission_key, vol_id)
            altitude = _req_int(altitude_ft_agl, "altitude_ft_agl")
            ceiling = volume["ceiling_ft_agl"]
            if not (0 < altitude <= ceiling):
                _refuse(
                    "ALTITUDE_OUT_OF_RANGE",
                    f"altitude_ft_agl {altitude} must be above 0 and at most the {vol_id} ceiling of {ceiling} ft AGL; "
                    f"no request was filed.",
                    "altitude_ft_agl",
                )
            start = _norm_instant(_req_str(window_start, "window_start"))
            end = _norm_instant(_req_str(window_end, "window_end"))
            now = self._now()
            if _parse_instant(end) <= _parse_instant(start):
                _refuse(
                    "WINDOW_NOT_ORDERED",
                    f"window_end {end} must be after window_start {start}; no request was filed.",
                    "window_end",
                )
            if _parse_instant(end) <= _parse_instant(now):
                _refuse(
                    "WINDOW_IN_PAST",
                    f"window_end {end} must be after the desk clock {now}; no request was filed.",
                    "window_end",
                )
            if not _window_in_day_operations(volume, start, end):
                _refuse(
                    "WINDOW_OUTSIDE_DAY_OPERATIONS",
                    f"Window {_local_window_text(start, end)} is not wholly inside one day-operations period "
                    f"{volume['day_operations_local_start']}-{volume['day_operations_local_end']} "
                    f"{volume['timezone']}; no request was filed.",
                    "window_start",
                )
            endurance = _req_int(declared_endurance_min, "declared_endurance_min")
            minimum = mission["minimum_declared_endurance_min"]
            if endurance < minimum:
                _refuse(
                    "ENDURANCE_BELOW_MINIMUM",
                    f"declared_endurance_min {endurance} is below the mission minimum {minimum} for "
                    f"{mission_key}; no request was filed.",
                    "declared_endurance_min",
                )
            state = self.config.model_dump()
            permission_id = _next_permission_id(state, dock, start)
            state["permissions"][permission_id] = {
                "permission_id": permission_id,
                "volume_id": vol_id,
                "dock_id": dock,
                "vehicle_id": vehicle,
                "case_id": case,
                "mission_id": mission_key,
                "altitude_ft_agl": altitude,
                "window_start": start,
                "window_end": end,
                "declared_endurance_min": endurance,
                "status": "PENDING",
                "requested_at": now,
                "granted_at": None,
                "withdrawn_at": None,
                "withdrawal_reason": None,
                "restriction_notice_id": None,
                "expired_at": None,
                "scope": None,
            }
            self._append_event(
                state,
                volume_id=vol_id,
                event_type="REQUESTED",
                at_instant=now,
                status_after="PENDING",
                permission_id=permission_id,
                detail=(
                    f"Requested {altitude} ft AGL for {_local_window_text(start, end)} by {dock} / {vehicle} / "
                    f"{case} / {mission_key}, declared endurance {endurance} min."
                ),
            )
            committed = self._install(state)
            return {"permission": self._permission_payload(committed["permissions"][permission_id], now)}
        except Refusal as exc:
            return exc.envelope()

    @tool
    def grant_permission(self, permission_id: str, at_instant: Optional[InstantStr] = None) -> dict:
        """Decide a PENDING request as GRANTED after re-checking endurance, bounds and live restrictions.

        A grant is a decision, not an activation: before window_start the record reads GRANTED with
        invalid_reason NOT_YET_IN_FORCE. Any unmet condition or overlapping uncancelled notice leaves
        the request PENDING and records nothing.

        Args:
            permission_id: Permission to decide, from file_permission_request or a history read.
            at_instant: Optional assertion of the desk instant; if supplied it must equal it.

        Returns:
            Dict with the granted permission record, scope line, and valid_at_instant with
            invalid_reason for the decision instant.
        """
        try:
            pid = _req_str(permission_id, "permission_id")
            permission = self._permission_record(pid)
            now = self._assert_now(at_instant)
            status = permission["status"]
            if status in _TERMINAL_STATUSES:
                _refuse(
                    "PERMISSION_TERMINAL",
                    f"Permission {pid} is already {status} and cannot be granted; file a new permission_id.",
                    "permission_id",
                )
            if status != "PENDING":
                _refuse(
                    "PERMISSION_NOT_PENDING",
                    f"Permission {pid} is {status}, not PENDING; only a pending request can be granted.",
                    "permission_id",
                )
            if _parse_instant(now) < _parse_instant(permission["requested_at"]):
                _refuse(
                    "INSTANT_BEFORE_REQUEST",
                    f"at_instant {now} is before requested_at {permission['requested_at']}; grant refused.",
                    "at_instant",
                )
            if _parse_instant(permission["window_end"]) <= _parse_instant(now):
                _refuse(
                    "WINDOW_ENDED",
                    f"Permission {pid} window ended at {permission['window_end']}; grant refused — "
                    f"evaluate expiry instead.",
                    "permission_id",
                )
            volume = self._volume_record(permission["volume_id"])
            mission = self._mission_record(permission["mission_id"], permission["volume_id"])
            minimum = mission["minimum_declared_endurance_min"]
            if permission["declared_endurance_min"] < minimum:
                _refuse(
                    "ENDURANCE_BELOW_MINIMUM",
                    f"declared_endurance_min {permission['declared_endurance_min']} is below the mission minimum "
                    f"{minimum} for {mission['mission_id']}; grant refused.",
                    "declared_endurance_min",
                )
            if not (0 < permission["altitude_ft_agl"] <= volume["ceiling_ft_agl"]):
                _refuse(
                    "ALTITUDE_OUT_OF_RANGE",
                    f"altitude_ft_agl {permission['altitude_ft_agl']} must be above 0 and at most "
                    f"{volume['ceiling_ft_agl']} ft AGL; grant refused.",
                    "altitude_ft_agl",
                )
            if not _window_in_day_operations(volume, permission["window_start"], permission["window_end"]):
                _refuse(
                    "WINDOW_OUTSIDE_DAY_OPERATIONS",
                    f"Window {_local_window_text(permission['window_start'], permission['window_end'])} is not "
                    f"wholly inside day operations {volume['day_operations_local_start']}-"
                    f"{volume['day_operations_local_end']}; grant refused.",
                    "window_start",
                )
            state = self.config.model_dump()
            blocker = self._blocking_notice(
                state,
                permission["volume_id"],
                permission["window_start"],
                permission["window_end"],
                permission["altitude_ft_agl"],
            )
            if blocker is not None:
                overlap_start = max(_parse_instant(blocker["effective_start"]), _parse_instant(permission["window_start"]))
                overlap_end = min(_parse_instant(blocker["effective_end"]), _parse_instant(permission["window_end"]))
                _refuse(
                    "RESTRICTION_OVERLAP",
                    f"Restriction notice {blocker['notice_id']} overlaps the requested window at "
                    f"{permission['altitude_ft_agl']} ft AGL from {_fmt(overlap_start)} to {_fmt(overlap_end)}; "
                    f"grant refused.",
                    "window_start",
                )
            record = state["permissions"][pid]
            record["status"] = "GRANTED"
            record["granted_at"] = now
            record["scope"] = _scope_line(record, record["volume_id"])
            self._append_event(
                state,
                volume_id=record["volume_id"],
                event_type="GRANTED",
                at_instant=now,
                status_after="GRANTED",
                permission_id=pid,
                detail=(
                    f"Granted for {_local_window_text(record['window_start'], record['window_end'])} at "
                    f"{record['altitude_ft_agl']} ft AGL for {record['dock_id']} / {record['vehicle_id']} / "
                    f"{record['case_id']}."
                ),
            )
            committed = self._install(state)
            return {"permission": self._permission_payload(committed["permissions"][pid], now)}
        except Refusal as exc:
            return exc.envelope()

    @tool
    def withdraw_permission(
        self,
        permission_id: str,
        reason_code: Literal["AIRSPACE_RESTRICTION", "OPERATOR_REQUEST", "ENDURANCE_SHORTFALL"],
        restriction_notice_id: Optional[str] = None,
        at_instant: Optional[InstantStr] = None,
    ) -> dict:
        """Withdraw a PENDING or GRANTED permission before its window ends, making it invalid.

        The record is retained as WITHDRAWN and is never restored; a correction is a fresh request.
        An AIRSPACE_RESTRICTION withdrawal must cite a recorded, uncancelled notice for the same
        volume whose effective window overlaps the permission window.

        Args:
            permission_id: Permission to withdraw, from file_permission_request or grant_permission.
            reason_code: Closed reason: AIRSPACE_RESTRICTION, OPERATOR_REQUEST or ENDURANCE_SHORTFALL.
            restriction_notice_id: Required only for AIRSPACE_RESTRICTION; the cited evidence notice.
            at_instant: Optional assertion of the desk instant; if supplied it must equal it.

        Returns:
            Dict with the withdrawn permission record showing withdrawn_at, withdrawal_reason, the
            cited notice, and valid_at_instant false with invalid_reason WITHDRAWN.
        """
        try:
            pid = _req_str(permission_id, "permission_id")
            permission = self._permission_record(pid)
            now = self._assert_now(at_instant)
            if reason_code not in _WITHDRAWAL_REASONS:
                _refuse(
                    "INVALID_REASON_CODE",
                    f"reason_code {reason_code!r} is not a known withdrawal reason; use AIRSPACE_RESTRICTION, "
                    f"OPERATOR_REQUEST or ENDURANCE_SHORTFALL.",
                    "reason_code",
                )
            status = permission["status"]
            if status in _TERMINAL_STATUSES:
                _refuse(
                    "PERMISSION_TERMINAL",
                    f"Permission {pid} is already {status}; terminal records are never re-closed or restored.",
                    "permission_id",
                )
            if status not in ("PENDING", "GRANTED"):
                _refuse(
                    "PERMISSION_NOT_WITHDRAWABLE",
                    f"Permission {pid} is {status}; only a PENDING or GRANTED record can be withdrawn.",
                    "permission_id",
                )
            if _parse_instant(now) >= _parse_instant(permission["window_end"]):
                _refuse(
                    "WINDOW_ENDED",
                    f"Permission {pid} window ended at {permission['window_end']}; at or after window_end call "
                    f"evaluate_permission_expiry instead.",
                    "permission_id",
                )
            if _parse_instant(now) < _parse_instant(permission["requested_at"]):
                _refuse(
                    "INSTANT_BEFORE_REQUEST",
                    f"at_instant {now} is before requested_at {permission['requested_at']}; withdrawal refused.",
                    "at_instant",
                )
            granted_at = permission.get("granted_at")
            if granted_at is not None and _parse_instant(now) < _parse_instant(granted_at):
                _refuse(
                    "INSTANT_BEFORE_GRANT",
                    f"at_instant {now} is before granted_at {granted_at}; withdrawal refused.",
                    "at_instant",
                )
            cited = None
            if reason_code == "AIRSPACE_RESTRICTION":
                if restriction_notice_id is None:
                    _refuse(
                        "MISSING_RESTRICTION_NOTICE",
                        f"reason_code AIRSPACE_RESTRICTION requires restriction_notice_id naming a recorded, "
                        f"uncancelled notice whose effective window overlaps this permission; withdrawal refused.",
                        "restriction_notice_id",
                    )
                cited = _req_str(restriction_notice_id, "restriction_notice_id")
                notice = self.config.restriction_notices.get(cited)
                if notice is None:
                    _refuse(
                        "NOTICE_NOT_FOUND",
                        f"No restriction notice exists for notice_id {cited}; withdrawal refused.",
                        "restriction_notice_id",
                    )
                evidence = notice.model_dump()
                overlaps = (
                    _parse_instant(evidence["effective_start"]) < _parse_instant(permission["window_end"])
                    and _parse_instant(evidence["effective_end"]) > _parse_instant(permission["window_start"])
                )
                if evidence["volume_id"] != permission["volume_id"] or evidence.get("cancelled_at") is not None or not overlaps:
                    _refuse(
                        "NOTICE_NOT_OVERLAPPING",
                        f"Restriction notice {cited} is cancelled, for another volume, or does not overlap this "
                        f"permission's window; withdrawal refused.",
                        "restriction_notice_id",
                    )
            elif restriction_notice_id is not None:
                _refuse(
                    "UNEXPECTED_RESTRICTION_NOTICE",
                    f"reason_code {reason_code} does not cite a restriction notice; omit restriction_notice_id.",
                    "restriction_notice_id",
                )
            state = self.config.model_dump()
            record = state["permissions"][pid]
            record["status"] = "WITHDRAWN"
            record["withdrawn_at"] = now
            record["withdrawal_reason"] = reason_code
            record["restriction_notice_id"] = cited
            self._append_event(
                state,
                volume_id=record["volume_id"],
                event_type="WITHDRAWN",
                at_instant=now,
                status_after="WITHDRAWN",
                permission_id=pid,
                reason_code=reason_code,
                restriction_notice_id=cited,
                detail=(
                    f"Withdrawn with reason {reason_code}"
                    + (f" citing {cited}" if cited else "")
                    + f" for {_local_window_text(record['window_start'], record['window_end'])}."
                ),
            )
            committed = self._install(state)
            return {"permission": self._permission_payload(committed["permissions"][pid], now)}
        except Refusal as exc:
            return exc.envelope()

    @tool
    def evaluate_permission_expiry(self, permission_id: str, at_instant: Optional[InstantStr] = None) -> dict:
        """Materialize EXPIRED once a permission window has ended, or report the remaining validity.

        Before window_end nothing is recorded and changed is false; an already terminal record is
        returned as-is. Expiry never revives a withdrawn record.

        Args:
            permission_id: Permission to evaluate, from file_permission_request or grant_permission.
            at_instant: Optional assertion of the desk instant; if supplied it must equal it.

        Returns:
            Dict with the permission record, changed true only when EXPIRED was just recorded, and
            minutes_until_window_end for the evaluation instant.
        """
        try:
            pid = _req_str(permission_id, "permission_id")
            permission = self._permission_record(pid)
            now = self._assert_now(at_instant)
            now_moment = _parse_instant(now)
            if now_moment < _parse_instant(permission["requested_at"]):
                _refuse(
                    "INSTANT_BEFORE_REQUEST",
                    f"at_instant {now} is before requested_at {permission['requested_at']}; expiry was not evaluated.",
                    "at_instant",
                )
            granted_at = permission.get("granted_at")
            if granted_at is not None and now_moment < _parse_instant(granted_at):
                _refuse(
                    "INSTANT_BEFORE_GRANT",
                    f"at_instant {now} is before granted_at {granted_at}; expiry was not evaluated.",
                    "at_instant",
                )
            window_end = _parse_instant(permission["window_end"])
            remaining = 0 if now_moment >= window_end else int((window_end - now_moment).total_seconds() // 60)
            status = permission["status"]
            if status in _TERMINAL_STATUSES:
                return {
                    "permission": self._permission_payload(permission, now),
                    "changed": False,
                    "minutes_until_window_end": remaining,
                }
            if now_moment < window_end:
                return {
                    "permission": self._permission_payload(permission, now),
                    "changed": False,
                    "minutes_until_window_end": remaining,
                }
            state = self.config.model_dump()
            record = state["permissions"][pid]
            record["status"] = "EXPIRED"
            record["expired_at"] = now
            self._append_event(
                state,
                volume_id=record["volume_id"],
                event_type="EXPIRED",
                at_instant=now,
                status_after="EXPIRED",
                permission_id=pid,
                detail=(
                    f"Window ended at {_local_window_text(record['window_start'], record['window_end'])}; "
                    f"expiry materialized."
                ),
            )
            committed = self._install(state)
            return {
                "permission": self._permission_payload(committed["permissions"][pid], now),
                "changed": True,
                "minutes_until_window_end": 0,
            }
        except Refusal as exc:
            return exc.envelope()

    @tool
    def get_permission(self, permission_id: str, at_instant: Optional[InstantStr] = None) -> dict:
        """Read one scoped permission record and its validity at an instant; read-only.

        This is the read the flight-control desk consumes before unlock: every binding field plus the
        window, status and validity. The stored status is never rewritten here.

        Args:
            permission_id: Permission to read, including the opening history PERM-2026-0718-B2-07.
            at_instant: Instant for the validity check; defaults to the desk clock.

        Returns:
            Dict with the permission record, scope line, window_local, valid_at_instant and
            invalid_reason (WITHDRAWN, EXPIRED, NOT_GRANTED, NOT_YET_IN_FORCE or WINDOW_ENDED).
        """
        try:
            pid = _req_str(permission_id, "permission_id")
            permission = self._permission_record(pid)
            at = self._now() if at_instant is None else _norm_instant(_req_str(at_instant, "at_instant"))
            return {"permission": self._permission_payload(permission, at)}
        except Refusal as exc:
            return exc.envelope()

    @tool
    def get_permission_history(
        self,
        permission_id: Optional[str] = None,
        notice_id: Optional[str] = None,
        case_id: Optional[str] = None,
        dock_id: Optional[str] = None,
        vehicle_id: Optional[str] = None,
        volume_id: Optional[str] = None,
        since_instant: Optional[InstantStr] = None,
    ) -> dict:
        """Read the append-only permission and restriction event history; read-only.

        Supply exactly one exact selector (permission_id or notice_id) or at least one filter
        (case_id, dock_id, vehicle_id, volume_id); filters are combined with AND. Use since_instant
        with a frozen target instant to prove that no later mutation occurred anywhere on the desk.

        Args:
            permission_id: Exact permission selector; cannot be combined with other selectors.
            notice_id: Exact restriction-notice selector; cannot be combined with other selectors.
            case_id: Filter permission events by cross-desk case identifier, e.g. PREP-2026-0720-B2.
            dock_id: Filter permission events by dock identifier, e.g. DOCK-B2.
            vehicle_id: Filter permission events by vehicle identifier, e.g. UAV-07.
            volume_id: Filter all events by volume, including restriction events.
            since_instant: Include only events at or after this UTC instant.

        Returns:
            Dict with the echoed filters, count, and events sorted by at_instant then event_id, each
            carrying its permission/notice link, event_type, status_after, reason_code and detail.
        """
        try:
            selectors = {
                "permission_id": permission_id,
                "notice_id": notice_id,
                "case_id": case_id,
                "dock_id": dock_id,
                "vehicle_id": vehicle_id,
                "volume_id": volume_id,
            }
            for name, value in selectors.items():
                if value is not None:
                    _req_str(value, name)
            if since_instant is not None:
                _req_str(since_instant, "since_instant")
            exact = [name for name in ("permission_id", "notice_id") if selectors[name] is not None]
            ordinary = [
                name for name in ("case_id", "dock_id", "vehicle_id", "volume_id") if selectors[name] is not None
            ]
            if len(exact) > 1 or (exact and ordinary) or (not exact and not ordinary):
                _refuse(
                    "INVALID_FILTER",
                    "Supply permission_id, notice_id, or at least one of case_id, dock_id, vehicle_id, volume_id; "
                    "do not combine an exact selector with other selectors.",
                    "permission_id",
                )
            if permission_id is not None:
                self._permission_record(permission_id)
            if notice_id is not None:
                self._notice_record(notice_id)
            since = None if since_instant is None else _norm_instant(since_instant)
            since_moment = _parse_instant(since) if since is not None else None
            selected = []
            for event_model in self.config.events.values():
                event = event_model.model_dump()
                if permission_id is not None and event.get("permission_id") != permission_id:
                    continue
                if notice_id is not None and event.get("notice_id") != notice_id:
                    continue
                if volume_id is not None and event["volume_id"] != volume_id:
                    continue
                if ordinary and (case_id is not None or dock_id is not None or vehicle_id is not None):
                    linked = self.config.permissions.get(event.get("permission_id") or "")
                    if linked is None:
                        continue
                    if case_id is not None and linked.case_id != case_id:
                        continue
                    if dock_id is not None and linked.dock_id != dock_id:
                        continue
                    if vehicle_id is not None and linked.vehicle_id != vehicle_id:
                        continue
                if since_moment is not None and _parse_instant(event["at_instant"]) < since_moment:
                    continue
                selected.append(event)
            selected.sort(key=lambda event: (_parse_instant(event["at_instant"]), event["event_id"]))
            return {
                "filters": {
                    "permission_id": permission_id,
                    "notice_id": notice_id,
                    "case_id": case_id,
                    "dock_id": dock_id,
                    "vehicle_id": vehicle_id,
                    "volume_id": volume_id,
                    "since_instant": since,
                },
                "count": len(selected),
                "events": selected,
            }
        except Refusal as exc:
            return exc.envelope()


TOOL_CLASS = PortPermit
